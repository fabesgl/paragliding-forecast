"""Time gate report (REPORT MODE: nothing is blocked, no data or result changes). For each use, the rows it reads from the source tables are put in
one group each: pass (known before the use's cut-off) / would block (known after it) / can't tell, with date ranges and the suspected leaks
(SPEC.md §5.2) each count bears on. Cut-offs and publish delays come from Receta (src/pgforecast/receta.py), the grouping from src/pgforecast/timegate.py.
Usage: python scripts/time_gate_report.py        Writes data/receta/time_gate_report.md (local). Needs data/source_tables.sqlite (scripts/build_source_tables.py)."""
import datetime as dt, sys
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import receta, sourcetables as ST, timegate as TG

R = receta.site("bright"); FIRST = receta.LABEL_START; LAUNCH_ID = "mystic"; POINT = "mystic_launch"
OUT = ROOT / "data" / "receta"
WF_START = "2025-12-01"                    # creo_walkforward.py START (Creo setting, read here for the report only)
BARRA_VARS = ["uas", "vas", "wsgs", "ua850", "va850", "ua700", "va700", "tas", "hurs", "zmla", "CAPE", "rsds", "pr"]     # the scoreboard's B variables
rows = []                                  # (use, source, side, summary, leaks, note)


def add(use, source, side, groups, dates, leaks, note=""):
    rows.append((use, source, side, TG.summary(groups.reset_index(drop=True), dates.reset_index(drop=True)), leaks, note))


def add_counts(use, source, side, counts, leaks, note=""):
    rows.append((use, source, side, counts, leaks, note))


def windowed(df):
    df = df.copy(); df["time_utc"] = ST.naive(df); return R.window(df)


def barra_hours(box="bright_area", variables=BARRA_VARS, since=FIRST):
    """One row per BARRA-C2 variable-hour from the index (files are not opened): valid_time_utc, variable, local date of the hour the mean ends (as the scoreboard labels it)."""
    idx = ST.barra_index(box=box); idx = idx[idx["variable"].isin(variables)]; parts, uneven = [], 0
    for r in idx.itertuples():
        a, b = pd.Timestamp(r.valid_time_utc), pd.Timestamp(r.valid_time_end_utc)
        t = pd.date_range(a, b, periods=r.n_times) if r.n_times > 1 else pd.DatetimeIndex([a])
        if r.n_times > 1 and (t[1] - t[0]) != pd.Timedelta(hours=1): uneven += 1; continue
        parts.append(pd.DataFrame({"valid_time_utc": t, "variable": r.variable}))
    d = pd.concat(parts, ignore_index=True); d["valid_time_utc"] = TG._utc(d["valid_time_utc"])
    end = d["valid_time_utc"] + pd.to_timedelta((d["valid_time_utc"].dt.minute == 30).astype(int) * 30, unit="min")
    d["time_utc"] = end.dt.tz_localize(None); d = R.window(d); return d[d["date"] >= since], uneven


