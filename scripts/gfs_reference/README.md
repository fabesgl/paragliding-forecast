# NOAA GFS reference tools (version-controlled 2026-12-12, historical integrity Stage 5, TODO 45)

These are the tools that collected, converted and verified the NOAA GFS reference collection in `data/raw/gfs_reference/` (2026-12-09: 19 historical + 17 recent days,
144 cycles, 1,152 GRIB2 subsets with their provider indexes, 144 regional NetCDF files). **No further collection into this folder, conversion here or scientific comparison is authorised** (since 2026-12-23 the bulk collection runs separately through `collect_gfs_bulk.py` into `data/raw/gfs_bulk/`, which uses these tools unchanged; DECISIONS 2026-12-23);
the scientific comparison against BARRA-C2 and observations was done separately (M4 Batch C REPORT_v2 §3; closed out 2026-12-16, `design/data_foundation.md` L). Data, logs, manifests and the tools' virtual environment stay
outside Git (`data/` is ignored). Design record: `design/data_foundation.md` H1.

## Provenance of each file

The as-run originals are kept **unchanged** in `data/raw/gfs_reference/tools/` (they produced the existing data). SHA-256 of the originals:

| Tracked file | Original SHA-256 | Relation |
|---|---|---|
| `fetch_gfs_ref.py` | `eb09af4a7e16e77095c6f0e4c882540a6cc061e971d29264fdeac146eb79e337` | corrected (docstring lists the corrections) |
| `convert_cycle.py` | `e80b9da75598b454cc736526ade4545e793a9707432b41019cf6304f6302ddea` | corrected; conversion arithmetic unchanged |
| `verify_cycle.py` | `45c3cc8999e70785776d6066e2600b334b85680e173b9d445f857117e5cd12c1` | corrected; equal-mask exact comparison unchanged, checks added, mask-difference crash fixed (B2-2) |
| `convert_all.sh` | `72aa2b53c21f4c5680caa92e003af78d42c6ae9f621a788576ac687138c6a31a` | corrected (explicit data folder, no `/tmp`) |
| `compare_gfs.py` | `4ab52ed4cfd12f0d9cc869424eafcd5f58ec9a0e25e8bb722d9e9460e571119a` | verbatim (scientific comparison; NOT run; 30-minute BARRA alignment defect, do not run: TODO 49) |
| `history/convert_watch.sh` | `5a79f35bf9b4378fb66d670196f67aab2659295a2849076d7368b842a24d7c91` | verbatim record, not executable |
| `history/finish_recent.sh` | `a99b5090f8540cdac95631a831ebc2dbb694eb1a0e890cf4db100f87343c0ff5` | verbatim record, not executable |
| `history/resume_after_restart.sh` | `aab7ef507b2fac977adb6f389307a602a178263cac4faf5ac56dba7011ba294f` | verbatim record, not executable |
| `history/run_historical.sh` | `a409206df14b5b0fb4cb8c00cfb79f737b6ec2575f1c7f9c99d4efeab8c597f1` | verbatim record, not executable |
| `history/run_phase2.sh` | `23f532c53e0a329abede714c55e4487d1c5715f52f601c799ec76131c579c0cc` | verbatim record, not executable |

`history/` holds the one-off orchestration scripts of the 2026-12-09 runs (mode 0644). They assume the old location (`tools/` inside the data folder) and **start
downloads**: they are records of what was run, never to be executed. `tests/test_gfs_tools.py` checks every verbatim file against the SHA-256 above.

## Interpreters and dependencies

- `fetch_gfs_ref.py`: standard library only, `python3 -I` (as run).
- `convert_cycle.py`, `verify_cycle.py`: the collection's isolated interpreter `data/raw/gfs_reference/venv/bin/python -I` (Python 3.14.4, ecCodes 2.50.0,
  netCDF4 1.7.5.1.post1, numpy 2.5.5; full list `requirements-gfs.txt`). Not installed in the project `.venv`.
- `compare_gfs.py`: project `.venv` (xarray). Not run.
- `scripts/verify_gfs_reference.py` (independent request-versus-delivery and identity verification, `src/pgforecast/gfsref.py`): project `.venv`, no ecCodes.

## Verification commands (read-only)

```
.venv/bin/python scripts/verify_gfs_reference.py                       # every cycle: manifest, SHA-256, provider index, GRIB2 identity, NetCDF provenance
.venv/bin/python scripts/verify_gfs_reference.py --cycle 20261123/12   # one cycle
data/raw/gfs_reference/venv/bin/python -I scripts/gfs_reference/verify_cycle.py data/raw/gfs_reference 20261123 12   # exact values of one cycle (ecCodes)
```

## Corrections made in TODO 45 (none changes a stored byte)

1. `fetch_gfs_ref.py`: the data-count check was dead code (`... and False`); now data values must equal grid points (no bitmap) or the bitmap's set bits.
2. `fetch_gfs_ref.py`: provider index written atomically before the subset; folder fsync after every rename, after new folders and after the manifest line; failures fsynced. A failed publication removes its temporary file.
3. `convert_cycle.py`: never replaces an existing NetCDF (`os.link` publication), folder fsync, unique temporary name removed on failure, repeated manifest keys refused.
4. `verify_cycle.py`: input checksums and sizes, per-step message counts, NetCDF provenance attributes, repeated/missing manifest keys and missing NetCDF as failures.
   Finding B2-2 (in the as-run original too): when a missing-value mask differed, the verifier still compared the values and crashed on the
   shape mismatch (a traceback and a non-zero exit, so never a false pass, but no report). Values are now compared only when the masks agree.
5. `convert_all.sh`: explicit data folder argument; temporary list inside the data folder; an unverified existing NetCDF is reported, not reconverted.
