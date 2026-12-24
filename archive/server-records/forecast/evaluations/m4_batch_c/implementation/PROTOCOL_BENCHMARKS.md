# M4 Batch C implementation: benchmark sensitivity protocol (pre-registered)

Written 2026-12-14, before any sensitivity or 21:00 result was computed. Its SHA-256 goes into `provenance/protocol_benchmarks_sha256.txt` before the first benchmark runs. Changes after results are seen go into a dated "Amendments" section at the end and never overwrite the text above it.

Approved basis (Fabian, 2026-12-14, M4 Batch C decision 2): preserve all original benchmark results; label results that rely on estimated availability; retest the important gated benchmarks under conservative per-model availability assumptions (GFS 8.5 h, ECMWF 9 h, ICON 10.5 h; **provisional sensitivity-test assumptions from REPORT_v2, not verified availability and not operational delays**); fix the comparison method before computing; compare matching days; preserve the original cut-offs for the sensitivity comparison; report whether earlier conclusions change; keep the new 21:00 Victorian local benchmark separate.

## 1. Benchmarks (the gated day-ahead claims; REPORT_v2 §6.1)

| Id | Benchmark | Original saved result (never rewritten) | Command (current code) |
|---|---|---|---|
| B1 | Creo walk-forward, Part A (Single Runs, time-gated, leads 1 and 2) | `data/creo/baseline_2026-12-01.md` (BASELINE §3 headline) | `creo_walkforward.py --gate P --out-dir D` |
| B2 | rules-v4 forecast test, section 2 (Single Runs, time-gated) | `data/rules_build/forecast_test/report.md` (2026-11-30) | `rules_build.py forecast --gate P --out-dir D` |
| B3 | rules-v5 candidate test (reference v3, baseline v4, candidate v5; lead 1 decides) | text recovered after the overwrite (`design/benchmark_provenance.md` finding 1); numbers in DECISIONS 2026-12-01 | `rules_build.py forecast --rules rules_v5.yaml --baseline rules_v4.yaml --gate P --out-dir D` (on 2026-12-01 the baseline `rules.yaml` held the v4 set, frozen since in `rules_v4.yaml`) |
| B4 | v3.1 candidate test (information only) | `data/rules_build/forecast_test/v3.1_pilot_rules_2026-12-01/` | `rules_build.py forecast --rules rules.yaml --baseline rules_v3.yaml --gate P --out-dir D` |
| B5 | Seasonal flying-window test (lead 1 decides) | `data/flying_window/test/report.md` | `rules_build.py forecast --windows --rules rules_v3.yaml --gate P --out-dir D` (the live rules on 2026-12-01 at 12:07 were v3_pilot_rules) |

Not retested: the TODO 17 direction check (`data/direction_check/`): its script is not in the repository and its inputs have grown since (`design/benchmark_provenance.md` finding 7); it is labelled "estimated availability" and listed as a limitation. Part B of the walk-forward is not gated by issue time (Previous Runs) and is unaffected by delays.

## 2. Gate profiles

| Profile | Delays (h after run start) | Cut-off for lead N | Use |
|---|---|---|---|
| P0 `original` | GFS 7, ECMWF 8.5, ICON 5 (`receta.PUBLISH_DELAY_H`, unchanged) | 08:45 UTC on D−N (`receta.cutoff_day_ahead`) | like-for-like reference with the current code and inputs |
| P1 `sensitivity` | GFS 8.5, ECMWF 9, ICON 10.5 (`receta.SENSITIVITY_DELAY_H`) | 08:45 UTC on D−N (original cut-off preserved) | the sensitivity test |
| P2 `evening21` | GFS 8.5, ECMWF 9, ICON 10.5 | 21:00 Victorian local on D−N (`receta.cutoff_local`, daylight saving from the zone rules) | the new headline 21:00 benchmark, reported separately |

The Single Runs data hold one 00 UTC run per day; a lead-N model-day uses the run of D−N and is kept only if every flying-window hour passes (`timegate.gate_frame`, unchanged rule). No fallback to an older run is added (that would change the method).

## 3. Comparison method (fixed now)

