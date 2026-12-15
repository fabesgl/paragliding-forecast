"""Forecast release schedule and forecast-input selection (M4 Batch C, 2026-12-14: TODO 26 schedule, TODO 38 receipt-based gating, TODO 39 run labels; review corrections
1-6 of 2026-12-14). LOCAL ONLY: implemented and tested, NOT used by daily.yml or daily_forecast.py (forecasting is suspended; adoption needs the reactivation approval, TODO 41).
The decision logic needs only the standard library and the project's own pure modules (Receta, the point-ID and coverage registers, the request definition), all already
available to the daily job; the archive readers at the end are laptop-only (Stage 4 readers).

THREE KINDS OF EVIDENCE ABOUT A FORECAST, KEPT APART (REPORT_v2 §0.2)
  label     the run a provider's metadata names (Open-Meteo meta.json / model_runs). REPORTED. Kept as given, never promoted to an identity, and never by itself
            evidence that data are fresh or available (a label can stay fixed while the data change, and change while the data do not).
  receipt   when Altura had the data in hand.
              confirmed  response_complete_utc recorded by Altura's own collector (Stage 1-3 archives): exact.
              bounded    historical merged archive files: not before the request start (certain) and not after a validated Git commit time (an ESTIMATE, never exact;
                         see git_receipt_bounds). Used only in benchmark mode (strict=False) and always labelled as resting on an estimate.
              unknown    anything else: left unknown, never filled.
            Contradictory receipt evidence (receta.receipt_contradictions, the one rule shared with timegate and timeprov) is refused, never used.
  identity  whether the data themselves show which run they came from. Open-Meteo seamless data carry no run provenance, so identity is UNCONFIRMED. Observed value changes
            (fingerprints) are recorded beside the reported label; neither is turned into a run identity or a statement about which run the data are NOT from (correction 5).
Data with a confirmed receipt and complete coverage are usable WITHOUT a confirmed run identity.

FINGERPRINTS  per model and valid hour (UTC), the first 16 hex digits of the SHA-256 of that hour's values at every point and variable, in a canonical text
  (points and variables sorted; None -> null; numbers as float repr). Two collections are compared only on the valid hours they share (optionally only hours after a time, or
  only the listed hours): `unchanged` = every compared hour identical over at least `min_common` hours (default receta.FINGERPRINT_MIN_COMMON_HOURS); `changed` = any compared
  hour differs; otherwise `not_comparable`. A change is NOT proof of a particular new run, and an unchanged fingerprint under a new label means the label alone changed.

COVERAGE (correction 1; reuses the existing registers and readers): a collection covers local day D only when EVERY required location (pointids.POINT_IDS, the permanent
  register of forecast points), EVERY required variable of its model (the request's variables, rawfetch.HOURLY, minus what coverage_register expects the model not to
  return: the same expectation rawalign uses) and EVERY flying-window hour of D (Receta's window, in UTC from the zone rules) holds a finite number (rawalign's test).
  Values come from the Stage 2/4 readers (archivesrc: rawalign alignment for stage records, the fixed-offset converter for historical files); nothing is filled or interpolated.

ELIGIBILITY of a collection as the forecast of one model for local day D at a cut-off (eligibility(); reasons in REASONS):
  coverage   as above (missing_location / missing_variable / no_window_coverage / missing_values);
  timing     it was requested before D's window began; a day-ahead cut-off must be at or before 21:00 Victorian local time on D-1 (the approved previous-evening cut-off,
             receta.HEADLINE_CUTOFF_LOCAL; a later one raises) and the data must have been received before D (a same-day collection never qualifies);
  receipt    strict (operational): a confirmed receipt at or before the cut-off. Benchmark mode: also a bounded receipt whose estimated upper bound is at or before
             the cut-off (result marked `estimated`). A request that started after the cut-off is certainly too late. Otherwise unknown -> not eligible.
  headline_select() is the headline day-ahead selection path: its cut-off is always headline_cutoff(D) (21:00 local on D-1, daylight saving from the zone rules).

RELEASES (receta.RELEASES, Victorian local time, daylight saving from the zone rules): 06:00 morning forecast (today), 09:00 refresh, 18:00 next-day forecast, 21:00 refresh;
the headline day-ahead benchmark cut-off is 21:00 local on D-1. NOTHING received after a release enters its selection, its comparison history, its freshness or its
staleness (correction 2). A refresh is published only when some model has NEW data for the target day; identical data, a changed label alone and data that cannot be
compared never trigger one (correction 4). Per-model status, one word, most severe first:
  unavailable  nothing received for the model by the release;            incomplete  received, but nothing eligible covers the target day;
  stale        eligible data whose values have been unchanged for more than receta.STALE_DATA_H (labelled; still used: not a safety or scoring rule);
  unknown      freshness cannot be established (no previous release state to compare with, or the target day's hours cannot be compared): never treated as new;
  unchanged    the target day's values equal those the previous release used (a new label does not change this);
  new          the target day's values differ from those the previous release used, or the previous release had no data for this model."""
