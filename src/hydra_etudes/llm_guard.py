"""NUMBER GUARD of the reservoir assistant (spec_M12_llm_gratuit §3-§5). No AI here, pure functions.

Every number written in a generated text must be a value of the compact results JSON the text was
written from: same unit when a unit is written (units of the JSON values come from the end of
their key, config/ai.yaml `assistant.guard.key_units`), within the rounding of the written value
(its decimals) or `rel_tol`. Years, section numbers, counts: allowed only if they are in the JSON.
A JSON text copied word for word (a check id, a sensitivity label) is allowed with its numbers.
Any other number rejects the whole text: the caller replaces it by the rules template.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any, NamedTuple

from hydra_etudes.config import load_config

# 117 537 / 117 537,5 (French thousands) or 0,7 / 0.7 / 25
NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[   ]\d{3})+(?:,\d+)?(?![\d])|\d+(?:[.,]\d+)?)"
)
IDENT = re.compile(r"(?<![\w])[A-Za-zÀ-ÿ_][\w.]*?\d[\w.]*")  # word holding a digit (fc28, M5.COL)
UNIT_TOKENS = re.compile(r"(?<![\w])m[23](?![\w])")  # m3, m2: units, not numbers


class Leaf(NamedTuple):
    path: str
    value: float
    unit: str  # "" = no unit (count, ratio)


class Written(NamedTuple):
    text: str  # as written
    value: float
    decimals: int
    unit: str | None  # JSON unit of the written unit, None = none written
    factor: float
    unit_text: str = ""  # the unit as written


class GuardResult(NamedTuple):
    ok: bool
    checked: list[str]  # numbers met
    rejected: list[str]  # numbers absent from the JSON


def _cfg() -> dict[str, Any]:
    return load_config("ai")["assistant"]["guard"]


def unit_of_key(key: str, cfg: Mapping[str, Any] | None = None) -> str:
    cfg = _cfg() if cfg is None else cfg
    return next((unit for suffix, unit in cfg["key_units"] if key.endswith(suffix)), "")


def leaves(data: Any, cfg: Mapping[str, Any] | None = None) -> list[Leaf]:
    """Numbers of the JSON with the unit of their key (list items: the key of the list)."""
    cfg = _cfg() if cfg is None else cfg
    out: list[Leaf] = []

    def walk(node: Any, path: str, key: str) -> None:
        if isinstance(node, Mapping):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k), str(k))
        elif isinstance(node, list | tuple):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]", key)
        elif isinstance(node, int | float) and not isinstance(node, bool):
            if math.isfinite(node):
                out.append(Leaf(path, float(node), unit_of_key(key, cfg)))

    walk(data, "", "")
    return out


def strings(data: Any) -> list[str]:
    """Texts of the JSON holding a digit (check ids, labels), longest first."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for k, v in node.items():
                found.add(str(k))
                walk(v)
        elif isinstance(node, list | tuple):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            found.add(node)

    walk(data)
    return sorted((s for s in found if re.search(r"\d", s)), key=len, reverse=True)


def _mask(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def written_numbers(
    text: str, data: Any = None, cfg: Mapping[str, Any] | None = None
) -> list[Written]:
    """Numbers of a French text with the unit written after them. JSON texts copied as they are
    (when `data` is given) and the units m2 / m3 are not numbers."""
    cfg = _cfg() if cfg is None else cfg
    work = text
    for s in strings(data) if data is not None else []:
        for m in list(re.finditer(re.escape(s), work)):
            work = _mask(work, m.start(), m.end())
    for m in list(UNIT_TOKENS.finditer(work)):  # m3 -> m³: its digit is no number, still a unit
        work = work[: m.start()] + "m" + "²³"[m.group()[1] == "3"] + work[m.end() :]
    for m in list(IDENT.finditer(work)):  # fc28 -> 28 is checked like any number
        token = m.group()
        digits = re.sub(r"[^\d.,]", " ", token)
        work = work[: m.start()] + digits + work[m.end() :]
    units = [(re.compile(rf"\s*(?:{rx})(?![\w/])", re.I), unit, float(f))
             for rx, unit, f in cfg["text_units"]]  # fmt: skip
    out: list[Written] = []
    for m in NUMBER.finditer(work):
        raw = m.group(1)
        plain = re.sub(r"[   ]", "", raw).replace(",", ".")
        if plain.count(".") > 1:
            continue
        decimals = len(plain.split(".")[1]) if "." in plain else 0
        unit, factor, written = None, 1.0, ""
        for rx, u, f in units:
            um = rx.match(work, m.end())
            if um:
                unit, factor, written = u, f, um.group().strip()
                break
        out.append(Written(raw, float(plain), decimals, unit, factor, written))
    return out


def _matches(w: Written, values: list[Leaf], rel_tol: float) -> bool:
    x = abs(w.value)
    for leaf in values:
        # a number written with a unit is a value of that unit only (« 256 m » is not the count
        # of 256 variants); a number without unit may be any value
        if w.unit is not None and leaf.unit != w.unit:
            continue
        f = w.factor if w.unit is not None else 1.0
        v = abs(leaf.value)
        tol = max(rel_tol * v, 0.5 * 10 ** (-w.decimals) * f)
        if abs(x * f - v) <= tol * (1 + 1e-9):
            return True
    return False


def check(text: str, data: Any, cfg: Mapping[str, Any] | None = None) -> GuardResult:
    """Every number of `text` is a value of `data` (see the module docstring)."""
    cfg = _cfg() if cfg is None else cfg
    values = leaves(data, cfg)
    nums = written_numbers(text, data, cfg)
    rejected = [f"{w.text} {w.unit_text}".strip() for w in nums
                if not _matches(w, values, float(cfg["rel_tol"]))]  # fmt: skip
    return GuardResult(not rejected, [w.text for w in nums], rejected)
