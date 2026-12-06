"""Collection-integrity Stage 2, LOCAL ONLY: align, classify and monitor Stage 1/2 raw archive files (src/pgforecast/rawalign.py, covmonitor.py). No network; the raw archives are only read.
Reads <out>/stage1/raw_archive_v1/*.json.gz. Writes, under <out>/stage2/ (git-ignored, local):
  assessments/<archive stem>.assessment.json   one per archive; carries the source file name and SHA-256, assessment_version and coverage_register_version; no wall-clock time, so
                                               re-running on the same archive writes identical bytes
  monitoring/state.json                        the evidence store (keyed by archive: replaying never duplicates evidence)
Prints per-model classes, any coverage-change flags (runs of >= --threshold days, default 7) and what is still being watched. It changes no expectation and no input.
Usage: python scripts/assess_stage2.py [--threshold N] [--no-monitor] [archive file ...]"""
import hashlib, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import covmonitor, rawalign, rawarchive

def main(files=None, base=None, threshold=covmonitor.DEFAULT_THRESHOLD_DAYS, monitor=True):
    base = Path(base) if base else Path(os.environ["PGFORECAST_OUT"]) if os.environ.get("PGFORECAST_OUT") else ROOT / "data" / "local_out"
    out = rawarchive.check_resolved(base / "stage2" / "assessments", ROOT); sp = rawarchive.check_resolved(base / "stage2" / "monitoring", ROOT) / "state.json"
    files = [Path(f) for f in (files or sorted((base / "stage1" / "raw_archive_v1").glob("*.json.gz")))]
    out.mkdir(parents=True, exist_ok=True); state = covmonitor.read_state(sp); changed = False
    for f in files:
        src = {"file": f.name, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        res, _ = rawalign.assess_record(rawarchive.read_record(f), source=src)
        (out / (f.name.removesuffix(".json.gz") + ".assessment.json")).write_text(json.dumps(res, indent=1, sort_keys=True))
        for m, x in res["models"].items():
            print(f.name, m, x["class"], {p: pa["class"] for p, pa in x["points"].items()}, "warnings:", x["warnings"])
        if monitor and res["coverage"] and res["coverage"].get("first_local_day"): changed |= covmonitor.add(state, covmonitor.observe(res))
    if monitor:
        covmonitor.write_state(sp, state); r = covmonitor.review(state, threshold)
        print(f"monitoring: {len(state['archives'])} archive(s) of evidence; threshold {threshold} days; {len(r['flags'])} flag(s) for manual review; {len(r['watching'])} deviation(s) being watched")
        for x in r["flags"]: print("  FLAG", x)
        for x in r["watching"]: print("  watching", x)
    return 0 if files else 1

if __name__ == "__main__":
    a = sys.argv[1:]; th = int(a[a.index("--threshold") + 1]) if "--threshold" in a else covmonitor.DEFAULT_THRESHOLD_DAYS
    rest = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--threshold")]
    sys.exit(main(rest or None, threshold=th, monitor="--no-monitor" not in a))
