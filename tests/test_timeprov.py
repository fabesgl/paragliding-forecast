"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_timeprov -v
TODO 44: common timestamp, availability and provenance definitions (pgforecast/timeprov.py). Real metadata comes from the TODO 35 manifest and two samples that are
only read (the Mystic daylight-saving excerpt and one daily job archive file); everything else is synthetic. timegate.py and receta are not changed by this module.
Classes ReviewF and ReviewG are the permanent regression tests for ChatGPT's independent review round 1 findings F and G (design/data_foundation.md G5)."""
import csv, datetime as dt, gzip, itertools, json, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import timeprov as T

UTC = dt.UTC
MANIFEST35 = ROOT / "tests" / "samples" / "historical_v1" / "manifest.json"
MYSTIC_DST = ROOT / "data" / "test_samples" / "historical_v1" / "mystic_raw_2024_dst_excerpt.csv"
MEL = "Australia/Melbourne"


def u(s): return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def samples():
    return {s["id"]: s for s in json.loads(MANIFEST35.read_text())["samples"]} if MANIFEST35.exists() else {}


class Definitions(unittest.TestCase):
    def test_the_six_times_and_the_three_availability_states(self):
        self.assertEqual(set(T.TIME_KINDS), {"valid_time", "observation_interval", "issue_time", "publication_time", "retrieval_time", "revision_time"})
        self.assertEqual(T.AVAILABILITY_STATUS, ("confirmed", "estimated", "unknown"))

    def test_values_refuse_what_would_be_a_guess(self):
        with self.assertRaises(ValueError): T.TimeValue(dt.datetime(2026, 1, 1), "confirmed", "naive")                 # naive time
        with self.assertRaises(ValueError): T.TimeValue(None, "confirmed", "x")                                         # a status without a time
        with self.assertRaises(ValueError): T.TimeValue(u("2026-01-01T00:00Z"), "unknown", "x")                          # unknown with a value
        with self.assertRaises(ValueError): T.TimeValue(u("2026-01-01T00:00Z"), "confirmed", "")                         # no basis
        with self.assertRaises(ValueError): T.Availability(u("2026-01-01T00:00Z"), "confirmed", "not_after", "x")        # confirmed is exact
        with self.assertRaises(ValueError): T.Availability(u("2026-01-01T00:00Z"), "unknown", None, "x")                 # unknown has no time
        with self.assertRaises(ValueError): T.Interval(u("2026-01-01T01:00Z"), u("2026-01-01T00:00Z"), "instant", "x")   # end before start
        self.assertEqual(T.TimeValue(u("2026-01-01T11:00+11:00"), "confirmed", "x").time, u("2026-01-01T00:00Z"))       # stored in UTC
        self.assertEqual(T.TimeValue.unknown().status, "unknown")


class Availability(unittest.TestCase):
    C = u("2026-12-01T08:45Z")

    def test_strict_mode_never_decides_on_an_estimate(self):
        for t in (u("2026-12-01T00:00Z"), u("2026-12-02T00:00Z")):
            for bound in ("exact", "not_after"):
                self.assertEqual(T.classify(T.Availability(t, "estimated", bound, "x"), self.C), (T.UNKNOWN, False))
        self.assertEqual(T.classify(T.Availability(u("2026-12-01T00:00Z"), "estimated", "exact", "x"), self.C, accept_estimated=True), (T.PASS, True))     # labelled
        self.assertEqual(T.classify(T.Availability(u("2026-12-02T00:00Z"), "estimated", "exact", "x"), self.C, accept_estimated=True), (T.BLOCK, True))
        self.assertEqual(T.classify(T.Availability(u("2026-12-02T00:00Z"), "estimated", "not_after", "x"), self.C, accept_estimated=True), (T.UNKNOWN, False))

    def test_confirmed_receipt_and_lower_bounds(self):
        rec = T.Availability(u("2026-12-01T08:45Z"), "confirmed", "exact", "receipt")
        self.assertEqual(T.classify(rec, self.C), (T.PASS, False)); self.assertEqual(T.classify(rec, self.C - dt.timedelta(microseconds=1)), (T.BLOCK, False))
        lb = T.Availability(None, "unknown", None, "interval only", not_before=u("2026-12-01T09:00Z"))
        self.assertEqual(T.classify(lb, self.C), (T.BLOCK, False))                                                     # certain: the interval had not ended
        self.assertEqual(T.classify(lb, u("2026-12-01T09:00Z")), (T.UNKNOWN, False))                                   # interval end is NOT availability
        self.assertEqual(T.classify(T.Availability(None, "unknown", None, "x"), self.C), (T.UNKNOWN, False))

    def test_derivation_uses_the_strongest_evidence_and_invents_nothing(self):
        iv = T.interval_for(u("2026-12-01T06:00Z"), "period_ending", period=dt.timedelta(hours=1))
        rec = T.TimeValue(u("2026-12-01T07:10:00.123456Z"), "confirmed", "response_complete_utc"); pub = T.TimeValue(u("2026-12-01T06:50Z"), "reported", "Last-Modified")
        iss = T.TimeValue(u("2026-12-01T00:00Z"), "reported", "model_runs")
        a = T.derive_availability(retrieval=rec, publication=pub, issue=iss, assumed_delay_h=7, interval=iv, value_kind="retrospective")
        self.assertEqual((a.time, a.status, a.bound, a.not_before), (rec.time, "confirmed", "exact", iv.end))
        a = T.derive_availability(publication=pub, issue=iss, assumed_delay_h=7); self.assertEqual((a.time, a.status), (pub.time, "estimated"))
        a = T.derive_availability(issue=iss, assumed_delay_h=7); self.assertEqual((a.time, a.status), (u("2026-12-01T07:00Z"), "estimated")); self.assertIn("ASSUMED", a.basis)
        a = T.derive_availability(issue=iss); self.assertEqual((a.time, a.status), (None, "unknown"))                     # no delay: no time is made up
        a = T.derive_availability(interval=iv, value_kind="observation"); self.assertEqual((a.time, a.status, a.not_before), (None, "unknown", iv.end))
        a = T.derive_availability(retrieval=T.TimeValue(u("2026-12-01T07:00Z"), "estimated", "file mtime")); self.assertEqual(a.status, "unknown")   # an estimated receipt is not confirmation
        self.assertEqual(T.derive_availability().status, "unknown")


