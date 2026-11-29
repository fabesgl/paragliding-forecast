"""Build / update the time-stamped source tables in data/source_tables.sqlite (local, git-ignored) from the original files. Incremental and safe to rerun:
a source whose original has not changed since the last build is skipped; a changed one only copies what is new. The collectors keep writing to the originals; run this after they have.
Raw stays raw (no daily aggregation, no window filtering, no scores). See SPEC.md section 1.4.
Usage: python scripts/build_source_tables.py [--only forecast_db archive single obs_bom obs_ffwx xcontest igc barra] [--rebuild] [--verify] [--root DIR]
  --verify   only report rows, date ranges and the checks (no build).   --rebuild   throw the chosen tables away and copy them again.   --root   another project folder (scratch copies)."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import sourcetables as ST

args = sys.argv[1:]
root = Path(args[args.index("--root") + 1]) if "--root" in args else ROOT
groups = [g for g, *_ in ST.BUILDERS]; only = []
if "--only" in args:
    for a in args[args.index("--only") + 1:]:
        if a.startswith("--"): break
        only.append(a)
    bad = [a for a in only if a not in groups and a not in ST.TIERS]
    if bad: sys.exit(f"unknown source(s) {bad}; choose from {groups}")


def report():
    print("\nSource tables:")
    print(f"{'table':30} {'tier':9} {'rows':>10}  valid_time_utc range{'':14} null bad dup  issue: null / after valid")
    try: res = ST.verify(root); failed = None
    except ST.IssueAfterValidError as e: res = e.report; failed = e
    for t, r in res.items():
        iss = f"{r['issue_null']:>9,} / {r['issue_after_valid']}" if "issue_null" in r else "       n/a"
        print(f"{t:30} {r['tier']:9} {r['rows']:>10,}  {str(r['valid_min'])[:16]} .. {str(r['valid_max'])[:16]}  {r['null_valid']:>3} {r['bad_format']:>3} {r['duplicates']:>3}  {iss}")
        for v in r.get("issue_violations", []): print("    issue after valid:", v)
    if failed: sys.exit(f"FAILED: {failed}")


if "--verify" not in args:
    print("Building source tables ...")
    problems = ST.build(root, only or None, rebuild="--rebuild" in args)
    failed = {g: res for g, res in problems.items() if res}
    if failed:
        print(f"\nBUILD FAILED. {sum(map(len, failed.values()))} problem(s); the affected tables are marked not built, so readers stop until this is fixed and the build is run again:")
        for g, res in failed.items():
            for item in res: print(f"  [{g}]: {item}")
        sys.exit(1)
report()
