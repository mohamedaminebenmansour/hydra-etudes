"""BAEL 91 — material properties (spec_M5 §1, reference tests/reference ref_01).

Every function is pure and returns a CalcStep; `materials()` returns
`(BaelMaterials, list[CalcStep])` as required by spec_00 §3.
All coefficients come from config/materials.yaml (`bael91`, `eta`, `gamma_b`,
`gamma_s`, `cracking_water_elements`). Pass `mat` (a loaded materials mapping)
to override the configuration. Stresses and moduli are in MPa.

Step ids follow spec_00: "M5.MAT.<key>" with "_acc" for the accidental
situation (same keys as ref_01). `section` is the note section number; materials
belong to chapter 4 "Hypotheses" (spec_00 §4) unless the caller overrides it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, step

Situation = Literal["durable", "accidental"]
Cracking = Literal["FP", "FTP"]

ID = "M5.MAT."
SECTION = "4"
MPA = "MPa"


def _mat(mat: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return load_config("materials") if mat is None else mat


def _fc28(fc28: float | None, m: Mapping[str, Any]) -> float:
    return float(m["bael91"]["concrete"]["fc28_mpa"]) if fc28 is None else fc28


def _fe(fe: float | None, m: Mapping[str, Any]) -> float:
    return float(m["bael91"]["steel"]["fe_mpa"]) if fe is None else fe


def _suffix(situation: Situation) -> str:
    return "" if situation == "durable" else "_acc"


def ft28(
    fc28: float | None = None, *, mat: Mapping[str, Any] | None = None, section: str = SECTION
) -> CalcStep:
    """Tensile strength at 28 days: ft28 = a + b * fc28."""
    m = _mat(mat)
    c = m["bael91"]["ft28"]
    return step(
        ID + "ft28",
        "Concrete tensile strength at 28 days",
        "ft28 = a + b * fc28",
        {"a": c["a_mpa"], "b": c["b"], "fc28": _fc28(fc28, m)},
        lambda a, b, fc28: a + b * fc28,
        MPA,
        "BAEL 91 A.2.1,12",
        section=section,
    )


def eij(
    fc28: float | None = None, *, mat: Mapping[str, Any] | None = None, section: str = SECTION
) -> CalcStep:
    """Instantaneous modulus: Eij = k * fc28^(1/3)."""
    m = _mat(mat)
    return step(
        ID + "Eij",
        "Instantaneous Young's modulus of concrete",
        "Eij = k * fc28^(1/3)",
        {"k": m["bael91"]["eij"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28 ** (1.0 / 3.0),
        MPA,
        "BAEL 91 A.2.1,21",
        section=section,
    )


def evj(
    fc28: float | None = None, *, mat: Mapping[str, Any] | None = None, section: str = SECTION
) -> CalcStep:
    """Long-term (deferred) modulus: Evj = k * fc28^(1/3)."""
    m = _mat(mat)
    return step(
        ID + "Evj",
        "Long-term Young's modulus of concrete",
        "Evj = k * fc28^(1/3)",
        {"k": m["bael91"]["evj"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28 ** (1.0 / 3.0),
        MPA,
        "BAEL 91 A.2.1,22",
        section=section,
    )


def fbu(
    fc28: float | None = None,
    situation: Situation = "durable",
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> CalcStep:
    """ULS concrete design strength: fbu = k * fc28 / (theta * gamma_b)."""
    m = _mat(mat)
    c = m["bael91"]["fbu"]
    return step(
        ID + "fbu" + _suffix(situation),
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
        section=section,
    )


def sigma_bc(
    fc28: float | None = None, *, mat: Mapping[str, Any] | None = None, section: str = SECTION
) -> CalcStep:
    """SLS concrete compressive stress limit: sigma_bc = k * fc28."""
    m = _mat(mat)
    return step(
        ID + "sigma_bc",
        "Concrete SLS compressive stress limit",
        "sigma_bc = k * fc28",
        {"k": m["bael91"]["sigma_bc"]["k"], "fc28": _fc28(fc28, m)},
        lambda k, fc28: k * fc28,
        MPA,
        "BAEL 91 A.4.5,2",
        section=section,
    )


def fsu(
    fe: float | None = None,
    situation: Situation = "durable",
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> CalcStep:
    """ULS steel design strength: fsu = fe / gamma_s."""
    m = _mat(mat)
    return step(
        ID + "fsu" + _suffix(situation),
        f"Steel ULS design strength ({situation})",
        "fsu = fe / gamma_s",
        {"fe": _fe(fe, m), "gamma_s": m["gamma_s"][situation]},
        lambda fe, gamma_s: fe / gamma_s,
        MPA,
        "BAEL 91 A.4.3,2",
        section=section,
    )


def sigma_s_fp(
    fe: float | None = None,
    ft28: float | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> CalcStep:
    """SLS steel stress limit, harmful cracking (FP): min(k_fe*fe, k_eta*sqrt(eta*ft28))."""
    m = _mat(mat)
    c = m["bael91"]["sigma_s_fp"]
    return step(
        ID + "sigma_s_FP",
        "Steel SLS stress limit — harmful cracking (FP)",
        "sigma_s = min(k_fe * fe, k_eta * sqrt(eta * ft28))",
        {
            "k_fe": c["k_fe"],
            "k_eta": c["k_eta"],
            "fe": _fe(fe, m),
            "eta": m["eta"],
            "ft28": _ft28_value(ft28, m),
        },
        lambda k_fe, k_eta, fe, eta, ft28: min(k_fe * fe, k_eta * math.sqrt(eta * ft28)),
        MPA,
        "BAEL 91 A.4.5,33",
        section=section,
    )


def sigma_s_ftp(
    fe: float | None = None,
    ft28: float | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> CalcStep:
    """SLS steel stress limit, very harmful cracking (FTP): min(k_fe*fe, k_eta*sqrt(eta*ft28))."""
    m = _mat(mat)
    c = m["bael91"]["sigma_s_ftp"]
    return step(
        ID + "sigma_s_FTP",
        "Steel SLS stress limit — very harmful cracking (FTP)",
        "sigma_s = min(k_fe * fe, k_eta * sqrt(eta * ft28))",
        {
            "k_fe": c["k_fe"],
            "k_eta": c["k_eta"],
            "fe": _fe(fe, m),
            "eta": m["eta"],
            "ft28": _ft28_value(ft28, m),
        },
        lambda k_fe, k_eta, fe, eta, ft28: min(k_fe * fe, k_eta * math.sqrt(eta * ft28)),
        MPA,
        "BAEL 91 A.4.5,34",
        section=section,
    )


def sigma_s(
    fe: float | None = None,
    ft28: float | None = None,
    cracking: Cracking | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> CalcStep:
    """SLS steel stress limit for `cracking` (default: config cracking_water_elements)."""
    m = _mat(mat)
    mode = cracking or m["cracking_water_elements"]
    if mode == "FP":
        return sigma_s_fp(fe, ft28, mat=m, section=section)
    if mode == "FTP":
        return sigma_s_ftp(fe, ft28, mat=m, section=section)
    raise ValueError(f"Unknown cracking mode {mode!r} (expected 'FP' or 'FTP')")


def _ft28_value(ft: float | None, m: Mapping[str, Any]) -> float:
    """ft28 argument if given, else computed from config (the parameter name
    `ft28` shadows the function inside sigma_s_*, hence the alias)."""
    return float(_ft28_step(mat=m).value) if ft is None else ft


_ft28_step = ft28


# --------------------------------------------------------------------------- #
# Module entry point: (results_model, list[CalcStep])
# --------------------------------------------------------------------------- #


class BaelMaterials(BaseModel):
    """BAEL 91 material values [MPa]; keys match tests/reference ref_01."""

    model_config = ConfigDict(frozen=True)

    fc28_mpa: float
    fe_mpa: float
    ft28_mpa: float
    Eij_mpa: float
    Evj_mpa: float
    fbu_mpa: float
    fbu_acc_mpa: float
    sigma_bc_mpa: float
    fsu_mpa: float
    fsu_acc_mpa: float
    sigma_s_FP_mpa: float
    sigma_s_FTP_mpa: float
    cracking_water_elements: Cracking
    sigma_s_water_mpa: float  # ELS steel limit used for water-retaining elements


def materials(
    fc28: float | None = None,
    fe: float | None = None,
    *,
    mat: Mapping[str, Any] | None = None,
    section: str = SECTION,
) -> tuple[BaelMaterials, list[CalcStep]]:
    """All spec_M5 §1 material steps, in note order."""
    m = _mat(mat)
    fc = _fc28(fc28, m)
    f_e = _fe(fe, m)
    s_ft = ft28(fc, mat=m, section=section)
    ft = float(s_ft.value)
    steps = [
        s_ft,
        eij(fc, mat=m, section=section),
        evj(fc, mat=m, section=section),
        fbu(fc, "durable", mat=m, section=section),
        fbu(fc, "accidental", mat=m, section=section),
        sigma_bc(fc, mat=m, section=section),
        fsu(f_e, "durable", mat=m, section=section),
        fsu(f_e, "accidental", mat=m, section=section),
        sigma_s_fp(f_e, ft, mat=m, section=section),
        sigma_s_ftp(f_e, ft, mat=m, section=section),
    ]
    v = {s.id.removeprefix(ID) + "_mpa": float(s.value) for s in steps}
    cracking = m["cracking_water_elements"]
    result = BaelMaterials(
        fc28_mpa=fc,
        fe_mpa=f_e,
        **v,
        cracking_water_elements=cracking,
        sigma_s_water_mpa=v[f"sigma_s_{cracking}_mpa"],
    )
    return result, steps