import datetime as dt, hashlib, json, subprocess
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from . import coverage_register, pointids, rawalign, rawfetch, receta

REASONS = ("ok", "parallel_duplicate", "missing_location", "missing_variable", "no_window_coverage", "missing_values", "requested_after_window_start", "same_day", "received_after_cutoff",
           "receipt_unknown_at_cutoff")
STATUS_ORDER = ("unavailable", "incomplete", "stale", "unknown", "unchanged", "new")
REQUIRED_POINTS = tuple(pointids.POINT_IDS)          # every registered forecast point (the permanent register; never derived from the data)


def required_variables(model):
    """The variables a collection of `model` must carry: the request's variables (rawfetch.HOURLY) minus those the coverage register EXPECTS the model not to return."""
    lim = set(coverage_register.unavailable_map().get(model, ()))
    return tuple(v for v in rawfetch.HOURLY.split(",") if v and v not in lim)


def _aware(t, what):
    if t is None: return None
    if not isinstance(t, dt.datetime) or t.tzinfo is None: raise ValueError(f"{what} must be a timezone-aware datetime (got {t!r})")
    return t.astimezone(dt.UTC)


def parse_utc(s):
    """'YYYY-MM-DDTHH:MM[:SS[.ffffff]]Z' or with an explicit offset -> aware UTC; None or '' -> None. Anything without a zone raises (never read as UTC by default)."""
    if s is None or s == "": return None
    t = dt.datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
    if t.tzinfo is None: raise ValueError(f"time without a zone: {s!r}")
    return t.astimezone(dt.UTC)


def _hour(t): return parse_utc(t) if isinstance(t, str) else _aware(t, "valid hour")


# ---------------------------------------------------------------- the flying window of a day, in UTC
def window_hours_utc(site, day):
    """The UTC instants of the flying-window hours of local day `day` (date or 'YYYY-MM-DD'), both ends included, from the zone rules (daylight saving handled by zoneinfo;
    a local hour that does not exist or occurs twice raises, never guessed)."""
    d = dt.date.fromisoformat(str(day)[:10]); a, b = site.window_hours_for(d)
    return [receta.local_clock_to_utc(d, f"{h:02d}:00", site.timezone) for h in range(a, b + 1)]


# ---------------------------------------------------------------- fingerprints
def _canon(v):
    if v is None: return "null"
    if isinstance(v, bool) or not isinstance(v, (int, float)): return json.dumps(v, sort_keys=True)
    return repr(float(v))


def fingerprints(values):
    """values: {point: {variable: {valid hour (aware UTC datetime or 'YYYY-MM-DDTHH:MM[:SS]Z' text): value}}} for ONE model -> {valid hour (aware UTC): 16 hex digits}."""
    rows = {}
    for p in sorted(values):
        for v in sorted(values[p]):
            for t, x in values[p][v].items(): rows.setdefault(_hour(t), []).append(f"{p}|{v}={_canon(x)}")
    return {t: hashlib.sha256("\n".join(r).encode()).hexdigest()[:16] for t, r in rows.items()}


def compare_fingerprints(a, b, after=None, min_common=None, only=None):
    """(status, compared hours, changed hours) for two fingerprint dicts, on their shared valid hours (only those after `after`, and only those in `only`, if given).
    status: unchanged / changed / not_comparable. With `only`, an hour of `only` missing from either side makes the result not_comparable unless another hour differs."""
    min_common = receta.FINGERPRINT_MIN_COMMON_HOURS if min_common is None else min_common; after = _aware(after, "after")
    keep = None if only is None else {_hour(t) for t in only}
    common = [t for t in a.keys() & b.keys() if (after is None or t > after) and (keep is None or t in keep)]; changed = sum(a[t] != b[t] for t in common)
    if changed: return "changed", len(common), changed
    if keep is not None and len(common) < len(keep): return "not_comparable", len(common), 0
    return ("unchanged" if len(common) >= min_common else "not_comparable"), len(common), 0


