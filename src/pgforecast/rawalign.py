"""Collection-integrity Stage 2 (CLOSED 2026-12-07 after independent verification; local and read-only, committed as a Git checkpoint, NOT deployed, not in the daily job): align a Stage 1 raw archive record by validated UTC time and requested point id, and classify completeness.

Input: a version 1/2 record (rawarchive.read_record) or a version 3 record read and checksum-verified by archivestore.read_verified (Stage 3, 2026-12-07; same identity rules as
version 2; refused unless the caller marks it verified). Output: an assessment dict (plus aligned values on request). Read-only: it never changes the record, never makes a request,
and is not used by any operational script. It RE-PARSES each model's original response body (rawarchive.decode_body) and does not trust `derived`.

ALIGNMENT RULES
 * Values are paired with a time only inside the same response entry (hourly.time[i] with hourly.<var>[i]); nothing is ever matched across models or entries by array position.
 * Time: each string -> UTC with rawarchive.valid_time_utc (explicit offset honoured; naive only when the entry says UTC/GMT with offset 0). Unconvertible = entry time-invalid.
 * Point: an entry is tied to a requested point by `location_id` (see IDENTITY), cross-checked with its returned coordinates. Order alone never establishes identity.
 * Nothing is truncated, interpolated, filled, substituted or blended. A variable whose array length differs from the time array is rejected whole (no way to know which hours).
IDENTITY, schema version 2 (explicit IDs, approved 2026-12-06; live test of 6 requests: IDs 101/102 returned for both points in both orders, all three models): the request carried
  a permanent `location_id` per point (pointids.POINT_IDS). An entry is `established` only if its `location_id` is an int (not bool) EXACTLY equal to the ID requested for a point,
  claimed by no other entry, and the requested ID itself agrees with the register. Missing, duplicate, non-integer or unrequested IDs are rejected (never guessed from order or
  elimination). Returned coordinates within COORD_TOL_DEG are a SECONDARY integrity check, never the way a location is identified.
IDENTITY, schema version 1 (documented limitation; Open-Meteo's documentation does not describe location_id; observed 2026-12-06: entry 0 has NO location_id,
  entries 1..6 carry 1..6 = the 0-based position of the requested point). Two passes. Pass 1: an entry carrying a location_id is `established` when the id is an int in range, no other
  entry claims it and its returned latitude/longitude lie within COORD_TOL_DEG of the requested point. Pass 2 (corrected 2026-12-07, independent verification): the ONE entry without a
  location_id is placed as point 0 by elimination only if the entry count equals the request count and every other requested location (ids 1..n-1) was positively and uniquely
  identified in pass 1 (one entry each, coordinates valid), and its own coordinates then agree. Otherwise it is `ambiguous` (or `coordinate_mismatch`): its values stay out of aligned data and
  the other locations are still processed. A requested point no established entry maps to is `missing`; entries mapping to no requested point are `unexpected`. Points sharing one model grid
  cell (same returned lat/lon) are listed in `shares_grid_with`: coordinates cannot tell them apart, location_id does.
COMPLETENESS (per model x point x variable x expected hour; a variable-hour is `ok` (finite number), `null`, `malformed`, or `missing_time`)
  Expected hours = coverage.start_utc, +1 h ... for hours_required (167/168/169); the one hour at end_utc_exclusive is the observed INCLUSIVE end hour: kept, never missing or unexpected.
  Expected variables = those in request.params.hourly minus the model's KNOWN_LIMITATIONS that are all-null. complete = every expected cell ok and no validation issue; failed = no ok cell for
  the expected data (or identity not established, or no response); partial = anything between, or any validation issue (duplicate / unexpected / out-of-order times, rejected variable length).
  A point is judged on its expected variables, a model on its points. One model failing never changes another.
WARNINGS are kept apart from completeness: out-of-order timestamps (re-ordered together with their values), a variable the register expects unavailable that now has values (`newly_available`),
  variables nobody asked for (`unexpected_variable`, kept only in the original body). They never change a class.
AVAILABILITY, VALIDITY, USABILITY (separate per variable and point; corrected 2026-12-07): `availability` = did numerical values come back (`values_returned` / `no_values`); `unit_validity` =
  is the returned unit present and EXACTLY the approved one (coverage_register.approved_unit): `approved` / `missing` / `unapproved` / `not_applicable` (variable absent); `usable` = may the values
  enter aligned data. Numbers with a missing or unapproved unit are rejected from aligned data (status `unit_missing` / `unit_mismatch`), never converted, never auto-accepted; a REQUIRED variable
  rejected this way leaves the point partial. A variable the register expects unavailable that starts returning numbers is flagged `newly_available` whatever its unit; with an unapproved unit it is
  preserved in the original response only and is not required. `returned` keeps the availability counts as they came back, before any unit gate (covmonitor reads these). Original responses are
  always preserved whatever the classification.
EXPECTATIONS come from coverage_register (versioned); the aligner never edits them."""
import datetime as dt, json, math

