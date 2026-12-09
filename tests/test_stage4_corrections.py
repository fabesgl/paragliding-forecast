"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage4_corrections -v
Collection-integrity Stage 4, independent-verification corrections A-E (approved by Fabian). Each test was run on the uncorrected Stage 4 code first and failed there (the failing list is in the
completion report); the same tests pass after the corrections. Simulated in temporary folders, no network, the real archives are not touched.
  A  missing assessment / monitoring record must not leave Stage 1-3 archive data active
  B  the current checksum and identity must agree with the recorded assessment and the import evidence
  C  a blocked source is never reinstated by restoring its file; the block persists (restart, rebuild, restore) until a manual clearance
  D  no generic reader (or its SQL) can fetch archive rows around the verification gate
  E  malformed timestamps are rejected (never read as valid); malformed metadata does not stop valid, aligned weather values"""
import copy, gzip, json, re, shutil, sqlite3, unittest
from pathlib import Path
from tests.test_stage4 import HOURS, ROOT, VAR, Project, assess_script
from pgforecast import archivesrc as AR, archivestore as AS, sourcetables as ST


class Base(Project):
    def setUp(self):
        super().setUp(); self.hist("2026-11-25T0241Z.json.gz"); self.p1, self.rec1 = self.v12(2); self.p3, self.r3 = self.v3(); self.p3b, self.r3b = self.v3()
        self.sidh = "hist:2026-11-25T0241Z.json.gz"; self.sid1 = "v2:" + self.rec1["archive_time_utc"]; self.sid3 = "v3:" + self.r3["archive_id"]; self.sid3b = "v3:" + self.r3b["archive_id"]
        self.build()
    def assessed(self): assess_script(self.out); ST.forget_freshness(); self.status()          # the freshness check is made once per process (as in a real run): prime it so later file changes are seen by the gate
    def tamper(self, path, fn): a = json.loads(path.read_text()); fn(a); path.write_text(json.dumps(a))
    def ids(self): return set(self.active()["source_id"])
    def state_path(self): return self.out / "stage2" / "monitoring" / "state.json"


# ------------------------------------------------------------------ A
class A_MissingRecords(Base):
    def setUp(self): super().setUp(); self.status()
    def test_a1_no_assessment_and_no_state_yet_means_stage_sources_are_not_served(self):
        s = self.status(); self.assertTrue(s[self.sidh]["active"])
        for sid in (self.sid1, self.sid3, self.sid3b): self.assertEqual(s[sid]["status"], "verification_record_missing", sid)
        self.assertEqual(self.ids(), {self.sidh})                                               # the historical source is unrelated and stays active
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", (self.sid3,)).fetchone()[0] > 0, True)      # retained, not discarded

    def test_a2_assessed_sources_are_active_and_one_missing_assessment_blocks_only_that_source(self):
        self.assessed(); self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3, self.sid3b})
        self.stem_assessment(self.p3).unlink()
        s = self.status(); self.assertEqual(s[self.sid3]["status"], "verification_record_missing"); self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3b})

    def test_a3_missing_monitoring_state_blocks_every_stage_source_but_not_historical_files(self):
        self.assessed(); self.state_path().unlink()
        s = self.status(); self.assertEqual({s[x]["status"] for x in (self.sid1, self.sid3, self.sid3b)}, {"verification_record_missing"}); self.assertEqual(self.ids(), {self.sidh})
        self.assessed(); self.assertEqual(len(self.ids()), 4)                                  # the next assessment run writes the records: evidence now exists, nothing else was needed

    def test_a4_an_assessment_without_a_source_checksum_is_not_sufficient_evidence(self):
        self.assessed(); self.tamper(self.stem_assessment(self.p3), lambda a: a["source"].pop("sha256"))
        self.assertEqual(self.status()[self.sid3]["status"], "verification_record_missing")


# ------------------------------------------------------------------ B
class B_ChecksumAndIdentity(Base):
    def setUp(self): super().setUp(); self.assessed()

    def test_b1_assessment_checksum_disagreement_blocks_that_source_only(self):
        self.tamper(self.stem_assessment(self.p3), lambda a: a["source"].update(sha256="0" * 64))
        self.assertEqual(self.status()[self.sid3]["status"], "checksum_disagreement"); self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3b})

    def test_b2_assessment_identity_disagreement_blocks(self):
        self.tamper(self.stem_assessment(self.p3), lambda a: a["source"].update(archive_id="00000000-0000-4000-8000-000000000000"))
        self.assertEqual(self.status()[self.sid3]["status"], "identity_disagreement")
        self.tamper(self.stem_assessment(self.p1), lambda a: a["source"].update(archive_time_utc="2001-01-01T00:00:00.000000Z"))
        self.assertEqual(self.status()[self.sid1]["status"], "identity_disagreement"); self.assertEqual(self.ids(), {self.sidh, self.sid3b})

    def test_b3_import_evidence_that_agrees_with_a_changed_file_is_not_enough(self):
        raw = self.p1.read_bytes(); self.p1.write_bytes(raw[:-3] + b"xyz")                                             # the file changed (same size)
        c = self.con(); c.execute("UPDATE src_forecast_archive_sources SET sha256=?, size=? WHERE source_id=?", (AR.sha256_file(self.p1), self.p1.stat().st_size, self.sid1)); c.commit(); c.close()
        self.assertIn(self.status()[self.sid1]["status"], ("checksum_disagreement", "source_failed_verification")); self.assertNotIn(self.sid1, self.ids())      # round 3: the archive's own content is read too, so this is caught earlier

    def test_b4_assessment_file_name_disagreement_blocks(self):
        self.tamper(self.stem_assessment(self.p3b), lambda a: a["source"].update(file="somebody-else.json.gz"))
        self.assertEqual(self.status()[self.sid3b]["status"], "identity_disagreement")


# ------------------------------------------------------------------ C
class C_NoAutomaticReinstatement(Base):
    def setUp(self): super().setUp(); self.assessed()

    def restart(self): ST.forget_freshness(); return self.status()

    def test_c1_corrupted_then_restored_byte_for_byte_stays_blocked_across_reads_restarts_and_rebuilds(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); self.assertEqual(self.status()[self.sid3]["status"], "source_changed")
        self.p3.write_bytes(data); AS.read_verified(self.p3)                                                              # the original verifies again ...
        s = self.status(); self.assertFalse(s[self.sid3]["active"], s[self.sid3]); self.assertNotIn(self.sid3, self.ids())
        self.assertFalse(self.restart()[self.sid3]["active"])
        self.build(rebuild=True); self.assertFalse(self.status()[self.sid3]["active"]); self.assertNotIn(self.sid3, self.ids()); self.assertIn(self.sid3b, self.ids())
        self.assertGreater(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", (self.sid3,)).fetchone()[0], 0)

    def test_c2_missing_then_restored_stays_blocked(self):
        data = self.p1.read_bytes(); self.p1.unlink(); self.assertEqual(self.status()[self.sid1]["status"], "source_missing")
        self.p1.write_bytes(data); self.assertFalse(self.status()[self.sid1]["active"]); self.assertFalse(self.restart()[self.sid1]["active"]); self.assertNotIn(self.sid1, self.ids())

    def test_c3_a_changed_historical_file_restored_stays_blocked(self):
        f = self.root / "forecast_archive" / "2026-11-25T0241Z.json.gz"; data = f.read_bytes(); f.write_bytes(data[:-3] + b"xyz"); self.assertEqual(self.status()[self.sidh]["status"], "source_changed")
        f.write_bytes(data); self.assertFalse(self.status()[self.sidh]["active"]); self.assertNotIn(self.sidh, self.ids())

    def test_c4_a_block_first_seen_by_the_data_loader_is_also_held(self):
        data = self.p3b.read_bytes(); self.p3b.write_bytes(data[:-3] + b"xyz"); self.assertNotIn(self.sid3b, self.ids())       # first observed through forecast_archive(), not archive_sources()
        self.p3b.write_bytes(data); self.assertNotIn(self.sid3b, self.ids()); self.assertFalse(self.status()[self.sid3b]["active"])

    def test_c5_only_a_manual_clearance_reinstates_and_it_is_recorded(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); self.status(); self.p3.write_bytes(data)
        with self.assertRaises(ValueError): ST.clear_archive_block(self.sid3, "  ", root=self.root)                       # a reason is required
        with self.assertRaises(ValueError): ST.clear_archive_block(self.sid3b, "not blocked", root=self.root)               # nothing to clear
        with self.assertRaises(ValueError): ST.clear_archive_block("v3:unknown", "x", root=self.root)
        self.assertNotIn(self.sid3, self.ids())
        ST.clear_archive_block(self.sid3, "checked by hand against the collector log", root=self.root); ST.forget_freshness()
        self.assertIn(self.sid3, self.ids()); b = [x for x in ST.archive_blocks(self.root) if x["source_id"] == self.sid3]; self.assertEqual(len(b), 1)
        self.assertEqual(b[0]["status"], "source_changed"); self.assertTrue(b[0]["cleared_utc"]); self.assertIn("by hand", b[0]["cleared_note"])
        self.p3.write_bytes(data[:-3] + b"xyz"); self.assertNotIn(self.sid3, self.ids())                                      # a later change is a new block ...
        self.p3.write_bytes(data); self.assertNotIn(self.sid3, self.ids()); self.assertEqual(len([x for x in ST.archive_blocks(self.root) if x["source_id"] == self.sid3]), 2)   # ... held again

    def test_c6_clearing_does_not_override_the_stage2_flag(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); self.status(); rc, _ = assess_script(self.out); self.assertEqual(rc, 2)         # Stage 2 flags and quarantines it
        q = list((self.out / "stage3" / "quarantine").rglob(self.p3.name + ".sha256")); self.p3.write_bytes(data); shutil.copy(q[0], self.p3.with_name(self.p3.name + ".sha256"))
        ST.clear_archive_block(self.sid3, "manual", root=self.root); self.assertEqual(self.status()[self.sid3]["status"], "stage2_flagged"); self.assertNotIn(self.sid3, self.ids())

    def test_c7_a_missing_record_is_not_a_held_block(self):                                                                  # it is an evidence gap, not an adverse observation
        self.stem_assessment(self.p3).unlink(); self.assertEqual(self.status()[self.sid3]["status"], "verification_record_missing"); self.assessed()
        self.assertTrue(self.status()[self.sid3]["active"]); self.assertEqual(ST.archive_blocks(self.root), [])


# ------------------------------------------------------------------ D
class D_NoBypass(Base):
    def setUp(self): super().setUp(); self.assessed(); self.p3.write_bytes(self.p3.read_bytes()[:-3] + b"xyz"); self.status()          # one blocked source with rows in the table

    SQL = ["SELECT count(*) FROM src_forecast_archive", "select * from SRC_FORECAST_ARCHIVE", 'SELECT * FROM "src_forecast_archive"', "SELECT * FROM [src_forecast_archive]", "SELECT * FROM `src_forecast_archive`",
           "SELECT * FROM src_forecast_archive_sources", "SELECT * FROM src_forecast_archive_blocks", "SELECT a.* FROM src_meta m JOIN src_forecast_archive a ON 1=1",
           "SELECT (SELECT count(*) FROM src_forecast_archive)", "SELECT * FROM main.src_forecast_archive"]

    def test_d1_generic_readers_refuse_every_way_of_naming_the_archive_tables(self):
        for sql in self.SQL:
            for tables in ([], ["src_meta"]):
                with self.subTest(sql=sql, tables=tables):
                    with self.assertRaises(ValueError): ST.read_rows(tables, sql, root=self.root)
                    with self.assertRaises(ValueError): ST.read_frame(tables, sql, root=self.root)

    def test_d2_the_blocked_rows_cannot_be_fetched_with_the_old_trick(self):
        blocked = self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", (self.sid3,)).fetchone()[0]; self.assertGreater(blocked, 0)
        for fn in (lambda: ST.read_rows([], "SELECT * FROM src_forecast_archive WHERE source_id=?", (self.sid3,), root=self.root), lambda: ST.read_frame([], "SELECT * FROM src_forecast_archive", root=self.root)):
            with self.assertRaises(ValueError): fn()
        self.assertNotIn(self.sid3, self.ids())

    def test_d3_other_queries_still_work(self):
        self.assertEqual(ST.read_rows([], "SELECT count(*) FROM src_meta", root=self.root)[0][0] >= 1, True)
        self.assertEqual(len(ST.read_frame([], "SELECT table_name FROM src_meta", root=self.root)) >= 1, True)

    def test_d4_audit_no_other_application_code_touches_the_archive_tables_or_opens_the_database_directly(self):
        allowed = {"src/pgforecast/sourcetables.py", "src/pgforecast/archivesrc.py", "src/pgforecast/timegate.py", "src/pgforecast/coverage_register.py"}          # the last two only name it in text
        hits, direct = [], []
        for base in ("src", "scripts"):
            for f in sorted((ROOT / base).rglob("*.py")):
                t = f.read_text(); rel = str(f.relative_to(ROOT))
                if re.search(r"src_forecast_archive", t, re.I) and rel not in allowed: hits.append(rel)
                if re.search(r"source_tables\.sqlite|\bDB_NAME\b|Paths\([^)]*\)\.db\b", t) and "sqlite3.connect" in t and rel != "src/pgforecast/sourcetables.py": direct.append(rel)
        self.assertEqual(hits, [], "a consumer names the archive table outside the gated loader")
        for rel in direct: self.assertNotIn("src_forecast_archive", (ROOT / rel).read_text(), rel)       # direct connections exist (scripts/rules_build.py reads src_obs_ffwx_raw only); none touches the archive
        code = (ROOT / "src/pgforecast/timegate.py").read_text(); self.assertNotIn("sqlite3", code)

    def test_d5_the_only_function_that_returns_archive_rows_is_the_gated_loader(self):
        src = (ROOT / "src/pgforecast/sourcetables.py").read_text()
        for m in re.finditer(r"^def (\w+)\(", src, re.M):
            name = m.group(1); body = src[m.end(): src.find("\ndef ", m.end()) if src.find("\ndef ", m.end()) > 0 else None]
            if re.search(r"FROM (src_forecast_archive)\b|FROM src_forecast_archive a", body) and name not in ("forecast_archive", "verify", "build_forecast_archive", "_hold_blocks", "archive_blocks", "clear_archive_block", "archive_sources"):
                self.fail(f"{name} reads the archive table outside the gate")


# ------------------------------------------------------------------ E
BAD_STAMPS = [("date only", "2026-12-06"), ("no zone", "2026-12-06T00:00"), ("no zone seconds", "2026-12-06T00:00:00"), ("basic format", "20261206T0000Z"), ("space separator", "2026-12-06 00:00Z"),
              ("word", "tomorrow"), ("empty", ""), ("blank", "   "), ("number", 5), ("list", ["2026-12-06T00:00Z"]), ("trailing text", "2026-12-06T00:00Z junk"), ("bad month", "2026-13-06T00:00Z"),
              ("hour 24", "2026-12-06T24:00Z"), ("year only", "2026")]


class E_Metadata(Base):
    RUN = {"run_init_utc": "2026-11-24T18:00Z", "available_utc": "2026-11-25T00:12Z", "status": "newest"}

    def test_e0_the_strict_reader_accepts_what_the_collectors_write_and_respects_explicit_offsets(self):
        ok = {"2026-11-24T18:00Z": "2026-11-24T18:00:00Z", "2026-11-28T02:58:16Z": "2026-11-28T02:58:16Z", "2026-11-28T02:58:16.614093+00:00": "2026-11-28T02:58:16Z", "2026-11-28T12:58:16+10:00": "2026-11-28T02:58:16Z"}
        for s, want in ok.items(): self.assertEqual(AR.safe_stamp(s), (want, None), s)
        self.assertEqual(AR.precise_stamp("2026-12-06T08:46:01.000007Z"), ("2026-12-06T08:46:01.000007Z", None))
        for label, s in BAD_STAMPS:
            with self.subTest(label): v, p = AR.safe_stamp(s); self.assertIsNone(v); self.assertTrue(p or s is None, (s, v)); self.assertIsNone(AR.precise_stamp(s)[0])

    def test_e1_malformed_reported_times_in_original_files_become_null_and_weather_is_kept(self):
        good = self.hist("g.json.gz", runs={"ncep_gfs025": self.RUN}); self.build(); base = self.active(); b = base[base["source_id"] == "hist:g.json.gz"]
        self.assertEqual(len(b), 6); self.assertEqual(b["reported_issue_time_utc"].notna().sum(), 1)                         # control: 6 hours kept; only the hour at/after the run carries it
        for i, (label, bad) in enumerate(BAD_STAMPS):
            with self.subTest(label):
                self.hist(f"m{i}.json.gz", runs={"ncep_gfs025": {"run_init_utc": bad, "available_utc": bad, "status": "newest"}}); self.assertEqual(self.build(), {"archive": []})
                m = self.active(); m = m[m["source_id"] == f"hist:m{i}.json.gz"]
                self.assertEqual(list(m[VAR]), list(b[VAR])); self.assertEqual(len(m), 6)                                        # every valid weather value ingested
                self.assertTrue(m["reported_issue_time_utc"].isna().all()); self.assertTrue(m["reported_available_utc"].isna().all()); self.assertTrue(m["issue_time_utc"].isna().all())
                self.assertIn("reported_init_", m["flags"].iloc[0])                                                              # flagged, original left as the file has it

    def test_e2_malformed_request_start_in_an_original_file_is_null_not_utc(self):
        for i, (label, bad) in enumerate(BAD_STAMPS):
            with self.subTest(label):
                self.hist(f"f{i}.json.gz", fetched=bad); self.assertEqual(self.build(), {"archive": []}); m = self.active(); m = m[m["source_id"] == f"hist:f{i}.json.gz"]
                self.assertEqual(len(m), 6); self.assertTrue(m["request_start_utc"].isna().all()); self.assertIn("fetched_utc_", m["flags"].iloc[0])
                self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=? AND retrieved_at_utc IS NOT NULL", (f"hist:f{i}.json.gz",)).fetchone()[0], 0)

    def stage_rows(self, mutate):
        meta, rec = AR.identify("v3", self.p3); rec = copy.deepcopy(rec); mutate(rec); return AR.read_stage(rec, meta, True)[0]

    def test_e3_malformed_stage_timestamps_are_null_and_flagged_and_the_aligned_values_are_unchanged(self):
        base = self.stage_rows(lambda r: None); self.assertGreater(len(base), 0); key = lambda rows: sorted((r["point_key"], r["model"], r["valid_time_utc"], json.dumps(r["values"], sort_keys=True)) for r in rows)
        for field in ("confirmed_issue_time_utc", "reported_init_time.utc", "reported_availability_time.utc", "request_start_utc", "response_complete_utc"):
            for label, bad in BAD_STAMPS:
                def mut(rec, field=field, bad=bad):
                    ts = rec["models"]["gfs_seamless"]["timestamps"]
                    if "." in field: a, b = field.split("."); ts[a][b] = bad
                    else: ts[field] = bad
                with self.subTest(field=field, label=label):
                    rows = self.stage_rows(mut); self.assertEqual(key(rows), key(base))                                          # same rows, same values, same alignment
                    g = [r for r in rows if r["model"] == "gfs_seamless"]
                    if field == "confirmed_issue_time_utc": self.assertTrue(all(r["issue_time_utc"] is None for r in g)); self.assertIn("confirmed_issue_malformed", g[0]["flags"])
                    if field == "reported_init_time.utc": self.assertTrue(all(r["reported_issue_time_utc"] is None for r in g))
                    if field == "response_complete_utc": self.assertTrue(all(r["response_complete_utc"] is None for r in g))
                    if field == "request_start_utc": self.assertTrue(all(r["request_start_utc"] is None for r in g))
                    self.assertTrue(all(r["issue_time_utc"] is None for r in rows if r["model"] != "gfs_seamless"))

    def test_e4_structurally_malformed_metadata_does_not_stop_valid_weather(self):
        base = self.stage_rows(lambda r: None); n = len(base)
        cases = {"timestamps list": lambda r: r["models"]["gfs_seamless"].__setitem__("timestamps", ["x"]), "timestamps text": lambda r: r["models"]["gfs_seamless"].__setitem__("timestamps", "x"),
                 "timestamps null": lambda r: r["models"]["gfs_seamless"].__setitem__("timestamps", None), "init is text": lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("reported_init_time", "2026-12-01T00:00:00Z"),
                 "init is number": lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("reported_init_time", 5), "init is list": lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("reported_init_time", [1]),
                 "availability is text": lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("reported_availability_time", "x"), "confirmed is object": lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("confirmed_issue_time_utc", {"a": 1}),
                 "all removed": lambda r: r["models"]["gfs_seamless"]["timestamps"].clear()}
        for label, mut in cases.items():
            with self.subTest(label):
                rows = self.stage_rows(mut); self.assertEqual(len(rows), n); self.assertTrue(all(r["issue_time_utc"] is None for r in rows))
                self.assertTrue(all(r["values"] for r in rows))

    def test_e5_malformed_original_metadata_shapes_do_not_stop_ingestion(self):
        for i, (label, runs) in enumerate((("run is text", {"ncep_gfs025": "x"}), ("run is list", {"ncep_gfs025": [1]}), ("model_runs is text", "x"), ("model_runs is list", [1]), ("fields are objects", {"ncep_gfs025": {"run_init_utc": {"a": 1}, "available_utc": [], "status": {}}}),
                            ("status unhashable list", {"ncep_gfs025": {"run_init_utc": "2026-11-24T18:00Z", "available_utc": None, "status": ["a"]}}))):
            with self.subTest(label):
                self.hist(f"s{i}.json.gz", runs=runs); self.assertEqual(self.build(), {"archive": []}); m = self.active(); m = m[m["source_id"] == f"hist:s{i}.json.gz"]; self.assertEqual(len(m), 6)

    def test_e6_a_well_formed_confirmed_time_in_the_record_is_still_accepted(self):
        rows = self.stage_rows(lambda r: r["models"]["gfs_seamless"]["timestamps"].__setitem__("confirmed_issue_time_utc", "2026-12-01T06:00:00.000000Z"))
        g = [r for r in rows if r["model"] == "gfs_seamless" and r["issue_time_utc"]]; self.assertGreater(len(g), 0); self.assertEqual({r["issue_time_utc"] for r in g}, {"2026-12-01T06:00:00Z"})


if __name__ == "__main__":
    unittest.main()
