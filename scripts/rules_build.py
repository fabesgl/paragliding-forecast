"""Data-built XC rules for Mystic (design: data/rules_build/design.md, approved 2026-11-30). Read-only analysis: changes no rules, no rules.yaml, no dashboard, no Creo.
Three stages (run in this order, from the project root with PYTHONPATH=src):
  days   build the day table (labels + station + BARRA-C2 inputs) -> data/rules_build/days.csv. Needs the source tables to be fresh (build_source_tables.py).
  build  uses ONLY 2022-2023 (rows from 2024 on are dropped the moment the table is read): screens every input, fits limits, keeps the rules that help in both years,
         runs the IGC estimate-vs-tracks check, writes data/rules_build/{step1_screen.csv, build_report.md, igc_check.md, frozen_limits.json, frozen_limits.sha256}.
  test   checks the frozen limits are unchanged, then scores the new set on 2024-2026 against the hand-written set, ONCE (a second run needs --force).
The decision rule is fixed: the new set wins only if its rank correlation is higher AND the whole 95% range of the difference (resampled by ISO week) is above zero.
Hand-written set = the frozen rules-v3 copy (sites/bright/rules_v3.yaml; the live rules until 2026-11-30) scored on BARRA-C2 (the scoreboard's B score). No pilot names or IDs are written anywhere (IGC data are used per day, aggregated).
  forecast [--rules FILE [--baseline FILE]]  with --rules (a file in sites/bright/): the CANDIDATE test, run once by hand: the frozen rules_v3.yaml, the baseline (default rules.yaml) and the candidate, all scored with the real rules code (score_day) on the same inputs and days, each labelled with the version tag in its file -> a new folder data/rules_build/forecast_test/<candidate tag>_<date>[_2..] (never overwritten). The decision compares candidate vs baseline (the frozen-set forecast test below is not touched).
  forecast --windows [--rules FILE]  the seasonal flying-window test (TODO 22), run once by hand: live rules (default rules.yaml) scored with window arms a fixed, b seasonal, c seasonal with summer fixed -> data/flying_window/test/report.md. Does not change how the fixed window is scored.
  forecast  report only: the frozen new set and the hand-written set scored on FORECAST inputs (hist = main, decides; Single Runs time-gated = secondary), plus the forecast-vs-BARRA scale check -> data/rules_build/forecast_test/. Refits nothing.
  forecast options (every forecast mode): --gate PROFILE  the Single Runs gate profile (receta.GATE_PROFILES: original (default), sensitivity, evening21);
                   --out-dir DIR  write into a NEW folder DIR instead of the default one (refused if DIR exists; the saved originals are never rewritten).
  ESTIMATED AVAILABILITY: every time-gated number rests on issue time + an ASSUMED publication delay (Single Runs data have no recorded receipt) and is labelled so.
Usage: python scripts/rules_build.py days|build|test [--force]|forecast [...]"""
import datetime as dt, hashlib, json, re, sys
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast.rules import below, above, _in_arc

OUT = ROOT / "data" / "rules_build"
BUILD_YEARS = ("2022", "2023"); TEST_FIRST = "2024-01-01"
BANDS_USED = ("ge20", "5-20", "lt5", "free_not_flown")            # comp days and flown-distance-unknown days are never used
BAD = ("lt5", "free_not_flown")
AUC_MIN, MIN_GOOD, MIN_BAD, MIN_PAST_ZERO = 0.65, 30, 30, 20
SOFT_FLOOR = 0.35                  # a soft rule can pull a day down to Marginal (35%) but never to a no-go
ZMLA_MIN_GAIN = 0.02               # a rule that needs mixing height (GFS only live) must beat the others by this much (mean over the two folds)
BOOT_N, TEST_BOOT_N = 1000, 2000
GATE = "original"                 # Single Runs gate profile (receta.GATE_PROFILES); set from --gate
OUT_DIR = None                    # --out-dir: a new folder for this run's outputs

# Inputs. better: low / high / data (the pooled build data choose the side; both years must then agree). step: the pilot-friendly rounding.
# current: the live limit and zero_at; for launch wind and 850 hPa wind the data may tighten but never loosen zero_at past it.
SPECS = [
    dict(name="launch_wind", kind="fit", col="ws_station", barra_col="ws_barra", better="low", step=1, unit="km/h", current=(20, 32), fixed=True),
    dict(name="wind_850", kind="fit", col="w850", better="low", step=1, unit="km/h", current=(25, 45), fixed=True),
    dict(name="gusts", kind="fit", col="gust_station", barra_col="gust_barra", better="low", step=1, unit="km/h"),
    dict(name="direction", kind="share", col="dirok_station", barra_col="dirok_barra", better="high", step=1, unit="% of hours"),
    dict(name="wind_700", kind="fit", col="w700", better="low", step=1, unit="km/h"),
    dict(name="wind_850_westerly", kind="fit", col="w850_W", better="low", step=1, unit="km/h (only when 247-315 deg)"),
    dict(name="wind_850_easterly", kind="fit", col="w850_E", better="low", step=1, unit="km/h (only when 45-135 deg)"),
    dict(name="wind_850_northerly", kind="fit", col="w850_N", better="low", step=1, unit="km/h (only when 315-45 deg)"),
    dict(name="ceiling", kind="fit", col="ceiling", better="high", step=50, unit="m ASL", zmla=True),
    dict(name="ceiling_no_mixing_height", kind="fit", col="ceiling_nozmla", better="high", step=50, unit="m ASL"),
    dict(name="thermals", kind="fit", col="thermals", better="high", step=0.1, unit="m/s", zmla=True),
    dict(name="thermals_no_mixing_height", kind="fit", col="thermals_nozmla", better="high", step=0.1, unit="m/s"),
    dict(name="cloud_base", kind="fit", col="cloudbase_agl", better="high", step=50, unit="m above ground"),
    dict(name="mixing_height", kind="fit", col="zmla", better="high", step=50, unit="m", zmla=True),
    dict(name="sunshine", kind="fit", col="rsds", better="high", step=10, unit="W/m2"),
    dict(name="cloud_low", kind="fit", col="cll", better="data", step=1, unit="%"),
    dict(name="cloud_mid", kind="fit", col="clm", better="data", step=1, unit="%"),
    dict(name="cloud_high", kind="fit", col="clh", better="data", step=1, unit="%"),
]
INFO_ONLY = [("CAPE (fixed rule)", "cape", "low"), ("Rain in window (fixed rule)", "rain", "low")]      # shown in the screen for information; never fitted


# ---------------------------------------------------------------- pure maths (tested in tests/test_rules_build.py)
def auc(good, bad, better="high"):
    """Chance that a random good day sits on the better side of a random bad day (ties count half). 0.5 = no separation."""
    g, b = np.asarray(good, float), np.asarray(bad, float); g, b = g[~np.isnan(g)], b[~np.isnan(b)]
    if not len(g) or not len(b): return float("nan")
    r = pd.Series(np.concatenate([g, b])).rank().to_numpy()
    a = (r[:len(g)].sum() - len(g) * (len(g) + 1) / 2) / (len(g) * len(b))
    return float(a if better == "high" else 1 - a)


def sp(a, b):
    """Rank correlation (ties averaged); nan if either side never varies."""
    d = pd.DataFrame({"a": np.asarray(a, float), "b": np.asarray(b, float)}).dropna()
    if len(d) < 5 or d["a"].nunique() < 2 or d["b"].nunique() < 2: return float("nan")
    return float(d["a"].rank().corr(d["b"].rank()))


def week_of(date): y, w, _ = dt.date.fromisoformat(date).isocalendar(); return f"{y}-W{w:02d}"


def week_boot(weeks, stat, n=BOOT_N, seed=1):
    """95% range (2.5, 97.5 percentiles) of stat(index array) over resamples of whole ISO weeks (days in a week share weather)."""
    weeks = np.asarray(weeks); keys = np.unique(weeks); idx = {k: np.flatnonzero(weeks == k) for k in keys}; rng = np.random.default_rng(seed); v = []
    for _ in range(n):
        x = stat(np.concatenate([idx[k] for k in rng.choice(keys, len(keys))]))
        if x is not None and not np.isnan(x): v.append(x)
    return (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))) if v else (float("nan"), float("nan"))


def _r(x, step): return round(round(x / step) * step, 6)


def fit_limits(good, good_med, better, step, cap_zero=None):
    """limit = the value 9 in 10 good days are on the right side of (score about 90% there); zero_at = the value 98% of good + medium days are on the right side of.
    Both rounded to `step`; zero_at always at least one step beyond limit; cap_zero (launch/850 wind) stops zero_at loosening past today's."""
    g, m = np.asarray(good, float), np.asarray(good_med, float); g, m = g[~np.isnan(g)], m[~np.isnan(m)]
    if better == "low": lim, zero = _r(np.quantile(g, 0.9), step), _r(np.quantile(m, 0.98), step)
    else: lim, zero = _r(np.quantile(g, 0.1), step), _r(np.quantile(m, 0.02), step)
    if better == "low":
        if cap_zero is not None: zero = min(zero, cap_zero)
        lim = min(lim, round(zero - step, 6)); zero = max(zero, round(lim + step, 6))
    else:
        if cap_zero is not None: zero = max(zero, cap_zero)
        lim = max(lim, round(zero + step, 6)); zero = min(zero, round(lim - step, 6))
    return lim, zero


def past_zero(x, zero, better):
    x = np.asarray(x, float); x = x[~np.isnan(x)]
    return int((x >= zero).sum() if better == "low" else (x <= zero).sum())


def factor_vec(x, p, better, margin):
    """The rules' own below()/above() fade, soft rules floored at SOFT_FLOOR. nan stays nan."""
    out = np.full(len(x), np.nan)
    for i, v in enumerate(np.asarray(x, float)):
        if np.isnan(v): continue
        f = below(v, p["limit"], p["zero_at"], margin) if better == "low" else above(v, p["limit"], p["zero_at"], margin)
        out[i] = max(SOFT_FLOOR, f) if p.get("soft") else f
    return out


def southerly_nogo(w850, d850, arc, min_kmh):
    """0 when the 850 hPa wind comes from the southerly arc and is over min_kmh (the live no-go, never fitted), else 1; nan without data."""
    out = np.ones(len(w850))
    for i, (w, d) in enumerate(zip(np.asarray(w850, float), np.asarray(d850, float))):
        if np.isnan(w) or np.isnan(d): out[i] = np.nan
        elif _in_arc(d, tuple(arc)) and w > min_kmh: out[i] = 0.0
    return out


def add_derived(df):
    """850 hPa wind split by direction sector (speed when the day's mean direction is in the sector, else 0)."""
    d = df["d850deg"].to_numpy(float); w = df["w850"].to_numpy(float)
    for name, arc in (("W", (247, 315)), ("E", (45, 135)), ("N", (315, 45))):
        df["w850_" + name] = [np.nan if np.isnan(a) or np.isnan(b) else (b if _in_arc(a, arc) else 0.0) for a, b in zip(d, w)]
    return df


def fit_params(train, s, soft):
    x = train[s["col"]].to_numpy(float)
    if s.get("mode") == "current": return dict(limit=s["current"][0], zero_at=s["current"][1], soft=False)
    good = x[(train["band"] == "ge20").to_numpy()]; gm = x[train["band"].isin(["ge20", "5-20"]).to_numpy()]
    lim, zero = fit_limits(good, gm, s["better"], s["step"], cap_zero=s["current"][1] if s.get("fixed") else None)
    return dict(limit=lim, zero_at=zero, soft=bool(soft.get(s["name"], False)))


