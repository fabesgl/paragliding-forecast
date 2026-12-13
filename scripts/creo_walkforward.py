"""Walk-forward test of Creo (report only; nothing here touches the daily job, the rules or the dashboard).
Every week from 2025-12-01: train Creo on the days BEFORE that week only (labels and flights from that week or later are never used), predict each day of the week from the forecast
as it was issued 1 and 2 days ahead, add the week, retrain, move on. The rules are scored on exactly the same forecasts and days.
  Training days: the short-lead archive (Historical Forecast API) features, as in the shadow-mode model (the only archive with all variables since 2022). Test inputs: day-ahead forecasts.
  Part A: Open-Meteo Single Runs API (00 UTC run of the day before / two days before; GFS, ECMWF 0.25, ICON), full variables incl. 850 and 700 hPa winds. The API keeps runs only from about
          April 2026, so Part A covers April 2026 on (run scripts/fetch_single_runs.py first).
  Part B: Previous Runs API (already in data/forecast.sqlite; true 1 and 2 days ahead) for the whole period from 2025-12-01. It has NO 850/700 hPa winds, cloud cover or boundary-layer height,
          so Creo and the rules are both run without them (Creo trained with the same variables blanked; the rules' 850 hPa rule cannot score).
  Days: complete months only (incomplete months skipped), tandems excluded, nobody flew = 0 km. Free-day flag 1 at prediction; a rules no-go (XC % 0) forces Creo to 0; comp weights used.
  Scores: rank correlation with the day's best distance; Creo minus rules with a 95% range from resampling whole days (a day counted at 1 and 2 days ahead is resampled as one).
  TIME GATE (the rule, SPEC.md §1.6 / receta.py): the TEST inputs are time-gated, the training side is not. A model's rows for a day are used only if every flying-window hour of
  that model-day passes the gate (known by 08:45 UTC on day D-N, see timegate.py); otherwise that model is left out for that day, and a day with no model left is dropped.
  Part A (Single Runs, issue time known) is gated. Part B (Previous Runs) has no issue time, so every Part B day is dropped by the gate ("too few days to score"); its ungated
  numbers are still shown, labelled "Inputs not time-gated: a benchmark, not a measure of day-ahead skill." A lead (or part) with fewer than 30 test days gets no number.
ESTIMATED AVAILABILITY: the gate's "known by" times are issue time + an ASSUMED publication delay (no recorded receipt exists for Single Runs data, which were downloaded after the
fact); every gated number is labelled so (receta.ESTIMATED_AVAILABILITY_LABEL).
Options: --embargo-days N   train only on days at least N days before the week (a check on labels that reach the archive late: flights are uploaded days after the day);
         --out NAME         write data/creo/NAME.md instead of walkforward.md;
         --gate PROFILE     the Part A gate profile (receta.GATE_PROFILES: original (default) = receta.PUBLISH_DELAY_H at 08:45 UTC on D-N; sensitivity = the provisional
                            conservative delays at the same cut-off; evening21 = the provisional delays at 21:00 Victorian local on D-N). Part B is unchanged;
         --out-dir DIR      write DIR/report.md, DIR/days_A.csv (Part A test rows) and DIR/gate_A.json into a NEW folder (refused if DIR exists).
Usage: python scripts/creo_walkforward.py [options]      Writes data/creo/walkforward.md"""
import glob, importlib.util, json, sqlite3, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parent.parent
args = sys.argv[1:]                       # read before creo_test is imported (it rewrites sys.argv for the scoreboard script)
spec = importlib.util.spec_from_file_location("creo_test_script", ROOT / "scripts" / "creo_test.py"); CT = importlib.util.module_from_spec(spec); spec.loader.exec_module(CT)
import lightgbm as lgb
from pgforecast import creo, receta, scoreboard as SB, sourcetables as ST, timegate as TG
M = CT.M; R = M.R
opt = lambda n, d: args[args.index(n) + 1] if n in args else d
MIN_DAYS_SCORE = 30          # fewer test days than this: no number (the same threshold as creo_review.py MIN_DAYS_RANGE)
UNGATED = receta.UNGATED_LABEL
START = "2025-12-01"; MIN_TRAIN_DAYS = 300; EMBARGO = int(opt("--embargo-days", "0")); OUTNAME = opt("--out", "walkforward")
GATE = opt("--gate", "original"); OUT_DIR = opt("--out-dir", None)
if GATE not in receta.GATE_PROFILES: sys.exit(f"--gate must be one of {sorted(receta.GATE_PROFILES)}")
COLS = list(dict.fromkeys(M.VARS + CT.EXTRA))
SR_MODELS = receta.MODELS_SINGLE_RUNS
BLANK_B = ["wind_speed_850hPa", "wind_direction_850hPa", "wind_speed_700hPa", "wind_direction_700hPa", "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high", "boundary_layer_height"]   # not in the Previous Runs API


