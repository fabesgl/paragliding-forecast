#!/usr/bin/env python3
"""GFS reference comparison (TODO 25), read-only analysis. Run: .venv/bin/python -I compare_gfs.py ROOT OUT

Part A  19 historical days: GFS (hourly valid times built from cycle steps 0-5) vs BARRA-C2 at Mystic launch.
Part B  recent days (2026-11-22 on): GFS vs BOM / Mystic station readings.
Part C  completeness: every cycle x step x approved field present on every day.
GFS hour T uses cycle floor(T,6h) and step T-cycle (0..5). Step 0 is the 'anl'-labelled f000 file (surface fields
there are the 0 h values of the forecast run, not an independent analysis). BARRA-C2 stamps are hh:30, so GFS hh and hh+1
are averaged. Window: 00-05 UTC (about 11:00-16:00 local).
"""
import sys, os, json, glob, math, datetime as dt, csv
import numpy as np, xarray as xr, netCDF4

ROOT, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
LAT, LON = -36.75855, 146.96575                    # Mystic launch (sites/bright.yaml)
BARRA = "/home/fabian/projects/altura/forecast/data/barra2"
OBS = "/home/fabian/projects/altura/forecast/observations"
hist = [l.split()[-1] for l in open(os.path.join(ROOT, "historical_days.txt")) if l[0] != "#"]


def bil(ds, name):
    la, lo = ds.variables["lat"][:], ds.variables["lon"][:]
    return la, lo


class GFSDay:
    def __init__(self, day):          # day 'YYYYMMDD'
        self.day, self.nc, self.coef = day, {}, None
        for c in ("00", "06", "12", "18"):
            p = f"{ROOT}/netcdf/gfs.{day}/gfs.t{c}z.regional.nc"
            if os.path.exists(p):
                self.nc[c] = netCDF4.Dataset(p)

    def point(self, d, name):
        la = d.variables["lat"][:]; lo = d.variables["lon"][:]
        # lat ascending or descending: use interp1d logic on both axes
        i = np.searchsorted(la, LAT) if la[0] < la[-1] else None
        if i is None:
            la2 = la[::-1]; i = len(la) - np.searchsorted(la2, LAT)
        i0 = int(np.argmin(abs(la - LAT)));
        # bilinear via 4 neighbours
        iy = np.argsort(abs(la - LAT))[:2]; ix = np.argsort(abs(lo - LON))[:2]
        wy = 1 - abs(la[iy] - LAT) / abs(la[iy[0]] - la[iy[1]]); wx = 1 - abs(lo[ix] - LON) / abs(lo[ix[0]] - lo[ix[1]])
        v = d.variables[name][:]
        if np.ma.is_masked(v): return np.nan
        return float(sum(wy[a] * wx[b] * v[iy[a], ix[b]] for a in range(2) for b in range(2)))

    def get(self, hour, base):        # hour 0..23 UTC of this day
        c = f"{hour//6*6:02d}"; n = hour % 6
        d = self.nc.get(c)
        if d is None: return np.nan
        pre = f"f{n:03d}__{base}__"
        for k in d.variables:
            if k.startswith(pre): return self.point(d, k)
        return np.nan


F = {  # name: (gfs base, scale fn)
    "t2m_C": ("TMP_2_m_above_ground", lambda x: x - 273.15),
    "td2m_C": ("DPT_2_m_above_ground", lambda x: x - 273.15),
    "u10": ("UGRD_10_m_above_ground", lambda x: x), "v10": ("VGRD_10_m_above_ground", lambda x: x),
    "msl_hPa": ("PRMSL_mean_sea_level", lambda x: x / 100),
    "t850_C": ("TMP_850_mb", lambda x: x - 273.15), "t700_C": ("TMP_700_mb", lambda x: x - 273.15),
    "u850": ("UGRD_850_mb", lambda x: x), "v850": ("VGRD_850_mb", lambda x: x),
    "u700": ("UGRD_700_mb", lambda x: x), "v700": ("VGRD_700_mb", lambda x: x),
    "cape": ("CAPE_surface", lambda x: x),
}
BAR = {"t2m_C": ("tas", lambda x: x - 273.15), "u10": ("uas", lambda x: x), "v10": ("vas", lambda x: x),
       "msl_hPa": ("psl", lambda x: x / 100), "t850_C": ("ta850", lambda x: x - 273.15), "t700_C": ("ta700", lambda x: x - 273.15),
       "u850": ("ua850", lambda x: x), "v850": ("va850", lambda x: x), "u700": ("ua700", lambda x: x), "v700": ("va700", lambda x: x),
       "cape": ("CAPE", lambda x: x)}


def gfs_series(day):
    g = GFSDay(day); out = {k: np.array([sc(g.get(h, b)) for h in range(24)]) for k, (b, sc) in F.items()}
    out["ws10"] = np.hypot(out["u10"], out["v10"]); return out


def barra_series(date):               # date dt.date; returns hour-stamp hh:30 values for hh=0..23 (UTC)
    out = {}
    ym = f"{date:%Y%m}"
    for k, (v, sc) in BAR.items():
        d = xr.open_dataset(f"{BARRA}/bright_area__{v}__{ym}.nc")
        p = d[v].interp(lat=LAT, lon=LON)
        sel = p.sel(time=slice(f"{date:%Y-%m-%d}T00:00", f"{date:%Y-%m-%d}T23:59"))
        a = np.full(24, np.nan)
        for t, x in zip(sel.time.values, sel.values): a[int(str(t)[11:13])] = sc(float(x))
        out[k] = a
    out["ws10"] = np.hypot(out["u10"], out["v10"]); return out


