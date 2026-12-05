# Monthly rule refit: design (TODO 15)

**Status (2026-12-02): Build part 1 complete (`1bf5ac9`); part 2 and remaining parts ON HOLD pending alternative forecast-source research (TODO 25) and availability/validation review (TODO 26).** The remaining design is not approved for implementation. The monthly fitter, candidate switching and rollback are not built. Original design and unresolved questions below are preserved.
**Supersession notice (updated 2026-12-05):** `design/acro_rules.md` is the finalised, approved first official acro baseline design (TODO 29 complete; not implemented or validated). Former v3.2 build part 2 is superseded. XC refits must not automatically alter acro thresholds. Proposed fixed window 11:00–17:00 for both, no arbitrary acro shortening; XC window test separate (TODO 30). Acro implementation/regression testing needs separate approval (TODO 31); old acro archived for reproducibility, not a publication comparison prerequisite. Summer validation (32), shear deferred (33). Future XC seasonal-window coupling to acro unresolved. Historical decisions preserved in DECISIONS.md and section 11. All other holds and protections unchanged.

First written 2026-12-01 from Fabian's decisions of 2026-12-01 (section 0). Updated the same day with his answers to every conflict and open question (section 11, "Resolved"). Where an answer does not fit how the code works today, it is listed under "Still open" (section 12) and not resolved here.

Words used in this document:
- **Rule number**: one number in `sites/bright/rules.yaml`, for example `xc.launch_wind.limit_kmh: 20`.
- **Candidate**: a proposed change (new rule numbers, a new set of flying windows, or both) that is scored every day beside the live rules but never shown on the dashboard.
- **Refit**: working out new values for rule numbers from past flights and weather.
- **Rank correlation**: how well the XC % puts days in the same order as the best flight distance of each day (1 = perfect order, 0 = no relation). It is the score every rule test in this project uses (Spearman).
- **95% range**: the spread of the difference between two rule sets when the test days are resampled 2000 times, whole ISO weeks at a time (days in the same week share weather, so they are not independent). This is what `rules_build.py` does (`compare_pair`, which calls `creo.cluster_bootstrap_diff`).
- **Lead 1**: a forecast made the day before the flying day.
- **Station**: the Mystic launch weather station (FreeFlightWx).
- **ERA5**: the global reanalysis from Copernicus (~25 km, published about a week late). Used here for conditions aloft.
- **BARRA-C2**: the Bureau of Meteorology's 4.4 km reanalysis (published about 4 months late). **No longer used by the refit** (answer 6); it stays for the Pattern hunter, the weighting review and the reference score.

---

## 0. Decisions this design is built around (Fabian, 2026-12-01)

First round (still holding, except where section 11 replaces them):
1. Base rules: v3.1_pilot_rules (live). Every rule change from now on is a new version that goes live only through the switch gate below; Fabian may override, recorded in DECISIONS.md.
2. Safety limits (rain, CAPE, strong southerly aloft) are never changed by the refit. The XC launch-direction bands are hand-set.
3. Live refit: starts from the current live rules and adjusts their numbers from flights against actual weather. *(Weather source replaced by answer 6: station + ERA5, all years.)*
4. *(Shadow refit: parked, answer 2.)*
5. No fixed limit on how far a number may move. The report flags any number moving more than about 20%. *(Year check replaced by year weighting, answer 9.)*
6. Flying window: the monthly job recomputes each season's data window and proposes a window change. Live stays fixed 11:00-16:00 until a window candidate passes.
7. Testing is a forward test on new days in `predictions/rules_side_by_side.csv`, with the decision rule in section 5. *(Length replaced by answer 10: 1 month, minimum days.)*
8. One command on the laptop. *(Steps now: flights check, ERA5 update, source tables, window check, refit, judging, switching, report. No Single Runs, no BARRA-C2.)*

The second round of answers is in section 11 and is applied throughout.

---

## 1. The monthly job, step by step

One command, run on the laptop early each month (after the GitHub reminder issue, section 2), from the project root with `.venv` active:

```
python scripts/monthly_refit.py bright
```

