"""Install, check or remove the production collectors as systemd USER units that run a PINNED copy of the code (TODO 40; design/data_foundation.md K). Laptop now, the server later: same command.

  install COMMIT [--data-root DIR] [--ffwx] [--enable]
      1. release: the code of COMMIT (`git archive` of src/ scripts/ sites/ deploy/ requirements.txt only, never data) is extracted once to <data root>/data/collector/releases/<commit12>/, made read-only and
         recorded in its RELEASE file; an existing release of that commit is re-verified byte for byte against Git instead of being rebuilt. `current` points to it (changed atomically).
      2. venv: <collector>/venv from deploy/requirements-collector.txt (pinned; created once; needs the package index only then).
      3. collector.env: PGFORECAST_OUT=<data root>/data/local_out (where the collectors write and the builder reads), ALTURA_DATA_ROOT, PYTHONDONTWRITEBYTECODE=1.
      4. units: deploy/systemd/*.in with the paths filled in -> ~/.config/systemd/user (daemon-reload). NOTHING is enabled or started unless --enable (the two collector timers) is given.
      --ffwx also installs the drop-in ffwx.service.d/altura.conf: the existing Mystic timer then runs the pinned release and starts the source-table update afterwards (no second Mystic timer).
  status      what is installed, whether the release still equals its commit, the venv, the units and their state (read-only; exit 1 if something is wrong)
  uninstall   stop and disable the timers, remove the units and the drop-in (releases, venv and data stay)
The data root defaults to this checkout (it holds the history and data/local_out); on the server pass the folder that holds the copied data. Never touches era5.service or ffwx.timer.
Usage: python scripts/install_collector.py install <commit> [--data-root DIR] [--ffwx] [--enable] | status [--data-root DIR] | uninstall"""
import hashlib, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CODE_PATHS = ["src", "scripts", "sites", "deploy", "requirements.txt"]
UNITS = ["altura-collect-forecasts.service", "altura-collect-forecasts.timer", "altura-collect-observations.service", "altura-collect-observations.timer", "altura-build.service"]
TIMERS = ["altura-collect-forecasts.timer", "altura-collect-observations.timer"]
DROPIN_SRC, DROPIN_DST = "ffwx.service.d-altura.conf", "ffwx.service.d/altura.conf"


class InstallError(Exception): pass


def git(repo, *args, run=subprocess.run, text=True):
    r = run(["git", "-C", str(repo), *args], capture_output=True, text=text)
    if r.returncode: raise InstallError(f"git {' '.join(args[:2])}: {(r.stderr if text else r.stderr.decode(errors='replace')).strip()[:300]}")
    return r.stdout


def paths(data_root):
    root = Path(data_root).resolve(); bad = [c for c in str(root) if c.isspace() or c == "%"]
    if bad: raise InstallError(f"the data root {root} contains whitespace or '%': systemd unit paths cannot hold it")
    c = root / "data" / "collector"
    return {"root": root, "collector": c, "releases": c / "releases", "current": c / "current", "venv": c / "venv", "env": c / "collector.env", "out": root / "data" / "local_out"}


def blob_sha(data): return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_entries(repo, commit, run=subprocess.run):
    """[(mode, blob sha, path)] of the code paths of `commit`."""
    out = git(repo, "ls-tree", "-r", "-z", commit, "--", *CODE_PATHS, run=run); res = []
    for e in out.split("\0"):
        if not e: continue
        meta, path = e.split("\t", 1); mode, typ, sha = meta.split()
        if typ == "blob": res.append((mode, sha, path))
    return res


def verify_release(release, repo, commit, run=subprocess.run):
    """Problems (list of text) between the extracted release and the commit's code: missing, changed or extra files."""
    want = {p: (m, s) for m, s, p in tree_entries(repo, commit, run)}; problems = []; seen = set()
    for f in sorted(Path(release).rglob("*")):
        if f.is_dir(): continue
        rel = f.relative_to(release).as_posix()
        if rel == "RELEASE": continue
        seen.add(rel)
        if rel not in want: problems.append(f"extra file {rel}"); continue
        data = os.readlink(f).encode() if f.is_symlink() else f.read_bytes()
        if blob_sha(data) != want[rel][1]: problems.append(f"changed {rel}")
    problems += [f"missing {p}" for p in sorted(set(want) - seen)]
    return problems