def label_relation(old_label, new_label, data_status):
    """How a reported run label behaved beside the observed data (TODO 39). Observations only: no statement about which run the data came from."""
    if old_label is None or new_label is None: return "no_label"
    if data_status == "not_comparable": return "not_comparable"
    same = old_label == new_label
    if same: return "same_label_same_data" if data_status == "unchanged" else "data_changed_label_not"      # observed: values changed, the reported label did not
    return "new_label_new_data" if data_status == "changed" else "new_label_same_data"                      # the latter: a changed label alone is not fresh data


# ---------------------------------------------------------------- one model's collection
@dataclass(frozen=True)
class Collection:
    """One model's data from one collection, with its evidence kept apart. values: {point: {variable: {valid hour: value}}} (aligned by the reader; hours normalised to aware UTC)."""
    source_id: str
    model: str
    request_start: dt.datetime
    values: dict = field(repr=False)
    receipt: dt.datetime | None = None              # CONFIRMED (Altura's recorded response completion)
    receipt_not_after: dt.datetime | None = None    # ESTIMATED upper bound (validated Git commit time; historical archive only)
    receipt_basis: str = "not recorded"
    label: str | None = None                        # provider-reported run label, as given (REPORTED; never identity)

    def __post_init__(self):
        object.__setattr__(self, "request_start", _aware(self.request_start, "request_start"))
        object.__setattr__(self, "receipt", _aware(self.receipt, "receipt")); object.__setattr__(self, "receipt_not_after", _aware(self.receipt_not_after, "receipt_not_after"))
        if self.request_start is None: raise ValueError("a collection needs its request start (the certain lower bound on receipt)")
        bad = receta.receipt_contradictions(self.request_start, self.receipt, self.receipt_not_after)          # the one shared rule (correction 3)
        if bad: raise ValueError(f"{self.source_id} {self.model}: contradictory receipt evidence, not a collection: " + "; ".join(bad))
        object.__setattr__(self, "values", {p: {v: {_hour(t): x for t, x in s.items()} for v, s in vs.items()} for p, vs in self.values.items()})
        object.__setattr__(self, "_fp", fingerprints(self.values))

    @property
    def fp(self): return self._fp

    @property
    def identity(self):
        """The run identity statement: the label as reported, identity unconfirmed (Open-Meteo seamless data carry no run provenance)."""
        return {"label": self.label, "label_status": "reported" if self.label else "none", "identity": "unconfirmed",
                "basis": "provider-reported label only; the data carry no run provenance. Observed value changes (fingerprints) are recorded beside the label and never turned "
                         "into a run identity or a run exclusion"}

    def received_by(self, cutoff, strict=True):
        """(group, rests_on_estimate): 'pass' / 'would block' / "can't tell" for receipt at or before `cutoff` (the time gate's words)."""
        c = _aware(cutoff, "cutoff")
        if self.receipt is not None: return ("pass" if self.receipt <= c else "would block"), False
        if self.request_start > c: return "would block", False                          # certain: not received before the request began
        if not strict and self.receipt_not_after is not None and self.receipt_not_after <= c: return "pass", True
        return "can't tell", False

    def coverage(self, site, day):
        """(reason or None, detail). None = covers the day: every required point, every required variable of the model and every flying-window hour of `day` holds a finite
        number. Reasons: missing_location, missing_variable, no_window_coverage (a window hour absent), missing_values (a null or non-numeric cell)."""
        hours = window_hours_utc(site, day); want = required_variables(self.model)
        pts = [p for p in REQUIRED_POINTS if p not in self.values]
        if pts: return "missing_location", {"points": pts}
        miss = [(p, v) for p in REQUIRED_POINTS for v in want if v not in self.values[p]]
        if miss: return "missing_variable", {"cells": len(miss), "first": miss[:3]}
        absent = sorted({h for p in REQUIRED_POINTS for v in want for h in hours if h not in self.values[p][v]})
        if absent: return "no_window_coverage", {"hours_absent": len(absent), "of": len(hours)}
        bad = [(p, v, h) for p in REQUIRED_POINTS for v in want for h in hours if not rawalign._is_num(self.values[p][v][h])]
        if bad: return "missing_values", {"cells": len(bad), "first": [(p, v, h.strftime("%Y-%m-%dT%H:%MZ")) for p, v, h in bad[:3]]}
        return None, {"points": len(REQUIRED_POINTS), "variables": len(want), "hours": len(hours)}


