# M4 Batch C — research and validation report, version 2 (TODO 25, 26, 38, 39)

Version 2: 2026-12-14 (local; computed 2026-12-13 18:10-18:20 UTC), after the independent review. It **supersedes** `REPORT.md` (version 1, 2026-12-13), which is kept unchanged with all original outputs in `results/`. Corrected outputs are in `results_corrected/`. Section 0 lists what changed. Sections 1-10 are the full corrected report.

Evaluation only: no download, no installation, no change to code, settings, workflows, archives or tracked documents; nothing committed or pushed; no TODO closed. Everything is in `evaluations/m4_batch_c/` (Git-ignored).

Status words:
- **VERIFIED**: computed here from the recorded data, reproducible by the scripts in `tools/`.
- **REPORTED**: what a provider's metadata or an earlier report says, not independently checked.
- **INFERRED**: reasoning from verified facts, stated with its assumption.
- **UNKNOWN**: the evidence does not settle it.

New in version 2: three kinds of evidence about a forecast run are kept apart.
- **Label**: the run that Open-Meteo's `meta.json` names. This is REPORTED.
- **Receipt**: when Altura had the file, bounded by fetch time and commit time.
- **Identity**: whether the data themselves show which run they came from. VERIFIED only where Section 0.2 says so.

The methods were written in `PROTOCOL.md` before any comparison was computed. Amendments 1-4 were recorded during the first run. Amendment 5 holds the review corrections and was hashed (`provenance/protocol_sha256.txt`, 2026-12-13T18:10:02Z) before any corrected result was computed.

---

## 0. Corrections after the independent review

For each correction, the defect was reproduced on the original outputs, regression tests were added (`tools/test_corrections.py`, 27 tests, all pass), and the corrected rule was verified. `tools/check_defect_detection.py` runs the corrected-output checks on the original outputs, and all five fail there as they should (`logs/tests_corrections.log`). Only affected results were recomputed. Unaffected tables were recomputed and verified identical, not kept twice.

### 0.1 Weather station attribution (TODO 25)

**Defect.** The BOM Daily Weather Observations file for Mount Hotham (IDCJDW3055) states: "Pressure observations are from Dinner Plain (Mount Hotham Airport) {station 083055}". Version 1 filed these 38 pressure values under Mount Hotham (94906). They are the same observations as Hotham Airport's own DWO values (38 of 38 identical; airport file IDCJDW3056, station 083055). They were therefore counted twice as independent evidence, once at each station.

**Correction** (`tools/fix_station_pressure.py`):
- Each quantity is attributed to the station that measured it, read from each DWO file's header and consistent across all months of each file series.
- An observation present twice is kept once. Disagreeing copies would both be dropped (none occurred).
- The statistics were recomputed with `compare.py` unchanged, on the reused extracts.
- A scan of all point pairs and variables for other duplicated observations flags nothing after the correction. Before it, it flagged only this pair: 38 of 38 identical.

**Effect:**
- Mount Hotham now has **no pressure observation**.
- 43 rows changed, all of them Mount Hotham pressure:
  - 36 in `t25_gfs_vs_obs.csv`;
  - 6 in `t25_threeway.csv`;
  - 1 in `t25_obs_coverage.csv`.
- Every other table is byte-identical (`results_corrected/c1_table_changes.csv`).
- The continuous-series verdict pattern goes from **33 verdicts (12 BARRA-C2 closer, 5 GFS closer, 16 no difference)** to **32 (12, 5, 15)**.
- The removed verdict was "no detectable difference" (Mount Hotham MSLP: GFS 1.25 against BARRA-C2 1.47 hPa, 38 h, 19 days).
- **No conclusion changes.** Only the count and the coverage statement change.

### 0.2 Labels, receipt and run identity (TODO 26, 38, 39)

**Defect.** Version 1 treated the run named in Open-Meteo's metadata as if it identified the data that were served or received. TODO 39 itself showed that this fails for ICON and for GFS surface fields, but several availability conclusions still rested on it:
- **ICON 2026-12-09 ("strong, data-level").** Version 1 called this a strong leak case confirmed in the data. In fact the data at 08:45 UTC were unchanged only since a file fetched at 06:20 UTC, 6.3 h after the 00 UTC run started. The data themselves cannot show whether those 06:20 data were the 00 UTC run under an older label. The evidence is the label.
- **The six ICON release-day "leaks".** Five of the six fall in the episode where the data changed while the label stayed fixed.
- **"Confirmed receipt".** This meant "a file *labelled* with that run was received". The data's identity was not checked.

**Correction** (`tools/fix_label_evidence.py`, Amendment 5).

*Label against data.* Every archive file's data are compared with the most recent earlier labelled file, and with the previous file to build chains of unchanged data. Data count as unchanged when 0 of at least 1,000 common future-hour values changed. A new label always came with changed data in every file pair where both are labelled: at least 53 % of values changed in the 144 new-label pairs.

*Identity* counts as independently established only in two ways:

- **GFS pressure levels:** by the Amendment 3 reference test, per file (all decisive hours closer to the labelled run).
- **Data-level exclusion of a run:**
  - The file's data are unchanged since a file fetched before the run started. This is "certain".
  - Or unchanged since a file fetched before run start plus the smallest delay that model ever reported (ECMWF 7.05 h, GFS 5.58 h, ICON 3.35 h). This "assumes minimum delay". Labels can lag, so true delays may be shorter, and this is an assumption.

*Grading the claims.*

