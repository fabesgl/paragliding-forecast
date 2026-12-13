#!/bin/bash
# convert + verify every cycle that is complete in the manifest and not yet converted/verified (idempotent)
#
# Version control and corrections (historical integrity Stage 5, TODO 45, 2026-12-12). The original (data/raw/gfs_reference/tools/convert_all.sh, SHA-256 72aa2b53...,
# unchanged) found its data folder as "$(dirname "$0")/.." and wrote its cycle list to /tmp. This tracked copy lives in scripts/gfs_reference/, so:
#   1. the data folder is an explicit argument (usage: scripts/gfs_reference/convert_all.sh DATA_ROOT, e.g. data/raw/gfs_reference); the tools are taken from
#      this script's own folder and the interpreter from DATA_ROOT/venv;
#   2. the cycle list is a temporary file inside DATA_ROOT, removed on exit (exports stay inside the project);
#   3. convert_cycle.py now refuses to replace an existing NetCDF: a cycle whose NetCDF exists but never verified is reported, not reconverted.
# Selection, order, logs (netcdf/convert.jsonl, netcdf/verify.jsonl) and the commands are otherwise as before. Not run in TODO 45 (no new conversion needed).
set -u
ROOT=$(cd "${1:?usage: convert_all.sh DATA_ROOT}" && pwd) || exit 1
TOOLS=$(cd "$(dirname "$0")" && pwd)
cd "$ROOT" || exit 1
LIST=$(mktemp "$ROOT/.complete_cycles.XXXXXX") || exit 1
trap 'rm -f "$LIST"' EXIT
python3 -I - <<'PY' > "$LIST"
import json,collections
c=collections.Counter()
for l in open("manifest.jsonl"):
    r=json.loads(l)
    if r["status"]=="ok": c[r["key"].rsplit("/",1)[0]]+=1
for k,v in sorted(c.items()):
    if v==8: print(k.replace("/"," "))
PY
while read day cyc; do
  nc=netcdf/gfs.$day/gfs.t${cyc}z.regional.nc
  if [ -f "$nc" ] && grep -q "\"cycle\": \"$day/$cyc\".*\"failures\": 0" netcdf/verify.jsonl 2>/dev/null; then continue; fi
  if [ -e "$nc" ]; then echo "NOT RECONVERTED $day/$cyc: $nc exists without a passing verification; decide by hand"; continue; fi
  nice -n 10 venv/bin/python -I "$TOOLS/convert_cycle.py" . $day $cyc >> netcdf/convert.jsonl || { echo "CONVERT FAIL $day/$cyc"; continue; }
  nice -n 10 venv/bin/python -I "$TOOLS/verify_cycle.py" . $day $cyc | tee -a netcdf/verify.jsonl
done < "$LIST"
