#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
python3 -I tools/fetch_gfs_ref.py . --days 2026-11-22,2026-11-23 >> run_A.log 2>&1
tools/convert_all.sh >> netcdf/convert_watch.log 2>&1
tools/run_phase2.sh
