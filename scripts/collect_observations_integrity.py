#!/usr/bin/env python3
"""BOM + Mystic observation collection with original-response preservation, validation, change records and recovery (TODO 47; LOCAL DEVELOPMENT ONLY).
See src/pgforecast/obsstore.py. The operational collectors (collect_bom.py, collect_ffwx.py) and the daily workflow are unchanged and do not use this.

usage:
  python scripts/collect_observations_integrity.py [site] --live [--source bom|ffwx|all] [--out DIR]     ONE request per station (contacts BOM / FreeFlightWx)
  python scripts/collect_observations_integrity.py [site] --recover-only [--out DIR]                       recovery and verification only, no network
  python scripts/collect_observations_integrity.py [site] --adopt DIR [--out DIR]                         take DIR/<station>.csv over as each station's baseline
Without --live nothing is requested (exit 2). LIVE USE IS NOT AUTHORISED without Fabian's separate approval.
Output folder: --out, else $PGFORECAST_OUT/obs_integrity, else data/local_out/obs_integrity (never the committed observations/).
The FreeFlightWx contact comes from FFWX_CONTACT; it is sent in the user-agent and never stored or printed.
exit: 0 every station complete (or recovery/adoption clean), 3 a station partial or its coverage unknown, 1 a station failed or malformed (a response that
cannot be parsed is malformed and kept as evidence; it never stops the other stations), 4 store integrity or storage problem, 2 usage / no --live.
"""
import argparse, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import integrity as I, obsstore as O  # noqa: E402


def stations(site):
    import yaml
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text())
    return [("bom", str(s)) for s in cfg["bom_stations"]], [("ffwx", cfg["points"]["mystic_launch"]["bom_station"])]


def main(argv=None, get=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("site", nargs="?", default="bright"); ap.add_argument("--live", action="store_true"); ap.add_argument("--recover-only", action="store_true")
    ap.add_argument("--adopt"); ap.add_argument("--source", choices=["bom", "ffwx", "all"], default="all"); ap.add_argument("--out")
    try: a = ap.parse_args(argv)
    except SystemExit as e: return 2 if e.code else 0
    out = Path(a.out) if a.out else Path(os.environ["PGFORECAST_OUT"]) / "obs_integrity" if os.environ.get("PGFORECAST_OUT") else ROOT / "data/local_out/obs_integrity"
    if out.resolve() == (ROOT / "observations").resolve() or (ROOT / "observations").resolve() in out.resolve().parents:
        print("refused: the output folder must not be the committed observations/ folder", file=sys.stderr); return 2
    bom, ffwx = stations(a.site); todo = (bom if a.source in ("bom", "all") else []) + (ffwx if a.source in ("ffwx", "all") else [])
    st = O.Store(out); worst = 0
    if a.adopt:
        for _, sid in todo:
            src = Path(a.adopt) / f"{sid}.csv"
            if src.is_file():
                try: st.adopt(sid, src); print(f"adopted {src.name} as the baseline of {sid}")
                except (I.IntegrityError, ValueError) as e: print(f"NOT adopted {sid}: {e}"); worst = max(worst, 4)
        return worst
    if a.recover_only:
        for _, sid in todo:
            try:
                for act in st.recover(sid): print(f"{sid}: {act}")
            except (I.IntegrityError, I.Busy) as e: print(f"{sid}: STORE PROBLEM: {e}"); worst = 4
        v = st.verify(); print(json.dumps(v)[:2000]); return worst or (0 if v["consistent"] else 4)
    if not a.live:
        print("no --live: nothing requested (live collection is not authorised without separate approval)", file=sys.stderr); return 2
    if get is None:
        import requests
        get = requests.get
    contact = os.environ.get("FFWX_CONTACT", "").strip() or None
    rank = {O.COMPLETE: 0, O.PARTIAL: 3, O.COVERAGE_UNKNOWN: 3, O.FAILED: 1, O.MALFORMED: 1}
    for source, sid in todo:                                     # one station's failure never stops the others
        try: r = st.collect(source, sid, get, log=print, contact=contact)
        except (I.IntegrityError, I.Busy, OSError) as e: print(f"{source} {sid}: STORE PROBLEM, nothing changed: {type(e).__name__}: {e}"); worst = 4; continue
        code = rank[r["classification"]]
        worst = code if worst != 4 and (code == 1 or (code == 3 and worst == 0)) else worst
    return worst


if __name__ == "__main__":
    sys.exit(main())
