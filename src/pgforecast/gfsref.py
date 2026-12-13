"""NOAA GFS reference collection: request specification and independent delivery verification (historical integrity Stage 5, TODO 45; local development only).

The collection itself (2026-12-09; `scripts/gfs_reference/`) stored, per cycle (00/06/12/18 UTC) and step (anl, f000..f006), the GLOBAL subset of the approved GRIB2
messages byte for byte as published by NOAA (`staging/gfs.YYYYMMDD/CC/gfs.tCCz.pgrb2.0p25.<step>.sub.grb2`), the provider's own index of the whole source file
(`.sub.grb2.idx`), one manifest line per file (`manifest.jsonl`) and one lossless regional NetCDF per cycle (`netcdf/gfs.YYYYMMDD/gfs.tCCz.regional.nc`).

This module re-derives what SHOULD have been delivered and compares it with what IS on disk, independently of the collector's own checks:
  * request specification: the approved fields (design/data_foundation.md B; identical to the collector's WANT list, a test compares them), the fields every step must
    have, the steps and cycles, the GRIB2 parameter code of every field and the level each field name means (EXPECTED_LEVEL);
  * the expected selection of each file is recomputed from the STORED provider index (rows whose `VAR:LEVEL:` is requested, in index order, byte length = next offset
    minus this offset, the last row ending at the source size the manifest recorded); the subset must contain exactly those messages, in that order, with those
    lengths (a missing, extra, duplicated, reordered or truncated message is detected; a field the index lacks is a request-versus-delivery gap);
  * every GRIB2 message is parsed section by section (pure Python, data section skipped; no ecCodes needed): parameter triple, level type and value, reference time
    and its significance, forecast time and unit, statistical processing (type, length, end of interval), grid template, size, corner points, increments and
    scanning mode, number of points, number of data values against the bitmap, data representation template;
  * the manifest's own per-message records, checksums (file and index, SHA-256 via integrity.sha256_file), sizes and URL;
  * each converted NetCDF: global provenance attributes, coordinates, one variable per source message with matching source file, checksum, message index and the
    GRIB keys the conversion copied (header attributes only: the exact value comparison is scripts/gfs_reference/verify_cycle.py, which needs ecCodes).

Evidence classes in the report (design/data_foundation.md H1): PROVIDER = carried by NOAA's bytes or HTTP headers as recorded; VERIFIED = checked by this run;
INFERRED = an interpretation (stated as such); UNKNOWN = not established. Nothing here contacts NOAA or changes a file: read-only.
"""
import datetime as dt, json, os, re, stat
from pathlib import Path

from .integrity import sha256_file, path_problem
from . import timeprov

# ---- approved request specification (the collector's field list, scripts/gfs_reference/fetch_gfs_ref.py WANT; tests check they are identical) ----
PL = [f"{v}:{l} mb:" for v in ("UGRD", "VGRD", "TMP", "RH", "HGT") for l in (900, 850, 800, 700)]
SF = ["UGRD:10 m above ground:", "VGRD:10 m above ground:", "GUST:surface:", "TMP:2 m above ground:", "DPT:2 m above ground:",
      "APCP:surface:", "PRATE:surface:", "CAPE:surface:", "CIN:surface:", "DSWRF:surface:", "HPBL:surface:", "SHTFL:surface:",
      "LHTFL:surface:", "LCDC:low cloud layer:", "MCDC:middle cloud layer:", "HCDC:high cloud layer:", "PRES:surface:",
      "PRMSL:mean sea level:", "LFTX:surface:", "4LFTX:surface:"]
WANT = frozenset(PL + SF)
STEPS = ["anl"] + [f"f{n:03d}" for n in range(7)]
CYCLES = ["00", "06", "12", "18"]
STAT_FIELDS = {"APCP:surface:": "acc", "DSWRF:surface:": "ave", "SHTFL:surface:": "ave", "LHTFL:surface:": "ave", "PRATE:surface:": "ave"}
TRIPLE = {"UGRD": (0, 2, 2), "VGRD": (0, 2, 3), "TMP": (0, 0, 0), "DPT": (0, 0, 6), "SHTFL": (0, 0, 11), "LHTFL": (0, 0, 10),
          "RH": (0, 1, 1), "PRATE": (0, 1, 7), "APCP": (0, 1, 8), "GUST": (0, 2, 22), "PRES": (0, 3, 0), "PRMSL": (0, 3, 1),
          "HGT": (0, 3, 5), "HPBL": (0, 3, 196), "CAPE": (0, 7, 6), "CIN": (0, 7, 7), "LFTX": (0, 7, 192), "4LFTX": (0, 7, 193),
          "DSWRF": (0, 4, 192), "LCDC": (0, 6, 3), "MCDC": (0, 6, 4), "HCDC": (0, 6, 5)}
# Level named by the index text -> GRIB2 first fixed surface (type, scale factor, scaled value); None = the value is not checked (code tables: WMO 4.5, NCEP local 214/224/234)
EXPECTED_LEVEL = {"mb": lambda hpa: (100, 0, hpa * 100), "2 m above ground": (103, 0, 2), "10 m above ground": (103, 0, 10), "surface": (1, None, None),
                  "mean sea level": (101, None, None), "low cloud layer": (214, None, None), "middle cloud layer": (224, None, None), "high cloud layer": (234, None, None)}
