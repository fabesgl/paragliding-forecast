# SPEC.md — technical description of the project as it is on 2026-11-29

For Claude Code. Describes what the code and data are **now** (baseline tag `baseline-2026-11-28-v2`; plus the time-stamped source tables of 2026-11-29, §1.4, tag `source-tables-v1`; plus Receta and the time gate in report mode, §1.5–1.6, tag `receta-v1`), not what is planned. Plain-English version: `PLANS.md`. Reproducible results: `BASELINE.md`. Working rules: `CLAUDE.md`.

Conventions in this file: `path:line` points into the repo at the baseline commit. "Committed" = in git (the daily job or a human commits it). "Local" = git-ignored, exists only on Fabian's laptop. Units are km/h, metres, degrees (wind direction = direction the wind comes FROM), °C, hPa, mm, W/m². "Window" = the flying window 11:00–16:00 Victorian local time unless said otherwise.

Documentation checkpoint (2026-12-03): CLAUDE.md defines the approved decision and milestone recording workflow. TODO 25 Stage 2 initial requirements audit is complete as reported; revised actual-weather provider-screening criteria are approved for research only (DECISIONS.md, PLANS.md). No runtime change, new dataset, variable removal, scoring change, schedule change, primary/backup selection or time-gate change has been implemented. All existing inputs and safety limits remain unchanged. See §7 for deferred missing-data safety investigation.

Contents: 1 Data stores (1.4 Source tables, 1.5 Receta, 1.6 Time gate) · 2 Scripts and modules · 3 Data-flow table · 4 Hard-coded definitions · 5 Time handling and suspected leaks · 6 External services and secrets · 7 Known inconsistencies.

---

## 1. Data stores

### 1.1 Committed, written only by the GitHub daily job (`.github/workflows/daily.yml`)

The pre-commit hook (`.git/hooks/pre-commit`) blocks laptop commits that touch these folders. `scripts/commit.sh` adds only code paths.