def score_rows(df, rules, params, cfg, mode="station"):
    """New-set XC % per row (weakest link). Fixed parts always apply: rain and CAPE factors (BARRA), the southerly-aloft no-go.
    mode 'barra' swaps the station inputs for BARRA's (the report-only preview)."""
    fs = [df["f_rain_barra"].to_numpy(float), df["f_cape_barra"].to_numpy(float), southerly_nogo(df["w850"], df["d850deg"], cfg["arc"], cfg["min850"])]
    for s in rules:
        col = s["barra_col"] if mode == "barra" and s.get("barra_col") else s["col"]; x = df[col].to_numpy(float)
        fs.append(x / 100.0 if s["kind"] == "share" else factor_vec(x, params[s["name"]], s["better"], cfg["margin"]))
    m = np.nanmin(np.vstack(fs), axis=0)
    return np.round(100 * np.clip(m, 0, 1))


def loyo(df, rules, soft, cfg, years=BUILD_YEARS):
    """Leave-one-year-out rank correlation per build year: limits fitted on the other year only, applied to this one."""
    res = {}
    for y in years:
        tr, te = df[df["year"] != y], df[df["year"] == y]
        params = {s["name"]: fit_params(tr, s, soft) for s in rules if s["kind"] != "share"}
        res[y] = sp(score_rows(te, rules, params, cfg), te["best_km"])
    return res


def select_rules(df, base, candidates, soft, cfg):
    """Add candidate rules one at a time, best separator first (candidates are already in that order). Keep one only if it raises the rank correlation in BOTH build years
    (each scored with limits drawn on the other year); a rule that needs mixing height must also gain at least ZMLA_MIN_GAIN on average. Returns (kept, log)."""
    kept, log = [], []; cur = loyo(df, base, soft, cfg)
    for s in candidates:
        trial = loyo(df, base + kept + [s], soft, cfg); gain = {y: trial[y] - cur[y] for y in cur}; mean = float(np.mean(list(gain.values())))
        need = ZMLA_MIN_GAIN if s.get("zmla") else 0.0
        ok = all(g > 0 for g in gain.values()) and (mean >= need if need else True)
        log.append(dict(rule=s["name"], gain=gain, mean_gain=mean, kept=bool(ok), after={y: trial[y] for y in trial}, before=dict(cur)))
        if ok: kept.append(s); cur = trial
    return kept, log


def screen(bd, s):
    """Step 1 for one input on the build days: AUC good vs bad with a week-resampled 95% range, per-year AUC, verdict."""
    x = bd[s["col"]].to_numpy(float); good = (bd["band"] == "ge20").to_numpy(); bad = bd["band"].isin(BAD).to_numpy(); ok = ~np.isnan(x)
    better = s["better"]
    if better == "data": better = "high" if auc(x[good], x[bad], "high") >= 0.5 else "low"
    a = auc(x[good], x[bad], better); lo, hi = week_boot(bd["week"].to_numpy()[ok], lambda i: auc(x[ok][i][good[ok][i]], x[ok][i][bad[ok][i]], better))
    per = {y: auc(x[good & (bd["year"] == y).to_numpy()], x[bad & (bd["year"] == y).to_numpy()], better) for y in BUILD_YEARS}
    ng, nb = int((good & ok).sum()), int((bad & ok).sum()); why = []
    if ng < MIN_GOOD or nb < MIN_BAD: why.append(f"under {MIN_GOOD} good / {MIN_BAD} bad days with data")
    if not a >= AUC_MIN: why.append(f"separation {a:.2f} under {AUC_MIN}")
    if not lo > 0.5: why.append("95% range reaches 0.5")
    if not all(v > 0.5 for v in per.values()): why.append("does not point the same way in both years")
    return dict(name=s["name"], better=better, auc=a, lo=lo, hi=hi, per_year=per, n_good=ng, n_bad=nb, passed=not why, why="; ".join(why) or "passes")


def igc_summary(bd, igc):
    """Estimate-vs-tracks check on build days. igc: one row per flight (date, max_alt_m, n_thermals, mean_thermal_climb_ms), clean tracks only.
    Per day: the highest top any track reached (a lower bound for the real ceiling) and the median of the flights' mean thermal climbs."""
    g = igc.groupby("date"); d = pd.DataFrame({"track_top": g["max_alt_m"].max(), "n_flights": g.size(),
                                              "track_climb": g.apply(lambda x: x.loc[x["n_thermals"] >= 3, "mean_thermal_climb_ms"].median())}).reset_index()
    m = bd.merge(d, on="date"); out = dict(days=len(m), good_days=int((m["band"] == "ge20").sum()))
    if not len(m): return out, m
    for col in ("ceiling", "ceiling_nozmla"):
        diff = m["track_top"] - m[col]; gd = m[m["band"] == "ge20"]
        out[col] = dict(median_track_minus_estimate_m=float(diff.median()), share_track_above_estimate_100m=float((diff > 100).mean()),
                        good_days_estimate_under_2000=int((gd[col] < 2000).sum()), good_days_estimate_under_2000_but_track_over_2000=int(((gd[col] < 2000) & (gd["track_top"] >= 2000)).sum()),
                        rank_agreement=sp(m[col], m["track_top"]))
    for col in ("thermals", "thermals_nozmla"):
        k = m.dropna(subset=["track_climb"]); out[col] = dict(days=len(k), median_estimate=float(k[col].median()), median_track=float(k["track_climb"].median()),
                                                                 ratio_track_over_estimate=float((k["track_climb"] / k[col]).median()), rank_agreement=sp(k[col], k["track_climb"]))
    return out, m


def sha256_of(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_frozen(json_path, sha_path):
    """Refuse to continue unless the frozen limits file exists and matches the hash saved when it was frozen."""
    json_path, sha_path = Path(json_path), Path(sha_path)
    if not json_path.exists() or not sha_path.exists(): raise SystemExit("Frozen limits not found: run the build stage first.")
    if sha256_of(json_path) != sha_path.read_text().split()[0]: raise SystemExit("frozen_limits.json no longer matches its saved hash: the limits were changed after freezing. Stop.")
    return json.loads(json_path.read_text())


def build_days_only(df):
    """The build stage's first step: keep ONLY 2022-2023 rows with both station and BARRA, on the four bands used. Test years never get past this line."""
    df = df[(df["date"] < TEST_FIRST) & df["year"].astype(str).isin(BUILD_YEARS) & df["both"] & df["band"].isin(BANDS_USED)].copy()
    assert df["date"].max() < TEST_FIRST
    df["year"] = df["year"].astype(str); df["week"] = df["date"].map(week_of); return df.reset_index(drop=True)


def label_days(R):
    """Receta's day labels (complete months only, unknown months out, tandems out) with `free` and the `band` (comp / free_not_flown / flown_km_unknown / lt5 / 5-20 / ge20; None = not flown on a weekday)."""
    from pgforecast import receta
    lab, _, _ = R.day_labels(receta.LABEL_START, "mystic"); lab = lab[lab["month_complete"]].copy(); lab["free"] = lab["date"].map(R.is_free_day)
    def band(r):
        if r.comp: return "comp"
        if not r.flown: return "free_not_flown" if r.free else None
        if pd.isna(r.best_km): return "flown_km_unknown"
        return "lt5" if r.best_km < 5 else ("5-20" if r.best_km < receta.XC_KM else "ge20")
    lab["band"] = lab.apply(band, axis=1); return lab.reset_index(drop=True)


# ---------------------------------------------------------------- stage: days (data building; reuses the rules-check method)
def make_days():
    import importlib.util, sqlite3
    from pgforecast import receta, ffwx, forecast_error as FE, sourcetables as ST
    from pgforecast.rules import score_day, _window_features
    from pgforecast.rules_config import load_rules
    R = receta.site("bright"); rules = load_rules("bright", file=HANDWRITTEN); LAUNCH = R.launch_height_m; OUT.mkdir(parents=True, exist_ok=True)

    lab = label_days(R); lab = lab[lab["band"].notna()].reset_index(drop=True); lab_dates = set(lab["date"])

    con = sqlite3.connect(f"file:{ROOT / 'data/source_tables.sqlite'}?mode=ro", uri=True); ST.require_fresh("src_obs_ffwx_raw")
    q = """SELECT valid_time_utc t, windspeed_mph, windspeed_mph_max, windspeed_mph_min, winddir FROM src_obs_ffwx_raw
           WHERE station IN ('15','55','1234') AND clock_suspect=0 AND valid_time_utc >= '2021-12-31' AND valid_time_utc >= '2016-10-24'
           AND CAST(substr(valid_time_utc,12,2) AS INTEGER) IN (23,0,1,2,3,4,5,6)"""
    d = pd.read_sql(q, con); d["t"] = pd.to_datetime(d["t"].str[:19]); loc = d["t"].dt.tz_localize("UTC").dt.tz_convert(R.timezone)
    d = d[~((loc.dt.date >= dt.date(2025, 1, 1)) & (loc.dt.date <= dt.date(2025, 6, 30)))]
    raw = d.rename(columns={"windspeed_mph": "Windspeedmph", "windspeed_mph_max": "WindspeedmphMax", "windspeed_mph_min": "WindspeedmphMin", "winddir": "Winddir"})
    raw["realQNH"] = np.nan; raw["Tempc"] = np.nan; raw["DewPoint"] = np.nan; raw, _ = ffwx.drop_impossible(raw)
    raw["hour"] = (raw["t"] + pd.Timedelta(minutes=30)).dt.floor("h"); hl = raw["hour"].dt.tz_localize("UTC").dt.tz_convert(R.timezone); raw = raw[R.hour_mask(hl)]
    raw["Winddir"] = pd.to_numeric(raw["Winddir"], errors="coerce"); ok = raw["Winddir"].between(0, 360); rad = np.radians(raw["Winddir"].where(ok)); w = raw["Windspeedmph"].fillna(0)
    raw["u"], raw["v"], raw["su"], raw["sv"] = w * np.sin(rad), w * np.cos(rad), np.sin(rad), np.cos(rad); g = raw.groupby("hour")
    sh = pd.DataFrame({"st_ws": g["Windspeedmph"].mean() * ffwx.MPH, "st_gust": g["WindspeedmphMax"].max() * ffwx.MPH, "ndir": g["Winddir"].apply(lambda x: x.between(0, 360).sum())})
    u, v, su, sv = g["u"].sum(), g["v"].sum(), g["su"].sum(), g["sv"].sum(); calm = np.hypot(u, v) < 1e-9
    sh["st_wd"] = np.where(sh["ndir"] > 0, np.degrees(np.arctan2(np.where(calm, su, u), np.where(calm, sv, v))) % 360, np.nan); sh = sh.rename_axis("time_utc").reset_index()

    spec = importlib.util.spec_from_file_location("sbmod", ROOT / "scripts" / "scoreboard.py"); argv = sys.argv; sys.argv = ["scoreboard.py"]
    sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb); sys.argv = argv; b = sb.barra_mystic(); p = sb.cfg["points"]["mystic_launch"]
    for vv in ("cll", "clm", "clh"):
        parts = []
        for _ym, da in ST.barra_months("bright_area", vv):
            t = pd.to_datetime(da["time"].values)
            if (t.minute == 30).all(): t = t + pd.Timedelta(minutes=30)
            parts.append(pd.Series(FE.bilinear(da["lat"].values, da["lon"].values, da.values, p["lat"], p["lon"]), index=t))
        s_ = pd.concat(parts); s_ = s_[~s_.index.duplicated()]; b[vv] = b["time_utc"].map(s_)
    bh = R.window(b[b["time_utc"] >= pd.Timestamp("2021-12-31")]).merge(sh, on="time_utc", how="left")

    VARS = ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "wind_speed_850hPa", "wind_direction_850hPa", "wind_speed_700hPa", "temperature_2m", "dew_point_2m",
            "cloud_cover_low", "cape", "boundary_layer_height", "shortwave_radiation", "precipitation"]
    nz = lambda x: None if x is None or pd.isna(x) else float(x)
    def dir_ok(ws, wd):
        dd = rules["direction"]; hrs = [(a, c) for a, c in zip(ws, wd) if a is not None and c is not None]
        return None if not hrs else 100 * sum(1 for a, c in hrs if a < dd["calm_below_kmh"] or _in_arc(c, tuple(dd["launch_arc_deg"]))) / len(hrs)
    rows = []
    for date, gg in bh.groupby("date"):
        if date not in lab_dates: continue
        gg = gg.sort_values("time_utc")
        if gg["wind_speed_10m"].notna().sum() < receta.MIN_HOURS_SCORED: continue
        hb = {vv: [nz(x) for x in gg[vv]] for vv in VARS}; rb = score_day(hb, rules, LAUNCH); k = rb["key"]; f = _window_features(hb, LAUNCH, rules["estimates"])
        hb2 = dict(hb); hb2["boundary_layer_height"] = [None] * len(hb["wind_speed_10m"]); k2 = score_day(hb2, rules, LAUNCH)["key"]      # ceiling and thermals without mixing height
        fb = {x["key"]: x["factor"] for x in rb["xc_rules"]}
        r = dict(date=date, barra_hours=int(gg["wind_speed_10m"].notna().sum()), xc_barra=rb["xc"], ws_barra=k["wind_kmh"], gust_barra=k["gust_kmh"], w850=k["wind850_kmh"], d850deg=f["d850"],
                 w700=f["w700"], ceiling=k["ceiling_asl_m"], ceiling_nozmla=k2["ceiling_asl_m"], thermals=k["thermal_ms"], thermals_nozmla=k2["thermal_ms"], cloudbase_agl=k["cloudbase_agl_m"],
                 zmla=k["blh_m"], rsds=k["sw_wm2"], cape=k["cape"], rain=k["rain_mm"], cll=gg["cll"].mean(), clm=gg["clm"].mean(), clh=gg["clh"].mean(),
                 f_rain_barra=fb.get("rain"), f_cape_barra=fb.get("cape"), dirok_barra=dir_ok(hb["wind_speed_10m"], hb["wind_direction_10m"]))
        n = int(gg["st_ws"].notna().sum()); r["station_hours"] = n
        if n >= R.min_hours_scored(date):
            hs = dict(hb); hs["wind_speed_10m"] = [nz(x) for x in gg["st_ws"]]; hs["wind_direction_10m"] = [nz(x) for x in gg["st_wd"]]; hs["wind_gusts_10m"] = [nz(x) for x in gg["st_gust"]]
            rs = score_day(hs, rules, LAUNCH); r.update(xc_station=rs["xc"], ws_station=rs["key"]["wind_kmh"], gust_station=rs["key"]["gust_kmh"], dirok_station=dir_ok(hs["wind_speed_10m"], hs["wind_direction_10m"]))
        rows.append(r)
    days = lab.merge(pd.DataFrame(rows), on="date", how="left"); days["year"] = days["date"].str[:4]
    days["both"] = days["xc_station"].notna() & days["xc_barra"].notna(); days["weekday"] = days["date"].map(lambda x: dt.date.fromisoformat(x).strftime("%a"))
    cols = ["date", "year", "weekday", "free", "comp", "band", "flown", "n_flights", "best_km", "source", "station_hours", "barra_hours", "both", "xc_station", "xc_barra", "ws_station", "ws_barra",
            "gust_station", "gust_barra", "dirok_station", "dirok_barra", "w850", "d850deg", "w700", "ceiling", "ceiling_nozmla", "thermals", "thermals_nozmla", "cloudbase_agl", "zmla", "rsds",
            "cape", "rain", "cll", "clm", "clh", "f_rain_barra", "f_cape_barra"]
    days[cols].to_csv(OUT / "days.csv", index=False)
    print(f"days.csv written: {len(days)} labelled days, {int(days['both'].sum())} with station and BARRA")
    print(days[days["both"]].groupby(["year", "band"]).size().unstack(fill_value=0).to_string())