def flights():
    x = ST.read_frame(["src_flight_xcontest"], "SELECT date, valid_time_utc FROM src_flight_xcontest WHERE site=? AND date>=?", (LAUNCH_ID, FIRST))
    g = ST.read_frame(["src_flight_igc"], "SELECT date, valid_time_utc FROM src_flight_igc WHERE launch_site=? AND date>=?", (LAUNCH_ID, FIRST)) if ST.igc_exists() else pd.DataFrame(columns=["date", "valid_time_utc"])
    return x, g


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print("loading source tables ...", flush=True)
    hist = windowed(ST.forecast_hist(POINT, receta.MODELS_DAILY, ["wind_speed_10m"], since=FIRST))
    prev = {n: windowed(ST.forecast_prev(n, POINT, receta.MODELS_DAILY, ["wind_speed_10m"], since=FIRST)).assign(lead_days=n) for n in (1, 2)}
    bh, uneven = barra_hours(); xf, gf = flights()
    status, _ = ST.xcontest_status(LAUNCH_ID); n_status = sum(1 for d in status if d >= FIRST and status[d] != "unknown")
    hist_g = TG.classify(hist, TG.day_ahead_cutoffs(hist["date"], 1), "none")
    barra_g = TG.classify(bh, TG.day_ahead_cutoffs(bh["date"], 1), "barra")

    # scoreboard (hist) and rule_tests read the same rows
    for use in ("scoreboard (hist)", "rule_tests"):
        add(use, "src_forecast_hist (Mystic, 4 models, window)", "input", hist_g, hist["date"], "L1")
        add(use, "BARRA-C2 (B score, 13 variables, window)", "input", barra_g, bh["date"], "L9", "B is 'the rules on the weather that happened': after the cut-off by design")
        add_counts(use, "flights + XContest day status", "truth (not gated)", None, "L5", f"{len(xf) + len(gf)} flight rows, {n_status} day-status labels")
    for n, p in prev.items():
        add(f"scoreboard (prev d{n})", f"src_forecast_prev lead {n}", "input", TG.classify(p, TG.day_ahead_cutoffs(p["date"], n), "prev"), p["date"], "L1")

    # Creo training: creo_test (leave-one-year-out). Inputs: day-ahead cut-off; labels: the start of the test year (a fold trains on every other year).
    years = sorted({int(d[:4]) for d in hist["date"]})
    add("Creo training: creo_test (LOYO)", "src_forecast_hist", "input", hist_g, hist["date"], "L1")
    for name, f in (("src_flight_xcontest", xf), ("src_flight_igc", gf)):
        gs, ds = [], []
        for y in years:
            tr = f[f["date"].str[:4].astype(int) != y]
            gs.append(TG.classify(tr, receta.cutoff_year_start(y, R.timezone), "event")); ds.append(tr["date"])
        add("Creo training: creo_test (LOYO)", f"{name} (training folds, {len(years)} years)", "label", pd.concat(gs), pd.concat(ds), "L2", "one row per (fold, flight)")
    add_counts("Creo training: creo_test (LOYO)", "XContest day status ('nobody flew' days)", "label", {TG.UNKNOWN: (n_status, min((d for d in status if d >= FIRST), default=None), max(status, default=None))}, "L5", "no time stamp: built from monthly totals read later")

    # creo_train: labels cut-off = the training run itself
    now = pd.Timestamp(dt.datetime.now(dt.timezone.utc))
    add("Creo training: creo_train", "src_forecast_hist", "input", hist_g, hist["date"], "L1, L10")
    for name, f in (("src_flight_xcontest", xf), ("src_flight_igc", gf)):
        add("Creo training: creo_train", name, "label", TG.classify(f, now, "event"), f["date"], "L10")

    # walk-forward, train side: week W trains on days before W, cut-off = the day-ahead forecast for W's first day
    last = max(status) if status else WF_START
    weeks = [d.strftime("%Y-%m-%d") for d in pd.date_range(WF_START, last, freq="7D")]
    hd = hist["date"].sort_values().to_numpy(); n_tr = sum(int((hd < w).sum()) for w in weeks)
    add_counts("Creo walk-forward: train side", f"src_forecast_hist ({len(weeks)} weeks)", "input", {TG.UNKNOWN: (n_tr, hist["date"].min(), weeks[-1])}, "L1", "one row per (week, row)")
    for name, f in (("src_flight_xcontest", xf), ("src_flight_igc", gf)):
        gs, ds = [], []
        for w in weeks:
            tr = f[f["date"] < w]
            if len(tr): gs.append(TG.classify(tr, receta.cutoff_day_ahead(w, 1), "event")); ds.append(tr["date"])
        if gs: add("Creo walk-forward: train side", f"{name} ({len(weeks)} weeks)", "label", pd.concat(gs), pd.concat(ds), "L6", "one row per (week, flight)")

    # walk-forward, test side: Part A Single Runs (00 UTC run of day R -> lead 1 for R+1, lead 2 for R+2), Part B Previous Runs
    s = ST.forecast_single(receta.MODELS_SINGLE_RUNS, ["wind_speed_10m"]); run_day = s["issue_time_utc"].dt.tz_convert("UTC").dt.normalize()
    for n in (1, 2):
        a = s[s["valid_time_utc"].dt.tz_convert("UTC").dt.normalize() == run_day + pd.Timedelta(days=n)]; a = windowed(a); a = a[a["date"] >= WF_START]
        g = TG.classify(a, TG.day_ahead_cutoffs(a["date"], n), "issue")
        add("Creo walk-forward: test side", f"A: src_forecast_single lead {n}", "input", g, a["date"], "L1")
        for m in receta.MODELS_SINGLE_RUNS:
            k = a["model"] == m
            if (g[k] == TG.BLOCK).any(): add("Creo walk-forward: test side", f"  of which {m}", "input", g[k], a.loc[k, "date"], "L1",
                                             f"00 UTC run + {receta.PUBLISH_DELAY_H.get(m)} h delay vs the {receta.JOB_EVENING_UTC:%H:%M} UTC cut-off" if m in receta.PUBLISH_DELAY_H else "")
    for n, p in prev.items():
        b = p[p["date"] >= WF_START]
        add("Creo walk-forward: test side", f"B: src_forecast_prev lead {n}", "input", TG.classify(b, TG.day_ahead_cutoffs(b["date"], n), "prev"), b["date"], "L1")

    # forecast_error: every point, hist (as lead 1) and prev at its lead; BARRA-C2 is the truth side
    fa = ST.forecast_all(["wind_speed_10m"]); fa = windowed(fa)
    for src, kind in (("hist", "none"), ("prev", "prev")):
        d = fa[fa["source"] == src]; lead = d["lead_days"].where(d["lead_days"] > 0, 1)
        add("forecast_error", f"src_forecast_{src} (7 points)", "input", TG.classify(d, TG.day_ahead_cutoffs(d["date"], lead), kind), d["date"], "L1")
    idx = ST.barra_index(); add_counts("forecast_error", "BARRA-C2 (all boxes, index)", "truth (not gated)", None, "L9", f"{int(idx['n_times'].sum()):,} variable-hours in {len(idx)} files")

    write(uneven)


