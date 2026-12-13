"""TODO 47 (historical integrity Stage 7): BOM and Mystic collection with original-response preservation, validation, change records and recovery
(src/pgforecast/obsstore.py, scripts/collect_observations_integrity.py). Simulated responses only: no provider is contacted. Every file is written in a temporary
folder (TMPDIR). Compatibility with the OPERATIONAL collectors is checked by running them on the same simulated responses (collect_bom.py in a temporary copy of
the repository layout with a fake `requests`; collect_ffwx.collect() directly); neither operational script is modified.
"""
import contextlib, csv, datetime as dt, hashlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import integrity as I, obsstore as O  # noqa: E402

Z = ZoneInfo("Australia/Melbourne")
spec = importlib.util.spec_from_file_location("collect_ffwx_op", ROOT / "scripts/collect_ffwx.py"); CF = importlib.util.module_from_spec(spec); spec.loader.exec_module(CF)
NOW = dt.datetime(2026, 12, 12, 6, 0, tzinfo=dt.UTC)
CONTACT = "secret-contact-7f3a@example.invalid"


def bom_json(sid, end, n=6, temp=20.0, wmo=None, overrides=None):
    """BOM IDV60801-style JSON: n half-hourly rows ending at `end` (UTC), newest first, with nulls like the real feed."""
    rows = []
    for k in range(n):
        t = end - dt.timedelta(minutes=30 * k)
        r = {"sort_order": k, "wmo": int(wmo or sid), "name": "Test", "aifstime_utc": t.strftime("%Y%m%d%H%M%S"), "local_date_time_full": t.astimezone(Z).strftime("%Y%m%d%H%M%S"),
             "air_temp": round(temp + (t.hour * 60 + t.minute) / 1000, 3), "apparent_t": temp - 2, "dewpt": 9.5, "rel_hum": 46, "wind_dir": "WSW", "wind_spd_kmh": 15, "gust_kmh": None,
             "press_qnh": None, "press_msl": 1010.9, "rain_trace": "2.0", "cloud": "Partly cloudy", "vis_km": "20"}
        r.update((overrides or {}).get(k, {})); rows.append(r)
    return json.dumps({"observations": {"header": [{"refresh_message": "Issued at ..."}], "data": rows}}).encode()


def ffwx_csv(end_local, hours=24.2, step_s=11, wind=10.0, temp=20.0):
    """Mystic table.php CSV, newest first, local time (as tests/test_collect_ffwx.py)."""
    t1 = dt.datetime.fromisoformat(end_local); t0 = t1 - dt.timedelta(hours=hours); rows = []; t = t0
    while t <= t1: rows.append(t); t += dt.timedelta(seconds=step_s)
    head = "Date_Time,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,realQNH,Tempc,DewPoint"
    return (head + "\n" + "\n".join(f"{x:%Y-%m-%d %H:%M:%S},{wind},{wind * 1.5},{wind * 0.5},90,102400,{temp},10.0" for x in reversed(rows)) + "\n").encode()


class Resp:
    def __init__(self, status=200, content=b"", ctype="application/json"):
        self.status_code, self.content = status, content; self.headers = {"content-type": ctype, "Date": "Fri, 12 Dec 2026 06:00:00 GMT"}


def server(*responses):
    """get() returning the given responses in order (an Exception instance is raised). Records every call."""
    seq = list(responses); calls = []
    def get(url, params=None, headers=None, timeout=None):
        calls.append({"url": url, "params": params, "headers": headers}); r = seq.pop(0)
        if isinstance(r, BaseException): raise r
        return r
    get.calls = calls; return get


class Clock:
    def __init__(self, t): self.t = t
    def __call__(self): self.t += dt.timedelta(seconds=1); return self.t


def tmp(test, prefix="obs_"):
    b = Path(os.environ.get("TMPDIR", tempfile.gettempdir())); b.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(dir=b, prefix=prefix)); test.addCleanup(lambda: (subprocess.run(["chmod", "-R", "u+w", str(d)]), shutil.rmtree(d, True))); return d


def all_bytes(root):
    out = b""
    for d, _, fs in os.walk(root):
        for f in fs: out += (Path(d) / f).read_bytes()
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tmp(self); self.st = O.Store(self.dir / "store", clock=Clock(NOW)); self.log = []

    def bom(self, *responses, sid="94884"): return self.st.collect("bom", sid, server(*responses), log=self.log.append)
    def ffwx(self, *responses, sid="ffwx_1234"): return self.st.collect("ffwx", sid, server(*responses), log=self.log.append, contact=CONTACT)


class Compatibility(unittest.TestCase):
    """The table equals what the operational collectors write for the same responses."""

    def run_operational_bom(self, responses, sid):
        t = tmp(self, "opbom_"); (t / "scripts").mkdir(); (t / "sites").mkdir(); (t / "fake").mkdir()
        shutil.copy(ROOT / "scripts/collect_bom.py", t / "scripts/collect_bom.py"); (t / "sites/bright.yaml").write_text(f"bom_stations:\n  {sid}: Test\n")
        (t / "fake/requests.py").write_text(textwrap.dedent('''
            import json, os
            class _R:
                def __init__(self, b): self.content = b
                def raise_for_status(self): pass
                def json(self): return json.loads(self.content)
            def get(url, headers=None, timeout=None):
                return _R(open(os.environ["FAKE_BOM_BODY"], "rb").read())
            '''))
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}; env["PYTHONPATH"] = str(t / "fake")
        for i, body in enumerate(responses):
            (t / f"body{i}.json").write_bytes(body); env["FAKE_BOM_BODY"] = str(t / f"body{i}.json")
            r = subprocess.run([sys.executable, str(t / "scripts/collect_bom.py"), "bright"], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return (t / f"data/local_out/observations/{sid}.csv").read_bytes()

    def test_bom_table_identical_to_collect_bom(self):
        sid = "94884"; e1 = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)
        r1 = bom_json(sid, e1, n=8); r2 = bom_json(sid, e1 + dt.timedelta(hours=1), n=8, overrides={3: {"air_temp": 31.7, "cloud": None}})   # overlap, one revision, two new
        op = self.run_operational_bom([r1, r2], sid)
        st = O.Store(tmp(self) / "s", clock=Clock(NOW))
        for body in (r1, r2): self.assertEqual(st.collect("bom", sid, server(Resp(200, body)), log=lambda s: None)["classification"], O.COMPLETE)
        self.assertEqual(st.table_path(sid).read_bytes(), op, "byte-identical to the operational collector's file")
        rev = [c for _, c in st.changes(sid) if c["revised"]]; self.assertEqual(len(rev), 1)
        (k, v), = rev[0]["revised"].items(); self.assertNotEqual(v["old"]["air_temp"], v["new"]["air_temp"]); self.assertEqual(v["new"]["cloud"], "")

    def test_mystic_table_identical_to_collect_ffwx(self):
        r1 = ffwx_csv("2026-12-12 15:00:05"); r2 = ffwx_csv("2026-12-12 17:00:05", wind=12.0)          # 2 h later, overlapping, different values in the overlap
        op = tmp(self) / "op.csv"
        with contextlib.redirect_stdout(io.StringIO()):
            for body in (r1, r2): CF.collect(body.decode(), op, NOW)
        # each response is received when it was made (r1 at local 15:00, r2 at 17:00); review round 2: a response ending 2 h before its receipt does NOT
        # cover the requested 24 h and is partial (finding E), so the receipt times are stated instead of reusing one clock for both
        s = tmp(self) / "s"
        res = [O.Store(s, clock=Clock(t)).collect("ffwx", "ffwx_1234", server(Resp(200, b, "text/csv")), log=lambda s: None)
               for b, t in ((r1, NOW - dt.timedelta(hours=2)), (r2, NOW))]
        st = O.Store(s, clock=Clock(NOW))
        self.assertEqual([r["classification"] for r in res], [O.COMPLETE, O.COMPLETE])
        self.assertEqual(st.table_path("ffwx_1234").read_bytes(), op.read_bytes(), "byte-identical to the operational collector's file")
        self.assertGreater(res[1]["conflicts"], 0, "overlap with different values: kept as conflicts, not applied (append-only)")
        c = st.changes("ffwx_1234")[-1][1]; self.assertEqual(len(c["conflicts_not_applied"]), res[1]["conflicts"])

    def test_existing_tables_round_trip(self):
        for f in sorted((ROOT / "observations").glob("*.csv")):
            d = f.read_bytes(); self.assertEqual(O.table_text(O.read_table(d)), d, f.name)


