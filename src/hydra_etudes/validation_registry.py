"""Registry: reference "module" string -> adapter(inputs) -> dict of computed values.

An adapter takes the `inputs` mapping of a reference block and returns a dict
whose keys match the block's `expected` keys. A module mapped to `None` (or
absent) is reported as NOT IMPLEMENTED (grey). An adapter may also raise
NotImplementedError, with the same effect. A key the adapter does not return is
also NOT IMPLEMENTED for that key.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from typing import Any

from hydra_etudes import m1_hydraulics
from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config

Adapter = Callable[[Mapping[str, Any]], dict[str, Any]]


def _reject_unknown(inputs: Mapping[str, Any], known: set[str], module: str) -> None:
    unknown = set(inputs) - known
    if unknown:
        raise ValueError(f"{module}: unknown input keys {sorted(unknown)}")


# --------------------------------------------------------------------------- #
# M5 materials (ref_01, ref_02 'materials')
# --------------------------------------------------------------------------- #

# reference input key -> path in config/materials.yaml
_MATERIAL_KEYS: dict[str, tuple[str, ...]] = {
    "fc28_mpa": ("bael91", "concrete", "fc28_mpa"),
    "fe_mpa": ("bael91", "steel", "fe_mpa"),
    "eta": ("eta",),
    "gamma_b": ("gamma_b", "durable"),
    "gamma_b_acc": ("gamma_b", "accidental"),
    "gamma_s": ("gamma_s", "durable"),
    "gamma_s_acc": ("gamma_s", "accidental"),
}


def m5_materials(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """BAEL 91 materials; inputs not given fall back to config/materials.yaml."""
    _reject_unknown(inputs, set(_MATERIAL_KEYS), "m5_rc_design.materials")
    mat = copy.deepcopy(load_config("materials"))
    for key, value in inputs.items():
        *parents, leaf = _MATERIAL_KEYS[key]
        node = mat
        for p in parents:
            node = node[p]
        node[leaf] = float(value)
    result, _ = bael91.materials(mat=mat)
    return result.model_dump()


# --------------------------------------------------------------------------- #
# M1 hydraulics (ref_02 'hydraulics')
# --------------------------------------------------------------------------- #

_HYDRAULICS_KEYS = {
    "P0", "growth_rate", "horizon_years", "dotation_l_per_day", "extra_needs_m3_day",
    "Kmax_j", "Kmin_j", "alpha", "beta", "fire_reserve_m3", "losses", "pumping_hours",
}  # fmt: skip


def m1_hydraulics_adapter(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Needs and storage. Kmax_h = alpha·beta (the reference gives alpha and beta).

    storage_total = V_total of the hourly balance (shown next to the thesis value);
    V_tower_adopted_m3 is a design choice of the thesis, not computed (grey).
    """
    _reject_unknown(inputs, _HYDRAULICS_KEYS, "m1_hydraulics")
    res, _ = m1_hydraulics.run(m1_hydraulics.HydraulicsInput(**inputs))
    return {
        "Pn": res.Pn,
        "Qdom_m3_day": res.Qdom_m3_day,
        "Qmoy_j": res.Qmoy_j,
        "Qmax_j": res.Qmax_j,
        "Qmin_j": res.Qmin_j,
        "Kmax_h": res.Kmax_h_alpha_beta,
        "storage_total": res.V_total_m3,
    }


# --------------------------------------------------------------------------- #
# M1b EPANET validation (ref_04)
# --------------------------------------------------------------------------- #


def m1b_epanet_validation(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """EpanetSimulator vs WNTRSimulator on a library network (wntr imported lazily)."""
    _reject_unknown(inputs, {"model", "duration_h", "hydraulic_timestep_s"}, "m1b_epanet")
    from hydra_etudes import m1b_epanet

    v = m1b_epanet.validate_network(
        str(inputs.get("model", "Net1")),
        float(inputs.get("duration_h", 24)),
        int(inputs.get("hydraulic_timestep_s", 3600)),
    )
    if v.error:
        raise RuntimeError(v.error)
    return v.model_dump(exclude={"model", "duration_h", "error"})


# --------------------------------------------------------------------------- #
# Registry. Every module string used in tests/reference is listed; None = to do.
# --------------------------------------------------------------------------- #

REGISTRY: dict[str, Adapter | None] = {
    "m5_rc_design.materials": m5_materials,
    "m1_hydraulics": m1_hydraulics_adapter,
    "m1b_epanet.validation": m1b_epanet_validation,
    "m2_geometry": None,  # Prompt 4 (ref_03 geometry)
    "m3_loads.hoop_tension": None,  # Prompt 4 (ref_02, ref_03)
    "m3_loads.wind": None,  # Prompt 4 (ref_02 wind_nv65, ref_03 wind_factor)
    "m3_loads.seismic_housner": None,  # Prompt 4 (ref_03 housner)
    "m5_rc_design.ring_tension_steel": None,  # Prompt 6 (ref_02 top_ring_beam)
    "m5_rc_design.hoop_steel": None,  # Prompt 6 (ref_03)
    "m5_rc_design.circular_plate": None,  # Prompt 6 (ref_03)
}


def get_adapter(module: str) -> Adapter | None:
    return REGISTRY.get(module)
