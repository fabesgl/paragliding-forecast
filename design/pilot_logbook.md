# Pilot logbook and integrated paragliding platform — design record

Status: **product design approved by Fabian 2026-12-07. Documentation only. Nothing is designed in detail, built, deployed or activated.** Final product-scope decisions 14.2 to 14.5 (flight classification, flight sharing, commercial model and data contribution, XContest integration) were approved 2026-12-07 and supersede earlier wording below where marked. Technical selections and a staged development sequence were also approved 2026-12-07 (`design/pilot_logbook_architecture.md`; not implemented, not validated). Stage 1 technical feasibility testing was run and **closed with conditions on 2026-12-13** (`design/pilot_logbook_architecture.md` section 10); its flight-processing and backup decisions are recorded in section 2.16 below. The next action is in section 6.

This is an expansion of the long-term product vision. It does not change the current development direction (data foundation, TODO 25 research, acro evidence collection). **The logbook is developed independently of the forecasting engine** and of the current collection-integrity work.

## How to read this document

Each item carries one status:

- **Approved** — decided 2026-12-07 as product design. Not built.
- **Conditional** — approved only if a stated condition is met.
- **Deferred** — a possible future feature; not in the initial scope.
- **Dependent** — approved in principle, but cannot start until the named work is validated.
- **Unresolved** — an open question, listed in section 5.

## 1. Constraints that apply to everything below

- Preserve original raw data (original IGC files are never altered).
- Pilot identities and flight tracks stay private, local and git-ignored (existing standing rule).
- **No new feedback or flight data is connected to any active training dataset** (Creo, rules refit, scoreboard) without separate approval and validation.
- Time-gated validation, existing benchmarks and safety limits are unchanged. The rules' deal-breakers remain hard limits.
- **No retrospective weather or flight information may leak into day-ahead forecast inputs.**
- The logbook is independent of operational forecasting and of current collection-integrity development.
- Do not assume there is enough training data until coverage, quality and selection bias have been evaluated.
- Existing acro rules and the three acro outcome ratings (`design/acro_rules.md`) are unchanged.

## 2. Approved decisions (2026-12-07)

### 2.1 Pilot accounts — Approved
- Self-service account creation from the beginning.
- Persistent private pilot ID and nickname.
- Country, pilot qualification, years flying, XC and acro experience.
- Multiple registered gliders: manufacturer, model, classification.
- Preserve the experience and equipment information that applied to each flight (history, not only the current profile).

### 2.2 Flying experience — Approved
- Approximate lifetime flying hours; separate XC and acro hours.
- All optional; unknown values stay blank.
- Pilots can update their experience.
- Avoid double-counting hours when historical flights are imported.

### 2.3 Personal logbook and XContest — Approved; XContest integration Deferred
- Private personal flight logbook.
- **Deferred until after the initial release (decision 14.5, 2026-12-07; replaces "optional simultaneous IGC submission, Conditional").** Pilots can upload their IGC files to the logbook and to XContest independently.
- A future integration needs an officially authorised method and explicit pilot permission. **Whether an authorised integration exists is unverified.**
- XContest passwords are never stored.
- No automated fetching from XContest and no unauthorised browser automation (existing standing rule).

### 2.4 Multiple daily flights — Approved
- Several flights and IGC uploads under one daily record.
- Optional feedback per flight.
- Conditions change through the day; the record must allow for that.

### 2.5 Non-flying days — Approved
Optional records that distinguish:
- Conditions assessed at launch.
- Conditions observed from the ground at the flying site.
- Decisions based on forecasts alone.
- Personal reasons unrelated to weather.

Optional reasons are recorded. **An absent flight is never interpreted as proof that the day was unflyable.**

### 2.6 Pilot feedback ratings — Approved
The standard feedback form stays short: about 30 seconds, excluding uploads.

| | XC | Acro |
|---|---|---|
| 1 | Launching difficulty | Launching difficulty |
| 2 | Climbing quality | Climbing quality |
| 3 | Air smoothness | Air smoothness |
| 4 | Overall XC potential | Training productivity |

