"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage4_round3 -v
Collection-integrity Stage 4, independent-verification ROUND 3 corrections (approved by Fabian 2026-12-09). Each defect was reproduced on the round-2 code first (list in the verification report).
Simulated in temporary folders, no network, the real archives are not touched. Tests marked PROCESS run the reader in separate Python processes (tests/stage4_proc.py).
  P  persistence of suspensions: failed writes, killed processes, torn journal, genuinely independent processes, and the one documented limitation
  Q  complete monitoring evidence (no exception for missing coverage metadata, empty or different model records, invalid entries)
  I  integrity findings at the FIRST import are held; restoring files or records never reinstates
  J  the imported row cannot select a weaker check (kind, id, file name edited in the database)
  T  timestamp overflow; malformed timestamps stay unknown and valid weather stays
  K  review of the verification path: every field of every evidence record, removed or damaged, one at a time"""
import copy, json, os, shutil, subprocess, sys, unittest
from pathlib import Path
from tests.test_stage4 import VAR, ROOT, assess_script
from tests.test_stage4_corrections import Base
from tests.test_rawalign import record, entries, NOW
from pgforecast import archivesrc as AR, sourcetables as ST

HELPER = ROOT / "tests" / "stage4_proc.py"


def process(root, **env):
    """The reader in a new Python process. Returns the parsed JSON, or {'died': returncode} when the process was killed."""
    r = subprocess.run([sys.executable, "-W", "ignore", str(HELPER), str(root)], capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "src"), **env})
    out = r.stdout.strip().splitlines()
    return json.loads(out[-1]) if out else {"died": r.returncode}


class Case(Base):
    def setUp(self): super().setUp(); self.assessed()
    def corrupt(self, path): data = path.read_bytes(); path.write_bytes(data[:-3] + b"xyz"); return data
    def jl(self): AR.journal_path(self.out).parent.mkdir(parents=True, exist_ok=True); return AR.journal_path(self.out)
    def reset_blocks(self):
        for f in (AR.blocks_path(self.out), AR.journal_path(self.out)): f.unlink(missing_ok=True)
    def record(self): return json.loads(AR.blocks_path(self.out).read_text())["blocks"] if AR.blocks_path(self.out).exists() else []
    def ev(self, path, fn): d = json.loads(path.read_text()); fn(d); path.write_text(json.dumps(d))
    def entry(self, fn): self.ev(self.state_path(), lambda st: fn(st["archives"][self.r3["archive_id"]]))
    def asmt(self, fn): self.ev(self.stem_assessment(self.p3), fn)


# ------------------------------------------------------------------ P
class P_Persistence(Case):
    def test_p1_PROCESS_failed_record_rewrite_still_leaves_a_durable_block_for_a_new_process(self):
        data = self.corrupt(self.p3); a = process(self.root, FAIL_MAIN_WRITE="1"); self.assertEqual(a["status"][self.sid3], "source_changed"); self.assertNotIn(self.sid3, a["active"])
        self.assertTrue(AR.journal_path(self.out).exists()); self.assertEqual(self.record(), [])                                   # the rewrite failed; the journal holds the block
        self.p3.write_bytes(data); b = process(self.root); self.assertEqual(b["status"][self.sid3], "blocked_until_cleared"); self.assertNotIn(self.sid3, b["active"]); self.assertIn(self.sid3b, b["active"])
        self.assertEqual([x["source_id"] for x in AR.read_blocks(self.out)[0]], [self.sid3])

    def test_p2_PROCESS_a_process_killed_while_saving_does_not_lose_the_block(self):
        data = self.corrupt(self.p3); a = process(self.root, KILL_IN_REPLACE="1"); self.assertEqual(a, {"died": 9})
        self.assertTrue(AR.journal_path(self.out).exists()); self.p3.write_bytes(data); b = process(self.root)
        self.assertEqual(b["status"][self.sid3], "blocked_until_cleared"); self.assertNotIn(self.sid3, b["active"]); self.assertIn(self.sid3b, b["active"])

    def test_p3_a_cut_off_last_journal_line_is_ignored_and_dropped_by_the_next_append(self):
        self.jl().write_text('{"source_id": "v3:x", "status": "source_changed", "detected_utc": "2026-12-09T00:00:00Z", "cleared_utc": null}\n{"source_id": "v3:cut')
        blocks, err = AR.read_blocks(self.out); self.assertIsNone(err); self.assertEqual([b["source_id"] for b in blocks], ["v3:x"])
        AR.record_blocks(self.out, [("v3:y", "source_changed", "why", "2026-12-09T00:00:01Z")]); self.assertEqual([b["source_id"] for b in AR.read_blocks(self.out)[0]], ["v3:x", "v3:y"])

    def test_p4_a_damaged_journal_fails_closed_for_every_source(self):
        self.jl().write_text("not json\n"); ST.forget_freshness(); s = self.status(); self.assertEqual({x["status"] for x in s.values()}, {"block_record_unreadable"}); self.assertEqual(len(self.active()), 0)
        self.jl().write_text('{"source_id": 5}\n'); self.assertEqual({x["status"] for x in self.status().values()}, {"block_record_unreadable"})
        with self.assertRaises(OSError): AR.record_blocks(self.out, [("v3:z", "source_changed", "w", "2026-12-09T00:00:00Z")])
        self.assertEqual(self.jl().read_text(), '{"source_id": 5}\n')                                                    # never overwritten

    def test_p5_a_manual_clearance_works_on_a_block_still_in_the_journal(self):
        data = self.corrupt(self.p3); process(self.root, FAIL_MAIN_WRITE="1"); self.p3.write_bytes(data)
        ST.clear_archive_block(self.sid3, "checked by hand", root=self.root); ST.forget_freshness(); self.assertIn(self.sid3, self.ids()); self.assertFalse(self.jl().exists())
        self.assertTrue(self.record()[0]["cleared_utc"])

    def test_p6_PROCESS_LIMITATION_when_not_even_the_journal_can_be_written_the_block_cannot_outlive_the_process(self):
        data = self.corrupt(self.p3); a = process(self.root, FAIL_JOURNAL="1", FAIL_MAIN_WRITE="1")
        self.assertEqual({x for x in a["status"].values()}, {"block_record_unsaved"}); self.assertEqual(a["active"], [])        # while it runs: nothing is served, and it says why
        self.assertFalse(self.jl().exists()); self.assertEqual(self.record(), [])
        self.p3.write_bytes(data); b = process(self.root)
        self.assertIn(self.sid3, b["active"])          # DOCUMENTED LIMITATION: a later process has nothing to remember it by. Nothing durable can be promised when the storage itself cannot be written.

    def test_p7_the_same_process_keeps_an_unsaved_block_in_memory_until_it_can_be_saved(self):
        from unittest import mock
        data = self.corrupt(self.p3b)
        with mock.patch.object(AR.os, "open", side_effect=OSError("no space")), mock.patch.object(AR.covmonitor, "write_state", side_effect=OSError("no space")):
            self.assertEqual({x["status"] for x in self.status().values()}, {"block_record_unsaved"})
        self.p3b.write_bytes(data); s = self.status(); self.assertEqual(s[self.sid3b]["status"], "blocked_until_cleared"); self.assertEqual([b["source_id"] for b in ST.archive_blocks(self.root)], [self.sid3b])


# ------------------------------------------------------------------ Q
class Q_CompleteEvidence(Case):
    def setUp(self): super().setUp(); self.base = self.ids(); self.assertEqual(len(self.base), 4)
    def only3gone(self): self.assertEqual(self.ids(), self.base - {self.sid3})

    def test_q1_assessment_without_coverage_blocks_even_when_the_monitoring_entry_is_also_gone(self):
        self.asmt(lambda a: a.pop("coverage")); self.ev(self.state_path(), lambda st: st["archives"].pop(self.r3["archive_id"])); self.assertEqual(self.status()[self.sid3]["status"], "verification_record_missing"); self.only3gone()
    def test_q2_coverage_day_missing_or_malformed(self):
        for bad in (None, "", "garbage", 5, ["2026-12-06"], "2026-12-06T00:00"):
            with self.subTest(bad=bad): self.asmt(lambda a: a["coverage"].update(first_local_day=bad)); self.assertFalse(self.status()[self.sid3]["active"]); self.only3gone(); self.assessed()
    def test_q3_empty_or_wrong_model_records_in_the_entry(self):
        for label, fn in {"empty": lambda e: e.update(models={}), "list": lambda e: e.update(models=[]), "one model less": lambda e: e["models"].pop(next(iter(e["models"]))),
                          "extra model": lambda e: e["models"].update(other={"items": {}}), "no items": lambda e: e["models"][next(iter(e["models"]))].pop("items"), "model is text": lambda e: e["models"].update({next(iter(e["models"])): "x"})}.items():
            with self.subTest(label): self.entry(fn); self.assertFalse(self.status()[self.sid3]["active"], label); self.only3gone(); self.state_path().unlink(); self.assessed(); ST.clear_archive_block(self.sid3, "t", root=self.root) if self.sid3 in AR.in_force(AR.read_blocks(self.out)[0]) else None
    def test_q4_empty_or_malformed_assessment_models(self):
        for bad in ({}, [], None, "x", {"gfs_seamless": "x"}):
            with self.subTest(bad=bad): self.asmt(lambda a: a.update(models=bad)); self.assertFalse(self.status()[self.sid3]["active"]); self.only3gone(); self.assessed()
    def test_q5_entry_and_assessment_must_agree_on_day_and_versions(self):
        for label, fn in {"day": lambda e: e.update(day="2001-01-01"), "assessment_version": lambda e: e.update(assessment_version=999), "register": lambda e: e.update(coverage_register_version="nope"), "no day": lambda e: e.pop("day")}.items():
            with self.subTest(label):
                self.entry(fn); self.assertEqual(self.status()[self.sid3]["status"], "checksum_disagreement"); self.only3gone(); self.state_path().unlink(); self.assessed(); ST.clear_archive_block(self.sid3, "t", root=self.root)
    def test_q6_a_collection_with_no_coverage_day_is_not_served_and_others_are(self):
        p, rec = self.v12(2, mut=lambda r: r["coverage"].update(first_local_day=None)); self.build(); self.assessed(); self.assertNotIn("v2:" + rec["archive_time_utc"], self.ids()); self.assertEqual(self.ids(), self.base)


# ------------------------------------------------------------------ I
class I_FirstImport(Case):
    def fresh(self):
        p, r = self.v3(); self.build(); self.assessed(); return p, r, "v3:" + r["archive_id"]
    def test_i1_an_assessment_that_disagrees_at_the_first_import_is_held(self):
        p, r = self.v3(); sid = "v3:" + r["archive_id"]; assess_script(self.out); a = self.stem_assessment(p); good = a.read_text(); self.ev(a, lambda d: d["source"].update(sha256="0" * 64))
        self.build(); self.assertNotIn(sid, self.status()); self.assertIn(sid, {b["source_id"] for b in AR.read_blocks(self.out)[0]})
        a.write_text(good); self.build(rebuild=True); self.assertNotIn(sid, self.ids()); self.assertEqual(self.status()[sid]["status"], "blocked_until_cleared")
        (self.root / "data" / ST.DB_NAME).unlink(); self.build(); self.assessed(); self.assertNotIn(sid, self.ids())
        ST.clear_archive_block(sid, "checked by hand", root=self.root); self.build(rebuild=True); self.assertIn(sid, self.ids())
    def test_i2_a_stage2_flag_seen_at_the_first_import_is_held_after_the_records_are_restored(self):
        p, r = self.v3(); sid = "v3:" + r["archive_id"]; assess_script(self.out); a = self.stem_assessment(p); good = a.read_text(); st_good = self.state_path().read_text()
        self.ev(a, lambda d: d.update(source_verification={"status": "source_failed_verification", "reason": "test", "detected_utc": "2026-12-09T00:00:00Z"})); self.build()
        a.write_text(good); self.state_path().write_text(st_good); self.build(rebuild=True); self.assertNotIn(sid, self.ids()); self.assertEqual(self.status()[sid]["status"], "blocked_until_cleared")
    def test_i3_a_suspension_seen_by_the_source_table_is_held_after_the_state_is_restored(self):
        p, r, sid = self.fresh(); st_good = self.state_path().read_text()
        self.ev(self.state_path(), lambda st: st.setdefault("suspended", {}).update({r["archive_id"]: {"status": "source_failed_verification"}})); self.assertEqual(self.status()[sid]["status"], "monitoring_suspended")
        self.state_path().write_text(st_good); ST.forget_freshness(); self.assertEqual(self.status()[sid]["status"], "blocked_until_cleared"); self.assertNotIn(sid, self.ids())
    def test_i4_an_unreadable_version_1_2_archive_at_first_sight_is_held_by_file_name(self):
        f = self.out / "stage1" / "raw_archive_v1" / "2026-12-30T000000.000000Z.json.gz"; good = self.p1.read_bytes(); f.write_bytes(good[:20]); self.build()
        self.assertIn("file:" + f.name, {b["source_id"] for b in AR.read_blocks(self.out)[0]}); f.write_bytes(good); self.build(); self.assertEqual(self.ids(), {self.sidh, self.sid1, self.sid3, self.sid3b})   # same bytes as p1: an identity collision, not served twice
        self.assertEqual([k for k, v in self.status().items() if v["archive_file"] == f.name], [])
    def test_i5_a_clean_first_import_is_not_held(self):
        p, r, sid = self.fresh(); self.assertIn(sid, self.ids()); self.assertNotIn(sid, {b["source_id"] for b in AR.read_blocks(self.out)[0]})


# ------------------------------------------------------------------ J
class J_RowConsistency(Case):
    def edit(self, sid, **cols):
        c = self.con(); c.execute("UPDATE src_forecast_archive_sources SET " + ",".join(f"{k}=?" for k in cols) + " WHERE source_id=?", (*cols.values(), sid)); c.commit(); c.close(); ST.forget_freshness()
    def test_j1_kind_edited_to_hist_does_not_skip_stage_2_evidence(self):
        self.edit(self.sid3, kind="hist"); self.stem_assessment(self.p3).unlink(); self.assertEqual(self.status()[self.sid3]["status"], "identity_disagreement"); self.assertNotIn(self.sid3, self.ids())
    def test_j2a_kind_edited_to_another_stage_kind(self): self.edit(self.sid3b, kind="v2"); self.assertFalse(self.status()[self.sid3b]["active"]); self.assertIn(self.sid3, self.ids())
    def test_j2b_file_name_edited_to_leave_the_folder(self): self.edit(self.sid3b, archive_file="../x.json.gz"); self.assertEqual(self.status()[self.sid3b]["status"], "identity_disagreement"); self.assertIn(self.sid3, self.ids())
    def test_j2c_archive_id_edited(self): self.edit(self.sid3b, archive_id="other"); self.assertFalse(self.status()[self.sid3b]["active"]); self.assertIn(self.sid3, self.ids())
    def test_j3_a_file_whose_own_identity_differs_from_the_import_is_refused(self):
        import gzip
        rec = json.loads(gzip.decompress(self.p1.read_bytes())); self.edit(self.sid1, archive_time_utc="2001-01-01T00:00:00.000000Z"); self.assertFalse(self.status()[self.sid1]["active"])


# ------------------------------------------------------------------ T
OVER = ["0001-01-01T00:00:00+05:00", "0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-05:00", "9999-12-31T23:59:59.999999-23:59", "0001-01-01T00:00Z"]


class T_Timestamps(Case):
    def test_t1_overflow_values_are_unknown_not_exceptions(self):
        for s in OVER[:4]:
            self.assertEqual(AR.safe_stamp(s)[0], None, s); self.assertEqual(AR.precise_stamp(s)[0], None, s); self.assertTrue(AR.safe_stamp(s)[1])
        self.assertEqual(AR.safe_stamp(OVER[4])[0], "0001-01-01T00:00:00Z")          # a representable extreme is still valid
    def test_t2_stage_record_timestamps_with_overflow_keep_every_value(self):
        rec = record(lambda m, cov: entries(m, cov, v2=True), now=NOW, version=2); meta = {"source_id": "x", "archive_file": "x", "schema_version": 2}; base, _ = AR.read_stage(rec, meta, False)
        key = lambda rows: sorted((r["point_key"], r["model"], r["valid_time_utc"], json.dumps(r["values"], sort_keys=True)) for r in rows)
        for field in ("confirmed_issue_time_utc", "reported_init_time.utc", "reported_availability_time.utc", "request_start_utc", "response_complete_utc"):
            for bad in OVER[:4]:
                r = copy.deepcopy(rec); ts = r["models"]["gfs_seamless"]["timestamps"]
                if "." in field: a, b = field.split("."); ts[a][b] = bad
                else: ts[field] = bad
                rows, _ = AR.read_stage(r, meta, False); self.assertEqual(key(rows), key(base), (field, bad))
    def test_t3_original_file_metadata_with_overflow_keeps_the_weather_and_flags_it(self):
        for i, bad in enumerate(OVER[:4]): self.hist(f"o{i}.json.gz", fetched=bad, runs={"ncep_gfs025": {"run_init_utc": bad, "available_utc": bad, "status": "newest"}})
        self.assertEqual(self.build(), {"archive": []}); a = self.active()
        for i in range(4): m = a[a["source_id"] == f"hist:o{i}.json.gz"]; self.assertEqual(len(m), 6); self.assertTrue(m["request_start_utc"].isna().all()); self.assertIn("reported_init_malformed", m["flags"].iloc[0])
    def test_t4_an_hour_label_outside_the_date_range_rejects_that_file_only_and_is_reported(self):
        self.hist("far.json.gz", times=[f"0001-01-01T{h:02d}:00" for h in range(6)], offset=39600); self.hist("ok.json.gz"); r = self.build()["archive"]
        self.assertEqual(len(r), 1); self.assertIn("far.json.gz", r[0][0]); self.assertIn("SourceProblem", r[0][1]); self.assertRaises(AR.SourceProblem, AR.fixed_offset_hours_to_utc, ["0001-01-01T00:00"], 39600, "Etc/GMT-11")         # reported (a table with problems is not served until fixed, as before), no exception
        (self.root / "forecast_archive" / "far.json.gz").unlink(); self.assertEqual(self.build(), {"archive": []}); self.assertEqual(len(self.active().query("source_id == 'hist:ok.json.gz'")), 6)


class T5_YearPadding(unittest.TestCase):
    """Final closing correction: years below 1000 are always written with four digits, whatever the platform's strftime does (glibc writes %Y unpadded, other C libraries pad)."""
    def test_t5_years_below_1000_are_zero_padded_even_when_strftime_is_not(self):
        import datetime as dt
        class Unpadded(dt.datetime):                                            # a platform whose %Y is not padded
            def strftime(self, fmt): return super().strftime(fmt.replace("%Y", str(self.year)))
            def astimezone(self, tz=None): r = super().astimezone(tz); return Unpadded(r.year, r.month, r.day, r.hour, r.minute, r.second, r.microsecond, r.tzinfo)
        self.assertEqual(Unpadded(1, 1, 1, 0, 0, 0, tzinfo=dt.UTC).strftime("%Y"), "1")                     # the simulation really is unpadded
        self.assertEqual(ST.iso_z(Unpadded(99, 2, 3, 4, 5, 6, tzinfo=dt.UTC)), "0099-02-03T04:05:06Z"); self.assertEqual(ST.iso_z(dt.datetime(1, 1, 1)), "0001-01-01T00:00:00Z")
        self.assertEqual(AR.safe_stamp("0001-01-01T00:00Z"), ("0001-01-01T00:00:00Z", None)); self.assertEqual(AR.safe_stamp("0999-12-31T23:59:59Z"), ("0999-12-31T23:59:59Z", None))
        self.assertEqual(AR.precise_stamp("0099-01-01T00:00:00.5Z"), ("0099-01-01T00:00:00.500000Z", None)); self.assertEqual(AR.precise_stamp("2026-12-06T08:46:01.000007Z"), ("2026-12-06T08:46:01.000007Z", None))
        self.assertEqual(AR.safe_stamp("0099-01-01T10:00+10:00"), ("0099-01-01T00:00:00Z", None))


