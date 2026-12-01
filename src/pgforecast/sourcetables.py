"""Time-stamped source tables (stage 1 of the plan: raw data -> SOURCE TABLES -> Receta -> ...).

One table per raw source in `data/source_tables.sqlite` (local, git-ignored; same engine as the other databases). The collectors keep writing to the
original files; the `src_` tables are COPIES of them, re-shaped only by adding time stamps. Raw stays raw: no daily aggregation, no window filtering,
no scores, no bias correction.

Time stamps (ISO text, always UTC, written `YYYY-MM-DDTHH:MM:SSZ`; the loaders return them as timezone-aware UTC):
  valid_time_utc     when the weather / observation / flight happened (every row; NOT NULL)
  issue_time_utc     forecast tables only: the model run time, as the source carries it. Never estimated: NULL when the source does not carry it.
  retrieved_at_utc   when we fetched or stored it, where the data says so; otherwise NULL.

Tiers: regional = forecast tables and BARRA; micro = BOM observations, FreeFlightWx, flights, thermals; macro = none yet (ERA5 comes later).

`build()` is incremental and safe to rerun (see each builder). The loaders (`forecast_hist`, `xcontest_rows`, `barra_months`, ...) first check that the
table they read is up to date with its original and raise `StaleSourceError` (message: run scripts/build_source_tables.py) when it is behind.
Pure standard library for building (BARRA index needs xarray); the loaders need pandas.
"""
import csv, datetime as dt, glob, gzip, hashlib, json, re, sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo
from pgforecast import receta

DEFAULT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_NAME = "source_tables.sqlite"
ARCHIVE_TZ = receta.site("bright").timezone   # scripts/daily_forecast.py asks Open-Meteo for hourly times in the site zone (Receta), so forecast_archive times are local strings
ARCHIVE_MODELS = ["gfs_seamless", "ecmwf_ifs025", "icon_seamless", "bom_access_global"]   # source tables are raw copies: all four models stay, ACCESS-G unread (receta.MODELS_DAILY has three)
RUN_KEYS = {table: log for log, table in receta.RUN_LOG_NAMES.items()}     # archive model -> name in model_runs (ACCESS-G has no run record; map in Receta)
SINGLE_POINT = "mystic_launch"                # scripts/fetch_single_runs.py fetches Mystic only
TIERS = {"src_forecast_hist": "regional", "src_forecast_prev": "regional", "src_forecast_archive": "regional", "src_forecast_single": "regional",
         "src_reanalysis_barra_index": "regional", "src_obs_bom": "micro", "src_obs_ffwx": "micro", "src_obs_ffwx_raw": "micro", "src_obs_ffwx_conflicts": "micro",
         "src_flight_xcontest": "micro", "src_flight_igc": "micro", "src_thermal_igc": "micro"}
FC_KEYS = ("source", "lead_days", "point_key", "model", "time_utc")
ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
STAMP_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
BARRA_RE = re.compile(r"^(?P<box>.+?)__(?P<var>.+?)__(?P<ym>\d{6})\.nc$")


class StaleSourceError(RuntimeError):
    """A src_ table is missing or behind its original file."""


# ---------------------------------------------------------------- time helpers (pure)
def iso_z(t):
    """datetime (aware or naive UTC) -> 'YYYY-MM-DDTHH:MM:SSZ'."""
    if t.tzinfo is not None: t = t.astimezone(dt.UTC)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_stamp(s):
    """Any ISO-ish UTC stamp ('2026-11-27T18:00Z', '2026-11-28T02:58:16.614093+00:00', '2026-11-28T02:58:16Z') -> 'YYYY-MM-DDTHH:MM:SSZ'. Sub-second part is dropped."""
    if s is None or str(s).strip() == "": return None
    s = str(s).strip()
    if s.endswith("Z"): s = s[:-1] + "+00:00"
    t = dt.datetime.fromisoformat(s)
    if t.tzinfo is None: t = t.replace(tzinfo=dt.UTC)
    return iso_z(t)


def offset_minutes(s):
    """'UTC+11:00', '+1000', '-0600', '+0530' -> minutes east of UTC."""
    m = re.match(r"^(?:UTC)?([+-])(\d{2}):?(\d{2})$", str(s).strip())
    if not m: raise ValueError(f"bad UTC offset {s!r}")
    return (1 if m.group(1) == "+" else -1) * (int(m.group(2)) * 60 + int(m.group(3)))


def local_to_utc(date, hhmm, offset):
    """Local date 'YYYY-MM-DD' + 'HH:MM[:SS]' + the stored UTC offset -> 'YYYY-MM-DDTHH:MM:SSZ' (None if date or time is missing)."""
    if not date or not hhmm: return None
    hhmm = str(hhmm); hhmm = hhmm if len(hhmm) > 5 else hhmm + ":00"
    t = dt.datetime.fromisoformat(f"{date}T{hhmm}") - dt.timedelta(minutes=offset_minutes(offset))
    return iso_z(t.replace(tzinfo=dt.UTC))


def local_hours_to_utc(stamps, tz=ARCHIVE_TZ):
    """A run of consecutive HOURLY local-time strings ('YYYY-MM-DDTHH:MM', as Open-Meteo returns them for a named time zone) -> UTC stamps.
    The first string is localised once; every later hour is the previous one plus one real hour, so the repeated hour when daylight saving ends and the missing
    hour when it starts need no guessing. Each result is converted back to local time and must reproduce the original string, otherwise ValueError (never a silent mis-stamp)."""
    if not stamps: return []
    zone = ZoneInfo(tz); start = dt.datetime.fromisoformat(stamps[0]).replace(tzinfo=zone).astimezone(dt.UTC); out = []
    for i, s in enumerate(stamps):
        u = start + dt.timedelta(hours=i)
        if u.astimezone(zone).strftime("%Y-%m-%dT%H:%M") != s[:16]: raise ValueError(f"hour {i}: {s!r} is not {u.astimezone(zone):%Y-%m-%dT%H:%M} local; the series is not consecutive hourly")
        out.append(iso_z(u))
    return out


def _sha(obj): return hashlib.sha1(repr(obj).encode()).hexdigest()
def _file_sha(path): return hashlib.sha1(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- paths
class Paths:
    def __init__(self, root=None):
        self.root = Path(root) if root else DEFAULT_ROOT; d = self.root / "data"
        self.data = d; self.db = d / DB_NAME
        self.forecast = d / "forecast.sqlite"; self.single = d / "single_runs"; self.archive = self.root / "forecast_archive"; self.obs = self.root / "observations"
        self.ffwx = d / "ffwx" / "mystic.csv"; self.ffwx_hist = d / "ffwx" / "historic"; self.xcontest = d / "xcontest_flights.sqlite"; self.igc = d / "igc_flights.sqlite"; self.barra = d / "barra2"


def open_db(paths):
    paths.data.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(paths.db, timeout=60, isolation_level=None); con.execute("PRAGMA journal_mode=DELETE"); return con


def _ro(path): return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=60)


def _cols(con, table, schema="main"): return [r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})")]


def _ensure_cols(con, table, cols, sqltype="REAL"):
    have = set(_cols(con, table))
    for c in cols:
        if c not in have:
            if not ID_RE.match(c): raise ValueError(f"unsafe column name {c!r}")
            con.execute(f"ALTER TABLE {table} ADD COLUMN {c} {sqltype}")