class TimegateEquivalence(unittest.TestCase):
    """The definitions reproduce what every existing time-gate kind decides (benchmark mode). timegate.py itself is not touched."""
    def test_every_kind_matches_timegate_classify(self):
        import pandas as pd
        from pgforecast import receta, timegate
        self.assertEqual(set(T.TIMEGATE_KINDS), set(timegate.KINDS))
        delays = receta.PUBLISH_DELAY_H; models = list(delays) + ["bom_access_global"]                                # the last one has no delay: can't tell
        valid = ["2026-12-02T00:00:00Z", "2026-12-02T00:30:00Z", "2026-12-01T09:00:00Z", "2026-12-01T08:15:00Z"]
        issue = [None, "2026-12-01T00:00:00Z", "2026-11-30T18:00:00Z", "2026-12-01T06:00:00Z"]
        recv = [None, "2026-12-01T08:45:00.000000Z", "2026-12-01T08:45:00.000001Z", "2026-12-01T03:00:00Z"]
        rows = [dict(model=m, valid_time_utc=v, issue_time_utc=i, response_complete_utc=r, lead_days=ld) for m, v, i, r, ld in itertools.product(models, valid, issue, recv, (1, 2))]
        df = pd.DataFrame(rows); n = 0
        for kind in timegate.KINDS:
            d = df.dropna(subset=["valid_time_utc"]).copy()
            for col in ("issue_time_utc", "response_complete_utc"): d[col] = pd.to_datetime(d[col], utc=True, format="ISO8601")
            d["valid_time_utc"] = pd.to_datetime(d["valid_time_utc"], utc=True, format="ISO8601")
            for cutoff in ("2026-12-01T08:45:00Z", "2026-12-01T00:00:00Z", "2026-12-02T12:00:00Z", "2026-12-02T00:45:00Z"):      # the last one falls inside a HH:30 mean
                tg = timegate.classify(d, pd.Timestamp(cutoff), kind)
                for (_, r), g in zip(df.iterrows(), tg):
                    row = {k: (None if pd.isna(v) else v) for k, v in r.items()}
                    mine = T.classify(T.availability_for_timegate_kind(kind, row, delays), u(cutoff), accept_estimated=True)[0]
                    self.assertEqual(mine, g, (kind, cutoff, row)); n += 1
        self.assertGreater(n, 5000)

    def test_strict_mode_passes_only_confirmed_receipts(self):
        delays = {"gfs_seamless": 7}
        row = dict(model="gfs_seamless", valid_time_utc="2026-12-02T00:00:00Z", issue_time_utc="2026-11-30T00:00:00Z", response_complete_utc="2026-11-30T09:00:00Z", lead_days=1)
        c = u("2026-12-01T08:45Z")
        got = {k: T.classify(T.availability_for_timegate_kind(k, row, delays), c)[0] for k in T.TIMEGATE_KINDS}
        self.assertEqual(got["received"], T.PASS); self.assertEqual(got["receipt"], T.PASS)                        # both read the recorded receipt (Batch C kind 'receipt')
        self.assertTrue(all(g != T.PASS for k, g in got.items() if k not in ("received", "receipt")), got)
        # Batch C: without a recorded receipt, an estimated upper bound (validated Git commit) never passes in strict mode; in benchmark mode it does, as an estimate
        b = dict(row, response_complete_utc=None, request_start_utc="2026-11-30T08:00:00Z", receipt_not_after_utc="2026-11-30T08:20:00Z")
        av = T.availability_for_timegate_kind("receipt", b, delays)
        self.assertEqual((av.status, av.bound, av.not_before), ("estimated", "not_after", u("2026-11-30T08:00Z")))
        self.assertNotEqual(T.classify(av, c)[0], T.PASS); self.assertEqual(T.classify(av, c, accept_estimated=True)[0], T.PASS)


