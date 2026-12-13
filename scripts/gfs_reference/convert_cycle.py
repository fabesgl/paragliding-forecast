#!/usr/bin/env python3
"""GFS reference collection, stage 2 (TODO 25): lossless regional NetCDF from the staged global GRIB message subsets.

Method recovered from session e317b65e (2026-12-06, cropconv.py / cycle_packed.nc test): crop to 20-50S, 110-160E and
store GRIB's own packed integer codes with their packing parameters (zlib, shuffle) - no re-encoding of values.
One NetCDF per cycle holding anl + f000..f006.

Decoding rule stored with every variable (simple GRIB2 data representation, as ecCodes decodes):
    value = (reference_value + X * B) * Dc, B = 2^binary_scale_factor, Dc = 10^-decimal_scale_factor, both built as ecCodes
    codes_power does (repeated multiplication / division by 10; this differs from 10.0**-D in the last bit)
X = integer code stored in the NetCDF; scale_factor/add_offset are also written so CF readers (xarray) can decode, but those
carry floating-point rounding; the attributes above are authoritative. Missing values (bitmap) = fill code, mask recorded.

usage: convert_cycle.py ROOT YYYYMMDD CC [--out DIR]   (reads only files listed as ok in ROOT/manifest.jsonl, sha256 checked)
Run with the isolated interpreter ROOT/venv/bin/python -I.

Version control and corrections (historical integrity Stage 5, TODO 45, 2026-12-12; design/data_foundation.md H1). The 144 NetCDF files of 2026-12-09 were made by the
original of this file (SHA-256 e80b9da7..., kept unchanged in data/raw/gfs_reference/tools/). The conversion arithmetic, variable names, attributes and packing are
UNCHANGED (a test converts real cycles with this copy and compares every variable's codes with the existing files). Corrections:
  1. an existing output is NEVER replaced (before: os.replace overwrote it): the new file is published with os.link, which fails if the name exists;
  2. the output folder is fsynced after publication; the temporary name is unique per process;
  3. a manifest that records the same key twice is refused (before: the last line silently won).
"""
import argparse, datetime as dt, hashlib, json, os, re, sys, time
import numpy as np, eccodes as ec, netCDF4

N, S, W, E = -20.0, -50.0, 110.0, 160.0
STEPS = ["anl"] + [f"f{n:03d}" for n in range(7)]
KEYS = ["shortName", "name", "units", "typeOfLevel", "level", "stepType", "stepRange", "typeOfStatisticalProcessing",
        "lengthOfTimeRange", "indicatorOfUnitOfTimeRange", "forecastTime", "dataDate", "dataTime", "validityDate", "validityTime",
        "paramId", "discipline", "parameterCategory", "parameterNumber", "packingType", "bitsPerValue",
        "decimalScaleFactor", "binaryScaleFactor", "referenceValue", "bitmapPresent", "gridType", "Ni", "Nj",
        "numberOfDataPoints", "typeOfFirstFixedSurface", "scaleFactorOfFirstFixedSurface", "scaledValueOfFirstFixedSurface",
        "editionNumber", "centre", "generatingProcessIdentifier", "productDefinitionTemplateNumber"]
MISSING = 1.0e30


