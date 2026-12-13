"""Collection-integrity Stage 3 (local development only; NOT deployed, not in any workflow): archive reliability, verification and recovery for the raw model archive.

Approved decisions (Fabian, Strategy & Planning, 2026-12-07): 1 unique identifiers, 2 atomic and concurrency-safe writes, 3 SHA-256 checksums and read-back verification,
4 interruption recovery, 5 failure isolation, 6 temporary files and Git, 7 tests. Stage 1/2 rules (original bodies, UTC, alignment, completeness) are unchanged; this module adds
storage integrity only. Archive storage integrity (this module) is NOT Stage 2 meteorological completeness: a verified archive can hold incomplete weather data.

LAYOUT  <out>/stage3/ (<out> = $PGFORECAST_OUT or data/local_out; git-ignored, local)
  raw_archive_v3/<created>_<uuid>.json.gz          the published archive (gzip JSON, schema pgforecast.raw_model_archive version 3)
  raw_archive_v3/<created>_<uuid>.json.gz.sha256   its checksum record (JSON, schema pgforecast.raw_archive_checksum version 1), stored separately from the archive
  work/<uuid>/                                     one journal per collection while it runs: lock, collection.json, journal/, models/, final/
  work/.init-<uuid>/                               a journal being created (renamed to work/<uuid>/ before the first request)
  quarantine/<time>_<uuid4>/                       isolated corrupt files (moved, never deleted) with reason.json
  recovered/<uuid>/                                the journal of an interrupted collection after its recovered archive was published and verified (kept, never deleted)
  <created> = the collection's start (first clock reading, before the first request; also the coverage reference), as YYYY-MM-DDTHHMMSS.ffffffZ.

IDENTITY (decision 1): uuid.uuid4() is drawn before the first weather request and is kept through collection, journal, publication and recovery (file name, `archive_id` in the
  archive, the checksum record and every journal file). Timestamps keep their Stage 1 meanings; the id is independent of them. A file name never repeats (it contains the id) and
  publication can never replace an existing file. Version 1 and 2 archives are not rewritten and get no invented id.

DURABLE WRITE (decision 2), `durable_write`: the bytes go to a unique temporary file in the target directory (tempfile.mkstemp: O_CREAT|O_EXCL, name ".<name>.<random>.part"), are
  written completely, flushed and fsync'd, read back and compared by SHA-256, then given their final name with os.link (fails with EEXIST if the name exists: atomic and never
  overwrites, unlike a check followed by os.replace), the temporary name is removed and the directory fsync'd. Nothing ever writes to a final name directly.
PUBLICATION (decisions 2, 3): the archive and its checksum record are first staged in work/<uuid>/final/ (both durable and read back), then hard-linked into raw_archive_v3/:
  CHECKSUM RECORD FIRST, ARCHIVE SECOND, directory fsync after each. Readers list only *.json.gz, so they can never see an archive without its checksum record; an interruption
  between the two links leaves only an orphan checksum record (invisible to readers) and the staged files, which recovery links. The published archive is then read back through
  `read_verified` before the collection is called published. A reader requires the checksum record: missing, malformed or mismatched = verification failure (IntegrityError).
CHECKSUMS (decision 3): SHA-256 of every original response body (HTTP errors included) is computed from the received bytes before anything is saved and stored next to the body
  (`sha256`); journal files carry the SHA-256 of their canonical payload; the whole archive file has its SHA-256 and size in the separate checksum record. Bodies are stored
  exactly as received (utf-8 text or base64). No checksum is ever computed retrospectively for a version 1/2 archive: those stay on their compatibility path (rawarchive.read_record)
  and are never reported as Stage 3 verified.
JOURNAL AND RECOVERY (decision 4): every attempt (an HTTP response of any status, or a failed request) is journaled durably as soon as it ends, before any retry wait or the next
  model; each finished model's complete record is journaled too. GUARANTEE: a response is protected once its journal file is durably linked (see DURABLE WRITE). A response that
  arrived but whose journal write had not completed when the process was interrupted is lost; recovery then records the model as interrupted after its last durably stored attempt.
  `recover` finds journals whose lock is free (the collector holds an exclusive flock for its whole life; the kernel releases it when the process dies, also on SIGKILL),
  verifies every journal file (corrupt ones are isolated and listed), and either publishes the staged final archive (if it verifies) or builds an archive from the journal with
  collection.status "incomplete", the missing work listed, archive_time_utc null (never invented) and the recovery time recorded as such. It publishes under the ORIGINAL id and
  name and never requests anything (no resumed downloads). A journal still locked (a running collection or another recovery) is skipped. Recovery is idempotent: a second run
  finds nothing to do or re-verifies an archive already published (identical bytes) and does not publish twice.
FAILURE ISOLATION (decision 5): each model runs inside its own try/except; a request, processing or journal failure of one model is recorded (model, UTC time, error type, never the
  request URL or credentials) and the other models continue. Storage failures are reported as such and never as a successful collection.
FILESYSTEM ASSUMPTIONS: a local POSIX filesystem (Linux ext4/xfs/btrfs) with hard links, atomic link()/rename() inside one filesystem, fsync on files and directories, and flock
  advisory locks between processes of one machine. All of <out>/stage3 must be on one filesystem (checked: st_dev). Not supported: network filesystems (NFS, SMB), FAT/exFAT, or
  disks that ignore flush requests."""
