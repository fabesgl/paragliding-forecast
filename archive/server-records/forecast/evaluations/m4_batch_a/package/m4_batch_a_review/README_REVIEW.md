# M4 Batch A: independent review package (TODO 27 benchmark provenance, TODO 36 workflow failure isolation)

Status: **implemented, NOT closed.** Local commits only (nothing pushed or deployed; forecasting still suspended). Do not close the TODOs or tick M4 steps before this review.

## Local commits (on `main`, after `5282200`)
- `7c171e5` TODO 36: `daily.yml`, `update_corrections.py` (atomic write), `collect_forecasts.py` and `daily_forecast.py` (`MODEL_RUNS_UNKNOWN`), tests, replay harness and scenarios, SPEC §2.1b, PLANS. Diff: `diffs/todo36_code_docs_tests_5282200_to_7c171e5.diff`.
- `748f348` TODO 27 + decision record: `design/benchmark_provenance.md`, DECISIONS entry, TODO 27/36 status notes, BASELINE.md pointer. Diff: `diffs/todo27_docs_7c171e5_to_748f348.diff`. Documentation only.
- Only this batch's hunks were committed. DECISIONS/TODO/BASELINE/SPEC/PLANS contain other uncommitted housekeeping in the working tree that was left alone; the `CLAUDE.md` pointer to `design/benchmark_provenance.md` exists in the working tree only (CLAUDE.md is uncommitted housekeeping).

## Changed files to review
Code and tests (committed versions in `code/`): `.github/workflows/daily.yml`, `scripts/update_corrections.py`, `scripts/collect_forecasts.py`, `scripts/daily_forecast.py`, `tests/test_opmode.py`, `tests/test_corrections.py`, `tests/test_rawfetch.py`, `tests/stage5_workflow_replay.py`.
Documents (committed versions in `docs/`): `design/benchmark_provenance.md` (new), `SPEC.md` (§2.1 rows, new §2.1b), `PLANS.md` (one bullet), `DECISIONS.md` (one entry), `TODO.md` (items 27, 36), `BASELINE.md` (one pointer sentence).

## What to check
1. TODO 36: every pre-commit step isolated; commit `always()` with `.part` excluded; final red-status step; correction failure skips `fc` and runs `collect_fallback`; wait failure gives empty `model_runs`; collection-only behaviour unchanged (scenarios A-C, F, G). Limits are in SPEC §2.1b.
2. The replay runs the committed workflow (clone of committed `main`) with simulated providers; the old workflow (`--rev 5282200`) is flagged on D, E, H, I, K (`evidence/replay/replay_old_workflow_5282200_text.txt`), which shows the scenarios discriminate. Known caveat: the replay uses the venv python (more packages than the real job).
3. TODO 27: findings and unknowns in `design/benchmark_provenance.md`; per-file inventory with SHA-256 in `evidence/provenance/benchmark_inventory.csv` (453 files; statuses ORIGINAL-INFERRED, SUPERSEDED, OVERWRITTEN, PRODUCER-UNKNOWN, UNRESOLVED-DIFFERENCE, INPUT); one record per reproduction in `evidence/provenance/repro_results/`; recovered v5 text and its README beside it. Inputs unchanged: `inputs_sha256_before_repro.txt` equals `inputs_sha256_after_repro.txt`.

## Results
- Replay (committed workflow, `evidence/replay/replay_after_text.txt`): A_normal, B-F, G_integrated_sequence, H_mystic_unreachable, I_corrections_fail_forecasting, J_forecasting_normal, K_stray_part_files: all `problems: []`. Original harness on the original workflow: A-G green (baseline). Original harness on the new workflow: it cannot run it (`ValueError: unsupported expression ${{ steps.wait.outcome == 'failure' && 'true' || '' }}`, `replay_original_harness_new_workflow.txt`), which is why the harness evaluator was extended; no scenario-by-scenario comparison exists for that pairing. The one expectation that changed by authorisation is D (a failed wait step no longer stops the collection).
- `tests.test_stage5` with `STAGE5_REPLAY=1`: 18 tests OK (`stage5_replay_env1_run2_OK.txt`). The first attempt failed only because TMPDIR was inside the repository (the harness requires an outside work folder); kept for transparency.
- Full regression, real tree (`evidence/regression/after_regression_real_tree/TOTALS.txt`): 52 modules, 1,101 tests, 1,095 passed, 5 failed (known: `test_fetch_era5_recent` x4 from the uncommitted ERA5 edit, TODO 24; `test_receta` x1, TODO 26), 1 skipped.
- Baselines: clean `5282200` clone (53 modules, 1,098 tests, 23 failed/error, all clone-environment artefacts plus the known ones: symlinked data, Git-ignore and resolved-path tests); `5282200` plus the uncommitted working-tree code changes (52 modules, 1,091 tests, 27 failed/error); new code in an isolated Git worktree with the same uncommitted code changes (1,101 tests, 27 failed/error). The new worktree differs from the old-code snapshot only by the 10 new tests (all pass): `compare_new_worktree_vs_old_snapshot.txt`. The 27 failures in the snapshots are the same clone artefacts plus the 5 known failures; the real tree has only the 5 known ones.
- Abandoned run: `baseline_regression_worktree_real_W0` replaced files in the working tree temporarily and was interrupted by an environment failure; the files were restored and checked against `diffs/my_files_sha256_C1.txt` (`RESTORED OK`); later baselines use isolated worktrees only.

## Protected files
`diffs/protected_files_check_after.txt` (against `protected_before.sha256`, taken before the task): the only differences are files this batch edited on purpose (`daily.yml`) or whose docs received this batch's pointers or hunks (`SPEC.md`, `PLANS.md`, `DECISIONS.md`, `TODO.md`, `BASELINE.md`, `CLAUDE.md` pointer). Unchanged: both ERA5 collectors, `igc.py`, `rules*.yaml`, the test-sample manifest, `tests/test_rules_config.py`, `tests/test_fetch_era5_recent.py`. `scripts/fetch_era5_recent.py` diff equals the pre-task diff (`era5_recent_unrelated_modification.diff.sha256`). `era5.service`: inactive / disabled, as before.

## Remaining limitations
- Not deployed; the first real run of the new workflow is the next scheduled run after deployment approval.
- Only `.part` names are held back; a truncated file under its final name would still be committed (collect_bom/collect_ffwx CSV rewrites, `daily_forecast.py` archive write). Cancellation/timeout gives `always()` steps only GitHub's grace time. Weighting review, valley-wind check, gap check, LightGBM install remain report-only.
- TODO 27: `pre_acc` d1/d2 reports do not reproduce (cause unknown); producer scripts of `mystic_corr_test`, `rules_check`, `flying_window/report.md`, `direction_check` are unknown; `forecast_error`, `thermal_zones`, `creo/review.md`, the GFS delay investigation and the retired `rule_tests` were not rerun; no checksums existed at run time, so "original" is an inference.

## Reproduce
`RUN_REPLAY.sh` (replay of committed `main`), `RUN_TESTS.sh` (one module per process), `RUN_REPRODUCTION.sh` (TODO 27 sandboxes; needs the local data). Run from the repository root. They write only below `evaluations/` or a temporary folder outside the repository.
