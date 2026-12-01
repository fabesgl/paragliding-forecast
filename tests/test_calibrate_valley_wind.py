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
    j = {"fetched_utc": "2026-11-19T08:45:00+00:00", "points": ["mystic_launch"], "response": [{"hourly": hourly(rain)}]}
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
if __name__ == "__main__": unittest.main()
