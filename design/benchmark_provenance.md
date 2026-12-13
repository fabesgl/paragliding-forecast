# Benchmark provenance (TODO 27; checked 2026-12-13; closed 2026-12-13 after independent review)

What this is: where each saved benchmark and analysis report came from, which can be reproduced, and which evidence is missing or was overwritten. **Nothing was changed**: no benchmark value, definition, report or input was edited; reproductions were made in separate sandboxes and are labelled as such. Method and file-level evidence: the review package `evaluations/m4_batch_a/` (Git-ignored): `provenance/benchmark_inventory.csv` (453 files: path, size, time, SHA-256, producer, status, code version, reproduction), `repro_results/` (one record per reproduction), `tools/` (the inventory and reproduction scripts).

Time stamps are file times as the laptop lists them (+10:00); Git times are shown the same way. "Code of `<rev>`" = the commit (or tag) whose `src/`, `scripts/` and `sites/` were exported with `git archive` into a sandbox; the local data are reached through symbolic links, which are **not** a read-only protection (a program can write through a link and change the original); the output folders (`scoreboard`, `creo`, `rules_build`, `flying_window`, `receta`, `forecast_error`) are private copies or empty folders inside the sandbox, and everything else under `data/` is a link. That the four input databases were not changed is shown only by the SHA-256 check in finding 3.

## Findings

