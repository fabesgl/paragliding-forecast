"""Integrity records for the EXISTING historical weather datasets (historical integrity Stage 6, TODO 46; local, not used by any collector or workflow).

Approved basis: design/data_foundation.md E7 decisions 1-4 and 8 (retain everything; record provenance and limitations; checksums against FUTURE corruption without
claiming retrospective verification of the original downloads; no re-download or conversion; ERA5-specific implementation deferred: ERA5 files get only the generic
shared records here, both ERA5 collectors and era5.service untouched). It applies the verified Batch 1 functions: integrity.Dataset (sealed manifest generations,
register_existing, verify, recover, locks) and timeprov.SOURCES (time meaning and provenance per source). Design record: design/data_foundation.md H2.

WHAT IT WRITES (never inside a data folder; nothing in a data folder is created, changed, moved or deleted):
  <meta base>/<dataset>/            integrity.Dataset metadata for the dataset's data root (manifest generations, head, lock). One record per baseline file:
                                    SHA-256 + size, basis "established_on_existing_file" (does not prove the original download), and a note naming what was checked.
  <meta base>/provenance/<dataset>/provenance-<sha16>.json
                                    a provenance document published with integrity.Dataset.publish (atomic, checksummed, never overwritten): inventory with each file's
                                    class, identity and coverage, the timeprov provenance of the source, collector-recorded facts with their evidence label, gaps,
                                    duplicates and limitations. Deterministic: an unchanged dataset produces the same document, so a rerun publishes nothing; a changed
                                    inventory publishes a NEW document naming the one it supersedes (earlier documents are kept, never replaced).
  Default meta base: <repository>/data/integrity (Git-ignored).

FILE CLASSES (first matching rule of the dataset wins; a file no rule matches is UNCLASSIFIED and keeps the dataset from passing):
  baseline            stable original data: checksum baseline established
  baseline_record     stable collector record, log or as-run tool kept with the data: checksum baseline established
  snapshot            a store that is expected to change (forecast.sqlite): its SHA-256 at processing time is written into the provenance document; verification
                      reports "unchanged since snapshot" or "CHANGED since snapshot" and never calls it verified
  live                appended or rewritten by a running collector (daily job, laptop timer): listed with the reason, nothing recorded, never verified
  collector_state     a collector's own state (manifest it rewrites, job ids, progress logs, lock files, interrupted downloads): listed, not recorded
  excluded            not data (an interpreter environment, a derived index rebuilt from the originals): listed with the reason (folders are not walked)

PER-FILE STATUS: recorded | pending (eligible, not recorded yet: processing incomplete) | refused (failed a check before registration: never recorded) |
  snapshot | not_recorded (live / collector_state) | excluded | unclassified.

CHECKS BEFORE A FILE IS RECORDED (a failure refuses the file; it is reported, not recorded):
  format      .nc opens with netCDF4 and has dimensions; .grb2 every GRIB2 section parses (gfsref.read_messages); .idx parses as a provider index; .json loads;
              .jsonl every line loads; .csv the first line is a comma-separated header; .sqlite PRAGMA quick_check on a read-only connection; others: none
  collector   GFS: SHA-256 and size of every subset and index equal the values the collector recorded at retrieval (manifest.jsonl); ERA5: size equals manifest.csv
              size_bytes and verified == yes. Checked again at every verification against the integrity record (a mismatch is a failure).

PROCESSING: incremental and restartable. Files already recorded are not hashed again by `register`; eligible files are recorded in batches (one manifest generation per
  batch, at most BATCH_BYTES or BATCH_FILES); an interruption loses at most the batch in progress, which leaves NO record (register_existing writes its generation only
  after hashing the whole batch), and the next run starts with integrity.recover(). The provenance document is published only when the dataset has nothing pending.
  ESTABLISHED COLLECTOR PROVENANCE (review round 2 finding G): each batch's integrity records keep the SHA-256 of the collector records the batch was checked
  against; a recorded file's collector record (e.g. retrieval or download time) is adopted into the first provenance document only if it still matches that
  digest, and from then on every later document carries that established copy. A changed live collector record is never adopted by register, incremental
  registration or recovery: it is kept in the document as `collector_record_conflict` evidence, register reports FAILED and verification and retrieval refuse
  the file until the collector record equals the established copy again; correcting established metadata needs an explicitly authorised procedure (a person).
VERIFICATION: level full (size + SHA-256 of every recorded file; integrity.verify) or routine (presence + size; never reported as checksum-verified), plus the inventory
  (new, unclassified, refused files), the collector cross-check and the snapshot comparison. Dataset result: VERIFIED (full level, everything matched, nothing pending)
  | SIZE_ONLY (routine level, nothing failed) | INCOMPLETE | FAILED | NOT_BASELINED (only live/state files).

NOT CLAIMED: that any file equals what the provider delivered (except GFS, where the collector's retrieval checksums are compared); publication or availability times
  (validity is not availability: see timeprov); scientific validity of any value. Revisions (ERA5 preliminary -> final, BOM corrections) are not modelled: a replaced
  recorded file is reported as changed, by design, and the record is never replaced.
"""
import calendar, csv, datetime as dt, fnmatch, hashlib, io, json, os, re, sqlite3, stat, time
from pathlib import Path

from . import integrity as I, timeprov

SCHEMA = "altura.historical_provenance"; SCHEMA_VERSION = 1
BATCH_BYTES = 2 << 30; BATCH_FILES = 1000
BASELINE, RECORD, SNAPSHOT, LIVE, STATE, EXCLUDED = "baseline", "baseline_record", "snapshot", "live", "collector_state", "excluded"
RECORDED_CLASSES = (BASELINE, RECORD)

# ---------------------------------------------------------------- identities (from names only; nothing is inferred beyond the name)
def _month(s): return f"{s[:4]}-{s[-2:]}"


def id_era5(rel, prefix):
    m = re.fullmatch(prefix + r"_(single|pressure)_(\d{4})_(\d{2})\.nc", rel)
    return {"level_type": m.group(1), "month": f"{m.group(2)}-{m.group(3)}"} if m else None


def id_barra(rel):
    m = re.fullmatch(r"([a-z_]+)__([A-Za-z0-9]+)__(\d{6})\.nc", rel)
    return {"box": m.group(1), "variable": m.group(2), "month": _month(m.group(3))} if m else None


def id_gfs(rel):
    m = re.fullmatch(r"staging/gfs\.(\d{8})/(\d{2})/gfs\.t\d{2}z\.pgrb2\.0p25\.(anl|f\d{3})\.sub\.grb2(\.idx)?", rel)
    if m: return {"cycle": f"{m.group(1)}/{m.group(2)}", "step": m.group(3), "kind": "provider_index" if m.group(4) else "grib2_subset"}
    m = re.fullmatch(r"netcdf/gfs\.(\d{8})/gfs\.t(\d{2})z\.regional\.nc", rel)
    return {"cycle": f"{m.group(1)}/{m.group(2)}", "kind": "netcdf_conversion"} if m else None


def id_single(rel):
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.json", rel)
    return {"run_date": m.group(1)} if m else None


def id_dwo(rel):
    m = re.fullmatch(r"(IDCJDW\d{4})\.(\d{6})\.csv", rel)
    return {"product": m.group(1), "month": _month(m.group(2))} if m else None


