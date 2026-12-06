# Mystic — new hand-written acro rules (TODO 29)

**Decision record: 2026-12-03; design finalised and approved 2026-12-05 (TODO 29 complete). NOT implemented or scientifically validated.** This is the first official hand-written acro baseline to be published only after separately authorised implementation and successful regression testing. Based on the local acro pilot interview and eight original approvals, with six further decisions on 2026-12-05. Historical live baseline checked at `cc6d5ed3884de4741171f5e5311d8e1984c69ccf`: `v3.1_pilot_rules`, fixed 11:00–16:00 Victorian local time. Supersedes conflicting 2026-12-01 v3.2 design and the earlier requirement to outperform the old acro rules in shadow mode. Retain old rules for historical reproducibility, not as a competing baseline. TODO 25 remains the main meteorological development priority; TODO 15 remaining parts and TODO 26 stay on hold. Implementation, summer validation and deferred shear research are separate TODO 31–33.

## Amendments (2026-12-06, Fabian; design only, NOT implemented)

1. **No geometric altitude cutoff.** Both the northerly and the westerly calculation use the same three pressure levels, 900, 850 and 800 hPa. The 2026-12-05 wording below (north/south only at actual heights at or below 2,000 m AMSL, west unrestricted) is superseded and kept in place as history, marked where it appears. No forecast height data is needed for these two rules. Everything else in this design, including the shared safety limits, is unchanged.
2. **Shared seasonal flying windows** for XC and acro, Victorian local time: summer 11:00-17:00, autumn 11:00-16:00, winter 12:00-14:00, spring 11:00-17:00. Approved design decisions, not implemented and not scientifically validated; XC window validation (TODO 30) remains outstanding. See "Flying window and hourly scoring".

## Objective

Start from current live XC rules, rather than the old acro thresholds. Aim for reliable climbs to usable training height, smooth air, minimal height loss reaching the acro box, productive sessions and suitable launch conditions. All newly agreed values are provisional pilot-derived scoring preferences, not validated safety thresholds or safe manoeuvre heights.

## Agreed rules

| Rule | Preferred limit | Zero score |
|---|---|---|
| Average launch wind | Maximum 20 km/h | 32 km/h |
| Wind at 850 hPa | Maximum 25 km/h | 45 km/h |
| Usable climb height | Minimum 500 m above launch | 300 m above launch |
| Estimated thermal strength | Minimum 1.5 m/s | 0.5 m/s |
| Rainfall | 0.2 mm; none preferred | 1.0 mm |
| CAPE (convective available potential energy) | 800 J/kg | 1,800 J/kg |

Retain existing threshold smoothing (`full_score_margin: 0.25`), provisional XC estimation methodology and weakest-rule scoring. Acro thresholds are independently hand-set even when they initially match XC. Future XC refits must not automatically change them.

### Launch direction

Adopt current XC direction bands, exact boundary conventions and valley-wind methodology unchanged.

| Wind from | Direction score |
|---|---|
| 270–22.5° | 100% |
| 22.5–45° | 85% |
| 45–135° | 30% |
| 135–247° | Existing conditional valley-wind allowance |
| Remaining sector to 270° | 0% |
| Below 6 km/h, any direction | 100%, subject to strong-southerly no-go |

Existing valley-wind estimate: 6 km/h per 1 m/s estimated thermal strength, 3 km/h fade; remains provisional pending observational calibration. No standalone gust rule. Investigate maximum, minimum and average wind, and intermittent thermal cycles versus sustained strong wind. Removing a gust score does not establish that gusty conditions are safe.

### Climb height and thermal strength

Combine estimated cloud base and dry thermal top into one climb-height rule, using the lower when both are available; retain the existing XC ceiling estimation provisionally. Launch elevation 797 m AMSL (above mean sea level). Zero at 300 m above launch (1,097 m AMSL); preferred 500 m (1,297 m AMSL); full score 550 m with existing smoothing. No upper height penalty or separate cloud-base scoring rule.

Minimum thermal strength: zero 0.5 m/s; preferred 1.5 m/s; full score 1.75 m/s. Use current XC thermal estimation, including mixing height when available. Applies to both day and hours. No upper thermal-strength penalty; thermal quality and turbulence are separate.

## Directional winds aloft

Use the existing forecast levels 900, 850 and 800 hPa (roughly 1,000, 1,500 and 2,000 m AMSL respectively; actual heights vary). Discuss altitude in metres AMSL (above mean sea level); retain pressure-level inputs for now. Northerly: for each hour, average the signed north/south components across the 900, 850 and 800 hPa levels, allowing southerlies to cancel northerlies, then clip the result to a nonnegative northerly component. Westerly: use the strongest nonnegative westerly component across the same three levels (900, 850 and 800 hPa), without old WSW/W/WNW compass weighting. **No geometric altitude cutoff applies to either calculation (amended 2026-12-06; the 2026-12-05 wording used only levels at or below 2,000 m AMSL for north/south, excluded both components above that altitude, and left west unrestricted).** Average the resulting hourly components across the daily scoring window; hourly scores use individual hour values. Retain existing linear penalty curves and independent weakest-rule scoring.

