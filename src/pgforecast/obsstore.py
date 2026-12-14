"""Integrity-preserving collection for BOM and Mystic (FreeFlightWx) observations (historical integrity Stage 7, TODO 47; LOCAL DEVELOPMENT ONLY).

The operational collectors (scripts/collect_bom.py, scripts/collect_ffwx.py) and the daily workflow are NOT changed and do not use this module; deployment needs
Fabian's separate approval (design E7.7). Nothing here contacts a provider unless a caller passes a real `get` (scripts/collect_observations_integrity.py requires
--live, which is not authorised without approval). Tests use simulated responses. Design record: design/data_foundation.md H3.

WHAT IS KEPT (one store per output folder, default <out>/obs_integrity/; reuses integrity.Dataset: atomic never-overwriting publication, SHA-256, recovery, locks):
  raw/<source>/<station>/<YYYY-MM>/<attempt>.body      the provider's response bytes exactly as received (absent when nothing was received)
  raw/<source>/<station>/<YYYY-MM>/<attempt>.json      the attempt record, published AFTER the body (it names the body's SHA-256): request (URL, parameters, header
                                                        NAMES; the user-agent value is never stored because it can carry contact details), request_start_utc,
                                                        response_complete_utc (Altura's confirmed receipt), HTTP status, content type, selected provider headers,
                                                        the classification and every rejected row with its reason. A body without its record = an interrupted
                                                        attempt: reported, never used.
  changes/<station>/<seq>_<attempt>.json                one change record per attempt that changed the table: rows added (with the attempt and receipt time:
                                                        first availability to Altura), rows revised (old and new values), conflicts not applied, table SHA-256
                                                        before and after. Immutable; the sequence makes the order explicit.
  baseline/<station>.csv                                the table as it was when this store first took it over (immutable copy)
  tables/<station>.csv                                  the COMPATIBLE table (same columns, formatting and row semantics as the operational collectors), the only
                                                        file that is replaced: temporary file, fsync, read-back, os.replace, folder fsync, and only after the change
                                                        record. It always equals baseline + changes in order (rebuild() reproduces it byte for byte).

CLASSIFICATION of an attempt (independent of the HTTP status):
  failed     no usable response (network error, timeout, HTTP status other than 200); nothing changes
  malformed  a response that cannot be used as a whole (wrong content type, unparsable, required structure or columns missing, no valid row, all rows of another
             station); nothing changes
  partial    usable rows plus rejected rows (bad or inconsistent timestamp, an invalid calendar date or clock time, a local time that does not exist, a time
             after receipt, another station, duplicate time with different values inside one response), or a delivery that does not cover the request (see
             COVERAGE); the valid rows are applied (valid historical evidence is kept even when the response is stale or partial)
  coverage_unknown  every row valid, but no reliable expectation exists to judge whether the delivery covers the request (a sparse BOM station, a single
             reading): reported as unknown, never asserted complete; the valid rows are applied
  complete   every row valid and the delivery covers the request
  A response that cannot be parsed at all (any parser exception) is malformed: its body and attempt record are still published with the reason; it never
  escapes as an exception and never stops the other stations (review round 1 finding D).

COVERAGE (review round 1 finding E; approved expectations only, nothing invented):
  BOM     the operational gap check's limits (scripts/check_observations.py): a station whose median step between readings is 20 h or more is sparse (Benalla
          94884 reports about once a day) and has no gap or freshness expectation -> coverage unknown; otherwise a step over 3 h between readings is a gap and a
          newest reading more than 12 h before receipt is stale -> not covered. One reading alone cannot establish a reporting frequency -> unknown. The start of
          BOM's ~72 h feed is not assessed (no exact retention is stated).
  Mystic  the request asks for the last 24 h, so the provider's window always contains [receipt - 24 h, request start]; every 10-minute bin wholly inside that
          window must be a full-resolution bin (ffwx.FULL_MAX_GAP_S, approved 2026-11-30). A missing or thinned bin anywhere (leading, interior or trailing)
          means not covered; trailing bins are labelled as such because the station's upload latency is unknown (design G3).

ROW SEMANTICS (unchanged from the operational collectors; conflicts are now kept, never silently lost):
  BOM     the newest response's value for a time replaces the saved one (BOM corrections), exactly as collect_bom.py; the replaced values are kept in the change record
  Mystic  a saved 10-minute row is never changed (collect_ffwx.py append-only); a different value for a saved time is kept in the change record as a conflict,
          not applied. Only full-resolution rows, impossible values blanked and edge bins dropped: the ffwx functions are used unchanged.
  Missing values: as the operational collectors (BOM null -> empty field; Mystic empty fields).

RECOVERY (every run starts with it; also `recover()`): integrity.recover on the store; then the table is compared with the newest change record:
  equal to its table_sha256_after                -> consistent
  equal to its table_sha256_before               -> the replacement was interrupted after the change record: completed from baseline + changes
  table missing                                  -> rebuilt from baseline + changes
  anything else                                  -> the table was changed outside the store: it is moved to quarantine/ (never deleted) and rebuilt, and the
                                                    run reports it (a person should look at the quarantined copy)
  Before any of this changes the table (review round 2 finding I), every change record of the station must be backed by intact evidence (_change_support:
  attempt record and response body recorded, intact and consistent, no unresolved publication). If any is not, recovery and collection for that station are
  refused (IntegrityError naming each affected change; no request is made, no table is rebuilt, replaced, quarantined or extended, all evidence is kept);
  other stations are unaffected. A person must restore or review the evidence.
"""
import csv, datetime as dt, fcntl, hashlib, io, json, os, re, statistics, tempfile, time, uuid
from contextlib import contextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

