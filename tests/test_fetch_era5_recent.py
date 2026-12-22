"""Run: python -B -m unittest tests.test_fetch_era5_recent -v   (no network, nothing outside a temp folder; the Unpack tests need xarray and are skipped without it)
Updated for the recovery work (TODO 24): the 7-day lag (the five tests that failed against it), the job store with request fingerprints,
and download() leaving the job id in place until the caller has stored the verified file. Recovery behaviour: tests/test_era5_recovery.py."""
import datetime as dt, importlib.util, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fetch_era5_recent", ROOT / "scripts" / "fetch_era5_recent.py")
F = importlib.util.module_from_spec(spec); spec.loader.exec_module(F)
try:
    import xarray  # noqa: F401
    HAVE_XARRAY = True
except ImportError:
    HAVE_XARRAY = False
TODAY = dt.date(2026, 12, 2)                      # latest available day = 2026-11-25 (7-day lag)


class Months(unittest.TestCase):
    def test_lag_is_seven_days(self):
        self.assertEqual(F.LATEST_LAG_DAYS, 7)                           # the approved uncommitted edit (6 to 7), preserved

    def test_range_newest_first(self):
        ms = F.plan(TODAY)
        self.assertEqual(ms[0], (2026, 11, 25))                         # partial current month first
        self.assertEqual(ms[1], (2026, 10, 31))
        self.assertEqual(ms[-1], (2022, 1, 31))
        self.assertEqual(len(ms), 59)
        self.assertEqual(ms, sorted(ms, reverse=True))

    def test_month_with_no_day_yet_left_out(self):
        ms = F.plan(dt.date(2026, 12, 5))                                # cut-off 2026-11-28: December has nothing yet
        self.assertEqual(ms[0][:2], (2026, 11))
        ms = F.plan(dt.date(2026, 12, 8))                                # cut-off 2026-12-01
        self.assertEqual(ms[0], (2026, 12, 1))

    def test_leap_february(self):
        self.assertIn((2024, 2, 29), F.plan(TODAY))

    def test_from_to(self):
        self.assertEqual(F.plan(TODAY, (2023, 11), (2024, 1)), [(2024, 1, 31), (2023, 12, 31), (2023, 11, 30)])

    def test_task_order_single_then_pressure(self):
        t = F.tasks({}, F.plan(TODAY), Path("/nonexistent"))
        self.assertEqual(t[:3], [("single", 2026, 11, 25), ("pressure", 2026, 11, 25), ("single", 2026, 10, 31)])
        self.assertEqual(len(t), 118)


class Area(unittest.TestCase):
    def test_same_area_as_the_existing_download(self):
        src = (ROOT / "scripts" / "fetch_era5.py").read_text()          # read only
        self.assertIn(f"AREA = {F.AREA}", src)
        self.assertEqual(F.AREA, [-20, 110, -50, 160])
        self.assertEqual((F.NLAT, F.NLON), (121, 201))

    def test_request(self):
        r = F.build_request("pressure", 2026, 11, 26)
        self.assertEqual(r["area"], [-20, 110, -50, 160])
        self.assertEqual(len(r["time"]), 24)
        self.assertEqual(r["day"][-1], "26")
        self.assertEqual(sorted(r["pressure_level"]), ["700", "800", "850", "900"])
        self.assertNotIn("grid", r)                                      # native 0.25 deg
        s = F.build_request("single", 2024, 2, 29)
        self.assertEqual(len(s["variable"]), 13)
        self.assertIn("convective_available_potential_energy", s["variable"])

    def test_estimate(self):
        one = F.estimate_bytes([("single", 2026, 10, 31), ("pressure", 2026, 10, 31)])
        self.assertAlmostEqual(one, 25 * 744 * F.BYTES_PER_FIELD_STEP)
        self.assertEqual(F.fields("single"), 13); self.assertEqual(F.fields("pressure"), 12)


