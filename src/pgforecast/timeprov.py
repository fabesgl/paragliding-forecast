"""Common timestamp, availability and provenance definitions (historical integrity Stage 4, TODO 44; local development: definitions and helpers only).

Approved basis: design/data_foundation.md E7 decision 4 (separate valid time, observation interval, issue, publication, retrieval and revision times; confirmed / estimated /
unknown availability; estimated never treated as verified; existing benchmarks preserved; operational time-gate changes need separate approval) and the review refinement
"observation interval end does not establish publication or availability time". Design record: design/data_foundation.md G3 (as built) and G5 (independent review
round 1 corrections F and G).

NOTHING HERE CHANGES A DECISION: timegate.py, receta.PUBLISH_DELAY_H, scoring and training eligibility are untouched and do not import this module. TIMEGATE_KINDS states,
in these terms, what each existing time-gate kind assumes; tests/test_timeprov.py shows the two give the same groups when estimates are accepted (benchmark mode).
M4 Batch C (TODO 38, 2026-12-14): BOUNDED RECEIPT. A historical archive file records only its request start (a certain lower bound on receipt); a validated Git commit time can
give an ESTIMATED upper bound (release.git_receipt_bounds / validate_bound; never trusted automatically). derive_availability(request_start=..., receipt_not_after=...) keeps the
two apart: estimated availability with bound not_after and not_before = the request start; a confirmed receipt always wins; contradictory evidence gives unknown. The time
gate's `receipt` kind (TIMEGATE_KINDS) is the same rule.

DEFINITIONS (all times timezone-aware UTC; None = unknown, never a guess)
  valid time            the instant a value describes, or the reference stamp of an interval (see the source mapping for which)
  observation interval  [start, end] a value summarises (mean, accumulation, maximum); start == end for an instantaneous value; None when the source does not say
  issue time            the model run (analysis/reference) time of a forecast; not applicable to observations and reanalyses
  publication time      when the provider made the data available
  retrieval time        when Altura's collector had the data in hand (receipt)
  revision time         when a value replaced an earlier value for the same valid time (preliminary -> final, a corrected observation)
TIME STATUS of one timestamp:  confirmed (recorded by Altura's own process, or carried by the data product itself) | reported (said by a provider's metadata, not proof)
                               | estimated (derived from an assumption, e.g. issue time + an assumed delay; a file modification time) | unknown
AVAILABILITY = when Altura could have had the data (available to Altura, not merely published somewhere):
  confirmed  ONLY from Altura's own recorded receipt (a confirmed retrieval time); exact. Provider publication evidence, even confirmed, is kept separate: it says
             when the provider published, not when Altura had the data, so it gives at most an estimate
  estimated  derived from an assumption or from evidence that is not Altura's receipt (provider publication time, confirmed or reported; issue + assumed publication
             delay; an existing gate assumption such as "known at the end of its interval"); exact or an upper bound
  unknown    no basis, or contradictory evidence (stated in `contradiction`; never resolved by guessing which timestamp is wrong)
VALUE KIND decides which certain LOWER bound (not_before) applies; a lower bound is never availability:
  observation    a measurement summarising a completed interval: it cannot exist before the interval ends -> interval end
  retrospective  a reanalysis or analysis made after the time it describes -> interval end
  forecast       a prediction of a (usually future) interval: it can be issued and received BEFORE the interval begins -> the interval end is NOT a bound;
                 a confirmed issue (reference) time is (no forecast exists before its run)
  unknown        semantics not established -> no bound from the interval, and no impossibility can be detected
CONTRADICTIONS: a confirmed receipt or confirmed provider publication earlier than a certain lower bound, or a confirmed receipt earlier than a confirmed provider
  publication, is impossible; so is receipt evidence that contradicts itself (receta.receipt_contradictions, the one rule shared with release.py and timegate kind 'receipt':
  a receipt or receipt bound before the request start, a confirmed receipt after the estimated bound); derive_availability returns unknown availability with the conflict stated, and classify never passes or blocks on it.
"""
import datetime as dt, re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from . import receta
from .rawarchive import parse_utc, utc_str

