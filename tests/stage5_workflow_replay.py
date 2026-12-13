"""Collection-integrity Stage 5: LOCAL, ISOLATED replay of .github/workflows/daily.yml (NOT deployment verification; GitHub Actions itself is not involved).
Run: .venv/bin/python tests/stage5_workflow_replay.py <empty work folder> [--json] [--only name,name] [--rev <commit>]
(--rev replays the workflow and scripts of that commit instead of main's tip: used to show that a scenario detects the behaviour a later commit fixed.)
Used by tests/test_stage5.py (S7WorkflowReplay, STAGE5_REPLAY=1). Not a test module itself.

What it does, per scenario:
  * `git clone --bare` of this repository's COMMITTED main (working-tree edits are not replayed) into <work>/<scenario>/remote.git, then a normal clone of that as the runner checkout,
    so the workflow's own `git pull --rebase && git push` runs for real against a throw-away local remote. The real repository is only read.
  * The steps of daily.yml are executed in order with GitHub's rules as they apply to this file: `uses:` steps are replaced (the clone is the checkout, the project .venv is Python);
    `run:` steps run with `bash --noprofile --norc -eo pipefail`; `if:` expressions over steps.<id>.outputs/outcome and the status functions always(), success(), failure(), cancelled() are
    evaluated (an `if` without a status function means success() && ..., as on GitHub); continue-on-error keeps the job going while the step's outcome is 'failure'; GITHUB_OUTPUT, GITHUB_ACTIONS=true and GITHUB_EVENT_NAME=schedule are set;
    ${{ vars.* }}/${{ secrets.* }} come from the scenario (empty otherwise; `${{ <step outcome test> && 'x' || 'y' }}` is evaluated). `pip` is a no-op shim (no installation).
  * NETWORK: a sitecustomize module loaded by every Python process blocks every socket connection and answers requests.get with SIMULATED providers (Open-Meteo forecast in both the
    operational format and the Stage 1-3 format, Open-Meteo meta.json, BOM, FreeFlightWx with a station CSV unless the scenario says "unreachable"). Every call is logged; a socket attempt is a problem.
The operational workflow file and scripts are never modified; only the scenario's own clone is written."""
import datetime as dt, json, os, re, shutil, subprocess, sys, textwrap
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import coverage_register as REG, rawfetch, receta          # noqa: E402

PY = ROOT / ".venv" / "bin" / "python"
VARS = rawfetch.HOURLY.split(",")
LIMITS = {m: sorted(REG.unavailable_map()[m]) for m in receta.MODELS_DAILY}
UNITS = {m: {v: REG.expected_unit(m, v) for v in VARS} for m in receta.MODELS_DAILY}

