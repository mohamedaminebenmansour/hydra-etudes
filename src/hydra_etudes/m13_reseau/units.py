"""Units of the input fields of a network project (spec_M13 §5, ref_09 `units_explicit`).

- The model holds SI only (model.NODE_PROPS, PIPE_UNITS, ZONE_UNITS); `field_table` lists every
  input field with its SI unit and its display unit (config/network_design.yaml `units.display`).
- `to_si` converts a flow typed in another unit (L/s, m3/h, m3/j) to m3/s; any other unit of a
  field is refused in French (a value is never stored with an implicit unit).
- `flow_mismatch`: deterministic rule of the units mismatch check. For a zone with a declared
  demand Q_z and nodes inside its polygon with demands q_i: r = Σq_i / Q_z. If r is within
  `topology.units_ratio_tol` (relative) of n_a / n_b for two flow units a != b of
  `units.flow_per_m3_s` (n = number of the unit in 1 m3/s), the node values were most likely
  typed in unit a into a field read as unit b (e.g. r = 3.6: m3/h typed as L/s). The pair whose
  ratio is closest in log scale wins; r = 1 within the tolerance is consistent.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, NamedTuple

from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import model as m


class FieldUnit(NamedTuple):
    owner: str  # "node:<kind>", "pipe", "zone"
    field: str
    si_unit: str
    display_unit: str
    display_factor: float  # display value = SI value * factor


class FlowMismatch(NamedTuple):
    ratio: float  # Σ node demands / declared demand
    typed_unit: str  # unit the values were typed in (a)
    read_unit: str  # unit they were read as (b)
    factor: float  # n_a / n_b


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


def field_table(cfg: Mapping[str, Any] | None = None) -> list[FieldUnit]:
    """Every input field of the model with its SI and display unit; a field whose unit has no
    display entry in the config raises (the screen would show a value without unit)."""
    display = _cfg(cfg)["units"]["display"]
    owners: list[tuple[str, Mapping[str, str]]] = [
        *((f"node:{kind}", props) for kind, props in m.NODE_PROPS.items()),
        ("pipe", m.PIPE_UNITS),
        ("zone", m.ZONE_UNITS),
    ]
    rows: list[FieldUnit] = []
    missing: list[str] = []
    for owner, fields in owners:
        for field, unit in fields.items():
            if not unit or unit not in display:
                missing.append(f"{owner}.{field} ({unit or 'sans unité'})")
                continue
            label, factor = display[unit]
            rows.append(FieldUnit(owner, field, unit, str(label), float(factor)))
    if missing:
        raise ValueError("Champs sans unité d'affichage : " + ", ".join(missing))
    return rows


def to_si(value: float, unit: str, field: str, cfg: Mapping[str, Any] | None = None) -> float:
    """Value of a model field typed in `unit` -> SI unit of the field.

    Flow fields (SI m3/s) accept every unit of `units.flow_per_m3_s`; other fields accept their
    SI unit or their display unit only."""
    c = _cfg(cfg)
    si = next((u for props in (*m.NODE_PROPS.values(), m.PIPE_UNITS, m.ZONE_UNITS)
               for f, u in props.items() if f == field), None)  # fmt: skip
    if si is None:
        raise ValueError(f"Champ {field!r} inconnu du modèle")
    flows = c["units"]["flow_per_m3_s"]
    if si == "m3/s" and unit in flows:
        return float(value) / float(flows[unit])
    label, factor = c["units"]["display"][si]
    if unit == si:
        return float(value)
    if unit == label:
        return float(value) / float(factor)
    accepted = ", ".join(flows) if si == "m3/s" else f"{si}, {label}"
    raise ValueError(f"Unité {unit!r} non acceptée pour {field} (unités acceptées : {accepted})")


def flow_mismatch(total_nodes_m3_s: float, declared_m3_s: float,
                  cfg: Mapping[str, Any] | None = None) -> FlowMismatch | None:  # fmt: skip
    """Rule of the module docstring; None = consistent or no unit factor explains the ratio."""
    c = _cfg(cfg)
    if declared_m3_s <= 0 or total_nodes_m3_s <= 0:
        return None
    tol = float(c["topology"]["units_ratio_tol"])
    r = total_nodes_m3_s / declared_m3_s
    if abs(r - 1.0) <= tol:
        return None
    flows = {k: float(v) for k, v in c["units"]["flow_per_m3_s"].items()}
    best: FlowMismatch | None = None
    for a, na in flows.items():
        for b, nb in flows.items():
            k = na / nb
            if a == b or abs(r - k) > tol * k:
                continue
            if best is None or abs(math.log(r / k)) < abs(math.log(best.ratio / best.factor)):
                best = FlowMismatch(r, a, b, k)
    return best
