"""Collection-only mode: replace the dashboard with a "forecasting suspended" notice (docs/index.html and docs/forecast.json), and publish the app files (pwa/ -> docs/).
No scores are written or kept: forecast.json gets an empty `days` list, so nothing old can be read as current. The time of the last real forecast is kept for the notice.
Writes to docs/ (the GitHub job), data/local_out/docs/ on the laptop, or $PGFORECAST_OUT/docs for tests. Safe to re-run.
Usage: python scripts/write_suspended_page.py [site_id]"""
import datetime as dt, json, os, shutil, sys, yaml
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT if os.environ.get("GITHUB_ACTIONS") else ROOT / "data" / "local_out"
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import receta, suspended

def main(site="bright", now=None):
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text()); R = receta.site(site)
    now = now or dt.datetime.now(dt.UTC); local_now = now.astimezone(ZoneInfo(R.timezone))
    docs = OUT / "docs"; docs.mkdir(parents=True, exist_ok=True)
    last, since = None, None
    fj = docs / "forecast.json"
    if fj.exists():
        try:
            old = json.loads(fj.read_text())
            if old.get("suspended"): last, since = old.get("last_forecast_local"), old.get("suspended_since")      # already suspended: keep the first values
            else: last = old.get("updated_local")                                                                   # a real forecast: remember when it was made
        except (OSError, ValueError): pass
    since = since or local_now.strftime("%a %d %b %Y")
    (docs / "forecast.json").write_text(json.dumps(dict(suspended=True, message=suspended.MESSAGE, suspended_since=since, last_forecast_local=last, updated_local=local_now.strftime("%a %d %b %Y %H:%M %Z"), days=[]), indent=1))
    (docs / "index.html").write_text(suspended.page(cfg, now, local_now, last, since))
    shutil.copytree(ROOT / "pwa", docs, dirs_exist_ok=True)         # manifest, service worker and icons, as the forecasting job does
    print(f"suspended page written to {docs} (last real forecast: {last or 'unknown'})")
    return 0

if __name__ == "__main__":
    sys.exit(main(next((a for a in sys.argv[1:] if not a.startswith("-")), "bright")))
