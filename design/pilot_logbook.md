# Pilot logbook and integrated paragliding platform — design record

Status: **product design approved by Fabian 2026-12-07. Documentation only. Nothing is designed in detail, built, deployed or activated.** The next action is a design task (section 6), for Fabian's approval.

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

### 2.3 Personal logbook and XContest — Approved; XContest submission Conditional
- Private personal flight logbook.
- Optional simultaneous IGC submission to XContest. **Conditional** on an authorised integration being available.
- Explicit pilot consent for each kind of external submission.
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
- Permission to use contributed flight data and feedback to improve the forecast is a condition of using the free logbook. This is explained clearly **before registration**.
- Individual feedback ratings stay optional.
- Personal information and individual flight tracks stay private.
- **Conditional:** privacy terms and applicable legal requirements must be reviewed before any public release.

### 2.9 Weather-adjusted personal progression — Approved; Dependent
- Pilots can compare their own performance across historically comparable weather.
- Possible metrics: distance, flight duration, XC speed, achieved altitude, climb rate, height gained, time to reach acro training height, training productivity.
- Account for weather, equipment, flying objective and launch timing.
- **Do not claim that better flight statistics prove better pilot skill.**
- **Dependent:** weather matching may eventually use Pattern Hunter and local atmospheric data. Implement only after the relevant weather-analysis methodology is validated.

### 2.10 Pilot comparisons — Deferred
Anonymous comparisons between pilots are a possible future feature. Not part of the initial implementation scope.

### 2.11 Automatic flight classification — Approved; use for training Conditional
- Obvious XC and acro flights are categorised automatically.
- Pilots can confirm or correct each classification.
- Uncertain, unconfirmed flights stay uncategorised.
- Automatic and pilot-confirmed classifications are stored as different things.
- **Conditional:** classification accuracy must be validated before any inferred label is used for training.

### 2.12 Historical weather replay — Approved; Dependent
- Flights are associated with historical weather where reliable data exists.
- Interactive timeline of conditions through the flight, potentially covering: launch wind, wind profiles, thermal strength, cloud base, stability and inversions, cloud cover, valley-wind development, regional weather patterns.
- Observations and modelled estimates are shown as different things. Provenance kept. Unavailable information stays blank.
- **Dependent** on the validated weather data foundation (TODO 25).

### 2.13 Privacy — Approved
- Profiles, flights, statistics and feedback are private by default.
- Pilots control optional sharing of individual flights and selected information.
- Shareable flight links are revocable.
- Sharing never exposes unrelated private account information.

### 2.14 Data ownership — Approved; policies Conditional
- Pilots can export their original IGC files, flight history, statistics and feedback.
- Pilots can delete individual records or whole accounts.
- **Conditional:** backup retention, deletion and trained-model data handling policies must be defined and transparent before release.
- **Deleting a record does not promise to remove its influence from an already-trained model.** This must not be promised anywhere.

### 2.15 Integrated paragliding platform — Approved (vision); expansion Deferred
One application covering before, during and after flying, with one integrated user experience but independently maintainable software components.

- Current product design (Approved): site-specific forecasting; personal flight logbook; historical weather analysis; weather-adjusted personal progression.
- Future expansion (Deferred): XCTrack-style navigation; variometer and flight instruments; GPS flight recording; route planning, waypoints and airspace warnings; direct transfer of recorded flights into the logbook.
- Flight instruments and navigation need independent safety, offline-function and reliability validation before any release.
- Intended hosting direction: self-hosted private infrastructure. Foundational architecture is approved (`design/pilot_logbook_architecture.md`, 2026-12-07). Specific software selections, detailed configuration and technical validation remain outstanding.

## 3. Dependencies

| Feature | Depends on |
|---|---|
| Logbook, accounts, feedback, imports, export/delete | Nothing in the forecasting engine; its own architecture design (section 6) and legal/privacy review before public release |
| XContest submission | An authorised integration being available; pilot consent |
| Training use of feedback, imports or inferred classifications | Separate approval, coverage and selection-bias review, classification accuracy validation |
| Historical weather replay | Validated weather data foundation (TODO 25) |
| Weather-adjusted progression | Validated weather-analysis methodology (Pattern Hunter, local atmospheric data) |
| Pilot comparisons | Not scheduled |
| Navigation, instruments, GPS recording | Independent safety, offline and reliability validation; not scheduled |

Related existing items: TODO 5 (logbook), TODO 32 (summer acro evidence: Fabian's own ratings and IGC files, which remain a separate, manual collection and do not wait for the logbook).

## 4. Deferred features

Anonymous pilot comparisons; XCTrack-style navigation, variometer and instruments, GPS flight recording, route planning, waypoints and airspace warnings, direct transfer of recorded flights.

## 5. Unresolved design questions

1. Exact wording of the 1–5 scales for the four XC ratings and the new launching-difficulty rating (the three acro scales are already defined in `design/acro_rules.md`).
2. Whether launching difficulty needs a definition that separates wind strength, direction, terrain and crowding.
3. Which XContest integration, if any, is authorised, and its terms.
4. Technologies, authentication, database architecture, deployment and backup design.
5. Privacy terms, applicable law, consent wording, minimum age, and the retention, deletion and trained-model policies.
6. How hours entered by a pilot are reconciled with hours derived from imported flights (the double-counting rule).
7. Duplicate-flight detection rule (same pilot, different devices or file formats).
8. How a pilot's site-specific experience is recorded and used when interpreting ratings.
9. Automatic classification method and its validation design for XC and acro flights.
10. How the logbook's data would ever be admitted to training: coverage, selection bias, time-gating, and the separate approval step.
11. Relationship to the existing local IGC import (`scripts/import_igc.py`, `igc_files/<pilot>/`): the logbook is a separate product; no migration is decided.

## 6. Next action

Foundational architecture decisions were approved 2026-12-07 and are recorded in `design/pilot_logbook_architecture.md` (not implemented, not technically validated). The next task is technical research and stack feasibility evaluation, then a staged implementation plan (dependencies, acceptance criteria, tests, rollback) for Fabian's approval. No implementation before that approval. See TODO 5 (cross-reference TODO 32).

## 7. Record

- 2026-12-07 — product design decisions 1–15 approved by Fabian; documentation-only update (this file, DECISIONS.md, PLANS.md, TODO.md, CLAUDE.md). No code, configuration, workflow, SPEC.md or data change.
- 2026-12-07 — foundational architecture decisions 1–15 approved; see `design/pilot_logbook_architecture.md`. Product decisions above are unchanged.