def headline_cutoff(site, target_day):
    """The headline day-ahead benchmark cut-off for local day D: 21:00 Victorian local time on D-1 (aware UTC, daylight saving from the zone rules)."""
    return receta.cutoff_local(target_day, 1, receta.HEADLINE_CUTOFF_LOCAL, site.timezone)


def eligibility(col, site, day, cutoff, day_ahead=True, strict=True):
    """(reason, rests_on_estimate) for `col` as the forecast for local day `day` at `cutoff`; reason 'ok' = eligible (REASONS). A day-ahead cut-off later than 21:00 local
    on D-1 is refused (ValueError): no day-ahead use may see the evening of D-1 after the approved cut-off, or day D itself."""
    d = dt.date.fromisoformat(str(day)[:10]); c = _aware(cutoff, "cutoff")
    if day_ahead and c > headline_cutoff(site, d):
        raise ValueError(f"a day-ahead cut-off must be at or before {receta.HEADLINE_CUTOFF_LOCAL} local on the day before {d} (got {c.isoformat()})")
    why, _ = col.coverage(site, d)
    if why: return why, False
    if col.request_start >= window_hours_utc(site, d)[0]: return "requested_after_window_start", False
    g, est = col.received_by(c, strict)
    if g == "would block": return "received_after_cutoff", False
    if g != "pass": return "receipt_unknown_at_cutoff", False
    got = col.receipt or col.receipt_not_after
    if day_ahead and got.astimezone(ZoneInfo(site.timezone)).date() >= d: return "same_day", False     # unreachable with a cut-off before D; kept as a guard
    return "ok", est


def common_cells(a, b):
    """({point: {variable: {hour: value}}} x 2): the two collections restricted to the cells where BOTH hold a finite number. A variable a model does not return is a key with
    nulls in the historical merged files and absent in the stage archives; that difference is not a difference in the data, so only shared numbers are compared."""
    ra, rb = {}, {}
    for p in a.values.keys() & b.values.keys():
        for v in a.values[p].keys() & b.values[p].keys():
            for t, x in a.values[p][v].items():
                y = b.values[p][v].get(t)
                if rawalign._is_num(x) and rawalign._is_num(y): ra.setdefault(p, {}).setdefault(v, {})[t] = x; rb.setdefault(p, {}).setdefault(v, {})[t] = y
    return ra, rb


def parallel_twin(dup, keep, window_h=None):
    """True when `dup` (no confirmed receipt) is a parallel capture of the same provider data as `keep` (confirmed receipt): same model, requested within receta.PARALLEL_WINDOW_H,
    and identical on every shared number (at least receta.FINGERPRINT_MIN_COMMON_HOURS hours; the existing fingerprint comparison). Different values, too few shared hours or a
    receipt on `dup` = not a twin: nothing is dropped without evidence."""
    if dup.model != keep.model or dup.receipt is not None or keep.receipt is None: return False
    if abs(dup.request_start - keep.request_start) > dt.timedelta(hours=receta.PARALLEL_WINDOW_H if window_h is None else window_h): return False
    a, b = common_cells(dup, keep)
    return compare_fingerprints(fingerprints(a), fingerprints(b))[0] == "unchanged"


def supersede_parallel(cols, cutoff, window_h=None):
    """(kept, {dropped source_id: the confirmed twin's source_id}) for the collections of ONE model AT `cutoff`. A collection without a confirmed receipt that is a parallel twin of
    one whose confirmed receipt is at or before `cutoff` is left out (the confirmed one carries the better provenance); a confirmed copy received after the cut-off can never push
    out a copy that was usable at the cut-off, so a selection never depends on later arrivals (defect D1, 2026-12-15). Every other collection is kept, so two confirmed collections
    are never merged. The cut-off is required: without one, which copies count as duplicates is ambiguous and nothing is excluded silently (ValueError). Nothing is deleted:
    the dropped collection stays in its archive; only this selection ignores it."""
    if cutoff is None: raise ValueError("supersede_parallel needs a cut-off: duplicates are decided only among copies received by it")
    conf = [c for c in cols if c.receipt is not None and c.received_by(cutoff)[0] == "pass"]; kept, dropped = [], {}
    for c in cols:
        twin = None if c.receipt is not None else next((k for k in sorted(conf, key=lambda k: (abs(c.request_start - k.request_start), k.source_id)) if parallel_twin(c, k, window_h)), None)
        if twin: dropped[c.source_id] = twin.source_id
        else: kept.append(c)
    return kept, dropped


