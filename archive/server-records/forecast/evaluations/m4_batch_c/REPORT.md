# M4 Batch C — research and validation report (TODO 25, 26, 38, 39)

Run: 2026-12-13 (UTC), laptop, Claude Code (Opus 5.5). Evaluation only: no download, no installation, no change to code, settings, workflows, archives or tracked documents; nothing committed or pushed; no TODO closed. Everything is in `evaluations/m4_batch_c/` (Git-ignored).

Status words used: **VERIFIED** = computed here from the recorded data, reproducible by the scripts in `tools/`; **REPORTED** = what a provider's metadata or an earlier report says, not independently checked; **INFERRED** = reasoning from verified facts, stated with its assumption; **UNKNOWN** = the evidence does not settle it.

The methods, samples and verdict rules were written in `PROTOCOL.md` and hashed (`provenance/protocol_sha256.txt`, 2026-12-13T11:58:13Z) before any comparison was computed. Four amendments followed, each recorded and hashed before its new analysis ran (1-3) or labelled as post-hoc (4).

---

## 1. Answers in brief

| Item | Main verified finding | What it means for tomorrow's decisions |
|---|---|---|
| **25** Weather sources | On 19 matched days, NOAA GFS 0.25° and BARRA-C2 agree closely in the free atmosphere at Mystic (700 hPa: temperature MAE 0.6 K, wind vector difference 9-11 km/h). They differ most at 850 hPa (GFS wind 12 km/h weaker, vector difference 16-17 km/h) and near the surface, where GFS's smooth terrain (Mystic cell 692 m, mountain stations about 1,160 m against 1,295-1,849 m) dominates. Against independent BOM stations, BARRA-C2 is closer than raw GFS at the mountain stations (12 of 33 verdicts BARRA closer, 5 GFS closer, 16 no difference). At Mystic itself, GFS is closer for wind and gusts, and the two are level for temperature. | GFS 0.25° is usable for upper-air and synoptic inputs. It is not a substitute for a high-resolution source near the ground in mountain terrain. BARRA-C2 is a better analysis near the surface, but it is a model too, and both are a long way from the summit stations' winds. The sample (19 days with BARRA-C2, 36 with observations) cannot rank sources by weather regime or season. |
| **26** Availability | The current delays (GFS 7 h, ECMWF 8.5 h, ICON 5 h) are each **contradicted** by the log: GFS up to 8.00 h; ECMWF 00/12 UTC above 8.75 h on 5 checks; ICON above 8.75 h on 4 checks (once above 10.2 h). About a third of all runs (24-25 per model out of 73-74) were never seen, because the metadata shows only the newest run and checks are twice a day. NOAA's own GFS files were published 3.5-5.8 h after the run started (n = 144 per step). | The 06:00/09:00/18:00/21:00 schedule with a uniform 9 h rule never claimed a GFS or ECMWF run that was demonstrably unavailable. It did claim **ICON runs that were not yet available on 6 release-days**, and it was **one GFS cycle more conservative than needed** at 06:00 and 18:00 (15 and 14 of 18 days). The evidence covers 18 days in one season (AEDT only). |
| **39** Metadata | ECMWF labels were always consistent with the data received (0 of 39 same-label pairs changed). GFS pressure-level data matched the labelled run at every decisive hour where an alternative was possible (7 of 7). However, **GFS surface data changed under an unchanged label** in 4 of 39 pairs, and in 2 of them they already matched the next run (76 %). **ICON's "stale run" episode (2026-11-30 to 12-02) was stale metadata**: the data changed in 5 consecutive pairs (43-95 % of values) while the label stayed fixed. | A reported run label can identify ECMWF data and GFS upper-air data. It does not reliably identify GFS surface data or ICON data. No source in hand gives a **confirmed** issue time for the seamless products. |
| **38** Timing integrity | The gated benchmarks (Creo walk-forward Part A, `rules_build` Single Runs, TODO 17 direction check) use the Single Runs API, downloaded long after the fact: **no receipt evidence can exist for them**. A receipt-based gate can apply only to forward-collected archives (from 2026-11-25). A receipt-bounds rule (lower bound = request start, upper bound = commit time + 1 s) was tested in isolation on all 105 archive files. At the current 08:45 UTC cut-off, the assumed-delay gate passed **ECMWF 00 UTC on at least 2 days and ICON 00 UTC on at least 2 days when that run was demonstrably not being served** (data-level confirmed for ICON; 3 more ICON cases rest on the label or are weak). | Every existing day-ahead number rests on an assumption that the log contradicts for ECMWF (about 1 run in 7 at 08:45 UTC) and ICON. Receipt gating fixes this only for data collected from now on. The historical Single Runs benchmarks need a re-based, conservative delay, labelled "estimated availability". |

---

## 2. Inputs, provenance and protection

- **NOAA GFS reference:** 36 UTC days, 144 cycles (19 historical days 2025-10-26 to 2026-07-24, labelled by season and regime cell; 17 recent days 2026-11-22 to 2026-12-08). Analysis plus f000-f006 for each cycle, as the NetCDF in `data/raw/gfs_reference/netcdf/` (read only). All 144 cycles were extracted (`logs/extract_gfs.log`). The checkpoint (`work/gfs/*.done`) holds each source file's SHA-256.
- **BARRA-C2:** the boxes in `data/barra2/` for the 19 historical days, 00 UTC on day D to 06:59 UTC on D+1 (`logs/extract_barra.log`). It covers Mystic, Falls Creek (94903), Mt Hotham (94906) and Hotham Airport (94905). Wangaratta (94889), Benalla (94884) and Omeo (94908) are **outside the boxes**, so they have no BARRA comparison.
- **Observations:**
  - Mystic raw FreeFlightWx (±10 min means, code 1234, clock-suspect rule; 760 h).
  - Mystic 10-min bins after the raw history ends (2026-11-29; 243 h).
  - BOM half-hourly (2,083 h).
  - BOM Daily Weather Observations at 9 am and 3 pm (152 h).

  Details are in `work/obs_hourly.provenance.json`.