It works in a folder for the month, `data/refit/<YYYY-MM>/` (local, git-ignored), with a step log (`steps.json`: each step's start, end, result). Running it again in the same month **resumes**: finished steps are skipped and no second candidate is made for that month.

Before step 1 it runs `git pull --rebase` (it needs the newest `predictions/rules_side_by_side.csv`). If the pull fails, the job stops: nothing has been done yet.

### Step 1. Check last month's flights are imported
- The job lists which months still need flights: last month, plus any month the flight data lists as incomplete.
- Fabian saves the XContest pages **by hand** into `xcontest_pages/` (XContest stays manual: its robots.txt disallows flight search and archive pages and URLs with query strings for all scripts), runs `python scripts/import_xcontest.py --summary` (and `import_igc.py igc_files` for new tracks).
- The job checks: does last month have saved flights, and is it complete (within 2 flights of XContest's total, `xcontest.MONTH_TOLERANCE`)? If yes it continues. If not, it waits at a prompt and checks again after Enter.
- Fabian can type `skip`: the refit then uses the flights already there, and judging waits for any candidate whose test month is not complete.

### Step 2. Update ERA5 with the new months
- **What**: a new, separate monthly ERA5 updater (build part 9). It downloads the months after the newest saved one, up to about a week ago. **It never touches `scripts/fetch_era5.py` or `era5.service`.**
- **Output**: new month files beside the history download (format in build part 9).
- **If CDS is down or slow**: the step is marked "failed"; the refit uses ERA5 up to the last saved month and the report says so.

### Step 3. Rebuild the source tables
- **What**: `python scripts/build_source_tables.py` (exists, incremental, ~2 min).
- **If it fails**: **the job stops here.** Every later step reads these tables, and the readers refuse stale tables (`StaleSourceError`). The report (step 8) is still written, listing the failure.

### Step 4. Window check
- Recompute each season's start time from take-off times (section 3.3) and compare with the live window. Output `data/refit/<YYYY-MM>/window.json`; a new window set only if it differs from the live window.

### Step 5. Refit
- Refit the allowed rule numbers (section 3.1, method 3.2) on station + ERA5 days. Output: at most one new set of rule numbers.
- **Skipped** while a test round is running (section 4: one round at a time; the next is made only after the verdict, from the newest data).

### Step 6. Make and log the new test round
- From step 4 and 5, make up to three copies (section 4.1): **A** new rule numbers + live window, **B** live rule numbers + new window, **C** both.
- **Check each copy**: it must load (`rules_config.validate`), and every number the refit may not touch must be identical to the live file (section 3.1). A copy that fails is thrown away and the report says why.
- Write the files to `sites/bright/candidates/`, record them in the register (4.2), add them to `logged_rule_sets` in `sites/bright.yaml`, commit and push (paths named one by one, never `git add -A`). From the next daily run on, the GitHub job scores them every day.
- **If the push fails**: the job stops before claiming anything is logged. A candidate's test start is read from the log itself (the first daily row carrying its tag), so a late push only delays its start.

### Step 7. Judge and switch
- Judge the running round once it has enough days (section 5.3). Also judge the previous live set if it is in the log (4.5).
- A pass **switches automatically, no yes needed** (section 4.4). A fail retires the round. Every switch opens a GitHub issue.

### Step 8. One-page report
`data/refit/<YYYY-MM>/report.md` (local), also printed in the terminal. Layout in section 7. Written even when earlier steps failed: it lists them first.

---

## 2. How the reminder reaches Fabian

**The daily job's morning run on the 1st of each month opens one GitHub issue**: "Monthly refit: save last month's XContest pages, then run `python scripts/monthly_refit.py bright`". It closes the previous month's issue if still open. The job already has `issues: write` and opens issues this way (`weighting_review.py`). The monthly job's own flights check (step 1) makes sure it never runs on a month whose flights are missing.

---

## 3. What the refit may change, and how it fits

### 3.1 Which rule numbers may move

The refit may change **only these XC numbers**:

| Rule number | Live value | Step (rounding) | Acro |
|---|---|---|---|
| `xc.launch_wind.limit_kmh` / `zero_at_kmh` | 20 / 32 km/h | 1 km/h | independent; live 15 / 25, proposed 20 / 32 |
| `xc.wind_850.limit_kmh` / `zero_at_kmh` | 25 / 45 km/h | 1 km/h | independent; live 20 / 38, proposed 25 / 45 |
| `xc.thermals.min_ms` / `zero_at_ms` | 1.5 / 0.5 m/s | 0.1 m/s | independent; proposed 1.5 / 0.5 |
| `xc.ceiling.min_asl_m` / `zero_at_asl_m` | 2000 / 1300 m ASL | 50 m | - |

The steps are the pilot-friendly steps `rules_build.py` uses (`SPECS`). Acro thresholds are independently hand-set; XC refits never automatically change them (2026-12-03 approval). Matching starting values do not imply a shared fitted setting.

**Never changed** (the check in step 6 compares them with the live file and rejects any copy where one differs):
- Safety limits: `shared.rain.*`, `shared.cape.*`, `direction.unflyable_arc_deg`, `direction.unflyable_min_850_kmh`.
- All of `direction` (XC direction bands, launch arc, `calm_below_kmh`, the southerly valley-wind allowance).
- The cloud base rule (`xc.cloud_base`, 10% per 100 m): hand-set.
- All acro rule thresholds and settings, including those initially matching XC. Preserve the existing safety and shared-setting protections.
- The shared estimate and smoothing settings (`estimates`, `smoothing`), and `fronts`, `ratings`.
- **The list of rules stays the same.** The refit adjusts numbers; it never adds or removes a rule.

Fabian may change this list later as a recorded decision (DECISIONS.md).

### 3.2 Refit method (actual weather)

**Days used.** Every labelled day in a complete month, all years with flights and weather: free days (flown or not) and flown weekdays; comp days, tandems, unknown months and incomplete months **left out** (Receta's `day_labels`, as `rules_build.label_days` does). Truth = best flight distance that day (0 km for a free day nobody flew).

**Inputs per day.** Launch conditions (10 m wind speed, direction) from the **station**: the historic copy (`src_obs_ffwx_raw`) and the daily file `observations/ffwx_1234.csv` (build part 3). Conditions aloft from **ERA5** at Mystic. Each day is scored with the **real** `score_day` and the copy's numbers, so the refit scores days exactly as the dashboard would. (What ERA5 can and cannot supply today: Still open S1.)

**Fitting method: one rule at a time, on a grid, judged by year-weighted rank correlation.**
1. Take one rule (for example launch wind, its limit and zero_at together). Try every pair of values on its step grid between the 1st and 99th percentile of that input over the days used (outside that range a value changes no day's score; this is not a limit on movement). Keep `zero_at` on the bad side of `limit`, as `rules_config.validate` demands.
2. **Recent years count more** (answer 9): each day is weighted by its year, each year back counting 80% as much as the year after it (2026 1.0, 2025 0.8, 2024 0.64, ...). The 0.8 is a setting Fabian can change (`refit.year_weight` in `sites/bright.yaml`, build part 6). The best pair is the one with the highest weighted rank correlation.
3. Go through the rules in a fixed order (launch wind, 850 hPa wind, thermals, ceiling), then once more (a change to one can change the best value of another). Stop after the second pass.
4. Any number that moved more than 20% from its live value is flagged in the report.

**First, before anything switches** (build part 5): run this refit once on ERA5 and once on BARRA-C2 over their overlap (2022 to July 2026), with the same station data, and compare the rule numbers. The report says how far apart they are; Fabian reads it before the monthly job goes on.

**Reused from `rules_build.py`**: `label_days`, `sp`, `week_of`, `compare_pair`, the station-hours build in `make_days`, `new_run_dir`, `sha256_of`. Speed: each day's other rule factors are computed once; only the rule being tried is recomputed, and the day's score is the smallest factor (the weakest-link rule).

### 3.3 Window check

For each season (summer Dec-Feb, autumn Mar-May, winter Jun-Aug, spring Sep-Nov; `receta.SEASON_OF_MONTH`), using flights of 20 km or more (XContest + IGC; tandems, comp days, unknown and incomplete months out):
- **Start time from take-off times** (answer 8): the start is the latest whole hour before which no more than 7.5% of the season's take-offs happen.
- **End time stays as the pilot wrote it** (`flying_window_seasonal` in `sites/bright.yaml`) until enough landing times exist (IGC only today: 2 pilots, 13 flights of 20 km+).
- Minimum: 30 take-offs of 20 km+ flights in the season; a season below that keeps its live start.
- A new XC window set is made when the result differs from the live window in at least one season. The earlier automatic one-hour shortening of acro is superseded. Proposed fixed 11:00–17:00 for both requires validation (TODO 29–30); how future XC seasonal changes affect acro is not settled and must be resolved before window-refit implementation.

### 3.4 Shadow refit: parked

The shadow refit (the same refit on time-gated day-ahead forecasts) is **parked**: not in the monthly job, not in the build plan. It can be added later; forecasts are saved daily (`forecast_archive/`), so it can then learn from everything collected. While it is parked the monthly Single Runs fetch is not needed and is not in the job; `scripts/fetch_single_runs.py` stays as it is.

---

## 4. Candidates: test rounds, storage, log, switching, retiring

### 4.1 One test round at a time
- **One rules candidate at a time** (answer 10). A refit and a window check made in the same month form one **test round** of up to three copies (answer 11), all starting the same day:
  - **A** = new rule numbers, live window (`cand_A_YYYY-MM`)
  - **B** = live rule numbers, new window (`cand_B_YYYY-MM`)
  - **C** = both together (`cand_C_YYYY-MM`)
  If only the rules changed there is only A; if only the window changed, only B.
- Each copy is compared with the live set **on the same days**. Whichever passes most clearly goes live (Still open S4 on "most clearly"). C going live means both changes go live together, tested as a pair. This replaces "one switch per month".
- **The next round is made only after the verdict**, from the newest data.
- When rules go live, `rules.yaml` gets the next version tag `vN_refit_YYYY-MM` (the next free N is 6, since v4 and v5 exist), numbers unchanged from the copy. The mapping (candidate tag -> version tag) goes into SPEC.md's tag table.

### 4.2 Where they are stored
- **Committed** (the GitHub job must read them): `sites/bright/candidates/<tag>.yaml` (a full rules file; its `version:` line is the tag; B and C carry their four seasonal windows) and `sites/bright/candidates/register.yaml`.
- **The register is the record** (answer 7). One entry per candidate: tag, kind (A / B / C / previous live), when made, base version, data used (last ERA5 month, last flight month), the numbers (and windows), file hash (SHA-256), test result (days, rank correlations, difference, 95% range), status (testing / passed / failed / retired / live), live or not.
- **Local**: fit details in `data/refit/<YYYY-MM>/`.
- **A candidate file never changes after it is committed.** The judge checks its hash against the register before judging; a mismatch stops the verdict.

### 4.3 Added to the daily log
- Each copy is added to `logged_rule_sets` in `sites/bright.yaml`; `sidebyside.py` writes one row per day and lead from the same inputs and run as the live rules.
- B and C need the daily job to score **over another window**. `sidebyside.py` cannot do that today (it receives inputs already cut to the live window): build part 2.
- **A candidate's test starts** on the first target date after the first daily row carrying its tag (read from the log, not the commit time).

### 4.4 Switched live (automatic)
- **No yes needed** (answer 1; replaces "ask first" for this job only). On a pass the job: freezes the current `rules.yaml` as `sites/bright/rules_<its version tag>.yaml`; writes the winner's numbers to `rules.yaml` with the new version tag (and, for B or C, the windows to `flying_window_seasonal` with `flying_window_mode: seasonal`); updates the register and DECISIONS.md; commits and pushes by named paths; **opens a GitHub issue** saying what switched and the numbers.
- **Automatic rollback in the daily job**: if the new live rules fail to load or score, the daily job switches back to the previous rules **in the same run** and opens a GitHub issue. (How it records that: Still open S3.)
- After a rules switch, Creo needs retraining before it can be unpaused (TODO 9). The report and issue say so.

### 4.5 The previous live rules stay in the log
- When rules switch, the previous live set becomes a candidate in the daily log (`logged_rule_sets`) and can win back **through the normal test** against the new live set. There is no separate rollback test. A win back opens a GitHub issue like any switch. (How this fits "one candidate at a time": Still open S2.)

### 4.6 Retired
- **Fail**: status `failed`, removed from `logged_rule_sets`. The file stays in `sites/bright/candidates/`.
- **Not enough days** after 6 months: status `retired`, reason "too few flown days".
- **When one copy of a round goes live**, the other copies of that round are retired.

### 4.7 What is logged daily
Live rules, the original v3 (`rules_v3.yaml`), the current round (up to 3), and the previous live set after a switch. **v4 and v5 stop being logged** (answer 13, build part 1).

---

## 5. The forward test

### 5.1 Rows used
- `predictions/rules_side_by_side.csv`, **lead 1 only** (`lead_days == 1`). Lead 0 rows can be made during or after the flying window (leak L4) and are never used.
- The daily job runs twice a day. For each target date the judge uses **the latest lead-1 run** (the evening run), and takes the candidate's row and the live set's row **from the same run** (`made_at_utc` equal). A date where either is missing is left out of both.
- "The live set" on a date = the `rules_version` of the live rules in that run (from `predictions/log.csv`, joined on `made_at_utc`).
- Only dates on or after the round's test start, up to the end of the last month whose flights are imported and complete.

### 5.2 Matching flights to days
Receta's day labels (`R.day_labels`, local Melbourne date): best flight distance from XContest + IGC; **tandems and comp days left out** (answer 5); unknown and incomplete months out completely; weekdays nobody flew not used; free days nobody flew count as 0 km. No year weighting in the forward test.

### 5.3 Minimum before a verdict
- **Judged after 1 month** if it has **at least 20 usable days, including at least 4 with a flight of 20 km or more** (answers 10 and 12).
- Otherwise it keeps testing month by month; each monthly run judges again on all its days so far. **Retired if still short after 6 months.**

### 5.4 The decision rule (word for word)

> A candidate replaces the live rules only if its rank correlation with best flight distance on its test days is higher AND the whole 95% range of the difference (resampled by ISO week) is above zero.

- Computed with `compare_pair` (2000 resamples of whole ISO weeks, seed fixed), as in `rules_build.py`.
- The same rule for A, B and C, and for the previous live set.
- **The verdict is frozen** once given: the register stores the day list, the numbers and the result. It is never recomputed, even if flight pages are added later.

---

## 6. Monthly Single Runs fetch

Not needed while the shadow refit is parked (answer 2): the forward test reads only the daily log, and the refit uses station + ERA5. The fetch is dropped from the job; `scripts/fetch_single_runs.py` stays. (Open-Meteo's docs, read 2026-12-01, give a start date for archived runs, 2026-04-02, and no promise to keep them; if the shadow refit comes back, the daily `forecast_archive/` is its source.)

---

## 7. The monthly report (one page)

`data/refit/<YYYY-MM>/report.md`. Plain words, no pilot names or IDs.

```
# Monthly refit, <Month YYYY>                        run <date time>

## In one line
<e.g. "Nothing switched. Round 2026-12 testing: 14 of 20 days (3 of 4 with 20 km+).">

## Steps
Flights: <YYYY-MM> imported, complete | ERA5: to <date> | Source tables: OK
Window check: OK | Refit: skipped (round testing) | Judging: OK
(failed steps listed first, with what was skipped because of them)

## What switched
<"Nothing." or "cand_C_YYYY-MM is live as v6_refit_YYYY-MM: rank correlation 0.74 vs 0.69,
 difference +0.05, 95% range +0.01 to +0.09, 24 days (6 with 20 km+). GitHub issue #<n>.">

## Verdicts this month
| candidate | days (20 km+) | candidate | live | difference | 95% range | result |

## New round
| copy | rule number / season window | live | new | moved | flag (moved > 20%) |
Refit data: station + ERA5 to <date>, <n> days, year weight 0.8.

## Window check
| season | live window | data start | take-offs | proposed? |

## Testing
| candidate | test started | usable days so far | 20 km+ days | judged at the earliest |

## Flags for Fabian
- numbers moved more than 20%; candidates retired (why); rollbacks this month
- anything odd: ERA5 not updated, a month of flights incomplete, a hash mismatch, Creo needs retraining
```

---

## 8. Known risks and measurement leaks

Leaks are numbered as in SPEC.md section 5.2.

| Risk / leak | How the design avoids it |
|---|---|
| **L1** training on actual weather, serving day-ahead | The verdict uses only forecasts logged in real time the day before. The refit fits on measured weather on purpose; v4 showed such numbers can lose on forecasts, so expect many rounds to fail the gate. |
| **L3** rules chosen after seeing the test days | Every verdict day comes after the candidate was committed and logged; the file hash proves it did not change. |
| **L4** lead-0 rows made after the weather | Lead 1 only. |
| **L5** month completeness decided with hindsight | Complete months only; the verdict's day list is frozen when given. |
| **L6** label delay | The job waits until last month's flights are imported (step 1). |
| **L7** incomplete months in a score | Left out completely. |
| **L8** corrections live but not in training | Mystic corrections are learn-only, so live inputs are uncorrected today. Corrections aloft (build part 10) apply only if they pass their test; the report says when any correction is active. |
| **L9** reanalysis as an input | ERA5 is used only as the weather truth for fitting, never as a forecast input. |
| Automatic switching | Only through the decision rule, on unseen lead-1 days; rollback in the same run if the new rules fail; every switch and rollback opens an issue. |
| A, B, C share the same days | Their results are not independent: three chances at a lucky pass per round. Shown in the report, every verdict listed. |
| One season in a 1-month test | A round judged on one summer month can lose in winter. The previous live set stays in the log and can win back. |
| Small samples | Minimum days (5.3); a short verdict waits instead of guessing. |
| Weighting switch (~2026-12-26 review) | If `MODEL_WEIGHTING` changes, every set in a run changes together, so the comparison stays fair. The report notes the date. |
| Wrong number touched / file edited | Step 6 rejects any copy that differs from the live file outside section 3.1; hash check before each verdict. |

---

## 9. Build plan

Each part is small enough for one prompt and ends with its tests passing (`unittest`) and the docs (CLAUDE.md, SPEC.md, PLANS.md, TODO.md, DECISIONS.md) updated in the same commit. Parts 5, 9 and 10 wait on the ERA5 history download (`era5.service`).

| # | Part | Model | Why this model |
|---|---|---|---|
| 1 | **Logged sets**: remove `rules_v4.yaml` and `rules_v5.yaml` from `logged_rule_sets` (keep `rules_v3.yaml`). | Haiku | One settings line plus docs. |
| 2 | **SUPERSEDED / ON HOLD — former v3.2 acro build.** Design completed in `design/acro_rules.md` (TODO 29). Separate implementation/regression tests and publication approval (TODO 31); old acro archived only. XC window extension separate (TODO 30). | Not assigned | Do not implement historical v3.2 instructions. Preserve live and frozen sets. |
| 3 | **Station daily file in the refit's day table**: move the station-hours + weather build out of `rules_build.make_days` into a shared module; read `observations/ffwx_1234.csv` as well as the historic copy (`src_obs_ffwx_raw`), no double-counted hours. Check it reproduces `days.csv` on the old days. | Opus | Time zones, joins and two station sources: where a silent shift would hurt most. Needed straight away. |
| 4 | **Daily log: candidate files and other windows**: `sidebyside.py` + `daily_forecast.py` load sets from `sites/bright/candidates/` and score a set over its own seasonal windows (needs the uncut hourly inputs). Logging only; a failure never stops the job. | Sonnet | Changes the daily job but follows the existing side-by-side pattern. |
| 5 | **ERA5 vs BARRA-C2 refit comparison** (first): the refit fitter (grid, year weighting, cached factors, 20% flags) run on ERA5 and on BARRA-C2 for 2022 to July 2026; report of the rule numbers side by side. Nothing switches. | Opus | The core method; must match the real `score_day` exactly. |
| 6 | **Refit writes a round**: A/B/C copies, the "only allowed numbers differ" check, `refit.year_weight` setting. Tests on small made-up data. | Sonnet | Reuses part 5. |
| 7 | **Candidate register + forward-test judge** (`src/pgforecast/candidates.py`): register, hash check, row pairing (same run, lead 1, latest run), flight matching, minimum days, decision rule, "most clearly", frozen verdicts, retiring. Tests. | Opus | Decides what goes live automatically; mistakes are costly. |
| 8 | **Switch and rollback**: monthly switch (write `rules.yaml` / windows, freeze the old file, previous live into `logged_rule_sets`, DECISIONS line, commit and push by named paths, GitHub issue); daily-job rollback in the same run with an issue. Needs Still open S2 and S3 answered first. | Opus | Touches the live site with no human in the loop. |
| 9 | **Monthly ERA5 updater**: a new script for new months only, same file checks as the history download; never touches `scripts/fetch_era5.py` or `era5.service`. Needs Still open S1 answered first. | Sonnet | New downloader following an existing pattern; CDS rules are known. |
| 10 | **Corrections aloft**: learned from forecasts vs ERA5, applied only if they pass their test (method as the Mystic corrections benchmark). | Opus | Changes forecast inputs if it passes; the test must be leak-free. |
| 11 | **Window check** (section 3.3). | Sonnet | Moderate, mostly counting. |
| 12 | **Report writer** (section 7). | Haiku | Formatting results already computed. |
| 13 | **One-command job** `scripts/monthly_refit.py`: steps in order, resume, flights check and wait, failure handling (section 1). | Sonnet | Glue code with failure paths. |
| 14 | **GitHub issue on the 1st** in `daily.yml` (section 2). | Haiku | A few lines; the issue pattern exists in `weighting_review.py`. |

Historical build order superseded by the 2026-12-02 hold. Part 1 complete; former part 2 replaced by completed TODO 29 and separate TODO 30–33; remaining parts wait for TODO 25, availability review and explicit approval. The old sequencing is not authority to start work.

---

## 10. What this design does not do

It does not change safety limits, direction bands, the cloud base rule, acro-only rules, the shared estimate and smoothing settings, or the list of rules; it does not fetch XContest; it does not retrain Creo; it does not run the shadow refit; it does not use BARRA-C2 for the refit.

---

## 11. Resolved (Fabian, 2026-12-01)

The first round's conflicts (C1-C8) and open questions (Q1-Q10), answered:

1. **Switching** (C3, Q8): fully automatic, no yes needed. If the new live rules fail to load or score, the daily job switches back to the previous rules in the same run. When rules switch, the previous live rules become a candidate in the daily log and can win back through the normal test; no separate rollback test. Every switch or rollback opens a GitHub issue. Replaces "ask first" for this job.
2. **Shadow refit** (C1, Q7): parked. Removed from the job and the build plan; section 3.4 says it can be added later. The monthly Single Runs fetch is dropped (script kept).
3. **Acro** (C2; historical, superseded 2026-12-03 by `design/acro_rules.md`): a new version v3.2_pilot_rules, its own build part: acro gusts removed; acro launch direction = XC direction bands; acro 850 hPa wind = XC's numbers, follows XC refits; acro thermals = XC's rule (want at least 1.5 m/s), follows XC refits; very-strong-thermal penalty dropped; acro window = XC window with start 1 h later and end 1 h earlier (today 12:00-15:00), following the XC window. Acro's own, hand-set: launch wind (15/25), wind shear, northerly aloft, westerly aloft, climb height. Note for later: if seasonal windows go live, winter acro would be 1 hour; acro then needs a minimum.
4. **What the refit may change** (C4; updated 2026-12-03): only XC launch wind, XC 850 hPa wind, XC thermals and XC ceiling. Acro thresholds are independent and never changed automatically by XC refits. Never: safety limits, direction bands, the cloud base rule, acro-only rules, the shared estimate and smoothing settings. Never adds or removes a rule. Fabian may change this list later as a recorded decision.
5. **Flights used** (C5): complete months only; comp days and tandem flights left out of learning and testing.
6. **Actual-weather source** (C6): Mystic station for launch conditions plus ERA5 aloft, for all years (about a week behind instead of ~4 months). BARRA-C2 leaves the refit (stays for the Pattern hunter, the weighting review and the reference score). New build parts: ERA5 vs BARRA-C2 refit comparison first (part 5); station daily file (part 3, needed straight away); separate monthly ERA5 updater (part 9); corrections aloft from forecasts vs ERA5, applied only if they pass (part 10). These wait on the ERA5 history download.
7. **Records** (C7): the monthly job's automatic commits do not update SPEC.md and PLANS.md; the candidate register is the record. SPEC.md and PLANS.md change only when the job itself changes.
8. **Flying window** (C8, Q9): start times from take-off times; end times stay as the pilot wrote them until enough landing times exist.
9. **Year check** (Q1): dropped. Recent years count more instead: each year back counts 80% as much as the year after it (2026 1.0, 2025 0.8, 2024 0.64, ...). The 0.8 is a setting Fabian can change.
10. **Candidates at once** (Q2): one rules candidate at a time. Judged after 1 month if it has at least 20 usable days including at least 4 with a flight of 20 km or more; otherwise it keeps testing month by month (retired if still short after 6 months). The next candidate is made only after the verdict, from the newest data.
11. **Window and rules together** (Q3): separate copies in parallel: A = new rule numbers + live window, B = live rule numbers + new window, C = both. Each compared with the live set on the same days; whichever passes most clearly goes live (C = both changes together, tested as a pair). Replaces "one switch per month".
12. **Minimum days** (Q4): as in 10.
13. **v4 and v5** (Q5): stop logging them daily (build part 1); keep the original v3.
14. **Cloud base rule** (Q6): hand-set.
15. **Reminder** (Q10): on the 1st of each month the daily job opens a GitHub issue to save last month's XContest pages and run the monthly job; the monthly job checks the flights are imported before continuing. XContest stays manual (its robots.txt disallows flight search and archive pages and URLs with query strings for all scripts).

---

## 12. Still open

Answers that do not fit how the code works today. Not resolved here.

- **S1. ERA5 as downloaded cannot score thermals or ceiling.** The history download (`scripts/fetch_era5.py`) holds only sea-level pressure, total column water vapour, and height, wind and temperature at 500/700/850 hPa, every 3 hours. The rules also need boundary-layer height, sunshine, surface temperature and dew point (thermals, ceiling, cloud base), rain and CAPE (every day is scored with all rules, weakest link). So today ERA5 can supply only the 850 hPa wind and direction. More ERA5 fields need a new download (and `fetch_era5.py` must not be touched); the station's temperature reads about +5 °C warm since 2024-03, so it is no substitute for cloud base. ERA5's 3-hourly steps also have to be turned into hourly window inputs.
- **S2. Previous live set vs "one candidate at a time".** After a switch the previous live set is logged as a candidate (answer 1) while the next round is also testing (answer 10). Two rules candidates are then in the log at once, and both could pass in the same month. Which counts as "the" candidate, and which wins if both pass?
- **S3. Rollback commits outside the daily job's folders.** The daily job commits only `observations/ forecast_archive/ predictions/ model_runs/ corrections/ docs/`. Switching back "in the same run" means either scoring with the previous rules file in every run until fixed (nothing committed to `sites/`), or the daily job committing `sites/bright/rules.yaml`, which it never does today.
- **S4. "Passes most clearly"** has no number yet. Proposed: the highest lower end of the 95% range. Not decided.
- **S5. Acro thermals — design decision resolved 2026-12-03, design finalised 2026-12-05, not built.** Live code has a day-level upper-strength penalty and separate hourly minimum checks. New design removes upper penalty and applies minimum 1.5/0.5 m/s to day and hours. Same acro rules/thresholds daily and hourly; implementation checks TODO 31, summer validation TODO 32.
- **S6. Station gaps.** There is no station wind from 2025-01-01 to 2025-06-30 (and the usable history starts 2016-10-24), so those days cannot enter the refit even with ERA5.
- **S7. CLAUDE.md standing rule.** "Every change must update SPEC.md and PLANS.md in the same commit" needs the answer-7 exception for the monthly job's automatic commits written into CLAUDE.md when the job is built (not edited in this task).