TIME_KINDS = {
    "valid_time": "the instant a value describes, or the reference stamp of an interval",
    "observation_interval": "the period a value summarises; start == end for an instantaneous value",
    "issue_time": "the model run (analysis/reference) time of a forecast",
    "publication_time": "when the provider made the data available",
    "retrieval_time": "when Altura's collector had the data in hand (receipt)",
    "revision_time": "when a value replaced an earlier value for the same valid time",
}
TIME_STATUS = ("confirmed", "reported", "estimated", "unknown")
AVAILABILITY_STATUS = ("confirmed", "estimated", "unknown")
VALUE_KINDS = {
    "observation": "a measurement summarising a completed interval: cannot exist before the interval ends (interval end = certain lower bound)",
    "retrospective": "a reanalysis or analysis made after the time it describes (interval end = certain lower bound)",
    "forecast": "a prediction of an interval: can be issued and received before the interval begins (no bound from the interval; a confirmed issue time is one)",
    "unknown": "semantics not established: no lower bound from the interval and no impossibility detected",
}
BOUNDS = ("exact", "not_after", "not_before")
PASS, BLOCK, UNKNOWN = "pass", "would block", "can't tell"          # the same words as timegate.py


class AmbiguousLocalTime(ValueError):
    """A local clock time that occurs twice (daylight saving ends); it cannot be converted without an offset."""


class NonexistentLocalTime(ValueError):
    """A local clock time skipped when daylight saving starts."""


def _aware(t, what):
    if t is not None and (not isinstance(t, dt.datetime) or t.tzinfo is None): raise ValueError(f"{what} must be a timezone-aware datetime or None (got {t!r})")
    return t.astimezone(dt.UTC) if t is not None else None


@dataclass(frozen=True)
class TimeValue:
    time: dt.datetime | None
    status: str
    basis: str
    def __post_init__(self):
        object.__setattr__(self, "time", _aware(self.time, "time"))
        if self.status not in TIME_STATUS: raise ValueError(f"status must be one of {TIME_STATUS}")
        if (self.time is None) != (self.status == "unknown"): raise ValueError("a time is unknown exactly when it has no value")
        if not self.basis: raise ValueError("every time needs its basis (where it came from)")

    @classmethod
    def unknown(cls, basis="not recorded"): return cls(None, "unknown", basis)


@dataclass(frozen=True)
class Interval:
    start: dt.datetime | None
    end: dt.datetime | None
    convention: str
    basis: str
    def __post_init__(self):
        object.__setattr__(self, "start", _aware(self.start, "start")); object.__setattr__(self, "end", _aware(self.end, "end"))
        if (self.start is None) != (self.end is None): raise ValueError("an interval has both ends or neither")
        if self.start is not None and self.end < self.start: raise ValueError("interval end before its start")
        if (self.start is None) != (self.convention == "unknown"): raise ValueError("only an unknown convention has no interval")
    @property
    def known(self): return self.start is not None


@dataclass(frozen=True)
class Availability:
    time: dt.datetime | None
    status: str
    bound: str | None
    basis: str
    not_before: dt.datetime | None = None          # a certain lower bound (see VALUE_KINDS), whatever the status
    contradiction: str | None = None               # the evidence is impossible as recorded (unknown availability; classify answers can't tell)
    def __post_init__(self):
        object.__setattr__(self, "time", _aware(self.time, "time")); object.__setattr__(self, "not_before", _aware(self.not_before, "not_before"))
        if self.status not in AVAILABILITY_STATUS: raise ValueError(f"status must be one of {AVAILABILITY_STATUS}")
        if self.contradiction is not None and (self.status != "unknown" or not self.contradiction): raise ValueError("contradictory evidence gives unknown availability, with the conflict stated")
        if self.status == "unknown":
            if self.time is not None or self.bound is not None: raise ValueError("unknown availability has no time and no bound (use not_before for a lower bound)")
        else:
            if self.time is None or self.bound not in ("exact", "not_after"): raise ValueError("confirmed or estimated availability needs a time and the bound exact or not_after")
            if self.status == "confirmed" and self.bound != "exact": raise ValueError("confirmed availability is exact (a recorded receipt)")
        if not self.basis: raise ValueError("availability needs its basis")


