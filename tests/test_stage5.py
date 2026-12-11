"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_stage5 -v
Collection-integrity Stage 5 (verification only, local, NOT deployment evidence): integrated regression and failure testing of Stages 1-4 as ONE chain
    collector (scripts/collect_forecasts_stage1.py, simulated provider) -> Stage 3 archive (verified) -> Stage 2 assessment + monitoring (scripts/assess_stage2.py)
    -> Stage 4 source table (sourcetables.build / forecast_archive, verification gate) -> time gate 'received' (timegate.classify)
The per-stage behaviour is already tested in test_rawarchive, test_rawalign, test_covmonitor, test_stage2_corrections, test_stage3*, test_stage4*; this module only adds what those do not
cover: the stages run in sequence on the same files, with the values, locations, timestamps and provenance checked at the END of the chain against what the simulated provider sent.
Every provider answer is simulated (fixtures from tests/test_rawalign.py and tests/test_stage3.py); a module-wide guard makes any socket connection fail, so no test can reach the
network. Each test uses its own temporary project folder; the real archives are only read (WorkflowReplay and RealArchives copy them first).
The workflow replay (class WorkflowReplay) runs tests/stage5_workflow_replay.py, which replays .github/workflows/daily.yml in a throw-away clone of the committed HEAD."""
import datetime as dt, gzip, hashlib, json, os, shutil, socket, subprocess, sys, tempfile, unittest
from pathlib import Path
import requests
from tests.test_rawalign import KEYS, PTS, NOW, Clock, entries, record, VARS
from tests.test_stage3 import Resp, responder, script, quiet, assess_script, child, published, hashes
from tests.test_stage4 import Project
from pgforecast import archivesrc as AR, archivestore as AS, covmonitor as CM, pointids, rawalign as AL, rawarchive as RA, receta, sourcetables as ST, timegate as TG

ROOT = Path(__file__).resolve().parent.parent
MODELS = receta.MODELS_DAILY
LIMITS = AL.KNOWN_LIMITATIONS
_real_connect = {}


def setUpModule():
    """No live request is possible from this module: every socket connection attempt raises."""
    def refuse(*a, **k): raise OSError("Stage 5 tests: network access is blocked (simulated providers only)")
    _real_connect["socket"] = socket.socket.connect; _real_connect["cc"] = socket.create_connection
    socket.socket.connect = refuse; socket.create_connection = refuse


def tearDownModule():
    socket.socket.connect = _real_connect["socket"]; socket.create_connection = _real_connect["cc"]


class MicroClock(Clock):
    """Like the fixture clock but every reading also moves 123,457 microseconds, so timestamps carry microseconds (the time gate must keep them through the database)."""
    def __call__(self): self.t += dt.timedelta(seconds=1, microseconds=123457); return self.t


LATEST = {"ncep_gfs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T08:20Z", "status": "newest"},
          "ecmwf_ifs025": {"run_init_utc": "2026-12-06T00:00Z", "available_utc": "2026-12-06T07:20Z", "status": "newest"},
          "dwd_icon": {"run_init_utc": "2026-12-06T06:00Z", "available_utc": "2026-12-06T08:40Z", "status": "OLDER-THAN-EXPECTED"}}
LOG_HEADER = "checked_utc,model,run_init_utc,available_utc,delay_h,waited_min,status\n"


def expected_value(model, point, var, hour_index):
    """What the simulated provider sent (tests/test_rawalign.entries): None for the model's known limitations, else 1000*point index + 10*variable index + hour index."""
    if var in LIMITS[model]: return None
    return float(1000 * KEYS.index(point) + 10 * VARS.index(var) + hour_index)


