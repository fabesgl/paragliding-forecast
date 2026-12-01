"""ERA5 recent collector: hourly raw monthly netCDF files, 2022-01 to the latest available day, with every variable the monthly
rule refit needs (design/monthly_refit.md, Still open S1). Separate from scripts/fetch_era5.py / era5.service (never touches them
or data/raw/era5/).

Area N -20, W 110, S -50, E 160 (the same as fetch_era5.py), native 0.25 deg grid (121 x 201 points), hourly (00..23 UTC).
  single levels   : 2t, 2d, 10u, 10v, blh, ssrd, tp, cape, tcc, lcc, mcc, hcc, sp
  pressure levels : u, v, t at 900, 850, 800, 700 hPa
One request per dataset per month. Newest month first (single then pressure), so the most recent data arrives soonest.
CDS answers a mix of instant and accumulated variables (tp, ssrd) as a zip of two netCDF files; they are merged into one file.

One request at a time (CDS rejects a second queued request); job ids are kept in jobs.json so a restart re-attaches to a queued
job. Each file is downloaded to <name>.part, verified (opens, variables, levels, grid/area, every hourly step, data present),
then renamed. Resumable: months verified in the manifest are skipped. The current month is partial (~6 days behind) and is
re-downloaded on a later run when more days exist. Months with preliminary ERA5T data (expver 5) are marked in the manifest;
`--refresh-preliminary` re-downloads them (when final).
The CDS key is read by cdsapi from ~/.cdsapirc; this script never prints, logs or copies it.

Files: data/raw/era5_recent/era5r_single_YYYY_MM.nc, era5r_pressure_YYYY_MM.nc, manifest.csv, jobs.json, progress.log, fetch.log.
Exit codes: 2 = stopped after repeated failures (fix, then rerun), 3 = some months failed (rerun later).
Usage: python scripts/fetch_era5_recent.py [--from YYYY-MM] [--to YYYY-MM] [--refresh-preliminary] [--estimate]"""
import argparse, calendar, csv, datetime as dt, fcntl, json, logging, os, shutil, sys, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "era5_recent"
AREA = [-20, 110, -50, 160]                      # N, W, S, E (CDS order); same as scripts/fetch_era5.py
NLAT, NLON = 121, 201
HOURS = [f"{h:02d}:00" for h in range(24)]
LATEST_LAG_DAYS = 6                              # ERA5T is ~5 days behind
FIRST_MONTH = (2022, 1)
MAX_CONSECUTIVE_FAILS = 6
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
COLS = ["file", "dataset", "month", "preliminary", "size_bytes", "time_steps", "downloaded_at", "verified", "note"]
log = logging.getLogger("era5r")
prog = logging.getLogger("era5r.progress")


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


def read_manifest(path):
    if not path.exists(): return {}
    with open(path, newline="") as f:
        return {r["file"]: r for r in csv.DictReader(f)}


def write_manifest(path, rows):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS); w.writeheader()
        for k in sorted(rows): w.writerow({c: rows[k].get(c, "") for c in COLS})
    os.replace(tmp, path)


def manifest_row(key, y, m, nd, size, info, now):
    return {"file": fname(key, y, m), "dataset": DATASETS[key]["name"], "month": f"{y}-{m:02d}",
            "preliminary": "yes" if info.get("preliminary") else "no", "size_bytes": size, "time_steps": info["steps"],
            "downloaded_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "verified": "yes",
            "note": "partial month" if nd < calendar.monthrange(y, m)[1] else ""}


def build_request(key, y, m, nd):
    return {"product_type": ["reanalysis"], "year": [str(y)], "month": [f"{m:02d}"],
            "day": [f"{d:02d}" for d in range(1, nd + 1)], "time": HOURS, "area": AREA,
            "data_format": "netcdf", "download_format": "unarchived", **DATASETS[key]["request"]}


