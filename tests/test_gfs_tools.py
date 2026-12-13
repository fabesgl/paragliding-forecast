"""TODO 45 (historical integrity Stage 5): GFS reference tools under version control, their corrections, and the independent request-versus-delivery verification.

Portable tests use synthetic GRIB2 messages (tests/gfs_fixtures.py: real grid header, no weather data) and a simulated provider; nothing is downloaded (the
fetcher's HTTP function is replaced). RealSamples runs only where the local collection exists (data/raw/gfs_reference) and is skipped with the reason otherwise.
Exact numerical preservation (ecCodes) is tests/test_gfs_tools_numeric.py.
"""
import datetime as dt, hashlib, importlib.util, io, json, os, re, shutil, stat, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "tests"))
from pgforecast import gfsref as G  # noqa: E402
import gfs_fixtures as F  # noqa: E402

TOOLS = ROOT / "scripts/gfs_reference"
DATA = ROOT / "data/raw/gfs_reference"
SAMPLE_CYCLES = ["20260125/00", "20260408/00", "20260714/12", "20261123/12"]      # the four TODO 35 sample cycles
SYN = ["20260101/00"]          # the coverage a one-cycle synthetic collection is verified against (stated, never read from its manifest; finding A)
FETCHED = ["20261123/12"]      # the cycle the simulated fetcher writes


def load_fetcher():
    spec = importlib.util.spec_from_file_location("fetch_gfs_ref_under_test", TOOLS / "fetch_gfs_ref.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod


def tmpdir(test):
    base = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); base.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(dir=base, prefix="gfs_")); test.addCleanup(shutil.rmtree, d, True); return d


def codes(rep): return set(rep["finding_counts"])


class Spec(unittest.TestCase):
    def test_request_specification_equals_the_collector(self):
        f = load_fetcher()
        self.assertEqual(set(f.WANT), set(G.WANT)); self.assertEqual(f.TRIPLE, G.TRIPLE); self.assertEqual(f.NPOINTS, G.NPOINTS)
        for s in G.STEPS: self.assertEqual(f.expected_fields(s), G.expected_fields(s), s)
        for k, kind in f.ACCUM.items(): self.assertEqual(G.STAT_FIELDS[k], kind)
        self.assertEqual(set(f.ACCUM), set(G.STAT_FIELDS))

    def test_observed_structure_has_the_collected_message_counts(self):
        self.assertEqual({s: sum(G.observed_structure(s).values()) for s in G.STEPS},
                         {"anl": 27, "f000": 36, **{f"f{n:03d}": 45 for n in range(1, 7)}})          # 27 + 36 + 6 x 45 = 333 per cycle

    def test_verbatim_files_match_the_recorded_original_checksums(self):
        table = dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \| verbatim", (TOOLS / "README.md").read_text(), re.M))
        self.assertEqual(len(table), 6)
        for rel, sha in table.items():
            self.assertEqual(hashlib.sha256((TOOLS / rel).read_bytes()).hexdigest(), sha, rel)
            if rel.startswith("history/"): self.assertFalse(os.stat(TOOLS / rel).st_mode & 0o111, f"{rel} must not be executable")

    def test_as_run_originals_unchanged_where_present(self):
        orig = DATA / "tools"
        if not orig.is_dir(): self.skipTest("the as-run originals (data/raw/gfs_reference/tools) are not on this machine")
        table = dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|", (TOOLS / "README.md").read_text(), re.M))
        self.assertEqual(len(table), 10)
        for rel, sha in table.items():
            self.assertEqual(hashlib.sha256((orig / Path(rel).name).read_bytes()).hexdigest(), sha, rel)

    def test_corrected_copies_keep_the_numerical_core(self):
        """The conversion arithmetic and the exact comparison are textually unchanged (the numeric test also converts real data)."""
        conv = (TOOLS / "convert_cycle.py").read_text(); ver = (TOOLS / "verify_cycle.py").read_text()
        for line in ["X = np.rint((vv / power(-D, 10.0) - R) / power(E2, 2.0)).astype(np.int64)", "return (R + X.astype(\"f8\") * power(E2, 2.0)) * power(-D, 10.0)",
                     "if not np.array_equal(decode_formula(X, R, E2, D)[~mask], v[~mask]):"]:
            self.assertIn(line, conv)
        for line in ["dec = (R + X * power(E2, 2.0)) * power(-D, 10.0)", "if mask_ok and not np.array_equal(dec[~mask], orig[~omask]):",
                     "mask_ok = np.array_equal(mask, omask) and int(omask.sum()) == v.missing_count"]:
            self.assertIn(line, ver)