class Intervals(unittest.TestCase):
    def test_conventions(self):
        t = u("2026-12-01T06:30Z"); h = dt.timedelta(hours=1)
        self.assertEqual((T.interval_for(t, "instant").start, T.interval_for(t, "instant").end), (t, t))
        i = T.interval_for(t, "mean_centred", period=h); self.assertEqual((i.start, i.end), (u("2026-12-01T06:00Z"), u("2026-12-01T07:00Z")))
        i = T.interval_for(u("2026-12-01T06:00Z"), "period_ending", period=h); self.assertEqual((i.start, i.end), (u("2026-12-01T05:00Z"), u("2026-12-01T06:00Z")))
        i = T.interval_for(u("2026-12-01T06:00Z"), "period_starting", period=dt.timedelta(minutes=10)); self.assertEqual(i.end, u("2026-12-01T06:10Z"))
        i = T.interval_for(None, "grib2_statistical", reference=u("2026-01-25T00:00Z"), forecast_time_h=0, length_h=6); self.assertEqual((i.start, i.end), (u("2026-01-25T00:00Z"), u("2026-01-25T06:00Z")))
        self.assertFalse(T.interval_for(t, "unknown").known)
        for bad in (dict(convention="mean_centred"), dict(convention="since_local_time"), dict(convention="nope"), dict(convention="grib2_statistical")):
            with self.assertRaises(ValueError): T.interval_for(t, **bad)

    def test_since_9am_local_across_daylight_saving(self):
        f = lambda s: T.interval_for(u(s), "since_local_time", zone=MEL, local="09:00")
        self.assertEqual(f("2026-12-01T02:00Z").start, u("2026-11-30T22:00Z"))         # 13:00 AEDT -> since 09:00 AEDT = 22:00Z the day before
        self.assertEqual(f("2026-11-30T21:00Z").start, u("2026-11-29T22:00Z"))         # 08:00 AEDT: before 09:00, so the previous local day's 09:00
        self.assertEqual(f("2026-04-05T12:00Z").start, u("2026-04-04T23:00Z"))         # daylight saving ended 03:00 that morning: 09:00 AEST = 23:00Z
        self.assertEqual(f("2026-10-04T12:00Z").start, u("2026-10-03T22:00Z"))         # daylight saving started 02:00 that morning: 09:00 AEDT = 22:00Z
        self.assertEqual(f("2026-04-05T12:00Z").end - f("2026-04-05T12:00Z").start, dt.timedelta(hours=13))

    def test_accumulation_is_not_available_before_its_period_ends(self):
        iv = T.source_interval("era5_recent", "tp", u("2026-11-22T06:00Z"))
        self.assertEqual((iv.start, iv.end), (u("2026-11-22T05:00Z"), u("2026-11-22T06:00Z")))
        a = T.derive_availability(interval=iv, value_kind=T.source_value_kind("era5_recent", "tp")); self.assertEqual(a.not_before, iv.end)
        self.assertEqual(T.classify(a, u("2026-11-22T05:30Z"))[0], T.BLOCK)              # within the hour it accumulates over: certainly not known
        self.assertEqual(T.classify(a, u("2026-11-22T06:30Z"))[0], T.UNKNOWN)            # after it: not known either (ERA5T comes days later; not recorded)

    def test_unmapped_is_unknown(self):
        self.assertFalse(T.source_interval("nowhere", "x", u("2026-01-01T00:00Z")).known)
        self.assertFalse(T.source_interval("barra_c2", "wsgs", u("2026-01-01T00:00Z")).known)
        self.assertFalse(T.source_interval("barra_c2", "va850", u("2026-01-01T00:00Z")).known)                         # not read: not mapped
        self.assertFalse(T.source_interval("era5_recent", "u", u("2026-01-01T00:00Z")).known)                          # pressure levels: no local file
        self.assertFalse(T.gfs_name_interval("f006__XYZ_strange", u("2026-01-01T00:00Z")).known)


