# PLANS.md — what each part of the system does and how far along it is

Plain English, for Fabian and anyone following the build. Each part carries its own dates. Technical detail: `SPEC.md`; key numbers: `BASELINE.md`; decisions and history: `DECISIONS.md`; progress: `MILESTONES.md`; open work: `TODO.md`.

The parts follow the system map: **raw data → source tables → Receta → Correction → Rules → Pattern hunter → Creo → Dashboard → Check.**

Status words: **Built** (works and is in use), **Partly built** (some of it works, some is missing), **Not built yet**.

| Part | Status |
|---|---|
| 1. Raw data | Partly built |
| 2. Source tables (time-stamped) | **Partly built** (the tables exist since 2026-11-29; the time gate is built; it is ON for the walk-forward test and report-only everywhere else) |
| 3. Receta | **Built** (2026-11-29: flying window, heights, time zone, models, calendar and labels; weather types not yet) |
| 4. Correction | Built, but switched off for now |
| 5. Rules | Built |
| 6. Pattern hunter | **PLANNED, NOT BUILT** |
| 7. Creo | Beta, **paused** since 2026-12-01 (v3.1 live; retrain pending) |
| 8. Dashboard | Built; **suspended** since 2026-12-06 (notice page only) |
| 9. Check | Partly built |

**Since 2026-12-06 (backend-first; approved and deployed):** operational forecasting is suspended. The daily job only collects: the raw forecast archive (all models, variables and points), the model run log, the BOM and Mystic stations and the gap check. It stops updating corrections, the weighting review, the valley-wind check, the XC and acro scores, Creo, the prediction log and the forecast page; the page says "Forecasting is temporarily suspended" and shows no scores. One setting turns forecasting back on (`operating_mode: forecasting` in `sites/bright.yaml`, or the GitHub variable `OPERATING_MODE`); the forecasting code is untouched. Deployment evidence: DECISIONS 2026-12-06; scheduled runs in this mode have succeeded since 2026-12-06. Next priority: the data foundation (TODO 25). Agreed but NOT built: acro northerly and westerly wind aloft from the 900, 850 and 800 hPa levels with no height cutoff, shared seasonal XC and acro windows (XC validation outstanding), safety limits unchanged, common models for XC and acro (GFS and ICON as the base, ECMWF still collected; ECMWF through Open-Meteo has no 900 or 800 hPa wind), and recent atmospheric learning from direct NOAA GFS analysis and surface-flux products with GDAS as comparison (research findings locally tested and reported, not independently reproduced; no new collection without separate approval).

**Data foundation (design approved 2026-12-06; detail in `design/data_foundation.md`).** A read-only audit of the forecast collection found that the model run recorded with each archive file is the run Open-Meteo's metadata reported, not a confirmed issue time, and in some files future values changed while the label did not (ICON 2026-11-30 to 2026-12-02; GFS surface variables), explanations of which are inferences not yet confirmed; that the archive converts local time strings in a way that will stop every archive reader at the first daylight-saving change (about 2027-03-29), though nothing stored is mis-timed yet; that models are joined by array position; and that a nearly empty response counts as a success. Approved: keep each model's original response and metadata, use UTC for new collection, align by UTC time and point (never position), classify collection as complete/partial/failed against what each provider should supply, record the five times (issue, reported availability, request start, response end, archive) plus the valid time separately, add schema versioning, and make the archive atomic, checksummed and recoverable. A response that arrived before a prediction cutoff shows the data was available by then, but that is not the same as a confirmed forecast lead time. Status: the five collection-integrity stages (TODO 25) were closed and committed between 2026-12-06 and 2026-12-11, and the historical integrity sequence (TODO 34, 35, 42-48) was closed on 2026-12-12 and 2026-12-13 as local Git checkpoints; nothing is deployed, old archives are unchanged and existing collection stays as it is until Fabian separately approves deployment (TODO 40). Before forecasting is reactivated: TODO 37-41, including the operational daylight-saving fix before about 2027-03-29 and receipt-based time-gate integration (`design/data_foundation.md` A8). GFS research and this development progress independently. Also approved as research only (collection of 19 historical + 17 recent days done; scientific comparison outstanding, `design/data_foundation.md` D5): direct NOAA GFS as a candidate reference dataset from 2022-01-01 (area 20-50 S, 110-160 E, all four cycles, packed NetCDF with full metadata, accuracy before storage savings), starting with a 19 + 10 day comparison; no bulk collection, and ERA5 stays as it is. The approved GFS variable list (18 surface entries; u, v, temperature, relative humidity and geopotential height at 900/850/800/700 hPa) is recorded in the design doc; exact product-field definitions and historical completeness remain to be verified. The five historical weather preparation investigations (dataset inventory, ERA5 stall, storage reduction, representative samples, additional data requirements) were closed by Fabian on 2026-12-12: existing data are enough to begin the common historical data integrity standard and no additional download is needed before development (`design/data_foundation.md` D, the detailed record; DECISIONS 2026-12-12).