- All ratings optional, on a clearly defined 1–5 scale. **Higher launch scores mean easier launching.** The exact scale wording is Unresolved (section 5).
- Optional comments; unknown stays blank.
- Record site-specific pilot experience. Pilot ability, equipment and local experience are taken into account when ratings are interpreted.
- The three acro outcome ratings (climbing quality, air smoothness, training productivity) and their definitions in `design/acro_rules.md` are kept as they are. **Launching difficulty is an additional feedback measure, not an approved change to any scoring rule.**

### 2.7 Historical flight imports — Approved
- Bulk upload of historical IGC files.
- Original files preserved.
- Duplicate flights detected.
- Available flight measurements extracted automatically.
- Historical imports are kept distinct from contemporary pilot feedback.
- Provenance and missing information are recorded.

### 2.8 Data contribution — Approved; legal review Conditional
- **Commercial model (decision 14.4, 2026-12-07; replaces "a condition of using the free logbook").** Access is free initially, while the product is validated. The long-term commercial intention is a monthly subscription. **Pricing, subscription features and commercial release timing are undecided.** The logbook is **not** described as permanently free in exchange for data.
- Commercial terms are kept separate from data-contribution agreements.
- A **versioned data-contribution agreement** is part of account registration (Stage 3); the agreement version and acceptance date are recorded. How the data will be used is explained transparently **before registration**.
- **Data-contribution permission does not independently authorise model training.** Training use needs the separate approval and validation in section 3.
- **Unresolved:** whether data contribution stays mandatory for future paying subscribers.
- Payment processing and subscription management are deferred until the core product is validated. No payment infrastructure is installed or integrated initially.
- Individual feedback ratings stay optional.
- Personal information and individual flight tracks stay private.
- **Conditional:** a legal and privacy review is required **before accepting real pilot registrations**, and privacy terms and applicable legal requirements must be reviewed before any public release.

### 2.9 Weather-adjusted personal progression — Approved; Dependent
- Pilots can compare their own performance across historically comparable weather.
- Possible metrics: distance, flight duration, XC speed, achieved altitude, climb rate, height gained, time to reach acro training height, training productivity.
- Account for weather, equipment, flying objective and launch timing.
- **Do not claim that better flight statistics prove better pilot skill.**
- **Dependent:** weather matching may eventually use Pattern Hunter and local atmospheric data. Implement only after the relevant weather-analysis methodology is validated.

### 2.10 Pilot comparisons — Deferred
Anonymous comparisons between pilots are a possible future feature. Not part of the initial implementation scope.

### 2.11 Flight classification — Approved; automatic classification placed in Stage 7; use for training Conditional
- **Manual XC and acro classification is available during initial flight logging** (decision 14.2, 2026-12-07).
- **Automatic classification is implemented in Stage 7**, after the flight measurements are validated. Obvious XC and acro flights are then categorised automatically.
- Pilots can confirm or correct each classification.
- Uncertain, unconfirmed flights stay uncategorised.
- Automatic (inferred) and pilot-confirmed classifications are stored as different things and stay distinguishable.
- **No inferred classification enters forecasting training without separate validation and approval.**
- **Conditional:** classification accuracy must be validated before any inferred label is used for training.

### 2.12 Historical weather replay — Approved; Dependent
- Flights are associated with historical weather where reliable data exists.
- Interactive timeline of conditions through the flight, potentially covering: launch wind, wind profiles, thermal strength, cloud base, stability and inversions, cloud cover, valley-wind development, regional weather patterns.
- Observations and modelled estimates are shown as different things. Provenance kept. Unavailable information stays blank.
- **Dependent** on the validated weather data foundation (TODO 25).

### 2.13 Privacy — Approved
- Profiles, flights, statistics and feedback are private by default.
- Flight records stay private by default.
- **Deferred until after the initial release (decision 14.3, 2026-12-07):** public flight sharing, public profiles and revocable sharing links. When they are built: pilots control optional sharing of individual flights and selected information, shareable links are revocable, and sharing never exposes unrelated private account information.

