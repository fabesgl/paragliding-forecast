"""Run: .venv/bin/python -m unittest tests.test_corrections -v   (synthetic forecasts and observations)"""
import csv, datetime as dt, gzip, json, random, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
from pgforecast import corrections as C
import update_corrections as U

def day_samples(rng, bias_by_sector, dirs=("N", "S"), noise=0.8):
    """9 hours: truth is random; the forecast = truth - bias for the hour's wind-direction sector."""
    out = []
    for h in range(9, 18):
        deg = {"N": 0, "S": 180, "NE": 45}[rng.choice(dirs)]
        truth = 15 + rng.gauss(0, 3); b = bias_by_sector.get(C.sector(deg), 0.0)
        out.append(dict(dir=deg, fc={"temperature_2m": truth - b + rng.gauss(0, noise)}, ob={"temperature_2m": truth}))
    return out

class LearnOnly(unittest.TestCase):
    def state(self):
        st = C.new_state()
        for pt in ("a", "b"): st["bins"][C.bin_key("gfs", pt, "temperature_2m", "all")] = dict(kind="add", corr=2.0, n_days=60, eval_days=20, mae_raw=4.0, mae_corr=2.0)
        return st
    def test_active_bin_not_applied_when_learn_only(self):
        st = self.state(); self.assertEqual(C.status(st["bins"][C.bin_key("gfs", "a", "temperature_2m", "all")]), "active")
        h = lambda: {"temperature_2m_gfs": [10.0, 11.0], "wind_direction_10m_gfs": [0, 0]}
        ha, hb, hc = h(), h(), h()
        self.assertEqual(C.apply_point(st, ["gfs"], "a", {"apply_corrections": False}, ha), 0); self.assertEqual(ha["temperature_2m_gfs"], [10.0, 11.0])
        self.assertEqual(C.apply_point(st, ["gfs"], "b", {}, hb), 2); self.assertEqual(hb["temperature_2m_gfs"], [12.0, 13.0])
        self.assertEqual(C.apply_point(st, ["gfs"], "b", {"apply_corrections": True}, hc), 2)

