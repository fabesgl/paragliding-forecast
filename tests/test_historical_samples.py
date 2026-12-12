"""Tests for the historical test sample verifier (TODO 35): scripts/verify_test_samples.py and tests/samples/historical_v1/manifest.json.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_historical_samples
No network. Originals are never written: every corruption is applied to a copy made inside evaluations/todo35/test_tmp/ (Git-ignored), one sample at a time, removed afterwards.
Real-sample tests SKIP explicitly (never silently pass) when the local sample files are absent."""
import copy, gzip, hashlib, importlib.util, json, os, shutil, sqlite3, stat, struct, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("verify_test_samples", ROOT / "scripts" / "verify_test_samples.py")
V = importlib.util.module_from_spec(spec); sys.modules["verify_test_samples"] = V; spec.loader.exec_module(V)
SCRIPT = ROOT / "scripts" / "verify_test_samples.py"
MANIFEST = ROOT / "tests" / "samples" / "historical_v1" / "manifest.json"
TMP_BASE = ROOT / "evaluations" / "todo35" / "test_tmp"


def safe_tmp():
    """A fresh directory under the Git-ignored evaluations folder (checked), after a free-space check."""
    assert "/evaluations/" in (ROOT / ".gitignore").read_text().replace("\r", "") or "\n/evaluations/" in (ROOT / ".gitignore").read_text()
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    assert shutil.disk_usage(TMP_BASE).free > 2 << 30, "not enough free disk space for the test copies"
    d = Path(tempfile.mkdtemp(dir=TMP_BASE))
    assert os.path.commonpath([os.path.realpath(d), os.path.realpath(ROOT / "evaluations")]) == os.path.realpath(ROOT / "evaluations")
    return d


# ------------------------------------------------------------------------------------------------------------------------- synthetic fixtures
def make_netcdf(path):
    import netCDF4, numpy as np
    with netCDF4.Dataset(path, "w") as d:
        d.createDimension("time", 4); d.createDimension("lat", 3); d.createDimension("lon", 2); d.title = "synthetic"
        t = d.createVariable("time", "f8", ("time",)); t.units = "days since 1949-12-01"; t.calendar = "proleptic_gregorian"; t[:] = [27118.0 + i / 24 for i in range(4)]            # 27118 days since 1949-12-01 = 2024-02-29
        la = d.createVariable("lat", "f8", ("lat",)); la.units = "degrees_north"; la[:] = [-20.0, -20.25, -20.5]
        lo = d.createVariable("lon", "f8", ("lon",)); lo.units = "degrees_east"; lo[:] = [110.0, 110.25]
        x = d.createVariable("x", "f4", ("time", "lat", "lon"), fill_value=np.float32("nan")); x.units = "K"
        a = np.arange(24, dtype="f4").reshape(4, 3, 2); a[1, 1, 1] = np.nan; x[:] = a
        p = d.createVariable("p", "u2", ("lat", "lon")); p.scale_factor = 0.01; p.add_offset = 1.5; p.set_auto_maskandscale(False); p[:] = np.arange(6, dtype="u2").reshape(3, 2) * 100


def grib_message(discipline, cat, num, ftime, tpl4=0, ref=(2026, 11, 23, 12, 0, 0), stat_type=None, data=b"\x01\x02\x03\x04\x05\x06\x07\x08"):
    s1 = struct.pack(">IBHHBBBHBBBBBBB", 21, 1, 98, 0, 28, 0, 1, *ref, 0, 1)
    s3 = bytearray(72); s3[0:4] = struct.pack(">I", 72); s3[4] = 3; s3[6:10] = struct.pack(">I", 6); s3[12:14] = struct.pack(">H", 0)
    s3[30:34] = struct.pack(">I", 2); s3[34:38] = struct.pack(">I", 3); s3[46:50] = struct.pack(">I", 20_000_000 | 0x80000000); s3[50:54] = struct.pack(">I", 110_000_000)
    s3[55:59] = struct.pack(">I", 20_500_000 | 0x80000000); s3[59:63] = struct.pack(">I", 110_250_000); s3[71] = 0
    n4 = 58 if tpl4 == 8 else 34; s4 = bytearray(n4); s4[0:4] = struct.pack(">I", n4); s4[4] = 4; s4[7:9] = struct.pack(">H", tpl4); s4[9] = cat; s4[10] = num
    s4[17] = 1; s4[18:22] = struct.pack(">I", ftime); s4[22] = 103; s4[24:28] = struct.pack(">I", 2); s4[28] = 255
    if tpl4 == 8:
        s4[46] = stat_type if stat_type is not None else 0; s4[48] = 1; s4[49:53] = struct.pack(">I", 3)
    s5 = struct.pack(">IBIHIhhBB", 21, 5, 6, 0, 0, 0, 0, 8, 0)
    s6 = struct.pack(">IBB", 6, 6, 255); s7 = struct.pack(">IB", 5 + len(data), 7) + data
    body = s1 + bytes(s3) + bytes(s4) + s5 + s6 + s7 + b"7777"
    return b"GRIB" + b"\x00\x00" + bytes([discipline, 2]) + struct.pack(">Q", 16 + len(body)) + body


def make_grib(path):
    Path(path).write_bytes(grib_message(0, 3, 1, 0) + grib_message(0, 2, 2, 3, tpl4=8, stat_type=0) + grib_message(0, 0, 0, 6, data=b"\x09" * 40))


def make_idx(path):
    Path(path).write_text("1:0:d=2026112312:PRMSL:mean sea level:anl:\n2:1000:d=2026112312:UGRD:10 m above ground:anl:\n3:2500:d=2026112312:TMP:2 m above ground:anl:\n")


def make_csv(path):
    Path(path).write_text("id,time,value\n1,2024-02-29 11:00:07,1.5\n2,2024-02-29 11:00:18,\n3,2024-02-29 11:00:30,2.5\n")


def make_sqlite(path):
    c = sqlite3.connect(path); c.execute("create table fc (t text primary key, v real)"); c.executemany("insert into fc values (?,?)", [("2026-04-05T00:00", 1.0), ("2026-04-05T01:00", None), ("2026-04-05T02:00", 3.5)])
    c.commit(); c.close()


