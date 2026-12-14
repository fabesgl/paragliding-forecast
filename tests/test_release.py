"""Release schedule, forecast-input selection, receipt evidence, fingerprints and run labels (M4 Batch C: TODO 26, 38, 39; review corrections 1-6 of 2026-12-14).
Covers: flying-window hours and release times across both daylight-saving changes, the 21:00 headline cut-off and its selection path, full coverage (every required
location, variable and window hour) before selection, the previous-evening cut-off (same-day data never qualify), future-information leakage in selection, history,
freshness and staleness, contradictory receipt evidence, refresh decisions (identical data, label-only changes and non-comparable data never refresh; unknown stays unknown),
no run-identity or run-exclusion claims, Git receipt bounds, and the Stage 4 archive readers on made-up and on real (Git-tracked daily-job) archive files.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_release"""
import datetime as dt, gzip, json, os, subprocess, tempfile, unittest
from pathlib import Path
from zoneinfo import ZoneInfo
from pgforecast import receta, release as RL

U = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=dt.UTC)
SITE = receta.site("bright")
H = dt.timedelta(hours=1)
ROOT = Path(__file__).resolve().parents[1]


def values(start, n, wind=12.0, temp=20.0, drop_wind=(), bump=None, model="gfs_seamless", drop_point=None, drop_var=None, skip_hours=()):
    """Every required point x variable of `model` for n hours from `start` (aware UTC). drop_wind: hours with no launch wind (None); bump: (hour, delta) changes the launch
    temperature in that hour; drop_point / drop_var remove a point / a variable (launch); skip_hours: hours absent everywhere."""
    hrs = [start + i * H for i in range(n) if start + i * H not in skip_hours]; out = {}
    for p in RL.REQUIRED_POINTS:
        if p == drop_point: continue
        out[p] = {}
        for v in RL.required_variables(model):
            if p == "mystic_launch" and v == drop_var: continue
            if p == "mystic_launch" and v == "wind_speed_10m": out[p][v] = {h: (None if h in drop_wind else wind) for h in hrs}
            elif p == "mystic_launch" and v == "temperature_2m": out[p][v] = {h: temp + (bump[1] if bump and h == bump[0] else 0) for h in hrs}
            else: out[p][v] = {h: 5.0 for h in hrs}
    return out


def col(sid, req, rec=None, bound=None, label=None, start=U("2026-12-13T13:00"), n=96, model="gfs_seamless", **kw):
    return RL.Collection(sid, model, U(req), values(start, n, model=model, **kw), U(rec) if rec else None, U(bound) if bound else None, "test", label)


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
        win = [s + (20 + i) * H for i in range(6)]
        self.assertEqual(RL.compare_fingerprints(a, b, only=win, min_common=6), ("unchanged", 6, 0))     # the change is outside the listed hours
        self.assertEqual(RL.compare_fingerprints(a, {t: a[t] for t in win[:5]}, only=win, min_common=6)[0], "not_comparable")   # one listed hour missing

    def test_label_relation(self):
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T00:00Z", "unchanged"), "same_label_same_data")
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T06:00Z", "changed"), "new_label_new_data")
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T00:00Z", "changed"), "data_changed_label_not")          # observed, nothing inferred
        self.assertEqual(RL.label_relation("2026-12-13T00:00Z", "2026-12-13T06:00Z", "unchanged"), "new_label_same_data")           # label alone changed
        self.assertEqual(RL.label_relation(None, "2026-12-13T06:00Z", "changed"), "no_label")
        self.assertEqual(RL.label_relation("a", "b", "not_comparable"), "not_comparable")