class T(unittest.TestCase):
    def run_days(self, n, bias, seed=1, dirs=("N", "S")):
        rng = random.Random(seed); st = C.new_state()
        for _ in range(n): C.update_day(st, "gfs", "pt", day_samples(rng, bias, dirs))
        return st

    def test_nothing_before_30_days_and_validation_period(self):
        st = self.run_days(29, {"N": 1.5, "S": 1.5, "NE": 1.5})
        b = st["bins"]["gfs|pt|temperature_2m|all"]; self.assertEqual(C.status(b), "learning")
        self.assertIsNone(C.correction_for(st, "gfs", "pt", "temperature_2m", 0))
        st = self.run_days(35, {"N": 1.5, "S": 1.5})
        self.assertEqual(C.status(st["bins"]["gfs|pt|temperature_2m|all"]), "validating")       # 30 days of data, only 5 days checked
        self.assertIsNone(C.correction_for(st, "gfs", "pt", "temperature_2m", 0))

    def test_real_bias_becomes_active_and_improves(self):
        st = self.run_days(60, {"N": 1.5, "S": 1.5}); b = st["bins"]["gfs|pt|temperature_2m|all"]
        self.assertEqual(C.status(b), "active"); self.assertGreater(C.gain(b), 0.3); self.assertAlmostEqual(b["corr"], 1.5, delta=0.3)
        h = {"temperature_2m_gfs": [10.0, 20.0], "wind_direction_10m_gfs": [0, 180]}
        C.apply_hourly(st, "gfs", "pt", h); self.assertAlmostEqual(h["temperature_2m_gfs"][0], 11.5, delta=0.3)

    def test_noise_only_is_not_applied(self):
        for seed in range(5):
            st = self.run_days(90, {}, seed=seed); b = st["bins"]["gfs|pt|temperature_2m|all"]
            self.assertNotEqual(C.status(b), "active", (seed, C.gain(b)))
            h = {"temperature_2m_gfs": [10.0], "wind_direction_10m_gfs": [0]}; C.apply_hourly(st, "gfs", "pt", h); self.assertEqual(h["temperature_2m_gfs"], [10.0])

    def test_direction_specific_bias(self):
        st = self.run_days(120, {"N": 2.0}, seed=3)                                            # biased only when the wind is northerly
        h = {"temperature_2m_gfs": [10.0, 10.0], "wind_direction_10m_gfs": [0, 180]}; C.apply_hourly(st, "gfs", "pt", h)
        self.assertAlmostEqual(h["temperature_2m_gfs"][0], 12.0, delta=0.5)                    # northerly hour corrected
        self.assertAlmostEqual(h["temperature_2m_gfs"][1], 10.0, delta=0.01)                   # southerly hour left alone: its sector proved no gain

    def test_bias_that_disappears_switches_off(self):
        rng = random.Random(7); st = C.new_state()
        for _ in range(60): C.update_day(st, "gfs", "pt", day_samples(rng, {"N": 1.5, "S": 1.5}))
        self.assertEqual(C.status(st["bins"]["gfs|pt|temperature_2m|all"]), "active")
        for _ in range(150): C.update_day(st, "gfs", "pt", day_samples(rng, {}))              # model got fixed: the old correction now hurts
        self.assertNotEqual(C.status(st["bins"]["gfs|pt|temperature_2m|all"]), "active")

    def test_wind_is_a_multiplier_and_dew_point_capped(self):
        rng = random.Random(2); st = C.new_state()
        for _ in range(60):
            s = []
            for h in range(9, 18):
                truth = 20 + rng.gauss(0, 4); s.append(dict(dir=0, fc={"wind_speed_10m": truth * 0.7 + rng.gauss(0, 1)}, ob={"wind_speed_10m": truth}))
            C.update_day(st, "gfs", "pt", s)
        self.assertEqual(C.status(st["bins"]["gfs|pt|wind_speed_10m|all"]), "active")
        h = {"wind_speed_10m_gfs": [10.0], "wind_direction_10m_gfs": [0], "temperature_2m_gfs": [10.0], "dew_point_2m_gfs": [12.0]}
        C.apply_hourly(st, "gfs", "pt", h); self.assertAlmostEqual(h["wind_speed_10m_gfs"][0], 14.3, delta=1.0); self.assertEqual(h["dew_point_2m_gfs"][0], 10.0)

    def test_files_pipeline_is_idempotent_and_ignores_unfinished_days(self):
        d = Path(tempfile.mkdtemp()); (d / "arch").mkdir(); (d / "obs").mkdir(); rng = random.Random(5)
        tz = dt.timezone(dt.timedelta(hours=11)); import zoneinfo; tzm = zoneinfo.ZoneInfo("Australia/Melbourne")
        cfg = {"timezone": "Australia/Melbourne", "points": {"falls_creek": {"bom_station": 1}, "mystic_launch": {}}}
        start = dt.date(2026, 6, 1); rows = []
        for k in range(45):
            D = start + dt.timedelta(days=k); times, fc_t = [], []
            for h in range(24):
                lt = dt.datetime(D.year, D.month, D.day, h, tzinfo=tzm); times.append(lt.strftime("%Y-%m-%dT%H:%M"))
                truth = 12 + rng.gauss(0, 2); fc_t.append(truth - 1.0)                          # forecast 1 degree too cold
                u = lt.astimezone(dt.UTC)
                for m in (0, 30): rows.append([(u + dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:00Z"), truth])
            made = dt.datetime(D.year, D.month, D.day, 19, 45, tzinfo=tzm) - dt.timedelta(days=1)       # evening run the day before
            hourly = {"time": times, "temperature_2m_gfs": fc_t, "wind_direction_10m_gfs": [0] * 24}
            j = {"fetched_utc": made.astimezone(dt.UTC).isoformat(), "points": ["falls_creek", "mystic_launch"], "response": [{"utc_offset_seconds": 36000, "hourly": hourly}, {"utc_offset_seconds": 36000, "hourly": hourly}]}
            with gzip.open(d / "arch" / f"{made.astimezone(dt.UTC):%Y-%m-%dT%H%MZ}.json.gz", "wt") as fh: json.dump(j, fh)
        with open(d / "obs" / "1.csv", "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["obs_time_utc", "air_temp"]); w.writerows(sorted(rows))
        today = start + dt.timedelta(days=44)
        st1, n1 = U.run(d / "arch", d / "obs", d / "c.json", cfg, today=today, models=("gfs",))
        self.assertEqual(n1, 44); self.assertTrue(all("mystic_launch" not in k for k in st1["bins"]))     # no station -> never corrected
        st2, n2 = U.run(d / "arch", d / "obs", d / "c.json", cfg, today=today, models=("gfs",))
        self.assertEqual(n2, 0); self.assertEqual(st1["bins"], st2["bins"])                                # nothing counted twice
        b = st1["bins"]["gfs|falls_creek|temperature_2m|all"]
        self.assertEqual(b["n_days"], 44); self.assertAlmostEqual(b["corr"], 1.0, delta=0.4); self.assertEqual(C.status(b), "active")

class AtomicWrite(unittest.TestCase):
    """TODO 36: the daily job commits whatever is in corrections/, so a failed update must leave the old file whole and no temporary file."""
    def test_new_file_replaces_the_old_one_and_leaves_nothing_behind(self):
        d = Path(tempfile.mkdtemp()); f = d / "sub" / "c.json"; U.write_atomic(f, '{"a": 1}'); U.write_atomic(f, '{"a": 2}')
        self.assertEqual(json.loads(f.read_text()), {"a": 2}); self.assertEqual([p.name for p in f.parent.iterdir()], ["c.json"])
    def test_a_failed_write_keeps_the_old_file_and_removes_the_temporary_one(self):
        from unittest import mock
        d = Path(tempfile.mkdtemp()); f = d / "c.json"; f.write_text('{"keep": true}')
        with mock.patch("os.replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError): U.write_atomic(f, '{"new": true}')
        self.assertEqual(json.loads(f.read_text()), {"keep": True}); self.assertEqual([p.name for p in d.iterdir()], ["c.json"])
        orig = Path.write_text                                                           # a failure while writing the temporary file itself
        def boom(self, text, *a, **k): orig(self, text[:3], *a, **k); raise OSError(5, "I/O error")
        with mock.patch.object(Path, "write_text", boom):
            with self.assertRaises(OSError): U.write_atomic(f, '{"new": true}')
        self.assertEqual(json.loads(f.read_text()), {"keep": True}); self.assertEqual([p.name for p in d.iterdir()], ["c.json"])
    def test_a_crashing_update_does_not_touch_the_saved_state(self):
        d = Path(tempfile.mkdtemp()); (d / "arch").mkdir(); (d / "obs").mkdir(); f = d / "c.json"; f.write_text("{not json")        # unreadable saved state: the run stops before any write
        with self.assertRaises(ValueError): U.run(d / "arch", d / "obs", f, {"timezone": "Australia/Melbourne", "points": {}}, today=dt.date(2026, 12, 1))
        self.assertEqual(f.read_text(), "{not json"); self.assertEqual([p.name for p in d.iterdir() if p.suffix == ".part"], [])


class DaylightSavingArchive(unittest.TestCase):
    """TODO 37: archive files are labelled with ONE UTC offset (the one at request time). A forecast value must meet the observation of the SAME UTC hour on both Victorian clock changes.
    Forecast temperature = 10 + the UTC hour of the value, observation likewise, so a one-hour mistake shows as a bias of about 1 (or -1, or a jump at midnight UTC)."""
    CFG = {"timezone": "Australia/Melbourne", "points": {"falls_creek": {"bom_station": 1}}}
    KEY = "gfs|falls_creek|temperature_2m|all"

    def build(self, files, today, drop_offset=False):
        """files: [(fetched UTC datetime, first label, offset seconds)]; each is a 168-hour response labelled with that offset."""
        d = Path(tempfile.mkdtemp()); (d / "arch").mkdir(); (d / "obs").mkdir(); lo = hi = None
        for fetched, first, off in files:
            t0 = dt.datetime.fromisoformat(first); times = [(t0 + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(168)]
            utc = [t0 + dt.timedelta(hours=i) - dt.timedelta(seconds=off) for i in range(168)]; lo, hi = utc[0] if lo is None else min(lo, utc[0]), utc[-1] if hi is None else max(hi, utc[-1])
            hourly = {"time": times, "temperature_2m_gfs": [10.0 + u.hour for u in utc], "wind_direction_10m_gfs": [0] * 168}
            resp = {"hourly": hourly} if drop_offset else {"utc_offset_seconds": off, "hourly": hourly}
            with gzip.open(d / "arch" / f"{fetched:%Y-%m-%dT%H%MZ}.json.gz", "wt") as fh: json.dump({"fetched_utc": fetched.isoformat(), "points": ["falls_creek"], "response": [resp]}, fh)
        rows = []; u = lo.replace(tzinfo=dt.UTC)
        while u <= hi.replace(tzinfo=dt.UTC): rows += [[(u - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:00Z"), 10.0 + u.hour], [u.strftime("%Y-%m-%dT%H:%M:00Z"), 10.0 + u.hour]]; u += dt.timedelta(hours=1)
        with open(d / "obs" / "1.csv", "w", newline="") as fh: w = csv.writer(fh); w.writerow(["obs_time_utc", "air_temp"]); w.writerows(rows)
        return U.run(d / "arch", d / "obs", d / "c.json", self.CFG, today=today, models=("gfs",))

    def test_daylight_saving_ends_2027_04_04(self):
        # made 02:30 AEDT on the 4th (+11), the last run of that local day = the forecast for the 5th, whose real local hours are +10
        st, n = self.build([(dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600)], dt.date(2027, 4, 8))
        self.assertEqual(n, 1); b = st["bins"][self.KEY]; self.assertEqual(b["n_days"], 1); self.assertAlmostEqual(b["corr"], 0.0, places=9)

    def test_daylight_saving_starts_2027_10_03(self):
        st, n = self.build([(dt.datetime(2027, 10, 2, 15, 30, tzinfo=dt.UTC), "2027-10-03T00:00", 36000)], dt.date(2027, 10, 7))     # 01:30 AEST on the 3rd (+10); the 4th is +11
        self.assertEqual(n, 1); b = st["bins"][self.KEY]; self.assertEqual(b["n_days"], 1); self.assertAlmostEqual(b["corr"], 0.0, places=9)

    def test_after_the_change_a_new_response_carries_the_new_offset(self):
        st, n = self.build([(dt.datetime(2027, 4, 4, 8, 45, tzinfo=dt.UTC), "2027-04-04T00:00", 36000)], dt.date(2027, 4, 9))        # fetched 18:45 AEST on the 4th (+10)
        self.assertEqual(n, 1); self.assertAlmostEqual(st["bins"][self.KEY]["corr"], 0.0, places=9)

    def test_normal_summer_and_winter_days(self):
        for fetched, first, off, today in ((dt.datetime(2026, 12, 9, 8, 45, tzinfo=dt.UTC), "2026-12-09T00:00", 39600, dt.date(2026, 12, 14)),
                                           (dt.datetime(2027, 7, 9, 8, 45, tzinfo=dt.UTC), "2027-07-09T00:00", 36000, dt.date(2027, 7, 14))):
            st, n = self.build([(fetched, first, off)], today); self.assertEqual(n, 1); self.assertAlmostEqual(st["bins"][self.KEY]["corr"], 0.0, places=9)

    def test_unreadable_labels_leave_the_file_out_and_report_it(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): st, n = self.build([(dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600)], dt.date(2027, 4, 8), drop_offset=True)
        self.assertEqual(n, 0); self.assertEqual(st["bins"], {}); self.assertIn("archive file left out", buf.getvalue()); self.assertIn("utc_offset_seconds", buf.getvalue())

if __name__ == "__main__": unittest.main()
