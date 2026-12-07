"""Child process for tests/test_stage3.py (real forced termination with SIGKILL, and several processes at once). NOT a test module and never makes a network request:
every provider answer is simulated. Usage: python tests/stage3_child.py <base> <mode> [arg]
  collect [kill_point]        one Stage 3 collection; SIGKILL itself at the named fault point (archivestore hook names), e.g. after_model:ecmwf_ifs025
  retry_kill                  GFS answers HTTP 503 first; SIGKILL right after that attempt is journaled (during the retries)
  write_kill <n>              SIGKILL in the middle of the n-th durable write (half the bytes written and fsync'd, never linked)
  hold                        a collection that pauses inside the second model's request until <base>/release exists (writes <base>/ready_<pid> first)
  recover [kill_point]        run recovery (print its results as JSON); SIGKILL at the named point
A file <base>/go, if <base>/wait_go exists, is waited for before starting (lets several processes start together). The clock is the fixed test clock, so every process has
identical timestamps."""
import json, os, signal, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from tests.test_stage3 import responder, run_collect, dirs_for, Clock          # noqa: E402
from pgforecast import archivestore as AS                                       # noqa: E402


def die(point):
    def f(p):
        if p == point: os.kill(os.getpid(), signal.SIGKILL)
    return f


def main():
    base, mode = Path(sys.argv[1]), sys.argv[2]; arg = sys.argv[3] if len(sys.argv) > 3 else None
    if (base / "wait_go").exists():
        while not (base / "go").exists(): time.sleep(0.005)
    if mode == "collect": run_collect(base, fault=die(arg) if arg else None); return
    if mode == "retry_kill":
        run_collect(base, spec=lambda m, n, cov: None if (m == "gfs_seamless" and n == 1) else "ok", fault=die("after_attempt:gfs_seamless:1")); return
    if mode == "write_kill":
        count = [0]
        def w(fd, data):
            count[0] += 1
            if count[0] == int(arg): os.write(fd, data[: len(data) // 2]); os.fsync(fd); os.kill(os.getpid(), signal.SIGKILL)
            AS.write_all(fd, data)
        run_collect(base, writer=w); return
    if mode == "hold":
        def spec(m, n, cov):
            if m == "ecmwf_ifs025":
                (base / f"ready_{os.getpid()}").write_text("x")
                while not (base / "release").exists(): time.sleep(0.01)
            return "ok"
        run_collect(base, spec=spec); return
    if mode == "recover":
        print(json.dumps(AS.recover(dirs_for(base), Clock(), fault=die(arg) if arg else None), default=str)); return
    raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__": main()
