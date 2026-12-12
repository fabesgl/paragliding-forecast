"""Shared integrity functions for historical weather data (historical integrity Stage 3, TODO 43; local development, not used by any collector or workflow yet).

Approved basis: design/data_foundation.md E4 and E7 (one shared integrity standard, source-specific collection and storage; native formats; incremental memory-efficient
hashing; full verification at collection, transfer or change and before analysis/training; lightweight routine checks allowed with the level stated; size and modification
time are never checksum verification; new checksums do not prove the original downloads; manifest publication and recovery must never leave file and manifest inconsistent).
Design record: design/data_foundation.md G2 (as built), G5 (independent review round 1 corrections) and G6 (round 2: findings H and I).

WHAT IT GIVES
  sha256_file            incremental SHA-256 with one reusable buffer (memory ~1 MiB whatever the file size)
  Dataset                one dataset = a data root (files in their native format, any layout) + a metadata folder (default <data root>/.integrity) holding:
    manifest.<gen>.json    sealed, append-only manifest generations; each holds only the records it ADDS and names the SHA-256 of the generation before it; a path
                           recorded once is never recorded again, so an established record cannot be changed, repeated or dropped
    head.json              sealed expected-head record: the newest committed generation and its SHA-256; written before the first generation and replaced
                           atomically after each new one. A generation missing at or below the head (the newest included) is damaged history
    intents/               a sealed intent (expected name, size, SHA-256) written BEFORE a new file gets its final name
    staging/               the module's own temporary files: every new file is written here first (same file system as the data root), then hard-linked
    quarantine/            files and records isolated by recovery (moved, never deleted), each folder with reason.json
    lock                   flock: one writer or recovery at a time (POSIX, one machine)
  Dataset.publish        stream new bytes into staging/: exclusive temporary file, hashed while written, fsync, read back and re-hashed, intent, atomic hard link to the
                         final name (never overwrites), directory fsync, new manifest generation, head record, intent removed. The published file is made read-only.
                         Refused while any interrupted state is unresolved (an intent, a staging or temporary file, a pending head update): run recover() first.
  Dataset.register_existing  baseline records for files already in place (no copy, no change to the file); the record says the checksum was established later and
                         does not prove the original download. Refused while interrupted state is unresolved, like publish.
  Dataset.verify         holds the dataset lock in SHARED mode from reading the manifest to the last file check (see LOCKS), so the report describes ONE state of the
                         dataset. level "full" (size + recomputed SHA-256) or "routine" (presence + size only, every result labelled not checksum-verified). Reports separately:
                         files_checksum_verified (every selected recorded file matched), unresolved (interrupted publications, staging/temporary files, a pending
                         head update, unrecorded files when asked), checksum_verified (the COMPLETE dataset: full level, whole manifest, every file matched, nothing
                         unresolved)
  Dataset.recover        after an interruption: completes a pending head update; completes a publication only if the final file matches its intent exactly; an intent
                         whose record exists is removed only after the recorded file is re-hashed and matches (a missing or changed recorded file is reported
                         UNRESOLVED and the intent kept: recovery never changes a recorded file); an UNREADABLE intent is kept in place, with its staging file(s),
                         as an unresolved condition (it cannot say which file it belongs to, and nothing is guessed: a person resolves it, see UNREADABLE INTENTS);
                         quarantines what does not match; never adopts a file that has no intent; deterministic and idempotent; refuses to run on a damaged
                         manifest history (no silent fallback to an older generation)

LOCKS (one lock file, <metadata folder>/lock, flock; local POSIX only; the lock is held by an open file description, so two Dataset instances in ONE process exclude each
  other exactly like two processes, and a killed process releases it):
  EXCLUSIVE   publish, register_existing and recover, non-blocking: if anything else holds the lock they raise Busy at once (they never wait, so no deadlock)
  SHARED      verify (any level, complete or partial), for its whole run: many verifications may run together; they exclude publication, registration and
              recovery, which then raise Busy. A long full verification therefore makes writers retry later. verify itself raises Busy if a writer holds the lock
              (verify(timeout=seconds) polls up to that long) and never reports on a half-finished state.
  UNLOCKED    sha256_file, current(), generations(), intents(), writer_active() and the other read helpers take no lock: their answers can be stale or mixed during a
              write. Only verify() promises a consistent snapshot.
  GUARANTEE   a report from verify() describes the dataset exactly as it was throughout the run: no publication, registration or recovery (by this or any other
              process or instance) could change the manifest, the head, the intents, staging or the data files that the module itself writes. It says nothing about
              files changed by anything else that ignores the lock (a provider tool, a person): those are what verification exists to detect.
  CREATION    a dataset that did not exist when verify started is reported as generation 0 (lock = 'not needed') only if it still does not exist at the end; if a
              writer created it meanwhile the report is discarded and verification runs again under the shared lock (round 3, finding H2).
  LIMITS      verify may create the empty lock file if the metadata folder exists without one; if it cannot (read-only media) it still reports but marks
              lock = UNAVAILABLE and withholds consistent and checksum_verified. A dataset whose metadata folder does not exist yet has nothing to lock and reports
              generation 0. flock is advisory: only code that takes the lock is excluded. Not safe on network file systems.

PATHS. The data root and the metadata folder must be real directories: every component of both absolute paths, from the file-system root down, is checked with lstat
  (no symbolic link, no non-directory), at construction and again before every read, lock, publication and recovery; pass os.path.realpath() of a path that crosses a
  link on purpose. The metadata folder may be separate (any real directory), must not be the data root or contain it, and when it lies inside the data root its whole
  subtree is reserved: no data file may be published, registered or verified there. Data paths are portable relative paths checked component by component.

FAILURE STATES (interruption at each point; tests/test_integrity.py kills a real child process at every one, with flat and new nested paths)
  temporary file written in staging/  -> staging file without intent; recovery quarantines it; nothing published
  + intent written                    -> intent + staging file, no final file; recovery quarantines both; nothing published
  + final name linked                 -> final file + intent + staging name (same inode), no record; recovery re-hashes the file: equal to the intent -> recorded
                                         (basis computed_at_publication) and the redundant staging name removed (no data lost: the same inode keeps its final name);
                                         different -> file, staging name and intent quarantined, reported CORRUPT
  + manifest generation written       -> generation one beyond the head (head update pending) + intent; recovery verifies the chain, advances the head, re-hashes the
                                         recorded file and removes the intent
  + head record written               -> intent left over; recovery re-hashes the recorded file and removes the intent
TRUST BOUNDARY (what is detected and what is not): detected = a changed, resealed, renumbered, missing or extra generation, a head that does not match, generations
  without a head, a changed or missing file, interrupted state. NOT detected = someone who rewrites the whole history and the head consistently, or removes every
  manifest generation AND the head together (the dataset then looks new and unprotected), or replaces the metadata folder wholesale. The records protect against
  accidents, crashes and partial damage on a trusted machine; they are not a defence against a person with write access who means to forge them. Concurrent
  hostile manipulation of the folders (a link created between a check and its use) is not excluded.
UNREADABLE INTENTS (round 2, finding I). An intent that cannot be read, or whose seal does not match, is NEVER treated as a resolved publication: recover() reports
  "UNRESOLVED: intent ... is unreadable", leaves the intent and its staging file(s) exactly where they are (evidence kept, across restarts and repeated recoveries),
  and publish and register_existing refuse while it exists. The module does not guess the destination or the checksum, and it never touches the final file (if one
  exists it is simply not in the manifest). verify() lists the intent under interrupted_publications / unresolved and clears neither consistent nor checksum_verified.
  A person resolves it, either way (design/data_foundation.md G6 has the exact steps):
    - restore the intent: put back a copy of intents/<name>.json (backup, or the file as written); recover() then completes or quarantines the publication normally; or
    - decide it: list the files in the dataset that are not in the manifest (verify(unrecorded_glob=...)), judge what the interrupted publication left, move the
      damaged intent and the staging file(s) with its key out of intents/ and staging/ (into quarantine/, by hand), then remove an unwanted final file or register a
      wanted one deliberately with register_existing (a baseline established on an existing file: it does not prove the original download).
NOT IN SCOPE: no collector or dataset is migrated here (later stages); no download; no network; revisions (ERA5 preliminary/final, BOM corrections) are not modelled
  (a changed record is refused; revision preservation is source-specific work in later stages). Filesystem assumptions as archivestore: local POSIX, hard links,
  fsync, flock, os.replace; staging/ and the data root on the same file system (checked before publication).
"""
import datetime as dt, errno, fcntl, hashlib, json, os, re, stat, tempfile, time, uuid
from contextlib import contextmanager
from pathlib import Path

