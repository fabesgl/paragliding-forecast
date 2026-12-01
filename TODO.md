# TODO

Tick items off (`[x]`) as we finish them. Order = priority.

## Next
1. [~] Forecast error step vs BARRA-C2 DONE 2026-11-26 (`data/forecast_error/report.md`); weights built and logged, but the OLD method stays published (`model_weighting: equal`) until the review; one-month review opens a GitHub issue by itself (~2026-12-26). Correction layer: BARRA-based corrections rejected (made real error worse); the existing station-learned layer (`corrections.py`) works; the Mystic station was connected 2026-11-30 (item 6), and Mystic wind stays uncorrected until its bins pass the 30-day and 10-checked-day tests
2. [x] Import the ~500 IGC files a pilot gave me (done 2026-11-26: 510 unique flights; `scripts/import_igc.py`). Still to do: confirm launch names/coords in `sites/launches.yaml`, add Organyà and Dandenongs
3. [ ] Save another year or two of Mystic flights from XContest (manual; `xcontest_pages/mystic_<year>/`)
4. [x] First Creo test, with the rules' deal-breakers as hard limits Creo can't override (first report 2026-11-27: `scripts/creo_test.py`, `data/creo/report.md`; not in the daily job)
5. [ ] "Log a day" form with IGC upload, then open to other Bright pilots (hosting undecided; access code, nicknames, note on what's collected)

6. [~] Mystic station readings. Connected 2026-11-30: station 1234 = the Mystic page's station (confirmed by comparison); the daily job saves it to `observations/ffwx_1234.csv` (`scripts/collect_ffwx.py`) and `mystic_launch` has `bom_station: ffwx_1234`, so the correction layer learns there (30 days to start). `wind_dir` is written from the next run on (older rows stay empty). Still open: check the first GitHub run wrote the file.
   - [x] Mystic corrections are learn-only (benchmark 2026-11-30): `apply_corrections: false` on `mystic_launch`; bins keep learning, nothing is applied.
   - [ ] 2027-06: rerun the Mystic corrections benchmark (data/scoreboard/mystic_corr_test method, decision rule unchanged). If it passes, set apply_corrections: true on mystic_launch.
7. [ ] ~2026-12-26: read the weighting review issue (opens by itself), decide whether to switch to `weighted`
8. [ ] Check `sites/bright/calendar.yaml`: the 2026 Bright Open dates came from Visit Bright only, the public holidays were typed from memory (2026 AFL Friday is a guess), and `comp_distance_weight: 0.5` is a guess
9. [ ] ~2026-12-28: run `scripts/creo_review.py` after saving and importing the flights for the logged days (`predictions/creo_log.csv`, shadow mode started 2026-11-27); decide whether Creo is better than the rules on days it never saw (only the rules-v3 rows, 2026-11-27 to 2026-11-30, exist: Creo is paused since the rules-v4 switch; `creo_review.py --rules rules-v3`)
10. [x] Time gate on for walk-forward (done 2026-11-29: `creo_walkforward.py` test inputs gated, ECMWF delay 8.5 h; Part A is the gated headline, Part B has 0 gated days and stays as an ungated benchmark)
11. [x] Receta + time gate (report mode) (done 2026-11-29: `src/pgforecast/receta.py`, `src/pgforecast/timegate.py`, `scripts/time_gate_report.py` → `data/receta/time_gate_report.md`; every result identical to the code before)
12. [x] ACCESS-G unavailable at the source since 2025-06-26. The job reports an all-null model as failed (7ec3d15); ACCESS-G removed from all use 2026-12-01; baseline re-run (baseline-2026-12-01). Creo retrain follows.
13. [x] Switch the live XC rules to the data-built set (done 2026-11-30: rules-v4; acro unchanged; Creo paused; `rule_tests.py` retired; DECISIONS 2026-11-30)
14. [x] DROPPED (2026-12-01: rules-v3 back live; Creo's model already uses rules-v3 inputs, no retrain needed). Was: Retrain Creo on rules-v4 and unpause it: update `creo.XC_RULES`/`COMPONENTS`/`FACTORS` to the new rule names, rerun `creo_test.py`, `creo_walkforward.py` and `creo_train.py` on rules-v4 (2022-2023 is in-sample for the new limits), record `rules_version` per model version in `creo_model.json`, then set `creo: on` in `sites/bright.yaml`
15. [ ] Rule refit cycle (build after the switch): rebuild the data-built XC limits with scripts/rules_build.py on all complete months up to a cut-off; test the rebuild against the live set on the most recent months it never saw, using time-gated day-ahead forecasts; adopt only if it ranks days better with the 95% range above zero; then retrain and recheck Creo. Monthly. Safety limits are never refitted.
16. [x] Build and test the hybrid XC rules (rules-v5 candidate) (done 2026-12-01: `sites/bright/rules_v5.yaml`, `rules_build.py forecast --rules`; decision rule FAIL: lead 1 time-gated +0.001, 95% range -0.029 to +0.027; nothing live)
17. [x] Check forecast wind direction against the Mystic station's measured direction (done 2026-12-01, read-only, `data/direction_check/report.md`): day-ahead (Single Runs, gated, Apr-Nov 2026) launch-arc agreement ECMWF 87%, GFS 76%, ICON 58%; misses are almost all forecast W-WNW vs station NNW, and when the forecast says "out of arc" the station agreed only 5-13% of hours; the station reads 315-360° in 97% of windy hours (possible vane offset or terrain turning, not settled)
18. [x] Daily side-by-side logging of every rule set (done 2026-12-01: `predictions/rules_side_by_side.csv`, `logged_rule_sets` in `sites/bright.yaml`; logging only)
19. [x] Valley-wind check reads the Mystic station (done 2026-12-01: `sites/bright.yaml` `valley_wind_station` = ffwx_1234; script unchanged; 1 usable day so far, reports only)
20. [x] Flying window: when XC flights happen, by season (done 2026-12-01, read-only, `data/flying_window/report.md`): XContest has take-off times only (Summer 11:50, Autumn 12:34, Winter 12:36 (37 flights), Spring 11:40 medians); landings/airborne come from 2 IGC pilots with only 13 flights of 20 km+ (too few), so the data 85% window is not yet trustworthy
21. [x] Seasonal flying windows in Definitions (off by default) (done 2026-12-01: `flying_window_mode: fixed` in `sites/bright.yaml`, `receta.py`; seasonal windows and share-of-hours counts built, tested, OFF; they go live only if they beat 11:00-16:00 on the time-gated test)
22. [x] Test the seasonal flying windows against 11:00-16:00 (done 2026-12-01: FAIL; time-gated lead 1, 138 days, seasonal 0.737 vs fixed 0.728, +0.009, 95% range -0.027 to +0.049; no summer days; stays `fixed`; `data/flying_window/test/report.md`)
23. [x] Finish the base rules (v3.1_pilot_rules) and put them live (done 2026-12-01, Fabian's decision, no switch-gate test: XC direction bands from the pilot survey and TODO 17, rain 0% at 1.0 mm, XC gusts removed, XC cloud base 10% per 100 m above launch; `sites/bright/rules.yaml`, `tests/test_rules_v31.py`; Creo paused until retrained on v3.1 and the corrections)

## Ongoing
- [ ] Keep CLAUDE.md, README and tests current
