"""Print the daily job's operating mode and (in GitHub Actions) write it to the step outputs.
Modes: forecasting (the full job) or collection_only (raw data collection only). See src/pgforecast/opmode.py for where it is set.
Usage: python scripts/operating_mode.py [site_id]      Never fails: if it cannot read the site file it reports collection_only."""
import os, sys, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import opmode

site = next((a for a in sys.argv[1:] if not a.startswith("-")), "bright")
try:
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text()) or {}
    mode, why = opmode.resolve(cfg, os.environ.get("OPERATING_MODE"))
except Exception as e:                                   # an unreadable site file must never switch forecasting on
    mode, why = opmode.COLLECTION_ONLY, f"could not read sites/{site}.yaml ({type(e).__name__}); staying in collection_only"
print(f"operating mode: {mode} ({why})")
out = os.environ.get("GITHUB_OUTPUT")
if out:
    with open(out, "a") as f: f.write(f"mode={mode}\nforecasting={'true' if mode == opmode.FORECASTING else 'false'}\n")