from .archivestore import canonical, durable_write, fsync_dir, write_all

CHUNK = 1 << 20
MANIFEST_SCHEMA = "altura.integrity_manifest"
INTENT_SCHEMA = "altura.integrity_intent"
HEAD_SCHEMA = "altura.integrity_head"
SCHEMA_VERSION = 2                                     # 2: delta generations + head record (round 1 corrections); version 1 metadata is refused, never converted
FULL, ROUTINE = "full", "routine"
LEVEL_MEANING = {FULL: "size and SHA-256 recomputed from every byte of the file: checksum verification",
                 ROUTINE: "presence and size only: NOT checksum verification (a same-size change, also with the modification time restored, is not detected)"}
BASIS = {"computed_at_publication": "SHA-256 computed from the bytes as they were written and read back before the file got its final name",
         "established_on_existing_file": "SHA-256 computed later from the file as it then was; it protects against later change and does NOT prove the original download was intact"}
GEN_RE = re.compile(r"^manifest\.(\d{6})\.json$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
PART_SUFFIX = ".part"
HEAD = "head.json"
SUBDIRS = ("intents", "staging", "quarantine")
POINTS = ("after_part", "after_intent", "after_link", "after_manifest", "after_head")       # publication fault points, in order


class IntegrityError(Exception):
    """A manifest, head, intent or file does not match what was recorded, or interrupted state is unresolved."""


class Busy(Exception):
    """Another writer or recovery holds the dataset lock."""


class UnsafePath(ValueError):
    """A path that is not a portable relative path, crosses a symbolic link or a non-directory, or lies in the reserved metadata namespace."""


# ---- hashing ----
def sha256_file(path, chunk=CHUNK):
    """(hex digest, bytes read). One reusable buffer: peak memory about `chunk`, whatever the file size."""
    h = hashlib.sha256(); n = 0; buf = bytearray(chunk); view = memoryview(buf)
    with open(path, "rb", buffering=0) as f:
        while True:
            k = f.readinto(buf)
            if not k: break
            h.update(view[:k]); n += k
    return h.hexdigest(), n


class _HashingWriter:
    """File-like object for Dataset.publish: every write goes to the descriptor and into the running hash; nothing is buffered here."""
    def __init__(self, fd): self.fd, self.h, self.n = fd, hashlib.sha256(), 0
    def write(self, b):
        view = memoryview(b)
        while view:
            k = os.write(self.fd, view); self.h.update(view[:k]); self.n += k; view = view[k:]
        return len(b)


# ---- paths ----
def path_problem(rel):
    """Why `rel` is not a portable relative path (POSIX separators, no '.', '..', empty component, NUL, backslash, drive letter, absolute), or None."""
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return f"not a portable relative path: {rel!r}"
    if any(p in ("", ".", "..") for p in rel.split("/")): return f"path has an empty, '.' or '..' component: {rel!r}"
    return None


def resolve(root, rel, create_parents=False):
    """root + portable relative path. Every component below the root is checked with lstat (no symbolic link, parents must be real directories);
    missing parents are created one at a time only when create_parents. The final file may be absent."""
    why = path_problem(rel)
    if why: raise UnsafePath(why)
    parts = rel.split("/"); cur = str(root)
    for i, p in enumerate(parts):
        cur = os.path.join(cur, p); last = i == len(parts) - 1
        try: st = os.lstat(cur)
        except FileNotFoundError:
            if last: break
            if not create_parents: break
            os.mkdir(cur); continue
        except NotADirectoryError: raise UnsafePath(f"a path component is a file, not a directory: {rel!r}") from None
        if stat.S_ISLNK(st.st_mode): raise UnsafePath(f"symbolic link in path: {rel!r}")
        if not last and not stat.S_ISDIR(st.st_mode): raise UnsafePath(f"a path component is not a directory: {rel!r}")
    return Path(cur)


def real_dir(path, create=False):
    """Check an ABSOLUTE directory path component by component from the file-system root with lstat: no symbolic link, nothing that is not a directory.
    Returns True if it exists; False if a component is missing and not `create`; with `create`, missing components are made one at a time."""
    p = Path(path)
    if not p.is_absolute(): raise UnsafePath(f"not an absolute path: {path}")
    cur = Path(p.anchor)
    for part in p.parts[1:]:
        cur = cur / part
        try: st = os.lstat(cur)
        except FileNotFoundError:
            if not create: return False
            os.mkdir(cur); st = os.lstat(cur)
        except NotADirectoryError: raise UnsafePath(f"{p}: a component above {cur} is not a directory") from None
        if stat.S_ISLNK(st.st_mode): raise UnsafePath(f"{p}: {cur} is a symbolic link")
        if not stat.S_ISDIR(st.st_mode): raise UnsafePath(f"{p}: {cur} is not a directory")
    return True


def utc_now(): return dt.datetime.now(dt.UTC)
def iso(t): return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
def _key(rel): return hashlib.sha256(rel.encode()).hexdigest()[:32]


# ---- sealed small JSON ----
def _seal(schema, body):
    return {"schema": schema, "schema_version": SCHEMA_VERSION, **body, "body_sha256": hashlib.sha256(canonical(body)).hexdigest()}


def _unseal(data, schema, where):
    try: d = json.loads(data)
    except (ValueError, UnicodeDecodeError) as e: raise IntegrityError(f"{where}: unreadable ({type(e).__name__})") from None
    if not isinstance(d, dict) or d.get("schema") != schema or d.get("schema_version") != SCHEMA_VERSION: raise IntegrityError(f"{where}: not a {schema} version {SCHEMA_VERSION} file")
    body = {k: v for k, v in d.items() if k not in ("schema", "schema_version", "body_sha256")}
    if hashlib.sha256(canonical(body)).hexdigest() != d.get("body_sha256"): raise IntegrityError(f"{where}: seal does not match its content")
    return body


def _check_record(rel, r, where):
    if (not isinstance(r, dict) or r.get("path") != rel or r.get("algorithm") != "sha256" or not isinstance(r.get("sha256"), str) or not HEX64.match(r["sha256"])
            or type(r.get("bytes")) is not int or r["bytes"] < 0 or r.get("basis") not in BASIS or path_problem(rel)):
        raise IntegrityError(f"{where}: malformed record for {rel!r}")


def _regular(p, where):
    """lstat a metadata file: it must be a regular file (never a link, folder or device)."""
    st = os.lstat(p)
    if not stat.S_ISREG(st.st_mode): raise IntegrityError(f"{where}: not a regular file")
    return st


class Dataset:
    def __init__(self, data_root, meta_dir=None, clock=utc_now):
        self.root = Path(os.path.abspath(data_root)); self.clock = clock
        self.meta = Path(os.path.abspath(meta_dir)) if meta_dir is not None else self.root / ".integrity"
        if self.meta == self.root or self.root.is_relative_to(self.meta): raise UnsafePath(f"the metadata folder {self.meta} must not be the data root or contain it")
        self.reserved = self.meta.relative_to(self.root).as_posix() if self.meta.is_relative_to(self.root) else None
        if not real_dir(self.root): raise UnsafePath(f"data root {self.root} does not exist")
        self._check_roots(create=False)

    # ---- folders, reserved namespace and lock ----
    def _check_roots(self, create):
        """Data root and metadata folder are real directories (every component, from '/'); the metadata subfolders too. Returns whether the metadata folder exists."""
        if not real_dir(self.root): raise UnsafePath(f"data root {self.root} does not exist")
        if not real_dir(self.meta, create=create): return False
        for s in SUBDIRS:
            p = self.meta / s
            try: st = os.lstat(p)
            except FileNotFoundError:
                if create: os.mkdir(p)
                continue
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode): raise UnsafePath(f"{p} is a symbolic link or not a directory")
        return True

    def is_reserved(self, rel):
        return self.reserved is not None and (rel == self.reserved or rel.startswith(self.reserved + "/"))

    def _check_rel(self, rel):
        """A data path: portable, and never inside the metadata namespace. Checked before anything is created."""
        why = path_problem(rel)
        if why: raise UnsafePath(why)
        if self.is_reserved(rel): raise UnsafePath(f"{rel!r} is inside the integrity metadata folder {self.reserved!r}: reserved, never data")

    @contextmanager
    def lock(self):
        self._check_roots(create=True)
        fd = os.open(self.meta / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode): raise UnsafePath(f"{self.meta / 'lock'} is not a regular file")
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise Busy(f"{self.meta} is locked by another writer or recovery") from None
            yield
        finally: os.close(fd)

    @contextmanager
    def _shared_lock(self, timeout=0.0):
        """SHARED lock for verify(): yields the lock state, 'shared' | 'not needed: no metadata folder' | 'UNAVAILABLE: <why>'. Raises Busy if a writer (publish,
        register_existing, recover) holds the exclusive lock and does not let go within `timeout` seconds (0 = do not wait). Never blocks without a limit."""
        if not self._check_roots(create=False): yield "not needed: no metadata folder (nothing recorded yet)"; return
        lp = self.meta / "lock"; fd = None; why = None
        try: fd = os.open(lp, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            try: fd = os.open(lp, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)          # the one thing verify may create: the empty lock file
            except OSError as e: why = f"the lock file does not exist and cannot be created ({e.strerror})"
        except OSError as e:
            if e.errno == errno.ELOOP: raise UnsafePath(f"{lp} is a symbolic link") from None
            why = f"the lock file cannot be opened ({e.strerror})"
        if fd is None: yield f"UNAVAILABLE: {why}"; return
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode): raise UnsafePath(f"{lp} is not a regular file")
            deadline = time.monotonic() + max(0.0, float(timeout))
            while True:
                try: fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB); break
                except BlockingIOError:
                    if time.monotonic() >= deadline: raise Busy(f"verification not performed: a publication, registration or recovery holds the lock of {self.meta}") from None
                    time.sleep(0.02)
            yield "shared"
        finally: os.close(fd)

    # ---- manifest generations and head ----
    def generations(self):
        """[(generation, path)] in order. Every name in the metadata folder that looks like a manifest must parse as one and be a regular file."""
        if not self._check_roots(create=False): return []
        out = []
        for p in self.meta.iterdir():
            m = GEN_RE.match(p.name)
            if m: _regular(p, p.name); out.append((int(m.group(1)), p))
            elif p.name.startswith("manifest."): raise IntegrityError(f"{p.name}: unexpected name in the manifest folder")
        return sorted(out)

    def _read_head(self):
        p = self.meta / HEAD
        try: _regular(p, HEAD)
        except FileNotFoundError: return None
        b = _unseal(p.read_bytes(), HEAD_SCHEMA, HEAD); g, s = b.get("generation"), b.get("manifest_sha256")
        if type(g) is not int or g < 0 or (s is not None if g == 0 else not (isinstance(s, str) and HEX64.match(s))): raise IntegrityError(f"{HEAD}: malformed")
        return b

    def _write_head(self, gen, sha):
        """Replace head.json atomically (temporary file, fsync, read-back, os.replace, directory fsync). The head is the one metadata file that is replaced."""
        data = canonical(_seal(HEAD_SCHEMA, {"generation": gen, "manifest_sha256": sha}))
        fd, tmp = tempfile.mkstemp(dir=self.meta, prefix="." + HEAD + ".", suffix=PART_SUFFIX)
        try:
            try: write_all(fd, data); os.fsync(fd)
            finally: os.close(fd)
            if Path(tmp).read_bytes() != data: raise IntegrityError(f"read-back of {HEAD} does not match the bytes written")
            os.chmod(tmp, 0o444); os.replace(tmp, self.meta / HEAD); fsync_dir(self.meta)
        finally:
            try: os.unlink(tmp)
            except FileNotFoundError: pass

    def _history(self):
        """(generation, records, SHA-256 of the newest generation, head_update_pending) after checking the WHOLE history: every generation sealed, numbered 1..N
        without gaps, each naming the SHA-256 of the one before, no path recorded twice, the running record count, and the head record: N == head (its SHA-256
        must match) or N == head + 1 (a publication was interrupted after its generation and before the head update: pending, completed by recover()).
        A new dataset has no generations and no head (or a head at 0). Any other state raises IntegrityError: no silent fallback."""
        gens = self.generations(); head = self._read_head()
        if head is None:
            if gens: raise IntegrityError(f"{len(gens)} manifest generation(s) but no head record ({HEAD}): damaged integrity history (the head was removed, or the metadata predates head records)")
            return 0, {}, None, False
        recs, shas, prev = {}, [], None
        for i, (g, p) in enumerate(gens, 1):
            if g != i: raise IntegrityError(f"manifest history incomplete: generation {i} missing (found {g})")
            data = p.read_bytes(); body = _unseal(data, MANIFEST_SCHEMA, p.name)
            if body.get("generation") != g or body.get("previous_sha256") != prev: raise IntegrityError(f"{p.name}: does not continue generation {g - 1}")
            add = body.get("added")
            if not isinstance(add, dict) or not add: raise IntegrityError(f"{p.name}: added records missing")
            for rel, r in add.items():
                _check_record(rel, r, p.name)
                if rel in recs: raise IntegrityError(f"{p.name}: {rel!r} was already recorded in an earlier generation: an established record is never changed or repeated")
            recs.update(add)
            if body.get("record_count") != len(recs): raise IntegrityError(f"{p.name}: record count {body.get('record_count')} does not match the history ({len(recs)})")
            prev = hashlib.sha256(data).hexdigest(); shas.append(prev)
        n, h = len(gens), head["generation"]
        if n < h: raise IntegrityError(f"manifest generation(s) {n + 1}..{h} missing: the head record names generation {h} but only {n} exist (committed generations were removed)")
        if n > h + 1: raise IntegrityError(f"{n - h} manifest generations beyond the head record (generation {h}): damaged history")
        if head["manifest_sha256"] != (shas[h - 1] if h else None): raise IntegrityError(f"generation {h} does not match the head record (replaced or edited)")
        return n, recs, prev, n == h + 1

    def current(self):
        """(generation, records, file SHA-256) of the newest valid generation (including one whose head update is pending; verify reports that, recover completes it)."""
        return self._history()[:3]

    def _publish_generation(self, add, fault=None):
        """New generation = the records in `add` that are not recorded yet (a recorded path must be identical: an established baseline is never replaced).
        Writes the head at 0 before the very first generation, the generation (durable_write: temporary file, fsync, read-back, link never overwriting), then the head."""
        fault = fault or (lambda point: None)
        gen, recs, prev, pending = self._history()
        if pending: raise IntegrityError("a head record update is pending: run recover() first")
        for rel, r in add.items():
            if rel in recs and recs[rel] != r: raise IntegrityError(f"{rel!r} is already recorded with another checksum: an established baseline is never replaced")
        new = {k: v for k, v in add.items() if k not in recs}
        if not new: return gen
        if self._read_head() is None: self._write_head(0, None)
        body = {"generation": gen + 1, "previous_sha256": prev, "created_utc": iso(self.clock()), "added": dict(sorted(new.items())), "record_count": len(recs) + len(new)}
        name = f"manifest.{gen + 1:06d}.json"; sha = durable_write(self.meta, name, canonical(_seal(MANIFEST_SCHEMA, body)))
        os.chmod(self.meta / name, 0o444)
        fault("after_manifest")
        self._write_head(gen + 1, sha)
        return gen + 1

    # ---- intents, staging and unresolved state ----
    def _intent_path(self, rel): return self.meta / "intents" / (_key(rel) + ".json")

    def intents(self):
        """{intent file: intent body or IntegrityError} for every intent present."""
        d = self.meta / "intents"
        if not d.is_dir(): return {}
        out = {}
        for p in sorted(d.iterdir()):
            if p.name.startswith("."): continue                  # durable_write's own temporary files (reported by _stale_parts)
            try:
                _regular(p, p.name); b = _unseal(p.read_bytes(), INTENT_SCHEMA, p.name); _check_record(b.get("path"), b.get("record"), p.name); out[p] = b
            except (IntegrityError, OSError, TypeError) as e: out[p] = IntegrityError(str(e))
        return out

    def _stale_parts(self):
        """The module's own leftovers of an interrupted write, relative to the metadata folder: EVERY entry of staging/ (only publish writes there) and the
        temporary files of durable_write / the head replacement in the metadata folder and intents/. Files elsewhere in the data root are never touched."""
        if not self._check_roots(create=False): return []
        out = []
        for d, pre in ((self.meta, ""), (self.meta / "intents", "intents/")):
            if d.is_dir(): out += [pre + p.name for p in d.iterdir() if p.name.startswith(".") and p.name.endswith(PART_SUFFIX)]
        st = self.meta / "staging"
        if st.is_dir(): out += ["staging/" + p.name for p in st.iterdir()]
        return sorted(out)

    def _unresolved(self, head_pending, unrecorded=()):
        """Every unresolved integrity condition, as sentences (deterministic order)."""
        out = [f"interrupted publication: {v['path']}" if isinstance(v, dict) else
               f"UNREADABLE publication intent intents/{k.name} ({v}): the publication it belongs to cannot be identified and is NOT resolved; "
               f"nothing is guessed and nothing is removed; resolve by hand (design/data_foundation.md G6)" for k, v in self.intents().items()]
        out += [f"temporary file of an interrupted write: {s}" for s in self._stale_parts()]
        if head_pending: out.append("head record update pending: the newest manifest generation is not yet named by the head")
        out += [f"file not in the manifest: {u}" for u in unrecorded]
        return out

    def _refuse_if_unresolved(self, what):
        _, _, _, pending = self._history()
        u = self._unresolved(pending)
        if u: raise IntegrityError(f"{what} refused: unresolved interrupted state ({'; '.join(u)}): run recover() first")

    def _quarantine(self, paths, reason):
        q = self.meta / "quarantine" / f"{self.clock().astimezone(dt.UTC).strftime('%Y%m%dT%H%M%S.%fZ')}_{uuid.uuid4()}"; os.mkdir(q); moved = []
        for p in paths:
            p = Path(p)
            if os.path.lexists(p):
                dst = q / p.name
                if os.path.lexists(dst): dst = q / f"{uuid.uuid4().hex[:8]}_{p.name}"
                os.rename(p, dst); moved.append(str(p)); fsync_dir(p.parent)
        durable_write(q, "reason.json", canonical({"reason": reason, "moved": moved, "isolated_utc": iso(self.clock())})); fsync_dir(q.parent)
        return q

    # ---- publication ----
    def publish(self, rel, write, fault=None):
        """Create the NEW file root/rel from `write(fh)` (fh.write(bytes) streams; memory is the caller's chunk size) and record it. Returns the record.
        Refuses an existing name, an already recorded path, a reserved path and any unresolved interrupted state. `fault(point)` is a test hook (POINTS)."""
        fault = fault or (lambda point: None)
        self._check_rel(rel)
        with self.lock():
            self._refuse_if_unresolved(f"publication of {rel!r}")
            gen, recs, _ = self.current()
            if rel in recs: raise FileExistsError(f"{rel!r} is already recorded")
            dest = resolve(self.root, rel)
            if os.path.lexists(dest): raise FileExistsError(f"{rel!r} exists; publication never overwrites")
            staging = self.meta / "staging"
            if os.stat(staging).st_dev != os.stat(self.root).st_dev:
                raise UnsafePath(f"publication needs the metadata folder on the data root's file system (hard link from {staging}); registration and verification do not")
            ip = self._intent_path(rel)
            fd, tmp = tempfile.mkstemp(dir=staging, prefix=_key(rel) + ".", suffix=PART_SUFFIX)
            try:
                try:
                    w = _HashingWriter(fd); write(w); os.fsync(fd)
                finally: os.close(fd)
                fsync_dir(staging)
                fault("after_part")
                back, n = sha256_file(tmp)
                if back != w.h.hexdigest() or n != w.n: raise IntegrityError(f"read-back of {rel!r} does not match the bytes written")
                rec = {"path": rel, "algorithm": "sha256", "sha256": back, "bytes": n, "recorded_utc": iso(self.clock()), "basis": "computed_at_publication"}
                durable_write(ip.parent, ip.name, canonical(_seal(INTENT_SCHEMA, {"path": rel, "record": rec})))
                try:
                    fault("after_intent")
                    os.chmod(tmp, 0o444)
                    dest = resolve(self.root, rel, create_parents=True)      # parent folders are made only now, after the intent records the publication
                    os.link(tmp, dest)                                      # atomic; FileExistsError if the name appeared meanwhile: never overwrites
                except BaseException:                                       # failed in this process before the final name existed: nothing was published, the intent goes
                    os.unlink(ip); fsync_dir(ip.parent); raise
                d = dest.parent
                while True:                                                 # the new name and any folders made for it are durable
                    fsync_dir(d)
                    if d == self.root: break
                    d = d.parent
                fault("after_link")
            finally:
                try: os.unlink(tmp); fsync_dir(staging)
                except FileNotFoundError: pass
            self._publish_generation({rel: rec}, fault); fault("after_head")
            os.unlink(ip); fsync_dir(ip.parent)
            return rec

    def register_existing(self, rels, note=None):
        """Baseline records for files already in the data root (read only: the files are not copied, moved or changed). Returns {rel: record}.
        A path already recorded must still match its record (otherwise IntegrityError; the baseline is never replaced). Refused while interrupted state is unresolved."""
        rels = list(rels)
        for rel in rels: self._check_rel(rel)
        with self.lock():
            self._refuse_if_unresolved("registration")
            _, recs, _ = self.current(); add = {}
            for rel in rels:
                p = resolve(self.root, rel); st = os.lstat(p)
                if not stat.S_ISREG(st.st_mode): raise UnsafePath(f"{rel!r} is not a regular file")
                h, n = sha256_file(p)
                r = {"path": rel, "algorithm": "sha256", "sha256": h, "bytes": n, "recorded_utc": iso(self.clock()), "basis": "established_on_existing_file"}
                if note: r["note"] = str(note)
                if rel in recs:
                    if (recs[rel]["sha256"], recs[rel]["bytes"]) != (h, n): raise IntegrityError(f"{rel!r} no longer matches its established record; the baseline is not replaced")
                    continue
                add.setdefault(rel, r)
            self._publish_generation(add); return {**{k: recs[k] for k in rels if k in recs}, **add}

    # ---- verification ----
    def writer_active(self):
        """True while a publication, registration or recovery holds the EXCLUSIVE lock (a shared verification does not count). Unlocked helper: the answer may be
        stale a moment later. verify() does not need it: it holds the shared lock itself, so its findings are never transient."""
        if not self._check_roots(create=False): return False
        lp = self.meta / "lock"
        try: fd = os.open(lp, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError: return False
        try:
            try: fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError: return True
            fcntl.flock(fd, fcntl.LOCK_UN); return False
        finally: os.close(fd)

    def _file_state(self, rel, r, level):
        if self.is_reserved(rel): return "unsafe_path"
        try: p = resolve(self.root, rel); st = os.lstat(p)
        except UnsafePath: return "unsafe_path"
        except FileNotFoundError: return "missing"
        if not stat.S_ISREG(st.st_mode): return "not_regular_file"
        if st.st_size != r["bytes"]: return "size_mismatch"
        if level == ROUTINE: return "size_matches_not_checksum_verified"
        h, n = sha256_file(p); return "ok" if (h, n) == (r["sha256"], r["bytes"]) else "checksum_mismatch"

    def verify(self, level=FULL, only=None, unrecorded_glob=None, timeout=0.0):
        """Report (dict, deterministic, no clock values) on ONE state of the dataset: the shared lock (see LOCKS) is held from reading the manifest to the last file check,
        so no publication, registration or recovery can change what is being checked. Raises Busy if one of them is running (wait up to `timeout` seconds with
        timeout=...). level FULL: size and SHA-256 recomputed; ROUTINE: presence and size only, never called checksum-verified. `only` = a partial selection (still taken
        under the lock). files_checksum_verified: every SELECTED recorded file matched at the full level. checksum_verified: the COMPLETE dataset (full level, the whole
        manifest, every file matched, nothing unresolved, lock held). `unrecorded_glob` (e.g. '*.nc'): also list matching files under the data root that are not in the
        manifest (an unresolved condition). `lock` says how the lock was held; with lock UNAVAILABLE (read-only media) consistent and checksum_verified are withheld.
        A damaged manifest history raises IntegrityError."""
        if level not in LEVEL_MEANING: raise ValueError(f"unknown level {level!r}")
        for attempt in (1, 2):
            rep = self._verify_locked(level, only, unrecorded_glob, timeout)
            # Creation race (round 3, H2): "not needed" means no lock was taken because no metadata folder existed. If one exists NOW, a writer created the dataset
            # meanwhile and this report may mix states: discard it and verify again, this time under the real shared lock (the folder will exist, so attempt 2 locks).
            if not rep["lock"].startswith("not needed") or not self._check_roots(create=False): return rep
        raise AssertionError("unreachable: the second attempt always has a metadata folder")   # a folder cannot vanish (the module never deletes it)

    def _verify_locked(self, level, only, unrecorded_glob, timeout):
        with self._shared_lock(timeout) as lock:
            gen, recs, _, head_pending = self._history(); sel = sorted(recs) if only is None else sorted(only); files = {}
            for rel in sel:
                r = recs.get(rel); files[rel] = "not_in_manifest" if r is None else self._file_state(rel, r, level)
            good = {"ok", "size_matches_not_checksum_verified"}
            pending = {str(k.name): (v["path"] if isinstance(v, dict) else f"UNREADABLE: {v}") for k, v in self.intents().items()}
            stale = self._stale_parts()
            unrec = sorted(str(p.relative_to(self.root)) for p in self.root.rglob(unrecorded_glob) if p.is_file() and self.meta not in p.parents
                           and not p.name.startswith(".") and str(p.relative_to(self.root)) not in recs) if unrecorded_glob else None
            bad = {k: v for k, v in files.items() if v not in good}
            unresolved = self._unresolved(head_pending, unrec or ())
            held = not lock.startswith("UNAVAILABLE")
            rep = {"level": level, "level_meaning": LEVEL_MEANING[level], "generation": gen, "head_update_pending": head_pending, "selection": "complete" if only is None else "partial",
                   "lock": lock, "files": files, "failed": bad, "checked": len(files), "interrupted_publications": pending, "stale_temporary_files": stale, "unresolved": unresolved}
            if unrec is not None: rep["unrecorded_files"] = unrec
            rep["consistent"] = held and not bad and not unresolved
            rep["files_checksum_verified"] = level == FULL and not bad and bool(files)
            rep["checksum_verified"] = held and rep["files_checksum_verified"] and only is None and gen > 0 and not unresolved
            return rep

    # ---- recovery ----
    def recover(self):
        """Bring the dataset back to a consistent state after an interruption. Returns a list of actions (strings, deterministic order). Idempotent.
        Never adopts a file without an intent; never changes a recorded file; never falls back to an older manifest; never deletes data (isolated items go to
        quarantine/; the only names removed are intents that are resolved and a staging name that is a second link to a verified recorded file).
        An action starting 'UNRESOLVED' needs a person; it is repeated, unchanged, by every later recovery until the condition is resolved. That covers a recorded
        file that is missing or changed and an UNREADABLE intent (kept in place with its staging files; see UNREADABLE INTENTS in the module docstring).
        Raises Busy at once if anything else holds the lock (including a running verification)."""
        acts = []
        with self.lock():
            gen, recs, sha, pending = self._history()            # raises on a damaged history: a person must decide
            if pending: self._write_head(gen, sha); acts.append(f"completed head record: generation {gen}")
            done, kept = set(), set()                             # (device, inode) of recorded files verified now; intent keys kept
            for p, b in self.intents().items():
                if isinstance(b, IntegrityError):
                    key = p.name[:-len(".json")] if p.name.endswith(".json") else p.name; kept.add(key)
                    staged = sorted("staging/" + x.name for x in (self.meta / "staging").glob(key + ".*" + PART_SUFFIX))
                    acts.append(f"UNRESOLVED: intent intents/{p.name} is unreadable ({b}); kept untouched with its staging file(s) {staged or 'none'}; "
                                f"the file it belongs to cannot be identified (nothing is guessed, no file is touched); resolve by hand: design/data_foundation.md G6")
                    continue
                rel, want = b["path"], b["record"]; dest = resolve(self.root, rel); key = p.name[:-len(".json")]
                staged = sorted((self.meta / "staging").glob(key + ".*" + PART_SUFFIX))
                st = os.lstat(dest) if os.path.lexists(dest) else None
                found = sha256_file(dest) if st is not None and stat.S_ISREG(st.st_mode) else (None, None)
                if rel in recs:
                    if (recs[rel]["sha256"], recs[rel]["bytes"]) != (want["sha256"], want["bytes"]): raise IntegrityError(f"intent for {rel!r} disagrees with its manifest record")
                    if found == (want["sha256"], want["bytes"]):
                        done.add((st.st_dev, st.st_ino)); os.unlink(p); fsync_dir(p.parent); acts.append(f"already recorded, file verified: removed intent for {rel}")
                    else:
                        what = "missing" if st is None else "not a regular file" if found == (None, None) else f"changed (found {found[0]} / {found[1]} bytes)"
                        kept.add(key); acts.append(f"UNRESOLVED: {rel} is recorded but its file is {what}; intent kept; recovery never changes a recorded file")
                    continue
                if st is None:
                    self._quarantine([*staged, p], f"publication of {rel} interrupted before the final name existed"); acts.append(f"not published (interrupted): {rel}"); continue
                if found == (want["sha256"], want["bytes"]):
                    self._publish_generation({rel: want}); os.unlink(p); fsync_dir(p.parent); acts.append(f"completed: recorded {rel}")
                    done.add((st.st_dev, st.st_ino)); _, recs, _ = self.current()
                else:
                    self._quarantine([dest, *staged, p], f"{rel} does not match its intent (expected {want['sha256']} / {want['bytes']} bytes, found {found[0]} / {found[1]})")
                    acts.append(f"CORRUPT: {rel} did not match its intent; quarantined")
            for s in self._stale_parts():
                sp = self.meta / s
                if s.startswith("staging/") and s[len("staging/"):].split(".", 1)[0] in kept: continue      # belongs to an UNRESOLVED intent: left as it is
                try: sst = os.lstat(sp)
                except FileNotFoundError: continue
                if s.startswith("staging/") and stat.S_ISREG(sst.st_mode) and (sst.st_dev, sst.st_ino) in done:
                    os.unlink(sp); fsync_dir(sp.parent); acts.append(f"removed the staging name of a verified recorded file: {s}")
                else:
                    self._quarantine([sp], "temporary file of an interrupted write"); acts.append(f"quarantined temporary file {s}")
        return acts