@unittest.skipUnless(MANIFEST35.exists(), "TODO 35 manifest not present")
class MappingsAgainstRealMetadata(unittest.TestCase):
    """Every interval mapping for BARRA-C2 and ERA5 agrees with what the sample files themselves say (TODO 35 manifest, read from the files)."""
    def file_vars(self, prefix):
        out = {}
        for sid, s in samples().items():
            if not sid.startswith(prefix) or s["format"] != "netcdf": continue
            t = s["expected"].get("coordinates", {}); t = t.get("time") or t.get("valid_time") or {}
            for k, v in s["expected"].get("variables", {}).items():
                a = v.get("attrs", {})
                if "cell_methods" in a or "GRIB_stepType" in a or k in ("wsgs",): out.setdefault(k, []).append((a.get("cell_methods"), a.get("GRIB_stepType"), t.get("first_utc")))
        return out

    def test_barra_mapping_matches_cell_methods_and_stamps(self):
        vs = self.file_vars("barra_"); m = T.SOURCES["barra_c2"]["intervals"]; self.assertTrue(vs)
        for var, seen in vs.items():
            for cm, _, first in seen:
                spec = m.get(var); self.assertIsNotNone(spec, f"{var} is in a sample but not mapped")
                tclause = "time:" in (cm or "")
                if spec == "instant": self.assertIn("time: point", cm); self.assertTrue(first.endswith(":00:00Z"))
                elif isinstance(spec, tuple) and spec[0] == "mean_centred": self.assertIn("time: mean (interval: 1 hour)", cm); self.assertTrue(first.endswith(":30:00Z"))
                else: self.assertEqual(spec, "unknown"); self.assertFalse(tclause, f"{var} has a time clause {cm!r} but is mapped unknown")
        i = T.source_interval("barra_c2", "pr", u("2024-02-01T00:30Z")); self.assertEqual((i.start, i.end), (u("2024-02-01T00:00Z"), u("2024-02-01T01:00Z")))

    def test_era5_mapping_matches_grib_step_type(self):
        for prefix, src in (("era5_recent", "era5_recent"), ("era5_orig", "era5_original")):
            vs = self.file_vars(prefix); m = T.SOURCES[src]["intervals"]; self.assertTrue(vs)
            for var, seen in vs.items():
                for _, step, _ in seen:
                    want = {"instant": "instant", "accum": ("period_ending", 1)}[step]; self.assertEqual(m[var], want, var)

    def test_era5_product_labels(self):
        s = samples()
        self.assertEqual(T.era5_product_status(s["era5_recent_2026_11"]["expected"]["string_variables_distinct"]["expver"][0]), "preliminary")
        self.assertEqual(T.era5_product_status(s["era5_orig_2008_02"]["expected"]["string_variables_distinct"]["expver"][0]), "final")
        self.assertEqual([T.era5_product_status(x) for x in (5, 1, "0005", "0001", "0003", "", None)], ["preliminary", "final", "preliminary", "final", "unknown", "unknown", "unknown"])

    def test_gfs_statistical_windows_from_grib_and_names(self):
        s = samples(); n = 0
        for sid, e in ((k, v["expected"]) for k, v in s.items() if v["format"] == "grib2"):
            ref = u(e["reference_times_utc"][0])
            for key in e["statistical_processing_counts"]:
                if key == "none": continue
                typ, rest = key.split(":"); length = int(rest.split("u")[0]); step = int(sid.rsplit("_f", 1)[1])
                i = T.interval_for(None, "grib2_statistical", reference=ref, forecast_time_h=0, length_h=length)
                self.assertEqual((i.start, i.end), (ref, ref + dt.timedelta(hours=step)), sid); n += 1                     # GFS windows run from the cycle to the step
        self.assertGreater(n, 0)
        for sid, v in s.items():
            if v["format"] != "netcdf" or not sid.startswith("gfs_"): continue
            ref = u(s[sid.replace("_nc", "_anl")]["expected"]["reference_times_utc"][0])
            for name in v["expected"]["variables"]:
                i = T.gfs_name_interval(name, ref)
                if name.endswith("__anl"): self.assertEqual((i.start, i.end), (ref, ref))
                elif "_0_6_hour_" in name: self.assertEqual((i.start, i.end), (ref, ref + dt.timedelta(hours=6)), name)
                elif name.endswith("__6_hour_fcst"): self.assertEqual((i.start, i.end), (ref + dt.timedelta(hours=6),) * 2, name)


