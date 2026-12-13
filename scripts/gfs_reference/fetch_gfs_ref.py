#!/usr/bin/env python3
"""GFS reference collection, stage 1 (TODO 25): fetch the approved GRIB2 messages by byte range.

Recovers the method of the original investigation (session e317b65e, 2026-12-06, bin/fetchcycle.py):
NOAA AWS bucket noaa-gfs-bdp-pds, 0.25 degree `pgrb2` files, for each cycle 00/06/12/18 UTC the analysis file
and steps f000..f006 (8 files), only the approved messages chosen from the `.idx` index, 8 parallel byte-range
requests. Output is the GLOBAL message subset, byte-for-byte as published (lossless, native packing).
Cropping to 20-50S/110-160E and the packed-integer NetCDF conversion (ecCodes + netCDF4) is stage 2 and is NOT done here
(ecCodes is not installed; installation needs approval).

Standard library only. Resumable: a file is written to <name>.part, verified, renamed, then logged in manifest.jsonl.
A file already in the manifest with the right size is skipped (no duplicate downloads).

usage: fetch_gfs_ref.py ROOT --start YYYY-MM-DD [--end YYYY-MM-DD] [--days D1,D2,...] [--cycles 00,06] [--limit-files N]

Version control and corrections (historical integrity Stage 5, TODO 45, 2026-12-12; design/data_foundation.md H1). The collection of 2026-12-09 was made by the
original of this file (SHA-256 eb09af4a..., kept unchanged in data/raw/gfs_reference/tools/). NO NEW COLLECTION IS AUTHORISED: this copy is maintained, not run.
Corrections, none of which changes a stored byte or the request:
  1. the data-count check was dead code (`... and False`): now, without a bitmap the number of data values must equal the number of grid points, and with a
     bitmap it must equal the bitmap's set bits (any other bitmap indicator is refused);
  2. the provider index is written atomically (temporary file, fsync, read-back, rename) BEFORE the GRIB2 subset gets its final name, and the folder is fsynced
     after each rename and after the manifest line (before: the index was written directly, after the subset, and no folder was fsynced);
  3. failures.jsonl lines are flushed and fsynced.
The independent request-versus-delivery verification is scripts/verify_gfs_reference.py (project .venv).
"""
import argparse, datetime as dt, hashlib, json, os, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

BASE = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
# Field list exactly as in the original fetchcycle.py (approved 38 combinations plus PRATE and 4LFTX, as originally fetched).
PL = [f"{v}:{l} mb:" for v in ("UGRD", "VGRD", "TMP", "RH", "HGT") for l in (900, 850, 800, 700)]
SF = ["UGRD:10 m above ground:", "VGRD:10 m above ground:", "GUST:surface:", "TMP:2 m above ground:", "DPT:2 m above ground:",
      "APCP:surface:", "PRATE:surface:", "CAPE:surface:", "CIN:surface:", "DSWRF:surface:", "HPBL:surface:", "SHTFL:surface:",
      "LHTFL:surface:", "LCDC:low cloud layer:", "MCDC:middle cloud layer:", "HCDC:high cloud layer:", "PRES:surface:",
      "PRMSL:mean sea level:", "LFTX:surface:", "4LFTX:surface:"]
WANT = set(PL + SF)
ACCUM = {"APCP:surface:": "acc", "DSWRF:surface:": "ave", "SHTFL:surface:": "ave", "LHTFL:surface:": "ave",
         "PRATE:surface:": "ave"}   # statistic label must read "0-N hour acc|ave fcst" at step N
NPOINTS = 1440 * 721
# GRIB2 (discipline, category, number) expected per short name (WMO + NCEP local); a mismatch is reported, not hidden.
TRIPLE = {"UGRD": (0, 2, 2), "VGRD": (0, 2, 3), "TMP": (0, 0, 0), "DPT": (0, 0, 6), "SHTFL": (0, 0, 11), "LHTFL": (0, 0, 10),
          "RH": (0, 1, 1), "PRATE": (0, 1, 7), "APCP": (0, 1, 8), "GUST": (0, 2, 22), "PRES": (0, 3, 0), "PRMSL": (0, 3, 1),
          "HGT": (0, 3, 5), "HPBL": (0, 3, 196), "CAPE": (0, 7, 6), "CIN": (0, 7, 7), "LFTX": (0, 7, 192), "4LFTX": (0, 7, 193),
          "DSWRF": (0, 4, 192), "LCDC": (0, 6, 3), "MCDC": (0, 6, 4), "HCDC": (0, 6, 5)}


def http(url, headers=None, method="GET", tries=5, timeout=180):
    err = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers or {}, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read() if method == "GET" else b""
                return r.status, dict(r.headers), body
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise
            err = e
        except Exception as e:
            err = e
        time.sleep(3 * (k + 1))
    raise err


