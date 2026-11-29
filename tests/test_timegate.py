"""Time gate (report mode) on made-up rows: pass / would block / can't tell, the publish delay, and the daylight-saving days.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_timegate"""
import unittest
from zoneinfo import ZoneInfo
import pandas as pd
from pgforecast import receta, timegate as TG

U = lambda s: pd.Timestamp(s, tz="UTC")
CUT = U("2026-01-09 08:45")            # day-ahead cut-off for 2026-01-10, lead 1


class TestKinds(unittest.TestCase):
    def test_issue_time_plus_publish_delay(self):
        df = pd.DataFrame({"model": ["gfs_seamless", "ecmwf_ifs025", "icon_seamless", "ecmwf_ifs025", "gfs_seamless", "bom_access_global"],
                           "issue_time_utc": [U("2026-01-09 00:00"), U("2026-01-09 00:30"), U("2026-01-09 03:45"), U("2026-01-09 00:15"), pd.NaT, U("2026-01-08 00:00")]})
        g = TG.classify(df, CUT, "issue").tolist()
        self.assertEqual(g, [TG.PASS,           # 00 + 7 h = 07:00
                             TG.BLOCK,          # 00:30 + 8.5 h = 09:00, after 08:45
                             TG.PASS,           # 03:45 + 5 h = 08:45 exactly: known at the cut-off counts as known
                             TG.PASS,           # 00:15 + 8.5 h = 08:45 exactly
                             TG.UNKNOWN,        # no issue time
                             TG.UNKNOWN])       # ACCESS-G: no publish delay known

    def test_prev_bound_never_blocks(self):
        df = pd.DataFrame({"model": ["gfs_seamless", "ecmwf_ifs025", "bom_access_global"], "lead_days": [1, 1, 1],
                           "valid_time_utc": [U("2026-01-10 01:00"), U("2026-01-10 01:00"), U("2026-01-10 01:00")]})
        # bound = valid - 24 h + delay: GFS 08:00 (<= 08:45: pass), ECMWF 10:00 (could still have been an earlier run: can't tell), ACCESS-G no delay
        self.assertEqual(TG.classify(df, CUT, "prev").tolist(), [TG.PASS, TG.UNKNOWN, TG.UNKNOWN])
        df["lead_days"] = 2; self.assertEqual(TG.classify(df, CUT, "prev").tolist()[:2], [TG.PASS, TG.PASS])

    def test_no_issue_time(self):
        df = pd.DataFrame({"valid_time_utc": [U("2020-01-01"), U("2030-01-01")]})
        self.assertEqual(TG.classify(df, CUT, "none").tolist(), [TG.UNKNOWN, TG.UNKNOWN])

    def test_events_and_barra(self):
        ev = pd.DataFrame({"valid_time_utc": [U("2026-01-09 02:00"), U("2026-01-09 08:45"), U("2026-01-09 09:00")]})
        self.assertEqual(TG.classify(ev, CUT, "event").tolist(), [TG.PASS, TG.PASS, TG.BLOCK])
        b = pd.DataFrame({"valid_time_utc": [U("2026-01-09 07:30"), U("2026-01-09 08:30"), U("2026-01-09 08:00")]})     # hourly means end 30 min after the HH:30 stamp
        self.assertEqual(TG.classify(b, CUT, "barra").tolist(), [TG.PASS, TG.BLOCK, TG.PASS])

    def test_naive_times_are_utc_and_cutoff_series(self):
        ev = pd.DataFrame({"valid_time_utc": pd.to_datetime(["2026-01-09 02:00", "2026-01-09 02:00"])})
        cuts = pd.Series([pd.Timestamp("2026-01-09 01:00"), pd.Timestamp("2026-01-09 03:00")])
        self.assertEqual(TG.classify(ev, cuts, "event").tolist(), [TG.BLOCK, TG.PASS])

    def test_summary(self):
        g = pd.Series([TG.PASS, TG.BLOCK, TG.PASS]); d = pd.Series(["2026-01-02", "2026-01-05", "2026-01-01"])
        s = TG.summary(g, d); self.assertEqual(s[TG.PASS], (2, "2026-01-01", "2026-01-02")); self.assertEqual(s[TG.UNKNOWN], (0, None, None))


