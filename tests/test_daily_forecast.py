"""Run: .venv/bin/python -m unittest tests.test_daily_forecast -v
scripts/daily_forecast.py runs the whole job at import, so its small helpers are lifted out of the source and tested on their own."""
import ast, csv, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "scripts" / "daily_forecast.py").read_text()

def helper(name):
    fn = next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"csv": csv}; exec(compile(ast.Module([fn], []), "daily_forecast.py", "exec"), ns); return ns[name]

class VersionColumn(unittest.TestCase):
    def test_old_log_gets_the_column_once(self):
        add = helper("add_version_column"); d = Path(tempfile.mkdtemp()); p = d / "log.csv"
        p.write_text("a,b\n1,x\n2,\n")
        add(p, ["a", "b", "rules_version"])
        self.assertEqual(p.read_text().splitlines(), ["a,b,rules_version", "1,x,rules-v3", "2,,rules-v3"])
        with p.open("a", newline="") as f: csv.writer(f).writerow([3, "y", "rules-v4"])
        add(p, ["a", "b", "rules_version"])                                          # already has it: untouched
        self.assertEqual(p.read_text().splitlines()[-1], "3,y,rules-v4")
        add(d / "missing.csv", ["a"]); self.assertFalse((d / "missing.csv").exists())

    def test_job_writes_the_version_and_can_pause_creo(self):
        self.assertNotIn('"rules-v3", "+"', SRC); self.assertIn('RULES_VERSION = cfg["rules"]["version"]', SRC)
        self.assertIn('if not CREO_ON: raise RuntimeError', SRC); self.assertIn("if creo and CREO_ON:", SRC)
        import yaml; self.assertEqual(yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text())["creo"], "paused")      # paused 2026-12-01 until Creo is retrained on v3.1_pilot_rules; the job treats anything but "paused" as on (YAML reads a bare off as False, so use paused)


class AllNullModel(unittest.TestCase):
    def test_all_null_answer_is_failed_and_real_data_is_not(self):
        has = helper("has_values")
        nulls = [{"hourly": {"time": ["a", "b"], "temperature_2m_bom_access_global": [None, None]}}]
        self.assertFalse(has(nulls))
        self.assertFalse(has([{"hourly": {"time": ["a"]}}]))                                   # no fields at all
        self.assertTrue(has(nulls + [{"hourly": {"time": ["a"], "wind_speed_10m_x": [None, 3.2]}}]))   # one real value is enough
        self.assertIn("has_values(res)", SRC); self.assertIn("treated as failed", SRC)


class ModelRunsUnknown(unittest.TestCase):
    """TODO 36: when the workflow's wait step failed, `model_runs/latest.json` is from an earlier run and must not even be read (it may be malformed)."""
    def lifted(self):
        body = ast.parse(SRC).body
        i = next(k for k, n in enumerate(body) if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "mr")
        j = next(k for k, n in enumerate(body) if k > i and isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "arch")      # the lines between are the model-run lookup
        return compile(ast.Module(body[i:j], []), "daily_forecast.py", "exec")
    def run_block(self, flag, latest_json):
        import json, os
        out = Path(tempfile.mkdtemp()); (out / "model_runs").mkdir()
        if latest_json is not None: (out / "model_runs" / "latest.json").write_text(latest_json)
        old = os.environ.pop("MODEL_RUNS_UNKNOWN", None)
        try:
            if flag is not None: os.environ["MODEL_RUNS_UNKNOWN"] = flag
            ns = {"OUT": out, "os": os, "json": json}; exec(self.lifted(), ns); return ns["runs"]
        finally:
            os.environ.pop("MODEL_RUNS_UNKNOWN", None)
            if old is not None: os.environ["MODEL_RUNS_UNKNOWN"] = old
    def test_malformed_metadata_does_not_crash_when_the_flag_is_set(self):
        for bad in ("{broken", "", "[1, 2", "\x00\x01"): self.assertEqual(self.run_block("true", bad), {}, repr(bad))
        self.assertEqual(self.run_block("true", None), {})                                       # missing file: also {}
    def test_valid_metadata_is_kept_when_the_flag_is_not_set(self):
        good = '{"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z"}}'
        self.assertEqual(self.run_block("true", good), {})                                       # flag set: ignored even when valid
        self.assertEqual(self.run_block("", good)["ncep_gfs025"]["run_init_utc"], "2026-12-06T00:00Z")     # the workflow passes "" when the wait step succeeded
        self.assertEqual(self.run_block(None, good)["ncep_gfs025"]["run_init_utc"], "2026-12-06T00:00Z")
        self.assertEqual(self.run_block(None, None), {})

if __name__ == "__main__": unittest.main()
