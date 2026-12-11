"""Collection-integrity Stage 4 (LOCAL ONLY, not deployed): the forecast-archive source table reads every archive format and respects every integrity control.

Formats (one reader each, one common row shape; the original files are only read, never changed):
  hist  the original merged files `forecast_archive/*.json.gz` (daily job; local-time strings, ONE fixed UTC offset per response, `fetched_utc` = request COMMENCEMENT)
  v1/v2 Stage 1/2 raw archives `<out>/stage1/raw_archive_v1/*.json.gz` (per-model responses, UTC; read with rawarchive.read_record, values aligned by rawalign)
  v3    Stage 3 archives `<out>/stage3/raw_archive_v3/*.json.gz` (read ONLY through archivestore.read_verified; values aligned by rawalign)
Identity: `source_id` = `hist:<file>` | `v1:<archive_time_utc>` | `v2:<archive_time_utc>` | `v3:<archive_id>`; the prefix keeps the namespaces apart, a second file with the same
id and different bytes is a COLLISION (rejected and reported, never silently overwritten).

Times (all UTC; none is ever estimated):
  issue_time_utc            CONFIRMED issue time: only a stage record that itself carries a valid `confirmed_issue_time_utc`; otherwise NULL (always NULL today)
  reported_issue_time_utc   what the separately fetched model metadata said (model_runs / reported_init_time); NOT proof the values came from that run; only for hours at or after it
  reported_available_utc    the metadata's reported availability time (never receipt)
  request_start_utc         when the request began (hist: `fetched_utc`, which is request commencement)
  response_complete_utc     when the chosen response had been fully received (stage records only; NULL for hist: receipt time is unknown, never estimated)
  Both precise stamps keep microseconds so a response cannot cross a cutoff by rounding. `retrieved_at_utc` keeps the older second-precision meaning and is never used for gating.
Daylight saving: Open-Meteo labels a whole response with the UTC offset in force at request time, so hist times are converted with that FIXED recorded offset
(utc = local - utc_offset_seconds), checked to be consecutive hours and a plausible offset for the site zone; a missing, malformed or inconsistent offset rejects the file
(reported, not guessed). Stage records are already UTC (rawalign).

Verification (`gate`): evaluated on EVERY read, never remembered from the import. A source is BLOCKED (rows kept, never served) when: its file is gone or its bytes differ from what was imported; a v3
archive no longer passes archivestore.read_verified; its Stage 2 assessment carries `source_verification` or cannot be read; the monitoring state lists it as suspended;
the monitoring state cannot be read or its `reconciliation` marker says reconciliation is incomplete (then every version 1-3 source is blocked, because which of them are affected cannot be established;
`hist` files are not covered by Stage 2 and stay active). Nothing is reinstated automatically. A recovered `incomplete` v3 archive that verifies is NOT blocked: its completed model responses are valid data."""
import datetime as dt, gzip, hashlib, json, os, re
from pathlib import Path
from zoneinfo import ZoneInfo

from . import archivestore, covmonitor, rawalign, rawarchive, sourcetables as ST

CONFIRMED_COLS = ("issue_time_utc",)
STAGE_KINDS = ("v1", "v2", "v3")
# a block seen on the source itself (not a gap in the evidence) is held until a person clears it: restoring the file never reinstates it (Stage 4 correction C)
PERSISTENT = frozenset({"source_missing", "source_unreadable", "source_changed", "source_failed_verification", "checksum_disagreement", "identity_disagreement", "stage2_flagged", "monitoring_suspended", "coverage_day_invalid"})
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# the only timestamp shape accepted: ISO date and time with an explicit zone (what the collectors write); a date alone, a time with no zone, basic format, a space separator or trailing text is malformed
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$")      # real clock values only (Python would read T24:00 as the next midnight)
TIME_DESCRIPTION = {"hist": "fixed recorded utc_offset_seconds", "stage": "UTC"}


class SourceProblem(Exception):
    """A source file cannot be turned into rows without guessing (reported; the file is not ingested)."""


