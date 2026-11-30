"""BAEL 91 rev. 99 — material properties (spec M5 §1).

Every function is pure and returns a CalcStep. All coefficients come from
config/materials.yaml (`bael91`, `eta`, `gamma_b`, `gamma_s`,
`cracking_water_elements`). Pass `mat` (the loaded materials mapping) to
override the configuration; by default it is read from the cached loader.
Stresses and moduli are in MPa.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, step

Situation = Literal["durable", "accidental"]
Cracking = Literal["FP", "FTP"]

SECTION = "M5 §1"
MPA = "MPa"


def _mat(mat: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return load_config("materials") if mat is None else mat


def _fc28(fc28: float | None, m: Mapping[str, Any]) -> float:
    return float(m["bael91"]["concrete"]["fc28_mpa"]) if fc28 is None else fc28


def _fe(fe: float | None, m: Mapping[str, Any]) -> float:
    return float(m["bael91"]["steel"]["fe_mpa"]) if fe is None else fe


def ft28(fc28: float | None = None, *, mat: Mapping[str, Any] | None = None) -> CalcStep:
    """Tensile strength at 28 days: ft28 = a + b * fc28."""
    m = _mat(mat)
    c = m["bael91"]["ft28"]
    return step(
        "bael91.ft28",
        "Concrete tensile strength at 28 days",
        "ft28 = a + b * fc28",
        {"a": c["a_mpa"], "b": c["b"], "fc28": _fc28(fc28, m)},
        lambda a, b, fc28: a + b * fc28,
        MPA,
        "BAEL 91 A.2.1,12",
        section=SECTION,
    )


def eij(fc28: float | None = None, *, mat: Mapping[str, Any] | None = None) -> CalcStep:
    """Instantaneous modulus: Eij = k * fc28^(1/3)."""
    m = _mat(mat)
    return step(
        "bael91.Eij",
        "Instantaneous Young's modulus of concrete",
        "Eij = k * fc28^(1/3)",
        {"k": m["bael91"]["eij"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28 ** (1.0 / 3.0),
        MPA,
        "BAEL 91 A.2.1,21",
        section=SECTION,
    )


def evj(fc28: float | None = None, *, mat: Mapping[str, Any] | None = None) -> CalcStep:
    """Long-term (deferred) modulus: Evj = k * fc28^(1/3)."""
    m = _mat(mat)
    return step(
        "bael91.Evj",
        "Long-term Young's modulus of concrete",
        "Evj = k * fc28^(1/3)",
        {"k": m["bael91"]["evj"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28 ** (1.0 / 3.0),
        MPA,
        "BAEL 91 A.2.1,22",
        section=SECTION,
    )


def fbu(
    fc28: float | None = None,
    situation: Situation = "durable",
    *,
    mat: Mapping[str, Any] | None = None,
) -> CalcStep:
    """ULS concrete design strength: fbu = k * fc28 / (theta * gamma_b)."""
    m = _mat(mat)
    c = m["bael91"]["fbu"]
    return step(
        f"bael91.fbu_{situation}",
        f"Concrete ULS design strength ({situation})",
        "fbu = k * fc28 / (theta * gamma_b)",
        {
            "k": c["k"],
            "fc28": _fc28(fc28, m),
            "theta": c["theta"],
            "gamma_b": m["gamma_b"][situation],
        },
        lambda k, fc28, theta, gamma_b: k * fc28 / (theta * gamma_b),
        MPA,
        "BAEL 91 A.4.3,41",
        section=SECTION,
    )


def sigma_bc(fc28: float | None = None, *, mat: Mapping[str, Any] | None = None) -> CalcStep:
    """SLS concrete compressive stress limit: sigma_bc = k * fc28."""
    m = _mat(mat)
    return step(
        "bael91.sigma_bc",
        "Concrete SLS compressive stress limit",
        "sigma_bc = k * fc28",
        {"k": m["bael91"]["sigma_bc"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28,
        MPA,
        "BAEL 91 A.4.5,2",
        section=SECTION,
    )


def fsu(
    fe: float | None = None,
    situation: Situation = "durable",
    *,
    mat: Mapping[str, Any] | None = None,
) -> CalcStep:
    """ULS steel design strength: fsu = fe / gamma_s."""
    m = _mat(mat)
    return step(
        f"bael91.fsu_{situation}",
        f"Steel ULS design strength ({situation})",
        "fsu = fe / gamma_s",
        {"fe": _fe(fe, m), "gamma_s": m["gamma_s"][situation]},
        lambda fe, gamma_s: fe / gamma_s,
        MPA,
        "BAEL 91 A.4.3,2",
        section=SECTION,
    )


def sigma_s_fp(
    fe: float | None = None,
    ft28: float | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
) -> CalcStep:
    """SLS steel stress limit, harmful cracking (FP)."""
    m = _mat(mat)
    c = m["bael91"]["sigma_s_fp"]
    ft = _ft28_value(ft28, m)
    return step(
        "bael91.sigma_s_FP",
        "Steel SLS stress limit — harmful cracking (FP)",
        "sigma_s = min(k_max * fe, max(k_min * fe, k_eta * sqrt(eta * ft28)))",
        {
            "k_max": c["k_max"],
            "k_min": c["k_min"],
            "k_eta": c["k_eta"],
            "fe": _fe(fe, m),
            "eta": m["eta"],
            "ft28": ft,
        },
        lambda k_max, k_min, k_eta, fe, eta, ft28: min(
            k_max * fe, max(k_min * fe, k_eta * math.sqrt(eta * ft28))
        ),
        MPA,
        "BAEL 91 A.4.5,33",
        section=SECTION,
    )


def sigma_s_ftp(
    fe: float | None = None,
    ft28: float | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
) -> CalcStep:
    """SLS steel stress limit, very harmful cracking (FTP)."""
    m = _mat(mat)
    c = m["bael91"]["sigma_s_ftp"]
    ft = _ft28_value(ft28, m)
    return step(
        "bael91.sigma_s_FTP",
        "Steel SLS stress limit — very harmful cracking (FTP)",
        "sigma_s = min(k_fe * fe, k_eta * sqrt(eta * ft28))",
        {
            "k_fe": c["k_fe"],
            "k_eta": c["k_eta"],
            "fe": _fe(fe, m),
            "eta": m["eta"],
            "ft28": ft,
        },
        lambda k_fe, k_eta, fe, eta, ft28: min(k_fe * fe, k_eta * math.sqrt(eta * ft28)),
        MPA,
        "BAEL 91 A.4.5,34",
        section=SECTION,
    )


def sigma_s(
    fe: float | None = None,
    ft28: float | None = None,
    cracking: Cracking | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
) -> CalcStep:
    """SLS steel stress limit for `cracking` (default: config cracking_water_elements)."""
    m = _mat(mat)
    mode = cracking or m["cracking_water_elements"]
    if mode == "FP":
        return sigma_s_fp(fe, ft28, mat=m)
    if mode == "FTP":
        return sigma_s_ftp(fe, ft28, mat=m)
    raise ValueError(f"Unknown cracking mode {mode!r} (expected 'FP' or 'FTP')")


def _ft28_value(ft: float | None, m: Mapping[str, Any]) -> float:
    """ft28 argument if given, else computed from config (the parameter name
    `ft28` shadows the function inside sigma_s_*, hence the alias)."""
    return float(_ft28_step(mat=m).value) if ft is None else ft


_ft28_step = ft28
