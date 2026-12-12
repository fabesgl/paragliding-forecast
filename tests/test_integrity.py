"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_integrity -v
TODO 43: shared integrity functions (pgforecast/integrity.py). Synthetic fixtures in temporary folders; a few TODO 35 samples are read in place (never written:
their metadata folder is temporary and their stat is compared before and after). Interruptions kill a real child process (os._exit: no cleanup runs).
Classes ReviewA..ReviewE are the permanent regression tests for ChatGPT's independent review round 1 findings A-E (design/data_foundation.md G5);
ReviewH_* and ReviewI_* are those for round 2 findings H (verification during concurrent publication) and I (damaged publication intent), design/data_foundation.md G6."""
import datetime as dt, hashlib, json, os, subprocess, sys, tempfile, textwrap, threading, time, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import integrity as I

MANIFEST35 = ROOT / "tests" / "samples" / "historical_v1" / "manifest.json"
POINTS = I.POINTS
SHAPES = {"flat": "new.nc", "nested_new_dir": "new/month/file.nc", "nested_existing_dir": "old/new.nc"}


def clock():
    t = [dt.datetime(2026, 12, 12, tzinfo=dt.UTC)]
    def now(): t[0] += dt.timedelta(seconds=1); return t[0]
    return now


def chunks(data, size=7):
    def write(fh):
        for i in range(0, len(data), size): fh.write(data[i:i + size])
    return write


def reseal(path, mutate):
    """Hand-edit a sealed metadata file and seal it again (what a careless tool or a person could do)."""
    d = json.loads(path.read_bytes()); mutate(d)
    body = {k: v for k, v in d.items() if k not in ("schema", "schema_version", "body_sha256")}; d["body_sha256"] = hashlib.sha256(I.canonical(body)).hexdigest()
    os.chmod(path, 0o600); path.write_bytes(I.canonical(d))


class Base(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory(); self.tmp = Path(os.path.realpath(self._d.name)); self.data = self.tmp / "data"; self.data.mkdir()
        self.ds = I.Dataset(self.data, clock=clock())
    def tearDown(self):
        for p in self.tmp.rglob("*"):                         # published files and manifests are read-only: let the folder go
            if not p.is_symlink(): os.chmod(p, 0o700 if p.is_dir() else 0o600)
        self._d.cleanup()
    def child(self, rel, data, point, meta=None):
        code = textwrap.dedent(f"""
            import os, sys; sys.path.insert(0, {str(ROOT / 'src')!r})
            from pgforecast import integrity as I
            def fault(p):
                if p == {point!r}: os._exit(9)
            I.Dataset({str(self.data)!r}, meta_dir={str(meta) if meta else None!r}).publish({rel!r}, lambda fh: fh.write({data!r}), fault=fault)
            os._exit(0)""")
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).returncode
    def quarantined(self, ds=None):
        q = (ds or self.ds).meta / "quarantine"
        return sorted(x.name for f in q.iterdir() for x in f.iterdir() if x.name != "reason.json") if q.exists() else []


class Hashing(Base):
    def test_matches_hashlib_for_sizes_around_the_chunk(self):
        for n in (0, 1, I.CHUNK - 1, I.CHUNK, I.CHUNK + 1, 3 * I.CHUNK + 17):
            p = self.tmp / f"f{n}"; b = os.urandom(n); p.write_bytes(b)
            self.assertEqual(I.sha256_file(p), (hashlib.sha256(b).hexdigest(), n))
            self.assertEqual(I.sha256_file(p, chunk=4096), (hashlib.sha256(b).hexdigest(), n))

    def test_memory_is_bounded_on_a_400_mb_file(self):
        p = self.tmp / "big"
        with open(p, "wb") as f: f.truncate(400 << 20)          # sparse: no disk space used
        code = textwrap.dedent(f"""
            import resource, sys; sys.path.insert(0, {str(ROOT / 'src')!r})
            from pgforecast import integrity as I
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            h, n = I.sha256_file({str(p)!r})
            print(n, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before)""")
        n, growth_kib = map(int, subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split())
        self.assertEqual(n, 400 << 20); self.assertLess(growth_kib, 40 * 1024, f"peak memory grew by {growth_kib} KiB while hashing 400 MiB")

    def test_streamed_publication_does_not_hold_the_file(self):
        code = textwrap.dedent(f"""
            import resource, sys; sys.path.insert(0, {str(ROOT / 'src')!r})
            from pgforecast import integrity as I
            ds = I.Dataset({str(self.data)!r}); block = bytes(1 << 20)
            before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            r = ds.publish("big.bin", lambda fh: [fh.write(block) for _ in range(300)])
            print(r["bytes"], resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before)""")
        n, growth_kib = map(int, subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split())
        self.assertEqual(n, 300 << 20); self.assertLess(growth_kib, 40 * 1024)


class Publication(Base):
    def test_publish_records_protects_and_verifies(self):
        b = b"GRIB" + os.urandom(5000); r = self.ds.publish("2026/01/a.grib2", chunks(b))
        p = self.data / "2026/01/a.grib2"
        self.assertEqual(p.read_bytes(), b); self.assertEqual(r["sha256"], hashlib.sha256(b).hexdigest()); self.assertEqual(r["basis"], "computed_at_publication")
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o444); self.assertEqual(os.stat(p).st_nlink, 1)
        g, recs, _ = self.ds.current(); self.assertEqual((g, recs), (1, {"2026/01/a.grib2": r}))
        self.assertEqual(oct(os.stat(self.ds.meta / "manifest.000001.json").st_mode & 0o777), oct(0o444))
        head = json.loads((self.ds.meta / I.HEAD).read_bytes()); self.assertEqual(head["generation"], 1)
        self.assertEqual(head["manifest_sha256"], hashlib.sha256((self.ds.meta / "manifest.000001.json").read_bytes()).hexdigest())
        rep = self.ds.verify(); self.assertTrue(rep["consistent"]); self.assertTrue(rep["checksum_verified"]); self.assertTrue(rep["files_checksum_verified"])
        self.assertEqual(rep["files"], {"2026/01/a.grib2": "ok"}); self.assertEqual(rep["unresolved"], [])
        self.assertEqual(list(self.ds.intents()), []); self.assertEqual(self.ds._stale_parts(), []); self.assertEqual(list((self.ds.meta / "staging").iterdir()), [])

    def test_generations_hold_only_what_they_add(self):
        for n in ("a", "b", "c"): self.ds.publish(n, chunks(n.encode()))
        self.ds.register_existing([]); self.assertEqual(self.ds.current()[0], 3)                         # nothing new: no generation
        for g, want in ((1, ["a"]), (2, ["b"]), (3, ["c"])):
            d = json.loads((self.ds.meta / f"manifest.{g:06d}.json").read_bytes()); self.assertEqual(sorted(d["added"]), want); self.assertEqual(d["record_count"], g)
        self.assertEqual(sorted(self.ds.current()[1]), ["a", "b", "c"])

    def test_never_overwrites_and_never_rerecords(self):
        self.ds.publish("a.nc", chunks(b"one"))
        with self.assertRaises(FileExistsError): self.ds.publish("a.nc", chunks(b"two"))
        (self.data / "b.nc").write_bytes(b"made by someone else")
        with self.assertRaises(FileExistsError): self.ds.publish("b.nc", chunks(b"two"))
        self.assertEqual((self.data / "a.nc").read_bytes(), b"one"); self.assertEqual((self.data / "b.nc").read_bytes(), b"made by someone else")
        self.assertEqual(self.ds.current()[0], 1); self.assertEqual(list(self.ds.intents()), []); self.assertEqual(self.ds._stale_parts(), [])

    def test_failure_inside_publication_leaves_nothing(self):
        def bad(fh): fh.write(b"half"); raise OSError("disk full (simulated)")
        for rel in ("a.nc", "new/month/a.nc"):
            with self.assertRaises(OSError): self.ds.publish(rel, bad)
            self.assertFalse(os.path.lexists(self.data / rel)); self.assertEqual(list(self.data.iterdir()), [self.ds.meta])    # no parent folder made either
            self.assertEqual(self.ds.current()[0], 0); self.assertEqual(list(self.ds.intents()), []); self.assertEqual(self.ds._stale_parts(), [])

    def test_link_race_removes_the_intent(self):
        def race(point):
            if point == "after_intent": (self.data / "a.nc").write_bytes(b"appeared meanwhile")
        with self.assertRaises(FileExistsError): self.ds.publish("a.nc", chunks(b"mine"), fault=race)
        self.assertEqual((self.data / "a.nc").read_bytes(), b"appeared meanwhile"); self.assertEqual(list(self.ds.intents()), []); self.assertEqual(self.ds.current()[0], 0)
        self.assertEqual(self.ds._stale_parts(), [])

    def test_unsafe_paths_refused(self):
        for rel in ("../x", "/abs", "a/../b", "a//b", "", "C:/x", "a\\b", "./a"):
            with self.assertRaises(I.UnsafePath, msg=rel): self.ds.publish(rel, chunks(b"x"))
        (self.tmp / "elsewhere").mkdir(); os.symlink(self.tmp / "elsewhere", self.data / "link")
        with self.assertRaises(I.UnsafePath): self.ds.publish("link/a.nc", chunks(b"x"))
        self.assertEqual(list((self.tmp / "elsewhere").iterdir()), [])
        (self.data / "f").write_bytes(b"file");
        with self.assertRaises(I.UnsafePath): self.ds.publish("f/a.nc", chunks(b"x"))
        self.assertEqual(self.ds._stale_parts(), []); self.assertEqual(list(self.ds.intents()), [])

    def test_lock_excludes_a_second_writer(self):
        with self.ds.lock():
            with self.assertRaises(I.Busy): I.Dataset(self.data).publish("a.nc", chunks(b"x"))
            self.assertTrue(I.Dataset(self.data).writer_active())
        self.assertFalse(self.ds.writer_active()); self.ds.publish("a.nc", chunks(b"x"))


class Baseline(Base):
    def test_existing_files_registered_in_place_without_change(self):
        (self.data / "old.nc").write_bytes(b"x" * 1000); st = os.stat(self.data / "old.nc")
        r = self.ds.register_existing(["old.nc"], note="test")["old.nc"]
        self.assertEqual(r["basis"], "established_on_existing_file"); self.assertIn("NOT prove", I.BASIS[r["basis"]])
        st2 = os.stat(self.data / "old.nc"); self.assertEqual((st.st_mode, st.st_mtime_ns, st.st_size, st.st_ino), (st2.st_mode, st2.st_mtime_ns, st2.st_size, st2.st_ino))
        self.assertEqual(self.ds.register_existing(["old.nc"])["old.nc"], r); self.assertEqual(self.ds.current()[0], 1)          # re-registration: same record, no new generation

    def test_batch_registration_is_one_generation(self):
        for i in range(50): (self.data / f"f{i:02d}").write_bytes(bytes([i]) * 10)
        recs = self.ds.register_existing([f"f{i:02d}" for i in range(50)]); self.assertEqual(len(recs), 50); self.assertEqual(self.ds.current()[0], 1)
        self.assertTrue(self.ds.verify()["checksum_verified"])

    def test_an_established_record_is_never_replaced(self):
        (self.data / "old.nc").write_bytes(b"x" * 1000); self.ds.register_existing(["old.nc"])
        os.chmod(self.data / "old.nc", 0o600); (self.data / "old.nc").write_bytes(b"y" * 1000)
        with self.assertRaises(I.IntegrityError): self.ds.register_existing(["old.nc"])
        with self.assertRaises(I.IntegrityError): self.ds._publish_generation({"old.nc": {**self.ds.current()[1]["old.nc"], "sha256": "0" * 64}})
        self.assertEqual(self.ds.current()[0], 1)

    def test_hand_edited_history_is_detected(self):
        for i in range(3): (self.data / f"f{i}").write_bytes(bytes([i]) * 10); self.ds.register_existing([f"f{i}"])
        g2, g3 = self.ds.meta / "manifest.000002.json", self.ds.meta / "manifest.000003.json"; orig2, orig3 = g2.read_bytes(), g3.read_bytes()
        d = json.loads(orig3); d["added"]["f2"]["sha256"] = "0" * 64; os.chmod(g3, 0o600); g3.write_text(json.dumps(d))
        with self.assertRaisesRegex(I.IntegrityError, "seal"): self.ds.current()                        # edited without resealing
        reseal(g3, lambda d: d["added"]["f2"].update(sha256="0" * 64))
        with self.assertRaisesRegex(I.IntegrityError, "head record"): self.ds.current()                 # resealed newest generation: the head no longer matches
        g3.write_bytes(orig3); reseal(g2, lambda d: d["added"]["f1"].update(sha256="0" * 64))
        with self.assertRaisesRegex(I.IntegrityError, "does not continue"): self.ds.current()           # resealed earlier generation: the chain breaks
        g2.write_bytes(orig2); self.assertEqual(self.ds.current()[0], 3)

    def test_a_forged_generation_that_repeats_a_path_is_refused(self):
        """Even a fully chained, sealed generation with a matching head cannot re-record an established path (baseline replacement)."""
        (self.data / "a").write_bytes(b"a"); self.ds.register_existing(["a"]); _, recs, sha = self.ds.current()
        body = {"generation": 2, "previous_sha256": sha, "created_utc": "2026-12-12T00:00:00.000000Z", "added": {"a": {**recs["a"], "sha256": "1" * 64}}, "record_count": 1}
        data = I.canonical(I._seal(I.MANIFEST_SCHEMA, body)); (self.ds.meta / "manifest.000002.json").write_bytes(data); self.ds._write_head(2, hashlib.sha256(data).hexdigest())
        with self.assertRaisesRegex(I.IntegrityError, "already recorded in an earlier generation"): self.ds.verify()
        with self.assertRaises(I.IntegrityError): self.ds.register_existing(["a"])

    def test_missing_or_replaced_generation_is_detected(self):
        for i in range(3): (self.data / f"f{i}").write_bytes(bytes([i]) * 10); self.ds.register_existing([f"f{i}"])
        g2 = self.ds.meta / "manifest.000002.json"; os.rename(g2, self.tmp / "g2")
        with self.assertRaisesRegex(I.IntegrityError, "missing"): self.ds.current()
        with self.assertRaises(I.IntegrityError): self.ds.recover()                                    # recovery refuses: no silent fallback
        with self.assertRaises(I.IntegrityError): self.ds.verify()
        os.rename(self.tmp / "g2", g2); self.assertEqual(self.ds.current()[0], 3)

    def test_version_1_metadata_is_refused_not_converted(self):
        (self.data / "a").write_bytes(b"a"); self.ds.register_existing(["a"])
        reseal(self.ds.meta / "manifest.000001.json", lambda d: d.update(schema_version=1))
        with self.assertRaisesRegex(I.IntegrityError, "version 2"): self.ds.verify()


class ReviewB_MissingGenerations(Base):
    """Finding B: removal of the newest, an intermediate or every generation, a removed head, interrupted head updates and replacement-baseline attempts."""
    def setUp(self):
        super().setUp(); self.ds.publish("a", chunks(b"aaaa")); self.ds.publish("b", chunks(b"bbbb"))
        os.chmod(self.data / "b", 0o600); self.g = {i: self.ds.meta / f"manifest.{i:06d}.json" for i in (1, 2)}

    def assert_damaged(self, pattern):
        with self.assertRaisesRegex(I.IntegrityError, pattern): self.ds.verify()
        with self.assertRaisesRegex(I.IntegrityError, pattern): self.ds.recover()
        (self.data / "b").write_bytes(b"BBBB")                                                      # a changed file must not become a new baseline
        with self.assertRaises(I.IntegrityError): self.ds.register_existing(["b"])
        with self.assertRaises(I.IntegrityError): self.ds.publish("refused", chunks(b"r"))
        self.assertFalse(os.path.lexists(self.data / "refused")); self.assertEqual(self.ds._stale_parts(), [])

    def test_newest_generation_removed(self):
        os.rename(self.g[2], self.tmp / "g2"); self.assert_damaged("2..2 missing")

    def test_intermediate_generation_removed(self):
        self.ds.publish("c", chunks(b"c")); os.rename(self.g[2], self.tmp / "g2"); self.assert_damaged("generation 2 missing")

    def test_every_generation_removed(self):
        for p in self.g.values(): os.rename(p, self.tmp / p.name)
        self.assert_damaged("1..2 missing")

    def test_head_removed(self):
        os.rename(self.ds.meta / I.HEAD, self.tmp / "head"); self.assert_damaged("no head record")

    def test_more_than_one_generation_beyond_the_head_is_damage(self):
        self.ds._write_head(1, hashlib.sha256(self.g[1].read_bytes()).hexdigest())                   # head rewound to 1 with generations 1-2: reads as an interrupted update ...
        self.assertTrue(self.ds.verify()["head_update_pending"])
        body = {"generation": 3, "previous_sha256": hashlib.sha256(self.g[2].read_bytes()).hexdigest(), "created_utc": "x", "added": {"z": {**self.ds.current()[1]["a"], "path": "z"}}, "record_count": 3}
        (self.ds.meta / "manifest.000003.json").write_bytes(I.canonical(I._seal(I.MANIFEST_SCHEMA, body)))
        self.assert_damaged("beyond the head")

    def test_trust_boundary_every_record_removed_looks_new(self):
        """Documented limitation: removing every generation AND the head together leaves nothing to compare with; the dataset then looks new (no records)."""
        for p in [*self.g.values(), self.ds.meta / I.HEAD]: os.rename(p, self.tmp / p.name)
        rep = self.ds.verify(); self.assertEqual(rep["generation"], 0); self.assertFalse(rep["checksum_verified"])
        self.assertEqual(rep["files"], {})


class ReviewB_HeadInterruption(Base):
    """Interrupted head updates: killed between the generation and the head, and during the head replacement itself."""
    def test_killed_between_generation_and_head(self):
        self.ds.publish("keep", chunks(b"k")); self.assertEqual(self.child("new.nc", b"n" * 100, "after_manifest"), 9)
        rep = self.ds.verify(); self.assertTrue(rep["head_update_pending"]); self.assertFalse(rep["checksum_verified"]); self.assertFalse(rep["consistent"])
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("x", chunks(b"x"))
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.register_existing(["keep"])
        acts = self.ds.recover(); self.assertEqual(acts[0], "completed head record: generation 2")
        rep = self.ds.verify(); self.assertTrue(rep["checksum_verified"]); self.assertEqual(self.ds.recover(), [])

    def test_killed_while_replacing_the_head(self):
        self.ds.publish("keep", chunks(b"k"))
        real = os.replace
        def boom(src, dst):
            if Path(dst).name == I.HEAD: raise KeyboardInterrupt("killed during head replacement (simulated)")
            return real(src, dst)
        real_unlink = os.unlink
        def keep_head_tmp(p):                                                                          # the temporary head stays, as after a kill
            if not Path(p).name.startswith("." + I.HEAD + "."): real_unlink(p)
        with mock.patch.object(I.os, "replace", boom), mock.patch.object(I.os, "unlink", keep_head_tmp):
            with self.assertRaises(KeyboardInterrupt): self.ds.publish("new.nc", chunks(b"n"))
        rep = self.ds.verify(); self.assertTrue(rep["head_update_pending"]); self.assertTrue(any(s.startswith(".head.json.") for s in rep["stale_temporary_files"]), rep)
        acts = self.ds.recover(); self.assertIn("completed head record: generation 2", acts)
        self.assertTrue(any(a.startswith("quarantined temporary file .head.json.") for a in acts), acts)
        self.assertTrue(self.ds.verify()["checksum_verified"]); self.assertEqual(self.ds.recover(), [])

    def test_first_generation_has_a_head_at_zero_first(self):
        calls = []
        real = I.Dataset._write_head
        def spy(ds, g, s): calls.append(g); return real(ds, g, s)
        with mock.patch.object(I.Dataset, "_write_head", spy): self.ds.publish("a", chunks(b"a"))
        self.assertEqual(calls, [0, 1])


class ReviewC_MetadataPaths(Base):
    """Finding C: symbolic links and wrong objects anywhere in the data-root or metadata-root paths, in every operation."""
    def setUp(self):
        super().setUp(); self.real = self.tmp / "real"; self.real.mkdir(); os.symlink(self.real, self.tmp / "link")

    def assert_nothing_through_link(self):
        self.assertEqual(sorted(p.name for p in self.real.rglob("*")), [])

    def test_metadata_parent_is_a_link(self):
        with self.assertRaisesRegex(I.UnsafePath, "symbolic link"): I.Dataset(self.data, meta_dir=self.tmp / "link" / "meta").publish("a", chunks(b"a"))
        self.assert_nothing_through_link()

    def test_link_made_after_construction(self):
        ds = I.Dataset(self.data, meta_dir=self.tmp / "m" / "meta"); ds.publish("a", chunks(b"a"))
        os.rename(self.tmp / "m", self.real / "m"); os.symlink(self.real / "m", self.tmp / "m")                # parent swapped for a link afterwards
        for op in (lambda: ds.publish("b", chunks(b"b")), ds.verify, ds.recover, lambda: ds.register_existing(["a"]), ds.current, ds.writer_active):
            with self.assertRaises(I.UnsafePath): op()
        self.assertEqual(sorted(p.name for p in (self.real / "m" / "meta").iterdir() if p.name.startswith("manifest")), ["manifest.000001.json"])

    def test_metadata_folder_itself_a_link(self):
        os.symlink(self.real, self.data / ".integrity")
        with self.assertRaises(I.UnsafePath): I.Dataset(self.data)
        self.assert_nothing_through_link()

    def test_metadata_subfolders_and_files(self):
        for sub in I.SUBDIRS:
            with self.subTest(sub=sub):
                ds = I.Dataset(self.data)
                with ds.lock(): pass
                os.rmdir(ds.meta / sub); os.symlink(self.real, ds.meta / sub)
                with self.assertRaises(I.UnsafePath): ds.publish("a", chunks(b"a"))
                with self.assertRaises(I.UnsafePath): ds.verify()
                os.unlink(ds.meta / sub); (ds.meta / sub).write_bytes(b"")                          # a file where a folder belongs
                with self.assertRaises(I.UnsafePath): ds.publish("a", chunks(b"a"))
                os.unlink(ds.meta / sub); os.mkdir(ds.meta / sub)
        self.assert_nothing_through_link()
        os.unlink(self.ds.meta / "lock"); os.symlink(self.real / "lockfile", self.ds.meta / "lock")
        with self.assertRaises(OSError): self.ds.publish("a", chunks(b"a"))                         # O_NOFOLLOW: never opens a link
        self.assert_nothing_through_link()

    def test_manifest_or_head_replaced_by_a_link(self):
        self.ds.publish("a", chunks(b"a")); g1 = self.ds.meta / "manifest.000001.json"; (self.real / "g").write_bytes(g1.read_bytes())
        os.chmod(g1, 0o600); os.unlink(g1); os.symlink(self.real / "g", g1)
        with self.assertRaisesRegex(I.IntegrityError, "not a regular file"): self.ds.verify()

    def test_data_root_and_its_parents(self):
        os.symlink(self.data, self.tmp / "datalink")
        with self.assertRaises(I.UnsafePath): I.Dataset(self.tmp / "datalink")
        (self.real / "d").mkdir()
        with self.assertRaises(I.UnsafePath): I.Dataset(self.tmp / "link" / "d")
        with self.assertRaises(I.UnsafePath): I.Dataset(self.tmp / "nowhere")
        self.assertTrue(I.Dataset(os.path.realpath(self.tmp / "link" / "d")).verify()["consistent"])   # the real path is accepted
        ds = I.Dataset(self.data); os.rename(self.data, self.real / "moved"); os.symlink(self.real / "moved", self.data)
        with self.assertRaises(I.UnsafePath): ds.verify()

    def test_separate_metadata_folder_is_supported(self):
        meta = self.tmp / "elsewhere" / "integrity"; ds = I.Dataset(self.data, meta_dir=meta)
        ds.publish("2026/a.nc", chunks(b"a" * 100)); ds.register_existing([]); (self.data / "b.nc").write_bytes(b"b"); ds.register_existing(["b.nc"])
        rep = ds.verify(unrecorded_glob="*.nc"); self.assertTrue(rep["checksum_verified"], rep); self.assertIsNone(ds.reserved)
        self.assertFalse((self.data / ".integrity").exists()); self.assertTrue((meta / "manifest.000002.json").exists())
        self.assertEqual(self.child("c.nc", b"c", "after_link", meta=meta), 9); self.assertIn("completed: recorded c.nc", ds.recover())

    def test_publication_needs_the_same_file_system_registration_does_not(self):
        ds = I.Dataset(self.data, meta_dir=self.tmp / "m"); (self.data / "x").write_bytes(b"x")
        real = os.stat
        def other_device(p, *a, **k):
            st = real(p, *a, **k)
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev + 1, *tuple(st)[3:])) if Path(p).name == "staging" else st
        with mock.patch.object(I.os, "stat", other_device):
            with self.assertRaisesRegex(I.UnsafePath, "same file system|file system"): ds.publish("a", chunks(b"a"))
            ds.register_existing(["x"])
        self.assertTrue(ds.verify()["checksum_verified"]); self.assertEqual(ds._stale_parts(), [])

    def test_metadata_folder_must_not_be_or_contain_the_data_root(self):
        with self.assertRaises(I.UnsafePath): I.Dataset(self.data, meta_dir=self.data)
        with self.assertRaises(I.UnsafePath): I.Dataset(self.data, meta_dir=self.tmp)


class ReviewD_ReservedNamespace(Base):
    """Finding D: no data publication, registration or verification inside the metadata namespace (default and custom), refused before anything is created."""
    def check(self, ds, meta_rel):
        ds.publish("a.nc", chunks(b"a")); before = sorted(str(p) for p in ds.meta.rglob("*"))
        targets = [meta_rel, f"{meta_rel}/manifest.000002.json", f"{meta_rel}/manifest.000003.json", f"{meta_rel}/{I.HEAD}", f"{meta_rel}/lock",
                   f"{meta_rel}/intents/x.json", f"{meta_rel}/staging/x.part", f"{meta_rel}/quarantine/x", f"{meta_rel}/new/sub/x.nc"]
        for t in targets:
            with self.subTest(t=t):
                with self.assertRaisesRegex(I.UnsafePath, "reserved"): ds.publish(t, chunks(b"not data"))
                with self.assertRaisesRegex(I.UnsafePath, "reserved"): ds.register_existing([t])
                self.assertEqual(ds.verify(only=[t])["files"][t], "not_in_manifest")
        self.assertEqual(sorted(str(p) for p in ds.meta.rglob("*")), before)
        self.assertTrue(ds.verify()["checksum_verified"])
        ds.publish(f"{meta_rel}x/a.nc", chunks(b"neighbour")); ds.publish(f"x{meta_rel}", chunks(b"neighbour"))      # similar names are ordinary data
        self.assertTrue(ds.verify()["checksum_verified"])

    def test_default_metadata_folder(self): self.check(self.ds, ".integrity")
    def test_custom_metadata_folder_inside_the_data_root(self): self.check(I.Dataset(self.data, meta_dir=self.data / "meta" / "int"), "meta/int")

    def test_custom_metadata_folder_outside_frees_the_default_name(self):
        ds = I.Dataset(self.data, meta_dir=self.tmp / "m"); ds.publish(".integrity/ordinary.nc", chunks(b"data")); self.assertTrue(ds.verify()["checksum_verified"])


class ReviewE_PendingState(Base):
    """Finding E: individual files vs complete dataset vs interrupted state; publication policy; recovery of a recorded file with a remaining intent."""
    def test_interrupted_publication_is_not_a_verified_dataset(self):
        self.ds.publish("a", chunks(b"aaaa")); self.assertEqual(self.child("b", b"bbbb", "after_link"), 9)
        rep = self.ds.verify()
        self.assertTrue(rep["files_checksum_verified"]); self.assertFalse(rep["checksum_verified"]); self.assertFalse(rep["consistent"])
        self.assertIn("interrupted publication: b", rep["unresolved"])
        self.assertFalse(self.ds.verify(I.ROUTINE)["files_checksum_verified"])                       # routine never claims checksum verification
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("c", chunks(b"cccc"))
        (self.data / "d").write_bytes(b"d")
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.register_existing(["d"])
        self.assertFalse(os.path.lexists(self.data / "c")); self.assertNotIn("d", self.ds.current()[1])
        self.assertIn("completed: recorded b", self.ds.recover()); self.ds.publish("c", chunks(b"cccc"))
        self.assertTrue(self.ds.verify()["checksum_verified"])

    def test_unrecorded_files_block_dataset_verification_only_when_asked(self):
        self.ds.publish("a.nc", chunks(b"a")); (self.data / "stray.nc").write_bytes(b"?")
        self.assertTrue(self.ds.verify()["checksum_verified"])
        rep = self.ds.verify(unrecorded_glob="*.nc"); self.assertFalse(rep["checksum_verified"]); self.assertTrue(rep["files_checksum_verified"])

    def _recorded_with_intent(self, damage):
        self.ds.publish("keep", chunks(b"k")); self.assertEqual(self.child("m", b"mmmm", "after_head"), 9)
        p = self.data / "m"; os.chmod(p, 0o600); damage(p)
        first = self.ds.recover(); second = self.ds.recover(); third = self.ds.recover()
        self.assertEqual(second, third); self.assertEqual(first, second)                             # deterministic, repeated unchanged
        self.assertEqual(len(first), 1); self.assertTrue(first[0].startswith("UNRESOLVED: m is recorded"), first)
        self.assertEqual(len(self.ds.intents()), 1); self.assertIn("m", self.ds.current()[1])        # intent kept, record untouched
        rep = self.ds.verify(); self.assertFalse(rep["checksum_verified"]); self.assertFalse(rep["consistent"])
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("n", chunks(b"n"))
        return first[0]

    def test_recorded_file_missing(self):
        self.assertIn("missing", self._recorded_with_intent(os.unlink))

    def test_recorded_file_changed(self):
        self.assertIn("changed", self._recorded_with_intent(lambda p: p.write_bytes(b"MMMM")))

    def test_recorded_file_replaced_by_a_folder(self):
        def folder(p): os.unlink(p); os.mkdir(p)
        self.assertIn("not a regular file", self._recorded_with_intent(folder))

    def test_recorded_file_restored_then_resolved(self):
        self._recorded_with_intent(os.unlink); (self.data / "m").write_bytes(b"mmmm")                 # a person restores the original bytes
        self.assertEqual(self.ds.recover(), ["already recorded, file verified: removed intent for m"])
        self.assertTrue(self.ds.verify()["checksum_verified"]); self.ds.publish("n", chunks(b"n"))

    def test_valid_existing_publication_is_unchanged(self):
        for i in range(5): self.ds.publish(f"d/{i}.nc", chunks(bytes([i]) * 50))
        rep = self.ds.verify(); self.assertTrue(rep["checksum_verified"]); self.assertEqual(rep["unresolved"], []); self.assertEqual(self.ds.recover(), [])
        self.assertEqual(json.dumps(rep, sort_keys=True), json.dumps(I.Dataset(self.data).verify(), sort_keys=True))


class Verification(Base):
    def setUp(self):
        super().setUp(); self.b = os.urandom(4096); self.ds.publish("a.nc", chunks(self.b, 512)); self.p = self.data / "a.nc"; os.chmod(self.p, 0o600)
    def edit(self, data, keep_mtime=False):
        st = os.stat(self.p); self.p.write_bytes(data)
        if keep_mtime: os.utime(self.p, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_full_and_routine_on_an_intact_file(self):
        f, r = self.ds.verify(I.FULL), self.ds.verify(I.ROUTINE)
        self.assertEqual(f["files"]["a.nc"], "ok"); self.assertTrue(f["checksum_verified"]); self.assertTrue(f["files_checksum_verified"])
        self.assertEqual(r["files"]["a.nc"], "size_matches_not_checksum_verified"); self.assertFalse(r["checksum_verified"]); self.assertFalse(r["files_checksum_verified"])
        self.assertIn("NOT checksum verification", r["level_meaning"]); self.assertTrue(r["consistent"])

    def test_same_size_change_with_mtime_restored(self):
        self.edit(bytes([self.b[0] ^ 1]) + self.b[1:], keep_mtime=True)
        self.assertEqual(self.ds.verify(I.FULL)["files"]["a.nc"], "checksum_mismatch")
        r = self.ds.verify(I.ROUTINE); self.assertEqual(r["files"]["a.nc"], "size_matches_not_checksum_verified"); self.assertFalse(r["checksum_verified"])   # routine cannot see it, and says so

    def test_truncation_append_missing_and_replacement(self):
        self.edit(self.b[:-1]); self.assertEqual(self.ds.verify(I.ROUTINE)["files"]["a.nc"], "size_mismatch"); self.assertEqual(self.ds.verify()["files"]["a.nc"], "size_mismatch")
        self.edit(self.b + b"x"); self.assertEqual(self.ds.verify()["files"]["a.nc"], "size_mismatch")
        os.unlink(self.p); self.assertEqual(self.ds.verify()["files"]["a.nc"], "missing")
        os.mkdir(self.p); self.assertEqual(self.ds.verify()["files"]["a.nc"], "not_regular_file"); os.rmdir(self.p)
        os.symlink(self.tmp, self.p); rep = self.ds.verify(); self.assertEqual(rep["files"]["a.nc"], "unsafe_path"); self.assertFalse(rep["files_checksum_verified"])

    def test_folder_replaced_by_a_symbolic_link(self):
        self.ds.publish("sub/b.nc", chunks(b"b")); os.chmod(self.data / "sub", 0o700); os.chmod(self.data / "sub" / "b.nc", 0o600)
        os.rename(self.data / "sub", self.tmp / "moved"); os.symlink(self.tmp / "moved", self.data / "sub")
        rep = self.ds.verify(); self.assertEqual(rep["files"]["sub/b.nc"], "unsafe_path"); self.assertEqual(rep["files"]["a.nc"], "ok"); self.assertFalse(rep["consistent"])

    def test_unrecorded_files_reported_not_adopted(self):
        (self.data / "stray.nc").write_bytes(b"?")
        rep = self.ds.verify(unrecorded_glob="*.nc"); self.assertEqual(rep["unrecorded_files"], ["stray.nc"]); self.assertFalse(rep["consistent"])
        self.assertEqual(self.ds.recover(), []); self.assertNotIn("stray.nc", self.ds.current()[1]); self.assertTrue((self.data / "stray.nc").exists())

    def test_foreign_temporary_files_are_never_touched(self):
        """Only the module's own staging/ is scanned: a provider's or another tool's '.part' files in the data folders are not reported, moved or adopted."""
        (self.data / "sub").mkdir(); foreign = [self.data / ".x.nc.abc.part", self.data / "sub" / ".y.part", self.data / "z.part"]
        for f in foreign: f.write_bytes(b"someone else's")
        self.assertEqual(self.ds.verify()["stale_temporary_files"], []); self.assertEqual(self.ds.recover(), [])
        self.assertTrue(all(f.read_bytes() == b"someone else's" for f in foreign))

    def test_partial_selection_is_never_called_checksum_verified(self):
        r = self.ds.verify(only=["a.nc"]); self.assertEqual(r["selection"], "partial"); self.assertFalse(r["checksum_verified"]); self.assertTrue(r["files_checksum_verified"])
        self.assertEqual(self.ds.verify(only=["nope"])["files"], {"nope": "not_in_manifest"})

    def test_deterministic(self):
        self.assertEqual(json.dumps(self.ds.verify(), sort_keys=True), json.dumps(I.Dataset(self.data).verify(), sort_keys=True))