GRID = dict(template=0, ni=1440, nj=721, la1=90000000, lo1=0, la2=-90000000, lo2=359750000, di=250000, dj=250000, scan=0)
NPOINTS = GRID["ni"] * GRID["nj"]
AREA = dict(north=-20.0, south=-50.0, west=110.0, east=160.0, nlat=121, nlon=201)
STAT_TYPE = {"acc": 1, "ave": 0}                                        # WMO code table 4.10
# Analysis versus forecast identity carried by the provider's bytes (section 1 octets 12 and 21, section 4 octet 12), as observed: the 'anl' file says
# reference significance 0 (analysis), processed data type 0 (analysis), generating process 0 (analysis); f000..f006 say 1 (start of forecast), 1 (forecast), 2 (forecast).
PRODUCT_IDENTITY = {"anl": (0, 0, 0)}
FORECAST_IDENTITY = (1, 1, 2)

# ---- approved collection coverage (independent of the manifest; review round 1 finding A) ----
# The collection was approved and run as 19 historical comparison days plus the recent days 2026-11-22..2026-12-08, all four cycles of each day
# (design/data_foundation.md B and D5: "19 historical + 17 recent days, 144 cycles"). Sources: the historical days as selected on 2026-12-09
# (data/raw/gfs_reference/historical_days.txt, a recorded collector file, and scripts/gfs_reference/history/run_historical.sh); the recent days from the run
# records (run_A.log "days 2026-11-22..", scripts/gfs_reference/history/finish_recent.sh "fetch 2026-12-08 only"). Nothing here is read from the manifest,
# so a manifest that lost whole cycles (or every line) cannot shrink what a full verification expects.
HISTORICAL_DAYS = ("20251026", "20251107", "20251109", "20251121", "20251123", "20251221", "20251225", "20260119", "20260125", "20260220",
                   "20260309", "20260327", "20260408", "20260412", "20260519", "20260609", "20260704", "20260714", "20260724")
RECENT_DAYS = tuple(f"{dt.date(2026, 11, 22) + dt.timedelta(days=i):%Y%m%d}" for i in range(17))          # 2026-11-22 .. 2026-12-08
APPROVED_CYCLES = tuple(f"{d}/{c}" for d in sorted(HISTORICAL_DAYS + RECENT_DAYS) for c in CYCLES)       # 36 days x 4 = 144
CYCLE_RE = re.compile(r"\d{8}/(00|06|12|18)")


def historical_days_record(root):
    """The days listed in <root>/historical_days.txt (the collector's own record: comment lines, then '<cell> YYYY-MM-DD' per line), or None if absent."""
    p = Path(root) / "historical_days.txt"
    try: text = p.read_text()
    except FileNotFoundError: return None
    out = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"): continue
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})\s*$", line)
        out.append(f"{m.group(1)}{m.group(2)}{m.group(3)}" if m else f"UNREADABLE:{line.strip()[:40]}")
    return sorted(out)


def expected_fields(step):
    """Fields every file of `step` must offer (the collector's expected_fields, unchanged): anl has no 10 m wind, 2 m values, HPBL, cloud or gust; anl and f000 have
    no accumulated or averaged fields."""
    exp = set(PL) | {"UGRD:10 m above ground:", "VGRD:10 m above ground:", "TMP:2 m above ground:", "DPT:2 m above ground:",
                     "CAPE:surface:", "CIN:surface:", "HPBL:surface:", "LCDC:low cloud layer:", "MCDC:middle cloud layer:",
                     "HCDC:high cloud layer:", "PRES:surface:", "PRMSL:mean sea level:", "LFTX:surface:", "4LFTX:surface:"}
    if step != "anl":
        exp |= {"GUST:surface:"}
    if step not in ("anl", "f000"):
        exp |= {"APCP:surface:", "DSWRF:surface:", "SHTFL:surface:", "LHTFL:surface:", "PRATE:surface:"}
    if step == "anl":
        exp -= {"UGRD:10 m above ground:", "VGRD:10 m above ground:", "TMP:2 m above ground:", "DPT:2 m above ground:",
                "HPBL:surface:", "LCDC:low cloud layer:", "MCDC:middle cloud layer:", "HCDC:high cloud layer:"}
    return exp


def observed_structure(step):
    """{(key, label): count} the provider index offered for every one of the 144 cycles collected 2026-12-09 (LOCALLY OBSERVED, not a provider guarantee; one
    structure per step, no exception). anl: the anl fields plus PRATE, all labelled 'anl'; f000: every expected field plus PRATE, labelled 'anl'; fN (N >= 1):
    instantaneous 'N hour fcst' for every expected field, except APCP (two '0-N hour acc fcst', no instant), DSWRF/SHTFL/LHTFL ('0-N hour ave fcst' only),
    and PRATE and LCDC/MCDC/HCDC (one 'N hour fcst' and one '0-N hour ave fcst'). A difference is reported as UNEXPECTED_STRUCTURE."""
    if step in ("anl", "f000"): return {(k, "anl"): 1 for k in expected_fields(step) | {"PRATE:surface:"}}
    n = step_hours(step); out = {}
    for k in expected_fields(step):
        if k == "APCP:surface:": out[(k, f"0-{n} hour acc fcst")] = 2
        elif k in ("DSWRF:surface:", "SHTFL:surface:", "LHTFL:surface:"): out[(k, f"0-{n} hour ave fcst")] = 1
        else:
            out[(k, f"{n} hour fcst")] = 1
            if k in ("PRATE:surface:", "LCDC:low cloud layer:", "MCDC:middle cloud layer:", "HCDC:high cloud layer:"): out[(k, f"0-{n} hour ave fcst")] = 1
    return out


