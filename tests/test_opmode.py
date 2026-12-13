"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_opmode -v
Operating mode (forecasting / collection_only), the collection-only scripts and the workflow gating (2026-12-06)."""
import os, subprocess, sys, tempfile, unittest, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
from pgforecast import opmode

class Resolve(unittest.TestCase):
    def test_default_is_forecasting_when_nothing_is_set(self):
        self.assertEqual(opmode.resolve({}, None)[0], "forecasting"); self.assertEqual(opmode.resolve(None, "")[0], "forecasting")
    def test_file_value(self):
        self.assertEqual(opmode.resolve({"operating_mode": "collection_only"}, None)[0], "collection_only")
        self.assertEqual(opmode.resolve({"operating_mode": "forecasting"}, None)[0], "forecasting")
    def test_variable_beats_file_both_ways_and_empty_variable_is_ignored(self):
        self.assertEqual(opmode.resolve({"operating_mode": "collection_only"}, "forecasting")[0], "forecasting")
        self.assertEqual(opmode.resolve({"operating_mode": "forecasting"}, "collection_only")[0], "collection_only")
        self.assertEqual(opmode.resolve({"operating_mode": "collection_only"}, "")[0], "collection_only")
    def test_spelling_variants(self):
        for v in ("Collection-Only", " COLLECTION_ONLY ", "collection only"): self.assertEqual(opmode.resolve({}, v)[0], "collection_only")
    def test_unknown_value_never_turns_forecasting_on(self):
        for env, cfg in ((None, {"operating_mode": "off"}), ("paused", {"operating_mode": "forecasting"}), ("false", {})):
            mode, why = opmode.resolve(cfg, env); self.assertEqual(mode, "collection_only"); self.assertIn("not one of", why)
    def test_live_site_file_is_collection_only_until_reactivated(self):
        cfg = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text()); self.assertEqual(cfg["operating_mode"], "collection_only")

class Script(unittest.TestCase):
    def run_script(self, env_mode, site="bright"):
        out = tempfile.mktemp(); env = {k: v for k, v in os.environ.items() if k != "OPERATING_MODE"}; env["GITHUB_OUTPUT"] = out
        if env_mode is not None: env["OPERATING_MODE"] = env_mode
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "operating_mode.py"), site], capture_output=True, text=True, env=env, cwd=tempfile.gettempdir())
        return r, (Path(out).read_text() if Path(out).exists() else "")
    def test_outputs_for_the_workflow(self):
        r, o = self.run_script(None); self.assertEqual(r.returncode, 0); self.assertIn("forecasting=false", o); self.assertIn("mode=collection_only", o)
        r, o = self.run_script("forecasting"); self.assertIn("forecasting=true", o); self.assertIn("mode=forecasting", o)
    def test_unreadable_site_file_is_collection_only_and_does_not_fail(self):
        r, o = self.run_script("forecasting", site="no_such_site"); self.assertEqual(r.returncode, 0); self.assertIn("forecasting=false", o)

class Workflow(unittest.TestCase):
    steps = {(s.get("id") or s.get("name") or s.get("uses") or ""): s for s in yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_text())["jobs"]["update"]["steps"]}
    def step(self, start): return next(s for s in self.steps.values() if str(s.get("name", "")).startswith(start))
    def test_forecast_products_only_run_when_forecasting(self):
        for name in ("Update bias corrections", "Weighting review", "Valley-wind calibration", "Install LightGBM"):
            self.assertEqual(self.step(name).get("if"), "steps.mode.outputs.forecasting == 'true'", name)
        self.assertTrue(self.step("Fetch forecasts, score").get("if").startswith("steps.mode.outputs.forecasting == 'true' && "))      # TODO 36: and the correction update succeeded
    def test_collection_steps_run_unless_forecasting_is_explicitly_on(self):
        for name in ("Collect raw forecasts only", "Dashboard notice"): self.assertEqual(self.step(name).get("if"), "steps.mode.outputs.forecasting != 'true'", name)
    def test_observation_and_model_run_logging_never_depend_on_the_mode(self):
        for name in ("Collect BOM", "Collect Mystic", "Check the saved observations", "Wait for the newest"): self.assertNotIn("if", self.step(name), name)
        self.assertEqual(self.step("Commit new data").get("if"), "always()")             # TODO 36: committed whatever failed before
    def test_mode_step_cannot_stop_the_job(self):
        self.assertTrue(self.step("Operating mode").get("continue-on-error"))
    def test_a_failed_collection_step_fails_the_run_after_committing(self):
        order = list(self.steps); cond = self.step("Fail the run")["if"]
        for sid in ("mode", "bom", "ffwx", "corrections", "wait", "fc", "collect", "collect_fallback", "suspended"): self.assertIn(f"steps.{sid}.outcome == 'failure'", cond)
        commit = next(i for i, k in enumerate(order) if k.startswith("Commit new data")); self.assertLess(order.index("collect"), commit); self.assertEqual(order[-1][:13], "Fail the run ")
    def test_collection_steps_are_independent_of_each_other(self):
        for sid in ("collect", "suspended"): self.assertTrue(self.steps[sid].get("continue-on-error"))

class FailureIsolation(unittest.TestCase):
    """TODO 36: static checks of daily.yml. The behaviour itself is exercised by the workflow replay (tests/stage5_workflow_replay.py, STAGE5_REPLAY=1)."""
    wf = yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_text())["jobs"]["update"]["steps"]
    def idx(self, start): return next(i for i, s in enumerate(self.wf) if str(s.get("name", "")).startswith(start))
    def test_every_step_between_setup_and_the_commit_is_isolated(self):
        for s in self.wf[self.idx("Operating mode"):self.idx("Commit new data")]:
            self.assertTrue(s.get("continue-on-error"), s.get("name"))                    # one failure cannot skip a later step
    def test_the_commit_and_the_final_check_run_after_any_failure_and_in_that_order(self):
        c, f = self.idx("Commit new data"), self.idx("Fail the run")
        self.assertEqual((f, self.wf[c].get("if"), self.wf[f]["if"][:9]), (len(self.wf) - 1, "always()", "always() "))
        self.assertGreater(f, c)
    def test_temporary_part_files_are_never_added(self):
        run = self.wf[self.idx("Commit new data")]["run"]; add = next(l for l in run.splitlines() if "git add" in l)
        self.assertIn(":(exclude,glob)**/*.part", add)
        for d in ("observations", "forecast_archive", "predictions", "model_runs", "corrections", "docs"): self.assertIn(d, add)
    def test_a_failed_wait_step_marks_the_model_runs_unknown_for_every_archive_writer(self):
        for sid in ("collect", "fc", "collect_fallback"):
            st = next(s for s in self.wf if s.get("id") == sid); self.assertIn("steps.wait.outcome == 'failure'", st["env"]["MODEL_RUNS_UNKNOWN"], sid)
    def test_without_a_correction_update_nothing_is_published_but_the_raw_forecasts_are_collected(self):
        fc = next(s for s in self.wf if s.get("id") == "fc"); fb = next(s for s in self.wf if s.get("id") == "collect_fallback")
        self.assertIn("steps.corrections.outcome == 'success'", fc["if"]); self.assertIn("steps.corrections.outcome != 'success'", fb["if"])
        self.assertEqual(fb["run"], "python scripts/collect_forecasts.py bright")         # the collection-only archive writer, never the dashboard
    def test_the_mystic_step_has_an_id_so_its_failure_is_reported(self):
        self.assertTrue(any(s.get("id") == "ffwx" and s.get("continue-on-error") for s in self.wf))

class NothingForecastIsImported(unittest.TestCase):
    def test_collection_scripts_do_not_import_scoring_code(self):
        for f in ("collect_forecasts.py", "write_suspended_page.py", "operating_mode.py"):
            s = (ROOT / "scripts" / f).read_text()
            for bad in ("rules", "corrections", "creo", "blend", "sidebyside", "daily_forecast"): self.assertNotIn(f"import {bad}", s.replace("from pgforecast import", "import"), (f, bad))
        for f in ("rawfetch.py", "opmode.py"):
            s = (ROOT / "src" / "pgforecast" / f).read_text()
            for bad in ("from . import rules", "from .rules", "creo", "corrections", "fronts"): self.assertNotIn(f"import {bad}", s, (f, bad))

if __name__ == "__main__": unittest.main()