from . import integrity as I
from .archivestore import fsync_dir, write_all

BOM_COLS = ["obs_time_utc", "local_time", "air_temp", "apparent_t", "dewpt", "rel_hum", "wind_dir", "wind_spd_kmh", "gust_kmh", "press_qnh", "press_msl",
            "rain_trace", "cloud", "vis_km"]                     # = collect_bom.COLS = ffwx.BOM_COLS
BOM_JSON = {"local_time": "local_date_time_full", "air_temp": "air_temp", "apparent_t": "apparent_t", "dewpt": "dewpt", "rel_hum": "rel_hum", "wind_dir": "wind_dir",
            "wind_spd_kmh": "wind_spd_kmh", "gust_kmh": "gust_kmh", "press_qnh": "press_qnh", "press_msl": "press_msl", "rain_trace": "rain_trace", "cloud": "cloud",
            "vis_km": "vis_km"}
BOM_URL = "https://www.bom.gov.au/fwo/IDV60801/IDV60801.{sid}.json"
FFWX_URL = "https://www.freeflightwx.com/mystic/table.php"
FFWX_HOURS = 24
BOM_MAX_GAP = dt.timedelta(hours=3)      # scripts/check_observations.py default --max-gap-hours 3 (a test checks they are equal)
BOM_STALE = dt.timedelta(hours=12)       # scripts/check_observations.py: "LATEST READING IS ... OLD" over 12 h for a non-sparse station
BOM_SPARSE = dt.timedelta(hours=20)      # scripts/check_observations.py SPARSE: median step of 20 h or more = about one reading a day
BIN = dt.timedelta(minutes=10)
TZ = "Australia/Melbourne"
FUTURE_SLACK = dt.timedelta(minutes=10)
KEEP_HEADERS = ("Date", "Last-Modified", "ETag", "Content-Length", "Content-Type", "Cache-Control", "Expires", "Age")
COMPLETE, PARTIAL, MALFORMED, FAILED = "complete", "partial", "malformed", "failed"
COVERAGE_UNKNOWN = "coverage_unknown"
APPLIED = (COMPLETE, PARTIAL, COVERAGE_UNKNOWN)          # classifications whose valid rows are applied


def iso(t): return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
def _csvval(v): return "" if v is None else str(v)              # what csv.DictWriter writes for a JSON value (None -> '', numbers -> str)


def table_text(rows):
    """rows {obs_time_utc: {col: str}} -> the table exactly as the operational collectors write it (header, rows sorted by time, csv module defaults)."""
    buf = io.StringIO(newline=""); w = csv.DictWriter(buf, BOM_COLS); w.writeheader()
    for k in sorted(rows): w.writerow(rows[k])
    return buf.getvalue().encode()


def read_table(data):
    rd = csv.DictReader(io.StringIO(data.decode()))
    if rd.fieldnames != BOM_COLS: raise ValueError(f"unexpected columns {rd.fieldnames}")
    return {r["obs_time_utc"]: r for r in rd}


# ---------------------------------------------------------------- parsing and validation (pure)
def _ranges(ts, step):
    """['first..last' ...] of consecutive datetimes `step` apart (for reports)."""
    out, start, prev = [], None, None
    for t in sorted(ts):
        if start is None: start = prev = t; continue
        if t - prev == step: prev = t; continue
        out.append(f"{iso(start)}..{iso(prev)}"); start = prev = t
    if start is not None: out.append(f"{iso(start)}..{iso(prev)}")
    return out


def bom_coverage(times, receipt):
    """Coverage of one BOM response's valid readings (module docstring COVERAGE): {'status': covered | not_covered | unknown, 'reasons': [...], ...}."""
    ts = sorted(times); out = {"readings": len(ts), "basis": "scripts/check_observations.py limits: gap over 3 h, newest over 12 h before receipt, sparse = median step 20 h or more",
                               "start_of_feed": "not assessed: BOM keeps about 72 h; no exact retention is stated (provider limitation)"}
    if len(ts) < 2: return {**out, "status": "unknown", "reasons": ["one reading cannot establish the station's reporting frequency"]}
    steps = [b - a for a, b in zip(ts, ts[1:])]; med = statistics.median_low(steps)
    out.update(median_step_minutes=round(med.total_seconds() / 60, 1), newest_age_hours=round((receipt - ts[-1]).total_seconds() / 3600, 2))
    if med >= BOM_SPARSE: return {**out, "status": "unknown", "reasons": ["sparse station (about one reading a day, e.g. Benalla 94884): no approved gap or freshness expectation"]}
    reasons = [f"gap of {(b - a).total_seconds() / 3600:.1f} h between {iso(a)} and {iso(b)} (over 3 h)" for a, b in zip(ts, ts[1:]) if b - a > BOM_MAX_GAP]
    if receipt - ts[-1] > BOM_STALE: reasons.insert(0, f"stale: newest reading {iso(ts[-1])} is {(receipt - ts[-1]).total_seconds() / 3600:.1f} h before receipt (over 12 h)")
    return {**out, "status": "not_covered" if reasons else "covered", "reasons": reasons[:50], "reason_count": len(reasons)}


def is_sparse_history(times):
    """True for a station whose saved readings show about one reading a day (median step 20 h or more): the rule of bom_coverage and scripts/check_observations.py.
    Known sparse coverage is an expectation about the STATION (Benalla 94884), judged from its saved history, never from one delivery."""
    ts = sorted(times); steps = [b - a for a, b in zip(ts, ts[1:])]
    return bool(steps) and statistics.median_low(steps) >= BOM_SPARSE


