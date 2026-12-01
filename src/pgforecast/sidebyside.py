"""Side-by-side logging of every rule set (TODO 18). Logging only: nothing here is shown or changes a live score.
Each rule set scores a day from exactly the inputs the live rules scored, combined the way the live XC % / acro % are combined."""
import csv, datetime as dt
from .rules import score_day
from .rules_config import load_rules

COLS = ["made_at_utc", "target_date", "lead_days", "rules_version", "xc_pct", "acro_pct", "n_models", "models"]

def score_set(rules, per_model_h, weighted_h, launch_height_m):
    """(xc, acro) for one rule set. weighted_h = the weighted blend's inputs when the live job publishes the weighted blend, else None:
    then, like the live job, each model is scored and the scores are averaged (rounded)."""
    if weighted_h is not None:
        s = score_day(weighted_h, rules, launch_height_m); return s["xc"], s["acro"]
    sc = [score_day(h, rules, launch_height_m) for h in per_model_h.values()]
    def avg(k):
        v = [p[k] for p in sc if p[k] is not None]; return round(sum(v) / len(v)) if v else None
    return avg("xc"), avg("acro")

def load_sets(site, files, live_rules, warn=print):
    """[(version, rules)]: the live rules first, then each logged file. A file that fails to load is skipped with a warning."""
    sets = [(live_rules["version"], live_rules)]
    for f in files or []:
        try:
            r = load_rules(site, file=f); sets.append((r["version"], r))
        except Exception as e: warn(f"side-by-side: {f} skipped ({type(e).__name__}: {e})")
    return sets

def rows(sets, day_inputs, launch_height_m, made_at, local_date, warn=print):
    """One row per day and rule set. day_inputs = {day: (per_model_h, weighted_h)}. A set that fails to score is skipped with a warning."""
    out = []
    for day, (per_model_h, weighted_h) in day_inputs.items():
        lead = (dt.date.fromisoformat(day) - local_date).days
        for version, rules in sets:
            try: xc, acro = score_set(rules, per_model_h, weighted_h, launch_height_m)
            except Exception as e: warn(f"side-by-side: {version} on {day} skipped ({type(e).__name__}: {e})"); continue
            out.append([made_at, day, lead, version, "" if xc is None else xc, "" if acro is None else acro, len(per_model_h), "+".join(per_model_h)])
    return out

def append(path, new_rows):
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.writer(f)
        if new: w.writerow(COLS)
        w.writerows(new_rows)