def cell(c):
    n, a, b = c
    return f"{n:,}" + (f" ({a} → {b})" if n else "")


def write(uneven):
    L = ["# Time gate report (report mode: nothing blocked)", "",
         f"Made {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC by `scripts/time_gate_report.py`. Definitions: `src/pgforecast/receta.py` (cut-offs, publish delays) and `src/pgforecast/timegate.py` (groups).", "",
         f"- **Cut-off** for a day-ahead forecast of local day D at lead N: **{receta.JOB_EVENING_UTC:%H:%M} UTC on day D−N** (the evening job as scheduled in `daily.yml`; 19:45 AEDT / 18:45 AEST).",
         f"- **Publish delay** (issue time + this = known): " + ", ".join(f"{m} {h} h" for m, h in receta.PUBLISH_DELAY_H.items()) + "; ACCESS-G none (can't tell).",
         "- **prev rows**: pass only if valid − N×24 h + delay ≤ cut-off (Open-Meteo: \"the value predicted N×24 hours before valid time\"); otherwise can't tell.",
         "- **hist rows**: no issue time → can't tell. **Flights**: take-off time. **BARRA-C2**: end of the hourly mean. Truth sides (used only to score) are counted but not gated.",
         "- Rows = hourly rows inside the flying window (11:00–16:00 local) for the forecast and BARRA sources, as the scripts read them.", ""]
    if uneven: L += [f"Note: {uneven} BARRA index files were not hourly-even and are left out of the BARRA counts.", ""]
    L += ["| Use | Source | Side | Pass | Would block | Can't tell | Leaks | Note |", "|---|---|---|---|---|---|---|---|"]
    for use, src, side, s, leaks, note in rows:
        if s is None: L.append(f"| {use} | {src} | {side} | - | - | - | {leaks} | {note} |"); continue
        g = lambda k: cell(s[k]) if k in s else "0"
        L.append(f"| {use} | {src} | {side} | {g(TG.PASS)} | {g(TG.BLOCK)} | {g(TG.UNKNOWN)} | {leaks} | {note} |")
    L += ["", f"Note on the Single Runs rows: with ECMWF at {receta.PUBLISH_DELAY_H['ecmwf_ifs025']} h, a 00 UTC run is known at 08:30 UTC, 15 min before the 08:45 UTC cut-off, so every Single Runs row passes (GFS {receta.PUBLISH_DELAY_H['gfs_seamless']} h and ICON {receta.PUBLISH_DELAY_H['icon_seamless']} h pass with more room). "
          "The ECMWF delays logged in `model_runs/log.csv` were 7.07–8.20 h (30 entries, 11 distinct runs); a logged delay above the Receta value fails `tests/test_receta.py`.", "",
          "Finding (not fixed here): the scheduled runs fire 5–10 h after the 08:45 / 20:45 UTC times in `daily.yml` (`gh run list --event schedule`: 01:40–03:17 and 17:10–18:50 UTC, 2026-11-25 → 11-29). A late run can only know more than the scheduled one, never less, so the cut-off uses the scheduled time.", ""]
    (OUT / "time_gate_report.md").write_text("\n".join(L) + "\n"); print("\n".join(L)); print(f"Written: {OUT / 'time_gate_report.md'}")


if __name__ == "__main__": main()