def sha256_file(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _strict(s):
    """(aware UTC datetime or None, problem or None). Only STAMP_RE shapes are accepted and the value must be a real date and time; nothing is ever read as UTC by default."""
    if s is None: return None, None
    if not isinstance(s, str): return None, f"non-text time {s!r}"
    if not s.strip(): return None, f"empty time {s!r}"
    s = s.strip()
    if not STAMP_RE.match(s): return None, f"malformed time {s!r} (needs a date, a time and a zone)"
    try: t = dt.datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s).astimezone(dt.UTC)
    except (ValueError, TypeError, OverflowError): return None, f"unparsable or out-of-range time {s!r}"          # e.g. 0001-01-01T00:00+05:00 does not exist in UTC
    return t, None


def safe_stamp(s):
    """(UTC stamp 'YYYY-MM-DDTHH:MM:SSZ' or None, problem or None). Missing gives (None, None); anything malformed gives (None, problem); an explicit offset is respected; never raises, never guesses."""
    t, p = _strict(s); return (ST.iso_z(t), None) if t else (None, p)


def precise_stamp(s):
    """Like safe_stamp but keeps microseconds ('YYYY-MM-DDTHH:MM:SS.ffffffZ')."""
    t, p = _strict(s); return (f"{t.year:04d}" + t.strftime("-%m-%dT%H:%M:%S.%fZ"), None) if t else (None, p)      # same shape as rawarchive.utc_str, year always four digits


def _flag(name, problem): return name + ("_empty" if problem and problem.startswith("empty") else "_malformed")


def _obj(x):
    """(x if it is an object else {}, True when x was present but not an object)."""
    return (x, False) if isinstance(x, dict) else ({}, x is not None)


# ------------------------------------------------------------------ daylight saving
def allowed_offsets(first_local, tz=ST.ARCHIVE_TZ):
    """The UTC offsets (seconds) the site zone uses in the year of `first_local`: standard time and daylight time."""
    z = ZoneInfo(tz); y = dt.datetime.fromisoformat(first_local).year
    return {int(dt.datetime(y, m, 15, 12, tzinfo=z).utcoffset().total_seconds()) for m in (1, 7)}


def fixed_offset_hours_to_utc(stamps, offset_seconds, tz=ST.ARCHIVE_TZ):
    """Hourly local strings that carry ONE fixed offset (how Open-Meteo labels a response) -> UTC stamps. Rejects (SourceProblem): a non-integer or implausible offset, strings that are not
    consecutive whole hours (a repeated or skipped hour means the labelling is not what is assumed), unparsable strings."""
    if type(offset_seconds) is not int: raise SourceProblem(f"utc_offset_seconds missing or not an integer: {offset_seconds!r}")
    if not stamps: return []
    try: naive = [dt.datetime.fromisoformat(s) for s in stamps]
    except (ValueError, TypeError) as e: raise SourceProblem(f"unparsable local time string ({type(e).__name__})") from None
    if any(n.tzinfo is not None for n in naive): raise SourceProblem("a time string carries its own offset in a response with a fixed utc_offset_seconds")
    if offset_seconds not in allowed_offsets(stamps[0], tz): raise SourceProblem(f"utc_offset_seconds {offset_seconds} is not an offset of {tz} in {naive[0].year}")
    for i in range(1, len(naive)):
        if naive[i] - naive[i - 1] != dt.timedelta(hours=1): raise SourceProblem(f"hour {i}: {stamps[i]!r} does not follow {stamps[i - 1]!r} by one hour; not a consecutive hourly series")
    off = dt.timedelta(seconds=offset_seconds)
    try: return [ST.iso_z((n - off).replace(tzinfo=dt.UTC)) for n in naive]
    except OverflowError: raise SourceProblem("a time string is outside the range of dates") from None


# ------------------------------------------------------------------ readers -> rows
COLS = ("source_id", "archive_file", "schema_version", "point_key", "model", "valid_time_utc", "issue_time_utc", "issue_time_source", "reported_issue_time_utc",
        "reported_issue_source", "reported_available_utc", "request_start_utc", "response_complete_utc", "retrieved_at_utc", "point_class", "time_basis", "flags")


def _row(meta, point, model, valid, values, **kw):
    r = {"source_id": meta["source_id"], "archive_file": meta["archive_file"], "schema_version": meta["schema_version"], "point_key": point, "model": model, "valid_time_utc": valid,
         "issue_time_utc": None, "issue_time_source": None, "reported_issue_time_utc": None, "reported_issue_source": None, "reported_available_utc": None, "request_start_utc": None,
         "response_complete_utc": None, "retrieved_at_utc": None, "point_class": None, "time_basis": None, "flags": None}
    r.update(kw); r["values"] = values; return r


