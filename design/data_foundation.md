# Data foundation design (approved 2026-12-06)

Status: **design approved by Fabian 2026-12-06. Implementation NOT started.** Nothing in this file changes runtime code, configuration, databases or the raw archives. Each implementation stage needs its own verification and report before the next starts; existing archive compatibility is preserved throughout. This file holds the detail; `DECISIONS.md` holds the dated decisions, `TODO.md` (item 25) the actions, `PLANS.md` the direction and `SPEC.md` only what is actually implemented.

Contents: A. Forecast collection integrity (audit, seven decisions, stages). B. Direct NOAA GFS reference candidate (research checkpoint). C. Outstanding investigations.

---

## A. Forecast collection integrity

### A1. Audit (2026-12-06, read-only; reported by Claude Code, not independently reproduced)

Scope: `src/pgforecast/rawfetch.py`, `scripts/collect_forecasts.py`, `scripts/wait_for_models.py`, `src/pgforecast/sourcetables.py` (archive builder), the committed `forecast_archive/` and `model_runs/`, the laptop test archive `data/local_out/forecast_archive/`, and the local `data/source_tables.sqlite` (read only). **Files audited: 76 committed archive files (2026-11-25T0110Z to 2026-12-06T0655Z, working tree at `c3b90a4`) and 53 local test-run files. The 2026-12-06T0845Z file from remote `c023933` was not pulled and not audited.** Network use: four requests under 2 KB to Open-Meteo to see how it stamps daylight saving. The audit scripts were temporary (session scratch folder) and are **not kept in the repository**, so the numbers below are reported, not yet reproducible from the repo. Existing tests (`test_rawfetch`, `test_sourcetables`, 42 tests) pass and none covers the cases below.

Classes: **V** verified in historical data; **R** vulnerability reproduced with simulated responses (no instance in the data so far); **P** potential, not demonstrated; **L** expected provider limitation.

