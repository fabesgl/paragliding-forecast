"""TODO 48 (historical integrity Stage 8): Batch 2 integrated with Batch 1. End-to-end paths original data -> integrity records -> verified storage -> retrieval ->
existing consumer interface, and deterministic failure injection. Every write goes to a temporary folder (TMPDIR).

Portable classes use synthetic data only. RealSamples uses ISOLATED COPIES of the frozen TODO 35 samples (tests/samples/historical_v1/manifest.json; each copy is
checked against the frozen SHA-256 first) and is skipped, with the reason, where the samples are not on the machine (laptop-only evidence).
"""
import csv, datetime as dt, fcntl, hashlib, importlib.util, io, json, os, shutil, sqlite3, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "tests"))
from pgforecast import gfsref as G, histrecords as H, integrity as I, obsstore as O, sourcetables as S, timeprov as T  # noqa: E402
import gfs_fixtures as F  # noqa: E402
import test_histrecords as TH  # noqa: E402
import test_obsstore as TO  # noqa: E402

SAMPLES = ROOT / "tests/samples/historical_v1/manifest.json"


def tmp(test, prefix="b2_"):
    b = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); b.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(dir=b, prefix=prefix)); test.addCleanup(lambda: (subprocess.run(["chmod", "-R", "u+w", str(d)]), shutil.rmtree(d, True))); return d


class Base(unittest.TestCase):
    def setUp(self):
        self.base = tmp(self); TH.build(self.base); self.meta = self.base / "data/integrity"

    def reg(self, ds): return H.register(self.base, ds, self.meta, log=lambda s: None)
    def ver(self, ds, level=I.FULL): return H.verify(self.base, ds, self.meta, level)


class EndToEndHistorical(Base):
    def test_gfs_original_to_consumer(self):
        """GFS: request-versus-delivery verification (gfsref) -> integrity records -> verified retrieval -> consumers (GRIB2 parser, NetCDF + time meaning)."""
        g = self.base / "data/raw/gfs_reference"
        self.assertTrue(G.verify_dataset(g, expected=["20260101/00"])["passed"]); self.assertEqual(self.reg("gfs_reference")["result"], "RECORDED"); self.assertEqual(self.ver("gfs_reference")["result"], "VERIFIED")
        rel = "staging/gfs.20260101/00/gfs.t00z.pgrb2.0p25.f003.sub.grb2"
        data, info = H.read_verified(self.base, "gfs_reference", rel, self.meta)
        self.assertEqual(info["identity"], {"cycle": "20260101/00", "step": "f003", "kind": "grib2_subset"})
        p = tmp(self) / "x.grb2"; p.write_bytes(data); ms = G.read_messages(p); self.assertEqual(len(ms), 45)
        stat = [m for m in ms if m["template4"] == 8]
        self.assertTrue(all(G.valid_time(m) == dt.datetime(2026, 1, 1, 3, tzinfo=dt.UTC) for m in ms))
        self.assertEqual({(m["stat_type"], m["range_length"]) for m in stat}, {(1, 3), (0, 3)}, "accumulations (1) and averages (0) over 0-3 h")
        av = info["availability"]; self.assertEqual((av.status, av.time), ("confirmed", dt.datetime(2026, 12, 9, tzinfo=dt.UTC)))
        self.assertEqual(T.classify(av, dt.datetime(2026, 1, 1, 9, tzinfo=dt.UTC))[0], T.BLOCK,
                         "a 2026-01-01 cycle collected on 2026-12-09 is NOT treated as available on 2026-01-01 because it exists today")
        ncrel = "netcdf/gfs.20260101/gfs.t00z.regional.nc"; nbytes, _ = H.read_verified(self.base, "gfs_reference", ncrel, self.meta)
        import netCDF4
        with netCDF4.Dataset("mem", memory=nbytes) as nc:
            names = [v for v in nc.variables if "__" in v]; self.assertEqual(len(names), 333)
            iv = {n: T.gfs_name_interval(G.re.sub(r"__dup\d+$", "", n), dt.datetime(2026, 1, 1, tzinfo=dt.UTC)) for n in names}
        acc = iv["f003__APCP_surface__0_3_hour_acc_fcst"]; self.assertEqual((acc.start.hour, acc.end.hour, acc.convention), (0, 3, "grib2_statistical"))
        self.assertEqual(iv["f003__TMP_850_mb__3_hour_fcst"].convention, "instant")
        self.assertEqual(T.gfs_name_interval("f003__APCP_surface__0_3_hour_acc_fcst__dup2", dt.datetime(2026, 1, 1, tzinfo=dt.UTC)).convention, "unknown",
                         "finding B2-1: timeprov (Batch 1, unchanged) is unknown for '__dup2' names: it fails safe")

    def test_retrieval_policy_refuses_everything_unverified(self):
        for ds in H.DATASETS: self.reg(ds)
        (self.base / "data/barra2/notes.txt").write_text("?")
        refuse = [("barra_c2", "notes.txt", "class unclassified"), ("barra_c2", "nope__x__200801.nc", "not recorded"), ("openmeteo_hist_prev", "forecast.sqlite", "class snapshot"),
                  ("observations_live", "94884.csv", "class live"), ("era5_original", "manifest.csv", "class collector_state")]
        for ds, rel, why in refuse:
            with self.subTest(rel), self.assertRaisesRegex(H.NotVerified, why): H.read_verified(self.base, ds, rel, self.meta)
        p = self.base / "data/barra2/bright_area__tas__200801.nc"; orig = p.read_bytes()
        self.assertEqual(H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta)[0], orig)
        self.assertEqual(H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta)[1]["availability"].status, "unknown")
        b = bytearray(orig); b[-2] ^= 1; p.write_bytes(bytes(b))
        with self.assertRaisesRegex(H.NotVerified, "do not match"): H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta)
        nc = TH.nc(self.base / "data/barra2/bright_area__tas__200803.nc", seed=5)
        with self.assertRaisesRegex(H.NotVerified, "not recorded"): H.read_verified(self.base, "barra_c2", "bright_area__tas__200803.nc", self.meta)
        p.write_bytes(orig)
        with self.assertRaisesRegex(H.NotVerified, "over the read limit"): H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta, limit=10)
        era = H.read_verified(self.base, "era5_original", "era5_single_2008_01.nc", self.meta)[1]["availability"]
        self.assertEqual(era.status, "estimated", "ERA5 downloaded_at is the collector's estimate (timeprov), never confirmed")

    def test_preliminary_identity_and_replacement(self):
        """ERA5 preliminary: identity kept; a refresh that REPLACES the file is reported, the old record is kept, nothing is re-baselined."""
        self.reg("era5_recent"); old = H.sha256sum_lines(self.base, "era5_recent", self.meta)
        TH.nc(self.base / "data/raw/era5_recent/era5r_single_2026_11.nc.new", seed=42).replace(self.base / "data/raw/era5_recent/era5r_single_2026_11.nc")
        self.assertEqual(self.ver("era5_recent")["result"], "FAILED"); self.reg("era5_recent")
        self.assertEqual(H.sha256sum_lines(self.base, "era5_recent", self.meta), old)
        self.assertIn("era5r_single_2026_11.nc", H.latest_doc(self.meta, "era5_recent")[1]["coverage"]["preliminary_files"])