class Interruption(Base):
    """A real child process is killed (os._exit) at every publication point, for a flat path, a nested path in NEW folders and a nested path in an existing
    folder (finding A); then verify reports the state and recover makes it consistent."""
    DATA = b"netcdf-bytes" * 300
    EXPECT = {"after_part": False, "after_intent": False, "after_link": True, "after_manifest": True, "after_head": True}

    def interrupted(self, rel, point):
        self.ds.publish("keep.nc", chunks(b"established")); self.ds.publish("old/keep.nc", chunks(b"established too"))   # earlier records must survive everything
        self.assertEqual(self.child(rel, self.DATA, point), 9)
        return self.ds.verify()

    def finish(self, rel, expect_recorded):
        acts = self.ds.recover(); rep = self.ds.verify(unrecorded_glob="*.nc")
        self.assertTrue(rep["consistent"], rep); self.assertTrue(rep["checksum_verified"])
        recs = self.ds.current()[1]; self.assertEqual(rel in recs, expect_recorded); self.assertEqual(recs["keep.nc"]["path"], "keep.nc")
        if expect_recorded:
            self.assertEqual((self.data / rel).read_bytes(), self.DATA); self.assertEqual(os.stat(self.data / rel).st_nlink, 1)        # the staging name is gone
            self.assertEqual(recs[rel]["sha256"], hashlib.sha256(self.DATA).hexdigest()); self.assertEqual(recs[rel]["basis"], "computed_at_publication")
        else: self.assertFalse(os.path.lexists(self.data / rel))
        self.assertEqual(self.ds._stale_parts(), []); self.assertEqual(self.ds.intents(), {})
        gen = self.ds.current()[0]; self.assertEqual(self.ds.recover(), []); self.assertEqual(self.ds.current()[0], gen)     # idempotent: nothing more to do
        self.ds.publish("after.nc", chunks(b"later")); self.assertTrue(self.ds.verify()["checksum_verified"])               # publication works again
        return acts

    def test_every_point_and_path_shape(self):
        for shape, rel in SHAPES.items():
            for point in POINTS:
                with self.subTest(shape=shape, point=point):
                    self.tearDown(); self.setUp()
                    rep = self.interrupted(rel, point)
                    self.assertFalse(rep["consistent"], rep); self.assertFalse(rep["checksum_verified"]); self.assertTrue(rep["unresolved"])
                    if point == "after_part": self.assertEqual(len(rep["stale_temporary_files"]), 1); self.assertEqual(rep["interrupted_publications"], {})
                    else: self.assertEqual(list(rep["interrupted_publications"].values()), [rel])
                    self.assertEqual(rep["head_update_pending"], point == "after_manifest")
                    acts = self.finish(rel, self.EXPECT[point])
                    want = {"after_part": "quarantined temporary file staging/", "after_intent": f"not published (interrupted): {rel}", "after_link": f"completed: recorded {rel}",
                            "after_manifest": f"already recorded, file verified: removed intent for {rel}", "after_head": f"already recorded, file verified: removed intent for {rel}"}[point]
                    self.assertTrue(any(a.startswith(want) for a in acts), acts)
                    if point == "after_link": self.assertTrue(any(a.startswith("removed the staging name of a verified recorded file") for a in acts), acts)

    def test_killed_after_intent_quarantines_both(self):
        self.interrupted("new/month/file.nc", "after_intent"); self.finish("new/month/file.nc", False)
        self.assertEqual(len(self.quarantined()), 2)

    def test_file_changed_while_interrupted_is_quarantined_not_recorded(self):
        self.interrupted("new.nc", "after_link"); p = self.data / "new.nc"; os.chmod(p, 0o600); b = bytearray(p.read_bytes()); b[10] ^= 1; p.write_bytes(bytes(b))
        acts = self.ds.recover(); self.assertTrue(any(a.startswith("CORRUPT: new.nc") for a in acts), acts)
        self.assertNotIn("new.nc", self.ds.current()[1]); self.assertFalse(os.path.lexists(p))
        self.assertIn("new.nc", self.quarantined())                                                    # kept, not deleted
        self.assertTrue(self.ds.verify(unrecorded_glob="*.nc")["consistent"])

    def test_file_deleted_while_interrupted(self):
        self.interrupted("new.nc", "after_link"); os.unlink(self.data / "new.nc")
        for s in self.ds._stale_parts(): os.unlink(self.ds.meta / s)                                  # the staging name too: nothing of the new file is left
        acts = self.ds.recover(); self.assertIn("not published (interrupted): new.nc", acts); self.assertNotIn("new.nc", self.ds.current()[1])

    def test_corrupt_intent_stays_unresolved(self):
        """Round 2 (finding I): the old test expected complete consistency once the unreadable intent was moved away; that hid an unresolved publication.
        An unreadable intent is now kept, with its staging file, as an unresolved condition until a person resolves it (ReviewI_DamagedIntent has the full set)."""
        self.interrupted("new.nc", "after_intent"); ip = next(iter(self.ds.intents())); os.chmod(ip, 0o600); ip.write_text("{")
        acts = self.ds.recover(); self.assertEqual(len(acts), 1); self.assertTrue(acts[0].startswith("UNRESOLVED: intent intents/"), acts)
        self.assertEqual(list(self.ds.intents()), [ip]); self.assertEqual(len(self.ds._stale_parts()), 1)             # evidence stays where it was
        rep = self.ds.verify(); self.assertFalse(rep["consistent"]); self.assertFalse(rep["checksum_verified"]); self.assertIn("UNREADABLE", " ".join(rep["unresolved"]))
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("other.nc", chunks(b"x"))

    def test_publication_blocked_until_recovery(self):
        self.interrupted("new.nc", "after_intent")
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("new.nc", chunks(b"x"))
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("unrelated.nc", chunks(b"x"))
        self.ds.recover(); self.ds.publish("new.nc", chunks(self.DATA)); self.assertTrue(self.ds.verify()["consistent"])


