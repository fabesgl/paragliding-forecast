# Data foundation design (approved 2026-12-06)

Status: **design approved by Fabian 2026-12-06. Collection-integrity Stage 1 is CLOSED (2026-12-06; section A5) and Stage 2 is CLOSED (2026-12-07; section A6): each approved, implemented, locally tested, independently verified by ChatGPT and committed to `main` as a Git checkpoint; neither is deployed. Stage 3 (seven decisions approved 2026-12-07; section A7) is CLOSED 2026-12-07 by Fabian after ChatGPT's independent round-3 verification (274/274 relevant tests; all findings of rounds 1 and 2 corrected and verified, A7); Git checkpoint `0c4d701` 2026-12-07, pushed; NOT deployed. Stage 4 is CLOSED 2026-12-09 (A8; committed as `577c06348d7dcc19058ce2f6ed0cbb7ae2f30be8`, not deployed) and Stage 5 is CLOSED 2026-12-11 (A9; committed as `2eecabd` 2026-12-11, nothing deployed): all five collection-integrity stages are closed.** **The historical weather data integrity audit (TODO 34) is CLOSED 2026-12-12 as an investigation only (section E); its eight-stage development sequence is approved and not started.** (Corrected 2026-12-07 and 2026-12-11: this line previously said Stages 2-5, then Stages 4-5, were not started.) Nothing in this file changes runtime code, configuration, databases or the raw archives. Each implementation stage needs its own verification and report before the next starts; existing archive compatibility is preserved throughout. This file holds the detail; `DECISIONS.md` holds the dated decisions, `TODO.md` (item 25) the actions, `PLANS.md` the direction and `SPEC.md` only what is actually implemented.

Contents: A. Forecast collection integrity (audit, seven decisions, stages). B. Direct NOAA GFS reference candidate (research checkpoint). C. Outstanding investigations. D. Historical weather preparation research (Tasks 1-5, closed 2026-12-12; authoritative detailed record). E. Historical weather data integrity audit (TODO 34, investigation closed 2026-12-12; nine approved decisions and the eight-stage development sequence; nothing implemented).

---

## A. Forecast collection integrity

### A1. Audit (2026-12-06, read-only; reported by Claude Code, not independently reproduced)

Scope: `src/pgforecast/rawfetch.py`, `scripts/collect_forecasts.py`, `scripts/wait_for_models.py`, `src/pgforecast/sourcetables.py` (archive builder), the committed `forecast_archive/` and `model_runs/`, the laptop test archive `data/local_out/forecast_archive/`, and the local `data/source_tables.sqlite` (read only). **Files audited: 76 committed archive files (2026-11-25T0110Z to 2026-12-06T0655Z, working tree at `c3b90a4`) and 53 local test-run files. The 2026-12-06T0845Z file from remote `c023933` was not pulled and not audited.** Network use: four requests under 2 KB to Open-Meteo to see how it stamps daylight saving. The audit scripts were temporary (session scratch folder) and are **not kept in the repository**, so the numbers below are reported, not yet reproducible from the repo. Existing tests (`test_rawfetch`, `test_sourcetables`, 42 tests) pass and none covers the cases below.

Classes: **V** verified in historical data; **R** vulnerability reproduced with simulated responses (no instance in the data so far); **P** potential, not demonstrated; **L** expected provider limitation.

| # | Finding | Class | Severity | Evidence |
|---|---|---|---|---|
| 1 | **Recorded model run does not always match the data.** `wait_for_models.py` reads Open-Meteo's `meta.json` for `ecmwf_ifs025`, `ncep_gfs025` and `dwd_icon`; Receta maps them onto `gfs_seamless` and `icon_seamless`; `sourcetables._archive_rows` stamps that one run time on every hour. Open-Meteo responses do not say which run they come from, so every issue time is **reported, not confirmed**. | V | High (leak risk for day-ahead claims) | ICON: 6 files (2026-11-30T2315Z, 2026-12-01T0846Z, T1052Z, T2046Z, 2026-12-02T0723Z, T0846Z) carry the label 2026-11-30 12Z (status OLDER-THAN-EXPECTED). In 4 file-to-file comparisons (2026-11-30T2140Z to T2315Z, 2026-12-01T0846Z to T1052Z, T1052Z to T2046Z, T2046Z to 2026-12-02T0723Z) the label stayed the same while about 62-83% of future-hour values changed on lead days 0-4 (days 5-6 unchanged). **Observed:** the values changed while the recorded run label did not. (The 2026-12-02T0723Z to T0846Z pair was identical.) **Also observed:** in the five ICON comparisons I examined (the four above and 2026-12-04T0846Z to T1027Z), days 5-6 did not change; I did not examine every pair. GFS, 2026-12-06T0154Z vs 0655Z, same recorded 18Z run: about 21% of values changed, all surface variables (2 m temperature and dew point, 10 m wind, boundary-layer height, radiation, cloud), pressure-level variables unchanged; same pattern 2026-11-25T0520Z vs 0541Z. **Not established (inferences, see the note below the table):** which run the changed values came from, whether newer model runs were served under the older label, and why GFS surface fields move alone. |
| 1b | Files with no or incomplete run provenance. | V | Medium | 13 earliest files have no `model_runs`; 3 have `{}` (2026-11-25T0541Z, 2026-12-01T0122Z, 2026-12-03T0847Z; the only code path is every metadata check failing, cause not established); 2026-11-27T0520Z has no ECMWF entry. Laptop copies in `data/local_out` carry stale labels because `collect_forecasts.py` reads `latest.json` without checking its age (not in the source tables). |
| 2 | **Daylight saving.** Open-Meteo stamps the whole response with the UTC offset in force at request time (July 2026 request came back at +11; a request across 2026-10-04 contained the non-existent 02:00). `sourcetables.local_hours_to_utc` converts with the zone rules and raises on such a series. | R, certain from the first affected date | High (will fail loudly) | All 903 archived point entries carry `utc_offset_seconds` 39600, so **no archived data is wrongly timed yet**. A simulated series across 2027-04-04 (AEDT to AEST) raised ValueError at hour 27; a failed file is never marked done, so the whole `src_forecast_archive` table goes stale and every archive reader stops (StaleSourceError). First affected fetch about 2027-03-29, again in October 2027. Forecasting-mode readers (`update_corrections.py`, `weighting_review.py`, `calibrate_valley_wind.py`, `daily_forecast.py` window hours) would silently shift one hour on transition days. **2026-12-13 (TODO 37): corrected in the operational readers and the daily job; CLOSED after independent review; NOT deployed (section I).** |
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

### A4. Implementation sequence (approved; Stages 1-5 all CLOSED, A5-A9; Stage 5 closed 2026-12-11; nothing deployed)

These are collection-integrity stages 1-5 under TODO 25; they are **not** the Stage 2 / Stage 6 research stages of TODO 25.

| Stage | Scope | Decisions |
|---|---|---|
| 1 | Original model responses, metadata, UTC timestamps and provenance: one stored response per model with its own coordinates, elevation, units and request parameters; UTC time; the five separate timestamps; schema version. | 1, 2, 5, 6 |
| 2 | Timestamp and location alignment and completeness checks: align by UTC time and point id, reject or flag mismatches per model (not per run), complete/partial/failed against provider-specific expected coverage. | 3, 4 |
| 3 | Archive reliability, verification and recovery: unique file ids, atomic write, checksum and read-back verification, interruption recovery, failure isolation (a failed step cannot stop collection or the commit), no `.part` in Git. | 7 |
| 4 | Source-table compatibility and time-gate handling: builders read old and new formats; reported vs confirmed issue times and availability-by-cutoff in the gate; **the daylight-saving failure of finding 2 must be resolved for old-format files before about 2027-03-29** (source table: Stage 4; operational readers and daily job: TODO 37, section I, closed 2026-12-13, not deployed). | all |
| 5 | Integrated regression and failure testing before deployment (simulated provider failures from A1, replay of the real workflow, old-archive reads unchanged). | all |

Dependencies and open questions: Stage 1 changes the file format used by `collect_forecasts.py` and `rawfetch.py`; `daily_forecast.py` keeps its own copy of the fetch and archive code (a test fails if they drift), and **whether the forecasting-mode path adopts the new format at reactivation is not decided**. Which remedies are independent of weather-source decisions: all of the above except **confirmed** issue times, which need a run-specific source (Single Runs API, direct provider files or non-seamless products) and belong with the Stage 6 operational-provider decision. Collection stays unchanged until Stage 1 is separately approved to start.

**Development and deployment rule (clarified 2026-12-06).** Collection-integrity Stages 1-5 are developed and tested **locally only** (laptop, sandbox replays and simulated provider responses; output to `data/local_out/` or `$PGFORECAST_OUT`, never the committed archive folders). The existing operational collection (`scripts/collect_forecasts.py`, `src/pgforecast/rawfetch.py`, `daily.yml`, the committed `forecast_archive/`) **stays unchanged** while those stages are built. Nothing is deployed until Stage 5 (integrated regression and failure testing) passes **and** Fabian separately approves deployment. (Update 2026-12-11: Stage 5 passed and is closed; deployment is still pending Fabian's separate approval.) Each stage's local verification is reported on its own before the next starts.

**Independence from the GFS research (clarified 2026-12-06).** The GFS scientific research (section B) and collection-integrity development (this section) can progress independently of each other: neither is a prerequisite of the other, neither changes the other's files or approvals, and a result in one does not authorise anything in the other. Collection-integrity design does not depend on whether GFS, ERA5 or any other source is chosen, except for confirmed issue times (above).

### A5. Stage 1 as built locally (schema version 1; local implementation and local verification only; NOT deployed)

Code: `src/pgforecast/rawarchive.py` (module docstring = the schema), `scripts/collect_forecasts_stage1.py`, `tests/test_rawarchive.py`. **Isolated:** it only imports request definitions from `rawfetch` (URL, `HOURLY`, `has_values`) and `receta` (model list, run-log names); `rawfetch.py`, `collect_forecasts.py`, `wait_for_models.py`, `daily_forecast.py`, `sourcetables.py`, `receta.py`, `sites/bright.yaml` and `daily.yml` are unchanged, and no existing reader reads the new files (Stage 4). Output: `<out>/stage1/raw_archive_v1/<archive time>.json.gz` with `<out>` = `$PGFORECAST_OUT` or `data/local_out/`; `safe_out_dir` refuses GitHub Actions and any path inside or named `forecast_archive`, `observations`, `predictions`, `model_runs`, `corrections` or `docs`. The script makes **no live request unless run with `--live`**; no live run has been made or authorised.

**File:** gzip JSON, `schema` `pgforecast.raw_model_archive`, `schema_version` 1, `site`, `provider` (`open-meteo`), `endpoint`, `archive_time_utc`, `archive_time_meaning`, `coverage`, `collector`, and `models`: one record per model (`gfs_seamless`, `ecmwf_ifs025`, `icon_seamless`), never merged.

**Model record:** `model`; `product_id` (metadata product: `ncep_gfs025`, `ecmwf_ifs025`, `dwd_icon`); `request` (endpoint, the exact `params` sent, `requested_points` = ordered `{id, lat, lon}`; the seven Bright points; `coverage` = the interval, identical for every model); `attempts` (each: `attempt`, `request_start_utc`, `response_complete_utc` (only if an HTTP response of any status was received), `failure_utc` (only if the request itself failed), `outcome`, `http_status`, `error_type`, `error_text` of at most 100 characters, and `body` = that attempt's own original body, or `{stored_in: response}` for the attempt whose body is the model's `response`); `outcome` (`received` / `received_all_null` / `received_unparsable` / `no_response`: what arrived, **not** a completeness class; `no_response` if and only if `response` is null); `response` (null, or `attempt`, `http_status`, `body_encoding` `utf-8` or `base64`, `body` = the original text exactly as received, `body_bytes`); `derived` (a convenience copy: `response_shape` `object` or `list`; per returned entry `entry_index`, `returned_metadata` = every key except the hourly values, `hourly_variables`, `valid_times_original`, `valid_times_utc`, `valid_times_note`); `timestamps`; `metadata_source`. Nothing in `response.body` is renamed, suffixed, merged, rounded, filled or dropped; null values and unknown provider fields stay inside the body. Returned entries are **not** matched to requested points (Stage 2): `derived` is by entry index only.

**Timestamps (all timezone-aware UTC, `...Z`; unknown = `null`):**
| Field | Meaning and recording point |
|---|---|
| `request_start_utc` (per attempt; model level = the attempt that returned `response`) | clock read immediately before `get` is called |
| `response_complete_utc` (same) | clock read after `get` returned an HTTP response of any status. **Null when the request itself failed**; that time is `failure_utc` on the attempt and is never reported as a response completion |
| `archive_time_utc` | clock read after every model finished, immediately **before** the record is serialised and written. It is not evidence of durable storage (write = temp file + rename, no read-back or checksum: Stage 3) and it names the file |
| `confirmed_issue_time_utc` | **always null in Stage 1**: seamless responses carry no run provenance (`confirmed_issue_time_note`). Nothing in the code can set it |
| `reported_init_time`, `reported_availability_time` | `{utc, original, source, kind: "reported"}` from `model_runs/latest.json` (what Open-Meteo's metadata said); `original` keeps the metadata's own string; `utc` null if the value is missing or not a UTC time; the metadata record is copied verbatim to `metadata_source.record` with `problems` and `flags` (for example `status_OLDER-THAN-EXPECTED`) |
| `metadata_checked` | `{utc, confirmed, matching_log_row_utc, source, basis}`. `utc` (a **confirmed** retrieval time) is always null in Stage 1 and `confirmed` false: `latest.json` carries no check time. `matching_log_row_utc` is set only when the **last** `model_runs/log.csv` row for the product equals the `latest.json` record in `run_init_utc`, `available_utc` and `status` (minute precision, the check run's start); it shows a logged check saw the same values, not when this `latest.json` was retrieved or written. **All three fields must be present, non-empty and equal in both** (a missing `status` no longer matches; corrected 2026-12-06). No staleness limit is applied |
| valid time | `derived.entries[].valid_times_original` (provider strings) and `valid_times_utc`: a string with an explicit offset (`Z`, `+11:00`) is converted with that offset, never overwritten; a string with no offset is taken as UTC only when the response says `timezone` `UTC` **or `GMT`** with `utc_offset_seconds` exactly 0 (an integer; corrected 2026-12-06 after the live test); any other label or offset (for example UTC with +11, GMT with +1, a Melbourne label with 0, a missing or non-integer offset) leaves the list null with a note. No local-time offset is ever applied by rule |
A response received before a prediction cutoff shows availability by that cutoff; it is not a confirmed lead time (A2).

**Intentional request changes and coverage (corrected 2026-12-06 after Fabian's approval; replaces the first Stage 1 version, which sent `timezone=UTC` with `forecast_days=7` and so lost the seventh local day on the 07:45 run):** the Stage 1 collector sends `timezone=UTC` and **`start_hour` / `end_hour` instead of `forecast_days`**; models, variables, pressure levels, `kmh`, 60 s timeout and the 4 tries (10/20/30 s waits) are as in `rawfetch`. Coverage = the site's current calendar day and the next six complete days: `coverage_interval(now, site timezone)` takes the local date of the first clock reading, builds local midnight of day D and of day D+7 with `zoneinfo`, converts both to UTC and sends them as `yyyy-mm-ddThh:mm` (UTC). It is calculated **once per collection**, before the first request, and stored (`coverage` at file level and in every model's `request`); all three models, all retries and a collection that crosses local midnight use the same interval. Length is 168 hours, 167 when the clock goes forward inside it (4 Oct 2026) and 169 when it goes back (4 Apr 2027); the 07:45 and 19:45 runs of one local day get the same interval. `end_hour_sent` is the first hour after the wanted interval (the next local midnight).
**Verified against official documentation (open-meteo.com/en/docs, read 2026-12-06 by a fetch of the public page; no forecast request):** format `yyyy-mm-ddThh:mm`; `timezone` sets "the UTC offset at request time ... used for ISO 8601 timestamps and daily boundaries throughout the response" and "Daylight saving time (DST) changes within the requested range are ignored" (this is why the boundaries are sent in UTC, not local time). **Not stated by the documentation and not establishable without a live request:** (1) whether `end_hour` is inclusive or exclusive; (2) in which timezone `start_hour`/`end_hour` are read (sending UTC with `timezone=UTC` makes both readings agree); (3) whether they combine with `forecast_days` (not used together); (4) whether they work with these seamless models and 7-day hourly requests; (5) the exact time strings returned for `timezone=UTC`. Handling of (1): sending the next midnight means an exclusive end returns exactly `hours_required` hours and an inclusive end one extra hour, never fewer; the record's `end_semantics` says this. Stage 2 must check the returned hours against `coverage` when it is built. Existing archives and the operational request (`forecast_days=7`, local-time) are unchanged.

**Independent-review corrections (ChatGPT review, approved by Fabian 2026-12-06; local only; coverage calculation and everything operational unchanged):** (1) a failed request now gets `failure_utc`, not a `response_complete_utc`; (2) valid-time conversion honours explicit offsets instead of relabelling them UTC; (3) every attempt keeps its own original body (malformed 200s, HTTP error pages in full, not only the 100-character excerpt; the chosen response is not duplicated); (4) the metadata check time compares all of `run_init_utc`, `available_utc` and `status` and is labelled a matching log row, not a confirmed retrieval; (5) the output directory is fully resolved (symbolic links followed) and checked against the resolved operational folders, in `safe_out_dir` and again in `write_record`; (6) `derive` never raises: a body whose time structure is malformed is `received_unparsable` (before, `no_response` could be recorded while the body was kept). `test_rawarchive.ReviewCorrections` has one test per finding; all 8 fail on the module as it was before and pass now. **Remaining limitations:** a retained malformed 200 is retried like before (4 tries) and the last 200 body is the `response`; the older 200 bodies stay on their attempts; a body that is not valid UTF-8 is stored base64; `matching_log_row_utc` cannot show when `latest.json` itself was written; symlink protection is a check at write time, not an operating-system guarantee against a link swapped in between check and write; the points in A5's list of untested live behaviour are unchanged.

**Live validation (one collection, 2026-12-06 about 10:50 UTC = 21:50 Melbourne; approved by Fabian; not repeated):** `scripts/collect_forecasts_stage1.py bright --live` through a counting wrapper. File `data/local_out/stage1/raw_archive_v1/2026-12-06T105019.139780Z.json.gz` (local, git-ignored): **120,107 bytes**; original bodies **600,830 bytes** decoded (GFS 201,832, ECMWF 197,515, ICON 201,483; wire size not measured). **Requests: 4 sent** (the first GFS attempt raised `ConnectionError` after about 2 s with no response, and was retried after the 10 s wait; the 3 answers were HTTP 200, 2.2 to 2.8 s each). Findings:
- **`end_hour` is INCLUSIVE.** Every model returned **169 hours** for a 168-hour request: first `2026-12-05T13:00`, last `2026-12-12T13:00` (the `end_hour_sent` value, which is the next local midnight, 2026-12-13 00:00 AEDT). Steps all 3600 s; all 7 entries of a response share one time array. The extra hour is the one the design allowed for (never fewer).
- **Seven calendar days covered:** local days 2026-12-06 to 2026-12-12 have 24 hours each in all three models, plus 1 hour on 2026-12-13 (the inclusive end). `start_hour` was read in UTC: the first returned time equals `start_hour_sent` exactly (with `timezone=UTC` requested).
- **UNEXPECTED: the response labels its timezone `GMT` (abbreviation `GMT`, offset 0), not `UTC`.** The Stage 1 conversion requires `timezone == "UTC"`, so `valid_times_utc` is **null with a note for all 21 entries**; the original strings are stored and are correct, but the UTC list is not produced. Reported to Fabian before any change. **Corrected 2026-12-06 (approved):** `rawarchive.UTC_LABELS` = (`UTC`, `GMT`), offset must be exactly 0; the original `timezone`, `timezone_abbreviation`, `utc_offset_seconds` and time strings are kept unchanged. **Replay (local, no request):** `derive` run on the 3 stored original bodies of the live archive gave `valid_times_utc` for **all 21 entries, 169 hours each**, equal to 2026-12-05T13:00Z + 0 to 168 h (first `2026-12-05T13:00:00Z`, last `2026-12-12T13:00:00Z`), no note; the archive file was hashed (SHA-256), sized and time-stamped before and after and was **unchanged** (120,107 bytes). The stored record still carries the old null lists: the archive was not rewritten. Time strings are naive `yyyy-mm-ddThh:mm`, no suffix.
- All 3 bodies are JSON lists of 7 entries; outcome `received` for all; 29 of 29 requested variables present per model. All-null variables match the known provider limits: ECMWF has no 900/800 hPa wind or height, no lifted index, CIN or boundary-layer height (9 variables); ICON has no lifted index, CIN or boundary-layer height (3); GFS none.
- Each model's own cell and metadata are kept apart: e.g. the Mystic entry is at -36.7263/146.9531 (GFS), -36.7500/147.0000 (ECMWF), -36.7882/146.9394 (ICON), all elevation 786 m; for GFS the first two points (Mystic and Bright valley) return the same cell with elevations 786 and 313 m. `location_id`, `generationtime_ms` and units are in `returned_metadata`.
- Round trip: reloading the archive gives an identical record; each stored body length equals the length of the body received (the originals were not kept elsewhere, so there is no independent hash comparison); no credentials in the record.
- **Provenance recorded as designed, and a stale-metadata case seen:** the laptop's `data/local_out/model_runs/latest.json` is from 2026-11-25 (11 days old), so all three models carry reported init 2026-11-24T18:00Z and `matching_log_row_utc` 2026-11-25T02:40Z with no flag, `confirmed_issue_time_utc` null, `metadata_checked.utc` null. Nothing marks the age (no staleness limit), exactly the limitation noted above; a fresh `wait_for_models.py` run would have needed a further live request and was not made.
- Exception attempts store `error_type` only (no message text).

**Stage 1 closure (2026-12-06, Fabian, after ChatGPT's independent verification; documentation only):**
- Local: 44 Stage 1 tests pass; the 42 existing regression tests pass (`test_rawfetch` 11, `test_sourcetables` 31). `test_receta` still has its one failure (`test_publish_delays_cover_the_run_log`), which was present before Stage 1 and is unrelated.
- Reported by ChatGPT (not reproduced by Claude Code): 42/42 tests passing in its own test environment; all 21 model-location combinations (3 models x 7 points) checked against the actual live archive; correct UTC conversion and seven-day coverage; the original archive unchanged (Claude Code's own replay also showed an identical SHA-256, size and mtime).
- Status: a local, isolated collector and schema (version 1). It is committed to `main` (Git checkpoint, 2026-12-06; `daily.yml` has no push trigger and does not reference it), not deployed, not in the daily job or any workflow; operational collection (`rawfetch.py`, `collect_forecasts.py`, `daily.yml`, the committed archives) is unchanged and forecasting stays suspended. Closure does not approve deployment (Stage 5) or start Stage 2.
- **Remaining metadata edge case, carried to Stage 4:** `matching_log_row_utc` requires the three fields to be present, non-null and equal, but two matching **empty strings** (`""`) count as present, so an empty or meaningless record can yield a logged-check timestamp that is not a confirmed retrieval. Stage 4 (reported vs confirmed times) must reject empty strings. Other known limits are listed above (no staleness limit on the metadata; exception attempts keep only the error type; end_hour inclusivity and the GMT label observed once, not documented).

**Local verification (2026-12-06):** `tests/test_rawarchive.py`, 23 tests with injected responses and a deterministic clock; results in DECISIONS 2026-12-06. **Not done in Stage 1 (later stages; Stage 2 CLOSED, A6):** unique ids, checksums, read-back, interruption recovery, `.part` exclusion from Git (Stage 3, implemented locally 2026-12-07, A7); source-table builders and time gate reading the new files, and the old-format daylight-saving fix before about 2027-03-29 (Stage 4); workflow replay and deployment (Stage 5).

### A6. Stage 2 closure (2026-12-07, Fabian, after ChatGPT's independent verification)

**Built (local, committed to `main` as a Git checkpoint, NOT deployed, not in any workflow):** `src/pgforecast/rawalign.py` (alignment and completeness; read-only), `covmonitor.py` (coverage monitoring and its state file), `coverage_register.py` (versioned expectations, approved units), `pointids.py` (permanent location IDs 101-107), `scripts/assess_stage2.py`, schema version 2 in `rawarchive.py` and `collect_forecasts_stage1.py` (`location_id` sent and required back; version 1 stays readable). Output (local, git-ignored): `<out>/stage2/assessments/<archive>.assessment.json` and `<out>/stage2/monitoring/state.json`; no wall-clock time inside, so the same archive always gives the same bytes.

**Rules in short:** values are paired with a time only inside one response entry; times are converted to UTC without guessing; a point is tied to a request by `location_id` (coordinates secondary); nothing is truncated, filled or blended. A variable-hour is ok / null / malformed / missing time; a point or model is complete, partial or failed against the register's expectations (known provider limitations excluded). Availability (numbers returned), validity (approved unit present) and usability (may enter aligned data) are separate; originals are always preserved. Monitoring records one observation per archive, counts each local calendar day once, flags a deviation after 7 consecutive days (configurable) for MANUAL REVIEW only, and treats failed requests, all-null answers, missing or ambiguous locations and inconsistent days as no evidence. Variable and coverage items need every requested location; unit evidence is recorded independently of acceptance (`<missing>` for numbers without a unit).

**Four independent-verification corrections (2026-12-07):** availability/validity/usability split; independent unit-change monitoring; geographic completeness of monitoring evidence; strict version 1 identification by elimination. Details, reproductions and verification: DECISIONS 2026-12-07.

**Verification:** 208 relevant tests pass locally (44 + 60 + 25 + 37 + 11 + 31); ChatGPT independently confirmed 14/14 package hashes, 21/21 model-location combinations complete, 88,725 aligned values matching their originals, byte-for-byte replay of assessment and monitoring state, an unchanged original archive and the four corrections; 165/166 supplied tests passed (the remainder needs a design document absent from the ZIP).

**Decisions:** the monitoring state starts clean at deployment; development monitoring files are not migrated. An independent secondary forecast-provider shadow collection is a deferred proposal (not designed or approved). **Remaining limitations:** one approved unit per variable (a provider unit change blocks the variable until the register is edited by hand); an "undefined"-labelled null variable is not unit-gated; an unidentifiable location suppresses variable and coverage monitoring for that model; no scheduling or alerting for the monitor; tests need repository modules not in the verification ZIP.

**Stage 3 (CLOSED 2026-12-07 by Fabian after ChatGPT's independent round-3 verification; A7):** archive reliability, verification and recovery: unique ids, atomic writes, checksums, read-back verification, interruption recovery, failure isolation, no temporary files in Git. Stages 4 and 5 follow as listed above; the Stage 1 metadata edge cases (empty-string `matching_log_row_utc`, no staleness limit) and the old-format daylight-saving fix before about 2027-03-29 remain Stage 4 work.

### A7. Stage 3: archive reliability, verification and recovery (decisions approved 2026-12-07; implemented and locally tested 2026-12-07; CLOSED 2026-12-07 by Fabian after ChatGPT's independent round-3 verification; Git checkpoint `0c4d701` 2026-12-07, pushed; NOT deployed)

**Formal closure (2026-12-07).** Verified by ChatGPT in round 3: 274/274 relevant tests passed independently (the 262 existing plus the 12 reconciliation tests); all 88,725 aligned weather values matched; the original archive unchanged; the ten protected operational files matched `d96dcc1`; the monitoring-state reconciliation and quarantine-retry findings resolved; no further Stage 3 implementation changes required. Every limitation listed in this section is retained, including limitations (1)-(9) below and those of each correction. **Carried to Stage 4 as a requirement:** every consumer of Stage 2 outputs must respect the `source_verification` warning, the `suspended` evidence and an incomplete `reconciliation` marker. Flagged or suspended evidence must not be used as active, and nothing reinstates it automatically (only a manual decision outside the tools).

**Status distinctions.** Approved: the seven decisions (DECISIONS 2026-12-07) and the corrections of findings A-C (Fabian, 2026-12-07). Implemented: yes, in the working tree. Locally tested: yes (below). Independently verified: first verification by ChatGPT done (findings A-D, below); the corrections are NOT yet re-verified. Committed, deployed, closed: no. Operational collection, workflows and forecasting suspension unchanged.

**Code.** `src/pgforecast/archivestore.py` (its docstring is the storage design), `scripts/collect_forecasts_stage1.py` (recovery, then a version 3 collection), Stage 2 integration in `rawalign.py`, `covmonitor.py`, `scripts/assess_stage2.py`, two optional hooks in `rawarchive.py`, `.gitignore`. Tests `tests/test_stage3.py` and its child process `tests/stage3_child.py`.

**Identity and layout (decision 1).** A uuid4 `archive_id` is drawn before the first request and kept everywhere. `<out>/stage3/raw_archive_v3/<created>_<uuid>.json.gz` + `.sha256`, where `<created>` is the collection's first clock reading (it exists before any request, so an interrupted collection's recovered archive has the same name it would have had). Journals in `stage3/work/<uuid>/` (created as `.init-<uuid>` and renamed only once the header is durable, so a recovery never mistakes a starting collection for an interrupted one), isolated files in `stage3/quarantine/`, kept journals of interrupted collections in `stage3/recovered/`. Schema version 3 = the version 2 model records + `sha256` on every body block + top-level `archive_id` and `collection`. Stage 2 monitoring keys version 3 evidence by `archive_id` (version 1/2 keys stay `archive_time_utc`), so identical timestamps never merge and replays never duplicate.

**Write and publication protocol (decisions 2, 3).** Every file: unique temporary file in the target folder (`tempfile.mkstemp`, `O_EXCL`, `.part`), complete write, flush, fsync, read-back and SHA-256 comparison, `os.link` to the final name (atomic, `EEXIST` if the name exists: never overwrites), temporary name removed, folder fsync. The archive and its checksum record are staged in the journal, then linked into `raw_archive_v3/`: **checksum record first, archive second**. Readers list only `*.json.gz`, so they never see an archive without its checksum record; an interruption between the two links leaves an orphan checksum record that no reader lists. The published archive is read back through `read_verified` before the collection counts as published. `read_verified` checks the separate record (schema, algorithm, lower-case 64-hex SHA-256, integer size, file name and id), the file's SHA-256 and size, the id inside the archive, and every stored body against the SHA-256 recorded when it was received. Version 1/2 files keep their compatibility reader (`rawarchive.read_record`, which refuses version 3) and get no checksum.

**Journal, recovery states and interruption boundaries (decision 4).** Journal contents: sealed header (coverage, per-model requests, reported run times), one sealed file per attempt as soon as it ends (before any retry wait), one sealed model record per finished model, the staged archive and checksum record. Boundaries and what recovery does:
| Interrupted | Durable state | Recovery result |
|---|---|---|
| before the header was durable | `.init-<uuid>` only, no request made | reported, left in place; no archive |
| between attempts or models | header + journaled attempts / model records | `incomplete` archive: finished models as journaled; a model with attempts but no end = `interrupted after attempt k`; a model with none = `no_attempt_journaled` |
| during a file write | the half-written `.part` (never linked) | as above; the `.part` listed under `unfinished_temporary_files`; that response is lost (not durably stored) |
| after the staged archive, before its checksum record | staged archive without record | staged archive moved to quarantine (no retrospective checksum), archive rebuilt from the journal as `incomplete` |
| after staging both, before or between the links, or before journal removal | staged archive + record (possibly published already) | the collector's own archive published (`complete`), idempotently |
| during recovery itself | as above | the next recovery finishes it; no duplicate |
Recovered archives: `archive_time_utc` null with a note (never invented), `collection.recovery.recovered_utc` = when the recovery ran, `missing_work` listed, the journal kept in `stage3/recovered/`. No download is resumed under an interrupted id. **Guarantee:** a response is protected once its journal file is durably linked; a response received but not yet durably stored when the process dies is lost, and the archive says the model was interrupted after its last durable attempt.

**Concurrency.** Each collection holds an exclusive `flock` on its journal's `lock` file for its whole life (the kernel releases it when the process dies, including SIGKILL). Recovery takes the lock without waiting and skips any journal it cannot lock (a running collection or another recovery). Publication can never replace a file, so even two processes publishing the same id cannot overwrite each other (identical bytes are accepted, different bytes are refused). The Stage 2 monitoring update is serialised with its own lock; state and assessment files are written through unique temporary names.

**Failure isolation (decision 5).** Each model runs in its own try/except: an unexpected processing error is recorded for that model only (model, UTC time, error type; never message text, URL or credentials) and the others continue. A journal write failure is recorded in `collection.storage_failures` and collection continues; if publication then fails the script reports `STORAGE FAILURE` (exit 4) and keeps the journal for recovery; if the journal cannot even be created, no request is made (exit 4). `collection.status` (complete / incomplete) is about the collection procedure only; Stage 2 classes are unchanged and separate. `assess_stage2.py` reports and skips an unreadable archive, isolates a version 3 archive that fails verification, and carries on with the others (exit 2).

**Git (decision 6).** `.gitignore` excludes `.part` files under `stage1/`, `stage2/`, `stage3/`, `stage2/monitoring/.lock` and everything under `stage3/work/`, `stage3/quarantine/`, `stage3/recovered/`; verified archives in `stage3/raw_archive_v3/` remain eligible (they are under the ignored `data/` by default; eligibility does not authorise publication). The patterns are scoped to the development folders on purpose: a global `*.part` rule would also change what the operational job's `git add forecast_archive` commits (audit A1 finding 7), which is a Stage 5 / deployment decision.

**Filesystem assumptions.** Local POSIX filesystem (tested on Linux ext4) with hard links, atomic `link`/`rename` inside one filesystem, fsync on files and folders, and `flock` between processes of one machine. All of `<out>/stage3` must be on one filesystem (checked with `st_dev`). Not supported: NFS/SMB, FAT/exFAT; storage that ignores flush requests is outside software control.

**Local test results (2026-12-07).** `tests/test_stage3.py` 39 OK (criteria 1-19: six processes and six threads with identical timestamps; four concurrent recoveries beside a held running collection; real SIGKILL between models, during retries, half-way through a write, between checksum and archive, after staging, before cleanup, before the checksum record, and during recovery itself; exact bytes including base64 and an HTTP 502 body; corrupt archive, body and journal file isolated; 13 malformed and 3 mismatched checksum records rejected; model processing failure isolated; disk full before the first request, after the first attempt and at final staging; read-only folders; read-back mismatch and fsync I/O error; exit statuses 0/1/2/3/4; repeated and interrupted recovery; Git exclusion; version 1/2 files byte-identical and keyed as before; Stage 2 results equal for equivalent inputs, including the live archive's bodies replayed: 21/21 locations complete, 88,725 aligned values equal; operational files untouched). Regression: the 208 tests pass. Eight targeted mutations of the protections each make a test fail. Version 1/2 assessment and monitoring output byte-identical between `d96dcc1` and the new code on the live archive. Overhead on the live archive's bodies: archive +0.9% (+1,427 bytes) plus a 487-byte checksum record; journal peak about 1.8 MB during a collection, removed after publication; storing 86 ms -> 239 ms median per collection (fsyncs and read-backs); verified read 2.8 ms, unchanged.

**Limitations and unverified behaviour.** (1) Durability depends on the disk honouring fsync; power loss was not tested (only process kills). (2) The guarantee covers durably journaled responses only; a response in flight when the process dies is lost by design. (3) `.init-<uuid>` folders of collections killed before their first request are reported and left in place (no automatic clean-up). (4) Orphan checksum records whose staged archive was lost are reported by nothing yet (they are invisible to readers and harmless). (5) A version 1/2 file that cannot be read is reported and skipped, never moved (old archives are never changed). (6) Interpretation to confirm: recovered `incomplete` archives are assessed by Stage 2 and their finished models count as monitoring evidence ("incomplete and unverified archives cannot enter downstream processing" was read as unfinalised journals and archives that fail verification). (7) No live request has been made with Stage 3; live behaviour is assumed equal to Stage 1/2 because the request code is unchanged. (8) Archive, state and assessment files are created with mode 0600 (mkstemp); previously state and assessments followed the umask. (9) `flock` protection assumes one machine; two machines sharing a folder are not protected.

**Independent-verification corrections (findings from ChatGPT's first verification; corrections approved by Fabian 2026-12-07; implemented and locally tested 2026-12-07; re-verified in round 3).** Each finding was first reproduced by a failing test in `tests/test_stage3_corrections.py` (13 failures/errors on the uncorrected code), then corrected.
- **A. An archive assessed earlier, later corrupted.** Root cause: `assess_stage2.py` only quarantined the failing archive; the earlier assessment and the monitoring evidence keyed by its id were never touched, so the evidence stayed active. Correction: when an archive that already has an assessment fails verification, has bytes different from the SHA-256 recorded in its assessment, becomes unreadable, or (Stage 3) is no longer in `raw_archive_v3/`, the assessment is kept with every earlier key unchanged plus `source_verification` (status `source_failed_verification` / `source_unreadable` / `source_missing`, reason, source file, archive id, quarantine folder, detection time, SHA-256 of the assessment before the flag, and a meaning text: values not assumed incorrect, not for monitoring, training or validation until reviewed by hand). Its monitoring observation stays in `state.json` `archives` unchanged (traceability) and its key is listed in a new `suspended` block (absent while nothing is suspended, so earlier state files keep their bytes); `covmonitor.active_archives` excludes it from day states, runs and flags, and `covmonitor.add` refuses to replace or reactivate it. Persistent across restarts; a flagged assessment is never reassessed, even if the original file is put back and verifies again (reinstating is a manual decision, no tool provided). Downstream training and validation do not read Stage 2 outputs yet (Stage 4); the flag is the marker they must honour.
- **B. Quarantine failure.** Root cause: the call to `archivestore.isolate` in `assess_stage2.py` was not inside its own try block, so an `OSError` (disk full, permission) ended the run before the next archive. Correction: a quarantine failure is reported as `QUARANTINE FAILED` with the error type, the files stay where they are and are not accepted, the archive is flagged and its evidence suspended as in A, and assessment continues; exit 2. The next run with storage available quarantines it.
- **C. Collector exit status.** Root cause: `collect_forecasts_stage1.py` counted every model whose outcome was not `no_response` as successful, so an unreadable (`received_unparsable`) or all-null (`received_all_null`) HTTP 200 gave exit 0. Correction: three layers are reported separately (HTTP responses; archive stored and verified; weather), where the weather layer is the unchanged Stage 2 class of each model in the re-verified published archive (no new thresholds). Exit 0 only if every model's weather is `complete` and the collection is complete; 3 if at least one model is `partial` or `failed` but one is usable; 1 if none is usable; 4 and 2 unchanged.
- **D. Recovered incomplete archives** (no change): confirmed correct by Fabian and ChatGPT (supplied example: GFS 59 and ECMWF 59 evidence items, interrupted ICON 0). Regression test `D_InterruptedModelsGiveNoEvidence`.
Tests: `test_stage3_corrections` 15 OK; `test_stage3` 39 OK unchanged; the 208 regression tests OK, with one more adjustment to `test_rawarchive.test_script_writes_only_under_stage1_and_reads_run_metadata`: its 3-hour stub response is now (correctly) classed as unusable weather, so its input was changed to complete simulated weather; the assertion `rc == 0` is unchanged. Seven targeted mutations of the corrections each make a correction test fail. Permission tests run as an ordinary user (uid 1000). Live-archive replay output byte-identical to before (assessment `59751e93...`, state `96f3fa28...`); only the printed monitoring summary line changed (now counts active and suspended archives). Limitations of the corrections: the flag and suspension are written by `assess_stage2.py` only, i.e. they take effect at its next run, not at the moment of corruption; `source_missing` is detected only for Stage 3 assessments (version 1/2 archives are never moved, a deleted version 1/2 file is not detected); with an explicit file list, vanished archives are not checked; there is no tool to reinstate suspended evidence.

**Final verification corrections (ChatGPT's second verification, round-2 package; corrections approved by Fabian 2026-12-07; implemented and locally tested 2026-12-07; re-verified in round 3).** The round-2 package passed 262 tests, every checksum, all 88,725 aligned values and the 10 protected files against `d96dcc1`, but two failure scenarios were reproduced. Each was first reproduced by failing tests in `tests/test_stage3_reconcile.py` (12 of 13 checks failed on the round-2 code; the never-reinstate check passed and stays as a guard).
- **1. Monitoring-state recovery.** Root cause: suspensions were written only in the run that detected the failure, at its end; later runs skipped flagged assessments, so nothing re-derived a suspension that was lost when the state could not be saved (or the run was killed). In addition a failed state save crashed the run, and a failed flag write skipped the suspension. Correction: every run of `assess_stage2.py`, under its lock, first **reconciles**: it reads every assessment, and for each `source_verification` flag makes sure the archive's keys are in `suspended` (`RECONCILED`); the suspension is now recorded before the flag is written; a failed state save is reported (`MONITORING STATE NOT SAVED ... cannot be trusted`, exit 2) and repaired by the next run; an unreadable assessment makes reconciliation incomplete, which is reported ("cannot be trusted", exit 2) and marked in `state.json` as `reconciliation: {complete: false, problems, since_utc}` until a run completes (key absent otherwise); an unreadable `state.json` is reported (`MONITORING STATE UNREADABLE`), never overwritten, and monitoring is skipped for that run. Temporary files of a writer killed mid-write (`.state.json.*.part`, `.*.assessment.json.*.part`; derived output only) are removed under the lock and reported. Nothing is ever reinstated; the stored observations are kept; a repeated run changes no byte.
- **2. Quarantine retry.** Root cause: a flagged assessment was skipped outright, so its archive, still in `raw_archive_v3/` after a failed quarantine, was never looked at again. Correction: reconciliation retries the quarantine of whatever is left of a flagged Stage 3 archive in the published folder (archive and/or checksum record; `QUARANTINE RETRIED`, exit 2 for that run), and records every quarantine folder holding its files in the flag (`quarantine`, later ones in `further_quarantine`); a failure is reported again (`QUARANTINE FAILED`) and retried on the next run, with the flag and suspension kept and other archives still processed. A flagged archive that verifies again (put back by hand) is left in place and stays suspended. A Stage 3 source that vanished during an interrupted quarantine is flagged `source_missing` with its quarantine folder, and any checksum record left behind is moved.
Tests: `test_stage3_reconcile` 12 OK: state-save failure, in the first run and again during recovery; flag-write failure after quarantine; every step failing at once; real SIGKILL during the quarantine move, after the quarantine, during the flag write, after the flag, and during the state write, each followed by a restart; a SIGKILL during the recovery run itself; an unreadable assessment; an unreadable state; never reinstated; quarantine retry after storage returns; retry failing again; partial quarantine. Each recovery is followed by a run that must change no byte. The other 262 tests pass unchanged (no existing test modified in this round). Eight targeted mutations of these corrections each make a test fail. Live-archive replay byte-identical (`59751e93...`, `96f3fa28...`). Limitations: reconciliation depends on the assessment files; if an assessment file is deleted (rather than made unreadable), its flag is lost and nothing detects that; a quarantine folder whose `reason.json` could not be written (interrupted quarantine) stays without it; `further_quarantine` is the only record linking the parts of a split quarantine.

### A8. Stage 4: source table for every archive format, verification gate, time handling (CLOSED 2026-12-09 by Fabian after ChatGPT's fourth independent review; committed as `577c06348d7dcc19058ce2f6ed0cbb7ae2f30be8` on 2026-12-09, NOT deployed)

**What it is.** `src/pgforecast/archivesrc.py` + `sourcetables.build_forecast_archive` / `forecast_archive()` read the original merged files and the Stage 1/2/3 raw archives into one table `src_forecast_archive` (key: source id, point, model, valid UTC hour; sources table with SHA-256). Original files are only read. `issue_time_utc` is the CONFIRMED issue time (always NULL today); the metadata's run is `reported_issue_time_utc`; `request_start_utc` and `response_complete_utc` keep microseconds; old files are converted with their recorded fixed UTC offset (checked: consecutive hours, plausible offset, never array position); malformed metadata times are NULL and flagged and never reject weather. The only reader is `forecast_archive()`, which re-evaluates a verification gate on every read: file present and unchanged, version 3 through `archivestore.read_verified`, the archive's own identity equal to the import's, no Stage 2 flag or suspension, reconciliation complete, and COMPLETE matching evidence (assessment with model records, coverage day and schema version; monitoring entry with the same checksum, identity, models, day and versions). Blocks are held until manual clearance in `stage4/archive_blocks.json` (+ `archive_blocks.journal`, a fsynced append written first), outside the rebuildable database; an unreadable record blocks everything. Generic readers refuse the archive tables. `timegate.py` gained a `received` kind (`response_complete_utc`).

**Rounds (each reproduced first, regression-tested).** Round 1 (A-E): missing assessment or monitoring record left data active; checksum/identity disagreement; blocks reinstated by restoring the file; generic readers bypassing the gate; malformed timestamps. Round 2: incomplete monitoring entries; suspensions stored in the rebuildable database; timestamp parsing. Round 3: a failed suspension write was kept only in memory (a new process served the restored archive); missing coverage and empty model records accepted; first-import findings forgotten; `OverflowError` on extreme timestamps; review found the database `kind`, file name and id trusted (closed). Final (2026-12-09): years below 1000 zero-padded explicitly.

Verified: ChatGPT's fourth independent review passed all four requested integrity corrections, all 88,725 weather-value comparisons and all 21 protected-file checks. Final correction (approved 2026-12-09): timestamps for years below 1000 are now zero-padded explicitly (`sourcetables.iso_z`, `archivesrc.precise_stamp`; glibc `strftime('%Y')` writes them unpadded); regression test `tests/test_stage4_round3.py` T5; local reruns after it: test_stage4_round3 31, test_stage4 31, test_stage4_corrections 27, test_stage4_round2 23, test_sourcetables 31, test_covmonitor 25, test_rawalign 60, test_rawarchive 44, test_timegate 12, all OK; real data unchanged (87 original files, 306,936 rows, 0 value differences; 88,725 live values = 88,725 aligned; 21/21 protected files byte-identical to HEAD).

**Retained residual risks (not further addressed, by decision):** (1) historical `forecast_archive` files have no Stage 2 evidence, so only the import checksum protects them (a database row and its file edited together are not detected); (2) weather rows already in the source database are not compared with the archive file on each read (the source file is); (3) if the block record and its journal are deleted outright, nothing remembers the blocks (the Stage 2 state file has the same property); (4) if not even the journal can be written, a later process cannot know of a block (the writing process blocks everything and says so); (5) an archive with no coverage day has no monitoring entry and stays unserved until decided by hand; (6) the builder raises, importing nothing, when a block cannot be written at first import; (7) **outstanding Stage 2 findings, protected code NOT modified:** `covmonitor.add`/`day_states` raise `TypeError` when `coverage.first_local_day` is a list or object and store a non-date string as a day (could stop an `assess_stage2.py` run; reachable only through a malformed version 1/2 archive), and `rawalign` aligns no values when `coverage.start_utc`/`end_utc_exclusive` is malformed (fails closed, no exception).

**Requirements before forecasting is reactivated (NOT done; operational, need separate approval):** (a) **daylight saving:** [2026-12-13: TODO 37, CLOSED after independent review, NOT deployed; section I] the operational readers of the original merged archive and the daily job used local-time strings; the Stage 4 source table converts them with the response's fixed UTC offset, and the operational path must be fixed before the first daylight-saving change (about 2027-03-29), otherwise every archive reader stops or shifts one hour; (b) **receipt-based time gate:** the time gate has a `received` kind (`response_complete_utc`, exact, no publish delay) but nothing uses it yet, every existing use still rests on assumed publication delays, and receipt is availability, not a confirmed lead time; it must be integrated and the historical day-ahead claims re-based before any number claims day-ahead skill; (c) Stage 5 (integrated regression and failure testing) and Fabian's separate deployment approval; (d) the Stage 1 metadata edge cases of `design/data_foundation.md` A5 that remain open, apart from the empty-string `matching_log_row_utc` case, which Stage 4 closed.

### A9. Stage 5: integrated regression and failure testing (CLOSED 2026-12-11 by Fabian; committed as `2eecabd` 2026-12-11; NOT deployed)

**What it is.** Verification of Stages 1-4 as one chain, local only, no network (module-wide socket guard): simulated provider -> Stage 3 archive -> Stage 2 assessment and monitoring -> Stage 4 source table and gate -> time gate `received`; then the real archives read-only and a replay of `.github/workflows/daily.yml` in a throw-away clone of the committed HEAD. Files: `tests/test_stage5.py`, `tests/stage5_workflow_replay.py`, `tests/test_stage5_covday.py`, `tests/test_stage5_retrieval_day.py`. Old archives, operational folders and the workflow are unchanged.

**Results.** Independently verified (ChatGPT): 17 original integration tests; 7,616,952 historical weather-value comparisons matched; 88,725 live archive values matched; 90 original archive checksums matched; 14 monitoring-correction tests; 5 retrieval-correction tests. Reported by Claude Code, NOT independently rerun: eight injected defects all detected (mutation testing); workflow replay completed locally (independently reviewed, not rerun); final combined regression 37 tests, 36 passed, one expected workflow-replay skip; protected-file guard passed with three authorised exceptions (`covmonitor.py`, `assess_stage2.py`, `archivesrc.py`).

**Corrections (approved).** (1) `covmonitor.day_problem`: only a real calendar date written `YYYY-MM-DD`; a malformed coverage day (list, object, number, non-date string) is kept unchanged in `state.json`, excluded from active evidence and from day states/runs/flags, reported under `excluded` and as an `EXCLUDED` line by `assess_stage2.py`, never repaired; it previously raised `TypeError` on every later run. (2) `archivesrc.gate` uses the same check: an invalid day is the persistent block `coverage_day_invalid` (restoring the file does not reinstate it; a person clears it); a missing day stays `verification_record_missing`.

**Limitations and retained risks.** Stage 4 residual risks (1)-(6) unchanged; risk (7) closed for `covmonitor`, while `rawalign` with a malformed `coverage.start_utc`/`end_utc_exclusive` still aligns no values (fails closed). The `ResourceWarning: unclosed database` (`sourcetables.py`) seen in the runs is not investigated (TODO 34). `tests/test_receta.py` publication-delay failure is pre-existing and unchanged (TODO 26). Stage 5 is verification, not deployment evidence: no scheduled run, GitHub run or live collection used the new chain. Before forecasting is reactivated: A8 requirements (a) daylight saving and (b) receipt-based time gate, plus workflow failure isolation, deployment approval, forecast validation and a separate reactivation approval (TODO 36-41).

**Next development area (direction agreed 2026-12-11, nothing built):** historical weather data integrity under one common standard, with source-specific implementations allowed; representative samples first; existing datasets before new downloads; bulk ERA5 deferred until the dedicated server is operational and migration approved; NOAA GFS comparison independent; no source replacement or bulk GFS collection approved. DECISIONS 2026-12-11. The five preparation investigations for it closed 2026-12-12 (section D).

---

## B. Direct NOAA GFS as a candidate reference dataset (research checkpoint, approved 2026-12-06)

A **candidate**, not a validated replacement for anything. Bulk collection was not authorised until 2026-12-23, when Fabian approved and the server started it (B1 below); the comparison below was approved and has since been run (see the update in the list).

Approved parameters:
- Historical start 1 January 2022; area 20-50 S, 110-160 E.
- All four daily cycles; continuous hourly coverage where natively available.
- Variables: the approved surface fields and the five fields at each of 900, 850, 800 and 700 hPa, listed under "Approved GFS variables" below. Preserve native units, statistical processing metadata and analysis-versus-forecast provenance.
- Preferred storage: packed NetCDF with full source metadata, subject to a verified representative lossless conversion. Preserve original regional numerical information and provenance. **Accuracy takes priority over storage savings.**
- Inclusion of the higher-resolution surface-flux products is **undecided**, pending comparative testing.
- Approved initial comparison: 19 historical days plus 10 recent days. **Status 2026-12-12: collection done (19 historical + 17 recent days, 144 cycles); the scientific comparison was never run and remains outstanding (D5).** The earlier "paused pending Wi-Fi" status is superseded. [Update 2026-12-16: the comparison was run in M4 Batch C (REPORT_v2 §3, 2026-12-13/14) and again on 2026-12-16; GFS is kept as a complementary reference source, not a replacement or approved learning input; section L.]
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
- [Update 2026-12-16: re-derived from the 144 collected cycles, about 1.9 TB transferred and 80 GB stored for 2022 to now (N5); field-set equality still not checked.] The reported 77 GB / 1.9 TB / 14-16 GB a year estimate was made from one measured cycle; whether that cycle's field set equals this list is not recorded, so the estimate should be re-checked against this list.

For comparison only (neither is this approval): the ERA5 recent collector holds 13 surface fields and u, v, t at the same four levels (`scripts/fetch_era5_recent.py`), and the live Open-Meteo request is described in `src/pgforecast/rawfetch.py`.

### B1. Bulk collection from 2022-01-01 (Fabian's approval 2026-12-23; STARTED on the server; Claude Code's reports, not independently verified)

- **Approval and assumptions:** DECISIONS 2026-12-23. The collection uses the parameters above unchanged (area 20-50 S, 110-160 E; four cycles; anl and f000 to f006; the approved fields; lossless packed NetCDF). The scientific comparison is no precondition and scientific validation stays a separate requirement before any operational use. Inclusion of the higher-resolution surface-flux products stays undecided and is not collected.
- **How:** `scripts/gfs_reference/collect_gfs_bulk.py` drives the unchanged `fetch_gfs_ref.py`, `convert_cycle.py` and `verify_cycle.py` per cycle (newest first), publishes the NetCDF and records to `data/raw/gfs_bulk/` and removes the cycle's global GRIB2 subsets after the exact verification passed (the free disk, 1,450 GB, cannot hold the 1.9 TB of GRIB2). Service `deploy/altura-gfs-bulk.service`, enabled, 20 cycles at a time.
- Measured 2026-12-22/23 (Claude Code, server): one real cycle alone (the first, 20261221/18): 261 MB of GRIB2 fetched in 122 s, convert and exact verification about 80 s, NetCDF 11.6 MB, 333 messages exactly equal, 0 failures (the same counts as the earlier reference cycles). With 12 cycles at a time each cycle took about 280 s; with 20 at a time about 275 s (no slowdown, no provider errors, no failures), about 260 cycles an hour; server load about 7 of 16 cores. **Estimate:** 7,264 cycles in all (1,816 UTC days from 2022-01-01 to 2026-12-21), 144 of them already in the reference collection, leaving 7,120; about 265 MB transferred and 12 MB stored per cycle, so about 1.9 TB transferred and about 85 GB stored in all; at about 260 cycles an hour that is about 27 hours of running, i.e. 2 to 3 server days at the 07:00 to 21:10 AEDT operating hours. **Recovery tested on the real service:** (1) two restarts (parallelism changes) resumed from the work folders; (2) SIGKILL of the main process at 22:19:32Z: systemd restarted the unit by itself 10 minutes later (`RestartSec=600`, `NRestarts=1`), the start removed partial files and resumed the unfinished cycles with the finished ones skipped (6 done, 7,114 to collect). Not tested: a reboot for this unit (it uses the same user-manager and `WantedBy=default.target` mechanism that the ERA5 reboot test verified on 2026-12-22); the cases of a provider outage (exit 75), a missing day (404) and a failed verification are implemented but not exercised against the real provider. `tests.test_gfs_tools` gives the same 10 errors with and without the new script (the system Python has no netCDF4); no new automated tests were written. Sample of the provider index for 2021-12-31 to 2026-12-20 shows every approved field present (a read-only check of the small `.idx` files); the provider's data starts before 2022 (2021-03-01 is not available, 2021-12-31 is). Field-set equality with section B's list is by the existing fetcher's expected-field check (a cycle with a missing field is not accepted). Not done: the daily growth after the back-fill reaches 2022-01-01 (the script stops when finished; a later daily update needs its own decision), the independent re-verification of the bulk cycles with `scripts/verify_gfs_reference.py` (it reads only `data/raw/gfs_reference`), registering the finished files with the integrity records, commit, push.

### B2. Ongoing collection, registration and independent re-verification (Fabian's decisions 2026-12-23; Claude Code's reports)

- **Decisions:** the GRIB2 subsets are deleted after the exact verification (approved); all four daily releases are collected on an ongoing basis with new releases ahead of the backlog; GitHub synchronisation continues until migration is complete (DECISIONS 2026-12-23).
- **Follow mode** (`collect_gfs_bulk.py`, default; `--once` for a single pass): a release is tried from 4 hours after its nominal time and every 10 minutes until all 8 files exist (not published yet is not a failure for 36 hours); releases younger than 48 hours go first and have 2 extra slots, the backlog uses `--cycles-parallel` (20 in the unit). A scratch-folder test collected the four 2026-12-22 cycles first, each verified exactly.
- **Registration:** dataset `gfs_bulk` added to `src/pgforecast/histrecords.py`; 2,028 files recorded, `verify --level full` VERIFIED with 0 problems; re-run `register` as the backlog grows. ERA5 recent is not registered yet (preliminary months are replaced; design E7).
- **Independent re-verification:** three stored cycles re-fetched from NOAA and compared exactly with the stored NetCDF (see DECISIONS 2026-12-23 for the results); the finished ERA5 file checked with `sha256sum` and xarray. More samples from the older years should be taken once the backlog reaches them (not yet collected at the time of writing).
- **Limitation:** the checks are by the same author as the collector; the independent review is Fabian's and ChatGPT's step.

---

## C. Outstanding investigations

- **Both 2026-12-06 investigations are CLOSED (2026-12-12, Fabian):** the recent ERA5 stall (D2) and the original 43 GB storage reduction (D3). History: the stall was reported 2026-12-06 with state and cause not established; the 43 GB was reported the same day with cause not investigated.
- Findings still open after the 2026-12-12 closure are listed in D7. They are recorded, not resolved, and are not authorisation to change anything.

---

## D. Historical weather preparation research (Tasks 1-5; all CLOSED 2026-12-12 by Fabian)

**This section is the authoritative detailed record.** Other documents cross-reference it. Closing an investigation is not implementation and not scientific validation: nothing was built, downloaded, deleted or changed by these tasks. Labels: **verified** = checked by Claude Code on the laptop (dated); **reported** = from the task reports (Claude Code), reviewed by ChatGPT, laptop measurements not independently reproduced; **inferred**; **unknown**.

### D1. Task 1: physical dataset inventory (CLOSED)

| Source | Local coverage (reported unless marked) |
|---|---|
| Original ERA5 (`data/raw/era5/`) | 22 single-level months (`msl`, `tcwv`, 3-hourly), 2008-01 to 2009-10; **no pressure-level files** (verified 2026-12-12) |
| Recent ERA5 (`data/raw/era5_recent/`) | one file: preliminary (ERA5T, `expver` 0005) hourly surface data, 2026-11-01 to 2026-11-25, 13 variables, 600 steps (verified 2026-12-12) |
| BARRA-C2 (`data/barra2/`) | 2008-01 to 2026-07, 13,380 files (verified 2026-12-12) |
| NOAA GFS reference (`data/raw/gfs_reference/`) | 36 days (19 historical, 17 recent), 144 cycles; see D5 |
| Open-Meteo Single Runs | 237 daily runs, with identified partial coverage |
| Open-Meteo Historical and Previous Runs | existing archives with identified coverage and provenance limitations (A3; SPEC 1.4) |
| BOM observations | historical daily observations and ongoing station collection |
| Mystic (FreeFlightWx) | historical records from 2016 and ongoing collection |

### D2. Task 2: ERA5 stall investigation (CLOSED)

- **Cause (reported, most likely):** the recent collector (`fetch_era5_recent.py`, run with nohup) stopped during the laptop shutdown on 2026-12-02 and was never restarted. Its last log line is 2026-12-02 22:14 local, submitting the November pressure-level request (verified 2026-12-12).
- **Outstanding remote request:** `64e555c2-189d-4bd6-9467-4c94a3414dff` = recent ERA5 pressure levels (u, v, t at 900/850/800/700 hPa, hourly, 2026-11-01 to 25). Submitted 2026-12-02 22:14 local (verified), completed on CDS about 2026-12-03 (reported), never downloaded; its id is still in `data/raw/era5_recent/jobs.json` (verified). **Its result has most likely expired but this is unconfirmed:** ECMWF documentation states results are generally cached for about 1.5-2 days (the applicability of that page to the current CDS is unconfirmed). Plan for a new request if the data is ever needed (separate approval).
- **Other CDS requests from the logs (verified from `fetch.log`; result availability UNKNOWN; Copernicus not contacted, nothing retrieved):** (a) `98093499-6a69-4ec1-88a8-f1f9ef4b0499` = the original collector's request for `era5_single_2009_11` (msl, tcwv), submitted 2026-12-02 08:27:36; the local log ends at status "accepted"; reported completed but never downloaded; its id is still in `data/raw/era5/jobs.json`. (b) `37bfc438-4638-45af-b5a9-d875ab70b5a7` = the recent collector's resubmission for `era5r_single_2026_11` after `cc74b9ad` returned 600 steps against 624 expected (submitted 2026-12-02 18:49:58, re-attached 19:05); superseded duplicate: the log shows it succeeded at 22:04:59 and was downloaded, but failed verification (624 steps against 600 expected after the `LATEST_LAG_DAYS` edit) and was replaced by `eab0a261`, whose cached result (600 steps) was verified and saved. Its id is no longer in `jobs.json`.
- **Recovery limitations (reported; carry into the historical collection integrity design, TODO 34):** transient status-query errors can trigger duplicate requests; job ids are cleared before the file is verified; the original collector writes its job records non-atomically; the two collectors have independent locks; interrupted downloads have no byte-level resumption; preliminary and final files can overwrite earlier versions; fixed publication-lag assumptions can cause verification failures; the recent collector has no automatic restart.
- **State (verified 2026-12-12):** both collectors stopped; no ERA5 process running; `era5.service` inactive and disabled. Bulk ERA5 collection stays deferred until the dedicated server is operational and migration is separately approved.
- **Uncommitted edit preserved:** `scripts/fetch_era5_recent.py` `LATEST_LAG_DAYS` 6 to 7 (and its docstring). Five `tests/test_fetch_era5_recent.py` tests fail against it (reported, DECISIONS 2026-12-11); unresolved.

### D3. Task 3: storage reduction investigation (CLOSED)

- **Original "43 GB":** partly a GB-versus-GiB comparison. The actual reduction was about **27.2 GB (25.3 GiB)**, mainly a Thunderbird profile duplication (about 17.1 GB) and acro training videos (about 8.6 GB), plus smaller changes and measurement uncertainty. No material connection to ERA5 (reported).
- **Later reduction, 10 to 12 December (CLOSED 2026-12-12, explained):** 150.4 GiB available on 2026-12-10 07:30 (`df`, recorded by Task 3); 86.65 GiB (93,037,182,976 bytes) on 2026-12-12 (verified), a drop of **about 63.75 GiB**. Two language-model files were created after the 10 December measurement (verified 2026-12-12 with `stat`; Fabian reported them as downloaded on 11 December, but the file system records creation on 10 December):

  | File (`~/projects/self-hosted-ai/models/`) | Created | Allocated |
  |---|---|---|
  | `Qwen4-35B-A3B-uncensored-Q4_K_M/…Q4_K_M.gguf` | 2026-12-10 09:40 | 34,220,636 KiB (32.64 GiB) |
  | `Qwen4-35B-A3B-uncensored-IQ4_XS/…IQ4_XS.gguf` | 2026-12-10 16:42 | 31,793,752 KiB (30.32 GiB) |
  | **Total** | | **62.96 GiB** |

  Remaining unexplained difference: **about 0.8 GiB** over two days (inferred to be ordinary file churn; not investigated further, by decision). No other file over 500 MB was created or modified on the root file system since 2026-12-10 (verified). The 35 GiB GFS staging data predates the 10 December measurement and is not part of this drop.
- No cleanup or deletion is approved.

### D4. Task 4: representative scientific test samples (CLOSED)

About **3.1 GB of existing samples** proposed for integrity development (reported); the exact minimum selection is TODO 35. Keep complete GFS cycles for completeness and interval tests. The samples should cover surface and pressure-level variables; seasonal and geographic differences; instantaneous, averaged and accumulated variables; different time and coordinate conventions; leap days and daylight-saving boundaries; missing and partial records; preliminary and final product labels; GRIB2, NetCDF, compressed JSON, CSV and SQLite; numerical preservation, provenance and verified retrieval. Corruption and recovery tests use isolated modified copies and simulated failures. **Integrity samples are not scientific validation or training data.**

### D5. GFS reference collection (status correction; scientific research separate)

Collected: **19 historical days and 17 recent days (36 days), 144 complete cycles, 1,152 original GRIB2 subset files and 144 converted NetCDF files** (file counts verified 2026-12-12). Earlier numerical verification reported **47,952 exact message comparisons with zero failures** (reported). The comparison against BARRA-C2 and observations was **never run** and stays outstanding. [Update 2026-12-16: superseded; run in M4 Batch C (`evaluations/m4_batch_c/REPORT_v2.md` §3) and again on 2026-12-16; closed out in section L.] This supersedes "19 historical plus 10 recent days, paused pending Wi-Fi" in B. No source replacement and no bulk GFS collection is approved. This research stays independent of historical collection integrity development. The collection is included in the TODO 34 integrity audit (integrity only; no scientific methodology change, source replacement or additional collection).

### D6. Task 5: additional data requirements (CLOSED)

**No additional download is needed before development.** Existing data, the collection-integrity components and simulated failures are enough to start.

- **Existing real overlaps (verified 2026-12-12 from file dates and variables):** recent ERA5 and GFS recent, 2026-11-22 to 25 (surface temperature, dew point, 10 m wind, CAPE, cloud, surface pressure, boundary-layer height, radiation, precipitation, with real unit and interval clashes: cloud fraction vs %, accumulated J/m² vs averaged W/m², m vs kg/m², GFS `HPBL` units "unknown"); BARRA-C2 and the original ERA5 (`psl`/`msl`, 22 months); BARRA-C2 and the 19 GFS historical days; recent ERA5 and the BOM/Mystic observations (November 2026).
- **Existing conventions (verified):** latitude descending (ERA5, GFS) and ascending (BARRA-C2); `latitude`/`longitude` vs `lat`/`lon`; time as epoch seconds (`valid_time`), days since 1949-12-01, and forecast step in GFS variable names; unpacked float32 vs packed integers with scale factors; pressure level as a scalar coordinate (BARRA-C2) or in variable names (GFS); per-time `expver` labels (ERA5).
- **The two ERA5 collections share no single-level variable and do not overlap in time** (verified); nothing to reconcile.
- **Deferred, each needing separate approval when required:** (1) a real ERA5 pressure-level sample before full ERA5-specific integrated verification (proposed minimum 1-2 days, 2026-11-22/23, u, v, t at 900/850/800/700 hPa, the usual area and grid, about 11-22 MB estimated; best taken on the server with the request shape used there); (2) a real matched preliminary-to-final ERA5 sample once final data exists (November 2026 final inferred about February 2027); (3) real alternative longitude conventions and overseas grids when a site outside Australia is added.
- **Request-versus-delivery evidence (inferred from `data/raw/era5_recent/fetch.log`, not independently confirmed):** CDS job `cc74b9ad` was reported successful but returned 600 hourly steps when 624 (26 days) had been requested; a later job returned 624 once the 26th existed. Completeness must therefore be checked against the original request specification, never the provider's success status (TODO 34).

### D7. Open findings after closure (recorded, not resolved, not expanded)

- Storage: about 0.8 GiB of the 10-12 December reduction unexplained (D3).
- `era5.service` unit file modified 2026-12-08 09:29 AEST (verified); origin unknown; service inactive and disabled; not modified.
- One local operational archive file differs from its committed counterpart.
- Duplicate Mystic historical files exist.
- Source tables reported stale during the inventory (`build_source_tables.py` not run; no rebuild authorised).
- BARRA-C2: float32 conversion not shown to preserve upstream values losslessly; variable-specific time semantics and product-version information to be verified (TODO 34). Update 2026-12-12: audited in E3 (product version absent from the files; time meaning per variable recorded; gust interval and float32 equality still unknown).
- Existing historical provenance limitations (A3).
- `ResourceWarning: unclosed database` in `sourcetables.py` (TODO 34). Update 2026-12-12: investigated in E5 (the warnings in the test runs come from test code; one production defect in `sourcetables.verify()`); correction approved, not implemented (TODO 42). Update 2026-12-12: corrected and locally tested (G1), awaiting independent verification.

---

## E. Historical weather data integrity audit (TODO 34; investigation CLOSED 2026-12-12 by Fabian)

**Status.** Read-only investigation by Claude Code (2026-12-12); reviewed by Fabian with ChatGPT; nine design decisions, the eight-stage development sequence and formal closure of TODO 34 approved 2026-12-12. **Closure is of the investigation only: nothing was implemented, downloaded, converted, rebuilt or deployed.** Labels: **V** verified by Claude Code on the laptop 2026-12-12 (code, files or test runs); **R** reported in earlier records, not reproduced; **I** inferred; **U** unknown. **Independent review:** ChatGPT inspected the relevant GitHub documentation and code and confirmed the memory-efficiency limitation of `archivestore.durable_write`, the time-gate behaviour and the database connection exception-handling gap. **Local dataset findings and Claude Code's test results were NOT independently reproduced.**

### E1. Scope and method

Actual collection, storage, verification and retrieval code of: ERA5 original (`fetch_era5.py`, read only, not modified) and recent (`fetch_era5_recent.py`, read only; its uncommitted lag edit preserved), BARRA-C2 (`fetch_barra2.py`, `data/barra2/`), the NOAA GFS reference tools (`data/raw/gfs_reference/tools/`, outside Git), BOM (`collect_bom.py`, `fetch_bom_dwo.py`), Mystic (`collect_ffwx.py`, `fetch_ffwx.py`, `ffwx.py`), Open-Meteo Historical/Previous (`fetch_forecasts.py`) and Single Runs (`fetch_single_runs.py`), flight importers (`igc.py`, `xcontest.py`), and `sourcetables.py`, `timegate.py`, the Stage 1-4 modules. NetCDF attributes were read with the project interpreter; manifests were counted. No network, no writes to the repository or datasets; temporary scripts only in the session scratch folder.

### E2. Existing protection by source (V unless marked)

| Source | Originals preserved | Checksum | Write | Verification at collection | Provenance / versions | Recovery |
|---|---|---|---|---|---|---|
| ERA5 original | multi-month answers split and re-encoded (`split_months`) | none | `.part` + rename, no fsync; `jobs.json` written non-atomically | opens, variables, grid, every step, data at sampled steps | manifest `downloaded_at`, `preliminary_expver5`; preliminary **overwritten** by a refresh | re-attach via `jobs.json` |
| ERA5 recent | **not preserved** when CDS answers a zip (merged and re-encoded, zip deleted) | none | `.part` + rename, no fsync | same; data checked at 3 steps only | `preliminary` flag; overwritten by a refresh; request spec only in code | job id cleared **before** verification (D2) |
| BARRA-C2 | **not preserved**: box slice, cast to float32, all global attributes dropped | none | `.tmp` + rename, no fsync | **none** (an existing file counts as done) | URL uses `latest/` (product version **U**); retrieval time = file mtime only | rerun skips existing files |
| GFS reference | **byte-exact** GRIB2 message subsets + source `.idx` | SHA-256 per file and per index | fsync + read-back + `os.replace`; `.idx` and NetCDF without directory fsync | every message's structure, count, length, parameter code; converted NetCDF values compared exactly (`verify_cycle.py`) | URL, ETag, Last-Modified, `retrieved_utc`, statistical-processing keys per variable | manifest append + fsync; `.part` |
| BOM | selected JSON fields only | none | **direct whole-file rewrite** | none beyond de-duplication | no retrieval time; a BOM revision replaces the earlier value | rerun |
| BOM DWO | CSV as received | none | direct `write_bytes` | HTTP 200 only | current month overwritten | rerun |
| Mystic | raw only in `data/ffwx/historic/`; ongoing collection keeps 10-minute bins | none | **direct whole-file rewrite** | impossible values blanked | no retrieval time; saved row never changed, thinned replaced by full | rerun (24 h window) |
| Open-Meteo hist/prev | **not preserved** (SQLite rows; all-null hours skipped) | none | SQLite commit per chunk | none | `fetch_log` retrieval time; `INSERT OR REPLACE` overwrites; issue time impossible (A3) | `fetch_log` |
| Open-Meteo Single Runs | hourly block only (coordinates, elevation, units dropped) | none | direct write | none | issue time **confirmed** (`run`); no retrieval time | rerun |
| Flights | IGC files and saved pages kept by their owners | IGC SHA-1 (duplicate detection) | SQLite | low-rate flag | `imported_utc`; XContest `INSERT OR IGNORE` | rerun |

Source tables cover BOM, Mystic, Open-Meteo, flights and a BARRA-C2 index; not ERA5 or GFS. Freshness for BARRA-C2, Mystic raw and Single Runs uses names, sizes and mtimes only.

### E3. Verified gaps and consequences

1. **BARRA-C2 provenance (V):** no product version, licence, tracking id or history in the files; `latest/` in the URL means a later NCI version would silently differ. `pr` keeps `bounds: time_bnds` without the variable. Float32 equality with upstream is **U** (needs a network read). `ua850` has 25,023 masked values in 2024-01 (I: 850 hPa below terrain; must read as not applicable, not missing).
2. **BARRA-C2 time meaning by variable (V):** `pr`, `rsds`, `cll` hourly means stamped HH:30; `tas`, `uas`, `psl`, `zmla` points at HH:00; `wsgs` and `CAPE` have no `cell_methods`, so the gust interval is **U**: if it covers the hour after the stamp, the `timegate` `barra` kind would admit up to one hour of future information (I). Local coverage complete: 13,380 files = 20 variables x 3 boxes x 223 months; no "GAVE UP" in the logs.
3. **ERA5 (V):** zip answers re-encoded (dropping the original encoding is I, from xarray behaviour); preliminary overwritten by final; job id cleared before verification; data checked at 3 steps; `tp`/`ssrd` are hourly accumulations ending at `valid_time` (GRIB `stepType=accum`, m and J m-2), recorded only in file attributes. Short delivery under a successful CDS status (`cc74b9ad`, R) is caught by the step check, but no request record is stored.
4. **GFS reference (V):** collection and conversion tools are outside Git; their interpreter is `data/raw/gfs_reference/venv` (ecCodes 2.50); the `ndata` check in `fetch_gfs_ref.py` is dead code (`... and False`; the grid-point count check still works); `.idx` written directly; no directory fsync. Manifest: 1,152 records, 1,152 unique keys, all `ok`, no warnings; 144 conversions. The 47,952 exact comparisons remain R.
5. **BOM (V):** a crash during the rewrite would leave a truncated CSV (I: on the runner it could be committed); original JSON not kept; revisions overwrite; `rain_trace` accumulates since 09:00 local (not recorded); no retrieval time.
6. **Mystic (V):** `obs_time_utc` is the start of a 10-minute bin; the `event` gate kind uses it as the known time (up to 10 minutes early); direct rewrites; duplicate historic files remain (D7, R).
7. **Open-Meteo history (V):** dropped all-null hours make missing and not served indistinguishable; re-downloads overwrite; model cell and elevation not stored. Single Runs: direct write, no retrieval time, keys renamed for a single model.
8. **Source-table freshness (V):** size and mtime fingerprints do not detect a same-size change with a restored mtime (design choice, recorded).

### E4. Reusable components (assessment)

- `archivestore` helpers (`fsync_dir`, `link_noreplace`, `sha256_hex`, `checksum_record`, `isolate`): reusable in principle. **`durable_write` reads the whole file into memory and must not be applied directly to large gridded files** (review refinement); large files need incremental hashing.
- `archivestore.Collection`/journal/`recover`: forecast-specific (small JSON bodies); not for gridded downloads.
- `archivesrc.gate` and the persistent block record: the verify-on-read and manual-clearance pattern is reusable; the code is forecast-archive-specific.
- `sourcetables` freshness, `require_fresh`, `verify`: keep; checksum-based fingerprints where a manifest exists.
- `timegate`: keep; the `barra` and `event` kinds use the end or start of the observation interval, which is **not** publication or availability time (review refinement).
- `receta`, `tzlookup`: no change required. `rawarchive` UTC helpers reusable; `rawalign`, `covmonitor`, `coverage_register`, `pointids` stay forecast-specific (the versioned register idea is reusable).

### E5. Database connection warnings (Stage 5 report)

- **Verified:** with a connection-tracking wrapper, every unclosed connection in `tests.test_sourcetables` (23), `tests.test_stage4` (22) and `tests.test_stage5` (16) was opened by test code (`test_sourcetables.py` own connections; helper `tests/test_stage4.py:41`); `test_stage5_retrieval_day` and `test_stage5_covday` none. All those tests passed (test_stage5: one expected skip). Production code left 0 connections open in these runs; the Stage 5 attribution to `sourcetables.py` does not hold for them. Subprocess children were not tracked.
- **Verified production defect:** `sourcetables.verify()` (line 829) has no `try/finally`; a failing query leaves its connection open (reproduced).
- **Inferred, not reproduced:** [Update 2026-12-12: all three reproduced, plus a fifth defect in `build()`; corrected and locally tested, G1.] `build_forecast_fc` (line 193) and `_copy_sqlite_table` (line 523) close their read-only connection only after success; `open_db` if its PRAGMA fails. Scripts that never close: `fetch_forecasts.py`, `init_db.py`, `scoreboard.py:176`; `xcontest.py`, `igc.py`, `chatlog/store.py` return connections to callers.
- **Consequence (I):** no data risk (read-only or autocommit connections, closed on deallocation); noise that can hide real warnings; a read lock held until garbage collection. Not in the daily job.

### E6. Representative sample limitations

No ERA5 pressure-level file and no preliminary/final pair; one preliminary ERA5 recent file; BARRA-C2 three small boxes with no upstream original to compare; GFS 36 days, steps 0-6 only; Mystic thinned rows unusable for wind; no overseas grid. Integrity samples cannot show upstream BARRA-C2 float32 equality, ERA5 version-change behaviour or real CDS short deliveries; those need simulated failures or the deferred downloads (D6), each separately approved. Corruption tests use isolated copies.

### E7. Approved design decisions (Fabian, 2026-12-12)

1. **Existing historical data:** retain all existing datasets; record provenance and verification limitations; establish checksums against future corruption **without claiming retrospective verification of the original downloads**; no re-downloads or conversions.
2. **Common integrity architecture:** one shared integrity standard, reusing existing components wherever practical, with source-specific collection and storage implementations.
3. **Storage and verification:** native scientific formats; SQLite indexes gridded datasets rather than storing every atmospheric value; incremental hashing and memory-efficient verification; full verification at collection, transfer or change, and before scientific analysis and model training; lightweight routine retrieval checks and periodic full checks permitted, with verification levels explicitly distinguished.
4. **Scientific time integrity:** separate valid time, observation interval, issue time, publication time, retrieval time and revision time; distinguish confirmed, estimated and unknown availability; never treat estimated availability as verified; preserve existing benchmarks; operational time-gate changes need separate approval.
5. **GFS tools:** bring collection and conversion scripts under version control, record dependencies and versions, preserve numerical results, correct the identified verification defects; raw datasets and virtual environments stay outside Git.
6. **Database connections:** correct the identified connection-handling defects and test closure under normal and exceptional conditions.
7. **BOM and Mystic:** develop and test atomic writes, original response preservation, retrieval timestamps, checksums, revision preservation, duplicate prevention and interrupted-collection recovery; operational collection unchanged until separate deployment approval.
8. **ERA5:** both collectors and `era5.service` untouched; shared integrity components developed with existing samples; ERA5-specific implementation and full integrated verification deferred until the self-hosted server is operational and migration is separately approved.
9. **Development sequence:** the eight stages in E8, each with separate approval, testing and independent verification.

**Independent review refinements (recorded as requirements):** newly established historical checksums do not prove original download integrity; file size and modification time checks are not equivalent to checksum verification; observation interval end does not establish publication or availability time; `archivestore.durable_write` reads entire files into memory and must not be applied directly to large gridded datasets; manifest publication and recovery must prevent inconsistent file and manifest states; representative test samples must precede shared integrity implementation.

### E8. Approved development sequence (none started at approval; each needs its own approval, tests and independent verification) [Update 2026-12-12: Stage 1 (TODO 35) CLOSED, F11; Stages 2-4 (TODO 42-44) locally implemented and tested under delegated authority, awaiting independent verification, G] [Update 2026-12-12: independent review round 1: TODO 42 passed its supported checks; TODO 43 and 44 corrected for findings A-G and locally tested, G5] [Update 2026-12-12: review round 2: TODO 42 and 44 pass the supported independent review; TODO 43 corrected for two further findings (H, I), awaiting re-verification, G6]

| Stage | Scope | TODO |
|---|---|---|
| 1 | Representative historical test samples | 35 |
| 2 | Database connection correction | 42 |
| 3 | Shared integrity, checksum, manifest and recovery functions | 43 |
| 4 | Common timestamp, availability and provenance definitions | 44 |
| 5 | GFS tools and verification corrections | 45 |
| 6 | Existing historical dataset integrity records | 46 |
| 7 | BOM and Mystic collector improvements | 47 |
| 8 | Integrated regression, retrieval and failure-recovery testing | 48 |

All development is directed towards the permanent self-hosted server architecture. **Next task: TODO 35 (Stage 1), not yet authorised for execution.** [Kept as recorded at approval; TODO 35 was later authorised and closed 2026-12-12, F11.] Open findings in D7 and the limitations above remain unresolved.

---

## F. Representative historical test dataset (TODO 35, Stage 1 of the historical integrity sequence; IMPLEMENTED and LOCALLY TESTED 2026-12-12; independent review round 1 and 2 corrections made, see F9 and F10; CLOSED 2026-12-12 by Fabian after ChatGPT's final independent review, local Git checkpoint, see F11)

**Status and labels.** Built by Claude Code on the laptop on 2026-12-12 under Fabian's TODO 35 approval. **V** = verified by Claude Code on the laptop (command run, result seen); **R** = reported from earlier records, not reproduced; **I** = inferred; **U** = unknown. Nothing here has been independently verified. **Not scientific validation and not training data.** The checksums describe the files as they are now: **they do not establish that the original provider downloads were intact.** Later stages (TODO 42-48) are not started; no shared integrity library, quarantine, recovery or manifest-recovery logic exists.

### F1. What was built (V)

| File | Role |
|---|---|
| `tests/samples/historical_v1/manifest.json` | the sample manifest (98 samples; one sample per line; 295 kB) |
| `scripts/verify_test_samples.py` | read-only verifier (also holds the per-format inspectors) |
| `scripts/build_test_samples.py` | freezes the few samples that have no stable file and writes the manifest from the files (`freeze`, `manifest`, `ledger`, `compare`); never overwrites or touches an original; since round 1 every write is confined and exclusive (F9) |
| `tests/test_historical_samples.py` | 34 tests at first delivery, 53 after review round 1 (synthetic fixtures for every format, real-sample copies, path safety, hashing memory, command line; round 1 adds malformed manifests, index selection, relocation) |
| `tests/test_build_test_samples.py` | 37 tests added in review round 1 (builder write safety, freezing, manifest baseline; synthetic fixtures only) |
| `data/test_samples/historical_v1/` (Git-ignored) | the 7 frozen samples and `freeze_record.json` (6.5 MB) |

The builder is an addition to the two files the task named: the manifest holds observed metadata for 98 files, which cannot be kept honest by hand, and the frozen samples need a recorded method. Fabian may drop it from the commit; the manifest and verifier do not import it.

### F2. Selection and storage (V)

98 samples, **1,428,941,210 bytes (1.429 GB, 1.331 GiB) referenced**, against the approved ~3.1 GB. Of that, **1,422,456,764 bytes (1,422 MB) are existing originals referenced in place (no additional storage)** and **6,484,446 bytes (6.5 MB) are frozen samples (the only additional physical data)**; plus the 295 kB manifest and 100 kB of reports in `evaluations/todo35/`. Free disk 90,783,645,696 bytes before, 90,766,360,576 after (the difference includes the frozen files, the manifest, the reports and the new code). Temporary test copies: removed.

| Source | Samples | Bytes | Why necessary |
|---|---|---|---|
| ERA5 original | 1 (`era5_orig_2008_02`) | 18.3 MB | final (`expver` 0001), 3-hourly, msl/tcwv, leap day, epoch-second time |
| ERA5 recent | 1 (`era5_recent_2026_11`, the largest) | 280.3 MB | preliminary (`expver` 0005), hourly, 13 variables, accumulated `tp`/`ssrd`, partial month, overlaps GFS and observations |
| BARRA-C2 | 11 | 1.5 MB | three boxes; `tas` point values (HH:00), `pr` hourly mean (HH:30), `wsgs` no cell_methods, `psl` overlapping ERA5, `ua850` with masked values, leap months, April 2026 (UTC month with the 2026-04-05 date), summer/winter overlapping GFS |
| GFS reference | 68 = 4 complete cycles x (8 GRIB2 subsets + 8 source indexes + 1 NetCDF) | 1,080.2 MB | four seasons (2026-01-25 00Z, 2026-04-08 00Z, 2026-07-14 12Z, 2026-11-23 12Z); the last overlaps recent ERA5 and the observations; analysis, instantaneous and averaged/accumulated steps; packed NetCDF |
| BOM observations | 2 (frozen Git blobs) | 0.1 MB | a full station file and a short one |
| BOM DWO | 2 | 6 kB | a closed month and a month in progress when downloaded; Latin-1 text |
| Mystic raw | 4 (2 whole historic files, 2 frozen excerpts) | 46.9 MB | two timestamp encodings; leap day; repeated local hour at the 2024-04-07 transition |
| Mystic aggregated | 2 (frozen) | 0.6 MB | thinned and full rows; the BOM-layout file with empty columns |
| Open-Meteo history/previous | 1 frozen SQLite subset | 0.7 MB | missing-hour day, both 2026 transition dates, 2024-02-29, five models, three sources |
| Open-Meteo Single Runs | 4 | 66 kB | both transition dates, the partial run 2026-06-11, an ordinary run |
| Daily job archive | 2 compressed JSON | 0.2 MB | first file and the one with most nulls (35%); local `+11` offset |

Frozen samples (Git-ignored, `data/test_samples/historical_v1/`): `bom_obs_94889`, `bom_obs_94884` and `mystic_obs_ffwx_1234` are **Git blobs of HEAD `a024a94`** (blob ids recorded; the working files equalled the blobs at freeze time); `mystic_aggregated_ffwx` is a copy of `data/ffwx/mystic.csv` (size, mtime and SHA-256 identical before and after the copy; the live file is rewritten by a daily timer); the two Mystic excerpts are verbatim rows of `mystic_2024-H1.csv` by local date (source SHA-256 recorded); `openmeteo_hist_prev_subset` was made with **`sqlite3.Connection.backup()` from a `mode=ro` connection** into a scratch file (row counts equal before and after: 2,674,538), then two points x eight UTC days were copied into the sample (3,222 `fc` rows) and the scratch file removed. No immutable mode, no plain copy of an active database.

### F3. Coverage matrix (V; generated from the manifest, rebuilt by `build_test_samples.py manifest`)

Requirement list below; the manifest's `coverage` block names every supporting sample ID. **One requirement is partial; none is a gap.**

| Requirement | Status | Samples | Supporting sample IDs (examples) |
|---|---|---|---|
| `coord_names_variants` — different coordinate names | covered | 17 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +10 more; GFS 4 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `dst_dates_utc` — the Australian daylight-saving transition dates inside UTC-stamped data | covered | 4 | barra_bright_tas_202604; openmeteo_hist_prev_subset; openmeteo_single_2026-04-05; +1 more |
| `dst_local_encoding` — Australian daylight-saving transition inside a local-time text encoding | partial | 1 | mystic_raw_2024_dst_excerpt |
| `float_values` — floating-point values | covered | 20 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +17 more |
| `fmt_csv` — CSV | covered | 10 | bom_dwo_3027_202604; bom_dwo_3027_202611; bom_obs_94884; +7 more |
| `fmt_grib2` — GRIB2 | covered | 32 | GFS 32 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `fmt_json` — plain JSON | covered | 4 | openmeteo_single_2026-04-05; openmeteo_single_2026-06-11; openmeteo_single_2026-10-04; +1 more |
| `fmt_json_gz` — compressed JSON | covered | 2 | forecast_archive_2026-11-25T0110Z; forecast_archive_2026-11-26T0308Z |
| `fmt_netcdf` — NetCDF | covered | 17 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +10 more; GFS 4 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `fmt_sqlite` — SQLite | covered | 1 | openmeteo_hist_prev_subset |
| `geographic_boxes` — geographical differences (the three BARRA-C2 boxes) | covered | 3 | barra_bright_tas_202402; barra_nw_tas_202402; barra_sw_tas_202402 |
| `lat_ascending` — latitude ascending | covered | 11 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +8 more |
| `lat_descending` — latitude descending | covered | 38 | era5_orig_2008_02; era5_recent_2026_11; GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `leap_day` — leap days | covered | 9 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +6 more |
| `missing_masked` — missing or masked values | covered | 2 | barra_bright_ua850_202401; openmeteo_hist_prev_subset |
| `missing_partial` — partial data (partial runs, partial months, short stations) | covered | 8 | barra_bright_ua850_202401; bom_dwo_3027_202611; bom_obs_94884; +5 more |
| `mystic_thinned` — Mystic thinned observations | covered | 1 | mystic_aggregated_ffwx |
| `openmeteo_missing_hours` — Open-Meteo missing-hour behaviour | covered | 1 | openmeteo_hist_prev_subset |
| `openmeteo_partial_run` — Open-Meteo partial-run behaviour | covered | 1 | openmeteo_single_2026-06-11 |
| `overlap_barra_era5` — existing BARRA-C2 and original ERA5 overlap | covered | 2 | barra_bright_psl_200802; era5_orig_2008_02 |
| `overlap_barra_gfs` — existing BARRA-C2 and GFS historical overlap | covered | 31 | barra_bright_tas_202601; barra_bright_tas_202604; barra_bright_tas_202607; +1 more; GFS 27 files (20260125_00, 20260408_00, 20260714_12) |
| `overlap_era5_gfs` — existing ERA5 and GFS overlapping period (2026-11-22 to 25) | covered | 10 | era5_recent_2026_11; GFS 9 files (20261123_12) |
| `overlap_era5_obs` — existing recent ERA5 and BOM/Mystic observation overlap (November 2026) | covered | 2 | bom_obs_94889; mystic_aggregated_ffwx |
| `packed_values` — packed integer values with scale and offset | covered | 36 | GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `preliminary_label` — preliminary or final product labels | covered | 2 | era5_orig_2008_02; era5_recent_2026_11 |
| `pressure_coordinate` — pressure level stored as a coordinate | covered | 2 | barra_bright_ua850_202401; barra_bright_ua850_202607 |
| `pressure_in_name` — pressure level stored in variable names | covered | 4 | GFS 4 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `seasonal` — seasonal differences | covered | 44 | barra_bright_tas_202402; barra_bright_tas_202601; barra_bright_tas_202604; +5 more; GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `src_barra_c2` — BARRA-C2 (all three boxes) | covered | 11 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +8 more |
| `src_bom_dwo` — BOM Daily Weather Observations | covered | 2 | bom_dwo_3027_202604; bom_dwo_3027_202611 |
| `src_bom_obs` — BOM station observations | covered | 2 | bom_obs_94884; bom_obs_94889 |
| `src_era5_original` — ERA5 original historical collection | covered | 1 | era5_orig_2008_02 |
| `src_era5_recent` — ERA5 recent collection | covered | 1 | era5_recent_2026_11 |
| `src_daily_job_archive` — daily job forecast archive (compressed JSON, Git-tracked) | covered | 2 | forecast_archive_2026-11-25T0110Z; forecast_archive_2026-11-26T0308Z |
| `src_gfs_reference` — NOAA GFS reference dataset (complete cycles: original GRIB2 subsets, indexes and converted NetCDF) | covered | 68 | GFS 68 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `src_mystic_aggregated` — Mystic aggregated (10-minute) observations | covered | 2 | mystic_aggregated_ffwx; mystic_obs_ffwx_1234 |
| `src_mystic_raw` — Mystic FreeFlightWx raw observations | covered | 4 | mystic_raw_1a; mystic_raw_2023h2; mystic_raw_2024_dst_excerpt; +1 more |
| `src_openmeteo_hist_prev` — Open-Meteo Historical Forecast and Previous Runs | covered | 1 | openmeteo_hist_prev_subset |
| `src_openmeteo_single` — Open-Meteo Single Runs | covered | 4 | openmeteo_single_2026-04-05; openmeteo_single_2026-06-11; openmeteo_single_2026-10-04; +1 more |
| `time_days_since` — time as days since a reference date | covered | 11 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +8 more |
| `time_epoch_seconds` — time as epoch seconds | covered | 2 | era5_orig_2008_02; era5_recent_2026_11 |
| `time_local_string` — time as a local-time text string | covered | 9 | bom_obs_94884; bom_obs_94889; forecast_archive_2026-11-25T0110Z; +6 more |
| `time_step_in_name` — forecast step encoded in variable names | covered | 4 | GFS 4 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `time_utc_string` — time as a UTC text string | covered | 9 | bom_obs_94884; bom_obs_94889; mystic_aggregated_ffwx; +6 more |
| `units_variants` — different units and unit conventions | covered | 30 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +23 more; GFS 4 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `var_accumulated` — accumulated variables | covered | 29 | era5_recent_2026_11; GFS 28 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `var_averaged` — averaged variables | covered | 29 | barra_bright_pr_202402; GFS 28 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `var_instantaneous` — instantaneous variables | covered | 47 | barra_bright_psl_200802; barra_bright_tas_202402; barra_bright_tas_202601; +8 more; GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `var_pressure_level` — pressure-level variables | covered | 45 | barra_bright_ua850_202401; barra_bright_ua850_202607; forecast_archive_2026-11-25T0110Z; +6 more; GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |
| `var_surface` — surface variables | covered | 54 | barra_bright_pr_202402; barra_bright_psl_200802; barra_bright_tas_202402; +15 more; GFS 36 files (20260125_00, 20260408_00, 20260714_12, 20261123_12) |

**Partial coverage (reason recorded in the manifest):** `dst_local_encoding`. Only the Mystic raw excerpt carries a daylight-saving transition inside a local-time text encoding (verified: local text `2024-04-07 02:xx` occurs at two UTC hours, 15 and 16, so a local string alone is ambiguous). No saved BOM, Open-Meteo archive or other local-time file spans a transition: the daily job archive starts 2026-11-25 and the first transition it can cross is about 2027-03-29 (inferred). The transition *dates* are present in UTC-stamped data (`dst_dates_utc`: Single Runs 2026-04-05 and 2026-10-04, the Open-Meteo subset, BARRA-C2 2026-04), which proves nothing about local-time handling.

**Observations behind the tags (V):** ERA5 original `expver` 0001, recent `expver` 0005 (agrees with the collection manifest); `tp`/`ssrd` carry `GRIB_stepType: accum`; BARRA-C2 `ua850` 2024-01: 25,023 of 139,128 values masked (matches the earlier E3 count), pressure 850 as a scalar variable, latitude ascending; GFS GRIB2 subsets are the **global** 0.25 degree grid (1440 x 721, latitude 90 to -90, scanning mode 0) while the NetCDF is the regional 121 x 201 conversion with 333 packed `uint16` variables (one duplicated name `__dup2` for a repeated APCP field); the Mystic aggregated sample has 4,176 thinned and 2,183 full rows of 6,359; Single Run 2026-06-11 has 32 variables instead of 48 and 1,443 of 2,304 values null; Open-Meteo `bom_access_global` on 2025-07-06 has 2 rows across the 2 sample points instead of 48 (all-null hours were skipped at collection); archive responses carry `utc_offset_seconds` 39600. **GFS `.idx` files are the provider's index of the whole source file (743 lines for a 45-message subset), not of the subset**: the verifier checks only that its reference time matches its GRIB2 file (an earlier assumption that offsets would match was wrong and was corrected during testing). Every GFS GRIB2 sample's SHA-256 equals the SHA-256 recorded at collection time in `manifest.jsonl` (V, 68 files with their indexes), and every file's parsed message count, parameter triples and byte offsets equal the collection manifest's per-message records (V).

### F4. Manifest and verifier design (V)

- **Manifest** (`manifest_version` 1). Per sample: `id`, `source`, `product`, `format`, `path` (relative to the sample root), `storage` (`direct` = existing file referenced in place, `frozen`), `stable` (why it can be treated as stable), `size_bytes`, `sha256`, `expected` (what the inspector reads from the file: dimensions in order, coordinates with direction and step, decoded time axes with first, last, step set and leap-day flag, variables with dtype, units, scale/offset, fill value, `cell_methods` and `GRIB_*` attributes, pressure levels, string variables such as `expver`, missing/NaN counts and raw min/max per variable; GRIB2 message count, parameter triples, templates, statistical-processing types and time ranges, grid and scanning mode, reference times; CSV headers, encoding, row counts, empty counts, first/last time values and value counts; SQLite tables, schema digest, row counts, per-table content digests, time probes; JSON null counts and time axes), `provenance`, `tags`, `evidence`, `limitations`, `unknown` (metadata that is not available and is left unknown), `options` and `index_of`. Top level: `coverage` (requirement, status, reason, sample IDs), `known_gaps`, `checksum_meaning`. Expected metadata is written by the builder **from the files**, not typed in.
- **Sample root.** `--root`, else `ALTURA_SAMPLE_ROOT`, else the repository root. The manifest holds no absolute path and no home directory (tested). `resolve_sample_path` refuses empty, absolute, drive-letter, backslash, NUL, `.` / `..` / empty components and **any symbolic link below the root**, and re-checks the real path stays under the root.
- **Verifier checks per sample, in order:** path, existence, regular file, size, SHA-256 (incremental: one reusable 1 MiB buffer, no whole-file read), then the content re-inspected with `netCDF4`, a pure-Python GRIB2 section walker (seeks over the data sections; no ecCodes in the project environment), `csv`, `sqlite3` (`mode=ro`, never immutable) or `gzip`/`json`, compared with `expected`. Failure codes: `METADATA`, `PATH`, `MISSING`, `NOT_FILE`, `SIZE`, `SHA256`, `CONTENT`, `CONTENT_MISMATCH`. NetCDF data are read raw (no mask/scale) in chunk-aligned slabs with a 1 MiB HDF5 chunk cache. Size and modification time are never used as integrity evidence. Exit 0 pass, 1 a sample failed, 2 usage or manifest error. Output has no timestamps and is sorted.
- **Memory finding fixed during the build (V):** the first version peaked at 923 MiB on the 280 MB ERA5 file because HDF5's default per-variable chunk cache grew across 13 variables; a 1 MiB cache and chunk-aligned reads reduced it to 195 MiB with identical output. `archivestore.durable_write` was not used (E4).

### F5. Results (V, 2026-12-12; reported by Claude Code, not independently verified)

- **Verifier:** 98 of 98 samples pass; two consecutive runs byte-identical (text and `--json`); runs from `/` (another working directory) with the default root and with `ALTURA_SAMPLE_ROOT`; 4.7 s, peak 195 MiB (`--no-content`: 0.7 s, 26 MiB).
- **Incremental hashing:** the largest sample (280,267,449 bytes): peak RSS **19.7 MiB** hashing incrementally against **285.9 MiB** reading the whole file (same SHA-256). A unit test hashes a 400 MB sparse file in a child process and requires growth under 40 MiB.
- **Portability:** a copy of 28 samples (42 MB) in another root verified with only `ALTURA_SAMPLE_ROOT` from another directory (28 passed); the other 70 samples failed because their files were absent from that root (expected); a missing root exits 2.
- **Corruption tests** (synthetic fixtures of all seven formats; plus copies of ten real samples with all four modifications and a missing file): single-byte flip, truncation, missing file, appended bytes, same-length edit and edit with the modification time restored. Every one is detected with the expected code (`SHA256`; also `SIZE` for truncation and appended bytes; `SIZE` absent for same-length changes; `MISSING`); unmodified controls pass; a test shows a size-and-mtime check is fooled by the restored-mtime edit while the checksum is not; damaged NetCDF, GRIB2, gzip JSON and SQLite fail the content check even when size and SHA-256 were regenerated; a changed SQLite row is caught by the table digest alone. Copies: made inside `evaluations/todo35/test_tmp/` (verified Git-ignored, free space checked), one sample at a time, link count 1, not the same file, not a symlink, removed afterwards; originals checked unchanged after each.
- **Original preservation:** ledger of 100 paths (the 91 referenced originals, the sources of the frozen samples, the three Git-tracked observation files, the GFS collection manifest and the two ERA5 collector scripts; each with size, mtime in ns, SHA-256 and link count) identical before and after: 0 differences; the ERA5 lag diff byte-identical to the baseline (SHA-256 `82866e65350f267f7a5770224def88c36767376be407c47852ec21054cf3f87d`); no file outside the new ones changed (marker scan). No independently occurring operational change was seen during the task.
- **Tests:** `tests.test_historical_samples` 34 tests OK, no skips. Regression (Python-level socket guard, `TMPDIR` inside the repository): batch 1 (`test_stage3`, `_corrections`, `_reconcile`, `test_timegate`, `test_ffwx`, `test_collect_ffwx`, `test_stage2_corrections`, `test_rawalign`, `test_rawarchive`, `test_covmonitor` and the new file) 304 tests OK; batch 2 (`test_stage4*`, `test_stage5*`, `test_sourcetables`, `test_receta`, `test_fetch_era5_recent`) 213 tests, **6 failures: the 5 known `test_fetch_era5_recent` failures and the known `test_receta` publish-delay failure (8.69 h against 8.5 h), plus one failure caused by this task** **[clarified in review round 1, F9.6: the same log lists 4 `test_fetch_era5_recent` + 1 `test_receta` + 1 task-caused = 6; the text above says 5 + 1 + 1]**: `test_stage4_corrections` D4 refuses the text `src_forecast_archive` anywhere in `scripts/`, and the builder used it as a coverage id; the id was renamed `src_daily_job_archive`, and `test_stage4_corrections` and the new tests then passed (61 tests). Batch 2 was not rerun in full after the rename (only that module and the new tests); the rename touches no other file. 1 skip (existing).
- **Network isolation was NOT enforced at operating-system level** (`unshare -rn` is not permitted here). The regression runs used an in-process guard (`sitecustomize` replacing `socket.connect`, `create_connection` and `getaddrinfo`, inherited by Python child processes through `PYTHONPATH`); tested to raise. It does not cover non-Python code. Inspection: the new code and tests import no network library.

### F6. Portability instructions

On the server: copy or mount the sample files so that each `path` in the manifest exists under one root (the frozen samples under `data/test_samples/historical_v1/`, the originals under their `data/...` paths), then `ALTURA_SAMPLE_ROOT=/that/root python scripts/verify_test_samples.py`. `--only ID...` verifies a subset; `--no-scan` skips full data scans; `--no-content` checks size and SHA-256 only. Do not rebuild the frozen samples or the manifest elsewhere: `build_test_samples.py freeze` and `manifest` refuse while their targets exist and a lost copy must be restored, not regenerated (see F9.4 for the migration procedure).

### F7. Limitations and evidence classification

- **Unchanged known sample limitations:** no ERA5 pressure-level sample; no matched preliminary-to-final ERA5 pair; no overseas grid or longitude convention; BARRA-C2 upstream float32 equality unverified (U); BARRA-C2 product version and the gust interval unknown (U); the masked `ua850` explanation "below terrain" is **inferred, not confirmed** (I); historical checksums do not establish original download integrity.
- **Added:** daylight-saving in a local-time archive is partial (F3); frozen BOM and Mystic samples are copies of live files at 2026-12-12 and say nothing about later rows; the GFS NetCDF files and the GFS GRIB2 conversion exactness (47,952 comparisons) remain **R**; per-sample `evidence` records which statements are verified, reported or unknown; the sample set is not a statistical sample of the data and supports integrity tests only.
- **JSON parsing** loads whole bodies (limit 64 MiB, none of the samples is near it); a streaming parser would be needed for larger JSON.
- Existing failures not touched: 5 `test_fetch_era5_recent`, 1 `test_receta` (documented earlier). **[Clarified in review round 1, F9.6: the retained logs and a controlled rerun show 4 `test_fetch_era5_recent` failures, not 5; this dated statement is kept as reported.]**

### F8. Remaining dependencies

Independent verification of this task by ChatGPT/Fabian; then Stage 2 (TODO 42, database connection correction) and the later stages (43-48), each needing its own approval. Nothing here is committed. The `.gitignore` is unchanged; the manifest and code are not ignored; `data/` and `evaluations/` are. Proposed commit file list: see the completion report.

### F9. Independent review round 1 (ChatGPT, six findings A-F; corrected and locally tested 2026-12-12; awaiting independent re-verification at the time; superseded: TODO 35 CLOSED 2026-12-12, see F11)

Fabian approved the corrective work; Claude Code made it. Labels as in F: **V** = verified by Claude Code on the laptop, nothing here is independently verified yet. The sample selection, the original data, the manifest and the seven frozen samples are unchanged (checksums below). Nothing was committed, staged, downloaded or deployed. The first review package (`evaluations/todo35/independent_review.zip`) is preserved; the new one is `evaluations/todo35/independent_review_round1.zip`. [2026-12-13: both packages were deleted in housekeeping Stage 3; no copy survives.]

| | Finding (reproduced by ChatGPT; reproduced again here against the original scripts, V) | Root cause | Correction | New tests |
|---|---|---|---|---|
| A | `ledger OUT` overwrote any file, also outside the repository | `cmd_ledger` called `Path(out).write_text` with no check | `ledger` accepts only a **new** file inside `evaluations/todo35/` (Git-ignored, real directories, no `..`, no symbolic link, destination must not exist); refused before the slow hashing | `Ledger` (4), `PublishNew` (15) |
| B | the freezers followed symbolic links and could overwrite or write outside the approved directory | each freezer opened its destination by name; the snapshot scratch file had a fixed name and was unlinked first | every write goes through one function, `publish_new`: approved base directory, real parents, destination must not exist (a dangling link or a hard link to an original counts as existing), exclusive temporary file in the same directory, atomic `os.link` publication (can never overwrite or alias), temporary and SQLite side files always removed, single-link regular file checked afterwards; all destinations of a `freeze` are checked before the first write; the snapshot lives in a private `TemporaryDirectory` | `Freeze` (10), `PublishNew` |
| C | `manifest` rebuilt the manifest from the files as they are, so changed or damaged files became the new baseline | `cmd_manifest` ended in `MANIFEST.write_text` | `manifest` **refuses when a manifest exists, before reading anything**; there is no force option; the verifier never writes; replacing the baseline is not a tool function: it needs Fabian's separate approval and a documented comparison with the old manifest | `ManifestBaseline` (6) |
| D | malformed manifests ended in tracebacks (`AttributeError`, `TypeError`) or were silently accepted (a list as `options`) | `check_manifest` assumed the structure it was checking | strict loader (UTF-8, no NaN/Infinity, no duplicate keys) and a type-checking `check_manifest` that never raises: top-level and per-sample types, unique ids and paths, 64-hex checksums, non-negative integer sizes (booleans refused), portable paths (one shared rule with `resolve_sample_path`), option types, `index_of` (exists, not itself, an index of a GRIB2 file), coverage references and tags; clean `MANIFEST ERROR` lines and exit 2 | `MalformedManifest` (6; 95 structural mutations and more than 250 fuzzed values) |
| E | `--only <GFS index>` failed with "index_of refers to unknown sample" although the companion was in the manifest | `crosschecks` looked the companion up among the **selected** samples only | `crosschecks` receives the complete manifest and the selected ids and records one result per index: `performed` (both verified in this run), `against_manifest_record_only` (companion not selected: its **file was not verified**, said in the report), `not_performed` (a failure in the index or a selected companion), or a METADATA failure (companion not in the manifest). The output ends with a `selection:` line (complete or PARTIAL) and a cross-check count; `--json` carries `crosschecks`. Complete verification is not weakened (32 performed) | `IndexSelection` (10) |
| F | earlier reports say five `test_fetch_era5_recent` failures; the logs show four | see F9.6 | documentation clarification only; no ERA5 file touched | none (rerun evidence) |

**F9.1 Write rules of the builder (A, B, C).** Approved write locations: `evaluations/todo35/` (ledgers, scratch; Git-ignored), `data/test_samples/` (frozen samples; Git-ignored), `tests/samples/` (the manifest, only if it does not exist). A write is refused unless: the destination is written out in full without `..`, lies under its approved base, every directory below the base is a real directory (not a symbolic link; missing directories are created one at a time only for `freeze` and `manifest`), the destination does not exist (`lexists`), and, where the location is Git-ignored, `git check-ignore` agrees. A `freeze` that stops part-way leaves complete samples and no `freeze_record.json` (written last); a rerun refuses until a person removes them with approval; a killed run leaves only `.tmp-*.part` files, which are not samples and are reported, never published. `compare` only reads. Exit status 2 and `REFUSED: ...` for every refusal.

**F9.2 What the verifier now reports (E).** Per sample PASS/FAIL as before; then a `NOTE` line for every cross-check that was not a full one, `selection: complete manifest` or `selection: PARTIAL (--only): samples not selected were not verified`, and `cross-checks: N performed, M against the manifest record only (companion not verified in this run), K not performed` (or `not run (--no-content)`). The text output changed (the new lines), the pass/fail logic did not; the 98 samples give the same result.

**F9.3 Verification results (V).** All 98 samples pass (`exit 0`): from the repository root; from `/` with `--root`; from `/` with `ALTURA_SAMPLE_ROOT`; from `/tmp` with the environment root and an absolute `--manifest`. All five outputs are byte-identical, two consecutive text runs and two consecutive `--json` runs are identical; 5.0 s, peak 196 MiB (earlier 195 MiB, unchanged); 32 cross-checks performed. One real GFS index verified on its own passes with the note that its companion was not verified. This verifies the **path configuration**; the full 1.429 GB was **not physically relocated**. Physical relocation is tested on a synthetic tree only (copied to another directory, original deleted, verified from another working directory with the flag and with the environment variable; flag wins over the environment; a missing environment root exits 2; a symbolic link inside the tree is refused, a symbolic link root is accepted). The seven frozen samples pass against the manifest and their SHA-256 values equal those taken before this task (`evaluations/todo35/round1/baseline_round1.txt`). Tests: `tests.test_historical_samples` 53 and `tests.test_build_test_samples` 37 = 90, all pass, no skips. Regression (same Python-level socket guard as F5, `TMPDIR` inside the repository, workflow replay not enabled): batch 1 270 tests, all OK; batch 2 (the previously unrepeated batch, now complete) 213 tests, 6 failures, 1 skip: the 4 known `test_fetch_era5_recent` failures (F9.6), the known `test_receta` publish-delay failure (8.69 h against 8.5 h) and **one failure not seen in the first package, `test_sourcetables.test_rebuild_twice_identical`**, which compares a dump containing the wall-clock build time and so passes only when the rebuild falls in the same second as the fixture's first build (the only differing column was that timestamp; neither the test nor `sourcetables.py` is modified and no TODO 35 file is imported by them; **not corrected, reported**, `evaluations/todo35/round1/sourcetables_flake_analysis.txt`); the earlier task-caused `test_stage4_corrections` D4 failure is gone. Protected files: a 100-path ledger of the originals taken before and after the regression is identical (0 differences: size, mtime in ns, SHA-256, link count); the ERA5 diff (`82866e65...`), `fetch_era5_recent.py`, `fetch_era5.py` and `test_fetch_era5_recent.py` checksums are unchanged; the manifest (`7ed0c77b...`) and all eight files of `data/test_samples/historical_v1/` equal the pre-task baseline; the only files newer than the regression start are the documents and the verifier docstring edited afterwards; no source table rebuilt, no network request made (Python-level guard; not OS isolation).

**F9.4 Frozen samples: preservation and the minimal server migration (documented only, not performed).**
1. *What must travel together:* the seven frozen files and `freeze_record.json` from `data/test_samples/historical_v1/` (8 files, 6.5 MB) at the **same relative paths** under the new sample root; the manifest `tests/samples/historical_v1/manifest.json`; and the Git history that contains commit `a024a94` (three samples are exact copies of Git blobs recorded in `freeze_record.json` by commit and blob id, so they can be re-derived from Git as long as that commit is kept).
2. *What cannot be regenerated:* `openmeteo_hist_prev_subset.sqlite` (a subset of `data/forecast.sqlite`, which changes with every fetch, and the record holds no checksum of that source) and `mystic_aggregated_ffwx.csv` (a copy of `data/ffwx/mystic.csv`, rewritten daily; its source still matches the record today, which will not last). The two Mystic raw excerpts could be re-cut from the stable `mystic_2024-H1.csv`, whose checksum is in the record. The frozen file is the only copy of a snapshot; regenerating from changed operational data would make a different file, so migration is a **copy**, never a rebuild.
3. *Transfer:* copy (do not move), preserving the relative paths; on the laptop run `sha256sum data/test_samples/historical_v1/*` and keep the list; on the server run `sha256sum -c` against it; then `ALTURA_SAMPLE_ROOT=<root> python scripts/verify_test_samples.py --only bom_obs_94884 bom_obs_94889 mystic_aggregated_ffwx mystic_obs_ffwx_1234 mystic_raw_2024_dst_excerpt mystic_raw_2024_leap_excerpt openmeteo_hist_prev_subset` (expect 7 passed and the PARTIAL selection line); then the full verification. Keep the laptop copy until the server copy has verified twice and Fabian agrees.
4. *Protection against regeneration:* `build_test_samples.py freeze` and `manifest` refuse while any target exists (tested against the real files, exit 2, checksums unchanged). If a copy were lost, recreating it is a new baseline: separate approval and a documented comparison, never an automatic rebuild.

**F9.5 Remaining limitations (round 1).** Checksums still describe today's files, not the original downloads. The verifier proves a file equals its recorded state, not that the record was right. `--only` is a partial verification by design and says so; `against_manifest_record_only` compares two manifest records, not two files. A partial `freeze` needs a person to clear it. The builder's write rules are enforced by the tool, not by the operating system (a person can still write anywhere by other means). The Python-level socket guard is not network isolation. The full dataset has not been physically relocated. The builder still has two unclosed-file warnings in its (read-only) helpers (cosmetic). Not done and not authorised: committing, TODO 42-48, ERA5 pressure-level samples, any download.

**F9.6 ERA5 failure-count clarification (F; documentation only).** Retained evidence, observed 2026-12-12: the batch-2 log of the first review package (`regression_batch2_2026-12-12_before_rename.txt`, 213 tests) lists **six failures: four in `test_fetch_era5_recent`, one in `test_receta`, one in `test_stage4_corrections` (D4, caused by this task and fixed by the id rename)**; its rerun of `test_fetch_era5_recent` alone shows **4 failures in 17 tests**. A controlled rerun in round 1 (`evaluations/todo35/round1/F_era5_controlled_rerun.txt`): the working-tree collector (`LATEST_LAG_DAYS = 7`, uncommitted) gives **4 failures** (`test_resume_skips_finished_months`, `test_month_with_no_day_yet_left_out`, `test_range_newest_first`, `test_task_order_single_then_pressure`); a copy of the committed collector and test file (lag 6) passes **17 of 17**, so all four are caused by the uncommitted lag edit. Neither ERA5 collector nor its test was changed (checksums identical before and after; the ERA5 diff checksum `82866e65...` unchanged). The statements "five failing `test_fetch_era5_recent` tests" (DECISIONS 2026-12-11 Stage 5 record, introduced in commit `2eecabd`; TODO items 24/34/35; F5 and F7 above; DECISIONS 2026-12-12) are **kept as dated historical reports**. **No retained log shows five.** The Stage 5 logs are not in the repository, so the original count could not be re-derived: it is **unresolved how five arose**. One reading, **inferred and not shown**, is that four ERA5 failures plus the one `test_receta` failure were counted together as five. F5's "304 + 213 ... only the 5 known `test_fetch_era5_recent` and the 1 known `test_receta` failures remain" is internally inconsistent with its own "6 failures" and with the log (4 + 1 + the fixed D4). The observed numbers are: **4** (`test_fetch_era5_recent`) + **1** (`test_receta`, publish delay 8.69 h against 8.5 h). Unrelated to this task and left uncorrected.

### F10. Independent review round 2 (ChatGPT, three findings R1-R3; corrected and locally tested 2026-12-12; awaiting independent re-verification at the time; superseded: TODO 35 CLOSED 2026-12-12, see F11)

Fabian approved three targeted corrections. Each defect was reproduced **before** the fix (`evaluations/todo35/round2/reproduction_BEFORE_fix.txt`) and rejected safely **after** it (`reproduction_AFTER_fix.txt`, same script). [2026-12-13: `round2/` was deleted; the script and both outputs survive in `evaluations/todo35/independent_review_round2.zip` at `evidence/reproduce_round2.py`, `evidence/reproduction_BEFORE_fix.txt` and `evidence/reproduction_AFTER_fix.txt`.] Sample selection, manifest, frozen samples and originals unchanged. Packages of rounds 0 and 1 preserved [2026-12-13: since deleted]; the new one is `evaluations/todo35/independent_review_round2.zip`. Labels as in F: reported by Claude Code, not independently verified.

| | Root cause | Original defect (reproduced) | Correction | Regression tests |
|---|---|---|---|---|
| R1 approved directory is a symlink | `safe_dir` called `realpath` on the approved base before checking it, so a base that was a link (or had a link above it) became "the real directory" and a destination written with the real path passed | with the base a link, `publish_new(<real path>/new.json, <link>)` WROTE outside the approved directory (also with a link as a parent of the base) | `safe_dir` (the one shared function behind `publish_new`, `check_new_file`, `cmd_ledger`, `cmd_freeze`, `cmd_manifest`) now starts at the trusted repository root (`TRUSTED_ROOT`, never patched) and `lstat`s every component down to the destination: the approved base, each parent above it and each component below it must be a real directory, never a link (dangling or not); the base must exist and lie inside the repository; nothing is resolved first; `..` and relative paths refused in base and destination | `PublishNew` +3: base link with link/real/outside destinations, a link above the base, a dangling link base, base missing / outside the repository / a file / relative / `..`, and a valid destination still works |
| R2 malformed GFS companion metadata | `crosschecks` compares `expected.line_count`, `expected.message_count` and `expected.reference_times_utc` of the index and its companion, but `check_manifest` only required `expected` to be an object | with only the index selected (companion not verified), `message_count` a string or object gave `TypeError: '<' not supported` | for every sample with a valid `index_of`, `check_manifest` requires the index's `line_count` and the companion's `message_count` to be non-negative integers (booleans refused) and both `reference_times_utc` to be lists of strings; errors name the sample and the companion; exit 2, `MANIFEST ERROR` | `IndexSelection` +1: eight bad types for each of the four fields (plus bad list members) and both fields deleted, all rejected with exit 2; the valid manifest passes individually and completely |
| R3 file in a directory position | `resolve_sample_path` caught `FileNotFoundError` only; `lstat` of `afile/inner` raises `NotADirectoryError` | traceback `NotADirectoryError` (verifier exit 1) | `NotADirectoryError` (only) raised as `SamplePathError`, reported as `PATH`; other exceptions are not suppressed; an absent file in a real directory is still `MISSING` | `PathSafety` +1 (one and several levels deep; MISSING unchanged) |

**F10.1 Results.** Reported, not independently verified. **Tests:** `tests.test_historical_samples` 55 and `tests.test_build_test_samples` 40 = **95 OK, 0 failures, 0 skips** (round 1: 90; +2 verifier, +3 builder). **Real samples:** 98 of 98 pass; text and `--json` identical across two runs, from `/` with `--root` and with `ALTURA_SAMPLE_ROOT`, and identical to the round-1 final run (5 s); the 7 frozen samples pass. **Regression** (Python-level socket guard, `TMPDIR` in the repository, workflow replay off): batch 1 270 tests OK; batch 2 213 tests, 6 failures, 1 skip: the 4 `test_fetch_era5_recent` (F9.6), `test_receta` publish delay, and `test_sourcetables.test_rebuild_twice_identical`, exactly the three unrelated groups and nothing new. **Protected:** manifest (`7ed0c77b...`), all eight frozen-directory files, both earlier review packages, `fetch_era5_recent.py`, `fetch_era5.py`, `test_fetch_era5_recent.py` and the ERA5 diff (`82866e65...`) checksums equal the round-2 baseline. The originals ledger (100 paths) differs in **one** file, `data/ffwx/mystic.csv` (504,132 to 515,375 bytes): the live Mystic file appended by the daily `ffwx.timer`, not by this task; no sample references it in place and the frozen copy of it is unchanged (the freeze record's source checksum for it no longer matches, as F9.4 warned). No network, no download, no source table rebuilt, nothing staged or committed.

**F10.2 Remaining limitations.** As F9.5. R1 protects the builder's own writes against links in the approved path; it does not stop a person from writing elsewhere by other means, and a link created between the check and the write (a race) is not excluded (the write itself is by exclusive temporary file and `os.link`, which never follows or overwrites a destination). R2 validates the values the cross-check reads, not the rest of `expected`. The three unrelated failures remain: four `test_fetch_era5_recent` (uncommitted lag edit), `test_receta` publication delay, and `test_sourcetables.test_rebuild_twice_identical` (wall-clock build time in the compared dump; to be considered separately in TODO 42; neither test nor implementation modified).

### F11. Formal closure (2026-12-12, Fabian; local Git checkpoint authorised)

**Decision.** Fabian closed TODO 35 after ChatGPT's final independent review, which passed within the agreed scope, and authorised a local Git checkpoint (not pushed). The F1-F10 records above are kept as written.

**Independently verified (ChatGPT, final review of the round 2 package `evaluations/todo35/independent_review_round2.zip`):** 36 of 36 listed package file checksums match; 38 selected builder tests passed; 17 selected verifier tests passed; all three round 2 corrections (R1-R3) reproduced successfully; the manifest (`7ed0c77b...`) unchanged across the three independent reviews.

**Verified locally by Claude Code (re-run 2026-12-12 before the checkpoint; not independently reproduced):** the working-tree TODO 35 files (code, tests, manifest, documents) are byte-identical to the reviewed round 2 package; `tests.test_historical_samples` + `tests.test_build_test_samples` 95 of 95 OK, no skips; 98 of 98 real samples pass, output byte-identical to the round 2 run; 4.0 s, peak RSS 196,148 kB (about 192 MiB); 32 GFS cross-checks performed; the seven frozen samples and `freeze_record.json` equal their recorded checksums; about 1.429 GB referenced, about 6.48 MB additional weather data stored (the frozen samples).

**Accepted limitations (recorded, not resolved):**
1. A residual symbolic-link race (a link created between the builder's check and its write) is not excluded; accepted for the trusted local development environment (F10.2).
2. Full independent verification of the weather data and NetCDF content was not available to the reviewer (no access to the local datasets); it rests on Claude Code's local runs.
3. The physical server migration of the samples has not been performed (F9.4 describes it).
4. Historical checksums describe today's files; they do not establish the integrity of the original provider downloads.
5. The live Mystic file `data/ffwx/mystic.csv` was appended by the daily `ffwx.timer` during the work (reported as independent of the task); its frozen sample stayed unchanged.
6. Unrelated failures left as they are: four `test_fetch_era5_recent` failures (uncommitted lag edit, F9.6), one `test_receta` publication-delay failure, and one time-dependent source-table rebuild test failure (`test_sourcetables.test_rebuild_twice_identical`, handed to TODO 42); one workflow replay test skipped (replay not enabled).

**Checkpoint content.** The TODO 35 implementation (`scripts/verify_test_samples.py`, `scripts/build_test_samples.py`), tests (`tests/test_historical_samples.py`, `tests/test_build_test_samples.py`), the manifest (`tests/samples/historical_v1/manifest.json`) and the documentation. Excluded: original and frozen weather data (Git-ignored), evaluation packages, private data and the unrelated `scripts/fetch_era5_recent.py` edit. The commit hash is recorded in the next stage's documentation (a commit cannot contain its own hash). Evidence: `evaluations/historical_integrity/batch1/todo35_close/` [2026-12-13: folder deleted; copy in `evaluations/historical_integrity/batch1/independent_review.zip` at `batch1_review/evidence/todo35_close/`].

---

## G. Historical integrity development batch 1 (TODO 42-44, Stages 2-4 of the historical integrity sequence; IMPLEMENTED and LOCALLY TESTED 2026-12-12; independent review round 1: TODO 42 passed its supported checks, TODO 43 and 44 corrected (findings A-G) and locally tested, see G5; review round 2: TODO 42 and 44 pass, TODO 43 corrected for findings H and I, see G6; awaiting re-verification; NOT committed; NOT closed)

**Authority.** Fabian approved delegated technical development of TODO 42-48 on 2026-12-12 (DECISIONS 2026-12-12): routine implementation decisions, testing, corrective work, documentation and local Git checkpoints after successful independent verification, within the approved architecture (E7), without his individual approval per stage. Testing, independent verification, documentation and protected-file rules still apply. This batch covers TODO 42, 43 and 44 only; TODO 45-48 were not started. The TODO 35 checkpoint is commit `639353098a01a2e3ccbab1ddd70dfa1c344af450` (local, not pushed).

**Conditions of the work (V).** No network (an in-process socket guard on every test and evidence run; Python-level only, not operating-system isolation), no installation, no download, no rebuild of the live databases, no change to original or frozen weather data, the TODO 35 manifest, either ERA5 collector, `era5.service`, the workflow, `timegate.py`, `receta.py` or any operational setting; temporary files in Git-ignored `evaluations/historical_integrity/batch1/tmp/` (deleted 2026-12-13). Evidence: `evaluations/historical_integrity/batch1/` (Git-ignored) [2026-12-13: the working folders were deleted; the evidence survives in `evaluations/historical_integrity/batch1/independent_review.zip` under `batch1_review/evidence/` (G1-G4), in `evaluations/historical_integrity/batch1/independent_review_round3.zip` under `batch1_review_round3/evidence/` (G7) and in `evaluations/historical_integrity/batch1/round1/scalability/`]. Labels as in E: **V** verified by Claude Code on the laptop; **I** inferred; **U** unknown. Nothing in G has been independently reproduced.

### G1. TODO 42: database connection correction (`src/pgforecast/sourcetables.py`, `tests/test_sourcetables.py`, `tests/test_stage4.py`)

**Reproduced before the change (V, `todo42/reproduction_BEFORE_fix.txt`, with a connection-tracking `sqlite3.Connection` subclass):** each of these left one connection open with `ResourceWarning: unclosed database`: `verify()` with a failing query (the E5 defect); `build_forecast_fc()` with an unreadable `fetch_log`; `_copy_sqlite_table()` with a missing source table; `open_db()` on a corrupt file (the PRAGMA fails); and a fifth, **new finding not listed in E5**: `build()` when the metadata table cannot be created (read-only database), because `_meta_init` ran before the `try/finally` that closes the connection. The three E5 "inferred" items are now reproduced. Controls on good databases closed everything.

**Change.** Explicit ownership and deterministic cleanup with `contextlib.closing` (SQLite's own `with con:` only commits or rolls back; a test shows it leaves the connection open): `verify()` closes its connection before reporting (the `IssueAfterValidError` report is unchanged); `build_forecast_fc()` and `_copy_sqlite_table()` close their read-only source connection on success and failure and never close the caller's; `open_db()` closes the connection if setting it up fails and otherwise returns it open to its caller (unchanged contract: autocommit, `journal_mode=delete`); `build()` creates the metadata table inside the existing `try/finally`. Transactions, rollback, schemas, return values and retrieval are unchanged (whole-file diff `diffs/todo42_code_and_tests.diff`). Test helpers: `tests/test_stage4.py` and the three `tests/test_sourcetables.py` classes now own and close every connection they open (`OwnedConnections`).

**Time-dependent test (V).** `test_rebuild_twice_identical` failed when two rebuilds fell in different wall-clock seconds: `imported_utc` (the legitimate time each source was imported) changed while the data did not. The import times are kept; the test now compares the full dump (including import times) for an ordinary repeat build, and for two `--rebuild` runs compares the data without the import-time column while checking that every source still has a well-formed import time. A new test runs the sequence with an advancing clock (start at the real time + 1 day, +1 s per call) and asserts the import times changed while the data stayed identical; a real 1.1 s sleep between builds also passes (`todo42/real_clock_sleep_demo.txt`). Before the change the advancing-clock run failed at the rebuild comparison (`todo42/rebuild_timing_BEFORE_fix.txt`).

**Results (V).** New `ConnectionClosure` tests (10, plus the advancing-clock rebuild test) count every connection opened and closed by the module under normal and failing conditions; 5 of them fail against the pre-change code, as expected (`todo42/new_tests_against_BEFORE_code.txt`). After the change, with the tracker on every connection: `test_sourcetables` 42 tests OK, 714/714 connections closed; `test_stage4` 196/196; `test_stage4_corrections` 361/361; `test_stage4_round2` 329/329; `test_stage4_round3` 1,328/1,328; `test_stage5` 116/116 (1 skip, workflow replay); `test_stage5_covday` 9/9; `test_stage5_retrieval_day` 583/583: **0 unclosed** (before: 23, 24, 17, 2, 0, 19, 0, 0, all opened by test code). `test_sourcetables` also passes with `-W error::ResourceWarning`; 10 repeated runs passed.

**Not changed (I, outside the listed scope, recorded):** `scripts/fetch_forecasts.py`, `scripts/init_db.py` and `scripts/scoreboard.py:176` never close their connections (process lifetime; no data risk found); `xcontest.py`, `igc.py` and `chatlog/store.py` return connections to callers by design. Subprocess children were not tracked.

### G2. TODO 43: shared integrity, checksum, manifest and recovery functions (`src/pgforecast/integrity.py`, `tests/test_integrity.py`)

[Update 2026-12-12, review round 1: G2 is kept as written for the version ChatGPT reviewed. Superseded by G5 where they differ: temporary files are now written to the module's own `staging/` folder (not the target folder); manifest generations hold only the records they add, with a `head.json` expected-head record (schema version 2); both root paths are checked from `/` for links; the metadata namespace is reserved; publication and registration refuse any unresolved interrupted state; `verify` separates `files_checksum_verified` from the complete-dataset `checksum_verified`; recovery re-hashes a recorded file before removing its intent. The "29 tests" result below is the reviewed version's.] [Update 2026-12-12, review round 2: two more statements below are superseded by G6: `recover()` no longer quarantines an unreadable intent (it keeps it as an unresolved condition, finding I), and `verify()` findings are no longer "transient while a writer is active" nor reported with `writer_active`: verify holds the shared lock for its whole run and raises Busy if a writer runs (finding H).]

**Reuse.** `archivestore.canonical`, `durable_write` (only for the small manifest generations, never for data files) and `fsync_dir`; the TODO 35 verifier's incremental hashing pattern. `archivestore.Collection`/journal stays forecast-specific (E4); the TODO 35 verifier and builder are closed code and were not migrated.

**What it does.** One `Dataset` per data folder, with its integrity records in a separate metadata folder (default `<data>/.integrity/`; files stay in their native formats, no SQLite or format change):
- `sha256_file`: incremental SHA-256 with one reusable 1 MiB buffer (bounded memory whatever the file size).
- `publish(rel, write)`: the caller streams the file into a temporary file inside the target folder (hashed while written); fsync; read back and re-hashed; a durable *intent* record (path, size, SHA-256) is written; the file is published with `os.link`, which never overwrites; folder fsync; the new manifest generation is published; the intent is removed. Published files are made read-only (0444). A failure before the link leaves nothing published.
- Manifest: append-only, sealed generations (`manifest.000001.json`, ...), each carrying the SHA-256 of the previous one and of its own content; a generation that changes or removes an earlier record is refused, so **established baselines cannot be replaced** through this module; a hand-edited, resealed or missing generation is detected as damaged history and blocks verification and recovery.
- `register_existing(paths, note)`: records files already on disk in place (no copy, no change to the file), with the basis `established_on_existing_file` ("does NOT prove the original download was intact"; E7 decision 1).
- `verify(level)`: **full** reads every byte and compares SHA-256 (`checksum_verified: true` only then); **routine** compares sizes only and reports each file as `size_matches_not_checksum_verified`, never as verified. Also reported: missing files, size or checksum mismatches, non-regular files, symbolic links anywhere in the path, interrupted publications (intent records), stale temporary files and, on request, unrecorded files (never adopted automatically).
- `recover()`: under an exclusive `flock`, for each intent: already recorded → intent removed; final file missing → temporary files and intent quarantined; final file matches the intent → recorded; does not match → **quarantined as CORRUPT, never recorded**; an unreadable intent is quarantined; stale temporary files are quarantined. Quarantine moves, never deletes. A second recovery does nothing. Publication refuses to start while an interrupted publication is pending.
- Portable relative paths (forward slashes, no `..`, no absolute paths); every path component is checked without following symbolic links.

**Results (V).** `tests.test_integrity` 29 tests OK (`todo43/test_integrity.txt`): sizes around the buffer boundary; a 400 MB sparse file hashed and a 300 MiB streamed publication, each under 40 MiB peak memory in a separate process; never-overwrite; link race; unsafe paths; lock contention; baseline refusal, hand-edited and missing generations; full vs routine (a same-size edit with the modification time restored passes routine and fails full); truncation, append, deletion, folder replaced by a symbolic link; unrecorded files; determinism; real child processes killed with `os._exit` at four points (after the temporary file, after the intent, after the link, after the manifest), plus a file changed or deleted before recovery and a corrupt intent; four real TODO 35 samples registered in place. Real-sample evidence (`todo43/real_samples_evidence.txt`): all 98 TODO 35 samples (1,428,941,210 bytes) registered in place into a Git-ignored metadata folder: 0 records differ from the TODO 35 manifest; register 0.95 s, full verification 0.71 s, routine 0.022 s (warm page cache), full verification deterministic over two runs, the originals' size, mtime, mode, inode and link count unchanged, peak RSS 40,008 KiB. Failure-injection matrix (`todo43/failure_injection_matrix.txt`): every kill point ends consistent and checksum-verified after one recovery; the second recovery is empty.

**Limitations (recorded).** Importing the module imports `archivestore` (and through it `rawarchive`, `requests`, `rawfetch`, `receta`: existing dependencies, no side effects, about 84 ms); the whole manifest history is re-read and re-checked on each call (cost grows with the number of generations); revisions (a replaced file) are refused, to be designed per source later (TODO 47); the read-back may come from the page cache, so it shows what the operating system returns, not the platter; timings are warm-cache; `flock` and `os.link` need a local POSIX file system; interrupted findings reported by `verify()` may be transient while a writer is active (reported as `writer_active`); `recover()` stops with `UnsafePath` if an intent's folder became a symbolic link. Nothing uses the module yet: no collector or dataset was migrated (E8 stages 6 and 7).

### G3. TODO 44: common timestamp, availability and provenance definitions (`src/pgforecast/timeprov.py`, `tests/test_timeprov.py`)

[Update 2026-12-12, review round 1: G3 is kept as written for the version ChatGPT reviewed. Two statements there are superseded by G5: "confirmed only from Altura's recorded receipt **or a confirmed publication time**" (finding G: only the recorded receipt confirms; provider publication gives an estimate), and "an observation interval's end is only a lower bound" applied to every value (finding F: it applies only to observations and retrospective products; a forecast's bound is its confirmed issue time; unknown semantics give no bound).]

**Inspected.** `timegate.py` (kinds `issue`, `prev`, `received`, `none`, `event`, `barra`), `receta.PUBLISH_DELAY_H` and the day-ahead cut-off, `rawarchive` UTC helpers (reused: `parse_utc`, `utc_str`), `archivesrc` time fields (confirmed issue time only from a run-specific source; `response_complete_utc` the receipt), `sourcetables.local_hours_to_utc`, and the TODO 35 manifest metadata (`cell_methods`, `GRIB_stepType`, `expver`, GRIB2 statistical processing and reference times).

**What it defines.** Six times (valid time, observation interval, issue, publication, retrieval, revision); a time's status: confirmed (recorded by Altura or carried by the product), reported (provider metadata, not proof), estimated (from an assumption), unknown; availability to Altura: **confirmed** only from Altura's recorded receipt or a confirmed publication time, **estimated** (issue + an assumed delay, a provider-reported time, or an existing gate assumption), **unknown**. An observation interval's end is only a lower bound (`not_before`): a value cannot be known before its interval ends, but the end is never used as availability. `classify(availability, cut-off)` returns the time gate's words (pass / would block / can't tell); by default (strict) only confirmed availability passes and an estimate never decides; `accept_estimated=True` reproduces benchmark behaviour and flags that the result rests on an estimate. Every value must be timezone-aware and carry its basis; a missing time is `None`, never filled in.

**Intervals.** Conventions: instant; mean centred on the stamp (BARRA-C2 HH:30); period ending at the stamp (ERA5 `tp`, `ssrd`); period starting at the stamp (Mystic 10-minute bins); since a local clock time (BOM `rain_trace` since 09:00 local, daylight-saving aware); GRIB2 statistical window (reference + forecast time + length; GFS names such as `0_6_hour_acc` parsed by `gfs_name_interval`); unknown. Local times: `local_to_utc` raises on a repeated local time (daylight saving ends) or a skipped one (it starts) unless an offset the zone really uses is given. ERA5 `expver`: 0001 final, 0005 preliminary, anything else unknown.

**Existing time gate (unchanged).** `TIMEGATE_KINDS` states what each existing kind assumes: `issue` estimated exact (issue + assumed delay), `prev` estimated upper bound, `received` confirmed exact (receipt), `none` unknown, `event` and `barra` estimated by assumption. A test runs `timegate.classify` and these definitions with `accept_estimated=True` on 512 synthetic rows and four cut-offs per kind (2,048 comparisons per kind, 12,288 in all; every kind except `none` produces at least two different groups) and gets identical groups; two deliberate mutations of the mapping are caught (`todo44/equivalence_evidence.txt`). In strict mode only the `received` kind can pass. **No time-gate decision, publication-delay setting, score or training eligibility changes; nothing imports the module yet.**

**Source mappings.** `SOURCES` records for 13 sources (ERA5 original and recent, BARRA-C2, GFS reference, Open-Meteo historical/previous/single runs, the daily job archive, the Stage 1-3 archives, BOM observations, BOM DWO, Mystic aggregated and raw) the time encoding, per-variable interval, issue, publication, retrieval and revision meaning and the **unresolved** semantics. Only intervals read from a file are mapped; everything else is unknown. Tests check the BARRA-C2 and ERA5 mappings against every sampled variable's `cell_methods` / `GRIB_stepType` and stamp, the GFS windows against the GRIB2 statistical-processing records and the converted variable names, the ERA5 product labels of both sample files, the Melbourne 2026/2027 transitions, the daily job archive's fixed offset against the existing converter, and every row of the frozen Mystic daylight-saving excerpt.

**Results (V).** `tests.test_timeprov` 20 tests OK (`todo44/test_timeprov.txt`); `tests.test_timegate` and `tests.test_receta` unchanged (combined regression below).

**New and unresolved findings (recorded, not guessed).**
1. **Mystic raw local time (V, new):** in the frozen 2024-04-07 excerpt (23,354 rows) the local `time` text is not a rendering of `TimeMillis`: it is 0 to +4 s later than `TimeUTC` (one row -1 s), while `TimeUTC` always equals `TimeMillis` truncated to the second. Which clock the local text records is unknown. The repeated 02:00 hour occurs at two UTC hours, as expected.
2. BARRA-C2 `wsgs`, `CAPE` and `ua850` carry no time clause in `cell_methods`: interval unknown (E3.2). Variables not in the samples are unmapped.
3. ERA5 pressure-level `u`, `v`, `t`: no local file, so unknown; publication and preliminary-to-final revision times are not recorded for either ERA5 collector.
4. GFS HPBL units unknown in the converted NetCDF; whether `Last-Modified` equals first publication is unknown.
5. BOM wind and gust averaging periods and every BOM DWO column period unknown; no retrieval or revision time for BOM or Mystic; Mystic upload latency unknown; the `event` kind uses the bin start (up to 10 minutes early, E3.6).
6. Open-Meteo per-variable interval meaning is not recorded; issue time cannot be established for historical/previous (A3).

### G4. Batch 1 status

All three stages are **locally implemented and tested only**; none is independently verified, committed or closed. The change set is uncommitted and awaits ChatGPT's independent review (`evaluations/historical_integrity/batch1/independent_review.zip`). **Combined regression (V, 2026-12-12; 48 modules, network guard, temporary files inside the repository):** 876 tests, 870 passed, 6 failed, 1 skipped (workflow replay). [Arithmetic correction, review round 1 (2026-12-12; the sentence before is kept as originally written): those figures add up to 877, not 876. The run's own logs give **876 tests: 869 passed, 6 failed, 0 errors, 1 skipped**. After the loopback-only rerun of `test_chatlog` (11/11 OK), which resolves the guard artefact, the result is **876 tests: 870 passed, 5 failed, 1 skipped**. The five remaining failures are the four known ERA5 failures and the one `test_receta` failure, all outside scope. Recomputed from `regression/log_*.txt`, G5.] Failures: the four known `test_fetch_era5_recent` failures (uncommitted ERA5 lag edit, F9.6) and the known `test_receta` publication-delay failure, both as at TODO 35; and `test_chatlog.test_http_client_and_local_only`, an artefact of the guard (the test uses its own server on 127.0.0.1): 11/11 OK under a loopback-only guard. **Protected files (V):** the 19 baseline checksums taken before the work, the TODO 35 manifest, the seven frozen samples and their record, both ERA5 collectors, the ERA5 working-tree diff (`82866e65...`), `timegate.py`, `receta.py`, `sites/`, the workflow and scripts unchanged; the originals ledger (100 paths) and live database sizes and modification times identical before and after the regression; 98 of 98 samples pass, output identical to the TODO 35 closure run; `era5.service` inactive and disabled; no ERA5 collector running. Evidence: `evaluations/historical_integrity/batch1/regression/`, `protected/` [2026-12-13: folders deleted; copies in `evaluations/historical_integrity/batch1/independent_review.zip` at `batch1_review/evidence/regression/` and `batch1_review/evidence/protected/`].

### G5. Independent review round 1 corrections (TODO 43 findings A-E, TODO 44 findings F-G; corrected and LOCALLY TESTED 2026-12-12; independently verified in review round 2 except two further TODO 43 findings, H and I, see G6; NOT committed; Batch 1 NOT closed at the time; CLOSED 2026-12-12, see G8)

*[2026-12-13: the batch 1 `round1/` working folder cited below was deleted except `round1/scalability/`, and the round 1 package was deleted (its SHA-256 is in `evaluations/historical_integrity/batch1/independent_review_round3.zip` at `batch1_review_round3/evidence/round1_package_independent_review_round1.zip.sha256`); no copy of the other round 1 files survives.]*

**Authority.** Fabian's delegated development approval (DECISIONS 2026-12-12) covers this corrective work. TODO 45-48 were not started. Labels as in E and G: **V** verified by Claude Code on the laptop; **I** inferred.

**Independently verified by ChatGPT (round 1 review of `independent_review.zip`, as reported to Claude Code):**
- the package SHA-256 and all 200 listed file checksums;
- 41 source-table tests passed and 1 skipped; 28 integrity tests passed and 1 skipped; 18 timestamp tests passed and 2 skipped; 12 time-gate tests passed. In total 103 run, 99 passed, 4 skipped, 0 failures;
- the TODO 35 manifest byte-identical to the approved baseline.

TODO 42 passed these supported checks and is unchanged since (V, byte-identical to the reviewed package). TODO 43 and 44 needed corrections A-G. Full original-weather verification remains **locally verified only**.

**Preparation (V).** HEAD `639353098a01a2e3ccbab1ddd70dfa1c344af450`. Working-tree state, the 19 protected checksums, the TODO 35 manifest (`7ed0c77b...`), the frozen samples, the ERA5 diff (`82866e65...`) and the original package (`09ba3339...`, preserved) were recorded before any change (`round1/baseline_round1.txt`). The reviewed versions of the four changed files were frozen in `round1/before_code/`, and a full copy of the reviewed package in `round1/before_src/` (Git-ignored), so the BEFORE reproductions run against exactly the reviewed code.

**Reproduction method (V).** `round1/repro/repro_findings.py` runs every finding against a given source folder. Against the reviewed code all seven findings reproduced (`findings_BEFORE.txt`: 8 `DEFECT PRESENT` lines, D twice). Against the corrected code all are corrected (`findings_AFTER.txt`: 11 `CORRECTED` lines, A at each of its four original points, 0 defects).

**A. Interrupted publication in a new subdirectory (V).**
- *Reproduced:* a child publishing `new/month/file.nc` into an empty dataset was killed at `after_part`. The temporary file stayed in `new/month/`, `verify` reported `consistent=True`, `recover` did nothing, and the file survived.
- *Root cause:* `_stale_parts` scanned only the data root and folders already named in manifest records.
- *Correction:* every new file is now written first into the module's own `staging/` folder in the metadata folder. Its name starts with the intent key, so recovery can match it to its intent. The parent folders of the final name are created only after the intent exists, just before the hard link, which is why publication needs `staging/` on the data root's file system (checked; registration and verification do not). Everything in `staging/` is the module's own and is reported and recovered. Temporary files elsewhere in the data folders are never scanned, moved or adopted, because provider files are not the module's business. A staging name that is a second hard link to a verified recorded file is removed (no data is lost: the same inode keeps its final name); every other leftover is quarantined.
- *Tests:* a real child is killed at every point (`after_part`, `after_intent`, `after_link`, `after_manifest`, and the new `after_head`) for a flat path, a nested path in NEW folders and a nested path in an existing folder (15 cases). Each must end consistent and complete-dataset verified after one recovery, have an idempotent second recovery, and publish again. A further test confirms that foreign `.part` files are untouched.

**B. Missing newest manifest generation (V).**
- *Reproduced:* with generations 1 and 2, removing generation 2 left `verify` reporting generation 1 as consistent and checksum-verified. After changing file b, `register_existing(['b'])` accepted the changed checksum as a new baseline.
- *Correction:* a sealed expected-head record `head.json` names the newest committed generation and its SHA-256. It is written at generation 0 before the very first generation and replaced atomically (temporary file, fsync, read-back, `os.replace`, folder fsync) after each new generation. The history check now requires one of two states:
  - generations 1..N equal to the head, with a matching SHA-256: consistent;
  - exactly N = head + 1, a chained and sealed generation: an interrupted head update. `verify` reports it as `head_update_pending` (unresolved), publication and registration refuse, and `recover` completes it.

  Every other state raises `IntegrityError`, which also stops `verify`, `register_existing`, `publish` and `recover`: fewer generations than the head (newest, intermediate or all removed), more than one generation beyond it, a mismatching head, or generations without a head. *Genuinely new vs damaged:* no generations and no head (or a head at 0) is new; generations without a head are damaged.
- *Tests:* removal of the newest, an intermediate and every generation; head removed; head rewound with an extra generation; a kill between generation and head; a simulated kill during the head replacement; head 0 written first; replacement-baseline attempts after each.
- **Trust boundary (documented in the module):** it detects accidents, crashes and partial damage on a trusted machine. It does not detect a consistent rewrite of the whole history and head, removal of every generation together with the head (the dataset then looks new, as a test shows), or wholesale replacement of the metadata folder. It is not a defence against deliberate forgery by someone with write access.

**C. Metadata directory path protection (V).**
- *Reproduced:* a `meta_dir` whose parent is a symbolic link had all metadata created through the link.
- *Correction:* `real_dir()` checks every component of the absolute data-root and metadata-folder paths from `/` with `lstat`: no symbolic link, no non-directory. Missing metadata components are created one at a time under the lock. This runs at construction and again before every read (`generations`, `current`, `verify`, `writer_active`), lock, publication and recovery. Metadata subfolders must be real folders; manifest, head and intent files must be regular files; the lock is opened with `O_NOFOLLOW`. The metadata folder must not be, or contain, the data root. A separate, explicitly configured metadata folder stays supported. Callers pass `os.path.realpath()` for a path that crosses a link on purpose.
- *Tests* (isolated synthetic folders): parent link; a link swapped in after construction (every operation refuses and nothing is written through it); the metadata folder itself a link; subfolders as links or files; lock, manifest or head as links; data root and its parents as links; the real path accepted; separate metadata folder publish, register, verify and recover; publication refused across file systems (simulated) while registration works.
- No protection was added against hostile concurrent manipulation (a link created between a check and its use); none is required.

**D. Reserved metadata namespace (V).**
- *Reproduced:* publishing `.integrity/manifest.000003.json` created the file inside the metadata folder before failing, which damaged the manifest history.
- *Correction:* when the metadata folder lies inside the data root, its whole subtree is reserved (`is_reserved`). Publication and registration refuse such a path (`UnsafePath`) before the lock and before anything is created; verification reports it `unsafe_path`. This covers manifests, head, intents, staging, quarantine, lock and any nested path.
- *Tests:* default and custom (inside the data root) metadata folders; nine reserved targets each; the metadata folder unchanged byte for byte; neighbouring names such as `.integrityx/` remain ordinary data; a custom folder outside the data root frees the name `.integrity`.

**E. Verification and pending publication state (V).**
- *Reproduced:*
  - after an interruption following b's final name, `verify` reported `consistent=False` but `checksum_verified=True`;
  - an unrelated publication of c succeeded while b was unresolved;
  - with a recorded file and a remaining intent, `recover` reported "already recorded: removed intent" although the file was missing or changed.
- *Correction:* `verify` now reports three things separately:
  - `files_checksum_verified`: every selected recorded file matched at the full level;
  - `unresolved`: interrupted publications, staging and temporary files, a pending head update, and unrecorded files when asked;
  - `checksum_verified`: the complete dataset, meaning the full level, the whole manifest, every file matched and nothing unresolved.

  Publication and registration refuse any unresolved interrupted state ("run recover() first"), consistent with the documented policy. Recovery re-hashes a recorded file before removing a remaining intent. If the file is missing, changed or not a regular file, recovery reports `UNRESOLVED`, keeps the intent and leaves the record and the file untouched. This repeats unchanged on every later recovery (deterministic) and keeps publication blocked until a person restores the file.
- *Tests:* the three reproductions; routine level never claims checksum verification; deterministic repeated recovery for missing, changed and folder-replaced files; resolution after restoring the bytes; unchanged behaviour of valid publications.

**F. Forecast periods versus observation intervals (V).**
- *Reproduced:* a one-hour forecast interval 10:00-11:00Z with a confirmed receipt at 06:00Z was blocked at an 08:00Z cut-off, because `derive_availability` applied the interval end as `not_before` to every value.
- *Correction:* `VALUE_KINDS` and `derive_availability(..., value_kind='unknown')` decide which certain lower bound applies:
  - `observation` (a completed measurement) and `retrospective` (reanalysis or analysis): the interval end;
  - `forecast`: no bound from the interval; a confirmed issue time is the bound;
  - `unknown`: no bound, and no impossibility can be detected.

  Impossible evidence is explicit: a confirmed receipt or confirmed provider publication before a certain bound, or a receipt before a confirmed publication, gives unknown availability with `contradiction` set. `classify` always answers "can't tell" for it, in strict and benchmark mode. `SOURCES` gained `value_kind` for every source (ERA5 and BARRA-C2 retrospective; GFS `__anl` retrospective and `_fcst` forecast; Open-Meteo and the archives forecast; BOM, DWO and Mystic observation), read by `source_value_kind`. These are facts about each product's kind, not new interval semantics; unmapped names stay unknown.
- *Tests:* instantaneous, accumulated and averaged forecasts (GFS window names, a centred mean); completed observation (Mystic bin); reanalysis (ERA5 `tp`); unknown semantics; forecast before a confirmed issue (contradiction) against a reported issue (no bound); the same timestamps declared an observation (contradiction); the `event` and `barra` time-gate kinds keep their bounds.
- `timegate.py`, `TIMEGATE_KINDS` and the 12,288-comparison benchmark equivalence are unchanged and still pass.

**G. Publication versus confirmed receipt (V).**
- *Reproduced:* `derive_availability(publication=<confirmed>)` gave confirmed availability and a strict pass without any recorded receipt.
- *Correction:* only a confirmed retrieval (Altura's recorded receipt) gives confirmed availability. Provider publication, whether confirmed, reported or estimated, gives an estimate, and its basis says "not Altura's receipt". Receipt is never inferred from publication, and the reported, estimated and unknown classifications are preserved.
- *Tests:* confirmed receipt, confirmed provider publication, estimated availability (issue + assumed delay) and missing timestamps, each in strict and benchmark mode; receipt plus publication; receipt before a confirmed publication (contradiction) against a reported one (no contradiction); an estimated receipt is not confirmation; in strict mode only a recorded receipt passes.

**Scalability (section 5; V; full record `round1/scalability/SCALABILITY.md`, synthetic metadata only).** Batch registration costs the same in both versions: 13,380 files in one call took about 0.3 s, 3.0 MB of manifest, 0.04 s per history check and about 32 MiB peak. Repeated single publications differ sharply:
- **Reviewed cumulative format:** history grew with the square of the generation count. 400 publications gave 18.0 MB of manifest; 1,000 single-record generations gave 120.9 MB and 1.3 s for every call. Projected: about 1.6 GB after 3,650 and about 12 GB after 10,000 generations.
- **Corrected delta format:** linear. 400 publications gave 214 kB; 2,000 gave 1.07 MB (0.031 s per check); 10,000 generations 5.6 MB and 0.16 s; 50,000 generations 27.9 MB, 0.85 s and about 195 MiB.

Memory follows the record count in both formats (about 2 KiB per record held during a check). Each publication re-reads the history up to three times and makes about eleven fsyncs: 60 ms each at 100 generations, 111 ms at 2,000.

Batching alone is not sufficient for run-by-run collectors (TODO 47). The delta format keeps the same seal, chain and head and adds no technology. Its baseline protection follows directly from the format: a path recorded once is never recorded again, so even a forged, chained, sealed generation that repeats a path is refused (tested). A SQLite manifest and checkpointing were considered and not pursued. Manifest schema version 2: version 1 metadata is refused, never converted, and none exists outside test and evaluation folders. **No material architectural decision was found necessary. The format change is flagged for the independent reviewer to confirm it is within the delegated scope.** Remaining growth is recorded, not acted on.

One measurement run was stopped deliberately. A 10,000-generation build through repeated calls was projected to take about an hour and was stopped after about 1,000 generations. Its temporary synthetic folder (4.1 MB, metadata only) was inspected and removed, and the scale was measured by direct synthetic writes instead.

**Unchanged (V):** `timegate.py`, `receta.py`, publication-delay settings, operational decisions, training eligibility, rules, corrections and Creo. TODO 42 code and tests are byte-identical to the reviewed package. TODO 44 remains definitions and helpers that nothing imports.

**Results (V, 2026-12-12).**
- `tests.test_integrity`: 60 OK (29 before), including `RealSamples` (four TODO 35 samples registered in place).
- `tests.test_timeprov`: 31 OK (20 before), no skips. `tests.test_timegate`: 12 OK.
- Five repeated runs of these three suites with `-W error::ResourceWarning`: OK.
- The new tests against the reviewed code: 91 run, 39 failures, 35 errors, 2 skipped (`round1/tests/SUMMARY.md`).
- **Combined regression** (48 modules, loopback-only guard from the start, temporary files inside the repository): **918 tests, 912 passed, 5 failed, 0 errors, 1 skipped**. The failures are the four known ERA5 and the one `test_receta` failure, both outside scope. The skip is the workflow replay. `test_chatlog` 11/11.
- **Round 0 arithmetic** (G4, corrected beside the original sentence): 876 = 869 passed + 6 failed + 1 skipped originally; 870 + 5 + 1 after the loopback rerun.
- **Protected (V):**
  - the 19 baseline checksums OK; TODO 35 manifest `7ed0c77b...` unchanged; frozen samples unchanged;
  - ERA5 diff `82866e65...` unchanged; no change against HEAD to `timegate.py`, `receta.py`, `sites/`, `.github/` or `scripts/`;
  - live database sizes and modification times, and the 100-path originals ledger, unchanged across the regression;
  - original package `09ba3339...` preserved;
  - `era5.service` inactive and disabled; no ERA5 collector running;
  - complete 98-sample verifier: 98 of 98 pass, 32 cross-checks, 4.20 s, 196,892 kB peak; output identical to round 0 apart from timings.
- Nothing staged, committed, pushed or deployed.

**Limitations (recorded).**
- *Paths and the trust boundary:*
  - the trust boundary above;
  - a data root or metadata folder reached through a symbolic link must be given by its real path;
  - concurrent hostile link races are not excluded;
  - publication needs `staging/` on the data root's file system (a sub-folder on another mount fails safely at the link, before the final name exists).
- *Recovery:*
  - an `UNRESOLVED` recorded file needs a person, and publication stays blocked until then;
  - recovery still stops with `UnsafePath` if an intent's own folder became a link (as before);
  - interrupted writes of quarantine `reason.json` files are not scanned.
- *Cost:* history checks grow linearly with generations and memory with records.
- *Evidence:* timings are warm-cache on one laptop; the network guard is Python-level only; all results here are local and not independently reproduced.

**Status (as written; superseded: Batch 1 CLOSED 2026-12-12, see G8).** Batch 1 was **not closed** then: TODO 43 and 44 await ChatGPT's re-verification of these corrections, and TODO 42 closes with the batch. Review package: `evaluations/historical_integrity/batch1/independent_review_round1.zip` (SHA-256 in `independent_review_round1.zip.sha256`). The original `independent_review.zip` is preserved. [2026-12-13: the round 1 package and its checksum file were deleted; the SHA-256 survives in `evaluations/historical_integrity/batch1/independent_review_round3.zip` at `batch1_review_round3/evidence/round1_package_independent_review_round1.zip.sha256`. The original `independent_review.zip` is still kept.] TODO 45-48 not started. [Update 2026-12-12: ChatGPT's round 2 review accepted these corrections apart from findings H and I (TODO 43), corrected in G6.]

### G6. Independent review round 2 corrections (TODO 43 findings H and I; corrected and LOCALLY TESTED 2026-12-12; CLOSED 2026-12-12 with batch 1 after ChatGPT's final independent review; see G8)

*[2026-12-13: the `round2/` working folder cited below was deleted and no copy of its reproductions survives; the round 2 package was deleted too (its SHA-256 is in `evaluations/historical_integrity/batch1/independent_review_round3.zip`).]*

**Authority.** Fabian's delegated development approval (DECISIONS 2026-12-12). Only corrections H and I were made; TODO 45-48 were not started. Labels as in E and G: **V** verified by Claude Code on the laptop.

**Independently verified by ChatGPT (round 2 review of `independent_review_round1.zip`, as reported to Claude Code):**
- all 163 listed package file checksums;
- 141 automated test passes, 4 skips, 0 failures;
- all seven original findings A-G corrected;
- the regression arithmetic (918 tests, 912 passed, 5 known failures, 1 skip), reconciled against the supplied logs;
- TODO 42 implementation and tests unchanged; `timegate.py`, `receta.py` and the TODO 35 manifest unchanged.

Accepted: the revised incremental integrity record format is within the approved architecture. ChatGPT's independent calculation of 1,000 synthetic generations gave about 120.92 MB (cumulative) against 0.55 MB (incremental, excluding the small head record). No further scalability development is required. **TODO 42 and 44 pass the supported independent review**; TODO 43 needed two targeted corrections. The accepted TODO 42 and TODO 44 implementations were not modified (`src/pgforecast/sourcetables.py`, `timeprov.py` and their tests are byte-identical to the round 1 package).

**Preparation (V).** HEAD `639353098a01a2e3ccbab1ddd70dfa1c344af450`; working tree, the 19 protected checksums, the TODO 35 manifest (`7ed0c77b...`), the ERA5 diff (`82866e65...`), live database sizes and both earlier packages (`09ba3339...`, `e23521c6...`) recorded in `round2/baseline_round2.txt` before any change. The round 1 code was frozen in `round2/before_src` so both findings were reproduced against exactly what ChatGPT reviewed.

**H. Verification during concurrent publication (V).**
- *Reproduced* (`round2/repro/findings_BEFORE.txt`), three ways: another `Dataset` instance publishing b after verify had read the manifest (ChatGPT's reproduction); another OS process doing the same; and another instance running `recover()` of a pending publication of b. Each time the report said generation 1, complete, consistent, `checksum_verified: true` while the dataset had reached generation 2 (or recovery had added b), and `writer_active` was `False`.
- *Root cause:* `verify()` took no lock. It read the manifest, then the files, then sampled `writer_active()` at the end, so it combined states from different moments and the sample could not describe the moment the manifest was read.
- *Correction:* `verify()` holds the dataset lock in **shared** mode (`flock LOCK_SH`) from before it reads the manifest until its last file check. Publication, registration and recovery already took the exclusive lock without waiting, so they now raise `Busy` at once while a verification runs: they cannot change the manifest, head, intents, staging or the data files during it. No existing locking code was changed; no new lock, no thread, no wait loop in the writers, so no deadlock is possible (nothing blocks without a limit).
- *Behaviour, exactly:*

  | Situation | Result |
  |---|---|
  | verification starts while publication, registration or recovery holds the exclusive lock | `verify()` raises `Busy` ("verification not performed"), at once; `verify(timeout=s)` polls for up to `s` seconds, then `Busy` |
  | publication, registration or recovery starts during a verification | that call raises `Busy` at once (it never waits) |
  | two verifications | both run (shared locks do not exclude each other) |
  | partial (`only=`) or routine verification | takes the same shared lock; a partial report still says `selection: partial` and never `checksum_verified` |
  | the metadata folder does not exist yet | nothing to lock: `lock = "not needed: ..."`, generation 0, nothing is created |
  | the lock file is missing but the folder exists | verify creates the empty lock file (the one thing it may create) |
  | the lock cannot be taken or created (read-only media) | the files are still checked; `lock = "UNAVAILABLE: ..."`; `consistent` and `checksum_verified` are withheld (no snapshot guarantee) |
  | any exception inside verify | the lock is released (descriptor closed) |

  The report has a new `lock` field and no `writer_active` field (that sample was the defect; the method `writer_active()` remains as an unlocked helper that is true only while an EXCLUSIVE holder runs).
- *Guarantee (exact):* a report from `verify()` describes the dataset **exactly as it was throughout the run**, as far as this module's own writers are concerned. Interrupted-publication findings in it are therefore never transient. It does not cover anything that ignores the advisory lock: a provider tool or a person changing a data file during the run is not prevented, and that is the very thing verification is meant to detect.
- *Limitations (recorded):*
  - the shared lock lasts the whole run, so a long full verification (minutes for a large gridded dataset) makes writers retry later; use `only=` or `ROUTINE` for a quick look;
  - the lock-free helpers (`current()`, `generations()`, `intents()`, `writer_active()`, `sha256_file`) can still show a mixed or stale state during a write; only `verify()` makes the promise;
  - `flock` is advisory, per open file description (two instances in one process exclude each other like two processes), local POSIX file systems only, not safe on network file systems;
  - a verifier on read-only media gets no consistency claim.
- *Alternatives considered:* verifying without a lock and re-reading the head at the end to flag "the dataset moved on" (it detects publication but not a recovery that changes the dataset without moving the head, and it still returns a mixed report); an exclusive lock for verification (needlessly stops two verifications from running together); a retry loop inside verify. None is simpler than reusing the one lock.
- *Tests* (`ReviewH_ConcurrentVerification`, 14): publication during verification, deterministic (separate instance, at the first file check, after the manifest was read) and by a separate OS process; registration, recovery and lock acquisition refused; recovery during verification and verification during recovery (deterministic, from inside recovery's first hash); verification during a slow publication by a separate process (immediate `Busy`, then `timeout=` waits and the report shows generation 2 with both files); bounded waiting with a thread holding the lock; shared verifications; partial and routine levels; lock released after every outcome (bad level, damaged history, an error inside the checks); new dataset (nothing created); only the empty lock file may be created; unavailable lock withholds the claims; deterministic reports.

**I. Damaged publication intent (V).**
- *Reproduced* (`round2/repro/findings_BEFORE.txt`): b published up to its final name (`after_link`), its intent corrupted, `recover()` run. Recovery quarantined the unreadable intent and the staging name; b stayed in the dataset without a manifest record; the next `verify()` reported `consistent: true` and `checksum_verified: true`, `publish` of an unrelated file succeeded, and a changed b was accepted by `register_existing` as a new baseline. The same loss of evidence happened when the intent was damaged before the final name existed.
- *Root cause:* recovery treated "intent cannot be read" as "intent can be put away". An unreadable intent cannot say which file it belongs to, so removing it removed the only record that a publication was unresolved.
- *Correction (conservative, no new subsystem):* an unreadable intent is **kept in place** and reported as an unresolved condition. `recover()` returns `UNRESOLVED: intent intents/<name> is unreadable (<reason>); kept untouched with its staging file(s) [...]; the file it belongs to cannot be identified (nothing is guessed, no file is touched); resolve by hand: design/data_foundation.md G6` and does nothing else: the intent, the staging files that carry its key and any final file stay exactly where they are, across restarts and repeated recoveries (the answer is identical every time). `verify()` lists it under `interrupted_publications` and `unresolved` (`UNREADABLE publication intent ...`), so `consistent` and `checksum_verified` stay false; `publish()` and `register_existing()` refuse ("run recover() first"), so a file left by the interrupted publication cannot be accepted as a baseline. The module never guesses the destination or the checksum, never touches the final file, and scans nothing beyond `intents/` and `staging/` (other temporary or data files in the data folders are neither scanned nor moved). "Unreadable" covers: not valid JSON, empty or binary content, a seal that does not match, a wrong schema, a folder or a symbolic link in place of the file.
- *Diagnostic.* Three places say it, with the same words: the recovery action, `verify()['unresolved']` and the refusal of publication or registration.
- *Manual resolution procedure (a person; the module never does this, and nothing runs against the dataset meanwhile: check `writer_active()` and do not hold the lock):*
  1. Leave the data files, the damaged intent `intents/<key>.json` and the staging files `staging/<key>.*.part` alone.
  2. **If a valid copy of the intent exists** (a backup, or the sealed file as written): put it back under the same name in `intents/`, then run `recover()`. It completes the publication (records the final file if it matches the intent exactly, otherwise quarantines it as CORRUPT) or quarantines the unpublished staging file, as for any interrupted publication.
  3. **If there is no copy:** find what the interrupted publication may have left: `verify(unrecorded_glob="*")` (or a narrower pattern such as `"*.nc"`) lists the files in the data root that are not in the manifest. The `<key>` in the intent's name is `sha256(relative path)[:32]` (`hashlib.sha256("a/b.nc".encode()).hexdigest()[:32]`), so a person can check which candidate path it belongs to; the module does not do this for you.
  4. Put the evidence away: move the damaged intent and every `staging/<key>.*` file into a new folder under `quarantine/` (for example `quarantine/manual_<date>/`). Nothing is deleted. Publication and registration are allowed again.
  5. Decide about the final file, if there is one: **abandon** it (remove it: it was never recorded, so it is not an established original) or **keep** it by registering it deliberately with `register_existing([path], note="...")`. That records basis `established_on_existing_file`, which proves neither that it is the intended publication nor that it is the original download; compare it with the source first.
  6. Run `verify(unrecorded_glob="*")`: it is consistent only when no unrecorded file is left.
- *Review of `test_corrupt_intent_is_isolated`.* It expected a consistent, fully verified dataset right after the unreadable intent was moved away, which is exactly what concealed the unresolved publication. It is replaced by `Interruption.test_corrupt_intent_stays_unresolved`.
- *Tests* (`ReviewI_DamagedIntent`, 11, plus the replaced test): ChatGPT's reproduction (damage after the final name, then change and register b: refused); damage before the final name; damage after the record was written (`after_manifest`, `after_head`); seven kinds of damage (truncated, empty, binary, bad seal, wrong schema, folder, link); repeated recovery (identical output, nothing consumed); nothing guessed or changed (inode, mode, size, mtime, content of b, intent and staging files unchanged; no quarantine entry; no generation); survives a restart (a new process, including refused publication); provider and other files in the data folders untouched; restoring the original intent resolves normally (completed or not published) and a valid intent with another checksum cannot adopt the file (b is quarantined as CORRUPT); both branches of the manual procedure (discard, register).

**Results (V, 2026-12-12).**
- `tests.test_integrity`: **85 OK** (60 before; 25 new in `ReviewH_ConcurrentVerification` and `ReviewI_DamagedIntent`, one rewritten), including `RealSamples`. 23 of the 25 new tests fail against the round 1 code; the other 2 guard against over-locking and pass on both (`round2/tests/SUMMARY.md`).
- Reproductions: round 1 code 5 `DEFECT PRESENT`; corrected code 5 `CORRECTED` (`round2/repro/`).
- Repeated runs: `ReviewH` + `ReviewI` 8 times with `-W error::ResourceWarning`, and `ReviewH` 3 times with four busy CPU loops running: all OK.
- Relevant regression (each module in its own process, loopback-only network guard): `test_timeprov` 31 OK, `test_timegate` 12 OK, `test_sourcetables` 42 OK, `test_stage4` 31 OK, `test_historical_samples` 55 OK, `test_build_test_samples` 40 OK; `test_receta` 15 of 16 (the known `test_publish_delays_cover_the_run_log`, out of scope). The round 1 combined regression (918 tests, 912 passed, 5 known failures, 1 skip) remains applicable to every module not rerun, because only `integrity.py` and `tests/test_integrity.py` changed.
- Protected files (V): the 19 baseline checksums OK; TODO 35 manifest `7ed0c77b...`; ERA5 diff `82866e65...`; no change against HEAD to `timegate.py`, `receta.py`, `sites/`, `.github/`, `scripts/`; live databases and the 100-path originals ledger unchanged before and after; both earlier packages unchanged; `era5.service` inactive and disabled, no ERA5 collector. Complete 98-sample verifier: 98 of 98 pass, 32 cross-checks, 4.57 s, 196,668 kB; output identical to the earlier runs apart from timings.
- Nothing staged, committed, pushed or deployed. Review package: `evaluations/historical_integrity/batch1/independent_review_round2.zip` [2026-12-13: deleted; its SHA-256 survives in `evaluations/historical_integrity/batch1/independent_review_round3.zip` at `batch1_review_round3/evidence/round2_package_independent_review_round2.zip.sha256`].
- *Interrupted operation (recorded):* while the documentation was being written the laptop's disk (`/`) reached 100% because of another workload (a 786 MB dump written by the logbook feasibility work at 15:41; the disk then recovered to 73 GB free). The write of this file was cut off and left `design/data_foundation.md` at 0 bytes. It was restored from the round 1 package copy (SHA-256 `2756709c...`, identical to the pre-round-2 file, every other document compared the same way) and the round 2 edits were redone with atomic writes (temporary file, fsync, size check, rename). The test and regression runs finished before the disk filled; the evidence files were checked afterwards (none truncated, the empty `before_vs_after.diff` is the legitimate empty difference). Scratch folders under `round2/tmp` were deleted by hand to free space (all re-creatable; the old-code test output is kept in `round2/tests/`).

**Limitations (recorded).**
- *H:* as listed above (writers retry during a long verification; unlocked helpers; advisory, local `flock`; no consistency claim on read-only media).
- *I:*
  - an unreadable intent always needs a person, even when the damage happened before the final name existed, because the module cannot know that without the intent;
  - the procedure moves files inside the metadata folder by hand: it is the only sanctioned manual edit, and while it is done no writer may run;
  - recovery still stops with `UnsafePath` if a readable intent's folder became a symbolic link (as before);
  - nothing detects a damaged intent that was deleted outright (an interrupted publication whose intent is missing is invisible except through unrecorded files, as in G5: `verify(unrecorded_glob=...)` is the diagnostic).
- *General:* the trust boundary of G5 is unchanged; timings are warm-cache on one laptop; the network guard is Python-level only; all results are local and not independently reproduced.

**Status (as written; superseded: Batch 1 CLOSED 2026-12-12, see G8).** Batch 1 was **not closed** then: ChatGPT must independently verify corrections H and I; TODO 42 and 44 passed and close with the batch. TODO 45-48 not started.

### G7. Independent review round 3: finding H2, dataset creation race (corrected and LOCALLY TESTED 2026-12-12; CLOSED 2026-12-12 with batch 1 after ChatGPT's final independent review; see G8)

*[2026-12-13: the `round3/` working folder cited below was deleted; its reproduction (`repro_h2.py`, `findings_BEFORE.txt`, `findings_AFTER.txt`) survives in `evaluations/historical_integrity/batch1/independent_review_round3.zip` under `batch1_review_round3/evidence/repro/`.]*

ChatGPT independently verified the H and I corrections (112 package file checksums, 25 targeted integrity tests, 41 timestamp and time-gate tests) and reproduced one remaining defect.
- *Defect (reproduced, `round3/repro/findings_BEFORE.txt`):* `verify()` on a dataset with no metadata folder takes no lock (`lock = "not needed"`). If another writer creates the dataset and publishes a right after that first look, and publishes b during the file checks, the report said generation 1, consistent, `checksum_verified: true` while the dataset was at generation 2. Root cause: every lock state except `UNAVAILABLE` was treated as sufficient, although no lock had been taken.
- *Correction (smallest):* `verify()` discards a report whose lock is "not needed" if the metadata folder exists when the pass ends, and verifies again; the second pass finds the folder and takes the real shared lock (the module never deletes the folder, so two passes are enough). A dataset that still does not exist at the end is reported as before (generation 0, nothing created, no complete claim). A populated dataset therefore never receives a complete checksum-verification claim without the shared lock.
- *Tests:* `ReviewH_ConcurrentVerification.test_dataset_created_during_verification_is_never_claimed_complete_without_the_lock` (deterministic: the interleaving of the independent reproduction, ending in a report with lock `shared`, generation 2, 2 files checked) fails on the round 2 code; `test_genuinely_empty_dataset_stays_unlocked_and_unclaimed` keeps the read-only behaviour for an uninitialised dataset. `test_integrity` 87 OK (85 + 2); `test_timeprov` 31 OK; `test_timegate` 12 OK; the H class passed 5 repeated runs with `-W error::ResourceWarning`.
- *Protected (V):* the 98-sample verifier 98 of 98; 19 baseline checksums, ERA5 diff `82866e65...`, databases and earlier packages unchanged; nothing staged. Other suites were not rerun (only `integrity.py` and its test changed). Package: `evaluations/historical_integrity/batch1/independent_review_round3.zip`. Limitations as in G6. Batch 1 not closed; TODO 45-48 not started.

### G8. Batch 1 closure (TODO 42-44; CLOSED 2026-12-12)

**Decision (Fabian's delegated approval, 2026-12-12; ChatGPT's final independent review).** ChatGPT's final review of the round 3 package (`independent_review_round3.zip`, SHA-256 `388ceadb4999a7903adcdd94a995a8a471eba8cc64cc8b538b43930db7872e7f`) passed. TODO 42, 43 and 44 are formally closed and recorded as a local Git checkpoint (not pushed, not deployed). Batch 2 (TODO 45-48) is the next authorised batch and has NOT started.

**Independently verified (ChatGPT, reported to Claude Code; not reproduced by Claude Code):**
- the round 3 package SHA-256 and all 95 listed file checksums;
- 130 unique independent tests: 126 passed, 4 skipped, 0 failures, across two execution runs;
- finding H2 (dataset creation race) reproduced against the round 2 code and confirmed corrected in round 3;
- the accepted TODO 42 and TODO 44 implementation and tests unchanged; `timegate.py`, `receta.py` and the TODO 35 manifest unchanged across the review packages;
- all earlier review corrections (A-G, H, I, H2) accepted; no further corrective development required.

**Locally reported (Claude Code, not independently verified; kept separate on purpose):**
- the complete 98-sample TODO 35 verifier: 98 of 98 pass, 32 cross-checks, output identical to the earlier runs apart from timings; the 19 protected checksums and the frozen samples unchanged at closure (`evidence/protected/`);
- the combined round 1 regression: 918 tests, 912 passed, 5 known failures (four ERA5, one `test_receta`, both out of scope), 1 skip; the round 0 arithmetic (876 = 869 + 6 + 1; after the loopback rerun 870 + 5 + 1) is recorded beside the original, not rewritten;
- the relevant round 2 and 3 regression (integrity 87, timeprov 31, timegate 12, sourcetables 42, stage4 31, historical samples 55, build test samples 40 OK; `test_receta` 15 of 16 with the known out-of-scope failure).

**Accepted limitations (carried forward, not resolved by the closure):**
- the integrity record trust boundary: consistent rewriting of all history and the head, or deletion of every record together, is not detected;
- the locks are advisory local POSIX `flock` (not safe on network file systems); a long full verification makes writers retry; only `verify()` promises one state; the lock-free helpers can show a stale or mixed state;
- a damaged publication intent needs a person (G6 procedure); a damaged intent deleted outright is visible only through `verify(unrecorded_glob=...)`;
- the monitoring state and format decisions of G5 apply; the network guard is Python-level only; timings are warm-cache on one laptop;
- nothing in Batch 1 is wired into any collector (TODO 45-48 and later); the time gate, Receta, publication delays, training eligibility, rules, corrections, Pattern Hunter and Creo are unchanged.

**Preserved.** All historical findings, reproductions and review records are kept: G, G2-G7, the original `independent_review.zip`, `independent_review_round1.zip` and `independent_review_round2.zip`, and `independent_review_round3.zip`. [2026-12-13: `independent_review_round1.zip` and `independent_review_round2.zip` were deleted in housekeeping Stage 3; their SHA-256 values survive inside `independent_review_round3.zip` (`batch1_review_round3/evidence/`). The original package and round 3 are kept.] Their checksum records are alongside.

**Tomorrow's starting point.** Batch 2 (TODO 45-48: GFS tools and verification corrections, existing dataset integrity records, BOM and Mystic collector improvements, integrated regression) is authorised but not started and needs no further approval beyond the delegation. First step when it starts: read G8, `design/data_foundation.md` section E and the items 45-48 text in TODO.md. Working-tree items that stay uncommitted and out of this checkpoint: the unrelated ERA5 edit in `scripts/fetch_era5_recent.py` (SHA-256 of its diff `82866e65...`), which is not part of Batch 1 and whose ownership is unchanged.

## H. Historical integrity development batch 2 (TODO 45-48, Stages 5-8 of the historical integrity sequence; IMPLEMENTED and LOCALLY TESTED 2026-12-12 under Fabian's delegated authority; independent review round 1 found six defects A-F, CORRECTED and LOCALLY TESTED 2026-12-12, see H7; review round 2 found three more, G-I, CORRECTED and LOCALLY TESTED 2026-12-12, see H8; review round 3 found one more, J, CORRECTED and LOCALLY TESTED 2026-12-13, see H9; CLOSED 2026-12-13 with batch 2 after ChatGPT's independent round 4 review passed (H10); local Git checkpoint, not pushed, not deployed)

Everything in this section was implemented and tested by Claude Code on the laptop. Nothing here is independently verified yet. The operational collectors (`collect_bom.py`, `collect_ffwx.py`, `fetch_ffwx.py`), `daily.yml`, the operating mode (`collection_only`), `timegate.py`, `receta.py`, the rules, corrections and Creo are unchanged. No weather was downloaded, no provider was contacted, no GFS collection was started, and no original data file was changed. Evidence is in `evaluations/historical_integrity/batch2/` (Git-ignored) [2026-12-13: the working folders were deleted; the H0-H6 evidence survives in `evaluations/historical_integrity/batch2/independent_review_batch2.zip` under `batch2_review/evidence/`, and the review-round evidence in `evaluations/historical_integrity/batch2/independent_review_round4.zip` under `batch2_review_round4/evidence/`].

### H0. Preflight and pre-development baseline (2026-12-12)
- Repository root `/home/fabian/projects/altura/forecast` (`git rev-parse --show-toplevel`). No pull.
- Batch 1 checkpoint `3dd70a40754f8b9a4ecdf1658939b256172f8f25` ("Close historical integrity Batch 1 (TODO 42-44) after independent review"). It records 126 passed / 4 skipped / 0 failures in the independent review, 95 verified package checksums and the TODO 35 manifest unchanged (G8). TODO 35 checkpoint `639353098a01a2e3ccbab1ddd70dfa1c344af450` is in local history. TODO 34 and 35 are closed. No outstanding Batch 1 correction.
- Working tree before Batch 2: only ` M scripts/fetch_era5_recent.py` (the unrelated ERA5 edit, diff SHA-256 `82866e65350f267f7a5770224def88c36767376be407c47852ec21054cf3f87d`), preserved untouched throughout. `era5.service` inactive and disabled, no ERA5 process.
- Protected snapshot `baseline/protected_before.json`: SHA-256 of 70 protected files (the ERA5 scripts, `daily.yml`, operating configuration, rules, calendars, the TODO 35 manifest `7ed0c77b…` and frozen samples, operational collectors, Batch 1 modules), plus a size/mtime ledger of 16,286 original data files.
- Baseline regression (`baseline/regression/`): 48 modules, each in its own process, with a loopback-only network guard and `TMPDIR` inside the repository. 945 tests, 939 passed, 5 failed, 0 errors, 1 skipped. Failures and skip:
  - four `tests.test_fetch_era5_recent` failures (`ManifestAndResume.test_resume_skips_finished_months`; `Months.test_month_with_no_day_yet_left_out`, `test_range_newest_first`, `test_task_order_single_then_pressure`), all from the unrelated uncommitted ERA5 edit;
  - `tests.test_receta.TestTimeGateSettings.test_publish_delays_cover_the_run_log` (ecmwf_ifs025 8.69 h in `model_runs/log.csv` > Receta's 8.5 h, TODO 26);
  - skip `tests.test_stage5.S7WorkflowReplay.test_s7_replay_scenarios` (needs `STAGE5_REPLAY=1`).

### H1. TODO 45: GFS tools, version control and verification corrections
**Implemented.**
- `scripts/gfs_reference/` holds tracked copies of the as-run tools; the originals in `data/raw/gfs_reference/tools/` are unchanged (SHA-256 in `scripts/gfs_reference/README.md` and `stage45/original_tools.sha256`).
- Corrected copies:
  - `fetch_gfs_ref.py`: the dead data-count check is replaced by `data_count_problem` (data values must equal the grid points when there is no bitmap, or the bitmap's set bits). It writes the provider index before the subset, fsyncs the file, the folder and every manifest line, and removes the temporary file after a failed publication.
  - `convert_cycle.py`: never replaces an existing NetCDF; refuses repeated manifest keys; the conversion arithmetic is unchanged.
  - `verify_cycle.py`: checks each input's size and SHA-256 against the manifest, the per-step counts and the NetCDF provenance attributes. Finding B2-2 is fixed (below).
  - `convert_all.sh`.
- Verbatim copies: `compare_gfs.py` and five records in `history/`.
- `requirements-gfs.txt` records the collection venv (ecCodes 2.50.0 via eccodes-python, netCDF4, numpy; `stage45/gfs_venv_freeze.txt`). Nothing is installed in `.venv`.
- New independent verifier, `src/pgforecast/gfsref.py` + `scripts/verify_gfs_reference.py`. It is pure Python, so it does not share ecCodes with the tools it checks. It:
  - restates the request (fields, levels, steps, cycles, grid, statistical fields, product identity);
  - checks every file against the collector manifest (path, URL, size, SHA-256);
  - recomputes the index selection;
  - checks every GRIB2 message: parameter, level, reference time, analysis or forecast identity, forecast time, statistical interval (template 4.8), grid, data and bitmap counts, packing template, duplicates and unexpected or missing messages;
  - checks each NetCDF: attributes, coordinates, one variable per source message, the time meaning through `timeprov.gfs_name_interval`.
- Evidence labels: PROVIDER (what NOAA's index and files state), VERIFIED (checked here), INFERRED (for example the bitmap rule), UNKNOWN (first publication time, upstream correctness).

**Results (real collection, read only).**
- `verify_gfs_reference.py` on all 144 cycles: 1,152 GRIB2 files, 47,952 messages, 7,776 statistical messages, 0 bitmaps, 144 NetCDF files. No findings, PASS. 81 s, 140 MB RSS (`stage45/verify_all_144.json`). [Correction 2026-12-12, review round 1 finding A: this run checked the cycles the manifest listed, not an independent expectation; an empty or shortened manifest would also have passed. Re-run against the approved 144-cycle coverage after the correction: PASS, same counts (H7).]
- Corrected `verify_cycle.py` (exact values, ecCodes child) on all 144 cycles: 47,952 of 47,952 messages exactly equal, 0 failures, 7,776 statistical fields checked, CF decode maximum absolute difference 1.455e-11. Identical on every count to the recorded 2026-12-09 run for 144 of 144 cycles. 27 min 29 s wall, 313 MB peak RSS (`stage45/verify_cycle_all/`).
- `RealCycle`: the corrected converter re-run on an isolated copy of 20261123/12 reproduces the existing NetCDF exactly (335 variables).

**Tests.**
- `tests/test_gfs_tools.py`: 23 tests on synthetic GRIB2 with the real grid header. Covers the specification against the fetcher, the verbatim checksums, the dead-check demonstration, fetch ordering and fsync, defect detection (parameter, level, reference time, identity, forecast time, grid, counts, bitmap, template, statistical interval, missing, duplicated, reordered and unexpected messages, file corruption, manifest and NetCDF defects), real samples and exit codes.
- `tests/test_gfs_tools_numeric.py`: 5 tests through the ecCodes interpreter. Skipped with the reason where no such interpreter exists.

**Findings.**
- **B2-1** (not changed): `timeprov.gfs_name_interval` returns unknown for a converter name with a `__dup2` suffix. It fails safe, `timeprov` is unchanged, and `gfsref` strips the suffix before asking.
- **B2-2** (fixed in the tracked copy): the as-run `verify_cycle.py` compared values even when the missing-value masks differed, and crashed on the shape mismatch. Now a mask difference is a failure and the values are not compared; the equal-mask comparison is unchanged. No real cycle has a bitmap, so no recorded result was affected.

**Not done (out of scope).** No new collection, no scientific comparison against BARRA-C2 or observations, no upstream verification. The ecCodes decode itself is trusted.

### H2. TODO 46: integrity records for the existing historical datasets
**Implemented.** `src/pgforecast/histrecords.py` + `scripts/historical_integrity_records.py`, using `integrity.Dataset` (Batch 1) unchanged.
- Eleven datasets are declared, each with file classification rules:
  - baseline: ERA5 original and recent, BARRA-C2, GFS reference, Open-Meteo Single Runs, BOM DWO, Mystic raw;
  - snapshot: `forecast.sqlite`;
  - live: `data/ffwx/mystic.csv`, `observations/`;
  - excluded: `source_tables.sqlite`;
  - collector state: manifests, logs, `jobs.json`;
  - any file that matches no rule is unclassified and fails.
- A file is recorded only after a format check (NetCDF, GRIB2 and JSON open, CSV header) and, for GFS and ERA5, after a cross-check against the collector's own record. A failing file is refused and never recorded.
- Records live in `data/integrity/<dataset>/`, outside every data folder. They are batched (one sealed generation per 2 GiB or 1,000 files), so an interrupted run resumes where it stopped.
- A provenance document is published only when nothing is pending. Each document is deterministic and supersedes the previous one, which is kept.
- Verification is full or routine (size only, never reported as checksum verification). Results:
  - VERIFIED, SIZE_ONLY, SNAPSHOT_UNCHANGED or SNAPSHOT_CHANGED, NOT_BASELINED;
  - INCOMPLETE (pending work or no document);
  - FAILED (changed, missing, unrecorded or unclassified files, damaged records);
  - BUSY.
- A changed recorded file is never re-baselined.

**Results on the real datasets (2026-12-12).** Inventory 0.4 s, no unclassified file.

| Dataset | Records | Bytes hashed |
|---|---|---|
| ERA5 original | 22 | 420,718,796 |
| ERA5 recent | 1 | 280,267,449 |
| BARRA-C2 | 13,380 | 1,132,221,336 |
| GFS reference (2,448 GRIB2/index/NetCDF files + 20 collector records) | 2,468 | 38,992,211,580 |
| Open-Meteo Single Runs | 237 | — |
| BOM DWO | 56 | — |
| Mystic raw | 11 | 3,257,274,285 |

  - `forecast.sqlite` is a snapshot with its size, mtime and SHA-256 recorded. The live and excluded datasets are accounted for, not baselined.
  - Run times: first registration 25.9 s for everything except GFS; GFS 114 s (warm cache) at 115 MB peak RSS.
  - Full verification of everything: 59 s, 79 MB RSS, all VERIFIED or SNAPSHOT_UNCHANGED. Routine: 0.5 s, all SIZE_ONLY.
  - Re-run of `register`: 1.8 s, 0 bytes hashed, 0 new records, no duplicates.
  - Every recorded checksum reproduced with coreutils `sha256sum -c` (`stage46/sha256sum/`).
  - Storage overhead: 13.0 MB of metadata, including 6.4 MB of provenance documents, for about 44.3 GB recorded (about 0.03 %).
  - Mystic raw was re-registered once after a coverage correction: the second document supersedes the first and 0 bytes were re-hashed.

**Coverage and gaps recorded (not filled).**
- BARRA-C2: 3 boxes × 20 variables × 2008-01..2026-07, no missing file.
- ERA5 original: single levels 2008-01..2009-10, no pressure-level file.
- ERA5 recent: 2026-11 only, preliminary and partial.
- Single Runs: 2026-04-02..2026-11-24, no missing date; 2026-06-11 lacks ecmwf_ifs025.
- DWO: four products, 2025-10..2026-11; the 202611 files are probably partial (inferred).
- Mystic: `mystic.csv` is identical to `mystic_1.csv`; `mystic_9228538.csv` has no header (its coverage is null with a note).
- Known gaps from earlier records are listed in each document (`KNOWN_GAPS`).

**Availability.** `file_availability` reports:
- GFS: the collector's retrieval time, confirmed (Altura's own receipt);
- ERA5: the collector's `downloaded_at`, estimated;
- every other dataset: unknown.

A file existing today is never availability evidence. No issue time is inferred.

**Tests.** `tests/test_histrecords.py` (17): classification, register and verify per dataset, coreutils reproduction, incremental re-run, new files and document chain, corrupt, missing and replaced files, no re-baselining, collector cross-check, snapshot change, damaged records, refusal, interruption between batches, a process killed while hashing, interrupted document publication, document content, exit codes.

**Limitations.**
- New checksums prove only that a file has not changed since 2026-12-12. They do not prove the original download (E).
- The per-dataset limitations are in `histrecords.LIMITATIONS`: re-encoded ERA5, BARRA-C2 sliced and without a product version, Open-Meteo history not preserved, overwritten preliminary and current months.
- The Batch 1 trust boundary applies: consistent rewriting of all records is not detected.
- Timings are warm-cache figures on one laptop.

### H3. TODO 47: BOM and Mystic collection with integrity
**Implemented.** `src/pgforecast/obsstore.py` + `scripts/collect_observations_integrity.py`, beside the unchanged operational collectors.
- Every attempt keeps its original body and an attempt record: request URL without the contact, request, response and receipt times, HTTP status, content type, SHA-256, classification, row counts and rejections. These are published through `integrity.Dataset`: never overwritten, checksummed, recoverable.
- Classification ignores HTTP success [superseded 2026-12-12 by H7 findings D and E: invalid dates, parser exceptions, freshness and delivery coverage, new class `coverage_unknown`; the span rule below is removed]:
  - complete;
  - partial (rows rejected, or a Mystic span under 23 h of the 24 h requested);
  - malformed (unreadable or wrong structure);
  - failed (network error or non-200).
- Row checks: readable time; `local_date_time_full` consistent with `aifstime_utc` in Australia/Melbourne; no time after receipt; station identity (BOM `wmo`); the same time twice with different values rejected (identical repeats accepted).
- Observation semantics are unchanged:
  - the same parsing functions (`ffwx.parse_csv`, `drop_impossible`, `to_bins_full`, `bin_to_bom_row`);
  - the same columns, units and missing values (empty);
  - BOM: the newest value replaces, and the replaced value is kept in the change record;
  - Mystic: append only, and a differing value is kept as a conflict and not applied;
  - first and last bin excluded.
- The table `tables/<station>.csv` is byte-identical to what `collect_bom.py` and `collect_ffwx.py` write for the same responses. It always equals the adopted baseline plus the change records.
- Recovery (under a lock; one collection at a time):
  - completes an interrupted table replacement;
  - replays a recorded attempt that was not applied;
  - quarantines a table changed outside the store, rebuilds it, and never deletes;
  - stops without changes on damaged records.
- `adopt` takes an existing table only if it round-trips exactly.
- `as_known_at(station, cutoff)` uses the receipt times (`timeprov`). A correction received later is invisible earlier, and a Mystic bin is never known before it ends.
- The contact value is never stored, printed or exported. Errors record the exception type only.
- The command line refuses everything without `--live` and refuses the committed `observations/` folder. A station failure does not stop the others. Exit codes: 0 complete, 3 partial, 1 failed or malformed, 4 storage, 2 usage.

**Tests.** `tests/test_obsstore.py` (19), simulated responses only:
- byte-identical tables compared with both operational collectors;
- all seven committed `observations/*.csv` round-trip byte-exactly;
- repeated responses; failed and malformed responses; time, identity and duplicate validation; missing values; Mystic span and malformed input; contact never stored or printed;
- crashes at each step, killed processes, interrupted table writes, an outside change, damaged records, locking;
- adopt then extend; the command line live gate, isolation and exit codes.

**Limitations.**
- No real BOM or Mystic response is saved locally, so the BOM `wmo` field and the response structure are taken from BOM's published JSON format and the operational parser. A live check needs Fabian's approval.
- No live run was made.
- Deployment and any change to the operational collectors or `daily.yml` need separate approval.
- Provider access and frequency are unchanged because nothing is scheduled.

### H4. TODO 48: integrated verification, retrieval and failure recovery
`tests/test_batch2_integration.py` (13 tests):
- **End to end, historical.** GFS original → records → verified retrieval (`histrecords.read_verified`) → GRIB2 parse and NetCDF values. The retrieval policy refuses:
  - unrecorded, snapshot, live and excluded files;
  - unresolved state;
  - changed bytes.

  ERA5 preliminary identity is preserved and a replacement is reported, not re-baselined.
- **Failure injection:**
  - missing and damaged metadata;
  - head pending;
  - publication interrupted at every `integrity` boundary (`after_part`, `after_intent`, `after_link`, `after_manifest`, `after_head`);
  - failed recovery then retry: a process killed with `os._exit` at `after_intent`, its intent damaged (recovery refuses), then restored (recovery completes);
  - concurrent access from a child process holding the exclusive or shared lock (Busy, no change);
  - manifest and index inconsistency.

  In every case no unverified file was served as verified, no record was duplicated and no data were lost. [Correction 2026-12-12: review round 1 showed this statement was too broad: retrieval served a file without a provenance document (finding C), with an altered collector retrieval time (finding B), and `as_known_at` served rows whose response body was corrupted (finding F). Corrected and tested in H7.]
- **End to end, observations.** A response goes through the store, `sourcetables.build_obs_bom` and `check_observations.check`, and `as_known_at` is checked before and after a correction. Mystic bins are never known before they end.
- **Real samples** (laptop only; skipped where absent; isolated copies, originals untouched): BARRA-C2, Single Runs, Mystic raw and the full GFS 20261123/12 cycle from the frozen TODO 35 samples. The new records equal the frozen manifest checksums; consumers read the original values; corruption is detected.

### H5. Regression, protected files and status
**Regression after Batch 2** (`regression_final/`, same procedure as the baseline): 53 modules, 1,022 tests, 1,016 passed, 5 failed, 0 errors, 1 skipped.
- The 5 failures and the skip are exactly the baseline's (H0): four `test_fetch_era5_recent` failures (unrelated ERA5 edit, protected, not touched), `test_receta.test_publish_delays_cover_the_run_log` (TODO 26) and the `test_stage5` workflow replay skip (`STAGE5_REPLAY=1` not set, so the workflow replay is not re-verified here; the workflow is unchanged).
- All 48 pre-existing modules give identical counts and results (`regression_final/COMPARISON_vs_baseline.txt`).
- The 77 new tests all pass: `test_gfs_tools` 23, `test_gfs_tools_numeric` 5 (ran, ecCodes child), `test_histrecords` 17, `test_obsstore` 19, `test_batch2_integration` 13 (real samples ran).
- Total 834 s.
- One `ResourceWarning` in `test_batch2_integration` comes from the pre-existing unclosed file in `scripts/check_observations.py` line 18, which also appears in the baseline's own `test_check_observations` log. It is outside the Batch 2 scope and not changed.

**Protected files** (`stage48/protected_compare_after_tests.txt`):
- The 70 protected file checksums, the data-file ledger (16,286 files), the ERA5 diff (`82866e65…`), HEAD `3dd70a4`, the `era5.service` state (inactive, disabled) and the ERA5 processes (none) are all identical to the baseline.
- The only difference is the Git status: the seven updated documents and the new untracked Batch 2 files.
- TODO 35 manifest SHA-256 `7ed0c77b7e564c5f9f3671b4fad5273798d2379870e3895ad6cf61996a8cbd58`, unchanged.
- `operating_mode.py bright` prints `collection_only`.
- Tracked code identical to `3dd70a4` apart from the protected ERA5 edit.

**Status.** TODO 45-48 are locally implemented and tested. CLOSED 2026-12-13 after ChatGPT's independent round 4 review passed (H10): local Git checkpoint, not pushed, not deployed. Combined review package: `evaluations/historical_integrity/batch2/independent_review_batch2.zip`. [Update 2026-12-12: review round 1 findings A-F corrected (H7); round 2 package `evaluations/historical_integrity/batch2/independent_review_round2.zip`. Review round 2 findings G-I corrected (H8); round 3 package `evaluations/historical_integrity/batch2/independent_review_round3.zip` [2026-12-13: the round 2 and 3 packages were deleted; their evidence and SHA-256 survive in `evaluations/historical_integrity/batch2/independent_review_round4.zip` under `batch2_review_round4/evidence/round2/` and `evidence/round3/`]. Review round 3 finding J corrected (H9); round 4 package `evaluations/historical_integrity/batch2/independent_review_round4.zip`.]

### H6. Open findings and limitations carried to the review
- **B2-1:** `timeprov.gfs_name_interval` does not know `__dupN` names. It fails safe; `timeprov` was not changed (closed Batch 1 code).
- **B2-2:** a pre-existing crash in the as-run `verify_cycle.py`, fixed in the tracked copy only.
- **BOM response format unconfirmed:** the structure and the `wmo` field of a real BOM response are unconfirmed, because no original response is stored locally. A live check needs Fabian's approval.
- **Pre-existing unclosed file:** `scripts/check_observations.py` leaves a file unclosed (outside scope).
- **No original-download proof:** the new checksums do not prove the original downloads.
- **Unreconstructed provenance:** BARRA-C2 product version, Open-Meteo history originals, and the retrieval times of the Mystic exports and DWO files cannot be reconstructed; they stay unknown.
- **Mask path synthetic only:** the GFS mask comparison path is exercised only synthetically, because there are no bitmaps in the real data.
- **Warm-cache timings:** all timings are warm-cache figures on one laptop.
- **Not built:** no ERA5-specific work (deferred to the self-hosted server), no scientific comparison and no deployment.

### H7. Independent review round 1 (ChatGPT): six findings A-F, CORRECTED and LOCALLY TESTED 2026-12-12; CLOSED 2026-12-13 with batch 2 after ChatGPT's independent round 4 review passed (H10); local Git checkpoint, not pushed, not deployed

*[2026-12-13: the `round2/` working folder cited below was deleted; `repro/reproduce_findings.py`, `results/`, `regression/`, the protected-file checks and `evidence/real_data/` survive in `evaluations/historical_integrity/batch2/independent_review_round4.zip` under `batch2_review_round4/evidence/round2/`; `evidence/new_tests_vs_original/` has no surviving copy.]*
ChatGPT's review of `independent_review_batch2.zip` passed all 597 internal checksum checks and found the reported local regression consistent, but independent failure testing reproduced six defects. Claude Code reproduced all six before editing (synthetic data only; `evaluations/historical_integrity/batch2/round2/repro/reproduce_findings.py`, results `round2/results/repro_before.*`): every one DEFECT PRESENT. A further ERA5 variant of B was found during the reproduction: after `downloaded_at` was altered in ERA5's `manifest.csv` (collector state, not recorded), verification still said VERIFIED and retrieval returned the altered time. The original package is unchanged (SHA-256 `1504d555c3290857f5e4f86a505d7c7c15eb149e57c08772cfa868b4a41ff32d`). The corrections were started after the original package was built; no earlier partial correction existed (file times and a byte comparison with the package).

**A. `gfsref.verify_dataset` passed an empty manifest and a manifest without whole cycles.** Cause: the expected cycles were taken from the manifest itself.
- Correction: the approved coverage is restated in code, independent of the manifest: `HISTORICAL_DAYS` (19 days, as selected on 2026-12-09 in `historical_days.txt` and `history/run_historical.sh`), `RECENT_DAYS` 2026-11-22..2026-12-08 (17 days, run records `run_A.log` and `history/finish_recent.sh`; D5 "19 historical + 17 recent days, 144 cycles"), `APPROVED_CYCLES` = 36 days x 4 cycles = 144. No historical coverage beyond these records is assumed.
- Full verification (`cycles=None`): an expected cycle with no manifest record is `CYCLE_MISSING`, missing steps `CYCLE_INCOMPLETE`, a cycle outside the expectation `CYCLE_UNEXPECTED` (its files are still checked); `historical_days.txt`, when present, must list exactly `HISTORICAL_DAYS` (`COVERAGE_RECORD_MISMATCH`).
- Partial verification (`cycles=[...]`, non-empty): each selected cycle must be expected and complete; the report says `scope: partial` and `full_collection_verified: false`. `full_collection_verified` is true only for a full-scope, checksum-level run without findings. `expected=` exists for synthetic test collections only; the command line never passes it.
- Command line: exit 0 only when the full approved collection is verified; exit 3 for a run without findings that is partial or `--no-hash`; 1 findings; 2 usage. The result line says `PASS (PARTIAL selection only; full collection NOT verified)` for a partial run.
- Real collection (read only): full verification PASS against the approved coverage, 144 of 144 cycles, 1,152 files, 47,952 messages, 7,776 statistical, 0 bitmaps, 144 NetCDF, `historical_days.txt` 19 days matching; 69 s, 145 MB RSS (`round2/evidence/real_data/`). A partial run of 20261123/12 exits 3.
- Tests (`test_gfs_tools.Coverage`, 8): approved specification against the run record, empty manifest (144 missing), missing entire cycle, missing steps, unexpected cycle, explicitly scoped partial verification (and refusal of an empty selection), the `historical_days.txt` cross-check, the real collection's coverage (laptop). Existing tests on one-cycle synthetic collections now state their expected coverage explicitly (`expected=SYN`); the command-line exit-code test was rewritten for the new codes.

**B. `histrecords.read_verified` returned weather data with an altered retrieval time.** Cause: the collector records (GFS `manifest.jsonl`, ERA5 `manifest.csv`) were read live, without checking them against anything protected.
- Correction: retrieval reads GFS collector records only from the bytes of `manifest.jsonl` that match its integrity record (it is a recorded baseline_record); a changed manifest is refused, not served. For every dataset, the collector record of the file must equal the copy written into the protected provenance document at registration; the returned `collector_record` and the availability come from that protected copy. ERA5 `manifest.csv` stays collector state (unchanged policy, ERA5 collectors untouched), so the comparison with the provenance copy is its protection. A disagreement is refused (NotVerified), never served with unknown availability. Files without a collector record (GFS NetCDF, collector records) do not depend on the manifest and stay available.
- `verify` now also compares every recorded file's live collector record with the provenance copy: a disagreement is FAILED (the ERA5 variant was VERIFIED before).
- No time-gate methodology or Batch 1 timestamp definition changed (`timeprov`, `timegate`, `integrity` byte-identical to `3dd70a4`).
- Tests (`test_histrecords.CollectorMetadataLeakage`, 4): altered GFS retrieval time refused and restored; altered timestamps (2020 and an hour after the cycle) never pass a 2026-01-02 cut-off; a consistently altered manifest still disagrees with the provenance copy; ERA5 altered `downloaded_at` and a removed row.

**C. `histrecords.read_verified` served a file without complete provenance.** Cause: retrieval used the provenance entry only to refuse "refused" files and accepted a missing document or entry.
- Correction: retrieval requires the latest provenance document of the dataset to exist, verify against its own integrity record and the supersedes chain, and list the file as recorded with the same SHA-256 and size (absent, incomplete, superseded, mismatched and refused entries are refused). Unresolved provenance publication concerning the dataset (an intent for one of its documents, an unreadable intent that cannot be attributed, a pending head without an identifiable publication) is refused; temporary files of a write that never reached its intent do not block (they cannot have produced a document). Other datasets are not blocked by one dataset's interrupted publication.
- `verify` now reports INCOMPLETE for a recorded file without a complete entry (`without_provenance_entry`), FAILED for an entry that disagrees with the integrity record, and INCOMPLETE for a dataset with an unresolved provenance publication or an unattributable intent (before: VERIFIED with a note).
- Real records (read only): full verification of all eleven datasets gives the same results as before (VERIFIED x7, SNAPSHOT_UNCHANGED x1, NOT_BASELINED x3), 0 files without a provenance entry, 0 collector disagreements; 46 s, 79 MB RSS. Verified retrieval spot checks served GFS (confirmed 2026-12-09T01:03:32Z), GFS NetCDF (unknown), ERA5 original and recent (estimated), BARRA-C2 and DWO (unknown).
- Tests (`test_histrecords.ProvenanceRequiredForRetrieval`, 6): absent provenance; an interruption between integrity registration and provenance publication (the new file refused, the supported files still served, then completed by `register`); an interrupted provenance publication (that dataset blocked, another dataset not; recovery completes it); an unreadable intent (every dataset blocked until removed); a damaged document; superseded, mismatched and refused entries.

**D. A Mystic reading dated 2026-12-32 escaped as an unhandled `ValueError`; nothing was published.** Cause: the timestamp check was a regular expression only; the parser exception was not handled.
- Correction: each `Date_Time` is checked for its exact format, a real calendar date and clock time (`strptime`) and existence in Australia/Melbourne (a time inside the daylight-saving start gap never comes from a correct clock); each rejected reading is recorded with its reason and the response is partial (malformed if no valid reading is left). `parse_response` turns any parser exception on provider data into a malformed classification with the exception type and message; the body and the attempt record are always published. Recovery replays through the same function. The command line also treats a storage `OSError` as a store problem for that station (exit 4) and goes on with the others. Conversion of valid readings is unchanged (`ffwx` functions untouched; the repeated hour at daylight-saving end is still resolved by `ffwx.local_to_utc`).
- Tests (`test_obsstore.ProviderDataErrors`, 6): six invalid dates and clock times mixed with valid rows (table identical to the clean response's); a response with only invalid times (malformed, evidence kept); a parser exception (malformed, published); daylight-saving start and end with a correct clock (complete, byte-identical to `collect_ffwx`), and a reading inside the skipped hour (rejected); replay after a crash; one malformed station does not stop the other six.

**E. Month-old BOM and Mystic data and a Mystic response with an 8 h internal gap were classified complete.** Cause: no freshness check for BOM; Mystic judged only by the earliest-to-latest span (at least 23 h).
- Correction, approved expectations only (nothing invented):
  - BOM: the operational gap check's limits (`check_observations.py`): a median step between readings of 20 h or more is a sparse station (Benalla) with no gap or freshness expectation, so coverage is unknown; otherwise a step over 3 h is a gap and a newest reading more than 12 h before receipt is stale, so not covered. One reading cannot establish a frequency (unknown). The start of BOM's ~72 h feed is not assessed (no exact retention is stated).
  - Mystic: the request asks for the last 24 h, so the provider's window always contains [receipt - 24 h, request start]; every 10-minute bin wholly inside it must be a full-resolution bin (`ffwx.FULL_MAX_GAP_S`, approved 2026-11-30). Any missing or thinned bin is not covered, with leading, internal and trailing bins listed separately; trailing bins are labelled with the unknown upload latency (G3). No tolerance is added.
  - New classification `coverage_unknown`: every row valid but no reliable expectation; never asserted complete. Not covered -> partial. Valid rows are applied in every case (stale or partial evidence is kept). The attempt record carries the coverage assessment. The command line ranks `coverage_unknown` with partial (exit 3). The span rule (`FFWX_MIN_SPAN_H`) is removed.
- Tests (`test_obsstore.DeliveryCoverage`, 10): constants equal to `check_observations.py`; BOM freshness 0.5 h / 11 h complete and 13 h / 30 days partial (rows kept); internal gaps 4 h (partial) and 2.5 h (complete); ten-minute, daily (unknown) and single-reading stations; a legitimate repeat 20 min later (complete) and the same response 14 h later (partial); Mystic fresh (143 of 143 bins), stale, an 8 h internal gap, start and end boundaries, a single missing bin, thinned bins, a legitimate repeat.
- Two original tests encoded the defect and were corrected: `test_mystic_table_identical_to_collect_ffwx` now receives each simulated response at its own time (a response ending 2 h before its receipt is partial; the byte-identical comparison is unchanged), and the note checked by `test_mystic_request_versus_delivery_and_malformed` is now the coverage reason.

**F. `Store.as_known_at` returned all six rows after their original response body was corrupted.** Cause: retrieval verified the change records but not the evidence behind them.
- Correction: a change record is used only if its attempt record is recorded, intact and belongs to it (attempt id, station, source, receipt time, an applied classification) and the body it names is recorded, intact and equals the attempt record's checksum and size, and nothing involved is part of an unresolved publication. A change whose evidence fails is not served: if it was received by the cut-off, every row it added or revised is withheld from then on (the older value it replaced is not served as current either) until a later intact change provides the row again; the reason is reported as an `unsupported_evidence: <change>: <why>` key with the number of withheld rows. Rows of intact changes are still served. A damaged change record, an unreadable intent or a pending head without an identifiable publication raise IntegrityError (nothing served for that store or station). `receipts()` gives None (unknown) for keys first touched by an unsupported change. `Store.verify` reports every change whose evidence is not intact. Other paths reviewed: `_replay_latest` already reads the body through the integrity check and stops on damage; `fold`, recovery and the compatible table use only change records (the table remains the operational-compatible copy, not verified retrieval).
- Tests (`test_obsstore.VerifiedRetrievalIntegrity`, 6): corrupted and missing body; damaged attempt record; unaffected observations still served, superseded value withheld, other station unaffected; damaged change record refuses only that station; interrupted change publication (earlier rows served, then recovery completes and serves the new rows); unreadable intent.

**Further defects found within scope (corrected):** `histrecords.verify` reported VERIFIED when a recorded file had no entry in the latest provenance document and when ERA5 collector metadata changed (C and B above); the GFS command line returned 0 for a partial run (A above).

**Documentation discrepancies corrected (round 2).**
- New files: the handover's "18 new files" and the Git status's 26 untracked entries describe the same set. `git status --untracked-files=all` lists 26 files: 18 new code and test files (`gfsref.py`, `histrecords.py`, `obsstore.py`; `verify_gfs_reference.py`, `historical_integrity_records.py`, `collect_observations_integrity.py`; the four corrected GFS tools `fetch_gfs_ref.py`, `convert_cycle.py`, `verify_cycle.py`, `convert_all.sh`; `test_gfs_tools.py`, `test_gfs_tools_numeric.py`, `test_histrecords.py`, `test_obsstore.py`, `test_batch2_integration.py`, `gfs_fixtures.py`, `gfs_numeric_child.py`, `gfs_numeric_child_compare.py`) plus 8 supporting files (`requirements-gfs.txt`, `scripts/gfs_reference/README.md`, the verbatim `compare_gfs.py` and the five `history/` scripts). Plain `git status` shows 16 entries because it collapses `scripts/gfs_reference/` into one. The original package lists all 26 (`diffs/batch2_new_files.sha256`). Round 2 adds no new repository file; the same 26 files plus the seven documents make up the change set.
- H1 and H4 overstated what was verified (annotated above: findings A, B, C, F). H3's classification list is superseded (findings D, E).
- CLAUDE.md said `historical_integrity_records.py verify --level full` takes about 2 min; measured 59 s (original run) and 46 s (round 2). Corrected.
- Registration time: H2 gives 25.9 s and the original completion report 26.1 s; both are right (in-process total 25.9 s, process wall clock 26.09 s, `stage46/register_1.*`).
- SPEC §1.9 described the GFS exit codes and Mystic span rule of the original code; updated to the corrected behaviour.

**Results (2026-12-12, laptop).**
- Reproduction after the corrections: all six DEFECT ABSENT (`round2/results/repro_after.*`).
- The corrected test files run against the ORIGINAL Batch 2 code (scratch tree without laptop data, `round2/evidence/new_tests_vs_original/`, `summary_by_finding.txt`): 35 of the 40 new tests fail or error there (A 7 of 8, B 4 of 4, C 5 of 6, D 6 of 6, E 9 of 10, F 4 of 6). The five that do not are guards for behaviour that was already correct (a damaged provenance document, a damaged change record, an interrupted change publication, a legitimate Mystic repeat) and `test_real_collection_coverage`, which skips without the laptop collection. 14 adapted existing tests also fail there: 13 only because the original `verify_dataset` has no `expected=` parameter (`TypeError`), and the Mystic note test because the original wrote the span note.
- Batch 2 tests after correction: `test_gfs_tools` 31 (23 + 8 new), `test_gfs_tools_numeric` 5, `test_histrecords` 27 (17 + 10 new), `test_obsstore` 41 (19 + 22 new), `test_batch2_integration` 13: 117 tests (77 + 40 new).
- Regression (`tools/run_regression.sh`, every `tests/test_*.py` module in its own process, loopback-only network guard, `TMPDIR` inside the repository; `round2/regression/`): 53 modules, 1,062 tests, 1,056 passed, 5 failed, 0 errors, 1 skipped. Against the round 1 final regression (1,022 tests): the only per-module differences are `test_gfs_tools` 23 -> 31, `test_histrecords` 17 -> 27, `test_obsstore` 19 -> 41 (+40). The same five failures and one skip as before, with the same messages, none caused by Batch 2: `test_fetch_era5_recent` x4 (the unrelated uncommitted ERA5 edit, protected and untouched), `test_receta.test_publish_delays_cover_the_run_log` (ecmwf_ifs025 8.69 h in `model_runs/log.csv` against Receta's 8.5 h; TODO 26, settings unchanged), skip `test_stage5.S7WorkflowReplay` (needs `STAGE5_REPLAY=1`; workflow file unchanged by checksum). Batch 1 suites (`test_integrity`, `test_timeprov`, `test_sourcetables`, `test_stage4*`, `test_historical_samples`, `test_build_test_samples`) all pass.
- Protected files (`tools/protect.py`, before and after the corrections, `round2/protected_*`): 70 hashed files and a ledger of 16,286 data files; one difference, `data/ffwx/mystic.csv` (6,503 -> 6,541 rows, written 2026-12-12T08:23:17Z by an `ffwx.service` run that another Claude Code session reported as Fabian-authorised; not run or requested by this work). Batch 1 and the other protected modules, `sites/`, `.github/`, the operational collectors and both ERA5 collectors identical to `3dd70a4`; the unrelated ERA5 diff unchanged (`82866e65…`); `era5.service` inactive and disabled, no ERA5 process; `collection_only`; TODO 35 manifest `7ed0c77b…`; original review package unchanged; HEAD `3dd70a4`, no commit.

**Remaining limitations.**
- The approved GFS coverage is restated from the collection's own records (selection file, run scripts, run logs, D5); if those records were wrong, the restatement inherits it. A future GFS collection would need its coverage added by a reviewed change.
- The provenance document is the protected copy of the collector metadata as it was at registration: it does not prove that metadata was correct when the collector wrote it (E: new checksums do not prove original downloads), and a consistent rewrite of data, records and documents remains outside the Batch 1 trust boundary.
- ERA5 `manifest.csv` is still collector state (ERA5-specific work deferred); a legitimate refresh of a row now makes ERA5 verification FAILED until a person reviews it, as a replaced file already did.
- BOM coverage uses the operational check's limits, which were set for saved tables; the start of BOM's ~72 h feed and the real response structure remain unconfirmed without a live response (live check needs Fabian's approval). Mystic coverage is strict (no tolerance): a real response that misses its last bin because of upload latency will be partial; the frequency of that is unknown until live data exist.
- `as_known_at` does not re-parse bodies to re-derive each change's rows; it relies on checksums and cross-references (consistent rewriting is outside the trust boundary).

### H8. Independent review round 2 (ChatGPT): three findings G-I, CORRECTED and LOCALLY TESTED 2026-12-12; CLOSED 2026-12-13 with batch 2 after ChatGPT's independent round 4 review passed (H10); local Git checkpoint, not pushed, not deployed

*[2026-12-13: the `round3/` working folder cited below was deleted; `repro/reproduce_findings_round3.py` and `results/` survive in `evaluations/historical_integrity/batch2/independent_review_round4.zip` under `batch2_review_round4/evidence/round3/`; `round3/round2_state/` has no copy.]*
ChatGPT's re-verification of `independent_review_round2.zip` kept the round 1 corrections A-F and reproduced three further defects. Claude Code reproduced all three before editing (synthetic data only; `evaluations/historical_integrity/batch2/round3/repro/reproduce_findings_round3.py`, results `round3/results/repro_before.*`: G, H, I DEFECT PRESENT). The round 2 files were copied to `round3/round2_state/` first; they were byte-identical to the round 2 package. The round 1 and round 2 packages are unchanged. [2026-12-13: `round3/round2_state/` and the round 2 package were deleted; the round 1 package (`independent_review_batch2.zip`) is kept.]

**G. Routine re-registration replaced established ERA5 collector provenance (HIGH).** Sequence: register (ERA5 `downloaded_at` 2026-11-28T00:14:01Z), verify and retrieve; alter only `downloaded_at` in `manifest.csv` to 2020-01-01; verify FAILED and retrieval refused (round 2 behaviour); ordinary `register()` again returned RECORDED (0 files, 0 bytes) and published a new provenance document with the altered value; verify then said VERIFIED and retrieval returned the 2020 availability. Cause: each provenance document copied the LIVE collector record; the protected copy was only as old as the newest document.
- Correction (`histrecords.py`; `integrity.py` unchanged): collector provenance is established once.
  - A recorded file's collector record is taken from the FIRST protected document that lists it as recorded. Every later document carries that copy.
  - For a file not yet in any document (an interruption between integrity registration and provenance publication): each registration batch's integrity records keep the SHA-256 of the collector records the batch was checked against (in the record's note, existing Batch 1 field). The first document adopts the live record only if it still matches that digest.
  - A live record that differs, or cannot be confirmed, is NOT adopted. The document keeps the established copy (or none) and records the live value as `collector_record_conflict` evidence (`collector_conflicts` in the body). `register` returns FAILED with `collector_conflicts` and a detail saying a correction needs an explicitly authorised procedure. Verification stays FAILED and retrieval refuses the file until the collector record equals the established copy again. After that, `register` publishes a document without the conflict.
  - An unconfirmed entry establishes nothing; the registration digest stays the reference.
  - Legitimate new files are registered and served normally, also in the same run as a conflict. Unaffected files are still served.
  - No automatic correction procedure exists (none was approved): correcting established metadata needs a person.
- Equivalent paths:
  - GFS: `manifest.jsonl` is itself a recorded file, so an alteration already failed verification. Re-registration now also keeps the established `retrieved_utc`, with the conflict recorded.
  - Datasets without a collector record (BARRA-C2, Single Runs, DWO, Mystic raw) are unaffected.
  - The snapshot (`forecast.sqlite`) is recorded at each registration by the approved snapshot design. It is never served by verified retrieval, so it is not this pattern; unchanged.
- Real records: every dataset with records was checked read-only. A routine `register` under the new rule would publish nothing: each body is identical to its latest document, 0 conflicts (`round3/evidence/real_data/register_dry_comparison.txt`). No real provenance chain held differing copies.
- Tests (`test_histrecords.EstablishedCollectorProvenance`, 9):
  - unchanged metadata and idempotent registration (ERA5, GFS);
  - altered metadata followed by repeated registration (FAILED twice, one conflict document, established copy kept, live value kept as evidence, restored then clean);
  - altered timestamps are never returned and never PASS a 2026-01-02 cut-off;
  - altered metadata followed by incremental registration of a new file (new file served, altered file refused, unaffected file served);
  - legitimate new-file registration (digest kept in the integrity record);
  - an interruption between integrity registration and publication, then altered metadata (refused as unconfirmed, accepted after restoration);
  - an interrupted provenance publication, then alteration and recovery (the interrupted document is completed, then the conflict is recorded);
  - GFS altered manifest followed by registration;
  - records without a registration digest are not trusted automatically.

**H. GRIB2-only GFS verification reported as full collection verification.** `verify_dataset(root, netcdf=False, expected=exp)` on a complete synthetic cycle without NetCDF returned `full_collection_verified=True` with `netcdf_files_checked=0`; the command line exited 0 for `--no-netcdf`.
- Correction (`gfsref.py`, `verify_gfs_reference.py`; verification methodology unchanged):
  - `full_collection_verified` needs full scope, no finding and no skipped required check.
  - New report fields: `checks_skipped` (`checksums`, `NetCDF`) and `verification_level` (`full`, `full without NetCDF`, `partial selection without checksums and NetCDF`, ...).
  - The command line prints the level. The result names every limit, e.g. `PASS (NetCDF NOT verified; full collection NOT verified)`, and exits 3 for `--no-netcdf`, `--no-hash` or `--cycle`.
  - GRIB2-only verification remains available.
- Real collection (read only): full run exit 0, PASS, 144 cycles, 144 NetCDF checked (71 s, 146 MB). `--no-netcdf` exits 3 with "NetCDF NOT verified; full collection NOT verified". `--cycle 20261123/12 --no-netcdf` exits 3.
- Tests (`test_gfs_tools.VerificationScope`, 5): complete successful verification; GRIB2-only verification (with and without a NetCDF on disk, report, text and exit code); missing NetCDF files (`NETCDF_MISSING`, exit 1); partial cycle selections; disabled checksum verification (alone and with `--no-netcdf`). `Coverage.test_missing_entire_cycle_fails` asserted the defect (a GRIB2-only run counted as full verification) and was corrected.

**I. Recovery rebuilt a table from evidence that fails verification.** Six BOM observations collected; the response body corrupted; `Store.verify` inconsistent; the derived table removed; `Store.recover` rebuilt the six-row table and reported only "rebuilt missing table", while `as_known_at` withheld all six rows. Cause: recovery (and the automatic recovery before every collection) checked the change records' own integrity, not the evidence behind them.
- Correction (`obsstore.py`): before recovery may change a station's table, every change record of the station must be backed by intact evidence (the round 2 `_change_support`; new `Store.unsupported_changes`). If any is not:
  - recovery and collection of that station are refused with an IntegrityError that names each affected change and its reason;
  - no request is made; no table is rebuilt, replaced, quarantined or extended; all evidence and the existing table are kept;
  - other stations are unaffected; the command line reports a store problem for that station (exit 4) and continues with the others.
  - Restoring the evidence (e.g. from a backup, by a person) makes recovery work again.
  - `_replay_latest` already read the attempt body through the integrity check; `as_known_at`, `receipts` and `verify` keep their round 2 behaviour.
- Tests (`test_obsstore.RecoveryWithCompromisedEvidence`, 8):
  - corrupted and missing response bodies with a missing table (nothing rebuilt, nothing changed);
  - a damaged attempt record;
  - an existing table kept, also when it was changed outside the store (not quarantined while the evidence is damaged);
  - an interrupted table replacement whose evidence is damaged (not completed; intact rows still served by `as_known_at`);
  - subsequent collection after detected corruption (refused before any request, store unchanged, another station collects);
  - successful recovery when all evidence is intact;
  - recovery after the evidence is restored;
  - unaffected stations and the command line (`--recover-only` and `--live`: the damaged station exit 4, the other stations recovered or collected).

**Decisions under the delegation:**
1. Established collector provenance is the first protected copy. A later different value is kept as evidence, never adopted. A correction needs a separately approved procedure.
2. The registration batch's collector digest lives in the existing integrity record note, so `integrity.py` is unchanged.
3. Records without such a digest and without a document are not trusted automatically. None exist in the real records.
4. A station with damaged evidence is blocked for recovery and collection until a person acts. This is the simplest safe handling; a long block loses new provider data beyond the feed's retention (BOM ~72 h, Mystic 24 h requested).

**Reconciliation of `data/ffwx/mystic.csv`** (`round3/mystic_csv_reconciliation.txt`): the only protected-file difference since the Batch 2 baseline comes from the separate station collection, not from Batch 2.
- The journal shows the 12:03 AEST timer run (6,503 rows, the state in the baseline and round 1 and round 2 "before" snapshots).
- It also shows an 18:23:15-18:23:17 AEST run that the timer did not trigger: the manual run another session announced as authorised (6,541 rows, 38 new).
- File time, size and row count match that run exactly. The writer `fetch_ffwx.py` is unchanged, and Batch 2 never writes the file (`mystic_live` is NOT_BASELINED). Not undone.

**Results (2026-12-12, laptop).**
- Reproduction after the corrections: G, H, I DEFECT ABSENT (`round3/results/repro_after.*`). The round 1 reproduction (A-F) on the current code: all six still absent (`round3/results/repro_round1_findings_A-F_after_round3.*`).
- The round 3 test files against the ROUND 2 code (`round3/evidence/new_tests_vs_round2/`): 19 of the 22 new tests fail there (G 8 of 9, H 4 of 5, I 7 of 8). The 3 others guard behaviour that was already correct: idempotent registration, `NETCDF_MISSING` when NetCDF checking is on, recovery with intact evidence. The adapted coverage test also fails there.
- Batch 2 tests after correction: `test_gfs_tools` 36 (31 + 5), `test_histrecords` 36 (27 + 9), `test_obsstore` 49 (41 + 8), `test_batch2_integration` 13, `test_gfs_tools_numeric` 5.
- Real data (read only): `historical_integrity_records.py verify --level full`: exit 0, the same eleven results as round 2, 0 problems, 0 files without a provenance entry, metadata unchanged (13,001,572 bytes), 68 s, 79 MB.
- Regression (`tools/run_regression.sh`, every module in its own process, loopback-only network guard; `round3/regression/`): 53 modules, 1,084 tests, 1,078 passed, 5 failed, 0 errors, 1 skipped. Against round 2 (1,062): the only per-module differences are `test_gfs_tools` 31 -> 36, `test_histrecords` 27 -> 36, `test_obsstore` 41 -> 49 (+22). The same five failures and one skip with the same messages, none from Batch 2: `test_fetch_era5_recent` x4 (the unrelated ERA5 edit), `test_receta` publish delay (8.69 h against 8.5 h, TODO 26), skip `test_stage5.S7WorkflowReplay` (`STAGE5_REPLAY=1`). Final check after the last docstring edits (`round3/final_check/`): Batch 2 suites (including `test_gfs_tools_numeric` 5 with the collection's ecCodes interpreter) and Batch 1 suites (`test_integrity` 87, `test_timeprov` 31, `test_sourcetables` 42, `test_stage4` 31, `test_historical_samples` 55, `test_build_test_samples` 40) all pass.
- Protected files (`round3/protected_*`): 0 differences between the snapshots before and after round 3 (70 hashed files, 16,286-file data ledger, Git, `era5.service`); Batch 1 and protected modules, `sites/`, `.github/`, operational and ERA5 collectors identical to `3dd70a4`; ERA5 diff `82866e65…`; `era5.service` inactive and disabled, no ERA5 process; `collection_only`; TODO 35 manifest `7ed0c77b…`; both earlier packages unchanged; `data/integrity` 13,001,572 bytes (no write); HEAD `3dd70a4`, no commit. `data/ffwx/mystic.csv` is still the 18:23 AEST state (reconciled above).

**Remaining limitations (in addition to H7).**
- The established copy proves only what the collector recorded when the file was first registered. The real ERA5 and GFS copies were established on 2026-12-12 from the collector files as they were then.
- Consistent rewriting of the integrity records, the provenance documents and the collector file together remains outside the Batch 1 trust boundary.
- No correction procedure for established collector metadata exists. A legitimate refresh (e.g. a final ERA5 month replacing a preliminary one) keeps the dataset FAILED until a person acts. This was already true for replaced files.
- A station blocked by damaged evidence collects nothing until a person restores or reviews the evidence.
- The support check reads every change's response body at each recovery or collection. The cost grows with the store; it is not measured at scale.

### H9. Independent review round 3 (ChatGPT): finding J, CORRECTED and LOCALLY TESTED 2026-12-13; CLOSED 2026-12-13 with batch 2 after ChatGPT's independent round 4 review passed (H10); local Git checkpoint, not pushed, not deployed

*[2026-12-13: the `round4/` working folder cited below was deleted; `repro/reproduce_finding_j.py` and `results/` survive in `evaluations/historical_integrity/batch2/independent_review_round4.zip` under `batch2_review_round4/evidence/round4/`; of `round4/round3_state/` only `round3_state/SHA256SUMS_round3_state.txt` survives there.]*
ChatGPT's review of `independent_review_round3.zip` confirmed that G, H and I are corrected and found one remaining recovery edge case. Claude Code reproduced it before editing (synthetic data only; `evaluations/historical_integrity/batch2/round4/repro/reproduce_finding_j.py`, results `round4/results/repro_J_before.*`: DEFECT PRESENT). The round 3 `histrecords.py` and `test_histrecords.py` were copied to `round4/round3_state/` first; every Batch 2 file in the working tree was byte-identical to the round 3 package (94 files compared) and the protected state was the round 3 "after" state. The earlier packages are unchanged.

**J. Unconfirmed absence of collector metadata was treated as confirmed absence (HIGH).** Sequence: register a synthetic ERA5 file; interrupt after integrity registration and before provenance publication; remove the file's row from the collector manifest; resume registration; restore the exact original manifest; register again.
- Round 3 behaviour (reproduced with each file in its own registration batch, the review's case): the resumed `register` returned RECORDED and published an entry with no collector record and no conflict marker. After the exact manifest was restored, the next `register` returned FAILED (`collector_conflicts`) because the published absence was now "established" and the live row differed from it. Retrieval stayed refused ("the collector record differs from its copy") and verification FAILED. With both files in one batch the first resume was already FAILED (the sibling's live record differed) and the restored state failed the same way.
- Cause: `build_provenance` took `keep = None` for a file not confirmed by the registration digest, and recorded a conflict only `if live != keep`. A missing live record (`live is None`) therefore equalled `keep` and produced no marker, so nothing told a later reader (or `_established_collector`) that the absence had never been confirmed. The next document then treated that entry as an established absence.
- Correction (`histrecords.py` only; `integrity.py`, `timeprov.py` unchanged):
  - New `_confirmed_files(recs, crec)` is the one place that decides confirmation: the digest kept in the integrity records at registration covers `crec.get(rel)` of every file of the batch, absent records included (the digest already hashed `None` for them). A file is confirmed only while its batch still reads exactly as registered.
  - `build_provenance`: a file that is neither established in an earlier document nor confirmed is `unconfirmed`, whether its live record is missing or different. Its entry carries no collector copy and always carries `collector_record_conflict` (`live_collector_record: null` for a missing record, with a detail that says the absence is not confirmed); `collector_conflicts` lists it. `_established_collector` already ignores such entries, so nothing is established.
  - `register`: FAILED with `collector_conflicts` (detail extended: "differs ... or cannot be confirmed"; still "explicitly authorised" for any other correction). Re-running changes nothing (no new document).
  - `verify`: an entry with a conflict marker and no copy is a problem (FAILED) while the batch is not confirmed. Once the exact registered metadata is back it is INCOMPLETE ("run register to publish it", counted in `without_provenance_entry`), never VERIFIED on the strength of the old document.
  - `read_verified`: refuses such an entry whatever the live collector file says now (`unconfirmed_entry`).
  - Recovery: when the exact metadata the registration digest covers is restored, the next `register` confirms the batch, adopts the live record, publishes a document without the conflict, verification is VERIFIED and retrieval serves the file (ERA5 availability `estimated` per timeprov, unchanged).
  - Legitimate confirmed absence is kept: a file with no collector record by design (a GFS NetCDF) is confirmed by the digest that hashed `None` for it at registration; its entry has no marker and `register` stays idempotent.
  - Altered metadata is still rejected (an altered row for an unconfirmed file is kept as evidence, never adopted; an established copy is never replaced, finding G). Established files are unaffected by a sibling batch.
- Behaviour that follows from the existing design and is now explicit: confirmation is per registration batch. A missing or changed row (or a missing manifest) makes every file of its batch unconfirmed, including files with a legitimate absence in that batch, until the batch reads as registered again. Files registered with no digest (before finding G) and without a document stay unconfirmed; none exist in the real records.
- Real records (read only): `round4/evidence/real_data/register_dry_comparison.txt`: for every dataset with records, the body the corrected code would publish is identical to the latest document, 0 conflicts (a routine `register` would publish nothing). `historical_integrity_records.py verify --level full`: exit 0, the same eleven results as round 3, metadata unchanged (13,001,572 bytes), 54 s. No real record was written.
- Tests (`test_histrecords.UnconfirmedCollectorAbsence`, 14; `test_histrecords` 36 -> 50):
  - missing collector row after an interrupted registration (FAILED, no copy adopted, marker with `live_collector_record: null`, verification FAILED, retrieval refused, repeats change nothing, another batch unaffected);
  - exact restoration of the original metadata recovers (INCOMPLETE until `register`, then RECORDED, VERIFIED, served, idempotent);
  - restoration in two steps, and removal again after establishment (conflict against the established copy);
  - missing collector manifest (ERA5 and GFS), restored;
  - manifest removed after the first document (conflict against the established copy, finding G);
  - several files in one batch (both unconfirmed together; restored together); a new file's batch does not disturb established files;
  - altered metadata still rejected, the exact original still recovers; restoring one removed row while its sibling is altered does not confirm the batch;
  - records without a registration digest and without a collector row;
  - legitimate confirmed absence (GFS NetCDF; stable also after an interrupted first document); datasets without a collector are unaffected.

**Results (2026-12-13, laptop).**
- Reproduction (`round4/results/`): J DEFECT PRESENT on the round 3 code (single-file batches: step 4 RECORDED, step 6 FAILED and refused; shared batch: step 6 FAILED and refused), DEFECT ABSENT on the corrected code in both configurations. G, H, I (`reproduce_findings_round3.py`) and A-F (`reproduce_findings.py`) are still absent on the corrected code.
- The round 4 `test_histrecords.py` against the ROUND 3 `histrecords.py` (`round4/evidence/new_tests_vs_round3/`): 9 of the 14 new tests fail there (8 failures, 1 error). The other 5 guard behaviour that was already correct (legitimate absence, datasets without a collector, manifest removed after establishment, sibling-altered restoration, interrupted GFS document). All 36 older tests pass on both.
- Regression (`tools/run_regression.sh`, every module in its own process, loopback-only network guard; `round4/regression/`): 53 modules, 1,098 tests, 1,092 passed, 5 failed, 0 errors, 1 skipped. Against round 3 (1,084): the only per-module difference is `test_histrecords` 36 -> 50 (+14). The same five failures and one skip with the same messages, none from Batch 2: `test_fetch_era5_recent` x4 (the unrelated ERA5 edit), `test_receta` publish delay (TODO 26), skip `test_stage5.S7WorkflowReplay`. The expensive real-data numerical comparisons (the 144-cycle GFS run, the ecCodes numeric suite) were not repeated: `histrecords.py` is not used by them.
- Protected files (`round4/protected_*`): the ledger (70 hashed files, 16,286 data files, Git HEAD `3dd70a4`, `era5.service` inactive and disabled, no ERA5 process) shows one difference: `design/pilot_logbook.md` and `design/pilot_logbook_architecture.md` appear as modified in `git status`. They were edited at 09:44 on 2026-12-13 by another session working on the logbook design (not by this task; not touched, not reverted); `CLAUDE.md` was edited by the same session at 09:45 in unrelated lines. Everything else is identical: Batch 1 and protected modules, `sites/`, `.github/`, the operational and ERA5 collectors identical to `3dd70a4`; ERA5 diff `82866e65...`; `collection_only`; TODO 35 manifest `7ed0c77b...`; the three earlier packages unchanged; `data/integrity` 13,001,572 bytes (no write); `data/ffwx/mystic.csv` still the 18:23 AEST 2026-12-12 state; no commit, push, stash or staged change.

**Remaining limitations (in addition to H7 and H8).**
- Confirmation is per registration batch, so one changed or missing collector row holds back every file of its batch until the collector file reads as registered again. Recovery by restoring the exact original metadata needs a person; no automatic correction exists.
- What the registration digest confirms is the collector metadata as it read when the file was registered; it does not prove the original download. A consistent rewrite of the integrity records, the provenance documents and the collector file together remains outside the Batch 1 trust boundary.

### H10. Independent review round 4 (ChatGPT): PASSED; batch 2 (TODO 45-48) CLOSED 2026-12-13; local Git checkpoint, NOT pushed, NOT deployed
ChatGPT's round 4 review of `evaluations/historical_integrity/batch2/independent_review_round4.zip` passed. Fabian's delegated development authority covers the formal closure (the closure request of 2026-12-13). No further corrective development was required. Batch 2 acceptance establishes **engineering integrity within the tested scope**. It does not establish scientific validity, correctness of the original provider downloads, or operational readiness.

**Accepted evidence (as reported by the independent review).**
- Package SHA-256 `6dd24459135ec80f0523242897654dd407aebef1724421f89eac95ea9b4066da`; 497 of 497 internal checksums verified.
- Source, test, configuration and observation files compared with round 3: only `histrecords.py` and `test_histrecords.py` differ. Claude Code's own check (2026-12-13, before the closure commit): the 114 package files present in the working tree are byte-identical to the accepted package; no implementation file changed after the package was built.
- The 14 defect J regression tests passed under the review's adapted byte fixtures, exercising the actual provenance and integrity code. Against round 3 they reproduced 8 failures and 1 error, the same result as Claude Code's run.
- Individual-file and shared-batch recovery reproductions passed. Findings A-I remain resolved in the applicable independent checks.
- Regression logs (Claude Code, laptop, `round4/regression/`): 53 modules, 1,098 tests, 1,092 passed, 5 known failures, 0 errors, 1 known skip. The failures and skip are outside Batch 2 (`test_fetch_era5_recent` x4, the unrelated ERA5 edit; `test_receta` publish delay, TODO 26; `test_stage5` workflow replay, skipped unless `STAGE5_REPLAY=1`).
- Tests added since the pre-Batch 2 baseline: 153 passing (`test_gfs_tools` 36, `test_gfs_tools_numeric` 5, `test_histrecords` 50, `test_obsstore` 49, `test_batch2_integration` 13), no new reported regression failures.
- The original TODO 35 sample manifest checksum is unchanged (`7ed0c77b7e564c5f9f3671b4fad5273798d2379870e3895ad6cf61996a8cbd58`).
- Protected-state snapshots: 70 protected-file hashes and the 16,286-entry original-data ledger agree in the review's snapshots. In Claude Code's working tree the only difference is `design/pilot_logbook.md` and `design/pilot_logbook_architecture.md` (plus logbook hunks in shared documents), edited on 2026-12-13 by another session. They are not part of Batch 2, were not touched, and are excluded from the closure commit.

**Limitations (retained as documented).**
- The review environment lacks NetCDF4 and ecCodes. The independent provenance tests used adapted byte fixtures rather than real NetCDF files.
- The full observation regression rerun did not finish within the review environment's execution window.
- The complete scientific-format tests, the full laptop regression and the real-data verification are supported by Claude Code's local evidence and were NOT independently reproduced in their entirety. The 144-cycle GFS run and the ecCodes numeric suite were not repeated for round 4 (the correction does not touch them).
- Confirmation is per registration batch (H9). Restoring a changed or missing collector record needs a person; no automatic correction exists.
- The integrity checks protect against later change only. They do not prove the original provider downloads.

**Closure.** TODO 45-48 are ticked; MILESTONES M3 steps 28-31 are ticked; the Batch 2 sections of CLAUDE.md, SPEC.md (§1.9), PLANS.md, DECISIONS.md and this document are updated. The closure commit is the local Git checkpoint that carries this record (its SHA is in `git log`, subject "Close historical integrity batch 2 (TODO 45-48) after independent review round 4"). It is NOT pushed and NOT deployed. `operating_mode` stays `collection_only`; the ERA5 collectors and `era5.service` are untouched (inactive and disabled); the operational collectors, the workflow and the time gate are unchanged. Logbook changes in shared documents are not part of this checkpoint and were left in the working tree.


## I. Operational daylight-saving correction (TODO 37, M4 Batch B; IMPLEMENTED and LOCALLY TESTED 2026-12-13; independent review passed and CLOSED 2026-12-13; local commits pushed to `m4-sync` only; NOT deployed; forecasting stays suspended)

**Problem (finding 2 of A, unchanged).** Open-Meteo labels a whole response with the ONE UTC offset in force at request time (`utc_offset_seconds`), also for hours after a clock change. All 686 archived point entries carry 39600 (checked again 2026-12-13), so no archived data is wrongly timed. The Stage 4 source-table reader already converts with the fixed offset. Four operational readers and the daily job still treated the strings as civil time: `update_corrections.py`, `weighting_review.py`, `calibrate_valley_wind.py` (each put the local zone on the string, one hour wrong after a change, and an hour absent at the start of daylight time would have been invented) and `daily_forecast.py` (window and day selection by string; hours after a change one hour off).

**Correction (the simplest reliable one).** One function, `receta.labelled_hours_to_utc(stamps, offset_seconds, tz)`: UTC = label − `utc_offset_seconds`, accepted only when the offset is an integer that the zone really uses in that year, the strings are consecutive whole hours with no offset of their own, and nothing is unparsable; otherwise `receta.TimeLabelError` (a `ValueError`). Nothing is guessed: no civil-time rules are applied to a label. `receta.local_strings` shows UTC hours on the real local clock and `receta.response_hours` gives both. `archivesrc.fixed_offset_hours_to_utc` (Stage 4, unchanged behaviour and messages) now delegates to it, so there is one implementation and `archivesrc.allowed_offsets` is gone (Receta is stdlib-only, so the GitHub daily job can use it).
- `update_corrections.load_archive(arch_dir, tzname)` adds `hours_utc` (per point) to each file; the local hour and date come from that UTC instant and the observation lookup key is the UTC hour itself. A file whose labels cannot be read is left out and printed (`archive file left out (<file>): <reason>`); nothing in the file is changed. `weighting_review.collect` reads through the same function; `calibrate_valley_wind.run` works on a copy of each file's `hourly` whose `time` is the real local clock, so `forecast_thermal` and `forecast_rain_mm` select the right hours.
- `daily_forecast.py`: the archive file is written from the response exactly as received (labels and `utc_offset_seconds` untouched; compatible with every reader); then `hourly.time` of every point is replaced by `LOCAL_TIMES` for everything that scores, so `t[:10]` and `t[11:16]` are the real local date and clock. A model whose UTC offset label or hourly time labels (every point: same dates, hours and length) differ from the first model's is dropped for that update and reported (printed, listed as failed; models are merged by hour position, which needs identical labels, and equal offsets alone do not prove it: independent review finding of 2026-12-13, corrected the same day); points that disagree, or labels that cannot be read, stop the job (`sys.exit`). The `fronts` field of the archive file now holds fronts timed on the real local clock (information only; nothing reads it). After the end of daylight saving the repeated local hour (02:00-02:59) appears twice in `LOCAL_TIMES`; it is at night, outside the flying window, and the UTC hour (not the string) is the key wherever hours are matched to observations.
- **Not changed:** the original archive files and every historical value; the archive format; `timegate.py` and `receta.cutoff_day_ahead` (the gate cut-off is fixed in UTC, 08:45 UTC on day D−N); the daily.yml cron (UTC); `collect_forecasts.py` and the Stage 1-5 archive (`rawarchive.coverage_interval` already works in UTC and handles 167/169-hour days); scoring rules, thresholds and methodology; Creo (paused). Existing archive files that cannot be read (none today) are left out and reported, never repaired.

**Tests (all written first, then shown to fail on the previous code where it can be shown).**
- `tests/test_receta.py::TestLabelledHours` (4): the 2027-04-04 change (request in daylight time, +11) and the 2027-10-03 change (request in standard time, +10) on a 168-hour response (distinct UTC hours, the repeated hour kept, the missing hour not invented, a label one hour off the real clock after the change); normal days unchanged; missing, wrong-type, implausible offsets, skipped, repeated and backward hours, unparsable strings and strings carrying their own offset are refused.
- `tests/test_corrections.py::DaylightSavingArchive` (5), `tests/test_weighting_review.py::DaylightSavingArchive` (3), `tests/test_calibrate_valley_wind.py::DaylightSavingArchive` (4): both transitions with forecast and observation both equal to 10 + the UTC hour (a one-hour error shows as a bias or a wrong pair), a normal summer and winter day, and a file without `utc_offset_seconds` left out and reported. Run against the previous scripts, 3 of the 5 correction tests, 2 of the 3 weighting-review tests and 3 of the 4 valley-wind tests fail (both transitions and the unreadable-label report); the normal-day tests pass on both.
- `tests/test_daily_forecast.py::DaylightSaving` (7, blocks lifted out of the script): both changes, the window selection after a change (the label is one hour ahead of the real clock), normal day unchanged, refusal of unreadable or inconsistent labels (offset, hours, points), a model with another offset dropped, models with the SAME offset but another start day, shifted hour, shorter or longer series (or fewer points) dropped and reported while identical models are all kept, and the order archive-then-compare-then-merge-then-swap-then-scoring.
- Existing fixtures (`test_corrections`, `test_calibrate_valley_wind`, `test_rules_config` valley-wind calibration) gained the `utc_offset_seconds` that every real archive file carries (June-July 2026 fixture: 36000, as the zone had).

**Evidence on the real archive (2026-12-13, read only).** The previous and the new `update_corrections`, `weighting_review.collect` and `calibrate_valley_wind.run` were run on the 98 original files and the saved BOM observations: all three results are identical (same state JSON, same 766 kB pairs structure, same calibration), so normal operation is unchanged. An offline end-to-end run of the whole `daily_forecast.py` with a fake Open-Meteo (no network; output to a temporary folder; real archived values with relabelled times) gave identical scores for a December response with the previous and the new script, and, for responses labelled across 2027-04-04 (+11) and 2027-10-03 (+10), archived labels kept as received and scores that differ from the previous script (its window was one hour off after the change), with a repeated 02:00 after the first and no 02:00 after the second.

**Regression (2026-12-13).** Every test file run separately: all pass except the known `test_fetch_era5_recent` (4, TODO 24) and `test_receta` publish delay (1, TODO 26). Three guards that compare protected files with HEAD (`test_rawarchive` 13, `test_stage3` C19, `test_stage4` C12) failed only while `daily_forecast.py` and `receta.py` were uncommitted and pass on the commit; one more fixture without `utc_offset_seconds` (`test_rules_config` valley-wind calibration) was corrected. Protected files (workflow, `sites/bright.yaml`, `timegate.py`, collectors, Stage 1-5 modules, ERA5 scripts and service, test-sample manifest) and the daily-job folders are unchanged. Per-file results and the review package: `evaluations/todo37/` (Git-ignored).

**Limitations.** (1) The correction relies on Open-Meteo's documented labelling (one request-time offset) and on the 686 archived entries; no live request was made (live collection is not authorised for this work), so the first real crossing is 2027-03-29 to 2027-04-04: check the first archive file labelled +11 whose hours run past the change. (2) A 168-hour response labelled +11 and crossing the end of daylight time covers one real hour less at its end (the last local day lacks 23:00; a response crossing the start of daylight time covers one hour more); the flying window is complete. (3) Separate TODO 25/26/38/39 matters (receipt-based gating, reported versus confirmed issue time, merge by array position beyond the offset check) are not touched. (4) Not deployed: nothing runs this on GitHub until Batch E.
**Closure (2026-12-13).** Two independent review packages passed: the first (commit `4ee1651`, `evaluations/todo37/independent_review_todo37.zip`, SHA-256 `3559bb6b3d999a35cb6a2023879a01a86528b3afbd2ca92ba458d4d9b373dba8`) found one defect, equal UTC offsets were not enough to merge models; the correction and its review package (commit `c4302b2`, `evaluations/todo37b/independent_review_todo37_fix.zip`, SHA-256 `9ff0a0930e8e55569ae7d5343a6487bdc2f5c519adcfabfdceeeaf2c1d039f5e`) passed. Both packages and their evidence are kept (Git-ignored). TODO 37 is ticked and MILESTONES Batch B is ticked. **Retained limitations:** (1) the premise (one request-time offset per response) rests on Open-Meteo's documentation and the 686 archived entries; no live request was made, so the first real crossing (2027-03-29 to 2027-04-04) is a post-deployment check of the first archive file labelled +11 that runs past the change; (2) an unreadable archive file is left out and printed, the workflow step does not fail (none exists today); (3) the `fronts` field of new archive files is timed on the real local clock while `hourly.time` keeps Open-Meteo's labels; (4) after the end of daylight time the working local strings repeat 02:00-02:59 (night; hours are matched by UTC); (5) the first model is the reference when models are compared, so a mismatch excludes the others; (6) the three Stage 3-5 guard tests compare protected files with HEAD and pass only on a committed tree; (7) nothing is deployed (item 40) and no live run was made. Next: Batch C (items 25, 26, 38, 39).

## J. M4 Batch C: provider decision, receipt-based gating, run labels, release schedule, benchmark sensitivity (TODO 25, 26, 38, 39; IMPLEMENTED and LOCALLY TESTED 2026-12-14; review corrections 1-6 applied locally 2026-12-14 (J7), accepted by Fabian 2026-12-14; NOT deployed; no TODO closed)

**Basis.**
- Five decisions approved 2026-12-14 (DECISIONS 2026-12-14).
- Evidence: `evaluations/m4_batch_c/REPORT_v2.md` and the two independently reviewed research packages.
- Implementation commit `7fbe844` (local, not pushed).
- Evidence package: `evaluations/m4_batch_c/implementation/` (Git-ignored): pre-registered protocol and its amendment, tools, logs, results, provenance.

### J1. Weather sources (decision 1; TODO 25)
- No code change.
- The existing providers are retained.
- BARRA-C2 is retained, and NOAA GFS is a complementary historical candidate (REPORT_v2 §3).
- No download and no source change. Provider validation stays open.

### J2. Arrival times and receipt-based gating (decision 3; TODO 38)
**Three kinds of time evidence, kept apart:**
- **Exact receipt:** `response_complete_utc`, recorded by Stage 1-3 collections.
- **Bounded receipt (historical merged files):** the request start (`fetched_utc`) is a certain lower bound. A Git commit time can give an ESTIMATED upper bound (commit + 1 s), but only after validation (`release.git_receipt_bounds` + `validate_bound`):
  - the first adding commit is a `daily-bot` "Daily update" commit;
  - its committer time is not earlier than its parent's;
  - it is not before the file's request start;
  - it is within `receta.JOB_TIMEOUT_MIN` (150, = `daily.yml`) of the request start.
  Otherwise the receipt is unknown.
- **Unknown:** everything else stays unknown; nothing is inferred from publication or from Git alone.

**Where this is implemented:**
- Time gate: kind `receipt`; `timeprov.derive_availability(request_start=, receipt_not_after=)`.
- Selection (`release.eligibility` / `select`) checks, in order:
  1. full coverage (corrected 2026-12-14, J7): every registered point, every required variable of the model and every flying-window hour holds a finite number (before: every window hour present and wind at the launch in `min_hours_scored` hours);
  2. the request started before the window;
  3. receipt by the cut-off: strict (operational) mode accepts recorded receipts only; benchmark mode also accepts a validated bound and marks the result as resting on an estimate;
  4. a day-ahead cut-off at or before 21:00 local on D−1 (corrected, J7; before: strictly before day D; otherwise ValueError), and no same-day receipt.

**Archive evidence of the first implementation** (origin/main `5be7fd9` snapshot, 105 files; `results/archive_receipt_check.json`; the corrected figures are in J7):
- Git bounds: 93 validated as estimated; 12 refused. The refusals: 9 commits before the request start, 4 not by `daily-bot`, 4 without a "Daily update" subject; a file can have several reasons. Estimated spans are 0 to 5.03 min, median 0.02 min.
- Coverage rejections reproduce REPORT_v2 §6.2 exactly: 4,314 without window coverage, 129 requested after the window began.
- At the 21:00 headline cut-off: strict mode selects nothing (no historical receipt is recorded). Benchmark mode selects all 60 model-days, every one resting on an estimate. Same picture at 08:45 UTC.
- **No leak:** no selected collection was requested or (bound) received after its cut-off or on the target day.
- The 2026-12-06 live Stage 1 collection (exact receipts at 10:50 UTC = 21:50 local) is correctly rejected for 2026-12-07 at 21:00 (`received_after_cutoff`).

**Consumers checked (archive readers):**
- `update_corrections.py` and `calibrate_valley_wind.py` read only the last file fetched on local day D−1.
- `weighting_review.py` runs only with lead ≥ 1.
- No same-day input; their code is unchanged.

### J3. Run labels and metadata (decision 4; TODO 39)
- Labels (`model_runs`) are kept; identity is always "unconfirmed".
- Per-hour SHA-256 fingerprints of the comparable values (point|variable=value, canonical floats) detect data changes. "Unchanged" needs at least 24 shared hours, all identical.
- `label_relation` classifies each label/data pair. A data change is never taken as proof of a run.
- The first implementation also had `excludes_run` ("data unchanged since before run X began cannot be run X"). The review found the claim unsupported; it was removed (J7, correction 5). `unchanged_since` remains only as a lower bound on how long the values have been unchanged (staleness), with no run statement.
- On the archive the label-versus-data counts reproduce REPORT_v2 C2 exactly:

| model | same label, same data | new label, new data | data changed, label not | new label, same data |
|---|---|---|---|---|
| ECMWF | 39 | 48 | 0 | 0 |
| GFS | 35 | 49 | 4 | 0 |
| ICON | 36 | 47 | 5 | 0 |

- Stage 1 edge cases:
  - `metadata_stale`: the last matching log row is older than 6 h at the collection's first clock reading.
  - `metadata_age_unknown`: a record exists but no log row matches.
  - Both are labels only and are also passed in by Stage 3.
  - Re-evaluated, the 2026-12-06 live collection would carry `metadata_stale` for all three models (metadata of 2026-11-25).
  - Exception attempts keep 100 characters of text.
  - The observed inclusive `end_hour` and GMT label are documented here and in A5. `rawarchive.END_NOTE` (stored in every record's coverage block) keeps its original wording: a first version that reworded it broke the compatibility test `test_stage3` C18 (replaying the 2026-12-06 live archive must give an identical coverage block) and was reverted before the final regression.
  - The empty-string case was already closed in Stage 4.

### J4. Release schedule (decision 5; TODO 26)
- Releases at 06:00 (morning forecast, day D), 09:00 (refresh, D), 18:00 (next-day forecast, D+1) and 21:00 (refresh, D+1), Victorian local time. The headline benchmark cut-off is 21:00 on D−1.
- The UTC instants come from the zone rules. Both 2026-10-04 and 2027-04-04 are tested; a local time that is skipped or repeated raises.
- `release_inputs` gives each model one status:
  - `new`;
  - `unknown` (added by correction 4, J7: no previous release state, or the target day's hours cannot be compared; never treated as new);
  - `unchanged` (identical fingerprints to the previous release's data);
  - `stale` (unchanged for over 24 h; a label only; still used);
  - `incomplete` (eligible data lack coverage);
  - `unavailable` (nothing eligible).
- A refresh publishes only when some model is `new`. A new label on identical data is `unchanged` (`new_label_same_data`) and does not publish.
- Replay on the archive (benchmark mode): 18:00 published on all 19 days. 09:00 refreshes published 12 of 19, 21:00 refreshes 14 of 19.
- The daily job does not use any of this.

### J5. Benchmark sensitivity (decision 2; TODO 26/38)
Results, conclusions and labels are in BASELINE.md, *Availability sensitivity of the gated benchmarks*. Method: `PROTOCOL_BENCHMARKS.md` (pre-registered; amendment A1, B1 on the code of `74f3c0e`).

### J6. Retained limitations
1. **No benchmark is receipt-gated.** Single Runs data have no receipts and never will. Re-basing needs receipts from the deployed collection system (TODO 40).
2. **The provisional delays are assumptions.** They are not availability evidence. `PUBLISH_DELAY_H` and its known `test_receta` failure (ECMWF 8.69 h) are unchanged.
3. **Git bounds are estimates.** A validated bound is still only an upper bound.
4. **Identity is never confirmed.** That needs a run-specific source (TODO 25 Stage 6).
5. **Fixed settings, not fitted.** The 24 h stale and 24-hour fingerprint thresholds are chosen settings.
6. **B1 ran on old code.** The Creo walk-forward cannot run on the current code (Creo paused since v3.1 removed the XC gust rule), so its reruns use the code of `74f3c0e`.
7. **Not rerun.** The TODO 17 direction check (script missing).
8. **No live request was made.** The first real daylight-saving crossing for the schedule is after deployment.

### J7. Review corrections (2026-12-14; local commits, NOT deployed; no TODO closed)
The independent implementation review raised six defects. Each was reproduced on the pre-correction code and is fixed (evidence: `evaluations/m4_batch_c/independent_review_m4_batch_c_corrections.zip`, `results/defect_repro_before.json` / `_after.json`):
1. **Coverage.** Before: a collection was accepted with any window hour present and launch wind in 4 of 6 hours (two points and two variables were enough). Now `release.Collection.coverage` requires every registered point (`pointids.POINT_IDS`), every required variable (`rawfetch.HOURLY` minus what `coverage_register` expects the model not to return, the expectation `rawalign` uses) and every window hour, each a finite number (`rawalign`'s test). Values come from the Stage 4 readers. This is stricter than before.
2. **Leakage.** Before: `release_inputs` passed every collection, including those received after the release, to the staleness chain and the rejection counts (a collection requested earlier but received later made data look 51 h old). Now a release sees only `received(cols, release)`; `unchanged_since` takes the cut-off and ignores anything not received by it.
3. **Timestamps.** Before: `Collection` refused only a receipt or bound before the request start, `timegate` kind `receipt` checked nothing (a receipt before the request passed), and nobody checked a receipt after its own bound. Now one rule, `receta.receipt_contradictions`, decides in all three components; contradictory evidence is refused (`Collection`) or can't tell / unknown (`timegate`, `timeprov`), never a pass or block.
4. **Refresh.** Before: no previous release state, or data that could not be compared, gave `new` and published a refresh. Now freshness is compared on the target day's window hours only (every hour present on both sides); identical data → `unchanged`, a new label alone → `unchanged`, no previous state or not comparable → `unknown`; only `new` publishes. A model the previous release lacked is `new` (certain).
5. **Run identity.** `excludes_run` removed; the identity statement no longer refers to exclusions. Reported labels, `label_relation` and fingerprint changes are kept as observations.
6. **Integration and cut-off.** `release.archive_collections` reads archives through `archivesrc` (identify, `read_historical` / `read_stage`, `gate`); the earlier private reader `hist_collections` is gone. `headline_select` always uses 21:00 local on D−1, and any day-ahead cut-off after that raises.

**Evidence on existing archives** (`tools/archive_check.py`, `results/archive_check.json`; read only):
- 105 historical files (the same origin/main snapshot) read through the Stage 4 reader and gate: all 105 active, 93 Git bounds estimated, 12 unknown (as before).
- The Stage 4 reader gives the same fingerprints, request starts and bounds as the old reader for all 315 file-model pairs.
- At 21:00 local on D−1: strict mode selects nothing; benchmark mode selects 60 of 60 model-days, all resting on estimates; no leak; every cut-off is 21:00 local (all AEDT in this period).
- New rejections: 660 `missing_variable` (the 11 files of 2026-11-25 01:10-02:23 UTC, before the pressure-level variables were requested).
- Label against data unchanged: ECMWF 39/48/0/0, GFS 35/49/4/0, ICON 36/47/5/0 (REPORT_v2 C2).
- Release replay (benchmark mode): first releases are `unknown`, never `new`; no refresh without a `new` model; no data received after a release used. 09:00 refreshes 12/19, 21:00 refreshes 14/19 published.
- The live Stage 1 collection passes the Stage 4 gate against its Stage 2 evidence, has full coverage, and is rejected at 21:00 (`received_after_cutoff`, receipts 21:50 local).

**Not changed:** the benchmarks and BASELINE.md (no benchmark uses `release.py` or kind `receipt`), the daily job, `PUBLISH_DELAY_H`, scoring, safety limits, raw data.

**Remaining:** daylight-saving handling of the headline path is tested on made-up data across both 2026/2027 changes; the archive period has no clock change. The source-table schema issue (DECISIONS 2026-12-14, implementation entry, bug 3: `build_source_tables.py --verify` crashes because the local `src_forecast_archive` built 2026-12-01 lacks the Stage 4 `source_id` column) was resolved on 2026-12-14 by migrating the local table (DECISIONS 2026-12-14, last entry); the corrections do not read that table. Provider validation stays open.

## K. TODO 40 (M4 Batch E): local systemd deployment of the collection system (design approved by Fabian 2026-12-14; IMPLEMENTED and LIVE-VERIFIED on the laptop 2026-12-14; code commit `9ac66f7`; INSTALLED, NOT ENABLED; GitHub collection unchanged; no TODO ticked)

**Approved decisions (Fabian, 2026-12-14).** Laptop = development and limited live verification. GitHub collection keeps running until the server replacement is verified and **separately approved for permanent activation**. Production collectors and the automatic database builder run from the **same pinned, approved code version, isolated from the development checkout**. No duplication of the existing Mystic timer. Parallel live collection limited to what verification needs. Backup destination deferred until the server is ready. Existing historical data stay accessible and unchanged; the builder must read history and new collection correctly. Not authorised and not done: disabling GitHub collection, push, permanent activation, forecasting reactivation, historical downloads, ERA5 change, benchmarks, Creo or rules change, Pattern Hunter.

**Architecture (reuse: the Stage 3 raw archive, the TODO 47 observation store, Stage 2 monitor, source-table builder; nothing re-implemented).**

| Piece | What it is |
|---|---|
| Pinned release | `scripts/install_collector.py install <commit>`: `git archive` of the code paths only (never data) extracted once to `data/collector/releases/<commit12>/`, files read-only, byte-for-byte check against Git (`status` repeats it), `current` symlink switched atomically, own venv from the pinned `deploy/requirements-collector.txt` (same versions as the development environment; no new dependency). A release is never rebuilt in place; a changed file blocks reinstall. Rollback = install an older commit. |
| Data | One data root (this checkout now; the server's data folder later). History stays where it is (`forecast_archive/`, `observations/`, `data/...`); new collection goes to `<root>/data/local_out/{stage3/raw_archive_v3, obs_integrity, model_runs}`; the builder (`--root`) reads both. `PGFORECAST_OUT` and `ALTURA_DATA_ROOT` come from `data/collector/collector.env`. |
| Units | `altura-collect-forecasts`, `altura-collect-observations` (service + timer each: 08:45 and 20:45 UTC like the GitHub cron, `Persistent=true`) and `altura-build.service` (monitor, then `build_source_tables.py`), started by `OnSuccess=` of the collectors; detail SPEC §2.1c. |
| Mystic | No second Mystic timer was added. The existing `ffwx.timer` stays the only Mystic timer. The optional `--ffwx` drop-in (`ffwx.service.d/altura.conf`) repoints its service at the pinned release and starts the build afterwards. **Retained overlap (decision for Fabian at cutover):** the observation unit also makes one Mystic request per run (24 h window, original response kept, receipts), twice a day, because that store is what carries integrity and receipt records; `ffwx.timer`'s legacy request (once a day, up to 720 h window) is the only gap recovery beyond 24 h and feeds `data/ffwx/mystic.csv` (`src_obs_ffwx`). Requests per day on the replacement alone: 3 (as the GitHub job plus timer today); during the parallel period GitHub adds 2. |
| Observation history | The store starts empty (no adoption: that would copy `observations/` a second time). `sourcetables.build_obs_bom` unions `observations/` (history) and the store's tables (new rows, with `retrieved_at_utc` = first receipt), after `Store.verify()`; SPEC §1.4. |
| Monitoring | `assess_stage2.py` runs before every build. Production uses `data/local_out/stage2` itself: its only content before this work (1 archive, the 2026-12-06 Stage 1 validation collection) is exactly what a clean run derives from the archives, so "starts clean at deployment" holds (no development experiments in it); verified: unchanged until the first production archive. |

**Code changes (commit `9ac66f7`).** New: `scripts/install_collector.py`, `scripts/post_collection.py`, `deploy/systemd/*.in`, `deploy/requirements-collector.txt`, `tests/test_collector_deploy.py` (22). Changed: `sourcetables.py` (store rows, fingerprint, `Paths.obs_store`), `scripts/wait_for_models.py` (honours `$PGFORECAST_OUT` and `WAIT_FOR_MODELS=1`; GitHub behaviour identical, but the file is shared with the GitHub job, so it reaches GitHub only when pushed), `scripts/fetch_ffwx.py` (`$ALTURA_DATA_ROOT` for its output; unset = as before). Unchanged: `daily.yml`, `collect_forecasts.py`, `rawfetch.py`, `receta.py`, `timegate.py`, `sites/`, both ERA5 collectors (diff checksum `82866e65...` as recorded), every scoring and rules file. The guard tests of Stages 1, 3 and 4 compare protected files with `HEAD`: they failed while `wait_for_models.py` was uncommitted and pass after the commit (the new file is the new baseline).

**Live verification (laptop, 2026-12-14 ~11:10 AEDT; one run of each, every request in the approved scope).**
1. Install: release `9ac66f703091` extracted and equal to Git; venv created; five unit files written; `systemd-analyze --user verify` clean; both `OnCalendar` values normalise to 08:45/20:45 UTC; timers `disabled`; `era5.service` inactive/disabled, `ffwx.timer` untouched and enabled.
2. Observation unit (fired through its timer with a temporary `OnActiveSec=10s` drop-in, removed): 6 BOM stations (144-179 new rows each, five complete; Benalla 94884 `coverage_unknown`, 1 row: a sparse station) and Mystic complete (143 rows); exit 3 accepted as success; `OnSuccess` started the build.
3. Forecast unit (same method): `wait_for_models` recorded the three newest runs; one archive `2026-12-14T001212.707218Z_ade3c798-...json.gz` stored and verified (checksum record), collection `complete`, ECMWF, GFS and ICON weather `complete` at all 7 points; the build ran.
4. Builder: `src_forecast_archive` 349,209 -> 352,758 rows (+3,549 = 3 models x 7 points x 169 h), 99 -> 100 sources, the new source `v3:ade3c798-...` with `response_complete_utc` (receipt) 00:12:15-00:12:19Z on every row; the 349,209 earlier rows untouched. `src_obs_bom` 7,590 -> 8,308 rows: **all 7,590 history rows present with identical values**, 718 new rows, 927 collected rows, each with its receipt (`retrieved_at_utc` 00:10:37-45Z). `issue_after_valid` 0 for every table.
5. Mystic path (`ffwx.service` started by hand with the `--ffwx` drop-in, then the drop-in removed): the pinned release wrote `data/ffwx/mystic.csv` (+133 rows), `OnSuccess` ran the build, `src_obs_ffwx` 6,647 -> 6,780 rows; no earlier row missing; one earlier row (the partial newest bin of the previous run, 8.2 -> 53 readings) was replaced by the more complete copy, the existing `ffwx.merge` rule.
6. Failure drills (scratch output folder `evaluations/todo40_drill/`, dead proxy, deleted afterwards): the observation unit with all seven requests failing returned exit 1, shows in `systemctl --user --failed`, left every table unchanged and **did not** start the build; a forecast collection killed with SIGKILL mid-retry left its journal, and `collect_forecasts_stage1.py --recover-only` (and the next run's own recovery step) published it as an `incomplete`, verified archive and was idempotent; observation store recovery consistent.
7. **Historical data unchanged:** SHA-256 of every file under `forecast_archive/` (98), `observations/`, `data/ffwx/`, `data/single_runs/`, `data/barra2/`, `data/bom_dwo/`, `data/test_samples/`, the Stage 1 archive, `forecast.sqlite` and both flight databases, 13,803 lines, taken before and after: the only differences are `data/ffwx/mystic.csv` (the existing Mystic job, expected) and `data/local_out/stage2/monitoring/state.json` (the new archive's evidence). The snapshots lived in the session scratch folder and are not kept.
8. **Regression (one consolidated run, 54 test files, 1,198 tests):** 1,193 passed, 1 skipped (workflow replay), 5 failed = the known four `test_fetch_era5_recent` and one `test_receta` publication-delay failure (TODO 24, 26), none in scope; protected files (workflow, `sites/`, `receta.py`, `timegate.py`, ERA5 diff) unchanged. Targeted: `tests.test_collector_deploy`, `test_sourcetables`, `test_obsstore`, `test_stage3`, `test_stage4`, `test_rawarchive`.

**State left behind.** Release `data/collector/releases/9ac66f703091/` (+ `current`, `venv/`, `collector.env`); five unit files in `~/.config/systemd/user/` (timers disabled, nothing active); all temporary drop-ins and the drill folder removed. Production data written: one forecast archive, the observation store (7 stations), `model_runs/`, source tables updated. Nothing is scheduled by these units.

**Limitations and risks (reported, not fixed).**
1. ~~The observation unit always exits 3.~~ **Corrected 2026-12-14 (K2).** No alert exists for either unit beyond `systemctl --user --failed` and the journal. The forecast unit still treats exit 3 (stored and verified, some model's weather partial or failed; recorded by the monitor) as success.
2. Two Mystic requests paths remain (see Mystic row): a decision for Fabian at cutover (retire `ffwx.timer` only after `src_obs_ffwx` is built from the store, which is not built).
3. During the parallel period the same observations and forecasts exist twice (GitHub-committed history and the local store). `src_obs_bom` merges them by key (BOM: the store's newer value wins). **Forecast archives: corrected 2026-12-14 (K2)**: parallel captures count once in `forecast_archive()` and in `release.select`; both datasets stay in full.
4. A sleeping laptop catches up one run per timer (`Persistent`), so a forecast archive can be hours late: its receipt time says so, and the gate uses receipt times.
5. The first install needs the Python package index (venv); the server needs the same Python minor version or a venv rebuilt from the pinned list.
6. `PGFORECAST_OUT` must equal `<data root>/data/local_out` (the build refuses otherwise). A build that runs while a store is being written can find it inconsistent and fail closed (the group is marked not built until the next build).
7. The first real daylight-saving crossing (2027-03-29 to 2027-04-04) and the first real GitHub run of the changed `wait_for_models.py` remain post-deployment checks.

**Migration readiness (server).** Ready: the same `install_collector.py install <commit> --data-root <server data folder>`, unit templates with no laptop path, pinned versions, units already time-zone explicit (UTC). Steps and open items: (1) approve the code commit to pin (this one or a later one); (2) copy, never rebuild: `forecast_archive/`, `observations/`, `data/` stores listed in SPEC §1.3, `data/local_out/{stage1,stage2,stage3,obs_integrity,model_runs}`, the frozen test samples (F9.4) with `sha256sum -c` against lists taken on the laptop; keep the laptop copy until the server copy has verified twice; (3) `FFWX_CONTACT` in the server user's `~/.profile`, `loginctl enable-linger`; (4) install without `--enable`, `status`, one observation and one forecast run by hand, `build_source_tables.py --verify`; (5) parallel period and its length (to decide); (6) separate approval to enable the timers, to retire the GitHub collection, to decide the Mystic overlap, and to choose the **backup destination (deferred by decision)**; ERA5 bulk collection stays deferred until the server is operational (TODO 24). [Update 2026-12-18: step (2) is done by the full-repository migration F0–F6 (copied, checksum-verified twice, laptop copy kept; DECISIONS 2026-12-18); linger is enabled on the server; `FFWX_CONTACT` is not yet in the server user's `~/.profile`; steps (1) and (3)-(6) remain open; F8 preparation in progress.]

### K2. Two corrections before the server candidate (Fabian, 2026-12-14; code commit `3951847`; local, not enabled, nothing pushed)

**1. Incomplete observation deliveries now fail the unit.** Before: both collectors' exit 3 counted as success, so a partial delivery was invisible in `systemctl`, and Benalla (1 reading, coverage unknown) made every run exit 3. Now `collect_observations_integrity.py` ranks each station: complete 0; **coverage unknown for a station whose saved history is sparse 0** (Benalla's known one-reading-a-day feed: `obsstore.is_sparse_history`, the existing 20 h median-step rule of `check_observations.py` and `bom_coverage`, judged on the store table plus the committed `observations/<station>.csv`, never on one delivery); partial (rejected rows, gap over 3 h, stale newest reading, missing Mystic bin) or coverage unknown without that expectation **3**, printed as `OBSERVATIONS INCOMPLETE <source> <station>: <reasons>`; failed or malformed 1; store problem 4. `SuccessExitStatus=3` is removed from `altura-collect-observations.service`, so any non-zero exit is a failed unit in `systemctl --user --failed` and the journal, and the build is not started. Reused: the store's own classification and coverage record (the attempt record already held the reasons), the sparse rule, systemd. A station that failed still never stops the others. Not changed: the forecast unit (exit 3 stays a success; its partial weather is recorded and monitored).

**2. Parallel GitHub and local collections count once.** Finding on the real data (read-only): the GitHub file `2026-12-14T0007Z` and the local archive of 00:12Z carry **identical numbers** for GFS on every shared cell; ECMWF and ICON also, once the variables only the merged file lists as nulls are ignored (a plain fingerprint compare called them "changed" because of those null keys). So a second capture is the same data counted twice, not new information. Rule (one definition in `release.parallel_twin`, mirrored in SQL in the gated loader `sourcetables.forecast_archive`; constants in Receta: `PARALLEL_WINDOW_H` = 3, the existing `FINGERPRINT_MIN_COMMON_HOURS` = 24): a model's data without a confirmed receipt is a twin of an active source's data with one when requested within 3 h of it and identical on every cell where both hold a number; the confirmed copy (exact receipt, integrity record) is the one used. Anything else stays separate: different values (another forecast), fewer than 24 shared hours, another model, a blocked confirmed source, two confirmed collections (never merged), a lone GitHub file (selected exactly as before). `forecast_archive()` gains `parallel="exclude"` (default) or `"all"` and always the column `parallel_twin_of`; `release.select` drops twins before eligibility and counts them as `parallel_duplicate`. **Both original datasets and their provenance are preserved:** nothing is deleted or rewritten in the table, the GitHub files or the local archives; the GitHub copy keeps its `NULL` receipt and its Git-bound evidence and is visible with `parallel="all"`. Effect on today's table: one source, `hist:2026-12-06T0845Z` (ECMWF, GFS), twin of the Stage 1 validation collection of 2026-12-06 10:50Z; 352,758 rows in the table, 350,406 returned by default, no benchmark used this reader. An existing `test_release` selection test was given a distinct temperature for its bounded-receipt file (it had identical made-up values to the confirmed ones, so it is now a twin by design); the guard `test_stage4_corrections` D5 (only the gated loader reads the archive table) is kept by doing the twin check inside `forecast_archive`.

**Tests (targeted, no full regression: the changes touch the observation CLI, `release.py`, the archive reader and one Receta constant, covered by these files):** `test_collector_deploy` 34 (12 new: Benalla, single reading, gap, failed station, sparse rule, twin rule at the table and release level, both agree, models separate, blocked source, selection report), `test_obsstore` 49, `test_release` 28, `test_sourcetables` 42, `test_timegate` 19, `test_timeprov` 35, `test_integrity` 87, `test_batch2_integration` 13, `test_rawarchive` 50, `test_stage3` 39, `test_stage4` 31, `test_stage4_corrections` 27, `test_stage4_round2` 23, `test_stage5` 18 (1 skipped): all pass; `test_receta` keeps its one known failure (TODO 26). No live request, download, ERA5 change or benchmark; timers, GitHub collection and the suspended forecasting unchanged.

**Final approved-version candidate for server migration: commit `3951847`** [Update 2026-12-16 (Fabian): `3951847` is NOT the approved final deployment candidate, because it predates the duplicate-handling correction (K3); no replacement candidate is named; collection activation is deferred until the dedicated server is ready (M8.5).] (the code paths `src/ scripts/ sites/ deploy/ requirements.txt` are byte-identical in every later documentation-only commit). Installed locally as release `3951847a576d` (`install_collector.py install 3951847`, nothing enabled; `status` clean); the earlier release `9ac66f703091` stays for rollback. Still needing Fabian: approving that commit, the remaining decisions of K (activation and parallel-period length, Mystic overlap, GitHub retirement, backup destination, server steps).

### K3. Defect D1: duplicate removal before the receipt cut-off (TODO 38; Fabian, 2026-12-15; independently reviewed by ChatGPT; local commit, not pushed, not deployed)

**Defect.** The K2 twin rule was applied without a cut-off. `release.select()` dropped a GitHub copy as the parallel twin of a confirmed collection before checking whether that confirmed collection had been received by the cut-off; `sourcetables.forecast_archive()` (then default `parallel="exclude"`) took no cut-off at all. A later arrival could therefore change an earlier selection. Real case (target day 2026-12-07, headline cut-off 2026-12-06 10:00Z, benchmark mode): with only the files received by the cut-off, ECMWF, GFS and ICON select `hist:2026-12-06T0845Z`; with everything stored, the Stage 1 collection `v1:2026-12-06T10:50:19Z` (received 10:50Z) removed the 08:45Z file as its twin, was itself rejected as late, and ECMWF and GFS fell back to `hist:2026-12-06T0655Z`. Strict mode and ICON were not affected; nothing outside the tests calls either function, and no benchmark used them.

**Correction.** The cut-off comes first. `supersede_parallel(cols, cutoff)` requires a cut-off and considers only confirmed copies received at or before it (`Collection.received_by`); `select()` passes its own cut-off. `forecast_archive(..., parallel="all", cutoff=None)`: the default keeps both copies; `parallel="exclude"` requires `cutoff` (none = ValueError); `parallel_twin_of` names a twin only among confirmed copies received by `cutoff` (without one it considers every stored confirmed copy and is a marker only). **The reader's cut-off governs duplicate removal only, not general forecast availability:** rows received after it are still returned, and each consumer applies its own receipt gate (`release.received`, `release.eligibility`). Unknown receipts stay unknown and are never hidden by a later twin. Nothing is deleted from the table or the archives.

**Evidence.** Reproduced on the real files before the correction and corrected after it (all three models select the 08:45Z file with and without the later copy, strict and benchmark modes); the real archive table read with the database opened read-only (the 08:45Z copy is a twin only for cut-offs from 10:50Z on; database file unchanged). Regression tests in `tests/test_collector_deploy.py` (`ParallelCollections`): a later arrival never changes an earlier selection (the real case's shape, every quarter hour up to the headline cut-off, both modes), unknown receipts, a confirmed copy received after the cut-off excludes nothing at the table level, no cut-off = both copies kept or exclusion refused; the existing twin tests were moved to an explicit cut-off. The new tests fail against the uncorrected code. Test results: DECISIONS 2026-12-15. Reproduction scripts were scratch files and are deleted.

**Limitations.** A consumer that wants duplicates removed over many target days must call the reader with each day's cut-off, or handle `parallel_twin_of` itself. The local collection system (K) only collects and calls neither function; its pinned release predates this correction and is unchanged. TODO 38 stays open; D2 of the same investigation (revised BOM values keep their first receipt time) is not part of this correction.

---

## L. TODO 25: GFS scientific comparison close-out (approved by Fabian 2026-12-16; documentation only; nothing downloaded, implemented or deployed)

### L1. Outcome
- **Decision (Fabian, 2026-12-16):** the NOAA GFS 0.25° reference collection (B, D5) is kept as a **complementary reference source**. It is not a replacement provider and not an approved learning input. No provider, forecasting, learning or safety change.
- **Evidence of record:** `evaluations/m4_batch_c/REPORT_v2.md` §3 (computed 2026-12-13, independently reviewed, accepted 2026-12-14; J1).
- **Second computation (Claude Code, 2026-12-16):** same data, separate code.
  - It reproduces REPORT_v2 §3 wherever the metric is the same (L4a).
  - It adds the ERA5 overlap, rainfall, the lead check and the definition checks (L4b-g).
- **Why it was run:** the TODO 25 sub-item and D5 still said "never run", so the earlier result was not reused. Both records are corrected.
- **TODO 25 stays open.** Only the GFS comparison sub-item is complete (TODO.md).

### L2. Data and sample selection (verified 2026-12-16)
- **GFS:** 144 of 144 cycles, read only through `histrecords.read_verified` (SHA-256 and provenance).
  - 19 historical days: `data/raw/gfs_reference/historical_days.txt`, a blind draw stratified by season x weather type, first day of each cell.
  - 17 recent days: 2026-11-22 to 12-08.
  - Fields per step: `anl` 27, `f000` 36, `f001`-`f006` 40.
- **BARRA-C2:** 400 monthly box files, verified reads; 475 hours per point (19 days x 24 plus 00Z of the next day).
- **ERA5T:** `era5r_single_2026_11.nc` (expver 0005), verified read. Overlap 2026-11-22 00Z to 11-25 23Z; single levels only.
- **Mystic, historical days:** `src_obs_ffwx_raw` (fresh) under the agreed usable-history rules. Code 1234 only on these days, about 7,700 readings a day, no clock-suspect or impossible values, 436 usable hours.
- **Mystic, recent:** raw readings to 2026-11-29 03:52Z, then the full-resolution rows of `data/ffwx/mystic.csv` (thinned rows excluded); 407 hours.
- **BOM half-hourly:** `observations/<station>.csv`, original read-only (`src_obs_bom` was stale and was not rebuilt). About 405-408 hours per station; Benalla 16.
- **BOM DWO:** 4 stations, verified reads, 9 am / 3 pm values and 9 am-9 am rain on the historical days. The archive ends 2026-11-26.
  - IDCJDW3055 takes its pressure from Hotham Airport (083055), as REPORT_v2 §0.1 records. The 2026-12-16 Mount Hotham MSLP row repeated that misattribution; it is invalid and not reported.

### L3. Method of the 2026-12-16 computation (enough to reproduce it; the scratch scripts were deleted)
- **Points and grid:**
  - Bilinear interpolation at Mystic (-36.75855, 146.96575) and the six BOM stations at the BOM feed's 0.1° coordinates (L7 gives exact ones). A point is missing if any of the four neighbours is masked.
  - The BARRA `bright_area` box mean is compared with the mean of the 6 GFS cells inside the box.
- **GFS lead groups:** `anl`, `f000`, `f001-003`, `f004-006`.
  - The hourly series uses each valid hour once, from the newest cycle at leads 1-6 h.
  - GFS averages and accumulations over 0-N h were turned into exact hours ending at cycle + N: average N·A(0-N) − (N−1)·A(0-N−1); accumulation difference. No negative values resulted.
- **Time matching:**
  - BARRA instantaneous fields at HH:00; BARRA hourly means (stamped HH:30) against the GFS hour HH-HH+1.
  - ERA5 `ssrd`/`tp` cover the hour ending at the stamp (`timeprov` `period_ending`).
  - BOM: exact HH:00 readings only. Hourly rain is the difference of `rain_trace`, which restarts after 09:00 local clock time.
  - DWO 9 am / 3 pm are local clock times with daylight saving, and DWO rain for day D = `rain_trace` at 09:00 local on D (both verified on 4 stations x 4 days).
  - Mystic: readings within ±10 min of HH:00; mean speed, speed-weighted vector direction, maximum of the per-reading maxima.
- **Derived quantities:** dew point and RH by Magnus (a = 17.625, b = 243.04 °C). BARRA dew point comes from `tas` + `hurs`.
- **Statistics:**
  - Bias, MAE, RMSE, r.
  - Wind vector error; direction MAE only where both speeds are ≥ 2 m/s.
  - Bias-removed (centred) RMSE.
  - Paired MAE difference between providers on identical hours.
  - 95 % day-block bootstrap: 2,000 resamples, seed 25; hour 24 belongs to its GFS day.
  - Rain contingency at 0.1 / 1.0 mm/h (models), 0.2 mm/h (BOM) and 1 mm/day.
- **Terrain (inferred):** GFS ground height from the analysis 900-700 hPa heights and temperatures and the surface pressure, by log-pressure interpolation or the hypsometric equation below 900 hPa.

### L4. Results of the 2026-12-16 computation (winds in km/h)

**a. Agreement with REPORT_v2 §3** (identical values where the metric is the same):
- GFS − BARRA-C2 at Mystic, step 0 (bias / MAE): 2 m temperature −1.70 / 2.16 K; dew point −1.78 / 1.93 K; T850 −0.31 / 0.86 K; MSLP +0.65 / 1.30 hPa; boundary-layer height +113 / 269 m; CAPE bias −61 J/kg.
- Continuous series: low cloud +10.7 / 19.3 %; mid cloud −9.0 / 16.9 %.
- Mystic gust against observations: GFS 7.0, BARRA 11.3, difference −4.4 [−7.1, −1.5] (REPORT_v2 −4.3 [−7.0, −1.5]).
- Wangaratta 2 m temperature, recent: −0.78 / 1.49 K (REPORT_v2 36-day −0.79 / 1.49).
- Mystic temperature error, centred: GFS 2.17, BARRA 2.02 (REPORT_v2 error SD 2.18 / 2.03).
- Mystic 10 m wind on identical hours (396 h, 19 days), **vector error**: GFS 6.1, BARRA 7.6, difference −1.5 [−2.2, −1.0].
  - REPORT_v2 used a different wind metric: −0.9 [−1.6, −0.1].
  - GFS had the smaller vector error in all five weather types (3-4 days each; descriptive only).

**b. GFS against ERA5T** (model agreement only; 4 days, 95 hours; Mystic, box, Mt Hotham, Wangaratta):
- 2 m temperature: bias −0.4 to −1.3 K, MAE 1.0-1.5 K. Dew point MAE 1.3-2.1 K.
- 10 m wind: vector difference 3.0-4.9; speed bias −1.9 to +0.1.
- Boundary-layer height: MAE 174-278 m, bias −38 to +34 m, r 0.92-0.95.
- Daytime shortwave: MAE 83-117 W/m², r 0.89-0.94.
- Low cloud: r 0.38-0.47, GFS +8 to +21 % (layer definitions differ).
- Rain totals GFS / ERA5: Mystic 17.7 / 26.6, box 17.5 / 24.4, Wangaratta 9.6 / 26.0 mm.
- Surface-pressure offsets are the two models' ground heights: Mystic +4.0, box −5.7, Mt Hotham −10.2, Wangaratta +3.7 hPa.

**c. GFS and ERA5T against BOM and Mystic, identical hours** (4 days, n = 95; GFS / ERA5 MAE):

| Station | 2 m temperature (K) | Dew point (K) | 10 m wind vector error |
|---|---|---|---|
| Wangaratta | 1.58 / 1.31 | 2.26 / 1.43 | 8.9 / 9.0 |
| Hotham Airport | 1.20 / 1.67 | 1.69 / 1.14 | 8.0 / 7.7 |
| Omeo | 2.02 / 1.76 | 2.41 / 1.61 | 8.3 / 7.9 |
| Falls Creek | 3.89 / 5.40 | 1.78 / 1.97 | 17.7 / 16.7 |
| Mt Hotham | 4.38 / 5.72 | 1.96 / 2.06 | 24.4 / 23.8 |
| Mystic | (sensor, L8) | — | 7.6 / 8.1 (n = 84) |

**d. Dew point and humidity** (GFS − observation):
- Recent 17-18 days: Wangaratta −1.85 K [−2.46, −1.25]; Omeo −2.30 [−2.87, −1.77]; Benalla −2.90 (16 h); Hotham Airport −0.40 [−1.06, +0.22]; Falls Creek +1.25; Mt Hotham +1.65.
- Historical DWO 9 am / 3 pm RH bias, GFS / BARRA: Wangaratta −5.6 / −2.9 %; Falls Creek −13.1 / −3.5 %; Hotham Airport −2.4 / +2.0 %.
- **Inferred:** a consistent GFS dry bias at the lower stations; ERA5 and BARRA are closer.

**e. Rainfall:**
- **Historical, DWO 9 am-9 am** (19 days; the first 1-2 h of each observation day are outside the GFS day), observed / GFS / BARRA totals: Mt Hotham 184.6 / 87.2 / 159.0; Falls Creek 131.0 / 90.7 / 149.1; Hotham Airport 87.2 / 82.5 / 145.3; Wangaratta 57.0 / 55.1 / 69.1 mm.
  - Observed wet days (≥ 1 mm) caught by GFS: 7/8, 6/8, 5/5, 3/4.
  - Daily MAE, GFS / BARRA: 5.64 / 4.22, 3.45 / 1.68, 2.69 / 3.46, 0.34 / 0.73 mm.
- **Recent BOM, 9 am-9 am** (15-16 days), observed / GFS: Wangaratta 93.2 / 27.1; Falls Creek 92.6 / 76.9; Hotham Airport 38.4 / 78.4; Mt Hotham 137.8 / 78.5; Omeo 31.0 / 58.7 mm.
  - Hourly ≥ 0.2 mm POD / FAR: 0.76 / 0.46, 0.89 / 0.34, 0.89 / 0.59, 0.93 / 0.39, 0.73 / 0.63.
- **GFS against BARRA, 19 UTC days:** Mt Hotham 90.0 / 162.5 mm, box 94.3 / 119.5 mm. GFS has fewer heavy hours (hourly ≥ 1 mm frequency bias 0.37-0.75).
- **Inferred:** occurrence is promising; amounts at a point are not reliable. A few storms dominate the totals.

**f. Lead time:**
- Pooled over 7 sites at identical valid hours, `f000` / `f006`: 2 m temperature MAE 3.07 / 3.09 K (n = 401); dew point 2.27 / 2.24 K; 10 m wind vector error 12.6 / 12.6 (n = 397).
- Against BARRA, leads 0-6 h barely differ.
- **Inferred:** at this scale the errors are terrain and representativeness, not forecast growth.

**g. Definitions (verified):**
- `anl` ≠ `f000`: maximum point differences 1.15 K at 850 hPa, about 5 m/s in wind, 304 J/kg in CAPE. The `anl` file holds no 2 m or 10 m fields.
- The two APCP messages are identical (6,912 pairs).
- CIN: GFS is negative and never empty; BARRA is a positive magnitude and empty in 72 % of Mystic hours. The sign can be aligned (as REPORT_v2 did); the masking cannot.
- HPBL: L6.

### L5. Classification per variable (basis for "complementary reference")
| Variable | Classification | Main reason |
|---|---|---|
| 10 m wind, Mystic and lower stations | Supported as a complementary source | Closer than BARRA at Mystic, which is independent of all three models; about equal to ERA5 |
| 10 m wind, summits and ridges | Not supported | GFS ground is 600-700 m below the summits |
| Gust | Promising, insufficient evidence | Gust periods of GFS, BARRA and BOM are unknown or differ |
| T 850 / 700 hPa, wind 700 hPa | Supported (model agreement only) | 0.5-0.9 K and 9-11 km/h against BARRA; no upper-air observation |
| Wind 850 hPa | Promising, insufficient evidence | GFS 12 km/h weaker than BARRA near the ranges, unexplained |
| 900 / 800 hPa fields, humidity aloft | Not assessable | No local reference; 900 hPa below GFS ground at the alpine stations |
| 2 m temperature, low and mid elevations | Supported | Comparable to BARRA and ERA5 |
| 2 m temperature, summits and Mystic | Terrain-limited; Mystic not assessable | Summit bias follows elevation (L7); Mystic sensor unverified (L8) |
| Dew point / humidity | Promising, insufficient evidence | Consistent dry bias |
| MSLP | Supported | Same as BARRA at Wangaratta and Hotham Airport |
| Rain occurrence | Promising, insufficient evidence | Few events |
| Rain amount at a point | Not supported | −70 % to +100 % |
| Shortwave radiation, cloud, CAPE, CIN, boundary-layer height, lifted index, heat fluxes | Not assessable observationally | No local observation; definitions differ (cloud layers, CAPE parcel, CIN masking) |

### L6. GFS HPBL units (verified 2026-12-16)
- **Identity:** the converted variable has GRIB2 discipline 0, category 3, number 196, centre `kwbc`. ecCodes has no name for this NCEP local parameter, so the NetCDF attributes read `units: unknown`, `shortName: unknown`.
- **Official definition:** NCEP GRIB2 Table 4.2-0-3 (https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-2-0-3.shtml, page "Revised 09/10/2025", read 2026-12-16), row 196 in the local-use range: "Planetary boundary layer height | m | HPBL". **HPBL is in metres.**
- **Not relied on:** NOAA's GFS inventory page for the 0.25° f003 file was read, but its HPBL line came only from a summarised extract.
- **Unchanged:** the converted files and `timeprov` (its unresolved note describes the NetCDF attribute, which still reads "unknown").

### L7. BOM station metadata (verified 2026-12-16)
- **Source:** WMO OSCAR/Surface REST API, read 2026-12-16:
  - `https://oscar.wmo.int/surface/rest/api/search/station?wigosId=0-20000-0-<WMO>`
  - `https://oscar.wmo.int/surface/rest/api/stations/station/<id>/stationReport`
- **Status:** the values are reported to WMO by the Bureau (provider-reported). Each station has one location record, valid since 2016-04-28.
- **BOM's own list:** not retrieved. The station list at bom.gov.au refused automated access (HTTP 403), and a further attempt was not made, so the values are not cross-checked against it.
- **BOM site numbers:** from the DWO file headers (verified reads). Benalla's and Omeo's are unknown.
- **`hp`:** an OSCAR field whose meaning was not established; recorded as given.

| WMO | BOM site | OSCAR name (id) | Latitude | Longitude | Elevation (m) | `hp` |
|---|---|---|---|---|---|---|
| 94884 | unknown | BENALLA AIRPORT (13457) | −36.5522 | 145.9978 | 173 | — |
| 94889 | 082138 | WANGARATTA AERO (13460) | −36.4206 | 146.3056 | 153.6 | 153.2 |
| 94903 | 083084 | FALLS CREEK (13470) | −36.8708 | 147.2756 | 1765 | 1770.8 |
| 94905 | 083055 (DWO: "Dinner Plain (Mount Hotham Airport)") | MT HOTHAM AIRPORT (13471) | −37.0492 | 147.3347 | 1298.4 | 1292.6 |
| 94906 | 083085 | MOUNT HOTHAM (13472) | −36.9767 | 147.1342 | 1849 | — |
| 94908 | unknown | OMEO (13474) | −37.1017 | 147.6008 | 689.8 | 690.4 |

- **Consistency (verified):** every OSCAR position rounds to the BOM feed's 0.1° position.
- **Effect on REPORT_v2 (inferred):** its assumed heights (1,765 / 1,849 / 1,295 / 153 / 690 m) agree within 3.4 m, so its lapse-adjusted results change by at most about 0.02 K.
- **Effect on the 2026-12-16 computation (inferred):** it used the 0.1° positions, up to about 3 km off; the effect on 0.25° bilinear values is small. It was not recomputed.
- **Elevation minus inferred GFS ground (inferred):** Mt Hotham +700 m, Falls Creek +601, Hotham Airport +33, Wangaratta −59, Benalla −94, Omeo −192.
  - At 6.5 K/km that predicts raw GFS 2 m temperature errors of +4.6, +3.9, +0.2, −0.4, −0.6 and −1.2 K.
  - Observed recent biases were +3.9, +3.3, −0.5, −0.8, −1.3 (16 h) and −1.7 K, so the summit temperature errors are terrain-dominated.
- **Where recorded:** here only. `sites/bright.yaml` was not changed (a configuration change needs separate approval).
- **Mystic:** not a BOM or WMO station; its sensor position and height are unknown (launch 797 m, `sites/bright.yaml`).

### L8. Findings recorded as actions
- **`scripts/gfs_reference/compare_gfs.py` defect → TODO 49.** It assumes every BARRA-C2 stamp is HH:30 (lines 8, 80, 108-109) and averages GFS HH and HH+1 against BARRA values that are instantaneous at HH:00 (verified in the files), so every compared field is 30 minutes out.
  - Its Part B also substitutes QNH for MSLP when MSLP is empty (line 134).
  - It has never been run, and nothing uses it.
- **Mystic temperature → TODO 50.** Every model is colder than the code 1234 sensor: GFS −5.0 K (historical days) / −5.3 K (recent), BARRA −3.2 K, ERA5 −4.4 K (4 days).
  - **Inferred:** GFS (693 m) and BARRA (588 m) grounds are below the 797 m launch, which would make the models warmer, not colder.
  - Model disagreement alone does not establish a sensor error (siting, shielding and local effects are unknown). It stays **unverified** until Fabian's independent thermometer readings at Mystic.
  - Temperature corrections unchanged.

### L9. Limitations
- 19, 17 and 4 days are not climatology; weather types have 3-4 days each.
- BARRA-C2 ends 2026-07-31. ERA5T is preliminary, with no local pressure levels.
- No upper-air, radiation or cloud-fraction observations; BOM gust and wind averaging periods are unresolved (`timeprov`).
- BARRA (and probably ERA5 at the surface) use BOM station data, so their advantage at BOM stations may not be independent of those stations (inferred). Mystic is independent of all three models.
- Leads 0-6 h only. No day-ahead skill is claimed, and the time gate was not involved.
- NOAA GFS 0.25° is not the Open-Meteo `gfs_seamless` product used operationally.
- GFS historical completeness from 2022 and surface-flux inclusion remain unverified or undecided. They matter only if GFS collection is ever approved.

### L10. Housekeeping
- The scratch scripts, point extracts (about 32 MB) and the result text were kept in the session scratch folder outside the project and deleted 2026-12-16 after this record was written.
- No repository code, data, configuration, source table or dataset was changed.

---

## M. TODO 25: Stage 2 and Stage 6 research consolidation (2026-12-16; documentation only; nothing downloaded, implemented, approved or deployed)

### M1. What this records
- **Source:** "Altura — TODO 25: Stage 2 and Stage 6 Research", research dated 2026-12-16 (ChatGPT; Meteorology & Scientific Research). Fabian supplied it in the Claude Code session of 2026-12-16. This section is its project record; no separate copy is kept.
- **Provenance limit (stated by the research):** the original citations could not be recovered. Every provider specification below is **REPORTED** and needs source confirmation before any consequential decision.
  - Source categories named: BOM BARRA documentation; Copernicus CDS ERA5; NOAA/NCEP GFS and GDAS; Open-Meteo forecast, historical and Single Runs APIs; ECMWF open data; official Himawari product documentation.
- **Labels:** REPORTED = from the research or a provider. VERIFIED = checked against local data, code or accepted records on 2026-12-16. INFERRED = reasoning. PROPOSED = not done, not approved.
- **Checks made:** the research was not reproduced. Its claims were only checked against local records (M5, M8).

### M2. Conclusions as delivered (REPORTED; status added)
| Conclusion | Status |
|---|---|
| Retain the existing weather providers | Already decided (DECISIONS 2026-12-14, decision 1) |
| Retain BARRA-C2 as the leading existing candidate for historical local reconstruction | Consistent with decision 1; not a new approval |
| Retain NOAA GFS as a complementary reference source | Decided 2026-12-16 (section L) |
| Investigate the Open-Meteo Single Runs API for confirmed run identity | PROPOSED (Test 2) |
| Retain receipt-based availability as the operational approach | Already decided (DECISIONS 2026-12-14, decision 3) |
| Consider satellite-derived solar radiation for future validation | PROPOSED (Test 5, deferred) |
| No provider replacement or new learning input | Consistent with all records |

### M3. Stage 2: historical sources

**Provider table (REPORTED), with local holdings (VERIFIED):**

| Provider | Resolution (REPORTED) | Availability (REPORTED) | Role (REPORTED) | Local holdings (VERIFIED) |
|---|---|---|---|---|
| BARRA-C2 | 4.4 km | historical, months behind | historical local reconstruction | 2008-01 to 2026-07; 20 variables; 3 boxes; pressure levels 850 and 700 hPa only |
| ERA5 | 25-28 km | preliminary about 5 days later | historical atmospheric reference | original: 22 single-level months 2008-01 to 2009-10; recent: Nov 2026 (to 11-25), 13 single-level variables; no pressure levels; collectors stopped (TODO 24) |
| ERA5-Land | 9 km, surface only | historical | supplementary surface | none |
| NOAA GFS | 25 km reference archive | within hours, exact latency unverified | recent atmospheric reference | 36 days, 144 cycles (B, D5, L) |
| NOAA GDAS | about 25 km | needs validation | alternative analysis | none |
| BOM stations | points | station-dependent | observational validation | half-hourly feed, 6 stations, from 2026-11-22; DWO, 4 stations, 2025-10 to 2026-11 |
| Mystic station | point | operational collection | site validation | raw history from 2016-10 (usable-history rules, SPEC §1.4); live 10-minute rows |
| Himawari | about 2-5 km | product-dependent | future radiation validation | none |

**Variable/provider matrix (REPORTED provider capability, as delivered):**

| Variable | BARRA-C2 | ERA5 | GFS | Stations |
|---|---|---|---|---|
| Surface temperature | Available | Available | Available | Observed |
| Surface wind | Available | Available | Available | Observed |
| Wind gusts | Available | Available | Available | Observed; definitions need checking |
| Surface humidity | Available | Available | Available | Station-dependent |
| 900 hPa wind | Not in existing local collection | Available from provider | Available | Not directly observed |
| 850 hPa wind | Available | Available | Available | Not directly observed |
| 800 hPa wind | Not in existing local collection | Available from provider | Available | Not directly observed |
| 700 hPa wind | Available | Available | Available | Not directly observed |
| Pressure-level temperature | Selected levels | Available | Available | Not directly observed |
| Solar radiation | Available | Available | Available | No suitable local reference established |
| Cloud cover | Available | Available | Available | No suitable quantitative local reference established |
| Rainfall | Available | Available | Available | Station-dependent |
| CAPE | Available | Available | Available | Not directly observed |
| CIN | Available | Available from provider | Available | Not directly observed |
| Boundary-layer height | Available | Available | Available | Not directly observed |
| Surface heat fluxes | Not in existing local collection | Available from provider | Available | No suitable local reference |

**Notes to the matrix:**
- **Capability ≠ local coverage (VERIFIED):**
  - The local ERA5 recent file has no gust, CIN, pressure-level or heat-flux fields.
  - The local BARRA-C2 files have no cloud-base, heat-flux, 900 or 800 hPa fields.
- **Research caveats (REPORTED, consistent with L):** capability establishes neither equivalent definitions nor observational accuracy. Pressure levels below model terrain are excluded. Radiation, rainfall and gusts need matching intervals; cloud and instability diagnostics need compatible definitions.
- **Missing rows:** the matrix has none for **cloud base** (essential, DECISIONS 2026-12-03 decision 2) or **sunshine** (used by the live rules) (M8.1).

**Findings per source (REPORTED unless labelled):**
- **BARRA-C2:**
  - Much finer than ERA5 and GFS, so potentially better terrain representation. Higher resolution does not by itself establish better accuracy at Mystic.
  - It is driven through BARRA-R2 by ERA5 and is not fully independent of it (consistent with the inference in L9).
  - Retain as a historical candidate, subject to observational and predictive validation.
- **NOAA GFS:**
  - Reuses REPORT_v2 §3 and L; no repeat.
  - The research quotes the Mystic result: 396 hours, 19 days, vector error GFS 6.1 against BARRA 7.6 km/h, "about 19.7 % lower" (M8.4).
  - Upper-air agreement is not observational accuracy. Not a learning input without further validation and approval.
- **ERA5 and cloud-optimised delivery:**
  - Analysis-ready Zarr and optimised CDS access are delivery options, not different datasets.
  - Before adoption, verify variables and levels, coverage, numerical equivalence, preliminary/final handling, reliability, storage, cost and licence.
  - "Some optimised pressure-level products lack 900 and 800 hPa" is REPORTED without a source.
  - Test 4 is PROPOSED.
- **GDAS:** availability, variables and added value over GFS are unverified. No bulk collection.
- **Satellite radiation (Himawari; Open-Meteo satellite radiation as an access route):**
  - A possible independent radiation source; it is not a measure of thermal strength or sensible heat.
  - Test 5 is PROPOSED and deferred.
- **Other observational sources:** historical BOM observations, radiosondes, airport cloud-base reports, satellite radiation. Suitability is unassessed. Distant radiosondes cannot by themselves resolve local discrepancies at Mystic.

### M4. Stage 6: operational forecast sources

**Existing providers (REPORTED characteristics):**

| Model | Resolution | Nominal update |
|---|---|---|
| Open-Meteo GFS Seamless | about 13 km surface; 25 km pressure levels | 6-hourly |
| Open-Meteo ICON Seamless | about 13 km global | 6-hourly |
| Open-Meteo ECMWF IFS 0.25° | about 25 km | 6-hourly |

**Variable coverage (VERIFIED: matches `src/pgforecast/coverage_register.py`, REGISTER_VERSION 1; no new audit):**
- GFS: no registered gaps.
- ICON: lifted index, CIN and boundary-layer height absent.
- ECMWF 0.25°: 900 and 800 hPa wind and height (documented by omission), boundary-layer height (documented IFS-HRES-only), lifted index and CIN absent.
- The 9 km `ecmwf_ifs` history carries boundary-layer height and CIN.
- Missing variables stay missing.

**Publication delay and availability:**

| Model | `receta.PUBLISH_DELAY_H` (VERIFIED, unchanged) | Provisional sensitivity value (DECISIONS 2026-12-14; NOT operational) | Label delay, median / max (REPORT_v2 §4.1; REPORTED labels) |
|---|---|---|---|
| GFS | 7 h | 8.5 h | 6.16 / 8.00 h |
| ECMWF | 8.5 h | 9 h | 7.71 / 8.69 h |
| ICON | 5 h | 10.5 h | 4.28 / 7.92 h |

- **Research position (REPORTED):** a nominal run time is not Altura's availability time. Actual availability should come from receipt records, not one fixed delay. This is consistent with decision 3 and TODO 38.
- **Provider-reported, not Altura receipt:** NOAA's own GFS reference files were published 3.49-5.80 h after run start (REPORT_v2 §4.1).
- **Cut-offs (VERIFIED):** the headline benchmark is 21:00 local on the day before, which is 10:00 UTC under AEDT and 11:00 UTC under AEST.

**Run identity (TODO 39):**
- **Accepted (REPORT_v2 §5):** labels never establish identity. ECMWF label and data agreed; GFS pressure-level identity is confirmed per file in 24 files; GFS surface (4) and ICON (5) data changed under an unchanged label.
- **PROPOSED:** explicit-run requests through the Single Runs API. Validation needs model, variable and level support, exact run identity, behaviour when a run is unavailable (fallback), actual availability, agreement with operational values, cost and reliability.
- **Not to be confused (VERIFIED):** an explicit run gives no historical receipt time. The local Single Runs files (`data/single_runs/`, 237 files, runs 2026-04-02 to 2026-11-24, GFS/ECMWF/ICON) are benchmark inputs downloaded after the fact and can never carry receipts (REPORT_v2 §6). The newest predates the first forecast-archive file (2026-11-25 01:10Z), so existing data give no practical same-run identity check (INFERRED).

**Alternative operational providers (PROPOSED candidates only):** higher-resolution ECMWF open data, direct NOAA GFS, BOM ACCESS-C. ACCESS-C's access, licence, cost, coverage, archive and Mystic performance are unresolved. No replacement is recommended or approved. ACCESS-G stays removed (2026-12-01).

### M5. Minimal validation programme (as proposed; status VERIFIED against records)
| Test | Content | Status | Gate |
|---|---|---|---|
| 1 | GFS historical scientific comparison | **COMPLETE** (REPORT_v2 §3; L) | — |
| 2 | Run identity: limited matched comparison of operational requests and explicit Single Runs requests | PROPOSED, not done | server migration + separate approval |
| 3 | Operational availability from accumulated receipt timestamps; per-model availability; selection against the cut-off (TODO 26, 38) | PROPOSED, not done | approved collection activation (deferred until the dedicated server) |
| 4 | ERA5 delivery equivalence on a small sample (numbers, coverage, efficiency, cost) | PROPOSED, not done | separate approval (a retrieval) |
| 5 | Satellite radiation on a minimal matched sample | DEFERRED | an observational reference and a validation objective first, then approval |

### M6. Outstanding (as delivered; REPORTED, consistent with the records)
- Final provider validation.
- The cloud-optimised ERA5 and GDAS evaluations.
- Primary/backup cost verification.
- Operational availability and confirmed run identity evidence.
- Unseen, time-gated predictive validation of any learning benefit.
- The Mystic sensor check (TODO 50).
- Server migration.
- Nothing is authorised by the research.

### M7. Remaining TODO 25 requirements, classified (2026-12-16)
[Update 2026-12-16 (later): the four "actionable now" documentation rows are done in section N, subject to decisions D1-D4 (N7); the tests are re-specified in N7.]

| Requirement (TODO 25 / DECISIONS 2026-12-03) | Done so far | Class |
|---|---|---|
| Stage 2 matrix to the approved specification: essential/preferred/supplementary per use; direct/derived/complementary sourcing; units, time and height references; per-entry sources; cloud base and sunshine rows | Provider-capability matrix delivered (M3) | **Actionable now** (documentation research, no download) |
| Source confirmation of the provider specifications in M3-M4 | Citations not recovered | **Actionable now** (documentation) |
| Primary/backup economics: cost, licence, commercial rights, API limits | Not done | **Actionable now** (documentation) |
| GDAS product/version coverage, variables, consistency, latency | Unverified | Desk part **actionable now**; any data test **awaiting separate approval** |
| Cloud-optimised ERA5 equivalence (Test 4) | Options described | **Awaiting separate approval**; bulk ERA5 also awaits the server (TODO 24) |
| Small matched comparison with independent observations | **Done** (Test 1; REPORT_v2 §3, L) | — |
| Run-specific source for confirmed identity (Stage 6; TODO 39) (Test 2) | Candidate identified | **Awaiting server migration and separate approval** |
| Actual availability by run and archived run coverage (TODO 26, 38) (Test 3) | Label evidence only (REPORT_v2 §4) | **Awaiting server migration / operational data** |
| Operational forecast skill; learning/refit impact on unseen time-gated forecasts | Not done | **Awaiting operational data** (receipts, TODO 38) **and separate approval** (refit work is on hold) |
| Alternative operational providers (ECMWF open data, direct GFS, ACCESS-C) | Candidates named | Desk facts **actionable now**; performance tests **awaiting separate approval** |
| Satellite radiation (Test 5) | Deferred | **Awaiting separate approval** after an objective and reference exist |
| Final provider validation | Depends on all rows above | Last |

### M8. Conflicts and inconsistencies found (flagged, NOT resolved)
[Update 2026-12-16 (later): item 6 resolved and item 1 partly resolved; items 2-5 unchanged; new findings: N6.]

1. **The Stage 2 deliverable falls short of the approved specification.** DECISIONS 2026-12-03 and TODO 25 ask for a sourced matrix with essential/preferred/supplementary classes, direct/derived sourcing, units, time and height references and cloud base (essential). The delivered matrix has none of these, no cloud-base or sunshine row and no citations. Stage 2 is therefore not ticked complete.
2. **GFS role.** TODO 25 "Current priorities (2026-12-06)" names direct NOAA GFS analysis with its surface-flux products as the "preferred candidate for recent atmospheric learning". DECISIONS 2026-12-16 (L) keeps GFS as a complementary reference, not an approved learning input, and the research names BARRA-C2 the leading historical candidate. Whether GFS remains the preferred future learning candidate is not decided.
3. **"GFS exact latency unverified."** True for Altura's receipt of the operational `gfs_seamless` product. NOAA publication times of the reference cycles do exist (3.49-5.80 h, provider-reported, REPORT_v2 §4.1).
4. **"About 19.7 % lower" (Mystic wind)** is derived from the rounded means (6.1 vs 7.6 km/h).
   - The record holds the absolute difference with its interval: −1.5 [−2.2, −1.0] km/h (L4a).
   - REPORT_v2's metric gives −0.9 [−1.6, −0.1] km/h.
   - It is one 19-day sample.
5. **Commit `3951847`.**
   - TODO 40, design K2 and DECISIONS 2026-12-14 call it the final candidate for server migration.
   - K3 and DECISIONS 2026-12-15 say it predates the duplicate-handling correction.
   - Fabian stated 2026-12-16 that it is not the approved final deployment candidate. No replacement candidate is named.
   - The current records carry update notes; the history entries are unchanged.
6. **Unsourced claim:** "some optimised ERA5 pressure-level products lack 900/800 hPa" needs a source before it affects any choice.

---

## N. TODO 25: Stage 2 matrix completion and Stage 6 primary-source verification (2026-12-16; documentation only; nothing downloaded, implemented, approved, committed or deployed)

### N1. Scope, method and labels
- **Scope:** the M7 rows classed "actionable now": the Stage 2 matrix to the 2026-12-03 specification, source confirmation of M3-M4, primary/backup costs and licences, GDAS and alternative-provider desk facts. Test 1 (L) and the 2026-12-14 decisions were not repeated.
- **Method:** provider documentation pages read on **2026-12-16** (access date for every URL below) by a page-reading tool that returns extracted text; no weather-data endpoint, metadata JSON, data file or directory listing was requested. Local facts come from the code, the files' own metadata and the manifests. Table cells that the tool flattened or only summarised are marked "(summary)" and are **not** counted as verified.
- **Labels:** **VERIFIED** = read in the cited primary source (or checked locally, marked "local"); **KNOWN** = an accepted project record (cited); **INFERRED** = reasoning from verified facts; **UNKNOWN** = not found or not readable; **PROPOSED** = not done, not approved.
- **Sources read (2026-12-16; page dates as shown):**
  - Open-Meteo: `/en/docs/gfs-api`, `/en/docs/dwd-api`, `/en/docs/ecmwf-api`, `/en/docs/single-runs-api`, `/en/docs/previous-runs-api`, `/en/docs/historical-forecast-api`, `/en/docs/model-updates`, `/en/pricing`, `/en/terms`, `/en/licence` (all at https://open-meteo.com; no page dates, footer "© 2022-2026").
  - NOAA: https://registry.opendata.aws/noaa-gfs-bdp-pds/ ; https://nomads.ncep.noaa.gov/ and `info.php?page=help` (footer "Version 2.3.29, November 2026"); https://www.nco.ncep.noaa.gov/pmb/products/gfs/ (GDAS/GFS inventory list "Updated: 02/06/2024"); `.../gfs.t00z.pgrb2.0p25.anl.shtml` and `.../gfs.t00z.pgrb2.0p25.f003.shtml` (both "Last Updated: Wed Mar 17 2021"; the pages warn "Actual Parameters may Differ from Those Listed"); https://www.nco.ncep.noaa.gov/pmb/changes/ ; https://www.ncei.noaa.gov/products/weather-climate-models/global-forecast.
  - ECMWF: https://www.ecmwf.int/en/forecasts/datasets/open-data ("New from 20 October 2026" section); https://confluence.ecmwf.int/display/DAC/ECMWF+open+data%3A+real-time+forecasts+from+IFS+and+AIFS (last updated 2026-11-11); https://confluence.ecmwf.int/display/DAC/Dissemination+schedule (last updated 2026-12-10); https://www.ecmwf.int/en/forecasts/accessing-forecasts/licences-available.
  - ERA5: https://github.com/google-research/arco-era5 (README); https://cds.climate.copernicus.eu/datasets/reanalysis-era5-pressure-levels (update date 2026-12-16) and `.../reanalysis-era5-single-levels-timeseries` (update date 2026-12-15); https://confluence.ecmwf.int/display/CKB/ERA5%3A+data+documentation (last modified 2026-12-15; its last part was not read); https://earthdatahub.destine.eu/collections/era5 ; https://weatherbench2.readthedocs.io/en/latest/data-guide.html ; https://cds.climate.copernicus.eu/how-to-api.
  - BOM: http://reg.bom.gov.au/other/charges.shtml (FY 2026/27, generated 2026-12-16); http://reg.bom.gov.au/other/copyright.shtml ; ACCESS-C NWP Data User Guide v2.0, updated 2025-07-01 (http://reg.bom.gov.au/catalogue/Bureau_of_Meteorology_ACCESS-C_user_guide.pdf, read in full). https://registry.opendata.aws/australian-bureau-of-meteorology-barra-2/ ; https://opus.nci.org.au/spaces/NDP/pages/264241166/BOM+BARRA2+ob53 (last updated 2026-10-30); BARRA2 parameter descriptions https://opus.nci.org.au/x/n4IlF (last updated 2026-08-25; partly read).
  - **Not readable (not retried):** bom.gov.au pages (HTTP 403: about_access, NWPData, data-feeds, copyright, reanalysis project page); data.gov.au BARRA2 record (403); NCI Known Issues and FAQ pages (not read); ECMWF Terms of Use (exact attribution wording); CDS queue limits (not on the pages read).

### N2. Stage 2 requirements matrix (2026-12-03 decisions 1-4)
Classes are only stated where an approved record gives them. All other classes are **PROPOSED for Fabian's decision** (N7, D1); nothing is reclassified or dropped. [2026-12-16 (later): Fabian approved every PROPOSED class below as proposed (D1, N10). The classes guide provider selection only.] "Uses" lists actual consumers (local code, VERIFIED) and approved designs (KNOWN). "Sourcing": D = direct, Dv = scientifically derived, C = complementary.

| Variable (Altura definition) | Class | Basis of class | Uses (consumer) | Sourcing |
|---|---|---|---|---|
| 10 m wind speed and direction, flying window mean (km/h, °) | PROPOSED essential | live launch-wind and launch-direction rules; valley-wind override | rules `launch_wind`, `direction` (`rules.py` `_window_features`); corrections (`wind_speed_10m`, multiplicative); Creo `wind10`; shear | D (models; BOM; Mystic) |
| 10 m gust, window max (km/h) | PROPOSED preferred | live acro gust rule (v3.1); no XC gust rule since v3.1; the approved acro design has no standalone gust | rules acro `gusts`; corrections (`wind_gusts_10m`); Creo `gust` | D; definitions differ (N3) |
| 2 m temperature (°C) | PROPOSED essential (as cloud-base input) | input of the cloud-base derivation | cloud base, ceiling, thermals; corrections; Creo `temp` | D |
| 2 m dew point (°C) | PROPOSED essential (as cloud-base input) | as above | cloud base; corrections; Creo `dew_point` | D, or Dv from RH (Magnus, L3) |
| **Cloud base** (m AGL, then ASL) | **Essential** | DECISIONS 2026-12-03 decision 2 | XC `cloud_base`, `ceiling`; acro `height`; acro-window climb; thermal depth fallback; Creo | Today **Dv**: 125 m/°C × (T − Td) at 2 m (`rules.yaml` `estimates`). Direct model diagnostics exist (N3); none is validated |
| Shortwave radiation, the rules' "sunshine" (W/m², hour mean) | PROPOSED essential | sole energy input of the thermal estimate (fixed 0.30 heat fraction) | XC `thermals`, acro `strong_thermals`, acro window, valley wind | D (models); satellite C (Test 5) |
| Sunshine duration (s/h) | Not used by any consumer (VERIFIED: no code reads it) | — | none; the word "sunshine" in `rules.yaml` means shortwave radiation | D where offered |
| Boundary-layer height (m AGL) | **Preferred** | decision 2 | thermal depth (`uses_mixing_height: true`), ceiling cap; fallback without it exists (equivalence unverified, DECISIONS 2026-12-03) | D (model diagnostic only; no observation) |
| Precipitation, window total (mm) | **Essential** (safety) | TODO 25: existing safety information essential; shared rain no-go | rules `rain`; Creo `rain` | D; stations |
| CAPE (J/kg) | **Essential** (safety) | as above; shared CAPE limit | rules `cape`; Creo | D (definitions differ: N3) |
| Wind 850 hPa speed and direction (km/h, °) | **Essential** (safety) | strong-southerly no-go (`unflyable_min_850_kmh`) | XC/acro `wind_850`; no-go; shear; fronts (direction); Creo `wind850` | D |
| Wind 900 and 800 hPa (km/h, °) | PROPOSED preferred | approved acro design (DECISIONS 2026-12-06) averages 900/850/800; not implemented (TODO 31) | design only; collected in the archive | D (GFS, ICON only; N3) |
| Wind 700 hPa | PROPOSED supplementary | computed (`w700`) but scores nothing; Creo feature | Creo `wind700` | D |
| Temperature 850 hPa | PROPOSED supplementary | front detection is information only | `fronts.py` | D |
| Temperature 700 hPa, geopotential heights 900-700 hPa | PROPOSED supplementary | collected, no consumer (VERIFIED: no reader in `rules.py`, `creo.py`, `fronts.py`) | archive only; candidate profiles (2026-12-03) | D |
| MSLP (hPa); surface pressure kept separate (2026-12-03) | PROPOSED supplementary | fronts (information only); corrections | `fronts.py`; corrections (`press_msl`) | D |
| Low/mid/high cloud cover (%) | PROPOSED supplementary | no rule uses them | Creo features | D; layer definitions differ (L4b) |
| CIN, lifted index | PROPOSED supplementary | collected, no consumer | archive only | D (absent for ICON and ECMWF 0.25°) |
| Sensible/latent heat flux; profile T/RH aloft | Candidate, unclassified | 2026-12-03 "investigate as candidates" | none | D (GFS, ACCESS-C, ERA5; BARRA-C2 local files have none) |

Observation-side priorities (decision 4): direct measurements first. **VERIFIED (local):** Mystic code 1234 (10-minute bins, wind, gust, temperature under SPEC §1.4 rules) and six BOM stations (wind, gust, temperature, dew point, MSLP, rain) measure only near-surface variables. **No local direct measurement** exists for cloud base, boundary-layer height, radiation, CAPE or any pressure-level variable (KNOWN, L9). Candidate observation-derived references for those are in N7 (Tests 5 and 7).

### N3. Provider capability and definitions per variable (VERIFIED unless labelled)
Units are as delivered by the provider; Altura's Open-Meteo request asks for km/h (`rawfetch.py`). "Instant" = value at the stamp.

| Variable | Open-Meteo GFS / ICON / ECMWF (operational, as collected) | BARRA-C2 (4.4 km) | ERA5 (0.25°) | NOAA GFS 0.25° direct | ACCESS-C APS4 (1.5 km) | ECMWF open data |
|---|---|---|---|---|---|---|
| 10 m wind | instant, km/h | `uas`/`vas` m/s, instant HH:00 (local, E3) | `10u`/`10v` m/s instant | UGRD/VGRD 10 m, forecast steps only (not in `anl`) | 10 m u/v and hourly averages | 10u/10v |
| Gust | GFS, ICON: "maximum of the preceding hour"; **ECMWF: "maximum of the preceding 3 hours"** (ecmwf-api page) | `wsgs`: max of 3-second wind "within each timestep" (NCI parameter page); period of the hourly value not stated, local files have no `cell_methods` (E3) | `10fg` maximum 3-second gust "since the last postprocessing" (ECMWF parameter database, VERIFIED N11.4); the ERA5 post-processing period (hour ending at the stamp?) UNKNOWN; `i10fg` instantaneous | GUST surface, instant at the step; averaging not stated | "10m wind gust" (0-2-22), instantaneous at the step; definition UNKNOWN (sample, N11.3) | `10fg` (IFS only) |
| 2 m T / dew point | instant, °C | `tas` K instant; `hurs` % (dew point derived, L3) | `2t`, `2d` K | TMP/DPT 2 m (steps only) | screen T, screen dew point | 2t, 2d |
| Cloud base | **not offered** for GFS or ECMWF; ICON lists "Convective Cloud Base" (not in Altura's request) | no cloud-base variable in the local 20; hourly `MLLCL` on AWS: "Lifting Condensation Level Height AGL for Mixed-Layer Parcel", m (file attributes, VERIFIED N11.4; mixed-layer depth UNKNOWN) | `cbh` m above the surface, base of the lowest cloud layer at the stamp, fog excluded, missing without cloud (parameter database and ARCO chunk, VERIFIED N11.4; analysis or forecast origin UNKNOWN) | "cloud ceiling HGT"; PRES at low/mid/high/convective cloud bottom (f003 inventory) | none (not in the sample, N11.3) | **none** (no `cbh`) |
| Shortwave | W/m², preceding-hour mean | `rsds` W/m², hour mean stamped HH:30 (E3) | `ssrd` J/m², accumulated over the hour ending at the stamp (E3) | DSWRF, average from the 6-hourly reset (0-N h; L3 method) | downward shortwave, 1-hour mean (sample, N11.3) | ssrd |
| Sunshine duration | offered (GFS, ICON, ECMWF); not requested | not found | not in the pages read | not offered | not listed | not listed |
| Boundary-layer height | **GFS only** (ICON absent; ECMWF 0.25° absent, "only available for IFS HRES") | `zmla` m, instant HH:00 (E3) | `blh` m | HPBL m (L6) | PBL height (0-3-18), m (sample, N11.3) | **none** |
| Precipitation | mm, preceding-hour sum | `pr` kg m⁻² s⁻¹ hour mean HH:30 | `tp` m, hour ending (E3) | APCP accumulation from the reset | accumulated precipitation | tp |
| CAPE | J/kg instant (all three; parcel definitions not stated) | `CAPE`, no `cell_methods` | `cape` | surface and 180-0 hPa CAPE | **none** (not in the sample, N11.3) | **mucape only** (most-unstable) |
| CIN / lifted index | GFS only | `CIN` positive magnitude, masked (L4g) | `cin` (provider capability, M3) | CIN, LFTX, 4LFTX | not listed | **none** |
| 900 / 800 hPa wind | GFS, ICON yes; **ECMWF no** (levels 1000, 925, 850, 700 ...) | provider has both (levels 1000-10 hPa incl. 900, 800; NCI ob53 page; hourly `ua`/`va`/`ta` 900 and 800 VERIFIED on AWS, N11.4); **local files 850 and 700 only** | both (37 levels) | both, in `anl` and forecasts | u at 33 levels 10-985 hPa **incl. 900 and 800** (full product sample, N11.3); free NetCDF sample 200-850 only | **none** (1000, 925, 850, 700 ...) |
| Pressure-level grid | GFS pressure levels 0.25° vs surface 0.11° (~13 km); ICON: Australia gets ICON Global 13 km only (INFERRED from the coverage text) | 0.04° | 0.25° | 0.25° | ~1.5 km; pressure levels interpolated from hybrid height (guide) | 0.25° and, from 2026-10-20, 0.1° |
| MSLP / surface pressure | both offered | `psl` instant | `msl`, `sp` | PRMSL (in `anl`), PRES surface | both | msl, sp |
| Heat fluxes | GFS: names appear only in a flattened availability table (**unresolved**) | none local | provider capability (M3) | SHTFL/LHTFL, 0-3 h average | sensible and latent, averaged | not listed |

Notes:
- **Gust (new definitional finding):** the operational blend averages hourly gusts from GFS and ICON (preceding-hour maximum) with ECMWF (preceding 3-hour maximum, as Open-Meteo documents it). They are not the same statistic. The acro gust rule and the gust correction consume this blend. Nothing is changed (N6, Test 8).
- **ECMWF 9 km (`ecmwf_ifs`, IFS HRES):** Open-Meteo offers it with "native dew point, direct radiation, visibility, showers and boundary layer height, but no pressure-level fields". The page says ECMWF "transitioned to open-data on 1st October 2025". KNOWN: the local `ecmwf_ifs` history carries boundary-layer height and CIN (`coverage_register.py`). It is **not** the 0.25° product Altura collects. Using it would be a source change (not proposed).
- **ICON grid change (VERIFIED, dwd-api page):** "On 30 November 2026, dwd_icon_global ... switched from regular latitude-longitude grids to native ICON grids." INFERRED: it falls in the period of ICON values changing under an unchanged label (2026-11-30 to 12-02; A1, J3), so it is a possible explanation. This is unconfirmed: the fingerprints alone cannot separate it from a run change.

### N4. Stage 6: operational providers (primary-source facts)

| Product | Resolution / steps | Runs; provider timing (VERIFIED) | Altura receipt (KNOWN) | Archive | Run identification | Fallback / access |
|---|---|---|---|---|---|---|
| Open-Meteo `gfs_seamless` | GFS 0.11° surface, 0.25° pressure levels; hourly to 120 h, then 3-hourly; 16 days; outside North America "only GFS is used" | every 6 h; no per-model delay stated on the docs | label delay median 6.16 h, max 8.00 h (REPORT_v2 §4.1); no receipt-gated evidence yet (TODO 38) | Historical Forecast API from 2021-03-23 (first hours of each run stitched; pressure levels incl. 900/800); Previous Runs from 2024 (surface lists only); Single Runs from 2026-04-02 | forecast response carries **no run time**; the model metadata gives `last_run_initialisation_time` and `last_run_availability_time` ("when the data is actually accessible on the API server"; wait 10 min); servers are "eventually consistent" | no documented fallback; KNOWN: stale runs served (2026-12-02) and `daily_forecast.fill` substitutes the other models' mean |
| Open-Meteo `icon_seamless` | Australia: ICON Global 13 km; hourly to 78 h, then 3-hourly; 7.5 days | every 6 h | median 4.28 h, max 7.92 h | Historical Forecast from 2022-11-24; Single Runs from 2026-04-02 | as above | as above |
| Open-Meteo `ecmwf_ifs025` | 0.25°; 15 days | every 6 h | median 7.71 h, max 8.69 h; one stale 00Z (2026-12-02) | Historical Forecast IFS 0.25° from 2024-02-03 | as above | as above |
| Open-Meteo Single Runs | full horizon of one run; `run=` ISO time | "at most one run per model every three hours"; IFS HRES from 2024-03-14, "most models" from 2026-04-02 | none (KNOWN: local files have no receipts, M4) | the archive itself | explicit run; "Runs that are not available will return an error" (no fallback) | pressure levels listed: 1000, 925, 850, 700 ... (**900/800 not listed**; whether per model is not stated); free tier included (non-commercial), "API Standard" excluded, Professional included (pricing table; the FAQ says historical APIs need Professional) |
| NOAA GFS direct (AWS `noaa-gfs-bdp-pds`, NOMADS) | 0.25° (f003 inventory as above) | 4 cycles; KNOWN provider publication 3.49-5.80 h (REPORT_v2 §4.1), AWS median 3.6 h (DECISIONS 2026-12-06, reported) | not collected operationally | AWS: VERIFIED (local) objects from 2025-10-26 were retrievable in 2026-12 (manifest); 2021/2022 start REPORTED only. NOMADS: "up to a month". NCEI: 0.5° GFS-ANL from 2007, 1° from 2004 | cycle in the path (`gfs.YYYYMMDD/HH`): identity by construction (INFERRED) | AWS: "No AWS account required"; NOMADS grib filter; NOMADS rate limit not on the pages read (120/min is a 2021 report) |
| GFS v17 | — | NCO change list: no GFS v17 notice in 2025-2026; last GFS change v16.3 (2022-11-29) | — | — | — | the 2026-12-06 "proposed for October 2026" (finding f): no evidence it was implemented (absence on one page, not proof) |
| ECMWF open data (direct) | IFS 0.25° and 0.1° (from 2026-10-20, "produced from the same high-resolution (~9 km) forecast"); AIFS 0.25° | 00/06/12/18; 00Z fc steps 0-90 disseminated 05:45-06:12 UTC (full catalogue schedule); open 0.25° "at the end of the real-time dissemination schedule"; 0.1° "about two hours after" | not collected | portal "most recent 12 forecast runs" (2-3 days) vs "approximately 4 days" (conflict); cloud mirrors "kept much longer" (no duration) | date/run in the path (INFERRED) | 500-2000 simultaneous connections (portal-wide); mirrors AWS, Azure, Google |
| BOM ACCESS-C (APS4, "ACCESS-C4") | ~1.5 km; hourly; 00/06/12Z to +36 h, 18Z to +42 h | Vic/Tas domain 139.000-151.001° E, 46.000-32.999° S (**covers Mystic**); Vic/Tas "complete" 02:25, 08:25, 14:25, 20:25 UTC | not collected | "real-time data only"; history via Climate and Ocean Data Services (not assessed) | base time in the file name | Registered User cloud FTP/SFTP only; paid (N5) |

INFERRED, ACCESS-C: the 06Z run (complete 08:25 UTC, 19:25 AEDT on D−1) covers day D's window and arrives before the 21:00 headline cut-off. The 36-42 h range cannot supply days 2-6, so ACCESS-C could only be a day-ahead complement. CAPE and cloud base are not in its single-level list.

### N5. Costs, licences and access (VERIFIED unless labelled; Australian dollars from the BOM catalogue)

| Provider | Cost | Licence and attribution | Limits | Registration |
|---|---|---|---|---|
| Open-Meteo, free | 0 | data CC BY 4.0: "give appropriate credit, provide a link to the licence"; "include a link next to any location Open-Meteo data are displayed" | 600/min, 5,000/h, 10,000/day, 300,000/month; "applied by IP addresses and application"; >10 variables or >2 weeks per location count as fractional extra calls; counting for several locations in one request **not stated**; no uptime guarantee | none; **non-commercial only**: "Websites or apps that have subscriptions or display advertisements" are commercial |
| Open-Meteo, paid | Standard 1M, Professional 5M, Enterprise 50M+ calls/month; **prices not shown** (UNKNOWN) | commercial licence; 99.9 % uptime **target** | Single Runs and historical APIs: Professional or higher | Stripe subscription |
| NOAA GFS / GDAS | 0 | "open to the public and can be used as desired"; attribution requested; no implied endorsement | NOMADS limit not on the pages read | none (AWS anonymous) |
| ECMWF open data | 0 for the open subset; Service Agreements for tailored delivery or archive (charges on the pricing page, not read) | CC BY 4.0 plus ECMWF Terms of Use; "may be redistributed and used commercially, subject to appropriate attribution"; exact wording UNKNOWN | 500-2000 simultaneous connections | none |
| ERA5 (CDS) | 0 | CC BY (CDS pages); DOI per dataset | queue limits not found (UNKNOWN); KNOWN: one queued request per account (SPEC.md §2.3, `fetch_era5.py`; the former CLAUDE.md carried the same statement) | CDS account and licence acceptance |
| ARCO-ERA5 (Google) | 0 to read anonymously; egress terms not stated (UNKNOWN) | Copernicus licence; "This is not an official Google product" | — | none |
| BARRA2 | 0 | CC BY 4.0 (AWS registry and NCI); cite Su et al. (2025), https://doi.org/10.1071/ES25032 ; "has not been fully evaluated" | — | AWS `bom-opendata-climate/BARRA2/` anonymous; NCI project ob53 needs registration |
| BOM ACCESS-C | establishment 1,335 (once), annual registration 1,282, IDBY0023 surface 6,019 or IDBY0003 3D 16,047 (FY 2026/27, GST incl.; "annual" inferred from the table heading); single-domain Vic/Tas codes (IDY25400/IDY25420) not priced in the catalogue (UNKNOWN). INFERRED first year 8,636 (surface) or 18,664 (3D) | **UNKNOWN** for Registered User data; the copyright page's default for content without stated terms is personal or internal use, "You must not ... use it for any commercial purpose" | real-time only | Registered User |

**Altura volumes (VERIFIED local, 2026-12-16):**
- Forecast archive: 114 files, 14 MB, about 120 KB per collection; two collections a day, about 90 MB a year (INFERRED).
- Open-Meteo usage: one request per model per collection, 7 points, 29 variables, 7 days (`rawfetch.py`). **INFERRED** about 20 call-equivalents per request if each location counts separately (the multi-location rule is not stated), so about 120 a day at two collections, about 1 % of the free daily limit.
- GFS reference: 1,152 byte-range subsets, 37.3 GB transferred (about 259 MB per cycle, global fields) from source files totalling 596 GB (about 4.1 GB per cycle); regional NetCDF 1.6 GB (about 11 MB per cycle). **INFERRED:** 2022-01-01 to 2026-12 is about 7,300 cycles, so about 1.9 TB transferred and 80 GB stored. This matches the earlier one-cycle estimate (B), now based on 144 cycles; equality of the 144-cycle field set (27/36/40 fields, L2) with the approved list (B) was not checked.
- BARRA-C2 1.1 GB (20 variables, 3 boxes, 223 months); ERA5 recent 268 MB for 25 days of 13 single-level variables.

**Shared dependencies (INFERRED):**
- All three operational models come through Open-Meteo: one API, one metadata system, one licence and one rate limit. A provider outage or a terms change affects all three at once.
- BARRA-C2 is a downscaling within BARRA2, whose regional systems use ERA5 (RE2 "generated with ERA5 perturbations"; M3). BARRA and ERA5 are therefore not independent references, and both probably assimilate BOM station data (L9).
- Open-Meteo ECMWF and ECMWF open data are the same upstream; Open-Meteo GFS and NOAA GFS are the same model with different processing.

**Attribution in Altura (VERIFIED local):** the dashboard text says "Forecast data: Open-Meteo." with no link and no licence link (`render.py:183`). INFERRED: this falls short of the CC BY 4.0 and Open-Meteo link requirements. The dashboard is suspended. A correction is a dashboard change needing approval (N6).

**Commercial use (decision required, N7 D2):** the logbook plans a subscription (TODO 5, decision 14.3). INFERRED: if Altura forecasts become part of a paid or advertised product, the Open-Meteo free tier is not permitted (terms above), and ACCESS-C terms are unknown.

### N6. Conflicts and records: resolved, updated, still open
1. **M8.6 (unsourced ERA5 claim): RESOLVED.** WeatherBench2's 13-level ERA5 subset lacks 900 and 800 hPa (levels 50-1000 without them). ERA5 itself (37 levels) and Google ARCO-ERA5 `full_37` include both. ECMWF open data and Open-Meteo ECMWF also lack them.
2. **M8.1 (Stage 2 matrix short of the specification): PARTLY RESOLVED** by N2-N3 (classes where approved, sourcing, units, time and height references, sources, cloud base and sunshine rows). Open: Fabian's decision on the proposed classes (D1); the unverified (summary) cells; no validated cloud-base method or reference (Test 7). [2026-12-16: D1 and D4 decided (N10); still open: the (summary) cells and Test 7.] [2026-12-16 (later): the (summary) cells are resolved or recorded as UNKNOWN, and the Test 7 method is specified (N11); Test 7 is not run.]
3. **M8.3 GFS latency:** unchanged; Open-Meteo documents no per-model delay, and its metadata `last_run_availability_time` is what `model_runs/log.csv` records as `available_utc` (VERIFIED local: column `available_utc`; source `wait_for_models.py`, `meta.json`). It is provider-reported availability, not Altura receipt.
4. **M8.2 GFS role, M8.4, M8.5:** not resolvable by documentation; unchanged. M8.2 needs Fabian's decision (D3). [2026-12-16: M8.2 resolved by D3 (N10): GFS is a complementary historical reference; the 2026-12-06 wording is superseded and kept as history.]
5. [RESOLVED 2026-12-16 by Test 6a, N9: the 0.25° analysis file does not exist on NOMADS; the NCO inventory is outdated.] **New, GDAS 0.25° analysis file:** DECISIONS 2026-12-06 finding (c) reported "GDAS has no 0.25 degree analysis file". The NCO GDAS inventory (updated 2024-02-06) lists `gdas.tCCz.pgrb2.0p25.anl` and `.fFFF` (000-009), and NOMADS offers a "GDAS 0.25" grib filter. **OPEN**: the documentation says the file exists; the earlier investigation reported it absent on the server. A directory listing would settle it (Test 6a).
6. **New, AWS GFS archive depth:** NCEI describes a "trailing 30-day window" for NODD 0.25° GFS. VERIFIED local: AWS `noaa-gfs-bdp-pds` served cycles from 2025-10-26 in December 2026. INFERRED: the NCEI statement does not describe that bucket's depth. The 2021/2022 start stays REPORTED (L9: completeness from 2022 unverified).
7. **New, gust definitions differ between models** (N3 note). Test 8 done (N9): ECMWF hourly gusts are interpolated, not 3-hour blocks; ICON repeats in 3-hour blocks beyond 78 h. Recorded limitation; no change.
8. **New, GFS v17:** no evidence of implementation on the NCO change list (N4).
9. **New, documentation conflicts at the providers (recorded, not resolvable here):** ECMWF open-data retention (2-3 days vs about 4 days) and 06/18Z step range (144 h vs 90 h); Open-Meteo pricing table (Standard excludes historical/Single Runs) vs FAQ (Professional required); Open-Meteo Historical Forecast IFS HRES start (table 2017, text 2021-2022).
10. **M5/M6 statements now verified:** Open-Meteo GFS resolution (0.11° surface, 0.25° pressure levels); ICON 13 km for Australia (INFERRED); ECMWF 0.25° (M4 table). ERA5T "about 5 days" (CDS), final ERA5 overwrites ERA5T "about two months after the month" (CKB) and can differ (documented cases 2021 and 2024). BARRA2 "updated to present, 3-4 months behind" (NCI, 2026-10-30), consistent with local holdings ending 2026-07. "BARRA-C2 4.4 km": VERIFIED. ERA5-Land and Himawari were not researched (out of scope; Test 5 deferred).
11. **Historical decisions unchanged:** DECISIONS 2026-12-06 findings (a)-(h) stay as recorded history; items 5, 6 and 8 above qualify (c), (g) and (f) without replacing them.

### N7. Decisions required and validation programme

**Decisions required (Fabian; none taken here; D2 decided 2026-12-16, N9; D1, D3 and D4 decided 2026-12-16, N10):**
- **D1:** [DECIDED by Fabian 2026-12-16, N10: all PROPOSED classes approved; they guide provider selection only.] approve or amend the PROPOSED classes in N2 (10 m wind, 2 m T/Td, shortwave essential; gust and 900/800 hPa wind preferred; the rest supplementary or candidate).
- **D2:** [DECIDED by Fabian 2026-12-16, N9: free providers during development and initial non-commercial operation; paid selection deferred to commercial launch.] Commercial intent. Whether Altura's forecasts will be part of a paid or advertised product, and when; this decides the Open-Meteo tier and the licence needed for any BOM product.
- **D3:** [DECIDED by Fabian 2026-12-16, N10: GFS stays a complementary historical reference; learning use needs evidence and separate approval; no further GDAS work.] the GFS role wording (M8.2): "preferred candidate for recent learning" (2026-12-06) or "complementary reference" (2026-12-16) as the current direction.
- **D4:** [DECIDED by Fabian 2026-12-16, N10: existing calculation retained; validation to be investigated with existing pilot flight data; method unresolved.] the cloud-base reference to validate against (Test 7). No local direct measurement exists.

**Validation programme (PROPOSED; none executed; each needs approval before it runs):**

| Test | Question | Existing evidence | Minimum data and method | Proposed acceptance (justification) | Depends on / when |
|---|---|---|---|---|---|
| 2 Run identity | Does a capture's data equal one identifiable run? | labels only (J3); fingerprints show changes under one label | 10 days × 3 models × the runs a capture used: request the same run through Single Runs and compare every shared variable, point and hour with the receipt-recorded capture | identity confirmed for a capture if all shared values are equal to the response precision (same run and grid should be identical by construction); any difference = not confirmed | server and collection activation (receipts), approval; free tier only while non-commercial (D2); 900/800 hPa may not be checkable (N4) |
| 3 Availability | When does each model's run actually reach Altura? | label delays (REPORT_v2 §4); provider `available_utc` logged | ≥ 30 days of receipt-recorded captures at the release times; per model: run label, `available_utc`, receipt, fingerprint | per-model delay = a high percentile of receipt − run start, chosen and fixed before computing; the headline cut-off applies only to data received before 21:00 local D−1 | collection activation (server; TODO 40), approval; serves TODO 26, 38 |
| 4 ERA5 delivery | Is ARCO-ERA5 numerically the same as CDS ERA5, including 900/800 hPa and ERA5T handling? | levels verified (N6.1); the deferred D6 sample | 2026-11-22/23, u, v, t at 900/850/800/700 and the 13 single-level variables, the usual area, from both routes (about 11-22 MB per route for the pressure part, D6) | equality to GRIB packing precision on every value; same `expver`/ERA5T flag; else not equivalent | approval (a download); bulk ERA5 still awaits the server (TODO 24) |
| 5 Satellite radiation | Independent radiation reference | none local | deferred (M5) | — | an objective first; Open-Meteo satellite radiation API is free non-commercially, Professional commercially |
| 6a GDAS files | Does a 0.25° GDAS analysis exist, and with which fields? | conflicting (N6.5) | read the NOMADS GDAS directory listing and one `.idx` inventory (no GRIB data) | the file and its field list are seen | approval for the live listing; can be done now |
| 6b GDAS value | Does GDAS add information beyond GFS? | INFERRED low: same model and assimilation, later data cut-off; its near-surface fields are also short forecasts | if 6a shows the file: 10 days GDAS `anl` vs GFS `anl` vs Mystic and BOM (L method) | GDAS better than GFS by more than the day-block bootstrap interval on the safety and cloud-base inputs, else drop | 6a; NOMADS keeps only about a month; approval (download) |
| 7 Cloud base | Which cloud-base method fits observations at Mystic? | none; method today is Espy 125 m/°C | candidates: Espy (all models), GFS cloud-bottom pressure / ceiling, ICON convective cloud base, ERA5 `cbh`, BARRA `MLLCL`; reference to be decided (D4: e.g. airport ceilometers, IGC climb tops as a lower bound only) | fixed before the test, on matched days | D4; data availability; approval. Essential variable, highest scientific priority |
| 8 Gust definition | Is the Open-Meteo ECMWF hourly gust a 3-hour maximum in Altura's archive? | documentation (N3) | existing local archive only: test whether ECMWF hourly gusts repeat in 3-hour blocks against GFS and ICON | the documented definition is confirmed or refuted; any methodology change is separate | approval for a read-only local check; can be done now |
| 9 ACCESS-C suitability | Are its fields and pressure levels adequate for the rules? | guide v2.0 | the free BOM sample files (ftp.bom.gov.au/register/sample/access) | the required fields, 850/900/800 hPa and the Mystic cell present | approval (a sample download, no cost); skill test needs a paid subscription (D2, spending approval) |
| Skill and learning impact | Does any source improve unseen, time-gated forecasts or refits? | none (refit on hold) | receipts (Test 3), then the time-gated benchmark method | criteria fixed before the test (TODO 26, 30 practice) | server, receipts, approval; refit work on hold (TODO 15) |

Can be done now with approval and no download: 6a, 8 [both DONE 2026-12-16, N9; 6b not recommended]. Need a small download: 4, 6b, 9. Need the server and collection activation: 2, 3 and the skill tests. Need a decision first: 7 (D4), 5. [2026-12-16: D4 decided (N10); Test 7 now needs a validation method using existing pilot flight data, then approval. Test 5 still needs an objective. 6b is not planned (D3).] [2026-12-16 (later): Test 4 (single levels) and Test 9 done; Test 7 method specified, not run (N11).]

### N8. Status of TODO 25 after this record
- **Done (documentation):** the Stage 2 matrix to the specification, except for the decisions in N7; source confirmation of the M3-M4 provider facts (N3-N4); primary/backup costs and licences (N5), with prices for Open-Meteo paid plans and ACCESS-C licence terms UNKNOWN; GDAS and alternative-provider desk facts (N4, N6).
- **Not done:** Tests 2-9 and the skill tests (none run); decisions D1-D4; final provider validation. TODO 25 stays OPEN. [2026-12-16 (later): Tests 6a and 8 done (N9); D1-D4 decided (N9, N10); remaining work in N10.]
- **No repository code, configuration, data, source table or dataset was changed.** No file outside this repository was written except the page-reading tool's own temporary file (the ACCESS-C guide PDF, in the Claude Code session folder).

### N9. Fabian's provider decision, Test 6a (GDAS) and Test 8 (gust definitions) (2026-12-16; documentation and read-only checks; nothing downloaded or changed)

**Decision D2 (Fabian, 2026-12-16; resolves N7 D2):** Altura uses free weather providers during development and initial non-commercial operation. The long-term intention is a freemium product (free forecasts, paid premium features). Paid weather subscriptions and commercial provider selection are deferred until closer to commercial launch. Existing provider licence and access conditions are respected. Accuracy, reliability and getting Altura operational remain the immediate priorities.
- INFERRED consequence, for the deferred selection: under Open-Meteo's terms an app with subscriptions is commercial (N5), so a freemium launch would need a paid Open-Meteo plan or other providers whose free licences allow commercial use (NOAA, ECMWF open data, BARRA2 and ERA5 under CC BY). Nothing changes now.

**Test 6a: GDAS 0.25° availability (VERIFIED; NOMADS directory listings read 2026-12-16 by the page-reading tool; no data file opened):**
- `curl` from the laptop received HTTP 200 with an empty body from NOMADS (other NOAA pages answered normally); the listings were read through the page-reading tool instead.
- https://nomads.ncep.noaa.gov/pub/data/nccf/com/gfs/prod/ held `gdas.20261206` to `gdas.20261215` and `gfs.20261206` to `gfs.20261215` (10 days), plus `enkfgdas.20261214-15`. All four cycles (00, 06, 12, 18) were present for 2026-12-15.
- `gdas.20261215/00/atmos/` (complete listing): `pgrb2.0p25.f000` to `f009` with `.idx` (446-484 MB each); `pgrb2.1p00.anl` and `f000` to `f009`; `sfluxgrbf000/003/006/009.grib2` (3-hourly, e.g. f003 284 MB); `atmanl.nc` (13 GB), `sfcanl.nc`, `atmfNNN.nc`, `sfcfNNN.nc`. **No `gdas.t00z.pgrb2.0p25.anl`.**
- For comparison, `gfs.20261215/00/atmos/` does hold `gfs.t00z.pgrb2.0p25.anl` (413 MB). Its later part was read only as a summary, which is irrelevant here.
- The NOMADS front page offers grib filters "GDAS" (`ds=fnl`) and "GDAS 0.25" (`ds=gdas_0p25`), and no GDAS surface-flux filter (only "GFS sflux").
- **Conclusion:** the 2026-12-06 report (no 0.25° GDAS analysis file, no GDAS surface-flux filter) is **confirmed** for the current server. The NCO inventory page (updated 2024-02-06) that lists `gdas.tCCz.pgrb2.0p25.anl` does not match the files produced now (INFERRED: outdated documentation). N6.5 is resolved. Limits: one cycle's directory was inspected; whether AWS or NCEI hold GDAS 0.25° history was not checked.
- **Further investigation is NOT justified (recommendation; Fabian decides):**
  - GDAS at 0.25° offers only forecast steps (f000-f009), the same kind of product as GFS f000; its analysis is 1.0° only.
  - KNOWN (L4f): at Mystic the GFS errors are dominated by terrain and representativeness (`f000` ≈ `f006`), so a later data cut-off (the usual GDAS difference; INFERRED, not verified here) is unlikely to change near-surface accuracy at this scale.
  - NOMADS keeps about 10 days, so any history would need a new collection or another archive (approval and storage).
  - Test 6b is therefore not recommended. GDAS stays a recorded comparison candidate (DECISIONS 2026-12-06) with no planned work.

**Test 8: gust definitions in the existing archive (VERIFIED local, read-only; all 114 `forecast_archive/` files, 2026-11-25 to 2026-12-15, 7 points, hours converted to UTC with each response's `utc_offset_seconds`, lead from the reported run label; temporary scripts outside the project, deleted after this record):**

| Model, lead | Next 3 hours share one value (by UTC block start) | 2 m temperature (control) |
|---|---|---|
| ECMWF 0.25°, 0-144 h | 0.6-0.8 % (n ≈ 32,000 per alignment) | 0.5 % |
| ECMWF 0.25°, > 144 h | 1.2-2.3 % | 0.0-0.1 % |
| GFS, 0-120 h | 1.6-2.2 % | 0.5-0.7 % |
| ICON, 0-78 h | 0.6-2.9 % | 0.3-0.4 % |
| **ICON, > 78 h** | **62.1 %** for the three hours ending at 03, 06, 09 ... UTC (other alignments 1.7 %) | 0.1 % |

- **ECMWF gusts do NOT repeat in 3-hour blocks.** The hourly values vary smoothly, like the interpolated temperature. The archive therefore can neither confirm nor refute Open-Meteo's documented "maximum of the preceding 3 hours".
  - INFERRED (from VERIFIED facts): ECMWF open data supplies `10fg` only at 3-hourly steps to 144 h, so each hourly ECMWF gust Altura receives is Open-Meteo's interpolation between 3-hour maxima, not an hourly maximum.
- **ICON beyond 78 h repeats in 3-hour blocks** (ICON Global is hourly to 78 h, then 3-hourly; N4): the value at each 3-hourly step is copied to the two hours before it. Up to 78 h, ICON gusts are hourly.
- **GFS gusts are hourly to 120 h.** Open-Meteo documents them as a preceding-hour maximum; NOAA's file inventory lists GFS `GUST` as a value at the forecast step (N3). The two descriptions differ; unresolved.
- **Magnitudes at Mystic, 11:00-16:00 local, lead 0-144 h (descriptive):** mean gust ECMWF 30.6, ICON 28.9, GFS 17.5 km/h; gust-to-wind ratio of the means 3.31, 2.91 and 2.15 (n ≈ 3,500 hours each). INFERRED: the ordering is consistent with ECMWF's longer gust period, but model gust schemes and terrain also differ, so the period cannot be separated out.
- **Consumers (VERIFIED in code):**
  - live acro `gusts` rule (limit 25, zero at 40 km/h; the window maximum, `rules.py` `_window_features`), in both scoring paths of `daily_forecast.py` (each model scored then averaged, and the blended hourly series scored once);
  - the acro-window hourly strip (per-hour scores averaged over models);
  - the gust correction (`corrections.py`, multiplicative per model and BOM station, against the hourly maximum of BOM half-hourly gusts);
  - Creo features (`gust`, `rule_gust`) and the dashboard text ("gusts to …").
  - No XC rule uses gusts (since v3.1). The approved acro design has no standalone gust rule (TODO 31, not implemented). The unpublished weighted blend already gives GFS gusts weight 0 (`model_weights.json`).
- **Could combining them mislead? Yes, in a limited way (INFERRED):**
  - The averaged gust mixes an interpolated 3-hour statistic (ECMWF), an hourly value (ICON to 78 h, GFS) and a backfilled 3-hour value (ICON beyond 78 h). It corresponds to no single defined quantity, and its level shifts with lead time and with which models are present (the models differ by up to 13 km/h on average at Mystic).
  - The acro gust threshold is hand-set and was not calibrated against any one definition.
  - The per-model gust corrections can absorb a steady ratio, but only at BOM stations and after enough days; Mystic corrections are learn-only.
  - Forecasting is suspended, so no current output is affected.
- **Recommendation:** no change now. Carry this as a recorded limitation into the acro implementation (TODO 31) and the reactivation validation (TODO 41): any gust-consuming rule, correction or Creo retraining should handle gusts per model and be checked against Mystic gust observations per model. No new TODO item.

### N10. Fabian's decisions D1, D3 and D4 (2026-12-16; documentation only; no code, configuration, methodology or safety change)

D2 is recorded in N9. These decisions resolve N7 D1, D3 and D4.

- **D1, variable classes:** every PROPOSED class in N2 is approved as proposed.
  - The classes guide weather-provider selection only.
  - They do not authorise reducing data collection, changing forecasting calculations, or removing or weakening any safety check.
- **D3, GFS:** NOAA GFS is retained as a complementary historical weather reference.
  - Any future use in the learning system needs evidence of improved performance under the approved validation methodology, then separate implementation approval.
  - No further GDAS investigation at present: Test 6b is not planned (N9).
  - This resolves M8.2. The 2026-12-06 wording ("preferred candidate for recent atmospheric learning") is superseded; the DECISIONS 2026-12-06 entry stays as history.
- **D4, cloud base:** the existing calculation (125 m/°C × (T − Td) at 2 m) is retained.
  - Its validation is to be investigated with existing pilot flight data. No cloud-base reporting requirement or feature is added to the pilot logbook.
  - Maximum flight altitude alone must not be treated as a verified cloud-base measurement.
  - The validation method is unresolved (Test 7). No calculation change is authorised.

**Remaining TODO 25 work after D1-D4 (PROPOSED tests; each needs approval before it runs):**
- **Needs the dedicated server and collection activation (TODO 40):**
  - Test 2, run identity (TODO 39);
  - Test 3, actual availability by run (TODO 26, 38);
  - operational skill and learning/refit impact tests.
- **Not server-dependent:**
  - Test 7, cloud-base validation: design a method using existing pilot flight data first (D4).
  - Test 4, ARCO-ERA5 equivalence (a small download).
  - Test 9, ACCESS-C sample files (a small free download).
  - Primary-source confirmation of the N3 cells marked "(summary)".
  - Test 5, satellite radiation (deferred until an objective is set).
- **Not planned:** Test 6b and further GDAS work (D3).
- **Last:** final provider validation.

[Update 2026-12-16 (later): Tests 4 and 9 done, the Test 7 method specified and the "(summary)" cells resolved; remaining work in N11.5.]

### N11. Pre-server research: Tests 7, 4 and 9 and the "(summary)" matrix cells (2026-12-16; read-only analysis of local data and about 100 MB of free samples; nothing implemented; no code, configuration, methodology or safety change)

Labels as in N1. Access date for every source below: 2026-12-16. All downloads went to the session scratch folder outside the project. They were deleted after this record was written, together with a temporary Python environment that held the Zarr chunk decoder (`numcodecs`; Altura's `.venv` was not changed). The record keeps the file names, sizes and request details needed to repeat each check. Flight data was read locally and is reported only as counts; no pilot identifier, track or name was written or sent anywhere.

**Downloads (total about 100 MB):**
- ARCO-ERA5: 18 single-level chunks (34 MB) and store metadata (0.13 MB).
- ACCESS-C samples: 63 MB in total:
  - five NetCDF files, 38 MB;
  - the surface GRIB2 file, 19.7 MB;
  - the first 5.8 MB of the pressure-level GRIB2 file, read with byte ranges.
- BARRA2 bucket listings and the first 256 KB of one file.
- One IEM station list and one Wyoming sounding page (under 0.3 MB).
- IEM rate-limited the METAR data requests and returned no rows ("Too many requests"); they were not retried further.

#### N11.1 Test 7: cloud-base validation with existing flight data (method only; NOT run)

**What the existing flight data contains (VERIFIED local, `data/igc_flights.sqlite` and the raw files):**
- Mystic: 481 IGC flights from 2 pilots on 234 days (2017-04-23 to 2026-02-16).
  - Fixes are recorded every second (median interval 1 s); only 2 flights are flagged low-rate.
  - The parser found 2,951 climbs (`igc_thermal`, kind `climb`) on 195 days; 154 days have 5 or more climbs.
  - Those 154 days by season: summer (Dec-Feb) 84, autumn (Mar-May) 51, spring (Sep-Nov) 17, winter (Jun-Aug) 2.
  - Only 23 days have flights from both pilots.
- XContest records (4,734 flights) have no tracks or altitudes, so they cannot help.
- **Altitude:**
  - The parser uses GPS altitude, falling back to pressure altitude (`igc.py` `_alt`).
  - Altitude reference in the file headers: 277 files declare GPS altitude relative to the geoid (`HFALG:GEO`), 4 give another GPS label, and 200 declare none.
  - 396 files also carry pressure altitude. Per flight, the median difference between GPS and pressure altitude has quartiles 0, 47 and 99 m.
- **Climb tops:** on days with 5 or more climbs, the spread between the highest and third-highest climb top has quartiles 81, 131 and 236 m. Tops cluster tightly on many days.
- **Parser defects (recorded in `design/pilot_logbook_architecture.md` 10.4; parser not to be modified; impact assessment not authorised, TODO 5):**
  - 2D (`V`) fixes can create false climbs. Mystic files hold 226 such fixes out of about 1.49 million (28 files), so the effect on climb tops is INFERRED to be small.
  - "Peak clipping on sparse tracks" barely applies, because tracks are 1 s.

**What the flight data can and cannot establish (INFERRED, from the facts above and basic meteorology):**
- **It can give a lower bound.** Under visual flight rules pilots climb in clear air, so the highest climb tops of a day are a lower bound on that day's cloud base. Rare cloud-edge climbs are the exception.
  - A formula cloud base clearly below that bound is wrong on that day.
  - This one-sided check is defensible without any cloud observation.
- **It does not measure cloud base.** A climb top equals cloud base only when cumulus formed and the climb was stopped by the cloud. Other reasons pilots stop climbing:
  - an inversion or the top of the boundary layer on blue days, where the condensation level is above the thermals;
  - the thermal weakening;
  - leaving early to glide on (XC tactics, racing, time of day);
  - airspace or regulatory limits: the airspace lower limit above Bright and the cloud clearance required of paragliders in Class G were not checked here (UNKNOWN; they could cap tops systematically);
  - comfort, cold or oxygen;
  - the pilots' skill and habits.
- **Telling a cloud-capped top from other stops (PROPOSED, unvalidated indicators):**
  1. Tops of several climbs, from both pilots where possible, cluster within about 150 m in the same 1-2 h. A cloud base is a nearly flat lid.
  2. The climb rate in the last part of the climb has not decayed: lift persisting up to the stop points to cloud, while a decay to 0 points to an inversion.
  3. Independent evidence that cumulus was present (below).
- **Measurement errors:**
  - GPS vertical error is roughly tens of metres (KNOWN order of magnitude).
  - Geoid and ellipsoid references are mixed or undeclared (200 files).
  - Pressure altitude is relative to a standard atmosphere, so it needs QNH and temperature corrections. Use GPS altitude.
  - The parser's thermal segmentation (climb threshold 0.3 m/s; despiking) affects where a "top" is read.
- **Selection bias:**
  - Only flyable days were flown, by 2 pilots, mostly in summer (2 winter days).
  - Better days are over-represented, and the days are not independent (same pilots and seasons).
  - Results describe the flown-day population only.
- **Confounding on the forecast side:**
  - `rules.py` computes cloud base as the 11:00-16:00 mean of 125 m/°C × (T − Td), using T and Td at the Mystic launch point. It is placed above the 797 m launch (`creo.py`: + launch height).
  - Thermals are fed by valley-floor air about 477 m lower, so the launch-level spread is not necessarily the convective parcel's. This could bias the formula independently of the 125 m/°C factor.
  - Forecast error in T and Td adds to formula error. Using analysis-like inputs (BARRA-C2) separates the formula from forecast skill.

**Free independent observations:**
- **Ceilometer reports, Wangaratta (BOM 94889) and Mount Hotham Airport (94905).**
  - VERIFIED local: the BOM feed collected since 2026-11-26 carries cloud text at these two stations ("Partly cloudy", "Mostly cloudy" …), in 402 and 533 rows. The other four stations have none.
  - Altura stores only the text (`collect_bom.py` `cloud`), not a base height. Whether the feed carries a base height is UNKNOWN (not checked; it would need a live request).
  - No flight overlaps this period yet.
- **Airport weather reports (METARs) archived by IEM, free.**
  - VERIFIED from the IEM station list: Wangaratta YWGT (70 km NW, 153 m) archived 2003-02-20 to 2022-11-13; Albury YMAY (77 km, 163 m) 1990 to 2022-11-14.
  - Mount Hotham YHOT is not in the archive.
  - Whether the archived YWGT reports carry cloud layers with base heights is UNKNOWN: the data request was rate-limited and not retried.
  - Overlap with flights: 40 of the 154 qualifying days fall before 2022-11-13.
  - A plains ceilometer 70 km away indicates whether cumulus formed regionally and its approximate base. It does not give the base over the ranges.
- **Radiosondes, University of Wyoming archive, free.**
  - VERIFIED: the Wagga Wagga (94910) 00 UTC sounding of 2025-01-15 is available with computed condensation-level indices (`LCLP`, `LCLT`, `LCLZ`).
  - It is 183 km away. It suits checking the 125 m/°C factor against a physically computed condensation level, not Mystic's base.
- **Models (not independent observations):**
  - ERA5 `cbh` and BARRA-C2 `MLLCL` (N11.4) can be compared, but they cannot validate.
  - Satellite cloud products were not researched; satellite work stays deferred (Test 5).

**Simplest reliable method (PROPOSED; Fabian approves before anything runs; no download for stage A):**
- **Stage A, lower-bound check:**
  - Days: the 154 Mystic days with 5 or more climbs.
  - Observed ceiling: the second-highest climb top between 11:00 and 16:00 (GPS altitude, ASL). The second-highest is robust to one bad fix.
  - Formula value: 797 m + the 11:00-16:00 mean of 125 m/°C × (T − Td) from the local BARRA-C2 files at the Mystic box (no download; 2008 to 2026-07 covers all 154 days).
  - Count the days where the formula is more than 150 m below the observed ceiling. The 150 m covers the GPS-versus-pressure spread (interquartile range up to about 100 m) plus GPS error.
  - Report that share with a day-block bootstrap 95 % interval.
  - Proposed acceptance, fixed before running: the formula passes the lower-bound check if the upper 95 % limit of the violation share is ≤ 15 %. Justification: a formula that regularly places cloud base below demonstrated clear-air climbs would wrongly penalise XC and acro scores through the cloud-base and height rules.
- **Stage B, two-sided, informative only:**
  - Days with stage A data plus independent cumulus evidence (YWGT METAR cloud with a base between 11:00 and 16:00) and the clustering indicator.
  - Report the formula value minus the observed ceiling, and the formula value minus the METAR base (converted to ASL), as medians with intervals.
  - n ≤ 40 days, so no pass/fail is proposed. Needs a free METAR download (small; rate-limited service; a few requests).
- **Optional:** compare the 125 m/°C factor with sounding condensation levels at Wagga Wagga on the same days (free, small).
- **Dependencies:**
  - Fabian's approval.
  - The method reads `igc_thermal` from the unmodified parser. Either accept the small 2D-fix share (above), or derive climb tops in the test from raw `A` fixes (read-only, temporary code); Fabian decides.
  - The parser impact assessment (TODO 5) is not a prerequisite for stage A, but its outcome would apply.
- **Not server-dependent.** Effort (estimate): stage A is a local half-day analysis.
- **Worth doing:** yes. Cloud base is essential (D1) and stage A costs nothing beyond local computation.

#### N11.2 Test 4: ARCO-ERA5 against official (CDS) ERA5

**Source:** Google ARCO-ERA5 analysis-ready store `gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3`, read anonymously over HTTPS (https://storage.googleapis.com/gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3/). README: https://github.com/google-research/arco-era5.

**Official comparison data (reused, unchanged):**
- `data/raw/era5/era5_single_2008_01.nc`: final ERA5, `expver` 0001.
- `data/raw/era5_recent/era5r_single_2026_11.nc`: ERA5T, `expver` 0005.
- Both CDS NetCDF, decoded by cfgrib/ecCodes 2.48 to float32, on a 0.25° grid, 20-50° S, 110-160° E.

**Store facts (VERIFIED, `.zmetadata` and README):**
- Global regular 0.25° grid (721 × 1440; latitude 90 to −90; longitude 0 to 359.75); hourly, time = hours since 1900-01-01.
- float32, Blosc-LZ4 compressed, 277 variables.
- 37 pressure levels from 1 to 1000 hPa, **including 900 and 800 hPa**.
- **No `expver` or other per-hour ERA5/ERA5T flag.** Only store attributes say which hours are final: on 2026-12-16 `valid_time_stop` = 2026-08-31 (final ERA5), `valid_time_stop_era5t` = 2026-12-10 (ERA5T), `last_updated` = 2026-12-16 02:44 UTC.
- README: final ERA5 is updated monthly (around the 9th) with a 3-month delay; ERA5T arrives about a week behind. The raw data come from CDS (`weather-dl`).
- Licence: Copernicus (N5).
- Chunks are one hour × whole globe × (all 37 levels for pressure-level variables). Measured compressed sizes:
  - single-level: 1.2-2.3 MB per variable-hour;
  - `temperature`: 71.8 MB per hour; `u_component_of_wind`: 85.0 MB per hour.

**Comparison (VERIFIED; 34 fields, 24,321 grid points each; grids matched point for point):**
- 2008-01-15 00 and 06 UTC, `msl` and `tcwv` (final ERA5): every point within 0.078 Pa (`msl`; packing step 0.25 Pa) and 0.00056 kg/m² (`tcwv`; step 0.00195). Means 0.038 Pa and 0.00028 kg/m².
- 2026-11-20 03 UTC, 13 variables (ERA5T in both copies):
  - **bit-identical:** `u10`, `v10`, `cape`, `tcc`, `lcc`, `mcc`, `hcc`, `ssrd`, `tp`;
  - **uniform offsets:** `t2m` +0.000122 K (1/16 of the 0.00195 K packing step), `d2m` +0.000244 K, `sp` +0.047 Pa (step 1 Pa);
  - `blh`: at most 3 × 10⁻⁵ m.
- Accumulations (`ssrd`, `tp`) match the same valid hour; one hour earlier or later gives large differences. So both define them as the accumulation over the hour ending at the stamp.
- No missing values in either copy over the area. Global missing values: none, except `cbh`, which is missing where there is no cloud (13.7 % of the globe at that hour; N11.4).

**Interpretation:**
- INFERRED: every difference is a decoding or representation difference: under half a packing step, and constant offsets point to different decoding arithmetic. No difference in the weather data was found.
- Limits of the check:
  - Pressure levels were not compared (no official pressure-level ERA5 exists locally).
  - A final-versus-ERA5T comparison of the same hour was impossible: November 2026 is ERA5T in both copies, and final data is expected around February 2027 (CDS) or March 2027 (ARCO).
  - The sample is 3 hours on 2 days.

**Efficiency for Altura (INFERRED from the measured chunk sizes):**
- Any ARCO read downloads the global field. The 13 single-level variables, hourly for one year, would transfer about 13 × 8,760 × 1.8 MB ≈ 200 GB to keep a few GB of regional data.
- u, v and t, hourly for one year: about 3 × 8,760 × 80 MB ≈ 2.1 TB.
- CDS does the cutting at the server (the local November ERA5T file: 268 MB for 25 days of 13 variables), but it has a queue and allows one active request per account (SPEC.md §2.3, `fetch_era5.py`; the former CLAUDE.md carried the same statement).
- ARCO's strengths:
  - no account, queue or stated request limits (limits UNKNOWN);
  - any single hour can be read immediately;
  - ERA5T about 6 days behind (VERIFIED from the attributes);
  - the GCS region is us-central1.
- Whether the `raw/` or `co/` stores would read more efficiently was not checked (UNKNOWN).

**Data handling requirement if ever used (PROPOSED):**
- Record `last_updated`, `valid_time_stop` and `valid_time_stop_era5t` with every read.
- Treat hours after `valid_time_stop` as preliminary and re-read them after the final update.
- The store overwrites preliminary hours in place and carries no per-hour flag.

**Recommendation:**
- ARCO-ERA5 is a faithful alternative delivery for single levels (VERIFIED on the sample). It is inefficient for Altura's small-area time series.
- It is worth keeping as a **backup or gap-filling route** for specific hours, and as an option on the server only if CDS proves unworkable (TODO 24).
- Further investigation is not justified now.
- The remaining open check, 900/800 hPa equivalence, needs about 160-250 MB from ARCO (u, v and t for one hour) plus a small CDS pressure-level request (the deferred D6 sample). Fabian's approval is needed; it is not recommended before the server decision.

#### N11.3 Test 9: BOM ACCESS-C (APS4) free sample files

**Source:**
- Directory: ftp://ftp.bom.gov.au/register/sample/access/ (anonymous). The `netcdf4/ACCESS-VT` and `grib2/ACCESS-VT` files are dated 2025-03-05.
- The samples are product `IDY25400` (an identical-sized `IDY25420` set exists, not examined). They come from one run, **2025-02-06 18 UTC**, steps +000 and +024.
- Examined: NetCDF `group1-3.slv` and `pop-flds.850/700` at +024, the complete surface GRIB2 `all-flds.slv` at +024 (68 messages), and the head of `all-flds.all-lvls.pressure` at +024.
- The older `C2` sample tree (2017, APS2) was not used.

**Facts (VERIFIED from the files):**
- **Grid and coverage:**
  - 964 × 890 points at 0.0135° (about 1.5 km), 46.0-33.0° S, 139.0-151.0° E. This covers Mystic.
  - `source` "ACCESS-VT v4.0.0", title "ACCESS VicTas Model Forecast".
- **Surface fields (68 messages; GRIB2 codes read from the message headers):**
  - Screen level (1.5 m): T, dew point, RH, specific humidity; 1-hour max, min and mean T.
  - 10 m wind: instantaneous and 1-hour mean.
  - **10 m gust** (0-2-22), instantaneous at the step. No averaging period is encoded, and the definition is UNKNOWN.
  - MSLP; surface pressure; surface temperature; orography.
  - Total, low, mid and high cloud; fog fraction; visibility.
  - Precipitation, accumulated over 1,470 minutes at +024: the accumulation start is not plain, UNKNOWN.
  - Precipitable water; evaporation.
  - Radiation, as 1-hour means: shortwave down, net and direct/diffuse; longwave down, net and outgoing.
  - **Boundary-layer height** (0-3-18).
  - **Sensible and latent heat flux:** instantaneous and 1-hour mean.
  - Hourly maxima of radar reflectivity and updraft helicity.
  - Soil moisture and temperature at 4 depths.
  - Three fields with BOM-local codes could not be decoded.
- **Not present:** CAPE, CIN, lifted index, cloud base or condensation level, and sunshine duration.
- **Pressure levels:**
  - The full pressure product has u wind at 33 levels: 10, 20, 30, 50, 70, 100, 150, 175, 200-300 every 25, 350-750 every 50, 800, 825, 850, 875, 900, 925, 950, 962.5, 975 and 985 hPa. **900 and 800 hPa are therefore available.**
  - The other variables' levels were not read (the file is 82 MB; INFERRED the same).
  - The free "pop-flds" NetCDF sample has only 200, 300, 500, 700 and 850 hPa, with T, dew point, u, v, vertical velocity and geopotential height.
- **Units:** SI throughout: K, m s⁻¹, Pa, kg m⁻², W m⁻², m.
- **Licence:** the NetCDF global attribute "The Bureau of Meteorology licences this data under its Express Licence Agreement".

**Free sample versus free operation:** the samples are one archived run for format evaluation. Ongoing operational data needs a Registered User subscription (about A$8,636 surface or A$18,664 3D in the first year; N5). The licence terms, including for the samples themselves, are UNKNOWN.

**Comparison with existing providers (INFERRED):**
- **Benefits:**
  - about 1.5 km grid, against 13 km (ICON) to 25 km (ECMWF 0.25°), resolving the Ovens Valley and Mt Buffalo;
  - 900/800 hPa winds (absent from ECMWF);
  - boundary-layer height (absent from ICON and ECMWF 0.25°);
  - heat fluxes, a 2026-12-03 candidate input;
  - 1-hour mean radiation.
- **Limitations:**
  - no CAPE (an essential safety input) and no cloud-base field;
  - range only +36 h (+42 h at 18Z), so days 2-6 are not covered;
  - paid; licence unknown; a single provider (BOM);
  - one file per field group per step;
  - gust definition unknown;
  - skill at Mystic unverified.

**Recommendation:**
- Under D2 (free providers), ACCESS-C is **not justified now**.
- Keep it as a candidate for the deferred commercial provider selection. There, its 1.5 km grid, boundary-layer height, heat fluxes and 900/800 hPa winds are its case, and the missing CAPE is a gap other providers would fill.
- A skill test needs a subscription (spending approval).

#### N11.4 Matrix cells formerly marked "(summary)" (N3)
- **ERA5 gust `10fg` (VERIFIED, ECMWF parameter database, https://codes.ecmwf.int/parameter-database/api/v1/param/49/):**
  - "Maximum 3 second wind at 10 m height as defined by WMO … The 3 s gust is computed every time step and the maximum is kept since the last postprocessing."
  - The page adds that convection effects are included from 2008-10-01 (stated for the parameter; whether this applies to ERA5's fixed model cycle is UNKNOWN).
  - **The length of ERA5's post-processing period** (that is, whether the hourly value is the maximum of the hour ending at the stamp) is **UNKNOWN**: the ERA5 data documentation page returned an empty response and was not retried.
- **ERA5 `cbh` (VERIFIED, https://codes.ecmwf.int/parameter-database/api/v1/param/228023/):**
  - Height above the surface of the base of the lowest cloud layer, at the stamp (instantaneous). It is found by searching upward from the second-lowest model level for the first level with cloud fraction above 1 % and condensate above 10⁻⁶ kg/kg; fog (cloud in the lowest layer) is not counted.
  - Units m. Missing where there is no cloud (VERIFIED, ARCO chunk).
  - Whether ERA5 takes it from the analysis or the short forecasts is UNKNOWN.
- **BARRA-C2 `MLLCL` (VERIFIED, AWS file `.../BARRA-C2/v1/1hr/MLLCL/v20250212/MLLCL_..._202601-202601.nc`, attributes):**
  - "Lifting Condensation Level Height AGL for Mixed-Layer Parcel", m, hourly, packed with a scale factor and offset.
  - The mixed-layer depth used is UNKNOWN.
  - The AWS copy holds 1979-01 to 2026-01 (565 monthly files, about 1.3-1.4 GB each). It is not in the local 20 variables.
- **Also verified on AWS (BARRA-C2, hourly):**
  - `ua`, `va`, `ta` and `zg` at 900 and 800 hPa, and `hfss`/`hfls` (heat fluxes).
  - These are absent from the local files (850 and 700 hPa only; no fluxes).
- **ACCESS-C cells:** updated from the samples (N11.3).

#### N11.5 Status
- **Done:** Test 7 method (specified, not run); Test 4 for single levels; Test 9 (samples and documentation); the "(summary)" cells (resolved, or recorded as UNKNOWN).
- **Remaining TODO 25 work:**
  - **Needs the dedicated server:** Test 2 (run identity), Test 3 (actual availability), operational skill and learning/refit impact.
  - **Not server-dependent, each needs approval:**
    - Test 7 stage A (local, no download), then stage B (small free METAR download);
    - the ARCO pressure-level check (about 160-250 MB, not recommended now);
    - Test 5 (deferred).
  - **Last:** final provider validation.
- **Decisions for Fabian:**
  1. approve Test 7 stage A and its acceptance criterion (or amend it);
  2. how stage A obtains climb tops: the existing `igc_thermal` or tops derived from raw fixes;
  3. whether to run the ARCO pressure-level check (recommendation: not now);
  4. ACCESS-C stays parked until commercial selection (no action).

## O. TODO 24: recent ERA5 downloader recovery (IMPLEMENTED and TESTED 2026-12-22; APPLIED to the server repository after Fabian's approval, see O7; real CDS recovery tests partly done, reboot test ARMED; installed, NOT enabled for bulk work; NOT committed; NO bulk download)

Approved by Fabian 2026-12-22 (instruction "ERA5 download recovery"; DECISIONS 2026-12-22). Scope: the recent downloader (`scripts/fetch_era5_recent.py`, 2022-01 onwards, previously approved variables and area) only. The original downloader (`fetch_era5.py`, `era5.service`), BARRA, BOM and historical forecast downloaders are unchanged. Reuses the D2 findings and the E2/E3 gaps; the earlier chat assessment was not recoverable, so the gaps below were re-derived from the code.

### O1. Why it is staged, not in the repository
The seven-day parallel validation (T0 2026-12-22T05:05:08Z; criterion A5) allows only `data/local_out/**`, `data/source_tables.sqlite` and approved record edits to differ from the pre-window inventory. Changing `scripts/`, `tests/`, `deploy/` or creating `data/raw/era5_recent` files or an environment would invalidate it. So everything is in `/home/fabian/altura/era5_recovery_staging/` (outside the repository), tested there, and applied after the window by `apply_after_window.sh` (checksum-guarded; not run). Only DECISIONS.md and TODO.md were edited in the repository (named in the DECISIONS entry).

### O2. What changed (D2 recovery limitations, one by one)
- **Duplicate requests after a failed status query (D2):** a failed `get_remote`, connection error, 5xx, 429, 408 or unknown error no longer leads to `submit`. It waits (30 s doubling to 30 min) and asks again; after 20 tries it exits 75 with the job id kept. A job is replaced only on 404/410, a `failed`/dead status, a CDS processing failure, a changed request, or a rejected result (at most 2 replacements, then it stops).
- **Job id cleared before verification (D2):** the id now stays in `jobs.json` until the verified file is stored and recorded. `jobs.json` records a fingerprint of the request, so a job for a smaller (older) request is never taken for the current one; it is deleted on CDS (best effort) and dropped. Writes are atomic and fsynced; an unreadable `jobs.json` stops the run (it never reads as "no jobs"). Old plain-id files are still read.
- **Interrupted downloads (D2):** inside one process the CDS client resumes a dropped connection by byte range and checks the size against CDS's own file size (library behaviour, not changed). After a restart the file is fetched again from byte 0 from the retained job, with NO new request. Byte-level resume across restarts is not provided: the CDS client deletes its target when a new download starts (read from its source; not tested live).
- **Verification before acceptance (E3):** zip CRC test; opens; variables; levels; grid and area; every hourly step; every hour of every variable now decodes (a truncated or damaged compressed block fails) and is not all missing (was 3 steps). Then SHA-256 (a local copy of `pgforecast.integrity.sha256_file`, equivalence tested, O7), fsync, rename, directory fsync (a local copy of `archivestore.fsync_dir`), and an atomic, fsynced manifest with two new columns `sha256`, `sha256_basis` (`computed_at_download` or `established_later`, the latter not proving the original download, as in `integrity.py`).
- **Completed files preserved:** a finished file is never overwritten or discarded. A grown partial month or refreshed preliminary month keeps the old file as `superseded/<name>.<sha12>.<UTC>.nc` (hard link); a file that fails a later check goes to `quarantine/` with a reason file. This also addresses E3 item 3 (preliminary overwritten by final) for new downloads only; existing files are unchanged.
- **Restart reconciliation (every start):** removes partials (`.part`, `.unzip`, `.tmp`, `.download`); a recorded file whose size differs from the manifest is quarantined and fetched again; a file renamed but not yet recorded (crash between the two) is verified and adopted without downloading again; a bad unrecorded file is quarantined; a stored job for a file no longer wanted is forgotten. The start-up check is SIZE only (it says so); `--verify-all` recomputes every SHA-256, and `--record-missing` records one for the existing file that has none.
- **Missing library = fatal, not a bad result:** a missing xarray/netCDF4 stops the run with the job kept (found in testing: it had submitted two requests).
- **One collector at a time:** own exclusive lock, plus a SHARED lock on the original collector's lock file `data/raw/era5/.lock` (opened read-only, never written or created), so `fetch_era5.py` cannot start while this runs and this refuses to start while it runs. One CDS request at a time and the 5-minute queue-full wait are unchanged.
- **Exit codes:** 0 finished; 1 another ERA5 collector running; 2 fatal or repeated failures; 3 some months failed; 75 interrupted by temporary failures (safe to restart).
- **Not changed:** request contents, area, variables, 7-day lag (the uncommitted 6 to 7 edit is kept and now has a test), the zip merge (the CDS zip is still merged and deleted: E2 "originals not preserved" for zip answers stays open).
- **Reuse decision:** `integrity.Dataset.publish` was not used: it never overwrites or re-records a path, which does not fit a growing partial month or a preliminary refresh (its own docstring leaves revisions to source-specific work). Local copies of the shared hashing and directory-sync functions are used instead (O7: importing `pgforecast` would pull the whole forecasting library into the ERA5 environment). Registering the finished files with `Dataset.register_existing` remains a separate step (TODO 46 pattern).

### O3. Service (`deploy/altura-era5-recent.service`; user unit; NOT installed, NOT enabled)
`Restart=on-failure`, `RestartSec=600`, `RestartPreventExitStatus=2 3`, `StartLimitBurst=8` per 24 h, `Nice=10`, `WantedBy=default.target` (the server user manager starts at boot: linger is on). So it restarts after exit 1, 75, a crash or a SIGKILL, not after 2 or 3, and at most 8 times a day. It runs from the repository working tree with an ERA5 environment at `data/era5_venv` (does not exist yet). No `Conflicts=era5.service`: the lock does the job without stopping a protected service.

### O4. Verification evidence (2026-12-22; Claude Code; reported, not independently verified)
Evidence files are in the staging folder `evidence/`.
- **Server, Python 3.14.4, standard library only: 67 tests, 58 run and passed, 9 skipped** (they need xarray/netCDF4, absent on the server): temporary failures never resubmit (status errors, 503/429/502, timeouts, download errors, a 100-failure outage ending as exit 75 with the job kept); 404 and dead jobs resubmit once, a repeatedly failing job stops; fatal answers and disk-full stop without retry; a changed request drops the old job; kill tests (a real child process, SIGKILL at: after the request was submitted, mid-download, after rename before manifest, after manifest before the id was cleared): each restart finishes with ONE CDS request in total, the already finished file byte-identical with unchanged inode and mtime, no partial files left; the two adoption cases download nothing again; SHA-256 finds a changed byte of the same size, a truncated and a missing file; quarantine, adoption, superseded; locks (second collector, original collector, original lock file not modified or created).
- **Laptop scratch copy with xarray 2026.9.0, netCDF4 1.7.5, numpy 2.5.5: the same 67 tests, all passed** (includes real netCDF: good file; missing hour; missing variable; truncated file; damaged compressed data in 6 of 6 trials; zip with a bad CRC rejected before merging; day-count-free adoption). NOT run on the server.
- **Real systemd on the server** (`tests/systemd_restart_check.sh`, transient user units with the unit's policy, RestartSec 2 s instead of 600): exit codes 75, 1 then 0 gives 3 starts; a SIGKILL then 0 gives 2 starts; exit 2 gives 1 start (not restarted); exit 3 gives 1 start; no failed or leftover units afterwards. `systemd-analyze --user verify` on the real unit: only "command not executable" (the environment does not exist yet).
- The five tests that failed against the 7-day lag are corrected (they assumed 6); `test_fetch_era5_recent.py` passes.
- No live CDS request, no network access, the original downloader not run, no ERA5 file touched, repository tree unchanged by testing (checked with a before/after file-time search outside `data/local_out` and `source_tables.sqlite`).

### O5. Real server recovery test (PREPARED, NOT RUN; needs Fabian's separate approval)
`tests/real_recovery_driver.py <scratch folder>` makes ONE tiny real CDS request (2 single-level variables, 1 day, 9 x 9 grid points around Mystic, a month at least 30 days old; a few KB; one request at a time) using the real downloader code in its own folder. Prerequisites, each Fabian's decision: the validation window closed and the code applied; the ERA5 environment created from `requirements-era5.txt`; `~/.cdsapirc` supplied by Fabian (not handled by Claude Code) with the ERA5 licence accepted; approval of up to 3 tiny live requests and of one server reboot.
1. R1 run to completion: expect one submit, a verified file, SHA-256 in the manifest, id cleared.
2. R2 `kill -9` as soon as `jobs.json` holds an id, then run again: expect "re-attached to CDS job <same id>", no second request, completion.
3. R3 reboot: install a temporary user unit running the driver (`Restart=on-failure`, `WantedBy=default.target`), enable it, reboot cleanly (or cut power, Fabian's choice) as soon as `jobs.json` holds an id; after boot confirm that it started by itself, re-attached to the same id and finished; collect `journalctl --user --list-boots` and the journal across both boots; then disable and delete the temporary unit. If the result arrives before the reboot, repeat with another month.
Pass = exactly one CDS request per test, the same job id before and after, a verified file with a matching SHA-256, no partial file.

### O6. Remaining blockers before bulk downloads are activated (as of the staging report; O7 records what has since been resolved)
1. The seven-day window must end (2026-12-28, builds by about 22:00Z) or Fabian must name A5 exceptions; then `apply_after_window.sh`.
2. The server has no ERA5 environment (no cdsapi, xarray, netCDF4 or numpy; system Python 3.14.4, pip and venv available): installing it needs approval; the 9 netCDF-level tests have not yet run on the server.
3. No CDS key on the server (`~/.cdsapirc` absent, no CDS variable set): Fabian to supply; licence acceptance unconfirmed.
4. The real recovery test including a reboot (O5) is not done: the 2026-12-22 gate (restart after reboot, completed files kept, interrupted downloads recovered) is therefore NOT fully verified.
5. Behaviours that depend on the real CDS and are inferred from the client's source, not tested live: 404/410 for an expired job or result, `Remote.delete()`, the "queued requests" message, and the client's size check.
6. Fabian's approval for the bulk download and the unit installation (TODO 24 deferral stands); estimated size about 42 GB (0.71 GB per full month x 59) against about 1.4 TB free, check passes (the script stops if the estimate exceeds half the free disk).
7. Not done by design: backups; any change to the original downloader; BARRA, BOM DWO and Single Runs partial-file handling (the 2026-12-22 gate lists them; they are separate).
8. Daily shutdown: a CDS job keeps running on CDS while the server is off; after power-on the service starts by itself and re-attaches. A download interrupted by a shutdown restarts from byte 0 (up to about 1 GB per file).

### O7. Real implementation and recovery results (2026-12-22, after Fabian's approval; Claude Code; reported, not independently verified)
- **Applied** to the server repository after the checksums of the two existing files were verified; each repository file is byte-identical to its staged copy. The A5 exceptions are named in DECISIONS 2026-12-22. Nothing committed, staged or pushed.
- **Correction found by the first server run with the new environment:** the downloader imported two helpers from `pgforecast`, whose import chain needs PyYAML and the forecasting library; the ERA5 requirements do not include it. The downloader now carries local copies of `fsync_dir` and `sha256_file` (about 20 lines), and `tests/test_era5_recovery.py` checks that they give the same answers as the shared functions. This corrects the earlier statements in O2 that the shared functions are imported.
- **Environment:** `data/era5_venv` (git-ignored) created from `requirements-era5.txt`: cdsapi 0.7.7, ecmwf-datastores-client 0.6.0, netCDF4 1.7.6, numpy 2.5.5, xarray 2026.12.0, Python 3.14.4.
- **Credentials:** the existing `~/.cdsapirc` was copied from the laptop to the server over the authorised SSH link (server copy mode 600, byte-identical, contents never displayed or logged). CDS authentication succeeded. **Licence:** the ERA5 collections (single and pressure levels) both require the CC-BY licence; the account's accepted licences include `cc-by` (revision 1), `terms-of-use-cds` and `data-protection-privacy-statement`. Whether revision 1 is the current revision is confirmed only by the real requests below being accepted.
- **Tests on the server with the ERA5 environment:** 69 tests, 68 passed and 1 skipped (the helper-equivalence test needs PyYAML, absent from that environment; it passed under the system Python). The 9 tests that were skipped earlier (real netCDF, zip CRC, damaged compressed data, adoption, `Unpack`) all passed on the server. No bytecode was written into the repository.
- **Service:** `~/.config/systemd/user/altura-era5-recent.service` installed (copied from `deploy/`), `systemd-analyze --user verify` clean, `Restart=on-failure`, `RestartSec` 10 min, `RestartPreventExitStatus=2 3`, `StartLimitBurst=8`. It is **not enabled for bulk work**: no bulk request exists, and `data/raw/era5_recent` was not touched by any test.
- **Real recovery test (limit three tiny requests; TWO used).** Each request: 2 single-level variables (t2m, d2m), days 1..N of 2026-11, 9 x 9 points around Mystic, a few tens of KB; the driver runs the real downloader code in its own folder `/home/fabian/altura/era5_recovery_staging/evidence/real_test/` (outside the repository; logs, manifests and the checkers are there).
  - **R1 (request 1, job `205039c0`, 1 day):** submitted 05:46:13Z, running 05:46:48Z, downloaded and verified in 57 s: 24 steps, 41,901 bytes, SHA-256 in the manifest equal to an independent `sha256sum`, job id cleared, no partial file, one submission in the log. Accepted by CDS, which also shows the licence is current.
  - **R2 (request 2, job `7125d477`, 2 days):** the driver was killed with SIGKILL as soon as the job id was recorded (no file existed); the restart re-attached to the SAME job (`re-attached to CDS job 7125d477`), no new request. The job then stayed `accepted` (queued at CDS, never started) for at least 47 minutes; CDS announces service protection measures, and the queue time is outside our control. That is a wait at Copernicus, not a failure of the downloader.
  - **R3 (reboot test; no third request used):** because CDS allows one queued request at a time, the still-queued R2 job was reused for the reboot test, which also tests that an existing job is reused across a reboot. The foreground driver was stopped (SIGTERM, a second interruption of the same job, again with no new request) and the real installed unit was started under a temporary drop-in (`altura-era5-recent.service.d/reboot-test.conf`: the driver with `--days 2 --hold-boot` in place of the bulk downloader), then enabled with `enable --now` so that it starts at boot. It re-attached to the same job and holds without downloading until the next boot (the hold ends by itself when the boot id changes; this stands in for a download waiting in the CDS queue when the server is shut down). **Status at the time of writing: ARMED, awaiting Fabian's normal overnight shutdown (about 21:10 AEDT, 10:10Z) and the 07:00 AEDT power-on.** `real_test/verify_after_reboot.sh` (read-only) then checks: a different boot; the unit started by systemd in the new boot; the same job id re-attached; still exactly two CDS job ids in all logs; the R2 file verified, its SHA-256 equal to an independent `sha256sum`, the job id cleared, no partial files; the R1 file unchanged (inode, mtime, size, SHA-256 recorded before the reboot); no failed units; the collection timers active. `real_test/cleanup_reboot_test.sh` then disables the unit and removes the drop-in.
- **Open until the reboot result is recorded:** the 2026-12-22 gate item "restarts automatically after a reboot" and the acceptance criteria "service starts after reboot" and "existing CDS jobs reused after reboot". The temporary drop-in and the enabled link must be removed afterwards; until then the installed unit would run the tiny driver, not the bulk downloader, at every boot (harmless: nothing is left to do after the first completion).
- **Still not done, by design:** bulk download (awaits Fabian's final approval, TODO 24), backups, the original downloader, BARRA, BOM DWO and Single Runs partial-file handling, registering the finished files with the integrity records.

### O8. Reboot test result and start of the bulk download (2026-12-23; Claude Code's reports, not independently verified)

- **Reboot test PASSED** (the server's normal daily cycle). The recovery happened at the first boot after the shutdown (boot id `1a6e2d7c`, power-on 2026-12-22 20:00:44Z = 07:00 AEDT): the unit started by itself, re-attached to job `7125d477` (status successful), downloaded, verified and stored the file by 20:00:52 and exited 0 (`journalctl --user -b -1 -u altura-era5-recent.service`). A second boot followed at 21:24:58Z (`f3d75821`, cause not investigated); the unit found nothing to do. `real_test/verify_after_reboot.sh`, run in the second boot, printed PASS for every check: different boot; started by systemd in the new boot; enabled; re-attached to the SAME CDS job `7125d477` (third attach); exactly two job ids in all logs (no extra request); the R2 file stored and verified (48 steps, 49,488 bytes); manifest SHA-256 equal to an independent `sha256sum`; job id cleared; no partial files; R1's file unchanged (inode, mtime, size, SHA-256); no failed user units; collection timers active. Two of the three approved tiny CDS requests were used. The 2026-12-22 gate is met.
- **Cleanup:** `cleanup_reboot_test.sh` disabled the unit and removed the drop-in; the unit's command is `scripts/fetch_era5_recent.py` again.
- **Bulk start:** `systemctl --user enable --now altura-era5-recent.service` (Fabian's authorisation 2026-12-23). The first start printed `120 files to download; estimated 42.4 GB; free disk 1449.9 GB` and submitted the December 2026 single-level request (CDS job `ad2bafc9`). The stored legacy job `64e555c2` (November pressure levels, submitted 2026-12-02) stays in `jobs.json` without a fingerprint; the downloader re-attaches to it when that month's turn comes, and submits one new request only if CDS reports it gone.
- **Not started:** the original `fetch_era5.py` / `era5.service` (stays inactive; Fabian's decision needed), NOAA GFS bulk collection, any extension of BARRA-C2, BOM DWO, Single Runs or Open-Meteo history. A5 exceptions: DECISIONS 2026-12-23.