def make_release(p, repo, commit, run=subprocess.run):
    """-> (release dir, created?). Existing release of this commit: verified, never rebuilt."""
    p["releases"].mkdir(parents=True, exist_ok=True); rel = p["releases"] / commit[:12]
    if rel.exists():
        bad = verify_release(rel, repo, commit, run)
        if bad: raise InstallError(f"release {rel} no longer equals commit {commit[:12]}: {bad[:5]}; remove it by hand (chmod -R u+w, delete) and install again")
        return rel, False
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=p["releases"]))
    try:
        tar = run(["git", "-C", str(repo), "archive", "--format=tar", commit, "--", *CODE_PATHS], capture_output=True)
        if tar.returncode: raise InstallError(f"git archive: {tar.stderr.decode(errors='replace')[:300]}")
        x = run(["tar", "-x", "-C", str(tmp)], input=tar.stdout, capture_output=True)
        if x.returncode: raise InstallError(f"tar: {x.stderr.decode(errors='replace')[:300]}")
        bad = verify_release(tmp, repo, commit, run)
        if bad: raise InstallError(f"the extracted release differs from commit {commit[:12]}: {bad[:5]}")
        (tmp / "RELEASE").write_text(f"commit {commit}\ntree {git(repo, 'rev-parse', commit + '^{tree}', run=run).strip()}\nextracted_from {repo}\n")
        for f in tmp.rglob("*"):
            if not f.is_symlink(): f.chmod(f.stat().st_mode & ~0o222)
        tmp.chmod(tmp.stat().st_mode & ~0o222); tmp.rename(rel)
    except BaseException:
        for f in [tmp, *tmp.rglob("*")]:
            if f.exists() and not f.is_symlink(): f.chmod(f.stat().st_mode | 0o200)
        shutil.rmtree(tmp, ignore_errors=True); raise
    return rel, True


def point_current(p, rel):
    tmp = p["collector"] / f".current.{os.getpid()}"
    if tmp.is_symlink() or tmp.exists(): tmp.unlink()
    tmp.symlink_to(rel); os.replace(tmp, p["current"])


def make_venv(p, rel, run=subprocess.run):
    if not (p["venv"] / "bin" / "python").exists():
        for cmd in ([sys.executable, "-m", "venv", str(p["venv"])], [str(p["venv"] / "bin" / "pip"), "install", "--no-input", "--disable-pip-version-check", "-r", str(rel / "deploy" / "requirements-collector.txt")]):
            r = run(cmd, capture_output=True, text=True)
            if r.returncode: raise InstallError(f"{' '.join(cmd[:3])}: {(r.stderr or r.stdout).strip()[-400:]}")
        return True
    return False


def venv_problems(p, rel, run=subprocess.run):
    """The venv must hold exactly the pinned versions of deploy/requirements-collector.txt."""
    py = p["venv"] / "bin" / "python"
    if not py.exists(): return ["venv missing"]
    r = run([str(p["venv"] / "bin" / "pip"), "freeze"], capture_output=True, text=True)
    have = {l.split("==")[0].lower().replace("_", "-"): l.split("==")[1] for l in r.stdout.split() if "==" in l}; bad = []
    for l in (rel / "deploy" / "requirements-collector.txt").read_text().splitlines():
        if "==" in l and not l.startswith("#"):
            n, v = l.split("=="); n = n.lower().replace("_", "-")
            if have.get(n) != v: bad.append(f"{n}: venv {have.get(n)}, pinned {v}")
    return bad


def env_text(p): return f"PGFORECAST_OUT={p['out']}\nALTURA_DATA_ROOT={p['root']}\nPYTHONDONTWRITEBYTECODE=1\n"


def render(p, rel, name):
    return (rel / "deploy" / "systemd" / (name + ".in")).read_text().replace("@COLLECTOR@", str(p["collector"]))


def unit_dir(): return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def write_if_changed(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text() == text: return False
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".part")
    with os.fdopen(fd, "w") as f: f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path); return True