# ---------------------------------------------------------------- fingerprints of the originals
def fp_forecast_db(p):
    c = _ro(p.forecast)
    try:
        parts = [c.execute("SELECT source, lead_days, count(*), min(time_utc), max(time_utc) FROM fc GROUP BY source, lead_days ORDER BY 1, 2").fetchall(),
                 c.execute("SELECT count(*), sum(n_rows), min(fetched_at_utc), max(fetched_at_utc) FROM fetch_log").fetchall()]
    finally: c.close()
    return _sha(parts)


def fp_dir_files(folder, pattern, with_mtime=False):
    out = []
    for f in sorted(Path(folder).glob(pattern)):
        s = f.stat(); out.append((f.name, s.st_size, s.st_mtime_ns) if with_mtime else (f.name, s.st_size))
    return _sha(out)


def fp_obs(p): return _sha([(f.name, _file_sha(f)) for f in sorted(p.obs.glob("*.csv"))])
def fp_ffwx(p): return _sha(_file_sha(p.ffwx)) if p.ffwx.exists() else _sha(None)
def fp_ffwx_raw(p):     # names, sizes and modification times only: hashing 2.6 GB on every freshness check would be too slow
    return _sha([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in sorted(p.ffwx_hist.glob("*.csv"))]) if p.ffwx_hist.exists() else _sha(None)
def fp_barra(p): return fp_dir_files(p.barra, "*.nc", with_mtime=True) if p.barra.exists() else _sha(None)


def fp_sqlite_tables(path, queries):
    if not Path(path).exists(): return _sha(None)
    c = _ro(path)
    try: return _sha([c.execute(q).fetchall() for q in queries])
    finally: c.close()


def fp_xcontest(p): return fp_sqlite_tables(p.xcontest, ["SELECT * FROM xc_flight ORDER BY rowid"])
def fp_igc(p): return fp_sqlite_tables(p.igc, ["SELECT * FROM igc_flight ORDER BY rowid", "SELECT * FROM igc_thermal ORDER BY rowid"])


FINGERPRINTS = {
    "src_forecast_hist": fp_forecast_db, "src_forecast_prev": fp_forecast_db,
    "src_forecast_archive": lambda p: fp_dir_files(p.archive, "*.json.gz") if p.archive.exists() else _sha(None),
    "src_forecast_single": lambda p: fp_dir_files(p.single, "*.json") if p.single.exists() else _sha(None),
    "src_reanalysis_barra_index": fp_barra, "src_obs_bom": fp_obs, "src_obs_ffwx": fp_ffwx, "src_obs_ffwx_raw": fp_ffwx_raw, "src_obs_ffwx_conflicts": fp_ffwx_raw,
    "src_flight_xcontest": fp_xcontest, "src_flight_igc": fp_igc, "src_thermal_igc": fp_igc}
ORIGINAL_OF = {"src_forecast_hist": "data/forecast.sqlite", "src_forecast_prev": "data/forecast.sqlite", "src_forecast_archive": "forecast_archive/", "src_forecast_single": "data/single_runs/",
               "src_reanalysis_barra_index": "data/barra2/", "src_obs_bom": "observations/", "src_obs_ffwx": "data/ffwx/mystic.csv", "src_obs_ffwx_raw": "data/ffwx/historic/", "src_obs_ffwx_conflicts": "data/ffwx/historic/", "src_flight_xcontest": "data/xcontest_flights.sqlite",
               "src_flight_igc": "data/igc_flights.sqlite", "src_thermal_igc": "data/igc_flights.sqlite"}


def _meta_init(con):
    con.execute("CREATE TABLE IF NOT EXISTS src_meta (table_name TEXT PRIMARY KEY, fingerprint TEXT, built_at_utc TEXT, n_rows INTEGER, valid_min TEXT, valid_max TEXT)")


def _set_meta(con, table, fp, valid_col="valid_time_utc"):
    n, lo, hi = con.execute(f"SELECT count(*), min({valid_col}), max({valid_col}) FROM {table}").fetchone()
    con.execute("INSERT OR REPLACE INTO src_meta VALUES (?,?,?,?,?,?)", (table, fp, iso_z(dt.datetime.now(dt.UTC)), n, lo, hi))


# ---------------------------------------------------------------- builders
def _fc_table_sql(name, keycols, valcols):
    cols = ", ".join(f"{c} REAL" for c in valcols)
    return (f"CREATE TABLE IF NOT EXISTS {name} (point_key TEXT NOT NULL, model TEXT NOT NULL, {'lead_days INTEGER NOT NULL, ' if 'lead_days' in keycols else ''}"
            f"valid_time_utc TEXT NOT NULL, issue_time_utc TEXT, retrieved_at_utc TEXT, {cols}, PRIMARY KEY ({', '.join(keycols)})) WITHOUT ROWID")


def build_forecast_fc(con, p, rebuild=False):
    """src_forecast_hist and src_forecast_prev from `fc` in forecast.sqlite, chunk by chunk (fetch_log = one 90-day download). Only chunks not yet copied (or fetched again) are read.
    issue_time_utc stays NULL: the Historical Forecast API stitches the first hours of each run and the Previous Runs API gives only 'N days earlier'; neither says which run.
    retrieved_at_utc = when the chunk the row came from was downloaded (fetch_log)."""
    if not p.forecast.exists(): return
    ro = _ro(p.forecast); vals = [c for c in _cols(ro, "fc") if c not in FC_KEYS]; chunks = ro.execute("SELECT source, lead_days, point_key, model, start_date, end_date, fetched_at_utc, n_rows FROM fetch_log ORDER BY fetched_at_utc, source, lead_days, point_key, model, start_date").fetchall(); ro.close()
    con.execute(_fc_table_sql("src_forecast_hist", ["point_key", "model", "valid_time_utc"], vals)); con.execute(_fc_table_sql("src_forecast_prev", ["lead_days", "point_key", "model", "valid_time_utc"], vals))
    _ensure_cols(con, "src_forecast_hist", vals); _ensure_cols(con, "src_forecast_prev", vals)
    con.execute("CREATE TABLE IF NOT EXISTS src_fc_chunk_done (source TEXT, lead_days INTEGER, point_key TEXT, model TEXT, start_date TEXT, end_date TEXT, fetched_at_utc TEXT, n_rows INTEGER, PRIMARY KEY (source, lead_days, point_key, model, start_date))")
    if rebuild:
        for t in ("src_forecast_hist", "src_forecast_prev", "src_fc_chunk_done"): con.execute(f"DELETE FROM {t}")
    done = {r[:5]: r for r in con.execute("SELECT * FROM src_fc_chunk_done")}; con.execute("ATTACH DATABASE ? AS orig", (f"file:{p.forecast}?mode=ro",))
    collist = ", ".join(vals); n_chunks = 0
    try:
        con.execute("BEGIN")
        for ch in chunks:
            if done.get(ch[:5]) == ch: continue
            source, lead, point, model, start, end, fetched, _ = ch; target = "src_forecast_hist" if source == "hist" else "src_forecast_prev"
            nxt = (dt.date.fromisoformat(end) + dt.timedelta(days=1)).isoformat()
            lead_col, lead_sel = ("lead_days, ", "lead_days, ") if target == "src_forecast_prev" else ("", "")
            con.execute(f"INSERT OR REPLACE INTO {target} (point_key, model, {lead_col}valid_time_utc, issue_time_utc, retrieved_at_utc, {collist}) "
                        f"SELECT point_key, model, {lead_sel}time_utc || ':00Z', NULL, ?, {collist} FROM orig.fc WHERE source=? AND lead_days=? AND point_key=? AND model=? AND time_utc>=? AND time_utc<?",
                        (norm_stamp(fetched), source, lead, point, model, start, nxt))
            con.execute("INSERT OR REPLACE INTO src_fc_chunk_done VALUES (?,?,?,?,?,?,?,?)", ch); n_chunks += 1
        # rows in fc that no fetch_log chunk covers (none expected): copy with retrieved_at NULL so the table always equals the original
        for source, target, extra in (("hist", "src_forecast_hist", ""), ("prev", "src_forecast_prev", "lead_days, ")):
            have = con.execute(f"SELECT count(*) FROM {target}").fetchone()[0]; want = con.execute("SELECT count(*) FROM orig.fc WHERE source=?", (source,)).fetchone()[0]
            if have != want:
                con.execute(f"INSERT OR IGNORE INTO {target} (point_key, model, {extra}valid_time_utc, issue_time_utc, retrieved_at_utc, {collist}) SELECT point_key, model, {extra}time_utc || ':00Z', NULL, NULL, {collist} FROM orig.fc WHERE source=?", (source,))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK"); raise
    finally: con.execute("DETACH DATABASE orig")
    return n_chunks


