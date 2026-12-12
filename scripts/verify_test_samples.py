"""Verify the historical weather test samples listed in tests/samples/historical_v1/manifest.json (TODO 35, Stage 1 of the historical integrity sequence).

READ ONLY: opens files for reading, writes nothing, no network. For each sample: path resolved safely under the sample root, existence, size, SHA-256 (incremental,
bounded memory) and the file's own content (NetCDF, GRIB2, CSV, SQLite, JSON) re-inspected and compared with what the manifest recorded.
A matching size or modification time is NOT integrity evidence and is never used as such. A matching checksum shows the file is unchanged since the manifest was written;
it does not show the original provider download was intact (these are existing files, checksummed after the fact).
Specific to these samples; not the shared production integrity library (a later, separately approved stage).

Usage:  python scripts/verify_test_samples.py [--root DIR] [--manifest FILE] [--only ID ...] [--no-content] [--no-scan] [--json]
Sample root: --root, else the environment variable ALTURA_SAMPLE_ROOT, else the repository root. Exit 0 = every sample passed, 1 = a sample failed, 2 = usage or manifest error
(an unreadable, malformed or inconsistent manifest ends here with MANIFEST ERROR lines, never a traceback).
--only verifies a PARTIAL selection and says so: the output ends with a `selection:` line, and every GFS index is cross-checked against the complete manifest; if its companion
was not selected the NOTE says the companion's file was NOT verified in this run. The verifier never writes anything, the manifest included.
Output is deterministic (sorted, no timestamps)."""
import argparse, collections, csv, datetime as dt, gzip, hashlib, json, math, os, re, sqlite3, stat, struct, sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO / "tests" / "samples" / "historical_v1" / "manifest.json"
ENV_ROOT = "ALTURA_SAMPLE_ROOT"
CHUNK = 1 << 20                                       # 1 MiB reads: memory use does not depend on file size
SUMMARY_ABOVE = 40                                    # NetCDF files with more variables than this are summarised (full detail only for options["key_variables"])
JSON_MAX_BYTES = 64 << 20                             # JSON bodies are parsed whole; larger ones would need a streaming parser (none among the samples)
REQUIRED = ("id", "source", "product", "format", "path", "size_bytes", "sha256", "expected", "provenance", "tags", "evidence", "limitations", "unknown")
FORMATS = ("netcdf", "grib2", "grib2-idx", "csv", "sqlite", "json", "json.gz")
COORD_NAMES = ("lat", "lon", "latitude", "longitude", "time", "valid_time")


class SamplePathError(Exception):
    pass


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_text(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def path_problem(rel):
    """Why a manifest path is not a portable relative path, or None. One rule, used by the manifest check and by resolve_sample_path."""
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return f"not a portable relative path: {rel!r}"
    if any(p in ("", ".", "..") for p in rel.split("/")):
        return f"path has an empty, '.' or '..' component: {rel!r}"
    return None


def resolve_sample_path(root, rel):
    """root + a portable relative path -> absolute Path. Refuses empty, absolute, backslash, NUL, '..' and any symlink below the root, and anything that resolves outside it."""
    why = path_problem(rel)
    if why:
        raise SamplePathError(why)
    parts = rel.split("/")
    root_real = os.path.realpath(root)
    cur = root_real
    for p in parts:
        cur = os.path.join(cur, p)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break                                       # the missing file itself is reported by the caller
        except NotADirectoryError:
            raise SamplePathError(f"a path component is a file, not a directory: {rel!r}")
        if stat.S_ISLNK(st.st_mode):
            raise SamplePathError(f"symbolic link in path: {rel!r}")
    full = os.path.join(root_real, *parts)
    if os.path.commonpath([root_real, os.path.realpath(full)]) != root_real:
        raise SamplePathError(f"path escapes the sample root: {rel!r}")
    return Path(full)


def sha256_file(path, chunk=CHUNK):
    """(hex digest, bytes read) with one reusable buffer: peak memory ~chunk, whatever the file size."""
    h = hashlib.sha256(); n = 0; buf = bytearray(chunk); view = memoryview(buf)
    with open(path, "rb", buffering=0) as f:
        while True:
            k = f.readinto(buf)
            if not k:
                break
            h.update(view[:k]); n += k
    return h.hexdigest(), n


def _plain(x):
    """Attribute value -> JSON-safe plain Python (NaN and infinities become strings)."""
    if isinstance(x, (bytes, bytearray)):
        return x.decode("utf-8", "replace")
    if hasattr(x, "tolist"):
        x = x.tolist()
    if isinstance(x, (list, tuple)):
        return [_plain(i) for i in x]
    if isinstance(x, float):
        return x if math.isfinite(x) else ("NaN" if math.isnan(x) else ("Infinity" if x > 0 else "-Infinity"))
    return x


def _num(x):
    x = float(x)
    return x if math.isfinite(x) else _plain(x)


# --------------------------------------------------------------------------------------------------------------------------------- NetCDF
_UNITS = re.compile(r"^(seconds|minutes|hours|days) since (\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}):(\d{2}))?$")
_MULT = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}