# ---------------------------------------------------------------- dataset specifications
DATASETS = {
    "era5_original": dict(root="data/raw/era5", sources=["era5_original"], walk=True, rules=[
        ("era5_*_????_??.nc", BASELINE, "ERA5 month file as stored by fetch_era5.py (re-encoded by the collector, design E2)"),
        ("*.part", STATE, "interrupted download (collector temporary file)"),
        ("manifest.csv", STATE, "collector manifest, rewritten by the collector; its rows are copied into the provenance document"),
        ("jobs.json", STATE, "collector CDS job ids"), ("*.log", STATE, "collector log"), ("nohup.out", STATE, "collector console log"), (".lock", STATE, "collector lock file")],
        identity=lambda r: id_era5(r, "era5"), collector="era5", manifest_cols=("file", "size_bytes", "verified", "preliminary_expver5")),
    "era5_recent": dict(root="data/raw/era5_recent", sources=["era5_recent"], walk=True, rules=[
        ("era5r_*_????_??.nc", BASELINE, "ERA5 month file as stored by fetch_era5_recent.py (re-encoded when CDS answered a zip, design E2)"),
        ("*.part", STATE, "interrupted download (collector temporary file)"),
        ("manifest.csv", STATE, "collector manifest, rewritten by the collector; its rows are copied into the provenance document"),
        ("jobs.json", STATE, "collector CDS job ids"), ("*.log", STATE, "collector log"), ("nohup.out", STATE, "collector console log"), (".lock", STATE, "collector lock file")],
        identity=lambda r: id_era5(r, "era5r"), collector="era5", manifest_cols=("file", "size_bytes", "verified", "preliminary")),
    "barra_c2": dict(root="data/barra2", sources=["barra_c2"], walk=True, rules=[
        ("*__*__??????.nc", BASELINE, "BARRA-C2 box x variable x month as stored by fetch_barra2.py (sliced and cast to float32 by the collector, design E2)"),
        ("*.tmp", STATE, "interrupted download (collector temporary file)")], identity=id_barra),
    "gfs_reference": dict(root="data/raw/gfs_reference", sources=["gfs_reference"], walk=True, exclude_dirs={"venv": "the collection's interpreter environment (requirements-gfs.txt); not data"}, rules=[
        ("staging/gfs.????????/??/*.sub.grb2", BASELINE, "byte-exact GRIB2 message subset as retrieved (fetch_gfs_ref.py)"),
        ("staging/gfs.????????/??/*.sub.grb2.idx", BASELINE, "provider index as served"),
        ("netcdf/gfs.????????/*.regional.nc", BASELINE, "lossless NetCDF conversion (convert_cycle.py), values compared exactly by verify_cycle.py"),
        ("manifest.jsonl", RECORD, "collector manifest (retrieval record per file); collection finished"),
        ("netcdf/convert.jsonl", RECORD, "conversion record"), ("netcdf/verify.jsonl", RECORD, "verification record of 2026-12-09"),
        ("historical_days.txt", RECORD, "selected historical days"), ("*.log", RECORD, "collection or conversion log; collection finished"),
        ("tools/*", RECORD, "as-run tool originals (tracked corrected copies in scripts/gfs_reference/, README lists these checksums)"),
        ("*.part", STATE, "interrupted write (collector temporary file)")], identity=id_gfs, collector="gfs"),
    "gfs_bulk": dict(root="data/raw/gfs_bulk", sources=["gfs_reference"], walk=True, exclude_dirs={"work": "cycles in progress (global GRIB2 subsets, removed after the cycle's exact verification); not data"}, rules=[
        ("netcdf/gfs.????????/*.regional.nc", BASELINE, "lossless NetCDF conversion (convert_cycle.py via collect_gfs_bulk.py), every value compared exactly with the GRIB2 messages by verify_cycle.py before publication; the GRIB2 subsets were then removed"),
        ("records/*.tmp/*", STATE, "records of a cycle being published (temporary folder)"),
        ("records/*", RECORD, "per-cycle records: collector manifest lines (with the SHA-256 of every GRIB2 subset), provider index files, conversion and verification results"),
        ("*.log", STATE, "collector progress log"), ("failures.jsonl", STATE, "collector failure record"), (".lock", STATE, "collector lock file"),
        ("*.part", STATE, "interrupted write (collector temporary file)")], identity=id_gfs),
    "openmeteo_hist_prev": dict(root="data", sources=["openmeteo_hist", "openmeteo_prev"], walk=False, paths=["forecast.sqlite"], rules=[
        ("forecast.sqlite", SNAPSHOT, "Open-Meteo Historical Forecast and Previous Runs rows (fc table; originals not preserved, design E2); fetch_forecasts.py may add "
                                      "rows later, so the file is recorded as a snapshot, not a fixed baseline")], identity=lambda r: {"store": "sqlite"}),
    "openmeteo_single": dict(root="data/single_runs", sources=["openmeteo_single"], walk=True, rules=[
        ("????-??-??.json", BASELINE, "one 00 UTC Single Runs answer as stored by fetch_single_runs.py (hourly block only, design E2)")], identity=id_single),
    "bom_dwo": dict(root="data/bom_dwo", sources=["bom_dwo"], walk=True, rules=[
        ("IDCJDW????.??????.csv", BASELINE, "BOM Daily Weather Observations month CSV as received (fetch_bom_dwo.py)")], identity=id_dwo),
    "mystic_raw": dict(root="data/ffwx/historic", sources=["mystic_raw"], walk=True, rules=[
        ("*.csv", BASELINE, "FreeFlightWx raw export (every reading, mph) kept by hand")], identity=lambda r: {"export": r}),
    "mystic_live": dict(root="data/ffwx", sources=["mystic_aggregated"], walk=True, exclude_dirs={"historic": "dataset mystic_raw"}, rules=[
        ("mystic.csv", LIVE, "10-minute bins appended daily by the ffwx.timer (fetch_ffwx.py); thinned rows may be replaced by full ones")], identity=lambda r: {}),
    "observations_live": dict(root="observations", sources=["bom_obs", "mystic_aggregated"], walk=True, rules=[
        ("9*.csv", LIVE, "BOM station observations rewritten by the daily job (collect_bom.py); version history = Git commits; local copy as of the last pull"),
        ("ffwx_*.csv", LIVE, "Mystic 10-minute bins appended by the daily job (collect_ffwx.py); version history = Git commits")], identity=lambda r: {}),
    "derived_indexes": dict(root="data", sources=[], walk=False, paths=["source_tables.sqlite"], rules=[
        ("source_tables.sqlite", EXCLUDED, "derived time-stamped copies rebuilt by build_source_tables.py from the originals; not an original")], identity=lambda r: {}),
}

LIMITATIONS = {
    "era5_original": ["checksums established 2026-12-12 or later on files as stored; they do not prove the CDS delivery", "multi-month answers were split and re-encoded by the collector",
                      "preliminary (ERA5T) months are overwritten by a refresh: a replaced file is reported as changed and its record is never replaced",
                      "ERA5-specific integrity work deferred to the self-hosted server (design E7.8)"],
    "era5_recent": ["checksums established on files as stored; they do not prove the CDS delivery", "zip answers were merged and re-encoded (original encoding not preserved)",
                    "the only month present is preliminary and partial; a refresh would replace it (reported as changed)", "ERA5-specific integrity work deferred (design E7.8)"],
    "barra_c2": ["originals not preserved: box slice, float32, global attributes dropped (design E2)", "product version unknown (URL 'latest/')",
                 "no retrieval record (file modification time only)", "wsgs, CAPE, ua850 interval unknown (timeprov)"],
    "gfs_reference": ["only collection-time checksums and today's comparison; Last-Modified is not first publication", "scientific comparison against BARRA-C2 and observations not run"],
    "gfs_bulk": ["the GRIB2 subsets were removed after the exact verification (design B1): the NetCDF, the per-cycle records and the SHA-256 of each removed subset remain",
                 "baseline established on the file as stored; it does not prove the original download", "Last-Modified is not first publication", "scientific comparison against BARRA-C2 and observations not run for this collection"],
    "openmeteo_hist_prev": ["originals not preserved; all-null hours skipped; INSERT OR REPLACE overwrites", "issue time impossible (design A3)", "snapshot, not a fixed baseline"],
    "openmeteo_single": ["hourly block only (coordinates, elevation, units dropped)", "no retrieval time"],
    "bom_dwo": ["the month being collected is overwritten on re-download", "column periods unknown (timeprov)", "no retrieval time"],
    "mystic_raw": ["exported by hand; retrieval time unknown", "duplicate exports kept (design D7)", "clock errors flagged in source tables, not corrected"],
    "mystic_live": ["live file: not recorded; its readings are protected only by later integrity work (TODO 47)"],
    "observations_live": ["live files: not recorded here; committed versions are protected by Git object hashes"],
    "derived_indexes": ["derived: rebuilt from originals; freshness check uses size and mtime (design E3.8)"],
}

