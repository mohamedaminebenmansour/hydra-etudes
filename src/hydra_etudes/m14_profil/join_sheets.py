"""Sheets of one profile: grouping by PL number, join, repeated point checked and dropped (spec_M14 §1).

Example: P45 ends sheet 1/2 and starts sheet 2/2. The two copies must be identical (pk, TN, projet
within `sheets.joint_tol_m`); the second one is dropped. A difference stops the join with a
`JoinError` naming both sheets: nothing is merged silently.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m14_profil.model import ReadPoint, ReadSheet
from hydra_etudes.trace import CalcStep, check

REFERENCE = "spec_M14 §1 (feuilles multiples)"
COMPARED = ("pk", "tn", "projet")


class JoinError(ValueError):
    """The point repeated at a joint differs between two sheets, or the sheets cannot be joined."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Joined:
    points: list[ReadPoint]
    sheets: list[ReadSheet]
    joints: int = 0  # joints with a repeated point, checked identical
    dropped: list[str] = field(default_factory=list)  # names of the dropped repeated points
    flags: list[str] = field(default_factory=list)
    steps: list[CalcStep] = field(default_factory=list)


def group_by_pl(sheets: Iterable[ReadSheet]) -> dict[int | None, list[ReadSheet]]:
    """Sheets of the same PL, in the order of « Feuille n° a/b » (given order when no number)."""
    groups: dict[int | None, list[ReadSheet]] = {}
    for s in sheets:
        groups.setdefault(s.title.pl, []).append(s)
    for g in groups.values():
        g.sort(key=lambda s: s.title.sheet_index if s.title.sheet_index is not None else 0)
    return groups


def joint_tol(cfg: Mapping[str, Any] | None = None) -> float:
    return float((cfg or load_config("profile_import")["sheets"])["joint_tol_m"])


def _same_point(a: ReadPoint, b: ReadPoint, tol: float) -> tuple[float, list[str]]:
    """Largest difference (m) between the repeated point of two sheets, and the fields that differ."""
    worst, bad = 0.0, []
    for f in COMPARED:
        va, vb = getattr(a, f).value, getattr(b, f).value
        if va is None or vb is None:
            continue
        d = abs(va - vb)
        worst = max(worst, d)
        if d > tol + 1e-9:
            bad.append(f"{f} {va:g} / {vb:g}")
    return worst, bad


def join_sheets(sheets: Sequence[ReadSheet], cfg: Mapping[str, Any] | None = None) -> Joined:
    """Join the sheets of ONE profile (already in order). Raises JoinError on a mismatch."""
    tol = joint_tol(cfg)
    out = Joined([], list(sheets))
    for k, sheet in enumerate(sheets):
        pts = list(sheet.points)
        if k > 0 and pts and out.points:
            prev, prev_sheet = out.points[-1], sheets[k - 1]
            first = pts[0]
            same = (prev.number.value is not None and prev.number.value == first.number.value)
            if same:
                worst, bad = _same_point(prev, first, tol)
                name = prev.name
                out.steps.append(check(
                    f"M14.JOIN.{k}", f"Point {name} répété au joint {prev_sheet.label} / {sheet.label}",
                    "max |Δ| ≤ tol", worst, tol, "m", REFERENCE,
                    lhs_symbol="max |Δ|", rhs_symbol="tol"))  # fmt: skip
                if bad:
                    raise JoinError(
                        f"Le point {name} est répété entre {prev_sheet.label} et {sheet.label} "
                        f"mais diffère de plus de {tol} m : {'; '.join(bad)}. "
                        "Corrigez la lecture avant de joindre les feuilles."
                    )
                out.joints += 1
                out.dropped.append(name)
                pts = pts[1:]
            elif (
                prev.number.value is not None
                and first.number.value is not None
                and first.number.value != prev.number.value + 1
            ):
                out.flags.append(
                    f"rupture de numérotation entre {prev_sheet.label} ({prev.name}) et "
                    f"{sheet.label} ({first.name})"
                )
        out.points += pts
    totals = {s.title.sheet_total for s in sheets if s.title.sheet_total}
    indexes = sorted(s.title.sheet_index for s in sheets if s.title.sheet_index)
    if totals:
        missing = sorted(set(range(1, max(totals) + 1)) - set(indexes))
        if missing:
            out.flags.append("feuille(s) absente(s) : " + ", ".join(
                f"{i}/{max(totals)}" for i in missing))  # fmt: skip
    return out