- **Logs and archive:** a snapshot of `origin/main` at 5be7fd9 ("Daily update 2026-12-13", `inputs/origin_main/`). It holds 105 archive files and 268 log rows from 2026-11-25T02:41Z to 2026-12-13T10:10Z.
- **Protection:** see section 9 (checksums of tracked files before and after, ERA5 diff, `era5.service`).

---

## 3. TODO 25 — GFS 0.25° compared with BARRA-C2 and observations

### 3.1 Comparability checks (VERIFIED unless stated)

| Item | Finding |
|---|---|
| Variable definitions | GFS 2 m temperature, dew point and RH, 10 m wind, MSLP (PRMSL) and pressure-level T, z, u and v are instantaneous. DSWRF, cloud cover and precipitation are averages or accumulations **from the run start** (0-N h). They were de-averaged to hourly values (N·A_N − (N−1)·A_{N−1}; precipitation by difference) and stamped at the interval middle (HH:30). GFS gust is the instantaneous surface gust. BARRA `wsgs` and CAPE/CIN have **no cell_methods**, so their interval is not verified. BARRA CIN is stored positive and was sign-aligned to GFS. The two products define gust differently, so gust comparisons are indicative only. |
| Units | K→°C, Pa→hPa, m/s throughout the result tables (converted to km/h in this report). RH in %, cloud in %, radiation in W/m². |
| Duplicates | GFS carries a second APCP message. It was value-identical (6,048 of 6,048) and excluded. |
| Analysis versus step 0 | GFS `anl` and `f000` are **not identical** (pressure-level T MAE 0.14-0.19 K, maximum 1.4 K; wind maximum about 6 m/s; height maximum about 8 m). Both carry generating process 81. Step 0 of the forecast file was used as the analysis, and the separate `anl` file is reported only in `t25_anl_vs_f000.csv`. |
| Spatial | Bilinear interpolation to each point (nearest node as a check). Terrain: GFS (estimated from 900 hPa height and surface pressure) Mystic 692 m against the launch at 797 m and BARRA at 588 m. Falls Creek 1,155 m against the station at 1,765 m (BARRA 1,440 m). Mt Hotham 1,172 m against 1,849 m (BARRA 970 m). Hotham Airport 1,160 m against 1,295 m (BARRA 1,219 m). **BOM station coordinates and heights were taken from approximate BOM metadata and were not re-verified** (no download allowed). |
| Vertical | Raw values are primary. A lapse-rate version (−6.5 K/km to station height) is secondary. At stations more than 300 m above GFS terrain, the GFS free-atmosphere temperature interpolated to the station height (`t_free_at_station_height`) is also given. At Falls Creek, 850 hPa lies below BARRA terrain on most hours, so it was masked. |
| Time | Instantaneous fields at HH:00. BARRA hourly means are stamped HH:30 and matched to the GFS interval middles. DWO 9 am and 3 pm local times were converted with `zoneinfo`: they fall at GFS step 4 under AEDT and step 5 under AEST (hence Amendment 1). |
| Overlapping cycles | Never pooled as independent. Each valid hour appears once per lead row. The "continuous series" (`cont`) uses each valid hour exactly once (instantaneous fields from steps 0-5 of cycle floor(T, 6 h), interval fields from steps 1-6). All intervals are 95 % **day-block** bootstrap intervals (2,000 resamples, seed 20261213), so hours within a day count as one block. |
| Coverage | Mystic: 1,003 observed hours over 56 days (wind direction 704 h, 46 days; no pressure). Mountain stations: about 450 h over 35-37 days for temperature and wind. Gust and MSLP at Falls Creek and Hotham Airport are half-hourly only (414 h, 18 days). Mt Hotham MSLP comes from DWO only (38 h). Benalla has only 16 h, which is insufficient. Omeo has 414 h but no BARRA. Full table: `results/t25_obs_coverage.csv`. |

### 3.2 Atmospheric agreement: GFS against BARRA-C2 at Mystic (E2, no ranking; 19 days)

Each value is GFS minus BARRA-C2. Step 0 (analysis) is shown, with the continuous series in brackets. Winds are in km/h.

| Variable | n (days) | Bias [95 % interval] | MAE | r |
|---|---|---|---|---|
| T 700 hPa | 76 (19) | −0.02 K [−0.27, 0.21] | 0.62 K (0.60) | 0.98 |
| T 850 hPa | 76 (19) | −0.31 K [−0.66, 0.03] | 0.86 K | 0.99 |
| Wind speed 700 hPa | 76 (19) | −0.9 [−3.2, 1.2] | 6.2 | 0.95 |
| Wind vector difference 700 hPa | 76 (19) | — | 9.4 (cont 10.8) | — |
| Wind speed 850 hPa | 76 (19) | **−12.0 [−15.9, −8.4]** | 14.6 | 0.74 |
| Wind vector difference 850 hPa | 76 (19) | — | 16.9 (cont 16.0) | — |
| MSLP | 76 (19) | +0.65 hPa [0.31, 1.00] | 1.30 | 0.99 |
| 2 m temperature | 76 (19) | −1.70 K [−2.07, −1.38] | 2.16 | 0.97 |
| 2 m dew point | 76 (19) | −1.78 K [−2.18, −1.40] | 1.93 | 0.91 |
| 10 m wind speed | 76 (19) | −1.5 [−2.3, −0.6] | 2.7 | 0.48 |
| Gust | 76 (19) | −10.5 [−12.5, −8.2] | 12.6 | 0.57 |
| Boundary-layer height | 76 (19) | +113 m [−15, 268] | 269 m | 0.77 |
| CAPE | 76 (19) | −61 J/kg [−121, −17] | 66 (median abs diff in table) | 0.57 (Spearman in table) |
| Low cloud (cont, hourly mean) | 456 (19) | +10.7 % [5.3, 17.1] | 19.3 | 0.70 |
| Mid cloud (cont) | 456 (19) | −9.0 % [−14.5, −3.3] | 16.9 | 0.61 |
| Shortwave radiation (cont) | 456 (19) | −4 W/m² [−19, 12] | 42 | 0.95 |

