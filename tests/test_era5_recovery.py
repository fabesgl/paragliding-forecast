"""Recovery tests for the recent ERA5 downloader (TODO 24). No network, no CDS, nothing outside a temporary folder.
Run: python -B -m unittest tests.test_era5_recovery -v      (-B: write no bytecode into src/)

Everything except the "NetCdf" class needs only the standard library, so it runs on a server that has no xarray yet. The NetCdf class
(real netCDF and zip files) is skipped without xarray/netCDF4/numpy.

What these tests show (each is a separate test; the names say what):
  Temporary    a failed status query / connection error / 5xx / 429 never causes a second CDS request; the job id is kept
  Process      the job id is cleared only after the verified file is stored; a rejected result is requested once more; a grown
               month keeps its old file in superseded/
  Kill         a real child process is killed with SIGKILL (as a power cut or reboot would) at four points; the restart finishes
               the work with exactly ONE CDS request, keeps the file that was already finished, and leaves no partial file
  Integrity    size and SHA-256 checks find a truncated, changed or missing file; unrecorded files are adopted or quarantined
  Locks        two collectors, or this and the original ERA5 collector, cannot run together
"""
import errno, fcntl, hashlib, importlib.util, json, os, signal, subprocess, sys, tempfile, textwrap, types, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fetch_era5_recent", ROOT / "scripts" / "fetch_era5_recent.py")
F = importlib.util.module_from_spec(spec); spec.loader.exec_module(F)
try:
    import numpy, xarray, netCDF4  # noqa: F401
    HAVE_NC = True
except ImportError:
    HAVE_NC = False


def sha(b): return hashlib.sha256(b).hexdigest()


GOOD = b"OK" + b"x" * 5000                       # the stand-in for a good netCDF; BAD fails the stand-in verifier


def fake_verify(path, key, y, m, nd):
    data = Path(path).read_bytes()
    steps = (nd if nd is not None else 25) * 24          # nd None (adoption): the stand-in file is the 25-day month used throughout
    return (data.startswith(b"OK"), {"steps": steps, "preliminary": False}, "result does not start with OK")


class StatusError(Exception):
    def __init__(self, status): super().__init__(f"{status} Server Error"); self.response = types.SimpleNamespace(status_code=status)


def named(name, base=Exception): return type(name, (base,), {})


ConnErr, ReadTimeout = named("ConnectionError"), named("ReadTimeout")
ProcessingFailedError, DownloadError = named("ProcessingFailedError", RuntimeError), named("DownloadError", RuntimeError)


