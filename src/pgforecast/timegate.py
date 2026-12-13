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
  'receipt' (M4 Batch C, TODO 38) archive rows by RECEIPT: response_complete_utc when recorded (confirmed, exact: pass / would block, as 'received'); otherwise request_start_utc
            is a certain lower bound (after the cut-off: would block) and receipt_not_after_utc an ESTIMATED upper bound (a validated Git commit time, release.git_receipt_bounds;
            never an exact receipt): at or before the cut-off it passes in benchmark mode and is marked as resting on an estimate (receipt_estimated), in strict mode (strict=True,
            the operational rule) it is can't tell. No bound: can't tell. Same rule as timeprov.TIMEGATE_KINDS['receipt'].
            Receipt evidence that contradicts itself (receta.receipt_contradictions: a receipt or bound before the request start, a receipt after the bound) is can't tell,
            never a pass or a block (correction 3, 2026-12-14).
  'none'    rows with no issue time (src_forecast_hist; archive rows with a NULL issue time): can't tell.
  'event'   observations and flights: valid_time_utc.
  'barra'   BARRA-C2: the end of the hourly mean (stamps at HH:30 are mid-hour, so + 30 min; a stamp on the hour is taken as it is).
CUT-OFFS: day_ahead_cutoffs gives 08:45 UTC on D-N (receta.cutoff_day_ahead, the original cut-off) or, with at='HH:MM', that Victorian local clock time on D-N (daylight saving
from the zone rules; receta.cutoff_local). PROFILES (receta.GATE_PROFILES): profile(name) -> the delays and cut-off of a named gate, so a report can say which it used.
Needs pandas (laptop only)."""
import pandas as pd
from pgforecast import receta

PASS, BLOCK, UNKNOWN = "pass", "would block", "can't tell"
GROUPS = (PASS, BLOCK, UNKNOWN)
KINDS = ("issue", "prev", "none", "event", "barra", "received", "receipt")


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
    if kind == "receipt": raise ValueError("kind 'receipt' mixes exact receipts and estimated bounds: use classify (it has no single known-at time)")
    if kind == "none":
        return pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]"), True
    if kind == "event":
        return _utc(df["valid_time_utc"]), True
    if kind == "barra":
        v = _utc(df["valid_time_utc"]); return v + pd.to_timedelta((v.dt.minute == 30).astype(int) * 30, unit="min"), True
    raise ValueError(f"unknown kind {kind!r} (one of {KINDS})")


def _cut(cutoff):
    return _utc(cutoff) if isinstance(cutoff, pd.Series) else pd.Timestamp(cutoff).tz_localize("UTC") if pd.Timestamp(cutoff).tzinfo is None else pd.Timestamp(cutoff).tz_convert("UTC")


def _opt(df, col):
    return _utc(df[col]) if col in df.columns else pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")


def _receipt(df, c, strict):
    """(groups, rests_on_estimate) for kind 'receipt'."""
    r, s, b = _opt(df, "response_complete_utc"), _opt(df, "request_start_utc"), _opt(df, "receipt_not_after_utc")
    out = pd.Series(UNKNOWN, index=df.index, dtype=object); est = pd.Series(False, index=df.index)
    two = (r.notna() & s.notna()) | (b.notna() & s.notna()) | (r.notna() & b.notna())                # only rows with two recorded times can contradict themselves
    nat = lambda x: None if pd.isna(x) else x.to_pydatetime()
    bad = pd.Series(False, index=df.index)
    if two.any(): bad[two] = [bool(receta.receipt_contradictions(nat(x), nat(y), nat(z))) for x, y, z in zip(s[two], r[two], b[two])]      # the one shared rule (correction 3)
    have = r.notna() & ~bad; out[have & (r <= c)] = PASS; out[have & (r > c)] = BLOCK
    late = ~have & ~bad & s.notna() & (s > c); out[late] = BLOCK                                # certain: the request began after the cut-off
    bnd = ~have & ~bad & ~late & b.notna() & (b <= c)
    if not strict: out[bnd] = PASS; est[bnd] = True
    return out, est                                                                             # contradictory rows stay can't tell (never pass, never block)


def receipt_estimated(df, cutoff):
    """For kind 'receipt' in benchmark mode: True where a row passes only on an ESTIMATED receipt bound (label such results 'estimated availability')."""
    return _receipt(df, _cut(cutoff), strict=False)[1]


def classify(df, cutoff, kind, delays=None, strict=False):
    """One group per row (Series of 'pass' / 'would block' / "can't tell"). cutoff: one time or a Series aligned with df (UTC, aware or naive-as-UTC).
    strict applies to kind 'receipt' only: True = only a recorded receipt passes (operational); False = an estimated receipt bound may pass (benchmark mode, labelled)."""
    c = _cut(cutoff)
    if kind == "receipt": return _receipt(df, c, strict)[0]
    t, exact = known_at(df, kind, delays)
    out = pd.Series(UNKNOWN, index=df.index, dtype=object)
    known = t.notna()
    out[known & (t <= c)] = PASS
    if exact: out[known & (t > c)] = BLOCK
    return out


def profile(name):
    """The keyword arguments (delays, at) of a named gate profile (receta.GATE_PROFILES) for gate_frame / model_day_filter / day_ahead_cutoffs."""
    p = receta.GATE_PROFILES[name]; return dict(delays=p["delays"], at=p["cutoff_local"])


def day_ahead_cutoffs(dates, lead, at=None):
    """Cut-offs for a Series of local target dates ('YYYY-MM-DD') and a lead (number or aligned Series). at=None: receta.cutoff_day_ahead, 08:45 UTC on day D - lead (the original).
    at='HH:MM': that Victorian local clock time on day D - lead (receta.cutoff_local; the UTC instant follows the daylight-saving rules of that date)."""
    if at is not None:
        tz = receta.site().timezone; leads = lead if isinstance(lead, pd.Series) else pd.Series(lead, index=dates.index)
        return pd.Series([pd.Timestamp(receta.cutoff_local(d, int(n), at, tz)) for d, n in zip(dates, leads)], index=dates.index, dtype="datetime64[ns, UTC]")
    t = receta.JOB_EVENING_UTC
    d = pd.to_datetime(dates) - pd.to_timedelta(lead if isinstance(lead, pd.Series) else pd.Series(lead, index=dates.index), unit="D")
    return (d + pd.Timedelta(hours=t.hour, minutes=t.minute)).dt.tz_localize("UTC")


def model_day_filter(df, kind, lead, day_col="date", delays=None, at=None):
    """The walk-forward test side's rule: a model's rows for a day are kept only if EVERY row of that model-day (the flying-window hours) passes the day-ahead
    cut-off for `lead`; otherwise the model is left out for that day. df needs `model`, a local-date column (`day_col`) and what `kind` needs (issue_time_utc, or
    valid_time_utc and lead_days). Returns (keep: boolean Series aligned to df, ok: Series indexed by (date, model) with True where the model-day passes)."""
    g = classify(df, day_ahead_cutoffs(df[day_col], lead, at), kind, delays)
    ok = (g == PASS).groupby([df[day_col], df["model"]]).all()
    keep = pd.Series([bool(ok[(d, m)]) for d, m in zip(df[day_col], df["model"])], index=df.index) if len(df) else pd.Series(dtype=bool)
    return keep, ok


def gate_frame(raw, kind, lead, delays=None, at=None):
    """The test side of the walk-forward: `raw` = hourly rows with `model`, `date` (local), `time_utc` (naive UTC valid hour) and, for kind 'issue', `issue_time_utc`.
    Returns (kept, stats): `kept` = the rows of model-days that fully pass (same row order and columns; a model failing on one hour is left out for that day; a day with
    no model left has no rows), stats = dict(days_before, days_after, models={model: (model-days kept, model-days)})."""
    d = raw.copy(); d["valid_time_utc"] = d["time_utc"].dt.tz_localize("UTC"); d["lead_days"] = lead
    keep, ok = model_day_filter(d, kind, lead, delays=delays, at=at)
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