| # | Finding | Class | Severity | Evidence |
|---|---|---|---|---|
| 1 | **Recorded model run does not always match the data.** `wait_for_models.py` reads Open-Meteo's `meta.json` for `ecmwf_ifs025`, `ncep_gfs025` and `dwd_icon`; Receta maps them onto `gfs_seamless` and `icon_seamless`; `sourcetables._archive_rows` stamps that one run time on every hour. Open-Meteo responses do not say which run they come from, so every issue time is **reported, not confirmed**. | V | High (leak risk for day-ahead claims) | ICON: 6 files (2026-11-30T2315Z, 2026-12-01T0846Z, T1052Z, T2046Z, 2026-12-02T0723Z, T0846Z) carry the label 2026-11-30 12Z (status OLDER-THAN-EXPECTED). In 4 file-to-file comparisons (2026-11-30T2140Z to T2315Z, 2026-12-01T0846Z to T1052Z, T1052Z to T2046Z, T2046Z to 2026-12-02T0723Z) the label stayed the same while about 62-83% of future-hour values changed on lead days 0-4 (days 5-6 unchanged). **Observed:** the values changed while the recorded run label did not. (The 2026-12-02T0723Z to T0846Z pair was identical.) **Also observed:** in the five ICON comparisons I examined (the four above and 2026-12-04T0846Z to T1027Z), days 5-6 did not change; I did not examine every pair. GFS, 2026-12-06T0154Z vs 0655Z, same recorded 18Z run: about 21% of values changed, all surface variables (2 m temperature and dew point, 10 m wind, boundary-layer height, radiation, cloud), pressure-level variables unchanged; same pattern 2026-11-25T0520Z vs 0541Z. **Not established (inferences, see the note below the table):** which run the changed values came from, whether newer model runs were served under the older label, and why GFS surface fields move alone. |
| 1b | Files with no or incomplete run provenance. | V | Medium | 13 earliest files have no `model_runs`; 3 have `{}` (2026-11-25T0541Z, 2026-12-01T0122Z, 2026-12-03T0847Z; the only code path is every metadata check failing, cause not established); 2026-11-27T0520Z has no ECMWF entry. Laptop copies in `data/local_out` carry stale labels because `collect_forecasts.py` reads `latest.json` without checking its age (not in the source tables). |
| 2 | **Daylight saving.** Open-Meteo stamps the whole response with the UTC offset in force at request time (July 2026 request came back at +11; a request across 2026-10-04 contained the non-existent 02:00). `sourcetables.local_hours_to_utc` converts with the zone rules and raises on such a series. | R, certain from the first affected date | High (will fail loudly) | All 903 archived point entries carry `utc_offset_seconds` 39600, so **no archived data is wrongly timed yet**. A simulated series across 2027-04-04 (AEDT to AEST) raised ValueError at hour 27; a failed file is never marked done, so the whole `src_forecast_archive` table goes stale and every archive reader stops (StaleSourceError). First affected fetch about 2027-03-29, again in October 2027. Forecasting-mode readers (`update_corrections.py`, `weighting_review.py`, `calibrate_valley_wind.py`, `daily_forecast.py` window hours) would silently shift one hour on transition days. |
| 3 | **Merge by array position, no time check** (`rawfetch.merge`, copied in `daily_forecast.py`; `time` is taken from the first model). | R | Medium | Simulated: a model whose time array is 24 h later (fetch straddling local midnight) is stored 24 h off, silently; 167 hours from one model makes the source-table build fail with IndexError; 169 hours silently drops the extra hour; fewer points than requested make `merge` raise, so no model is archived for that run. All archived arrays are 168 hours starting at local midnight on the fetch date; no mismatch found. |
| 4 | **Incomplete response counts as success.** `has_values` passes a model with one non-null value anywhere. | R and V | Medium | Simulated: 1 of 336 values, one point entirely empty, still `models_ok`. Data: ACCESS-G was entirely null in all 54 files where it appears yet listed in `models_ok` (fixed going forward 2026-12-01, `7ec3d15`). No gaps inside any series; no point's null pattern differs from Mystic's. **L:** ECMWF never supplies 900 or 800 hPa wind or height (65 of 65 files that request them; so only 850 hPa for acro's three-level design); ECMWF and ICON never supply boundary-layer height, CIN or lifted index. |
| 5 | **Retrieval timestamp** is taken before the first request (`collect_forecasts.py`; earlier still in `daily_forecast.py:18`). | P/R | Low-Medium | Three sequential models with retries and 60 s timeouts: the real fetch can be up to about 15 minutes after `fetched_utc`; no per-model request or response time; the model-run check can be up to 75 minutes older. |
| 6 | **Raw metadata lost in the merge.** Only the first model's latitude, longitude, elevation, `generationtime_ms` and units are kept (stored cell is GFS's: -36.726, 146.953, 786 m); each model's own cell, the request parameters and a format version are not stored. | V | Low-Medium | Why the 11 files without 900/800 hPa winds can only be recognised by inference. |
| 7 | **Archive reliability.** | mixed | Low | No losses: every 12-hour slot 2026-11-25 to 2026-12-06 has a file and every run check has a file within 10 minutes (R). 15 pairs under 5 minutes apart (V, incl. scheduled 2026-12-03T2045Z and T2046Z) and no rule for which to use. A same-minute collision returns exit 0 with the second response discarded (R). `daily_forecast.py` writes without a temporary file and after front detection (P; forecasting mode only). A leftover `.part` file would be committed by `git add forecast_archive` (P). The runner holds the only copy until the push succeeds (P). `wait_for_models.py` has no `continue-on-error`, so a crash stops the run before collection and commit, observations included (P). `src_file_done` checks size only, and one bad file blocks the whole archive table (V by design). |

**Observation versus inference (finding 1).** What the data shows is only this: a recorded run label stayed the same while future-hour values changed (ICON all variables on days 0-4; GFS surface variables only). Explanations of that are inferences and are **not confirmed**: (a) a newer model run was being served under an older label (the label is too early; a leak risk for day-ahead claims); (b) the response is stitched from different runs or products (ICON days 5-6 staying fixed; GFS surface fields from a separately updated product); (c) the metadata file was stale, or the seamless product reads other data than the metadata describes. Each would need a run-specific source or provider documentation to confirm. Until then the archive's run labels must be read as *reported* labels that do not account for all changes in the values, and the leak-risk wording is a risk, not a demonstrated leak.

**Remaining uncertainties:** the GFS surface-field source; whether `dwd_icon/meta.json` was stale or `icon_seamless` is served from other data; whether ECMWF beyond its newest-run horizon is stitched from older runs; the cause of the three empty `model_runs`. **Downstream:** no reader uses `src_forecast_archive` yet, so the label errors have not affected any reported result; they would once the archive is used with the time gate.

### A2. Approved design decisions (Fabian, 2026-12-06)

