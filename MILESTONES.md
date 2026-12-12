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
- [ ] GFS tools and verification corrections
- [ ] Existing historical dataset integrity records
- [ ] BOM and Mystic collector improvements
- [ ] Integrated regression, retrieval and failure-recovery testing

## M4. Validation and reactivation
- [ ] Benchmark provenance
- [ ] Time-gate assumptions
- [ ] Daylight-saving fix
- [ ] Operational workflow failure isolation
- [ ] Forecast availability and publication delay
- [ ] Time-gate integration
- [ ] XC window validation
- [ ] Approved reactivation

## M5. Learning and checks
- [ ] Pattern hunter
- [ ] Creo retrain
- [ ] Check

## M6. Acro rules
- [ ] Acro baseline
- [ ] Acro evidence