1. **The original v5 report was overwritten (confirmed) and its text is recovered.** The `rules-v5 candidate` test ran once at 2026-12-01 08:48 (`scripts/rules_build.py forecast --rules rules_v5.yaml`, committed 13 s later as `bf52bb6`) and wrote a fixed folder, `data/rules_build/v5_test/`. At 14:38 the same script was run again with the then-current `rules.yaml` (v3.1_pilot_rules) as candidate and the same folder, and replaced every file in it (`report.md`, `result.json`, `days_main.csv`, `days_lead1.csv`, `days_lead2.csv`). **The files there now are not the v5 test**: the "v4" and "v5" columns are both `rules.yaml`, so they agree by construction (v5 minus v4 = +0.000, range 0.000 to 0.000). Commit `6b6c57c` (14:46) fixed the cause: every run now writes a new folder named by the rule version and date. No earlier copy exists: the 2026-12-08 backup (`~/backups/altura-20261208-092750/`) holds the overwritten files, byte for byte.
   - **Recovered original (text only):** the report text was printed into a session transcript at 2026-12-01 08:48 (the same minute as the folder's time in the backup) and is saved verbatim as `evaluations/m4_batch_a/provenance/RECOVERED_v5_report_original_text_from_session_transcript.txt` (SHA-256 `f0600249c6f7cd6a8be798864193ce15a4b6ad6dbc25231a700b7b309179b906`, with a README stating what it is). Every number in DECISIONS 2026-12-01 (v5 0.677 vs v4 0.676, +0.001, range -0.029 to +0.027; hist 510 days 0.737 vs 0.762; lead 2 +0.010; v5 minus v3 -0.051; direction 27 days under 65%, 25 of them 65%+ under v4) is in it. The original `result.json` and day tables were **not** recoverable as files.
   - **Reproduced (labelled reconstruction):** the code of `bf52bb6` run on the unchanged local inputs reproduces the recovered report line for line (case c5). Its `result.json` and `days_*.csv` exist only in the sandbox (`evaluations/m4_batch_a/repro/c5_rules_v5_candidate_test/data/rules_build/v5_test/`); they are reconstructions, not the lost originals. The saved `data/rules_build/v5_test/` was left exactly as it is.
2. **Most saved reports reproduce exactly.** With the code of their own time on the unchanged inputs, 9 of the 12 reproduction cases below match every compared file (byte-identical, or identical except run timestamps; marked identical*). That covers the scoreboards of 2026-11-30 and 2026-12-01, the Creo walk-forward reports of 11-27, 11-28 (v2), 11-29 (time-gated) and 12-01, the Creo leave-one-year-out numbers, the time gate report, the rules build (frozen limits and their hash) and test, the rules-v4 forecast test, the v5 test and the seasonal window test.
3. **Inputs have not changed since the reports were made.** SHA-256 before and after all reproductions is identical: `forecast.sqlite` `07bb6810…`, `xcontest_flights.sqlite` `8f94002a…`, `igc_flights.sqlite` `e86553f4…`, `source_tables.sqlite` `b6913c1c…` (full values in `provenance/inputs_sha256_*.txt`). Their file times (2026-11-26, 11-27, 11-26, 12-01 11:56) pre-date or equal the reports they feed; `source_tables.sqlite` was rebuilt at 12-01 11:56, after the 10:49-10:50 scoreboards, and those still reproduce byte for byte. `data/single_runs/` (237 files, last written 2026-11-27) is hashed in the inventory. The BASELINE.md input hashes (rules `06c65c1bd76b`, calendar `92c99d8c8ded`, site config `12ca88b2780f`, Creo model `ba547fb9`) were verified against tag `baseline-2026-11-28-v2`. Only these four databases were checksummed before and after: the other linked inputs (for example `data/ffwx/`, `data/barra2/`, `forecast_archive/`) were not, so no checksum shows them unchanged. **Not recorded at the time:** no checksum of any report or input was taken when the benchmarks were run, so "unchanged" rests on file times, on the exact reproduction, and on the tags.
4. **Overwritten by design:** `scoreboard.py` writes `data/scoreboard/latest/` by default and `creo_test.py` always writes `data/creo/report.md`, so the 2026-11-28 versions of both are gone as files. Their numbers survive in BASELINE.md and were reproduced from tag `baseline-2026-11-28-v2` (scoreboard A +0.64 / +0.57 flown only, B +0.65 / +0.59, A on B's days +0.64 / +0.56; Creo leave-one-year-out pooled +0.644 / +0.727 / +0.083, range +0.064 to +0.101; 2023-2026 +0.664 / +0.732 / +0.067; each year's row and the feature shares 24.1% / 18.8% equal BASELINE.md section 2). `data/creo/report.md` now holds the 2026-12-01 three-model run (also reproduced, case c1).
5. **Saved files made by code that was not yet committed** (the reproduction from the nearest commit differs only where stated): (a) `forecast_test/v3.1_pilot_rules_2026-12-01/report.md`, run 14:45, one minute before `6b6c57c`: the committed code gives the same numbers but omits two comparison rows (`v3.1 minus v3` and `v3 minus v3`) that the saved report has (c7); (b) the 2026-11-27 walk-forward experiments (14:05-14:06) used the options `--out`, `--embargo-days` and `--old-westerly`, committed three minutes later in `e8d7d28`; at that commit all four reproduce identically (c11; a first attempt at the earlier commit `e01adcb` lacked the options and is kept, marked discarded, in `repro_results/`).
6. **One difference is unexplained:** `scoreboard/pre_acc/report_d1.md`, `report_d2.md` and their day tables (the old-code scoreboard saved before ACCESS-G was removed, 2026-12-01 10:49) do not reproduce from the parent commit `7ec3d15`: the saved files score 2 models per day and give rank correlations +0.64 (d1) and +0.62 (d2); the committed code scores 2 to 3 models per day (the `src_forecast_prev` table holds ACCESS-G values) and gives +0.65 and +0.63. The headline `pre_acc` reports (hist, and 2024 on) reproduce byte for byte, and BASELINE.md's own table shows d1/d2 unchanged by the ACCESS-G removal. One hypothesis (the saved run used the two-line `sourcetables.py` change of `74f3c0e` before it was committed) was tested and **failed** (case c12). Cause: unknown. No decision rests on these two files.
7. **Producer unknown or not in the repository:** `scoreboard/mystic_corr_test/` (the Mystic corrections benchmark, DECISIONS 2026-11-30), `rules_check/`, `flying_window/report.md` (the take-off time analysis; the seasonal window test is a different file and reproduced), and `direction_check/` (its script is kept beside the output but is not in the repository, and its inputs, the Mystic CSV and the observations, have grown daily since, so a rerun would not be like-for-like). These stay as saved; nothing can be said about them beyond the file times and checksums.
8. **Not rerun in this task** (reproducible in principle from the scripts named in the inventory; not run because they write into folders that also hold live data or are large): `forecast_error/` (it holds the live `pairs.sqlite`), `thermal_zones/`, `creo/review.md` (depends on the live prediction log of 2026-11-30, recoverable from Git history), and `gfs_delay_investigation/` (self-contained, with its own scripts and before/after checksums; reported, not independently reproduced, DECISIONS 2026-12-02).
9. **Retired scripts:** `data/scoreboard/rule_tests*.md` came from `scripts/rule_tests.py` (retired 2026-11-30, in Git history); not rerun.

## Status words used in the inventory

ORIGINAL-INFERRED = the file time matches the dated record and no later write to that path is known (an inference: nothing was checksummed at the time); OVERWRITTEN = the original was replaced; SUPERSEDED = an older definition, kept; INPUT = data the analyses read; PRODUCER-UNKNOWN = no script that makes the file was found (finding 7); UNRESOLVED-DIFFERENCE = a reproduction differs and the cause is unknown (finding 6).

## Reproductions (labelled reconstructions; originals untouched)

\* identical except run timestamps: only the date/time after `Made` or `Run` at the start of a line, and the value of `run_on` / `frozen_on` in a JSON file, are masked; the rest of those lines is compared, and every other line, including any `DECISION:` line, must match. The recovered v5 transcript (case c5) also ends with console output (`DECISION: FAIL` and the `real`/`user`/`sys` timings), which is removed only when it has exactly that form and its verdict equals the report's own `**FAIL**` line.

**Review correction (2026-12-13).** The first comparison ignored every line that started with `Made `, `Run `, `DECISION:`, `real`, `user` or `sys` in every file, so two reports with opposite `DECISION:` lines, or different candidate files on a `Run` line, would have counted as identical. The comparison now masks only the timestamps (above). All 12 existing reproductions were compared again without rerunning anything (the sandboxes' outputs and the saved files were read; checksums of both unchanged): all 51 file comparisons get the same classification as before (15 byte-identical, 27 identical except run timestamps, 9 different), so no finding changes. The re-comparison is in `evaluations/m4_batch_a/repro_results_recompare/`; the first results stay in `repro_results/`.

| Case | Code of | Commands (from the sandbox root) | Files compared | Result |
|---|---|---|---|---|
| c1 baseline_2026-12-01 | `74f3c0e` | scoreboard.py --out data/scoreboard/latest; scoreboard.py --lead d1 --out data/scoreboard/latest; scoreboard.py --lead d2 --out data/scoreboard/latest; scoreboard.py --from 2024-01-01 --out data/scoreboard/latest_2024; creo_test.py; creo_walkforward.py --out baseline_2026-12-01 | 10 | 6 identical*, 4 byte-identical |
| c2 baseline_gated_v1 | `b94415b` | creo_walkforward.py --out baseline_gated_v1; time_gate_report.py | 2 | 2 identical* |
| c3 baseline_2026-11-28_v2 | `9702a36` | scoreboard.py --out data/scoreboard/latest; creo_test.py; creo_walkforward.py --out baseline_2026-11-28_v2 | 1 | 1 identical* |
| c4 rules_v4_forecast_test | `7b1ee29` | rules_build.py forecast | 5 | 2 identical*, 3 byte-identical |
| c5 rules_v5_candidate_test | `bf52bb6` | rules_build.py forecast --rules rules_v5.yaml | 1 | 1 identical* |
| c6 seasonal_window_test | `570b4f4` | rules_build.py forecast --windows | 5 | 2 identical*, 3 byte-identical |
| c7 v3.1_candidate_test | `6b6c57c` | rules_build.py forecast --rules rules.yaml --baseline rules_v3.yaml | 2 | 1 DIFFERENT, 1 identical* |
| c8 rules_build_2022_2023 | `0588fbe` | rules_build.py days; rules_build.py build; rules_build.py test | 5 | 1 byte-identical, 4 identical* |
| c9 scoreboard_rules_v4 | `3cfa602` | scoreboard.py --out data/scoreboard/rules_v4; scoreboard.py --lead d1 --out data/scoreboard/rules_v4_d1 | 4 | 2 identical*, 2 byte-identical |
| c10 scoreboard_pre_acc | `7ec3d15` | scoreboard.py --out data/scoreboard/pre_acc; scoreboard.py --lead d1 --out data/scoreboard/pre_acc; scoreboard.py --lead d2 --out data/scoreboard/pre_acc; scoreboard.py --from 2024-01-01 --out data/scoreboard/pre_acc24 | 8 | 2 identical*, 2 byte-identical, 4 DIFFERENT |
| c11 walkforward_experiments_11-27 | `e8d7d28` | creo_walkforward.py; creo_walkforward.py --out wf_base; creo_walkforward.py --embargo-days 14 --out wf_embargo14; creo_walkforward.py --old-westerly --out wf_oldwest | 4 | 4 identical* |
| c12 pre_acc_d1_d2_hypothesis | `7ec3d15` | scoreboard.py --lead d1 --out data/scoreboard/pre_acc; scoreboard.py --lead d2 --out data/scoreboard/pre_acc | 4 | 4 DIFFERENT |

Case c3 compares only the walk-forward file with a saved file (its scoreboard and `creo_test` files were rewritten later; their numbers were compared with BASELINE.md by hand, finding 4). Case c10: 4 of 8 files differ (finding 6). Case c7: the report differs by two rows (finding 5a); its `result.json` is identical*. Case c12 is the failed hypothesis test of finding 6.

## Key saved reports

SHA-256 prefixes of the headline reports as they are on 2026-12-13 (full values for all 453 files in `evaluations/m4_batch_a/provenance/benchmark_inventory.csv`). A different checksum tomorrow means the file changed.

| File (under `data/`) | Saved (local) | SHA-256 (first 16) | Status | Reproduction (case, code of) |
|---|---|---|---|---|
| `scoreboard/latest/report.md` | 2026-12-01 10:50 | `65bb22edeb05ad98` | ORIGINAL-INFERRED | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `scoreboard/latest/report_d1.md` | 2026-12-01 10:50 | `2d96647ff143db99` | ORIGINAL-INFERRED | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `scoreboard/latest/report_d2.md` | 2026-12-01 10:50 | `ec13f1d9f83fbe55` | ORIGINAL-INFERRED | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `scoreboard/latest_2024/report.md` | 2026-12-01 10:50 | `ffff02d2a875c1d9` | ORIGINAL-INFERRED | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `scoreboard/pre_acc/report.md` | 2026-12-01 10:49 | `623143fc87996471` | ORIGINAL-INFERRED | c10_scoreboard_pre_acc @7ec3d15: identical* |
| `scoreboard/pre_acc/report_d1.md` | 2026-12-01 10:49 | `aee098d2cb510d4b` | UNRESOLVED-DIFFERENCE | c10_scoreboard_pre_acc @7ec3d15: DIFFERENT |
| `scoreboard/pre_acc/report_d2.md` | 2026-12-01 10:49 | `399f0323ae7058dd` | UNRESOLVED-DIFFERENCE | c10_scoreboard_pre_acc @7ec3d15: DIFFERENT |
| `scoreboard/pre_acc24/report.md` | 2026-12-01 10:49 | `c0ca5a95ffb41c8d` | ORIGINAL-INFERRED | c10_scoreboard_pre_acc @7ec3d15: identical* |
| `scoreboard/rules_v4/report.md` | 2026-11-30 20:20 | `fb8aa83223a7b629` | ORIGINAL-INFERRED | c9_scoreboard_rules_v4 @3cfa602: identical* |
| `scoreboard/rules_v4_d1/report_d1.md` | 2026-11-30 20:20 | `a91e18814c02b856` | ORIGINAL-INFERRED | c9_scoreboard_rules_v4 @3cfa602: identical* |
| `scoreboard/mystic_corr_test/report.md` | 2026-11-30 17:41 | `64fdff4b4943dd0c` | PRODUCER-UNKNOWN | - |
| `creo/baseline_2026-11-28.md` | 2026-11-28 14:17 | `35e271ca558646ff` | ORIGINAL-INFERRED | - |
| `creo/baseline_2026-11-28_v2.md` | 2026-11-28 14:40 | `35e271ca558646ff` | ORIGINAL-INFERRED | c3_baseline_2026-11-28_v2 @9702a36: identical* |
| `creo/baseline_gated_v1.md` | 2026-11-29 23:12 | `a4b2657831c75842` | ORIGINAL-INFERRED | c2_baseline_gated_v1 @b94415b: identical* |
| `creo/baseline_2026-12-01.md` | 2026-12-01 10:50 | `dd2ba571fe5b074f` | ORIGINAL-INFERRED | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `creo/report.md` | 2026-12-01 10:50 | `d7494e34f3a95f71` | OVERWRITTEN | c1_baseline_2026-12-01 @74f3c0e: identical* |
| `creo/review.md` | 2026-11-30 20:18 | `5e66366824da5928` | ORIGINAL-INFERRED | - |
| `creo/walkforward.md` | 2026-11-27 14:05 | `5b97c85286dc56a0` | SUPERSEDED | c11_walkforward_experiments_11-27 @e8d7d28: identical* |
| `creo/wf_base.md` | 2026-11-27 14:06 | `5b97c85286dc56a0` | SUPERSEDED | c11_walkforward_experiments_11-27 @e8d7d28: identical* |
| `creo/wf_embargo14.md` | 2026-11-27 14:06 | `324dcdf1d4c64700` | SUPERSEDED | c11_walkforward_experiments_11-27 @e8d7d28: identical* |
| `creo/wf_oldwest.md` | 2026-11-27 14:06 | `c28dd416e849b00f` | SUPERSEDED | c11_walkforward_experiments_11-27 @e8d7d28: identical* |
| `rules_build/build_report.md` | 2026-11-30 19:14 | `68d3b081f7687709` | ORIGINAL-INFERRED | c8_rules_build_2022_2023 @0588fbe: identical* |
| `rules_build/test_report.md` | 2026-11-30 19:15 | `c3991dceb5366ca0` | ORIGINAL-INFERRED | c8_rules_build_2022_2023 @0588fbe: identical* |
| `rules_build/frozen_limits.json` | 2026-11-30 19:14 | `97dc7ffacb87b87d` | ORIGINAL-INFERRED | c8_rules_build_2022_2023 @0588fbe: identical* |
| `rules_build/forecast_test/report.md` | 2026-11-30 19:40 | `db9c35f97f319be8` | ORIGINAL-INFERRED | c4_rules_v4_forecast_test @7b1ee29: identical* |
| `rules_build/forecast_test/v3.1_pilot_rules_2026-12-01/report.md` | 2026-12-01 14:45 | `36179df35e3375ca` | ORIGINAL-INFERRED | c7_v3.1_candidate_test @6b6c57c: DIFFERENT |
| `rules_build/v5_test/report.md` | 2026-12-01 14:38 | `ea76a727209f0fab` | OVERWRITTEN | - |
| `flying_window/test/report.md` | 2026-12-01 12:07 | `a814a42d7b2c9991` | ORIGINAL-INFERRED | c6_seasonal_window_test @570b4f4: identical* |
| `flying_window/report.md` | 2026-12-01 11:44 | `1eaa563a79a01d1c` | PRODUCER-UNKNOWN | - |
| `direction_check/report.md` | 2026-12-01 11:03 | `b2b880ec03dfbf80` | ORIGINAL-INFERRED | - |
| `rules_check/report.md` | 2026-11-30 18:55 | `f42f89a435e9d66e` | PRODUCER-UNKNOWN | - |
| `receta/time_gate_report.md` | 2026-11-29 23:06 | `6ba55347815903f0` | ORIGINAL-INFERRED | c2_baseline_gated_v1 @b94415b: identical* |
| `forecast_error/report.md` | 2026-12-01 10:55 | `12dce1bdeb1d40e9` | ORIGINAL-INFERRED | - |
| `gfs_delay_investigation/run_20261202_gfsdelay/REPORT.md` | 2026-12-02 19:55 | `4d253af812f7b2af` | ORIGINAL-INFERRED | - |

## Limits of this check

- No checksum from the time of the runs exists; "original" is an inference from file times, Git, tags and exact reproduction.
- A reproduction proves that the saved numbers follow from that code and those inputs, not that the original run used them.
- The scoreboard and Creo scripts still write fixed default names (finding 4); `rules_build.py forecast` no longer does (since `6b6c57c`).
- Benchmarks were not rerun on newer data and none of their definitions or values was changed (BASELINE.md is untouched by this task).

## Estimated availability label (M4 Batch C, 2026-12-14)

- **Every time-gated report listed above rests on ESTIMATED availability.** This covers the Creo walk-forward Part A reports (`baseline_gated_v1`, `baseline_2026-12-01`), `rules_build/forecast_test/report.md` section 2, the v5 and v3.1 candidate tests, the seasonal-window test and the TODO 17 direction check. The gate assumes issue time plus a publication delay at 08:45 UTC on D−N. Single Runs data have no recorded receipt, so these are not verified day-ahead numbers. The saved reports are not edited. Reports written since 2026-12-14 start with `receta.ESTIMATED_AVAILABILITY_LABEL` (`creo_walkforward.py`; `rules_build.py` forecast modes).
- **Sensitivity reruns** (provisional delays GFS 8.5 h, ECMWF 9 h, ICON 10.5 h; and the separate 21:00 Victorian local benchmark) were written into new folders `data/gate_sensitivity/2026-12-14/` and never over a saved report. Results and conclusions: BASELINE.md, *Availability sensitivity of the gated benchmarks*.
- **The Creo walk-forward cannot be rerun with the current code.** Creo's inputs need the XC gust rule, removed by v3.1 on 2026-12-01. The reruns used the code of `74f3c0e` in a sandbox (the method of this document). Its original-profile output equals `creo/baseline_2026-12-01.md` except the date line (a new labelled reconstruction).
- **Two differences with the current code.** `rules_build.py forecast` section 1 (ungated) on the current code differs from the 2026-11-30 report. Section 2 is identical. The cause is not traced. The v3.1 test still lacks the two rows of finding 5a. Evidence: `evaluations/m4_batch_c/implementation/results/r0_vs_original_*.diff`.
- The TODO 17 direction check was not rerun (finding 7: script not in the repository). It stays labelled estimated availability.