**Local systemd replacement for the collection (TODO 40, 2026-12-14).** The collection, its integrity records, monitoring and source-table updates were built to run as local systemd units from a pinned release and verified live on the laptop: one forecast run, one observation run, the builder reading history plus new collection (history unchanged), failure and interruption drills and one full regression (`design/data_foundation.md` K, `SPEC.md` §2.1c). The units are installed but **not enabled**; GitHub keeps collecting; permanent activation, the Mystic overlap, the backup destination and the server migration wait for Fabian's decisions; forecasting stays suspended. **Server migration (2026-12-18):** the repository now lives on the home server (migration F0–F6 accepted, DECISIONS 2026-12-18); server collection is being prepared (F8) and is not active; GitHub collection and the laptop's Mystic timer continue.

Parts marked **PLANNED, NOT BUILT** do not exist in the code. Their definitions below are the agreed plan; `SPEC.md` describes only what exists today.

---

## Development documentation workflow (2026-12-02)

See CLAUDE.md, Documentation management, Documentation checkpoints (agreed 2026-12-02; DECISIONS 2026-12-02).

## Current development priority (2026-12-02)

**Research alternative atmospheric and forecast sources first (TODO 25; refined scope approved 2026-12-02).** Separate historical/near-real-time atmospheric analysis (learning, pattern discovery, refitting, validation) from operational forecasts (future weather, rules, Creo, dashboard). Historical data delivery latency is not the same as forecast run latency; improving one does not prove improvement in the other.

Prefer government/scientific organisations and established major commercial providers with stable long-term access; prefer approximately 10 km native grid spacing or finer where the scientific performance warrants it. Resolution is a preference, not a hard acceptance threshold; test terrain representation, effective resolution and actual weather/forecast skill. Also compare variable/level completeness, temporal resolution, geographical and historical coverage, publication/availability and revision times, download/incremental access performance, consistency, licensing/commercial rights, API limits, storage, compute and maintenance.

Investigation sequence: (1) cloud-optimised ERA5 distribution, checking product/version equivalence and update lag rather than assuming it is a different scientific source; (2) GDAS product/archive coverage, variables, historical system changes and actual publication times; (3) design a small matched comparison over the same periods and areas, using independent observations where possible; (4) assess downstream learning and unseen day-ahead predictive skill with only information available at each historical cutoff, preserving existing benchmarks; (5) assess independently supplied primary/backup feasibility and cost, compatibility, recovery and scientific validation before any failover; (6) separately investigate operational forecast providers and their run availability/historical archives. ERA5 may eventually be primary or backup; neither role nor a second complete local database is approved yet. Same-dataset mirrors provide distribution redundancy, not independent scientific evidence.

