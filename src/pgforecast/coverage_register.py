"""Central, version-controlled register of provider-specific coverage expectations for the Open-Meteo seamless models we collect (Stage 2, approved 2026-12-06).

WHAT IT IS: what we currently EXPECT each model to return for each requested variable (available / unavailable) and its unit, with the evidence behind every expectation.
WHAT IT IS NOT: a statement that anything is permanently unsupported. `permanence` is "not established" for every unavailable variable. Nothing edits this file automatically:
the monitor (covmonitor.py) only FLAGS evidence for manual review. Changing an expectation is a manual, reviewed commit that bumps REGISTER_VERSION.

EVIDENCE CLASSES (documentation): documented_unavailable (the provider page says so) | documented_by_omission (the page's list for this feature does not include it) |
  not_listed (the page's hourly list does not include it) | listed_unconfirmed (the page lists it but the 0.25 product returns nothing) | not_stated.
EVIDENCE (observation): counts measured 2026-12-06/07 from local copies (forecast_archive, data/source_tables.sqlite) and the one Stage 1 live collection; every non-null count is 0.
Sources do not all cover every variable: hist/prev/single tables have no 900/800 hPa columns, so those variables rest on the 12-day archive alone."""
REGISTER_VERSION = "1"
DOCS_READ = "2026-12-06 (open-meteo.com/en/docs, /docs/ecmwf-api, /docs/dwd-api, /docs/gfs-api, read by a fetch of the public pages; no forecast request)"

# Units observed in the Stage 1 live collection (2026-12-06; identical for all three models and 7 points); Open-Meteo labels a variable it does not provide "undefined".
UNITS = {"wind_speed_10m": "km/h", "wind_direction_10m": "°", "wind_gusts_10m": "km/h", "wind_speed_850hPa": "km/h", "wind_direction_850hPa": "°", "wind_speed_900hPa": "km/h",
         "wind_direction_900hPa": "°", "wind_speed_800hPa": "km/h", "wind_direction_800hPa": "°", "wind_speed_700hPa": "km/h", "wind_direction_700hPa": "°", "temperature_2m": "°C",
         "dew_point_2m": "°C", "temperature_850hPa": "°C", "temperature_700hPa": "°C", "cloud_cover_low": "%", "cloud_cover_mid": "%", "cloud_cover_high": "%", "cape": "J/kg",
         "lifted_index": "", "convective_inhibition": "J/kg", "boundary_layer_height": "m", "shortwave_radiation": "W/m²", "precipitation": "mm", "pressure_msl": "hPa",
         "geopotential_height_900hPa": "m", "geopotential_height_850hPa": "m", "geopotential_height_800hPa": "m", "geopotential_height_700hPa": "m"}
UNIT_EXCEPTIONS = {   # what the live response said for the variables the model does not provide (the label is itself a provider signal)
    "ecmwf_ifs025": {v: "undefined" for v in ("wind_speed_900hPa", "wind_direction_900hPa", "wind_speed_800hPa", "wind_direction_800hPa", "lifted_index", "convective_inhibition",
                                              "boundary_layer_height", "geopotential_height_900hPa", "geopotential_height_800hPa")},
    "icon_seamless": {"lifted_index": "undefined", "boundary_layer_height": "undefined"},      # ICON convective_inhibition keeps its unit (J/kg) while every value is null: unresolved
}
_ARCH = ("forecast_archive: 47 collections 2026-11-25 to 2026-12-06 (3 models, 7 points), 0 non-null values; data/source_tables.sqlite src_forecast_archive 64,680 rows per model "
         "2026-11-24 to 2026-12-07, 0 non-null; Stage 1 live collection 2026-12-06 (7 points x 169 h), all null, unit 'undefined'")
ECMWF_HIST = ("src_forecast_hist 172,080 ecmwf_ifs025 rows 2024-02-03 to 2026-11-23: 0 non-null; src_forecast_prev 343,056 rows 2024-02-07 to 2026-11-23: 0 non-null; "
              "src_forecast_single 16,992 rows 2026-04-02 to 2026-11-26 (boundary_layer_height only): 0 non-null")
