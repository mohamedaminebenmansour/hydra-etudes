"""Tank equipment (reservoir plan R2). PROTOTYPE, not for construction.

- `lines`: one class per equipment line (inlet, outlet + flow meter + fire reserve, overflow,
  drain + sump, bypass) behind `Line` and a registry (`register_line`): each sizes its DN from
  the tank flows and lists its fittings.
- `chamber`: the valve chamber composes the lines (per cell where needed): size, concrete,
  access, bill of fittings. Steps M12.CHAMBER.*.
- `access`: ladders, cages, landings, guard rails, hatches, vents, lightning (ISO 14122,
  EN 62305), as bill-of-quantities lines. M12.ACCESS.*.
- `leak_test`: wetted areas, allowed loss (F74 class A), level drop, test procedure. M12.LEAK.*.
Config: valve_chamber.yaml (+ hydraulics.yaml catalogue and velocity limit, durability.yaml).
"""

from .access import AccessInput, AccessItem, AccessResult
from .access import run as access_items
from .chamber import BoqItem, ChamberResult, design
from .leak_test import LeakTestResult, wetted_area_circ, wetted_area_rect
from .leak_test import run as leak_test
from .lines import ChamberInput, LineDesign, line_roles, register_line, smallest_dn

__all__ = [
    "AccessInput",
    "AccessItem",
    "AccessResult",
    "access_items",
    "BoqItem",
    "ChamberInput",
    "ChamberResult",
    "LeakTestResult",
    "LineDesign",
    "design",
    "leak_test",
    "line_roles",
    "register_line",
    "smallest_dn",
    "wetted_area_circ",
    "wetted_area_rect",
]
