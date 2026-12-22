#!/usr/bin/env python3
"""NOAA GFS bulk historical collection (TODO 25 / design/data_foundation.md B; Fabian's approval 2026-12-23): orchestrates the EXISTING tools, unchanged.

Follow mode (default, Fabian's approval 2026-12-23): the script keeps running. Every new release (cycles 00, 06, 12 and 18 UTC, tried from 4 hours after the nominal
time and retried every scan until the provider has published all 8 files; younger than 48 hours counts as "new") is collected BEFORE the historical backlog and may use
2 extra slots beyond --cycles-parallel, so a new release never waits for the backlog. `--once` gives the earlier behaviour: one pass over the backlog, then exit.
Backlog: every UTC day from yesterday back to --start (default 2022-01-01), newest first, and every cycle 18, 12, 06, 00. For each cycle:
  1. fetch_gfs_ref.py   the approved GRIB2 messages of anl + f000..f006 (byte ranges from the NOAA AWS open bucket; skips files already verified in the work folder),
  2. convert_cycle.py   the lossless regional NetCDF (packed GRIB integer codes, area N-20 S-50 W110 E160),
  3. verify_cycle.py    exact comparison of every value, mask, metadata key and timestamp with the GRIB messages (the cycle is accepted only if it exits 0),
  4. publish            NetCDF -> ROOT/netcdf/gfs.DAY/ (hard link, never replaces), records (manifest lines, provider .idx files, convert and verify results)
                        -> ROOT/records/DAY_CC/, then the work folder with the global GRIB2 subsets is removed (the approved design stores the regional NetCDF:
                        about 77 GB for 2022 to now against about 1.9 TB of GRIB2 transferred; the free disk is smaller than that).
A cycle is DONE when ROOT/records/DAY_CC/verify.json (failures 0) and its NetCDF exist, or when the earlier reference collection (data/raw/gfs_reference) already holds it
verified. Done cycles are skipped, never fetched again. One work folder per cycle keeps every manifest small and every failure isolated.

Recovery: every start removes partial files (*.part), then resumes each unfinished cycle from the files its work folder already verified; nothing finished is redone.
Locking: one exclusive lock (ROOT/.lock) so two collectors never run together. Provider: NOAA's AWS bucket publishes no request limit; --cycles-parallel x 8 range
requests per file, transient errors retried with back-off by the fetcher; this script adds a pause after a failed cycle and stops on repeated failure.
Exit codes: 0 finished (--once only: back to --start, or no data older than the provider's start), 1 another collector running, 2 fatal (disk low, tools missing),
3 some cycles failed (listed in ROOT/failures.jsonl; a cycle with 3 recorded failures is skipped until someone looks), 75 temporary trouble (network): restart later.
usage: collect_gfs_bulk.py [--start 2022-01-01] [--cycles-parallel 3] [--min-free-gb 100] [--limit-cycles N] [--once] [--root DIR]"""
import argparse, datetime as dt, fcntl, json, os, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
TOOLS = Path(__file__).resolve().parent
REF = REPO / "data" / "raw" / "gfs_reference"
PY_TOOLS = REF / "venv" / "bin" / "python"
CYCLES = ["18", "12", "06", "00"]
STEPS = ["anl"] + [f"f{n:03d}" for n in range(7)]
MAX_FAILS = 3
log_lock = threading.Lock()


def say(root, msg):
    line = f"{dt.datetime.now(dt.timezone.utc):%F %T}Z {msg}"
    with log_lock:
        print(line, flush=True)
        with open(root / "progress.log", "a") as f:
            f.write(line + "\n")


def fsync_dir(d):
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def jsonl(path):
    out = []
    if path.exists():
        for l in path.read_text().splitlines():
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def append(path, rec):
    with log_lock:
        with open(path, "a") as f:
            f.write(json.dumps(rec) + "\n"); f.flush(); os.fsync(f.fileno())


def reference_done():
    """Cycles the earlier reference collection already holds, verified with 0 failures and with the NetCDF present."""
    done = set()
    for r in jsonl(REF / "netcdf" / "verify.jsonl"):
        if r.get("failures") == 0:
            day, cyc = r["cycle"].split("/")
            if (REF / "netcdf" / f"gfs.{day}" / f"gfs.t{cyc}z.regional.nc").exists():
                done.add((day, cyc))
    return done