class Classification(Base):
    E = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)

    def test_repeated_response_changes_nothing(self):
        body = bom_json("94884", self.E); self.bom(Resp(200, body)); t1 = self.st.table_path("94884").read_bytes()
        r = self.bom(Resp(200, body)); self.assertEqual((r["classification"], r["added"], r["revised"], r["repeated"]), (O.COMPLETE, 0, 0, 6))
        self.assertEqual(len(self.st.changes("94884")), 1, "no change record for a repeat"); self.assertEqual(self.st.table_path("94884").read_bytes(), t1)

    def test_failed_and_malformed_leave_the_table_and_keep_the_evidence(self):
        self.bom(Resp(200, bom_json("94884", self.E))); before = self.st.table_path("94884").read_bytes()
        cases = [(ConnectionError("down"), O.FAILED), (Resp(503, b"busy", "text/html"), O.FAILED), (Resp(200, b"<html>", "text/html"), O.MALFORMED),
                 (Resp(200, b"{not json", "application/json"), O.MALFORMED), (Resp(200, b'{"observations": {}}'), O.MALFORMED),
                 (Resp(200, b'{"observations": {"data": []}}'), O.MALFORMED), (Resp(200, bom_json("94884", self.E, wmo="94903")), O.MALFORMED)]
        for resp, want in cases:
            with self.subTest(repr(resp)[:40]):
                r = self.bom(resp); self.assertEqual(r["classification"], want); self.assertEqual(self.st.table_path("94884").read_bytes(), before)
        recs = [json.loads(self.st._read(rel)) for rel, _ in self.st._attempts("94884")]
        self.assertEqual([x["classification"] for x in recs], [O.COMPLETE] + [w for _, w in cases])
        self.assertIsNone(recs[1]["body"]); self.assertEqual(recs[1]["error"], "ConnectionError"); self.assertIsNone(recs[1]["response_complete_utc"])
        self.assertEqual(self.st._read(recs[3]["body"]), b"<html>", "the original body is kept byte for byte")
        self.assertTrue(self.st.verify()["consistent"])

    def test_row_validation_timestamps_identity_and_duplicates(self):
        bad = {1: {"local_date_time_full": "20261212150000"}, 2: {"aifstime_utc": "2026121X"}, 3: {"wmo": 94903}}
        r = self.bom(Resp(200, bom_json("94884", self.E, overrides=bad))); self.assertEqual((r["classification"], r["added"]), (O.PARTIAL, 3))
        a = json.loads(self.st._read(self.st._attempts("94884")[-1][0])); why = " ".join(x[1] for x in a["rejected"])
        for w in ("does not match aifstime_utc", "unreadable aifstime_utc", "station 94903"): self.assertIn(w, why)
        future = bom_json("94884", NOW + dt.timedelta(hours=1), n=6)            # 2 rows after receipt (beyond the 10 min allowance), 4 before
        cls, rows, rej, _ = O.parse_bom("94884", 200, "application/json", future, NOW)
        self.assertEqual((cls, len(rows), len(rej)), (O.PARTIAL, 4, 2)); self.assertIn("after receipt", rej[0][1])
        self.assertEqual(O.parse_bom("94884", 200, "application/json", bom_json("94884", NOW + dt.timedelta(hours=2), n=2), NOW)[0], O.MALFORMED, "no valid row")
        d = json.loads(bom_json("94884", self.E, n=3)); d["observations"]["data"].append(dict(d["observations"]["data"][0], air_temp=99.9))
        cls, rows, rej, _ = O.parse_bom("94884", 200, "application/json", json.dumps(d).encode(), NOW)
        self.assertEqual((cls, len(rows), len(rej)), (O.PARTIAL, 2, 2), "a time twice with different values: neither used")
        d["observations"]["data"][-1]["air_temp"] = d["observations"]["data"][0]["air_temp"]
        self.assertEqual(O.parse_bom("94884", 200, "application/json", json.dumps(d).encode(), NOW)[0], O.COMPLETE, "an identical repeat is not a conflict")
        d = json.loads(bom_json("94884", self.E, n=2))
        for x in d["observations"]["data"]: x.pop("wmo")
        cls, _, _, notes = O.parse_bom("94884", 200, "application/json", json.dumps(d).encode(), NOW)
        self.assertEqual(cls, O.COMPLETE); self.assertIn("absent in 2", notes[0])

    def test_missing_values_stay_empty(self):
        self.bom(Resp(200, bom_json("94884", self.E, n=1, overrides={0: {"air_temp": None, "wind_dir": None}})))
        row = next(csv.DictReader(io.StringIO(self.st.table_path("94884").read_text())))
        self.assertEqual((row["air_temp"], row["wind_dir"], row["gust_kmh"]), ("", "", ""))

    def test_mystic_request_versus_delivery_and_malformed(self):
        self.assertEqual(O.parse_ffwx(200, "text/csv", ffwx_csv("2026-12-12 15:00:05", hours=10), NOW)[0], O.PARTIAL)
        self.assertIn("start of the window not delivered: 72 bin(s)", " ".join(O.parse_ffwx(200, "text/csv", ffwx_csv("2026-12-12 15:00:05", hours=10), NOW)[3]))
        for body, ctype in [(b"Date_Time,Windspeedmph\n2026-12-12 10:00:00,1\n", "text/csv"), (b"", "text/csv"), (ffwx_csv("2026-12-12 15:00:05"), "text/html")]:
            self.assertEqual(O.parse_ffwx(200, ctype, body, NOW)[0], O.MALFORMED)
        lines = ffwx_csv("2026-12-12 15:00:05").split(b"\n"); lines[100] = b"garbage" + lines[100][19:]; b = b"\n".join(lines)
        cls, rows, rej, _ = O.parse_ffwx(200, "text/csv", b, NOW); self.assertEqual(cls, O.PARTIAL); self.assertIn("unreadable Date_Time", rej[0][1])
        late = ffwx_csv("2026-12-12 19:00:05")                                   # local 19:00 = 08:00 UTC, after the 06:00 UTC receipt
        cls, _, rej, _ = O.parse_ffwx(200, "text/csv", late, NOW); self.assertEqual(cls, O.PARTIAL); self.assertIn("after receipt", rej[-1][1])

    def test_contact_details_never_stored_or_printed(self):
        g = server(Resp(200, ffwx_csv("2026-12-12 15:00:05"), "text/csv"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out): self.st.collect("ffwx", "ffwx_1234", g, log=print, contact=CONTACT)
        self.assertIn(CONTACT, g.calls[0]["headers"]["User-Agent"], "sent to the station as before")
        self.assertNotIn(CONTACT.encode(), all_bytes(self.dir)); self.assertNotIn(CONTACT, out.getvalue() + " ".join(self.log))


class Recovery(Base):
    E = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)

    def crash_at(self, match):
        real = O.Store._publish
        def pub(self_, rel, data):
            if match(rel): raise KeyboardInterrupt(f"simulated crash before {rel}")
            return real(self_, rel, data)
        return mock.patch.object(O.Store, "_publish", pub)

    def test_crash_after_body_before_attempt_record(self):
        self.bom(Resp(200, bom_json("94884", self.E))); before = self.st.table_path("94884").read_bytes()
        with self.crash_at(lambda rel: rel.startswith("raw/") and rel.endswith(".json")), self.assertRaises(KeyboardInterrupt):
            self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        v = self.st.verify(); self.assertEqual(len(v["interrupted_attempts"]), 1); self.assertTrue(v["consistent"])
        self.assertEqual(self.st.table_path("94884").read_bytes(), before, "an attempt without its record is never used")
        self.assertEqual(self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))["added"], 2)

    def test_crash_after_attempt_record_is_replayed(self):
        self.bom(Resp(200, bom_json("94884", self.E)))
        with self.crash_at(lambda rel: rel.startswith("changes/")), self.assertRaises(KeyboardInterrupt):
            self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        self.assertEqual(len(self.st.changes("94884")), 1)
        acts = self.st.recover("94884"); self.assertIn("applied the recorded attempt", acts[-1])
        self.assertEqual(len(O.read_table(self.st.table_path("94884").read_bytes())), 8); self.assertEqual(self.st.recover("94884"), [], "idempotent")
        self.assertTrue(self.st.verify()["consistent"])

    def test_crash_after_change_record_before_table(self):
        self.bom(Resp(200, bom_json("94884", self.E))); before = self.st.table_path("94884").read_bytes()
        with mock.patch.object(O.Store, "_write_table", side_effect=KeyboardInterrupt("power loss")), self.assertRaises(KeyboardInterrupt):
            self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        self.assertEqual(self.st.table_path("94884").read_bytes(), before); self.assertFalse(self.st.verify()["consistent"])
        self.assertIn("completed the interrupted table replacement", self.st.recover("94884")[-1]); self.assertTrue(self.st.verify()["consistent"])

    def test_interrupted_table_write_leaves_no_partial_table(self):
        self.bom(Resp(200, bom_json("94884", self.E))); before = self.st.table_path("94884").read_bytes()
        real = os.replace
        with mock.patch.object(O.os, "replace", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        self.assertEqual(self.st.table_path("94884").read_bytes(), before); self.assertEqual(list((self.dir / "store/tables").glob(".*.part")), [])
        (self.dir / "store/tables/.94884.csv.abc.part").write_bytes(b"half")          # as left by a killed process
        acts = self.st.recover("94884"); self.assertTrue(any("quarantined" in a for a in acts)); self.assertTrue(self.st.verify()["consistent"])

    def test_killed_processes_recover_without_loss_or_duplication(self):
        """A child process is killed (os._exit) at each publication of a collection; the store then recovers and the final table equals an uninterrupted run."""
        bodies = [bom_json("94884", self.E + dt.timedelta(hours=h), n=8, temp=20 + h) for h in range(3)]
        ref = O.Store(tmp(self) / "ref", clock=Clock(NOW))
        for b in bodies: ref.collect("bom", "94884", server(Resp(200, b)), log=lambda s: None)
        for point in ("body", "json", "change", "table"):
            with self.subTest(point):
                d = tmp(self); [ (d / f"b{i}").write_bytes(b) for i, b in enumerate(bodies) ]
                code = textwrap.dedent(f'''
                    import sys, os, datetime as dt; sys.path[:0] = [{str(ROOT / "src")!r}, {str(ROOT / "tests")!r}]
                    from pgforecast import obsstore as O
                    from test_obsstore import Resp, server, Clock, NOW
                    st = O.Store({str(d / "s")!r}, clock=Clock(NOW + dt.timedelta(minutes=int(sys.argv[1]))))
                    if sys.argv[2] == "die":
                        real_pub, real_tab = O.Store._publish, O.Store._write_table
                        def pub(self, rel, data):
                            if ({point!r} == "body" and rel.endswith(".body")) or ({point!r} == "json" and rel.startswith("raw/") and rel.endswith(".json")) or ({point!r} == "change" and rel.startswith("changes/")):
                                real_pub(self, rel, data) if {point!r} != "body" else None; os._exit(9)
                            return real_pub(self, rel, data)
                        def tab(self, s, data): os._exit(9)
                        O.Store._publish = pub
                        if {point!r} == "table": O.Store._write_table = tab
                    st.collect("bom", "94884", server(Resp(200, open(sys.argv[3], "rb").read())), log=lambda s: None)
                    ''')
                def child(i, mode):
                    return subprocess.run([sys.executable, "-c", code, str(i), mode, str(d / f"b{i}")], capture_output=True, text=True).returncode
                self.assertEqual(child(0, "ok"), 0); self.assertEqual(child(1, "die"), 9); self.assertEqual(child(1, "ok"), 0); self.assertEqual(child(2, "ok"), 0)
                st = O.Store(d / "s", clock=Clock(NOW)); st.recover("94884")
                self.assertEqual(st.table_path("94884").read_bytes(), ref.table_path("94884").read_bytes(), point)
                self.assertTrue(st.verify()["consistent"], st.verify())
                seqs = [c["sequence"] for _, c in st.changes("94884")]; self.assertEqual(seqs, list(range(1, len(seqs) + 1)))

    def test_table_changed_outside_the_store_is_quarantined_and_rebuilt(self):
        self.bom(Resp(200, bom_json("94884", self.E))); good = self.st.table_path("94884").read_bytes()
        self.st.table_path("94884").write_bytes(good.replace(b"20.0", b"25.0", 1))
        self.assertFalse(self.st.verify()["consistent"])
        acts = self.st.recover("94884"); self.assertIn("CHANGED OUTSIDE THE STORE", acts[-1])
        self.assertEqual(self.st.table_path("94884").read_bytes(), good)
        q = list((self.dir / "store/quarantine").rglob("94884.csv")); self.assertEqual(len(q), 1); self.assertIn(b"25.0", q[0].read_bytes())
        self.st.table_path("94884").unlink(); self.assertIn("rebuilt missing table", self.st.recover("94884")[-1]); self.assertEqual(self.st.table_path("94884").read_bytes(), good)

    def test_damaged_records_stop_without_changes(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        rel, _ = self.st.changes("94884")[0]; p = self.dir / "store" / rel; os.chmod(p, 0o644); p.write_bytes(p.read_bytes().replace(b"WSW", b"ENE"))
        before = self.st.table_path("94884").read_bytes()
        with self.assertRaises(I.IntegrityError): self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=2))))
        self.assertEqual(self.st.table_path("94884").read_bytes(), before); self.assertFalse(self.st.verify()["consistent"])

    def test_one_collection_at_a_time(self):
        with self.st.lock():
            with self.assertRaises(I.Busy): self.bom(Resp(200, bom_json("94884", self.E)))
            with self.assertRaises(I.Busy): O.Store(self.dir / "store").recover("94884")