class LocalTime(unittest.TestCase):
    def test_transitions(self):
        with self.assertRaises(T.AmbiguousLocalTime): T.local_to_utc("2027-04-04 02:30", MEL)
        with self.assertRaises(T.NonexistentLocalTime): T.local_to_utc("2027-10-03 02:30", MEL)
        self.assertEqual(T.local_to_utc("2027-04-04 02:30", MEL, offset_seconds=39600), u("2027-04-03T15:30Z"))
        self.assertEqual(T.local_to_utc("2027-04-04 02:30", MEL, offset_seconds=36000), u("2027-04-03T16:30Z"))
        with self.assertRaises(ValueError): T.local_to_utc("2027-04-04 05:30", MEL, offset_seconds=39600)              # AEDT is not in force then
        with self.assertRaises(ValueError): T.local_to_utc("2027-10-03 02:30", MEL, offset_seconds=36000)
        self.assertEqual(T.local_to_utc("2026-12-01 13:00", MEL), u("2026-12-01T02:00Z"))
        self.assertEqual(T.local_to_utc("2026-12-01T13:00+11:00", MEL), u("2026-12-01T02:00Z"))

    @unittest.skipUnless(MYSTIC_DST.exists(), "frozen Mystic excerpt not present")
    def test_real_mystic_excerpt_repeated_hour(self):
        """Every row of the frozen 2024-04-07 excerpt: local text + TimeUTC. The repeated hour needs an offset; with it, the result equals TimeUTC."""
        amb, hours, n = 0, set(), 0
        with open(MYSTIC_DST, newline="") as f:
            for r in csv.DictReader(f):
                truth = dt.datetime.fromisoformat(r["TimeUTC"]).replace(tzinfo=UTC); n += 1
                self.assertEqual(truth, dt.datetime.fromtimestamp(int(r["TimeMillis"]) / 1000, UTC).replace(microsecond=0))
                try: got = T.local_to_utc(r["time"], MEL)
                except T.AmbiguousLocalTime:
                    amb += 1; hours.add(truth.hour)
                    off = 3600 * round((dt.datetime.fromisoformat(r["time"]) - truth.replace(tzinfo=None)).total_seconds() / 3600)     # the whole-hour offset in force
                    got = T.local_to_utc(r["time"], MEL, offset_seconds=off)
                # the local text is a different clock reading than TimeMillis/TimeUTC (measured -1 to +4 s in this file; SOURCES["mystic_raw"] unresolved): same hour, seconds apart
                self.assertLessEqual(abs((got - truth).total_seconds()), 5, r["time"])
        self.assertGreater(n, 20000); self.assertGreater(amb, 0); self.assertEqual(hours, {15, 16})                     # local 02:xx occurred at two UTC hours

    def test_daily_job_archive_fixed_offset_matches_the_existing_converter(self):
        f = ROOT / "forecast_archive" / "2026-11-25T0110Z.json.gz"
        if not f.exists(): self.skipTest("archive sample not present")
        from pgforecast import sourcetables as ST
        r = json.loads(gzip.decompress(f.read_bytes()))["response"][0]; times = r["hourly"]["time"][:48]
        mine = [T.utc_str(T.local_to_utc(x, MEL, offset_seconds=r["utc_offset_seconds"])).replace(".000000Z", "Z") for x in times]
        self.assertEqual([m[:16] for m in mine], [x[:16] for x in ST.local_hours_to_utc(times, MEL)])


class Sources(unittest.TestCase):
    def test_every_source_is_complete_and_claims_no_unverified_confirmation(self):
        need = {"value_kind", "encoding", "intervals", "issue", "publication", "retrieval", "revision", "unresolved"}
        for k, v in T.SOURCES.items():
            self.assertEqual(set(v), need, k); self.assertTrue(v["unresolved"], f"{k}: no unresolved semantics recorded")
            self.assertFalse(v["publication"].startswith("confirmed"), f"{k}: no source has a confirmed publication time today")
        for k in ("era5_original", "era5_recent", "barra_c2"): self.assertIn("not applicable", T.SOURCES[k]["issue"])
        for k, v in T.SOURCES.items():
            for kind in (v["value_kind"].values() if isinstance(v["value_kind"], dict) else [v["value_kind"]]): self.assertIn(kind, T.VALUE_KINDS, k)

    def test_preliminary_then_final_revision(self):
        """Two retrievals of the same ERA5 hour: the final value's availability is its own receipt, never the valid time or the preliminary receipt; the revision time
        stays unknown unless recorded."""
        valid = u("2026-11-22T06:00Z"); iv = T.source_interval("era5_recent", "t2m", valid)
        prelim = T.derive_availability(retrieval=T.TimeValue(u("2026-11-29T01:00Z"), "confirmed", "receipt, expver 0005"), interval=iv, value_kind="retrospective")
        final = T.derive_availability(retrieval=T.TimeValue(u("2027-02-10T01:00Z"), "confirmed", "receipt, expver 0001"), interval=iv, value_kind="retrospective")
        rev = T.TimeValue.unknown("CDS does not stamp the replacement")
        c = u("2026-12-15T00:00Z")
        self.assertEqual(T.classify(prelim, c)[0], T.PASS); self.assertEqual(T.classify(final, c)[0], T.BLOCK); self.assertEqual(rev.status, "unknown")


H = dt.timedelta(hours=1)
REF = u("2026-12-01T00:00Z")


def tv(s, status="confirmed", basis="test"): return T.TimeValue(u(s), status, basis)


