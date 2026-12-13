"""Collection-integrity Stage 1 (local development only): one ORIGINAL response per model, UTC, separate timestamps, provenance, schema version.

Isolated from the operational collector: this module only IMPORTS rawfetch's request definitions (URL, VARS, HOURLY, has_values) and receta's model list and
run-log names. It changes neither. Nothing here is used by daily.yml, collect_forecasts.py or daily_forecast.py, and no existing reader reads its files (Stage 4).
Output goes to <out>/stage1/raw_archive_v1/ (data/local_out/ or $PGFORECAST_OUT) and `safe_out_dir` refuses the operational archive folders and GitHub Actions.

ARCHIVE FILE  <archive_time UTC>.json.gz (gzip JSON), schema "pgforecast.raw_model_archive" version 1 or 2 (see SCHEMA VERSIONS below):
  schema, schema_version, site, provider, endpoint, archive_time_utc, archive_time_meaning, collector{name, stage},
  models{<model id>: MODEL RECORD}      one record per model, never merged, in the order collected
MODEL RECORD
  model, product_id (metadata product, e.g. ncep_gfs025 for gfs_seamless)
  request{endpoint, params (exactly what was sent: start_hour/end_hour in UTC, no forecast_days), requested_points [{id, lat, lon}] in request order,
          coverage (the interval, identical for every model: see coverage_interval)}
  attempts[{attempt (1-based), request_start_utc, response_complete_utc (only if an HTTP response of any status was received), failure_utc (only if the request itself failed),
            outcome, http_status, error_type, error_text (first 100 chars), body (the attempt's own ORIGINAL body {body_encoding, body, body_bytes}, null if none arrived;
            {"stored_in": "response"} for the attempt whose body is the model's `response`)}]
  outcome  received | received_all_null | received_unparsable | no_response     (what arrived; NOT a completeness class: that is Stage 2). no_response if and only if `response` is null
  response  null, or {attempt, http_status, body_encoding ("utf-8"|"base64"), body, body_bytes}: the ORIGINAL body, never transformed
  derived  null, or {response_shape "object"|"list", entries[{entry_index, returned_metadata (every key of the entry except the hourly values), hourly_variables,
           valid_times_original (provider strings), valid_times_utc (list or null), valid_times_note}]}   (a convenience copy; the body is the evidence)
  timestamps{confirmed_issue_time_utc (always null in Stage 1), confirmed_issue_time_note, reported_init_time{...}, reported_availability_time{...}, metadata_checked{...},
            request_start_utc, response_complete_utc (of the attempt that returned `response`; null if none)}
  metadata_source{file, product_id, record (verbatim), problems[], flags[]}
UNKNOWN = null (never a guess, never an empty string). All UTC strings are timezone-aware ISO 8601 ending in Z.
SCHEMA VERSIONS  1 = the original Stage 1 layout (no explicit location IDs: entry 0 comes back without a location_id and the others carry their 0-based position; documented limitation).
  2 = Stage 2 (2026-12-06): the request carries `location_id` (comma separated, same order as the coordinates, from pointids.POINT_IDS: permanent IDs, never derived from
  the configuration order) and every requested_points item carries its `location_id`. Version 1 files stay readable and are never rewritten. build_record writes version
  `schema_version` (default 1 so the Stage 1 behaviour and tests are unchanged); the local collector script passes CURRENT_SCHEMA_VERSION (2).
  3 = Stage 3 (2026-12-07, local, not deployed): written ONLY by archivestore.py (unique id, journal, checksums, recovery; its docstring is the schema addendum). Same model
  records as version 2 plus `sha256` on every body block, and top-level `archive_id` and `collection`. read_record refuses version 3: use archivestore.read_verified.
M4 Batch C (TODO 39, 2026-12-14; local, not deployed): metadata_source.flags gains `metadata_stale` (the last log.csv row matching latest.json is older than
receta.METADATA_STALE_H at the collection's first clock reading) and `metadata_age_unknown` (a record exists but no log row matches, so its age cannot be established); both are
labels only (a run label is never evidence of identity or freshness: release.py). An attempt that ends in an exception keeps the first 100 characters of the exception text in
error_text (before: the type only). Observed, not documented by the provider (live run 2026-12-06): end_hour is INCLUSIVE (169 hours for 168 requested) and a timezone=UTC
request is answered with timezone 'GMT' (offset 0); recorded in design/data_foundation.md A5 and J3. END_NOTE (stored in every record's coverage block) keeps its original
wording, so records stay comparable with the 2026-12-06 live archive (tests/test_stage3.py C18). confirmed_issue_time_utc stays null (no run-specific source: TODO 25 Stage 6).
Not here: alignment of returned points with requested points and completeness classes (Stage 2, closed 2026-12-07: rawalign.py, covmonitor.py; read-only on these files); unique ids,
checksums, verification and recovery (Stage 3: archivestore.py)."""
import csv, datetime as dt, gzip, hashlib, json, os, time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import pointids, rawfetch, receta

