"""Small pure helpers shared by the catalogue plug-ins (rounding, pipe sizes, time windows)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any


def ceil_step(x: float, step: float) -> float:
    """Round up to a multiple of `step` (1e-9 tolerance for values already on the grid)."""
    return round(math.ceil(x / step - 1e-9) * step, 6)


def choose_dn(dn_list: Sequence[dict[str, Any]], d_req_m: float) -> tuple[int, float]:
    """Smallest (DN, internal diameter) with d_int >= d_req; the largest DN when none is enough."""
    rows = sorted(dn_list, key=lambda r: r["d_int_m"])
    for r in rows:
        if r["d_int_m"] >= d_req_m - 1e-12:
            return int(r["dn_mm"]), float(r["d_int_m"])
    return int(rows[-1]["dn_mm"]), float(rows[-1]["d_int_m"])


def window(hour: int, start: int, hours: int) -> bool:
    """Hour `hour` (0-23) lies in the daily window [start, start + hours) taken modulo 24."""
    return (hour - start) % 24 < hours
