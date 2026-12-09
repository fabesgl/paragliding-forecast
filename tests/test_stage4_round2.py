"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage4_round2 -v
Collection-integrity Stage 4, independent-verification ROUND 2 corrections (approved by Fabian 2026-12-09). Each defect was reproduced on the round-1 code first (the failing list is in the
verification report); the same tests pass after the corrections. Simulated in temporary folders, no network, the real archives are not touched.
  F  incomplete monitoring records must not leave data active (entry removed, checksum changed, malformed entry)
  G  persistent suspensions: the block record lives OUTSIDE the rebuildable database, survives rebuilds, restarts and file restoration, keeps initial-import failures, fails closed
  H  malformed timestamp metadata: never an exception, flagged and unknown, valid weather values kept"""
import copy, json, os, sqlite3, unittest
from unittest import mock
from tests.test_stage4 import VAR, assess_script
from tests.test_stage4_corrections import Base
from tests.test_rawalign import record, entries, NOW
from pgforecast import archivesrc as AR, archivestore as AS, covmonitor as CM, rawalign as AL, sourcetables as ST


class F_MonitoringEntry(Base):
    def setUp(self): super().setUp(); self.assessed()
    def state(self): return json.loads(self.state_path().read_text())
    def put(self, st): self.state_path().write_text(json.dumps(st))
    def edit(self, fn): st = self.state(); fn(st); self.put(st)

    def test_f1_removed_entry_blocks_that_archive_only(self):
        self.edit(lambda st: st["archives"].pop(self.r3["archive_id"])); s = self.status()
        self.assertEqual(s[self.sid3]["status"], "verification_record_missing"); self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3b})
        self.assertGreater(len(self.active().query("source_id == @self.sid3b")), 0)
    def test_f1b_removed_entry_of_a_version_2_archive_blocks_it(self):
        self.edit(lambda st: st["archives"].pop(self.rec1["archive_time_utc"])); self.assertEqual(self.status()[self.sid1]["status"], "verification_record_missing"); self.assertNotIn(self.sid1, self.ids())
    def test_f2_a_missing_entry_is_regenerated_by_the_next_assessment_run_not_by_hand(self):
        self.edit(lambda st: st["archives"].pop(self.r3["archive_id"])); self.assertNotIn(self.sid3, self.ids()); self.assessed(); self.assertIn(self.sid3, self.ids()); self.assertEqual(ST.archive_blocks(self.root), [])
    def test_f3_changed_recorded_checksum_blocks_and_is_held(self):
        self.edit(lambda st: st["archives"][self.r3["archive_id"]].update(source_sha256="0" * 64)); self.assertEqual(self.status()[self.sid3]["status"], "checksum_disagreement")
        self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3b}); self.assessed(); self.assertNotIn(self.sid3, self.ids())          # re-assessing rewrites the entry, the held block remains
        self.assertEqual([b["source_id"] for b in ST.archive_blocks(self.root)], [self.sid3])
    def test_f4_malformed_entries_block(self):
        bad = {"not an object": "x", "list": [1], "no checksum": lambda e: e.pop("source_sha256"), "checksum not hex": lambda e: e.update(source_sha256="zz"), "checksum is a number": lambda e: e.update(source_sha256=5),
               "wrong identity": lambda e: e.update(archive_id="other"), "no identity": lambda e: e.pop("archive_id"), "no models": lambda e: e.pop("models"), "models is a list": lambda e: e.update(models=[])}
        for label, how in bad.items():
            with self.subTest(label):
                self.assessed()
                def mut(st, how=how):
                    k = self.r3["archive_id"]
                    if callable(how): how(st["archives"][k])
                    else: st["archives"][k] = how
                st = self.state(); mut(st); self.put(st); ST.forget_freshness(); s = self.status()
                self.assertFalse(s[self.sid3]["active"], label); self.assertIn(s[self.sid3]["status"], ("checksum_disagreement", "verification_record_missing")); self.assertIn(self.sid3b, self.ids())
                self.state_path().unlink(); self.assessed(); ST.clear_archive_block(self.sid3, "test reset", root=self.root) if self.sid3 in {b["source_id"] for b in ST.archive_blocks(self.root) if not b["cleared_utc"]} else None
    def test_f5_state_with_unexpected_shape_blocks_every_archive_source(self):
        for label, how in {"archives is a list": lambda st: st.update(archives=[]), "suspended is a list": lambda st: st.update(suspended=[])}.items():
            with self.subTest(label):
                good = self.state_path().read_text(); self.edit(how); s = self.status()
                self.assertEqual({s[x]["status"] for x in (self.sid1, self.sid3, self.sid3b)}, {"monitoring_state_unreadable"}); self.assertTrue(s[self.sidh]["active"])
                self.state_path().write_text(good); ST.forget_freshness()
    def test_f6_a_collection_with_no_coverage_day_is_not_served_round_3(self):         # round 3 removed the exception: complete evidence is required (it has no monitoring entry, so it waits for a decision)
        p, rec = self.v12(2, mut=lambda r: r["coverage"].update(first_local_day=None)); self.build(); sid = "v2:" + rec["archive_time_utc"]; self.assessed()
        self.assertNotIn(rec["archive_time_utc"], self.state()["archives"]); self.assertEqual(self.status()[sid]["status"], "verification_record_missing"); self.assertNotIn(sid, self.ids())
        self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3, self.sid3b})                    # everything else is unaffected


class G_PersistentSuspension(Base):
    def setUp(self): super().setUp(); self.assessed()
    def block_file(self): return AR.blocks_path(self.out)
    def corrupt_and_restore(self, path):
        data = path.read_bytes(); path.write_bytes(data[:-3] + b"xyz"); self.status(); path.write_bytes(data)

    def test_g1_the_block_is_stored_outside_the_source_database(self):
        self.corrupt_and_restore(self.p3); self.assertTrue(self.block_file().exists()); self.assertEqual([b["source_id"] for b in json.loads(self.block_file().read_text())["blocks"]], [self.sid3])
        self.assertEqual(self.con().execute("SELECT count(*) FROM sqlite_master WHERE name LIKE '%blocks%'").fetchone()[0], 0)

    def test_g2_database_deleted_and_rebuilt_after_restoring_the_file_stays_blocked(self):
        self.corrupt_and_restore(self.p3); (self.root / "data" / ST.DB_NAME).unlink(); self.build(); self.assessed()
        self.assertNotIn(self.sid3, self.ids()); self.assertEqual(self.status()[self.sid3]["status"], "blocked_until_cleared"); self.assertIn(self.sid3b, self.ids())
    def test_g3_manual_rebuild_restart_and_repeated_assessment_stay_blocked(self):
        self.corrupt_and_restore(self.p3); self.build(rebuild=True); self.assessed(); self.assessed(); ST.forget_freshness(); self.assertNotIn(self.sid3, self.ids())
    def test_g4_the_whole_sequence_corrupt_suspend_restore_rebuild(self):                 # the reviewer's sequence: Stage 2 suspends it, the file is restored, the database is rebuilt
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); rc, _ = assess_script(self.out); self.assertEqual(rc, 2); self.status()
        q = list((self.out / "stage3" / "quarantine").rglob(self.p3.name + ".sha256")); self.p3.write_bytes(data)
        import shutil; shutil.copy(q[0], self.p3.with_name(self.p3.name + ".sha256")); (self.root / "data" / ST.DB_NAME).unlink(); self.build(); self.assessed(); self.assertNotIn(self.sid3, self.ids()); self.assertEqual(len(self.ids() - {self.sid3}), 3)

    def test_g5_a_verification_failure_at_the_initial_import_is_remembered(self):
        p, r = self.v3(); data = p.read_bytes(); sid = "v3:" + r["archive_id"]; p.write_bytes(data + b"x"); self.build()          # different size: the builder looks at it, verification fails, no id can be read
        self.assertNotIn(sid, self.status()); self.assertEqual([b["source_id"] for b in json.loads(self.block_file().read_text())["blocks"]], ["file:" + p.name])
        p.write_bytes(data); self.build(); self.assessed(); self.assertNotIn(sid, self.ids())
        self.assertEqual(self.status()[sid]["status"], "blocked_until_cleared")                                                          # imported (retained) but never served
        (self.root / "data" / ST.DB_NAME).unlink(); self.build(); self.assessed(); self.assertNotIn(sid, self.ids())
    def test_g6_only_a_manual_clearance_reinstates_it(self):
        self.corrupt_and_restore(self.p3); (self.root / "data" / ST.DB_NAME).unlink(); self.build(); self.assessed(); self.assertNotIn(self.sid3, self.ids())
        ST.clear_archive_block(self.sid3, "checked by hand", root=self.root); ST.forget_freshness(); self.assertIn(self.sid3, self.ids())
        b = ST.archive_blocks(self.root); self.assertEqual(len(b), 1); self.assertTrue(b[0]["cleared_utc"])
        p, r = self.v3(); data = p.read_bytes(); p.write_bytes(data + b"x"); self.build(); p.write_bytes(data); self.build(); self.assessed(); sid = "v3:" + r["archive_id"]
        ST.clear_archive_block("file:" + p.name, "second look", root=self.root); ST.forget_freshness(); self.assertIn(sid, self.ids())

    def test_g7_unreadable_block_record_fails_closed_and_is_never_overwritten(self):
        self.corrupt_and_restore(self.p3)
        for label, junk in {"not json": b"{not json", "wrong version": b'{"blocks_version": 9, "blocks": []}', "blocks not a list": b'{"blocks_version": 1, "blocks": {}}',
                            "malformed entry": b'{"blocks_version": 1, "blocks": [{"source_id": 5}]}'}.items():
            with self.subTest(label):
                good = self.block_file().read_bytes(); self.block_file().write_bytes(junk); ST.forget_freshness(); s = self.status()
                self.assertEqual({x["status"] for x in s.values()}, {"block_record_unreadable"}); self.assertEqual(len(self.active()), 0)
                with self.assertRaises(OSError): ST.archive_blocks(self.root)
                with self.assertRaises(OSError): AR.record_blocks(self.out, [("x", "source_changed", "y", "2026-01-01T00:00:00Z")])
                self.assertEqual(self.block_file().read_bytes(), junk); self.block_file().write_bytes(good)                               # never overwritten; repaired by hand
        ST.forget_freshness(); self.assertNotIn(self.sid3, self.ids()); self.assertIn(self.sid3b, self.ids())
    def test_g8_when_the_record_cannot_be_rewritten_the_journal_still_holds_the_block(self):
        data = self.p3b.read_bytes(); self.p3b.write_bytes(data[:-3] + b"xyz")
        with mock.patch.object(CM, "write_state", side_effect=OSError("disk full")): s = self.status()
        self.assertEqual(s[self.sid3b]["status"], "source_changed"); self.assertTrue(AR.journal_path(self.out).exists())
        self.p3b.write_bytes(data); s = self.status(); self.assertEqual(s[self.sid3b]["status"], "blocked_until_cleared"); self.assertNotIn(self.sid3b, self.ids()); self.assertEqual([b["source_id"] for b in ST.archive_blocks(self.root)], [self.sid3b])
    def test_g9_an_interrupted_write_leaves_the_previous_record_intact(self):
        self.corrupt_and_restore(self.p3); before = self.block_file().read_bytes()
        data = self.p3b.read_bytes(); self.p3b.write_bytes(data[:-3] + b"xyz")
        with mock.patch("os.replace", side_effect=OSError("killed")): self.status()
        self.assertEqual(self.block_file().read_bytes(), before); self.assertEqual([p.name for p in self.block_file().parent.glob(".*.part")], [])
        self.p3b.write_bytes(data); ST.forget_freshness(); self.status(); self.p3b.write_bytes(data[:-3] + b"xyz"); self.status(); self.p3b.write_bytes(data); self.assertNotIn(self.sid3b, self.ids())
    def test_g10_round_1_database_blocks_are_moved_to_the_record_once(self):
        c = self.con(); c.execute("CREATE TABLE src_forecast_archive_blocks (id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL, status TEXT NOT NULL, reason TEXT, detected_utc TEXT NOT NULL, cleared_utc TEXT, cleared_note TEXT)")
        c.execute("INSERT INTO src_forecast_archive_blocks (source_id, status, reason, detected_utc) VALUES (?,?,?,?)", (self.sid3b, "source_changed", "old", "2026-12-08T00:00:00Z")); c.commit(); c.close()
        ST.forget_freshness(); self.assertNotIn(self.sid3b, self.ids()); self.assertEqual(self.con().execute("SELECT count(*) FROM sqlite_master WHERE name='src_forecast_archive_blocks'").fetchone()[0], 0)
        self.assertEqual([b["source_id"] for b in ST.archive_blocks(self.root)], [self.sid3b])
    def test_g11_unaffected_archives_and_the_stage2_suspension_keep_working(self):
        data = self.p3.read_bytes(); self.p3.write_bytes(data[:-3] + b"xyz"); rc, _ = assess_script(self.out); self.assertEqual(rc, 2); self.build()
        self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3b}); self.assertIn(self.r3["archive_id"], json.loads(self.state_path().read_text()).get("suspended", {}))      # Stage 2's own suspension is untouched


class H_TimestampMetadata(Base):
    BAD = [None, "", "garbage", 5, ["x"], {"a": 1}, "2026-13-45T00:00Z", "2026-12-06", "2026-12-06T24:00Z", True]

    def paths(self, o, p=()):
        if isinstance(o, dict):
            for k, v in o.items(): yield from self.paths(v, p + (k,))
        elif isinstance(o, str) and any(w in "".join(p) for w in ("utc", "time", "day")): yield p

    def test_h1_no_timestamp_field_of_a_stage_record_raises_in_the_source_reader_and_the_values_stay(self):
        rec = record(lambda m, cov: entries(m, cov, v2=True), now=NOW, version=2); meta = {"source_id": "x", "archive_file": "x", "schema_version": 2}
        base, _ = AR.read_stage(rec, meta, False); key = lambda rows: sorted((r["point_key"], r["model"], r["valid_time_utc"], json.dumps(r["values"], sort_keys=True)) for r in rows)
        ps = sorted(self.paths(rec)); self.assertGreater(len(ps), 30); n = 0
        for p in ps:
            if p == ("archive_time_utc",) or p[-1] in ("first_local_day", "last_local_day", "start_utc", "end_utc_exclusive"): continue      # identity, coverage-day and requested-window fields: separate tests below
            for b in self.BAD:
                r = copy.deepcopy(rec); o = r
                for k in p[:-1]: o = o[k]
                o[p[-1]] = b; rows, _ = AR.read_stage(r, meta, False); n += 1
                self.assertEqual(key(rows), key(base), (p, b))
        self.assertGreater(n, 300)
    def test_h2_malformed_coverage_days_do_not_change_the_rows(self):
        rec = record(lambda m, cov: entries(m, cov, v2=True), now=NOW, version=2); meta = {"source_id": "x", "archive_file": "x", "schema_version": 2}; base, _ = AR.read_stage(rec, meta, False)
        for b in self.BAD:
            r = copy.deepcopy(rec); r["coverage"]["first_local_day"] = b; rows, _ = AR.read_stage(r, meta, False); self.assertEqual(len(rows), len(base), b)
    def test_h2b_a_malformed_requested_window_fails_closed_without_raising(self):       # rawalign (Stage 2, unchanged): without the requested hour grid nothing can be classified, so no values are aligned
        rec = record(lambda m, cov: entries(m, cov, v2=True), now=NOW, version=2); meta = {"source_id": "x", "archive_file": "x", "schema_version": 2}
        for b in (None, "", "garbage", 5):
            r = copy.deepcopy(rec); r["coverage"]["start_utc"] = b; rows, res = AR.read_stage(r, meta, False); self.assertEqual(rows, [])
    def test_h3_end_to_end_a_version_2_archive_with_malformed_times_is_imported_flagged_and_keeps_its_weather(self):
        good = self.active().query("source_id == @self.sid1"); self.assertEqual(len(good), 0)           # (not assessed yet in this Base: nothing served)
        def bad(r):
            for m in r["models"].values():
                t = m["timestamps"]; t["request_start_utc"] = "garbage"; t["response_complete_utc"] = 5; t["reported_init_time"]["utc"] = "2026-12-06"; t["reported_availability_time"] = ["x"]; t["confirmed_issue_time_utc"] = "tomorrow"
        p, rec = self.v12(2, mut=bad); sid = "v2:" + rec["archive_time_utc"]; self.assertEqual(self.build(), {"archive": []}); self.assessed(); a = self.active().query("source_id == @sid"); b = self.active().query("source_id == @self.sid1")
        self.assertEqual(len(a), len(b)); self.assertEqual(list(a[VAR]), list(b[VAR])); self.assertTrue(a["request_start_utc"].isna().all() and a["response_complete_utc"].isna().all() and a["issue_time_utc"].isna().all())
        for flag in ("request_start_malformed", "response_complete_malformed", "reported_init_malformed", "reported_available_malformed", "confirmed_issue_malformed"): self.assertIn(flag, a["flags"].iloc[0])
    def test_h4_malformed_original_file_metadata_never_raises_and_keeps_the_values(self):
        for i, bad in enumerate(self.BAD):
            self.hist(f"z{i}.json.gz", fetched=bad, runs={"ncep_gfs025": {"run_init_utc": bad, "available_utc": bad, "status": bad if isinstance(bad, (str, type(None))) else "x"}})
        self.assertEqual(self.build(), {"archive": []}); a = self.active()
        for i in range(len(self.BAD)): self.assertEqual(len(a[a["source_id"] == f"hist:z{i}.json.gz"]), 6, i)


if __name__ == "__main__":
    unittest.main()
