#!/usr/bin/env python3
"""Integrity records for the existing historical weather datasets (TODO 46; local only, no network, never changes a data file). See src/pgforecast/histrecords.py.

usage:
  python scripts/historical_integrity_records.py inventory [--dataset ID ...]            class of every file, no hashing, writes nothing
  python scripts/historical_integrity_records.py register  [--dataset ID ...]            record what is not recorded yet (incremental, restartable)
  python scripts/historical_integrity_records.py verify    [--dataset ID ...] [--level full|routine]
  python scripts/historical_integrity_records.py sha256sum --dataset ID                  records as `sha256sum -c` input (run it inside the data root)
options: --base DIR (repository root; default this checkout), --meta DIR (records; default <base>/data/integrity), --json
exit: 0 everything requested passed (register: RECORDED; verify: VERIFIED / SIZE_ONLY / NOT_BASELINED / SNAPSHOT_UNCHANGED), 1 anything else, 2 usage error.
"""
import argparse, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "src"))
from pgforecast import histrecords as H, integrity as I  # noqa: E402

OK_VERIFY = {"VERIFIED", "SIZE_ONLY", "NOT_BASELINED", "SNAPSHOT_UNCHANGED"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["inventory", "register", "verify", "sha256sum"])
    ap.add_argument("--dataset", action="append", choices=sorted(H.DATASETS)); ap.add_argument("--level", choices=[I.FULL, I.ROUTINE], default=I.FULL)
    ap.add_argument("--base", default=str(HERE)); ap.add_argument("--meta"); ap.add_argument("--json", action="store_true")
    try: a = ap.parse_args(argv)
    except SystemExit as e: return 2 if e.code else 0
    base = Path(a.base); meta = Path(a.meta) if a.meta else H.default_meta(base); ids = a.dataset or list(H.DATASETS)
    if not base.is_dir(): print(f"no such folder: {base}", file=sys.stderr); return 2
    if a.command == "sha256sum":
        if len(ids) != 1: print("sha256sum needs exactly one --dataset", file=sys.stderr); return 2
        print("\n".join(H.sha256sum_lines(base, ids[0], meta))); return 0
    t0 = time.monotonic(); out = []
    for ds in ids:
        if a.command == "inventory":
            inv = H.inventory(base, ds, meta)
            if inv is None: out.append({"dataset": ds, "result": "ABSENT"}); continue
            counts = {}
            for _, c, _ in inv: counts[c] = counts.get(c, 0) + 1
            size = sum(os.lstat(base / H.DATASETS[ds]["root"] / r).st_size for r, c, _ in inv if c != H.EXCLUDED)
            out.append({"dataset": ds, "result": "UNCLASSIFIED" if "unclassified" in counts else "OK", "counts": counts, "bytes": size,
                        "unclassified": [f"{r}: {w}" for r, c, w in inv if c == "unclassified"]})
        elif a.command == "register":
            out.append(H.register(base, ds, meta, log=(lambda s: None) if a.json else (lambda s: print("  " + s, flush=True))))
        else:
            out.append(H.verify(base, ds, meta, a.level))
        if not a.json: print(json.dumps(out[-1], default=str)[:2000], flush=True)
    total = {"seconds": round(time.monotonic() - t0, 1), "metadata_bytes": H.overhead_bytes(meta) if meta.exists() else 0}
    if a.json: print(json.dumps({"results": out, **total}, indent=1, default=str))
    else: print(json.dumps(total))
    good = {"inventory": {"OK"}, "register": {"RECORDED"}, "verify": OK_VERIFY}[a.command]
    return 0 if all(r.get("result") in good for r in out) else 1


if __name__ == "__main__":
    sys.exit(main())