def walk_grib2(b):
    """Structural check of concatenated GRIB2 messages. Returns list of per-message dicts; raises ValueError on any fault."""
    out, pos = [], 0
    while pos < len(b):
        if b[pos:pos + 4] != b"GRIB" or b[pos + 7] != 2:
            raise ValueError(f"no GRIB2 header at {pos}")
        total = int.from_bytes(b[pos + 8:pos + 16], "big")
        if pos + total > len(b) or b[pos + total - 4:pos + total] != b"7777":
            raise ValueError(f"bad end marker/length at {pos}")
        m = {"offset": pos, "length": total, "discipline": b[pos + 6]}
        p, seq = pos + 16, []
        while p < pos + total - 4:
            sl, sn = int.from_bytes(b[p:p + 4], "big"), b[p + 4]
            seq.append(sn)
            if sn == 3:
                m["npoints"] = int.from_bytes(b[p + 6:p + 10], "big")
            elif sn == 4:
                m["template4"] = int.from_bytes(b[p + 7:p + 9], "big"); m["category"] = b[p + 9]; m["number"] = b[p + 10]
            elif sn == 5:
                m["ndata"] = int.from_bytes(b[p + 5:p + 9], "big"); m["template5"] = int.from_bytes(b[p + 9:p + 11], "big")
            elif sn == 6:
                m["bitmap_indicator"] = b[p + 5]
                if b[p + 5] == 0:
                    m["bitmap_set_bits"] = int.from_bytes(b[p + 6:p + sl], "big").bit_count()
            p += sl
        if p != pos + total - 4:
            raise ValueError(f"sections do not add up at {pos}")
        if 3 not in seq or 4 not in seq or 5 not in seq or 6 not in seq or 7 not in seq:
            raise ValueError(f"missing section at {pos}: {seq}")
        out.append(m); pos += total
    return out


def data_count_problem(m):
    """Why a message's number of data values does not fit its grid and bitmap, or None (correction 1: replaces the dead `... and False` check)."""
    if m.get("npoints") != NPOINTS:
        return f"unexpected grid size {m.get('npoints')}"
    bi = m.get("bitmap_indicator")
    if bi == 255:
        return None if m.get("ndata") == NPOINTS else f"{m.get('ndata')} data values for {NPOINTS} points without a bitmap"
    if bi == 0:
        return None if m.get("ndata") == m.get("bitmap_set_bits") else f"{m.get('ndata')} data values but {m.get('bitmap_set_bits')} bits set in the bitmap"
    return f"bitmap indicator {bi} not supported"


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path, data):
    """Temporary file, fsync, read-back comparison, rename, folder fsync (correction 2). Returns the SHA-256 of `data`."""
    sha = hashlib.sha256(data).hexdigest()
    tmp = path + ".part"
    try:
        with open(tmp, "wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        with open(tmp, "rb") as f:                   # read back and compare
            if hashlib.sha256(f.read()).hexdigest() != sha:
                raise RuntimeError("read-back checksum mismatch")
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)                           # nothing half-written is left behind
        raise
    fsync_dir(os.path.dirname(path))
    return sha


def expected_fields(step):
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