class AdoptAndRead(Base):
    def test_adopt_existing_table_then_extend(self):
        src = tmp(self) / "94884.csv"; shutil.copy(ROOT / "observations/94884.csv", src); orig = src.read_bytes()
        self.st.adopt("94884", src); self.assertEqual(self.st.table_path("94884").read_bytes(), orig)
        with self.assertRaises(I.IntegrityError): self.st.adopt("94884", src)
        last = max(O.read_table(orig)); e = dt.datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.UTC) + dt.timedelta(hours=1)
        clock_now = O.Store(self.dir / "store", clock=Clock(e + dt.timedelta(minutes=5)))
        r = clock_now.collect("bom", "94884", server(Resp(200, bom_json("94884", e, n=2))), log=lambda s: None); self.assertEqual(r["added"], 2)
        rec = clock_now.receipts("94884"); self.assertTrue(all(v is None for k, v in rec.items() if k <= last)); self.assertEqual(sum(v is not None for v in rec.values()), 2)
        self.assertEqual(src.read_bytes(), orig, "the adopted source file is never changed")
        bad = tmp(self) / "x.csv"; bad.write_text("a,b\n1,2\n")
        with self.assertRaises(ValueError): O.Store(tmp(self) / "s2").adopt("x", bad)


class CommandLine(unittest.TestCase):
    def cli(self, *args, get=None):
        spec = importlib.util.spec_from_file_location("coi", ROOT / "scripts/collect_observations_integrity.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()): rc = m.main(list(args), get=get)
        return rc, out.getvalue()

    def test_live_gate_isolation_and_exit_codes(self):
        d = tmp(self); calls = []
        def get(url, params=None, headers=None, timeout=None):
            calls.append(url)
            if "94903" in url: raise ConnectionError("one station down")
            if "freeflightwx" in url: return Resp(200, ffwx_csv("2026-12-12 15:00:05"), "text/csv")
            sid = url.rsplit(".", 2)[-2]; e = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
            return Resp(200, bom_json(sid, e, n=2))
        self.assertEqual(self.cli("--out", str(d / "s"), get=get)[0], 2); self.assertEqual(calls, [], "no --live: nothing requested")
        self.assertEqual(self.cli("--out", str(ROOT / "observations"), "--live", get=get)[0], 2, "never the committed observations/")
        rc, out = self.cli("--out", str(d / "s"), "--live", "--source", "bom", get=get)
        self.assertEqual(rc, 1); self.assertEqual(len(calls), 6, "one station failing does not stop the others"); self.assertIn("94903: failed", out)
        rc, out = self.cli("--out", str(d / "s"), "--recover-only"); self.assertEqual(rc, 0, out)



def ffwx_from_utc(end_utc, hours=24.2, step_s=11, wind=10.0, temp=20.0, skip=None):
    """Mystic CSV as a correct station clock writes it: readings every step_s seconds of REAL time, printed in Melbourne local time (so the clock repeats an hour
    when daylight saving ends and skips one when it starts). skip(t_utc) -> True leaves a reading out (a delivery gap)."""
    t = end_utc - dt.timedelta(hours=hours); rows = []
    while t <= end_utc:
        if not (skip and skip(t)): rows.append(t)
        t += dt.timedelta(seconds=step_s)
    head = "Date_Time,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,realQNH,Tempc,DewPoint"
    return (head + "\n" + "\n".join(f"{x.astimezone(Z):%Y-%m-%d %H:%M:%S},{wind},{wind * 1.5},{wind * 0.5},90,102400,{temp},10.0" for x in reversed(rows)) + "\n").encode()


def with_lines(body, extra, at=5):
    lines = body.decode().splitlines(); lines[at:at] = extra; return ("\n".join(lines) + "\n").encode()


def attempt(st, station):
    return json.loads(st._read(st._attempts(station)[-1][0]))


class ProviderDataErrors(Base):
    """Review round 1 finding D: invalid provider timestamps are rejected with their reason; a response that cannot be parsed is kept as evidence and classified,
    never an exception; conversion of valid readings is unchanged."""
    END = "2026-12-12 16:59:55"                                               # NOW is 17:00 local

    def test_invalid_calendar_dates_and_clock_times_mixed_with_valid_rows(self):
        bad = ["2026-12-32 16:00:00", "2026-02-30 12:00:00", "2026-13-01 12:00:00", "2026-12-12 25:00:00", "2026-12-12 10:61:00", "2026-12-12 10:00:60"]
        body = with_lines(ffwx_csv(self.END), [f"{b},10.0,15.0,5.0,90,102400,20.0,10.0" for b in bad])
        r = self.ffwx(Resp(200, body, "text/csv")); self.assertEqual(r["classification"], O.PARTIAL)
        a = attempt(self.st, "ffwx_1234"); why = [x[1] for x in a["rejected"]]
        self.assertEqual(len(why), 6); self.assertTrue(all("invalid calendar date or clock time" in w for w in why), why)
        self.assertEqual(self.st._read(a["body"]), body, "the malformed evidence is kept byte for byte")
        clean = O.Store(self.dir / "clean", clock=Clock(NOW)); clean.collect("ffwx", "ffwx_1234", server(Resp(200, ffwx_csv(self.END), "text/csv")), log=lambda s: None)
        self.assertEqual(self.st.table_path("ffwx_1234").read_bytes(), clean.table_path("ffwx_1234").read_bytes(), "valid readings convert exactly as before")
        self.assertTrue(self.st.verify()["consistent"])

    def test_only_invalid_times_is_malformed_with_evidence(self):
        body = b"Date_Time,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,realQNH,Tempc,DewPoint\n2026-12-32 16:00:00,1,1,1,90,102400,20,10\n2026-12-12 24:00:00,1,1,1,90,102400,20,10\n"
        r = self.ffwx(Resp(200, body, "text/csv")); self.assertEqual(r["classification"], O.MALFORMED)
        a = attempt(self.st, "ffwx_1234"); self.assertEqual(a["rejected_count"], 2); self.assertEqual(self.st._read(a["body"]), body)
        self.assertFalse(self.st.table_path("ffwx_1234").exists())

    def test_parser_exception_is_classified_and_published(self):
        with mock.patch.object(O, "parse_ffwx", side_effect=ValueError("day 32 must be in range")):
            r = self.ffwx(Resp(200, ffwx_csv(self.END), "text/csv"))
        self.assertEqual(r["classification"], O.MALFORMED)
        a = attempt(self.st, "ffwx_1234"); self.assertIn("could not be parsed: ValueError", a["notes"][0]); self.assertIsNotNone(self.st._read(a["body"]))
        with mock.patch.object(O, "parse_bom", side_effect=KeyError("observations")):
            self.assertEqual(self.bom(Resp(200, bom_json("94884", NOW)))["classification"], O.MALFORMED)

    def test_daylight_saving_start_and_end(self):
        # a correct clock around the start (2026-10-04 02:00 -> 03:00) and the end (2026-04-05 03:00 -> 02:00): no rejection, conversion as the operational collector
        for end in (dt.datetime(2026, 10, 4, 6, 0, 5, tzinfo=Z), dt.datetime(2026, 4, 5, 6, 0, 5, tzinfo=Z)):
            with self.subTest(end=end):
                e = end.astimezone(dt.UTC); body = ffwx_from_utc(e)
                st = O.Store(tmp(self) / "s", clock=Clock(e + dt.timedelta(seconds=5)))
                r = st.collect("ffwx", "ffwx_1234", server(Resp(200, body, "text/csv")), log=lambda s: None)
                self.assertEqual(r["classification"], O.COMPLETE, attempt(st, "ffwx_1234")["notes"]); self.assertEqual(attempt(st, "ffwx_1234")["rejected_count"], 0)
                op = tmp(self) / "op.csv"
                with contextlib.redirect_stdout(io.StringIO()): CF.collect(body.decode(), op, e)
                self.assertEqual(st.table_path("ffwx_1234").read_bytes(), op.read_bytes(), "identical to collect_ffwx across the transition")
                keys = sorted(O.read_table(op.read_bytes())); self.assertEqual(len(keys), len(set(keys)))
        # a clock reading inside the skipped hour cannot come from a correct clock: rejected with its reason, never converted onto another instant
        e = dt.datetime(2026, 10, 4, 6, 0, 5, tzinfo=Z).astimezone(dt.UTC)
        body = with_lines(ffwx_from_utc(e), ["2026-10-04 02:30:00,10.0,15.0,5.0,90,102400,20.0,10.0"])
        st = O.Store(tmp(self) / "s", clock=Clock(e + dt.timedelta(seconds=5)))
        self.assertEqual(st.collect("ffwx", "ffwx_1234", server(Resp(200, body, "text/csv")), log=lambda s: None)["classification"], O.PARTIAL)
        self.assertIn("does not exist in Australia/Melbourne", attempt(st, "ffwx_1234")["rejected"][0][1])

    def test_replay_of_a_recorded_attempt_with_invalid_rows(self):
        body = with_lines(ffwx_csv(self.END), ["2026-12-32 16:00:00,10.0,15.0,5.0,90,102400,20.0,10.0"])
        real = O.Store._publish
        def pub(self_, rel, data):
            if rel.startswith("changes/"): raise KeyboardInterrupt("crash before the change record")
            return real(self_, rel, data)
        with mock.patch.object(O.Store, "_publish", pub), self.assertRaises(KeyboardInterrupt): self.ffwx(Resp(200, body, "text/csv"))
        acts = self.st.recover("ffwx_1234"); self.assertTrue(any("applied the recorded attempt" in a for a in acts), acts)
        self.assertTrue(self.st.verify()["consistent"])

    def test_a_malformed_station_does_not_stop_the_others(self):
        d = tmp(self); calls = []
        def get(url, params=None, headers=None, timeout=None):
            calls.append(url)
            if "freeflightwx" in url: return Resp(200, ffwx_csv("2026-12-12 16:59:55"), "text/csv")
            sid = url.rsplit(".", 2)[-2]; return Resp(200, bom_json(sid, dt.datetime.now(dt.UTC).replace(second=0, microsecond=0) - dt.timedelta(minutes=30), n=4))
        spec = importlib.util.spec_from_file_location("coi", ROOT / "scripts/collect_observations_integrity.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        with mock.patch.object(O, "parse_ffwx", side_effect=RuntimeError("parser broke")), contextlib.redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            rc = m.main(["--out", str(d / "s"), "--live"], get=get)
        self.assertEqual(rc, 1); self.assertEqual(len(calls), 7, "every station was requested")
        st = O.Store(d / "s"); self.assertEqual(attempt(st, "ffwx_1234")["classification"], O.MALFORMED)
        self.assertTrue(all(attempt(st, sid)["classification"] in (O.COMPLETE, O.COVERAGE_UNKNOWN) for sid in ("94884", "94889", "94903", "94905", "94906", "94908")))


class DeliveryCoverage(Base):
    """Review round 1 finding E: freshness and delivery coverage, judged only with approved expectations; unknown where none exists."""

    def bom_at(self, end, n=6, step=30, sid="94884", clock=None, skip=()):
        rows = json.loads(bom_json(sid, end, n=n)); data = []
        for k in range(n):
            t = end - dt.timedelta(minutes=step * k)
            if k in skip: continue
            data.append(dict(rows["observations"]["data"][0], aifstime_utc=t.strftime("%Y%m%d%H%M%S"), local_date_time_full=t.astimezone(Z).strftime("%Y%m%d%H%M%S"),
                             air_temp=round(20 + k / 10, 1)))
        rows["observations"]["data"] = data
        st = O.Store(tmp(self) / "s", clock=Clock(clock or NOW)) if clock else self.st
        body = json.dumps(rows).encode(); r = st.collect("bom", sid, server(Resp(200, body)), log=lambda s: None)
        return r, attempt(st, sid), st, body

    def test_constants_are_the_operational_gap_check(self):
        spec = importlib.util.spec_from_file_location("chk", ROOT / "scripts/check_observations.py"); m = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "argv", ["check_observations.py"]): spec.loader.exec_module(m)
        self.assertEqual((O.BOM_MAX_GAP, O.BOM_SPARSE), (m.max_gap, m.SPARSE))
        self.assertIn("timedelta(hours=12)", (ROOT / "scripts/check_observations.py").read_text())

    def test_bom_freshness(self):
        for age_h, want in ((0.5, O.COMPLETE), (11, O.COMPLETE), (13, O.PARTIAL), (24 * 30, O.PARTIAL)):
            with self.subTest(age_h=age_h):
                r, a, st, _ = self.bom_at(NOW - dt.timedelta(hours=age_h), clock=NOW)
                self.assertEqual(r["classification"], want, a["coverage"]); self.assertEqual(a["coverage"]["status"], "covered" if want == O.COMPLETE else "not_covered")
                if want == O.PARTIAL: self.assertIn("stale", a["coverage"]["reasons"][0])
                self.assertEqual(len(O.read_table(st.table_path("94884").read_bytes())), 6, "valid historical evidence is kept even when stale")

    def test_bom_internal_gap(self):
        r, a, _, _ = self.bom_at(NOW - dt.timedelta(minutes=30), n=12, clock=NOW, skip=range(3, 10))   # 4 h between readings 2 and 10
        self.assertEqual(r["classification"], O.PARTIAL); self.assertIn("gap of 4.0 h", a["coverage"]["reasons"][0])
        r, a, _, _ = self.bom_at(NOW - dt.timedelta(minutes=30), n=12, clock=NOW, skip=range(3, 7))    # 2.5 h: within the 3 h limit
        self.assertEqual(r["classification"], O.COMPLETE, a["coverage"])

    def test_bom_reporting_frequencies(self):
        r, a, _, _ = self.bom_at(NOW - dt.timedelta(minutes=10), n=18, step=10, clock=NOW)               # a ten-minute station
        self.assertEqual((r["classification"], a["coverage"]["median_step_minutes"]), (O.COMPLETE, 10.0))
        r, a, st, _ = self.bom_at(NOW - dt.timedelta(hours=3), n=3, step=24 * 60, clock=NOW)            # about one reading a day (Benalla)
        self.assertEqual(r["classification"], O.COVERAGE_UNKNOWN); self.assertIn("sparse station", a["coverage"]["reasons"][0])
        self.assertEqual(len(O.read_table(st.table_path("94884").read_bytes())), 3, "rows are applied; only completeness is not asserted")
        r, a, _, _ = self.bom_at(NOW - dt.timedelta(minutes=30), n=1, clock=NOW)
        self.assertEqual(r["classification"], O.COVERAGE_UNKNOWN); self.assertIn("one reading", a["coverage"]["reasons"][0])

    def test_bom_legitimate_and_stuck_repeated_responses(self):
        body = bom_json("94884", NOW - dt.timedelta(minutes=30))
        st = O.Store(tmp(self) / "s", clock=Clock(NOW))
        self.assertEqual(st.collect("bom", "94884", server(Resp(200, body)), log=lambda s: None)["classification"], O.COMPLETE)
        later = O.Store(st.root, clock=Clock(NOW + dt.timedelta(minutes=20)))
        r = later.collect("bom", "94884", server(Resp(200, body)), log=lambda s: None)
        self.assertEqual((r["classification"], r["repeated"], r["added"]), (O.COMPLETE, 6, 0), "the feed not updated yet: a legitimate repeat")
        stuck = O.Store(st.root, clock=Clock(NOW + dt.timedelta(hours=14)))
        r = stuck.collect("bom", "94884", server(Resp(200, body)), log=lambda s: None)
        self.assertEqual(r["classification"], O.PARTIAL, "the same response 14 h later is stale"); self.assertEqual(len(st.changes("94884")), 1)

    def mystic(self, body, clock=NOW):
        st = O.Store(tmp(self) / "m", clock=Clock(clock)); r = st.collect("ffwx", "ffwx_1234", server(Resp(200, body, "text/csv")), log=lambda s: None)
        return r, attempt(st, "ffwx_1234"), st

    def test_mystic_fresh_full_window_is_complete(self):
        r, a, _ = self.mystic(ffwx_csv("2026-12-12 16:59:55"))
        self.assertEqual(r["classification"], O.COMPLETE); self.assertEqual(a["coverage"]["expected_bins"], a["coverage"]["covered_bins"])
        self.assertEqual(a["coverage"]["expected_bins"], 143)

    def test_mystic_stale_response(self):
        old = (NOW - dt.timedelta(days=30)).astimezone(Z).strftime("%Y-%m-%d %H:%M:%S")
        r, a, st = self.mystic(ffwx_csv(old))
        self.assertEqual(r["classification"], O.PARTIAL); self.assertIn("stale or empty", a["coverage"]["reasons"][0])
        self.assertGreater(len(O.read_table(st.table_path("ffwx_1234").read_bytes())), 100, "the month-old valid rows are kept as evidence")

    def test_mystic_internal_gap_and_boundaries(self):
        gap = ffwx_from_utc(NOW - dt.timedelta(seconds=5), skip=lambda t: dt.datetime(2026, 12, 11, 15, tzinfo=dt.UTC) <= t < dt.datetime(2026, 12, 11, 23, tzinfo=dt.UTC))
        r, a, _ = self.mystic(gap); self.assertEqual(r["classification"], O.PARTIAL); self.assertIn("internal gap(s): 48 bin(s)", " ".join(a["coverage"]["reasons"]))
        r, a, _ = self.mystic(ffwx_from_utc(NOW - dt.timedelta(seconds=5), hours=20)); self.assertIn("start of the window not delivered", a["coverage"]["reasons"][0])
        r, a, _ = self.mystic(ffwx_from_utc(NOW - dt.timedelta(minutes=35), hours=24)); self.assertEqual(r["classification"], O.PARTIAL)
        self.assertIn("end of the window not delivered: 3 bin(s)", a["coverage"]["reasons"][0]); self.assertIn("upload latency unknown", a["coverage"]["reasons"][0])
        small = ffwx_from_utc(NOW - dt.timedelta(seconds=5), skip=lambda t: dt.datetime(2026, 12, 12, 1, tzinfo=dt.UTC) <= t < dt.datetime(2026, 12, 12, 1, 10, tzinfo=dt.UTC))
        r, a, _ = self.mystic(small); self.assertIn("internal gap(s): 1 bin(s)", " ".join(a["coverage"]["reasons"]), "even one missing bin is reported, no tolerance invented")

    def test_mystic_thinned_bins_inside_the_window(self):
        def thin(t): return dt.datetime(2026, 12, 12, 1, tzinfo=dt.UTC) <= t < dt.datetime(2026, 12, 12, 2, tzinfo=dt.UTC) and t.second % 55 > 5   # ~1 reading per 55 s
        r, a, _ = self.mystic(ffwx_from_utc(NOW - dt.timedelta(seconds=5), skip=thin))
        self.assertEqual(r["classification"], O.PARTIAL); self.assertIn("delivered thinned only", " ".join(a["coverage"]["reasons"]))

    def test_mystic_legitimate_repeat(self):
        body = ffwx_csv("2026-12-12 16:59:55"); st = O.Store(tmp(self) / "m", clock=Clock(NOW))
        res = [st.collect("ffwx", "ffwx_1234", server(Resp(200, body, "text/csv")), log=lambda s: None) for _ in range(2)]
        self.assertEqual([r["classification"] for r in res], [O.COMPLETE, O.COMPLETE]); self.assertEqual(res[1]["added"], 0)


class VerifiedRetrievalIntegrity(Base):
    """Review round 1 finding F: as_known_at / receipts / verify respect the evidence behind every change record."""
    E = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)
    LATER = NOW + dt.timedelta(days=1)

    def body_path(self, station="94884", i=-1):
        return self.dir / "store" / attempt(self.st, station)["body"] if i == -1 else self.dir / "store" / json.loads(self.st._read(self.st._attempts(station)[i][0]))["body"]

    def damage(self, p, how="flip"):
        os.chmod(p, 0o644)
        if how == "flip": b = bytearray(p.read_bytes()); b[10] ^= 0xFF; p.write_bytes(bytes(b))
        else: p.unlink()

    def test_corrupted_and_missing_body(self):
        for how in ("flip", "delete"):
            with self.subTest(how=how):
                self.setUp(); self.bom(Resp(200, bom_json("94884", self.E)))
                self.assertEqual(len(self.st.as_known_at("94884", self.LATER)[0]), 6)
                self.damage(self.body_path(), how)
                self.assertFalse(self.st.verify()["consistent"])
                rows, ex = self.st.as_known_at("94884", self.LATER)
                self.assertEqual(rows, {}, "damaged evidence is never served as verified"); (k, n), = ex.items()
                self.assertTrue(k.startswith("unsupported_evidence: changes/94884/000001_")); self.assertEqual(n, 6)
                self.assertTrue(all(v is None for v in self.st.receipts("94884").values()), "no receipt time is claimed for unsupported rows")

    def test_damaged_attempt_record(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.damage(self.dir / "store" / self.st._attempts("94884")[-1][0])
        rows, ex = self.st.as_known_at("94884", self.LATER); self.assertEqual(rows, {}); self.assertIn("attempt record", next(iter(ex)))
        self.assertFalse(self.st.verify()["consistent"])

    def test_unaffected_observations_are_still_served(self):
        self.bom(Resp(200, bom_json("94884", self.E)))                                       # change 1: 6 rows
        later = O.Store(self.dir / "store", clock=Clock(NOW + dt.timedelta(hours=1)))
        later.collect("bom", "94884", server(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1), overrides={2: {"air_temp": 33.3}}))), log=lambda s: None)
        c2 = self.st.changes("94884")[-1][1]; self.assertEqual((len(c2["added"]), len(c2["revised"])), (2, 1))
        revised = next(iter(c2["revised"])); old_value = c2["revised"][revised]["old"]["air_temp"]
        self.bom(Resp(200, bom_json("94889", self.E)), sid="94889")                          # another station
        self.damage(self.dir / "store" / json.loads(self.st._read(self.st._attempts("94884")[-1][0]))["body"])
        rows, ex = self.st.as_known_at("94884", self.LATER)
        self.assertEqual(len(rows), 5, "change 1's rows minus the one change 2 revised"); self.assertNotIn(revised, rows, "a superseded value is never served as current")
        self.assertNotIn(old_value, {r["air_temp"] for k, r in rows.items() if k == revised})
        self.assertEqual(sum(v for k, v in ex.items() if k.startswith("unsupported_evidence")), 3)
        rows, ex = self.st.as_known_at("94884", T_before(c2)); self.assertEqual(len(rows), 6, "before change 2 arrived it is irrelevant")
        self.assertEqual(len(self.st.as_known_at("94889", self.LATER)[0]), 6, "other stations unaffected")

    def test_damaged_change_record_refuses_the_station(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.bom(Resp(200, bom_json("94889", self.E)), sid="94889")
        self.damage(self.dir / "store" / self.st.changes("94884")[-1][0])
        with self.assertRaises(I.IntegrityError): self.st.as_known_at("94884", self.LATER)
        self.assertEqual(len(self.st.as_known_at("94889", self.LATER)[0]), 6)

    def test_interrupted_publication_then_recovery(self):
        self.bom(Resp(200, bom_json("94884", self.E))); real = I.Dataset.publish
        def crash(self_, rel, write, fault=None):
            f = (lambda pt: (_ for _ in ()).throw(KeyboardInterrupt("killed")) if pt == "after_link" else None) if rel.startswith("changes/") else fault
            return real(self_, rel, write, fault=f)
        later = O.Store(self.dir / "store", clock=Clock(NOW + dt.timedelta(hours=1)))
        with mock.patch.object(I.Dataset, "publish", crash), self.assertRaises(KeyboardInterrupt):
            later.collect("bom", "94884", server(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1)))), log=lambda s: None)
        rows, ex = self.st.as_known_at("94884", self.LATER)
        self.assertEqual(len(rows), 6, "the interrupted change is not served; the earlier one is"); self.assertFalse(self.st.verify()["consistent"])
        acts = self.st.recover("94884"); self.assertTrue(any("completed" in a for a in acts), acts)
        self.assertTrue(self.st.verify()["consistent"]); self.assertEqual(len(self.st.as_known_at("94884", self.LATER)[0]), 8, "after recovery the new rows are served")

    def test_unreadable_intent_refuses(self):
        self.bom(Resp(200, bom_json("94884", self.E)))
        bad = self.dir / "store/.integrity/intents/deadbeef.json"; bad.parent.mkdir(parents=True, exist_ok=True); bad.write_text("{garbage")
        with self.assertRaises(I.IntegrityError): self.st.as_known_at("94884", self.LATER)
        self.assertFalse(self.st.verify()["consistent"])
        bad.unlink(); self.assertEqual(len(self.st.as_known_at("94884", self.LATER)[0]), 6)


