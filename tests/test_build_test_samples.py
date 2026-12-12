"""Safety tests for the historical test sample BUILDER (TODO 35, independent review round 1: findings A, B, C): scripts/build_test_samples.py.
Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_build_test_samples
No network. Synthetic fixtures only: a fake repository, fake sources and fake approved directories are made inside evaluations/todo35/test_tmp/ (Git-ignored) and the builder's
module paths are pointed at them, so no real scientific dataset is written. The only real files touched are read-only checks that the real manifest and the seven real frozen
samples cannot be regenerated (their checksums are compared before and after; the tests SKIP when those local files are absent)."""
import hashlib, importlib.util, json, os, shutil, signal, sqlite3, stat, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
BUILDER = ROOT / "scripts" / "build_test_samples.py"
spec = importlib.util.spec_from_file_location("build_test_samples", BUILDER)
B = importlib.util.module_from_spec(spec); sys.modules["build_test_samples"] = B; spec.loader.exec_module(B)
TMP_BASE = ROOT / "evaluations" / "todo35" / "test_tmp"
REAL_MANIFEST = ROOT / "tests" / "samples" / "historical_v1" / "manifest.json"
REAL_FROZEN = ROOT / "data" / "test_samples" / "historical_v1"


def safe_tmp():
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(dir=TMP_BASE))
    assert os.path.commonpath([os.path.realpath(d), os.path.realpath(ROOT / "evaluations")]) == os.path.realpath(ROOT / "evaluations")
    return d


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def tree(d):
    """Every file under d with size and checksum (symlinks listed, not followed)."""
    out = {}
    for p in sorted(Path(d).rglob("*")):
        rel = str(p.relative_to(d))
        out[rel] = ("link", os.readlink(p)) if p.is_symlink() else ("dir",) if p.is_dir() else (p.stat().st_size, sha(p))
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = safe_tmp(); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = self.tmp / "approved"; self.base.mkdir()                       # stands for evaluations/todo35 or data/test_samples
        self.outside = self.tmp / "outside"; self.outside.mkdir()                  # prohibited destinations live here
        self.victim = self.outside / "victim.txt"; self.victim.write_text("ORIGINAL"); self.victim_before = (sha(self.victim), self.victim.stat().st_mtime_ns)
        patcher = mock.patch.object(B, "git_ignored", lambda p: True); patcher.start(); self.addCleanup(patcher.stop)

    def assertVictimUntouched(self):
        self.assertEqual((sha(self.victim), self.victim.stat().st_mtime_ns), self.victim_before)
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["victim.txt"], "nothing new appeared outside the approved directory")

    def refused(self, fn, *a, **k):
        with self.assertRaises(B.UnsafeDestination):
            fn(*a, **k)