**Stage 2 research criteria (approved 2026-12-03):** the seven criteria and the requirements-audit findings (what the live rules use, the thermal formula's fixed fractions, candidate variables, the missing-data observations behind TODO 28) are recorded in DECISIONS.md under 2026-12-03, items 1-7 and the two notes after them; they supersede the provisional screen of the 2026-12-02 checkpoint (DECISIONS 2026-12-02). The immediate step is TODO 25, Stage 2 source research. [2026-12-16: the Stage 2 and Stage 6 research has been delivered and consolidated (`design/data_foundation.md` M). Remaining work is classified in M7; the next part needing no download is completing the Stage 2 matrix to this specification, with source confirmation and costs.] [2026-12-16 (later): matrix completed and its classes approved (`design/data_foundation.md` N, D1 in N10).]

Research only; no new downloads, source replacement, architecture/validation methodology changes or failover implementation until the evidence is reviewed and Fabian explicitly approves. Existing ERA5 collection and protected processes remain untouched.

Forecast availability: the GFS delay investigation (DECISIONS 2026-12-02) contradicts the 7 h assumption, ECMWF's 00 UTC run was missing at 08:46 UTC on 2 December and ICON has returned stale runs; historical time-gated scores rest on estimated availability, not proof of actual publication. **M4 Batch C, approved and implemented locally (2026-12-14; DECISIONS 2026-12-14; NOT deployed; TODO 25, 26, 38 and 39 stay open):**
- Sources: the existing providers stay. BARRA-C2 stays. NOAA GFS 0.25° is a complementary reference source, not a replacement or an approved learning input (comparison closed out 2026-12-16, `design/data_foundation.md` L; D3 2026-12-16: learning use needs evidence and separate approval). Provider validation stays open; no download or source change. Bulk collection of NOAA GFS 0.25° from 2022-01-01 was approved by Fabian and started on the server on 2026-12-23, and from the same day it also follows every new daily release, new releases first (DECISIONS 2026-12-23; `design/data_foundation.md` B1); it does not change this status: no learning or operational use without validation.
- Schedule: 06:00 morning forecast, 09:00 refresh, 18:00 next-day forecast, 21:00 refresh (Victorian local); the headline day-ahead benchmark is at 21:00 on the day before. It is implemented and tested in `release.py` only, on received data: a refresh happens only when a model has new eligible data, and a changed run label alone is not new data. The daily job's schedule, sources, cut-offs and `PUBLISH_DELAY_H` are unchanged.
- Gating: receipt-based gating with bounded historical receipt; coverage checked before selection; same-day data never qualify.
- Run labels: labels are kept apart from run identity; changes under an unchanged label are detected by fingerprints; stale metadata is flagged.
- Benchmarks: the gated benchmarks were rerun under provisional conservative delays (GFS 8.5 h, ECMWF 9 h, ICON 10.5 h) and at the 21:00 cut-off. Results are in BASELINE.md. The Creo gain and the v5 and window FAILs hold; "v4 worse than v3" does not.
- Still open: provider validation (TODO 25; documentation research done 2026-12-16, `design/data_foundation.md` N; decisions D1-D4 taken 2026-12-16, N9-N10; Tests 4 and 9 done and Test 7 method specified 2026-12-16, N11; Tests 2, 3, 5 and Test 7 runs open; no further GDAS work, D3); actual availability evidence and operational delays (TODO 26); receipt-gated benchmarks need receipts collected after deployment (TODO 38); confirmed run identity (TODO 39). The uniform 9 h delay was not adopted. TODO 15 part 1 is complete; its remaining parts are on hold. ERA5: TODO 24.

## 1. Raw data — Partly built

**What it does.** Collects everything the system learns from, exactly as the source gave it, and never edits it.

**What exists now**
- **Forecasts, past:** about 2.7 million hourly rows in a local database, from 2017 for ECMWF (the European model) and from 2021–2024 for the others. Two kinds: "short lead" (what the model said a few hours before; looks good but is a bit too good) and "1 and 2 days ahead" (the honest kind, but fewer variables). Up to 2026-11-23.
- **Forecasts, live:** since 2026-11-25 the daily job saves every raw forecast it fetches (76 files up to 2026-12-06T0655Z). This is the honest record Creo will learn from later. Known limits (audit 2026-12-06): its model-run labels are what Open-Meteo's metadata reported, not confirmed issue times, and some files contradict them; see `design/data_foundation.md` A1 and A3.
- **Creo input guard (2026-11-29):** the daily prediction now stops with a clear error if the model wants a feature the input lacks (a renamed column), and the job skips Creo for that day instead of feeding it blank.
- **Flights:** 4,734 Mystic flights from saved XContest pages (2022 to Nov 2026; six months are incomplete) and 1,140 flights from pilots' tracks (two pilots). Chat messages gave 447 weak labels.
- **Weather "truth":** BARRA-C2 (BOM's 4.4 km re-analysis, 2008 to July 2026) is downloaded. The original ERA5 collection (`fetch_era5.py`, 3-hourly, intended 2008-01 onward: single levels msl and tcwv, then pressure levels z, u, v, t at 500/700/850 hPa) was started 2026-11-28 and stopped; actual local coverage is 22 single-level months (2008-01 to 2009-10) and no pressure-level files (`design/data_foundation.md` D1). A second ERA5 download (started 2026-12-02, `fetch_era5_recent.py`; stopped at the 2026-12-02 laptop shutdown and not restarted, only 1-25 November 2026 surface data saved; both ERA5 downloads stay stopped and bulk ERA5 is deferred until the dedicated server, `design/data_foundation.md` D2; recovery work for the recent downloader was implemented, applied to the server repository and tested 2026-12-22 with two tiny real CDS requests, `design/data_foundation.md` O, and the bulk download awaits Fabian's final approval) gets 2022 to now **hourly with everything the rule refit needs** (surface temperature and dew point, 10 m wind, boundary-layer height, sunshine, rain, CAPE, cloud, and wind/temperature at 900–700 hPa), newest months first; about 42 GB. Only one CDS request at a time is allowed. Not loaded into the source tables yet.
- **Observations:** BOM station readings, saved every run since 2026-11-22. The Mystic weather station (FreeFlightWx) is saved daily since 2026-10-27.
- **Missing:** older XContest years (2020, 2021 folders are empty); any weather station at Mystic itself in the BOM feed; nothing yet for other sites.

**Reads:** Open-Meteo, BOM, NCI (BARRA-C2), Copernicus (ERA5), FreeFlightWx, your saved XContest pages, pilots' track files, chat exports.
**Writes:** the local `data/` folder (not on GitHub) and, from the daily job, `forecast_archive/` and `observations/` (on GitHub).

---

## 2. Source tables (time-stamped) — Partly built

**Definition.** One raw table per data source: forecasts, ERA5, BARRA, stations, flights. Every row is stamped with when it happened. Forecast rows carry two stamps: **made-time** (when the forecast was issued) and **valid-time** (the moment it is about).

**Time gate (part of the plan).** Each script only sees rows stamped before the time it is predicting for. For a forecast made at time T, a script may read rows with made-time and event time before T and nothing later. This is what removes the leaks listed in `SPEC.md` section 5.2.

**What exists now (built 2026-11-29).** One local file, `data/source_tables.sqlite`, with a copy of each raw source and a time stamp on every row: forecasts (past short-lead, past 1 and 2 days ahead, the live archive, Single Runs), BOM station readings, the Mystic station, XContest flights, pilots' flights and thermals, and an index of the BARRA-C2 files (the weather files themselves stay where they are). Every row says when it happened; a forecast row also says which model run it came from **where the source tells us**. It does not for the 2.67 million past forecast rows (they come from services that don't name the run), only partly for the live archive (never for the hours before a run started), and fully for Single Runs. Nothing is guessed. The scoreboard, the Creo tests and the forecast-error scripts now read through one shared loader, which refuses to give old data if a source has changed since the tables were built (run `scripts/build_source_tables.py` to catch up). No result changed.

