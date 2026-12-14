"""Receta: the one place that says how raw rows become daily summaries (stage 2 of raw data -> source tables -> Receta -> ...).

What it holds
  - Read from sites/<id>.yaml (Receta is the only code that reads these keys): time zone, launch height, flying window.
  - Read from sites/<id>/calendar.yaml (only Receta reads this file): public holidays, comp weeks (bright_open), comp distance weight, unknown months.
  - Values that used to live only in code: minimum window hours, the model lists, tandem class, "went XC" distance, month tolerance, label start date.
  - The time gate's settings: each model's publish delay and the cut-off for each use (see timegate.py and scripts/time_gate_report.py); the named gate profiles and the
    provisional sensitivity-test delays (M4 Batch C, 2026-12-14); the release schedule (06:00 / 09:00 / 18:00 / 21:00 Victorian local) and the 21:00 headline cut-off, the
    staleness and fingerprint settings and the job timeout that release.py uses.
  - The shared helpers that apply them: Site.window() (flying-window hours of an hourly table) and Site.day_labels() (one labelled row per day).
THE TIME-GATE RULE (switched on for the walk-forward test): rows the gate marks "can't tell" or "would block" may be used for training and for benchmarks
labelled as such. They may never be test inputs for a number that claims day-ahead skill.

Where two scripts used different definitions, both are kept under their own names (MIN_HOURS_SCORED / MIN_HOURS_DASHBOARD, the three model lists)
and listed in SPEC.md; nothing here changes a result.

Pure standard library + PyYAML at import time: the GitHub daily job (no numpy, no data/ folder) imports it. Site.day_labels() reads flights only
through the source-table loaders (pgforecast.sourcetables, imported when it is called), so it is a laptop-only helper."""
import datetime as dt
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo
import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_SITE = "bright"

# ---------- values that lived only in code (moved here; every script reads them from here) ----------
MIN_HOURS_SCORED = 4            # of the 6 window hours: a model (or BARRA-C2) is scored for a day only with wind data in at least this many (scoreboard, Creo tests, rule tests)
MIN_HOURS_DASHBOARD = 1         # the daily job scores a model with wind data in at least 1 window hour (it only skips a model with none). Disagrees with MIN_HOURS_SCORED; kept as it is.

# Model lists, in the order each user has always had them (order changes float sums and the order of keys in written files). Three lists, kept as they are.
# ACCESS-G removed everywhere 2026-12-01 (BOM stopped publishing 2025-06-26). Re-adding it needs a test first.
MODELS_DAILY = ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"]   # the dashboard's models; also the scoreboard, Creo and the rule tests. GFS first = the "best model" for wording
MODELS_SINGLE_RUNS = ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"]                  # Single Runs API models (Creo walk-forward part A)
MODELS_RANKED = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless"]                       # the daily job's models without ACCESS-G, in the ranking order (model_weights.py, forecast_error_stations.py)

TANDEM_CLASS = "T"              # XContest glider class of tandem flights: never counted in labels or grading
XC_KM = 20.0                    # a day "went XC" when its best flight is at least this long (Creo's share curve and its panel text)
MONTH_TOLERANCE = 2             # an XContest month short by this many saved flights or fewer still counts as complete
LABEL_START = "2022-01-01"      # first day of the scoreboard (default --from) and of Creo's training/tests

# Seasons for the flying window (Southern Hemisphere), from the LOCAL month.
SEASON_OF_MONTH = {12: "summer", 1: "summer", 2: "summer", 3: "autumn", 4: "autumn", 5: "autumn", 6: "winter", 7: "winter", 8: "winter", 9: "spring", 10: "spring", 11: "spring"}
BASE_WINDOW_HOURS = 6           # the fixed 11:00-16:00 window counts 6 hours (both ends inclusive); MIN_HOURS_* are counts of these 6