class FakeRemote:
    def __init__(self, cds, rid, status="accepted"): self.cds, self.request_id, self.status = cds, rid, status

    def get_results(self):
        if self.status == "failed": raise ProcessingFailedError("job failed")
        self.cds.hook("get_results")
        return self

    def download(self, target):
        self.cds.downloads += 1
        if self.cds.fail_download: raise self.cds.fail_download.pop(0)
        payload = self.cds.payloads.pop(0) if self.cds.payloads else GOOD
        self.cds.hook("download_start", target)
        Path(target).write_bytes(payload[: len(payload) // 2]); self.cds.hook("download_half", target)
        Path(target).write_bytes(payload)

    def delete(self): self.cds.deleted.append(self.request_id)


class FakeCDS:
    """Stands in for cdsapi.Client (client.client is itself). Records every submit; scripted failures are popped one per call."""
    def __init__(self, log=None):
        self.client, self.remotes, self.submitted, self.deleted, self.downloads = self, {}, [], [], 0
        self.fail_get_remote, self.fail_submit, self.fail_download, self.payloads = [], [], [], []
        self.log, self.hook = log, (lambda *a: None)

    def add(self, rid, status="accepted"): self.remotes[rid] = FakeRemote(self, rid, status)

    def get_remote(self, rid):
        if self.fail_get_remote: raise self.fail_get_remote.pop(0)
        if rid not in self.remotes: raise StatusError(404)
        return self.remotes[rid]

    def submit(self, collection_id, request):
        if self.fail_submit: raise self.fail_submit.pop(0)
        rid = f"job-{len(self.submitted) + 1}"
        self.submitted.append((collection_id, request)); self.add(rid)
        if self.log:
            with open(self.log, "a") as f: f.write(f"submit {rid}\n")
        return self.remotes[rid]


class Sleeper:
    def __init__(self): self.calls = []
    def __call__(self, s): self.calls.append(s)


def folder(test):
    tmp = tempfile.TemporaryDirectory(); test.addCleanup(tmp.cleanup)
    return Path(tmp.name)


NAME = F.fname("single", 2026, 11)


class Temporary(unittest.TestCase):
    def setUp(self):
        self.out = folder(self); self.jobs = F.Jobs(self.out / "jobs.json"); self.cds = FakeCDS(); self.sleep = Sleeper()
        self.jobs.set(NAME, "old", None); self.cds.add("old")

    def run_download(self): return F.download(self.cds, self.jobs, "single", 2026, 11, 25, self.out / "t", self.sleep)

    def test_failed_status_queries_never_resubmit(self):
        self.cds.fail_get_remote = [ConnErr("reset"), StatusError(503), StatusError(429), ReadTimeout("slow"), StatusError(502)]
        self.assertEqual(self.run_download(), "old")
        self.assertEqual(self.cds.submitted, [])                                    # no second request
        self.assertEqual(self.jobs.get(NAME)["id"], "old")                           # the id was kept throughout
        self.assertEqual(self.sleep.calls, [30, 60, 120, 240, 480])                  # backoff, capped at 30 min

    def test_backoff_is_capped(self):
        self.assertEqual([F.temp_wait(n) for n in (1, 2, 6, 7, 20)], [30, 60, 960, 1800, 1800])

    def test_server_error_while_downloading_keeps_the_job(self):
        self.cds.fail_download = [StatusError(500), ConnErr("dropped")]
        self.assertEqual(self.run_download(), "old"); self.assertEqual(self.cds.submitted, []); self.assertEqual(self.cds.downloads, 3)

    def test_long_outage_ends_as_interrupted_with_the_job_kept(self):
        self.cds.fail_get_remote = [ConnErr("down")] * 100
        with self.assertRaises(F.Interrupted): self.run_download()
        self.assertEqual(self.cds.submitted, []); self.assertEqual(self.jobs.get(NAME)["id"], "old")
        self.assertEqual(len(self.sleep.calls), F.MAX_TEMP_TRIES)

    def test_gone_job_is_resubmitted_exactly_once(self):
        self.cds.remotes.clear()                                                     # CDS answers 404
        self.assertEqual(self.run_download(), "job-1")
        self.assertEqual(len(self.cds.submitted), 1); self.assertEqual(self.jobs.get(NAME)["id"], "job-1")

    def test_dead_job_is_resubmitted(self):
        self.cds.remotes["old"].status = "failed"
        self.run_download(); self.assertEqual(len(self.cds.submitted), 1)

    def test_job_that_keeps_failing_stops_instead_of_requesting_forever(self):
        self.cds.remotes["old"].status = "failed"
        orig = self.cds.submit
        def failing_submit(collection_id, request):
            r = orig(collection_id, request); r.status = "failed"; return r
        self.cds.submit = failing_submit
        with self.assertRaises(F.Fatal): self.run_download()
        self.assertLessEqual(len(self.cds.submitted), F.MAX_RESUBMITS + 1)

    def test_fatal_answer_stops_at_once_and_keeps_the_job(self):
        for status in (401, 403, 400):
            self.cds.fail_get_remote = [StatusError(status)]
            with self.assertRaises(F.Fatal): self.run_download()
            self.assertEqual(self.jobs.get(NAME)["id"], "old")
        self.assertEqual(self.cds.submitted, [])

    def test_disk_full_is_fatal_not_retried(self):
        self.cds.fail_download = [OSError(errno.ENOSPC, "No space left")]
        with self.assertRaises(F.Fatal): self.run_download()
        self.assertEqual(self.sleep.calls, [])

    def test_unknown_error_is_retried_a_few_times_then_stops(self):
        self.cds.fail_get_remote = [ValueError("odd")] * 10
        with self.assertRaises(F.Fatal): self.run_download()
        self.assertEqual(len(self.sleep.calls), F.MAX_UNKNOWN_TRIES); self.assertEqual(self.cds.submitted, [])

    def test_queue_full_waits_five_minutes_then_submits(self):
        self.jobs.clear(NAME)
        self.cds.fail_submit = [RuntimeError("You have too many queued requests")]
        self.run_download(); self.assertEqual(self.sleep.calls, [300]); self.assertEqual(len(self.cds.submitted), 1)

    def test_short_download_is_fetched_again_from_the_same_job(self):
        self.cds.fail_download = [DownloadError("downloaded 10 byte(s) out of 99")]
        self.assertEqual(self.run_download(), "old"); self.assertEqual(self.cds.submitted, []); self.assertEqual(self.cds.downloads, 2)

    def test_three_short_downloads_in_a_row_stop(self):
        self.cds.fail_download = [DownloadError("short")] * 5
        with self.assertRaises(F.Fatal): self.run_download()

    def test_job_for_a_smaller_request_is_dropped_and_deleted(self):
        self.jobs.set(NAME, "old", "fingerprint-of-the-25-day-request")             # the month has grown since
        self.assertEqual(self.run_download(), "job-1")
        self.assertEqual(self.cds.deleted, ["old"]); self.assertEqual(len(self.cds.submitted), 1)

    def test_job_with_the_same_request_is_reattached(self):
        fp = F.fingerprint(F.DATASETS["single"]["name"], F.build_request("single", 2026, 11, 25))
        self.jobs.set(NAME, "old", fp)
        self.assertEqual(self.run_download(), "old"); self.assertEqual(self.cds.submitted, [])

    def test_unreadable_jobs_file_is_an_error_not_an_empty_list(self):
        (self.out / "jobs.json").write_text("{not json")
        with self.assertRaises(F.Fatal): self.run_download()
        self.assertEqual(self.cds.submitted, [])

    def test_classify(self):
        c = F.classify
        self.assertEqual([c(StatusError(s)) for s in (404, 410, 408, 429, 500, 503, 401, 403, 400)],
                         ["gone", "gone", "temporary", "temporary", "temporary", "temporary", "fatal", "fatal", "fatal"])
        self.assertEqual(c(ConnErr("x")), "temporary"); self.assertEqual(c(ReadTimeout("x")), "temporary")
        self.assertEqual(c(ProcessingFailedError("job failed")), "failed"); self.assertEqual(c(DownloadError("x")), "bad_download")
        self.assertEqual(c(OSError(errno.ENOSPC, "full")), "fatal"); self.assertEqual(c(RuntimeError("too many queued requests")), "queue")
        self.assertEqual(c(ValueError("?")), "unknown")


class Process(unittest.TestCase):
    def setUp(self):
        self.out = folder(self); self.jobs = F.Jobs(self.out / "jobs.json"); self.cds = FakeCDS(); self.sleep = Sleeper(); self.rows = {}

    def run_process(self, nd=25, key="single"):
        return F.process(self.cds, self.jobs, self.rows, key, 2026, 11, nd, self.out, self.sleep, fake_verify)

    def test_job_id_is_cleared_only_after_the_file_is_stored_and_recorded(self):
        seen = {}
        real_store = F.store
        def spy(*a, **k):
            seen["job_before_store_returns"] = self.jobs.get(NAME)
            r = real_store(*a, **k); seen["manifest_on_disk_after_store"] = F.read_manifest(self.out / "manifest.csv").get(NAME); return r
        F.store = spy
        try: ok, info, problem = self.run_process()
        finally: F.store = real_store
        self.assertTrue(ok, problem)
        self.assertIsNotNone(seen["job_before_store_returns"])                       # id still there while the file was being stored
        self.assertIsNone(self.jobs.get(NAME))                                       # cleared afterwards
        row = F.read_manifest(self.out / "manifest.csv")[NAME]
        self.assertEqual((row["verified"], row["sha256"], row["sha256_basis"]), ("yes", sha(GOOD), "computed_at_download"))
        self.assertEqual(int(row["size_bytes"]), len(GOOD)); self.assertEqual((self.out / NAME).read_bytes(), GOOD)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), sorted([NAME, "manifest.csv", "jobs.json"]))   # no partials left

    def test_rejected_result_drops_the_job_and_is_requested_once_more(self):
        self.cds.payloads = [b"garbage", GOOD]
        ok, info, problem = self.run_process()
        self.assertTrue(ok); self.assertEqual(len(self.cds.submitted), 2)            # the bad result's job was not reused
        self.assertEqual((self.out / NAME).read_bytes(), GOOD)

    def test_two_rejected_results_store_nothing(self):
        self.cds.payloads = [b"bad1", b"bad2"]
        ok, info, problem = self.run_process()
        self.assertFalse(ok); self.assertFalse((self.out / NAME).exists()); self.assertIsNone(self.jobs.get(NAME))
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith((".part", ".download"))], [])

    def test_failed_call_keeps_the_job_for_the_next_run(self):
        self.cds.fail_download = [StatusError(403)]
        with self.assertRaises(F.Fatal): self.run_process()
        self.assertEqual(self.jobs.get(NAME)["id"], "job-1")                         # re-attached after the fix: no second request
        self.cds.fail_download = []
        ok, _, _ = self.run_process(); self.assertTrue(ok); self.assertEqual(len(self.cds.submitted), 1)

    def test_grown_month_keeps_the_old_file_in_superseded(self):
        old = b"OK-old-partial-month"
        (self.out / NAME).write_bytes(old)
        self.rows[NAME] = F.manifest_row("single", 2026, 11, 20, len(old), {"steps": 480, "preliminary": True},
                                         F.dt.datetime(2026, 12, 2, tzinfo=F.dt.timezone.utc), sha(old), "computed_at_download")
        ok, _, problem = self.run_process(nd=25); self.assertTrue(ok, problem)
        kept = list((self.out / "superseded").glob("*.nc"))
        self.assertEqual(len(kept), 1); self.assertEqual(kept[0].read_bytes(), old)
        self.assertIn(sha(old)[:12], kept[0].name); self.assertEqual((self.out / NAME).read_bytes(), GOOD)

    def test_missing_library_stops_without_asking_cds_again(self):
        def no_xarray(*a): raise ModuleNotFoundError("No module named 'xarray'")
        with self.assertRaises(F.Fatal): F.process(self.cds, self.jobs, self.rows, "single", 2026, 11, 25, self.out, self.sleep, no_xarray)
        self.assertEqual(len(self.cds.submitted), 1); self.assertEqual(self.jobs.get(NAME)["id"], "job-1")

    def test_manifest_write_is_atomic_and_leaves_no_temporary_file(self):
        F.write_manifest(self.out / "manifest.csv", {NAME: F.manifest_row("single", 2026, 11, 25, 1, {"steps": 600, "preliminary": False},
                                                                          F.dt.datetime.now(F.dt.timezone.utc))})
        self.assertEqual([p.name for p in self.out.iterdir()], ["manifest.csv"])