class TestModelDayGate(unittest.TestCase):
    """The walk-forward test side: a model is used for a day only if every window hour passes; a day with no model left is dropped."""

    def frame(self, rows):
        """rows: (model, local date, UTC valid hour, run issue time). The window hours of local day 2026-01-10 (AEDT) are 00:00-05:00 UTC."""
        return pd.DataFrame([dict(model=m, date=d, time_utc=pd.Timestamp(t), issue_time_utc=U(i)) for m, d, t, i in rows])

    def hours(self, model, date, start, issue, n=6):
        return [(model, date, pd.Timestamp(start) + pd.Timedelta(hours=h), issue) for h in range(n)]

    def test_ecmwf_8_5_h_passes_a_00_utc_run_at_the_cutoff(self):
        self.assertEqual(receta.PUBLISH_DELAY_H["ecmwf_ifs025"], 8.5)
        df = pd.DataFrame({"model": ["ecmwf_ifs025"], "issue_time_utc": [U("2026-01-09 00:00")]})        # 00 UTC + 8.5 h = 08:30 UTC <= 08:45 UTC
        self.assertEqual(TG.classify(df, CUT, "issue").tolist(), [TG.PASS])
        late = pd.DataFrame({"model": ["ecmwf_ifs025"], "issue_time_utc": [U("2026-01-09 00:30")]})       # 09:00 UTC: after the cut-off
        self.assertEqual(TG.classify(late, CUT, "issue").tolist(), [TG.BLOCK])

    def test_a_failing_hour_leaves_the_model_out_for_that_day(self):
        rows = self.hours("gfs_seamless", "2026-01-10", "2026-01-10 00:00", "2026-01-09 00:00") + self.hours("ecmwf_ifs025", "2026-01-10", "2026-01-10 00:00", "2026-01-09 00:00")
        df = self.frame(rows); df.loc[(df["model"] == "ecmwf_ifs025") & (df.index == 8), "issue_time_utc"] = U("2026-01-09 06:00")        # ONE ecmwf hour is from a later run (known 14:30 UTC)
        kept, st = TG.gate_frame(df, "issue", 1)
        self.assertEqual(sorted(kept["model"].unique()), ["gfs_seamless"]); self.assertEqual(len(kept), 6)
        self.assertEqual(st["models"], {"ecmwf_ifs025": (0, 1), "gfs_seamless": (1, 1)}); self.assertEqual((st["days_before"], st["days_after"]), (1, 1))
        self.assertEqual(list(kept.columns), list(df.columns)); self.assertTrue(kept.index.is_monotonic_increasing)

    def test_a_day_with_no_model_left_is_dropped(self):
        rows = (self.hours("gfs_seamless", "2026-01-10", "2026-01-10 00:00", "2026-01-09 06:00") + self.hours("ecmwf_ifs025", "2026-01-10", "2026-01-10 00:00", "2026-01-09 06:00")    # both from the 06 UTC run: too late
                + self.hours("gfs_seamless", "2026-01-11", "2026-01-11 00:00", "2026-01-10 00:00"))                                                                                   # day 2: GFS from the 00 UTC run of D-1, fine
        # lead 1: day D's cut-off is 08:45 UTC on D-1; the 06 UTC run + 7 h = 13:00 UTC D-1 is after it for day 1, and the 2026-01-10 00 UTC run + 7 h = 07:00 UTC passes for day 2
        kept, st = TG.gate_frame(self.frame(rows), "issue", 1)
        self.assertEqual(sorted(kept["date"].unique()), ["2026-01-11"]); self.assertEqual((st["days_before"], st["days_after"]), (2, 1))

    def test_prev_rows_never_pass_all_six_hours(self):
        """Previous Runs rows: only the first window hours of a day can be shown to be on time, so the whole model-day is left out."""
        rows = [("gfs_seamless", "2026-01-10", pd.Timestamp("2026-01-10 00:00") + pd.Timedelta(hours=h), None) for h in range(6)]      # window hours 00:00-05:00 UTC
        df = self.frame(rows).drop(columns="issue_time_utc")
        kept, st = TG.gate_frame(df, "prev", 1)       # bound = valid - 24 h + 7 h: 07:00 UTC D-1 (<= 08:45) for hour 00 and 01:00 .. 05:00 -> 08:00-12:00; only the first two pass
        self.assertTrue(kept.empty); self.assertEqual(st["days_after"], 0); self.assertEqual(st["models"], {"gfs_seamless": (0, 1)})


class TestDaylightSaving(unittest.TestCase):
    def test_cutoff_local_time_moves_with_the_clock(self):
        """The cut-off is fixed in UTC (the cron is UTC): 19:45 local in daylight time, 18:45 in standard time, on each side of both changes."""
        days = pd.Series(["2026-04-05", "2026-04-06", "2026-10-04", "2026-10-05"]); c = TG.day_ahead_cutoffs(days, 1)
        loc = [t.tz_convert(ZoneInfo("Australia/Melbourne")) for t in c]
        self.assertEqual([t.strftime("%Y-%m-%d %H:%M") for t in loc], ["2026-04-04 19:45", "2026-04-05 18:45", "2026-10-03 18:45", "2026-10-04 19:45"])
        self.assertEqual(list(c), [receta.cutoff_day_ahead(d, 1) for d in days])

    def test_rows_on_the_april_change(self):
        """Forecast hours of 2026-04-05 (clocks go back at 03:00 AEDT) keep 6 window hours, and a run is judged against that day's cut-off."""
        R = receta.site("bright")
        t = pd.Series(pd.date_range("2026-04-04 12:00", "2026-04-05 12:00", freq="h"))
        df = R.window(pd.DataFrame({"time_utc": t, "model": "gfs_seamless", "issue_time_utc": U("2026-04-04 00:00")}))
        self.assertEqual(df.groupby("date").size().to_dict(), {"2026-04-05": 6})
        self.assertEqual(df["time_utc"].min(), pd.Timestamp("2026-04-05 01:00"))          # 11:00 AEST
        g = TG.classify(df, TG.day_ahead_cutoffs(df["date"], 1), "issue")                  # 00 UTC 04-04 + 7 h = 07:00 UTC <= 08:45 UTC 04-04
        self.assertTrue((g == TG.PASS).all())
        df["issue_time_utc"] = U("2026-04-04 06:00")                                        # 06 UTC run + 7 h = 13:00 UTC, after the cut-off
        self.assertTrue((TG.classify(df, TG.day_ahead_cutoffs(df["date"], 1), "issue") == TG.BLOCK).all())


if __name__ == "__main__": unittest.main()
