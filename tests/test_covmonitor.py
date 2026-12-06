"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_covmonitor -v
Collection-integrity Stage 2: coverage monitoring and separate assessment storage. Simulated responses only; no network. Each 'collection' is a Stage 1/2 record made by
rawarchive.build_record, assessed by rawalign, observed by covmonitor."""
import copy, datetime as dt, hashlib, json, os, tempfile, unittest
from pathlib import Path
from tests.test_rawalign import KEYS, PTS, TZ, entries, record, Clock
from pgforecast import covmonitor as CM, coverage_register as REG, rawalign as AL, rawarchive as RA

D0 = dt.datetime(2026, 12, 1, 3, 0, tzinfo=dt.UTC)       # 14:00 Melbourne: local day 2026-12-01


def collect(day, fn=None, hour=0, minute=0):
    """Observation of one collection made on local day D0+day (+hour for a second collection the same local day)."""
    now = D0 + dt.timedelta(days=day, hours=hour, minutes=minute)
    rec = record(fn or (lambda m, c: entries(m, c, v2=True)), now=now, version=2)
    res, _ = AL.assess_record(rec, source={"file": f"f{day}{hour}", "sha256": "x"})
    return CM.observe(res)


def with_blh(m, c):                  # ECMWF starts returning boundary_layer_height
    e = entries(m, c, v2=True)
    if m == "ecmwf_ifs025":
        for x in e: x["hourly"]["boundary_layer_height"] = [500.0] * len(x["hourly"]["time"]); x["hourly_units"]["boundary_layer_height"] = "m"
    return e


def no_wind(m, c):                   # GFS wind_speed_10m disappears (every hour null)
    e = entries(m, c, v2=True)
    if m == "gfs_seamless":
        for x in e: x["hourly"]["wind_speed_10m"] = [None] * len(x["hourly"]["time"])
    return e


def failed_ecmwf(m, c):
    return None if m == "ecmwf_ifs025" else entries(m, c, v2=True)


def store(obs_list):
    st = CM.new_state()
    for o in obs_list: CM.add(st, o)
    return st


def flags(st, th=7): return CM.review(st, th)


class Observation(unittest.TestCase):
    def test_normal_collection_has_no_deviation(self):
        o = collect(0)
        for m, mo in o["models"].items(): self.assertEqual(mo["deviations"], [], m); self.assertIsNone(mo["ambiguous"])
        self.assertEqual(o["day"], "2026-12-01"); self.assertEqual(o["models"]["ecmwf_ifs025"]["items"]["variable:boundary_layer_height"], "absent")
        self.assertEqual(o["models"]["gfs_seamless"]["items"]["variable:wind_speed_10m"], "available"); self.assertEqual(o["models"]["gfs_seamless"]["items"]["unit:wind_speed_10m"], "km/h")
    def test_addition_is_visible_immediately(self):
        o = collect(0, with_blh); self.assertIn("variable:boundary_layer_height", o["models"]["ecmwf_ifs025"]["deviations"]); self.assertIn("unit:boundary_layer_height", o["models"]["ecmwf_ifs025"]["deviations"])
    def test_disappearance_is_visible_immediately_and_class_not_complete(self):
        o = collect(0, no_wind); self.assertIn("variable:wind_speed_10m", o["models"]["gfs_seamless"]["deviations"])
        res, _ = AL.assess_record(record(no_wind, now=D0, version=2)); self.assertNotEqual(res["models"]["gfs_seamless"]["class"], "complete")
    def test_unexpected_variable_and_unit_change_and_short_coverage(self):
        def fn(m, c):
            e = entries(m, c, v2=True)
            if m == "gfs_seamless":
                for x in e: x["hourly"]["snow_depth"] = [0.0] * len(x["hourly"]["time"]); x["hourly_units"]["cape"] = "kJ/kg"
                e[0]["hourly"]["time"] = e[0]["hourly"]["time"][:-3]
                for k in e[0]["hourly"]:
                    if k != "time": e[0]["hourly"][k] = e[0]["hourly"][k][:-3]
            return e
        dv = collect(0, fn)["models"]["gfs_seamless"]["deviations"]
        self.assertIn("new_variable:snow_depth", dv); self.assertIn("coverage:hours", dv)
        self.assertIn("unit:cape", dv)         # correction 2: a changed unit is monitored whether or not the values are accepted into aligned data (was: no unit evidence for a rejected variable)
    def test_failed_request_is_ambiguous_not_removal(self):
        o = collect(0, failed_ecmwf)["models"]["ecmwf_ifs025"]; self.assertEqual(o["items"], {}); self.assertTrue(o["ambiguous"]); self.assertEqual(o["deviations"], [])
    def test_all_null_response_is_ambiguous_not_removal(self):
        def fn(m, c):
            e = entries(m, c, v2=True)
            if m == "icon_seamless":
                for x in e:
                    for k in x["hourly"]:
                        if k != "time": x["hourly"][k] = [None] * len(x["hourly"]["time"])
            return e
        o = collect(0, fn)["models"]["icon_seamless"]; self.assertEqual(o["items"], {}); self.assertIn("all_null", o["ambiguous"])
    def test_one_model_failing_leaves_the_others_as_evidence(self):
        o = collect(0, failed_ecmwf); self.assertTrue(o["models"]["gfs_seamless"]["items"]); self.assertTrue(o["models"]["icon_seamless"]["items"])

class Threshold(unittest.TestCase):
    def days(self, n, fn=with_blh, start=0): return [collect(d, fn) for d in range(start, start + n)]
    def test_seven_consecutive_days_flags_on_day_seven(self):
        self.assertEqual(flags(store(self.days(6)))["flags"], [])
        r = flags(store(self.days(7))); f = [x for x in r["flags"] if x["item"] == "variable:boundary_layer_height"]
        self.assertEqual(len(f), 1); self.assertEqual((f[0]["model"], f[0]["expected"], f[0]["observed"], f[0]["days"], f[0]["reached_threshold_on"]), ("ecmwf_ifs025", "absent", "available", 7, "2026-12-07"))
        self.assertIn("MANUAL REVIEW", f[0]["action"])
        self.assertTrue(any(w["days"] == 6 and w["item"] == "variable:boundary_layer_height" for w in flags(store(self.days(6)))["watching"]))
    def test_threshold_is_configurable(self):
        st = store(self.days(3)); self.assertEqual(flags(st, 7)["flags"], []); self.assertTrue(flags(st, 3)["flags"]); self.assertEqual(flags(st, 4)["flags"], [])
        with self.assertRaises(ValueError): flags(st, 0)
        self.assertEqual(CM.DEFAULT_THRESHOLD_DAYS, 7)
    def test_disappearance_flag_after_seven_days(self):
        r = flags(store(self.days(7, no_wind))); f = [x for x in r["flags"] if x["item"] == "variable:wind_speed_10m"]
        self.assertEqual((f[0]["model"], f[0]["expected"], f[0]["observed"]), ("gfs_seamless", "available", "absent"))
    def test_interrupted_period_does_not_count(self):
        obs = self.days(3) + self.days(4, start=4)                  # day 3 never collected
        self.assertEqual([x for x in flags(store(obs))["flags"] if x["item"] == "variable:boundary_layer_height"], [])
        obs = self.days(3) + self.days(5, start=4)                  # 3 + gap + 5: still no run of 7
        self.assertEqual(flags(store(obs))["flags"], [])
        obs = self.days(3) + self.days(7, start=4); f = flags(store(obs))["flags"]; self.assertEqual((f[0]["first_day"], f[0]["days"]), ("2026-12-05", 7))
    def test_failed_days_break_the_run_and_never_count_as_removal(self):
        obs = self.days(3) + [collect(3, failed_ecmwf)] + self.days(3, start=4)
        self.assertEqual(flags(store(obs))["flags"], [])
        st = store([collect(d, failed_ecmwf) for d in range(10)])          # ten days of failures: no flag of any kind for ECMWF
        r = flags(st); self.assertFalse([x for x in r["flags"] + r["watching"] if x["model"] == "ecmwf_ifs025"])
    def test_inconsistent_day_ends_the_run(self):
        obs = self.days(3) + [collect(3, with_blh), collect(3, fn=None, hour=1)] + self.days(3, start=4)       # two collections on day 3 disagree
        r = flags(store(obs)); self.assertEqual(r["flags"], [])
        self.assertEqual(CM.day_states(store(obs))[("ecmwf_ifs025", "variable:boundary_layer_height")]["2026-12-04"], "inconsistent")
    def test_mixed_within_one_collection_is_inconsistent(self):
        def fn(m, c):
            e = with_blh(m, c)
            if m == "ecmwf_ifs025": e[3]["hourly"]["boundary_layer_height"] = [None] * len(e[3]["hourly"]["time"])
            return e
        r = flags(store([collect(d, fn) for d in range(8)]))
        self.assertFalse([x for x in r["flags"] + r["watching"] if x["item"].startswith("variable:")])      # availability itself is inconsistent: no run
        self.assertEqual([x["item"] for x in r["flags"]], ["unit:boundary_layer_height"])                 # the unit label change IS a consistent observation and is flagged separately
    def test_expected_state_never_flags(self):
        r = flags(store([collect(d) for d in range(10)])); self.assertEqual((r["flags"], r["watching"]), ([], []))

class SameDay(unittest.TestCase):
    def test_multiple_collections_one_day_count_once(self):
        obs = []
        for d in range(4): obs += [collect(d, with_blh), collect(d, with_blh, hour=2), collect(d, with_blh, hour=5)]
        self.assertEqual(len({o["archive_id"] for o in obs}), 12); st = store(obs)
        w = [x for x in flags(st)["watching"] if x["item"] == "variable:boundary_layer_height"]; self.assertEqual(w[0]["days"], 4)
        self.assertEqual(flags(st, 5)["flags"], [])
    def test_two_runs_of_one_local_day_are_one_day(self):
        a = collect(0, with_blh); b = collect(0, with_blh, hour=-7, minute=-15)       # 07:45 and 19:45 Melbourne style: both local 2026-12-01? check
        self.assertEqual(a["day"], b["day"])
    def test_day_boundary_follows_the_site_timezone_across_dst(self):
        for now in (dt.datetime(2026, 10, 3, 14, 0, tzinfo=dt.UTC), dt.datetime(2027, 4, 3, 14, 0, tzinfo=dt.UTC)):
            rec = record(lambda m, c: entries(m, c, v2=True), now=now, version=2); res, _ = AL.assess_record(rec, source={}); o = CM.observe(res)
            self.assertEqual(o["day"], rec["coverage"]["first_local_day"]); self.assertTrue(all(not mo["deviations"] for mo in o["models"].values()))
    def test_replay_does_not_duplicate_evidence(self):
        o = collect(0, with_blh); st = CM.new_state(); self.assertTrue(CM.add(st, o)); before = json.dumps(st, sort_keys=True)
        for _ in range(5): self.assertFalse(CM.add(st, copy.deepcopy(o)))
        self.assertEqual(json.dumps(st, sort_keys=True), before); self.assertEqual(len(st["archives"]), 1)
        st = store([collect(d, with_blh) for d in range(7)]); r1 = flags(st)
        for d in range(7): CM.add(st, collect(d, with_blh))
        self.assertEqual(flags(st), r1)
    def test_observation_without_day_refused(self):
        o = collect(0); o["day"] = None
        with self.assertRaises(ValueError): CM.add(CM.new_state(), o)

class NoAutomaticChange(unittest.TestCase):
    def test_review_changes_nothing(self):
        reg_before = json.dumps(REG.REGISTER, sort_keys=True); lim_before = dict(AL.KNOWN_LIMITATIONS); st = store([collect(d, with_blh) for d in range(9)]); s_before = json.dumps(st, sort_keys=True)
        r = flags(st); self.assertTrue(r["flags"])
        self.assertEqual(json.dumps(REG.REGISTER, sort_keys=True), reg_before); self.assertEqual(dict(AL.KNOWN_LIMITATIONS), lim_before); self.assertEqual(json.dumps(st, sort_keys=True), s_before)
        self.assertEqual(REG.expected_state("ecmwf_ifs025", "boundary_layer_height"), "absent")      # still expected unavailable after 9 days of values
        res, _ = AL.assess_record(record(lambda m, c: with_blh(m, c), version=2), source={}); self.assertIn("boundary_layer_height", res["known_limitations"]["ecmwf_ifs025"])
    def test_register_never_calls_unavailable_variables_permanent(self):
        for m, vs in REG.REGISTER.items():
            for v, e in vs.items(): self.assertIn(e["status"], ("documented_and_observed", "observed_docs_silent", "observed_docs_ambiguous", "observed_short_history")); self.assertTrue(e["observed"]); self.assertEqual((e["expected"], e["permanence"]), ("unavailable", "not established"))
        self.assertEqual({m: len(v) for m, v in REG.REGISTER.items()}, {"ecmwf_ifs025": 9, "icon_seamless": 3, "gfs_seamless": 0})
        self.assertEqual(REG.REGISTER["ecmwf_ifs025"]["convective_inhibition"]["status"], "observed_docs_ambiguous")
        self.assertIn("WHAT IT IS NOT: a statement that anything is permanently unsupported", REG.__doc__)

class Storage(unittest.TestCase):
    def test_assessment_records_source_and_versions_and_is_reproducible(self):
        rec = record(lambda m, c: entries(m, c, v2=True), version=2)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); path = RA.write_record(root / "stage1" / "raw_archive_v1", rec, root=root); h0 = hashlib.sha256(path.read_bytes()).hexdigest()
            import importlib.util, sys
            spec = importlib.util.spec_from_file_location("assess_stage2", Path(__file__).resolve().parent.parent / "scripts" / "assess_stage2.py"); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            import io, contextlib
            outs = []
            for _ in range(2):
                with contextlib.redirect_stdout(io.StringIO()): mod.main(base=root)
                a = next((root / "stage2" / "assessments").glob("*.assessment.json")); outs.append((a.read_bytes(), (root / "stage2" / "monitoring" / "state.json").read_bytes()))
            self.assertEqual(outs[0], outs[1]); a = json.loads(outs[0][0])
            self.assertEqual((a["assessment_version"], a["coverage_register_version"], a["source"]["sha256"], a["source"]["file"], a["source"]["schema_version"]), (AL.STAGE2_VERSION, REG.REGISTER_VERSION, h0, path.name, 2))
            self.assertEqual(len(json.loads(outs[0][1])["archives"]), 1)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), h0); self.assertEqual(sorted(p.name for p in (root / "stage1" / "raw_archive_v1").iterdir()), [path.name])
    def test_storage_refuses_operational_folders(self):
        with tempfile.TemporaryDirectory() as d:
            import importlib.util
            spec = importlib.util.spec_from_file_location("assess_stage2", Path(__file__).resolve().parent.parent / "scripts" / "assess_stage2.py"); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            with self.assertRaises(ValueError): mod.main(base=Path(mod.ROOT) / "forecast_archive")
    def test_generated_data_is_git_ignored(self):
        import subprocess
        r = subprocess.run(["git", "check-ignore", "data/local_out/stage2/assessments/x.json", "data/local_out/stage2/monitoring/state.json"], cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True)
        self.assertEqual(len(r.stdout.split()), 2)

if __name__ == "__main__": unittest.main()
