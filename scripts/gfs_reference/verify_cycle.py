#!/usr/bin/env python3
"""Independent verification of one converted cycle: re-reads the GRIB subsets and the NetCDF from disk and compares.

Checks per message: coordinates, exact equality of values (decoded from the stored integer codes by the GRIB formula) with the
original GRIB values cropped to the area, missing-value positions, every metadata key, valid/reference timestamps against the
file path, statistical-processing keys. Also reports the CF (scale_factor/add_offset) decode difference for information.
usage: verify_cycle.py ROOT YYYYMMDD CC [NCDIR]      exit 0 only if everything is exactly equal.

Version control and corrections (historical integrity Stage 5, TODO 45, 2026-12-12; design/data_foundation.md H1). The original (SHA-256 45c3cc89..., kept unchanged in
data/raw/gfs_reference/tools/) produced the 144 verify.jsonl lines of 2026-12-09. The exact comparison itself (decode formula, mask, metadata keys, timestamps,
statistical keys) is UNCHANGED. Added, because the original could pass or crash without them:
  1. each GRIB2 subset's size and SHA-256 must equal the manifest before its values are used (before: not checked here);
  2. each step must hold exactly the manifest's number of messages (n_messages and its message records), read from the file;
  3. a manifest key recorded twice, a missing step and a missing or unreadable NetCDF are reported as failures (before: last line won / KeyError / traceback);
  4. the NetCDF's own provenance (cycle, source_sha256_by_step, n_messages) must match the manifest; a variable without source attributes is a failure.
Exit 0 only if everything is exactly equal; the JSON line now also carries `checks` (what was compared).
"""
import hashlib, json, os, sys
import numpy as np, eccodes as ec, netCDF4


def power(s, base):
    p = 1.0
    while s < 0:
        p /= base; s += 1
    while s > 0:
        p *= base; s -= 1
    return p


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def fail(res_extra):
    print(json.dumps(res_extra)); sys.exit(1)


root, day, cyc = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
ncdir = sys.argv[4] if len(sys.argv) > 4 else os.path.join(root, "netcdf")
STEPS = ["anl"] + [f"f{n:03d}" for n in range(7)]
man, dups, keys_seen = {}, [], set()
for l in open(os.path.join(root, "manifest.jsonl")):
    r = json.loads(l)
    if r.get("key") in keys_seen:
        dups.append(r.get("key"))
    keys_seen.add(r.get("key"))
    if r.get("status") == "ok":
        man[r["key"]] = r
cyc_keys = [f"{day}/{cyc}/{s}" for s in STEPS]
if [k for k in dups if k in cyc_keys] or [k for k in cyc_keys if k not in man]:
    fail(dict(cycle=f"{day}/{cyc}", failures=1, details=[["-", -1, f"manifest: repeated {sorted(set(dups) & set(cyc_keys))}, missing {[k for k in cyc_keys if k not in man]}"]]))
ncpath = os.path.join(ncdir, f"gfs.{day}", f"gfs.t{cyc}z.regional.nc")
try:
    nc = netCDF4.Dataset(ncpath); nc.set_auto_maskandscale(False)
except (OSError, FileNotFoundError) as e:
    fail(dict(cycle=f"{day}/{cyc}", failures=1, details=[["-", -1, f"NetCDF missing or unreadable: {type(e).__name__}"]]))
KEYS = ["shortName", "name", "units", "typeOfLevel", "level", "stepType", "stepRange", "typeOfStatisticalProcessing",
        "lengthOfTimeRange", "indicatorOfUnitOfTimeRange", "forecastTime", "dataDate", "dataTime", "validityDate", "validityTime",
        "paramId", "discipline", "parameterCategory", "parameterNumber", "packingType", "bitsPerValue",
        "decimalScaleFactor", "binaryScaleFactor", "referenceValue", "bitmapPresent", "gridType", "Ni", "Nj",
        "numberOfDataPoints", "typeOfFirstFixedSurface", "scaleFactorOfFirstFixedSurface", "scaledValueOfFirstFixedSurface",
        "editionNumber", "centre", "generatingProcessIdentifier", "productDefinitionTemplateNumber"]
bad, nmsg, nexact, cfmax, nmask, nstat = [], 0, 0, 0.0, 0, 0
seen = set(v for v in nc.variables if v not in ("lat", "lon"))
lat, lon = nc["lat"][:], nc["lon"][:]
used = set()
nsrc = 0
try:
    srcsha = json.loads(nc.getncattr("source_sha256_by_step"))
except (AttributeError, ValueError, TypeError):
    srcsha = None
gattr = {k: nc.getncattr(k) for k in nc.ncattrs()}
if gattr.get("cycle") != f"{day}T{cyc}00Z":
    bad.append(("-", -1, f"NetCDF cycle attribute {gattr.get('cycle')!r}"))
if srcsha != {s: man[f"{day}/{cyc}/{s}"]["sha256"] for s in STEPS}:
    bad.append(("-", -1, "NetCDF source_sha256_by_step differs from the manifest"))