### 2.14 Data ownership — Approved; policies Conditional
- Pilots can export their original IGC files, flight history, statistics and feedback. **Data export is part of the initial release** (decision 14.3).
- Pilots can delete individual records or whole accounts.
- **Conditional:** backup retention, deletion and trained-model data handling policies must be defined and transparent before release. *(2026-12-13: backup retention approved as 7 daily, 4 weekly and 3 monthly, subject to privacy and legal review; orphan-file deletion only under an approved policy. See the architecture record, 10.5.)*
- **Deleting a record does not promise to remove its influence from an already-trained model.** This must not be promised anywhere.

### 2.15 Integrated paragliding platform — Approved (vision); expansion Deferred
One application covering before, during and after flying, with one integrated user experience but independently maintainable software components.

- Current product design (Approved): site-specific forecasting; personal flight logbook; historical weather analysis; weather-adjusted personal progression.
- Future expansion (Deferred): XCTrack-style navigation; variometer and flight instruments; GPS flight recording; route planning, waypoints and airspace warnings; direct transfer of recorded flights into the logbook.
- Flight instruments and navigation need independent safety, offline-function and reliability validation before any release.
- Intended hosting direction: self-hosted private infrastructure. Foundational architecture is approved (`design/pilot_logbook_architecture.md`, 2026-12-07). Technical selections were approved 2026-12-07 as directions subject to validation; detailed configuration and technical validation remain outstanding.

### 2.16 Flight data handling and statistics (approved 2026-12-13, Stage 1 closure)
- Original recordings and extension records are preserved at maximum fidelity, subject to privacy requirements.
- Duplicate flights are detected by exact file hash, flight-record matching and track comparison; originals are kept, double-counting is prevented and **uncertain matches need the pilot's confirmation**. (Narrows open question 7; the matching thresholds are not yet approved.)
- Demonstrably invalid measurements are excluded and counted, suspicious measurements are flagged, recording gaps stay as missing information. Nothing is deleted from the original.
- Standard track distance is the WGS84 ellipsoidal horizontal track distance; three-dimensional distance and scored XC distance are kept separate.
- Statistics show whether a value is recorded, calculated, estimated or externally derived, with calculation provenance; an unavailable measurement stays empty. Estimates such as cumulative gain, instantaneous speed and peak climb carry their smoothing basis.
- XC and acro filtering methods are validated separately where appropriate. Analysis functions are modular and versioned.
- Detail and evidence: `design/pilot_logbook_architecture.md` section 10.4.

## 3. Dependencies

| Feature | Depends on |
|---|---|
| Logbook, accounts, feedback, imports, export/delete | Nothing in the forecasting engine; its own architecture design (section 6) and legal/privacy review before public release |
| XContest integration | Deferred until after the initial release; an officially authorised method (availability unverified) and explicit pilot permission |
| Public sharing, public profiles, revocable links | Deferred until after the initial release |
| Real pilot registrations | Legal and privacy review; versioned data-contribution agreement (Stage 3) |
| Payment processing, subscriptions | Core product validated first; pricing and timing undecided |
| Automatic classification | Stage 7, after the flight measurements are validated; pilot confirmation |
| Training use of feedback, imports or inferred classifications | Separate approval, coverage and selection-bias review, classification accuracy validation |
| Historical weather replay | Validated weather data foundation (TODO 25) |
| Weather-adjusted progression | Validated weather-analysis methodology (Pattern Hunter, local atmospheric data) |
| Pilot comparisons | Not scheduled |
| Navigation, instruments, GPS recording | Independent safety, offline and reliability validation; not scheduled |

