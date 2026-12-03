"""Links between calculation steps: which step produced each input value of a step.

The engine stores inputs as {symbol: value}, without the id of their origin. The origin is
found again from the value, kept at full precision in the trace (no rounding):
- a value with many digits (e.g. 8596.489321722407) identifies its step by itself, also when
  the unit changed between MPa and kPa;
- a short value (e.g. 6.0) also needs the same symbol, and 0 or 1 the same group of steps.
An input without a certain origin gets no link. Display only, no engineering.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from hydra_etudes.trace import CalcStep

DISTINCTIVE_DIGITS = 8  # a value with so many significant digits is not a coincidence
UNIT_FACTORS = (1.0, 1e3)  # input = factor * value of the source (MPa -> kPa)
PROJECT_PREFIX = "project:"
USES_LATER_STEPS = "M1b"  # before M2 in the trace, but run on the final geometry
COORDINATES = {"z"}  # any height: the same symbol is not the same quantity
LOAD_CASE = re.compile(r"(ELU|ELS|ACC)\d+|EMPTY|FULL")


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def _key(x: float) -> str:
    return format(float(x), ".12g")


def _distinctive(x: float) -> bool:
    return len(_key(x).partition("e")[0].replace(".", "").strip("-0")) >= DISTINCTIVE_DIGITS


def _symbol(step: CalcStep) -> str:
    """Left-hand side of the formula: 'V = pi * D^2 / 4 * Hw' -> 'V'."""
    return step.formula.partition(" = ")[0].strip()


def _cases(parts: set[str]) -> set[str]:
    return {p for p in parts if LOAD_CASE.fullmatch(p)}


def input_links(
    steps: Sequence[CalcStep],
    project: Mapping[str, Any],
    project_symbols: Iterable[Sequence[str]],
) -> dict[str, dict[str, str]]:
    """{step id: {symbol: id of the source step, or 'project:<field>'}}.

    `project_symbols` = [regex on the step id, symbol, ProjectInput field] (ui_fr.yaml).
    """
    rules = [(re.compile(p), symbol, field) for p, symbol, field in project_symbols]
    id_parts = [set(s.id.split(".")) for s in steps]
    by_value: dict[str, list[int]] = defaultdict(list)
    for i, s in enumerate(steps):
        # a check repeats a value computed elsewhere: it is never a source
        if s.check is None and _is_number(s.value):
            by_value[_key(s.value)].append(i)

    def source(i: int, symbol: str, x: float) -> str | None:
        step = steps[i]
        for pattern, name, field in rules:
            if name == symbol and project[field] == x and pattern.fullmatch(step.id):
                return PROJECT_PREFIX + field
        distinctive = _distinctive(x)
        parts = id_parts[i] | set(symbol.split("_"))  # 'N_ELU1_FULL' names its load case
        cases = _cases(parts)
        for factor in UNIT_FACTORS if distinctive else UNIT_FACTORS[:1]:
            best: tuple[tuple[bool, int, int], str] | None = None
            for j in by_value.get(_key(x / factor), ()):
                origin = steps[j]
                if j == i or (j > i and step.module != USES_LATER_STEPS):
                    continue
                if cases and not _cases(id_parts[j]) <= cases:
                    continue  # same number, but computed for another load case
                same_symbol = symbol in (_symbol(origin), origin.id.rpartition(".")[2])
                shared = len(parts & id_parts[j])
                if not distinctive and (not same_symbol or symbol in COORDINATES):
                    continue
                if abs(x) in (0, 1) and shared < 2:
                    continue
                rank = (same_symbol, shared, -j)  # then the first step with this value
                if best is None or rank > best[0]:
                    best = (rank, origin.id)
            if best:
                return best[1]
        return None

    out: dict[str, dict[str, str]] = {}
    for i, s in enumerate(steps):
        found = {k: source(i, k, v) for k, v in s.inputs.items() if _is_number(v)}
        out[s.id] = {k: v for k, v in found.items() if v is not None}
    return out