def run_py(body, **kw):
    """Run `body` in a separate Python process (src on the path, `I` = the integrity module); returns the CompletedProcess."""
    code = f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\nfrom pgforecast import integrity as I\n" + textwrap.dedent(body)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, **kw)


class ReviewH_ConcurrentVerification(Base):
    """Finding H (round 2): a full verification must describe ONE state of the dataset. verify() holds the SHARED lock from reading the manifest to the last file
    check; publication, registration and recovery are refused (Busy, never waiting) meanwhile; verify raises Busy while a writer runs. Deterministic interleaving
    (the action runs at the first file check, after the manifest was read) and genuine concurrent processes."""
    def setUp(self):
        super().setUp(); self.ds.publish("a", chunks(b"aaaa"))

    def during_verify(self, action, **kw):
        """Run verify() (full, complete unless kw says otherwise) and `action()` once, right after the manifest was read; returns (report, action's result or exception)."""
        real = I.Dataset._file_state; seen = {}
        def wrapped(ds, rel, r, level):
            if "ran" not in seen:
                seen["ran"] = True
                try: seen["out"] = action()
                except BaseException as e: seen["out"] = e
            return real(ds, rel, r, level)
        with mock.patch.object(I.Dataset, "_file_state", wrapped): rep = self.ds.verify(**kw)
        self.assertIn("ran", seen); return rep, seen["out"]

    def test_publication_during_verification_is_refused_and_the_report_is_true(self):
        other = I.Dataset(self.data)                                                                 # a separate instance, as in the independent reproduction
        rep, out = self.during_verify(lambda: other.publish("b", chunks(b"bbbb")))
        self.assertIsInstance(out, I.Busy)
        self.assertEqual((rep["generation"], rep["checked"], rep["selection"], rep["lock"]), (1, 1, "complete", "shared"))
        self.assertTrue(rep["consistent"]); self.assertTrue(rep["checksum_verified"]); self.assertEqual(self.ds.current()[0], 1)      # the claim is true: nothing changed
        self.assertFalse(os.path.lexists(self.data / "b")); self.assertEqual(other._stale_parts(), []); self.assertEqual(other.intents(), {})   # nothing half-done either
        other.publish("b", chunks(b"bbbb")); rep = self.ds.verify()                                  # after the verification the writer proceeds, and the next report shows it
        self.assertEqual((rep["generation"], rep["checked"], rep["checksum_verified"]), (2, 2, True))

    def test_registration_recovery_and_lock_are_refused_during_verification(self):
        other = I.Dataset(self.data); (self.data / "r").write_bytes(b"rrrr")
        def attempts():
            out = {}
            for name, op in (("publish", lambda: other.publish("b", chunks(b"b"))), ("register", lambda: other.register_existing(["r"])), ("recover", other.recover),
                             ("lock", lambda: other.lock().__enter__())):
                try: op(); out[name] = "allowed"
                except I.Busy: out[name] = "Busy"
            out["writer_active"] = other.writer_active()
            return out
        rep, out = self.during_verify(attempts)
        self.assertEqual(out, {"publish": "Busy", "register": "Busy", "recover": "Busy", "lock": "Busy", "writer_active": False})       # shared locks are not writers
        self.assertTrue(rep["checksum_verified"]); self.assertEqual(self.ds.current()[0], 1); self.assertNotIn("r", self.ds.current()[1])

    def test_publication_by_another_process_during_verification(self):
        body = f"I.Dataset({str(self.data)!r}).publish('b', lambda fh: fh.write(b'bbbb'))"
        rep, out = self.during_verify(lambda: run_py(body))
        self.assertNotEqual(out.returncode, 0); self.assertIn("Busy", out.stderr)                    # a genuine second process was refused, not queued
        self.assertEqual((rep["generation"], rep["checksum_verified"]), (1, True)); self.assertEqual(self.ds.current()[0], 1)
        self.assertEqual(run_py(body).returncode, 0); self.assertEqual(self.ds.verify()["generation"], 2)   # and succeeds once verification is over

    def test_recovery_during_verification(self):
        self.assertEqual(self.child("b", b"bbbb", "after_link"), 9)                                  # an interrupted publication is pending
        other = I.Dataset(self.data)
        rep, out = self.during_verify(other.recover)
        self.assertIsInstance(out, I.Busy)
        self.assertEqual(rep["generation"], 1); self.assertFalse(rep["consistent"]); self.assertFalse(rep["checksum_verified"])      # a true snapshot of the unresolved state
        self.assertIn("interrupted publication: b", rep["unresolved"]); self.assertNotIn("b", self.ds.current()[1])
        self.assertIn("completed: recorded b", other.recover()); self.assertTrue(self.ds.verify()["checksum_verified"])
        rep, out = self.during_verify(lambda: run_py(f"I.Dataset({str(self.data)!r}).recover()"))      # recovery by another process, nothing left to do: still refused
        self.assertIn("Busy", out.stderr); self.assertTrue(rep["checksum_verified"])

    def test_verification_during_recovery(self):
        """verify raises Busy while recovery runs (deterministic: the verification attempt is made from inside recovery's first file hash)."""
        self.assertEqual(self.child("b", b"bbbb", "after_link"), 9)
        real = I.sha256_file; seen = {}
        def hooked(path, chunk=I.CHUNK):
            if "ran" not in seen:
                seen["ran"] = True
                try: I.Dataset(self.data).verify(); seen["out"] = "report"
                except I.Busy as e: seen["out"] = e
            return real(path, chunk)
        with mock.patch.object(I, "sha256_file", hooked): acts = self.ds.recover()
        self.assertIsInstance(seen["out"], I.Busy); self.assertIn("completed: recorded b", acts); self.assertTrue(self.ds.verify()["checksum_verified"])

    def test_verification_while_another_process_publishes(self):
        """A real second process holds the exclusive lock inside a slow publication: verify() raises Busy at once; verify(timeout=...) waits for it and then reports
        the new state completely (both files, generation 2)."""
        ready = self.tmp / "ready"
        child = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\nfrom pgforecast import integrity as I\n"
            f"import time\ndef slow(fh):\n    fh.write(b'bb'); open({str(ready)!r}, 'w').close(); time.sleep(1.5); fh.write(b'bb')\nI.Dataset({str(self.data)!r}).publish('b', slow)\n"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 20
            while not ready.exists() and time.monotonic() < deadline: time.sleep(0.02)
            self.assertTrue(ready.exists(), "the child never reached its publication")
            t = time.monotonic()
            with self.assertRaises(I.Busy): self.ds.verify()
            self.assertLess(time.monotonic() - t, 0.5)                                               # no waiting by default
            with self.assertRaises(I.Busy): self.ds.verify(I.ROUTINE)
            rep = self.ds.verify(timeout=30)                                                         # waits for the publication to finish
        finally: _, err = child.communicate(timeout=60)
        self.assertEqual(child.returncode, 0, err)
        self.assertEqual((rep["generation"], rep["checked"], rep["consistent"], rep["checksum_verified"]), (2, 2, True, True)); self.assertEqual(sorted(rep["files"]), ["a", "b"])

    def test_waiting_is_bounded_and_polls_without_deadlock(self):
        held, release = threading.Event(), threading.Event()
        def holder():
            with I.Dataset(self.data).lock(): held.set(); release.wait(30)
        th = threading.Thread(target=holder); th.start()
        try:
            self.assertTrue(held.wait(10))
            t = time.monotonic()
            with self.assertRaises(I.Busy): self.ds.verify(timeout=0.3)
            self.assertGreaterEqual(time.monotonic() - t, 0.3); self.assertLess(time.monotonic() - t, 5)     # waited about the timeout, no more
            threading.Timer(0.3, release.set).start()
            self.assertTrue(self.ds.verify(timeout=20)["checksum_verified"])                         # the holder let go meanwhile
        finally: release.set(); th.join(30)

    def test_verifications_share_the_lock(self):
        rep, out = self.during_verify(lambda: I.Dataset(self.data).verify())
        self.assertTrue(out["checksum_verified"]); self.assertTrue(rep["checksum_verified"])
        rep, out = self.during_verify(lambda: run_py(f"print(I.Dataset({str(self.data)!r}).verify()['checksum_verified'])"))
        self.assertEqual(out.stdout.strip(), "True")

    def test_partial_and_routine_verification_are_also_snapshots(self):
        other = I.Dataset(self.data)
        for kw in ({"only": ["a"]}, {"level": I.ROUTINE}, {"only": ["a"], "level": I.ROUTINE}):
            with self.subTest(**kw):
                rep, out = self.during_verify(lambda: other.publish("zz", chunks(b"z")), **kw)
                self.assertIsInstance(out, I.Busy); self.assertEqual(rep["lock"], "shared"); self.assertEqual(rep["generation"], 1)
                self.assertEqual(rep["selection"], "complete" if "only" not in kw else "partial")
        rep = self.ds.verify(only=["a"]); self.assertEqual((rep["selection"], rep["files_checksum_verified"], rep["checksum_verified"]), ("partial", True, False))   # legitimate partial use

    def test_lock_is_released_after_every_outcome(self):
        with self.assertRaises(ValueError): self.ds.verify("nonsense")
        with self.ds.lock(): pass
        os.rename(self.ds.meta / "manifest.000001.json", self.tmp / "g1")
        with self.assertRaises(I.IntegrityError): self.ds.verify()                                   # damaged history: raised, lock released
        os.rename(self.tmp / "g1", self.ds.meta / "manifest.000001.json")
        with self.ds.lock(): pass
        with mock.patch.object(I.Dataset, "_file_state", side_effect=OSError("disk error")):
            with self.assertRaises(OSError): self.ds.verify()                                         # an error inside the checks: lock released too
        with self.ds.lock(): pass
        self.assertTrue(self.ds.verify()["checksum_verified"])

    def test_new_dataset_has_nothing_to_lock_and_nothing_is_created(self):
        fresh = self.tmp / "fresh"; fresh.mkdir(); ds = I.Dataset(fresh); rep = ds.verify()
        self.assertTrue(rep["lock"].startswith("not needed")); self.assertEqual((rep["generation"], rep["consistent"], rep["checksum_verified"]), (0, True, False))
        self.assertEqual(list(fresh.iterdir()), [])                                                  # verification stays read-only for a dataset that does not exist yet

    def test_dataset_created_during_verification_is_never_claimed_complete_without_the_lock(self):
        """Round 3 (finding H2): verify() starts on a dataset with no metadata folder (lock 'not needed'); a writer creates it and publishes a right after that first
        look, and b is published during the file checks. The first pass is discarded and verification runs again under the shared lock: the report is a true snapshot."""
        fresh = self.tmp / "race"; fresh.mkdir(); ds, other = I.Dataset(fresh), I.Dataset(fresh); seen = {"passes": 0}
        real_check, real_state = I.Dataset._check_roots, I.Dataset._file_state
        def check(self_, create=True):
            r = real_check(self_, create)
            if self_ is ds and create is False and not r and "a" not in seen: seen["a"] = True; other.publish("a", chunks(b"aaaa"))
            return r
        def state(self_, rel, rec, level):
            seen["passes"] += 1
            if "b" not in seen:
                seen["b"] = True
                try: other.publish("b", chunks(b"bbbb")); seen["bres"] = "published"
                except I.Busy: seen["bres"] = "Busy"
            return real_state(self_, rel, rec, level)
        with mock.patch.object(I.Dataset, "_check_roots", check), mock.patch.object(I.Dataset, "_file_state", state): rep = ds.verify()
        self.assertEqual(seen["bres"], "published")                                                  # the first (unlocked) pass really was interleaved...
        now = I.Dataset(fresh).current()[0]; self.assertEqual(now, 2)
        self.assertEqual((rep["lock"], rep["generation"], rep["checked"], rep["checksum_verified"]), ("shared", 2, 2, True))   # ...and its report was discarded
        self.assertGreaterEqual(seen["passes"], 3)                                                   # one file in pass 1, both files in pass 2

    def test_genuinely_empty_dataset_stays_unlocked_and_unclaimed(self):
        fresh = self.tmp / "empty"; fresh.mkdir(); rep = I.Dataset(fresh).verify()
        self.assertTrue(rep["lock"].startswith("not needed")); self.assertEqual((rep["generation"], rep["checksum_verified"]), (0, False)); self.assertEqual(list(fresh.iterdir()), [])

    def test_verify_creates_at_most_the_empty_lock_file(self):
        os.unlink(self.ds.meta / "lock"); before = sorted(str(p) for p in self.ds.meta.rglob("*"))
        rep = self.ds.verify(); after = sorted(str(p) for p in self.ds.meta.rglob("*"))
        self.assertEqual(set(after) - set(before), {str(self.ds.meta / "lock")}); self.assertEqual(set(before) - set(after), set())
        self.assertEqual((rep["lock"], os.stat(self.ds.meta / "lock").st_size), ("shared", 0)); self.assertTrue(rep["checksum_verified"])

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_without_a_usable_lock_the_claims_are_withheld(self):
        os.unlink(self.ds.meta / "lock"); os.chmod(self.ds.meta, 0o555)                              # read-only media: the lock file cannot be created
        try: rep = self.ds.verify()
        finally: os.chmod(self.ds.meta, 0o755)
        self.assertTrue(rep["lock"].startswith("UNAVAILABLE")); self.assertEqual(rep["files"], {"a": "ok"}); self.assertTrue(rep["files_checksum_verified"])
        self.assertFalse(rep["consistent"]); self.assertFalse(rep["checksum_verified"])              # no snapshot guarantee: no consistency or completeness claim
        self.assertFalse(os.path.lexists(self.ds.meta / "lock"))

    def test_report_has_no_stale_writer_flag_and_stays_deterministic(self):
        rep = self.ds.verify(); self.assertNotIn("writer_active", rep)
        self.assertEqual(json.dumps(rep, sort_keys=True), json.dumps(I.Dataset(self.data).verify(), sort_keys=True))


