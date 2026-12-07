"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage3_reconcile -v
Stage 3 final verification corrections (ChatGPT round-2 findings, approved by Fabian 2026-12-07). Each class first reproduced its finding on the uncorrected code.
 E  monitoring-state recovery: an archive is quarantined and its assessment flagged, but the monitoring state cannot be saved; after a restart the evidence must be suspended
    (reconciled from the assessment flags), with storage failures and real SIGKILLs at every persistence boundary, during recovery too, and recovery idempotent.
 F  quarantine retry: a quarantine that failed is retried on later runs; warning and suspension kept throughout; corrupt files preserved; other archives still processed.
Simulated responses only; no network. Run as an ordinary user."""
import errno, json, os, signal, subprocess, sys, unittest
from pathlib import Path
from unittest import mock
from tests.test_stage3 import Tmp, run_collect, assess_script, dirs_for, hashes, ROOT
from tests.test_stage3_corrections import state, assessment, corrupt
from pgforecast import archivestore as AS, covmonitor as CM

ENOSPC = OSError(errno.ENOSPC, "No space left on device")
KILL_CHILD = r'''
import os, signal, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/src"); sys.path.insert(0, sys.argv[1])
from tests.test_stage3 import assess_script
from pgforecast import archivestore as AS, covmonitor as CM
point, base = sys.argv[2], sys.argv[3]
die = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
if point == "after_quarantine":
    real = AS.isolate
    def iso(*a, **k): real(*a, **k); die()
    AS.isolate = iso
elif point == "after_flag":
    real_dump = None
    import json as J; real = J.dumps
    def dumps(o, *a, **k):
        s = real(o, *a, **k)
        if isinstance(o, dict) and "source_verification" in o: dumps.armed = True
        return s
    J.dumps = dumps; real_w = CM.write_state
    def ws(*a, **k):
        if getattr(dumps, "armed", False): die()
        return real_w(*a, **k)
    CM.write_state = ws
elif point == "during_flag_write":
    real_r = os.replace
    def rep(src, dst, *a, **k):
        if str(dst).endswith(".assessment.json"): die()
        return real_r(src, dst, *a, **k)
    os.replace = rep
elif point == "during_quarantine":
    real_n = os.rename
    def ren(src, dst, *a, **k):
        if str(src).endswith(".sha256"): die()
        return real_n(src, dst, *a, **k)
    os.rename = ren
elif point == "during_state_write":
    real_r = os.replace
    def rep(src, dst, *a, **k):
        if str(dst).endswith("state.json"): die()
        return real_r(src, dst, *a, **k)
    os.replace = rep
print(assess_script(Path(base)))
'''


def kill_assess(base, point):
    r = subprocess.run([sys.executable, "-c", KILL_CHILD, str(ROOT), point, str(base)], capture_output=True, text=True, timeout=300,
                       env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), cwd=ROOT)
    return r.returncode


def ida(p): return AS.NAME_RE.match(Path(p).name).group(2)


def settled(t, base, a, b):
    """The invariants after recovery: assessment kept and flagged, corrupt files quarantined (not deleted), evidence kept but suspended, the other archive active."""
    st = state(base); sv = assessment(base, a)["source_verification"]
    t.assertIn(ida(a), st["suspended"]); t.assertIn(ida(a), st["archives"]); t.assertNotIn(ida(a), CM.active_archives(st)); t.assertIn(ida(b), CM.active_archives(st))
    t.assertFalse(a.exists()); t.assertFalse(a.with_name(a.name + ".sha256").exists()); t.assertTrue(sv["quarantine"])
    found = {n for q in [sv["quarantine"], *sv.get("further_quarantine", [])] for n in os.listdir(base / "stage3" / "quarantine" / q)}   # a partial move uses two folders
    t.assertTrue({a.name, a.name + ".sha256"} <= found, found)
    t.assertNotIn("reconciliation", st)


class Base(Tmp):
    def setUp(self):
        super().setUp()
        x = run_collect(self.base)["path"]; y = run_collect(self.base)["path"]; self.a, self.b = sorted([x, y])
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); corrupt(self.a)
    def again_identical(self):
        """Recovery is idempotent: another run changes no byte of state or assessments."""
        h = hashes(self.base / "stage2"); rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); self.assertEqual(hashes(self.base / "stage2"), h); return out


class E_MonitoringStateRecovery(Base):
    def test_e1_state_save_fails_then_restart_reconciles(self):
        with mock.patch("pgforecast.covmonitor.write_state", side_effect=ENOSPC):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertIn("MONITORING STATE NOT SAVED", out); self.assertIn("cannot be trusted", out)
        self.assertNotIn("suspended", state(self.base))                                    # the stored state is still the old one (evidence active)...
        rc, out = assess_script(self.base); self.assertIn("RECONCILED", out); self.assertEqual(rc, 0, out)   # ...until the restart reconciles it
        settled(self, self.base, self.a, self.b); self.again_identical()
    def test_e2_failure_during_recovery_too(self):
        with mock.patch("pgforecast.covmonitor.write_state", side_effect=ENOSPC): assess_script(self.base)
        with mock.patch("pgforecast.covmonitor.write_state", side_effect=ENOSPC):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertIn("MONITORING STATE NOT SAVED", out); self.assertNotIn("suspended", state(self.base))
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); settled(self, self.base, self.a, self.b); self.again_identical()
    def test_e3_flag_write_fails_after_quarantine(self):
        real = sys.modules["pgforecast.covmonitor"]                                       # flag write fails; quarantine done; state is still saved with the suspension
        mod = __import__("tests.test_stage3", fromlist=["script"]).script("assess_stage2")
        with mock.patch.object(mod, "flag", side_effect=ENOSPC):
            from tests.test_stage3 import quiet, Clock
            rc, out = quiet(mod.main, None, base=self.base, clock=Clock())
        self.assertEqual(rc, 2, out); self.assertIn("FLAG FAILED", out); self.assertIn(ida(self.a), state(self.base)["suspended"])   # suspended even without the flag
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out)                   # restart: the vanished source is flagged, its quarantine folder found
        sv = assessment(self.base, self.a)["source_verification"]; self.assertEqual(sv["status"], "source_missing"); self.assertTrue(sv["quarantine"])
        settled(self, self.base, self.a, self.b); self.again_identical()
    def test_e4_everything_fails_in_the_first_run(self):
        with mock.patch("pgforecast.archivestore.isolate", side_effect=ENOSPC), mock.patch("pgforecast.covmonitor.write_state", side_effect=ENOSPC):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertIn("QUARANTINE FAILED", out); self.assertIn("MONITORING STATE NOT SAVED", out); self.assertTrue(self.a.exists())
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out)                   # quarantine retried, state reconciled
        settled(self, self.base, self.a, self.b); self.again_identical()
    def test_e5_sigkill_at_every_boundary_then_restart(self):
        for point in ("during_quarantine", "after_quarantine", "during_flag_write", "after_flag", "during_state_write"):
            with self.subTest(point=point):
                self.tearDown(); self.setUp()
                self.assertEqual(kill_assess(self.base, point), -signal.SIGKILL)
                self.assertNotIn("suspended", state(self.base))                            # killed before the state was saved
                rc, out = assess_script(self.base); self.assertIn(rc, (0, 2), out)
                settled(self, self.base, self.a, self.b); self.again_identical()
                self.assertEqual([p.name for p in (self.base / "stage2" / "monitoring").iterdir() if p.name.endswith(".part")], [])
    def test_e6_sigkill_during_recovery_then_recovery_again(self):
        with mock.patch("pgforecast.covmonitor.write_state", side_effect=ENOSPC): assess_script(self.base)
        self.assertEqual(kill_assess(self.base, "during_state_write"), -signal.SIGKILL)    # the recovery run itself is killed
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); settled(self, self.base, self.a, self.b); self.again_identical()
    def test_e7_unreadable_assessment_makes_the_state_untrusted_explicitly(self):
        p = self.base / "stage2" / "assessments" / (self.b.name.removesuffix(".json.gz") + ".assessment.json"); good = p.read_bytes(); p.write_text("{torn")
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out); self.assertIn("cannot be trusted", out)
        st = state(self.base); self.assertFalse(st["reconciliation"]["complete"]); self.assertIn(p.name, " ".join(st["reconciliation"]["problems"]))
        p.write_bytes(good); rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); self.assertNotIn("reconciliation", state(self.base))
    def test_e8_unreadable_state_is_reported_and_not_overwritten(self):
        sp = self.base / "stage2" / "monitoring" / "state.json"; sp.write_text("{torn"); before = sp.read_bytes()
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out); self.assertIn("MONITORING STATE UNREADABLE", out); self.assertIn("cannot be trusted", out)
        self.assertEqual(sp.read_bytes(), before); self.assertIn("source_verification", assessment(self.base, self.a))   # assessments still flagged
        self.assertTrue((self.base / "stage2" / "assessments" / (self.b.name.removesuffix(".json.gz") + ".assessment.json")).exists())
    def test_e9_never_reinstated_by_reconciliation(self):
        assess_script(self.base); q = self.base / "stage3" / "quarantine" / assessment(self.base, self.a)["source_verification"]["quarantine"]
        orig = bytearray((q / self.a.name).read_bytes()); orig[len(orig) // 2] ^= 0x01                   # the intact original put back by hand
        self.a.write_bytes(bytes(orig)); (self.a.with_name(self.a.name + ".sha256")).write_bytes((q / (self.a.name + ".sha256")).read_bytes()); AS.read_verified(self.a)
        for _ in range(2):
            rc, out = assess_script(self.base); self.assertEqual(rc, 0, out); st = state(self.base)
            self.assertIn(ida(self.a), st["suspended"]); self.assertNotIn(ida(self.a), CM.active_archives(st)); self.assertTrue(self.a.exists())   # verifies: left alone, still suspended


class F_QuarantineRetry(Base):
    def test_f1_failed_quarantine_is_retried_when_storage_is_back(self):
        with mock.patch("pgforecast.archivestore.isolate", side_effect=ENOSPC):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertTrue(self.a.exists()); self.assertIsNone(assessment(self.base, self.a)["source_verification"]["quarantine"])
        self.assertIn(ida(self.a), state(self.base)["suspended"])
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out); self.assertIn("QUARANTINE RETRIED", out)
        settled(self, self.base, self.a, self.b); self.again_identical()
    def test_f2_retry_fails_again_warning_kept_files_preserved_others_processed(self):
        with mock.patch("pgforecast.archivestore.isolate", side_effect=ENOSPC): assess_script(self.base)
        c = run_collect(self.base)["path"]
        with mock.patch("pgforecast.archivestore.isolate", side_effect=ENOSPC):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertIn("QUARANTINE FAILED", out); self.assertTrue(self.a.exists())
        st = state(self.base); self.assertIn(ida(self.a), st["suspended"]); self.assertIn(ida(c), CM.active_archives(st))
        self.assertIn("source_verification", assessment(self.base, self.a))
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out); settled(self, self.base, self.a, self.b); self.again_identical()
    def test_f3_partial_quarantine_moves_the_rest_later(self):
        real = os.rename
        def ren(src, dst, *a, **k):
            if str(src).endswith(".sha256"): raise ENOSPC
            return real(src, dst, *a, **k)
        with mock.patch("os.rename", side_effect=ren):
            rc, out = assess_script(self.base)
        self.assertEqual(rc, 2, out); self.assertFalse(self.a.exists()); self.assertTrue(self.a.with_name(self.a.name + ".sha256").exists())
        rc, out = assess_script(self.base); self.assertEqual(rc, 2, out)
        self.assertFalse(self.a.with_name(self.a.name + ".sha256").exists())
        sv = assessment(self.base, self.a)["source_verification"]; qs = [sv["quarantine"], *sv.get("further_quarantine", [])]
        found = {n for q in qs for n in os.listdir(self.base / "stage3" / "quarantine" / q)}; self.assertTrue({self.a.name, self.a.name + ".sha256"} <= found)
        st = state(self.base); self.assertIn(ida(self.a), st["suspended"]); self.assertNotIn(ida(self.a), CM.active_archives(st))
        self.again_identical()


if __name__ == "__main__": unittest.main()
