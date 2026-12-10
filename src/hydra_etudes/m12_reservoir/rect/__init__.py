"""Rectangular tanks and their equipment (reservoir plan R1+). PROTOTYPE, not for construction.

- `plates`: plate solvers behind one interface (Strategy + registry): `pynite` FEM, `table`
  coefficients (PCA / Bares, optional cross-check).
- `tank`: rectangular ground / semi-buried tank, 1 or 2 cells: earth at rest K0 = 1 - sin(phi),
  surcharge, groundwater, plate walls and partition, BAEL steel per face and direction, direct
  tension from the side reactions, settlement check. Steps M12.RECT.*, config rect_tank.yaml.
"""

from .plates import PlateProblem, PlateResult, get_solver, register, solver_names
from .site import SiteInput, SiteResult, uphill_input
from .site import run as site_run
from .tank import RectTankInput, RectTankResult, design, earth_profile, k0_jaky, settlement

__all__ = [
    "PlateProblem",
    "PlateResult",
    "RectTankInput",
    "RectTankResult",
    "SiteInput",
    "SiteResult",
    "design",
    "earth_profile",
    "get_solver",
    "k0_jaky",
    "register",
    "settlement",
    "site_run",
    "solver_names",
    "uphill_input",
]