def classify(av, cutoff, accept_estimated=False):
    """(group, rests_on_estimate) for one value and a cut-off. Strict (default): only confirmed availability passes; an estimate never decides a pass or a block.
    accept_estimated=True (benchmark mode, what timegate.py does today): estimates decide as well, and the result says it rests on an estimate.
    Contradictory evidence never passes and never blocks: can't tell."""
    c = _aware(cutoff, "cutoff")
    if c is None: raise ValueError("a cut-off is required")
    if av.contradiction is not None: return UNKNOWN, False
    if av.not_before is not None and c < av.not_before: return BLOCK, False            # certain: it cannot have been known before its interval ended
    if av.status == "unknown" or (av.status == "estimated" and not accept_estimated): return UNKNOWN, False
    est = av.status == "estimated"
    if av.time <= c: return PASS, est
    return (BLOCK, est) if av.bound == "exact" else (UNKNOWN, False)


def derive_availability(retrieval=None, publication=None, issue=None, assumed_delay_h=None, interval=None, value_kind="unknown", request_start=None, receipt_not_after=None):
    """Availability from what is recorded, strongest evidence first; never invents a time and never infers receipt from publication.
    1 confirmed retrieval (Altura's recorded receipt) -> confirmed exact
    1b an estimated receipt upper bound (`receipt_not_after`, a TimeValue with status estimated, e.g. a validated Git commit time) -> estimated, bound not_after
    2 provider publication time (confirmed, reported or estimated) -> estimated exact (publication is not Altura's receipt)
    3 issue time (confirmed or reported) + an assumed delay -> estimated exact
    4 otherwise unknown.
    `request_start` (a confirmed TimeValue: when Altura's request began) is a certain lower bound on RECEIPT: it becomes not_before of receipt-based availability (1, 1b and
    the unknown result when no other evidence exists); a confirmed receipt or a receipt bound before it is a contradiction (unknown). It never bounds publication.
    Certain lower bounds (not_before) by `value_kind` (VALUE_KINDS): observation / retrospective -> the interval end; forecast -> a confirmed issue time; unknown -> none.
    Evidence that contradicts a certain bound (a confirmed receipt or confirmed publication before it; a confirmed receipt before a confirmed publication) gives
    unknown availability with `contradiction` set, never a verified time."""
    if value_kind not in VALUE_KINDS: raise ValueError(f"value_kind must be one of {tuple(VALUE_KINDS)}")
    bounds = []
    if value_kind in ("observation", "retrospective") and interval is not None and interval.known:
        bounds.append((interval.end, f"{'an observation' if value_kind == 'observation' else 'a retrospective value'} cannot exist before its interval ends"))
    if value_kind == "forecast" and issue is not None and issue.status == "confirmed":
        bounds.append((issue.time, "a forecast cannot exist before its confirmed issue time"))
    nb = max(t for t, _ in bounds) if bounds else None
    rs = request_start.time if request_start is not None and request_start.status == "confirmed" else None
    rc = retrieval.time if retrieval is not None and retrieval.status == "confirmed" else None
    bad = receta.receipt_contradictions(rs, rc, receipt_not_after.time if receipt_not_after is not None else None)     # the one shared rule (correction 3)
    if bad:
        c = "; ".join(bad) + f" (request start {utc_str(rs) if rs else None}, receipt {utc_str(rc) if rc else None}, bound {utc_str(receipt_not_after.time) if receipt_not_after and receipt_not_after.time else None})"
        lb = [x for x in (nb, rs) if x is not None]
        return Availability(None, "unknown", None, f"CONTRADICTORY EVIDENCE, not used: {c}", max(lb) if lb else None, contradiction=c)
    rnb = max(x for x in (nb, rs) if x is not None) if (nb or rs) else None        # receipt-based availability cannot be before the request start
    rec = retrieval if retrieval is not None and retrieval.status == "confirmed" else None
    pub_c = publication if publication is not None and publication.status == "confirmed" else None
    conflicts = [f"confirmed {name} {utc_str(tv.time)} is before {utc_str(t)} ({why})" for name, tv in (("receipt", rec), ("provider publication", pub_c)) if tv
                 for t, why in bounds if tv.time < t]
    if rec and pub_c and rec.time < pub_c.time: conflicts.append(f"confirmed receipt {utc_str(rec.time)} is before the confirmed provider publication {utc_str(pub_c.time)}")
    if conflicts:
        c = "; ".join(conflicts); return Availability(None, "unknown", None, f"CONTRADICTORY EVIDENCE, not used: {c}", nb, contradiction=c)
    if rec: return Availability(rec.time, "confirmed", "exact", f"Altura's recorded receipt: {rec.basis}", rnb)
    if receipt_not_after is not None and receipt_not_after.time is not None:
        if receipt_not_after.status != "estimated": raise ValueError("a receipt bound is an estimate (status estimated); a recorded receipt goes in `retrieval`")
        return Availability(receipt_not_after.time, "estimated", "not_after", f"ESTIMATED upper bound on Altura's receipt, not a receipt time: {receipt_not_after.basis}", rnb)
    if publication is not None and publication.status in ("confirmed", "reported", "estimated"):
        return Availability(publication.time, "estimated", "exact", f"provider publication time ({publication.status}), not Altura's receipt: {publication.basis}", nb)
    if issue is not None and issue.status in ("confirmed", "reported") and assumed_delay_h is not None:
        return Availability(issue.time + dt.timedelta(hours=float(assumed_delay_h)), "estimated", "exact",
                            f"{issue.status} issue time + an ASSUMED publication delay of {assumed_delay_h} h ({issue.basis})", nb)
    why = "no recorded receipt or publication time"
    if rs is not None and nb is None: return Availability(None, "unknown", None, why + "; only the request start (a certain lower bound on receipt)", rs)
    if nb: why += "; only a certain lower bound"
    elif value_kind == "unknown" and interval is not None and interval.known: why += "; value kind unknown, so the interval end is not used as a bound"
    return Availability(None, "unknown", None, why, nb)


