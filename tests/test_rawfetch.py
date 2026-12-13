"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rawfetch -v
Raw forecast collection for collection-only mode: same request and file format as scripts/daily_forecast.py, and survives every failure."""
import ast, datetime as dt, gzip, json, os, re, tempfile, unittest, importlib
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
from pgforecast import rawfetch, receta

DAILY = (ROOT / "scripts" / "daily_forecast.py").read_text()
def daily_const(name):
    node = next(n for n in ast.parse(DAILY).body if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets))
    return ast.literal_eval(node.value)

class NoDriftFromTheFullJob(unittest.TestCase):
    def test_same_variables_levels_and_request(self):
        self.assertEqual(rawfetch.VARS, daily_const("VARS")); self.assertEqual(rawfetch.LEVELS, daily_const("LEVELS"))
        hourly = next(n for n in ast.parse(DAILY).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "HOURLY")
        self.assertEqual(ast.unparse(hourly.value), "','.join(VARS + [v for v in LEVEL_VARS if v not in VARS])")
        self.assertEqual(rawfetch.LEVEL_VARS, [f"{a}_{l}hPa" for _, l in daily_const("LEVELS") for a in ("wind_speed", "wind_direction", "geopotential_height")])
        for needle in ('"https://api.open-meteo.com/v1/forecast"', "forecast_days=7", 'wind_speed_unit="kmh"', "timeout=60", "range(4)", "10 * (attempt + 1)", "has_values(res)", '"fronts": front_list'):
            self.assertIn(needle, DAILY, needle)
        self.assertEqual(rawfetch.URL, "https://api.open-meteo.com/v1/forecast")
        self.assertEqual(len(rawfetch.HOURLY.split(",")), len(set(rawfetch.HOURLY.split(","))))     # no variable twice
    def test_models_and_points_are_the_jobs(self):
        self.assertEqual(receta.MODELS_DAILY, ["gfs_seamless", "ecmwf_ifs025", "icon_seamless"])

def fake_response(m, keys, hours=("2026-12-06T00:00", "2026-12-06T01:00"), null=False):
    class R:
        status_code = 200; text = ""
        def json(self_):
            return [{"latitude": 1, "hourly": {"time": list(hours), **{f"{v}": [None if null else 1.5] * len(hours) for v in ("wind_speed_10m", "cape")}}} for _ in keys]
    return R()

class Fetch(unittest.TestCase):
    pts = {"a": {"lat": 1, "lon": 2}, "b": {"lat": 3, "lon": 4}}; keys = ["a", "b"]
    def test_suffix_added_and_request_sent_once(self):
        calls = []; get = lambda url, **kw: (calls.append(kw["params"]), fake_response("m", self.keys))[1]
        res = rawfetch.fetch_model("gfs_seamless", self.pts, self.keys, "Australia/Melbourne", get=get, sleep=lambda s: None)
        self.assertEqual(len(calls), 1); self.assertEqual(calls[0]["models"], "gfs_seamless"); self.assertEqual(calls[0]["latitude"], "1,3"); self.assertEqual(calls[0]["timezone"], "Australia/Melbourne")
        self.assertEqual(set(res[0]["hourly"]), {"time", "wind_speed_10m_gfs_seamless", "cape_gfs_seamless"})
    def test_all_null_answer_is_failed_without_retry(self):
        calls = []; get = lambda url, **kw: (calls.append(1), fake_response("m", self.keys, null=True))[1]
        self.assertIsNone(rawfetch.fetch_model("m", self.pts, self.keys, "UTC", get=get, sleep=lambda s: None)); self.assertEqual(len(calls), 1)
    def test_http_errors_and_exceptions_retry_four_times_then_give_up(self):
        import requests
        class Bad: status_code = 503; text = "busy"
        sleeps = []; n = []
        for get in (lambda url, **kw: (n.append(1), Bad())[1], mock.Mock(side_effect=requests.ConnectionError("down")), mock.Mock(side_effect=ValueError("bad json"))):
            n.clear(); sleeps.clear()
            self.assertIsNone(rawfetch.fetch_model("m", self.pts, self.keys, "UTC", get=get, sleep=sleeps.append)); self.assertEqual(sleeps, [10, 20, 30])
            self.assertEqual(len(n) or get.call_count, 4)               # four tries each
    def test_merge_one_model_failed_and_all_failed(self):
        g = rawfetch.fetch_model("gfs_seamless", self.pts, self.keys, "UTC", get=lambda u, **k: fake_response("m", self.keys), sleep=lambda s: None)
        raw, ok, failed = rawfetch.merge({"gfs_seamless": g, "icon_seamless": None}, ["gfs_seamless", "icon_seamless"], self.keys)
        self.assertEqual((ok, failed), (["gfs_seamless"], ["icon_seamless"])); self.assertEqual(len(raw), 2); self.assertIn("wind_speed_10m_gfs_seamless", raw[1]["hourly"])
        self.assertEqual(rawfetch.merge({"gfs_seamless": None}, ["gfs_seamless"], self.keys)[0], None)

class Archive(unittest.TestCase):
    def test_file_format_matches_the_full_job_and_is_never_overwritten(self):
        d = Path(tempfile.mkdtemp()); now = dt.datetime(2026, 12, 6, 8, 46, tzinfo=dt.UTC)
        p = rawfetch.write_archive(d / "forecast_archive", now, {"x": 1}, ["gfs_seamless"], [], ["a"], [{"hourly": {"time": ["t"]}}])
        self.assertEqual(p.name, "2026-12-06T0846Z.json.gz"); j = json.load(gzip.open(p, "rt"))
        self.assertEqual(list(j), ["fetched_utc", "model_runs", "models_ok", "models_failed", "fronts", "points", "response"]); self.assertEqual(j["fronts"], [])
        self.assertEqual(list(j), re.findall(r'"(\w+)":', re.search(r"json\.dump\(\{(.*?)\}, f, separators", DAILY).group(1)))      # same keys, same order as the full job's file
        self.assertIsNone(rawfetch.write_archive(d / "forecast_archive", now, {}, [], [], [], [])); self.assertEqual(json.load(gzip.open(p, "rt"))["model_runs"], {"x": 1})
        self.assertEqual([f.name for f in (d / "forecast_archive").iterdir()], [p.name])            # no .part left behind

class CollectScript(unittest.TestCase):
    def run_main(self, get, runs_json=None, now=None):
        out = tempfile.mkdtemp()
        if runs_json is not None: (Path(out) / "model_runs").mkdir(); (Path(out) / "model_runs" / "latest.json").write_text(runs_json)
        with mock.patch.dict(os.environ, {"PGFORECAST_OUT": out}):
            import sys; sys.path.insert(0, str(ROOT / "scripts"))
            mod = importlib.import_module("collect_forecasts"); mod = importlib.reload(mod)
            rc = mod.main("bright", get=get, sleep=lambda s: None, now=now or dt.datetime(2026, 12, 6, 8, 46, tzinfo=dt.UTC))
        return rc, Path(out)
    def test_archives_all_seven_points_and_three_models_and_touches_nothing_else(self):
        n = []
        def get(url, **kw): n.append(kw["params"]["models"]); return fake_response("m", kw["params"]["latitude"].split(","))
        rc, out = self.run_main(get, runs_json='{"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z"}}')
        self.assertEqual(rc, 0); self.assertEqual(sorted(n), sorted(receta.MODELS_DAILY))
        j = json.load(gzip.open(next((out / "forecast_archive").iterdir()), "rt")); self.assertEqual(len(j["points"]), 7); self.assertEqual(len(j["response"]), 7)
        self.assertEqual(j["models_ok"], receta.MODELS_DAILY); self.assertEqual(j["model_runs"]["ncep_gfs025"]["run_init_utc"], "2026-12-06T00:00Z")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["forecast_archive", "model_runs"])      # no predictions, corrections or docs
    def test_one_model_down_still_archives(self):
        class Bad: status_code = 500; text = "x"
        get = lambda url, **kw: Bad() if kw["params"]["models"] == "icon_seamless" else fake_response("m", kw["params"]["latitude"].split(","))
        rc, out = self.run_main(get); j = json.load(gzip.open(next((out / "forecast_archive").iterdir()), "rt"))
        self.assertEqual((rc, j["models_failed"]), (0, ["icon_seamless"]))
    def test_everything_down_writes_nothing_and_exits_1(self):
        class Bad: status_code = 500; text = "x"
        rc, out = self.run_main(lambda url, **kw: Bad()); self.assertEqual(rc, 1); self.assertFalse((out / "forecast_archive").exists())
    def test_failed_wait_step_means_no_run_information_in_the_archive(self):
        runs = '{"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z"}}'; ok = lambda url, **kw: fake_response("m", kw["params"]["latitude"].split(","))
        with mock.patch.dict(os.environ, {"MODEL_RUNS_UNKNOWN": "true"}): rc, out = self.run_main(ok, runs_json=runs)           # TODO 36: latest.json is from an earlier run
        self.assertEqual((rc, json.load(gzip.open(next((out / "forecast_archive").iterdir()), "rt"))["model_runs"]), (0, {}))
        with mock.patch.dict(os.environ, {"MODEL_RUNS_UNKNOWN": ""}): rc, out = self.run_main(ok, runs_json=runs)               # the workflow passes an empty string when the step succeeded
        self.assertEqual(json.load(gzip.open(next((out / "forecast_archive").iterdir()), "rt"))["model_runs"]["ncep_gfs025"]["run_init_utc"], "2026-12-06T00:00Z")
    def test_unreadable_model_run_file_does_not_stop_the_archive(self):
        rc, out = self.run_main(lambda url, **kw: fake_response("m", kw["params"]["latitude"].split(",")), runs_json="{broken")
        self.assertEqual(rc, 0); self.assertEqual(json.load(gzip.open(next((out / "forecast_archive").iterdir()), "rt"))["model_runs"], {})

if __name__ == "__main__": unittest.main()