def _archive_rows(path):
    """Rows of one forecast_archive file: (point, model, valid, issue, {var: value}), plus the retrieved stamp. Pure."""
    with gzip.open(path) as fh: d = json.loads(fh.read())
    points = d["points"]; retrieved = norm_stamp(d.get("fetched_utc")); runs = d.get("model_runs") or {}; out = []; unknown = set()
    for point, resp in zip(points, d["response"]):
        h = resp["hourly"]; valid = local_hours_to_utc(h["time"]); per = {}
        for k, series in h.items():
            if k == "time": continue
            for m in ARCHIVE_MODELS:
                if k.endswith("_" + m): per.setdefault(m, {})[k[:-len(m) - 1]] = series; break
            else: unknown.add(k)
        for m, vs in per.items():
            run = (runs.get(RUN_KEYS.get(m)) or {}).get("run_init_utc"); issue = norm_stamp(run) if run else None
            for i, v in enumerate(valid):
                iss = issue if issue and v >= issue else None               # the file's hours before the run started come from no run we know: NULL, never guessed
                row = {var: s[i] for var, s in vs.items()}
                if all(x is None for x in row.values()): continue          # the model sent nothing for this hour: no row (a missing record is not data)
                out.append((point, m, v, iss, row))
    return retrieved, out, unknown


def build_forecast_archive(con, p, rebuild=False):
    """src_forecast_archive from forecast_archive/*.json.gz (raw, before bias correction). One row per (file, point, model, valid hour). retrieved_at = the file's fetched_utc.
    issue_time = the model run the job recorded in the file's model_runs (ECMWF 0.25, GFS, ICON), only for hours at or after that run's start (issue_time_source = 'model_runs');
    NULL (and issue_time_source NULL) where the file has no model_runs (older files), for ACCESS-G, and for the hours before the run started (the file starts at local midnight)."""
    con.execute("CREATE TABLE IF NOT EXISTS src_forecast_archive (archive_file TEXT NOT NULL, point_key TEXT NOT NULL, model TEXT NOT NULL, valid_time_utc TEXT NOT NULL, issue_time_utc TEXT, retrieved_at_utc TEXT, PRIMARY KEY (archive_file, point_key, model, valid_time_utc)) WITHOUT ROWID")
    if "issue_time_source" not in _cols(con, "src_forecast_archive"): rebuild = True        # table from before the issue-time fix: its issue times were wrong, copy it again
    _ensure_cols(con, "src_forecast_archive", ["issue_time_source"], "TEXT")
    con.execute("CREATE TABLE IF NOT EXISTS src_file_done (table_name TEXT, file TEXT, size INTEGER, PRIMARY KEY (table_name, file))")
    if rebuild: con.execute("DELETE FROM src_forecast_archive"); con.execute("DELETE FROM src_file_done WHERE table_name='src_forecast_archive'")
    done = dict(con.execute("SELECT file, size FROM src_file_done WHERE table_name='src_forecast_archive'")); bad = []
    for f in sorted(p.archive.glob("*.json.gz")) if p.archive.exists() else []:
        size = f.stat().st_size
        if done.get(f.name) == size: continue
        try: retrieved, rows, unknown = _archive_rows(f)
        except Exception as e: bad.append((f.name, str(e))); continue
        cols = sorted({k for r in rows for k in r[4]}); _ensure_cols(con, "src_forecast_archive", cols); con.execute("BEGIN")
        if unknown: bad.append((f.name, f"unrecognised keys left out: {sorted(unknown)[:5]}"))
        con.execute("DELETE FROM src_forecast_archive WHERE archive_file=?", (f.name,))
        if rows:
            con.executemany(f"INSERT INTO src_forecast_archive (archive_file, point_key, model, valid_time_utc, issue_time_utc, issue_time_source, retrieved_at_utc, {', '.join(cols)}) VALUES (?,?,?,?,?,?,?,{', '.join('?' * len(cols))})",
                            [(f.name, pt, m, v, iss, "model_runs" if iss else None, retrieved, *[r.get(c) for c in cols]) for pt, m, v, iss, r in rows])
        if not unknown: con.execute("INSERT OR REPLACE INTO src_file_done VALUES ('src_forecast_archive', ?, ?)", (f.name, size))      # a file with unrecognised keys is not 'done': it is read again (and fails again) until fixed
        con.execute("COMMIT")
    return bad


def build_forecast_single(con, p, rebuild=False):
    """src_forecast_single from data/single_runs/<run date>.json: the 00 UTC run of each day (Mystic; times are UTC). issue_time = the file's `run`. retrieved_at is not stored in the file: NULL."""
    con.execute("CREATE TABLE IF NOT EXISTS src_forecast_single (issue_time_utc TEXT NOT NULL, point_key TEXT NOT NULL, model TEXT NOT NULL, valid_time_utc TEXT NOT NULL, retrieved_at_utc TEXT, PRIMARY KEY (issue_time_utc, point_key, model, valid_time_utc))")
    if rebuild: con.execute("DELETE FROM src_forecast_single"); con.execute("DELETE FROM src_file_done WHERE table_name='src_forecast_single'")
    done = dict(con.execute("SELECT file, size FROM src_file_done WHERE table_name='src_forecast_single'")); bad = []
    for f in sorted(p.single.glob("*.json")) if p.single.exists() else []:
        size = f.stat().st_size
        if done.get(f.name) == size: continue
        try:
            j = json.loads(f.read_text()); h = j["hourly"]; issue = iso_z(dt.datetime.fromisoformat(j["run"]).replace(tzinfo=dt.UTC)); valid = [iso_z(dt.datetime.fromisoformat(t).replace(tzinfo=dt.UTC)) for t in h["time"]]
            per = {}
            for k, series in h.items():
                if k == "time": continue
                for m in ARCHIVE_MODELS:
                    if k.endswith("_" + m): per.setdefault(m, {})[k[:-len(m) - 1]] = series; break
        except Exception as e: bad.append((f.name, str(e))); continue
        for m, vs in per.items(): _ensure_cols(con, "src_forecast_single", vs.keys())
        con.execute("BEGIN"); con.execute("DELETE FROM src_forecast_single WHERE issue_time_utc=?", (issue,))
        for m, vs in per.items():
            cols = sorted(vs)
            con.executemany(f"INSERT INTO src_forecast_single (issue_time_utc, point_key, model, valid_time_utc, retrieved_at_utc, {', '.join(cols)}) VALUES (?,?,?,?,NULL,{', '.join('?' * len(cols))})",
                            [(issue, SINGLE_POINT, m, valid[i], *[vs[c][i] for c in cols]) for i in range(len(valid))])
        con.execute("INSERT OR REPLACE INTO src_file_done VALUES ('src_forecast_single', ?, ?)", (f.name, size)); con.execute("COMMIT")
    return bad