class FetcherCorrections(unittest.TestCase):
    def setUp(self): self.f = load_fetcher()

    def test_the_original_data_count_check_was_dead_code(self):
        npoints, ndata = self.f.NPOINTS, 5
        original = (npoints != self.f.NPOINTS or ndata not in (self.f.NPOINTS, None) and False)      # the expression of the as-run collector
        self.assertFalse(original, "the original expression never rejects a wrong data count")
        self.assertIn("wrong", "wrong" if self.f.data_count_problem({"npoints": npoints, "ndata": ndata, "bitmap_indicator": 255}) else "")

    def test_data_count_against_grid_and_bitmap(self):
        ref = dt.datetime(2026, 1, 1, tzinfo=dt.UTC); n = G.NPOINTS
        bm = bytearray((n + 7) // 8); [bm.__setitem__(i, 0xFF) for i in range(10)]                   # 80 bits set
        cases = [(F.message("TMP:850 mb:", "anl", ref, "anl"), None),
                 (F.message("TMP:850 mb:", "anl", ref, "anl", ndata=n - 1), "without a bitmap"),
                 (F.message("TMP:850 mb:", "anl", ref, "anl", ndata=80, bitmap=bytes(bm)), None),
                 (F.message("TMP:850 mb:", "anl", ref, "anl", ndata=81, bitmap=bytes(bm)), "bits set"),
                 (F.message("TMP:850 mb:", "anl", ref, "anl", npoints=100, ndata=100), "grid size")]
        for blob, want in cases:
            m = self.f.walk_grib2(blob)[0]; why = self.f.data_count_problem(m)
            if want is None: self.assertIsNone(why)
            else: self.assertIn(want, why)
        m = self.f.walk_grib2(cases[0][0])[0]; m["bitmap_indicator"] = 254
        self.assertIn("not supported", self.f.data_count_problem(m))

    def provider(self, src, idx, tamper=None, short=False):
        def http(url, headers=None, method="GET", tries=5, timeout=180):
            if url.endswith(".idx"): return 200, {}, idx.encode()
            if method == "HEAD": return 200, {"Content-Length": str(len(src)), "ETag": '"e"', "Last-Modified": "lm"}, b""
            s, e = map(int, headers["Range"][6:].split("-")); body = src[s:e + 1]
            if tamper: body = tamper(s, body)
            return 206, {}, body[:-1] if short else body
        return http

    def fetch(self, root, step="f003", **kw):
        ref = dt.datetime(2026, 11, 23, 12, tzinfo=dt.UTC); src, idx = F.source_file(ref, step)
        with mock.patch.object(self.f, "http", self.provider(src, idx, **kw)), mock.patch.object(self.f.time, "sleep", lambda s: None):
            return self.f.fetch_one(str(root), ref.date(), "12", step, 2), src, idx

    def test_offline_fetch_stores_exactly_the_requested_messages_and_verifies(self):
        root = tmpdir(self)
        for step in G.STEPS:
            rec, src, idx = self.fetch(root, step)
            with open(root / "manifest.jsonl", "a") as fh: fh.write(json.dumps(rec) + "\n")
            p = root / rec["path"]
            self.assertEqual(Path(str(p) + ".idx").read_text(), idx); self.assertEqual(rec["n_messages"], sum(G.observed_structure(step).values()))
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), rec["sha256"]); self.assertEqual(rec["warnings"], [])
            self.assertEqual(sorted(x.name for x in p.parent.iterdir() if x.name.endswith(".part")), [])
        rep = G.verify_dataset(root, netcdf=False, expected=FETCHED)
        self.assertTrue(rep["passed"], rep["findings"][:3]); self.assertEqual(rep["messages"], 333)

    def test_index_is_published_before_the_subset_and_folders_are_fsynced(self):
        root = tmpdir(self); events = []
        real_replace, real_fsync_dir = os.replace, self.f.fsync_dir
        with mock.patch.object(self.f.os, "replace", lambda a, b: (events.append(("replace", Path(b).name)), real_replace(a, b))[1]), \
             mock.patch.object(self.f, "fsync_dir", lambda d: (events.append(("fsync_dir", Path(d).name)), real_fsync_dir(d))[1]):
            rec, *_ = self.fetch(root, "anl")
        reps = [e for e in events if e[0] == "replace"]
        self.assertEqual([n for _, n in reps], ["gfs.t12z.pgrb2.0p25.anl.sub.grb2.idx", "gfs.t12z.pgrb2.0p25.anl.sub.grb2"])
        for i, e in enumerate(events):
            if e[0] == "replace": self.assertEqual(events[i + 1], ("fsync_dir", "12"), "folder fsync right after each rename")
        self.assertIn(("fsync_dir", "gfs.20261123"), events); self.assertIn(("fsync_dir", "staging"), events)

    def test_a_failed_publication_leaves_no_subset_and_no_temporary_file(self):
        root = tmpdir(self); real_replace = os.replace
        def failing(a, b):
            if b.endswith(".sub.grb2"): raise OSError(28, "No space left on device")
            return real_replace(a, b)
        with mock.patch.object(self.f.os, "replace", failing), self.assertRaises(OSError): self.fetch(root, "anl")
        d = root / "staging/gfs.20261123/12"
        self.assertEqual(sorted(x.name for x in d.iterdir()), ["gfs.t12z.pgrb2.0p25.anl.sub.grb2.idx"])     # index only: no subset, no .part, no manifest line
        self.assertFalse((root / "manifest.jsonl").exists())

    def test_misidentified_message_is_recorded_and_then_fails_verification(self):
        root = tmpdir(self); ref = dt.datetime(2026, 11, 23, 12, tzinfo=dt.UTC)
        wrong = F.message("TMP:850 mb:", "3 hour fcst", ref, "f003", triple=(0, 0, 6))       # carries DPT's code under TMP's index entry
        src, idx = F.source_file(ref, "f003"); rows = G.parse_idx(idx); ends = [r[1] for r in rows[1:]] + [len(src)]
        target = next(i for i, r in enumerate(rows) if r[3] == "TMP:850 mb:")
        good = src[rows[target][1]:ends[target]]; self.assertEqual(len(good), len(wrong))
        src2 = src[:rows[target][1]] + wrong + src[ends[target]:]
        with mock.patch.object(self.f, "http", self.provider(src2, idx)), mock.patch.object(self.f.time, "sleep", lambda s: None):
            rec = self.f.fetch_one(str(root), ref.date(), "12", "f003", 2)
        self.assertTrue(any("parameter code" in w for w in rec["warnings"]))
        with open(root / "manifest.jsonl", "a") as fh: fh.write(json.dumps(rec) + "\n")
        rep = G.verify_dataset(root, cycles=None, netcdf=False, expected=FETCHED)
        self.assertTrue({"WARNINGS_RECORDED", "PARAMETER"} <= codes(rep), rep["finding_counts"])

    def test_wrong_data_count_short_read_and_missing_field_are_refused(self):
        ref = dt.datetime(2026, 11, 23, 12, tzinfo=dt.UTC)
        bad = F.message("TMP:850 mb:", "3 hour fcst", ref, "f003", ndata=G.NPOINTS - 7)
        def tamper(s, body): return bad if body[16 + 21 + 72 + 9:16 + 21 + 72 + 11] == bytes([0, 0]) and len(body) == len(bad) else body
        for kw, msg in [(dict(tamper=lambda s, b: bad if len(b) == len(bad) else b), "data values"), (dict(short=True), "short range read")]:
            root = tmpdir(self)
            with self.assertRaises(RuntimeError) as cm: self.fetch(root, "f003", **kw)
            self.assertIn(msg, str(cm.exception)); self.assertFalse((root / "staging/gfs.20261123/12/gfs.t12z.pgrb2.0p25.f003.sub.grb2").exists())
        src, idx = F.source_file(ref, "f003"); idx2 = "\n".join(l for l in idx.splitlines() if ":CAPE:" not in l)
        idx2 = "\n".join(f"{i}:{l.split(':', 1)[1]}" for i, l in enumerate(idx2.splitlines(), 1)) + "\n"
        with mock.patch.object(self.f, "http", self.provider(src, idx2)), self.assertRaises(RuntimeError) as cm:
            self.f.fetch_one(str(tmpdir(self)), ref.date(), "12", "f003", 2)
        self.assertIn("missing fields in index", str(cm.exception))


