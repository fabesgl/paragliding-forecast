"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rules_v31 -v
v3.1_pilot_rules (the live sites/bright/rules.yaml): XC direction bands, rain 0 at 1.0 mm, no XC gust rule, XC cloud base. v3 (frozen) must score as before."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT))
from pgforecast.rules import score_day
from pgforecast.rules_config import load_rules
from tests.test_rules_config import win, N

L = load_rules("bright"); V3 = load_rules("bright", file="rules_v3.yaml")
def rule(h, rules, disc, key):
    return {x["key"]: x for x in score_day(h, rules, 797)[f"{disc}_rules"]}[key]["factor"]
def d(disc, wd, ws, rules=L): return rule(win(wind_direction_10m=[wd]*N, wind_speed_10m=[ws]*N), rules, disc, "direction")

class V31(unittest.TestCase):
    def test_version(self): self.assertEqual(L["version"], "v3.1_pilot_rules")
    def test_xc_direction(self):
        for wd, ws, want in ((290, 10, 1.0), (0, 10, 1.0), (30, 10, 0.85), (90, 10, 0.30), (90, 4, 1.0), (260, 10, 0.0), (250, 10, 0.0), (22.5, 10, 0.85), (45, 10, 0.30)):
            self.assertEqual(d("xc", wd, ws), want, (wd, ws))
    def test_xc_south_is_old_behaviour(self):
        for wd, ws in ((180, 10), (180, 4), (140, 15)): self.assertEqual(d("xc", wd, ws), d("xc", wd, ws, V3), (wd, ws))
    def test_acro_direction_unchanged(self):
        for wd, ws in ((290, 10), (30, 10), (90, 10), (260, 10), (180, 10), (330, 10)): self.assertEqual(d("acro", wd, ws), d("acro", wd, ws, V3), (wd, ws))
    def test_rain(self):
        h = win(precipitation=[0.2] * N + [0] * 0)
        for disc in ("xc", "acro"):
            self.assertEqual(rule(win(precipitation=[1.0] + [0] * (N - 1)), L, disc, "rain"), 0.0)
            self.assertGreater(rule(win(precipitation=[1.0] + [0] * (N - 1)), V3, disc, "rain"), 0.0)
    def test_no_xc_gust_rule_acro_keeps_it(self):
        keys = lambda r: [x["key"] for x in score_day(win(), L, 797)[r]]
        self.assertNotIn("gust", keys("xc_rules")); self.assertIn("gust", keys("acro_rules")); self.assertIn("cloud_base", keys("xc_rules"))
        self.assertIn("gust", [x["key"] for x in score_day(win(), V3, 797)["xc_rules"]])
    def test_cloud_base(self):
        for m, want in ((0, 0.0), (400, 0.4), (1000, 1.0), (1500, 1.0)):
            self.assertAlmostEqual(rule(win(temperature_2m=[20]*N, dew_point_2m=[20 - m / 125]*N), L, "xc", "cloud_base"), want, places=3)
if __name__ == "__main__": unittest.main()
