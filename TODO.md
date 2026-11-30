# TODO

Tick items off (`[x]`) as we finish them. Order = priority.

## Next
1. [~] Forecast error step vs BARRA-C2 DONE 2026-11-26 (`data/forecast_error/report.md`); weights built and logged, but the OLD method stays published (`model_weighting: equal`) until the review; one-month review opens a GitHub issue by itself (~2026-12-26). Correction layer: BARRA-based corrections rejected (made real error worse); the existing station-learned layer (`corrections.py`) works; the Mystic station was connected 2026-11-30 (item 6), and Mystic wind stays uncorrected until its bins pass the 30-day and 10-checked-day tests
2. [x] Import the ~500 IGC files a pilot gave me (done 2026-11-26: 510 unique flights; `scripts/import_igc.py`). Still to do: confirm launch names/coords in `sites/launches.yaml`, add Organyà and Dandenongs
3. [ ] Save another year or two of Mystic flights from XContest (manual; `xcontest_pages/mystic_<year>/`)
4. [x] First Creo test, with the rules' deal-breakers as hard limits Creo can't override (first report 2026-11-27: `scripts/creo_test.py`, `data/creo/report.md`; not in the daily job)
5. [ ] "Log a day" form with IGC upload, then open to other Bright pilots (hosting undecided; access code, nicknames, note on what's collected)

6. [~] Mystic station readings. Connected 2026-11-30: station 1234 = the Mystic page's station (confirmed by comparison); the daily job saves it to `observations/ffwx_1234.csv` (`scripts/collect_ffwx.py`) and `mystic_launch` has `bom_station: ffwx_1234`, so the correction layer learns there (30 days to start). `wind_dir` is written from the next run on (older rows stay empty). Still open: check the first GitHub run wrote the file.
   - [ ] Correction review: about 30 + 10 days after the first Mystic day (first Mystic day = the date of the first `observations/ffwx_1234.csv` row): read the Mystic bins on the dashboard and decide whether the corrections stay on.
   - [ ] When the Mystic temperature correction goes active: check the dashboard's Mystic cloud base against what pilots report. If it reads several hundred metres too high, remove Mystic temperature/dew point from corrections.
   - [ ] By 2027-01-05, before any Mystic correction can go active: decide whether Creo gets corrected or uncorrected Mystic inputs.
   - [ ] 2027-06: rerun the Mystic corrections benchmark (data/scoreboard/mystic_corr_test method, decision rule unchanged). If it passes, set apply_corrections: true on mystic_launch.
7. [ ] ~2026-12-26: read the weighting review issue (opens by itself), decide whether to switch to `weighted`
8. [ ] Check `sites/bright/calendar.yaml`: the 2026 Bright Open dates came from Visit Bright only, the public holidays were typed from memory (2026 AFL Friday is a guess), and `comp_distance_weight: 0.5` is a guess
9. [ ] ~2026-12-28: run `scripts/creo_review.py` after saving and importing the flights for the logged days (`predictions/creo_log.csv`, shadow mode started 2026-11-27); decide whether Creo is better than the rules on days it never saw
10. [x] Time gate on for walk-forward (done 2026-11-29: `creo_walkforward.py` test inputs gated, ECMWF delay 8.5 h; Part A is the gated headline, Part B has 0 gated days and stays as an ungated benchmark)
11. [x] Receta + time gate (report mode) (done 2026-11-29: `src/pgforecast/receta.py`, `src/pgforecast/timegate.py`, `scripts/time_gate_report.py` → `data/receta/time_gate_report.md`; every result identical to the code before)
12. [ ] ACCESS-G returns no data: in forecast_archive/2026-11-30T0226Z, bom_access_global is marked OK but has no values for any variable at any of the 7 points. Find since when, why the job marks it OK, and make the job report a model that returns no values as failed. Keeps data collection consistent.

## Ongoing
- [ ] Keep CLAUDE.md, README and tests current
