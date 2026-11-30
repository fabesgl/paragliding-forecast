"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rules_v5 -v
rules-v5 is a CANDIDATE (sites/bright/rules_v5.yaml, not live): XC launch direction with a NNE-NE side reduction (XC only), a cloud base rule,
rain zero at 1.0 mm. v3 and v4 must still score exactly as before (their XC/acro % are pinned below)."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT))
from pgforecast.rules import score_day
from pgforecast.rules_config import load_rules
from tests.test_rules_config import SCEN, win, N

V3 = load_rules("bright", file="rules_v3.yaml"); V4 = load_rules("bright", file="rules_v4.yaml"); V5 = load_rules("bright", file="rules_v5.yaml")
def rule(h, rules, disc, key):
    r = score_day(h, rules, 797)[f"{disc}_rules"]; return {x["key"]: x for x in r}[key]["factor"]
def xcdir(wd, ws): return rule(win(wind_direction_10m=[wd]*N, wind_speed_10m=[ws]*N), V5, "xc", "direction")
def acrodir(wd, ws): return rule(win(wind_direction_10m=[wd]*N, wind_speed_10m=[ws]*N), V5, "acro", "direction")
def cbf(above_launch_m): return rule(win(temperature_2m=[20]*N, dew_point_2m=[20 - above_launch_m / 125]*N), V5, "xc", "cloud_base")

class V5Rules(unittest.TestCase):
    def test_version_and_loading(self):
        self.assertEqual((V3["version"], V4["version"], V5["version"]), ("v3_pilot_rules", "v4_flight_data_rules", "v5_hybrid_rules"))
    def test_ne_side_xc_only(self):
        self.assertEqual(xcdir(30, 10), 0.85); self.assertEqual(acrodir(30, 10), 1.0)
    def test_edges_of_ne_side(self):
        self.assertEqual(xcdir(22.5, 10), 1.0); self.assertEqual(xcdir(45, 10), 0.85); self.assertEqual(xcdir(46, 10), 0.0)
    def test_north_full_score(self): self.assertEqual(xcdir(0, 10), 1.0); self.assertEqual(xcdir(330, 10), 1.0)
    def test_wrong_direction_zero(self): self.assertEqual(xcdir(90, 10), 0.0)
    def test_calm_ignores_direction(self): self.assertEqual(xcdir(90, 4), 1.0); self.assertEqual(xcdir(30, 4), 1.0)
    def test_cloud_base_line(self):
        for m, want in ((0, 0.0), (400, 0.4), (1000, 1.0), (1500, 1.0)): self.assertAlmostEqual(cbf(m), want, places=3)
    def test_cloud_base_no_data(self):
        self.assertIsNone(rule(win(temperature_2m=[None]*N), V5, "xc", "cloud_base"))
    def test_rain_one_mm_zero_in_v5(self):
        h = win(precipitation=[1.0] + [0.0]*(N-1))
        self.assertEqual(rule(h, V5, "xc", "rain"), 0.0); self.assertEqual(rule(h, V5, "acro", "rain"), 0.0)
        self.assertGreater(rule(h, V4, "xc", "rain"), 0.2)            # v4 (zero at 2.0 mm) is not zero at 1 mm
    def test_acro_rules_same_as_v4_except_rain(self):
        for name, h in SCEN.items():
            a4, a5 = {x["key"]: x["factor"] for x in score_day(h, V4, 797)["acro_rules"]}, {x["key"]: x["factor"] for x in score_day(h, V5, 797)["acro_rules"]}
            self.assertEqual({k: v for k, v in a4.items() if k != "rain"}, {k: v for k, v in a5.items() if k != "rain"}, name)
    def test_v5_xc_rule_set(self):
        keys = [x["key"] for x in score_day(win(), V5, 797)["xc_rules"]]
        for k in ("direction", "cloud_base", "wind", "w850", "sunshine", "thermals", "southerly_aloft", "cape", "rain"): self.assertIn(k, keys)
        self.assertNotIn("gust", keys)

class OldSetsUnchanged(unittest.TestCase):
    V3_PCT = {'good': (100, 93), 'gusty': (55, 55), 'south_synoptic': (0, 0), 'wrong_dir_light': (100, 65), 'rain_low_base': (0, 0), 'weak_thermals': (13, 15), 'acro_border': (100, 90), 'no_blh_no_cape': (99, 93), 'stormy': (10, 0), 'mixed_dirs': (50, 50)}
    V4_PCT = {'good': (97, 93), 'gusty': (97, 55), 'south_synoptic': (0, 0), 'wrong_dir_light': (97, 65), 'rain_low_base': (0, 0), 'weak_thermals': (0, 15), 'acro_border': (35, 90), 'no_blh_no_cape': (97, 93), 'stormy': (0, 0), 'mixed_dirs': (97, 50)}
    def test_v3_v4_scores_pinned(self):
        for rules, pin in ((V3, self.V3_PCT), (V4, self.V4_PCT)):
            self.assertEqual({k: (score_day(h, rules, 797)["xc"], score_day(h, rules, 797)["acro"]) for k, h in SCEN.items()}, pin)
    def test_v3_v4_have_no_new_rules(self):
        for rules in (V3, V4):
            self.assertNotIn("cloud_base", rules["xc"]); self.assertNotIn("xc_ne_side", rules["direction"])
            self.assertNotIn("cloud_base", [x["key"] for x in score_day(win(), rules, 797)["xc_rules"]])
        self.assertTrue(V3["xc"]["launch_direction"]); self.assertNotIn("launch_direction", V4["xc"])
        self.assertEqual(V4["shared"]["rain"]["zero_at_mm"], 2.0)
if __name__ == "__main__": unittest.main()
