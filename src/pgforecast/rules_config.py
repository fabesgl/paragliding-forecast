"""Loads and checks a site's rule settings (sites/<site>/rules.yaml). Mistakes give a clear message naming the setting, not a crash later."""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]

def _num(r, path, f):
    cur = r
    for k in path:
        if not isinstance(cur, dict) or k not in cur: raise ValueError(f"{f}: missing setting '{'.'.join(path)}'")
        cur = cur[k]
    if isinstance(cur, bool) or not isinstance(cur, (int, float)): raise ValueError(f"{f}: '{'.'.join(path)}' must be a number, got {cur!r}")
    return cur

def validate(r, f="rules.yaml"):
    """Raises ValueError if a setting is missing, not a number, or on the wrong side of its limit."""
    if not (isinstance(r.get("version"), str) and r["version"].strip()): raise ValueError(f"{f}: missing setting 'version' (the rules version tag, e.g. v3_pilot_rules)")
    for d in ("direction", "shared", "xc", "acro", "acro_window", "fronts", "smoothing", "estimates", "ratings"):
        if not isinstance(r.get(d), dict): raise ValueError(f"{f}: missing section '{d}'")
    for k in ("launch_arc_deg", "unflyable_arc_deg"):
        a = r["direction"].get(k)
        if not (isinstance(a, list) and len(a) == 2 and all(isinstance(x, (int, float)) and 0 <= x <= 360 for x in a)): raise ValueError(f"{f}: direction.{k} must be [from, to] in degrees 0-360")
    for k in ("calm_below_kmh", "unflyable_min_850_kmh"): _num(r, ("direction", k), f)
    sl = r["direction"].get("southerly_launch")
    if not (isinstance(sl, dict) and isinstance(sl.get("arc_deg"), list) and len(sl["arc_deg"]) == 2 and all(isinstance(x, (int, float)) and 0 <= x <= 360 for x in sl["arc_deg"])): raise ValueError(f"{f}: direction.southerly_launch.arc_deg must be [from, to] in degrees 0-360")
    if _num(r, ("direction", "southerly_launch", "valley_wind_kmh_per_thermal_ms"), f) < 0: raise ValueError(f"{f}: direction.southerly_launch.valley_wind_kmh_per_thermal_ms must be 0 or more")
    if _num(r, ("direction", "southerly_launch", "fade_kmh"), f) <= 0: raise ValueError(f"{f}: direction.southerly_launch.fade_kmh must be above 0")
    ne = r["direction"].get("xc_ne_side")                                   # optional (rules-v5): XC-only reduction for the NNE-NE side of the launch arc
    if ne is not None:
        lo, hi, sc = (_num(r, ("direction", "xc_ne_side", k), f) for k in ("from_deg_above", "to_deg", "score"))
        if not 0 <= lo < hi <= 360: raise ValueError(f"{f}: direction.xc_ne_side needs 0 <= from_deg_above < to_deg <= 360")
        if not 0 <= sc <= 1: raise ValueError(f"{f}: direction.xc_ne_side.score must be from 0 to 1")
    bands = r["direction"].get("xc_bands")                                  # optional (v3.1): XC-only per-hour scores by wind direction, replacing launch_arc_deg for XC
    if bands is not None:
        if "xc_ne_side" in r["direction"]: raise ValueError(f"{f}: direction.xc_bands and direction.xc_ne_side cannot both be set")
        if not (isinstance(bands, list) and bands): raise ValueError(f"{f}: direction.xc_bands must be a list of {{from_deg, to_deg, score}}")
        for i, b in enumerate(bands):
            for k in ("from_deg", "to_deg", "score"):
                if not isinstance(b, dict) or isinstance(b.get(k), bool) or not isinstance(b.get(k), (int, float)): raise ValueError(f"{f}: direction.xc_bands[{i}].{k} must be a number")
            if not (0 <= b["from_deg"] <= 360 and 0 <= b["to_deg"] <= 360): raise ValueError(f"{f}: direction.xc_bands[{i}] degrees must be 0-360")
            if not 0 <= b["score"] <= 1: raise ValueError(f"{f}: direction.xc_bands[{i}].score must be from 0 to 1")
    x = r["xc"]                                                            # XC rules are optional one by one: only the sections present are scored
    for k in ("southerly_aloft", "launch_direction"):
        if k in x and not isinstance(x[k], bool): raise ValueError(f"{f}: xc.{k} must be true or false")
    if "cloud_base" in x and _num(r, ("xc", "cloud_base", "full_score_above_launch_m"), f) <= 0: raise ValueError(f"{f}: xc.cloud_base.full_score_above_launch_m must be above 0")
    if not any(k in x for k in ("launch_wind", "gusts", "wind_850", "ceiling", "sunshine", "thermals", "cloud_base")): raise ValueError(f"{f}: the xc section has no rules")
    if "thermals" in x and not isinstance(x["thermals"].get("uses_mixing_height") if isinstance(x["thermals"], dict) else None, bool):
        raise ValueError(f"{f}: xc.thermals.uses_mixing_height must be true or false")
    under = [("shared", "rain", "limit_mm", "zero_at_mm"), ("shared", "cape", "limit", "zero_at")] + [
        ("xc", b, "limit_kmh", "zero_at_kmh") for b in ("launch_wind", "gusts", "wind_850") if b in x] + [
        ("acro", "launch_wind", "limit_kmh", "zero_at_kmh"), ("acro", "gusts", "limit_kmh", "zero_at_kmh"), ("acro", "wind_850", "limit_kmh", "zero_at_kmh"),
        ("acro", "shear", "limit_kmh", "zero_at_kmh")]
    for a, b, lim, zero in under:                                       # "stay under": zero point must be higher than the limit
        l, z = _num(r, (a, b, lim), f), _num(r, (a, b, zero), f)
        if not z > l: raise ValueError(f"{f}: {a}.{b}.{zero} ({z}) must be higher than {lim} ({l})")
    for b, lim, zero in (("ceiling", "min_asl_m", "zero_at_asl_m"), ("sunshine", "min_wm2", "zero_at_wm2"), ("thermals", "min_ms", "zero_at_ms")):   # "stay over": zero point must be lower
        if b not in x: continue
        l, z = _num(r, ("xc", b, lim), f), _num(r, ("xc", b, zero), f)
        if not z < l: raise ValueError(f"{f}: xc.{b}.{zero} ({z}) must be lower than {lim} ({l})")
    a = r["acro"]
    lv = a.get("aloft", {}).get("levels_hpa") if isinstance(a.get("aloft"), dict) else None
    if not (isinstance(lv, list) and lv and all(isinstance(x, int) and 500 <= x <= 1000 for x in lv)): raise ValueError(f"{f}: acro.aloft.levels_hpa must be a list of pressure levels such as [900, 850, 800]")
    n = "acro", "northerly_aloft"
    nl, ns, mp, lo, hi, sh = (_num(r, (*n, k), f) for k in ("limit_kmh", "strong_kmh", "max_penalty", "low_climb_above_launch_m", "high_climb_above_launch_m", "penalty_share_when_high"))
    if not ns > nl: raise ValueError(f"{f}: acro.northerly_aloft.strong_kmh ({ns}) must be higher than limit_kmh ({nl})")
    if not 0 <= mp < 1: raise ValueError(f"{f}: acro.northerly_aloft.max_penalty must be from 0 up to (not including) 1, so it can never reach 0%")
    if not hi > lo: raise ValueError(f"{f}: acro.northerly_aloft.high_climb_above_launch_m ({hi}) must be higher than low_climb_above_launch_m ({lo})")
    if not 0 <= sh <= 1: raise ValueError(f"{f}: acro.northerly_aloft.penalty_share_when_high must be from 0 to 1")
    w = a.get("westerly_aloft", {}).get("weights") if isinstance(a.get("westerly_aloft"), dict) else None
    if not (isinstance(w, dict) and w and all(k in COMPASS16 and isinstance(v, (int, float)) and 0 <= v <= 1 for k, v in w.items())): raise ValueError(f"{f}: acro.westerly_aloft.weights must map compass points (N, NNE, ... NNW) to weights from 0 to 1")
    wl, wz, wf = (_num(r, ("acro", "westerly_aloft", k), f) for k in ("limit_kmh", "zero_at_kmh", "floor"))
    if not wz > wl: raise ValueError(f"{f}: acro.westerly_aloft.zero_at_kmh ({wz}) must be higher than limit_kmh ({wl})")
    tl, tz, tf = (_num(r, ("acro", "strong_thermals", k), f) for k in ("limit_ms", "zero_at_ms", "floor"))
    if not tz > tl: raise ValueError(f"{f}: acro.strong_thermals.zero_at_ms ({tz}) must be higher than limit_ms ({tl})")
    for nm, fl in (("westerly_aloft", wf), ("strong_thermals", tf)):
        if not 0 <= fl <= 1: raise ValueError(f"{f}: acro.{nm}.floor must be from 0 to 1")
    hm, hz = _num(r, ("acro", "height", "min_above_launch_m"), f), _num(r, ("acro", "height", "zero_at_above_launch_m"), f)
    if not hz < hm: raise ValueError(f"{f}: acro.height.zero_at_above_launch_m ({hz}) must be lower than min_above_launch_m ({hm})")
    for b, lim, zero in (("thermals", "min_ms", "zero_at_ms"), ("climb", "min_above_launch_m", "zero_at_above_launch_m")):
        l, z = _num(r, ("acro_window", b, lim), f), _num(r, ("acro_window", b, zero), f)
        if not z < l: raise ValueError(f"{f}: acro_window.{b}.{zero} ({z}) must be lower than {lim} ({l})")
    for k in ("window_h", "cold_drop_c", "warm_rise_c", "pressure_fall_hpa", "pressure_rise_hpa", "pre_frontal_max_h", "post_frontal_max_h"):
        if _num(r, ("fronts", k), f) <= 0: raise ValueError(f"{f}: fronts.{k} must be above 0")
    if r["fronts"]["window_h"] != int(r["fronts"]["window_h"]) or int(r["fronts"]["window_h"]) < 2: raise ValueError(f"{f}: fronts.window_h must be a whole number of hours, 2 or more")
    for k in ("cold_before_arc_deg", "cold_after_arc_deg", "warm_before_arc_deg", "warm_after_arc_deg"):
        a_ = r["fronts"].get(k)
        if not (isinstance(a_, list) and len(a_) == 2 and all(isinstance(x, (int, float)) and 0 <= x <= 360 for x in a_)): raise ValueError(f"{f}: fronts.{k} must be [from, to] in degrees 0-360")
    m = _num(r, ("smoothing", "full_score_margin"), f)
    if not 0 <= m < 1: raise ValueError(f"{f}: smoothing.full_score_margin must be from 0 up to (not including) 1")
    for k in ("cloud_base_m_per_degC", "thermal_heat_fraction", "thermal_climb_fraction", "thermal_depth_cap_m"):
        if _num(r, ("estimates", k), f) <= 0: raise ValueError(f"{f}: estimates.{k} must be above 0")
    g, mg, pd = (_num(r, ("ratings", k), f) for k in ("good_min_pct", "marginal_min_pct", "pulled_down_below"))
    if not 0 < mg < g <= 100: raise ValueError(f"{f}: ratings need 0 < marginal_min_pct < good_min_pct <= 100")
    if not 0 < pd <= 1: raise ValueError(f"{f}: ratings.pulled_down_below must be above 0 and at most 1")
    return r

def load_rules(site, root=None, file="rules.yaml"):
    """The site's live rules. file="rules_v3.yaml" loads the frozen hand-written set (rules-v3), used only by rules_build.py and the tests."""
    path = Path(root or ROOT) / "sites" / site / file
    if not path.exists(): raise FileNotFoundError(f"No rule settings for site '{site}': expected {path}")
    return validate(yaml.safe_load(path.read_text()), str(path))

def limits(rules):
    """The hard limits the (retired) AI second opinion must respect, read from the same settings the scoring uses. A rule missing from a discipline is left out."""
    g = lambda d: {k: rules[d][sec]["limit_kmh"] for k, sec in (("wind", "launch_wind"), ("gust", "gusts"), ("w850", "wind_850")) if sec in rules[d]}
    return {"xc": g("xc"), "acro": g("acro"), "rain_mm": rules["shared"]["rain"]["limit_mm"]}
