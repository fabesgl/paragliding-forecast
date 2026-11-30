"""FreeFlightWx (Mystic station) CSV -> 10-minute averages. Pure functions; scripts/fetch_ffwx.py does the download and file handling.
The station's CSV (table.php?h=N&download=csv) lists a reading about every 11 s, newest first, in Victorian LOCAL time with the year included.
Units out: km/h, degrees, deg C, hPa (mean sea-level pressure). Timestamps out: UTC (and local for reading)."""
import datetime as dt
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from pgforecast import receta

MPH = 1.609344
FULL_MAX_GAP_S = 30      # a 10-minute row is "full" when its readings are at most this far apart (median); the station logs every ~11 s, long downloads are thinned to ~1 per 3-4 min
# Impossible-value limits for the RAW station readings (drop_impossible). DESIGN ASSUMPTIONS, set wide on purpose: they catch only physically impossible values, not unusual weather.
LIMITS = {"temp_c": (-15.0, 50.0), "dew_point_c": (-40.0, 40.0), "dew_above_temp_c": 1.0, "wind_kmh": (0.0, 250.0), "qnh_hpa": (930.0, 1080.0)}
RULE_NAMES = ("temp", "dew", "wind_range", "wind_max_lt_min", "qnh")
COLUMNS = ["time_utc", "time_local", "resolution", "n_readings", "wind_min_kmh", "wind_avg_kmh", "wind_max_kmh", "wind_dir_deg", "temp_c", "dew_point_c", "pressure_hpa"]


def local_to_utc(local_strings, tz=None):
    """Local clock strings ('YYYY-MM-DD HH:MM:SS') in the file's order, NEWEST FIRST -> UTC datetimes.
    The hour that repeats when daylight saving ends cannot be told apart by the clock alone: walking back from the newest reading, the clock first
    falls through the repeated hour (second pass, standard time), then jumps forward again into the first pass (daylight time)."""
    z = ZoneInfo(tz or receta.site().timezone); out = []; fold = 1; prev = None          # default: the Mystic site's zone (Receta)
    for s in local_strings:
        t = dt.datetime.fromisoformat(s)
        if prev is not None and t > prev + dt.timedelta(minutes=5): fold = 0 if _ambiguous(t, z) else fold   # clock jumped forward going back in time
        elif prev is not None and not _ambiguous(t, z): fold = 1
        prev = t
        out.append(t.replace(tzinfo=z, fold=fold if _ambiguous(t, z) else 0).astimezone(dt.timezone.utc))
    return out


def _ambiguous(t, z):
    return t.replace(tzinfo=z, fold=0).utcoffset() != t.replace(tzinfo=z, fold=1).utcoffset()


def ten_minute(csv_df, tz=None):
    """The raw station table -> one row per 10-minute bin (UTC bins; Melbourne's offset is a whole number of hours so they match local bins).
    Wind min/max = lowest/highest reading in the bin; wind avg = mean; direction = speed-weighted vector mean (plain circular mean when calm)."""
    d = csv_df.copy()
    d["t"] = pd.to_datetime(local_to_utc(d["Date_Time"].tolist(), tz))
    for c in ("Windspeedmph", "WindspeedmphMax", "WindspeedmphMin", "Winddir", "realQNH", "Tempc", "DewPoint"): d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["t"]); d["bin"] = d["t"].dt.floor("10min")
    rad = np.radians(d["Winddir"]); w = d["Windspeedmph"].fillna(0)
    d["u"], d["v"], d["su"], d["sv"] = w * np.sin(rad), w * np.cos(rad), np.sin(rad), np.cos(rad)
    g = d.groupby("bin")
    gap = d.sort_values("t").groupby("bin")["t"].apply(lambda x: x.diff().dt.total_seconds().median())     # NaN for a single reading
    out = pd.DataFrame({
        "n_readings": g.size(), "resolution": np.where(gap.reindex(g.size().index) <= FULL_MAX_GAP_S, "full", "thinned"),
        "wind_min_kmh": g["WindspeedmphMin"].min() * MPH, "wind_avg_kmh": g["Windspeedmph"].mean() * MPH, "wind_max_kmh": g["WindspeedmphMax"].max() * MPH,
        "temp_c": g["Tempc"].mean(), "dew_point_c": g["DewPoint"].mean(), "pressure_hpa": g["realQNH"].mean() / 100.0})
    u, v, su, sv = g["u"].sum(), g["v"].sum(), g["su"].sum(), g["sv"].sum()
    calm = np.hypot(u, v) < 1e-9
    out["wind_dir_deg"] = np.degrees(np.arctan2(np.where(calm, su, u), np.where(calm, sv, v))) % 360
    out = out.round({"wind_min_kmh": 1, "wind_avg_kmh": 1, "wind_max_kmh": 1, "wind_dir_deg": 0, "temp_c": 1, "dew_point_c": 1, "pressure_hpa": 1}).reset_index()
    z = ZoneInfo(tz or receta.site().timezone)
    out["time_utc"] = out["bin"].dt.strftime("%Y-%m-%dT%H:%MZ")
    out["time_local"] = [b.astimezone(z).strftime("%Y-%m-%d %H:%M") for b in out["bin"]]
    return out[COLUMNS]