def sanitize(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def getk(h, k):
    try:
        v = ec.codes_get(h, k)
        return v.item() if hasattr(v, "item") else v
    except Exception:
        return None


def crop_indices(h):
    lats = np.array(ec.codes_get_array(h, "distinctLatitudes"), dtype="f8")
    lons = np.array(ec.codes_get_array(h, "distinctLongitudes"), dtype="f8")
    assert getk(h, "jScansPositively") == 0 and getk(h, "iScansNegatively") == 0 and getk(h, "iScansPositively") in (1, None)
    assert lats[0] > lats[-1], "latitudes expected north to south"
    jj = np.where((lats <= N + 1e-6) & (lats >= S - 1e-6))[0]
    ii = np.where((lons >= W - 1e-6) & (lons <= E + 1e-6))[0]
    return jj[0], jj[-1] + 1, ii[0], ii[-1] + 1, lats, lons


def power(s, base):
    """ecCodes codes_power: repeated multiplication/division (differs from base**s in the last bit)."""
    p = 1.0
    while s < 0:
        p /= base; s += 1
    while s > 0:
        p *= base; s -= 1
    return p


def decode_formula(X, R, E2, D):
    return (R + X.astype("f8") * power(E2, 2.0)) * power(-D, 10.0)


def manifest_ok(root):
    ok, seen = {}, set()
    for l in open(os.path.join(root, "manifest.jsonl")):
        r = json.loads(l)
        if r.get("key") in seen:
            raise SystemExit(f"manifest records {r.get('key')} more than once; not converted")
        seen.add(r.get("key"))
        if r.get("status") == "ok":
            ok[r["key"]] = r
    return ok


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def convert(root, day, cyc, outdir):
    """Convert one cycle; on any failure the unique temporary file is removed and nothing is published."""
    tmp = os.path.join(outdir, f"gfs.{day}", f"gfs.t{cyc}z.regional.nc.{os.getpid()}.part")
    try:
        return _convert(root, day, cyc, outdir)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def _convert(root, day, cyc, outdir):
    ok = manifest_ok(root)
    recs = {}
    for s in STEPS:
        r = ok.get(f"{day}/{cyc}/{s}")
        if r is None:
            raise SystemExit(f"cycle {day}/{cyc} incomplete in manifest (missing {s}); not converted")
        recs[s] = r
    out = os.path.join(outdir, f"gfs.{day}", f"gfs.t{cyc}z.regional.nc")
    if os.path.lexists(out):
        raise SystemExit(f"{out} exists; an existing conversion is never replaced (correction 1)")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    t0 = time.time()
    tmp = f"{out}.{os.getpid()}.part"
    nc = netCDF4.Dataset(tmp, "w", format="NETCDF4")
    nc.set_auto_maskandscale(False)
    names, nmsg, stats = set(), 0, dict(masked_fields=0, bytes_grib=0)
    lat = lon = None
    src_attrs = {}
    for s in STEPS:
        r = recs[s]
        p = os.path.join(root, r["path"])
        if os.path.getsize(p) != r["size"] or sha256_file(p) != r["sha256"]:
            raise SystemExit(f"{p}: size/sha256 differs from manifest; not converted")
        stats["bytes_grib"] += r["size"]
        src_attrs[s] = r["sha256"]
        with open(p, "rb") as f:
            i = 0
            while (h := ec.codes_grib_new_from_file(f)) is not None:
                m = r["messages"][i]
                ec.codes_set(h, "missingValue", MISSING)
                j0, j1, i0, i1, lats, lons = crop_indices(h)
                if lat is None:
                    lat, lon = lats[j0:j1], lons[i0:i1]
                    nc.createDimension("lat", len(lat)); nc.createDimension("lon", len(lon))
                    nc.createVariable("lat", "f8", ("lat",))[:] = lat
                    nc.createVariable("lon", "f8", ("lon",))[:] = lon
                    nc["lat"].units = "degrees_north"; nc["lon"].units = "degrees_east"
                else:
                    assert np.array_equal(lat, lats[j0:j1]) and np.array_equal(lon, lons[i0:i1])
                v = np.asarray(ec.codes_get_values(h), dtype="f8").reshape(int(getk(h, "Nj")), int(getk(h, "Ni")))[j0:j1, i0:i1]
                mask = v == MISSING
                D, E2, R = getk(h, "decimalScaleFactor"), getk(h, "binaryScaleFactor"), getk(h, "referenceValue")
                vv = np.where(mask, R * power(-D, 10.0), v)
                X = np.rint((vv / power(-D, 10.0) - R) / power(E2, 2.0)).astype(np.int64)
                if not np.array_equal(decode_formula(X, R, E2, D)[~mask], v[~mask]):
                    raise SystemExit(f"{s} message {i} {m['key']}: integer codes do not reproduce GRIB values exactly; STOP")
                if mask.any():
                    dtp, fill = "i4", np.int32(-2147483648); X = np.where(mask, int(fill), X); stats["masked_fields"] += 1
                else:
                    dtp, fill = ("u2", None) if (X.min() >= 0 and X.max() < 65535) else ("i4", None)
                    if dtp == "i4" and not (-2**31 < X.min() and X.max() < 2**31):
                        raise SystemExit(f"{s} message {i}: code range exceeds int32")
                base = f"{s}__{sanitize(m['key'])}__{sanitize(m['label'])}"
                name, n = base, 1
                while name in names:
                    n += 1; name = f"{base}__dup{n}"
                names.add(name)
                var = nc.createVariable(name, dtp, ("lat", "lon"), zlib=True, complevel=4, shuffle=True,
                                        fill_value=(fill if fill is not None else False))
                var.set_auto_maskandscale(False)
                var[:] = X.astype(dtp)
                a = {k: getk(h, k) for k in KEYS}
                a = {k: x for k, x in a.items() if x is not None}
                a.update(idx_key=m["key"], idx_label=m["label"], source_file=os.path.basename(p), source_sha256=r["sha256"],
                         source_message_index=i, source_message_offset_in_subset=m["offset"], source_message_length=m["length"],
                         scale_factor=power(E2, 2.0) * power(-D, 10.0), add_offset=R * power(-D, 10.0), missing_count=int(mask.sum()),
                         value_decode="(referenceValue + X*B)*Dc with B=2^binaryScaleFactor and Dc=10^-decimalScaleFactor built by repeated multiplication/division as ecCodes codes_power; authoritative; "
                                      "scale_factor/add_offset are float approximations for CF readers",
                         valid_time_utc=f"{int(a['validityDate']):08d}T{int(a['validityTime']):04d}00Z",
                         reference_time_utc=f"{int(a['dataDate']):08d}T{int(a['dataTime']):04d}00Z",
                         product=("analysis (step 0 as published)" if s in ("anl", "f000") else "forecast step"))
                for k, x in a.items():
                    var.setncattr(k, x)
                ec.codes_release(h); i += 1; nmsg += 1
            assert i == len(r["messages"]), f"{s}: {i} messages != manifest {len(r['messages'])}"
    nc.setncatts(dict(title="GFS 0.25 degree regional subset, lossless GRIB integer codes", source="NOAA GFS via AWS noaa-gfs-bdp-pds",
                      area="N-20 S-50 W110 E160", cycle=f"{day}T{cyc}00Z", conversion="convert_cycle.py (TODO 25)",
                      eccodes=ec.codes_get_api_version(), netCDF4=netCDF4.__version__, created_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                      source_sha256_by_step=json.dumps(src_attrs), n_messages=nmsg))
    nc.close()
    with open(tmp, "rb") as f:
        os.fsync(f.fileno())
    try:
        os.link(tmp, out)                            # never overwrites: FileExistsError if the name appeared meanwhile
    finally:
        os.unlink(tmp)
    fsync_dir(os.path.dirname(out))
    return out, dict(messages=nmsg, seconds=round(time.time() - t0, 1), nc_bytes=os.path.getsize(out), **stats)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("root"); ap.add_argument("day"); ap.add_argument("cyc")
    ap.add_argument("--out", default=None); a = ap.parse_args()
    root = os.path.abspath(a.root)
    out, st = convert(root, a.day, a.cyc, a.out or os.path.join(root, "netcdf"))
    print(json.dumps(dict(file=out, **st)))
