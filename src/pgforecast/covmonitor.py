"""Collection-integrity Stage 2 (CLOSED 2026-12-07; local, NOT deployed): local, replayable monitoring of provider coverage changes (variable availability, units, coverage, unexpected variables).

LOCAL AND READ-ONLY with respect to the raw archives and the register. It turns assessments (rawalign) into evidence, stores the evidence in a monitoring state file, and FLAGS
changes for MANUAL REVIEW. It never edits coverage_register, never activates or removes an input, never relaxes a safety requirement, sends no alerts, makes no request.

OBSERVATION (one per source archive; deterministic from the assessment): for each model, `items` {item: state} where item is
  variable:<name>   state available | absent | mixed        expected: coverage_register.expected_state
  unit:<name>       state = the unit string, UNIT_MISSING ('<missing>': numbers returned with no unit metadata) or mixed   expected: coverage_register.expected_unit
                    (recorded from what each location returned, independently of whether the values were accepted into aligned data and of the variable's availability)
  coverage:hours    state full | incomplete                  expected: full
  new_variable:<n>  state present                            expected: absent (a variable nobody asked for appeared)
 A model is AMBIGUOUS for this archive (and gives no items at all, so it cannot count as evidence of anything) when: no response / failed request / unparsable or invalid response,
 coverage interval invalid, no clean point, or no expected-available variable has values anywhere (an all-null answer is a known failure mode, not proof that everything was removed).
 A point is CLEAN when its location was established and its times are valid. A variable at a clean point is `available` (values returned, no nulls, none malformed; read from what was
 RETURNED, so a rejected unit does not hide it), `absent` (key missing or every hour null), `mixed` (some of each) or ambiguous (rejected array length, nothing usable): ambiguous gives no state.
 GEOGRAPHY: the requested locations are the ones recorded in the archive's own request. `variable:` and `coverage:hours` items are produced only when EVERY requested location is clean (and,
 for a variable, unambiguous at each); a missing, rejected or ambiguously identified location makes them unknown (no item), never evidence of removal or of full coverage. Across the locations the
 states must agree or the model state is `mixed`. Each observation also lists `locations` (clean / unknown + reason) and `unknown_locations`.
DAY (a QUALIFYING DAY): the calendar day is the site's local day of the collection (coverage.first_local_day, so a 07:45 and a 19:45 run share one day and daylight-saving cannot split it).
 For each (model, item) the day's states come from every unambiguous archive of that day. All equal -> the day's state is that state (it QUALIFIES). Archives that disagree, or any `mixed`
 -> the day is INCONSISTENT: it qualifies for nothing and ends any run. No unambiguous archive for the item that day -> NO EVIDENCE: the day is a gap and ends any run.
 So repeated assessments or several collections on one day count once, failed requests and ambiguous responses never count, and missing days interrupt (never extend) a run.
RUN: consecutive calendar days with the SAME state, different from the expected one. When a run reaches the threshold (DEFAULT_THRESHOLD_DAYS = 7, configurable) the change is flagged
 for review (`flags`); shorter deviating runs are listed under `watching`. Seven days is a review trigger, not proof that a variable is permanently available or removed.
STATE FILE: {"state_version", "archives": {archive_time_utc: observation}}. Keyed by archive, so replaying an archive replaces its own entry and never duplicates evidence; streaks and flags
 are recomputed from the stored observations every time (nothing cumulative is kept)."""
import datetime as dt, json
from pathlib import Path

from . import coverage_register as reg

STATE_VERSION = 1
DEFAULT_THRESHOLD_DAYS = 7


UNIT_MISSING = "<missing>"      # unit evidence state for numbers returned with NO unit metadata (never a real unit string; distinct from an explicitly changed unit)


def _clean_point(pa):
    return bool(pa.get("identity")) and pa.get("timestamps") != "invalid" and isinstance(pa.get("timestamps"), dict) and "variables" in pa


def _var_state(info):
    """Availability of one variable at one location, from what was RETURNED (info['returned'], recorded before any unit gate), so a rejected unit never hides a presence or absence."""
    st = info.get("status")
    if st == "length_mismatch": return None
    if st in ("variable_missing", "known_limitation_absent"): return "absent"
    ok, nul, bad, mt = (info.get("returned") or info).get("ok", 0), (info.get("returned") or info).get("null", 0), (info.get("returned") or info).get("malformed", 0), (info.get("returned") or info).get("missing_time", 0)
    if ok > 0 and nul == 0 and bad == 0: return "available"
    if ok > 0: return "mixed"
    if ok == 0 and bad == 0 and nul > 0 and mt == 0: return "absent"
    return None


def _unit_evidence(info):
    """The unit a variable came back with at one location: the string, UNIT_MISSING if numbers arrived with no unit metadata, or None (no evidence)."""
    u = info.get("unit")
    if isinstance(u, str): return u
    return UNIT_MISSING if info.get("availability") == "values_returned" else None


def _agree(states):
    s = set(states)
    return None if not s else (next(iter(s)) if len(s) == 1 else "mixed")