def drop_impossible(raw):
    """The raw station table -> (copy with impossible values set to NaN, {rule: number of readings it dropped}). One reading at a time; never corrects, clips or guesses; other values of
    the reading stay. Rules: temp outside LIMITS; dew point outside its range or more than 1 deg above that reading's temperature (only compared when the temperature itself passed);
    any wind speed (mph in the table, limit in km/h) outside 0 to 250; Max below Min drops all three wind speeds; realQNH (Pa in the table) outside 930 to 1080 hPa. Winddir is checked in dir_bins()."""
    d = raw.copy(); n = {}
    for c in ("Windspeedmph", "WindspeedmphMax", "WindspeedmphMin", "realQNH", "Tempc", "DewPoint"): d[c] = pd.to_numeric(d[c], errors="coerce")
    lo, hi = LIMITS["temp_c"]; bad = d["Tempc"].notna() & ~d["Tempc"].between(lo, hi); n["temp"] = int(bad.sum()); d.loc[bad, "Tempc"] = np.nan
    lo, hi = LIMITS["dew_point_c"]; bad = d["DewPoint"].notna() & (~d["DewPoint"].between(lo, hi) | (d["DewPoint"] > d["Tempc"] + LIMITS["dew_above_temp_c"])); n["dew"] = int(bad.sum()); d.loc[bad, "DewPoint"] = np.nan
    w = ["Windspeedmph", "WindspeedmphMax", "WindspeedmphMin"]; lo, hi = LIMITS["wind_kmh"]
    out = pd.concat([d[c].notna() & ~(d[c] * MPH).between(lo, hi) for c in w], axis=1).any(axis=1)
    for c in w: d.loc[d[c].notna() & ~(d[c] * MPH).between(lo, hi), c] = np.nan
    n["wind_range"] = int(out.sum())
    swap = d["WindspeedmphMax"] < d["WindspeedmphMin"]; n["wind_max_lt_min"] = int(swap.sum()); d.loc[swap, w] = np.nan
    lo, hi = LIMITS["qnh_hpa"]; bad = d["realQNH"].notna() & ~(d["realQNH"] / 100.0).between(lo, hi); n["qnh"] = int(bad.sum()); d.loc[bad, "realQNH"] = np.nan
    return d, n


def dropped_line(n):
    """One log line with the counts only."""
    return "Impossible-value check, readings dropped: " + ", ".join(f"{k} {n.get(k, 0)}" for k in RULE_NAMES) + "."


def with_resolution(df):
    """Saved files from before the resolution column existed: rows with few readings (under 20 per 10 minutes) are thinned."""
    if df is not None and "resolution" not in df.columns: df = df.assign(resolution=np.where(df["n_readings"] >= 20, "full", "thinned"))[COLUMNS]
    return df


def hours_to_request(last_utc, now_utc, max_hours=720):
    """Which h to ask the station for. last_utc: start of the newest saved 10-minute row (None = nothing saved). Under 24 h old -> 24 (full resolution).
    Otherwise the smallest whole number of hours that reaches back past that row, at most max_hours. Returns (hours, gap_lost): gap_lost is True when
    even max_hours does not reach it (readings in between are gone)."""
    if last_utc is None: return max_hours, False
    age_h = (now_utc - last_utc).total_seconds() / 3600
    if age_h < 24: return 24, False
    need = int(age_h) + 2                                  # a little margin so the newest saved row is re-covered
    return min(need, max_hours), need > max_hours


