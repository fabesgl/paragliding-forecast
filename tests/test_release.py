"""Release schedule, forecast-input selection, receipt evidence, fingerprints and run labels (M4 Batch C: TODO 26, 38, 39) on made-up collections.
Covers: flying-window hours and release times across both daylight-saving changes, the 21:00 headline cut-off, coverage before selection, the previous-evening cut-off
(same-day data never qualify), future-information leakage, receipt kinds (confirmed / bounded estimate / unknown), stale and changed labels, refresh decisions, Git receipt bounds.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_release"""
import datetime as dt, gzip, json, os, subprocess, tempfile, unittest
from pathlib import Path
from pgforecast import receta, release as RL

U = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=dt.UTC)
SITE = receta.site("bright")
H = dt.timedelta(hours=1)


def values(start, n, wind=12.0, temp=20.0, drop_wind=(), bump=None):
    """{point: {var: {hour: value}}} for n hours from `start` (aware UTC). drop_wind: hours with no launch wind; bump: (hour, delta) changes one temperature."""
    hrs = [start + i * H for i in range(n)]
    w = {h: (None if h in drop_wind else wind) for h in hrs}; t = {h: temp + (bump[1] if bump and h == bump[0] else 0) for h in hrs}
    return {"mystic_launch": {"wind_speed_10m": w, "temperature_2m": t}, "bright_valley": {"wind_speed_10m": {h: 5.0 for h in hrs}}}


def col(sid, req, rec=None, bound=None, label=None, start=U("2026-12-13T13:00"), n=96, **kw):
    return RL.Collection(sid, "gfs_seamless", U(req), values(start, n, **kw), U(rec) if rec else None, U(bound) if bound else None, "test", label)


class WindowAndReleases(unittest.TestCase):
    def test_window_hours_in_utc_summer_winter_and_both_changes(self):
        self.assertEqual(RL.window_hours_utc(SITE, "2026-12-15"), [U("2026-12-15T00:00") + i * H for i in range(6)])          # AEDT: 11:00 = 00:00 UTC
        self.assertEqual(RL.window_hours_utc(SITE, "2026-07-15"), [U("2026-07-15T01:00") + i * H for i in range(6)])          # AEST: 11:00 = 01:00 UTC
        self.assertEqual(RL.window_hours_utc(SITE, "2027-04-04")[0], U("2027-04-04T01:00"))                                    # clocks went back at 03:00: AEST
        self.assertEqual(RL.window_hours_utc(SITE, "2026-10-04")[0], U("2026-10-04T00:00"))                                    # clocks went forward at 02:00: AEDT
        self.assertEqual(len(RL.window_hours_utc(SITE, "2027-04-04")), 6)

    def test_release_times(self):
        r = RL.releases_for(SITE, "2026-12-14")
        self.assertEqual([(x.local_time, x.utc, x.target_day.isoformat(), x.refresh_only) for x in r],
                         [("06:00", U("2026-12-13T19:00"), "2026-12-14", False), ("09:00", U("2026-12-13T22:00"), "2026-12-14", True),
                          ("18:00", U("2026-12-14T07:00"), "2026-12-15", False), ("21:00", U("2026-12-14T10:00"), "2026-12-15", True)])

    def test_release_times_on_the_daylight_saving_days(self):
        # 2027-04-04: clocks go back at 03:00 AEDT -> 02:00 AEST; every release is after the change (AEST, +10)
        self.assertEqual([x.utc for x in RL.releases_for(SITE, "2027-04-04")], [U("2027-04-03T20:00"), U("2027-04-03T23:00"), U("2027-04-04T08:00"), U("2027-04-04T11:00")])
        self.assertEqual(RL.releases_for(SITE, "2027-04-03")[0].utc, U("2027-04-02T19:00"))                                    # the day before: still AEDT (+11)
        # 2026-10-04 and 2027-10-03: clocks go forward at 02:00 AEST -> 03:00 AEDT
        self.assertEqual([x.utc for x in RL.releases_for(SITE, "2026-10-04")], [U("2026-10-03T19:00"), U("2026-10-03T22:00"), U("2026-10-04T07:00"), U("2026-10-04T10:00")])
        self.assertEqual(RL.releases_for(SITE, "2026-10-03")[0].utc, U("2026-10-02T20:00"))
        self.assertEqual(RL.releases_for(SITE, "2027-10-03")[3].utc, U("2027-10-03T10:00"))

    def test_headline_cutoff_is_21_local_on_the_previous_day(self):
        self.assertEqual(RL.headline_cutoff(SITE, "2026-12-15"), U("2026-12-14T10:00"))
        self.assertEqual(RL.headline_cutoff(SITE, "2027-04-04"), U("2027-04-03T10:00"))       # D-1 is still AEDT
        self.assertEqual(RL.headline_cutoff(SITE, "2027-04-05"), U("2027-04-04T11:00"))       # D-1 is AEST
        self.assertEqual(RL.headline_cutoff(SITE, "2026-10-04"), U("2026-10-03T11:00"))       # D-1 is AEST
        self.assertEqual(RL.headline_cutoff(SITE, "2026-10-05"), U("2026-10-04T10:00"))       # D-1 is AEDT

    def test_local_clock_never_guesses(self):
        with self.assertRaises(ValueError): receta.local_clock_to_utc(dt.date(2026, 10, 4), "02:30", SITE.timezone)    # does not exist
        with self.assertRaises(ValueError): receta.local_clock_to_utc(dt.date(2027, 4, 4), "02:30", SITE.timezone)     # occurs twice
        with self.assertRaises(ValueError): receta.local_clock_to_utc(dt.date(2027, 4, 4), "2:30", SITE.timezone)      # malformed