1. Preserve individual model responses, complete provenance and original metadata. Distinguish **reported** model runs from **confirmed** issue times. Unknown issue times stay empty.
2. Standardise **new** forecast collection, storage and processing on **UTC**. Convert to site-local time only for local flying windows and presentation.
3. Align forecasts by validated UTC timestamps and geographical point identifiers, **never by array position**.
4. Classify collection as **complete, partial or failed** using provider-specific expected coverage. Preserve valid partial data; distinguish known provider limitations from unexpected gaps.
5. Record **issue time, reported availability time, request start, response completion, archive time and valid time** separately, with timestamp provenance.
6. Retain original responses, request parameters, model-specific coordinates, elevations, units and metadata, with **archive schema versioning**.
7. Improve archive reliability: unique identifiers, atomic writes, verification, checksums, interruption recovery, failure isolation and exclusion of temporary files from Git.

**Availability is not lead time.** A completed response received before a prediction cutoff can establish availability by that time even when its original model issue time is unknown. This must not be treated as a confirmed forecast lead time.

### A3. Historical provenance limitations (recorded separately; existing archives stay unchanged)

- Issue times in `src_forecast_archive` and in the archive's `model_runs` are the run reported by the metadata at check time, not confirmed; see finding 1 for the six ICON files and the GFS surface fields. Hours before the reported run started have a NULL issue time in the source table (not guessed).
- Archive files before 2026-11-25T0241Z, the three `{}` files and 2026-11-27T0520Z (ECMWF) lack run provenance.
- Files carry local-time strings with one UTC offset per response (all +11 so far), a first-model-only metadata block, one `fetched_utc` taken before the request, and no completeness record. `models_ok` is unreliable for ACCESS-G in 54 files before 2026-12-01 (all values null).
- Historical readers must keep working on this format after the new format exists (Stage 4).
- The three historical Open-Meteo sources (`hist`, `prev`) have no issue times at all (SPEC section 1.4); unchanged.

### A4. Implementation sequence (approved; not started)

These are collection-integrity stages 1-5 under TODO 25; they are **not** the Stage 2 / Stage 6 research stages of TODO 25.

| Stage | Scope | Decisions |
|---|---|---|
| 1 | Original model responses, metadata, UTC timestamps and provenance: one stored response per model with its own coordinates, elevation, units and request parameters; UTC time; the five separate timestamps; schema version. | 1, 2, 5, 6 |
| 2 | Timestamp and location alignment and completeness checks: align by UTC time and point id, reject or flag mismatches per model (not per run), complete/partial/failed against provider-specific expected coverage. | 3, 4 |
| 3 | Archive reliability, verification and recovery: unique file ids, atomic write, checksum and read-back verification, interruption recovery, failure isolation (a failed step cannot stop collection or the commit), no `.part` in Git. | 7 |
| 4 | Source-table compatibility and time-gate handling: builders read old and new formats; reported vs confirmed issue times and availability-by-cutoff in the gate; **the daylight-saving failure of finding 2 must be resolved for old-format files before about 2027-03-29**. | all |
| 5 | Integrated regression and failure testing before deployment (simulated provider failures from A1, replay of the real workflow, old-archive reads unchanged). | all |

Dependencies and open questions: Stage 1 changes the file format used by `collect_forecasts.py` and `rawfetch.py`; `daily_forecast.py` keeps its own copy of the fetch and archive code (a test fails if they drift), and **whether the forecasting-mode path adopts the new format at reactivation is not decided**. Which remedies are independent of weather-source decisions: all of the above except **confirmed** issue times, which need a run-specific source (Single Runs API, direct provider files or non-seamless products) and belong with the Stage 6 operational-provider decision. Collection stays unchanged until Stage 1 is separately approved to start.

**Development and deployment rule (clarified 2026-12-06).** Collection-integrity Stages 1-4 are developed and tested **locally only** (laptop, sandbox replays and simulated provider responses; output to `data/local_out/` or `$PGFORECAST_OUT`, never the committed archive folders). The existing operational collection (`scripts/collect_forecasts.py`, `src/pgforecast/rawfetch.py`, `daily.yml`, the committed `forecast_archive/`) **stays unchanged** while those stages are built. Nothing is deployed until Stage 5 (integrated regression and failure testing) passes **and** Fabian separately approves deployment. Each stage's local verification is reported on its own before the next starts.

**Independence from the GFS research (clarified 2026-12-06).** The GFS scientific research (section B) and collection-integrity development (this section) can progress independently of each other: neither is a prerequisite of the other, neither changes the other's files or approvals, and a result in one does not authorise anything in the other. Collection-integrity design does not depend on whether GFS, ERA5 or any other source is chosen, except for confirmed issue times (above).