CHILD = textwrap.dedent('''
    import importlib.util, os, signal, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import tests.test_era5_recovery as T
    F = T.F
    out, crash = Path(sys.argv[2]), sys.argv[3]
    F.OUT = out
    def die(*a, **k): os.kill(os.getpid(), signal.SIGKILL)
    cds = T.FakeCDS(log=out.parent / "cds_log.txt")
    state = out.parent / "cds_state.json"                       # the fake CDS lives outside the process, like the real one
    import json
    if state.exists():
        for rid in json.loads(state.read_text()): cds.add(rid)
    real_submit = cds.submit
    def submit(*a, **k):
        r = real_submit(*a, **k); state.write_text(json.dumps(list(cds.remotes))); return r
    cds.submit = submit
    if crash == "after_submit": cds.hook = lambda point, *a: die() if point == "get_results" else None
    if crash == "mid_download": cds.hook = lambda point, *a: die() if point == "download_half" else None
    if crash == "after_rename_before_manifest":
        real_wm = F.write_manifest; calls = []
        def wm(*a, **k):
            calls.append(1)
            if len(calls) == 1: die()
            return real_wm(*a, **k)
        F.write_manifest = wm
    if crash == "after_manifest_before_clear": F.Jobs.clear = die
    months = [(2026, 11, 25)]
    rows = F.read_manifest(out / "manifest.csv")
    todo, jobs, notes = F.recover_and_plan(out, months, rows, verify_fn=T.fake_verify)
    for n in notes: print("recovery:", n)
    F.collect(cds, jobs, rows, [t for t in todo if t[0] == "single"], out, lambda s: None, T.fake_verify)
    print("finished downloads:", cds.downloads)
''')


