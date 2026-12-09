"""Helper run as a SEPARATE PROCESS by tests/test_stage4_round3.py: prints the archive sources' status as JSON. argv: project root of the simulated tree.
Environment switches simulate failures inside that process only: FAIL_MAIN_WRITE (the atomic rewrite of the block record fails), FAIL_JOURNAL (the journal append fails), KILL_IN_REPLACE (the process is killed in the rename)."""
import json, os, sys
from pathlib import Path
from pgforecast import archivesrc as AR, covmonitor as CM, sourcetables as ST

if os.environ.get("FAIL_MAIN_WRITE"):
    def boom(*a, **k): raise OSError("simulated write failure")
    CM.write_state = boom
if os.environ.get("FAIL_JOURNAL"):
    real_open = os.open
    def no_journal(path, *a, **k):
        if str(path).endswith(".journal"): raise OSError("simulated journal failure")
        return real_open(path, *a, **k)
    AR.os.open = no_journal
if os.environ.get("KILL_IN_REPLACE"):
    def die(*a, **k): os._exit(9)
    os.replace = die
try:
    s = ST.archive_sources(Path(sys.argv[1]))
    print(json.dumps({"active": sorted(x["source_id"] for x in s if x["active"]), "status": {x["source_id"]: x["status"] for x in s}}))
except Exception as e: print(json.dumps({"error": f"{type(e).__name__}: {str(e)[:200]}"}))