class Chain(Project):
    """A temporary project: forecast_archive/ (original format) and data/local_out (stage folders). collect -> assess -> build -> read, each through its real entry point."""
    def collect(self, spec=None, clock=None, latest=None, log_rows=None):
        if latest is not None:
            d = self.out / "model_runs"; d.mkdir(exist_ok=True); (d / "latest.json").write_text(json.dumps(latest))
            (d / "log.csv").write_text(LOG_HEADER + "".join(log_rows or []))
        before = set(published(self.out)) if (self.out / "stage3" / "raw_archive_v3").is_dir() else set()
        rc, text = quiet(script("collect_forecasts_stage1").main, "bright", get=responder(spec), sleep=lambda s: None, clock=clock or Clock(), base=self.out)
        new = sorted(set(published(self.out)) - before)
        return rc, text, new
    def assess(self): rc, text = assess_script(self.out); return rc, text
    def chain_read(self, cols=VARS):
        """Build (a no-op {} when nothing changed) and read through the gated loader. Variable columns exist only once some source supplied values for them, so only those are asked for."""
        self.assertIn(self.build(), ({"archive": []}, {}), getattr(self, "log", None)); ST.forget_freshness()
        have = {r[1] for r in self.con().execute("PRAGMA table_info(src_forecast_archive)")}
        return ST.forecast_archive([c for c in cols if c in have], root=self.root)
    def rows_of(self, df, path):
        aid = AS.read_verified(path)["archive_id"]; return df[df["source_id"] == "v3:" + aid]
    def check_values(self, g, cov_start, models=None, points=None):
        """Every value of g equals what the provider sent for that (model, point, variable, hour); returns the number of values compared."""
        n = 0
        for row in g.itertuples(index=False):
            h = int((row.valid_time_utc.to_pydatetime() - cov_start).total_seconds() // 3600)
            for v in VARS:
                got = getattr(row, v, None); want = expected_value(row.model, row.point_key, v, h)
                if want is None: self.assertTrue(got is None or got != got, (row.model, row.point_key, v, h, got)); continue      # None or NaN
                self.assertEqual(got, want, (row.model, row.point_key, v, h)); n += 1
        return n


# ---------- 1 end-to-end collection ----------
class S1EndToEnd(Chain):
    def test_s1_full_chain_values_locations_timestamps_provenance(self):
        self.hist("2026-12-05T2045Z.json.gz", fetched="2026-12-05T20:45:01.500000+00:00")
        log = ["2026-12-06T08:46Z,ncep_gfs025,2026-12-06T00:00Z,2026-12-06T08:20Z,8.33,0,newest\n"]
        rc, text, new = self.collect(clock=MicroClock(NOW), latest=LATEST, log_rows=log)
        self.assertEqual(rc, 0, text); self.assertEqual(len(new), 1); path = new[0]; rec = AS.read_verified(path); h_archive = hashlib.sha256(path.read_bytes()).hexdigest()
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt)
        a = json.loads(self.stem_assessment(path).read_text())
        self.assertEqual({m: x["class"] for m, x in a["models"].items()}, {m: "complete" for m in MODELS})
        st = json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text()); self.assertIn(rec["archive_id"], st["archives"]); self.assertNotIn("suspended", st)
        df = self.chain_read(); g = self.rows_of(df, path)
        cov = rec["coverage"]; start = RA.parse_utc(cov["start_utc"]); n_hours = cov["hours_required"] + 1              # the inclusive end hour is kept (Stage 1 live finding)
        self.assertEqual(n_hours, 169)
        # locations and hours: every model x every requested point x every hour, nothing more, nothing missing
        for m in MODELS:
            gm = g[g["model"] == m]; self.assertEqual(sorted(gm["point_key"].unique()), sorted(KEYS), m)
            for p in KEYS:
                t = list(gm[gm["point_key"] == p]["valid_time_utc"])
                self.assertEqual([x.to_pydatetime() for x in t], [start + dt.timedelta(hours=k) for k in range(n_hours)], (m, p))
        self.assertEqual(len(g), len(MODELS) * len(KEYS) * n_hours)
        # weather values: every value at the end of the chain equals what the provider sent for that point, variable and hour; limitation variables stay empty
        n = self.check_values(g, start); want_n = sum((len(VARS) - len(LIMITS[m])) * len(KEYS) * n_hours for m in MODELS); self.assertEqual(n, want_n)
        _, al = AL.assess_record(rec, True, source={"stage3_verified": True}); self.assertEqual(n, sum(len(s) for pm in al.values() for pv in pm.values() for s in pv.values()))
        # provenance and timestamps
        self.assertEqual(set(g["schema_version"]), {3}); self.assertEqual(set(g["archive_file"]), {path.name}); self.assertEqual(set(g["point_class"]), {"complete"})
        self.assertTrue(g["issue_time_utc"].isna().all())                                       # confirmed issue time: never set
        for m in MODELS:
            ts = rec["models"][m]["timestamps"]; gm = g[g["model"] == m]
            self.assertEqual({x.isoformat() for x in gm["request_start_utc"]}, {RA.parse_utc(ts["request_start_utc"]).isoformat()})
            self.assertEqual({x.isoformat() for x in gm["response_complete_utc"]}, {RA.parse_utc(ts["response_complete_utc"]).isoformat()})
            self.assertNotEqual(gm["response_complete_utc"].iloc[0].microsecond, 0)                 # microseconds survive the database
            self.assertLess(gm["request_start_utc"].iloc[0], gm["response_complete_utc"].iloc[0])
            init = RA.parse_utc(ts["reported_init_time"]["utc"]); self.assertEqual(ts["reported_init_time"]["kind"], "reported")
            self.assertTrue((gm[gm["valid_time_utc"] >= init]["reported_issue_time_utc"] == init).all()); self.assertTrue(gm[gm["valid_time_utc"] < init]["reported_issue_time_utc"].isna().all())
        icon = rec["models"]["icon_seamless"]; self.assertIn("status_OLDER-THAN-EXPECTED", icon["metadata_source"]["flags"])
        gfs_chk = rec["models"]["gfs_seamless"]["timestamps"]["metadata_checked"]; self.assertFalse(gfs_chk["confirmed"]); self.assertIsNone(gfs_chk["utc"]); self.assertIsNotNone(gfs_chk["matching_log_row_utc"])
        # receipt-based cutoff classification at the end of the chain
        rc_t = g["response_complete_utc"]
        self.assertEqual(set(TG.classify(g, rc_t.max(), "received")), {TG.PASS})
        self.assertEqual(set(TG.classify(g, rc_t.min() - dt.timedelta(microseconds=1), "received")), {TG.BLOCK})
        self.assertEqual(set(TG.classify(g, rc_t.max(), "issue")), {TG.UNKNOWN})                # reported run times never make a row "known" as an issue time
        hrows = df[df["source_id"] == "hist:2026-12-05T2045Z.json.gz"]; self.assertGreater(len(hrows), 0)
        self.assertTrue(hrows["response_complete_utc"].isna().all()); self.assertEqual(set(TG.classify(hrows, rc_t.max(), "received")), {TG.UNKNOWN})
        # the chain changed no original file
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), h_archive)

    def test_s1_second_run_of_every_step_changes_nothing(self):
        self.collect(); self.collect(); self.assess(); df1 = self.chain_read()
        snap = hashes(self.out); rc, _ = self.assess(); self.assertEqual(rc, 0); df2 = self.chain_read()
        self.assertEqual(hashes(self.out), snap); self.assertTrue(df1.equals(df2)); self.assertEqual(len(df1["source_id"].unique()), 2)


