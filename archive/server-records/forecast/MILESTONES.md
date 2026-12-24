# Milestones

Display order only: this file shows progress and does not authorise any work, deployment or reactivation. Details are in `TODO.md`, `PLANS.md`, `DECISIONS.md` and `design/data_foundation.md`. Closed M2 and M3 steps are committed, not deployed; the M3 commits are not pushed yet. The pilot logbook is a separate Altura component with its own repository: its progression is recorded only in the Logbook repository's `MILESTONES.md` (its former M7 section was removed from this file on 2026-12-16).

## M1. Core forecast system
- [x] Receta
- [x] Correction (switched off)
- [x] Rules
- [x] Dashboard

## M2. Data foundation
- [x] Original responses stored
- [x] Time and location alignment
- [x] Archive verification and recovery
- [x] Source-table and time-gate compatibility
- [x] Integrated testing
- [ ] Approved deployment of the verified collection system
- [ ] Source research
- [ ] Recent ERA5 download

## M3. Historical weather data integrity
- [x] Historical data integrity audit (investigation closed 2026-12-12)
- [x] Unclosed database connection warnings investigated (2026-12-12; corrected by TODO 42)
- [x] Representative historical test dataset (closed 2026-12-12 after independent verification)
- [x] Database connection correction (TODO 42; closed 2026-12-12 with batch 1 after independent review)
- [x] Shared integrity, checksum, manifest and recovery functions (TODO 43; closed 2026-12-12 with batch 1; review corrections A-I and H2 accepted)
- [x] Common timestamp, availability and provenance definitions (TODO 44; closed 2026-12-12 with batch 1; review corrections F and G accepted)
- [x] GFS tools and verification corrections (TODO 45; closed 2026-12-13 with batch 2 after independent review round 4; findings A, B2-1, B2-2 and H corrected)
- [x] Existing historical dataset integrity records (TODO 46; closed 2026-12-13 with batch 2; findings B, C, G and J corrected)
- [x] BOM and Mystic collector improvements (TODO 47; closed 2026-12-13 with batch 2; simulated responses only; operational collection unchanged; deployment needs separate approval)
- [x] Integrated regression, retrieval and failure-recovery testing (TODO 48; closed 2026-12-13 with batch 2; 1,098 tests, 1,092 passed, 5 known failures outside batch 2)

## M4. Validation and reactivation
Batches approved 2026-12-13 (DECISIONS 2026-12-13): one consolidated independent review per batch where practical; every item keeps its own approval gate; the list is display only and authorises nothing.

**Batch A. Reliability and historical evidence (TODO 27, 36): CLOSED**
- [x] Benchmark provenance (TODO 27; closed 2026-12-13 after independent review; reports and reproductions recorded in `design/benchmark_provenance.md`; two differences and four producer-unknown reports remain documented as unresolved; local commits, not deployed)
- [x] Operational workflow failure isolation (TODO 36; closed 2026-12-13 after independent review; `daily.yml` steps isolated, replay scenarios A-K pass; local commits, NOT deployed; first real run after deployment approval)

**Batch B. Daylight-saving correction (TODO 37): CLOSED**
- [x] Daylight-saving fix (TODO 37; closed 2026-12-13 after independent review of two packages; one Receta conversion used by the operational readers and the daily job, models merged only when their hourly time labels are identical; both 2027 clock changes tested; local commits, pushed to `m4-sync` only, NOT deployed; the first real crossing 2027-03-29 to 2027-04-04 is a post-deployment check)

**Batch C. Weather source validation, forecast availability and timing integrity (TODO 25, 26, 38, 39): IN PROGRESS (decisions approved 2026-12-14; implemented locally; implementation and review corrections accepted by Fabian 2026-12-14; provider validation and operational integration open; not deployed)**
- [x] GFS reference comparison (TODO 25 sub-item; REPORT_v2 §3 2026-12-14, reproduced and closed out 2026-12-16; GFS kept as a complementary reference, not a learning input; `design/data_foundation.md` L)
- [ ] Weather source validation (TODO 25: Stage 2 and Stage 6 research delivered and consolidated 2026-12-16, `design/data_foundation.md` M; documentation research completed 2026-12-16, N; Tests 6a and 8 done, N9; decisions D1-D4 taken 2026-12-16, N10; Tests 4 and 9 done and Test 7 method specified, N11; Tests 2, 3, 5, Test 7 runs, operational tests and final provider validation open)
- [ ] Time-gate assumptions (sensitivity reruns done 2026-12-14, BASELINE.md; provider validation open)
- [ ] Forecast availability and publication delay (release schedule implemented locally; actual availability still unverified)
- [ ] Time-gate integration (receipt gating implemented locally, accepted 2026-12-14; awaits deployment)

**Batch D. Missing weather data and safety checks (TODO 28, deferred)**
- [ ] Missing-data safety handling

**Batch E. Deploy and verify the improved collection system (TODO 40)**
- [ ] Deployment and verification (the M2 step "Approved deployment of the verified collection system")
  - 2026-12-14: local systemd units implemented and live-verified on the laptop; installed, not enabled; permanent activation awaits Fabian's approval (TODO 40).
  - 2026-12-16: activation deferred until the dedicated server is ready; commit `3951847` is not the approved final candidate (it predates the duplicate-handling correction); no replacement named.
  - 2026-12-18: repository migrated to the home server and verified (F0–F6 accepted; DECISIONS 2026-12-18); F8 server collection preparation in progress; activation, the seven-day parallel period, backups and full recovery verification outstanding.

**Batch F. Flying-window validation and forecasting reactivation (TODO 30, 41)**
- [ ] XC window validation
- [ ] Approved reactivation

## M5. Learning and checks
- [ ] Pattern hunter
- [ ] Creo retrain
- [ ] Check

## M6. Acro rules
- [ ] Acro baseline
- [ ] Acro evidence
