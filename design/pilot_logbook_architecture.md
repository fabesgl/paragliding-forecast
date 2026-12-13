# Pilot logbook — foundational architecture decisions

Status: **15 foundational architecture decisions and a second round of technical selections and a staged development sequence, and final product-scope decisions 14.2 to 14.5, approved by Fabian 2026-12-07. Documentation only. NOT implemented. Stage 1 technical feasibility testing (laptop, synthetic data) was run on 2026-12-12 and CLOSED WITH CONDITIONS (section 10); technologies it did not exercise remain NOT technically validated (section 10.2).** No repository, software, service or integration exists or is authorised by this document. **Stage 2 is proposed in section 11 and is NOT authorised.** Product decisions are in `design/pilot_logbook.md` and are unchanged. **Where section 3 (technical selections) conflicts with section 1, section 3 supersedes it; section 4 lists every revision.**

"Approved" below means the direction is chosen. Every named technology is a **selection to be validated** (section 3), not a proven fit, except where section 10.2 records a practical Stage 1 test (and then only on the laptop, with synthetic data, within the stated limits). Where a decision says "undecided", it is.

## 1. Approved architecture decisions

### 1. Independent repositories
- The existing `paragliding-forecast` repository stays unchanged.
- A separate private `paragliding-logbook` repository will hold the future implementation.
- A separate `paragliding-instruments` repository when required.
- One integrated application from the pilot's point of view; independent development, testing, maintenance and deployment underneath.
- No repository is created by this task.

### 2. Application format
- Mobile-first Progressive Web App (PWA) during initial development.
- Installable Android and iOS applications are the long-term objective.
- Maximise frontend and backend reuse.
- Evaluate Capacitor and suitable alternatives before any native packaging. *(Revised 2026-12-07: PWA only initially; native applications deferred; see sections 3 and 4.)*
- Flight instruments may need dedicated native functionality and independent safety testing.

### 3. Database
- PostgreSQL with PostGIS for the server-side logbook database.
- SQLite is the preferred candidate for future offline mobile storage. *(Offline functionality is deferred 2026-12-07, so no offline storage is built initially; SQLite stays a future candidate, not rejected.)*
- Existing forecasting databases are unchanged.
- Validate performance, compatibility and resource requirements before implementation.

### 4. Raw flight storage
- Original, unmodified IGC files are stored separately from PostgreSQL.
- PostgreSQL holds structured flight measurements, metadata, feedback and file references.
- Private storage, coordinated backups, integrity verification and deletion procedures.
- The ability to reprocess original files is preserved.

### 5. Authentication
- Established, open-source, self-hosted authentication software.
- One pilot account across the whole platform.
- Self-service registration, email verification, password recovery, passkeys and two-factor authentication.
- No compulsory dependence on external identity providers.
- The specific software is **undecided**. *(Resolved 2026-12-07: Keycloak, subject to validation; see section 3.)*

### 6. Backend
- Python with FastAPI; controlled application programming interfaces.
- Evaluate reusing existing IGC processing logic **without modifying the forecasting repository and without creating runtime dependencies on it**.
- Check compatibility and resource requirements before implementation.

### 7. Infrastructure
- Docker Compose with independently managed application, backend, database and authentication services.
- Persistent private storage.
- Resource limits that protect existing forecasting and weather collection.
- Develop on Fabian's laptop, migrate later to his self-hosted server.
- Kubernetes deferred until a need is demonstrated.

### 8. Frontend and branding
- React with TypeScript; mobile-first responsive design.
- Shared design system across forecasting, logbook and flight instruments: typography, colours, icons, navigation, components.
- Flight instrument displays prioritise visibility, readability and safety-critical information.
- The existing forecast dashboard stays unchanged until an integration is separately approved.

### 9. Mapping
- Open-source mapping software; self-hosted map infrastructure where practical; consistent style across the platform.
- Future offline map capability.
- No compulsory dependence on expensive commercial map services.
- Software, data providers, licences, attribution and storage needs are evaluated before implementation.
- *(Revised 2026-12-07: all mapping functionality and infrastructure are deferred; the long-term goal above is kept; see sections 3 to 5.)*

### 10. Background processing
- An independent background processing service for flight imports, classification, statistics, weather associations and progression calculations.
- Persistent task tracking, failure recovery and safe retries.
- Resource limits protecting forecasting operations.
- Start with the simplest reliable architecture. The processing framework is **undecided**. *(Resolved 2026-12-07: Procrastinate on PostgreSQL, subject to validation; see section 3.)*

### 11. Offline functionality
- Progressive offline support: previously downloaded forecasts and flight records; offline feedback entry; queued IGC uploads; synchronisation when connectivity returns.
- Original forecast issue times and outdated-forecast status are clearly displayed.
- Full offline navigation and recording remain future instrument features.
- *(Revised 2026-12-07: the initial logbook is online-only; offline functionality is deferred and its implementation stage is unresolved; see sections 3 to 5.)*

### 12. Backup and recovery
- Automated encrypted backups to an independent location.
- Database and original flight files backed up in a coordinated way.
- Integrity checks and periodic recovery tests.
- Forecasting and logbook have independent recovery procedures.
- Retention and deletion policies respect pilot privacy and data ownership.
- Backup frequency, storage requirements and recovery objectives are **undecided**.

### 13. Forecasting integration
- Controlled, independently tested interfaces.
- Forecasting to logbook: approved forecasts, historical weather and validated weather patterns.
- Logbook to forecasting: separately approved flight measurements and pilot feedback.
- Minimum necessary access permissions.
- **The logbook has no access to modify forecasting rules, model settings, raw archives or operational databases.**
- Synthetic test data initially.
- **No live integration and no model-training connection without separate approval and validation.**
- Historical weather information must never leak into time-gated forecast inputs.

### 14. Security and monitoring
- Encrypted connections; protected private data; strict pilot-account isolation; restricted service permissions.
- CPU, memory and storage monitoring; alerts for service failure, backup failure and security events.
- Dependency vulnerability checks and security updates.
- Operational logs must not expose pilot identities, tracks or credentials.
- Forecasting resources are protected against increased logbook demand.

### 15. Development environments
- Separate development, staging and production environments, introduced progressively; only development infrastructure initially.
- Independent credentials, databases and storage per environment; synthetic development data.
- No production pilot data is copied into development without authorisation and privacy controls.
- Automated release tests and tested rollback procedures.

## 2. Approved architecture versus unresolved detail

| Approved (direction) | Unresolved (decide after research) |
|---|---|
| Separate repositories; one integrated pilot experience | Repository layout, shared design-system packaging |
| PWA first; native apps long-term | Capacitor or alternative; native scope for instruments |
| PostgreSQL + PostGIS; SQLite candidate for offline | Schema, storage design, sync design, offline storage choice |
| Original IGC files outside the database | File store technology, naming, checksums, layout |
| Open-source self-hosted authentication | The specific software; passkey and 2FA support in it |
| Python + FastAPI | IGC logic reuse method; library choices |
| Docker Compose, laptop first | Resource limits, isolation from forecasting on the laptop, server migration |
| React + TypeScript; shared design system | Design system content; framework tooling |
| Open-source, self-hosted-where-practical mapping | Software, tile and data providers, licences, storage |
| Independent background processing with task tracking | Processing framework |
| Progressive offline support | Sync and conflict handling; how outdated forecasts are flagged |
| Encrypted, independent, tested backups | Frequency, storage, recovery objectives |
| Controlled interfaces to forecasting, synthetic data first | Interface contracts; admission of logbook data to training |
| Security and monitoring principles | Concrete tooling, alert routing, thresholds |
| Dev, staging, production; dev only at first | Staging and production triggers; release test and rollback detail |