# ---------- 2 provider failures ----------
def mixed_failures(m, n, cov):
    """GFS: timeout on every attempt. ECMWF: HTTP 200 with an unreadable body on every attempt. ICON: one point missing, one variable missing for every point, one point's
    last 24 hours missing (incomplete coverage) and five null cells inside one variable of another point."""
    if m == "gfs_seamless": return requests.exceptions.ConnectTimeout("simulated timeout")
    if m == "ecmwf_ifs025": return "<html>gateway error</html>"
    ents = [e for e in entries(m, cov, v2=True) if e["location_id"] != pointids.POINT_IDS[KEYS[3]]]
    for e in ents: e["hourly"].pop("cape")
    e1 = next(e for e in ents if e["location_id"] == pointids.POINT_IDS[KEYS[1]])
    for k in e1["hourly"]: e1["hourly"][k] = e1["hourly"][k][:-24]
    e2 = next(e for e in ents if e["location_id"] == pointids.POINT_IDS[KEYS[2]]); e2["hourly"]["temperature_2m"][:5] = [None] * 5      # isolated null cells inside a series
    return json.dumps(ents)


class S2ProviderFailures(Chain):
    def test_s2_mixed_failures_one_collection_unaffected_values_usable(self):
        rc, text, new = self.collect(spec=mixed_failures); self.assertEqual(rc, 3, text)                       # published, partly usable
        self.assertIn("gfs_seamless weather failed", text); self.assertIn("ecmwf_ifs025 weather failed", text); self.assertIn("icon_seamless weather partial", text)
        rec = AS.read_verified(new[0])
        self.assertEqual({m: rec["models"][m]["outcome"] for m in MODELS}, {"gfs_seamless": "no_response", "ecmwf_ifs025": "received_unparsable", "icon_seamless": "received"})
        self.assertEqual(len(rec["models"]["gfs_seamless"]["attempts"]), 4); self.assertTrue(all(x["error_type"] == "ConnectTimeout" and x.get("failure_utc") and not x.get("response_complete_utc") for x in rec["models"]["gfs_seamless"]["attempts"]))
        self.assertEqual(RA.decode_body(rec["models"]["ecmwf_ifs025"]["response"]), b"<html>gateway error</html>")      # the unreadable body is kept exactly
        rc2, text2, good = self.collect(); self.assertEqual(rc2, 0, text2)                                      # a later, unaffected collection
        arc, _ = self.assess(); self.assertEqual(arc, 0)
        a = json.loads(self.stem_assessment(new[0]).read_text()); icon = a["models"]["icon_seamless"]["points"]
        self.assertEqual(icon[KEYS[3]]["class"], "failed"); self.assertEqual(icon[KEYS[1]]["class"], "partial"); self.assertEqual(icon[KEYS[0]]["class"], "partial")
        self.assertIn("cape", " ".join(icon[KEYS[0]]["issues"]))
        df = self.chain_read(); g = self.rows_of(df, new[0]); start = RA.parse_utc(rec["coverage"]["start_utc"])
        self.assertEqual(set(g["model"]), {"icon_seamless"})                                                     # nothing from the failed models
        self.assertNotIn(KEYS[3], set(g["point_key"])); self.assertTrue(g["cape"].isna().all())
        self.assertEqual(len(g[g["point_key"] == KEYS[1]]), 169 - 24); self.assertEqual(len(g[g["point_key"] == KEYS[0]]), 169)
        n = 0
        for row in g.itertuples(index=False):                                                                    # every value that IS served is exactly the provider's
            h = int((row.valid_time_utc.to_pydatetime() - start).total_seconds() // 3600)
            for v in VARS:
                if v == "cape" or v in LIMITS["icon_seamless"]: continue
                if row.point_key == KEYS[2] and v == "temperature_2m" and h < 5: self.assertTrue(getattr(row, v) != getattr(row, v), (h, getattr(row, v))); continue      # NaN: empty, never filled
                self.assertEqual(getattr(row, v), expected_value("icon_seamless", row.point_key, v, h)); n += 1
        self.assertGreater(n, 0)
        self.assertEqual(set(g["point_class"]), {"partial"})
        gg = self.rows_of(df, good[0]); self.assertEqual(len(gg), len(MODELS) * len(KEYS) * 169)                 # the unaffected collection is served whole
        self.check_values(gg, RA.parse_utc(AS.read_verified(good[0])["coverage"]["start_utc"]))

    def test_s2_known_limitations_are_distinguished_from_unexpected_gaps(self):
        def spec(m, n, cov):
            e = entries(m, cov, v2=True)
            if m == "gfs_seamless":
                for x in e: x["hourly"]["boundary_layer_height"] = [None] * len(x["hourly"]["time"])          # not a GFS limitation: unexpected
            return json.dumps(e)
        rc, text, new = self.collect(spec=spec); self.assertEqual(rc, 3, text); self.assess()
        a = json.loads(self.stem_assessment(new[0]).read_text())
        ec = a["models"]["ecmwf_ifs025"]; self.assertEqual(ec["class"], "complete")                              # ECMWF's absent 900/800 hPa winds etc. are known limitations
        v = ec["points"][KEYS[0]]["variables"]
        self.assertTrue(LIMITS["ecmwf_ifs025"]); self.assertTrue(all(v[x]["status"] == "known_limitation" for x in LIMITS["ecmwf_ifs025"]))
        gfs = a["models"]["gfs_seamless"]; self.assertEqual(gfs["class"], "partial")
        self.assertTrue(any("unexpected null values" in i for i in gfs["points"][KEYS[0]]["issues"]))
        df = self.chain_read(); g = self.rows_of(df, new[0])
        self.assertEqual(set(g["model"]), set(MODELS)); self.assertTrue("boundary_layer_height" not in g.columns or g[g["model"] == "gfs_seamless"]["boundary_layer_height"].isna().all())      # nothing invented for the null variable
        self.assertEqual(set(g[g["model"] == "ecmwf_ifs025"]["point_class"]), {"complete"}); self.assertEqual(set(g[g["model"] == "gfs_seamless"]["point_class"]), {"partial"})

    def test_s2_total_provider_failure_archived_reported_and_harmless(self):
        rc0, _, good = self.collect()
        rc, text, new = self.collect(spec=lambda m, n, cov: None); self.assertEqual(rc, 1, text)                # every model HTTP 503 on every attempt
        rec = AS.read_verified(new[0]); self.assertEqual({rec["models"][m]["outcome"] for m in MODELS}, {"no_response"})
        self.assertTrue(all(len(rec["models"][m]["attempts"]) == 4 for m in MODELS))
        rc3, text3, new3 = self.collect(spec=lambda m, n, cov: ConnectionError("simulated: provider unreachable")); self.assertEqual(rc3, 1, text3)
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt)
        df = self.chain_read(); self.assertEqual(len(self.rows_of(df, new[0])), 0); self.assertEqual(len(self.rows_of(df, new3[0])), 0)
        self.assertEqual(len(self.rows_of(df, good[0])), len(MODELS) * len(KEYS) * 169)
        st = json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text()); self.assertEqual(CM.review(st)["flags"], [])     # failed requests are no evidence of a coverage change

    def test_s2_malformed_coverage_metadata_never_admits_data_and_unrelated_archives_are_still_served(self):
        """RESIDUAL RISK (7) of Stage 4, end to end, AFTER the Stage 5 coverage-monitoring correction (2026-12-10; detailed tests in tests/test_stage5_covday.py). A version 1/2 archive
        whose coverage.first_local_day is not a date string: its data is never served (fail closed); its monitoring evidence is kept in state.json unchanged but excluded and reported;
        unrelated valid archives are still assessed, monitored and served; the review completes on this and every later run. (Before the correction the review raised TypeError on
        every run from then on.)"""
        p_ok, rec_ok = self.v12(2)
        bad = record(lambda m, cov: entries(m, cov, v2=True), now=NOW + dt.timedelta(days=40), version=2); bad["coverage"]["first_local_day"] = ["2027-01-15"]
        RA.write_record(self.out / "stage1" / "raw_archive_v1", bad, root=self.root)
        rc, _, v3 = self.collect(clock=Clock(NOW + dt.timedelta(days=50)))
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt); self.assertIn("EXCLUDED " + bad["archive_time_utc"], txt)
        st = json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text())
        self.assertIn(rec_ok["archive_time_utc"], CM.active_archives(st)); self.assertIn(AS.read_verified(v3[0])["archive_id"], CM.active_archives(st))
        self.assertEqual(st["archives"][bad["archive_time_utc"]]["day"], ["2027-01-15"]); self.assertNotIn(bad["archive_time_utc"], CM.active_archives(st))
        s = {x["source_id"]: x for x in (self.build() and ST.archive_sources(self.root))}
        self.assertNotIn("v2:" + bad["archive_time_utc"], s)                      # Stage 5 retrieval correction (2026-12-11): refused at import (blocked coverage_day_invalid), so never served
        self.assertEqual([b["status"] for b in ST.archive_blocks(self.root) if b["source_id"] == "v2:" + bad["archive_time_utc"] and b["cleared_utc"] is None], ["coverage_day_invalid"])
        self.assertTrue(s["v2:" + rec_ok["archive_time_utc"]]["active"]); self.assertTrue(s["v3:" + AS.read_verified(v3[0])["archive_id"]]["active"])
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt)                                                  # every later run completes too
        rc4, _, v3b = self.collect(clock=Clock(NOW + dt.timedelta(days=51)))
        arc, txt = self.assess(); self.assertEqual(arc, 0, txt)
        self.assertIn(AS.read_verified(v3b[0])["archive_id"], CM.active_archives(json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text())))
        s = {x["source_id"]: x for x in (self.build() and ST.archive_sources(self.root))}
        self.assertTrue(s["v3:" + AS.read_verified(v3b[0])["archive_id"]]["active"])                            # a NEW archive is still assessed, monitored and served

    def test_s2_malformed_coverage_interval_fails_closed_without_stopping_others(self):
        p_ok, rec_ok = self.v12(2)
        def mut(r): r["coverage"]["start_utc"] = "not a time"
        self.v12(2, mut=mut); rc, _, v3 = self.collect(clock=Clock(NOW + dt.timedelta(days=60)))
        arc, txt = self.assess(); df = self.chain_read()
        served = set(df["source_id"]); self.assertIn("v2:" + rec_ok["archive_time_utc"], served); self.assertIn("v3:" + AS.read_verified(v3[0])["archive_id"], served)
        bad_sid = [x["source_id"] for x in ST.archive_sources(self.root) if x["source_id"].startswith("v2:") and x["source_id"] != "v2:" + rec_ok["archive_time_utc"]][0]
        self.assertEqual(len(df[df["source_id"] == bad_sid]), 0)                                                 # no values aligned from it, nothing served


