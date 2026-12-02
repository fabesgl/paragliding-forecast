"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_sidebyside -v"""
import csv, datetime as dt, tempfile, unittest
from pathlib import Path
from pgforecast import sidebyside as S
from pgforecast.rules_config import load_rules

def inputs(n=5):
    return {"wind_speed_10m": [14.0]*n, "wind_direction_10m": [350.0]*n, "wind_gusts_10m": [20.0]*n, "wind_speed_850hPa": [12.0]*n,
            "wind_direction_850hPa": [330.0]*n, "temperature_2m": [24.0]*n, "dew_point_2m": [6.0]*n, "cloud_cover_low": [10.0]*n,
            "shortwave_radiation": [700.0]*n, "cape": [100.0]*n, "precipitation": [0.0]*n, "boundary_layer_height": [1800.0]*n}

class SideBySide(unittest.TestCase):
    def test_one_row_per_rule_set_with_version_tags(self):
        live = load_rules("bright"); sets = S.load_sets("bright", ["rules_v4.yaml", "rules_v5.yaml"], live)
        self.assertEqual([v for v, _ in sets], [live["version"], "v4_flight_data_rules", "v5_hybrid_rules"])
        rows = S.rows(sets, {"2026-12-02": ({"gfs_seamless": inputs(), "icon_seamless": inputs()}, None)}, 797, "t", dt.date(2026, 12, 1))
        self.assertEqual([r[3] for r in rows], [v for v, _ in sets]); self.assertEqual({(r[1], r[2], r[6], r[7]) for r in rows}, {("2026-12-02", 1, 2, "gfs_seamless+icon_seamless")})
        d = Path(tempfile.mkdtemp()) / "x.csv"; S.append(d, rows); S.append(d, rows)
        self.assertEqual(len(list(csv.reader(d.open()))), 1 + 2 * len(rows))                     # header once, append only

    def test_live_set_matches_a_direct_average_of_the_models(self):
        live = load_rules("bright"); from pgforecast.rules import score_day
        a, b = inputs(), {**inputs(), "wind_speed_10m": [25.0]*5}
        xcs = [score_day(h, live, 797)["xc"] for h in (a, b)]
        self.assertEqual(S.score_set(live, {"m1": a, "m2": b}, None, 797)[0], round(sum(xcs) / 2))

    def test_broken_rule_file_is_skipped_with_a_warning(self):
        live = load_rules("bright"); warns = []
        sets = S.load_sets("bright", ["nope.yaml", "rules_v4.yaml"], live, warn=warns.append)
        self.assertEqual(len(sets), 2); self.assertEqual(len(warns), 1); self.assertIn("nope.yaml", warns[0])
        bad = ("broken", {"version": "broken"})                                                    # loads but cannot score
        warns.clear(); rows = S.rows(sets + [bad], {"2026-12-02": ({"m": inputs()}, None)}, 797, "t", dt.date(2026, 12, 1), warn=warns.append)
        self.assertEqual([r[3] for r in rows], [v for v, _ in sets]); self.assertEqual(len(warns), 1)

    def test_site_config_logs_only_live_and_original_v3(self):
        """TODO 15 build part 1: the real sites/bright.yaml logs the live set and v3_pilot_rules only (no new v4/v5 rows); history is untouched on append."""
        import yaml
        root = Path(__file__).resolve().parents[1]
        cfg = yaml.safe_load((root / "sites" / "bright.yaml").read_text()); live = load_rules("bright")
        self.assertEqual(cfg["logged_rule_sets"], ["rules_v3.yaml"])
        sets = S.load_sets("bright", cfg["logged_rule_sets"], live)
        self.assertEqual([v for v, _ in sets], ["v3.1_pilot_rules", "v3_pilot_rules"])
        rows = S.rows(sets, {"2026-12-03": ({"m1": inputs()}, None)}, 797, "t", dt.date(2026, 12, 2))
        self.assertEqual([r[3] for r in rows], ["v3.1_pilot_rules", "v3_pilot_rules"])
        d = Path(tempfile.mkdtemp()) / "log.csv"; old = [["t0", "2026-12-02", 1, "v4_flight_data_rules", 50, 40, 2, "a+b"]]
        S.append(d, old); before = d.read_text(); S.append(d, rows)
        self.assertTrue(d.read_text().startswith(before))                                          # existing rows (incl. old v4 rows) unchanged
        self.assertEqual(len(list(csv.reader(d.open()))), 1 + 1 + 2)
        for f in ("rules_v4.yaml", "rules_v5.yaml"): self.assertTrue((root / "sites" / "bright" / f).exists())   # the files stay usable

if __name__ == "__main__": unittest.main()