Product-level open questions (scale wording, XContest integration, legal terms, duplicate detection, classification validation and the rest) stay in `design/pilot_logbook.md` section 5.


*The table above is the first round (decisions 1–15). The second round (sections 3 to 7) resolves several of its "unresolved" cells; section 4 says which.*

## 3. Technical selections (approved 2026-12-07, second round)

*Validation status after Stage 1 (2026-12-13) is in section 10.2; the selections below are unchanged. Where a selection was refined by Stage 1 decisions, the line carries a pointer.*

All of these are **approved architectural directions, subject to technical validation**. None is implemented or experimentally validated. Numbering follows Fabian's list.

### 1.1 Authentication
- Keycloak, self-hosted.
- Self-service registration, email verification, password recovery, passkeys and two-factor authentication.

### 2.1 Database infrastructure
- One PostgreSQL instance per environment.
- Separate logbook and Keycloak databases with restricted credentials.
- PostGIS enabled for the logbook database.

### 2.2 Database structure
- Linked relational tables.
- Preserve historical pilot experience, equipment and flight provenance.
- The detailed schema is **outstanding**.

### 3.1 Original flight storage
- Private persistent filesystem storage.
- Original IGC files preserved unchanged.
- SHA-256 integrity checks.
- Relative file references.
- A modular storage interface, so object storage can replace it later if justified.

### 3.2 Flight processing
- Reuse suitable existing forecasting-project flight-processing logic where justified.
- Licensing, accuracy, security and performance are validated independently.
- No runtime dependency on the forecasting repository; no change to existing forecasting code.
- The specific parser selection is **unresolved**. *(Stage 1, 2026-12-13: aerofiles 1.5.6 adopted provisionally with Altura-owned validation and analysis; see section 10.4.)*

### 4.1 Backend
- Python, FastAPI, SQLAlchemy, Psycopg 3, Alembic, Pydantic, GeoAlchemy2.

### 5.1 Background processing
- Procrastinate, using PostgreSQL.
- Persistent task tracking, safe retries and failure recovery.
- An independently resource-limited worker.
- Initially one flight at a time, subject to validation.

### 6.1 Frontend
- React, TypeScript, Vite, React Router, TanStack Query, Vite PWA, CSS Modules.
- Mobile-first responsive design.

### 7.1 and 7.2 Mapping (revised)
- All mapping functionality and infrastructure are **deferred**.
- Geographical coordinates and original flight tracks are preserved.
- MapLibre and Protomaps are future candidates only. No mapping dependencies are installed initially.
- PostgreSQL with PostGIS remains approved.

### 8.1 Offline functionality (revised)
- The initial logbook is **online-only**.
- Offline flight records, uploads, feedback and synchronisation are deferred.
- The installable Progressive Web App architecture is retained.
- Failed submissions caused by lost connectivity are clearly communicated to the pilot.

### 9.1 Native mobile applications (revised)
- Progressive Web App only initially. Native Android and iOS applications are deferred.
- Capacitor is a future candidate, not an initial dependency.

### 10.1 Infrastructure
- Independent Docker Compose deployment with separate networks, storage and credentials.
- CPU, memory and storage monitoring. Resource limits are determined by measurement.
- Forecasting and weather collection operations are protected.
- Developed on Fabian's Ubuntu laptop; future migration to a dedicated self-hosted server stays possible.
- No Kubernetes initially. No Raspberry Pi processing.

### 11.1 Security
- OWASP Application Security Verification Standard (ASVS) as the security reference.
- Strict pilot-account isolation; encrypted connections; restricted permissions.
- Secure file-upload validation and processing limits.
- Dependency vulnerability checks.
- No private pilot information, flight tracks or credentials in operational logs.
- Automated security testing and independent review before public release.

### 12.1 Backup and recovery
- PostgreSQL native backup tools, including `pg_dump`.
- Restic for encrypted backups.
- Database and original flight-file backups coordinated.
- Independent backup storage, verified restoration procedures, and an additional off-site backup before any real pilot data is accepted.
- Backup frequency, retention, storage destination and recovery targets are **unresolved**. *(Stage 1, 2026-12-13: frequency, retention, storage approach and the data-loss target approved; see section 10.5. A recovery-time target and the destinations remain open.)*

### 13.1 Testing and integration
- Independent logbook development; synthetic test data initially.
- Pytest, Vitest and Playwright as preferred testing tools, subject to validation.
- Automated tests and measurable acceptance criteria throughout.
- No live forecasting integration and no model-training connection. The ability to integrate later is preserved without building it now.

### 14.2 to 14.5 Product-scope decisions (final round, approved 2026-12-07)
These are product decisions that fix the scope and placement of features; they are recorded in full in `design/pilot_logbook.md` (sections 2.3, 2.8, 2.11, 2.13, 2.14).

- **14.2 Flight classification.** Manual XC and acro classification is available during initial flight logging. Automatic classification is implemented in Stage 7, after the flight measurements are validated. Pilots confirm or correct automatic classifications; uncertain, unconfirmed flights stay uncategorised; inferred and pilot-confirmed classifications stay distinguishable; no inferred classification enters forecasting training without separate validation and approval.
- **14.3 Flight sharing.** Public flight sharing, public profiles and revocable sharing links are deferred until after the initial release. Records stay private by default. Data export stays in the initial release.
- **14.4 Commercial model and data contribution.** Free access initially, while the product is validated; the long-term intention is a monthly subscription. Pricing, subscription features and commercial release timing are undecided. Commercial terms are separate from data-contribution agreements. A versioned data-contribution agreement is part of Stage 3 registration, with the version and acceptance date recorded, and the data use is explained before registration. Individual feedback stays optional. A legal and privacy review is required before real pilot registrations. The permission does not independently authorise model training. Payment processing and subscription management are deferred; no payment infrastructure is installed or integrated initially. The logbook is not described as permanently free in exchange for data. **Unresolved:** whether data contribution stays mandatory for future paying subscribers.
- **14.5 XContest integration.** All XContest integration is deferred until after the initial release. Pilots can upload their IGC files to both platforms independently. A future integration needs an officially authorised method and explicit pilot permission. XContest passwords are never stored and flights are never fetched automatically. The availability of an authorised integration is **unverified**.

## 4. Revisions to the first round

The second round supersedes these first-round statements. Everything else in section 1 stands.

| First round (section 1) | Revised 2026-12-07 |
|---|---|
| 2. Evaluate Capacitor before native packaging | PWA only initially; native apps deferred; Capacitor a future candidate (9.1) |
| 3. SQLite the preferred candidate for offline storage | Offline is deferred, so nothing is built; SQLite remains a future candidate (8.1) |
| 5. Authentication software undecided | Keycloak, subject to validation (1.1) |
| 6. Evaluate reusing IGC logic | Reuse where justified, validated independently; parser unresolved (3.2) |
| 7. Docker Compose, laptop first | Refined: separate networks, storage and credentials; no Raspberry Pi processing (10.1) |
| 9. Open-source self-hosted mapping | All mapping deferred; candidates only; PostGIS kept (7.1, 7.2) |
| 10. Processing framework undecided | Procrastinate on PostgreSQL (5.1) |
| 11. Progressive offline support | Online-only initially; installable PWA kept (8.1) |
| 12. Backup tools not named | `pg_dump` and Restic named; frequency, retention and targets still unresolved (12.1) |
| Product 2.3: optional simultaneous XContest submission, Conditional | All XContest integration deferred beyond the initial release (14.5) |
| Product 2.8: data permission is a condition of the free logbook | Free initially; subscription intended; versioned agreement at registration; not described as permanently free; permission does not authorise training (14.4) |
| Product 2.11: automatic classification, no stage | Manual from first logging; automatic in Stage 7 (14.2) |
| Product 2.13: optional sharing with revocable links | Public sharing, profiles and links deferred beyond the initial release; private by default (14.3) |
| 3.2: parser unresolved (second round) | aerofiles 1.5.6 provisionally, with Altura-owned validation and analysis; subject to real instrument testing (Stage 1 closure, section 10.4) |
| 12.1: frequency, retention, storage destination and targets unresolved | Nightly local and off-site; 7 daily / 4 weekly / 3 monthly subject to review; independent local physical plus off-site storage; 24-hour data-loss target; streaming encrypted dumps subject to validation (Stage 1 closure, section 10.5) |