def step_hours(step):
    return 0 if step in ("anl", "f000") else int(step[1:])


# ---- provider index (.idx) ----
IDX_RE = re.compile(r"^(\d+):(\d+):d=(\d{10}):([^:]+):([^:]+):([^:]*):(.*)$")


def parse_idx(text):
    """[(row number, offset, 'YYYYMMDDHH', 'VAR:LEVEL:', label)]; raises ValueError on a malformed line or non-increasing rows/offsets."""
    rows = []
    for i, line in enumerate(text.splitlines(), 1):
        m = IDX_RE.match(line)
        if not m: raise ValueError(f"index line {i} malformed: {line[:80]!r}")
        n, off = int(m.group(1)), int(m.group(2))
        if n != i: raise ValueError(f"index line {i} carries row number {n}")
        if rows and off <= rows[-1][1]: raise ValueError(f"index line {i}: offset {off} does not increase")
        rows.append((n, off, m.group(3), f"{m.group(4)}:{m.group(5)}:", m.group(6)))
    if not rows: raise ValueError("index is empty")
    return rows


def expected_selection(rows, source_size):
    """The messages a byte-range request for WANT must deliver, in index order: [(key, label, length, reference 'YYYYMMDDHH')]."""
    ends = [r[1] for r in rows[1:]] + [source_size]
    return [(k, lab, end - off, d) for (n, off, d, k, lab), end in zip(rows, ends) if k in WANT]


# ---- GRIB2 sections (pure Python; WMO FM 92 GRIB edition 2) ----
def _u(b, i, n): return int.from_bytes(b[i:i + n], "big")


def _s(b, i, n):
    """GRIB2 signed integer: sign-magnitude (most significant bit = sign), NOT two's complement."""
    v = _u(b, i, n); top = 1 << (8 * n - 1)
    return -(v & (top - 1)) if v & top else v


def _missing(b, i, n): return all(x == 0xFF for x in b[i:i + n])


def read_messages(path):
    """Parse every GRIB2 message of `path` without reading data sections into memory (they are skipped by seek; a bitmap section is read to count its bits).
    Returns [dict] (one per message). Raises ValueError on any structural fault: a header that is not 'GRIB' edition 2, a length past the end of the file,
    a missing '7777' end marker, sections that do not add up, or a required section (1, 3, 4, 5, 6, 7) absent."""
    out = []
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        pos = 0
        while pos < size:
            f.seek(pos); h = f.read(16)
            if len(h) < 16 or h[:4] != b"GRIB" or h[7] != 2: raise ValueError(f"no GRIB2 header at byte {pos}")
            total = _u(h, 8, 8)
            if total < 20 or pos + total > size: raise ValueError(f"message at byte {pos}: length {total} runs past the end of the file ({size} bytes)")
            f.seek(pos + total - 4)
            if f.read(4) != b"7777": raise ValueError(f"message at byte {pos}: no '7777' end marker")
            m = {"offset": pos, "length": total, "discipline": h[6], "sections": []}
            p = pos + 16
            while p < pos + total - 4:
                f.seek(p); hd = f.read(5)
                if len(hd) < 5: raise ValueError(f"message at byte {pos}: truncated section header")
                sl, sn = _u(hd, 0, 4), hd[4]
                if sl < 5 or p + sl > pos + total - 4: raise ValueError(f"message at byte {pos}: section {sn} length {sl} does not fit")
                m["sections"].append(sn)
                if sn in (1, 3, 4, 5):
                    f.seek(p); body = f.read(min(sl, 4096)); _section(m, sn, body)
                elif sn == 6:
                    f.seek(p + 5); ind = f.read(1)[0]; m["bitmap_indicator"] = ind
                    if ind == 0:
                        bits = f.read(sl - 6); m["bitmap_set_bits"] = int.from_bytes(bits, "big").bit_count(); m["bitmap_bits"] = 8 * len(bits)
                p += sl
            if p != pos + total - 4: raise ValueError(f"message at byte {pos}: sections do not add up to the message length")
            for need in (1, 3, 4, 5, 6, 7):
                if need not in m["sections"]: raise ValueError(f"message at byte {pos}: section {need} missing (found {m['sections']})")
            out.append(m); pos += total
    return out


def _section(m, sn, b):
    if sn == 1:
        m.update(centre=_u(b, 5, 2), subcentre=_u(b, 7, 2), ref_significance=b[11],
                 reference=dt.datetime(_u(b, 12, 2), b[14], b[15], b[16], b[17], b[18], tzinfo=dt.UTC), production_status=b[19], processed_data_type=b[20])
    elif sn == 3:
        m.update(npoints=_u(b, 6, 4), grid_template=_u(b, 12, 2))
        if m["grid_template"] == 0:
            m["grid"] = dict(template=0, ni=_u(b, 30, 4), nj=_u(b, 34, 4), la1=_s(b, 46, 4), lo1=_s(b, 50, 4), la2=_s(b, 55, 4), lo2=_s(b, 59, 4),
                             di=_u(b, 63, 4), dj=_u(b, 67, 4), scan=b[71])
    elif sn == 4:
        t = _u(b, 7, 2); m.update(template4=t, category=b[9], number=b[10])
        if t in (0, 8):
            m.update(generating_process_type=b[11], time_unit=b[17], forecast_time=_u(b, 18, 4), level_type=b[22],
                     level_scale=None if _missing(b, 23, 1) else _s(b, 23, 1), level_value=None if _missing(b, 24, 4) else _s(b, 24, 4), level2_type=b[28])
        if t == 8:
            n = b[41]
            m.update(interval_end=dt.datetime(_u(b, 34, 2), b[36], b[37], b[38], b[39], b[40], tzinfo=dt.UTC), n_ranges=n,
                     stat_type=b[46], range_unit=b[48], range_length=_u(b, 49, 4))
    elif sn == 5:
        m.update(ndata=_u(b, 5, 4), template5=_u(b, 9, 2))


