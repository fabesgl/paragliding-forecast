"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rawarchive -v
Collection-integrity Stage 1 (local only): original responses per model, UTC, separate timestamps, provenance. All provider answers are simulated; no network."""
import csv, datetime as dt, gzip, hashlib, importlib, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
import yaml
from pgforecast import rawarchive as RA, rawfetch, receta

CFG = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text())
KEYS = list(CFG["points"]); PTS = CFG["points"]
T0 = dt.datetime(2026, 12, 6, 8, 46, tzinfo=dt.UTC)

class Clock:
    """Deterministic clock: every reading is one second after the previous."""
    def __init__(self, t=T0): self.t = t
    def __call__(self): self.t += dt.timedelta(seconds=1); return self.t

def body(model, n=len(KEYS), hours=3, null=False, tz="UTC", off=0, start="2026-12-06T00:00", extra=None, value=1.5):
    t0 = dt.datetime.fromisoformat(start)
    ents = []
    for i in range(n):
        e = {"latitude": -36.7 + i * 0.01 + sum(map(ord, model)) / 100000, "longitude": 146.9 + i * 0.01, "generationtime_ms": 0.5 + i, "utc_offset_seconds": off, "timezone": tz,
             "timezone_abbreviation": "GMT" if tz == "UTC" else "AEDT", "elevation": 700.0 + 10 * i + sum(map(ord, model)) % 50,
             "hourly_units": {"time": "iso8601", "wind_speed_10m": "km/h" if model != "icon_seamless" else "m/s", "cape": "J/kg"},
             "hourly": {"time": [(t0 + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)],
                        "wind_speed_10m": [None if null else value + h for h in range(hours)], "cape": [None if null else 0.0] * hours}}
        if extra: e.update(extra)
        ents.append(e)
    return json.dumps(ents[0] if n == 1 and False else ents, separators=(",", ":"))

class Resp:
    def __init__(self, text, status=200): self.content = text.encode() if isinstance(text, str) else text; self.text = self.content.decode("utf-8", "replace"); self.status_code = status
    def json(self): return json.loads(self.content)

def getter(fn, log=None):
    def get(url, **kw):
        if log is not None: log.append((url, kw))
        return fn(kw["params"]["models"], kw["params"])
    return get

def collect(fn, latest=None, rows=(), clock=None, log=None, sleeps=None):
    return RA.build_record("bright", PTS, KEYS, receta.MODELS_DAILY, getter(fn, log), (sleeps.append if sleeps is not None else lambda s: None), clock or Clock(), latest, list(rows), "Australia/Melbourne")

class AllModels(unittest.TestCase):
    def test_1_three_models_seven_points_kept_apart(self):
        rec = collect(lambda m, p: Resp(body(m)))
        self.assertEqual(list(rec["models"]), ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"])
        self.assertEqual(len(KEYS), 7)
        for m, r in rec["models"].items():
            self.assertEqual(r["model"], m); self.assertEqual([p["id"] for p in r["request"]["requested_points"]], KEYS)
            self.assertEqual(len(r["derived"]["entries"]), 7); self.assertEqual(r["request"]["params"]["models"], m)
            self.assertNotIn(f"_{m}", r["response"]["body"])            # no model suffix added to any field
        bodies = {m: r["response"]["body"] for m, r in rec["models"].items()}; self.assertEqual(len(set(bodies.values())), 3)
    def test_2_request_unchanged_except_utc(self):
        log = []; collect(lambda m, p: Resp(body(m)), log=log)
        self.assertEqual(len(log), 3)
        for url, kw in log:
            p = kw["params"]; self.assertEqual(url, rawfetch.URL); self.assertEqual(kw["timeout"], 60)
            self.assertEqual(p["hourly"], rawfetch.HOURLY); self.assertNotIn("forecast_days", p); self.assertEqual(p["wind_speed_unit"], "kmh")
            self.assertEqual((p["start_hour"], p["end_hour"]), ("2026-12-05T13:00", "2026-12-12T13:00"))
            self.assertEqual(p["timezone"], "UTC"); self.assertEqual(p["latitude"], ",".join(str(PTS[k]["lat"]) for k in KEYS)); self.assertEqual(p["longitude"], ",".join(str(PTS[k]["lon"]) for k in KEYS))
            self.assertEqual(set(p), {"latitude", "longitude", "hourly", "models", "start_hour", "end_hour", "timezone", "wind_speed_unit"})
        self.assertEqual([kw["params"]["models"] for _, kw in log], receta.MODELS_DAILY)
        # the operational collector still sends the local timezone: this module did not change it
        ops = []; rawfetch.fetch_model("gfs_seamless", PTS, KEYS, "Australia/Melbourne", get=lambda u, **kw: (ops.append(kw["params"]), Resp(body("gfs_seamless")))[1], sleep=lambda s: None)
        self.assertEqual(ops[0]["forecast_days"], 7)
        for k in set(ops[0]) - {"timezone", "forecast_days"}: self.assertEqual(ops[0][k], log[0][1]["params"][k], k)
        self.assertEqual(ops[0]["timezone"], "Australia/Melbourne")
    def test_no_credentials_in_record(self):
        txt = json.dumps(collect(lambda m, p: Resp(body(m)))).lower()
        for w in ("apikey", "api_key", "authorization", "bearer", "password", "token"): self.assertNotIn(w, txt)

def seq_clock(times, step=dt.timedelta(seconds=1)):
    """Clock that returns the given instants first, then keeps ticking from the last one."""
    it = iter(times); last = [None]
    def c():
        try: last[0] = next(it)
        except StopIteration: last[0] += step
        return last[0]
    return c

def U(y, mo, d, h=0, mi=0): return dt.datetime(y, mo, d, h, mi, tzinfo=dt.UTC)

class Coverage(unittest.TestCase):
    """Current Victorian calendar day + the next six complete days, boundaries from the site timezone, converted to UTC, fixed once per collection."""
    MEL = "Australia/Melbourne"
    def cov(self, now): return RA.coverage_interval(now, self.MEL)
    def check(self, now, start, end, hours, first, last):
        c = self.cov(now); self.assertEqual((c["start_hour_sent"], c["end_hour_sent"], c["hours_required"], c["first_local_day"], c["last_local_day"]), (start, end, hours, first, last))
        self.assertTrue(c["start_local"].endswith("T00:00:00" + c["start_local"][-6:])); self.assertTrue(c["end_local_exclusive"].startswith(c["end_local_exclusive"][:10] + "T00:00:00"))
        self.assertEqual((RA.parse_utc(c["end_utc_exclusive"]) - RA.parse_utc(c["start_utc"])).total_seconds() / 3600, hours); return c
    def test_summer_evening_and_morning_same_interval(self):
        ev = self.check(U(2026, 12, 6, 8, 45), "2026-12-05T13:00", "2026-12-12T13:00", 168, "2026-12-06", "2026-12-12")        # 19:45 AEDT
        mo = self.check(U(2026, 12, 5, 20, 45), "2026-12-05T13:00", "2026-12-12T13:00", 168, "2026-12-06", "2026-12-12")       # 07:45 AEDT, UTC date is still 5 Dec
        self.assertEqual({k: v for k, v in ev.items() if k != "calculated_from_utc"}, {k: v for k, v in mo.items() if k != "calculated_from_utc"})
    def test_winter_morning_and_evening(self):
        self.check(U(2026, 7, 15, 9, 45), "2026-07-14T14:00", "2026-07-21T14:00", 168, "2026-07-15", "2026-07-21")             # 19:45 AEST
        self.check(U(2026, 7, 14, 21, 45), "2026-07-14T14:00", "2026-07-21T14:00", 168, "2026-07-15", "2026-07-21")            # 07:45 AEST
    def test_whole_local_day_gives_one_interval(self):
        base = None
        for h in range(0, 24):       # every hour of local day 2026-12-06 (AEDT = UTC+11), first reading 2026-12-05T13:00Z
            c = self.cov(U(2026, 12, 5, 13) + dt.timedelta(hours=h)); base = base or (c["start_hour_sent"], c["end_hour_sent"]); self.assertEqual((c["start_hour_sent"], c["end_hour_sent"]), base)
        self.assertNotEqual(self.cov(U(2026, 12, 6, 13))["start_hour_sent"], base[0])          # 00:00 next local day: new interval
    def test_daylight_saving_start_gives_167_hours(self):
        self.check(U(2026, 10, 1, 8, 45), "2026-09-30T14:00", "2026-10-07T13:00", 167, "2026-10-01", "2026-10-07")             # 4 Oct 2026 is a 23 h day inside the week
        self.check(U(2026, 10, 3, 20, 0), "2026-10-03T14:00", "2026-10-10T13:00", 167, "2026-10-04", "2026-10-10")              # 06:00 AEST on the transition day itself (4 Oct)
        self.check(U(2026, 10, 4, 20, 0), "2026-10-04T13:00", "2026-10-11T13:00", 168, "2026-10-05", "2026-10-11")              # week after: 168
    def test_daylight_saving_end_gives_169_hours(self):
        self.check(U(2027, 4, 1, 8, 45), "2027-03-31T13:00", "2027-04-07T14:00", 169, "2027-04-01", "2027-04-07")             # 4 Apr 2027 is a 25 h day inside the week
        self.check(U(2027, 4, 3, 20, 0), "2027-04-03T13:00", "2027-04-10T14:00", 169, "2027-04-04", "2027-04-10")              # starting on the transition day
        self.check(U(2027, 4, 4, 20, 0), "2027-04-04T14:00", "2027-04-11T14:00", 168, "2027-04-05", "2027-04-11")              # week after: 168
    def test_month_and_year_and_leap_boundaries(self):
        self.check(U(2026, 12, 29, 8, 45), "2026-12-28T13:00", "2027-01-04T13:00", 168, "2026-12-29", "2027-01-04")           # crosses the year
        self.check(U(2027, 1, 31, 8, 45), "2027-01-30T13:00", "2027-02-06T13:00", 168, "2027-01-31", "2027-02-06")            # crosses a month
        self.check(U(2028, 2, 25, 8, 45), "2028-02-24T13:00", "2028-03-02T13:00", 168, "2028-02-25", "2028-03-02")            # leap day 29 Feb inside
        self.check(U(2027, 2, 25, 8, 45), "2027-02-24T13:00", "2027-03-03T13:00", 168, "2027-02-25", "2027-03-03")            # no leap day
    def test_naive_time_refused_and_semantics_flagged(self):
        with self.assertRaises(ValueError): RA.coverage_interval(dt.datetime(2026, 12, 6), self.MEL)
        n = self.cov(U(2026, 12, 6, 8, 45))["end_semantics"]; self.assertIn("does NOT state whether end_hour is inclusive", n); self.assertIn("never fewer", n)
    def test_identical_coverage_for_all_models_and_in_the_record(self):
        log = []; rec = collect(lambda m, p: Resp(body(m)), log=log)
        pairs = {(kw["params"]["start_hour"], kw["params"]["end_hour"]) for _, kw in log}; self.assertEqual(len(log), 3); self.assertEqual(len(pairs), 1)
        covs = [r["request"]["coverage"] for r in rec["models"].values()]; self.assertTrue(all(c == rec["coverage"] for c in covs))
        self.assertEqual((rec["coverage"]["start_hour_sent"], rec["coverage"]["end_hour_sent"]), next(iter(pairs)))
        for r in rec["models"].values(): self.assertEqual(r["request"]["params"]["timezone"], "UTC")
    def test_midnight_crossed_during_collection_and_retries_keeps_one_interval(self):
        # first reading 23:55 Melbourne on 6 Dec (12:55Z); gfs needs three tries with waits, later readings are after local midnight (13:00Z = 7 Dec 00:00 AEDT)
        calls = {}; log = []
        def fn(m, p):
            calls[m] = calls.get(m, 0) + 1
            return Resp("busy", 503) if m == "gfs_seamless" and calls[m] < 3 else Resp(body(m))
        clock = seq_clock([U(2026, 12, 6, 12, 55), U(2026, 12, 6, 12, 58), U(2026, 12, 6, 12, 59)], step=dt.timedelta(minutes=2))
        rec = collect(fn, clock=clock, log=log)
        self.assertEqual(rec["coverage"]["first_local_day"], "2026-12-06"); self.assertEqual(rec["coverage"]["start_hour_sent"], "2026-12-05T13:00")
        self.assertEqual(len(log), 5); self.assertEqual({(kw["params"]["start_hour"], kw["params"]["end_hour"]) for _, kw in log}, {("2026-12-05T13:00", "2026-12-12T13:00")})
        self.assertGreater(RA.parse_utc(rec["models"]["icon_seamless"]["timestamps"]["request_start_utc"]), U(2026, 12, 6, 13))      # collection really ran past local midnight
        self.assertEqual(len(rec["models"]["gfs_seamless"]["attempts"]), 3)
        later = collect(lambda m, p: Resp(body(m)), clock=Clock(U(2026, 12, 6, 13, 1)))["coverage"]; self.assertEqual(later["first_local_day"], "2026-12-07")      # a collection that STARTS after midnight gets the new day

class ReviewCorrections(unittest.TestCase):
    """Independent review findings (ChatGPT, 2026-12-06): each test failed on the code before the correction."""
    def test_r1_failed_request_time_is_not_a_response_completion(self):
        import requests
        def fn(m, p):
            if m == "icon_seamless": raise requests.ConnectionError("down")
            return Resp("busy", 503) if m == "ecmwf_ifs025" else Resp(body(m))
        rec = collect(fn)
        for a in rec["models"]["icon_seamless"]["attempts"]:
            self.assertEqual(a["outcome"], "exception"); self.assertIsNone(a["response_complete_utc"]); self.assertIsNotNone(a["failure_utc"])
        self.assertIsNone(rec["models"]["icon_seamless"]["timestamps"]["response_complete_utc"])          # no response, so no completion time
        for a in rec["models"]["ecmwf_ifs025"]["attempts"]: self.assertIsNotNone(a["response_complete_utc"]); self.assertIsNone(a["failure_utc"])   # an HTTP error WAS a response
        g = rec["models"]["gfs_seamless"]["attempts"][0]; self.assertIsNotNone(g["response_complete_utc"]); self.assertIsNone(g["failure_utc"])
    def test_r1b_success_after_failure_uses_the_successful_attempts_completion(self):
        import requests
        n = []
        def fn(m, p):
            n.append(m)
            if m == "gfs_seamless" and n.count(m) < 3: raise requests.Timeout("slow")
            return Resp(body(m))
        g = collect(fn)["models"]["gfs_seamless"]; a = g["attempts"]
        self.assertEqual([x["outcome"] for x in a], ["exception", "exception", "received"]); self.assertEqual(g["timestamps"]["response_complete_utc"], a[2]["response_complete_utc"])
        self.assertNotEqual(g["timestamps"]["response_complete_utc"], a[1]["failure_utc"])
    def test_r2_explicit_offsets_are_converted_not_overwritten(self):
        def mk(m):
            b = json.loads(body(m, n=1)); b[0]["hourly"]["time"] = ["2026-12-06T11:00+11:00", "2026-12-06T12:00+11:00", "2026-12-06T00:00Z", "2026-12-06T01:00"]; return json.dumps(b)
        e = collect(lambda m, p: Resp(mk(m)))["models"]["gfs_seamless"]["derived"]["entries"][0]
        self.assertEqual(e["valid_times_utc"], ["2026-12-06T00:00:00.000000Z", "2026-12-06T01:00:00.000000Z", "2026-12-06T00:00:00.000000Z", "2026-12-06T01:00:00.000000Z"])
        self.assertEqual(e["valid_times_original"][0], "2026-12-06T11:00+11:00"); self.assertIn("explicit", e["valid_times_note"])
        def loc(m):                                         # offsets inside a response that says it is not UTC: still honoured; naive strings there are not guessed
            b = json.loads(body(m, n=1, tz="Australia/Melbourne", off=39600)); b[0]["hourly"]["time"] = ["2026-12-06T11:00+11:00"]; return json.dumps(b)
        self.assertEqual(collect(lambda m, p: Resp(loc(m)))["models"]["gfs_seamless"]["derived"]["entries"][0]["valid_times_utc"], ["2026-12-06T00:00:00.000000Z"])
        self.assertIsNone(collect(lambda m, p: Resp(body(m, n=1, tz="Australia/Melbourne", off=39600)))["models"]["gfs_seamless"]["derived"]["entries"][0]["valid_times_utc"])
    def test_r3_every_attempts_original_body_is_kept(self):
        long_err = "x" * 300 + " end-of-error-page"; calls = []
        def fn(m, p):
            if m != "gfs_seamless": return Resp(body(m))
            calls.append(1)
            return {1: Resp("{not json"), 2: Resp(long_err, 503), 3: Resp(body(m, value=2.0))}[len(calls)]
        g = collect(fn)["models"]["gfs_seamless"]; a = g["attempts"]
        self.assertEqual([x["outcome"] for x in a], ["received_unparsable", "http_error", "received"]); self.assertEqual(g["response"]["attempt"], 3)
        self.assertEqual(RA.attempt_body(g, 1), b"{not json"); self.assertEqual(RA.attempt_body(g, 2), long_err.encode()); self.assertEqual(RA.attempt_body(g, 3), RA.decode_body(g["response"]))
        self.assertEqual(a[1]["error_text"], long_err[:100]); self.assertEqual(a[2]["body"], {"stored_in": "response"})                  # excerpt kept, full body kept, no duplicate of the chosen one
        d = Path(tempfile.mkdtemp()); rec = collect(fn); calls.clear()
        back = RA.read_record(RA.write_record(d, collect(lambda m, p: Resp("{not json") if m == "gfs_seamless" else Resp(body(m)))))      # all four attempts malformed: nothing lost
        self.assertEqual([RA.attempt_body(back["models"]["gfs_seamless"], i) for i in (1, 2, 3, 4)], [b"{not json"] * 4)
    def test_r3b_error_bodies_survive_when_no_response_ever_arrives(self):
        g = collect(lambda m, p: Resp("<html>busy " + "y" * 200, 502) if m == "gfs_seamless" else Resp(body(m)))["models"]["gfs_seamless"]
        self.assertEqual((g["outcome"], g["response"]), ("no_response", None)); self.assertEqual(RA.attempt_body(g, 4), ("<html>busy " + "y" * 200).encode())
    def test_r4_metadata_check_time_needs_every_field_and_is_not_a_confirmed_retrieval(self):
        base = {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"}
        row = dict(base, checked_utc="2026-12-06T08:30Z", model="ncep_gfs025")
        def mc(latest, rows): return collect(lambda m, p: Resp(body(m)), latest={"ncep_gfs025": latest}, rows=rows)["models"]["gfs_seamless"]["timestamps"]["metadata_checked"]
        ok = mc(base, [row]); self.assertEqual(ok["matching_log_row_utc"], "2026-12-06T08:30:00.000000Z"); self.assertIsNone(ok["utc"]); self.assertIs(ok["confirmed"], False)
        self.assertIn("does not confirm", ok["basis"])
        self.assertIsNone(mc(dict(base, status="OLDER-THAN-EXPECTED"), [row])["matching_log_row_utc"])            # same run times, different status
        self.assertIsNone(mc(base, [dict(row, status="OLDER-THAN-EXPECTED")])["matching_log_row_utc"])
        self.assertIsNone(mc(base, [{k: v for k, v in row.items() if k != "status"}])["matching_log_row_utc"])    # log row without the field
        self.assertIsNone(mc(base, [row, dict(row, checked_utc="2026-12-06T09:30Z", run_init_utc="2026-12-06T06:00Z")])["matching_log_row_utc"])   # only an EARLIER row matches
        self.assertIsNone(mc({"run_init_utc": base["run_init_utc"]}, [row])["matching_log_row_utc"])               # latest.json record incomplete
        no_status = {k: v for k, v in base.items() if k != "status"}                                                  # status missing from latest.json
        self.assertIsNone(mc(no_status, [row])["matching_log_row_utc"])                                               # (before the fix this matched on the two time fields alone)
        self.assertIsNone(mc(no_status, [{k: v for k, v in row.items() if k != "status"}])["matching_log_row_utc"])  # missing from both
        self.assertIsNone(mc(dict(base, status=None), [dict(row, status=None)])["matching_log_row_utc"])             # present but empty in both
        for gone in ("run_init_utc", "available_utc"): self.assertIsNone(mc({k: v for k, v in base.items() if k != gone}, [row])["matching_log_row_utc"])
    def test_r5_symlinks_cannot_bypass_the_operational_folders(self):
        t = Path(tempfile.mkdtemp()); fr = t / "repo"                                  # a throw-away fake repository root: the real folders are never at risk
        for n in RA.OPERATIONAL_DIRS: (fr / n).mkdir(parents=True)
        (fr / "data" / "local_out").mkdir(parents=True)
        (t / "viaA").mkdir(); (t / "viaA" / "stage1").symlink_to(fr / "predictions", target_is_directory=True)                  # stage1 -> predictions
        with self.assertRaises(ValueError): RA.safe_out_dir(t / "viaA", fr, env={})
        (t / "viaB" / "stage1").mkdir(parents=True); (t / "viaB" / "stage1" / "raw_archive_v1").symlink_to(fr / "docs", target_is_directory=True)     # final folder -> docs
        with self.assertRaises(ValueError): RA.safe_out_dir(t / "viaB", fr, env={})
        (t / "baseC").symlink_to(fr / "forecast_archive", target_is_directory=True)                                              # base -> forecast_archive
        with self.assertRaises(ValueError): RA.safe_out_dir(t / "baseC", fr, env={})
        (t / "baseD").symlink_to(fr / "data" / "local_out", target_is_directory=True)                                            # a harmless link is still allowed
        self.assertTrue(RA.safe_out_dir(t / "baseD", fr, env={}).is_relative_to(fr / "data" / "local_out"))
        rec = collect(lambda m, p: Resp(body(m)))
        for via in ("viaA", "viaB"):                                                       # the writer re-checks the resolved directory itself
            with self.assertRaises(ValueError): RA.write_record(t / via / "stage1" / "raw_archive_v1", rec, root=fr)
        for n in RA.OPERATIONAL_DIRS: self.assertEqual(list((fr / n).iterdir()), [], n)
        ok = RA.write_record(RA.safe_out_dir(t / "baseD", fr, env={}), rec, root=fr); self.assertTrue(ok.exists()); self.assertTrue(ok.resolve().is_relative_to(fr / "data" / "local_out"))
    def test_r6_outcome_is_never_no_response_when_a_body_was_kept(self):
        def mk(f):
            b = json.loads(body("gfs_seamless", n=2)); f(b); return json.dumps(b)
        cases = {"time not a list": mk(lambda b: b[0]["hourly"].update(time=5)), "time has numbers": mk(lambda b: b[1]["hourly"].update(time=[1, 2, 3])),
                 "time missing": mk(lambda b: b[0]["hourly"].pop("time")), "hourly is a list": mk(lambda b: b[0].update(hourly=[1])), "entry is a number": json.dumps([1, 2]),
                 "values not lists": mk(lambda b: b[0]["hourly"].update(cape=7)), "plain string": json.dumps("hello"), "empty list": "[]"}
        for name, bad in cases.items():
            sl = []; g = collect(lambda m, p: Resp(bad) if m == "gfs_seamless" else Resp(body(m)), sleeps=sl)["models"]["gfs_seamless"]
            self.assertIsNotNone(g["response"], name); self.assertEqual(g["response"]["body"], bad, name); self.assertEqual(g["outcome"], "received_unparsable", name); self.assertIsNone(g["derived"], name)
            self.assertEqual(len(g["attempts"]), 4, name); self.assertEqual(RA.attempt_body(g, 1), bad.encode(), name)
        for fn in (lambda m, p: Resp("x", 500), lambda m, p: Resp(body(m)), lambda m, p: Resp(body(m, null=True)), lambda m, p: Resp("{bad")):
            for r in collect(fn)["models"].values(): self.assertEqual(r["outcome"] == "no_response", r["response"] is None)

class GmtLabel(unittest.TestCase):
    """The live API labels a timezone=UTC answer 'GMT' (offset 0). UTC and GMT count as UTC only with offset exactly 0; the original metadata and strings are kept."""
    def entry(self, tz, off, abbr=None):
        def mk(m):
            b = json.loads(body(m, n=1, hours=3, tz=tz, off=off)); 
            if abbr: b[0]["timezone_abbreviation"] = abbr
            return json.dumps(b)
        return collect(lambda m, p: Resp(mk(m)))["models"]["gfs_seamless"]["derived"]["entries"][0]
    def test_gmt_with_zero_offset_converts_and_keeps_original_metadata(self):
        e = self.entry("GMT", 0, abbr="GMT"); self.assertEqual(e["valid_times_utc"], ["2026-12-06T00:00:00.000000Z", "2026-12-06T01:00:00.000000Z", "2026-12-06T02:00:00.000000Z"])
        self.assertEqual((e["returned_metadata"]["timezone"], e["returned_metadata"]["timezone_abbreviation"], e["returned_metadata"]["utc_offset_seconds"]), ("GMT", "GMT", 0))
        self.assertEqual(e["valid_times_original"], ["2026-12-06T00:00", "2026-12-06T01:00", "2026-12-06T02:00"]); self.assertIsNone(e["valid_times_note"])
    def test_utc_with_zero_offset_still_converts(self):
        e = self.entry("UTC", 0); self.assertEqual(len(e["valid_times_utc"]), 3); self.assertEqual(e["returned_metadata"]["timezone"], "UTC")
    def test_contradictory_labels_and_offsets_are_not_converted(self):
        for tz, off in (("UTC", 39600), ("GMT", 3600), ("GMT", 39600), ("UTC", -3600), ("Australia/Melbourne", 0), ("Etc/GMT", 0), ("gmt", 0), (None, 0), ("GMT", None), ("GMT", "0"), ("GMT", 0.0), ("GMT", False)):
            def mk(m):
                b = json.loads(body(m, n=1, hours=3)); b[0]["timezone"] = tz; b[0]["utc_offset_seconds"] = off; return json.dumps(b)
            e = collect(lambda m, p: Resp(mk(m)))["models"]["gfs_seamless"]["derived"]["entries"][0]
            self.assertIsNone(e["valid_times_utc"], (tz, off)); self.assertIn("without guessing", e["valid_times_note"], (tz, off)); self.assertEqual(e["returned_metadata"]["timezone"], tz)
            self.assertEqual(e["returned_metadata"]["utc_offset_seconds"], off); self.assertEqual(e["valid_times_original"][0], "2026-12-06T00:00")
    def test_explicit_offset_strings_still_win_over_the_label(self):
        def mk(m):
            b = json.loads(body(m, n=1, hours=1, tz="GMT", off=0)); b[0]["hourly"]["time"] = ["2026-12-06T11:00+11:00"]; return json.dumps(b)
        self.assertEqual(collect(lambda m, p: Resp(mk(m)))["models"]["gfs_seamless"]["derived"]["entries"][0]["valid_times_utc"], ["2026-12-06T00:00:00.000000Z"])

class RoundTrip(unittest.TestCase):
    def test_3_original_body_recovered_byte_for_byte(self):
        odd = body("gfs_seamless", extra={"future_provider_field": {"a": [1, None, "é☃"]}, "x": None})
        rec = collect(lambda m, p: Resp(odd if m == "gfs_seamless" else body(m)))
        d = Path(tempfile.mkdtemp()); path = RA.write_record(d, rec); self.assertTrue(path.name.endswith(".json.gz"))
        back = RA.read_record(path); self.assertEqual(back, json.loads(json.dumps(rec)))
        g = back["models"]["gfs_seamless"]["response"]
        self.assertEqual(RA.decode_body(g), odd.encode("utf-8")); self.assertEqual(hashlib.sha256(RA.decode_body(g)).digest(), hashlib.sha256(odd.encode()).digest()); self.assertEqual(g["body_bytes"], len(odd.encode()))
        self.assertEqual([p.name for p in d.iterdir()], [path.name])    # no .part left
    def test_binary_body_survives(self):
        raw = b"\xff\xfe not utf8 {"
        rec = collect(lambda m, p: Resp(raw) if m == "icon_seamless" else Resp(body(m)))
        r = rec["models"]["icon_seamless"]; self.assertEqual(r["response"]["body_encoding"], "base64"); self.assertEqual(RA.decode_body(r["response"]), raw)
    def test_5_unknown_fields_and_nulls_unchanged(self):
        orig = body("ecmwf_ifs025", null=True, extra={"surprise": {"k": [None, 1]}})
        rec = collect(lambda m, p: Resp(orig if m == "ecmwf_ifs025" else body(m)))
        r = rec["models"]["ecmwf_ifs025"]; self.assertEqual(r["response"]["body"], orig); self.assertEqual(r["outcome"], "received_all_null")     # kept as evidence
        self.assertEqual(r["derived"]["entries"][0]["returned_metadata"]["surprise"], {"k": [None, 1]})
        self.assertEqual(json.loads(r["response"]["body"])[0]["hourly"]["cape"], [None, None, None])
    def test_partial_response_kept(self):
        part = json.loads(body("icon_seamless")); part[3]["hourly"]["wind_speed_10m"] = [None] * 3; part = json.dumps(part)
        r = collect(lambda m, p: Resp(part if m == "icon_seamless" else body(m)))["models"]["icon_seamless"]
        self.assertEqual((r["outcome"], r["response"]["body"]), ("received", part))        # no completeness class in Stage 1

class Independence(unittest.TestCase):
    def test_4_coordinates_elevations_units_metadata_independent(self):
        rec = collect(lambda m, p: Resp(body(m)))
        meta = {m: r["derived"]["entries"][0]["returned_metadata"] for m, r in rec["models"].items()}
        self.assertEqual(len({(v["latitude"], v["elevation"]) for v in meta.values()}), 3)
        self.assertEqual(meta["icon_seamless"]["hourly_units"]["wind_speed_10m"], "m/s"); self.assertEqual(meta["gfs_seamless"]["hourly_units"]["wind_speed_10m"], "km/h")
        for m, v in meta.items():
            orig = json.loads(rec["models"][m]["response"]["body"])[0]; self.assertEqual(v, {k: x for k, x in orig.items() if k != "hourly"})
            for key in ("timezone", "utc_offset_seconds", "generationtime_ms", "elevation", "latitude", "longitude", "hourly_units"): self.assertIn(key, v)
    def test_10_single_object_and_list_shapes_preserved(self):
        one = json.loads(body("gfs_seamless", n=1))[0]; single = json.dumps(one)
        rec = collect(lambda m, p: Resp(single) if m == "gfs_seamless" else Resp(body(m)))
        g = rec["models"]["gfs_seamless"]; self.assertEqual(g["response"]["body"], single); self.assertEqual(g["derived"]["response_shape"], "object"); self.assertEqual(len(g["derived"]["entries"]), 1)
        self.assertEqual(rec["models"]["icon_seamless"]["derived"]["response_shape"], "list"); self.assertEqual(len(rec["models"]["icon_seamless"]["derived"]["entries"]), 7)
        self.assertTrue(rec["models"]["icon_seamless"]["response"]["body"].startswith("["))
    def test_one_failed_model_does_not_touch_the_others(self):
        def fn(m, p): return Resp("busy", 503) if m == "ecmwf_ifs025" else Resp(body(m))
        sl = []; rec = collect(fn, sleeps=sl)
        e = rec["models"]["ecmwf_ifs025"]; self.assertEqual((e["outcome"], e["response"], e["derived"]), ("no_response", None, None)); self.assertEqual(len(e["attempts"]), 4)
        self.assertEqual(sl, [10, 20, 30]); self.assertEqual(e["attempts"][0]["error_text"], "busy")
        self.assertEqual(rec["models"]["gfs_seamless"]["outcome"], "received"); self.assertIsNone(e["timestamps"]["request_start_utc"])

class Timestamps(unittest.TestCase):
    def test_6_request_and_response_times_per_model_and_attempt(self):
        calls = {}
        def fn(m, p):
            calls[m] = calls.get(m, 0) + 1
            return Resp("x", 500) if m == "gfs_seamless" and calls[m] < 3 else Resp(body(m))
        rec = collect(fn, clock=Clock())
        g = rec["models"]["gfs_seamless"]; a = g["attempts"]
        self.assertEqual([x["outcome"] for x in a], ["http_error", "http_error", "received"]); self.assertEqual(g["response"]["attempt"], 3)
        for x in a:
            s, e = RA.parse_utc(x["request_start_utc"]), RA.parse_utc(x["response_complete_utc"]); self.assertEqual(e - s, dt.timedelta(seconds=1))      # start read, then completion read after
        self.assertEqual(g["timestamps"]["request_start_utc"], a[2]["request_start_utc"]); self.assertEqual(g["timestamps"]["response_complete_utc"], a[2]["response_complete_utc"])
        self.assertLess(a[0]["response_complete_utc"], a[1]["request_start_utc"])
        starts = [r["timestamps"]["request_start_utc"] for r in rec["models"].values()]; self.assertEqual(len(set(starts)), 3); self.assertEqual(starts, sorted(starts))
        self.assertGreater(rec["archive_time_utc"], max(r["timestamps"]["response_complete_utc"] for r in rec["models"].values()))
        self.assertIn("BEFORE the record is serialised", rec["archive_time_meaning"]); self.assertIn("not show that the file was durably stored", rec["archive_time_meaning"])
        self.assertTrue(all(v.endswith("Z") for v in starts))
    def test_exception_attempt_recorded(self):
        import requests
        def fn(m, p):
            if m == "icon_seamless": raise requests.ConnectionError("down")
            return Resp(body(m))
        i = collect(fn)["models"]["icon_seamless"]
        self.assertEqual([x["outcome"] for x in i["attempts"]], ["exception"] * 4); self.assertEqual(i["attempts"][0]["error_type"], "ConnectionError"); self.assertIsNone(i["attempts"][0]["http_status"])
    def test_7_missing_or_malformed_metadata_leaves_unknown_empty(self):
        for latest in (None, {}, [], "junk", {"ncep_gfs025": "x"}, {"ncep_gfs025": {"run_init_utc": "not a time", "available_utc": 12}}, {"ncep_gfs025": {}}):
            ts = collect(lambda m, p: Resp(body(m)), latest=latest)["models"]["gfs_seamless"]["timestamps"]
            for k in ("reported_init_time", "reported_availability_time"): self.assertIsNone(ts[k]["utc"], (latest, k))
            self.assertIsNone(ts["confirmed_issue_time_utc"]); self.assertIsNone(ts["metadata_checked"]["utc"])
        rec = collect(lambda m, p: Resp(body(m)), latest={"ncep_gfs025": {"run_init_utc": "bad", "available_utc": 12}})
        self.assertTrue(rec["models"]["gfs_seamless"]["metadata_source"]["problems"]); self.assertEqual(rec["models"]["gfs_seamless"]["timestamps"]["reported_init_time"], {"utc": None, "original": "bad", "source": None, "kind": "reported"})   # the provider string is kept, no UTC invented
        json.dumps(rec)
    def test_reported_times_with_provenance_and_check_time_only_when_provable(self):
        latest = {"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"},
                  "dwd_icon": {"run_init_utc": "2026-11-30T12:00Z", "available_utc": "2026-11-30T15:00Z", "status": "OLDER-THAN-EXPECTED"}}
        rows = [{"checked_utc": "2026-12-06T08:30Z", "model": "ncep_gfs025", "run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"},
                {"checked_utc": "2026-12-06T08:30Z", "model": "dwd_icon", "run_init_utc": "2026-12-01T00:00Z", "available_utc": "x", "status": "newest"}]   # icon row does not equal latest.json
        rec = collect(lambda m, p: Resp(body(m)), latest=latest, rows=rows)
        g = rec["models"]["gfs_seamless"]["timestamps"]
        self.assertEqual(g["reported_init_time"], {"utc": "2026-12-06T00:00:00.000000Z", "original": "2026-12-06T00:00Z", "source": "model_runs/latest.json[ncep_gfs025].run_init_utc", "kind": "reported"})
        self.assertEqual(g["metadata_checked"]["matching_log_row_utc"], "2026-12-06T08:30:00.000000Z"); self.assertIsNone(g["metadata_checked"]["utc"])
        i = rec["models"]["icon_seamless"]; self.assertIsNone(i["timestamps"]["metadata_checked"]["matching_log_row_utc"]); self.assertIn("status_OLDER-THAN-EXPECTED", i["metadata_source"]["flags"])
        self.assertEqual(i["metadata_source"]["product_id"], "dwd_icon"); self.assertEqual(i["metadata_source"]["record"], latest["dwd_icon"])
        self.assertIsNone(rec["models"]["ecmwf_ifs025"]["timestamps"]["reported_init_time"]["utc"])        # no ecmwf record -> unknown
        self.assertEqual({m: r["product_id"] for m, r in rec["models"].items()}, {"gfs_seamless": "ncep_gfs025", "ecmwf_ifs025": "ecmwf_ifs025", "icon_seamless": "dwd_icon"})
    def test_8_unchanged_run_label_with_changed_values_is_not_a_confirmed_issue_time(self):
        latest = {"dwd_icon": {"run_init_utc": "2026-11-30T12:00Z", "available_utc": "2026-11-30T15:00Z", "status": "OLDER-THAN-EXPECTED"}}
        a = collect(lambda m, p: Resp(body(m, value=1.0)), latest=latest); b = collect(lambda m, p: Resp(body(m, value=9.0)), latest=latest, clock=Clock(T0 + dt.timedelta(hours=1)))
        ia, ib = a["models"]["icon_seamless"], b["models"]["icon_seamless"]
        self.assertNotEqual(ia["response"]["body"], ib["response"]["body"]); self.assertEqual(ia["timestamps"]["reported_init_time"], ib["timestamps"]["reported_init_time"])
        for r in (ia, ib): self.assertIsNone(r["timestamps"]["confirmed_issue_time_utc"]); self.assertIn("no confirmed issue time exists", r["timestamps"]["confirmed_issue_time_note"])
        self.assertEqual(ia["timestamps"]["reported_init_time"]["kind"], "reported")
    def test_availability_before_a_cutoff_is_not_a_lead_time(self):
        rec = collect(lambda m, p: Resp(body(m)), latest={"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"}})
        self.assertNotIn("lead", json.dumps(rec).lower().replace("confirmed forecast lead", ""))
    def test_9_valid_times_unambiguous_across_daylight_saving(self):
        # Victorian clocks go back 2027-04-04 03:00 AEDT -> 02:00 AEST. Requested in UTC the series is one continuous hour sequence.
        start = "2027-04-03T12:00"                                           # = 2027-04-03 23:00 AEDT
        rec = collect(lambda m, p: Resp(body(m, hours=24, start=start)))
        for r in rec["models"].values():
            u = r["derived"]["entries"][0]["valid_times_utc"]; t = [RA.parse_utc(x) for x in u]
            self.assertEqual(len(set(u)), 24); self.assertTrue(all(b - a == dt.timedelta(hours=1) for a, b in zip(t, t[1:])))
            self.assertEqual(r["derived"]["entries"][0]["valid_times_original"][0], "2027-04-03T12:00")           # provider string kept
        # the repeated local 02:00 would show as a duplicate in local strings, never in UTC; and local-time responses are not converted
        loc = collect(lambda m, p: Resp(body(m, tz="Australia/Melbourne", off=39600)))["models"]["gfs_seamless"]["derived"]["entries"][0]
        self.assertIsNone(loc["valid_times_utc"]); self.assertIn("without guessing", loc["valid_times_note"]); self.assertEqual(loc["valid_times_original"][0], "2026-12-06T00:00")
        self.assertEqual(RA.utc_str(dt.datetime(2027, 4, 3, 16, 0, tzinfo=dt.timezone(dt.timedelta(hours=11)))), "2027-04-03T05:00:00.000000Z")
        with self.assertRaises(ValueError): RA.utc_str(dt.datetime(2027, 4, 3))                                     # naive times are refused

class SchemaAndIsolation(unittest.TestCase):
    def test_11_schema_version_present_and_documented(self):
        rec = collect(lambda m, p: Resp(body(m))); self.assertEqual((rec["schema"], rec["schema_version"]), (RA.SCHEMA, 1))
        self.assertIn(RA.SCHEMA, RA.__doc__); self.assertIn("version 1", RA.__doc__)
        doc = (ROOT / "design" / "data_foundation.md").read_text(); self.assertIn("pgforecast.raw_model_archive", doc); self.assertIn("A5", doc)
        for k in ("archive_time_utc", "confirmed_issue_time_utc", "reported_init_time", "request_start_utc", "response_complete_utc", "valid_times_utc"): self.assertIn(k, doc)
        d = Path(tempfile.mkdtemp()); p = RA.write_record(d, rec)
        with gzip.open(p, "wt") as f: json.dump({"schema": "other", "schema_version": 1}, f)
        with self.assertRaises(ValueError): RA.read_record(p)
    def test_write_never_overwrites(self):
        rec = collect(lambda m, p: Resp(body(m))); d = Path(tempfile.mkdtemp()); self.assertIsNotNone(RA.write_record(d, rec)); self.assertIsNone(RA.write_record(d, rec)); self.assertEqual(len(list(d.iterdir())), 1)
    def test_12_outputs_cannot_enter_operational_folders(self):
        for name in RA.OPERATIONAL_DIRS:
            with self.assertRaises(ValueError, msg=name): RA.safe_out_dir(ROOT / name, ROOT, env={})
            with self.assertRaises(ValueError, msg=name): RA.safe_out_dir(ROOT / "x" / name / "y", ROOT, env={})
        with self.assertRaises(ValueError): RA.safe_out_dir(ROOT / "data" / "local_out" / "forecast_archive", ROOT, env={})
        with self.assertRaises(ValueError): RA.safe_out_dir(ROOT, ROOT, env={"GITHUB_ACTIONS": "true"})
        ok = RA.safe_out_dir(ROOT / "data" / "local_out", ROOT, env={}); self.assertEqual(ok, (ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").resolve())
    def run_script(self, out, **kw):
        sys.path.insert(0, str(ROOT / "scripts")); mod = importlib.reload(importlib.import_module("collect_forecasts_stage1"))
        with mock.patch.dict(os.environ, {"PGFORECAST_OUT": str(out)}): return mod.main("bright", sleep=lambda s: None, clock=Clock(), **kw)
    def test_script_writes_only_under_stage1_and_reads_run_metadata(self):
        out = Path(tempfile.mkdtemp()); (out / "model_runs").mkdir()
        (out / "model_runs" / "latest.json").write_text(json.dumps({"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"}}))
        before = (out / "model_runs" / "latest.json").read_bytes()
        from tests.test_stage3 import responder
        rc = self.run_script(out, get=responder(None))
        # ADJUSTED 2026-12-07 for the approved Stage 3 storage format (decisions 1-3): the script now writes schema version 3 under <out>/stage3/ (was <out>/stage1/raw_archive_v1/).
        # Same protections: only its own folder plus the untouched model_runs; exactly one archive; reported metadata read from model_runs; and now also checksum-verified.
        # ADJUSTED AGAIN 2026-12-07 (Stage 3 verification finding C): exit 0 now also requires usable weather (unchanged Stage 2 classes), and the old 3-hour stub body is
        # correctly classed failed (exit 1). The INPUT was changed to complete simulated weather (the Stage 3 fixture); the assertion rc == 0 is unchanged.
        from pgforecast import archivestore as AS
        self.assertEqual(rc, 0); self.assertEqual(sorted(p.name for p in out.iterdir()), ["model_runs", "stage3"]); self.assertEqual((out / "model_runs" / "latest.json").read_bytes(), before)
        arch, other = AS.list_published(out / "stage3" / "raw_archive_v3"); self.assertEqual(len(arch), 1); self.assertEqual(len(other), 0)
        self.assertEqual(sorted(p.name for p in (out / "stage3" / "raw_archive_v3").iterdir()), sorted([arch[0].name, arch[0].name + ".sha256"]))
        self.assertEqual(list((out / "stage3" / "work").iterdir()), [])                                                      # journal removed after verified publication
        self.assertEqual(AS.read_verified(arch[0])["models"]["gfs_seamless"]["timestamps"]["reported_init_time"]["utc"], "2026-12-06T00:00:00.000000Z")
    def test_script_makes_no_live_request_without_flag_and_refuses_ops_dirs(self):
        out = Path(tempfile.mkdtemp())
        with mock.patch("requests.get", side_effect=AssertionError("live request")): self.assertEqual(self.run_script(out), 2)
        self.assertEqual(list(out.iterdir()), [])
        with self.assertRaises(ValueError): self.run_script(ROOT / "forecast_archive", get=getter(lambda m, p: Resp(body(m))))
    def test_13_operational_modules_untouched(self):
        import subprocess
        r = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", "src/pgforecast/rawfetch.py", "scripts/collect_forecasts.py", "scripts/wait_for_models.py", "scripts/daily_forecast.py",
                            "src/pgforecast/receta.py", "sites/bright.yaml", ".github/workflows/daily.yml", "tests/test_rawfetch.py"],      # Stage 4 (2026-12-07, approved Decision 1): sourcetables.py and tests/test_sourcetables.py are changed on purpose and left out of this list; tests/test_stage4.py covers them
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "")
        src = (ROOT / "src" / "pgforecast" / "rawarchive.py").read_text()
        for needle in ("forecast_archive\"", "sourcetables", "git "): self.assertNotIn(f"import {needle}", src)

class MetadataEdgeCases(unittest.TestCase):
    """M4 Batch C (TODO 39): stale metadata flagged (label only), exception text kept, END_NOTE records the observed behaviour."""
    LATEST = {"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T06:33Z", "status": "newest"},
              "dwd_icon": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T03:20Z", "status": "newest"}}
    def rows(self, checked):
        return [{"checked_utc": checked, "model": m, "run_init_utc": r["run_init_utc"], "available_utc": r["available_utc"], "status": "newest"} for m, r in self.LATEST.items()]
    def flags(self, rec, m): return rec["models"][m]["metadata_source"]["flags"]

    def test_fresh_metadata_not_flagged(self):
        rec = collect(lambda m, p: Resp(body(m)), latest=self.LATEST, rows=self.rows("2026-12-06T08:30Z"))      # 16 min before the collection
        for m in ("gfs_seamless", "icon_seamless"): self.assertFalse({"metadata_stale", "metadata_age_unknown"} & set(self.flags(rec, m)), m)
        self.assertNotIn("metadata_stale", self.flags(rec, "ecmwf_ifs025")); self.assertNotIn("metadata_age_unknown", self.flags(rec, "ecmwf_ifs025"))   # no record: nothing to age

    def test_stale_metadata_flagged_at_the_boundary(self):
        ok = (T0 + dt.timedelta(minutes=1) - dt.timedelta(hours=receta.METADATA_STALE_H)).strftime("%Y-%m-%dT%H:%MZ")      # 5 h 59 min before the first clock reading: not stale
        old = (T0 - dt.timedelta(hours=receta.METADATA_STALE_H, minutes=1)).strftime("%Y-%m-%dT%H:%MZ")
        f = self.flags(collect(lambda m, p: Resp(body(m)), latest=self.LATEST, rows=self.rows(ok)), "gfs_seamless"); self.assertFalse({"metadata_stale", "metadata_age_unknown"} & set(f), f)
        rec = collect(lambda m, p: Resp(body(m)), latest=self.LATEST, rows=self.rows(old))
        for m in ("gfs_seamless", "icon_seamless"): self.assertIn("metadata_stale", self.flags(rec, m))
        g = rec["models"]["gfs_seamless"]; self.assertEqual(g["timestamps"]["reported_init_time"]["utc"], "2026-12-06T00:00:00.000000Z")   # label kept; stale is a label, nothing dropped
        self.assertEqual(g["outcome"], "received")

    def test_record_without_a_matching_log_row_has_unknown_age(self):
        rec = collect(lambda m, p: Resp(body(m)), latest=self.LATEST, rows=())
        for m in ("gfs_seamless", "icon_seamless"): self.assertIn("metadata_age_unknown", self.flags(rec, m)); self.assertNotIn("metadata_stale", self.flags(rec, m))

    def test_reported_run_times_without_now_is_unchanged(self):
        _, src = RA.reported_run_times("gfs_seamless", self.LATEST, [])
        self.assertNotIn("metadata_age_unknown", src["flags"]); self.assertNotIn("metadata_stale", src["flags"])          # old callers: no age check

    def test_exception_text_is_kept_and_bounded(self):
        import requests
        def fn(m, p):
            if m == "icon_seamless": raise requests.ConnectionError("down " + "x" * 300)
            if m == "gfs_seamless": raise requests.Timeout()
            return Resp(body(m))
        rec = collect(fn); a = rec["models"]["icon_seamless"]["attempts"][0]
        self.assertEqual(a["error_type"], "ConnectionError"); self.assertEqual(a["error_text"], ("down " + "x" * 300)[:RA.MAX_ERROR_TEXT]); self.assertEqual(len(a["error_text"]), 100)
        self.assertIsNone(rec["models"]["gfs_seamless"]["attempts"][0]["error_text"])                                   # empty message: null, not ""

    def test_end_note_wording_is_kept_for_record_compatibility(self):
        # the observation (inclusive end_hour, GMT label) is documented outside the record; the stored note must equal the 2026-12-06 live archive's (test_stage3 C18)
        self.assertTrue(RA.END_NOTE.endswith("Unverified until a live response is examined."))


if __name__ == "__main__": unittest.main()