# ---------------------------------------------------------------- stage: build (2022-2023 only)
def rule_cfg():
    from pgforecast.rules_config import load_rules
    r = load_rules("bright", file=HANDWRITTEN); d = r["direction"]
    return dict(margin=r["smoothing"]["full_score_margin"], arc=d["unflyable_arc_deg"], min850=d["unflyable_min_850_kmh"])


def load_igc_build():
    from pgforecast import sourcetables as ST
    rows = ST.igc_rows("SELECT date, max_alt_m, n_thermals, mean_thermal_climb_ms FROM src_flight_igc WHERE launch_site='mystic' AND low_rate=0 AND date>='2022-01-01' AND date<?", (TEST_FIRST,))
    return pd.DataFrame(rows, columns=["date", "max_alt_m", "n_thermals", "mean_thermal_climb_ms"])


def build():
    OUT.mkdir(parents=True, exist_ok=True); cfg = rule_cfg()
    df = build_days_only(add_derived(pd.read_csv(OUT / "days.csv")))               # from here on only 2022-2023 exists
    n_band = df.groupby(["year", "band"]).size().unstack(fill_value=0)
    screens = {}; specs = [dict(s) for s in SPECS]
    for s in specs:
        sc = screen(df, s); screens[s["name"]] = sc; s["better"] = sc["better"]
    # fixed-limit inputs: fitted (and capped) only if they pass step 1, else today's limits stay
    for s in specs:
        if s.get("fixed"): s["mode"] = "fit" if screens[s["name"]]["passed"] else "current"
    base = [s for s in specs if s.get("fixed")]
    soft = {}
    for s in specs:                                                                   # soft or hard: needs MIN_PAST_ZERO build days beyond its zero point
        if s["kind"] == "share" or s.get("mode") == "current": continue
        p = fit_params(df, s, {}); soft[s["name"]] = past_zero(df[s["col"]], p["zero_at"], s["better"]) < MIN_PAST_ZERO
    cand = sorted([s for s in specs if not s.get("fixed") and screens[s["name"]]["passed"]], key=lambda s: (bool(s.get("zmla")), -screens[s["name"]]["auc"]))      # rules every model can supply first, best separator first; mixing-height ones last
    kept, log = select_rules(df, base, cand, soft, cfg); rules = base + kept
    base_only = loyo(df, base, soft, cfg); final_loyo = loyo(df, rules, soft, cfg)
    old = {y: sp(df.loc[df["year"] == y, "xc_barra"], df.loc[df["year"] == y, "best_km"]) for y in BUILD_YEARS}
    # final limits on all build days, with 95% ranges
    frozen_rules = []; wk = df["week"].to_numpy()
    for s in rules:
        e = dict(name=s["name"], kind=s["kind"], col=s["col"], barra_col=s.get("barra_col"), better=s["better"], step=s["step"], unit=s["unit"], zmla=bool(s.get("zmla")), fixed=bool(s.get("fixed")), mode=s.get("mode", "fit"))
        if s["kind"] != "share":
            p = fit_params(df, s, soft); e.update(limit=p["limit"], zero_at=p["zero_at"], soft=p["soft"], current=list(s["current"]) if s.get("current") else None)
            x = df[s["col"]].to_numpy(float); gd = (df["band"] == "ge20").to_numpy(); gm = df["band"].isin(["ge20", "5-20"]).to_numpy()
            if s.get("mode") != "current":
                capz = s["current"][1] if s.get("fixed") else None
                ranges = {"limit": [], "zero_at": []}; rng = np.random.default_rng(1); keys = np.unique(wk); idx = {k: np.flatnonzero(wk == k) for k in keys}
                for _ in range(BOOT_N):
                    i = np.concatenate([idx[k] for k in rng.choice(keys, len(keys))]); l_, z_ = fit_limits(x[i][gd[i]], x[i][gm[i]], s["better"], s["step"], cap_zero=capz); ranges["limit"].append(l_); ranges["zero_at"].append(z_)
                e["limit_range"] = [float(np.percentile(ranges["limit"], 2.5)), float(np.percentile(ranges["limit"], 97.5))]; e["zero_range"] = [float(np.percentile(ranges["zero_at"], 2.5)), float(np.percentile(ranges["zero_at"], 97.5))]
            e["days_past_zero"] = past_zero(x, p["zero_at"], s["better"])
        frozen_rules.append(e)
    frozen = dict(frozen_on=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), build_years=list(BUILD_YEARS), build_days=len(df), cfg=cfg, rules=frozen_rules,
                  dropped=[dict(name=n, why=sc["why"]) for n, sc in screens.items() if not sc["passed"]], selection_log=log)
    (OUT / "frozen_limits.json").write_text(json.dumps(frozen, indent=1, default=float)); (OUT / "frozen_limits.sha256").write_text(sha256_of(OUT / "frozen_limits.json") + "  frozen_limits.json\n")
    pd.DataFrame([dict(input=n, better=sc["better"], auc=round(sc["auc"], 3), auc_lo=round(sc["lo"], 3), auc_hi=round(sc["hi"], 3), auc_2022=round(sc["per_year"]["2022"], 3), auc_2023=round(sc["per_year"]["2023"], 3),
                       good_days=sc["n_good"], bad_days=sc["n_bad"], passes=sc["passed"], why=sc["why"]) for n, sc in screens.items()]).to_csv(OUT / "step1_screen.csv", index=False)
    write_build_report(df, n_band, specs, screens, base, kept, log, soft, base_only, final_loyo, old, frozen_rules, cfg)
    print((OUT / "build_report.md").read_text())


