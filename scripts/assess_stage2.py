"""Collection-integrity Stage 2, LOCAL ONLY: align, classify and monitor raw archive files (src/pgforecast/rawalign.py, covmonitor.py). No network; the raw archives are only read.
Reads <out>/stage1/raw_archive_v1/*.json.gz (schema versions 1 and 2, compatibility path, no collection-time checksum) and <out>/stage3/raw_archive_v3/*.json.gz (schema version 3:
read ONLY through archivestore.read_verified, which checks the separate SHA-256 checksum record; Stage 3, 2026-12-07). Writes, under <out>/stage2/ (git-ignored, local):
  assessments/<archive stem>.assessment.json   one per archive; carries the source file name and SHA-256, assessment_version and coverage_register_version (version 3: also archive_id,
                                               collection_status, stage3_verified); no wall-clock time, so re-running on the same archive writes identical bytes
  monitoring/state.json                        the evidence store (keyed by archive_time_utc for versions 1/2 and by archive_id for version 3: replaying never duplicates evidence)
FAILURE ISOLATION (Stage 3 decision 5): an archive that cannot be read or verified is reported and skipped; the others are still assessed. A version 3 archive that fails verification
is moved to <out>/stage3/quarantine/ (never deleted) so its contents cannot enter downstream processing; version 1/2 files are never moved or changed. A failure to quarantine is
reported (QUARANTINE FAILED) and the run continues with the next archive.
VERIFICATION AFTER ASSESSMENT (correction A, 2026-12-07): when an archive that was assessed earlier fails verification, changes, becomes unreadable, or (Stage 3) vanishes from the
published folder, its earlier assessment is kept with every key unchanged plus `source_verification` (status, reason, quarantine folder, time), and its monitoring evidence is
SUSPENDED in state.json (kept, counts for nothing). Both are persistent; a flagged assessment is never reassessed or reactivated automatically.
RECONCILIATION (final verification corrections, 2026-12-07): every run first re-derives the suspensions from the assessment flags (a monitoring state that could not be saved, or
a run killed before saving it, is repaired: RECONCILED), and retries the quarantine of flagged Stage 3 archives still (or partly) in the published folder (QUARANTINE RETRIED);
a flagged archive that verifies again is left in place and stays suspended. A monitoring state that cannot be read is never overwritten; one that cannot be saved, or an
assessment that cannot be read, is reported ("cannot be trusted") and, when the state can still be written, marked in state.json `reconciliation` until a run completes. Exit status: 0 all assessed,
1 no archive found, 2 at least one archive failed or lost its verification (listed). Monitoring read-modify-write is serialised with an exclusive lock (concurrent runs cannot lose evidence).
Prints per-model classes, any coverage-change flags (runs of >= --threshold days, default 7) and what is still being watched. It changes no expectation and no input.
Usage: python scripts/assess_stage2.py [--threshold N] [--no-monitor] [archive file ...]"""
import datetime as dt, fcntl, hashlib, json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import archivestore, covmonitor, rawalign, rawarchive


