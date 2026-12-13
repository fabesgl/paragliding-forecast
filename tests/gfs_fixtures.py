"""Synthetic NOAA GFS reference collection for tests (TODO 45): tiny GRIB2 messages with the real 0.25 degree global grid HEADER, the real section layout
(WMO GRIB2), a provider-style index and a manifest in the collector's format. No weather data: the data section is a few placeholder bytes (never decoded by the
pure-Python verifier). Portable: standard library only; nothing is downloaded.
"""
import datetime as dt, hashlib, json, os
from pathlib import Path

from pgforecast import gfsref as G


def _u(n, k): return int(n).to_bytes(k, "big")


def _sm(n, k):
    """GRIB2 sign-magnitude integer."""
    return _u(abs(n) | ((1 << (8 * k - 1)) if n < 0 else 0), k)


def message(key, label, ref, step, *, triple=None, level=None, grid=None, npoints=None, ndata=None, bitmap=None, identity=None, forecast_time=None,
            stat=None, template5=3, ref_override=None):
    """One GRIB2 message for `key` ('VAR:LEVEL:') with the provider `label`, at reference `ref` (aware UTC) and `step` ('anl', 'f000'..'f006').
    Keyword arguments override single fields so a test can build a defective message."""
    short, lev = key.split(":")[0], key.split(":")[1]
    disc, cat, num = triple or G.TRIPLE[short]
    if level is None:
        want = G.EXPECTED_LEVEL["mb"](int(lev.split()[0])) if lev.endswith(" mb") else G.EXPECTED_LEVEL[lev]
        level = (want[0], 0, want[2] if want[2] is not None else 0)
    g = dict(G.GRID, **(grid or {}))
    npts = G.NPOINTS if npoints is None else npoints
    sig, ptype, gproc = identity or G.PRODUCT_IDENTITY.get(step, G.FORECAST_IDENTITY)
    r = ref_override or ref
    s1 = _u(21, 4) + b"\x01" + _u(7, 2) + _u(0, 2) + bytes([2, 1, sig]) + _u(r.year, 2) + bytes([r.month, r.day, r.hour, r.minute, r.second, 0, ptype])
    s3 = (_u(72, 4) + b"\x03\x00" + _u(npts, 4) + b"\x00\x00" + _u(g["template"], 2) + bytes([6, 0]) + _u(0, 4) + bytes([0]) + _u(0, 4) + bytes([0]) + _u(0, 4)
          + _u(g["ni"], 4) + _u(g["nj"], 4) + _u(0, 4) + _u(0xFFFFFFFF, 4) + _sm(g["la1"], 4) + _sm(g["lo1"], 4) + bytes([48]) + _sm(g["la2"], 4) + _sm(g["lo2"], 4)
          + _u(g["di"], 4) + _u(g["dj"], 4) + bytes([g["scan"]]))
    h = G.step_hours(step)
    is_stat = " acc " in f" {label} " or " ave " in f" {label} "
    t4 = 8 if (stat is not None or is_stat) else 0
    ft = (0 if t4 == 8 else h) if forecast_time is None else forecast_time
    s4 = (_u(0, 4) + b"\x04" + _u(0, 2) + _u(t4, 2) + bytes([cat, num, gproc, 0, 96]) + _u(0, 2) + bytes([0, 1]) + _u(ft, 4)
          + bytes([level[0]]) + _sm(level[1], 1) + _sm(level[2], 4) + bytes([255, 0]) + _u(0, 4))
    if t4 == 8:
        kind = (stat or {}).get("kind", label.split()[2] if len(label.split()) > 2 else "acc")
        length = (stat or {}).get("length", h); end = (stat or {}).get("end", ref + dt.timedelta(hours=h))
        s4 += (_u(end.year, 2) + bytes([end.month, end.day, end.hour, end.minute, end.second, 1]) + _u(0, 4) + bytes([G.STAT_TYPE.get(kind, 9), 2, 1]) + _u(length, 4)
               + bytes([255]) + _u(0, 4))
    s4 = _u(len(s4), 4) + s4[4:]
    nd = npts if ndata is None else ndata
    s5 = _u(21, 4) + b"\x05" + _u(nd, 4) + _u(template5, 2) + bytes(10)
    if bitmap is None: s6 = _u(6, 4) + b"\x06" + b"\xff"
    else: s6 = _u(6 + len(bitmap), 4) + b"\x06" + b"\x00" + bitmap
    s7 = _u(8, 4) + b"\x07" + b"\x00\x00\x00"
    body = s1 + s3 + s4 + s5 + s6 + s7 + b"7777"
    return b"GRIB" + b"\x00\x00" + bytes([disc, 2]) + _u(16 + len(body), 8) + body