def write_build_report(df, n_band, specs, screens, base, kept, log, soft, base_only, final_loyo, old, frozen_rules, cfg):
    f2 = lambda v: "n/a" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.2f}"; f3 = lambda v: "n/a" if v is None or np.isnan(v) else f"{v:+.3f}"
    L = ["# Rules build: 2022-2023 only", "", f"Made {dt.datetime.now():%Y-%m-%d %H:%M}. Only 2022-2023 rows were read by this stage. No pilot names or IDs. Nothing live was changed.", "",
         "## Build days (station + BARRA, comp and distance-unknown days left out)", "", "| year | good (>=20 km) | medium (5-20) | bad: flown <5 km | bad: free not flown |", "|---|---|---|---|---|"]
    for y, r in n_band.iterrows(): L.append(f"| {y} | {r.get('ge20', 0)} | {r.get('5-20', 0)} | {r.get('lt5', 0)} | {r.get('free_not_flown', 0)} |")
    L += ["", "## Step 1: does the input separate good from bad days?", "", f"Separation = chance a random good day is on the better side of a random bad day (0.5 = none). Kept for step 5 only if at least {AUC_MIN}, 95% range (resampled by week) above 0.5, and above 0.5 in 2022 and in 2023, with at least {MIN_GOOD} good and {MIN_BAD} bad days.", "",
          "| input | better | separation (95% range) | 2022 | 2023 | good / bad days | verdict |", "|---|---|---|---|---|---|---|"]
    for s in specs:
        c = screens[s["name"]]; L.append(f"| {s['name']} | {c['better']} | {f2(c['auc'])} ({f2(c['lo'])} to {f2(c['hi'])}) | {f2(c['per_year']['2022'])} | {f2(c['per_year']['2023'])} | {c['n_good']} / {c['n_bad']} | {'**passes**' if c['passed'] else 'dropped: ' + c['why']} |")
    for name, col, better in INFO_ONLY:
        x = df[col].to_numpy(float); L.append(f"| {name} | {better} | {f2(auc(x[(df['band'] == 'ge20').to_numpy()], x[df['band'].isin(BAD).to_numpy()], better))} | | | | fixed, never fitted (information only) |")
    L += ["", "Launch wind and 850 hPa wind: " + "; ".join(f"{s['name']} uses " + ("the fitted limits (capped: zero_at never looser than today's)" if s["mode"] == "fit" else "TODAY'S limits (it did not pass step 1; dropping it would loosen the rule)") for s in base) + ".", "",
          "## Step 5: adding rules one at a time (best separator first; rules that every forecast model can supply go before the ones that need mixing height)", "", "Each rule is scored with limits drawn on the other build year. Kept only if the rank correlation with best distance rises in BOTH years" + f" (a rule needing mixing height, which only GFS supplies live, must also gain {ZMLA_MIN_GAIN:.2f} on average).", "",
          "| rule | gain in 2022 | gain in 2023 | decision |", "|---|---|---|---|"]
    for e in log: L.append(f"| {e['rule']} | {f3(e['gain']['2022'])} | {f3(e['gain']['2023'])} | {'**kept**' if e['kept'] else 'not kept'} |")
    L += ["", f"Starting point (fixed parts + launch wind + 850 hPa wind): rank correlation 2022 {f2(base_only['2022'])}, 2023 {f2(base_only['2023'])}. After selection: 2022 {f2(final_loyo['2022'])}, 2023 {f2(final_loyo['2023'])} (each year with limits from the other year).",
          f"Hand-written rules on BARRA, same build days (no fitting, for reference): 2022 {f2(old['2022'])}, 2023 {f2(old['2023'])}.", "",
          "## Fitted limits (all 2022-2023 build days; 95% ranges resampled by week)", "", "| rule | better | limit (about 90% score) | zero_at (0%) | form | days past zero_at | can it score 0%? | today's live value |", "|---|---|---|---|---|---|---|---|"]
    for e in frozen_rules:
        if e["kind"] == "share": L.append(f"| {e['name']} | high | share of window hours in the launch arc or calm, used as the score (no fitted limit) | | share | | yes | same idea, with the valley-wind estimate |"); continue
        cur = e.get("current"); live = f"{cur[0]} / {cur[1]} {e['unit']}" if cur else "(no live rule)"
        lr = f" ({e['limit_range'][0]:g} to {e['limit_range'][1]:g})" if "limit_range" in e else ""; zr = f" ({e['zero_range'][0]:g} to {e['zero_range'][1]:g})" if "zero_range" in e else ""
        L.append(f"| {e['name']} | {e['better']} | {e['limit']:g}{lr} {e['unit']} | {e['zero_at']:g}{zr} | {'today\'s limits kept' if e['mode'] == 'current' else ('soft (floor 35%)' if e['soft'] else 'hard')} | {e.get('days_past_zero', '')} | {'no, soft' if e['soft'] else 'yes'} | {live} |")
    if not kept: L += ["", "No extra rule was kept beyond launch wind and 850 hPa wind."]
    # in-sample look at the fade (information)
    params = {e["name"]: dict(limit=e["limit"], zero_at=e["zero_at"], soft=e["soft"]) for e in frozen_rules if e["kind"] != "share"}
    rules = [dict(s) for s in specs if s["name"] in {e["name"] for e in frozen_rules}]; order = {e["name"]: i for i, e in enumerate(frozen_rules)}; rules.sort(key=lambda s: order[s["name"]])
    for s in rules:
        if s["name"] in params: s["mode"] = next(e["mode"] for e in frozen_rules if e["name"] == s["name"])
    sc = score_rows(df, rules, params, cfg); df = df.assign(new=sc); L += ["", "## Where the build days land (in-sample, so flattering; information only)", "", "| band | new: Good (65+) | new: Marginal | new: Poor (<35) | hand-written (BARRA): Good | Marginal | Poor |", "|---|---|---|---|---|---|---|"]
    for b_, lab_ in (("ge20", "good >=20 km"), ("5-20", "medium 5-20 km"), ("lt5", "flown < 5 km"), ("free_not_flown", "free, not flown")):
        g = df[df["band"] == b_]; sh = lambda v: tuple(f"{100 * x:.0f}%" for x in ((v >= 65).mean(), ((v >= 35) & (v < 65)).mean(), (v < 35).mean()))
        L.append(f"| {lab_} ({len(g)}) | " + " | ".join(sh(g["new"]) + sh(g["xc_barra"])) + " |")
    open(OUT / "build_report.md", "w").write("\n".join(L) + "\n")
    # IGC check
    igc = load_igc_build(); res, m = igc_summary(df, igc); I = ["# Is it the estimate or the limit? (IGC tracks, 2022-2023 build days only)", "",
        "Per day: the highest point any clean (not low-rate) Mystic track reached, in metres ASL. A track top is a LOWER bound for the real ceiling (pilots leave before the top), so a track above the estimate is a real miss by the estimate.", ""]
    if not res.get("days"): I.append("No build day has a clean IGC track: the check cannot be made.")
    else:
        I += [f"Days with a clean track: {res['days']} ({res['good_days']} of them good days).", "", "| estimate | median (track top minus estimate), m | days the track top is >100 m above the estimate | good days with estimate under 2000 m | ...of which a track went over 2000 m | rank agreement with the track top |", "|---|---|---|---|---|---|"]
        for c in ("ceiling", "ceiling_nozmla"):
            r = res[c]; I.append(f"| {c} | {r['median_track_minus_estimate_m']:.0f} | {100 * r['share_track_above_estimate_100m']:.0f}% | {r['good_days_estimate_under_2000']} | {r['good_days_estimate_under_2000_but_track_over_2000']} | {f2(r['rank_agreement'])} |")
        I += ["", "| thermal estimate | days with measured climbs | median estimate, m/s | median measured climb (mean of each flight's thermals), m/s | measured / estimate (median) | rank agreement |", "|---|---|---|---|---|---|"]
        for c in ("thermals", "thermals_nozmla"):
            r = res[c]; I.append(f"| {c} | {r['days']} | {r['median_estimate']:.2f} | {r['median_track']:.2f} | {r['ratio_track_over_estimate']:.2f} | {f2(r['rank_agreement'])} |")
        c0, t0 = res["ceiling_nozmla"], res["thermals_nozmla"]
        verdict_c = ("the ESTIMATE looks too low: tracks reach well above it" if c0["median_track_minus_estimate_m"] > 150 else "the estimate is not clearly low against the tracks, so the LIMIT is the more likely problem")
        verdict_t = ("the ESTIMATE's scale looks off (measured climbs differ from it by more than a quarter)" if not 0.75 <= t0["ratio_track_over_estimate"] <= 1.33 else "the estimate's scale matches the measured climbs, so the LIMIT is the more likely problem") + (f"; its day-to-day ranking agrees only weakly with measured climbs (rank {f2(t0['rank_agreement'])})" if t0["rank_agreement"] < 0.3 else "")
        I += ["", "My reading (thresholds chosen now, not pre-registered: 150 m for the ceiling, 0.75-1.33 for the climb ratio):", f"- Ceiling: {verdict_c}.", f"- Thermals: {verdict_t}."]
    parts = [n for n in ("cloud_base", "mixing_height", "sunshine", "ceiling", "ceiling_no_mixing_height", "thermals", "thermals_no_mixing_height")]
    I += ["", "Parts of the estimate, separation of good from bad days (build years):", "", "| input | separation |", "|---|---|"] + [f"| {n} | {f2(screens[n]['auc'])} ({f2(screens[n]['lo'])} to {f2(screens[n]['hi'])}) |" for n in parts]
    open(OUT / "igc_check.md", "w").write("\n".join(I) + "\n"); open(OUT / "build_report.md", "a").write("\n" + "\n".join(I[1:]) + "\n")


# ---------------------------------------------------------------- stage: test (2024-2026, once)
def test(force=False):
    from pgforecast import creo
    res_path = OUT / "test_result.json"
    if res_path.exists() and not force: raise SystemExit("The test has already been run once (test_result.json exists). Re-running needs --force and counts as looking again.")
    fz = check_frozen(OUT / "frozen_limits.json", OUT / "frozen_limits.sha256"); cfg = fz["cfg"]
    df = add_derived(pd.read_csv(OUT / "days.csv")); df["year"] = df["year"].astype(str)
    te = df[(df["date"] >= TEST_FIRST) & df["both"] & df["band"].isin(BANDS_USED)].copy(); te["week"] = te["date"].map(week_of)
    rules = [dict(name=e["name"], kind=e["kind"], col=e["col"], barra_col=e["barra_col"], better=e["better"]) for e in fz["rules"]]
    params = {e["name"]: dict(limit=e["limit"], zero_at=e["zero_at"], soft=e["soft"]) for e in fz["rules"] if e["kind"] != "share"}
    te["new_station"] = score_rows(te, rules, params, cfg); te["new_barra"] = score_rows(te, rules, params, cfg, "barra")
    te = te.dropna(subset=["new_station", "xc_barra", "xc_station", "best_km"]).reset_index(drop=True)
    wk = te["week"].to_numpy(); truth = te["best_km"].to_numpy(float)
    def row(a, b):
        d, lo, hi = creo.cluster_bootstrap_diff(wk, truth, te[a], te[b], n=TEST_BOOT_N); return dict(a=sp(te[a], truth), b=sp(te[b], truth), diff=d, lo=lo, hi=hi)
    main = row("new_station", "xc_barra"); r1 = row("xc_station", "xc_barra"); r2 = row("new_barra", "xc_barra")
    wins = main["diff"] > 0 and main["lo"] > 0
    by_year = {y: dict(days=int((te["year"] == y).sum()), new=sp(te.loc[te["year"] == y, "new_station"], te.loc[te["year"] == y, "best_km"]), old=sp(te.loc[te["year"] == y, "xc_barra"], te.loc[te["year"] == y, "best_km"])) for y in sorted(te["year"].unique())}
    n_band = te.groupby("band").size().to_dict()
    out = dict(run_on=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), days=len(te), bands=n_band, main=main, handwritten_on_station=r1, new_on_barra_only=r2, wins=bool(wins), by_year=by_year)
    res_path.write_text(json.dumps(out, indent=1, default=float))
    f3 = lambda v: f"{v:+.3f}"; names = [e["name"] for e in fz["rules"]]
    L = ["# Test on 2024-2026 (run once, limits frozen before)", "", f"Run {out['run_on']}. Frozen limits file hash checked. Rules in the new set: {', '.join(names)} (+ the fixed rain, CAPE and southerly-aloft no-go).",
         f"Test days: {len(te)} (good >=20 km {n_band.get('ge20', 0)}, medium {n_band.get('5-20', 0)}, flown <5 km {n_band.get('lt5', 0)}, free not flown {n_band.get('free_not_flown', 0)}); comp days left out. Score = rank correlation of XC % with best distance (not flown = 0 km); 95% range of the difference from {TEST_BOOT_N} resamples of whole ISO weeks.", "",
         "## Decision test", "", "| comparison | new set | hand-written | difference (new minus hand-written) | 95% range |", "|---|---|---|---|---|",
         f"| **New set on station + BARRA vs hand-written on BARRA** | {main['a']:.3f} | {main['b']:.3f} | {f3(main['diff'])} | {f3(main['lo'])} to {f3(main['hi'])} |", "",
         f"**Decision rule (fixed beforehand): the new set wins only if it ranks days better AND the whole 95% range is above zero. Result: {'THE NEW SET WINS.' if wins else 'THE NEW SET DOES NOT WIN.'}**", "",
         "## Report-only rows (do not decide anything)", "", "| comparison | first | second | difference | 95% range |", "|---|---|---|---|---|",
         f"| Hand-written rules on station + BARRA vs hand-written on BARRA (how much comes from the inputs alone) | {r1['a']:.3f} | {r1['b']:.3f} | {f3(r1['diff'])} | {f3(r1['lo'])} to {f3(r1['hi'])} |",
         f"| New set on BARRA only vs hand-written on BARRA (how it copes without station data) | {r2['a']:.3f} | {r2['b']:.3f} | {f3(r2['diff'])} | {f3(r2['lo'])} to {f3(r2['hi'])} |", "",
         "## By year (information)", "", "| year | days | new set | hand-written (BARRA) |", "|---|---|---|---|"] + [f"| {y} | {v['days']} | {v['new']:.3f} | {v['old']:.3f} |" for y, v in by_year.items()]
    open(OUT / "test_report.md", "w").write("\n".join(L) + "\n"); print("\n".join(L))