SCHEMA = "pgforecast.raw_model_archive"
SCHEMA_VERSION = 1                 # the version build_record writes by default (legacy Stage 1 layout)
CURRENT_SCHEMA_VERSION = 2         # the version new local collections use (explicit location IDs)
SUPPORTED_VERSIONS = (1, 2)
PROVIDER = "open-meteo"
COVERAGE_DAYS = 7
END_NOTE = ("Open-Meteo's documentation (open-meteo.com/en/docs, read 2026-12-06) gives the format yyyy-mm-ddThh:mm but does NOT state whether end_hour is inclusive, "
            "nor in which timezone start_hour/end_hour are read. end_hour_sent is therefore the first hour AFTER the wanted interval and timezone=UTC is sent, so an exclusive end "
            "gives exactly hours_required hours and an inclusive end gives one extra hour (never fewer). Unverified until a live response is examined.")
CHECK_FIELDS = ("run_init_utc", "available_utc", "status")
CHECK_BASIS = ("latest.json has no check time. matching_log_row_utc is set only when the last log.csv row for the product equals the latest.json record in every field it has "
               "(run_init_utc, available_utc, status). It shows that a logged check saw the same values at that time; it does not confirm when this latest.json was retrieved "
               "or written, so metadata_checked.utc (a confirmed retrieval time) stays null in Stage 1.")
ARCHIVE_TIME_MEANING = ("UTC clock reading taken after every model has finished and immediately BEFORE the record is serialised and written. "
                        "It does not show that the file was durably stored; the write is atomic-by-rename only (no read-back or checksum: Stage 3).")
CONFIRMED_NOTE = ("Open-Meteo seamless responses carry no run provenance, so no confirmed issue time exists. The reported_* times come from the separately fetched "
                  "model metadata and are only what that metadata said at its check time.")
PRODUCT_IDS = {m: p for p, m in receta.RUN_LOG_NAMES.items()}           # gfs_seamless -> ncep_gfs025, ...
OPERATIONAL_DIRS = ("forecast_archive", "observations", "predictions", "model_runs", "corrections", "docs")
TIMEZONE = "UTC"
UTC_LABELS = ("UTC", "GMT")      # the live API answers a timezone=UTC request with timezone "GMT", abbreviation "GMT", offset 0 (observed 2026-12-06); both labels count as UTC only with offset 0
MAX_ERROR_TEXT = 100


def utc_str(t):
    """Timezone-aware datetime -> '2026-12-06T08:46:03.123456Z'. Refuses naive datetimes (they would be a guess)."""
    if t.tzinfo is None: raise ValueError("naive datetime")
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc(s):
    """'2026-12-06T00:00Z' / '...:00:00Z' / '...+00:00' -> aware UTC datetime, or None when it is not a clear UTC stamp."""
    if not isinstance(s, str): return None
    try: t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError: return None
    return t.astimezone(dt.UTC) if t.tzinfo else None


REPO_ROOT = Path(__file__).resolve().parents[2]


def check_resolved(path, root):
    """Fully resolve `path` (following every symbolic link that exists) and refuse it if it is, or lies inside, an operational folder of `root` (themselves resolved),
    or has an operational folder name as a component below `root`. Returns the resolved path."""
    path = Path(path).resolve(); root = Path(root).resolve()
    for name in OPERATIONAL_DIRS:
        op = (root / name).resolve()
        if path == op or path.is_relative_to(op): raise ValueError(f"refusing to write the Stage 1 archive inside the operational folder {name}/ (resolved: {path})")
    if path.is_relative_to(root):
        bad = set(path.relative_to(root).parts) & set(OPERATIONAL_DIRS)
        if bad: raise ValueError(f"refusing to write the Stage 1 archive inside an operational folder name: {sorted(bad)}")
    return path