class Fingerprints(unittest.TestCase):
    def test_deterministic_and_local_to_the_changed_hour(self):
        s = U("2026-12-13T13:00"); a = RL.fingerprints(values(s, 48)); b = RL.fingerprints(values(s, 48, bump=(s + 5 * H, 0.1)))
        self.assertEqual(a, RL.fingerprints(values(s, 48)))
        self.assertEqual([t for t in a if a[t] != b[t]], [s + 5 * H])
        txt = {p: {v: {t.strftime("%Y-%m-%dT%H:%M:%SZ"): x for t, x in c.items()} for v, c in vs.items()} for p, vs in values(s, 48).items()}
        self.assertEqual(RL.fingerprints(txt), a)                                                       # text or datetime keys: same fingerprint

    def test_compare(self):
        s = U("2026-12-13T13:00"); a = RL.fingerprints(values(s, 48)); b = RL.fingerprints(values(s, 48, bump=(s + 5 * H, 0.1)))
        self.assertEqual(RL.compare_fingerprints(a, a), ("unchanged", 48, 0))
        self.assertEqual(RL.compare_fingerprints(a, b), ("changed", 48, 1))
        self.assertEqual(RL.compare_fingerprints(a, b, after=s + 6 * H)[0], "unchanged")                 # only hours after 'after' are compared
        self.assertEqual(RL.compare_fingerprints(a, a, after=s + 40 * H)[0], "not_comparable")           # 7 shared hours: too few
        self.assertEqual(RL.compare_fingerprints(a, {})[0], "not_comparable")

    def test_label_relation(self):
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T00:00Z", "unchanged"), "same_label_same_data")
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T06:00Z", "changed"), "new_label_new_data")
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T00:00Z", "changed"), "data_changed_label_not")          # stale label
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T06:00Z", "unchanged"), "new_label_same_data")           # label alone changed
        self.assertEqual(RL.label_relation(None, "2026-12-13T06:00Z", "changed"), "no_label")
        self.assertEqual(RL.label_relation("a", "b", "not_comparable"), "not_comparable")


class Receipt(unittest.TestCase):
    def test_contradictory_receipts_are_refused(self):
        with self.assertRaises(ValueError): col("x", "2026-12-14T08:00", rec="2026-12-14T07:59")
        with self.assertRaises(ValueError): col("x", "2026-12-14T08:00", bound="2026-12-14T07:00")
        with self.assertRaises(ValueError): RL.Collection("x", "m", dt.datetime(2026, 12, 14), {}, None)                # naive request start

    def test_received_by(self):
        c = U("2026-12-14T10:00")
        self.assertEqual(col("a", "2026-12-14T09:00", rec="2026-12-14T09:00:03").received_by(c), ("pass", False))
        self.assertEqual(col("a", "2026-12-14T09:59", rec="2026-12-14T10:00:01").received_by(c), ("would block", False))   # confirmed receipt 1 s late
        self.assertEqual(col("a", "2026-12-14T10:00:01").received_by(c), ("would block", False))                            # requested after the cut-off: certain
        b = col("a", "2026-12-14T09:00", bound="2026-12-14T09:05")
        self.assertEqual(b.received_by(c), ("can't tell", False))                       # strict (operational): an estimate never passes
        self.assertEqual(b.received_by(c, strict=False), ("pass", True))                # benchmark mode: passes, marked as resting on an estimate
        self.assertEqual(col("a", "2026-12-14T09:00", bound="2026-12-14T10:30").received_by(c, strict=False), ("can't tell", False))
        self.assertEqual(col("a", "2026-12-14T09:00").received_by(c, strict=False), ("can't tell", False))   # unknown stays unknown

    def test_identity_is_never_the_label(self):
        i = col("a", "2026-12-14T09:00", rec="2026-12-14T09:01", label="2026-12-14T00:00Z").identity
        self.assertEqual((i["label"], i["label_status"], i["identity"]), ("2026-12-14T00:00Z", "reported", "unconfirmed"))