def valid_time(msg):
    """Valid time of a message: reference + forecast time for an instant (template 4.0, hours), the END of the statistical interval for template 4.8."""
    if msg.get("template4") == 8: return msg["interval_end"]
    if msg.get("time_unit") != 1: return None                                  # only hours (code table 4.4 value 1) are expected
    return msg["reference"] + dt.timedelta(hours=msg["forecast_time"])


# ---- verification ----
def _f(findings, code, where, detail): findings.append({"code": code, "where": where, "detail": detail})


def load_manifest(root):
    """(records by key, findings). Every line must be a JSON object with a unique key; a repeated key, a malformed line or a status other than 'ok' is a finding."""
    findings, recs = [], {}
    p = Path(root) / "manifest.jsonl"
    try: lines = p.read_text().splitlines()
    except OSError as e: _f(findings, "MANIFEST_UNREADABLE", "manifest.jsonl", type(e).__name__); return recs, findings
    for i, line in enumerate(lines, 1):
        try: r = json.loads(line)
        except ValueError: _f(findings, "MANIFEST_MALFORMED", f"manifest.jsonl:{i}", "not JSON"); continue
        if not isinstance(r, dict) or not isinstance(r.get("key"), str) or not re.fullmatch(r"\d{8}/(00|06|12|18)/(anl|f00[0-6])", r.get("key", "")):
            _f(findings, "MANIFEST_MALFORMED", f"manifest.jsonl:{i}", "no valid key"); continue
        if r["key"] in recs: _f(findings, "DUPLICATE_KEY", f"manifest.jsonl:{i}", f"{r['key']} recorded more than once"); continue
        if r.get("status") != "ok": _f(findings, "STATUS_NOT_OK", f"manifest.jsonl:{i}", f"{r['key']} status {r.get('status')!r}")
        recs[r["key"]] = r
    return recs, findings


def _safe_file(root, rel, findings, where, code_missing="MISSING_FILE"):
    why = path_problem(rel) if isinstance(rel, str) else "not a string"
    if why: _f(findings, "PATH_UNSAFE", where, why); return None
    cur = Path(root)
    for i, part in enumerate(rel.split("/")):
        cur = cur / part
        try: st = os.lstat(cur)
        except FileNotFoundError: _f(findings, code_missing, where, rel); return None
        except NotADirectoryError: _f(findings, "PATH_UNSAFE", where, f"a component of {rel} is not a directory"); return None
        if stat.S_ISLNK(st.st_mode): _f(findings, "PATH_UNSAFE", where, f"symbolic link in {rel}"); return None
    if not stat.S_ISREG(st.st_mode): _f(findings, "PATH_UNSAFE", where, f"{rel} is not a regular file"); return None
    return cur


def _level_ok(key, msg):
    lev = key.split(":")[1]
    if lev.endswith(" mb"): want = EXPECTED_LEVEL["mb"](int(lev.split()[0]))
    else: want = EXPECTED_LEVEL.get(lev)
    if want is None: return f"level {lev!r} not in the specification"
    t, sc, val = want
    got = (msg.get("level_type"), msg.get("level_scale"), msg.get("level_value"))
    if got[0] != t or (sc is not None and got[1] != sc) or (val is not None and got[2] != val): return f"level {lev!r}: expected type {t} scale {sc} value {val}, found {got}"
    return None