# ---------- 3 interruption and recovery ----------
class S3Interruption(Chain):
    def test_s3_killed_between_models_recovered_by_the_next_collection_then_served_without_duplicates(self):
        rc, out, err = child(self.out, "collect", "after_model:ecmwf_ifs025"); self.assertEqual(rc, -9, err)      # real SIGKILL
        work = [d for d in (self.out / "stage3" / "work").iterdir()]; self.assertEqual(len(work), 1)
        journaled = {}
        for f in sorted((work[0] / "models").glob("*.json")):
            p = AS.read_sealed(f, "model_record"); journaled[p["model"]] = p["record"]
        self.assertEqual(sorted(journaled), ["ecmwf_ifs025", "gfs_seamless"])
        rc2, text, new = self.collect(clock=Clock(NOW + dt.timedelta(hours=1))); self.assertEqual(rc2, 0, text)
        self.assertIn("recovered as incomplete and published", text); self.assertEqual(len(new), 2)
        recs = {AS.read_verified(p)["collection"]["status"]: (p, AS.read_verified(p)) for p in new}; p_rec, rec = recs["incomplete"]
        self.assertIsNone(rec["archive_time_utc"]); self.assertTrue(rec["collection"]["interrupted"])
        self.assertEqual(rec["collection"]["models"], {"gfs_seamless": "finished", "ecmwf_ifs025": "finished", "icon_seamless": "no_attempt_journaled"})
        for m in ("gfs_seamless", "ecmwf_ifs025"):                                                                 # the durably journaled responses are preserved exactly
            self.assertEqual(AS.canonical(rec["models"][m]), AS.canonical(journaled[m]))
        self.assertIsNone(rec["models"]["icon_seamless"]["response"]); self.assertIsNone(rec["models"]["icon_seamless"]["timestamps"].get("response_complete_utc"))
        self.assertEqual(self.assess()[0], 0); df = self.chain_read(); g = self.rows_of(df, p_rec)
        self.assertEqual(set(g["model"]), {"gfs_seamless", "ecmwf_ifs025"}); self.assertEqual(len(g), 2 * len(KEYS) * 169)
        self.check_values(g, RA.parse_utc(rec["coverage"]["start_utc"]))
        for m in ("gfs_seamless", "ecmwf_ifs025"):
            self.assertEqual({x.isoformat() for x in g[g["model"] == m]["response_complete_utc"]}, {RA.parse_utc(journaled[m]["timestamps"]["response_complete_utc"]).isoformat()})
        s = self.status()["v3:" + rec["archive_id"]]; self.assertEqual(s["collection_status"], "incomplete"); self.assertIsNone(s["archive_time_utc"])
        # repeated recovery and repeated ingestion: nothing new, nothing overwritten, no duplicate rows
        snap = hashes(self.out / "stage3" / "raw_archive_v3"); n_rows = self.con().execute("SELECT count(*) FROM src_forecast_archive").fetchone()[0]
        for _ in range(2):
            rc3, t3 = quiet(script("collect_forecasts_stage1").main, "bright", base=self.out, recover_only=True, clock=Clock()); self.assertEqual(rc3, 0, t3)
        self.assertEqual(hashes(self.out / "stage3" / "raw_archive_v3"), snap)
        self.build(); self.build(rebuild=True); self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive").fetchone()[0], n_rows)
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive_sources").fetchone()[0], 2)
        self.assertEqual(ST.verify(self.root)["src_forecast_archive"]["duplicates"], 0)

    def test_s3_killed_during_publication_then_recovered_complete_and_served(self):
        rc, _, err = child(self.out, "collect", "between_checksum_and_archive"); self.assertEqual(rc, -9, err)
        self.assertEqual(published(self.out), [])                                                                  # only the orphan checksum record: invisible to readers
        rc2, text = quiet(script("collect_forecasts_stage1").main, "bright", base=self.out, recover_only=True, clock=Clock()); self.assertEqual(rc2, 0, text)
        (p,) = published(self.out); rec = AS.read_verified(p); self.assertEqual(rec["collection"]["status"], "complete"); self.assertIsNotNone(rec["archive_time_utc"])
        self.assess(); g = self.rows_of(self.chain_read(), p); self.assertEqual(len(g), len(MODELS) * len(KEYS) * 169); self.check_values(g, RA.parse_utc(rec["coverage"]["start_utc"]))

    def test_s3_killed_during_retries_keeps_the_journaled_error_and_unknown_stays_unknown(self):
        rc, _, err = child(self.out, "retry_kill"); self.assertEqual(rc, -9, err)
        rc2, text = quiet(script("collect_forecasts_stage1").main, "bright", base=self.out, recover_only=True, clock=Clock()); self.assertEqual(rc2, 0, text)
        (p,) = published(self.out); rec = AS.read_verified(p); gfs = rec["models"]["gfs_seamless"]
        self.assertEqual(rec["collection"]["models"]["gfs_seamless"], "interrupted"); self.assertEqual([a["http_status"] for a in gfs["attempts"]], [503])
        self.assertIsNone(gfs["response"]); self.assertIsNone(rec["archive_time_utc"]); self.assertIsNone(gfs["timestamps"].get("response_complete_utc"))
        self.assess(); self.build()
        self.assertEqual(self.con().execute("SELECT count(*) FROM src_forecast_archive WHERE source_id=?", ("v3:" + rec["archive_id"],)).fetchone()[0], 0)      # nothing invented for the interrupted model
        self.assertEqual(self.status()["v3:" + rec["archive_id"]]["n_rows"], 0)