# ---- observation intervals ----
CONVENTIONS = {
    "instant": "an instantaneous value at the stamp",
    "mean_centred": "a mean over `period` centred on the stamp (BARRA-C2 hourly means stamped HH:30)",
    "period_ending": "a mean or accumulation over `period` ending at the stamp (ERA5 hourly accumulations: tp, ssrd)",
    "period_starting": "a summary over `period` starting at the stamp (Mystic 10-minute bins stamped at their start)",
    "since_local_time": "accumulated since the most recent local clock time `local` in `zone` at or before the stamp (BOM rain_trace since 09:00 local)",
    "grib2_statistical": "a GRIB2 statistically processed field: from reference + forecast_time to reference + forecast_time + length (hours)",
    "unknown": "the source does not say which period the value covers; never guessed",
}


def interval_for(stamp, convention, period=None, zone=None, local=None, reference=None, forecast_time_h=None, length_h=None, basis=None):
    """Interval for one value (all inputs aware UTC except `local`, 'HH:MM' in `zone`). Raises ValueError for a missing parameter; 'unknown' gives an unknown interval."""
    if convention not in CONVENTIONS: raise ValueError(f"unknown convention {convention!r}")
    b = basis or CONVENTIONS[convention]
    if convention == "unknown": return Interval(None, None, "unknown", b)
    if convention == "grib2_statistical":
        if reference is None or forecast_time_h is None or length_h is None: raise ValueError("grib2_statistical needs reference, forecast_time_h and length_h")
        s = _aware(reference, "reference") + dt.timedelta(hours=forecast_time_h); return Interval(s, s + dt.timedelta(hours=length_h), convention, b)
    t = _aware(stamp, "stamp")
    if t is None: raise ValueError("a stamp is required")
    if convention == "instant": return Interval(t, t, convention, b)
    if convention == "since_local_time":
        if zone is None or local is None: raise ValueError("since_local_time needs zone and local")
        z = ZoneInfo(zone); hh, mm = map(int, local.split(":")); lt = t.astimezone(z)
        start = dt.datetime(lt.year, lt.month, lt.day, hh, mm, tzinfo=z)
        if start.astimezone(dt.UTC) > t: start = dt.datetime.combine(lt.date() - dt.timedelta(days=1), dt.time(hh, mm), tzinfo=z)
        return Interval(start.astimezone(dt.UTC), t, convention, b)
    if not isinstance(period, dt.timedelta) or period <= dt.timedelta(0): raise ValueError(f"{convention} needs a positive period")
    if convention == "mean_centred": return Interval(t - period / 2, t + period / 2, convention, b)
    if convention == "period_ending": return Interval(t - period, t, convention, b)
    return Interval(t, t + period, convention, b)                                        # period_starting


