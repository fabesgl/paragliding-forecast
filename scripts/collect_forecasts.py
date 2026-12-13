"""Collection-only mode: fetch every model's forecast for every point and archive the RAW response. Nothing else: no scoring, bias corrections, fronts,
Creo, prediction logs or dashboard, so a failure anywhere else can never stop the archive. Same request and file format as scripts/daily_forecast.py (src/pgforecast/rawfetch.py).
Writes forecast_archive/<UTC time>.json.gz (the GitHub job; local runs go to data/local_out/, or to $PGFORECAST_OUT if set, which the tests use).
Exit code 0 = archive written (a model that fails is listed in models_failed, as in the full job); 1 = nothing archived (every model failed, or the file could not be written).
Usage: python scripts/collect_forecasts.py [site_id]"""
import datetime as dt, json, os, sys, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT if os.environ.get("GITHUB_ACTIONS") else ROOT / "data" / "local_out"
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import rawfetch, receta

def main(site="bright", get=None, sleep=None, now=None):
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text()); R = receta.site(site)
    keys = list(cfg["points"]); pts = cfg["points"]; models = receta.MODELS_DAILY
    now = now or dt.datetime.now(dt.UTC)
    kw = {k: v for k, v in (("get", get), ("sleep", sleep)) if v is not None}
    got = {m: rawfetch.fetch_model(m, pts, keys, R.timezone, **kw) for m in models}
    raw, ok, failed = rawfetch.merge(got, models, keys)
    if raw is None: print("Open-Meteo unavailable after retries: every model failed; nothing archived"); return 1
    if failed: print("MODELS UNAVAILABLE this update:", failed, "- archiving", ok)
    mr = OUT / "model_runs" / "latest.json"
    try: runs = json.loads(mr.read_text()) if mr.exists() else {}      # which run each forecast comes from (written by wait_for_models.py)
    except (OSError, ValueError): runs = {}
    if os.environ.get("MODEL_RUNS_UNKNOWN") == "true": runs = {}      # the workflow's wait step failed: latest.json is from an earlier run, so no run information is recorded (unknown, not guessed)
    path = rawfetch.write_archive(OUT / "forecast_archive", now, runs, ok, failed, keys, raw)
    if path is None: print("an archive file for this minute already exists; not overwritten"); return 0
    n = {m: sum(v is not None for p in got[m] for k, vals in p["hourly"].items() if k != "time" for v in vals) for m in ok}
    print(f"archived {path.name}: {len(keys)} points, models ok {ok}, failed {failed}, non-empty values per model {n}")
    return 0

if __name__ == "__main__":
    sys.exit(main(next((a for a in sys.argv[1:] if not a.startswith("-")), "bright")))
