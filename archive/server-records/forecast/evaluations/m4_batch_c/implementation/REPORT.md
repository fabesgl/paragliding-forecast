# M4 Batch C implementation: report for independent review

Date: 2026-12-14.

Scope: the five Batch C decisions approved by Fabian on 2026-12-14 (DECISIONS 2026-12-14). Evidence base: `evaluations/m4_batch_c/REPORT_v2.md` and the two independently reviewed research packages.

Status:
- Local commits only: `7fbe844` (code, tests, SPEC, PLANS, approval record), `5e01aba` (END_NOTE compatibility fix) and the documentation commit (`provenance/commits.txt`).
- **Nothing pushed, deployed or reactivated.** No TODO closed. Provider validation remains open.

## 1. What was implemented, by decision

| Decision | Implementation | Tests |
|---|---|---|
| 1 Weather sources (TODO 25) | Record only: existing providers retained; BARRA-C2 retained; NOAA GFS a complementary historical candidate; validation open. No code, download or source change. | none needed |
| 2 Benchmark reliability (TODO 26/38) | `receta.SENSITIVITY_DELAY_H` (GFS 8.5, ECMWF 9, ICON 10.5 h; provisional, not operational), `GATE_PROFILES` (original / sensitivity / evening21). `timegate.profile`, `day_ahead_cutoffs(at=)`, `gate_frame(delays, at)`. `--gate` / `--out-dir` in `creo_walkforward.py` and every `rules_build.py forecast` mode (new folder only). Estimated-availability labels on every gated report. Pre-registered protocol, checkpointed runs, matching-day comparison. | `test_receta.TestBatchC`, `test_timegate.TestBatchC` |
| 3 Arrival times (TODO 38) | Time-gate kind `receipt` (exact receipt; request start = certain lower bound; validated Git commit = ESTIMATED upper bound, benchmark mode only). `timeprov.derive_availability(request_start=, receipt_not_after=)`. `release.eligibility` / `select`: coverage, request before window, receipt by cut-off, previous-evening cut-off, same-day guard. `git_receipt_bounds` + `validate_bound` (never trusted automatically). | `test_release` (Receipt, Eligibility, GitBounds, HistReader), `test_timeprov.BoundedReceipt`, `test_timegate.TestBatchC.test_receipt_kind` |
| 4 Run identification (TODO 39) | `release.fingerprints` / `compare_fingerprints` / `label_relation`; identity always "unconfirmed"; `unchanged_since` / `excludes_run` (exclusion only). Stage 1: `metadata_stale` / `metadata_age_unknown` flags (also from Stage 3), bounded exception text. (A first version also reworded the stored END_NOTE; that broke `test_stage3` C18 record compatibility in the first final regression and was reverted, `5e01aba`; the observation is documented in `design/data_foundation.md` A5/J3.) | `test_release` (Fingerprints, Receipt), `test_rawarchive.MetadataEdgeCases` |
| 5 Release schedule (TODO 26) | `receta.RELEASES`, `local_clock_to_utc` (strict), `cutoff_local`, `HEADLINE_CUTOFF_LOCAL`; `release.releases_for`, `headline_cutoff`, `release_inputs` (new / unchanged / stale / incomplete / unavailable; refresh only on new eligible data; label-only change never counts). Not used by the daily job. | `test_release` (WindowAndReleases, Releases), `test_receta.TestBatchC` |

Recording actual response completion times: Stage 1-3 collections already record `response_complete_utc` per attempt and model (Stage 4 carries it into the source table). This batch uses it as the exact receipt. Those collectors are not deployed (TODO 40), so no operational receipt exists yet.

## 2. Benchmark comparisons

Files: `PROTOCOL_BENCHMARKS.md` (SHA-256 before the first run, amendment A1 hashed), `results/benchmark_comparison.md` / `.csv`, runs in `data/gate_sensitivity/2026-12-14/` (local).

- **Reference reproduction:**
  - B1, the Creo walk-forward: the current code cannot run it (`KeyError: rule_gust`; Creo paused since v3.1). It was rerun on the code of `74f3c0e` (amendment A1, Batch A method). Its original-profile report equals `data/creo/baseline_2026-12-01.md` except the date line.
  - B2-B5: every gated number equals the original. Outside the test: B2 section 1 (ungated) differs (`results/r0_vs_original_B2.diff`, cause not traced), and B4 lacks the two rows of Batch A finding 5a.
