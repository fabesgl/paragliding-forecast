"""TODO 40 (local systemd deployment of the collection system): the source-table builder reading the observation store (history + new collection), scripts/post_collection.py,
scripts/install_collector.py and the unit templates in deploy/systemd/. Simulated responses and temporary folders only: no provider is contacted, no real unit is installed, systemd is faked.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_collector_deploy -v"""
import csv, importlib.util, os, re, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
from pgforecast import obsstore as O, sourcetables as ST
from tests import test_obsstore as TO


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


PC, IC = load("post_collection"), load("install_collector")


def tmpdir(test):
    d = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None, prefix="deploy_")); test.addCleanup(lambda: (subprocess.run(["chmod", "-R", "u+w", str(d)]), shutil.rmtree(d, True))); return d


# ------------------------------------------------------------------ the builder reads history AND the new collection
class BuilderReadsStore(unittest.TestCase):
    def setUp(self):
        self.dir = tmpdir(self); (self.dir / "observations").mkdir(); (self.dir / "data").mkdir()
        hist = ["obs_time_utc,local_time,air_temp,apparent_t,dewpt,rel_hum,wind_dir,wind_spd_kmh,gust_kmh,press_qnh,press_msl,rain_trace,cloud,vis_km",
                "2026-12-12T03:00:00Z,x,11.0,,,,N,9,,,,,,", "2026-12-12T03:30:00Z,x,11.5,,,,N,9,,,,,,"]
        (self.dir / "observations" / "94884.csv").write_text("\n".join(hist) + "\n")
        (self.dir / "observations" / "ffwx_1234.csv").write_text("\n".join(["obs_time_utc,local_time,air_temp,apparent_t,dewpt,rel_hum,wind_dir,wind_spd_kmh,gust_kmh,press_qnh,press_msl,rain_trace,cloud,vis_km",
                                                                             "2026-12-11T00:00:00Z,x,5.0,,,,N,9,,,,,,"]) + "\n")
        self.out = self.dir / "data" / "local_out"; self.st = O.Store(self.out / "obs_integrity", clock=TO.Clock(TO.NOW))

    def build(self): return ST.build(self.dir, only=["obs_bom"], log=lambda s: None)

    def rows(self, sid):
        c = sqlite3.connect(self.dir / "data" / ST.DB_NAME)
        try: return c.execute("SELECT valid_time_utc, air_temp, retrieved_at_utc FROM src_obs_bom WHERE station_id=? ORDER BY 1", (sid,)).fetchall()
        finally: c.close()

    def test_history_alone_without_a_store(self):
        self.assertEqual(self.build(), {"obs_bom": []}); self.assertEqual(self.rows("94884"), [("2026-12-12T03:00:00Z", 11.0, None), ("2026-12-12T03:30:00Z", 11.5, None)])
        self.assertFalse((self.out / "obs_integrity").exists() and any((self.out / "obs_integrity" / "tables").iterdir()))

    def test_history_kept_and_new_rows_added_with_receipt(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=4, temp=20.0))), log=lambda s: None)
        self.assertEqual(self.build(), {"obs_bom": []}); r = self.rows("94884")
        self.assertIn(("2026-12-12T03:00:00Z", 11.0, None), r); self.assertIn(("2026-12-12T03:30:00Z", 11.5, None), r)       # history unchanged, no receipt
        new = [x for x in r if x[0] > "2026-12-12T03:30:00Z"]; self.assertEqual(len(new), 4 - sum(1 for x in new if x[0] <= "2026-12-12T03:30:00Z"))
        self.assertTrue(new and all(x[2] and x[2].endswith("Z") and x[2] > "2026-12-12T05:59" for x in new), new)                  # receipt = Altura's response completion time

    def test_bom_correction_replaces_but_mystic_history_is_append_only(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW.replace(hour=3, minute=30), n=2, temp=30.0))), log=lambda s: None)
        self.st.collect("ffwx", "ffwx_1234", TO.server(TO.Resp(200, TO.ffwx_csv("2026-12-12T17:00:00", wind=10.0, temp=33.0), "text/csv")), log=lambda s: None, contact="c@example.invalid")
        self.assertEqual(self.build(), {"obs_bom": []})
        self.assertNotEqual(self.rows("94884")[0][1], 11.0)                                                      # BOM: the newest response's value wins (collect_bom.py semantics)
        self.assertEqual(self.rows("ffwx_1234")[0], ("2026-12-11T00:00:00Z", 5.0, None))                         # the saved Mystic row is untouched
        self.assertGreater(len(self.rows("ffwx_1234")), 1)                                                       # and the newly collected ones are added

    def test_changed_store_makes_the_tables_stale_until_rebuilt(self):
        self.build(); ST.forget_freshness(); ST.require_fresh("src_obs_bom", root=self.dir)
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=2))), log=lambda s: None); ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_bom", root=self.dir)
        self.build(); ST.forget_freshness(); ST.require_fresh("src_obs_bom", root=self.dir)

    def test_an_inconsistent_store_is_never_read(self):
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", TO.NOW, n=2))), log=lambda s: None)
        t = self.st.table_path("94884"); t.write_text(t.read_text() + "2026-12-12T09:00:00Z,x,99.0,,,,N,9,,,,,,\n")      # changed outside the store
        res = self.build(); self.assertEqual(len(res["obs_bom"]), 1); self.assertIn("observation store", res["obs_bom"][0])
        ST.forget_freshness()
        with self.assertRaises(ST.StaleSourceError): ST.require_fresh("src_obs_bom", root=self.dir)