class FailureInjection(Base):
    def setUp(self):
        super().setUp(); self.assertEqual(self.reg("barra_c2")["result"], "RECORDED")
        self.ids = I.Dataset(os.path.realpath(self.base / "data/barra2"), os.path.realpath(self.meta) + "/barra_c2")

    def test_missing_or_damaged_metadata(self):
        h = self.meta / "barra_c2/head.json"; saved = h.read_bytes(); os.chmod(h.parent, 0o755); h.unlink()
        r = self.ver("barra_c2"); self.assertEqual(r["result"], "FAILED"); self.assertIn("no head record", r["problems"][0])
        with self.assertRaises(H.NotVerified): H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta)
        h.write_bytes(saved); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")
        g = self.meta / "barra_c2/manifest.000001.json"; data = g.read_bytes(); g.unlink()
        self.assertEqual(self.ver("barra_c2")["result"], "FAILED"); self.assertEqual(self.reg("barra_c2")["result"], "FAILED")
        g.write_bytes(data); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")
        d = self.meta / "provenance/barra_c2"; doc = next(d.iterdir()); keep = doc.read_bytes(); os.chmod(doc, 0o644); doc.unlink()
        self.assertEqual(self.ver("barra_c2")["result"], "FAILED"); doc.write_bytes(keep)

    def test_interrupted_record_update_head_pending(self):
        TH.nc(self.base / "data/barra2/bright_area__tas__200803.nc", seed=9)
        real = I.Dataset._write_head; n = [0]
        def once(self_, gen, sha):
            n[0] += 1
            if gen > 0 and n[0] == 1: raise KeyboardInterrupt("power loss after the generation, before the head")
            return real(self_, gen, sha)
        with mock.patch.object(I.Dataset, "_write_head", once), self.assertRaises(KeyboardInterrupt): self.reg("barra_c2")
        r = self.ver("barra_c2"); self.assertNotEqual(r["result"], "VERIFIED"); self.assertTrue(any("head record update pending" in p for p in r["problems"]))
        with self.assertRaisesRegex(H.NotVerified, "unresolved"): H.read_verified(self.base, "barra_c2", "bright_area__tas__200801.nc", self.meta)
        self.assertEqual(self.reg("barra_c2")["result"], "RECORDED"); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")
        self.assertEqual(self.reg("barra_c2")["result"], "RECORDED", "repeated recovery and rerun: idempotent")

    def test_publication_interrupted_at_every_boundary(self):
        """The provenance document publication (integrity.Dataset.publish) interrupted at each fault point: never VERIFIED meanwhile; the rerun recovers it."""
        for point in I.POINTS:
            with self.subTest(point):
                base = tmp(self); TH.build(base); meta = base / "data/integrity"
                real = I.Dataset.publish
                def crash(self_, rel, write, fault=None, _p=point):
                    def f(pt):
                        if pt == _p: raise KeyboardInterrupt(pt)
                    return real(self_, rel, write, fault=f)
                with mock.patch.object(I.Dataset, "publish", crash), self.assertRaises(KeyboardInterrupt): H.register(base, "bom_dwo", meta, log=lambda s: None)
                if point != "after_head": self.assertNotEqual(H.verify(base, "bom_dwo", meta)["result"], "VERIFIED", point)
                self.assertEqual(H.register(base, "bom_dwo", meta, log=lambda s: None)["result"], "RECORDED")
                self.assertEqual(H.verify(base, "bom_dwo", meta)["result"], "VERIFIED"); self.assertEqual(len(H.provenance_docs(meta, "bom_dwo")), 1, "no duplicate publication")

    def test_failed_recovery_then_retry(self):
        """A process killed after the intent of the provenance publication; the intent is then damaged: recovery fails (UNRESOLVED, repeatedly, nothing
        guessed); after a person restores the intent the retry completes."""
        rd = H._records_ds(self.meta); TH.nc(self.base / "data/barra2/bright_area__tas__200803.nc", seed=9)
        code = textwrap.dedent(f'''
            import os, sys; sys.path[:0] = [{str(ROOT / "src")!r}]
            from pgforecast import histrecords as H, integrity as I
            real = I.Dataset.publish
            def crash(self_, rel, write, fault=None):
                return real(self_, rel, write, fault=lambda pt: os._exit(9) if pt == "after_intent" else None)
            I.Dataset.publish = crash
            H.register({str(self.base)!r}, "barra_c2", {str(self.meta)!r}, log=lambda s: None)
            ''')
        self.assertEqual(subprocess.run([sys.executable, "-c", code]).returncode, 9)
        intent = next((rd.meta / "intents").iterdir()); good = intent.read_bytes(); os.chmod(intent, 0o644); intent.write_bytes(b"{damaged")
        r = self.reg("barra_c2"); self.assertEqual(r["result"], "FAILED"); self.assertIn("UNRESOLVED", r["detail"])
        self.assertEqual(self.reg("barra_c2")["result"], "FAILED", "repeated: still unresolved, nothing guessed")
        intent.write_bytes(good)                                                     # a person restores the intent (design G6)
        self.assertEqual(self.reg("barra_c2")["result"], "RECORDED"); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")

    def test_concurrent_access(self):
        code = textwrap.dedent(f'''
            import fcntl, os, sys, time
            fd = os.open({str(self.meta / "barra_c2/lock")!r}, os.O_RDWR); fcntl.flock(fd, fcntl.{{}})
            print("held", flush=True); sys.stdin.readline()
            ''')
        TH.nc(self.base / "data/barra2/bright_area__tas__200809.nc", seed=1)          # a new file waiting to be recorded
        # another WRITER holds the lock: registration and verification both report BUSY (never a half-finished state);
        # another VERIFICATION holds it (shared): registration is BUSY, verification runs (INCOMPLETE: the new file is pending)
        for mode, reg_result, ver_result in (("LOCK_EX", "BUSY", "BUSY"), ("LOCK_SH", "BUSY", "INCOMPLETE")):
            with self.subTest(mode), subprocess.Popen([sys.executable, "-c", code.format(mode)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
                try:
                    self.assertEqual(p.stdout.readline().strip(), "held")
                    self.assertEqual(self.reg("barra_c2")["result"], reg_result); self.assertEqual(self.ver("barra_c2")["result"], ver_result)
                finally: p.stdin.write("\n"); p.stdin.flush(); p.wait(10)
        self.assertEqual(self.reg("barra_c2")["result"], "RECORDED"); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")

    def test_manifest_and_index_inconsistency(self):
        self.reg("gfs_reference")
        man = self.base / "data/raw/gfs_reference/manifest.jsonl"; lines = man.read_text().splitlines()
        r = json.loads(lines[1]); r["key"] = "20260101/06/f000"; os.chmod(man, 0o644); man.write_text("\n".join([lines[0], json.dumps(r)] + lines[2:]) + "\n")
        self.assertIn("CYCLE_INCOMPLETE", G.verify_dataset(self.base / "data/raw/gfs_reference", netcdf=False, expected=["20260101/00"])["finding_counts"])
        self.assertEqual(self.ver("gfs_reference")["result"], "FAILED", "the recorded collector manifest changed")


class EndToEndObservations(unittest.TestCase):
    def setUp(self): self.st = O.Store(tmp(self) / "store", clock=TO.Clock(TO.NOW))

    def test_response_to_existing_readers_and_as_known_at(self):
        e = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)
        self.st.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", e, n=4))), log=lambda s: None)
        t1 = self.st.changes("94884")[-1][1]["receipt_utc"]
        later = O.Store(self.st.root, clock=TO.Clock(TO.NOW + dt.timedelta(hours=3)))
        later.collect("bom", "94884", TO.server(TO.Resp(200, TO.bom_json("94884", e + dt.timedelta(hours=1), n=4, overrides={2: {"air_temp": 33.3}}))), log=lambda s: None)
        t2 = later.changes("94884")[-1][1]["receipt_utc"]
        rows, ex = later.as_known_at("94884", T.parse_utc(t1)); self.assertEqual(len(rows), 4)
        self.assertNotIn("33.3", {r["air_temp"] for r in rows.values()}, "a correction received later is not visible before its receipt")
        rows2, _ = later.as_known_at("94884", T.parse_utc(t2)); self.assertEqual(len(rows2), 6); self.assertIn("33.3", {r["air_temp"] for r in rows2.values()})
        self.assertEqual(later.as_known_at("94884", T.parse_utc(t1) - dt.timedelta(seconds=1))[0], {}, "nothing before the first receipt")
        con = sqlite3.connect(":memory:"); p = S.Paths(tmp(self)); p.obs = later.root / "tables"
        S.build_obs_bom(con, p); n = con.execute("SELECT COUNT(*) FROM src_obs_bom WHERE station_id='94884'").fetchone()[0]; con.close(); self.assertEqual(n, 6)
        spec = importlib.util.spec_from_file_location("chk", ROOT / "scripts/check_observations.py"); m = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "argv", ["check_observations.py"]): spec.loader.exec_module(m)
        self.assertEqual(m.check(later.table_path("94884"))["rows"], 6)

    def test_mystic_bins_never_known_before_they_end(self):
        st = O.Store(tmp(self) / "s", clock=TO.Clock(TO.NOW))
        st.collect("ffwx", "ffwx_1234", TO.server(TO.Resp(200, TO.ffwx_csv("2026-12-12 15:00:05"), "text/csv")), log=lambda s: None)
        rows, ex = st.as_known_at("ffwx_1234", TO.NOW + dt.timedelta(minutes=5)); self.assertGreater(len(rows), 100); self.assertEqual(ex, {})
        av = T.derive_availability(retrieval=T.TimeValue(TO.NOW, "confirmed", "x"), interval=T.Interval(TO.NOW, TO.NOW + dt.timedelta(minutes=10), "period_starting", "x"),
                                   value_kind="observation")
        self.assertEqual(av.status, "unknown", "a receipt before the bin ends is contradictory: never a verified time")


