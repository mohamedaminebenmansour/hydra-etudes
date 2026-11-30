"""Calculation trace: every engine calculation is recorded as a CalcStep.

Step ids are namespaced as "<module>.<name>" (e.g. "hydraulics.daily_volume");
the module is the part before the first dot and is used for filtering.

Calculation functions stay pure: they build and return CalcStep objects
(see `make_step`); the caller appends them to a Trace.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

Scalar = float | int | str | bool


class CalcStep(BaseModel):
    """One traceable calculation step (immutable)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Namespaced id '<module>.<name>'.")
    title: str
    formula: str = Field(description="Formula as written in the report, e.g. 'V = P * d'.")
    inputs: dict[str, Scalar] = Field(default_factory=dict)
    value: Scalar
    unit: str = Field(description="SI unit of `value` ('-' if dimensionless).")
    reference: str = Field(description="Source: standard clause or config key.")
    check: bool | None = Field(
        default=None, description="True = verified, False = failed, None = not a check."
    )

    @field_validator("id")
    @classmethod
    def _namespaced_id(cls, v: str) -> str:
        module, sep, name = v.partition(".")
        if not sep or not module or not name:
            raise ValueError(f"CalcStep id must be '<module>.<name>', got {v!r}")
        return v

    @property
    def module(self) -> str:
        return self.id.split(".", 1)[0]


def make_step(
    id: str,
    title: str,
    formula: str,
    inputs: dict[str, Scalar],
    value: Scalar,
    unit: str,
    reference: str,
    check: bool | None = None,
) -> CalcStep:
    """Convenience constructor for use inside pure calculation functions."""
    return CalcStep(
        id=id,
        title=title,
        formula=formula,
        inputs=inputs,
        value=value,
        unit=unit,
        reference=reference,
        check=check,
    )


class Trace(BaseModel):
    """Ordered recorder of CalcSteps with unique ids."""

    model_config = ConfigDict(extra="forbid")

    steps: list[CalcStep] = Field(default_factory=list)
    _index: dict[str, CalcStep] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _build_index(self) -> Trace:
        self._index = {}
        for s in self.steps:
            if s.id in self._index:
                raise ValueError(f"Duplicate CalcStep id: {s.id!r}")
            self._index[s.id] = s
        return self

    def add(self, *steps: CalcStep) -> CalcStep:
        """Append one or more steps; returns the last one added."""
        if not steps:
            raise ValueError("add() needs at least one CalcStep")
        for s in steps:
            if s.id in self._index:
                raise ValueError(f"Duplicate CalcStep id: {s.id!r}")
            self.steps.append(s)
            self._index[s.id] = s
        return steps[-1]

    def get(self, step_id: str) -> CalcStep:
        try:
            return self._index[step_id]
        except KeyError:
            raise KeyError(f"No CalcStep with id {step_id!r}") from None

    def __contains__(self, step_id: object) -> bool:
        return step_id in self._index

    def __len__(self) -> int:
        return len(self.steps)

    def by_module(self, module: str) -> list[CalcStep]:
        return [s for s in self.steps if s.module == module]

    def modules(self) -> list[str]:
        """Module names in first-appearance order."""
        return list(dict.fromkeys(s.module for s in self.steps))

    def checks(self) -> list[CalcStep]:
        """Steps that are checks (check is not None)."""
        return [s for s in self.steps if s.check is not None]

    def failed_checks(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is False]

    def to_dict(self) -> dict[str, Any]:
        return {"steps": [s.model_dump() for s in self.steps]}
