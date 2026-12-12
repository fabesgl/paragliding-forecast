"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_sourcetables -v
Builds the source tables from a small made-up project in a temp folder (never the real data)."""
import csv, gzip, json, os, shutil, sqlite3, stat, sys, tempfile, types, unittest
from unittest import mock
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import pandas as pd
from pgforecast import sourcetables as ST

HOURS = [f"2026-11-25T{h:02d}:00" for h in range(0, 6)]       # local (AEDT, UTC+11) strings


def make_project(root):
    d = root / "data"; (d / "single_runs").mkdir(parents=True); (d / "ffwx").mkdir(); (root / "forecast_archive").mkdir(); (root / "observations").mkdir()
    # forecast.sqlite: two hist chunks (one fetched later and overlapping a day), one prev chunk
    db = sqlite3.connect(d / "forecast.sqlite"); db.executescript((ROOT / "src" / "pgforecast" / "schema.sql").read_text())
    def fc(source, lead, point, model, times, ws):
        for t in times: db.execute("INSERT INTO fc (source, lead_days, point_key, model, time_utc, wind_speed_10m, temperature_2m) VALUES (?,?,?,?,?,?,?)", (source, lead, point, model, t, ws, ws / 2))
    day = lambda n: [f"2024-03-0{n}T{h:02d}:00" for h in range(24)]
    fc("hist", 0, "mystic_launch", "gfs_seamless", day(1) + day(2), 10.0)
    fc("hist", 0, "mystic_launch", "ecmwf_ifs025", day(1), 12.0)
    fc("prev", 1, "mystic_launch", "gfs_seamless", day(2), 14.0)
    for row in [("hist", 0, "mystic_launch", "gfs_seamless", "2024-03-01", "2024-03-02", "2026-11-25T00:54:31.034108+00:00", 48), ("hist", 0, "mystic_launch", "ecmwf_ifs025", "2024-03-01", "2024-03-01", "2026-11-25T01:00:00+00:00", 24),
                ("prev", 1, "mystic_launch", "gfs_seamless", "2024-03-02", "2024-03-02", "2026-11-25T02:00:00+00:00", 24)]:
        db.execute("INSERT INTO fetch_log VALUES (?,?,?,?,?,?,?,?)", row)
    db.commit(); db.close()
    # forecast_archive: file 1 has model_runs (newest run 18:00 UTC the day before: later than the first local hours), file 2 has none
    def arch(name, fetched, runs):
        h = {"time": HOURS, "wind_speed_10m_gfs_seamless": [5.0, 6, 7, 8, 9, 10], "wind_speed_10m_bom_access_global": [None] * 6, "temperature_2m_gfs_seamless": [20.0] * 6}
        d_ = {"fetched_utc": fetched, "points": ["mystic_launch"], "response": [{"utc_offset_seconds": 39600, "timezone": "Australia/Melbourne", "hourly": h}]}   # real responses carry the offset (Stage 4 converts with it)
        if runs is not None: d_["model_runs"] = runs
        (root / "forecast_archive" / name).write_bytes(gzip.compress(json.dumps(d_).encode()))
    arch("2026-11-25T0241Z.json.gz", "2026-11-25T02:41:00.123456+00:00", {"ncep_gfs025": {"run_init_utc": "2026-11-24T18:00Z", "available_utc": "2026-11-25T00:12Z", "status": "newest"}})
    arch("2026-11-25T0110Z.json.gz", "2026-11-25T01:10:05+00:00", None)
    # single run
    (d / "single_runs" / "2026-04-02.json").write_text(json.dumps({"run": "2026-04-02T00:00", "hourly": {"time": ["2026-04-02T00:00", "2026-04-02T01:00"], "wind_speed_10m_gfs_seamless": [3.0, 4.0], "wind_speed_10m_icon_seamless": [None, 5.0]}}))
    # observations and ffwx
    with open(root / "observations" / "94889.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["obs_time_utc", "local_time", "air_temp", "apparent_t", "dewpt", "rel_hum", "wind_dir", "wind_spd_kmh", "gust_kmh", "press_qnh", "press_msl", "rain_trace", "cloud", "vis_km"])
        w.writerow(["2026-11-22T00:30:00Z", "20261122113000", "28.9", "28.7", "18.4", "53", "N", "17", "26", "1011.5", "1011.2", "0.0", "-", "10"]); w.writerow(["2026-11-22T01:00:00Z", "20261122120000", "29.0", "", "18.0", "50", "NNE", "15", "-", "1011.0", "1010.7", "0.0", "-", "10"])
    (d / "ffwx" / "historic").mkdir(); (d / "ffwx" / "historic" / "seed.csv").write_text("id,Station,PowerOnIndex,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,QNH,Tempc,Humidity,Battery,TimeMillis,CSQ\n1,1234,7,3.1,4,2,180,92000,12.5,60.1,13.3,1700000000000,20\n2,1234,8,2.0,3,1,181,92001,12.5,60.1,13.3,1700000011000,20\n3,1234,9,2.0,3,1,181,92001,12.5,60.1,13.3,1700000022000,20\n4,1234,9,2.5,3,1,181,92001,12.5,60.1,13.3,1700000022000,20\n")
    (d / "ffwx" / "mystic.csv").write_text("time_utc,time_local,resolution,n_readings,wind_min_kmh,wind_avg_kmh,wind_max_kmh,wind_dir_deg,temp_c,dew_point_c,pressure_hpa\n2026-10-27T22:20Z,2026-10-28 09:20,thinned,3,0.0,3.5,8.0,353.0,12.0,2.8,1020.2\n")
    # xcontest and igc
    x = sqlite3.connect(d / "xcontest_flights.sqlite")
    x.execute("CREATE TABLE xc_flight (flight_id TEXT PRIMARY KEY, site TEXT, date TEXT, start_time TEXT, utc_offset TEXT, launch TEXT, pilot_hash TEXT, distance_km REAL, glider_class TEXT)")
    x.execute("CREATE TABLE xc_day_status (site TEXT, date TEXT, status TEXT, n_flights INTEGER)"); x.execute("CREATE TABLE xc_month_status (site TEXT, month TEXT, xc_total INTEGER, saved INTEGER, complete INTEGER)")
    x.execute("INSERT INTO xc_flight VALUES ('a','mystic','2024-01-05','11:16','UTC+11:00','Mystic','h1',42.0,'A')"); x.execute("INSERT INTO xc_flight VALUES ('b','mystic','2024-06-05','00:30','UTC+10:00','Mystic','h2',3.0,'T')")
    x.execute("INSERT INTO xc_day_status VALUES ('mystic','2024-01-05','flew',1)"); x.execute("INSERT INTO xc_month_status VALUES ('mystic','2024-01',1,1,1)"); x.commit(); x.close()
    g = sqlite3.connect(d / "igc_flights.sqlite")
    g.execute("CREATE TABLE igc_flight (src_file TEXT PRIMARY KEY, pilot_hash TEXT, pilot_folder TEXT, date TEXT, launch_time TEXT, landing_time TEXT, utc_offset TEXT, launch_site TEXT, duration_min REAL, low_rate INTEGER, imported_utc TEXT)")
    g.execute("CREATE TABLE igc_thermal (src_file TEXT, n INTEGER, local_time TEXT, kind TEXT, climb_ms REAL, PRIMARY KEY (src_file, n))")
    g.execute("INSERT INTO igc_flight VALUES ('pilot1/a.igc','h1','pilot1','2024-01-05','23:50','00:40','+1100','mystic',50.0,0,'2026-11-26T01:02:03+00:00')")
    g.execute("INSERT INTO igc_thermal VALUES ('pilot1/a.igc',1,'23:55:10','climb',2.0)"); g.execute("INSERT INTO igc_thermal VALUES ('pilot1/a.igc',2,'00:10:00','climb',1.5)"); g.commit(); g.close()
    # BARRA: one tiny file, hourly means stamped HH:30
    try:
        import numpy as np, xarray as xr
        (d / "barra2").mkdir(); t = pd.date_range("2024-03-01 00:30", periods=3, freq="h")
        xr.DataArray(np.arange(12, dtype=float).reshape(3, 2, 2), coords={"time": t, "lat": [-37.0, -36.9], "lon": [146.9, 147.0]}, dims=["time", "lat", "lon"], name="uas").to_dataset().to_netcdf(d / "barra2" / "bright_area__uas__202403.nc")
    except Exception: pass


class OwnedConnections:
    """TODO 42: every connection a test opens goes through connect(); tearDown closes them all before the folder is removed (also when the test fails)."""
    def connect(self, path):
        c = sqlite3.connect(path); self.__dict__.setdefault("_cons", []).append(c); return c
    def close_connections(self):
        for c in self.__dict__.pop("_cons", []): c.close()


class T(OwnedConnections, unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); make_project(self.dir); ST.forget_freshness(); self.log = []; ST.build(self.dir, log=self.log.append)
    def tearDown(self):
        try: self.close_connections()
        finally: shutil.rmtree(self.dir, ignore_errors=True)

    # Columns that record WHEN the build ran (operational provenance), not data: a rebuild from scratch re-imports and legitimately records a new time.
    IMPORT_STAMPS = {"imported_utc"}

    def dump(self, import_stamps=True):
        """Every src_ table (src_meta aside), sorted. import_stamps=False leaves out the IMPORT_STAMPS columns (the data only)."""
        c = self.connect(self.dir / "data" / ST.DB_NAME); out = {}
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'src_%' AND name NOT IN ('src_meta')").fetchall():
            cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]; keep = [x for x in cols if import_stamps or x not in self.IMPORT_STAMPS]
            out[t] = c.execute(f"SELECT {','.join(keep)} FROM {t} ORDER BY {','.join(keep)}").fetchall()
        return out

    def import_stamps(self):
        return dict(self.connect(self.dir / "data" / ST.DB_NAME).execute(f"SELECT source_id, imported_utc FROM {ST.SOURCES_TABLE}").fetchall())

    # ---- the four requirements
    def test_every_row_has_valid_time_in_utc(self):
        v = ST.verify(self.dir); self.assertTrue(v)
        for t, r in v.items(): self.assertGreater(r["rows"], 0, t); self.assertEqual(r["null_valid"], 0, t); self.assertEqual(r["bad_format"], 0, t)
        for df in (ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m"], root=self.dir), ST.forecast_single(["gfs_seamless"], ["wind_speed_10m"], root=self.dir)):
            self.assertEqual(str(df["valid_time_utc"].dt.tz), "UTC")

    def test_no_duplicate_keys(self):
        for t, r in ST.verify(self.dir).items(): self.assertEqual(r["duplicates"], 0, t)
        c = self.connect(self.dir / "data" / ST.DB_NAME)       # the overlapping hist chunks (gfs 2024-03-01 appears once) leave one row per hour
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_hist WHERE model='gfs_seamless'").fetchone()[0], 48)

    def test_issue_never_after_valid(self):
        v = ST.verify(self.dir)                                                           # raises if any row anywhere has issue_time_utc after valid_time_utc
        a = v["src_forecast_archive"]; self.assertEqual(a["rows"], 12)                    # 2 files x 6 hours x (gfs only; ACCESS-G sent nothing so it has no rows); none dropped
        # run 2026-11-24T18:00Z vs local hours 00:00..05:00 AEDT = 2026-11-24T13:00Z..18:00Z: hours 13..17 are before the run (5 rows, NULL), 18:00 is the run's own start (kept)
        # STAGE 4 (Decision 3, approved): issue_time_utc is the CONFIRMED issue time and no archive file establishes one, so it is NULL on all 12 rows; the metadata's run moved to reported_issue_time_utc
        self.assertEqual(a["issue_null"], 12)
        c0 = self.connect(self.dir / "data" / ST.DB_NAME); self.assertEqual(c0.execute("SELECT count(*) FROM src_forecast_archive WHERE reported_issue_time_utc IS NULL").fetchone()[0], 11)     # was issue_null 11
        self.assertEqual(a["issue_after_valid"], 0)
        for t in ("src_forecast_hist", "src_forecast_prev"): self.assertEqual(v[t]["issue_null"], v[t]["rows"], t)
        self.assertEqual(v["src_forecast_single"]["issue_after_valid"], 0)
        c = self.connect(self.dir / "data" / ST.DB_NAME)
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE reported_issue_time_utc IS NOT NULL AND reported_issue_source IS NOT 'model_runs'").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE reported_issue_time_utc IS NULL AND reported_issue_source IS NOT NULL").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE reported_issue_source='model_runs'").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE issue_time_utc IS NOT NULL OR issue_time_source IS NOT NULL").fetchone()[0], 0)      # nothing is "confirmed"

    def test_verify_fails_on_issue_after_valid(self):
        c = self.connect(self.dir / "data" / ST.DB_NAME)
        c.execute("UPDATE src_forecast_single SET issue_time_utc='2099-01-01T00:00:00Z'"); c.commit(); c.close()
        with self.assertRaises(ST.IssueAfterValidError) as cm: ST.verify(self.dir)
        self.assertGreater(cm.exception.report["src_forecast_single"]["issue_after_valid"], 0)

    def rebuild_sequence(self):
        """Returns the import times before the rebuilds and after them; asserts the data are identical throughout."""
        first, data, stamps0 = self.dump(), self.dump(import_stamps=False), self.import_stamps()
        ST.build(self.dir, log=lambda s: None); self.assertEqual(self.dump(), first)                               # nothing changed: nothing changes, import times included
        for _ in range(2):                                                                                         # from scratch (twice): same rows; the import time is re-recorded
            ST.build(self.dir, rebuild=True, log=lambda s: None); self.assertEqual(self.dump(import_stamps=False), data)
            now = self.import_stamps(); self.assertEqual(set(now), set(stamps0))
            for sid, t in now.items(): self.assertRegex(t or "", ST.STAMP_RE.pattern, sid)                         # provenance kept: every source has a well-formed UTC import time
        return stamps0, now

    def test_rebuild_twice_identical(self):
        self.rebuild_sequence()

    def test_rebuild_identical_at_different_wall_clock_times(self):
        """TODO 42: the builds fall in different seconds (a clock that advances one second per call), which made the old version of the test above fail."""
        import datetime as real, types
        from unittest import mock
        class Tick(real.datetime):
            t = real.datetime.now(real.UTC).replace(microsecond=0) + real.timedelta(days=1)                         # after the fixture's own (real-clock) build
            @classmethod
            def now(cls, tz=None): Tick.t += real.timedelta(seconds=1); return Tick.t if tz else Tick.t.replace(tzinfo=None)
        shim = types.SimpleNamespace(**{k: getattr(real, k) for k in dir(real) if not k.startswith("__")}); shim.datetime = Tick
        with mock.patch.object(ST, "dt", shim): before, after = self.rebuild_sequence()
        self.assertTrue(all(after[s] != before[s] for s in before), (before, after))                               # the import times really changed: the test is not vacuous

    # ---- time stamps
    def test_dst_series_crosses_both_changes(self):
        zone = "Australia/Melbourne"
        # April 2027: 03:00 AEDT -> 02:00 AEST (02:00 occurs twice). October 2027: 02:00 AEST -> 03:00 AEDT (02:00 does not exist).
        apr = ["2027-04-04T01:00", "2027-04-04T02:00", "2027-04-04T02:00", "2027-04-04T03:00"]; octo = ["2027-10-03T01:00", "2027-10-03T03:00", "2027-10-03T04:00"]
        ua, uo = ST.local_hours_to_utc(apr, zone), ST.local_hours_to_utc(octo, zone)
        self.assertEqual(ua, ["2027-04-03T14:00:00Z", "2027-04-03T15:00:00Z", "2027-04-03T16:00:00Z", "2027-04-03T17:00:00Z"])
        self.assertEqual(uo, ["2027-10-02T15:00:00Z", "2027-10-02T16:00:00Z", "2027-10-02T17:00:00Z"])            # 01:00 AEST = 15:00Z; the next real hour is 03:00 AEDT = 16:00Z
        # a five-day series round the April change, built from real hours
        start = pd.Timestamp("2027-04-02 15:00", tz="UTC"); hours = [start + pd.Timedelta(hours=i) for i in range(5 * 24)]
        local = [h.tz_convert(zone).strftime("%Y-%m-%dT%H:%M") for h in hours]; self.assertEqual(len(local) - len(set(local)), 1)       # exactly one repeated local stamp
        got = ST.local_hours_to_utc(local, zone); self.assertEqual(got, [h.strftime("%Y-%m-%dT%H:%M:%SZ") for h in hours]); self.assertEqual(len(set(got)), len(got))
        start = pd.Timestamp("2027-10-02 10:00", tz="UTC"); hours = [start + pd.Timedelta(hours=i) for i in range(3 * 24)]
        local = [h.tz_convert(zone).strftime("%Y-%m-%dT%H:%M") for h in hours]; self.assertNotIn("2027-10-03T02:00", local)                 # the missing hour
        self.assertEqual(ST.local_hours_to_utc(local, zone), [h.strftime("%Y-%m-%dT%H:%M:%SZ") for h in hours])
        with self.assertRaises(ValueError): ST.local_hours_to_utc(["2026-11-25T00:00", "2026-11-25T02:00"], zone)    # not consecutive: never a silent mis-stamp

    def test_issue_times_only_where_the_source_has_them(self):
        c = self.connect(self.dir / "data" / ST.DB_NAME)
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE archive_file='2026-11-25T0241Z.json.gz' AND reported_issue_time_utc='2026-11-24T18:00:00Z' AND issue_time_utc IS NULL").fetchone()[0], 1)      # Stage 4: reported, not confirmed
        self.assertEqual(c.execute("SELECT count(*) FROM src_forecast_archive WHERE archive_file='2026-11-25T0110Z.json.gz' AND (issue_time_utc IS NOT NULL OR reported_issue_time_utc IS NOT NULL)").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT DISTINCT issue_time_utc FROM src_forecast_single").fetchall(), [("2026-04-02T00:00:00Z",)])
        self.assertEqual(c.execute("SELECT retrieved_at_utc FROM src_forecast_archive WHERE archive_file='2026-11-25T0241Z.json.gz' LIMIT 1").fetchone()[0], "2026-11-25T02:41:00Z")
        self.assertEqual(c.execute("SELECT DISTINCT retrieved_at_utc FROM src_forecast_hist WHERE model='ecmwf_ifs025'").fetchall(), [("2026-11-25T01:00:00Z",)])      # chunk's own download time
        # the later hist chunk (gfs 2024-03-01..02, fetched 00:54:31) owns its rows
        self.assertEqual(c.execute("SELECT DISTINCT retrieved_at_utc FROM src_forecast_hist WHERE model='gfs_seamless'").fetchall(), [("2026-11-25T00:54:31Z",)])

    def test_values_are_copied_unchanged(self):
        h = ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m", "temperature_2m"], since="2024-03-02", root=self.dir)
        self.assertEqual(len(h), 24); self.assertTrue((h["wind_speed_10m"] == 10.0).all()); self.assertTrue((h["temperature_2m"] == 5.0).all())
        self.assertEqual(ST.naive(h).iloc[0], pd.Timestamp("2024-03-02 00:00"))
        o = ST.read_frame(["src_obs_bom"], "SELECT * FROM src_obs_bom ORDER BY valid_time_utc", root=self.dir)
        self.assertEqual(o["valid_time_utc"].iloc[0], pd.Timestamp("2026-11-22 00:30", tz="UTC")); self.assertTrue(pd.isna(o["gust_kmh"].iloc[1])); self.assertEqual(o["cloud"].iloc[0], "-")

    def test_flight_times(self):
        self.assertEqual(ST.local_to_utc("2024-01-05", "11:16", "UTC+11:00"), "2024-01-05T00:16:00Z")
        self.assertEqual(ST.local_to_utc("2024-06-05", "00:30", "UTC+10:00"), "2024-06-04T14:30:00Z")         # previous UTC day
        self.assertEqual(ST.local_to_utc("2024-01-05", "23:50", "+1100"), "2024-01-05T12:50:00Z"); self.assertEqual(ST.local_to_utc("x", None, "+1100"), None)
        c = self.connect(self.dir / "data" / ST.DB_NAME)
        self.assertEqual(c.execute("SELECT valid_time_utc FROM src_flight_xcontest ORDER BY flight_id").fetchall(), [("2024-01-05T00:16:00Z",), ("2024-06-04T14:30:00Z",)])
        self.assertEqual(c.execute("SELECT valid_time_utc, retrieved_at_utc FROM src_flight_igc").fetchone(), ("2024-01-05T12:50:00Z", "2026-11-26T01:02:03Z"))
        # thermal 2 happened after local midnight (00:10 on the next local day): 2024-01-06 00:10 +11 = 2024-01-05 13:10Z
        self.assertEqual(c.execute("SELECT valid_time_utc FROM src_thermal_igc ORDER BY n").fetchall(), [("2024-01-05T12:55:10Z",), ("2024-01-05T13:10:00Z",)])
        self.assertEqual(ST.local_hours_to_utc(["2026-11-25T00:00"])[0], "2026-11-24T13:00:00Z")
        with self.assertRaises(ValueError): ST.offset_minutes("eleven")

    def test_flight_fields_same_as_original(self):
        c = self.connect(self.dir / "data" / ST.DB_NAME); o = self.connect(self.dir / "data" / "xcontest_flights.sqlite")
        names = [r[1] for r in o.execute("PRAGMA table_info(xc_flight)")]
        self.assertEqual(c.execute(f"SELECT {','.join(names)} FROM src_flight_xcontest ORDER BY rowid").fetchall(), o.execute(f"SELECT {','.join(names)} FROM xc_flight ORDER BY rowid").fetchall())
        self.assertEqual(ST.xcontest_rows("SELECT date, glider_class, distance_km FROM src_flight_xcontest WHERE site=? AND date>=?", ("mystic", "2024-01-01"), root=self.dir), [("2024-01-05", "A", 42.0), ("2024-06-05", "T", 3.0)])
        self.assertEqual(ST.xcontest_status("mystic", root=self.dir), ({"2024-01-05": "flew"}, {"2024-01"}))
        self.assertEqual(ST.igc_rows("SELECT date FROM src_flight_igc_unique", root=self.dir), [("2024-01-05",)])

    def test_barra_index_keeps_stamps_as_received(self):
        try: import xarray  # noqa
        except Exception: self.skipTest("xarray not installed")
        idx = ST.barra_index(self.dir); self.assertEqual(len(idx), 1)
        self.assertEqual(idx["valid_time_utc"].iloc[0], pd.Timestamp("2024-03-01 00:30", tz="UTC")); self.assertEqual(idx["valid_time_end_utc"].iloc[0], pd.Timestamp("2024-03-01 02:30", tz="UTC")); self.assertEqual(int(idx["n_times"].iloc[0]), 3)
        rows = ST.barra_rows("bright_area", "uas", "202403", root=self.dir)
        self.assertEqual(list(rows.columns), ["valid_time_utc", "retrieved_at_utc", "box", "variable", "lat", "lon", "value"]); self.assertEqual(len(rows), 12); self.assertEqual(rows["valid_time_utc"].dt.minute.unique().tolist(), [30])
        self.assertEqual([m for m, _ in ST.barra_months("bright_area", "uas", root=self.dir)], ["202403"])

    # ---- staying current
    def test_loader_stops_when_an_original_is_ahead(self):
        ST.forget_freshness(); ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m"], root=self.dir)          # fresh: fine
        with open(self.dir / "observations" / "94889.csv", "a") as f: f.write("2026-11-22T02:00:00Z,20261122130000,30.0,,17.0,48,N,12,20,1010.0,1009.7,0.0,-,10\n")      # the GitHub job adds an observation
        ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError) as cm: ST.read_rows(["src_obs_bom"], "SELECT count(*) FROM src_obs_bom", root=self.dir)
        self.assertIn("build_source_tables.py", str(cm.exception)); self.assertIn("src_obs_bom", str(cm.exception))
        ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m"], root=self.dir)                                   # the forecast tables are still fine: only the table asked for is checked
        ST.build(self.dir, log=lambda s: None); ST.forget_freshness(); self.assertEqual(ST.read_rows(["src_obs_bom"], "SELECT count(*) FROM src_obs_bom", root=self.dir), [(3,)])

    def test_loader_stops_when_forecast_original_gets_new_chunk_and_missing_db(self):
        db = self.connect(self.dir / "data" / "forecast.sqlite"); db.execute("INSERT INTO fc (source, lead_days, point_key, model, time_utc, wind_speed_10m) VALUES ('hist',0,'mystic_launch','gfs_seamless','2024-03-03T00:00',9.0)")
        db.execute("INSERT INTO fetch_log VALUES ('hist',0,'mystic_launch','gfs_seamless','2024-03-03','2024-03-03','2026-11-29T00:00:00+00:00',1)"); db.commit(); db.close(); ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m"], root=self.dir)
        self.log.clear(); ST.build(self.dir, log=self.log.append); ST.forget_freshness()
        self.assertEqual(len(ST.forecast_hist("mystic_launch", ["gfs_seamless"], ["wind_speed_10m"], root=self.dir)), 49)
        self.assertTrue(any("archive: up to date" in l for l in self.log) and any("forecast_db: building" in l for l in self.log))      # only the changed source was rebuilt
        empty = Path(tempfile.mkdtemp())
        try:
            with self.assertRaises(ST.StaleSourceError): ST.read_rows(["src_obs_bom"], "SELECT 1", root=empty)
        finally: shutil.rmtree(empty)

    def test_incremental_archive_only_reads_new_files(self):
        before = self.dump()["src_forecast_archive"]
        src = self.dir / "forecast_archive" / "2026-11-25T0110Z.json.gz"; d = json.loads(gzip.open(src).read()); d["fetched_utc"] = "2026-11-25T07:00:00+00:00"
        (self.dir / "forecast_archive" / "2026-11-25T0700Z.json.gz").write_bytes(gzip.compress(json.dumps(d).encode()))
        ST.build(self.dir, log=lambda s: None); after = self.dump()["src_forecast_archive"]
        self.assertEqual(len(after), len(before) + 6); self.assertTrue(set(before) <= set(after))


class Failures(OwnedConnections, unittest.TestCase):
    """Every problem a builder finds fails the build: the problem is returned, the group's fingerprint is removed (readers stop), the script exits non-zero. Small made-up data in a temp folder."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); make_project(self.dir); ST.forget_freshness(); ST.build(self.dir, log=lambda s: None)
    def tearDown(self):
        try: self.close_connections()
        finally: shutil.rmtree(self.dir, ignore_errors=True)

    def rebuild_expecting(self, group, tables, item_part):
        ST.forget_freshness(); problems = ST.build(self.dir, log=lambda s: None)
        self.assertTrue(problems[group], problems); self.assertTrue(any(item_part in str(i) for i in problems[group]), problems[group])
        self.assertEqual([g for g, r in problems.items() if r], [group])                                   # only the broken group fails
        c = self.connect(self.dir / "data" / ST.DB_NAME)
        for t in tables:
            self.assertIsNone(c.execute("SELECT 1 FROM src_meta WHERE table_name=?", (t,)).fetchone(), t)  # fingerprint not kept
            ST.forget_freshness()
            with self.assertRaises(ST.StaleSourceError): ST.require_fresh(t, root=self.dir)
        return problems

    def recovers(self, group, tables):
        ST.forget_freshness(); problems = ST.build(self.dir, log=lambda s: None); self.assertEqual(problems.get(group), []); self.assertFalse(any(problems.values()))
        ST.forget_freshness(); ST.require_fresh(*tables, root=self.dir)

    def test_unreadable_archive_file_fails(self):
        f = self.dir / "forecast_archive" / "2026-11-26T0000Z.json.gz"; f.write_bytes(b"not gzip")
        self.rebuild_expecting("archive", ["src_forecast_archive"], "2026-11-26T0000Z.json.gz"); f.unlink(); self.recovers("archive", ["src_forecast_archive"])

    def test_unrecognised_archive_keys_fail_and_keep_failing_until_fixed(self):
        f = self.dir / "forecast_archive" / "2026-11-26T0000Z.json.gz"
        d = {"fetched_utc": "2026-11-26T00:00:00+00:00", "points": ["mystic_launch"], "response": [{"utc_offset_seconds": 39600, "timezone": "Australia/Melbourne", "hourly": {"time": HOURS, "wind_speed_10m_gfs_seamless": [5.0] * 6, "wind_speed_10m_newmodel": [1.0] * 6}}]}
        f.write_bytes(gzip.compress(json.dumps(d).encode()))
        self.rebuild_expecting("archive", ["src_forecast_archive"], "unrecognised keys")
        self.rebuild_expecting("archive", ["src_forecast_archive"], "unrecognised keys")                    # the same file is read again, not remembered as done
        n = self.connect(self.dir / "data" / ST.DB_NAME).execute("SELECT count(*) FROM src_forecast_archive WHERE archive_file='2026-11-26T0000Z.json.gz'").fetchone()[0]; self.assertEqual(n, 6)   # good data still stored
        f.unlink(); self.recovers("archive", ["src_forecast_archive"])

    def test_unreadable_single_runs_file_fails(self):
        f = self.dir / "data" / "single_runs" / "2026-04-03.json"; f.write_text("{broken")
        self.rebuild_expecting("single", ["src_forecast_single"], "2026-04-03.json"); f.unlink(); self.recovers("single", ["src_forecast_single"])

    def test_unreadable_or_misnamed_barra_file_fails(self):
        try: import xarray  # noqa
        except Exception: self.skipTest("xarray not installed")
        b = self.dir / "data" / "barra2"; (b / "bright_area__uas__202404.nc").write_bytes(b"not netcdf")
        self.rebuild_expecting("barra", ["src_reanalysis_barra_index"], "bright_area__uas__202404.nc"); (b / "bright_area__uas__202404.nc").unlink(); self.recovers("barra", ["src_reanalysis_barra_index"])
        (b / "odd_name.nc").write_bytes(b"x")
        self.rebuild_expecting("barra", ["src_reanalysis_barra_index"], "odd_name.nc"); (b / "odd_name.nc").unlink(); self.recovers("barra", ["src_reanalysis_barra_index"])

    def test_xcontest_flight_without_valid_time_fails(self):
        x = self.connect(self.dir / "data" / "xcontest_flights.sqlite"); x.execute("UPDATE xc_flight SET start_time=NULL WHERE flight_id='b'"); x.commit(); x.close()
        self.rebuild_expecting("xcontest", ["src_flight_xcontest"], "b")
        x = self.connect(self.dir / "data" / "xcontest_flights.sqlite"); x.execute("UPDATE xc_flight SET start_time='00:30' WHERE flight_id='b'"); x.commit(); x.close(); self.recovers("xcontest", ["src_flight_xcontest"])

    def test_igc_flight_and_thermal_without_valid_time_fail(self):
        g = self.connect(self.dir / "data" / "igc_flights.sqlite"); g.execute("UPDATE igc_thermal SET local_time=NULL WHERE n=2"); g.commit(); g.close()
        self.rebuild_expecting("igc", ["src_flight_igc", "src_thermal_igc"], "pilot1/a.igc")
        g = self.connect(self.dir / "data" / "igc_flights.sqlite"); g.execute("UPDATE igc_thermal SET local_time='00:10:00' WHERE n=2"); g.execute("UPDATE igc_flight SET launch_time=NULL"); g.commit(); g.close()
        self.rebuild_expecting("igc", ["src_flight_igc", "src_thermal_igc"], "pilot1/a.igc")
        g = self.connect(self.dir / "data" / "igc_flights.sqlite"); g.execute("UPDATE igc_flight SET launch_time='23:50'"); g.commit(); g.close(); self.recovers("igc", ["src_flight_igc", "src_thermal_igc"])

    def test_failed_rebuild_with_unchanged_original_still_stops_readers(self):
        f = self.dir / "forecast_archive" / "2026-11-26T0000Z.json.gz"; f.write_bytes(b"not gzip"); f.unlink()            # original is the same as at the last good build
        ST.forget_freshness(); ST.require_fresh("src_forecast_archive", root=self.dir)
        f.write_bytes(b"not gzip"); ST.forget_freshness(); problems = ST.build(self.dir, only=["archive"], rebuild=True, log=lambda s: None); self.assertTrue(problems["archive"])
        ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_forecast_archive", root=self.dir)

    def test_script_exits_nonzero_and_lists_every_item(self):
        import subprocess
        (self.dir / "forecast_archive" / "bad1.json.gz").write_bytes(b"x"); (self.dir / "data" / "single_runs" / "bad2.json").write_text("{")
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_source_tables.py"), "--root", str(self.dir)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0); self.assertIn("BUILD FAILED. 2 problem(s)", r.stdout); self.assertIn("bad1.json.gz", r.stdout); self.assertIn("bad2.json", r.stdout)
        ok = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_source_tables.py"), "--root", str(self.dir), "--verify"], capture_output=True, text=True); self.assertEqual(ok.returncode, 0)


