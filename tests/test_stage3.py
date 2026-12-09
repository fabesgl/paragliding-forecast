"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage3 -v
Collection-integrity Stage 3 (local only): unique ids, atomic and concurrent writes, checksums and read-back, interruption recovery (incl. real SIGKILL of child processes),
failure isolation, Git exclusion, compatibility with version 1/2 archives and Stage 2. Every provider answer is simulated; no network. Each test uses its own temporary folder.
Numbering follows the acceptance criteria of decision 7 (test_cNN)."""
import contextlib, copy, datetime as dt, errno, gzip, hashlib, importlib.util, io, json, os, shutil, signal, stat, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock
from tests.test_rawalign import KEYS, PTS, TZ, NOW, Clock, entries, Resp as AResp
from pgforecast import archivestore as AS, covmonitor as CM, rawalign as AL, rawarchive as RA, receta

ROOT = Path(__file__).resolve().parent.parent
CHILD = ROOT / "tests" / "stage3_child.py"
MODELS = receta.MODELS_DAILY


# ---------- fixtures (also used by tests/stage3_child.py) ----------
class Resp:
    def __init__(self, content, status=200):
        self.content = content if isinstance(content, bytes) else content.encode("utf-8"); self.text = self.content.decode("utf-8", "replace"); self.status_code = status


def cov_from(params):
    s = RA.parse_utc(params["start_hour"] + ":00Z"); e = RA.parse_utc(params["end_hour"] + ":00Z")
    return {"start_utc": RA.utc_str(s), "hours_required": int((e - s).total_seconds() // 3600)}


def good_body(m, cov): return json.dumps(entries(m, cov, v2=True))


def responder(spec=None, log=None):
    """get(url, **kw). spec(model, call number for that model, cov) -> 'ok' (a correct version 2 answer) | Resp | str/bytes body (HTTP 200) | None (HTTP 503) | an Exception to raise."""
    calls = {}
    def get(url, **kw):
        p = kw["params"]; m = p["models"]; calls[m] = calls.get(m, 0) + 1; cov = cov_from(p)
        if log is not None: log.append((m, calls[m]))
        r = spec(m, calls[m], cov) if spec else "ok"
        if isinstance(r, BaseException): raise r
        if r == "ok": return Resp(good_body(m, cov))
        if r is None: return Resp("service busy", 503)
        return r if isinstance(r, Resp) else Resp(r)
    return get


def dirs_for(base): return AS.stage3_dirs(base, root=base, env={})


def run_collect(base, spec=None, fault=None, writer=None, clock=None, log=None, sleeps=None, latest=None):
    return AS.collect(dirs_for(base), "bright", PTS, KEYS, MODELS, responder(spec, log), (sleeps.append if sleeps is not None else (lambda s: None)), clock or Clock(), latest, [], TZ, fault, writer)


def child(base, *args, wait=True):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src")); env.pop("GITHUB_ACTIONS", None)
    p = subprocess.Popen([sys.executable, str(CHILD), str(base), *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT)
    if wait: out, err = p.communicate(timeout=120); return p.returncode, out, err
    return p


def published(base):
    arch, other = AS.list_published(Path(base) / "stage3" / "raw_archive_v3"); return arch


def only(base):
    a = published(base); assert len(a) == 1, a; return a[0], AS.read_verified(a[0])


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py"); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod


def quiet(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): rc = fn(*a, **kw)
    return rc, buf.getvalue()


def collect_script(base, spec=None, **kw):
    mod = script("collect_forecasts_stage1")
    return quiet(mod.main, "bright", get=responder(spec), sleep=lambda s: None, clock=Clock(), base=base, **kw)


def assess_script(base, files=None):
    return quiet(script("assess_stage2").main, files, base=base, clock=Clock())


def hashes(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def no_parts(folder): return [str(p) for p in Path(folder).rglob("*.part")]


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory(); self.base = Path(self._d.name)
    def tearDown(self):
        for p in self.base.rglob("*"):
            with contextlib.suppress(OSError): os.chmod(p, 0o700 if p.is_dir() else 0o600)
        self._d.cleanup()


# ---------- 1 identifiers ----------
class C01UniqueIds(Tmp):
    def test_c01_identical_timestamps_give_distinct_archives_and_distinct_evidence(self):
        a = run_collect(self.base); b = run_collect(self.base)                    # same deterministic clock: identical timestamps
        self.assertNotEqual(a["archive_id"], b["archive_id"]); self.assertEqual(a["record"]["archive_time_utc"], b["record"]["archive_time_utc"])
        self.assertEqual(a["record"]["coverage"], b["record"]["coverage"])
        names = sorted(p.name for p in published(self.base)); self.assertEqual(len(names), 2); self.assertEqual(names[0][:26], names[1][:26])      # same time stamp, different id
        for r in (a, b):
            self.assertRegex(r["archive_id"], AS.ID_RE); self.assertIn(r["archive_id"], r["path"].name)
            rec = AS.read_verified(r["path"]); self.assertEqual(rec["archive_id"], r["archive_id"]); self.assertEqual(rec["collection"]["archive_id"], r["archive_id"])
            self.assertEqual(json.loads((r["path"].parent / (r["path"].name + ".sha256")).read_text())["archive_id"], r["archive_id"])
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)
        st = json.loads((self.base / "stage2" / "monitoring" / "state.json").read_text()); self.assertEqual(sorted(st["archives"]), sorted([a["archive_id"], b["archive_id"]]))
        self.assertEqual(len(list((self.base / "stage2" / "assessments").glob("*.assessment.json"))), 2)
    def test_c01_id_drawn_before_the_first_request_and_kept(self):
        seen = []
        def spec(m, n, cov):
            seen.append([p.name for p in (self.base / "stage3" / "work").iterdir()]); return "ok"
        r = run_collect(self.base, spec=spec)
        self.assertEqual(seen[0], [r["archive_id"]])                               # the journal folder (named by the id) existed before the first request
        self.assertTrue(all(s == [r["archive_id"]] for s in seen))
    def test_c01_threads_at_once_with_identical_timestamps(self):
        out = []; ths = [threading.Thread(target=lambda: out.append(run_collect(self.base))) for _ in range(6)]
        for t in ths: t.start()
        for t in ths: t.join()
        self.assertEqual(len({r["archive_id"] for r in out}), 6); self.assertEqual(len(published(self.base)), 6)
        for p in published(self.base): AS.read_verified(p)


# ---------- 2/3 concurrency ----------
class C02C03Concurrency(Tmp):
    def test_c02_concurrent_processes_never_overwrite_or_corrupt(self):
        dirs_for(self.base); (self.base / "wait_go").write_text("1")
        ps = [child(self.base, "collect", wait=False) for _ in range(6)]; time.sleep(0.8); (self.base / "go").write_text("1")
        for p in ps: out, err = p.communicate(timeout=120); self.assertEqual(p.returncode, 0, err)
        arch = published(self.base); self.assertEqual(len(arch), 6); self.assertEqual(len({p.name[:26] for p in arch}), 1)          # identical timestamps, six archives
        for p in arch: rec = AS.read_verified(p); self.assertEqual(rec["collection"]["status"], "complete")
        self.assertEqual(list((self.base / "stage3" / "work").iterdir()), []); self.assertEqual(no_parts(self.base / "stage3"), [])
    def test_c03_concurrent_recoveries_publish_once_and_leave_active_collection_alone(self):
        dirs_for(self.base)
        for _ in range(3):
            rc, _, _ = child(self.base, "collect", "after_model:gfs_seamless"); self.assertEqual(rc, -signal.SIGKILL)
        hold = child(self.base, "hold", wait=False)
        for _ in range(600):
            if list(self.base.glob("ready_*")): break
            time.sleep(0.05)
        self.assertTrue(list(self.base.glob("ready_*")), "holding collection did not start")
        work = self.base / "stage3" / "work"; active = [d.name for d in work.iterdir() if not d.name.startswith(".")]; self.assertEqual(len(active), 4)
        recs = [child(self.base, "recover", wait=False) for _ in range(4)]; results = []
        for p in recs: out, err = p.communicate(timeout=120); self.assertEqual(p.returncode, 0, err); results += json.loads(out)
        published_actions = [r for r in results if r["action"].startswith("recovered")]
        self.assertEqual(len(published_actions), 3)                                # each interrupted collection published exactly once
        self.assertEqual(len({r["archive_id"] for r in published_actions}), 3)
        arch = published(self.base); self.assertEqual(len(arch), 3)
        live = [d.name for d in work.iterdir()]; self.assertEqual(len(live), 1)        # the running collection's journal is untouched
        self.assertNotIn(live[0], {r["archive_id"] for r in published_actions})
        self.assertTrue(any(r["journal"] == live[0] and r["action"].startswith("skipped: in use") for r in results))
        (self.base / "release").write_text("1"); out, err = hold.communicate(timeout=120); self.assertEqual(hold.returncode, 0, err)
        arch = published(self.base); self.assertEqual(len(arch), 4)
        statuses = sorted(AS.read_verified(p)["collection"]["status"] for p in arch); self.assertEqual(statuses, ["complete", "incomplete", "incomplete", "incomplete"])
        self.assertEqual(AS.recover(dirs_for(self.base), Clock()), [])


# ---------- 4-8 interruption (real SIGKILL) ----------
class C04C08Interruption(Tmp):
    def recover(self):
        r = AS.recover(dirs_for(self.base), Clock()); return r
    def test_c04_c08_killed_between_model_responses(self):
        rc, _, _ = child(self.base, "collect", "after_model:ecmwf_ifs025"); self.assertEqual(rc, -signal.SIGKILL)         # real forced termination
        self.assertEqual(published(self.base), [])                                 # nothing published by the dead process
        r = self.recover(); self.assertEqual(len(r), 1); self.assertTrue(r[0]["action"].startswith("recovered as incomplete"), r)
        p, rec = only(self.base); c = rec["collection"]
        self.assertEqual(c["status"], "incomplete"); self.assertTrue(c["interrupted"]); self.assertEqual(c["archive_id"], r[0]["archive_id"]); self.assertIn(r[0]["archive_id"], p.name)
        self.assertEqual(c["models"], {"gfs_seamless": "finished", "ecmwf_ifs025": "finished", "icon_seamless": "no_attempt_journaled"})
        self.assertIsNone(rec["archive_time_utc"]); self.assertIn("Never invented", rec["archive_time_meaning"]); self.assertIsNotNone(c["recovery"]["recovered_utc"])
        self.assertTrue(any("finalisation" in x for x in c["missing_work"])); self.assertTrue(any(x.startswith("icon_seamless: no attempt durably journaled") for x in c["missing_work"]))
        cov = cov_from(rec["models"]["gfs_seamless"]["request"]["params"])
        for m in ("gfs_seamless", "ecmwf_ifs025"): self.assertEqual(RA.decode_body(rec["models"][m]["response"]), good_body(m, cov).encode())
        self.assertIsNone(rec["models"]["icon_seamless"]["response"]); self.assertEqual(rec["models"]["icon_seamless"]["attempts"], [])
        self.assertTrue((self.base / "stage3" / "recovered" / r[0]["archive_id"] / "collection.json").exists())          # the journal is kept, not deleted
        res, _ = AL.assess_record(rec, source={"stage3_verified": True}); self.assertEqual(res["models"]["icon_seamless"]["class"], "failed")
        self.assertEqual(res["models"]["gfs_seamless"]["class"], "complete")       # storage integrity and meteorological completeness are separate
    def test_c05_c08_killed_during_retries(self):
        rc, _, _ = child(self.base, "retry_kill"); self.assertEqual(rc, -signal.SIGKILL)
        self.recover(); p, rec = only(self.base); g = rec["models"]["gfs_seamless"]
        self.assertEqual(rec["collection"]["models"]["gfs_seamless"], "interrupted"); self.assertEqual(len(g["attempts"]), 1)
        a = g["attempts"][0]; self.assertEqual((a["http_status"], a["outcome"]), (503, "http_error")); self.assertEqual(RA.decode_body(a["body"]), b"service busy")
        self.assertEqual(a["body"]["sha256"], hashlib.sha256(b"service busy").hexdigest())                                    # unsuccessful response kept with its checksum
        self.assertIsNone(g["response"]); self.assertTrue(any("interrupted after attempt 1 of at most 4" in x for x in rec["collection"]["missing_work"]))
    def test_c06_c08_killed_in_the_middle_of_writing_a_file(self):
        # writes: 1 header, 2 gfs attempt, 3 gfs model record, 4 ecmwf attempt (killed half-way: the ecmwf response was received but never durably stored)
        rc, _, _ = child(self.base, "write_kill", 4); self.assertEqual(rc, -signal.SIGKILL)
        parts = no_parts(self.base / "stage3" / "work"); self.assertEqual(len(parts), 1)                                     # the half-written temporary file
        self.assertEqual(published(self.base), [])
        self.recover(); p, rec = only(self.base); c = rec["collection"]
        self.assertEqual(c["models"]["gfs_seamless"], "finished"); self.assertEqual(c["models"]["ecmwf_ifs025"], "no_attempt_journaled")
        self.assertEqual(len(c["recovery"]["unfinished_temporary_files"]), 1); self.assertIn("never durably stored", c["recovery"]["unfinished_note"])
        self.assertIn("lost", c["guarantee"])                                     # the unavoidable limit is stated, not hidden
        self.assertTrue(no_parts(self.base / "stage3" / "recovered"))              # kept (preserved), outside the published folder
        self.assertEqual(no_parts(self.base / "stage3" / "raw_archive_v3"), [])
    def test_c07_c08_killed_between_checksum_and_archive_publication(self):
        rc, _, _ = child(self.base, "collect", "between_checksum_and_archive"); self.assertEqual(rc, -signal.SIGKILL)
        pub = self.base / "stage3" / "raw_archive_v3"
        self.assertEqual(len(list(pub.glob("*.sha256"))), 1); self.assertEqual(published(self.base), [])                       # only the orphan checksum record: readers see nothing
        rc, out = assess_script(self.base); self.assertEqual(rc, 1); self.assertNotIn("VERIFICATION FAILED", out)
        r = self.recover(); self.assertEqual(r[0]["action"], "published the staged archive")
        p, rec = only(self.base); self.assertEqual(rec["collection"]["status"], "complete"); self.assertIsNotNone(rec["archive_time_utc"])     # the collector's own archive
        self.assertEqual(list((self.base / "stage3" / "work").iterdir()), [])
    def test_c07_simulated_exception_between_checksum_and_archive(self):
        def fault(p):
            if p == "between_checksum_and_archive": raise OSError(errno.EIO, "simulated")
        r = run_collect(self.base, fault=fault); self.assertEqual(r["status"], "storage_failure"); self.assertEqual(published(self.base), [])
        self.assertEqual(self.recover()[0]["action"], "published the staged archive"); only(self.base)
    def test_c08_killed_after_staging_and_after_publication(self):
        for point, action in (("after_stage_final", "published the staged archive"), ("before_cleanup", "published the staged archive")):
            with self.subTest(point=point):
                shutil.rmtree(self.base / "stage3", ignore_errors=True)
                rc, _, _ = child(self.base, "collect", point); self.assertEqual(rc, -signal.SIGKILL)
                self.assertEqual(self.recover()[0]["action"], action); p, rec = only(self.base); self.assertEqual(rec["collection"]["status"], "complete")
                self.assertEqual(self.recover(), [])
    def test_c08_staged_archive_without_checksum_is_preserved_not_given_a_retrospective_checksum(self):
        rc, _, _ = child(self.base, "collect", "before_checksum_staged"); self.assertEqual(rc, -signal.SIGKILL)
        r = self.recover()[0]; self.assertIn("isolated_staged", r); self.assertTrue(r["action"].startswith("recovered as incomplete"))
        q = Path(r["isolated_staged"]); self.assertTrue(any(n.endswith(".json.gz") for n in os.listdir(q)))
        self.assertFalse(any(n.endswith(".sha256") for n in os.listdir(q)))        # no checksum was invented for it
        p, rec = only(self.base); self.assertEqual(set(rec["collection"]["models"].values()), {"finished"}); self.assertEqual(rec["collection"]["status"], "incomplete")


# ---------- 9 original bytes ----------
class C09Bytes(Tmp):
    def test_c09_original_response_bytes_preserved_exactly(self):
        odd = {"gfs_seamless": "  " + json.dumps([{"x": "é☃ ", "n": 1.0000000000000002, "z": None}]) + "\n\t", "ecmwf_ifs025": b"\xff\xfe\x00 not utf8 {",
               "icon_seamless": json.dumps({"a": [1e308, -0.0]}, ensure_ascii=False)}
        err = b"<html>\r\n502 Bad Gateway \xe2\x98\x83</html>"
        def spec(m, n, cov): return Resp(err, 502) if (m == "gfs_seamless" and n == 1) else Resp(odd[m] if isinstance(odd[m], bytes) else odd[m].encode("utf-8"))
        r = run_collect(self.base, spec=spec); rec = AS.read_verified(r["path"])
        for m, v in odd.items():
            raw = v if isinstance(v, bytes) else v.encode("utf-8"); resp = rec["models"][m]["response"]
            self.assertEqual(RA.decode_body(resp), raw); self.assertEqual(resp["sha256"], hashlib.sha256(raw).hexdigest()); self.assertEqual(resp["body_bytes"], len(raw))
        self.assertEqual(RA.attempt_body(rec["models"]["gfs_seamless"], 1), err)
        self.assertEqual(rec["models"]["ecmwf_ifs025"]["response"]["body_encoding"], "base64")


# ---------- 10/11 corruption and checksums ----------
class C10C11Verification(Tmp):
    def setUp(self):
        super().setUp(); self.a = run_collect(self.base)["path"]; self.b = run_collect(self.base)["path"]; self.side = self.a.with_name(self.a.name + ".sha256")
    def assertRejected(self, msg=None):
        with self.assertRaises(AS.IntegrityError, msg=msg): AS.read_verified(self.a)
    def test_c10_corrupted_archive_detected_isolated_and_others_still_assessed(self):
        data = bytearray(self.a.read_bytes()); data[len(data) // 2] ^= 0x01; self.a.write_bytes(bytes(data)); orig = bytes(data)
        self.assertRejected()
        rc, out = assess_script(self.base); self.assertEqual(rc, 2); self.assertIn("VERIFICATION FAILED", out); self.assertIn(self.b.name.removesuffix(".json.gz") + ".assessment.json",
                                                                                                                         [p.name for p in (self.base / "stage2" / "assessments").iterdir()])
        self.assertFalse(self.a.exists()); self.assertFalse(self.side.exists())
        q = next((self.base / "stage3" / "quarantine").iterdir()); self.assertEqual((q / self.a.name).read_bytes(), orig)     # preserved byte for byte, not deleted
        self.assertIn("SHA-256 mismatch", json.loads((q / "reason.json").read_text())["reason"])
        st = json.loads((self.base / "stage2" / "monitoring" / "state.json").read_text()); self.assertEqual(list(st["archives"]), [AS.read_verified(self.b)["archive_id"]])
        self.assertEqual(len(list((self.base / "stage2" / "assessments").iterdir())), 1)                                            # the corrupt one produced no assessment
    def test_c10_corrupted_response_body_detected_even_with_a_matching_file_checksum(self):
        rec = json.loads(gzip.decompress(self.a.read_bytes())); rec["models"]["gfs_seamless"]["response"]["body"] = rec["models"]["gfs_seamless"]["response"]["body"].replace("1", "2", 1)
        data = gzip.compress(AS.canonical(rec), mtime=0); self.a.write_bytes(data)
        sc = json.loads(self.side.read_text()); sc.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)); self.side.write_text(json.dumps(sc))
        with self.assertRaisesRegex(AS.IntegrityError, "body does not match"): AS.read_verified(self.a)
    def test_c10_corrupted_journal_file_isolated_by_recovery(self):
        rc, _, _ = child(self.base, "collect", "after_model:ecmwf_ifs025"); self.assertEqual(rc, -signal.SIGKILL)
        wd = next(d for d in (self.base / "stage3" / "work").iterdir()); j = sorted((wd / "journal").glob("*.json"))[0]; orig = j.read_bytes(); j.write_bytes(orig.replace(b"1", b"7", 1))
        r = AS.recover(dirs_for(self.base), Clock())[0]; self.assertIn("isolated_journal_files", r)
        q = Path(r["isolated_journal_files"]); self.assertEqual((q / j.name).read_bytes(), orig.replace(b"1", b"7", 1))
        rec = AS.read_verified(Path(r["path"])); self.assertEqual(len(rec["collection"]["recovery"]["rejected_journal_files"]), 1)
        self.assertIsNotNone(rec["models"]["gfs_seamless"]["response"])            # the model record (also journaled) still carries the verified response
    def test_c11_missing_checksum_rejected(self):
        self.side.unlink(); self.assertRejected()
    def test_c11_malformed_checksums_rejected(self):
        good = json.loads(self.side.read_text())
        bad = {"not json": b"{", "not utf8": b"\xff", "empty": b"", "list": b"[]", "no sha": json.dumps({k: v for k, v in good.items() if k != "sha256"}).encode(),
               "short sha": json.dumps(dict(good, sha256="abc")).encode(), "upper sha": json.dumps(dict(good, sha256=good["sha256"].upper())).encode(),
               "wrong algorithm": json.dumps(dict(good, algorithm="md5")).encode(), "wrong schema": json.dumps(dict(good, schema="x")).encode(),
               "wrong version": json.dumps(dict(good, schema_version=2)).encode(), "bytes as text": json.dumps(dict(good, bytes=str(good["bytes"]))).encode(),
               "other file": json.dumps(dict(good, file=self.b.name)).encode(), "other id": json.dumps(dict(good, archive_id=AS.NAME_RE.match(self.b.name).group(2))).encode()}
        for name, content in bad.items():
            self.side.write_bytes(content); self.assertRejected(name)
        self.side.write_text(json.dumps(good)); AS.read_verified(self.a)
    def test_c11_mismatched_checksum_and_size_rejected(self):
        good = json.loads(self.side.read_text())
        for change in ({"sha256": "0" * 64}, {"bytes": good["bytes"] + 1}, {"sha256": json.loads(self.b.with_name(self.b.name + ".sha256").read_text())["sha256"]}):
            self.side.write_text(json.dumps(dict(good, **change))); self.assertRejected(str(change))
    def test_c11_swapped_archive_with_its_own_checksum_rejected(self):
        shutil.copy(self.b, self.a); self.side.write_text(json.dumps(dict(json.loads(self.b.with_name(self.b.name + ".sha256").read_text()), file=self.a.name,
                                                                            archive_id=AS.NAME_RE.match(self.a.name).group(2))))
        with self.assertRaisesRegex(AS.IntegrityError, "archive_id inside"): AS.read_verified(self.a)
    def test_c11_unverified_version3_cannot_enter_downstream_processing(self):
        rec = AS.read_verified(self.a)
        with self.assertRaises(ValueError): AL.assess_record(rec)                    # not marked as read through read_verified
        with self.assertRaises(ValueError): AL.assess_record(rec, source={"stage3_verified": "yes"})
        with self.assertRaises(ValueError): RA.read_record(self.a)                    # the version 1/2 reader refuses version 3
        AL.assess_record(rec, source={"stage3_verified": True})


# ---------- 12-14 failure isolation, storage failures, reporting ----------
class C12C14Failures(Tmp):
    def test_c12_failed_models_do_not_prevent_the_others(self):
        def spec(m, n, cov):
            if m == "gfs_seamless": return RuntimeError("unexpected bug in processing")          # not a request error: escapes fetch_model_raw
            if m == "ecmwf_ifs025": return None                                                 # provider failure, four HTTP 503
            return "ok"
        rc, out = collect_script(self.base, spec); self.assertEqual(rc, 3, out)
        p, rec = only(self.base); c = rec["collection"]
        self.assertEqual(c["models"], {"gfs_seamless": "processing_failed", "ecmwf_ifs025": "finished", "icon_seamless": "finished"}); self.assertEqual(c["status"], "incomplete")
        f = c["failures"][0]; self.assertEqual((f["model"], f["error_type"]), ("gfs_seamless", "RuntimeError")); self.assertTrue(f["failure_utc"].endswith("Z"))
        self.assertNotIn("unexpected bug", json.dumps(rec))                         # the error type only, no message text (could carry a URL or credential)
        self.assertEqual(rec["models"]["icon_seamless"]["outcome"], "received"); self.assertEqual(len(rec["models"]["ecmwf_ifs025"]["attempts"]), 4)
        self.assertIn("COLLECTION FAILURE gfs_seamless", out)
    def test_c13_disk_full_before_the_first_request_means_no_request(self):
        log = []
        def full(fd, data): raise OSError(errno.ENOSPC, "No space left on device")
        mod = script("collect_forecasts_stage1")
        rc, out = quiet(mod.main, "bright", get=responder(log=log), sleep=lambda s: None, clock=Clock(), base=self.base, writer=full)
        self.assertEqual(rc, 4); self.assertIn("STORAGE FAILURE", out); self.assertIn("no request was made", out); self.assertEqual(log, []); self.assertEqual(published(self.base), [])
        self.assertEqual(no_parts(self.base), [])                                  # the temporary file was removed after the failed write
    def test_c13_disk_full_after_journal_start_reported_and_recoverable(self):
        n = [0]
        def fills_up(fd, data):
            n[0] += 1
            if n[0] > 2: raise OSError(errno.ENOSPC, "No space left on device")     # header and first attempt stored, then the disk is full
            AS.write_all(fd, data)
        mod = script("collect_forecasts_stage1")
        rc, out = quiet(mod.main, "bright", get=responder(), sleep=lambda s: None, clock=Clock(), base=self.base, writer=fills_up)
        self.assertEqual(rc, 4); self.assertIn("was NOT published", out); self.assertIn("STORAGE PROBLEM journal model record", out); self.assertNotIn("archived", out)
        self.assertEqual(published(self.base), []); self.assertEqual(no_parts(self.base), [])
        r = AS.recover(dirs_for(self.base), Clock())[0]; p, rec = only(self.base)       # space is back: what was durably stored is recovered, nothing invented
        self.assertEqual(rec["collection"]["models"], {"gfs_seamless": "finished", "ecmwf_ifs025": "no_attempt_journaled", "icon_seamless": "no_attempt_journaled"})
        self.assertIsNotNone(rec["models"]["gfs_seamless"]["response"])
    def test_c13_disk_full_during_final_staging_then_recovery_keeps_all_models(self):
        n = [0]
        def full_at_final(fd, data):
            n[0] += 1
            if data[:2] == b"\x1f\x8b": raise OSError(errno.ENOSPC, "No space left on device")       # the gzip archive itself
            AS.write_all(fd, data)
        r = run_collect(self.base, writer=full_at_final); self.assertEqual((r["status"], r["errno"]), ("storage_failure", errno.ENOSPC)); self.assertEqual(published(self.base), [])
        AS.recover(dirs_for(self.base), Clock()); p, rec = only(self.base)
        self.assertEqual(set(rec["collection"]["models"].values()), {"finished"}); self.assertEqual(rec["collection"]["status"], "incomplete")
        self.assertTrue(all(rec["models"][m]["outcome"] == "received" for m in MODELS))
    def test_c13_permission_failure_on_the_published_folder(self):
        dirs = dirs_for(self.base); os.chmod(dirs["published"], 0o555)
        try:
            rc, out = collect_script(self.base); self.assertEqual(rc, 4, out); self.assertIn("PermissionError", out)
        finally: os.chmod(dirs["published"], 0o755)
        self.assertEqual(published(self.base), []); r = AS.recover(dirs, Clock())[0]; self.assertEqual(r["action"], "published the staged archive")
        p, rec = only(self.base); self.assertEqual(rec["collection"]["status"], "complete")
    def test_c13_unwritable_stage3_folder_reported_no_request(self):
        (self.base / "stage3").mkdir(); os.chmod(self.base / "stage3", 0o555); log = []
        try:
            mod = script("collect_forecasts_stage1")
            rc, out = quiet(mod.main, "bright", get=responder(log=log), sleep=lambda s: None, clock=Clock(), base=self.base)
        finally: os.chmod(self.base / "stage3", 0o755)
        self.assertEqual(rc, 4); self.assertIn("no request was made", out); self.assertEqual(log, [])
    def test_c13_write_that_reads_back_differently_is_a_failure(self):
        def flips(fd, data): AS.write_all(fd, data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(AS.IntegrityError): AS.durable_write(self.base, "x.json", b'{"a":1}', writer=flips)
        self.assertEqual(list(self.base.iterdir()), [])
    def test_c13_short_write_and_eio_on_fsync(self):
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError): AS.durable_write(self.base, "y.json", b"{}")
        self.assertEqual(list(self.base.iterdir()), [])
    def test_c14_exit_status_and_messages(self):
        cases = {"all ok": (None, 0), "one provider failure": (lambda m, n, cov: None if m == "icon_seamless" else "ok", 3),
                 "nothing received": (lambda m, n, cov: None, 1)}
        for name, (spec, want) in cases.items():
            with self.subTest(name):
                base = self.base / name.replace(" ", "_"); rc, out = collect_script(base, spec); self.assertEqual(rc, want, out)
                self.assertIn("archived", out); self.assertIn("verified", out)
        rc, out = quiet(script("collect_forecasts_stage1").main, "bright", base=self.base / "nolive"); self.assertEqual(rc, 2)
        self.assertFalse((self.base / "nolive").exists())


# ---------- 15 repeated recovery ----------
class C15Idempotent(Tmp):
    def test_c15_repeated_and_interrupted_recovery_never_duplicates(self):
        rc, _, _ = child(self.base, "collect", "after_model:gfs_seamless"); self.assertEqual(rc, -signal.SIGKILL)
        rc, _, _ = child(self.base, "recover", "between_checksum_and_archive"); self.assertEqual(rc, -signal.SIGKILL)      # recovery itself killed half-way
        self.assertEqual(published(self.base), [])
        r = AS.recover(dirs_for(self.base), Clock()); self.assertEqual(r[0]["action"], "published the staged recovered archive")
        p, rec = only(self.base); h = hashlib.sha256(p.read_bytes()).hexdigest()
        for _ in range(3): self.assertEqual(AS.recover(dirs_for(self.base), Clock()), [])
        self.assertEqual(len(published(self.base)), 1); self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), h)
        for _ in range(3): rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)
        st = json.loads((self.base / "stage2" / "monitoring" / "state.json").read_text()); self.assertEqual(list(st["archives"]), [rec["archive_id"]])
    def test_c15_publication_is_idempotent_and_never_overwrites_different_content(self):
        r = run_collect(self.base); dirs = dirs_for(self.base); final = self.base / "x"; final.mkdir()
        shutil.copy(r["path"], final / r["path"].name); shutil.copy(r["path"].with_name(r["path"].name + ".sha256"), final / (r["path"].name + ".sha256"))
        AS.publish_staged(dirs, final, r["path"].name, r["archive_id"], None)        # identical bytes: accepted, nothing changes
        other = run_collect(self.base)["path"]; os.unlink(final / r["path"].name); shutil.copy(other, final / r["path"].name)
        with self.assertRaises(AS.IntegrityError): AS.publish_staged(dirs, final, r["path"].name, r["archive_id"], None)
        self.assertEqual(AS.read_verified(r["path"])["archive_id"], r["archive_id"])
        with self.assertRaises(FileExistsError): AS.durable_write(dirs["published"], r["path"].name, b"different")


# ---------- 16 Git ----------
class C16Git(unittest.TestCase):
    def test_c16_temporary_journal_quarantine_and_recovered_files_are_git_ignored(self):
        ignored = ["data/local_out/stage3/work/x/journal/.0001.json.ab.part", "out/stage3/work/x/collection.json", "out/stage3/work/.init-x/lock",
                   "out/stage3/quarantine/q/a.json.gz", "out/stage3/recovered/x/journal/0001.json", "out/stage3/raw_archive_v3/.a.json.gz.xyz.part",
                   "out/stage1/raw_archive_v1/.a.json.gz.xyz.part", "out/stage2/monitoring/.state.json.x.part", "out/stage2/monitoring/.lock"]
        r = subprocess.run(["git", "check-ignore", "--no-index", *ignored], cwd=ROOT, capture_output=True, text=True); self.assertEqual(sorted(r.stdout.split()), sorted(ignored))
        eligible = "out/stage3/raw_archive_v3/2026-12-07T000000.000000Z_00000000-0000-4000-8000-000000000000.json.gz"     # verified archives stay eligible (outside data/)
        r = subprocess.run(["git", "check-ignore", "--no-index", eligible, eligible + ".sha256"], cwd=ROOT, capture_output=True, text=True); self.assertEqual(r.stdout.strip(), "")


# ---------- 17/18 compatibility with version 1/2 and Stage 2 ----------
class C17C18Compatibility(Tmp):
    def test_c17_version1_and_2_archives_readable_and_unchanged(self):
        legacy = self.base / "stage1" / "raw_archive_v1"; files = {}
        for ver, mk in ((1, lambda m, c: entries(m, c)), (2, lambda m, c: entries(m, c, v2=True))):
            from tests.test_rawalign import record
            rec = record(mk, now=NOW + dt.timedelta(minutes=ver), version=ver); files[ver] = RA.write_record(legacy, rec, root=self.base)
        before = hashes(legacy); a_before = {v: AL.assess_record(RA.read_record(p), source={"file": p.name, "sha256": "x"})[0] for v, p in files.items()}
        run_collect(self.base); rc, _, _ = child(self.base, "collect", "after_model:gfs_seamless"); AS.recover(dirs_for(self.base), Clock())
        rc, out = assess_script(self.base); self.assertEqual(rc, 0, out)
        self.assertEqual(hashes(legacy), before)                                   # byte for byte, no checksum file added beside them
        for v, p in files.items():
            back = RA.read_record(p); self.assertEqual(back["schema_version"], v); self.assertNotIn("archive_id", back)
            self.assertEqual(AL.assess_record(back, source={"file": p.name, "sha256": "x"})[0], a_before[v])
            a = json.loads((self.base / "stage2" / "assessments" / (p.name.removesuffix(".json.gz") + ".assessment.json")).read_text())
            self.assertNotIn("stage3_verified", a["source"]); self.assertNotIn("archive_id", a["source"])
        st = json.loads((self.base / "stage2" / "monitoring" / "state.json").read_text()); self.assertEqual(len(st["archives"]), 4)
        for v, p in files.items(): self.assertIn(RA.read_record(p)["archive_time_utc"], st["archives"])        # legacy evidence keyed as before
    def test_c17_legacy_writer_never_overwrites_under_concurrency(self):
        from tests.test_rawalign import record
        rec = record(lambda m, c: entries(m, c, v2=True), version=2); res = []
        ths = [threading.Thread(target=lambda: res.append(RA.write_record(self.base / "v", rec, root=self.base))) for _ in range(8)]
        for t in ths: t.start()
        for t in ths: t.join()
        self.assertEqual(sum(r is not None for r in res), 1); self.assertEqual([p.name for p in (self.base / "v").iterdir()], [next(r for r in res if r).name])
        self.assertEqual(RA.read_record(next(r for r in res if r)), json.loads(json.dumps(rec)))
    def test_c18_stage2_results_unchanged_for_equivalent_inputs(self):
        from tests.test_rawalign import record
        variants = {"good": lambda m, c: entries(m, c, v2=True), "icon fails": lambda m, c: None if m == "icon_seamless" else entries(m, c, v2=True),
                    "gfs wind null at one point": lambda m, c: [dict(e, hourly=dict(e["hourly"], wind_speed_10m=[None] * len(e["hourly"]["time"]))) if (m == "gfs_seamless" and i == 3) else e
                                                               for i, e in enumerate(entries(m, c, v2=True))]}
        for name, mk in variants.items():
            with self.subTest(name):
                v2 = record(mk, version=2)
                def spec(m, n, cov, mk=mk):
                    b = mk(m, cov); return Resp("server error", 500) if b is None else json.dumps(b)      # the same failure answer as the Stage 2 fixture
                r = run_collect(self.base / name, spec=spec); v3 = AS.read_verified(r["path"])
                def strip(x):                                                      # remove only the Stage 3 body checksums
                    if isinstance(x, dict): return {k: strip(v) for k, v in x.items() if not (k == "sha256" and "body_encoding" in x)}
                    return [strip(v) for v in x] if isinstance(x, list) else x
                self.assertEqual(strip(v3["models"]), json.loads(json.dumps(v2["models"])))   # same model records apart from the body checksums
                a2, al2 = AL.assess_record(v2, True); a3, al3 = AL.assess_record(v3, True, source={"stage3_verified": True})
                self.assertEqual(a3["models"], a2["models"]); self.assertEqual(al3, al2); self.assertEqual(a3["coverage"], a2["coverage"])
                o2 = CM.observe(dict(a2, source=dict(a2["source"], sha256="s"))); o3 = CM.observe(dict(a3, source=dict(a3["source"], sha256="s")))
                self.assertEqual(o3["models"], o2["models"]); self.assertEqual(o3["day"], o2["day"]); self.assertEqual(o3["archive_id"], v3["archive_id"])
    def test_c18_live_archive_replayed_through_stage3_gives_the_same_assessment(self):
        """The real live archive (schema version 1, no location IDs in its answers). Its original bodies are replayed through a Stage 3 collection with the permanent location IDs
        added to each entry in request order (what a version 2/3 answer carries); classes, cell counts and every aligned value must equal the version 1 assessment of the original."""
        from pgforecast import pointids
        live = sorted((ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").glob("*.json.gz"))
        if not live: self.skipTest("no local live archive")
        src = live[0]; h0 = hashlib.sha256(src.read_bytes()).hexdigest(); old = RA.read_record(src)
        def with_ids(m):
            ents = json.loads(RA.decode_body(old["models"][m]["response"]))
            for k, e in zip(KEYS, ents): e["location_id"] = pointids.POINT_IDS[k]
            return json.dumps(ents)
        bodies = {m: with_ids(m) for m in old["models"]}
        start = RA.parse_utc(old["coverage"]["calculated_from_utc"]) - dt.timedelta(seconds=1)
        r = run_collect(self.base, spec=lambda m, n, cov: Resp(bodies[m]), clock=Clock(start)); new = AS.read_verified(r["path"])
        self.assertEqual(new["coverage"], old["coverage"])
        a_old, al_old = AL.assess_record(old, True); a_new, al_new = AL.assess_record(new, True, source={"stage3_verified": True})
        self.assertEqual(al_new, al_old); n = 0
        for m, x in a_old["models"].items():
            self.assertEqual(a_new["models"][m]["class"], x["class"], m)
            for p, pa in x["points"].items():
                q = a_new["models"][m]["points"][p]; n += 1; self.assertEqual(q["class"], "complete", (m, p))
                for k in ("class", "cells_ok", "cells_expected", "required_variables", "timestamps", "issues", "warnings"): self.assertEqual(q[k], pa[k], (m, p, k))
                self.assertEqual({v: (i["status"], i["ok"], i["null"]) for v, i in q["variables"].items()}, {v: (i["status"], i["ok"], i["null"]) for v, i in pa["variables"].items()}, (m, p))
        self.assertEqual(n, 21); self.assertEqual(sum(len(v) for pm in al_new.values() for pt in pm.values() for v in pt.values()), 88725)
        for m in bodies: self.assertEqual(RA.decode_body(new["models"][m]["response"]), bodies[m].encode())
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), h0)


# ---------- 19 operational collection untouched, safety ----------
class C19Operational(unittest.TestCase):
    def test_c19_operational_files_untouched(self):
        protected = ["src/pgforecast/rawfetch.py", "scripts/collect_forecasts.py", "scripts/wait_for_models.py", "scripts/daily_forecast.py",
                     "src/pgforecast/receta.py", "sites/bright.yaml", ".github/workflows/daily.yml", "scripts/fetch_era5.py", "scripts/write_suspended_page.py",
                     "src/pgforecast/opmode.py", "tests/test_rawfetch.py"]      # Stage 4 (2026-12-07, approved Decision 1): sourcetables.py and tests/test_sourcetables.py are changed on purpose (tests/test_stage4.py)
        r = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", *protected], cwd=ROOT, capture_output=True, text=True); self.assertEqual(r.stdout.strip(), "")
        r = subprocess.run(["git", "status", "--porcelain", "--", "forecast_archive", "observations", "predictions", "model_runs", "corrections", "docs"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "")
        wf = (ROOT / ".github" / "workflows" / "daily.yml").read_text()
        for needle in ("archivestore", "stage3", "collect_forecasts_stage1", "assess_stage2"): self.assertNotIn(needle, wf)
        import yaml; self.assertEqual(yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text())["operating_mode"], "collection_only")
    def test_c19_stage3_refuses_operational_folders_symlinks_and_github_actions(self):
        with tempfile.TemporaryDirectory() as d:
            fr = Path(d) / "repo"
            for n in RA.OPERATIONAL_DIRS: (fr / n).mkdir(parents=True)
            for n in RA.OPERATIONAL_DIRS:
                with self.assertRaises(ValueError, msg=n): AS.stage3_dirs(fr / n, fr, env={})
            (Path(d) / "via").mkdir(); (Path(d) / "via" / "stage3").symlink_to(fr / "forecast_archive", target_is_directory=True)
            with self.assertRaises(ValueError): AS.stage3_dirs(Path(d) / "via", fr, env={})
            (Path(d) / "via2" / "stage3").mkdir(parents=True); (Path(d) / "via2" / "stage3" / "work").symlink_to(fr / "predictions", target_is_directory=True)
            with self.assertRaises(ValueError): AS.stage3_dirs(Path(d) / "via2", fr, env={})
            with self.assertRaises(ValueError): AS.stage3_dirs(Path(d) / "ok", fr, env={"GITHUB_ACTIONS": "true"})
            for n in RA.OPERATIONAL_DIRS: self.assertEqual(list((fr / n).iterdir()), [], n)
            with self.assertRaises(ValueError): quiet(script("collect_forecasts_stage1").main, "bright", get=responder(), base=ROOT / "forecast_archive")


if __name__ == "__main__": unittest.main()