Related existing items: TODO 5 (logbook), TODO 32 (summer acro evidence: Fabian's own ratings and IGC files, which remain a separate, manual collection and do not wait for the logbook).

## 4. Deferred features

Anonymous pilot comparisons; XCTrack-style navigation, variometer and instruments, GPS flight recording, route planning, waypoints and airspace warnings, direct transfer of recorded flights.

**Also excluded from the initial implementation (2026-12-07; the product requirements above are not removed):** maps and terrain visualisation, offline functionality, native mobile applications, live forecasting integration, weather replay, weather-adjusted progression and any XContest integration. **Also deferred until after the initial release (14.3 to 14.5):** public flight sharing, public profiles, revocable sharing links, and payment processing and subscription management. Their status stays as given in section 2 (Approved, Conditional, Dependent or Deferred); where the implementation stage is unresolved, the architecture record says so (`design/pilot_logbook_architecture.md` section 5). Placement of the features that the first sequence left open (decisions 14.2 to 14.4): manual classification from first flight logging, automatic classification in Stage 7, the versioned data-contribution agreement in Stage 3; sharing and XContest are deferred beyond the initial release.

## 5. Unresolved design questions

1. Exact wording of the 1–5 scales for the four XC ratings and the new launching-difficulty rating (the three acro scales are already defined in `design/acro_rules.md`).
2. Whether launching difficulty needs a definition that separates wind strength, direction, terrain and crowding.
3. Whether an officially authorised XContest integration exists (unverified) and its terms. Deferred until after the initial release.
4. Detailed schema, deployment and technical validation of the selected technologies not exercised in Stage 1. *(Backup frequency, retention and the data-loss target were approved 2026-12-13; the recovery-time target, destinations and privacy review remain open. See the architecture record, sections 10 and 7.)*
5. Privacy terms, applicable law, consent wording, minimum age, and the retention, deletion and trained-model policies.
6. How hours entered by a pilot are reconciled with hours derived from imported flights (the double-counting rule).
7. Duplicate-flight detection thresholds (same pilot, different devices or file formats). *(Method approved 2026-12-13: file hash, flight-record matching and track comparison, with pilot confirmation of uncertain matches; thresholds still to be approved with Stage 6.)*
8. How a pilot's site-specific experience is recorded and used when interpreting ratings.
9. Automatic classification method and its validation design for XC and acro flights.
10. How the logbook's data would ever be admitted to training: coverage, selection bias, time-gating, and the separate approval step.
11. Relationship to the existing local IGC import (`scripts/import_igc.py`, `igc_files/<pilot>/`): the logbook is a separate product; no migration is decided.
12. Pricing, subscription features and commercial release timing.
13. Whether data contribution remains mandatory for future paying subscribers.
14. Wording of the versioned data-contribution agreement, and the legal and privacy review required before real registrations.
15. When, after the initial release, public sharing and XContest integration are scheduled.

## 6. Next action

**Stage 1 (technical feasibility testing and laptop resource assessment) is closed with conditions (2026-12-13).** The conditions are carried to named stages in `design/pilot_logbook_architecture.md` section 10.8. Eight Stage 2 decisions were approved on 2026-12-13 (architecture record 11.5). The next actionable task is Fabian's approval of the finalised **proposed Stage 2** (independent repository and Docker infrastructure; architecture record section 11), which is **not authorised**. No implementation before Fabian approves it. See TODO 5 (cross-reference TODO 32).

## 7. Record

- 2026-12-07 — product design decisions 1–15 approved by Fabian; documentation-only update (this file, DECISIONS.md, PLANS.md, TODO.md, CLAUDE.md). No code, configuration, workflow, SPEC.md or data change.
- 2026-12-07 — foundational architecture decisions 1–15 approved; see `design/pilot_logbook_architecture.md`. Product decisions above are unchanged.
- 2026-12-07 — technical selections, deferred scope and development sequence approved; recorded in `design/pilot_logbook_architecture.md`. Product decisions above are unchanged; the initial-scope exclusions in section 4 are additions, not removals. Documentation only; not committed.
- 2026-12-07 — final product-scope decisions 14.2 (classification), 14.3 (sharing), 14.4 (commercial model and data contribution) and 14.5 (XContest) approved. They supersede the earlier wording on a free logbook as a condition of use, simultaneous XContest submission, and revocable sharing links in the initial scope. Other product decisions unchanged. Documentation only.
- 2026-12-13 — Stage 1 closed with conditions; flight-data handling decisions added as section 2.16; open questions 4 and 7 narrowed; next action updated (section 6). Product decisions 1–15 and 14.2–14.5 unchanged. Documentation only; not committed.
- 2026-12-13 — eight Stage 2 decisions approved (laptop build, private repository, Tailscale, public domain deferred, Python 3.14.11 in Docker, local test mail, backup stays in Stage 9, cleanup complete); recorded in `design/pilot_logbook_architecture.md` 11.5 and DECISIONS.md. Product decisions unchanged. Documentation only; not committed.