| Path | Format | One row / file means | Time zone and moment | Range (2026-11-28) | Updated by |
|---|---|---|---|---|---|
| `observations/ffwx_1234.csv` (Mystic, FreeFlightWx; "1234" in the name is historical, not a station ID) | Same columns as the BOM files below (`obs_time_utc` with seconds, `local_time` BOM style), filled only for `air_temp`, `dewpt` (°C), `wind_spd_kmh` (10-minute mean), `gust_kmh` (highest reading in the 10 minutes), `press_qnh` (the station's pressure in hPa as the page gives it, NOT converted to mean sea level), and from the first run after 2026-11-30 `wind_dir` (the bin's speed-weighted vector-mean direction as the BOM's 16-point word, N to NNW; empty when the bin has no valid direction reading or its mean wind is 0, because the BOM files write `CALM` only at speed 0 and no threshold is stated; rows saved earlier keep an empty `wind_dir`, no backfill; nothing reads it yet); every other column, `press_msl` too, is empty | One complete full-resolution 10-minute bin (stamped with its start) | UTC key | first run after 2026-11-30 → now (24 h back each run; a gap over 24 h is not filled) | `scripts/collect_ffwx.py` (GitHub job step "Collect Mystic (FreeFlightWx)", continue-on-error; `FFWX_CONTACT` secret in the user-agent, never printed). **Only `resolution = full` rows are written; thinned rows never.** The first and last bin of each download are partial and left out. Append only, de-duplicated on `obs_time_utc`; a saved row is never changed. On the laptop it writes to `data/local_out/observations/`. Linked by `bom_station: ffwx_1234` on `mystic_launch`. | Read by `update_corrections.py` (the Mystic bins). Not read by `weighting_review.py` (BOM stations only). |
| `observations/<station>.csv` (94884 Benalla, 94889 Wangaratta, 94903 Falls Creek, 94905 Hotham Airport, 94906 Mount Hotham, 94908 Omeo) | CSV. Columns: `obs_time_utc` (ISO `…Z`), `local_time` (BOM `YYYYMMDDHHMMSS`, local), `air_temp` °C, `apparent_t` °C, `dewpt` °C, `rel_hum` %, `wind_dir` (compass word), `wind_spd_kmh`, `gust_kmh`, `press_qnh`, `press_msl` hPa, `rain_trace` (BOM's value, stored as text), `cloud`, `vis_km` | One BOM half-hourly observation (Benalla: about one a day) | The instant of the observation, UTC key; `local_time` is Australian local as BOM prints it | 2026-11-22 → now (365–429 rows per station; BOM's feed only goes back ~72 h, so history starts at the first run on 2026-11-25) | `scripts/collect_bom.py` (2 s pause per station; de-duplicated on `obs_time_utc`, rewritten whole). On the laptop it writes to `data/local_out/observations/` instead (only the GitHub job writes `observations/`). |
| `forecast_archive/<UTC fetch time>.json.gz` (`YYYY-MM-DDTHHMMZ`) | gzip JSON: `fetched_utc`, `model_runs` (from `model_runs/latest.json`), `models_ok`, `models_failed`, `fronts`, `points` (order of the 7 points), `response[i].hourly` = `time` + `<variable>_<model>` lists for point *i* | One whole 7-day Open-Meteo forecast for all points and models, **raw (before bias correction)** | `time` strings are **local** (Open-Meteo asked with `timezone=Australia/Melbourne`), naive `YYYY-MM-DDTHH:MM`, hourly; `fetched_utc` is UTC | 42 files, 2026-11-25 → now. **Only 4 days of live archive exist.** | `scripts/daily_forecast.py` step 1 |
| `predictions/log.csv` | CSV: `made_at_utc, target_date, lead_days, xc_pct, acro_pct, method, models, front_status, front_kind, front_time` | The published XC % and acro % for one target day from one run | `made_at_utc` UTC; `target_date` local date; `lead_days` = target local date − local date of the run (0–5) | 239 rows, 2026-11-25 → now; `method` = `rules-v1`/`v2`/`v3`/`v4` (the job writes `version` from `sites/bright/rules.yaml`; `rules-v4` from 2026-11-30) | `daily_forecast.py` step 3 (rewritten whole each run) |
| `predictions/rules_side_by_side.csv` | CSV: `made_at_utc, target_date, lead_days, rules_version, xc_pct, acro_pct, n_models, models`; one row per day and rule set (live `rules.yaml` + `logged_rule_sets` = `rules_v3.yaml` only since 2026-12-02; v4/v5 rows up to 2026-12-02 stay), same inputs and model combining as the live score; append only | Forward test days for future rule decisions; never shown | as above | new 2026-12-01 | `daily_forecast.py` (append, `sidebyside.py`) |
| `predictions/weighting_log.csv` | CSV: `made_at_utc, target_date, lead_days, setting, xc_avg_of_models, acro_avg_of_models, xc_blend_equal, acro_blend_equal, xc_blend_weighted, acro_blend_weighted, models, rules_version` (`rules_version` added 2026-11-30; older rows filled with `rules-v3` by a one-time rewrite) | The three ways of combining the models, side by side, per target day | as above | 42 rows (since 2026-11-26) | `daily_forecast.py` (append) |
| `predictions/creo_log.csv` | CSV: `made_at_utc, target_date, lead_days, rules_xc_pct, creo_km, creo_raw_km, no_go, n_models, model, rules_version` (`model` = first 8 hex of the SHA-1 of `creo_model.txt`; `rules_version` is added on the next write after Creo is unpaused, older rows = `rules-v3`; **no rows while Creo is paused**, since 2026-11-30) | Creo's predicted best flight (km) next to the rules' XC % ("shadow log") | as above | 36 rows (since 2026-11-27); three model versions appear in `creo_model.json` | `daily_forecast.py` step 3b (append) |
| `predictions/ai_log.csv` | CSV (118 lines): `made_at_utc, target_date, lead_days, model, xc_call, acro_call, xc_rule_pct, acro_rule_pct, limit_forced, reasoning` | The AI second opinion (retired 2026-11-27) | as above | up to 2026-11-27 | no longer written |
| `model_runs/latest.json`, `model_runs/log.csv` | JSON / CSV: per model (`ecmwf_ifs025`, `ncep_gfs025`, `dwd_icon`) the newest run's `run_init_utc`, `available_utc`, `delay_h`, `waited_min`, `status` (`newest` / `OLDER-THAN-EXPECTED`) | What model run Open-Meteo had when the job looked | UTC | since 2026-11-25 | `scripts/wait_for_models.py` |
| `corrections/corrections.json` | JSON: `version`, `updated_utc`, `last_day`, `bins{"model\|point\|variable\|sector": {kind add/mul, corr, n_days, eval_days, w, mae_raw, mae_corr, acc_raw, acc_corr}}` | Rolling bias correction per model, point, variable, wind sector (8 sectors + "all") | `last_day` = last local date used | 154 bins; **max `n_days` = 2, so none is active** (needs 30 days + 10 checked days, `corrections.py:14`) | `scripts/update_corrections.py` |
| `corrections/valley_wind_calibration.json` | JSON: `n_days, k, r2, by_thermal, ready, station, current_setting, min_days, updated, notified` | Fit of afternoon north wind at the valley-wind station (Mystic, `ffwx_1234`, since 2026-12-01; was Wangaratta) vs forecast thermal strength; also `skipped_forecast_rain` | UTC `updated` | report only | `scripts/calibrate_valley_wind.py` |
| `corrections/weighting_review.json` | JSON: `updated, min_days, n_days, ready, variables, score_differences, notified` | Equal vs weighted model blend scored against station readings | UTC | report only | `scripts/weighting_review.py` |
| `docs/forecast.json` | JSON `{updated_local, days[]}`; each day: `date, xc, acro, xc_range, models, key, xc_rules, acro_rules, winds, hourly, front, creo{rating,lines,text}, summary` | The published forecast, 6 local days from today | `updated_local` is local text | latest run | `daily_forecast.py` step 4 |
| `docs/index.html`, `docs/manifest.webmanifest`, `docs/sw.js`, `docs/icons/` | static site (GitHub Pages) | Dashboard | — | latest run | `daily_forecast.py` (HTML via `src/pgforecast/render.py`; PWA files copied from `pwa/`) |

### 1.2 Committed, edited by hand (configuration and trained artefacts)

| Path | Content | Notes |
|---|---|---|
| `sites/bright.yaml` | Site config: id, name, `timezone: Australia/Melbourne`, `flying_window_local`, 7 points (lat/lon/role/status/`bom_station`; `mystic_launch` has `bom_station: ffwx_1234`, which is NOT in `bom_stations`, so `collect_bom.py` never asks BOM for it), `launch_height_m` 797, `launch_above_landing_m` 477, `launch_facing_deg` 0, `bom_stations`, `valley_wind_station`, `chat_aliases`, `model_weighting: equal` | Read by almost every script |
| `sites/bright/rules.yaml` | Every rule threshold and the rules `version` tag (validated by `src/pgforecast/rules_config.py`) | See §4.2 |
| `sites/bright/rules_v3.yaml` | Frozen copy of the hand-written rules (v3_pilot_rules, live until 2026-11-30), in the current format (`xc.launch_direction: true`, `xc.thermals.uses_mixing_height: true`). Never edited, not read by the daily job | Read by `rules_build.py` ("hand-written" set) and the tests (`load_rules(site, file="rules_v3.yaml")`) |
| `sites/bright/calendar.yaml` | `public_holidays`, `bright_open` comp weeks, `comp_distance_weight`, `unknown_months` | Used only by scoreboard / Creo training. Holidays "typed from memory" (file header, TODO #8) |
| `sites/bright/notes.md` | Local pilot knowledge | Not used by scoring |
| `sites/bright/model_weights.json` | Per-variable model weights (`models`, `weights`, `dropped`, `provisional`, `status`, `version`) | Written by `model_weights.py --publish`; read by the job (used only if `model_weighting: weighted`) |
| `sites/bright/priors.json` | BARRA-based corrections (150 KB) | Reference only; **do not apply**. `forecast_error.py` now writes its slim set to `data/forecast_error/priors_slim.json`, so nothing overwrites this file. |
| `sites/bright/creo_model.txt` | LightGBM model text (SHA-1 prefix `ba547fb9`) | Written by `creo_train.py` |
| `sites/bright/creo_model.json` | `versions{<sha8>: trained_through, first_day, days, rating_cuts_km, rating_bounds_km, xc_curve, rating_counts, rating_basis}` | Current version `ba547fb9`: trained through 2026-11-22, first day 2022-01-01, 1510 days, cuts `[5.838, 13.632, 49.344]` km. Two older versions (`8a7f80f5`, `cef1315c`) are kept; the shadow log still has their rows. |
| `sites/launches.yaml` | Launch list for IGC matching (id, site, lat/lon, `radius_m`, kind, tz) | Never rename an `id` after import |
| `sites/timezones.yaml` | Timezone override boxes | Used by `tzlookup.py` |
| `pwa/` | App manifest, service worker, icons | Copied into `docs/` |
| `design/monthly_refit.md` | Design of the monthly rule refit (TODO 15), 2026-12-01 | Design recorded 2026-12-01; part 1 logging change built 2026-12-02; remaining parts on hold pending TODO 25–26; monthly fitter/switching not built |

### 1.3 Local only (git-ignored: `data/`, `*.sqlite`, `chat_exports/`, `xcontest_pages/`, `igc_files/`)

**`data/forecast.sqlite`** (484 MB). Active table is `fc`; `forecast`, `flight`, `bom_obs`, `day_label`, `prediction_log` exist in `src/pgforecast/schema.sql` but are **empty and unused**; `site` (1 row) and `point` (7 rows, `elevation_m` from Open-Meteo, e.g. Mystic 786 m) are written by `scripts/init_db.py`.

| Table | Columns | Meaning |
|---|---|---|
| `fc` (2,674,538 rows) | PK `(source, lead_days, point_key, model, time_utc)`; `wind_speed_10m`, `wind_direction_10m`, `wind_gusts_10m` (km/h, deg), `wind_speed_850hPa`, `wind_direction_850hPa`, `wind_speed_700hPa`, `wind_direction_700hPa`, `temperature_2m`, `dew_point_2m`, `temperature_850hPa`, `temperature_700hPa` (°C), `cloud_cover_low/mid/high` (%), `cape` (J/kg), `lifted_index`, `convective_inhibition`, `boundary_layer_height` (m), `shortwave_radiation` (W/m²), `precipitation` (mm), `pressure_msl` (hPa) | One model's value for one point for one hour. Hourly, `time_utc` = `YYYY-MM-DDTHH:MM` UTC. |
| `fc` `source='hist'`, `lead_days=0` | 1,465,631 rows, 2017-01-03 → 2026-11-23 | Open-Meteo **Historical Forecast API**: first hours of each model run, stitched ("near-analysis, slightly optimistic", `PHASE3_NOTES.md`). Start dates differ per model: ECMWF IFS 9 km 2017-01-03, GFS 2021-03-23, ICON 2022-11-16, ACCESS-G 2024-01-03, ECMWF IFS 0.25° 2024-02-03 (`fetch_forecasts.py:18-23`). |
| `fc` `source='prev'`, `lead_days` 1 and 2 | 604,555 / 604,352 rows, 2021-03-27 → 2026-11-23 | **Previous Runs API**: the forecast as issued 1 or 2 days earlier. Only 10 m wind, gusts (GFS only), 2 m temperature/dew point, CAPE (GFS only), radiation, rain, pressure; **no 850/700 hPa, cloud, boundary-layer height** (`PREV_VARS`, `fetch_forecasts.py:15`). |
| `fc` models | `gfs_seamless` 1,035,720; `ecmwf_ifs` 606,648; `ecmwf_ifs025` 515,136; `bom_access_global` 270,466; `icon_seamless` 246,568 | |
| `fc` points | `mystic_launch, bright_valley, mount_hotham, falls_creek, mount_buffalo, upwind_nw, upwind_sw` (382,070 rows each; upwind 382,094) | |
| `fetch_log` (1400 rows) | `source, lead_days, point_key, model, start_date, end_date, fetched_at_utc, n_rows` | Makes `fetch_forecasts.py` resumable (90-day chunks). Last fetch 2026-11-26; data stops at `today − 3 days`. |

**`data/xcontest_flights.sqlite`** (4734 flights, site `mystic`, 2022-01-01 → 2026-11-25). Built from pages saved by hand in `xcontest_pages/mystic_<year>/` (2022: 24 files, 2023: 30, 2024: 30, 2025: 23, 2026: 22; the 2020 and 2021 folders are empty).
- `xc_flight`: `flight_id` (XContest FLID, PK), `site`, `date` (local), `start_time` (local `HH:MM`), `utc_offset` (`UTC+11:00`), `launch`, `pilot_hash` (salted hash, never the name), `route_type`, `distance_km`, `points`, `glider_model`, `glider_class` (letter; `T` = tandem), `src_file`, `airtime_min`/`speed_kmh` (always NULL). Unique on `(date, start_time, pilot_hash, launch)`.
- `xc_page_total` (`src_file, site, month, xc_total, rows`): the total XContest printed on each saved page.
- `xc_month_status` (`site, month, xc_total, saved, complete`): `complete` = saved ≥ total − `MONTH_TOLERANCE` (2) (`xcontest.py:47`). 58 months; **6 incomplete: 2023-02, 2024-01, 2024-02, 2024-03, 2026-01, 2026-04**.
- `xc_day_status` (`site, date, status, n_flights`): `flew` 836, `no_flights` 859, `unknown` 95 days. `no_flights` only if every UTC month the day touches is complete (using the site's most common UTC offset for all dates).
- `data/xcontest_flights.before_2022_23.sqlite`: an older copy (2761 flights); not read by any script.

**`data/igc_flights.sqlite`** (1140 flights, 2017-04-23 → 2026-04-05, 2 pilots; 481 at Mystic). From `igc_files/<pilot>/*.igc|*.gpx` via `import_igc.py`.
- `igc_flight` PK `src_file`: `pilot_hash, date` (local, from launch coordinates' timezone), `launch_time`, `landing_time` (local `HH:MM`), `utc_offset`, `launch_site` (id from `launches.yaml`, else `unknown@lat,lon`), launch/land lat-lon, `launch_alt_m`, `duration_min`, `track_km`, `max_dist_km`, `max_alt_m`, `max_gain_m`, `max_climb_ms`, `max_sink_ms`, `n_thermals`, `mean_thermal_climb_ms`, `alt_glitches`, `imported_utc`, `pilot_folder`, `source_fmt`, `n_fixes`, `median_dt_s`, `gap_frac`, `low_rate`, `file_sha1`, `tz`, `tz_method`. View `igc_flight_unique` (same flight as both IGC and GPX counts once).
- `igc_thermal` PK `(src_file, n)`: `local_time`, `duration_s`, `lat`, `lon`, `start_alt_m`, `gain_m`, `climb_ms`, `turns`, `direction`, `kind` (`climb` if mean ≥ 0.3 m/s else `circling`). 10,284 rows.

**`data/chat_labels.sqlite`** (447 labels, 2020-05-13 → 2026-11-16, all `evidence='chat_llm'`, weight 0.3). `chat_label` (`msg_key, source, chat_hash, sender_hash, site_id, date, date_source` (`stated`/`message`), `flown, wind_speed, wind_dir, turbulence, thermals, restitution, rating, llm_confidence, evidence, confidence_tier, weight, model, prompt_version, imported_utc, kind` (`past`/`live`)); `chat_seen` (8670 messages processed); `chat_day_activity` (`chat_hash, date, n_messages, n_senders`). No text or names stored. Weak evidence; **not used by the scoreboard or Creo** (the scoreboard only checks whether an acro field exists).

**Reanalysis / reference weather (local):**
| Path | Content | Range | Writer |
|---|---|---|---|
| `data/barra2/` (1.1 GB, 13,380 files) | `<box>__<var>__YYYYMM.nc`, boxes `bright_area` (-37.05..-36.65 N, 146.70..147.35 E), `upwind_nw`, `upwind_sw`; 20 variables (`uas vas wsgs ua850 va850 ua700 va700 tas ta850 ta700 hurs cll clm clh CAPE CIN zmla rsds pr psl`). BARRA-C2, 4.4 km, hourly **means stamped HH:30 UTC**. | 2008-01 → 2026-07 | `fetch_barra2.py` |
| `data/raw/era5/` | ERA5 raw NetCDF, 0.25°, every 3 h UTC, area N-20 W110 S-50 E160. `era5_single_YYYY_MM.nc`, `era5_pressure_YYYY_MM.nc`, `manifest.csv` (`file, dataset, month, size_bytes, time_steps, verified, downloaded_at, download_seconds, preliminary_expver5, note`), `jobs.json`, `progress.log`, `fetch.log` | In progress (1 file at baseline; 453 planned from 2008-01) | `fetch_era5.py` via `era5.service` |
| `data/raw/era5_recent/` | ERA5 raw NetCDF for the monthly refit (Still open S1), 0.25°, **hourly** UTC, the same area N-20 W110 S-50 E160. `era5r_single_YYYY_MM.nc` (t2m d2m u10 v10 blh ssrd tp cape tcc lcc mcc hcc sp; CDS's instant + accumulated zip merged into one file), `era5r_pressure_YYYY_MM.nc` (u v t at 900/850/800/700 hPa), `manifest.csv` (`file, dataset, month, preliminary, size_bytes, time_steps, downloaded_at, verified, note`), `jobs.json`, `progress.log`, `fetch.log`, `nohup.out` | 2022-01 → now, newest month first (started 2026-12-02; ~42 GB, 118 files) | `fetch_era5_recent.py` (nohup) |
| `data/single_runs/<run date>.json` (237 files) | `{run, models, missing, hourly}`: 00 UTC run of each day, 3 days, GFS / ECMWF 0.25 / ICON, Mystic, UTC hours | 2026-04-02 → 2026-11-24 | `fetch_single_runs.py` |
| `data/bom_dwo/IDCJDW<id>.<yyyymm>.csv` | BOM Daily Weather Observations (9 am, 3 pm, daily max gust); stations 3027, 3055, 3056, 3081 | 2025-10 → 2026-11 | `fetch_bom_dwo.py` |
| `data/ffwx/mystic.csv` (4,487 rows) | Mystic station, 10-minute averages: `time_utc, time_local, resolution (full/thinned), n_readings, wind_min_kmh, wind_avg_kmh, wind_max_kmh, wind_dir_deg, temp_c, dew_point_c, pressure_hpa` | 2026-10-27 → now | `fetch_ffwx.py` (systemd user timer 12:00). **Thinned rows are unreliable for wind average and direction as well as gusts** (2026-11-30 check against the raw station readings: average off by up to 10.7 km/h, direction by up to 175°; full rows matched within 0.22 km/h and 4.6°). Rows coded 1234 are the Mystic station (proven by matching the FreeFlightWx Mystic page for Oct–Nov 2026; earlier 1234 rows are assumed Mystic, an assumption, not proven; see the usable-history rule in §1.4). Not used by any model; the correction layer reads `observations/ffwx_1234.csv` instead (written by `collect_ffwx.py`). |

**Analysis outputs (local, regenerated by their scripts):** `data/forecast_error/` (`error_summary.csv`, `pairs.sqlite`, `barra_points.pkl`, `elevations.json`, `orog.nc`, `priors.json`, `model_weights.json`, `station_pairs.pkl`, `station_summary.csv`, `station_vs_barra.csv`, `barra_vs_station.csv`, `correction_validation.csv`, `report.md`); `data/scoreboard/` (saved older reports `report.md`, `days.csv`, `report_2024on.md`, …, `barra_mystic.pkl` + `.stamp`; new runs go to `data/scoreboard/latest/`: `report.md`, `days.csv`, `report_d1.md`, `days_d1.csv`); `data/creo/` (`report.md`, `walkforward.md`, `wf_*.md`, `baseline_2026-11-28.md`, `review.md` when run); `data/thermal_zones/{2d,ew,ring}/`; `data/local_out/` (laptop runs of the daily job: `docs`, `forecast_archive`, `predictions`, `corrections`, `model_runs`); `data/*.log`, `igc_failed.txt`, `unknown_launches.txt`. `data/chat_salt` is the hashing salt (secret; never print or commit).

`data/scoreboard/days.csv` columns: `date, flown, n_flights, best_km, median_km, source (xcontest/igc/none), flyable, month_complete, comp, count_weight, distance_weight, xc_a, n_models, limit_a, xc_b, limit_b, season, free, bright_open, weekday`. One row = one local day that could be judged; `xc_a` = rules' XC % from the archived (hist) forecast, `xc_b` = from BARRA-C2.

### 1.4 Source tables (time-stamped copies of the raw data; built 2026-11-29)

`data/source_tables.sqlite` (local, git-ignored, ~470 MB; same SQLite engine as the other databases). **Stage 1** of the plan *raw data → source tables → Receta → …*: one table per raw source, every row stamped. The collectors still write to the original files; each `src_` table is a **copy** of its original, re-shaped only by adding time stamps. Raw stays raw: no daily aggregation, no flying-window filtering, no scores, no bias correction. Built and kept current by `scripts/build_source_tables.py` (`src/pgforecast/sourcetables.py`): incremental (a source whose original is unchanged is skipped; a changed one copies only what is new, or for the flight tables is recopied whole), safe to rerun, `--rebuild` copies again from scratch, `--verify` reports only. **Any problem fails the build** (an archive, Single Runs or BARRA file that can't be read, unrecognised keys in an archive file, a BARRA file with a wrong name, a flight or thermal with no computable valid time): the script lists every item and exits non-zero, and the affected table's `src_meta` row is removed so the readers stop with `StaleSourceError` until a later build finds no problem. Good rows are still stored as before; a file with unrecognised keys is read again on every build until fixed. `src_meta` records, per table, the fingerprint of the original it was built from.

**Time stamps** (ISO text `YYYY-MM-DDTHH:MM:SSZ`, always UTC; the loaders return them as timezone-aware UTC):
- `valid_time_utc`: when the weather / observation / flight happened. Every row; NOT NULL. BARRA keeps the stamp as received (hourly means at HH:30).
- `issue_time_utc` (forecast tables only): the model run time **as the source carries it**. Never estimated; NULL where the source does not carry it.
- `retrieved_at_utc`: when we fetched or stored it, where the data says so; otherwise NULL.

**Loader and staleness check.** All readers go through `pgforecast.sourcetables`. Before returning rows the loader checks that the table it reads is up to date with its original (a fingerprint of the original is compared with the one stored at the last build; checked once per table per process). If the table is missing or behind, it raises `StaleSourceError` ("run `python scripts/build_source_tables.py`"); stale data is never returned silently. Only the tables a call reads are checked. Anything that changes an original (the daily job's `observations/`, `fetch_forecasts.py`, `fetch_ffwx.py`'s daily run, an importer) makes the matching table stale until the build script is run again.

Tiers: **regional** = forecast tables and BARRA; **micro** = BOM observations, FreeFlightWx, flights, thermals; **macro** = none yet (ERA5 comes later; `data/raw/era5/` untouched).

| Table (tier) | Columns (units as in the original) | Unique key | Original, and who writes the copy | Read by (through the loader) |
|---|---|---|---|---|
| `src_forecast_hist` (regional) | `point_key, model, valid_time_utc, issue_time_utc` (always NULL), `retrieved_at_utc`, then the 21 `fc` weather columns (§1.3) | `(point_key, model, valid_time_utc)` | `fc` `source='hist'`, lead 0. `retrieved_at_utc` = download time of the 90-day chunk (`fetch_log`) the row came from. | `scoreboard.py`, `creo_test.py` (and `creo_train.py`), `forecast_error.py`, `forecast_error_stations.py` |
| `src_forecast_prev` (regional) | same, plus `lead_days` (1, 2) | `(lead_days, point_key, model, valid_time_utc)` | `fc` `source='prev'` | `scoreboard.py --lead d1/d2`, `creo_walkforward.py` (part B), `forecast_error.py`, `forecast_error_stations.py` |
| `src_forecast_archive` (regional) | `archive_file, point_key, model, valid_time_utc, issue_time_utc, issue_time_source, retrieved_at_utc`, then every hourly variable in the files (`wind_speed_10m` … `geopotential_height_700hPa`; km/h, °C, %, m, W/m², mm, hPa) | `(archive_file, point_key, model, valid_time_utc)` | `forecast_archive/*.json.gz` (raw, before bias correction; written by the daily job). Local hour strings converted to UTC (`local_hours_to_utc`). `retrieved_at_utc` = the file's `fetched_utc`. A model that sent nothing for an hour gets no row (ACCESS-G has no rows at all: Open-Meteo returns none for it; since 2026-12-01 the daily job lists a model with only nulls in `models_failed`, not `models_ok`). `issue_time_utc` is set only where the hour is at or after that model's `run_init_utc` in the file's `model_runs`, and then `issue_time_source` = `'model_runs'`; otherwise both are NULL (fix 2026-11-29). | nothing yet (the three job scripts that use the archive keep reading the files) |
| `src_forecast_single` (regional) | `issue_time_utc, point_key` (always `mystic_launch`), `model, valid_time_utc, retrieved_at_utc` (NULL), then the Single Runs variables | `(issue_time_utc, point_key, model, valid_time_utc)` | `data/single_runs/*.json` | `creo_walkforward.py` (part A) |
| `src_reanalysis_barra_index` (regional) | `box, variable, month, file, size_bytes, mtime_ns, valid_time_utc` (first stamp in the file), `valid_time_end_utc` (last), `n_times, retrieved_at_utc` (the file's modification time) | `(box, variable, month)` | **index only**: the NetCDF files in `data/barra2/` stay the source of record; choosing cells is Receta's job. The loader opens files only through this index: `barra_months()` gives the DataArray per month, `barra_rows()` gives long rows `valid_time_utc, retrieved_at_utc, box, variable, lat, lon, value`. | `scoreboard.py`, `forecast_error.py`, `thermal_zones.py` |
| `src_obs_bom` (micro) | `station_id, valid_time_utc, retrieved_at_utc` (NULL), `air_temp, apparent_t, dewpt` °C, `rel_hum` %, `wind_spd_kmh, gust_kmh`, `press_qnh, press_msl` hPa, `vis_km` (REAL; BOM's `-` or empty becomes NULL), `wind_dir, rain_trace, cloud` (text as BOM gave them). `local_time` is not copied (same instant). | `(station_id, valid_time_utc)` | `observations/<station>.csv` (written by the daily job) | nothing yet (job scripts keep reading the CSV) |
| `src_obs_ffwx` (micro) | `valid_time_utc, retrieved_at_utc` (NULL), `time_local, resolution` (full/thinned)`, n_readings, wind_min_kmh, wind_avg_kmh, wind_max_kmh, wind_dir_deg, temp_c, dew_point_c, pressure_hpa` | `valid_time_utc` | `data/ffwx/mystic.csv` (the daily timer). **`thinned` rows are unreliable (wind average and direction too, not only gusts)**; the column is kept. | nothing yet |
| `src_obs_ffwx_raw` + `src_obs_ffwx_conflicts` (micro) | `station` (TEXT: 15, 55, 1234; an **upload validation code, not a station ID**, per the station owner, 30 Nov 2026), `time_millis` (UTC ms as received), `valid_time_utc` (from `TimeMillis` only, whole seconds), `id` (as received; **not a key**, ids are reused across years), then **as received, no conversion**: `power_on_index, windspeed_mph, windspeed_mph_max, windspeed_mph_min` (mph), `winddir`, `qnh` (as given, not hPa), `tempc, humidity, battery, csq`; `time_text` (the file's `time` column: local time in most files, UTC in `mystic_1a.csv`; NULL for layout C and for the fixed placeholder `2021-02-04 12:25:10` in the header-less `mystic_9228538.csv`), `time_utc_text` (`TimeUTC` where the file has it), `clock_suspect` (0/1), `source_file`; the conflicts table also has `line_no` | `(station, time_millis)` in `_raw`; `(station, time_millis, source_file, line_no)` in `_conflicts` | `data/ffwx/historic/*.csv` (all four layouts; hand-saved station history, not the timer). Rebuilt whole by `obs_ffwx_raw` (fingerprint = file names, sizes and modification times). Byte-identical copies of a file are read once (`mystic_1.csv` = `mystic.csv`). **Exact duplicates** (same station, `TimeMillis` and all ten values; `id` and the time texts ignored) are stored once, from the first file in name order. **Conflicting duplicates** (same station and `TimeMillis`, different values): none of the rows is in `_raw`; all go to `_conflicts`. **`clock_suspect`**: per file in file order, a backwards `TimeMillis` step starts a glitch and every row is flagged until `TimeMillis` is back above the last good reading (a duplicate is suspect if any copy was). Suspect rows are kept, not corrected. **Code 1234 has no data 2025-01-01 to 2025-06-30 (real, per the station owner) and no data 2021-03 to 2022-03 (not filled)**; 2022-04 to 2022-06, 2022-12 and 2023-01 are thin or absent. Unreadable file or row (field count, non-numeric id, `TimeMillis` or value, `TimeMillis` outside 2000-2100, unknown header) fails the build. | Tempc = 0 with Humidity = 0 (6.9M readings, 2021-2024, codes 1234 and 55) is almost certainly a missing sensor, not a real 0 deg C. Treat as missing in any future use of the history's temperature or humidity. Not filtered at import (raw stays raw). Usable wind: codes 15, 55 and 1234 from 2016-10-24 (excluding 2025-01-01 to 2025-06-30 and `clock_suspect` rows); usable temperature: code 1234 from 2024-04-01, which reads about +5 deg C warm against BARRA-C2 (§1.4 usable-history paragraph). |
| `src_flight_xcontest` (micro) | the `xc_flight` fields unchanged (`flight_id … pilot_hash … distance_km … glider_class …`) + `valid_time_utc` (take-off = local `date` + `start_time` minus the row's own `utc_offset`), `retrieved_at_utc` (NULL) | `flight_id` | `xc_flight` in `data/xcontest_flights.sqlite` (`import_xcontest.py`). Pilot names never stored (hash only). | `scoreboard.py` and so Creo |
| `src_flight_igc` + view `src_flight_igc_unique` (micro) | the `igc_flight` fields unchanged + `valid_time_utc` (take-off), `retrieved_at_utc` (= `imported_utc`) | `src_file` | `igc_flight` in `data/igc_flights.sqlite` (`import_igc.py`; a re-import re-tags launch sites, so this table is recopied whole when the original changes) | `scoreboard.py`, `thermal_zones.py` |
| `src_thermal_igc` (micro) | the `igc_thermal` fields unchanged + `valid_time_utc` (the flight's local date + the thermal's `local_time`, next day if the clock passed midnight after launch), `retrieved_at_utc` (= the flight's) | `(src_file, n)` | `igc_thermal` | `thermal_zones.py` |

**Usable FreeFlightWx history (agreed 30 Nov 2026; a rule for any future use, nothing reads the raw table yet).** **Wind (speed, gusts, direction):** rows coded 15, 55 and 1234, from 2016-10-24, excluding 2025-01-01 to 2025-06-30 (no data) and `clock_suspect` rows (decided 30 Nov 2026 on the evidence of the comparison: the codes never report at the same time and hand over in blocks; the summer daily wind pattern agrees within a few degrees across all three; each compares with BARRA-C2 equally well). **Temperature:** rows coded 1234 only, from 2024-04-01 (before that the sensor sent 0), same exclusion. Known issue: against BARRA-C2 all codes read about +1 to +2 deg C warm up to mid-2023, and code 1234 reads about +5 deg C warm every month from 2024-03 (probably a sensor change or move). Decision (Fabian, 2026-11-30): Mystic temperature and dew point stay in the correction layer anyway. Reversible: exclude Mystic temperature/dew point from corrections and reset those bins. Everything outside these rules is set aside: kept untouched in `src_obs_ffwx_raw`, not used. The file name `observations/ffwx_1234.csv` and `bom_station: ffwx_1234` stay as they are.

**Not in the source tables (yet).** Chat labels (`chat_labels.sqlite`: only a day is stored, never a time; nothing downstream uses them). BOM Daily Weather Observations (`data/bom_dwo/`: daily by nature; still read from the original files by `forecast_error_stations.py`). XContest `xc_month_status` / `xc_day_status` (derived by the importer from page totals; still read from the original file, which is covered by the freshness check on `src_flight_xcontest`). ERA5. The three job scripts (`update_corrections.py`, `weighting_review.py`, `calibrate_valley_wind.py`) and `check_observations.py` still read `forecast_archive/` and `observations/` directly, because the GitHub job has no `data/` folder; `daily.yml` is unchanged.

**Which forecast sources carry an issue time (state 2026-11-29):**

| Source | Issue time | Rows (all NULL / total) |
|---|---|---|
| `src_forecast_hist` | **none** (stitched first hours of each run; neither the run nor its hour is stored) | 1,465,631 / 1,465,631 |
| `src_forecast_prev` | **none** (only "N days earlier"; computing `valid − N×24 h` would be an estimate) | 1,208,907 / 1,208,907 |
| `src_forecast_archive` | **partly**: the run recorded in the file's `model_runs` (ECMWF 0.25°, GFS, ICON), only for hours at or after that run's start; NULL for the 14 older files without `model_runs`, for one file whose `model_runs` lacks ECMWF (2026-11-27T0520Z), and for the hours before the run started. `issue_time_source` = `'model_runs'` where filled | 54,264 / 158,760 (49,392 no `model_runs`; 1,176 model missing from `model_runs`; 3,696 hours before the run started; ACCESS-G has no rows) |
| `src_forecast_single` | **yes**, the 00 UTC run, every row | 0 / 51,120 |

Archive caveat (fixed 2026-11-29): `model_runs[...].run_init_utc` is the newest run `wait_for_models.py` saw, and Open-Meteo's series starts at local midnight of the fetch day, so the first hours of a series (up to 17 h; 3,696 rows in 27 of 45 files, growing with each file) are *before* that run and cannot have come from it. Those rows used to get the run as issue time, i.e. a time after their valid time. They now get NULL (never an estimated run); the rows are kept. **No row in any table may have `issue_time_utc` after `valid_time_utc`: `verify()` raises `IssueAfterValidError` (and `build_source_tables.py` exits with an error) if one does.** A new run could also appear between the run check and the fetch, so a stored run can be one behind the one served (checked 2026-11-29: no file has a run newer than its fetch; 3 files have ICON one run behind the newest run in `model_runs/log.csv`; 8 file entries carry the status `OLDER-THAN-EXPECTED`).

Counts and ranges at the first build (`python scripts/build_source_tables.py --verify` prints them): hist 1,465,631 rows 2017-01-03 → 2026-11-23; prev 1,208,907 rows 2021-03-27 → 2026-11-23; archive 148,176 rows (valid 2026-11-24T13:00Z → 2026-12-04T12:00Z; 42 files fetched 2026-11-25 → 2026-11-28); single 51,120 rows (237 runs 2026-04-02 → 2026-11-26); BARRA index 13,380 files (2008-01-01T00:00Z → 2026-07-01T00:30Z); BOM obs 1,899 rows (6 stations, 2026-11-22 → 2026-11-28); FreeFlightWx 4,631 rows (2026-10-27 → 2026-11-29); XContest flights 4,734 (2022-01-01 → 2026-11-25); IGC flights 1,140 (2017-04-23 → 2026-04-05); IGC thermals 10,284.

**Tests** (`tests/test_sourcetables.py`, on a made-up project in a temp folder): every row has a well-formed `valid_time_utc` and the loader returns it as timezone-aware UTC; no duplicate unique keys; no row in any table may have an issue time after its valid time (`verify()` raises); archive hours before the run started get a NULL issue time and `issue_time_source` is set only where the issue time is; rebuilding twice (and `--rebuild`) gives identical tables; a made-up hourly series crossing both Melbourne daylight-saving changes (April: repeated 02:00; October: missing 02:00) converts to the right UTC hours and a non-consecutive series is refused; the loader refuses stale and missing tables.

### 1.5 Receta (stage 2, built 2026-11-29)

`src/pgforecast/receta.py` is the one place that says how raw rows become daily summaries. Every script asks Receta instead of keeping its own copy; no other code holds these values or reads these yaml keys. It is pure standard library + PyYAML at import (the GitHub daily job imports it; it never needs `data/`). Nothing it holds changed a result (checked against the commit before it, §1.5 *Verification*).

| Receta name | Value | Comes from | Read by |
|---|---|---|---|
| `site(id).timezone` | `Australia/Melbourne` | `sites/bright.yaml` `timezone` | `daily_forecast.py`, `weighting_review.py`, `scoreboard.py` (via `window`), `forecast_error.py`, `forecast_error_stations.py`, `sourcetables.ARCHIVE_TZ`, `ffwx.py` (default zone), `time_gate_report.py` |
| `site(id).launch_height_m` | 797 | `sites/bright.yaml` `launch_height_m` | `daily_forecast.py` (scoring, Creo features, wind-table label), `scoreboard.py`, `creo_test.py` |
| `site(id).flying_window_local`, `.window_hours`, `.window_hour_range`, `.in_window_hhmm(hhmm, date)` (seasonal mode: `.window_mode`, `.window_local(date)`, `.window_hours_for(date)`, `.hour_mask()`, `.min_hours_scored(date)`, `.min_hours_dashboard(date)`; `flying_window_mode: fixed` live, `seasonal` built and OFF, TODO 21; tested once in `scripts/rules_build.py forecast --windows`, TODO 22: FAIL, see DECISIONS.md) | `("11:00","16:00")`, `(11,16)`, `range(11,17)` | `sites/bright.yaml` `flying_window_local` (no code fallback) | `daily_forecast.py` (`in_window_hhmm`, string test as before), `weighting_review.py`, `forecast_error.py` (`window_hour_range`) |
| `site(id).window(df)` | flying-window hours of an hourly table + local `date` (was `scoreboard.py window()`) | the two above | `scoreboard.py`, `creo_test.py` (and `creo_train.py`), `creo_walkforward.py`, `time_gate_report.py` |
| `site(id).day_labels(first, launch)` | one labelled row per day (was `scoreboard.py labels()`; reads flights only through the source-table loaders) | calendar values below + `scoreboard.build_day_labels` | `scoreboard.py` and through it `creo_test.py`, `creo_train.py`, `creo_walkforward.py`, `creo_review.py` |
| `site(id).public_holidays`, `.is_free_day()` (module `is_free_day`) | weekday holidays; Sat/Sun/holiday = free | `sites/bright/calendar.yaml` | `scoreboard.py`, `creo_test.py`, `creo_walkforward.py`; `scoreboard.is_free_day` is the same function |
| `site(id).comp_events`, `.comp_distance_weight` | Bright Open weeks, 0.5 (required when comp weeks are listed; the code default 0.5 is gone) | `calendar.yaml` | `day_labels`, `scoreboard.py` (`bright_open` column) |
| `site(id).unknown_months` | 2025-09, 2025-10, 2025-11 | `calendar.yaml` | `day_labels` |
| `MIN_HOURS_SCORED` / `MIN_HOURS_DASHBOARD` | 4 / 1 | code only (moved here) | scoreboard, Creo tests, rule tests / `daily_forecast.py` |
| `MODELS_DAILY` | gfs, ecmwf, icon (ACCESS-G removed everywhere 2026-12-01) | code only | `daily_forecast.py`, `scoreboard.py`, `creo_test.py`, `creo_walkforward.py` (part B), `rules_build.py`, `time_gate_report.py`, `forecast_error.py` (filter). `sourcetables.ARCHIVE_MODELS` is its own list of all four (raw copies keep ACCESS-G, unread) |
| `MODELS_SINGLE_RUNS` | gfs, ecmwf, icon | code only | `creo_walkforward.py` (part A) |
| `MODELS_RANKED` | ecmwf, gfs, icon | code only | `model_weights.py`, `forecast_error_stations.py` |
| `TANDEM_CLASS` | `T` | code only | `scoreboard.build_day_labels`, `xcontest.py` (`xc_flight_graded` view text), `import_xcontest.py` |
| `XC_KM` | 20 | code only | `creo_train.py` (share curve), `creo.py` (panel text "20 km+") |
| `MONTH_TOLERANCE` | 2 | code only | `xcontest.py` (`xcontest.MONTH_TOLERANCE` is the same value), `import_xcontest.py` |
| `LABEL_START` | 2022-01-01 | code only | `scoreboard.py` default `--from`, `creo_test.py` (Creo start); `creo_review.py` still overrides it with the log's first day |
| `PUBLISH_DELAY_H` (ECMWF 8.5 h, GFS 7 h, ICON 5 h), `RUN_LOG_NAMES`, `JOB_EVENING_UTC`, `cutoff_day_ahead()`, `cutoff_year_start()`, `GATE_USES`, `UNGATED_LABEL` | §1.6 | code only | `timegate.py`, `time_gate_report.py`; `RUN_LOG_NAMES` also gives `sourcetables.RUN_KEYS` |

**Where the old copies disagreed (kept as they were, not resolved):**
1. Minimum window hours: the scoreboard, Creo and rule tests need wind data in 4 of the 6 hours; the dashboard scores a model with 1 or more. Two names: `MIN_HOURS_SCORED`, `MIN_HOURS_DASHBOARD`. Seasonal mode (off): `Site.min_hours_scored(date)` / `min_hours_dashboard(date)` give the same share of the day's window hours, rounded up (4/6 of 11 h = 8, of 7 h = 5, of 3 h = 2); fixed mode returns the constants unchanged.
2. Model lists: three lists in two orders (`MODELS_DAILY`, `MODELS_SINGLE_RUNS`, `MODELS_RANKED`). Order changes float sums (gap filling) and the key order of `model_weights.json`.
3. Window test: the dashboard compares `HH:MM` strings, the scoreboard keeps whole hours (`int(x[:2])`), and `forecast_error.py` / `weighting_review.py` had a fixed `range(11, 17)`. Same 6 hours today; they would differ only if the window got minutes (e.g. 11:30). All three forms now come from the one yaml value.

**Out of scope, left in place:** model lists in `calibrate_valley_wind.py`, `update_corrections.py`, `validate_corrections.py` (correction / valley wind), `fetch_single_runs.py`, `wait_for_models.py` (downloads); the launch lat/lon in `thermal_zones.py`; `cfg["launch_height_m"]` in `render.py` (display) and the retired `ai_opinion.py`; dashboard hours `range(9, 18)`; all of §4.2, §4.4, §4.5.

**Verification (2026-11-29).** One read-only copy of `data/` (inputs symlinked read-only, output folders copied), the old code (`c373042`) and the new code each run on it, no fetches in between: scoreboard (hist, d1, d2, 2024 on), rule tests (all six variants), Creo LOYO, Creo walk-forward, `creo_review.py`, `creo_train.py`, `forecast_error.py` + report + stations, `model_weights.py`, `thermal_zones.py`, `tests.test_creo` (column-order prediction `creo_raw_km = 9.411248817913823`), and the two daily-job scripts `daily_forecast.py` and `weighting_review.py` replayed offline from the archive files `2026-11-29T0141Z` and `2026-11-28T1716Z` (Open-Meteo answers served from the file, clock fixed to its fetch time). **Result: every output file byte-identical** (days.csv, all scoreboard and rule-test reports, `data/creo/*.md`, `data/forecast_error/*` incl. `model_weights.json` and `pairs.sqlite`, `data/thermal_zones/*`, the retrained `creo_model.txt`/`.json` (also identical to the committed model), and the replayed `docs/forecast.json`, `docs/index.html`, `predictions/*.csv`, `corrections/weighting_review.json`); the only difference is the gzip header time of the replayed archive file, whose contents are identical. `test_creo` gives `creo_raw_km = 9.411248817913823` on both.

### 1.6 Time gate (report mode, built 2026-11-29)

`src/pgforecast/timegate.py` puts each row a use reads into one group for that use's cut-off: **pass** (known at or before it), **would block** (known after), **can't tell**. **Report mode only: it changes no data and blocks nothing.** `scripts/time_gate_report.py` writes `data/receta/time_gate_report.md` (local).

When a row counts as known:
**Availability caveat (2026-12-02):** The existing gate uses assumed publication delays, not verified historical availability timestamps. GFS 7 h is contradicted by an 8 h GitHub log entry (2026-12-01); on 2026-12-02 at 08:46 UTC ECMWF returned the previous 18 UTC run rather than the 00 UTC run, and ICON returned an older run. `tests/test_receta.py` checks delays of returned runs, not the missing newer runs. Historical gated results therefore depend on the delay assumptions. Investigation reported locally (see DECISIONS.md); source research (TODO 25) precedes any change to delays, schedule or validation (TODO 26). Existing settings and benchmark results remain unchanged.

- forecast with `issue_time_utc`: issue time + the model's **publish delay** (`receta.PUBLISH_DELAY_H`: ECMWF **8.5 h** (30 log entries, 11 distinct runs, 7.07 to 8.20 h; changed from 9 h on 2026-11-29), GFS 7 h, ICON 5 h = the largest logged delay 6.46 / 4.22 h rounded up; `tests/test_receta.py` fails if a logged delay is larger than the value, which is the signal to revisit it). ACCESS-G: no delay known → can't tell.
- `src_forecast_prev` (lead N): Open-Meteo defines `_previous_dayN` as "the value predicted N×24 hours before valid time" (https://open-meteo.com/en/docs/previous-runs-api) and does not say which run. So `valid − N×24 h + delay` is an upper bound: pass if it is at or before the cut-off, otherwise can't tell (never would block).
- `src_forecast_hist` and any row with no issue time: can't tell.
- observations and flights: `valid_time_utc` (take-off for flights). BARRA-C2: the end of the hourly mean (HH:30 stamp + 30 min).

**Cut-off** (`receta.cutoff_day_ahead`): a lead-N forecast for local day D is made at **08:45 UTC on day D−N**, the evening run as scheduled in `daily.yml` (19:45 AEDT / 18:45 AEST). A scheduled run never starts early, so this is the earliest it can fetch. Per use (`receta.GATE_USES`): scoreboard (hist as lead 1; prev at its lead; BARRA B score same cut-off; flights = truth, not gated), creo_test (inputs lead 1; training-fold flights against the start of the test year, local), creo_train (inputs lead 1; flights against the training run), walk-forward train side (week W: the lead-1 cut-off of W's first day, for inputs and flights), walk-forward test side (Single Runs and prev at the row's lead), forecast_error (hist as lead 1, prev at its lead; BARRA = truth, not gated).

**First report (2026-11-29; rows = hourly rows in the flying window):**

| Use | Source | Pass | Would block | Can't tell | Leak |
|---|---|---|---|---|---|
| scoreboard (hist) | `src_forecast_hist` | 0 | 0 | 28,968 | L1 |
| scoreboard (hist) | BARRA-C2 B score | 0 | 130,494 | 0 | L9 (by design) |
| scoreboard d1 / d2 | `src_forecast_prev` | 2,624 / 2,622 | 0 | 17,284 / 17,280 | L1 |
| creo_test (LOYO) | `src_forecast_hist` | 0 | 0 | 28,968 | L1 |
| creo_test (LOYO) | flights in training folds (XContest / IGC) | 9,725 / 888 | 9,211 / 480 | 0 | L2 |
| creo_test (LOYO) | XContest day status ("nobody flew") | 0 | 0 | 1,695 | L5 |
| creo_train | `src_forecast_hist` / flights | 0 / 5,076 | 0 / 0 | 28,968 / 0 | L1, L10 |
| walk-forward train (52 weeks) | `src_forecast_hist` / flights (week × row) | 0 / 241,676 | 0 / 0 | 1,339,260 / 0 | L1, L6 |
| walk-forward test A (Single Runs) lead 1 / lead 2 | `src_forecast_single` | 2,844 / 2,844 | 1,416 / 1,416 (all ECMWF) with ECMWF at 9 h; **0 with 8.5 h** (first report) | 0 | L1 |
| walk-forward test B lead 1 / lead 2 | `src_forecast_prev` | 534 / 534 | 0 | 3,762 / 3,762 | L1 |
| forecast_error | `src_forecast_hist` / `src_forecast_prev` (7 points) | 0 / 42,014 | 0 | 366,378 / 260,176 | L1 |

First-report finding (ECMWF at 9 h): every ECMWF Single Runs row was blocked by 15 min (00 UTC + 9 h = 09:00 UTC vs the 08:45 UTC cut-off). With ECMWF at 8.5 h (00 UTC + 8.5 h = 08:30 UTC) every Single Runs row passes.


**The rule (2026-11-29).** Rows the gate marks "can't tell" or "would block" may be used for training and for benchmarks labelled as such. They may never be test inputs for a number that claims day-ahead skill. (Stated in `receta.py`'s docstring too.)

**Gate on for the walk-forward test (switched on 2026-11-29; the only use switched on; every other use stays report-only).** `scripts/creo_walkforward.py`, test side, Part A (Single Runs, each lead) and Part B (Previous Runs, each lead): a model's rows for a day are used only if **every flying-window hour of that model-day passes** the gate (`timegate.model_day_filter` / `gate_frame`); otherwise that model is left out for that day. A day with no model left is dropped. The training side is not gated. A part or lead with fewer than 30 test days gets no number ("too few days to score", the threshold of `creo_review.py`). Previous Runs rows carry no run time, so for lead N only the first hours of a window can be shown to be on time (`valid − N×24 h + delay` ≤ 08:45 UTC on D−N) and no model-day passes all six hours: **the gated Part B has 0 test days**. Its ungated numbers are still printed, as "B (benchmark)", under the line "Inputs not time-gated: a benchmark, not a measure of day-ahead skill." (`receta.UNGATED_LABEL`), and so is the A-vs-B section's B row. The same line is the first line of the scoreboard `--lead d1/d2` reports and the leave-one-year-out report (`creo_test.py` `report.md`). The scoreboard `--lead hist` report is unchanged. Nothing in the daily job uses the gate (none of the seven scripts in `daily.yml` imports `timegate`).

---

### 1.7 Historical test samples (TODO 35, 2026-12-12; CLOSED 2026-12-12 after ChatGPT's final independent review of the round 1 and 2 corrections; local Git checkpoint, not pushed; local development only, not in the daily job)

Actual implementation (design record and results: `design/data_foundation.md` F). `tests/samples/historical_v1/manifest.json` lists 98 existing weather files (referenced in place under `data/`, `forecast_archive/`) and 7 frozen Git-ignored samples in `data/test_samples/historical_v1/` (`freeze_record.json` holds how each was made), 1.429 GB in all. Per sample the manifest holds size, SHA-256, the content read from the file (dimensions, coordinates, decoded time axes, units, packing, missing counts, GRIB2 parameters and statistical processing, CSV headers and counts, SQLite schema and digests), provenance, evidence labels, explicit unknowns and coverage tags; the top-level `coverage` block maps every required source and technical characteristic to its samples (one partial: daylight saving in a local-time archive). Paths are relative to a sample root (`--root`, else `ALTURA_SAMPLE_ROOT`, else the repository root). `scripts/verify_test_samples.py` is read-only: safe path resolution (symbolic links refused), size, incremental SHA-256 (1 MiB buffer), content re-inspection (`netCDF4`, a pure-Python GRIB2 section walker, `csv`, `sqlite3` read-only, `gzip`/`json`) compared with the manifest, deterministic output, exit 0/1/2. `scripts/build_test_samples.py` creates the frozen samples (SQLite subset through the backup API from a read-only connection) and writes the manifest from the files; every write goes through one function (`publish_new`): approved Git-ignored base directory (`evaluations/todo35/` for ledgers and scratch, `data/test_samples/` for frozen samples, `tests/samples/` for the manifest), real parent directories only (no symbolic link, no `..`), the destination must not exist (no overwrite, no force option), exclusive temporary file, atomic hard-link publication, cleanup on failure; `freeze` and `manifest` refuse while their targets exist (the manifest is the checksum baseline and is never rebuilt by the tool). The verifier validates the manifest strictly (types, unique ids and paths, checksums, sizes, portable paths, cross-references; malformed input exits 2 with `MANIFEST ERROR` lines) and reports partial selections (`--only`) with a `selection:` line and a per-index cross-check status (performed / against the manifest record only / not performed). Checksums describe the files as they are now; they do not prove the original downloads were intact. Not built here (later stages, TODO 42-48): the shared integrity library, quarantine, interrupted-download recovery, manifest recovery. Tests: `tests/test_historical_samples.py` (55) and `tests/test_build_test_samples.py` (40; synthetic fixtures only). Round 2: the approved directory and every parent up to the repository root are checked with `lstat` (no symbolic link) before anything is resolved; the manifest check validates the index and companion values the GFS cross-check reads; a file in a directory position is a `PATH` error. Design record and reviews: `design/data_foundation.md` F9, F10.

## 2. Scripts and modules

"Job" = GitHub daily job. "Manual" = run by hand on the laptop. Every script is run from the project root with `.venv/bin/python`.

### 2.1 Daily job, in the order of `daily.yml`

| # | Script | Purpose | Reads | Writes | Notes |
|---|---|---|---|---|---|
| 1 | `scripts/collect_bom.py bright` | Save BOM half-hourly observations | BOM feed `IDV60801.<id>.json`; `sites/bright.yaml` `bom_stations` | `observations/<id>.csv` | Fails the job if a station fails (step `bom`) |
| 1b | `scripts/collect_ffwx.py bright` | Save the Mystic station's last 24 h as 10-minute full-resolution rows in the BOM layout | `https://www.freeflightwx.com/mystic/table.php?h=24&download=csv` (one request, no retry; `pip install pandas` in the step); `sites/bright.yaml` | `observations/ffwx_1234.csv` | `continue-on-error`: a Mystic failure never stops the dashboard; warns if the newest saved row is over 24 h old |
| 2 | `scripts/check_observations.py bright` | Report gaps > 3 h, stale (> 12 h) and sparse (median step ≥ 20 h) stations | `observations/` | stdout only | Never fails the run |
| 3 | `scripts/update_corrections.py bright` | Update bias bins from finished days: forecast made the evening before vs BOM obs, hours 09–17 local | `forecast_archive/`, `observations/`, `corrections/corrections.json`, `sites/bright.yaml` | `corrections/corrections.json` | Needs ≥ 6 paired hours per point/model/day |
| 4 | `scripts/weighting_review.py bright` | Equal vs weighted blend scored on station readings (leads 1–5, hours 11–16), bootstrap verdict; opens one GitHub issue at 30 days | `forecast_archive/`, `observations/`, `sites/bright/model_weights.json` | `corrections/weighting_review.json`; GitHub issue | stdlib only (no numpy in the job) |
| 5 | `scripts/calibrate_valley_wind.py bright` | Fit north wind at the Mystic station `ffwx_1234` (12:00–15:59 local, dry days; the station has no rain reading, so a day is skipped when the evening-before forecast averages ≥ 1.0 mm over 12:00–16:00 across models, or forecast rain is missing; a station with its own rain reading keeps the rain-reading filter) = k × forecast thermal strength; opens one issue at 30 days | `forecast_archive/`, `observations/ffwx_1234.csv`, rules | `corrections/valley_wind_calibration.json`; GitHub issue | Reports only; never changes `rules.yaml` |
| 6 | `scripts/wait_for_models.py` | Wait up to 75 min for the newest ECMWF/GFS/ICON runs; record which runs | Open-Meteo `data/<model>/static/meta.json` | `model_runs/latest.json`, `model_runs/log.csv` | Waits only when `GITHUB_EVENT_NAME=schedule`; never fails |
| 7 | `scripts/daily_forecast.py bright` | Fetch 4 models × 7 points (7 days), archive raw, apply corrections, score each model and day with the rules, blend (equal/weighted), detect fronts, run Creo (skipped only if `creo: paused` in `sites/bright.yaml`; on since 2026-12-01), log (with the rules `version`), render dashboard | Open-Meteo forecast API; `sites/`, `corrections/`, `model_runs/latest.json`, `creo_model.txt/json`, `model_weights.json` | `forecast_archive/`, `predictions/{log,weighting_log,creo_log}.csv`, `docs/` | Step `fc` is `continue-on-error`, then the job fails at the end if `bom` or `fc` failed. Output root = repo when `GITHUB_ACTIONS` is set, else `data/local_out/`. |
| 8 | commit step | `git add observations forecast_archive predictions model_runs corrections docs`; commit "Daily update <date>"; pull --rebase; push | — | git | Cron `45 20 * * *` and `45 8 * * *` UTC (07:45 and 19:45 AEDT; one hour earlier local in AEST) plus manual dispatch |

`daily_forecast.py` internals worth knowing: scoring is done **per model** on the window hours, then averaged ("old way") and, in parallel, on a per-variable blend of the models ("equal" and "weighted"); the published numbers come from the blend named by `MODEL_WEIGHTING` env var → `sites/bright.yaml` `model_weighting` → fallback `"equal"` (`daily_forecast.py:31`). Gaps in one model (e.g. ECMWF has no boundary-layer height) are filled with the mean of the other models (`fill()`, line 85). Corrections modify the hourly lists **in place after the raw archive is written** (lines 69–77), so scoring and Creo see corrected values, the archive keeps raw ones. Creo step is wrapped in try/except: any failure drops the panel and the job carries on.

### 2.1a Operating modes (2026-12-06; committed as `0058a53` and deployed; tested in a local sandbox replay (not independently reproduced); verified from GitHub 2026-12-06: remote `main` `c023933` has `operating_mode: collection_only`, `docs/forecast.json` with `suspended: true` and `days: []`, and the manual "Daily update" runs on `0058a53` and `c3b90a4` concluded success; no scheduled run in this mode observed yet)

`sites/bright.yaml` `operating_mode` (`collection_only` now; `forecasting` = the table above exactly as before), overridden by the GitHub variable `OPERATING_MODE` (empty = use the file). Resolved by `src/pgforecast/opmode.py` in the first job step (`scripts/operating_mode.py`, step id `mode`, `continue-on-error`, writes `forecasting=true|false` to the step outputs). An unknown value, an unreadable site file or a crashed step all give `collection_only`; the final step turns the run red when `mode` failed.

| Step in `collection_only` | Runs? | Notes |
|---|---|---|
| 0 mode | yes | new |
| 1 `collect_bom.py`, 1b `collect_ffwx.py`, 2 `check_observations.py` | yes | unchanged |
| 3 `update_corrections.py`, 4 `weighting_review.py`, 5 `calibrate_valley_wind.py` | **skipped** | `if: steps.mode.outputs.forecasting == 'true'`; LightGBM install skipped too |
| 6 `wait_for_models.py` | yes | model run availability log (`model_runs/`) |
| 6b `scripts/collect_forecasts.py bright` (step `collect`) | yes (new) | Raw archive only: same request (models `receta.MODELS_DAILY`, all 7 points, every variable incl. 900/850/800/700 hPa winds, 7 days, local-time hours) and same file format as step 7; `src/pgforecast/rawfetch.py` holds the code, `daily_forecast.py` keeps its own copy (`tests/test_rawfetch.py` fails if variables, URL, request settings or file keys drift). `fronts` is always `[]`. Never overwrites a file; writes atomically; a model that fails goes to `models_failed`; exit 1 only when every model fails. Reads only `sites/<id>.yaml`, Receta and `model_runs/latest.json` (an unreadable one gives empty `model_runs`). |
| 6c `scripts/write_suspended_page.py bright` (step `suspended`) | yes (new) | Writes `docs/index.html` (notice, no scores, no percentages), `docs/forecast.json` (`suspended: true`, `days: []`, `last_forecast_local` kept from the last real forecast, `suspended_since`), and copies `pwa/` into `docs/`. `pwa/sw.js` cache renamed `mystic-v2`: the activating worker deletes every other cache, so cached forecast pages and `forecast.json` of `mystic-v1` are removed. |
| 7 `daily_forecast.py` | **skipped** | no scoring, corrections applied, blend, fronts, Creo, `predictions/*` rows or forecast dashboard |
| 8 commit step | yes | unchanged `git add` list; `predictions/` and `corrections/` have no changes to add |
| final step | yes | red if `mode`, `bom`, `fc`, `collect` or `suspended` failed |

Raw archiving does not depend on scoring, corrections, Creo or the dashboard in this mode (tested by breaking rules, corrections, weights, the Creo model and the prediction log). In `forecasting` mode the archive is still written inside `daily_forecast.py`, as before. Reactivation = set `operating_mode: forecasting` or `OPERATING_MODE=forecasting`; the corrections catch up on the days missed from the archive and observations (`update_corrections.py` uses each day once, from `last_day`). Tests: `tests/test_opmode.py` (mode rules, script outputs, workflow gating), `tests/test_rawfetch.py`, `tests/test_suspended.py`.

### 2.2 Source modules (`src/pgforecast/`)

`rawarchive.py` (Stage 1, local only, 2026-12-06; schema version 2 added in Stage 2): see section 5.1b; not part of the daily job. `rawalign.py`, `covmonitor.py`, `coverage_register.py`, `pointids.py` (Stage 2, closed 2026-12-07, local only, committed, NOT deployed): see section 5.1c. `archivestore.py` (Stage 3, closed 2026-12-07 after independent verification; committed as `0c4d701` on 2026-12-07 and pushed; NOT deployed): see section 5.1d.

| Module | Purpose | Used by |
|---|---|---|
| `rules.py` | `score_day(h, rules, launch_elev)` → XC %, acro %, per-rule factors, key numbers; `acro_window_score`; smoothing functions `below`/`above`; rough thermal and cloud-base estimates (`_window_features`) | job, scoreboard, Creo scripts |
| `rules_config.py` | Load and validate `rules.yaml`; `limits()` for the (retired) AI opinion | job, scripts |
| `blend.py` | Per-variable weighted blend of models (circular mean for directions) | job, weighting_review |
| `corrections.py` | Rolling bias bins (add/multiply), status learning → validating → active/off, `apply_hourly`; `apply_point` skips points with `apply_corrections: false` (Mystic: learn-only, decided 2026-11-30 after the flights benchmark; bins and dashboard table stay, nothing is applied, so Creo gets uncorrected Mystic inputs; a Mystic variable may be applied only after it passes a flights benchmark) | job |
| `opmode.py` | `resolve(cfg, env)` → `forecasting` or `collection_only` (env var > site file > default forecasting; unknown = collection_only) | `scripts/operating_mode.py` |
| `rawfetch.py` | Raw Open-Meteo fetch for all models/points, merge, atomic archive write (no scoring) | `scripts/collect_forecasts.py` |
| `suspended.py` | The "forecasting suspended" dashboard page | `scripts/write_suspended_page.py` |
| `fronts.py` | Cold/warm front detection from model-average pressure, 850 hPa temperature and wind direction; day labels pre/post-frontal | job (info only) |
| `valley.py` | Valley-wind calibration maths (`MIN_DAYS = 30`) | calibrate script |
| `summary.py` | Plain-English day text, `NOGO_BELOW = 15`, best window, deal-breaker | job, render |
| `render.py` | Builds `docs/index.html` (`OPEN_DAYS = 3`) | job |
| `creo.py` | Creo helpers: `model_features`, `day_features`, `predict_day`, `hard_limit`, rating words and calibration, panel text, bootstrap and Spearman helpers | job (if numpy+lightgbm), creo scripts |
| `receta.py` | Receta: the in-scope definitions and the helpers `Site.window`, `Site.day_labels`, time-gate cut-offs and publish delays (§1.5) | job, every analysis script |
| `timegate.py` | Time gate: `known_at`, `classify`, `day_ahead_cutoffs`, `summary`; `model_day_filter` / `gate_frame` (on for the walk-forward test inputs; report-only elsewhere) (§1.6) | `creo_walkforward.py`, `time_gate_report.py` |
| `scoreboard.py` | Pure scoreboard maths: bands, Spearman, `build_day_labels` (comp weight now required when comp days are given), misses; `is_free_day` = Receta's | scoreboard, Creo scripts |
| `forecast_error.py` | Forecast-vs-BARRA maths, bilinear interpolation, height/lapse adjustment (`LOCAL_HOURS` moved to Receta) | forecast_error scripts, scoreboard |
| `xcontest.py` | Parse saved XContest pages, month/day status | `import_xcontest.py` |
| `igc.py` | IGC/GPX parser, thermal finder, schema, retime | `import_igc.py` |
| `tzlookup.py` | Timezone from coordinates (`timezonefinder`, Australian border rules, `sites/timezones.yaml`) | `igc.py` |
| `ffwx.py` | FreeFlightWx CSV → 10-minute averages | `fetch_ffwx.py` |
| `chatlog/` (`parsers, extract, llm, store, batch`) | WhatsApp/Telegram parsing, message → label via a local or Anthropic model, hashing | `import_chats.py` |
| `ai_opinion.py` | AI second opinion (Anthropic Messages API). **Retired from the job; kept unused.** | tests only |
| `sourcetables.py` | Time-stamped source tables: builders for `data/source_tables.sqlite`, the freshness check (`StaleSourceError`), the loaders every reader uses, `verify()`, UTC/DST helpers (§1.4) | `build_source_tables.py`, scoreboard, Creo scripts, forecast-error scripts, `thermal_zones.py` |
| `schema.sql` | Table definitions for `forecast.sqlite` | `fetch_forecasts.py`, `init_db.py` |

### 2.3 Manual scripts, grouped

**Forecast history and weather reference**
| Script | Purpose / inputs → outputs |
|---|---|
| `init_db.py` | Open-Meteo elevation API + `sites/<id>.yaml` → `site` and `point` tables |
| `fetch_forecasts.py [site] [--until D]` | Open-Meteo Historical Forecast and Previous Runs APIs → `fc`, `fetch_log`. Resumable; stops cleanly at the daily limit. |
| `fetch_single_runs.py [--workers 3]` | Open-Meteo Single Runs API → `data/single_runs/`. ~30 s per request; stops on any error. Generic user-agent. |
| `fetch_barra2.py [site]` | NCI THREDDS OPeNDAP → `data/barra2/`. Resumable. |
| `build_source_tables.py [--only …] [--rebuild] [--verify]` | The originals in §1.4 → `data/source_tables.sqlite` (time-stamped copies). Incremental, safe to rerun, ~2 min from scratch. **Run it after anything that changes an original**, or the readers stop with `StaleSourceError`. |
| `fetch_era5.py` | Copernicus CDS → `data/raw/era5/` (see CLAUDE.md for the request rules). Runs as `era5.service`; **do not touch**. State 2026-12-12 (verified): service inactive and disabled, no ERA5 process running; local data 2008-01 to 2009-10 single levels only (`design/data_foundation.md` D1-D2). |
| `fetch_era5_recent.py [--from YYYY-MM] [--to YYYY-MM] [--refresh-preliminary] [--estimate]` | Copernicus CDS → `data/raw/era5_recent/`: hourly, 2022-01 to ~6 days ago, every refit variable, one request per dataset per month, newest first, one request at a time, re-attaches to queued jobs (`jobs.json`), stops if the estimate is over half the free disk. Run with nohup (CLAUDE.md). Not running since the 2026-12-02 laptop shutdown; working copy has an uncommitted `LATEST_LAG_DAYS` 6 to 7 edit (five tests fail against it). |
| `fetch_bom_dwo.py [yyyymm] [ids]` | BOM climate pages → `data/bom_dwo/` |
| `fetch_ffwx.py` | FreeFlightWx table → `data/ffwx/mystic.csv`. systemd user timer `ffwx.timer` 12:00, `Persistent=true`. |
| `verify_test_samples.py [--root D] [--manifest F] [--only ID…] [--no-content] [--no-scan] [--json]` | Read-only verifier of the historical test samples (§1.7): manifest + sample root → pass/fail per sample, exit 0/1/2. Local. |
| `build_test_samples.py ledger OUT|freeze|manifest|compare` | `ledger` writes only a NEW file inside `evaluations/todo35/`; `freeze` and `manifest` create the frozen samples and `tests/samples/historical_v1/manifest.json` from the files and **refuse while the targets exist** (no force option); `compare` reads. Never overwrites or changes an original (§1.7). Exit 2 and `REFUSED:` on a refusal. Local. |

**Labels (what pilots did)**
| Script | Purpose |
|---|---|
| `import_xcontest.py [--summary]` | Saved pages in `xcontest_pages/*/` → `xcontest_flights.sqlite` (rebuilds month/day status; warns on incomplete months). Never fetches from XContest. |
| `import_igc.py <folder> [--summary-only]` | `igc_files/<pilot>/` → `igc_flights.sqlite`; re-tags all flights against `launches.yaml`. |
| `import_chats.py <files> [--default-site] [--backend] [--dry-run]` | Chat exports → `chat_labels.sqlite` via a model (local by default; `--backend anthropic` sends scrubbed text to the Claude API; cost-capped). |

**Analysis (read-only unless noted)**
| Script | Purpose / outputs |
|---|---|
| `barra_terrain.py` | BARRA orography vs Open-Meteo elevation → `data/forecast_error/elevations.json` (downloads `orog.nc` once) |
| `forecast_error.py [site]` | Archive vs BARRA-C2 at 11–16 local → `data/forecast_error/{error_summary.csv,pairs.sqlite,priors.json,barra_points.pkl}` and `priors_slim.json` (nothing in `sites/`) |
| `forecast_error_report.py` | → `data/forecast_error/report.md` |
| `forecast_error_stations.py [--hour 15]` | Archive vs BOM DWO readings → `station_*.csv`, `station_pairs.pkl` |
| `model_weights.py [--publish]` | Weights = 1/(error after best bias fix)² per variable → `data/forecast_error/model_weights.json`; `--publish` writes committed `sites/<site>/model_weights.json` |
| `validate_corrections.py` | Tests BARRA priors and station-learned corrections against station readings → `correction_validation.csv` |
| `scoreboard.py [--from D] [--lead hist|d1|d2] [--launch id] [--out DIR] [--rebuild-barra]` | Rules' XC % (A: archive, B: BARRA-C2) vs flown/best distance → `<--out>/{report,days}[_d1].md/csv`. **Default `--from 2022-01-01`; scores complete XContest months only; default `--out data/scoreboard/latest/`** (never overwrites the saved reports in `data/scoreboard/`; the BARRA cache stays in `data/scoreboard/`). |
| `thermal_zones.py [--split ring|ew|2d]` | East/west thermals vs BARRA weather (pilot1) → `data/thermal_zones/` |
| `time_gate_report.py` | Time gate, report mode (§1.6): pass / would block / can't tell per use and source → `data/receta/time_gate_report.md`. Read-only, ~8 s. |

**Creo**
| Script | Purpose / outputs |
|---|---|
| `creo_test.py` | Leave-one-year-out LightGBM test → `data/creo/report.md`. Defines `PARAMS`, `FEATURES`, `dataset()`, `loyo()` reused by the others. Not in the job. |
| `creo_train.py` | Trains on every usable day, **overwrites `sites/bright/creo_model.txt`**, appends a version to `creo_model.json` (cuts, curve, counts). Not run for this baseline. |
| `creo_review.py [--log] [--rules VERSION]` | Scores `predictions/creo_log.csv` (rows with lead ≥ 1 only; ONE rules version, default the newest row's; versions never pooled) against imported flights (days the model trained on excluded) → `data/creo/review.md` |
| `creo_walkforward.py [--embargo-days N] [--out NAME]` | Weekly retrain from 2025-12-01, test on forecasts issued 1 and 2 days ahead (A: Single Runs; B: Previous Runs) → `data/creo/<NAME>.md` |

**Other:** `make_icons.py` (Pillow → `pwa/icons/`), `commit.sh` (add code paths, commit with the Claude co-author trailer, pull --rebase --autostash, push), `tests/` (19 `unittest` files; see §7).

---

## 3. Data-flow table

Which script reads and writes what. `Committed` stores are marked (c); everything else is local. Store names are as in §1.

| Script | Reads | Writes |
|---|---|---|
| `collect_bom.py` | BOM feed; `sites/bright.yaml` | `observations/` (c) |
| `collect_ffwx.py` | FreeFlightWx table (h=24); `sites/bright.yaml` | `observations/ffwx_1234.csv` (c). Impossible-value check (2026-11-30): before averaging, `ffwx.drop_impossible` blanks impossible raw values (one reading at a time, never corrected): temp outside -15 to 50 C; dew point outside -40 to 40 or more than 1 C above that reading's temp; any wind speed outside 0 to 250 km/h; wind Max below Min drops all three speeds; realQNH (Pa in the table) outside 930 to 1080 hPa. Limits are design assumptions in `ffwx.LIMITS`. `collect_ffwx.py` prints the counts. Rows already saved are not changed. |
| `check_observations.py` | `observations/` | — |
| `update_corrections.py` | `forecast_archive/`, `observations/`, `corrections/corrections.json`, `sites/bright.yaml` | `corrections/corrections.json` (c) |
| `weighting_review.py` | `forecast_archive/`, `observations/`, `sites/bright/model_weights.json` | `corrections/weighting_review.json` (c); GitHub issue |
| `calibrate_valley_wind.py` | `forecast_archive/`, `observations/ffwx_1234.csv`, `rules.yaml` | `corrections/valley_wind_calibration.json` (c); GitHub issue |
| `wait_for_models.py` | Open-Meteo run meta | `model_runs/` (c) |
| `daily_forecast.py` | Open-Meteo forecast API; `sites/`; `corrections/corrections.json`; `corrections/valley_wind_calibration.json`; `model_runs/latest.json`; `creo_model.txt/json`; `model_weights.json`; `predictions/log.csv` | `forecast_archive/`, `predictions/log.csv`, `weighting_log.csv`, `creo_log.csv`, `docs/` (all c) |
| `fetch_forecasts.py` | Open-Meteo Historical Forecast and Previous Runs APIs; `sites/bright.yaml`; `schema.sql` | `data/forecast.sqlite` (`fc`, `fetch_log`) |
| `init_db.py` | Open-Meteo elevation API; `sites/<id>.yaml` | `data/forecast.sqlite` (`site`, `point`) |
| `fetch_single_runs.py` | Open-Meteo Single Runs API | `data/single_runs/` |
| `fetch_barra2.py` | NCI THREDDS | `data/barra2/` |
| `barra_terrain.py` | NCI orography file; Open-Meteo elevation | `data/forecast_error/{orog.nc,elevations.json}` |
| `forecast_error.py` | `source_tables.sqlite` (`src_forecast_hist/prev`, `src_reanalysis_barra_index` → the `barra2/` files), `elevations.json`, `sites/bright.yaml` | `data/forecast_error/{barra_points.pkl,error_summary.csv,pairs.sqlite,priors.json}`; `data/forecast_error/priors_slim.json` |
| `forecast_error_report.py` | `error_summary.csv`, `pairs.sqlite` | `data/forecast_error/report.md` |
| `fetch_bom_dwo.py` | BOM climate pages | `data/bom_dwo/` |
| `forecast_error_stations.py` | `source_tables.sqlite` (`src_forecast_hist/prev`), `barra_points.pkl`, `data/bom_dwo/` (original files) | `data/forecast_error/{station_pairs.pkl,station_summary.csv,station_vs_barra.csv,barra_vs_station.csv}` |
| `model_weights.py` | `station_pairs.pkl`, `pairs.sqlite` | `data/forecast_error/model_weights.json`; with `--publish` **`sites/bright/model_weights.json` (c)** |
| `validate_corrections.py` | `pairs.sqlite`, `station_pairs.pkl` | `data/forecast_error/correction_validation.csv` |
| `import_xcontest.py` | `xcontest_pages/*/`; `data/chat_salt` | `data/xcontest_flights.sqlite` (then run `build_source_tables.py`) |
| `import_igc.py` | `igc_files/<pilot>/`; `sites/launches.yaml`, `timezones.yaml`; `data/chat_salt` | `data/igc_flights.sqlite` (then run `build_source_tables.py`) |
| `import_chats.py` | chat exports; `sites/bright.yaml`; local or Anthropic model; `data/chat_salt` | `data/chat_labels.sqlite` |
| `scoreboard.py` | `source_tables.sqlite` (`src_forecast_hist/prev`, `src_flight_xcontest`, `src_flight_igc`, `src_reanalysis_barra_index` → `barra2/`), `xcontest_flights.sqlite` (month/day status only), `chat_labels.sqlite` (columns only), `elevations.json`, `sites/bright.yaml`, `rules.yaml`, `calendar.yaml` | `<--out>/{report,days}[_d1].md/csv`, `barra_mystic.pkl/.stamp` |
| `creo_test.py` | as `scoreboard.py` (runs its code with `--from 2022-01-01`; hist forecasts through `src_forecast_hist`) | `data/creo/report.md` |
| `creo_train.py` | as `creo_test.py` | `sites/bright/creo_model.txt`, `creo_model.json` (c) |
| `creo_review.py` | `predictions/creo_log.csv`, `creo_model.json`, labels (as scoreboard) | `data/creo/review.md` |
| `creo_walkforward.py` | as `creo_test.py` + `source_tables.sqlite` (`src_forecast_single`, `src_forecast_prev`) | `data/creo/<name>.md` |
| `thermal_zones.py` | `source_tables.sqlite` (`src_flight_igc_unique`, `src_thermal_igc`, `src_reanalysis_barra_index` → `barra2/`) | `data/thermal_zones/` |
| `fetch_ffwx.py` | FreeFlightWx | `data/ffwx/mystic.csv` (the daily run makes `src_obs_ffwx` stale until `build_source_tables.py` runs) |
| `fetch_era5.py` | Copernicus CDS | `data/raw/era5/` |
| `fetch_era5_recent.py` | Copernicus CDS | `data/raw/era5_recent/` |
| `build_source_tables.py` | `forecast.sqlite`, `single_runs/`, `forecast_archive/`, `observations/`, `ffwx/mystic.csv`, `xcontest_flights.sqlite`, `igc_flights.sqlite`, `barra2/` (names, sizes, time axes only) | `data/source_tables.sqlite` |
| `make_icons.py` | — | `pwa/icons/` (c) |

Chain for the live product: `collect_bom` → `update_corrections` → `daily_forecast` (reads corrections, writes archive/predictions/docs) → GitHub Pages. Chain for Creo: `import_xcontest` + `import_igc` + `fetch_forecasts` → `creo_test` (check) → `creo_train` (writes the model the job loads) → `daily_forecast` (logs `creo_log.csv`) → `creo_review`.

---

## 4. Hard-coded definitions

### 4.1 Flying window, hours and heights

| Definition | Value | Where |
|---|---|---|
| Flying window (config) | `["11:00", "16:00"]` inclusive = 6 hourly values | `sites/bright.yaml:5`, read only by **Receta** (`receta.site().flying_window_local`) |
| Same, as code fallback / integer hours | (gone) `range(11, 17)` = `receta.site().window_hour_range`; string test `in_window_hhmm`; hour test in `Site.window` | **Receta** (§1.5); the old copies in `daily_forecast.py`, `scoreboard.py`, `forecast_error.py`, `weighting_review.py` were removed |
| Valley-wind window | forecast side 12:00–16:00 inclusive (`calibrate_valley_wind.py:22`); observation side `12 <= hour < 16` (`:49`) | `scripts/calibrate_valley_wind.py:22, 49` |
| Bias-correction hours | 09:00–17:00 local, `range(9, 18)` | `src/pgforecast/corrections.py:17` |
| Dashboard hourly strip | 09:00–17:00, `range(9, 18)` | `scripts/daily_forecast.py:161, 188` |
| Hours shown in the wind table | 11:00, 13:00, 15:00 | `scripts/daily_forecast.py:107` |
| Minimum hours with data for a day to be scored | 4 of 6 (`MIN_HOURS_SCORED`; scoreboard, creo_test); the dashboard: 1 (`MIN_HOURS_DASHBOARD`) | **Receta** |
| Days published | next 6 (`[:6]` from today); 7 requested from Open-Meteo | `daily_forecast.py:137, 44` |
| Days shown open on the page | 3 | `src/pgforecast/render.py:151` |
| Launch height | 797 m ASL (config, read through **Receta** `launch_height_m`; `render.py` still shows `cfg["launch_height_m"]`); Open-Meteo elevation of the point in the DB is 786 m; ECMWF 9 km grid ≈ 709 m (`PHASE3_NOTES.md`) | `sites/bright.yaml:20`; `forecast.sqlite point` |
| Launch above landing | 477 m | `sites/bright.yaml:21` |
| Nominal height of pressure levels | 900 hPa ≈ 1,000 m, 850 ≈ 1,500 m, 800 ≈ 2,000 m, 700 ≈ 3,000 m (labels only) | `daily_forecast.py:23` |
| "Acro height" levels | 900, 850, 800 hPa | `rules.yaml:63` |
| Height words in Creo text | "1,500 m" for 850 hPa, "3,000 m" for 700 hPa | `src/pgforecast/creo.py` (`_phrase`) |
| Models used and their order | **Receta**: `MODELS_DAILY` = `gfs_seamless, ecmwf_ifs025, icon_seamless` (ACCESS-G removed 2026-12-01) (GFS is the "best model" for wording; dashboard, scoreboard, Creo); `MODELS_SINGLE_RUNS` = gfs, ecmwf, icon (walk-forward A); `MODELS_RANKED` = ecmwf, gfs, icon (`model_weights.py`, `forecast_error_stations.py`) | Receta; still own lists (out of scope): `calibrate_valley_wind.py:16`, `update_corrections.py:39`, `validate_corrections.py:15`, `fetch_single_runs.py:14`, `wait_for_models.py:9` |
| Forecast points | 7 (`sites/bright.yaml:9-15`) | |
| Day label time-zone | `Australia/Melbourne` | `sites/bright.yaml:4`, read only by **Receta** (`receta.site().timezone`; the copies in `forecast_error_stations.py`, `forecast_error.py`, `sourcetables.ARCHIVE_TZ`, `ffwx.py` now ask Receta) |

### 4.2 XC and acro rules (`sites/bright/rules.yaml`, line numbers in that file)

**Design checkpoint 2026-12-05 (not runtime):** Finalised acro design in `design/acro_rules.md` (TODO 29 complete) supersedes conflicting v3.2 plans and old-acro shadow comparison prerequisite. First official pilot-derived baseline only after separately approved implementation and regression testing; old versions archived. Signed northerly/southerly averaging over 900/850/800 hPa and westerly max across the same three levels, no geometric altitude cutoff (amended 2026-12-06); no new missing-data default. Shared seasonal XC and acro windows approved as design 2026-12-06 (summer 11:00–17:00, autumn 11:00–16:00, winter 12:00–14:00, spring 11:00–17:00; not implemented, not validated). No shear score initially. Summer three independent ratings and IGC files; future improvements need time-gated evidence. Current `score_day` explicitly accesses old gust/shear/strong-thermal sections and `acro_window_score` applies separate caps; YAML-only change insufficient. TODO 31–33 implementation/evidence/deferred shear, TODO 30 XC window validation. Live rules, shared safety limits and 11:00–16:00 window unchanged. No runtime change authorised. Sections below describe live/historical implementation, not the future design.

`version: v3.1_pilot_rules` (line 1) since 2026-12-01 (Fabian's decision, no switch-gate test: v3 with four pilot-based changes. **XC launch direction** `direction.xc_bands` (XC only; from <= wind from < to; calm hours under `calm_below_kmh` score 1.0): 270 to 22.5 = 1.0, 22.5 to 45 = 0.85, 45 to 135 = 0.30; 135 to 247 southerly = the valley-wind allowance as before; 247 to 270 = 0; acro keeps `launch_arc_deg`. **Rain** `zero_at_mm` 1.0 (XC and acro). **XC gust rule removed** (acro keeps its gust rule). **XC cloud base** `xc.cloud_base.full_score_above_launch_m: 1000` (10% per 100 m above launch, straight line). Everything else as v3. The frozen original v3_pilot_rules is in `rules_v3.yaml` and is logged daily beside the live set via `logged_rule_sets`. From now on every rule change is a new version that goes live only through the switch gate. Creo is paused until retrained on v3.1; hand-written set; the v4_flight_data_rules set below was live 2026-11-30 to 2026-12-01 and is frozen in `rules_v4.yaml`). v4_flight_data_rules = **XC limits built from Mystic flight data** (`scripts/rules_build.py`, frozen limits `data/rules_build/frozen_limits.json`, hash 97dc7ffa...c2a8); **acro rules hand-written**, unchanged. The hand-written v3_pilot_rules set is also frozen in `sites/bright/rules_v3.yaml`.

**Rule version tags (renamed 2026-12-01; file names unchanged).**

| Old tag | New tag | File |
|---|---|---|
| `rules-v3` | `v3_pilot_rules` | `sites/bright/rules.yaml` (live) and frozen `rules_v3.yaml` |
| `rules-v4` | `v4_flight_data_rules` | `sites/bright/rules_v4.yaml` (frozen) |
| `rules-v5` | `v5_hybrid_rules` | `sites/bright/rules_v5.yaml` (candidate, failed its test, not live) |

Naming pattern for future versions: `vN_refit_YYYY-MM` (N = the next version number, YYYY-MM = the month the refit was built). Existing log rows (`log.csv`, `weighting_log.csv`, `creo_log.csv`, and any others) keep the old tags and were not rewritten; new rows carry the new tag, so a log holds both spellings of v3 (`rules-v3` before 2026-12-01, `v3_pilot_rules` after). Old tags are mapped to the new ones in `scripts/creo_review.py` (`TAG_ALIASES`), so the review counts both spellings as one set.

Score of a rule: 100 % comfortably inside the limit, ≈ 90 % at the limit, 0 % at `zero_at`; day score = weakest rule (`rules.py:36-46`, `rules.py:133`). Smoothing margin `full_score_margin: 0.25` (`rules.yaml:108`, and default argument `rules.py:36, 42`).

Which XC rules are scored is read from the `xc:` block: a rule is scored only if its section is there (`rules.py:164-181`), so `rules_v3.yaml` (with `launch_direction: true`, gusts, ceiling and the mixing-height thermals) still scores exactly as v3.

| Rule | Values | Line |
|---|---|---|
| Direction (**acro only** since v4): launch arc 315→45 (NW–N–NE); calm below 6 km/h; unflyable arc (850 hPa) 135→247 above 25 km/h; southerly arc 135→247, valley wind 6 km/h per m/s thermal, fade 3 km/h | | 15–23 |
| Rain in window: limit 0.2 mm, zero at 2.0 mm (XC and acro) | | 27–28 |
| CAPE: limit 800, zero at 1800 J/kg (XC and acro) | | 30–31 |
| XC strong southerly aloft (hard limit): 0 % when the 850 hPa wind is from `direction.unflyable_arc_deg` and over `unflyable_min_850_kmh` (the same values and test acro's direction rule uses); no verdict without 850 hPa data | `southerly_aloft: true` | 34 |
| XC launch wind: 20 / 32 km/h | | 35–37 |
| XC 850 hPa wind: 16 / 24 km/h | | 38–40 |
| XC sunshine (shortwave radiation, window mean): ≥ 520, zero at 380 W/m2 | | 41–43 |
| XC thermals, estimate WITHOUT mixing height (climbs reach cloud base, capped 2500 m; `key.thermal_xc_ms`): ≥ 1.2 m/s, zero at 1.0 | `uses_mixing_height: false` | 44–47 |
| Removed from XC in v4: gusts, launch direction (arc, southerly/westerly launch), ceiling | | |
| Acro launch wind 15 / 25; gusts 25 / 40; 850 hPa 20 / 38; shear 15 / 35 km/h | | 50–61 |
| Acro northerly aloft: 5 → 20 km/h, max penalty 0.30, climb 600 → 1800 m above launch, share 0.33 | | 64–70 |
| Acro westerly aloft: weights WSW 0.5, W 1.0, WNW 1.0; limit 8, zero 25 km/h, floor 0.30 | | 71–75 |
| Acro strong thermals: 2.5 → 4.0 m/s, floor 0.60 (estimate WITH mixing height, `key.thermal_ms`) | | 76–79 |
| Acro height: ≥ 1400 m above launch, zero at 400 | | 80–82 |
| Acro window strip: thermals ≥ 1.5 m/s (zero at 1.0); climb ≥ 1000 m above launch (zero at 600) | | 84–91 |
| Fronts: 6 h window, cold drop 4 °C, warm rise 4 °C, pressure fall 1.0 / rise 1.5 hPa, wind arcs, pre-frontal 36 h, post-frontal 48 h | | 93–105 |
| Estimates: cloud base 125 m per °C of (T − Td); heat fraction 0.3; climb fraction 0.7; depth cap 2500 m | | 111–115 |
| Ratings: Good ≥ 65 %, Marginal ≥ 35 %, "pulling down" below 0.9 | | 117–120 |
| Physics constants in code: sunshine/1200 → heat flux; `9.81/300`; cube root (Deardorff w*) | `rules.py:109-114` | |
| Southerly "valley wind beats it" logic (acro); strong 850 hPa southerly aloft is a hard no-go (acro direction rule, XC `southerly_aloft`) | `rules.py:136-160` | |
| Safety limits, never fitted from data (2026-11-30): rain in window (0.2 / 2.0 mm), CAPE (800 / 1800), strong southerly aloft (850 hPa 135-247° over 25 km/h). Gusts are not a safety limit and may be fitted like other inputs | `sites/bright/rules.yaml` | |
| Data-built XC rules: **live 2026-11-30 to 2026-12-01 (v4_flight_data_rules), then v3_pilot_rules restored 2026-12-01**. Built on 2022-2023, tested once on 2024-2026: measured inputs (station + BARRA-C2) 0.749 vs 0.665, +0.083 (95% range +0.017 to +0.150); forecast inputs (main test, `src_forecast_hist`, not time-gated) 0.762 vs 0.716, +0.045 (+0.007 to +0.085), which passed the fixed decision rule; time-gated day-ahead Single Runs (secondary, report only): new set worse, lead 1 -0.052 (-0.101 to -0.004), lead 2 -0.064 (-0.111 to -0.012). Fabian switched on the main result. `rules_build.py` scores rain/CAPE from 3-decimal rule factors, so its XC % can be 1 point off the live one when rain or CAPE is the weakest rule (`tests/test_rules_build.py`). | `scripts/rules_build.py`, `data/rules_build/` | Refits: TODO "Rule refit cycle". |

### 4.3 Calendar, comp days, labels

| Definition | Value | Where |
|---|---|---|
| Bright Open weeks (comp days) | 2022-02-05..11, 2023-02-11..18, 2024-02-10..16, 2025-02-09..15, 2026-01-16..23 | `sites/bright/calendar.yaml:37-43` |
| Comp-day distance weight | 0.5 (a guess); count weight 0; `flyable` kept | `calendar.yaml:45`, read by **Receta** (no code default any more; required when comp weeks are listed); applied in `scoreboard.build_day_labels` |
| Public holidays (weekday ones, 2024–2026) | typed from memory | `calendar.yaml:5-34`, read only by **Receta** |
| Free day | Saturday, Sunday or listed holiday | **Receta** `is_free_day` (`scoreboard.is_free_day` is the same function) |
| Unknown months (left out of scoreboard and Creo entirely) | 2025-09, 2025-10, 2025-11 | `calendar.yaml:49-52`, read only by **Receta** |
| Month tolerance | a month short by ≤ 2 flights counts as complete | **Receta** `MONTH_TOLERANCE` (used by `xcontest.py`) |
| Tandems | class `T` excluded from distances | **Receta** `TANDEM_CLASS` (labels, the `xc_flight_graded` view, `import_xcontest.py`) |
| XC "went XC" | best flight ≥ 20 km | **Receta** `XC_KM` (`creo_train.py`, `creo.py` `_xc_times`) |
| Short flight for the miss list | < 20 km | `src/pgforecast/scoreboard.py:10` |
| Low / high % for splits | < 40 / ≥ 60 | `src/pgforecast/scoreboard.py:11` |
| Bands | 0–20, 20–40, 40–60, 60–80, 80–100 | `src/pgforecast/scoreboard.py:8` |
| Scoreboard start | `--from 2022-01-01` default | **Receta** `LABEL_START` |
| Creo training start | 2022-01-01 (`creo_test.py` passes `--from LABEL_START`) | **Receta** `LABEL_START` |
| Chat label weight | 0.3 | `chatlog/store.py:26` |
| Pilot hash | SHA-256 of salt + name, 16 hex chars | `chatlog/store.py` |

### 4.4 Creo

| Definition | Value | Where |
|---|---|---|
| Rating words | Poor, Fair, Good, Great | `creo.py:124` |
| Rating bounds (median actual best flight) | < 5 km Poor, 5–20 Fair, 20–50 Good, ≥ 50 Great; `calibrate_cuts(bounds=(5,20,50), k=101)` | `creo.py:143` |
| Current cut points (estimate, km) | 5.838 / 13.632 / 49.344 | `sites/bright/creo_model.json` (version `ba547fb9`) |
| "Went XC" curve | `calibrate_share(k=101, points=25)` | `creo.py:152` |
| Minimum effect to mention a factor | 0.08 on the log scale (≈ 8 % in distance) | `creo.py:174` |
| "Strong thermals" wording | ≥ 2.5 m/s | `creo.py:199` |
| Panel "rules low / high" | < 35 / ≥ 65 % (duplicates `rules.yaml:118-119`) | `creo.py:286` |
| Model | LightGBM, 250 rounds, lr 0.03, 4 leaves, depth 3, `min_data_in_leaf` 25, L2 20, L1 1, bagging 0.7, feature fraction 0.7, seed 0, 2 threads | `creo_test.py:22-24` |
| Features | 9 weather speeds/sin/cos (10 m, 850, 700), gust, temp, dew point, cloud-base ASL, CAPE, rain, cloud low/mid/high, 8 rule factors, `xc_pct`, `doy`, `free` | `creo_test.py:25-26`, `creo.py:7-8` |
| Target | `log1p(best_km)`; weights = comp distance weight | `creo_test.py:70, 79` |
| Hard limit | XC % ≤ 0 → 0 km | `creo.py` `hard_limit` |
| Free-day flag at prediction | always 1 | `creo.py` `feature_row`; `creo_test.py:81` |
| Missing feature at prediction | `creo.MissingFeatureError` naming every feature the model has that the input lacks as a key (present with None/NaN is fine: NaN). The daily job skips Creo for that day and carries on | `creo.py` `feature_row`; `daily_forecast.py` step 3b |
| Walk-forward | start 2025-12-01, weekly, min 300 training days | `creo_walkforward.py:25` |
| Review thresholds | 30 days for a range, 50 for bands | `creo_review.py:21` |
| Single Runs / Previous Runs missing variables for Part B | `BLANK_B` | `creo_walkforward.py:29` |

### 4.5 Other thresholds

| Definition | Value | Where |
|---|---|---|
| No-go day (summary wording) | score < 15 | `src/pgforecast/summary.py:33` |
| Bias correction | start after 30 days, check 10 days, gain ≥ 2 %, learning rate floor 0.05, decay 0.97, multiplier clamp 0.5–2.0, "too calm" mean forecast < 3 km/h, ≥ 4 (all) or ≥ 2 (sector) hours a day | `corrections.py:14-15, 28, 47, 49` |
| Model weighting review | 30 days, 300 bootstraps, 2 % margin, 0.9 probability | `weighting_review.py:17, 44-45` |
| Valley-wind calibration | 30 days; thermal bins 0–1, 1–1.5, 1.5–2, 2+ | `valley.py:5, 18` |
| Observation gaps | 3 h; sparse station 20 h; stale 12 h | `check_observations.py:8, 9, 33` |
| Wait for model runs | 75 min; typical delays ECMWF 7.5 h, GFS 8.5 h, ICON 3.75 h | `wait_for_models.py:9, 10` |
| Forecast-error cells | ≥ 150 paired hours on ≥ 25 days; direction ignored under 8 km/h; lapse 6.5 °C/km; no height fix for `ridge_ref` points | `scripts/forecast_error.py:22`, `forecast_error.py:34, 90, 99` |
| Seasons | Dec–Feb summer, Mar–May autumn, … | `forecast_error.py:12` |
| IGC | take-off 3 m/s, min flight 120 s, vehicle 15 m/s, circling 4 °/s, thermal ≥ 360°, low rate > 5 s median gap, climb ≥ 0.3 m/s | `igc.py:11-17` |
| FFWX | a 10-min row is "full" when readings ≤ 30 s apart | `ffwx.py:10` |
| Download chunk | 90 days; fetch stops at today − 3 days | `fetch_forecasts.py:8, 26` |
| Start of Previous Runs / Historical per model | see §1.3 | `fetch_forecasts.py:18-23` |
| `prev` variables | `PREV_VARS` | `fetch_forecasts.py:15` |
| Single Runs | from 2026-04-01, 00:00 UTC run, 3 days | `fetch_single_runs.py:10, 27` |
| BARRA boxes, variables, 2008-01 → 2026-07 | | `fetch_barra2.py:15-35` |
| ERA5 | area, 0.25°, 3-hourly, single request at a time | `fetch_era5.py` |
| ERA5 recent | same area, 0.25°, hourly, 2022-01 on, refit variables, newest first | `fetch_era5_recent.py:28-50` |
| Chat prompt version | `chat-v3` | `chatlog/extract.py:5` |
| AI opinion model | `claude-haiku-5-5` (retired) | `ai_opinion.py:6` |
| Chat importer price table | USD per M tokens for `claude-haiku-5-5` | `chatlog/llm.py:30` |

---

## 5. Time handling and suspected leaks

### 5.1 Where time zones are converted

| Place | What happens |
|---|---|
| `daily_forecast.py:17, 44` | Open-Meteo is asked for `timezone=Australia/Melbourne`; `hourly.time` are **naive local strings**. The window is selected by comparing strings (`"11:00" <= t[11:16] <= "16:00"`, line 140). `now` is UTC; `local_now` is local; `lead_days` = target local date − local date of the run (line 202). Archive file name is UTC. |
| `fetch_forecasts.py:33`, `fetch_single_runs.py:27` | `timezone=UTC`; `fc.time_utc` and `data/single_runs` hours are UTC. Values stamped at the hour; Open-Meteo's accumulated or averaged variables (precipitation, radiation) cover the **preceding** hour. |
| `receta.Site.window` (was `scoreboard.py` `window`) | `time_utc` → `tz_localize("UTC")` → `tz_convert(Australia/Melbourne)`; keep local hours 11–16; local date. Used by scoreboard, creo_test, creo_walkforward, time_gate_report. |
| `receta.cutoff_day_ahead`, `timegate.day_ahead_cutoffs` | Gate cut-off fixed in UTC (08:45 UTC on day D−N, like the UTC cron): 19:45 local in daylight time, 18:45 in standard time. |
| `scoreboard.py:101` | BARRA hourly means are stamped at HH:30 UTC; shifted by +30 min so the label is the hour they end (same convention as the forecasts). |
| `forecast_error.py` (script) `:81`, `forecast_error_stations.py:40` | UTC → local for the 11–16 window / station hour. |
| `update_corrections.py:20-21, 45, 49, 60` | BOM UTC half-hours are bucketed to the nearest hour (obs at 10:30 and 11:00 → hour 11:00); archive local strings get the local zone via `replace(tzinfo=…)` and are converted to UTC for the observation lookup. A forecast file "made on day X covers day X+1"; the **last file of local day D−1** is the forecast for day D. |
| `calibrate_valley_wind.py:48-49, 56`, `weighting_review.py:54, 62-67` | Same pattern; lead = local target date − local run date. |
| `xcontest.py:41-45, 62-80` | Page dates/times are local with a printed `UTC±hh:mm` offset (stored). Month completeness is judged on UTC months; the day-status check uses the site's single most common offset for all dates (daylight saving ignored). |
| `igc.py:180-190` | Fixes are UTC epochs; local date/time come from the launch coordinates' zone (`tzlookup.py`); `date` is the **local date of the first fix**. |
| `ffwx.py`, `fetch_ffwx.py` | `time_utc` and `time_local` both stored; `thinned` rows are unreliable for wind average and direction as well as gusts (2026-11-30). |
| `chatlog` | Message timestamps are as exported (no zone conversion); `date_source` says whether the date was stated or is the message day. |
| `wait_for_models.py` | Open-Meteo run times as UTC epochs; typical availability delays are hard-coded (§4.5). |
| `.github/workflows/daily.yml` | Cron in UTC: 20:45 and 08:45 (07:45/19:45 AEDT, 06:45/18:45 AEST). |
| `creo.py` `feature_row` | `doy` from the local target date string. |
| `render.py` / `forecast.json` | `updated_local` is a local-time string. |

### 5.1a Forecast archive timestamps and provenance: how it works today, known limitations (audit 2026-12-06)

Describes the implemented code (`src/pgforecast/rawfetch.py`, `scripts/daily_forecast.py`, `scripts/wait_for_models.py`, `src/pgforecast/sourcetables.py`); the approved redesign is **not implemented** (`design/data_foundation.md`, TODO 25 collection-integrity Stages 1-5). Findings were reported by Claude Code, not independently reproduced.

- **Time:** each model is requested with `timezone=Australia/Melbourne`; `hourly.time` are local strings stamped with the UTC offset in force at request time (all archived responses: +11). `merge` keeps the first model's `time` array and adds the other models' values **by array position** with no check that times, lengths or points match. `sourcetables.local_hours_to_utc` converts the whole series from its first string plus one real hour per step and raises ValueError if a local string is not reproduced, so a series crossing a daylight-saving change fails the file and keeps `src_forecast_archive` stale (first affected fetch about 2027-03-29).
- **Metadata:** the archived point entry keeps only the first model's latitude, longitude, elevation, `generationtime_ms`, units and offset; no per-model coordinates or request parameters, no schema version, no completeness record.
- **Retrieval time:** `fetched_utc` is taken before the first request (`collect_forecasts.py`; at script start in `daily_forecast.py`); no per-model request or response time.
- **Run provenance:** `wait_for_models.py` reads `https://api.open-meteo.com/data/<model>/static/meta.json` for `ecmwf_ifs025`, `ncep_gfs025`, `dwd_icon` and writes `model_runs/latest.json` and `log.csv`; the archive stores that file as `model_runs`; `_archive_rows` stamps its `run_init_utc` as the issue time of every hour at or after it (`issue_time_source = model_runs`). Open-Meteo responses carry no run identifier, so these are **reported, not confirmed**, run times; the data shows that the label does not account for all changes in the values: six ICON files kept the 2026-11-30 12Z label while future-hour values changed (days 5-6 did not), and GFS surface variables changed under an unchanged recorded run while its pressure-level variables did not. Which run or product the changed values come from is an inference, not established (`design/data_foundation.md` A1). `collect_forecasts.py` reads `latest.json` without checking its age.
- **Success test:** `has_values` accepts a model if any value is non-null; a model that returns nothing is `models_failed`; partial coverage is not recorded. Provider limitations seen: ECMWF has no 900/800 hPa wind or height, ECMWF and ICON have no boundary-layer height, CIN or lifted index, ACCESS-G is all-null (and `models_ok` listed it in 54 files before 2026-12-01).
- **Reliability:** `rawfetch.write_archive` writes a `.part` file then `os.replace`, and never overwrites (a same-minute collision returns exit 0 and discards the new response); `daily_forecast.py` writes directly. Several files can exist per slot (15 pairs under 5 minutes apart). `src_file_done` records file size only.

### 5.1b Stage 1 raw model archive (local only; built, tested and closed 2026-12-06; committed to `main` as a Git checkpoint, NOT deployed; one live validation collection made)

`src/pgforecast/rawarchive.py` + `scripts/collect_forecasts_stage1.py` (+ `tests/test_rawarchive.py`) implement collection-integrity Stage 1 beside, not in place of, the operational collector in 5.1a, which is unchanged. Not used by `daily.yml`, forecasting mode or any reader. File `<out>/stage1/raw_archive_v1/<archive time>.json.gz` (`<out>` = `$PGFORECAST_OUT` or `data/local_out/`), schema `pgforecast.raw_model_archive` version 1: one model record per model (original response body kept exactly as received, request parameters, ordered requested points, every attempt's request start and completion time, returned metadata, reported run times with provenance, `confirmed_issue_time_utc` always null). The request is the operational one except `timezone=UTC` and `start_hour`/`end_hour` instead of `forecast_days=7` (the current Victorian calendar day plus six complete days, boundaries from the site timezone converted to UTC, calculated once per collection and identical for all models; 167/168/169 hours; whether `end_hour` is inclusive is unverified: `design/data_foundation.md` A5). Field and timestamp definitions: `design/data_foundation.md` A5 and the module docstring. Alignment and completeness classes are Stage 2 (section 5.1c); since Stage 3 (section 5.1d) the script stores new collections as schema version 3 in `<out>/stage3/` and version 1/2 files are only read; source tables and time gate do not read it (Stage 4). The script refuses GitHub Actions and operational folders (resolved, symbolic links followed) and makes no live request without `--live`. Each attempt keeps its own original body; a failed request has `failure_utc` and no `response_complete_utc`; `metadata_checked.utc` is always null (a matching log row is `matching_log_row_utc`). One live collection was run and examined on 2026-12-06: `end_hour` is inclusive (169 hours), the API labels a `timezone=UTC` answer `GMT` (offset 0); `UTC` and `GMT` with offset exactly 0 are both accepted for the UTC conversion (corrected 2026-12-06 and replayed on the live archive: 21 of 21 entries give 169 UTC hours); details in design doc A5.

### 5.1c Stage 2 alignment, completeness and coverage monitoring (local only; built, independently verified and closed 2026-12-07; committed to `main` as a Git checkpoint, NOT deployed)

Describes the implemented code. `src/pgforecast/rawalign.py` assesses a Stage 1 record (version 1 or 2) read-only: it re-parses each model's original response body, pairs values with times only inside one response entry, converts times to UTC without guessing, ties each entry to a requested point (version 2: exact `location_id` from `pointids.POINT_IDS`, 101-107; version 1: `location_id` by claim, with the single ID-less entry placed as point 0 only when every other location is positively and uniquely identified and the entry count matches), checks returned coordinates (0.25 deg, secondary), and classifies each model x point x variable x hour as ok / null / malformed / missing time and each point and model as complete / partial / failed against `coverage_register.py` (version 1: per-model expected-unavailable variables with evidence, expected units, `approved_unit`). Per variable, `availability`, `unit_validity` and `usable` are separate; numbers with a missing or unapproved unit are not aligned (`unit_missing` / `unit_mismatch`), original responses are always kept. `assessment_version` 3. `src/pgforecast/covmonitor.py` turns assessments into one observation per archive (`variable:`, `unit:`, `coverage:hours`, `new_variable:` items; `<missing>` = numbers returned without unit metadata), needs every requested location for variable and coverage items, counts each local calendar day once, and flags runs of at least 7 consecutive days (configurable) for MANUAL REVIEW only; it never edits the register or any input. `scripts/assess_stage2.py` reads `<out>/stage1/raw_archive_v1/*.json.gz` (and, since Stage 3, `<out>/stage3/raw_archive_v3/` through `archivestore.read_verified`; section 5.1d) and writes `<out>/stage2/assessments/` and `<out>/stage2/monitoring/state.json` (local, git-ignored, deterministic bytes, no network). Not used by `daily.yml`, forecasting mode or any reader. The monitoring state starts clean at deployment (development files are not migrated). Tests: `tests/test_rawalign.py` (60), `tests/test_covmonitor.py` (25), `tests/test_stage2_corrections.py` (37). Limitations: DECISIONS 2026-12-07; `design/data_foundation.md` A6.

### 5.1d Stage 3 archive reliability, verification and recovery (local only; CLOSED 2026-12-07 by Fabian after ChatGPT's independent round-3 verification; committed as `0c4d701` on 2026-12-07 and pushed; NOT deployed, not in the daily job)

Describes the implemented code. `src/pgforecast/archivestore.py` (module docstring = the storage design) stores each new collection made by `scripts/collect_forecasts_stage1.py`: a uuid4 `archive_id` is drawn before the first request; a journal `<out>/stage3/work/<uuid>/` (created as `.init-<uuid>` and renamed once its header is durable) holds the header (coverage, requests, reported run times), one sealed file per attempt written as soon as the attempt ends (HTTP responses of any status and failed requests), one per finished model, and the staged archive. Every write = unique `.part` temporary file (mkstemp) + flush + fsync + read-back SHA-256 comparison + `os.link` to the final name (fails if it exists; never overwrites) + directory fsync. Archive = `<out>/stage3/raw_archive_v3/<created>_<uuid>.json.gz` (gzip, canonical JSON, schema `pgforecast.raw_model_archive` version 3 = version 2 model records + `sha256` on every body + `archive_id` + `collection` {status complete/incomplete (collection procedure, not Stage 2 completeness), models' states, failures, storage_failures, missing_work, recovery}) and its separate checksum record `….json.gz.sha256` (schema `pgforecast.raw_archive_checksum` version 1: archive_id, file, sha256, bytes, verified_utc). Publication links the checksum record first and the archive second, then reads the published archive back through `read_verified`, then removes the journal. `read_verified` is the only reader of version 3 (missing, malformed or mismatched checksum record, archive id mismatch, or a body that does not match its recorded SHA-256 = `IntegrityError`); `rawarchive.read_record` refuses version 3 and `rawalign.assess_record` refuses a version 3 record unless the caller marks it `stage3_verified`. Recovery (`archivestore.recover`, run by the collector before each collection and by `--recover-only`) skips journals whose flock is held, publishes a verified staged archive, or builds an `incomplete` archive from the verified journal files (`archive_time_utc` null, `recovery.recovered_utc` recorded, missing work listed, corrupt journal files isolated, unfinished `.part` files listed) under the original id; no request is made; the journal of an interrupted collection is kept in `<out>/stage3/recovered/<uuid>/`. Corrupt files are moved to `<out>/stage3/quarantine/<time>_<uuid4>/` with `reason.json`, never deleted. Each model runs in its own try/except (a processing failure is recorded with model, UTC time and error type only). Script exit status: 0 published and complete, 3 a model failed, 1 nothing received, 4 storage failure (no verified archive), 2 no `--live`. Stage 2 (`assess_stage2.py`) reads version 3 only through `read_verified`, isolates a failing version 3 archive and carries on, keys monitoring evidence by `archive_id` for version 3 (version 1/2 keys unchanged), and serialises its state update with a lock; version 1/2 results are byte-for-byte unchanged (replayed on the live archive). The version 1/2 writer `rawarchive.write_record` now publishes with `os.link` as well (same never-overwrite contract). `.gitignore` excludes `.part` files under `stage1/`, `stage2/`, `stage3/` and the `stage3/work`, `quarantine`, `recovered` folders (scoped so the operational job's `git add` is unchanged). Filesystem assumptions: local POSIX filesystem with hard links, atomic link/rename, file and directory fsync and flock; all of `<out>/stage3` on one filesystem (checked). Not used by `daily.yml`, forecasting mode or any operational reader. Tests: `tests/test_stage3.py` (39, incl. real SIGKILL child processes via `tests/stage3_child.py`). Details and limitations: `design/data_foundation.md` A7.

**Verification corrections (2026-12-07; locally tested; re-verified in round 3).** `scripts/assess_stage2.py`: an archive with an earlier assessment that fails verification, differs from the SHA-256 in that assessment, is unreadable, or (version 3) has left `raw_archive_v3/` gets `source_verification` added to its assessment (earlier keys unchanged) and its monitoring evidence suspended (`state.json` `suspended`; `covmonitor.suspend` / `active_archives`; `add` never reactivates); flagged assessments are not reassessed; a quarantine failure is reported (`QUARANTINE FAILED`) and the run continues (exit 2). `scripts/collect_forecasts_stage1.py`: reports HTTP responses, the verified archive and each model's Stage 2 weather class separately; exit 0 only if every model's weather is complete, 3 partial/failed weather or a model failure with at least one usable model, 1 no usable weather. Tests: `tests/test_stage3_corrections.py` (15). Details: `design/data_foundation.md` A7.

**Final verification corrections (2026-12-07; locally tested; independently re-verified in round 3, 274/274 relevant tests).**

**Formal closure (2026-12-07, Fabian).** Stage 3 is closed. Verified: 274/274 relevant tests passed independently; all 88,725 aligned weather values matched; the original archive unchanged; ten protected operational files matched `d96dcc1`. Documented limitations are unchanged (`design/data_foundation.md` A7). **Requirement carried to Stage 4:** every consumer of Stage 2 outputs must respect the `source_verification` warning, the `suspended` evidence and an incomplete `reconciliation` marker; flagged or suspended evidence is never treated as active, and nothing reinstates it automatically. No operational, methodology or scoring change; Stages 4 and 5 not started. Every `assess_stage2.py` run first reconciles, under its lock: suspensions are re-derived from the assessment flags (`RECONCILED`), the quarantine of flagged Stage 3 archives still (partly) in `raw_archive_v3/` is retried (`QUARANTINE RETRIED` / `QUARANTINE FAILED`, folders recorded in `quarantine` / `further_quarantine`), temporary files of a killed writer are removed. A failed state save, an unreadable assessment or an unreadable state is reported as "cannot be trusted" (exit 2); `state.json` gets `reconciliation` {complete false, problems, since_utc} while reconciliation is incomplete; an unreadable state is never overwritten. Nothing is reinstated automatically. `covmonitor.mark_untrusted` / `clear_untrusted`. Tests: `tests/test_stage3_reconcile.py` (12). Details: `design/data_foundation.md` A7.

### 5.1e Stage 4 forecast-archive source table (local only; CLOSED 2026-12-09 by Fabian; committed as `577c06348d7dcc19058ce2f6ed0cbb7ae2f30be8`, NOT deployed)

Implemented in `src/pgforecast/archivesrc.py` and `src/pgforecast/sourcetables.py` (`build_forecast_archive`, `forecast_archive`, `archive_sources`, `archive_blocks`, `clear_archive_block`); `timegate.py` has the `received` kind. Behaviour is described in `design/data_foundation.md` A8 and not repeated here. Times are UTC strings with a four-digit year (`iso_z`, `precise_stamp` pad explicitly). Block record: `<out>/stage4/archive_blocks.json` and `archive_blocks.journal`. Not used by `daily.yml`, the forecast, corrections or any dashboard. The operational daylight-saving fix and the receipt-based time-gate integration are NOT implemented (requirements in A8). **Retained residual risks (not further addressed, by decision):** (1) historical `forecast_archive` files have no Stage 2 evidence, so only the import checksum protects them (a database row and its file edited together are not detected); (2) weather rows already in the source database are not compared with the archive file on each read (the source file is); (3) if the block record and its journal are deleted outright, nothing remembers the blocks (the Stage 2 state file has the same property); (4) if not even the journal can be written, a later process cannot know of a block (the writing process blocks everything and says so); (5) an archive with no coverage day has no monitoring entry and stays unserved until decided by hand; (6) the builder raises, importing nothing, when a block cannot be written at first import; (7) **outstanding Stage 2 findings, protected code NOT modified:** `covmonitor.add`/`day_states` raise `TypeError` when `coverage.first_local_day` is a list or object and store a non-date string as a day (could stop an `assess_stage2.py` run; reachable only through a malformed version 1/2 archive), and `rawalign` aligns no values when `coverage.start_utc`/`end_utc_exclusive` is malformed (fails closed, no exception).

### 5.1f Stage 5 integrated testing and two corrections (local only; CLOSED 2026-12-11 by Fabian; committed as `2eecabd`, NOT deployed)

Implemented behaviour: `covmonitor.day_problem(day)` (a real calendar date written `YYYY-MM-DD`, else a reason), `covmonitor.excluded_archives(state)`, `active_archives` leaving excluded evidence out, `review()['excluded']`, an `EXCLUDED` line in `scripts/assess_stage2.py`; `archivesrc.gate` blocks an invalid coverage day as the persistent `coverage_day_invalid`. Tests: `tests/test_stage5.py`, `tests/stage5_workflow_replay.py`, `tests/test_stage5_covday.py` (14), `tests/test_stage5_retrieval_day.py` (5); `tests/test_stage4.py` c12 allows exactly three implementation-file differences from HEAD. Results, limitations and what was independently verified: `design/data_foundation.md` A9. Nothing here is in the daily job.

### 5.2 Suspected leaks (listed, **not fixed**)

"Leak" here = a place where prediction or training could see information from after the moment the forecast would really have been issued, or from the target day itself. Severity is a judgement; none is verified by experiment unless stated.

| # | Suspected leak | Where | Why it matters |
|---|---|---|---|
| L1 | **Training inputs are near-analysis, serving inputs are day-ahead.** *(Finding 2026-11-29: 2,674,538 rows (1,465,631 hist + 1,208,907 prev), i.e. every historical training row, have no issue time in the source tables (`issue_time_utc` NULL: neither API says which run a row came from), so a time gate on made-time has nothing to gate on for them and L1 cannot be closed by time stamps alone. Not acted on. The live archive's issue times were fixed the same day: hours before a file's model run started are NULL instead of a later time, so the gate can trust every issue time that is filled.)* Creo, the scoreboard (A) and the model weights are built from the Historical Forecast API (`source='hist'`: the first hours of each model run, stitched). For the 11:00–16:00 window those hours are 0–12 h after the run starts, so they contain the day's actual weather almost as analysed. The live job feeds Creo forecasts 0–5 days ahead. `PHASE3_NOTES.md` and `forecast_error_report.py` already call this "near-analysis, slightly optimistic". | `creo_test.py:29-33`, `creo_train.py`, `scoreboard.py:58-80`, `creo_walkforward.py` training pool | Leave-one-year-out numbers (diff +0.083) are probably optimistic about real day-ahead use; the walk-forward test (day-ahead test inputs, same training) gives +0.044 (A) and +0.032 (B). |
| L2 | **Leave-one-year-out trains on later years to predict earlier ones** (e.g. test 2022 with a model trained on 2023–2026). | `creo_test.py:74-84` | Not a real forecasting order; the walk-forward test is the honest one. |
| L3 | **Rules were adjusted after seeing the flights they are scored on.** The XC thresholds, the westerly rule (tried 2026-11-26/27 and reverted), `unknown_months`, the comp weight and the model weights were chosen with 2024–2026 flights and BARRA/BOM errors in view; `xc_pct` and the eight rule factors are also Creo's top features (24 % + ~20 % of gain). | `rules.yaml`, `rule_tests.py` (retired 2026-11-30), `creo_test.py:26` | "Rules vs flights" and "Creo vs rules" are in-sample for the rules. `creo_walkforward.py --old-westerly` was a partial check (flag removed with rules-v4). Since rules-v4 the XC limits are fitted on 2022-2023 flights: any 2022-2023 rules or Creo number is in-sample. |
| L4 | **Lead-0 log rows can be made after the weather happened.** The log has runs at 01–06 UTC (12:00–17:00 local) and 09–10 UTC; `daily_forecast.py` scores every day from today on and writes `lead_days=0` for today even when the window is over (Open-Meteo returns analysis-like values for past hours of today). `creo_review.py` keeps "the LATEST row per (date, lead)" and the dashboard's last-14-days table keeps "the last prediction made for each past day". | `predictions/log.csv` (lead 0 at 12–17 h local), `creo_review.py:31`, `daily_forecast.py:249-254` | Lead-0 scores and the dashboard's track record can include forecasts made during or after the flying window. Lead ≥ 1 rows are safe. |
| L5 | **Label-quality selection uses later information.** Which months/days enter scoreboard and training depends on XContest monthly totals read after the fact (`month_complete`, `xc_day_status`) and on hand-picked `unknown_months`. | `scoreboard.py:143`, `xcontest.py:62-80`, `calendar.yaml:49` | Selects days with hindsight; modest, but also changes results between reruns when pages are added. |
| L6 | **Walk-forward has no label delay.** Week W is trained on every day before W (embargo 0 by default), but XContest flights are uploaded days later, so the labels of the last days before W would not exist yet in real use. `--embargo-days 14` exists; results in `data/creo/wf_embargo14.md` (older rules). | `creo_walkforward.py:25, 67` | Slightly optimistic walk-forward. |
| L7 | **Scoreboard includes days from incomplete months.** 119 days (all "flown" by construction, because days with no saved flights are `unknown`) from 2023-02, 2024-01..03, 2026-01, 2026-04 stay in `days.csv`; Creo training drops them. Not a time leak but a selection bias that raises the scoreboard correlation (2022-on: +0.677 with them, +0.644 without; 2024-on: +0.701 vs +0.652). | `scoreboard.py:143`, `src/pgforecast/scoreboard.py:57` | The scoreboard headline and the Creo report's "rules" column are not computed on the same days. |
| L8 | **Bias corrections applied live but not in training.** Not a leak (the corrections use only past days), but a train/serve mismatch: the live job corrects forecasts in place before scoring and before Creo; training uses uncorrected `hist` data. No bin is active yet, so no effect today. | `daily_forecast.py:71-77`, `corrections.json` | Matters once any bin becomes active. |
| L9 | **Reanalysis as truth.** BARRA-C2 (B scores) and ERA5 include observations of the day itself; they must never be inputs to anything that is used before the day. Currently they are only used for B scores, error statistics and weights. | `scoreboard.py:86-129`, `forecast_error.py`, `model_weights.py` | Guard for the planned ERA5 work. |
| L10 | **Rating cut points and the "went XC" curve** are fitted on leave-one-year-out estimates of all past days, including the days later used on the dashboard's track record. `creo_review.py` excludes days ≤ `trained_through`, so the review itself is clean. | `creo_train.py:19-29` | Descriptive only. |

**Status of each suspected leak after the 2026-11-28 fixes** (what is still open is listed first):

| # | Status |
|---|---|
| L1 | **Open for training** (it still uses the short-lead archive; no issue time to gate on). **Closed for the walk-forward test inputs (2026-11-29): they are time-gated** (§1.6 *The rule*), so the gated walk-forward Part A is the honest day-ahead number. The scoreboard d1/d2 and leave-one-year-out numbers are benchmarks and say so in their first line. |
| L2 | **Open** (by design of the leave-one-year-out test). |
| L3 | **Open.** The rules were not changed. |
| L5 | **Open.** |
| L6 | **Open.** `--embargo-days` exists but is off by default. |
| L8 | **Open** (no bin is active, so no effect today). |
| L9 | **Open** as a guard for future ERA5/BARRA use; nothing currently breaks it. |
| L10 | **Open** (descriptive only). |
| L4 | **Fixed for the readers**: `creo_review.py` and the dashboard's last-14-days table use only rows with `lead_days ≥ 1`. **Still open at the source**: `daily_forecast.py` still writes lead-0 rows to `predictions/log.csv` and `creo_log.csv`, and the schedule still fires during the flying window (see §7). |
| L7 | **Fixed**: `scoreboard.py` scores complete months only, the same days as the Creo tests. |

Checked and found clean: `update_corrections.py` and `weighting_review.py` only use observations of days before today and the last forecast issued the evening before; `daily_forecast.py` writes the raw archive before applying corrections; `creo_walkforward.py` asserts that training days all precede the test week (`:68`).

---

## 6. External services and secrets (names only)

| Service | Used for | Secret / identifier |
|---|---|---|
| Open-Meteo forecast API (`api.open-meteo.com`), model meta files, elevation API | Daily forecast, run status, point elevation | none (free tier; 10,000 weighted calls/day for archives) |
| Open-Meteo Historical Forecast, Previous Runs, Single Runs APIs | `fc` table, `data/single_runs/` | none |
| BOM (`bom.gov.au/fwo/IDV60801`, `bom.gov.au/climate/dwo`) | Station observations, daily observations | none (browser-like user-agent string) |
| NCI THREDDS (`thredds.nci.org.au`) | BARRA-C2, orography | none (CC BY 4.0) |
| Copernicus Climate Data Store | ERA5 | CDS key in `~/.cdsapirc`; licence accepted on the CDS site |
| FreeFlightWx (`freeflightwx.com/mystic`) | Mystic station | `FFWX_CONTACT` env var (set in `~/.profile`) for the user-agent |
| Anthropic API | `import_chats.py --backend anthropic`; retired `ai_opinion.py` | `ANTHROPIC_API_KEY` env var (never in the repo) |
| Local model server (Ollama / llama.cpp on localhost) | `import_chats.py` default backend | none (`LocalLLM` refuses non-local hosts) |
| GitHub Actions / Pages / Issues | Daily job, dashboard hosting, notification issues | `GITHUB_TOKEN` / `GH_TOKEN` (provided by Actions); repo variable `MODEL_WEIGHTING` |
| XContest | **Never fetched.** Only pages saved by hand | personal login (not stored in the repo) |
| `data/chat_salt` | Hashing pilots, chats and senders | local secret file, mode 600 |
| systemd user units | `ffwx.timer`/`ffwx.service`, `era5.service` | none |

---

## 7. Known inconsistencies

Fixed on 2026-11-28: pytest vs unittest wording and the stale CLAUDE.md Status/scoreboard start (CLAUDE.md); scoreboard tie-break order, default start year and overwriting of saved reports (`scoreboard.py`); `collect_bom.py` and `forecast_error.py` writing into committed paths; the `"weighted"` fallback in `daily_forecast.py`; lead-0 rows in `creo_review.py` and the dashboard's last-14-days table.

Still open:

0. **Collection-only mode limitations (2026-12-06):** committed and run on GitHub (two manual dispatches succeeded; no scheduled run in this mode seen yet); the GitHub-variable path and the browser cache purge are untested (a phone that is offline and never gets the new service worker keeps its old cached page, whose own banner says how old it is); while suspended nothing learns from the archive: the corrections catch up later from the archive and observations (tested: it resumes from its last processed day), but the weighting review and valley-wind check do not run, so the one-month weighting review due ~2026-12-26 and its GitHub issue will not happen on that date (both read only `forecast_archive/` and `observations/`, which keep being collected, so they can be run later), and `predictions/*` has no rows for the suspended days (those logs are not recreated later); `forecast_archive` files made in collection-only mode have `fronts: []`; two existing tests already fail for other reasons (`test_receta` publish-delay check: GFS 8.0 h in `model_runs/log.csv` vs Receta's 7 h; `test_fetch_era5_recent`: the uncommitted `LATEST_LAG_DAYS` edit).
1. **Which runs produce `predictions/log.csv` rows.** 42 distinct run times from 2026-11-25 to 2026-11-28; 31 fall between 12:00 and 17:00 local. GitHub shows 36 `workflow_dispatch` runs (manual, 32 of them on 2026-11-25 and 3 on 2026-11-27 while building) and 6 `schedule` runs. The scheduled runs start at about 18:30 UTC (05:30 local) and 03:00 UTC (14:00 local); **none has ever started at the 20:45 and 08:45 UTC the current `daily.yml` asks for.** 18:30 UTC is the cron of the first workflow version (removed in `c638c64`, 2026-11-25), which suggests GitHub is still firing it. The ~03:00 UTC runs are not explained by any cron in the file's history. No local cron or timer runs the forecast (`crontab` empty; user timers are only `ffwx.timer` and `era5.service`).
2. `launch_height_m` 797 m vs 786 m in the `point` table vs ECMWF grid ~709 m; the rules use 797.
3. The duplicated 35 / 65 % cut-offs: `rules.yaml:118-119` and `creo.py:286`.
4. `data/xcontest_flights.before_2022_23.sqlite` and `creo_model.json` versions `8a7f80f5`, `cef1315c` are stale but still present.
5. `data/scoreboard/report.md`, `days.csv` and `report_2024on.md` are saved older reports (before the complete-months-only change); `data/creo/walkforward.md` and `wf_*.md` predate the unknown-months change.
6. **Source tables (2026-11-29):** `src_forecast_archive` hours before a file's model run started have a NULL issue time (fixed 2026-11-29; no row has an issue time after its valid time, and the check fails if one does; §1.4). `src_obs_ffwx` and the other copies go stale whenever their original changes (the ffwx timer runs daily), so the readers stop with `StaleSourceError` until `scripts/build_source_tables.py` is run; nothing runs it automatically.

7. **Historical data integrity limitations of the current implementation (audited 2026-12-12, TODO 34; nothing changed; details `design/data_foundation.md` E):** `sourcetables.verify()` leaves its connection open when a query fails (reproduced); the unclosed-connection warnings in the test runs come from test code. No checksums for ERA5, BARRA-C2, BOM, Mystic or Open-Meteo history files; BARRA-C2 files carry no global attributes or product version; ERA5 zip answers are merged and re-encoded and a preliminary month is overwritten on refresh; `collect_bom.py`, `collect_ffwx.py` and `fetch_ffwx.py` rewrite their CSV in place; the GFS reference tools are outside Git. Approved corrections are TODO 35 and 42-48, not implemented.

**Deferred missing-data safety investigation (2026-12-03, TODO 28):** Static inspection of src/pgforecast/rules.py confirms missing CAPE/rain can omit a factor, partial rainfall can understate totals, and absent 850 hPa wind speed/direction can prevent the strong-southerly check; the weakest-link calculation excludes missing factors. Whether upstream checks prevent publication of such inputs is unknown; no operational failure established. Deferred by Fabian while selecting meteorological data. The live acro day score retains `strong_thermals` (proposed v3.2 removal is not implemented). The existing fallback thermal estimate without boundary-layer height is not demonstrated equivalent; current parameters are 0.30 and 0.70 respectively (`sites/bright/rules.yaml`). No runtime change approved.

**v5_hybrid_rules candidate (2026-12-01, NOT live).** `sites/bright/rules_v5.yaml` = v4_flight_data_rules plus: XC launch direction back on (`xc.launch_direction: true`, the v3 direction rule) with `direction.xc_ne_side` (hours from more than 22.5 to 45 degrees score 0.85 for XC only; calm hours still 1.0; acro direction unchanged; a design assumption from a pilot survey answer), `shared.rain.zero_at_mm: 1.0` (XC and acro), and a new XC rule `xc.cloud_base.full_score_above_launch_m: 1000` (score = window-average cloud base estimate (`cloud_base_m_per_degC` x (temperature - dew point)) above launch / 1000, clamped 0 to 1, a straight line). Each new setting is read only when present, so v3 and v4 score exactly as before (checked on the newest forecast_archive file: every XC and acro score and rule factor identical; `tests/test_rules_v5.py`). Only `scripts/rules_build.py forecast --rules rules_v5.yaml` reads it (its own report was in `data/rules_build/v5_test/`, local; a later run with `--rules rules.yaml` overwrote it). Since 2026-12-01 `forecast --rules FILE [--baseline FILE]` labels every set with the version tag read from its file, compares the candidate with the baseline file passed in (default `rules.yaml`; `rules_v3.yaml` stays the reference) and writes each run to a new folder `data/rules_build/forecast_test/<candidate tag>_<date>[_2..]`, never overwriting one; scoring is unchanged (the v3.1 vs v3 re-run gave the same lead 1 figures, 0.719 vs 0.728, -0.008). Decision rule: DECISIONS.md 2026-12-01.
