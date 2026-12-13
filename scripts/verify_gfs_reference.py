#!/usr/bin/env python3
"""Verify the NOAA GFS reference collection against its request specification, its provider indexes, its manifest and its converted NetCDF (TODO 45).

usage: python scripts/verify_gfs_reference.py [--root DIR] [--cycle YYYYMMDD/CC ...] [--no-netcdf] [--no-hash] [--json]
  --root      the collection folder (default data/raw/gfs_reference, relative to the repository)
  --cycle     PARTIAL verification of only these cycles (repeatable); default: FULL verification of the approved collection (gfsref.APPROVED_CYCLES,
              144 cycles: 19 historical + 17 recent days, independent of the manifest; a missing, incomplete or unexpected cycle is a finding)
  --no-netcdf skip the NetCDF checks (GRIB2 and manifest only; the report then says NetCDF NOT verified)
  --no-hash   skip SHA-256 (structure and identity only; the report then says NOT checksum-verified)
A partial run, --no-netcdf or --no-hash never verifies the collection: the result says which checks were not done and the full collection is reported as
NOT verified (review round 2 finding H).
Read-only: nothing is written, nothing is downloaded. Exact numerical equality of the NetCDF values needs ecCodes and is checked separately by
scripts/gfs_reference/verify_cycle.py with the collection's own interpreter (requirements-gfs.txt).
Exit 0 = the FULL approved collection verified (every check: checksums and NetCDF, no finding); 3 = no finding, but NOT a full verification (--cycle
selection, --no-netcdf or --no-hash);
1 = findings; 2 = usage error.
Project .venv (netCDF4 for the NetCDF checks; the GRIB2 checks are pure Python). Design: design/data_foundation.md H1.
"""
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import gfsref  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(ROOT / "data/raw/gfs_reference"))
    ap.add_argument("--cycle", action="append", default=None)
    ap.add_argument("--no-netcdf", action="store_true"); ap.add_argument("--no-hash", action="store_true"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not Path(a.root, "manifest.jsonl").is_file():
        print(f"USAGE ERROR: {a.root} has no manifest.jsonl", file=sys.stderr); return 2
    for c in a.cycle or []:
        if len(c) != 11 or c[8] != "/" or not c[:8].isdigit() or c[9:] not in gfsref.CYCLES:
            print(f"USAGE ERROR: cycle {c!r} is not YYYYMMDD/CC", file=sys.stderr); return 2
    t0 = time.monotonic()
    rep = gfsref.verify_dataset(a.root, cycles=a.cycle, netcdf=not a.no_netcdf, full_hash=not a.no_hash)
    rep["selection"] = (f"FULL: approved collection, {rep['coverage']['expected_cycles']} cycles" if rep["scope"] == "full"
                        else f"PARTIAL: {rep['cycles']} selected cycle(s); the full collection is NOT verified by this run")
    if a.json:
        print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    else:
        print(f"GFS reference verification ({rep['selection']}; checksums: {rep['checksum_level']}; level: {rep['verification_level']})")
        print(f"cycles {rep['cycles']}, files {rep['files']}, GRIB2 messages {rep['messages']} ({rep['statistical_messages']} statistical, {rep['messages_with_bitmap']} with bitmap), "
              f"NetCDF files checked {rep['netcdf_files_checked']}")
        for f in rep["findings"]:
            print(f"FINDING {f['code']} {f['where']}: {f['detail']}")
        print("finding counts:", rep["finding_counts"] or "none")
        cov = rep["coverage"]
        print(f"coverage: expected {cov['expected_cycles']} cycles ({cov['expected_source']}), manifest {cov['manifest_cycles']}, "
              f"missing {len(cov['missing_expected'])}, unexpected {len(cov['unexpected'])}; historical_days.txt: {cov['historical_days_record']}")
        limits = (["PARTIAL selection only"] if rep["scope"] == "partial" else []) + [f"{c} NOT verified" for c in rep["checks_skipped"]]
        print("RESULT:", ("PASS" if rep["full_collection_verified"] else f"PASS ({'; '.join(limits)}; full collection NOT verified)") if rep["passed"] else "FAIL")
    print(f"elapsed {time.monotonic() - t0:.1f} s", file=sys.stderr)
    return (0 if rep["full_collection_verified"] else 3) if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
