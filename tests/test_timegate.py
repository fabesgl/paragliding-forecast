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
                           "issue_time_utc": [U("2026-01-09 00:00"), U("2026-01-09 00:00"), U("2026-01-09 03:45"), U("2026-01-08 23:45"), pd.NaT, U("2026-01-08 00:00")]})
        g = TG.classify(df, CUT, "issue").tolist()
        self.assertEqual(g, [TG.PASS,           # 00 + 7 h = 07:00
                             TG.BLOCK,          # 00 + 9 h = 09:00, after 08:45
                             TG.PASS,           # 03:45 + 5 h = 08:45 exactly: known at the cut-off counts as known
                             TG.PASS,           # 23:45 + 9 h = 08:45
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