def select(cols, site, day, cutoff, day_ahead=True, strict=True):
    """The newest eligible collection of ONE model (by receipt, then request start). Parallel captures of the same data (GitHub's and the local collector's) count once
    (supersede_parallel at the same cut-off: only a confirmed copy received by the cut-off can replace its twin; the dropped ones are counted under `parallel_duplicate`).
    Returns (Collection or None, rests_on_estimate, {reason: count of rejected})."""
    ok, rej = [], {}
    cols, dropped = supersede_parallel(cols, cutoff)
    if dropped: rej["parallel_duplicate"] = len(dropped)
    for c in cols:
        r, est = eligibility(c, site, day, cutoff, day_ahead, strict)
        if r == "ok": ok.append((c.receipt or c.receipt_not_after, c.request_start, c.source_id, c, est))
        else: rej[r] = rej.get(r, 0) + 1
    if not ok: return None, False, rej
    best = max(ok, key=lambda x: x[:3]); return best[3], best[4], rej


def headline_select(cols, site, day, strict=True):
    """The HEADLINE day-ahead selection path for local day D: select() at headline_cutoff(D), 21:00 Victorian local time on D-1, never another cut-off.
    Returns (Collection or None, rests_on_estimate, {reason: count}, cut-off)."""
    c = headline_cutoff(site, day); got, est, rej = select(cols, site, day, c, True, strict); return got, est, rej, c


def received(cols, cutoff, strict=True):
    """The collections received by `cutoff` (receipt 'pass'): the only ones a decision at that time may see (correction 2)."""
    return [c for c in cols if c.received_by(cutoff, strict)[0] == "pass"]


def unchanged_since(history, col, cutoff, strict=True):
    """Request start of the earliest collection in the unbroken chain of identical data ending at `col`, using ONLY collections received by `cutoff` (history: that model's
    collections, any order; anything received later, or whose receipt is unknown at the cut-off, is ignored). A chain link that cannot be compared ends the chain.
    The result is a lower bound on how long the values have been unchanged in Altura's collections; it says nothing about which run produced them."""
    if col.received_by(cutoff, strict)[0] != "pass": raise ValueError(f"{col.source_id} was not received by the cut-off")
    earlier = sorted((c for c in received(history, cutoff, strict) if c is not col and c.request_start < col.request_start), key=lambda c: (c.request_start, c.source_id))
    first = col.request_start; cur = col
    for c in reversed(earlier):                                     # newest first: stop at the first collection whose data differ (or cannot be compared)
        if compare_fingerprints(cur.fp, c.fp)[0] != "unchanged": break
        first = c.request_start; cur = c
    return first


# ---------------------------------------------------------------- the release schedule
@dataclass(frozen=True)
class Release:
    local_date: dt.date
    local_time: str
    name: str
    utc: dt.datetime
    target_day: dt.date
    refresh_only: bool


def releases_for(site, local_date):
    """The four releases of a local date, in order (receta.RELEASES), each with its UTC instant from the zone rules."""
    d = dt.date.fromisoformat(str(local_date)[:10])
    return [Release(d, hhmm, name, receta.local_clock_to_utc(d, hhmm, site.timezone), d + dt.timedelta(days=off), refresh) for hhmm, name, off, refresh in receta.RELEASES]


@dataclass
class ModelState:
    model: str
    status: str
    used: Collection | None
    rests_on_estimate: bool
    rejected: dict
    data_age_h: float | None          # values unchanged in Altura's collections for AT LEAST this long (a lower bound)
    label_relation: str | None