def file_messages(ref, step):
    """[(key, label)] in a provider-like order for one step, following gfsref.observed_structure (the 2026-12-09 structure)."""
    out = []
    for (k, lab), n in sorted(G.observed_structure(step).items()):
        out += [(k, lab)] * n
    return out


def source_file(ref, step, extra_foreign=2):
    """(source bytes, index text): the selected messages interleaved with `extra_foreign` unrequested ones (as in a real pgrb2 file)."""
    blobs, idx, off, n = [], [], 0, 0
    foreign = [("CLMR:1 hybrid level:", None)] * extra_foreign
    for i, (k, lab) in enumerate(file_messages(ref, step)):
        if i < len(foreign):
            fb = message("TMP:850 mb:", lab, ref, step, triple=(0, 1, 22))       # an unrequested field (CLMR, cloud mixing ratio) the request must skip
            n += 1; idx.append(f"{n}:{off}:d={ref:%Y%m%d%H}:CLMR:1 hybrid level:{lab}:"); blobs.append(fb); off += len(fb)
        b = message(k, lab, ref, step)
        n += 1; idx.append(f"{n}:{off}:d={ref:%Y%m%d%H}:{k}{lab}:"); blobs.append(b); off += len(b)
    return b"".join(blobs), "\n".join(idx) + "\n"


def write_cycle(root, day, cyc, steps=None, mutate=None):
    """Write one synthetic cycle (subsets, indexes, manifest lines appended) under `root`, exactly as the collector would have stored it.
    `mutate(step, sel_blobs, idx_text, rec)` may change things before writing and return (sel_blobs, idx_text, rec)."""
    root = Path(root); ref = dt.datetime.strptime(day + cyc, "%Y%m%d%H").replace(tzinfo=dt.UTC)
    for step in steps or G.STEPS:
        src, idx = source_file(ref, step)
        rows = G.parse_idx(idx); sel = []
        ends = [r[1] for r in rows[1:]] + [len(src)]
        for (n, off, d, k, lab), end in zip(rows, ends):
            if k in G.WANT: sel.append((k, lab, src[off:end]))
        name = f"gfs.t{cyc}z.pgrb2.0p25.{step}"; rel = f"staging/gfs.{day}/{cyc}/{name}.sub.grb2"
        offs, msgs, pos = [], [], 0
        for k, lab, b in sel:
            msgs.append({"key": k, "label": lab, "offset": pos, "length": len(b), "triple": list(G.TRIPLE[k.split(':')[0]]), "template4": 8 if (" acc " in f" {lab} " or " ave " in f" {lab} ") else 0, "template5": 3})
            pos += len(b)
        rec = {"key": f"{day}/{cyc}/{step}", "status": "ok", "url": f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/{cyc}/atmos/{name}", "path": rel,
               "source_size": len(src), "etag": '"synthetic"', "last_modified": "synthetic", "n_messages": len(sel), "messages": msgs, "warnings": [],
               "seconds": 0.0, "retrieved_utc": "2026-12-09T00:00:00+00:00"}
        blobs = [b for _, _, b in sel]
        if mutate: blobs, idx, rec = mutate(step, blobs, idx, rec)
        data = b"".join(blobs); rec["size"] = rec.get("size_override", len(data)); rec.pop("size_override", None)
        rec.setdefault("sha256", hashlib.sha256(data).hexdigest()); rec.setdefault("idx_sha256", hashlib.sha256(idx.encode()).hexdigest())
        p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data); Path(str(p) + ".idx").write_text(idx)
        with open(root / "manifest.jsonl", "a") as f: f.write(json.dumps(rec) + "\n")
    return ref