class ReviewI_DamagedIntent(Base):
    """Finding I (round 2): an unreadable publication intent must never become a resolved publication. recover() keeps it (with its staging files) as an unresolved
    condition: repeated recoveries and restarts report it unchanged, publication and registration are refused, no destination or checksum is guessed, no data file
    is touched. A person resolves it (design/data_foundation.md G6): restore the intent, or quarantine it by hand and decide about the final file."""
    DATA = b"b-bytes" * 100

    def setUp(self):
        super().setUp(); self.ds.publish("a", chunks(b"aaaa"))

    def damaged(self, point, how="truncate"):
        """a published; b killed at `point`; b's intent damaged. Returns (intent path, original intent bytes)."""
        self.assertEqual(self.child("b", self.DATA, point), 9)
        ip = next(iter(self.ds.intents())); good = ip.read_bytes(); os.chmod(ip, 0o600)
        if how == "truncate": ip.write_text("{")
        elif how == "empty": ip.write_bytes(b"")
        elif how == "binary": ip.write_bytes(os.urandom(64))
        elif how == "seal": d = json.loads(good); d["record"]["bytes"] += 1; ip.write_bytes(I.canonical(d))                   # valid JSON, seal no longer matches
        elif how == "schema": d = json.loads(good); d["schema"] = "something.else"; ip.write_bytes(I.canonical(d))
        elif how == "directory": os.unlink(ip); os.mkdir(ip)
        elif how == "link": os.unlink(ip); (self.tmp / "elsewhere").write_bytes(good); os.symlink(self.tmp / "elsewhere", ip)
        return ip, good

    def assert_unresolved(self, ip, rel="b", final_exists=True):
        for _ in range(3):                                                                           # repeated recovery: same answer, same state, nothing consumed
            acts = self.ds.recover(); self.assertEqual(len(acts), 1, acts); self.assertTrue(acts[0].startswith("UNRESOLVED: intent intents/"), acts)
            self.assertIn("G6", acts[0]); self.assertIn("nothing is guessed", acts[0])
        self.assertTrue(os.path.lexists(ip)); self.assertEqual(len(self.ds._stale_parts()), 1)       # the evidence is exactly where it was
        self.assertNotIn(rel, self.ds.current()[1]); self.assertEqual(os.path.lexists(self.data / rel), final_exists)
        rep = self.ds.verify(); self.assertFalse(rep["consistent"]); self.assertFalse(rep["checksum_verified"]); self.assertEqual(rep["generation"], 1)
        self.assertTrue(any(u.startswith("UNREADABLE publication intent") for u in rep["unresolved"]), rep["unresolved"])
        self.assertEqual(list(rep["interrupted_publications"].values())[0][:11], "UNREADABLE:")
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.publish("c", chunks(b"cccc"))      # no new publication
        (self.data / "r").write_bytes(b"rrrr")
        with self.assertRaisesRegex(I.IntegrityError, "recover"): self.ds.register_existing(["r"])         # no registration of anything
        self.assertNotIn("r", self.ds.current()[1]); os.unlink(self.data / "r")

    def test_damaged_after_final_file_publication(self):
        """ChatGPT's reproduction: a published; b killed at after_link; its intent corrupted; recover(); then b is changed and registered as a new baseline."""
        ip, _ = self.damaged("after_link"); before = os.stat(self.data / "b"); self.assert_unresolved(ip)
        self.assertIn("b", self.ds.verify(unrecorded_glob="*")["unrecorded_files"])                  # the diagnostic route to the file the intent belonged to
        os.chmod(self.data / "b", 0o600); (self.data / "b").write_bytes(b"CHANGED AFTERWARDS")
        with self.assertRaises(I.IntegrityError): self.ds.register_existing(["b"])                   # the changed file does NOT become a baseline
        self.assertNotIn("b", self.ds.current()[1]); self.assertEqual(self.ds.current()[0], 1)
        os.stat(self.data / "b"); self.assertEqual(before.st_ino, os.stat(self.data / "b").st_ino)

    def test_damaged_before_final_file_publication(self):
        ip, _ = self.damaged("after_intent"); self.assert_unresolved(ip, final_exists=False)

    def test_damaged_after_the_record_was_written(self):
        for point in ("after_manifest", "after_head"):
            with self.subTest(point=point):
                self.tearDown(); self.setUp(); ip, _ = self.damaged(point)
                for _ in range(2):
                    acts = self.ds.recover(); self.assertTrue(any(a.startswith("UNRESOLVED: intent") for a in acts), acts)
                self.assertTrue(os.path.lexists(ip)); rep = self.ds.verify()
                self.assertFalse(rep["consistent"]); self.assertFalse(rep["checksum_verified"]); self.assertIn("b", self.ds.current()[1])   # the record exists; the unreadable intent is still reported
                with self.assertRaises(I.IntegrityError): self.ds.publish("c", chunks(b"c"))

    def test_every_kind_of_damage_is_unresolved_never_resolved(self):
        for how in ("truncate", "empty", "binary", "seal", "schema", "directory", "link"):
            with self.subTest(how=how):
                self.tearDown(); self.setUp(); ip, _ = self.damaged("after_link", how); self.assert_unresolved(ip)

    def test_nothing_is_guessed_or_changed(self):
        ip, _ = self.damaged("after_link"); b = self.data / "b"; st = os.stat(b); content = b.read_bytes(); intent = ip.read_bytes(); gens = self.ds.current()[0]
        staged = {x: (x.read_bytes(), os.stat(x).st_ino) for x in (self.ds.meta / "staging").iterdir()}
        for _ in range(3): self.ds.recover()
        st2 = os.stat(b); self.assertEqual((st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_nlink), (st2.st_ino, st2.st_mode, st2.st_size, st2.st_mtime_ns, st2.st_nlink))
        self.assertEqual(b.read_bytes(), content); self.assertEqual(ip.read_bytes(), intent); self.assertEqual(self.ds.current()[0], gens)         # no generation, no record
        self.assertEqual({x: (x.read_bytes(), os.stat(x).st_ino) for x in (self.ds.meta / "staging").iterdir()}, staged)
        self.assertEqual(list((self.ds.meta / "quarantine").iterdir()), [])                           # nothing moved away: the evidence is in place, not in a pile

    def test_survives_a_restart(self):
        ip, _ = self.damaged("after_link"); first = self.ds.recover()
        r = run_py(f"ds = I.Dataset({str(self.data)!r}); print('\\n'.join(ds.recover())); print(ds.verify()['checksum_verified'])")      # a new process knows nothing
        self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(r.stdout.strip().splitlines(), [*first, "False"])
        p = run_py(f"I.Dataset({str(self.data)!r}).publish('c', lambda fh: fh.write(b'c'))"); self.assertNotEqual(p.returncode, 0); self.assertIn("IntegrityError", p.stderr)
        self.assertFalse(os.path.lexists(self.data / "c"))

    def test_other_files_in_the_data_folders_are_not_scanned_or_touched(self):
        (self.data / "sub").mkdir(); foreign = [self.data / ".x.nc.abc.part", self.data / "sub" / ".y.part", self.data / "z.part", self.data / "sub" / "provider.nc"]
        for f in foreign: f.write_bytes(b"someone else's")
        ip, _ = self.damaged("after_link"); acts = self.ds.recover()
        self.assertEqual(len(acts), 1); self.assertTrue(all(f.read_bytes() == b"someone else's" for f in foreign))
        self.assertTrue(all("sub" not in a and "provider" not in a for a in acts))

    def test_restoring_the_intent_resolves_it_normally(self):
        for point, expect in (("after_link", "completed: recorded b"), ("after_intent", "not published (interrupted): b")):
            with self.subTest(point=point):
                self.tearDown(); self.setUp(); ip, good = self.damaged(point); self.ds.recover()
                os.unlink(ip); ip.write_bytes(good)                                                  # valid recovery evidence put back (a backup copy, say)
                acts = self.ds.recover(); self.assertIn(expect, acts); self.assertFalse(any("UNRESOLVED" in a for a in acts))
                self.assertEqual(self.ds.recover(), []); rep = self.ds.verify(unrecorded_glob="*")
                self.assertTrue(rep["consistent"], rep); self.assertTrue(rep["checksum_verified"])
                if point == "after_link": self.assertEqual(self.ds.current()[1]["b"]["sha256"], hashlib.sha256(self.DATA).hexdigest())
                self.ds.publish("c", chunks(b"cccc"))

    def test_restoring_a_different_intent_cannot_adopt_a_file(self):
        """Evidence must match the file: a valid intent whose checksum is not b's gets b quarantined as CORRUPT, never recorded."""
        ip, good = self.damaged("after_link"); self.ds.recover(); d = json.loads(good)
        d["record"]["sha256"] = "1" * 64; body = {k: v for k, v in d.items() if k not in ("schema", "schema_version", "body_sha256")}
        d["body_sha256"] = hashlib.sha256(I.canonical(body)).hexdigest(); os.unlink(ip); ip.write_bytes(I.canonical(d))
        acts = self.ds.recover(); self.assertTrue(any(a.startswith("CORRUPT: b") for a in acts), acts); self.assertNotIn("b", self.ds.current()[1])

    def test_manual_resolution_discard(self):
        """Documented procedure, branch 1: list the unrecorded files, quarantine the damaged intent and its staging file by hand, remove the unwanted final file."""
        ip, _ = self.damaged("after_link"); self.ds.recover()
        self.assertEqual(self.ds.verify(unrecorded_glob="*")["unrecorded_files"], ["b"])
        q = self.ds.meta / "quarantine" / "manual_resolution"; q.mkdir()
        os.rename(ip, q / ip.name)
        for x in list((self.ds.meta / "staging").iterdir()): os.rename(x, q / x.name)
        self.assertNotIn("UNREADABLE", " ".join(self.ds.verify()["unresolved"]))
        self.assertFalse(self.ds.verify(unrecorded_glob="*")["consistent"])                          # the unrecorded b is still reported until the person decides
        os.chmod(self.data / "b", 0o600); os.unlink(self.data / "b")
        rep = self.ds.verify(unrecorded_glob="*"); self.assertTrue(rep["consistent"]); self.assertTrue(rep["checksum_verified"])
        self.ds.publish("b", chunks(self.DATA)); self.assertTrue(self.ds.verify()["checksum_verified"])

    def test_manual_resolution_register(self):
        """Documented procedure, branch 2: the person judges the file wanted and registers it deliberately; the basis says it proves nothing about the original."""
        ip, _ = self.damaged("after_link"); self.ds.recover(); q = self.ds.meta / "quarantine" / "manual_resolution"; q.mkdir()
        os.rename(ip, q / ip.name)
        for x in list((self.ds.meta / "staging").iterdir()): os.rename(x, q / x.name)
        r = self.ds.register_existing(["b"], note="resolved by hand after an unreadable intent")["b"]
        self.assertEqual((r["basis"], r["sha256"]), ("established_on_existing_file", hashlib.sha256(self.DATA).hexdigest()))
        self.assertTrue(self.ds.verify(unrecorded_glob="*")["checksum_verified"])


