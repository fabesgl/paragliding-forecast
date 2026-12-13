#!/bin/bash
# approved 2026-12-09: the 19 historical comparison days from run_phase2.sh, two fetchers, then convert+verify, then compare
cd "$(dirname "$0")/.." || exit 1
python3 -I tools/fetch_gfs_ref.py . --days 2025-12-25,2026-02-20,2026-01-25,2026-01-19,2025-12-21,2026-07-14,2026-07-04,2026-07-24,2026-06-09,2026-05-19 >> run_H1.log 2>&1 &
python3 -I tools/fetch_gfs_ref.py . --days 2026-04-08,2026-04-12,2026-03-09,2026-03-27,2025-11-09,2025-11-07,2025-11-23,2025-11-21,2025-10-26 >> run_H2.log 2>&1 &
wait
tools/convert_all.sh >> netcdf/convert_watch.log 2>&1
echo "HIST FETCH+CONVERT DONE $(date -u +%FT%TZ)" >> run_H1.log