for s in STEPS:
    r = man[f"{day}/{cyc}/{s}"]
    gp = os.path.join(root, r["path"])
    if not os.path.isfile(gp) or os.path.getsize(gp) != r["size"] or sha256_file(gp) != r["sha256"]:
        bad.append((s, -1, "GRIB2 subset missing or its size/SHA-256 differs from the manifest; values not compared")); continue
    if r.get("n_messages") != len(r.get("messages", [])):
        bad.append((s, -1, f"manifest n_messages {r.get('n_messages')} != {len(r.get('messages', []))} message records"))
    nsrc += r["n_messages"]
    with open(gp, "rb") as f:
        i = 0
        while (h := ec.codes_grib_new_from_file(f)) is not None:
            if i >= len(r["messages"]):
                bad.append((s, i, "more messages in the file than the manifest records")); ec.codes_release(h); i += 1; continue
            m = r["messages"][i]
            ec.codes_set(h, "missingValue", 1.0e30)
            lats = np.array(ec.codes_get_array(h, "distinctLatitudes")); lons = np.array(ec.codes_get_array(h, "distinctLongitudes"))
            jj = np.where((lats <= -20 + 1e-6) & (lats >= -50 - 1e-6))[0]; ii = np.where((lons >= 110 - 1e-6) & (lons <= 160 + 1e-6))[0]
            full = np.asarray(ec.codes_get_values(h), dtype="f8").reshape(len(lats), len(lons))
            orig = full[np.ix_(jj, ii)]
            base = f"{s}__{''.join(c if c.isalnum() else '_' for c in m['key'])}"
            # find the variable by source index (unique, independent of naming)
            cand = [v for v in seen if getattr(nc[v], "source_file", None) == os.path.basename(r["path"]) and getattr(nc[v], "source_message_index", None) == i]
            if len(cand) != 1:
                bad.append((s, i, "variable not found/unique")); ec.codes_release(h); i += 1; continue
            v = nc[cand[0]]; used.add(cand[0]); nmsg += 1
            ok = True
            if not (np.array_equal(lat, lats[jj]) and np.array_equal(lon, lons[ii])):
                ok = False; bad.append((s, i, "coordinates differ"))
            X = v[:].astype("f8"); R, E2, D = v.referenceValue, v.binaryScaleFactor, v.decimalScaleFactor
            fillv = float(np.int32(-2147483648))
            mask = (X == fillv) if v.dtype == np.int32 and v.missing_count > 0 else np.zeros(X.shape, bool)
            dec = (R + X * power(E2, 2.0)) * power(-D, 10.0)
            omask = orig == 1.0e30
            # Batch 2 (finding B2-2): the as-run verifier compared values even when the masks differed and then crashed on the shape mismatch (a traceback,
            # not a report). Values are now compared only when the masks agree; a differing mask is reported. The equal-mask comparison is unchanged.
            mask_ok = np.array_equal(mask, omask) and int(omask.sum()) == v.missing_count
            if not mask_ok:
                ok = False; bad.append((s, i, "missing-value mask differs (values not compared)"))
            nmask += int(omask.sum())
            if mask_ok and not np.array_equal(dec[~mask], orig[~omask]):
                ok = False; bad.append((s, i, f"values differ, max {np.abs(dec[~mask]-orig[~omask]).max():.3g}"))
            cf = X * v.scale_factor + v.add_offset
            if mask_ok and (~mask).any():
                cfmax = max(cfmax, float(np.abs(cf[~mask] - orig[~omask]).max()))
            for k in KEYS:
                try:
                    g = ec.codes_get(h, k); g = g.item() if hasattr(g, "item") else g
                except Exception:
                    g = None
                if g is not None and (k not in v.ncattrs() or v.getncattr(k) != g):
                    ok = False; bad.append((s, i, f"metadata {k}: grib={g!r} nc={v.getncattr(k) if k in v.ncattrs() else None!r}"))
            vt = f"{int(ec.codes_get(h,'validityDate')):08d}T{int(ec.codes_get(h,'validityTime')):04d}00Z"
            rt = f"{day}T{cyc}0000Z"
            if v.valid_time_utc != vt or v.reference_time_utc != rt:
                ok = False; bad.append((s, i, f"timestamps {v.reference_time_utc}/{v.valid_time_utc} vs {rt}/{vt}"))
            if s.startswith("f") and s != "f000":
                n = int(s[1:])
                if "ave" in m["label"] or "acc" in m["label"]:
                    if v.stepRange != f"0-{n}" or v.typeOfStatisticalProcessing not in (0, 1) or v.stepType not in ("avg", "accum"):
                        ok = False; bad.append((s, i, f"statistical processing {v.stepType} {v.stepRange} {v.typeOfStatisticalProcessing}"))
                    nstat += 1
            nexact += ok
            ec.codes_release(h); i += 1
    if i != r["n_messages"]:
        bad.append((s, -1, f"{i} messages read from the file, manifest {r['n_messages']}"))
if gattr.get("n_messages") != nsrc:
    bad.append(("-", -1, f"NetCDF n_messages {gattr.get('n_messages')} != {nsrc} source messages"))
unused = seen - used
if unused:
    bad.append(("-", -1, f"variables in NetCDF without a source message: {sorted(unused)[:5]}"))
res = dict(cycle=f"{day}/{cyc}", messages=nmsg, exactly_equal=nexact, failures=len(bad), masked_points=nmask,
           statistical_fields_checked=nstat, cf_decode_max_abs_diff=cfmax, details=bad[:10],
           checks="grib2 size+sha256 vs manifest; per-step message count; netcdf provenance; per message: coordinates, exact values, mask, metadata keys, timestamps, statistics")
print(json.dumps(res))
sys.exit(0 if (not bad and nexact == nmsg) else 1)