@unittest.skipUnless(MANIFEST35.exists(), "TODO 35 manifest not present")
class RealSamples(unittest.TestCase):
    """A few TODO 35 samples registered IN PLACE (the metadata folder is temporary; the sample files are never written) and fully verified."""
    IDS = ("bom_dwo_3027_202604", "barra_bright_tas_202402", "openmeteo_single_2026-06-11", "forecast_archive_2026-11-25T0110Z")

    def test_register_and_verify_in_place(self):
        sys.path.insert(0, str(ROOT / "scripts")); import verify_test_samples as V
        man = {s["id"]: s for s in json.loads(MANIFEST35.read_text())["samples"]}; sel = [man[i] for i in self.IDS if i in man]
        sel = [s for s in sel if (ROOT / s["path"]).exists()]
        if not sel: self.skipTest("sample files not present")
        before = {s["path"]: os.stat(ROOT / s["path"]) for s in sel}
        with tempfile.TemporaryDirectory() as meta:
            ds = I.Dataset(ROOT, meta_dir=Path(os.path.realpath(meta)) / "integrity"); recs = ds.register_existing([s["path"] for s in sel], note="TODO 43 test")
            for s in sel:
                self.assertEqual((recs[s["path"]]["sha256"], recs[s["path"]]["bytes"]), (s["sha256"], s["size_bytes"]))        # equals the TODO 35 baseline
                self.assertEqual(I.sha256_file(ROOT / s["path"]), V.sha256_file(ROOT / s["path"]))                              # same algorithm as the TODO 35 verifier
            rep = ds.verify(); self.assertTrue(rep["checksum_verified"]); self.assertEqual(set(rep["files"].values()), {"ok"})
        for s in sel:
            a, b = before[s["path"]], os.stat(ROOT / s["path"])
            self.assertEqual((a.st_size, a.st_mtime_ns, a.st_mode, a.st_ino, a.st_nlink), (b.st_size, b.st_mtime_ns, b.st_mode, b.st_ino, b.st_nlink))


if __name__ == "__main__":
    unittest.main()