def unpack(src, dst):
    """CDS returns a zip when the netCDF is split (instant + accumulated variables). Merge into one netCDF; else just rename."""
    if not zipfile.is_zipfile(src):
        os.replace(src, dst); return
    import xarray as xr
    tmpdir = src.with_suffix(".unzip"); shutil.rmtree(tmpdir, ignore_errors=True); tmpdir.mkdir()
    try:
        with zipfile.ZipFile(src) as z:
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
    """(ok, info, problem): opens, variables, levels, grid, area, every hourly step, data present (not all missing)."""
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
            for v in spec["vars"]:
                da = ds[v]
                for i in sorted({0, len(times) // 2, len(times) - 1}):
                    if bool(da.isel({tname: i}).isnull().all()): probs.append(f"{v} all missing at step {i}"); break
        return (not probs), info, "; ".join(probs)
    except Exception as e:
        return False, info, f"verify error: {type(e).__name__}: {e}"
    finally:
        ds.close()


class Jobs:
    """file name -> CDS job id, so a restart re-attaches to a queued job instead of queueing a second one."""
    def __init__(self, path): self.path = path
    def _read(self): return json.loads(self.path.read_text()) if self.path.exists() else {}
    def get(self, name): return self._read().get(name)
    def set(self, name, job_id):
        d = self._read()
        if job_id is None: d.pop(name, None)
        else: d[name] = job_id
        tmp = self.path.with_suffix(".tmp"); tmp.write_text(json.dumps(d, indent=1)); os.replace(tmp, self.path)


DEAD = ("failed", "rejected", "deleted", "dismissed")


def download(client, jobs, key, y, m, nd, target):
    """Re-attach to the stored job or submit one, wait in the CDS queue, download to target. Queue-full answers wait 5 min."""
    name = fname(key, y, m)
    c = client.client
    while True:
        remote = None
        jid = jobs.get(name)
        if jid:
            try:
                remote = c.get_remote(jid)
                if remote.status in DEAD: remote = None
                else: log.info("%s: re-attached to CDS job (status %s)", name, remote.status)
            except Exception:
                remote = None
        try:
            if remote is None:
                remote = c.submit(collection_id=DATASETS[key]["name"], request=build_request(key, y, m, nd))
                jobs.set(name, remote.request_id)
                log.info("%s: submitted, CDS status %s", name, remote.status)
            results = remote.get_results()           # waits in the CDS queue until done
            results.download(str(target))
            jobs.set(name, None)
            return
        except Exception as e:
            msg = str(e) + " " + repr(getattr(e, "args", ""))
            try:
                if remote is not None and remote.status in DEAD: jobs.set(name, None)
            except Exception:
                pass
            if "queued requests" in msg:
                log.info("%s: CDS queue is full (another request is queued), waiting 5 min", name); time.sleep(300); continue
            raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="first", default=f"{FIRST_MONTH[0]}-{FIRST_MONTH[1]:02d}")
    ap.add_argument("--to", dest="last", default=None)
    ap.add_argument("--refresh-preliminary", action="store_true"); ap.add_argument("--estimate", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(OUT / "fetch.log")])
    for noisy in ("cdsapi", "ecmwf", "ecmwf.datastores", "datapi", "urllib3"): logging.getLogger(noisy).setLevel(logging.WARNING)
    ph = logging.FileHandler(OUT / "progress.log"); ph.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    prog.addHandler(ph)
    lock = open(OUT / ".lock", "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: sys.exit("another fetch_era5_recent.py is already running")

    today = dt.datetime.now(dt.timezone.utc).date()
    months = plan(today, parse_ym(a.first), parse_ym(a.last) if a.last else None)
    manifest = OUT / "manifest.csv"
    rows = read_manifest(manifest)
    todo = tasks(rows, months, OUT, a.refresh_preliminary)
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
    jobs = Jobs(OUT / "jobs.json")
    fails, done, t0 = 0, 0, time.time()
    prog.info("start: %d files, newest month first, 1 request at a time (CDS limit)", len(todo))
    for (key, y, m, nd) in todo:
        name = fname(key, y, m); final = OUT / name; part = OUT / (name + ".part"); raw = OUT / (name + ".download")
        ok, problem = False, ""
        for attempt in (1, 2):
            t1 = time.time()
            try:
                download(client, jobs, key, y, m, nd, raw)
                unpack(raw, part)
                ok, info, problem = verify(part, key, y, m, nd)
            except Exception as e:
                ok, info, problem = False, {}, f"download error: {type(e).__name__}: {str(e)[:200]}"
            if ok: break
            for p in (raw, part): p.unlink(missing_ok=True)
            log.info("%s attempt %d failed: %s", name, attempt, problem)
        done += 1
        if ok:
            os.replace(part, final); fails = 0
            rows[name] = manifest_row(key, y, m, nd, final.stat().st_size, info, dt.datetime.now(dt.timezone.utc))
            el = time.time() - t0
            prog.info("[%d/%d] %s ok: %.1f MB, %d steps, prelim=%s, %.0fs | elapsed %.1f h, ETA ~%.1f h", done, len(todo), name,
                      final.stat().st_size / 1e6, info["steps"], info["preliminary"], time.time() - t1, el / 3600,
                      el / done * (len(todo) - done) / 3600)
        else:
            fails += 1
            if rows.get(name, {}).get("verified") != "yes":              # a good older (partial) file stays
                rows[name] = {"file": name, "dataset": DATASETS[key]["name"], "month": f"{y}-{m:02d}", "verified": "no",
                              "note": problem[:200]}
            prog.info("[%d/%d] %s FAILED twice, moving on: %s", done, len(todo), name, problem)
        write_manifest(manifest, rows)
        if fails >= MAX_CONSECUTIVE_FAILS:
            prog.info("STOP: %d failures in a row (key, licence or CDS problem?). Fix and rerun; finished months are skipped.", fails)
            sys.exit(2)
    nf = sum(r.get("verified") == "no" for r in rows.values())
    prog.info("finished: %d verified, %d failed", sum(r.get("verified") == "yes" for r in rows.values()), nf)
    if nf: sys.exit(3)


if __name__ == "__main__":
    main()