from . import coverage_register, pointids, rawarchive

STAGE2_VERSION = 3
ASSESSABLE_VERSIONS = (1, 2, 3)  # 3 = Stage 3 archives; the caller must have read them with archivestore.read_verified (checksum verified)
COORD_TOL_DEG = 0.25       # largest observed offset between a requested point and its returned grid cell is about 0.13 deg (ECMWF 0.25 deg grid); 0.25 leaves room, not a free pass
KNOWN_LIMITATIONS = coverage_register.unavailable_map()      # expectations from the versioned register (observed, not proven permanent)
HOUR = dt.timedelta(hours=1)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def expected_hours(cov):
    """(expected list of aware UTC datetimes, the inclusive end hour or None, problems). Recomputed from the stored UTC bounds; hours_required must agree."""
    start, end = rawarchive.parse_utc(cov.get("start_utc")), rawarchive.parse_utc(cov.get("end_utc_exclusive"))
    if start is None or end is None or end <= start: return [], None, ["coverage bounds missing or invalid"]
    n = int((end - start) / HOUR); probs = []
    if (end - start) != n * HOUR: probs.append("coverage interval is not a whole number of hours")
    if n != cov.get("hours_required"): probs.append(f"hours_required {cov.get('hours_required')} disagrees with the stored bounds ({n})")
    return [start + k * HOUR for k in range(n)], end, probs


def _entry_times(hourly, response_is_utc):
    """(list of aware UTC datetimes or None, problem). None = at least one string cannot be converted without guessing."""
    times = hourly.get("time")
    if not isinstance(times, list): return None, "time is not a list"
    out = []
    for t in times:
        try:
            if not isinstance(t, str): raise ValueError
            out.append(dt.datetime.strptime(rawarchive.valid_time_utc(t, response_is_utc)[0], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=dt.UTC))
        except (ValueError, TypeError): return None, f"time string not convertible to UTC without guessing: {t!r}"
    return out, None


def identify_v1(entries, requested):
    """Map response entries to requested points. Returns (mapping {point id: entry index}, per_entry list of dicts, missing point ids, unexpected entry indexes).
    Pass 1 places entries that carry an explicit location_id (an int in range, claimed by no other entry, coordinates within tolerance). Pass 2 may place the ONE entry without an id as
    point 0 by elimination, only if every other requested location has been positively and uniquely identified in pass 1 (exactly ids 1..n-1, one entry each) and the entry count equals the
    request count; otherwise that entry is `ambiguous` and its values stay out of aligned data."""
    n = len(requested); claims = {}; per = []
    for i, e in enumerate(entries):
        lid = e.get("location_id") if isinstance(e, dict) else None; has = isinstance(e, dict) and "location_id" in e
        per.append({"entry_index": i, "location_id": lid if has else None, "has_location_id": has})
        if has and type(lid) is int and 0 <= lid < n: claims.setdefault(lid, []).append(i)

    def place(p, target, basis):
        """Coordinate check (kept from the original rule); sets the entry's status, returns True if established."""
        e = entries[p["entry_index"]]; r = requested[target]; la, lo = e.get("latitude"), e.get("longitude")
        if not (_is_num(la) and _is_num(lo)) or abs(la - r["lat"]) > COORD_TOL_DEG or abs(lo - r["lon"]) > COORD_TOL_DEG:
            p["point_id"] = None; p["basis"] = None
            p["status"] = f"coordinate_mismatch: returned {la!r},{lo!r} vs requested {r['lat']},{r['lon']} (tolerance {COORD_TOL_DEG} deg)"; return False
        p["point_id"] = r["id"]; p["basis"] = basis; p["status"] = "established"; return True

    placed = {}
    for p in per:
        i = p["entry_index"]; e = entries[i]; lid = p["location_id"]; p["point_id"] = None; p["basis"] = None; p["status"] = None
        if not isinstance(e, dict): p["status"] = "ambiguous: entry is not an object"
        elif p["has_location_id"]:
            if type(lid) is not int or not 0 <= lid < n: p["status"] = f"ambiguous: location_id {lid!r} is not an integer in 0..{n-1}"
            elif len(claims.get(lid, [])) > 1: p["status"] = f"ambiguous: location_id {lid} claimed by {len(claims[lid])} entries"
            elif place(p, lid, "location_id"): placed[lid] = i
    idless = [p for p in per if isinstance(entries[p["entry_index"]], dict) and not p["has_location_id"]]
    for p in idless:
        i = p["entry_index"]
        if len(idless) == 1 and len(entries) == n and set(placed) == set(range(1, n)) and place(p, 0, "elimination (only entry without location_id; every other location positively and uniquely identified)"): placed[0] = i
        elif p["status"] is None: p["status"] = "ambiguous: no location_id and the id cannot be established by elimination (every other location must be positively and uniquely identified first)"
    mapping = {requested[t]["id"]: i for t, i in placed.items()}
    bad = [p["entry_index"] for p in per if not p["point_id"]]
    for p in per:        # shared grid cells (informational: coordinates cannot separate these points)
        if p["point_id"]:
            e = entries[p["entry_index"]]
            p["shares_grid_with"] = [q["point_id"] for q in per if q is not p and q["point_id"] and entries[q["entry_index"]].get("latitude") == e.get("latitude")
                                     and entries[q["entry_index"]].get("longitude") == e.get("longitude")]
    return mapping, per, [r["id"] for r in requested if r["id"] not in mapping], bad


