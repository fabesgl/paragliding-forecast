"""TODO 40 (local systemd deployment of the collection system): the source-table builder reading the observation store (history + new collection), scripts/post_collection.py,
scripts/install_collector.py and the unit templates in deploy/systemd/. Simulated responses and temporary folders only: no provider is contacted, no real unit is installed, systemd is faked.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_collector_deploy -v"""
import csv, importlib.util, os, re, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
from pgforecast import obsstore as O, sourcetables as ST
from tests import test_obsstore as TO


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


PC, IC = load("post_collection"), load("install_collector")


def tmpdir(test):
    d = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None, prefix="deploy_")); test.addCleanup(lambda: (subprocess.run(["chmod", "-R", "u+w", str(d)]), shutil.rmtree(d, True))); return d


# ------------------------------------------------------------------ the builder reads history AND the new collection
class BuilderReadsStore(unittest.TestCase):
    def setUp(self):
        self.dir = tmpdir(self); (self.dir / "observations").mkdir(); (self.dir / "data").mkdir()
        hist = ["obs_time_utc,local_time,air_temp,apparent_t,dewpt,rel_hum,wind_dir,wind_spd_kmh,gust_kmh,press_qnh,press_msl,rain_trace,cloud,vis_km",
                "2026-12-12T03:00:00Z,x,11.0,,,,N,9,,,,,,", "2026-12-12T03:30:00Z,x,11.5,,,,N,9,,,,,,"]
        (self.dir / "observations" / "94884.csv").write_text("\n".join(hist) + "\n")
        (self.dir / "observations" / "ffwx_1234.csv").write_text("\n".join(["obs_time_utc,local_time,air_temp,apparent_t,dewpt,rel_hum,wind_dir,wind_spd_kmh,gust_kmh,press_qnh,press_msl,rain_trace,cloud,vis_km",
                                                                             "2026-12-11T00:00:00Z,x,5.0,,,,N,9,,,,,,"]) + "\n")
        self.out = self.dir / "data" / "local_out"; self.st = O.Store(self.out / "obs_integrity", clock=TO.Clock(TO.NOW))

    def build(self): return ST.build(self.dir, only=["obs_bom"], log=lambda s: None)

    def rows(self, sid):
        c = sqlite3.connect(self.dir / "data" / ST.DB_NAME)
        try: return c.execute("SELECT valid_time_utc, air_temp, retrieved_at_utc FROM src_obs_bom WHERE station_id=? ORDER BY 1", (sid,)).fetchall()
        finally: c.close()

    def test_history_alone_without_a_store(self):
        self.assertEqual(self.build(), {"obs_bom": []}); self.assertEqual(self.rows("94884"), [("2026-12-12T03:00:00Z", 11.0, None), ("2026-12-12T03:30:00Z", 11.5, None)])
        self.assertFalse((self.out / "obs_integrity").exists() and any((self.out / "obs_integrity" / "tables").iterdir()))

    def test_history_kept_and_new_rows_added_with_receipt(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=4, temp=20.0))), log=lambda s: None)
        self.assertEqual(self.build(), {"obs_bom": []}); r = self.rows("94884")
        self.assertIn(("2026-12-12T03:00:00Z", 11.0, None), r); self.assertIn(("2026-12-12T03:30:00Z", 11.5, None), r)       # history unchanged, no receipt
        new = [x for x in r if x[0] > "2026-12-12T03:30:00Z"]; self.assertEqual(len(new), 4 - sum(1 for x in new if x[0] <= "2026-12-12T03:30:00Z"))
        self.assertTrue(new and all(x[2] and x[2].endswith("Z") and x[2] > "2026-12-12T05:59" for x in new), new)                  # receipt = Altura's response completion time

    def test_bom_correction_replaces_but_mystic_history_is_append_only(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW.replace(hour=3, minute=30), n=2, temp=30.0))), log=lambda s: None)
        self.st.collect("ffwx", "ffwx_1234", TO.server(TO.Resp(200, TO.ffwx_csv("2026-12-12T17:00:00", wind=10.0, temp=33.0), "text/csv")), log=lambda s: None, contact="c@example.invalid")
        self.assertEqual(self.build(), {"obs_bom": []})
        self.assertNotEqual(self.rows("94884")[0][1], 11.0)                                                      # BOM: the newest response's value wins (collect_bom.py semantics)
        self.assertEqual(self.rows("ffwx_1234")[0], ("2026-12-11T00:00:00Z", 5.0, None))                         # the saved Mystic row is untouched
        self.assertGreater(len(self.rows("ffwx_1234")), 1)                                                       # and the newly collected ones are added

    def test_changed_store_makes_the_tables_stale_until_rebuilt(self):
        self.build(); ST.forget_freshness(); ST.require_fresh("src_obs_bom", root=self.dir)
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=2))), log=lambda s: None); ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_bom", root=self.dir)
        self.build(); ST.forget_freshness(); ST.require_fresh("src_obs_bom", root=self.dir)

    def test_an_inconsistent_store_is_never_read(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=2))), log=lambda s: None)
        t = self.st.table_path("94884"); t.write_text(t.read_text() + "2026-12-12T09:00:00Z,x,99.0,,,,N,9,,,,,,\n")      # changed outside the store
        res = self.build(); self.assertEqual(len(res["obs_bom"]), 1); self.assertIn("observation store", res["obs_bom"][0])
        ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_bom", root=self.dir)


