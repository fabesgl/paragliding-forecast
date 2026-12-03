# Mystic — new hand-written acro rules (TODO 29)

**Decision record: 2026-12-03. Approved provisional design; NOT implemented or validated.** Based on the supplied local acro pilot interview decision record and Fabian's eight follow-up approvals in Strategy & Planning. Live baseline verified at `cc6d5ed3884de4741171f5e5311d8e1984c69ccf`: `v3.1_pilot_rules`, fixed 11:00–16:00 Victorian local time. This design supersedes conflicting 2026-12-01 v3.2 proposals in `design/monthly_refit.md`. TODO 25 remains the main priority; TODO 15 remaining parts and TODO 26 stay on hold.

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

Use 900, 850 and 800 hPa (approximate, varying geometric heights). Per hour, average northerly components across levels and use the strongest westerly component across levels. Use actual westerly component, without the old WSW/W/WNW compass weighting. Average each resulting hourly component across the daily scoring window; use individual hour values for hourly scores.

### Northerly

Reported effect: drift towards the hill, increased height loss reaching the box and drift within it.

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

Implementation detail: current `_aloft` averages signed wind vectors before clipping the northerly component to nonnegative. Confirm the signed-versus-clipped averaging convention against the approved wording before coding if mixed north/south layers differ. Verify missing levels/hours, model blending and coverage; no new missing-data default approved.

## Wind shear — research pending

Independent acro-specific rule agreed in principle for speed and direction changes with height. Meteorology & Scientific Research investigation assigned, as reported in the handover: mechanisms relating shear, stability and turbulence; relevant heights and intervals; vector calculations; maximum layer shear versus overall difference; forecast vertical resolution and limitations; evidence for numerical thresholds. No method or numerical threshold approved. Do not inherit old shear settings as a new-design decision.

## Flying window and hourly scoring

Proposed fixed daily scoring window for both XC and acro: 11:00–17:00 Victorian local time year-round initially. Live remains 11:00–16:00. No arbitrary shortening of acro. Apply the same agreed acro rules and thresholds to daily and hourly scoring rather than retaining separate old hourly caps. Hourly suitability is dynamic, including thermals and usable height. Launch suitability and airborne suitability are distinct; their relationship, detailed hourly presentation and safety handling require further investigation. Existing safety no-gos cannot be overridden by favourable hourly conditions.

Validate the XC window extension separately using the existing time-gated process before publication (TODO 30). XC already has no upper thermal-strength penalty; all other XC rules unchanged. Future seasonal XC window changes are not evidence of acro suitability; their relationship to acro remains unsettled.

## Protected safety limits

Keep existing rain zero at 1.0 mm, CAPE zero at 1,800 J/kg, and strong southerly no-go when existing 850 hPa wind calculation exceeds 25 km/h within 135–247°. No valley wind, thermal conditions, directional preference or learning may override existing safety no-gos. Front detection remains informational. Daily averages concealing hazardous periods and missing-data safety handling are separate investigations; preserve TODO 28. These checks do not establish safe flying.

## Eight follow-up approvals (2026-12-03)

1. Independently hand-set acro thresholds; no automatic XC refit inheritance.
2. Directional wind levels 900, 850 and 800 hPa.
3. Average northerly component, strongest westerly component across levels.
4. Linear interpolation of both directional wind penalties and northerly height adjustment.
5. Average hourly directional components for the day; individual hours for hourly scoring.
6. Same acro rules and thresholds daily and hourly.
7. Independent acro validation and shadow testing alongside current rules before publication; establish measurable acceptance criteria before fitting or replacing.
8. Actual westerly component, no compass-direction weights; investigate targeted Mount Buffalo effects separately.

## Further research

Investigate wind shear and turbulence; Mount Buffalo westerly turbulence; northerly drift/height loss; easterly mountain wave and sink; gust–lull relationships and sustained launch wind; thermal width, consistency and frequency; seasonal/hourly windows; atmospheric stability and pressure patterns associated with smooth air; frontal timing, nearby thunderstorm development and rapid changes. Gather independent local pilot feedback, accounting for experience, wing class, discipline, units and selection bias.

## Validation and future learning

Retain time-gated day-ahead validation as primary predictive evidence. Establish acro-specific outcome measures and acceptance criteria before fitting or replacing rules. Shadow test beside existing rules without publishing candidate scores. Evaluate pilot-reported flying quality and air smoothness, repeatable climbs, achieved height, thermal drift, height lost reaching the acro box, productive session duration. Do not use XC distance as the primary acro outcome. Tracks alone cannot establish turbulence, preferences or safety; no flights does not prove unflyability. Pilot identities and tracks stay private, local and git-ignored. No automatic XContest fetching. Keep acro hand-written until sufficient evidence. Preserve raw data, frozen rules and benchmarks; compare matched unseen days using only information available at prediction cutoff.

## Implementation dependencies

Static inspection confirms current `score_day` explicitly requires old acro gust, shear and strong-thermal settings, and `acro_window_score` applies separate caps. YAML-only change is insufficient. Resolve shear, detailed scoring/coverage and acceptance criteria before implementation approval. Candidate version, tests for old frozen rules, unchanged XC scores, exact boundaries, monotonic penalties, hourly/day scoring, safety no-go preservation and rollback must be planned. Test XC window change separately. No code, logging, downloads, deployment, publication, benchmark rerun or build prompt authorised by this documentation checkpoint.