SITECUSTOMIZE = r'''
# Stage 5 replay network stub (generated; lives only in the scratch folder). Blocks sockets; simulates providers.
import datetime as _dt, json as _json, os as _os, socket as _socket
_SC = _json.loads(_os.environ.get("STAGE5_SCENARIO", "{}")); _LOG = _os.environ.get("STAGE5_NETLOG"); _FIX = _json.loads(_os.environ.get("STAGE5_FIXTURE", "{}"))
def _log(d):
    if _LOG:
        with open(_LOG, "a") as f: f.write(_json.dumps(d) + "\n")
def _refuse(*a, **k):
    _log({"kind": "SOCKET_ATTEMPT_BLOCKED", "pid": _os.getpid()}); raise OSError("Stage 5 replay: network access blocked")
_socket.socket.connect = _refuse; _socket.create_connection = _refuse
if _SC.get("fail_archive_rename"):
    _real_replace = _os.replace
    def _replace(src, dst, *a, **k):
        if str(dst).endswith(".json.gz") and "forecast_archive" in str(dst): _log({"kind": "SIMULATED_RENAME_FAILURE", "dst": str(dst)}); raise OSError(28, "No space left on device (simulated)")
        return _real_replace(src, dst, *a, **k)
    _os.replace = _replace
try:
    import requests as _rq
except Exception:
    _rq = None
if _rq is not None:
    from zoneinfo import ZoneInfo as _Z
    class _R:
        def __init__(self, status, body, ctype="application/json"):
            self.status_code = status; self.text = body; self.content = body.encode("utf-8"); self.headers = {"content-type": ctype}
        def json(self): return _json.loads(self.text)
        def raise_for_status(self):
            if self.status_code >= 400: raise _rq.HTTPError(f"HTTP {self.status_code} (simulated)")
    def _entries(params):
        m = params["models"]; lats = str(params["latitude"]).split(","); lons = str(params["longitude"]).split(","); hv = params["hourly"].split(","); lim = set(_FIX["limits"].get(m, []))
        if "start_hour" in params:                                  # Stage 1-3 request: UTC, start_hour..end_hour inclusive (observed live 2026-12-06), explicit location ids
            s = _dt.datetime.fromisoformat(params["start_hour"]); e = _dt.datetime.fromisoformat(params["end_hour"]); n = int((e - s).total_seconds() // 3600) + 1
            times = [(s + _dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(n)]; tz, ab, off = "GMT", "GMT", 0
            ids = [int(x) for x in str(params.get("location_id", "")).split(",") if x] or None
        else:                                                       # operational request: forecast_days=7 in the site zone, ONE request-time offset for the whole response
            z = _Z(params["timezone"]); now = _dt.datetime.now(z); off = int(now.utcoffset().total_seconds()); d0 = _dt.datetime(now.year, now.month, now.day)
            times = [(d0 + _dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(24 * int(params["forecast_days"]))]; tz, ab = params["timezone"], now.tzname(); ids = None
        out = []
        for i in range(len(lats)):
            e = {"latitude": float(lats[i]) + 0.02, "longitude": float(lons[i]) - 0.02, "generationtime_ms": 1.0, "utc_offset_seconds": off, "timezone": tz, "timezone_abbreviation": ab,
                 "elevation": 500.0 + i, "hourly_units": {"time": "iso8601", **{v: _FIX["units"][m].get(v) for v in hv}}, "hourly": {"time": list(times)}}
            if ids: e["location_id"] = ids[i]
            elif i: e["location_id"] = i
            for j, v in enumerate(hv): e["hourly"][v] = [None if v in lim else float(1000 * i + 10 * j + h) for h in range(len(times))]
            out.append(e)
        return out
    def _get(url, params=None, **kw):
        params = dict(params or {}); u = str(url)
        if "api.open-meteo.com/v1/forecast" in u:
            m = params.get("models"); beh = _SC.get("forecast", {}).get(m, "ok"); fmt = "stage" if "start_hour" in params else "operational"
            _log({"kind": "open-meteo forecast", "model": m, "format": fmt, "behaviour": beh})
            if beh == "timeout": raise _rq.exceptions.ConnectTimeout("simulated timeout")
            if beh == "503": return _R(503, "service busy (simulated)", "text/plain")
            return _R(200, _json.dumps(_entries(params)))
        if u.endswith("/static/meta.json"):
            _log({"kind": "open-meteo meta", "url_model": u.split("/data/")[1].split("/")[0], "behaviour": _SC.get("meta", "ok")})
            if _SC.get("meta", "ok") != "ok": raise _rq.exceptions.ConnectionError("simulated: metadata unreachable")
            now = _dt.datetime.now(_dt.UTC); init = now.replace(minute=0, second=0, microsecond=0); init = init.replace(hour=init.hour // 6 * 6)
            return _R(200, _json.dumps({"last_run_initialisation_time": int(init.timestamp()), "last_run_availability_time": int(init.timestamp()) + 60}))
        if "bom.gov.au" in u:
            _log({"kind": "bom", "behaviour": _SC.get("bom", "ok")})
            if _SC.get("bom", "ok") != "ok": raise _rq.exceptions.ConnectionError("simulated: BOM unreachable")
            t = _dt.datetime.now(_dt.UTC).replace(second=0, microsecond=0); t = t.replace(minute=t.minute // 30 * 30)
            row = {"aifstime_utc": t.strftime("%Y%m%d%H%M%S"), "local_date_time_full": t.strftime("%Y%m%d%H%M%S"), "air_temp": 20.1, "apparent_t": 19.0, "dewpt": 5.0, "rel_hum": 40,
                   "wind_dir": "NW", "wind_spd_kmh": 9, "gust_kmh": 15, "press_qnh": 1015.2, "press_msl": 1015.0, "rain_trace": "0.0", "cloud": "-", "vis_km": "10"}
            return _R(200, _json.dumps({"observations": {"data": [row]}}))
        if "freeflightwx" in u:
            beh = _SC.get("ffwx", "ok"); _log({"kind": "freeflightwx", "behaviour": beh})
            if beh != "ok": raise _rq.exceptions.ConnectionError("simulated: FreeFlightWx unreachable")
            end = _dt.datetime.now(_Z("Australia/Melbourne")).replace(tzinfo=None, microsecond=0); t = end - _dt.timedelta(hours=3); rows = []        # station CSV: local naive times, newest first, a reading every 11 s
            while t <= end: rows.append(f"{t:%Y-%m-%d %H:%M:%S},10.0,15.0,5.0,90,102400,20.0,10.0"); t += _dt.timedelta(seconds=11)
            return _R(200, "Date_Time,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,realQNH,Tempc,DewPoint\n" + "\n".join(reversed(rows)) + "\n", "text/csv")
        _log({"kind": "UNEXPECTED_URL", "url": u}); raise _rq.exceptions.ConnectionError("Stage 5 replay: unexpected URL")
    _rq.get = _get; _rq.api.get = _get
    def _sess(self, method, url, **kw): return _get(url, **kw)
    _rq.Session.request = _sess
'''

