#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
while pgrep -f "tools/fetch_gfs_ref.py" >/dev/null; do tools/convert_all.sh >> netcdf/convert_watch.log 2>&1; sleep 600; done
tools/convert_all.sh >> netcdf/convert_watch.log 2>&1
echo "WATCH DONE $(date -u +%FT%TZ)" >> netcdf/convert_watch.log