Reading: the two analyses agree in the free atmosphere (700 hPa). The 850 hPa level at Mystic is close to the terrain. GFS's 850 hPa winds are systematically weaker than BARRA-C2's, most strongly at night (step 0 bias about −14 km/h). Near-surface temperature and dew point differ by about 1.7-1.8 K, mostly because the two models put the ground at different heights (692 m against 588 m) and resolve the valley differently. Full table by point, lead and stratum: `results/t25_gfs_vs_barra.csv`.

### 3.3 Against independent observations: GFS and BARRA-C2 on identical hours (E1, continuous series, 19 days)

Verdict rule as pre-registered: the paired MAE difference (GFS − BARRA) with its day-block interval. For Mystic temperature and dew point, the error SD is compared instead, because of the known warm sensor.

| Point | Variable | n (days) | GFS | BARRA-C2 | Difference [95 %] | Verdict |
|---|---|---|---|---|---|---|
| Mystic | 10 m wind (km/h) | 455 (19) | 4.2 | 5.1 | −0.9 [−1.6, −0.1] | **GFS closer** |
| Mystic | Gust (km/h) | 455 (19) | 7.1 | 11.3 | −4.3 [−7.0, −1.5] | **GFS closer** (definitions differ) |
| Mystic | 2 m temperature (error SD, K) | 455 (19) | 2.18 | 2.03 | +0.15 [−0.16, 0.51] | no detectable difference |
| Mystic | 2 m temperature, daytime (error SD) | | | | −0.52 [−0.89, −0.09] | GFS closer (daytime only) |
| Mystic | Dew point (error SD, K) | 455 (19) | 3.65 | 3.66 | −0.02 [−0.36, 0.35] | no detectable difference |
| Mystic | RH (%) | 455 (19) | 21.6 | 17.5 | +4.1 [2.2, 5.9] | BARRA closer (**confounded**: the RH is derived with the +5 °C warm sensor) |
| Falls Creek | 2 m temperature raw (K) | 38 (19) | 4.78 | 1.45 | +3.33 [2.74, 3.93] | BARRA closer |
| Falls Creek | 2 m temperature lapse-adjusted | 38 (19) | 1.68 | 1.10 | +0.59 [0.07, 1.08] | BARRA closer |
| Falls Creek | 10 m wind (km/h) | 36 (18) | 18.3 | 10.2 | +8.1 [5.8, 10.3] | BARRA closer |
| Mt Hotham | 2 m temperature raw | 34 (17) | 5.34 | 2.49 | +2.86 [2.30, 3.48] | BARRA closer |
| Mt Hotham | 2 m temperature lapse-adjusted | 34 (17) | 1.71 | 3.32 | −1.61 [−2.23, −0.90] | **GFS closer** (BARRA's terrain is 880 m below the station) |
| Mt Hotham | 10 m wind (km/h) | 38 (19) | 20.4 | 15.7 | +4.6 [2.3, 6.8] | BARRA closer |
| Hotham Airport | 2 m temperature | 38 (19) | 1.37 | 0.98 | +0.39 [−0.01, 0.82] | no detectable difference |
| Hotham Airport | 10 m wind (km/h) | 38 (19) | 7.6 | 4.5 | +3.1 [1.9, 4.3] | BARRA closer |
| Hotham Airport | MSLP (hPa) | 38 (19) | 1.43 | 1.53 | −0.11 [−0.45, 0.21] | no detectable difference |

Pattern over all 33 continuous-series verdicts: 12 BARRA closer, 5 GFS closer, 16 no difference. About 1 in 20 intervals exclude zero by chance, and there is no multiplicity correction, so the pattern is what counts. Full table: `results/t25_threeway.csv`.

### 3.4 GFS against observations: the 36-day series (E3/E4)

These are continuous-series values (analysis plus steps 1-5, labelled as such). Winds are in km/h.

| Point | Variable | n (days) | Bias [95 %] | MAE | RMSE |
|---|---|---|---|---|---|
| Wangaratta (153 m, valley) | 2 m temperature | 445 (36) | −0.79 K [−1.12, −0.45] | 1.49 | 1.86 |
| Wangaratta | MSLP | 445 (36) | +0.24 hPa [0.12, 0.35] | 0.58 | 0.72 |
| Wangaratta | 10 m wind | 445 (36) | −0.5 [−1.4, 0.5] | 4.1 | 5.4 |
| Falls Creek (1,765 m) | 2 m temperature raw | 445 (36) | +3.54 K [3.27, 3.82] | 3.72 | 4.41 |
| Falls Creek | Free-atmosphere T at station height | 445 (36) | +0.20 K [−0.01, 0.39] | 1.22 | 1.52 |
| Falls Creek | 10 m wind | 443 (35) | −17.1 [−20.0, −14.5] | 17.1 | 19.9 |
| Mt Hotham (1,849 m) | 2 m temperature raw | 441 (34) | +3.96 K [3.63, 4.32] | 4.17 | 4.89 |
| Mt Hotham | Free-atmosphere T at station height | 441 (34) | +0.04 K [−0.12, 0.20] | 1.11 | 1.40 |
| Mt Hotham | 10 m wind | 445 (36) | −22.1 [−26.1, −18.4] | 22.3 | 25.7 |
| Hotham Airport (1,295 m) | 2 m temperature | 442 (36) | +0.09 K [−0.29, 0.46] | 1.39 | 1.75 |
| Hotham Airport | 10 m wind | 442 (36) | −6.5 [−8.1, −5.1] | 7.2 | 9.3 |
| Omeo (690 m) | 2 m temperature | 407 (17) | −1.68 K [−2.09, −1.18] | 2.38 | 2.78 |
| Mystic (797 m) | 2 m temperature | 863 (36) | −5.11 K [−5.48, −4.74] | 5.13 | 5.63 |
| Mystic | 10 m wind | 863 (36) | −1.5 [−3.0, −0.3] | 4.8 | 6.6 |
| Mystic | Gust | 863 (36) | −3.3 [−5.1, −1.5] | 7.6 | 10.3 |

- **Mountain stations:** raw GFS 2 m temperature is +3.5 to +4.0 K too warm because the GFS ground is 600-700 m too low. The GFS free-atmosphere temperature at the station height has no bias (+0.04 to +0.20 K, MAE 1.1-1.2 K). Summit winds are far too weak (−17 to −22 km/h), which is a terrain-exposure effect that a 25 km grid cannot represent.
- **Mystic temperature:** the −5.1 K "bias" matches the known +5 °C warm sensor (CLAUDE.md, decided 2026-11-30). It is not evidence about GFS. The error SD (2.38 K) and correlation (0.94) are the usable measures.
- **Analysis against forecast (Amendment 2):** step 0 and step 6 compared on identical valid hours. In 50 of 57 comparisons there was no detectable difference. Step 0 was closer for MSLP at 4 stations (0.05-0.10 hPa) and for Hotham Airport temperature (0.08 K). Step 6 was closer once (Mystic dew point, 0.09 K). Over 0-6 h, the GFS forecast error is dominated by representativeness, not by forecast length. The per-lead rows in `t25_gfs_vs_obs.csv` mix lead with time of day and must not be read as error growth.

### 3.5 By weather condition (strata)

The historical days were chosen as season × regime cells, but each regime has only 3-4 days, and JJA has 4 days. Per the protocol minimum (at least 5 days and at least 20 pairs), **regime strata are insufficient**: they are reported in the tables with status `insufficient` and must not be read. Season (DJF, MAM, SON) and daytime against other hours are usable. One example: the GFS 850 hPa wind deficit at Mystic is largest at night (step 0, −14 km/h) and smaller in daytime. The pattern for Mystic temperature (GFS closer in daytime only) is in `t25_threeway.csv`, stratum `daytime`.

### 3.6 Limitations (TODO 25)

1. BARRA-C2 ends 2026-07-31, so the 17 recent days have observations only.
2. 19 days are not enough to compare regimes. 36 days in one 13-month window is not climatology.
3. Three BARRA boxes cover only 4 of the 7 points.
4. Station coordinates and heights are not re-verified.
5. The Mystic temperature sensor is warm (known), so its RH is confounded.
6. Gust definitions differ, and BARRA gust and CAPE/CIN intervals are unverified.
7. **This compares NOAA GFS 0.25° with BARRA-C2. It does not measure the Open-Meteo `gfs_seamless` product used operationally.** That product's surface fields come from a finer GFS grid and are height-corrected by Open-Meteo (the Mystic cell's elevation is reported as 786 m).
8. Forecast skill beyond 6 h is outside this data set (f000-f006 only).