class ReviewF(unittest.TestCase):
    """Finding F: a forecast may describe a future interval and be received before it begins; a completed observation (or a retrospective product) cannot be
    known before its interval ends. Contradictory evidence is stated, never treated as verified."""
    def test_instantaneous_forecast_received_before_its_valid_time(self):
        iv = T.interval_for(u("2026-12-01T12:00Z"), "instant")
        a = T.derive_availability(retrieval=tv("2026-12-01T05:00Z"), issue=tv("2026-12-01T00:00Z"), interval=iv, value_kind="forecast")
        self.assertEqual((a.status, a.time, a.not_before, a.contradiction), ("confirmed", u("2026-12-01T05:00Z"), REF, None))
        self.assertEqual(T.classify(a, u("2026-12-01T08:00Z")), (T.PASS, False)); self.assertEqual(T.classify(a, u("2026-12-01T04:00Z")), (T.BLOCK, False))
        e = T.derive_availability(issue=tv("2026-12-01T00:00Z"), assumed_delay_h=7, interval=iv, value_kind="forecast")
        self.assertEqual(T.classify(e, u("2026-12-01T08:00Z")), (T.UNKNOWN, False)); self.assertEqual(T.classify(e, u("2026-12-01T08:00Z"), accept_estimated=True), (T.PASS, True))
        self.assertEqual(T.classify(e, u("2026-11-30T23:00Z")), (T.BLOCK, False))                              # before the confirmed run: certain

    def test_accumulated_and_averaged_forecasts(self):
        for name in ("APCP_surface__0_6_hour_acc_fcst", "DSWRF_surface__0_6_hour_ave_fcst"):
            iv = T.gfs_name_interval(name, REF); kind = T.source_value_kind("gfs_reference", name); self.assertEqual(kind, "forecast")
            self.assertEqual((iv.start, iv.end), (REF, REF + 6 * H))
            a = T.derive_availability(retrieval=tv("2026-12-01T03:40Z"), issue=tv("2026-12-01T00:00Z"), interval=iv, value_kind=kind)
            self.assertEqual(T.classify(a, u("2026-12-01T04:00Z")), (T.PASS, False), name)                     # before the window ends: allowed for a forecast
            o = T.derive_availability(retrieval=tv("2026-12-01T03:40Z"), interval=iv, value_kind="observation")  # the same timestamps for a measurement: impossible
            self.assertIsNotNone(o.contradiction); self.assertEqual(o.status, "unknown")
            for cut in ("2026-12-01T04:00Z", "2026-12-01T02:00Z", "2026-12-01T09:00Z"):
                self.assertEqual(T.classify(o, u(cut)), (T.UNKNOWN, False)); self.assertEqual(T.classify(o, u(cut), accept_estimated=True), (T.UNKNOWN, False))
        iv = T.interval_for(u("2026-12-01T12:30Z"), "mean_centred", period=H)
        a = T.derive_availability(retrieval=tv("2026-12-01T05:00Z"), interval=iv, value_kind="forecast"); self.assertEqual(T.classify(a, u("2026-12-01T06:00Z"))[0], T.PASS)

    def test_completed_observation(self):
        iv = T.source_interval("mystic_aggregated", "wind", u("2026-12-01T06:00Z")); kind = T.source_value_kind("mystic_aggregated"); self.assertEqual(kind, "observation")
        self.assertEqual((iv.start, iv.end), (u("2026-12-01T06:00Z"), u("2026-12-01T06:10Z")))
        a = T.derive_availability(retrieval=tv("2026-12-01T06:12Z"), interval=iv, value_kind=kind)
        self.assertEqual(T.classify(a, u("2026-12-01T06:15Z")), (T.PASS, False)); self.assertEqual(T.classify(a, u("2026-12-01T06:11Z")), (T.BLOCK, False))
        n = T.derive_availability(interval=iv, value_kind=kind)
        self.assertEqual(T.classify(n, u("2026-12-01T06:05Z")), (T.BLOCK, False))                                # inside its interval: certainly not known
        self.assertEqual(T.classify(n, u("2026-12-01T06:15Z")), (T.UNKNOWN, False))                              # after it: the end is not availability
        c = T.derive_availability(retrieval=tv("2026-12-01T06:05Z"), interval=iv, value_kind=kind)
        self.assertEqual(c.status, "unknown"); self.assertIn("before", c.contradiction); self.assertIn("CONTRADICTORY", c.basis)
        self.assertEqual(T.classify(c, u("2026-12-01T06:15Z")), (T.UNKNOWN, False))
        p = T.derive_availability(publication=tv("2026-12-01T06:05Z"), interval=iv, value_kind=kind); self.assertIsNotNone(p.contradiction)   # published before measured

    def test_reanalysis(self):
        iv = T.source_interval("era5_recent", "tp", u("2026-11-22T06:00Z")); kind = T.source_value_kind("era5_recent", "tp"); self.assertEqual(kind, "retrospective")
        a = T.derive_availability(retrieval=tv("2026-11-29T01:00Z"), interval=iv, value_kind=kind)
        self.assertEqual(T.classify(a, u("2026-11-30T00:00Z"))[0], T.PASS); self.assertEqual(T.classify(a, u("2026-11-25T00:00Z"))[0], T.BLOCK)
        self.assertIsNotNone(T.derive_availability(retrieval=tv("2026-11-22T05:30Z"), interval=iv, value_kind=kind).contradiction)
        self.assertEqual(T.source_value_kind("gfs_reference", "HPBL_surface__anl"), "retrospective"); self.assertEqual(T.source_value_kind("barra_c2", "tas"), "retrospective")

    def test_unknown_semantics(self):
        iv = T.interval_for(u("2026-12-01T10:00Z"), "period_starting", period=H)
        n = T.derive_availability(interval=iv); self.assertIsNone(n.not_before); self.assertIn("value kind unknown", n.basis)
        for cut in ("2026-12-01T10:30Z", "2026-12-01T12:00Z"): self.assertEqual(T.classify(n, u(cut)), (T.UNKNOWN, False))     # no bound guessed either way
        r = T.derive_availability(retrieval=tv("2026-12-01T06:00Z"), interval=iv); self.assertIsNone(r.contradiction)          # cannot be shown impossible
        self.assertEqual(T.classify(r, u("2026-12-01T08:00Z")), (T.PASS, False))
        for src, var in (("nowhere", "x"), ("gfs_reference", "f006__XYZ_strange"), ("gfs_reference", None)): self.assertEqual(T.source_value_kind(src, var), "unknown")
        with self.assertRaises(ValueError): T.derive_availability(interval=iv, value_kind="guess")

    def test_forecast_contradictions_and_reported_issue(self):
        c = T.derive_availability(retrieval=tv("2026-11-30T23:00Z"), issue=tv("2026-12-01T00:00Z"), value_kind="forecast")
        self.assertIn("confirmed issue time", c.contradiction); self.assertEqual(T.classify(c, u("2026-12-02T00:00Z")), (T.UNKNOWN, False))
        r = T.derive_availability(retrieval=tv("2026-11-30T23:00Z"), issue=tv("2026-12-01T00:00Z", "reported"), value_kind="forecast")
        self.assertEqual((r.status, r.not_before, r.contradiction), ("confirmed", None, None))                       # a reported run time is not a certain bound
        with self.assertRaises(ValueError): T.Availability(u("2026-12-01T00:00Z"), "confirmed", "exact", "x", contradiction="impossible")

    def test_timegate_kinds_keep_their_bounds(self):
        row = dict(valid_time_utc="2026-12-01T06:30:00Z"); a = T.availability_for_timegate_kind("barra", row, {}); self.assertEqual(a.not_before, u("2026-12-01T07:00Z"))
        a = T.availability_for_timegate_kind("event", dict(valid_time_utc="2026-12-01T06:00:00Z"), {}); self.assertEqual(a.not_before, u("2026-12-01T06:00Z"))