def single_run_frames():
    """{lead: raw table} from the source table src_forecast_single (the 00 UTC run of each day): the run of day R gives lead 1 for R+1 and lead 2 for R+2 (flying-window hours only)."""
    s = ST.forecast_single(SR_MODELS, COLS); s["run"] = pd.to_datetime(s["issue_time_utc"].dt.strftime("%Y-%m-%dT%H:%M")).dt.normalize()
    s["time_utc"] = ST.naive(s); s = s[["issue_time_utc", "run", "model", "time_utc"] + COLS]          # a model whose run is missing for a day has no rows that day
    out = {lead: [] for lead in (1, 2)}
    for _, day in s.groupby("issue_time_utc", sort=True):
        for m in SR_MODELS:
            df = day[day["model"] == m][["issue_time_utc", "model", "time_utc"] + COLS]
            if df.empty: continue
            for lead in (1, 2): out[lead].append(df[df["time_utc"].dt.normalize() == day["run"].iloc[0] + pd.Timedelta(days=lead)])
    return {lead: R.window(pd.concat(parts, ignore_index=True)) for lead, parts in out.items() if parts}


def previous_run_frames():
    out = {}
    for lead in (1, 2):
        raw = ST.legacy(ST.forecast_prev(lead, "mystic_launch", receta.MODELS_DAILY, COLS, since="2025-11-28")); out[lead] = R.window(raw)       # source table src_forecast_prev (raw copy of fc)
    return out


def gate_frames(frames, kind, profile="original"):
    """Apply the time gate to the test inputs: {lead: raw table} -> ({lead: table with only the model-days that fully pass}, {lead: stats}). kind: 'issue' (Single Runs) or 'prev'.
    profile: a receta.GATE_PROFILES name (delays and cut-off). The logic is timegate.gate_frame (tested on made-up rows)."""
    out, stats = {}, {}
    for lead, raw in frames.items(): out[lead], stats[lead] = TG.gate_frame(raw, kind, lead, **TG.profile(profile))
    return out, stats


def test_table(frames, blank, lab):
    """One row per (date, lead): the day-ahead forecast features joined to the labels; only days with both leads, complete months, a known distance."""
    rows = []
    for lead, raw in frames.items():
        f = CT.features_from_raw(raw, blank); f["lead"] = lead; rows.append(f)
    t = pd.concat(rows, ignore_index=True); both = t.groupby("date")["lead"].nunique(); t = t[t["date"].isin(both[both == len(frames)].index)]
    t = t.merge(lab[["date", "flown", "best_km", "month_complete", "free"]], on="date", how="inner")
    t = t[t["month_complete"] & t["best_km"].notna() & t["xc_pct"].notna() & (t["date"] >= START)].copy()
    t["xc_pct"] = t["xc_pct"].round(); t["doy"] = pd.to_datetime(t["date"]).dt.day_of_year; t["free"] = 1; return t.reset_index(drop=True)


def walk(train, test, features):
    """Weekly walk-forward. Returns the test rows with creo (km) and the number of retrainings."""
    if test.empty: return pd.DataFrame(), 0
    test = test.copy(); test["week"] = [creo.week_start(d, START) for d in test["date"]]; out = []; fits = 0
    for wk, te in test.groupby("week"):
        cutoff = (pd.Timestamp(wk) - pd.Timedelta(days=EMBARGO)).strftime("%Y-%m-%d"); tr = train[train["date"] < cutoff]
        assert tr.empty or tr["date"].max() < wk and not set(tr["date"]) & set(te["date"]), "training days must all be before the week"
        if len(tr) < MIN_TRAIN_DAYS: continue
        model = lgb.train(CT.PARAMS, lgb.Dataset(tr[features], tr["y"], weight=tr["distance_weight"]), num_boost_round=CT.ROUNDS); fits += 1
        te = te.copy(); te["creo_raw"] = np.clip(np.expm1(model.predict(te[features])), 0, None); te["creo"] = creo.hard_limit(te["creo_raw"], te["xc_pct"]); out.append(te)
    return (pd.concat(out, ignore_index=True) if out else pd.DataFrame()), fits