def observe_model(model, ma):
    """-> (items dict, ambiguous reason or None, location evidence {point: 'clean' | 'unknown: why'}) for one model assessment.
    LOCATIONS: the requested locations are those recorded in the assessment (taken from the archive's own request, never a constant). A location is CLEAN when it was positively identified and its
    times are valid. Model-wide items about variable availability and hourly coverage need EVERY requested location clean (and, for a variable, an unambiguous state at each); otherwise the item
    is simply not produced: unknown, never evidence of removal. Unit and new-variable evidence is recorded from the clean locations (what a location returned is a fact about that response)."""
    pts = ma.get("points", {}); loc = {p: ("clean" if _clean_point(pa) else "unknown: " + str(((pa.get("issues") or ["no usable response"])[0]))[:120]) for p, pa in sorted(pts.items())}
    if ma.get("outcome") not in ("received",) or ma.get("coverage_problems"): return {}, f"outcome {ma.get('outcome')}", loc
    clean = {p: pa for p, pa in pts.items() if _clean_point(pa)}
    if not clean: return {}, "no clean point", loc
    names = sorted({v for pa in clean.values() for v in pa["variables"]})
    # sanity gate: an answer in which no expected-available variable has values at any clean location is a known failure mode (all-null), not proof that everything was removed
    real = any(_var_state(pa["variables"][v]) == "available" and reg.expected_state(model, v) == "available" for pa in clean.values() for v in pa["variables"])
    if not real: return {}, "no expected-available variable has values (all-null or unusable answer)", loc
    items = {}; every = len(clean) == len(pts) and bool(pts)
    for v in names:
        if not every: break                                        # a missing/rejected/ambiguous location: availability is unknown, not removal
        if any(v not in pa["variables"] for pa in clean.values()): continue
        sts = [_var_state(pa["variables"][v]) for pa in clean.values()]
        if any(x is None for x in sts): continue
        items[f"variable:{v}"] = _agree(sts)
    for v in names:                                                # unit evidence is independent of availability and of whether the values were accepted
        us = [_unit_evidence(pa["variables"][v]) for pa in clean.values() if v in pa["variables"]]; us = [u for u in us if u is not None]
        if us: items[f"unit:{v}"] = _agree(us)
    if every: items["coverage:hours"] = "full" if all(pa["timestamps"]["missing_expected"] == 0 and not pa["timestamps"]["duplicates"] and not pa["timestamps"]["unexpected"] for pa in clean.values()) else "incomplete"
    for pa in clean.values():
        for v in pa.get("unexpected_variables", []): items[f"new_variable:{v}"] = "present"
    return items, None, loc


def expected(model, item):
    kind, _, name = item.partition(":")
    if kind == "variable": return reg.expected_state(model, name)
    if kind == "unit": return reg.expected_unit(model, name)
    if kind == "coverage": return "full"
    return "absent"           # new_variable


def observe(assessment):
    """One observation from a rawalign assessment: {archive_id, day, assessment_version, coverage_register_version, source_sha256, models{m: {items, ambiguous, deviations}}}.
    `deviations` are the immediate per-collection differences from the register (visible at once, whatever the day count)."""
    src = assessment["source"]; cov = assessment.get("coverage") or {}; models = {}
    for m, ma in assessment["models"].items():
        items, why, loc = observe_model(m, ma)
        dev = sorted(i for i, s in items.items() if s != expected(m, i))
        models[m] = {"items": items, "ambiguous": why, "deviations": dev, "locations": loc, "unknown_locations": sorted(p for p, x in loc.items() if x != "clean")}
    return {"archive_id": src["archive_time_utc"], "day": cov.get("first_local_day"), "assessment_version": assessment["assessment_version"],
            "coverage_register_version": assessment["coverage_register_version"], "source_sha256": src.get("sha256"), "models": models}


def new_state(): return {"state_version": STATE_VERSION, "archives": {}}


def add(state, obs):
    """Idempotent: the observation replaces the entry with the same archive_id. Returns True if the stored state changed. An observation without a day cannot be used and is refused."""
    if not obs.get("day"): raise ValueError("observation has no calendar day")
    if state["archives"].get(obs["archive_id"]) == obs: return False
    state["archives"][obs["archive_id"]] = obs; return True


def day_states(state):
    """{(model, item): {day: state or 'inconsistent'}} from every stored observation (ambiguous models contribute nothing)."""
    raw = {}
    for o in state["archives"].values():
        for m, mo in o["models"].items():
            for item, s in mo["items"].items(): raw.setdefault((m, item), {}).setdefault(o["day"], []).append(s)
    return {k: {d: (v[0] if len(set(v)) == 1 and v[0] != "mixed" else "inconsistent") for d, v in days.items()} for k, days in raw.items()}


def review(state, threshold_days=DEFAULT_THRESHOLD_DAYS):
    """Flags (runs of >= threshold_days) and watching (shorter deviating runs). Recomputed from the stored evidence; deterministic."""
    if threshold_days < 1: raise ValueError("threshold must be at least 1 day")
    flags, watching = [], []
    for (m, item), days in sorted(day_states(state).items()):
        exp = expected(m, item); ds = sorted(days); i = 0
        while i < len(ds):
            s = days[ds[i]]
            if s == exp or s == "inconsistent": i += 1; continue
            j = i
            while (j + 1 < len(ds) and days[ds[j + 1]] == s and dt.date.fromisoformat(ds[j + 1]) - dt.date.fromisoformat(ds[j]) == dt.timedelta(days=1)): j += 1
            n = j - i + 1
            rec = {"model": m, "item": item, "expected": exp, "observed": s, "first_day": ds[i], "last_day": ds[j], "days": n}
            if n >= threshold_days:
                rec["reached_threshold_on"] = (dt.date.fromisoformat(ds[i]) + dt.timedelta(days=threshold_days - 1)).isoformat()
                rec["action"] = "MANUAL REVIEW: nothing was changed; the register and all inputs are untouched"; flags.append(rec)
            else: watching.append(rec)
            i = j + 1
    return {"threshold_days": threshold_days, "register_version": reg.REGISTER_VERSION, "flags": flags, "watching": watching}


def read_state(path):
    try: d = json.loads(Path(path).read_text())
    except FileNotFoundError: return new_state()
    if d.get("state_version") != STATE_VERSION: raise ValueError("unsupported monitoring state version")
    return d


def write_state(path, state):
    """Deterministic JSON; atomic by rename."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True)); tmp.replace(path)
