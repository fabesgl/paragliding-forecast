"""ERA5 recent collector: hourly raw monthly netCDF files, 2022-01 to the latest available day, with every variable the monthly
rule refit needs (design/monthly_refit.md, Still open S1). Separate from scripts/fetch_era5.py / era5.service (never touches them
or data/raw/era5/).

Area N -20, W 110, S -50, E 160 (the same as fetch_era5.py), native 0.25 deg grid (121 x 201 points), hourly (00..23 UTC).
  single levels   : 2t, 2d, 10u, 10v, blh, ssrd, tp, cape, tcc, lcc, mcc, hcc, sp
  pressure levels : u, v, t at 900, 850, 800, 700 hPa
One request per dataset per month. Newest month first (single then pressure), so the most recent data arrives soonest.
CDS answers a mix of instant and accumulated variables (tp, ssrd) as a zip of two netCDF files; they are merged into one file.

RECOVERY (TODO 24; design/data_foundation.md O). Built to be restarted by systemd (deploy/altura-era5-recent.service) after a failure, a
server shutdown or a reboot, without repeating a CDS request or losing a finished file:
  * CDS job ids are kept in jobs.json (atomic, fsynced) with a fingerprint of the request. A restart re-attaches to the job. A failed
    status query, a connection error, a 5xx/429 answer or an unknown error NEVER makes the script submit a second request: it waits
    (30 s doubling to 30 min) and asks again; after MAX_TEMP_TRIES it exits 75 (systemd restarts it later) with the id kept. A job is
    dropped only when CDS says it is gone (404/410), failed or dead, when its request no longer matches (the month grew), or when its
    downloaded result fails verification. The id is cleared only AFTER the verified file is stored and recorded.
  * Interrupted downloads: the CDS client resumes a dropped connection by byte range inside one process (it retries up to 500 times),
    checks the size against CDS's own file size, but deletes its target when a NEW process starts a download. So after a restart the
    file is fetched again from byte 0 from the RETAINED job (no new CDS request; the result stays on CDS for days). Partial
    <name>.download files are disposable and removed at start. Byte-level resume across restarts is not provided (not tested live).
  * A file is accepted only after: zip CRC test (when CDS answers a zip), it opens, variables, levels, grid/area, every hourly step,
    EVERY hour of EVERY variable decodes (a damaged or truncated block fails) and is not all missing. Then SHA-256 is computed, the
    file is fsynced, renamed, the directory fsynced, and the manifest (with the SHA-256) is written atomically and fsynced.
  * A finished file is never overwritten or discarded: when a partial month grows or a preliminary month is refreshed, the old file is
    kept as superseded/<name>.<sha12>.<UTC>.nc (hard link). A file that fails a later check is moved to quarantine/, never deleted.
  * On every start `reconcile` removes disposable partials (.part, .unzip, .tmp, .download), compares each recorded file's size with the manifest,
    adopts a complete file that was renamed but not yet recorded (a crash between the two), and quarantines a file that does not verify.
    `--verify-all` recomputes the SHA-256 of every recorded file (the startup check is size only and says so).
  * One collector at a time: an exclusive lock on data/raw/era5_recent/.lock, and a SHARED lock held on the original collector's lock file
    (data/raw/era5/.lock, opened read-only, never modified) so fetch_era5.py cannot start while this runs and this refuses to start while
    it runs. One CDS request at a time; queue-full answers wait 5 min.
The CDS key is read by cdsapi from ~/.cdsapirc; this script never prints, logs or copies it.

Files: data/raw/era5_recent/era5r_single_YYYY_MM.nc, era5r_pressure_YYYY_MM.nc, manifest.csv, jobs.json, progress.log, fetch.log,
superseded/, quarantine/.
Exit codes: 0 = finished; 1 = another ERA5 collector is running; 2 = stopped after repeated failures or a fatal CDS answer (key, licence,
bad request, disk full): fix, then rerun; 3 = some months failed (rerun later); 75 = interrupted by repeated temporary failures
(nothing lost; safe to restart). systemd restarts on 1 and 75 only.
Usage: python scripts/fetch_era5_recent.py [--from YYYY-MM] [--to YYYY-MM] [--refresh-preliminary] [--estimate]
                                           [--verify-all [--record-missing]]"""
