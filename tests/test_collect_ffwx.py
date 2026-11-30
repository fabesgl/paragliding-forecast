"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_collect_ffwx -v   (made-up data, no network, nothing outside a temp folder)"""
import contextlib, csv, datetime as dt, importlib.util, io, os, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import pandas as pd
from pgforecast import ffwx
spec = importlib.util.spec_from_file_location("collect_ffwx", ROOT / "scripts" / "collect_ffwx.py"); CF = importlib.util.module_from_spec(spec); spec.loader.exec_module(CF)
HEAD = "Date_Time,Windspeedmph,WindspeedmphMax,WindspeedmphMin,Winddir,realQNH,Tempc,DewPoint"


def station_csv(start_local, minutes, step_s=11, thin_from=None, wind=10.0):
    """Station CSV text, NEWEST FIRST, one reading every step_s seconds over `minutes`; readings before `thin_from` (minutes) are one every 240 s (like a long download)."""
    t0 = dt.datetime.fromisoformat(start_local); rows = []; s = 0
    while s <= minutes * 60:
        rows.append((t0 + dt.timedelta(seconds=s), wind)); s += step_s if thin_from is None or s >= thin_from * 60 else 240
    return HEAD + "\n" + "\n".join(f"{t:%Y-%m-%d %H:%M:%S},{w},{w * 1.5},{w * 0.5},90,102400,20.0,10.0" for t, w in reversed(rows)) + "\n"


class Convert(unittest.TestCase):
    def test_conversion_to_the_bom_columns(self):
        raw = pd.read_csv(io.StringIO(station_csv("2026-11-27 09:00:05", 60, wind=10.0))); ten = ffwx.ten_minute(raw)
        rows = ffwx.bom_rows(ten, ffwx.dir_bins(raw)); r = rows[0]
        self.assertEqual(list(r), ffwx.BOM_COLS)
        self.assertEqual(r["obs_time_utc"], "2026-11-26T22:10:00Z")                    # seconds written; 09:10 AEDT = 22:10 UTC the day before
        self.assertEqual(r["local_time"], "20261127091000")                            # BOM style
        self.assertAlmostEqual(float(r["wind_spd_kmh"]), 10 * 1.609344, 1); self.assertAlmostEqual(float(r["gust_kmh"]), 15 * 1.609344, 1)
        self.assertEqual((r["air_temp"], r["dewpt"], r["press_qnh"]), ("20.0", "10.0", "1024.0"))
        self.assertEqual(r["wind_dir"], "E")                                           # 90 deg
        for c in ("apparent_t", "rel_hum", "press_msl", "rain_trace", "cloud", "vis_km"): self.assertEqual(r[c], "", c)      # empty, press_msl too
        self.assertEqual(ffwx.BOM_COLS, next(csv.reader(open(ROOT / "observations" / "94889.csv"))))        # same layout as the BOM files

    def test_edge_bins_left_out_thinned_never_written(self):
        full = station_csv("2026-11-27 09:00:05", 60)
        ten = ffwx.ten_minute(pd.read_csv(io.StringIO(full))); self.assertTrue((ten.iloc[1:-1]["resolution"] == "full").all())
        rows = ffwx.bom_rows(ten); self.assertEqual([r["obs_time_utc"] for r in rows], [t.replace("Z", ":00Z") for t in ten.iloc[1:-1]["time_utc"]])      # first and last bin dropped
        thin = station_csv("2026-11-27 06:00:05", 240, thin_from=120)                  # the first 2 h thinned (one reading per 4 min), the rest full
        ten2 = ffwx.ten_minute(pd.read_csv(io.StringIO(thin))); mid = ten2.iloc[1:-1]; self.assertIn("thinned", set(mid["resolution"])); self.assertIn("full", set(mid["resolution"]))
        rows2 = ffwx.bom_rows(ten2)
        self.assertEqual([r["obs_time_utc"] for r in rows2], [t.replace("Z", ":00Z") for t in mid.loc[mid["resolution"] == "full", "time_utc"]])      # exactly the full ones; no thinned bin
        self.assertEqual(ffwx.bom_rows(ten.iloc[:2]), [])                              # too short to have a complete bin


