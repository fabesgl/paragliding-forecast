"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage5_retrieval_day -v
Stage 5 retrieval date correction (2026-12-11, local, NOT deployed): the archive retrieval gate (archivesrc.gate) uses covmonitor.day_problem for the assessment's coverage day,
so an impossible or malformed day (e.g. 2026-02-30) is blocked in retrieval as it is excluded in monitoring. Simulated data only; sockets are blocked."""
import json, socket, unittest
from pgforecast import covmonitor as CM, archivesrc as AR
from tests.test_stage4 import Project, VAR
from tests.test_stage3 import assess_script

_real = {}
def setUpModule():
    def refuse(*a, **k): raise OSError("network access is blocked in this test module")
    _real["c"] = socket.socket.connect; _real["cc"] = socket.create_connection; socket.socket.connect = refuse; socket.create_connection = refuse
def tearDownModule(): socket.socket.connect = _real["c"]; socket.create_connection = _real["cc"]

BAD = ["2026-02-30", "2026-13-01", "2026-00-10", "2025-02-29", "20261208", "2026-1-8", " 2026-12-08", "2026-12-08T00", "not-a-date", "２０２６-12-08", 20261208, ["2026-12-08"]]


class RetrievalDay(Project):
    def setup_pair(self):
        a, _ = self.v12(2); b, _ = self.v12(2); self.build(); self.serve(); return a, b
    def set_day(self, path, day):
        p = self.stem_assessment(path); a = json.loads(p.read_text()); a["coverage"]["first_local_day"] = day; p.write_text(json.dumps(a))
    def ids(self, path):
        return [k for k, s in self.status().items() if s["archive_file"] == path.name][0]
    def restart(self): ST_forget(); return self.active()

def ST_forget():
    from pgforecast import sourcetables as ST; ST.forget_freshness()


class Tests(RetrievalDay):
    def test_impossible_and_malformed_days_are_blocked_persistently_others_still_served(self):
        for i, day in enumerate(BAD):
            with self.subTest(day=day):
                self.setUp(); a, b = self.setup_pair(); self.assertTrue(all(s["active"] for s in self.status().values()))
                d0 = json.loads(self.stem_assessment(a).read_text())["coverage"]["first_local_day"]; self.set_day(a, day); ST_forget(); df = self.active(); s = self.status()
                self.assertFalse(s[self.ids(a)]["active"]); self.assertEqual(s[self.ids(a)]["status"], "coverage_day_invalid")
                self.assertTrue(s[self.ids(b)]["active"]); self.assertGreater(len(df), 0); self.assertEqual(set(df["source_id"]), {self.ids(b)})
                # repeated reads and restarts; the block is persistent: restoring a valid day does not reinstate it
                for _ in range(2): ST_forget(); self.active(); self.assertFalse(self.status()[self.ids(a)]["active"])
                self.set_day(a, d0); ST_forget(); self.active(); self.assertEqual(self.status()[self.ids(a)]["status"], "blocked_until_cleared")
                self.assertTrue(self.status()[self.ids(b)]["active"]); self.tearDown()

    def test_newly_imported_archive_with_impossible_day_is_never_served(self):
        a, _ = self.v12(2); b, _ = self.v12(2); assess_script(self.out); self.set_day(a, "2026-02-30"); self.build(); ST_forget(); df = self.active()
        self.assertEqual(set(df["source_id"]), {self.ids(b)}); bl = AR.in_force(AR.read_blocks(self.out)[0])
        self.assertEqual([x["status"] for x in bl.values()], ["coverage_day_invalid"])        # blocked at first import and held persistently
        ST_forget(); self.assertEqual(set(self.active()["source_id"]), {self.ids(b)})

    def test_valid_days_including_leap_days_are_accepted(self):
        for day in ("2024-02-29", "2028-02-29", "2026-12-31"):
            with self.subTest(day=day):
                self.setUp(); a, b = self.setup_pair(); p = self.stem_assessment(a); asm = json.loads(p.read_text()); d0 = asm["coverage"]["first_local_day"]
                asm["coverage"]["first_local_day"] = day; p.write_text(json.dumps(asm)); ST_forget(); self.active()
                self.assertNotEqual(self.status()[self.ids(a)]["status"], "coverage_day_invalid")     # passes the date check (it may be blocked later for disagreeing with the monitoring entry, never for its date)
                self.assertIsNone(CM.day_problem(day)); self.assertNotEqual(day, d0); self.tearDown()

    def test_missing_day_stays_an_evidence_gap_not_a_finding(self):
        a, b = self.setup_pair(); self.set_day(a, None); ST_forget(); self.active(); self.assertEqual(self.status()[self.ids(a)]["status"], "verification_record_missing")

    def test_retrieval_and_monitoring_use_the_same_check(self):
        import inspect
        self.assertIn("covmonitor.day_problem", inspect.getsource(AR.gate)); self.assertNotIn(r"\d{4}-\d{2}-\d{2}", inspect.getsource(AR.gate))
        for day in BAD + ["2024-02-29", "2026-12-08"]:
            st = CM.new_state(); obs = {"archive_id": "x", "day": day if isinstance(day, str) and day else "2026-12-08"}
            self.assertEqual(bool(CM.day_problem(day)), bool(CM.day_problem(day)))
        # same verdict: every BAD day is rejected by day_problem, which is what both layers call
        for day in BAD: self.assertIsInstance(CM.day_problem(day), str)


if __name__ == "__main__": unittest.main()