def release_inputs(site, release, collections, previous=None, strict=True):
    """Per model, what a release would use and its status. collections: {model: [Collection, ...]} (anything; only what was received by the release is seen: selection,
    comparison history, freshness and staleness all use that subset); previous: the {model: ModelState} of the previous release of the same target (None = no previous
    release state: freshness unknown). Returns (publish, reason, {model: ModelState})."""
    out = {}
    day_ahead = release.target_day > release.local_date
    win = window_hours_utc(site, release.target_day)
    for m, cols in collections.items():
        seen = received(cols, release.utc, strict)                                  # correction 2: nothing from after the release
        used, est, rej = select(seen, site, release.target_day, release.utc, day_ahead=day_ahead, strict=strict)
        if used is None:
            out[m] = ModelState(m, "incomplete" if seen else "unavailable", None, False, rej, None, None); continue
        age = (release.utc - unchanged_since(seen, used, release.utc, strict)).total_seconds() / 3600
        rel = None
        if previous is None: fresh = "unknown"
        else:
            prev = previous.get(m); prev_used = prev.used if prev else None
            if prev_used is None: fresh = "new"                                     # the previous release had nothing for this model: certain change
            else:
                ds, _, _ = compare_fingerprints(prev_used.fp, used.fp, only=win, min_common=len(win)); rel = label_relation(prev_used.label, used.label, ds)
                fresh = {"changed": "new", "unchanged": "unchanged"}.get(ds, "unknown")
        status = "stale" if age > receta.STALE_DATA_H else fresh
        out[m] = ModelState(m, status, used, est, rej, round(age, 2), rel)
    usable = [s for s in out.values() if s.used is not None]
    if not usable: return False, "no eligible data for any model", out
    if release.refresh_only:
        new = [s.model for s in out.values() if s.status == "new"]
        if new: return True, "newer eligible data: " + ", ".join(new), out
        return False, "no newer eligible data (unchanged, unknown, stale, incomplete or unavailable); the earlier release stands", out
    return True, "first release of the target day", out


# ---------------------------------------------------------------- readers: the existing Stage 4 archive readers -> Collections
def collections_from_rows(rows, bound=None):
    """archivesrc rows of ONE source (read_historical / read_stage: values already aligned by UTC time and point id) -> [Collection], one per model in receta.MODELS_DAILY
    (ACCESS-G is left out of all use). Receipt: response_complete_utc (stage records: confirmed); `bound` = a validated entry of git_receipt_bounds for a historical file
    (status 'estimated'; anything else: receipt unknown). Label: the reported issue time the rows carry (REPORTED). Request start and receipt must agree across a model's rows."""
    by = {}
    for r in rows:
        if r["model"] in receta.MODELS_DAILY: by.setdefault(r["model"], []).append(r)
    ok = bound is not None and bound.get("status") == "estimated"; out = []
    for m in receta.MODELS_DAILY:
        rs = by.get(m)
        if not rs: continue                                                         # the model returned nothing in this source
        one = lambda k: {r[k] for r in rs}
        starts, dones, labels = one("request_start_utc"), one("response_complete_utc"), one("reported_issue_time_utc") - {None}
        if len(starts) != 1 or len(dones) != 1: raise ValueError(f"{rs[0]['source_id']} {m}: request start or receipt differs between rows")
        vals = {}
        for r in rs:
            for v, x in r["values"].items(): vals.setdefault(r["point_key"], {}).setdefault(v, {})[r["valid_time_utc"]] = x
        done = next(iter(dones))
        out.append(Collection(rs[0]["source_id"], m, parse_utc(next(iter(starts))), vals, parse_utc(done), parse_utc(bound["not_after_utc"]) if ok and not done else None,
                              "response_complete_utc (confirmed)" if done else bound["basis"] if bound else "receipt not recorded (only the request start is known)",
                              next(iter(labels)) if len(labels) == 1 else None))
    return out