class Receipt(unittest.TestCase):
    def test_contradictory_receipts_are_refused(self):
        with self.assertRaises(ValueError): col("x", "2026-12-14T08:00", rec="2026-12-14T07:59")
        with self.assertRaises(ValueError): col("x", "2026-12-14T08:00", bound="2026-12-14T07:00")
        with self.assertRaises(ValueError): col("x", "2026-12-14T08:00", rec="2026-12-14T08:30", bound="2026-12-14T08:20")   # receipt after its own upper bound (correction 3)
        with self.assertRaises(ValueError): RL.Collection("x", "m", dt.datetime(2026, 12, 14), {}, None)                # naive request start
        col("x", "2026-12-14T08:00", rec="2026-12-14T08:20", bound="2026-12-14T08:20")                                   # equal: consistent

    def test_one_rule_in_every_component(self):
        """receta.receipt_contradictions decides for release.Collection, timegate kind 'receipt' and timeprov.derive_availability alike (correction 3)."""
        import pandas as pd
        from pgforecast import timegate as TG, timeprov as T
        t = lambda m: U("2026-12-14T08:00") + dt.timedelta(minutes=m)
        cut = t(60); grid = [None, t(-10), t(0), t(10), t(20), t(90)]
        rows = [(s, r, b) for s in grid for r in grid for b in grid if s is not None]
        df = pd.DataFrame({"request_start_utc": [s for s, _, _ in rows], "response_complete_utc": [r for _, r, _ in rows], "receipt_not_after_utc": [b for _, _, b in rows]})
        for c in ("request_start_utc", "response_complete_utc", "receipt_not_after_utc"): df[c] = pd.to_datetime(df[c], utc=True)
        for strict in (True, False):
            tg = TG.classify(df, cut, "receipt", strict=strict).tolist()
            for (s, r, b), g in zip(rows, tg):
                bad = bool(receta.receipt_contradictions(s, r, b))
                av = T.derive_availability(retrieval=T.TimeValue(r, "confirmed", "r") if r else None, request_start=T.TimeValue(s, "confirmed", "s"),
                                           receipt_not_after=T.TimeValue(b, "estimated", "b") if b else None, value_kind="forecast")
                self.assertEqual(bool(av.contradiction), bad, (s, r, b))
                self.assertEqual(T.classify(av, cut, accept_estimated=not strict)[0], g, (s, r, b, strict))
                if bad:
                    self.assertEqual(g, TG.UNKNOWN)
                    with self.assertRaises(ValueError): RL.Collection("x", "gfs_seamless", s, {}, r, b)
                else: self.assertEqual(RL.Collection("x", "gfs_seamless", s, {}, r, b).received_by(cut, strict)[0], g, (s, r, b, strict))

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

    def test_identity_is_never_the_label_and_no_run_exclusion_is_claimed(self):
        i = col("a", "2026-12-14T09:00", rec="2026-12-14T09:01", label="2026-12-14T00:00Z").identity
        self.assertEqual((i["label"], i["label_status"], i["identity"]), ("2026-12-14T00:00Z", "reported", "unconfirmed"))
        self.assertFalse(hasattr(RL, "excludes_run"))                                   # correction 5: the unsupported exclusion claim is gone