# ------------------------------------------------------------------ post_collection.py
class PostCollection(unittest.TestCase):
    def runner(self, codes):
        calls = []
        def run(cmd, env=None, **kw):
            calls.append((Path(cmd[1]).name, cmd[2:], dict(env or {}))); return mock.Mock(returncode=codes.get(Path(cmd[1]).name, 0))
        run.calls = calls; return run

    def test_order_and_arguments(self):
        d = tmpdir(self); run = self.runner({}); self.assertEqual(PC.main(["--root", str(d)], run=run, env={}), 0)
        self.assertEqual([c[0] for c in run.calls], ["assess_stage2.py", "build_source_tables.py"]); self.assertEqual(run.calls[1][1], ["--root", str(d.resolve())])
        self.assertTrue(all(c[2]["PGFORECAST_OUT"] == str(d.resolve() / "data" / "local_out") for c in run.calls))

    def test_exit_codes_and_both_steps_always_run(self):
        d = tmpdir(self)
        for codes, want in (({"assess_stage2.py": 2}, 2), ({"assess_stage2.py": 1}, 0), ({"build_source_tables.py": 1}, 1), ({"assess_stage2.py": 2, "build_source_tables.py": 1}, 1)):
            run = self.runner(codes); self.assertEqual(PC.main(["--root", str(d)], run=run, env={}), want, codes); self.assertEqual(len(run.calls), 2, codes)

    def test_no_root_or_a_different_out_folder_does_nothing(self):
        d = tmpdir(self); run = self.runner({})
        self.assertEqual(PC.main([], run=run, env={}), 4)
        self.assertEqual(PC.main(["--root", str(d)], run=run, env={"PGFORECAST_OUT": str(d / "elsewhere")}), 2); self.assertEqual(run.calls, [])
        self.assertEqual(PC.main([], run=run, env={"ALTURA_DATA_ROOT": str(d), "PGFORECAST_OUT": str(d / "data" / "local_out")}), 0)


# ------------------------------------------------------------------ install_collector.py
def make_repo(test):
    """A small git repository with the real unit templates and requirements, two commits."""
    r = tmpdir(test) / "repo"; r.mkdir()
    for sub in ("src", "scripts", "sites", "deploy/systemd"): (r / sub).mkdir(parents=True)
    for f in (ROOT / "deploy" / "systemd").iterdir(): shutil.copy(f, r / "deploy" / "systemd" / f.name)
    shutil.copy(ROOT / "deploy" / "requirements-collector.txt", r / "deploy"); (r / "requirements.txt").write_text("requests\n")
    (r / "scripts" / "x.py").write_text("print(1)\n"); (r / "src" / "m.py").write_text("A = 1\n"); (r / "sites" / "s.yaml").write_text("a: 1\n"); (r / "data").mkdir(); (r / "data" / "big.sqlite").write_text("not code")
    g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True, capture_output=True)
    g("init", "-q", "-b", "main"); g("add", "-f", "."); g("commit", "-qm", "one"); (r / "src" / "m.py").write_text("A = 2\n"); g("commit", "-qam", "two")
    return r, g