class Eligibility(unittest.TestCase):
    D = "2026-12-15"; CUT = U("2026-12-14T10:00")          # 21:00 AEDT on D-1

    def test_ok_and_estimated(self):
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", rec="2026-12-14T08:51"), SITE, self.D, self.CUT), ("ok", False))
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", bound="2026-12-14T08:55"), SITE, self.D, self.CUT, strict=False), ("ok", True))
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", bound="2026-12-14T08:55"), SITE, self.D, self.CUT), ("receipt_unknown_at_cutoff", False))

    def test_coverage_is_checked_before_selection(self):
        short = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", start=U("2026-12-13T13:00"), n=36)          # ends 2026-12-15T00:00Z: only the first window hour
        self.assertEqual(RL.eligibility(short, SITE, self.D, self.CUT)[0], "no_window_coverage")
        win = RL.window_hours_utc(SITE, self.D)
        thin = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", drop_wind=set(win[:3]))                      # 3 of 6 wind hours < 4
        self.assertEqual(RL.eligibility(thin, SITE, self.D, self.CUT)[0], "too_few_wind_hours")
        ok4 = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", drop_wind=set(win[:2]))
        self.assertEqual(RL.eligibility(ok4, SITE, self.D, self.CUT)[0], "ok")

    def test_previous_evening_cutoff_and_no_same_day_data(self):
        with self.assertRaises(ValueError): RL.eligibility(col("a", "2026-12-14T08:50", rec="2026-12-14T08:51"), SITE, self.D, U("2026-12-14T13:30"))   # 00:30 local on D
        same_day = col("a", "2026-12-14T13:10", rec="2026-12-14T13:11")                 # 00:10 local on D, before the window
        self.assertEqual(RL.eligibility(same_day, SITE, self.D, self.CUT)[0], "received_after_cutoff")
        # a same-day morning use (not day-ahead) may use it, but never data requested after the window began
        self.assertEqual(RL.eligibility(same_day, SITE, self.D, U("2026-12-14T19:00"), day_ahead=False)[0], "ok")
        late = col("a", "2026-12-15T00:30", rec="2026-12-15T00:31")
        self.assertEqual(RL.eligibility(late, SITE, self.D, U("2026-12-15T01:00"), day_ahead=False)[0], "requested_after_window_start")

    def test_selection_never_leaks_future_information(self):
        cols = [col("a", "2026-12-14T07:00", rec="2026-12-14T07:01", label="r1"), col("b", "2026-12-14T09:58", rec="2026-12-14T10:00:00.500"),
                col("c", "2026-12-14T09:30", bound="2026-12-14T09:40"), col("d", "2026-12-14T11:00", rec="2026-12-14T11:01"), col("e", "2026-12-14T13:10", rec="2026-12-14T13:11")]
        got, est, rej = RL.select(cols, SITE, self.D, self.CUT)
        self.assertEqual((got.source_id, est), ("a", False)); self.assertEqual(rej, {"received_after_cutoff": 3, "receipt_unknown_at_cutoff": 1})
        got, est, _ = RL.select(cols, SITE, self.D, self.CUT, strict=False)
        self.assertEqual((got.source_id, est), ("c", True))                              # benchmark mode: the bounded file, labelled as an estimate
        for c in range(0, 48):                                                            # every cut-off on D-1 and D-2: nothing received after it is ever chosen
            cut = U("2026-12-13T00:00") + c * H
            if cut.astimezone(dt.timezone(dt.timedelta(hours=11))).date() >= dt.date(2026, 12, 15): continue
            for strict in (True, False):
                g, _, _ = RL.select(cols, SITE, self.D, cut, strict=strict)
                if g: self.assertLessEqual(g.receipt or g.receipt_not_after, cut); self.assertLess(g.request_start, cut)

    def test_unchanged_since_and_exclusion(self):
        a = col("a", "2026-12-14T07:00", rec="2026-12-14T07:01"); b = col("b", "2026-12-14T09:00", rec="2026-12-14T09:01"); c = col("c", "2026-12-14T11:00", rec="2026-12-14T11:01")
        d = col("d", "2026-12-14T13:00", rec="2026-12-14T13:01", bump=(U("2026-12-15T02:00"), 1.0))
        self.assertEqual(RL.unchanged_since([a, b, c, d], c), U("2026-12-14T07:00"))
        self.assertEqual(RL.unchanged_since([a, b, c, d], d), U("2026-12-14T13:00"))
        self.assertTrue(RL.excludes_run([a, b, c], c, U("2026-12-14T06:00") + 2 * H))     # unchanged since 07:00: cannot be a run that started at 08:00
        self.assertFalse(RL.excludes_run([a, b, c], c, U("2026-12-14T06:00")))           # not excluded: proves nothing about identity


