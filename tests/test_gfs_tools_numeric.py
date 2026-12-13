"""TODO 45: exact numerical preservation with the corrected converter and verifier (needs ecCodes; run in a child interpreter).

The interpreter is GFS_PYTHON or, where present, the collection's own data/raw/gfs_reference/venv/bin/python (requirements-gfs.txt). Without one that imports
eccodes, netCDF4 and numpy, every test here is SKIPPED with that reason (a skip is not a pass: the exact comparison is then unverified in that environment).
Synthetic cycles are encoded by ecCodes (tests/gfs_numeric_child.py): real grid and packing, no weather data. RealCycle also converts one real sample cycle
with the corrected converter and compares every variable with the existing NetCDF (only where the collection exists).
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "scripts/gfs_reference"
DATA = ROOT / "data/raw/gfs_reference"


def gfs_python():
    cand = os.environ.get("GFS_PYTHON") or str(DATA / "venv/bin/python")
    try:
        r = subprocess.run([cand, "-I", "-c", "import eccodes, netCDF4, numpy"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return cand if r.returncode == 0 else None


PY = gfs_python()
SKIP = "no interpreter with ecCodes (set GFS_PYTHON; see requirements-gfs.txt): exact numerical preservation NOT verified here"


def run(*args):
    r = subprocess.run([PY, "-I", *map(str, args)], capture_output=True, text=True, timeout=900)
    return r.returncode, r.stdout, r.stderr


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@unittest.skipIf(PY is None, SKIP)
class Synthetic(unittest.TestCase):
    def setUp(self):
        base = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); base.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(dir=base, prefix="gfsnum_")); self.addCleanup(shutil.rmtree, self.root, True)
        rc, out, err = run(ROOT / "tests/gfs_numeric_child.py", "build", self.root, "20260101", "00"); self.assertEqual(rc, 0, err)
        rc, out, err = run(TOOLS / "convert_cycle.py", self.root, "20260101", "00"); self.assertEqual(rc, 0, err)
        self.nc = self.root / "netcdf/gfs.20260101/gfs.t00z.regional.nc"

    def verify(self):
        rc, out, err = run(TOOLS / "verify_cycle.py", self.root, "20260101", "00")
        res = json.loads(out.strip().splitlines()[-1]) if out.strip() else {"failures": None, "details": [err[-300:]]}
        return rc, res

    def edit_nc(self, fn):
        import netCDF4
        with netCDF4.Dataset(self.nc, "a") as nc:
            nc.set_auto_maskandscale(False); fn(nc)

    def test_conversion_is_exact(self):
        rc, res = self.verify()
        self.assertEqual(rc, 0, res); self.assertEqual((res["messages"], res["exactly_equal"], res["failures"], res["masked_points"], res["statistical_fields_checked"]), (20, 20, 0, 20, 12))

    def test_an_existing_netcdf_is_never_replaced(self):
        before = sha(self.nc)
        rc, out, err = run(TOOLS / "convert_cycle.py", self.root, "20260101", "00")
        self.assertNotEqual(rc, 0); self.assertIn("never replaced", out + err); self.assertEqual(sha(self.nc), before)
        self.assertEqual([p.name for p in self.nc.parent.iterdir()], [self.nc.name], "no temporary file left")

    def test_value_mask_and_metadata_changes_are_detected(self):
        pristine = self.nc.read_bytes()
        def bump(nc):
            v = nc["f001__TMP_850_mb__1_hour_fcst"]; a = v[:]; a[100, 100] += 1; v[:] = a
        def mask(nc):
            v = next(nc[x] for x in nc.variables if x.startswith("f002__TMP")); a = v[:]; a[0, 0] = -2147483648; v[:] = a
        cases = [(bump, "values differ"), (mask, "mask differs"), (lambda nc: nc["anl__TMP_850_mb__anl"].setncattr("level", 700), "metadata level"),
                 (lambda nc: nc["f003__APCP_surface__0_3_hour_acc_fcst"].setncattr("stepRange", "0-6"), "stepRange"),
                 (lambda nc: nc["anl__TMP_850_mb__anl"].setncattr("source_message_index", 7), "variable not found"),
                 (lambda nc: nc.setncattr("source_sha256_by_step", "{}"), "source_sha256_by_step"), (lambda nc: nc.setncattr("n_messages", 19), "n_messages"),
                 (lambda nc: nc.setncattr("cycle", "20260101T0600Z"), "cycle attribute")]
        for fn, want in cases:
            with self.subTest(want):
                self.nc.write_bytes(pristine); self.edit_nc(fn); rc, res = self.verify()
                self.assertEqual(rc, 1); self.assertIn(want, json.dumps(res["details"]))

    def test_grib2_corruption_and_manifest_defects_are_detected(self):
        man = self.root / "manifest.jsonl"; good = man.read_text(); lines = good.splitlines()
        p = self.root / json.loads(lines[3])["path"]; orig = p.read_bytes()
        b = bytearray(orig); b[len(orig) // 2] ^= 0x55; p.write_bytes(bytes(b))
        rc, res = self.verify(); self.assertEqual(rc, 1); self.assertIn("SHA-256 differs", json.dumps(res["details"]))
        r = json.loads(lines[3]); r["sha256"] = sha(p); man.write_text("\n".join(lines[:3] + [json.dumps(r)] + lines[4:]) + "\n")     # checksum made consistent
        rc, res = self.verify(); self.assertNotEqual(rc, 0, "a changed data section must fail the exact comparison even with a consistent checksum")
        p.write_bytes(orig); man.write_text(good); self.assertEqual(self.verify()[0], 0)
        man.write_text(good + lines[2] + "\n"); rc, res = self.verify(); self.assertEqual(rc, 1); self.assertIn("repeated", json.dumps(res["details"]))
        self.nc.rename(self.root / "elsewhere.nc"); rc, out, err = run(TOOLS / "convert_cycle.py", self.root, "20260101", "00")
        self.assertNotEqual(rc, 0); self.assertIn("more than once", out + err); self.assertFalse(self.nc.exists())
        man.write_text(good); rc, res = self.verify(); self.assertEqual(rc, 1); self.assertIn("NetCDF missing", json.dumps(res["details"]))
        (self.root / "elsewhere.nc").rename(self.nc)
        r = json.loads(lines[5]); r["n_messages"] = 2; man.write_text("\n".join(lines[:5] + [json.dumps(r)] + lines[6:]) + "\n")
        rc, res = self.verify(); self.assertEqual(rc, 1); self.assertIn("n_messages", json.dumps(res["details"]))
        man.write_text("\n".join(lines[:7]) + "\n"); rc, res = self.verify(); self.assertEqual(rc, 1); self.assertIn("missing", json.dumps(res["details"]))


@unittest.skipIf(PY is None, SKIP)
class RealCycle(unittest.TestCase):
    def test_corrected_converter_reproduces_the_existing_netcdf(self):
        if not (DATA / "manifest.jsonl").is_file(): self.skipTest("the local GFS reference collection is not on this machine")
        base = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); out = Path(tempfile.mkdtemp(dir=base, prefix="gfsreal_")); self.addCleanup(shutil.rmtree, out, True)
        rc, o, e = run(TOOLS / "convert_cycle.py", DATA, "20261123", "12", "--out", out); self.assertEqual(rc, 0, e)
        rc, o, e = run(ROOT / "tests/gfs_numeric_child_compare.py", DATA / "netcdf/gfs.20261123/gfs.t12z.regional.nc", out / "gfs.20261123/gfs.t12z.regional.nc")
        self.assertEqual(rc, 0, o + e); res = json.loads(o); self.assertEqual((res["variables"], res["differences"]), (335, []))
        rc, o, e = run(TOOLS / "verify_cycle.py", DATA, "20261123", "12", out); self.assertEqual(rc, 0, o)


if __name__ == "__main__":
    unittest.main()