class Kill(unittest.TestCase):
    """A real process is killed with SIGKILL (no cleanup runs, like a power cut or a reboot), then started again."""
    def start(self, crash):
        base = folder(self); out = base / "era5_recent"; out.mkdir()
        self.finished = out / F.fname("single", 2026, 10)                          # a month finished long ago
        self.finished.write_bytes(GOOD + b"older month")
        sha_old, size_old = F.sha256_file(self.finished)
        rows = {self.finished.name: F.manifest_row("single", 2026, 10, 31, size_old, {"steps": 744, "preliminary": False},
                                                   F.dt.datetime(2026, 12, 1, tzinfo=F.dt.timezone.utc), sha_old, "computed_at_download")}
        F.write_manifest(out / "manifest.csv", rows)
        self.before = (sha_old, self.finished.stat().st_ino, self.finished.stat().st_mtime_ns)
        return base, out

    def child(self, base, out, crash):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-B", "-c", CHILD, str(ROOT), str(out), crash], capture_output=True, text=True, env=env, timeout=120)

    def check_recovered(self, base, out, downloads=None):
        log = (base / "cds_log.txt").read_text().split("\n")
        self.assertEqual([l for l in log if l], ["submit job-1"])                    # ONE CDS request in total, across both processes
        self.assertEqual((out / NAME).read_bytes(), GOOD)
        row = F.read_manifest(out / "manifest.csv")[NAME]
        self.assertEqual((row["verified"], row["sha256"]), ("yes", sha(GOOD)))
        self.assertEqual(F.sha256_file(self.finished)[0], self.before[0])           # the finished month is byte-identical ...
        st = self.finished.stat(); self.assertEqual((st.st_ino, st.st_mtime_ns), self.before[1:])   # ... and was not even rewritten
        left = [p.name for p in out.iterdir() if p.name.endswith((".part", ".download", ".tmp"))]
        self.assertEqual(left, [])
        self.assertIsNone(F.Jobs(out / "jobs.json").get(NAME))                       # id cleared once the file was stored
        self.assertEqual(F.verify_all(out, F.read_manifest(out / "manifest.csv"))[0], [])

    def run_kill(self, crash):
        base, out = self.start(crash)
        r1 = self.child(base, out, crash)
        self.assertEqual(r1.returncode, -signal.SIGKILL, r1.stderr[-500:])           # it really was killed
        r2 = self.child(base, out, "none")
        self.assertEqual(r2.returncode, 0, r2.stderr[-800:])
        return base, out, r2.stdout

    def test_killed_after_the_request_was_submitted(self):
        base, out, o = self.run_kill("after_submit"); self.check_recovered(base, out)
        self.assertIn("finished downloads: 1", o)                                    # re-attached to job-1 and downloaded it

    def test_killed_in_the_middle_of_a_download(self):
        base, out, o = self.run_kill("mid_download"); self.check_recovered(base, out)
        self.assertIn("finished downloads: 1", o)                                    # (the first process's partial download was removed)

    def test_killed_after_the_file_was_renamed_but_before_the_manifest(self):
        base, out, o = self.run_kill("after_rename_before_manifest"); self.check_recovered(base, out)
        self.assertIn("recovery: adopted " + NAME, o)                                # found complete, verified, adopted
        self.assertIn("finished downloads: 0", o)                                    # NOT downloaded again

    def test_killed_after_the_manifest_but_before_the_job_id_was_cleared(self):
        base, out, o = self.run_kill("after_manifest_before_clear"); self.check_recovered(base, out)
        self.assertIn("finished downloads: 0", o)


