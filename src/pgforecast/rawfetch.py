"""Raw forecast collection, with no scoring, corrections, fronts, Creo or dashboard in it. Used by scripts/collect_forecasts.py (collection-only mode).

The request (models, variables, points, 7 days, local-time hours) and the archive file format are the same as scripts/daily_forecast.py, which keeps its
own copy untouched so the forecasting implementation stays as it was; tests/test_rawfetch.py fails if the two variable lists, URL or request settings drift apart.
Archive file = forecast_archive/<UTC fetch time>.json.gz: fetched_utc, model_runs, models_ok, models_failed, fronts, points, response (one entry per point,
all models merged). In collection-only mode `fronts` is always [] (fronts are a derived forecast product, not raw data)."""
import gzip, json, os, time
from pathlib import Path

import requests

URL = "https://api.open-meteo.com/v1/forecast"
VARS = ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "wind_speed_850hPa", "wind_direction_850hPa",
        "wind_speed_900hPa", "wind_direction_900hPa", "wind_speed_800hPa", "wind_direction_800hPa", "wind_speed_700hPa", "wind_direction_700hPa", "temperature_2m", "dew_point_2m", "temperature_850hPa", "temperature_700hPa",
        "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high", "cape", "lifted_index", "convective_inhibition",
        "boundary_layer_height", "shortwave_radiation", "precipitation", "pressure_msl"]
LEVELS = [("~1,000 m", 900), ("~1,500 m", 850), ("~2,000 m", 800), ("~3,000 m", 700)]
LEVEL_VARS = [f"{a}_{l}hPa" for _, l in LEVELS for a in ("wind_speed", "wind_direction", "geopotential_height")]
HOURLY = ",".join(VARS + [v for v in LEVEL_VARS if v not in VARS])


def has_values(res):
    """True if any point has at least one non-null value. A model that answers HTTP 200 with every field null counts as failed."""
    return any(v is not None for p in res for k, vals in p["hourly"].items() if k != "time" for v in vals)


def fetch_model(m, pts, keys, timezone, get=requests.get, sleep=time.sleep):
    """One model's forecast for all points, every variable renamed <name>_<model>. None if it still fails after 4 tries (never raises)."""
    for attempt in range(4):
        try:
            r = get(URL, timeout=60, params=dict(
                latitude=",".join(str(pts[k]["lat"]) for k in keys), longitude=",".join(str(pts[k]["lon"]) for k in keys),
                hourly=HOURLY, models=m, forecast_days=7, timezone=timezone, wind_speed_unit="kmh"))
            if r.status_code == 200:
                res = r.json(); res = res if isinstance(res, list) else [res]
                for p in res: p["hourly"] = {(k if k == "time" or k.endswith(f"_{m}") else f"{k}_{m}"): v for k, v in p["hourly"].items()}
                if not has_values(res): print(f"Open-Meteo {m}: HTTP 200 but every value is null - treated as failed"); return None
                return res
            print(f"Open-Meteo {m}: HTTP", r.status_code, r.text[:100])
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            print(f"Open-Meteo {m}: error", type(e).__name__)
        if attempt < 3: sleep(10 * (attempt + 1))
    return None


def merge(got, models, keys):
    """got = {model: response or None} -> (raw, ok_models, failed_models); raw has one entry per point with every working model merged."""
    ok = [m for m in models if got.get(m)]; failed = [m for m in models if not got.get(m)]
    if not ok: return None, ok, failed
    raw = [dict(got[ok[0]][i], hourly={"time": got[ok[0]][i]["hourly"]["time"]}) for i in range(len(keys))]
    for m in ok:
        for i in range(len(keys)): raw[i]["hourly"].update({k: v for k, v in got[m][i]["hourly"].items() if k != "time"})
    return raw, ok, failed


def write_archive(arch_dir, now, runs, ok, failed, keys, raw):
    """Writes the raw archive file atomically; never overwrites an existing file. Returns the path, or None if that minute's file already exists."""
    arch_dir = Path(arch_dir); arch_dir.mkdir(parents=True, exist_ok=True)
    path = arch_dir / f"{now:%Y-%m-%dT%H%MZ}.json.gz"
    if path.exists(): return None
    tmp = path.with_name(path.name + ".part")
    with gzip.open(tmp, "wt") as f:
        json.dump({"fetched_utc": now.isoformat(), "model_runs": runs, "models_ok": ok, "models_failed": failed, "fronts": [], "points": keys, "response": raw}, f, separators=(",", ":"))
    os.replace(tmp, path)
    return path