class PublishNew(Base):
    """The one function every write goes through."""

    def test_creates_a_plain_single_link_file_and_leaves_no_temporary_file(self):
        d = B.publish_new(self.base / "a.json", self.base, B.write_text_to("hello"))
        self.assertEqual(d.read_text(), "hello"); st = os.lstat(d); self.assertTrue(stat.S_ISREG(st.st_mode)); self.assertEqual(st.st_nlink, 1)
        self.assertEqual([p.name for p in self.base.iterdir()], ["a.json"])

    def test_never_overwrites_an_existing_file(self):
        (self.base / "a.json").write_text("KEEP"); self.refused(B.publish_new, self.base / "a.json", self.base, B.write_text_to("new"))
        self.assertEqual((self.base / "a.json").read_text(), "KEEP"); self.assertEqual([p.name for p in self.base.iterdir()], ["a.json"])

    def test_absolute_destination_outside_the_approved_directory(self):
        self.refused(B.publish_new, self.outside / "new.json", self.base, B.write_text_to("x")); self.assertVictimUntouched()
        self.refused(B.publish_new, self.victim, self.base, B.write_text_to("x")); self.assertVictimUntouched()

    def test_directory_traversal(self):
        for dest in (f"{self.base}/../outside/new.json", f"{self.base}/../outside/victim.txt", f"{self.base}/sub/../../outside/new.json"):
            with self.subTest(dest=dest):
                self.refused(B.publish_new, dest, self.base, B.write_text_to("x")); self.assertVictimUntouched()
        rel = os.path.relpath(self.victim)                                           # relative to the working directory: resolves outside
        self.refused(B.publish_new, rel, self.base, B.write_text_to("x")); self.assertVictimUntouched()

    def test_symbolic_link_directory_escape(self):
        os.symlink(self.outside, self.base / "link")
        self.refused(B.publish_new, self.base / "link" / "new.json", self.base, B.write_text_to("x")); self.assertVictimUntouched()
        self.refused(B.publish_new, self.base / "link" / "victim.txt", self.base, B.write_text_to("x")); self.assertVictimUntouched()
        self.refused(B.publish_new, self.base / "link" / "deeper" / "new.json", self.base, B.write_text_to("x"), create_parents=True); self.assertVictimUntouched()

    def test_symbolic_link_directory_inside_the_approved_directory_is_refused_too(self):
        (self.base / "real").mkdir(); os.symlink(self.base / "real", self.base / "alias")
        self.refused(B.publish_new, self.base / "alias" / "new.json", self.base, B.write_text_to("x")); self.assertEqual(list((self.base / "real").iterdir()), [])

    def test_symbolic_link_as_the_destination_file(self):
        os.symlink(self.victim, self.base / "l.json"); self.refused(B.publish_new, self.base / "l.json", self.base, B.write_text_to("x")); self.assertVictimUntouched()
        os.symlink(self.outside / "not_yet.json", self.base / "dangling.json")                      # a dangling link would let a plain open() create the target
        self.refused(B.publish_new, self.base / "dangling.json", self.base, B.write_text_to("x")); self.assertVictimUntouched()

    def test_hard_link_destination_cannot_modify_the_original(self):
        os.link(self.victim, self.base / "h.json")
        self.refused(B.publish_new, self.base / "h.json", self.base, B.write_text_to("CHANGED")); self.assertVictimUntouched()
        self.assertEqual(self.victim.read_text(), "ORIGINAL")

    def test_missing_parent_directories_are_not_created_unless_asked(self):
        self.refused(B.publish_new, self.base / "newdir" / "a.json", self.base, B.write_text_to("x")); self.assertFalse((self.base / "newdir").exists())
        B.publish_new(self.base / "newdir" / "a.json", self.base, B.write_text_to("x"), create_parents=True); self.assertTrue((self.base / "newdir" / "a.json").is_file())

    def test_a_file_is_not_a_directory_component(self):
        (self.base / "f").write_text("x"); self.refused(B.publish_new, self.base / "f" / "a.json", self.base, B.write_text_to("x"))

    def test_approved_directory_that_is_a_symbolic_link_is_refused_even_when_the_destination_uses_the_real_path(self):
        """Round 2 R1: the base itself, or any parent between it and the repository root, may be a link; resolving it first would hide that."""
        real = self.tmp / "real_approved"; real.mkdir(); link = self.tmp / "link_approved"; os.symlink(real, link)
        for base, dest in ((link, link / "n.json"), (link, real / "n.json"), (link, self.outside / "n.json")):
            with self.subTest(base=str(base), dest=str(dest)):
                self.refused(B.publish_new, dest, base, B.write_text_to("x")); self.assertVictimUntouched(); self.assertEqual(list(real.iterdir()), [])
        os.symlink(self.outside, self.tmp / "linkparent"); (self.outside / "approved").mkdir()                      # a parent of the base is a link
        for dest in (self.tmp / "linkparent" / "approved" / "n.json", self.outside / "approved" / "n.json"):
            with self.subTest(dest=str(dest)):
                self.refused(B.publish_new, dest, self.tmp / "linkparent" / "approved", B.write_text_to("x"), create_parents=True)
                self.assertEqual(list((self.outside / "approved").iterdir()), []); self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["approved", "victim.txt"])
        os.symlink(self.tmp / "nowhere", self.tmp / "dangling")                                                      # dangling link as base
        self.refused(B.publish_new, self.tmp / "dangling" / "n.json", self.tmp / "dangling", B.write_text_to("x"), create_parents=True); self.assertFalse((self.tmp / "nowhere").exists())

    def test_the_approved_directory_must_exist_be_real_and_lie_inside_the_repository(self):
        for base in (self.tmp / "missing", ROOT.parent, Path("/tmp"), "relative/base", f"{self.base}/../approved"):
            with self.subTest(base=str(base)):
                self.refused(B.publish_new, self.base / "n.json", base, B.write_text_to("x"), create_parents=True)
        self.assertEqual(list(self.base.iterdir()), []); self.assertFalse((self.tmp / "missing").exists())
        (self.base / "f").write_text("x"); self.refused(B.publish_new, self.base / "f" / "n.json", self.base / "f", B.write_text_to("x"))   # base is a file

    def test_valid_destination_under_a_real_approved_directory_still_works(self):
        d = B.publish_new(self.base / "sub" / "n.json", self.base, B.write_text_to("ok"), create_parents=True); self.assertEqual(d.read_text(), "ok"); self.assertEqual(os.lstat(d).st_nlink, 1)

    def test_the_approved_directory_must_be_git_ignored(self):
        with mock.patch.object(B, "git_ignored", lambda p: False):
            self.refused(B.publish_new, self.base / "a.json", self.base, B.write_text_to("x"))
        self.assertEqual(list(self.base.iterdir()), [])

    def test_failed_write_publishes_nothing_and_removes_the_temporary_file(self):
        def boom(tmp):
            Path(tmp).write_bytes(b"partial"); raise RuntimeError("disk full")
        with self.assertRaises(RuntimeError):
            B.publish_new(self.base / "a.json", self.base, boom)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_killed_writer_leaves_no_file_under_the_final_name(self):
        dest = self.base / "a.json"
        code = ("import importlib.util, sys, os, signal\n"
                f"spec=importlib.util.spec_from_file_location('b', r'{BUILDER}'); B=importlib.util.module_from_spec(spec); sys.modules['b']=B; spec.loader.exec_module(B)\n"
                "B.git_ignored=lambda p: True\n"
                "def w(tmp):\n    open(tmp,'wb').write(b'partial'); os.kill(os.getpid(), signal.SIGKILL)\n"
                f"B.publish_new(r'{dest}', r'{self.base}', w)\n")
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True); self.assertEqual(r.returncode, -signal.SIGKILL)
        self.assertFalse(os.path.lexists(dest)); left = [p.name for p in self.base.iterdir()]; self.assertEqual(len(left), 1); self.assertTrue(left[0].startswith(".tmp-"))
        B.publish_new(dest, self.base, B.write_text_to("complete")); self.assertEqual(dest.read_text(), "complete")      # the leftover does not block, and is not a sample

    def test_sqlite_side_files_are_cleaned_up(self):
        def w(tmp):
            c = sqlite3.connect(tmp); c.execute("pragma journal_mode=wal"); c.execute("create table t(x)"); c.execute("insert into t values (1)"); c.commit(); c.close()
        B.publish_new(self.base / "a.sqlite", self.base, w)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["a.sqlite"])

    def test_safe_dir_rejects_dotdot_relative_and_nul(self):
        for bad in ("relative/dir", f"{self.base}/../x", f"{self.base}/a\x00b"):
            with self.subTest(bad=bad):
                self.refused(B.safe_dir, bad, self.base)