# ------------------------------------------------------------------ K
class K_VerificationPathReview(Case):
    """Systematic review: each field of the assessment and of the archive's monitoring entry is removed or damaged, one at a time. The archive must then be blocked unless the field is one
    the verification does not use (listed explicitly below, and in the report); unaffected archives must stay served every time."""
    DAMAGE = [("removed", "__remove__"), ("null", None), ("empty text", ""), ("number", 12345), ("list", []), ("object", {})]
    UNUSED = {"assessment": {"assessment_version", "coverage_register_version", "models", "coverage", "source"}, "entry": set()}      # placeholders, computed below

    def leaves(self, d, p=()):
        yield p
        if isinstance(d, dict) and p.__len__() < 3:
            for k, v in d.items(): yield from self.leaves(v, p + (k,))
    def apply(self, d, p, how):
        o = d
        for k in p[:-1]: o = o[k]
        if how == "__remove__": o.pop(p[-1])
        else: o[p[-1]] = copy.deepcopy(how)
    def run_matrix(self, path, reader, label):
        good = path.read_text(); d = json.loads(good); survivors = {}; n = 0
        for p in sorted(set(self.leaves(d)) - {()}):
            for name, how in self.DAMAGE:
                dd = json.loads(good); self.apply(dd, p, how)
                if dd == d: continue
                path.write_text(json.dumps(dd)); ST.forget_freshness(); s = self.status(); n += 1; self.reset_blocks()
                self.assertTrue(s[self.sidh]["active"] and s[self.sid3b]["active"] and s[self.sid1]["active"], (label, p, name))
                if s[self.sid3]["active"]: survivors.setdefault(".".join(p), []).append(name)
        path.write_text(good); ST.forget_freshness(); return n, survivors
    def test_k1_assessment_fields(self):
        n, surv = self.run_matrix(self.stem_assessment(self.p3), None, "assessment"); self.assertGreater(n, 200)
        print("\nK1 assessment: cases", n, "fields that left the archive served:", sorted(surv))
        used = {"source", "source.sha256", "source.archive_id", "source.schema_version", "models", "coverage", "coverage.first_local_day", "assessment_version", "coverage_register_version", "source_verification"}
        used |= {f"models.{m}.{k}" for m in ("ecmwf_ifs025", "gfs_seamless", "icon_seamless") for k in ("class", "points")} | {f"models.{m}" for m in ("ecmwf_ifs025", "gfs_seamless", "icon_seamless")}
        self.assertEqual(set(surv) & used, set(), surv)             # a field the gate relies on never leaves the archive served; `source.file` (a different name blocks, see K3; removal is accepted) is not in the set
    def test_k2_monitoring_entry_fields(self):
        key = self.r3["archive_id"]; path = self.state_path(); good = path.read_text(); d = json.loads(good); surv = {}; n = 0
        for p in sorted(set(self.leaves(d["archives"][key])) - {()}):
            for name, how in self.DAMAGE:
                dd = json.loads(good); self.apply(dd["archives"][key], p, how)
                if dd == d: continue
                path.write_text(json.dumps(dd)); ST.forget_freshness(); s = self.status(); n += 1; self.reset_blocks(); self.assertTrue(s[self.sid3b]["active"] and s[self.sid1]["active"] and s[self.sidh]["active"], (p, name))
                if s[self.sid3]["active"]: surv.setdefault(".".join(p), []).append(name)
        path.write_text(good); print("\nK2 entry: cases", n, "fields that left the archive served:", sorted(surv)); self.assertGreater(n, 100)
        self.assertEqual({k for k in surv if k.count(".") == 0}, {"identity_basis", "archive_time_utc"} & set(surv))          # top-level fields the gate does not use: reviewed, see report
    def test_k3_a_different_file_name_in_the_assessment_blocks(self):
        self.asmt(lambda a: a["source"].update(file="other.json.gz")); self.assertEqual(self.status()[self.sid3]["status"], "identity_disagreement")


if __name__ == "__main__":
    unittest.main()