def _classify(rej, cov):
    return PARTIAL if rej or cov["status"] == "not_covered" else COVERAGE_UNKNOWN if cov["status"] == "unknown" else COMPLETE


def parse_bom(sid, status, ctype, body, receipt, info=None):
    """-> (classification, rows {obs_time_utc: row}, rejected [(where, why)], notes). collect_bom.py row mapping, plus validation it never did.
    info: optional dict that receives the coverage assessment ('coverage')."""
    if status != 200: return FAILED, {}, [], [f"HTTP {status}"]
    if "json" not in (ctype or ""): return MALFORMED, {}, [], [f"content type {ctype!r} is not JSON"]
    try: data = json.loads(body)["observations"]["data"]
    except (ValueError, KeyError, TypeError) as e: return MALFORMED, {}, [], [f"not the BOM observations structure: {type(e).__name__}"]
    if not isinstance(data, list) or not data: return MALFORMED, {}, [], ["no observation rows"]
    z = ZoneInfo(TZ); cand, rej, ident = {}, [], {"stated": 0, "absent": 0}
    for i, d in enumerate(data):
        if not isinstance(d, dict): rej.append((f"row {i}", "not an object")); continue
        if "wmo" in d:
            ident["stated"] += 1
            if str(d["wmo"]) != str(sid): rej.append((f"row {i}", f"station {d['wmo']!r}, requested {sid}")); continue
        else: ident["absent"] += 1
        t = str(d.get("aifstime_utc", ""))
        try: tu = dt.datetime.strptime(t, "%Y%m%d%H%M%S").replace(tzinfo=dt.UTC)
        except ValueError: rej.append((f"row {i}", f"unreadable aifstime_utc {t!r}")); continue
        if tu > receipt + FUTURE_SLACK: rej.append((f"row {i}", f"observation time {t} after receipt {iso(receipt)}")); continue
        loc = str(d.get("local_date_time_full", ""))
        if loc != tu.astimezone(z).strftime("%Y%m%d%H%M%S"): rej.append((f"row {i}", f"local_date_time_full {loc!r} does not match aifstime_utc {t} in {TZ}")); continue
        iso_t = f"{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}:00Z"
        cand.setdefault(iso_t, []).append((i, {"obs_time_utc": iso_t, **{c: _csvval(d.get(k)) for c, k in BOM_JSON.items()}}))
    rows = {}
    for k, lst in cand.items():
        if any(r != lst[0][1] for _, r in lst): rej += [(f"row {i}", f"time {k} appears {len(lst)} times in one response with different values: none used") for i, _ in lst]
        else: rows[k] = lst[0][1]                                              # an identical repeat inside one response is not a conflict
    notes = [f"station identity: stated in {ident['stated']} rows, absent in {ident['absent']}" + (" (rows without 'wmo' accepted on the URL's station)" if ident["absent"] else "")]
    if not rows: return MALFORMED, {}, rej, notes + ["no valid row"]
    cov = bom_coverage([dt.datetime.strptime(k, "%Y-%m-%dT%H:%M:00Z").replace(tzinfo=dt.UTC) for k in rows], receipt)
    if info is not None: info["coverage"] = cov
    notes.append(f"coverage {cov['status']}" + (": " + "; ".join(cov["reasons"][:5]) if cov.get("reasons") else ""))
    return _classify(rej, cov), rows, rej, notes


def _local_time_problem(s, z):
    """Why a station clock string is not a usable local time, or None: the exact format, a real calendar date and clock time (finding D), and a time that exists
    in the zone (a time inside the daylight-saving start gap never occurs on a correct clock). The repeated hour at daylight-saving end is valid and left to
    ffwx.local_to_utc (unchanged)."""
    s = str(s)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", s): return f"unreadable Date_Time {s!r}"
    try: t = dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError: return f"invalid calendar date or clock time {s!r}"
    if not any(t.replace(tzinfo=z, fold=f).astimezone(dt.UTC).astimezone(z).replace(tzinfo=None) == t for f in (0, 1)):
        return f"local time {s!r} does not exist in {TZ} (daylight-saving start)"
    return None


def ffwx_coverage(ten, request_start, receipt, hours=FFWX_HOURS):
    """Coverage of one Mystic response (module docstring COVERAGE): every 10-minute bin wholly inside [receipt - hours, request_start] must be a full bin."""
    w0, w1 = receipt - dt.timedelta(hours=hours), request_start
    first = (w0 + (-(w0 - dt.datetime(2000, 1, 1, tzinfo=dt.UTC)) % BIN)); last = w1 - ((w1 - dt.datetime(2000, 1, 1, tzinfo=dt.UTC)) % BIN)
    expected = []; t = first
    while t + BIN <= last: expected.append(t); t += BIN
    full = {dt.datetime.strptime(r.time_utc, "%Y-%m-%dT%H:%MZ").replace(tzinfo=dt.UTC) for r in ten.itertuples() if r.resolution == "full"}
    thinned = {dt.datetime.strptime(r.time_utc, "%Y-%m-%dT%H:%MZ").replace(tzinfo=dt.UTC) for r in ten.itertuples() if r.resolution != "full"}
    out = {"window_utc": f"{iso(w0)}..{iso(w1)}", "expected_bins": len(expected), "basis": "request h=24; full bin = median reading gap <= ffwx.FULL_MAX_GAP_S"}
    if not expected: return {**out, "status": "unknown", "reasons": ["the requested window holds no whole 10-minute bin"]}
    have = [b for b in expected if b in full]; miss = [b for b in expected if b not in full]
    out["covered_bins"] = len(have)
    if not miss: return {**out, "status": "covered", "reasons": []}
    lead = [b for b in miss if not have or b < have[0]]; trail = [b for b in miss if have and b > have[-1]]; inner = [b for b in miss if b not in lead and b not in trail]
    reasons = []
    if not have: reasons.append(f"stale or empty: no full bin inside the requested window ({len(miss)} expected)" + (f"; newest bin delivered {iso(max(full | thinned))}" if full | thinned else ""))
    else:
        if lead: reasons.append(f"start of the window not delivered: {len(lead)} bin(s) {', '.join(_ranges(lead, BIN)[:3])}")
        if inner: reasons.append(f"internal gap(s): {len(inner)} bin(s) {', '.join(_ranges(inner, BIN)[:5])}")
        if trail: reasons.append(f"end of the window not delivered: {len(trail)} bin(s) {', '.join(_ranges(trail, BIN)[:3])} (station upload latency unknown)")
    th = [b for b in miss if b in thinned]
    if th: reasons.append(f"{len(th)} of the missing bins were delivered thinned only")
    return {**out, "status": "not_covered", "reasons": reasons, "missing_bins": len(miss)}


