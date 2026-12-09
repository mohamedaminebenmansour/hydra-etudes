"""Slope blocks "RAMPE / PENTE L = … m P = … m/m", minimum slopes and cover (spec_M10 §4).

The pipe of a drawing is a chain of straight lines and the levels printed at the surveyed points
are rounded: consecutive segments belong to one block as long as every point between its ends is
on the straight line, within `line_tolerance_m`. Slopes follow the direction of increasing PK
(RAMPE = rising). Flat blocks and covers out of range are remarks, never failed checks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §4"
REF = "spec_M10 §4 ; config/network_criteria.yaml slopes, cover"
_EPS = 1e-9  # floating point noise

SlopeType = Literal["RAMPE", "PENTE", "PALIER"]


class SlopeBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: SlopeType
    point_start: int
    point_end: int
    pk_start_m: float
    pk_end_m: float
    z_start_m: float
    z_end_m: float
    L_m: float
    P: float  # m/m, signed
    too_flat: bool  # below the minimum slope: risk of air pocket

    @property
    def text(self) -> str:
        """As printed on the drawings."""
        return f"{self.type} L = {self.L_m:.2f} m P = {self.P:.3f} m/m"


class SlopeResult(BaseModel):
    blocks: list[SlopeBlock]
    flat_length_m: float  # total length of the blocks below the minimum slope
    cover_low_points: list[int]
    cover_high_points: list[int]
    remarks: list[str]
    rule: str = ""  # minimum slopes applied, and those of the drawing when it was read


def slope(z1: float, z2: float, L: float) -> float:
    """i = dz / dPK [m/m], > 0 when the pipe rises."""
    return (z2 - z1) / L


def slope_type(P: float) -> SlopeType:
    return "PALIER" if abs(P) < _EPS else "RAMPE" if P > 0 else "PENTE"


def group(pk: Sequence[float], z: Sequence[float], tol_m: float) -> list[tuple[int, int]]:
    """Longest straight runs (first index, last index), from the start of the pipe."""

    def straight(a: int, b: int) -> bool:
        i = slope(z[a], z[b], pk[b] - pk[a])
        return all(abs(z[a] + i * (pk[k] - pk[a]) - z[k]) <= tol_m + _EPS for k in range(a + 1, b))

    out, a = [], 0
    while a < len(pk) - 1:
        b = a + 1
        while b + 1 < len(pk) and straight(a, b + 1):
            b += 1
        out.append((a, b))
        a = b
    return out


def is_flat(P: float, cfg: Mapping[str, Any]) -> bool:
    """Below the minimum slope (rising or falling); a level block is always flat."""
    limit = cfg["min_rising_pct"] if P > 0 else cfg["min_falling_pct"]
    return abs(P) < _EPS or 100.0 * abs(P) < limit - _EPS


def run(
    profile: Profile,
    cfg: Mapping[str, Any] | None = None,
    cover: Mapping[str, Any] | None = None,
    drawing_rule: Mapping[str, float | None] | None = None,
) -> tuple[SlopeResult, list[CalcStep]]:
    """cfg = `slopes`, cover = `cover` of config/network_criteria.yaml.
    drawing_rule: {rising, falling} smallest slopes [%] printed on the drawing (PDF import)."""
    cfg = cfg or load_config("network_criteria")["slopes"]
    cover = cover or load_config("network_criteria")["cover"]
    pts = profile.points
    rec = Recorder("M10.PENTE", REF)
    blocks: list[SlopeBlock] = []
    rule = (f"Pentes minimales appliquées : rampe {_pct(cfg['min_rising_pct'])} / pente "
            f"{_pct(cfg['min_falling_pct'])} (configuration, DEMO – à confirmer)")  # fmt: skip
    if drawing_rule and (drawing_rule.get("rising") or drawing_rule.get("falling")):
        rising, falling = _pct(drawing_rule.get("rising")), _pct(drawing_rule.get("falling"))
        rule += f" ; le plan applique {rising} / {falling} (plus petites pentes imprimées)"
    rec.info("regle", SECTION, "Règle des pentes minimales", rule)
    remarks: list[str] = []

    for n, (a, b) in enumerate(
        group([p.pk_m for p in pts], [p.projet_m for p in pts], cfg["line_tolerance_m"]), 1
    ):
        p, q = pts[a], pts[b]
        length = rec(
            f"L.{n}", SECTION, f"Longueur du tronçon {n}", "L = PK_fin - PK_debut",
            {"PK_fin": q.pk_m, "PK_debut": p.pk_m}, lambda PK_fin, PK_debut: PK_fin - PK_debut, "m",
            note=f"Points {p.point} à {q.point}",
        )  # fmt: skip
        P = slope(p.projet_m, q.projet_m, length)
        flat = is_flat(P, cfg)
        block = SlopeBlock(
            type=slope_type(P), point_start=p.point, point_end=q.point, pk_start_m=p.pk_m,
            pk_end_m=q.pk_m, z_start_m=p.projet_m, z_end_m=q.projet_m, L_m=length, P=P,
            too_flat=flat,
        )  # fmt: skip
        limit = cfg["min_rising_pct"] if P > 0 else cfg["min_falling_pct"]
        rec(
            f"P.{n}", SECTION, f"Pente du tronçon {n}", "P = (z_fin - z_debut) / L",
            {"z_fin": q.projet_m, "z_debut": p.projet_m, "L": length},
            lambda z_fin, z_debut, L: slope(z_debut, z_fin, L), "m/m",
            note=block.text
            + (f" ; inférieure au minimum de {limit:g} % : risque de poche d'air" if flat else ""),
        )  # fmt: skip
        blocks.append(block)
        if flat:
            remarks.append(
                f"Risque de poche d'air : {block.type} de {100 * abs(P):.2f} % (minimum "
                f"{limit:g} %) du PK {p.pk_m:.2f} au PK {q.pk_m:.2f} m "
                f"(points {p.point} à {q.point})"
            )
    flat_length = rec(
        "L_plat", SECTION, "Longueur totale sous la pente minimale",
        "L_plat = somme des L des tronçons trop plats", {},
        lambda: sum(b.L_m for b in blocks if b.too_flat), "m",
        note=f"{sum(b.too_flat for b in blocks)} tronçon(s) sur {len(blocks)} ; remarque, "
        "pas une non-conformité",
    )  # fmt: skip

    lo, hi = cover["min_m"], cover["max_m"]
    low = [p for p in pts if p.depth_m < lo - _EPS]
    high = [p for p in pts if p.depth_m > hi + _EPS]
    for id, title, found, formula, limit_text in (
        ("n_h_min", "insuffisante", low, "n = nombre de points avec h < h_min", f"< {lo:.2f} m"),
        ("n_h_max", "excessive", high, "n = nombre de points avec h > h_max", f"> {hi:.2f} m"),
    ):
        listed = ", ".join(f"{p.point} ({p.depth_m:.2f} m)" for p in found)
        rec(
            id, SECTION, f"Points de profondeur {title}", formula,
            {"h_min": lo} if found is low else {"h_max": hi}, lambda found=found, **_: len(found),
            "-", note=f"Points {listed}" if found else "",
        )  # fmt: skip
        if found:
            remarks.append(f"Profondeur {title} ({limit_text}) aux points : {listed}")
    result = SlopeResult(
        blocks=blocks,
        flat_length_m=flat_length,
        cover_low_points=[p.point for p in low],
        cover_high_points=[p.point for p in high],
        remarks=remarks,
        rule=rule,
    )
    return result, rec.steps


def _pct(v: float | None) -> str:
    """0.2 -> "0,20 %" (French decimal comma); None -> "non imprimée"."""
    return "non imprimée" if v is None else f"{v:.2f} %".replace(".", ",")