# ---------- 4 archive integrity ----------
class S4Integrity(Chain):
    def test_s4_corruption_missing_checksum_and_restoration_in_the_whole_chain(self):
        self.hist("2026-12-05T2045Z.json.gz")
        paths = []
        for k in range(3): paths.append(self.collect(clock=Clock(NOW + dt.timedelta(days=k)))[2][0])
        A, B, C = paths; ids = {p: AS.read_verified(p)["archive_id"] for p in paths}; orig_A = A.read_bytes(); orig_Asum = A.with_name(A.name + ".sha256").read_bytes()
        self.assess(); df0 = self.chain_read(); self.assertEqual(len(df0["source_id"].unique()), 4); b_rows = self.rows_of(df0, B).reset_index(drop=True)
        # corrupt A (one byte), remove C's checksum record: both blocked on the very next read, before any reassessment
        data = bytearray(orig_A); data[len(data) // 2] ^= 0xFF; A.write_bytes(bytes(data)); C.with_name(C.name + ".sha256").unlink()
        ST.forget_freshness(); s = {x["source_id"]: x for x in ST.archive_sources(self.root)}
        self.assertEqual(s["v3:" + ids[A]]["status"], "source_changed"); self.assertEqual(s["v3:" + ids[C]]["status"], "source_failed_verification")
        self.assertTrue(s["v3:" + ids[B]]["active"]); self.assertTrue(s["hist:2026-12-05T2045Z.json.gz"]["active"])
        df1 = ST.forecast_archive(list(VARS), root=self.root); self.assertEqual(set(df1["source_id"]), {"v3:" + ids[B], "hist:2026-12-05T2045Z.json.gz"})
        self.assertTrue(self.rows_of(df1, B).reset_index(drop=True).equals(b_rows))
        rc, txt = self.assess(); self.assertEqual(rc, 2, txt); self.assertIn("VERIFICATION FAILED", txt)              # Stage 2 quarantines and flags both
        self.assertFalse(A.exists()); self.assertFalse(C.exists())
        # restore A byte for byte (and its checksum record): it verifies again, but nothing returns it to use automatically
        A.write_bytes(orig_A); A.with_name(A.name + ".sha256").write_bytes(orig_Asum); AS.read_verified(A)
        self.assess(); self.build(); self.build(rebuild=True)
        proc = subprocess.run([sys.executable, str(ROOT / "tests" / "stage4_proc.py"), str(self.root)], capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), cwd=ROOT)
        fresh = json.loads(proc.stdout); self.assertNotIn("v3:" + ids[A], fresh["active"]); self.assertIn("v3:" + ids[B], fresh["active"])          # a NEW process agrees
        ST.forget_freshness(); df2 = ST.forecast_archive(list(VARS), root=self.root); self.assertEqual(set(df2["source_id"]), {"v3:" + ids[B], "hist:2026-12-05T2045Z.json.gz"})
        self.assertTrue(self.rows_of(df2, B).reset_index(drop=True).equals(b_rows))
        held = {b["source_id"] for b in ST.archive_blocks(self.root) if b["cleared_utc"] is None}; self.assertIn("v3:" + ids[A], held); self.assertIn("v3:" + ids[C], held)
        st = json.loads((self.out / "stage2" / "monitoring" / "state.json").read_text()); self.assertIn(ids[A], st["suspended"]); self.assertIn(ids[C], st["suspended"])


