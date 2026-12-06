"""Permanent Open-Meteo location IDs for the forecast points (collection-integrity Stage 2, approved 2026-12-06).

The ID of a point is fixed here and NEVER derived from its position in sites/<site>.yaml: reordering or extending the configuration must not change an existing ID.
Rules: an ID is never reused and never changed; a new point gets the next unused number (108, 109, ...) added below in the same commit as the point. Schema version 2 archives
send these IDs as the `location_id` request parameter (comma separated, same order as the coordinates) and the aligner requires the exact ID back."""
from types import MappingProxyType

_IDS = {"mystic_launch": 101, "bright_valley": 102, "mount_hotham": 103, "falls_creek": 104, "mount_buffalo": 105, "upwind_nw": 106, "upwind_sw": 107}
POINT_IDS = MappingProxyType(_IDS)


def check_register(ids=None):
    """Raises ValueError if the register has a non-integer, non-positive or duplicate ID."""
    ids = POINT_IDS if ids is None else ids
    vals = list(ids.values())
    if any(type(v) is not int or v <= 0 for v in vals): raise ValueError("location IDs must be positive integers")
    if len(set(vals)) != len(vals): raise ValueError("duplicate location ID in the register")


def ids_for(keys, ids=None):
    """IDs for the point keys, in the same order. A point without a registered ID is an error: no ID is ever invented."""
    ids = POINT_IDS if ids is None else ids; check_register(ids)
    missing = [k for k in keys if k not in ids]
    if missing: raise ValueError(f"no permanent location ID registered for: {missing}")
    return [ids[k] for k in keys]
