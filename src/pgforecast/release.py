"""Forecast release schedule and forecast-input selection (M4 Batch C, 2026-12-14: TODO 26 schedule, TODO 38 receipt-based gating, TODO 39 run labels).
LOCAL ONLY: implemented and tested, NOT used by daily.yml or daily_forecast.py (forecasting is suspended; adoption needs the reactivation approval, TODO 41).
Standard library + Receta only, so the daily job could use it later without a new dependency.

THREE KINDS OF EVIDENCE ABOUT A FORECAST, KEPT APART (REPORT_v2 §0.2)
  label     the run a provider's metadata names (Open-Meteo meta.json / model_runs). REPORTED. Kept as given, never promoted to an identity, and never by itself
            evidence that data are fresh or available (a label can stay fixed while the data change, and change while the data do not).
  receipt   when Altura had the data in hand.
              confirmed  response_complete_utc recorded by Altura's own collector (Stage 1-3 archives): exact.
              bounded    historical merged archive files: not before the request start (certain) and not after a validated Git commit time (an ESTIMATE, never exact;
                         see git_receipt_bounds). Used only in benchmark mode (strict=False) and always labelled as resting on an estimate.
              unknown    anything else: left unknown, never filled.
  identity  whether the data themselves show which run they came from. Open-Meteo seamless data carry no run provenance, so identity is UNCONFIRMED; the only data-level
            statement available is an EXCLUSION: data unchanged since a collection that started before run X began cannot be run X (excludes_run).
Data with a confirmed receipt and complete coverage are usable WITHOUT a confirmed run identity.

FINGERPRINTS  per model and valid hour (UTC), the first 16 hex digits of the SHA-256 of that hour's values at every point and variable, in a canonical text
  (points and variables sorted; None -> null; numbers as float repr). Two collections are compared only on the valid hours they share (optionally only hours after a time,
  e.g. still in the future): `unchanged` = every shared hour identical over at least receta.FINGERPRINT_MIN_COMMON_HOURS hours; `changed` = any shared hour differs;
  otherwise `not_comparable`. A change is NOT proof of a particular new run, and an unchanged fingerprint under a new label means the label alone changed.

ELIGIBILITY of a collection as the forecast of one model for local day D at a cut-off (eligibility(); reasons in REASONS):
  coverage   it holds every hour of Receta's flying window for D (window_hours_utc) and wind at the launch point in at least Site.min_hours_scored(D) of them;
  timing     it was requested before D's window began; for a day-ahead use the cut-off must be before D and the data must have been received before D (a same-day
             collection never qualifies, even before the window);
  receipt    strict (operational): a confirmed receipt at or before the cut-off. Benchmark mode: also a bounded receipt whose estimated upper bound is at or before
             the cut-off (result marked `estimated`). A request that started after the cut-off is certainly too late. Otherwise unknown -> not eligible.

RELEASES (receta.RELEASES, Victorian local time, daylight saving from the zone rules): 06:00 morning forecast (today), 09:00 refresh, 18:00 next-day forecast, 21:00 refresh;
the headline day-ahead benchmark cut-off is 21:00 local on D-1. A refresh is published only when some model has NEW data (fingerprint differs from what the previous
release used); a changed label alone never triggers one. Per-model status, one word, most severe first:
  unavailable  nothing received for the model by the release;            incomplete  received, but nothing eligible covers the target day;
  stale        eligible data whose values have not changed for more than receta.STALE_DATA_H (labelled; still used: not a safety or scoring rule);
  unchanged    same values as the data the previous release used (a new label does not change this);   new  eligible data with values not used before."""
import datetime as dt, gzip, hashlib, json, subprocess
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from . import receta