def _reported(run):
    """(init stamp, available stamp, status, flags) from one model_runs entry; every malformed part is NULL and flagged, never fatal."""
    flags = []
    if run is None: return None, None, None, flags
    if not isinstance(run, dict): return None, None, None, ["metadata_record_not_an_object"]
    init, p1 = safe_stamp(run.get("run_init_utc")); avail, p2 = safe_stamp(run.get("available_utc"))
    if p1: flags.append(_flag("reported_init", p1))
    if p2: flags.append(_flag("reported_available", p2))
    st = run.get("status")
    if st not in (None, "newest"): flags.append(f"status_{st}")
    return init, avail, st, flags


def read_historical(path, meta):
    """Rows of one original merged archive file. Raises SourceProblem (not ingested) when its times cannot be established; malformed METADATA never discards weather values."""
    with gzip.open(path) as fh: d = json.loads(fh.read())
    if not isinstance(d, dict) or "points" not in d or "response" not in d or len(d["points"]) != len(d["response"]): raise SourceProblem("not an original forecast_archive file (points/response missing or of different length)")
    started, p = precise_stamp(d.get("fetched_utc")); retrieved = ST.norm_stamp(started) if started else None
    flags0 = ["fetched_utc_" + ("missing" if p is None else "malformed")] if not started else []
    runs = d.get("model_runs") if isinstance(d.get("model_runs"), dict) else {}
    if d.get("model_runs") is not None and not isinstance(d.get("model_runs"), dict): flags0.append("model_runs_not_an_object")
    rows, unknown = [], set()
    for point, resp in zip(d["points"], d["response"]):
        h = resp["hourly"]; tzname = resp.get("timezone")
        if tzname is not None and tzname != ST.ARCHIVE_TZ: raise SourceProblem(f"{point}: response timezone {tzname!r} is not the site zone {ST.ARCHIVE_TZ!r}")
        off = resp.get("utc_offset_seconds"); valid = fixed_offset_hours_to_utc(h["time"], off); basis = f"fixed utc_offset_seconds={off} (response label), not civil-time rules"
        per = {}
        for k, series in h.items():
            if k == "time": continue
            for m in ST.ARCHIVE_MODELS:
                if k.endswith("_" + m): per.setdefault(m, {})[k[:-len(m) - 1]] = series; break
            else: unknown.add(k)
        for m, vs in per.items():
            init, avail, st, mflags = _reported(runs.get(ST.RUN_KEYS.get(m)))
            for i, v in enumerate(valid):
                vals = {var: s[i] for var, s in vs.items()}
                if all(x is None for x in vals.values()): continue          # the model sent nothing for this hour: no row
                rep = init if init and v >= init else None                  # hours before the reported run started: NULL (as before)
                rows.append(_row(meta, point, m, v, vals, reported_issue_time_utc=rep, reported_issue_source="model_runs" if rep else None, reported_available_utc=avail if rep else None,
                                 request_start_utc=started, retrieved_at_utc=retrieved, time_basis=basis, flags=",".join(sorted({*flags0, *mflags})) or None))
    return rows, unknown, {"archive_time_utc": None, "archive_id": None, "collection_status": None}