def parse_ffwx(status, ctype, body, receipt, hours=FFWX_HOURS, station_code=None, request_start=None, info=None):
    """-> (classification, rows, rejected, notes). The operational collect_ffwx.collect() conversion (ffwx functions unchanged), plus validation it never did.
    request_start: when the request was sent (default: receipt); info: optional dict that receives the coverage assessment ('coverage')."""
    import pandas as pd
    from . import ffwx
    if status != 200: return FAILED, {}, [], [f"HTTP {status}"]
    if "csv" not in (ctype or ""): return MALFORMED, {}, [], [f"content type {ctype!r} is not CSV"]
    try: raw = pd.read_csv(io.BytesIO(body), dtype={"Date_Time": str})
    except Exception as e: return MALFORMED, {}, [], [f"unparsable CSV: {type(e).__name__}"]
    missing = [c for c in ffwx.EXPECT_COLUMNS if c not in raw.columns]
    if missing or raw.empty: return MALFORMED, {}, [], [f"the CSV has no data or lacks columns {missing}"]
    rej, notes = [], []
    if "Station" in raw.columns and station_code is not None:
        bad = raw["Station"].astype(str) != str(station_code)
        if bad.all(): return MALFORMED, {}, [], [f"every reading is from station code(s) {sorted(set(raw['Station'].astype(str)))}, requested {station_code}"]
        rej += [(f"reading {i}", f"station code {raw['Station'].iloc[i]}") for i in raw.index[bad][:50]]; raw = raw[~bad]
    else: notes.append("station identity: the CSV has no station column; the URL names the Mystic page")
    z = ZoneInfo(TZ); why = pd.Series([_local_time_problem(s, z) for s in raw["Date_Time"]], index=raw.index, dtype=object); good = why.isna()
    rej += [(f"reading {i}", why[i]) for i in raw.index[~good][:50]]
    if (~good).sum() > 50: rej.append(("readings", f"{int((~good).sum()) - 50} more readings with an unreadable, invalid or non-existent Date_Time"))
    raw = raw[good].reset_index(drop=True)
    if raw.empty: return MALFORMED, {}, rej, notes + ["no reading with a readable time"]
    t = pd.Series(ffwx.local_to_utc(raw["Date_Time"].tolist(), TZ))
    late = t > receipt + FUTURE_SLACK
    if late.any(): rej.append(("readings", f"{int(late.sum())} readings timed after receipt {iso(receipt)}")); raw = raw[~late.values].reset_index(drop=True); t = t[~late].reset_index(drop=True)
    if raw.empty: return MALFORMED, {}, rej, notes + ["no reading timed before receipt"]
    notes.append(f"readings from {iso(t.min())} to {iso(t.max())} ({(t.max() - t.min()).total_seconds() / 3600:.1f} h; {hours} h requested)")
    raw, dropped = ffwx.drop_impossible(raw); notes.append(ffwx.dropped_line(dropped))
    ten = ffwx.ten_minute(raw, TZ); rows = {r["obs_time_utc"]: r for r in ffwx.bom_rows(ten, ffwx.dir_bins(raw, TZ))}
    notes.append(f"{len(raw):,} readings = {len(ten):,} ten-minute rows ({int((ten['resolution'] == 'full').sum()):,} full); {len(rows):,} complete full rows")
    if not rows: return MALFORMED, {}, rej, notes + ["no complete full-resolution row"]
    cov = ffwx_coverage(ten, request_start or receipt, receipt, hours)
    if info is not None: info["coverage"] = cov
    notes.append(f"coverage {cov['status']}" + (": " + "; ".join(cov["reasons"]) if cov["reasons"] else ""))
    return _classify(rej, cov), rows, rej, notes


def parse_response(source, station, status, ctype, body, receipt, request_start=None, info=None):
    """parse_bom / parse_ffwx, but a parser exception on provider data becomes a MALFORMED classification with the reason (finding D): it never escapes, so the
    body and attempt record are still published and the other stations still run."""
    try:
        if source == "bom": return parse_bom(station, status, ctype, body, receipt, info=info)
        return parse_ffwx(status, ctype, body, receipt, request_start=request_start, info=info)
    except Exception as e:                                                          # noqa: BLE001 (provider data must never crash the collection)
        return MALFORMED, {}, [], [f"the response could not be parsed: {type(e).__name__}: {str(e)[:200]}"]


