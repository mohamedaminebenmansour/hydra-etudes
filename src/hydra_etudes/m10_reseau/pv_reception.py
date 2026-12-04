"""Checks of a supplier acceptance report (PV de réception) of PE100 pipes (spec_M10 §2).

Only what the PV gives is checked; a missing measurement gives None, never a pass.
Limits: the PV's own tolerances if printed, else config/pipes.yaml.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.pipes import hydrostatic_pressure
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §2"
REF = "EN 12201-2 ; config/pipes.yaml"


class PVLot(BaseModel):
    """Measurements of one lot. None or empty = not given by the PV."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lot: str = Field(min_length=1)
    DE_mm: float = Field(gt=0)
    e_mm: float = Field(gt=0)
    OD_max_mm: float | None = Field(default=None, gt=0, description="Limit printed on the PV.")
    e_max_mm: float | None = Field(default=None, gt=0, description="Limit printed on the PV.")
    measured_OD_mm: tuple[float, ...] = Field(default=(), description="Mean OD per sample.")
    measured_e_min_mm: tuple[float, ...] = ()
    measured_e_max_mm: tuple[float, ...] = ()
    elongation_pct: float | None = None
    mfr_compound: float | None = Field(default=None, gt=0, description="g/10 min")
    mfr_pipe: float | None = Field(default=None, gt=0, description="g/10 min")
    oit_minutes: float | None = None
    shrinkage_pct: float | None = None
    test_stress_mpa: float | None = Field(default=None, gt=0)


class PVResult(BaseModel):
    """Verdicts (None = not given by the PV) and hydrostatic test pressures."""

    lot: str
    dimensions_ok: bool | None
    elongation_ok: bool | None
    mfr_change_pct: float | None
    mfr_ok: bool | None
    oit_ok: bool | None
    shrinkage_ok: bool | None
    test_pressure_nominal_bar: float
    test_pressure_measured_bar: float | None  # mean OD, mean wall
    test_pressure_min_wall_bar: float | None  # mean OD, minimum wall (ISO 1167-1)
    not_given: list[str]  # French names of the missing measurements


def wall_tolerance(e_mm: float, factor: float, constant_mm: float, round_up_mm: float) -> float:
    """Upper tolerance on the wall: factor * e + constant, rounded up [mm]."""
    steps = math.ceil(round((factor * e_mm + constant_mm) / round_up_mm, 6))
    return round(steps * round_up_mm, 6)


def mfr_change(mfr_compound: float, mfr_pipe: float) -> float:
    """Change of the melt flow rate, pipe against compound [%]."""
    return (mfr_pipe - mfr_compound) / mfr_compound * 100.0


def _all(verdicts: list[bool | None]) -> bool | None:
    """False if one fails, else None if one is missing, else True."""
    if False in verdicts:
        return False
    return None if None in verdicts else True