import copy, datetime as dt, fcntl, gzip, hashlib, json, os, re, shutil, tempfile, uuid
from pathlib import Path

from . import pointids, rawarchive

SCHEMA_VERSION = 3
CHECKSUM_SCHEMA = "pgforecast.raw_archive_checksum"
CHECKSUM_VERSION = 1
JOURNAL_SCHEMA = "pgforecast.raw_archive_journal"
STAGE_DIR = "stage3"
SUBDIRS = {"published": "raw_archive_v3", "work": "work", "quarantine": "quarantine", "recovered": "recovered"}
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{6}\.\d{6}Z)_(" + UUID_RE + r")\.json\.gz$")
ID_RE = re.compile("^" + UUID_RE + "$")
INIT_PREFIX = ".init-"
DONE_PREFIX = ".done-"
STATUS_MEANING = ("Whether the collection procedure ran to its end for every model (complete) or was interrupted or failed internally (incomplete). It is about the collection "
                  "and its storage, NOT the Stage 2 meteorological completeness class: a complete collection can hold failed or partial provider answers.")
ARCHIVE_TIME_MEANING_V3 = ("UTC clock reading taken after every model has finished and immediately BEFORE the record is serialised. Durable storage is shown by the separate "
                           "checksum record and the read-back verification (schema version 3), not by this time.")
ARCHIVE_TIME_RECOVERED = ("Not recorded: the collecting process was interrupted before the archive was published. Never invented; see collection.recovery.recovered_utc "
                          "for when the recovery built this archive.")
GUARANTEE = ("A response is protected once its journal file has been written, flushed, fsync'd, read back, verified, linked into the journal and the directory fsync'd. A response "
             "that was received but not yet durably journaled when the process was interrupted is lost; such a model is recorded as interrupted after its last durably "
             "stored attempt. No download is resumed under this collection's identifier.")


class IntegrityError(Exception):
    """A Stage 3 file failed verification (checksum missing, malformed or mismatched; unreadable content; identity mismatch)."""


class StorageError(Exception):
    """Storage could not be used (unsafe or unavailable folder, different filesystems)."""


def sha256_hex(b): return hashlib.sha256(b).hexdigest()