**Time gate, built in report mode (2026-11-29).** For each use (scoreboard, rule tests, Creo training, the walk-forward test, forecast error) a report lists which rows it reads would pass, would be blocked or can't be told (`data/receta/time_gate_report.md`, made by `scripts/time_gate_report.py`). Nothing is blocked yet and no result changed. A forecast counts as known at its run time plus the model's publishing delay (ECMWF 8.5 h, GFS 7 h, ICON 5 h); the cut-off for a forecast of day D made N days ahead is 08:45 UTC on day D−N, when the evening job is scheduled. What it found: the past short-lead forecasts (every training row) can't be told at all; 1 and 2 days ahead mostly can't be told either (Open-Meteo doesn't say which run they came from); the leave-one-year-out test trains on flights from later years (expected); and, with ECMWF at 8.5 h, the walk-forward test's Single Runs forecasts all arrive in time. Also found: the daily job's scheduled runs fire 5–10 hours late (not fixed).

**Gate on for the walk-forward test (2026-11-29).** The Creo walk-forward test now only uses a model's forecast for a day if every flying-window hour of it was known by the evening run before (and drops a day with no model left). Single Runs (Part A, the headline) lose nothing: +0.044 (+0.006 to +0.085) as before, now honestly "time-gated". Previous Runs (Part B) have no run time, so nothing passes; its numbers stay as a benchmark labelled "not a measure of day-ahead skill". The leave-one-year-out and 1/2-day scoreboard reports carry the same label. The daily job does not use the gate.

**Not built yet.** Switching the gate on for the other uses (each script seeing only rows that pass). Chat labels, the BOM daily observations and ERA5 are not in the tables yet.

**Reads:** the raw data. **Writes:** one table per source in `data/source_tables.sqlite`.

---

## 3. Receta — Built (2026-11-29)

**Definition.** One shared file of definitions that every script reads: flying window, heights, comp days, unknown months, weather types. No script keeps its own copy.

**Seasonal flying windows (TODO 21, 2026-12-01).** Receta can give each local date its own season's window (`flying_window_mode: seasonal`, windows in `sites/bright.yaml`, starting from an experienced pilot's answer) and scale the hour-count rules to the same share of the window. Built and tested, **off** (`fixed`); it goes live only if it beats 11:00-16:00 on the time-gated test. **Tested once 2026-12-01 (TODO 22): FAIL** (time-gated lead 1, 138 days, seasonal 0.737 vs fixed 0.728, +0.009, 95% range -0.027 to +0.049; no summer days in that test; stays `fixed`; summer to be tested about March 2027). Report `data/flying_window/test/report.md`. Later it may adjust itself monthly from flight data.

