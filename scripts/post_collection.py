"""After a collection run (local systemd units, TODO 40): monitor the raw archives, then bring the source tables up to date. Triggered by `altura-build.service` (OnSuccess of each collector).
Step 1 `assess_stage2.py` (coverage monitoring; verifies every Stage 3 archive and quarantines a failed one, never reactivates evidence); step 2 `build_source_tables.py --root <data root>`
(incremental: reads the committed history, the Stage 1-3 raw archives and the observation store, see sourcetables.py). Both steps always run (a monitoring problem never keeps the tables stale, and the
tables' own gate (archivesrc.gate) already ignores flagged archives); the exit status reports both.
Data root = --root or $ALTURA_DATA_ROOT (required: the code may run from a pinned release that holds no data); $PGFORECAST_OUT, when set, must be <data root>/data/local_out, the folder the builder reads.
Exit: 0 both fine; 2 the monitor reported a problem (an archive failed or lost its verification: listed in its output) or the folders disagree; 1 the table build failed; 4 usage (no data root).
Usage: python scripts/post_collection.py [--root DIR]"""
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None, run=subprocess.run, env=None):
    argv = list(sys.argv[1:] if argv is None else argv); env = dict(os.environ if env is None else env)
    root = argv[argv.index("--root") + 1] if "--root" in argv else env.get("ALTURA_DATA_ROOT")
    if not root: print("no data root: pass --root or set ALTURA_DATA_ROOT", file=sys.stderr); return 4
    root = Path(root).resolve(); want = root / "data" / "local_out"
    if env.get("PGFORECAST_OUT") and Path(env["PGFORECAST_OUT"]).resolve() != want.resolve():
        print(f"PGFORECAST_OUT={env['PGFORECAST_OUT']} is not {want}: the monitor and the builder would read different folders; nothing done", file=sys.stderr); return 2
    env["PGFORECAST_OUT"] = str(want)
    py = sys.executable
    print("== monitor (assess_stage2.py)", flush=True)
    mon = run([py, str(ROOT / "scripts" / "assess_stage2.py")], env=env).returncode
    if mon not in (0, 1, 2): print(f"monitor stopped unexpectedly (exit {mon})", flush=True)
    elif mon == 1: print("monitor: no archive to assess yet (not a failure)", flush=True)
    print("== source tables (build_source_tables.py)", flush=True)
    build = run([py, str(ROOT / "scripts" / "build_source_tables.py"), "--root", str(root)], env=env).returncode
    print(f"== monitor exit {mon}, build exit {build}", flush=True)
    return 1 if build else 0 if mon in (0, 1) else 2


if __name__ == "__main__":
    sys.exit(main())