class Ledger(Base):
    """Finding A: the ledger command wrote wherever it was told."""

    def setUp(self):
        super().setUp()
        self.fake = self.tmp / "repo"; (self.fake / "data").mkdir(parents=True); (self.fake / "data" / "f1.csv").write_text("a,b\n1,2\n")
        for patcher in (mock.patch.object(B, "REPO", self.fake), mock.patch.object(B, "referenced_paths", lambda: ["data/f1.csv", "data/missing.csv"])):
            patcher.start(); self.addCleanup(patcher.stop)

    def test_writes_inside_the_approved_directory_only_and_reads_the_originals_unchanged(self):
        before = tree(self.fake); out = self.base / "ledger.json"; B.cmd_ledger(out, base=self.base)
        led = json.loads(out.read_text()); self.assertEqual(led["data/f1.csv"]["sha256"], sha(self.fake / "data" / "f1.csv")); self.assertIsNone(led["data/missing.csv"])
        self.assertEqual(before, tree(self.fake))

    def test_prohibited_destinations_are_refused_and_stay_unchanged(self):
        os.symlink(self.outside, self.base / "link"); os.symlink(self.victim, self.base / "l.json"); os.link(self.victim, self.base / "h.json")
        for dest in (self.victim, self.outside / "new.json", f"{self.base}/../outside/victim.txt", f"{self.base}/../outside/new.json", self.base / "link" / "new.json",
                     self.base / "link" / "victim.txt", self.base / "l.json", self.base / "h.json", os.path.relpath(self.victim), "ledger.json", self.fake / "data" / "f1.csv"):
            with self.subTest(dest=str(dest)):
                self.refused(B.cmd_ledger, dest, base=self.base); self.assertVictimUntouched()
        self.assertEqual((self.fake / "data" / "f1.csv").read_text(), "a,b\n1,2\n")

    def test_existing_ledger_is_never_overwritten(self):
        out = self.base / "ledger.json"; B.cmd_ledger(out, base=self.base); first = sha(out)
        (self.fake / "data" / "f1.csv").write_text("changed")
        self.refused(B.cmd_ledger, out, base=self.base); self.assertEqual(sha(out), first)

    def test_command_line_refuses_unapproved_destinations_with_exit_status_2(self):
        """Real builder, real approved directory (evaluations/todo35): destinations outside it are refused before any hashing, and nothing is created."""
        nowhere = [ROOT / "scripts" / "round1_must_not_exist.json", ROOT.parent / "round1_must_not_exist.json", ROOT / "evaluations" / "round1_must_not_exist.json",
                   ROOT / "tests" / "round1_must_not_exist.json", f"{ROOT}/evaluations/todo35/../round1_must_not_exist.json"]
        for dest in [*nowhere, self.victim]:
            with self.subTest(dest=str(dest)):
                r = subprocess.run([sys.executable, str(BUILDER), "ledger", str(dest)], capture_output=True, text=True, cwd=self.outside)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertIn("REFUSED", r.stderr); self.assertNotIn("Traceback", r.stderr); self.assertVictimUntouched()
        self.assertFalse(any(os.path.lexists(os.path.normpath(str(d))) for d in nowhere))


