"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_suspended -v
The dashboard while forecasting is suspended: a notice, no scores, nothing old presented as current."""
import datetime as dt, importlib, json, os, re, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

class Suspended(unittest.TestCase):
    def run_main(self, out, now):
        with mock.patch.dict(os.environ, {"PGFORECAST_OUT": str(out)}):
            mod = importlib.reload(importlib.import_module("write_suspended_page")); return mod.main("bright", now=now)
    def test_old_forecast_is_replaced_and_no_score_survives(self):
        out = Path(tempfile.mkdtemp()); (out / "docs").mkdir()
        (out / "docs" / "forecast.json").write_text(json.dumps({"updated_local": "Wed 02 Dec 2026 19:21 AEDT", "days": [{"date": "2026-12-03", "xc": 77, "acro": 41}]}))
        (out / "docs" / "index.html").write_text("<html>XC 77% Good</html>")
        self.assertEqual(self.run_main(out, dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.UTC)), 0)
        fj = json.loads((out / "docs" / "forecast.json").read_text()); html = (out / "docs" / "index.html").read_text()
        self.assertTrue(fj["suspended"]); self.assertEqual(fj["days"], []); self.assertEqual(fj["last_forecast_local"], "Wed 02 Dec 2026 19:21 AEDT"); self.assertNotIn("77", json.dumps(fj))
        self.assertIn("temporarily suspended", html); self.assertIn("do not use them", html); self.assertIn("Wed 02 Dec 2026 19:21 AEDT", html); self.assertIn('content="suspended"', html)
        text = re.sub(r"<(style|svg|script).*?</\1>|<[^>]+>", " ", html, flags=re.S)
        self.assertNotIn("XC 77", html); self.assertIsNone(re.search(r"\d+\s?%", text)); self.assertNotIn("Good", text)      # no percentage or rating in the visible text
        for f in ("sw.js", "manifest.webmanifest", "icons"): self.assertTrue((out / "docs" / f).exists(), f)
    def test_rerun_keeps_the_original_suspension_date_and_last_forecast(self):
        out = Path(tempfile.mkdtemp()); (out / "docs").mkdir()
        (out / "docs" / "forecast.json").write_text(json.dumps({"updated_local": "Wed 02 Dec 2026 19:21 AEDT", "days": []}))
        self.run_main(out, dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.UTC)); self.run_main(out, dt.datetime(2026, 12, 9, 9, 0, tzinfo=dt.UTC))
        fj = json.loads((out / "docs" / "forecast.json").read_text())
        self.assertEqual((fj["last_forecast_local"], fj["suspended_since"]), ("Wed 02 Dec 2026 19:21 AEDT", "Sun 06 Dec 2026"))
    def test_works_with_nothing_there_and_with_a_broken_forecast_json(self):
        for content in (None, "{not json"):
            out = Path(tempfile.mkdtemp())
            if content: (out / "docs").mkdir(); (out / "docs" / "forecast.json").write_text(content)
            self.assertEqual(self.run_main(out, dt.datetime(2026, 12, 6, 9, 0, tzinfo=dt.UTC)), 0); self.assertTrue(json.loads((out / "docs" / "forecast.json").read_text())["suspended"])
    def test_service_worker_cache_is_renamed_so_old_forecasts_are_deleted(self):
        sw = (ROOT / "pwa" / "sw.js").read_text(); self.assertNotIn('"mystic-v1"', sw); self.assertIn('const CACHE = "mystic-v2"', sw)
        self.assertIn("ks.filter(k => k !== CACHE).map(k => caches.delete(k))", sw)        # activation deletes every other cache

if __name__ == "__main__": unittest.main()