KNOWN_GAPS = {     # reported in earlier records (not re-derived here); kept visible
    "era5_original": ["intended 2008-01 to about 6 days ago (single and pressure levels); collected single levels 2008-01..2009-10 only; no pressure-level file (CLAUDE.md, design D1)"],
    "era5_recent": ["intended 2022-01 to about 6 days ago; only 2026-11 (preliminary, partial) collected; collector stopped 2026-12-02 (design D2)"],
    "mystic_raw": ["code 1234 has no data 2025-01..2025-06 and 2021-03..2022-03 (reported by the source-table build, CLAUDE.md); thinned rows unusable for wind"],
}


# ---------------------------------------------------------------- inventory
def classify(spec, rel):
    for pat, cls, why in spec["rules"]:
        if fnmatch.fnmatchcase(rel, pat): return cls, why                   # fnmatch: '*' also matches '/', so '*.part' covers every folder
    return "unclassified", "no rule of this dataset matches the file: not accounted for"


def inventory(base, ds_id, meta_base=None):
    """[(rel, class, reason)] for the dataset as it is now (sorted). Symbolic links and non-regular files are listed as unclassified."""
    spec = DATASETS[ds_id]; root = Path(base) / spec["root"]
    if not root.is_dir(): return None
    out = []
    if not spec["walk"]:
        for rel in spec["paths"]:
            if os.path.lexists(root / rel): c, w = classify(spec, rel); out.append((rel, c, w) if (root / rel).is_file() and not (root / rel).is_symlink() else (rel, "unclassified", "not a regular file"))
        return out
    skip = {Path(meta_base).resolve()} if meta_base else set()
    for d, dirs, files in os.walk(root, followlinks=False):
        rd = Path(d).relative_to(root).as_posix(); rd = "" if rd == "." else rd + "/"
        keep = []
        for x in sorted(dirs):
            rel = rd + x
            if rel in spec.get("exclude_dirs", {}): out.append((rel + "/", EXCLUDED, spec["exclude_dirs"][rel])); continue
            if (Path(d) / x).is_symlink(): out.append((rel, "unclassified", "symbolic link to a folder: not followed")); continue
            if (Path(d) / x).resolve() in skip: continue
            keep.append(x)
        dirs[:] = keep
        for f in sorted(files):
            rel = rd + f; p = Path(d) / f; st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode): out.append((rel, "unclassified", "not a regular file (symbolic link or special file)")); continue
            c, w = classify(spec, rel); out.append((rel, c, w))
    return sorted(out)


# ---------------------------------------------------------------- checks
def format_check(path):
    """(ok, what was checked or why it failed). Reads only."""
    name = path.name
    try:
        if name.endswith(".nc"):
            import netCDF4
            with netCDF4.Dataset(path) as nc:
                if not nc.dimensions: return False, "NetCDF has no dimensions"
            return True, "opens as NetCDF with dimensions"
        if name.endswith(".grb2"):
            from . import gfsref
            n = len(gfsref.read_messages(path)); return (n > 0, f"{n} GRIB2 messages, every section parsed")
        if name.endswith(".idx"):
            from . import gfsref
            rows = gfsref.parse_idx(path.read_text()); return (bool(rows), f"{len(rows)} index lines parsed")
        if name.endswith(".jsonl"):
            n = 0
            with open(path) as f:
                for line in f:
                    if line.strip(): json.loads(line); n += 1
            return True, f"{n} JSON lines parsed"
        if name.endswith(".json"):
            with open(path) as f: json.load(f)
            return True, "JSON parsed"
        if name.endswith(".csv"):
            with open(path, "rb") as f: head = f.readline(4096)
            ok = b"," in head and head.endswith((b"\n", b"\r\n"))
            if ok: return True, "first line is a comma-separated header"
            with open(path, "rb") as f: blob = f.read(65536)               # BOM DWO: a preamble before the header
            return (b"," in blob and b"\n" in blob, "comma-separated text in the first 64 KiB" if b"," in blob else "no comma-separated text")
        if name.endswith(".sqlite"):
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try: r = c.execute("PRAGMA quick_check").fetchone()[0]
            finally: c.close()
            return (r == "ok", f"PRAGMA quick_check: {r}")
    except Exception as e:                                                   # any failure to read is a refusal, never a pass
        return False, f"{type(e).__name__}: {e}"[:300]
    return True, "no format check for this file type"


def collector_records(base, ds_id, gfs_manifest_text=None):
    """{rel: {...}} as the collector recorded it, or {} (source has none). Evidence: reported by the collector (R). gfs_manifest_text: parse these (already
    verified) bytes instead of reading manifest.jsonl from disk (verified retrieval, review round 1 finding B)."""
    spec = DATASETS[ds_id]; root = Path(base) / spec["root"]; kind = spec.get("collector")
    if kind == "era5":
        p = root / "manifest.csv"
        if not p.is_file(): return {}
        with open(p, newline="") as f: return {r["file"]: {k: r.get(k) for k in spec["manifest_cols"][1:] + ("month", "downloaded_at", "time_steps", "note")} for r in csv.DictReader(f)}
    if kind == "gfs":
        out = {}
        p = root / "manifest.jsonl"
        if gfs_manifest_text is not None: lines = gfs_manifest_text.splitlines(keepends=True)
        elif not p.is_file(): return {}
        else:
            with open(p) as fh: lines = fh.readlines()
        for line in lines:
            try: r = json.loads(line)
            except ValueError: continue
            if r.get("status") != "ok" or not isinstance(r.get("path"), str): continue
            out[r["path"]] = {"sha256": r.get("sha256"), "bytes": r.get("size"), "url": r.get("url"), "etag": r.get("etag"), "last_modified": r.get("last_modified"),
                              "retrieved_utc": r.get("retrieved_utc")}
            out[r["path"] + ".idx"] = {"sha256": r.get("idx_sha256")}
        return out
    return {}


def collector_problem(ds_id, rel, sha, nbytes, crec):
    """Why a file disagrees with what its collector recorded, or None. sha may be None (size-only check)."""
    kind = DATASETS[ds_id].get("collector")
    if kind == "gfs" and DATASETS[ds_id]["identity"](rel) and not rel.endswith(".nc"):
        r = crec.get(rel)
        if r is None: return "no collector record for this file"
        if r.get("bytes") is not None and r["bytes"] != nbytes: return f"size {nbytes} differs from the collector's {r['bytes']}"
        if sha is not None and r.get("sha256") != sha: return "SHA-256 differs from the value the collector recorded at retrieval"
    if kind == "era5" and rel.endswith(".nc"):
        r = crec.get(rel)
        if r is None: return "no collector manifest row for this file"
        if str(r.get("size_bytes")) != str(nbytes): return f"size {nbytes} differs from the collector's {r.get('size_bytes')}"
        if r.get("verified") != "yes": return f"the collector did not record it as verified ({r.get('verified')!r})"
    return None