OBS_REAL = ["air_temp", "apparent_t", "dewpt", "rel_hum", "wind_spd_kmh", "gust_kmh", "press_qnh", "press_msl", "vis_km"]
OBS_TEXT = ["wind_dir", "rain_trace", "cloud"]


def _num(s):
    try: return float(s)
    except (TypeError, ValueError): return None            # '', '-' (BOM's "not reported") -> NULL


def build_obs_bom(con, p, rebuild=False):
    """src_obs_bom from observations/<station>.csv (committed; written by the GitHub job). valid_time_utc = obs_time_utc. local_time is dropped (it is the same instant). rain_trace, cloud, wind_dir stay text."""
    con.execute(f"CREATE TABLE IF NOT EXISTS src_obs_bom (station_id TEXT NOT NULL, valid_time_utc TEXT NOT NULL, retrieved_at_utc TEXT, {', '.join(c + ' REAL' for c in OBS_REAL)}, {', '.join(c + ' TEXT' for c in OBS_TEXT)}, PRIMARY KEY (station_id, valid_time_utc))")
    if rebuild: con.execute("DELETE FROM src_obs_bom")
    con.execute("BEGIN")
    for f in sorted(p.obs.glob("*.csv")) if p.obs.exists() else []:
        rows = []
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                v = norm_stamp(r["obs_time_utc"])
                if v: rows.append((f.stem, v, None, *[_num(r.get(c)) for c in OBS_REAL], *[r.get(c) for c in OBS_TEXT]))
        con.executemany(f"INSERT OR REPLACE INTO src_obs_bom VALUES (?,?,?,{','.join('?' * (len(OBS_REAL) + len(OBS_TEXT)))})", rows)
    con.execute("COMMIT")


FFWX_REAL = ["wind_min_kmh", "wind_avg_kmh", "wind_max_kmh", "wind_dir_deg", "temp_c", "dew_point_c", "pressure_hpa"]


def build_obs_ffwx(con, p, rebuild=False):
    """src_obs_ffwx from data/ffwx/mystic.csv (10-minute averages). `resolution` (full/thinned) is kept: thinned rows are unreliable for wind average and direction as well as gusts. A later full download replaces a thinned row (same key)."""
    con.execute(f"CREATE TABLE IF NOT EXISTS src_obs_ffwx (valid_time_utc TEXT PRIMARY KEY, retrieved_at_utc TEXT, time_local TEXT, resolution TEXT, n_readings INTEGER, {', '.join(c + ' REAL' for c in FFWX_REAL)})")
    if rebuild: con.execute("DELETE FROM src_obs_ffwx")
    if not p.ffwx.exists(): return
    rows = []
    with open(p.ffwx, newline="") as fh: src = list(csv.DictReader(fh))
    for r in src:
        v = norm_stamp(r["time_utc"])
        if v: rows.append((v, None, r["time_local"], r["resolution"], int(r["n_readings"]) if r.get("n_readings") not in (None, "") else None, *[_num(r.get(c)) for c in FFWX_REAL]))
    con.execute("BEGIN"); con.executemany(f"INSERT OR REPLACE INTO src_obs_ffwx VALUES (?,?,?,?,?,{','.join('?' * len(FFWX_REAL))})", rows); con.execute("COMMIT")


# ---------------------------------------------------------------- FreeFlightWx historic files (raw, every reading)
FFWX_RAW_VALUES = [("PowerOnIndex", "power_on_index"), ("Windspeedmph", "windspeed_mph"), ("WindspeedmphMax", "windspeed_mph_max"), ("WindspeedmphMin", "windspeed_mph_min"), ("Winddir", "winddir"),
                   ("QNH", "qnh"), ("Tempc", "tempc"), ("Humidity", "humidity"), ("Battery", "battery"), ("CSQ", "csq")]     # (column in the files, column here); all kept as received (wind in mph, QNH as given)
FFWX_RAW_STD = ["id", "time", "Station", "PowerOnIndex", "Windspeedmph", "WindspeedmphMax", "WindspeedmphMin", "Winddir", "QNH", "Tempc", "Humidity", "Battery", "TimeMillis", "CSQ"]   # layout of the file with no header row
FFWX_RAW_KNOWN = set(FFWX_RAW_STD) | {"TimeUTC"}
FFWX_PLACEHOLDER_TIME = "2021-02-04 12:25:10"     # fixed `time` text in the early rows of the header-less file (not a clock reading): stored as NULL
FFWX_RAW_CHUNK = 200_000
NOTES = {}                                          # group -> lines build() logs after the group is done (counts the build found)


def flag_clock_glitches(millis):
    """clock_suspect flags (0/1) for the TimeMillis values of ONE file in file order. A backwards step (a value below the last good reading) starts a glitch; every row is flagged
    until TimeMillis is back above that last good reading. Rows in a glitch never move the last good reading."""
    g = _GlitchFlagger(); return [g.step(ms) for ms in millis]


class _GlitchFlagger:
    def __init__(self): self.last_good = None; self.in_glitch = False
    def step(self, ms):
        if self.in_glitch and ms > self.last_good: self.in_glitch = False
        elif not self.in_glitch and self.last_good is not None and ms < self.last_good: self.in_glitch = True
        if self.in_glitch: return 1
        self.last_good = ms; return 0