def canonical(obj):
    """Deterministic UTF-8 JSON bytes (sorted keys, no spaces)."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, sort_keys=True).encode("utf-8")


def stamp(t): return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H%M%S.%fZ")


def archive_name(created_utc, archive_id): return f"{stamp(rawarchive.parse_utc(created_utc))}_{archive_id}.json.gz"


# ---- filesystem primitives ----
def fsync_dir(d):
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view); view = view[n:]


def _same_bytes(path, want_hex):
    try:
        with open(path, "rb") as f: return sha256_hex(f.read()) == want_hex
    except OSError: return False


def durable_write(directory, name, data, writer=None, identical_ok=False):
    """Give `data` the name directory/name durably and atomically, never overwriting. Returns the SHA-256 hex. `writer(fd, data)` may be injected (tests: disk full, interruption).
    If the name exists: returns the hash when identical_ok and the existing bytes are identical (idempotent republication), otherwise raises FileExistsError.
    On any exception the temporary file is removed; after a process kill it stays as an unlinked-to-final '.part' file that no reader ever lists."""
    directory = Path(directory); want = sha256_hex(data)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix="." + name + ".", suffix=".part")
    try:
        try:
            (writer or write_all)(fd, data); os.fsync(fd)
        finally: os.close(fd)
        with open(tmp, "rb") as f: back = f.read()
        if sha256_hex(back) != want: raise IntegrityError(f"read-back of {name} does not match the bytes written")
        try: os.link(tmp, directory / name)
        except FileExistsError:
            if identical_ok and _same_bytes(directory / name, want): return want
            raise
        fsync_dir(directory)
        return want
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass


def link_noreplace(src, dst, want_hex):
    """Hard-link src to dst (atomic, never overwrites). An existing dst with identical bytes is accepted (idempotent); different bytes raise IntegrityError."""
    try: os.link(src, dst)
    except FileExistsError:
        if _same_bytes(dst, want_hex): return False
        raise IntegrityError(f"{Path(dst).name} already exists with different content; nothing was overwritten")
    fsync_dir(Path(dst).parent); return True


# ---- sealed JSON (journal files, collection header) ----
def seal(kind, payload):
    return canonical({"schema": JOURNAL_SCHEMA, "kind": kind, "payload": payload, "payload_sha256": sha256_hex(canonical(payload))})


def read_sealed(path, kind):
    """Payload of a sealed journal file, or IntegrityError."""
    try:
        d = json.loads(Path(path).read_bytes())
        if not isinstance(d, dict) or d.get("schema") != JOURNAL_SCHEMA or d.get("kind") != kind or "payload" not in d: raise ValueError("not a journal file of this kind")
        if sha256_hex(canonical(d["payload"])) != d.get("payload_sha256"): raise ValueError("payload checksum mismatch")
        return d["payload"]
    except (OSError, ValueError, TypeError, UnicodeDecodeError) as e: raise IntegrityError(f"{Path(path).name}: {type(e).__name__}: {e}") from None


# ---- folders ----
def stage3_dirs(base, root=rawarchive.REPO_ROOT, env=None, create=True):
    """The Stage 3 folders under <base>/stage3, each fully resolved (symbolic links followed) and refused if it is or lies inside an operational folder of `root`
    (rawarchive.check_resolved), checked again after creation. Refuses GitHub Actions. All folders must be on one filesystem (hard links). ValueError / StorageError."""
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS"): raise ValueError("Stage 3 collection is local only: refusing to run under GitHub Actions")
    top = rawarchive.check_resolved(Path(base) / STAGE_DIR, root)
    dirs = {k: rawarchive.check_resolved(top / v, root) for k, v in SUBDIRS.items()}
    if create:
        for d in dirs.values(): d.mkdir(parents=True, exist_ok=True)
        dirs = {k: rawarchive.check_resolved(d, root) for k, d in dirs.items()}
        if len({os.stat(d).st_dev for d in dirs.values()}) != 1: raise StorageError("the Stage 3 folders are not on one filesystem (hard-link publication needs one)")
    return dirs


# ---- archive verification ----
def checksum_record(name, archive_id, digest, size, verified_utc):
    return {"schema": CHECKSUM_SCHEMA, "schema_version": CHECKSUM_VERSION, "archive_id": archive_id, "file": name, "algorithm": "sha256", "sha256": digest, "bytes": size,
            "verified_utc": verified_utc, "verification": "computed from the archive bytes at collection or recovery time and read back before publication (never retrospective)"}


def _check_bodies(record):
    """Every stored body must decode to bytes whose SHA-256 equals the one recorded when it was received."""
    for m, r in (record.get("models") or {}).items():
        blocks = [("response", r.get("response"))] + [(f"attempt {a.get('attempt')}", a.get("body")) for a in r.get("attempts", [])]
        for where, b in blocks:
            if not b or b.get("stored_in") == "response": continue
            if not isinstance(b.get("sha256"), str): raise IntegrityError(f"{m} {where}: body has no recorded SHA-256")
            try: raw = rawarchive.decode_body(b)
            except (KeyError, ValueError, TypeError, AttributeError) as e: raise IntegrityError(f"{m} {where}: body cannot be decoded ({type(e).__name__})") from None
            if sha256_hex(raw) != b["sha256"] or len(raw) != b.get("body_bytes"): raise IntegrityError(f"{m} {where}: body does not match its recorded SHA-256")


def decode_archive(data, expect_id=None):
    try: record = json.loads(gzip.decompress(data))
    except (OSError, EOFError, ValueError, UnicodeDecodeError) as e: raise IntegrityError(f"archive content unreadable ({type(e).__name__})") from None
    if not isinstance(record, dict) or record.get("schema") != rawarchive.SCHEMA or record.get("schema_version") != SCHEMA_VERSION: raise IntegrityError("not a schema version 3 archive")
    if expect_id is not None and record.get("archive_id") != expect_id: raise IntegrityError("archive_id inside the archive does not match its name or checksum record")
    _check_bodies(record)
    return record


def read_verified(path):
    """THE reader for Stage 3 archives: returns the record only if the separate checksum record exists, is well formed, names this file and id, and matches the file's SHA-256 and
    size, and every body matches its recorded SHA-256. Anything else raises IntegrityError (missing, malformed and mismatched checksums are failures)."""
    path = Path(path); m = NAME_RE.match(path.name)
    if not m: raise IntegrityError(f"{path.name}: not a Stage 3 archive name")
    aid = m.group(2); side = path.with_name(path.name + ".sha256")
    try: sc = json.loads(side.read_bytes())
    except FileNotFoundError: raise IntegrityError(f"{path.name}: checksum record missing") from None
    except (OSError, ValueError, UnicodeDecodeError) as e: raise IntegrityError(f"{path.name}: checksum record malformed ({type(e).__name__})") from None
    if (not isinstance(sc, dict) or sc.get("schema") != CHECKSUM_SCHEMA or sc.get("schema_version") != CHECKSUM_VERSION or sc.get("algorithm") != "sha256"
            or not isinstance(sc.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", sc["sha256"]) or type(sc.get("bytes")) is not int):
        raise IntegrityError(f"{path.name}: checksum record malformed")
    if sc.get("file") != path.name or sc.get("archive_id") != aid: raise IntegrityError(f"{path.name}: checksum record names another archive")
    data = path.read_bytes()
    if len(data) != sc["bytes"] or sha256_hex(data) != sc["sha256"]: raise IntegrityError(f"{path.name}: SHA-256 mismatch with its checksum record")
    return decode_archive(data, aid)


def list_published(published):
    """(archive paths, other names) in the published folder. Only names matching the Stage 3 pattern are archives; checksum records and anything else are not."""
    arch, other = [], []
    for p in sorted(Path(published).iterdir()):
        if NAME_RE.match(p.name): arch.append(p)
        elif not (p.name.endswith(".json.gz.sha256") and NAME_RE.match(p.name[:-7])): other.append(p.name)
    return arch, other


def isolate(dirs, paths, reason, clock):
    """Move `paths` (those that still exist) into a new, uniquely named quarantine folder with reason.json. Never deletes, never overwrites. Returns the folder or None."""
    now = clock(); q = Path(dirs["quarantine"]) / f"{stamp(now)}_{uuid.uuid4()}"; os.mkdir(q); moved = []
    for p in paths:
        p = Path(p)
        try: os.rename(p, q / p.name); moved.append(str(p))
        except FileNotFoundError: pass                          # already moved by another process
    durable_write(q, "reason.json", canonical({"reason": reason, "moved": moved, "isolated_utc": rawarchive.utc_str(now)}))
    for p in {Path(x).parent for x in moved}: fsync_dir(p)
    fsync_dir(dirs["quarantine"])
    return q


# ---- model records ----
def rebuild_model(model, request, attempts, reported, metadata_source):
    """A model record from its journaled attempts, with exactly the rules of rawarchive.fetch_model_raw: the last HTTP 200 body is the `response`, its attempt then points to it.
    Returns (record, finished) where finished = the retry procedure had reached its end (a usable or all-null 200, or the fourth attempt)."""
    atts = [copy.deepcopy(a) for a in sorted(attempts, key=lambda a: a["attempt"])]
    resp_at = next((a for a in reversed(atts) if a.get("http_status") == 200 and isinstance(a.get("body"), dict) and "body" in a["body"]), None)
    response = derived = None; outcome = "no_response"
    if resp_at:
        response = {"attempt": resp_at["attempt"], "http_status": 200, **resp_at["body"]}
        derived, outcome = rawarchive.derive(rawarchive.decode_body(response))
        resp_at["body"] = {"stored_in": "response"}
    finished = bool(atts) and (atts[-1].get("outcome") in ("received", "received_all_null") or len(atts) >= 4)
    used = next((a for a in atts if response and a["attempt"] == response["attempt"]), None)
    rec = {"model": model, "product_id": rawarchive.PRODUCT_IDS.get(model), "request": copy.deepcopy(request), "attempts": atts,
           "outcome": outcome if response else "no_response", "response": response, "derived": derived if response else None}
    rec["timestamps"] = {"confirmed_issue_time_utc": None, "confirmed_issue_time_note": rawarchive.CONFIRMED_NOTE, **copy.deepcopy(reported),
                         "request_start_utc": used["request_start_utc"] if used else None, "response_complete_utc": used["response_complete_utc"] if used else None}
    rec["metadata_source"] = copy.deepcopy(metadata_source)
    return rec, finished


# ---- one collection ----
class Collection:
    """One running collection: its id, journal folder and lock. Created by `start` (before the first request)."""

    def __init__(self, dirs, header, wdir, lock_fd, clock, fault, writer):
        self.dirs, self.header, self.wdir, self.lock_fd, self.clock, self.fault, self.writer = dirs, header, wdir, lock_fd, clock, fault or (lambda point: None), writer
        self.id = header["archive_id"]; self.seq = 0; self.attempts = {m: [] for m in header["models"]}; self.storage_failures = []; self.model_states = {}; self.failures = []

    @classmethod
    def start(cls, dirs, site, pts, keys, models, clock, latest, log_rows, tz, fault=None, writer=None):
        """Draw the id, fix the coverage interval and the requests, write the journal header durably and take the lock. Raises (StorageError / OSError) before any request."""
        aid = str(uuid.uuid4()); created = clock(); cov = rawarchive.coverage_interval(created, tz); ids = pointids.ids_for(keys)
        reqs, rep = {}, {}
        for m in models:
            params = rawarchive.request_params(pts, keys, m, cov, ids)
            reqs[m] = {"endpoint": rawarchive.rawfetch.URL, "params": params, "coverage": cov,
                       "requested_points": [{"id": k, "lat": pts[k]["lat"], "lon": pts[k]["lon"], "location_id": ids[i]} for i, k in enumerate(keys)]}
            t, s = rawarchive.reported_run_times(m, latest, log_rows, now=created); rep[m] = {"reported": t, "metadata_source": s}      # flags stale metadata (TODO 39)
        header = {"archive_id": aid, "schema": rawarchive.SCHEMA, "schema_version": SCHEMA_VERSION, "site": site, "provider": rawarchive.PROVIDER,
                  "endpoint": rawarchive.rawfetch.URL, "created_utc": rawarchive.utc_str(created), "coverage": cov, "models": list(models), "requests": reqs, "reported": rep,
                  "name": archive_name(rawarchive.utc_str(created), aid)}
        init = Path(dirs["work"]) / (INIT_PREFIX + aid); lock_fd = None
        try:
            os.mkdir(init)
            lock_fd = os.open(init / "lock", os.O_CREAT | os.O_RDWR, 0o600); fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for sub in ("journal", "models", "final"): os.mkdir(init / sub)
            durable_write(init, "collection.json", seal("collection_header", header), writer)
            wdir = Path(dirs["work"]) / aid; os.rename(init, wdir); fsync_dir(dirs["work"])
        except BaseException:
            if lock_fd is not None: os.close(lock_fd)
            raise
        return cls(dirs, header, wdir, lock_fd, clock, fault, writer)

    def _journal_write(self, sub, name, kind, payload, what):
        try:
            durable_write(self.wdir / sub, name, seal(kind, payload), self.writer); return True
        except (OSError, IntegrityError) as e:
            self.storage_failures.append({"stage": what, "file": f"{sub}/{name}", "error_type": type(e).__name__, "errno": getattr(e, "errno", None),
                                          "failure_utc": rawarchive.utc_str(dt.datetime.now(dt.UTC))})
            return False

    def journal_attempt(self, model, entry):
        """Called by fetch_model_raw as soon as an attempt ends (before any retry wait). Never raises: a storage failure is recorded and collection continues."""
        e = copy.deepcopy(entry); self.attempts[model].append(e); self.seq += 1
        self._journal_write("journal", f"{self.seq:04d}_{model}_a{e['attempt']}.json", "attempt", {"archive_id": self.id, "model": model, "attempt": e}, "journal attempt")
        self.fault(f"after_attempt:{model}:{e['attempt']}")

    def model_done(self, model, rec, state):
        self.model_states[model] = state
        self._journal_write("models", f"{self.header['models'].index(model)}_{model}.json", "model_record", {"archive_id": self.id, "model": model, "state": state, "record": rec}, "journal model record")
        self.fault(f"after_model:{model}")

    def run_model(self, model, pts, keys, get, sleep):
        """Fetch one model in isolation. Any exception from the request or its processing is recorded for this model only."""
        h = self.header; r = h["requests"][model]; cov = h["coverage"]; ids = [p["location_id"] for p in r["requested_points"]]
        try:
            rec = rawarchive.fetch_model_raw(model, pts, keys, get, sleep, self.clock, cov, ids, on_attempt=lambda e: self.journal_attempt(model, e), hash_bodies=True)
            rep = h["reported"][model]; used = next((a for a in rec["attempts"] if rec["response"] and a["attempt"] == rec["response"]["attempt"]), None)
            rec["timestamps"] = {"confirmed_issue_time_utc": None, "confirmed_issue_time_note": rawarchive.CONFIRMED_NOTE, **copy.deepcopy(rep["reported"]),
                                 "request_start_utc": used["request_start_utc"] if used else None, "response_complete_utc": used["response_complete_utc"] if used else None}
            rec["metadata_source"] = copy.deepcopy(rep["metadata_source"]); state = "finished"
        except Exception as e:                                                         # decision 5: one model's failure never stops the others
            self.failures.append({"model": model, "stage": "request or processing", "error_type": type(e).__name__, "failure_utc": rawarchive.utc_str(self.clock()),
                                  "attempts_completed": len(self.attempts[model])})
            rec, _ = rebuild_model(model, r, self.attempts[model], h["reported"][model]["reported"], h["reported"][model]["metadata_source"]); state = "processing_failed"
        self.model_done(model, rec, state)
        return rec

    def finalise(self, records):
        """Assemble, stage, publish, read back. Returns (path, record). Raises on storage or verification failure (the journal stays for recovery)."""
        h = self.header; complete = all(self.model_states.get(m) == "finished" for m in h["models"])
        coll = {"archive_id": self.id, "status": "complete" if complete else "incomplete", "status_meaning": STATUS_MEANING, "interrupted": False, "started_utc": h["created_utc"],
                "models": {m: self.model_states.get(m, "not_started") for m in h["models"]}, "failures": self.failures, "storage_failures": self.storage_failures,
                "missing_work": [f"{m}: {s}" for m, s in self.model_states.items() if s != "finished"], "recovery": None, "guarantee": GUARANTEE}
        record = {"schema": rawarchive.SCHEMA, "schema_version": SCHEMA_VERSION, "archive_id": self.id, "site": h["site"], "provider": h["provider"], "endpoint": h["endpoint"],
                  "archive_time_utc": rawarchive.utc_str(self.clock()), "archive_time_meaning": ARCHIVE_TIME_MEANING_V3, "coverage": h["coverage"],
                  "collector": {"name": "pgforecast.archivestore", "stage": 3}, "collection": coll, "models": records}
        path = stage_and_publish(self.dirs, self.wdir, h["name"], self.id, record, self.clock, self.fault, self.writer)
        return path, record

    def close(self, remove=False):
        if remove: remove_journal(self.dirs, self.wdir)
        if self.lock_fd is not None: os.close(self.lock_fd); self.lock_fd = None


def stage_and_publish(dirs, wdir, name, aid, record, clock, fault=None, writer=None):
    """Serialise, verify the bytes decode to exactly `record`, stage archive + checksum record durably in wdir/final, publish (checksum first, archive second), read back."""
    fault = fault or (lambda p: None); final = Path(wdir) / "final"
    data = gzip.compress(canonical(record), mtime=0)
    if canonical(decode_archive(data, aid)) != canonical(record): raise IntegrityError("serialised archive does not decode to the intended record")
    digest = durable_write(final, name, data, writer)
    side = canonical(checksum_record(name, aid, digest, len(data), rawarchive.utc_str(clock())))
    fault("before_checksum_staged"); durable_write(final, name + ".sha256", side, writer); fault("after_stage_final")
    return publish_staged(dirs, final, name, aid, record, fault)


def publish_staged(dirs, final, name, aid, record, fault=None):
    """Link the staged checksum record, then the staged archive, into the published folder (never overwriting), then verify the published copy. Idempotent."""
    fault = fault or (lambda p: None); pub = Path(dirs["published"])
    staged = read_verified(Path(final) / name)
    if record is not None and canonical(staged) != canonical(record): raise IntegrityError("staged archive differs from the intended record")
    link_noreplace(Path(final) / (name + ".sha256"), pub / (name + ".sha256"), sha256_hex((Path(final) / (name + ".sha256")).read_bytes()))
    fault("between_checksum_and_archive")
    link_noreplace(Path(final) / name, pub / name, sha256_hex((Path(final) / name).read_bytes()))
    fault("after_publish")
    back = read_verified(pub / name)
    if canonical(back) != canonical(staged): raise IntegrityError("published archive differs from the staged archive")
    return pub / name


def collect(dirs, site, pts, keys, models, get, sleep, clock, latest, log_rows, tz, fault=None, writer=None):
    """One Stage 3 collection. Returns a result dict: archive_id, status ('published' or 'storage_failure'), path, record, model outcomes, failures, storage_failures.
    StorageError/OSError from `Collection.start` propagate: then NO request was made."""
    col = Collection.start(dirs, site, pts, keys, models, clock, latest, log_rows, tz, fault, writer)
    try:
        records = {}
        for m in models: records[m] = col.run_model(m, pts, keys, get, sleep)
        try:
            path, record = col.finalise(records)
        except (OSError, IntegrityError, ValueError) as e:
            return {"archive_id": col.id, "status": "storage_failure", "error_type": type(e).__name__, "errno": getattr(e, "errno", None), "path": None, "record": None,
                    "journal": str(col.wdir), "outcomes": {m: r["outcome"] for m, r in records.items()}, "failures": col.failures, "storage_failures": col.storage_failures}
        col.fault("before_cleanup")
        col.close(remove=True)
        return {"archive_id": col.id, "status": "published", "path": path, "record": record, "outcomes": {m: r["outcome"] for m, r in records.items()},
                "failures": col.failures, "storage_failures": col.storage_failures, "collection_status": record["collection"]["status"]}
    finally:
        col.close()


# ---- recovery ----
def _try_lock(path):
    """An exclusive flock on `path` without waiting: the open fd, or None if another process holds it (or the file is gone)."""
    try: fd = os.open(path, os.O_RDWR)
    except FileNotFoundError: return None
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); return fd
    except BlockingIOError: os.close(fd); return None


def recover(dirs, clock, fault=None, writer=None):
    """Recover every interrupted collection in work/. Returns a list of result dicts (one per journal folder seen). Never makes a request. Safe to run concurrently with
    collections (locked journals are skipped) and with other recoveries (only one holds a journal's lock; the rest skip it)."""
    out = []
    for d in sorted(Path(dirs["work"]).iterdir()):
        if d.name.startswith(DONE_PREFIX):                  # a published, verified collection whose journal removal was interrupted
            fd = _try_lock(d / "lock")
            if fd is None: out.append({"journal": d.name, "action": "skipped: journal removal in progress"}); continue
            try: shutil.rmtree(d)
            finally: os.close(fd)
            out.append({"journal": d.name, "action": "removed the leftover journal of an already published and verified collection"}); continue
        if d.name.startswith(INIT_PREFIX):
            fd = _try_lock(d / "lock")
            if fd is None: out.append({"journal": d.name, "action": "skipped: collection still initialising (locked)"}); continue
            os.close(fd); out.append({"journal": d.name, "action": "left in place: abandoned before its first request (no response can exist); not an archive"}); continue
        if not ID_RE.match(d.name): out.append({"journal": d.name, "action": "skipped: not a journal folder"}); continue
        fd = _try_lock(d / "lock")
        if fd is None: out.append({"journal": d.name, "action": "skipped: in use by a running collection or another recovery"}); continue
        try:
            if not (d / "collection.json").exists(): out.append({"journal": d.name, "action": "skipped: no journal header any more (recovered or removed by another process)"}); continue
            out.append(recover_one(dirs, d, clock, fault, writer))
        except Exception as e:
            out.append({"journal": d.name, "action": "FAILED: journal kept for a later attempt", "error_type": type(e).__name__, "error": str(e)[:200]})
        finally: os.close(fd)
    return out


def _cleanup(dirs, wdir, status):
    """After a verified publication: a complete collection's journal is removed (all of it is inside the verified archive; renamed to .done-<id> first, atomically, so a partly
    removed journal is never mistaken for an interrupted one); an interrupted collection's journal is kept under recovered/ (never deleted)."""
    if status == "complete": remove_journal(dirs, wdir); return "journal removed"
    dst = Path(dirs["recovered"]) / wdir.name; os.rename(wdir, dst); fsync_dir(dirs["work"]); fsync_dir(dirs["recovered"]); return f"journal kept in recovered/{wdir.name}"


def remove_journal(dirs, wdir):
    done = Path(dirs["work"]) / (DONE_PREFIX + Path(wdir).name); os.rename(wdir, done); fsync_dir(dirs["work"]); shutil.rmtree(done)


def recover_one(dirs, wdir, clock, fault=None, writer=None):
    """Recover one journal folder whose lock the caller holds."""
    res = {"journal": wdir.name}
    try: h = read_sealed(wdir / "collection.json", "collection_header")
    except IntegrityError as e:
        q = isolate(dirs, [wdir], f"journal header failed verification: {e}", clock); res.update(action="ISOLATED: journal header corrupt", quarantine=str(q)); return res
    aid, name = h["archive_id"], h["name"]
    if aid != wdir.name or NAME_RE.match(name).group(2) != aid:
        q = isolate(dirs, [wdir], "journal folder name and header id disagree", clock); res.update(action="ISOLATED: identity mismatch", quarantine=str(q)); return res
    res["archive_id"] = aid; final = wdir / "final"; pub = Path(dirs["published"]) / name
    # 1. a staged final archive (both files) that verifies is the collector's own archive: publish it (idempotent)
    if (final / name).exists() and (final / (name + ".sha256")).exists():
        try:
            rec = read_verified(final / name)
            publish_staged(dirs, final, name, aid, rec, fault)
            res.update(action="published the staged archive" if rec["collection"]["recovery"] is None else "published the staged recovered archive",
                       path=str(pub), collection_status=rec["collection"]["status"]); res["cleanup"] = _cleanup(dirs, wdir, rec["collection"]["status"]); return res
        except IntegrityError as e:
            q = isolate(dirs, [final / name, final / (name + ".sha256")], f"staged archive failed verification: {e}", clock); res["isolated_staged"] = str(q)
    elif (final / name).exists():                       # staged archive without its checksum record: never given a retrospective checksum; preserved, rebuilt from the journal
        q = isolate(dirs, [final / name], "staged archive has no checksum record (interrupted before it was written); preserved, not published", clock); res["isolated_staged"] = str(q)
    elif pub.exists():                                   # published, journal partly cleaned: verify and finish the cleanup
        rec = read_verified(pub)
        res.update(action="already published and verified", path=str(pub), collection_status=rec["collection"]["status"]); res["cleanup"] = _cleanup(dirs, wdir, rec["collection"]["status"]); return res
    # 2. build the archive from the journal
    rejected, attempts, done = [], {m: [] for m in h["models"]}, {}
    for f in sorted((wdir / "journal").glob("*.json")):
        try:
            p = read_sealed(f, "attempt")
            if p.get("archive_id") != aid or p.get("model") not in attempts: raise IntegrityError("attempt belongs to another collection or model")
            body = p["attempt"].get("body")
            if body and body.get("stored_in") != "response" and ("sha256" not in body or sha256_hex(rawarchive.decode_body(body)) != body["sha256"]): raise IntegrityError("body checksum mismatch")
            attempts[p["model"]].append(p["attempt"])
        except (IntegrityError, KeyError, TypeError, ValueError) as e: rejected.append({"file": f"journal/{f.name}", "reason": str(e)[:200]})
    for f in sorted((wdir / "models").glob("*.json")):
        try:
            p = read_sealed(f, "model_record")
            if p.get("archive_id") != aid or p.get("model") not in attempts: raise IntegrityError("model record belongs to another collection or model")
            _check_bodies({"models": {p["model"]: p["record"]}}); done[p["model"]] = p
        except (IntegrityError, KeyError, TypeError, ValueError) as e: rejected.append({"file": f"models/{f.name}", "reason": str(e)[:200]})
    if rejected:
        q = isolate(dirs, [wdir / r["file"] for r in rejected], "journal files failed verification", clock); res["isolated_journal_files"] = str(q)
    unfinished = sorted(f"{p.parent.name}/{p.name} ({p.stat().st_size} bytes)" for p in wdir.rglob("*.part"))
    records, states, missing = {}, {}, []
    for m in h["models"]:
        r = h["requests"][m]; rep = h["reported"][m]
        if m in done:
            records[m] = done[m]["record"]; states[m] = done[m]["state"]
            if states[m] != "finished": missing.append(f"{m}: {states[m]}")
            continue
        ns = sorted(a["attempt"] for a in attempts[m])
        if ns != list(range(1, len(ns) + 1)): missing.append(f"{m}: journaled attempts {ns} are not consecutive (a journal file is missing or was rejected)")
        rec, finished = rebuild_model(m, r, attempts[m], rep["reported"], rep["metadata_source"]); records[m] = rec
        if not attempts[m]:
            states[m] = "no_attempt_journaled"
            missing.append(f"{m}: no attempt durably journaled (not started, or interrupted before its first response was durably stored); no request will be made under this identifier")
        elif finished: states[m] = "finished"; missing.append(f"{m}: retry procedure had finished; model record not journaled (rebuilt from its attempts)")
        else: states[m] = "interrupted"; missing.append(f"{m}: interrupted after attempt {max(ns)} of at most 4; no further attempt made and none will be")
    missing.append("finalisation: the archive was not published by the collecting process")
    now = clock()
    coll = {"archive_id": aid, "status": "incomplete", "status_meaning": STATUS_MEANING, "interrupted": True, "started_utc": h["created_utc"], "models": states,
            "failures": [], "storage_failures": [], "missing_work": missing, "guarantee": GUARANTEE,
            "recovery": {"recovered_utc": rawarchive.utc_str(now), "recovered_utc_meaning": "when this recovery built the archive; not a collection time",
                         "journal_attempts_used": sum(len(v) for v in attempts.values()), "journal_model_records_used": len(done), "rejected_journal_files": rejected,
                         "unfinished_temporary_files": unfinished, "unfinished_note": "writes that never completed: their content was never durably stored and is not in this archive"}}
    record = {"schema": rawarchive.SCHEMA, "schema_version": SCHEMA_VERSION, "archive_id": aid, "site": h["site"], "provider": h["provider"], "endpoint": h["endpoint"],
              "archive_time_utc": None, "archive_time_meaning": ARCHIVE_TIME_RECOVERED, "coverage": h["coverage"],
              "collector": {"name": "pgforecast.archivestore", "stage": 3}, "collection": coll, "models": records}
    path = stage_and_publish(dirs, wdir, name, aid, record, clock, fault, writer)
    res.update(action="recovered as incomplete and published", path=str(path), collection_status="incomplete", missing_work=missing)
    res["cleanup"] = _cleanup(dirs, wdir, "incomplete")
    return res