# ---------------------------------------------------------------- registration
def _ds(base, meta_base, ds_id):
    return I.Dataset(os.path.realpath(Path(base) / DATASETS[ds_id]["root"]), Path(os.path.realpath(meta_base)) / ds_id)


def default_meta(base): return Path(base) / "data" / "integrity"


def register(base, ds_id, meta_base=None, log=print, batch_bytes=None, batch_files=None, stop_after_batches=None):
    """Record every eligible file of one dataset that is not recorded yet (see _register). A damaged record history, an unsafe path or a running writer is a FAILED or
    BUSY result, never a partial success."""
    try: return _register(base, ds_id, meta_base, log, batch_bytes, batch_files, stop_after_batches)
    except I.Busy as e: return {"dataset": ds_id, "result": "BUSY", "detail": str(e)}
    except (I.IntegrityError, I.UnsafePath) as e: return {"dataset": ds_id, "result": "FAILED", "detail": f"{type(e).__name__}: {e}"}


def _register(base, ds_id, meta_base, log, batch_bytes, batch_files, stop_after_batches):
    """Record every eligible file of one dataset that is not recorded yet; then publish its provenance document if nothing is pending. Returns a summary dict.
    stop_after_batches: test hook (simulates an interruption between batches)."""
    meta_base = Path(meta_base or default_meta(base)); meta_base.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic(); inv = inventory(base, ds_id, meta_base)
    if inv is None: return {"dataset": ds_id, "result": "ABSENT", "detail": f"{DATASETS[ds_id]['root']} does not exist"}
    ds = _ds(base, meta_base, ds_id)
    acts = ds.recover() if ds.meta.exists() else []
    unresolved = [a for a in acts if a.startswith("UNRESOLVED")]
    if unresolved: return {"dataset": ds_id, "result": "FAILED", "detail": "integrity recovery needs a person: " + "; ".join(unresolved), "recovery": acts}
    _, recs, _ = ds.current(); crec = collector_records(base, ds_id); root = ds.root
    todo, refused = [], {}
    for rel, cls, _ in inv:
        if cls not in RECORDED_CLASSES or rel in recs: continue
        p = root / rel; st = os.lstat(p)
        why = collector_problem(ds_id, rel, None, st.st_size, crec)
        if why is None:
            ok, what = format_check(p)
            if not ok: why = f"format check failed: {what}"
        if why is None and crec and DATASETS[ds_id].get("collector") == "gfs" and not rel.endswith(".nc") and DATASETS[ds_id]["identity"](rel):
            h, n = I.sha256_file(p); why = collector_problem(ds_id, rel, h, n, crec)
        if why: refused[rel] = why
        else: todo.append((rel, st.st_size))
    bb, bf = batch_bytes or BATCH_BYTES, batch_files or BATCH_FILES
    batches, cur, size = [], [], 0
    for rel, n in todo:
        if cur and (size + n > bb or len(cur) >= bf): batches.append(cur); cur, size = [], 0
        cur.append(rel); size += n
    if cur: batches.append(cur)
    hashed = 0; note = check_note(ds_id)
    for i, b in enumerate(batches):
        if stop_after_batches is not None and i >= stop_after_batches: break
        bnote = note + (f"{DIGEST_NOTE}{_collector_digest(b, crec)}" if DATASETS[ds_id].get("collector") else "")   # finding G: what the batch was checked against
        got = ds.register_existing(b, note=bnote); hashed += sum(r["bytes"] for r in got.values())
        bad = {rel: collector_problem(ds_id, rel, got[rel]["sha256"], got[rel]["bytes"], crec) for rel in b}
        bad = {k: v for k, v in bad.items() if v}
        if bad:                                                      # changed between the check and the registration: the record exists; verification reports it
            refused.update({k: "CHANGED DURING REGISTRATION: " + v for k, v in bad.items()})
        log(f"{ds_id}: batch {i + 1}/{len(batches)} recorded {len(b)} files")
    _, recs, _ = ds.current()
    pending = [rel for rel, cls, _ in inv if cls in RECORDED_CLASSES and rel not in recs and rel not in refused]
    doc, conflicts = None, {}
    if not pending:
        doc, conflicts = publish_provenance(base, ds_id, meta_base, inv, recs, refused)
    out = {"dataset": ds_id, "result": "INCOMPLETE" if pending or refused else "RECORDED", "recorded": len(recs), "newly_recorded_files": sum(len(b) for b in batches[:stop_after_batches]),
           "bytes_hashed": hashed, "pending": len(pending), "refused": refused, "provenance": doc, "recovery": acts, "seconds": round(time.monotonic() - t0, 1)}
    if conflicts:                                                    # finding G: established collector provenance is never replaced by routine registration
        out.update(result="FAILED", collector_conflicts=conflicts,
                   detail=f"collector metadata of {len(conflicts)} recorded file(s) differs from the established provenance or cannot be confirmed (a changed, missing or "
                          "unconfirmed collector record); nothing unconfirmed is adopted, the established copy (if any) is kept and the live value (or its absence) is kept as "
                          "conflict evidence in the provenance document; restoring exactly the collector metadata the files were registered with recovers on the next "
                          "register, any other correction needs an explicitly authorised procedure (a person)")
    return out


def check_note(ds_id):
    kind = DATASETS[ds_id].get("collector")
    extra = {"gfs": "; GRIB2 subsets and provider indexes: SHA-256 and size equal the collector's retrieval record (checked before registration)",
             "era5": "; size equals the collector manifest and the collector recorded the file as verified"}.get(kind, "")
    return "baseline established on the existing file (does not prove the original download); format check passed" + extra


DIGEST_NOTE = "; collector records sha256 "
DIGEST_RE = re.compile(r"; collector records sha256 ([0-9a-f]{64})$")


def _collector_digest(rels, crec):
    """SHA-256 of the collector records of a registration batch (finding G): written into the batch's integrity records (their note), so the first provenance
    document can check that the collector records it copies are the ones the files were registered with."""
    return hashlib.sha256(_canon({r: crec.get(r) for r in sorted(rels)})).hexdigest()


def _confirmed_files(recs, crec):
    """Recorded files whose collector record is confirmed by the digest kept at registration (finding G), for ABSENCE as much as for presence (finding J): the
    digest covers `crec.get(rel)` of every file of the registration batch, so a file the collector legitimately has no record of (None at registration) is
    confirmed only while the batch still reads exactly as it did then. A file with no digest, or whose batch no longer reads as registered (changed, removed
    row, missing or unreadable collector manifest), is NOT confirmed: its absence is not evidence either."""
    groups = {}
    for rel, r in recs.items():
        m = DIGEST_RE.search(r.get("note") or "")
        if m: groups.setdefault(m.group(1), []).append(rel)
    return {rel for dg, rels in groups.items() if _collector_digest(rels, crec) == dg for rel in rels}


def unconfirmed_entry(entry):
    """True if a provenance-document entry recorded its collector metadata as unconfirmed with nothing adopted (finding J): no collector copy, a conflict marker."""
    return entry is not None and "collector_record_conflict" in entry and "collector_record" not in entry


def _established_collector(meta_base, ds_id):
    """{rel: (sha256, collector record copy or None)} from the FIRST protected provenance document that lists each file as recorded (finding G). Once
    published, a recorded file's collector provenance is established: later documents carry this copy, never a changed live value.
    An entry that recorded its live collector record as an unconfirmed conflict (no copy adopted) establishes nothing: the digest kept at registration stays
    the reference until a document adopts a confirmed copy."""
    out = {}
    for _, b in provenance_docs(meta_base, ds_id):
        for e in b.get("files", []):
            if e.get("status") != "recorded" or e.get("path") in out: continue
            if "collector_record_conflict" in e and "collector_record" not in e: continue
            out[e["path"]] = (e.get("sha256"), _doc_collector(e))
    return out