def _ffwx_raw_rows(path, fid):
    """Yield (row tuple, None) per readable data row of one historic file, or (None, (line, reason)) for an unreadable one. Streams; never holds the file."""
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh); first = next(rd, None)
        if first is None: raise ValueError("empty file")
        headerless = first[0].strip().isdigit()
        if headerless:
            if len(first) != len(FFWX_RAW_STD): raise ValueError(f"no header row and {len(first)} fields (expected {len(FFWX_RAW_STD)})")
            header = FFWX_RAW_STD; pending = [first]; ln = 0
        else:
            header = [h.strip() for h in first]; pending = []; ln = 1
            if len(set(header)) != len(header) or set(header) - FFWX_RAW_KNOWN or {"id", "Station", "TimeMillis"} - set(header) or {v for v, _ in FFWX_RAW_VALUES} - set(header):
                raise ValueError(f"unrecognised header: {header}")
        ix = {h: i for i, h in enumerate(header)}; n = len(header); ti = ix.get("time"); ui = ix.get("TimeUTC"); vi = [ix[v] for v, _ in FFWX_RAW_VALUES]
        def gen():
            yield from pending
            yield from rd
        for r in gen():
            ln += 1
            try:
                if len(r) != n: raise ValueError(f"{len(r)} fields, expected {n}")
                ms = int(r[ix["TimeMillis"]]); rid = int(r[ix["id"]]); st = r[ix["Station"]].strip()
                if not st: raise ValueError("empty Station")
                if not 946684800000 <= ms <= 4102444800000: raise ValueError(f"TimeMillis {ms} outside 2000-2100")
                vals = [float(r[i]) for i in vi]
                vh = int.from_bytes(hashlib.blake2b("|".join(r[i] for i in vi).encode(), digest_size=7).digest(), "big")
                tt = r[ti] if ti is not None else None
                if tt is not None and headerless and tt == FFWX_PLACEHOLDER_TIME: tt = None
                if tt is not None and not tt.strip(): tt = None
                yield (fid, ln, st, ms, rid, vh, *vals, tt, r[ui] if ui is not None else None, None), None
            except Exception as e: yield None, (ln, f"{type(e).__name__}: {e}")


def build_obs_ffwx_raw(con, p, rebuild=False):
    """src_obs_ffwx_raw + src_obs_ffwx_conflicts from data/ffwx/historic/*.csv: every reading, raw (values as received, wind in mph). valid_time_utc comes from TimeMillis only (the `time`
    column is local in some files, UTC in others, a placeholder in one). Key (station, time_millis): exact duplicates (same station, TimeMillis and all ten values) are stored once; a key with
    different values goes to the conflicts table only. clock_suspect: see flag_clock_glitches (per file, file order; an exact duplicate is suspect if any copy was). Rebuilt whole every time."""
    vcols = [c for _, c in FFWX_RAW_VALUES]
    cols = f"station TEXT NOT NULL, time_millis INTEGER NOT NULL, valid_time_utc TEXT NOT NULL, id INTEGER, {', '.join(c + ' REAL' for c in vcols)}, time_text TEXT, time_utc_text TEXT, clock_suspect INTEGER NOT NULL, source_file TEXT NOT NULL"
    for t in ("src_obs_ffwx_raw", "src_obs_ffwx_conflicts"): con.execute(f"DROP TABLE IF EXISTS {t}")
    con.execute(f"CREATE TABLE src_obs_ffwx_raw ({cols}, PRIMARY KEY (station, time_millis))")
    con.execute(f"CREATE TABLE src_obs_ffwx_conflicts ({cols}, line_no INTEGER NOT NULL)")
    files = sorted(p.ffwx_hist.glob("*.csv")) if p.ffwx_hist.exists() else []
    if not files: return []
    stage_path = p.data / "_ffwx_stage.sqlite"; stage_path.unlink(missing_ok=True); problems = []
    # byte-identical copies are read once (the later name is recorded, not imported)
    seen = {}; use = []; skipped = []
    for f in files:
        key = (f.stat().st_size, _stream_sha(f))
        if key in seen: skipped.append(f"{f.name} is byte-identical to {seen[key]}: not imported")
        else: seen[key] = f.name; use.append(f)
    st = sqlite3.connect(stage_path, isolation_level=None); st.execute("PRAGMA journal_mode=OFF"); st.execute("PRAGMA synchronous=OFF")
    try:
        st.execute(f"CREATE TABLE stg (fid INT, ln INT, station TEXT, ms INT, id INT, vh INT, {', '.join(c + ' REAL' for c in vcols)}, time_text TEXT, time_utc_text TEXT, glitch INT)")
        st.execute("CREATE TABLE names (fid INT, name TEXT)"); st.executemany("INSERT INTO names VALUES (?,?)", [(i, f.name) for i, f in enumerate(use)])
        ph = ",".join("?" * (len(vcols) + 9))
        for fid, f in enumerate(use):
            buf = []; bad = []; nbad = 0; flagger = _GlitchFlagger(); st.execute("BEGIN")
            try:
                for row, err in _ffwx_raw_rows(f, fid):
                    if err:
                        nbad += 1
                        if len(bad) < 3: bad.append(err)
                        continue
                    buf.append(row[:-1] + (flagger.step(row[3]),))
                    if len(buf) >= FFWX_RAW_CHUNK: st.executemany(f"INSERT INTO stg VALUES ({ph})", buf); buf = []
                if buf: st.executemany(f"INSERT INTO stg VALUES ({ph})", buf)
            except Exception as e: problems.append(f"{f.name}: unreadable ({type(e).__name__}: {e})"); st.execute("ROLLBACK"); continue
            st.execute("COMMIT")
            if nbad: problems.append(f"{f.name}: {nbad:,} unreadable row(s), e.g. " + "; ".join(f"line {ln}: {why}" for ln, why in bad))
        if problems: return problems
        st.execute("CREATE INDEX stg_k ON stg(station, ms)")
        st.execute("CREATE TABLE agg AS SELECT station, ms, count(DISTINCT vh) nv, min(fid * 10000000000 + ln) pick, max(glitch) gl FROM stg GROUP BY station, ms")
        st.execute("CREATE UNIQUE INDEX agg_k ON agg(station, ms)")
        st.execute("ATTACH DATABASE ? AS dst", (str(p.db),))
        sel = "s.station, s.ms, strftime('%Y-%m-%dT%H:%M:%SZ', s.ms / 1000, 'unixepoch'), s.id, " + ", ".join("s." + c for c in vcols) + ", s.time_text, s.time_utc_text, "
        st.execute("BEGIN")
        st.execute(f"INSERT INTO dst.src_obs_ffwx_raw SELECT {sel} a.gl, n.name FROM stg s JOIN agg a ON a.station = s.station AND a.ms = s.ms AND a.pick = s.fid * 10000000000 + s.ln JOIN names n ON n.fid = s.fid WHERE a.nv = 1")
        st.execute(f"INSERT INTO dst.src_obs_ffwx_conflicts SELECT {sel} s.glitch, n.name, s.ln FROM stg s JOIN agg a ON a.station = s.station AND a.ms = s.ms JOIN names n ON n.fid = s.fid WHERE a.nv > 1")
        st.execute("COMMIT")
        notes = list(skipped)
        for station, rows, uniq, nconf, rconf, gl in st.execute("SELECT s.station, count(*), count(DISTINCT s.ms), (SELECT count(*) FROM agg a WHERE a.station = s.station AND a.nv > 1), "
                                                                "(SELECT sum(a.cnt) FROM (SELECT station, ms, count(*) cnt FROM stg g WHERE g.station = s.station GROUP BY ms HAVING count(DISTINCT vh) > 1) a), sum(s.glitch) FROM stg s GROUP BY s.station ORDER BY s.station").fetchall():
            kept = st.execute("SELECT count(*) FROM dst.src_obs_ffwx_raw WHERE station=?", (station,)).fetchone()[0]
            susp = st.execute("SELECT count(*) FROM dst.src_obs_ffwx_raw WHERE station=? AND clock_suspect=1", (station,)).fetchone()[0]
            notes.append(f"station {station}: {rows:,} rows read, {kept:,} stored, {rows - kept - (rconf or 0):,} exact duplicates removed, {nconf:,} conflicting keys ({rconf or 0:,} rows to src_obs_ffwx_conflicts), clock_suspect {susp:,}")
        NOTES["obs_ffwx_raw"] = notes
        st.execute("DETACH DATABASE dst")
    finally:
        st.close(); stage_path.unlink(missing_ok=True)
    return []