**What exists now.** `src/pgforecast/receta.py`. It reads the flying window, time zone and launch height from `sites/bright.yaml` and the holidays, Bright Open weeks, comp weight and unknown months from `sites/bright/calendar.yaml` (it is the only code that does). It also holds what used to be written only in code: the "4 of 6 hours" rule, the lists of models, tandems, "went XC" = 20 km, the month tolerance and the 2022 start date, plus the two shared helpers (the flying-window filter and the day labels). The dashboard, the scoreboard, the Creo scripts, the rule tests and the forecast-error scripts all ask Receta now. Every result was checked against the code before the change: identical. Where two scripts disagreed (the dashboard scores a model with 1 hour of data, the scoreboard needs 4; three model lists in two orders), both versions are kept under their own names, unchanged. A few guesses are still guesses (the comp-day weight of 0.5, the 2026 holidays). The flying window is still one fixed 11:00-16:00 all year; a read-only check of when XC flights happen by season is in `data/flying_window/report.md` (TODO 20), seasonal windows are not decided.

**Not built yet.** Weather types (they come with ERA5). Correction-layer, valley-wind and dashboard-display hours stay where they are for now.

**Reads:** `sites/bright.yaml`, `sites/bright/calendar.yaml`, and flights through the source tables. **Writes:** nothing.

---

## 4. Correction — Built, but switched off for now

**What it does.** Learns, from station readings, whether a model is usually too windy or too warm at a place, and nudges the forecast to fix it. A correction only switches on after 30 days of data and 10 days of proven help.

**State.** Built. It learned from the BOM stations from 2026-11-26 and the Mystic station from 2026-11-30 until 2026-12-06; it is not updated while forecasting is suspended and catches up on reactivation. On 2026-12-06: 326 bins, at most 10 days of data each (30 are needed to start), none active. A test with BARRA-C2 as the truth made real errors worse, so those "priors" are kept for reference and not used. Mystic corrections are learn-only until a flights benchmark passes (TODO 6, rerun 2027-06).

**Also built:** a per-variable model weighting (which model to trust for wind, which for temperature). It is calculated and logged every day but the old plain average is still what you see, until the one-month review around 2026-12-26.

**Reads:** the forecast archive and BOM readings. **Writes:** `corrections/` (on GitHub).

---

## 5. Rules — Built