# ---------------------------------------------------------------- stage: forecast (report only; frozen limits, nothing refitted)
FC_OUT = OUT / "forecast_test"; FC_VARS = ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "wind_speed_850hPa", "wind_direction_850hPa", "wind_speed_700hPa", "wind_direction_700hPa", "temperature_2m",
    "dew_point_2m", "cloud_cover_low", "cape", "boundary_layer_height", "shortwave_radiation", "precipitation"]
MIN_FC_DAYS = 30
INPUT_COLS = dict(w850="wind_850", rsds="sunshine", thermals_nozmla="thermals_no_mixing_height")      # the new set's inputs that are not launch wind, and their rule names


def frozen_setup():
    """(rules, params, cfg) of the frozen new set, after the hash check. Nothing is refitted."""
    fz = check_frozen(OUT / "frozen_limits.json", OUT / "frozen_limits.sha256")
    rules = [dict(name=e["name"], kind=e["kind"], col=e["col"], barra_col=e["barra_col"], better=e["better"], unit=e["unit"]) for e in fz["rules"]]
    params = {e["name"]: dict(limit=e["limit"], zero_at=e["zero_at"], soft=e["soft"]) for e in fz["rules"] if e["kind"] != "share"}
    return rules, params, fz["cfg"]


def model_day_row(h, rules, launch):
    """One model's day (dict of hourly lists in the rules' variable names) -> the hand-written XC % and the inputs the new set reads
    (launch wind as ws_station, w850, d850deg, rsds, thermals without mixing height, rain and CAPE factors). None if the rules give no score."""
    from pgforecast.rules import score_day, _window_features
    rb = score_day(h, rules_handwritten(), launch)
    if rb["xc"] is None: return None
    h2 = dict(h); h2["boundary_layer_height"] = [None] * len(h["wind_speed_10m"]); k2 = score_day(h2, rules_handwritten(), launch)["key"]; k = rb["key"]
    f = _window_features(h, launch, rules_handwritten()["estimates"]); fb = {x["key"]: x["factor"] for x in rb["xc_rules"]}
    return dict(xc_old=rb["xc"], ws_station=k["wind_kmh"], w850=k["wind850_kmh"], d850deg=f["d850"], rsds=k["sw_wm2"], thermals_nozmla=k2["thermal_ms"],
                f_rain_barra=fb.get("rain"), f_cape_barra=fb.get("cape"))


HANDWRITTEN = "rules_v3.yaml"       # the hand-written set this script compares against: the frozen rules-v3 copy (live until 2026-11-30), not the live rules.yaml
_HW = {}
def rules_handwritten():
    if "r" not in _HW:
        from pgforecast.rules_config import load_rules
        _HW["r"] = load_rules("bright", file=HANDWRITTEN)
    return _HW["r"]


def score_forecast_frame(df, models, R, rules, params, cfg):
    """df: hourly forecast rows in the flying window (columns model, date, time_utc + FC_VARS). Each model is scored with each rule set over the window (gaps filled from the other
    models, as the scoreboard and the dashboard do); returns the long table (date, model, inputs, xc_old, xc_new) and the per-day table (date, n_models, xc_old, xc_new = mean over models, rounded)."""
    rows = []
    for date, g in df.groupby("date"):
        hours = sorted(g["time_utc"].unique()); piv = {m: g[g["model"] == m].drop_duplicates("time_utc").set_index("time_utc").reindex(hours) for m in models if (g["model"] == m).any()}
        for m, p in piv.items():
            if p["wind_speed_10m"].notna().sum() < R.min_hours_scored(date): continue
            h = {}
            for v in FC_VARS:
                own = p[v].tolist(); others = [piv[o][v].tolist() for o in piv if o != m]; col = []
                for i, x in enumerate(own):
                    if pd.isna(x):
                        vals = [o[i] for o in others if not pd.isna(o[i])]; x = sum(vals) / len(vals) if vals else None
                    col.append(None if x is None or pd.isna(x) else float(x))
                h[v] = col
            r = model_day_row(h, rules, R.launch_height_m)
            if r is not None: rows.append(dict(date=date, model=m, **r))
    long = pd.DataFrame(rows)
    if long.empty: return long, pd.DataFrame(columns=["date", "n_models", "xc_old", "xc_new"])
    long["xc_new"] = score_rows(long, rules, params, cfg)
    day = long.groupby("date").agg(n_models=("model", "size"), xc_old=("xc_old", "mean"), xc_new=("xc_new", "mean")).reset_index()
    day["xc_old"], day["xc_new"] = day["xc_old"].round(), day["xc_new"].round(); return long, day



def rating(p):
    """The dashboard's words from the live rating cut-offs: good / marginal / poor (poor = no-go side)."""
    r = rules_handwritten()["ratings"]; return "good" if p >= r["good_min_pct"] else "marginal" if p >= r["marginal_min_pct"] else "poor"


def compare(day, truth_col="best_km", n=TEST_BOOT_N):
    """New minus hand-written rank correlation with best distance, and its 95% range from resamples of whole ISO weeks (creo.cluster_bootstrap_diff)."""
    from pgforecast import creo
    d, lo, hi = creo.cluster_bootstrap_diff(day["date"].map(week_of).to_numpy(), day[truth_col].to_numpy(float), day["xc_new"], day["xc_old"], n=n)
    return dict(days=int(len(day)), new=sp(day["xc_new"], day[truth_col]), old=sp(day["xc_old"], day[truth_col]), diff=float(d), lo=float(lo), hi=float(hi))


def scale_check(long_fc, bd, rules_new):
    """Forecast inputs vs BARRA inputs on the same days (build years). long_fc: per model-day forecast inputs; bd: days.csv rows with BARRA inputs.
    Returns one row per input: medians, the median paired difference, and the share of days past the limit and past zero_at on each source."""
    fc = long_fc.groupby("date")[list(INPUT_COLS)].mean().reset_index(); out = []
    for col, name in INPUT_COLS.items():
        e = next(x for x in rules_new if x["name"] == name); lim, zero, better = e["limit"], e["zero_at"], e["better"]
        m = fc[["date", col]].merge(bd[["date", col]], on="date", suffixes=("_fc", "_ba")).dropna()
        past = lambda x, t: float((x >= t).mean() if better == "low" else (x <= t).mean())
        out.append(dict(input=name, unit=e["unit"], days=len(m), limit=lim, zero_at=zero, median_forecast=float(m[col + "_fc"].median()), median_barra=float(m[col + "_ba"].median()),
                        median_difference=float((m[col + "_fc"] - m[col + "_ba"]).median()), past_limit_forecast=past(m[col + "_fc"], lim), past_limit_barra=past(m[col + "_ba"], lim),
                        past_zero_forecast=past(m[col + "_fc"], zero), past_zero_barra=past(m[col + "_ba"], zero)))
    return pd.DataFrame(out)


def single_run_frames(R, models, cols):
    """{lead: hourly rows} from src_forecast_single (the 00 UTC run of each day): the run of day R gives lead 1 for R+1 and lead 2 for R+2, flying-window hours only."""
    from pgforecast import sourcetables as ST
    s = ST.forecast_single(models, cols); s["run"] = pd.to_datetime(s["issue_time_utc"].dt.strftime("%Y-%m-%dT%H:%M")).dt.normalize(); s["time_utc"] = ST.naive(s)
    s = s[["issue_time_utc", "run", "model", "time_utc"] + cols]; out = {1: [], 2: []}
    for _, day in s.groupby("issue_time_utc", sort=True):
        for m in models:
            df = day[day["model"] == m][["issue_time_utc", "model", "time_utc"] + cols]
            if df.empty: continue
            for lead in out: out[lead].append(df[df["time_utc"].dt.normalize() == day["run"].iloc[0] + pd.Timedelta(days=lead)])
    return {lead: R.window(pd.concat(p, ignore_index=True)) for lead, p in out.items() if p}


def fmt_cmp(r, f=lambda v: f"{v:+.3f}"):
    return f"| {r['days']} | {r['new']:.3f} | {r['old']:.3f} | {f(r['diff'])} | {f(r['lo'])} to {f(r['hi'])} |"