class ManifestAndResume(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.out = Path(self.tmp.name)

    def tearDown(self): self.tmp.cleanup()

    def done(self, rows, key, y, m, nd, prelim=False):
        (self.out / F.fname(key, y, m)).write_bytes(b"x")
        rows[F.fname(key, y, m)] = F.manifest_row(key, y, m, nd, 1, {"steps": nd * 24, "preliminary": prelim},
                                                  dt.datetime(2026, 12, 2, tzinfo=dt.timezone.utc))

    def test_manifest_round_trip(self):
        rows = {}; self.done(rows, "single", 2026, 10, 31, prelim=True); self.done(rows, "pressure", 2026, 11, 26)
        path = self.out / "manifest.csv"; F.write_manifest(path, rows)
        back = F.read_manifest(path)
        self.assertEqual(path.read_text().splitlines()[0],
                         "file,dataset,month,preliminary,size_bytes,time_steps,downloaded_at,verified,note,sha256,sha256_basis")
        r = back["era5r_single_2026_10.nc"]
        self.assertEqual((r["preliminary"], r["time_steps"], r["month"], r["verified"]), ("yes", "744", "2026-10", "yes"))
        self.assertEqual(back["era5r_pressure_2026_11.nc"]["note"], "partial month")

    def test_resume_skips_finished_months(self):
        rows = {}; ms = F.plan(TODAY, (2026, 9))
        self.done(rows, "single", 2026, 10, 31); self.done(rows, "pressure", 2026, 10, 31)
        t = F.tasks(rows, ms, self.out)
        self.assertNotIn(("single", 2026, 10, 31), t)
        self.assertEqual(t, [("single", 2026, 11, 25), ("pressure", 2026, 11, 25), ("single", 2026, 9, 30), ("pressure", 2026, 9, 30)])

    def test_partial_month_grows_unverified_or_missing_file(self):
        rows = {}
        self.done(rows, "single", 2026, 11, 20)                            # downloaded when only 20 days existed
        self.assertTrue(F.wanted(rows, "single", 2026, 11, 26, self.out))
        self.done(rows, "pressure", 2026, 10, 31); (self.out / F.fname("pressure", 2026, 10)).unlink()
        self.assertTrue(F.wanted(rows, "pressure", 2026, 10, 31, self.out))
        rows["x"] = {}; self.done(rows, "single", 2026, 9, 30); rows[F.fname("single", 2026, 9)]["verified"] = "no"
        self.assertTrue(F.wanted(rows, "single", 2026, 9, 30, self.out))

    def test_refresh_preliminary(self):
        rows = {}; self.done(rows, "single", 2026, 10, 31, prelim=True); self.done(rows, "single", 2026, 9, 30)
        self.assertFalse(F.wanted(rows, "single", 2026, 10, 31, self.out))
        self.assertTrue(F.wanted(rows, "single", 2026, 10, 31, self.out, refresh_preliminary=True))
        self.assertFalse(F.wanted(rows, "single", 2026, 9, 30, self.out, refresh_preliminary=True))

    def test_jobs_reattach_store(self):
        j = F.Jobs(self.out / "jobs.json")
        self.assertIsNone(j.get("a")); j.set("a", "id-1", "fp1"); j.set("b", "id-2", "fp2")
        self.assertEqual(F.Jobs(self.out / "jobs.json").get("a")["id"], "id-1")  # survives a restart
        j.clear("a"); self.assertIsNone(j.get("a")); self.assertEqual(j.get("b")["id"], "id-2")

    def test_old_jobs_file_with_plain_ids_is_read(self):
        (self.out / "jobs.json").write_text('{"era5r_pressure_2026_11.nc": "64e555c2-189d-4bd6-9467-4c94a3414dff"}')
        r = F.Jobs(self.out / "jobs.json").get("era5r_pressure_2026_11.nc")
        self.assertEqual((r["id"], r["fp"]), ("64e555c2-189d-4bd6-9467-4c94a3414dff", None))


class FakeRemote:
    def __init__(self, rid, status="accepted"): self.request_id, self.status, self.downloaded = rid, status, None
    def get_results(self): return self
    def download(self, target): Path(target).write_bytes(b"data"); self.downloaded = target


class FakeClient:
    def __init__(self, remotes): self.remotes, self.submitted, self.client = remotes, [], self
    def get_remote(self, jid): return self.remotes[jid]
    def submit(self, collection_id, request):
        r = FakeRemote(f"new-{len(self.submitted)}"); self.submitted.append((collection_id, request)); return r


class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.out = Path(self.tmp.name); self.jobs = F.Jobs(self.out / "jobs.json")

    def tearDown(self): self.tmp.cleanup()

    def test_reattaches_to_a_queued_job(self):
        self.jobs.set(F.fname("single", 2026, 11), "old", None)
        c = FakeClient({"old": FakeRemote("old", "accepted")})
        self.assertEqual(F.download(c, self.jobs, "single", 2026, 11, 26, self.out / "t"), "old")
        self.assertEqual(c.submitted, [])
        self.assertEqual(self.jobs.get(F.fname("single", 2026, 11))["id"], "old")   # kept until the verified file is stored

    def test_resubmits_when_stored_job_died(self):
        self.jobs.set(F.fname("single", 2026, 11), "old", None)
        c = FakeClient({"old": FakeRemote("old", "failed")})
        F.download(c, self.jobs, "single", 2026, 11, 26, self.out / "t")
        self.assertEqual(len(c.submitted), 1)
        self.assertEqual(c.submitted[0][0], "reanalysis-era5-single-levels")


@unittest.skipUnless(HAVE_XARRAY, 'xarray is not installed in this environment')
class Unpack(unittest.TestCase):
    def test_zip_of_instant_and_accum_is_merged(self):
        import numpy as np, xarray as xr
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); t = np.array(["2026-10-01T00", "2026-10-01T01"], "datetime64[ns]")
            coords = {"valid_time": t, "latitude": [-20.0, -20.25], "longitude": [110.0, 110.25]}
            xr.Dataset({"t2m": (("valid_time", "latitude", "longitude"), np.ones((2, 2, 2), "f4"))}, coords).to_netcdf(d / "instant.nc")
            xr.Dataset({"tp": (("valid_time", "latitude", "longitude"), np.zeros((2, 2, 2), "f4"))}, coords).to_netcdf(d / "accum.nc")
            with zipfile.ZipFile(d / "dl", "w") as z:
                z.write(d / "instant.nc", "data_stream-oper_stepType-instant.nc"); z.write(d / "accum.nc", "data_stream-oper_stepType-accum.nc")
            F.unpack(d / "dl", d / "out.nc")
            with xr.open_dataset(d / "out.nc") as ds:
                self.assertEqual(sorted(ds.data_vars), ["t2m", "tp"]); self.assertEqual(ds.sizes["valid_time"], 2)
            self.assertFalse((d / "dl").exists())

    def test_plain_netcdf_renamed(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "dl").write_bytes(b"CDF\x01"); F.unpack(d / "dl", d / "out.nc")
            self.assertEqual((d / "out.nc").read_bytes(), b"CDF\x01")


if __name__ == "__main__":
    unittest.main()