---

## 4. TODO 26 — forecast availability

Delays come from `model_runs/log.csv` (Open-Meteo `meta.json`, **REPORTED** availability, minute-truncated). Exact observations and censored observations are kept apart (censored = at a check, the run was not yet there).

### 4.1 Delays (worst value per run; hours after run start)

| Model | Runs | Median | p90 | Maximum (exact) | Above 7 h | Above 8 h | Censored observations above the current assumption |
|---|---|---|---|---|---|---|---|
| GFS (`ncep_gfs025`) | 50 | 6.16 | 6.46 | **8.00** (12 UTC on 2026-12-01) | 1 | 0 | none beyond 8.00 |
| ECMWF | 49 | 7.71 (00/12 UTC: 8.05/8.06) | 8.22 | **8.69** | 49 | 17 | **00/12 UTC above 8.75-8.77 h on 5 checks** (12-02 00 and 12 UTC, 12-04 12 UTC, 12-05 00 UTC, 12-10 12 UTC) |
| ICON (`dwd_icon`) | 48 | 4.28 | 6.68 | 7.92 | 4 | 0 | **above 8.75 h on 4 checks** (12-09 00 and 12 UTC, 12-10 12 UTC; 12-13 00 UTC **above 10.2 h**) |

By cycle, ECMWF 00 and 12 UTC are later (median 8.05) than 06 and 18 UTC (7.1). GFS 12 UTC carries the one 8.00 h outlier. The earlier laptop reading of 8.33 h for GFS (delay report, 2026-12-02) is a different client and is not in this log.

**Independent upstream evidence (GFS only):** the NOAA S3 `last_modified` stamps of the 144 reference cycles put publication of the anl/f000-f006 files 3.49-5.80 h after the run started (median 3.55-3.60 h). Open-Meteo reported GFS about 2.6 h after NOAA in the median. This is provider-reported publication. It is not Altura's receipt.

### 4.2 Stale and missing runs

- **Missing:** about a third of runs in the span were never seen (GFS 24 of 74, ECMWF 25 of 74, ICON 25 of 73). Checks happen twice a day and `meta.json` shows only the newest run, so this is **"not observed", not proof of absence**.
- **Stale:** the long ICON episode, where the 2026-11-30 12 UTC label was reported until 2026-12-02 08:46 (up to 6 cycles behind, 44.8 h old). TODO 39 (section 5.1) shows that **the data changed during this episode while the label did not**: the metadata was stale, and the data may not have been. Shorter episodes are in `t26_stale_checks.csv`. No disagreement between servers was seen within the GitHub log.

### 4.3 Job timing (archive receipt)