def read_stage(rec, meta, verified):
    """Rows of one version 1/2/3 record: values only through rawalign (aligned by UTC time and point id; only usable values; partial data kept), times from the record."""
    res, aligned = rawalign.assess_record(rec, want_values=True, source={"stage3_verified": True} if verified else None)
    rows = []
    for m, per_point in aligned.items():
        mr = rec["models"][m]; ts, bad = _obj(mr.get("timestamps")); flags = ["timestamps_malformed"] if bad else []
        ri, bad_i = _obj(ts.get("reported_init_time")); ra, bad_a = _obj(ts.get("reported_availability_time"))
        init, p1 = safe_stamp(ri.get("utc")); avail, p2 = safe_stamp(ra.get("utc"))
        for name, p, bad_shape in (("reported_init", p1, bad_i), ("reported_available", p2, bad_a)):
            if p: flags.append(_flag(name, p))
            elif bad_shape: flags.append(name + "_malformed")
        conf, pc = safe_stamp(ts.get("confirmed_issue_time_utc"))
        if pc: flags.append("confirmed_issue_malformed")
        started, ps = precise_stamp(ts.get("request_start_utc")); done, pd_ = precise_stamp(ts.get("response_complete_utc"))
        if ps: flags.append("request_start_malformed")
        if pd_: flags.append("response_complete_malformed")
        if done and started and done < started: flags.append("response_complete_before_request_start"); done = None      # inconsistent: receipt unknown, never admitted
        cls = res["models"][m]["points"]
        for point, per_var in per_point.items():
            times = sorted({t for s in per_var.values() for t in s})
            for t in times:
                v = ST.norm_stamp(t); rep = init if init and v >= init else None
                vals = {var: s[t] for var, s in per_var.items() if t in s}
                rows.append(_row(meta, point, m, v, vals, issue_time_utc=conf if conf and v >= conf else None, issue_time_source="record.confirmed_issue_time_utc" if conf and v >= conf else None,
                                 reported_issue_time_utc=rep, reported_issue_source="reported_init_time" if rep else None, reported_available_utc=avail if rep else None,
                                 request_start_utc=started, response_complete_utc=done, retrieved_at_utc=ST.norm_stamp(done) if done else None,
                                 point_class=cls.get(point, {}).get("class"), time_basis="UTC", flags=",".join(sorted(flags)) or None))
    return rows, res


# ------------------------------------------------------------------ source discovery
def folders(out):
    out = Path(out); return {"hist": None, "stage": out / "stage1" / "raw_archive_v1", "v3": out / "stage3" / "raw_archive_v3"}


def discover(archive_dir, out):
    """[(kind, path)] of every candidate source file: hist (original folder), version 1/2 (stage1 folder; the kind is read from the file at import) and version 3 (published folder)."""
    f = folders(out); res = []
    if archive_dir and Path(archive_dir).exists(): res += [("hist", p) for p in sorted(Path(archive_dir).glob("*.json.gz"))]
    if f["stage"].is_dir(): res += [("stage", p) for p in sorted(f["stage"].glob("*.json.gz"))]
    if f["v3"].is_dir(): res += [("v3", p) for p in archivestore.list_published(f["v3"])[0]]
    return res


def identify(kind, path):
    """(meta, loader) for one file. Raises SourceProblem / archivestore.IntegrityError (verification) / other (unreadable)."""
    path = Path(path); raw = path.read_bytes(); meta = {"archive_file": path.name, "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw), "kind": kind, "folder": path.parent.name}
    if kind == "hist": meta.update(source_id="hist:" + path.name, schema_version=0); return meta, None
    if kind == "v3":
        rec = archivestore.read_verified(path); meta.update(source_id="v3:" + rec["archive_id"], schema_version=3, archive_id=rec["archive_id"], archive_time_utc=rec.get("archive_time_utc"),
                                                          collection_status=_obj(rec.get("collection"))[0].get("status"), verified=True); return meta, rec
    rec = rawarchive.read_record(path); ver = rec["schema_version"]; at = rec.get("archive_time_utc")
    if not isinstance(at, str) or not at: raise SourceProblem("version 1/2 archive without archive_time_utc (no identity)")
    meta.update(source_id=f"v{ver}:{at}", schema_version=ver, archive_time_utc=at, verified=False); return meta, rec


# ------------------------------------------------------------------ the block record (Stage 4 round 2): a file OUTSIDE the rebuildable source database
BLOCKS_VERSION = 1


def blocks_path(out): return Path(out) / "stage4" / "archive_blocks.json"


def journal_path(out): return blocks_path(out).with_name("archive_blocks.journal")


def _check(b):
    return (isinstance(b, dict) and isinstance(b.get("source_id"), str) and b["source_id"] and isinstance(b.get("status"), str) and isinstance(b.get("detected_utc"), str)
            and (b.get("cleared_utc") is None or isinstance(b["cleared_utc"], str)))


def _read_journal(out):
    """(entries, reason). The journal is the first, simplest write of a block: JSON lines appended and fsynced (no temp file, no rename), folded into the record afterwards. A last line cut off
    by a killed process (no newline, not JSON) never completed and is ignored; any other unreadable line is a failure."""
    try: raw = journal_path(out).read_bytes()
    except FileNotFoundError: return [], None
    except Exception as e: return None, type(e).__name__
    lines = raw.split(b"\n"); tail = lines.pop(); res = []                  # tail = text after the last newline ('' when the file ends properly)
    for ln in lines:
        try: b = json.loads(ln)
        except Exception: return None, "unreadable journal line"
        if not _check(b): return None, "malformed journal entry"
        res.append(b)
    if tail.strip():
        try:
            b = json.loads(tail)
            if _check(b): res.append(b)
        except Exception: pass
    return res, None


def read_blocks(out):
    """(list of block dicts, None) or (None, reason): the record plus the journal. A missing file = no block has ever been recorded; a file that cannot be read, is not the expected shape or has a
    malformed entry = reason (callers then fail closed: nothing is served)."""
    try: d = json.loads(blocks_path(out).read_text())
    except FileNotFoundError: d = {"blocks_version": BLOCKS_VERSION, "blocks": []}
    except Exception as e: return None, f"{type(e).__name__}"
    if not isinstance(d, dict) or d.get("blocks_version") != BLOCKS_VERSION or not isinstance(d.get("blocks"), list): return None, "unexpected shape or version"
    if not all(_check(b) for b in d["blocks"]): return None, "malformed entry"
    j, err = _read_journal(out)
    return (None, f"journal: {err}") if err else ([*d["blocks"], *j], None)


def _locked_update(out, fn):
    """Read-modify-write of the block record (journal folded in) under an exclusive lock; the write is atomic (covmonitor.write_state), the journal is removed only after it succeeded. Raises when the
    record cannot be read or saved (never overwrites an unreadable one)."""
    import fcntl
    path = blocks_path(out); path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX); blocks, err = read_blocks(out)
        if err: raise OSError(f"block record unreadable ({err}); not overwritten")
        res = fn(blocks); covmonitor.write_state(path, {"blocks_version": BLOCKS_VERSION, "blocks": blocks})
        try: journal_path(out).unlink()
        except FileNotFoundError: pass
        return res