SCENARIOS = {
    "A_normal":           {"scenario": {}, "vars": {}},
    # B runs as a MANUAL run: in a scheduled run wait_for_models.py keeps waiting (up to 75 min, 5-min sleeps) while the metadata is unreachable; the replay does not sit through that
    "B_provider_outage":  {"scenario": {"forecast": {m: "503" for m in receta.MODELS_DAILY}, "meta": "error", "bom": "error"}, "vars": {}, "event": "workflow_dispatch"},
    "C_partial_gfs_down": {"scenario": {"forecast": {"gfs_seamless": "timeout"}}, "vars": {}},
    "D_wait_step_crash":  {"scenario": {}, "vars": {}, "readonly_dirs": ["model_runs"]},                  # the run-check step cannot write its output (TODO 36: the rest must carry on)
    "E_archive_rename_fails": {"scenario": {"fail_archive_rename": True}, "vars": {}},
    "F_unknown_mode_variable": {"scenario": {}, "vars": {"OPERATING_MODE": "bogus"}},
    "H_mystic_unreachable": {"scenario": {"ffwx": "unreachable"}, "vars": {}},                           # TODO 36: the failure must show in the run status, nothing else is lost
    "I_corrections_fail_forecasting": {"scenario": {}, "vars": {"OPERATING_MODE": "forecasting"}, "readonly_dirs": ["corrections"]},      # TODO 36: no forecast published, raw forecasts still collected
    "J_forecasting_normal": {"scenario": {}, "vars": {"OPERATING_MODE": "forecasting"}},                  # the forecasting path itself (reactivation is not authorised: this is a local replay)
    "K_stray_part_files": {"scenario": {}, "vars": {}, "stray_files": ["forecast_archive/2026-01-01T0000Z.json.gz.part", "corrections/corrections.json.part", "observations/94889.csv.part", "docs/index.html.part"]},
}


def sh(cmd, cwd=None, env=None, timeout=600):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def git(*a, cwd=None, git_dir=None):
    cmd = ["git"] + ([f"--git-dir={git_dir}"] if git_dir else []) + list(a); r = sh(cmd, cwd=cwd)
    if r.returncode: raise RuntimeError(f"git {' '.join(a)} failed: {r.stderr[-500:]}")
    return r.stdout


STATUS_FN = re.compile(r"\b(always|failure|cancelled|success)\s*\(\s*\)")


def evaluate(expr, steps, job_failed=False):
    """GitHub's `if` semantics for the subset daily.yml uses: steps.<id>.outputs/outcome, ==, !=, !, &&, ||, parentheses and the status functions. Without a status function the
    expression is implicitly `success() && (...)`."""
    def val(m):
        p = m.group(0).split(".")
        if p[2] == "outputs": return repr(steps.get(p[1], {}).get("outputs", {}).get(p[3], ""))
        return repr(steps.get(p[1], {}).get("outcome", ""))
    py = re.sub(r"steps\.[A-Za-z0-9_-]+\.(?:outputs\.[A-Za-z0-9_-]+|outcome)", val, expr.strip())
    has_status = bool(STATUS_FN.search(py))
    py = STATUS_FN.sub(lambda m: {"always": "True", "failure": repr(job_failed), "cancelled": "False", "success": repr(not job_failed)}[m.group(1)], py)
    py = re.sub(r"!(?!=)", " not ", py).replace("||", " or ").replace("&&", " and ")
    if re.search(r"\b(always|failure|cancelled|success)\s*\(", py): raise ValueError(f"unsupported status function use: {expr}")
    return bool(eval(py, {"__builtins__": {}})) and (has_status or not job_failed)