def merge(old, new):
    """Add new 10-minute rows to the saved ones. A bin already saved is kept unless the new copy has more readings (the newest bin is partial when downloaded)."""
    if old is None or old.empty: return new.sort_values("time_utc").reset_index(drop=True)
    both = pd.concat([old, new], ignore_index=True)
    both = both.sort_values(["time_utc", "n_readings"], ascending=[True, False]).drop_duplicates("time_utc", keep="first")
    return both.sort_values("time_utc").reset_index(drop=True)


# ---------------------------------------------------------------- Mystic station readings for the correction layer (observations/ffwx_1234.csv, BOM column layout)
EXPECT_COLUMNS = ["Date_Time", "Windspeedmph", "WindspeedmphMax", "WindspeedmphMin", "Winddir", "realQNH", "Tempc", "DewPoint"]     # what the station's CSV must have
BOM_COLS = ["obs_time_utc", "local_time", "air_temp", "apparent_t", "dewpt", "rel_hum", "wind_dir", "wind_spd_kmh", "gust_kmh", "press_qnh", "press_msl", "rain_trace", "cloud", "vis_km"]   # same as collect_bom.py


def _num(x): return "" if x is None or pd.isna(x) else str(float(x))


COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]     # the BOM files' wind_dir words (16 points, no "CALM" written here)


def compass(deg):
    """Degrees -> the BOM's 16-point word (N = 348.75 to 11.25). Empty string for a missing value."""
    return "" if deg is None or pd.isna(deg) else COMPASS16[int(((float(deg) % 360) + 11.25) // 22.5) % 16]


def dir_bins(csv_df, tz=None):
    """The raw station table -> set of time_utc bin labels (same labels as ten_minute()) with at least one valid Winddir reading (0 to 360). ten_minute() gives 0 deg for a bin
    with none, which looks like a north wind; bom_rows() uses this set to leave wind_dir empty for those bins."""
    d = csv_df.copy(); d["t"] = pd.to_datetime(local_to_utc(d["Date_Time"].tolist(), tz)); d["dir"] = pd.to_numeric(d["Winddir"], errors="coerce")
    d = d[d["dir"].between(0, 360)]
    return set(d["t"].dt.floor("10min").dt.strftime("%Y-%m-%dT%H:%MZ"))


def bom_rows(ten, dir_valid=None):
    """ten_minute() output -> rows in the BOM column layout, as dicts. ONLY resolution = full rows (thinned rows average a handful of readings: unreliable for wind average and
    direction as well as gusts). The first and last 10-minute bins of a download are partial by construction (the window starts and ends mid-bin), so they are left out; the next
    run's 24 h window re-covers them. obs_time_utc = bin start, with seconds. local_time = BOM style YYYYMMDDHHMMSS. wind_spd_kmh = 10-minute mean, gust_kmh = highest reading, press_qnh =
    the station's pressure (hPa, as the page gives it; NOT converted to mean sea level). wind_dir = ten_minute()'s vector-mean direction as the BOM's 16-point word (compass()); left empty
    when the bin has no valid direction reading (`dir_valid` = dir_bins() of the raw table; None = unknown, so empty) and when the 10-minute mean wind is 0 (the BOM files write CALM only
    at speed 0, but no threshold is stated anywhere, so calm bins stay empty rather than guessed). Every other column stays empty (press_msl too)."""
    t = ten.sort_values("time_utc").reset_index(drop=True)
    t = t.iloc[1:-1] if len(t) >= 3 else t.iloc[0:0]
    out = []
    for r in t[t["resolution"] == "full"].itertuples():
        row = {c: "" for c in BOM_COLS}
        row.update(obs_time_utc=r.time_utc.replace("Z", ":00Z"), local_time=r.time_local.replace("-", "").replace(" ", "").replace(":", "") + "00",
                   air_temp=_num(r.temp_c), dewpt=_num(r.dew_point_c), wind_dir=compass(r.wind_dir_deg) if dir_valid is not None and r.time_utc in dir_valid and not pd.isna(r.wind_avg_kmh) and not r.wind_avg_kmh == 0 else "",
                   wind_spd_kmh=_num(r.wind_avg_kmh), gust_kmh=_num(r.wind_max_kmh), press_qnh=_num(r.pressure_hpa))
        out.append(row)
    return out


def append_new(existing, rows):
    """existing: {obs_time_utc: row}. Adds the rows whose time is not saved yet (a saved row is never changed). Returns the number added."""
    n = 0
    for r in rows:
        if r["obs_time_utc"] not in existing: existing[r["obs_time_utc"]] = r; n += 1
    return n