class WindDir(unittest.TestCase):
    def rows_for(self, dirs, wind=10.0):
        """Station CSV over 60 min with every reading's Winddir taken from `dirs` (cycled); returns the BOM rows."""
        lines = station_csv("2026-11-27 09:00:05", 60, wind=wind).strip().split("\n"); out = [lines[0]]
        for i, l in enumerate(lines[1:]): c = l.split(","); c[4] = str(dirs[i % len(dirs)]); out.append(",".join(c))
        raw = pd.read_csv(io.StringIO("\n".join(out))); return ffwx.bom_rows(ffwx.ten_minute(raw), ffwx.dir_bins(raw))

    def test_compass_words(self):
        for deg, w in [(0, "N"), (11.2, "N"), (11.3, "NNE"), (90, "E"), (180, "S"), (270, "W"), (337.5, "NNW"), (348.7, "NNW"), (348.8, "N"), (359.9, "N"), (360, "N")]: self.assertEqual(ffwx.compass(deg), w, deg)
        self.assertEqual(ffwx.compass(float("nan")), ""); self.assertEqual(ffwx.compass(None), "")

    def test_350_and_10_at_equal_speed_is_north(self):
        rows = self.rows_for([350, 10]); self.assertTrue(rows); self.assertEqual({r["wind_dir"] for r in rows}, {"N"})

    def test_no_valid_direction_is_empty(self):
        rows = self.rows_for(["", ""]); self.assertTrue(rows); self.assertEqual({r["wind_dir"] for r in rows}, {""})          # not "N" (ten_minute gives 0 deg there)
        self.assertEqual({r["wind_dir"] for r in self.rows_for([999, -5])}, {""})                       # out of range = not valid

    def test_calm_bin_is_empty_never_calm_word(self):
        rows = self.rows_for([90], wind=0.0); self.assertTrue(rows); self.assertEqual({r["wind_dir"] for r in rows}, {""})
        self.assertEqual({r["wind_dir"] for r in self.rows_for([90], wind=0.5)}, {"E"})                 # light but not zero: real direction

    def test_unknown_validity_is_empty(self):
        raw = pd.read_csv(io.StringIO(station_csv("2026-11-27 09:00:05", 60))); self.assertEqual({r["wind_dir"] for r in ffwx.bom_rows(ffwx.ten_minute(raw))}, {""})