# ---------------------------------------------------------------- provenance documents
def _records_ds(meta_base):
    root = Path(meta_base) / "provenance"; root.mkdir(parents=True, exist_ok=True)
    return I.Dataset(os.path.realpath(root), os.path.realpath(root) + "/.integrity")


def provenance_docs(meta_base, ds_id):
    """[(rel, body)] of the dataset's published documents (each verified against its integrity record), oldest first by supersedes chain."""
    rd = _records_ds(meta_base); _, recs, _ = rd.current(); docs = {}
    for rel, r in recs.items():
        if not rel.startswith(ds_id + "/"): continue
        try: data = (rd.root / rel).read_bytes()
        except OSError as e: raise I.IntegrityError(f"provenance document {rel} cannot be read ({e.strerror})") from None
        if hashlib.sha256(data).hexdigest() != r["sha256"]: raise I.IntegrityError(f"provenance document {rel} does not match its integrity record")
        docs[rel] = json.loads(data)
    order, nxt = [], {b.get("supersedes"): k for k, b in docs.items()}
    if len(nxt) != len(docs): raise I.IntegrityError(f"{ds_id}: provenance documents do not form one chain")
    k = nxt.get(None)
    while k: order.append((k, docs[k])); k = nxt.get(k)
    if len(order) != len(docs): raise I.IntegrityError(f"{ds_id}: provenance documents do not form one chain")
    return order


def latest_doc(meta_base, ds_id):
    d = provenance_docs(meta_base, ds_id); return d[-1] if d else (None, None)


def _canon(o): return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def build_provenance(base, ds_id, inv, recs, refused, established=None):
    """The dataset's provenance document body. Collector records of RECORDED files (finding G): a file already listed as recorded in a protected document keeps
    that established copy (`established`, from _established_collector); a file recorded for the first time takes the live collector record only if it equals
    what its registration batch was checked against (the digest in its integrity records' note). Otherwise the entry keeps the established copy (or none) and
    the live value is recorded as `collector_record_conflict`; body['collector_conflicts'] lists them. Other files carry the live record, labelled as reported."""
    spec = DATASETS[ds_id]; root = Path(base) / spec["root"]; crec = collector_records(base, ds_id); established = established or {}
    has_collector = bool(spec.get("collector")); conflicts = {}
    confirmed = _confirmed_files(recs, crec)
    files, by_sha = [], {}
    for rel, cls, why in inv:
        e = {"path": rel, "class": cls, "reason": why}
        ident = spec["identity"](rel) if cls not in (EXCLUDED, "unclassified") else None
        if ident: e["identity"] = ident
        if cls in RECORDED_CLASSES:
            if rel in recs: e.update(status="recorded", sha256=recs[rel]["sha256"], bytes=recs[rel]["bytes"]); by_sha.setdefault(recs[rel]["sha256"], []).append(rel)
            else: e["status"] = "refused" if rel in refused else "pending"
            if rel in refused: e["refused"] = refused[rel]
        elif cls == SNAPSHOT:
            h, n = I.sha256_file(root / rel); e.update(status="snapshot", snapshot_sha256=h, snapshot_bytes=n)
        else: e["status"] = {LIVE: "not_recorded", STATE: "not_recorded", EXCLUDED: "excluded"}.get(cls, "unclassified")
        if has_collector and cls in RECORDED_CLASSES and rel in recs:
            live = crec.get(rel); est = established.get(rel); unconfirmed = False
            if est is not None and est[0] == recs[rel]["sha256"]: keep, why = est[1], "differs from the collector record established in an earlier provenance document"
            elif rel in confirmed: keep, why = live, None
            else:                                                    # finding J: an absent live record is not evidence of absence unless the registration digest confirms it
                keep, unconfirmed = None, True
                why = ("cannot be confirmed: it is not the collector record the file was registered with (or registration kept no digest of it)" if live is not None else
                       "cannot be confirmed: the collector has no record of this file now, and it is not confirmed that it had none when the file was registered (the collector "
                       "row or manifest is missing or changed, or registration kept no digest)")
            if keep is not None: e["collector_record"] = {"evidence": "reported by the collector (not re-derived)", **keep}
            if live != keep or unconfirmed:
                e["collector_record_conflict"] = {"evidence": "live collector record NOT adopted (finding G); kept as evidence" if live is not None else
                                                  "no live collector record, and its absence is NOT adopted as established (finding J); kept as evidence",
                                                  "live_collector_record": live, "detail": why}
                conflicts[rel] = why
        elif rel in crec: e["collector_record"] = {"evidence": "reported by the collector (not re-derived)", **crec[rel]}
        files.append(e)
    body = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "dataset": ds_id, "data_root": spec["root"],
            "provenance": {s: timeprov.SOURCES[s] for s in spec["sources"]},
            "evidence_labels": {"recorded": "SHA-256 established on the existing file by Altura (verified at recording; protects against later change only)",
                                "collector_record": "reported by the collector at retrieval (R)", "identity": "read from the file name", "coverage": "computed from names or contents (V)",
                                "known_gaps": "reported in earlier records (R)", "inferred": "an inference, labelled where used (I)"},
            "files": files, "counts": _counts(files), "duplicates": {h: v for h, v in sorted(by_sha.items()) if len(v) > 1},
            "coverage": coverage(base, ds_id, files), "known_gaps": KNOWN_GAPS.get(ds_id, []), "limitations": LIMITATIONS.get(ds_id, [])}
    if conflicts: body["collector_conflicts"] = dict(sorted(conflicts.items()))
    return body


def _counts(files):
    c = {}
    for e in files: k = f"{e['class']}:{e.get('status')}"; c[k] = c.get(k, 0) + 1
    return dict(sorted(c.items()))


def publish_provenance(base, ds_id, meta_base, inv, recs, refused):
    """Publish the dataset's provenance document if it differs from the latest one (else nothing). Returns (document path relative to <meta>/provenance,
    {rel: conflict}). The existing protected documents are read FIRST (after an interrupted earlier publication is completed or isolated), so established
    collector provenance is carried forward and never replaced by a changed live collector record (finding G)."""
    acts = _records_ds(meta_base).recover()                          # an interrupted earlier publication is completed or isolated first
    if any(a.startswith("UNRESOLVED") for a in acts): raise I.IntegrityError("provenance records need a person: " + "; ".join(acts))
    body = build_provenance(base, ds_id, inv, recs, refused, established=_established_collector(meta_base, ds_id))
    conflicts = body.get("collector_conflicts", {})
    last, lb = latest_doc(meta_base, ds_id)
    if lb is not None and _canon({k: v for k, v in lb.items() if k != "supersedes"}) == _canon(body): return last, conflicts
    body["supersedes"] = last; data = _canon(body) + b"\n"
    rel = f"{ds_id}/provenance-{hashlib.sha256(data).hexdigest()[:16]}.json"
    _records_ds(meta_base).publish(rel, lambda w: w.write(data))
    return rel, conflicts


# ---------------------------------------------------------------- coverage
def _ranges(months):
    """['YYYY-MM..YYYY-MM', ...] for a set of 'YYYY-MM'."""
    def idx(m): return int(m[:4]) * 12 + int(m[5:]) - 1
    out, ms = [], sorted(months, key=idx)
    for m in ms:
        if out and idx(m) == idx(out[-1][1]) + 1: out[-1][1] = m
        else: out.append([m, m])
    return [a if a == b else f"{a}..{b}" for a, b in out]