class RealSamples(unittest.TestCase):
    """Isolated copies of the frozen TODO 35 samples through records, retrieval and consumers (laptop-only: skipped where the samples are absent)."""
    PICK = ("barra_bright_pr_202402", "barra_bright_tas_202402", "barra_bright_ua850_202401", "openmeteo_single_2026-06-11", "openmeteo_single_2026-11-23",
            "mystic_raw_1a")

    @classmethod
    def setUpClass(cls):
        if not SAMPLES.is_file(): raise unittest.SkipTest("TODO 35 sample manifest absent")
        with open(SAMPLES) as fh: cls.m = {e["id"]: e for e in json.load(fh)["samples"]}
        root = Path(os.environ.get("ALTURA_SAMPLE_ROOT", ROOT))
        need = [cls.m[i] for i in cls.PICK] + [e for e in cls.m.values() if e["path"].startswith("data/raw/gfs_reference/") and "20261123/12" in e["path"].replace("gfs.2026", "2026") or "gfs.20261123/gfs.t12z" in e["path"]]
        cls.need = need; missing = [e["path"] for e in need if not (root / e["path"]).is_file()]
        if missing: raise unittest.SkipTest(f"{len(missing)} frozen sample file(s) not on this machine (laptop-only evidence), e.g. {missing[0]}")
        cls.root = root

    def setUp(self):
        self.base = tmp(self, "real_")
        for e in self.need:
            dst = self.base / e["path"]; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(self.root / e["path"], dst)
            self.assertEqual(hashlib.sha256(dst.read_bytes()).hexdigest(), e["sha256"], f"isolated copy of {e['id']} differs from the frozen sample")
        man = [json.loads(l) for l in (self.root / "data/raw/gfs_reference/manifest.jsonl").read_text().splitlines()]
        (self.base / "data/raw/gfs_reference/manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in man if r["key"].startswith("20261123/12/")))
        self.meta = self.base / "data/integrity"

    def test_records_reproduce_the_frozen_checksums_and_serve_consumers(self):
        for ds in ("barra_c2", "openmeteo_single", "mystic_raw", "gfs_reference"):
            r = H.register(self.base, ds, self.meta, log=lambda s: None); self.assertEqual(r["result"], "RECORDED", r)
            self.assertEqual(H.verify(self.base, ds, self.meta)["result"], "VERIFIED")
            root = H.DATASETS[ds]["root"]
            for line in H.sha256sum_lines(self.base, ds, self.meta):
                sha, rel = line.split("  ", 1); e = next((x for x in self.need if x["path"] == f"{root}/{rel}"), None)
                if e: self.assertEqual(sha, e["sha256"], f"{rel}: the new record equals the frozen TODO 35 checksum")
        self.assertTrue(G.verify_dataset(self.base / "data/raw/gfs_reference", expected=["20261123/12"])["passed"])
        import netCDF4, numpy as np
        data, info = H.read_verified(self.base, "barra_c2", "bright_area__pr__202402.nc", self.meta)
        with netCDF4.Dataset("m", memory=data) as a, netCDF4.Dataset(self.root / "data/barra2/bright_area__pr__202402.nc") as b:
            self.assertTrue(np.array_equal(np.ma.getdata(a["pr"][:]), np.ma.getdata(b["pr"][:]))); self.assertEqual(a["pr"].units, b["pr"].units)
            self.assertEqual(a["pr"].cell_methods, b["pr"].cell_methods, "the time meaning (hourly mean) is preserved")
        self.assertEqual(info["availability"].status, "unknown", "BARRA-C2: no retrieval record, availability unknown")
        g, gi = H.read_verified(self.base, "gfs_reference", "staging/gfs.20261123/12/gfs.t12z.pgrb2.0p25.f006.sub.grb2", self.meta)
        self.assertEqual(gi["availability"].status, "confirmed"); self.assertGreater(gi["availability"].time, dt.datetime(2026, 11, 23, 18, tzinfo=dt.UTC))
        p = tmp(self) / "f006.grb2"; p.write_bytes(g); self.assertEqual(len(G.read_messages(p)), 45)
        j, _ = H.read_verified(self.base, "openmeteo_single", "2026-06-11.json", self.meta); self.assertEqual(json.loads(j)["run"], "2026-06-11T00:00")

    def test_corruption_of_real_files_is_detected(self):
        for ds in ("barra_c2", "gfs_reference"): H.register(self.base, ds, self.meta, log=lambda s: None)
        p = self.base / "data/barra2/bright_area__tas__202402.nc"; p.write_bytes(p.read_bytes()[:-4096])                     # truncated
        q = self.base / "data/raw/gfs_reference/staging/gfs.20261123/12/gfs.t12z.pgrb2.0p25.f003.sub.grb2"; b = bytearray(q.read_bytes()); b[123456] ^= 0x40; q.write_bytes(bytes(b))
        self.assertEqual(H.verify(self.base, "barra_c2", self.meta)["result"], "FAILED"); self.assertEqual(H.verify(self.base, "gfs_reference", self.meta)["result"], "FAILED")
        self.assertIn("SHA256_MISMATCH", G.verify_dataset(self.base / "data/raw/gfs_reference", netcdf=False, expected=["20261123/12"])["finding_counts"])
        for ds, rel in (("barra_c2", "bright_area__tas__202402.nc"), ("gfs_reference", "staging/gfs.20261123/12/gfs.t12z.pgrb2.0p25.f003.sub.grb2")):
            with self.assertRaises(H.NotVerified): H.read_verified(self.base, ds, rel, self.meta)


if __name__ == "__main__":
    unittest.main()
