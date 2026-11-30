"""Calculation trace: every engine calculation is recorded as a CalcStep.

Step ids are namespaced as "<module>.<name>" (spec_00 §3: e.g. "M3.HOOP.B1",
"M5.MAT.ft28"); the module is the part before the first dot, used for filtering.
`section` is the section number in the generated note (e.g. "5.3.2").
A module returns `(results_model, list[CalcStep])`.

Calculation functions stay pure: they build and return CalcStep objects with
`step(...)` / `check(...)`; the caller appends them to a Trace.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

Scalar = float | int | str | bool
SIG_FIGS = 3
CM2_DECIMALS = 2  # spec_00 §3: steel areas in cm² are displayed with 2 decimals


class Check(BaseModel):
    """Result of a verification: `lhs <sense> rhs`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    criterion: str = Field(default="", description="e.g. 'sigma_s <= sigma_s_adm'.")
    lhs: float | None = None
    rhs: float | None = None
    unit: str = ""
    ok: bool
    margin_pct: float | None = Field(
        default=None, description="Reserve relative to rhs in %, negative if failed."
    )


class CalcStep(BaseModel):
    """One traceable calculation step (immutable)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Namespaced id '<module>.<name>'.")
    section: str = Field(default="", description="Report section / spec clause, e.g. 'M5 §1'.")
    title: str
    formula: str = Field(description="Symbolic formula, e.g. 'T = gamma_w * h * R'.")
    substituted: str = Field(default="", description="Formula with numbers substituted.")
    inputs: dict[str, Scalar] = Field(default_factory=dict, description="Symbol values used.")
    value: Scalar
    unit: str = Field(description="SI unit of `value` ('-' if dimensionless).")
    reference: str = Field(description="Source: standard clause or config key.")
    check: Check | None = None
    note: str = ""

    @field_validator("id")
    @classmethod
    def _namespaced_id(cls, v: str) -> str:
        module, sep, name = v.partition(".")
        if not sep or not module or not name:
            raise ValueError(f"CalcStep id must be '<module>.<name>', got {v!r}")
        return v

    @field_validator("check", mode="before")
    @classmethod
    def _bool_check_compat(cls, v: Any) -> Any:
        # v1 compatibility: check=True/False
        if isinstance(v, bool):
            return {"ok": v}
        return v

    @property
    def module(self) -> str:
        return self.id.split(".", 1)[0]

    @property
    def ok(self) -> bool | None:
        return None if self.check is None else self.check.ok

    @property
    def display(self) -> str:
        """Value rounded for display with its unit, e.g. '107 kN/ml', '7.70 cm²'."""
        return f"{fmt_value(self.value, self.unit)} {self.unit}".rstrip()


# --------------------------------------------------------------------------- #
# Formatting and substitution
# --------------------------------------------------------------------------- #


def fmt_sig(x: Any, sig: int = SIG_FIGS) -> str:
    """Format a float with `sig` significant figures, never in exponent form.

    Integers are exact data and are shown as-is (spec_00 §3: 'T = 10 × 3.55 × 3.00').
    fmt_sig(3.0) -> '3.00', fmt_sig(10) -> '10', fmt_sig(32164.2) -> '32200'.
    Non-numeric values are returned with str().
    """
    if isinstance(x, bool) or not isinstance(x, int | float):
        return str(x)
    if isinstance(x, int):
        return str(x)
    x = float(x)
    if x == 0 or not math.isfinite(x):
        return "0" if x == 0 else str(x)
    d = Decimal(repr(x))  # shortest repr: 106.5 stays 106.5, rounds half-up to 107
    r = d
    for _ in range(2):  # second pass if rounding bumps the magnitude (9.996 -> 10.0)
        exp = r.adjusted() - sig + 1
        r = d.quantize(Decimal(1).scaleb(exp), rounding=ROUND_HALF_UP)
    return format(r, "f")


def is_cm2(unit: str) -> bool:
    """True for display units in cm² ('cm2', 'cm²', 'cm2/m', 'cm²/ml', ...)."""
    u = unit.strip().replace("²", "2")
    return u == "cm2" or u.startswith("cm2/")


def fmt_value(x: Any, unit: str = "", sig: int = SIG_FIGS) -> str:
    """Display rounding (spec_00 §3): 2 decimals for cm², else `sig` significant figures.

    fmt_value(7.7, 'cm2') -> '7.70', fmt_value(106.5, 'kN/ml') -> '107'.
    """
    if is_cm2(unit) and isinstance(x, int | float) and not isinstance(x, bool):
        q = Decimal(1).scaleb(-CM2_DECIMALS)
        return format(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP), "f")
    return fmt_sig(x, sig)


def substitute(formula: str, values: Mapping[str, Any], sig: int = SIG_FIGS) -> str:
    """Replace each whole-word symbol of `formula` that is in `values` by its value.

    Single pass, so substituted numbers are never re-substituted. Negative
    numbers are wrapped in parentheses.
    """
    if not values:
        return formula
    names = sorted(values, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, names)) + r")(?!\w)")

    def repl(m: re.Match[str]) -> str:
        v = values[m.group(1)]
        s = fmt_sig(v, sig)
        return f"({s})" if s.startswith("-") else s

    return pretty_ops(pattern.sub(repl, formula))


_OPS = (("<=", "≤"), (">=", "≥"), ("*", "×"))


def pretty_ops(text: str) -> str:
    """Display operators in substituted strings: '*' -> '×', '<=' -> '≤', '>=' -> '≥'."""
    for a, b in _OPS:
        text = text.replace(a, b)
    return text


# --------------------------------------------------------------------------- #
# Step builders
# --------------------------------------------------------------------------- #


def step(
    id: str,
    title: str,
    formula: str,
    vars: Mapping[str, Scalar],
    func: Callable[..., Scalar],
    unit: str,
    reference: str,
    *,
    section: str = "",
    note: str = "",
) -> CalcStep:
    """Compute value = func(**vars) and build the CalcStep with its substituted formula."""
    value = func(**vars)
    return CalcStep(
        id=id,
        section=section,
        title=title,
        formula=formula,
        substituted=substitute(formula, vars),
        inputs=dict(vars),
        value=value,
        unit=unit,
        reference=reference,
        note=note,
    )


Sense = Literal["<=", ">=", "<", ">"]


def check(
    id: str,
    title: str,
    criterion: str,
    lhs: float,
    rhs: float,
    unit: str,
    reference: str,
    *,
    sense: Sense = "<=",
    lhs_symbol: str = "",
    rhs_symbol: str = "",
    section: str = "",
    note: str = "",
) -> CalcStep:
    """Build a verification step `lhs <sense> rhs`.

    `criterion` is the symbolic text (e.g. 'sigma_s <= sigma_s_adm'). If the
    symbols are given they are substituted in it; otherwise the substituted
    string is built as '<lhs> <sense> <rhs>'.
    margin_pct = (rhs - lhs)/|rhs|*100 for <=, <  and (lhs - rhs)/|rhs|*100 for >=, >.
    """
    ok = {"<=": lhs <= rhs, ">=": lhs >= rhs, "<": lhs < rhs, ">": lhs > rhs}[sense]
    margin = None
    if rhs != 0:
        diff = (rhs - lhs) if sense in ("<=", "<") else (lhs - rhs)
        margin = diff / abs(rhs) * 100.0
    if lhs_symbol and rhs_symbol:
        substituted = substitute(criterion, {lhs_symbol: lhs, rhs_symbol: rhs})
    else:
        substituted = pretty_ops(f"{fmt_value(lhs, unit)} {sense} {fmt_value(rhs, unit)}")
    inputs: dict[str, Scalar] = (
        {lhs_symbol: lhs, rhs_symbol: rhs} if lhs_symbol and rhs_symbol else {}
    )
    return CalcStep(
        id=id,
        section=section,
        title=title,
        formula=criterion,
        substituted=substituted,
        inputs=inputs,
        value=lhs,
        unit=unit,
        reference=reference,
        check=Check(criterion=criterion, lhs=lhs, rhs=rhs, unit=unit, ok=ok, margin_pct=margin),
        note=note,
    )


def make_step(
    id: str,
    title: str,
    formula: str,
    inputs: dict[str, Scalar],
    value: Scalar,
    unit: str,
    reference: str,
    check: bool | Check | None = None,
    *,
    section: str = "",
    note: str = "",
) -> CalcStep:
    """v1 constructor (value computed by the caller). Prefer `step` / `check`."""
    return CalcStep(
        id=id,
        section=section,
        title=title,
        formula=formula,
        substituted=substitute(formula, inputs),
        inputs=inputs,
        value=value,
        unit=unit,
        reference=reference,
        check=check,
        note=note,
    )


# --------------------------------------------------------------------------- #
# Recorder
# --------------------------------------------------------------------------- #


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
        """Steps that carry a Check."""
        return [s for s in self.steps if s.check is not None]

    def failed_checks(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None and not s.check.ok]

    def to_dict(self) -> dict[str, Any]:
        return {"steps": [s.model_dump() for s in self.steps]}


class Recorder:
    """Collects the steps of one module run; calls return the step value.

    rec = Recorder("M2", default_reference="spec_M2")
    D = rec("GEO.D", "5.1", "Diameter", "D = ...", {...}, func, "m")
    """

    def __init__(self, prefix: str, default_reference: str = "") -> None:
        self.prefix = prefix
        self.default_reference = default_reference
        self.steps: list[CalcStep] = []

    def __call__(
        self,
        id: str,
        section: str,
        title: str,
        formula: str,
        vars: Mapping[str, Scalar],
        func: Callable[..., Scalar],
        unit: str,
        reference: str = "",
        note: str = "",
    ) -> Any:
        s = step(
            f"{self.prefix}.{id}",
            title,
            formula,
            vars,
            func,
            unit,
            reference or self.default_reference,
            section=section,
            note=note,
        )
        self.steps.append(s)
        return s.value

    def check(
        self,
        id: str,
        section: str,
        title: str,
        criterion: str,
        lhs: float,
        rhs: float,
        unit: str,
        lhs_symbol: str,
        rhs_symbol: str,
        sense: Sense = "<=",
        reference: str = "",
        note: str = "",
    ) -> bool:
        s = check(
            f"{self.prefix}.{id}",
            title,
            criterion,
            lhs,
            rhs,
            unit,
            reference or self.default_reference,
            sense=sense,
            lhs_symbol=lhs_symbol,
            rhs_symbol=rhs_symbol,
            section=section,
            note=note,
        )
        self.steps.append(s)
        return bool(s.ok)

    def info(self, id: str, section: str, title: str, text: str, reference: str = "") -> None:
        """A step without calculation (e.g. 'no seismic action'). value = text."""
        self.steps.append(
            CalcStep(
                id=f"{self.prefix}.{id}",
                section=section,
                title=title,
                formula=text,
                substituted=text,
                value=text,
                unit="-",
                reference=reference or self.default_reference,
            )
        )