def identify_v2(entries, requested):
    """Schema version 2: exact explicit-ID matching. Same return shape as identify_v1. Coordinates are only a secondary check."""
    want = {r.get("location_id"): r for r in requested}; per = []; claims = {}
    for i, e in enumerate(entries):
        lid = e.get("location_id") if isinstance(e, dict) else None; ok = type(lid) is int
        per.append({"entry_index": i, "location_id": lid if ok else None, "has_location_id": isinstance(e, dict) and "location_id" in e})
        if ok: claims.setdefault(lid, []).append(i)
    mapping, bad = {}, []
    for p in per:
        i = p["entry_index"]; e = entries[i]; lid = p["location_id"]; st = None; r = None
        if not isinstance(e, dict): st = "rejected: entry is not an object"
        elif not p["has_location_id"]: st = "rejected: no location_id in a version 2 response"
        elif lid is None: st = f"rejected: location_id {e.get('location_id')!r} is not an integer"
        elif lid not in want: st = f"rejected: unexpected location_id {lid} (not requested)"
        elif len(claims[lid]) > 1: st = f"rejected: location_id {lid} returned by {len(claims[lid])} entries"
        else:
            r = want[lid]; la, lo = e.get("latitude"), e.get("longitude")
            if not (_is_num(la) and _is_num(lo)) or abs(la - r["lat"]) > COORD_TOL_DEG or abs(lo - r["lon"]) > COORD_TOL_DEG:
                st = f"coordinate_mismatch: returned {la!r},{lo!r} vs requested {r['lat']},{r['lon']} (tolerance {COORD_TOL_DEG} deg)"; r = None
        p["point_id"] = r["id"] if r else None
        p["basis"] = "explicit location_id (exact match)" if r else None
        p["status"] = "established" if r else st
        if r: mapping[r["id"]] = i
        else: bad.append(i)
    for p in per:
        if p["point_id"]:
            e = entries[p["entry_index"]]
            p["shares_grid_with"] = [q["point_id"] for q in per if q is not p and q["point_id"] and entries[q["entry_index"]].get("latitude") == e.get("latitude")
                                     and entries[q["entry_index"]].get("longitude") == e.get("longitude")]
    return mapping, per, [r["id"] for r in requested if r["id"] not in mapping], bad


def identify(entries, requested, schema_version=1):
    return (identify_v2 if schema_version >= 2 else identify_v1)(entries, requested)       # version 3 (Stage 3) uses the version 2 explicit-ID rules unchanged


def _classify_cells(n_ok, n_expected):
    return "complete" if n_ok == n_expected else ("failed" if n_ok == 0 else "partial")


