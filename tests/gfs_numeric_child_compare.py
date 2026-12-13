"""Compare two converted GFS NetCDF files variable by variable: dimensions, dtype, every stored integer code, and every attribute except the conversion's own
time stamp and software record (created_utc, eccodes, netCDF4, conversion). usage: python -I gfs_numeric_child_compare.py A.nc B.nc -> JSON; exit 0 if equal."""
import json, sys
import numpy as np, netCDF4

IGNORED_GLOBAL = {"created_utc", "eccodes", "netCDF4", "conversion"}
a, b = netCDF4.Dataset(sys.argv[1]), netCDF4.Dataset(sys.argv[2])
a.set_auto_maskandscale(False); b.set_auto_maskandscale(False)
diff = []
ga = {k: a.getncattr(k) for k in a.ncattrs() if k not in IGNORED_GLOBAL}; gb = {k: b.getncattr(k) for k in b.ncattrs() if k not in IGNORED_GLOBAL}
if ga != gb: diff.append(["global", sorted(k for k in set(ga) | set(gb) if ga.get(k) != gb.get(k))])
if set(a.variables) != set(b.variables): diff.append(["variable names", sorted(set(a.variables) ^ set(b.variables))[:5]])
for v in sorted(set(a.variables) & set(b.variables)):
    va, vb = a[v], b[v]; va.set_auto_maskandscale(False); vb.set_auto_maskandscale(False)
    if va.dtype != vb.dtype or va.dimensions != vb.dimensions or va.shape != vb.shape: diff.append([v, "dtype/dimensions"]); continue
    if not np.array_equal(va[:], vb[:]): diff.append([v, "codes differ"])
    aa = {k: va.getncattr(k) for k in va.ncattrs()}; ab = {k: vb.getncattr(k) for k in vb.ncattrs()}
    bad = [k for k in set(aa) | set(ab) if not np.array_equal(np.asarray(aa.get(k, "<absent>")), np.asarray(ab.get(k, "<absent>")))]
    if bad: diff.append([v, sorted(bad)])
print(json.dumps({"variables": len(a.variables), "differences": diff[:20]}))
sys.exit(0 if not diff else 1)