def _months_between(a, b):
    y, m = int(a[:4]), int(a[5:]); out = []
    while (y, m) <= (int(b[:4]), int(b[5:])): out.append(f"{y:04d}-{m:02d}"); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def coverage(base, ds_id, files):
    root = Path(base) / DATASETS[ds_id]["root"]; rec = [e for e in files if e["class"] in RECORDED_CLASSES + (SNAPSHOT,)]
    ids = [e["identity"] for e in rec if e.get("identity")]
    if ds_id in ("era5_original", "era5_recent"):
        out = {}
        for lt in ("single", "pressure"):
            ms = {i["month"] for i in ids if i["level_type"] == lt}; out[lt] = {"months": _ranges(ms), "files": len(ms)}
            if ms: out[lt]["missing_inside_span"] = _ranges(set(_months_between(min(ms), max(ms))) - ms)
        pre = sorted(e["path"] for e in rec if (e.get("collector_record") or {}).get("preliminary_expver5", (e.get("collector_record") or {}).get("preliminary")) == "yes")
        out["preliminary_files"] = pre
        out["partial_months"] = sorted(e["path"] for e in rec if "partial" in str((e.get("collector_record") or {}).get("note", "")))
        return out
    if ds_id == "barra_c2":
        boxes, vars_, months = (sorted({i[k] for i in ids}) for k in ("box", "variable", "month"))
        have = {(i["box"], i["variable"], i["month"]) for i in ids}
        span = _months_between(months[0], months[-1]) if months else []
        missing = sorted(f"{b}/{v}/{m}" for b in boxes for v in vars_ for m in span if (b, v, m) not in have)
        return {"boxes": boxes, "variables": vars_, "months": _ranges(set(months)), "expected_box_variable_month": len(boxes) * len(vars_) * len(span),
                "present": len(have), "missing": missing[:200], "missing_count": len(missing)}
    if ds_id == "gfs_reference":
        subs = [i for i in ids if i["kind"] == "grib2_subset"]; cyc = sorted({i["cycle"] for i in subs}); steps = {}
        for i in subs: steps.setdefault(i["cycle"], set()).add(i["step"])
        ncs = {i["cycle"] for i in ids if i["kind"] == "netcdf_conversion"}
        return {"cycles": len(cyc), "days": sorted({c[:8] for c in cyc}), "cycles_with_all_8_steps": sum(len(s) == 8 for s in steps.values()),
                "cycles_without_netcdf": sorted(set(cyc) - ncs), "netcdf_without_cycle": sorted(ncs - set(cyc))}
    if ds_id == "openmeteo_single":
        out = {"runs": len(ids)}
        if ids:
            ds_ = sorted(i["run_date"] for i in ids); a, b = dt.date.fromisoformat(ds_[0]), dt.date.fromisoformat(ds_[-1])
            allds = {(a + dt.timedelta(days=k)).isoformat() for k in range((b - a).days + 1)}
            out.update(first=ds_[0], last=ds_[-1], missing_dates=sorted(allds - set(ds_)))
            runs, missing_models = {}, {}
            for e in rec:
                try:
                    with open(root / e["path"]) as fh: j = json.load(fh)
                except Exception as ex: runs[e["path"]] = f"unreadable: {ex}"; continue
                if j.get("run") != e["identity"]["run_date"] + "T00:00": runs[e["path"]] = j.get("run")
                if j.get("missing"): missing_models[e["path"]] = j["missing"]
            out["run_differs_from_name"] = runs; out["runs_with_missing_models"] = missing_models
            out["issue_time"] = "confirmed: each file's 'run' (timeprov openmeteo_single)"
        return out
    if ds_id == "bom_dwo":
        prods = {}
        for e in rec:
            i = e["identity"]; prods.setdefault(i["product"], set()).add(i["month"])
        partial = []
        for e in rec:
            y, m = map(int, e["identity"]["month"].split("-")); end = dt.datetime(y, m, calendar.monthrange(y, m)[1], 23, 59, tzinfo=dt.timezone(dt.timedelta(hours=10)))
            if os.lstat(root / e["path"]).st_mtime < end.timestamp(): partial.append(e["path"])
        return {"products": {k: _ranges(v) for k, v in sorted(prods.items())},
                "likely_partial_months": {"files": sorted(partial), "evidence": "INFERRED: the file was last written before its month ended (file modification time)"}}
    if ds_id == "mystic_raw":
        out = {}
        for e in rec:
            first, last = _csv_first_last(root / e["path"], "TimeMillis")
            if first is None and last is None:
                out[e["path"]] = {"first_row_utc": None, "last_row_utc": None, "note": "no 'TimeMillis' column named in a header row (a file without a header, or "
                                  "another layout): the column meaning is not stated in the file, so no time is read"}
                continue
            out[e["path"]] = {"first_row_utc": _ms(first), "last_row_utc": _ms(last), "column": "TimeMillis (UTC epoch milliseconds)",
                              "note": "first and last data row in file order (not necessarily the earliest and latest); station clock errors are not corrected"}
        return out
    if ds_id == "openmeteo_hist_prev":
        p = root / "forecast.sqlite"; c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            fc = [dict(zip(("source", "lead_days", "model", "rows", "first_utc", "last_utc"), r)) for r in
                  c.execute("SELECT source, lead_days, model, COUNT(*), MIN(time_utc), MAX(time_utc) FROM fc GROUP BY source, lead_days, model ORDER BY 1, 2, 3")]
            fl = c.execute("SELECT COUNT(*), MIN(fetched_at_utc), MAX(fetched_at_utc) FROM fetch_log").fetchone()
        finally: c.close()
        return {"fc": fc, "fetch_log": {"chunks": fl[0], "first_fetched_utc": fl[1], "last_fetched_utc": fl[2]}}
    return {}