def _stream_sha(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 22), b""): h.update(b)
    return h.hexdigest()



def _copy_sqlite_table(con, src_path, table, newname, stamp_fn, extra_cols_sql, retrieved_fn=None, order="rowid"):
    """Replace `newname` by a copy of `table` in the original sqlite file: same columns in the same order, plus valid_time_utc and retrieved_at_utc. Rows without a computable valid time are skipped and returned."""
    ro = _ro(src_path); info = list(ro.execute(f"PRAGMA table_info({table})")); names = [r[1] for r in info]
    decl = ", ".join(f"{r[1]} {r[2] or ''}".strip() for r in info)
    rows = ro.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall(); ro.close()
    con.execute(f"DROP TABLE IF EXISTS {newname}")
    con.execute(f"CREATE TABLE {newname} ({decl}, valid_time_utc TEXT NOT NULL, retrieved_at_utc TEXT{extra_cols_sql})")
    ins = f"INSERT INTO {newname} ({', '.join(names)}, valid_time_utc, retrieved_at_utc) VALUES ({','.join('?' * (len(names) + 2))})"; skipped = []; batch = []
    for r in rows:
        d = dict(zip(names, r)); v = stamp_fn(d)
        if v is None: skipped.append(r[0]); continue
        batch.append((*r, v, retrieved_fn(d) if retrieved_fn else None))
    con.executemany(ins, batch); return skipped


def build_flight_xcontest(con, p, rebuild=False):
    """src_flight_xcontest: xc_flight with the same fields. valid_time_utc = take-off: local `date` + `start_time` minus the row's own `utc_offset`. retrieved_at is not stored: NULL.
    xc_month_status / xc_day_status (derived by the importer from page totals) are not copied; the loaders still read them from the original file."""
    if not p.xcontest.exists(): return []
    con.execute("BEGIN")
    skipped = _copy_sqlite_table(con, p.xcontest, "xc_flight", "src_flight_xcontest", lambda d: local_to_utc(d["date"], d["start_time"], d["utc_offset"]), "")
    con.execute("CREATE UNIQUE INDEX src_flight_xcontest_key ON src_flight_xcontest(flight_id)"); con.execute("CREATE INDEX src_flight_xcontest_valid ON src_flight_xcontest(valid_time_utc)"); con.execute("COMMIT")
    return skipped


def build_flight_igc(con, p, rebuild=False):
    """src_flight_igc / src_thermal_igc / view src_flight_igc_unique: igc_flight and igc_thermal with the same fields. valid_time_utc = take-off (local `date` + `launch_time` - `utc_offset`);
    a thermal's = the same date + its `local_time` (next day if the clock passed midnight after launch). retrieved_at = the flight's imported_utc. Tracks and pilot names never enter."""
    if not p.igc.exists(): return []
    con.execute("BEGIN"); con.execute("DROP VIEW IF EXISTS src_flight_igc_unique")
    skipped = _copy_sqlite_table(con, p.igc, "igc_flight", "src_flight_igc", lambda d: local_to_utc(d["date"], d["launch_time"], d["utc_offset"]), "", retrieved_fn=lambda d: norm_stamp(d["imported_utc"]) if d.get("imported_utc") else None)
    con.execute("CREATE UNIQUE INDEX src_flight_igc_key ON src_flight_igc(src_file)")
    flights = {r[0]: r[1:] for r in con.execute("SELECT src_file, date, launch_time, utc_offset, retrieved_at_utc FROM src_flight_igc")}

    def tstamp(d):
        f = flights.get(d["src_file"])
        if not f or not d["local_time"]: return None
        date, launch, off, _ = f; t = d["local_time"]
        day = dt.date.fromisoformat(date) + (dt.timedelta(days=1) if launch and t[:5] < launch[:5] else dt.timedelta(0))
        return local_to_utc(day.isoformat(), t, off)
    skipped_t = _copy_sqlite_table(con, p.igc, "igc_thermal", "src_thermal_igc", tstamp, "", retrieved_fn=lambda d: flights.get(d["src_file"], (None,) * 4)[3])
    con.execute("CREATE UNIQUE INDEX src_thermal_igc_key ON src_thermal_igc(src_file, n)")
    con.execute("""CREATE VIEW src_flight_igc_unique AS SELECT * FROM
      (SELECT *, ROW_NUMBER() OVER (PARTITION BY COALESCE(pilot_folder, pilot_hash), date, launch_time, CAST(duration_min AS INT) ORDER BY (src_file LIKE '%.gpx'), src_file) AS rn FROM src_flight_igc) WHERE rn = 1""")
    con.execute("COMMIT"); return skipped + skipped_t


def build_barra_index(con, p, rebuild=False):
    """src_reanalysis_barra_index: one row per BARRA-C2 NetCDF file (the files stay the source of record; choosing cells is Receta's job). valid_time_utc / valid_time_end_utc = the first and last
    time stamp in the file AS RECEIVED (hourly means are stamped HH:30). retrieved_at = the file's modification time (when we wrote it). Only new or changed files are opened."""
    con.execute("CREATE TABLE IF NOT EXISTS src_reanalysis_barra_index (box TEXT NOT NULL, variable TEXT NOT NULL, month TEXT NOT NULL, file TEXT NOT NULL, size_bytes INTEGER, mtime_ns INTEGER, "
                "valid_time_utc TEXT NOT NULL, valid_time_end_utc TEXT NOT NULL, n_times INTEGER, retrieved_at_utc TEXT, PRIMARY KEY (box, variable, month))")
    if rebuild: con.execute("DELETE FROM src_reanalysis_barra_index")
    have = {r[0]: r[1:] for r in con.execute("SELECT file, size_bytes, mtime_ns FROM src_reanalysis_barra_index")}; seen = set(); bad = []
    import xarray as xr
    con.execute("BEGIN")
    for f in sorted(p.barra.glob("*.nc")) if p.barra.exists() else []:
        m = BARRA_RE.match(f.name)
        if not m: bad.append((f.name, "name does not match <box>__<var>__YYYYMM.nc")); continue
        s = f.stat(); seen.add(f.name)
        if have.get(f.name) == (s.st_size, s.st_mtime_ns): continue
        try:
            with xr.open_dataset(f) as ds: t = ds["time"].values
            n = len(t); first = norm_stamp(str(t.min().astype("datetime64[s]")) + "Z"); last = norm_stamp(str(t.max().astype("datetime64[s]")) + "Z")
        except Exception as e: bad.append((f.name, str(e))); continue
        con.execute("INSERT OR REPLACE INTO src_reanalysis_barra_index VALUES (?,?,?,?,?,?,?,?,?,?)", (m["box"], m["var"], m["ym"], f.name, s.st_size, s.st_mtime_ns, first, last, n, iso_z(dt.datetime.fromtimestamp(s.st_mtime, dt.UTC))))
    for gone in set(have) - seen: con.execute("DELETE FROM src_reanalysis_barra_index WHERE file=?", (gone,))
    con.execute("COMMIT"); return bad