REASONS = ("ok", "no_window_coverage", "too_few_wind_hours", "requested_after_window_start", "same_day", "received_after_cutoff", "receipt_unknown_at_cutoff")
STATUS_ORDER = ("unavailable", "incomplete", "stale", "unchanged", "new")
LAUNCH_POINT = "mystic_launch"
WIND = "wind_speed_10m"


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
            for t, x in values[p][v].items():
                t = parse_utc(t) if isinstance(t, str) else _aware(t, "valid hour")
                rows.setdefault(t, []).append(f"{p}|{v}={_canon(x)}")
    return {t: hashlib.sha256("\n".join(r).encode()).hexdigest()[:16] for t, r in rows.items()}


def compare_fingerprints(a, b, after=None, min_common=None):
    """(status, shared hours, changed hours) for two fingerprint dicts, on their shared valid hours (only those after `after` if given). status: unchanged / changed / not_comparable."""
    min_common = receta.FINGERPRINT_MIN_COMMON_HOURS if min_common is None else min_common; after = _aware(after, "after")
    common = [t for t in a.keys() & b.keys() if after is None or t > after]; changed = sum(a[t] != b[t] for t in common)
    if changed: return "changed", len(common), changed
    return ("unchanged" if len(common) >= min_common else "not_comparable"), len(common), 0


def label_relation(old_label, new_label, data_status):
    """How a run label behaved against the data (TODO 39). Labels are compared as given; the data comparison decides what changed."""
    if old_label is None or new_label is None: return "no_label"
    if data_status == "not_comparable": return "not_comparable"
    same = old_label == new_label
    if same: return "same_label_same_data" if data_status == "unchanged" else "data_changed_label_not"      # the latter: the label is stale (TODO 39)
    return "new_label_new_data" if data_status == "changed" else "new_label_same_data"                      # the latter: a changed label alone is not fresh data


# ---------------------------------------------------------------- one model's collection
@dataclass(frozen=True)
class Collection:
    """One model's data from one collection, with its evidence kept apart. values: {point: {variable: {valid hour: value}}} (aligned by the reader)."""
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
        if self.receipt is not None and self.receipt < self.request_start: raise ValueError("receipt before the request started: contradictory, not a collection")
        if self.receipt_not_after is not None and self.receipt_not_after < self.request_start: raise ValueError("receipt bound before the request started: contradictory")
        object.__setattr__(self, "_fp", fingerprints(self.values))

    @property
    def fp(self): return self._fp

    @property
    def identity(self):
        """The run identity statement: the label as reported, identity unconfirmed (Open-Meteo seamless data carry no run provenance)."""
        return {"label": self.label, "label_status": "reported" if self.label else "none", "identity": "unconfirmed",
                "basis": "provider-reported label only; the data carry no run provenance (exclusions: excludes_run)"}

    def received_by(self, cutoff, strict=True):
        """(group, rests_on_estimate): 'pass' / 'would block' / "can't tell" for receipt at or before `cutoff` (the time gate's words)."""
        c = _aware(cutoff, "cutoff")
        if self.receipt is not None: return ("pass" if self.receipt <= c else "would block"), False
        if self.request_start > c: return "would block", False                          # certain: not received before the request began
        if not strict and self.receipt_not_after is not None and self.receipt_not_after <= c: return "pass", True
        return "can't tell", False

    def coverage(self, site, day, launch=LAUNCH_POINT):
        """(reason or None, window hours present, wind hours at the launch). None = covers the day."""
        hours = window_hours_utc(site, day); fp = self.fp
        if any(h not in fp for h in hours): return "no_window_coverage", sum(h in fp for h in hours), None
        wind = (self.values.get(launch) or {}).get(WIND) or {}
        w = {(parse_utc(t) if isinstance(t, str) else t): x for t, x in wind.items()}
        n = sum(1 for h in hours if w.get(h) is not None)
        return (None if n >= site.min_hours_scored(day) else "too_few_wind_hours"), len(hours), n