def verify_file(root, key, rec, full_hash=True):
    """Verify one manifest record against its files and the request specification. Returns (findings, parsed messages)."""
    findings, where = [], key
    day, cyc, step = key.split("/")
    name = f"gfs.t{cyc}z.pgrb2.0p25.{step}"
    want_path = f"staging/gfs.{day}/{cyc}/{name}.sub.grb2"
    if rec.get("path") != want_path: _f(findings, "PATH_MISMATCH", where, f"manifest path {rec.get('path')!r}, expected {want_path!r}")
    want_url = f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{day}/{cyc}/atmos/{name}"
    if rec.get("url") != want_url: _f(findings, "URL_MISMATCH", where, f"{rec.get('url')!r}")
    if rec.get("warnings"): _f(findings, "WARNINGS_RECORDED", where, f"the collector recorded warnings: {rec['warnings']}")
    for k in ("size", "source_size", "n_messages"):
        if type(rec.get(k)) is not int or rec[k] < 0: _f(findings, "MANIFEST_MALFORMED", where, f"{k} not a non-negative integer"); return findings, []
    gp = _safe_file(root, want_path, findings, where)
    ip = _safe_file(root, want_path + ".idx", findings, where, code_missing="IDX_MISSING")
    if gp is None: return findings, []
    size = os.path.getsize(gp)
    if size != rec["size"]: _f(findings, "SIZE_MISMATCH", where, f"file {size} bytes, manifest {rec['size']}")
    if full_hash:
        h, _ = sha256_file(gp)
        if h != rec.get("sha256"): _f(findings, "SHA256_MISMATCH", where, "GRIB2 subset differs from the checksum recorded at collection")
    sel = None
    if ip is not None:
        raw = ip.read_bytes()
        if full_hash and sha256_file(ip)[0] != rec.get("idx_sha256"): _f(findings, "IDX_SHA256_MISMATCH", where, "index differs from the checksum recorded at collection")
        try:
            rows = parse_idx(raw.decode("ascii"))
            sel = expected_selection(rows, rec["source_size"])
        except (ValueError, UnicodeDecodeError) as e: _f(findings, "IDX_MALFORMED", where, str(e)[:200])
    want_ref = f"{day}{cyc}"
    if sel is not None:
        if rows[-1][1] >= rec["source_size"]: _f(findings, "IDX_MALFORMED", where, "last index offset not below the recorded source size")
        for k, lab, n, d in sel:
            if d != want_ref: _f(findings, "IDX_REFERENCE_TIME", where, f"{k} d={d}, cycle {want_ref}")
            if n <= 0: _f(findings, "IDX_MALFORMED", where, f"{k}: non-positive byte length")
        got = [k for k, *_ in sel]
        for k in sorted(expected_fields(step) - set(got)): _f(findings, "REQUESTED_FIELD_ABSENT", where, f"{k} not offered by the source index")
        have = {}
        for k, lab, *_ in sel: have[(k, lab)] = have.get((k, lab), 0) + 1
        obs = observed_structure(step)
        for kl in sorted(set(have) | set(obs)):
            if have.get(kl, 0) != obs.get(kl, 0): _f(findings, "UNEXPECTED_STRUCTURE", where, f"{kl[0]} {kl[1]!r}: offered {have.get(kl, 0)} time(s), observed structure {obs.get(kl, 0)}")
        for k in sorted(STAT_FIELDS):
            if step not in ("anl", "f000") and not any(kk == k and lab == f"0-{step_hours(step)} hour {STAT_FIELDS[k]} fcst" for kk, lab, *_ in sel):
                _f(findings, "STATISTICAL", where, f"{k}: no '0-{step_hours(step)} hour {STAT_FIELDS[k]} fcst' message in the index")
    try: msgs = read_messages(gp)
    except ValueError as e: _f(findings, "STRUCTURE", where, str(e)[:200]); return findings, []
    recm = rec.get("messages") if isinstance(rec.get("messages"), list) else []
    if len(msgs) != rec["n_messages"] or len(recm) != rec["n_messages"]:
        _f(findings, "MESSAGE_COUNT", where, f"file {len(msgs)} messages, manifest n_messages {rec['n_messages']}, manifest records {len(recm)}")
    if sel is not None and len(msgs) != len(sel): _f(findings, "MESSAGE_COUNT", where, f"file {len(msgs)} messages, provider index selection {len(sel)}")
    ref_dt = dt.datetime.strptime(want_ref, "%Y%m%d%H").replace(tzinfo=dt.UTC)
    for i, m in enumerate(msgs):
        w = f"{where} message {i}"
        exp = sel[i] if sel is not None and i < len(sel) else None
        r = recm[i] if i < len(recm) and isinstance(recm[i], dict) else {}
        key_i = exp[0] if exp else r.get("key")
        m["key"], m["label"] = key_i, exp[1] if exp else r.get("label")
        if not isinstance(key_i, str) or key_i not in WANT:
            _f(findings, "UNEXPECTED_MESSAGE", w, "a message neither the provider index selection nor the manifest accounts for; its identity is not checked"); continue
        if exp and m["length"] != exp[2]: _f(findings, "MESSAGE_LENGTH", w, f"{key_i}: {m['length']} bytes in the file, provider index range {exp[2]}")
        if r:
            if (r.get("key"), r.get("label"), r.get("offset"), r.get("length")) != (m["key"], m["label"], m["offset"], m["length"]):
                _f(findings, "MANIFEST_MESSAGE_MISMATCH", w, f"manifest {r.get('key')}/{r.get('label')}/{r.get('offset')}/{r.get('length')}, file {m['key']}/{m['label']}/{m['offset']}/{m['length']}")
            if list(r.get("triple") or []) != [m["discipline"], m["category"], m["number"]] or r.get("template4") != m["template4"] or r.get("template5") != m["template5"]:
                _f(findings, "MANIFEST_MESSAGE_MISMATCH", w, "parameter or template recorded in the manifest differs from the file")
        trip = TRIPLE.get(key_i.split(":")[0])
        if trip != (m["discipline"], m["category"], m["number"]): _f(findings, "PARAMETER", w, f"{key_i}: GRIB2 parameter {(m['discipline'], m['category'], m['number'])}, specification {trip}")
        why = _level_ok(key_i, m)
        if why: _f(findings, "LEVEL", w, why)
        if m.get("reference") != ref_dt: _f(findings, "REFERENCE_TIME", w, f"reference {m.get('reference')}, cycle {ref_dt:%Y-%m-%dT%HZ}")
        ident = (m.get("ref_significance"), m.get("processed_data_type"), m.get("generating_process_type"))
        if ident != PRODUCT_IDENTITY.get(step, FORECAST_IDENTITY) or m.get("centre") != 7 or m.get("production_status") != 0:
            _f(findings, "PRODUCT_IDENTITY", w, f"(significance, processed type, generating process) {ident}, centre {m.get('centre')}, status {m.get('production_status')}; "
               f"expected {PRODUCT_IDENTITY.get(step, FORECAST_IDENTITY)}, centre 7 (NCEP), status 0 (operational)")
        h = step_hours(step)
        stat_lab = m["label"] or ""
        if m.get("template4") == 8:
            kind = stat_lab.split()[2] if len(stat_lab.split()) > 2 else None
            if (m.get("n_ranges") != 1 or m.get("stat_type") != STAT_TYPE.get(kind) or m.get("range_unit") != 1 or m.get("range_length") != h or m.get("forecast_time") != 0
                    or m.get("interval_end") != ref_dt + dt.timedelta(hours=h) or m.get("time_unit") != 1):
                _f(findings, "STATISTICAL", w, f"{key_i} {stat_lab!r}: template 4.8 type {m.get('stat_type')} length {m.get('range_length')} unit {m.get('range_unit')} start {m.get('forecast_time')} end {m.get('interval_end')}")
        elif m.get("template4") == 0:
            if " acc " in stat_lab or " ave " in stat_lab: _f(findings, "STATISTICAL", w, f"{key_i} {stat_lab!r} labelled statistical but template 4.0")
            if m.get("time_unit") != 1 or m.get("forecast_time") != h: _f(findings, "FORECAST_TIME", w, f"{key_i}: forecast time {m.get('forecast_time')} unit {m.get('time_unit')}, step {step}")
        else: _f(findings, "TEMPLATE", w, f"product definition template 4.{m.get('template4')} not expected")
        if m.get("grid") != GRID or m.get("npoints") != NPOINTS: _f(findings, "GRID", w, f"grid {m.get('grid')} points {m.get('npoints')}")
        bi = m.get("bitmap_indicator")
        if bi == 255:
            if m.get("ndata") != m.get("npoints"): _f(findings, "NDATA", w, f"no bitmap, but {m.get('ndata')} data values for {m.get('npoints')} points")
        elif bi == 0:
            if m.get("bitmap_set_bits") != m.get("ndata") or m.get("ndata", 0) > m.get("npoints", 0) or m.get("bitmap_bits", 0) < m.get("npoints", 0):
                _f(findings, "BITMAP", w, f"bitmap with {m.get('bitmap_set_bits')} set bits for {m.get('ndata')} data values and {m.get('npoints')} points")
        else: _f(findings, "BITMAP", w, f"bitmap indicator {bi} (only 255 = none and 0 = present are expected)")
        if m.get("template5") != 3: _f(findings, "TEMPLATE", w, f"data representation template 5.{m.get('template5')} (5.3 expected)")
    if sel is not None:
        seen = [(m["offset"], m["length"]) for m in msgs]
        if len(set(seen)) != len(seen): _f(findings, "DUPLICATE_MESSAGE", where, "the same byte range appears twice")
    return findings, msgs


