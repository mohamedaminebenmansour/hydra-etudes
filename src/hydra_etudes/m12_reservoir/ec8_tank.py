"""EC8-4 A.3.2 periods of a circular tank on the ground (reservoir plan R6, review point
« ground tank seismic period not calculated »). PROTOTYPE, not for construction.

Malhotra et al. (2000), = EN 1998-4 Table A.2:
  T_imp = C_i * H * sqrt(rho * R / (E * s))      (impulsive, wall flexibility included)
  T_con = C_c * sqrt(R)                           (first sloshing mode)
  m_i = (m_i / m_l) * rho * pi * R^2 * H          (impulsive mass)
  K_eq = 4 pi^2 m_i / T_imp^2                     (lateral stiffness fed to M3 / Housner)
C_i, C_c, m_i / m_l: ground_tank.yaml ec8_4_periods.table, linear in H / R; outside the table the
calculation is refused (no silent last value).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
SEC = "7.3"
REF = "EN 1998-4 A.3.2 / Malhotra et al. (2000) Table 1 (ground_tank.yaml ec8_4_periods)"


class TankPeriods(BaseModel):
    h_r: float
    Ci: float
    Cc: float
    mi_ml: float
    T_imp_s: float
    T_con_s: float
    m_i_t: float
    K_eq_kn_m: float


def coefficients(h_r: float, table: list[Mapping[str, float]]) -> dict[str, float]:
    rows = sorted(table, key=lambda r: r["h_r"])
    if not rows[0]["h_r"] <= h_r <= rows[-1]["h_r"]:
        raise ValueError(
            f"H/R = {h_r:.3f} hors du tableau EC8-4 [{rows[0]['h_r']}, {rows[-1]['h_r']}]"
        )
    for lo, hi in zip(rows, rows[1:], strict=False):
        if lo["h_r"] <= h_r <= hi["h_r"]:
            w = (h_r - lo["h_r"]) / (hi["h_r"] - lo["h_r"])
            return {k: lo[k] + (hi[k] - lo[k]) * w for k in ("Ci", "Cc", "mi_ml")}
    return {k: rows[-1][k] for k in ("Ci", "Cc", "mi_ml")}


def t_imp(ci: float, h: float, rho: float, r: float, e_pa: float, s: float) -> float:
    return ci * h * math.sqrt(rho * r / (e_pa * s))


def t_con(cc: float, r: float) -> float:
    return cc * math.sqrt(r)


def run(
    hw_m: float, r_m: float, s_m: float, e_mpa: float, rho_kg_m3: float, cfg: Mapping[str, Any]
) -> tuple[TankPeriods, list[CalcStep]]:
    rec = Recorder("M12", REF)
    table = cfg["ec8_4_periods"]["table"]
    h_r = rec(
        "EC8.h_r",
        SEC,
        "Élancement du liquide",
        "H / R",
        {"H": hw_m, "R": r_m},
        lambda H, R: H / R,
        "-",
    )
    c = coefficients(h_r, table)
    ci = rec(
        "EC8.Ci",
        SEC,
        "Coefficient impulsif C_i (tableau, linéaire en H/R)",
        "C_i = table(H/R)",
        {"H_R": h_r},
        lambda H_R: c["Ci"],
        "-",
    )
    cc = rec(
        "EC8.Cc",
        SEC,
        "Coefficient convectif C_c (tableau)",
        "C_c = table(H/R)",
        {"H_R": h_r},
        lambda H_R: c["Cc"],
        "s/m^0.5",
    )
    k_m = rec(
        "EC8.mi_ml",
        SEC,
        "Fraction impulsive de la masse d'eau",
        "m_i/m_l = table(H/R)",
        {"H_R": h_r},
        lambda H_R: c["mi_ml"],
        "-",
    )
    ti = rec(
        "EC8.T_imp",
        SEC,
        "Période impulsive (paroi déformable)",
        "T_imp = C_i * H * sqrt(rho * R / (E * s))",
        {"C_i": ci, "H": hw_m, "rho": rho_kg_m3, "R": r_m, "E": e_mpa * 1e6, "s": s_m},
        lambda C_i, H, rho, R, E, s: t_imp(C_i, H, rho, R, E, s),
        "s",
    )
    tc = rec(
        "EC8.T_con",
        SEC,
        "Période convective (premier mode de ballottement)",
        "T_con = C_c * sqrt(R)",
        {"C_c": cc, "R": r_m},
        lambda C_c, R: t_con(C_c, R),
        "s",
    )
    m_i = rec(
        "EC8.m_i",
        SEC,
        "Masse impulsive",
        "m_i = k * rho * pi * R^2 * H / 1000",
        {"k": k_m, "rho": rho_kg_m3, "R": r_m, "H": hw_m},
        lambda k, rho, R, H: k * rho * PI * R**2 * H / 1000,
        "t",
    )
    k_eq = rec(
        "EC8.K_eq",
        SEC,
        "Raideur latérale équivalente (période impulsive EC8-4)",
        "K = 4 * pi^2 * m_i / T_imp^2",
        {"m_i": m_i, "T_imp": ti},
        lambda m_i, T_imp: 4 * PI**2 * m_i / T_imp**2,
        "kN/m",
    )
    return TankPeriods(
        h_r=h_r, Ci=ci, Cc=cc, mi_ml=k_m, T_imp_s=ti, T_con_s=tc, m_i_t=m_i, K_eq_kn_m=k_eq
    ), rec.steps