def row(name, g, min_days=0):
    if g["date"].nunique() < min_days: return dict(group=name, days=g["date"].nunique(), rows=len(g), rules=np.nan, creo=np.nan, difference=np.nan, range_95="too few days to score")
    d, lo, hi = creo.cluster_bootstrap_diff(g["date"], g["best_km"], g["creo"], g["xc_pct"])
    return dict(group=name, days=g["date"].nunique(), rows=len(g), rules=creo.spearman_fast(g["xc_pct"], g["best_km"]), creo=creo.spearman_fast(g["creo"], g["best_km"]), difference=d, range_95=f"{lo:+.3f} to {hi:+.3f}")


def tables(res):
    fm = {"rules": lambda v: f"{v:+.3f}", "creo": lambda v: f"{v:+.3f}", "difference": lambda v: f"{v:+.3f}"}
    lead = pd.DataFrame([row(f"{l} day{'s' if l > 1 else ''} ahead", g, MIN_DAYS_SCORE) for l, g in sorted(res.groupby("lead"))] + [row("1 and 2 days ahead together", res, MIN_DAYS_SCORE)])
    mon = pd.DataFrame([row(m, g) for m, g in sorted(res.groupby(res["date"].str[:7]))] + [row("all months", res)])
    return SB.md_table(lead, fm), SB.md_table(mon, fm)


def gate_text(stats):
    """The gate's effect on the test inputs, per lead: days with forecasts before and after, and the model-days kept per model."""
    out = ["Time gate on the test inputs (days with forecasts in the window; model-days that pass the gate / all model-days):"]
    for lead, st in sorted(stats.items()):
        out.append(f"- lead {lead}: {st['days_before']} days before, {st['days_after']} after; " + ", ".join(f"{m} {k}/{n}" for m, (k, n) in st["models"].items()))
    return "\n".join(out)


