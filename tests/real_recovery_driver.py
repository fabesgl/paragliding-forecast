"""SMALL REAL recovery test driver for the recent ERA5 downloader (TODO 24). NOT RUN yet: it makes ONE real CDS request, so it needs
Fabian's separate approval, the ERA5 Python environment and the CDS key (~/.cdsapirc). Plan and steps: design/data_foundation.md O5.

One tiny request: 2 single-level variables (t2m, d2m), day 1 of a month at least 30 days old, a 9 x 9 point area around Mystic (0.25 deg).
It uses the real downloader code (recover_and_plan, collect, process, verify) with only the request size changed, in its own folder:
  python tests/real_recovery_driver.py <scratch folder>            real CDS (needs the key)
  python tests/real_recovery_driver.py <scratch folder> --fake     fake CDS, no network (checks this driver itself)
  --days N        request days 1..N of the month (default 1): each test uses a different N so that CDS cannot answer from its cache
  --hold-boot     after the job id is recorded, wait (without downloading) while the boot is the one recorded in <scratch>/HOLD_BOOT;
                  creates that file on first use. After a reboot the hold ends by itself: this simulates a process waiting in the CDS
                  queue when the server is shut down
Exit codes are the downloader's (0 done, 2 fatal, 75 interrupted). Run it again after any interruption: it re-attaches to the job in
<scratch folder>/jobs.json."""
import datetime as dt, importlib.util, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fetch_era5_recent", ROOT / "scripts" / "fetch_era5_recent.py")
F = importlib.util.module_from_spec(spec); spec.loader.exec_module(F)

out = Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True)
fake = "--fake" in sys.argv
days = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 1
hold_boot = "--hold-boot" in sys.argv
F.AREA, F.NLAT, F.NLON = [-36, 146, -38, 148], 9, 9
F.DATASETS["single"]["vars"] = ["t2m", "d2m"]
F.DATASETS["single"]["request"] = {"variable": ["2m_temperature", "2m_dewpoint_temperature"]}
d = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=45)
y, m = d.year, d.month
import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out / "fetch.log")])
logging.getLogger("era5r.progress").addHandler(logging.StreamHandler(sys.stdout))
for noisy in ("cdsapi", "ecmwf", "ecmwf.datastores", "urllib3"): logging.getLogger(noisy).setLevel(logging.WARNING)
locks = F.hold_locks(out)
rows = F.read_manifest(out / "manifest.csv")
todo, jobs, notes = F.recover_and_plan(out, [(y, m, days)], rows)
todo = [t for t in todo if t[0] == "single"]
print(f"recovery notes: {notes}; to do: {todo}; stored job: {jobs.get(F.fname('single', y, m))}")
if fake:
    sys.path.insert(0, str(ROOT)); import tests.test_era5_recovery as T
    client = T.FakeCDS()
else:
    import cdsapi; client = cdsapi.Client(progress=False)       # key from ~/.cdsapirc, never printed
if hold_boot:
    import time
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip(); flag = out / "HOLD_BOOT"
    if not flag.exists(): flag.write_text(boot)

    def hold():
        said = False
        while flag.read_text().strip() == boot:
            if not said: print(f"holding (boot {boot[:8]}): job id is recorded, not downloading until the next boot", flush=True); said = True
            time.sleep(10)

    class HeldRemote:
        def __init__(self, r): self.r = r
        def __getattr__(self, n): return getattr(self.r, n)
        def get_results(self): hold(); return self.r.get_results()

    class HeldClient:
        def __init__(self, c): self.inner, self.client = c, self
        def __getattr__(self, n): return getattr(self.inner.client, n)
        def get_remote(self, jid): return HeldRemote(self.inner.client.get_remote(jid))
        def submit(self, **k): return HeldRemote(self.inner.client.submit(**k))
    client = HeldClient(client)
try:
    F.collect(client, jobs, rows, todo, out, verify_fn=T.fake_verify if fake else None)
except F.Interrupted as e: print("INTERRUPTED:", e); sys.exit(F.EXIT_TEMPFAIL)
except F.Fatal as e: print("STOP:", e); sys.exit(F.EXIT_FATAL)
r = F.read_manifest(out / "manifest.csv").get(F.fname("single", y, m), {})
print("result:", {k: r.get(k) for k in ("file", "verified", "size_bytes", "time_steps", "sha256")})
sys.exit(0 if r.get("verified") == "yes" else 3)