class FfwxRaw(OwnedConnections, unittest.TestCase):
    """src_obs_ffwx_raw / src_obs_ffwx_conflicts from small made-up files in data/ffwx/historic (the real files are never read)."""
    BASE = 1700000000000           # 2023-11-14T22:13:20Z
    HEAD_A = "id,time,Station,PowerOnIndex,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,QNH,Tempc,Humidity,Battery,TimeMillis,CSQ"
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); make_project(self.dir); self.hist = self.dir / "data" / "ffwx" / "historic"; (self.hist / "seed.csv").unlink(); ST.forget_freshness()
    def tearDown(self):
        try: self.close_connections()
        finally: shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def vals(wind="3.1"): return f"7,{wind},4,2,180,92000,12.5,60.1,13.3"          # PowerOnIndex..Battery
    def a_row(self, i, ms, station="1234", wind="3.1", time="2023-11-15 09:13:20", csq="20", utc=None):
        return f"{i},{time},{station},{self.vals(wind)},{ms},{csq}" + (f",{utc}" if utc is not None else "")
    def write(self, name, lines, header=None): (self.hist / name).write_text("\n".join(([header] if header else []) + lines) + "\n")
    def build(self): ST.forget_freshness(); return ST.build(self.dir, only=["obs_ffwx_raw"], log=lambda s: None)
    def q(self, sql, *a):
        c = self.connect(self.dir / "data" / ST.DB_NAME); r = c.execute(sql, a).fetchall(); c.close(); return r

    def test_every_layout_gets_valid_time_from_time_millis(self):
        b = self.BASE
        self.write("a.csv", ['"1","2023-11-15 09:13:20","55","7","3.1","4","2","180","92000","12.5","60.1","13.3","%d","20"' % b], header=",".join(f'"{h}"' for h in self.HEAD_A.split(",")))      # layout A, every field quoted
        self.write("b.csv", [f'2,"2023-11-15 09:13:31",1234,{self.vals()},{b + 11000},20,"2023-11-14 22:13:31"'], header=self.HEAD_A + ",TimeUTC")                                     # layout B
        self.write("c.csv", [f"3,15,{self.vals()},{b + 22000},0"], header="id,Station,PowerOnIndex,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,QNH,Tempc,Humidity,Battery,TimeMillis,CSQ")  # layout C
        self.write("d.csv", [f'"4","2021-02-04 12:25:10","15","7","3.1","4","2","180","92000","12.5","60.1","13.3","{b + 33000}","0"', f'"5","2021-12-02 19:38:16","55","7","3.1","4","2","180","92000","12.5","60.1","13.3","{b + 44000}","0"'])  # no header, placeholder time
        self.assertEqual(self.build(), {"obs_ffwx_raw": []}); ST.forget_freshness(); ST.require_fresh("src_obs_ffwx_raw", "src_obs_ffwx_conflicts", root=self.dir)
        rows = {r[0]: r[1:] for r in self.q("SELECT time_millis, station, valid_time_utc, id, windspeed_mph, time_text, time_utc_text, clock_suspect, source_file FROM src_obs_ffwx_raw")}
        self.assertEqual(rows[b], ("55", "2023-11-14T22:13:20Z", 1, 3.1, "2023-11-15 09:13:20", None, 0, "a.csv"))
        self.assertEqual(rows[b + 11000][1:], ("2023-11-14T22:13:31Z", 2, 3.1, "2023-11-15 09:13:31", "2023-11-14 22:13:31", 0, "b.csv"))
        self.assertEqual(rows[b + 22000][1:], ("2023-11-14T22:13:42Z", 3, 3.1, None, None, 0, "c.csv"))                         # layout C: no time text
        self.assertEqual(rows[b + 33000][1:], ("2023-11-14T22:13:53Z", 4, 3.1, None, None, 0, "d.csv"))                         # placeholder -> NULL
        self.assertEqual(rows[b + 44000][7], "d.csv"); self.assertEqual(rows[b + 44000][4], "2021-12-02 19:38:16")               # a real time text in the same file is kept
        self.assertEqual(len(rows), 5); self.assertEqual(self.q("SELECT count(*) FROM src_obs_ffwx_conflicts"), [(0,)])

    def test_values_as_received_and_original_files_untouched(self):
        self.write("a.csv", [self.a_row(1, self.BASE, wind="27.2")], header=self.HEAD_A + ",TimeUTC".replace(",TimeUTC", "")); before = (self.hist / "a.csv").read_bytes()
        self.build(); r = self.q("SELECT power_on_index, windspeed_mph, windspeed_mph_max, windspeed_mph_min, winddir, qnh, tempc, humidity, battery, csq FROM src_obs_ffwx_raw")[0]
        self.assertEqual(r, (7.0, 27.2, 4.0, 2.0, 180.0, 92000.0, 12.5, 60.1, 13.3, 20.0)); self.assertEqual((self.hist / "a.csv").read_bytes(), before)

    def test_exact_duplicates_stored_once_conflicts_go_to_conflicts_table(self):
        b = self.BASE
        self.write("a.csv", [self.a_row(1, b), self.a_row(2, b + 11000), self.a_row(3, b + 22000, wind="5.0"), self.a_row(4, b + 22000, wind="6.0"), self.a_row(5, b + 33000)], header=self.HEAD_A)
        self.write("b.csv", [self.a_row(99, b + 11000), self.a_row(100, b + 44000)], header=self.HEAD_A)          # b+11000 repeats a.csv's reading (other id): same station, ms and values
        self.write("c.csv", [self.a_row(7, b + 33000, station="55")], header=self.HEAD_A)                          # same millis, other station: not a duplicate
        self.assertEqual(self.build(), {"obs_ffwx_raw": []})
        main = self.q("SELECT station, time_millis, source_file FROM src_obs_ffwx_raw ORDER BY station, time_millis")
        self.assertEqual(main, [("1234", b, "a.csv"), ("1234", b + 11000, "a.csv"), ("1234", b + 33000, "a.csv"), ("1234", b + 44000, "b.csv"), ("55", b + 33000, "c.csv")])   # the duplicate keeps the first file's copy
        conf = self.q("SELECT station, time_millis, windspeed_mph, source_file, line_no FROM src_obs_ffwx_conflicts ORDER BY line_no")
        self.assertEqual(conf, [("1234", b + 22000, 5.0, "a.csv", 4), ("1234", b + 22000, 6.0, "a.csv", 5)])      # both copies; none in the main table
        self.assertEqual(self.q("SELECT count(*) FROM src_obs_ffwx_raw WHERE time_millis=?", b + 22000), [(0,)])

    def test_byte_identical_copy_of_a_file_is_not_imported_twice(self):
        self.write("a.csv", [self.a_row(1, self.BASE)], header=self.HEAD_A); shutil.copy(self.hist / "a.csv", self.hist / "a_copy.csv")
        self.build(); self.assertEqual(self.q("SELECT count(*), min(source_file) FROM src_obs_ffwx_raw"), [(1, "a.csv")])

    def test_backwards_step_flagged_for_every_row_until_back_above_last_good(self):
        b = self.BASE; ms = [b, b + 10000, b + 20000, b + 5000, b + 6000, b + 7000, b + 30000, b + 40000]       # 3 rows below the last good reading (b+20000)
        self.write("a.csv", [self.a_row(i, m) for i, m in enumerate(ms, 1)], header=self.HEAD_A); self.build()
        got = dict(self.q("SELECT time_millis - ?, clock_suspect FROM src_obs_ffwx_raw", b))
        self.assertEqual([got[m - b] for m in ms], [0, 0, 0, 1, 1, 1, 0, 0])
        self.assertEqual(ST.flag_clock_glitches(ms), [0, 0, 0, 1, 1, 1, 0, 0])
        self.assertEqual(ST.flag_clock_glitches([5, 3, 4, 5, 6]), [0, 1, 1, 1, 0])           # equal to the last good reading is still suspect: it must be above it
        self.assertEqual(ST.flag_clock_glitches([1, 2, 3]), [0, 0, 0]); self.assertEqual(ST.flag_clock_glitches([]), [])

    def test_glitch_state_does_not_carry_over_to_the_next_file(self):
        b = self.BASE; self.write("a.csv", [self.a_row(1, b + 50000), self.a_row(2, b + 1000)], header=self.HEAD_A); self.write("b.csv", [self.a_row(3, b + 2000)], header=self.HEAD_A)
        self.build(); self.assertEqual(dict(self.q("SELECT time_millis - ?, clock_suspect FROM src_obs_ffwx_raw", b)), {50000: 0, 1000: 1, 2000: 0})

    def test_unreadable_row_fails_the_build_and_readers_stop(self):
        b = self.BASE; self.write("a.csv", [self.a_row(1, b), self.a_row(2, b + 11000, wind="x"), "3,bad,line", self.a_row(4, "nan")], header=self.HEAD_A)
        ST.forget_freshness(); ST.build(self.dir, only=["obs_ffwx_raw"], log=lambda s: None); ST.forget_freshness()
        problems = ST.build(self.dir, only=["obs_ffwx_raw"], log=lambda s: None); self.assertTrue(problems["obs_ffwx_raw"], problems)
        self.assertIn("a.csv: 3 unreadable row(s)", problems["obs_ffwx_raw"][0]); self.assertIn("line 3", problems["obs_ffwx_raw"][0])
        ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_ffwx_raw", root=self.dir)
        self.assertFalse((self.dir / "data" / "_ffwx_stage.sqlite").exists())
        self.write("a.csv", [self.a_row(1, b)], header=self.HEAD_A); self.assertEqual(self.build(), {"obs_ffwx_raw": []})                  # fixed original: recovers

    def test_unknown_header_fails(self):
        self.write("a.csv", [self.a_row(1, self.BASE)], header=self.HEAD_A.replace("CSQ", "CSQ,Extra")); p = self.build()["obs_ffwx_raw"]; self.assertTrue(p); self.assertIn("unrecognised header", p[0])

    def test_fingerprint_changes_when_a_file_is_added_and_other_tables_unchanged(self):
        self.write("a.csv", [self.a_row(1, self.BASE)], header=self.HEAD_A); ST.forget_freshness(); ST.build(self.dir, log=lambda s: None); ST.forget_freshness(); ST.require_fresh("src_obs_ffwx_raw", root=self.dir)
        before = {t: self.q(f"SELECT count(*) FROM {t}")[0][0] for t in ("src_obs_ffwx", "src_obs_bom", "src_forecast_hist", "src_flight_xcontest")}
        self.write("b.csv", [self.a_row(2, self.BASE + 11000)], header=self.HEAD_A); ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_ffwx_raw", root=self.dir)
        ST.build(self.dir, log=lambda s: None); self.assertEqual(self.q("SELECT count(*) FROM src_obs_ffwx_raw"), [(2,)])
        self.assertEqual(before, {t: self.q(f"SELECT count(*) FROM {t}")[0][0] for t in before}); ST.verify(self.dir)