def is_done(root, day, cyc):
    v = root / "records" / f"{day}_{cyc}" / "verify.json"
    nc = root / "netcdf" / f"gfs.{day}" / f"gfs.t{cyc}z.regional.nc"
    if not (v.exists() and nc.exists()):
        return False
    try:
        return json.loads(v.read_text()).get("failures") == 0
    except ValueError:
        return False


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


class Temporary(Exception):
    pass


class NotPublished(Exception):
    pass


def work_cycle(root, day, cyc, workers):
    """Returns ('ok', info) or raises Temporary / NotPublished / RuntimeError."""
    work = root / "work" / f"{day}_{cyc}"
    work.mkdir(parents=True, exist_ok=True)
    for p in work.rglob("*.part"):
        p.unlink()
    d = dt.datetime.strptime(day, "%Y%m%d").date()
    t0 = time.time()
    man = work / "manifest.jsonl"
    ok = {r["key"] for r in jsonl(man) if r.get("status") == "ok" and (work / r["path"]).exists() and (work / r["path"]).stat().st_size == r["size"]}
    if len(ok) < len(STEPS):
        rc, out, err = run(["python3", "-I", str(TOOLS / "fetch_gfs_ref.py"), str(work), "--days", d.isoformat(), "--cycles", cyc, "--workers", str(workers)], REPO)
        ok = {r["key"] for r in jsonl(man) if r.get("status") == "ok" and (work / r["path"]).exists()}
        if len(ok) < len(STEPS):
            fails = " | ".join(l for l in out.splitlines() if l.startswith("FAIL"))[:400] or err[-300:]
            if "HTTP Error 404" in fails or "HTTP Error 403" in fails:
                raise NotPublished(fails)
            raise Temporary(fails or f"fetch rc={rc}")
    t_fetch = time.time() - t0
    nc_work = work / "netcdf" / f"gfs.{day}" / f"gfs.t{cyc}z.regional.nc"
    if not nc_work.exists():
        rc, out, err = run([str(PY_TOOLS), "-I", str(TOOLS / "convert_cycle.py"), ".", day, cyc], work)
        if rc != 0:
            raise RuntimeError(f"convert failed rc={rc}: {(err or out)[-300:]}")
        (work / "convert.json").write_text(out)
    rc, out, err = run([str(PY_TOOLS), "-I", str(TOOLS / "verify_cycle.py"), ".", day, cyc], work)
    if rc != 0:
        failed = nc_work.with_name(nc_work.name + ".verify_failed")
        os.replace(nc_work, failed)                     # never published; reconversion possible on the next try
        raise RuntimeError(f"verification failed rc={rc}: {(out or err)[-400:]}")
    res = json.loads(out.strip().splitlines()[-1])
    if res.get("failures") != 0:
        raise RuntimeError(f"verification reported failures: {out[-300:]}")
    (work / "verify.json").write_text(json.dumps(res))
    # publish: the NetCDF first (hard link; an existing name must be the same file), then the records, then the work folder goes
    final = root / "netcdf" / f"gfs.{day}" / nc_work.name
    final.parent.mkdir(parents=True, exist_ok=True)
    if final.exists():
        if not os.path.samefile(final, nc_work):
            raise RuntimeError(f"{final} exists and is not the verified file; not replaced")
    else:
        os.link(nc_work, final)
    fsync_dir(final.parent)
    rec_tmp = root / "records" / f"{day}_{cyc}.tmp"
    rec = root / "records" / f"{day}_{cyc}"
    if rec_tmp.exists():
        shutil.rmtree(rec_tmp)
    rec_tmp.mkdir(parents=True)
    shutil.copy2(man, rec_tmp / "manifest.jsonl")
    for p in (work / "staging").rglob("*.idx"):
        shutil.copy2(p, rec_tmp / p.name.replace(".sub.grb2", ""))
    for n in ("convert.json", "verify.json"):
        if (work / n).exists():
            shutil.copy2(work / n, rec_tmp / n)
    if rec.exists():
        shutil.rmtree(rec)                              # only an earlier, unfinished records folder (verify.json written last below)
    os.replace(rec_tmp, rec)
    fsync_dir(rec.parent)
    nbytes = sum(r["size"] for r in jsonl(man) if r.get("status") == "ok")
    shutil.rmtree(work)                                 # the global GRIB2 subsets: the verified regional NetCDF is the stored form
    return dict(grib_mb=round(nbytes / 1e6), nc_mb=round(final.stat().st_size / 1e6, 1), fetch_s=round(t_fetch), total_s=round(time.time() - t0))


