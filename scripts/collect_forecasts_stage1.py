"""Collection-integrity Stage 1, LOCAL DEVELOPMENT ONLY: fetch each model separately in UTC and archive every ORIGINAL response with its metadata and timestamps
(src/pgforecast/rawarchive.py; schema in its docstring and design/data_foundation.md A5). Not used by the daily job or GitHub Actions (it refuses to run there).
Writes <out>/stage1/raw_archive_v1/<archive time>.json.gz, where <out> = $PGFORECAST_OUT or data/local_out. Never writes the operational archive folders.
It makes LIVE requests to Open-Meteo, so it only does so with --live; no live run is authorised yet (the tests inject simulated responses).
Usage: python scripts/collect_forecasts_stage1.py [site_id] --live"""
import datetime as dt, os, sys, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import requests, time
from pgforecast import rawarchive, receta

def main(site="bright", get=None, sleep=None, clock=None, base=None, live=False):
    if get is None and not live: print("no live requests without --live (none are authorised yet); nothing done"); return 2
    base = Path(base) if base else Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT / "data" / "local_out"
    out = rawarchive.safe_out_dir(base, ROOT)                      # raises before any request is made
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text())
    keys = list(cfg["points"]); latest, rows = rawarchive.read_model_runs(base / "model_runs")
    rec = rawarchive.build_record(site, cfg["points"], keys, receta.MODELS_DAILY, get or requests.get, sleep or time.sleep,
                                  clock or (lambda: dt.datetime.now(dt.UTC)), latest, rows, receta.site(site).timezone, schema_version=rawarchive.CURRENT_SCHEMA_VERSION)
    path = rawarchive.write_record(out, rec)
    summary = {m: r["outcome"] for m, r in rec["models"].items()}
    if path is None: print("an archive file for this instant already exists; not overwritten"); return 1
    print(f"archived {path.name}: {summary}")
    return 0 if any(v != "no_response" for v in summary.values()) else 1

if __name__ == "__main__":
    sys.exit(main(next((a for a in sys.argv[1:] if not a.startswith("-")), "bright"), live="--live" in sys.argv))