def _write(path, text):
    """Atomic replace from a unique temporary file (derived output; deterministic bytes)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".part")
    try:
        with os.fdopen(fd, "w") as f: f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def load(f, dirs):
    """(record, source) for one archive file, or raises. Version 3 only through read_verified; everything else through the version 1/2 reader (which refuses version 3)."""
    data = f.read_bytes(); src = {"file": f.name, "sha256": hashlib.sha256(data).hexdigest()}
    if archivestore.NAME_RE.match(f.name) or f.with_name(f.name + ".sha256").exists() or (dirs and f.parent.resolve() == dirs["published"]):
        rec = archivestore.read_verified(f); src["stage3_verified"] = True
        return rec, src
    return rawarchive.read_record(f), src


MEANING = ("The original archive of this assessment can no longer be verified. The assessment is kept unchanged for traceability; its values are not assumed incorrect, "
           "but its monitoring evidence is suspended and it must not be used for coverage monitoring, training or validation until reviewed by hand.")


def flag(out, stem, info, clock):
    """Add `source_verification` to an existing assessment (every earlier key kept unchanged). Returns the assessment dict, or None if there is none. An existing flag is kept."""
    path = out / (stem + ".assessment.json")
    if not path.exists(): return None
    raw = path.read_bytes(); a = json.loads(raw)
    if "source_verification" in a: return a
    a["source_verification"] = {**info, "detected_utc": rawarchive.utc_str(clock()), "assessment_sha256_before_flag": hashlib.sha256(raw).hexdigest(), "meaning": MEANING}
    _write(path, json.dumps(a, indent=1, sort_keys=True)); return a


def note_quarantine(path, a, folder):
    """Record a quarantine folder in an existing flag (the first in `quarantine`, later ones in `further_quarantine`); idempotent."""
    sv = a["source_verification"]
    if folder in [sv.get("quarantine"), *sv.get("further_quarantine", [])]: return
    if not sv.get("quarantine"): sv["quarantine"] = folder
    else: sv.setdefault("further_quarantine", []).append(folder)
    _write(path, json.dumps(a, indent=1, sort_keys=True))


def quarantined_in(dirs, name):
    """Quarantine folders that hold a file called `name` (sorted; empty if none or no quarantine folder)."""
    q = dirs["quarantine"]
    return sorted(d.name for d in q.iterdir() if (d / name).exists()) if q.is_dir() else []


def assessment_keys(out, stem, name):
    """Monitoring keys of one archive: its id from a Stage 3 name and the key of its earlier assessment, if readable."""
    keys = set(); m = archivestore.NAME_RE.match(name)
    if m: keys.add(m.group(2))
    try: keys.add(covmonitor.archive_key(json.loads((out / (stem + ".assessment.json")).read_text())["source"]))
    except Exception: pass
    return keys


def main(files=None, base=None, threshold=covmonitor.DEFAULT_THRESHOLD_DAYS, monitor=True, clock=None):
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    base = Path(base) if base else Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT / "data" / "local_out"
    out = rawarchive.check_resolved(base / "stage2" / "assessments", ROOT); mon = rawarchive.check_resolved(base / "stage2" / "monitoring", ROOT); sp = mon / "state.json"
    dirs = archivestore.stage3_dirs(base, ROOT, env={}, create=False)                     # checked against the operational folders; created only if version 3 files exist
    explicit = bool(files)
    if files: files = [Path(f) for f in files]
    else:
        files = sorted((base / "stage1" / "raw_archive_v1").glob("*.json.gz"))
        if dirs["published"].is_dir():
            v3, other = archivestore.list_published(dirs["published"]); files += v3
            for n in other: print(f"note: {n} in the Stage 3 folder is not an archive; ignored")
    out.mkdir(parents=True, exist_ok=True); mon.mkdir(parents=True, exist_ok=True); failed = []; untrusted = []
    lock = os.open(mon / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for t in sorted([*mon.glob(".state.json.*.part"), *out.glob(".*.assessment.json.*.part")]):   # derived output of a writer killed mid-write; no writer can own it under the lock
            try: t.unlink(); print(f"note: removed the unfinished temporary file {t.name} of an interrupted earlier run (derived output only)")
            except OSError as e: print(f"note: could not remove {t.name} ({type(e).__name__})")
        try: state = covmonitor.read_state(sp); state_ok = True
        except Exception as e:                                                        # never overwritten: it may hold evidence that is still needed
            print(f"MONITORING STATE UNREADABLE ({type(e).__name__}): {sp} is left unchanged and cannot be trusted; monitoring skipped in this run")
            state = covmonitor.new_state(); state_ok = False; untrusted.append(f"state.json unreadable ({type(e).__name__})")
        dirty = False

        def suspend_keys(keys, info):
            nonlocal dirty
            for k in sorted(keys): dirty |= covmonitor.suspend(state, k, info)

        def unverifiable(f, stem, status, reason, quarantine=None):
            """Correction A: suspend the evidence FIRST (in memory; saved at the end, re-derived from the flag on any later run if that save fails), then flag the earlier
            assessment. Never raises (a storage problem is reported)."""
            info = {"status": status, "reason": str(reason)[:300], "source_file": f.name, "quarantine": quarantine}
            m = archivestore.NAME_RE.match(f.name)
            if m: info["archive_id"] = m.group(2)
            keys = assessment_keys(out, stem, f.name); has = (out / (stem + ".assessment.json")).exists()
            suspend_keys(keys, {**info, "assessment": stem + ".assessment.json" if has else None})
            try:
                a = flag(out, stem, info, clock)
                if a or keys: print(f"  earlier assessment flagged and its monitoring evidence SUSPENDED ({status}): {stem}")
            except Exception as e:
                print(f"FLAG FAILED {f.name}: {type(e).__name__}: {str(e)[:200]} (evidence suspended; reported; nothing accepted)"); failed.append(f.name)

        def requarantine(ap, a, name):
            """Move what is left of a flagged Stage 3 archive (archive and/or checksum record) from the published folder to quarantine, and record every quarantine folder
            holding its files in the flag. A failure is reported and retried on the next run; the flag and suspension stay."""
            f = dirs["published"] / name; left = [x for x in (f, f.with_name(name + ".sha256")) if x.exists()]
            try:
                if left:
                    failed.append(name); q = archivestore.isolate(archivestore.stage3_dirs(base, ROOT, env={}), left, f"retry: {a['source_verification'].get('reason', '')}", clock).name
                    print(f"QUARANTINE RETRIED {name}: {[x.name for x in left]} -> isolated in {q}")
                for q in sorted(set(quarantined_in(dirs, name) + quarantined_in(dirs, name + ".sha256"))): note_quarantine(ap, a, q)
            except Exception as e:
                failed.append(name)
                print(f"QUARANTINE FAILED {name} ({type(e).__name__}: {str(e)[:150]}): files left in place, NOT accepted; still flagged and suspended; retried on the next run")

        # RECONCILIATION (final verification corrections, 2026-12-07): every run first re-derives the suspensions from the assessment flags (so a monitoring state that could not
        # be saved, or a run killed before saving it, never leaves evidence active), and retries the quarantine of flagged Stage 3 archives still in the published folder.
        # Never reinstates anything; idempotent.
        for ap in sorted(out.glob("*.assessment.json")):
            stem = ap.name.removesuffix(".assessment.json")
            try: a = json.loads(ap.read_text())
            except Exception as e:
                print(f"ASSESSMENT UNREADABLE {ap.name} ({type(e).__name__}): whether its source failed verification is unknown; the monitoring state cannot be trusted")
                untrusted.append(f"{ap.name} unreadable ({type(e).__name__})"); continue
            sv = a.get("source_verification")
            if not sv: continue
            keys = {k for k in (sv.get("archive_id"),) if k}
            try: keys.add(covmonitor.archive_key(a["source"]))
            except Exception: pass
            missing = [k for k in keys if k not in state.get("suspended", {})]
            if missing:
                suspend_keys(missing, {k: sv.get(k) for k in ("status", "reason", "source_file", "archive_id", "quarantine")} | {"assessment": ap.name})
                print(f"RECONCILED {sv['source_file']}: monitoring evidence suspended from its assessment flag ({sv['status']})")
            name = sv.get("source_file", ""); m = archivestore.NAME_RE.match(name)
            if not (m and dirs["published"].is_dir()): continue                        # version 1/2 files are never moved
            f = dirs["published"] / name
            if f.exists():
                try:
                    archivestore.read_verified(f)
                    print(f"SUSPENDED {name}: the file now verifies again (put back by hand?) but stays suspended; reinstating is a manual decision"); continue
                except Exception: pass
            requarantine(ap, a, name)

        for f in files:
            stem = f.name.removesuffix(".json.gz"); prev = out / (stem + ".assessment.json"); pa = None
            if prev.exists():
                try: pa = json.loads(prev.read_text())
                except ValueError: pa = None
            if pa and "source_verification" in pa:
                print(f"SUSPENDED {f.name}: {pa['source_verification']['status']} on {pa['source_verification']['detected_utc']}; not reassessed (manual review required to reinstate)"); continue
            if not f.exists(): continue                                                # quarantined by the reconciliation above
            try:
                rec, src = load(f, dirs if dirs["published"].is_dir() else None)
                if pa and pa.get("source", {}).get("sha256") not in (None, src["sha256"]):
                    raise archivestore.IntegrityError(f"{f.name}: bytes differ from the archive assessed earlier (SHA-256 {pa['source']['sha256'][:12]}... now {src['sha256'][:12]}...)")
                if src.get("stage3_verified") and dirs["published"].is_dir() and f.resolve().parent == dirs["published"]: src["published_in"] = "stage3/raw_archive_v3"
                res, _ = rawalign.assess_record(rec, source=src)
            except archivestore.IntegrityError as e:
                msg = f"VERIFICATION FAILED {f.name}: {e}"; q = None
                if f.exists() and dirs["published"].is_dir() and f.resolve().parent == dirs["published"]:
                    try:                                                              # correction B: a quarantine failure is reported, never stops the run
                        d = archivestore.stage3_dirs(base, ROOT, env={}); q = archivestore.isolate(d, [f, f.with_name(f.name + ".sha256")], str(e), clock).name; msg += f" -> isolated in {q}"
                    except Exception as qe:
                        moved = quarantined_in(dirs, f.name); q = moved[0] if moved else None
                        msg += f"; QUARANTINE FAILED ({type(qe).__name__}: {str(qe)[:150]}): " + ("partly moved, the rest is retried on the next run" if q else "files left in place") + ", NOT accepted"
                print(msg); failed.append(f.name); unverifiable(f, stem, "source_failed_verification", e, q); continue
            except Exception as e:                                                    # one unreadable archive never stops the others
                print(f"UNREADABLE {f.name}: {type(e).__name__}: {str(e)[:200]} (not moved; nothing assessed)"); failed.append(f.name)
                if pa: unverifiable(f, stem, "source_unreadable", f"{type(e).__name__}: {e}")
                continue
            try: _write(prev, json.dumps(res, indent=1, sort_keys=True))
            except Exception as e:
                print(f"ASSESSMENT NOT SAVED {f.name}: {type(e).__name__}; its evidence is not recorded in this run"); failed.append(f.name); continue
            for m, x in res["models"].items():
                print(f.name, m, x["class"], {p: pa_["class"] for p, pa_ in x["points"].items()}, "warnings:", x["warnings"])
            if res["source"].get("collection_status") == "incomplete": print(f"  note: {f.name} is a recovered INCOMPLETE collection (storage verified; see its collection.missing_work)")
            if monitor and res["coverage"] and res["coverage"].get("first_local_day"): dirty |= covmonitor.add(state, covmonitor.observe(res))
        if not explicit:                                                              # sources of earlier Stage 3 assessments that have vanished (quarantined or removed)
            for ap in sorted(out.glob("*.assessment.json")):
                try: a = json.loads(ap.read_text())
                except ValueError: continue
                s_ = a.get("source", {})
                if "source_verification" in a or s_.get("published_in") != "stage3/raw_archive_v3": continue
                if not (dirs["published"] / s_["file"]).exists():
                    qs = quarantined_in(dirs, s_["file"])
                    print(f"SOURCE MISSING {s_['file']}: its verified archive is no longer in the published folder" + (f" (found in quarantine {qs})" if qs else "")); failed.append(s_["file"])
                    unverifiable(dirs["published"] / s_["file"], ap.name.removesuffix(".assessment.json"), "source_missing",
                                 "the archive is no longer in stage3/raw_archive_v3 (quarantined or removed)", qs[0] if qs else None)
                    try: a2 = json.loads(ap.read_text())
                    except Exception: continue
                    if "source_verification" in a2: requarantine(ap, a2, s_["file"])            # e.g. a checksum record left behind by an interrupted quarantine
        if untrusted and state_ok:                                                    # persistent marker for readers of state.json; removed once reconciliation is complete
            covmonitor.mark_untrusted(state, untrusted, rawarchive.utc_str(clock())); dirty = True
        elif state_ok: dirty |= covmonitor.clear_untrusted(state)
        if state_ok and (monitor or dirty):
            try: covmonitor.write_state(sp, state)
            except Exception as e:
                print(f"MONITORING STATE NOT SAVED ({type(e).__name__}: {str(e)[:150]}): the saved state cannot be trusted until a later run reconciles it from the assessment flags")
                untrusted.append(f"state.json not saved ({type(e).__name__})")
        if monitor and state_ok:
            r = covmonitor.review(state, threshold)
            print(f"monitoring: {len(covmonitor.active_archives(state))} active archive(s) of evidence ({r['suspended']} suspended); threshold {threshold} days; {len(r['flags'])} flag(s) for manual review; {len(r['watching'])} deviation(s) being watched; {len(r['excluded'])} excluded (malformed calendar day)")
            for x in r["flags"]: print("  FLAG", x)
            for x in r["watching"]: print("  watching", x)
            for x in r["excluded"]: print(f"  EXCLUDED {x['archive']}: {x['reason']} (day {x['day']}); its evidence is kept in state.json but counts for nothing")
        if untrusted: print(f"MONITORING STATE cannot be trusted (reconciliation incomplete): {untrusted}")
    finally:
        os.close(lock)
    if failed: print(f"{len(failed)} archive(s) failed: {sorted(set(failed))}")
    return 1 if not files and not failed and not untrusted else (2 if failed or untrusted else 0)

if __name__ == "__main__":
    a = sys.argv[1:]; th = int(a[a.index("--threshold") + 1]) if "--threshold" in a else covmonitor.DEFAULT_THRESHOLD_DAYS
    rest = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--threshold")]
    sys.exit(main(rest or None, threshold=th, monitor="--no-monitor" not in a))