class RecoveryWithCompromisedEvidence(Base):
    """Review round 2 finding I: recovery (explicit, and the automatic recovery before every collection) never rebuilds, replaces or extends a station's table
    on change records whose evidence fails verification; it reports the affected evidence, changes nothing and keeps everything; other stations continue."""
    E = dt.datetime(2026, 12, 12, 4, 0, tzinfo=dt.UTC)
    LATER = NOW + dt.timedelta(days=1)

    def damage(self, p, how="flip"): VerifiedRetrievalIntegrity.damage(self, p, how)
    def body(self, station="94884"): return self.dir / "store" / attempt(self.st, station)["body"]
    def table(self, station="94884"): return self.st.table_path(station)
    def snapshot(self): return {str(p.relative_to(self.dir)): p.read_bytes() for p in (self.dir / "store").rglob("*") if p.is_file() and ".collect.lock" not in p.name}

    def refused(self, fn, *needles):
        with self.assertRaises(I.IntegrityError) as cm: fn()
        for n in ("recovery and collection refused", "not intact") + needles: self.assertIn(n, str(cm.exception))
        return str(cm.exception)

    def test_corrupted_and_missing_body_with_missing_table(self):
        for how in ("flip", "delete"):
            with self.subTest(how=how):
                self.setUp(); self.bom(Resp(200, bom_json("94884", self.E))); self.damage(self.body(), how)
                self.assertFalse(self.st.verify()["consistent"]); self.table().unlink(); before = self.snapshot()
                msg = self.refused(lambda: self.st.recover("94884"), "changes/94884/000001_", "response body", "table (missing)")
                self.assertFalse(self.table().exists(), "no table is rebuilt from damaged evidence"); self.assertEqual(self.snapshot(), before, "nothing changed, nothing deleted")
                self.assertEqual(self.st.as_known_at("94884", self.LATER)[0], {}); self.assertIn("evidence not intact", " ".join(self.st.verify()["problems"]))
                self.assertIn("not rebuilt", msg)

    def test_damaged_attempt_record(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.damage(self.dir / "store" / self.st._attempts("94884")[-1][0]); self.table().unlink()
        self.refused(lambda: self.st.recover("94884"), "attempt record"); self.assertFalse(self.table().exists())

    def test_existing_table_is_kept_not_rebuilt(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.damage(self.body()); kept = self.table().read_bytes()
        self.refused(lambda: self.st.recover("94884"), "table (present)"); self.assertEqual(self.table().read_bytes(), kept)
        self.table().write_bytes(kept + b"edited outside the store\n"); before = self.snapshot()           # also changed outside the store
        self.refused(lambda: self.st.recover("94884")); self.assertEqual(self.snapshot(), before, "not quarantined or rebuilt while the evidence is damaged")

    def test_interrupted_table_replacement(self):
        self.bom(Resp(200, bom_json("94884", self.E))); before = self.table().read_bytes()
        with mock.patch.object(O.Store, "_write_table", side_effect=KeyboardInterrupt("power loss")), self.assertRaises(KeyboardInterrupt):
            self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))
        self.damage(self.body())                                              # the evidence of the interrupted change
        self.refused(lambda: self.st.recover("94884"), "changes/94884/000002_"); self.assertEqual(self.table().read_bytes(), before, "the replacement is not completed")
        rows, ex = self.st.as_known_at("94884", self.LATER); self.assertEqual(len(rows), 6, "change 1's intact rows are served")
        self.assertEqual([n for k, n in ex.items() if k.startswith("unsupported_evidence: changes/94884/000002_")], [2], "change 2's two new rows are withheld")

    def test_subsequent_collection_after_detected_corruption(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.damage(self.body()); before = self.snapshot(); calls = []
        def get(url, params=None, headers=None, timeout=None): calls.append(url); return Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1)))
        self.refused(lambda: self.st.collect("bom", "94884", get, log=lambda s: None))
        self.assertEqual(calls, [], "refused before any request"); self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.bom(Resp(200, bom_json("94889", self.E)), sid="94889")["added"], 6, "another station collects normally")

    def test_successful_recovery_when_all_evidence_is_intact(self):
        self.bom(Resp(200, bom_json("94884", self.E))); want = self.table().read_bytes(); self.table().unlink()
        self.assertIn("rebuilt missing table", self.st.recover("94884")[-1]); self.assertEqual(self.table().read_bytes(), want)
        self.assertTrue(self.st.verify()["consistent"]); self.assertEqual(self.bom(Resp(200, bom_json("94884", self.E + dt.timedelta(hours=1))))["added"], 2)

    def test_restored_evidence_allows_recovery_again(self):
        self.bom(Resp(200, bom_json("94884", self.E))); p = self.body(); good = p.read_bytes(); self.damage(p); self.table().unlink()
        self.refused(lambda: self.st.recover("94884")); p.write_bytes(good)                                  # e.g. restored from a backup by a person
        self.assertIn("rebuilt missing table", self.st.recover("94884")[-1]); self.assertEqual(len(self.st.as_known_at("94884", self.LATER)[0]), 6)

    def test_unaffected_stations_and_command_line(self):
        self.bom(Resp(200, bom_json("94884", self.E))); self.bom(Resp(200, bom_json("94889", self.E)), sid="94889")
        self.damage(self.body()); self.table("94884").unlink(); self.table("94889").unlink()
        rc, out = CommandLine.cli(self, "--out", str(self.dir / "store"), "--recover-only")
        self.assertEqual(rc, 4, out); self.assertIn("94884: STORE PROBLEM", out); self.assertIn("94889: rebuilt missing table", out)
        self.assertFalse(self.table("94884").exists()); self.assertEqual(len(self.st.as_known_at("94889", self.LATER)[0]), 6)
        calls = []
        def get(url, params=None, headers=None, timeout=None):
            calls.append(url)
            if "freeflightwx" in url: return Resp(200, ffwx_csv("2026-12-12 15:00:05"), "text/csv")
            return Resp(200, bom_json(url.rsplit(".", 2)[-2], dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1), n=2))
        rc, out = CommandLine.cli(self, "--out", str(self.dir / "store"), "--live", "--source", "bom", get=get)
        self.assertEqual(rc, 4, out); self.assertIn("94884: STORE PROBLEM, nothing changed", out)
        self.assertEqual(len(calls), 5, "the other five BOM stations are still collected"); self.assertFalse(any("94884" in u for u in calls))


def T_before(change):
    return dt.datetime.fromisoformat(change["receipt_utc"].replace("Z", "+00:00")) - dt.timedelta(seconds=1)


if __name__ == "__main__":
    unittest.main()