**What it does.** Flying limits written as numbers: the live XC rules are v3.1_pilot_rules (since 2026-12-01: v3 with the pilot-survey direction bands, rain 0% at 1.0 mm, no XC gust rule, cloud base 10% per 100 m; v3_pilot_rules is frozen and logged beside it; Creo paused until retrained). Before that v3_pilot_rules (back 2026-12-01; the data-built v4_flight_data_rules were live 2026-11-30 to 2026-12-01); the acro rules are your and your brother's hand-written limits. Each rule gives 0–100%; a day's score is its weakest rule. There is an XC score and an acro score, with hard no-go limits that nothing else may override. The safety limits (rain in the window, CAPE, strong southerly aloft) are never fitted from data; gusts and the other limits may be (decided 2026-11-30). Front detection (cold/warm) is shown as information only.

**State.** v3.1_pilot_rules live since 2026-12-01 (Creo paused until retrained on it and the corrections; every later rule change goes through the switch gate). Earlier sets are frozen for comparison: `sites/bright/rules_v3.yaml` (v3_pilot_rules, the hand-written set, logged daily beside the live set), `rules_v4.yaml` (v4_flight_data_rules, data-built, live 2026-11-30 to 2026-12-01) and `rules_v5.yaml` (v5_hybrid_rules candidate, never live, failed its test). Every logged score carries its rules version (`log.csv` `method`, `weighting_log.csv`/`creo_log.csv` `rules_version`). The rule numbers are in SPEC §4.2; the test results in DECISIONS 2026-11-30 and 2026-12-01.

**Data-built XC rules (v4_flight_data_rules; live 2026-11-30 to 2026-12-01).** Built with `scripts/rules_build.py` on 2022-2023 and tested once on 2024-2026 (results in `data/rules_build/`, local): better than the hand-written XC rules on measured inputs and on the main forecast-input test, worse on time-gated day-ahead forecasts, so v3 went back live (DECISIONS 2026-11-30 and 2026-12-01). `python scripts/rules_build.py forecast [--rules FILE]` scores a frozen set on forecast inputs (SPEC §2.3). **Monthly rule refit:** design in `design/monthly_refit.md`; part 1 complete 2026-12-02, remaining build parts on hold pending forecast-source research (TODO 25) and review (TODO 15). No monthly fitter or switching mechanism built.