BUILDERS = [("forecast_db", ["src_forecast_hist", "src_forecast_prev"], build_forecast_fc), ("archive", ["src_forecast_archive"], build_forecast_archive),
            ("single", ["src_forecast_single"], build_forecast_single), ("obs_bom", ["src_obs_bom"], build_obs_bom), ("obs_ffwx", ["src_obs_ffwx"], build_obs_ffwx),
            ("obs_ffwx_raw", ["src_obs_ffwx_raw", "src_obs_ffwx_conflicts"], build_obs_ffwx_raw),
            ("xcontest", ["src_flight_xcontest"], build_flight_xcontest), ("igc", ["src_flight_igc", "src_thermal_igc"], build_flight_igc), ("barra", ["src_reanalysis_barra_index"], build_barra_index)]


def build(root=None, only=None, rebuild=False, log=print):
    """Bring every src_ table up to date with its original. Returns {group: problems}. A group whose original is unchanged since the last build is skipped (unless rebuild).
    A group that returns any problem (unreadable file, unrecognised keys, a flight or thermal with no computable valid time, a BARRA file with a wrong name) fails: its src_meta rows are removed, so the readers raise StaleSourceError.
    Callers must treat a non-empty problem list as a failure (build_source_tables.py exits non-zero and lists every item)."""
    p = Paths(root); con = open_db(p); _meta_init(con); problems = {}
    try:
        for group, tables, fn in BUILDERS:
            if only and group not in only and not set(only) & set(tables): continue
            fp = {t: FINGERPRINTS[t](p) for t in tables}; cur = {r[0]: r[1] for r in con.execute("SELECT table_name, fingerprint FROM src_meta")}
            if not rebuild and all(cur.get(t) == fp[t] for t in tables): log(f"  {group}: up to date"); continue
            log(f"  {group}: building ...")
            res = fn(con, p, rebuild=rebuild); res = res if isinstance(res, list) else []; problems[group] = res
            if res:      # any problem fails the group: its fingerprint is removed, so readers stop with StaleSourceError until a later build finds none
                con.execute(f"DELETE FROM src_meta WHERE table_name IN ({','.join('?' * len(tables))})", tables); con.commit()
                log(f"  {group}: FAILED ({len(res)} problems)"); continue
            for t in tables: _set_meta(con, t, fp[t], "valid_time_utc")
            log(f"  {group}: done")
            for note in NOTES.pop(group, []): log(f"    {note}")
    finally: con.close()
    return problems


# ---------------------------------------------------------------- checks and loaders
_fresh_cache = {}


def require_fresh(*tables, root=None):
    """Raise StaleSourceError unless each table exists and was built from the original as it is now. Checked once per table per process."""
    p = Paths(root)
    if not p.db.exists(): raise StaleSourceError(f"{p.db} does not exist. Run: python scripts/build_source_tables.py")
    con = sqlite3.connect(p.db, timeout=60)
    try:
        have = {r[0]: r[1] for r in con.execute("SELECT table_name, fingerprint FROM src_meta")} if con.execute("SELECT 1 FROM sqlite_master WHERE name='src_meta'").fetchone() else {}
    finally: con.close()
    for t in tables:
        key = (str(p.db), t)
        if _fresh_cache.get(key): continue
        if t not in have: raise StaleSourceError(f"Source table {t} has not been built. Run: python scripts/build_source_tables.py")
        now = FINGERPRINTS[t](p)
        if now != have[t]: raise StaleSourceError(f"Source table {t} is behind its original ({ORIGINAL_OF[t]} has changed since the last build). Run: python scripts/build_source_tables.py")
        _fresh_cache[key] = True


def forget_freshness(): _fresh_cache.clear()


def _read(root, tables, sql, params=()):
    require_fresh(*tables, root=root); con = sqlite3.connect(Paths(root).db, timeout=60)
    try: return con, con.execute(sql, params)
    except Exception: con.close(); raise


def read_rows(tables, sql, params=(), root=None):
    """Run `sql` on the source database after checking the named tables are fresh. Returns a list of tuples (same as sqlite3's fetchall)."""
    con, cur = _read(root, tables, sql, params)
    try: return cur.fetchall()
    finally: con.close()


def read_frame(tables, sql, params=(), root=None):
    """Same, as a pandas DataFrame. Columns named valid_time_utc / issue_time_utc / retrieved_at_utc / valid_time_end_utc come back timezone-aware UTC."""
    import pandas as pd
    require_fresh(*tables, root=root); con = sqlite3.connect(Paths(root).db, timeout=60)
    try: df = pd.read_sql(sql, con, params=list(params))
    finally: con.close()
    for c in ("valid_time_utc", "issue_time_utc", "retrieved_at_utc", "valid_time_end_utc"):
        if c in df.columns: df[c] = pd.to_datetime(df[c], utc=True)
    return df


def naive(df, col="valid_time_utc"):
    """The hour as a naive UTC Timestamp series in the format the older scripts used (`time_utc`)."""
    import pandas as pd
    return pd.to_datetime(df[col].dt.strftime("%Y-%m-%dT%H:%M"))


def legacy(df):
    """A loader frame in the shape the older scripts read from `fc`: the stamp columns are replaced by `time_utc` (naive UTC Timestamp) in the place of `valid_time_utc`."""
    cols = [("time_utc" if c == "valid_time_utc" else c) for c in df.columns if c not in ("issue_time_utc", "retrieved_at_utc")]
    out = df.copy(); out["time_utc"] = naive(df); return out[cols]


def forecast_hist(point_key, models, cols, since=None, root=None):
    """Raw Historical-Forecast rows for one point: model, valid_time_utc, issue_time_utc (NULL), retrieved_at_utc, <cols>. Ordered by model then time. `since` = 'YYYY-MM-DD' (valid time >= it)."""
    q = f"SELECT model, valid_time_utc, issue_time_utc, retrieved_at_utc, {','.join(cols)} FROM src_forecast_hist WHERE point_key=? AND model IN ({','.join('?' * len(models))})"
    prm = [point_key, *models]
    if since: q += " AND valid_time_utc>=?"; prm.append(since)
    return read_frame(["src_forecast_hist"], q + " ORDER BY model, valid_time_utc", prm, root)


def forecast_prev(lead, point_key, models, cols, since=None, root=None):
    q = f"SELECT model, valid_time_utc, issue_time_utc, retrieved_at_utc, {','.join(cols)} FROM src_forecast_prev WHERE lead_days=? AND point_key=? AND model IN ({','.join('?' * len(models))})"
    prm = [lead, point_key, *models]
    if since: q += " AND valid_time_utc>=?"; prm.append(since)
    return read_frame(["src_forecast_prev"], q + " ORDER BY model, valid_time_utc", prm, root)


