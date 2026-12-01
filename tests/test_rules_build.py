"""Run: PYTHONPATH=src .venv/bin/python -m unittest tests.test_rules_build -v   (pure maths on made-up data, no data files)"""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("rules_build", ROOT / "scripts" / "rules_build.py"); RB = importlib.util.module_from_spec(spec); spec.loader.exec_module(RB)
CFG = dict(margin=0.25, arc=[135, 247], min850=25)


def fake_days(n=240, seed=0):
    """Made-up build days: 'signal' separates good from bad (good days high), 'noise' does not."""
    rng = np.random.default_rng(seed); band = rng.choice(["ge20", "5-20", "lt5", "free_not_flown"], n, p=[.4, .2, .2, .2])
    rank = {"ge20": 3, "5-20": 2, "lt5": 1, "free_not_flown": 0}; r = np.array([rank[b] for b in band])
    d = pd.DataFrame(dict(date=[f"202{2 + i % 2}-{1 + (i // 40) % 12:02d}-{1 + i % 28:02d}" for i in range(n)], band=band, best_km=np.where(r == 3, 40.0, np.where(r == 2, 10.0, np.where(r == 1, 2.0, 0.0))) + rng.random(n)))
    d["year"] = d["date"].str[:4]; d["week"] = d["date"].map(RB.week_of)
    d["signal"] = r * 10.0 + rng.normal(0, 4, n); d["noise"] = rng.normal(0, 1, n)
    d["w850"] = 5.0; d["d850deg"] = 330.0; d["f_rain_barra"] = 1.0; d["f_cape_barra"] = 1.0
    return d