def main():
    lab, _, _ = M.labels(); lab["free"] = [int(R.is_free_day(d)) for d in lab["date"]]
    if OUT_DIR: Path(OUT_DIR).mkdir(parents=True, exist_ok=False)                             # a NEW folder: never overwrite a saved benchmark
    L = [receta.ESTIMATED_AVAILABILITY_LABEL + (" " + receta.SENSITIVITY_LABEL if GATE != "original" else ""), "", "# Creo walk-forward test (report only)", "", f"Made {pd.Timestamp.now():%Y-%m-%d}. See the docstring of `scripts/creo_walkforward.py`. Every week from {START}: train on the days before the week, predict that week from forecasts issued 1 and 2 days ahead, retrain.",
         "Training uses the short-lead archive's features (the same recipe as the shadow-mode model); only the test inputs are day-ahead forecasts. Rank correlation with the day's best distance; difference = Creo minus rules; the 95% range resamples whole days.",
         f"**Time gate on the test inputs** (rule: rows the gate marks \"can't tell\" or \"would block\" may be used for training and for benchmarks labelled as such, never as test inputs for a number that claims day-ahead skill): a model's rows for a day are used only if every flying-window hour passes (Part A gate profile `{GATE}`: {receta.gate_profile_text(GATE)}); a day with no model left is dropped. The training side is not gated. A part or lead with fewer than {MIN_DAYS_SCORE} test days gets no number.", ""]
    parts = []
    sr = single_run_frames()
    if sr:
        sr_g, st_a = gate_frames(sr, "issue", GATE)
        train = CT.dataset()[0]; feats = CT.FEATURES; test = test_table(sr_g, (), lab); res, fits = walk(train, test, feats)
        parts.append(("A. Single Runs API (full variables), from April 2026. Test inputs time-gated (the headline)", res, fits, train, gate_text(st_a) + "\n\nGFS, ECMWF 0.25, ICON; all variables incl. 850 and 700 hPa winds, cloud cover, CAPE; boundary-layer height only from GFS (filled into ECMWF and ICON as the dashboard does).", "No scorable days yet (no complete month with downloaded forecasts)."))
    pr = previous_run_frames(); train_b = CT.dataset(CT.features_from_raw(CT.load_hist_raw(), BLANK_B))[0]
    feats_b = [c for c in CT.FEATURES if train_b[c].notna().any()]
    note_b = "GFS, ECMWF 0.25, ICON. NO 850/700 hPa winds, cloud cover or boundary-layer height: Creo is trained without them and the rules cannot score their 850 hPa wind rule, so BOTH are weaker than in Part A."
    pr_g, st_b = gate_frames(pr, "prev")                                                       # Part B: always the original profile (no issue time; delays cannot make it pass)                                                       # no issue time on these rows: the gate can only vouch for the first hours of a day, never all six
    test_g = test_table(pr_g, BLANK_B, lab) if all(len(f) for f in pr_g.values()) else pd.DataFrame(); res_g, fits_g = walk(train_b, test_g, feats_b)
    parts.append(("B. Previous Runs API (reduced variables), from December 2025. Test inputs time-gated", res_g, fits_g, train_b, gate_text(st_b) + "\n\n" + note_b,
                  "No test days left after the gate: too few days to score. (Previous Runs rows carry no run time, so Open-Meteo's \"predicted N x 24 hours before valid time\" only bounds when a row was known, and the gate cannot vouch for all six window hours.)"))
    test_b = test_table(pr, BLANK_B, lab); res_b, fits_b = walk(train_b, test_b, feats_b)
    parts.append(("B (benchmark). Previous Runs API, the same test WITHOUT the time gate", res_b, fits_b, train_b, f"**{UNGATED}**\n\n" + note_b, "No scorable days yet."))
    for name, res, fits, train, note, empty_msg in parts:
        if res.empty: L += [f"## {name}", "", note, "", empty_msg, ""]; continue
        ok = res["date"].nunique(); L += [f"## {name}", "", note, "", f"{ok} days tested ({res['date'].min()} to {res['date'].max()}), {len(res)} predictions, {fits} weekly retrainings (training pool {train[train['date'] < res['date'].min()].shape[0]} days at the start, growing each week). Incomplete months skipped: {', '.join(sorted(set(M.labels()[0].query('not month_complete')['date'].str[:7]) & set(pd.date_range(START if name.startswith('B') else '2026-04-01', res['date'].max()).strftime('%Y-%m')))) or 'none'}.", ""]
        a, b = tables(res); L += ["### By forecast lead (the same days at 1 and 2 days ahead)", "", a, "", "### By month (both leads together)", "", b, ""]
    if len(parts) == 3 and not parts[0][1].empty and not parts[2][1].empty:
        both = parts[2][1][parts[2][1]["date"] >= parts[0][1]["date"].min()]; a = parts[0][1]
        L += ["## What the missing variables cost (same months, Part A vs the Part B benchmark)", "", f"{UNGATED} (the B row; the A row is time-gated)", "", SB.md_table(pd.DataFrame([dict(version="A: full variables, time-gated", **{k: v for k, v in row("", a).items() if k in ("days", "rules", "creo", "difference", "range_95")}),
              dict(version="B: reduced variables (benchmark, not time-gated)", **{k: v for k, v in row("", both[both["date"].isin(a["date"].unique())]).items() if k in ("days", "rules", "creo", "difference", "range_95")})]),
              {"rules": lambda v: f"{v:+.3f}", "creo": lambda v: f"{v:+.3f}", "difference": lambda v: f"{v:+.3f}"}), ""]
    if OUT_DIR:
        out = Path(OUT_DIR); (out / "report.md").write_text("\n".join(L))
        a = parts[0][1] if parts and parts[0][0].startswith("A.") else pd.DataFrame()
        (a[["date", "lead", "best_km", "xc_pct", "creo"]] if len(a) else pd.DataFrame(columns=["date", "lead", "best_km", "xc_pct", "creo"])).to_csv(out / "days_A.csv", index=False)
        (out / "gate_A.json").write_text(json.dumps(dict(profile=GATE, text=receta.gate_profile_text(GATE), stats={str(k): v for k, v in (st_a if sr else {}).items()}), indent=1))
        print("\n".join(L)); print(f"\nWritten: {out}"); return
    (CT.OUT / f"{OUTNAME}.md").write_text("\n".join(L)); print("\n".join(L)); print(f"\nWritten: {CT.OUT / (OUTNAME + '.md')}")


if __name__ == "__main__": main()