LEVEL = {"documentation": "documented_by_omission", "documentation_source": "ECMWF page: pressure levels listed 1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100, 50 hPa; "
         "no 900 or 800 hPa; 'Pressure-level data is available only from the 0.25 degree open-data models'", "observed": "only the 12-day archive and the live collection carry this variable: " + _ARCH,
         "status": "observed_short_history", "unresolved": "documentation does not state 900/800 hPa explicitly; history is 12 days"}
REGISTER = {
    "ecmwf_ifs025": {
        **{v: dict(LEVEL) for v in ("wind_speed_900hPa", "wind_direction_900hPa", "wind_speed_800hPa", "wind_direction_800hPa", "geopotential_height_900hPa", "geopotential_height_800hPa")},
        "boundary_layer_height": {"documentation": "documented_unavailable", "documentation_source": "ECMWF page: 'This option is only available for IFS HRES' (HRES is a different model, ecmwf_ifs)",
                                  "observed": ECMWF_HIST + "; " + _ARCH + "; the 9 km ecmwf_ifs rows do carry values (src_forecast_hist 133,133 non-null since 2024-09-01)", "status": "documented_and_observed",
                                  "unresolved": None},
        "lifted_index": {"documentation": "not_listed", "documentation_source": "not in the ECMWF page's hourly list", "observed": ECMWF_HIST + "; " + _ARCH, "status": "observed_docs_silent",
                         "unresolved": "documentation silent"},
        "convective_inhibition": {"documentation": "listed_unconfirmed", "documentation_source": "ECMWF page lists Convective Inhibition without a definition row; the 0.25 product returns nothing",
                                  "observed": ECMWF_HIST + "; " + _ARCH + "; ecmwf_ifs (9 km) has values since 2025-01-09", "status": "observed_docs_ambiguous",
                                  "unresolved": "documentation lists the variable but the 0.25 degree product has never returned a value here"}},
    "icon_seamless": {
        "lifted_index": {"documentation": "not_listed", "documentation_source": "not in the DWD page's hourly list", "observed": "src_forecast_hist 246,568 icon_seamless rows 2022-11-16 to 2026-11-22: 0 non-null; " + _ARCH,
                         "status": "observed_docs_silent", "unresolved": "documentation silent"},
        "convective_inhibition": {"documentation": "not_listed", "documentation_source": "not in the DWD page's hourly list (main docs list it only for ICON-D2 RUC)",
                                  "observed": "src_forecast_hist 246,568 rows: 0 non-null; " + _ARCH + "; live unit label stays 'J/kg' although every value is null", "status": "observed_docs_silent",
                                  "unresolved": "documentation silent; the unit label does not say 'undefined' like the other unavailable variables"},
        "boundary_layer_height": {"documentation": "not_listed", "documentation_source": "not in the DWD page's hourly list; the ECMWF page says boundary layer height is IFS HRES only",
                                  "observed": "src_forecast_hist 246,568 rows: 0 non-null; src_forecast_single 17,064 rows 2026-04-02 to 2026-11-26: 0 non-null; " + _ARCH, "status": "observed_docs_silent",
                                  "unresolved": "documentation silent"}},
    "gfs_seamless": {},
}

for _m in REGISTER.values():
    for _e in _m.values(): _e["expected"] = "unavailable"; _e["permanence"] = "not established"      # an expectation from evidence, never a proof

def unavailable_map():
    """{model: tuple of variables currently EXPECTED unavailable} (an expectation, not a proof; see module docstring)."""
    return {m: tuple(v) for m, v in ((m, REGISTER[m]) for m in REGISTER)}


def expected_unit(model, variable):
    """The unit the model's response is expected to give for the variable, or None if the register has none."""
    return UNIT_EXCEPTIONS.get(model, {}).get(variable, UNITS.get(variable))


def approved_unit(variable):
    """The only unit under which numbers for this variable may enter aligned data (the unit the variable carries when the provider supplies it), or None if none is approved.
    Different from expected_unit: a variable the model does not provide is expected to be LABELLED 'undefined'. A new unit is never accepted and nothing is converted here;
    changing this table is a manual, reviewed commit."""
    return UNITS.get(variable)


def expected_state(model, variable):
    return "absent" if variable in REGISTER.get(model, {}) else "available"