def systemctl(run, *args, check=False):
    r = run(["systemctl", "--user", *args], capture_output=True, text=True)
    if check and r.returncode: raise InstallError(f"systemctl {' '.join(args)}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def install(commit, data_root=None, ffwx=False, enable=False, repo=HERE, udir=None, run=subprocess.run, log=print):
    repo = Path(repo); p = paths(data_root or repo); udir = Path(udir) if udir else unit_dir()
    commit = git(repo, "rev-parse", "--verify", commit + "^{commit}", run=run).strip()
    if run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, "main"], capture_output=True).returncode: log(f"WARNING: {commit[:12]} is not on the local main branch")
    rel, created = make_release(p, repo, commit, run); log(f"release {rel.name}: {'extracted and verified against Git' if created else 'already there, verified against Git'}")
    point_current(p, rel); log(f"current -> {rel.name}")
    log("venv: " + ("created" if make_venv(p, rel, run) else "kept")); bad = venv_problems(p, rel, run)
    if bad: raise InstallError(f"the venv does not match deploy/requirements-collector.txt: {bad}")
    p["out"].mkdir(parents=True, exist_ok=True)
    if write_if_changed(p["env"], env_text(p)): log(f"wrote {p['env']}")
    changed = [n for n in UNITS if write_if_changed(udir / n, render(p, rel, n))]
    if ffwx and write_if_changed(udir / DROPIN_DST, render(p, rel, DROPIN_SRC)): changed.append(DROPIN_DST)
    log(f"units written to {udir}: {changed or 'no change'}")
    systemctl(run, "daemon-reload", check=True)
    if enable: systemctl(run, "enable", "--now", *TIMERS, check=True); log("timers ENABLED and started: " + ", ".join(TIMERS))
    else: log("nothing enabled or started (use --enable)")
    return rel


def status(data_root=None, repo=HERE, udir=None, run=subprocess.run, log=print):
    repo = Path(repo); p = paths(data_root or repo); udir = Path(udir) if udir else unit_dir(); problems = []
    cur = p["current"]
    if not cur.is_symlink(): log("no current release"); return ["no current release"]
    rel = cur.resolve(); commit = next((l.split()[1] for l in (rel / "RELEASE").read_text().splitlines() if l.startswith("commit ")), None)
    bad = verify_release(rel, repo, commit, run); log(f"release {rel.name} (commit {commit}): " + ("equals Git" if not bad else f"DIFFERS: {bad[:5]}")); problems += bad
    bad = venv_problems(p, rel, run); log("venv: " + ("pinned versions match" if not bad else f"PROBLEM {bad}")); problems += bad
    if not p["env"].exists() or p["env"].read_text() != env_text(p): problems.append("collector.env missing or different"); log("collector.env: PROBLEM")
    else: log(f"collector.env: ok ({p['out']})")
    for n in UNITS:
        f = udir / n; ok = f.exists() and f.read_text() == render(p, rel, n); problems += [] if ok else [f"{n} missing or different"]
        st = [systemctl(run, a, n).stdout.strip() for a in ("is-enabled", "is-active")] if f.exists() else ["-", "-"]
        log(f"  {n}: {'ok' if ok else 'PROBLEM'}  enabled={st[0]} active={st[1]}")
    d = udir / DROPIN_DST; log(f"  ffwx drop-in: {'installed' if d.exists() else 'not installed'}")
    return problems


def uninstall(udir=None, run=subprocess.run, log=print):
    udir = Path(udir) if udir else unit_dir()
    systemctl(run, "disable", "--now", *TIMERS)
    for n in [*UNITS, DROPIN_DST]:
        f = udir / n
        if f.exists(): f.unlink(); log(f"removed {f}")
    d = udir / "ffwx.service.d"
    if d.is_dir() and not any(d.iterdir()): d.rmdir()
    systemctl(run, "daemon-reload", check=True)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("install", "status", "uninstall"): print(__doc__); return 2
    root = a[a.index("--data-root") + 1] if "--data-root" in a else None
    try:
        if a[0] == "install":
            pos = [x for i, x in enumerate(a[1:], 1) if not x.startswith("--") and a[i - 1] != "--data-root"]
            if len(pos) != 1: print("install needs exactly one commit"); return 2
            install(pos[0], root, "--ffwx" in a, "--enable" in a)
        elif a[0] == "status": return 1 if status(root) else 0
        else: uninstall()
    except InstallError as e: print(f"STOPPED: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