# ---------------------------------------------------------------- the store
class Store:
    def __init__(self, out, clock=lambda: dt.datetime.now(dt.UTC)):
        self.root = Path(out); self.root.mkdir(parents=True, exist_ok=True); self.clock = clock
        for d in ("raw", "changes", "baseline", "tables", "quarantine"): (self.root / d).mkdir(exist_ok=True)
        self.ds = I.Dataset(os.path.realpath(self.root), os.path.realpath(self.root) + "/.integrity")

    def table_path(self, station): return self.root / "tables" / f"{station}.csv"

    @contextmanager
    def lock(self):
        """One collection or recovery at a time per store (flock, non-blocking: a second one raises integrity.Busy at once)."""
        fd = os.open(self.root / ".collect.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise I.Busy(f"{self.root}: another collection or recovery is running") from None
            yield
        finally: os.close(fd)

    # -- immutable records
    def _publish(self, rel, data): return self.ds.publish(rel, lambda w: w.write(data))

    def _read(self, rel):
        """Bytes of a recorded file, checked against its integrity record (a mismatch raises IntegrityError)."""
        _, recs, _ = self.ds.current(); r = recs.get(rel)
        if r is None: raise I.IntegrityError(f"{rel} is not recorded")
        data = (self.root / rel).read_bytes()
        if hashlib.sha256(data).hexdigest() != r["sha256"]: raise I.IntegrityError(f"{rel} does not match its integrity record")
        return data

    def changes(self, station):
        """[(rel, body)] in sequence order, each verified; the sequence must be 1..N without gaps or repeats."""
        _, recs, _ = self.ds.current(); out = []
        for rel in recs:
            m = re.fullmatch(rf"changes/{re.escape(station)}/(\d{{6}})_[0-9a-f-]+\.json", rel)
            if m: out.append((int(m.group(1)), rel))
        out.sort()
        if [s for s, _ in out] != list(range(1, len(out) + 1)): raise I.IntegrityError(f"{station}: change records are not numbered 1..{len(out)} without gaps")
        return [(rel, json.loads(self._read(rel))) for _, rel in out]

    def baseline(self, station):
        rel = f"baseline/{station}.csv"
        return self._read(rel) if rel in self.ds.current()[1] else None

    # -- the compatible table
    def fold(self, station):
        """baseline + every change record in order -> (rows, bytes). Raises IntegrityError if a change does not continue the table."""
        base = self.baseline(station); rows = read_table(base) if base else {}; cur = table_text(rows) if base else None
        for rel, c in self.changes(station):
            if c["table_sha256_before"] != (hashlib.sha256(cur).hexdigest() if cur is not None else None):
                raise I.IntegrityError(f"{rel} does not continue the table (before-checksum differs)")
            for k, row in c["added"].items(): rows[k] = row
            for k, rv in c["revised"].items(): rows[k] = rv["new"]
            cur = table_text(rows)
            if hashlib.sha256(cur).hexdigest() != c["table_sha256_after"]: raise I.IntegrityError(f"{rel}: replaying it does not give its after-checksum")
        return rows, cur

    def _write_table(self, station, data):
        p = self.table_path(station); fd, tmp = tempfile.mkstemp(dir=p.parent, prefix="." + p.name + ".", suffix=".part")
        try:
            try: write_all(fd, data); os.fsync(fd)
            finally: os.close(fd)
            if Path(tmp).read_bytes() != data: raise I.IntegrityError(f"read-back of {p.name} does not match")
            os.replace(tmp, p); fsync_dir(p.parent)
        finally:
            if os.path.lexists(tmp): os.unlink(tmp)

    def recover(self, station, log=lambda s: None):
        """Bring the station's table back in line with baseline + changes (module docstring), then apply the station's newest attempt if it was recorded but never
        applied (interrupted after its attempt record). Returns a list of actions. Raises IntegrityError when the records themselves are damaged, or when the
        evidence behind any of the station's change records is not intact (review round 2 finding I): then no table is rebuilt, replaced or extended and the
        evidence is kept; the error names every affected change (nothing changed)."""
        with self.lock():
            acts = self._recover_table(station); acts += self._replay_latest(station, log); return acts

    def _attempts(self, station):
        """[(record rel, record)] of the station's attempts with a record, oldest first."""
        _, recs, _ = self.ds.current(); out = []
        for rel in recs:
            parts = rel.split("/")
            if len(parts) == 5 and parts[0] == "raw" and parts[2] == station and rel.endswith(".json"): out.append((rel, json.loads(self._read(rel))))
        return sorted(out, key=lambda x: (x[1]["request_start_utc"], x[0]))

    def _replay_latest(self, station, log):
        att = self._attempts(station)
        if not att: return []
        rel, a = att[-1]
        if a["classification"] not in APPLIED or any(c["attempt"] == a["attempt"] for _, c in self.changes(station)): return []
        body = self._read(a["body"]); receipt = dt.datetime.fromisoformat(a["response_complete_utc"].replace("Z", "+00:00"))
        start = dt.datetime.fromisoformat(a["request_start_utc"].replace("Z", "+00:00"))
        cls, rows, _, _ = parse_response(a["source"], station, a["http_status"], a["content_type"], body, receipt, request_start=start)
        if cls != a["classification"]: raise I.IntegrityError(f"{rel}: re-reading its body gives {cls}, recorded {a['classification']}")
        r = self._apply(station, a["source"], a["attempt"], rel, receipt, rows, log)
        return [f"applied the recorded attempt {a['attempt']} (+{r['added']} new, {r['revised']} revised)"] if r["added"] or r["revised"] or r["conflicts"] else []

    def unsupported_changes(self, station):
        """{change rel: reason} for the station's change records whose evidence is not intact (_change_support; findings F and I)."""
        blocked = self._blocked(); out = {}
        for rel, c in self.changes(station):
            why = self._change_support(station, rel, c, blocked)
            if why: out[rel] = why
        return out

    def _recover_table(self, station):
        acts = [a for a in self.ds.recover()]
        if any(a.startswith("UNRESOLVED") for a in acts): raise I.IntegrityError("store recovery needs a person: " + "; ".join(acts))
        bad = self.unsupported_changes(station)                       # finding I: a table is never rebuilt or extended on evidence that fails verification
        if bad:
            state = "present" if self.table_path(station).exists() else "missing"
            raise I.IntegrityError(f"{station}: recovery and collection refused: the evidence of {len(bad)} change record(s) is not intact ("
                                   + "; ".join(f"{k}: {v}" for k, v in sorted(bad.items())[:5]) + ("; ..." if len(bad) > 5 else "")
                                   + f"); the table ({state}) is not rebuilt, replaced or extended and all evidence is kept; a person must review it (Store.verify lists it)")
        for p in (self.root / "tables").glob(f".{station}.csv.*.part"): self._quarantine(p, "temporary file of an interrupted table replacement"); acts.append(f"quarantined {p.name}")
        ch = self.changes(station); base = self.baseline(station)
        if not ch and base is None: return acts
        rows, want = self.fold(station); p = self.table_path(station)
        if not p.exists(): self._write_table(station, want); acts.append(f"rebuilt missing table {station}.csv from baseline + {len(ch)} change(s)"); return acts
        have = hashlib.sha256(p.read_bytes()).hexdigest(); want_sha = hashlib.sha256(want).hexdigest()
        if have == want_sha: return acts
        if ch and have == ch[-1][1]["table_sha256_before"]:
            self._write_table(station, want); acts.append(f"completed the interrupted table replacement of {station}.csv ({ch[-1][0]})"); return acts
        q = self._quarantine(p, "table differs from baseline + changes: changed outside the store"); self._write_table(station, want)
        acts.append(f"CHANGED OUTSIDE THE STORE: {station}.csv moved to {q.relative_to(self.root)} and rebuilt from baseline + {len(ch)} change(s); a person should look at it")
        return acts

    def _quarantine(self, p, reason):
        q = self.root / "quarantine" / f"{self.clock().strftime('%Y%m%dT%H%M%S.%fZ')}_{uuid.uuid4().hex[:8]}"; q.mkdir()
        os.rename(p, q / Path(p).name); fsync_dir(Path(p).parent)
        (q / "reason.json").write_text(json.dumps({"reason": reason, "file": str(Path(p).name), "isolated_utc": iso(self.clock())}) + "\n"); fsync_dir(q)
        return q

    def adopt(self, station, existing_csv):
        """Take over an existing table (e.g. a copy of observations/<station>.csv) as the immutable baseline. Only once, before any change."""
        with self.lock():
            if self.baseline(station) is not None or self.changes(station) or self.table_path(station).exists():
                raise I.IntegrityError(f"{station} already has a baseline, changes or a table")
            data = Path(existing_csv).read_bytes(); read_table(data)              # columns checked; refused if foreign
            if table_text(read_table(data)) != data: raise ValueError(f"{existing_csv} is not in the collectors' exact format (sorted, csv defaults): not adopted")
            self._publish(f"baseline/{station}.csv", data); self._write_table(station, data)

    # -- one collection attempt
    def collect(self, source, station, get, now=None, log=print, contact=None):
        """One attempt for one station. source 'bom' or 'ffwx'. `get(url, params, headers, timeout)` returns an object with .status_code, .headers, .content
        (requests-like) or raises. Returns a summary dict. Never raises for provider problems; an integrity problem in the store raises (nothing is changed)."""
        with self.lock():
            acts = self._recover_table(station) + self._replay_latest(station, log)
            return self._collect(source, station, get, log, contact, acts)

    def _collect(self, source, station, get, log, contact, acts):
        attempt = str(uuid.uuid4()); url = BOM_URL.format(sid=station) if source == "bom" else FFWX_URL
        params = None if source == "bom" else {"h": FFWX_HOURS, "download": "csv"}
        ua = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36" if source == "bom"
              else "Bright paragliding forecast, personal use" + (f", contact {contact}" if contact else ""))
        start = self.clock(); status = ctype = body = None; err = None; hdrs = {}
        try:
            r = get(url, params=params, headers={"User-Agent": ua}, timeout=30 if source == "bom" else 120)
            status, body = r.status_code, r.content; hdrs = {k: v for k, v in r.headers.items() if k in KEEP_HEADERS}; ctype = r.headers.get("content-type", r.headers.get("Content-Type"))
        except Exception as e: err = f"{type(e).__name__}"                     # the message can repeat the URL or headers: only the type is kept
        receipt = self.clock()
        info = {}
        if err: cls, rows, rej, notes = FAILED, {}, [], [f"no response: {err}"]
        else: cls, rows, rej, notes = parse_response(source, station, status, ctype, body, receipt, request_start=start, info=info)
        month = start.strftime("%Y-%m"); base = f"raw/{source}/{station}/{month}/{start.strftime('%Y%m%dT%H%M%S')}_{attempt}"
        if body is not None: self._publish(base + ".body", body)
        rec = {"schema": "altura.obs_attempt", "schema_version": 1, "attempt": attempt, "source": source, "station": station,
               "request": {"url": url, "params": params, "header_names": ["User-Agent"], "user_agent": "not stored (may carry contact details)"},
               "request_start_utc": iso(start), "response_complete_utc": iso(receipt) if not err else None, "error": err, "http_status": status,
               "content_type": ctype, "provider_headers": hdrs, "body": (base + ".body") if body is not None else None,
               "body_sha256": hashlib.sha256(body).hexdigest() if body is not None else None, "body_bytes": len(body) if body is not None else None,
               "classification": cls, "coverage": info.get("coverage"), "rows_valid": len(rows), "rejected": [list(x) for x in rej[:200]], "rejected_count": len(rej), "notes": notes,
               "availability": "response_complete_utc = Altura's confirmed receipt; provider publication time unknown"}
        self._publish(base + ".json", json.dumps(rec, sort_keys=True, indent=1).encode() + b"\n")
        out = {"station": station, "source": source, "attempt": attempt, "classification": cls, "coverage": info.get("coverage"), "rejected_count": len(rej), "recovery": acts, "added": 0, "revised": 0, "conflicts": 0, "repeated": 0}
        if cls in (FAILED, MALFORMED): log(f"{source} {station}: {cls} ({'; '.join(notes)[:200]}); table unchanged"); return out
        out.update(self._apply(station, source, attempt, base + ".json", receipt, rows, lambda s: log(f"{source} {station}: {cls}, {s}")))
        return out

    def _apply(self, station, source, attempt, record_rel, receipt, rows, log):
        """Compare the attempt's valid rows with the table; publish a change record (if anything differs), then replace the table."""
        cur_rows, cur = self.fold(station)
        p = self.table_path(station)
        if cur is not None and hashlib.sha256(p.read_bytes()).hexdigest() != hashlib.sha256(cur).hexdigest():
            raise I.IntegrityError(f"{station}.csv changed during the run")
        added, revised, conflicts, repeated = {}, {}, {}, 0
        for k, row in sorted(rows.items()):
            old = cur_rows.get(k)
            if old is None: added[k] = row
            elif old == row: repeated += 1
            elif source == "bom": revised[k] = {"old": old, "new": row}
            else: conflicts[k] = {"kept": old, "not_applied": row}
        out = dict(added=len(added), revised=len(revised), conflicts=len(conflicts), repeated=repeated)
        if not added and not revised and not conflicts:
            log(f"nothing new ({repeated} repeated rows)"); return out
        new_rows = dict(cur_rows); new_rows.update(added); new_rows.update({k: v["new"] for k, v in revised.items()})
        new = table_text(new_rows)
        if not set(cur_rows) <= set(new_rows): raise I.IntegrityError("a saved row would be lost")       # never: rows are only added or revised
        seq = len(self.changes(station)) + 1
        ch = {"schema": "altura.obs_change", "schema_version": 1, "station": station, "source": source, "sequence": seq, "attempt": attempt, "attempt_record": record_rel,
              "receipt_utc": iso(receipt), "policy": "bom: newest value replaces (BOM corrections), old kept here" if source == "bom" else "ffwx: a saved row is never changed; differing values kept here as conflicts",
              "added": added, "revised": revised, "conflicts_not_applied": conflicts,
              "table_sha256_before": hashlib.sha256(cur).hexdigest() if cur is not None else None, "table_sha256_after": hashlib.sha256(new).hexdigest()}
        if new == cur: ch["table_sha256_after"] = ch["table_sha256_before"]
        self._publish(f"changes/{station}/{seq:06d}_{attempt}.json", json.dumps(ch, sort_keys=True, indent=1).encode() + b"\n")
        if new != cur: self._write_table(station, new)
        log(f"+{len(added)} new, {len(revised)} revised, {len(conflicts)} conflicts kept out, {len(new_rows)} total")
        return out

    # -- readers
    def _blocked(self):
        """Paths named by an unresolved publication (an intent) of the store: not yet a settled record (review round 1 finding F). An unreadable intent cannot be
        attributed and a pending head without an intent cannot be explained: both raise IntegrityError (run recover; recover() never guesses)."""
        _, _, _, head_pending = self.ds._history(); out = set()
        for k, v in self.ds.intents().items():
            if not isinstance(v, dict): raise I.IntegrityError(f"unreadable publication intent {k.name}: the store needs a person (integrity.recover)")
            out.add(v["path"])
        if head_pending and not out: raise I.IntegrityError("head record update pending without an identifiable publication: run recover first")
        return out

    def _change_support(self, station, rel, c, blocked):
        """None if a change record is backed by intact evidence, else the reason (finding F): its attempt record is recorded, intact and belongs to it (attempt id,
        station, source, receipt time, an applied classification), and the response body it names is recorded, intact and equals the attempt record's checksum
        and size; nothing involved is part of an unresolved publication. The change record itself was read through _read (integrity-checked)."""
        if rel in blocked: return "the change record is part of an unresolved publication"
        ar = c.get("attempt_record")
        if not isinstance(ar, str): return "the change record names no attempt record"
        if ar in blocked: return f"attempt record {ar} is part of an unresolved publication"
        try: a = json.loads(self._read(ar))
        except (I.IntegrityError, OSError, ValueError, TypeError) as e: return f"attempt record {ar}: {type(e).__name__}: {e}"
        if (a.get("attempt"), a.get("station"), a.get("source")) != (c.get("attempt"), station, c.get("source")): return f"attempt record {ar} does not belong to this change"
        if a.get("response_complete_utc") != c.get("receipt_utc"): return f"attempt record {ar}: receipt {a.get('response_complete_utc')} differs from the change's {c.get('receipt_utc')}"
        if a.get("classification") not in APPLIED: return f"attempt record {ar}: classification {a.get('classification')!r} never changes the table"
        b = a.get("body")
        if not isinstance(b, str): return f"attempt record {ar} names no response body"
        if b in blocked: return f"response body {b} is part of an unresolved publication"
        try: data = self._read(b)
        except (I.IntegrityError, OSError) as e: return f"response body {b}: {type(e).__name__}: {e}"
        if hashlib.sha256(data).hexdigest() != a.get("body_sha256") or len(data) != a.get("body_bytes"): return f"response body {b} differs from its attempt record"
        return None

    def receipts(self, station):
        """{obs_time_utc: first receipt (UTC ISO)} = the time each saved observation first became available to Altura (rows of the baseline: unknown, None).
        A key first touched by a change whose evidence is not intact (finding F) gets None (unknown), never a guessed or later time."""
        out = {k: None for k in (read_table(self.baseline(station)) if self.baseline(station) else {})}; blocked = self._blocked()
        for rel, c in self.changes(station):
            ok = self._change_support(station, rel, c, blocked) is None
            for k in list(c["added"]) + list(c["revised"]): out.setdefault(k, c["receipt_utc"] if ok else None)
        return out

    def as_known_at(self, station, cutoff, include_unknown=False):
        """The table as Altura knew it at `cutoff` (aware UTC): (rows, excluded {reason: count}). Uses timeprov: each change's availability = its receipt
        (confirmed), with the observation's interval end as a certain lower bound; a change whose availability does not PASS the cut-off is not applied, so a
        later BOM correction is not seen before it arrived and a row first received after the cut-off is absent (no future information). Baseline rows have no
        recorded receipt (availability unknown): left out unless include_unknown=True (then they are included and counted).
        Integrity (review round 1 finding F): a change record is used only if its evidence is intact (_change_support). A change whose evidence is damaged,
        missing or part of an unresolved publication is NOT served: if it was received by the cut-off, every row it added or revised is withheld from then on
        (an older value it replaced is withheld too, never served as current) until a later intact change provides the row again; the reason is reported as
        an excluded key 'unsupported_evidence: <change>: <why>' with the number of rows withheld. Rows from intact changes are still served. A damaged change
        record, a broken change sequence, an unreadable intent or a damaged record history raise IntegrityError (nothing is served)."""
        from . import timeprov as T
        base = self.baseline(station); rows = {}; excl = {}; blocked = self._blocked()
        def bump(k, n=1): excl[k] = excl.get(k, 0) + n
        for k, r in (read_table(base) if base else {}).items():
            if include_unknown: rows[k] = r; bump("included_with_unknown_availability")
            else: bump("unknown_availability")
        period = dt.timedelta(minutes=10) if station.startswith("ffwx") else dt.timedelta(0)
        for rel, c in self.changes(station):
            why = self._change_support(station, rel, c, blocked)
            if why is not None:
                keys = list(c["added"]) + list(c["revised"]); relevant = T.parse_utc(c["receipt_utc"]) <= cutoff   # received by the cut-off: it would have applied
                if relevant:
                    for k in keys: rows.pop(k, None)
                bump(f"unsupported_evidence: {rel}: {why}", len(keys) if relevant else 0)
                continue
            rec = T.TimeValue(T.parse_utc(c["receipt_utc"]), "confirmed", "obsstore change record receipt_utc (Altura's receipt)")
            for k, row in list(c["added"].items()) + [(k, v["new"]) for k, v in c["revised"].items()]:
                t0 = T.parse_utc(k); iv = T.Interval(t0, t0 + period, "period_starting" if period else "instant", "obs time")
                g, _ = T.classify(T.derive_availability(retrieval=rec, interval=iv, value_kind="observation"), cutoff)
                if g == T.PASS: rows[k] = row
                else: bump("after_cutoff" if g == T.BLOCK else "cannot_tell")
        return rows, excl

    def verify(self):
        """Store report: integrity.verify (full) + every station's table against baseline + changes + attempt records complete (a body without its record is an
        interrupted attempt)."""
        rep = self.ds.verify(level=I.FULL); problems = [f"{k}: {v}" for k, v in sorted(rep["failed"].items())] + rep["unresolved"]
        _, recs, _ = self.ds.current(); stations = {r.split("/")[1] for r in recs if r.startswith(("changes/", "baseline/"))}
        stations = {s[:-4] if s.endswith(".csv") else s for s in stations}
        for s in sorted(stations):
            try:
                _, want = self.fold(s); p = self.table_path(s)
                if not p.exists(): problems.append(f"{s}.csv missing")
                elif p.read_bytes() != want: problems.append(f"{s}.csv differs from baseline + changes")
            except I.IntegrityError as e: problems.append(str(e))
        try:
            blocked = self._blocked()
            for s in sorted(stations):                                       # every change backed by intact evidence (finding F)
                for rel, c in self.changes(s):
                    why = self._change_support(s, rel, c, blocked)
                    if why: problems.append(f"{rel}: evidence not intact: {why}")
        except I.IntegrityError as e: problems.append(str(e))
        bodies = {r[:-5] for r in recs if r.endswith(".body")}; records = {r[:-5] for r in recs if r.endswith(".json") and r.startswith("raw/")}
        interrupted = sorted(bodies - records)
        return {"consistent": not problems and rep["checksum_verified"] if rep["generation"] else not problems, "problems": problems,
                "interrupted_attempts": interrupted, "files": rep["checked"]}
