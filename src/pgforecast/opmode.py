"""Operating mode of the daily job: 'forecasting' (everything, as before) or 'collection_only' (raw data collection only; no scoring,
corrections, predictions, Creo or forecast dashboard). Approved by Fabian 2026-12-06 (backend-first development).

Where it is set, strongest first:
  1. the GitHub variable OPERATING_MODE (Settings > Variables; the workflow passes it in as the env var OPERATING_MODE), no commit needed
  2. `operating_mode:` in sites/<site>.yaml
  3. neither set: 'forecasting' (the behaviour before this switch existed)
An unknown value never turns forecasting on: it falls back to 'collection_only' and says so."""

FORECASTING = "forecasting"
COLLECTION_ONLY = "collection_only"
MODES = (FORECASTING, COLLECTION_ONLY)


def _norm(v):
    return str(v).strip().lower().replace("-", "_").replace(" ", "_") if v is not None else ""


def resolve(cfg, env_value=None):
    """Returns (mode, reason). env_value = the OPERATING_MODE environment variable (None or '' = not set)."""
    for source, raw in (("OPERATING_MODE variable", env_value), ("operating_mode in the site file", (cfg or {}).get("operating_mode"))):
        v = _norm(raw)
        if not v: continue
        if v in MODES: return v, f"{source} = {v}"
        return COLLECTION_ONLY, f"{source} = {raw!r} is not one of {', '.join(MODES)}; staying in {COLLECTION_ONLY} for safety"
    return FORECASTING, "no operating mode set; default is forecasting"
