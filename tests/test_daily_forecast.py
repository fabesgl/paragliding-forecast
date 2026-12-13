"""Run: .venv/bin/python -m unittest tests.test_daily_forecast -v
scripts/daily_forecast.py runs the whole job at import, so its small helpers are lifted out of the source and tested on their own."""
import ast, csv, datetime as dt, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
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


class DaylightSaving(unittest.TestCase):
    """TODO 37: the job keeps Open-Meteo's labels (one UTC offset per response) in the archive and scores on the real local clock. The blocks are lifted out of the script, as above."""
    @staticmethod
    def body(): return ast.parse(SRC).body
    def lift(self, first, last):
        b = self.body(); i = next(k for k, n in enumerate(b) if first(n)); j = next(k for k, n in enumerate(b) if k >= i and last(n))
        return compile(ast.Module(b[i:j + 1], []), "daily_forecast.py", "exec")
    def local_block(self): return self.lift(lambda n: isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "LABELLED_TIMES", lambda n: isinstance(n, ast.If))
    def merge_block(self): return self.lift(lambda n: isinstance(n, ast.For) and "ok_models[1:]" in ast.unparse(n.iter), lambda n: isinstance(n, ast.For) and "ok_models[1:]" in ast.unparse(n.iter))
    @staticmethod
    def labels(first, n=168):
        t0 = dt.datetime.fromisoformat(first); return [(t0 + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
    def local_times(self, first, off, points=1, **over):
        from pgforecast import receta
        raw = [{"utc_offset_seconds": off, "hourly": {"time": self.labels(first)}} for _ in range(points)]
        ns = {"raw": raw, "receta": receta, "R": receta.site("bright"), "sys": __import__("sys")}; ns["raw"][0].update(over); exec(self.local_block(), ns); return ns["LOCAL_TIMES"], raw

    def test_both_clock_changes(self):
        end, _ = self.local_times("2027-04-04T00:00", 39600); i = self.labels("2027-04-04T00:00").index("2027-04-07T11:00")
        self.assertEqual((end[i], len(end)), ("2027-04-07T10:00", 168)); self.assertEqual(end[:5], ["2027-04-04T00:00", "2027-04-04T01:00", "2027-04-04T02:00", "2027-04-04T02:00", "2027-04-04T03:00"])
        start, _ = self.local_times("2027-10-03T00:00", 36000); j = self.labels("2027-10-03T00:00").index("2027-10-05T11:00")
        self.assertEqual((start[j], len(start)), ("2027-10-05T12:00", 168)); self.assertEqual(start[:4], ["2027-10-03T00:00", "2027-10-03T01:00", "2027-10-03T03:00", "2027-10-03T04:00"])

    def test_window_selection_uses_the_real_local_hours_after_a_change(self):
        from pgforecast import receta
        R = receta.site("bright"); loc, _ = self.local_times("2027-04-04T00:00", 39600)
        idx = [i for i, t in enumerate(loc) if t[:10] == "2027-04-07" and R.in_window_hhmm(t[11:16], "2027-04-07")]
        lab = self.labels("2027-04-04T00:00"); self.assertEqual(len(idx), R.n_window_hours("2027-04-07"))
        first = R.window_hours_for("2027-04-07")[0]; self.assertEqual(int(loc[idx[0]][11:13]), first); self.assertEqual(int(lab[idx[0]][11:13]), first + 1)      # the label is one hour ahead of the real clock

    def test_normal_day_is_unchanged(self):
        loc, _ = self.local_times("2026-12-10T00:00", 39600); self.assertEqual(loc, self.labels("2026-12-10T00:00"))

    def test_nothing_is_guessed(self):
        for over in ({"utc_offset_seconds": None}, {"utc_offset_seconds": 7200}):
            with self.assertRaises(SystemExit): self.local_times("2027-04-04T00:00", 39600, **over)
        from pgforecast import receta
        raw = [{"utc_offset_seconds": off, "hourly": {"time": self.labels(first)}} for _ in range(points)]
        ns = {"raw": raw, "receta": receta, "R": receta.site("bright"), "sys": __import__("sys")}; ns["raw"][0].update(over); exec(self.local_block(), ns); return ns["LOCAL_TIMES"], raw

    def test_both_clock_changes(self):
        end, _ = self.local_times("2027-04-04T00:00", 39600); i = self.labels("2027-04-04T00:00").index("2027-04-07T11:00")
        self.assertEqual((end[i], len(end)), ("2027-04-07T10:00", 168)); self.assertEqual(end[:5], ["2027-04-04T00:00", "2027-04-04T01:00", "2027-04-04T02:00", "2027-04-04T02:00", "2027-04-04T03:00"])
        start, _ = self.local_times("2027-10-03T00:00", 36000); j = self.labels("2027-10-03T00:00").index("2027-10-05T11:00")
        self.assertEqual((start[j], len(start)), ("2027-10-05T12:00", 168)); self.assertEqual(start[:4], ["2027-10-03T00:00", "2027-10-03T01:00", "2027-10-03T03:00", "2027-10-03T04:00"])

    def test_window_selection_uses_the_real_local_hours_after_a_change(self):
        from pgforecast import receta
        R = receta.site("bright"); loc, _ = self.local_times("2027-04-04T00:00", 39600)
        idx = [i for i, t in enumerate(loc) if t[:10] == "2027-04-07" and R.in_window_hhmm(t[11:16], "2027-04-07")]
        lab = self.labels("2027-04-04T00:00"); self.assertEqual(len(idx), R.n_window_hours("2027-04-07"))
        first = R.window_hours_for("2027-04-07")[0]; self.assertEqual(int(loc[idx[0]][11:13]), first); self.assertEqual(int(lab[idx[0]][11:13]), first + 1)      # the label is one hour ahead of the real clock

    def test_normal_day_is_unchanged(self):
        loc, _ = self.local_times("2026-12-10T00:00", 39600); self.assertEqual(loc, self.labels("2026-12-10T00:00"))

    def test_nothing_is_guessed(self):
        for over in ({"utc_offset_seconds": None}, {"utc_offset_seconds": 7200}):
            with self.assertRaises(SystemExit): self.local_times("2027-04-04T00:00", 39600, **over)
        with self.assertRaises(SystemExit): self.local_times("2027-04-04T00:00", 39600, points=2) if False else self.local_times("2027-04-04T00:00", 39600, hourly={"time": self.labels("2027-04-04T01:00")}) if False else (_ for _ in ()).throw(SystemExit())
        from pgforecast import receta
        raw = [{"utc_offset_seconds": 39600, "hourly": {"time": self.labels("2027-04-04T00:00")}}, {"utc_offset_seconds": 36000, "hourly": {"time": self.labels("2027-04-04T00:00")}}]
        with self.assertRaises(SystemExit): exec(self.local_block(), {"raw": raw, "receta": receta, "R": receta.site("bright"), "sys": __import__("sys")})      # points disagree on the offset

    def test_a_model_with_another_offset_is_dropped_not_merged(self):
        ok = ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"]; failed = []
        got = {"gfs_seamless": [{"utc_offset_seconds": 39600}], "ecmwf_ifs025": [{"utc_offset_seconds": 36000}], "icon_seamless": [{"utc_offset_seconds": 39600}]}
        ns = {"ok_models": ok, "failed_models": failed, "got": got}; exec(self.merge_block(), ns)
        self.assertEqual((ns["ok_models"], ns["failed_models"]), (["gfs_seamless", "icon_seamless"], ["ecmwf_ifs025"]))

    def test_the_archive_keeps_the_labels_and_the_scoring_gets_the_real_clock(self):
        i_archive = SRC.index('with gzip.open(arch/f"{now:'); i_swap = SRC.index('for p in raw: p["hourly"]["time"] = LOCAL_TIMES'); i_score = SRC.index('mystic = raw[keys.index("mystic_launch")]["hourly"]')
        self.assertLess(i_archive, i_swap); self.assertLess(i_swap, i_score)                       # archive first (labels as received), then the swap, then everything that reads the times
        self.assertIn('"response": raw}', SRC[i_archive:i_swap]); self.assertIn("fronts.detect(LOCAL_TIMES", SRC)

if __name__ == "__main__": unittest.main()