def decode_times(values, units, calendar):
    """Seconds-resolution UTC datetimes from CF time numbers (proleptic Gregorian only; rounding to the second removes float noise)."""
    m = _UNITS.match(units or "")
    if not m or (calendar or "proleptic_gregorian") not in ("proleptic_gregorian", "standard", "gregorian"):
        raise ValueError(f"unsupported time encoding: {units!r} {calendar!r}")
    base = dt.datetime(int(m[2]), int(m[3]), int(m[4]), *(int(g) if g else 0 for g in m.groups()[4:]))
    mult = _MULT[m[1]]
    return [base + dt.timedelta(seconds=int(round(float(v) * mult))) for v in values]


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _coord_info(v, name):
    import numpy as np
    vals = np.asarray(v[:])
    info = {"n": int(vals.size)}
    if name in ("time", "valid_time") and getattr(v, "units", None):
        times = decode_times(vals.tolist(), v.units, getattr(v, "calendar", None))
        diffs = sorted({int((b - a).total_seconds()) for a, b in zip(times, times[1:])})
        info.update(first_utc=_iso(times[0]), last_utc=_iso(times[-1]), step_seconds_distinct=diffs, units=v.units, calendar=getattr(v, "calendar", None),
                    has_feb29=any(t.month == 2 and t.day == 29 for t in times), raw_first=_num(vals[0]), raw_last=_num(vals[-1]))
    else:
        d = np.diff(vals.astype("float64"))
        info.update(first=_num(vals[0]), last=_num(vals[-1]), direction="ascending" if (d > 0).all() else "descending" if (d < 0).all() else "irregular",
                    step_distinct=sorted({round(float(x), 6) for x in d}), units=getattr(v, "units", None))
    return info


def _var_spec(v):
    keep = ("units", "scale_factor", "add_offset", "_FillValue", "missing_value", "cell_methods", "standard_name", "long_name", "calendar", "axis", "positive")
    attrs = {k: _plain(v.getncattr(k)) for k in v.ncattrs() if k in keep or k.startswith("GRIB_")}
    return {"dtype": "str" if v.dtype is str else str(v.dtype), "dims": list(v.dimensions), "shape": list(v.shape), "attrs": attrs}