class ReviewG(unittest.TestCase):
    """Finding G: only Altura's recorded receipt confirms availability; provider publication evidence (even confirmed) stays separate and is at most an estimate."""
    C = u("2026-12-01T08:00Z")

    def test_the_four_kinds_of_evidence(self):
        cases = {
            "confirmed receipt": (dict(retrieval=tv("2026-12-01T07:00Z")), "confirmed", u("2026-12-01T07:00Z"), (T.PASS, False), (T.PASS, False)),
            "confirmed provider publication": (dict(publication=tv("2026-12-01T07:00Z")), "estimated", u("2026-12-01T07:00Z"), (T.UNKNOWN, False), (T.PASS, True)),
            "estimated (issue + assumed delay)": (dict(issue=tv("2026-12-01T00:00Z", "reported"), assumed_delay_h=7), "estimated", u("2026-12-01T07:00Z"), (T.UNKNOWN, False), (T.PASS, True)),
            "missing timestamps": (dict(), "unknown", None, (T.UNKNOWN, False), (T.UNKNOWN, False)),
        }
        for name, (kw, status, time, strict, bench) in cases.items():
            with self.subTest(name):
                a = T.derive_availability(**kw)
                self.assertEqual((a.status, a.time), (status, time)); self.assertEqual(T.classify(a, self.C), strict); self.assertEqual(T.classify(a, self.C, accept_estimated=True), bench)
        a = T.derive_availability(publication=tv("2026-12-01T07:00Z")); self.assertIn("not Altura's receipt", a.basis)
        self.assertEqual(T.classify(T.derive_availability(publication=tv("2026-12-01T09:00Z")), self.C, accept_estimated=True), (T.BLOCK, True))

    def test_receipt_and_publication_together(self):
        a = T.derive_availability(retrieval=tv("2026-12-01T07:30Z"), publication=tv("2026-12-01T07:00Z"))
        self.assertEqual((a.status, a.time), ("confirmed", u("2026-12-01T07:30Z"))); self.assertIn("recorded receipt", a.basis)
        c = T.derive_availability(retrieval=tv("2026-12-01T06:30Z"), publication=tv("2026-12-01T07:00Z"))         # received before it was published: impossible
        self.assertEqual(c.status, "unknown"); self.assertIn("provider publication", c.contradiction); self.assertEqual(T.classify(c, self.C), (T.UNKNOWN, False))
        r = T.derive_availability(retrieval=tv("2026-12-01T06:30Z"), publication=tv("2026-12-01T07:00Z", "reported"))
        self.assertEqual(r.status, "confirmed")                                                                    # a reported publication cannot contradict a receipt

    def test_reported_and_estimated_evidence_keep_their_classification(self):
        for st in ("reported", "estimated"):
            a = T.derive_availability(publication=tv("2026-12-01T07:00Z", st)); self.assertEqual(a.status, "estimated"); self.assertIn(st, a.basis)
        a = T.derive_availability(retrieval=tv("2026-12-01T07:00Z", "estimated"), publication=tv("2026-12-01T06:00Z", "reported"))
        self.assertEqual((a.status, a.time), ("estimated", u("2026-12-01T06:00Z")))                                # an estimated receipt is not confirmation
        a = T.derive_availability(retrieval=tv("2026-12-01T07:00Z", "estimated")); self.assertEqual(a.status, "unknown")

    def test_strict_mode_passes_only_a_recorded_receipt(self):
        everything = dict(publication=tv("2026-12-01T01:00Z"), issue=tv("2026-12-01T00:00Z"), assumed_delay_h=1)
        self.assertEqual(T.classify(T.derive_availability(**everything), self.C)[0], T.UNKNOWN)
        self.assertEqual(T.classify(T.derive_availability(retrieval=tv("2026-12-01T02:00Z"), **everything), self.C)[0], T.PASS)