def stats(rows, keys):
    res = {}
    for k in keys:
        a = np.array([r[0].get(k, np.nan) for r in rows]); b = np.array([r[1].get(k, np.nan) for r in rows])
        m = ~np.isnan(a) & ~np.isnan(b)
        if m.sum() < 5: res[k] = None; continue
        d = a[m] - b[m]
        res[k] = dict(n=int(m.sum()), bias=float(d.mean()), rmse=float(math.sqrt((d ** 2).mean())),
                      mae=float(abs(d).mean()), corr=float(np.corrcoef(a[m], b[m])[0, 1]) if a[m].std() > 0 and b[m].std() > 0 else None)
    return res


def pairs_vs_barra(day):
    g = gfs_series(day.strftime("%Y%m%d")); b = barra_series(day)
    rows = []
    for h in range(0, 6):               # barra hh:30  vs mean(gfs hh, hh+1)
        gg = {k: np.nanmean([g[k][h], g[k][h + 1]]) if not (np.isnan(g[k][h]) or np.isnan(g[k][h + 1])) else np.nan for k in g}
        rows.append((gg, {k: b[k][h] for k in b}))
    return rows


# ---- Part A
A = {}; allrows = []
for d in hist:
    day = dt.date.fromisoformat(d)
    try:
        r = pairs_vs_barra(day); allrows += r; A[d] = stats(r, ["ws10", "t2m_C", "msl_hPa", "t850_C", "u850", "v850", "u700", "v700", "cape"])
    except Exception as e:
        A[d] = {"error": str(e)[:200]}
keys = ["ws10", "u10", "v10", "t2m_C", "msl_hPa", "t850_C", "t700_C", "u850", "v850", "u700", "v700", "cape"]
A_all = stats(allrows, keys)

# ---- Part B: recent days vs stations
def read_obs(path):
    rows = list(csv.DictReader(open(path))); out = {}
    for r in rows:
        try: t = dt.datetime.strptime(r["obs_time_utc"], "%Y-%m-%dT%H:%M:%SZ")
        except: continue
        def f(k):
            try: return float(r[k])
            except: return np.nan
        out[t] = dict(t=f("air_temp"), ws=f("wind_spd_kmh") / 3.6, p=f("press_msl") if r.get("press_msl") else f("press_qnh"))
    return out

STN = {"mystic_1234": (OBS + "/ffwx_1234.csv", LAT, LON), "wangaratta_94889": (OBS + "/94889.csv", -36.36, 146.31),
       "benalla_94884": (OBS + "/94884.csv", -36.55, 145.98)}
recent_days = sorted({os.path.basename(p)[4:] for p in glob.glob(f"{ROOT}/netcdf/gfs.*") if "gfs." in p})
B = {}
for name, (path, la, lo) in STN.items():
    obs = read_obs(path); globals()["LAT"], globals()["LON"] = la, lo
    ot, ow, op = [], [], []; gt, gw, gp = [], [], []
    for dstr in recent_days:
        if dstr < "20261122": continue
        g = gfs_series(dstr); day = dt.datetime.strptime(dstr, "%Y%m%d")
        for h in range(0, 6):                    # daytime window 00-05 UTC
            T = day + dt.timedelta(hours=h)
            sel = [v for t, v in obs.items() if abs((t - T).total_seconds()) <= 1800]
            if len(sel) < 1: continue
            ot.append(np.nanmean([s["t"] for s in sel])); ow.append(np.nanmean([s["ws"] for s in sel])); op.append(np.nanmean([s["p"] for s in sel]))
            gt.append(g["t2m_C"][h]); gw.append(g["ws10"][h]); gp.append(g["msl_hPa"][h])
    def st(a, b):
        a, b = np.array(a), np.array(b); m = ~np.isnan(a) & ~np.isnan(b)
        if m.sum() < 5: return None
        d = a[m] - b[m]; return dict(n=int(m.sum()), bias=float(d.mean()), rmse=float(math.sqrt((d ** 2).mean())),
                                      corr=float(np.corrcoef(a[m], b[m])[0, 1]))
    B[name] = dict(t2m_C=st(gt, ot), ws10_ms=st(gw, ow), msl_hPa=st(gp, op))
globals()["LAT"], globals()["LON"] = -36.75855, 146.96575

# ---- Part C completeness
EXPECT_SURF = ["UGRD_10_m_above_ground", "VGRD_10_m_above_ground", "GUST_surface", "TMP_2_m_above_ground", "DPT_2_m_above_ground",
               "CAPE_surface", "CIN_surface", "HPBL_surface", "LCDC_low_cloud_layer", "MCDC_middle_cloud_layer", "HCDC_high_cloud_layer",
               "PRES_surface", "PRMSL_mean_sea_level", "LFTX_surface", "4LFTX_surface", "PRATE_surface"]
EXPECT_PL = [f"{v}_{l}_mb" for v in ("UGRD", "VGRD", "TMP", "RH", "HGT") for l in (900, 850, 800, 700)]
C = {}
for p in sorted(glob.glob(f"{ROOT}/netcdf/gfs.*/gfs.t*z.regional.nc")):
    d = netCDF4.Dataset(p); key = p.split("/gfs.")[1][:8] + "/" + p.split(".t")[1][:2]
    names = list(d.variables)
    miss = []
    for n in range(7):
        for e in EXPECT_SURF + EXPECT_PL:
            if e == "GUST_surface" and n == 0 and False: continue
            if not any(k.startswith(f"f{n:03d}__{e}__") for k in names): miss.append(f"f{n:03d}:{e}")
    C[key] = dict(variables=len(names), missing=miss)
json.dump(dict(A_per_day=A, A_all=A_all, B=B, C=C), open(OUT + "/results.json", "w"), indent=1, default=str)
print("done", len(hist), "hist days;", len(C), "cycles")