# ---- local clock times ----
def local_to_utc(text, zone, offset_seconds=None):
    """'YYYY-MM-DD HH:MM[:SS]' (or with T) local wall-clock time in `zone` -> aware UTC. A string carrying its own offset is converted with it.
    offset_seconds (e.g. Open-Meteo utc_offset_seconds) resolves the repeated hour and must be an offset the zone really uses at that time.
    Without an offset: a repeated local time raises AmbiguousLocalTime, a skipped one NonexistentLocalTime. Never guesses."""
    t = dt.datetime.fromisoformat(text.strip().replace(" ", "T", 1))
    if t.tzinfo is not None: return t.astimezone(dt.UTC)
    z = ZoneInfo(zone); a, b = t.replace(tzinfo=z, fold=0), t.replace(tzinfo=z, fold=1)
    real = {x.utcoffset() for x in (a, b) if x.astimezone(dt.UTC).astimezone(z).replace(tzinfo=None) == t}      # offsets under which this wall time exists
    if offset_seconds is not None:
        off = dt.timedelta(seconds=int(offset_seconds))
        if off not in real: raise ValueError(f"{text} does not exist in {zone} with offset {off}")
        return (t - off).replace(tzinfo=dt.UTC)
    if not real: raise NonexistentLocalTime(f"{text} does not exist in {zone} (clocks went forward)")
    if len(real) > 1: raise AmbiguousLocalTime(f"{text} occurs twice in {zone} (clocks went back); an offset is needed")
    return (t - real.pop()).replace(tzinfo=dt.UTC)


# ---- ERA5 product label ----
def era5_product_status(expver):
    """ERA5 `expver`: '0001'/1 final ERA5, '0005'/5 preliminary ERA5T (later replaced: a revision). Anything else: unknown (never assumed)."""
    s = str(expver).strip().lstrip("0")
    return {"1": "final", "5": "preliminary"}.get(s, "unknown")


# ---- what the existing time-gate kinds assume, in these terms (timegate.py itself is unchanged) ----
TIMEGATE_KINDS = {
    "issue":    ("estimated", "exact",     "issue_time_utc + receta.PUBLISH_DELAY_H (an assumed delay; no recorded publication or receipt)"),
    "prev":     ("estimated", "not_after", "valid - N x 24 h + assumed delay: an upper bound (the run is not named)"),
    "received": ("confirmed", "exact",     "response_complete_utc: Altura's recorded receipt"),
    "receipt":  ("confirmed", "exact",     "response_complete_utc when recorded (confirmed, exact); otherwise request_start_utc (certain lower bound) and receipt_not_after_utc (ESTIMATED upper bound, not_after)"),
    "none":     ("unknown",   None,        "no issue time and no receipt"),
    "event":    ("estimated", "exact",     "ASSUMPTION: known at its valid_time stamp (for Mystic bins the stamp is the bin START, up to 10 min early; E3.6)"),
    "barra":    ("estimated", "exact",     "ASSUMPTION: known at the end of its hourly mean; BARRA-C2 is published much later (publication time unknown)"),
}