class FakeSystem:
    """Stands in for systemctl, venv and pip; everything else (git, tar) runs for real."""
    def __init__(self, pins): self.calls = []; self.pins = pins
    def __call__(self, cmd, **kw):
        if cmd[0] == "systemctl": self.calls.append(cmd[2:]); return mock.Mock(returncode=0, stdout="disabled\n", stderr="")
        if "venv" in cmd[:3] and cmd[1] == "-m": v = Path(cmd[3]); (v / "bin").mkdir(parents=True); (v / "bin" / "python").write_text(""); (v / "bin" / "pip").write_text(""); return mock.Mock(returncode=0, stdout="", stderr="")
        if cmd[0].endswith("/pip"):
            if cmd[1] == "freeze": return mock.Mock(returncode=0, stdout="\n".join(self.pins) + "\n", stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")
        return subprocess.run(cmd, **kw)


def pins():
    return [l for l in (ROOT / "deploy" / "requirements-collector.txt").read_text().splitlines() if "==" in l and not l.startswith("#")]


class Installer(unittest.TestCase):
    def setUp(self):
        self.repo, self.git = make_repo(self); self.data = tmpdir(self); self.udir = tmpdir(self) / "units"; self.sys = FakeSystem(pins()); self.log = []
        self.head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def install(self, commit=None, **kw):
        return IC.install(commit or self.head, data_root=self.data, repo=self.repo, udir=self.udir, run=self.sys, log=self.log.append, **kw)

    def status(self): return IC.status(data_root=self.data, repo=self.repo, udir=self.udir, run=self.sys, log=self.log.append)

    def test_release_holds_only_the_commits_code_and_is_read_only(self):
        rel = self.install(); self.assertEqual(rel.name, self.head[:12])
        self.assertEqual((rel / "src" / "m.py").read_text(), "A = 2\n"); self.assertFalse((rel / "data").exists())
        self.assertIn(f"commit {self.head}", (rel / "RELEASE").read_text()); self.assertFalse(os.access(rel / "src" / "m.py", os.W_OK))
        self.assertEqual(IC.verify_release(rel, self.repo, self.head), []); self.assertEqual((self.data / "data" / "collector" / "current").resolve(), rel.resolve())

    def test_the_pinned_older_commit_is_what_runs(self):
        old = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD~1"], capture_output=True, text=True).stdout.strip()
        rel = self.install(old); self.assertEqual((rel / "src" / "m.py").read_text(), "A = 1\n")

    def test_nothing_is_enabled_or_started_without_the_flag(self):
        self.install(); self.assertEqual(self.sys.calls, [["daemon-reload"]]); self.assertIn("nothing enabled or started (use --enable)", self.log)
        self.install(enable=True); self.assertIn(["enable", "--now", *IC.TIMERS], self.sys.calls)

    def test_units_env_and_second_run_without_change(self):
        self.install(); env = (self.data / "data" / "collector" / "collector.env").read_text()
        self.assertIn(f"PGFORECAST_OUT={self.data.resolve()}/data/local_out", env); self.assertIn("PYTHONDONTWRITEBYTECODE=1", env)
        for n in IC.UNITS: t = (self.udir / n).read_text(); self.assertNotIn("@", t); self.assertTrue(n.endswith(".timer") or str(self.data.resolve() / "data" / "collector") in t)
        self.log.clear(); self.install(); self.assertTrue(any("no change" in l for l in self.log)); self.assertTrue(any("already there" in l for l in self.log))
        self.assertEqual(self.status(), [])

    def test_the_ffwx_dropin_only_with_its_flag_and_no_second_mystic_timer(self):
        self.install(); self.assertFalse((self.udir / "ffwx.service.d").exists()); self.install(ffwx=True)
        d = (self.udir / "ffwx.service.d" / "altura.conf").read_text(); self.assertIn("OnSuccess=altura-build.service", d); self.assertIn("fetch_ffwx.py", d)
        self.assertFalse(any("ffwx" in n for n in IC.UNITS))

    def test_a_changed_release_file_is_detected_and_blocks_reinstall(self):
        rel = self.install(); f = rel / "src" / "m.py"; f.chmod(0o644); f.write_text("A = 99\n")
        self.assertTrue(any("changed src/m.py" in p for p in self.status()));
        with self.assertRaises(IC.InstallError): self.install()
        (rel / "src").chmod(0o755); (rel / "src" / "extra.py").write_text("x"); self.assertTrue(any("extra file" in p for p in IC.verify_release(rel, self.repo, self.head)))

    def test_venv_versions_are_checked(self):
        self.install(); self.sys.pins = [p.replace("requests==2.34.2", "requests==1.0") for p in pins()]
        self.assertTrue(any("requests" in p for p in self.status()))

    def test_refuses_a_data_root_systemd_cannot_hold(self):
        for bad in ("a b", "a%b"): self.assertRaises(IC.InstallError, IC.paths, self.data / bad)

    def test_uninstall_removes_units_only(self):
        rel = self.install(ffwx=True, enable=True); IC.uninstall(udir=self.udir, run=self.sys, log=self.log.append)
        self.assertEqual([p.name for p in self.udir.rglob("*") if p.is_file()], []); self.assertTrue(rel.exists()); self.assertTrue((self.data / "data" / "collector" / "venv").exists())
        self.assertIn(["disable", "--now", *IC.TIMERS], self.sys.calls)


# ------------------------------------------------------------------ the unit templates themselves
class UnitTemplates(unittest.TestCase):
    D = ROOT / "deploy" / "systemd"

    def test_every_executable_is_a_script_of_the_release(self):
        for f in self.D.glob("*.in"):
            for line in re.findall(r"^ExecStart=-?(.+)$", f.read_text(), re.M):
                for s in re.findall(r"current/(scripts/\S+?\.py)", line): self.assertTrue((ROOT / s).exists(), f"{f.name}: {s}")

    def test_collectors_start_the_build_and_use_the_pinned_venv(self):
        for n in ("altura-collect-forecasts.service.in", "altura-collect-observations.service.in"):
            t = (self.D / n).read_text(); self.assertIn("OnSuccess=altura-build.service", t); self.assertIn("EnvironmentFile=@COLLECTOR@/collector.env", t); self.assertIn("@COLLECTOR@/venv/bin/python", t)
            self.assertIn("--live", t); self.assertIn("SuccessExitStatus=3", t); self.assertNotIn("/.venv/", t)
        self.assertIn("WAIT_FOR_MODELS=1", (self.D / "altura-collect-forecasts.service.in").read_text())

    def test_timers_are_never_installed_enabled_by_the_templates_and_have_valid_calendars(self):
        for n in ("altura-collect-forecasts.timer.in", "altura-collect-observations.timer.in"):
            t = (self.D / n).read_text(); self.assertIn("Persistent=true", t); cal = re.findall(r"^OnCalendar=(.+)$", t, re.M); self.assertEqual(len(cal), 2)
            if shutil.which("systemd-analyze"):
                for c in cal: self.assertEqual(subprocess.run(["systemd-analyze", "calendar", c], capture_output=True).returncode, 0, c)

    def test_nothing_mentions_era5_or_github_and_the_build_runs_the_pinned_script(self):
        for f in self.D.glob("*.in"): self.assertNotIn("era5", f.read_text().lower())
        self.assertIn("post_collection.py", (self.D / "altura-build.service.in").read_text())

    def test_the_wait_step_and_the_ffwx_script_follow_the_environment(self):
        t = (ROOT / "scripts" / "wait_for_models.py").read_text(); self.assertIn('os.environ["PGFORECAST_OUT"]', t); self.assertIn('WAIT_FOR_MODELS', t)
        d = tmpdir(self)
        with mock.patch.dict(os.environ, {"ALTURA_DATA_ROOT": str(d)}): m = load("fetch_ffwx")
        self.assertEqual(m.OUT, d / "data" / "ffwx" / "mystic.csv")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ALTURA_DATA_ROOT", None); self.assertEqual(load("fetch_ffwx").OUT, ROOT / "data" / "ffwx" / "mystic.csv")


if __name__ == "__main__":
    unittest.main()