def in_force(blocks):
    """{source_id: block} for the blocks not cleared (the latest one per source)."""
    return {b["source_id"]: b for b in blocks if b.get("cleared_utc") is None}


def record_blocks(out, new):
    """Durably record blocks [(source_id, status, reason, detected_utc)] not already in force. FIRST one fsynced append to the journal (the write that must not fail: no rename, no temporary file, no
    rewrite of the record), THEN a best-effort fold into the record. Raises only when the journal append itself fails (nothing was saved). Never removes or edits a block."""
    import fcntl
    path = blocks_path(out); path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX); blocks, err = read_blocks(out)
        if err: raise OSError(f"block record unreadable ({err}); not overwritten")
        held = in_force(blocks); fresh = []
        for sid, st, why, utc in new:
            if sid not in held: held[sid] = 1; fresh.append({"source_id": sid, "status": st, "reason": why, "detected_utc": utc, "cleared_utc": None, "cleared_note": None})
        if fresh:
            jp = journal_path(out); fd = os.open(jp, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                size = os.fstat(fd).st_size
                if size and os.pread(fd, 1, size - 1) != b"\n": os.ftruncate(fd, os.pread(fd, size, 0).rfind(b"\n") + 1)      # drop the cut-off last line of a killed process (it never completed)
                os.write(fd, "".join(json.dumps(b, sort_keys=True) + "\n" for b in fresh).encode()); os.fsync(fd)
            finally: os.close(fd)
    try: _locked_update(out, lambda blocks: None)              # fold: best effort, the journal already holds them
    except Exception: pass


def clear_block(out, source_id, note, utc):
    """End the block in force on one source (the manual clearance). ValueError when there is none."""
    def clr(blocks):
        hit = [b for b in blocks if b["source_id"] == source_id and b.get("cleared_utc") is None]
        if not hit: raise ValueError(f"{source_id}: no block in force to clear")
        for b in hit: b["cleared_utc"] = utc; b["cleared_note"] = note
    _locked_update(out, clr)


# ------------------------------------------------------------------ the verification gate
def _json(path):
    try: return json.loads(Path(path).read_text()), None
    except FileNotFoundError: return None, None
    except Exception as e: return None, type(e).__name__


def gate(sources, archive_dir, out, held=None):
    """{source_id: (active bool, status, reason)} for every row of the sources table, evaluated NOW from the files (nothing is trusted from the import).
    `sources`: list of dicts with source_id, kind, archive_file, sha256, schema_version, archive_id, archive_time_utc. `held`: {source_id: {status, reason}} = blocks recorded earlier and not cleared by hand.
    Version 1-3 sources are served only with the Stage 2 evidence on disk (assessment AND monitoring state: A), whose recorded checksum and identity agree with the file and the import (B);
    a source that was blocked once stays blocked until cleared by hand, even when its file is put back (C). Historical files have no Stage 2 evidence and are checked against the import only."""
    out = Path(out); fold = folders(out); held = held or {}; state, serr = _json(out / "stage2" / "monitoring" / "state.json")
    if state is not None and (not isinstance(state, dict) or state.get("state_version") != covmonitor.STATE_VERSION): state, serr = None, "unsupported state version"
    if state is not None and not (isinstance(state.get("archives"), dict) and isinstance(state.get("suspended", {}), dict)): state, serr = None, "unexpected shape"
    sus = (state or {}).get("suspended", {}); recon = (state or {}).get("reconciliation")
    res = {}
    for s in sources:
        sid, kind, name = s["source_id"], s["kind"], s["archive_file"]
        def block(status, why): res[sid] = (False, status, why)
        pre = str(sid).partition(":")[0]
        if pre not in ("hist", "v1", "v2", "v3") or pre != kind or not isinstance(name, str) or name in ("", ".", "..") or name != Path(name).name:      # round 3: the row's own fields must agree with its id; nothing in the database selects a weaker check
            block("identity_disagreement", f"the imported row is inconsistent (id {sid!r}, kind {kind!r}, file {name!r})"); continue
        base = Path(archive_dir) if kind == "hist" else fold["v3"] if kind == "v3" else fold["stage"]
        f = base / name
        hk = sid if sid in held else "file:" + name if "file:" + name in held else None          # a block is held by source id, or by file name when the file failed before an id could be read
        def held_block(): h = held[hk]; block("blocked_until_cleared", f"blocked earlier ({h.get('status')}: {str(h.get('reason'))[:120]}); restoring the file does not reinstate it, only a manual clearance does")
        if not f.exists(): block("source_missing", f"{name} is no longer in {base.name} (moved, quarantined or removed)"); continue
        try: cur = sha256_file(f)
        except OSError as e: block("source_unreadable", type(e).__name__); continue
        if cur != s["sha256"]: block("source_changed", f"{name}: bytes differ from the file imported"); continue
        if kind == "hist":
            if hk: held_block()
            else: res[sid] = (True, "active", "no collection-time checksum; unchanged since import")
            continue
        try:                                                                # the file itself must still say what the import says (version 3: through the checksum-verified reader)
            rec = archivestore.read_verified(f) if kind == "v3" else rawarchive.read_record(f)
            if kind == "v3": ok = rec.get("archive_id") == s.get("archive_id") and sid == "v3:" + str(rec.get("archive_id"))
            else: ok = rec.get("schema_version") == int(kind[1:]) and rec.get("archive_time_utc") == s.get("archive_time_utc") and sid == f"{kind}:{rec.get('archive_time_utc')}"
        except Exception as e: block("source_failed_verification", f"{type(e).__name__}: {str(e)[:150]}"); continue
        if not ok: block("identity_disagreement", f"{name}: the archive's own identity differs from the import's"); continue
        stem = name.removesuffix(".json.gz"); a, aerr = _json(out / "stage2" / "assessments" / (stem + ".assessment.json"))
        if aerr or (a is not None and not isinstance(a, dict)): block("assessment_unreadable", f"{stem}.assessment.json unreadable ({aerr or 'not an object'}); whether its source failed verification is unknown"); continue
        if a and "source_verification" in a: block("stage2_flagged", f"{a['source_verification'].get('status')}: {str(a['source_verification'].get('reason', ''))[:150]}"); continue
        if serr: block("monitoring_state_unreadable", f"state.json unreadable ({serr}); suspensions cannot be established"); continue
        if isinstance(recon, dict) and recon.get("complete") is False: block("reconciliation_incomplete", "the monitoring state marks reconciliation incomplete: " + "; ".join(map(str, recon.get("problems", [])))[:200]); continue
        keys = {k for k in (s.get("archive_id"), s.get("archive_time_utc")) if k}
        hit = sorted(keys & set(sus))
        if hit: block("monitoring_suspended", f"evidence suspended ({sus[hit[0]].get('status')}); reinstating is a manual decision"); continue
        # A: no Stage 2 evidence on disk = not enough to serve (an evidence gap, not an adverse finding: it clears itself when the evidence appears)
        if a is None or state is None: block("verification_record_missing", "no Stage 2 " + ("assessment" if a is None else "monitoring state") + " for this source; run scripts/assess_stage2.py"); continue
        src = a.get("source") if isinstance(a.get("source"), dict) else {}
        id_key = "archive_id" if kind == "v3" else "archive_time_utc"
        if not (isinstance(src.get("sha256"), str) and SHA_RE.match(src["sha256"]) and src.get(id_key)):
            block("verification_record_missing", f"the assessment does not record the source checksum and {id_key}"); continue
        # B: the current file, the import and the assessment must all describe the same archive
        if src["sha256"] != cur: block("checksum_disagreement", f"{name}: the file and the import have SHA-256 {cur[:12]}..., the assessment recorded {src['sha256'][:12]}..."); continue
        if src.get("file") not in (None, name) or src[id_key] != s.get(id_key): block("identity_disagreement", f"the assessment records {src.get('file')} / {src[id_key]}, the import {name} / {s.get(id_key)}"); continue
        # C (round 3): COMPLETE matching evidence. The assessment must describe the collection (models, coverage day) and the monitoring state must hold this archive's own entry for the same bytes,
        # day and models. A missing entry or missing coverage is an evidence gap; any other disagreement or malformed record is an adverse finding. No archive is accepted on less (a collection
        # without a coverage day has no monitoring entry and so stays unserved until that is decided by hand).
        cov = a.get("coverage"); day = cov.get("first_local_day") if isinstance(cov, dict) else None; amodels = a.get("models")
        if not (isinstance(amodels, dict) and amodels and all(isinstance(v, dict) and isinstance(v.get("class"), str) and v["class"] and isinstance(v.get("points"), dict) and v["points"] for v in amodels.values())):
            block("verification_record_missing", "the assessment holds no complete model records"); continue
        if src.get("schema_version") != int(kind[1:]): block("identity_disagreement", f"the assessment records schema version {src.get('schema_version')!r}, the source is version {kind[1:]}"); continue
        if day is None or day == "": block("verification_record_missing", "the assessment has no coverage day"); continue
        dp = covmonitor.day_problem(day)                                    # Stage 5 correction (2026-12-10): the one date check, shared with monitoring; an impossible or malformed day is an adverse finding (persistent block), never repaired
        if dp: block("coverage_day_invalid", f"the assessment's coverage day {str(day)[:20]!r}: {dp}"); continue
        ent = state["archives"].get(s.get(id_key))
        if ent is None: block("verification_record_missing", f"the monitoring state has no entry for {s.get(id_key)}; run scripts/assess_stage2.py"); continue
        emodels = ent.get("models") if isinstance(ent, dict) else None
        if not (isinstance(ent, dict) and isinstance(ent.get("source_sha256"), str) and SHA_RE.match(ent["source_sha256"]) and ent.get("archive_id") == s.get(id_key)
                and isinstance(emodels, dict) and emodels and set(emodels) == set(amodels) and all(isinstance(v, dict) and isinstance(v.get("items"), dict) for v in emodels.values())):
            block("checksum_disagreement", f"the monitoring entry for {s.get(id_key)} is malformed, has no or different model records, or its identity differs"); continue
        if ent["source_sha256"] != cur: block("checksum_disagreement", f"{name}: the file has SHA-256 {cur[:12]}..., the monitoring state recorded {ent['source_sha256'][:12]}..."); continue
        if ent.get("day") != day or ent.get("assessment_version") != a.get("assessment_version") or ent.get("coverage_register_version") != a.get("coverage_register_version"):
            block("checksum_disagreement", "the monitoring entry and the assessment disagree on the day, the assessment version or the coverage register version"); continue
        if hk: held_block(); continue
        res[sid] = (True, "active", "verified now; assessment, monitoring state and import agree" if kind == "v3" else "assessment, monitoring state and import agree; no collection-time checksum (version 1/2)")
    return res