def archive_collections(kind, path, out=None, bound=None):
    """Laptop: one archive file through the existing Stage 4 path -> (collections, gate). kind: 'hist' (forecast_archive/*.json.gz), 'stage' (version 1/2, Stage 1 folder) or
    'v3' (Stage 3, read only through archivestore.read_verified). archivesrc.identify + read_historical / read_stage (rawalign alignment) give the rows, and archivesrc.gate
    decides whether the source may be served NOW (version 1-3: Stage 2 assessment and monitoring state in `out` must agree with the file). A blocked source gives no
    collections. gate = (active, status, reason)."""
    from . import archivesrc                                                        # laptop only (Stage 4)
    if kind != "hist" and out is None: raise ValueError("a version 1-3 archive needs `out` (the folder holding its Stage 2 evidence) for the integrity gate")
    path = Path(path); meta, rec = archivesrc.identify(kind, path)
    src = dict(meta, kind=meta["source_id"].partition(":")[0])
    g = archivesrc.gate([src], path.parent if kind == "hist" else None, out if out is not None else path.parent)[meta["source_id"]]
    if not g[0]: return [], g
    rows = archivesrc.read_historical(path, meta)[0] if kind == "hist" else archivesrc.read_stage(rec, meta, meta.get("verified") is True)[0]
    return collections_from_rows(rows, bound), g


def git_receipt_bounds(repo, ref="origin/main", path="forecast_archive"):
    """{file name: bound} for every archive file, from the FIRST commit of `ref` that added it. A Git commit time is NOT trusted automatically: the bound is
    `estimated` (an upper bound on receipt, never an exact receipt time) only when every check passes, otherwise `unknown` with the reason. Checks: the adding commit is a
    daily-job commit (author and committer 'daily-bot', subject 'Daily update ...'); its committer time is not earlier than its parent's (no clock going backwards); and
    (checked by validate_bound against the file's own request start) it is not earlier than the request start and not later than it by more than the job's timeout.
    Upper bound = committer time + 1 s (Git keeps whole seconds). Reads Git only (no network)."""
    fmt = "%x1e%H%x1f%P%x1f%an%x1f%cn%x1f%ct%x1f%s"
    log = subprocess.run(["git", "-C", str(repo), "log", "--reverse", "--diff-filter=A", f"--format={fmt}", "--name-only", ref, "--", path], capture_output=True, text=True, check=True).stdout
    out = {}
    for block in log.split("\x1e")[1:]:
        head, _, names = block.partition("\n"); sha, parents, an, cn, ct, subj = head.split("\x1f")
        par = parents.split()[0] if parents.strip() else None
        pct = int(subprocess.run(["git", "-C", str(repo), "show", "-s", "--format=%ct", par], capture_output=True, text=True, check=True).stdout.strip()) if par else None
        for n in (x.strip() for x in names.splitlines()):
            if not n or Path(n).name in out: continue
            problems = []
            if an != "daily-bot" or cn != "daily-bot": problems.append(f"not a daily-job commit (author {an!r}, committer {cn!r})")
            if not subj.startswith("Daily update"): problems.append(f"subject {subj[:40]!r} is not a daily update")
            if pct is not None and int(ct) < pct: problems.append("committer time earlier than the parent commit's (clock not monotonic)")
            t = dt.datetime.fromtimestamp(int(ct), dt.UTC) + dt.timedelta(seconds=1)
            out[Path(n).name] = {"commit": sha, "commit_utc": dt.datetime.fromtimestamp(int(ct), dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "not_after_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 "status": "unknown" if problems else "candidate", "problems": problems}
    return out


def validate_bound(bound, request_start, timeout_min=None):
    """The final check of a git_receipt_bounds entry against the file's own request start: returns a new dict with status 'estimated' (usable as an ESTIMATED upper bound in
    benchmark mode) or 'unknown' (with the reasons). Contradictory (commit before the request: receta.receipt_contradictions) or implausible (commit later than the job's
    timeout after the request) -> unknown."""
    timeout_min = receta.JOB_TIMEOUT_MIN if timeout_min is None else timeout_min; b = dict(bound); probs = list(b.get("problems") or []); s = _aware(request_start, "request_start")
    t = parse_utc(b["commit_utc"])
    if receta.receipt_contradictions(s, None, t): probs.append("commit time before the request started (contradictory)")
    elif t - s > dt.timedelta(minutes=timeout_min): probs.append(f"commit {(t - s).total_seconds() / 60:.0f} min after the request: longer than the job timeout ({timeout_min} min), so not the job that fetched it")
    b["problems"] = probs; b["status"] = "unknown" if probs else "estimated"
    b["basis"] = (f"ESTIMATED upper bound: Git committer time of daily-job commit {b['commit'][:10]} + 1 s (validated: daily-bot, monotonic, after the request, within {timeout_min} min)"
                  if not probs else "receipt unknown: Git commit time not usable (" + "; ".join(probs) + ")")
    return b