def availability_for_timegate_kind(kind, row, delays):
    """The Availability that matches what timegate.known_at assumes for one row (dict with the same fields). For the equivalence test and for reports; no decision uses it."""
    status, bound, basis = TIMEGATE_KINDS[kind]
    g = lambda k: parse_utc(row.get(k)) if isinstance(row.get(k), str) else _aware(row.get(k), k)
    if kind == "issue":
        i, d = g("issue_time_utc"), delays.get(row.get("model"))
        return Availability(None, "unknown", None, basis) if i is None or d is None else Availability(i + dt.timedelta(hours=float(d)), status, bound, basis)
    if kind == "prev":
        v, d = g("valid_time_utc"), delays.get(row.get("model"))
        return Availability(None, "unknown", None, basis) if v is None or d is None else Availability(v - dt.timedelta(hours=24 * float(row["lead_days"])) + dt.timedelta(hours=float(d)), status, bound, basis)
    if kind == "received":
        r = g("response_complete_utc"); return Availability(None, "unknown", None, basis) if r is None else Availability(r, status, bound, basis)
    if kind == "receipt":
        r, s, b = g("response_complete_utc"), g("request_start_utc"), g("receipt_not_after_utc")
        return derive_availability(retrieval=TimeValue(r, "confirmed", "response_complete_utc") if r else None, request_start=TimeValue(s, "confirmed", "request_start_utc") if s else None,
                                   receipt_not_after=TimeValue(b, "estimated", "receipt_not_after_utc") if b else None, value_kind="forecast")
    if kind == "none": return Availability(None, "unknown", None, basis)
    v = g("valid_time_utc")
    if kind == "barra" and v.minute == 30: v = v + dt.timedelta(minutes=30)
    return Availability(v, status, bound, basis, not_before=v)


