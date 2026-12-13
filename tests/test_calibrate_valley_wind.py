"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_calibrate_valley_wind -v
Forecast-rain filter of the valley-wind check (stations with no rain reading)."""
import csv, datetime as dt, gzip, importlib.util, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("cvw", ROOT / "scripts" / "calibrate_valley_wind.py"); cvw = importlib.util.module_from_spec(spec); spec.loader.exec_module(cvw)

DAY = "2026-11-20"
def hourly(rain):
    times = [f"{DAY}T{h:02d}:00" for h in range(24)]
    h = {"time": times}
    for m in cvw.MODELS: h[f"precipitation_{m}"] = [rain if "12:00" <= t[11:16] <= "16:00" else 0 for t in times] if rain is not None else [None] * 24
    return h

def setup(tmp, rain, rain_trace=""):
    arch = Path(tmp) / "arch"; arch.mkdir()
    j = {"fetched_utc": "2026-11-19T08:45:00+00:00", "points": ["mystic_launch"], "response": [{"utc_offset_seconds": 39600, "hourly": hourly(rain)}]}
    with gzip.open(arch / "a.json.gz", "wt") as f: json.dump(j, f)
    obs = Path(tmp) / "obs.csv"
    with open(obs, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["obs_time_utc", "wind_dir", "wind_spd_kmh", "rain_trace"])
        for k in range(8): w.writerow([f"2026-11-20T0{1 + k % 4}:{10 * k % 60:02d}:00Z", "N", 10, rain_trace])      # 12-16 Melbourne (UTC+11)
    return arch, obs

def go(rain, rain_trace=""):
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cvw, "forecast_thermal", return_value=2.0):
        arch, obs = setup(tmp, rain, rain_trace)
        return cvw.run(arch, obs, "Australia/Melbourne", {}, 0, today=dt.date(2026, 12, 1))

class T(unittest.TestCase):
    def test_dry_low_rain_kept(self):
        r = go(0.1); self.assertEqual((r["n_days"], r["skipped_forecast_rain"]), (1, 0))    
    def test_dry_total_04(self):
        self.assertAlmostEqual(cvw.forecast_rain_mm(hourly(0.08), DAY), 0.4)
        self.assertEqual(go(0.08)["n_days"], 1)
    def test_wet_skipped(self):
        r = go(0.2); self.assertAlmostEqual(cvw.forecast_rain_mm(hourly(0.2), DAY), 1.0)
        self.assertEqual((r["n_days"], r["skipped_forecast_rain"]), (0, 1))
    def test_missing_skipped(self):
        r = go(None); self.assertEqual((r["n_days"], r["skipped_forecast_rain"]), (0, 1))
    def test_station_rain_reading_keeps_old_logic(self):
        r = go(5.0, "0.0"); self.assertEqual((r["n_days"], r["skipped_forecast_rain"]), (1, 0))   # own reading says dry; forecast ignored
        r = go(0.0, "0.4"); self.assertEqual((r["n_days"], r["skipped_forecast_rain"]), (0, 0))   # own reading says wet


class DaylightSavingArchive(unittest.TestCase):
    """TODO 37: the forecast hours the check reads (12:00-16:00 local on the target day) are the REAL local hours, whichever UTC offset the response was labelled with."""
    def hourly_for(self, first, off, n=168):
        t0 = dt.datetime.fromisoformat(first); labels = [(t0 + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
        utc = [t0 + dt.timedelta(hours=i) - dt.timedelta(seconds=off) for i in range(n)]
        return labels, utc

    def run_check(self, fetched, first, off, day, drop_offset=False):
        labels, utc = self.hourly_for(first, off)
        h = {"time": labels}
        for m in cvw.MODELS: h[f"precipitation_{m}"] = [0.0] * len(labels); h[f"wind_speed_10m_{m}"] = [10.0 + u.hour for u in utc]            # marks each value with its UTC hour
        resp = {"hourly": h} if drop_offset else {"utc_offset_seconds": off, "hourly": h}
        seen = []
        def fake(hourly, d, rules, elev):
            idx = [i for i, t in enumerate(hourly["time"]) if t[:10] == d and "12:00" <= t[11:16] <= "16:00"]; seen.append((len(idx), [hourly["wind_speed_10m_gfs_seamless"][i] for i in idx])); return 2.0
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cvw, "forecast_thermal", side_effect=fake):
            arch = Path(tmp) / "arch"; arch.mkdir()
            with gzip.open(arch / "a.json.gz", "wt") as fh: json.dump({"fetched_utc": fetched.isoformat(), "points": ["mystic_launch"], "response": [resp]}, fh)
            obs = Path(tmp) / "obs.csv"
            with open(obs, "w", newline="") as fh:
                w = csv.writer(fh); w.writerow(["obs_time_utc", "wind_dir", "wind_spd_kmh", "rain_trace"])
                for k in range(8): w.writerow([f"{day}T0{1 + k % 4}:{10 * k % 60:02d}:00Z", "N", 10, ""])                                    # 12-16 AEST/AEDT depending on the date; rain-free
            res = cvw.run(arch, obs, "Australia/Melbourne", {}, 0, today=dt.date.fromisoformat(day) + dt.timedelta(days=3))
        return res, seen

    def test_after_the_change_back_to_standard_time(self):
        # target day 2027-04-05 (+10): its real local 12:00-16:00 is 02:00Z-06:00Z; the response is labelled +11 (made 02:30 AEDT on the 4th)
        res, seen = self.run_check(dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600, "2027-04-05")
        self.assertEqual(seen, [(5, [12.0, 13.0, 14.0, 15.0, 16.0])]); self.assertEqual(res["n_days"], 1)

    def test_after_the_change_to_daylight_time(self):
        res, seen = self.run_check(dt.datetime(2027, 10, 2, 15, 30, tzinfo=dt.UTC), "2027-10-03T00:00", 36000, "2027-10-04")      # target day +11: 12:00-16:00 local = 01:00Z-05:00Z
        self.assertEqual(seen, [(5, [11.0, 12.0, 13.0, 14.0, 15.0])]); self.assertEqual(res["n_days"], 1)

    def test_normal_day_is_unchanged(self):
        res, seen = self.run_check(dt.datetime(2026, 12, 9, 8, 45, tzinfo=dt.UTC), "2026-12-09T00:00", 39600, "2026-12-10")
        self.assertEqual(seen, [(5, [11.0, 12.0, 13.0, 14.0, 15.0])]); self.assertEqual(res["n_days"], 1)

    def test_unreadable_labels_leave_the_file_out_and_report_it(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): res, seen = self.run_check(dt.datetime(2027, 4, 3, 15, 30, tzinfo=dt.UTC), "2027-04-04T00:00", 39600, "2027-04-05", drop_offset=True)
        self.assertEqual(seen, []); self.assertEqual(res["n_days"], 0); self.assertIn("archive file left out", buf.getvalue())

if __name__ == "__main__": unittest.main()