class Integrity(unittest.TestCase):
    def setUp(self):
        self.out = folder(self); self.rows = {}
        for key, y, m, nd in (("single", 2026, 10, 31), ("pressure", 2026, 10, 31)):
            p = self.out / F.fname(key, y, m); data = GOOD + key.encode(); p.write_bytes(data)
            self.rows[p.name] = F.manifest_row(key, y, m, nd, len(data), {"steps": nd * 24, "preliminary": False},
                                               F.dt.datetime(2026, 12, 1, tzinfo=F.dt.timezone.utc), sha(data), "computed_at_download")
        F.write_manifest(self.out / "manifest.csv", self.rows)
        self.a, self.b = self.out / F.fname("single", 2026, 10), self.out / F.fname("pressure", 2026, 10)

    def test_intact_files_pass(self): self.assertEqual(F.verify_all(self.out, self.rows), ([], 0))

    def test_changed_byte_is_found_by_checksum_although_the_size_is_the_same(self):
        d = bytearray(self.a.read_bytes()); d[100] ^= 1; self.a.write_bytes(bytes(d))
        problems, _ = F.verify_all(self.out, self.rows)
        self.assertEqual(len(problems), 1); self.assertIn("SHA-256 differs", problems[0])
        self.assertEqual(F.reconcile(self.out, self.rows, fake_verify), [])           # the start-up check is size only, and says so in its docs

    def test_truncated_file_is_found_and_quarantined_and_wanted_again(self):
        self.b.write_bytes(self.b.read_bytes()[:-50])
        self.assertIn("size", F.verify_all(self.out, self.rows)[0][0])
        notes = F.reconcile(self.out, self.rows, fake_verify)
        self.assertEqual(len(notes), 1); self.assertTrue(notes[0].startswith("quarantined"))
        self.assertFalse(self.b.exists()); self.assertEqual(len(list((self.out / "quarantine").glob("*.reason.txt"))), 1)
        self.assertTrue(F.wanted(self.rows, "pressure", 2026, 10, 31, self.out))     # fetched again
        self.assertFalse(F.wanted(self.rows, "single", 2026, 10, 31, self.out))      # the intact one is left alone

    def test_missing_file_is_reported_and_wanted_again(self):
        self.b.unlink()
        self.assertIn("missing", F.verify_all(self.out, self.rows)[0][0])
        self.assertTrue(any("missing" in n for n in F.reconcile(self.out, self.rows, fake_verify)))
        self.assertTrue(F.wanted(self.rows, "pressure", 2026, 10, 31, self.out))

    def test_file_without_a_checksum_is_reported_then_recorded_as_established_later(self):
        self.rows[self.a.name]["sha256"] = self.rows[self.a.name]["sha256_basis"] = ""
        self.assertIn("no SHA-256", F.verify_all(self.out, self.rows)[0][0])
        problems, n = F.verify_all(self.out, self.rows, record_missing=True)
        self.assertEqual((problems, n), ([], 1))
        self.assertEqual(self.rows[self.a.name]["sha256_basis"], "established_later")
        self.assertEqual(F.verify_all(self.out, F.read_manifest(self.out / "manifest.csv")), ([], 0))

    def test_partials_are_removed_and_good_files_untouched(self):
        before = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in (self.a, self.b)}
        for n in ("x.nc.part", "y.nc.download", "m.tmp"): (self.out / n).write_bytes(b"half")
        (self.out / "z.unzip").mkdir(); (self.out / "z.unzip" / "f").write_bytes(b"1")
        notes = F.reconcile(self.out, self.rows, fake_verify)
        self.assertEqual(len(notes), 4)
        self.assertEqual({p.name for p in self.out.iterdir()}, {self.a.name, self.b.name, "manifest.csv"})
        self.assertEqual(before, {p.name: (p.stat().st_ino, p.stat().st_mtime_ns) for p in (self.a, self.b)})

    def test_unrecorded_complete_file_is_adopted(self):
        p = self.out / F.fname("single", 2026, 9); p.write_bytes(GOOD + b"sep")
        notes = F.reconcile(self.out, self.rows, fake_verify)
        self.assertEqual(notes, [f"adopted {p.name} (600 steps)"])
        r = self.rows[p.name]; self.assertEqual((r["verified"], r["sha256"], r["sha256_basis"]), ("yes", sha(GOOD + b"sep"), "established_later"))
        self.assertIn("adopted", r["note"])

    def test_unrecorded_bad_file_is_quarantined_not_used_not_deleted(self):
        p = self.out / F.fname("single", 2026, 9); p.write_bytes(b"truncated")
        F.reconcile(self.out, self.rows, fake_verify)
        self.assertFalse(p.exists()); self.assertEqual(self.rows[p.name]["verified"], "no")
        q = list((self.out / "quarantine").glob(p.name + ".*")); self.assertTrue(any(x.read_bytes() == b"truncated" for x in q))

    def test_stale_job_ids_of_stored_files_are_forgotten_and_wanted_ones_kept(self):
        jobs = F.Jobs(self.out / "jobs.json"); jobs.set(self.a.name, "stale", None); jobs.set("era5r_single_2026_11.nc", "wanted", None)
        F.forget_unwanted_jobs(jobs, [("single", 2026, 11, 25)])
        self.assertEqual(jobs.names(), ["era5r_single_2026_11.nc"])


