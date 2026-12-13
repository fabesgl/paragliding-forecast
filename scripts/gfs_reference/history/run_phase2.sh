#!/bin/bash
# waits for the running recent collection + converter to finish, then fetches 2026-12-08 and the 19 historical days
cd "$(dirname "$0")/.." || exit 1
while pgrep -f "tools/fetch_gfs_ref.py" >/dev/null || pgrep -f "tools/convert_watch.sh" >/dev/null; do sleep 60; done
python3 -I tools/fetch_gfs_ref.py . --days 2026-12-08,2025-12-25,2026-02-20,2026-01-25,2026-01-19,2025-12-21,2026-07-14,2026-07-04,2026-07-24,2026-06-09,2026-05-19,2026-04-08,2026-04-12,2026-03-09,2026-03-27,2025-11-09,2025-11-07,2025-11-23,2025-11-21,2025-10-26 >> run_C.log 2>&1
tools/convert_all.sh >> netcdf/convert_watch.log 2>&1
echo "PHASE2 DONE $(date -u +%FT%TZ)" >> run_C.log