def _nc_coords_expected():
    lat = [AREA["north"] - 0.25 * i for i in range(AREA["nlat"])]; lon = [AREA["west"] + 0.25 * i for i in range(AREA["nlon"])]
    return lat, lon


def verify_netcdf(root, day, cyc, recs, parsed, ncdir=None):
    """Header-level verification of one converted cycle (netCDF4, no value decoding). `parsed` = {step: messages from verify_file}."""
    import netCDF4                                                            # project dependency; imported here so the GRIB2 checks work without it
    findings, where = [], f"netcdf {day}/{cyc}"
    rel = f"gfs.{day}/gfs.t{cyc}z.regional.nc"
    p = _safe_file(Path(ncdir) if ncdir else Path(root) / "netcdf", rel, findings, where, code_missing="NETCDF_MISSING")
    if p is None: return findings
    try: nc = netCDF4.Dataset(p)
    except OSError as e: _f(findings, "NETCDF_UNREADABLE", where, type(e).__name__); return findings
    try:
        nc.set_auto_maskandscale(False)
        ga = {k: nc.getncattr(k) for k in nc.ncattrs()}
        if ga.get("cycle") != f"{day}T{cyc}00Z": _f(findings, "NETCDF_ATTR", where, f"cycle attribute {ga.get('cycle')!r}")
        try: srcsha = json.loads(ga.get("source_sha256_by_step", "null"))
        except ValueError: srcsha = None
        if srcsha != {s: recs[f"{day}/{cyc}/{s}"].get("sha256") for s in STEPS}: _f(findings, "NETCDF_SOURCE", where, "source_sha256_by_step differs from the manifest checksums")
        nmsg = sum(len(parsed.get(s, [])) for s in STEPS)
        if ga.get("n_messages") != nmsg: _f(findings, "NETCDF_ATTR", where, f"n_messages {ga.get('n_messages')} for {nmsg} source messages")
        lat_e, lon_e = _nc_coords_expected()
        if "lat" not in nc.variables or "lon" not in nc.variables or list(nc["lat"][:]) != lat_e or list(nc["lon"][:]) != lon_e:
            _f(findings, "NETCDF_COORDS", where, "lat/lon differ from the 0.25 degree grid 20-50S 110-160E (north to south, west to east)")
        bysrc, names = {}, [v for v in nc.variables if v not in ("lat", "lon")]
        for v in names:
            var = nc[v]; a = {k: var.getncattr(k) for k in var.ncattrs()}
            k = (a.get("source_file"), a.get("source_message_index"))
            if k in bysrc: _f(findings, "NETCDF_VARIABLES", where, f"{v} and {bysrc[k][0]} claim the same source message {k}")
            bysrc[k] = (v, a, var.dimensions, var.shape)
        for s in STEPS:
            r = recs[f"{day}/{cyc}/{s}"]; fname = os.path.basename(r["path"])
            for i, m in enumerate(parsed.get(s, [])):
                w = f"{where} {s} message {i}"
                got = bysrc.pop((fname, i), None)
                if got is None: _f(findings, "NETCDF_VARIABLES", w, "no variable for this source message"); continue
                v, a, dims, shape = got
                if dims != ("lat", "lon") or shape != (AREA["nlat"], AREA["nlon"]): _f(findings, "NETCDF_VARIABLES", w, f"{v}: dimensions {dims} {shape}")
                if not v.startswith(f"{s}__"): _f(findings, "NETCDF_VARIABLES", w, f"{v}: name does not start with the step {s}")
                vt = valid_time(m)
                want = {"source_sha256": r.get("sha256"), "idx_key": m["key"], "idx_label": m["label"], "source_message_offset_in_subset": m["offset"],
                        "source_message_length": m["length"], "discipline": m["discipline"], "parameterCategory": m["category"], "parameterNumber": m["number"],
                        "dataDate": int(f"{m['reference']:%Y%m%d}"), "dataTime": int(f"{m['reference']:%H%M}"), "numberOfDataPoints": m["npoints"],
                        "Ni": GRID["ni"], "Nj": GRID["nj"], "productDefinitionTemplateNumber": m["template4"], "scaledValueOfFirstFixedSurface": m["level_value"],
                        "reference_time_utc": f"{m['reference']:%Y%m%dT%H%M%S}Z", "valid_time_utc": f"{vt:%Y%m%dT%H%M%S}Z" if vt else None,
                        "validityDate": int(f"{vt:%Y%m%d}") if vt else None, "validityTime": int(f"{vt:%H%M}") if vt else None}
                if m["template4"] == 8: want.update(typeOfStatisticalProcessing=m["stat_type"], lengthOfTimeRange=m["range_length"])
                else: want["forecastTime"] = m["forecast_time"]
                bad = {k: (a.get(k), x) for k, x in want.items() if (a.get(k).item() if hasattr(a.get(k), "item") else a.get(k)) != x}
                if bad: _f(findings, "NETCDF_ATTR", w, f"{v}: {dict(list(bad.items())[:4])}")
                if m.get("bitmap_indicator") == 255 and a.get("missing_count") != 0: _f(findings, "NETCDF_ATTR", w, f"{v}: missing_count {a.get('missing_count')} without a bitmap")
                # timeprov.gfs_name_interval (Batch 1, unchanged) answers 'unknown' for the converter's '__dupN' names (the second APCP message of each step);
                # the suffix only makes the name unique, so it is removed before asking (design/data_foundation.md H1, finding B2-1)
                iv = timeprov.gfs_name_interval(re.sub(r"__dup\d+$", "", v), m["reference"])
                if vt is None or iv.end != vt: _f(findings, "NETCDF_TIME_MEANING", w, f"{v}: name-derived interval end {iv.end}, GRIB2 valid time {vt}")
        for (fname, i), (v, *_rest) in sorted(bysrc.items(), key=lambda x: str(x)):
            _f(findings, "NETCDF_VARIABLES", where, f"{v}: no matching source message ({fname}, {i})")
    finally: nc.close()
    return findings