### Northerly

Reported effect: northerly drift towards the hill increases height loss reaching the box and drift within it. Pilot preference: slight southerly is favourable, slight northerly acceptable; opposing southerly airflow below or at 2,000 m can offset the northerly drift estimate. The approximate preferred upper training height is 2,000 m AMSL (pilot context only: since 2026-12-06 it is not used as a cutoff; the north/south average uses the 900, 850 and 800 hPa levels; the 2026-12-05 wording excluded wind above that height). No positive bonus or change to shared safety limits is approved. Signed averaging is a provisional drift proxy, not validated pilot drift.

| Northerly component | Fraction of maximum penalty |
|---|---|
| ≤20 km/h | 0 |
| 20–25 km/h | Linear 0 to 1 |
| ≥25 km/h | 1 |

| Usable climb height above launch | Maximum penalty |
|---|---|
| ≤500 m | 30 percentage points |
| 600 m | 20 percentage points |
| ≥700 m | 10 percentage points |

Linear height interpolation, capped at endpoints. Individual rule score = 100% minus wind penalty fraction × maximum height-dependent penalty. This factor cannot independently reach zero.

### Westerly

Reported undesirable turbulence associated with Mount Buffalo.

| Westerly component | Penalty |
|---|---|
| ≤15 km/h | None |
| 15–20 km/h | Linear increase to 50 percentage points |
| ≥20 km/h | 50 percentage points |

No height adjustment. Minimum individual rule score 50%. This is a reported suitability relationship, not a validated turbulence measurement. Both directional penalties are independent rule factors, not cumulative deductions from the final score.

No separate easterly penalty; investigate reported mountain wave, broad sink and reduced thermal consistency. No additional light-southerly penalty; light southerlies may favour thermal drift towards the box. Existing strong-southerly no-go retained.

Implementation detail: signed averaging before clipping matches the existing `_aloft` northerly convention (amended 2026-12-06: the actual-altitude cutoff approved on 2026-12-05 was removed, so no forecast height data is needed for this rule). Westerly uses all three original levels, since flow above preferred training altitude may influence terrain-related turbulence (hypothesis, not established). Verify missing levels/hours, model blending and coverage; no new missing-data default is approved. If a safe supported handling of missing inputs is unclear, stop and report for a decision rather than silently approximating or publishing. The existing strong-southerly no-go is independent and unchanged.

## Wind shear — deferred (TODO 33)

Exclude wind shear from the new baseline score for now. No numerical threshold or new measurement method is approved; the old unvalidated 15/35 km/h thresholds are not inherited. Earlier discussion of a shadow diagnostic does not require a new diagnostic build now: revisit shear once suitable station observations, model data and pilot feedback have been collected. Preserve existing available weather data. The current live rule remains unchanged until separately authorised replacement. Lack of a shear penalty does not imply smooth air or safe flying. Research speed/direction changes with height, vertical intervals, stability, turbulence mechanisms, vector metrics, maximum layer versus overall shear and forecast limitations before proposing a future rule.

## Flying window and hourly scoring

Proposed fixed daily scoring window for both XC and acro: 11:00–17:00 Victorian local time year-round initially. Live remains 11:00–16:00. No arbitrary shortening of acro. Apply the same agreed acro rules and thresholds to daily and hourly scoring rather than retaining separate old hourly caps. Hourly suitability is dynamic, including thermals and usable height. Launch suitability and airborne suitability are distinct; their relationship, detailed hourly presentation and safety handling require further investigation. Existing safety no-gos cannot be overridden by favourable hourly conditions.

Validate the XC window extension separately using the existing time-gated process before publication (TODO 30). XC already has no upper thermal-strength penalty; all other XC rules unchanged. Future seasonal XC window changes are not evidence of acro suitability; their relationship to acro remains unsettled.

**Amended 2026-12-06 (Fabian): shared XC and acro seasonal flying windows,** Victorian local time: summer 11:00-17:00, autumn 11:00-16:00, winter 12:00-14:00, spring 11:00-17:00, the same for XC and acro. Approved design decisions, **not implemented and not scientifically validated**; XC window validation (TODO 30) remains outstanding, and the live window is unchanged. The fixed 11:00-17:00 proposal and the remark about seasonal windows above are kept as history; how the TODO 30 test is re-specified for these windows is to be settled when the test is written.

## Protected safety limits

Keep existing rain zero at 1.0 mm, CAPE zero at 1,800 J/kg, and strong southerly no-go when existing 850 hPa wind calculation exceeds 25 km/h within 135–247°. No valley wind, thermal conditions, directional preference or learning may override existing safety no-gos. Front detection remains informational. Daily averages concealing hazardous periods and missing-data safety handling are separate investigations; preserve TODO 28. These checks do not establish safe flying.

## Eight follow-up approvals (2026-12-03)

