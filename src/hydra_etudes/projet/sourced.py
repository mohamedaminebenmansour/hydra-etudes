"""Sourced value: a value with its unit, its origin and where it comes from.

Origins and their French words: config/projects.yaml `origins` (user, owner, plan, imported,
default, demo, ai). An origin with `needs_acceptance` (the AI) is not used by a run until the
engineer accepts it: the AI fills the forms, never the results.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from hydra_etudes.config import load_config

Scalar = float | int | str | bool | None
SOURCED_KEYS = frozenset({"value", "unit", "origin", "source", "accepted"})


def origins() -> dict[str, dict[str, Any]]:
    return load_config("projects")["origins"]


class Sourced(BaseModel):
    """One input value of a project."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Scalar | list[Scalar]
    unit: str = ""
    origin: str = "user"
    source: str = ""
    accepted: bool | None = (
        None  # None -> set from the origin (False only when it needs acceptance)
    )

    @field_validator("origin")
    @classmethod
    def _known_origin(cls, v: str) -> str:
        known = origins()
        if v not in known:
            raise ValueError(f"origine {v!r} inconnue ({', '.join(known)})")
        return v

    @model_validator(mode="after")
    def _acceptance(self) -> Sourced:
        if self.accepted is None:
            need = bool(origins()[self.origin]["needs_acceptance"])
            object.__setattr__(self, "accepted", not need)
        return self

    @property
    def label(self) -> str:
        """French wording of the origin, e.g. « valeur saisie »."""
        return str(origins()[self.origin]["label"])

    @property
    def to_confirm(self) -> bool:
        return bool(origins()[self.origin]["to_confirm"])

    @property
    def usable(self) -> bool:
        """A run may use the value (an AI proposal must be accepted first)."""
        return bool(self.accepted)

    def accept(self) -> Sourced:
        return self.model_copy(update={"accepted": True})

    def to_yaml(self) -> dict[str, Any] | Scalar:
        """Plain value when typed by the user with no unit or source, else the mapping."""
        if self.origin == "user" and not self.unit and not self.source:
            return self.value  # type: ignore[return-value]
        out: dict[str, Any] = {"value": self.value}
        if self.unit:
            out["unit"] = self.unit
        out["origin"] = self.origin
        if self.source:
            out["source"] = self.source
        if self.accepted != (not origins()[self.origin]["needs_acceptance"]):
            out["accepted"] = self.accepted
        return out


def as_sourced(raw: Any, *, origin: str = "user", source: str = "") -> Sourced:
    """A YAML item -> Sourced. `{value, origin, ...}` is read as is; a plain value gets `origin`."""
    if isinstance(raw, Sourced):
        return raw
    if isinstance(raw, Mapping) and "value" in raw and set(raw) <= SOURCED_KEYS:
        return Sourced(**dict(raw))
    if isinstance(raw, Mapping):
        raise ValueError(f"valeur attendue (ou {{value, origin, source}}), reçu {dict(raw)!r}")
    return Sourced(value=raw, origin=origin, source=source)