def safe_out_dir(base, root, env=None):
    """Directory the Stage 1 archive may be written to, or ValueError. Refuses GitHub Actions. The FINAL directory (base/stage1/raw_archive_v1) is resolved, so a symbolic link
    anywhere in the path (base, stage1 or raw_archive_v1) cannot lead into an operational folder."""
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS"): raise ValueError("Stage 1 collection is local only: refusing to run under GitHub Actions")
    return check_resolved(Path(base) / "stage1" / "raw_archive_v1", root)


# ---- coverage ----
def coverage_interval(now, tz_name, days=COVERAGE_DAYS):
    """The interval every model is asked for, calculated ONCE per collection: the site's current calendar day (in tz_name, from `now`) and the next days-1 complete
    calendar days, i.e. [local midnight of day D, local midnight of day D+days), converted to UTC. Hours = 168 normally, 167 or 169 when a clock change falls inside.
    Returns a dict of plain strings/numbers (stored in the archive). Refuses a naive `now`."""
    if now.tzinfo is None: raise ValueError("naive datetime")
    tz = ZoneInfo(tz_name); local = now.astimezone(tz); d0 = local.date()
    start = dt.datetime.combine(d0, dt.time(0), tzinfo=tz); end = dt.datetime.combine(d0 + dt.timedelta(days=days), dt.time(0), tzinfo=tz)
    su, eu = start.astimezone(dt.UTC), end.astimezone(dt.UTC); fmt = "%Y-%m-%dT%H:%M"
    return {"timezone": tz_name, "calculated_from_utc": utc_str(now), "first_local_day": d0.isoformat(), "last_local_day": (d0 + dt.timedelta(days=days - 1)).isoformat(),
            "start_local": start.isoformat(), "end_local_exclusive": end.isoformat(), "start_utc": utc_str(su), "end_utc_exclusive": utc_str(eu),
            "hours_required": int((eu - su).total_seconds() // 3600), "start_hour_sent": su.strftime(fmt), "end_hour_sent": eu.strftime(fmt), "end_semantics": END_NOTE}


# ---- metadata (reported run) ----
def reported_run_times(model, latest, log_rows, now=None):
    """Reported init / availability / check time for one model from model_runs/latest.json (+ log.csv for the check time), each with its provenance.
    Returns (timestamps dict, metadata_source dict). Missing, malformed or unparsable metadata gives nulls and a problem note; nothing is invented.
    now (aware UTC, the collection's first clock reading): when given, a record older than receta.METADATA_STALE_H (by its last matching log row) is flagged metadata_stale and a
    record whose age cannot be established metadata_age_unknown (labels only; nothing is dropped)."""
    pid = PRODUCT_IDS.get(model); problems = []; flags = []
    rec = latest.get(pid) if isinstance(latest, dict) and pid else None
    src = {"file": "model_runs/latest.json", "product_id": pid, "record": rec, "problems": problems, "flags": flags}
    def one(key):
        raw = rec.get(key) if isinstance(rec, dict) else None
        t = parse_utc(raw)
        if rec is not None and t is None: problems.append(f"{key} missing or not a UTC time: {raw!r}")
        return {"utc": utc_str(t) if t else None, "original": raw if isinstance(raw, str) else None,
                "source": f"model_runs/latest.json[{pid}].{key}" if t else None, "kind": "reported"}
    if pid is None: problems.append("no metadata product known for this model")
    elif rec is None: problems.append("no record for this product in latest.json")
    elif not isinstance(rec, dict): problems.append("record is not an object"); rec = None
    init = one("run_init_utc") if isinstance(rec, dict) else {"utc": None, "original": None, "source": None, "kind": "reported"}
    avail = one("available_utc") if isinstance(rec, dict) else {"utc": None, "original": None, "source": None, "kind": "reported"}
    if isinstance(rec, dict) and rec.get("status") not in (None, "newest"): flags.append(f"status_{rec.get('status')}")
    checked = {"utc": None, "confirmed": False, "matching_log_row_utc": None, "source": None, "basis": CHECK_BASIS}
    mine = [r for r in log_rows if r.get("model") == pid]
    if isinstance(rec, dict) and mine:
        last = mine[-1]; t = parse_utc(last.get("checked_utc"))
        def present(v): return isinstance(v, str) and v.strip() != ""      # Stage 4 (Decision 6): an empty string is no value, so two empty fields never "match"
        if t and all(present(rec.get(k)) and last.get(k) == rec[k] for k in CHECK_FIELDS):      # all three present (non-empty) in BOTH and equal
            checked.update(matching_log_row_utc=utc_str(t), source="model_runs/log.csv: the LAST row for this product equals latest.json in " + ", ".join(CHECK_FIELDS) + " (minute precision)")
    if now is not None and isinstance(rec, dict):
        seen = parse_utc(checked["matching_log_row_utc"])
        if seen is None: flags.append("metadata_age_unknown")
        elif now - seen > dt.timedelta(hours=receta.METADATA_STALE_H): flags.append("metadata_stale")
    return ({"reported_init_time": init, "reported_availability_time": avail, "metadata_checked": checked}, src)


def read_model_runs(runs_dir):
    """(latest dict or None, log rows) from a model_runs folder; unreadable or missing files give None / []. Read only."""
    runs_dir = Path(runs_dir); latest = None; rows = []
    try: latest = json.loads((runs_dir / "latest.json").read_text())
    except (OSError, ValueError): pass
    try:
        with (runs_dir / "log.csv").open(newline="") as f: rows = list(csv.DictReader(f))
    except (OSError, csv.Error, UnicodeDecodeError): pass
    return latest, rows


# ---- the request and one model ----
def request_params(pts, keys, model, cov, ids=None):
    """What the operational collector sends, except timezone = UTC and start_hour/end_hour (from `cov`) instead of forecast_days=7 (the intended Stage 1 changes)."""
    p = dict(latitude=",".join(str(pts[k]["lat"]) for k in keys), longitude=",".join(str(pts[k]["lon"]) for k in keys),
             hourly=rawfetch.HOURLY, models=model, start_hour=cov["start_hour_sent"], end_hour=cov["end_hour_sent"], timezone=TIMEZONE, wind_speed_unit="kmh")
    if ids is not None: p["location_id"] = ",".join(str(i) for i in ids)       # schema version 2: explicit, permanent IDs in coordinate order
    return p


def encode_body(content):
    try: return "utf-8", content.decode("utf-8")
    except UnicodeDecodeError:
        import base64; return "base64", base64.b64encode(content).decode("ascii")


def decode_body(response):
    """The original body bytes back from a stored `response` block."""
    if response["body_encoding"] == "base64":
        import base64; return base64.b64decode(response["body"])
    return response["body"].encode("utf-8")


def valid_time_utc(t, response_is_utc):
    """One provider time string -> (UTC string, had_explicit_offset). An explicit offset (Z, +11:00) is always honoured by conversion, never replaced; a string with no offset is
    taken as UTC only when the response itself says UTC with offset 0. Raises ValueError when it cannot be converted without guessing."""
    x = dt.datetime.fromisoformat(t)
    if x.tzinfo is not None: return utc_str(x), True
    if not response_is_utc: raise ValueError("no offset in a response that is not UTC")
    return utc_str(x.replace(tzinfo=dt.UTC)), False


def derive(body_bytes):
    """Convenience copy of the returned metadata and valid times; the body stays the evidence. Returns (derived or None, outcome) for a 200 body and never raises:
    a body that is not JSON, or whose structure cannot be read (entries or hourly not objects, time missing or not a list of strings, values not lists), is received_unparsable."""
    try:
        parsed = json.loads(body_bytes)
        shape = "list" if isinstance(parsed, list) else "object"; res = parsed if isinstance(parsed, list) else [parsed]
        if not res: return None, "received_unparsable"
        null_only = not rawfetch.has_values(res); entries = []
        for i, e in enumerate(res):
            hourly = e["hourly"]; times = hourly["time"]
            if not isinstance(hourly, dict) or not isinstance(times, list) or not all(isinstance(t, str) for t in times): return None, "received_unparsable"
            if not all(isinstance(v, list) for k, v in hourly.items()): return None, "received_unparsable"
            meta = {k: v for k, v in e.items() if k != "hourly"}; utc, note = None, None
            is_utc = meta.get("timezone") in UTC_LABELS and type(meta.get("utc_offset_seconds")) is int and meta["utc_offset_seconds"] == 0
            try:
                conv = [valid_time_utc(t, is_utc) for t in times]; utc = [c[0] for c in conv]
                if any(c[1] for c in conv): note = "some time strings carried an explicit offset and were converted with it"
            except (ValueError, TypeError):
                note = ("a time string could not be converted without guessing (no offset in a response that is not UTC with offset 0, or unreadable); no UTC list made, no local-time offsets applied")
            entries.append({"entry_index": i, "returned_metadata": meta, "hourly_variables": [k for k in hourly if k != "time"],
                            "valid_times_original": list(times), "valid_times_utc": utc, "valid_times_note": note})
        return {"response_shape": shape, "entries": entries}, ("received_all_null" if null_only else "received")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError): return None, "received_unparsable"


def body_block(content, hash_body=False):
    """{body_encoding, body, body_bytes} (+ sha256 of the received bytes, computed here before anything is saved, when hash_body: schema version 3)."""
    enc, body = encode_body(content)
    out = {"body_encoding": enc, "body": body, "body_bytes": len(content)}
    if hash_body: out["sha256"] = hashlib.sha256(content).hexdigest()
    return out


def attempt_body(model_record, n):
    """Original body bytes of attempt n (1-based) of a model record, or None if that attempt received no body. The attempt chosen as `response` keeps its body there only."""
    a = model_record["attempts"][n - 1]; b = a.get("body")
    if b is None: return None
    if b.get("stored_in") == "response": return decode_body(model_record["response"])
    return decode_body(b)


def fetch_model_raw(model, pts, keys, get, sleep, clock, cov, ids=None, on_attempt=None, hash_bodies=False):
    """One model, same retry rules as rawfetch.fetch_model (4 tries, 60 s timeout, 10/20/30 s waits, an all-null 200 is not retried).
    Returns the model record without metadata fields. Never raises for the request errors it knows (requests errors, ValueError, KeyError, TypeError). Request start is read just
    before each request. response_complete_utc is set only when an HTTP response (any status) was received, just after it returned; when the request itself failed, failure_utc is
    set instead and response_complete_utc stays null. Every body received is kept on its attempt; the last 200 body is the model's `response` (its attempt then points to it).
    Stage 3 (archivestore): `on_attempt(entry)` is called as soon as each attempt has ended, before any retry wait, so the attempt can be stored durably at once; `hash_bodies`
    adds the SHA-256 of each received body. Both default off, so version 1/2 records are unchanged."""
    params = request_params(pts, keys, model, cov, ids); attempts = []; response = None; derived = None; outcome = "no_response"
    for n in range(1, 5):
        start = clock(); entry = {"attempt": n, "request_start_utc": utc_str(start), "response_complete_utc": None, "failure_utc": None, "outcome": None,
                                  "http_status": None, "error_type": None, "error_text": None, "body": None}
        attempts.append(entry); retry = True
        try:
            r = get(rawfetch.URL, timeout=60, params=dict(params))
            done = clock(); entry["response_complete_utc"] = utc_str(done); entry["http_status"] = r.status_code
            content = r.content if isinstance(getattr(r, "content", None), bytes) else str(r.text).encode("utf-8")
            entry["body"] = body_block(content, hash_bodies)
            if r.status_code == 200:
                response = {"attempt": n, "http_status": 200, **entry["body"]}
                derived, outcome = derive(content); entry["outcome"] = outcome
                if outcome in ("received", "received_all_null"): retry = False        # an all-null answer counts as failed upstream and is not retried; kept as evidence here
                else: entry["error_type"] = "ValueError"
            else: entry["outcome"] = "http_error"; entry["error_text"] = str(r.text)[:MAX_ERROR_TEXT]
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            entry["failure_utc"] = utc_str(clock()); entry["outcome"] = "exception"; entry["error_type"] = type(e).__name__; entry["error_text"] = str(e)[:MAX_ERROR_TEXT] or None
        if on_attempt is not None: on_attempt(entry)
        if not retry: break
        if n < 4: sleep(10 * n)
    if response: attempts[response["attempt"] - 1]["body"] = {"stored_in": "response"}
    return {"model": model, "product_id": PRODUCT_IDS.get(model),
            "request": {"endpoint": rawfetch.URL, "params": params, "requested_points": [{"id": k, "lat": pts[k]["lat"], "lon": pts[k]["lon"], **({"location_id": ids[i]} if ids is not None else {})} for i, k in enumerate(keys)], "coverage": cov},
            "attempts": attempts, "outcome": outcome if response else "no_response", "response": response, "derived": derived if response else None}


def build_record(site, pts, keys, models, get, sleep, clock, latest, log_rows, tz, schema_version=SCHEMA_VERSION):
    """The whole archive document for one collection. Models are fetched one after another and kept apart; the coverage interval is fixed once, before the first request,
    so retries and later models cannot drift if the clock passes local midnight."""
    if schema_version not in SUPPORTED_VERSIONS: raise ValueError(f"unsupported schema version {schema_version}")
    ids = pointids.ids_for(keys) if schema_version == 2 else None          # raises before any request if a point has no registered ID
    first = clock(); cov = coverage_interval(first, tz); out = {}
    for m in models:
        rec = fetch_model_raw(m, pts, keys, get, sleep, clock, cov, ids)
        rep, src = reported_run_times(m, latest, log_rows, now=first)
        used = next((a for a in rec["attempts"] if rec["response"] and a["attempt"] == rec["response"]["attempt"]), None)
        rec["timestamps"] = {"confirmed_issue_time_utc": None, "confirmed_issue_time_note": CONFIRMED_NOTE, **rep,
                             "request_start_utc": used["request_start_utc"] if used else None, "response_complete_utc": used["response_complete_utc"] if used else None}
        rec["metadata_source"] = src; out[m] = rec
    return {"schema": SCHEMA, "schema_version": schema_version, "site": site, "provider": PROVIDER, "endpoint": rawfetch.URL,
            "archive_time_utc": utc_str(clock()), "archive_time_meaning": ARCHIVE_TIME_MEANING, "coverage": cov,
            "collector": {"name": "pgforecast.rawarchive", "stage": 1 if schema_version == 1 else 2}, "models": out}


def write_record(arch_dir, record, root=REPO_ROOT):
    """Version 1/2 writer (kept for compatibility and tests; new collections use archivestore, schema version 3). Never overwrites: the file is written to a unique temporary
    name in the same folder (O_EXCL), flushed and fsync'd, then given its final name with os.link, which fails atomically if the name exists (Stage 3 decision 2; it replaced
    a check-then-os.replace that two writers could race). Returns the path or None if that archive time already has a file. No checksum: that is schema version 3 only.
    The resolved directory is checked against the operational folders of `root` before it is created and again after, so no symbolic link can redirect the write."""
    import tempfile
    arch_dir = check_resolved(arch_dir, root); arch_dir.mkdir(parents=True, exist_ok=True); check_resolved(arch_dir, root)
    stamp = parse_utc(record["archive_time_utc"]).strftime("%Y-%m-%dT%H%M%S.%fZ")
    path = arch_dir / f"{stamp}.json.gz"
    fd, tmp = tempfile.mkstemp(dir=arch_dir, prefix="." + path.name + ".", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(filename=path.name, mode="wb", fileobj=raw) as gz: gz.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
            raw.flush(); os.fsync(raw.fileno())
        try: os.link(tmp, path)
        except FileExistsError: return None
        return path
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass


def read_record(path):
    """Read a version 1/2 file back (the compatibility path: these files have no collection-time checksum and are never reported as Stage 3 verified), refusing other schemas
    or versions. Version 3 files are refused here on purpose: they may only be read through archivestore.read_verified, which checks their separate checksum record."""
    with gzip.open(path, "rt", encoding="utf-8") as f: d = json.load(f)
    if d.get("schema") == SCHEMA and d.get("schema_version") == 3: raise ValueError("schema version 3 archive: read it with archivestore.read_verified (checksum verification)")
    if d.get("schema") != SCHEMA or d.get("schema_version") not in SUPPORTED_VERSIONS: raise ValueError(f"not a {SCHEMA} v{'/'.join(map(str, SUPPORTED_VERSIONS))} file")
    return d