def eligibility(col, site, day, cutoff, day_ahead=True, strict=True):
    """(reason, rests_on_estimate) for `col` as the forecast for local day `day` at `cutoff`; reason 'ok' = eligible (REASONS)."""
    d = dt.date.fromisoformat(str(day)[:10]); c = _aware(cutoff, "cutoff"); z = ZoneInfo(site.timezone)
    if day_ahead and c.astimezone(z).date() >= d: raise ValueError(f"a day-ahead cut-off must be before the target day {d} (got {c.astimezone(z).isoformat()})")
    why, _, _ = col.coverage(site, d)
    if why: return why, False
    if col.request_start >= window_hours_utc(site, d)[0]: return "requested_after_window_start", False
    g, est = col.received_by(c, strict)
    if g == "would block": return "received_after_cutoff", False
    if g != "pass": return "receipt_unknown_at_cutoff", False
    got = col.receipt or col.receipt_not_after
    if day_ahead and got.astimezone(z).date() >= d: return "same_day", False                 # unreachable with a cut-off before D; kept as a guard
    return "ok", est


def select(cols, site, day, cutoff, day_ahead=True, strict=True):
    """The newest eligible collection of ONE model (by receipt, then request start). Returns (Collection or None, rests_on_estimate, {reason: count of rejected})."""
    ok, rej = [], {}
    for c in cols:
        r, est = eligibility(c, site, day, cutoff, day_ahead, strict)
        if r == "ok": ok.append((c.receipt or c.receipt_not_after, c.request_start, c.source_id, c, est))
        else: rej[r] = rej.get(r, 0) + 1
    if not ok: return None, False, rej
    best = max(ok, key=lambda x: x[:3]); return best[3], best[4], rej


def unchanged_since(history, col):
    """Request start of the earliest collection in the unbroken chain of identical data ending at `col` (history: that model's collections, any order).
    The data cannot be older than that chain says (lower bound on the data's first appearance in Altura's collections)."""
    earlier = sorted((c for c in history if c is not col and c.request_start < col.request_start), key=lambda c: (c.request_start, c.source_id))
    first = col.request_start; cur = col
    for c in reversed(earlier):                                     # newest first: stop at the first collection whose data differ (or cannot be compared)
        if compare_fingerprints(cur.fp, c.fp)[0] != "unchanged": break
        first = c.request_start; cur = c
    return first


def excludes_run(history, col, run_start):
    """True when the data of `col` are unchanged since a collection that STARTED before `run_start`: they cannot come from that run (certain, data-level). False = not excluded
    (which proves nothing about identity)."""
    return unchanged_since(history, col) < _aware(run_start, "run_start")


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


def headline_cutoff(site, target_day):
    """The headline day-ahead benchmark cut-off for local day D: 21:00 Victorian local time on D-1 (aware UTC)."""
    return receta.cutoff_local(target_day, 1, receta.HEADLINE_CUTOFF_LOCAL, site.timezone)


@dataclass
class ModelState:
    model: str
    status: str
    used: Collection | None
    rests_on_estimate: bool
    rejected: dict
    data_age_h: float | None
    label_relation: str | None


def release_inputs(site, release, collections, previous=None, strict=True):
    """Per model, what a release would use and its status. collections: {model: [Collection, ...]} (everything Altura holds, any time: only what was received by the release
    counts); previous: the {model: ModelState} of the previous release of the same target (None = first release). Returns (publish, reason, {model: ModelState})."""
    out = {}
    day_ahead = release.target_day > release.local_date
    for m, cols in collections.items():
        got = [c for c in cols if c.received_by(release.utc, strict)[0] == "pass"]
        used, est, rej = select(cols, site, release.target_day, release.utc, day_ahead=day_ahead, strict=strict)
        if used is None:
            out[m] = ModelState(m, "incomplete" if got else "unavailable", None, False, rej, None, None); continue
        age = (release.utc - unchanged_since(cols, used)).total_seconds() / 3600
        prev = (previous or {}).get(m); prev_used = prev.used if prev else None
        if prev_used is not None:
            ds, _, _ = compare_fingerprints(prev_used.fp, used.fp); rel = label_relation(prev_used.label, used.label, ds)
        else: ds, rel = None, None
        status = "stale" if age > receta.STALE_DATA_H else "unchanged" if ds == "unchanged" else "new"
        out[m] = ModelState(m, status, used, est, rej, round(age, 2), rel)
    usable = [s for s in out.values() if s.used is not None]
    if not usable: return False, "no eligible data for any model", out
    if release.refresh_only:
        new = [s.model for s in out.values() if s.status == "new"]
        if new: return True, "newer eligible data: " + ", ".join(new), out
        return False, "no newer eligible data (unchanged, stale, incomplete or unavailable); the earlier release stands", out
    return True, "first release of the target day", out