---

## B. Direct NOAA GFS as a candidate reference dataset (research checkpoint, approved 2026-12-06)

A **candidate**, not a validated replacement for anything. No bulk collection is authorised; the comparison below is approved but paused.

Approved parameters:
- Historical start 1 January 2022; area 20-50 S, 110-160 E.
- All four daily cycles; continuous hourly coverage where natively available.
- Variables: the approved surface fields and the five fields at each of 900, 850, 800 and 700 hPa, listed under "Approved GFS variables" below. Preserve native units, statistical processing metadata and analysis-versus-forecast provenance.
- Preferred storage: packed NetCDF with full source metadata, subject to a verified representative lossless conversion. Preserve original regional numerical information and provenance. **Accuracy takes priority over storage savings.**
- Inclusion of the higher-resolution surface-flux products is **undecided**, pending comparative testing.
- Approved initial comparison: 19 historical days plus 10 recent days. **Paused pending Wi-Fi** (another session owns the investigation and its files).
- Reported estimate for the main historical set: about **77 GB stored, 1.9 TB transferred, 14-16 GB a year growth**. Based on **one measured cycle**; not an established full-dataset size.
- ERA5 replacement or reduction: **undecided**. The earlier 2026-12-06 findings (latency, product contents, grid, GDAS gaps; DECISIONS 2026-12-06) stand, reported and not independently reproduced.

### Approved GFS variables (recovered from the Strategy & Planning discussion and recorded 2026-12-06)

Surface fields (18 entries; u and v counted separately):
- 10 m u wind component
- 10 m v wind component
- Wind gusts
- 2 m temperature
- 2 m dew point
- Precipitation
- CAPE
- Downward solar radiation
- Boundary-layer height
- Sensible heat flux
- Latent heat flux
- CIN
- Low cloud cover
- Middle cloud cover
- High cloud cover
- Surface pressure
- Mean sea-level pressure
- Lifted index, where available

Pressure levels 900, 850, 800 and 700 hPa, five fields at each:
- u wind component
- v wind component
- Temperature
- Relative humidity
- Geopotential height

Requirements for storage and provenance: preserve **native units**, **statistical processing metadata** (for example whether a field is an instantaneous value, an average or an accumulation, and over what period) and **analysis versus forecast provenance** (which product, file and forecast step each value comes from).

**Still subject to verification (not settled by this list):**
- Exact product-field definitions: which GFS product or file and which field name supplies each entry, its units, level or height definition and processing period.
- Historical completeness: whether each field exists for every cycle and step from 2022-01-01 to now, and for "where available" fields (lifted index) from when.
- Points the 2026-12-06 investigation reported that bear on this (reported, not independently reproduced): the 0.25 degree analysis (`.anl`) file was described as holding pressure-level winds, temperature and height, CAPE and sea-level pressure, and as having surface fields, gusts, boundary-layer height, cloud, sunshine, heat fluxes and rain in step-0 or short-forecast files, with sunshine, heat flux and rain as averages or totals from the run start; its description did not mention relative humidity, CIN, lifted index or surface pressure. Whether and where those entries are available is therefore open. Fields that exist only as forecast steps must be recorded as forecast, not analysis.
- The reported 77 GB / 1.9 TB / 14-16 GB a year estimate was made from one measured cycle; whether that cycle's field set equals this list is not recorded, so the estimate should be re-checked against this list.

For comparison only (neither is this approval): the ERA5 recent collector holds 13 surface fields and u, v, t at the same four levels (`scripts/fetch_era5_recent.py`), and the live Open-Meteo request is described in `src/pgforecast/rawfetch.py`.

---

## C. Outstanding investigations (reported, not resolved)

- **Recent ERA5 download (`fetch_era5_recent.py`) reported stalled (2026-12-06).** Earlier records say it was running (confirmed by Fabian 2026-12-02; DECISIONS and PLANS history keep that wording). Whether it is stalled, how long, and why are **not established**: no cause is assumed (CDS queue, disk space, network, the uncommitted `LATEST_LAG_DAYS` edit, a service or process state and others are all unchecked). `era5.service` was paused for the recent download (2026-12-02) and its current state is also unverified. No ERA5 script or service is to be touched by documentation or audit work.
- **Unexplained reduction of about 43 GB in free laptop storage reported.** Cause not investigated.
- Both are recorded under TODO 24 as open actions. Neither is assumed related to the other or to the GFS investigation.
