"""Receta returns the same values as the yaml files and as the old code copies it replaced. Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_receta"""
import csv, datetime as dt, math, tempfile, unittest
from pathlib import Path
import pandas as pd, yaml
from pgforecast import receta

ROOT = Path(__file__).resolve().parent.parent


class TestFromYaml(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text()); self.cal = yaml.safe_load((ROOT / "sites" / "bright" / "calendar.yaml").read_text())
        self.R = receta.site("bright")

    def test_site_values(self):
        self.assertEqual(self.R.timezone, self.cfg["timezone"]); self.assertEqual(self.R.launch_height_m, self.cfg["launch_height_m"])
        self.assertEqual(list(self.R.flying_window_local), self.cfg["flying_window_local"])

    def test_calendar_values(self):
        self.assertEqual(self.R.public_holidays, [str(d) for d in self.cal["public_holidays"]]); self.assertEqual(self.R.comp_events, self.cal["bright_open"])
        self.assertEqual(self.R.comp_distance_weight, self.cal["comp_distance_weight"]); self.assertEqual(self.R.unknown_months, {str(m) for m in self.cal["unknown_months"]})


class TestSameAsOldCode(unittest.TestCase):
    """The literal values the old copies held (scoreboard.py, forecast_error.py, weighting_review.py, daily_forecast.py, xcontest.py, creo_train.py, model_weights.py ...)."""
    R = receta.site("bright")

    def test_values(self):
        self.assertEqual(self.R.timezone, "Australia/Melbourne"); self.assertEqual(self.R.launch_height_m, 797)
        self.assertEqual(self.R.window_hours, (11, 16)); self.assertEqual(self.R.window_hour_range, range(11, 17))
        self.assertEqual(receta.MIN_HOURS_SCORED, 4); self.assertEqual(receta.MIN_HOURS_DASHBOARD, 1)
        self.assertEqual(receta.MODELS_DAILY, ["gfs_seamless", "ecmwf_ifs025", "icon_seamless", "bom_access_global"])
        self.assertEqual(receta.MODELS_SINGLE_RUNS, ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"])
        self.assertEqual(receta.MODELS_RANKED, ["ecmwf_ifs025", "gfs_seamless", "icon_seamless"])
        self.assertEqual(receta.TANDEM_CLASS, "T"); self.assertEqual(receta.XC_KM, 20); self.assertEqual(receta.MONTH_TOLERANCE, 2)
        self.assertEqual(receta.LABEL_START, "2022-01-01"); self.assertEqual(self.R.comp_distance_weight, 0.5)

    def test_window_string_test_matches_old(self):
        old = lambda s: "11:00" <= s <= "16:00"                       # daily_forecast.py before Receta
        for h in range(24):
            for m in (0, 30): s = f"{h:02d}:{m:02d}"; self.assertEqual(self.R.in_window_hhmm(s), old(s), s)

    def test_window_frame_matches_old(self):
        t = pd.Series(pd.date_range("2026-04-04 00:00", "2026-04-07 00:00", freq="h"))       # crosses the April daylight-saving change
        df = pd.DataFrame({"time_utc": t, "x": range(len(t))})
        loc = df["time_utc"].dt.tz_localize("UTC").dt.tz_convert("Australia/Melbourne")       # the old scoreboard window()
        old = df[(loc.dt.hour >= 11) & (loc.dt.hour <= 16)].copy(); old["date"] = loc[old.index].dt.strftime("%Y-%m-%d")
        pd.testing.assert_frame_equal(self.R.window(df), old)
        self.assertEqual(sorted(self.R.window(df).groupby("date").size().unique()), [6])

    def test_free_day(self):
        self.assertTrue(self.R.is_free_day("2024-02-03")); self.assertFalse(self.R.is_free_day("2024-02-05")); self.assertTrue(self.R.is_free_day("2024-01-26"))
        from pgforecast import scoreboard as SB
        self.assertIs(SB.is_free_day, receta.is_free_day)


class TestCalendarFile(unittest.TestCase):
    def _site(self, cal):
        d = Path(tempfile.mkdtemp()); (d / "sites" / "x").mkdir(parents=True)
        (d / "sites" / "x.yaml").write_text("timezone: Europe/Madrid\nlaunch_height_m: 1000\nflying_window_local: ['12:00', '17:00']\n")
        if cal is not None: (d / "sites" / "x" / "calendar.yaml").write_text(cal)
        return receta.Site("x", d)

    def test_missing_calendar(self):
        s = self._site(None); self.assertEqual((s.public_holidays, s.comp_events, s.unknown_months), ([], [], set())); self.assertEqual(s.window_hour_range, range(12, 18))

    def test_comp_weeks_need_a_weight(self):
        with self.assertRaises(ValueError): self._site("bright_open:\n  - {start: 2024-02-10, end: 2024-02-16}\n")


class TestTimeGateSettings(unittest.TestCase):
    def test_publish_delays_cover_the_run_log(self):
        """Recompute each model's largest publish delay from model_runs/log.csv; fails if a newer delay is larger than the one stored in Receta."""
        rows = list(csv.DictReader((ROOT / "model_runs" / "log.csv").read_text().splitlines()))
        worst = {}
        for r in rows: m = receta.RUN_LOG_NAMES[r["model"]]; worst[m] = max(worst.get(m, 0.0), float(r["delay_h"]))
        self.assertEqual(set(worst), set(receta.PUBLISH_DELAY_H))
        for m, d in worst.items(): self.assertLessEqual(d, receta.PUBLISH_DELAY_H[m], f"{m}: a delay of {d} h in log.csv is larger than Receta's {receta.PUBLISH_DELAY_H[m]} h")
        for m, d in worst.items(): self.assertLessEqual(receta.PUBLISH_DELAY_H[m], math.ceil(d) + 1, m)          # and not far above what was seen

    def test_cutoff(self):
        self.assertEqual(receta.cutoff_day_ahead("2026-01-10", 1), dt.datetime(2026, 1, 9, 8, 45, tzinfo=dt.timezone.utc))
        self.assertEqual(receta.cutoff_day_ahead("2026-01-10", 2), dt.datetime(2026, 1, 8, 8, 45, tzinfo=dt.timezone.utc))
        self.assertEqual(receta.cutoff_year_start(2024, "Australia/Melbourne"), dt.datetime(2023, 12, 31, 13, 0, tzinfo=dt.timezone.utc))   # AEDT midnight


if __name__ == "__main__": unittest.main()