class Releases(unittest.TestCase):
    def setUp(self): self.r = {x.local_time: x for x in RL.releases_for(SITE, "2026-12-14")}

    def test_first_release_and_refresh_on_label_change_only(self):
        a = col("a", "2026-12-14T06:30", rec="2026-12-14T06:31", label="2026-12-13T18:00Z")
        pub, why, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [a]})
        self.assertTrue(pub); self.assertEqual(st["gfs_seamless"].status, "new")
        b = col("b", "2026-12-14T09:30", rec="2026-12-14T09:31", label="2026-12-14T00:00Z")                  # new label, SAME data
        pub2, why2, st2 = RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": [a, b]}, previous=st)
        self.assertFalse(pub2); self.assertEqual(st2["gfs_seamless"].status, "unchanged"); self.assertEqual(st2["gfs_seamless"].label_relation, "new_label_same_data")
        c = col("c", "2026-12-14T09:30", rec="2026-12-14T09:31", label="2026-12-13T18:00Z", bump=(U("2026-12-15T02:00"), 0.5))   # same label, NEW data
        pub3, why3, st3 = RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": [a, c]}, previous=st)
        self.assertTrue(pub3); self.assertEqual(st3["gfs_seamless"].status, "new"); self.assertEqual(st3["gfs_seamless"].label_relation, "data_changed_label_not")
        self.assertIn("gfs_seamless", why3)

    def test_unavailable_incomplete_and_stale(self):
        short = col("s", "2026-12-14T06:30", rec="2026-12-14T06:31", n=30)                                      # received, but does not reach D+1's window
        late = col("l", "2026-12-14T07:30", rec="2026-12-14T07:31")                                             # received after the 18:00 release (07:00Z)
        pub, why, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [short, late], "icon_seamless": []})
        self.assertFalse(pub); self.assertEqual(st["gfs_seamless"].status, "incomplete"); self.assertEqual(st["icon_seamless"].status, "unavailable")
        self.assertEqual(st["gfs_seamless"].rejected, {"no_window_coverage": 1, "received_after_cutoff": 1})
        old = col("o", "2026-12-13T04:00", rec="2026-12-13T04:01"); same = col("p", "2026-12-14T06:30", rec="2026-12-14T06:31")
        pub, _, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [old, same]})
        self.assertTrue(pub); self.assertEqual(st["gfs_seamless"].status, "stale"); self.assertEqual(st["gfs_seamless"].data_age_h, 27.0)
        self.assertGreater(27.0, receta.STALE_DATA_H)

    def test_morning_release_targets_today_and_uses_data_from_before_the_window(self):
        a = col("a", "2026-12-13T18:30", rec="2026-12-13T18:31", start=U("2026-12-13T13:00"))                  # 05:30 local on 12-14
        pub, _, st = RL.release_inputs(SITE, self.r["06:00"], {"gfs_seamless": [a]})
        self.assertTrue(pub); self.assertEqual(st["gfs_seamless"].used.source_id, "a")
        b = col("b", "2026-12-13T19:30", rec="2026-12-13T19:31")                                                # after 06:00 local
        self.assertEqual(RL.release_inputs(SITE, self.r["06:00"], {"gfs_seamless": [b]})[2]["gfs_seamless"].status, "unavailable")

    def test_operational_mode_ignores_estimated_receipts(self):
        b = col("b", "2026-12-14T06:30", bound="2026-12-14T06:40")
        self.assertEqual(RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [b]})[2]["gfs_seamless"].status, "unavailable")
        st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [b]}, strict=False)[2]["gfs_seamless"]
        self.assertEqual((st.status, st.rests_on_estimate), ("new", True))