class Files(unittest.TestCase):
    def setUp(self): self.dir = Path(tempfile.mkdtemp()); self.out = self.dir / "obs" / "ffwx_1234.csv"; self.now = dt.datetime(2026, 11, 27, 0, 0, tzinfo=dt.UTC)
    def run_collect(self, text, now=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): n = CF.collect(text, self.out, now or self.now)
        return n, buf.getvalue()
    def saved(self): return list(csv.DictReader(open(self.out)))

    def test_rerun_adds_no_duplicates_and_new_rows_append(self):
        text = station_csv("2026-11-27 09:00:05", 120); n1, _ = self.run_collect(text); self.assertGreater(n1, 5)
        a = self.saved(); n2, _ = self.run_collect(text); self.assertEqual(n2, 0); self.assertEqual(self.saved(), a)
        t = [r["obs_time_utc"] for r in a]; self.assertEqual(t, sorted(set(t)))
        later = station_csv("2026-11-27 10:30:05", 120); n3, _ = self.run_collect(later); self.assertGreater(n3, 0)       # overlaps the first download by 30 min
        t = [r["obs_time_utc"] for r in self.saved()]; self.assertEqual(t, sorted(set(t))); self.assertEqual(len(t), len(a) + n3)

    def test_saved_row_is_never_changed(self):
        self.run_collect(station_csv("2026-11-27 09:00:05", 120, wind=10.0)); first = self.saved()[2]
        self.run_collect(station_csv("2026-11-27 09:00:05", 120, wind=30.0)); self.assertEqual(self.saved()[2], first)

    def test_gap_over_24h_warns_and_is_not_filled(self):
        self.run_collect(station_csv("2026-11-27 09:00:05", 120)); newest = max(r["obs_time_utc"] for r in self.saved())
        _, out = self.run_collect(station_csv("2026-11-27 09:00:05", 120), now=self.now + dt.timedelta(hours=2)); self.assertNotIn("WARNING", out)
        before = len(self.saved()); _, out = self.run_collect(station_csv("2026-11-29 09:00:05", 120), now=dt.datetime(2026, 11, 29, 0, 0, tzinfo=dt.UTC))
        self.assertIn("WARNING", out); self.assertIn("readings were missed", out); self.assertIn(newest, out)
        t = sorted(r["obs_time_utc"] for r in self.saved()); self.assertGreater(len(t), before)
        mid = [x for x in t if newest < x < "2026-11-28T22:00:00Z"]; self.assertEqual(mid, [])               # nothing invented in the gap

    def test_bad_download_writes_nothing(self):
        with self.assertRaises(ValueError): self.run_collect("Date_Time,Tempc\n2026-11-27 09:00:00,1\n")
        with self.assertRaises(ValueError): self.run_collect(HEAD + "\n")
        self.assertFalse(self.out.exists())
        self.out.parent.mkdir(); self.out.write_text("a,b\n1,2\n")
        with self.assertRaises(ValueError): self.run_collect(station_csv("2026-11-27 09:00:05", 120))        # unexpected file layout is not overwritten
        self.assertEqual(self.out.read_text(), "a,b\n1,2\n")


class Secret(unittest.TestCase):
    SECRET = "very-secret-contact@example.org"
    class Resp:
        def __init__(s, text, status=200, ctype="text/csv"): s.text, s.status_code, s.headers = text, status, {"content-type": ctype}
    def run_main(self, resp):
        seen = {}; buf = io.StringIO(); err = io.StringIO()
        def get(url, params=None, headers=None, timeout=None): seen.update(params=params, headers=headers); return resp
        old = os.environ.get("FFWX_CONTACT"), os.environ.get("GITHUB_ACTIONS"); os.environ["FFWX_CONTACT"] = self.SECRET; os.environ.pop("GITHUB_ACTIONS", None)
        out_file = ROOT / "data" / "local_out" / "observations" / "ffwx_1234.csv"; existed = out_file.exists()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                try: CF.main(["bright"], get=get, now=dt.datetime(2026, 11, 27, 0, 0, tzinfo=dt.UTC))
                except SystemExit as e: print(e, file=err)
        finally:
            for k, v in zip(("FFWX_CONTACT", "GITHUB_ACTIONS"), old):
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
            if not existed and out_file.exists(): out_file.unlink()
        return seen, buf.getvalue() + err.getvalue()

    def test_secret_sent_but_never_printed(self):
        seen, text = self.run_main(self.Resp(station_csv("2026-11-27 09:00:05", 60)))
        self.assertIn(self.SECRET, seen["headers"]["User-Agent"]); self.assertEqual(seen["params"]["h"], 24); self.assertNotIn(self.SECRET, text); self.assertIn("ok", text)
        _, text = self.run_main(self.Resp("blocked", status=403, ctype="text/html")); self.assertNotIn(self.SECRET, text); self.assertIn("HTTP 403", text)
        _, text = self.run_main(self.Resp("Date_Time,x\n1,2\n")); self.assertNotIn(self.SECRET, text); self.assertIn("Stopped", text)

    def test_site_config_links_mystic_to_the_file_and_not_to_the_bom_list(self):
        import yaml; cfg = yaml.safe_load((ROOT / "sites" / "bright.yaml").read_text())
        self.assertEqual(cfg["points"]["mystic_launch"]["bom_station"], "ffwx_1234"); self.assertNotIn("ffwx_1234", cfg["bom_stations"])


if __name__ == "__main__": unittest.main()