def forecast():
    from pgforecast import receta, sourcetables as ST, timegate as TG
    rules, params, cfg = frozen_setup(); R = receta.site("bright"); FC_OUT.mkdir(parents=True, exist_ok=True)
    ST.require_fresh("src_forecast_hist", "src_forecast_single", "src_flight_xcontest", "src_flight_igc")
    lab = label_days(R); lab = lab[lab["date"] >= TEST_FIRST]; lab["best_km"] = lab["best_km"].astype(float)
    tr = lab[lab["band"].isin(BANDS_USED)].dropna(subset=["best_km"]); tr_all = lab[lab["band"].isin(BANDS_USED) | lab["band"].isna()].dropna(subset=["best_km"])       # tr = the same day set as the first test; tr_all adds weekday not-flown days

    # 1. MAIN: short-lead archive (hist), 2024 on
    hist = ST.legacy(ST.forecast_hist("mystic_launch", receta.MODELS_DAILY, FC_VARS, since=TEST_FIRST)); hist = R.window(hist)
    hist = hist[hist["date"].isin(set(tr_all["date"]))]; long_h, day_h = score_forecast_frame(hist, receta.MODELS_DAILY, R, rules, params, cfg)
    main_df = day_h.merge(tr[["date", "best_km", "band"]], on="date"); main_df["year"] = main_df["date"].str[:4]
    all_df = day_h.merge(tr_all[["date", "best_km", "band"]], on="date")
    main = compare(main_df); main_all = compare(all_df); wins = main["diff"] > 0 and main["lo"] > 0
    by_year = {y: dict(days=len(g), new=sp(g["xc_new"], g["best_km"]), old=sp(g["xc_old"], g["best_km"])) for y, g in main_df.groupby("year")}
    main_df["rating_old"], main_df["rating_new"] = main_df["xc_old"].map(rating), main_df["xc_new"].map(rating)
    moves = pd.crosstab(main_df["rating_old"], main_df["rating_new"]).reindex(index=["good", "marginal", "poor"], columns=["good", "marginal", "poor"], fill_value=0)
    zeroed = main_df[(main_df["xc_new"] == 0) & (main_df["best_km"] >= receta.XC_KM)][["date", "best_km", "xc_old", "xc_new"]]
    old_zero_flown = int(((main_df["xc_old"] == 0) & (main_df["best_km"] >= receta.XC_KM)).sum()); n_ge20 = int((main_df["best_km"] >= receta.XC_KM).sum())

    # 2. SECONDARY: single runs, time-gated, leads 1 and 2
    sec = {}; gate_txt = {}
    frames = single_run_frames(R, receta.MODELS_SINGLE_RUNS, FC_VARS)
    for lead, raw in sorted(frames.items()):
        kept, st = TG.gate_frame(raw, "issue", lead, **TG.profile(GATE)); gate_txt[lead] = st
        kept = kept[kept["date"].isin(set(tr["date"]))]; _, dd = score_forecast_frame(kept, receta.MODELS_SINGLE_RUNS, R, rules, params, cfg)
        d = dd.merge(tr[["date", "best_km", "band"]], on="date"); d["lead"] = lead; sec[lead] = d
    sec_rows = {lead: (compare(d) if len(d) >= MIN_FC_DAYS else dict(days=len(d))) for lead, d in sec.items()}
    sec_dates = set.intersection(*[set(d["date"]) for d in sec.values()]) if sec else set()          # like for like: the short-lead archive, the same days, the same three models
    same = None
    if len(sec_dates) >= MIN_FC_DAYS:
        _, dh3 = score_forecast_frame(hist[hist["date"].isin(sec_dates)], receta.MODELS_SINGLE_RUNS, R, rules, params, cfg); same = compare(dh3.merge(tr[["date", "best_km"]], on="date"))

    # 3. scale check, build years
    bd = pd.read_csv(OUT / "days.csv"); bd = bd[bd["year"].astype(str).isin(BUILD_YEARS) & bd["band"].isin(BANDS_USED)]
    hb = ST.legacy(ST.forecast_hist("mystic_launch", receta.MODELS_DAILY, FC_VARS, since="2022-01-01")); hb = R.window(hb); hb = hb[hb["date"].isin(set(bd["date"])) & (hb["date"] < TEST_FIRST)]
    long_b, _ = score_forecast_frame(hb, receta.MODELS_DAILY, R, rules, params, cfg)
    sc = scale_check(long_b, bd, [e | params[e["name"]] for e in rules if e["name"] in INPUT_COLS.values()])

    # write
    out = main_df.copy(); out.to_csv(FC_OUT / "days_main.csv", index=False); pd.concat(sec.values()).to_csv(FC_OUT / "days_single_runs.csv", index=False); sc.to_csv(FC_OUT / "scale_check.csv", index=False)
    res = dict(run_on=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), main=main, main_all_days=main_all, wins=bool(wins), by_year=by_year, single_runs=sec_rows,
               same_days_hist=same, moves=moves.to_dict(), zeroed_flown_20=zeroed.to_dict("records"), old_zero_flown_20=old_zero_flown, flown_20_days=n_ge20)
    (FC_OUT / "result.json").write_text(json.dumps(res, indent=1, default=float))
    write_forecast_report(res, rules, params, main_df, moves, zeroed, sc, sec, sec_rows, gate_txt, same)


def write_forecast_report(res, rules, params, main_df, moves, zeroed, sc, sec, sec_rows, gate_txt, same):
    from pgforecast import receta
    f3 = lambda v: f"{v:+.3f}"; m = res["main"]; ma = res["main_all_days"]; bands = main_df["band"].value_counts().to_dict()
    L = [receta.UNGATED_LABEL, "", gate_label(), "", "# Data-built XC rules vs hand-written rules, on FORECAST inputs", "",
         f"Run {res['run_on']}. Report only: no live rule, rules.yaml, dashboard or Creo changed. Frozen limits (`data/rules_build/frozen_limits.json`) hash checked (97dc7ffa...c2a8); nothing refitted. "
         f"New set: {', '.join(e['name'] for e in rules)} (+ the fixed rain, CAPE and southerly-aloft no-go). Hand-written set: the frozen rules-v3 XC rules (`sites/bright/rules_v3.yaml`). "
         "Both are scored the scoreboard-A way: each model scored over the flying window, then the models averaged (gaps filled from the other models). No pilot names or IDs.", "",
         f"Days: Receta's day labels, 2024-2026, complete months only, unknown months out, tandems out, Bright Open days out; not flown = 0 km. Same day set as the BARRA test (flown, or a weekend/holiday with nobody flying): "
         f"good >=20 km {bands.get('ge20', 0)}, medium {bands.get('5-20', 0)}, flown <5 km {bands.get('lt5', 0)}, free not flown {bands.get('free_not_flown', 0)}. Score = rank correlation of XC % with best distance; 95% range from {TEST_BOOT_N} paired resamples of whole ISO weeks.", "",
         "## 1. MAIN test (decides): short-lead archive (`src_forecast_hist`), 2024-2026", "", "**Inputs not time-gated: a benchmark.**", "",
         "| days | new set | hand-written | difference (new minus hand-written) | 95% range |", "|---|---|---|---|---|", fmt_cmp(m), "",
         f"**Decision rule (fixed beforehand): the new set goes live only if its rank correlation is higher AND the whole 95% range of the difference is above zero. Result: {'THE NEW SET PASSES.' if res['wins'] else 'THE NEW SET DOES NOT PASS.'}** "
         f"(Difference {f3(m['diff'])}, range {f3(m['lo'])} to {f3(m['hi'])}.)", "",
         "Report only: the same test over every labelled day, adding weekdays when nobody flew:", "", "| days | new set | hand-written | difference | 95% range |", "|---|---|---|---|---|", fmt_cmp(ma), "",
         "### Per year", "", "| year | days | new set | hand-written |", "|---|---|---|---|"] + [f"| {y} | {v['days']} | {v['new']:.3f} | {v['old']:.3f} |" for y, v in res["by_year"].items()] + [
         "", "### Days that change band (good 65%+ / marginal 35-64% / poor under 35%: the dashboard's words; poor includes the no-go days)", "", f"Rows = hand-written, columns = new set. {int(moves.values.sum() - sum(moves.values[i][i] for i in range(3)))} of {int(moves.values.sum())} days change band.", "",
         "| hand-written \\ new | good | marginal | poor |", "|---|---|---|---|"] + [f"| {r} | " + " | ".join(str(int(moves.loc[r, c])) for c in moves.columns) + " |" for r in moves.index] + [
         "", f"### Days the new set zeroes that someone flew {receta.XC_KM:.0f} km or more", "", f"New set: {len(zeroed)} of {res['flown_20_days']} such days. Hand-written set scores 0 on {res['old_zero_flown_20']} of them.", ""]
    if len(zeroed): L += ["| date | best km | hand-written % | new % |", "|---|---|---|---|"] + [f"| {r.date} | {r.best_km:.0f} | {r.xc_old:.0f} | {r.xc_new:.0f} |" for r in zeroed.itertuples()] + [""]
    L += ["## 2. SECONDARY (report only): time-gated day-ahead, Single Runs (00 UTC runs, 2026-04 onwards)", "",
          f"GFS, ECMWF 0.25, ICON. A model's day counts only if every flying-window hour passes the time gate (profile `{GATE}`: {receta.gate_profile_text(GATE)}); a day with no model left is dropped. Fewer than {MIN_FC_DAYS} test days: \"too few days to score\". Does not decide anything.", ""]
    for lead in sorted(sec_rows):
        r = sec_rows[lead]; st = gate_txt[lead]
        L += [f"### Lead {lead} day{'s' if lead > 1 else ''} ahead", "", f"Days with forecasts {st['days_before']}, after the gate {st['days_after']}; model-days kept: " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in st["models"].items()) + f". Test days with labels: {r['days']}.", ""]
        L += (["| days | new set | hand-written | difference | 95% range |", "|---|---|---|---|---|", fmt_cmp(r), ""] if "new" in r else ["Too few days to score.", ""])
    if same: L += ["### For comparison: the short-lead archive on the same days and the same three models (not time-gated)", "", "| days | new set | hand-written | difference | 95% range |", "|---|---|---|---|---|", fmt_cmp(same), "",
          "Lead 1 and lead 2 use the same days, so they are not independent evidence. This row shows whether the gap to the main test comes from the shorter span of days (April-November 2026, winter/spring) or from the forecast lead.", ""]
    L += ["## 3. SCALE CHECK (report only; build years 2022-2023): forecast vs BARRA-C2 inputs on the same days", "",
          "Forecast = the mean over the models of each model's window value (the `src_forecast_hist` archive); BARRA = the value the limits were fitted on (`days.csv`). *Past limit* / *past zero* = share of days on the bad side of the rule's limit / zero point.", "",
          "| input | unit | days | limit | zero at | median forecast | median BARRA | median (forecast minus BARRA) | past limit: forecast | past limit: BARRA | past zero: forecast | past zero: BARRA |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    L += [f"| {r.input} | {r.unit} | {r.days} | {r.limit:g} | {r.zero_at:g} | {r.median_forecast:.2f} | {r.median_barra:.2f} | {r.median_difference:+.2f} | {100*r.past_limit_forecast:.0f}% | {100*r.past_limit_barra:.0f}% | {100*r.past_zero_forecast:.0f}% | {100*r.past_zero_barra:.0f}% |" for r in sc.itertuples()]
    (FC_OUT / "report.md").write_text("\n".join(L) + "\n"); print("\n".join(L))


# ---------- candidate rules file (rules-v5 test): v3, live v4 and a candidate, all scored by the real rules code ----------
CAND_ROOT = OUT / "forecast_test"
V4_FILE = "rules.yaml"

def new_run_dir(root, tag, date):
    """A fresh folder root/<tag>_<date>; if it exists, _2, _3... is added. Never reuses or overwrites a folder."""
    root.mkdir(parents=True, exist_ok=True); base = f"{re.sub(r'[^A-Za-z0-9._-]', '_', str(tag))}_{date}"; d = root / base; n = 2
    while d.exists(): d = root / f"{base}_{n}"; n += 1
    d.mkdir(); return d

def score_frame_files(df, models, R, files):
    """Like score_forecast_frame (same hourly inputs, same gap filling from the other models, same MIN_HOURS_SCORED), but every rule set is a rules file scored by score_day.
    Returns (per model-day table: date, model, <name>_xc and <name>_f_<rule key> for every rule, per-day table: date, <name> = mean XC % over models, rounded, <name>_f_<rule> = mean factor x 100)."""
    from pgforecast.rules import score_day
    from pgforecast.rules_config import load_rules
    sets = {name: load_rules("bright", file=fn) for name, fn in files.items()}; rows = []
    for date, g in df.groupby("date"):
        hours = sorted(g["time_utc"].unique()); piv = {m: g[g["model"] == m].drop_duplicates("time_utc").set_index("time_utc").reindex(hours) for m in models if (g["model"] == m).any()}
        for m, p in piv.items():
            if p["wind_speed_10m"].notna().sum() < R.min_hours_scored(date): continue
            h = {}
            for v in FC_VARS:
                own = p[v].tolist(); others = [piv[o][v].tolist() for o in piv if o != m]; col = []
                for i, x in enumerate(own):
                    if pd.isna(x):
                        vals = [o[i] for o in others if not pd.isna(o[i])]; x = sum(vals) / len(vals) if vals else None
                    col.append(None if x is None or pd.isna(x) else float(x))
                h[v] = col
            row = dict(date=date, model=m)
            for name, rules in sets.items():
                r = score_day(h, rules, R.launch_height_m); row[name] = r["xc"]
                for x in r["xc_rules"]: row[f"{name}_f_{x['key']}"] = None if x["factor"] is None else 100 * x["factor"]
            if row[next(iter(sets))] is not None and all(row[n] is not None for n in sets): rows.append(row)
    long = pd.DataFrame(rows)
    if long.empty: return long, long
    day = long.drop(columns="model").groupby("date").mean(numeric_only=True).reset_index()
    for n in sets: day[n] = day[n].round()
    return long, day


def compare_pair(day, a, b, truth_col="best_km", n=TEST_BOOT_N):
    """Rank correlation of a and b with best distance, and the 95% range of a minus b (resampled by ISO week, as compare())."""
    from pgforecast import creo
    d, lo, hi = creo.cluster_bootstrap_diff(day["date"].map(week_of).to_numpy(), day[truth_col].to_numpy(float), day[a], day[b], n=n)
    return dict(days=int(len(day)), a=sp(day[a], day[truth_col]), b=sp(day[b], day[truth_col]), diff=float(d), lo=float(lo), hi=float(hi))


def forecast_candidate(cand_file, base_file=V4_FILE):
    """The rules-v5 candidate test, run ONCE: v3 (frozen file), v4 (live rules.yaml) and the candidate scored on exactly the inputs and days of the rules-v4 forecast test:
    hist 2024-2026 (main), Single Runs time-gated lead 1 and lead 2 (secondary). Decision rule (DECISIONS.md, 2026-12-01): lead 1 time-gated, candidate rank correlation higher than v4's AND the whole 95% range above zero."""
    from pgforecast import receta, sourcetables as ST, timegate as TG
    from pgforecast.rules_config import load_rules
    files = {"ref": HANDWRITTEN, "base": base_file, "cand": cand_file}; vers = {k: load_rules("bright", file=f)["version"] for k, f in files.items()}; cand_ver = vers["cand"]
    R = receta.site("bright"); CAND_OUT = OUT_DIR or new_run_dir(CAND_ROOT, cand_ver, dt.date.today().isoformat())
    ST.require_fresh("src_forecast_hist", "src_forecast_single", "src_flight_xcontest", "src_flight_igc")
    lab = label_days(R); lab = lab[lab["date"] >= TEST_FIRST]; lab["best_km"] = lab["best_km"].astype(float)
    tr = lab[lab["band"].isin(BANDS_USED)].dropna(subset=["best_km"]); tr_all = lab[lab["band"].isin(BANDS_USED) | lab["band"].isna()].dropna(subset=["best_km"])
    hist = ST.legacy(ST.forecast_hist("mystic_launch", receta.MODELS_DAILY, FC_VARS, since=TEST_FIRST)); hist = R.window(hist); hist = hist[hist["date"].isin(set(tr_all["date"]))]
    _, day_h = score_frame_files(hist, receta.MODELS_DAILY, R, files); main_df = day_h.merge(tr[["date", "best_km", "band"]], on="date")
    sec = {}; gate_txt = {}
    for lead, raw in sorted(single_run_frames(R, receta.MODELS_SINGLE_RUNS, FC_VARS).items()):
        kept, st = TG.gate_frame(raw, "issue", lead, **TG.profile(GATE)); gate_txt[lead] = st; kept = kept[kept["date"].isin(set(tr["date"]))]
        _, dd = score_frame_files(kept, receta.MODELS_SINGLE_RUNS, R, files); sec[lead] = dd.merge(tr[["date", "best_km", "band"]], on="date")
    sets = {"main": main_df, **{f"lead{k}": v for k, v in sec.items()}}; res = {}
    for k, d in sets.items():
        if len(d) < MIN_FC_DAYS: res[k] = dict(days=len(d)); continue
        res[k] = dict(days=len(d), ref=sp(d["ref"], d["best_km"]), base=sp(d["base"], d["best_km"]), cand=sp(d["cand"], d["best_km"]),
                      cand_base=compare_pair(d, "cand", "base"), cand_ref=compare_pair(d, "cand", "ref"), base_ref=compare_pair(d, "base", "ref"))
    ge20 = {}
    for k, d in sets.items():
        g = d[d["best_km"] >= receta.XC_KM]; row = dict(days_ge20=len(g), base_total_under65=int((g["base"] < 65).sum()), cand_total_under65=int((g["cand"] < 65).sum()))
        for rk in ("direction", "cloud_base", "rain"):
            c5 = g.get(f"cand_f_{rk}"); c4 = g.get(f"base_f_{rk}")
            row[rk] = dict(cand_under65=int((c5 < 65).sum()), also_base_total_ge65=int(((c5 < 65) & (g["base"] >= 65)).sum()), base_rule_under65=None if c4 is None else int((c4 < 65).sum()))
        ge20[k] = row
    d1 = res.get("lead1", {}); dec = d1.get("cand_base"); passed = bool(dec and dec["a"] > dec["b"] and dec["lo"] > 0)
    out = dict(run_on=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), candidate=cand_ver, file=cand_file, base_file=base_file, base=vers["base"], ref_file=HANDWRITTEN, ref=vers["ref"], results=res, ge20=ge20, decision_pass=passed)
    (CAND_OUT / "result.json").write_text(json.dumps(out, indent=1, default=float))
    for k, d in sets.items(): d.to_csv(CAND_OUT / f"days_{k}.csv", index=False)
    write_candidate_report(out, gate_txt, sets, CAND_OUT); print("DECISION:", "PASS" if passed else "FAIL"); return passed


