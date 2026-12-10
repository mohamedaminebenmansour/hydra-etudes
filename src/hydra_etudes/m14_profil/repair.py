"""Repair rules of the guitar table (spec_M14 §2 step 5): the table's own redundancy, never a guess.

    projet(i)  = TN(i) - ecart(i)                    tolerance `repair.projet_tol_m`
    abscisse(i) = abscisse(i-1) + partielle(i)       tolerance `repair.abscisse_tol_m`
    numero(i)  = numero(i-1) + 1

A value is `confirmed` when the sources agree (or nothing contradicts it), `repaired` when one source
is unreadable and the rule gives it (the readable digits must agree), `review` when the sources
disagree: a value in review is never corrected, the user decides. Every rule applied is a CalcStep.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m14_profil.model import (
    CONFIRMED,
    REPAIRED,
    REVIEW,
    ReadPoint,
    ReadValue,
    parse_number,
)
from hydra_etudes.trace import CalcStep, step

REFERENCE = "spec_M14 §2 (étape 5)"
_EPS = 1e-9


def repair_config() -> dict[str, Any]:
    return load_config("profile_import")["repair"]


@dataclass(frozen=True)
class Repair:
    """Result of one rule: `value` (None = nothing can be said), `status`, the value of the rule."""

    value: float | None
    status: str
    computed: float
    difference: float | None
    note: str
    step: CalcStep


def _candidates(text: str, unreadable: str, max_hidden: int) -> list[float]:
    """Numbers matching a text whose hidden characters are replaced by digits."""
    hidden = [i for i, c in enumerate(text) if c in unreadable]
    if not hidden or len(hidden) > max_hidden:
        return []
    chars = list(text.replace(",", "."))
    out = []
    for digits in itertools.product("0123456789", repeat=len(hidden)):
        for i, d in zip(hidden, digits, strict=True):
            chars[i] = d
        try:
            out.append(float("".join(chars).replace(" ", "")))
        except ValueError:
            return []
    return out


def cross_check(
    read: Any,
    computed: float,
    tol: float,
    calc: CalcStep,
    cfg: Mapping[str, Any] | None = None,
) -> Repair:
    """Compare a value read (number, text with hidden characters such as "575.1?", or None) with the
    value of a rule. `calc` is the CalcStep that gave `computed`."""
    cfg = cfg or repair_config()
    decimals = int(cfg["decimals"])
    computed = round(computed, decimals)
    value, raw = parse_number(read, cfg["unreadable_chars"])
    if value is not None:  # fully readable: two sources, they must agree
        diff = round(value - computed, 6)
        if abs(diff) <= tol + _EPS:
            note = f"lu {value:g}, règle {computed:g} (écart {abs(diff):.3f} m ≤ {tol} m)"
            return Repair(value, CONFIRMED, computed, diff, note, calc)
        note = (f"lu {value:g} mais règle {computed:g} : écart {abs(diff):.3f} m > {tol} m, "
                "non corrigé")  # fmt: skip
        return Repair(value, REVIEW, computed, diff, note, calc)
    if raw is None or not raw.strip() or not any(c in raw for c in cfg["unreadable_chars"]):
        note = f"valeur illisible, donnée par la règle : {computed:g}"
        return Repair(computed, REPAIRED, computed, None, note, calc)
    cands = _candidates(raw, cfg["unreadable_chars"], int(cfg["max_unreadable_digits"]))
    near = min(cands, key=lambda c: abs(c - computed), default=None)
    if near is not None and abs(near - computed) <= tol + _EPS:
        note = f"chiffres cachés de « {raw} » : règle {computed:g}, retenu {near:g}"
        return Repair(round(near, decimals), REPAIRED, computed, round(near - computed, 6), note, calc)
    if not cands:  # too many hidden digits: the readable part says nothing
        note = f"valeur illisible, donnée par la règle : {computed:g}"
        return Repair(computed, REPAIRED, computed, None, note, calc)
    note = f"« {raw} » est incompatible avec la règle ({computed:g}), non corrigé"
    return Repair(None, REVIEW, computed, None, note, calc)


# --------------------------------------------------------------------------- #
# The three rules
# --------------------------------------------------------------------------- #


def repair_projet(
    tn: float, ecart: float, projet_read: Any, cfg: Mapping[str, Any] | None = None,
    step_id: str = "M14.REPAIR.projet",
) -> Repair:  # fmt: skip
    """projet = TN - ecart, against the value read."""
    cfg = cfg or repair_config()
    calc = step(step_id, "Altitude projet = TN - écart", "z_projet = z_TN - e",
                {"z_TN": tn, "e": ecart}, lambda z_TN, e: round(z_TN - e, int(cfg["decimals"])),
                "m", REFERENCE)  # fmt: skip
    return cross_check(projet_read, calc.value, float(cfg["projet_tol_m"]), calc, cfg)  # type: ignore[arg-type]


def repair_tn(
    projet: float, ecart: float, tn_read: Any, cfg: Mapping[str, Any] | None = None,
    step_id: str = "M14.REPAIR.tn",
) -> Repair:  # fmt: skip
    """TN = projet + ecart (same table rule, other unknown)."""
    cfg = cfg or repair_config()
    calc = step(step_id, "Altitude TN = projet + écart", "z_TN = z_projet + e",
                {"z_projet": projet, "e": ecart},
                lambda z_projet, e: round(z_projet + e, int(cfg["decimals"])), "m", REFERENCE)  # fmt: skip
    return cross_check(tn_read, calc.value, float(cfg["projet_tol_m"]), calc, cfg)  # type: ignore[arg-type]


def repair_ecart(
    tn: float, projet: float, ecart_read: Any, cfg: Mapping[str, Any] | None = None,
    step_id: str = "M14.REPAIR.ecart",
) -> Repair:  # fmt: skip
    """ecart = TN - projet."""
    cfg = cfg or repair_config()
    calc = step(step_id, "Écart = TN - projet", "e = z_TN - z_projet",
                {"z_TN": tn, "z_projet": projet},
                lambda z_TN, z_projet: round(z_TN - z_projet, int(cfg["decimals"])), "m", REFERENCE)  # fmt: skip
    return cross_check(ecart_read, calc.value, float(cfg["projet_tol_m"]), calc, cfg)  # type: ignore[arg-type]


def repair_abscisse(
    previous_abscisse: float, partial: float, abscisse_read: Any,
    cfg: Mapping[str, Any] | None = None, step_id: str = "M14.REPAIR.abscisse",
) -> Repair:  # fmt: skip
    """abscisse(i) = abscisse(i-1) + distance partielle(i), against the value read."""
    cfg = cfg or repair_config()
    calc = step(step_id, "Abscisse = abscisse précédente + distance partielle",
                "x_i = x_prev + d_i", {"x_prev": previous_abscisse, "d_i": partial},
                lambda x_prev, d_i: round(x_prev + d_i, int(cfg["decimals"])), "m", REFERENCE)  # fmt: skip
    return cross_check(abscisse_read, calc.value, float(cfg["abscisse_tol_m"]), calc, cfg)  # type: ignore[arg-type]


def repair_number(previous: int, number_read: Any, cfg: Mapping[str, Any] | None = None,
                  step_id: str = "M14.REPAIR.number") -> Repair:  # fmt: skip
    """point number(i) = number(i-1) + 1 (exact: tolerance 0)."""
    cfg = cfg or repair_config()
    calc = step(step_id, "Numéro de point = précédent + 1", "n_i = n_prev + s",
                {"n_prev": previous, "s": int(cfg["point_step"])},
                lambda n_prev, s: n_prev + s, "-", REFERENCE)  # fmt: skip
    return cross_check(number_read, float(calc.value), 0.0, calc, {**cfg, "decimals": 0})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Whole table
# --------------------------------------------------------------------------- #


def _apply(cell: ReadValue, r: Repair, source_cap: float, cfg: Mapping[str, Any]) -> None:
    """Write the result of a rule in the cell: value, status, note, confidence."""
    cell.status, cell.note = r.status, "" if r.status == CONFIRMED else r.note
    if r.status == REPAIRED:
        cell.value = r.value
        cell.confidence = min(cell.confidence, source_cap, float(cfg["confidence_repaired_max"]))
    elif r.status == REVIEW:
        if r.value is not None:
            cell.value = r.value
        cell.confidence = min(cell.confidence, float(cfg["confidence_review_max"]))


def _triplet(p: ReadPoint, tag: str, cfg: Mapping[str, Any], steps: list[CalcStep]) -> None:
    """TN, projet and ecart of one point: one unknown is given by the rule, a disagreement puts the
    least sure of the three in review (the projet when equal: its last digit is the one hidden)."""
    tn, pr, ec = p.tn, p.projet, p.depth
    unknown = [c for c in (tn, pr, ec) if c.value is None]
    tol = float(cfg["projet_tol_m"])
    if len(unknown) > 1:
        for c in unknown:
            c.status, c.note = REVIEW, "deux des trois valeurs TN / projet / écart sont illisibles"
            c.confidence = min(c.confidence, float(cfg["confidence_review_max"]))
        return
    if len(unknown) == 1:
        cap = min(c.confidence for c in (tn, pr, ec) if c.value is not None)
        if pr.value is None:
            r = repair_projet(tn.value, ec.value, pr.raw, cfg, f"M14.REPAIR.projet.{tag}")  # type: ignore[arg-type]
            cell = pr
        elif tn.value is None:
            r = repair_tn(pr.value, ec.value, tn.raw, cfg, f"M14.REPAIR.tn.{tag}")  # type: ignore[arg-type]
            cell = tn
        else:
            r = repair_ecart(tn.value, pr.value, ec.raw, cfg, f"M14.REPAIR.ecart.{tag}")
            cell = ec
        steps.append(r.step)
        _apply(cell, r, cap, cfg)
        return
    r = repair_projet(tn.value, ec.value, pr.value, cfg, f"M14.REPAIR.projet.{tag}")  # type: ignore[arg-type]
    steps.append(r.step)
    if r.status == CONFIRMED:
        return
    worst = min((pr, ec, tn), key=lambda c: c.confidence)  # min keeps the first: projet on a tie
    worst.status = REVIEW
    worst.confidence = min(worst.confidence, float(cfg["confidence_review_max"]))
    worst.note = (f"TN {tn.value:g} - écart {ec.value:g} = {r.computed:g} ≠ projet {pr.value:g} "
                  f"(écart {abs(r.difference or 0):.3f} m > {tol} m) : non corrigé")  # fmt: skip


def _numbers(points: Sequence[ReadPoint], cfg: Mapping[str, Any], steps: list[CalcStep]) -> None:
    """Point numbers strictly increasing by `point_step`."""
    step_n = int(cfg["point_step"])
    previous: int | None = None
    for i, p in enumerate(points):
        c = p.number
        if previous is None:  # first point: from the second one when unreadable
            if c.value is None:
                nxt = next((q.number.value for q in points[1:2] if q.number.value is not None), None)
                if nxt is None:
                    c.status, c.note = REVIEW, "numéro de point illisible"
                    continue
                c.value = nxt - step_n
                c.status, c.note = REPAIRED, f"numéro déduit du suivant ({int(nxt)} - {step_n})"
                c.confidence = min(c.confidence, float(cfg["confidence_repaired_max"]))
            previous = int(c.value)  # type: ignore[arg-type]
            continue
        r = repair_number(previous, c.raw if c.value is None else c.value, cfg,
                          f"M14.REPAIR.number.{i + 1}")  # fmt: skip
        steps.append(r.step)
        _apply(c, r, 1.0, cfg)
        previous = int(c.value) if c.value is not None else previous + step_n


def _abscisses(points: Sequence[ReadPoint], cfg: Mapping[str, Any], steps: list[CalcStep]) -> None:
    """abscisse(i) = abscisse(i-1) + partielle(i). After a value in review the next point is checked
    against the value of the rule, so one misread abscissa does not flag its neighbour."""
    anchor: float | None = None
    for i, p in enumerate(points):
        c, part = p.pk, p.partial
        if i > 0 and anchor is not None and part.value is not None:
            r = repair_abscisse(anchor, part.value, c.raw if c.value is None else c.value, cfg,
                                f"M14.REPAIR.abscisse.{i + 1}")  # fmt: skip
            steps.append(r.step)
            cap = min(part.confidence, 1.0)
            _apply(c, r, cap, cfg)
            anchor = r.computed if r.status == REVIEW else c.value
        elif c.value is None:
            c.status, c.note = REVIEW, "abscisse illisible et distance partielle inutilisable"
            c.confidence = min(c.confidence, float(cfg["confidence_review_max"]))
            anchor = None
        else:
            anchor = c.value


def repair_points(
    points: Sequence[ReadPoint], cfg: Mapping[str, Any] | None = None
) -> list[CalcStep]:
    """Apply the three rules to the points (in place). Returns the CalcSteps."""
    cfg = cfg or repair_config()
    steps: list[CalcStep] = []
    for i, p in enumerate(points):
        _triplet(p, str(i + 1), cfg, steps)
    _abscisses(points, cfg, steps)
    _numbers(points, cfg, steps)
    return steps