def cycles_in(recs):
    return sorted({k.rsplit("/", 1)[0] for k in recs})


def verify_dataset(root, cycles=None, netcdf=True, full_hash=True, ncdir=None, expected=None):
    """Report for the GFS reference collection under `root` (default data/raw/gfs_reference).

    Scope (review round 1 finding A):
      cycles=None   FULL verification: the collection must hold exactly the EXPECTED cycles, each with all eight steps. An expected cycle without any manifest
                    record is CYCLE_MISSING, one with some steps missing CYCLE_INCOMPLETE, a manifest cycle outside the expectation CYCLE_UNEXPECTED (its files
                    are still checked). An empty or shortened manifest therefore fails. full_collection_verified = passed.
      cycles=[...]  PARTIAL verification of the explicitly selected cycles only (non-empty, 'YYYYMMDD/CC'): each must be expected and complete; the report says
                    scope 'partial' and full_collection_verified is always False, whatever the result.
    expected: None = APPROVED_CYCLES (the approved collection, independent of the manifest; when <root>/historical_days.txt exists its days must equal
              HISTORICAL_DAYS, else COVERAGE_RECORD_MISMATCH). Tests on synthetic collections pass their own list; the command line never does.
    Required checks (review round 2 finding H): full verification needs every check: SHA-256 (full_hash) and the converted NetCDF (netcdf). netcdf=False
    (GRIB2 and manifest only) and full_hash=False remain available, but the report lists them in `checks_skipped`, `verification_level` says what was done
    ('full' only when nothing was skipped and the scope is full) and full_collection_verified is False."""
    if expected is None: exp, exp_src = set(APPROVED_CYCLES), "approved collection specification (gfsref.APPROVED_CYCLES)"
    else: exp, exp_src = set(expected), "given by the caller"
    if not exp or not all(isinstance(c, str) and CYCLE_RE.fullmatch(c) for c in exp): raise ValueError("expected coverage must be a non-empty list of 'YYYYMMDD/CC' cycles")
    if cycles is not None and (not cycles or not all(isinstance(c, str) and CYCLE_RE.fullmatch(c) for c in cycles)):
        raise ValueError("a partial verification needs at least one 'YYYYMMDD/CC' cycle")
    recs, findings = load_manifest(root)
    present = set(cycles_in(recs))
    scope = "full" if cycles is None else "partial"
    sel = sorted(exp | present) if cycles is None else sorted(set(cycles))
    record_days = None
    if expected is None and cycles is None:
        record_days = historical_days_record(root)
        if record_days is not None and record_days != sorted(HISTORICAL_DAYS):
            _f(findings, "COVERAGE_RECORD_MISMATCH", "historical_days.txt", f"lists {record_days}, the approved specification {sorted(HISTORICAL_DAYS)}")
    files = msgs = 0; units = {}; nc_checked = 0; stats = {"template4.8": 0, "bitmap": 0}
    for c in sel:
        day, cyc = c.split("/"); parsed = {}
        if c not in exp: _f(findings, "CYCLE_UNEXPECTED", c, "not part of the expected collection coverage" + ("" if c in present else " (and no manifest record)"))
        missing = [s for s in STEPS if f"{c}/{s}" not in recs]
        if len(missing) == len(STEPS):
            if c in exp: _f(findings, "CYCLE_MISSING", c, "expected cycle without any manifest record")
            continue
        if missing: _f(findings, "CYCLE_INCOMPLETE", c, f"steps without a manifest record: {missing}")
        for s in STEPS:
            k = f"{c}/{s}"
            if k not in recs: continue
            fnd, ms = verify_file(root, k, recs[k], full_hash=full_hash); findings += fnd; parsed[s] = ms; files += 1; msgs += len(ms)
            stats["template4.8"] += sum(m.get("template4") == 8 for m in ms); stats["bitmap"] += sum(m.get("bitmap_indicator") == 0 for m in ms)
        if netcdf and not missing:
            findings += verify_netcdf(root, day, cyc, recs, parsed, ncdir=ncdir); nc_checked += 1
    passed = not findings
    skipped = ([] if full_hash else ["checksums"]) + ([] if netcdf else ["NetCDF"])
    level = ("partial selection" if scope == "partial" else "full") + ("" if not skipped else " without " + " and ".join(skipped))
    rep = {"root_name": Path(root).name, "scope": scope, "checks_skipped": skipped, "verification_level": level, "cycles": len(sel), "files": files, "messages": msgs, "netcdf_files_checked": nc_checked,
           "statistical_messages": stats["template4.8"], "messages_with_bitmap": stats["bitmap"], "checksum_level": "full SHA-256" if full_hash else "NOT checksum-verified (--no-hash)",
           "coverage": {"expected_source": exp_src, "expected_cycles": len(exp), "manifest_cycles": len(present),
                        "missing_expected": sorted(c for c in exp - present if cycles is None or c in sel),
                        "unexpected": sorted(c for c in sel if c not in exp),
                        "historical_days_record": "not applicable" if record_days is None and (expected is not None or cycles is not None)
                                                  else "absent (not cross-checked)" if record_days is None else f"{len(record_days)} days listed"},
           "findings": findings, "finding_counts": _count(findings), "passed": passed,
           "full_collection_verified": scope == "full" and passed and not skipped}
    rep["evidence"] = EVIDENCE
    return rep


