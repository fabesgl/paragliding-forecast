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
        self.assertEqual(receta.MODELS_DAILY, ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"])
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


class TestSeasonalWindow(unittest.TestCase):
    """TODO 21: seasonal windows exist but are OFF (flying_window_mode: fixed)."""
    SEASONAL = "flying_window_mode: seasonal\nflying_window_seasonal: {summer: ['10:00','20:00'], autumn: ['11:00','16:00'], winter: ['12:00','14:00'], spring: ['11:00','17:00']}\n"
    DATES = {"summer": "2026-01-15", "autumn": "2026-04-15", "winter": "2026-07-15", "spring": "2026-10-15"}
    HOURS = {"summer": (10, 20), "autumn": (11, 16), "winter": (12, 14), "spring": (11, 17)}

    def _site(self, extra):
        d = Path(tempfile.mkdtemp()); (d / "sites").mkdir()
        (d / "sites" / "x.yaml").write_text("timezone: Australia/Melbourne\nlaunch_height_m: 797\nflying_window_local: ['11:00', '16:00']\n" + extra); return receta.Site("x", d)

    def _frame(self, date):
        t = pd.date_range(pd.Timestamp(date) - pd.Timedelta(days=1), periods=72, freq="h"); return pd.DataFrame({"time_utc": t})

    def test_live_site_is_fixed(self):
        self.assertEqual(receta.site("bright").window_mode, "fixed")

    def test_fixed_mode_same_hours_every_season(self):
        s = self._site("flying_window_mode: fixed\n" + self.SEASONAL.split("\n", 1)[1]); fx = self._site("")
        for season, date in self.DATES.items():
            df = self._frame(date); a = s.window(df); b = fx.window(df)
            pd.testing.assert_frame_equal(a, b)
            loc = a["time_utc"].dt.tz_localize("UTC").dt.tz_convert("Australia/Melbourne"); self.assertEqual(set(loc.dt.hour), set(range(11, 17)), season)
            self.assertEqual(s.in_window_hhmm("16:00", date), True); self.assertEqual(s.in_window_hhmm("16:30", date), False); self.assertEqual(s.min_hours_scored(date), 4); self.assertEqual(s.min_hours_dashboard(date), 1)

    def test_seasonal_hours_each_season(self):
        s = self._site(self.SEASONAL)
        for season, date in self.DATES.items():
            w = s.window(self._frame(date)); w = w[w["date"] == date]; hrs = w["time_utc"].dt.tz_localize("UTC").dt.tz_convert("Australia/Melbourne").dt.hour
            self.assertEqual(list(hrs), list(range(self.HOURS[season][0], self.HOURS[season][1] + 1)), season)
            self.assertEqual(s.window_hours_for(date), self.HOURS[season])
        self.assertTrue(s.in_window_hhmm("19:30", "2026-01-15")); self.assertFalse(s.in_window_hhmm("19:30", "2026-07-15")); self.assertEqual(s.window_local("2026-12-01"), ("10:00", "20:00"))

    def test_seasonal_daylight_saving_dates(self):
        s = self._site(self.SEASONAL)
        for date, first_utc in (("2026-04-05", "2026-04-05 00:00"), ("2026-10-04", "2026-10-04 01:00")):       # DST ends 5 Apr (autumn), starts 4 Oct (spring)
            w = s.window(self._frame(date)); w = w[w["date"] == date]; loc = w["time_utc"].dt.tz_localize("UTC").dt.tz_convert("Australia/Melbourne")
            self.assertEqual(list(loc.dt.hour), list(range(11, 17)) if date == "2026-04-05" else list(range(11, 18)))
        w = s.window(self._frame("2026-02-01")); w = w[w["date"] == "2026-02-01"]; self.assertEqual(w["time_utc"].iloc[0], pd.Timestamp("2026-01-31 23:00"))   # 10:00 AEDT = 23:00 UTC

    def test_seasonal_hour_counts_use_the_share(self):
        s = self._site(self.SEASONAL)
        self.assertEqual({k: s.min_hours_scored(d) for k, d in self.DATES.items()}, {"summer": 8, "autumn": 4, "winter": 2, "spring": 5})      # ceil(4/6 x 11, 6, 3, 7)
        self.assertEqual({k: s.min_hours_dashboard(d) for k, d in self.DATES.items()}, {"summer": 2, "autumn": 1, "winter": 1, "spring": 2})   # ceil(1/6 x 11, 6, 3, 7)
        self.assertEqual(receta.share_ceil(4, 3), 2)

    def test_seasonal_needs_all_seasons(self):
        with self.assertRaises(ValueError): self._site("flying_window_mode: seasonal\nflying_window_seasonal: {summer: ['10:00','20:00']}\n")
        with self.assertRaises(ValueError): self._site("flying_window_mode: sometimes\n")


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


class TestLabelledHours(unittest.TestCase):
    """TODO 37: Open-Meteo labels a whole response with ONE UTC offset; the real local clock comes from the UTC instant. Both Victorian clock changes."""
    TZ = "Australia/Melbourne"
    @staticmethod
    def labels(first, n):
        t0 = dt.datetime.fromisoformat(first); return [(t0 + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]

    def test_daylight_saving_ends_2027_04_04_request_made_in_daylight_time(self):
        lab = self.labels("2027-04-04T00:00", 168); u = receta.labelled_hours_to_utc(lab, 39600, self.TZ)           # request just after midnight AEDT: +11 on every label
        self.assertEqual(u[0], dt.datetime(2027, 4, 3, 13, 0, tzinfo=dt.timezone.utc)); self.assertEqual(len(set(u)), 168)
        loc = receta.local_strings(u, self.TZ)
        self.assertEqual(loc[:5], ["2027-04-04T00:00", "2027-04-04T01:00", "2027-04-04T02:00", "2027-04-04T02:00", "2027-04-04T03:00"])      # the repeated hour is kept, in order
        i = lab.index("2027-04-07T11:00")                                                                            # a day after the change: the label says 11:00 (+11), the real clock says 10:00 (+10)
        self.assertEqual((loc[i], u[i]), ("2027-04-07T10:00", dt.datetime(2027, 4, 7, 0, 0, tzinfo=dt.timezone.utc)))

    def test_daylight_saving_starts_2027_10_03_request_made_in_standard_time(self):
        lab = self.labels("2027-10-03T00:00", 168); u = receta.labelled_hours_to_utc(lab, 36000, self.TZ)           # request just after midnight AEST: +10 on every label
        loc = receta.local_strings(u, self.TZ)
        self.assertEqual(loc[:4], ["2027-10-03T00:00", "2027-10-03T01:00", "2027-10-03T03:00", "2027-10-03T04:00"])     # 02:00 does not exist and is not invented
        self.assertEqual(len(set(u)), 168)
        i = lab.index("2027-10-05T11:00")                                                                            # the label says 11:00 (+10), the real clock says 12:00 (+11)
        self.assertEqual((loc[i], u[i]), ("2027-10-05T12:00", dt.datetime(2027, 10, 5, 1, 0, tzinfo=dt.timezone.utc)))

    def test_normal_days_are_unchanged(self):
        for first, off in (("2026-12-10T00:00", 39600), ("2027-07-10T00:00", 36000)):
            lab = self.labels(first, 168); self.assertEqual(receta.local_strings(receta.labelled_hours_to_utc(lab, off, self.TZ), self.TZ), lab)
        _, loc = receta.response_hours({"time": self.labels("2026-12-10T00:00", 24)}, 39600, self.TZ); self.assertEqual(loc, self.labels("2026-12-10T00:00", 24))

    def test_nothing_is_guessed(self):
        lab = self.labels("2027-04-04T00:00", 6)
        for bad in (None, "39600", 39600.0, True, 0, 7200, -36000):
            with self.assertRaises(receta.TimeLabelError, msg=repr(bad)): receta.labelled_hours_to_utc(lab, bad, self.TZ)     # missing, wrong type, not an offset of the zone
        for bad in (["2027-04-04T00:00", "2027-04-04T02:00"], ["2027-04-04T00:00", "2027-04-04T00:00"], ["2027-04-04T02:00", "2027-04-04T01:00"]):
            with self.assertRaises(receta.TimeLabelError): receta.labelled_hours_to_utc(bad, 39600, self.TZ)               # a skipped, repeated or backward hour in the labels
        for bad in (["not a time"], [None], ["2027-04-04T00:00+11:00"]):
            with self.assertRaises(receta.TimeLabelError): receta.labelled_hours_to_utc(bad, 39600, self.TZ)
        self.assertEqual(receta.labelled_hours_to_utc([], 39600, self.TZ), [])
        self.assertTrue(issubclass(receta.TimeLabelError, ValueError))

class TestBatchC(unittest.TestCase):
    """M4 Batch C (2026-12-14): sensitivity delays kept apart from the operational ones, local cut-offs across both clock changes, the release schedule."""
    TZ = "Australia/Melbourne"
    U = staticmethod(lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc))

    def test_receipt_contradictions(self):
        """Correction 3: the one consistency rule for request start, confirmed receipt and estimated receipt bound (None = not recorded, never a contradiction)."""
        s, r, b = self.U(2026, 12, 14, 9), self.U(2026, 12, 14, 9, 10), self.U(2026, 12, 14, 9, 20)
        self.assertEqual(receta.receipt_contradictions(s, r, b), []); self.assertEqual(receta.receipt_contradictions(None, None, None), [])
        self.assertEqual(receta.receipt_contradictions(r, s), ["confirmed receipt before the request started"])
        self.assertEqual(receta.receipt_contradictions(r, None, s), ["estimated receipt bound before the request started"])
        self.assertEqual(receta.receipt_contradictions(s, b, r), ["confirmed receipt after the estimated receipt bound"])
        with self.assertRaises(ValueError): receta.receipt_contradictions(dt.datetime(2026, 12, 14, 9), r)      # naive time

    def test_sensitivity_delays_are_separate_and_operational_ones_unchanged(self):
        self.assertEqual(receta.SENSITIVITY_DELAY_H, {"gfs_seamless": 8.5, "ecmwf_ifs025": 9, "icon_seamless": 10.5})
        self.assertEqual(receta.PUBLISH_DELAY_H, {"ecmwf_ifs025": 8.5, "gfs_seamless": 7, "icon_seamless": 5})            # not changed by the sensitivity test
        self.assertIs(receta.GATE_PROFILES["original"]["delays"], receta.PUBLISH_DELAY_H); self.assertIsNone(receta.GATE_PROFILES["original"]["cutoff_local"])
        self.assertIsNone(receta.GATE_PROFILES["sensitivity"]["cutoff_local"]); self.assertEqual(receta.GATE_PROFILES["evening21"]["cutoff_local"], "21:00")
        for m in receta.MODELS_SINGLE_RUNS: self.assertGreaterEqual(receta.SENSITIVITY_DELAY_H[m], receta.PUBLISH_DELAY_H[m])  # conservative: never earlier
        self.assertIn("ASSUMED", receta.ESTIMATED_AVAILABILITY_LABEL); self.assertIn("PROVISIONAL", receta.SENSITIVITY_LABEL)

    def test_local_clock_to_utc_both_offsets_and_both_changes(self):
        f = receta.local_clock_to_utc
        self.assertEqual(f("2026-12-14", "21:00", self.TZ), self.U(2026, 12, 14, 10, 0))                      # AEDT +11
        self.assertEqual(f("2026-07-14", "21:00", self.TZ), self.U(2026, 7, 14, 11, 0))                       # AEST +10
        self.assertEqual(f("2027-04-04", "01:30", self.TZ), self.U(2027, 4, 3, 14, 30))                       # before the change back: AEDT
        self.assertEqual(f("2027-04-04", "03:00", self.TZ), self.U(2027, 4, 3, 17, 0))                        # after it: AEST
        self.assertEqual(f("2026-10-04", "03:00", self.TZ), self.U(2026, 10, 3, 16, 0))                       # after the change forward: AEDT
        for d, t in (("2026-10-04", "02:30"), ("2027-10-03", "02:00"), ("2027-04-04", "02:30"), ("2027-04-04", "02:00")):
            with self.assertRaises(ValueError, msg=(d, t)): f(d, t, self.TZ)                                   # skipped or repeated clock time: never guessed
        for bad in ("2:30", "21-00", "21:0", None, 2100):
            with self.assertRaises(ValueError): f("2026-12-14", bad, self.TZ)

    def test_cutoff_local_is_the_previous_evening(self):
        self.assertEqual(receta.cutoff_local("2026-12-15", 1, "21:00", self.TZ), self.U(2026, 12, 14, 10, 0))
        self.assertEqual(receta.cutoff_local("2027-04-04", 1, "21:00", self.TZ), self.U(2027, 4, 3, 10, 0))   # 3 April still AEDT
        self.assertEqual(receta.cutoff_local("2027-04-05", 1, "21:00", self.TZ), self.U(2027, 4, 4, 11, 0))   # 4 April evening AEST
        self.assertEqual(receta.cutoff_local("2027-10-04", 1, "21:00", self.TZ), self.U(2027, 10, 3, 10, 0))  # 3 October evening AEDT
        self.assertEqual(receta.cutoff_local("2026-12-16", 2, "21:00", self.TZ), self.U(2026, 12, 14, 10, 0))
        self.assertEqual(receta.cutoff_local("2026-12-15"), self.U(2026, 12, 14, 10, 0))                       # default: 21:00 on D-1, site zone
        for d in ("2026-12-15", "2027-04-04", "2027-07-01"):                                                    # always on the previous local day, before local midnight
            c = receta.cutoff_local(d, 1, "21:00", self.TZ).astimezone(receta.ZoneInfo(self.TZ)); self.assertEqual(c.date(), dt.date.fromisoformat(d) - dt.timedelta(days=1))

    def test_release_schedule(self):
        self.assertEqual([r[0] for r in receta.RELEASES], ["06:00", "09:00", "18:00", "21:00"])
        self.assertEqual([(r[2], r[3]) for r in receta.RELEASES], [(0, False), (0, True), (1, False), (1, True)])
        self.assertEqual(receta.HEADLINE_CUTOFF_LOCAL, "21:00"); self.assertEqual(receta.JOB_TIMEOUT_MIN, 150)
        wf = (ROOT / ".github" / "workflows" / "daily.yml").read_text(); self.assertIn(f"timeout-minutes: {receta.JOB_TIMEOUT_MIN}", wf)


if __name__ == "__main__": unittest.main()