The long-term goals of mapping, offline use and native applications are **not removed**. Their implementation stage is **unresolved**.

## 5. Deferred from the initial implementation

Excluded from the initial implementation. Product requirements already approved in `design/pilot_logbook.md` keep their status there; nothing here removes them.

| Deferred | Status and note |
|---|---|
| Maps and terrain visualisation | Long-term goal kept; stage unresolved |
| Offline functionality | Long-term goal kept; stage unresolved |
| Native mobile applications | Long-term objective kept; stage unresolved |
| Live forecasting integration | Needs separate approval and validation |
| Weather replay | Approved, Dependent on the validated data foundation (TODO 25) |
| Weather-adjusted pilot progression | Approved, Dependent on validated weather methodology |
| Any XContest integration | Deferred until after the initial release; officially authorised method and pilot permission needed, availability unverified; no stored passwords, no automatic fetching |
| Public flight sharing, public profiles, revocable sharing links | Deferred until after the initial release; records private by default |
| Payment processing and subscription management | Deferred until the core product is validated; no payment infrastructure initially |
| Pilot comparisons | Deferred, not scheduled |
| Flight instruments and navigation | Deferred; independent safety validation needed |

**Placement of features the first sequence left open (decisions 14.2 to 14.4):** manual classification from first flight logging (proposed: Stage 5); automatic classification in Stage 7; the versioned data-contribution agreement in Stage 3. Sharing and XContest are deferred beyond the initial release, and their later schedule is **unresolved**.

## 6. Approved development sequence

The order is approved. The detailed requirements below are **proposed only**, subject to the feasibility findings and Fabian's approval of each stage. **No numerical threshold appears here: thresholds come from Stage 1 measurements and are not assumed.**

1. Technical feasibility testing and laptop resource assessment.
2. Independent repository and Docker infrastructure.
3. Authentication and pilot accounts.
4. Database structure, pilot profiles and glider registration.
5. Individual IGC uploads and validated flight statistics.
6. Bulk historical flight imports and duplicate detection.
7. Flight history and personal statistics.
8. Pilot feedback and non-flying-day records.
9. Data export, deletion and backup recovery.
10. Security, performance and mobile usability validation.
11. Controlled pilot testing before public release.

**Security, privacy, data integrity and testing apply from the first stage.** Stage 10 is the point of independent validation and review, not the first time they are considered.

| Stage | Proposed dependencies | Proposed acceptance criteria | Testing | Rollback |
|---|---|---|---|---|
| 1 | This record approved; Fabian authorises Stage 1 (given step by step; **CLOSED WITH CONDITIONS 2026-12-13**, section 10) | Laptop headroom measured and recorded; licence, maintenance status and version compatibility of each selected component checked; Keycloak footprint measured; flight-processing candidates compared; forecasting and weather collection shown unaffected under concurrent load | Resource measurement; isolation and concurrent-workload test | Nothing deployed: remove test containers and volumes |
| 2 | Stage 1 findings approved | Repository exists; stack builds from a clean checkout; separate networks, storage and credentials; resource limits set from Stage 1 measurements | Clean build; network and credential isolation checks | Remove the stack and its volumes; forecasting repository untouched |
| 3 | Stage 2; data-contribution agreement text drafted; legal and privacy review before real registrations | Registration, email verification, recovery, passkeys and two-factor work end to end; accounts isolated; the versioned data-contribution agreement is explained before registration and its version and acceptance date are recorded per account, separate from any commercial terms | Playwright flows; cross-account access tests; agreement version and date recorded | Restore the Keycloak realm export; remove the stack |
| 4 | Stage 3; schema design approved | Experience, equipment and provenance preserved per flight, not only the current profile; separate databases with restricted credentials | Schema and migration tests | Alembic downgrade; restore from backup |
| 5 | Stage 4; parser provisionally selected in Stage 1 (aerofiles) and confirmed by real instrument compatibility testing (C7); upload limits defined and validated (C6) | Originals stored unchanged, SHA-256 verified; statistics validated against reference values; upload validation works; failed tasks retry safely; manual XC or acro classification available (or the flight stays uncategorised) | Parser accuracy against references; malformed and hostile files; failure injection | Delete records by id; worker switched off; originals kept until verified |
| 6 | Stage 5; duplicate rule and double-counting rule defined and approved | Duplicates detected across devices and formats; provenance recorded; historical imports kept distinct from feedback | Duplicate cases across devices and formats | Undo a whole import batch |
| 7 | Stage 5 and 6; classification method defined; flight measurements validated | Per-pilot history and statistics; accounts isolated; automatic classification of obvious XC and acro flights, pilot confirm or correct, uncertain flights uncategorised, inferred and confirmed labels distinguishable | Statistics checks; isolation tests; classification checked against pilot-confirmed labels | Switch automatic classification off, keeping manual and confirmed labels; revert the release |
| 8 | Stage 4; scale wording approved | Short optional form; absent flights never interpreted as unflyable days | Form tests; stored-value checks | Alembic downgrade; revert the release |
| 9 | Stage 5; backup requirements defined (approved 2026-12-13, section 10.5) | Export is complete (export is part of the initial release); deletion works, including original files, per the approved policy; restoration works from an independent backup | Full restore drill; export and deletion checks | Keep the previous backup until the restore is verified |
| 10 | Stages 1–9 | ASVS review passed; dependency scan reviewed under the risk-based policy (no unassessed or unaccepted reachable CRITICAL or HIGH finding; C17); performance within the measured limits; mobile usability checked | Automated security tests; independent review; load tests; device tests | Block release; fix; retest |
| 11 | Stage 10; legal and privacy review; off-site backup in place | Invited pilots only; no data loss; issues triaged | Staged rollout with monitoring | Withdraw access; restore from backup |

These are **proposals, not agreed criteria**. Stage 1 is closed (section 10); the carried-forward conditions C1-C17 (10.8) are additional requirements on the stages named there; the detailed Stage 2 proposal is in section 11.

## 7. Outstanding validation and design work (status after Stage 1, 2026-12-13)

**Addressed by Stage 1, with conditions (section 10; laptop and synthetic data only):** laptop resource availability; licensing, maintenance status and version compatibility of the tested components; Keycloak feasibility and footprint; flight-processing library selection and accuracy (synthetic data); duplicate-detection approach across devices and formats (approach approved, thresholds open); backup and recovery feasibility, frequency, retention and targets (approved with open items); resource isolation and concurrent workload testing (laptop).