def run(
    lot: PVLot, material: str | None = None, cfg: Mapping[str, Any] | None = None
) -> tuple[PVResult, list[CalcStep]]:
    """Dimensional and material checks, hydrostatic test pressure of one lot."""
    cfg = cfg or load_config("pipes")
    crit = cfg["pv_reception"]
    rec = Recorder(f"M10.PV.{lot.lot}", REF)
    not_given: list[str] = []

    # --- Dimensions -------------------------------------------------------------
    od_max, e_max = lot.OD_max_mm, lot.e_max_mm
    if od_max is None:
        plus = cfg["tolerances"]["od_plus_mm"]
        if lot.DE_mm not in plus:
            raise ValueError(f"DE {lot.DE_mm:g} : tolérance absente de config/pipes.yaml")
        od_max = rec(
            "OD_max", SECTION, "Diamètre extérieur maximal admis", "OD_max = DE + t_OD",
            {"DE": lot.DE_mm, "t_OD": plus[lot.DE_mm]}, lambda DE, t_OD: DE + t_OD, "mm",
        )  # fmt: skip
    if e_max is None:
        t_e = rec(
            "t_e", SECTION, "Tolérance sur l'épaisseur", "t_e = k * e + c, arrondi à a",
            {"k": cfg["tolerances"]["wall_plus"]["factor"], "e": lot.e_mm,
             "c": cfg["tolerances"]["wall_plus"]["constant_mm"],
             "a": cfg["tolerances"]["wall_plus"]["round_up_mm"]},
            lambda k, e, c, a: wall_tolerance(e, k, c, a), "mm",
        )  # fmt: skip
        e_max = rec(
            "e_max", SECTION, "Épaisseur maximale admise", "e_max = e + t_e",
            {"e": lot.e_mm, "t_e": t_e}, lambda e, t_e: e + t_e, "mm",
        )  # fmt: skip

    def limit(id: str, title: str, value: float | None, sym: str, sense: Any, rhs: float,
              rhs_sym: str, unit: str) -> bool | None:  # fmt: skip
        if value is None:
            not_given.append(title)
            return None
        return rec.check(
            f"check_{id}", SECTION, title, f"{sym} {sense} {rhs_sym}", value, rhs, unit, sym,
            rhs_sym, sense,
        )  # fmt: skip

    od, e_lo, e_hi = lot.measured_OD_mm, lot.measured_e_min_mm, lot.measured_e_max_mm
    dimensions = [
        limit("OD_min", "Diamètre extérieur mesuré minimal", min(od, default=None), "OD_mes_min",
              ">=", lot.DE_mm, "DE", "mm"),
        limit("OD_max", "Diamètre extérieur mesuré maximal", max(od, default=None), "OD_mes_max",
              "<=", od_max, "OD_max", "mm"),
        limit("e_min", "Épaisseur mesurée minimale", min(e_lo, default=None), "e_mes_min",
              ">=", lot.e_mm, "e", "mm"),
        limit("e_max", "Épaisseur mesurée maximale", max(e_hi, default=None), "e_mes_max",
              "<=", e_max, "e_max", "mm"),
    ]  # fmt: skip

    # --- Material ---------------------------------------------------------------
    elongation = limit("allongement", "Allongement à la rupture", lot.elongation_pct, "A", ">=",
                       crit["elongation_min_pct"], "A_min", "%")  # fmt: skip
    change = None
    if lot.mfr_compound is not None and lot.mfr_pipe is not None:
        change = rec(
            "dMFR", SECTION, "Variation de l'indice de fluidité (MFR)",
            "dMFR = (MFR_tube - MFR_mp) / MFR_mp * 100",
            {"MFR_mp": lot.mfr_compound, "MFR_tube": lot.mfr_pipe},
            lambda MFR_mp, MFR_tube: mfr_change(MFR_mp, MFR_tube), "%",
        )  # fmt: skip
    mfr = limit("MFR", "Variation du MFR en valeur absolue",
                None if change is None else abs(change), "|dMFR|", "<=",
                crit["mfr_change_max_pct"], "dMFR_max", "%")  # fmt: skip
    oit = limit("OIT", "Temps d'induction à l'oxydation (OIT)", lot.oit_minutes, "OIT", ">=",
                crit["oit_min_minutes"], "OIT_min", "min")  # fmt: skip
    shrinkage = limit("retrait", "Retrait longitudinal à chaud", lot.shrinkage_pct, "R", "<=",
                      crit["shrinkage_max_pct"], "R_max", "%")  # fmt: skip

    # --- Hydrostatic test pressure -------------------------------------------------
    sigma = lot.test_stress_mpa
    if sigma is None:
        sigma = cfg["materials"][material or cfg["default_material"]]["test_stress_mpa"]

    def pressure(id: str, title: str, d: float, e: float, note: str = "") -> float:
        return rec(
            id, SECTION, title, "p = 20 * sigma * e / (d - e)", {"sigma": sigma, "e": e, "d": d},
            lambda sigma, e, d: hydrostatic_pressure(sigma, d, e), "bar", "ISO 1167-1", note,
        )  # fmt: skip

    p_nom = pressure("p_nominal", "Pression d'épreuve, dimensions nominales", lot.DE_mm, lot.e_mm)
    p_mean = p_min = None
    if od and e_lo and e_hi:
        d_mean = _mean(od)
        p_mean = pressure(
            "p_mesure", "Pression d'épreuve, dimensions mesurées moyennes", d_mean,
            _mean((*e_lo, *e_hi)), "Moyennes des diamètres et des épaisseurs min. et max. du PV",
        )  # fmt: skip
        p_min = pressure(
            "p_e_min", "Pression d'épreuve, épaisseur mesurée minimale", d_mean, min(e_lo),
            "L'épaisseur minimale est celle de la définition de l'essai",
        )  # fmt: skip

    if not_given:
        rec.info("non_fourni", SECTION, "Mesures absentes du PV", " ; ".join(not_given))
    result = PVResult(
        lot=lot.lot,
        dimensions_ok=_all(dimensions),
        elongation_ok=elongation,
        mfr_change_pct=change,
        mfr_ok=mfr,
        oit_ok=oit,
        shrinkage_ok=shrinkage,
        test_pressure_nominal_bar=p_nom,
        test_pressure_measured_bar=p_mean,
        test_pressure_min_wall_bar=p_min,
        not_given=not_given,
    )
    return result, rec.steps


def _mean(values: tuple[float, ...]) -> float:
    return sum(values) / len(values)
