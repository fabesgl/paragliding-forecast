# Monthly rule refit: design (TODO 15)

**Status: DESIGN ONLY, awaiting Fabian's approval. Nothing here is built. No code, rule or setting was changed to write it.**
Written 2026-12-01 from Fabian's decisions of 2026-12-01 (copied in section 0). Where a decision does not fit how the code works today, it is listed under "Conflicts" (section 12) and not resolved here.

Words used in this document:
- **Rule number**: one number in `sites/bright/rules.yaml`, for example `xc.launch_wind.limit_kmh: 20`.
- **Candidate**: a proposed change (a new rules file, or a new set of flying windows) that is scored every day beside the live rules but never shown on the dashboard.
- **Refit**: working out new values for rule numbers from past flights and weather.
- **Rank correlation**: how well the XC % puts days in the same order as the best flight distance of each day (1 = perfect order, 0 = no relation). It is the score every rule test in this project uses (Spearman).
- **95% range**: the spread of the difference between two rule sets when the test days are resampled 2000 times, whole ISO weeks at a time (days in the same week share weather, so they are not independent). This is what `rules_build.py` does (`compare_pair`, which calls `creo.cluster_bootstrap_diff`).
- **Lead 1**: a forecast made the day before the flying day.
- **BARRA-C2**: the Bureau of Meteorology's 4.4 km reanalysis (its best reconstruction of the weather that actually happened). Published about 3.5-4 months late.
- **Station**: the Mystic launch weather station (FreeFlightWx).

---

## 0. Decisions this design is built around (Fabian, 2026-12-01)

1. Base rules: v3.1_pilot_rules (live). Every rule change from now on is a new version that goes live only through the switch gate below; Fabian may override, recorded in DECISIONS.md.
2. Safety limits (rain, CAPE, strong southerly aloft) are never changed by the refit. Acro rules are not refitted. The XC launch-direction bands are hand-set.
3. Live refit: starts from the current live rules and adjusts their numbers from ALL flights against actual weather (BARRA-C2 + stations), for the months BARRA-C2 covers. No ERA5 to fill the gap.
4. Shadow refit: the same, but against day-ahead forecasts. Its candidates are logged and reported, never put live.
5. No fixed limit on how far a number may move. A change must help in more than one year (year check). The report flags any number moving more than about 20%.
6. Flying window: the monthly job recomputes each season's data window and proposes a window change. Live stays fixed 11:00-16:00 until a window candidate passes.
7. Testing is a forward test on new days in `predictions/rules_side_by_side.csv`, judged after 2 months of new days, with the decision rule in section 5.
8. One command on the laptop, in this order: Single Runs, BARRA-C2, flight import reminder (wait), source tables, window check, live and shadow refit + judging, one-page report.

---

## 1. The monthly job, step by step

One command, run on the laptop early each month, from the project root with `.venv` active:

```
python scripts/monthly_refit.py bright
```