class BoundedReceipt(unittest.TestCase):
    """M4 Batch C (TODO 38): the request start is a certain lower bound on receipt; a validated Git commit time an ESTIMATED upper bound, never an exact receipt."""
    S = T.TimeValue(u("2026-12-05T08:46:00Z"), "confirmed", "fetched_utc (request start)")

    def test_bound_is_estimated_not_after_with_request_start_as_not_before(self):
        b = T.TimeValue(u("2026-12-05T09:02:01Z"), "estimated", "Git commit + 1 s (validated)")
        av = T.derive_availability(request_start=self.S, receipt_not_after=b)
        self.assertEqual((av.time, av.status, av.bound, av.not_before), (b.time, "estimated", "not_after", self.S.time)); self.assertIn("not a receipt time", av.basis)
        self.assertEqual(T.classify(av, u("2026-12-05T09:02:01Z"), accept_estimated=True)[0], T.PASS)
        self.assertEqual(T.classify(av, u("2026-12-05T09:02:01Z"))[0], T.UNKNOWN)                                   # strict: an estimate never passes
        self.assertEqual(T.classify(av, u("2026-12-05T08:45:59Z"), accept_estimated=True)[0], T.BLOCK)            # cut-off before the request start: certain block
        self.assertEqual(T.classify(av, u("2026-12-05T08:45:59Z"))[0], T.BLOCK)

    def test_confirmed_receipt_wins_and_request_start_alone_is_unknown(self):
        r = T.TimeValue(u("2026-12-05T08:47:00Z"), "confirmed", "response_complete_utc")
        av = T.derive_availability(retrieval=r, request_start=self.S, receipt_not_after=T.TimeValue(u("2026-12-05T09:30Z"), "estimated", "x"))
        self.assertEqual((av.time, av.status, av.bound, av.not_before), (r.time, "confirmed", "exact", self.S.time))
        av = T.derive_availability(request_start=self.S)
        self.assertEqual((av.time, av.status, av.not_before), (None, "unknown", self.S.time))                      # unknown stays unknown; only the lower bound is known
        self.assertEqual(T.classify(av, u("2026-12-05T08:45Z"))[0], T.BLOCK); self.assertEqual(T.classify(av, u("2026-12-05T09:00Z"), accept_estimated=True)[0], T.UNKNOWN)

    def test_contradictions_and_wrong_status(self):
        for kw in (dict(retrieval=T.TimeValue(u("2026-12-05T08:40Z"), "confirmed", "x")), dict(receipt_not_after=T.TimeValue(u("2026-12-05T08:40Z"), "estimated", "x"))):
            av = T.derive_availability(request_start=self.S, **kw)
            self.assertEqual(av.status, "unknown"); self.assertTrue(av.contradiction); self.assertNotEqual(T.classify(av, u("2026-12-06T00:00Z"), accept_estimated=True)[0], T.PASS)
        with self.assertRaises(ValueError): T.derive_availability(receipt_not_after=T.TimeValue(u("2026-12-05T09:00Z"), "confirmed", "a commit is never a receipt"))
        # correction 3: a confirmed receipt after the estimated upper bound contradicts the bound (the shared rule, receta.receipt_contradictions)
        av = T.derive_availability(retrieval=T.TimeValue(u("2026-12-05T09:40Z"), "confirmed", "r"), request_start=self.S, receipt_not_after=T.TimeValue(u("2026-12-05T09:30Z"), "estimated", "b"))
        self.assertEqual(av.status, "unknown"); self.assertIn("after the estimated receipt bound", av.contradiction); self.assertEqual(T.classify(av, u("2026-12-06T00:00Z"))[0], T.UNKNOWN)

    def test_publication_evidence_is_not_bounded_by_the_request(self):
        """The request start bounds Altura's receipt only; an issue-time estimate keeps its own not_before."""
        av = T.derive_availability(issue=T.TimeValue(u("2026-12-05T00:00Z"), "reported", "run"), assumed_delay_h=7, request_start=self.S)
        self.assertEqual((av.time, av.status), (u("2026-12-05T07:00Z"), "estimated"))

if __name__ == "__main__":
    unittest.main()