class GitBounds(unittest.TestCase):
    def git(self, *a, env=None, date=None):
        e = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", **(env or {}))
        if date: e.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        return subprocess.run(["git", "-C", self.d, *a], capture_output=True, text=True, check=True, env=e).stdout

    def commit(self, name, who, subject, date):
        (Path(self.d) / "forecast_archive").mkdir(exist_ok=True); (Path(self.d) / "forecast_archive" / name).write_text(name)
        self.git("add", "forecast_archive"); self.git("-c", f"user.name={who}", "-c", "user.email=x@y", "commit", "-q", "-m", subject, date=date)

    def test_bounds_are_validated_never_trusted(self):
        with tempfile.TemporaryDirectory() as self.d:
            self.git("init", "-q"); self.git("checkout", "-q", "-b", "main")
            self.commit("a.json.gz", "daily-bot", "Daily update 2026-12-01", "2026-12-01T09:00:00+00:00")
            self.commit("b.json.gz", "someone", "manual import", "2026-12-01T10:00:00+00:00")
            self.commit("c.json.gz", "daily-bot", "Daily update 2026-12-01", "2026-12-01T08:00:00+00:00")           # clock earlier than its parent
            self.commit("d.json.gz", "daily-bot", "Daily update 2026-12-02", "2026-12-02T09:00:00+00:00")
            b = RL.git_receipt_bounds(self.d, ref="main")
            self.assertEqual(b["a.json.gz"]["status"], "candidate"); self.assertEqual(b["a.json.gz"]["not_after_utc"], "2026-12-01T09:00:01Z")
            self.assertEqual(b["b.json.gz"]["status"], "unknown"); self.assertIn("not a daily-job commit", b["b.json.gz"]["problems"][0])
            self.assertEqual(b["c.json.gz"]["status"], "unknown")
            ok = RL.validate_bound(b["a.json.gz"], U("2026-12-01T08:50")); self.assertEqual(ok["status"], "estimated"); self.assertIn("ESTIMATED upper bound", ok["basis"])
            self.assertEqual(RL.validate_bound(b["a.json.gz"], U("2026-12-01T09:10"))["status"], "unknown")          # commit before the request: contradictory
            self.assertEqual(RL.validate_bound(b["d.json.gz"], U("2026-12-02T05:00"))["status"], "unknown")          # 4 h later: not the fetching job
            self.assertEqual(RL.validate_bound(b["b.json.gz"], U("2026-12-01T09:50"))["status"], "unknown")          # earlier problems are kept


class HistReader(unittest.TestCase):
    def test_reads_a_merged_file_with_its_fixed_offset(self):
        times = [f"2026-12-14T{h:02d}:00" for h in range(24)] + [f"2026-12-15T{h:02d}:00" for h in range(24)]
        resp = [{"utc_offset_seconds": 39600, "hourly": {"time": times, "wind_speed_10m_gfs_seamless": [10.0] * 48, "temperature_2m_gfs_seamless": [20.0] * 48,
                                                          "wind_speed_10m_ecmwf_ifs025": [None] * 48}}]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "2026-12-14T0850Z.json.gz"
            with gzip.open(p, "wt") as f: json.dump({"fetched_utc": "2026-12-14T08:50:00.5+00:00", "points": ["mystic_launch"], "response": resp,
                                                    "model_runs": {"ncep_gfs025": {"run_init_utc": "2026-12-14T00:00Z"}}}, f)
            cols = RL.hist_collections(p, {"status": "estimated", "not_after_utc": "2026-12-14T08:52:01Z", "basis": "b"}, tz=SITE.timezone)
            self.assertEqual([c.model for c in cols], ["gfs_seamless"])                    # ECMWF returned nothing in this file
            c = cols[0]; self.assertEqual(min(c.fp), U("2026-12-13T13:00")); self.assertEqual(c.label, "2026-12-14T00:00Z")
            self.assertIsNone(c.receipt); self.assertEqual(c.receipt_not_after, U("2026-12-14T08:52:01"))
            self.assertEqual(RL.eligibility(c, SITE, "2026-12-15", U("2026-12-14T10:00"), strict=False), ("ok", True))
            self.assertEqual(RL.hist_collections(p, {"status": "unknown", "not_after_utc": "x", "basis": "b"}, tz=SITE.timezone)[0].receipt_not_after, None)


if __name__ == "__main__":
    unittest.main()