**Still outstanding (nothing here has been measured or decided unless stated):**
- Everything in the condition register (10.8), by stage.
- Detailed database schema (Stage 4).
- Lifetime flight-hour reconciliation.
- Automatic XC and acro classification methodology and its validation (Stage 7).
- Pricing, subscription features and commercial release timing.
- Whether data contribution stays mandatory for future paying subscribers.
- Wording of the versioned data-contribution agreement.
- Whether an officially authorised XContest integration exists (unverified), and the schedule for XContest integration and public sharing after the initial release.
- Pilot feedback scale definitions.
- Backup: recovery-time target, off-site destination, physical device, alert mail route, retention privacy review, orphan-file policy, streaming validation (10.5).
- Security and privacy requirements; legal terms and consent.
- Still open from the first round: shared design-system packaging, interface contracts with forecasting, how data would ever be admitted to training, staging and production triggers, alert routing detail.

Product-level open questions stay in `design/pilot_logbook.md` section 5.

## 8. What this document does not authorise

Creating repositories, installing software or any payment infrastructure, writing code, running services, using real pilot data or credential files, **starting Stage 2** (Stage 1 is closed; Stage 2 is only proposed, section 11, and needs Fabian's separate approval), any live integration with forecasting, any change to the forecast dashboard, forecasting code, configuration, tests, workflows, databases or weather collection, or any change to scientific methodology, safety limits or benchmarks. Protected ERA5 files and services are untouched. Existing forecasting priorities are unaffected. Stage 2 needs Fabian's separate approval. The forecasting IGC parser is not to be modified; its reported defects need a separately authorised impact assessment (10.4).

## 9. Record

- 2026-12-07 — decisions 1–15 approved by Fabian; documentation-only update (this file, `design/pilot_logbook.md` cross-reference, DECISIONS.md, PLANS.md, TODO.md, CLAUDE.md). Not implemented, not technically validated. Committed as `5ef87ee`.
- 2026-12-07 — second round approved by Fabian: technical selections (section 3), revisions (section 4), deferred scope (section 5), development sequence (section 6) and outstanding validation (section 7). Documentation only; this file, `design/pilot_logbook.md`, PLANS.md, DECISIONS.md, TODO.md (item 5) and CLAUDE.md. Not implemented, not validated, not committed. The next action is Stage 1, which is **not authorised** by this record.
- 2026-12-07 — final product-scope decisions 14.2 (classification), 14.3 (sharing), 14.4 (commercial model and data contribution) and 14.5 (XContest) approved; recorded in section 3 and in `design/pilot_logbook.md`. They place classification (manual from first logging, automatic in Stage 7), the data-contribution agreement (Stage 3) and export, and defer sharing, XContest and payments beyond the initial release. Documentation only; Stage 1 still **not authorised**.
- 2026-12-13 — **Stage 1 CLOSED WITH CONDITIONS (Fabian's approval).** Flight-processing decisions 1-8 (section 10.4) and backup decisions 1-8 (10.5) approved; conditions C1-C17 carried to named stages (10.8); real-pilot-data gate (10.9); Stage 2 proposed (section 11), **not authorised**. Documentation only: this file, `design/pilot_logbook.md`, DECISIONS.md, PLANS.md, TODO.md (item 5), CLAUDE.md, MILESTONES.md. No code, repository, software, service, forecasting or data change. Not committed.

## 10. Stage 1 closure (recorded 2026-12-13)

### 10.1 Outcome

**Stage 1 (technical feasibility testing and laptop resource assessment) is CLOSED WITH CONDITIONS, approved by Fabian (recorded 2026-12-13).** The conditions in 10.8 are carried forward; none is waived. The selected architecture is retained: independent Docker Compose infrastructure; PostgreSQL and PostGIS; Keycloak; Procrastinate and Psycopg; aerofiles with Altura-owned validation and flight analysis; private original-file storage with SHA-256 verification; Restic encrypted backups; and the previously approved backend and frontend selections (section 3).

What the evidence is, and is not:
- **Laptop only** (Ryzen AI 7 350, 16 threads, 22 GiB RAM, one NVMe about 85-92 % full, Ubuntu, Linux 7.0.0-48, Docker 29.10.1, Python 3.14.4). It is **not** the desktop reference platform (Ryzen 7 7800X3D, 8 cores / 16 threads, 32 GB DDR5, Ubuntu planned). Every limit and throughput figure is provisional.
- **Synthetic data and synthetic credentials only.** No real pilot data and no real instrument files were used.
- Steps 3 to 7 ran on 2026-12-12 (image and scanner preparation 2026-12-07). Evidence: `~/projects/altura/logbook/feasibility/` (`postgis/`, `keycloak/`, `igc/`, `backup/`, `combined/`, `combined/followup/REPORT2.md`, each with `results/`). **That directory is not under version control and is not backed up by any logbook mechanism.** Preserving it is a Stage 2 task (11.1, item 9). It was reduced to 196 MB by the 2026-12-13 housekeeping (10.7).
- **Record correction.** Sections 6 and 8 and the TODO said Stage 1 was "not authorised". The steps were in fact run on Fabian's step-by-step instructions in Claude Code sessions, and these documents were not updated at the time. No document records the individual step approvals; this section corrects the status, not the history.

Stage 1 acceptance criteria (section 6, row 1) against the outcome:

| Criterion | Outcome |
|---|---|
| Laptop headroom measured and recorded | **Met** (laptop only). Baseline: CPU busy 10-13 %, MemAvailable 14.6-15.1 GiB, swap about 7 MiB. |
| Licence, maintenance status and version compatibility checked | **Met for the tested components** (10.2). **Not done** for the untested selections. |
| Keycloak footprint measured | **Met.** Idle 451 MiB and about 2 % of one core; 564 MiB peak during a 40-login test; 20.6 s first start on an empty database. |
| Flight-processing candidates compared | **Met on synthetic data only.** No real instrument files; AL9, AL10 and the CIVL specification not obtained. |
| Forecasting and weather collection unaffected under concurrent load | **Met with conditions.** Existing-service responsiveness (dashboard, Open WebUI, SearXNG) passed in every window: 0 non-200 over 8,067 first-pass probes. The host-headroom criterion failed in some windows (external desktop file copy) and **failed during the one FreeFlightWx collection run with an unexplained cause** (10.6). |
| Rollback: remove test containers and volumes | **Not performed at closure** (stacks were stopped and retained). Performed afterwards as approved housekeeping on 2026-12-13 (10.7). |

### 10.2 Component status: practically tested versus researched but untested

**Practically tested in Stage 1 (synthetic data, laptop):**

| Component | Version tested | What was tested | Limits of the test |
|---|---|---|---|
| PostgreSQL + PostGIS | 18.7 + 3.7.0 (`postgis/postgis@sha256:50e0ff06…`; GEOS 3.15.1, PROJ 9.9.0) | Role model, privileges, row-level security, spatial accuracy against independent references, load, crash and restart, isolation (Step 3: **148 pass, 0 fail, 41 informational** in the final results view) | `ssl=off`; no TLS; one instance; laptop; 2-3 GiB limits |
| Keycloak | 26.8.2 (`quay.io/keycloak/keycloak@sha256:b12c63c2…ec43`, build 26.8.2-4, Quarkus 3.40, Java 21.0.13) | Self-registration, email verification, recovery, password, TOTP, passkeys, OIDC code + PKCE, roles, sessions, isolation, backup/restore (Step 4: **92 checks: 80 pass, 0 fail, 2 PARTIAL, 10 informational**) | **PARTIAL P06:** passkeys only with a Chromium virtual authenticator (no real device, no Safari/Firefox, no cross-device). **PARTIAL B08** (superseded for restore by Step 6, but Keycloak realm export as a second rollback path and restore under a different hostname are untested). HTTP on loopback only; mail sink instead of real SMTP; image signature not verified (build attestation only) |
| aerofiles | 1.5.6 (MIT; sdist sha256 verified; vendored, never installed) | Record decoding against the synthetic dataset (Step 5) | Date roll-over defect and no validity filtering (10.4); synthetic files only |
| Restic | 0.20.0 (binary vendored; checksum and signature verified in an isolated keyring) | Encryption, wrong-key refusal, tamper detection, coordinated backup, recovery, second key, independent copy (Step 6: **124 pass, 11 fail kept, 27 informational**) | Same disk only; no off-site; no streaming; no WAL/PITR; no power-loss test |
| Procrastinate + Psycopg | procrastinate 3.12.0, psycopg 3.3.10, psycopg-binary 3.3.10 (libpq 18.0.7), psycopg-pool 3.3.4 (all wheels, SHA-256 verified, vendored into an isolated directory) | Persistence, single-flight, retries, crash recovery, duplicates, connection loss, original integrity (P1-P8) | Stalled-job recovery is **not** provided by the library (10.8, C1); job timeouts, periodic tasks, priorities, tens of thousands of retained jobs, schema migration and `listen_notify` loss untested |
| Docker Engine / Compose | 29.10.1 | Separate networks, read-only root filesystems, dropped capabilities, cgroup limits, bounded logs | Not rootless; laptop kernel |
| Trivy | v0.77.0 | Image scans (PostGIS image: 2 CRITICAL, 126 HIGH; Keycloak image: 0 CRITICAL, 5 HIGH) with a risk-based reachability assessment (`feasibility/postgis/SECURITY_ASSESSMENT.md`, `feasibility/keycloak/SECURITY_ASSESSMENT.md`) | 90 CRITICAL/HIGH PostGIS-image findings have no available fix |
| Python | 3.14.4 | Harness and prototypes | Stage 2 decision (2026-12-13, 11.5): Python 3.14.11 inside Docker, subject to dependency compatibility testing (C14); the system Python is left unchanged. Procrastinate needs 3.11 or later |

**Researched or selected but NOT practically tested** (their status stays "approved direction, subject to validation"): FastAPI, SQLAlchemy, Alembic, Pydantic, GeoAlchemy2 (not exercised; Psycopg was exercised only through Procrastinate and the test harness); React, TypeScript, Vite, React Router, TanStack Query, Vite PWA, CSS Modules; pytest, Vitest and Playwright as project test suites (the Keycloak browser tests drove Chromium directly over the DevTools protocol); OWASP ASVS (a reference only; no ASVS review was done); TLS, a reverse proxy and HTTPS hosting; real SMTP delivery; Bitwarden; off-site backup; streaming encrypted dumps; WAL archiving and point-in-time recovery; Capacitor, MapLibre and Protomaps (deferred). Also untested: real instrument files, G-record validation, scored XC distance, hike-and-fly, tow and top-landing take-off cases, multiple flights in one file, GPX through the new path, and time-zone handling.

### 10.3 Key measurements (laptop; provisional)

| Area | Measured |
|---|---|
| Flight processing | One worker: about 11.5-12 files/s end to end (about 41 ms CPU and 30 ms database per 3.8 k-fix flight); 2 workers 20.6 files/s; worker 41 MiB cgroup, 61 MiB RSS; 245 k fixes (10.3 MB) take 2.5 s and 304 MiB; a 42 MB, 1 M-fix hostile file OOM-kills a 512 MiB worker, so the 10 MiB cap is mandatory |
| Authentication | Median login 45 ms idle, p95 82 ms; 64 simultaneous logins p95 1.85 s with 0 errors; Keycloak is CPU-bound (argon2), about 1 core per 25-30 logins/s |
| Database | Working set 1.37-1.69 GiB under combined load against a 3 GiB limit (first pass: 1.33 of 2 GiB, too tight); queries p95 1.6-4.8 ms; a saturated database tripled Keycloak login p95 (68 to 199 ms): shared instance, no CPU isolation |
| Connection budget | `max_connections=50`, 3 reserved, 47 usable. Corrected role limits: `keycloak` 22, `lb_app` 15, `lb_owner` 2, `lb_readonly` 2, plus up to 6 superuser sessions. Combined-load peak 37 of 50. The first-pass limits (30+30+5+5) were over-committed and failed the budget test |
| Backup and recovery | Coordinated backup 7-9.5 s idle, 23-44 s under load; full recovery 9-10.5 s at about 140 MB; about 95 KB repository growth per flight; Keycloak logins (password, TOTP, passkey) work after restore; data not yet in a snapshot is lost (RPO equals the backup interval) |
| Isolation | CPU and memory limits contained every burner and OOM test; existing services answered every probe; one 20-minute sustained run passed |
| Procrastinate crash recovery | A job whose worker died stays `doing` indefinitely; an application recovery loop recovered it in 6.7-8.8 s with a 6 s stall timeout |
| FreeFlightWx | One authorised collection run (1.7 s, 69 MB peak): 38 rows added, 1 bin updated, nothing lost, timer and code unchanged. One run only; provider terms could not be verified from local material |

### 10.4 Approved flight-processing decisions (recorded 2026-12-13)

1. **aerofiles is adopted provisionally**, subject to real instrument compatibility testing. The simplest alternative (fixing the in-house regex parser) stays available if the testing fails.
2. **Maximum raw data is preserved**: original recordings and extension records, subject to privacy requirements. Pilot names, glider identifiers and competition identifiers in headers are personal data and are never surfaced in logs.
3. **Flight analysis is modular and versioned.** A stored statistic records which function version produced it.
4. **The standard track distance is the WGS84 ellipsoidal horizontal track distance.** Three-dimensional distance and scored XC distance are kept separate from it and from each other. (Stage 1 evidence: 3D is about 1.4 % longer on the reference flight; spherical haversine is 0.08-0.14 % shorter than the ellipsoid; track distance is not scored XC distance.)
5. **Duplicate flights are detected by three methods together:** exact file hash, flight-record matching and track comparison. Originals are preserved, double-counting is prevented, and **uncertain matches need the pilot's confirmation.** (Stage 1 evidence: no single rule classified all five test cases; the combination of file hash, B-record hash and track overlap did. The overlap thresholds used in the test, at least 90 % of time-matched fixes within 100 m and at least 50 % time overlap, are test values, not approved thresholds.)
6. **Demonstrably invalid measurements are excluded, suspicious measurements are flagged and recording gaps are preserved as missing information.** Nothing is deleted from the original. Exclusions are counted and reported.
7. **XC and acro filtering methods are validated separately** where appropriate.
8. **Statistics distinguish recorded, calculated, estimated and externally derived values.** Calculation provenance is retained and unavailable measurements stay empty. (Stage 1 evidence: duration, altitude extremes and horizontal track are robust; cumulative gain and loss, instantaneous speed and peak climb are estimates that depend on a stated smoothing window.)

**Forecasting parser.** The forecasting IGC parser (`src/pgforecast/igc.py`) is **not modified and not to be modified under this record.** Stage 1 reported defects in it: negative pressure altitudes silently mis-read; V (2D) fixes kept and then creating false climbs; minutes of 60 or more accepted; a recording gap over 120 s cutting the flight to its longest segment; no horizontal spike handling; a quadratic `max_gain`; peak clipping on sparse tracks; and a duplicate view that misses the same flight from a second instrument. Whether stored forecast-side flight statistics are affected is **unknown**; finding out needs a read-only check of real files and a **separately authorised impact assessment** (TODO 5).

### 10.5 Approved backup and recovery decisions (recorded 2026-12-13)

1. **Independent local physical backup storage plus additional off-site encrypted backups.**
2. **Nightly local and off-site backups**, targeting no more than 24 hours of data loss in either failure scenario. (A recovery-time target is **not** approved; the Stage 1 estimate of 30-60 minutes in practice is an estimate.)
3. **Retention: 7 daily, 4 weekly, 3 monthly**, subject to privacy and legal review. (The Stage 1 report recommended 14 / 8 / 12; the approved counts replace it. Only the mechanics were tested, not these counts. Its additional rule of always keeping the newest `fsck-clean` snapshot is not covered by the approval and needs Fabian's confirmation.)
4. **Credentials:** Fabian's existing Bitwarden server on the Raspberry Pi holds administrator, infrastructure and recovery credentials, with an independent encrypted offline recovery copy. **No pilot passwords go in Bitwarden.** (Reconciliation: section 3, selection 10.1 (Infrastructure) says "No Raspberry Pi processing". Bitwarden on the Pi is credential storage only and is not logbook processing, so the two do not conflict. The Pi becomes a recovery dependency, and recovery must be tested using only the retained credentials, as Stage 1 did once.)
5. **Failure notifications go to the administrator only, by email,** with a private administration dashboard for monitoring. **No infrastructure information appears on the pilot-facing dashboard.** (The production mail route, such as the SMTP relay, is not yet chosen; for development, Stage 2 uses a local test mail service only, 11.5 decision 6.)
6. **Database dumps are streamed directly into encrypted backups**, subject to coordinated backup and restoration validation. (Stage 1 tested a staged plaintext dump, not streaming; the plaintext stage directory is the main residual risk it found. Consistency across separate snapshots must be re-designed for streaming.)
7. **Database roles and permissions are backed up; service passwords are retained separately; pilot authentication data is preserved in encrypted Keycloak backups.** (To confirm in Stage 9 design: whether role password hashes are included in the encrypted dump or excluded with `--no-role-passwords`. Either satisfies the wording provided service passwords are also held separately.)
8. **Orphan files are detected and quarantined, recovery is attempted, and permanent deletion happens only under an approved privacy and retention policy.** (Stage 1 evidence: recovery quarantines and never deletes; orphans are never auto-promoted.)

**Gate.** Independent local and off-site backups must be **operational and recovery-tested before any real pilot data is accepted** (10.9).

### 10.6 Failed, partial and not-tested records (preserved; none converted to a pass)

- **Step 3:** 0 fail in the final results view.
- **Step 4:** 0 fail; **2 PARTIAL** (P06 passkey scope, B08 backup scope), see 10.2.
- **Step 5:** every candidate was recorded as it behaved. The existing Altura parser failed negative altitudes, V fixes and recording gaps; aerofiles failed date roll-over on any backward step and validity filtering; libigc failed coordinate validation and take-off detection. Test-design corrections are in `igc/results/CORRECTIONS.md`.
- **Step 6:** 11 FAIL records kept in `backup/results/runs.jsonl`. Ten are harness or test-design errors, each fixed and rerun to PASS (F01, F06, B02, B04 twice, B05, C05, I01, I04, R04); the eleventh, **Z02**, failed because another session edited the forecasting repository during the run (restated as Z02b). F12 was also found too weak and strengthened (no FAIL record).
- **Step 7:** `combined/results/runs.jsonl` holds 747 records: **512 PASS, 43 FAIL, 192 INFO.** The reports state 28 first-pass and 14 follow-up FAILs; the raw file shows one more than their sum, which was not reconciled. The substantive failures, all kept:
  - first-pass connection budget did not fit (48 of 47 usable slots);
  - 2 GiB database memory too tight;
  - the **I2c disk-exhaustion incident** (10.8, C16);
  - prototype validation accepted truncated, unsupported-record and invalid-coordinate files;
  - **follow-up A2 FAIL** during the FreeFlightWx run (10.8, C15);
  - **F1.timer_unchanged FAIL** (explained: systemd redraws the randomised next-elapse time; configuration and files were unchanged).
  The remainder are harness or criterion errors, each corrected and rerun (`combined/CORRECTIONS.md`, entries 1-24).
- **Not tested at all:** power loss, off-site backup, streaming backup, WAL/PITR, TLS, scale beyond about 5 k flights and 40 pilots, a multi-day soak, the desktop, and real instrument files.

### 10.7 State of the Stage 1 environment (housekeeping completed 2026-12-13)

Closure was recorded with all feasibility stacks stopped and retained. Fabian then approved a feasibility cleanup, executed on 2026-12-13 with exact-path and explicitly named Docker deletions only (no global prune). **Outcome:** about 18.3 GB of free space recovered on `/` (145.19 GB to 163.51 GB; includes about 5.9 GB of Docker volumes); the feasibility tree reduced from about 12 GB to 196 MB. Verified read-only after the cleanup: no `altura-logbook-feas*` container, volume or network remains. Existing services (`open-webui`, `searxng`, `open-terminal`, forecast dashboard) were not touched.
- **Contents of the deletion, the Docker objects removed, what was retained and the regeneration command for the synthetic datasets are recorded once, in `~/projects/altura/logbook/feasibility/CLEANUP_MANIFEST.md`** (per-file list: `CLEANUP_MANIFEST.files.tsv.gz`). They are not repeated here.
- **Retained:** all reports, every `results/` tree including all failed records, scripts, harnesses, generators, configs, vendored packages, `igc/dataset`. The pinned images remain in the local Docker store and can be retrieved by digest (`postgis/postgis@sha256:50e0ff06…`, `quay.io/keycloak/keycloak@sha256:b12c63c2…ec43`; the locally built `altura-keycloak-feas:26.8.2-pg` 743d2796de40 and Trivy 6c905f47039c are also kept). The image archives (`scanner/images/*.tar`) were deleted; the earlier reference to saved archives is obsolete.
- **Unintended deletion:** two archive checksum files, `scanner/images/keycloak-26.8.2.tar.sha256` and `scanner/images/postgis-18-3.7.tar.sha256`, were removed by mistake. Their contents are not recorded in any retained file and were not reconstructed. Image identity rests on the digests above.
- **Consequence:** the Trivy and Java vulnerability database caches were deleted; the per-digest vulnerability record in Stage 2 (11.1 item 8) needs a database re-download, which needs network access and Fabian's approval.
- Per the manifest, the earlier leftovers (test databases, unbounded-log containers, plaintext synthetic dumps with synthetic signing keys, stale `.part` files, the `lb_combined` cluster) lived in the removed containers, volumes and work directories. The Stage 1 conditions are unchanged by the cleanup: the deleted test state is regenerable, the failed-test records and measurements are retained, and every condition in 10.8 stays open.
- The `~/projects/altura/logbook/` tree is not in any repository yet (11.5, decision 2; `feasibility/` will stay excluded).

### 10.8 Conditions carried forward (register)

Each condition is assigned to the earliest stage that must satisfy it. A stage's acceptance cannot be declared while its conditions are open. Stage numbers are those of section 6 (unchanged).

| # | Condition | Carried to | What must be shown |
|---|---|---|---|
| C1 | Application-owned stalled-job recovery and idempotent processing | Stage 5 (reused in 6) | Recovery loop and a single-transaction, at-least-once-safe result; crash at every pipeline stage leaves exactly one flight (Stage 1 P4, P6 as the template) |
| C2 | Tested database connection budget and matching pool limits | Stage 2 (role limits); Stages 4-5 (pool sizes in code) | Role limits and application pool sizes agree with `max_connections`; limit enforcement and combined-load test repeated |
| C3 | Mandatory bounded container logging, disk protection and monitoring | Stage 2 (logging, disk guard, host-protection monitoring); Stage 9 (backup alerts); Stage 10 (full validation) | A check fails the build if any container has unbounded logs; free-space gate in front of every heavy operation; alerting reaches the administrator only |
| C4 | Provisional resource limits from laptop measurements | Stage 2 | Limits live in per-platform profile files and are labelled provisional |
| C5 | Resource-limit revalidation on the desktop | Stage 2 if built on the desktop; otherwise before Stage 4 load assumptions and again in Stage 10 | Limits, throughput and the Keycloak CPU knee re-measured; swap and `vm.swappiness` set deliberately |
| C6 | Upload size and worker processing limits (provisional: 10 MiB cap, at most 250 k fixes, 512 MiB / 1 CPU worker, job timeout) | Stage 5 | Validated with real files under the worker limits; hostile-file tests rerun |
| C7 | Real instrument compatibility and the current IGC specification | Stage 5 (gate before the parser is accepted) | Specification AL9, AL10 and the CIVL S7H document obtained **by Fabian** (fai.org refuses automated download) and checked; consented, anonymised files from at least 5 instrument or app types |
| C8 | Altura-owned flight-data validation and independently tested statistics | Stage 5 (validation, measurements); Stage 7 (history and statistics) | Statistics checked against independent reference values; the Stage 1 synthetic dataset kept as the regression suite; prototype normalisation replaced by tested code |
| C9 | Job timeout, retention and monitoring design | Stage 5 (timeouts, retention job); Stage 10 (load) | Timeouts abort a job safely; a retention job bounds `pc` tables; alerts on stalled, failed and aged jobs |
| C10 | Encrypted streaming backup validation | Stage 9 | Streaming dump into Restic restored and verified; cross-snapshot consistency re-designed |
| C11 | Coordinated backup consistency during file deletion and replacement | Stage 9 (also 5-6 for batch undo) | Stage 1 proved the order "database first, files second" only for files that are added and never removed; deletion and replacement need their own design and tests |
| C12 | Physical off-site recovery testing | Stage 9 (blocks Stage 11 and any real data) | Full recovery from the off-site copy alone, using only retained credentials |
| C13 | Production HTTPS, hostname, passkey and authentication security | Stage 3; Stage 10 | Hostname chosen and recorded **before any pilot registers a passkey** (passkeys bind to it); Keycloak always sets `Secure` cookies, so HTTPS is required; the Keycloak hardening list (`feasibility/keycloak/SECURITY_ASSESSMENT.md`, residual risks 1-7) closed or accepted in writing; ASVS review in Stage 10 |
| C14 | Outstanding dependency compatibility and integration testing | Stages 2-5, as each component enters the application | FastAPI, SQLAlchemy, Alembic, Pydantic, GeoAlchemy2 with Psycopg and PostGIS; deployment Python version; frontend toolchain |
| C15 | Unexplained memory pressure during concurrent FreeFlightWx collection | Stage 2 (recheck on the build platform); Stage 10 | Repeat the baseline and a concurrent window with a control run (stack stopped) to separate cause. Stage 1 facts: A2 FAIL (PSI memory full 1.1 % against a limit of 1 %; swap +108 MiB) while 19.7 GiB of host disk reads came from outside the logbook; separately, the kernel swapped about 0.9 GiB of Open WebUI with 16 GiB available. Neither is attributed |
| C16 | Previous disk exhaustion incident and its observed effects | Stage 2 | Guards in 11.1 item 5. Incident: an uncapped container log filled the root filesystem (73 GiB to 0 in 78 s, 1-2 minutes full); about 25,500 rsyslog write failures, 2 desktop settings write failures and 1 indexer failure; no PostgreSQL or Keycloak error; no logbook data lost |
| C17 | Risk-based vulnerability management, not automatic rejection on severity counts | Stage 2 (per-digest record); Stage 10 | Every CRITICAL and HIGH finding is assessed for reachability and recorded; the Stage 10 criterion "dependency scan clean" is read as "no unassessed or unaccepted reachable finding" (see section 6, row 10) |

### 10.9 Gate before any real pilot data

No real pilot account, IGC file or feedback is accepted until **all** of the following are true: independent local and off-site encrypted backups are operational; a full recovery from each has been tested using only retained credentials (C12); the legal and privacy review is complete; the retention, deletion and orphan policy is approved; the versioned data-contribution agreement exists. In the approved sequence, Stage 3 (accounts) comes before Stage 9 (backup recovery). **The sequence is not changed:** Stages 3 to 8 are built and tested on synthetic and test accounts, and the gate applies to the data, not to the order. Fabian decided that backup implementation is **not** brought forward: it stays in Stage 9 (11.5, decision 7).

## 11. Proposed Stage 2: independent repository and Docker infrastructure

**PROPOSED. NOT AUTHORISED.** Fabian approved eight Stage 2 decisions on 2026-12-13 (11.5) and the scope below is finalised around them; the Stage 2 start itself still needs his explicit approval. Nothing in this section creates a repository, installs software, downloads anything, starts a service or changes any file. Per the architecture, the proposal contains no performance threshold that Stage 1 did not measure.

### 11.1 Proposed scope (infrastructure only)

1. A separate private GitHub repository, `fabesgl/paragliding-logbook` (11.5 decision 2), created during Stage 2 (not before) from the existing local directory `~/projects/altura/logbook/`, with a layout such as `compose/`, `config/profiles/` (laptop and desktop), `db/` (initialisation and role migration), `keycloak/` (realm configuration), `scripts/` (checks, pre-flight, disk guard), `docs/`, `tests/infra/`. `feasibility/` stays local and is excluded from the repository (git-ignored; 11.5 decision 2). An initial commit and push to the private remote are approved for Stage 2 (11.5 decision 2). The detailed layout is unresolved (U1).
2. A Docker Compose stack for the development environment only: PostgreSQL 18.7 with PostGIS 3.7.0 and Keycloak 26.8.2 (both pinned by digest) and a local test mail service (the development mail sink; no external delivery); separate networks, storage and credentials per service; loopback-only ports; read-only root filesystems and dropped capabilities as tested; no Docker socket and no forecasting directory mounted. No application container yet. Python 3.14.11 appears only as a container base image for later stages (decision 5). Development access from other devices is private, through Tailscale (decision 3); ports stay loopback-bound on the host.
3. The role model and corrected connection budget as configuration (11.2, AC4).
4. Per-platform resource profile files, laptop (measured) and desktop (provisional, untested), selectable without code changes. Starting values from Stage 1, all provisional: PostgreSQL 2 CPU / 3 GiB, Keycloak 2 CPU / 1.5 GiB, backup scope 1 GiB / 1 CPU, worker profile keys defined (1 CPU / 512 MiB) but no worker built.
5. Standing storage protection: bounded logging on every container, a pre-flight gate (free space, watchdog alive, no protected process running), a free-space floor and fill-rate rule, and directory budgets, derived from the Stage 1 `scripts/preflight.py` design (STORAGE.md).
6. Host-protection monitoring only: container CPU, memory, throttling and OOM counters; connections by role against limits; disk free and growth. The full alert set grows with later stages.
7. Credentials: development credentials are synthetic and generated locally; administrator and infrastructure credentials are stored manually in Bitwarden (no automated retrieval is proposed); a secret scan guards the repository.
8. A per-digest vulnerability record for each image (Trivy v0.77.0, retained wrapper) with the risk-based reachability assessment.
9. Evidence preservation: `feasibility/` stays local and is excluded from the repository (decision 2), so the Stage 1 evidence is not published and is not backed up by the repository. Whether a curated subset of reports (not vendored packages, images or test data) is also copied into the repository's `docs/` is unresolved (U2).
10. A start, stop and rollback runbook.

**Not in Stage 2:** a reverse proxy, TLS termination, any public-facing infrastructure, a public domain, external pilot registration and external email delivery (decisions 3, 4 and 6); authentication flows and passkeys (Stage 3), schema (4), the worker, upload endpoint and Procrastinate application code (5), backups (Stage 9, unless brought forward), off-site storage, any frontend, mapping, offline use, XContest or payment infrastructure, any real data, any link to forecasting.

### 11.2 Proposed dependencies and acceptance criteria

**Dependencies.** Stage 1 closed with conditions (done, 10.1); Fabian's explicit Stage 2 authorisation; Fabian's decisions in 11.5; the digest-pinned PostgreSQL/PostGIS and Keycloak images, which are in the local Docker store and retrievable by digest (the `scanner/images/*.tar` archives no longer exist, 10.7), so no download is needed for them. Downloads that Stage 2 would need, **each requiring Fabian's separate approval when Stage 2 starts**: the Python 3.14.11 base image, a mail-service image if none is local, the Trivy and Java vulnerability databases (deleted by the cleanup), and Tailscale if it is not already installed and configured on the laptop (not verified in this reconciliation).

| # | Proposed acceptance criterion | Evidence |
|---|---|---|
| AC1 | The stack builds and starts healthy from a clean checkout; start times are recorded (Stage 1 reference: PostgreSQL cold start 5.9 s, Keycloak 7.6-9.2 s, 20.6 s on an empty database) | Clean-checkout run log |
| AC2 | Separate networks, storage and credentials; no existing network, volume or forecasting path used | Inspection script output |
| AC3 | Every image is digest-pinned; no container is privileged; every container has bounded logs (or none); ports bind to loopback; root filesystem read-only where tested | A script that fails the build on any violation |
| AC4 | Role limits recorded as configuration and their sum does not exceed the usable connections; limit enforcement reproduced (Stage 1 C1: 20 attempts, 15 granted for `lb_app`) | Assertion test and C1 rerun |
| AC5 | Laptop and desktop profile files exist and apply; limits contain an out-of-memory and a CPU-burner test on the build platform | Containment tests |
| AC6 | The pre-flight gate refuses to start work below the free-space floor; the fill-rate rule trips on a bounded disposable test; a dead watchdog fails closed | Self-tests analogous to Stage 1 T1-T7 |
| AC7 | Existing services (dashboard, Open WebUI, SearXNG) show 0 non-200 and stay within the Stage 1 criterion (p95 no worse than the larger of 3 times baseline or baseline plus 20 ms) during build, start and stop | Probe log |
| AC8 | No secret in the repository; per-digest vulnerability record with every CRITICAL and HIGH finding assessed | Secret scan; assessment files |
| AC9 | Desktop revalidation (C5): Stage 2 is built on the laptop (decision 1), so C5 is **recorded as open** and closed on the desktop before Stage 4's load assumptions and again in Stage 10 | The recorded open item |
| AC10 | Memory-pressure recheck (C15): baseline, stack-up window and control window on the build platform; any recurrence recorded with its control | Window summaries |
| AC11 | Protected files (`scripts/fetch_era5.py`, `scripts/fetch_era5_recent.py`, `era5.service`) hash-identical before and after; no ERA5 process started | Hash log |
| AC12 | Synthetic data only; no real pilot data | Inventory |
| AC13 | The Stage 2 images and services run with Python 3.14.11 only inside containers; the system Python and the forecasting environment are unchanged; any dependency incompatibility with 3.14.11 is recorded (C14) | Image inspection; package-compatibility log |

### 11.3 Proposed tests

Static configuration checks (AC3, AC4, AC13); clean-checkout build and start (AC1); isolation inspection (AC2); role-limit enforcement and connection-budget test (AC4); memory and CPU containment tests (AC5); storage self-tests (AC6); existing-service probes across build, start and stop (AC7); secret scan and image scan (AC8); the baseline and control windows (AC10); protected-file hash comparison (AC11); a rollback rehearsal (11.4).

### 11.4 Proposed rollback

Stop and remove only the Stage 2 Compose project and its named volumes (`docker compose -p <stage 2 project> down -v`, never against a Stage 1 feasibility project without separate approval). Nothing outside the project is changed: no Docker daemon setting, no host service, no forecasting file. Tailscale access, if configured for Stage 2, is removed or disabled as part of the rollback. The private GitHub repository and the local repository hold no real data and may be archived or deleted at Fabian's decision (creating or deleting the remote is a separate approval each time). The Stage 1 evidence is untouched. The rehearsal is `down -v` followed by a clean-checkout rebuild, with the existing-service probes running throughout.

### 11.5 Stage 2 decisions

**Approved by Fabian, 2026-12-13.** These are decisions only; **Stage 2 remains proposed and NOT authorised**, and creating the repository, installing or downloading anything or starting any service still waits for his explicit start approval.

1. **Platform:** continue development on the laptop. The desktop stays the reference platform and the dedicated server the eventual deployment platform (so C5 stays open, AC9).
2. **Repository:** create a separate private GitHub repository `fabesgl/paragliding-logbook` during Stage 2 (not yet created), using the existing local logbook directory. An initial commit and push to it are approved for Stage 2 (2026-12-13, Fabian). The feasibility files remain local and are excluded from the repository (git-ignored); nothing under `feasibility/` is committed or pushed, including its secrets and vault files.
3. **Access:** Tailscale for private development access. The reverse proxy and any public-facing infrastructure are deferred until required (no proxy software is selected).
4. **Public domain and external pilot registration deferred.** Public release is optional, not a commitment. C13 is unchanged: a hostname must still be chosen and recorded before any pilot registers a passkey.
5. **Python:** 3.14.11 inside Docker, subject to dependency compatibility testing (C14, AC13). The system Python is left unchanged.
6. **Alerts:** administrator-only email alerts and a local test mail service. External email delivery infrastructure is deferred.
7. **Backup:** full implementation stays in Stage 9. Independent local and off-site recovery must be verified before any real pilot data is accepted (10.9, C12).
8. **Cleanup:** feasibility cleanup and housekeeping are complete (10.7); no further cleanup is authorised.

**Still unresolved (not decided; U1 to U3 are proposed to be settled before Stage 2 starts; Fabian may amend any item above):**
- U1. Repository layout (the initial push is approved, decision 2; the earlier "no push to any remote" proposal is superseded).
- U2. Preservation of the Stage 1 evidence: `feasibility/` is excluded from the repository (decided); still open is whether a curated report subset is copied into `docs/` and where the local evidence is backed up (11.1 item 9).
- U3. Tailscale specifics: whether it is already installed and configured on the laptop, and the tailnet hostname scheme.
- U4. The "keep the newest `fsck-clean` snapshot" rule and the role-hash treatment (10.5 items 3 and 7), needed by Stage 9.
- U5. The production hostname and domain, the production mail route (SMTP relay) and the off-site destination, device and recovery-time target: deferred, due before Stage 3 passkey work and before Stage 9 as listed in TODO 5.