def share_ceil(count, n_hours):
    """`count` of the 6 fixed-window hours, as the same share of `n_hours`, rounded up (integer maths: 4 of 6 -> 2 of 3 -> 2 for a 3-hour window)."""
    return -(-count * n_hours // BASE_WINDOW_HOURS)


# ---------- time gate settings ----------
# Publish delay per model: hours from a run's start until Open-Meteo has it. GFS and ICON: the largest delay seen in model_runs/log.csv (2026-11-24 to 11-28:
# GFS 6.46 h, ICON 4.22 h), rounded up. ECMWF: 8.5 h (30 log entries, 11 distinct runs, 7.07 to 8.20 h). tests/test_receta.py recomputes the largest delay from
# log.csv and FAILS if a logged delay is larger than the value here: that failure is the signal to revisit it. ACCESS-G: never logged -> no delay known, so its
# rows are "can't tell".
UNGATED_LABEL = "Inputs not time-gated: a benchmark, not a measure of day-ahead skill."      # first line of every report whose test inputs are not gated (scoreboard --lead d1/d2, creo_test LOYO, walk-forward benchmark)
PUBLISH_DELAY_H = {"ecmwf_ifs025": 8.5, "gfs_seamless": 7, "icon_seamless": 5}
RUN_LOG_NAMES = {"ecmwf_ifs025": "ecmwf_ifs025", "ncep_gfs025": "gfs_seamless", "dwd_icon": "icon_seamless"}   # model_runs/log.csv name -> forecast table name
# The daily job's evening run is scheduled at 08:45 UTC (.github/workflows/daily.yml; 19:45 AEDT / 18:45 AEST). A scheduled run never starts early, so the
# forecast the job publishes for day D at lead N can only use what was known at 08:45 UTC on day D-N. (The runs actually fire 5-10 h late: SPEC.md §7.)
JOB_EVENING_UTC = dt.time(8, 45)


def cutoff_day_ahead(target_date, lead=1):
    """The moment a lead-N forecast for local day `target_date` is made: 08:45 UTC on day D-N (timezone-aware UTC)."""
    d = dt.date.fromisoformat(str(target_date)[:10]) - dt.timedelta(days=int(lead))
    return dt.datetime.combine(d, JOB_EVENING_UTC, tzinfo=dt.timezone.utc)


# ---------- M4 Batch C (approved 2026-12-14; DECISIONS 2026-12-14; evidence evaluations/m4_batch_c/REPORT_v2.md) ----------
# Conservative per-model delays for SENSITIVITY TESTS ONLY: provisional assumptions from REPORT_v2 §7, NOT verified availability and NOT operational delays. PUBLISH_DELAY_H above
# is unchanged (and test_receta's known failure on it stays: TODO 26).
SENSITIVITY_DELAY_H = {"ecmwf_ifs025": 9, "gfs_seamless": 8.5, "icon_seamless": 10.5}
ESTIMATED_AVAILABILITY_LABEL = ("Estimated availability: the time gate uses issue time + an ASSUMED publication delay (no recorded receipt); "
                                "not verified day-ahead availability.")       # first line of every report whose gated inputs rest on assumed delays
SENSITIVITY_LABEL = "Sensitivity test with PROVISIONAL conservative delays (GFS 8.5 h, ECMWF 9 h, ICON 10.5 h; not verified, not operational)."
HEADLINE_CUTOFF_LOCAL = "21:00"     # the headline day-ahead accuracy benchmark: 21:00 Victorian local time on D-1 (a separate benchmark; earlier ones keep their cut-offs)
# Named gate profiles: delays + cut-off (cutoff_local None = 08:45 UTC on D-N, the original; "HH:MM" = that local time on D-N). Scripts take one with --gate.
GATE_PROFILES = {
    "original":    dict(delays=PUBLISH_DELAY_H, cutoff_local=None, text="original delays (GFS 7 h, ECMWF 8.5 h, ICON 5 h after run start), known by 08:45 UTC on day D-N"),
    "sensitivity": dict(delays=SENSITIVITY_DELAY_H, cutoff_local=None, text="PROVISIONAL sensitivity delays (GFS 8.5 h, ECMWF 9 h, ICON 10.5 h), known by 08:45 UTC on day D-N (original cut-off)"),
    "evening21":   dict(delays=SENSITIVITY_DELAY_H, cutoff_local=HEADLINE_CUTOFF_LOCAL, text="PROVISIONAL sensitivity delays (GFS 8.5 h, ECMWF 9 h, ICON 10.5 h), known by 21:00 Victorian local time on day D-N (the 21:00 headline benchmark)"),
}


def gate_profile_text(name):
    return GATE_PROFILES[name]["text"]


# Release schedule (TODO 26; implemented locally in release.py, NOT used by the daily job): (local time, name, target day offset, refresh only).
RELEASES = (("06:00", "morning forecast", 0, False), ("09:00", "morning refresh", 0, True), ("18:00", "next-day forecast", 1, False), ("21:00", "next-day refresh", 1, True))
STALE_DATA_H = 24                   # release.py: a model's data unchanged (identical fingerprints) for longer than this is labelled `stale` (label only; it is still used)
FINGERPRINT_MIN_COMMON_HOURS = 24   # release.py: two collections are called unchanged only when at least this many shared valid hours are all identical
PARALLEL_WINDOW_H = 3               # release.py, sourcetables.forecast_archive: a collection WITHOUT a confirmed receipt (GitHub's merged files) and one WITH (the local collectors) requested within this
                                    # long of each other and carrying identical values on every shared cell are ONE capture of the provider, kept once (the confirmed one); anything else stays separate
JOB_TIMEOUT_MIN = 150               # .github/workflows/daily.yml timeout-minutes: a commit later than this after a file's request start is not the job that fetched it
METADATA_STALE_H = 6                # rawarchive: model_runs metadata whose last matching log row is older than this at request time is flagged metadata_stale (label only)


def local_clock_to_utc(date, hhmm, tz):
    """A local wall-clock time 'HH:MM' on a local date in zone `tz` -> aware UTC. A time skipped or repeated by a daylight-saving change raises ValueError (never guessed)."""
    if not (isinstance(hhmm, str) and len(hhmm) == 5 and hhmm[2] == ":" and hhmm[:2].isdigit() and hhmm[3:].isdigit()): raise ValueError(f"local time must be 'HH:MM', not {hhmm!r}")
    d = dt.date.fromisoformat(str(date)[:10]); z = ZoneInfo(tz); naive = dt.datetime.combine(d, dt.time(int(hhmm[:2]), int(hhmm[3:])))
    real = {a.utcoffset() for a in (naive.replace(tzinfo=z, fold=0), naive.replace(tzinfo=z, fold=1)) if a.astimezone(dt.timezone.utc).astimezone(z).replace(tzinfo=None) == naive}
    if not real: raise ValueError(f"{d} {hhmm} does not exist in {tz} (clocks went forward)")
    if len(real) > 1: raise ValueError(f"{d} {hhmm} occurs twice in {tz} (clocks went back)")
    return (naive - real.pop()).replace(tzinfo=dt.timezone.utc)


def cutoff_local(target_date, lead=1, hhmm=HEADLINE_CUTOFF_LOCAL, tz=None):
    """The cut-off 'HH:MM' Victorian local time (site zone) on day D-N for local target day D (aware UTC); the default is the 21:00 headline cut-off on D-1."""
    d = dt.date.fromisoformat(str(target_date)[:10]) - dt.timedelta(days=int(lead))
    return local_clock_to_utc(d, hhmm, tz or site().timezone)


def receipt_contradictions(request_start=None, receipt=None, receipt_not_after=None):
    """THE one consistency rule for receipt evidence (M4 Batch C correction 3, 2026-12-14), shared by release.Collection, timegate kind 'receipt' and
    timeprov.derive_availability: a list of contradictions (empty = consistent). Each argument is an aware datetime or None (None = not recorded: never a contradiction).
    Contradictory: a confirmed receipt before the request started; an estimated receipt upper bound before the request started; a confirmed receipt AFTER the estimated
    upper bound (the bound would be wrong). Evidence that contradicts itself is never used: the callers treat it as unknown (or refuse it), never as a pass or a block."""
    for t, what in ((request_start, "request start"), (receipt, "receipt"), (receipt_not_after, "receipt bound")):
        if t is not None and (not isinstance(t, dt.datetime) or t.tzinfo is None): raise ValueError(f"{what} must be a timezone-aware datetime or None (got {t!r})")
    out = []
    if request_start is not None and receipt is not None and receipt < request_start: out.append("confirmed receipt before the request started")
    if request_start is not None and receipt_not_after is not None and receipt_not_after < request_start: out.append("estimated receipt bound before the request started")
    if receipt is not None and receipt_not_after is not None and receipt > receipt_not_after: out.append("confirmed receipt after the estimated receipt bound")
    return out


# Cut-off per use: what each script reads, which side of the data it is (input = what a prediction would see; label = the answer used to train;
# truth = the answer used only to score) and the rule for its cut-off. scripts/time_gate_report.py applies these; nothing blocks yet (report mode).
GATE_USES = {
    "scoreboard (hist)": dict(inputs="src_forecast_hist", cutoff="day-ahead lead 1 (the dashboard's 'tomorrow')", barra="B score: same cut-off", labels="truth (not gated)"),
    "scoreboard (prev d1/d2)": dict(inputs="src_forecast_prev", cutoff="day-ahead at the row's own lead", labels="truth (not gated)"),
    "Creo training: creo_test (LOYO)": dict(inputs="src_forecast_hist", cutoff="day-ahead lead 1", labels="start of the test year (local)"),
    "Creo training: creo_train": dict(inputs="src_forecast_hist", cutoff="day-ahead lead 1", labels="the training run (now)"),
    "Creo walk-forward: train side": dict(inputs="src_forecast_hist", cutoff="day-ahead lead 1 of the week's first day", labels="same cut-off"),
    "Creo walk-forward: test side": dict(inputs="src_forecast_single (A), src_forecast_prev (B)", cutoff="day-ahead at the row's lead"),
    "forecast_error": dict(inputs="src_forecast_hist + src_forecast_prev", cutoff="day-ahead (hist as lead 1, prev at its lead)", barra="truth (not gated)"),
}


def cutoff_year_start(year, tz):
    """Leave-one-year-out: the model for test year Y would be trained before Y starts (local midnight, 1 January), as UTC."""
    return dt.datetime(int(year), 1, 1, tzinfo=ZoneInfo(tz)).astimezone(dt.timezone.utc)


def is_free_day(date, holidays):
    """Saturday, Sunday or a listed public holiday (date strings)."""
    return dt.date.fromisoformat(str(date)).weekday() >= 5 or str(date) in set(holidays)


# ---------- Open-Meteo local-time labels and daylight saving (TODO 37) ----------
# Open-Meteo labels a whole response (`hourly.time`, local strings) with the ONE UTC offset in force when the request was made (`utc_offset_seconds`), also for hours after a
# clock change; the strings are therefore not civil time across a change (a request across the 2026-10-04 change contained the non-existent 02:00; design/data_foundation.md A). The only reading that never guesses is
# utc = label - utc_offset_seconds; the site's real local clock is then taken from that UTC instant. Both operational archive readers and the daily job use these functions.
class TimeLabelError(ValueError):
    """A response's time labels cannot be turned into UTC without guessing (missing or implausible offset, unparsable or non-consecutive strings)."""


def allowed_offsets(first_local, tz):
    """The UTC offsets (seconds) the zone `tz` uses in the year of `first_local`: standard time and daylight time."""
    z = ZoneInfo(tz); y = dt.datetime.fromisoformat(first_local).year
    return {int(dt.datetime(y, m, 15, 12, tzinfo=z).utcoffset().total_seconds()) for m in (1, 7)}


def labelled_hours_to_utc(stamps, offset_seconds, tz):
    """Hourly strings that carry ONE fixed offset (how Open-Meteo labels a response) -> timezone-aware UTC datetimes. Raises TimeLabelError for a non-integer or implausible offset
    (not an offset `tz` uses in that year), strings that are not consecutive whole hours (a repeated or skipped hour means the labelling is not what is assumed), unparsable strings."""
    if type(offset_seconds) is not int: raise TimeLabelError(f"utc_offset_seconds missing or not an integer: {offset_seconds!r}")
    if not stamps: return []
    try: naive = [dt.datetime.fromisoformat(s) for s in stamps]
    except (ValueError, TypeError) as e: raise TimeLabelError(f"unparsable local time string ({type(e).__name__})") from None
    if any(n.tzinfo is not None for n in naive): raise TimeLabelError("a time string carries its own offset in a response with a fixed utc_offset_seconds")
    if offset_seconds not in allowed_offsets(stamps[0], tz): raise TimeLabelError(f"utc_offset_seconds {offset_seconds} is not an offset of {tz} in {naive[0].year}")
    for i in range(1, len(naive)):
        if naive[i] - naive[i - 1] != dt.timedelta(hours=1): raise TimeLabelError(f"hour {i}: {stamps[i]!r} does not follow {stamps[i - 1]!r} by one hour; not a consecutive hourly series")
    off = dt.timedelta(seconds=offset_seconds)
    try: return [(n - off).replace(tzinfo=dt.timezone.utc) for n in naive]
    except OverflowError: raise TimeLabelError("a time string is outside the range of dates") from None


def local_strings(hours_utc, tz):
    """UTC datetimes -> the zone's real local clock as 'YYYY-MM-DDTHH:MM' (the shape Open-Meteo uses). After a clock change that ends daylight saving the repeated hour appears twice:
    use the UTC list, not these strings, as the key of an hour."""
    z = ZoneInfo(tz); return [h.astimezone(z).strftime("%Y-%m-%dT%H:%M") for h in hours_utc]


def response_hours(hourly, offset_seconds, tz):
    """(UTC datetimes, real local strings) of one archived or fetched response's `hourly.time`."""
    u = labelled_hours_to_utc(hourly["time"], offset_seconds, tz); return u, local_strings(u, tz)


# ---------- per-site definitions ----------
class Site:
    """The in-scope definitions of one site. Get it with receta.site(id)."""

    def __init__(self, site_id, root=None):
        root = Path(root) if root else ROOT
        cfg = yaml.safe_load((root / "sites" / f"{site_id}.yaml").read_text())
        calp = root / "sites" / site_id / "calendar.yaml"
        cal = (yaml.safe_load(calp.read_text()) or {}) if calp.exists() else {}
        self.id = site_id
        self.timezone = cfg["timezone"]
        self.launch_height_m = cfg["launch_height_m"]
        self.flying_window_local = tuple(cfg["flying_window_local"])            # ("11:00", "16:00"), both ends inclusive
        self.window_hours = tuple(int(x[:2]) for x in self.flying_window_local)  # (11, 16): the scoreboard's hour test (minutes ignored, as before)
        self.window_hour_range = range(self.window_hours[0], self.window_hours[1] + 1)
        # Seasonal windows (TODO 21): OFF unless flying_window_mode is "seasonal". Fixed mode ignores every date argument below and behaves exactly as before.
        self.window_mode = cfg.get("flying_window_mode", "fixed")
        if self.window_mode not in ("fixed", "seasonal"): raise ValueError(f"sites/{site_id}.yaml: flying_window_mode must be fixed or seasonal, not {self.window_mode!r}")
        self.window_seasonal = {k: tuple(v) for k, v in (cfg.get("flying_window_seasonal") or {}).items()}
        if self.window_mode == "seasonal" and set(self.window_seasonal) != set(SEASON_OF_MONTH.values()): raise ValueError(f"sites/{site_id}.yaml: flying_window_seasonal needs summer, autumn, winter and spring")
        self.public_holidays = [str(d) for d in cal.get("public_holidays", [])]
        self.comp_events = cal.get("bright_open", [])
        if self.comp_events and "comp_distance_weight" not in cal: raise ValueError(f"sites/{site_id}/calendar.yaml lists comp weeks but no comp_distance_weight")
        self.comp_distance_weight = cal.get("comp_distance_weight")
        self.unknown_months = {str(m) for m in cal.get("unknown_months", [])}

    def window_local(self, date=None):
        """The ("HH:MM", "HH:MM") window of a local date ('YYYY-MM-DD' or a date). Fixed mode: always flying_window_local. Seasonal: that date's season (local month)."""
        if self.window_mode == "fixed": return self.flying_window_local
        if date is None: raise ValueError("seasonal flying window needs a date")
        return self.window_seasonal[SEASON_OF_MONTH[int(str(date)[5:7])]]

    def window_hours_for(self, date=None):
        """(first hour, last hour) of the window on that date, last included (minutes ignored, as in window_hours)."""
        if self.window_mode == "fixed": return self.window_hours
        w = self.window_local(date); return (int(w[0][:2]), int(w[1][:2]))

    def n_window_hours(self, date=None):
        a, b = self.window_hours_for(date); return b - a + 1

    def min_hours_scored(self, date=None):
        """MIN_HOURS_SCORED for that date. Fixed: the constant. Seasonal: the same share of the window's hours, rounded up."""
        return MIN_HOURS_SCORED if self.window_mode == "fixed" else share_ceil(MIN_HOURS_SCORED, self.n_window_hours(date))

    def min_hours_dashboard(self, date=None):
        return MIN_HOURS_DASHBOARD if self.window_mode == "fixed" else share_ceil(MIN_HOURS_DASHBOARD, self.n_window_hours(date))

    def hour_mask(self, loc):
        """Boolean mask for a tz-aware local datetime Series: is the row inside its own date's window (hour test, both ends included)."""
        if self.window_mode == "fixed": return (loc.dt.hour >= self.window_hours[0]) & (loc.dt.hour <= self.window_hours[1])
        import pandas as pd
        lo = loc.dt.month.map(lambda m: int(self.window_seasonal[SEASON_OF_MONTH[m]][0][:2])); hi = loc.dt.month.map(lambda m: int(self.window_seasonal[SEASON_OF_MONTH[m]][1][:2]))
        return pd.Series((loc.dt.hour >= lo) & (loc.dt.hour <= hi), index=loc.index)

    def in_window_hhmm(self, hhmm, date=None):
        """The daily job's test on a local 'HH:MM' string (string comparison, both ends inclusive). Seasonal mode needs the local date."""
        w = self.window_local(date); return w[0] <= hhmm <= w[1]

    def is_free_day(self, date):
        """Saturday, Sunday or one of this site's public holidays."""
        return is_free_day(date, self.public_holidays)

    def window(self, df):
        """Keep the flying-window hours of an hourly table with a naive-UTC `time_utc` column; adds the local `date`. (Was scoreboard.py window().)"""
        loc = df["time_utc"].dt.tz_localize("UTC").dt.tz_convert(self.timezone)
        df = df[self.hour_mask(loc)].copy(); df["date"] = loc[df.index].dt.strftime("%Y-%m-%d"); return df

    def day_labels(self, first, launch_id, root=None):
        """One labelled row per judgeable day from `first` (see scoreboard.build_day_labels), read through the source-table loaders.
        Returns (labels, number of days with an XContest day status, number of 'unknown' days from `first`). (Was scoreboard.py labels().)"""
        from pgforecast import scoreboard as SB, sourcetables as ST
        flights = ST.xcontest_rows("SELECT date, glider_class, distance_km FROM src_flight_xcontest WHERE site=? AND date>=?", (launch_id, first), root=root)
        status, complete = ST.xcontest_status(launch_id, root=root)
        igc = []
        if ST.igc_exists(root=root):
            igc = [d for (d,) in ST.igc_rows("SELECT DISTINCT date FROM src_flight_igc WHERE launch_site=? AND date>=?", (launch_id, first), root=root)]
        last = max(status) if status else first
        lab = SB.build_day_labels(flights, igc, status, complete, first, last, self.comp_events, self.comp_distance_weight, self.unknown_months)
        return lab, len(status), sum(1 for d in status if d >= first and status[d] == "unknown")


@lru_cache(maxsize=None)
def _site(site_id, root):
    return Site(site_id, root)


def site(site_id=DEFAULT_SITE, root=None):
    """The definitions of a site (read once per process)."""
    return _site(site_id, str(root) if root else None)