class Eligibility(unittest.TestCase):
    D = "2026-12-15"; CUT = U("2026-12-14T10:00")          # 21:00 AEDT on D-1

    def test_ok_and_estimated(self):
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", rec="2026-12-14T08:51"), SITE, self.D, self.CUT), ("ok", False))
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", bound="2026-12-14T08:55"), SITE, self.D, self.CUT, strict=False), ("ok", True))
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", bound="2026-12-14T08:55"), SITE, self.D, self.CUT), ("receipt_unknown_at_cutoff", False))

    def test_every_location_variable_and_window_hour_is_required(self):
        """Correction 1: one missing point, variable, window hour or value makes the collection ineligible; nothing is filled."""
        e = lambda **kw: RL.eligibility(col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", **kw), SITE, self.D, self.CUT)[0]
        win = RL.window_hours_utc(SITE, self.D)
        self.assertEqual(e(), "ok")
        self.assertEqual(e(drop_point="upwind_sw"), "missing_location")
        self.assertEqual(e(drop_var="pressure_msl"), "missing_variable")
        self.assertEqual(e(skip_hours={win[3]}), "no_window_coverage")
        self.assertEqual(e(n=36), "no_window_coverage")                                         # ends at the first window hour
        self.assertEqual(e(drop_wind={win[5]}), "missing_values")                              # one launch wind hour null (before: 4 of 6 were enough)
        self.assertEqual(e(drop_wind={win[0] - H, win[5] + H}), "ok")                          # nulls outside the window do not matter
        c = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51"); c.values["mystic_launch"]["cape"][win[2]] = float("nan")
        self.assertEqual(RL.eligibility(c, SITE, self.D, self.CUT)[0], "missing_values")
        # what the coverage register expects a model NOT to return is not required (ECMWF: boundary layer height, 900/800 hPa levels, ...)
        self.assertNotIn("boundary_layer_height", RL.required_variables("ecmwf_ifs025")); self.assertIn("boundary_layer_height", RL.required_variables("gfs_seamless"))
        self.assertEqual(RL.eligibility(col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", model="ecmwf_ifs025"), SITE, self.D, self.CUT)[0], "ok")
        g = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51", model="ecmwf_ifs025"); gfs = RL.Collection("g", "gfs_seamless", g.request_start, g.values, g.receipt)
        self.assertEqual(RL.eligibility(gfs, SITE, self.D, self.CUT)[0], "missing_variable")   # the same data as GFS lack GFS's required variables

    def test_previous_evening_cutoff_and_no_same_day_data(self):
        c = col("a", "2026-12-14T08:50", rec="2026-12-14T08:51")
        with self.assertRaises(ValueError): RL.eligibility(c, SITE, self.D, U("2026-12-14T13:30"))      # 00:30 local on D
        with self.assertRaises(ValueError): RL.eligibility(c, SITE, self.D, self.CUT + dt.timedelta(seconds=1))   # 21:00:01 local on D-1: after the approved cut-off
        self.assertEqual(RL.eligibility(c, SITE, self.D, self.CUT)[0], "ok")                             # 21:00:00 exactly
        same_day = col("a", "2026-12-14T13:10", rec="2026-12-14T13:11")                 # 00:10 local on D, before the window
        self.assertEqual(RL.eligibility(same_day, SITE, self.D, self.CUT)[0], "received_after_cutoff")
        # a same-day morning use (not day-ahead) may use it, but never data requested after the window began
        self.assertEqual(RL.eligibility(same_day, SITE, self.D, U("2026-12-14T19:00"), day_ahead=False)[0], "ok")
        late = col("a", "2026-12-15T00:30", rec="2026-12-15T00:31")
        self.assertEqual(RL.eligibility(late, SITE, self.D, U("2026-12-15T01:00"), day_ahead=False)[0], "requested_after_window_start")

    def test_headline_path_uses_21_local_across_both_clock_changes(self):
        """Correction 6: the headline selection path always uses 21:00 local on D-1. A receipt at 10:30 UTC is 21:30 under AEDT (too late) and 20:30 under AEST (in time)."""
        for day, rec, start, want in (("2026-10-05", "2026-10-04T10:30", U("2026-10-04T13:00"), None),     # D-1 = 2026-10-04, first AEDT day: cut-off 10:00 UTC
                                      ("2026-10-04", "2026-10-03T10:30", U("2026-10-03T13:00"), "a"),      # D-1 = 2026-10-03, AEST: cut-off 11:00 UTC
                                      ("2027-04-05", "2027-04-04T10:30", U("2027-04-04T13:00"), "a"),      # D-1 = 2027-04-04, first AEST day: cut-off 11:00 UTC
                                      ("2027-04-04", "2027-04-03T10:30", U("2027-04-03T13:00"), None)):    # D-1 = 2027-04-03, AEDT: cut-off 10:00 UTC
            c = RL.Collection("a", "gfs_seamless", U(rec) - 5 * H, values(start, 48), U(rec))
            got, est, rej, cut = RL.headline_select([c], SITE, day)
            self.assertEqual(cut.astimezone(ZoneInfo(SITE.timezone)).strftime("%H:%M"), "21:00")
            self.assertEqual(got.source_id if got else None, want, day)
            if want is None: self.assertEqual(rej, {"received_after_cutoff": 1})

    def test_selection_never_leaks_future_information(self):
        # `c` carries its own values (temp=21.0): a bounded-receipt file with the SAME values as a confirmed one requested within receta.PARALLEL_WINDOW_H is a parallel capture and counts once
        cols = [col("a", "2026-12-14T07:00", rec="2026-12-14T07:01", label="r1"), col("b", "2026-12-14T09:58", rec="2026-12-14T10:00:00.500"),
                col("c", "2026-12-14T09:30", bound="2026-12-14T09:40", temp=21.0), col("d", "2026-12-14T11:00", rec="2026-12-14T11:01"), col("e", "2026-12-14T13:10", rec="2026-12-14T13:11")]
        got, est, rej = RL.select(cols, SITE, self.D, self.CUT)
        self.assertEqual((got.source_id, est), ("a", False)); self.assertEqual(rej, {"received_after_cutoff": 3, "receipt_unknown_at_cutoff": 1})
        got, est, _ = RL.select(cols, SITE, self.D, self.CUT, strict=False)
        self.assertEqual((got.source_id, est), ("c", True))                              # benchmark mode: the bounded file, labelled as an estimate
        for c in range(0, 48):                                                            # every cut-off on D-1 and D-2 up to 21:00 local: nothing received after it is ever chosen
            cut = U("2026-12-13T00:00") + c * H
            if cut > self.CUT: continue
            for strict in (True, False):
                g, _, _ = RL.select(cols, SITE, self.D, cut, strict=strict)
                if g: self.assertLessEqual(g.receipt or g.receipt_not_after, cut); self.assertLess(g.request_start, cut)

    def test_unchanged_since_sees_only_what_was_received(self):
        a = col("a", "2026-12-14T07:00", rec="2026-12-14T07:01"); b = col("b", "2026-12-14T09:00", rec="2026-12-14T09:01"); c = col("c", "2026-12-14T11:00", rec="2026-12-14T11:01")
        d = col("d", "2026-12-14T13:00", rec="2026-12-14T13:01", bump=(U("2026-12-15T02:00"), 1.0))
        self.assertEqual(RL.unchanged_since([a, b, c, d], c, U("2026-12-14T12:00")), U("2026-12-14T07:00"))
        self.assertEqual(RL.unchanged_since([a, b, c, d], d, U("2026-12-14T14:00")), U("2026-12-14T13:00"))
        # correction 2: a collection requested earlier but RECEIVED after the cut-off is not part of the history
        slow = col("s", "2026-12-14T05:00", rec="2026-12-14T09:30")
        self.assertEqual(RL.unchanged_since([slow, b], b, U("2026-12-14T09:10")), U("2026-12-14T09:00"))
        self.assertEqual(RL.unchanged_since([slow, b], b, U("2026-12-14T09:40")), U("2026-12-14T05:00"))
        unk = col("u", "2026-12-14T05:00", bound="2026-12-14T05:10")                     # bounded receipt: history only in benchmark mode
        self.assertEqual(RL.unchanged_since([unk, b], b, U("2026-12-14T09:10")), U("2026-12-14T09:00"))
        self.assertEqual(RL.unchanged_since([unk, b], b, U("2026-12-14T09:10"), strict=False), U("2026-12-14T05:00"))
        with self.assertRaises(ValueError): RL.unchanged_since([a, b], b, U("2026-12-14T08:00"))   # b itself was not yet received


class Releases(unittest.TestCase):
    def setUp(self): self.r = {x.local_time: x for x in RL.releases_for(SITE, "2026-12-14")}

    def test_refresh_needs_new_values_for_the_target_day(self):
        a = col("a", "2026-12-14T06:30", rec="2026-12-14T06:31", label="2026-12-13T18:00Z")
        pub, why, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [a]})
        self.assertTrue(pub); self.assertEqual(st["gfs_seamless"].status, "unknown")                         # first release: no earlier state, freshness unknown
        refresh = lambda cols, prev=st: RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": cols}, previous=prev)
        b = col("b", "2026-12-14T09:30", rec="2026-12-14T09:31", label="2026-12-14T00:00Z")                  # new label, SAME data
        pub2, _, st2 = refresh([a, b])
        self.assertFalse(pub2); self.assertEqual(st2["gfs_seamless"].status, "unchanged"); self.assertEqual(st2["gfs_seamless"].label_relation, "new_label_same_data")
        same = col("s", "2026-12-14T09:30", rec="2026-12-14T09:31", label="2026-12-13T18:00Z")               # identical data, identical label
        self.assertFalse(refresh([a, same])[0])
        c = col("c", "2026-12-14T09:30", rec="2026-12-14T09:31", label="2026-12-13T18:00Z", bump=(U("2026-12-15T02:00"), 0.5))   # same label, NEW data in D's window
        pub3, why3, st3 = refresh([a, c])
        self.assertTrue(pub3); self.assertEqual(st3["gfs_seamless"].status, "new"); self.assertEqual(st3["gfs_seamless"].label_relation, "data_changed_label_not"); self.assertIn("gfs_seamless", why3)
        out = col("o", "2026-12-14T09:30", rec="2026-12-14T09:31", bump=(U("2026-12-16T02:00"), 0.5))       # changed, but only on another day: not new for D
        self.assertEqual(refresh([a, out])[2]["gfs_seamless"].status, "unchanged"); self.assertFalse(refresh([a, out])[0])
        future = col("f", "2026-12-14T10:30", rec="2026-12-14T10:31", bump=(U("2026-12-15T02:00"), 0.5))    # new data received AFTER the 21:00 release (10:00 UTC)
        self.assertFalse(refresh([a, future])[0])

    def test_unknown_freshness_never_refreshes(self):
        a = col("a", "2026-12-14T06:30", rec="2026-12-14T06:31"); c = col("c", "2026-12-14T09:30", rec="2026-12-14T09:31", bump=(U("2026-12-15T02:00"), 0.5))
        pub, why, st = RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": [a, c]})                   # no previous release state
        self.assertFalse(pub); self.assertEqual(st["gfs_seamless"].status, "unknown")
        prev = {"gfs_seamless": RL.ModelState("gfs_seamless", "unknown", RL.Collection("p", "gfs_seamless", U("2026-12-14T06:30"), {"mystic_launch": {}}, U("2026-12-14T06:31")),
                                              False, {}, None, None)}                                        # previous data cannot be compared on D's hours
        pub, _, st = RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": [a, c]}, previous=prev)
        self.assertFalse(pub); self.assertEqual((st["gfs_seamless"].status, st["gfs_seamless"].label_relation), ("unknown", "no_label"))
        gone = {"gfs_seamless": RL.ModelState("gfs_seamless", "unavailable", None, False, {}, None, None)}  # the previous release had nothing: certain change
        self.assertTrue(RL.release_inputs(SITE, self.r["21:00"], {"gfs_seamless": [a]}, previous=gone)[0])

    def test_unavailable_incomplete_and_stale(self):
        short = col("s", "2026-12-14T06:30", rec="2026-12-14T06:31", n=30)                                      # received, but does not reach D+1's window
        late = col("l", "2026-12-14T07:30", rec="2026-12-14T07:31")                                             # received after the 18:00 release (07:00Z)
        pub, why, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [short, late], "icon_seamless": []})
        self.assertFalse(pub); self.assertEqual(st["gfs_seamless"].status, "incomplete"); self.assertEqual(st["icon_seamless"].status, "unavailable")
        self.assertEqual(st["gfs_seamless"].rejected, {"no_window_coverage": 1})                                # the later collection is not even seen (correction 2)
        old = col("o", "2026-12-13T04:00", rec="2026-12-13T04:01"); same = col("p", "2026-12-14T06:30", rec="2026-12-14T06:31")
        pub, _, st = RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [old, same]})
        self.assertTrue(pub); self.assertEqual(st["gfs_seamless"].status, "stale"); self.assertEqual(st["gfs_seamless"].data_age_h, 27.0)
        self.assertGreater(27.0, receta.STALE_DATA_H)
        # correction 2: an identical collection requested long before but received after the release does not make the data look older
        slow = col("q", "2026-12-12T04:00", rec="2026-12-14T07:30")
        self.assertEqual(RL.release_inputs(SITE, self.r["18:00"], {"gfs_seamless": [slow, same]})[2]["gfs_seamless"].data_age_h, 0.5)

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
        self.assertEqual((st.status, st.rests_on_estimate), ("unknown", True))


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