- **Receipt windows:** commit time minus `fetched_utc` has a median of 0.02 min and a maximum of 5.0 min (105 files). Git stamps whole seconds, and 7 files show commits up to 0.6 s "before" their fetch (truncation).
- **Two files are contradictory:** `2026-11-25T0153Z` was committed by a laptop commit 34 s before its `fetched_utc`, and `2026-11-25T0603Z` 31 s before. Either two clocks were involved, or history was rewritten. They are treated as unknown.
- **Fetch times:** irregular. Only about 28 of 105 files are within minutes of the 08:45 or 20:45 UTC schedule. Others come from late scheduled runs, manual runs and the 2026-11-25 setup day. A breakdown by trigger would need the GitHub run list, which was not fetched.

### 4.4 The proposed release schedule (DECISIONS 2026-12-02; evaluated, not implemented)

The schedule has releases at 06:00, 09:00, 18:00 and 21:00 Melbourne time (18 local days, all AEDT), with a uniform 9 h rule (a run counts as known 9 h after its start). "Not available" means the log showed an older run at or after the release time.

| Release | Model | 9 h run available | 9 h run **not** available (leak) | Unknown | 9 h rule older than newest confirmed | Newest-run age, median / maximum (h) |
|---|---|---|---|---|---|---|
| 06:00 | GFS | 9 | 0 | 9 | **15** | 7 / 19 |
| 06:00 | ECMWF | 10 | 0 | 8 | 0 | 13 / 19 |
| 06:00 | ICON | 14 | **1** | 3 | 14 | 7 / 31 |
| 09:00 | GFS | 16 | 0 | 2 | 0 | 10 / 16 |
| 09:00 | ECMWF | 12 | 0 | 6 | 0 | 10 / 16 |
| 09:00 | ICON | 15 | **1** | 2 | 9 | 7 / 34 |
| 18:00 | GFS | 11 | 0 | 7 | **14** | 7 / 13 |
| 18:00 | ECMWF | 13 | 0 | 5 | 0 | 13 / 25 |
| 18:00 | ICON | 14 | **2** | 2 | 8 | 13 / 43 |
| 21:00 | GFS | 14 | 0 | 4 | 0 | 10 / 16 |
| 21:00 | ECMWF | 12 | 0 | 6 | 0 | 10 / 16 |
| 21:00 | ICON | 9 | **2** | 7 | 2 | 10 / 46 |

How often the refresh brought newer data: 06:00→09:00 ECMWF 12 of 18, ICON 10 of 18, GFS 1 of 18. 18:00→21:00 ECMWF 12 of 18, ICON 3 of 18, GFS 0 of 18.

Reading:
- The 9 h rule is **safe for GFS and ECMWF** in this period.
- It is **one cycle too conservative for GFS** at 06:00 and 18:00. The GFS 06/18 UTC run (about 6.2 h) is usually available but excluded.
- It **leaks for ICON** on 6 release-days, because ICON's tail (above 8.75 h and above 10.2 h) exceeds 9 h.
- The 09:00 and 21:00 refreshes mainly bring the newer **ECMWF** run (two thirds of days). They almost never bring a newer GFS run.
- "Unknown" is large (2-9 per row) because of the twice-daily checks.

### 4.5 Limitations (TODO 26)

- 18 days, one season, one client (GitHub runners), and minute-truncated availability.
- Twice-daily checks censor most delays and hide a third of the runs.
- There are no timestamps at all for April to November 2026.
- Open-Meteo's `meta.json` describes `ncep_gfs025`, `ecmwf_ifs025` and `dwd_icon`, not the seamless products actually requested (see 5.1).
- **Confirmed availability is not established for any run.** All availability here is reported by the provider, or bounded by Altura's commit times.

---

## 5. TODO 39 — provider metadata

### 5.1 Do run labels identify the data? (VERIFIED, `t39_label_pairs.csv`, `t39_same_label_by_lead.csv`)

Every pair of consecutive archive files was checked per model. The measure is the share of future-hour values (present in both files) that changed.

| Model | Pairs with the same label | … of which any value changed | Pairs with a new label: median share changed |
|---|---|---|---|
| ECMWF | 39 | **0** | 73 % |
| GFS (`gfs_seamless`) | 39 | **4 (surface only, 40-44 % of surface values; pressure levels unchanged)** | 77 % |
| ICON | 41 | **5 (surface 43-67 %, pressure levels 67-95 %)** | 80 % |

- **GFS:** in the 4 same-label changes, the later file's surface values already matched the next labelled run in 2 cases (76 %; 2026-11-25 06:02 and 2026-12-06 06:55). In the other 2 cases (2026-12-09 23:44 and 2026-12-13 00:32) they did not match the next labelled run (6-7 %), which fits an intermediate run that was never logged.

  INFERRED: `gfs_seamless` surface fields come from the 0.11°/0.13° GFS grid. That grid is published and served independently of the `ncep_gfs025` metadata, sometimes before the label changes (5.7-6.5 h after run start in these cases). The label then names the **pressure-level** run, not the surface run. This is the "product mismatch" the delay report flagged (§8.3). It is now observed in the data, and here the surface component was **ahead of** the label, not behind it.
- **ICON:** all 5 same-label changes fall in the 2026-11-30 12 UTC "stale" episode. The data changed at almost every fetch while the label stayed. The delay report's statement that the dashboard "scored a 1.5-2-day-old ICON run" (§8.5) rested on the label. **It is not supported by the data.** Which run supplied the data is UNKNOWN (there is no ICON reference).
- **ECMWF:** labels and data never disagreed in this test.

### 5.2 GFS identity test against the NOAA reference (`t39_*`, `t39b_*`; Amendment 3)

