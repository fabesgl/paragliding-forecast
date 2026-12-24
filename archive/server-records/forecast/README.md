# Altura Forecast (paragliding-forecast)

Weather collection, microclimate modelling and flyability forecasting for paragliding. The first site is Mystic launch, Bright, Victoria (XC and acro flyability). Further sites are planned once Bright is validated. Forecast is one component of Altura, with the separate Logbook and Instruments components; the three are kept separate until integration is explicitly approved.

Outputs are decision support only. They are not a guarantee of flight safety.

Current operating state, progress and outstanding work are not repeated here. See the references below.

## Where to look

| Need | Document |
|---|---|
| Instructions for Claude Code and the rules of the project | `CLAUDE.md` (with the shared Altura and personal instructions it inherits) |
| What the system actually does now: data stores, scripts, modules, definitions, operating mode, tests, adding a site | `SPEC.md` |
| Approved decisions, restrictions and reasons | `DECISIONS.md` |
| Plans and current direction | `PLANS.md` |
| Outstanding actions | `TODO.md` |
| Progress (display only; authorises nothing) | `MILESTONES.md` |
| Scientific comparison results | `BASELINE.md` |
| Detailed designs and evidence | `design/` (`data_foundation.md`, `benchmark_provenance.md`, `acro_rules.md`, `monthly_refit.md`) |

Earlier notes kept for reference: `BRIGHT_MODEL_BRIEF.md` (original brief), `PHASE3_NOTES.md` (forecast archive sources), `CHAT_IMPORT.md` (chat importer guide), `scripts/gfs_reference/README.md` (GFS tools).

## Layout

| Path | Content |
|---|---|
| `sites/` | Site configuration, flying limits, calendars, launch list |
| `src/pgforecast/` | The code (module list: `SPEC.md` §2.2) |
| `scripts/` | Entry points (list: `SPEC.md` §2.3) |
| `tests/` | `unittest` tests (procedure: `SPEC.md` §2.4) |
| `.github/workflows/daily.yml` | The GitHub daily collection job |
| `deploy/` | Local systemd collection units (not enabled; `SPEC.md` §2.1c) |
| `docs/`, `forecast_archive/`, `predictions/`, `observations/`, `model_runs/`, `corrections/` | Written by the daily job only; never committed from the laptop |
| `data/`, `evaluations/`, `xcontest_pages/`, `chat_exports/`, `igc_files/` | Local only and Git-ignored |

## Setup

- Python 3.14 in the repository's `.venv` (Python 3.14.4 at the time of writing). Run scripts from the repository root with `.venv/bin/python`.
- Base dependencies: `requirements.txt`. Optional sets, each installed only when needed: `requirements-barra.txt`, `requirements-chat-api.txt`, `requirements-creo.txt`, `requirements-era5.txt`, `requirements-gfs.txt`, `requirements-igc.txt`.
- Secrets (CDS key in `~/.cdsapirc`, API keys, `FFWX_CONTACT`) stay outside the repository and are never printed or committed. Names only: `SPEC.md` §6.
- Local data is not in Git. Before running anything that downloads, collects or commits, read the restrictions in `CLAUDE.md`.
- Repository: GitHub `fabesgl/paragliding-forecast`; local directory `/home/fabian/projects/altura/forecast`. Verify the location with `git rev-parse --show-toplevel` before filesystem operations.