def write_candidate_report(out, gate_txt, sets, out_dir):
    from pgforecast import receta
    f3 = lambda v: f"{v:+.3f}"; res = out["results"]; names = dict(main="MAIN (information only): short-lead archive, 2024-2026, not time-gated", lead1="Time-gated day-ahead, Single Runs, lead 1 day (THE DECIDING TEST)", lead2="Time-gated, Single Runs, lead 2 days (information only)")
    tg = lambda k: f"{out[k]} (`{out[k + '_file'] if k != 'base' else out['base_file']}`)"
    ref, base, cand = out["ref"], out["base"], out["candidate"]
    L = [gate_label(), "", f"Time gate profile `{GATE}`: {receta.gate_profile_text(GATE)}.", "", f"# Rules forecast test: {ref} (reference) vs {base} (baseline) vs {cand} (candidate)", "",
         f"Run {out['run_on']}, once. Reference `sites/bright/{out['ref_file']}` ({ref}), baseline `sites/bright/{out['base_file']}` ({base}), candidate `sites/bright/{out['file']}` ({cand}). Nothing goes live. All three sets are scored with the real rules code (`score_day`) on exactly the inputs and days of the rules-v4 forecast test "
         "(`scripts/rules_build.py forecast`: Receta day labels 2024-2026, complete months, tandems and Bright Open days out, same gap filling, same models, same time gate). Each model is scored over the flying window, then the models are averaged and rounded, as the dashboard does. "
         "Rank correlation = Spearman, XC % against best distance; 95% range from 2000 resamples of whole ISO weeks.", "",
         "**Caveat (leak L3): if the candidate's changes were chosen after the 2024-2026 results were seen, a win on these years is weaker evidence than it looks.**", ""]
    for k in ("main", "lead1", "lead2"):
        if k not in res: continue
        r = res[k]; L += [f"## {names[k]}", ""]
        if k.startswith("lead") and int(k[4:]) in gate_txt: st = gate_txt[int(k[4:])]; L += [f"Days with forecasts {st['days_before']}, after the gate {st['days_after']}.", ""]
        if "ref" not in r: L += [f"Too few days to score ({r['days']}).", ""]; continue
        L += [f"Days: {r['days']}. Rank correlation with best distance: {ref} {r['ref']:.3f}, {base} {r['base']:.3f}, {cand} {r['cand']:.3f}.", "", "| comparison | days | first | second | difference | 95% range |", "|---|---|---|---|---|---|"]
        for lab_, key in ((f"{cand} minus {base}", "cand_base"), (f"{cand} minus {ref}", "cand_ref"), (f"{base} minus {ref}", "base_ref")):
            if out["base_file"] == out["ref_file"] and key != "cand_base": continue      # baseline is the reference file: the other rows repeat it
            c = r[key]; L.append(f"| {lab_} | {c['days']} | {c['a']:.3f} | {c['b']:.3f} | {f3(c['diff'])} | {f3(c['lo'])} to {f3(c['hi'])} |")
        L.append("")
    L += ["## Days with a best flight of 20 km or more pulled under 65% by each new rule (candidate only)", "",
          "Per day: the rule's factor averaged over the models, x100. *also baseline total >= 65* = of those days, how many the baseline scored 65% or more overall (so the new rule alone turned them from Good to not Good). For comparison the last column is how many of the same days the baseline's own rule pulled under 65% (n/a where the baseline has no such rule).", ""]
    for k, g in out["ge20"].items():
        L += [f"**{names[k]}**: {g['days_ge20']} such days; baseline total under 65%: {g['base_total_under65']}; candidate total under 65%: {g['cand_total_under65']}.", "", "| rule | days under 65% | also baseline total >= 65% | baseline's own rule under 65% |", "|---|---|---|---|"]
        for rk, lab_ in (("direction", "direction"), ("cloud_base", "cloud base"), ("rain", "rain")):
            x = g[rk]; L.append(f"| {lab_} | {x['cand_under65']} | {x['also_base_total_ge65']} | {'n/a' if x['base_rule_under65'] is None else x['base_rule_under65']} |")
        L.append("")
    d = res.get("lead1", {}).get("cand_base")
    L += ["## Decision rule (DECISIONS.md, 2026-12-01)", "", f"The candidate ({cand}) replaces the baseline ({base}) as the live XC rules only if, on the time-gated day-ahead forecasts (Single Runs, lead 1 day, the same days as the rules-v4 forecast test), its rank correlation with best distance is higher than the baseline's AND the whole 95% range of the difference (resampled by ISO week) is above zero. Every other result is information only.", "",
          f"**{'PASS' if out['decision_pass'] else 'FAIL'}**" + (f": lead 1, {cand} {d['a']:.3f} vs {base} {d['b']:.3f}, difference {f3(d['diff'])}, 95% range {f3(d['lo'])} to {f3(d['hi'])}." if d else ": lead 1 could not be scored."), ""]
    (out_dir / "report.md").write_text("\n".join(L) + "\n"); print("\n".join(L))


