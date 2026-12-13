"""Child script for tests/test_gfs_tools_numeric.py, run with an interpreter that has ecCodes (the collection's own, data/raw/gfs_reference/venv, or GFS_PYTHON).

usage: python -I gfs_numeric_child.py build ROOT YYYYMMDD CC
Builds one synthetic GFS cycle under ROOT exactly as the collector stores it (staging subsets, provider-style indexes, manifest.jsonl), encoded by ecCodes with the
real global 0.25 degree grid and GFS packing (complex packing with spatial differencing, template 5.3). Fields are smooth synthetic patterns, NOT weather data.
Per step: TMP 850 hPa (instant / analysis) and, from f001, one APCP '0-N hour acc fcst' (template 4.8) and one DSWRF '0-N hour ave fcst'; a small missing area
(bitmap) in the f002 temperature. Standard library + numpy + eccodes only.
"""
import datetime as dt, hashlib, json, os, sys
import numpy as np, eccodes as ec

STEPS = ["anl"] + [f"f{n:03d}" for n in range(7)]
NI, NJ = 1440, 721


def field(seed):
    lat = np.linspace(90, -90, NJ)[:, None]; lon = np.linspace(0, 359.75, NI)[None, :]
    return (250 + 30 * np.cos(np.radians(lat)) + seed * np.sin(np.radians(lon * 3)) + 0.01 * seed).astype("f8")


def encode(ref, step, short, values, stat=None, bitmap=False):
    h = ec.codes_grib_new_from_samples("GRIB2")
    trip = {"TMP": (0, 0, 0), "APCP": (0, 1, 8), "DSWRF": (0, 4, 192)}[short]
    n = 0 if step in ("anl", "f000") else int(step[1:])
    for k, v in [("centre", 7), ("significanceOfReferenceTime", 0 if step == "anl" else 1), ("dataDate", int(f"{ref:%Y%m%d}")), ("dataTime", int(f"{ref:%H%M}")),
                 ("typeOfProcessedData", 0 if step == "anl" else 1), ("gridType", "regular_ll"), ("Ni", NI), ("Nj", NJ),
                 ("latitudeOfFirstGridPointInDegrees", 90.0), ("longitudeOfFirstGridPointInDegrees", 0.0), ("latitudeOfLastGridPointInDegrees", -90.0),
                 ("longitudeOfLastGridPointInDegrees", 359.75), ("iDirectionIncrementInDegrees", 0.25), ("jDirectionIncrementInDegrees", 0.25), ("jScansPositively", 0)]:
        ec.codes_set(h, k, v)
    if stat:
        ec.codes_set(h, "productDefinitionTemplateNumber", 8)
    ec.codes_set(h, "discipline", trip[0]); ec.codes_set(h, "parameterCategory", trip[1]); ec.codes_set(h, "parameterNumber", trip[2])
    ec.codes_set(h, "typeOfGeneratingProcess", 0 if step == "anl" else 2)
    if short == "TMP":
        ec.codes_set(h, "typeOfFirstFixedSurface", 100); ec.codes_set(h, "scaleFactorOfFirstFixedSurface", 0); ec.codes_set(h, "scaledValueOfFirstFixedSurface", 85000)
    else:
        ec.codes_set(h, "typeOfFirstFixedSurface", 1)
    if stat:
        ec.codes_set(h, "typeOfStatisticalProcessing", 1 if stat == "acc" else 0); ec.codes_set(h, "indicatorOfUnitOfTimeRange", 1)
        ec.codes_set(h, "forecastTime", 0); ec.codes_set(h, "lengthOfTimeRange", n)
    else:
        ec.codes_set(h, "indicatorOfUnitOfTimeRange", 1); ec.codes_set(h, "forecastTime", n)
    ec.codes_set(h, "packingType", "grid_complex_spatial_differencing"); ec.codes_set(h, "bitsPerValue", 12); ec.codes_set(h, "decimalScaleFactor", 2)
    vals = values.ravel().copy()
    if bitmap:
        ec.codes_set(h, "bitmapPresent", 1); ec.codes_set(h, "missingValue", 9999.0); vals[NI * 500 + 500: NI * 500 + 520] = 9999.0
    ec.codes_set_values(h, vals)
    b = ec.codes_get_message(h); ec.codes_release(h)
    return b


def build(root, day, cyc):
    ref = dt.datetime.strptime(day + cyc, "%Y%m%d%H").replace(tzinfo=dt.timezone.utc)
    lines = []
    for si, step in enumerate(STEPS):
        n = 0 if step in ("anl", "f000") else int(step[1:])
        lab_i = "anl" if step in ("anl", "f000") else f"{n} hour fcst"
        msgs = [("TMP:850 mb:", lab_i, encode(ref, step, "TMP", field(si), bitmap=(step == "f002")))]
        if n:
            msgs.append(("APCP:surface:", f"0-{n} hour acc fcst", encode(ref, step, "APCP", field(si) - 250, stat="acc")))
            msgs.append(("DSWRF:surface:", f"0-{n} hour ave fcst", encode(ref, step, "DSWRF", field(si) + 100, stat="ave")))
        name = f"gfs.t{cyc}z.pgrb2.0p25.{step}"; rel = f"staging/gfs.{day}/{cyc}/{name}.sub.grb2"
        blob, recs, idx, off = b"", [], [], 0
        for i, (k, lab, b) in enumerate(msgs, 1):
            t4 = 8 if (" acc " in f" {lab} " or " ave " in f" {lab} ") else 0
            recs.append({"key": k, "label": lab, "offset": off, "length": len(b), "triple": [0, *{"TMP": (0, 0), "APCP": (1, 8), "DSWRF": (4, 192)}[k.split(":")[0]]],
                         "template4": t4, "template5": 3})
            idx.append(f"{i}:{off}:d={ref:%Y%m%d%H}:{k}{lab}:"); blob += b; off += len(b)
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(blob)
        idxt = ("\n".join(idx) + "\n").encode()
        with open(p + ".idx", "wb") as f: f.write(idxt)
        lines.append(json.dumps({"key": f"{day}/{cyc}/{step}", "status": "ok", "url": f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/{cyc}/atmos/{name}",
                                 "path": rel, "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest(), "idx_sha256": hashlib.sha256(idxt).hexdigest(),
                                 "source_size": len(blob), "n_messages": len(msgs), "messages": recs, "warnings": [], "retrieved_utc": "2026-12-09T00:00:00+00:00"}))
    with open(os.path.join(root, "manifest.jsonl"), "a") as f: f.write("\n".join(lines) + "\n")
    print(json.dumps({"built": f"{day}/{cyc}", "eccodes": ec.codes_get_api_version()}))


if __name__ == "__main__":
    if sys.argv[1] == "build": build(sys.argv[2], sys.argv[3], sys.argv[4])