def make_jsongz(path):
    with gzip.open(path, "wb") as f:
        f.write(json.dumps({"fetched_utc": "2026-11-25T01:10:53+00:00", "response": [{"elevation": 786.0, "utc_offset_seconds": 39600, "hourly": {"time": ["2026-11-25T00:00", "2026-11-25T01:00"], "v": [1.0, None]}}]}).encode())


def make_json(path):
    Path(path).write_text(json.dumps({"run": "2026-06-11T00:00", "hourly": {"time": ["2026-06-11T00:00", "2026-06-11T01:00"], "v": [1.0, None]}}))


FIXTURES = {"netcdf": ("x.nc", make_netcdf, {}), "grib2": ("x.grb2", make_grib, {}), "grib2-idx": ("x.grb2.idx", make_idx, {}),
            "csv": ("x.csv", make_csv, {"time_columns": ["time"]}), "sqlite": ("x.sqlite", make_sqlite, {"probes": [{"table": "fc", "column": "t"}]}),
            "json.gz": ("x.json.gz", make_jsongz, {}), "json": ("x.json", make_json, {})}


def entry_for(root, rel, fmt, options):
    p = Path(root) / rel
    return {"id": "t_" + fmt.replace(".", "_"), "source": "synthetic", "product": "test", "format": fmt, "path": rel, "size_bytes": p.stat().st_size, "sha256": V.sha256_file(p)[0],
            "expected": json.loads(V.canonical(V.INSPECTORS[fmt](p, scan=True, options=options))), "provenance": {}, "tags": [], "evidence": {}, "limitations": [], "unknown": [], "options": options}


def codes(fails):
    return {c for c, _ in fails}


# ------------------------------------------------------------------------------------------------------------------------- the corruption operations
def flip_byte(p):
    b = bytearray(Path(p).read_bytes()); i = len(b) // 2; b[i] ^= 0x01; Path(p).write_bytes(bytes(b))


