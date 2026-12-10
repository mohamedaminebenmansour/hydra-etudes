"""Shared project criteria (review C5): one set of velocities, pressures and minor losses.

Values: config/project_criteria.yaml. Module files point to it with `!ref` (config.py), so a
value is typed once; this module gives typed access by pipe role and the hydraulics block of
M10 for a role. Pure functions, no value in the code.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from hydra_etudes.config import load_config

Role = Literal["distribution", "adduction", "refoulement", "tank_pipework"]
NETWORK_ROLES: tuple[str, ...] = ("distribution", "adduction", "refoulement")
DEFAULT_ROLE = "distribution"


class VelocityRange(BaseModel):
    model_config = ConfigDict(frozen=True)

    min_m_s: float
    max_m_s: float

    @model_validator(mode="after")
    def _ordered(self) -> VelocityRange:
        if not 0.0 <= self.min_m_s < self.max_m_s:
            raise ValueError(f"Vitesses incohérentes : min {self.min_m_s} >= max {self.max_m_s}")
        return self


class Pressures(BaseModel):
    model_config = ConfigDict(frozen=True)

    service_min_m: float
    open_min_m: float
    air_min_m: float
    static_max_m: float


class Water(BaseModel):
    model_config = ConfigDict(frozen=True)

    temperature_c: float  # PE pressure class derated above 20 °C (review C3)


class ProjectCriteria(BaseModel):
    """The shared criteria (frozen). Build with `load_criteria`."""

    model_config = ConfigDict(frozen=True)

    velocity: dict[str, VelocityRange]
    pressure: Pressures
    water: Water
    minor_losses: dict[str, float]  # <role>_pct

    def velocity_for(self, role: str) -> VelocityRange:
        if role not in self.velocity:
            raise KeyError(f"Rôle de conduite inconnu {role!r} ({', '.join(self.velocity)})")
        return self.velocity[role]

    def minor_loss_pct(self, role: str) -> float:
        key = f"{role}_pct"
        if key not in self.minor_losses:
            raise KeyError(f"Pertes singulières non définies pour le rôle {role!r}")
        return self.minor_losses[key]


def load_criteria(overrides: Mapping[str, Any] | None = None) -> ProjectCriteria:
    """config/project_criteria.yaml, then a project's overrides (same nesting) on top."""
    raw = load_config("project_criteria")
    raw.pop("meta", None)
    for block, values in (overrides or {}).items():
        if block not in raw or not isinstance(values, Mapping):
            raise KeyError(f"Critère de projet inconnu : {block!r}")
        for k, v in values.items():
            raw[block][k] = (raw[block][k] | dict(v)) if isinstance(v, Mapping) else v
    return ProjectCriteria.model_validate(raw)


def role_of_kind(kind: str) -> str:
    """M10 profile kind (refoulement | distribution | adduction | "") -> pipe role."""
    return kind if kind in NETWORK_ROLES else DEFAULT_ROLE


def network_hydraulics(kind: str = "", base: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """network_criteria.yaml `hydraulics` with the velocities and minor losses of the role of
    `kind` (the file itself holds the distribution values)."""
    cfg = dict(base if base is not None else load_config("network_criteria")["hydraulics"])
    crit = load_criteria()
    role = role_of_kind(kind)
    v = crit.velocity_for(role)
    cfg |= {"velocity_min_m_s": v.min_m_s, "velocity_max_m_s": v.max_m_s,
            "singular_pct": crit.minor_loss_pct(role)}  # fmt: skip
    return cfg


def describe(crit: ProjectCriteria | None = None) -> list[tuple[str, str, float, str]]:
    """Rows (group, item, value, unit) for a note or the Studio."""
    crit = crit or load_criteria()
    rows: list[tuple[str, str, float, str]] = []
    for role, v in crit.velocity.items():
        rows += [("Vitesse", f"{role} min", v.min_m_s, "m/s"),
                 ("Vitesse", f"{role} max", v.max_m_s, "m/s")]  # fmt: skip
    rows += [("Pression", k, val, "m") for k, val in crit.pressure.model_dump().items()]
    rows += [("Pertes singulières", k, val, "%") for k, val in crit.minor_losses.items()]
    rows.append(("Eau", "température", crit.water.temperature_c, "°C"))
    return rows