1. Independently hand-set acro thresholds; no automatic XC refit inheritance.
2. Directional wind levels 900, 850 and 800 hPa.
3. Average northerly component, strongest westerly component across levels.
4. Linear interpolation of both directional wind penalties and northerly height adjustment.
5. Average hourly directional components for the day; individual hours for hourly scoring.
6. Same acro rules and thresholds daily and hourly.
7. Independent acro validation and shadow testing alongside current rules before publication; establish measurable acceptance criteria before fitting or replacing. (Historical decision superseded 2026-12-05: the new baseline will not need to outperform the old acro rules before first publication; future improvements still require evidence.)
8. Actual westerly component, no compass-direction weights; investigate targeted Mount Buffalo effects separately.

## Six further approvals (2026-12-05)

1. Wind shear initially excluded from new scoring; research deferred rather than inventing thresholds. The final decision below removes any requirement to build a shear diagnostic now.
2. Signed northerly/southerly average over original forecast levels at or below 2,000 m AMSL, clipped to nonnegative after averaging; exclude both components above that actual altitude for this rule only. Use metres in discussions; verify actual forecast heights before implementation. **[Superseded 2026-12-06: use the 900, 850 and 800 hPa levels, no 2,000 m AMSL cutoff, no height verification needed for it.]**
3. Strongest westerly component across all three original levels, without the 2,000 m restriction. **[2026-12-06: unchanged in effect; north/south and west now use the same three levels.]**
4. Collect acro-specific pilot ratings and International Gliding Commission (IGC) flight files throughout summer 2026–27, initially from Fabian himself.
5. Three independent 1–5 ratings using the agreed scale below; do not combine them into one target initially.
6. New rules are the first official acro baseline after implementation and regression testing; no pre-publication comparison against the old acro rules required. Archive old rules for reproducibility. Remove wind shear from new scoring for now and revisit with suitable station and model evidence. Retain all shared safety limits. Future improvements require evidence against the new baseline.

## Further research

Investigate wind shear and turbulence; Mount Buffalo westerly turbulence; northerly drift/height loss; easterly mountain wave and sink; gust–lull relationships and sustained launch wind; thermal width, consistency and frequency; seasonal/hourly windows; atmospheric stability and pressure patterns associated with smooth air; frontal timing, nearby thunderstorm development and rapid changes. Gather independent local pilot feedback, accounting for experience, wing class, discipline, units and selection bias.

## Summer validation and future learning (TODO 32)

Collect the three separate pilot ratings after flying sessions, alongside local IGC files throughout December 2026–February 2027. Start with the user's own consistent feedback; further pilots are desirable before generalising. Do not combine the three ratings into a single target for now.

| Rating | Climbing quality | Air smoothness | Training productivity |
|---|---|---|---|
| 1 | Very difficult | Very rough | Very poor |
| 2 | Difficult | Rough | Poor |
| 3 | Moderate | Acceptable | Moderate |
| 4 | Easy | Smooth | Good |
| 5 | Easy and consistent | Very smooth | Excellent |

Climbing quality means ease and consistency of reaching training height; air smoothness means smoothness and comfort for acro; productivity means useful training made possible by conditions. Recommended: record decisions not to fly and reasons, distinguish missing/unknown from poor flying, and retain forecast issue times and available observations. No-flight days are not automatically unflyable. Preserve day-ahead baseline predictions for evaluation. IGC-derived candidate measures include achievable height, repeatable climbs, drift, transit height loss and productive session duration; tracks alone cannot establish turbulence, preferences or safety. XC distance is not the primary acro outcome. Keep pilot identities and tracks private, local and git-ignored; no automatic XContest fetching. Avoid treating one pilot's preferences as universally applicable.

First publication: no requirement to outperform the archived old acro rules. The first new baseline is pilot-derived and scientifically unvalidated; regression testing is not evidence of predictive skill. Subsequent changes must be tested against this baseline with pre-fixed acro-specific outcome measures and acceptance criteria on matched unseen, time-gated day-ahead forecasts. Establish numerical acceptance criteria when suitable evidence exists, before fitting/judging a replacement. Keep rules hand-written until sufficient acro-specific evidence supports learning. Preserve raw data, frozen rules and benchmarks. No validation cadence or end-of-summer automatic switch is approved.

## Implementation dependencies (TODO 31)

Design decisions complete; implementation and operational verification outstanding. Static inspection confirms current `score_day` explicitly requires old acro gust, shear and strong-thermal settings, and `acro_window_score` applies separate caps. YAML-only change is insufficient. Resolve detailed scoring/coverage, missing-input behaviour and safety interactions before building or publishing; do not weaken existing safety checks. Version the new official baseline distinctly, archive old rule version, and plan regression tests for historical frozen rules, unchanged XC scores, exact boundaries, signed averaging over 900/850/800 hPa and west over the same three levels (height cutoff removed 2026-12-06), monotonic penalties, hourly/day scoring, preservation of shared no-gos, logging and rollback. Preserve current live rules until implementation/regression tests and separate publication authority. Keep 11:00–17:00 acro proposal distinct from XC window validation (TODO 30); no other XC changes. Wind shear research and summer empirical validation are separate tasks, not prerequisites to finalising the design. No code, logging, downloads, deployment, publication, benchmark rerun or build prompt authorised by this documentation checkpoint.