# ------------------------------------------------------------------ observation exit codes: incomplete delivery fails, known sparse coverage does not
class ObservationExitCodes(unittest.TestCase):
    def feed(self, sparse_one=(), gap=()):
        """get(): a healthy half-hourly feed for every station, except one reading for `sparse_one` stations and a 3.5-hour hole for `gap` stations."""
        import datetime as dt, json
        end = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
        def get(url, params=None, headers=None, timeout=None):
            sid = url.rsplit(".", 2)[-2]; body = TO.bom_json(sid, end, n=1 if sid in sparse_one else 12)
            if sid in gap:
                j = json.loads(body); j["observations"]["data"] = [r for k, r in enumerate(j["observations"]["data"]) if k not in (3, 4, 5, 6, 7, 8)]; body = json.dumps(j).encode()
            return TO.Resp(200, body)
        return get

    def run_cli(self, get, history=None):
        d = tmpdir(self); root = d / "root"; (root / "observations").mkdir(parents=True)
        if history: (root / "observations" / "94884.csv").write_text(history)
        spec = importlib.util.spec_from_file_location("coi", ROOT / "scripts" / "collect_observations_integrity.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"ALTURA_DATA_ROOT": str(root)}):
            rc = m.main(["bright", "--live", "--source", "bom", "--out", str(d / "store")], get=get)
        return rc, out.getvalue()

    DAILY = "obs_time_utc,local_time,air_temp\n" + "".join(f"2026-12-{day:02d}T00:00:00Z,x,10\n" for day in range(1, 8))

    def test_healthy_feeds_exit_zero(self):
        rc, out = self.run_cli(self.feed()); self.assertEqual(rc, 0, out); self.assertNotIn("INCOMPLETE", out)

    def test_benalla_known_sparse_coverage_is_not_a_failure(self):
        rc, out = self.run_cli(self.feed(sparse_one=("94884",)), history=self.DAILY)
        self.assertEqual(rc, 0, out); self.assertIn("94884: coverage_unknown", out); self.assertIn("coverage unknown is expected", out); self.assertNotIn("INCOMPLETE", out)

    def test_a_single_reading_from_a_station_that_is_not_known_sparse_is_incomplete(self):
        rc, out = self.run_cli(self.feed(sparse_one=("94903",)), history=self.DAILY)         # the sparse history belongs to 94884 only
        self.assertEqual(rc, 3, out); self.assertIn("OBSERVATIONS INCOMPLETE bom 94903", out); self.assertNotIn("INCOMPLETE bom 94884", out)
        rc, out = self.run_cli(self.feed(sparse_one=("94884",)))                              # Benalla with no saved history: the expectation cannot be shown
        self.assertEqual(rc, 3, out); self.assertIn("OBSERVATIONS INCOMPLETE bom 94884", out)

    def test_a_gap_in_a_normal_feed_is_incomplete_with_its_reason(self):
        rc, out = self.run_cli(self.feed(gap=("94906",)), history=self.DAILY)
        self.assertEqual(rc, 3, out); self.assertIn("OBSERVATIONS INCOMPLETE bom 94906: partial", out); self.assertIn("gap of", out)

    def test_a_failed_station_still_wins_and_one_station_never_hides_another(self):
        good = self.feed(gap=("94906",))
        def get(url, **kw):
            if "94903" in url: raise ConnectionError("down")
            return good(url, **kw)
        rc, out = self.run_cli(get, history=self.DAILY); self.assertEqual(rc, 1, out); self.assertIn("94903: failed", out); self.assertIn("INCOMPLETE bom 94906", out)

    def test_the_sparse_rule_is_the_existing_one(self):
        import datetime as dt
        day = lambda n: dt.datetime(2026, 12, n)
        self.assertTrue(O.is_sparse_history([day(1), day(2), day(3)])); self.assertFalse(O.is_sparse_history([day(1)]))
        self.assertFalse(O.is_sparse_history([day(1) + dt.timedelta(minutes=30 * k) for k in range(20)]))


# ------------------------------------------------------------------ parallel GitHub and local collections count once
class ParallelCollections(unittest.TestCase):
    """A made-up archive table and made-up Collections: the same provider data captured by GitHub (no confirmed receipt) and by the local collector (confirmed receipt)."""
    HOURS = 30
    T0 = "2026-12-14T00:07:00.000000Z"

    def setUp(self):
        from pgforecast import archivesrc as AR, release as RL
        self.AR, self.RL = AR, RL; self.root = tmpdir(self); (self.root / "data").mkdir(); self.con = sqlite3.connect(self.root / "data" / ST.DB_NAME); self.addCleanup(self.con.close)
        self.con.execute("CREATE TABLE src_forecast_archive (" + ", ".join(f"{c} TEXT" for c in AR.COLS) + ", temperature_2m REAL, wind_speed_10m REAL, cape REAL)")
        self.sources = []

    def add(self, sid, start, receipt, hours=HOURS, temp=20.0, cape=None, active=True, model="gfs_seamless", kind="v3"):
        import datetime as dt
        base = dt.datetime(2026, 12, 14, 1, tzinfo=dt.UTC)
        for point in ("mystic_launch", "bright_valley"):
            for h in range(hours):
                t = (base + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"); row = dict.fromkeys(self.AR.COLS)
                row.update(source_id=sid, archive_file=sid, schema_version=3, point_key=point, model=model, valid_time_utc=t, request_start_utc=start, response_complete_utc=receipt, flags="")
                self.con.execute(f"INSERT INTO src_forecast_archive ({','.join(row)}, temperature_2m, wind_speed_10m, cape) VALUES ({','.join('?' * (len(row) + 3))})",
                                 (*row.values(), temp + h * 0.1, 10.0 + h, cape))
        self.con.commit()
        if not any(x["source_id"] == sid for x in self.sources): self.sources.append({"source_id": sid, "active": active})

    def read(self, **kw):
        with mock.patch.object(ST, "archive_sources", lambda root=None: self.sources): return ST.forecast_archive(["temperature_2m"], root=self.root, **kw)

    def scenario(self):
        self.add("v3:V", "2026-12-14T00:12:00.000000Z", "2026-12-14T00:12:03.000000Z")                      # the local collection
        self.add("hist:H", self.T0, None, cape=5.0)                                                         # GitHub's copy 5 min earlier: same data, plus a variable the model does not return (null elsewhere)
        self.add("hist:far", "2026-12-14T04:30:00.000000Z", None)                                           # same data but 4 h away: another collection
        self.add("hist:diff", "2026-12-14T00:08:00.000000Z", None, temp=20.5)                               # 5 min away but different values: another forecast
        self.add("hist:short", "2026-12-14T00:09:00.000000Z", None, hours=10)                               # identical but only 10 shared hours: not enough evidence
        self.add("v3:W", "2026-12-14T00:10:00.000000Z", "2026-12-14T00:10:03.000000Z")                      # a second CONFIRMED collection, identical: never merged

    AFTER_ALL = "2026-12-14T01:00:00Z"                                                                     # a cut-off after every receipt of the scenario

    def test_exclude_reader_counts_a_parallel_capture_once_and_keeps_everything_else(self):
        self.scenario(); n = self.con.execute("SELECT COUNT(*) FROM src_forecast_archive").fetchone()[0]
        got = self.read(parallel="exclude", cutoff=self.AFTER_ALL); self.assertEqual(sorted(got["source_id"].unique()), ["hist:diff", "hist:far", "hist:short", "v3:V", "v3:W"])
        self.assertTrue(got["parallel_twin_of"].isna().all()); self.assertEqual(self.con.execute("SELECT COUNT(*) FROM src_forecast_archive").fetchone()[0], n, "nothing is deleted")

    def test_without_a_cutoff_both_copies_are_kept_and_exclusion_is_refused(self):
        """D1 (2026-12-15): no cut-off = which copy is the duplicate is ambiguous. The default keeps both copies; an exclusion without a cut-off is refused, never applied silently."""
        self.scenario(); self.assertIn("hist:H", set(self.read()["source_id"]))
        with self.assertRaises(ValueError): self.read(parallel="exclude")
        with self.assertRaises(ValueError): self.read(parallel="exclude", cutoff=__import__("datetime").datetime(2026, 12, 14, 1))      # a cut-off without a zone

    def test_a_confirmed_copy_received_after_the_cutoff_excludes_nothing(self):
        """D1: only confirmed copies received by the cut-off can make a twin (W at 00:10:03, V at 00:12:03). Before both: H stays; between: H is W's twin; after: H is W's twin (the closer)."""
        self.scenario()
        for cut, twin in (("2026-12-14T00:10:00Z", None), ("2026-12-14T00:11:00Z", "v3:W"), ("2026-12-14T00:12:03Z", "v3:W"), (self.AFTER_ALL, "v3:W")):
            got = self.read(parallel="exclude", cutoff=cut); self.assertEqual("hist:H" in set(got["source_id"]), twin is None, cut)
            marked = self.read(parallel="all", cutoff=cut); self.assertEqual(set(marked[marked["source_id"] == "hist:H"]["parallel_twin_of"]), {twin}, cut)
        # W blocked: V is the only confirmed copy, received 00:12:03
        self.sources =[s if s["source_id"] != "v3:W" else dict(s, active=False) for s in self.sources]
        self.assertIn("hist:H", set(self.read(parallel="exclude", cutoff="2026-12-14T00:12:02Z")["source_id"]))
        self.assertNotIn("hist:H", set(self.read(parallel="exclude", cutoff="2026-12-14T00:12:03Z")["source_id"]))

    def test_all_mode_returns_both_datasets_with_the_twin_marked(self):
        self.scenario(); got = self.read(parallel="all"); h = got[got["source_id"] == "hist:H"]
        self.assertEqual(len(h), 60); self.assertEqual(set(h["parallel_twin_of"]), {"v3:W"})                  # the closest confirmed twin in time (W, 3 min away); self.assertEqual(h["response_complete_utc"].isna().all(), True)       # provenance kept: still no confirmed receipt
        self.assertTrue(got[got["source_id"] != "hist:H"]["parallel_twin_of"].isna().all())
        with self.assertRaises(ValueError): self.read(parallel="first")

    def test_a_blocked_confirmed_source_cannot_supersede_anything(self):
        self.add("v3:V", "2026-12-14T00:12:00.000000Z", "2026-12-14T00:12:03.000000Z", active=False); self.add("hist:H", self.T0, None)
        self.assertEqual(list(self.read(parallel="exclude", cutoff=self.AFTER_ALL)["source_id"].unique()), ["hist:H"])

    def test_models_are_judged_separately(self):
        self.add("v3:V", "2026-12-14T00:12:00.000000Z", "2026-12-14T00:12:03.000000Z", model="gfs_seamless"); self.add("v3:V", "2026-12-14T00:12:01.000000Z", "2026-12-14T00:12:05.000000Z", model="dwd_icon", temp=9.0)
        self.add("hist:H", self.T0, None, model="gfs_seamless"); self.add("hist:H", self.T0, None, model="dwd_icon", temp=20.0)       # ICON differs: only GFS is a twin
        got = self.read(parallel="all").groupby(["source_id", "model"])["parallel_twin_of"].first()
        self.assertEqual(got[("hist:H", "gfs_seamless")], "v3:V"); self.assertTrue(got[("hist:H", "dwd_icon")] is None or got[("hist:H", "dwd_icon")] != got[("hist:H", "dwd_icon")])

    def collection(self, sid, start, receipt, temp=20.0, hours=HOURS, extra_null=False):
        import datetime as dt
        base = dt.datetime(2026, 12, 14, 1, tzinfo=dt.UTC); hrs = [base + dt.timedelta(hours=h) for h in range(hours)]; u = lambda x: dt.datetime.fromisoformat(x.replace("Z", "+00:00")) if x else None
        vals = {p: {"temperature_2m": {t: temp + i * 0.1 for i, t in enumerate(hrs)}, "wind_speed_10m": {t: 10.0 + i for i, t in enumerate(hrs)}, **({"cape": {t: None for t in hrs}} if extra_null else {})} for p in ("mystic_launch", "bright_valley")}
        return self.RL.Collection(sid, "gfs_seamless", u(start), vals, u(receipt), None, "test")

    def test_release_selection_and_the_table_reader_apply_the_same_rule(self):
        V = self.collection("V", "2026-12-14T00:12:00Z", "2026-12-14T00:12:03Z"); W = self.collection("W", "2026-12-14T00:10:00Z", "2026-12-14T00:10:03Z")
        cases = {"H": (self.collection("H", self.T0, None, extra_null=True), True), "far": (self.collection("far", "2026-12-14T04:30:00Z", None), False),
                 "diff": (self.collection("diff", "2026-12-14T00:08:00Z", None, temp=20.5), False), "short": (self.collection("short", "2026-12-14T00:09:00Z", None, hours=10), False)}
        for name, (c, twin) in cases.items(): self.assertEqual(self.RL.parallel_twin(c, V), twin, name)
        self.assertFalse(self.RL.parallel_twin(W, V), "two confirmed collections are never merged")
        cut = self.RL.parse_utc(self.AFTER_ALL); pool = [V, W, *[c for c, _ in cases.values()]]
        kept, dropped = self.RL.supersede_parallel(pool, cut); self.assertEqual(dropped, {"H": "W"}); self.assertEqual(sorted(c.source_id for c in kept), ["V", "W", "diff", "far", "short"])
        self.assertEqual(self.RL.supersede_parallel(pool, self.RL.parse_utc("2026-12-14T00:11:00Z"))[1], {"H": "W"})          # V not yet received: W is the twin
        self.assertEqual(self.RL.supersede_parallel(pool, self.RL.parse_utc("2026-12-14T00:10:00Z"))[1], {}, "no confirmed copy received yet: nothing excluded")
        with self.assertRaises(ValueError): self.RL.supersede_parallel(pool, None)                                          # no cut-off: refused, not guessed
        self.scenario(); tw = self.read(parallel="all"); self.assertEqual(set(tw[tw["parallel_twin_of"].notna()]["source_id"]), {"hist:H"})
        tw = self.read(parallel="all", cutoff="2026-12-14T00:10:00Z"); self.assertTrue(tw["parallel_twin_of"].isna().all(), "same rule, same cut-off, both readers")

    def test_selection_counts_the_pair_once_and_reports_it(self):
        from pgforecast import receta
        site = receta.site("bright"); RL = self.RL; day = "2026-12-14"
        def full(sid, start, receipt):
            import datetime as dt
            hrs = [dt.datetime(2026, 12, 13, 13, tzinfo=dt.UTC) + dt.timedelta(hours=h) for h in range(96)]
            vals = {p: {v: {t: 5.0 for t in hrs} for v in RL.required_variables("gfs_seamless")} for p in RL.REQUIRED_POINTS}; u = lambda x: dt.datetime.fromisoformat(x.replace("Z", "+00:00")) if x else None
            return RL.Collection(sid, "gfs_seamless", u(start), vals, u(receipt), u("2026-12-13T08:30:00Z") if not receipt else None, "t")
        local, github = full("local", "2026-12-13T08:12:00Z", "2026-12-13T08:12:03Z"), full("github", "2026-12-13T08:07:00Z", None)
        got, est, rej = RL.select([github, local], site, day, RL.headline_cutoff(site, __import__("datetime").date(2026, 12, 14)), strict=False)
        self.assertEqual((got.source_id, est, rej.get("parallel_duplicate")), ("local", False, 1))
        got, est, _ = RL.select([github], site, day, RL.headline_cutoff(site, __import__("datetime").date(2026, 12, 14)), strict=False)
        self.assertEqual((got.source_id, est), ("github", True), "alone, the GitHub file is selected exactly as before")

    def test_a_later_arrival_never_changes_an_earlier_selection(self):
        """D1 (2026-12-15), the shape of the real case of 2026-12-06 (target day 2026-12-07, cut-off 10:00Z = 21:00 local): GitHub files requested 06:55Z and 08:45Z (bounded
        receipts), and a confirmed local collection of 10:50Z identical to the 08:45Z file. Before the correction the 10:50Z copy pushed out the 08:45Z file and the selection
        fell back to 06:55Z. At every cut-off, the selection from everything stored must equal the selection from only what had been received."""
        import datetime as dt
        from pgforecast import receta
        site = receta.site("bright"); RL = self.RL; D = dt.date(2026, 12, 7); u = lambda x: dt.datetime.fromisoformat(x.replace("Z", "+00:00")) if x else None
        hrs = [dt.datetime(2026, 12, 6, 6, tzinfo=dt.UTC) + dt.timedelta(hours=h) for h in range(48)]
        def full(sid, start, receipt=None, bound=None, temp=5.0):
            vals = {p: {v: {t: temp for t in hrs} for v in RL.required_variables("gfs_seamless")} for p in RL.REQUIRED_POINTS}
            return RL.Collection(sid, "gfs_seamless", u(start), vals, u(receipt), u(bound), "t")
        old = full("hist:0655", "2026-12-06T06:55:00Z", bound="2026-12-06T06:55:44Z", temp=4.0)
        mid = full("hist:0845", "2026-12-06T08:45:00Z", bound="2026-12-06T08:45:53Z")
        late = full("v1:1050", "2026-12-06T10:50:19Z", receipt="2026-12-06T10:50:25Z")
        unknown = full("hist:0900", "2026-12-06T09:00:00Z")                                                    # receipt unknown (no validated bound), same data as `late`
        cut = RL.headline_cutoff(site, D); self.assertEqual(cut, u("2026-12-06T10:00:00Z"))
        got, est, rej = RL.select([old, mid, late], site, D, cut, strict=False)
        self.assertEqual((got.source_id, est), ("hist:0845", True), "the copy in hand at the cut-off is used, not an older one")
        self.assertEqual(rej, {"received_after_cutoff": 1}, "the later copy is rejected as late, never counted as superseding the earlier one")
        pool = [old, mid, late, unknown]
        for k in range(0, 13 * 4):                                                                              # every quarter hour from 21:00Z on D-2 to the headline cut-off
            c = u("2026-12-05T21:00:00Z") + dt.timedelta(minutes=15 * k)
            for strict in (True, False):
                a = RL.select(pool, site, D, c, strict=strict)[0]; b = RL.select(RL.received(pool, c, strict), site, D, c, strict=strict)[0]
                self.assertEqual(a and a.source_id, b and b.source_id, (c, strict))
        got, _, rej = RL.select([unknown, late], site, D, cut, strict=False)
        self.assertIsNone(got); self.assertEqual(rej, {"receipt_unknown_at_cutoff": 1, "received_after_cutoff": 1}, "unknown receipt stays unknown; the later twin does not hide it")
        # valid behaviour kept: when the confirmed copy WAS received by the cut-off it replaces its GitHub twin (non-headline cut-off, same-day use)
        early = full("v1:0850", "2026-12-06T08:50:00Z", receipt="2026-12-06T08:50:04Z")
        got, est, rej = RL.select([old, mid, early], site, D, u("2026-12-06T09:30:00Z"), strict=False)
        self.assertEqual((got.source_id, est, rej), ("v1:0850", False, {"parallel_duplicate": 1}))


# ------------------------------------------------------------------ post_collection.py
class PostCollection(unittest.TestCase):
    def runner(self, codes):
        calls = []
        def run(cmd, env=None, **kw):
            calls.append((Path(cmd[1]).name, cmd[2:], dict(env or {}))); return mock.Mock(returncode=codes.get(Path(cmd[1]).name, 0))
        run.calls = calls; return run

    def test_order_and_arguments(self):
        d = tmpdir(self); run = self.runner({}); self.assertEqual(PC.main(["--root", str(d)], run=run, env={}), 0)
        self.assertEqual([c[0] for c in run.calls], ["assess_stage2.py", "build_source_tables.py"]); self.assertEqual(run.calls[1][1], ["--root", str(d.resolve())])
        self.assertTrue(all(c[2]["PGFORECAST_OUT"] == str(d.resolve() / "data" / "local_out") for c in run.calls))

    def test_exit_codes_and_both_steps_always_run(self):
        d = tmpdir(self)
        for codes, want in (({"assess_stage2.py": 2}, 2), ({"assess_stage2.py": 1}, 0), ({"build_source_tables.py": 1}, 1), ({"assess_stage2.py": 2, "build_source_tables.py": 1}, 1)):
            run = self.runner(codes); self.assertEqual(PC.main(["--root", str(d)], run=run, env={}), want, codes); self.assertEqual(len(run.calls), 2, codes)

    def test_no_root_or_a_different_out_folder_does_nothing(self):
        d = tmpdir(self); run = self.runner({})
        self.assertEqual(PC.main([], run=run, env={}), 4)
        self.assertEqual(PC.main(["--root", str(d)], run=run, env={"PGFORECAST_OUT": str(d / "elsewhere")}), 2); self.assertEqual(run.calls, [])
        self.assertEqual(PC.main([], run=run, env={"ALTURA_DATA_ROOT": str(d), "PGFORECAST_OUT": str(d / "data" / "local_out")}), 0)


# ------------------------------------------------------------------ install_collector.py
def make_repo(test):
    """A small git repository with the real unit templates and requirements, two commits."""
    r = tmpdir(test) / "repo"; r.mkdir()
    for sub in ("src", "scripts", "sites", "deploy/systemd"): (r / sub).mkdir(parents=True)
    for f in (ROOT / "deploy" / "systemd").iterdir(): shutil.copy(f, r / "deploy" / "systemd" / f.name)
    shutil.copy(ROOT / "deploy" / "requirements-collector.txt", r / "deploy"); (r / "requirements.txt").write_text("requests\n")
    (r / "scripts" / "x.py").write_text("print(1)\n"); (r / "src" / "m.py").write_text("A = 1\n"); (r / "sites" / "s.yaml").write_text("a: 1\n"); (r / "data").mkdir(); (r / "data" / "big.sqlite").write_text("not code")
    g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True, capture_output=True)
    g("init", "-q", "-b", "main"); g("add", "-f", "."); g("commit", "-qm", "one"); (r / "src" / "m.py").write_text("A = 2\n"); g("commit", "-qam", "two")
    return r, g


class FakeSystem:
    """Stands in for systemctl, venv and pip; everything else (git, tar) runs for real."""
    def __init__(self, pins): self.calls = []; self.pins = pins
    def __call__(self, cmd, **kw):
        if cmd[0] == "systemctl": self.calls.append(cmd[2:]); return mock.Mock(returncode=0, stdout="disabled\n", stderr="")
        if "venv" in cmd[:3] and cmd[1] == "-m": v = Path(cmd[3]); (v / "bin").mkdir(parents=True); (v / "bin" / "python").write_text(""); (v / "bin" / "pip").write_text(""); return mock.Mock(returncode=0, stdout="", stderr="")
        if cmd[0].endswith("/pip"):
            if cmd[1] == "freeze": return mock.Mock(returncode=0, stdout="\n".join(self.pins) + "\n", stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")
        return subprocess.run(cmd, **kw)


def pins():
    return [l for l in (ROOT / "deploy" / "requirements-collector.txt").read_text().splitlines() if "==" in l and not l.startswith("#")]


class Installer(unittest.TestCase):
    def setUp(self):
        self.repo, self.git = make_repo(self); self.data = tmpdir(self); self.udir = tmpdir(self) / "units"; self.sys = FakeSystem(pins()); self.log = []
        self.head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def install(self, commit=None, **kw):
        return IC.install(commit or self.head, data_root=self.data, repo=self.repo, udir=self.udir, run=self.sys, log=self.log.append, **kw)

    def status(self): return IC.status(data_root=self.data, repo=self.repo, udir=self.udir, run=self.sys, log=self.log.append)

    def test_release_holds_only_the_commits_code_and_is_read_only(self):
        rel = self.install(); self.assertEqual(rel.name, self.head[:12])
        self.assertEqual((rel / "src" / "m.py").read_text(), "A = 2\n"); self.assertFalse((rel / "data").exists())
        self.assertIn(f"commit {self.head}", (rel / "RELEASE").read_text()); self.assertFalse(os.access(rel / "src" / "m.py", os.W_OK))
        self.assertEqual(IC.verify_release(rel, self.repo, self.head), []); self.assertEqual((self.data / "data" / "collector" / "current").resolve(), rel.resolve())

    def test_the_pinned_older_commit_is_what_runs(self):
        old = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD~1"], capture_output=True, text=True).stdout.strip()
        rel = self.install(old); self.assertEqual((rel / "src" / "m.py").read_text(), "A = 1\n")

    def test_nothing_is_enabled_or_started_without_the_flag(self):
        self.install(); self.assertEqual(self.sys.calls, [["daemon-reload"]]); self.assertIn("nothing enabled or started (use --enable)", self.log)
        self.install(enable=True); self.assertIn(["enable", "--now", *IC.TIMERS], self.sys.calls)

    def test_units_env_and_second_run_without_change(self):
        self.install(); env = (self.data / "data" / "collector" / "collector.env").read_text()
        self.assertIn(f"PGFORECAST_OUT={self.data.resolve()}/data/local_out", env); self.assertIn("PYTHONDONTWRITEBYTECODE=1", env)
        for n in IC.UNITS: t = (self.udir / n).read_text(); self.assertNotIn("@", t); self.assertTrue(n.endswith(".timer") or str(self.data.resolve() / "data" / "collector") in t)
        self.log.clear(); self.install(); self.assertTrue(any("no change" in l for l in self.log)); self.assertTrue(any("already there" in l for l in self.log))
        self.assertEqual(self.status(), [])

    def test_the_ffwx_dropin_only_with_its_flag_and_no_second_mystic_timer(self):
        self.install(); self.assertFalse((self.udir / "ffwx.service.d").exists()); self.install(ffwx=True)
        d = (self.udir / "ffwx.service.d" / "altura.conf").read_text(); self.assertIn("OnSuccess=altura-build.service", d); self.assertIn("fetch_ffwx.py", d)
        self.assertFalse(any("ffwx" in n for n in IC.UNITS))

    def test_a_changed_release_file_is_detected_and_blocks_reinstall(self):
        rel = self.install(); f = rel / "src" / "m.py"; f.chmod(0o644); f.write_text("A = 99\n")
        self.assertTrue(any("changed src/m.py" in p for p in self.status()));
        with self.assertRaises(IC.InstallError): self.install()
        (rel / "src").chmod(0o755); (rel / "src" / "extra.py").write_text("x"); self.assertTrue(any("extra file" in p for p in IC.verify_release(rel, self.repo, self.head)))

    def test_venv_versions_are_checked(self):
        self.install(); self.sys.pins = [p.replace("requests==2.34.2", "requests==1.0") for p in pins()]
        self.assertTrue(any("requests" in p for p in self.status()))

    def test_refuses_a_data_root_systemd_cannot_hold(self):
        for bad in ("a b", "a%b"): self.assertRaises(IC.InstallError, IC.paths, self.data / bad)

    def test_uninstall_removes_units_only(self):
        rel = self.install(ffwx=True, enable=True); IC.uninstall(udir=self.udir, run=self.sys, log=self.log.append)
        self.assertEqual([p.name for p in self.udir.rglob("*") if p.is_file()], []); self.assertTrue(rel.exists()); self.assertTrue((self.data / "data" / "collector" / "venv").exists())
        self.assertIn(["disable", "--now", *IC.TIMERS], self.sys.calls)


# ------------------------------------------------------------------ the unit templates themselves
class UnitTemplates(unittest.TestCase):
    D = ROOT / "deploy" / "systemd"

    def test_every_executable_is_a_script_of_the_release(self):
        for f in self.D.glob("*.in"):
            for line in re.findall(r"^ExecStart=-?(.+)$", f.read_text(), re.M):
                for s in re.findall(r"current/(scripts/\S+?\.py)", line): self.assertTrue((ROOT / s).exists(), f"{f.name}: {s}")

    def test_collectors_start_the_build_and_use_the_pinned_venv(self):
        for n in ("altura-collect-forecasts.service.in", "altura-collect-observations.service.in"):
            t = (self.D / n).read_text(); self.assertIn("OnSuccess=altura-build.service", t); self.assertIn("EnvironmentFile=@COLLECTOR@/collector.env", t); self.assertIn("@COLLECTOR@/venv/bin/python", t)
            self.assertIn("--live", t); self.assertNotIn("/.venv/", t)
            self.assertEqual("SuccessExitStatus=3" in t, "forecasts" in n)          # an incomplete observation delivery must fail its unit; only the forecast collector's exit 3 stays a success
        self.assertIn("WAIT_FOR_MODELS=1", (self.D / "altura-collect-forecasts.service.in").read_text())

    def test_timers_are_never_installed_enabled_by_the_templates_and_have_valid_calendars(self):
        for n in ("altura-collect-forecasts.timer.in", "altura-collect-observations.timer.in"):
            t = (self.D / n).read_text(); self.assertIn("Persistent=true", t); cal = re.findall(r"^OnCalendar=(.+)$", t, re.M); self.assertEqual(len(cal), 2)
            if shutil.which("systemd-analyze"):
                for c in cal: self.assertEqual(subprocess.run(["systemd-analyze", "calendar", c], capture_output=True).returncode, 0, c)

    def test_nothing_mentions_era5_or_github_and_the_build_runs_the_pinned_script(self):
        for f in self.D.glob("*.in"): self.assertNotIn("era5", f.read_text().lower())
        self.assertIn("post_collection.py", (self.D / "altura-build.service.in").read_text())

    def test_the_wait_step_and_the_ffwx_script_follow_the_environment(self):
        t = (ROOT / "scripts" / "wait_for_models.py").read_text(); self.assertIn('os.environ["PGFORECAST_OUT"]', t); self.assertIn('WAIT_FOR_MODELS', t)
        d = tmpdir(self)
        with mock.patch.dict(os.environ, {"ALTURA_DATA_ROOT": str(d)}): m = load("fetch_ffwx")
        self.assertEqual(m.OUT, d / "data" / "ffwx" / "mystic.csv")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ALTURA_DATA_ROOT", None); self.assertEqual(load("fetch_ffwx").OUT, ROOT / "data" / "ffwx" / "mystic.csv")


if __name__ == "__main__":
    unittest.main()