def substitute(text, vars_, secrets, steps=None):
    def rep(m):
        k = m.group(1).strip()
        c = re.fullmatch(r"(steps\..+?) && '([^']*)' \|\| '([^']*)'", k)
        if c: return c.group(2) if evaluate(c.group(1), steps or {}) else c.group(3)
        if k.startswith("vars."): return vars_.get(k[5:], "")
        if k.startswith("secrets."): return secrets.get(k[8:], "")
        if k == "github.token": return "replay-token-not-valid"
        raise ValueError(f"unsupported expression ${{{{ {k} }}}}")
    return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", rep, str(text))


REV = None


def setup(work, name):
    d = work / name; d.mkdir(parents=True)
    remote = d / "remote.git"; runner = d / "runner"; shim = d / "shim"; shim.mkdir(); site = d / "site"; site.mkdir()
    git("clone", "--bare", "--no-hardlinks", "-q", "--branch", "main", str(ROOT), str(remote))
    if REV: git("update-ref", "refs/heads/main", REV, git_dir=remote)
    git("clone", "-q", str(remote), str(runner))
    (shim / "pip").write_text("#!/bin/sh\necho \"pip $* (Stage 5 replay: no installation; the project .venv is used)\"\n"); (shim / "pip").chmod(0o755)
    (shim / "python").write_text(f'#!/bin/sh\nexec "{PY}" "$@"\n'); (shim / "python").chmod(0o755)      # a wrapper, not a symlink: a symlink hides the venv (pyvenv.cfg is looked up beside the invoked path), so pandas/numpy would be missing
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    return d, remote, runner, shim, site


