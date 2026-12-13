#!/bin/bash
# approved 2026-12-09: wait for the running conversion, fetch 2026-12-08 only, convert + verify. No historical days.
cd "$(dirname "$0")/.." || exit 1
while pgrep -f "tools/convert_all.sh" >/dev/null; do sleep 20; done
python3 -I tools/fetch_gfs_ref.py . --days 2026-12-08 >> run_D.log 2>&1
tools/convert_all.sh >> netcdf/convert_watch.log 2>&1
echo "RECENT DONE $(date -u +%FT%TZ)" >> run_D.log
