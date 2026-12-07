"""Collection-integrity local raw collector (Stage 1 request and records, Stage 2 location IDs, Stage 3 storage), LOCAL DEVELOPMENT ONLY: fetch each model separately in UTC and
archive every ORIGINAL response with its metadata and timestamps (src/pgforecast/rawarchive.py), stored by src/pgforecast/archivestore.py (Stage 3, 2026-12-07: uuid4 id,
journal of every attempt, SHA-256 checksums, read-back verification, atomic non-overwriting publication, interruption recovery). Not used by the daily job or GitHub Actions
(it refuses to run there). Never writes the operational archive folders.
Writes <out>/stage3/raw_archive_v3/<created>_<uuid>.json.gz + .sha256 (schema version 3), where <out> = $PGFORECAST_OUT or data/local_out. Version 1/2 files already in
<out>/stage1/raw_archive_v1/ are left as they are (read-only from now on).
Order: (1) recover interrupted earlier collections (never requests anything; a locked journal = a running collection, skipped; recovery problems are reported and do not stop
(2)); (2) one new collection under a new id. It makes LIVE requests to Open-Meteo only with --live (the tests inject simulated responses).
Exit status (corrected 2026-12-07, verification finding C): three layers are reported separately: the HTTP responses, the archive (stored and verified), and the weather
data (the unchanged Stage 2 class of each model in the verified archive: complete / partial / failed). 0 archive published and verified, collection complete, every model's weather
complete; 3 published and verified, but at least one model's weather is partial or failed (including an unreadable or all-null HTTP 200 response) or a model failed in processing,
while at least one model is usable (listed); 1 published and verified, no model gave usable weather (no response, or only unusable responses); 4 STORAGE FAILURE: no verified
archive was published (the journal is kept for recovery; if the journal itself could not be created no request was made); 2 no --live.
Usage: python scripts/collect_forecasts_stage1.py [site_id] --live      Recovery only: python scripts/collect_forecasts_stage1.py --recover-only"""
import datetime as dt, os, sys, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import requests, time
from pgforecast import archivestore, rawalign, rawarchive, receta


def run_recovery(dirs, clock, fault=None, writer=None):
    try: res = archivestore.recover(dirs, clock, fault, writer)
    except Exception as e:
        print(f"recovery could not run: {type(e).__name__}: {str(e)[:200]} (continuing)"); return False
    for r in res: print("recovery:", {k: v for k, v in r.items() if k in ("journal", "action", "path", "collection_status", "error_type", "error")})
    return not any(r["action"].startswith(("FAILED", "ISOLATED")) for r in res)


def main(site="bright", get=None, sleep=None, clock=None, base=None, live=False, recover_only=False, fault=None, writer=None):
    if get is None and not live and not recover_only: print("no live requests without --live; nothing done"); return 2
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    base = Path(base) if base else Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT / "data" / "local_out"
    try: dirs = archivestore.stage3_dirs(base, ROOT)                   # ValueError (unsafe folder) propagates; raised before any request
    except (OSError, archivestore.StorageError) as e:
        print(f"STORAGE FAILURE: the Stage 3 folders cannot be used ({type(e).__name__}: {e}); no request was made"); return 4
    ok = run_recovery(dirs, clock, fault, writer)
    if recover_only: return 0 if ok else 5
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text())
    keys = list(cfg["points"]); latest, rows = rawarchive.read_model_runs(base / "model_runs")
    try:
        res = archivestore.collect(dirs, site, cfg["points"], keys, receta.MODELS_DAILY, get or requests.get, sleep or time.sleep, clock, latest, rows,
                                   receta.site(site).timezone, fault, writer)
    except (OSError, archivestore.IntegrityError) as e:
        print(f"STORAGE FAILURE: the collection journal could not be created ({type(e).__name__}, errno {getattr(e, 'errno', None)}); no request was made"); return 4
    for f in res["failures"]: print(f"COLLECTION FAILURE {f['model']}: {f['stage']} {f['error_type']} at {f['failure_utc']}")
    for f in res["storage_failures"]: print(f"STORAGE PROBLEM {f['stage']} {f['file']}: {f['error_type']} errno {f['errno']}")
    if res["status"] != "published":
        print(f"STORAGE FAILURE: collection {res['archive_id']} was NOT published ({res['error_type']}, errno {res['errno']}); responses received: {res['outcomes']}; "
              f"journal kept for recovery: {res['journal']}"); return 4
    print(f"archived {res['path'].name}: archive stored and verified; collection procedure {res['collection_status']}")
    print(f"  HTTP responses: {res['outcomes']}")
    weather = weather_classes(res["path"])                                         # correction C: usable weather judged by the unchanged Stage 2 classification
    print(f"  weather (Stage 2 classes): " + ", ".join(f"{m} weather {c}" for m, c in weather.items()))
    usable = [m for m, c in weather.items() if c in ("complete", "partial")]
    if not usable: return 1
    full = all(c == "complete" for c in weather.values()) and not res["failures"] and res["collection_status"] == "complete"
    return 0 if full else 3


def weather_classes(path):
    """{model: complete | partial | failed} from the Stage 2 assessment of the published, re-verified archive (existing methodology, no new thresholds). A model whose
    assessment cannot be made is 'failed' (never reported as usable)."""
    try:
        rec = archivestore.read_verified(path)
        res, _ = rawalign.assess_record(rec, source={"file": path.name, "stage3_verified": True})
        return {m: x["class"] for m, x in res["models"].items()}
    except Exception as e:
        print(f"  weather assessment could not be made ({type(e).__name__}); every model counted as failed")
        return {m: "failed" for m in archivestore.read_verified(path)["models"]} if path.exists() else {}

if __name__ == "__main__":
    sys.exit(main(next((a for a in sys.argv[1:] if not a.startswith("-")), "bright"), live="--live" in sys.argv, recover_only="--recover-only" in sys.argv))