# ---------- seasonal flying window test (TODO 22): live rules, three window arms, run ONCE ----------
WIN_OUT = ROOT / "data" / "flying_window" / "test"
WIN_ARMS = {"a": "fixed 11:00-16:00", "b": "seasonal as configured", "c": "seasonal, summer kept at 11:00-16:00"}

def window_site(R, arm):
    """A copy of Receta's site with another window mode (arm a fixed, b seasonal as configured, c seasonal with summer 11:00-16:00). Receta, sites/bright.yaml and the live job are not touched."""
    import copy
    r = copy.copy(R)
    if arm == "a": r.window_mode = "fixed"; return r
    r.window_mode = "seasonal"; r.window_seasonal = dict(R.window_seasonal)
    if arm == "c": r.window_seasonal["summer"] = tuple(R.flying_window_local)
    return r

def season_of(date):
    from pgforecast.receta import SEASON_OF_MONTH
    return SEASON_OF_MONTH[int(date[5:7])]

def forecast_windows(rules_file="rules.yaml"):
    """The seasonal-window test, run ONCE (decision rule in DECISIONS.md, 2026-12-01 'Seasonal window test'): the live rules scored with window arms a, b, c on the inputs and days of the rules forecast test
    (hist 2024-2026; Single Runs time-gated lead 1 = deciding, lead 2). A day scored in one arm but not another is left out of all three."""
    from pgforecast import receta, sourcetables as ST, timegate as TG
    from pgforecast.rules_config import load_rules
    ver = load_rules("bright", file=rules_file)["version"]; R0 = receta.site("bright"); WIN_OUT.mkdir(parents=True, exist_ok=True)
    ST.require_fresh("src_forecast_hist", "src_forecast_single", "src_flight_xcontest", "src_flight_igc")
    lab = label_days(R0); lab = lab[lab["date"] >= TEST_FIRST]; lab["best_km"] = lab["best_km"].astype(float)
    tr = lab[lab["band"].isin(BANDS_USED)].dropna(subset=["best_km"]); tr_all = lab[lab["band"].isin(BANDS_USED) | lab["band"].isna()].dropna(subset=["best_km"])
    files = {"x": rules_file}; sets = {}; gate_txt = {}; dropped = {}
    hist_raw = ST.legacy(ST.forecast_hist("mystic_launch", receta.MODELS_DAILY, FC_VARS, since=TEST_FIRST))
    def run(key, per_arm, models):
        days = {}
        for arm, df in per_arm.items():
            _, dd = score_frame_files(df, models, window_site(R0, arm), files); days[arm] = dd[["date", "x"]].rename(columns={"x": arm}).merge(tr[["date", "best_km", "band"]], on="date")
        common = set.intersection(*(set(d["date"]) for d in days.values())); dropped[key] = {a: len(d) - len(common) for a, d in days.items()}
        m = days["a"][days["a"]["date"].isin(common)][["date", "best_km", "band", "a"]]
        for arm in ("b", "c"): m = m.merge(days[arm][["date", arm]], on="date")
        m["season"] = m["date"].map(season_of); sets[key] = m.sort_values("date").reset_index(drop=True)
    per = {}
    for arm in WIN_ARMS:
        h = window_site(R0, arm).window(hist_raw); per[arm] = h[h["date"].isin(set(tr_all["date"]))]
    run("main", per, receta.MODELS_DAILY)
    raws = {arm: single_run_frames(window_site(R0, arm), receta.MODELS_SINGLE_RUNS, FC_VARS) for arm in WIN_ARMS}
    for lead in sorted(raws["a"]):
        per = {}; gate_txt[lead] = {}
        for arm in WIN_ARMS:
            kept, st = TG.gate_frame(raws[arm][lead], "issue", lead, **TG.profile(GATE)); gate_txt[lead][arm] = st; per[arm] = kept[kept["date"].isin(set(tr["date"]))]
        run(f"lead{lead}", per, receta.MODELS_SINGLE_RUNS)
    res = {}
    for k, d in sets.items():
        if len(d) < MIN_FC_DAYS: res[k] = dict(days=len(d)); continue
        r = dict(days=len(d), **{a: sp(d[a], d["best_km"]) for a in WIN_ARMS}, b_a=compare_pair(d, "b", "a"), c_a=compare_pair(d, "c", "a"), seasons={})
        for sn, g in d.groupby("season"):
            r["seasons"][sn] = dict(days=len(g), **({a: sp(g[a], g["best_km"]) for a in WIN_ARMS} if len(g) >= 10 else {}))
        res[k] = r
    d1 = res.get("lead1", {}).get("b_a"); passed = bool(d1 and d1["a"] > d1["b"] and d1["lo"] > 0)
    out = dict(run_on=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), rules=ver, results=res, dropped=dropped, decision_pass=passed)
    (WIN_OUT / "result.json").write_text(json.dumps(out, indent=1, default=float))
    for k, d in sets.items(): d.to_csv(WIN_OUT / f"days_{k}.csv", index=False)
    write_window_report(out, gate_txt, sets); print("DECISION:", "PASS" if passed else "FAIL"); return passed

def write_window_report(out, gate_txt, sets):
    f3 = lambda v: f"{v:+.3f}"; res = out["results"]
    names = dict(lead1="Time-gated day-ahead, Single Runs, lead 1 day (THE DECIDING TEST)", lead2="Time-gated, Single Runs, lead 2 days (information only)", main="Short-lead archive (hist), 2024-2026, not time-gated (information only)")
    from pgforecast import receta
    L = [gate_label(), "", f"Time gate profile `{GATE}`: {receta.gate_profile_text(GATE)}.", "", "# Seasonal flying window test (TODO 22)", "",
         f"Run {out['run_on']}, once. Live rules `rules.yaml` (version tag {out['rules']}), scored with `score_day` on the inputs and days of the rules forecast test (`scripts/rules_build.py forecast`: Receta day labels 2024-2026, complete months, tandems and Bright Open days out, same gap filling, same models, same time gate). "
         "Each model is scored over that arm's window, then the models are averaged and rounded. Rank correlation = Spearman, XC % against best distance; 95% range from 2000 resamples of whole ISO weeks. Nothing goes live.", "",
         "Arms: **a** fixed 11:00-16:00; **b** seasonal as configured (summer 10-20, autumn 11-16, winter 12-14, spring 11-17); **c** seasonal with summer kept at 11:00-16:00 (so c differs from a only in winter and spring).", "",
         "**The deciding test (lead 1) has no summer days (Single Runs start April 2026), so a pass covers autumn, winter and spring only. Autumn's window is the same as the fixed window, so autumn days score identically in all arms.**", ""]
    for k in ("lead1", "lead2", "main"):
        if k not in res: continue
        r = res[k]; L += [f"## {names[k]}", ""]
        if k.startswith("lead"):
            g = gate_txt[int(k[4:])]; L += [f"Days with forecasts {g['a']['days_before']}, after the gate {g['a']['days_after']} (fixed arm); after the gate in b {g['b']['days_after']}, in c {g['c']['days_after']}.", ""]
        L += ["Days scored in one arm but not another, left out of all three (dropped per arm): " + ", ".join(f"{a} {n}" for a, n in out["dropped"][k].items()) + ".", ""]
        if "a" not in r: L += [f"Too few days to score ({r['days']}).", ""]; continue
        L += [f"Days: {r['days']}. Rank correlation with best distance: a {r['a']:.3f}, b {r['b']:.3f}, c {r['c']:.3f}.", "", "| comparison | days | first | second | difference | 95% range |", "|---|---|---|---|---|---|"]
        for lab_, key in (("b minus a (seasonal as configured vs fixed)", "b_a"), ("c minus a (summer kept fixed vs fixed)", "c_a")):
            c = r[key]; L.append(f"| {lab_} | {c['days']} | {c['a']:.3f} | {c['b']:.3f} | {f3(c['diff'])} | {f3(c['lo'])} to {f3(c['hi'])} |")
        L += ["", "By season (information only; correlations shown for 10 or more days):", "", "| season | days | a | b | c |", "|---|---|---|---|---|"]
        for sn in ("summer", "autumn", "winter", "spring"):
            g = r["seasons"].get(sn)
            if not g: L.append(f"| {sn} | 0 | | | |"); continue
            L.append(f"| {sn} | {g['days']} | " + " | ".join(f"{g[a]:.3f}" if a in g else "too few" for a in WIN_ARMS) + " |")
        L.append("")
    d = res.get("lead1", {}).get("b_a")
    L += ["## Decision rule (DECISIONS.md, 2026-12-01)", "", "The seasonal windows replace 11:00-16:00 only if, on the time-gated day-ahead forecasts (Single Runs, lead 1, the same days as the rules tests), scored with the live rules, their rank correlation with best distance is higher than the fixed window's AND the whole 95% range of the difference (resampled by ISO week) is above zero. A pass covers autumn, winter and spring only; summer stays at 11:00-16:00 until summer days can be tested (about March 2027). Every other result is information only.", "",
          f"**{'PASS' if out['decision_pass'] else 'FAIL'}**" + (f": lead 1, b {d['a']:.3f} vs a {d['b']:.3f}, difference {f3(d['diff'])}, 95% range {f3(d['lo'])} to {f3(d['hi'])}." if d else ": lead 1 could not be scored."), "", "Nothing was switched live (`flying_window_mode` stays `fixed`).", ""]
    (WIN_OUT / "report.md").write_text("\n".join(L) + "\n"); print("\n".join(L))


def gate_label():
    """The first line of every report with time-gated Single Runs numbers: estimated availability (+ the sensitivity label for a non-original profile)."""
    from pgforecast import receta
    return receta.ESTIMATED_AVAILABILITY_LABEL + ("" if GATE == "original" else " " + receta.SENSITIVITY_LABEL)


def set_options(a):
    """--gate and --out-dir for the forecast modes. --out-dir must not exist (created here); it replaces the default output folder of the chosen mode."""
    global GATE, OUT_DIR, FC_OUT, WIN_OUT
    from pgforecast import receta
    if "--gate" in a:
        GATE = a[a.index("--gate") + 1]
        if GATE not in receta.GATE_PROFILES: sys.exit(f"--gate must be one of {sorted(receta.GATE_PROFILES)}")
    if "--out-dir" in a:
        OUT_DIR = Path(a[a.index("--out-dir") + 1]).resolve(); OUT_DIR.mkdir(parents=True, exist_ok=False); FC_OUT = WIN_OUT = OUT_DIR
    elif GATE != "original": sys.exit("--gate other than original needs --out-dir (a new folder), so no saved benchmark is overwritten")


if __name__ == "__main__":
    a = sys.argv[1:]; stage = a[0] if a else ""
    if stage == "forecast": set_options(a)
    if stage == "days": make_days()
    elif stage == "build": build()
    elif stage == "test": test(force="--force" in a)
    elif stage == "forecast" and "--windows" in a: forecast_windows(a[a.index("--rules") + 1] if "--rules" in a else "rules.yaml")
    elif stage == "forecast": forecast_candidate(a[a.index("--rules") + 1], a[a.index("--baseline") + 1] if "--baseline" in a else V4_FILE) if "--rules" in a else forecast()
    else: sys.exit(__doc__)
