"""Time gate, REPORT MODE: for one use, a cut-off time and a set of rows, put every row in one group. It changes no data and blocks nothing;
scripts/time_gate_report.py lists what it would block (data/receta/time_gate_report.md). Switching it on is a later step.

Groups:  pass         = known at or before the cut-off
         would block  = known after the cut-off
         can't tell   = the row does not say when it was known (or gives only a bound that does not settle it)

When a row counts as known (kind):
  'issue'   forecast with issue_time_utc: issue time + that model's publish delay (receta.PUBLISH_DELAY_H). No issue time, or a model with no
            known delay (ACCESS-G): can't tell.
  'prev'    Previous Runs API row (lead_days N): Open-Meteo defines `_previous_dayN` as "the value predicted N x 24 hours before valid time"
            (https://open-meteo.com/en/docs/previous-runs-api); it does not say which run. So the run started at or before valid - N x 24 h and was
            published by valid - N x 24 h + publish delay at the latest: pass if that bound is at or before the cut-off, otherwise can't tell (never
            "would block": the run may have been earlier).
  'received' src_forecast_archive rows (Stage 4): response_complete_utc, the time the whole response had been received (exact, microsecond precision, no publish delay added). Known only
            for stage archives; NULL (historical files record only the request start) = can't tell. Passing means "was received at or before the cut-off": availability, NOT a confirmed
            lead time and NOT proof that an operational prediction at that cut-off could have used it. A response completed after the cut-off is 'would block'. Never use retrieved_at_utc (rounded).
  'none'    rows with no issue time (src_forecast_hist; archive rows with a NULL issue time): can't tell.
  'event'   observations and flights: valid_time_utc.
  'barra'   BARRA-C2: the end of the hourly mean (stamps at HH:30 are mid-hour, so + 30 min; a stamp on the hour is taken as it is).
Needs pandas (laptop only)."""
import pandas as pd
from pgforecast import receta

PASS, BLOCK, UNKNOWN = "pass", "would block", "can't tell"
GROUPS = (PASS, BLOCK, UNKNOWN)
KINDS = ("issue", "prev", "none", "event", "barra", "received")


def _utc(s):
    s = pd.to_datetime(s)
    return s.dt.tz_localize("UTC") if s.dt.tz is None else s.dt.tz_convert("UTC")


def _delay(models, delays):
    return pd.to_timedelta(models.map(lambda m: delays.get(m)), unit="h")      # NaT where the model has no known delay


def known_at(df, kind, delays=None):
    """(time, exact): when each row became known (timezone-aware UTC; NaT = can't tell) and whether that time is exact (True) or only an upper bound (False)."""
    delays = receta.PUBLISH_DELAY_H if delays is None else delays
    if kind == "issue":
        return _utc(df["issue_time_utc"]) + _delay(df["model"], delays), True
    if kind == "prev":
        return _utc(df["valid_time_utc"]) - pd.to_timedelta(df["lead_days"].astype(float) * 24, unit="h") + _delay(df["model"], delays), False
    if kind == "received":
        return _utc(df["response_complete_utc"]), True
    if kind == "none":
        return pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]"), True
    if kind == "event":
        return _utc(df["valid_time_utc"]), True
    if kind == "barra":
        v = _utc(df["valid_time_utc"]); return v + pd.to_timedelta((v.dt.minute == 30).astype(int) * 30, unit="min"), True
    raise ValueError(f"unknown kind {kind!r} (one of {KINDS})")


def classify(df, cutoff, kind, delays=None):
    """One group per row (Series of 'pass' / 'would block' / "can't tell"). cutoff: one time or a Series aligned with df (UTC, aware or naive-as-UTC)."""
    t, exact = known_at(df, kind, delays)
    c = _utc(cutoff) if isinstance(cutoff, pd.Series) else pd.Timestamp(cutoff).tz_localize("UTC") if pd.Timestamp(cutoff).tzinfo is None else pd.Timestamp(cutoff).tz_convert("UTC")
    out = pd.Series(UNKNOWN, index=df.index, dtype=object)
    known = t.notna()
    out[known & (t <= c)] = PASS
    if exact: out[known & (t > c)] = BLOCK
    return out


def day_ahead_cutoffs(dates, lead):
    """receta.cutoff_day_ahead for a Series of local target dates ('YYYY-MM-DD') and a lead (number or aligned Series): 08:45 UTC on day D - lead."""
    t = receta.JOB_EVENING_UTC
    d = pd.to_datetime(dates) - pd.to_timedelta(lead if isinstance(lead, pd.Series) else pd.Series(lead, index=dates.index), unit="D")
    return (d + pd.Timedelta(hours=t.hour, minutes=t.minute)).dt.tz_localize("UTC")


def model_day_filter(df, kind, lead, day_col="date", delays=None):
    """The walk-forward test side's rule: a model's rows for a day are kept only if EVERY row of that model-day (the flying-window hours) passes the day-ahead
    cut-off for `lead`; otherwise the model is left out for that day. df needs `model`, a local-date column (`day_col`) and what `kind` needs (issue_time_utc, or
    valid_time_utc and lead_days). Returns (keep: boolean Series aligned to df, ok: Series indexed by (date, model) with True where the model-day passes)."""
    g = classify(df, day_ahead_cutoffs(df[day_col], lead), kind, delays)
    ok = (g == PASS).groupby([df[day_col], df["model"]]).all()
    keep = pd.Series([bool(ok[(d, m)]) for d, m in zip(df[day_col], df["model"])], index=df.index) if len(df) else pd.Series(dtype=bool)
    return keep, ok


def gate_frame(raw, kind, lead, delays=None):
    """The test side of the walk-forward: `raw` = hourly rows with `model`, `date` (local), `time_utc` (naive UTC valid hour) and, for kind 'issue', `issue_time_utc`.
    Returns (kept, stats): `kept` = the rows of model-days that fully pass (same row order and columns; a model failing on one hour is left out for that day; a day with
    no model left has no rows), stats = dict(days_before, days_after, models={model: (model-days kept, model-days)})."""
    d = raw.copy(); d["valid_time_utc"] = d["time_utc"].dt.tz_localize("UTC"); d["lead_days"] = lead
    keep, ok = model_day_filter(d, kind, lead, delays=delays)
    kept = raw[keep.to_numpy()]
    models = {m: (int(ok.xs(m, level="model").sum()), int(len(ok.xs(m, level="model")))) for m in sorted(ok.index.get_level_values("model").unique())} if len(ok) else {}
    return kept, dict(days_before=int(raw["date"].nunique()), days_after=int(kept["date"].nunique()), models=models)


def summary(groups, dates):
    """{group: (rows, first date, last date)} for the rows in each group; dates: a Series of date strings aligned with groups."""
    out = {}
    for g in GROUPS:
        d = dates[groups == g]
        out[g] = (int(len(d)), d.min() if len(d) else None, d.max() if len(d) else None)
    return out