def _count(findings):
    out = {}
    for f in findings: out[f["code"]] = out.get(f["code"], 0) + 1
    return dict(sorted(out.items()))


EVIDENCE = {
    "PROVIDER": ["GRIB2 section contents (parameter, level, reference time, forecast time, statistical processing, grid, data counts) as published by NOAA; "
                 "the provider index (.idx) as served; ETag, Last-Modified and source size as returned by NOAA's server at collection"],
    "VERIFIED": ["file and index SHA-256 against the values recorded at collection (protects against change since 2026-12-09; does not prove the transfer was "
                 "uncorrupted before the checksum was taken, but the subset was also checked against the provider index byte ranges at collection)",
                 "request versus delivery: every requested field offered by the index is present, in index order, with the index byte length",
                 "GRIB2 identity of every message against the specification; NetCDF provenance attributes against the GRIB2 sections"],
    "INFERRED": ["observed_structure(): the labels and multiplicities seen in all 144 collected cycles; a description of what was delivered, not a provider guarantee",
                 "the 'anl' file is an analysis and f000..f006 are forecast steps: carried by the GRIB2 identity codes (PROVIDER); that the anl surface fields equal the "
                 "step-0 state of the run is an interpretation (compare_gfs.py docstring), not checked here"],
    "UNKNOWN": ["whether Last-Modified equals first publication (availability time to Altura = retrieved_utc, confirmed)",
                "HPBL units in the converted NetCDF (ecCodes reports 'unknown')", "values beyond the integer-code comparison of verify_cycle.py were not compared upstream"],
}