# ---- source-specific mappings (facts from design/data_foundation.md D/E/F; anything not established is listed as unresolved) ----
# value_kind: what kind of value the source holds (VALUE_KINDS); a dict maps a variable-name suffix to a kind (GFS: '__anl' analysis, '..._fcst' forecast steps).
SOURCES = {
    "era5_original": dict(value_kind="retrospective",
        encoding="NetCDF valid_time, seconds since 1970-01-01 UTC; 3-hourly", intervals={"msl": "instant", "tcwv": "instant"},
        issue="not applicable (reanalysis)", publication="unknown (not recorded)", retrieval="manifest downloaded_at, per month file (estimated: written by the collector, not per value)",
        revision="expver per time step (era5_product_status); a refresh OVERWRITES the preliminary file (revision time not recorded)",
        unresolved=["publication time of each ERA5/ERA5T release", "revision time of preliminary-to-final replacement"]),
    "era5_recent": dict(value_kind="retrospective",
        encoding="NetCDF valid_time, seconds since 1970-01-01 UTC; hourly",
        intervals={"t2m": "instant", "d2m": "instant", "u10": "instant", "v10": "instant", "blh": "instant", "cape": "instant", "tcc": "instant", "lcc": "instant", "mcc": "instant",
                   "hcc": "instant", "sp": "instant", "tp": ("period_ending", 1), "ssrd": ("period_ending", 1),          # GRIB_stepType instant / accum in the sample file
                   "u": "unknown", "v": "unknown", "t": "unknown"},                                                  # pressure levels: no local file to read (deferred sample, D6)
        issue="not applicable (reanalysis)", publication="unknown (ERA5T about 5-7 days behind, from collector behaviour; not recorded)", retrieval="manifest per month file (estimated)",
        revision="expver 0005 preliminary; replaced by final later (overwritten; revision time not recorded)",
        unresolved=["the accumulation meaning is only in GRIB_stepType file attributes", "publication and revision times", "pressure-level u, v, t time meaning (no local file)"]),
    "barra_c2": dict(value_kind="retrospective",
        encoding="NetCDF time, days since 1949-12-01 UTC; hourly",
        intervals={"tas": "instant", "uas": "instant", "psl": "instant", "zmla": "instant",                              # cell_methods 'time: point', stamped HH:00 (samples; E3.2)
                   "pr": ("mean_centred", 1), "rsds": ("mean_centred", 1), "cll": ("mean_centred", 1),                   # 'time: mean (interval: 1 hour)', stamped HH:30
                   "wsgs": "unknown", "CAPE": "unknown", "ua850": "unknown"},                                           # no time clause in cell_methods
        issue="not applicable (reanalysis)", publication="unknown; the URL uses latest/ (product version unknown)", retrieval="file modification time only (estimated)",
        revision="unknown (a later NCI version would silently differ)",
        unresolved=["wsgs gust interval (no cell_methods)", "CAPE time meaning (no cell_methods)", "ua850 time meaning ('pressure: point', no time clause)",
                    "publication time", "product version", "the other downloaded variables are unmapped until their files are read"]),
    "gfs_reference": dict(value_kind={"__anl": "retrospective", "_fcst": "forecast"},
        encoding="GRIB2 reference time (section 1) + forecast time; NetCDF conversion with the step in variable names",
        intervals={"GRIB2": "per message: statistical processing none = instant at reference + forecast time; type 0 average / type 1 accumulation = grib2_statistical",
                   "NetCDF": "from the variable name: gfs_name_interval"},
        issue="confirmed: the GRIB2 reference time carried by the product", publication="reported: HTTP Last-Modified of the object (not proof of first publication)",
        retrieval="confirmed: retrieved_utc recorded by the collector", revision="none observed (unknown)",
        unresolved=["HPBL units 'unknown' in the converted NetCDF", "whether Last-Modified equals first publication"]),
    "openmeteo_hist": dict(value_kind="forecast",
        encoding="UTC text 'YYYY-MM-DDTHH:MM'", intervals={"*": "per variable as Open-Meteo defines it; not recorded"},
        issue="unknown: runs are stitched (design A3)", publication="unknown", retrieval="confirmed per downloaded chunk (fetch_log fetched_at_utc)",
        revision="a re-download replaces the value (INSERT OR REPLACE); the earlier value is lost", unresolved=["issue time cannot be established", "per-variable interval meaning"]),
    "openmeteo_prev": dict(value_kind="forecast",
        encoding="UTC text; lead N days", intervals={"*": "as openmeteo_hist"}, issue="unknown (only 'N x 24 h before valid')", publication="unknown",
        retrieval="confirmed per chunk (fetch_log)", revision="as openmeteo_hist", unresolved=["which run produced each value"]),
    "openmeteo_single": dict(value_kind="forecast",
        encoding="UTC text; one 00 UTC run per file", intervals={"*": "as openmeteo_hist"}, issue="confirmed: the file's `run`", publication="unknown",
        retrieval="unknown (not stored)", revision="none (one run per file)", unresolved=["retrieval time"]),
    "daily_job_archive": dict(value_kind="forecast",
        encoding="LOCAL text with one fixed utc_offset_seconds per response (convert with local_to_utc(..., offset_seconds))", intervals={"*": "as openmeteo_hist"},
        issue="reported: model_runs (metadata), never confirmed", publication="reported availability in model_runs", retrieval="fetched_utc = request START (confirmed); receipt unknown",
        revision="none (one file per run)", unresolved=["receipt time", "confirmed issue time", "daylight-saving change in a stored file not yet seen (first about 2027-03-29)"]),
    "stage_archives_v1_v3": dict(value_kind="forecast",
        encoding="UTC ISO with Z, microseconds", intervals={"*": "as openmeteo_hist"}, issue="reported (reported_init_time); confirmed_issue_time always null today",
        publication="reported availability (metadata)", retrieval="confirmed: response_complete_utc (receipt) and request_start_utc", revision="none (one file per collection)",
        unresolved=["confirmed issue time needs a run-specific source"]),
    "bom_obs": dict(value_kind="observation",
        encoding="obs_time_utc (UTC) plus a local text copy", intervals={"air_temp": "instant", "wind_spd_kmh": "unknown", "gust_kmh": "unknown", "rain_trace": ("since_local_time", "09:00")},
        issue="not applicable", publication="unknown", retrieval="unknown (not recorded)", revision="a BOM correction replaces the earlier value (revision time unknown)",
        unresolved=["wind and gust averaging periods", "retrieval and revision times"]),
    "bom_dwo": dict(value_kind="observation",
        encoding="local calendar date per row (Latin-1 CSV)", intervals={"*": "unknown: daily columns have different periods (e.g. to 09:00 local)"},
        issue="not applicable", publication="unknown", retrieval="unknown", revision="the current month is overwritten on re-download", unresolved=["period of every column"]),
    "mystic_aggregated": dict(value_kind="observation",
        encoding="time_utc (UTC, start of the 10-minute bin) plus local text", intervals={"*": ("period_starting", 10)},
        issue="not applicable", publication="unknown (station upload latency)", retrieval="unknown (not recorded)", revision="a thinned row may be replaced by a full one (not recorded)",
        unresolved=["upload latency", "the time gate's event kind uses the bin start (up to 10 min early)"]),
    "mystic_raw": dict(value_kind="observation",
        encoding="TimeMillis (UTC epoch ms) and TimeUTC text; some files also a LOCAL text time (ambiguous at daylight-saving end)", intervals={"*": "instant"},
        issue="not applicable", publication="unknown", retrieval="unknown", revision="duplicates and conflicting readings kept apart (clock_suspect flags)",
        unresolved=["clock errors flagged, not corrected",
                    "the local `time` text is NOT a rendering of TimeMillis: in the 2024-04-07 excerpt it is 0 to +4 s later (one row -1 s) than TimeUTC, which always equals "
                    "TimeMillis truncated; which clock the local text records (station or server) is unknown"]),
}