import argparse, calendar, csv, datetime as dt, errno, fcntl, hashlib, io, json, logging, os, shutil, sys, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fsync_dir(d):
    """fsync a folder so a rename in it is durable. Same as pgforecast.archivestore.fsync_dir; kept here so that this script needs only
    the ERA5 environment (importing pgforecast pulls in the whole forecasting library); tests/test_era5_recovery.py checks the equivalence."""
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def sha256_file(path, chunk=1 << 20):
    """(SHA-256 hex, size in bytes) read in 1 MiB pieces. Same result as pgforecast.integrity.sha256_file (equivalence tested)."""
    h, n, buf = hashlib.sha256(), 0, bytearray(chunk)
    with open(path, "rb", buffering=0) as f:
        while True:
            k = f.readinto(buf)
            if not k: break
            h.update(memoryview(buf)[:k]); n += k
    return h.hexdigest(), n

OUT = ROOT / "data" / "raw" / "era5_recent"
ORIGINAL_LOCK = ROOT / "data" / "raw" / "era5" / ".lock"        # the original collector's lock: held shared, never written
AREA = [-20, 110, -50, 160]                      # N, W, S, E (CDS order); same as scripts/fetch_era5.py
NLAT, NLON = 121, 201
HOURS = [f"{h:02d}:00" for h in range(24)]
LATEST_LAG_DAYS = 7                              # ERA5T is ~7 days behind (2026-12-02: data ended 25 Nov)
FIRST_MONTH = (2022, 1)
MAX_CONSECUTIVE_FAILS = 6
QUEUE_WAIT = 300                                 # s, CDS "queued requests" answer
TEMP_WAIT_FIRST, TEMP_WAIT_MAX = 30, 1800        # s, backoff for temporary failures
MAX_TEMP_TRIES = 20                              # per download() call: about 8 h of waiting, then exit 75 with the job kept
MAX_UNKNOWN_TRIES = 3
MAX_RESUBMITS = 2                                # job gone/failed/dead more than this many times in one call: stop and report
EXIT_FATAL, EXIT_FAILED_MONTHS, EXIT_TEMPFAIL = 2, 3, 75
# Measured on the existing download's CDS files (19.4 MB for 2 fields x 248 steps): ~39 KB per field per time step.
BYTES_PER_FIELD_STEP = 39_000
DATASETS = {
    "single": {"name": "reanalysis-era5-single-levels",
               "vars": ["t2m", "d2m", "u10", "v10", "blh", "ssrd", "tp", "cape", "tcc", "lcc", "mcc", "hcc", "sp"],
               "levels": None,
               "request": {"variable": ["2m_temperature", "2m_dewpoint_temperature", "10m_u_component_of_wind",
                                        "10m_v_component_of_wind", "boundary_layer_height",
                                        "surface_solar_radiation_downwards", "total_precipitation",
                                        "convective_available_potential_energy", "total_cloud_cover", "low_cloud_cover",
                                        "medium_cloud_cover", "high_cloud_cover", "surface_pressure"]}},
    "pressure": {"name": "reanalysis-era5-pressure-levels", "vars": ["u", "v", "t"], "levels": [700, 800, 850, 900],
                 "request": {"variable": ["u_component_of_wind", "v_component_of_wind", "temperature"],
                             "pressure_level": ["900", "850", "800", "700"]}},
}
COLS = ["file", "dataset", "month", "preliminary", "size_bytes", "time_steps", "downloaded_at", "verified", "note",
        "sha256", "sha256_basis"]
BASIS_DOWNLOAD = "computed_at_download"          # computed from the verified bytes before the file got its final name
BASIS_LATER = "established_later"                # computed later from the file as it then was: does NOT prove the original download
log = logging.getLogger("era5r")
prog = logging.getLogger("era5r.progress")


class Interrupted(Exception):
    """Temporary failures did not clear within MAX_TEMP_TRIES. Nothing is lost: the job id is kept; restart later."""


class Fatal(Exception):
    """A condition no retry will fix (key, licence, bad request, disk, repeated job loss). Stop and report."""


def fields(key):
    s = DATASETS[key]
    return len(s["vars"]) * (len(s["levels"]) if s["levels"] else 1)


def fname(key, y, m): return f"era5r_{key}_{y}_{m:02d}.nc"


def end_day(y, m, today):
    """Last day of month (y, m) that can be asked for on `today` (0 = none yet)."""
    last = dt.date(y, m, calendar.monthrange(y, m)[1])
    cut = today - dt.timedelta(days=LATEST_LAG_DAYS)
    if cut < dt.date(y, m, 1): return 0
    return min(last, cut).day


def month_list(first, last):
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append((y, m)); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def parse_ym(s):
    y, m = s.split("-"); return int(y), int(m)


def plan(today, first=FIRST_MONTH, last=None):
    """[(y, m, nd), ...] newest first; months with no available day yet are left out."""
    latest = today - dt.timedelta(days=LATEST_LAG_DAYS)
    last = last or (latest.year, latest.month)
    ms = [(y, m, end_day(y, m, today)) for (y, m) in month_list(first, last)]
    return [x for x in reversed(ms) if x[2] > 0]


