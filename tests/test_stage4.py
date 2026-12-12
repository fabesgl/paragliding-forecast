"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage4 -v
Collection-integrity Stage 4 (local only): the src_forecast_archive source table reads every archive format (original merged, schema versions 1, 2, 3), respects every integrity control on
EVERY read, keeps reported and confirmed issue times apart, separates receipt from lead time, converts old-format times with the recorded fixed offset (daylight saving), and handles
malformed metadata. Everything is simulated in temporary folders; no network; the real archives are only read (and their hashes compared). Numbering follows decision 7 (test_cNN)."""
import contextlib, datetime as dt, gzip, hashlib, json, os, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
import pandas as pd
from tests.test_rawalign import KEYS, PTS, TZ, NOW, Clock, entries, record
from tests.test_stage3 import Resp, run_collect, assess_script, published, hashes
from pgforecast import archivesrc as AR, archivestore as AS, covmonitor as CM, pointids, rawalign as AL, rawarchive as RA, sourcetables as ST, timegate as TG

ROOT = Path(__file__).resolve().parent.parent
VAR = "wind_speed_10m"
HOURS = [f"2026-11-25T{h:02d}:00" for h in range(0, 6)]


class Project(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory(); self.root = Path(self._d.name); (self.root / "forecast_archive").mkdir(); (self.root / "data").mkdir()
        self.out = self.root / "data" / "local_out"; self.out.mkdir(); ST.forget_freshness(); self.n = 0
    def tearDown(self):
        try:
            for c in self.__dict__.get("_cons", []): c.close()         # every connection handed out by con() is closed before the folder goes (TODO 42)
        finally: self._d.cleanup()

    # ---- fixtures
    def hist(self, name, fetched="2026-11-25T02:41:00.123456+00:00", times=HOURS, offset=39600, runs=None, tzname="Australia/Melbourne", model="gfs_seamless", vals=None, resp_extra=None):
        h = {"time": times, f"{VAR}_{model}": vals or [float(i) for i in range(len(times))]}
        r = {"hourly": h}
        if offset is not False: r["utc_offset_seconds"] = offset
        if tzname: r["timezone"] = tzname
        r.update(resp_extra or {}); d = {"fetched_utc": fetched, "points": ["mystic_launch"], "response": [r]}
        if runs is not None: d["model_runs"] = runs
        p = self.root / "forecast_archive" / name; p.write_bytes(gzip.compress(json.dumps(d).encode())); return p
    def v12(self, version=2, now=None, mut=None):
        self.n += 1; now = now or NOW + dt.timedelta(days=self.n)
        rec = record(lambda m, cov: entries(m, cov, v2=version == 2), now=now, version=version)
        if mut: mut(rec)
        return RA.write_record(self.out / "stage1" / "raw_archive_v1", rec, root=self.root), rec
    def v3(self, spec=None, now=None):
        self.n += 1; r = run_collect(self.out, spec=spec, clock=Clock(now or NOW + dt.timedelta(days=self.n))); return r["path"], r
    def build(self, **kw):
        ST.forget_freshness(); self.log = []; return ST.build(self.root, only=["archive"], log=self.log.append, **kw)
    def con(self):
        c = sqlite3.connect(self.root / "data" / ST.DB_NAME); self.__dict__.setdefault("_cons", []).append(c); return c    # owned by the test: closed in tearDown, also when the test fails
    def active(self): return ST.forecast_archive([VAR], root=self.root)
    def serve(self):      # Stage 4 correction A: version 1-3 sources are served only once Stage 2 has assessed them (the normal order: build, assess, read)
        assess_script(self.out); ST.forget_freshness(); return self.active()
    def status(self): return {s["source_id"]: s for s in ST.archive_sources(self.root)}
    def stem_assessment(self, path): return self.out / "stage2" / "assessments" / (path.name.removesuffix(".json.gz") + ".assessment.json")


# ---------- 1 formats ----------
class C01Formats(Project):
    def test_c01_all_four_formats_ingest_with_identity_and_schema_version(self):
        self.hist("2026-11-25T0241Z.json.gz"); p1, _ = self.v12(1); p2, _ = self.v12(2); p3, r3 = self.v3()
        self.assertEqual(self.build(), {"archive": []}); s = self.status()
        self.assertEqual(sorted((x["kind"], x["schema_version"]) for x in s.values()), [("hist", 0), ("v1", 1), ("v2", 2), ("v3", 3)])
        self.assertIn("v3:" + r3["archive_id"], s); self.assertIn("hist:2026-11-25T0241Z.json.gz", s)
        self.assertEqual({k: x["status"] for k, x in s.items() if x["kind"] != "hist"}, {k: "verification_record_missing" for k, x in s.items() if x["kind"] != "hist"})      # Stage 4 correction A: imported, not yet served (no Stage 2 evidence)
        df = self.serve(); self.assertTrue(all(x["active"] for x in self.status().values())); self.assertEqual(set(df["schema_version"]), {0, 1, 2, 3})
        for sid, g in df.groupby("source_id"): self.assertEqual(g["schema_version"].nunique(), 1)
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE valid_time_utc IS NULL").fetchone()[0], 0)
        v = ST.verify(self.root)["src_forecast_archive"]; self.assertEqual((v["null_valid"], v["bad_format"], v["duplicates"], v["issue_after_valid"], v["reported_after_valid"]), (0, 0, 0, 0, 0))

    def test_c01_original_files_never_changed_and_other_sources_untouched(self):
        self.hist("2026-11-25T0241Z.json.gz"); self.v12(2); self.v3(); before = hashes(self.root); self.build(); self.active(); ST.build(self.root, only=["archive"], rebuild=True, log=lambda s: None)
        after = hashes(self.root); after.pop("data/source_tables.sqlite", None); before.pop("data/source_tables.sqlite", None)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith("data/local_out/stage2")}, before)
        self.assertEqual([t for (t,) in self.con().execute("SELECT name FROM sqlite_master WHERE name LIKE 'src_forecast_%'")].count("src_forecast_hist"), 0)      # hist / prev / single tables are not touched by this builder

    def test_c01_repeated_import_is_idempotent_and_never_duplicates(self):
        self.hist("a.json.gz"); self.v12(2); self.v3(); self.build(); d1 = self.con().execute("SELECT * FROM src_forecast_archive ORDER BY 1,3,4,5,6").fetchall()
        self.build(); self.build(rebuild=True); self.assertEqual(self.con().execute("SELECT * FROM src_forecast_archive ORDER BY 1,3,4,5,6").fetchall(), d1)
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive_sources").fetchone()[0], 3)

    def test_c01_source_identity_collision_is_reported_and_never_overwrites(self):
        p, rec = self.v12(2); self.build(); first = self.con().execute("SELECT * FROM src_forecast_archive ORDER BY 1,4,5,6").fetchall()
        rec2 = json.loads(json.dumps(rec)); rec2["models"]["gfs_seamless"]["request"]["params"]["wind_speed_unit"] = "mph"       # same archive_time_utc, other bytes, other file name
        with gzip.open(p.with_name("2026-12-09T000000.000000Z.json.gz"), "wt") as f: json.dump(rec2, f)
        self.build(); self.assertEqual(self.con().execute("SELECT * FROM src_forecast_archive ORDER BY 1,4,5,6").fetchall(), first)
        self.assertTrue(any("SOURCE IDENTITY" in n for n in self.log), self.log); self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive_sources").fetchone()[0], 1)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), self.status()["v2:" + rec["archive_time_utc"]]["sha256"])

    def test_c01_namespaces_keep_same_looking_names_apart(self):
        self.hist("x.json.gz"); self.v12(2); (self.out / "stage1" / "raw_archive_v1" / "x.json.gz").write_bytes(gzip.compress(b"{}"))       # same file name in two folders, the second unreadable
        self.assertEqual(len(self.build()["archive"]), 1); (self.out / "stage1" / "raw_archive_v1" / "x.json.gz").unlink(); self.build(); self.assertIn("hist:x.json.gz", self.status()); ids = list(self.status()); self.assertEqual(len(ids), len(set(ids))); self.assertTrue(all(":" in i for i in ids))


# ---------- 2/3 values ----------
class C02Values(Project):
    def test_c02_historical_values_and_times_are_what_the_file_says(self):
        self.hist("f.json.gz", vals=[5.0, None, 7.0, 8.0, 9.0, 10.0]); self.build(); df = self.serve()
        self.assertEqual(list(df["valid_time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")), ["2026-11-24T13:00:00Z", "2026-11-24T15:00:00Z", "2026-11-24T16:00:00Z", "2026-11-24T17:00:00Z", "2026-11-24T18:00:00Z"])   # local +11; the all-null hour has no row
        self.assertEqual(list(df[VAR]), [5.0, 7.0, 8.0, 9.0, 10.0])
    def test_c03_live_archive_replayed_gives_the_88725_verified_values_in_the_table(self):
        live = sorted((ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").glob("*.json.gz"))
        if not live: self.skipTest("no local live archive")
        src = live[0]; h0 = hashlib.sha256(src.read_bytes()).hexdigest(); old = RA.read_record(src)
        bodies = {}
        for m in old["models"]:
            ents = json.loads(RA.decode_body(old["models"][m]["response"]))
            for k, e in zip(KEYS, ents): e["location_id"] = pointids.POINT_IDS[k]
            bodies[m] = json.dumps(ents)
        start = RA.parse_utc(old["coverage"]["calculated_from_utc"]) - dt.timedelta(seconds=1)
        r = run_collect(self.out, spec=lambda m, n, cov: Resp(bodies[m]), clock=Clock(start)); self.assertEqual(self.build(), {"archive": []})
        a_old, al_old = AL.assess_record(old, True); want = {(p, m, ST.norm_stamp(t), v): x for m, pm in al_old.items() for p, pv in pm.items() for v, s in pv.items() for t, x in s.items()}; self.assertEqual(len(want), 88725)
        c = self.con(); cols = [x[1] for x in c.execute("PRAGMA table_info(src_forecast_archive)")]; var_cols = [x for x in cols if x not in AR.COLS]
        got = {}
        for row in c.execute("SELECT * FROM src_forecast_archive WHERE source_id=?", ("v3:" + r["archive_id"],)):
            d = dict(zip(cols, row))
            for v in var_cols:
                if d[v] is not None: got[(d["point_key"], d["model"], d["valid_time_utc"], v)] = d[v]
        self.assertEqual(len(got), 88725); self.assertEqual(got, want)
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), h0)


# ---------- 4 flagged / suspended / unreconciled evidence ----------
class C04Gate(Project):
    def setUp(self):
        super().setUp(); self.hist("2026-11-25T0241Z.json.gz"); self.p1, self.rec1 = self.v12(2); self.p3, self.r3 = self.v3(); self.p3b, self.r3b = self.v3()
        self.build(); assess_script(self.out); self.sid1 = "v2:" + self.rec1["archive_time_utc"]; self.sid3 = "v3:" + self.r3["archive_id"]; self.sid3b = "v3:" + self.r3b["archive_id"]
    def active_ids(self): return set(self.active()["source_id"])

    def test_c04_everything_is_active_before_anything_goes_wrong(self):
        self.assertEqual(self.active_ids(), set(self.status())); self.assertEqual(len(self.status()), 4)

    def test_c04_flag_added_after_import_blocks_without_a_rebuild_and_unrelated_sources_stay(self):
        ap = self.stem_assessment(self.p3); a = json.loads(ap.read_text()); a["source_verification"] = {"status": "source_failed_verification", "reason": "test", "detected_utc": "2026-12-08T00:00:00Z"}; ap.write_text(json.dumps(a))
        s = self.status(); self.assertEqual(s[self.sid3]["status"], "stage2_flagged"); self.assertNotIn(self.sid3, self.active_ids())
        self.assertEqual(self.active_ids(), {x for x in s if x != self.sid3}); self.assertGreater(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", (self.sid3,)).fetchone()[0], 0)      # rows retained

    def test_c04_suspended_in_monitoring_state_blocks(self):
        sp = self.out / "stage2" / "monitoring" / "state.json"; st = json.loads(sp.read_text()); st.setdefault("suspended", {})[self.r3["archive_id"]] = {"status": "source_missing"}; sp.write_text(json.dumps(st))
        self.assertEqual(self.status()[self.sid3]["status"], "monitoring_suspended"); self.assertNotIn(self.sid3, self.active_ids()); self.assertIn(self.sid3b, self.active_ids())
        st["suspended"] = {self.rec1["archive_time_utc"]: {"status": "x"}}; sp.write_text(json.dumps(st)); self.assertEqual(self.status()[self.sid1]["status"], "monitoring_suspended")         # version 1/2 key = archive_time_utc

    def test_c04_incomplete_reconciliation_blocks_stage_sources_but_not_historical_files(self):
        sp = self.out / "stage2" / "monitoring" / "state.json"; st = json.loads(sp.read_text()); CM.mark_untrusted(st, ["state.json not saved (OSError)"], "2026-12-08T00:00:00Z"); sp.write_text(json.dumps(st))
        s = self.status(); self.assertEqual({k: v["status"] for k, v in s.items() if k.startswith(("v1", "v2", "v3"))}, {self.sid1: "reconciliation_incomplete", self.sid3: "reconciliation_incomplete", self.sid3b: "reconciliation_incomplete"})
        self.assertEqual(self.active_ids(), {"hist:2026-11-25T0241Z.json.gz"})
        st.pop("reconciliation"); sp.write_text(json.dumps(st)); self.assertEqual(len(self.active_ids()), 4)         # cleared by a completed reconciliation, nothing else

    def test_c04_unreadable_state_or_assessment_cannot_establish_verification(self):
        sp = self.out / "stage2" / "monitoring" / "state.json"; good = sp.read_text(); sp.write_text("{not json")
        self.assertEqual({v["status"] for k, v in self.status().items() if not k.startswith("hist")}, {"monitoring_state_unreadable"}); self.assertEqual(len(self.active_ids()), 1); sp.write_text(good)
        ap = self.stem_assessment(self.p3); ap.write_text("{broken"); self.assertEqual(self.status()[self.sid3]["status"], "assessment_unreadable"); self.assertEqual(len(self.active_ids()), 3)

    def test_c04_corrupted_missing_and_changed_sources_are_blocked_on_read(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); self.assertIn(self.status()[self.sid3]["status"], ("source_changed",)); self.assertNotIn(self.sid3, self.active_ids())
        self.p3.write_bytes(data); self.assertNotIn(self.sid3, self.active_ids())                                           # restored byte for byte: it verifies again, but the block seen above is held until cleared by hand (Stage 4 correction C; was: active again)
        self.p3b.with_name(self.p3b.name + ".sha256").unlink(); self.assertEqual(self.status()[self.sid3b]["status"], "source_failed_verification")        # checksum record gone
        self.p1.unlink(); self.assertEqual(self.status()[self.sid1]["status"], "source_missing")
        h = self.root / "forecast_archive" / "2026-11-25T0241Z.json.gz"; h.write_bytes(gzip.compress(b"{}")); self.assertEqual(self.status()["hist:2026-11-25T0241Z.json.gz"]["status"], "source_changed")

    def test_c04_stage2_quarantine_then_restore_stays_suspended(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); rc, out = assess_script(self.out); self.assertEqual(rc, 2); self.assertIn("isolated", out)
        self.assertFalse(self.p3.exists())
        with self.assertRaises(ST.StaleSourceError): self.active()                  # the published folder changed: the table is behind its originals, so readers stop until the (safe) rebuild
        self.build(); s = self.status()[self.sid3]; self.assertFalse(s["active"]); self.assertIn(s["status"], ("source_missing", "stage2_flagged")); self.assertNotIn(self.sid3, self.active_ids())
        self.assertGreater(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", (self.sid3,)).fetchone()[0], 0)                  # retained, never served
        self.p3.write_bytes(data); q = list((self.out / "stage3" / "quarantine").rglob(self.p3.name + ".sha256")); self.assertTrue(q); shutil.copy(q[0], self.p3.with_name(self.p3.name + ".sha256"))
        AS.read_verified(self.p3)                                                                                           # the restored file verifies again ...
        self.build(); s = self.status()[self.sid3]; self.assertFalse(s["active"]); self.assertEqual(s["status"], "stage2_flagged"); self.assertNotIn(self.sid3, self.active_ids())      # ... but stays blocked: manual decision
        assess_script(self.out); self.assertEqual(self.status()[self.sid3]["status"], "stage2_flagged"); self.assertIn(self.sid3b, self.active_ids())

    def test_c04_blocked_source_is_not_imported_and_a_failed_archive_is_not_ingested(self):
        p, r = self.v3(); a = json.loads(self.stem_assessment(self.p3).read_text()); name = p.name.removesuffix(".json.gz")
        (self.out / "stage2" / "assessments" / (name + ".assessment.json")).write_text(json.dumps({**a, "source_verification": {"status": "x", "reason": "y", "detected_utc": "z"}}))
        self.build(); self.assertNotIn("v3:" + r["archive_id"], self.status()); self.assertTrue(any("not imported, blocked" in n for n in self.log), self.log)
        p2, r2 = self.v3(); p2.write_bytes(p2.read_bytes()[:-5]); self.build(); self.assertNotIn("v3:" + r2["archive_id"], self.status()); self.assertTrue(any("failed verification" in n for n in self.log))

    def test_c04_generic_readers_cannot_bypass_the_gate(self):
        for fn in (lambda: ST.read_rows(["src_forecast_archive"], "SELECT 1", root=self.root), lambda: ST.read_frame(["src_forecast_archive"], "SELECT 1", root=self.root)):
            with self.assertRaises(ValueError): fn()

    def test_c04_recovered_incomplete_archive_is_valid_data_not_an_incomplete_reconciliation(self):
        p, r = self.v3(spec=lambda m, n, cov: "ok" if m == "gfs_seamless" else None); rec = AS.read_verified(p); self.build(); assess_script(self.out)
        s = self.status()["v3:" + r["archive_id"]]; self.assertTrue(s["active"], s); df = self.active(); g = df[df["source_id"] == "v3:" + r["archive_id"]]
        self.assertEqual(set(g["model"]), {"gfs_seamless"}); self.assertGreater(len(g), 0)


# ---------- 5/6 time provenance ----------
class C05Times(Project):
    RUNS = {"ncep_gfs025": {"run_init_utc": "2026-11-24T18:00Z", "available_utc": "2026-11-25T00:12Z", "status": "newest"}}
    def test_c05_confirmed_issue_time_stays_null_and_reported_is_kept_separately(self):
        self.hist("a.json.gz", runs=self.RUNS); p, rec = self.v12(2, mut=lambda r: r["models"]["gfs_seamless"]["timestamps"].update(reported_init_time={"utc": "2026-12-01T00:00:00.000000Z", "kind": "reported"}))
        p3, r3 = self.v3(); self.build(); df = self.serve()
        self.assertTrue(df["issue_time_utc"].isna().all()); self.assertTrue(df["reported_issue_time_utc"].notna().any())
        h = df[df["schema_version"] == 0]; self.assertEqual(set(h["reported_issue_time_utc"].dropna().dt.strftime("%Y-%m-%dT%H:%MZ")), {"2026-11-24T18:00Z"})
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE issue_time_source IS NOT NULL").fetchone()[0], 0)

    def test_c05_confirmed_only_when_the_record_itself_establishes_it(self):
        p, rec = self.v12(2, mut=lambda r: r["models"]["gfs_seamless"]["timestamps"].update(confirmed_issue_time_utc="2026-12-01T06:00:00.000000Z")); self.build(); df = self.serve()
        g = df[df["model"] == "gfs_seamless"]; self.assertTrue(g["issue_time_utc"].notna().any()); self.assertEqual(set(g["issue_time_utc"].dropna()), {pd.Timestamp("2026-12-01T06:00:00Z")})
        self.assertTrue(df[df["model"] != "gfs_seamless"]["issue_time_utc"].isna().all()); self.assertTrue((g["issue_time_utc"].dropna() <= g.loc[g["issue_time_utc"].notna(), "valid_time_utc"]).all())

    def test_c05_a_matching_log_row_or_empty_metadata_never_becomes_a_confirmed_time(self):
        latest = {"ncep_gfs025": {"run_init_utc": "", "available_utc": "", "status": ""}}; rows = [{"model": "ncep_gfs025", "run_init_utc": "", "available_utc": "", "status": "", "checked_utc": "2026-12-06T08:00:00Z"}]
        ts, _ = RA.reported_run_times("gfs_seamless", latest, rows); self.assertIsNone(ts["metadata_checked"]["matching_log_row_utc"]); self.assertFalse(ts["metadata_checked"]["confirmed"]); self.assertIsNone(ts["metadata_checked"]["utc"])
        latest = {"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T04:00Z", "status": "newest"}}; rows = [dict(rows[0], run_init_utc="2026-12-06T00:00Z", available_utc="2026-12-06T04:00Z", status="newest")]
        ts, _ = RA.reported_run_times("gfs_seamless", latest, rows); self.assertEqual(ts["metadata_checked"]["matching_log_row_utc"], "2026-12-06T08:00:00.000000Z"); self.assertFalse(ts["metadata_checked"]["confirmed"]); self.assertIsNone(ts["metadata_checked"]["utc"])

    def test_c06_receipt_is_known_only_for_new_archives_and_microseconds_matter_at_the_cutoff(self):
        self.hist("a.json.gz", runs=self.RUNS); p3, r3 = self.v3(); self.build(); df = self.serve()
        h = df[df["schema_version"] == 0]; self.assertTrue(h["response_complete_utc"].isna().all()); self.assertTrue(h["request_start_utc"].notna().all())      # request commencement only
        n = df[df["schema_version"] == 3]; done = n["response_complete_utc"].iloc[0]; self.assertTrue(n.groupby("model")["response_complete_utc"].nunique().eq(1).all())
        for cutoff, want in ((done, TG.PASS), (done - pd.Timedelta(microseconds=1), TG.BLOCK), (done + pd.Timedelta(microseconds=1), TG.PASS), (done - pd.Timedelta(seconds=1), TG.BLOCK)):
            g = TG.classify(n[n["model"] == n["model"].iloc[0]], cutoff, "received"); self.assertEqual(set(g), {want}, (cutoff, want))
        self.assertEqual(set(TG.classify(h, done + pd.Timedelta(days=30), "received")), {TG.UNKNOWN})            # unknown receipt never passes, however late the cutoff
        self.assertEqual(set(TG.classify(df, done + pd.Timedelta(days=30), "issue")), {TG.UNKNOWN})                 # no confirmed issue time anywhere: the reported run is not used by the gate
        self.assertGreater(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE response_complete_utc LIKE '%.______Z'").fetchone()[0], 0)      # microseconds stored

    def test_c06_a_response_that_ends_after_it_started_before_never_admitted_when_the_times_conflict(self):
        def mut(r):
            t = r["models"]["gfs_seamless"]["timestamps"]; t["response_complete_utc"] = "2000-01-01T00:00:00.000000Z"
        self.v12(2, mut=mut); self.build(); df = self.serve(); g = df[df["model"] == "gfs_seamless"]
        self.assertTrue(g["response_complete_utc"].isna().all()); self.assertIn("response_complete_before_request_start", g["flags"].iloc[0]); self.assertEqual(set(TG.classify(g, pd.Timestamp("2099-01-01", tz="UTC"), "received")), {TG.UNKNOWN})


# ---------- 7 daylight saving ----------
def local_series(first_utc, n, offset_s):
    return [(first_utc + dt.timedelta(hours=i, seconds=offset_s)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]


class C07Dst(Project):
    def test_c07_fixed_offset_conversion_across_both_transitions(self):
        # request on 2027-03-30 (AEDT, +11): the whole response, including 2027-04-04 after the zone went back to +10, is labelled +11 and has NO repeated hour
        t0 = dt.datetime(2027, 3, 29, 13, 0, tzinfo=dt.UTC); strings = local_series(t0, 168, 39600); self.assertEqual(len(set(strings)), 168)
        u = AR.fixed_offset_hours_to_utc(strings, 39600); self.assertEqual(u[0], "2027-03-29T13:00:00Z"); self.assertEqual(u[-1], "2027-04-05T12:00:00Z"); self.assertEqual(len(set(u)), 168)
        with self.assertRaises(ValueError): ST.local_hours_to_utc(strings)                  # the old zone-rule conversion fails exactly here (the known 2027 failure)
        # request on 2027-09-30 (AEST, +10) covering 2027-10-03 02:00 (does not exist in civil time): labelled +10 throughout, 02:00 present
        t1 = dt.datetime(2027, 9, 29, 14, 0, tzinfo=dt.UTC); s2 = local_series(t1, 168, 36000); self.assertIn("2027-10-03T02:00", s2)
        u2 = AR.fixed_offset_hours_to_utc(s2, 36000); self.assertEqual(u2[0], "2027-09-29T14:00:00Z"); self.assertEqual(len(set(u2)), 168)
        with self.assertRaises(ValueError): ST.local_hours_to_utc(s2)

    def test_c07_old_format_files_across_the_changes_ingest_with_real_utc(self):
        for name, t0, off in (("2027-03-30T0100Z.json.gz", dt.datetime(2027, 3, 29, 13, tzinfo=dt.UTC), 39600), ("2027-09-30T0100Z.json.gz", dt.datetime(2027, 9, 29, 14, tzinfo=dt.UTC), 36000),
                              ("2027-04-05T0100Z.json.gz", dt.datetime(2027, 4, 4, 14, tzinfo=dt.UTC), 36000), ("2027-10-04T0100Z.json.gz", dt.datetime(2027, 10, 3, 13, tzinfo=dt.UTC), 39600)):
            self.hist(name, times=local_series(t0, 168, off), offset=off, fetched=(t0 + dt.timedelta(hours=10)).isoformat())
        self.assertEqual(self.build(), {"archive": []}); c = self.con()
        for sid, first, last in (("hist:2027-03-30T0100Z.json.gz", "2027-03-29T13:00:00Z", "2027-04-05T12:00:00Z"), ("hist:2027-09-30T0100Z.json.gz", "2027-09-29T14:00:00Z", "2027-10-06T13:00:00Z")):
            self.assertEqual(c.execute("SELECT min(valid_time_utc), max(valid_time_utc), count(*) FROM src_forecast_archive WHERE source_id=?", (sid,)).fetchone(), (first, last, 168))

    def test_c07_missing_malformed_or_inconsistent_timezone_information_is_flagged_not_guessed(self):
        good = local_series(dt.datetime(2026, 11, 24, 13, tzinfo=dt.UTC), 6, 39600)
        for label, kw in (("missing", dict(offset=False)), ("string", dict(offset="39600")), ("float", dict(offset=39600.0)), ("bool", dict(offset=True)), ("zero", dict(offset=0)), ("odd", dict(offset=3600)),
                          ("zone", dict(tzname="Europe/Madrid")), ("gap", dict(times=[good[0], good[2], good[3]])), ("repeat", dict(times=[good[0], good[1], good[1]])), ("own offset", dict(times=[s + "+11:00" for s in good]))):
            with self.subTest(label):
                self.hist("bad.json.gz", **{"times": good, **kw}); res = self.build(rebuild=True)["archive"]; self.assertEqual(len(res), 1, res); self.assertIn("bad.json.gz", res[0][0])
                self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive").fetchone()[0], 0)
                (self.root / "forecast_archive" / "bad.json.gz").unlink()

    def test_c07_genuinely_local_civil_time_helper_is_unchanged(self):
        self.assertEqual(ST.local_hours_to_utc(["2026-11-25T00:00"])[0], "2026-11-24T13:00:00Z")
        self.assertEqual(ST.local_to_utc("2026-11-22", "11:30", "UTC+11:00"), "2026-11-22T00:30:00Z"); self.assertEqual(ST.local_hours_to_utc(["2027-04-04T02:00", "2027-04-04T02:00"])[1], "2027-04-03T16:00:00Z")

    def test_c07_stage_records_are_utc_and_unaffected_by_the_zone(self):
        p, rec = self.v12(2, now=dt.datetime(2027, 4, 2, 8, 46, tzinfo=dt.UTC)); self.build(); df = self.serve()
        h = df["valid_time_utc"].drop_duplicates().sort_values(); self.assertEqual(len(h), 170)      # 2027-04-04 is inside the week: 169 real hours (the clocks went back) plus the inclusive end hour
        self.assertTrue((h.diff().dropna() == pd.Timedelta(hours=1)).all()); self.assertEqual(str(df["valid_time_utc"].dt.tz), "UTC")


# ---------- 8/9 metadata and partial data ----------
class C08Metadata(Project):
    def test_c08_malformed_metadata_is_null_flagged_and_never_discards_weather(self):
        cases = {"empty": {"ncep_gfs025": {"run_init_utc": "", "available_utc": "", "status": ""}}, "malformed": {"ncep_gfs025": {"run_init_utc": "tomorrow", "available_utc": 5, "status": "newest"}},
                 "not object": {"ncep_gfs025": "x"}, "empty dict": {}, "model_runs list": [1], "no record": {"dwd_icon": {}}}
        for i, (label, runs) in enumerate(cases.items()):
            self.hist(f"{i}.json.gz", runs=runs)
        self.assertEqual(self.build(), {"archive": []}); df = self.serve(); self.assertEqual(df["source_id"].nunique(), len(cases)); self.assertTrue(df["reported_issue_time_utc"].isna().all())
        self.assertEqual(len(df), len(cases) * 6); self.assertTrue(df["flags"].notna().sum() >= 4)
        g = df[df["source_id"] == "hist:1.json.gz"]; self.assertIn("reported_init_malformed", g["flags"].iloc[0])
    def test_c08_missing_fetched_time_and_odd_status_flagged(self):
        d = self.hist("a.json.gz", runs={"ncep_gfs025": {"run_init_utc": "2026-11-24T18:00Z", "available_utc": "2026-11-25T00:12Z", "status": "OLDER-THAN-EXPECTED"}}, fetched="soon"); self.build(); df = self.serve()
        self.assertIn("status_OLDER-THAN-EXPECTED", df["flags"].iloc[0]); self.assertIn("fetched_utc_malformed", df["flags"].iloc[0]); self.assertTrue(df["request_start_utc"].isna().all()); self.assertEqual(len(df), 6)

    def test_c09_valid_partial_data_is_kept_and_missing_values_stay_empty(self):
        def mut(model, cov):
            b = entries(model, cov, v2=True)
            if model == "icon_seamless": return None                                    # a model that failed entirely
            if model == "gfs_seamless":
                b[1]["hourly"][VAR][3] = None; b[1]["hourly"][VAR][4] = None             # one point partial
            return b
        rec = record(mut, now=NOW, version=2); RA.write_record(self.out / "stage1" / "raw_archive_v1", rec, root=self.root); self.build(); df = self.serve()
        self.assertNotIn("icon_seamless", set(df["model"]))                              # failed model: no rows
        g = df[(df["model"] == "gfs_seamless") & (df["point_key"] == KEYS[1])]; a, al = AL.assess_record(rec, True); self.assertEqual(a["models"]["gfs_seamless"]["points"][KEYS[1]]["class"], "partial")
        self.assertEqual(len(g), 169); self.assertEqual(int(g[VAR].isna().sum()), 2)                                  # valid hours kept; the two missing values are empty (NULL), not filled
        self.assertEqual(set(g["point_class"]), {"partial"}); self.assertEqual(set(df[df["model"] == "ecmwf_ifs025"]["point_class"]), {"complete"})
        self.assertEqual(len(df[(df["model"] == "gfs_seamless") & (df["point_key"] == KEYS[0])]), 169)                 # the other point of the same model is unaffected


# ---------- 10/11/12 regression and protected files ----------
class C10Regression(unittest.TestCase):
    PROTECTED = ["src/pgforecast/rawfetch.py", "scripts/collect_forecasts.py", "scripts/wait_for_models.py", "scripts/daily_forecast.py", "src/pgforecast/receta.py", "sites/bright.yaml",
                 ".github/workflows/daily.yml", "scripts/fetch_era5.py", "scripts/write_suspended_page.py", "src/pgforecast/opmode.py", "tests/test_rawfetch.py",
                 "src/pgforecast/archivestore.py", "src/pgforecast/rawalign.py", "src/pgforecast/covmonitor.py", "src/pgforecast/coverage_register.py", "src/pgforecast/pointids.py",
                 "scripts/assess_stage2.py", "scripts/collect_forecasts_stage1.py", "scripts/collect_forecasts.py", "scripts/scoreboard.py", "src/pgforecast/rules.py", "src/pgforecast/corrections.py"]
    def test_c12_protected_files_and_operational_folders_untouched(self):
        import subprocess
        # Stage 5 (2026-12-11): exactly three implementation files are authorised to differ from the checkpoint; every other protected file must be identical to HEAD
        allowed = {"src/pgforecast/covmonitor.py", "scripts/assess_stage2.py", "src/pgforecast/archivesrc.py"}
        r = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", *self.PROTECTED], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(set(r.stdout.split()) - allowed, set())
        r = subprocess.run(["git", "status", "--porcelain", "--", "forecast_archive", "observations", "predictions", "model_runs", "corrections", "docs"], cwd=ROOT, capture_output=True, text=True); self.assertEqual(r.stdout.strip(), "")
        wf = (ROOT / ".github" / "workflows" / "daily.yml").read_text()
        for needle in ("archivesrc", "stage3", "collect_forecasts_stage1", "assess_stage2", "build_source_tables"): self.assertNotIn(needle, wf)


if __name__ == "__main__":
    unittest.main()