def assess_point(entry, response_is_utc, exp, incl_end, variables, limits, want_values, model=None):
    """One model x one point. Returns (point assessment, aligned values {var: {utc str: value}}). `issues` decide the class; `warnings` never do."""
    hourly = entry.get("hourly") if isinstance(entry.get("hourly"), dict) else None
    out = {"issues": [], "warnings": [], "variables": {}, "hours_expected": len(exp)}; aligned = {}
    if hourly is None: out["issues"].append("no hourly block"); out["class"] = "failed"; return out, aligned
    times, prob = _entry_times(hourly, response_is_utc)
    if times is None:
        out["issues"].append(prob); out["class"] = "failed"; out["timestamps"] = "invalid"; return out, aligned
    expset = set(exp); seen = {}; dup = set()
    for i, t in enumerate(times):
        if t in seen: dup.add(t)
        seen.setdefault(t, i)
    unexpected = sorted(t for t in seen if t not in expset and t != incl_end)
    missing = [t for t in exp if t not in seen]
    ordered = all(a < b for a, b in zip(times, times[1:]))
    out["timestamps"] = {"count": len(times), "duplicates": [rawarchive.utc_str(t) for t in sorted(dup)], "unexpected": [rawarchive.utc_str(t) for t in unexpected],
                         "missing_expected": len(missing), "missing_first": rawarchive.utc_str(missing[0]) if missing else None,
                         "inclusive_end_hour_present": incl_end in seen, "in_order": ordered}
    if dup: out["issues"].append(f"{len(dup)} duplicate timestamp(s): the affected hours are excluded for every variable")
    if unexpected: out["issues"].append(f"{len(unexpected)} unexpected timestamp(s) outside the coverage interval: kept in the response, excluded from aligned data")
    if not ordered: out["warnings"].append("ordering: timestamps arrived out of chronological order; re-ordered together with their values (original response unchanged)")
    if missing: out["issues"].append(f"{len(missing)} expected hour(s) missing from the time array")
    unexpected_vars = sorted(k for k in hourly if k != "time" and k not in variables)
    if unexpected_vars:
        out["unexpected_variables"] = unexpected_vars
        out["warnings"].append("unexpected_variable: " + ", ".join(unexpected_vars) + " (not requested; preserved in the original response only)")
    units = entry.get("hourly_units") if isinstance(entry.get("hourly_units"), dict) else {}
    usable_t = {t: i for t, i in seen.items() if t not in dup and (t in expset)}
    for v in variables:
        arr = hourly.get(v); info = {"limitation": v in limits}
        eu = coverage_register.expected_unit(model, v); ou = units.get(v); info["unit"] = ou if isinstance(ou, str) else None
        approved = coverage_register.approved_unit(v)
        # THREE SEPARATE QUESTIONS. availability: did numbers come back? validity: is the unit present and the approved one? usable: may the values enter aligned data?
        returned_n = sum(1 for x in arr if _is_num(x)) if isinstance(arr, list) else 0
        info["availability"] = "values_returned" if returned_n else "no_values"
        if arr is None: info["unit_validity"] = "not_applicable"
        elif not isinstance(ou, str): info["unit_validity"] = "missing"
        elif approved is None or ou != approved: info["unit_validity"] = "unapproved"
        else: info["unit_validity"] = "approved"
        info["usable"] = False
        unit_bad = returned_n > 0 and info["unit_validity"] != "approved"       # numbers without an approved unit are kept in the response, never passed on
        if not returned_n and isinstance(ou, str) and eu is not None and ou != eu and v not in limits:
            out["warnings"].append(f"{v}: unit {ou!r} differs from the expected {eu!r} (no numerical values returned)")
        elif not returned_n and not isinstance(ou, str) and arr is not None and v not in limits: out["warnings"].append(f"{v}: unit not reported (no numerical values returned)")
        if arr is None:
            info.update(status="known_limitation_absent" if v in limits else "variable_missing", ok=0, null=0, malformed=0, missing_time=len(exp)); out["variables"][v] = info; continue
        if not isinstance(arr, list) or len(arr) != len(times):
            info.update(status="length_mismatch", values_length=len(arr) if isinstance(arr, list) else None, time_length=len(times), ok=0, null=0, malformed=0, missing_time=len(exp))
            out["issues"].append(f"{v}: array length {info['values_length']} != time length {len(times)}: variable rejected whole"); out["variables"][v] = info; continue
        ok = nul = bad = 0; vals = {}
        for t in exp + ([incl_end] if incl_end else []):
            i = seen.get(t)
            if i is None or t in dup or (t not in expset and t != incl_end): continue
            x = arr[i]; counted = t in expset          # the inclusive end hour is kept but never counted as expected
            if _is_num(x):
                vals[rawarchive.utc_str(t)] = x; ok += counted
            elif x is None: nul += counted
            else: bad += counted
        miss_t = sum(1 for t in exp if t not in usable_t)
        info["returned"] = {"ok": ok, "null": nul, "malformed": bad, "missing_time": miss_t}       # availability evidence, independent of the unit gate (read by covmonitor)
        if v in limits and returned_n:
            why = "unit not reported" if info["unit_validity"] == "missing" else (f"unit {ou!r} is not the approved {approved!r}" if info["unit_validity"] == "unapproved" else "unit approved")
            out["warnings"].append(f"newly_available: {v} has values although the register expects it unavailable ({why}; " + ("preserved in the original response only, not passed on" if unit_bad else "kept")
                                   + "; manual review, nothing activated)")
        if unit_bad:
            miss = info["unit_validity"] == "missing"
            info.update(status="unit_missing" if miss else "unit_mismatch", ok=0, null=0, malformed=0, missing_time=len(exp))
            if v in limits: info["note"] = "values returned for a variable the register expects unavailable; unit not approved: not required, not passed on"
            else: out["issues"].append(f"{v}: " + ("unit not reported" if miss else f"unit {ou!r} differs from the approved {approved!r}") + ": variable rejected (values with a missing or unapproved unit are not passed on)")
            out["variables"][v] = info; continue
        info.update(ok=ok, null=nul, malformed=bad, missing_time=miss_t)
        if v in limits and ok == 0 and bad == 0: info["status"] = "known_limitation"
        else:
            info["status"] = _classify_cells(ok, len(exp))
            if v in limits and (ok or vals): info["note"] = "register expects this variable unavailable but values are present: kept"
        if vals and info["status"] != "known_limitation": aligned[v] = vals; info["usable"] = True
        if bad: out["issues"].append(f"{v}: {bad} malformed value(s) (not a finite number): excluded")
        out["variables"][v] = info
    req = [v for v, i in out["variables"].items() if i["status"] not in ("known_limitation", "known_limitation_absent") and not (i["limitation"] and i["status"] in ("unit_mismatch", "unit_missing"))]
    ok_total = sum(out["variables"][v]["ok"] for v in req); exp_total = len(req) * len(exp)
    out["required_variables"] = len(req); out["cells_expected"] = exp_total; out["cells_ok"] = ok_total
    unexpected_missing = [v for v in req if out["variables"][v]["status"] in ("variable_missing", "length_mismatch", "unit_mismatch", "unit_missing")]
    if unexpected_missing: out["issues"].append("unexpected missing/rejected variables: " + ", ".join(unexpected_missing))
    nulls = {v: i["null"] for v, i in out["variables"].items() if i.get("null") and i["status"] != "known_limitation"}
    if nulls: out["issues"].append(f"unexpected null values in {len(nulls)} variable(s) ({sum(nulls.values())} cells)")
    cls = _classify_cells(ok_total, exp_total) if exp_total else "failed"
    if cls == "complete" and out["issues"]: cls = "partial"
    out["class"] = cls
    return out, (aligned if want_values else {})