- **Coverage:**
  - Sensitivity (08:45 UTC): GFS only; ECMWF 0/236, ICON 0/237.
  - 21:00 local: GFS and ECMWF all days, ICON 182/237 (AEST days only).
  - No test day lost: 207 walk-forward, 138 rules.

| Criterion | Original | Sensitivity | 21:00 local (separate) | Conclusion |
|---|---|---|---|---|
| C1 v4 minus v3, lead 1 | −0.052 (−0.101 to −0.004) | +0.020 (−0.053 to +0.093) | −0.038 (−0.087 to +0.010) | **CHANGES**: "v4 worse than v3" not robust (the v3 restore still holds: v4 never beats v3) |
| C2 v5 decision | FAIL | FAIL | FAIL | unchanged |
| C3 seasonal window decision | FAIL | FAIL | FAIL | unchanged |
| C4 Creo minus rules, leads 1+2 | +0.049 (+0.011 to +0.090) | +0.072 (+0.027 to +0.124) | +0.048 (+0.013 to +0.088) | unchanged (each lead too) |
| C5 B2 section 2, lead 1 / 2 (info) | −0.052 / −0.064 | +0.020 / −0.050 | −0.038 / −0.058 | changed / changed (sens.); changed / unchanged (21:00) |
| C6 v3.1 minus v3, lead 1 / 2 (info) | −0.008 / −0.015 | +0.004 / −0.035 | −0.009 / −0.034 | sign flip at lead 1 (sens.), all ranges include zero |

## 3. Archive demonstration (`tools/archive_receipt_check.py`, `results/archive_receipt_check.json`)

Origin/main `5be7fd9` snapshot, 105 files:
- Git bounds: 93 estimated, 12 refused (9 commit before request start, 4 not `daily-bot`, 4 wrong subject).
- Coverage rejections reproduce REPORT_v2 §6.2: 4,314 / 129.
- Strict mode selects nothing. Benchmark mode selects 60/60 model-days, all resting on estimates. No leak.
- Label versus data reproduces REPORT_v2 C2 exactly: ECMWF 39/48/0/0, GFS 35/49/4/0, ICON 36/47/5/0.
- The live Stage 1 collection, received 21:50 local, is rejected at the 21:00 cut-off. Re-evaluated, all three of its models would carry `metadata_stale`.
- Release replay: 06:00 18/19 published, 09:00 12/19, 18:00 19/19, 21:00 14/19.

## 4. Verification

- Baseline regression before any change (`logs/regress_before/summary.txt`): 52 modules, 1,126 tests; only the known failures `test_fetch_era5_recent` (4) and `test_receta` (1, publication delay).
- Final consolidated regression (`logs/regress_after/summary.txt`): 53 modules, 1,168 tests (42 new); only the same two known failures; the same single skip as the baseline. A first final run (`logs/regress_after_run1_stage3_c18/`) also failed `test_stage3` C18 because the stored END_NOTE had been reworded; fixed in `5e01aba` (wording restored) and the whole regression rerun.
- Protected state (`provenance/before.txt` vs `after.txt`): 367 hashed paths compared; the 19 that changed are exactly the files this batch edits (code, tests, the eight documents). Input databases, the test-sample manifest, every original benchmark report, `daily.yml` and the protected collection files are unchanged; the ERA5 working-tree edit is byte-identical; `era5.service` inactive / disabled.

## 5. Retained limitations

See `design/data_foundation.md` J6. In short:
- No benchmark is receipt-gated: Single Runs have no receipts, and deployment is needed (TODO 40).
- The provisional delays are assumptions. `PUBLISH_DELAY_H` and its known test failure are unchanged.
- Git bounds are estimates.
- Identity is never confirmed (TODO 25 Stage 6).
- The stale and fingerprint thresholds are fixed settings.
- B1 ran on the code of `74f3c0e`.
- The direction check was not rerun.
- No live request was made.
- The first real daylight-saving crossing is after deployment.
- The ungated B2 section 1 reproduction difference is not traced.
