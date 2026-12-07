# Pilot logbook — foundational architecture decisions

Status: **15 foundational architecture decisions approved by Fabian 2026-12-07. Documentation only. NOT implemented, NOT technically validated.** No repository, software, service or integration exists or is authorised by this document. Product decisions are in `design/pilot_logbook.md` and are unchanged.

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
- Evaluate Capacitor and suitable alternatives before any native packaging.
- Flight instruments may need dedicated native functionality and independent safety testing.

### 3. Database
- PostgreSQL with PostGIS for the server-side logbook database.
- SQLite is the preferred candidate for future offline mobile storage.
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
- The specific software is **undecided**.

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

### 10. Background processing
- An independent background processing service for flight imports, classification, statistics, weather associations and progression calculations.
- Persistent task tracking, failure recovery and safe retries.
- Resource limits protecting forecasting operations.
- Start with the simplest reliable architecture. The processing framework is **undecided**.

### 11. Offline functionality
- Progressive offline support: previously downloaded forecasts and flight records; offline feedback entry; queued IGC uploads; synchronisation when connectivity returns.
- Original forecast issue times and outdated-forecast status are clearly displayed.
- Full offline navigation and recording remain future instrument features.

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

## 3. Outstanding work: technical research (NOT started)

Research must evaluate:
- software and library selection;
- licensing and compatibility;
- authentication options;
- database schema and storage design;
- mapping infrastructure;
- background processing options;
- laptop resource availability and isolation;
- future server migration;
- security, privacy and recovery requirements;
- native mobile compatibility.

After the research, prepare a **staged implementation plan** with dependencies, acceptance criteria, tests and rollback procedures, for Fabian's approval. No research is done by this documentation task, and no implementation may begin before that approval.

## 4. What this document does not authorise

Creating repositories, installing software, writing code, running services, using real pilot data, any live integration with forecasting, any change to the forecast dashboard, forecasting code, configuration, tests, workflows, databases or weather collection, or any change to scientific methodology, safety limits or benchmarks. Protected ERA5 files and services are untouched. Existing forecasting priorities and the Stage 3 work are unaffected.

## 5. Record

- 2026-12-07 — decisions 1–15 approved by Fabian; documentation-only update (this file, `design/pilot_logbook.md` cross-reference, DECISIONS.md, PLANS.md, TODO.md, CLAUDE.md). Not implemented, not technically validated.