def assess_model(rec, want_values=False, schema_version=1):
    """One model record -> (assessment, aligned {point: {var: {utc: value}}}). Never raises on a bad body."""
    out = {"model": rec["model"], "outcome": rec["outcome"], "issues": [], "warnings": [], "points": {}}; aligned = {}
    reqd = rec["request"]["requested_points"]; cov = rec["request"]["coverage"]
    exp, incl, cprob = expected_hours(cov); out["coverage_problems"] = cprob
    pids = [p["id"] for p in reqd]
    def fail(reason):
        out["issues"].append(reason); out["class"] = "failed"
        for p in pids: out["points"][p] = {"class": "failed", "issues": [reason], "warnings": [], "identity": None}
        return out, aligned
    if rec["response"] is None: return fail("no response received (outcome no_response)")
    if not exp or cprob: return fail("coverage interval invalid or inconsistent: " + "; ".join(cprob))
    if schema_version >= 2:
        reg = pointids.POINT_IDS; ids = [p.get("location_id") for p in reqd]
        if any(type(i) is not int for i in ids) or len(set(ids)) != len(ids): return fail("version 2 record: requested location IDs missing, non-integer or duplicated")
        wrong = [p["id"] for p in reqd if reg.get(p["id"]) != p["location_id"]]
        if wrong: return fail(f"requested location IDs disagree with the permanent register for: {wrong}")
    try:
        body = json.loads(rawarchive.decode_body(rec["response"]))
        entries = body if isinstance(body, list) else [body]
        if not entries or not all(isinstance(e, dict) for e in entries): return fail("response body is not a list of point objects")
    except (ValueError, RecursionError, TypeError, KeyError): return fail("original response body could not be parsed")
    variables = [v for v in rec["request"]["params"]["hourly"].split(",") if v]
    limits = set(KNOWN_LIMITATIONS.get(rec["model"], ()))
    mapping, per, missing, bad = identify(entries, reqd, schema_version)
    out["identity"] = {"method": "explicit location_id" if schema_version >= 2 else "v1: location_id by position/elimination", "entries_returned": len(entries),
                       "entries_requested": len(reqd), "per_entry": per, "missing_points": missing, "rejected_entries": bad}
    if len(entries) != len(reqd): out["issues"].append(f"{len(entries)} entries returned for {len(reqd)} requested points")
    for p in pids:
        if p not in mapping:
            out["points"][p] = {"class": "failed", "issues": ["location not established: no entry reliably identified as this point"], "warnings": [], "identity": None}; continue
        e = entries[mapping[p]]; is_utc = e.get("timezone") in rawarchive.UTC_LABELS and type(e.get("utc_offset_seconds")) is int and e["utc_offset_seconds"] == 0
        pa, al = assess_point(e, is_utc, exp, incl, variables, limits, want_values, rec["model"])
        pa["identity"] = next(x for x in per if x["entry_index"] == mapping[p])
        out["points"][p] = pa
        if want_values: aligned[p] = al
    out["warnings"] = sorted({w for x in out["points"].values() for w in x.get("warnings", [])})
    classes = [x["class"] for x in out["points"].values()]
    out["class"] = "complete" if all(c == "complete" for c in classes) and not out["issues"] else ("failed" if all(c == "failed" for c in classes) else "partial")
    return out, aligned


