"""Run: .venv/bin/python -m unittest tests.test_weighting_review -v"""
import csv, datetime as dt, gzip, io, contextlib, json, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
import weighting_review as W

def days_of(n, f_equal, f_weighted, obs=lambda i: 10.0 + i):
    """one station, n days, 6 hours each: forecasts as functions of the observation"""
    return {"st": {f"2026-12-{d + 1:02d}": [(f_equal(obs(d * 6 + h)), f_weighted(obs(d * 6 + h)), obs(d * 6 + h)) for h in range(6)] for d in range(n)}}

class T(unittest.TestCase):
    def test_stat_ignores_steady_bias(self):
        self.assertAlmostEqual(W.stat([(o + 3, o) for o in range(10, 20)], "add"), 0.0)
        self.assertAlmostEqual(W.stat([(o * 0.5, o) for o in range(10, 20)], "speed"), 0.0)
        self.assertIsNone(W.stat([(1, 1)], "add"))

    def test_weighted_better_is_helped(self):
        noise = [1, -1, 2, -2, 1, -1]
        by_day = days_of(40, lambda o: o + noise[int(o) % 6] * 3, lambda o: o + noise[int(o) % 6])
        days = sorted(by_day["st"]); imp = W.improvement(by_day, days, "add")
        self.assertGreater(imp, 0.5)
        res = W.review({("temperature_2m", "1-2 days"): by_day})
        self.assertEqual(res["temperature_2m"]["1-2 days"]["verdict"], "helped")

    def test_identical_blends_are_no_clear_difference(self):
        noise = [1, -1, 2, -2, 1, -1]
        by_day = days_of(40, lambda o: o + noise[int(o) % 6], lambda o: o + noise[int(o) % 6])
        self.assertEqual(W.review({("temperature_2m", "1-2 days"): by_day})["temperature_2m"]["1-2 days"]["verdict"], "no clear difference")

    def test_worse_is_hurt_and_few_days_is_not_enough(self):
        noise = [1, -1, 2, -2, 1, -1]
        by_day = days_of(40, lambda o: o + noise[int(o) % 6], lambda o: o + 3 * noise[int(o) % 6])
        self.assertEqual(W.review({("temperature_2m", "1-2 days"): by_day})["temperature_2m"]["1-2 days"]["verdict"], "hurt")
        few = days_of(3, lambda o: o + noise[int(o) % 6], lambda o: o + 3 * noise[int(o) % 6])
        self.assertEqual(W.review({("temperature_2m", "1-2 days"): few})["temperature_2m"]["1-2 days"]["verdict"], "not enough data")

class Stations(unittest.TestCase):
    def test_mystic_freeflightwx_station_is_not_a_bom_station(self):
        import yaml; cfg = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text()); pts = W.bom_points(cfg)
        self.assertNotIn("mystic_launch", pts); self.assertEqual(set(pts), {"mount_hotham", "falls_creek", "upwind_nw"})


class DaylightSavingArchive(unittest.TestCase):
    """TODO 37: the review pairs each archived forecast hour with the BOM observation of the SAME UTC hour, whichever UTC offset the response was labelled with.
    Forecast = observation = 10 + the UTC hour, so a one-hour mistake shows as a difference between forecast and observation."""
    CFG = {"id": "bright", "points": {"falls_creek": {"bom_station": 94903}}, "bom_stations": {94903: "Falls Creek"}}

    def collect(self, fetched, first, off, drop_offset=False):
        d = Path(tempfile.mkdtemp()); (d / "arch").mkdir(); (d / "obs").mkdir()
        t0 = dt.datetime.fromisoformat(first); utc = [t0 + dt.timedelta(hours=i) - dt.timedelta(seconds=off) for i in range(168)]
        hourly = {"time": [(t0 + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(168)], "temperature_2m_gfs": [10.0 + u.hour for u in utc]}
        resp = {"hourly": hourly} if drop_offset else {"utc_offset_seconds": off, "hourly": hourly}
        with gzip.open(d / "arch" / "a.json.gz", "wt") as fh: json.dump({"fetched_utc": fetched.isoformat(), "models_ok": ["gfs"], "points": ["falls_creek"], "response": [resp]}, fh)
        with open(d / "obs" / "94903.csv", "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["obs_time_utc", "air_temp"])
            for u in utc: w.writerows([[(u - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:00Z"), 10.0 + u.hour], [u.strftime("%Y-%m-%dT%H:%M:00Z"), 10.0 + u.hour]])
        return W.collect(d / "arch", d / "obs", self.CFG, W.blend.load(d / "none.json"))

    def pairs(self, data):
        return [r for (var, _), st in data.items() if var == "temperature_2m" for days in st.values() for rows in days.values() for r in rows]

    def test_both_clock_changes_pair_the_same_utc_hour(self):
        for fetched, first, off in ((dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600), (dt.datetime(2027, 10, 2, 15, 30, tzinfo=dt.UTC), "2027-10-03T00:00", 36000)):
            rows = self.pairs(self.collect(fetched, first, off)); self.assertGreater(len(rows), 20, first)
            for eq, wt, o in rows: self.assertEqual((eq, wt), (o, o), first)                       # forecast of the hour == observation of the hour

    def test_normal_day_is_unchanged(self):
        rows = self.pairs(self.collect(dt.datetime(2026, 12, 9, 8, 45, tzinfo=dt.UTC), "2026-12-09T00:00", 39600)); self.assertGreater(len(rows), 20)
        for eq, wt, o in rows: self.assertEqual((eq, wt), (o, o))

    def test_unreadable_labels_leave_the_file_out_and_report_it(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): data = self.collect(dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600, drop_offset=True)
        self.assertEqual(data, {}); self.assertIn("archive file left out", buf.getvalue())

if __name__ == "__main__": unittest.main()