def truncate(p):
    n = Path(p).stat().st_size; os.truncate(p, n - max(1, n // 3))


def append(p):
    with open(p, "ab") as f:
        f.write(b"\x00extra")


def same_length_edit(p):
    b = bytearray(Path(p).read_bytes()); i = len(b) // 3
    b[i] = (b[i] + 7) % 256; Path(p).write_bytes(bytes(b))


def weak_check(path, size, mtime_ns):
    """What a size-and-modification-time 'check' would see. NOT integrity evidence; used only to show why it is not."""
    st = os.stat(path); return st.st_size == size and st.st_mtime_ns == mtime_ns


class SyntheticCorruption(unittest.TestCase):
    def setUp(self):
        self.tmp = safe_tmp(); self.addCleanup(shutil.rmtree, self.tmp, True)

    def fresh(self, fmt):
        name, make, options = FIXTURES[fmt]; root = self.tmp / fmt.replace(".", "_"); root.mkdir(); make(root / name)
        return root, entry_for(root, name, fmt, options)

    def test_controls_pass(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt)
                self.assertEqual(V.verify_sample(e, root), [])

    def test_single_byte_flip_detected_by_checksum_not_by_size(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); flip_byte(root / e["path"]); f = V.verify_sample(e, root)
                self.assertIn("SHA256", codes(f)); self.assertNotIn("SIZE", codes(f))

    def test_truncation(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); truncate(root / e["path"]); f = V.verify_sample(e, root)
                self.assertTrue({"SIZE", "SHA256"} <= codes(f))
                if fmt in ("netcdf", "grib2", "json.gz", "sqlite", "grib2-idx"):          # damaged structure is also seen by the content check
                    self.assertTrue(codes(f) & {"CONTENT", "CONTENT_MISMATCH"}, f)

    def test_missing_file(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); os.remove(root / e["path"])
                self.assertEqual(codes(V.verify_sample(e, root)), {"MISSING"})

    def test_appended_bytes(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); append(root / e["path"]); f = V.verify_sample(e, root)
                self.assertTrue({"SIZE", "SHA256"} <= codes(f))

    def test_same_length_modification(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); size = (root / e["path"]).stat().st_size; same_length_edit(root / e["path"])
                self.assertEqual((root / e["path"]).stat().st_size, size)
                f = V.verify_sample(e, root); self.assertIn("SHA256", codes(f)); self.assertNotIn("SIZE", codes(f))

    def test_modification_with_mtime_restored_defeats_size_and_mtime_but_not_the_checksum(self):
        for fmt in FIXTURES:
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); p = root / e["path"]; st = p.stat(); same_length_edit(p); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
                self.assertTrue(weak_check(p, e["size_bytes"], st.st_mtime_ns), "a size+mtime check is fooled")
                f = V.verify_sample(e, root); self.assertIn("SHA256", codes(f)); self.assertNotIn("SIZE", codes(f))

    def test_content_check_catches_damage_even_when_the_checksum_was_regenerated(self):
        """Truncated structured files fail the content check although size and SHA-256 were updated to match the damaged file."""
        for fmt in ("netcdf", "grib2", "json.gz", "sqlite"):
            with self.subTest(fmt=fmt):
                root, e = self.fresh(fmt); p = root / e["path"]; truncate(p)
                e2 = dict(e, size_bytes=p.stat().st_size, sha256=V.sha256_file(p)[0])
                self.assertEqual(V.verify_sample(e2, root, content=False), [])
                self.assertTrue(codes(V.verify_sample(e2, root)) & {"CONTENT", "CONTENT_MISMATCH"})

    def test_data_change_in_sqlite_seen_by_content_digest_after_checksum_regenerated(self):
        root, e = self.fresh("sqlite"); p = root / e["path"]
        c = sqlite3.connect(p); c.execute("update fc set v = 9.0 where t = '2026-04-05T00:00'"); c.commit(); c.close()
        e2 = dict(e, size_bytes=p.stat().st_size, sha256=V.sha256_file(p)[0]); f = V.verify_sample(e2, root)
        self.assertIn("CONTENT_MISMATCH", codes(f)); self.assertIn("table_content_sha256", f[0][1])

    def test_no_content_mode_still_checks_size_and_sha(self):
        root, e = self.fresh("csv"); flip_byte(root / e["path"])
        self.assertIn("SHA256", codes(V.verify_sample(e, root, content=False)))


class RealSampleCorruption(unittest.TestCase):
    """Corruptions on isolated COPIES of real samples (copied one at a time, removed afterwards); originals checked unchanged."""
    IDS = ["barra_bright_ua850_202401", "gfs_20261123_12_anl", "gfs_20261123_12_anl_idx", "gfs_20261123_12_nc", "forecast_archive_2026-11-25T0110Z", "openmeteo_hist_prev_subset",
           "openmeteo_single_2026-06-11", "bom_dwo_3027_202611", "mystic_aggregated_ffwx", "era5_orig_2008_02"]
    OPS = {"flip": flip_byte, "truncate": truncate, "append": append, "same_length": same_length_edit}

    @classmethod
    def setUpClass(cls):
        cls.m = json.loads(MANIFEST.read_text()); cls.by = {s["id"]: s for s in cls.m["samples"]}

    def original(self, sid):
        p = ROOT / self.by[sid]["path"]
        if not p.is_file():
            self.skipTest(f"real sample {sid} not present locally ({self.by[sid]['path']})")
        return p

    def test_real_samples(self):
        need = 2 * 40 << 20; self.assertGreater(shutil.disk_usage(TMP_BASE.parent if TMP_BASE.parent.exists() else ROOT).free, need)
        ran = 0
        for sid in self.IDS:
            with self.subTest(sample=sid):
                src = self.original(sid); e = self.by[sid]; before = (src.stat().st_size, src.stat().st_mtime_ns, V.sha256_file(src)[0])
                for opname, op in list(self.OPS.items()) + [("missing", None)]:
                    tmp = safe_tmp()
                    try:
                        dst = tmp / e["path"]; dst.parent.mkdir(parents=True); shutil.copyfile(src, dst)
                        self.assertEqual(os.stat(dst).st_nlink, 1); self.assertFalse(os.path.samefile(src, dst)); self.assertFalse(os.path.islink(dst))
                        self.assertEqual(V.verify_sample(e, tmp), [], "the unmodified copy is a passing control")
                        if op is None:
                            os.remove(dst); self.assertEqual(codes(V.verify_sample(e, tmp)), {"MISSING"})
                        else:
                            op(dst); got = codes(V.verify_sample(e, tmp)); self.assertIn("SHA256", got, opname)
                            if opname in ("truncate", "append"):
                                self.assertIn("SIZE", got)
                            else:
                                self.assertNotIn("SIZE", got)
                    finally:
                        shutil.rmtree(tmp, True)
                ran += 1
                self.assertEqual(before, (src.stat().st_size, src.stat().st_mtime_ns, V.sha256_file(src)[0]), "the original changed")
        if not ran:
            self.skipTest("no real samples present")

    def test_real_mtime_restored(self):
        sid = "gfs_20261123_12_anl"; src = self.original(sid); e = self.by[sid]; tmp = safe_tmp()
        try:
            dst = tmp / e["path"]; dst.parent.mkdir(parents=True); shutil.copyfile(src, dst); st = dst.stat(); same_length_edit(dst); os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertTrue(weak_check(dst, e["size_bytes"], st.st_mtime_ns)); self.assertIn("SHA256", codes(V.verify_sample(e, tmp)))
        finally:
            shutil.rmtree(tmp, True)


class RealManifest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = json.loads(MANIFEST.read_text())

    def test_manifest_is_structurally_sound(self):
        self.assertEqual(V.check_manifest(self.m), [])

    def test_paths_are_portable_and_no_home_directory_is_embedded(self):
        text = MANIFEST.read_text()
        self.assertNotIn("/home/", text)
        for s in self.m["samples"]:
            self.assertFalse(s["path"].startswith("/")); self.assertNotIn("..", s["path"].split("/"))

    def test_coverage_gaps_have_reasons_and_every_requirement_is_listed(self):
        for req, c in self.m["coverage"].items():
            self.assertIn(c["status"], ("covered", "partial", "gap")); self.assertTrue(c["samples"] or c.get("reason"), req)
        for must in ("src_era5_original", "src_era5_recent", "src_barra_c2", "src_gfs_reference", "src_bom_obs", "src_bom_dwo", "src_mystic_raw", "src_mystic_aggregated",
                     "src_openmeteo_hist_prev", "src_openmeteo_single", "fmt_grib2", "fmt_netcdf", "fmt_json_gz", "fmt_csv", "fmt_sqlite", "leap_day", "mystic_thinned"):
            self.assertEqual(self.m["coverage"][must]["status"], "covered", must)

    def test_every_sample_has_all_required_fields_and_unknowns_are_explicit(self):
        for s in self.m["samples"]:
            self.assertEqual([k for k in V.REQUIRED if k not in s], [], s["id"]); self.assertIsInstance(s["unknown"], list)

    def test_all_real_samples_verify(self):
        missing = [s["id"] for s in self.m["samples"] if not (ROOT / s["path"]).is_file()]
        if missing:
            self.skipTest(f"{len(missing)} real sample files are not present locally, e.g. {missing[:3]}")
        results = V.verify_manifest(self.m, ROOT)
        self.assertEqual({k: v for k, v in results.items() if v}, {})
        self.assertEqual(results, V.verify_manifest(self.m, ROOT), "a second run gives the same result")


class PathSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = safe_tmp(); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"; (self.root / "d").mkdir(parents=True); (self.root / "d" / "f.txt").write_text("x")
        self.outside = self.tmp / "outside.txt"; self.outside.write_text("secret")

    def test_good_path(self):
        self.assertEqual(V.resolve_sample_path(self.root, "d/f.txt"), Path(os.path.realpath(self.root)) / "d" / "f.txt")

    def test_bad_paths_refused(self):
        for bad in ("", "/etc/passwd", "../outside.txt", "d/../../outside.txt", "d/./f.txt", "d//f.txt", "d\\f.txt", "C:/x", "d/f\x00.txt", None, 5):
            with self.subTest(bad=bad), self.assertRaises(V.SamplePathError):
                V.resolve_sample_path(self.root, bad)

    def test_symlink_inside_root_pointing_outside_refused(self):
        os.symlink(self.outside, self.root / "d" / "link.txt"); os.symlink(self.tmp, self.root / "dirlink")
        for rel in ("d/link.txt", "dirlink/outside.txt"):
            with self.subTest(rel=rel), self.assertRaises(V.SamplePathError):
                V.resolve_sample_path(self.root, rel)

    def test_symlinked_sample_is_reported_not_followed(self):
        os.symlink(self.outside, self.root / "d" / "link.txt")
        e = {k: "x" for k in V.REQUIRED}; e.update(path="d/link.txt", size_bytes=6, sha256="0" * 64, format="csv")
        self.assertEqual(codes(V.verify_sample(e, self.root)), {"PATH"})

    def test_a_file_in_a_directory_position_is_a_path_error_not_a_traceback(self):
        """Round 2 R3: root/afile is a file, the sample path is afile/inner.csv (and deeper)."""
        (self.root / "afile").write_text("x")
        for rel in ("afile/inner.csv", "afile/a/b/inner.csv"):
            with self.subTest(rel=rel), self.assertRaises(V.SamplePathError):
                V.resolve_sample_path(self.root, rel)
            e = {k: "x" for k in V.REQUIRED}; e.update(path=rel, size_bytes=6, sha256="0" * 64, format="csv")
            self.assertEqual(codes(V.verify_sample(e, self.root)), {"PATH"})
        self.assertTrue(str(V.resolve_sample_path(self.root, "d/missing.txt")).endswith("d/missing.txt"))        # an absent file in a real directory is still reported as MISSING by the caller
        e = {k: "x" for k in V.REQUIRED}; e.update(path="d/missing.txt", size_bytes=6, sha256="0" * 64, format="csv"); self.assertEqual(codes(V.verify_sample(e, self.root)), {"MISSING"})

    def test_verifier_never_writes(self):
        make_csv(self.root / "d" / "s.csv"); e = entry_for(self.root, "d/s.csv", "csv", {})
        snap = lambda: sorted((str(p.relative_to(self.root)), p.stat().st_mtime_ns, p.stat().st_size) for p in self.root.rglob("*"))
        before = snap(); V.verify_sample(e, self.root); self.assertEqual(before, snap())


class Hashing(unittest.TestCase):
    def test_incremental_hash_equals_hashlib_at_chunk_boundaries(self):
        tmp = safe_tmp(); self.addCleanup(shutil.rmtree, tmp, True)
        for n in (0, 1, 6, 7, 8, 1 << 20, (1 << 20) + 1, 3 * (1 << 20) + 7):
            p = tmp / f"f{n}"; p.write_bytes(os.urandom(min(n, 5000)) * (n // 5000 + 1) if n else b""); p.write_bytes(p.read_bytes()[:n])
            self.assertEqual(V.sha256_file(p), (hashlib.sha256(p.read_bytes()).hexdigest(), n)); self.assertEqual(V.sha256_file(p, chunk=7)[0], hashlib.sha256(p.read_bytes()).hexdigest())

    def test_memory_does_not_grow_with_file_size(self):
        """A 400 MB sparse file (no disk used) is hashed in a child process; its peak RSS stays within 40 MB of an idle interpreter that imported the module."""
        tmp = safe_tmp(); self.addCleanup(shutil.rmtree, tmp, True); big = tmp / "big.bin"
        with open(big, "wb") as f:
            f.truncate(400 << 20)
        code = ("import resource,sys,importlib.util\n"
                f"spec=importlib.util.spec_from_file_location('v', r'{SCRIPT}'); V=importlib.util.module_from_spec(spec); sys.modules['v']=V; spec.loader.exec_module(V)\n"
                "base=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
                f"d,n=V.sha256_file(r'{big}')\n"
                "peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
                "print(n, (peak-base)/1024)\n")
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(int(out[0]), 400 << 20); self.assertLess(float(out[1]), 40.0, f"RSS grew by {out[1]} MiB while hashing 400 MiB")


class CliFixture(unittest.TestCase):
    """Synthetic sample root (one sample per format), a manifest for it and a working directory elsewhere."""
    def setUp(self):
        self.tmp = safe_tmp(); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "sampleroot"; self.root.mkdir(); self.elsewhere = self.tmp / "elsewhere"; self.elsewhere.mkdir()
        samples = []
        for fmt, (name, make, options) in FIXTURES.items():
            make(self.root / name); e = entry_for(self.root, name, fmt, options); samples.append(e)
        self.manifest = self.tmp / "manifest.json"
        self.man = {"manifest_version": 1, "samples": samples, "coverage": {}}
        self.manifest.write_text(json.dumps(self.man))

    def run_cli(self, *args, env=None):
        e = dict(os.environ); e.pop("ALTURA_SAMPLE_ROOT", None); e.update(env or {})
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=self.elsewhere, env=e)

    def cli(self, *extra, man=None, root=None):
        if man is not None:
            self.manifest.write_text(man if isinstance(man, str) else json.dumps(man))
        return self.run_cli("--manifest", str(self.manifest), "--root", str(root or self.root), *extra)


class CommandLine(CliFixture):
    def test_works_from_another_directory_with_a_configured_root_and_is_deterministic(self):
        a = self.run_cli("--manifest", str(self.manifest), "--root", str(self.root)); b = self.run_cli("--manifest", str(self.manifest), env={"ALTURA_SAMPLE_ROOT": str(self.root)})
        self.assertEqual((a.returncode, b.returncode), (0, 0), a.stdout + a.stderr + b.stderr); self.assertEqual(a.stdout, b.stdout); self.assertIn("7 passed, 0 failed", a.stdout)

    def test_exit_status_one_on_failure_and_clear_report(self):
        flip_byte(self.root / "x.csv"); r = self.run_cli("--manifest", str(self.manifest), "--root", str(self.root))
        self.assertEqual(r.returncode, 1); self.assertIn("FAIL t_csv", r.stdout); self.assertIn("SHA256:", r.stdout)

    def test_exit_status_two_for_bad_manifest_and_root(self):
        bad = dict(self.man, samples=self.man["samples"] + [self.man["samples"][0]]); self.manifest.write_text(json.dumps(bad))
        self.assertEqual(self.run_cli("--manifest", str(self.manifest), "--root", str(self.root)).returncode, 2)
        self.manifest.write_text(json.dumps(self.man))
        self.assertEqual(self.run_cli("--manifest", str(self.manifest), "--root", str(self.tmp / "nope")).returncode, 2)

    def test_json_output_is_stable(self):
        a = self.run_cli("--manifest", str(self.manifest), "--root", str(self.root), "--json"); b = self.run_cli("--manifest", str(self.manifest), "--root", str(self.root), "--json")
        self.assertEqual(a.stdout, b.stdout); self.assertEqual(json.loads(a.stdout)["failed"], 0)

    def test_missing_required_metadata_is_reported(self):
        s = copy.deepcopy(self.man); del s["samples"][0]["provenance"]; self.manifest.write_text(json.dumps(s))
        r = self.run_cli("--manifest", str(self.manifest), "--root", str(self.root)); self.assertEqual(r.returncode, 2); self.assertIn("provenance", r.stderr)

    def test_idx_cross_check_detects_wrong_reference_time(self):
        a = self.man["samples"][1]; b = self.man["samples"][2]
        self.assertEqual((a["format"], b["format"]), ("grib2", "grib2-idx")); b2 = dict(b, index_of=a["id"])
        res = V.verify_manifest(dict(self.man, samples=[a, b2]), self.root); self.assertEqual({k: v for k, v in res.items() if v}, {})
        (self.root / "x.grb2.idx").write_text("1:0:d=2020010100:A:b:c:\n"); b3 = dict(entry_for(self.root, "x.grb2.idx", "grib2-idx", {}), index_of=a["id"])
        res = V.verify_manifest(dict(self.man, samples=[a, b3]), self.root); self.assertIn("CONTENT_MISMATCH", codes(res[b3["id"]]))


class MalformedManifest(CliFixture):
    """Review finding D: malformed manifests must end as a clear diagnostic and exit status 2, never a traceback."""

    def assertRejected(self, r, needle=None):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertNotIn("Traceback", r.stderr); self.assertTrue(r.stderr.strip(), "a diagnostic is printed")
        self.assertTrue("MANIFEST ERROR" in r.stderr or "cannot read the manifest" in r.stderr, r.stderr)
        if needle:
            self.assertIn(needle, r.stderr)

    def test_unreadable_or_invalid_json(self):
        good = json.dumps(self.man)
        cases = {"empty": "", "truncated": good[: len(good) // 2], "open brace": "{", "list": "[]", "null": "null", "number": "42", "string": '"x"', "NaN constant": good.replace('"manifest_version": 1', '"manifest_version": NaN', 1),
                 "Infinity": good.replace('"n_rows": 3', '"n_rows": Infinity', 1), "duplicate key": good.replace('"id": "t_csv"', '"id": "t_csv", "id": "t_other"', 1),
                 "deep nesting": "[" * 200000, "trailing garbage": good + " x", "bom only": "\ufeff"}
        for name, text in cases.items():
            with self.subTest(case=name):
                self.assertRejected(self.cli(man=text))
        self.manifest.write_bytes(b"\xff\xfe\x00bad"); self.assertRejected(self.run_cli("--manifest", str(self.manifest), "--root", str(self.root)))
        self.assertRejected(self.run_cli("--manifest", str(self.tmp / "no_such.json"), "--root", str(self.root)))
        self.assertRejected(self.run_cli("--manifest", str(self.tmp), "--root", str(self.root)))                    # a directory

    def mutated(self, fn):
        m = copy.deepcopy(self.man); fn(m); return m

    def test_structural_mutations_are_all_reported_cleanly(self):
        s0 = lambda m: m["samples"][0]
        grib = lambda m: m["samples"][1]; idx = lambda m: m["samples"][2]
        cases = {
            "version 2": lambda m: m.update(manifest_version=2), "version true": lambda m: m.update(manifest_version=True), "version string": lambda m: m.update(manifest_version="1"),
            "version missing": lambda m: m.pop("manifest_version"), "samples dict": lambda m: m.update(samples={}), "samples empty": lambda m: m.update(samples=[]), "samples none": lambda m: m.update(samples=None),
            "sample is int": lambda m: m["samples"].append(5), "sample is list": lambda m: m["samples"].append([1]), "sample is null": lambda m: m["samples"].append(None),
            "duplicate id": lambda m: m["samples"].append(copy.deepcopy(s0(m))), "duplicate path": lambda m: m["samples"][1].update(path=m["samples"][0]["path"]),
            "id none": lambda m: s0(m).update(id=None), "id int": lambda m: s0(m).update(id=5), "id empty": lambda m: s0(m).update(id=""), "id list": lambda m: s0(m).update(id=["a"]),
            "id dict": lambda m: s0(m).update(id={"a": 1}),
            "format unknown": lambda m: s0(m).update(format="tiff"), "format list": lambda m: s0(m).update(format=["csv"]), "format dict": lambda m: s0(m).update(format={"a": 1}),
            "sha short": lambda m: s0(m).update(sha256="ab" * 31), "sha upper": lambda m: s0(m).update(sha256=("AB" * 32)), "sha nonhex": lambda m: s0(m).update(sha256="z" * 64),
            "sha int": lambda m: s0(m).update(sha256=5), "sha none": lambda m: s0(m).update(sha256=None), "sha list": lambda m: s0(m).update(sha256=["0" * 64]),
            "size negative": lambda m: s0(m).update(size_bytes=-1), "size bool": lambda m: s0(m).update(size_bytes=True), "size string": lambda m: s0(m).update(size_bytes="5"),
            "size float": lambda m: s0(m).update(size_bytes=1.5), "size none": lambda m: s0(m).update(size_bytes=None),
            "path empty": lambda m: s0(m).update(path=""), "path absolute": lambda m: s0(m).update(path="/etc/passwd"), "path dotdot": lambda m: s0(m).update(path="../x.csv"),
            "path inner dotdot": lambda m: s0(m).update(path="a/../x.csv"), "path drive": lambda m: s0(m).update(path="C:/x.csv"), "path backslash": lambda m: s0(m).update(path="a\\x.csv"),
            "path int": lambda m: s0(m).update(path=5), "path none": lambda m: s0(m).update(path=None), "path home": lambda m: s0(m).update(path="home/fabian/x.csv"),
            "path dot": lambda m: s0(m).update(path="./x.csv"), "path double slash": lambda m: s0(m).update(path="a//x.csv"), "path nul": lambda m: s0(m).update(path="a\x00b.csv"),
            "expected list": lambda m: s0(m).update(expected=[1]), "expected string": lambda m: s0(m).update(expected="x"), "provenance string": lambda m: s0(m).update(provenance="x"),
            "evidence list": lambda m: s0(m).update(evidence=[]), "tags string": lambda m: s0(m).update(tags="abc"), "tags ints": lambda m: s0(m).update(tags=[1]),
            "limitations string": lambda m: s0(m).update(limitations="x"), "unknown dict": lambda m: s0(m).update(unknown={}),
            "source empty": lambda m: s0(m).update(source=""), "product int": lambda m: s0(m).update(product=3),
            "options list": lambda m: s0(m).update(options=[]), "options time_columns string": lambda m: s0(m).update(options={"time_columns": "time"}),
            "options skip string": lambda m: s0(m).update(options={"skip_lines": "2"}), "options skip negative": lambda m: s0(m).update(options={"skip_lines": -1}),
            "options encoding int": lambda m: s0(m).update(options={"encoding": 8}), "options probes ints": lambda m: s0(m).update(options={"probes": [1]}),
            "options probes missing column": lambda m: s0(m).update(options={"probes": [{"table": "t"}]}),
            "index_of unknown": lambda m: idx(m).update(index_of="nope"), "index_of self": lambda m: idx(m).update(index_of=idx(m)["id"]), "index_of int": lambda m: idx(m).update(index_of=5),
            "index_of list": lambda m: idx(m).update(index_of=["t_grib2"]), "index_of to a csv": lambda m: idx(m).update(index_of=s0(m)["id"]),
            "index_of on a grib2": lambda m: grib(m).update(index_of=idx(m)["id"]),
            "coverage list": lambda m: m.update(coverage=[]), "coverage string": lambda m: m.update(coverage="x"),
            "coverage entry string": lambda m: m.update(coverage={"r": "x"}), "coverage bad status": lambda m: m.update(coverage={"r": {"status": "maybe", "samples": []}}),
            "coverage gap no reason": lambda m: m.update(coverage={"r": {"status": "gap", "samples": []}}), "coverage reason int": lambda m: m.update(coverage={"r": {"status": "gap", "samples": [], "reason": 5}}),
            "coverage samples string": lambda m: m.update(coverage={"r": {"status": "covered", "samples": "t_csv"}}), "coverage samples ints": lambda m: m.update(coverage={"r": {"status": "covered", "samples": [1]}}),
            "coverage unknown sample": lambda m: m.update(coverage={"r": {"status": "covered", "samples": ["nope"]}}),
            "coverage sample lacks tag": lambda m: m.update(coverage={"r": {"status": "covered", "samples": [s0(m)["id"]]}}),
            "coverage covered with no samples": lambda m: m.update(coverage={"r": {"status": "covered", "samples": []}}),
            "tag not in coverage": lambda m: s0(m).update(tags=["undeclared"]),
        }
        for k in V.REQUIRED:
            cases[f"missing {k}"] = lambda m, k=k: s0(m).pop(k)
        for name, fn in cases.items():
            with self.subTest(case=name):
                m = self.mutated(fn); errs = V.check_manifest(m); self.assertTrue(errs, "the check reports a problem"); self.assertTrue(all(isinstance(e, str) for e in errs))
                self.assertRejected(self.cli(man=m))

    def test_diagnostics_name_the_problem(self):
        for fn, needle in ((lambda m: m["samples"][0].update(sha256="z"), "sha256"), (lambda m: m["samples"][0].update(size_bytes=-1), "size_bytes"),
                           (lambda m: m["samples"][0].update(path="/etc/x"), "path"), (lambda m: m["samples"].append(copy.deepcopy(m["samples"][0])), "duplicate sample id"),
                           (lambda m: m["samples"][2].update(index_of="nope"), "index_of"), (lambda m: m.update(coverage=[]), "coverage")):
            with self.subTest(needle=needle):
                self.assertRejected(self.cli(man=self.mutated(fn)), needle)

    def test_every_wrong_type_in_every_field_never_raises(self):
        """Fuzz: replace each top-level and each sample field with values of every JSON type. The check must return a list (never raise); a wrong type is always reported."""
        bad_values = [None, True, False, 0, -3, 7, 1.5, "", "x", [], [1], ["a"], {}, {"a": 1}, [[]], [{}]]
        legal = {"provenance": [{}, {"a": 1}], "evidence": [{}, {"a": 1}], "expected": [{}, {"a": 1}], "tags": [[]], "limitations": [[], ["a"]], "unknown": [[], ["a"]], "source": ["x"], "product": ["x"],
                 "options": [{}, {"a": 1}], "index_of": [None], "id": ["x"], "path": ["x"], "size_bytes": [0, 7]}      # values that are legal for the field
        n = 0
        for field in set(self.man["samples"][0]) | set(V.REQUIRED):
            for bad in bad_values:
                m = copy.deepcopy(self.man); m["samples"][0][field] = bad; errs = V.check_manifest(m); n += 1
                self.assertIsInstance(errs, list)
                if field in V.REQUIRED + ("options", "index_of") and bad not in legal.get(field, []):
                    self.assertTrue(errs, f"{field}={bad!r} was accepted")
        for field in ("manifest_version", "samples", "coverage", "name", "purpose"):
            for bad in bad_values:
                m = copy.deepcopy(self.man); m[field] = bad; self.assertIsInstance(V.check_manifest(m), list); n += 1
        for top in (None, True, 5, "x", [], [{}], {}):
            self.assertIsInstance(V.check_manifest(top), list); self.assertTrue(V.check_manifest(top))
        self.assertGreater(n, 250)

    def test_malformed_manifest_never_reaches_the_samples(self):
        """With a bad manifest the verifier exits 2 before it opens any sample, and nothing is written (the root and manifest are byte-identical afterwards)."""
        before = {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.iterdir()}
        r = self.cli(man=self.mutated(lambda m: m["samples"][0].update(sha256="x"))); self.assertEqual(r.returncode, 2); self.assertNotIn("PASS", r.stdout); self.assertNotIn("FAIL", r.stdout)
        self.assertEqual(before, {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.root.iterdir()})

    def test_the_real_manifest_still_passes_the_stricter_check(self):
        self.assertEqual(V.check_manifest(V.load_manifest(MANIFEST)), [])


class IndexSelection(CliFixture):
    """Review finding E: verifying one GFS index on its own must work, and must say what was and was not checked."""

    def setUp(self):
        super().setUp()
        self.grib, self.idx = self.man["samples"][1], self.man["samples"][2]; self.assertEqual((self.grib["format"], self.idx["format"]), ("grib2", "grib2-idx"))
        self.idx["index_of"] = self.grib["id"]; self.manifest.write_text(json.dumps(self.man))
        self.G, self.I = self.grib["id"], self.idx["id"]

    def test_complete_verification_performs_the_cross_check(self):
        r = self.cli(); self.assertEqual(r.returncode, 0, r.stdout); self.assertIn("7 passed, 0 failed", r.stdout)
        self.assertIn("cross-checks: 1 performed, 0 against the manifest record only (companion not verified in this run), 0 not performed", r.stdout)
        self.assertIn("selection: complete manifest", r.stdout); self.assertNotIn("NOTE", r.stdout)

    def test_a_valid_index_can_be_verified_on_its_own_and_the_report_does_not_overclaim(self):
        r = self.cli("--only", self.I); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("PASS " + self.I, r.stdout); self.assertNotIn(self.G + "\n", r.stdout.replace("<-> " + self.G, ""))
        self.assertIn(f"NOTE {self.I} <-> {self.G}: cross-check against manifest record only", r.stdout); self.assertIn("was NOT verified in this run", r.stdout)
        self.assertIn("selection: PARTIAL (--only)", r.stdout); self.assertIn("0 performed, 1 against the manifest record only", r.stdout)
        j = json.loads(self.cli("--only", self.I, "--json").stdout); self.assertEqual(j["selection"], "partial (--only)"); self.assertEqual([c["status"] for c in j["crosschecks"]], ["against_manifest_record_only"])
        self.assertEqual(list(j["samples"]), [self.I])

    def test_the_unselected_companion_file_is_not_opened(self):
        os.remove(self.root / "x.grb2")                              # its file is gone, but it was not selected: the index alone still verifies, and the report says the companion was not verified
        r = self.cli("--only", self.I); self.assertEqual(r.returncode, 0, r.stdout); self.assertIn("NOT verified", r.stdout)
        r = self.cli(); self.assertEqual(r.returncode, 1); self.assertIn("MISSING", r.stdout)           # a complete verification does find it

    def test_a_selected_companion_that_fails_means_the_cross_check_is_reported_not_performed(self):
        flip_byte(self.root / "x.grb2"); r = self.cli("--only", self.G, self.I); self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL " + self.G, r.stdout); self.assertIn("PASS " + self.I, r.stdout); self.assertIn(f"cross-check not performed: {self.G} failed its own checks", r.stdout)
        self.assertIn("0 performed, 0 against the manifest record only (companion not verified in this run), 1 not performed", r.stdout)

    def test_a_damaged_index_is_reported_and_not_cross_checked(self):
        flip_byte(self.root / "x.grb2.idx"); r = self.cli("--only", self.I); self.assertEqual(r.returncode, 1); self.assertIn("SHA256", r.stdout); self.assertIn("not performed", r.stdout)

    def test_a_manifest_records_disagreement_is_found_with_the_companion_unselected_and_in_full_verification(self):
        (self.root / "x.grb2.idx").write_text("1:0:d=2020010100:A:b:c:\n"); e = entry_for(self.root, "x.grb2.idx", "grib2-idx", {}); e["index_of"] = self.G
        self.man["samples"][2] = e; self.manifest.write_text(json.dumps(self.man))
        for args in (("--only", e["id"]), ()):
            with self.subTest(args=args):
                r = self.cli(*args); self.assertEqual(r.returncode, 1, r.stdout); self.assertIn("CONTENT_MISMATCH", r.stdout); self.assertIn("inconsistent with its GRIB2 file", r.stdout)

    def test_an_index_pointing_at_a_companion_that_is_not_in_the_manifest_is_invalid(self):
        self.idx["index_of"] = "no_such_sample"; self.manifest.write_text(json.dumps(self.man))
        r = self.cli("--only", self.I); self.assertEqual(r.returncode, 2); self.assertIn("index_of refers to unknown sample no_such_sample", r.stderr)
        res = V.verify_manifest(self.man, self.root, only={self.I}); self.assertIn("METADATA", codes(res[self.I]))     # and a caller that skips the manifest check still gets a failure, not a pass
        checks = []; V.verify_manifest(self.man, self.root, only={self.I}, checks=checks); self.assertEqual(checks[0]["status"], "not_performed")

    def test_cross_checks_are_not_run_without_content_and_the_report_says_so(self):
        r = self.cli("--no-content"); self.assertEqual(r.returncode, 0); self.assertIn("cross-checks: not run (--no-content)", r.stdout)
        self.assertFalse(json.loads(self.cli("--no-content", "--json").stdout)["crosschecks_run"])

    def test_selecting_only_the_grib2_file_has_no_cross_check_to_run(self):
        r = self.cli("--only", self.G); self.assertEqual(r.returncode, 0); self.assertIn("0 performed, 0 against the manifest record only", r.stdout)

    def test_malformed_companion_metadata_is_a_manifest_error_not_a_traceback(self):
        """Round 2 R2: every value crosschecks() compares must be validated, on the index and on the (possibly unselected) companion."""
        bad = [None, True, -1, 1.5, "3", [3], {}, {"a": 1}]
        for who, key in ((self.idx, "line_count"), (self.grib, "message_count"), (self.idx, "reference_times_utc"), (self.grib, "reference_times_utc")):
            for value in bad + ([[1], "x", {}, None] if key == "reference_times_utc" else []):
                with self.subTest(sample=who["id"], key=key, value=value):
                    m = copy.deepcopy(self.man); target = next(s for s in m["samples"] if s["id"] == who["id"]); target["expected"][key] = value
                    self.assertTrue(V.check_manifest(m)); r = self.cli("--only", self.I, man=m)
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertNotIn("Traceback", r.stderr); self.assertIn("MANIFEST ERROR", r.stderr)
        m = copy.deepcopy(self.man); del next(s for s in m["samples"] if s["id"] == self.I)["expected"]["line_count"]; self.assertTrue(V.check_manifest(m))
        m = copy.deepcopy(self.man); del next(s for s in m["samples"] if s["id"] == self.G)["expected"]["message_count"]; self.assertTrue(V.check_manifest(m))
        self.assertEqual(V.check_manifest(self.man), [])
        self.assertEqual(self.cli("--only", self.I, man=self.man).returncode, 0); self.assertEqual(self.cli().returncode, 0)                   # valid: individual and complete verification still work

    def test_reports_are_deterministic(self):
        a = self.cli("--only", self.I); b = self.cli("--only", self.I); self.assertEqual(a.stdout, b.stdout)
        a = self.cli("--json"); b = self.cli("--json"); self.assertEqual(a.stdout, b.stdout)


class Relocation(CliFixture):
    """A genuinely relocated (physically copied) sample tree verifies from another working directory by either configuration method, and does not depend on where it came from."""

    def test_a_physically_relocated_tree_verifies_with_flag_and_with_environment_and_matches_the_original(self):
        new = self.tmp / "relocated" / "deeper"; shutil.copytree(self.root, new)
        orig = self.cli(); flag = self.cli(root=new); env = self.run_cli("--manifest", str(self.manifest), env={"ALTURA_SAMPLE_ROOT": str(new)})
        self.assertEqual((orig.returncode, flag.returncode, env.returncode), (0, 0, 0), flag.stdout + flag.stderr + env.stderr); self.assertEqual(orig.stdout, flag.stdout); self.assertEqual(orig.stdout, env.stdout)
        shutil.rmtree(self.root)                                         # the original location is gone: nothing may depend on it
        self.assertEqual(self.cli(root=new).stdout, orig.stdout)
        self.assertEqual(self.run_cli("--manifest", str(self.manifest), "--root", str(self.root)).returncode, 2)       # the old root no longer exists

    def test_the_flag_wins_over_the_environment_and_a_missing_environment_root_is_an_error(self):
        good = self.tmp / "good"; shutil.copytree(self.root, good); empty = self.tmp / "empty"; empty.mkdir()
        r = self.run_cli("--manifest", str(self.manifest), "--root", str(good), env={"ALTURA_SAMPLE_ROOT": str(empty)}); self.assertEqual(r.returncode, 0)
        r = self.run_cli("--manifest", str(self.manifest), env={"ALTURA_SAMPLE_ROOT": str(empty)}); self.assertEqual(r.returncode, 1); self.assertIn("MISSING", r.stdout)
        r = self.run_cli("--manifest", str(self.manifest), env={"ALTURA_SAMPLE_ROOT": str(self.tmp / "nope")}); self.assertEqual(r.returncode, 2)

    def test_a_symbolic_link_inside_the_relocated_tree_is_refused_but_a_symbolic_link_root_is_fine(self):
        new = self.tmp / "relocated"; shutil.copytree(self.root, new); link = self.tmp / "rootlink"; os.symlink(new, link)
        self.assertEqual(self.cli(root=link).returncode, 0)
        os.remove(new / "x.csv"); os.symlink(self.root / "x.csv", new / "x.csv"); r = self.cli("--only", "t_csv", root=new)
        self.assertEqual(r.returncode, 1); self.assertIn("PATH", r.stdout)


class Inspectors(unittest.TestCase):
    def setUp(self):
        self.tmp = safe_tmp(); self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_grib2_synthetic_structure(self):
        p = self.tmp / "g.grb2"; make_grib(p); r = V.inspect_grib2(p)
        self.assertEqual(r["message_count"], 3); self.assertEqual(r["templates_4"], {0: 2, 8: 1}); self.assertEqual(r["parameter_triples_distinct"], {"0.0.0": 1, "0.2.2": 1, "0.3.1": 1})
        self.assertEqual(r["statistical_processing_counts"], {"none": 2, "type0:3u1": 1}); self.assertEqual(r["grids"][0]["lat_first"], -20.0)
        self.assertLess(r["grids"][0]["lat_last"], r["grids"][0]["lat_first"]); self.assertEqual(r["reference_times_utc"], ["2026-11-23T12:00:00Z"])

    def test_grib2_garbage_and_missing_end_marker_rejected(self):
        p = self.tmp / "g.grb2"; make_grib(p); b = p.read_bytes()
        for bad in (b[:-1], b"XXXX" + b[4:], b + b"junk"):
            p.write_bytes(bad)
            with self.assertRaises(ValueError):
                V.inspect_grib2(p)

    def test_netcdf_time_decoding_and_leap_day(self):
        p = self.tmp / "n.nc"; make_netcdf(p); r = V.inspect_netcdf(p)
        self.assertEqual(r["coordinates"]["time"]["first_utc"], "2024-02-29T00:00:00Z"); self.assertTrue(r["coordinates"]["time"]["has_feb29"])
        self.assertEqual(r["coordinates"]["time"]["step_seconds_distinct"], [3600]); self.assertEqual(r["coordinates"]["lat"]["direction"], "descending")
        self.assertEqual(r["data_scan"]["x"]["n_nan"], 1); self.assertEqual(r["variables"]["p"]["attrs"]["scale_factor"], 0.01); self.assertEqual(r["data_scan"]["p"]["raw_max"], 500.0)

    def test_csv_options_and_counts(self):
        p = self.tmp / "d.csv"; p.write_bytes("junk line\n\nid,temp\n1,5\u00b0\n2,\n".encode("latin-1", "replace")); r = V.inspect_csv(p, options={"encoding": "latin-1", "skip_lines": 2})
        self.assertEqual((r["columns"], r["n_rows"], r["empty_counts"]["temp"]), (["id", "temp"], 2, 1))


if __name__ == "__main__":
    unittest.main()