def assess_record(record, want_values=False, source=None):
    """Assess every model of a version 1, 2 or 3 record independently. `source` (optional dict, e.g. file name and sha256) is copied into the result. A version 3 (Stage 3)
    record is accepted only with source["stage3_verified"] True, set by the caller that read it through archivestore.read_verified; its archive_id and collection status go into
    `source` (version 1/2 results are byte-for-byte unchanged).
    Returns (assessment, aligned {model: {point: {var: {utc: value}}}}). The result holds no wall-clock time, so the same archive always gives the same assessment."""
    if record.get("schema") != rawarchive.SCHEMA or record.get("schema_version") not in ASSESSABLE_VERSIONS: raise ValueError("not a supported raw archive record")
    ver = record["schema_version"]; res, al = {}, {}
    if ver >= 3 and not (source or {}).get("stage3_verified") is True:     # decision 6: an unverified Stage 3 archive never enters downstream processing
        raise ValueError("schema version 3 record not marked as read through archivestore.read_verified (checksum verification); refused")
    ident = {"archive_id": record.get("archive_id"), "collection_status": (record.get("collection") or {}).get("status")} if ver >= 3 else {}      # Stage 3 identity; nothing added for v1/2
    for m, rec in record["models"].items():
        try: res[m], al[m] = assess_model(rec, want_values, ver)
        except Exception as e:                                 # one model's failure must not stop or change the others
            res[m] = {"model": m, "class": "failed", "issues": [f"assessment error: {type(e).__name__}"], "warnings": [], "points": {}}; al[m] = {}
    return {"assessment_version": STAGE2_VERSION, "coverage_register_version": coverage_register.REGISTER_VERSION, "source": {"archive_time_utc": record.get("archive_time_utc"),
            "schema_version": ver, **ident, **(source or {})}, "coverage": record.get("coverage"), "known_limitations": {m: list(v) for m, v in KNOWN_LIMITATIONS.items()},
            "coordinate_tolerance_deg": COORD_TOL_DEG, "models": res}, al