class SharedHelpers(unittest.TestCase):
    """The two local helpers give the same answers as the shared pgforecast ones (skipped where pgforecast cannot be imported)."""
    def test_same_as_the_shared_functions(self):
        sys.path.insert(0, str(ROOT / "src"))
        try:
            from pgforecast import archivestore, integrity
        except ImportError as e:
            self.skipTest(f"pgforecast not importable here: {e}")
        finally: sys.path.pop(0)
        d = folder(self); p = d / "f"; p.write_bytes(os.urandom(3_000_000) + b"x")
        self.assertEqual(F.sha256_file(p), integrity.sha256_file(p))
        (d / "empty").write_bytes(b""); self.assertEqual(F.sha256_file(d / "empty"), integrity.sha256_file(d / "empty"))
        F.fsync_dir(d); archivestore.fsync_dir(d)

    def test_known_value(self):
        d = folder(self); (d / "a").write_bytes(b"abc")
        self.assertEqual(F.sha256_file(d / "a"), ("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", 3))


class Locks(unittest.TestCase):
    def setUp(self):
        self.out = folder(self); (self.out / "recent").mkdir(); (self.out / "orig").mkdir()
        self.saved = F.ORIGINAL_LOCK; F.ORIGINAL_LOCK = self.out / "orig" / ".lock"; self.addCleanup(setattr, F, "ORIGINAL_LOCK", self.saved)
        self.held = []
        self.addCleanup(lambda: [(h.close() if hasattr(h, "close") else os.close(h)) for held in self.held for h in held])

    def test_second_recent_collector_is_refused(self):
        self.held.append(F.hold_locks(self.out / "recent"))
        with self.assertRaises(SystemExit) as e: F.hold_locks(self.out / "recent")
        self.assertIn("already running", str(e.exception))

    def test_refuses_to_start_while_the_original_collector_runs(self):
        F.ORIGINAL_LOCK.write_bytes(b""); orig = open(F.ORIGINAL_LOCK, "w"); fcntl.flock(orig, fcntl.LOCK_EX | fcntl.LOCK_NB)   # what fetch_era5.py holds
        self.addCleanup(orig.close)
        with self.assertRaises(SystemExit) as e: F.hold_locks(self.out / "recent")
        self.assertIn("never run both", str(e.exception))

    def test_original_collector_cannot_start_while_this_runs_and_its_lock_file_is_not_changed(self):
        F.ORIGINAL_LOCK.write_bytes(b""); st = F.ORIGINAL_LOCK.stat()
        self.held.append(F.hold_locks(self.out / "recent"))
        other = open(F.ORIGINAL_LOCK, "w")                                          # the original's own start-up lock attempt
        self.addCleanup(other.close)
        with self.assertRaises(OSError): fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual((F.ORIGINAL_LOCK.stat().st_size, F.ORIGINAL_LOCK.stat().st_ino), (st.st_size, st.st_ino))

    def test_a_missing_original_lock_file_is_not_created(self):
        self.held.append(F.hold_locks(self.out / "recent")); self.assertFalse(F.ORIGINAL_LOCK.exists())