# ---------- 5 historical compatibility (real archives, read from copies) ----------
class S5RealArchives(unittest.TestCase):
    def test_s5_every_real_archive_format_ingests_values_unchanged_and_idempotent(self):
        hist = sorted((ROOT / "forecast_archive").glob("*.json.gz")); live = sorted((ROOT / "data" / "local_out" / "stage1" / "raw_archive_v1").glob("*.json.gz"))
        if not hist: self.skipTest("no forecast_archive files")
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [*hist, *live]}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / "forecast_archive").mkdir(); out = root / "data" / "local_out"; (out / "stage1" / "raw_archive_v1").mkdir(parents=True)
            for p in hist: shutil.copy2(p, root / "forecast_archive" / p.name)
            for p in live: shutil.copy2(p, out / "stage1" / "raw_archive_v1" / p.name)
            v2 = record(lambda m, cov: entries(m, cov, v2=True), now=NOW + dt.timedelta(days=30), version=2); RA.write_record(out / "stage1" / "raw_archive_v1", v2, root=root)
            AS.collect(AS.stage3_dirs(out, root=out, env={}), "bright", PTS, KEYS, MODELS, responder(), lambda s: None, Clock(NOW + dt.timedelta(days=31)), None, [], "Australia/Melbourne")
            ST.forget_freshness(); self.assertEqual(ST.build(root, only=["archive"], log=lambda s: None), {"archive": []}); assess_script(out)
            ST.forget_freshness(); src = ST.archive_sources(root)
            kinds = sorted({s["kind"] for s in src}); self.assertEqual(kinds, ["hist", "v1", "v2", "v3"] if live else ["hist", "v2", "v3"])
            self.assertTrue(all(s["active"] for s in src), [(s["source_id"], s["status"]) for s in src if not s["active"]])
            con = sqlite3_connect(root); rows1 = con.execute("SELECT * FROM src_forecast_archive ORDER BY 1,4,5,6").fetchall(); n_hist = con.execute("SELECT count(*) FROM src_forecast_archive WHERE source_id LIKE 'hist:%'").fetchone()[0]
            cols = [x[1] for x in con.execute("PRAGMA table_info(src_forecast_archive)")]
            # every non-null value in every original merged file is in the table at its (point, model, UTC hour), unchanged
            idx = {}; var_cols = [c for c in cols if c not in AR.COLS]
            for r in con.execute("SELECT * FROM src_forecast_archive WHERE source_id LIKE 'hist:%'"):
                dd = dict(zip(cols, r)); idx[(dd["source_id"], dd["point_key"], dd["model"], dd["valid_time_utc"])] = dd
            n_cmp = 0
            for p in hist:
                f = json.loads(gzip.decompress(p.read_bytes()))
                for point, resp in zip(f["points"], f["response"]):
                    utc = AR.fixed_offset_hours_to_utc(resp["hourly"]["time"], resp["utc_offset_seconds"])
                    for k, series in resp["hourly"].items():
                        if k == "time": continue
                        m = next((mm for mm in ST.ARCHIVE_MODELS if k.endswith("_" + mm)), None); var = k[:-len(m) - 1]
                        for i, v in enumerate(series):
                            if v is None: continue
                            self.assertEqual(idx[("hist:" + p.name, point, m, utc[i])][var], v); n_cmp += 1
            self.assertEqual(n_cmp, sum(1 for r in idx.values() for c in var_cols if r.get(c) is not None))
            # the live version 1 archive: the 88,725 aligned values
            if live:
                old = RA.read_record(live[0]); _, al = AL.assess_record(old, True)
                want = {(p_, m, ST.norm_stamp(t), v): x for m, pm in al.items() for p_, pv in pm.items() for v, s in pv.items() for t, x in s.items()}
                got = {}
                for r in con.execute("SELECT * FROM src_forecast_archive WHERE source_id=?", ("v1:" + old["archive_time_utc"],)):
                    dd = dict(zip(cols, r))
                    for v in var_cols:
                        if dd[v] is not None: got[(dd["point_key"], dd["model"], dd["valid_time_utc"], v)] = dd[v]
                self.assertEqual(len(want), 88725); self.assertEqual(got, want)
            con.close()
            ST.forget_freshness(); ST.build(root, only=["archive"], log=lambda s: None); ST.build(root, only=["archive"], rebuild=True, log=lambda s: None)
            con = sqlite3_connect(root); self.assertEqual(con.execute("SELECT * FROM src_forecast_archive ORDER BY 1,4,5,6").fetchall(), rows1); con.close()
            self.assertEqual(ST.verify(root)["src_forecast_archive"]["duplicates"], 0)
            print(f"\n  [S5 evidence] {len(hist)} original merged files, {n_hist:,} rows from them, {n_cmp:,} original values compared; {len(live)} live version-1 archive(s); total rows {len(rows1):,}")
        self.assertEqual({str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [*hist, *live]}, before)          # the originals were never touched


