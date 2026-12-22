"""TODO 46 (historical integrity Stage 6): integrity records for the existing historical datasets (src/pgforecast/histrecords.py).

Every test builds a small synthetic copy of each dataset layout in a temporary folder (TMPDIR; the regression runner points it inside the repository): no real
dataset is read or written. Needs netCDF4 (project environment).
"""
import csv, datetime as dt, hashlib, io, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "tests"))
from pgforecast import histrecords as H, integrity as I, timeprov as T  # noqa: E402
import gfs_fixtures as F  # noqa: E402
import netCDF4  # noqa: E402


def nc(path, n=4, seed=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with netCDF4.Dataset(path, "w") as d:
        d.createDimension("time", n); v = d.createVariable("x", "f4", ("time",)); v[:] = [seed + i for i in range(n)]
    return path


def build(base):
    """A synthetic repository with every dataset layout. Returns base."""
    b = Path(base)
    e = b / "data/raw/era5"; nc(e / "era5_single_2008_01.nc"); nc(e / "era5_single_2008_03.nc", seed=3)
    with open(e / "manifest.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["file", "dataset", "month", "size_bytes", "time_steps", "verified", "downloaded_at", "download_seconds", "preliminary_expver5", "note"])
        for name, m in (("era5_single_2008_01.nc", "2008-01"), ("era5_single_2008_03.nc", "2008-03")):
            w.writerow([name, "reanalysis-era5-single-levels", m, (e / name).stat().st_size, 4, "yes", "2026-11-28T00:14:01Z", 89, "no", ""])
    (e / "jobs.json").write_text("{}"); (e / "fetch.log").write_text("log\n"); (e / ".lock").write_text("")
    r = b / "data/raw/era5_recent"; nc(r / "era5r_single_2026_11.nc", seed=9)
    (r / "manifest.csv").write_text("file,dataset,month,preliminary,size_bytes,time_steps,downloaded_at,verified,note\n"
                                    f"era5r_single_2026_11.nc,reanalysis-era5-single-levels,2026-11,yes,{(r / 'era5r_single_2026_11.nc').stat().st_size},4,2026-12-02T12:14:15Z,yes,partial month\n")
    for box in ("bright_area", "upwind_nw"):
        for var in ("tas", "pr"):
            for m in ("200801", "200802"):
                if (box, var, m) != ("upwind_nw", "pr", "200802"): nc(b / f"data/barra2/{box}__{var}__{m}.nc", seed=len(box + var + m))
    g = b / "data/raw/gfs_reference"; g.mkdir(parents=True); F.write_cycle(g, "20260101", "00"); F.write_netcdf(g, "20260101", "00")
    (g / "venv/lib").mkdir(parents=True); (g / "venv/lib/x.py").write_text("pass\n"); (g / "tools").mkdir(); (g / "tools/fetch.py").write_text("# as run\n")
    (g / "run_A.log").write_text("ok\n"); (g / "historical_days.txt").write_text("20260101\n")
    k = b / "data/raw/gfs_bulk"; (k / "netcdf/gfs.20260101").mkdir(parents=True)                              # the bulk collection (collect_gfs_bulk.py): NetCDF + per-cycle records, work folder not data
    (k / "netcdf/gfs.20260101/gfs.t00z.regional.nc").write_bytes((g / "netcdf/gfs.20260101/gfs.t00z.regional.nc").read_bytes())
    (k / "records/20260101_00").mkdir(parents=True); (k / "records/20260101_00/verify.json").write_text('{"cycle": "20260101/00", "failures": 0}\n')
    (k / "work/20260102_00").mkdir(parents=True); (k / "work/20260102_00/x.sub.grb2").write_text("in progress"); (k / "progress.log").write_text("ok\n"); (k / ".lock").write_text("")
    c = sqlite3.connect(b / "data/forecast.sqlite")
    c.execute("CREATE TABLE fc (source TEXT, lead_days INTEGER, point_key TEXT, model TEXT, time_utc TEXT, v REAL, PRIMARY KEY (source, lead_days, point_key, model, time_utc))")
    c.executemany("INSERT INTO fc VALUES (?,?,?,?,?,?)", [("hist", 0, "p", "gfs", f"2026-01-01T{h:02d}:00", h) for h in range(24)])
    c.execute("CREATE TABLE fetch_log (source TEXT, fetched_at_utc TEXT)"); c.execute("INSERT INTO fetch_log VALUES ('hist', '2026-11-26T08:00:00Z')"); c.commit(); c.close()
    s = b / "data/single_runs"; s.mkdir()
    for d in ("2026-06-11", "2026-06-13"): (s / f"{d}.json").write_text(json.dumps({"run": d + "T00:00", "models": ["gfs"], "missing": [], "hourly": {}}))
    w = b / "data/bom_dwo"; w.mkdir()
    for m in ("202510", "202511"): (w / f"IDCJDW3027.{m}.csv").write_text("preamble line\n,Date,Max\n,2025-10-01,20\n")
    os.utime(w / "IDCJDW3027.202511.csv", (dt.datetime(2025, 11, 20, tzinfo=dt.UTC).timestamp(),) * 2)       # written before the month ended
    os.utime(w / "IDCJDW3027.202510.csv", (dt.datetime(2025, 11, 20, tzinfo=dt.UTC).timestamp(),) * 2)
    h = b / "data/ffwx/historic"; h.mkdir(parents=True)
    row = 'id,time,Station,Windspeedmph,TimeMillis,TimeUTC\n1,"2023-12-01 11:00:07",1234,0,1701388807295,"2023-12-01 00:00:07"\n2,"2023-12-01 11:00:18",1234,1,1701388818546,"2023-12-01 00:00:18"\n'
    (h / "mystic_a.csv").write_text(row); (h / "mystic_b.csv").write_text(row)                             # duplicate export
    (h / "mystic_noheader.csv").write_text('"9","2021-02-04 12:25:10","15","1530367209974"\n')               # an export without a header row
    (b / "data/ffwx/mystic.csv").write_text("time_utc,wind\n")
    (b / "observations").mkdir(); (b / "observations/94884.csv").write_text("a,b\n"); (b / "observations/ffwx_1234.csv").write_text("a,b\n")
    (b / "data/source_tables.sqlite").write_bytes(b"derived")
    return b


def snapshot_tree(base):
    out = {}
    for d, _, fs in os.walk(base):
        if "/data/integrity" in d.replace(os.sep, "/") + "/": continue
        for f in fs:
            p = Path(d) / f; st = os.lstat(p); out[str(p.relative_to(base))] = (hashlib.sha256(p.read_bytes()).hexdigest(), st.st_size, st.st_mtime_ns, st.st_mode)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        t = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); t.mkdir(parents=True, exist_ok=True)
        self.base = Path(tempfile.mkdtemp(dir=t, prefix="hist_")); self.addCleanup(self._cleanup); build(self.base); self.meta = self.base / "data/integrity"

    def _cleanup(self):
        for d, ds, fs in os.walk(self.base):
            for x in ds + fs: os.chmod(Path(d) / x, 0o755, follow_symlinks=False) if not os.path.islink(Path(d) / x) else None
        shutil.rmtree(self.base, True)

    def reg(self, ds, **kw): return H.register(self.base, ds, self.meta, log=lambda s: None, **kw)
    def ver(self, ds, level=I.FULL): return H.verify(self.base, ds, self.meta, level)
    def reg_all(self):
        return {ds: self.reg(ds) for ds in H.DATASETS}


class Inventory(Base):
    def test_every_file_is_classified(self):
        got = {ds: {c for _, c, _ in H.inventory(self.base, ds, self.meta)} for ds in H.DATASETS}
        self.assertNotIn("unclassified", set().union(*got.values()))
        inv = dict((r, c) for r, c, _ in H.inventory(self.base, "gfs_reference"))
        self.assertEqual(inv["venv/"], H.EXCLUDED); self.assertNotIn("venv/lib/x.py", inv, "excluded folders are not walked")
        self.assertEqual(inv["manifest.jsonl"], H.RECORD); self.assertEqual(inv["tools/fetch.py"], H.RECORD)
        self.assertEqual(dict((r, c) for r, c, _ in H.inventory(self.base, "era5_original"))["manifest.csv"], H.STATE)
        self.assertIsNone(H.inventory(self.base / "nowhere", "barra_c2"))

    def test_unknown_files_and_links_are_unclassified(self):
        (self.base / "data/barra2/notes.txt").write_text("?"); os.symlink(self.base / "data/barra2/bright_area__tas__200801.nc", self.base / "data/barra2/link__tas__200801.nc")
        un = {r for r, c, _ in H.inventory(self.base, "barra_c2") if c == "unclassified"}
        self.assertEqual(un, {"notes.txt", "link__tas__200801.nc"})
        self.reg("barra_c2"); r = self.ver("barra_c2"); self.assertEqual(r["result"], "INCOMPLETE"); self.assertEqual(len(r["unclassified"]), 2)


class RegisterAndVerify(Base):
    def test_register_then_verify_every_dataset(self):
        before = snapshot_tree(self.base)
        res = self.reg_all()
        self.assertEqual({k: v["result"] for k, v in res.items()}, {k: "RECORDED" for k in H.DATASETS})
        want = {"era5_original": "VERIFIED", "era5_recent": "VERIFIED", "barra_c2": "VERIFIED", "gfs_reference": "VERIFIED", "gfs_bulk": "VERIFIED", "openmeteo_hist_prev": "SNAPSHOT_UNCHANGED",
                "openmeteo_single": "VERIFIED", "bom_dwo": "VERIFIED", "mystic_raw": "VERIFIED", "mystic_live": "NOT_BASELINED", "observations_live": "NOT_BASELINED",
                "derived_indexes": "NOT_BASELINED"}
        self.assertEqual({ds: self.ver(ds)["result"] for ds in H.DATASETS}, want)
        self.assertEqual({ds: self.ver(ds, I.ROUTINE)["result"] for ds in H.DATASETS}, {k: ("SIZE_ONLY" if v in ("VERIFIED", "SNAPSHOT_UNCHANGED") else v) for k, v in want.items()})
        self.assertEqual(snapshot_tree(self.base), before, "no data file created, changed or touched")
        self.assertEqual(self.ver("gfs_reference")["recorded"], 8 + 8 + 1 + 4)       # 8 subsets, 8 indexes, 1 NetCDF; manifest, tool, log, days list

    def test_checksums_reproduce_with_an_independent_tool(self):
        self.reg("barra_c2"); self.reg("gfs_reference")
        for ds in ("barra_c2", "gfs_reference"):
            lines = H.sha256sum_lines(self.base, ds, self.meta); root = self.base / H.DATASETS[ds]["root"]
            for line in lines:
                sha, rel = line.split("  ", 1); self.assertEqual(hashlib.sha256((root / rel).read_bytes()).hexdigest(), sha)
            if shutil.which("sha256sum"):
                r = subprocess.run(["sha256sum", "--quiet", "-c", "-"], input="\n".join(lines) + "\n", text=True, cwd=root, capture_output=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        gm = {json.loads(l)["path"]: json.loads(l)["sha256"] for l in (self.base / "data/raw/gfs_reference/manifest.jsonl").read_text().splitlines()}
        recs = dict(reversed(l.split("  ", 1)) for l in H.sha256sum_lines(self.base, "gfs_reference", self.meta))
        for p, s in gm.items(): self.assertEqual(recs[p], s, "GFS records equal the collector's retrieval checksums")

    def test_rerun_is_incremental_and_creates_no_duplicates(self):
        first = self.reg("barra_c2"); gen1 = I.Dataset(self.base / "data/barra2", self.meta / "barra_c2").current()[0]
        docs1 = H.provenance_docs(self.meta, "barra_c2")
        calls = []
        real = I.sha256_file
        with mock.patch.object(I, "sha256_file", lambda p, *a, **k: (calls.append(str(p)), real(p, *a, **k))[1]):
            again = self.reg("barra_c2")
        self.assertEqual((again["result"], again["bytes_hashed"], again["newly_recorded_files"]), ("RECORDED", 0, 0))
        self.assertEqual([c for c in calls if "/data/barra2/" in c], [], "recorded files are not hashed again by register")
        self.assertEqual(I.Dataset(self.base / "data/barra2", self.meta / "barra_c2").current()[0], gen1)
        self.assertEqual(H.provenance_docs(self.meta, "barra_c2"), docs1, "unchanged dataset: the same document, nothing published")
        self.assertEqual(first["provenance"], again["provenance"])

    def test_new_file_gets_recorded_and_a_new_document_supersedes_the_old(self):
        self.reg("barra_c2"); (old, _), = H.provenance_docs(self.meta, "barra_c2")
        nc(self.base / "data/barra2/upwind_nw__pr__200802.nc", seed=77)
        self.assertEqual(self.ver("barra_c2")["result"], "INCOMPLETE")
        r = self.reg("barra_c2"); self.assertEqual((r["result"], r["newly_recorded_files"]), ("RECORDED", 1))
        docs = H.provenance_docs(self.meta, "barra_c2"); self.assertEqual([d[0] for d in docs][0], old); self.assertEqual(docs[1][1]["supersedes"], old)
        self.assertEqual(docs[1][1]["coverage"]["missing_count"], 0); self.assertEqual(docs[0][1]["coverage"]["missing"], ["upwind_nw/pr/2008-02"])
        self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")


class Detection(Base):
    def setUp(self):
        super().setUp(); self.reg_all()

    def test_corrupt_missing_and_replaced_files_never_pass(self):
        p = self.base / "data/barra2/bright_area__tas__200801.nc"; orig = p.read_bytes(); st = p.stat()
        b = bytearray(orig); b[-3] ^= 1; p.write_bytes(bytes(b)); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        r = self.ver("barra_c2"); self.assertEqual(r["result"], "FAILED"); self.assertIn("checksum_mismatch", r["problems"][0])
        self.assertEqual(self.ver("barra_c2", I.ROUTINE)["result"], "SIZE_ONLY", "routine level: size only, labelled; never VERIFIED")
        p.write_bytes(orig[:-1]); self.assertIn("size_mismatch", self.ver("barra_c2", I.ROUTINE)["problems"][0])
        p.unlink(); r = self.ver("barra_c2"); self.assertEqual(r["result"], "FAILED"); self.assertIn("missing", r["problems"][0])
        p.write_bytes(orig); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")

    def test_records_cannot_be_rebaselined_by_a_rerun(self):
        p = self.base / "data/single_runs/2026-06-11.json"; p.write_text(p.read_text().replace("gfs", "icon"))
        before = H.sha256sum_lines(self.base, "openmeteo_single", self.meta)
        self.assertEqual(self.reg("openmeteo_single")["bytes_hashed"], 0, "register does not re-hash recorded files (verification does)")
        self.assertEqual(H.sha256sum_lines(self.base, "openmeteo_single", self.meta), before, "the record is unchanged")
        self.assertEqual(self.ver("openmeteo_single")["result"], "FAILED")
        d = I.Dataset(self.base / "data/single_runs", self.meta / "openmeteo_single")
        with self.assertRaisesRegex(I.IntegrityError, "no longer matches"): d.register_existing(["2026-06-11.json"])

    def test_collector_record_cross_check(self):
        man = self.base / "data/raw/gfs_reference/manifest.jsonl"; lines = man.read_text().splitlines()
        r = json.loads(lines[2]); r["sha256"] = "0" * 64; man.write_text("\n".join(lines[:2] + [json.dumps(r)] + lines[3:]) + "\n")
        v = self.ver("gfs_reference"); self.assertEqual(v["result"], "FAILED")
        self.assertTrue(any("disagrees with the collector record" in x for x in v["problems"]))
        self.assertTrue(any("manifest.jsonl: checksum_mismatch" in x for x in v["problems"]), "the collector manifest is itself recorded")

    def test_snapshot_change_is_reported_not_verified(self):
        c = sqlite3.connect(self.base / "data/forecast.sqlite"); c.execute("INSERT INTO fc VALUES ('prev', 1, 'p', 'gfs', '2026-01-02T00:00', 1)"); c.commit(); c.close()
        self.assertEqual(self.ver("openmeteo_hist_prev")["result"], "SNAPSHOT_CHANGED")

    def test_damaged_records_are_failures(self):
        d = self.meta / "provenance/barra_c2"; doc = next(d.iterdir()); os.chmod(doc, 0o644); doc.write_text(doc.read_text().replace("barra_c2", "barra_c3", 1))
        r = self.ver("barra_c2"); self.assertEqual(r["result"], "FAILED"); self.assertIn("does not match its integrity record", r["problems"][0])
        m = sorted((self.meta / "era5_original").glob("manifest.*.json"))[-1]; os.chmod(m, 0o644); m.write_bytes(m.read_bytes().replace(b"2008", b"2009", 1))
        r = self.ver("era5_original"); self.assertEqual(r["result"], "FAILED"); self.assertIn("IntegrityError", r["problems"][0])
        self.assertEqual(self.reg("era5_original")["result"], "FAILED")


class Refusal(Base):
    def test_files_failing_their_checks_are_refused_not_recorded(self):
        g = self.base / "data/raw/gfs_reference"; p = next(g.glob("staging/*/*/*.f002.sub.grb2")); b = bytearray(p.read_bytes()); b[-5] ^= 1; p.write_bytes(bytes(b))
        (self.base / "data/barra2/bright_area__tas__200803.nc").write_bytes(b"not netcdf")
        e = self.base / "data/raw/era5/era5_single_2008_03.nc"; e.write_bytes(e.read_bytes() + b"x")
        for ds, rel, why in [("gfs_reference", str(p.relative_to(g)), "SHA-256 differs"), ("barra_c2", "bright_area__tas__200803.nc", "format check failed"),
                             ("era5_original", "era5_single_2008_03.nc", "differs from the collector")]:
            with self.subTest(ds):
                r = self.reg(ds); self.assertEqual(r["result"], "INCOMPLETE"); self.assertIn(why, r["refused"][rel])
                self.assertNotIn(rel, {l.split("  ", 1)[1] for l in H.sha256sum_lines(self.base, ds, self.meta)}, "a refused file is never recorded")
                v = self.ver(ds); self.assertEqual(v["result"], "INCOMPLETE"); self.assertIn(rel, v["refused"])
                doc = H.latest_doc(self.meta, ds)[1]; self.assertEqual({x["path"]: x["status"] for x in doc["files"]}[rel], "refused")


class Interruption(Base):
    def test_interrupted_between_batches_resumes_without_duplicates(self):
        r = self.reg("barra_c2", batch_files=2, stop_after_batches=1)
        self.assertEqual((r["result"], r["recorded"], r["provenance"]), ("INCOMPLETE", 2, None), "no provenance document while files are pending")
        v = self.ver("barra_c2"); self.assertEqual(v["result"], "INCOMPLETE"); self.assertEqual(v["pending_count"], 5)
        r = self.reg("barra_c2", batch_files=2); self.assertEqual((r["result"], r["recorded"], r["newly_recorded_files"]), ("RECORDED", 7, 5))
        self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")
        self.assertEqual(I.Dataset(self.base / "data/barra2", self.meta / "barra_c2").current()[0], 4, "4 batches, one generation each")

    def test_process_killed_while_hashing_leaves_no_record(self):
        code = ("import sys, os; sys.path[:0] = [sys.argv[3]]\n"
                "from pgforecast import histrecords as H, integrity as I\n"
                "n = [0]; real = I.sha256_file\n"
                "def die(p, *a, **k):\n"
                "    n[0] += 1\n"
                "    if n[0] == 3: os._exit(9)\n"
                "    return real(p, *a, **k)\n"
                "I.sha256_file = die\n"
                "H.register(sys.argv[1], 'barra_c2', sys.argv[2], log=lambda s: None)\n")
        r = subprocess.run([sys.executable, "-c", code, str(self.base), str(self.meta), str(ROOT / "src")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 9, r.stderr)
        self.assertEqual(H.sha256sum_lines(self.base, "barra_c2", self.meta), [], "killed mid-batch: nothing recorded")
        self.assertEqual(self.ver("barra_c2")["result"], "INCOMPLETE")
        self.assertEqual(self.reg("barra_c2")["result"], "RECORDED"); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED")

    def test_interrupted_document_publication_is_recovered(self):
        real = I.Dataset.publish
        def crash(self_, rel, write, fault=None):
            def f(point):
                if point == "after_link": raise KeyboardInterrupt("simulated power loss")
            return real(self_, rel, write, fault=f)
        with mock.patch.object(I.Dataset, "publish", crash), self.assertRaises(KeyboardInterrupt): self.reg("bom_dwo")
        v = self.ver("bom_dwo"); self.assertEqual(v["result"], "INCOMPLETE", v)              # records exist, the document is not recorded yet: not verified
        r = self.reg("bom_dwo"); self.assertEqual(r["result"], "RECORDED")
        rd = I.Dataset(os.path.realpath(self.meta / "provenance"), os.path.realpath(self.meta / "provenance") + "/.integrity")
        self.assertTrue(rd.verify()["checksum_verified"]); self.assertEqual(len(H.provenance_docs(self.meta, "bom_dwo")), 1)
        self.assertEqual(self.ver("bom_dwo")["result"], "VERIFIED")


class Provenance(Base):
    def test_document_content(self):
        self.reg_all()
        doc = H.latest_doc(self.meta, "era5_recent")[1]
        self.assertEqual(doc["coverage"]["preliminary_files"], ["era5r_single_2026_11.nc"]); self.assertEqual(doc["coverage"]["partial_months"], ["era5r_single_2026_11.nc"])
        self.assertIn("era5_recent", doc["provenance"]); self.assertTrue(doc["known_gaps"])
        e = {x["path"]: x for x in doc["files"]}["era5r_single_2026_11.nc"]
        self.assertEqual(e["collector_record"]["evidence"], "reported by the collector (not re-derived)")
        self.assertEqual(H.latest_doc(self.meta, "era5_original")[1]["coverage"]["single"]["missing_inside_span"], ["2008-02"])
        self.assertEqual(H.latest_doc(self.meta, "barra_c2")[1]["coverage"]["missing"], ["upwind_nw/pr/2008-02"])
        self.assertEqual(H.latest_doc(self.meta, "openmeteo_single")[1]["coverage"]["missing_dates"], ["2026-06-12"])
        dwo = H.latest_doc(self.meta, "bom_dwo")[1]["coverage"]["likely_partial_months"]
        self.assertEqual(dwo["files"], ["IDCJDW3027.202511.csv"]); self.assertTrue(dwo["evidence"].startswith("INFERRED"))
        my = H.latest_doc(self.meta, "mystic_raw")[1]; self.assertEqual(list(my["duplicates"].values()), [["mystic_a.csv", "mystic_b.csv"]])
        self.assertEqual(my["coverage"]["mystic_a.csv"]["last_row_utc"], "2023-12-01T00:00:18.546Z")
        self.assertIsNone(my["coverage"]["mystic_noheader.csv"]["first_row_utc"])
        g = H.latest_doc(self.meta, "gfs_reference")[1]; self.assertEqual((g["coverage"]["cycles"], g["coverage"]["cycles_with_all_8_steps"]), (1, 1))
        sq = H.latest_doc(self.meta, "openmeteo_hist_prev")[1]; self.assertEqual(sq["coverage"]["fc"][0]["rows"], 24)
        self.assertIn("snapshot_sha256", sq["files"][0])
        live = H.latest_doc(self.meta, "observations_live")[1]; self.assertEqual({x["status"] for x in live["files"]}, {"not_recorded"})
        for ds in H.DATASETS:
            d = H.latest_doc(self.meta, ds)[1]; self.assertEqual(d["schema"], H.SCHEMA); self.assertNotIn("retrieved_at", json.dumps(d))


class CommandLine(Base):
    def cli(self, *args):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hir_cli", ROOT / "scripts/historical_integrity_records.py"); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()): rc = mod.main(["--base", str(self.base), *args])
        return rc, out.getvalue()

    def test_exit_codes(self):
        self.assertEqual(self.cli("inventory")[0], 0); self.assertEqual(self.cli("verify", "--dataset", "barra_c2")[0], 1)
        self.assertEqual(self.cli("register", "--json")[0], 0); self.assertEqual(self.cli("verify")[0], 0)
        rc, out = self.cli("sha256sum", "--dataset", "bom_dwo"); self.assertEqual((rc, len(out.splitlines())), (0, 2))
        self.assertEqual(self.cli("sha256sum")[0], 2); self.assertEqual(self.cli("frobnicate")[0], 2)
        (self.base / "data/bom_dwo/IDCJDW3027.202510.csv").write_text("changed\n"); self.assertEqual(self.cli("verify", "--dataset", "bom_dwo")[0], 1)



GFS_F003 = "staging/gfs.20260101/00/gfs.t00z.pgrb2.0p25.f003.sub.grb2"


def writable(p): os.chmod(p, 0o644); return p


class CollectorMetadataLeakage(Base):
    """Review round 1 finding B: retrieval must not trust collector metadata (retrieval / download times) that changed after registration."""

    def read(self, ds, rel): return H.read_verified(self.base, ds, rel, self.meta)

    def test_altered_gfs_retrieval_time_is_refused_not_served(self):
        self.assertEqual(self.reg("gfs_reference")["result"], "RECORDED")
        _, info = self.read("gfs_reference", GFS_F003); av = info["availability"]
        self.assertEqual((av.status, av.time), ("confirmed", dt.datetime(2026, 12, 9, tzinfo=dt.UTC)))
        self.assertTrue(info["provenance_document"].startswith("gfs_reference/provenance-"))
        cutoff = dt.datetime(2025, 6, 1, tzinfo=dt.UTC)
        self.assertEqual(T.classify(av, cutoff)[0], T.UNKNOWN if av.time is None else (T.PASS if av.time <= cutoff else T.BLOCK))
        mp = writable(self.base / "data/raw/gfs_reference/manifest.jsonl"); good = mp.read_text()
        mp.write_text(good.replace("2026-12-09T00:00:00+00:00", "2020-01-01T00:00:00+00:00"))      # weather files unchanged
        self.assertEqual(self.ver("gfs_reference")["result"], "FAILED")
        with self.assertRaises(H.NotVerified) as cm: self.read("gfs_reference", GFS_F003)
        self.assertIn("collector manifest does not match its integrity record", str(cm.exception))
        with self.assertRaises(H.NotVerified): self.read("gfs_reference", GFS_F003 + ".idx")
        # files without a collector record do not depend on the manifest and stay available (finding C: unrelated files are not blocked unnecessarily)
        nb, ninfo = self.read("gfs_reference", "netcdf/gfs.20260101/gfs.t00z.regional.nc"); self.assertEqual(ninfo["availability"].status, "unknown")
        mp.write_text(good); self.assertEqual(self.read("gfs_reference", GFS_F003)[1]["availability"].time, dt.datetime(2026, 12, 9, tzinfo=dt.UTC), "restored: served again")

    def test_altered_timestamp_cannot_leak_future_information(self):
        """A cycle retrieved 2026-12-09 must never look available at a 2025 cut-off, whatever the collector file now says."""
        self.reg("gfs_reference"); mp = writable(self.base / "data/raw/gfs_reference/manifest.jsonl"); good = mp.read_text()
        cutoff = dt.datetime(2026, 1, 2, tzinfo=dt.UTC)
        for fake in ("2020-01-01T00:00:00+00:00", "2026-01-01T03:00:00+00:00"):
            mp.write_text(good.replace("2026-12-09T00:00:00+00:00", fake))
            try: _, info = self.read("gfs_reference", GFS_F003)
            except H.NotVerified: continue
            self.assertNotEqual(T.classify(info["availability"], cutoff)[0], T.PASS, f"{fake}: future information would pass the gate")
        mp.write_text(good)
        _, info = self.read("gfs_reference", GFS_F003); self.assertEqual(T.classify(info["availability"], cutoff)[0], T.BLOCK)

    def test_consistently_altered_manifest_still_disagrees_with_the_provenance_copy(self):
        """Even if the manifest's integrity record could not see the change, the protected provenance copy can: simulated by bypassing the manifest check."""
        self.reg("gfs_reference"); mp = writable(self.base / "data/raw/gfs_reference/manifest.jsonl")
        altered = mp.read_text().replace("2026-12-09T00:00:00+00:00", "2020-01-01T00:00:00+00:00")
        with mock.patch.object(H, "_verified_collector_records", lambda base, ds_id, ds, recs: H.collector_records(base, ds_id, gfs_manifest_text=altered)):
            with self.assertRaises(H.NotVerified) as cm: self.read("gfs_reference", GFS_F003)
        self.assertIn("differs from its copy in the provenance document", str(cm.exception))

    def test_era5_altered_download_time_and_removed_row(self):
        self.assertEqual(self.reg("era5_original")["result"], "RECORDED")
        _, info = self.read("era5_original", "era5_single_2008_01.nc"); av = info["availability"]
        self.assertEqual((av.status, av.time), ("estimated", dt.datetime(2026, 11, 28, 0, 14, 1, tzinfo=dt.UTC)))
        ep = self.base / "data/raw/era5/manifest.csv"; good = ep.read_text()
        ep.write_text(good.replace("2026-11-28T00:14:01Z", "2020-01-01T00:00:00Z"))                    # collector state, not recorded: only the provenance copy is protected
        r = self.ver("era5_original"); self.assertEqual(r["result"], "FAILED"); self.assertTrue(any("differs from its copy in the provenance document" in p for p in r["problems"]))
        for rel in ("era5_single_2008_01.nc", "era5_single_2008_03.nc"):
            with self.assertRaises(H.NotVerified) as cm: self.read("era5_original", rel)
            self.assertIn("not trusted", str(cm.exception))
        ep.write_text("\n".join(l for l in good.splitlines() if "2008_03" not in l) + "\n")             # a row removed
        with self.assertRaises(H.NotVerified): self.read("era5_original", "era5_single_2008_03.nc")
        self.assertEqual(self.read("era5_original", "era5_single_2008_01.nc")[1]["availability"].time, dt.datetime(2026, 11, 28, 0, 14, 1, tzinfo=dt.UTC))
        ep.write_text(good); self.assertEqual(self.ver("era5_original")["result"], "VERIFIED")


class ProvenanceRequiredForRetrieval(Base):
    """Review round 1 finding C: a file is served only with a complete, matching entry in the dataset's latest, intact provenance document."""

    def read(self, ds, rel): return H.read_verified(self.base, ds, rel, self.meta)
    OLD, NEW = "IDCJDW3027.202510.csv", "IDCJDW3027.202512.csv"

    def add_new_file(self):
        p = self.base / "data/bom_dwo" / self.NEW; p.write_text("preamble line\n,Date,Max\n,2025-12-01,25\n"); return p

    def republish(self, change):
        """Publish a superseding document for bom_dwo whose body is changed by change(body) (simulates a later document that does not support a file)."""
        last, body = H.latest_doc(self.meta, "bom_dwo"); body = json.loads(json.dumps(body)); change(body); body["supersedes"] = last
        data = H._canon(body) + b"\n"; rel = f"bom_dwo/provenance-{hashlib.sha256(data).hexdigest()[:16]}.json"
        H._records_ds(self.meta).publish(rel, lambda w: w.write(data)); return rel

    def test_absent_provenance(self):
        ds = H._ds(self.base, self.meta, "bom_dwo"); ds.register_existing([self.OLD], note="integrity record only")
        self.assertEqual(self.ver("bom_dwo")["result"], "INCOMPLETE")
        with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", self.OLD)
        self.assertIn("no provenance document", str(cm.exception))
        self.reg("barra_c2"); self.reg("bom_dwo")                                    # registration completes and publishes the document
        self.assertEqual(self.ver("bom_dwo")["result"], "VERIFIED"); self.read("bom_dwo", self.OLD)

    def test_interrupted_between_integrity_registration_and_provenance_publication(self):
        self.reg("bom_dwo"); self.add_new_file()
        with mock.patch.object(H, "publish_provenance", side_effect=KeyboardInterrupt("killed after registration")):
            with self.assertRaises(KeyboardInterrupt): self.reg("bom_dwo")
        self.assertIn(self.NEW, H._ds(self.base, self.meta, "bom_dwo").current()[1], "the integrity record exists")
        r = self.ver("bom_dwo"); self.assertEqual(r["result"], "INCOMPLETE"); self.assertEqual(r["without_provenance_entry"], [self.NEW])
        with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", self.NEW)
        self.assertIn("not in the latest provenance document", str(cm.exception))
        self.assertEqual(self.read("bom_dwo", self.OLD)[0][:8], b"preamble", "files the document does support are not blocked")
        self.assertEqual(self.reg("bom_dwo")["result"], "RECORDED"); self.assertEqual(self.ver("bom_dwo")["result"], "VERIFIED"); self.read("bom_dwo", self.NEW)

    def test_interrupted_provenance_publication_blocks_only_that_dataset(self):
        self.reg("bom_dwo"); self.reg("barra_c2"); self.add_new_file(); real = I.Dataset.publish
        def crash(self_, rel, write, fault=None):
            return real(self_, rel, write, fault=lambda pt: (_ for _ in ()).throw(KeyboardInterrupt("killed")) if pt == "after_link" else None)
        with mock.patch.object(I.Dataset, "publish", crash), self.assertRaises(KeyboardInterrupt): self.reg("bom_dwo")
        self.assertEqual(self.ver("bom_dwo")["result"], "INCOMPLETE")
        for rel in (self.NEW, self.OLD):
            with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", rel)
            self.assertIn("unresolved provenance publication", str(cm.exception))
        self.read("barra_c2", "bright_area__tas__200801.nc"); self.assertEqual(self.ver("barra_c2")["result"], "VERIFIED", "an unrelated dataset is not blocked")
        self.assertEqual(self.reg("bom_dwo")["result"], "RECORDED", "recovery completes the interrupted publication")
        self.assertEqual(self.ver("bom_dwo")["result"], "VERIFIED"); self.read("bom_dwo", self.NEW)

    def test_unreadable_provenance_intent_blocks_every_dataset(self):
        self.reg("bom_dwo"); self.reg("barra_c2")
        bad = self.meta / "provenance/.integrity/intents/deadbeef.json"; bad.parent.mkdir(parents=True, exist_ok=True); bad.write_text("{not an intent")
        for ds, rel in (("bom_dwo", self.OLD), ("barra_c2", "bright_area__tas__200801.nc")):
            with self.assertRaises(H.NotVerified) as cm: self.read(ds, rel)
            self.assertIn("cannot be attributed", str(cm.exception)); self.assertEqual(self.ver(ds)["result"], "INCOMPLETE")
        bad.unlink(); self.read("bom_dwo", self.OLD)

    def test_damaged_provenance_document(self):
        self.reg("bom_dwo"); last, _ = H.latest_doc(self.meta, "bom_dwo"); p = writable(self.meta / "provenance" / last)
        p.write_bytes(p.read_bytes().replace(b'"bom_dwo"', b'"bom_dwX"', 1))
        with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", self.OLD)
        self.assertIn("does not match its integrity record", str(cm.exception)); self.assertEqual(self.ver("bom_dwo")["result"], "FAILED")

    def test_superseded_and_mismatched_entries(self):
        self.reg("bom_dwo"); first, _ = H.latest_doc(self.meta, "bom_dwo")
        def drop(body): body["files"] = [e for e in body["files"] if e["path"] != self.OLD]
        second = self.republish(drop)                                                        # the newest document no longer lists OLD
        with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", self.OLD)
        self.assertIn(f"not in the latest provenance document (provenance publication incomplete: run register) ({second})", str(cm.exception))
        self.assertEqual(self.read("bom_dwo", "IDCJDW3027.202511.csv")[1]["provenance_document"], second, "served on the newest document, not the superseded one")
        self.assertEqual(self.ver("bom_dwo")["result"], "INCOMPLETE")
        def mismatch(body):
            body["files"].append(dict(next(e for e in H.provenance_docs(self.meta, "bom_dwo")[0][1]["files"] if e["path"] == self.OLD), sha256="0" * 64))
        self.republish(mismatch)
        with self.assertRaises(H.NotVerified) as cm: self.read("bom_dwo", self.OLD)
        self.assertIn("checksum or size differs from the integrity record", str(cm.exception)); self.assertEqual(self.ver("bom_dwo")["result"], "FAILED")
        def status(body):
            for e in body["files"]:
                if e["path"] == self.OLD: e.update(sha256=H._ds(self.base, self.meta, "bom_dwo").current()[1][self.OLD]["sha256"], status="refused", refused="x")
        self.republish(status)
        with self.assertRaises(H.NotVerified): self.read("bom_dwo", self.OLD)


class EstablishedCollectorProvenance(Base):
    """Review round 2 finding G: routine, incremental or recovering registration never replaces the established collector provenance of a recorded file
    (e.g. an ERA5 downloaded_at or a GFS retrieved_utc) with a changed live collector record; legitimate new files are still registered."""

    OLD, OLD2, NEW = "era5_single_2008_01.nc", "era5_single_2008_03.nc", "era5_single_2008_05.nc"
    T_OLD, T_NEW = dt.datetime(2026, 11, 28, 0, 14, 1, tzinfo=dt.UTC), dt.datetime(2026, 11, 29, 6, 0, tzinfo=dt.UTC)
    CUTOFF = dt.datetime(2026, 1, 2, tzinfo=dt.UTC)

    def setUp(self):
        super().setUp(); self.ep = self.base / "data/raw/era5/manifest.csv"

    def read(self, rel, ds="era5_original"): return H.read_verified(self.base, ds, rel, self.meta)
    def when(self, rel): return self.read(rel)[1]["availability"].time
    def docs(self, ds="era5_original"): return H.provenance_docs(self.meta, ds)

    def add_new_file(self):
        e = self.base / "data/raw/era5"; nc(e / self.NEW, seed=5)
        with open(self.ep, "a", newline="") as f:
            csv.writer(f).writerow([self.NEW, "reanalysis-era5-single-levels", "2008-05", (e / self.NEW).stat().st_size, 4, "yes", "2026-11-29T06:00:00Z", 90, "no", ""])

    def alter(self, name, fake="2020-01-01T00:00:00Z"):
        """Change only the downloaded_at of one manifest row (the weather files are unchanged)."""
        lines = self.ep.read_text().splitlines(keepends=True)
        self.ep.write_text("".join(re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", fake, l) if l.startswith(name + ",") else l for l in lines))

    def refused(self, rel, ds="era5_original"):
        with self.assertRaises(H.NotVerified) as cm: self.read(rel, ds)
        return str(cm.exception)

    def test_unchanged_metadata_and_idempotent_registration(self):
        for ds in ("era5_original", "gfs_reference"):
            self.assertEqual(self.reg(ds)["result"], "RECORDED"); n = len(self.docs(ds))
            for _ in range(2):
                r = self.reg(ds); self.assertEqual((r["result"], r["newly_recorded_files"], r["bytes_hashed"], r.get("collector_conflicts")), ("RECORDED", 0, 0, None))
                self.assertEqual(len(self.docs(ds)), n, "nothing changed: no new provenance document")
            self.assertEqual(self.ver(ds)["result"], "VERIFIED")
        self.assertEqual(self.when(self.OLD), self.T_OLD)
        self.assertEqual(self.read(GFS_F003, "gfs_reference")[1]["availability"].time, dt.datetime(2026, 12, 9, tzinfo=dt.UTC))

    def test_altered_metadata_then_repeated_registration(self):
        self.reg("era5_original"); first = self.docs()[-1][0]; self.alter(self.OLD)
        self.assertEqual(self.ver("era5_original")["result"], "FAILED"); self.refused(self.OLD)
        for i in range(2):                                                    # ordinary re-registration, twice
            r = self.reg("era5_original")
            self.assertEqual((r["result"], r["newly_recorded_files"], r["bytes_hashed"]), ("FAILED", 0, 0)); self.assertEqual(list(r["collector_conflicts"]), [self.OLD])
            self.assertIn("explicitly authorised", r["detail"])
            self.assertEqual(len(self.docs()), 2, "one document records the conflict; repeating changes nothing")
            v = self.ver("era5_original"); self.assertEqual(v["result"], "FAILED")
            self.assertIn("not trusted", self.refused(self.OLD)); self.assertEqual(self.when(self.OLD2), self.T_OLD, "an unaffected file is still served")
        last, body = self.docs()[-1]; self.assertEqual(body["supersedes"], first); e = {x["path"]: x for x in body["files"]}[self.OLD]
        self.assertEqual(e["collector_record"]["downloaded_at"], "2026-11-28T00:14:01Z", "the established copy is kept")
        self.assertEqual(e["collector_record_conflict"]["live_collector_record"]["downloaded_at"], "2020-01-01T00:00:00Z", "the live value is kept as evidence")
        self.assertEqual(list(body["collector_conflicts"]), [self.OLD])
        self.alter(self.OLD, "2026-11-28T00:14:01Z")                         # the collector file restored by a person
        v = self.ver("era5_original"); self.assertEqual(v["result"], "VERIFIED"); self.assertTrue(any("no longer applies" in n for n in v["notes"]))
        r = self.reg("era5_original"); self.assertEqual((r["result"], r.get("collector_conflicts")), ("RECORDED", None))
        self.assertNotIn("collector_conflicts", self.docs()[-1][1]); self.assertEqual(self.when(self.OLD), self.T_OLD)

    def test_altered_timestamp_never_passes_a_cutoff_after_reregistration(self):
        self.reg("era5_original")
        for fake in ("2020-01-01T00:00:00Z", "2026-01-01T00:00:00Z"):
            self.alter(self.OLD, fake); self.reg("era5_original")
            try: _, info = self.read(self.OLD)
            except H.NotVerified: continue
            self.assertEqual(info["availability"].time, self.T_OLD, f"{fake}: an altered time is never returned")
            self.assertNotEqual(T.classify(info["availability"], self.CUTOFF)[0], T.PASS, f"{fake}: future information would pass the gate")
        self.alter(self.OLD, "2026-11-28T00:14:01Z"); self.reg("era5_original")
        av = self.read(self.OLD)[1]["availability"]                         # ERA5 downloaded_at is an estimate (timeprov): never PASS, here "can't tell"
        self.assertEqual(av.time, self.T_OLD); self.assertNotEqual(T.classify(av, self.CUTOFF)[0], T.PASS)

    def test_altered_metadata_then_incremental_registration_of_a_new_file(self):
        self.reg("era5_original"); self.alter(self.OLD); self.add_new_file()
        r = self.reg("era5_original")
        self.assertEqual((r["result"], r["newly_recorded_files"]), ("FAILED", 1)); self.assertEqual(list(r["collector_conflicts"]), [self.OLD])
        self.assertEqual(self.when(self.NEW), self.T_NEW, "the legitimate new file is registered and served")
        self.refused(self.OLD); self.assertEqual(self.when(self.OLD2), self.T_OLD)
        self.assertEqual(self.ver("era5_original")["result"], "FAILED")

    def test_legitimate_new_file_registration(self):
        self.reg("era5_original"); self.add_new_file()
        r = self.reg("era5_original"); self.assertEqual((r["result"], r["newly_recorded_files"], r.get("collector_conflicts")), ("RECORDED", 1, None))
        self.assertEqual(len(self.docs()), 2); self.assertEqual(self.ver("era5_original")["result"], "VERIFIED")
        self.assertEqual((self.when(self.OLD), self.when(self.NEW)), (self.T_OLD, self.T_NEW))
        rec = H._ds(self.base, self.meta, "era5_original").current()[1][self.NEW]
        self.assertRegex(rec["note"], H.DIGEST_RE, "the batch's integrity record keeps the digest of the collector records it was checked against")

    def test_interrupted_between_registration_and_publication_then_altered_metadata(self):
        self.reg("era5_original"); self.add_new_file()
        with mock.patch.object(H, "publish_provenance", side_effect=KeyboardInterrupt("killed after registration")):
            with self.assertRaises(KeyboardInterrupt): self.reg("era5_original")
        self.alter(self.NEW)                                                  # changed before any document established it
        r = self.reg("era5_original"); self.assertEqual(r["result"], "FAILED"); self.assertEqual(list(r["collector_conflicts"]), [self.NEW])
        self.assertIn("cannot be confirmed", r["collector_conflicts"][self.NEW])
        self.assertNotIn("collector_record", {x["path"]: x for x in self.docs()[-1][1]["files"]}[self.NEW], "an unconfirmed live record is not adopted")
        self.refused(self.NEW); self.assertEqual(self.when(self.OLD), self.T_OLD); self.assertEqual(self.ver("era5_original")["result"], "FAILED")
        self.alter(self.NEW, "2026-11-29T06:00:00Z")                         # restored: equals the digest kept at registration
        self.assertEqual(self.reg("era5_original")["result"], "RECORDED"); self.assertEqual(self.when(self.NEW), self.T_NEW)
        self.assertEqual(self.ver("era5_original")["result"], "VERIFIED")

    def test_interrupted_provenance_publication_then_recovery(self):
        self.reg("era5_original"); self.add_new_file(); real = I.Dataset.publish
        def crash(self_, rel, write, fault=None):
            return real(self_, rel, write, fault=lambda pt: (_ for _ in ()).throw(KeyboardInterrupt("killed")) if pt == "after_link" else None)
        with mock.patch.object(I.Dataset, "publish", crash), self.assertRaises(KeyboardInterrupt): self.reg("era5_original")
        self.assertIn("unresolved provenance publication", self.refused(self.OLD))
        self.alter(self.OLD)                                                  # altered while the publication is interrupted
        r = self.reg("era5_original"); self.assertEqual(r["result"], "FAILED"); self.assertEqual(list(r["collector_conflicts"]), [self.OLD])
        names = [d[0] for d in self.docs()]; self.assertEqual(len(names), 3, "the interrupted document is completed, then the conflict is recorded")
        self.assertEqual({x["path"]: x for x in self.docs()[1][1]["files"]}[self.NEW]["collector_record"]["downloaded_at"], "2026-11-29T06:00:00Z")
        self.assertEqual(self.when(self.NEW), self.T_NEW); self.refused(self.OLD); self.assertEqual(self.ver("era5_original")["result"], "FAILED")

    def test_gfs_altered_manifest_then_registration(self):
        self.reg("gfs_reference"); mp = writable(self.base / "data/raw/gfs_reference/manifest.jsonl"); good = mp.read_text()
        mp.write_text(good.replace("2026-12-09T00:00:00+00:00", "2020-01-01T00:00:00+00:00")); n = len(self.docs("gfs_reference"))
        r = self.reg("gfs_reference"); self.assertEqual(r["result"], "FAILED"); self.assertIn(GFS_F003, r["collector_conflicts"])
        self.assertEqual(self.ver("gfs_reference")["result"], "FAILED"); self.refused(GFS_F003, "gfs_reference")
        _, body = self.docs("gfs_reference")[-1]; self.assertEqual(len(self.docs("gfs_reference")), n + 1)
        self.assertEqual({x["path"]: x for x in body["files"]}[GFS_F003]["collector_record"]["retrieved_utc"], "2026-12-09T00:00:00+00:00")
        mp.write_text(good); self.assertEqual(self.reg("gfs_reference")["result"], "RECORDED"); self.assertEqual(self.ver("gfs_reference")["result"], "VERIFIED")
        self.assertEqual(self.read(GFS_F003, "gfs_reference")[1]["availability"].time, dt.datetime(2026, 12, 9, tzinfo=dt.UTC))

    def test_records_without_a_registration_digest_are_not_trusted_automatically(self):
        H._ds(self.base, self.meta, "era5_original").register_existing([self.OLD, self.OLD2], note="registered without a collector digest")
        r = self.reg("era5_original"); self.assertEqual(r["result"], "FAILED"); self.assertEqual(sorted(r["collector_conflicts"]), [self.OLD, self.OLD2])
        self.refused(self.OLD); self.assertEqual(self.ver("era5_original")["result"], "FAILED")


GFS_NC = "netcdf/gfs.20260101/gfs.t00z.regional.nc"


class UnconfirmedCollectorAbsence(Base):
    """Review round 3 finding J: the ABSENCE of collector metadata is evidence only when the digest kept at registration confirms it. A collector row or manifest
    that is missing after registration (while the live record is missing entirely) is unconfirmed: it is never adopted as established provenance, the entry
    carries a conflict marker, register is FAILED, verification and retrieval refuse it, and restoring exactly the original metadata recovers on the next register.
    A file the collector never had a record of (confirmed at registration) keeps its legitimate absence."""

    OLD, OLD2, NEW = "era5_single_2008_01.nc", "era5_single_2008_03.nc", "era5_single_2008_05.nc"
    DS = "era5_original"
    T_OLD, T_NEW = dt.datetime(2026, 11, 28, 0, 14, 1, tzinfo=dt.UTC), dt.datetime(2026, 11, 29, 6, 0, tzinfo=dt.UTC)

    def setUp(self):
        super().setUp(); self.ep = self.base / "data/raw/era5/manifest.csv"; self.original = self.ep.read_bytes()

    def read(self, rel, ds=None): return H.read_verified(self.base, ds or self.DS, rel, self.meta)
    def docs(self, ds=None): return H.provenance_docs(self.meta, ds or self.DS)
    def entry(self, rel, ds=None): return {x["path"]: x for x in self.docs(ds)[-1][1]["files"]}[rel]
    def refused(self, rel, ds=None):
        with self.assertRaises(H.NotVerified) as cm: self.read(rel, ds)
        return str(cm.exception)

    def drop_row(self, name):
        self.ep.write_text("".join(l for l in self.original.decode().splitlines(keepends=True) if not l.startswith(name + ",")))

    def add_new_file(self):
        e = self.base / "data/raw/era5"; nc(e / self.NEW, seed=5)
        with open(self.ep, "a", newline="") as f:
            csv.writer(f).writerow([self.NEW, "reanalysis-era5-single-levels", "2008-05", (e / self.NEW).stat().st_size, 4, "yes", "2026-11-29T06:00:00Z", 90, "no", ""])
        self.original = self.ep.read_bytes()

    def interrupted_registration(self, **kw):
        with mock.patch.object(H, "publish_provenance", side_effect=KeyboardInterrupt("killed after registration")):
            with self.assertRaises(KeyboardInterrupt): self.reg(self.DS, **kw)

    def assert_unconfirmed(self, rel, live=None, ds=None):
        e = self.entry(rel, ds)
        self.assertNotIn("collector_record", e, "nothing is adopted for an unconfirmed file")
        self.assertIn("collector_record_conflict", e); self.assertEqual(e["collector_record_conflict"]["live_collector_record"], live)
        self.assertIn("cannot be confirmed", e["collector_record_conflict"]["detail"])
        self.assertIn("not confirmed at registration", self.refused(rel, ds))

    # --- missing collector row after an interrupted registration -------------------------------------------------------------------------------------------
    def test_missing_row_after_interrupted_registration_is_not_recorded_as_established(self):
        self.interrupted_registration(batch_files=1)                  # every file its own batch: the file the review used is alone in its batch
        self.assertEqual(self.docs() if (self.meta / "provenance").exists() else [], [], "no provenance document yet")
        self.drop_row(self.OLD)
        r = self.reg(self.DS, batch_files=1)
        self.assertEqual(r["result"], "FAILED", "was RECORDED in round 3"); self.assertEqual(list(r["collector_conflicts"]), [self.OLD])
        self.assertIn("cannot be confirmed", r["collector_conflicts"][self.OLD]); self.assertIn("explicitly authorised", r["detail"])
        self.assert_unconfirmed(self.OLD); self.assertEqual(self.entry(self.OLD2)["collector_record"]["downloaded_at"], "2026-11-28T00:14:01Z", "the other batch is unaffected")
        self.assertEqual(self.read(self.OLD2)[1]["availability"].time, self.T_OLD)
        v = self.ver(self.DS); self.assertEqual(v["result"], "FAILED"); self.assertTrue(any(self.OLD in x for x in v["problems"]))
        n = len(self.docs())
        for _ in range(2):                                            # repeating changes nothing: no new document, still FAILED, still refused
            r = self.reg(self.DS, batch_files=1); self.assertEqual((r["result"], list(r["collector_conflicts"])), ("FAILED", [self.OLD])); self.assertEqual(len(self.docs()), n)
        self.refused(self.OLD)

    def test_exact_restoration_recovers_normally(self):
        self.interrupted_registration(batch_files=1); self.drop_row(self.OLD); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "FAILED")
        self.ep.write_bytes(self.original)                            # the exact original collector manifest is restored
        v = self.ver(self.DS); self.assertEqual(v["result"], "INCOMPLETE", "restored but not yet re-registered: nothing is served on the strength of the old document")
        self.assertEqual(v["without_provenance_entry"], [self.OLD]); self.assertTrue(any("run register" in n for n in v["notes"]))
        self.assertIn("not confirmed at registration", self.refused(self.OLD))
        r = self.reg(self.DS, batch_files=1); self.assertEqual((r["result"], r.get("collector_conflicts")), ("RECORDED", None), "was FAILED in round 3")
        e = self.entry(self.OLD); self.assertEqual(e["collector_record"]["downloaded_at"], "2026-11-28T00:14:01Z"); self.assertNotIn("collector_record_conflict", e)
        self.assertNotIn("collector_conflicts", self.docs()[-1][1]); self.assertEqual(self.ver(self.DS)["result"], "VERIFIED")
        self.assertEqual(self.read(self.OLD)[1]["availability"].time, self.T_OLD); self.assertEqual(self.read(self.OLD2)[1]["availability"].time, self.T_OLD)
        n = len(self.docs()); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "RECORDED"); self.assertEqual(len(self.docs()), n, "established now; idempotent")

    def test_restoration_in_two_steps_and_missing_before_any_document(self):
        """Removed before the first document, restored, removed again: each state is judged against the registration digest, never against the previous state."""
        self.interrupted_registration(batch_files=1)
        for _ in range(2):
            self.drop_row(self.OLD); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "FAILED")
            self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "RECORDED"); self.assertEqual(self.ver(self.DS)["result"], "VERIFIED")
            self.assertEqual(self.read(self.OLD)[1]["availability"].time, self.T_OLD)
            if _ == 0:                                                # once established, a later removal is a conflict against the established copy (finding G)
                self.drop_row(self.OLD); r = self.reg(self.DS, batch_files=1); self.assertEqual((r["result"], list(r["collector_conflicts"])), ("FAILED", [self.OLD]))
                self.assertEqual(self.entry(self.OLD)["collector_record"]["downloaded_at"], "2026-11-28T00:14:01Z", "established copy kept")
                self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "RECORDED"); break

    # --- missing collector manifest ---------------------------------------------------------------------------------------------------------------------------
    def test_missing_collector_manifest(self):
        self.interrupted_registration(batch_files=1); self.ep.unlink()
        r = self.reg(self.DS, batch_files=1); self.assertEqual(r["result"], "FAILED"); self.assertEqual(sorted(r["collector_conflicts"]), [self.OLD, self.OLD2])
        for rel in (self.OLD, self.OLD2): self.assert_unconfirmed(rel)
        self.assertEqual(self.ver(self.DS)["result"], "FAILED")
        self.reg(self.DS, batch_files=1); self.assertEqual(len(self.docs()), 1, "repeating changes nothing")
        self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "RECORDED")
        self.assertEqual(self.ver(self.DS)["result"], "VERIFIED"); self.assertEqual(self.read(self.OLD2)[1]["availability"].time, self.T_OLD)

    def test_manifest_removed_after_the_first_document_is_a_conflict_against_the_established_copy(self):
        self.reg(self.DS); self.ep.unlink()
        r = self.reg(self.DS); self.assertEqual((r["result"], sorted(r["collector_conflicts"])), ("FAILED", [self.OLD, self.OLD2]))
        self.assertEqual(self.entry(self.OLD)["collector_record"]["downloaded_at"], "2026-11-28T00:14:01Z"); self.refused(self.OLD)
        self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS)["result"], "RECORDED"); self.assertEqual(self.read(self.OLD)[1]["availability"].time, self.T_OLD)

    # --- several files in the same registration batch ---------------------------------------------------------------------------------------------------------
    def test_files_in_the_same_batch_are_confirmed_or_unconfirmed_together(self):
        self.interrupted_registration(); self.drop_row(self.OLD)      # one batch holds both files; the digest covers both
        r = self.reg(self.DS); self.assertEqual((r["result"], sorted(r["collector_conflicts"])), ("FAILED", [self.OLD, self.OLD2]))
        self.assert_unconfirmed(self.OLD, None)
        live2 = self.entry(self.OLD2)["collector_record_conflict"]["live_collector_record"]; self.assert_unconfirmed(self.OLD2, live=live2)
        self.assertEqual(live2["downloaded_at"], "2026-11-28T00:14:01Z", "the live value is kept as evidence")
        self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS)["result"], "RECORDED")
        self.assertEqual((self.read(self.OLD)[1]["availability"].time, self.read(self.OLD2)[1]["availability"].time), (self.T_OLD, self.T_OLD))

    def test_a_new_file_batch_does_not_disturb_established_files(self):
        self.reg(self.DS); self.add_new_file(); self.interrupted_registration(); self.drop_row(self.NEW)
        r = self.reg(self.DS); self.assertEqual((r["result"], list(r["collector_conflicts"])), ("FAILED", [self.NEW]))
        self.assert_unconfirmed(self.NEW); self.assertEqual(self.read(self.OLD)[1]["availability"].time, self.T_OLD); self.assertEqual(self.read(self.OLD2)[1]["availability"].time, self.T_OLD)
        self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS)["result"], "RECORDED"); self.assertEqual(self.read(self.NEW)[1]["availability"].time, self.T_NEW)

    # --- altered metadata is still rejected --------------------------------------------------------------------------------------------------------------------
    def test_altered_metadata_is_still_rejected_and_the_exact_original_still_recovers(self):
        self.interrupted_registration(batch_files=1); self.drop_row(self.OLD); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "FAILED")
        altered = self.original.decode().replace("2026-11-28T00:14:01Z", "2020-01-01T00:00:00Z"); self.ep.write_text(altered)
        for _ in range(2):
            r = self.reg(self.DS, batch_files=1); self.assertEqual(r["result"], "FAILED"); self.assertIn(self.OLD, r["collector_conflicts"])
            self.assert_unconfirmed(self.OLD, live=self.entry(self.OLD)["collector_record_conflict"]["live_collector_record"])
            self.assertEqual(self.entry(self.OLD)["collector_record_conflict"]["live_collector_record"]["downloaded_at"], "2020-01-01T00:00:00Z")
            self.assertEqual(self.ver(self.DS)["result"], "FAILED")
        self.ep.write_bytes(self.original); self.assertEqual(self.reg(self.DS, batch_files=1)["result"], "RECORDED")
        self.assertEqual(self.read(self.OLD)[1]["availability"].time, self.T_OLD)

    def test_restoring_the_removed_row_with_altered_siblings_does_not_confirm_the_batch(self):
        self.interrupted_registration(); self.drop_row(self.OLD)      # shared batch
        self.ep.write_text(self.original.decode().replace("2026-11-28T00:14:01Z", "2020-01-01T00:00:00Z"))     # the removed row comes back, altered, with its sibling's altered too
        r = self.reg(self.DS); self.assertEqual(r["result"], "FAILED"); self.assertEqual(sorted(r["collector_conflicts"]), [self.OLD, self.OLD2])
        self.refused(self.OLD); self.refused(self.OLD2)

    def test_records_without_a_registration_digest_and_no_collector_row(self):
        H._ds(self.base, self.meta, self.DS).register_existing([self.OLD], note="registered without a collector digest"); self.drop_row(self.OLD)
        r = self.reg(self.DS); self.assertEqual(r["result"], "FAILED"); self.assertIn(self.OLD, r["collector_conflicts"]); self.refused(self.OLD)
        self.ep.write_bytes(self.original); r = self.reg(self.DS); self.assertEqual(r["result"], "FAILED", "nothing the digest could confirm: still not trusted automatically")
        self.refused(self.OLD)

    # --- legitimate confirmed absence --------------------------------------------------------------------------------------------------------------------------
    def test_legitimate_confirmed_absence_is_kept(self):
        """GFS NetCDF files have no collector record by design. Their absence is confirmed by the digest taken at registration."""
        r = self.reg("gfs_reference"); self.assertEqual(r["result"], "RECORDED")
        e = self.entry(GFS_NC, "gfs_reference"); self.assertEqual(e["status"], "recorded")
        self.assertNotIn("collector_record", e); self.assertNotIn("collector_record_conflict", e); self.assertNotIn("collector_conflicts", self.docs("gfs_reference")[-1][1])
        n = len(self.docs("gfs_reference"))
        for _ in range(2):
            r = self.reg("gfs_reference"); self.assertEqual((r["result"], r["newly_recorded_files"], r.get("collector_conflicts")), ("RECORDED", 0, None))
            self.assertEqual(len(self.docs("gfs_reference")), n, "idempotent")
        self.assertEqual(self.ver("gfs_reference")["result"], "VERIFIED")
        _, info = self.read(GFS_NC, "gfs_reference"); self.assertIsNone(info["collector_record"]); self.assertIsNone(info["availability"].time)

    def test_confirmed_absence_is_stable_when_the_first_document_was_interrupted(self):
        with mock.patch.object(H, "publish_provenance", side_effect=KeyboardInterrupt("killed")):
            with self.assertRaises(KeyboardInterrupt): self.reg("gfs_reference")
        r = self.reg("gfs_reference"); self.assertEqual((r["result"], r.get("collector_conflicts")), ("RECORDED", None))
        self.assertNotIn("collector_record_conflict", self.entry(GFS_NC, "gfs_reference")); self.assertEqual(self.ver("gfs_reference")["result"], "VERIFIED"); self.read(GFS_NC, "gfs_reference")

    def test_gfs_manifest_missing_makes_the_batch_unconfirmed_including_the_absence_and_restoring_it_recovers(self):
        with mock.patch.object(H, "publish_provenance", side_effect=KeyboardInterrupt("killed")):
            with self.assertRaises(KeyboardInterrupt): self.reg("gfs_reference")
        mp = writable(self.base / "data/raw/gfs_reference/manifest.jsonl"); good = mp.read_bytes(); mp.unlink()
        r = self.reg("gfs_reference"); self.assertEqual(r["result"], "FAILED"); self.assertIn(GFS_NC, r["collector_conflicts"], "an absence is not confirmed by a missing manifest")
        self.assertIn(GFS_F003, r["collector_conflicts"]); self.assert_unconfirmed(GFS_NC, None, "gfs_reference")
        self.assertEqual(self.ver("gfs_reference")["result"], "FAILED"); self.refused(GFS_F003, "gfs_reference")
        mp.write_bytes(good); r = self.reg("gfs_reference"); self.assertEqual((r["result"], r.get("collector_conflicts")), ("RECORDED", None))
        self.assertEqual(self.ver("gfs_reference")["result"], "VERIFIED"); self.read(GFS_NC, "gfs_reference")
        self.assertEqual(self.read(GFS_F003, "gfs_reference")[1]["availability"].time, dt.datetime(2026, 12, 9, tzinfo=dt.UTC))

    def test_datasets_without_a_collector_are_unaffected(self):
        for ds in ("barra_c2", "bom_dwo", "openmeteo_single"):
            self.assertEqual(self.reg(ds)["result"], "RECORDED"); self.assertEqual(self.ver(ds)["result"], "VERIFIED")
            self.assertTrue(all("collector_record_conflict" not in x for x in self.docs(ds)[-1][1]["files"]))


if __name__ == "__main__":
    unittest.main()