def base_env(runner, shim, site, netlog, scenario, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "PGFORECAST_", "OPERATING_MODE", "MODEL_WEIGHTING", "FFWX_CONTACT", "STAGE5_"))}
    env.update(PATH=f"{shim}:{env.get('PATH', '/usr/bin:/bin')}", PYTHONPATH=str(site), STAGE5_NETLOG=str(netlog), STAGE5_SCENARIO=json.dumps(scenario),
               STAGE5_FIXTURE=json.dumps({"limits": LIMITS, "units": UNITS}), HOME=str(runner.parent), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    env.update(extra or {}); return env


def replay(work, name, spec):
    d, remote, runner, shim, site = setup(work, name); netlog = d / "net.log"
    start_head = git("rev-parse", "main", git_dir=remote).strip()
    for dn in spec.get("readonly_dirs", []):                                                                # D, I: a step cannot write its output
        for f in (runner / dn).iterdir(): f.chmod(0o444)
        (runner / dn).chmod(0o555)
    for rel in spec.get("stray_files", []):                                                                # K: temporary files an earlier, killed run could have left (never tracked)
        (runner / rel).write_bytes(b"incomplete")
    wf = yaml.safe_load((runner / ".github" / "workflows" / "daily.yml").read_text())
    steps_def = wf["jobs"]["update"]["steps"]; steps = {}; trace = []; job_failed = False
    env0 = base_env(runner, shim, site, netlog, spec["scenario"], {"GITHUB_ACTIONS": "true", "CI": "true", "GITHUB_EVENT_NAME": spec.get("event", "schedule"), "GITHUB_WORKSPACE": str(runner)})
    for i, st in enumerate(steps_def):
        label = st.get("name") or st.get("uses") or st.get("run", "")[:40]; sid = st.get("id")
        if "uses" in st: trace.append({"step": label, "result": "replaced by the replay (checkout = clone, Python = project .venv)"}); continue
        cond = st.get("if"); run_it = evaluate(cond, steps, job_failed) if cond else not job_failed
        if not run_it:
            trace.append({"step": label, "id": sid, "result": "skipped"})
            if sid: steps[sid] = {"outcome": "skipped", "conclusion": "skipped", "outputs": {}}
            continue
        out_file = d / f"out_{i}.txt"; out_file.write_text("")
        env = dict(env0, GITHUB_OUTPUT=str(out_file)); env.update({k: substitute(v, spec["vars"], {}, steps) for k, v in (st.get("env") or {}).items()})
        script = d / f"step_{i}.sh"; script.write_text(st["run"])
        r = sh(["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=runner, env=env, timeout=900)
        outcome = "success" if r.returncode == 0 else "failure"; coe = bool(st.get("continue-on-error"))
        outputs = dict(l.split("=", 1) for l in out_file.read_text().splitlines() if "=" in l)
        if sid: steps[sid] = {"outcome": outcome, "conclusion": "success" if coe else outcome, "outputs": outputs}
        if outcome == "failure" and not coe: job_failed = True
        trace.append({"step": label, "id": sid, "result": outcome, "continue_on_error": coe, "exit": r.returncode, "stdout_tail": r.stdout[-600:], "stderr_tail": r.stderr[-600:]})
    for dn in spec.get("readonly_dirs", []):
        (runner / dn).chmod(0o755)
        for f in (runner / dn).iterdir(): f.chmod(0o644)
    end_head = git("rev-parse", "main", git_dir=remote).strip()
    committed = git("diff", "--name-only", start_head, end_head, git_dir=remote).split() if end_head != start_head else []
    net = [json.loads(l) for l in netlog.read_text().splitlines()] if netlog.exists() else []
    res = {"job_conclusion": "failure" if job_failed or any(t.get("step", "").startswith("Fail the run") and t["result"] == "failure" for t in trace) else "success",
           "steps": {t.get("id") or t["step"]: t["result"] for t in trace}, "pushed_commit": end_head != start_head, "committed_files": committed,
           "network_calls": {k: sum(1 for x in net if x["kind"] == k) for k in sorted({x["kind"] for x in net})}, "trace": trace}
    res["part_files_in_main"] = [f for f in git("ls-tree", "-r", "--name-only", end_head, git_dir=remote).split() if f.endswith(".part")]
    res["docs_forecast_json_changed"] = git("show", f"{start_head}:docs/forecast.json", git_dir=remote) != git("show", f"{end_head}:docs/forecast.json", git_dir=remote)
    if end_head != start_head:
        fj = json.loads(git("show", f"{end_head}:docs/forecast.json", git_dir=remote)); res["docs_forecast_json"] = {"suspended": fj.get("suspended"), "days": fj.get("days")}
        arch = [f for f in committed if f.startswith("forecast_archive/") and f.endswith(".json.gz")]
        if arch:
            import gzip
            a = json.loads(gzip.decompress(sh_bytes(["git", f"--git-dir={remote}", "show", f"{end_head}:{arch[0]}"])))
            res["archive"] = {"file": arch[0], "models_ok": a["models_ok"], "models_failed": a["models_failed"], "fronts": a["fronts"], "points": len(a["points"]),
                              "hours": len(a["response"][0]["hourly"]["time"]), "utc_offset_seconds": a["response"][0]["utc_offset_seconds"], "model_runs": a["model_runs"]}
            res["archive_values_match_simulation"] = archive_values_match(a)
        if "model_runs/latest.json" in committed: res["latest_json"] = json.loads(git("show", f"{end_head}:model_runs/latest.json", git_dir=remote))
    res["problems"], res["limitations_observed"] = judge(name, res, spec)
    return res


def sh_bytes(cmd): return subprocess.run(cmd, capture_output=True, check=True).stdout


def archive_values_match(a):
    """Every value in the committed operational archive equals the simulated provider's value for its point, variable and hour (operational merge by position included)."""
    n = 0
    for i, resp in enumerate(a["response"]):
        for k, series in resp["hourly"].items():
            if k == "time": continue
            m = next(mm for mm in a["models_ok"] if k.endswith("_" + mm)); v = k[:-len(m) - 1]; j = VARS.index(v)
            for h, x in enumerate(series):
                want = None if v in LIMITS[m] else float(1000 * i + 10 * j + h)
                if x != want: return f"MISMATCH {k} point {i} hour {h}: {x} != {want}"
                n += 1
    return f"all {n} values equal"


def judge(name, r, spec):
    """(problems = deviations from the workflow's documented behaviour, limitations = known limitations this scenario demonstrates).
    Since TODO 36 the workflow isolates failures: every independent step runs, the commit step runs whatever failed, and every failure turns the run red AFTER the commit."""
    p, lim = [], []
    s = r["steps"]; forecasting = spec["vars"].get("OPERATING_MODE") == "forecasting"
    COLLECT = "collect"; COMMIT = next((k for k in s if str(k).startswith("Commit new data")), None); FAIL = next((k for k in s if str(k).startswith("Fail the run")), None)
    LGBM = next((k for k in s if str(k).startswith("Install LightGBM")), None); WAIT = "wait"
    if r["network_calls"].get("SOCKET_ATTEMPT_BLOCKED") or r["network_calls"].get("UNEXPECTED_URL"): p.append(f"network: {r['network_calls']}")
    if s.get("mode") != "success": p.append("mode step did not succeed")
    if r["part_files_in_main"]: p.append(f"temporary .part files are in main: {r['part_files_in_main']}")
    if s.get(COMMIT) != "success": p.append(f"the commit step did not succeed: {s.get(COMMIT)}")
    if not forecasting:
        for st in (LGBM, "corrections", "fc", "collect_fallback"):
            if s.get(st, "skipped") != "skipped": p.append(f"forecasting-mode step ran: {st}")
    red = r["job_conclusion"] == "failure"; failed_ids = [k for k in ("bom", "ffwx", "corrections", WAIT, "fc", COLLECT, "collect_fallback", "suspended") if s.get(k) == "failure"]
    if red != bool(failed_ids): p.append(f"run status {r['job_conclusion']} but failed steps {failed_ids}")        # every failure is visible, and only failures
    if failed_ids and s.get(FAIL) != "failure": p.append("the final step did not fail the run")
    if name in ("A_normal", "F_unknown_mode_variable", "C_partial_gfs_down", "K_stray_part_files"):
        if r["job_conclusion"] != "success": p.append("job did not succeed")
        if not r["pushed_commit"] or not r.get("archive"): p.append("no archive committed")
        elif not str(r.get("archive_values_match_simulation", "")).startswith("all"): p.append(f"archive values: {r.get('archive_values_match_simulation')}")
        if r.get("docs_forecast_json") != {"suspended": True, "days": []}: p.append(f"dashboard not suspended: {r.get('docs_forecast_json')}")
        if "observations/ffwx_1234.csv" not in r["committed_files"]: p.append("the Mystic observations were not committed")
        if s.get(COLLECT) != "success": p.append(f"collect step {s.get(COLLECT)}")
        if name == "C_partial_gfs_down":
            if r.get("archive", {}).get("models_failed") != ["gfs_seamless"]: p.append(f"partial archive: {r.get('archive')}")
            lim.append("A model that failed is listed in models_failed but the step and the run are GREEN: the operational collector counts a partial collection as success (audit A1 finding 4; the Stage 3 collector would exit 3)")
        if name == "K_stray_part_files": lim.append("Only names ending in .part are held back. A truncated file with a final name (for example a .json.gz cut off when the process was killed) would still be committed")
    if name == "B_provider_outage":
        if s.get("collect") != "failure": p.append("collect step should fail when nothing could be archived")
        if s.get("bom") != "failure": p.append("bom step should fail")
        if s.get("suspended") != "success": p.append("suspended page should still be written")
        if not red: p.append("run should end red")
        if not r["pushed_commit"]: p.append("the commit step should still run (continue-on-error before it)")
        if any(f.startswith("forecast_archive/") for f in r["committed_files"]): p.append("an archive was committed although every model failed")
        if r.get("latest_json") == {}: lim.append("Every metadata check failed: model_runs/latest.json was committed as {} (reproduces the three '{}' files of audit A1 finding 1b; wait_for_models.py writes an empty record)")
    if name == "D_wait_step_crash":
        if s.get(WAIT) != "failure": p.append("the wait step was expected to fail in this scenario")
        if s.get(COLLECT) != "success" or s.get("suspended") != "success": p.append("the raw collection and the notice must still run when the wait step fails")
        if not r["pushed_commit"] or not r.get("archive"): p.append("the BOM observations and the archive must still be committed")
        elif r["archive"]["model_runs"] != {}: p.append(f"the archive must record no run information when the wait step failed: {r['archive']['model_runs']}")
        if "model_runs/latest.json" in r["committed_files"] or "model_runs/log.csv" in r["committed_files"]: p.append("model_runs files changed although the wait step could not write")
        if not red: p.append("run should end red")
    if name == "E_archive_rename_fails":
        if s.get("collect") != "failure": p.append("collect step should fail")
        if not red: p.append("run should end red")
        if not r["pushed_commit"] or not any(f.startswith("observations/") for f in r["committed_files"]): p.append("the observations collected in the same run must still be committed")
        if any(f.startswith("forecast_archive/") for f in r["committed_files"]): p.append(f"an incomplete archive was committed: {r['committed_files']}")
    if name == "H_mystic_unreachable":
        if s.get("ffwx") != "failure": p.append("the Mystic step should fail")
        if not red: p.append("run should end red")
        if "observations/ffwx_1234.csv" in r["committed_files"]: p.append("a Mystic file was committed although the download failed")
        if not r["pushed_commit"] or not r.get("archive") or not any(f.startswith("observations/") for f in r["committed_files"]): p.append("the BOM observations and the archive must still be committed")
        if s.get(COLLECT) != "success" or s.get("suspended") != "success": p.append("the other steps must still run")
    if name == "I_corrections_fail_forecasting":
        if s.get("corrections") != "failure": p.append("the corrections step should fail in this scenario")
        if s.get("fc") != "skipped": p.append(f"no forecast may be made without the correction update: fc {s.get('fc')}")
        if s.get("collect_fallback") != "success": p.append(f"the raw forecasts must still be collected: {s.get('collect_fallback')}")
        if r["docs_forecast_json_changed"] or any(f.startswith(("docs/", "predictions/")) for f in r["committed_files"]): p.append(f"something was published: {r['committed_files']}")
        if not r["pushed_commit"] or not r.get("archive") or not str(r.get("archive_values_match_simulation", "")).startswith("all"): p.append("the archive and the observations must still be committed")
        if "corrections/corrections.json" in r["committed_files"]: p.append("the corrections file changed although its update failed")
        if not red: p.append("run should end red")
    if name == "J_forecasting_normal":
        if s.get("corrections") != "success": p.append(f"corrections {s.get('corrections')}")
        if s.get("fc") != "success": p.append(f"the forecast step {s.get('fc')}")
        if s.get("collect_fallback") != "skipped" or s.get(COLLECT) != "skipped": p.append("the collection-only steps must be skipped in forecasting mode")
        fj = r.get("docs_forecast_json") or {}
        if fj.get("suspended") or not fj.get("days"): p.append(f"no forecast was published: {fj}")
        if not any(f.startswith("predictions/") for f in r["committed_files"]): p.append("no prediction log committed")
        lim.append("Replay of the forecasting path with SIMULATED providers (synthetic weather): it shows that the steps are chained correctly after TODO 36, not that forecasts are right. Forecasting stays suspended")
    mode_out = next((t.get("stdout_tail", "") for t in r["trace"] if t.get("id") == "mode"), "")
    want = "forecasting" if forecasting else "collection_only"
    if f"operating mode: {want}" not in mode_out: p.append(f"mode did not resolve to {want}: {mode_out[-200:]}")
    return p, lim


def integrated_sequence(work):
    """The INTENDED integrated collection sequence (not in any workflow): Stage 3 collector (simulated providers through its real CLI, --live) -> assess_stage2.py ->
    build_source_tables.py --only archive -> gated reader + receipt time gate, in a clean clone; then the collector's GitHub Actions refusal; then Git exclusion of the outputs."""
    d, remote, runner, shim, site = setup(work, "G_integrated_sequence"); netlog = d / "net.log"; p = []; ev = {}
    env = base_env(runner, shim, site, netlog, {})
    (runner / "data").mkdir(exist_ok=True)
    def run(args, sc=None, extra=None):
        e = dict(env); e.update(extra or {})
        if sc is not None: e["STAGE5_SCENARIO"] = json.dumps(sc)
        return sh([str(PY), *args], cwd=runner, env=e, timeout=900)
    r1 = run(["scripts/collect_forecasts_stage1.py", "bright", "--live"]); ev["collect_1"] = (r1.returncode, r1.stdout[-400:])
    r2 = run(["scripts/collect_forecasts_stage1.py", "bright", "--live"], {"forecast": {"gfs_seamless": "503"}}); ev["collect_2_gfs_503"] = (r2.returncode, r2.stdout[-400:])
    r3 = run(["scripts/assess_stage2.py"]); ev["assess"] = (r3.returncode, r3.stdout[-400:])
    r4 = run(["scripts/build_source_tables.py", "--only", "archive"]); ev["build"] = (r4.returncode, r4.stdout[-600:])
    reader = textwrap.dedent("""
        import json, sys; sys.path.insert(0, "src")
        from pgforecast import sourcetables as ST, timegate as TG
        df = ST.forecast_archive(["wind_speed_10m", "temperature_2m"]); src = ST.archive_sources()
        v3 = df[df["source_id"].str.startswith("v3:")]; hi = df[df["source_id"].str.startswith("hist:")]; cut = v3["response_complete_utc"].max()
        g = TG.classify(v3, cut, "received"); gh = TG.classify(hi, cut, "received")
        print(json.dumps({"sources": [(s["source_id"][:15], s["kind"], s["active"], s["status"], s["n_rows"]) for s in src], "rows": len(df),
                          "models_per_source": {k: sorted(v) for k, v in v3.groupby("source_id")["model"].unique().items()}, "received_groups": g.value_counts().to_dict(), "received_groups_hist": gh.value_counts().to_dict(),
                          "confirmed_issue_null": bool(df["issue_time_utc"].isna().all())}))""")
    r5 = run(["-c", reader]); ev["read"] = (r5.returncode, r5.stdout[-1500:], r5.stderr[-500:])
    r6 = run(["scripts/collect_forecasts_stage1.py", "bright", "--live"], extra={"GITHUB_ACTIONS": "true"}); ev["github_actions_refusal"] = (r6.returncode, (r6.stdout + r6.stderr)[-300:])
    st = sh(["git", "status", "--porcelain", "--ignored"], cwd=runner).stdout; ev["git_status_ignored"] = st
    untracked = [l for l in sh(["git", "status", "--porcelain"], cwd=runner).stdout.splitlines()]
    ev["git_status_untracked_or_modified"] = untracked
    if r1.returncode != 0: p.append(f"collector run 1 exit {r1.returncode}")
    if r2.returncode != 3: p.append(f"collector run 2 (GFS 503) exit {r2.returncode}, expected 3")
    if r3.returncode != 0: p.append(f"assess exit {r3.returncode}")
    if r4.returncode != 0: p.append(f"build exit {r4.returncode}")
    try:
        rd = json.loads(r5.stdout.strip().splitlines()[-1]); ev["read_parsed"] = rd
        v3 = [s for s in rd["sources"] if s[1] == "v3"]; hist = [s for s in rd["sources"] if s[1] == "hist"]
        ev["read_summary"] = {"v3_sources": v3, "hist_sources": len(hist), "hist_active": sum(1 for s in hist if s[2])}
        if len(v3) != 2 or not all(s[2] for s in v3): p.append(f"not every v3 source served: {v3}")
        if not all(s[2] for s in hist): p.append("an original-format file of the clone is not served")
        if sorted(len(v) for k, v in rd["models_per_source"].items() if k.startswith("v3:")) != [2, 3]: p.append("models per v3 source wrong")
        if not rd["confirmed_issue_null"]: p.append("a confirmed issue time appeared")
        if set(rd["received_groups"]) != {"pass"}: p.append(f"receipt groups {rd['received_groups']}")
        if set(rd["received_groups_hist"]) != {"can't tell"}: p.append(f"original-format receipt groups {rd['received_groups_hist']}")
    except Exception as e: p.append(f"reader failed: {type(e).__name__}: {r5.stderr[-300:]}")
    if r6.returncode == 0 or "GitHub Actions" not in ev["github_actions_refusal"][1]: p.append("the Stage 3 collector did not refuse GitHub Actions")
    if untracked: p.append(f"collection outputs are not excluded from Git: {untracked}")
    net = [json.loads(l) for l in netlog.read_text().splitlines()] if netlog.exists() else []
    ev["network_calls"] = {k: sum(1 for x in net if x["kind"] == k) for k in sorted({x["kind"] for x in net})}
    if any(x["kind"] in ("SOCKET_ATTEMPT_BLOCKED", "UNEXPECTED_URL") for x in net): p.append(f"network: {ev['network_calls']}")
    lim = ["The Stage 3 collector refuses to run under GitHub Actions (rawarchive.safe_out_dir / archivestore.stage3_dirs): it cannot be deployed in the current workflow without a separately approved change",
           "Nothing in daily.yml runs the Stage 1-4 chain; this sequence was run by hand in a clone"]
    return {"problems": p, "limitations_observed": lim, "evidence": ev}


def main():
    global REV
    a = sys.argv[1:]; work = Path(a[0]).resolve(); as_json = "--json" in a
    if "--rev" in a: REV = git("rev-parse", "--verify", a[a.index("--rev") + 1] + "^{commit}", cwd=ROOT).strip()
    only = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
    if any(work.iterdir()): sys.exit("the work folder must be empty")
    if work.is_relative_to(ROOT): sys.exit("the work folder must be outside the repository")
    res = {}
    for name, spec in SCENARIOS.items():
        if only and name not in only: continue
        res[name] = replay(work, name, spec)
    if not only or "G_integrated_sequence" in only: res["G_integrated_sequence"] = integrated_sequence(work)
    if as_json:
        for k, v in res.items(): v.pop("trace", None)
        print(json.dumps(res, default=str))
    else:
        for k, v in res.items():
            print(f"== {k}: problems {v['problems']}")
            for l in v["limitations_observed"]: print("   limitation:", l)
            for t in v.get("trace", []): print(f"   {t.get('result'):>10}  {t['step'][:90]}")
            for kk in ("job_conclusion", "pushed_commit", "committed_files", "network_calls", "archive", "archive_values_match_simulation", "docs_forecast_json", "latest_json", "evidence"):
                if kk in v: print(f"   {kk}: {json.dumps(v[kk], default=str)[:1500]}")


if __name__ == "__main__": main()