- **"Run not available at T"** claims are graded with the first archive file fetched at or after T. This assumes a provider does not withdraw a run it has served. The grades are:
  - data-level, certain;
  - data-level, assumes minimum delay;
  - label only;
  - unknown: label contradicted by data (that file's label had survived a data change).
- **"Run available"** claims are graded by whether a file with that label was received by T, and by its identity status.

**What the label test shows** (`results_corrected/c2_label_data_relation.csv`). Pairs that could be compared are those where both files carry a label.

| Model | Same label, same data | New label, new data | Data changed, label not | New label, same data |
|---|---|---|---|---|
| ECMWF | 39 | 48 | **0** | 0 |
| GFS (all fields) | 35 | 49 | **4** (surface fields only) | 0 |
| ICON | 36 | 47 | **5** (all in 2026-11-30 to 12-02) | 0 |

**GFS pressure-level identity per file** (105 files):

| Status | Files |
|---|---|
| Consistent with the label | 24 |
| Not established: only test errors (decisive hours closer to a run that could not yet have been served) | 16 |
| Not established: 1-4 decisive hours closer to a run that could have been served, mostly the previous run at the label run's start hour | 14 |
| No decisive hour | 9 |
| Outside the reference period | 42 |

The pooled conclusion of version 1 stands (no evidence that GFS pressure levels came from another run). Per file, however, identity is established for 24 files only. **No run's identity is independently established for ECMWF or ICON**, and for GFS surface fields the label is the only evidence.

**Conclusions that change.** "Data-level" in the table below always means **assumes minimum delay**: no leak claim reaches the "certain" grade.

| Version 1 statement | Version 2 |
|---|---|
| ECMWF 00 UTC not served at 08:45 UTC on **2 of 14** determinable days | **1 day with data-level support** (2026-12-05: data unchanged since 02:41 UTC). **1 day on the label only** (2026-12-02: data unchanged since 07:23 UTC, 20 min past the minimum delay). The 12 "available" days rest on provider-reported labels only; no archive file holds that run by 08:45. |
| ICON 00 UTC not served at 08:45 UTC on **2 days with data-level confirmation (12-09, 12-13)** plus 3 weaker | **1 day with data-level support** (2026-12-13: unchanged since 00:32 UTC, 0.5 h after the run start). **2 on the label only** (11-27, 12-09). **2 unknown** (12-01, 12-02: the label had survived a data change). |
| "About 1 in 7 ECMWF day-ahead model-days used a run that was not yet available" (INFERRED) | Between 1 and 2 of 14 days on labels. 1 of 14 with data-level support under the minimum-delay assumption. Same extrapolation caveat as version 1. |
| 9 h release rule **leaks for ICON on 6 release-days** | **1 release-day with data-level support** (2026-12-13 21:00). **5 unknown**: all in the 2026-12-01/02 episode where ICON data changed while the label did not. |
| 9 h rule "one GFS cycle more conservative than needed" at 06:00 and 18:00 (15 and 14 days) | The newer GFS run at those releases is **provider-reported only** on 14 and 13 of those days; a file with that label was received on 1 day each. **REPORTED, not verified.** |
| ECMWF censored delays above 8.75 h on 5 checks | **3 with data-level support** (12-02 12 UTC, 12-04 12 UTC, 12-05 00 UTC). **2 on the label only.** |
| ICON censored delays above 8.75 h on 4 checks, once above 10.2 h | **Above 10.2 h (12-13 00 UTC): data-level support.** 3 of the 4 above-8.75 h checks are label only. The fourth, on 12-02 at 08:46, and all five longer bounds of the 12-02 check (14.8-38.8 h) are **unknown**. |
| GFS maximum delay 8.00 h contradicts 7 h | Unchanged as a **reported** fact; no file shows the data. The label alone contradicts the 7 h assumption. For GFS surface fields the label can lag the data, so the true surface delay may be shorter. |
| Stale checks (all models) | 28 stale-check claims: 6 data-level (ECMWF 3, ICON 3), 13 label only, 9 unknown (GFS 3, ICON 6). For GFS the 3 unknown are surface changes under an unchanged label. |

### 0.3 Forecast coverage before selection (TODO 38)

**Defect.** Version 1 counted and chose archive files as forecasts for a flying day without checking that they held that day's flying window. It had three faults:

- **Files counted that did not hold the day.** 21,570 of the 31,500 file-model-day rows in the gate comparison did not contain the flying day's window at all. A further 645 were fetched after the window had begun, so their window hours were not forecasts. Every one of these was counted in the cross-table.
- **Ineligible files chosen.** The issue-gate choice of "newest admissible file" took an ineligible file on 7 of 600 model-day selections:
  - 6 were fetched after the window began (for example GFS for 2026-11-30, fetched at 11:21 local);
  - 1 did not hold the day at all (ICON for 2026-12-01, a file fetched on 12-02).
- **Hours compared by position.** The value comparison matched hours by their position in each file instead of by valid time. It silently skipped the **23** model-days whose two files were fetched on different local days. No pair was compared with misaligned hours. The comparison also used a hard-coded 10:00-18:00 window instead of Receta's 11:00-16:00.

**Correction** (`tools/fix_forecast_coverage.py`). A file is eligible for day D and a model only if all three hold:
- it holds every hour of Receta's window for D (`window_hours_for(D)`);
- the model has wind at the launch in at least `min_hours_scored(D)` (4) of those hours;
- it was fetched before the window began.

Ineligible rows are rejected before the gate comparison and before any file is chosen. A model-day without an eligible file is marked "no eligible forecast", never filled: 3 model-days, 2026-11-26 at lead 2, before the archive began. Values are compared by valid hour.

The re-implementation, run first in "original mode", reproduces all 10 original `t38_*` files **byte for byte** (`logs/fix_forecast_coverage.log`). The same rule with the old 10:00-18:00 window gives nearly identical counts (`results_corrected/c3_window_10_18/`).

**Effect:**

| Result | Version 1 | Version 2 |
|---|---|---|
| File-model-day rows compared | 31,500 | 9,285 eligible (21,570 without the window, 645 fetched after it began) |
| "Issue passes, receipt blocks" pairs | 266 (78 confirmed elsewhere, 183 reported only, 5 no evidence) | **251** (70, 176, 5). The 15 removed: 12 fetched after the window began, 3 without the day. |
| Model-days whose issue-gate file was fetched after the cut-off | 167 of 300 | **166 of 300** (3 with no eligible file) |
| Different-file model-days with value differences | 99 of the 151 compared (50 % of values); 23 skipped | **121 of 173, all compared** (54 % of values) |
| Strict-mode classes | 20,454 can't tell, 11,046 blocked | 8,304 can't tell, 981 blocked (of the eligible rows) |
| Run-centric check | — | **unchanged** (it never selected files) |

**Conclusion:** unchanged in direction. The gate choice changes the inputs on most model-days, and that is still mostly archive gaps, not provider lateness.

---

## 1. Answers in brief (corrected)

| Item | Main verified finding | What it means for tomorrow's decisions |
|---|---|---|
| **25** Weather sources | On 19 matched days, NOAA GFS 0.25° and BARRA-C2 agree closely in the free atmosphere at Mystic (700 hPa: temperature MAE 0.6 K, wind vector difference 9-11 km/h). They differ most at 850 hPa (GFS wind 12 km/h weaker) and near the surface, where GFS's smooth terrain (Mystic cell 692 m; mountain stations about 1,160 m against 1,295-1,849 m) dominates. Against independent BOM stations, BARRA-C2 is closer than raw GFS at the mountain stations: **12 of 32 continuous-series verdicts BARRA-C2 closer, 5 GFS closer, 15 no difference**. At Mystic, GFS is closer for wind and gusts, and the two are level for temperature. | GFS 0.25° is usable for upper-air and synoptic inputs. It is not a substitute for a high-resolution source near the ground in mountain terrain. BARRA-C2 is the better near-surface analysis, but it is a model too, and neither reproduces the summit winds. 19 days with BARRA-C2 and 36 with observations cannot rank sources by weather regime or season. |
| **26** Availability | The current delays (GFS 7 h, ECMWF 8.5 h, ICON 5 h) are each **contradicted by the provider-reported labels**. **Data-level support** (assumes minimum delay) exists for ECMWF above 8.75 h (3 checks) and ICON above 10.2 h (1 check). GFS 8.00 h is label only. About a third of runs were never seen in the labels (twice-daily checks). NOAA's own GFS files were published 3.5-5.8 h after run start. | The 9 h release rule never claimed a GFS or ECMWF run that the labels showed unavailable. For ICON, **1 release-day** has data-level support for a leak; 5 more are **unknown** because the ICON label was stale. The "GFS one cycle too conservative" finding rests on **reported labels only**. 18 days, one season (AEDT). |
| **39** Metadata | ECMWF: label and data never disagreed (0 of 87 labelled pairs). GFS pressure levels matched the labelled run in the pooled reference test, and **per file in 24 files**. **GFS surface data changed under an unchanged label 4 times. ICON data changed under an unchanged label 5 times** (2026-11-30 to 12-02: stale metadata). | A label is **never** independent evidence of run identity. It is consistent with the data for ECMWF. Per file, it is confirmed for GFS pressure levels only where the reference test is decisive. It is unreliable for GFS surface and ICON. No confirmed issue time exists for the seamless products. |
| **38** Timing integrity | The gated benchmarks (Creo walk-forward Part A, `rules_build` Single Runs, TODO 17 direction check) use Single Runs data downloaded after the fact: **no receipt evidence can exist for them**. A receipt-bounds rule was tested in isolation on the 9,285 eligible file-model-day rows. At the 08:45 UTC cut-off, the assumed-delay gate passed a run that was not being served on **1 ECMWF day and 1 ICON day with data-level support** (assumes minimum delay), plus 1 ECMWF and 2 ICON days on labels only; 2 ICON days are unknown. | The day-ahead assumption is contradicted for ECMWF and ICON, but the data-level evidence is thin (2 days) and rests on a minimum-delay assumption. Receipt gating works only for data collected from now on. The historical Single Runs benchmarks need a conservative delay, labelled "estimated availability". |

---

## 2. Inputs, provenance and protection

- **NOAA GFS reference:**
  - 36 UTC days and 144 cycles: 19 historical days (2025-10-26 to 2026-07-24, labelled by season and regime) and 17 recent days (2026-11-22 to 12-08).
  - Analysis plus f000-f006, from `data/raw/gfs_reference/netcdf/` (read only).
  - Extracted once, with each source file's SHA-256 in the checkpoints (`work/gfs/*.done`).
- **BARRA-C2:** the `data/barra2/` boxes for the 19 historical days. They cover Mystic, Falls Creek (94903), Mt Hotham (94906) and Hotham Airport (94905). Wangaratta, Benalla and Omeo are outside the boxes.
- **Observations:**
  - Mystic raw FreeFlightWx (760 h) and Mystic 10-min bins (243 h).
  - BOM half-hourly (2,083 h).
  - BOM Daily Weather Observations at 9 am and 3 pm (152 rows). **Version 2:** each DWO quantity is attributed to its measuring station (0.1). The corrected table is `results_corrected/c1_obs/obs_hourly.csv`; the original `work/obs_hourly.csv` is unchanged.
- **Logs and archive:** a snapshot of `origin/main` at 5be7fd9, with 105 archive files and 268 log rows (2026-11-25T02:41Z to 2026-12-13T10:10Z).
- **Protection:** section 9.

---

## 3. TODO 25 — GFS 0.25° against BARRA-C2 and observations

### 3.1 Comparability checks (VERIFIED unless stated)

| Item | Finding |
|---|---|
| Variable definitions | GFS 2 m temperature, dew point and RH, 10 m wind, MSLP and pressure-level fields are instantaneous. Radiation, cloud and precipitation are run-start averages and accumulations, de-averaged to hourly values and stamped HH:30. GFS gust is the instantaneous surface gust. The interval of BARRA `wsgs` and CAPE/CIN is not verified. BARRA CIN is sign-aligned to GFS. Gust comparisons are indicative only. |
| Units | K→°C, Pa→hPa, m/s in tables (km/h in this report). |
| Duplicates | The duplicate GFS APCP message was value-identical and excluded. **Version 2:** the 38 DWO pressure values filed under Mt Hotham were Hotham Airport's own observations. They were re-attributed and counted once. A duplicate scan across all point pairs and variables finds no other duplicated observation. |
| Analysis versus step 0 | GFS `anl` and `f000` are not identical (pressure-level temperature MAE 0.14-0.19 K). Step 0 of the forecast file is used as the analysis. |
| Spatial | Bilinear interpolation to each point. Terrain: GFS Mystic 692 m (launch 797 m, BARRA 588 m); Falls Creek 1,155 m (station 1,765 m); Mt Hotham 1,172 m (1,849 m); Hotham Airport 1,160 m (1,295 m). **BOM station coordinates and heights are approximate and were not re-verified.** |
| Vertical | Raw values are primary. A lapse-rate version (−6.5 K/km) is secondary. At stations more than 300 m above GFS terrain, the GFS free-atmosphere temperature at station height is also given. |
| Time | Instantaneous fields at HH:00. DWO 9 am and 3 pm local are converted with `zoneinfo` (GFS step 4 under AEDT, step 5 under AEST). |
| Overlapping cycles | Never pooled as independent. The continuous series uses each valid hour once. All intervals are 95 % day-block bootstrap intervals (2,000 resamples, seed 20261213). |
| Coverage | Mystic: 1,003 observed hours over 56 days, no pressure. Mountain stations: about 450 h over 35-37 days for temperature and wind. Pressure: Falls Creek 414 h (18 days) and Hotham Airport 449 h (37 days). **Mt Hotham has no pressure observation** (version 1 wrongly listed 38 DWO hours, which belong to Hotham Airport). Benalla 16 h (insufficient). Omeo 414 h, no BARRA. |

### 3.2 Atmospheric agreement: GFS against BARRA-C2 at Mystic (unchanged)

Each value is GFS minus BARRA-C2, at step 0, with the continuous series in brackets. Winds are in km/h.

| Variable | n (days) | Bias [95 %] | MAE | r |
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
| CAPE | 76 (19) | −61 J/kg [−121, −17] | 66 (median abs diff) | 0.57 (Spearman) |
| Low cloud (cont) | 456 (19) | +10.7 % [5.3, 17.1] | 19.3 | 0.70 |
| Mid cloud (cont) | 456 (19) | −9.0 % [−14.5, −3.3] | 16.9 | 0.61 |
| Shortwave radiation (cont) | 456 (19) | −4 W/m² [−19, 12] | 42 | 0.95 |

The two analyses agree in the free atmosphere. GFS 850 hPa winds at Mystic are systematically weaker, most at night. The near-surface differences come mainly from the different model ground heights. Full table: `results/t25_gfs_vs_barra.csv`, which is unaffected by the corrections.

### 3.3 Against independent observations: GFS and BARRA-C2 on identical hours (continuous series)

Verdict rule as pre-registered: the paired MAE difference (GFS − BARRA-C2) with its day-block interval. For Mystic temperature and dew point the error SD is compared, because the sensor reads warm.

| Point | Variable | n (days) | GFS | BARRA-C2 | Difference [95 %] | Verdict |
|---|---|---|---|---|---|---|
| Mystic | 10 m wind (km/h) | 455 (19) | 4.2 | 5.1 | −0.9 [−1.6, −0.1] | **GFS closer** |
| Mystic | Gust (km/h) | 455 (19) | 7.1 | 11.3 | −4.3 [−7.0, −1.5] | **GFS closer** (definitions differ) |
| Mystic | 2 m temperature (error SD, K) | 455 (19) | 2.18 | 2.03 | +0.15 [−0.16, 0.51] | no detectable difference |
| Mystic | 2 m temperature, daytime (error SD) | | | | −0.52 [−0.89, −0.09] | GFS closer (daytime only) |
| Mystic | Dew point (error SD, K) | 455 (19) | 3.65 | 3.66 | −0.02 [−0.36, 0.35] | no detectable difference |
| Mystic | RH (%) | 455 (19) | 21.6 | 17.5 | +4.1 [2.2, 5.9] | BARRA closer (confounded by the warm sensor) |
| Falls Creek | 2 m temperature raw (K) | 38 (19) | 4.78 | 1.45 | +3.33 [2.74, 3.93] | BARRA closer |
| Falls Creek | 2 m temperature lapse-adjusted | 38 (19) | 1.68 | 1.10 | +0.59 [0.07, 1.08] | BARRA closer |
| Falls Creek | 10 m wind (km/h) | 36 (18) | 18.3 | 10.2 | +8.1 [5.8, 10.3] | BARRA closer |
| Mt Hotham | 2 m temperature raw | 34 (17) | 5.34 | 2.49 | +2.86 [2.30, 3.48] | BARRA closer |
| Mt Hotham | 2 m temperature lapse-adjusted | 34 (17) | 1.71 | 3.32 | −1.61 [−2.23, −0.90] | **GFS closer** (BARRA terrain 880 m below the station) |
| Mt Hotham | 10 m wind (km/h) | 38 (19) | 20.4 | 15.7 | +4.6 [2.3, 6.8] | BARRA closer |
| Mt Hotham | MSLP | — | — | — | — | **no observation** (version 1 row removed: it used Hotham Airport's pressure) |
| Hotham Airport | 2 m temperature | 38 (19) | 1.37 | 0.98 | +0.39 [−0.01, 0.82] | no detectable difference |
| Hotham Airport | 10 m wind (km/h) | 38 (19) | 7.6 | 4.5 | +3.1 [1.9, 4.3] | BARRA closer |
| Hotham Airport | MSLP (hPa) | 38 (19) | 1.43 | 1.53 | −0.11 [−0.45, 0.21] | no detectable difference |

Pattern over all **32** continuous-series verdicts (strata "all" and "daytime"): 12 BARRA-C2 closer, 5 GFS closer, 15 no difference.
- About 1 in 20 intervals exclude zero by chance, and there is no multiplicity correction, so the pattern is what counts.
- Verdicts for different variables at one station share a sensor and are not independent either.
- Full table: `results_corrected/t25_threeway.csv`.

### 3.4 GFS against observations: the 36-day series (unchanged)

Continuous-series values; winds in km/h.

| Point | Variable | n (days) | Bias [95 %] | MAE | RMSE |
|---|---|---|---|---|---|
| Wangaratta (153 m) | 2 m temperature | 445 (36) | −0.79 K [−1.12, −0.45] | 1.49 | 1.86 |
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

The Mt Hotham MSLP rows of `t25_gfs_vs_obs.csv` (version 1: bias +0.47 hPa, 38 h) are now "insufficient", with no observation. That row was not quoted in version 1.

- **Mountain stations:** raw GFS 2 m temperature is 3.5-4.0 K too warm because the GFS ground is 600-700 m too low. The free-atmosphere temperature at station height has no bias. Summit winds are 17-22 km/h too weak, a terrain-exposure effect.
- **Mystic temperature:** the −5.1 K "bias" is the known warm sensor and is not evidence about GFS.
- **Analysis against forecast (Amendment 2, unchanged):**
  - In 50 of 57 comparisons there is no detectable difference.
  - Step 0 is closer for MSLP at 4 stations (Wangaratta, Falls Creek, Hotham Airport, Omeo) and for Hotham Airport temperature.
  - Step 6 is closer once.
  - Mt Hotham MSLP was never in this comparison (DWO hours are not at the cycle hours).

### 3.5 By weather condition (unchanged)

Each regime has only 3-4 days, so regime strata are insufficient and are reported only as such. Season and daytime are usable. The GFS 850 hPa wind deficit at Mystic is largest at night.

### 3.6 Limitations (TODO 25)

1. BARRA-C2 ends 2026-07-31.
2. 19 or 36 days are not climatology.
3. BARRA boxes cover 4 of 7 points.
4. Station coordinates and heights are not re-verified.
5. The Mystic sensor reads warm.
6. Gust definitions differ.
7. This compares NOAA GFS 0.25°, not the Open-Meteo `gfs_seamless` product used operationally.
8. Leads are limited to 0-6 h.
9. **Version 2:** station attribution was checked for the DWO files only, whose headers state it. The half-hourly BOM feed gives one station per file, and Mt Hotham's half-hourly file has no pressure at all.

---

## 4. TODO 26 — forecast availability

Delays come from `model_runs/log.csv`: Open-Meteo `meta.json`, minute-truncated. **Every delay below is the time until the label changed (REPORTED).** Column "data-level" gives the version 2 grade where an archive file allows one.

### 4.1 Delays (worst value per run; hours after run start)

| Model | Runs | Median | p90 | Maximum (exact, label) | Censored above the current assumption (label) | Data-level support |
|---|---|---|---|---|---|---|
| GFS (`ncep_gfs025`) | 50 | 6.16 | 6.46 | **8.00** (12 UTC on 2026-12-01) | none beyond 8.00 | none: no file between 7 h and 8 h. The GFS surface label can lag the data. |
| ECMWF | 49 | 7.71 (00/12 UTC: 8.05/8.06) | 8.22 | **8.69** (label only) | above 8.75-8.77 h on 5 checks | **3 of the 5** (12-02 12 UTC, 12-04 12 UTC, 12-05 00 UTC; assumes minimum delay). 2 label only (12-02 00 UTC, 12-10 12 UTC). |
| ICON (`dwd_icon`) | 48 | 4.28 | 6.68 | 7.92 (label only; 14 runs above 5 h, all label only) | above 8.75 h on 4 checks; 12-13 00 UTC above 10.2 h | **above 10.2 h: yes** (data unchanged since 00:32 UTC; assumes minimum delay). The 4 above-8.75 h checks: 3 label only, 1 unknown (12-02, stale label). |

NOAA S3 publication of the GFS reference files was 3.49-5.80 h after run start (median 3.55-3.60 h). This is provider-reported, independent of Open-Meteo, and is not Altura's receipt.

### 4.2 Stale and missing runs

- **Missing:** about a third of runs were never seen in the labels (GFS 24 of 74, ECMWF 25 of 74, ICON 25 of 73). This is a statement about labels: "not observed", not proof of absence. Whether their data were received is UNKNOWN.
- **Stale checks:** each is a claim that a newer run was not yet served. Of 28:
  - 6 have data-level support (ECMWF 3, ICON 3);
  - 13 rest on the label only;
  - 9 are unknown because the data changed under the unchanged label (ICON 6, the 2026-11-30 to 12-02 episode; GFS 3, surface fields).
  - The long ICON "stale run" episode was stale metadata: the data changed while the label did not (5.1).

### 4.3 Job timing (archive receipt; unchanged)

- Commit time minus `fetched_utc`: median 0.02 min, maximum 5.0 min.
- Two files are contradictory (commit before fetch: `2026-11-25T0153Z`, `0603Z`) and are treated as unknown.
- Fetch times are irregular: only about 28 of 105 are within minutes of 08:45 or 20:45 UTC.

### 4.4 The proposed release schedule (evaluated, not implemented; corrected grades)

Releases at 06:00, 09:00, 18:00 and 21:00 Melbourne time on 18 local days (AEDT), with a uniform 9 h rule. The table shows, for each release and model, the evidence for the run the 9 h rule would claim.

| Release | Model | Available: file with that label received | Available: label only (log, or inferred from a newer label) | Not available: data-level | Not available: unknown (label contradicted by data) | Unknown (no evidence either way) | Newer run reported than the 9 h rule claims |
|---|---|---|---|---|---|---|---|
| 06:00 | GFS | 8 | 1 | 0 | 0 | 9 | 15 (label only on 14) |
| 06:00 | ECMWF | 9 | 1 | 0 | 0 | 8 | 0 |
| 06:00 | ICON | 6 | 8 | 0 | **1** | 3 | 14 |
| 09:00 | GFS | 14 | 2 | 0 | 0 | 2 | 0 |
| 09:00 | ECMWF | 10 | 2 | 0 | 0 | 6 | 0 |
| 09:00 | ICON | 15 | 0 | 0 | **1** | 2 | 9 |
| 18:00 | GFS | 10 | 1 | 0 | 0 | 7 | 14 (label only on 13) |
| 18:00 | ECMWF | 11 | 2 | 0 | 0 | 5 | 0 |
| 18:00 | ICON | 14 | 0 | 0 | **2** | 2 | 8 |
| 21:00 | GFS | 13 | 1 | 0 | 0 | 4 | 0 |
| 21:00 | ECMWF | 11 | 1 | 0 | 0 | 6 | 0 |
| 21:00 | ICON | 9 | 0 | **1** (12-13) | **1** | 7 | 2 |

How often the refresh brought a newer **labelled** run (REPORTED):
- 06:00→09:00: ECMWF 12 of 18, ICON 10, GFS 1.
- 18:00→21:00: ECMWF 12, ICON 3, GFS 0.

Reading:
- The 9 h rule never claimed a GFS or ECMWF run that the evidence shows was unavailable.
- **For ICON, 1 release-day has data-level support for a leak** (2026-12-13 21:00, under the minimum-delay assumption). The other 5 version 1 "leaks" are **unknown**: they fall in the episode where the ICON label survived data changes.
- The "one GFS cycle too conservative at 06:00 and 18:00" finding rests on **provider-reported labels**. A file with the newer label was received on only 1 day at each release.
- The refreshes mainly bring a newer ECMWF label.

### 4.5 Limitations (TODO 26)

- 18 days, one season, one client, and minute-truncated labels.
- Twice-daily checks censor most delays and hide a third of runs.
- There are no timestamps for April to November 2026.
- `meta.json` describes `ncep_gfs025`, `ecmwf_ifs025` and `dwd_icon`, not the seamless products requested.
- **Version 2:**
  - Every delay is a label time.
  - Data-level grades need an archive file soon after the event, and the archive is irregular.
  - The "assumes minimum delay" grade uses the smallest reported delay. Because labels can lag the data, the true minimum may be shorter, so a grade that depends on it could be wrong.
  - Confirmed availability is not established for any run.

---

## 5. TODO 39 — provider metadata

### 5.1 Do run labels identify the data? (VERIFIED; `t39_label_pairs.csv`; cross-checked in version 2 by `c2_label_data_relation.csv`, with the same counts)

| Model | Pairs with the same label | … of which any value changed | Pairs with a new label: median share changed (minimum) |
|---|---|---|---|
| ECMWF | 39 | **0** | 73 % (62 %) |
| GFS (`gfs_seamless`) | 39 | **4 (surface only, 40-44 % of surface values; pressure levels unchanged)** | 77 % (53 %) |
| ICON | 41 | **5 (surface 43-67 %, pressure levels 67-95 %)** | 80 % (56 %) |

- **GFS:** in 2 of the 4 same-label changes the later surface values already matched the next labelled run (76 %). In the other 2 they did not.
  - INFERRED: `gfs_seamless` surface fields come from the 0.11°/0.13° grid. That grid is served independently of the `ncep_gfs025` label, sometimes ahead of it.
- **ICON:** all 5 same-label changes fall in the 2026-11-30 12 UTC "stale" episode.
  - The delay report's statement that the dashboard scored a 1.5-2-day-old ICON run rested on the label, and is not supported by the data.
  - Which run supplied the data is UNKNOWN.
- **ECMWF:** label and data never disagreed.
  - This is consistency, not independent identity: no ECMWF reference data exist.

### 5.2 GFS identity test against the NOAA reference (Amendment 3; per-file result added in version 2)

- **Exact reproduction is not possible.** No interpolation reproduced Open-Meteo's values within rounding for more than 39 % of hours. Residuals against the labelled run are small (temperature 0.09-0.12 K, height 0.6 m, wind 2.2-4.1 km/h).
- **Closest-candidate test, pooled (unchanged):**
  - At the label run's start: 327 decisive hours closer to the label run, 24 closer to the previous run.
  - At step 6: 354 closer to the label run, 55 closer to the next run. All 55 came at times when the next run could not yet exist, which gives the method's false-attribution rate (about 14 %).
  - Where the next run could have been served, 7 of 7 decisive hours favoured the label run.
  - No pooled evidence that GFS pressure-level data came from another run.
- **Per file (version 2; identity requires every decisive hour to favour the label run):**
  - consistent in 24 files;
  - not established in 30 files: 16 only through impossible attributions, and 14 with 1-4 decisive hours closer to a run that could have been served, mostly the previous run at the label run's start hour;
  - no decisive hour in 9 files;
  - outside the reference period in 42 files.
  - A label therefore identifies GFS pressure-level data only for the files where this test is decisive and consistent.

### 5.3 Timestamp and identity classes

| Item | Where | Class |
|---|---|---|
| Issue (run) time | `model_runs` `run_init_utc` from `meta.json`; archive `model_runs` | **Reported** (never confirmed; Stage 1 `confirmed_issue_time_utc` is always null by design) |
| Provider availability | `available_utc` (minute-truncated) | **Reported**: the time the label changed, not necessarily the time the data changed |
| NOAA publication | S3 `last_modified` (GFS reference only) | **Reported** |
| Request start | archive `fetched_utc` | **Confirmed lower bound** on receipt |
| Receipt | historical archive: bounded by `fetched_utc` and commit time + 1 s; Stage 1-3 raw archives: `response_complete_utc` | Historical: **bounded**. Stage archives: **confirmed** |
| **Run identity (version 2)** | the data themselves | Independently established only: (a) for GFS pressure levels, per file, by the reference test (24 files); (b) as an **exclusion** ("this file cannot hold run X") when the data are unchanged since a file fetched before run X could exist. Otherwise the label is the only evidence. |
| Metadata check time | `matching_log_row_utc` | Not a confirmed retrieval time |

### 5.4 Stage 1 metadata edge cases (as the code stands; unchanged)

- **Fixed (Stage 4):** two empty strings no longer count as a match.
- **Still open:**
  - no staleness limit on `latest.json`;
  - exception attempts keep only the error type;
  - the inclusive `end_hour` and the `GMT` label are undocumented;
  - the confirmed issue time is always null.
- **New:**
  - the `ncep_gfs025` label does not describe `gfs_seamless` surface fields;
  - the `dwd_icon` label can stay fixed while ICON data change.
  - Neither case can be detected from the metadata alone. Both can be detected from the data (the version 2 label test).

### 5.5 Limitations (TODO 39)

- There is no reference data for ECMWF, ICON or the GFS surface grid.
- The identity test is limited by Open-Meteo's unknown interpolation.
- Values are rounded to 0.1.
- The recent reference covers only 2026-11-22 to 12-08.

---

## 6. TODO 38 — receipt-based time gating

### 6.1 Consumers and affected benchmarks (unchanged)

| Consumer | Data | Gate today | Receipt evidence possible? |
|---|---|---|---|
| `creo_walkforward.py` Part A | Single Runs API | `issue` (run + `PUBLISH_DELAY_H`), enforced | No (downloaded after the fact) |
| `creo_walkforward.py` Part B | Previous Runs / Historical | `prev` / ungated | No |
| `rules_build.py` `forecast`, `--rules`, `--windows` | Single Runs leads 1-2 | `issue`, enforced | No |
| TODO 17 direction check | Single Runs | `issue`, enforced | No |
| `time_gate_report.py` | all | report only | — |
| `sourcetables` `src_forecast_archive` + kind `received` | archive and Stage 1-3 raw archives | not used by any script | Yes (Stage archives exact; historical files bounded) |
| `weighting_review.py`, `update_corrections.py`, `calibrate_valley_wind.py` | `forecast_archive/` | ungated | possible |
| scoreboard, `creo_test`, `creo_train`, `forecast_error` | Historical Forecast API | `none` | No |
| Daily job and dashboard | live | no gate | — |

The affected historical benchmarks are every saved result that claims day-ahead skill on Single Runs inputs. They rest on GFS 7 h, ECMWF 8.5 h and ICON 5 h at the 08:45 UTC cut-off. Receipt gating cannot re-base them.

### 6.2 Isolated test of a receipt-bounds rule (coverage-corrected)

Rule:
- lower bound = `fetched_utc`; upper bound = commit time + 1 s;
- pass if the upper bound ≤ cut-off, block if the lower bound > cut-off, otherwise can't tell.

It is applied only to file-model-day rows where the file is a forecast for that day (0.3).

| Cut-off | Issue passes, receipt passes | Issue passes, **receipt blocks** | Issue blocks, receipt passes | Receipt can't tell | Rows rejected (no window / fetched after it began) |
|---|---|---|---|---|---|
| 08:45 UTC on D−1 (lead 1) | 1,383 | 69 | 0 | 36 | 4,314 / 129 |
| 08:45 UTC on D−2 (lead 2) | 1,120 | 71 | 0 | 36 | 4,314 / 129 |
| 18:00 local on D−1 | 1,377 | 52 | 0 | 36 | 4,314 / 129 |
| 21:00 local on D−1 | 1,433 | 19 | 1 | 36 | 4,314 / 129 |
| 06:00 local on D | 1,485 | 40 | 0 | 36 | 4,314 / 129 |

- **Strict mode** (only confirmed availability passes): nothing passes (8,304 can't tell, 981 blocked). This is correct, because the commit time is only an upper bound.
- **The 251 "issue passes, receipt blocks" pairs** (post-hoc evidence classes, Amendment 4):
  - 70 are runs whose label was in an earlier file Altura had received before the cut-off;
  - 176 are runs the provider **reported** available by the cut-off, but which Altura did not fetch before it;
  - 5 have no evidence.
  - By C2, "label in an earlier file" is receipt of a *labelled* file; identity is as in 5.2.
  - The file-level comparison mostly measures the irregular fetch times.
- **Effect on inputs:**
  - Taking the newest issue-admissible eligible file, a benchmark would use a file fetched after the cut-off on **166 of 300** model-days. 3 model-days have no eligible file under either gate.
  - On **121 of 173** model-days where the two gates choose different files, the flying-window values differ: 54 % of values, compared by valid hour in Receta's 11:00-16:00 window.
  - By cut-off: lead 1 33 of 45 (55 %); lead 2 33 of 45 (57 %); 18:00 27 of 34 (61 %); 21:00 3 of 19 (14 %); 06:00 25 of 30 (64 %).
  - Most of this is archive gaps, not provider lateness.

### 6.3 Leakage of the assumed-delay gate (run-centric; post-hoc, Amendment 4; re-graded in version 2)

For each flying day, cut-off and model, the newest cycle the `issue` kind treats as known is graded by the evidence at the cut-off (period 2026-11-25 to 2026-12-13; `results_corrected/c2_t38_run_centric_regraded_summary.csv`).

| Cut-off | Model (gate run) | Available: file with that label received | Available: label only (log) | **Not served: data-level** (assumes minimum delay) | Not served: label only | Not served: unknown (label contradicted by data) | No evidence |
|---|---|---|---|---|---|---|---|
| 08:45 UTC on D−1 | ECMWF (00 UTC at 8.5 h) | 0 | 12 | **1** (12-05) | 1 (12-02) | 0 | 4 |
| 08:45 UTC on D−1 | ICON (00 UTC at 5 h) | 2 | 7 | **1** (12-13) | 2 (11-27, 12-09) | 2 (12-01, 12-02) | 4 |
| 08:45 UTC on D−1 | GFS (00 UTC at 7 h) | 3 | 11 | 0 | 0 | 0 | 4 |
| 21:00 local on D−1 | ECMWF | 11 | 1 | 0 | 2 | 0 | 4 |
| 21:00 local on D−1 | ICON | 9 | 0 | **1** (12-13) | 3 | 1 | 4 |
| 18:00 local on D−1 | ICON | 1 | 7 | 0 | 2 | 0 | 8 |

Lead 2 matches lead 1. No case reaches "data-level, certain". No "available" claim was contradicted by data.

Verified leak cases at the operational 08:45 UTC cut-off:
- **ECMWF 00 UTC on 2026-12-05:** the data at 08:46 were unchanged since 02:41 UTC, before the run could have been produced (assumes minimum delay).
- **ICON 00 UTC on 2026-12-13:** unchanged since 00:32 UTC (assumes minimum delay).
- ECMWF on 12-02 and ICON on 11-27 and 12-09 are supported **by the labels only**. For ECMWF this carries more weight than for ICON, because ECMWF labels never disagreed with the data.
- ICON on 12-01 and 12-02 is **unknown**.

INFERRED extrapolation, as in version 1, assuming April-November behaved like December: ECMWF 00 UTC was not yet served at 08:45 UTC on about 1-2 of 14 model-days. Only 1 of 14 has data-level support. There are no timestamps for that period.

### 6.4 Tests (`logs/tests.log`, `logs/tests_corrections.log`)

- `tools/test_receipt_gate.py`: 13 pass (unchanged).
- **`tools/test_corrections.py`: 27 pass.** They cover:
  - **C1:** header attribution, the reproduced duplicate, keep-once, drop-on-conflict, and that only the 38 values changed.
  - **C2:** each grade, unlabelled files between labelled ones, files before T never supporting "not available", and the re-graded archive claims.
  - **C3:** every coverage rule, Receta's window, all selections eligible, and every pair compared by valid hour.
- `tools/check_defect_detection.py`: all five corrected-output checks **fail on the original outputs**, so the tests detect the reviewed defects.
- `tools/fix_forecast_coverage.py` reproduces the original `t38_*` outputs byte for byte in original mode.
- `tests/test_timegate.py` (12) and `tests/test_timeprov.py` (31) pass.
- `tests/test_receta.py`: 19 of 20 pass. The 1 failure is the known `test_publish_delays_cover_the_run_log` (TODO 26).

### 6.5 Limitations (TODO 38)

- Receipt bounds rely on Git commit times; 2 files are contradictory.
- 18 days with twice-daily checks.
- Single Runs benchmarks can never get receipt evidence.
- Data-level grades depend on an archive file soon after the cut-off and on the minimum-delay assumption.
- Availability by a cut-off is not a confirmed lead time anywhere in this report.

---

## 7. Recommendations (for decision; none implemented)

1. **TODO 26/38: correct the assumed delays before any number claims day-ahead skill.**
   - The evidence: the provider-reported labels contradict all three current values. Data-level support, under the minimum-delay assumption, exists for ECMWF above 8.75 h (3 checks) and ICON above 10.2 h (1 check). GFS 8.00 h is label only.
   - Conservative values consistent with that evidence: ECMWF ≥ 9 h, ICON ≥ 10.5 h or "ICON 00 UTC excluded at 08:45", GFS 8.5 h.
   - Removing the ECMWF 00 UTC run from every lead-1 day-ahead test is a material re-basing and needs Fabian's decision. The alternative is labelling: "estimated availability; ECMWF 00 UTC availability at 08:45 UTC not assured (1-2 of 14 days late in Dec 2026, 1 with data-level support)".
2. **Re-run the Single Runs benchmarks under the conservative per-model delay.** Label the reproductions separately from the originals, which are kept (TODO 27 rule).
3. **For data collected from now on, use receipt-based gating** (`received` kind on Stage 1-3 archives).
   - For the historical `forecast_archive/`, decide whether commit time + 1 s may serve as an "estimated, not-after" bound in benchmark mode. Exclude the 2 contradictory files.
   - **Any archive-based benchmark must first check that each file covers the flying day's Receta window and was fetched before it began (C3).**
4. **Release schedule (TODO 26):**
   - The uniform 9 h rule shows no GFS or ECMWF leak. For ICON there is 1 leak with data-level support and 5 unknown.
   - Its GFS conservatism rests on reported labels.
   - A per-model rule (GFS 8.5 h, ECMWF 9 h, ICON gated on observed availability) fits the evidence better.
   - Evening headline: at 18:00 the newest ECMWF label is usually the previous day's 18 UTC run (median age 13 h). At 21:00 it is usually that day's 00 UTC run (median age 10 h; newer on 12 of 18 days). The choice is Fabian's.
5. **TODO 39:**
   - **Never use a reported label alone as evidence of run identity or availability.**
   - Record a data fingerprint per model with each collection, so that a same-label data change, which marks a stale label, and an unchanged-since-before-run-start exclusion can be detected automatically. This uses the method of `tools/fix_label_evidence.py`.
   - Record the GFS 0.11°/0.13° metadata beside `ncep_gfs025` if Open-Meteo provides it. This needs a documentation check, and no request was made.
   - Add a staleness limit to `latest.json` use in Stage 1.
   - Confirmed issue times still need a run-specific source (TODO 25 Stage 6).
6. **TODO 25:**
   - Use GFS 0.25° only for free-atmosphere and synoptic variables.
   - BARRA-C2 is the better near-surface analysis at the mountain stations, but not truth.
   - **Attribute every observation to its measuring station before comparing** (C1).
   - More matched days are needed for regime or season rankings. The useful extra BARRA-C2 points (Wangaratta, Omeo) need a download approval.
7. **Monitoring:** twice-daily `meta.json` checks miss a third of runs. More frequent checks are a workflow change needing approval.

## 8. Proposed implementation steps (each needs separate approval)

1. Decision record: the replacement delays or labelling (recommendation 1), with this report as evidence.
2. Receta: update `PUBLISH_DELAY_H` and `test_receta`'s rule (include censored observations). Re-run the gated benchmarks; write labelled reproductions beside the originals.
3. `timegate`: a "bounded receipt" kind for the historical archive (benchmark mode only), or confirm `received` as the only receipt kind. Add a coverage check (Receta window, fetched before it began) to any archive selection. Move `tools/test_receipt_gate.py` and the relevant parts of `tools/test_corrections.py` into `tests/`.
4. Stage 1 collector and coverage monitor: per-model data fingerprints, a same-label-change flag, GFS surface-grid metadata, and a `latest.json` staleness flag.
5. Release schedule: decide the per-model rule and the headline release, then implement it with the gate (TODO 26).
6. Source research (TODO 25): approval for extra BARRA-C2 points and a run-specific source (Stage 6). Station attribution taken from source headers in any observation importer that combines BOM products.

## 9. Protection check and reproducibility

See `provenance/corrections_protection_check.txt`. It compares the SHA-256 of the 209 tracked code, settings, test, design and `*.md` files and the working-tree status before and after the corrections, plus the ERA5 collector diff checksum, `era5.service`, HEAD, and the original Batch C manifest (`MANIFEST.sha256`; every original output still matches, except `PROTOCOL.md`, which gained Amendment 5).

Reproduce from the project root with `.venv` active: first the version 1 steps, then the corrections.

```
python evaluations/m4_batch_c/tools/extract_gfs.py          # version 1 (checkpointed)
python evaluations/m4_batch_c/tools/extract_barra.py
python evaluations/m4_batch_c/tools/extract_obs.py
python evaluations/m4_batch_c/tools/compare.py
python evaluations/m4_batch_c/tools/availability.py
python evaluations/m4_batch_c/tools/label_identity.py
python evaluations/m4_batch_c/tools/label_identity_b.py
python evaluations/m4_batch_c/tools/receipt_gate.py
python evaluations/m4_batch_c/tools/fix_station_pressure.py  # version 2 corrections, in this order
python evaluations/m4_batch_c/tools/fix_forecast_coverage.py
python evaluations/m4_batch_c/tools/fix_label_evidence.py
python -m unittest evaluations/m4_batch_c/tools/test_receipt_gate.py evaluations/m4_batch_c/tools/test_corrections.py
python evaluations/m4_batch_c/tools/check_defect_detection.py
```

The compact review package `independent_review_m4_batch_c_v2.zip` holds version 2's report, protocol, all tools, corrected results, logs and provenance. The unchanged inputs, extracts and version 1 results are in the version 1 package (`independent_review_m4_batch_c.zip`, SHA-256 914d3c11…e94a, kept). To re-run, unpack version 1 and then version 2 over it.

## 10. Proposed documentation text (not applied; tracked documents were not edited)

- **DECISIONS (proposed entry):** "2026-12-14 — M4 Batch C research run, corrected after independent review (evaluation only; `evaluations/m4_batch_c/REPORT_v2.md`). The provider-reported labels contradict the assumed publication delays for all three models (GFS 8.00 h, ECMWF above 8.75 h, ICON above 10.2 h). Data-level support, under a minimum-delay assumption, exists for ECMWF above 8.75 h and ICON above 10.2 h. At the 08:45 UTC cut-off the gate passed a run that was not being served on 1 ECMWF and 1 ICON day with data-level support, and 1 ECMWF and 2 ICON days on labels only. Single Runs benchmarks cannot be receipt-gated. A run label is never independent evidence of identity: it is consistent with the data for ECMWF, confirmed per file for GFS pressure levels in 24 files, and unreliable for GFS surface and ICON. GFS 0.25° agrees with BARRA-C2 aloft but not near the surface; BARRA-C2 is closer at the mountain stations (12 of 32 verdicts). No decision taken; recommendations in REPORT_v2 §7 await Fabian."
- **TODO 26 (evidence line):** "Batch C v2: assumed delays contradicted by labels; data-level support for ECMWF above 8.75 h (3 checks) and ICON above 10.2 h (1); the 9 h rule has 1 ICON leak with data-level support and 5 unknown; GFS conservatism rests on labels."
- **TODO 38 (evidence line):** "Receipt gating applies to forward data only; archive selections must check flying-window coverage; Single Runs benchmarks need conservative delays (REPORT_v2 §6-7)."
- **TODO 39 (evidence line):** "Labels are never identity evidence alone: ECMWF consistent, GFS pressure levels confirmed per file in 24 files, GFS surface and ICON unreliable; detect stale labels from data fingerprints (REPORT_v2 §5)."
- **design/data_foundation.md A5:** add the two new metadata limitations and the data-fingerprint detection (5.4).