def small_grid():
    saved = (F.NLAT, F.NLON, F.AREA); F.NLAT, F.NLON, F.AREA = 2, 2, [-20, 110, -20.25, 110.25]
    return saved


@unittest.skipUnless(HAVE_NC, "xarray / netCDF4 / numpy are not installed in this environment")
class NetCdf(unittest.TestCase):
    """Real netCDF files on a 2 x 2 grid (the checks are the same; only the grid size is patched)."""
    def setUp(self):
        saved = small_grid(); self.addCleanup(lambda: (setattr(F, "NLAT", saved[0]), setattr(F, "NLON", saved[1]), setattr(F, "AREA", saved[2])))
        self.out = folder(self)

    def make(self, path, hours=24, drop=None, vars_=None, compress=True, n=2):
        import numpy as np, xarray as xr
        t = np.array([np.datetime64(f"2026-10-{1 + h // 24:02d}T{h % 24:02d}") for h in range(hours)], "datetime64[ns]")
        if drop is not None: t = np.delete(t, drop)
        rng = np.random.default_rng(1)
        data = {v: (("valid_time", "latitude", "longitude"), rng.normal(size=(len(t), n, n)).astype("f4") + 5) for v in vars_ or F.DATASETS["single"]["vars"]}
        ds = xr.Dataset(data, {"valid_time": t, "latitude": [-20.0 - 0.25 * i for i in range(n)], "longitude": [110.0 + 0.25 * i for i in range(n)]})
        enc = {v: {"zlib": True, "complevel": 1, "chunksizes": (len(t), n, n)} for v in ds.data_vars} if compress else {}
        ds.to_netcdf(path, engine="netcdf4", encoding=enc)
        return path

    def test_good_file_passes(self):
        ok, info, problem = F.verify(self.make(self.out / "a.nc"), "single", 2026, 10, 1)
        self.assertTrue(ok, problem); self.assertEqual(info["steps"], 24)

    def test_adoption_without_a_stated_day_count(self):
        ok, info, problem = F.verify(self.make(self.out / "a.nc", hours=48), "single", 2026, 10, None)
        self.assertTrue(ok, problem); self.assertEqual(info["steps"], 48)

    def test_missing_hour_is_found(self):
        ok, _, problem = F.verify(self.make(self.out / "a.nc", drop=5), "single", 2026, 10, 1)
        self.assertFalse(ok); self.assertIn("23 time steps", problem)

    def test_a_missing_variable_is_found(self):
        ok, _, problem = F.verify(self.make(self.out / "a.nc", vars_=["t2m"]), "single", 2026, 10, 1)
        self.assertFalse(ok); self.assertIn("missing variable", problem)

    def test_truncated_file_is_found(self):
        p = self.make(self.out / "a.nc"); d = p.read_bytes(); p.write_bytes(d[: len(d) // 2])
        ok, _, problem = F.verify(p, "single", 2026, 10, 1); self.assertFalse(ok, problem)

    def test_damaged_compressed_data_is_found(self):
        F.NLAT = F.NLON = 40; F.AREA = [-20, 110, -20 - 0.25 * 39, 110 + 0.25 * 39]       # a grid big enough that the middle of the file is data
        failures = 0
        for seed in range(6):
            p = self.make(self.out / f"a{seed}.nc", n=40); d = bytearray(p.read_bytes())
            self.assertTrue(F.verify(p, "single", 2026, 10, 1)[0])                          # the undamaged file passes
            i = len(d) // 2 + seed * 7919
            for k in range(i, i + 200): d[k] ^= 0xFF
            p.write_bytes(bytes(d))
            ok, _, problem = F.verify(p, "single", 2026, 10, 1); failures += (not ok)
        self.assertEqual(failures, 6)

    def test_zip_with_a_bad_crc_is_rejected_before_it_is_merged(self):
        a, b = self.make(self.out / "i.nc"), self.make(self.out / "c.nc", vars_=["tp"])
        z = self.out / "dl"
        with zipfile.ZipFile(z, "w") as zf: zf.write(a, "data_instant.nc"); zf.write(b, "data_accum.nc")
        raw = bytearray(z.read_bytes()); raw[len(raw) // 3] ^= 0xFF; z.write_bytes(bytes(raw))
        with self.assertRaises(Exception): F.unpack(z, self.out / "merged.nc")


if __name__ == "__main__":
    unittest.main()