def mutated_cycle(test, step, mutate, rehash=True, cycles=("20260101/00",)):
    """A synthetic collection whose `step` file of the first cycle is changed by mutate(blobs, idx, rec) -> (blobs, idx, rec)."""
    root = tmpdir(test)
    for i, c in enumerate(cycles):
        day, cyc = c.split("/")
        F.write_cycle(root, day, cyc, mutate=(lambda s, b, x, r: mutate(b, x, r) if s == step else (b, x, r)) if i == 0 else None)
    return root


class VerifierDetection(unittest.TestCase):
    REF = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)

    def test_a_correct_collection_passes(self):
        root = tmpdir(self); F.write_cycle(root, "20260101", "00"); F.write_cycle(root, "20260101", "06")
        rep = G.verify_dataset(root, netcdf=False, expected=["20260101/00", "20260101/06"])
        self.assertTrue(rep["passed"], rep["findings"][:3]); self.assertEqual((rep["cycles"], rep["files"], rep["messages"], rep["statistical_messages"]), (2, 16, 666, 108))

    def test_single_message_defects_are_detected_even_with_a_consistent_checksum(self):
        def swap(step, i, **kw):
            def m(blobs, idx, rec):
                k, lab = rec["messages"][i]["key"], rec["messages"][i]["label"]
                b = F.message(k, lab, self.REF, step, **kw); blobs = list(blobs); blobs[i] = b; return blobs, idx, rec
            return m
        n = G.NPOINTS
        cases = [
            ("parameter code", "f003", swap("f003", 0, triple=(0, 0, 6)), {"PARAMETER", "MANIFEST_MESSAGE_MISMATCH"}),
            ("level", "f003", swap("f003", 0, level=(100, 0, 50000)), {"LEVEL"}),
            ("reference time", "f003", swap("f003", 0, ref_override=self.REF + dt.timedelta(hours=6)), {"REFERENCE_TIME"}),
            ("analysis labelled as forecast", "anl", swap("anl", 0, identity=(1, 1, 2)), {"PRODUCT_IDENTITY"}),
            ("forecast time", "f003", swap("f003", 0, forecast_time=4), {"FORECAST_TIME"}),
            ("grid size", "f003", swap("f003", 0, grid={"ni": 1439}), {"GRID"}),
            ("grid corner", "f003", swap("f003", 0, grid={"la2": 90000000}), {"GRID"}),
            ("data count", "f003", swap("f003", 0, ndata=n - 1), {"NDATA"}),
            ("bitmap count", "f003", swap("f003", 0, ndata=n, bitmap=bytes((n + 7) // 8)), {"BITMAP"}),
            ("packing template", "f003", swap("f003", 0, template5=0), {"TEMPLATE"}),
        ]
        for name, step, mut, want in cases:
            with self.subTest(name):
                rep = G.verify_dataset(mutated_cycle(self, step, mut), netcdf=False, expected=SYN)
                self.assertFalse(rep["passed"]); self.assertTrue(want <= codes(rep), (name, rep["finding_counts"]))
                self.assertNotIn("SHA256_MISMATCH", codes(rep), "checksum consistent: the identity check alone must catch it")

    def test_statistical_interval_defects(self):
        def statmut(**st):
            def m(blobs, idx, rec):
                i = next(j for j, x in enumerate(rec["messages"]) if x["key"] == "APCP:surface:")
                blobs = list(blobs); blobs[i] = F.message("APCP:surface:", "0-3 hour acc fcst", self.REF, "f003", stat=st); return blobs, idx, rec
            return m
        for st in [dict(kind="acc", length=6), dict(kind="ave", length=3), dict(kind="acc", length=3, end=self.REF + dt.timedelta(hours=6))]:
            with self.subTest(st):
                rep = G.verify_dataset(mutated_cycle(self, "f003", statmut(**st)), netcdf=False, expected=SYN)
                self.assertIn("STATISTICAL", codes(rep), rep["finding_counts"])

    def test_incomplete_duplicated_reordered_and_unexpected_deliveries(self):
        def drop(blobs, idx, rec): return blobs[:-1], idx, rec
        def dup(blobs, idx, rec): return list(blobs) + [blobs[-1]], idx, rec
        def swap(blobs, idx, rec): b = list(blobs); b[0], b[1] = b[1], b[0]; return b, idx, rec
        def extra(blobs, idx, rec):
            return list(blobs) + [F.message("TMP:850 mb:", "3 hour fcst", self.REF, "f003", triple=(0, 1, 22))], idx, rec
        def idx_without_cape(blobs, idx, rec):
            lines = [l for l in idx.splitlines() if ":CAPE:" not in l]
            i = next(j for j, x in enumerate(rec["messages"]) if x["key"] == "CAPE:surface:"); b = list(blobs); del b[i]
            return b, "\n".join(f"{n}:{l.split(':', 1)[1]}" for n, l in enumerate(lines, 1)) + "\n", rec
        def idx_extra_field(blobs, idx, rec):            # the index lists TMP 850 twice: the request would take both, the delivery has one
            lines = idx.splitlines(); last = lines[-1].split(":"); last[3], last[4] = "TMP", "850 mb"
            lines[-1] = ":".join(last); return blobs, "\n".join(lines) + "\n", rec
        cases = [("missing message", drop, {"MESSAGE_COUNT"}), ("duplicated message", dup, {"MESSAGE_COUNT"}), ("reordered", swap, {"MESSAGE_LENGTH", "MANIFEST_MESSAGE_MISMATCH"}),
                 ("unexpected extra message", extra, {"MESSAGE_COUNT", "UNEXPECTED_MESSAGE"}), ("requested field absent", idx_without_cape, {"REQUESTED_FIELD_ABSENT", "UNEXPECTED_STRUCTURE"}),
                 ("index selection differs from delivery", idx_extra_field, {"UNEXPECTED_STRUCTURE"})]
        for name, mut, want in cases:
            with self.subTest(name):
                rep = G.verify_dataset(mutated_cycle(self, "f003", mut), netcdf=False, expected=SYN)
                self.assertTrue(want <= codes(rep), (name, rep["finding_counts"]))

    def test_file_level_corruption_and_missing_evidence(self):
        root = tmpdir(self); F.write_cycle(root, "20260101", "00")
        rel = "staging/gfs.20260101/00/gfs.t00z.pgrb2.0p25.f003.sub.grb2"; p = root / rel; orig = p.read_bytes()
        def run(): return codes(G.verify_dataset(root, netcdf=False, expected=SYN))
        p.write_bytes(orig[:-1] + b"8"); self.assertEqual(run(), {"SHA256_MISMATCH", "STRUCTURE"})                # end marker damaged, size equal
        b = bytearray(orig); b[len(orig) - 6] ^= 1; p.write_bytes(bytes(b)); self.assertEqual(run(), {"SHA256_MISMATCH"})   # data byte flipped (only the checksum sees it)
        p.write_bytes(orig[:-100]); self.assertTrue({"SIZE_MISMATCH", "SHA256_MISMATCH", "STRUCTURE"} <= run())
        p.write_bytes(orig + b"x"); self.assertTrue({"SIZE_MISMATCH", "SHA256_MISMATCH", "STRUCTURE"} <= run())
        st = os.stat(p); p.write_bytes(bytes(b)); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertIn("SHA256_MISMATCH", run(), "a same-size edit with the time restored is still detected")
        p.write_bytes(orig); self.assertEqual(run(), set())
        ip = Path(str(p) + ".idx"); it = ip.read_text(); ip.write_text(it.replace("d=2026010100", "d=2026010106")); self.assertTrue({"IDX_SHA256_MISMATCH", "IDX_REFERENCE_TIME"} <= run())
        ip.write_text("garbage\n"); self.assertTrue({"IDX_MALFORMED", "IDX_SHA256_MISMATCH"} <= run())
        ip.unlink(); self.assertIn("IDX_MISSING", run()); ip.write_text(it)
        p.unlink(); self.assertIn("MISSING_FILE", run()); p.write_bytes(orig)
        p.rename(root / "moved"); p.symlink_to(root / "moved"); self.assertIn("PATH_UNSAFE", run()); p.unlink(); (root / "moved").rename(p)
        self.assertEqual(run(), set())

    def test_manifest_defects(self):
        root = tmpdir(self); F.write_cycle(root, "20260101", "00"); m = root / "manifest.jsonl"; good = m.read_text(); lines = good.splitlines()
        def run(): return codes(G.verify_dataset(root, netcdf=False, expected=SYN))
        m.write_text(good + lines[3] + "\n"); self.assertIn("DUPLICATE_KEY", run())
        m.write_text(good + "{not json\n"); self.assertIn("MANIFEST_MALFORMED", run())
        m.write_text("\n".join(lines[:3] + lines[4:]) + "\n"); self.assertIn("CYCLE_INCOMPLETE", run())
        for field, value, code in [("status", "failed", "STATUS_NOT_OK"), ("url", "https://example.invalid/x", "URL_MISMATCH"), ("warnings", ["x"], "WARNINGS_RECORDED"),
                                   ("path", "../outside.grb2", "PATH_MISMATCH"), ("n_messages", "45", "MANIFEST_MALFORMED"), ("source_size", 10, "IDX_MALFORMED")]:
            with self.subTest(field):
                r = json.loads(lines[3]); r[field] = value; m.write_text("\n".join(lines[:3] + [json.dumps(r)] + lines[4:]) + "\n")
                self.assertIn(code, run())
        m.write_text(good); self.assertEqual(run(), set())


class VerifierNetCDF(unittest.TestCase):
    def setUp(self):
        self.root = tmpdir(self); F.write_cycle(self.root, "20260101", "00"); self.nc = F.write_netcdf(self.root, "20260101", "00")

    def edit(self, fn):
        import netCDF4
        with netCDF4.Dataset(self.nc, "a") as nc: fn(nc)
        return codes(G.verify_dataset(self.root, expected=SYN))

    def test_correct_netcdf_passes_and_defects_are_detected(self):
        self.assertEqual(codes(G.verify_dataset(self.root, expected=SYN)), set())
        first = "anl__PRMSL_mean_sea_level__anl"
        cases = [("cycle attribute", lambda nc: nc.setncattr("cycle", "20260101T0600Z"), {"NETCDF_ATTR"}),
                 ("source checksum", lambda nc: nc.setncattr("source_sha256_by_step", json.dumps({"anl": "0" * 64})), {"NETCDF_SOURCE"}),
                 ("message count", lambda nc: nc.setncattr("n_messages", 332), {"NETCDF_ATTR"}),
                 ("variable reference date", lambda nc: nc[first].setncattr("dataDate", 20251231), {"NETCDF_ATTR"}),
                 ("valid time", lambda nc: nc["f003__TMP_850_mb__3_hour_fcst"].setncattr("valid_time_utc", "20260101T040000Z"), {"NETCDF_ATTR"}),
                 ("statistical length", lambda nc: nc["f003__APCP_surface__0_3_hour_acc_fcst"].setncattr("lengthOfTimeRange", 6), {"NETCDF_ATTR"}),
                 ("source index", lambda nc: nc[first].setncattr("source_message_index", 99), {"NETCDF_VARIABLES"}),
                 ("unexpected variable", lambda nc: nc.createVariable("extra", "u2", ("lat", "lon")), {"NETCDF_VARIABLES"}),
                 ("coordinates", lambda nc: nc["lat"].__setitem__(0, -19.75), {"NETCDF_COORDS"})]
        pristine = self.nc.read_bytes()
        for name, fn, want in cases:
            with self.subTest(name):
                self.nc.write_bytes(pristine); self.assertTrue(want <= self.edit(fn), name)
        self.nc.write_bytes(pristine); self.nc.unlink(); self.assertIn("NETCDF_MISSING", codes(G.verify_dataset(self.root, expected=SYN)))
        self.nc.write_bytes(b"not a netcdf"); self.assertIn("NETCDF_UNREADABLE", codes(G.verify_dataset(self.root, expected=SYN)))

    def test_dup_names_get_their_time_meaning(self):
        """Finding B2-1: timeprov.gfs_name_interval (Batch 1, unchanged) is 'unknown' for '__dup2' names; the verifier strips the suffix and still checks the meaning."""
        from pgforecast import timeprov
        ref = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
        self.assertEqual(timeprov.gfs_name_interval("f003__APCP_surface__0_3_hour_acc_fcst__dup2", ref).end, None)
        self.assertEqual(codes(G.verify_dataset(self.root, expected=SYN)), set())          # the cycle has six __dup2 variables and passes


class RealSamples(unittest.TestCase):
    def setUp(self):
        if not (DATA / "manifest.jsonl").is_file(): self.skipTest("the local GFS reference collection (data/raw/gfs_reference) is not on this machine")

    def test_the_four_sample_cycles_pass(self):
        rep = G.verify_dataset(DATA, cycles=SAMPLE_CYCLES)
        self.assertEqual((rep["scope"], rep["full_collection_verified"]), ("partial", False))
        self.assertTrue(rep["passed"], rep["findings"][:5]); self.assertEqual((rep["files"], rep["messages"], rep["netcdf_files_checked"]), (32, 1332, 4))

    def test_defects_in_a_copy_of_real_files(self):
        root = tmpdir(self); day, cyc = "20261123", "12"; lines = []
        for l in (DATA / "manifest.jsonl").read_text().splitlines():
            r = json.loads(l)
            if r["key"].startswith(f"{day}/{cyc}/"):
                lines.append(l); (root / r["path"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(DATA / r["path"], root / r["path"]); shutil.copyfile(str(DATA / r["path"]) + ".idx", str(root / r["path"]) + ".idx")
        (root / "manifest.jsonl").write_text("\n".join(lines) + "\n"); shutil.copytree(DATA / "netcdf" / f"gfs.{day}", root / "netcdf" / f"gfs.{day}")
        self.assertTrue(G.verify_dataset(root, expected=[f"{day}/{cyc}"])["passed"])
        rel = json.loads(lines[3])["path"]; p = root / rel; orig = p.read_bytes()
        b = bytearray(orig); b[200000] ^= 0x10; p.write_bytes(bytes(b))
        self.assertEqual(codes(G.verify_dataset(root, expected=[f"{day}/{cyc}"])), {"SHA256_MISMATCH"})
        b = bytearray(orig); b[16 + 21 + 72 + 10] ^= 0x01; p.write_bytes(bytes(b))       # first message, section 4 octet 11: parameter number
        F.rehash(root, json.loads(lines[3])["key"])
        self.assertTrue({"PARAMETER", "MANIFEST_MESSAGE_MISMATCH", "NETCDF_SOURCE", "NETCDF_ATTR"} <= codes(G.verify_dataset(root, expected=[f"{day}/{cyc}"])))


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        spec = importlib.util.spec_from_file_location("verify_gfs_reference_cli", ROOT / "scripts/verify_gfs_reference.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()): rc = mod.main(list(args))
        return rc, out.getvalue()

    def test_exit_codes(self):
        # Round 2 (finding A): the command line always verifies against the APPROVED coverage; here it is patched to the one synthetic cycle so the full path
        # can be exercised without 144 synthetic cycles. Exit 0 = full collection verified, 3 = no finding but partial or --no-hash, 1 = findings, 2 = usage.
        root = tmpdir(self); F.write_cycle(root, "20260101", "00"); F.write_netcdf(root, "20260101", "00")
        with mock.patch.object(G, "APPROVED_CYCLES", tuple(SYN)):
            rc, out = self.run_cli("--root", str(root)); self.assertEqual(rc, 0, out); self.assertIn("RESULT: PASS", out); self.assertIn("FULL: approved collection, 1 cycles", out)
            rc, out = self.run_cli("--root", str(root), "--json"); j = json.loads(out); self.assertEqual((j["passed"], j["scope"], j["full_collection_verified"]), (True, "full", True))
            rc, out = self.run_cli("--root", str(root), "--cycle", "20260101/00", "--no-hash", "--no-netcdf")
            self.assertEqual(rc, 3, out); self.assertIn("NOT checksum-verified", out); self.assertIn("PARTIAL", out); self.assertIn("full collection NOT verified", out)
            rc, out = self.run_cli("--root", str(root), "--cycle", "20260101/00"); self.assertEqual(rc, 3, out); self.assertIn("PASS (PARTIAL", out)
            rc, out = self.run_cli("--root", str(root), "--no-hash"); self.assertEqual(rc, 3, out); self.assertIn("checksums NOT verified", out)
            p = next(root.glob("staging/*/*/*.f001.sub.grb2")); orig = p.read_bytes(); p.write_bytes(orig[:-1] + b"x")
            rc, out = self.run_cli("--root", str(root)); self.assertEqual(rc, 1); self.assertIn("FINDING SHA256_MISMATCH", out); self.assertIn("RESULT: FAIL", out)
            p.write_bytes(orig)
        rc, out = self.run_cli("--root", str(root)); self.assertEqual(rc, 1, "unpatched: the synthetic collection is not the approved one")
        self.assertIn("FINDING CYCLE_MISSING", out); self.assertIn("FINDING CYCLE_UNEXPECTED 20260101/00", out)
        self.assertEqual(self.run_cli("--root", str(root / "nowhere"))[0], 2)
        self.assertEqual(self.run_cli("--root", str(root), "--cycle", "2026-01-01")[0], 2)


class Coverage(unittest.TestCase):
    """Review round 1 finding A: full verification is judged against the independently established coverage, not against whatever the manifest still lists."""

    def two_cycles(self, cycles=("20261207/00", "20261207/06")):
        root = tmpdir(self)
        for c in cycles: F.write_cycle(root, *c.split("/"))
        return root

    def drop(self, root, prefix):
        m = root / "manifest.jsonl"; m.write_text("".join(l + "\n" for l in m.read_text().splitlines() if f'"key": "{prefix}' not in l))

    def test_approved_specification(self):
        self.assertEqual((len(G.HISTORICAL_DAYS), len(G.RECENT_DAYS), len(G.APPROVED_CYCLES)), (19, 17, 144))
        self.assertEqual((G.RECENT_DAYS[0], G.RECENT_DAYS[-1]), ("20261122", "20261208"))
        hist = re.findall(r"--days ([0-9,-]+)", (TOOLS / "history/run_historical.sh").read_text())
        self.assertEqual(sorted(d.replace("-", "") for x in hist for d in x.split(",")), sorted(G.HISTORICAL_DAYS), "equals the approved run record")
        self.assertEqual(len(set(G.APPROVED_CYCLES)), 144)

    def test_empty_manifest_fails(self):
        root = tmpdir(self); (root / "manifest.jsonl").write_text("")
        rep = G.verify_dataset(root, netcdf=False)
        self.assertFalse(rep["passed"]); self.assertFalse(rep["full_collection_verified"]); self.assertEqual(rep["finding_counts"], {"CYCLE_MISSING": 144})
        self.assertEqual(len(rep["coverage"]["missing_expected"]), 144)
        rep = G.verify_dataset(root, netcdf=False, expected=SYN); self.assertEqual(rep["finding_counts"], {"CYCLE_MISSING": 1})

    def test_missing_entire_cycle_fails(self):
        root = self.two_cycles(); exp = ["20261207/00", "20261207/06"]
        rep = G.verify_dataset(root, netcdf=False, expected=exp)                # complete GRIB2: passes, but a GRIB2-only run is never full verification (finding H)
        self.assertTrue(rep["passed"], rep["findings"][:3]); self.assertFalse(rep["full_collection_verified"]); self.assertEqual(rep["checks_skipped"], ["NetCDF"])
        self.drop(root, "20261207/06/")                                        # every entry of one cycle removed from the manifest
        rep = G.verify_dataset(root, netcdf=False, expected=exp)
        self.assertFalse(rep["passed"]); self.assertEqual(rep["finding_counts"], {"CYCLE_MISSING": 1}); self.assertEqual(rep["coverage"]["missing_expected"], ["20261207/06"])
        rep = G.verify_dataset(root, netcdf=False)                             # against the approved collection: 143 missing
        self.assertFalse(rep["passed"]); self.assertEqual(rep["finding_counts"], {"CYCLE_MISSING": 143})

    def test_missing_steps_fail(self):
        root = self.two_cycles(); self.drop(root, "20261207/00/f006")
        rep = G.verify_dataset(root, netcdf=False, expected=["20261207/00", "20261207/06"])
        self.assertEqual(rep["finding_counts"], {"CYCLE_INCOMPLETE": 1}); self.assertIn("f006", rep["findings"][0]["detail"])

    def test_unexpected_cycle_fails(self):
        root = self.two_cycles()
        rep = G.verify_dataset(root, netcdf=False, expected=["20261207/00"])
        self.assertFalse(rep["passed"]); self.assertEqual(rep["finding_counts"], {"CYCLE_UNEXPECTED": 1}); self.assertEqual(rep["coverage"]["unexpected"], ["20261207/06"])
        self.assertEqual(rep["files"], 16, "an unexpected cycle's files are still checked")

    def test_explicitly_scoped_partial_verification(self):
        root = self.two_cycles(); self.drop(root, "20261207/06/")
        rep = G.verify_dataset(root, cycles=["20261207/00"], netcdf=False)    # a selected, expected, complete cycle
        self.assertTrue(rep["passed"], rep["findings"][:3]); self.assertEqual(rep["scope"], "partial"); self.assertFalse(rep["full_collection_verified"])
        self.assertEqual((rep["cycles"], rep["files"], rep["coverage"]["missing_expected"]), (1, 8, []))
        rep = G.verify_dataset(root, cycles=["20261207/06"], netcdf=False); self.assertEqual(rep["finding_counts"], {"CYCLE_MISSING": 1})
        rep = G.verify_dataset(root, cycles=["20260101/00"], netcdf=False); self.assertEqual(rep["finding_counts"], {"CYCLE_UNEXPECTED": 1})
        for bad in ([], ["2026-12-07"]):
            with self.assertRaises(ValueError): G.verify_dataset(root, cycles=bad, netcdf=False)
        with self.assertRaises(ValueError): G.verify_dataset(root, expected=[], netcdf=False)

    def test_historical_days_record_cross_check(self):
        root = tmpdir(self); F.write_cycle(root, "20260101", "00")
        with mock.patch.object(G, "APPROVED_CYCLES", tuple(SYN)):
            self.assertEqual(G.verify_dataset(root, netcdf=False)["coverage"]["historical_days_record"], "absent (not cross-checked)")
            (root / "historical_days.txt").write_text("# selected\n" + "".join(f"X {d[:4]}-{d[4:6]}-{d[6:]}\n" for d in G.HISTORICAL_DAYS))
            rep = G.verify_dataset(root, netcdf=False); self.assertTrue(rep["passed"], rep["findings"]); self.assertEqual(rep["coverage"]["historical_days_record"], "19 days listed")
            (root / "historical_days.txt").write_text("# selected\nX 2026-01-01\n")
            self.assertEqual(G.verify_dataset(root, netcdf=False)["finding_counts"], {"COVERAGE_RECORD_MISMATCH": 1})

    def test_real_collection_coverage(self):
        if not (DATA / "manifest.jsonl").is_file(): self.skipTest("the local GFS reference collection (data/raw/gfs_reference) is not on this machine")
        recs, f = G.load_manifest(DATA)
        self.assertEqual(f, []); self.assertEqual(G.cycles_in(recs), sorted(G.APPROVED_CYCLES)); self.assertEqual(len(recs), 144 * 8)
        self.assertEqual(G.historical_days_record(DATA), sorted(G.HISTORICAL_DAYS))


class VerificationScope(unittest.TestCase):
    """Review round 2 finding H: a run that skips a required check (NetCDF or checksums) or selects cycles is never reported, returned or exited as a verified
    full collection; GRIB2-only verification remains available and says so."""

    def collection(self, netcdf=True):
        root = tmpdir(self); F.write_cycle(root, "20260101", "00")
        if netcdf: F.write_netcdf(root, "20260101", "00")
        return root

    def run_cli(self, root, *args):
        with mock.patch.object(G, "APPROVED_CYCLES", tuple(SYN)): return CommandLine.run_cli(self, "--root", str(root), *args)

    def test_complete_successful_verification(self):
        rep = G.verify_dataset(self.collection(), expected=SYN)
        self.assertEqual((rep["passed"], rep["full_collection_verified"], rep["checks_skipped"], rep["verification_level"], rep["netcdf_files_checked"]),
                         (True, True, [], "full", 1))
        rc, out = self.run_cli(self.collection()); self.assertEqual(rc, 0, out); self.assertIn("RESULT: PASS\n", out); self.assertIn("level: full)", out)

    def test_grib2_only_verification(self):
        for root in (self.collection(netcdf=False), self.collection()):          # with or without a NetCDF on disk: it is not looked at
            rep = G.verify_dataset(root, netcdf=False, expected=SYN)
            self.assertEqual((rep["passed"], rep["full_collection_verified"], rep["netcdf_files_checked"], rep["checks_skipped"]), (True, False, 0, ["NetCDF"]))
            self.assertEqual(rep["verification_level"], "full without NetCDF")
            rc, out = self.run_cli(root, "--no-netcdf"); self.assertEqual(rc, 3, out)
            self.assertIn("RESULT: PASS (NetCDF NOT verified; full collection NOT verified)", out); self.assertNotIn("RESULT: PASS\n", out)
            j = json.loads(self.run_cli(root, "--no-netcdf", "--json")[1]); self.assertFalse(j["full_collection_verified"]); self.assertEqual(j["checks_skipped"], ["NetCDF"])

    def test_missing_netcdf_files(self):
        root = self.collection(netcdf=False)
        rep = G.verify_dataset(root, expected=SYN)
        self.assertEqual((rep["passed"], rep["full_collection_verified"], rep["finding_counts"]), (False, False, {"NETCDF_MISSING": 1}))
        rc, out = self.run_cli(root); self.assertEqual(rc, 1, out); self.assertIn("RESULT: FAIL", out)

    def test_partial_cycle_selection(self):
        root = self.collection()
        rep = G.verify_dataset(root, cycles=SYN, expected=SYN)
        self.assertEqual((rep["passed"], rep["scope"], rep["full_collection_verified"], rep["verification_level"]), (True, "partial", False, "partial selection"))
        rc, out = self.run_cli(root, "--cycle", SYN[0]); self.assertEqual(rc, 3, out); self.assertIn("PASS (PARTIAL selection only; full collection NOT verified)", out)
        rc, out = self.run_cli(root, "--cycle", SYN[0], "--no-netcdf", "--no-hash"); self.assertEqual(rc, 3, out)
        self.assertIn("PASS (PARTIAL selection only; checksums NOT verified; NetCDF NOT verified; full collection NOT verified)", out)

    def test_disabled_checksum_verification(self):
        root = self.collection()
        rep = G.verify_dataset(root, full_hash=False, expected=SYN)
        self.assertEqual((rep["passed"], rep["full_collection_verified"], rep["checks_skipped"], rep["verification_level"]), (True, False, ["checksums"], "full without checksums"))
        rep = G.verify_dataset(root, full_hash=False, netcdf=False, expected=SYN)
        self.assertEqual((rep["full_collection_verified"], rep["checks_skipped"], rep["verification_level"]), (False, ["checksums", "NetCDF"], "full without checksums and NetCDF"))
        rc, out = self.run_cli(root, "--no-hash"); self.assertEqual(rc, 3, out); self.assertIn("PASS (checksums NOT verified; full collection NOT verified)", out)


if __name__ == "__main__":
    unittest.main()