def sqlite3_connect(root):
    import sqlite3; return sqlite3.connect(Path(root) / "data" / ST.DB_NAME)


# ---------- 6 timestamps ----------
class S6Timestamps(Chain):
    def _dst_chain(self, clock_start, want_hours):
        rc, text, new = self.collect(clock=Clock(clock_start)); self.assertEqual(rc, 0, text); rec = AS.read_verified(new[0])
        self.assertEqual(rec["coverage"]["hours_required"], want_hours); self.assess(); g = self.rows_of(self.chain_read(), new[0])
        start = RA.parse_utc(rec["coverage"]["start_utc"])
        for m in MODELS:
            for p in KEYS:
                t = [x.to_pydatetime() for x in g[(g["model"] == m) & (g["point_key"] == p)]["valid_time_utc"]]
                self.assertEqual(t, [start + dt.timedelta(hours=k) for k in range(want_hours + 1)])
        self.check_values(g, start); return g, rec

    def test_s6_dst_start_october_2026_through_the_chain(self):
        g, rec = self._dst_chain(dt.datetime(2026, 10, 1, 0, 0, tzinfo=dt.UTC), 167)                            # local 1-7 Oct; clocks go forward on 4 Oct
        local = g["valid_time_utc"].dt.tz_convert("Australia/Melbourne")
        self.assertEqual(sorted(local.dt.date.astype(str).unique())[:7], [f"2026-10-0{d}" for d in range(1, 8)])
        self.assertEqual(int((local.dt.date.astype(str) == "2026-10-04").sum()) // (len(MODELS) * len(KEYS)), 23)

    def test_s6_dst_end_april_2027_through_the_chain(self):
        g, rec = self._dst_chain(dt.datetime(2027, 4, 1, 0, 0, tzinfo=dt.UTC), 169)                             # clocks go back on 4 Apr 2027
        local = g["valid_time_utc"].dt.tz_convert("Australia/Melbourne")
        self.assertEqual(int((local.dt.date.astype(str) == "2027-04-04").sum()) // (len(MODELS) * len(KEYS)), 25)

    def test_s6_original_format_files_across_both_transitions_through_the_chain(self):
        t_oct = [f"2026-10-04T{h:02d}:00" for h in range(0, 6)]                                                  # Open-Meteo labels the whole response with the request-time offset (+10): 02:00 exists in the labels
        t_apr = [f"2027-04-04T{h:02d}:00" for h in range(0, 6)]                                                  # request-time offset +11: 02:00 appears once
        self.hist("oct.json.gz", fetched="2026-10-03T20:45:00+00:00", times=t_oct, offset=36000); self.hist("apr.json.gz", fetched="2027-04-03T20:45:00+00:00", times=t_apr, offset=39600)
        df = self.chain_read([VARS[0]])
        o = list(df[df["source_id"] == "hist:oct.json.gz"]["valid_time_utc"].dt.strftime("%Y-%m-%dT%H:%MZ")); a = list(df[df["source_id"] == "hist:apr.json.gz"]["valid_time_utc"].dt.strftime("%Y-%m-%dT%H:%MZ"))
        self.assertEqual(o, [f"2026-10-03T{h:02d}:00Z" for h in range(14, 20)]); self.assertEqual(a, [f"2027-04-03T{h:02d}:00Z" for h in range(13, 19)])
        self.assertTrue(df["response_complete_utc"].isna().all())                                                 # original files record only the request start: receipt unknown

    def test_s6_receipt_immediately_before_at_and_after_the_cutoff(self):
        rc, text, new = self.collect(clock=MicroClock(NOW), latest=LATEST); self.assess(); g = self.rows_of(self.chain_read(), new[0])
        for m in MODELS:
            gm = g[g["model"] == m]; t = gm["response_complete_utc"].iloc[0]; us = dt.timedelta(microseconds=1)
            self.assertEqual(set(TG.classify(gm, t - us, "received")), {TG.BLOCK}, m)
            self.assertEqual(set(TG.classify(gm, t, "received")), {TG.PASS}, m)
            self.assertEqual(set(TG.classify(gm, t + us, "received")), {TG.PASS}, m)
            self.assertEqual(set(TG.classify(gm, (t - us).tz_convert(None), "received")), {TG.BLOCK}, m)       # a naive cutoff is read as UTC
        # a scheduled-evening cutoff (08:45 UTC) one day before each valid day: receipt is availability only; the confirmed issue time stays empty and 'issue' cannot tell
        d = g.copy(); d["date"] = d["valid_time_utc"].dt.tz_convert("Australia/Melbourne").dt.strftime("%Y-%m-%d")
        cut = TG.day_ahead_cutoffs(d["date"], 1); grp = TG.classify(d, cut, "received")
        self.assertEqual(set(grp[d["response_complete_utc"] <= cut]), {TG.PASS}); self.assertEqual(set(grp[d["response_complete_utc"] > cut]), {TG.BLOCK})
        self.assertTrue(d["issue_time_utc"].isna().all()); self.assertEqual(set(TG.classify(d, cut, "issue")), {TG.UNKNOWN})
        self.assertNotIn("lead_days", d.columns); self.assertFalse(any("lead" in c for c in ST.forecast_archive([VARS[0]], root=self.root).columns))

    def test_s6_missing_receipt_and_reported_times_are_never_promoted(self):
        def spec(m, n, cov): return None if (m == "icon_seamless" and n == 1) else "ok"                           # ICON: a 503 first, the answer on the retry
        rc, text, new = self.collect(spec=spec, latest={"ncep_gfs025": LATEST["ncep_gfs025"], "dwd_icon": {"run_init_utc": "", "available_utc": "", "status": ""}})
        rec = AS.read_verified(new[0]); self.assess(); g = self.rows_of(self.chain_read(), new[0])
        icon = rec["models"]["icon_seamless"]; self.assertEqual(icon["timestamps"]["response_complete_utc"], icon["attempts"][1]["response_complete_utc"])     # the attempt that delivered the data
        self.assertTrue(g["issue_time_utc"].isna().all())
        self.assertTrue(g[g["model"] == "ecmwf_ifs025"]["reported_issue_time_utc"].isna().all())                  # no metadata record: unknown, not guessed
        self.assertTrue(g[g["model"] == "icon_seamless"]["reported_issue_time_utc"].isna().all())                  # empty strings: unknown
        self.assertIsNone(icon["timestamps"]["metadata_checked"]["matching_log_row_utc"])
        hist_like = g.copy(); hist_like["response_complete_utc"] = None
        self.assertEqual(set(TG.classify(hist_like, NOW + dt.timedelta(days=30), "received")), {TG.UNKNOWN})       # missing receipt = can't tell, however late the cutoff


# ---------- 7 workflow replay ----------
@unittest.skipUnless(os.environ.get("STAGE5_REPLAY") == "1", "workflow replay is slow (clones the repository, runs the workflow steps); run with STAGE5_REPLAY=1")
class S7WorkflowReplay(unittest.TestCase):
    def test_s7_replay_scenarios(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(ROOT / "tests" / "stage5_workflow_replay.py"), d, "--json"], capture_output=True, text=True, cwd=ROOT, timeout=1800)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
            res = json.loads(r.stdout.strip().splitlines()[-1])
            for name, sc in res.items(): self.assertEqual(sc["problems"], [], (name, sc))


if __name__ == "__main__":
    unittest.main()
