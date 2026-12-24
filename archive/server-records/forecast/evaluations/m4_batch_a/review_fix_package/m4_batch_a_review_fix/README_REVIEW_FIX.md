# M4 Batch A review fixes: independent review package (TODO 36 and TODO 27)

Status: two corrections implemented and tested locally. **TODO 27 and 36 stay open.** Local commits only: nothing pushed, deployed or reactivated; forecasting stays suspended; no benchmark rerun; no evidence deleted.

## Local commits (on `main`, after `748f348`)
- `863665a` TODO 36: `scripts/daily_forecast.py` checks `MODEL_RUNS_UNKNOWN` before it reads `model_runs/latest.json`; regression test; SPEC §2.1b, TODO 36, DECISIONS entry. Diff: `diffs/todo36_fix_863665a.diff`.
- `ecd6c39` TODO 27: documentation only (the comparison tool lives in the Git-ignored `evaluations/`, so it is in `tools/` here). `design/benchmark_provenance.md`, SPEC (2026-11-29 verification note), TODO 27, DECISIONS. Diff: `diffs/todo27_docs_ecd6c39.diff`.
- Only these hunks were committed; the other uncommitted housekeeping in DECISIONS/SPEC/TODO/BASELINE/PLANS/CLAUDE/MILESTONES/`data_foundation.md`, the AI-opinion removal and the ERA5 edit are untouched (`git status` is the same as before).

## 1. TODO 36
- Defect: `daily_forecast.py` called `json.loads(latest.json)` first and applied the flag afterwards, so malformed metadata crashed the job exactly when the wait step had failed. Now: flag set => `runs = {}` and the file is not read (`collect_forecasts.py` already behaved so). Valid metadata without the flag is unchanged.
- Test `tests/test_daily_forecast.py` `ModelRunsUnknown` (2 tests): it lifts the real model-run lines out of the script and runs them. With the flag: malformed, empty, truncated, binary and missing `latest.json` all give `{}`; valid metadata also gives `{}`. Without the flag (unset or empty string): valid metadata is read, missing gives `{}`.
- It discriminates: against the previous file (`748f348`) it fails with `JSONDecodeError` (`evidence/discrimination_todo36.txt`).
- Replay of the committed workflow (clone of committed `main` = `ecd6c39`): A, B, C, D, E, F, H, I, J, K and G all `problems: []`, exit 0 (`evidence/replay_committed_HEAD_ecd6c39.txt`). The replay uses the venv python and simulated providers; it does not itself feed a malformed `latest.json`; that case is covered by the unit test.

## 2. TODO 27
- Defect (`tools/repro_before_review_fix.py`, the original): every line starting `Made `, `Run `, `DECISION:`, `real`, `user`, `sys` (and `"run_on"`/`"frozen_on"`) was dropped in every file. So opposite `DECISION:` lines, or a different candidate file on a `Run` line, compared as identical.
- Now (`tools/repro.py`, diff in `diffs/repro_tool_before_after.diff`): only the timestamp after `Made`/`Run` at the start of a line and the value of `run_on`/`frozen_on` are masked; the rest of those lines is compared. The console tail (`DECISION: PASS|FAIL` + real/user/sys) is removed only for the one recovered transcript (`TRANSCRIPT_FILES`), only in exactly that form, and only if its verdict equals the report's own `**PASS**`/`**FAIL**` line; anything else stays and shows as DIFFERENT. `classify()` was split out of `compare()` so it can be tested.
- Tests `tools/test_repro.py` (13): opposite DECISION lines, a DECISION on one side only, timing lines outside a transcript, different `Run`/`Made` text after the timestamp, JSON `run_on`/`frozen_on` with other values changed, tail with a contradicting verdict, opposite report verdicts, tail with no verdict line, extra lines in the tail: all DIFFERENT; pure timestamp differences: identical. `evidence/demo_old_vs_new_comparison.txt` classifies the same pairs with the original and the corrected tool (the original calls four of them identical).
- Recomparison, nothing rerun: `repro.py --compare-only --results-dir evaluations/m4_batch_a/repro_results_recompare` reads the existing sandbox outputs and saved files. **All 51 file comparisons keep their classification** (15 byte-identical, 27 identical except run timestamps, 9 different), saved and reproduced SHA-256 unchanged, so the provenance findings and "9 of 12 cases" are unchanged. Row by row: `evidence/recompare_summary.txt`; records: `evidence/recompare_results/`. The first results (`repro_results/`, 13 files) are unchanged (checksum-verified); the four input databases are unchanged against `provenance/inputs_sha256_before_repro.txt`.
- Documentation: `design/benchmark_provenance.md` and the SPEC verification note said the sandbox data were "linked read-only". A symbolic link gives no read-only protection; both are corrected, and the provenance record now states that only the four input databases were checksummed (other linked inputs were not).

## Regression and protected files
- Targeted: `test_daily_forecast` 5, `test_rawfetch` 12, `test_opmode` 21, `test_corrections` 11, `test_repro` 13: all OK (`evidence/targeted_tests_new.txt`).
- Full regression, real tree, each module in its own process, loopback-only network guard: 52 modules, 1,103 tests (1,101 before + the 2 new), only the known failures: `test_fetch_era5_recent` (4, uncommitted ERA5 edit, TODO 24) and `test_receta` (1, TODO 26); 1 skipped (`evidence/regression_TOTALS.txt`).
- Protected files (`evidence/protected_files_check_after_review_fix.txt`, against the pre-batch `protected_before.sha256`): the same 7 differ as in the first review (the document files and `daily.yml`, which `7c171e5` changed); neither of my commits touches `daily.yml`, the ERA5 collectors, `igc.py`, `rules*.yaml` or the test-sample manifest (`diffs/files_changed_748f348_to_HEAD.txt`). `fetch_era5_recent.py` diff checksum unchanged; `era5.service` inactive and disabled.

## Limits
- The corrected comparison cannot show that a file is "original"; it only stops hiding differences. The `pre_acc` d1/d2 difference and the missing producer scripts remain open as before.
- The replay does not exercise a malformed `latest.json` end to end.
- Temporary: the regression run writes scratch folders into `evaluations/m4_batch_a/tmp/` (as the first batch did); not removed (deleting is an ask-first action).