def wanted(rows, key, y, m, nd, out=OUT, refresh_preliminary=False):
    """True if this month's file must be (re)downloaded."""
    r = rows.get(fname(key, y, m))
    if not r or r.get("verified") != "yes" or not (out / fname(key, y, m)).exists(): return True
    if int(r["time_steps"] or 0) < nd * 24: return True                 # partial month has grown
    return refresh_preliminary and r.get("preliminary") == "yes"


def tasks(rows, months, out=OUT, refresh_preliminary=False):
    """[(key, y, m, nd), ...] in download order: newest month first, single before pressure."""
    return [(k, y, m, nd) for (y, m, nd) in months for k in DATASETS
            if wanted(rows, k, y, m, nd, out, refresh_preliminary)]


def estimate_bytes(todo):
    return sum(fields(k) * nd * 24 * BYTES_PER_FIELD_STEP for (k, y, m, nd) in todo)


# ---------------------------------------------------------------- durable small files (manifest, jobs)
def atomic_write(path, data):
    """Write `data` (bytes) to a temporary name, fsync, rename over `path`, fsync the folder: a crash leaves the old or the new file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path); fsync_dir(path.parent)


def read_manifest(path):
    if not path.exists(): return {}
    with open(path, newline="") as f:
        return {r["file"]: r for r in csv.DictReader(f)}


def write_manifest(path, rows):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=COLS, lineterminator="\r\n"); w.writeheader()
    for k in sorted(rows): w.writerow({c: rows[k].get(c, "") for c in COLS})
    atomic_write(path, buf.getvalue().encode())


def manifest_row(key, y, m, nd, size, info, now, sha256="", basis=""):
    return {"file": fname(key, y, m), "dataset": DATASETS[key]["name"], "month": f"{y}-{m:02d}",
            "preliminary": "yes" if info.get("preliminary") else "no", "size_bytes": size, "time_steps": info["steps"],
            "downloaded_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "verified": "yes",
            "note": "partial month" if nd < calendar.monthrange(y, m)[1] else "", "sha256": sha256, "sha256_basis": basis}


def build_request(key, y, m, nd):
    return {"product_type": ["reanalysis"], "year": [str(y)], "month": [f"{m:02d}"],
            "day": [f"{d:02d}" for d in range(1, nd + 1)], "time": HOURS, "area": AREA,
            "data_format": "netcdf", "download_format": "unarchived", **DATASETS[key]["request"]}


def fingerprint(collection, request):
    """Identifies WHAT a stored CDS job was asked for, so a job for a smaller (older) request is never taken for the current one."""
    return hashlib.sha256(json.dumps([collection, request], sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- unpack and verify
def unpack(src, dst):
    """CDS returns a zip when the netCDF is split (instant + accumulated variables). Merge into one netCDF; else just rename.
    A zip with a bad CRC raises (the result is damaged, the caller discards it)."""
    if not zipfile.is_zipfile(src):
        os.replace(src, dst); return
    import xarray as xr
    tmpdir = src.with_suffix(".unzip"); shutil.rmtree(tmpdir, ignore_errors=True); tmpdir.mkdir()
    try:
        with zipfile.ZipFile(src) as z:
            bad = z.testzip()                                    # reads and CRC-checks every member
            if bad is not None: raise ValueError(f"corrupt zip member {bad}")
            names = [n for n in z.namelist() if n.endswith(".nc") and "/" not in n.strip("/")]
            z.extractall(tmpdir, members=names)
        dss = [xr.open_dataset(tmpdir / n, engine="netcdf4", decode_times=False) for n in sorted(names)]
        try:
            merged = xr.merge(dss, compat="override", join="exact", combine_attrs="override")
            enc = {v: {"zlib": True, "shuffle": True, "complevel": 1} for v in merged.data_vars}
            merged.to_netcdf(dst, engine="netcdf4", encoding=enc)
        finally:
            for d in dss: d.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    src.unlink(missing_ok=True)


def verify(path, key, y, m, nd):
    """(ok, info, problem): opens, variables, levels, grid, area, every hourly step, every hour of every variable decodes and is not
    all missing. nd=None: the file's own whole days from day 1 (used to adopt a file after an interruption; the time steps must still
    be exactly the hours of days 1..n)."""
    import numpy as np, xarray as xr
    spec, info = DATASETS[key], {}
    try:
        ds = xr.open_dataset(path, engine="netcdf4", decode_times=True)
    except Exception as e:
        return False, info, f"does not open: {type(e).__name__}"
    try:
        probs = []
        tname = "valid_time" if "valid_time" in ds.coords else "time"
        lat, lon, times = ds["latitude"].values, ds["longitude"].values, ds[tname].values
        info.update(variables=[v for v in ds.data_vars if v != "expver"], steps=len(times))
        if nd is None:
            if len(times) % 24 or not len(times): return False, info, f"{len(times)} time steps are not whole days"
            nd = len(times) // 24
        for v in spec["vars"]:
            if v not in ds.data_vars: probs.append(f"missing variable {v}")
        if spec["levels"]:
            lv = sorted(int(x) for x in ds["pressure_level"].values)
            if lv != spec["levels"]: probs.append(f"levels {lv}")
        if (len(lat), len(lon)) != (NLAT, NLON): probs.append(f"grid {len(lat)}x{len(lon)} not {NLAT}x{NLON}")
        elif not (abs(lat.max() - AREA[0]) < 1e-3 and abs(lat.min() - AREA[2]) < 1e-3
                  and abs(lon.min() - AREA[1]) < 1e-3 and abs(lon.max() - AREA[3]) < 1e-3):
            probs.append("area not fully covered")
        want = np.array([np.datetime64(dt.datetime(y, m, d, h)) for d in range(1, nd + 1) for h in range(24)], "datetime64[ns]")
        got = np.sort(np.unique(times.astype("datetime64[ns]")))
        if len(times) != len(want): probs.append(f"{len(times)} time steps, expected {len(want)}")
        elif not np.array_equal(got, want): probs.append("time steps are not the expected ones")
        prelim = False
        if "expver" in ds.variables:
            labels = {(x.decode() if isinstance(x, bytes) else str(x)).strip().lstrip("0") for x in np.atleast_1d(ds["expver"].values)}
            prelim = "5" in labels
        info["preliminary"] = prelim
        if not probs:
            # decode every hour of every variable, one day at a time: a truncated or damaged compressed block raises here
            for v in spec["vars"]:
                da = ds[v]
                for i in range(0, len(times), 24):
                    blk = da.isel({tname: slice(i, i + 24)}).values
                    if not np.isfinite(blk).any(): probs.append(f"{v} all missing in the day starting at step {i}"); break
        return (not probs), info, "; ".join(probs)
    except Exception as e:
        return False, info, f"verify error: {type(e).__name__}: {str(e)[:150]}"
    finally:
        ds.close()


# ---------------------------------------------------------------- CDS jobs
class Jobs:
    """file name -> {"id": CDS job id, "fp": request fingerprint, "submitted_at"}, so a restart re-attaches to a queued or finished job
    instead of queueing a second one. Written atomically and fsynced. An unreadable file is an error, never "no jobs" (that would
    submit duplicates). Old files held a plain id string: read as an id with no fingerprint."""
    def __init__(self, path): self.path = path

    def _read(self):
        if not self.path.exists(): return {}
        try: raw = json.loads(self.path.read_text())
        except ValueError as e: raise Fatal(f"{self.path} is unreadable ({e}); not guessing which CDS jobs exist: fix or move it") from e
        return {k: (v if isinstance(v, dict) else {"id": v, "fp": None, "submitted_at": None}) for k, v in raw.items()}

    def get(self, name): return self._read().get(name)

    def names(self): return list(self._read())

    def set(self, name, job_id, fp):
        d = self._read()
        d[name] = {"id": job_id, "fp": fp, "submitted_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        atomic_write(self.path, json.dumps(d, indent=1).encode())

    def clear(self, name):
        d = self._read()
        if d.pop(name, None) is not None: atomic_write(self.path, json.dumps(d, indent=1).encode())


DEAD = ("failed", "rejected", "deleted", "dismissed")
LOCAL_ERRNO = {errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOENT, errno.EISDIR, errno.ENOTDIR}
NETWORK_NAMES = {"ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout", "ChunkedEncodingError", "SSLError", "ProxyError",
                 "ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError", "TimeoutError", "IncompleteRead",
                 "RemoteDisconnected", "HTTPException", "ProtocolError", "NewConnectionError", "MaxRetryError"}


def classify(e):
    """What a failed CDS call means. Never raises. 'queue' CDS queue is full; 'gone' the job or its result no longer exists (404/410);
    'failed' CDS says the job failed; 'bad_download' the file received is short or damaged; 'temporary' network or server trouble
    (the job is fine); 'fatal' key, licence, bad request or a local problem (disk full, permission); 'unknown' anything else."""
    try:
        msg = str(e) + " " + repr(getattr(e, "args", ""))
        if "queued requests" in msg: return "queue"
        mro = {c.__name__ for c in type(e).__mro__}
        status = getattr(getattr(e, "response", None), "status_code", None)
        if isinstance(status, int):
            if status in (404, 410): return "gone"
            if status in (408, 425, 429) or status >= 500: return "temporary"
            return "fatal"
        if "ProcessingFailedError" in mro: return "failed"
        if "DownloadError" in mro: return "bad_download"
        if isinstance(e, OSError) and e.errno in LOCAL_ERRNO: return "fatal"
        if mro & NETWORK_NAMES: return "temporary"
        return "unknown"
    except Exception:
        return "unknown"


def temp_wait(n): return min(TEMP_WAIT_FIRST * 2 ** (n - 1), TEMP_WAIT_MAX)


def discard_partials(target):
    """The partial or bad download: used only when the result it holds is bad (the CDS client starts a download from byte 0 anyway)."""
    Path(target).unlink(missing_ok=True)


def download(client, jobs, key, y, m, nd, target, sleep=time.sleep):
    """Re-attach to the stored job or submit one, wait in the CDS queue, download to target. Returns the job id; the id STAYS in
    jobs.json: the caller clears it after the verified file is stored. A temporary failure never leads to a new submission."""
    name = fname(key, y, m)
    c = client.client
    collection, request = DATASETS[key]["name"], build_request(key, y, m, nd)
    fp = fingerprint(collection, request)
    temp = unknown = bad = resubmits = 0
    while True:
        try:
            rec = jobs.get(name)
            if rec and rec["fp"] not in (None, fp):
                log.info("%s: stored job %s was submitted for a different request (the month grew); dropping it", name, rec["id"])
                try: c.get_remote(rec["id"]).delete()           # best effort: frees the CDS queue slot
                except Exception as e: log.info("%s: old job not deleted (%s)", name, type(e).__name__)
                jobs.clear(name); rec = None
            remote = None
            if rec:
                remote = c.get_remote(rec["id"])               # 404: gone (below); 5xx / connection: temporary, the id is kept
                if remote.status in DEAD:
                    log.info("%s: stored job %s is %s; submitting a new one", name, rec["id"], remote.status)
                    jobs.clear(name); remote = None; resubmits += 1
                else: log.info("%s: re-attached to CDS job %s (status %s)", name, rec["id"], remote.status)
            if resubmits > MAX_RESUBMITS: raise Fatal(f"{name}: the CDS job was lost or failed {resubmits} times; not requesting again")
            if remote is None:
                remote = c.submit(collection_id=collection, request=request)
                jobs.set(name, remote.request_id, fp)
                log.info("%s: submitted, CDS job %s, status %s", name, remote.request_id, remote.status)
            temp = 0
            results = remote.get_results()                      # waits in the CDS queue until done
            results.download(str(target))
            return remote.request_id
        except (Fatal, Interrupted): raise
        except Exception as e:
            kind = classify(e)
            log.info("%s: CDS call failed (%s: %s): %s", name, type(e).__name__, str(e)[:120].replace("\n", " "), kind)
            if kind == "queue":
                log.info("%s: CDS queue is full (another request is queued), waiting %d min", name, QUEUE_WAIT // 60)
                sleep(QUEUE_WAIT)
            elif kind in ("gone", "failed"):
                resubmits += 1; jobs.clear(name); discard_partials(target)
                if resubmits > MAX_RESUBMITS: raise Fatal(f"{name}: the CDS job was lost or failed {resubmits} times: {str(e)[:120]}") from e
            elif kind == "bad_download":
                bad += 1; discard_partials(target)               # the job and its result are kept: fetch it again
                if bad > 2: raise Fatal(f"{name}: three short or damaged downloads in a row: {str(e)[:120]}") from e
            elif kind == "temporary":
                temp += 1
                if temp > MAX_TEMP_TRIES: raise Interrupted(f"{name}: still failing after {MAX_TEMP_TRIES} tries ({type(e).__name__})") from e
                sleep(temp_wait(temp))
            elif kind == "unknown":
                unknown += 1
                if unknown > MAX_UNKNOWN_TRIES: raise Fatal(f"{name}: unexpected error {type(e).__name__}: {str(e)[:120]}") from e
                sleep(temp_wait(unknown))
            else:
                raise Fatal(f"{name}: {type(e).__name__}: {str(e)[:200]}") from e


# ---------------------------------------------------------------- storing, recovery
def utc_stamp(): return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def keep_superseded(final, out, old_row):
    """Keep the file about to be replaced (partial month grown, preliminary refreshed) as superseded/<name>.<sha12>.<UTC>.nc."""
    d = out / "superseded"; d.mkdir(exist_ok=True)
    sha = (old_row or {}).get("sha256") or "nosha"
    dest = d / f"{final.stem}.{sha[:12]}.{utc_stamp()}.nc"
    os.link(final, dest); fsync_dir(d)
    return dest


def quarantine(path, out, reason):
    """Move a file that must not be used to quarantine/ (never deleted) and say why."""
    d = out / "quarantine"; d.mkdir(exist_ok=True)
    dest = d / f"{path.name}.{utc_stamp()}"
    os.replace(path, dest); fsync_dir(d)
    (d / (dest.name + ".reason.txt")).write_text(reason + "\n")
    log.info("quarantined %s: %s", path.name, reason)
    return dest


def store(part, final, out, rows, key, y, m, nd, info, now=None):
    """Accept a verified `part`: SHA-256, fsync, keep any file it replaces, rename, fsync the folder, record in the manifest."""
    now = now or dt.datetime.now(dt.timezone.utc)
    sha, size = sha256_file(part)
    fd = os.open(part, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
    old = rows.get(final.name)
    if final.exists(): keep_superseded(final, out, old)
    os.replace(part, final); fsync_dir(out)
    rows[final.name] = manifest_row(key, y, m, nd, size, info, now, sha, BASIS_DOWNLOAD)
    write_manifest(out / "manifest.csv", rows)
    return rows[final.name]


def process(client, jobs, rows, key, y, m, nd, out=OUT, sleep=time.sleep, verify_fn=None):
    """One file, start to finish. Returns (ok, info, problem). The CDS job id is cleared only after the verified file is stored and
    recorded. A bad RESULT (does not unpack or verify) drops the job and the partials and is requested once more; a failed or
    interrupted CALL keeps the job and raises (Interrupted / Fatal) or returns a problem."""
    verify_fn = verify_fn or verify
    name = fname(key, y, m); final = out / name; part = out / (name + ".part"); raw = out / (name + ".download")
    ok, info, problem = False, {}, ""
    for attempt in (1, 2):
        t1 = time.time()
        try:
            download(client, jobs, key, y, m, nd, raw, sleep)
        except (Interrupted, Fatal): raise
        except Exception as e:
            return False, {}, f"download error: {type(e).__name__}: {str(e)[:200]}"
        try:
            unpack(raw, part)
            ok, info, problem = verify_fn(part, key, y, m, nd)
        except ImportError as e:                                    # xarray / netCDF4 missing: the environment, not the result
            raise Fatal(f"{name}: cannot unpack or verify, a library is missing ({e}); the CDS job is kept") from e
        except Exception as e:
            ok, info, problem = False, {}, f"unpack/verify error: {type(e).__name__}: {str(e)[:200]}"
        if ok: break
        for p in (raw, part): p.unlink(missing_ok=True)
        discard_partials(raw); jobs.clear(name)                      # this job's result is bad: the next attempt asks CDS again
        log.info("%s attempt %d: result rejected: %s", name, attempt, problem)
    if not ok: return False, info, problem
    info["seconds"] = time.time() - t1
    store(part, final, out, rows, key, y, m, nd, info)
    jobs.clear(name); raw.unlink(missing_ok=True)
    return True, info, ""


def reconcile(out, rows, verify_fn=None, nd_for=None):
    """Startup recovery. Returns a list of notes. (1) disposable partials (.part, .unzip, .tmp, .download) go; (2) a recorded file whose size differs
    from the manifest, or that is missing, is quarantined / marked unverified so it is fetched again (SIZE only: `--verify-all`
    recomputes SHA-256); (3) a file that exists but is not recorded as verified (renamed, then the process died before the manifest
    was written) is checked in full and adopted if it verifies, quarantined if not."""
    verify_fn = verify_fn or verify
    notes = []
    for p in list(out.glob("*.part")) + list(out.glob("*.tmp")) + list(out.glob("*.unzip")) + list(out.glob("*.download")):
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        notes.append(f"removed partial {p.name}")
    changed = False
    for key in DATASETS:
        for p in sorted(out.glob(f"era5r_{key}_*.nc")):
            r = rows.get(p.name)
            if r and r.get("verified") == "yes":
                if str(p.stat().st_size) != str(r.get("size_bytes")):
                    quarantine(p, out, f"size {p.stat().st_size} differs from the manifest {r.get('size_bytes')}")
                    rows[p.name] = {**r, "verified": "no", "note": "size differs from the manifest; quarantined"}
                    notes.append(f"quarantined {p.name}: size differs from the manifest"); changed = True
                continue
            try: y, m = (int(x) for x in p.stem.split("_")[-2:])
            except ValueError: continue
            ok, info, problem = verify_fn(p, key, y, m, None)
            if ok:
                nd = info["steps"] // 24
                rows[p.name] = manifest_row(key, y, m, nd, p.stat().st_size, info, dt.datetime.now(dt.timezone.utc),
                                            sha256_file(p)[0], BASIS_LATER)
                rows[p.name]["note"] = ("partial month; " if nd < calendar.monthrange(y, m)[1] else "") + "adopted after an interruption"
                notes.append(f"adopted {p.name} ({info['steps']} steps)")
            else:
                quarantine(p, out, f"not recorded as verified and fails verification: {problem}")
                rows[p.name] = {"file": p.name, "dataset": DATASETS[key]["name"], "month": f"{y}-{m:02d}", "verified": "no",
                                "note": ("quarantined: " + problem)[:200]}
                notes.append(f"quarantined {p.name}: {problem}")
            changed = True
    for name, r in list(rows.items()):                              # recorded as verified but the file is gone
        if r.get("verified") == "yes" and not (out / name).exists():
            rows[name] = {**r, "verified": "no", "note": "file missing"}; notes.append(f"{name} is missing; will be fetched again"); changed = True
    if changed: write_manifest(out / "manifest.csv", rows)
    return notes


def verify_all(out, rows, record_missing=False):
    """Recompute SHA-256 of every recorded file. Returns (problems, recorded): problems is a list of strings (empty = all match)."""
    problems, recorded = [], 0
    for name in sorted(rows):
        r = rows[name]
        if r.get("verified") != "yes": continue
        p = out / name
        if not p.exists(): problems.append(f"{name}: missing"); continue
        sha, size = sha256_file(p)
        if str(size) != str(r.get("size_bytes")): problems.append(f"{name}: size {size} != recorded {r.get('size_bytes')}"); continue
        if not r.get("sha256"):
            if record_missing: r["sha256"], r["sha256_basis"] = sha, BASIS_LATER; recorded += 1
            else: problems.append(f"{name}: no SHA-256 recorded (run with --record-missing to establish one; it will not prove the original download)")
        elif sha != r["sha256"]: problems.append(f"{name}: SHA-256 differs from the manifest (damaged or changed since it was recorded)")
    if recorded: write_manifest(out / "manifest.csv", rows)
    return problems, recorded


def forget_unwanted_jobs(jobs, todo):
    """A stored job for a file that is no longer wanted (its file was stored and the process died before the id was cleared)."""
    keep = {fname(k, y, m) for (k, y, m, nd) in todo}
    for name in jobs.names():
        if name not in keep: log.info("%s: stored job is no longer needed; forgetting it", name); jobs.clear(name)


def hold_locks(out):
    """Own exclusive lock plus a shared lock on the ORIGINAL collector's lock file (opened read-only; never created or written).
    Returns the open file objects (keep them referenced for the whole run)."""
    held = []
    own = open(out / ".lock", "w")
    try: fcntl.flock(own, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        own.close(); sys.exit("another fetch_era5_recent.py is already running")
    held.append(own)
    if ORIGINAL_LOCK.exists():
        fd = os.open(ORIGINAL_LOCK, os.O_RDONLY)
        try: fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            os.close(fd); own.close()
            sys.exit("the original ERA5 collector (scripts/fetch_era5.py) is running: never run both ERA5 collectors at once")
        held.append(fd)
    return held


def recover_and_plan(out, months, rows, refresh_preliminary=False, verify_fn=None):
    """What every start does before any CDS call: reconcile the folder with the manifest, list what is still wanted, forget stored job
    ids of files that are no longer wanted. Returns (todo, jobs, notes)."""
    notes = reconcile(out, rows, verify_fn)
    todo = tasks(rows, months, out, refresh_preliminary)
    jobs = Jobs(out / "jobs.json")
    forget_unwanted_jobs(jobs, todo)
    return todo, jobs, notes


def collect(client, jobs, rows, todo, out=OUT, sleep=time.sleep, verify_fn=None):
    """Work through `todo` one file at a time. Raises Interrupted (temporary trouble, restart later) or Fatal (stop and report)."""
    fails, done, t0 = 0, 0, time.time()
    prog.info("start: %d files, newest month first, 1 request at a time (CDS limit)", len(todo))
    for (key, y, m, nd) in todo:
        name = fname(key, y, m)
        t1 = time.time()
        ok, info, problem = process(client, jobs, rows, key, y, m, nd, out, sleep, verify_fn)
        done += 1
        if ok:
            fails = 0
            el = time.time() - t0
            prog.info("[%d/%d] %s ok: %.1f MB, %d steps, prelim=%s, %.0fs | elapsed %.1f h, ETA ~%.1f h", done, len(todo), name,
                      (out / name).stat().st_size / 1e6, info["steps"], info["preliminary"], time.time() - t1, el / 3600,
                      el / done * (len(todo) - done) / 3600)
        else:
            fails += 1
            if rows.get(name, {}).get("verified") != "yes":          # a good older (partial) file stays
                rows[name] = {"file": name, "dataset": DATASETS[key]["name"], "month": f"{y}-{m:02d}", "verified": "no",
                              "note": problem[:200]}
            prog.info("[%d/%d] %s FAILED, moving on: %s", done, len(todo), name, problem)
            write_manifest(out / "manifest.csv", rows)
        if fails >= MAX_CONSECUTIVE_FAILS:
            raise Fatal(f"{fails} failures in a row (key, licence or CDS problem?). Fix and rerun; finished months are skipped.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="first", default=f"{FIRST_MONTH[0]}-{FIRST_MONTH[1]:02d}")
    ap.add_argument("--to", dest="last", default=None)
    ap.add_argument("--refresh-preliminary", action="store_true"); ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--verify-all", action="store_true", help="recompute SHA-256 of every recorded file and exit (no network)")
    ap.add_argument("--record-missing", action="store_true", help="with --verify-all: record a SHA-256 for files that have none (basis: established later)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(OUT / "fetch.log")])
    for noisy in ("cdsapi", "ecmwf", "ecmwf.datastores", "datapi", "urllib3"): logging.getLogger(noisy).setLevel(logging.WARNING)
    ph = logging.FileHandler(OUT / "progress.log"); ph.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    prog.addHandler(ph)
    locks = hold_locks(OUT)                                           # noqa: F841  (held until exit)

    today = dt.datetime.now(dt.timezone.utc).date()
    months = plan(today, parse_ym(a.first), parse_ym(a.last) if a.last else None)
    rows = read_manifest(OUT / "manifest.csv")
    if a.verify_all:
        problems, recorded = verify_all(OUT, rows, a.record_missing)
        for p in problems: print("PROBLEM", p)
        print(f"verify-all: {sum(r.get('verified') == 'yes' for r in rows.values())} recorded files, {len(problems)} problems, {recorded} checksums recorded")
        sys.exit(1 if problems else 0)
    if a.estimate:                                                    # read-only: no recovery, no changes to the folder
        todo, jobs, notes = tasks(rows, months, OUT, a.refresh_preliminary), None, []
    else:
        try:
            todo, jobs, notes = recover_and_plan(OUT, months, rows, a.refresh_preliminary)
        except Fatal as e:
            prog.info("STOP: %s", e); sys.exit(EXIT_FATAL)
    for n in notes: prog.info("recovery: %s", n)
    est, free = estimate_bytes(todo), shutil.disk_usage(OUT).free
    full = [(y, m) for (y, m, nd) in months if nd == calendar.monthrange(y, m)[1]]
    per_month = sum(fields(k) * 24 * 30.4 * BYTES_PER_FIELD_STEP for k in DATASETS)
    log.info("area N%s W%s S%s E%s; months %d-%02d to %d-%02d (%d, %d full); %d files to download; estimated %.1f GB "
             "(~%.2f GB per full month: single %.2f, pressure %.2f); free disk %.1f GB",
             AREA[0], AREA[1], AREA[2], AREA[3], *months[-1][:2], *months[0][:2], len(months), len(full), len(todo),
             est / 1e9, per_month / 1e9, fields("single") * 24 * 30.4 * BYTES_PER_FIELD_STEP / 1e9,
             fields("pressure") * 24 * 30.4 * BYTES_PER_FIELD_STEP / 1e9, free / 1e9)
    if a.estimate: return
    if est > free / 2:
        sys.exit(f"STOP: estimate {est/1e9:.1f} GB is more than half the free disk ({free/1e9:.1f} GB)")

    import cdsapi
    client = cdsapi.Client(progress=False)      # key from ~/.cdsapirc; never printed
    try:
        collect(client, jobs, rows, todo)
    except Interrupted as e:
        prog.info("INTERRUPTED (temporary failures; nothing lost, CDS job ids kept): %s", e)
        sys.exit(EXIT_TEMPFAIL)
    except Fatal as e:
        prog.info("STOP: %s", e)
        sys.exit(EXIT_FATAL)
    nf = sum(r.get("verified") == "no" for r in rows.values())
    prog.info("finished: %d verified, %d failed", sum(r.get("verified") == "yes" for r in rows.values()), nf)
    if nf: sys.exit(EXIT_FAILED_MONTHS)


if __name__ == "__main__":
    main()