def _ms(v):
    try: return dt.datetime.fromtimestamp(int(v) / 1000, dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"
    except (TypeError, ValueError, OverflowError, OSError): return None if v is None else f"unreadable: {v[:40]!r}"


def _csv_first_last(path, col):
    with open(path, "rb") as f:
        head = f.readline().decode("utf-8", "replace"); first = f.readline().decode("utf-8", "replace")
        f.seek(0, 2); size = f.tell(); f.seek(max(0, size - 65536)); tail = f.read().decode("utf-8", "replace").splitlines()
    cols = next(csv.reader([head]))
    if col not in cols: return None, None
    k = cols.index(col)
    def val(line):
        try: return next(csv.reader([line]))[k]
        except (StopIteration, IndexError): return None
    lastline = next((l for l in reversed(tail) if l.strip()), "")
    return val(first), val(lastline)


# ---------------------------------------------------------------- verification
def verify(base, ds_id, meta_base=None, level=I.FULL):
    """Dataset report (see module docstring). Reads only; never records anything. A damaged record history or unsafe path is a FAILED report, a running writer BUSY."""
    try: return _verify(base, ds_id, meta_base, level)
    except I.Busy as e: return {"dataset": ds_id, "result": "BUSY", "problems": [f"not verified: {e}"], "problem_count": 1}
    except (I.IntegrityError, I.UnsafePath, OSError, ValueError) as e: return {"dataset": ds_id, "result": "FAILED", "problems": [f"{type(e).__name__}: {e}"], "problem_count": 1}


def _verify(base, ds_id, meta_base, level):
    meta_base = Path(meta_base or default_meta(base)); t0 = time.monotonic()
    inv = inventory(base, ds_id, meta_base)
    if inv is None: return {"dataset": ds_id, "result": "FAILED", "problems": [f"data root {DATASETS[ds_id]['root']} is missing"]}
    problems, notes = [], []
    eligible = [rel for rel, c, _ in inv if c in RECORDED_CLASSES]
    meta = meta_base / ds_id
    if eligible and not meta.exists(): return {"dataset": ds_id, "result": "INCOMPLETE", "problems": ["no integrity records yet: run register"], "eligible": len(eligible)}
    rep = _ds(base, meta_base, ds_id).verify(level=level) if meta.exists() else None
    recs = {}
    if rep is not None:
        _, recs, _ = _ds(base, meta_base, ds_id).current()
        problems += [f"{k}: {v}" for k, v in sorted(rep["failed"].items())]; problems += rep["unresolved"]
    pending = [rel for rel in eligible if rel not in recs]
    unclassified = [f"{rel}: {why}" for rel, c, why in inv if c == "unclassified"]
    last, doc = (latest_doc(meta_base, ds_id) if (meta_base / "provenance").exists() else (None, None))
    refused = {e["path"]: e.get("refused") for e in (doc or {}).get("files", []) if e.get("status") == "refused"}
    crec = collector_records(base, ds_id)
    for rel, r in sorted(recs.items()):
        why = collector_problem(ds_id, rel, r["sha256"], r["bytes"], crec)
        if why: problems.append(f"{rel}: integrity record disagrees with the collector record: {why}")
    snaps = {}
    for e in (doc or {}).get("files", []):
        if e.get("class") == SNAPSHOT:
            p = Path(base) / DATASETS[ds_id]["root"] / e["path"]
            if not p.is_file(): problems.append(f"{e['path']}: snapshot file missing"); continue
            if level == I.FULL:
                h, n = I.sha256_file(p); snaps[e["path"]] = "unchanged since snapshot (SHA-256)" if (h, n) == (e["snapshot_sha256"], e["snapshot_bytes"]) else "CHANGED since snapshot (expected only after fetch_forecasts.py; not verified)"
            else: snaps[e["path"]] = "size " + ("matches" if os.path.getsize(p) == e["snapshot_bytes"] else "DIFFERS") + " (routine: not checksum-verified)"
    missing_doc = doc is None
    if missing_doc: notes.append("no provenance document published for this dataset (run register)")
    rp = meta_base / "provenance"
    if rp.exists():
        rr = _records_ds(meta_base).verify(level=I.FULL)
        problems += [f"provenance record {k}: {v}" for k, v in sorted(rr["failed"].items()) if k.startswith(ds_id + "/")]
        if rr["unresolved"]: notes.append("provenance records have unresolved interrupted state (" + "; ".join(rr["unresolved"]) + "): run register to recover")
        if _provenance_blockers(meta_base, ds_id): missing_doc = True
    # Review round 1 findings B and C: every recorded file needs a complete, matching entry in the latest provenance document, and the collector record it was
    # registered with (copied into that protected document) must still equal the collector's file. A missing entry is INCOMPLETE (provenance publication not
    # finished); a disagreement is FAILED (the collector metadata, e.g. a retrieval time, changed after registration).
    prov_missing = []
    if doc is not None:
        entries = {x["path"]: x for x in doc.get("files", [])}
        for rel, r in sorted(recs.items()):
            e = entries.get(rel); why = _provenance_entry_problem(e, r)
            if why is None and unconfirmed_entry(e):                 # finding J: nothing was adopted for it, whatever the live collector file says now
                if rel in _confirmed_files(recs, crec):
                    notes.append(f"{rel}: its collector metadata was unconfirmed in {last} and now equals what it was registered with: run register to publish it"); prov_missing.append(rel)
                else: problems.append(f"{rel}: its collector metadata is unconfirmed in {last} ({e['collector_record_conflict'].get('detail')}); nothing is adopted until exactly the metadata it was registered with is restored")
            elif why is None:
                if crec.get(rel) != _doc_collector(e): problems.append(f"{rel}: the collector record differs from its copy in the provenance document {last} (collector metadata changed after registration)")
                elif "collector_record_conflict" in e: notes.append(f"{rel}: the latest provenance document records a collector-metadata conflict that no longer applies (the live record equals the established copy); run register to publish a document without it")
            elif e is not None and e.get("status") == "recorded": problems.append(f"{rel}: {why}")
            else: prov_missing.append(rel)
        if prov_missing: notes.append(f"{len(prov_missing)} recorded file(s) without a complete entry in the latest provenance document (provenance publication incomplete: run register)")
    if doc is not None:
        inv_now = {rel for rel, c, _ in inv if c in RECORDED_CLASSES}
        inv_doc = {e["path"] for e in doc["files"] if e["class"] in RECORDED_CLASSES}
        if inv_now - inv_doc: notes.append(f"{len(inv_now - inv_doc)} eligible file(s) newer than the latest provenance document")
    not_rec = [f"{rel} ({c})" for rel, c, _ in inv if c in (LIVE, STATE)]
    if problems: result = "FAILED"
    elif pending or unclassified or refused or missing_doc or prov_missing: result = "INCOMPLETE"
    elif not eligible and not snaps: result = "NOT_BASELINED"
    elif not eligible: result = ("SNAPSHOT_CHANGED" if any(v.startswith("CHANGED") or "DIFFERS" in v for v in snaps.values())
                                 else "SNAPSHOT_UNCHANGED" if level == I.FULL else "SIZE_ONLY")
    elif level == I.FULL and (rep is None or rep["checksum_verified"]) and not any(v.startswith("CHANGED") for v in snaps.values()): result = "VERIFIED"
    elif level == I.ROUTINE: result = "SIZE_ONLY"
    else: result = "INCOMPLETE"
    return {"dataset": ds_id, "result": result, "level": level, "recorded": len(recs), "eligible": len(eligible), "pending": pending[:50], "pending_count": len(pending),
            "refused": refused, "unclassified": unclassified, "problems": problems[:200], "problem_count": len(problems), "snapshots": snaps, "notes": notes,
            "without_provenance_entry": prov_missing[:50], "without_provenance_entry_count": len(prov_missing),
            "not_recorded_live_or_state": not_rec, "excluded": [rel for rel, c, _ in inv if c == EXCLUDED], "provenance_document": last,
            "integrity_level_meaning": I.LEVEL_MEANING[level], "seconds": round(time.monotonic() - t0, 1)}


def overhead_bytes(meta_base):
    tot = 0
    for d, _, fs in os.walk(meta_base):
        for f in fs: tot += os.lstat(os.path.join(d, f)).st_size
    return tot


def sha256sum_lines(base, ds_id, meta_base=None):
    """The dataset's integrity records as `sha256sum -c` input ('<sha256>  <path relative to the data root>'), so the checksums can be reproduced with an independent
    tool: cd <data root> && sha256sum -c FILE."""
    meta_base = Path(meta_base or default_meta(base))
    if not (meta_base / ds_id).exists(): return []
    _, recs, _ = _ds(base, meta_base, ds_id).current()
    return [f"{r['sha256']}  {rel}" for rel, r in sorted(recs.items())]


# ---------------------------------------------------------------- verified retrieval (TODO 48)
READ_LIMIT = 1 << 30


class NotVerified(Exception):
    """A retrieval was refused: the file is not a recorded, matching, non-refused file of the dataset (the reason says which)."""


def _provenance_entry_problem(entry, rec):
    """Why a provenance-document entry does not support a recorded file, or None (review round 1 finding C)."""
    if entry is None: return "not in the latest provenance document (provenance publication incomplete: run register)"
    if entry.get("status") != "recorded" or entry.get("class") not in RECORDED_CLASSES: return f"the latest provenance document lists it as {entry.get('class')!r}/{entry.get('status')!r}, not recorded"
    if "refused" in entry: return f"refused at registration ({entry['refused']})"
    if (entry.get("sha256"), entry.get("bytes")) != (rec["sha256"], rec["bytes"]): return "the provenance document's checksum or size differs from the integrity record"
    return None


def _doc_collector(entry):
    """The collector record copied into a provenance-document entry at registration (protected by the document's own integrity record), or None."""
    c = dict((entry or {}).get("collector_record") or {}); c.pop("evidence", None)
    return c or None


def _provenance_blockers(meta_base, ds_id):
    """Unresolved provenance-publication conditions that concern this dataset (finding C), as sentences: an interrupted publication of one of ITS documents; an
    unreadable intent (it cannot be attributed, so it concerns every dataset); a pending head record whose publication cannot be identified. Temporary files of a
    write that never reached its intent cannot have produced a published document; they do not block a dataset (verify still reports them)."""
    if not (Path(meta_base) / "provenance").exists(): return []
    rd = _records_ds(meta_base); _, _, _, head_pending = rd._history(); out = []; readable = False
    for k, v in rd.intents().items():
        if isinstance(v, dict):
            readable = True
            if v["path"].startswith(ds_id + "/"): out.append(f"interrupted publication of provenance document {v['path']}")
        else: out.append(f"unreadable provenance publication intent {k.name}: it cannot be attributed to a dataset")
    if head_pending and not readable: out.append("provenance head record update pending and the publication cannot be identified")
    return out


def _verified_collector_records(base, ds_id, ds, recs):
    """Collector records for retrieval, read only from protected bytes (finding B). GFS: manifest.jsonl is a recorded baseline_record: it must be recorded and the
    bytes parsed are the bytes whose SHA-256 and size match its integrity record (an altered retrieval time is refused, not served). ERA5: manifest.csv is collector
    state (rewritten by the collector, never recorded): the caller compares every row it uses with the copy in the protected provenance document."""
    if DATASETS[ds_id].get("collector") != "gfs": return collector_records(base, ds_id)
    r = recs.get("manifest.jsonl")
    if r is None:
        if os.path.lexists(ds.root / "manifest.jsonl"): raise NotVerified(f"{ds_id}: the collector manifest exists but is not recorded: collector metadata not trusted")
        return {}
    try:
        with open(I.resolve(ds.root, "manifest.jsonl"), "rb") as f: data = f.read(r["bytes"] + 1)
    except (OSError, I.UnsafePath) as e: raise NotVerified(f"{ds_id}: the collector manifest cannot be read ({type(e).__name__})") from None
    if len(data) != r["bytes"] or hashlib.sha256(data).hexdigest() != r["sha256"]:
        raise NotVerified(f"{ds_id}: the collector manifest does not match its integrity record (changed after registration): collector metadata, including "
                          "retrieval times, not trusted")
    return collector_records(base, ds_id, gfs_manifest_text=data.decode())


def read_verified(base, ds_id, rel, meta_base=None, limit=READ_LIMIT):
    """(bytes, info) for one file of a dataset, ONLY if: the dataset's record history is intact and has no unresolved state; the file is recorded (baseline or
    baseline_record); the LATEST provenance document of the dataset exists, verifies against its own integrity record and lists the file as recorded with the
    same SHA-256 and size (no complete matching provenance = refused, finding C); no unresolved provenance publication concerns the dataset; the bytes READ (the
    ones returned) have the recorded size and SHA-256; and the collector record, read only from protected bytes, equals the copy registered in the provenance
    document (finding B). Snapshot, live, state, excluded, unclassified, pending and refused files are refused (NotVerified).
    info: the record, identity, the collector record (the protected provenance copy), the provenance document, the source's timeprov provenance and the file's
    availability to Altura (timeprov.derive_availability from that protected collector record: GFS = the collector's retrieval time (Altura's receipt, confirmed);
    ERA5 = the collector's downloaded_at, treated as estimated per timeprov; everything else unknown). Availability is never inferred from the data's own times or
    from the file existing now, and a collector record that changed after registration is refused rather than served."""
    meta_base = Path(meta_base or default_meta(base)); spec = DATASETS[ds_id]
    cls, why = classify(spec, rel)
    if cls not in RECORDED_CLASSES: raise NotVerified(f"{rel}: class {cls} ({why}) is never served as verified")
    if not (meta_base / ds_id).exists(): raise NotVerified(f"{ds_id}: no integrity records")
    if not (meta_base / "provenance").exists(): raise NotVerified(f"{ds_id}: no provenance document (registration incomplete: run register)")
    try:
        ds = _ds(base, meta_base, ds_id); gen, recs, _, pending = ds._history()
        unresolved = ds._unresolved(pending)
        if unresolved: raise NotVerified(f"{ds_id}: unresolved integrity state ({'; '.join(unresolved)})")
        r = recs.get(rel)
        if r is None: raise NotVerified(f"{rel}: not recorded")
        blockers = _provenance_blockers(meta_base, ds_id)
        if blockers: raise NotVerified(f"{ds_id}: unresolved provenance publication ({'; '.join(blockers)}): run register to recover")
        last, doc = latest_doc(meta_base, ds_id)
    except (I.IntegrityError, I.UnsafePath) as e: raise NotVerified(f"{ds_id}: {type(e).__name__}: {e}") from None
    if doc is None: raise NotVerified(f"{ds_id}: no provenance document (registration incomplete: run register)")
    e = {x["path"]: x for x in doc.get("files", [])}.get(rel)
    why = _provenance_entry_problem(e, r)
    if why: raise NotVerified(f"{rel}: {why} ({last})")
    if unconfirmed_entry(e): raise NotVerified(f"{rel}: its collector metadata (or its absence) was not confirmed at registration and nothing is adopted ({last}): its "
                                               "retrieval or download time is not trusted; restore exactly the collector metadata it was registered with and run register")
    p = I.resolve(ds.root, rel)
    if os.lstat(p).st_size > limit: raise NotVerified(f"{rel}: {os.lstat(p).st_size} bytes is over the read limit {limit}; use verify() for whole-dataset checks")
    with open(p, "rb") as f: data = f.read(limit + 1)
    if len(data) != r["bytes"] or hashlib.sha256(data).hexdigest() != r["sha256"]: raise NotVerified(f"{rel}: the bytes read do not match the integrity record")
    if spec.get("collector") == "gfs" and not (spec["identity"](rel) and not rel.endswith(".nc")): crecs = {}   # no collector record exists for it (NetCDF, records)
    else: crecs = _verified_collector_records(base, ds_id, ds, recs)
    crec = crecs.get(rel)
    why = collector_problem(ds_id, rel, r["sha256"], r["bytes"], crecs)
    if why: raise NotVerified(f"{rel}: {why}")
    dc = _doc_collector(e)
    if crec != dc: raise NotVerified(f"{rel}: the collector record differs from its copy in the provenance document {last} (collector metadata changed after "
                                     "registration): its retrieval or download time is not trusted")
    info = {"dataset": ds_id, "path": rel, "record": r, "identity": spec["identity"](rel), "collector_record": dc, "provenance_document": last,
            "provenance": {s: timeprov.SOURCES[s] for s in spec["sources"]}, "availability": file_availability(ds_id, dc)}
    return data, info


def file_availability(ds_id, crec):
    """timeprov.Availability of a whole file to Altura, from what its collector recorded (never from the data's own valid times)."""
    kind = DATASETS[ds_id].get("collector"); T = timeprov
    if kind == "gfs" and crec and crec.get("retrieved_utc"):
        return T.derive_availability(retrieval=T.TimeValue(T.parse_utc(crec["retrieved_utc"]), "confirmed", "GFS collector manifest retrieved_utc (Altura's receipt)"))
    if kind == "era5" and crec and crec.get("downloaded_at"):
        return T.derive_availability(publication=T.TimeValue(T.parse_utc(crec["downloaded_at"]), "estimated",
                                                             "ERA5 collector manifest downloaded_at (written by the collector per month file; timeprov: estimated)"))
    return T.derive_availability()