def forecast_all(cols, point_keys=None, root=None):
    """Every hist and prev row (as the old `SELECT ... FROM fc`): source, lead_days, point_key, model, valid_time_utc, <cols>, in the original table's key order."""
    import pandas as pd
    where = f" WHERE point_key IN ({','.join('?' * len(point_keys))})" if point_keys else ""; prm = list(point_keys or [])
    h = read_frame(["src_forecast_hist"], f"SELECT 'hist' AS source, 0 AS lead_days, point_key, model, valid_time_utc, {','.join(cols)} FROM src_forecast_hist{where} ORDER BY point_key, model, valid_time_utc", prm, root)
    v = read_frame(["src_forecast_prev"], f"SELECT 'prev' AS source, lead_days, point_key, model, valid_time_utc, {','.join(cols)} FROM src_forecast_prev{where} ORDER BY lead_days, point_key, model, valid_time_utc", prm, root)
    return pd.concat([h, v], ignore_index=True)


def forecast_single(models, cols, point_key=SINGLE_POINT, root=None):
    """Single Runs rows: issue_time_utc (the 00 UTC run), model, valid_time_utc, <cols>."""
    q = f"SELECT issue_time_utc, model, valid_time_utc, {','.join(cols)} FROM src_forecast_single WHERE point_key=? AND model IN ({','.join('?' * len(models))}) ORDER BY issue_time_utc, model, valid_time_utc"
    return read_frame(["src_forecast_single"], q, [point_key, *models], root)


def xcontest_rows(sql, params=(), root=None):
    """Run `sql` against src_flight_xcontest (use that table name)."""
    return read_rows(["src_flight_xcontest"], sql, params, root)


def xcontest_status(site, root=None):
    """(day_status {date: status}, complete_months {month}) from the original's xc_day_status / xc_month_status. These are the importer's own derived tables; they live in the same file the flight table
    is copied from, so the freshness check on src_flight_xcontest covers them."""
    p = Paths(root); require_fresh("src_flight_xcontest", root=root); c = _ro(p.xcontest)
    try:
        status = dict(c.execute("SELECT date, status FROM xc_day_status WHERE site=?", (site,)).fetchall())
        complete = {m for (m,) in c.execute("SELECT month FROM xc_month_status WHERE site=? AND complete=1", (site,))}
    finally: c.close()
    return status, complete


def igc_exists(root=None): return Paths(root).igc.exists()


def igc_rows(sql, params=(), root=None):
    """Run `sql` against src_flight_igc, src_flight_igc_unique and/or src_thermal_igc."""
    return read_rows(["src_flight_igc", "src_thermal_igc"], sql, params, root)


def barra_index(root=None, box=None, variable=None):
    q, prm = "SELECT * FROM src_reanalysis_barra_index WHERE 1=1", []
    if box: q += " AND box=?"; prm.append(box)
    if variable: q += " AND variable=?"; prm.append(variable)
    return read_frame(["src_reanalysis_barra_index"], q + " ORDER BY box, variable, month", prm, root)


def barra_months(box, variable, first=None, last=None, root=None):
    """Yield (month 'YYYYMM', DataArray) for each BARRA-C2 file of this box and variable, in month order, files named by the index (so a file the index does not know is never read).
    The DataArray is the file's variable as stored, time stamps as received. `first` / `last` = 'YYYYMM' bounds."""
    import xarray as xr
    p = Paths(root)
    for r in barra_index(root, box, variable).itertuples():
        if (first and r.month < first) or (last and r.month > last): continue
        with xr.open_dataset(p.barra / r.file) as ds: yield r.month, ds[variable].load()


def barra_rows(box, variable, month, root=None):
    """One BARRA-C2 file as rows: valid_time_utc (as stamped, HH:30 for hourly means), retrieved_at_utc, box, variable, lat, lon, value (long format; small selections only)."""
    import pandas as pd
    idx = barra_index(root, box, variable); idx = idx[idx["month"] == month]
    if idx.empty: raise KeyError(f"no BARRA file for {box} {variable} {month}")
    for m, da in barra_months(box, variable, month, month, root):
        df = da.to_dataframe(name="value").reset_index(); df = df.rename(columns={"time": "valid_time_utc"})
        df["valid_time_utc"] = pd.to_datetime(df["valid_time_utc"], utc=True); df["retrieved_at_utc"] = idx["retrieved_at_utc"].iloc[0]; df["box"] = box; df["variable"] = variable
        return df[["valid_time_utc", "retrieved_at_utc", "box", "variable", "lat", "lon", "value"]]


# ---------------------------------------------------------------- verification report
class IssueAfterValidError(Exception):
    """A built table has a row whose issue_time_utc is after its valid_time_utc (a forecast cannot be issued after the hour it is for)."""
    def __init__(self, msg, report): super().__init__(msg); self.report = report


def verify(root=None):
    """Checks on every built table: every valid_time_utc present and well-formed (UTC, 'Z'), no duplicate keys, issue_time <= valid_time, plus rows and date ranges.
    Returns {table: dict(rows, valid_min, valid_max, null_valid, bad_format, duplicates, issue_null, issue_after_valid, issue_violations[sample])}.
    Raises IssueAfterValidError (carrying that dict as .report) if any row anywhere has issue_time_utc after valid_time_utc. Rows are never dropped."""
    p = Paths(root); con = sqlite3.connect(p.db); out = {}
    keys = {"src_forecast_hist": "point_key, model, valid_time_utc", "src_forecast_prev": "lead_days, point_key, model, valid_time_utc", "src_forecast_archive": "archive_file, point_key, model, valid_time_utc",
            "src_forecast_single": "issue_time_utc, point_key, model, valid_time_utc", "src_reanalysis_barra_index": "box, variable, month", "src_obs_bom": "station_id, valid_time_utc",
            "src_obs_ffwx": "valid_time_utc", "src_obs_ffwx_raw": "station, time_millis", "src_obs_ffwx_conflicts": "station, time_millis, source_file, line_no", "src_flight_xcontest": "flight_id", "src_flight_igc": "src_file", "src_thermal_igc": "src_file, n"}
    for t in TIERS:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone(): continue
        n, lo, hi, nnull = con.execute(f"SELECT count(*), min(valid_time_utc), max(valid_time_utc), sum(valid_time_utc IS NULL) FROM {t}").fetchone()
        bad = sum(1 for (v,) in con.execute(f"SELECT valid_time_utc FROM {t} WHERE valid_time_utc IS NOT NULL") if not STAMP_RE.match(v))
        dup = con.execute(f"SELECT count(*) FROM (SELECT 1 FROM {t} GROUP BY {keys[t]} HAVING count(*) > 1)").fetchone()[0]
        r = dict(tier=TIERS[t], rows=n, valid_min=lo, valid_max=hi, null_valid=nnull or 0, bad_format=bad, duplicates=dup)
        if "issue_time_utc" in _cols(con, t):
            r["issue_null"] = con.execute(f"SELECT count(*) FROM {t} WHERE issue_time_utc IS NULL").fetchone()[0]
            r["issue_after_valid"] = con.execute(f"SELECT count(*) FROM {t} WHERE issue_time_utc > valid_time_utc").fetchone()[0]
            r["issue_violations"] = con.execute(f"SELECT {keys[t]}, issue_time_utc FROM {t} WHERE issue_time_utc > valid_time_utc LIMIT 5").fetchall()
        out[t] = r
    con.close()
    bad = {t: r["issue_after_valid"] for t, r in out.items() if r.get("issue_after_valid")}
    if bad: raise IssueAfterValidError(f"issue_time_utc after valid_time_utc: {bad}", out)
    return out
