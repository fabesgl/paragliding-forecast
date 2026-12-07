"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage3_corrections -v
Stage 3 independent-verification corrections (ChatGPT findings, approved by Fabian 2026-12-07). Each class first reproduced the finding on the uncorrected code.
 A  an archive assessed earlier and corrupted later: its assessment is preserved but flagged, its monitoring evidence suspended (persistently, never reactivated automatically).
 B  a storage failure during quarantine: reported, the archive is never accepted, the next healthy archive is still assessed, the run is not reported as successful.
 C  collector exit status: an intact archive holding unusable weather responses (unreadable or all-null HTTP 200) is not reported as a fully successful collection.
 D  (confirmed, no change) interrupted or unattempted models give no monitoring evidence.
Simulated responses only; no network. Run as an ordinary user (the permission tests rely on it)."""
import contextlib, hashlib, json, os, shutil, signal, tempfile, unittest
from pathlib import Path
from unittest import mock
from tests.test_stage3 import Tmp, Resp, run_collect, published, only, assess_script, collect_script, dirs_for, child, script, quiet, responder, good_body, Clock
from tests.test_covmonitor import with_blh
from pgforecast import archivestore as AS, covmonitor as CM, rawarchive as RA

ROOT = Path(__file__).resolve().parent.parent


def state(base): return json.loads((Path(base) / "stage2" / "monitoring" / "state.json").read_text())
def assessment(base, arch): return json.loads((Path(base) / "stage2" / "assessments" / (Path(arch).name.removesuffix(".json.gz") + ".assessment.json")).read_text())
def n_items(obs): return sum(len(m["items"]) for m in obs["models"].values())
def corrupt(p):
    d = bytearray(Path(p).read_bytes()); d[len(d) // 2] ^= 0x01; Path(p).write_bytes(bytes(d))


class A_PreviouslyAssessedThenCorrupted(Tmp):
    def setUp(self):
        super().setUp()
        self.a = run_collect(self.base)["path"]; self.b = run_collect(self.base)["path"]
        self.ida, self.idb = (AS.NAME_RE.match(p.name).group(2) for p in (self.a, self.b))
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)
        self.before = assessment(self.base, self.a); self.obs_before = state(self.base)["archives"][self.ida]
        self.assertGreater(n_items(self.obs_before), 100)
        corrupt(self.a)
    def test_a1_assessment_preserved_and_flagged(self):
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out)
        after = assessment(self.base, self.a)
        sv = after.get("source_verification"); self.assertIsNotNone(sv, "previous assessment carries no verification warning")
        self.assertEqual(sv["status"], "source_failed_verification"); self.assertIn("SHA-256 mismatch", sv["reason"]); self.assertEqual(sv["archive_id"], self.ida)
        self.assertEqual(sv["source_file"], self.a.name); self.assertTrue(sv["quarantine"])
        self.assertEqual({k: v for k, v in after.items() if k != "source_verification"}, self.before)    # previously processed data preserved unchanged
        self.assertIn("not assumed incorrect", sv["meaning"])
        q = Path(self.base / "stage3" / "quarantine") / sv["quarantine"]; self.assertTrue((q / self.a.name).exists())      # preserved, isolated, traceable
    def test_a2_evidence_kept_for_traceability_but_inactive(self):
        assess_script(self.base); st = state(self.base)
        self.assertEqual(st["archives"][self.ida], self.obs_before)                  # evidence preserved
        self.assertIn(self.ida, st.get("suspended", {}), "evidence of the corrupted archive is still active")
        self.assertEqual(st["suspended"][self.ida]["source_file"], self.a.name)
        self.assertNotIn(self.ida, CM.active_archives(st)); self.assertIn(self.idb, CM.active_archives(st))
        ds = CM.day_states(st); self.assertTrue(ds)                                    # B's evidence still counts
    def test_a3_suspended_evidence_cannot_influence_flags(self):
        st = CM.new_state(); from tests.test_covmonitor import collect as obs
        for d in range(7): CM.add(st, obs(d, with_blh))
        self.assertTrue(CM.review(st)["flags"])
        CM.suspend(st, next(iter(st["archives"])), {"reason": "x"}); self.assertFalse(CM.review(st)["flags"])     # one day missing breaks the 7-day run
        self.assertEqual(CM.review(st)["suspended"], 1)
    def test_a3b_add_never_reactivates_or_replaces_suspended_evidence(self):
        from tests.test_covmonitor import collect as obs
        st = CM.new_state(); o = obs(0, with_blh); CM.add(st, o); k = o["archive_id"]; kept = json.loads(json.dumps(st["archives"][k]))
        CM.suspend(st, k, {"reason": "x"}); o2 = obs(1, with_blh); o2["archive_id"] = k
        self.assertFalse(CM.add(st, o2)); self.assertEqual(st["archives"][k], kept); self.assertIn(k, st["suspended"]); self.assertEqual(CM.active_archives(st), {})
        self.assertFalse(CM.suspend(st, k, {"reason": "y"})); self.assertEqual(st["suspended"][k], {"reason": "x"})       # idempotent: first record kept
    def test_a4_persistent_across_restarts_and_never_reactivated_or_duplicated(self):
        assess_script(self.base); s1 = state(self.base); a1 = assessment(self.base, self.a)
        for _ in range(2):
            rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)          # quarantined archive no longer listed; nothing new fails
        self.assertEqual(state(self.base), s1); self.assertEqual(assessment(self.base, self.a), a1)            # nothing duplicated, nothing reactivated
        self.assertFalse(self.a.exists()); self.assertEqual(len(state(self.base)["archives"]), 2); self.assertEqual(list(state(self.base)["suspended"]), [self.ida])
    def test_a5_restored_archive_is_not_reactivated_automatically(self):
        orig = bytearray(self.a.read_bytes()); orig[len(orig) // 2] ^= 0x01; orig = bytes(orig)     # undo the corruption for later
        assess_script(self.base); name = self.a.name
        q = self.base / "stage3" / "quarantine" / assessment(self.base, self.a)["source_verification"]["quarantine"]
        shutil.copy(q / (name + ".sha256"), self.a.with_name(name + ".sha256")); self.a.write_bytes(orig)
        AS.read_verified(self.a)                                                       # it verifies again
        rc, out = assess_script(self.base); self.assertIn("SUSPENDED", out)
        self.assertIn(self.ida, state(self.base)["suspended"]); self.assertNotIn(self.ida, CM.active_archives(state(self.base)))
        self.assertIn("source_verification", assessment(self.base, self.a))
    def test_a6_flag_written_even_when_the_archive_had_vanished(self):
        os.unlink(self.a); os.unlink(self.a.with_name(self.a.name + ".sha256"))     # removed outside the program (or quarantined by a run that could not write the flag)
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out)
        sv = assessment(self.base, self.a)["source_verification"]; self.assertEqual(sv["status"], "source_missing")
        self.assertIn(self.ida, state(self.base)["suspended"])


class B_QuarantineFailure(Tmp):
    def test_b1_quarantine_failure_reported_and_next_archive_still_assessed(self):
        a = run_collect(self.base)["path"]; b = run_collect(self.base)["path"]; first, second = sorted([a, b]); corrupt(first)
        with mock.patch("pgforecast.archivestore.isolate", side_effect=OSError(28, "No space left on device")):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertIn("QUARANTINE FAILED", out)
        self.assertTrue(first.exists()); self.assertTrue(first.with_name(first.name + ".sha256").exists())          # preserved where it was
        st = state(self.base); self.assertIn(AS.NAME_RE.match(second.name).group(2), CM.active_archives(st))        # the healthy archive was assessed
        self.assertNotIn(AS.NAME_RE.match(first.name).group(2), CM.active_archives(st))
        self.assertTrue((self.base / "stage2" / "assessments" / (second.name.removesuffix(".json.gz") + ".assessment.json")).exists())
    def test_b2_real_permission_failure_on_the_quarantine_folder(self):
        self.assertNotEqual(os.getuid(), 0, "run as an ordinary user")
        a = run_collect(self.base)["path"]; b = run_collect(self.base)["path"]; first, second = sorted([a, b]); corrupt(first)
        q = dirs_for(self.base)["quarantine"]; os.chmod(q, 0o555)
        try: rc, out = assess_script(self.base)
        finally: os.chmod(q, 0o755)
        self.assertEqual(rc, 2, out); self.assertIn("QUARANTINE FAILED", out); self.assertIn("PermissionError", out); self.assertTrue(first.exists())
        self.assertTrue((self.base / "stage2" / "assessments" / (second.name.removesuffix(".json.gz") + ".assessment.json")).exists())
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out); self.assertNotIn("QUARANTINE FAILED", out)     # space/permission back: isolated on the next run
        self.assertFalse(first.exists())


class C_ExitStatus(Tmp):
    def test_c1_unreadable_200_is_not_a_successful_collection(self):
        rc, out = collect_script(self.base, lambda m, n, cov: "{not json" if m == "ecmwf_ifs025" else "ok")
        self.assertEqual(rc, 3, out); self.assertIn("ecmwf_ifs025", out); self.assertIn("received_unparsable", out); self.assertIn("weather failed", out)
        p, rec = only(self.base); self.assertEqual(rec["models"]["ecmwf_ifs025"]["outcome"], "received_unparsable")
    def test_c2_all_null_200_is_not_a_successful_collection(self):
        def spec(m, n, cov):
            if m != "icon_seamless": return "ok"
            e = json.loads(good_body(m, cov))
            for x in e:
                for k in x["hourly"]:
                    if k != "time": x["hourly"][k] = [None] * len(x["hourly"]["time"])
            return json.dumps(e)
        rc, out = collect_script(self.base, spec); self.assertEqual(rc, 3, out); self.assertIn("received_all_null", out)
    def test_c3_every_model_unusable_is_exit_1(self):
        rc, out = collect_script(self.base, lambda m, n, cov: "{not json"); self.assertEqual(rc, 1, out); self.assertIn("archived", out)
    def test_c4_partial_weather_is_not_full_success(self):
        def spec(m, n, cov):                                                            # one location missing a required variable: Stage 2 class partial
            e = json.loads(good_body(m, cov))
            if m == "gfs_seamless": e[2]["hourly"]["temperature_2m"] = [None] * len(e[2]["hourly"]["time"])
            return json.dumps(e)
        rc, out = collect_script(self.base, spec); self.assertEqual(rc, 3, out); self.assertIn("weather partial", out)
    def test_c5_fully_usable_is_exit_0_and_report_separates_the_layers(self):
        rc, out = collect_script(self.base); self.assertEqual(rc, 0, out)
        for w in ("HTTP", "archive stored and verified", "weather complete"): self.assertIn(w, out)


class D_InterruptedModelsGiveNoEvidence(Tmp):
    def test_d1_recovered_incomplete_archive_counts_only_finished_models(self):
        rc, _, _ = child(self.base, "collect", "after_model:ecmwf_ifs025"); self.assertEqual(rc, -signal.SIGKILL)
        AS.recover(dirs_for(self.base), Clock()); p, rec = only(self.base)
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)
        o = state(self.base)["archives"][rec["archive_id"]]
        self.assertGreater(len(o["models"]["gfs_seamless"]["items"]), 0); self.assertGreater(len(o["models"]["ecmwf_ifs025"]["items"]), 0)
        self.assertEqual(o["models"]["icon_seamless"]["items"], {}); self.assertTrue(o["models"]["icon_seamless"]["ambiguous"])
        self.assertEqual(o["models"]["icon_seamless"]["deviations"], [])


if __name__ == "__main__": unittest.main()
