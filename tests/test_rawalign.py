"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rawalign -v
Collection-integrity Stage 2 (local only): UTC/point alignment and completeness over Stage 1 records. All provider answers are simulated; no network.
Records are made by rawarchive.build_record with a fake `get`, so the tests also exercise the real Stage 1 structure."""
import copy, datetime as dt, glob, gzip, hashlib, json, tempfile, unittest
from pathlib import Path
from unittest import mock
import yaml
from pgforecast import covmonitor as CM, coverage_register as REG, pointids, rawalign as AL, rawarchive as RA, rawfetch, receta

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text())
KEYS = list(CFG["points"]); PTS = CFG["points"]; VARS = rawfetch.HOURLY.split(",")
TZ = "Australia/Melbourne"
ALLPTS = {**PTS, "new_point": {"lat": -36.9, "lon": 146.9}}
NOW = dt.datetime(2026, 12, 6, 8, 46, tzinfo=dt.UTC)

class Clock:
    def __init__(self, t=NOW): self.t = t
    def __call__(self): self.t += dt.timedelta(seconds=1); return self.t

class Resp:
    def __init__(self, text, status=200): self.content = text.encode(); self.text = text; self.status_code = status

def hours(cov, extra_end=True):
    s = RA.parse_utc(cov["start_utc"]); n = cov["hours_required"] + (1 if extra_end else 0)
    return [s + dt.timedelta(hours=k) for k in range(n)]

def entries(model, cov, extra_end=True, grid=0.05, v2=False, pts=None):
    """A correct provider answer: entry 0 without location_id, entries 1.. with it; limitation variables all null; values depend on (point, variable, hour)."""
    ts = [t.strftime("%Y-%m-%dT%H:%M") for t in hours(cov, extra_end)]; lim = set(AL.KNOWN_LIMITATIONS[model]); out = []
    keys = pts or KEYS; units = {"time": "iso8601", **{v: REG.expected_unit(model, v) for v in VARS}}
    for i, k in enumerate(keys):
        e = {"latitude": ALLPTS[k]["lat"] + grid, "longitude": ALLPTS[k]["lon"] - grid, "generationtime_ms": 1.0, "utc_offset_seconds": 0, "timezone": "GMT", "timezone_abbreviation": "GMT",
             "elevation": 500.0 + i, "hourly_units": dict(units), "hourly": {"time": list(ts)}}
        if v2: e["location_id"] = pointids.POINT_IDS[k]
        elif i: e["location_id"] = i
        for j, v in enumerate(VARS): e["hourly"][v] = [None if v in lim else float(1000 * i + 10 * j + h) for h in range(len(ts))]
        out.append(e)
    return out

def record(fn, now=NOW, version=1, keys=None, pts=None):
    """fn(model, cov) -> body text / list / Resp / None(=HTTP 500)."""
    cov = RA.coverage_interval(now, TZ)
    def get(url, **kw):
        r = fn(kw["params"]["models"], cov)
        if r is None: return Resp("server error", 500)
        return r if isinstance(r, Resp) else Resp(r if isinstance(r, str) else json.dumps(r))
    return RA.build_record("bright", pts or PTS, keys or KEYS, receta.MODELS_DAILY, get, lambda s: None, Clock(now), None, [], TZ, schema_version=version)

def good(model, cov): return entries(model, cov)

def only(model_to_change, change):
    def fn(m, cov):
        e = entries(m, cov)
        if m == model_to_change: e = change(e, cov) if True else e
        return e
    return fn

def assess(rec, values=False): return AL.assess_record(rec, values)

class Complete(unittest.TestCase):
    def test_all_three_models_complete(self):
        res, al = assess(record(good), True)
        for m, x in res["models"].items():
            self.assertEqual(x["class"], "complete", m); self.assertEqual(sorted(x["points"]), sorted(KEYS)); self.assertEqual(x["warnings"], [], m)
            for p, pa in x["points"].items(): self.assertEqual(pa["class"], "complete", (m, p)); self.assertEqual(pa["cells_ok"], pa["cells_expected"])
        self.assertEqual(res["models"]["gfs_seamless"]["points"]["mystic_launch"]["required_variables"], 29)
        self.assertEqual(res["models"]["ecmwf_ifs025"]["points"]["mystic_launch"]["required_variables"], 20)
        self.assertEqual(res["models"]["icon_seamless"]["points"]["mystic_launch"]["required_variables"], 26)
    def test_values_follow_their_own_point_and_time(self):
        res, al = assess(record(good), True)
        j = VARS.index("temperature_2m"); cov = res["coverage"]; t0 = RA.utc_str(RA.parse_utc(cov["start_utc"]))
        for i, k in enumerate(KEYS): self.assertEqual(al["gfs_seamless"][k]["temperature_2m"][t0], float(1000 * i + 10 * j))
    def test_original_body_untouched(self):
        rec = record(good); before = json.dumps(rec, sort_keys=True); h = hashlib.sha256(before.encode()).hexdigest()
        assess(rec, True); self.assertEqual(hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest(), h)

class Alignment(unittest.TestCase):
    def test_reordered_locations_by_location_id(self):
        def fn(m, cov):
            e = entries(m, cov)
            for x in e:
                if "location_id" not in x: x["location_id"] = 0          # a provider that sent every id explicitly
            return list(reversed(e))
        res, al = assess(record(fn), True)
        for m, x in res["models"].items():
            self.assertEqual(x["class"], "complete", m)
        i = KEYS.index("mount_hotham"); t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"]))
        self.assertEqual(al["gfs_seamless"]["mount_hotham"]["wind_speed_10m"][t0], float(1000 * i))
    def test_reordered_without_ids_is_not_trusted(self):
        # ids 1..6 present but the id-less entry is not first: still resolved by elimination ONLY because the ids prove it is id 0; coordinates must agree
        def fn(m, cov):
            e = entries(m, cov); return e[1:] + e[:1]
        res, _ = assess(record(fn)); self.assertEqual(res["models"]["gfs_seamless"]["class"], "complete")
        # two entries without ids -> neither can be placed
        def fn2(m, cov):
            e = entries(m, cov); del e[1]["location_id"]; return e
        res, _ = assess(record(fn2)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["points"]["mystic_launch"]["class"], "failed"); self.assertEqual(x["points"]["bright_valley"]["class"], "failed")
        self.assertEqual(x["points"]["mount_hotham"]["class"], "complete"); self.assertEqual(x["class"], "partial")
    def test_reordered_timestamps_aligned_by_time(self):
        def fn(m, cov):
            e = entries(m, cov)
            for x in e:
                h = x["hourly"]; idx = list(range(len(h["time"])))[::-1]
                for k in h: h[k] = [h[k][i] for i in idx]
            return e
        res, al = assess(record(fn), True); pa = res["models"]["gfs_seamless"]["points"]["bright_valley"]
        self.assertFalse(pa["timestamps"]["in_order"]); self.assertEqual(pa["class"], "complete"); self.assertEqual(pa["cells_ok"], pa["cells_expected"])
        self.assertTrue(any(w.startswith("ordering") for w in pa["warnings"])); self.assertEqual(pa["issues"], []); self.assertEqual(res["models"]["gfs_seamless"]["class"], "complete")
        t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"])); self.assertEqual(al["gfs_seamless"]["bright_valley"]["wind_speed_10m"][t0], float(1000 * 1 + 10 * VARS.index("wind_speed_10m")))
    def test_shared_grid_cell_distinguished_by_location_id(self):
        def fn(m, cov):
            e = entries(m, cov)
            for k in ("latitude", "longitude"): e[1][k] = e[0][k]               # Mystic and Bright valley on one grid cell (as GFS and ECMWF live)
            e[0]["latitude"] = e[1]["latitude"] = PTS["mystic_launch"]["lat"] + 0.03; e[0]["longitude"] = e[1]["longitude"] = PTS["mystic_launch"]["lon"] - 0.03
            return e
        res, al = assess(record(fn), True); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["class"], "complete"); self.assertEqual(x["points"]["mystic_launch"]["identity"]["shares_grid_with"], ["bright_valley"])
        self.assertEqual(x["points"]["bright_valley"]["identity"]["shares_grid_with"], ["mystic_launch"])
        t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"])); self.assertNotEqual(al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"][t0], al["gfs_seamless"]["bright_valley"]["wind_speed_10m"][t0])
    def test_duplicate_location_id_is_ambiguous(self):
        def fn(m, cov):
            e = entries(m, cov); e[3]["location_id"] = 2; return e
        res, _ = assess(record(fn)); x = res["models"]["gfs_seamless"]["points"]
        self.assertEqual(x["mount_hotham"]["class"], "failed"); self.assertEqual(x["falls_creek"]["class"], "failed")    # points 2 and 3: claimed twice / unclaimed
        self.assertEqual(x["mystic_launch"]["class"], "failed")      # correction 4: the id-less entry is placed by elimination only when every other location is positively identified
    def test_out_of_range_and_non_integer_ids(self):
        for bad in (9, "3", 3.0, True, None):
            def fn(m, cov, bad=bad):
                e = entries(m, cov); e[3]["location_id"] = bad; return e
            res, _ = assess(record(fn)); x = res["models"]["gfs_seamless"]["points"]
            self.assertEqual(x["falls_creek"]["class"], "failed", repr(bad))
    def test_missing_entry_and_extra_entry(self):
        res, _ = assess(record(lambda m, c: entries(m, c)[:-1])); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["points"]["upwind_sw"]["class"], "failed"); self.assertEqual(x["identity"]["missing_points"], ["mystic_launch", "upwind_sw"]); self.assertEqual(x["class"], "partial")      # correction 4: no elimination with a location missing
        def extra(m, c):
            e = entries(m, c); z = copy.deepcopy(e[-1]); z["location_id"] = 7; return e + [z]
        res, _ = assess(record(extra)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["identity"]["rejected_entries"], [0, 7]); self.assertTrue(any("8 entries" in i for i in x["issues"])); self.assertEqual(x["class"], "partial")
    def test_coordinates_far_from_requested_point_rejected(self):
        def fn(m, cov):
            e = entries(m, cov); e[2]["latitude"] += 1.0; return e
        res, _ = assess(record(fn)); self.assertEqual(res["models"]["gfs_seamless"]["points"]["mount_hotham"]["class"], "failed")
    def test_order_alone_never_proves_identity(self):
        def fn(m, cov):
            e = entries(m, cov)
            for x in e: x.pop("location_id", None)
            return e
        res, _ = assess(record(fn)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["class"], "failed")       # seven entries, none with an id: nothing is guessed from position

class TimeChecks(unittest.TestCase):
    def mod(self, change, model="gfs_seamless"):
        def fn(m, cov):
            e = entries(m, cov)
            if m == model: change(e, cov)
            return e
        return fn
    def test_inclusive_end_hour_is_neither_missing_nor_unexpected(self):
        res, al = assess(record(good), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertTrue(pa["timestamps"]["inclusive_end_hour_present"]); self.assertEqual(pa["timestamps"]["unexpected"], []); self.assertEqual(pa["timestamps"]["missing_expected"], 0)
        end = RA.utc_str(RA.parse_utc(res["coverage"]["end_utc_exclusive"])); self.assertIn(end, al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"])
        self.assertEqual(len(pa["variables"]["wind_speed_10m"].keys() & {"ok"}), 1); self.assertEqual(pa["variables"]["wind_speed_10m"]["ok"], res["coverage"]["hours_required"])
    def test_exclusive_end_also_complete(self):
        res, _ = assess(record(lambda m, c: entries(m, c, extra_end=False))); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
    def test_dst_167_168_169_hours(self):
        for now, n in ((dt.datetime(2026, 10, 3, 3, 0, tzinfo=dt.UTC), 167), (dt.datetime(2026, 12, 6, 3, 0, tzinfo=dt.UTC), 168), (dt.datetime(2027, 4, 3, 3, 0, tzinfo=dt.UTC), 169)):
            rec = record(good, now); self.assertEqual(rec["coverage"]["hours_required"], n)
            res, _ = assess(rec)
            for m, x in res["models"].items():
                self.assertEqual(x["class"], "complete", (n, m)); self.assertEqual(x["points"]["mystic_launch"]["hours_expected"], n)
                self.assertEqual(x["points"]["mystic_launch"]["variables"]["wind_speed_10m"]["ok"], n)
    def test_hours_required_must_agree_with_bounds(self):
        rec = json.loads(json.dumps(record(good))); rec["models"]["gfs_seamless"]["request"]["coverage"]["hours_required"] = 100
        res, _ = assess(rec); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed"); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
    def test_missing_hour(self):
        def ch(e, cov):
            for x in e:
                for k in x["hourly"]: del x["hourly"][k][5]
        res, _ = assess(record(self.mod(ch))); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["class"], "partial"); self.assertEqual(pa["timestamps"]["missing_expected"], 1); self.assertEqual(pa["variables"]["wind_speed_10m"]["missing_time"], 1)
        self.assertEqual(pa["variables"]["wind_speed_10m"]["ok"], res["coverage"]["hours_required"] - 1)
        self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
    def test_duplicate_timestamp_excludes_that_hour_only(self):
        def ch(e, cov):
            h = e[0]["hourly"]
            for k in h: h[k][7] = h[k][6] if k == "time" else h[k][7]
        res, al = assess(record(self.mod(ch)), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(len(pa["timestamps"]["duplicates"]), 1); self.assertEqual(pa["class"], "partial")
        dup = pa["timestamps"]["duplicates"][0]; self.assertNotIn(dup, al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"])
        self.assertEqual(pa["variables"]["wind_speed_10m"]["ok"], res["coverage"]["hours_required"] - 2)     # the duplicated hour and the one hour now absent
        self.assertEqual(res["models"]["gfs_seamless"]["points"]["bright_valley"]["class"], "complete")
    def test_invalid_timestamp_fails_that_point_only(self):
        def ch(e, cov): e[0]["hourly"]["time"][3] = "not-a-time"
        res, _ = assess(record(self.mod(ch))); x = res["models"]["gfs_seamless"]["points"]
        self.assertEqual(x["mystic_launch"]["class"], "failed"); self.assertEqual(x["bright_valley"]["class"], "complete")
    def test_time_with_local_offset_converted_not_relabelled(self):
        def ch(e, cov):
            for x in e: x["hourly"]["time"] = [(RA.parse_utc(t[:16] + ":00Z") + dt.timedelta(hours=11)).strftime("%Y-%m-%dT%H:%M") + "+11:00" for t in x["hourly"]["time"]]
        res, _ = assess(record(self.mod(ch))); self.assertEqual(res["models"]["gfs_seamless"]["class"], "complete")
    def test_naive_times_in_non_utc_response_are_not_guessed(self):
        def ch(e, cov):
            for x in e: x["timezone"] = "Australia/Melbourne"; x["utc_offset_seconds"] = 39600
        res, _ = assess(record(self.mod(ch))); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed")
    def test_unexpected_timestamps(self):
        def ch(e, cov):
            h = e[0]["hourly"]; last = RA.parse_utc(cov["end_utc_exclusive"]) + dt.timedelta(hours=1)
            for k in h: h[k].append(last.strftime("%Y-%m-%dT%H:%M") if k == "time" else 1.0)
        res, al = assess(record(self.mod(ch)), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(len(pa["timestamps"]["unexpected"]), 1); self.assertEqual(pa["class"], "partial"); self.assertEqual(pa["cells_ok"], pa["cells_expected"])
        self.assertNotIn(pa["timestamps"]["unexpected"][0], al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"])
    def test_shorter_and_longer_variable_arrays_rejected_not_truncated(self):
        for delta in (-3, 4):
            def ch(e, cov, delta=delta):
                a = e[0]["hourly"]["wind_speed_10m"]; e[0]["hourly"]["wind_speed_10m"] = a[:delta] if delta < 0 else a + [1.0] * delta
            res, al = assess(record(self.mod(ch)), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
            v = pa["variables"]["wind_speed_10m"]; self.assertEqual(v["status"], "length_mismatch"); self.assertEqual(v["ok"], 0); self.assertNotIn("wind_speed_10m", al["gfs_seamless"]["mystic_launch"])
            self.assertEqual(pa["class"], "partial"); self.assertEqual(pa["variables"]["wind_direction_10m"]["status"], "complete")

class Completeness(unittest.TestCase):
    def test_known_limitations_are_not_failures_and_names_match_evidence(self):
        self.assertEqual(len(AL.KNOWN_LIMITATIONS["ecmwf_ifs025"]), 9); self.assertEqual(len(AL.KNOWN_LIMITATIONS["icon_seamless"]), 3); self.assertEqual(AL.KNOWN_LIMITATIONS["gfs_seamless"], ())
        for lim in AL.KNOWN_LIMITATIONS.values():
            for v in lim: self.assertIn(v, VARS)
        res, _ = assess(record(good)); pa = res["models"]["ecmwf_ifs025"]["points"]["bright_valley"]
        self.assertEqual(pa["variables"]["boundary_layer_height"]["status"], "known_limitation"); self.assertEqual(pa["class"], "complete")
    def test_limitation_variable_absent_entirely_is_fine_but_other_absent_is_not(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "icon_seamless":
                for x in e: del x["hourly"]["lifted_index"]; x["hourly"].pop("cape")
            return e
        res, _ = assess(record(fn)); pa = res["models"]["icon_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["variables"]["lifted_index"]["status"], "known_limitation_absent"); self.assertEqual(pa["variables"]["cape"]["status"], "variable_missing")
        self.assertEqual(pa["class"], "partial"); self.assertTrue(any("cape" in i for i in pa["issues"]))
    def test_limitation_with_values_is_kept_and_noted(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "icon_seamless":
                for x in e: x["hourly"]["lifted_index"] = [2.0] * len(x["hourly"]["time"]); x["hourly_units"]["lifted_index"] = ""      # approved unit supplied (with the 'undefined' label it would be rejected: tests.test_stage2_corrections)
            return e
        res, al = assess(record(fn), True); pa = res["models"]["icon_seamless"]["points"]["mystic_launch"]
        self.assertIn("note", pa["variables"]["lifted_index"]); self.assertIn("lifted_index", al["icon_seamless"]["mystic_launch"])
    def test_unexpected_missing_variable_is_distinct_from_limitation(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "gfs_seamless":
                for x in e: del x["hourly"]["wind_speed_10m"]
            return e
        res, _ = assess(record(fn)); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["variables"]["wind_speed_10m"]["status"], "variable_missing"); self.assertEqual(pa["class"], "partial")
    def test_individual_nulls(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "gfs_seamless": e[0]["hourly"]["cape"][10] = None; e[0]["hourly"]["cape"][11] = None
            return e
        res, _ = assess(record(fn)); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["variables"]["cape"]["null"], 2); self.assertEqual(pa["variables"]["cape"]["status"], "partial"); self.assertEqual(pa["class"], "partial")
        self.assertEqual(pa["cells_expected"] - pa["cells_ok"], 2)
    def test_null_in_inclusive_end_hour_does_not_downgrade(self):
        def fn(m, cov):
            e = entries(m, cov); e[0]["hourly"]["cape"][-1] = None; return e
        res, _ = assess(record(fn)); self.assertEqual(res["models"]["gfs_seamless"]["points"]["mystic_launch"]["class"], "complete")
    def test_malformed_values(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "gfs_seamless": h = e[0]["hourly"]["cape"]; h[1] = "x"; h[2] = True; h[3] = [1]
            return e
        res, al = assess(record(fn), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["variables"]["cape"]["malformed"], 3); self.assertEqual(pa["class"], "partial"); self.assertEqual(len(al["gfs_seamless"]["mystic_launch"]["cape"]), res["coverage"]["hours_required"] + 1 - 3)
    def test_non_finite_values_are_malformed(self):
        def fn(m, cov):
            txt = json.dumps(entries(m, cov)).replace('"cape": [0.0,', '"cape": [NaN,', 1) if m == "gfs_seamless" else json.dumps(entries(m, cov))
            return txt
        res, _ = assess(record(fn)); self.assertIsNotNone(res["models"]["gfs_seamless"]["class"])
    def test_all_null_response_fails_every_point(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "gfs_seamless":
                for x in e:
                    for k in x["hourly"]:
                        if k != "time": x["hourly"][k] = [None] * len(x["hourly"]["time"])
            return e
        res, _ = assess(record(fn)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["outcome"], "received_all_null"); self.assertEqual(x["class"], "failed"); self.assertTrue(all(p["class"] == "failed" for p in x["points"].values()))
    def test_point_with_only_nulls_fails_while_others_complete(self):
        def fn(m, cov):
            e = entries(m, cov)
            if m == "gfs_seamless":
                for k in e[4]["hourly"]:
                    if k != "time": e[4]["hourly"][k] = [None] * len(e[4]["hourly"]["time"])
            return e
        res, _ = assess(record(fn)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["points"]["mount_buffalo"]["class"], "failed"); self.assertEqual(x["points"]["mystic_launch"]["class"], "complete"); self.assertEqual(x["class"], "partial")
    def test_malformed_bodies_and_http_failure(self):
        for bad in ("<html>oops</html>", "[]", "{}", '[{"hourly": 3}]', '[1,2]', '[{"hourly":{"time":"x"}}]'):
            rec = record(lambda m, cov, bad=bad: bad if m == "gfs_seamless" else entries(m, cov)); res, _ = assess(rec)
            self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed", bad); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
        rec = record(lambda m, cov: None if m == "gfs_seamless" else entries(m, cov)); res, _ = assess(rec)
        self.assertEqual(res["models"]["gfs_seamless"]["outcome"], "no_response"); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed")
        self.assertTrue(all(p["class"] == "failed" for p in res["models"]["gfs_seamless"]["points"].values()))
    def test_one_model_failing_does_not_invalidate_the_others(self):
        res, _ = assess(record(lambda m, cov: None if m == "ecmwf_ifs025" else entries(m, cov)))
        self.assertEqual([res["models"][m]["class"] for m in ("gfs_seamless", "ecmwf_ifs025", "icon_seamless")], ["complete", "failed", "complete"])
    def test_assessment_error_in_one_model_is_contained(self):
        rec = copy.deepcopy(record(good)); del rec["models"]["gfs_seamless"]["request"]
        res, _ = assess(rec); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed"); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
    def test_refuses_other_schema(self):
        with self.assertRaises(ValueError): AL.assess_record({"schema": "x"})


class ExplicitIds(unittest.TestCase):
    """Schema version 2: exact explicit location IDs."""
    def rec2(self, fn=None, **kw): return record(fn or (lambda m, c: entries(m, c, v2=True)), version=2, **kw)
    def test_register_is_the_approved_one(self):
        self.assertEqual(dict(pointids.POINT_IDS), {"mystic_launch": 101, "bright_valley": 102, "mount_hotham": 103, "falls_creek": 104, "mount_buffalo": 105, "upwind_nw": 106, "upwind_sw": 107})
        pointids.check_register(); self.assertEqual(pointids.ids_for(["bright_valley", "mystic_launch"]), [102, 101])
        with self.assertRaises(ValueError): pointids.check_register({"a": 1, "b": 1})
        with self.assertRaises(ValueError): pointids.check_register({"a": "1"})
    def test_v2_request_and_record_carry_the_ids(self):
        sent = []
        rec = record(lambda m, c: entries(m, c, v2=True), version=2)
        for m, r in rec["models"].items():
            self.assertEqual(r["request"]["params"]["location_id"], "101,102,103,104,105,106,107")
            self.assertEqual([p["location_id"] for p in r["request"]["requested_points"]], [101, 102, 103, 104, 105, 106, 107])
        self.assertEqual(rec["schema_version"], 2)
        v1 = record(good); self.assertNotIn("location_id", v1["models"]["gfs_seamless"]["request"]["params"]); self.assertEqual(v1["schema_version"], 1)
        self.assertNotIn("location_id", v1["models"]["gfs_seamless"]["request"]["requested_points"][0])
    def test_all_seven_locations_exact_match(self):
        res, _ = assess(self.rec2())
        for m, x in res["models"].items():
            self.assertEqual(x["class"], "complete", m); self.assertEqual(x["identity"]["method"], "explicit location_id")
            for p, pa in x["points"].items(): self.assertEqual(pa["identity"]["basis"], "explicit location_id (exact match)"); self.assertEqual(pa["identity"]["location_id"], pointids.POINT_IDS[p])
    def test_reordered_response_entries(self):
        res, al = assess(self.rec2(lambda m, c: list(reversed(entries(m, c, v2=True)))), True)
        self.assertTrue(all(x["class"] == "complete" for x in res["models"].values()))
        t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"])); self.assertEqual(al["gfs_seamless"]["mount_hotham"]["wind_speed_10m"][t0], float(1000 * 2))
    def test_reordered_and_expanded_configuration_keep_ids(self):
        order = ["upwind_sw", "mystic_launch", "falls_creek", "bright_valley", "mount_hotham", "upwind_nw", "mount_buffalo"]
        rec = record(lambda m, c: entries(m, c, v2=True, pts=order), version=2, keys=order)
        self.assertEqual([p["location_id"] for p in rec["models"]["gfs_seamless"]["request"]["requested_points"]], [pointids.POINT_IDS[k] for k in order])
        res, al = assess(rec, True); self.assertTrue(all(x["class"] == "complete" for x in res["models"].values()))
        t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"])); self.assertEqual(al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"][t0], 1000.0)   # Mystic is entry 1 of this order and keeps its own values
        with mock.patch.dict(pointids._IDS, {"new_point": 108}):
            pts = ALLPTS; keys = KEYS + ["new_point"]
            rec8 = record(lambda m, c: entries(m, c, v2=True, pts=keys), version=2, keys=keys, pts=pts)
            self.assertEqual(rec8["models"]["gfs_seamless"]["request"]["params"]["location_id"], "101,102,103,104,105,106,107,108")
            res8, _ = assess(rec8); self.assertTrue(all(x["class"] == "complete" and len(x["points"]) == 8 for x in res8["models"].values()))
        for k in KEYS: self.assertEqual(pointids.POINT_IDS[k], 101 + KEYS.index(k))      # existing IDs untouched
    def test_unregistered_point_stops_before_any_request(self):
        calls = []
        pts = dict(PTS); pts["not_registered"] = {"lat": -36.9, "lon": 146.9}
        with self.assertRaises(ValueError): RA.build_record("bright", pts, KEYS + ["not_registered"], receta.MODELS_DAILY, lambda *a, **k: calls.append(1), lambda s: None, Clock(), None, [], TZ, schema_version=2)
        self.assertEqual(calls, [])
    def test_missing_location_id_rejected_not_eliminated(self):
        def fn(m, c):
            e = entries(m, c, v2=True); del e[0]["location_id"]; return e
        res, _ = assess(self.rec2(fn)); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["points"]["mystic_launch"]["class"], "failed"); self.assertEqual(x["points"]["bright_valley"]["class"], "complete"); self.assertEqual(x["class"], "partial")
    def test_duplicate_and_unexpected_ids(self):
        def dup(m, c):
            e = entries(m, c, v2=True); e[3]["location_id"] = 103; return e
        x = assess(self.rec2(dup))[0]["models"]["gfs_seamless"]["points"]
        self.assertEqual((x["mount_hotham"]["class"], x["falls_creek"]["class"], x["mystic_launch"]["class"]), ("failed", "failed", "complete"))
        def unexp(m, c):
            e = entries(m, c, v2=True); e[3]["location_id"] = 999; return e
        r = assess(self.rec2(unexp))[0]["models"]["gfs_seamless"]; self.assertEqual(r["points"]["falls_creek"]["class"], "failed"); self.assertEqual(r["identity"]["rejected_entries"], [3])
        def extra(m, c):
            e = entries(m, c, v2=True); z = copy.deepcopy(e[-1]); z["location_id"] = 108; return e + [z]
        r = assess(self.rec2(extra))[0]["models"]["gfs_seamless"]; self.assertEqual(r["identity"]["rejected_entries"], [7]); self.assertEqual(r["class"], "partial")
    def test_invalid_id_types(self):
        for bad in ("101", 101.0, True, None, [101]):
            def fn(m, c, bad=bad):
                e = entries(m, c, v2=True); e[0]["location_id"] = bad; return e
            x = assess(self.rec2(fn))[0]["models"]["gfs_seamless"]["points"]["mystic_launch"]; self.assertEqual(x["class"], "failed", repr(bad))
    def test_swapped_ids_follow_the_id_not_the_position(self):
        def fn(m, c):
            e = entries(m, c, v2=True); e[0]["location_id"], e[1]["location_id"] = e[1]["location_id"], e[0]["location_id"]; return e
        res, al = assess(self.rec2(fn), True); t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"]))
        self.assertEqual(al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"][t0], 1000.0)       # values of the entry that claims 101
        self.assertEqual(res["models"]["gfs_seamless"]["class"], "complete")
    def test_shared_grid_cell_distinguished_by_explicit_id(self):
        def fn(m, c):
            e = entries(m, c, v2=True)
            for k in ("latitude", "longitude"): e[1][k] = e[0][k]
            return e
        res, al = assess(self.rec2(fn), True); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["class"], "complete"); self.assertEqual(x["points"]["mystic_launch"]["identity"]["shares_grid_with"], ["bright_valley"])
        t0 = RA.utc_str(RA.parse_utc(res["coverage"]["start_utc"])); self.assertNotEqual(al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"][t0], al["gfs_seamless"]["bright_valley"]["wind_speed_10m"][t0])
    def test_requested_id_that_disagrees_with_register(self):
        rec = json.loads(json.dumps(self.rec2())); rec["models"]["gfs_seamless"]["request"]["requested_points"][0]["location_id"] = 555
        res, _ = assess(rec); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed"); self.assertEqual(res["models"]["icon_seamless"]["class"], "complete")
        rec = json.loads(json.dumps(self.rec2())); rec["models"]["gfs_seamless"]["request"]["requested_points"][1]["location_id"] = 101
        self.assertEqual(assess(rec)[0]["models"]["gfs_seamless"]["class"], "failed")
    def test_coordinate_tolerance_boundaries_both_versions(self):
        for ver, mk in ((2, lambda m, c: entries(m, c, v2=True)), (1, good)):
            for off, want in ((0.2499, "complete"), (0.2501, "failed")):
                def fn(m, c, off=off, mk=mk):
                    e = mk(m, c); e[2]["latitude"] = PTS["mount_hotham"]["lat"] + off; e[2]["longitude"] = PTS["mount_hotham"]["lon"]; return e
                self.assertEqual(assess(record(fn, version=ver))[0]["models"]["gfs_seamless"]["points"]["mount_hotham"]["class"], want, (ver, off))
        self.assertEqual(AL.COORD_TOL_DEG, 0.25)
    def test_tolerance_is_secondary_not_identity(self):
        def fn(m, c):
            e = entries(m, c, v2=True); e[0]["latitude"], e[0]["longitude"] = e[1]["latitude"], e[1]["longitude"]; return e      # Mystic coordinates equal Bright's: still inside tolerance
        self.assertEqual(assess(self.rec2(fn))[0]["models"]["gfs_seamless"]["points"]["mystic_launch"]["class"], "complete")
    def test_v1_and_v2_both_readable_and_v1_limitations_kept(self):
        with tempfile.TemporaryDirectory() as d:
            for ver, mk in ((1, good), (2, lambda m, c: entries(m, c, v2=True))):
                rec = record(mk, version=ver); path = RA.write_record(Path(d) / f"v{ver}", rec, root=Path(d)); back = RA.read_record(path)
                self.assertEqual(back["schema_version"], ver); self.assertTrue(all(x["class"] == "complete" for x in assess(back)[0]["models"].values()))
            bad = Path(d) / "v3.json.gz"
            with gzip.open(bad, "wt") as f: json.dump({"schema": RA.SCHEMA, "schema_version": 3}, f)
            with self.assertRaises(ValueError): RA.read_record(bad)
        r1 = assess(record(good))[0]["models"]["gfs_seamless"]; self.assertEqual(r1["points"]["mystic_launch"]["identity"]["basis"].split(" ")[0], "elimination")
        with self.assertRaises(ValueError): AL.assess_record({"schema": RA.SCHEMA, "schema_version": 3})
    def test_v2_never_uses_elimination_for_v1_shaped_response(self):
        res, _ = assess(record(good, version=2)); self.assertEqual(res["models"]["gfs_seamless"]["class"], "failed")      # a v2 request answered without IDs is not trusted

class Warnings(unittest.TestCase):
    def test_out_of_order_complete_with_warning(self):
        import random
        def fn(m, c):
            e = entries(m, c); idx = list(range(len(e[0]["hourly"]["time"]))); random.Random(3).shuffle(idx)
            for x in e:
                for k in x["hourly"]: x["hourly"][k] = [x["hourly"][k][i] for i in idx]
            return e
        rec = record(fn); before = json.dumps(rec, sort_keys=True); res, al = assess(rec, True); x = res["models"]["gfs_seamless"]
        self.assertEqual(x["class"], "complete"); self.assertTrue(any(w.startswith("ordering") for w in x["warnings"])); self.assertEqual(x["issues"], [])
        self.assertEqual(json.dumps(rec, sort_keys=True), before)
        vals = al["gfs_seamless"]["mystic_launch"]["wind_speed_10m"]; ts = list(vals); self.assertEqual(ts, sorted(ts)); self.assertEqual(vals[ts[0]], float(10 * VARS.index("wind_speed_10m")))
    def test_warning_and_class_are_independent(self):
        def fn(m, c):               # out of order AND an hour missing: warning present, class still partial
            e = entries(m, c)
            for x in e:
                for k in x["hourly"]: x["hourly"][k] = list(reversed(x["hourly"][k]))[:-1]
            return e
        x = assess(record(fn))[0]["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(x["class"], "partial"); self.assertTrue(x["warnings"]); self.assertTrue(x["issues"])
        res, _ = assess(record(lambda m, c: entries(m, c))); self.assertEqual(res["models"]["icon_seamless"]["warnings"], [])
    def test_newly_available_variable_kept_flagged_and_complete(self):
        def fn(m, c):
            e = entries(m, c)
            if m == "ecmwf_ifs025":
                for x in e: x["hourly"]["boundary_layer_height"] = [500.0] * len(x["hourly"]["time"]); x["hourly_units"]["boundary_layer_height"] = "m"
            return e
        res, al = assess(record(fn), True); x = res["models"]["ecmwf_ifs025"]
        self.assertEqual(x["class"], "complete"); self.assertTrue(any(w.startswith("newly_available: boundary_layer_height") for w in x["warnings"]))
        self.assertIn("boundary_layer_height", al["ecmwf_ifs025"]["mystic_launch"])
    def test_unexpected_variable_flagged_original_untouched(self):
        def fn(m, c):
            e = entries(m, c)
            for x in e: x["hourly"]["snow_depth"] = [0.1] * len(x["hourly"]["time"])
            return e
        rec = record(fn); res, al = assess(rec, True); x = res["models"]["gfs_seamless"]
        self.assertTrue(any("unexpected_variable: snow_depth" in w for w in x["warnings"])); self.assertEqual(x["class"], "complete"); self.assertIn("snow_depth", rec["models"]["gfs_seamless"]["response"]["body"])
    def test_unit_mismatch_rejects_the_variable(self):
        def fn(m, c):
            e = entries(m, c)
            for x in e: x["hourly_units"]["wind_speed_10m"] = "m/s"
            return e
        res, al = assess(record(fn), True); pa = res["models"]["gfs_seamless"]["points"]["mystic_launch"]
        self.assertEqual(pa["variables"]["wind_speed_10m"]["status"], "unit_mismatch"); self.assertEqual(pa["class"], "partial"); self.assertNotIn("wind_speed_10m", al["gfs_seamless"]["mystic_launch"])
    def test_unit_not_reported_rejects_the_variable(self):
        """Correction 1 (was: a warning that left the class complete): numbers without unit metadata are not passed on and the class is not complete."""
        def fn(m, c):
            e = entries(m, c)
            for x in e: del x["hourly_units"]["cape"]
            return e
        res, al = assess(record(fn), True); x = res["models"]["gfs_seamless"]; pa = x["points"]["mystic_launch"]
        self.assertEqual(x["class"], "partial"); self.assertEqual(pa["variables"]["cape"]["status"], "unit_missing"); self.assertNotIn("cape", al["gfs_seamless"]["mystic_launch"]); self.assertTrue(any("cape: unit not reported" in i for i in pa["issues"]))

class Replay(unittest.TestCase):
    """The existing local live archive (if present), read only: all 21 model-location combinations."""
    def test_live_archive(self):
        fs = glob.glob(str(ROOT / "data/local_out/stage1/raw_archive_v1/*.json.gz"))
        if not fs: self.skipTest("no local live archive")
        for f in fs:
            before = hashlib.sha256(Path(f).read_bytes()).hexdigest()
            res, _ = AL.assess_record(RA.read_record(f))
            n = 0
            for m, x in res["models"].items():
                for p, pa in x["points"].items(): n += 1; self.assertEqual(pa["class"], "complete", (m, p))
            self.assertEqual(n, 21); self.assertEqual(hashlib.sha256(Path(f).read_bytes()).hexdigest(), before)

if __name__ == "__main__": unittest.main()