AVAILABLE_AFTER_H = 4.0      # GFS 0.25 degree f006 is published about 4 to 4.5 hours after the nominal time: do not ask earlier
NEW_WITHIN_H = 48.0          # a cycle younger than this is a "new release": scheduled before the backlog
GIVE_UP_H = 36.0             # a cycle older than this that the provider still does not have is a failure (recorded), not "not published yet"
NEW_EXTRA_SLOTS = 2          # slots beyond --cycles-parallel that only new releases may use
RESCAN_S = 120


def cycle_time(day, cyc):
    return dt.datetime.strptime(day + cyc, "%Y%m%d%H").replace(tzinfo=dt.timezone.utc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2022-01-01"); ap.add_argument("--cycles-parallel", type=int, default=3)
    ap.add_argument("--workers", type=int, default=8); ap.add_argument("--min-free-gb", type=float, default=100)
    ap.add_argument("--limit-cycles", type=int, default=0); ap.add_argument("--root", default=str(REPO / "data" / "raw" / "gfs_bulk"))
    ap.add_argument("--once", action="store_true", help="one pass over the backlog, then exit (default: keep following new releases)")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    lock = open(root / ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another GFS bulk collector is running", flush=True); sys.exit(1)
    if not PY_TOOLS.exists():
        say(root, f"FATAL: {PY_TOOLS} missing"); sys.exit(2)
    for p in root.rglob("*.part"):
        p.unlink()
    for w in sorted((root / "work").glob("*_*")) if (root / "work").exists() else []:
        day, cyc = w.name.split("_")
        if is_done(root, day, cyc):
            shutil.rmtree(w)                            # finished before a stop that came between publication and clean-up
    start = dt.date.fromisoformat(a.start)
    ref = reference_done()
    fails = {}
    for r in jsonl(root / "failures.jsonl"):
        fails[r["cycle"]] = fails.get(r["cycle"], 0) + 1
    done = set()
    stats = dict(ok=0, failed=0, grib_mb=0, nc_mb=0.0)
    st = dict(consec_temp=0, consec_404=0, backlog_closed=False, backlog_left=0, exit_code=0)
    stop = threading.Event()
    retry_after = {}                                    # (day, cyc) -> time before which a not-yet-published new release is not asked again
    announced = set()

    def scan():
        """Cycles still to collect, in priority order: new releases first, then the backlog, each newest first. Returns (new, backlog)."""
        now = dt.datetime.now(dt.timezone.utc)
        new, back = [], []
        d = now.date()
        while d >= start:
            day = f"{d:%Y%m%d}"
            for c in CYCLES:
                key = (day, c)
                if key in done:
                    continue
                age_h = (now - cycle_time(day, c)).total_seconds() / 3600
                if age_h < AVAILABLE_AFTER_H:
                    continue
                if is_done(root, day, c):
                    done.add(key); continue
                if key in ref:
                    continue
                if fails.get(f"{day}/{c}", 0) >= MAX_FAILS:
                    continue
                if age_h < NEW_WITHIN_H:
                    if retry_after.get(key, now) <= now:
                        new.append(key)
                elif not st["backlog_closed"]:
                    back.append(key)
            d -= dt.timedelta(days=1)
        return new, back

    def job(key):
        day, c = key
        if stop.is_set():
            return None
        if key in done or is_done(root, day, c):        # finished meanwhile (a stale entry in the queue): never run a cycle twice
            done.add(key); return None
        free = shutil.disk_usage(root).free / 1e9
        if free < a.min_free_gb:
            say(root, f"FATAL: free disk {free:.0f} GB is below {a.min_free_gb:.0f} GB; stopping (exit 2)")
            st["exit_code"] = 2; stop.set(); return None
        age_h = (dt.datetime.now(dt.timezone.utc) - cycle_time(day, c)).total_seconds() / 3600
        try:
            info = work_cycle(root, day, c, a.workers)
            st["consec_temp"] = 0; st["consec_404"] = 0
            done.add(key)
            stats["ok"] += 1; stats["grib_mb"] += info["grib_mb"]; stats["nc_mb"] += info["nc_mb"]
            kind = "NEW release" if age_h < NEW_WITHIN_H else "backlog"
            say(root, f"ok {day}/{c} ({kind}): {info['grib_mb']} MB fetched in {info['fetch_s']} s, NetCDF {info['nc_mb']} MB, {info['total_s']} s in all "
                      f"| {stats['ok']} this run, backlog left about {st['backlog_left']}")
        except NotPublished as e:
            if age_h < GIVE_UP_H:                       # not published yet: not a failure; ask again later
                retry_after[key] = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)
                if key not in announced:
                    announced.add(key); say(root, f"{day}/{c} not published yet (age {age_h:.1f} h); will ask again")
                return None
            st["consec_404"] += 1; stats["failed"] += 1; fails[f"{day}/{c}"] = fails.get(f"{day}/{c}", 0) + 1
            append(root / "failures.jsonl", dict(cycle=f"{day}/{c}", kind="not_published", error=str(e)[:300], utc=dt.datetime.now(dt.timezone.utc).isoformat()))
            say(root, f"not published {day}/{c}: {str(e)[:160]}")
            if st["consec_404"] >= 12 and age_h >= NEW_WITHIN_H:
                say(root, "12 backlog cycles in a row not published: no older data at the provider; the walk back stops (new releases continue)")
                st["backlog_closed"] = True
        except Temporary as e:
            st["consec_temp"] += 1; stats["failed"] += 1; fails[f"{day}/{c}"] = fails.get(f"{day}/{c}", 0) + 1
            append(root / "failures.jsonl", dict(cycle=f"{day}/{c}", kind="temporary", error=str(e)[:300], utc=dt.datetime.now(dt.timezone.utc).isoformat()))
            say(root, f"temporary failure {day}/{c}: {str(e)[:200]}")
            if st["consec_temp"] >= 6:
                say(root, "6 failures in a row: network or provider trouble; stopping, exit 75 (the service restarts it later)")
                st["exit_code"] = 75; stop.set()
            else:
                time.sleep(30 * st["consec_temp"])
        except Exception as e:
            stats["failed"] += 1; fails[f"{day}/{c}"] = fails.get(f"{day}/{c}", 0) + 1
            append(root / "failures.jsonl", dict(cycle=f"{day}/{c}", kind="error", error=str(e)[:400], utc=dt.datetime.now(dt.timezone.utc).isoformat()))
            say(root, f"FAILED {day}/{c}: {str(e)[:300]}")
        return None

    new, back = scan()
    st["backlog_left"] = len(back)
    say(root, f"start ({'one pass' if a.once else 'following new releases'}): {len(back)} backlog cycles and {len(new)} new releases to collect, "
              f"{len(ref)} cycles already in the reference collection; {a.cycles_parallel} backlog cycles at a time plus {NEW_EXTRA_SLOTS} extra slots for new releases")
    running = {}                                        # key -> (future, is_new)
    submitted = 0
    last_scan = time.monotonic()
    with ThreadPoolExecutor(a.cycles_parallel + NEW_EXTRA_SLOTS) as ex:
        while True:
            for k in [k for k, (f, _) in running.items() if f.done()]:
                running.pop(k)[0].result()
            if stop.is_set() or (a.limit_cycles and submitted >= a.limit_cycles):
                if not running:
                    break
            elif time.monotonic() - last_scan >= RESCAN_S or not (new or back):
                if not (new or back) and not running and a.once:
                    break
                if time.monotonic() - last_scan >= RESCAN_S:
                    new, back = scan(); st["backlog_left"] = len(back) + len([k for k, (_, n) in running.items() if not n]); last_scan = time.monotonic()
            if not stop.is_set() and not (a.limit_cycles and submitted >= a.limit_cycles):
                n_back = sum(1 for _, n in running.values() if not n)
                n_all = len(running)
                for key in list(new):
                    if n_all >= a.cycles_parallel + NEW_EXTRA_SLOTS:
                        break
                    if key not in running and key not in done:
                        running[key] = (ex.submit(job, key), True); n_all += 1; submitted += 1
                    new.remove(key)
                for key in list(back):
                    if n_back >= a.cycles_parallel or n_all >= a.cycles_parallel + NEW_EXTRA_SLOTS:
                        break
                    if key not in running and key not in done:
                        running[key] = (ex.submit(job, key), False); n_back += 1; n_all += 1; submitted += 1
                    back.remove(key)
                if a.limit_cycles and submitted > a.limit_cycles:
                    pass
            time.sleep(2)
    say(root, f"finished: {stats['ok']} ok, {stats['failed']} failed, {stats['grib_mb']/1e3:.1f} GB fetched, {stats['nc_mb']/1e3:.2f} GB stored this run")
    if st["exit_code"]:
        sys.exit(st["exit_code"])
    sys.exit(3 if stats["failed"] and not stop.is_set() else 0)


if __name__ == "__main__":
    main()