- **Exact reproduction is not possible.** The pre-registered exact-match step chose the best interpolation on the labelled run's hours. No method reproduced Open-Meteo's pressure-level values within its rounding for more than 39 % of hours (best: one fixed node, 39 %; bilinear 27 %).

  Bilinear interpolation at the cell coordinates Open-Meteo returned leaves small residuals against the labelled run (median absolute: T 0.09-0.12 K, height 0.6 m, wind 2.2-4.1 km/h; 2,205 hours per variable). These are small, but larger than rounding. Open-Meteo's own interpolation is UNKNOWN.
- **Closest-candidate test (decided before it was run).** At valid hours with two candidate cycles (the label run's step 0 against the previous run's step 6; the label run's step 6 against the next run's step 0), a "decisive" hour is one where the candidates differ by more than 3 × the residual noise.
  - At the label run's start: 327 decisive hours were closer to the label run and 24 closer to the previous run (no file had a majority for the previous run).
  - At step 6: 354 were closer to the label run and 55 closer to the next run.
  - **All 55 "next run" verdicts occurred when the next run could not yet have existed at fetch time** (fetch earlier than next init + 5.58 h, the smallest logged GFS delay). They measure the method's false-attribution rate (about 14 %).
  - Where the next run **could** have been served (7 decisive hours), all 7 favoured the label run.

  Conclusion: **no evidence that GFS pressure-level data came from a run other than the label**, within the resolution of this test. The test has limited power: 4,403 of 4,410 step-6 hours were undecided or impossible.

### 5.3 Timestamp classes

