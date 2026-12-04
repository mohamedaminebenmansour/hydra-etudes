"""Input and output data models (SI units throughout)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

SupportType = Literal["shaft", "columns"]
SoilClass = Literal["A", "B", "C", "D", "E"]  # EN 1998-1 ground types


PRINTABLE_NAME = r"^[^\x00-\x1f\x7f]*[^\s\x00-\x1f\x7f][^\x00-\x1f\x7f]*$"


class ProjectInput(BaseModel):
    """User inputs for one study. Levels are elevations in m (same datum)."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    # no control character: Word and Excel files cannot hold them
    project_name: str = Field(min_length=1, pattern=PRINTABLE_NAME)
    population: int = Field(gt=0, description="Inhabitants served [-].")
    dotation_l_per_day: float = Field(gt=0, description="Water allocation [L/inhabitant/day].")
    tank_volume_m3: float = Field(gt=0, description="Useful tank volume [m3].")
    tower_height_m: float = Field(gt=0, description="Height from ground to tank floor [m].")
    ground_level_m: float = Field(description="Ground elevation at tower [m].")
    critical_user_level_m: float = Field(description="Elevation of the critical user [m].")
    support_type: SupportType
    soil_q_adm_kpa: float = Field(gt=0, description="Allowable soil bearing pressure [kPa].")
    wind_q_kpa: float = Field(gt=0, description="Peak velocity pressure [kPa].")
    seismic_ag_g: float = Field(ge=0, description="Design ground acceleration [fraction of g].")
    soil_class: SoilClass

    @field_validator("population", "tank_volume_m3", "tower_height_m")
    @classmethod
    def _within_engine_limits(cls, v: float, info: ValidationInfo) -> float:
        """Beyond these values the calculation never ends or gives infinite results."""
        low, high = load_config("checks")["input_limits"][info.field_name]
        if not low <= v <= high:
            raise PydanticCustomError(
                "input_limit", "must be between {low} and {high}", {"low": low, "high": high}
            )
        return v

    @model_validator(mode="after")
    def _critical_user_below_tank(self) -> ProjectInput:
        if self.critical_user_level_m >= self.ground_level_m + self.tower_height_m:
            raise ValueError("critical_user_level_m must be below the tank floor elevation")
        return self

    @property
    def tank_floor_level_m(self) -> float:
        return self.ground_level_m + self.tower_height_m


class ChecksSummary(BaseModel):
    total: int
    passed: int
    failed: int
    failed_ids: list[str]

    @property
    def all_ok(self) -> bool:
        return self.failed == 0


class StudyResult(BaseModel):
    """Complete study: inputs, full trace, per-module results, checks summary."""

    model_config = ConfigDict(extra="forbid")

    inputs: ProjectInput
    trace: Trace = Field(default_factory=Trace)
    results: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Key results per module, SI units."
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def checks(self) -> ChecksSummary:
        checks = self.trace.checks()
        failed = [s.id for s in checks if not s.ok]
        return ChecksSummary(
            total=len(checks),
            passed=len(checks) - len(failed),
            failed=len(failed),
            failed_ids=failed,
        )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