1. **Reference.** Each benchmark is first run with P0 using the current code (R0). R0 is compared with the saved original numbers; a difference is reported with its cause where it can be found (code or inputs changed since) and is not hidden. The sensitivity comparison is R0 versus P1 (same code, same inputs, only the delays differ), with the original numbers quoted beside it.
2. **Matching days.** For each benchmark, part and lead, the P0-vs-P1 comparison is computed on the test days present in both runs (intersection of dated test rows), with each benchmark's own statistics and resampling (rank correlation with best distance; Creo: `creo.cluster_bootstrap_diff` on whole days; rules: ISO-week resamples, `rules_build` `compare`/`compare_pair`, the scripts' own seeds and resample counts). Each run's own all-days result is also shown. P2 is compared with P0 on matching days in a separate section.
3. **Minimum.** A lead or part with fewer than 30 matching days gets "too few days to score" and its conclusion is "cannot be assessed" (never "unchanged").
4. **What counts as a changed conclusion** (decided now):
   - C1 v4 minus v3, lead 1 (DECISIONS 2026-12-01: −0.052, 95 % range −0.101 to −0.004, "v4 worse"): changes if the difference changes sign or its range no longer lies entirely below zero.
   - C2 rules-v5 decision rule, lead 1 (FAIL): changes if it passes.
   - C3 seasonal-window decision rule, lead 1 (FAIL): changes if it passes.
   - C4 Creo walk-forward Part A, each lead and both together (Creo minus rules): changes if the difference changes sign or its 95 % range changes its relation to zero (includes zero ↔ excludes zero).
   - C5 B2 section 2 and C6 B4 (information only): the same sign and range rule as C4, reported as information.
5. **Model coverage.** For every profile, lead and model: model-days kept / all model-days, so the reader sees which models a result rests on.
6. **Labels.** Every P0, P1 and P2 result is labelled "estimated availability (assumed publication delays; no recorded receipt)". P1 and P2 results are labelled "sensitivity test, provisional delays".

## 4. Execution, checkpoints, preservation

- Every benchmark × profile is its own process writing to a NEW folder `data/gate_sensitivity/2026-12-14/<benchmark>_<profile>/` (the scripts refuse an existing `--out-dir`); a run is complete when its `done.json` exists (command, exit code, duration, SHA-256 of the input databases); the driver (`tools/run_benchmarks.py`) skips complete runs, so an interrupted batch resumes.
- Source tables must be fresh (`require_fresh`); if they are not, `scripts/build_source_tables.py` is run first and recorded.
- Original reports are hashed before and after (`provenance/before.txt`, `after.txt`); none may change.
- The comparison (`tools/compare_benchmarks.py`) only reads the run folders and writes `results/benchmark_comparison.md` and `.csv`.

## Amendments

### A1 (2026-12-13T21:29:06Z): B1 runs on the code that produced it (written after B1 failed and B2-B5 finished, BEFORE any comparison was computed)
- **What happened:** B1 failed in all three profiles with the current code before any gating step mattered: `KeyError: ['rule_gust'] not in index` (logs `logs/benchmarks/B1_*.log`). Creo's inputs (`creo_test.FEATURES`) include one column per XC rule; v3.1_pilot_rules (commit `7e063bc`, 2026-12-01 14:38 +10:00) removed the XC gust rule and paused Creo. Since then the current code cannot rebuild the walk-forward at all. This was there before Batch C; it is a code-availability problem, not a result. The empty folders `B1_<profile>/` from the failed runs are kept as evidence.
- **Change:** B1 is run instead on the code of `74f3c0e` (the commit that wrote `data/creo/baseline_2026-12-01.md`; Batch A case c1 reproduced it identical*). It uses Batch A's sandbox method (`git archive` of `src scripts sites` into `sandbox_74f3c0e/`; data reached through links; output folders private). `tools/run_b1_sandbox.py` imports the old script unchanged. In Part A's `timegate.gate_frame` calls (kind `issue` only) it replaces only (a) the delays (P1/P2: `receta.SENSITIVITY_DELAY_H`) and (b) for P2 the cut-off (21:00 Victorian local on D−N). It captures Part A's test rows as `days_A.csv`. Part B is untouched. Every other step is the original code.
- **Reference:** the R0 for B1 is P0 run in that sandbox. If R0 does not reproduce the original Part A numbers, that is reported first and the comparison stays R0 versus P1.
- **Labels:** B1 results are "reproduction on the code of 74f3c0e (labelled reconstruction)", in addition to the labels in section 3.6. Every other rule of sections 1-4 is unchanged.
