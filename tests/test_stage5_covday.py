"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage5_covday -v
Collection-integrity Stage 5 final correction (2026-12-10, local, NOT deployed): malformed coverage calendar days in monitoring evidence.
Before: a version 1/2 archive whose coverage.first_local_day was not a date string entered state.json and made every later coverage review raise (TypeError), or, for a
non-date string, was accepted silently. After: covmonitor.day_problem checks the day on every read; such evidence is kept unchanged in state.json for traceability, never counts
(no day state, run or flag), is listed by review() under `excluded` and printed by assess_stage2.py; no replacement day is invented; unrelated archives keep being monitored.
Simulated responses only; a module-wide guard blocks every socket connection."""
import copy, datetime as dt, json, os, socket, subprocess, sys, unittest
from pathlib import Path
from tests.test_rawalign import NOW, Clock, entries, record
from tests.test_stage3 import assess_script
from tests.test_stage4 import Project
from tests.test_stage5 import Chain
from tests.test_covmonitor import collect, with_blh, store
from pgforecast import archivestore as AS, covmonitor as CM, rawarchive as RA, sourcetables as ST

ROOT = Path(__file__).resolve().parent.parent
BAD_DAYS = [["2026-12-08"], {"d": 1}, 20261208, True, 2026.12, "not-a-date", "2026-02-30", "2026-13-01", "20261208", "2026-W49-2", " 2026-12-08", "2026-12-08T00:00",
            "２０２６-12-08"]          # full-width digits
_real = {}


def setUpModule():
    def refuse(*a, **k): raise OSError("network access is blocked in this test module")
    _real["c"] = socket.socket.connect; _real["cc"] = socket.create_connection; socket.socket.connect = refuse; socket.create_connection = refuse


def tearDownModule():
    socket.socket.connect = _real["c"]; socket.create_connection = _real["cc"]


def bad(obs, day, key=None):
    o = copy.deepcopy(obs); o["day"] = day
    if key: o["archive_id"] = key
    return o


class DayCheck(unittest.TestCase):
    def test_valid_days_accepted(self):
        for d in ("2026-12-08", "2024-02-29", "2027-04-04", "2026-10-04"): self.assertIsNone(CM.day_problem(d), d)
    def test_malformed_days_rejected_with_a_reason(self):
        for d in BAD_DAYS: self.assertIsInstance(CM.day_problem(d), str, repr(d))


class ValidEvidenceUnchanged(unittest.TestCase):
    def test_seven_valid_days_still_flag_exactly_as_before_and_nothing_is_excluded(self):
        st = store([collect(d, with_blh) for d in range(7)]); r = CM.review(st)
        self.assertEqual(r["excluded"], []); self.assertEqual(len(r["flags"]), 2)
        self.assertEqual({(f["item"], f["first_day"], f["last_day"], f["days"]) for f in r["flags"]},
                         {("variable:boundary_layer_height", "2026-12-01", "2026-12-07", 7), ("unit:boundary_layer_height", "2026-12-01", "2026-12-07", 7)})
        self.assertEqual(set(CM.active_archives(st)), set(st["archives"]))
    def test_review_keys_unchanged_apart_from_the_new_excluded_list(self):
        self.assertEqual(set(CM.review(CM.new_state())), {"threshold_days", "register_version", "flags", "watching", "suspended", "excluded"})


class IncomingMalformed(unittest.TestCase):
    def test_every_malformed_form_is_kept_unchanged_excluded_and_reported_and_review_never_raises(self):
        base = collect(0)
        for i, d in enumerate(BAD_DAYS):
            st = store([collect(1)]); o = bad(base, d, f"bad{i}")
            self.assertTrue(CM.add(st, o)); self.assertEqual(st["archives"][f"bad{i}"], o)                       # kept unchanged: no replacement day
            self.assertNotIn(f"bad{i}", CM.active_archives(st)); self.assertEqual(len(CM.active_archives(st)), 1)
            r = CM.review(st); self.assertEqual([x["archive"] for x in r["excluded"]], [f"bad{i}"], repr(d)); self.assertTrue(r["excluded"][0]["reason"])
            self.assertEqual(CM.day_states(st), CM.day_states(store([collect(1)])))                             # contributes nothing
    def test_malformed_evidence_never_extends_a_run_never_flags_never_makes_a_day_inconsistent(self):
        obs = [collect(d, with_blh) for d in range(7)]
        st = store(obs[:3] + [bad(obs[3], ["2026-12-04"])] + obs[4:])                                          # day 4 unusable -> the run is broken, no 7-day flag
        r = CM.review(st); self.assertEqual(r["flags"], []); self.assertEqual(len(r["excluded"]), 1)
        st = store([bad(o, "not-a-date", f"k{i}") for i, o in enumerate(obs)]); r = CM.review(st)
        self.assertEqual((r["flags"], r["watching"], len(r["excluded"])), ([], [], 7))
        st = store([collect(2)] + [bad(collect(3, with_blh), " 2026-12-03", "x")]); self.assertEqual(CM.review(st)["watching"], [])
        self.assertNotIn("inconsistent", {s for v in CM.day_states(st).values() for s in v.values()})
    def test_missing_day_is_still_refused_as_before(self):
        with self.assertRaises(ValueError): CM.add(CM.new_state(), bad(collect(0), None))
        with self.assertRaises(ValueError): CM.add(CM.new_state(), bad(collect(0), ""))
    def test_a_valid_reassessment_of_the_same_archive_replaces_the_malformed_entry(self):
        o = collect(0); st = store([bad(o, ["x"])]); self.assertTrue(CM.add(st, o)); self.assertEqual(CM.review(st)["excluded"], [])
        self.assertIn(o["archive_id"], CM.active_archives(st))


class StoredMalformed(unittest.TestCase):
    def test_a_saved_state_with_malformed_days_is_read_reviewed_and_rewritten_without_change(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state.json"; good = [collect(i, with_blh) for i in range(7)]
            st = store(good); st["archives"]["L"] = bad(good[0], ["2026-12-01"], "L"); st["archives"]["D"] = bad(good[1], {"d": 1}, "D"); st["archives"]["N"] = bad(good[2], 7, "N")
            p.write_text(json.dumps(st, indent=1, sort_keys=True)); before = p.read_bytes()                       # what an earlier, uncorrected run left behind
            s2 = CM.read_state(p); r = CM.review(s2)
            self.assertEqual([x["archive"] for x in r["excluded"]], ["D", "L", "N"]); self.assertEqual(len(r["flags"]), 2)  # valid evidence still flags
            CM.write_state(p, s2); self.assertEqual(p.read_bytes(), before)                                        # nothing repaired, removed or invented


class SuspensionPreserved(unittest.TestCase):
    def test_suspended_malformed_evidence_stays_suspended_and_add_cannot_reactivate_it(self):
        o = bad(collect(0), ["2026-12-01"], "S"); st = store([o, collect(1)]); CM.suspend(st, "S", {"status": "source_failed_verification"})
        r = CM.review(st); self.assertEqual((r["suspended"], r["excluded"]), (1, []))                              # reported as suspended, not as excluded
        self.assertFalse(CM.add(st, bad(collect(0), "2026-12-01", "S"))); self.assertNotIn("S", CM.active_archives(st))
    def test_suspended_valid_evidence_is_still_not_counted(self):
        o = collect(0); st = store([o]); CM.suspend(st, o["archive_id"], {}); self.assertEqual(CM.active_archives(st), {}); self.assertEqual(CM.review(st)["excluded"], [])


class EndToEnd(Chain):
    """collect -> assess_stage2.py -> build -> gated read, through the real entry points."""
    def bad_archive(self, day, days=40):
        r = record(lambda m, cov: entries(m, cov, v2=True), now=NOW + dt.timedelta(days=days), version=2); r["coverage"]["first_local_day"] = day
        RA.write_record(self.out / "stage1" / "raw_archive_v1", r, root=self.root); return r
    def state(self): return json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text())
    def served(self): return {x["source_id"]: x for x in (self.build() and ST.archive_sources(self.root))}
    def fresh_process(self):
        env = dict(os.environ, PGFORECAST_OUT=str(self.out), PYTHONPATH=str(ROOT / "src"))
        p = subprocess.run([sys.executable, "-c", "import socket\ndef r(*a,**k): raise OSError('blocked')\nsocket.socket.connect=r; socket.create_connection=r\n"
                            "import runpy, sys; sys.argv=['assess_stage2.py']; runpy.run_path('scripts/assess_stage2.py', run_name='__main__')"],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout + p.stderr

    def test_incoming_malformed_day_repeated_runs_restart_and_unrelated_archives_monitored_and_served(self):
        p_ok, rec_ok = self.v12(2); b = self.bad_archive(["2027-01-15"])
        rc, _, v3 = self.collect(clock=Clock(NOW + dt.timedelta(days=50))); aid = AS.read_verified(v3[0])["archive_id"]
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt)
        self.assertIn(f"EXCLUDED {b['archive_time_utc']}", txt); self.assertIn("1 excluded (malformed calendar day)", txt); self.assertIn("2 active archive(s)", txt)
        st = self.state(); self.assertEqual(st["archives"][b["archive_time_utc"]]["day"], ["2027-01-15"])                 # preserved as received
        self.assertEqual(set(CM.active_archives(st)), {rec_ok["archive_time_utc"], aid})
        s = self.served(); self.assertNotIn("v2:" + b["archive_time_utc"], s)                                              # refused at import (blocked coverage_day_invalid): never served
        self.assertEqual([x["status"] for x in ST.archive_blocks(self.root) if x["source_id"] == "v2:" + b["archive_time_utc"] and x["cleared_utc"] is None], ["coverage_day_invalid"])
        self.assertTrue(s["v2:" + rec_ok["archive_time_utc"]]["active"]); self.assertTrue(s["v3:" + aid]["active"])
        before = (self.out / "stage2" / "monitoring" / "state.json").read_bytes()
        arc2, txt2 = self.assess(); self.assertEqual(arc2, 0, txt2); self.assertEqual((self.out / "stage2" / "monitoring" / "state.json").read_bytes(), before)   # repeat: no change
        rcp, txtp = self.fresh_process(); self.assertEqual(rcp, 0, txtp); self.assertIn(f"EXCLUDED {b['archive_time_utc']}", txtp)          # restart: still no failure
        rc4, _, v3b = self.collect(clock=Clock(NOW + dt.timedelta(days=51))); aid2 = AS.read_verified(v3b[0])["archive_id"]
        arc3, txt3 = self.assess(); self.assertEqual(arc3, 0, txt3); self.assertIn("3 active archive(s)", txt3)               # a new archive is still monitored
        self.assertIn(aid2, CM.active_archives(self.state())); self.assertTrue(self.served()["v3:" + aid2]["active"])

    def test_malformed_evidence_already_in_a_saved_state_no_longer_stops_the_review(self):
        p_ok, rec_ok = self.v12(2); arc, txt = self.assess(); self.assertEqual(arc, 0, txt)
        sp = self.out / "stage2" / "monitoring" / "state.json"; st = self.state()
        legacy = copy.deepcopy(st["archives"][rec_ok["archive_time_utc"]]); legacy["day"] = {"d": 1}; legacy["archive_id"] = "2026-01-01T00:00:00Z"
        st["archives"]["2026-01-01T00:00:00Z"] = legacy; sp.write_text(json.dumps(st, indent=1, sort_keys=True))               # left by an uncorrected earlier run
        rc, _, v3 = self.collect(clock=Clock(NOW + dt.timedelta(days=50)))
        for run in (self.assess, self.assess, self.fresh_process):
            r, t = run(); self.assertEqual(r, 0, t); self.assertIn("EXCLUDED 2026-01-01T00:00:00Z", t); self.assertNotIn("Traceback", t)
        st2 = self.state(); self.assertEqual(st2["archives"]["2026-01-01T00:00:00Z"], legacy)
        self.assertIn(AS.read_verified(v3[0])["archive_id"], CM.active_archives(st2))

    def test_suspension_and_verification_protections_unchanged_alongside_malformed_evidence(self):
        self.bad_archive("not-a-date"); rc, _, v3 = self.collect(clock=Clock(NOW + dt.timedelta(days=50))); aid = AS.read_verified(v3[0])["archive_id"]
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt); self.assertIn(aid, CM.active_archives(self.state()))
        data = bytearray(v3[0].read_bytes()); data[len(data) // 2] ^= 0xFF; v3[0].write_bytes(bytes(data))                   # corrupt the valid archive after assessment
        arc2, txt2 = self.assess(); self.assertEqual(arc2, 2, txt2); self.assertIn("VERIFICATION FAILED", txt2)
        st = self.state(); self.assertIn(aid, st["suspended"]); self.assertNotIn(aid, CM.active_archives(st)); self.assertNotIn(aid, {x["archive"] for x in CM.review(st)["excluded"]})
        self.assertFalse(any(x["active"] for k, x in self.served().items() if k == "v3:" + aid))
        arc3, txt3 = self.assess(); st3 = self.state(); self.assertIn(aid, st3["suspended"]); self.assertNotIn("Traceback", txt3)       # never reactivated


if __name__ == "__main__":
    unittest.main()