It works in a folder for the month, `data/refit/<YYYY-MM>/` (local, git-ignored). It writes a step log there (`steps.json`: each step's start, end, result). Running it again in the same month **resumes**: finished steps are skipped and no second candidate is made for that month.

Before step 1 it runs `git pull --rebase` (it needs the newest `predictions/rules_side_by_side.csv` from the daily job). If the pull fails, the job stops: nothing has been done yet.

### Step 1. Fetch new Single Runs
- **What**: `scripts/fetch_single_runs.py --workers 3` (already exists, resumable). It downloads each missing day's 00 UTC run (GFS, ECMWF, ICON) up to 3 days ago.
- **Input**: Open-Meteo Single Runs API. **Output**: new files in `data/single_runs/` (local).
- **Time**: about 30 runs a month, ~30 s each, so ~5-15 minutes.
- **If it fails**: the script already stops at the first error and saves what it has. The job marks the step "failed", carries on, and the report says the shadow refit used data up to the last saved run. Nothing downstream depends on it except the shadow refit.

### Step 2. Download new BARRA-C2 months from NCI
- **What**: `scripts/fetch_barra2.py bright`, changed so it asks NCI for each month after the newest one saved and stops at the first month NCI does not have yet (today it has the end month 2026-07 written into the code; see build plan part 3).
- **Input**: NCI THREDDS. **Output**: new month files in `data/barra2/` (small boxes, ~7 MB a month).
- **"Not published yet" is normal**, not a failure: most months there will be one new month, some months none.
- **If NCI is down**: the script already retries 5 times per file, then gives up on that file. The job marks the step "failed" and carries on. The live refit then sees no new month (see step 6).

### Step 3. Remind Fabian to import the month's flights, and wait
- **What**: the job prints which months still need flights: last month, plus any month the flight data lists as incomplete. It then waits at a prompt.
- Fabian saves the XContest pages by hand into `xcontest_pages/` (the job never fetches XContest), runs `python scripts/import_xcontest.py --summary` (and `import_igc.py igc_files` if there are new tracks), and presses Enter.
- The job then checks itself: does last month now have saved flights, and is it complete (within 2 flights of XContest's total, `xcontest.MONTH_TOLERANCE`)? It shows the result and asks once more if not.
- Fabian can type `skip`. Then the refits use the flights already there, and any candidate whose test needs last month's flights waits until next month.
- How the reminder reaches Fabian before he runs the job: section 2.

### Step 4. Rebuild the source tables
- **What**: `python scripts/build_source_tables.py` (exists, incremental, ~2 min).
- **Output**: `data/source_tables.sqlite` updated (new forecasts, BARRA index, flights, station rows).
- **If it fails**: **the job stops here.** Every later step reads these tables, and the readers refuse stale tables (`StaleSourceError`). Nothing has been committed yet. The report (step 7) is still written, listing the failure.

### Step 5. Window check
- **What**: recompute each season's data window from flights (method in section 3.4) and compare it with the live window.
- **Output**: `data/refit/<YYYY-MM>/window.json`; a window candidate if the data window differs from the live window (and from every window candidate still waiting).
- **If a season has too few flights**: that season keeps the live window. If no season changes, no window candidate.

### Step 6. Live and shadow refit, new candidates logged, candidates judged
6a. **Live refit** (section 3.2) on station + BARRA-C2 days. Output: at most one candidate rules file. It is **skipped** when nothing it reads has changed since last month's live refit (no new BARRA month and no new or changed flights in BARRA months): it would make the same candidate again.
6b. **Shadow refit** (section 3.3) on time-gated day-ahead forecasts. Output: at most one shadow candidate.
6c. **Check each new candidate**: it must load (`rules_config.validate`), and every number the refit may not touch must be identical to the live file (section 3.1). A candidate that fails the check is thrown away and the report says why.
6d. **Add the new candidates to the daily log**: write the file to `sites/bright/candidates/`, record it in the register, add it to `logged_rule_sets` in `sites/bright.yaml`, commit and push (paths named one by one, never `git add -A`). From the next daily run on, the GitHub job scores it every day.
6e. **Judge** every waiting candidate that now has 2 months of new days (section 5). A pass switches it live (section 4.4; see Conflict C3). A fail retires it.
- **If the refit fails**: no candidate that month; judging still runs (it only reads the log and flights).
- **If the push fails**: the job stops before claiming anything is logged. Because a candidate's test start is read from the log itself (the first daily row carrying its tag), a late push only delays its start; it can never make a candidate look older than it is.

### Step 7. One-page report
`data/refit/<YYYY-MM>/report.md` (local), also printed in the terminal. Layout in section 7. Written even when earlier steps failed: it lists them first.

---

## 2. How the flight-import reminder reaches Fabian

| Option | How | Good | Bad |
|---|---|---|---|
| **A. GitHub issue on the 1st** | The daily job's morning run on the 1st of each month opens one issue: "Monthly refit: save last month's XContest pages, then run `python scripts/monthly_refit.py bright`". It closes the previous month's issue if still open. The job already opens issues this way (`weighting_review.py`). | Arrives on the phone (GitHub app / email) whether or not the laptop is on. No new service. | One more issue a month. |
| B. Laptop timer | A systemd user timer on the 1st shows a desktop notification. | No GitHub noise. | Only fires while Fabian is logged in (linger is off), like the ffwx timer. Easy to miss. |
| C. Prompt inside the monthly job only | Step 3 waits at a prompt. | Nothing to build. | Reminds only once he has already started the job. |

**Recommendation: A, with C kept as the check inside the job.** A makes sure the month is not forgotten; C makes sure the refit never runs on a month whose flights are missing.

---

## 3. What the refits may change, and how they fit

### 3.1 Which rule numbers may move

In the live file (v3.1_pilot_rules) the refit may change **only these XC numbers**:

| Rule number | Live value | Step (rounding) |
|---|---|---|
| `xc.launch_wind.limit_kmh` / `zero_at_kmh` | 20 / 32 km/h | 1 km/h |
| `xc.wind_850.limit_kmh` / `zero_at_kmh` | 25 / 45 km/h | 1 km/h |
| `xc.ceiling.min_asl_m` / `zero_at_asl_m` | 2000 / 1300 m ASL | 50 m |
| `xc.thermals.min_ms` / `zero_at_ms` | 1.5 / 0.5 m/s | 0.1 m/s |
| `xc.cloud_base.full_score_above_launch_m` | 1000 m | 50 m (see Open question Q6) |

The steps are the same pilot-friendly steps `rules_build.py` uses (`SPECS`).

**Never changed** (the check in step 6c compares them with the live file and rejects the candidate if any differs):
- Safety limits: `shared.rain.*`, `shared.cape.*`, `direction.unflyable_arc_deg`, `direction.unflyable_min_850_kmh`.
- All of `direction` (XC direction bands, launch arc, `calm_below_kmh`, the southerly valley-wind allowance): hand-set, and shared with acro.
- `acro.*`, `acro_window.*`.
- `smoothing`, `estimates`, `fronts`, `ratings`, `xc.thermals.uses_mixing_height`, `xc.launch_direction`. `smoothing` and `estimates` also change acro scores, so moving them would refit acro (see Conflict C4).
- **The list of rules stays the same.** The refit adjusts numbers; it never adds or removes an XC rule.

### 3.2 Live refit (actual weather)

**Days used.** Every day with a label in a complete month, from 2022 to the last month BARRA-C2 covers: free days (flown or not) and flown weekdays; comp days, unknown months, incomplete months and tandems out (the standing rules; Receta's `day_labels`, as `rules_build.label_days` does). Truth = best flight distance that day (0 km for a free day nobody flew). A day needs both station and BARRA data, as in `rules_build.py` (`both`).

**Inputs per day.** The hourly flying-window inputs the real rules code reads: 10 m wind speed, direction and gusts from the station (hourly, built exactly as `rules_build.make_days` builds them), everything else from BARRA-C2 at Mystic. Each day is scored with the **real** `score_day` and the candidate's numbers, so the refit scores days exactly as the dashboard would.

**Fitting method: one rule at a time, on a grid, judged by rank correlation, with a year check.**
1. Take one rule (for example launch wind, its limit and zero_at together). Try every pair of values on its step grid between the 1st and 99th percentile of that input over the days used (outside that range a value changes no day's score; this is not a limit on movement). Keep `zero_at` on the bad side of `limit`, as `rules_config.validate` demands.
2. **Year check** (Decision 5). For each calendar year Y: choose the best pair on all other years, then score year Y with it and with the current pair. The change passes only if it raises the rank correlation in **at least two years, and in more years than it lowers it** (my reading of "helps in more than one year"; Open question Q1).
3. If it passes, the new pair is the best pair on **all** years. If not, the rule keeps its current numbers.
4. Go through the rules in a fixed order (launch wind, 850 hPa wind, ceiling, thermals, cloud base), then once more (a change to one can change the best value of another). Stop after the second pass.
5. Any number that moved more than 20% from its live value is flagged in the report.

**Why not reuse `rules_build.fit_limits`** (limit = the value 9 in 10 good days are on the right side of): it fits each input on its own, with a separate scorer (`score_rows`), not with `score_day`, and it cannot fit the cloud-base rule. The grid search aims directly at what the switch gate measures (ranking days). **Reused from `rules_build.py`**: `label_days`, `sp`, `week_of`, `compare_pair`, the station-hours build in `make_days`, `score_frame_files`, `single_run_frames`, `new_run_dir`, `sha256_of`.

**Speed.** ~1,000 days x ~300 grid pairs x 5 years x 5 rules is too slow if every rule is recomputed each time. Each day's other rule factors are computed once; only the rule being tried is recomputed, and the day's score is the smallest factor (the weakest-link rule).

### 3.3 Shadow refit (day-ahead forecasts)

The same method, the same numbers, but each day's inputs are the **day-ahead forecasts**: Single Runs, lead 1, **time-gated** (a model-day is used only if every window hour was known by the 08:45 UTC cut-off the day before, `timegate.gate_frame`), each model scored and the scores averaged and rounded, as `rules_build.forecast_candidate` does. Days: from 2026-04-02 (the first Single Run) on, complete months only.

Its candidate is logged and reported like the others but is **never put live** (Decision 4). It answers one question: do numbers fitted on forecasts differ from numbers fitted on measured weather? (The v4 test showed limits fitted on measured weather lost on day-ahead forecasts.)

**Year check problem**: Single Runs start in April 2026, so the shadow refit has less than two years of data until April 2028 and no change can pass the year check before then. See Conflict C1.

### 3.4 Window check (Decision 6)

For each season (summer Dec-Feb, autumn Mar-May, winter Jun-Aug, spring Sep-Nov; `receta.SEASON_OF_MONTH`), using flights of 20 km or more (XContest + IGC, tandems out, comp days and unknown months out):
- **Full method, when there are enough landing times**: add up the airborne minutes of those flights per clock hour; the data window is the shortest run of whole hours holding at least 85% of them.
- **Today's data cannot do that**: XContest has take-off times only (its airtime column is empty), and only IGC tracks have landings (2 pilots, 13 flights of 20 km+ from launch). So, as Decision 6 says, the **end** time stays the pilot's window end (`flying_window_seasonal` in `sites/bright.yaml`) until a season has enough landing times. For the **start** time I propose the take-off times: the start is the latest whole hour before which no more than 7.5% of the season's take-offs happen (half of the 15% the 85% window leaves out). This use of take-off times is my reading (Conflict C8).
- **Minimum flights** (proposal, Open question Q9): 30 take-offs of 20 km+ flights in the season for the start (winter has 37 today); 20 IGC landings for the end.
- A window candidate is made when the result differs from the live window in at least one season. It is the set of four seasonal windows, tagged `win_YYYY-MM`.

---

## 4. Candidates: names, storage, log, judging, switching, retiring

### 4.1 Names
- Live refit: `cand_live_YYYY-MM` (YYYY-MM = the month the job ran).
- Shadow refit: `cand_shadow_YYYY-MM`.
- Window: `win_YYYY-MM`.
- When a rules candidate goes live, `rules.yaml` gets the next version tag in the agreed pattern `vN_refit_YYYY-MM` (the next free N is 6, since v4 and v5 exist), with the candidate's numbers unchanged. The mapping (candidate tag -> version tag) goes into SPEC.md's tag table, so old log rows stay readable.

### 4.2 Where they are stored
- **Committed** (the GitHub job must read them): `sites/bright/candidates/<tag>.yaml` (a full rules file; its `version:` line is the tag), and `sites/bright/candidates/register.yaml`, one entry per candidate: tag, kind (live / shadow / window), made on, base version, data used (last BARRA month, last flight month), file hash (SHA-256), status (waiting / passed / failed / retired / live), verdict date and the verdict numbers. Window candidates store their four windows in the register.
- **Local**: the fit details in `data/refit/<YYYY-MM>/` (grid results, year-check table, flags).
- `load_rules(site, file="candidates/<tag>.yaml")` already works with a sub-folder path.
- **A candidate file never changes after it is committed.** The judge checks its hash against the register before judging; a mismatch stops the verdict.

### 4.3 Added to the daily log
- Rules candidates: the tag's file is added to `logged_rule_sets` in `sites/bright.yaml`. The daily job (`sidebyside.py`) then writes one row per day and per lead for it, from the same inputs and the same run as the live rules.
- Window candidates: the daily job must score the **live rules over the candidate's window**. `sidebyside.py` cannot do that today: it only receives inputs already cut to the live window. This is build plan part 1.
- **A candidate's test starts** on the first target date after the first daily row carrying its tag (read from the log, not from the commit time).

### 4.4 Judged, switched live
- Judged in step 6e of the monthly run, once it has 2 months of new days (section 5).
- **Pass, rules candidate** (live refit only; a shadow candidate is reported, never switched): the current `rules.yaml` is frozen as `sites/bright/rules_<its version tag>.yaml` and added to `logged_rule_sets` (so the old set keeps being logged); the candidate's numbers are written to `rules.yaml` with the new version tag; a DECISIONS.md line records the result; commit and push. The next daily run publishes it. Whether this happens without asking: Conflict C3.
- **Pass, window candidate**: `flying_window_mode: seasonal` and the candidate's four windows written to `flying_window_seasonal` in `sites/bright.yaml`; same record and commit.
- **At most one switch per monthly run.** If more than one candidate passes, the one with the highest lower end of its 95% range switches; the others count as passed but not used and are retired (Open question Q3).
- After a rules switch, Creo needs retraining before it can be unpaused (TODO 9). The report says so.

### 4.5 Retired
- **Fail**: status `failed`, removed from `logged_rule_sets`. The file stays in `sites/bright/candidates/` (the register is the history).
- **Not enough days** (section 5.3) after 6 months of waiting: status `retired`, reason "too few flown days".
- **When one candidate goes live, every other waiting candidate is retired** (recommendation, Open question Q2). They were refitted from, or scored against, the old live set or window; the next monthly refit starts from the new live set anyway. Keeping them would mean judging them against a baseline they were not built from.

### 4.6 How many at once
- Waiting candidates are judged after 2 months, so each kind has at most 3 in the log just after a run (this month's, and the two before it, before the oldest is judged; more only if verdicts wait for data).
- **Cap: 3 live + 3 shadow + 3 window = 9 candidates**, plus the frozen sets logged today (v3, v4, v5). If a kind is at its cap, its oldest waiting candidate is retired first. Each set adds ~6 rows per daily run (6 forecast days), so the log grows by ~150 rows a day at the cap: no problem for the daily job.
- A new candidate identical to one already waiting (same numbers, or same windows) is not added.

---

## 5. The forward test

### 5.1 Rows used
- `predictions/rules_side_by_side.csv`, **lead 1 only** (`lead_days == 1`): forecasts made the day before. Lead 0 rows can be made during or after the flying window (leak L4) and are never used.
- The daily job runs twice a day, so a day can have two lead-1 rows per set. The judge uses, for each target date, **the latest lead-1 run** (the evening run), and takes the candidate's row and the live set's row **from the same run** (`made_at_utc` equal). A date where either is missing is left out of both.
- "The live set" on a date = the `rules_version` of the live rules in that run (read from `predictions/log.csv`, which writes it on every row, joined on `made_at_utc`). For a window candidate the comparison is the live rules over the live window versus the live rules over the candidate window, from the same run.
- Only dates on or after the candidate's test start (4.3), and up to the end of the last month whose flights are imported and complete.

### 5.2 Matching flights to days
- Receta's day labels (`R.day_labels`, local Melbourne date), the same as every other rules test: best flight distance from XContest + IGC, tandems out; comp days out; unknown months and incomplete months out completely; weekdays nobody flew are not used (unknown, not "bad"); free days nobody flew count as 0 km.

### 5.3 Minimum before a verdict
- **Proposal: at least 40 usable days, of which at least 8 had a flight of 20 km or more** (Open question Q4).
- Why: `rules_build.py` refuses to score fewer than 30 days (`MIN_FC_DAYS`). With 40 days the 95% range of a rank-correlation difference is still wide (roughly +/- 0.2 to 0.3 from past tests), so fewer days make a pass almost impossible and a lucky pass more likely. Without some 20 km+ days the ranking only separates "flown" from "not flown". Two summer months easily give 40 usable days; two winter months may not.
- **If not reached, the verdict waits**: each later monthly run judges again on all new days so far. After 6 months still short, the candidate is retired (4.5).

### 5.4 The decision rule (Decision 7, word for word)

> The candidate replaces the live rules only if its rank correlation with best flight distance on those days is higher AND the whole 95% range of the difference (resampled by ISO week, as rules_build.py does) is above zero.

- Computed with `compare_pair` (2000 resamples of whole ISO weeks, seed fixed), as in `rules_build.py`.
- **Window candidates are judged the same way**: the live rules over the candidate window replace the live window only if their rank correlation is higher and the whole 95% range is above zero.
- Shadow candidates are judged the same way and the result is reported; they never switch.
- **The verdict is frozen** once given: the register stores the day list, the numbers and the result. It is never recomputed, even if flight pages are added later.

---

## 6. Is the monthly Single Runs fetch still needed?

- **For the forward test: no.** The forward test reads only the daily log, which the GitHub job writes from its own live forecasts.
- **For the shadow refit: yes.** Its training days are day-ahead forecasts with known run times, and Single Runs are the only such source before the daily archive started (2026-11-25). The daily job's `forecast_archive/` could later take over (it holds the forecasts actually issued, with run times), but it has gaps when a job run fails, and every past rules test used Single Runs. Recommendation: keep the fetch; it costs ~15 minutes a month and no money.
- **Does Open-Meteo keep old Single Runs?** Its documentation (https://open-meteo.com/en/docs/single-runs-api, read 2026-12-01) gives a **start date only**: "Archival runs are available from 2nd of April 2026 for most models" (ECMWF IFS HRES 9 km from 2024-03-14). It states **no rolling retention window and no promise to keep the archive permanently**. The pricing page (https://open-meteo.com/en/pricing) lists free-tier limits of 600 calls/min, 5,000/hour, 10,000/day and lists Single Runs as available free for non-commercial use. So: old runs appear to be kept today, but nothing guarantees it. Fetching monthly keeps a local copy in case that changes.

---

## 7. The monthly report (one page)

`data/refit/<YYYY-MM>/report.md`. Plain words, no pilot names or IDs. Layout:

```
# Monthly refit, <Month YYYY>                        run <date time>

## In one line
<e.g. "Nothing switched. 1 new live candidate, 1 new shadow candidate, 2 waiting.">

## Steps
Single Runs: OK (new runs to <date>) | BARRA-C2: new month <YYYY-MM> | Flights: <YYYY-MM> imported, complete
Source tables: OK | Window check: OK | Refits: OK | Judging: OK
(failed steps listed first, with what was skipped because of them)

## What switched
<"Nothing." or "cand_live_YYYY-MM is live as v6_refit_YYYY-MM: rank correlation 0.74 vs 0.69,
 difference +0.05, 95% range +0.01 to +0.09, 52 days (11 with 20 km+).">

## Verdicts this month
| candidate | kind | days (20 km+) | candidate | live | difference | 95% range | result |

## New candidates
| candidate | rule number | live | new | moved | flag |
  (flag = moved more than 20%; year check: which years it helped / hurt)
Live refit data: BARRA to <YYYY-MM>, <n> days. Shadow refit data: Single Runs <from>-<to>, <n> days.

## Window check
| season | live window | data window | take-offs | landings | proposed? |

## Waiting
| candidate | test started | usable days so far | days needed | judged at the earliest |

## Flags for Fabian
- numbers moved more than 20%
- candidates retired (why)
- anything odd: no new BARRA month, a month of flights incomplete, a hash mismatch, Creo needs retraining
```

---

## 8. Known risks and measurement leaks

Leaks are numbered as in SPEC.md section 5.2.

| Risk / leak | How the design avoids it |
|---|---|
| **L1** training on near-analysis, serving day-ahead | The verdict uses only forecasts logged in real time the day before. The live refit fits on measured weather on purpose (Decision 3); the shadow refit fits on time-gated day-ahead forecasts, so both sides of L1 are visible. |
| **L2** leave-one-year-out uses later years | Used only inside the year check (fitting), never for the verdict. |
| **L3** rules chosen after seeing the test days | Every verdict day comes after the candidate was committed and logged; the file hash in the register proves it did not change. This closes L3 for the verdict. |
| **L4** lead-0 rows made after the weather | Lead 1 only. |
| **L5** month completeness decided with hindsight | Complete months only; the verdict's day list is frozen when given, so adding pages later cannot change a past verdict. |
| **L6** label delay | The verdict waits until the month's flights are imported (step 3). |
| **L7** incomplete months in a score | Left out completely, as in every rules test. |
| **L8** corrections live but not in training | Mystic corrections are learn-only, so live inputs are uncorrected today. If a correction bin ever becomes active, the logged rows (corrected) and the refit inputs (uncorrected) differ; the report should say when a bin is active. |
| **L9** reanalysis as an input | BARRA-C2 is used only as the weather truth for fitting, never as an input to a forecast. No ERA5 (Decision 3). |
| Many candidates, many chances of a lucky pass | Up to ~3 rules verdicts a month. Overlapping candidates share most days, so their results are not independent. The cap, the "identical candidate is not added" rule and one switch per month limit this. It is not removed; the report shows every verdict, failed ones included. |
| One season in a 2-month test | A candidate judged on two summer months can lose in winter. The year check on the fitting side is the guard; the gate itself cannot see other seasons. |
| Measured-weather numbers losing on forecasts | Happened with v4 (lead 1: -0.052). Expect most live candidates to fail the gate; the shadow refit shows whether forecast-fitted numbers differ. |
| Small samples | Minimum days (5.3); a short verdict waits instead of guessing. |
| Same-run pairing | Candidate and live rows from the same run, or the date is dropped (5.1). |
| Weighting switch (~2026-12-26 review) | If `MODEL_WEIGHTING` changes, all sets in a run change together, so the comparison stays fair. The report notes the date. |
| A candidate file edited by hand | Hash check before each verdict; a mismatch stops it. |
| Wrong number touched | Step 6c rejects any candidate that differs from the live file outside section 3.1. |

---

## 9. Build plan

Each part is small enough for one prompt, and each ends with its tests passing (`unittest`) and the docs (CLAUDE.md, SPEC.md, PLANS.md, TODO.md, DECISIONS.md where needed) updated in the same commit.

| # | Part | Model | Why this model |
|---|---|---|---|
| 1 | **Daily log: window candidates and candidate files.** `sidebyside.py` + `daily_forecast.py`: load sets from `sites/bright/candidates/`; score the live rules over a window candidate's window (needs the uncut hourly inputs). Logging only; a failure never stops the job. | Sonnet | Changes the daily job; moderate, needs care but follows the existing side-by-side pattern. |
| 2 | **Candidate register** (`src/pgforecast/candidates.py`): names, register read/write, hash check, "only allowed numbers differ" check, cap and retire logic. Tests. | Sonnet | Clear, rule-based code with tests. |
| 3 | **BARRA-C2 new months**: `fetch_barra2.py` finds the months after the newest saved and stops at the first NCI does not have. | Haiku | Small mechanical change to one loop. |
| 4 | **Actual-weather day table for the refit**: move the station-hours + BARRA build out of `rules_build.make_days` into a shared module, keep hourly inputs per day; read new station months from `observations/ffwx_1234.csv` once the historic dump ends (Conflict C6). Check it reproduces `days.csv` on the old days. | Opus | Time zones, joins and two station sources: the place a silent leak or shift would hurt most. |
| 5 | **Live refit fitter**: grid search with cached factors, year check, 20% flags, writes a candidate file. Tests on small made-up data. | Opus | The core method; must match the real `score_day` exactly. |
| 6 | **Shadow refit**: same fitter on time-gated Single Runs lead 1. | Sonnet | Reuses part 5 and existing gated loaders. |
| 7 | **Window check**: data windows per season (section 3.4), window candidate. | Sonnet | Moderate, mostly counting. |
| 8 | **Forward-test judge**: row pairing (same run, lead 1, latest run), flight matching, minimum days, decision rule, frozen verdicts. Tests. | Opus | Decides what goes live; mistakes here are costly. |
| 9 | **Switch and retire**: write `rules.yaml` / window settings, freeze the old file, edit `logged_rule_sets`, DECISIONS line, commit and push by named paths. | Sonnet | File edits with clear rules, touches the live site. |
| 10 | **Report writer** (section 7). | Haiku | Formatting results already computed. |
| 11 | **One-command job** `scripts/monthly_refit.py`: steps in order, resume, prompt and wait, failure handling (section 1). | Sonnet | Glue code with failure paths. |
| 12 | **GitHub issue reminder on the 1st** (section 2, option A) in `daily.yml`. | Haiku | A few lines; the issue pattern already exists in `weighting_review.py`. |

Parts 1 and 2 first (the daily log must carry candidates before any forward test can start), then 3-8, then 9-12.

---

## 10. What this design does not do

It does not change acro rules, safety limits, direction bands or the list of XC rules; it does not use ERA5; it does not fetch XContest; it does not retrain Creo.

---

## 11. Conflicts

Places where a decision does not fit how the code or the standing rules work today. Not resolved here.

- **C1. Shadow refit year check.** Single Runs start 2026-04-02 and the daily archive 2026-11-25, so the shadow refit has under two years of day-ahead data until about April 2028. Under Decision 5 no shadow change can pass the year check before then, so the shadow refit will produce no candidates for over a year.
- **C2. A window change also changes acro %.** The window cuts the hours for every score, acro included, but acro is not refitted (Decision 2) and the gate judges only XC against flight distance (acro has no labels yet).
- **C3. Automatic switch vs "ask first".** Decision 8 has the job report "what switched", which reads as switching inside the run. The standing rule in CLAUDE.md says to ask first before anything that changes the live site in a big way. The design has one switch point (4.4); whether it asks Fabian for a yes before switching is undecided.
- **C4. "Adjusts their numbers" is narrower than it sounds.** `smoothing.full_score_margin`, `estimates.*` (cloud base and thermal estimates) and the direction numbers are shared by XC and acro, so changing them would change acro (Decision 2). The refit can only move the XC-only numbers in section 3.1.
- **C5. "ALL flights" vs the standing rules.** The standing rules drop incomplete months, unknown months and comp days from every rules test. The design follows the standing rules, so "all" means all flights in complete, known months.
- **C6. Station data for new months.** The existing actual-weather day table (`rules_build.make_days`) reads only `src_obs_ffwx_raw`, a one-off copy of `data/ffwx/historic/`. Newer station data exist only as 10-minute averages in `observations/ffwx_1234.csv` (from 2026-11-30, full resolution) and `data/ffwx/mystic.csv` (laptop; thinned rows unreliable). Hourly wind and gusts built from 10-minute averages are not exactly the same as from raw readings. Today BARRA ends 2026-07, inside the historic copy, so this bites only once BARRA passes the end of that copy.
- **C7. "Every change must update SPEC.md and PLANS.md in the same commit."** The monthly job commits a candidate file, the register and `sites/bright.yaml` every month. Updating SPEC.md and PLANS.md on each of those automatic commits is not practical; the register would be the record instead.
- **C8. The 85% airborne window cannot be computed today.** XContest gives take-off times only, and IGC landings (2 pilots) are too few. Using take-off times for the start (3.4) is my reading of Decision 6, not part of it.

## 12. Open questions for Fabian

- **Q1.** Year check: is "raises the rank correlation in at least two years, and in more years than it lowers it" what you mean by "helps in more than one year"?
- **Q2.** When one candidate goes live, retire all other waiting candidates (recommended), or keep them and judge them against the new live set?
- **Q3.** If two candidates pass in the same month (for example a rules and a window candidate), switch only the one with the highest lower end of its 95% range (recommended), or both?
- **Q4.** Minimum before a verdict: 40 usable days with at least 8 days of 20 km+ flights, retired after 6 months short (proposed)?
- **Q5.** Keep logging the frozen v4 and v5 sets daily? They are not candidates and count towards the log's size.
- **Q6.** Is `xc.cloud_base.full_score_above_launch_m` (your 10% per 100 m rule) open to the refit, or hand-set like the direction bands?
- **Q7.** Shadow refit before 2028 (Conflict C1): accept no shadow candidates until then, or use a different check for it (for example halves of the year instead of years)?
- **Q8.** Switching (Conflict C3): switch automatically when the gate passes, or ask you for a yes at the end of the run?
- **Q9.** Window check minimum flights: 30 take-offs of 20 km+ flights for the start time, 20 IGC landings for the end time, per season?
- **Q10.** Reminder: GitHub issue on the 1st (option A, recommended)?