**Known weak spots.** The data-built v4 set did worse than v3 on time-gated day-ahead forecasts (lead 1 -0.052, lead 2 -0.064). Under v3, winter ranked worst (rank correlation +0.44 in winter against +0.51 to +0.70 in the other seasons). Valley-wind strength (now only used by acro's direction rule) is a default (6 km/h per m/s of thermal), not yet checked against real readings (needs 30 usable days from the Mystic station, counted from 2026-11-30 and paused while forecasting is suspended, since the check is skipped in `collection_only` mode; dry days by forecast rain, since the station has no rain reading).

**Side-by-side log (since 2026-12-01).** Every run also scores each day with the live rules and each file in `logged_rule_sets` (`sites/bright.yaml`: `rules_v3.yaml` only since 2026-12-02; v4 and v5 stopped, TODO 15 build part 1; old rows kept) on the same inputs and logs them to `predictions/rules_side_by_side.csv`; logging only.

**Reads:** `sites/bright/rules.yaml` and the forecast. **Writes:** nothing itself; the daily job publishes the scores.

---

**New hand-written acro design (finalised 2026-12-05; not implemented):** `design/acro_rules.md` replaces conflicting v3.2 proposals and the earlier old-acro shadow comparison prerequisite. Independent hand-set thresholds start from live XC; agreed launch 20/32 km/h, 850 hPa 25/45, XC direction bands, combined height 500/300 m above launch, thermals 1.5/0.5 m/s, no standalone gust, upper-strength or shear penalty. Signed north component average over the 900/850/800 hPa levels, max west across the same three levels, no geometric altitude cutoff (amended 2026-12-06); same daily/hourly thresholds and agreed linear penalties. Implementation/safety handling must be checked. New first official baseline after separately authorised implementation and regression tests; archive old rules only. Summer 2026–27 separate pilot ratings/IGCs, future improvements evaluated time-gated against new baseline. Shear deferred until evidence. TODO 29 complete, 31–33 track remaining work; proposed 11:00–17:00 XC/acro window, separate XC validation (30); since 2026-12-06 the approved design windows are the shared seasonal XC and acro windows (summer 11:00–17:00, autumn 11:00–16:00, winter 12:00–14:00, spring 11:00–17:00; not implemented, not validated). Live unchanged; TODO 25 remains main meteorological priority.

## 6. Pattern hunter — PLANNED, NOT BUILT

**Definition.** A script that finds weather setups in the days before rule-good days, using ERA5, BARRA and station tables. Its rules:
- a pattern needs at least 30 days;
- the pattern must hold in other years;
- every clue must have a live stand-in from forecasts;
- it reruns whenever the rules change;
- it never uses flights (flights are left to Creo).

**What exists today instead.** One-off analyses run by hand, none of which meets the rules above: the scoreboard's "biggest misses", `rule_tests.py` (which did use flights; retired 2026-11-30, the rule refit cycle replaces it), and the east-vs-west thermal study.

---

## 7. Creo — Beta, paused since 2026-12-01 (retrain pending)

**What it does.** A machine-learning model (LightGBM) that predicts the best flight of the day from the forecast weather, the rules' scores and the time of year. On the dashboard it shows only a word (Poor / Fair / Good / Great) and a few lines of reasons; it never shows kilometres and never changes a score or overrides a no-go.

**State.**
- **Paused since 2026-12-01** (`creo: paused` in `sites/bright.yaml`): v3.1_pilot_rules removed the XC gust rule Creo was trained on, so it waits for a retrain on v3.1 and the corrections (TODO 9). While paused there is no prediction, no `creo_log.csv` row and no dashboard panel; with forecasting suspended it would not run anyway. History: shadow mode from 2026-11-27, paused 2026-11-30 while v4_flight_data_rules was live, on again 2026-12-01 with v3_pilot_rules, paused the same day for v3.1 (DECISIONS 2026-11-27 to 2026-12-01).
- Trained on 1,510 days (2022 to 2026-11-22, complete months only). Model file `sites/bright/creo_model.txt`.
- Logged every prediction next to the rules' % in `predictions/creo_log.csv` from 2026-11-27 until the pause (last row 2026-12-01). The review (`creo_review.py`) waits until about a month after the retrain (TODO 9); it never pools rules versions.
- Tests (numbers in `BASELINE.md`; the headline is the walk-forward gain): Creo beats the rules on every year in leave-one-year-out (+0.083 overall). On honest day-ahead forecasts, by walk-forward test, the gain is smaller (+0.044 with full variables, +0.032 with fewer) and the lower end of the range touches zero in places.

**Cautions** (details in `SPEC.md` section 5): the training weather is "short lead", which is more accurate than a day-ahead forecast; Creo uses the rules' scores as inputs, and those rules were set after you had seen the flights.

**Reads:** forecast archive, flights, rules. **Writes:** `sites/bright/creo_model.*` (when retrained by hand), `predictions/creo_log.csv`, `data/creo/` reports.

---

## 8. Dashboard — Built

**Suspended view (live since 2026-12-06):** while the job is in collection-only mode the page is a plain notice (no scores, shows when the last real forecast was made and that its scores are out of date).

**What it does.** A phone-friendly page (GitHub Pages, installable as an app) showing the next six days: XC % and acro %, an hourly strip, wind at each height, fronts, a plain-English summary, the Creo (beta) panel and a track record of the last 14 days.

**State (forecasting mode).** Updates twice a day (about 07:45 and 19:45 Melbourne time) after waiting for the newest ECMWF, GFS and ICON runs. Only Mystic. Adding another site means a new config file and rules (Organyà, Flowerdale, Dandenongs and Manilla are planned; launch positions exist for some).

**Reads:** the forecast, corrections, Creo. **Writes:** `docs/` (on GitHub).

---

## 9. Check — Partly built

**What it does.** Asks "is this actually any good?" and "did something break?"

**Built**
- **Scoreboard:** the rules against real flying, from archived forecasts and from BARRA-C2.
- **Creo tests:** leave-one-year-out, walk-forward, and a review of the live log.
- **Data checks:** gaps in BOM readings, XContest month completeness, forecast error against BARRA-C2 and station readings.
- **Automatic reviews:** model weighting and valley-wind strength each open one GitHub issue when they have 30 days of evidence.
- **Unit tests:** 52 modules, 1,091 tests (counted 2026-12-13; 54 `test_*.py` files listed 2026-12-16, not re-run); the known failures as reported then were `test_fetch_era5_recent` (4) and `test_receta` (1) (TODO 24, 26); none is verified as current. Procedure and failure status: SPEC §2.4.

**Not built / weak**
- Nothing watches the daily job for silent failure beyond GitHub's own red cross. Since TODO 36 (closed 2026-12-13 after independent review; committed locally, not deployed) the red cross is complete and a failed step no longer costs the day's other data: every step is isolated, the commit always runs, `.part` files are never committed, and a failed correction update stops the forecast but not the raw collection (SPEC §2.1b).
- Receta (2026-11-29) holds the shared definitions, but the correction-layer, valley-wind and dashboard-display hours still sit outside it (section 3).
- Several known ways a test can look better than it is (list of suspected leaks in `SPEC.md` section 5). None has been fixed or measured yet.
- The scoreboard and Creo's tests now use the same days (complete months only), so their "rules" numbers agree (+0.64).

**Reads:** nearly everything. **Writes:** reports in `data/` and two JSON files in `corrections/`.

---

## Product vision: pilot logbook and integrated platform (approved 2026-12-07; the Logbook is tracked in its own repository; forecasting priorities unchanged)

Long-term direction: one application covering before, during and after flying: site-specific forecasting, a personal flight logbook, historical weather analysis and weather-adjusted personal progression. Navigation, variometer, GPS recording and route planning are a later expansion needing independent safety and offline validation. The logbook is **developed independently of the forecasting engine and of the collection-integrity work**; no logbook or feedback data enters any training dataset without separate approval and validation; weather replay and progression wait for the validated data foundation (TODO 25). Self-hosted hosting is the intended direction. **Status:** the Logbook's progression, plans and obligations are recorded only in the Logbook repository (`paragliding-logbook`: `MILESTONES.md`, `PLANS.md`, `TODO.md`, `DECISIONS.md`). The approved product design and architecture records kept here (`design/pilot_logbook.md`, `design/pilot_logbook_architecture.md`, as of 2026-12-13) and the DECISIONS entries of 2026-12-07 and 2026-12-13 are historical and unchanged. Forecast keeps its own constraints: the forecasting IGC parser is not to be modified, and no logbook data enters any forecasting operation or training dataset without separate approval and validation. This changes no forecasting priority.

## What happens next

**The remaining validation and reactivation work is grouped into six batches (approved 2026-12-13; rules and approval gates in DECISIONS, item detail in TODO.md).** A: reliability and historical evidence, done. **B: the daylight-saving correction, done (closed 2026-12-13 after independent review; not deployed).** **C (next):** choosing and validating weather sources, then forecast availability, receipt-based time gating and the provider metadata limits. D: how missing rainfall, CAPE or 850 hPa wind data are handled (deferred; no demonstrated failure). E: deploying and verifying the improved collection system. F: testing the flying window, then forecasting reactivation. Each batch gets one independent review where practical; no batch starts, deploys or reactivates anything without Fabian's separate approval.

Forecasting stays suspended. The data foundation comes first: the collection-integrity stages and the historical integrity sequence are closed locally and not deployed (MILESTONES M2-M3); next are the TODO 25 source research and the separately approved steps before reactivation (TODO 37-41). Native formats with SQLite as an index; no re-downloads; ERA5-specific work waits for the self-hosted server; operational collection unchanged until separate deployment approval. While suspended, the weighting review due about 2026-12-26 does not run on that date (it can run later: it only reads the archive and observations, which keep being collected).

Fixed dates are in `TODO.md`: the weighting review (item 7), the Creo review a month after the retrain (item 9) and the Mystic corrections benchmark rerun in 2027-06 (item 6). Nothing else is added here.

