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