class ConnectionClosure(OwnedConnections, unittest.TestCase):
    """TODO 42: every connection sourcetables opens is closed, on success and when something fails, and the original error still reaches the caller.
    Tracking: a sqlite3.Connection subclass injected into sourcetables only (factory=); close() marks it closed. `with con:` would NOT count (it only ends a transaction)."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); ST.forget_freshness(); self.opened = []
        test = self
        class Tracked(sqlite3.Connection):
            def close(self): self.closed_by_owner = True; super().close()
        def connect(*a, **k):
            c = sqlite3.connect(*a, factory=Tracked, **k); c.closed_by_owner = False; test.opened.append(c); return c
        shim = types.SimpleNamespace(**{k: getattr(sqlite3, k) for k in dir(sqlite3) if not k.startswith("__")}); shim.connect = connect
        p = mock.patch.object(ST, "sqlite3", shim); p.start(); self.addCleanup(p.stop)
    def tearDown(self):
        try: self.close_connections()
        finally:
            for c in self.opened: c.close()                      # never leave a test's own leak behind, whatever the assertions said
            shutil.rmtree(self.dir, ignore_errors=True)

    def assertAllClosed(self, at_least=1):
        self.assertGreaterEqual(len(self.opened), at_least, "nothing was opened: the tracker is not in the path")
        self.assertEqual([c for c in self.opened if not c.closed_by_owner], [], "a connection opened by sourcetables was left open")

    def room(self, name):
        r = self.dir / name; (r / "data").mkdir(parents=True); return r

    # ---- normal operation: build, verify and every reader close what they open
    def test_build_verify_and_readers_close_every_connection(self):
        make_project(self.dir); ST.build(self.dir, log=lambda s: None); ST.verify(self.dir)
        ST.read_rows(["src_obs_bom"], "SELECT count(*) FROM src_obs_bom", root=self.dir); ST.read_frame(["src_obs_bom"], "SELECT * FROM src_obs_bom", root=self.dir)
        ST.xcontest_status("mystic", root=self.dir); ST.archive_sources(self.dir); ST.forecast_archive(["wind_speed_10m"], root=self.dir)
        ST.build(self.dir, rebuild=True, log=lambda s: None)
        self.assertAllClosed(at_least=10)

    # ---- failures: the five reproduced defects (design/data_foundation.md G1)
    def test_verify_closes_when_a_query_fails(self):
        r = self.room("v"); c = self.connect(r / "data" / ST.DB_NAME); c.execute("CREATE TABLE src_obs_bom (station_id TEXT)"); c.commit(); c.close()
        with self.assertRaises(sqlite3.OperationalError): ST.verify(r)
        self.assertAllClosed()

    def test_verify_closes_before_raising_issue_after_valid(self):
        r = self.room("i"); c = self.connect(r / "data" / ST.DB_NAME)
        c.execute("CREATE TABLE src_forecast_single (issue_time_utc TEXT, point_key TEXT, model TEXT, valid_time_utc TEXT)")
        c.execute("INSERT INTO src_forecast_single VALUES ('2026-01-02T00:00:00Z','p','m','2026-01-01T00:00:00Z')"); c.commit(); c.close()
        with self.assertRaises(ST.IssueAfterValidError) as cm: ST.verify(r)
        self.assertEqual(cm.exception.report["src_forecast_single"]["issue_after_valid"], 1)                   # same report as before
        self.assertAllClosed()

    def test_build_forecast_fc_closes_its_reader_and_leaves_the_callers_connection_open(self):
        r = self.room("f"); c = self.connect(r / "data" / "forecast.sqlite"); c.execute("CREATE TABLE fc (source TEXT, lead_days INTEGER, point_key TEXT, model TEXT, time_utc TEXT, x REAL)"); c.commit(); c.close()
        mine = self.connect(self.dir / "caller.sqlite")                                                         # the caller's connection: not sourcetables' to close
        with self.assertRaises(sqlite3.OperationalError): ST.build_forecast_fc(mine, ST.Paths(r))
        self.assertAllClosed(); self.assertEqual(mine.execute("SELECT 1").fetchone(), (1,))

    def test_copy_sqlite_table_closes_its_reader_when_the_table_is_missing(self):
        src = self.dir / "src.sqlite"; c = self.connect(src); c.execute("CREATE TABLE other (a)"); c.commit(); c.close()
        mine = self.connect(self.dir / "caller.sqlite")
        with self.assertRaises(sqlite3.OperationalError): ST._copy_sqlite_table(mine, src, "xc_flight", "src_flight_xcontest", lambda d: None, "")
        self.assertAllClosed(); self.assertEqual(mine.execute("SELECT 1").fetchone(), (1,))

    def test_open_db_closes_when_setup_fails(self):
        r = self.room("o"); (r / "data" / ST.DB_NAME).write_bytes(b"this is not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError): ST.open_db(ST.Paths(r))
        self.assertAllClosed()

    def test_open_db_returns_an_open_connection_the_caller_owns(self):
        con = ST.open_db(ST.Paths(self.room("ok")))
        self.assertFalse(con.closed_by_owner); self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "delete"); self.assertIsNone(con.isolation_level)
        con.close(); self.assertAllClosed()

    def test_build_closes_when_the_metadata_table_cannot_be_created(self):
        r = self.room("b"); c = self.connect(r / "data" / ST.DB_NAME); c.execute("CREATE TABLE x (a)"); c.commit(); c.close()
        db = r / "data" / ST.DB_NAME; os.chmod(db, stat.S_IRUSR)
        try:
            if os.access(db, os.W_OK): self.skipTest("running with privileges that ignore file permissions")
            with self.assertRaises(sqlite3.OperationalError): ST.build(r, log=lambda s: None)
        finally: os.chmod(db, stat.S_IRUSR | stat.S_IWUSR)
        self.assertAllClosed()

    def test_build_closes_when_a_builder_fails(self):
        make_project(self.dir); (self.dir / "data" / "forecast.sqlite").write_bytes(b"garbage" * 1000)       # the forecast fingerprint and builder cannot read it
        with self.assertRaises(sqlite3.DatabaseError): ST.build(self.dir, log=lambda s: None)
        self.assertAllClosed()

    def test_sqlite_context_manager_does_not_close(self):
        """Why the fix uses contextlib.closing: `with con:` commits or rolls back but leaves the connection open."""
        c = sqlite3.connect(self.dir / "x.sqlite")
        with c: c.execute("CREATE TABLE t (a)")
        self.assertEqual(c.execute("SELECT count(*) FROM t").fetchone(), (0,)); c.close()


if __name__ == "__main__":
    unittest.main()
