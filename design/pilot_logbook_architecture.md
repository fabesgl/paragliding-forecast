# Pilot logbook — foundational architecture decisions

Status: **15 foundational architecture decisions and a second round of technical selections and a staged development sequence, and final product-scope decisions 14.2 to 14.5, approved by Fabian 2026-12-07. Documentation only. NOT implemented, NOT technically validated.** No repository, software, service or integration exists or is authorised by this document. Product decisions are in `design/pilot_logbook.md` and are unchanged. **Where section 3 (technical selections) conflicts with section 1, section 3 supersedes it; section 4 lists every revision.**

"Approved" below means the direction is chosen. Every named technology is a **selection to be validated** by the technical research (section 3), not a proven fit. Where a decision says "undecided", it is.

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
- The specific parser selection is **unresolved**.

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
- Backup frequency, retention, storage destination and recovery targets are **unresolved**.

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
| 1 | This record approved; Fabian authorises Stage 1 (**not yet given**) | Laptop headroom measured and recorded; licence, maintenance status and version compatibility of each selected component checked; Keycloak footprint measured; flight-processing candidates compared; forecasting and weather collection shown unaffected under concurrent load | Resource measurement; isolation and concurrent-workload test | Nothing deployed: remove test containers and volumes |
| 2 | Stage 1 findings approved | Repository exists; stack builds from a clean checkout; separate networks, storage and credentials; resource limits set from Stage 1 measurements | Clean build; network and credential isolation checks | Remove the stack and its volumes; forecasting repository untouched |
| 3 | Stage 2; data-contribution agreement text drafted; legal and privacy review before real registrations | Registration, email verification, recovery, passkeys and two-factor work end to end; accounts isolated; the versioned data-contribution agreement is explained before registration and its version and acceptance date are recorded per account, separate from any commercial terms | Playwright flows; cross-account access tests; agreement version and date recorded | Restore the Keycloak realm export; remove the stack |
| 4 | Stage 3; schema design approved | Experience, equipment and provenance preserved per flight, not only the current profile; separate databases with restricted credentials | Schema and migration tests | Alembic downgrade; restore from backup |
| 5 | Stage 4; parser selected in Stage 1; upload limits defined | Originals stored unchanged, SHA-256 verified; statistics validated against reference values; upload validation works; failed tasks retry safely; manual XC or acro classification available (or the flight stays uncategorised) | Parser accuracy against references; malformed and hostile files; failure injection | Delete records by id; worker switched off; originals kept until verified |
| 6 | Stage 5; duplicate rule and double-counting rule defined and approved | Duplicates detected across devices and formats; provenance recorded; historical imports kept distinct from feedback | Duplicate cases across devices and formats | Undo a whole import batch |
| 7 | Stage 5 and 6; classification method defined; flight measurements validated | Per-pilot history and statistics; accounts isolated; automatic classification of obvious XC and acro flights, pilot confirm or correct, uncertain flights uncategorised, inferred and confirmed labels distinguishable | Statistics checks; isolation tests; classification checked against pilot-confirmed labels | Switch automatic classification off, keeping manual and confirmed labels; revert the release |
| 8 | Stage 4; scale wording approved | Short optional form; absent flights never interpreted as unflyable days | Form tests; stored-value checks | Alembic downgrade; revert the release |
| 9 | Stage 5; backup requirements defined and approved | Export is complete (export is part of the initial release); deletion works, including original files, per the approved policy; restoration works from an independent backup | Full restore drill; export and deletion checks | Keep the previous backup until the restore is verified |
| 10 | Stages 1–9 | ASVS review passed; dependency scan clean; performance within the measured limits; mobile usability checked | Automated security tests; independent review; load tests; device tests | Block release; fix; retest |
| 11 | Stage 10; legal and privacy review; off-site backup in place | Invited pilots only; no data loss; issues triaged | Staged rollout with monitoring | Withdraw access; restore from backup |

These are **proposals, not agreed criteria**.

## 7. Outstanding validation and design work (NOT started)

Nothing below has been investigated, measured or tested. No results exist.

- Actual laptop resource availability.
- Software licensing, maintenance status and version compatibility.
- Keycloak authentication feasibility and resource consumption.
- Flight-processing library selection and accuracy.
- Detailed database schema.
- Duplicate-flight detection across devices and file formats.
- Lifetime flight-hour reconciliation.
- Automatic XC and acro classification methodology and its validation (Stage 7).
- Pricing, subscription features and commercial release timing.
- Whether data contribution stays mandatory for future paying subscribers.
- Wording of the versioned data-contribution agreement.
- Whether an officially authorised XContest integration exists (unverified), and the schedule for XContest integration and public sharing after the initial release.
- Pilot feedback scale definitions.
- Backup and recovery requirements (frequency, retention, destination, recovery targets).
- Security and privacy requirements.
- Legal terms and consent.
- Resource isolation and concurrent workload testing.
- Still open from the first round: shared design-system packaging, interface contracts with forecasting, how data would ever be admitted to training, staging and production triggers, alert routing.

Product-level open questions stay in `design/pilot_logbook.md` section 5.

## 8. What this document does not authorise

Creating repositories, installing software or any payment infrastructure, writing code, running services, using real pilot data or credential files, **starting Stage 1**, any live integration with forecasting, any change to the forecast dashboard, forecasting code, configuration, tests, workflows, databases or weather collection, or any change to scientific methodology, safety limits or benchmarks. Protected ERA5 files and services are untouched. Existing forecasting priorities are unaffected. Stage 1 needs Fabian's separate approval.

## 9. Record

- 2026-12-07 — decisions 1–15 approved by Fabian; documentation-only update (this file, `design/pilot_logbook.md` cross-reference, DECISIONS.md, PLANS.md, TODO.md, CLAUDE.md). Not implemented, not technically validated. Committed as `5ef87ee`.
- 2026-12-07 — second round approved by Fabian: technical selections (section 3), revisions (section 4), deferred scope (section 5), development sequence (section 6) and outstanding validation (section 7). Documentation only; this file, `design/pilot_logbook.md`, PLANS.md, DECISIONS.md, TODO.md (item 5) and CLAUDE.md. Not implemented, not validated, not committed. The next action is Stage 1, which is **not authorised** by this record.
- 2026-12-07 — final product-scope decisions 14.2 (classification), 14.3 (sharing), 14.4 (commercial model and data contribution) and 14.5 (XContest) approved; recorded in section 3 and in `design/pilot_logbook.md`. They place classification (manual from first logging, automatic in Stage 7), the data-contribution agreement (Stage 3) and export, and defer sharing, XContest and payments beyond the initial release. Documentation only; Stage 1 still **not authorised**.