| Time | Where | Class |
|---|---|---|
| Issue (run) time | `model_runs` `run_init_utc` from `meta.json` | **Reported** (never confirmed: seamless responses carry no run provenance; Stage 1 `confirmed_issue_time_utc` is always null by design) |
| Provider availability | `available_utc` from `meta.json` (minute-truncated) | **Reported** (one server's view) |
| NOAA publication | S3 `last_modified` (GFS reference only) | **Reported** (HTTP header, possibly a later rewrite) |
| Request start | archive `fetched_utc` | **Confirmed lower bound** on receipt (Altura's clock before the first request) |
| Receipt | not recorded in the historical archive. Stage 1-3 raw archives record `response_complete_utc` (exact) | Historical files: **bounded** between `fetched_utc` and commit time + 1 s. Stage archives: **confirmed** |
| Metadata check time | `matching_log_row_utc` | A logged check saw the same values. **Not** a confirmed retrieval time |

### 5.4 Stage 1 metadata edge cases (`design/data_foundation.md` A5) as the code stands

- **Fixed (Stage 4):** two empty strings no longer count as a match (`rawarchive.py:140`, `present()` requires a non-blank string).
- **Still open:**
  - There is no staleness limit on `latest.json`. The live validation used an 11-day-old file without a flag.
  - Exception attempts keep only the error type.
  - `end_hour` being inclusive and the `GMT` label were each observed once and are undocumented.
  - The confirmed issue time is always null.
- **New (this run):**
  - The `ncep_gfs025` label does not describe `gfs_seamless` surface fields (5.1).
  - The `dwd_icon` label can stay fixed while ICON data change (5.1).
  - Neither case can be detected from the metadata alone.

### 5.5 Limitations (TODO 39)

- No reference data for ECMWF or ICON, and no NOAA reference for the 0.11°/0.13° GFS surface grid.
- The identity test is limited by Open-Meteo's unknown interpolation.
- Value comparisons depend on 0.1-unit rounding.
- The recent reference covers only 2026-11-22 to 12-08.

---

## 6. TODO 38 — receipt-based time gating

### 6.1 Consumers and affected benchmarks (inventory from code; VERIFIED by search)

| Consumer | Data | Gate today | Receipt evidence possible? |
|---|---|---|---|
| `creo_walkforward.py` Part A (test inputs) | Single Runs API (`data/single_runs/`) | `issue`: run + `PUBLISH_DELAY_H`, **enforced** | **No**: downloaded after the fact. Only estimated availability. |
| `creo_walkforward.py` Part B gated / benchmark | Previous Runs / Historical | `prev` (0 days pass) / ungated | No |
| `rules_build.py` `forecast` (v4 against v3), `--rules` (v5, v3.1), `--windows` (TODO 22) | Single Runs leads 1-2 | `issue`, **enforced** | No |
| TODO 17 direction check (`data/direction_check/script/direction_check.py`) | Single Runs | `issue`, enforced | No |
| `time_gate_report.py` | all | report only | — |
| `sourcetables` `src_forecast_archive` + `timegate` kind `received` | archive and Stage 1-3 raw archives | **not used by any script** | Yes: Stage archives exact. Historical files: none recorded (can't tell). Bounded by commit time in this test. |
| `weighting_review.py`, `update_corrections.py`, `calibrate_valley_wind.py` | `forecast_archive/` files | ungated (no day-ahead skill claim) | possible (commit bounds) |
| scoreboard, `creo_test`, `creo_train`, `forecast_error` | Historical Forecast API | `none` (no issue time) | No |
| Daily job and dashboard | live | no gate (uses what it fetched) | — |
| Tests | `test_receta` (known failure: 8.00 h > 7 h), `test_timegate`, `test_timeprov` | — | — |

**Affected historical benchmarks:** every saved result that claims day-ahead skill on Single Runs inputs. That is the Creo walk-forward Part A, the v4/v5/v3.1 rules tests (DECISIONS 2026-12-01), the windows test (TODO 22) and the TODO 17 direction check. They rest on GFS 7 h, ECMWF 8.5 h and ICON 5 h at the 08:45 UTC cut-off.

**Receipt gating cannot re-base them.** It can only make them conservative through the assumed delays. The earlier sensitivity work (delay report §5) showed that GFS delays up to 8.75 h change no gated result. **The open risk is ECMWF and ICON** (6.3).

### 6.2 Isolated test of a receipt-bounds rule (pre-registered; `tools/receipt_gate.py`)

Rule: lower bound = `fetched_utc` (certain), upper bound = commit time + 1 s. Pass if upper ≤ cut-off, block if lower > cut-off, otherwise can't tell. It is expressed with `timeprov.Availability` (estimated, `not_after`, `not_before` = fetch) and `timeprov.classify`, applied to every archive file × model × flying day × cut-off, and compared with the existing `issue` kind.

| Cut-off | Issue passes, receipt passes | Issue passes, **receipt blocks** | Issue blocks, receipt passes | Receipt can't tell |
|---|---|---|---|---|
| 08:45 UTC on D−1 (lead 1) | 3,129 | 71 | 0 | 120 (contradictory files and unlabelled files) |
| 08:45 UTC on D−2 (lead 2) | 2,866 | 71 | 0 | 120 |
| 18:00 local on D−1 | 3,123 | 54 | 0 | 120 |
| 21:00 local on D−1 | 3,179 | 21 | 1 | 120 |
| 06:00 local on D | 3,231 | 49 | 0 | 120 |

- In **strict mode** (only confirmed availability passes), nothing in the historical archive passes: 20,454 can't tell and 11,046 blocked. This is correct, because commit time is an upper bound, not a receipt.
- **What the "issue passes, receipt blocks" pairs are (post-hoc, Amendment 4):**
  - 78 are runs Altura **had already received in an earlier file** before the cut-off. That is no leak: this file is simply later.
  - 183 are runs the provider **reported** available by the cut-off, but that Altura did not fetch before it (archive gaps).
  - 5 have no evidence.
  - None was contradicted at file level.

  The file-level comparison therefore mostly measures the irregular fetch times, not leakage.
- **Effect on inputs:** a benchmark that took, for each model-day, the newest archived file whose label passes the issue gate would use **a file fetched after the cut-off on 167 of 300 model-days**. On 99 of them the flying-window values differ from what Altura actually had at the cut-off (about 50 % of values). Most of this is archive gaps (a newer run existed, but no fetch happened between availability and cut-off), not provider lateness. It shows how much the choice of gate changes the inputs on this archive.

### 6.3 Leakage of the assumed-delay gate (run-centric, post-hoc, Amendment 4; `t38_run_centric*.csv`)

For each flying day, cut-off and model, the newest cycle the `issue` kind treats as known was checked against the evidence at the cut-off. The table counts days (period 2026-11-25 to 2026-12-13).

| Cut-off | Model (gate run) | Confirmed receipt | Reported available | **Not served (contradicted)** | No evidence |
|---|---|---|---|---|---|
| 08:45 UTC on D−1 | ECMWF (00 UTC at 8.5 h) | 0 | 12 | **2** (older run seen at 08:46 on 12-02 and 12-05) | 4 |
| 08:45 UTC on D−1 | ICON (00 UTC at 5 h) | 2 | 7 | **5** (12-09 and 12-13 strong: older run served at 08:45, data identical to the 06:20 and 00:32 files; 12-01 run (older label at 08:46) and 12-02 run (older label at 07:23), both in the stale-label episode, label-only; 11-27 run weak) | 4 |
| 08:45 UTC on D−1 | GFS (00 UTC at 7 h) | 3 | 11 | 0 | 4 |
| 21:00 local on D−1 | ECMWF | 11 | 1 | 2 (weak: older run 74 min before the cut-off) | 4 |
| 21:00 local on D−1 | ICON | 9 | 0 | 5 (weak) | 4 |

The post-cut-off check assumes that a provider never withdraws a run it has served; no withdrawal was seen.

**Verified leak cases at the operational 08:45 UTC cut-off:**
- **ECMWF 00 UTC was not being served** on 2 of 14 determinable days (the run was still older at 08:46).
- **ICON 00 UTC was not being served** on 2 determinable days with **data-level** confirmation (12-09, 12-13), plus 2 label-only cases and 1 weak case.
- GFS has none.

If the April-November 2026 history behaved like this, about 1 in 7 ECMWF day-ahead model-days in the gated benchmarks used a run that was not yet available. This is INFERRED: there are no timestamps for that period. The same holds for an unknown share of ICON model-days.

### 6.4 Tests (`logs/tests.log`)

- `tools/test_receipt_gate.py`: 13 synthetic tests pass. They cover upper bound before or at the cut-off, the whole-second commit stamp, lower bound after the cut-off, a straddling case, a missing commit, strict mode, a commit before the fetch (contradiction), and the leak case where issue passes and receipt blocks. A sweep confirms that a file fetched after the cut-off is never passed.
- `tests/test_timegate.py` (12) and `tests/test_timeprov.py` (31) pass unchanged.
- `tests/test_receta.py`: 19 of 20 pass. The 1 failure is the known `test_publish_delays_cover_the_run_log` (TODO 26: GFS 8.00 h > 7 h).

### 6.5 Limitations (TODO 38)

- The receipt bounds rely on Git commit times. 2 files contradict their fetch times, and commit time is set by the committing machine's clock.
- The leak counts come from 18 days, with twice-daily checks.
- Single Runs benchmarks can never get receipt evidence.
- "Availability by a cut-off" is not a confirmed lead time anywhere in this report.

---

## 7. Recommendations (for decision; none implemented)

1. **TODO 26/38: correct the assumed delays before any number claims day-ahead skill.** The evidence supports at least:
   - ECMWF 00/12 UTC **above 8.75 h** (8.5 h contradicted).
   - ICON **above 10.2 h** for its tail (5 h contradicted).
   - GFS **8.5 h** (as the delay report proposed; 7 h contradicted).

   The 08:45 UTC cut-off plus an ECMWF delay above 8.75 h removes the ECMWF 00 UTC run from every lead-1 day-ahead test. That is a material re-basing and needs Fabian's decision. An alternative is to label those results "estimated availability; ECMWF 00 UTC availability at 08:45 UTC not assured (about 1 in 7 days late, Dec 2026)".
2. **Re-run the Single Runs benchmarks under a conservative per-model delay** (ECMWF 9 h, ICON 11 h or "ICON 00 UTC excluded at 08:45", GFS 8.5 h), and label them separately from the originals (TODO 27 rule). The originals are kept.
3. **For data collected from now on, use receipt-based gating** (`received` kind on Stage 1-3 archives, exact `response_complete_utc`). For the historical `forecast_archive/` files, decide whether commit time + 1 s may serve as an "estimated, not-after" bound in benchmark mode. It cannot pass in strict mode. Exclude the 2 contradictory files.
4. **Release schedule (TODO 26):** the uniform 9 h rule is safe for GFS and ECMWF in this period but leaks for ICON and drops the GFS 06/18 UTC run at 06:00 and 18:00. A per-model rule (GFS 8.5 h, ECMWF 9 h, ICON gated on observed availability) would fit the evidence better. The 09:00 and 21:00 refreshes are worth keeping mainly for ECMWF. **Headline evening release:** at 18:00 (07:00 UTC) the newest ECMWF is usually the previous day's 18 UTC run (median age 13 h). At 21:00 (10:00 UTC) it is usually that day's 00 UTC run (median age 10 h; newer than at 18:00 on 12 of 18 days). The choice is Fabian's.
5. **TODO 39:**
   - Treat a reported label as identifying **ECMWF data and GFS upper-air data only**.
   - Record the GFS 0.11°/0.13° (`ncep_gfs013`) metadata beside `ncep_gfs025`, if Open-Meteo provides it (needs a check of the public documentation; no request was made here).
   - Detect ICON label staleness from the data: a same-label change in values means the label is stale.
   - Add a staleness limit to `latest.json` use in Stage 1.
   - Confirmed issue times still need a run-specific source (TODO 25 Stage 6).
6. **TODO 25:**
   - Use GFS 0.25° only for free-atmosphere and synoptic variables (700 hPa and above, MSLP).
   - Do not use it as a near-surface truth in the Alps.
   - BARRA-C2 is the better near-surface analysis at the mountain stations, but it is not truth: summit winds are badly under-represented by both.
   - A regime or season ranking needs more matched days (at least 5 per cell). Most usefully, add BARRA-C2 boxes or points for Wangaratta and Omeo, which are within the existing BARRA domain but outside the downloaded boxes. That would be a new download and needs approval.
7. **Monitoring:** the twice-daily `meta.json` checks miss a third of runs and censor most delays. Measuring delays well needs more frequent metadata checks, which is a workflow change needing approval.

## 8. Proposed implementation steps (each needs separate approval)

1. Decision record: the replacement delay values or labelling (recommendation 1), with this report as evidence.
2. Receta: update `PUBLISH_DELAY_H` (and `test_receta`'s rule to include censored observations). Re-run the gated benchmarks under the new values. Write labelled reproductions beside the originals.
3. `timegate`: add a "bounded receipt" kind for the historical archive (benchmark mode only), or confirm `received` as the only receipt kind. Move `tools/test_receipt_gate.py` into `tests/`.
4. Stage 1 collector: record the GFS surface-grid metadata and a staleness flag. Add an ICON same-label-change check to the coverage monitor.
5. Release schedule: decide the per-model rule and the headline release, then implement it with the gate (TODO 26).
6. Source research (TODO 25): approval for the extra BARRA-C2 points and the run-specific source (Stage 6).

## 9. Protection check and reproducibility

See `provenance/protection_check.txt`. It compares the SHA-256 of all tracked code, settings, tests, design and `*.md` files and the working-tree status before and after the run, plus the ERA5 collector diff checksum and the `era5.service` state.

Reproduce (from the project root, `.venv` active), in order:

```
python evaluations/m4_batch_c/tools/extract_gfs.py
python evaluations/m4_batch_c/tools/extract_barra.py
python evaluations/m4_batch_c/tools/extract_obs.py
python evaluations/m4_batch_c/tools/compare.py
python evaluations/m4_batch_c/tools/availability.py
python evaluations/m4_batch_c/tools/label_identity.py
python evaluations/m4_batch_c/tools/label_identity_b.py
python evaluations/m4_batch_c/tools/receipt_gate.py
python -m unittest evaluations/m4_batch_c/tools/test_receipt_gate.py
```

The extractors skip completed checkpoints whose source checksum is unchanged.

## 10. Proposed documentation text (not applied; tracked documents were not edited)

- **DECISIONS (proposed entry):** "2026-12-13 — M4 Batch C research run (evaluation only; `evaluations/m4_batch_c/REPORT.md`). Findings: assumed publication delays contradicted for all three models (GFS 8.00 h, ECMWF above 8.75 h, ICON above 10.2 h). The 08:45 UTC gate passed ECMWF 00 UTC on 2 of 14 determinable days, and ICON 00 UTC on at least 2, when the run was not served. Single Runs benchmarks cannot be receipt-gated. Run labels identify ECMWF and GFS upper-air data, but not GFS surface or ICON data. The ICON 'stale run' of 2026-11-30 to 12-02 was stale metadata. GFS 0.25° agrees with BARRA-C2 aloft but not near the surface; BARRA-C2 is closer at the mountain stations. No decision taken; recommendations in REPORT §7 await Fabian."
- **TODO 26 (add evidence line):** "Batch C evidence: ECMWF above 8.75 h (5 checks), ICON above 10.2 h; the 9 h uniform rule leaks for ICON (6 release-days of 72) and is one cycle conservative for GFS at 06:00 and 18:00."
- **TODO 38 (add evidence line):** "Receipt gating applies to forward data only; Single Runs benchmarks need conservative delays (REPORT §6-7)."
- **TODO 39 (add evidence line):** "Label reliability measured: ECMWF yes, GFS upper air yes, GFS surface and ICON no (REPORT §5)."
- **design/data_foundation.md A5:** add the two new metadata limitations (5.4).
