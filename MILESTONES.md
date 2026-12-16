# Milestones

Display order only: this file shows progress and does not authorise any work, deployment or reactivation. Details are in `TODO.md`, `PLANS.md` and `design/data_foundation.md`.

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
- [x] Unclosed database connection warnings investigated (2026-12-12; correction not yet made)
- [x] Representative historical test dataset (closed 2026-12-12 after independent verification)
- [x] Database connection correction (TODO 42; CLOSED 2026-12-12 (Batch 1 accepted by ChatGPT's final independent review; local Git checkpoint, not pushed, not deployed; see DECISIONS 2026-12-12))
- [x] Shared integrity, checksum, manifest and recovery functions (TODO 43; CLOSED 2026-12-12 (Batch 1 accepted by ChatGPT's final independent review; local Git checkpoint, not pushed, not deployed; see DECISIONS 2026-12-12); review rounds 1-3 corrections A-I and H2 accepted)
- [x] Common timestamp, availability and provenance definitions (TODO 44; CLOSED 2026-12-12 (Batch 1 accepted by ChatGPT's final independent review; local Git checkpoint, not pushed, not deployed; see DECISIONS 2026-12-12); review round 1 corrections F and G accepted)
- [x] GFS tools and verification corrections (TODO 45; CLOSED 2026-12-13 after ChatGPT's independent round 4 review passed; local Git checkpoint, not pushed, not deployed; review findings A, B2-1, B2-2 and H corrected)
- [x] Existing historical dataset integrity records (TODO 46; CLOSED 2026-12-13 after independent round 4 review; local Git checkpoint, not pushed, not deployed; review findings B, C, G and J corrected)
- [x] BOM and Mystic collector improvements (TODO 47; CLOSED 2026-12-13 after independent round 4 review; local Git checkpoint, not pushed, not deployed; simulated responses only; operational collection unchanged; deployment needs separate approval)
- [x] Integrated regression, retrieval and failure-recovery testing (TODO 48; CLOSED 2026-12-13 after independent round 4 review; local Git checkpoint, not pushed, not deployed; 1,098 tests, 1,092 passed, 5 known failures outside Batch 2)

## M4. Validation and reactivation
Batches approved 2026-12-13 (DECISIONS 2026-12-13): one consolidated independent review per batch where practical; every item keeps its own approval gate; the list is display only and authorises nothing.

**Batch A. Reliability and historical evidence (TODO 27, 36): CLOSED**
- [x] Benchmark provenance (TODO 27; closed 2026-12-13 after independent review; reports and reproductions recorded in `design/benchmark_provenance.md`; two differences and four producer-unknown reports remain documented as unresolved; local commits, not deployed)
- [x] Operational workflow failure isolation (TODO 36; closed 2026-12-13 after independent review; `daily.yml` steps isolated, replay scenarios A-K pass; local commits, NOT deployed; first real run after deployment approval)

**Batch B. Daylight-saving correction (TODO 37): CLOSED**
- [x] Daylight-saving fix (TODO 37; closed 2026-12-13 after independent review of two packages; one Receta conversion used by the operational readers and the daily job, models merged only when their hourly time labels are identical; both 2027 clock changes tested; local commits, pushed to `m4-sync` only, NOT deployed; the first real crossing 2027-03-29 to 2027-04-04 is a post-deployment check)

**Batch C. Weather source validation, forecast availability and timing integrity (TODO 25, 26, 38, 39): IN PROGRESS (decisions approved 2026-12-14; implemented locally; implementation and review corrections accepted by Fabian 2026-12-14; provider validation and operational integration open; not deployed)**
- [x] GFS reference comparison (TODO 25 sub-item; REPORT_v2 §3 2026-12-14, reproduced and closed out 2026-12-16; GFS kept as a complementary reference, not a learning input; `design/data_foundation.md` L)
- [ ] Weather source validation (TODO 25: Stage 2 and Stage 6 research delivered and consolidated 2026-12-16, `design/data_foundation.md` M; documentation research completed 2026-12-16, N; Tests 6a and 8 done, N9; decisions D1-D4 taken 2026-12-16, N10; Tests 2-5, 7, 9, operational tests and final provider validation open)
- [ ] Time-gate assumptions (sensitivity reruns done 2026-12-14, BASELINE.md; provider validation open)
- [ ] Forecast availability and publication delay (release schedule implemented locally; actual availability still unverified)
- [ ] Time-gate integration (receipt gating implemented locally, accepted 2026-12-14; awaits deployment)

**Batch D. Missing weather data and safety checks (TODO 28, deferred)**
- [ ] Missing-data safety handling

**Batch E. Deploy and verify the improved collection system (TODO 40)**
- [ ] Deployment and verification (the M2 step "Approved deployment of the verified collection system")
  - 2026-12-14: local systemd units implemented and live-verified on the laptop; installed, not enabled; permanent activation awaits Fabian's approval (TODO 40).
  - 2026-12-16: activation deferred until the dedicated server is ready; commit `3951847` is not the approved final candidate (it predates the duplicate-handling correction); no replacement named.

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

## M7. Pilot logbook (display order only; Stage 2 is proposed and NOT authorised)
- [x] Stage 1: technical feasibility and laptop resource assessment (CLOSED WITH CONDITIONS 2026-12-13; laptop and synthetic data only; conditions C1-C17 carried to later stages; `design/pilot_logbook_architecture.md` section 10)
- [ ] Stage 2: independent repository and Docker infrastructure (scope finalised and eight decisions approved 2026-12-13, record section 11; proposed, NOT authorised, awaiting Fabian's start approval)
- [ ] Stage 3: authentication and pilot accounts
- [ ] Stage 4: database structure, pilot profiles and glider registration
- [ ] Stage 5: individual IGC uploads and validated flight statistics
- [ ] Stage 6: bulk historical flight imports and duplicate detection
- [ ] Stage 7: flight history and personal statistics
- [ ] Stage 8: pilot feedback and non-flying-day records
- [ ] Stage 9: data export, deletion and backup recovery
- [ ] Stage 10: security, performance and mobile usability validation
- [ ] Stage 11: controlled pilot testing before public release
