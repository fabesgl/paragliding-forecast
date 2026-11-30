"""Save the Mystic weather station's last 24 h (FreeFlightWx) to observations/ffwx_1234.csv in the BOM column layout, so the correction layer can learn at the launch.
Run by the GitHub job after the BOM step (on the laptop it writes to data/local_out/observations/). One request (h=24, no retry). Only full-resolution 10-minute rows are written,
never thinned ones; readings with impossible values are blanked first (ffwx.drop_impossible, counts printed); the first and last bin of the download are partial and left out. Append only, de-duplicated by time; re-running adds nothing twice.
If the newest saved row is more than 24 h old it warns that readings were missed (the gap is not filled). Any failure exits non-zero and writes nothing; the job step is continue-on-error.
The user-agent contact comes from FFWX_CONTACT (a GitHub secret); it is sent to the station but never printed.
The output file name is the `bom_station` of mystic_launch in sites/<site>.yaml (ffwx_1234).
Usage: python scripts/collect_ffwx.py [site_id]"""
import csv, datetime as dt, io, os, sys, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pgforecast import ffwx

URL = "https://www.freeflightwx.com/mystic/table.php"
HOURS = 24


def collect(csv_text, out_file, now):
    """Parse the station CSV and append its new full rows to out_file. Returns the number of rows added; raises ValueError for a download that cannot be used."""
    import pandas as pd
    raw = pd.read_csv(io.StringIO(csv_text)); missing = [c for c in ffwx.EXPECT_COLUMNS if c not in raw.columns]
    if missing or raw.empty: raise ValueError(f"the CSV has no data or lacks columns {missing}")
    raw, dropped = ffwx.drop_impossible(raw); print(ffwx.dropped_line(dropped))      # on the RAW readings, before they are averaged
    ten = ffwx.ten_minute(raw); rows = ffwx.bom_rows(ten, ffwx.dir_bins(raw))
    print(f"Downloaded {len(raw):,} readings = {len(ten):,} ten-minute rows ({(ten['resolution'] == 'full').sum():,} full, {(ten['resolution'] == 'thinned').sum():,} thinned); {len(rows):,} complete full rows to save.")
    if not rows: raise ValueError("no complete full-resolution rows in the download")
    existing = {}
    if Path(out_file).exists():
        with open(out_file, newline="") as fh:
            rd = csv.DictReader(fh)
            if rd.fieldnames != ffwx.BOM_COLS: raise ValueError(f"{out_file} has unexpected columns {rd.fieldnames}")
            existing = {r["obs_time_utc"]: r for r in rd}
    if existing:
        newest = dt.datetime.strptime(max(existing), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.UTC)
        if now - newest > dt.timedelta(hours=24): print(f"WARNING: the newest saved Mystic reading is {max(existing)}, more than 24 h old: readings were missed. The gap is not filled.")
    n = ffwx.append_new(existing, rows)
    Path(out_file).parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", newline="") as fh:
        w = csv.DictWriter(fh, ffwx.BOM_COLS); w.writeheader()
        for k in sorted(existing): w.writerow(existing[k])
    print(f"ok   {Path(out_file).name}: +{n} new, {len(existing)} total")
    return n


def main(argv=None, get=None, now=None):
    import requests
    argv = sys.argv[1:] if argv is None else argv; site = argv[0] if argv else "bright"; get = get or requests.get; now = now or dt.datetime.now(dt.UTC)
    cfg = yaml.safe_load((ROOT / "sites" / f"{site}.yaml").read_text()); sid = cfg["points"]["mystic_launch"].get("bom_station")
    if not sid: sys.exit("mystic_launch has no bom_station in the site file.")
    out = (ROOT if os.environ.get("GITHUB_ACTIONS") else ROOT / "data" / "local_out") / "observations" / f"{sid}.csv"
    contact = os.environ.get("FFWX_CONTACT", "").strip()
    ua = "Bright paragliding forecast, personal use" + (f", contact {contact}" if contact else "")
    if not contact: print("FFWX_CONTACT is not set: sending the user-agent without contact details.")
    print(f"Requesting the last {HOURS} h ...", flush=True)
    try: r = get(URL, params={"h": HOURS, "download": "csv"}, headers={"User-Agent": ua}, timeout=120)
    except requests.RequestException as e: sys.exit(f"Stopped: {type(e).__name__}. Nothing saved, no retry.")
    if r.status_code != 200 or "csv" not in r.headers.get("content-type", ""): sys.exit(f"Stopped: HTTP {r.status_code}, content-type {r.headers.get('content-type')}. Nothing saved, no retry.")
    try: collect(r.text, out, now)
    except ValueError as e: sys.exit(f"Stopped: {e}. Nothing saved.")


if __name__ == "__main__": main()