def rehash(root, key):
    """Recompute the manifest checksum and size of one record from its file as it is now (simulates a defect that kept a consistent checksum)."""
    root = Path(root); lines = (root / "manifest.jsonl").read_text().splitlines(); out = []
    for line in lines:
        r = json.loads(line)
        if r["key"] == key:
            data = (root / r["path"]).read_bytes(); r["sha256"] = hashlib.sha256(data).hexdigest(); r["size"] = len(data)
            r["idx_sha256"] = hashlib.sha256((root / (r["path"] + ".idx")).read_bytes()).hexdigest()
        out.append(json.dumps(r))
    (root / "manifest.jsonl").write_text("\n".join(out) + "\n")


def _sanitize(s):
    import re
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def write_netcdf(root, day, cyc, ncdir=None):
    """A NetCDF with the converter's provenance attributes and naming (scripts/gfs_reference/convert_cycle.py) for one synthetic cycle; values are zero codes.
    Only the header-level verifier reads it (no ecCodes): it checks provenance, not values."""
    import netCDF4
    root = Path(root); recs = {json.loads(l)["key"]: json.loads(l) for l in (root / "manifest.jsonl").read_text().splitlines()}
    out = Path(ncdir or root / "netcdf") / f"gfs.{day}" / f"gfs.t{cyc}z.regional.nc"; out.parent.mkdir(parents=True, exist_ok=True)
    nc = netCDF4.Dataset(out, "w", format="NETCDF4"); nc.set_auto_maskandscale(False)
    lat, lon = G._nc_coords_expected()
    nc.createDimension("lat", len(lat)); nc.createDimension("lon", len(lon))
    nc.createVariable("lat", "f8", ("lat",))[:] = lat; nc.createVariable("lon", "f8", ("lon",))[:] = lon
    names, n = set(), 0
    for s in G.STEPS:
        r = recs[f"{day}/{cyc}/{s}"]
        for i, m in enumerate(G.read_messages(root / r["path"])):
            mm = r["messages"][i]; base = f"{s}__{_sanitize(mm['key'])}__{_sanitize(mm['label'])}"; name, k = base, 1
            while name in names: k += 1; name = f"{base}__dup{k}"
            names.add(name)
            v = nc.createVariable(name, "u2", ("lat", "lon"), zlib=True, fill_value=False); v[:] = 0
            vt = G.valid_time(m)
            a = dict(discipline=m["discipline"], parameterCategory=m["category"], parameterNumber=m["number"], dataDate=int(f"{m['reference']:%Y%m%d}"),
                     dataTime=int(f"{m['reference']:%H%M}"), validityDate=int(f"{vt:%Y%m%d}"), validityTime=int(f"{vt:%H%M}"), numberOfDataPoints=m["npoints"],
                     Ni=1440, Nj=721, productDefinitionTemplateNumber=m["template4"], scaledValueOfFirstFixedSurface=m["level_value"], idx_key=mm["key"],
                     idx_label=mm["label"], source_file=os.path.basename(r["path"]), source_sha256=r["sha256"], source_message_index=i,
                     source_message_offset_in_subset=mm["offset"], source_message_length=mm["length"], missing_count=0,
                     valid_time_utc=f"{vt:%Y%m%dT%H%M%S}Z", reference_time_utc=f"{m['reference']:%Y%m%dT%H%M%S}Z")
            if m["template4"] == 8: a.update(typeOfStatisticalProcessing=m["stat_type"], lengthOfTimeRange=m["range_length"])
            else: a["forecastTime"] = m["forecast_time"]
            for k2, x in a.items(): v.setncattr(k2, x)
            n += 1
    nc.setncatts(dict(cycle=f"{day}T{cyc}00Z", source_sha256_by_step=json.dumps({s: recs[f"{day}/{cyc}/{s}"]["sha256"] for s in G.STEPS}), n_messages=n))
    nc.close()
    return out