# ---------------------------------------------------------------- readers (laptop): historical merged archive files and receipt bounds from Git
def hist_collections(path, bound=None, tz=None):
    """The models of one historical merged archive file (`forecast_archive/*.json.gz`) as Collections. Times: label minus the response's fixed utc_offset_seconds
    (receta.labelled_hours_to_utc; a file whose labels cannot be read that way raises receta.TimeLabelError). Receipt: never confirmed (not recorded); `bound` = a validated
    entry of git_receipt_bounds (or None: receipt unknown). Label: the file's model_runs entry for the model (reported)."""
    tz = tz or receta.site().timezone; j = json.load(gzip.open(path, "rt")); start = parse_utc(j["fetched_utc"])          # request START (written before the first request)
    hours = [receta.labelled_hours_to_utc(r["hourly"]["time"], r.get("utc_offset_seconds"), tz) for r in j["response"]]
    runs = j.get("model_runs") or {}; names = {v: k for k, v in receta.RUN_LOG_NAMES.items()}; out = []
    for m in receta.MODELS_DAILY:                                                   # ACCESS-G is left out of all use (raw copies keep it, unread)
        vals = {}
        for p, r, hs in zip(j["points"], j["response"], hours):
            vals[p] = {k[: -len(m) - 1]: dict(zip(hs, v)) for k, v in r["hourly"].items() if k.endswith("_" + m) and isinstance(v, list)}
        if not any(x is not None for p in vals.values() for col in p.values() for x in col.values()): continue      # the model returned nothing in this file
        run = (runs.get(names.get(m)) or {}).get("run_init_utc") if isinstance(runs, dict) else None
        ok = bound is not None and bound.get("status") == "estimated"
        out.append(Collection(f"hist:{Path(path).name}", m, start, vals, None, parse_utc(bound["not_after_utc"]) if ok else None,
                              bound["basis"] if bound else "receipt not recorded (historical file: only the request start is known)", run))
    return out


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
    benchmark mode) or 'unknown' (with the reasons). Contradictory (commit before the request) or implausible (commit later than the job's timeout after the request) -> unknown."""
    timeout_min = receta.JOB_TIMEOUT_MIN if timeout_min is None else timeout_min; b = dict(bound); probs = list(b.get("problems") or []); s = _aware(request_start, "request_start")
    t = parse_utc(b["commit_utc"])
    if t < s: probs.append("commit time before the request started (contradictory)")
    elif t - s > dt.timedelta(minutes=timeout_min): probs.append(f"commit {(t - s).total_seconds() / 60:.0f} min after the request: longer than the job timeout ({timeout_min} min), so not the job that fetched it")
    b["problems"] = probs; b["status"] = "unknown" if probs else "estimated"
    b["basis"] = (f"ESTIMATED upper bound: Git committer time of daily-job commit {b['commit'][:10]} + 1 s (validated: daily-bot, monotonic, after the request, within {timeout_min} min)"
                  if not probs else "receipt unknown: Git commit time not usable (" + "; ".join(probs) + ")")
    return b