_GFS_WIN = re.compile(r"__(\d+)_(\d+)_hour_(acc|ave)_fcst$")
_GFS_STEP = re.compile(r"__(\d+)_hour_fcst$")


def gfs_name_interval(name, reference):
    """Interval of a converted GFS NetCDF variable from its name (reference = the cycle's GRIB2 reference time, aware UTC):
    '..__anl' analysis -> instant at the reference; '..__N_hour_fcst' -> instant at reference + N h; '..__A_B_hour_acc_fcst' / '_ave_fcst' -> [reference + A h, reference + B h].
    Any other name -> unknown (never guessed)."""
    if name.endswith("__anl"): return interval_for(reference, "instant", basis=f"GFS analysis {name}")
    m = _GFS_WIN.search(name)
    if m: return interval_for(None, "grib2_statistical", reference=reference, forecast_time_h=int(m.group(1)), length_h=int(m.group(2)) - int(m.group(1)),
                              basis=f"GFS {'accumulation' if m.group(3) == 'acc' else 'average'} {name}")
    m = _GFS_STEP.search(name)
    if m: return interval_for(_aware(reference, "reference") + dt.timedelta(hours=int(m.group(1))), "instant", basis=f"GFS forecast step {name}")
    return Interval(None, None, "unknown", f"GFS {name}: name not recognised")


def source_value_kind(source, variable=None):
    """VALUE_KINDS key for `variable` of `source`; an unmapped source, or a variable no suffix rule matches, is 'unknown' (never guessed)."""
    k = SOURCES.get(source, {}).get("value_kind", "unknown")
    if isinstance(k, dict): return next((v for suf, v in k.items() if isinstance(variable, str) and variable.endswith(suf)), "unknown")
    return k


def source_interval(source, variable, stamp=None, **kw):
    """Interval of `variable` from `source` using the mapping above; a variable or source not mapped gives an unknown interval (never a guess)."""
    m = SOURCES.get(source, {}).get("intervals", {}); spec = m.get(variable, m.get("*"))
    if spec is None or (isinstance(spec, str) and spec not in CONVENTIONS): return Interval(None, None, "unknown", f"{source} {variable}: not mapped")
    if isinstance(spec, tuple):
        conv, arg = spec
        if conv == "since_local_time": return interval_for(stamp, conv, zone=kw.get("zone", "Australia/Melbourne"), local=arg, basis=f"{source} {variable}")
        return interval_for(stamp, conv, period=dt.timedelta(minutes=arg) if conv == "period_starting" else dt.timedelta(hours=arg), basis=f"{source} {variable}")
    return interval_for(stamp, spec, basis=f"{source} {variable}")


__all__ = ["TIME_KINDS", "TIME_STATUS", "AVAILABILITY_STATUS", "TimeValue", "Interval", "Availability", "classify", "derive_availability", "CONVENTIONS", "interval_for",
           "local_to_utc", "gfs_name_interval", "AmbiguousLocalTime", "NonexistentLocalTime", "era5_product_status", "TIMEGATE_KINDS", "availability_for_timegate_kind", "SOURCES",
           "source_interval", "source_value_kind", "VALUE_KINDS", "utc_str", "parse_utc"]