def hist_file(path, models=("gfs_seamless",), points=None, fetched="2026-12-14T08:50:00.5+00:00", hours=48):
    points = RL.REQUIRED_POINTS if points is None else points
    times = [(dt.datetime(2026, 12, 14) + i * H).strftime("%Y-%m-%dT%H:%M") for i in range(hours)]          # local strings with ONE fixed offset (+11), as the daily job stores them
    resp = []
    for _ in points:
        h = {"time": times}
        for m in models: h.update({f"{v}_{m}": [5.0] * hours for v in RL.required_variables(m)})
        h["wind_speed_10m_ecmwf_ifs025"] = h.get("wind_speed_10m_ecmwf_ifs025", [None] * hours)
        resp.append({"utc_offset_seconds": 39600, "timezone": SITE.timezone, "hourly": h})
    with gzip.open(path, "wt") as f: json.dump({"fetched_utc": fetched, "points": list(points), "response": resp, "model_runs": {"ncep_gfs025": {"run_init_utc": "2026-12-14T00:00Z"}}}, f)


class ArchiveReaders(unittest.TestCase):
    """Correction 6: the selector reads archives through the existing Stage 4 readers and integrity gate (archivesrc), not a reader of its own."""
    def test_historical_file_through_the_stage4_reader(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "2026-12-14T0850Z.json.gz"; hist_file(p)
            cols, g = RL.archive_collections("hist", p, bound={"status": "estimated", "not_after_utc": "2026-12-14T08:52:01Z", "basis": "b"})
            self.assertEqual(g[:2], (True, "active")); self.assertEqual([c.model for c in cols], ["gfs_seamless"])     # ECMWF returned nothing in this file
            c = cols[0]; self.assertEqual(min(c.fp), U("2026-12-13T13:00")); self.assertEqual(c.label, "2026-12-14T00:00:00Z"); self.assertEqual(c.source_id, "hist:" + p.name)
            self.assertIsNone(c.receipt); self.assertEqual(c.receipt_not_after, U("2026-12-14T08:52:01")); self.assertEqual(c.request_start, U("2026-12-14T08:50:00.5"))
            self.assertEqual(RL.eligibility(c, SITE, "2026-12-15", U("2026-12-14T10:00"), strict=False), ("ok", True))
            self.assertEqual(RL.headline_select(cols, SITE, "2026-12-15")[0], None)                                    # strict: an estimated bound never selects
            self.assertIsNone(RL.archive_collections("hist", p, bound={"status": "unknown", "not_after_utc": "x", "basis": "b"})[0][0].receipt_not_after)
            q = Path(d) / "2026-12-14T0851Z.json.gz"; hist_file(q, points=RL.REQUIRED_POINTS[:-1])
            self.assertEqual(RL.eligibility(RL.archive_collections("hist", q)[0][0], SITE, "2026-12-15", U("2026-12-14T10:00"), strict=False)[0], "missing_location")

    def test_stage_record_needs_its_integrity_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): RL.archive_collections("stage", Path(d) / "x.json.gz")             # no `out`: the gate cannot be applied
            live = sorted((ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").glob("*.json.gz"))
            if not live: self.skipTest("no local Stage 1 collection on this machine")
            cols, g = RL.archive_collections("stage", live[0], out=Path(d))                                         # evidence folder without Stage 2 records: blocked
            self.assertEqual((cols, g[0]), ([], False))

    @unittest.skipUnless((ROOT / "data" / "local_out" / "stage2" / "monitoring" / "state.json").exists(), "local Stage 1/2 evidence not on this machine")
    def test_live_stage1_collection_confirmed_receipt_and_headline_cutoff(self):
        """The one live Stage 1 collection (verified by the Stage 4 gate against its Stage 2 evidence) has confirmed receipts at about 21:50 local: rejected at 21:00."""
        live = sorted((ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").glob("*.json.gz"))[0]
        cols, g = RL.archive_collections("stage", live, out=ROOT / "data" / "local_out")
        self.assertEqual(g[:2], (True, "active")); self.assertEqual(sorted(c.model for c in cols), sorted(receta.MODELS_DAILY))
        for c in cols:
            self.assertIsNotNone(c.receipt); self.assertIsNone(c.receipt_not_after); self.assertEqual(c.identity["identity"], "unconfirmed")
            D = c.request_start.astimezone(ZoneInfo(SITE.timezone)).date() + dt.timedelta(days=1)
            self.assertEqual(RL.headline_select([c], SITE, D)[2], {"received_after_cutoff": 1})


@unittest.skipUnless(len(list((ROOT / "forecast_archive").glob("*.json.gz"))) > 10, "no daily-job archive in this checkout")
class RealArchive(unittest.TestCase):
    """Correction 6 on real data: Git-tracked daily-job archive files, receipt bounds from Git (validated, never trusted), the Stage 4 reader and the headline path."""
    def test_headline_selection_on_real_files(self):
        files = sorted((ROOT / "forecast_archive").glob("*.json.gz"))[-12:]
        bounds = RL.git_receipt_bounds(ROOT, "HEAD"); by = {}
        for f in files:
            start = RL.parse_utc(json.load(gzip.open(f, "rt"))["fetched_utc"])
            b = RL.validate_bound(bounds[f.name], start) if f.name in bounds else None
            for c in RL.archive_collections("hist", f, bound=b)[0]: by.setdefault(c.model, []).append(c)
        self.assertEqual(sorted(by), sorted(receta.MODELS_DAILY))
        z = ZoneInfo(SITE.timezone); days = sorted({c.request_start.astimezone(z).date() + dt.timedelta(days=1) for cs in by.values() for c in cs})
        picked = 0
        for D in days:
            for m, cs in by.items():
                self.assertIsNone(RL.headline_select(cs, SITE, D)[0])                                   # strict: no historical file has a recorded receipt
                got, est, rej, cut = RL.headline_select(cs, SITE, D, strict=False)
                if got is None: continue
                picked += 1; self.assertTrue(est)
                self.assertLessEqual(got.receipt_not_after, cut); self.assertLess(got.request_start, cut)
                self.assertIsNone(got.coverage(SITE, D)[0])
        self.assertGreater(picked, 0)


if __name__ == "__main__":
    unittest.main()