class FreezeFixture(Base):
    """A fake repository with one source for each of the four freezing methods."""

    def setUp(self):
        super().setUp()
        self.fake = self.tmp / "repo"; (self.fake / "data" / "ffwx" / "historic").mkdir(parents=True); (self.fake / "observations").mkdir()
        self.csvsrc = self.fake / "data" / "ffwx" / "historic" / "m.csv"
        self.csvsrc.write_text("id,time,TimeUTC\n1,2024-02-27 10:00:00,x\n2,2024-02-28 10:00:00,x\n3,2024-02-29 10:00:00,x\n4,2024-03-02 10:00:00,x\n")
        self.copysrc = self.fake / "data" / "ffwx" / "mystic.csv"; self.copysrc.write_text("time_utc,v\n2026-11-01T00:00,1\n")
        (self.fake / "observations" / "a.csv").write_text("t,v\n1,2\n")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        for cmd in (["init", "-q"], ["add", "observations/a.csv"], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", str(self.fake), *cmd], check=True, capture_output=True, env=env)
        c = sqlite3.connect(self.fake / "data" / "forecast.sqlite")
        c.execute("CREATE TABLE site (name text)"); c.execute("CREATE TABLE point (point_key text, name text)"); c.execute("CREATE TABLE fc (point_key text, time_utc text, v real)")
        c.execute("CREATE TABLE fetch_log (point_key text, start_date text, end_date text)"); c.execute("insert into site values ('s')")
        c.execute("insert into point values ('mystic_launch','m')"); c.execute("insert into fc values ('mystic_launch','2026-04-05T01:00',1.0)")
        c.execute("insert into fc values ('mystic_launch','2026-05-05T01:00',2.0)"); c.execute("insert into fetch_log values ('mystic_launch','2026-04-01','2026-04-30')"); c.commit(); c.close()
        self.scratch = self.base / "scratch"; self.scratch.mkdir(); self.frozen = self.base / "historical_v1"
        for patcher in (mock.patch.object(B, "REPO", self.fake), mock.patch.object(B, "SCRATCH", self.scratch), mock.patch.object(B, "EVAL_ROOT", self.base)):
            patcher.start(); self.addCleanup(patcher.stop)
        d = "data/test_samples/historical_v1/"
        mk = lambda id, name, **fr: dict(id=id, path=d + name, storage="frozen", freeze=fr)
        self.specs = [mk("blob", "a.csv", method="git_blob", repo_path="observations/a.csv"), mk("copy", "mystic_copy.csv", method="copy_checked", source="data/ffwx/mystic.csv"),
                      mk("excerpt", "excerpt.csv", method="csv_excerpt", source="data/ffwx/historic/m.csv", first_local_date="2024-02-28", last_local_date="2024-03-01"),
                      mk("sub", "sub.sqlite", method="sqlite_subset", source="data/forecast.sqlite")]
        self.sources = [self.csvsrc, self.copysrc, self.fake / "observations" / "a.csv", self.fake / "data" / "forecast.sqlite"]
        self.src_before = {str(p): (sha(p), p.stat().st_mtime_ns, p.stat().st_nlink) for p in self.sources}

    def freeze(self, **k):
        return B.cmd_freeze(self.specs, self.frozen, self.base, **k)

    def assertSourcesUntouched(self):
        self.assertEqual(self.src_before, {str(p): (sha(p), p.stat().st_mtime_ns, p.stat().st_nlink) for p in self.sources})


class Freeze(FreezeFixture):
    """Finding B: the frozen-sample writers followed links and could overwrite."""

    def test_freezes_all_four_kinds_as_plain_new_files_and_leaves_the_sources_alone(self):
        self.freeze()
        self.assertEqual(sorted(p.name for p in self.frozen.iterdir()), ["a.csv", "excerpt.csv", "freeze_record.json", "mystic_copy.csv", "sub.sqlite"])
        for p in self.frozen.iterdir():
            st = os.lstat(p); self.assertTrue(stat.S_ISREG(st.st_mode)); self.assertEqual(st.st_nlink, 1)
            for s in self.sources:
                self.assertFalse(os.path.samefile(p, s))
        self.assertEqual((self.frozen / "excerpt.csv").read_text().count("\n"), 3)                      # header + two rows
        rec = json.loads((self.frozen / "freeze_record.json").read_text()); self.assertEqual(sorted(rec), ["blob", "copy", "excerpt", "sub"])
        c = sqlite3.connect(self.frozen / "sub.sqlite"); self.assertEqual(c.execute("select count(*) from fc").fetchone()[0], 1); c.close()          # only the 2026-04-05 row is in the selected days
        self.assertEqual(os.listdir(self.scratch), [], "the private snapshot directory is removed")
        self.assertSourcesUntouched()

    def test_an_existing_sample_or_record_stops_everything_before_any_write(self):
        self.frozen.mkdir(); (self.frozen / "excerpt.csv").write_text("KEEP")
        self.refused(self.freeze); self.assertEqual(sorted(p.name for p in self.frozen.iterdir()), ["excerpt.csv"]); self.assertEqual((self.frozen / "excerpt.csv").read_text(), "KEEP")
        (self.frozen / "excerpt.csv").unlink(); (self.frozen / "freeze_record.json").write_text("KEEP")
        self.refused(self.freeze); self.assertEqual(sorted(p.name for p in self.frozen.iterdir()), ["freeze_record.json"])
        self.assertSourcesUntouched()

    def test_running_it_twice_refuses_the_second_time_and_changes_nothing(self):
        self.freeze(); before = tree(self.frozen); self.csvsrc.write_text("id,time,TimeUTC\n9,2024-02-28 10:00:00,CHANGED\n")
        self.refused(self.freeze); self.assertEqual(before, tree(self.frozen))

    def test_symbolic_link_frozen_directory_is_refused(self):
        os.symlink(self.outside, self.frozen); self.refused(self.freeze); self.assertVictimUntouched()

    def test_symbolic_link_at_a_sample_destination_is_refused(self):
        self.frozen.mkdir(); os.symlink(self.victim, self.frozen / "a.csv"); self.refused(self.freeze); self.assertVictimUntouched()
        (self.frozen / "a.csv").unlink(); os.symlink(self.outside / "not_yet.csv", self.frozen / "excerpt.csv"); self.refused(self.freeze); self.assertVictimUntouched()

    def test_hard_link_to_a_source_at_a_destination_cannot_modify_the_source(self):
        self.frozen.mkdir(); os.link(self.copysrc, self.frozen / "mystic_copy.csv"); before = sha(self.copysrc)
        self.refused(self.freeze); self.assertEqual(sha(self.copysrc), before); self.assertEqual(sorted(p.name for p in self.frozen.iterdir()), ["mystic_copy.csv"])

    def test_a_frozen_directory_outside_the_approved_base_is_refused(self):
        self.refused(B.cmd_freeze, self.specs, self.outside / "historical_v1", self.base); self.assertVictimUntouched()
        self.refused(B.cmd_freeze, self.specs, self.base / ".." / "outside" / "historical_v1", self.base); self.assertVictimUntouched()

    def test_a_failing_freezer_publishes_no_partial_sample_and_blocks_the_record(self):
        def bad(spec, out):
            Path(out).write_text("half a sample"); raise RuntimeError("source changed while it was being copied")
        with mock.patch.dict(B.FREEZERS, {"csv_excerpt": bad}):
            with self.assertRaises(RuntimeError):
                self.freeze()
        names = sorted(p.name for p in self.frozen.iterdir())
        self.assertEqual(names, ["a.csv", "mystic_copy.csv"], "complete earlier samples only; nothing under the failed sample's name, no record, no temporary file")
        self.assertSourcesUntouched()
        self.refused(self.freeze)                                                                        # a part-way run is never silently completed over its leftovers

    def test_a_leftover_temporary_file_from_a_killed_run_is_reported_and_left_alone(self):
        self.frozen.mkdir(); (self.frozen / ".tmp-dead.part").write_text("partial"); self.freeze()
        self.assertEqual((self.frozen / ".tmp-dead.part").read_text(), "partial"); self.assertTrue((self.frozen / "freeze_record.json").exists())

    def test_the_snapshot_scratch_cannot_be_a_symbolic_link_out_of_the_approved_directory(self):
        shutil.rmtree(self.scratch); os.symlink(self.outside, self.scratch)
        self.refused(self.freeze); self.assertVictimUntouched()


class ManifestBaseline(Base):
    """Finding C: the builder could regenerate the manifest, accepting changed files as the new baseline."""

    def make(self):
        sys.path.insert(0, str(ROOT / "tests")); self.addCleanup(sys.path.remove, str(ROOT / "tests"))
        import test_historical_samples as T                                                          # synthetic fixture helpers
        root = self.tmp / "samples"; root.mkdir(); T.make_csv(root / "x.csv"); e = T.entry_for(root, "x.csv", "csv", {"time_columns": ["time"]})
        man = self.base / "tests_samples" / "manifest.json"; man.parent.mkdir(); man.write_text(json.dumps({"manifest_version": 1, "samples": [e], "coverage": {}}))
        return root, man, e

    def verify(self, root, man):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_test_samples.py"), "--manifest", str(man), "--root", str(root)], capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_an_existing_manifest_is_refused_before_anything_is_read(self):
        root, man, e = self.make(); before = (sha(man), man.stat().st_mtime_ns)
        with mock.patch.object(B, "build_specs", side_effect=AssertionError("must not even look at the specs")):
            self.refused(B.cmd_manifest, man)
        self.assertEqual(before, (sha(man), man.stat().st_mtime_ns))

    def test_changing_a_sample_and_rerunning_the_builder_cannot_legitimise_the_change(self):
        root, man, e = self.make(); self.assertEqual(self.verify(root, man)[0], 0)
        with open(root / "x.csv", "ab") as f:
            f.write(b"4,2024-02-29 11:00:42,9.9\n")                                                  # the 'damage'
        code, out = self.verify(root, man); self.assertEqual(code, 1); self.assertIn("SHA256", out)
        before = sha(man); self.refused(B.cmd_manifest, man); self.assertEqual(sha(man), before)         # the builder refuses to re-baseline
        code, out = self.verify(root, man); self.assertEqual(code, 1); self.assertIn("SHA256", out)       # and the verifier still reports the damage

    def test_verification_never_modifies_the_manifest(self):
        root, man, e = self.make(); before = (sha(man), man.stat().st_mtime_ns, man.stat().st_size, sorted(os.listdir(man.parent)))
        self.assertEqual(self.verify(root, man)[0], 0)
        with open(root / "x.csv", "ab") as f:
            f.write(b"x")
        self.assertEqual(self.verify(root, man)[0], 1)
        self.assertEqual(before, (sha(man), man.stat().st_mtime_ns, man.stat().st_size, sorted(os.listdir(man.parent))))

    def test_there_is_no_force_option(self):
        root, man, e = self.make()
        for flag in ("--force", "-f", "--overwrite", "--rebaseline"):
            r = subprocess.run([sys.executable, str(BUILDER), "manifest", flag], capture_output=True, text=True); self.assertEqual(r.returncode, 2, flag)
        src = BUILDER.read_text()
        for word in ("--force", "overwrite=True", "argparse"):
            self.assertNotIn(word, src)

    def test_the_manifest_destination_is_confined_and_atomic(self):
        os.symlink(self.outside, self.base / "link")
        with mock.patch.object(B, "MANIFEST_BASE", self.base):
            self.refused(B.cmd_manifest, self.base / "link" / "manifest.json"); self.assertVictimUntouched()
            self.refused(B.cmd_manifest, self.outside / "manifest.json"); self.assertVictimUntouched()

    def test_the_real_manifest_and_frozen_samples_cannot_be_regenerated(self):
        if not (REAL_MANIFEST.is_file() and (REAL_FROZEN / "freeze_record.json").is_file()):
            self.skipTest("the real manifest or frozen samples are not present locally")
        snap = lambda: ({p.name: (sha(p), p.stat().st_mtime_ns, p.stat().st_ino) for p in REAL_FROZEN.iterdir()}, sha(REAL_MANIFEST), REAL_MANIFEST.stat().st_mtime_ns)
        before = snap()
        for cmd in ("manifest", "freeze"):
            r = subprocess.run([sys.executable, str(BUILDER), cmd], capture_output=True, text=True); self.assertEqual(r.returncode, 2, cmd); self.assertIn("REFUSED", r.stderr)
        self.refused(B.cmd_freeze); self.refused(B.cmd_manifest)
        self.assertEqual(before, snap())
        self.assertEqual(len(before[0]), 8)                                                          # seven samples and the record


class RealRules(unittest.TestCase):
    def test_git_ignore_rule_distinguishes_approved_from_tracked_locations(self):
        self.assertTrue(B.git_ignored(ROOT / "evaluations" / "todo35" / "x.json")); self.assertTrue(B.git_ignored(ROOT / "data" / "test_samples" / "historical_v1" / "x.csv"))
        self.assertFalse(B.git_ignored(ROOT / "tests" / "samples" / "historical_v1" / "manifest.json")); self.assertFalse(B.git_ignored(ROOT / "scripts" / "x.json"))

    def test_the_approved_directories_are_the_documented_ones(self):
        self.assertEqual(B.EVAL_ROOT, ROOT / "evaluations" / "todo35"); self.assertEqual(B.FROZEN_BASE, ROOT / "data" / "test_samples"); self.assertEqual(B.MANIFEST_BASE, ROOT / "tests" / "samples")


if __name__ == "__main__":
    unittest.main()