def _scan_var(v):
    """Raw (unscaled, unmasked) values in chunks along the first axis: missing = NaN or the _FillValue/missing_value; min/max of the rest, raw encoding."""
    import numpy as np
    v.set_auto_maskandscale(False)
    v.set_var_chunk_cache(size=1 << 20, nelems=1009, preemption=0.75)     # HDF5's default per-variable cache otherwise grows to hundreds of MB over a 13-variable file
    fills = [a for a in (getattr(v, "_FillValue", None), getattr(v, "missing_value", None)) if a is not None]
    fills = [float(np.asarray(a).ravel()[0]) for a in fills]
    fills = [f for f in fills if not math.isnan(f)]
    n0 = v.shape[0]; per = max(1, int(np.prod(v.shape[1:], dtype="int64")))
    step = max(1, 4_000_000 // per); ch = v.chunking()
    if ch != "contiguous" and ch[0] * per <= 16_000_000:
        step = ch[0]                                        # read whole chunks along the first axis: each chunk is decompressed once
    total = nan = fill = 0; lo = hi = None
    for i in range(0, n0, step):
        a = np.asarray(v[i:i + step]); total += a.size
        bad = np.isnan(a) if a.dtype.kind == "f" else np.zeros(a.shape, bool)
        nan += int(bad.sum())
        fm = np.zeros(a.shape, bool)
        for f in fills:
            fm |= (a == f)
        fm &= ~bad; fill += int(fm.sum())
        good = a[~(bad | fm)]
        if good.size:
            gl, gh = good.min(), good.max()
            lo = gl if lo is None else min(lo, gl); hi = gh if hi is None else max(hi, gh)
    return {"n_values": total, "n_nan": nan, "n_fill": fill, "raw_min": None if lo is None else _num(lo), "raw_max": None if hi is None else _num(hi)}


def inspect_netcdf(path, scan=True, options=None):
    import netCDF4
    options = options or {}
    out = {}
    with netCDF4.Dataset(str(path), "r") as d:
        out["data_model"] = d.data_model
        out["dimensions"] = [[k, len(v)] for k, v in d.dimensions.items()]
        g = {k: _plain(d.getncattr(k)) for k in d.ncattrs()}
        out["global_attribute_names"] = sorted(g)
        out["global_attributes_sha256"] = sha256_text(g)
        out["global_attributes_selected"] = {k: g[k] for k in options.get("global_selected", []) if k in g}
        specs = {k: _var_spec(v) for k, v in d.variables.items()}
        out["variable_count"] = len(specs)
        out["coordinates"] = {k: _coord_info(d.variables[k], k) for k in d.variables if k in COORD_NAMES and d.variables[k].ndim == 1}
        scalars = {}
        for k, v in d.variables.items():
            if v.ndim == 0 and v.dtype is not str:
                scalars[k] = _num(v[()])
        out["scalar_variables"] = scalars
        strs = {}
        for k, v in d.variables.items():
            if v.dtype is str and v.ndim == 1:
                strs[k] = sorted({str(x) for x in v[:]})[:10]
        out["string_variables_distinct"] = strs
        levels = sorted({int(m[1]) for k in specs for m in [re.search(r"_(\d+)_mb_", k)] if m} | ({int(scalars["pressure"])} if "pressure" in scalars else set()))
        out["pressure_levels_hpa"] = levels
        if len(specs) <= SUMMARY_ABOVE:
            out["variables"] = specs
        else:
            dtypes = collections.Counter(s["dtype"] for s in specs.values())
            units = collections.Counter(s["attrs"].get("units", "none") for s in specs.values())
            out["variables_summary"] = {"dtype_counts": dict(sorted(dtypes.items())), "units_counts": dict(sorted(units.items())),
                                        "packed_count": sum("scale_factor" in s["attrs"] for s in specs.values()),
                                        "names_sha256": sha256_text(sorted(specs)), "specs_sha256": sha256_text(specs)}
            out["variables"] = {k: specs[k] for k in options.get("key_variables", []) if k in specs}
        if scan:
            scans = {k: _scan_var(d.variables[k]) for k in sorted(d.variables) if d.variables[k].ndim >= 2 and d.variables[k].dtype is not str}
            if len(specs) <= SUMMARY_ABOVE:
                out["data_scan"] = scans
            else:
                out["data_scan_totals"] = {"variables": len(scans), "n_values": sum(s["n_values"] for s in scans.values()), "n_nan": sum(s["n_nan"] for s in scans.values()),
                                           "n_fill": sum(s["n_fill"] for s in scans.values()), "scan_sha256": sha256_text(scans)}
                out["data_scan"] = {k: scans[k] for k in options.get("key_variables", []) if k in scans}
    return out


# --------------------------------------------------------------------------------------------------------------------------------- GRIB2
def _read(f, n):
    b = f.read(n)
    if len(b) != n:
        raise ValueError("truncated GRIB2 data")
    return b


def _scan_grib2(path):
    """Walk every GRIB2 message by its section lengths (seeking over the data sections): structure, parameter and step per message. Constant memory."""
    size = os.path.getsize(path); msgs = []
    with open(path, "rb") as f:
        pos = 0
        while pos < size:
            f.seek(pos); head = _read(f, 16)
            if head[:4] != b"GRIB" or head[7] != 2:
                raise ValueError(f"no GRIB edition 2 indicator at byte {pos}")
            discipline = head[6]; total = struct.unpack(">Q", head[8:16])[0]
            if total < 20 or pos + total > size:
                raise ValueError(f"message at byte {pos} claims {total} bytes, file has {size - pos} left")
            f.seek(pos + total - 4)
            if _read(f, 4) != b"7777":
                raise ValueError(f"message at byte {pos} does not end with 7777")
            m = {"offset": pos, "length": total, "discipline": discipline, "ref": None, "tpl4": None, "param": None, "ftime": None, "unit": None,
                 "level": None, "tpl5": None, "npoints": None, "bitmap": None, "stat": None, "range": None, "grid": None}
            p = pos + 16; seen = []
            while p < pos + total - 4:
                f.seek(p); h = _read(f, 5); ln = struct.unpack(">I", h[:4])[0]; num = h[4]
                if ln < 5 or p + ln > pos + total - 4:
                    raise ValueError(f"section {num} length {ln} out of range in message at byte {pos}")
                seen.append(num)
                if num in (1, 3, 4, 5, 6):
                    body = h + _read(f, ln - 5)
                    if num == 3:
                        tpl3 = struct.unpack(">H", body[12:14])[0]
                        if tpl3 == 0 and len(body) >= 72:                  # regular latitude/longitude grid (the only grid template in the samples)
                            sm = lambda b: -(int.from_bytes(b, "big") & 0x7FFFFFFF) if b[0] & 0x80 else int.from_bytes(b, "big")
                            m["grid"] = [tpl3, struct.unpack(">I", body[30:34])[0], struct.unpack(">I", body[34:38])[0], sm(body[46:50]) / 1e6, sm(body[50:54]) / 1e6,
                                         sm(body[55:59]) / 1e6, sm(body[59:63]) / 1e6, body[71]]
                        else:
                            m["grid"] = [tpl3]
                    if num == 1:
                        y, mo, d, hh, mi, ss = struct.unpack(">HBBBBB", body[12:19])
                        m["ref"] = f"{y:04d}-{mo:02d}-{d:02d}T{hh:02d}:{mi:02d}:{ss:02d}Z"
                    elif num == 4:
                        tpl = struct.unpack(">H", body[7:9])[0]; m["tpl4"] = tpl; m["param"] = [discipline, body[9], body[10]]
                        m["unit"] = body[17]; m["ftime"] = struct.unpack(">I", body[18:22])[0]
                        sc = struct.unpack(">b", body[23:24])[0]; val = struct.unpack(">I", body[24:28])[0]
                        m["level"] = [body[22], sc, val]
                        if tpl == 8 and len(body) >= 58:
                            m["stat"] = body[46]; m["range"] = [body[48], struct.unpack(">I", body[49:53])[0]]
                    elif num == 5:
                        m["npoints"] = struct.unpack(">I", body[5:9])[0]; m["tpl5"] = struct.unpack(">H", body[9:11])[0]
                    elif num == 6:
                        m["bitmap"] = body[5]
                p += ln
            if p != pos + total - 4:
                raise ValueError(f"sections of message at byte {pos} do not fill it exactly")
            if seen[:1] != [1] or seen[-2:] != [6, 7] or 4 not in seen or 5 not in seen:
                raise ValueError(f"unexpected section order {seen} in message at byte {pos}")
            msgs.append(m); pos += total
    return msgs


def inspect_grib2(path, scan=True, options=None):
    msgs = _scan_grib2(path)
    rows = [[m["offset"], m["length"], *m["param"], m["tpl4"], m["ftime"], m["unit"], *m["level"], m["tpl5"], m["npoints"], m["bitmap"],
             m["stat"], m["range"], m["ref"]] for m in msgs]
    triples = collections.Counter("%d.%d.%d" % tuple(m["param"]) for m in msgs)
    return {"message_count": len(msgs), "file_length_matches_messages": True, "all_end_7777": True,
            "reference_times_utc": sorted({m["ref"] for m in msgs}), "templates_4": dict(sorted(collections.Counter(m["tpl4"] for m in msgs).items())),
            "templates_5": dict(sorted(collections.Counter(m["tpl5"] for m in msgs).items())),
            "forecast_time_unit_pairs": sorted({(m["ftime"], m["unit"]) for m in msgs}), "statistical_processing_counts": dict(sorted(collections.Counter(
                "none" if m["stat"] is None else f"type{m['stat']}:{m['range'][1]}u{m['range'][0]}" for m in msgs).items())),
            "bitmap_indicators": sorted({m["bitmap"] for m in msgs}), "grid_points": sorted({m["npoints"] for m in msgs}),
            "grids": [dict(zip(("template", "ni", "nj", "lat_first", "lon_first", "lat_last", "lon_last", "scanning_mode"), g)) for g in sorted({tuple(m["grid"]) for m in msgs})],
            "level_types": sorted({m["level"][0] for m in msgs}), "parameter_triples_distinct": dict(sorted(triples.items())), "message_table_sha256": sha256_text(rows),
            "message_offsets_sha256": sha256_text([m["offset"] for m in msgs])}


def inspect_grib2_idx(path, scan=True, options=None):
    with open(path, "rb") as f:
        lines = f.read().decode("ascii").splitlines()                   # .idx files are small text (tens of kB)
    offsets, refs = [], set()
    for i, ln in enumerate(lines, 1):
        m = re.match(r"^(\d+):(\d+):d=(\d{4})(\d{2})(\d{2})(\d{2}):", ln)
        if not m or int(m[1]) != i or (offsets and int(m[2]) <= offsets[-1]):
            raise ValueError(f"index line {i} is not in the expected form (numbering, increasing byte offsets, d=YYYYMMDDHH)")
        offsets.append(int(m[2])); refs.add(f"{m[3]}-{m[4]}-{m[5]}T{m[6]}:00:00Z")
    return {"line_count": len(lines), "reference_times_utc": sorted(refs), "last_offset": offsets[-1] if offsets else None, "first_line": lines[0] if lines else None,
            "last_line": lines[-1] if lines else None}


# --------------------------------------------------------------------------------------------------------------------------------- CSV
def inspect_csv(path, scan=True, options=None):
    options = options or {}
    enc = options.get("encoding", "utf-8"); skip = options.get("skip_lines", 0); tcols = options.get("time_columns", []); ccols = options.get("count_columns", [])
    with open(path, "r", encoding=enc, newline="", errors="strict") as f:
        pre = [f.readline().rstrip("\r\n") for _ in range(skip)]
        rd = csv.reader(f); header = next(rd)
        idx = {c: header.index(c) for c in tcols + ccols if c in header}
        n = blank = ragged = 0; first = last = None; empty = [0] * len(header); counts = {c: collections.Counter() for c in ccols}
        for row in rd:
            if not row:
                blank += 1; continue
            n += 1
            if len(row) != len(header):
                ragged += 1
            for j, v in enumerate(row[:len(header)]):
                if v == "":
                    empty[j] += 1
            for c in ccols:
                if c in idx and idx[c] < len(row):
                    counts[c][row[idx[c]]] += 1
            if first is None:
                first = row
            last = row
    pick = lambda r: None if r is None else {c: r[idx[c]] for c in tcols if c in idx and idx[c] < len(r)}
    return {"encoding": enc, "skip_lines": skip, "preamble_first_line": pre[0] if pre else None, "columns": header, "n_columns": len(header), "n_rows": n, "n_blank_rows": blank,
            "n_ragged_rows": ragged, "empty_counts": dict(zip(header, empty)), "first_row_times": pick(first), "last_row_times": pick(last),
            "value_counts": {c: dict(sorted(v.items())) for c, v in counts.items()}}


# --------------------------------------------------------------------------------------------------------------------------------- SQLite
def inspect_sqlite(path, scan=True, options=None):
    """Read-only connection (mode=ro, not immutable). Samples are frozen snapshots; a changing database must be snapshotted with SQLite's backup API first."""
    options = options or {}
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' order by name")]
        schema = [list(r) for r in con.execute("select type,name,sql from sqlite_master order by type,name")]
        out = {"tables": tables, "schema_sha256": sha256_text(schema), "journal_mode": con.execute("PRAGMA journal_mode").fetchone()[0],
               "page_size": con.execute("PRAGMA page_size").fetchone()[0], "page_count": con.execute("PRAGMA page_count").fetchone()[0],
               "integrity_check": con.execute("PRAGMA integrity_check").fetchone()[0], "row_counts": {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables},
               "columns": {t: [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')] for t in tables}}
        probes = {}
        for p in options.get("probes", []):
            t, c = p["table"], p["column"]
            lo, hi, nn = con.execute(f'select min("{c}"), max("{c}"), count(distinct "{c}") from "{t}"').fetchone()
            probes[f"{t}.{c}"] = {"min": lo, "max": hi, "distinct": nn}
        out["probes"] = probes
        if scan:
            out["table_content_sha256"] = {t: _table_digest(con, t) for t in tables}
    finally:
        con.close()
    return out


def _table_digest(con, t):
    h = hashlib.sha256()
    cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
    order = ",".join(f'"{c}"' for c in cols)
    for row in con.execute(f'select {order} from "{t}" order by {order}'):
        h.update(json.dumps(row, separators=(",", ":"), allow_nan=False, default=str).encode()); h.update(b"\n")
    return h.hexdigest()


# --------------------------------------------------------------------------------------------------------------------------------- JSON
def _walk(o, path, acc):
    if isinstance(o, dict):
        if isinstance(o.get("time"), list) and o["time"] and all(isinstance(x, str) for x in o["time"]):
            acc["time_axes"].append({"path": path, "n": len(o["time"]), "first": o["time"][0], "last": o["time"][-1]})
        for k, v in o.items():
            if k in ("elevation", "utc_offset_seconds", "timezone", "timezone_abbreviation") and not isinstance(v, (dict, list)):
                acc["scalars"][k].add(v if not isinstance(v, float) else _num(v))
            _walk(v, f"{path}/{k}", acc)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _walk(v, f"{path}[]", acc)
    elif o is None:
        acc["nulls"] += 1
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        acc["numbers"] += 1


def inspect_json(path, scan=True, options=None, gz=False):
    opener = gzip.open if gz else open
    raw = hashlib.sha256(); n = 0; chunks = []
    with opener(path, "rb") as f:                           # gzip: CRC and length are checked as the stream is read to its end
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            raw.update(b); n += len(b)
            if n > JSON_MAX_BYTES:
                raise ValueError("JSON body larger than the in-memory limit")
            chunks.append(b)
    obj = json.loads(b"".join(chunks))
    acc = {"time_axes": [], "scalars": collections.defaultdict(set), "nulls": 0, "numbers": 0}
    _walk(obj, "", acc)
    axes = {}
    for a in acc["time_axes"]:
        axes.setdefault(a["path"], a)
    return {"decoded_bytes": n, "decoded_sha256": raw.hexdigest(), "top_level_keys": sorted(obj) if isinstance(obj, dict) else None,
            "n_numeric_values": acc["numbers"], "n_null_values": acc["nulls"], "time_axes": [axes[k] for k in sorted(axes)][:12],
            "scalar_values": {k: sorted(v, key=str) for k, v in sorted(acc["scalars"].items())}}


INSPECTORS = {"netcdf": inspect_netcdf, "grib2": inspect_grib2, "grib2-idx": inspect_grib2_idx, "csv": inspect_csv, "sqlite": inspect_sqlite,
              "json": inspect_json, "json.gz": lambda p, scan=True, options=None: inspect_json(p, scan, options, gz=True)}
SCAN_KEYS = ("data_scan", "data_scan_totals", "table_content_sha256")


def diff(a, b, path=""):
    """Paths where two JSON-like values differ (first few)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}/{k}: {'absent in manifest' if k not in a else 'absent in file'}")
            else:
                out += diff(a[k], b[k], f"{path}/{k}")
        return out
    return [] if canonical(a) == canonical(b) else [f"{path}: manifest {canonical(a)[:90]} != file {canonical(b)[:90]}"]


# --------------------------------------------------------------------------------------------------------------------------------- manifest
def _no_constant(c):
    raise ValueError(f"non-finite number {c} in the manifest")


def _no_duplicate_keys(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r} in a JSON object (the later value would silently win)")
        d[k] = v
    return d


def load_manifest(path):
    """Parse the manifest strictly: UTF-8, no NaN/Infinity, no duplicate keys. Raises OSError or ValueError (JSONDecodeError and UnicodeDecodeError are ValueErrors)."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f, parse_constant=_no_constant, object_pairs_hook=_no_duplicate_keys)


def _int(x):
    return type(x) is int


def _str_list(x):
    return isinstance(x, list) and all(isinstance(i, str) for i in x)


def _check_options(o):
    """Problems in a sample's inspector options (only the keys the inspectors read are checked; unknown keys are ignored)."""
    if not isinstance(o, dict):
        return ["options is not an object"]
    errs = [f"options.{k} is not a list of strings" for k in ("time_columns", "count_columns", "global_selected", "key_variables") if k in o and not _str_list(o[k])]
    if "encoding" in o and not isinstance(o["encoding"], str):
        errs.append("options.encoding is not a string")
    if "skip_lines" in o and not (_int(o["skip_lines"]) and o["skip_lines"] >= 0):
        errs.append("options.skip_lines is not a non-negative integer")
    if "probes" in o and not (isinstance(o["probes"], list) and all(isinstance(p, dict) and isinstance(p.get("table"), str) and isinstance(p.get("column"), str) for p in o["probes"])):
        errs.append("options.probes is not a list of {table, column} objects")
    return errs


def _check_index_metadata(lab, idx, grib):
    """The recorded values crosschecks() compares: the index's line_count and reference times, the GRIB2 file's message_count and reference times."""
    errs = []
    for who, s, key in ((lab, idx, "line_count"), (f"{lab} (companion {grib.get('id')})", grib, "message_count")):
        e = s.get("expected")
        if not isinstance(e, dict):
            continue                                   # reported already as "expected is not an object"
        if not (_int(e.get(key)) and e[key] >= 0):
            errs.append(f"{who}: expected.{key} is not a non-negative integer")
        if not _str_list(e.get("reference_times_utc")):
            errs.append(f"{who}: expected.reference_times_utc is not a list of strings")
    return errs


def check_manifest(m):
    """Structural problems in the manifest itself (empty list = fine). Never raises on malformed input: every field's type, the unique ids and paths, the checksums, sizes,
    portable paths and every cross-reference (index_of, coverage samples and tags) are checked before anything else uses them."""
    if not isinstance(m, dict):
        return ["the manifest is not a JSON object"]
    errs = []
    if not (_int(m.get("manifest_version")) and m["manifest_version"] == 1):
        errs.append("manifest_version must be the integer 1")
    samples = m.get("samples")
    if not isinstance(samples, list) or not samples:
        return errs + ["samples must be a non-empty list"]
    labels = []
    for i, s in enumerate(samples):
        labels.append(s["id"] if isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"] else f"samples[{i}]")
    good = [s for s in samples if isinstance(s, dict)]
    errs += [f"samples[{i}] is not an object" for i, s in enumerate(samples) if not isinstance(s, dict)]
    ids = [s["id"] for s in good if isinstance(s.get("id"), str) and s["id"]]
    errs += [f"duplicate sample id {i}" for i, c in sorted(collections.Counter(ids).items()) if c > 1]
    paths = [s["path"] for s in good if isinstance(s.get("path"), str)]
    errs += [f"two samples share the path {p}" for p, c in sorted(collections.Counter(paths).items()) if c > 1]
    by = {s["id"]: s for s in good if isinstance(s.get("id"), str) and s["id"]}
    for i, s in enumerate(samples):
        if not isinstance(s, dict):
            continue
        lab = labels[i]
        miss = [k for k in REQUIRED if k not in s]
        if miss:
            errs.append(f"{lab}: missing manifest fields {miss}")
        if "id" in s and not (isinstance(s["id"], str) and s["id"]):
            errs.append(f"{lab}: id is not a non-empty string")
        for k in ("source", "product"):
            if k in s and not (isinstance(s[k], str) and s[k]):
                errs.append(f"{lab}: {k} is not a non-empty string")
        if "format" in s and (not isinstance(s["format"], str) or s["format"] not in FORMATS):
            errs.append(f"{lab}: unknown format {s['format']!r}")
        if "sha256" in s and not (isinstance(s["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", s["sha256"])):
            errs.append(f"{lab}: sha256 is not 64 lowercase hex digits")
        if "size_bytes" in s and not (_int(s["size_bytes"]) and s["size_bytes"] >= 0):
            errs.append(f"{lab}: size_bytes is not a non-negative integer")
        if "path" in s:
            why = path_problem(s["path"])
            if why or s["path"].startswith("home/"):
                errs.append(f"{lab}: path is not portable: {s['path']!r}")
        for k in ("expected", "provenance", "evidence"):
            if k in s and not isinstance(s[k], dict):
                errs.append(f"{lab}: {k} is not an object")
        for k in ("tags", "limitations", "unknown"):
            if k in s and not _str_list(s[k]):
                errs.append(f"{lab}: {k} is not a list of strings")
        if "options" in s:
            errs += [f"{lab}: {e}" for e in _check_options(s["options"])]
        t = s.get("index_of")
        if t is not None:
            if not isinstance(t, str):
                errs.append(f"{lab}: index_of is not a string")
            elif t not in by:
                errs.append(f"{lab}: index_of refers to unknown sample {t}")
            elif t == s.get("id"):
                errs.append(f"{lab}: index_of refers to itself")
            else:
                if s.get("format") != "grib2-idx":
                    errs.append(f"{lab}: index_of is set but the format is not grib2-idx")
                if by[t].get("format") != "grib2":
                    errs.append(f"{lab}: index_of {t} is not a grib2 sample")
                errs += _check_index_metadata(lab, s, by[t])
    cov = m.get("coverage", {})
    if not isinstance(cov, dict):
        return errs + ["coverage is not an object"]
    for req, c in cov.items():
        if not isinstance(c, dict):
            errs.append(f"coverage {req}: not an object"); continue
        if c.get("status") not in ("covered", "partial", "gap"):
            errs.append(f"coverage {req}: bad status")
        if "reason" in c and not isinstance(c["reason"], str):
            errs.append(f"coverage {req}: reason is not a string")
        if c.get("status") in ("partial", "gap") and not (isinstance(c.get("reason"), str) and c["reason"]):
            errs.append(f"coverage {req}: {c.get('status')} needs a reason")
        sl = c.get("samples", [])
        if not _str_list(sl):
            errs.append(f"coverage {req}: samples is not a list of strings"); sl = []
        if c.get("status") in ("covered", "partial") and not sl:
            errs.append(f"coverage {req}: no supporting samples")
        for sid in sl:
            if sid not in by:
                errs.append(f"coverage {req}: unknown sample {sid}")
            elif _str_list(by[sid].get("tags")) and req not in by[sid]["tags"]:
                errs.append(f"coverage {req}: sample {sid} does not carry the tag")
    for i, s in enumerate(samples):
        if isinstance(s, dict) and _str_list(s.get("tags")):
            errs += [f"{labels[i]}: tag {t} is not a coverage requirement" for t in s["tags"] if t not in cov]
    return errs


def verify_sample(s, root, content=True, scan=True):
    """-> list of (code, detail); empty = pass. Codes: METADATA PATH MISSING NOT_FILE SIZE SHA256 CONTENT CONTENT_MISMATCH."""
    fails = []
    miss = [k for k in REQUIRED if k not in s]
    if miss:
        return [("METADATA", f"manifest entry lacks {miss}")]
    try:
        path = resolve_sample_path(root, s["path"])
    except SamplePathError as e:
        return [("PATH", str(e))]
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return [("MISSING", s["path"])]
    if not stat.S_ISREG(st.st_mode):
        return [("NOT_FILE", s["path"])]
    if st.st_size != s["size_bytes"]:
        fails.append(("SIZE", f"{st.st_size} bytes, manifest {s['size_bytes']}"))
    try:
        digest, n = sha256_file(path)
    except OSError as e:
        return fails + [("CONTENT", f"cannot read: {e}")]
    if digest != s["sha256"]:
        fails.append(("SHA256", f"{digest[:16]}... != manifest {s['sha256'][:16]}..."))
    if content:
        try:
            actual = INSPECTORS[s["format"]](path, scan=scan, options=s.get("options", {}))
            actual = json.loads(canonical(actual))             # same normal form as the manifest (string keys, lists)
            expected = s["expected"]
            if not scan:
                expected = {k: v for k, v in expected.items() if k not in SCAN_KEYS}
            d = diff(expected, {k: v for k, v in actual.items() if scan or k not in SCAN_KEYS})
        except Exception as e:                           # a damaged file may fail in any library; report it, never crash the run
            fails.append(("CONTENT", f"{type(e).__name__}: {str(e)[:160]}"))
        else:
            if d:
                fails.append(("CONTENT_MISMATCH", "; ".join(d[:3]) + (f" (+{len(d) - 3} more)" if len(d) > 3 else "")))
    return fails


def crosschecks(samples, root, results, selected=None, checks=None):
    """Relations between samples. `samples` is the COMPLETE manifest list; `selected` the ids verified in this run (None = all). A GFS .idx is the provider's index of the whole
    SOURCE file (hundreds of lines), not of the 27-45 message subset, so only the reference time and the line count must agree.
    Every index is checked against the manifest's record of its companion, and what that means is recorded in `checks` (list of dicts), never left implicit:
      performed                      both files were verified in this run and passed, then compared
      against_manifest_record_only   the companion was not selected: its FILE was not verified in this run; only the manifest records were compared
      not_performed                  the index or the (selected) companion failed its own checks, so comparing would prove nothing
    A companion that is not in the manifest at all is a METADATA failure (the manifest check rejects it earlier)."""
    by = {s["id"]: s for s in samples}
    sel = set(by) if selected is None else set(selected)
    checks = [] if checks is None else checks
    for s in samples:
        sid = s["id"]; t = s.get("index_of")
        if sid not in sel or not t:
            continue
        if t not in by:
            results.setdefault(sid, []).append(("METADATA", f"index_of refers to unknown sample {t}"))
            checks.append({"sample": sid, "companion": t, "status": "not_performed", "reason": "companion is not in the manifest"})
            continue
        if results.get(sid) or (t in sel and results.get(t)):
            who = sid if results.get(sid) else t
            checks.append({"sample": sid, "companion": t, "status": "not_performed", "reason": f"{who} failed its own checks"})
            continue
        a, b = s["expected"], by[t]["expected"]
        if a.get("reference_times_utc") != b.get("reference_times_utc") or a.get("line_count", 0) < b.get("message_count", 0):
            results.setdefault(sid, []).append(("CONTENT_MISMATCH", f"index reference time or size is inconsistent with its GRIB2 file {t}"))
        if t in sel:
            checks.append({"sample": sid, "companion": t, "status": "performed", "reason": "both files verified in this run"})
        else:
            checks.append({"sample": sid, "companion": t, "status": "against_manifest_record_only",
                           "reason": f"{t} was not selected: its file was NOT verified in this run; compared with its manifest record only"})
    return checks


def verify_manifest(m, root, only=None, content=True, scan=True, checks=None):
    samples = [s for s in m["samples"] if not only or s.get("id") in only]
    results = {s.get("id", "?"): verify_sample(s, root, content, scan) for s in samples}
    if content:
        crosschecks(m["samples"], root, results, {s.get("id") for s in samples}, checks)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST)); ap.add_argument("--root", default=None)
    ap.add_argument("--only", nargs="*", default=None); ap.add_argument("--no-content", action="store_true", help="size and SHA-256 only")
    ap.add_argument("--no-scan", action="store_true", help="skip the full data scans (structure and checksums only)"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = a.root or os.environ.get(ENV_ROOT) or str(REPO)
    try:
        m = load_manifest(a.manifest)
    except (OSError, ValueError, RecursionError) as e:
        print(f"ERROR: cannot read the manifest: {type(e).__name__}: {e}", file=sys.stderr); return 2
    try:
        errs = check_manifest(m)
    except Exception as e:                                # a defect in the check itself must still end as a clean manifest error, never a traceback
        errs = [f"the manifest check failed unexpectedly: {type(e).__name__}: {e}"]
    if errs:
        for e in errs:
            print(f"MANIFEST ERROR: {e}", file=sys.stderr)
        return 2
    if not os.path.isdir(root):
        print(f"ERROR: sample root is not a directory: {root}", file=sys.stderr); return 2
    if a.only:
        unknown = sorted(set(a.only) - {s["id"] for s in m["samples"]})
        if unknown:
            print(f"ERROR: unknown sample ids {unknown}", file=sys.stderr); return 2
    checks = []
    results = verify_manifest(m, root, a.only, content=not a.no_content, scan=not a.no_scan, checks=checks)
    failed = {k: v for k, v in results.items() if v}
    checks.sort(key=lambda c: (c["sample"], c["companion"]))
    kinds = collections.Counter(c["status"] for c in checks)
    partial = bool(a.only)
    if a.json:
        print(json.dumps({"samples": {k: [list(x) for x in v] for k, v in sorted(results.items())}, "passed": len(results) - len(failed), "failed": len(failed),
                          "selection": "partial (--only)" if partial else "complete manifest", "crosschecks": checks, "crosschecks_run": not a.no_content}, indent=1, sort_keys=True))
    else:
        for k in sorted(results):
            print(("FAIL " if results[k] else "PASS ") + k)
            for code, detail in results[k]:
                print(f"     {code}: {detail}")
        for c in checks:
            if c["status"] != "performed":
                print(f"NOTE {c['sample']} <-> {c['companion']}: cross-check {c['status'].replace('_', ' ')}: {c['reason']}")
        print(f"{len(results) - len(failed)} passed, {len(failed)} failed, {len(results)} samples (content {'checked' if not a.no_content else 'skipped'}; "
              "sizes and SHA-256 are the integrity evidence; size/mtime alone are not)")
        print(("selection: PARTIAL (--only): samples not selected were not verified; " if partial else "selection: complete manifest; ") +
              ("cross-checks: not run (--no-content)" if a.no_content else f"cross-checks: {kinds['performed']} performed, {kinds['against_manifest_record_only']} against the manifest record only "
               f"(companion not verified in this run), {kinds['not_performed']} not performed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
