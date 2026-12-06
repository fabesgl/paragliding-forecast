"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage2_corrections -v
Collection-integrity Stage 2, independent-verification corrections (local only, simulated responses, no network):
 1. availability / validity / usability are separate (units gate what enters aligned data, never what is preserved or detected)
 2. unit changes are monitored independently of acceptance
 3. monitoring evidence needs every requested location
 4. version 1 identification by elimination only when every other location is positively and uniquely identified."""
import copy, hashlib, json, unittest
from tests.test_rawalign import KEYS, PTS, VARS, assess, entries, good, record, RA, AL, REG
from tests.test_covmonitor import collect, store, flags, no_wind, with_blh, D0
from pgforecast import covmonitor as CM

N = len(KEYS)


def blh_units(unit):
    """ECMWF starts returning boundary_layer_height numbers with the given unit label (None = label removed)."""
    def fn(m, c):
        e = entries(m, c, v2=True)
        if m == "ecmwf_ifs025":
            for x in e:
                x["hourly"]["boundary_layer_height"] = [500.0] * len(x["hourly"]["time"])
                if unit is None: x["hourly_units"].pop("boundary_layer_height", None)
                else: x["hourly_units"]["boundary_layer_height"] = unit
        return e
    return fn


def gfs_wind_unit(unit, v2=True):
    """GFS wind_speed_10m returned with the given unit (None = label removed)."""
    def fn(m, c):
        e = entries(m, c, v2=v2)
        if m == "gfs_seamless":
            for x in e:
                if unit is None: x["hourly_units"].pop("wind_speed_10m", None)
                else: x["hourly_units"]["wind_speed_10m"] = unit
        return e
    return fn


def one_location(m, c):
    """GFS answers only for the first requested location, and wind speed is all null there."""
    e = entries(m, c, v2=True)
    if m == "gfs_seamless":
        e = e[:1]; e[0]["hourly"]["wind_speed_10m"] = [None] * len(e[0]["hourly"]["time"])
    return e


class UnitsGateAlignedData(unittest.TestCase):
    """Correction 1."""
    def test_bananas_on_newly_available_variable_not_aligned_but_preserved_and_flagged(self):
        rec = record(blh_units("bananas"), version=2); res, al = assess(rec, True); x = res["models"]["ecmwf_ifs025"]
        for p in KEYS: self.assertNotIn("boundary_layer_height", al["ecmwf_ifs025"][p])
        self.assertTrue(any(w.startswith("newly_available: boundary_layer_height") for w in x["warnings"]))
        v = x["points"]["mystic_launch"]["variables"]["boundary_layer_height"]
        self.assertEqual((v["availability"], v["unit_validity"], v["usable"]), ("values_returned", "unapproved", False))
        self.assertIn("bananas", json.dumps(rec["models"]["ecmwf_ifs025"]["response"]))      # original response preserved whatever the classification
        self.assertEqual(x["class"], "complete")           # not a required variable: its rejection removes nothing that was required
    def test_newly_available_with_missing_unit_not_aligned(self):
        res, al = assess(record(blh_units(None), version=2), True)
        self.assertNotIn("boundary_layer_height", al["ecmwf_ifs025"]["mystic_launch"])
        v = res["models"]["ecmwf_ifs025"]["points"]["mystic_launch"]["variables"]["boundary_layer_height"]
        self.assertEqual((v["availability"], v["unit_validity"], v["usable"]), ("values_returned", "missing", False))
        self.assertTrue(any(w.startswith("newly_available: boundary_layer_height") for w in res["models"]["ecmwf_ifs025"]["warnings"]))
    def test_newly_available_with_approved_unit_still_kept(self):
        res, al = assess(record(blh_units("m"), version=2), True)
        self.assertIn("boundary_layer_height", al["ecmwf_ifs025"]["mystic_launch"]); self.assertEqual(res["models"]["ecmwf_ifs025"]["class"], "complete")
    def test_missing_unit_on_required_variable_rejected_and_not_complete(self):
        res, al = assess(record(gfs_wind_unit(None), version=2), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertNotIn("wind_speed_10m", al["gfs_seamless"]["mystic_launch"])
        v = pa["variables"]["wind_speed_10m"]; self.assertEqual((v["availability"], v["unit_validity"], v["usable"], v["status"]), ("values_returned", "missing", False, "unit_missing"))
        self.assertEqual(pa["class"], "partial"); self.assertEqual(res["models"]["gfs_seamless"]["class"], "partial"); self.assertLess(pa["cells_ok"], pa["cells_expected"])
    def test_changed_unit_on_required_variable_rejected_and_not_complete(self):
        res, al = assess(record(gfs_wind_unit("m/s"), version=2), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertNotIn("wind_speed_10m", al["gfs_seamless"]["mystic_launch"])
        v = pa["variables"]["wind_speed_10m"]; self.assertEqual((v["availability"], v["unit_validity"], v["usable"], v["status"]), ("values_returned", "unapproved", False, "unit_mismatch"))
        self.assertEqual(pa["class"], "partial")
    def test_no_conversion_and_other_variables_untouched(self):
        res, al = assess(record(gfs_wind_unit("m/s"), version=2), True)
        self.assertIn("wind_gusts_10m", al["gfs_seamless"]["mystic_launch"]); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
    def test_unit_missing_on_an_absent_variable_is_not_an_issue(self):
        def fn(m, c):
            e = entries(m, c, v2=True)
            if m == "ecmwf_ifs025":
                for x in e: x["hourly_units"].pop("boundary_layer_height", None)
            return e
        self.assertEqual(assess(record(fn, version=2))[0]["models"]["ecmwf_ifs025"]["class"], "complete")
    def test_availability_validity_usability_independent(self):
        res = assess(record(lambda m, c: entries(m, c, v2=True), version=2))[0]; pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        v = pa["variables"]["wind_speed_10m"]; self.assertEqual((v["availability"], v["unit_validity"], v["usable"]), ("values_returned", "approved", True))
        pa = res["models"]["ecmwf_ifs025"]["points"]["mystic_launch"]
        v = pa["variables"]["boundary_layer_height"]; self.assertEqual((v["availability"], v["usable"]), ("no_values", False))
    def test_original_preserved_and_assessment_deterministic(self):
        rec = record(gfs_wind_unit("m/s"), version=2); h = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
        a = json.dumps(AL.assess_record(rec)[0], sort_keys=True); b = json.dumps(AL.assess_record(copy.deepcopy(rec))[0], sort_keys=True)
        self.assertEqual(a, b); self.assertEqual(hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest(), h)


class UnitMonitoring(unittest.TestCase):
    """Correction 2."""
    def test_changed_unit_recorded_immediately_though_values_are_rejected(self):
        mo = collect(0, gfs_wind_unit("m/s"))["models"]["gfs_seamless"]
        self.assertEqual(mo["items"]["unit:wind_speed_10m"], "m/s"); self.assertIn("unit:wind_speed_10m", mo["deviations"])
        self.assertEqual(mo["items"]["variable:wind_speed_10m"], "available")           # availability is its own fact: values did arrive
    def test_missing_unit_distinct_from_changed_unit(self):
        miss = collect(0, gfs_wind_unit(None))["models"]["gfs_seamless"]; chg = collect(0, gfs_wind_unit("m/s"))["models"]["gfs_seamless"]
        self.assertIn("unit:wind_speed_10m", miss["deviations"]); self.assertNotEqual(miss["items"]["unit:wind_speed_10m"], chg["items"]["unit:wind_speed_10m"])
        self.assertNotIn(miss["items"]["unit:wind_speed_10m"], ("km/h", "m/s"))
    def test_seven_consecutive_days_flag_and_evidence_kept(self):
        r = flags(store([collect(d, gfs_wind_unit("m/s")) for d in range(7)])); f = [x for x in r["flags"] if x["item"] == "unit:wind_speed_10m"]
        self.assertEqual(len(f), 1); self.assertEqual((f[0]["expected"], f[0]["observed"], f[0]["days"], f[0]["reached_threshold_on"]), ("km/h", "m/s", 7, "2026-12-07")); self.assertIn("MANUAL REVIEW", f[0]["action"])
        self.assertEqual(flags(store([collect(d, gfs_wind_unit("m/s")) for d in range(6)]))["flags"], [])
    def test_missing_unit_flag_names_missing_not_a_unit(self):
        f = [x for x in flags(store([collect(d, gfs_wind_unit(None)) for d in range(7)]))["flags"] if x["item"] == "unit:wind_speed_10m"]
        self.assertEqual(len(f), 1); self.assertNotIn(f[0]["observed"], ("km/h", "m/s", "mixed"))
    def test_unit_change_with_inconsistent_availability(self):
        def half(m, c):                     # unit changed, and wind values present at some locations but all null at another: availability is mixed
            e = gfs_wind_unit("m/s")(m, c)
            if m == "gfs_seamless": e[3]["hourly"]["wind_speed_10m"] = [None] * len(e[3]["hourly"]["time"])
            return e
        r = flags(store([collect(d, half) for d in range(8)]))
        self.assertFalse([x for x in r["flags"] + r["watching"] if x["item"] == "variable:wind_speed_10m"])       # availability inconsistent: no run
        self.assertEqual([x["observed"] for x in r["flags"] if x["item"] == "unit:wind_speed_10m"], ["m/s"])        # the unit change is still a consistent observation
    def test_no_unit_item_for_a_failed_request(self):
        o = collect(0, lambda m, c: None if m == "gfs_seamless" else entries(m, c, v2=True))["models"]["gfs_seamless"]; self.assertEqual(o["items"], {})
    def test_duplicate_and_same_day_evidence_protected(self):
        a = collect(0, gfs_wind_unit("m/s")); st = store([a, a, collect(0, gfs_wind_unit("m/s"), hour=1)])
        self.assertEqual(CM.day_states(st)[("gfs_seamless", "unit:wind_speed_10m")], {"2026-12-01": "m/s"})
        st = store([a, collect(0, gfs_wind_unit("km/h"), hour=1)]); self.assertEqual(CM.day_states(st)[("gfs_seamless", "unit:wind_speed_10m")], {"2026-12-01": "inconsistent"})
    def test_no_register_or_input_change(self):
        before = json.dumps(REG.REGISTER, sort_keys=True); flags(store([collect(d, gfs_wind_unit("m/s")) for d in range(9)]))
        self.assertEqual(json.dumps(REG.REGISTER, sort_keys=True), before); self.assertEqual(REG.expected_unit("gfs_seamless", "wind_speed_10m"), "km/h")


class LocationEvidence(unittest.TestCase):
    """Correction 3."""
    def test_one_of_seven_locations_is_not_model_wide_removal(self):
        mo = collect(0, one_location)["models"]["gfs_seamless"]
        self.assertNotIn("variable:wind_speed_10m", mo["items"]); self.assertNotIn("coverage:hours", mo["items"])
        self.assertNotIn("variable:wind_speed_10m", mo["deviations"]); self.assertTrue(mo["unknown_locations"]); self.assertEqual(len(mo["unknown_locations"]), N - 1)
    def test_never_reaches_the_threshold(self):
        r = flags(store([collect(d, one_location) for d in range(12)])); self.assertFalse([x for x in r["flags"] + r["watching"] if x["model"] == "gfs_seamless" and x["item"].startswith(("variable:", "coverage:"))])
    def test_missing_rejected_and_ambiguous_locations_are_unknown(self):
        def drop(m, c):
            e = entries(m, c, v2=True)
            if m == "gfs_seamless":
                e = e[:-1]; e[2]["location_id"] = 999            # one missing, one unexpected id (rejected)
                for x in e: x["hourly"]["wind_speed_10m"] = [None] * len(x["hourly"]["time"])
            return e
        mo = collect(0, drop)["models"]["gfs_seamless"]; self.assertNotIn("variable:wind_speed_10m", mo["items"]); self.assertNotIn("variable:wind_speed_10m", mo["deviations"])
        def dup(m, c):
            e = entries(m, c, v2=True)
            if m == "gfs_seamless":
                e[3]["location_id"] = e[2]["location_id"]
                for x in e: x["hourly"]["wind_speed_10m"] = [None] * len(x["hourly"]["time"])
            return e
        mo = collect(0, dup)["models"]["gfs_seamless"]; self.assertNotIn("variable:wind_speed_10m", mo["items"])
    def test_incomplete_hourly_coverage_not_reported_full(self):
        def short(m, c):
            e = entries(m, c, v2=True)
            if m == "gfs_seamless":
                e[:] = e[:1]; e[0]["hourly"]["time"] = e[0]["hourly"]["time"][:-5]
                for k in e[0]["hourly"]:
                    if k != "time": e[0]["hourly"][k] = e[0]["hourly"][k][:-5]
            return e
        mo = collect(0, short)["models"]["gfs_seamless"]; self.assertNotEqual(mo["items"].get("coverage:hours"), "full")
    def test_valid_model_wide_absence_across_all_locations_still_counts(self):
        mo = collect(0, no_wind)["models"]["gfs_seamless"]; self.assertEqual(mo["items"]["variable:wind_speed_10m"], "absent"); self.assertEqual(mo["unknown_locations"], [])
        r = flags(store([collect(d, no_wind) for d in range(7)])); self.assertEqual([(x["model"], x["observed"]) for x in r["flags"] if x["item"] == "variable:wind_speed_10m"], [("gfs_seamless", "absent")])
    def test_one_rejected_variable_array_at_one_location_makes_that_variable_unknown(self):
        def fn(m, c):
            e = no_wind(m, c)
            if m == "gfs_seamless": e[4]["hourly"]["wind_speed_10m"] = e[4]["hourly"]["wind_speed_10m"][:-3]     # length mismatch: rejected whole at one location
            return e
        mo = collect(0, fn)["models"]["gfs_seamless"]; self.assertNotIn("variable:wind_speed_10m", mo["items"])
    def test_requested_count_comes_from_the_record(self):
        from tests.test_rawalign import ALLPTS
        rec = record(lambda m, c: entries(m, c, v2=True)[:3], version=2, keys=KEYS[:3], pts={k: PTS[k] for k in KEYS[:3]})
        res, _ = AL.assess_record(rec, source={"file": "f", "sha256": "x"}); mo = CM.observe(res)["models"]["gfs_seamless"]
        self.assertEqual(mo["unknown_locations"], []); self.assertEqual(mo["items"]["variable:wind_speed_10m"], "available")
    def test_all_null_and_failed_remain_insufficient(self):
        o = collect(0, lambda m, c: None if m == "gfs_seamless" else entries(m, c, v2=True))["models"]["gfs_seamless"]; self.assertEqual((o["items"], o["deviations"]), ({}, []))
    def test_usable_partial_data_preserved(self):
        res, al = assess(record(one_location, version=2), True)
        self.assertIn("temperature_2m", al["gfs_seamless"]["mystic_launch"]); self.assertEqual(res["models"]["gfs_seamless"]["class"], "partial")


class V1Elimination(unittest.TestCase):
    """Correction 4. Version 1: entry 0 carries no location_id, entries 1..6 carry 1..6."""
    def mystic(self, fn):
        x = assess(record(fn))[0]["models"]["gfs_seamless"]; return x["points"]["mystic_launch"], x
    def test_valid_elimination_still_works(self):
        pa, x = self.mystic(good); self.assertEqual(pa["class"], "complete"); self.assertTrue(pa["identity"]["basis"].startswith("elimination")); self.assertEqual(x["class"], "complete")
    def test_valid_elimination_when_idless_entry_is_not_first(self):
        pa, _ = self.mystic(lambda m, c: entries(m, c)[1:] + entries(m, c)[:1]); self.assertEqual(pa["class"], "complete")
    def test_not_by_elimination_when_another_id_is_invalid(self):
        for bad in (9, "3", 3.0, True, None, -1):
            def fn(m, c, bad=bad):
                e = entries(m, c); e[3]["location_id"] = bad; return e
            pa, _ = self.mystic(fn); self.assertEqual(pa["class"], "failed", repr(bad)); self.assertIsNone(pa["identity"])
    def test_not_by_elimination_when_another_id_is_duplicated(self):
        def fn(m, c):
            e = entries(m, c); e[3]["location_id"] = 2; return e
        pa, x = self.mystic(fn); self.assertEqual(pa["class"], "failed"); self.assertEqual((x["points"]["mount_hotham"]["class"], x["points"]["falls_creek"]["class"]), ("failed", "failed"))
        self.assertEqual(x["points"]["bright_valley"]["class"], "complete")
    def test_not_by_elimination_when_another_entry_fails_coordinates(self):
        def fn(m, c):
            e = entries(m, c); e[5]["latitude"] += 1.0; return e
        pa, x = self.mystic(fn); self.assertEqual(pa["class"], "failed"); self.assertEqual(x["points"]["upwind_nw"]["class"], "failed"); self.assertEqual(x["points"]["mount_hotham"]["class"], "complete")
    def test_not_by_elimination_when_an_entry_is_missing(self):
        pa, x = self.mystic(lambda m, c: entries(m, c)[:-1]); self.assertEqual(pa["class"], "failed"); self.assertEqual(x["points"]["bright_valley"]["class"], "complete")
    def test_not_by_elimination_with_an_extra_entry(self):
        def fn(m, c):
            e = entries(m, c); z = copy.deepcopy(e[-1]); z["location_id"] = 7; return e + [z]
        pa, _ = self.mystic(fn); self.assertEqual(pa["class"], "failed")
    def test_not_by_elimination_when_idless_entry_fails_coordinates(self):
        def fn(m, c):
            e = entries(m, c); e[0]["latitude"] += 1.0; return e
        pa, x = self.mystic(fn); self.assertEqual(pa["class"], "failed"); self.assertEqual(x["points"]["bright_valley"]["class"], "complete")
    def test_two_idless_entries_unchanged(self):
        def fn(m, c):
            e = entries(m, c); del e[1]["location_id"]; return e
        pa, x = self.mystic(fn); self.assertEqual((pa["class"], x["points"]["bright_valley"]["class"], x["points"]["mount_hotham"]["class"]), ("failed", "failed", "complete"))
    def test_other_locations_still_processed_and_body_preserved(self):
        def fn(m, c):
            e = entries(m, c); e[3]["location_id"] = 9; return e
        rec = record(fn); before = json.dumps(rec, sort_keys=True); res, al = assess(rec, True); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["points"]["bright_valley"]["class"], "complete"); self.assertNotIn("mystic_launch", al["gfs_seamless"]); self.assertEqual(x["class"], "partial")
        self.assertEqual(json.dumps(rec, sort_keys=True), before)
    def test_v2_identification_unchanged(self):
        def fn(m, c):
            e = entries(m, c, v2=True); del e[0]["location_id"]; return e
        x = assess(record(fn, version=2))[0]["models"]["gfs_seamless"]; self.assertEqual(x["points"]["mystic_launch"]["class"], "failed"); self.assertEqual(x["points"]["bright_valley"]["class"], "complete")
        res, _ = assess(record(good, version=2)); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed")
        self.assertEqual(assess(record(lambda m, c: entries(m, c, v2=True), version=2))[0]["models"]["gfs_seamless"]["class"], "complete")


if __name__ == "__main__": unittest.main()