class T(unittest.TestCase):
    def test_auc(self):
        self.assertAlmostEqual(RB.auc([5, 6, 7], [1, 2, 3], "high"), 1.0); self.assertAlmostEqual(RB.auc([5, 6, 7], [1, 2, 3], "low"), 0.0)
        self.assertAlmostEqual(RB.auc([1, 2], [1, 2], "high"), 0.5)                  # ties count half
        self.assertTrue(np.isnan(RB.auc([], [1])))

    def test_fit_limits_low_and_high(self):
        good, gm = np.arange(0, 100.0), np.arange(0, 200.0)                         # good days 0-99, good+medium 0-199
        lim, zero = RB.fit_limits(good, gm, "low", 1); self.assertAlmostEqual(lim, 89); self.assertAlmostEqual(zero, 195)
        lim, zero = RB.fit_limits(good, gm, "high", 1); self.assertAlmostEqual(lim, 10); self.assertAlmostEqual(zero, 4)
        lim, zero = RB.fit_limits(good, gm, "low", 5); self.assertEqual(lim % 5, 0); self.assertEqual(zero % 5, 0)

    def test_fit_limits_cap_never_loosens(self):
        good, gm = np.arange(0, 100.0), np.arange(0, 200.0)
        lim, zero = RB.fit_limits(good, gm, "low", 1, cap_zero=45); self.assertEqual(zero, 45); self.assertLess(lim, zero)      # data wanted 195: capped at today's zero_at
        lim, zero = RB.fit_limits(good, gm, "low", 1, cap_zero=300); self.assertAlmostEqual(zero, 195)                         # a tighter fit is kept

    def test_zero_always_beyond_limit(self):
        lim, zero = RB.fit_limits([5, 5, 5, 5], [5, 5, 5, 5], "low", 1); self.assertGreater(zero, lim)
        lim, zero = RB.fit_limits([5, 5, 5, 5], [5, 5, 5, 5], "high", 1); self.assertLess(zero, lim)

    def test_soft_rule_never_below_floor(self):
        p = dict(limit=10, zero_at=20, soft=True); f = RB.factor_vec([5, 10, 15, 100, np.nan], p, "low", 0.25)
        self.assertAlmostEqual(f[0], 1.0); self.assertGreater(f[1], 0.85); self.assertAlmostEqual(f[3], RB.SOFT_FLOOR); self.assertTrue(np.isnan(f[4]))
        hard = RB.factor_vec([100], dict(limit=10, zero_at=20, soft=False), "low", 0.25); self.assertAlmostEqual(hard[0], 0.0)

    def test_southerly_nogo(self):
        r = RB.southerly_nogo([30, 30, 20, np.nan], [200, 330, 200, 200], [135, 247], 25)
        self.assertEqual(list(r[:3]), [0.0, 1.0, 1.0]); self.assertTrue(np.isnan(r[3]))                # strong south = no-go; strong north or weak south is not

    def test_screen_keeps_signal_drops_noise(self):
        d = fake_days(); a = RB.screen(d, dict(name="s", col="signal", better="high")); b = RB.screen(d, dict(name="n", col="noise", better="high"))
        self.assertTrue(a["passed"], a["why"]); self.assertGreater(a["auc"], 0.9); self.assertFalse(b["passed"])
        self.assertEqual(RB.screen(d, dict(name="s", col="signal", better="data"))["better"], "high")        # data picks the side

    def test_week_boot_range_brackets_estimate(self):
        d = fake_days(); x = d["signal"].to_numpy(); g = (d["band"] == "ge20").to_numpy(); b = (d["band"] == "lt5").to_numpy()
        lo, hi = RB.week_boot(d["week"].to_numpy(), lambda i: RB.auc(x[i][g[i]], x[i][b[i]], "high"), n=200)
        est = RB.auc(x[g], x[b], "high"); self.assertLessEqual(lo, est); self.assertGreaterEqual(hi, lo); self.assertGreater(lo, 0.5)

    def test_selection_keeps_signal_not_noise_and_needs_both_years(self):
        d = fake_days(); d["weak"] = np.random.default_rng(9).normal(0, 1, len(d)); base = [dict(name="weak", kind="fit", col="weak", barra_col=None, better="low", step=0.1, current=(0, 0))]
        sig = dict(name="signal", kind="fit", col="signal", barra_col=None, better="high", step=1, current=(0, 0)); noi = dict(name="noise", kind="fit", col="noise", barra_col=None, better="high", step=0.1, current=(0, 0))
        kept, log = RB.select_rules(d, base, [sig, noi], {}, CFG)
        self.assertEqual([k["name"] for k in kept], ["signal"]); self.assertEqual([e["kept"] for e in log], [True, False])

    def test_zmla_rule_needs_extra_gain(self):
        d = fake_days(); d["weak"] = np.random.default_rng(9).normal(0, 1, len(d)); d["signal2"] = d["signal"] + np.random.default_rng(5).normal(0, 1, len(d))              # almost a copy of an input already in
        sig = dict(name="signal", kind="fit", col="signal", barra_col=None, better="high", step=1, current=(0, 0)); twin = dict(name="twin", kind="fit", col="signal2", barra_col=None, better="high", step=1, current=(0, 0), zmla=True)
        weak = dict(name="weak", kind="fit", col="weak", barra_col=None, better="low", step=0.1, current=(0, 0)); kept, log = RB.select_rules(d, [weak], [sig, twin], {}, CFG); self.assertEqual([k["name"] for k in kept], ["signal"])

    def test_build_days_only_drops_test_years(self):
        d = pd.DataFrame(dict(date=["2023-12-31", "2024-01-01", "2025-03-03", "2022-05-05", "2022-06-06"], year=["2023", "2024", "2025", "2022", "2022"], both=[True, True, True, True, False],
                              band=["ge20", "ge20", "lt5", "comp", "lt5"]))
        out = RB.build_days_only(d); self.assertEqual(list(out["date"]), ["2023-12-31"]); self.assertTrue((out["date"] < "2024-01-01").all())

    def test_frozen_hash_guard(self):
        with tempfile.TemporaryDirectory() as t:
            j, s = Path(t) / "f.json", Path(t) / "f.sha256"; j.write_text(json.dumps({"a": 1})); s.write_text(RB.sha256_of(j) + "  f.json\n")
            self.assertEqual(RB.check_frozen(j, s), {"a": 1})
            j.write_text(json.dumps({"a": 2}))
            with self.assertRaises(SystemExit): RB.check_frozen(j, s)                                          # changed after freezing: stop
            with self.assertRaises(SystemExit): RB.check_frozen(Path(t) / "none.json", s)

    def test_score_rows_weakest_link_and_barra_swap(self):
        d = pd.DataFrame(dict(a=[1.0, 50.0], a_b=[50.0, 1.0], w850=[5.0, 5.0], d850deg=[330.0, 330.0], f_rain_barra=[1.0, 1.0], f_cape_barra=[1.0, 0.5]))
        rules = [dict(name="a", kind="fit", col="a", barra_col="a_b", better="low")]; params = {"a": dict(limit=10, zero_at=20, soft=False)}
        st = RB.score_rows(d, rules, params, CFG); self.assertEqual(st[0], 100.0); self.assertEqual(st[1], 0.0)
        ba = RB.score_rows(d, rules, params, CFG, "barra"); self.assertEqual(ba[0], 0.0); self.assertEqual(ba[1], 50.0)       # swapped input, and CAPE 0.5 is the weakest link
        d["w850"] = 40.0; d["d850deg"] = 200.0; self.assertEqual(list(RB.score_rows(d, rules, params, CFG)), [0.0, 0.0])         # strong southerly aloft: no-go

    def test_scale_check_medians_and_shares(self):
        dates = [f"2022-01-{i:02d}" for i in range(1, 11)]
        fc = pd.DataFrame(dict(date=dates * 2, model=["a"] * 10 + ["b"] * 10, w850=[10.0] * 20, rsds=[600.0] * 20, thermals_nozmla=[1.5] * 20))          # two models average to the same value
        ba = pd.DataFrame(dict(date=dates, w850=[20.0] * 10, rsds=[500.0] * 10, thermals_nozmla=[1.5] * 10))
        rules = [dict(name="wind_850", unit="km/h", better="low", limit=16, zero_at=24), dict(name="sunshine", unit="W/m2", better="high", limit=520, zero_at=380),
                 dict(name="thermals_no_mixing_height", unit="m/s", better="high", limit=1.2, zero_at=1.0)]
        r = RB.scale_check(fc, ba, rules).set_index("input")
        self.assertEqual(r.loc["wind_850", "median_difference"], -10.0); self.assertEqual(r.loc["wind_850", "past_limit_forecast"], 0.0); self.assertEqual(r.loc["wind_850", "past_limit_barra"], 1.0)
        self.assertEqual(r.loc["sunshine", "past_limit_barra"], 1.0); self.assertEqual(r.loc["sunshine", "past_zero_barra"], 0.0); self.assertEqual(r.loc["thermals_no_mixing_height", "median_difference"], 0.0)

    def test_window_site_arms(self):
        from pgforecast import receta
        R = receta.site("bright"); a, b, c = (RB.window_site(R, x) for x in "abc")
        self.assertEqual((a.window_mode, b.window_mode, c.window_mode), ("fixed", "seasonal", "seasonal"))
        self.assertEqual(a.window_hours_for("2026-07-01"), R.window_hours)                      # fixed arm: 11-16 all year, scored as before
        self.assertEqual(b.window_hours_for("2026-01-15"), (10, 20)); self.assertEqual(c.window_hours_for("2026-01-15"), R.window_hours)
        self.assertEqual(b.window_hours_for("2026-07-01"), c.window_hours_for("2026-07-01")); self.assertEqual(c.window_hours_for("2026-10-01"), (11, 17))
        self.assertEqual(RB.season_of("2026-12-01"), "summer"); self.assertEqual(R.window_mode, "fixed")        # the shared site object is untouched

    def test_compare_sign_and_weeks(self):
        rng = np.random.default_rng(3); n = 120; km = rng.choice([0.0, 3.0, 12.0, 40.0], n); dates = [(pd.Timestamp("2024-01-01") + pd.Timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]
        good = km + rng.normal(0, 1, n); bad = rng.normal(0, 30, n)
        r = RB.compare(pd.DataFrame(dict(date=dates, best_km=km, xc_new=good, xc_old=bad)), n=200)
        self.assertGreater(r["diff"], 0); self.assertGreater(r["lo"], 0); self.assertEqual(r["days"], n); self.assertGreater(r["new"], r["old"])
        r2 = RB.compare(pd.DataFrame(dict(date=dates, best_km=km, xc_new=bad, xc_old=good)), n=200); self.assertLess(r2["diff"], 0); self.assertLess(r2["hi"], 0)

    def test_frozen_setup_stops_on_changed_limits(self):
        with tempfile.TemporaryDirectory() as t:
            old = RB.OUT; RB.OUT = Path(t)
            try:
                (Path(t) / "frozen_limits.json").write_text("{}"); (Path(t) / "frozen_limits.sha256").write_text("0" * 64 + "  frozen_limits.json")
                with self.assertRaises(SystemExit): RB.frozen_setup()
            finally: RB.OUT = old


if __name__ == "__main__":
    unittest.main()


class V4FileMatchesBuild(unittest.TestCase):
    """rules-v4: the frozen rules_v4.yaml XC % (rules.py score_day on sites/bright/rules_v4.yaml) equals rules_build.py's scorer with the frozen limits, on the same model-day inputs."""
    RULES = [dict(name="launch_wind", kind="fit", col="ws_station", barra_col="ws_barra", better="low"), dict(name="wind_850", kind="fit", col="w850", barra_col=None, better="low"),
             dict(name="sunshine", kind="fit", col="rsds", barra_col=None, better="high"), dict(name="thermals_no_mixing_height", kind="fit", col="thermals_nozmla", barra_col=None, better="high")]
    PARAMS = {"launch_wind": dict(limit=20, zero_at=32, soft=False), "wind_850": dict(limit=16, zero_at=24, soft=False),
              "sunshine": dict(limit=520, zero_at=380, soft=False), "thermals_no_mixing_height": dict(limit=1.2, zero_at=1.0, soft=False)}

    def test_same_score_on_random_days(self):
        from pgforecast.rules import score_day
        from pgforecast.rules_config import load_rules
        live = load_rules("bright", file="rules_v4.yaml"); rng = np.random.default_rng(7); rows, want, weakest = [], [], []
        for _ in range(400):
            n = 6; u = lambda a, b: [float(x) for x in rng.uniform(a, b, n)]
            h = dict(wind_speed_10m=u(0, 35), wind_direction_10m=u(0, 360), wind_gusts_10m=u(5, 50), wind_speed_850hPa=[float(rng.uniform(0, 40))] * n,
                     wind_direction_850hPa=[float(rng.uniform(0, 360))] * n, wind_speed_700hPa=u(0, 50), temperature_2m=u(10, 35), dew_point_2m=u(-5, 20),
                     boundary_layer_height=u(300, 3500) if rng.random() < .7 else [None] * n, shortwave_radiation=u(100, 1000), cape=u(0, 2500),
                     cloud_cover_low=u(0, 100), precipitation=[float(x) for x in rng.choice([0, 0, 0, 0.1, 0.5], n)])
            if rng.random() < .1: h["wind_speed_850hPa"] = [None] * n
            r = RB.model_day_row(h, self.RULES, 797)
            if r is None: continue
            sc = score_day(h, live, 797); rows.append(r); want.append(sc["xc"])
            weakest.append(min((x for x in sc["xc_rules"] if x["factor"] is not None), key=lambda x: x["factor"])["key"])
        got = [int(x) for x in RB.score_rows(pd.DataFrame(rows), self.RULES, self.PARAMS, CFG)]
        self.assertGreater(len(rows), 300)
        for g, w, k in zip(got, want, weakest):
            # rules_build.py reads the rain and CAPE factors from the rule table, where they are rounded to 3 decimals: when one of them is the weakest rule
            # its score can be 1 point off the live (unrounded) one. Everything else must match exactly.
            if k in ("rain", "cape"): self.assertLessEqual(abs(g - w), 1)
            else: self.assertEqual(g, w, k)
        self.assertGreater(len(set(want)), 20)                                     # the days spread over the scale, not all 0 or 100

    def test_params_are_the_frozen_ones(self):
        fz = RB.OUT / "frozen_limits.json"
        if not fz.exists(): self.skipTest("frozen_limits.json is local (data/)")
        rules, params, cfg = RB.frozen_setup()
        self.assertEqual(params, self.PARAMS); self.assertEqual([(e["name"], e["col"], e["better"]) for e in rules], [(e["name"], e["col"], e["better"]) for e in self.RULES]); self.assertEqual(cfg, CFG)


class TestNewRunDir(unittest.TestCase):
    def test_never_reuses_a_folder(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            a = RB.new_run_dir(Path(t), "v3.1_pilot_rules", "2026-12-01"); b = RB.new_run_dir(Path(t), "v3.1_pilot_rules", "2026-12-01")
            self.assertEqual(a.name, "v3.1_pilot_rules_2026-12-01"); self.assertEqual(b.name, "v3.1_pilot_rules_2026-12-01_2"); self.assertTrue(a.exists() and b.exists())