def fetch_one(root, day, cyc, step, workers):
    name = f"gfs.t{cyc}z.pgrb2.0p25.{step}"
    rel = f"gfs.{day:%Y%m%d}/{cyc}/atmos/{name}"
    url = f"{BASE}/{rel}"
    outdir = os.path.join(root, "staging", f"gfs.{day:%Y%m%d}", cyc)
    out = os.path.join(outdir, name + ".sub.grb2")
    os.makedirs(outdir, exist_ok=True)
    for d in (os.path.dirname(os.path.dirname(outdir)), os.path.dirname(outdir)):   # folder entries of staging/gfs.DAY/CC durable (correction 2)
        fsync_dir(d)
    t0 = time.time()
    _, idxh, idxb = http(url + ".idx")
    _, hh, _ = http(url, method="HEAD")
    size = int(hh["Content-Length"])
    rows = [l.split(":") for l in idxb.decode().strip().splitlines()]
    starts = [int(r[1]) for r in rows] + [size]
    sel, labels = [], []
    for i, r in enumerate(rows):
        key = ":".join(r[3:5]) + ":"
        if key in WANT:
            sel.append((starts[i], starts[i + 1] - 1)); labels.append((key, r[5]))
    problems = []
    got = {k for k, _ in labels}
    missing = sorted(expected_fields(step) - got)
    if missing:
        problems.append(f"missing fields in index: {missing}")
    if step.startswith("f") and step != "f000":
        n = int(step[1:])
        for k, kind in ACCUM.items():
            labs = [lab for kk, lab in labels if kk == k]
            if not any(l.startswith(f"0-{n} hour") and l.split()[2] == kind for l in labs):
                problems.append(f"{k} has no '0-{n} hour {kind} fcst' message (labels: {labs})")
    if problems:
        raise RuntimeError("; ".join(problems))

    def get(se):
        s, e = se
        for k in range(4):
            _, _, body = http(url, {"Range": f"bytes={s}-{e}"})
            if len(body) == e - s + 1:
                return body
            time.sleep(2)
        raise RuntimeError(f"short range read {s}-{e}")
    with ThreadPoolExecutor(workers) as ex:
        parts = list(ex.map(get, sel))
    blob = b"".join(parts)
    msgs = walk_grib2(blob)
    if len(msgs) != len(sel):
        raise RuntimeError(f"message count {len(msgs)} != index selection {len(sel)}")
    for m, (key, lab), (s, e) in zip(msgs, labels, sel):
        if m["length"] != e - s + 1:
            raise RuntimeError(f"message length mismatch for {key}")
        why = data_count_problem(m)
        if why:
            raise RuntimeError(f"{why} for {key}")
        short = key.split(":")[0]
        trip = (m["discipline"], m["category"], m["number"])
        m["key"], m["label"], m["triple"] = key, lab, trip
        if TRIPLE.get(short) != trip:
            problems.append(f"{key} parameter code {trip} != expected {TRIPLE.get(short)}")
    write_atomic(out + ".idx", idxb)                 # keep the source index (provenance), durably, before the subset is published
    sha = write_atomic(out, blob)
    return dict(key=f"{day:%Y%m%d}/{cyc}/{step}", status="ok", url=url, path=os.path.relpath(out, root), size=len(blob),
                sha256=sha, idx_sha256=hashlib.sha256(idxb).hexdigest(), source_size=size, etag=hh.get("ETag"),
                last_modified=hh.get("Last-Modified"), n_messages=len(msgs), messages=[
                    {"key": m["key"], "label": m["label"], "offset": m["offset"], "length": m["length"], "triple": m["triple"],
                     "template4": m["template4"], "template5": m["template5"]} for m in msgs],
                warnings=problems, seconds=round(time.time() - t0, 1), retrieved_utc=dt.datetime.now(dt.timezone.utc).isoformat())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root"); ap.add_argument("--start"); ap.add_argument("--end"); ap.add_argument("--days")
    ap.add_argument("--cycles", default="00,06,12,18"); ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit-files", type=int, default=0); ap.add_argument("--oldest-first", action="store_true")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    now = dt.datetime.now(dt.timezone.utc)
    latest_complete = now.date() - dt.timedelta(days=1)       # a UTC day is complete once the next one has begun
    if a.days:
        days = [dt.date.fromisoformat(x) for x in a.days.split(",")]
    else:
        s = dt.date.fromisoformat(a.start); e = dt.date.fromisoformat(a.end) if a.end else latest_complete
        if e > latest_complete:
            sys.exit(f"--end {e} is not a complete UTC day (latest complete: {latest_complete})")
        days = [s + dt.timedelta(n) for n in range((e - s).days + 1)]
    days.sort(reverse=not a.oldest_first)
    done = set()
    mpath = os.path.join(root, "manifest.jsonl")
    if os.path.exists(mpath):
        for l in open(mpath):
            r = json.loads(l)
            if r.get("status") == "ok" and os.path.exists(os.path.join(root, r["path"])) and \
               os.path.getsize(os.path.join(root, r["path"])) == r["size"]:
                done.add(r["key"])
    steps = ["anl"] + [f"f{n:03d}" for n in range(7)]
    todo = [(d, c, s) for d in days for c in a.cycles.split(",") for s in steps if f"{d:%Y%m%d}/{c}/{s}" not in done]
    print(f"{now:%F %T}Z latest complete UTC day {latest_complete}; days {days[-1] if not a.oldest_first else days[0]}..; "
          f"{len(todo)} files to fetch, {len(done)} already verified", flush=True)
    if a.limit_files:
        todo = todo[:a.limit_files]
    nbytes = nfail = 0
    for d, c, s in todo:
        try:
            rec = fetch_one(root, d, c, s, a.workers)
            nbytes += rec["size"]
            with open(mpath, "a") as f:
                f.write(json.dumps(rec) + "\n"); f.flush(); os.fsync(f.fileno())
            fsync_dir(root)                          # the manifest's directory entry is durable (it may have just been created)
            w = f" WARN {rec['warnings']}" if rec["warnings"] else ""
            print(f"ok {rec['key']} msgs={rec['n_messages']} {rec['size']/1e6:.1f}MB {rec['seconds']}s{w}", flush=True)
        except Exception as ex:
            nfail += 1
            with open(os.path.join(root, "failures.jsonl"), "a") as f:
                f.write(json.dumps({"key": f"{d:%Y%m%d}/{c}/{s}", "error": str(ex)[:500],
                                    "utc": dt.datetime.now(dt.timezone.utc).isoformat()}) + "\n"); f.flush(); os.fsync(f.fileno())
            print(f"FAIL {d:%Y%m%d}/{c}/{s}: {str(ex)[:300]}", flush=True)
    print(f"finished: {len(todo)-nfail} ok, {nfail} failed, {nbytes/1e6:.1f} MB this run", flush=True)


if __name__ == "__main__":
    main()
