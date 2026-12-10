"""Pumping of an AEP project (spec_M11 §2.3). PROTOTYPE, not for construction.

Two pumps in series (Chaâmba: submersible pump in the borehole + surface pump at the wellhead):
  static lifts  H_forage = dynamic level depth (dynamic level -> wellhead)              [m]
                H_surface = z_arrivée - z_tête (wellhead -> reservoir inlet) ; H_total = sum
  rising main   per section: Di = DE - 2 e (pipes.yaml), V = 4 Q / (pi Di²), Re = V Di / nu,
                Darcy-Weisbach with Colebrook f (m10_reseau.hydraulics, reused) and Hazen-Williams
                J = k Q^n / (C^n Di^n_d) ; dH = sum J L ; singular = % of the linear losses (DEMO)
  HMT           HMT_brute = H_static + dH ; HMT = HMT_brute (1 + marge / 100) (DEMO margin)
  power         P = rho g Q HMT / eta (eta DEMO) ; energy per day E = P x hours of pumping
Both rising-main variants of the report are computed (config projects.<name>.pumping), none is
chosen. The study's HMT (project.yaml pumping.design_hmt_m) is only compared, never used: the
margin it implies is reported, nothing is tuned. Every value is a CalcStep (ids M11.PMP.*).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics as hyd
from hydra_etudes.m10_reseau import pipes as pe
from hydra_etudes.m11_etude_aep import demand as dem
from hydra_etudes.m11_etude_aep.project import hazen_williams
from hydra_etudes.m11_etude_aep.settings import settings
from hydra_etudes.m11_etude_aep.study_input import Inconsistency, ProjectData, read_project
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "2.3"
REF = "spec_M11 §2.3"
Method = Literal["colebrook", "hazen_williams"]
METHOD_LABEL = {"colebrook": "Darcy-Weisbach (Colebrook)", "hazen_williams": "Hazen-Williams"}
Status = Literal["cohérent", "approché", "non cohérent"]


class Constants(BaseModel):
    """Physical constants and coefficients read from the configs (no value in the code)."""

    g: float
    nu: float
    rho: float
    colebrook: dict[str, float]
    laminar: dict[str, float]
    hw_k: float
    hw_n: float
    hw_n_d: float
    hw_c: float


class SectionResult(BaseModel):
    DE_mm: float
    PN_bar: float
    series: str
    e_mm: float
    Di_mm: float
    length_m: float
    roughness_m: float
    V_m_s: float
    Re: float
    f: float
    J_m_km: dict[str, float]  # method -> m/km
    dH_m: dict[str, float]


class VariantResult(BaseModel):
    key: str
    label: str
    length_m: float
    sections: list[SectionResult]
    dH_lin_m: dict[str, float]
    dH_m: dict[str, float]  # linear + singular
    hmt_raw_m: dict[str, float]  # static + losses
    hmt_m: dict[str, float]  # with the margin
    power_kw: dict[str, float]
    implied_margin_m: dict[str, float]  # study's HMT - (static + losses)
    implied_margin_pct: dict[str, float]
    diff_pct: dict[str, float]  # (HMT - HMT_study) / HMT_study
    status: dict[str, Status]


class HoursRow(BaseModel):
    year: int
    basis: str  # « étude », « calcul jour moyen », « calcul jour de pointe »
    hours: float
    ok: bool
    energy_kwh_d: dict[str, float]  # variant -> both pumps, adopted method


class PumpingResult(BaseModel):
    name: str
    q_l_s: float
    q_yield_l_s: float
    H_forage_m: float
    H_surface_m: float
    H_total_m: float
    hmt_forage_m: float
    power_forage_kw: float
    variants: dict[str, VariantResult]
    hmt_study_m: float | None
    adopted_method: str
    hours: list[HoursRow]
    yield_ok: bool
    submergence_ok: bool
    conclusion: str
    notes: list[Inconsistency]


# --------------------------------------------------------------------------- #
# Formulas
# --------------------------------------------------------------------------- #


def lift(z_top: float, z_bottom: float) -> float:
    return z_top - z_bottom


def hmt(H: float, dH: float, marge: float) -> float:
    """HMT = (H_static + dH) (1 + marge / 100)."""
    return (H + dH) * (1.0 + marge / 100.0)


def power_kw(rho: float, g: float, Q: float, HMT: float, eta: float) -> float:
    """P = rho g Q HMT / eta [kW] (Q in m3/s)."""
    return rho * g * Q * HMT / eta / 1000.0


def constants(cfg: Mapping[str, Any], project_raw: Mapping[str, Any], name: str) -> Constants:
    h, n = load_config("hydraulics"), load_config("network_criteria")["hydraulics"]
    hw = hazen_williams(dict(cfg), settings(cfg, name)["hw_exponent"])
    return Constants(
        g=h["g_m_s2"], nu=h["kinematic_viscosity_m2_s"], rho=cfg["pumping"]["water_density_kg_m3"],
        colebrook=n["colebrook"], laminar=n["laminar"], hw_k=hw.k, hw_n=hw.n, hw_n_d=hw.n_d,
        hw_c=float(project_raw["distribution"]["hw_c"]),
    )  # fmt: skip


def section_losses(
    prefix: str, Q: float, DE: float, PN: float, L: float, k: Constants
) -> tuple[SectionResult, list[CalcStep]]:
    """One section of the rising main: Di from pipes.yaml, both methods."""
    pipe, _ = pe.select(DE, PN_bar=PN)  # catalogue row (M10 steps not kept: recorded again here)
    rec = Recorder(prefix, REF)
    des = f"DE{DE:g} PN{PN:g}"
    Di_mm = rec(
        "Di", SECTION, f"Diamètre intérieur {des} ({pipe.series})", "Di = DE - 2 * e",
        {"DE": DE, "e": pipe.e_mm}, pe.internal_diameter, "mm", "config/pipes.yaml series",
        note="Épaisseur nominale : à vérifier catalogue fournisseur.",
    )  # fmt: skip
    Di = Di_mm / 1000.0
    V = rec(
        "V", SECTION, f"Vitesse {des}", "V = 4 * Q / (pi * Di^2)", {"Q": Q, "Di": Di},
        hyd.velocity, "m/s", "project.yaml pumping.design_q_l_s",
    )  # fmt: skip
    Re = rec(
        "Re", SECTION, f"Nombre de Reynolds {des}", "Re = V * Di / nu",
        {"V": V, "Di": Di, "nu": k.nu}, hyd.reynolds, "-",
        "hydraulics.yaml kinematic_viscosity_m2_s",
    )  # fmt: skip
    f = rec(
        "f", SECTION, f"Coefficient de frottement (Colebrook) {des}",
        "1/sqrt(f) = -2 log10(eps / (3.7 Di) + 2.51 / (Re sqrt(f)))",
        {"Re": Re, "eps": pipe.roughness_m, "Di": Di},
        lambda Re, eps, Di: hyd.friction_colebrook(Re, eps, Di, k.colebrook, k.laminar), "-",
        "network_criteria.yaml hydraulics.colebrook ; pipes.yaml roughness_m",
    )  # fmt: skip
    J_cb = rec(
        "J_colebrook", SECTION, f"Perte de charge linéaire (Darcy-Weisbach) {des}",
        "J = f / Di * V^2 / (2 g) * 1000", {"f": f, "Di": Di, "V": V, "g": k.g},
        lambda f, Di, V, g: hyd.gradient_darcy(f, Di, V, g) * 1000.0, "m/km",
        "hydraulics.yaml g_m_s2",
    )  # fmt: skip
    hw = {"k": k.hw_k, "n_q": k.hw_n, "n_d": k.hw_n_d}
    J_hw = rec(
        "J_hazen_williams", SECTION, f"Perte de charge linéaire (Hazen-Williams) {des}",
        "J = k * Q^n / (C^n * Di^n_d) * 1000",
        {"k": k.hw_k, "Q": Q, "n": k.hw_n, "C": k.hw_c, "Di": Di, "n_d": k.hw_n_d},
        lambda k, Q, n, C, Di, n_d: hyd.gradient_hazen_williams(Q, C, Di, hw) * 1000.0, "m/km",
        "etude_aep.hazen_williams ; project.yaml distribution.hw_c",
    )  # fmt: skip
    J = {"colebrook": J_cb, "hazen_williams": J_hw}
    dH = {
        m: rec(  # fmt: skip
            f"dH_{m}",
            SECTION,
            f"Perte de charge linéaire du tronçon {des} ({METHOD_LABEL[m]})",
            "dH = J * L / 1000",
            {"J": J[m], "L": L},
            lambda J, L: J * L / 1000.0,
            "m",
        )  # fmt: skip
        for m in J
    }
    return SectionResult(
        DE_mm=DE, PN_bar=PN, series=pipe.series, e_mm=pipe.e_mm, Di_mm=Di_mm, length_m=L,
        roughness_m=pipe.roughness_m, V_m_s=V, Re=Re, f=f, J_m_km=J, dH_m=dH,
    ), rec.steps  # fmt: skip


def compare_status(diff_pct: float, c: Mapping[str, float]) -> Status:
    if abs(diff_pct) <= c["tol_pct"]:
        return "cohérent"
    return "approché" if abs(diff_pct) <= c["approx_pct"] else "non cohérent"


def variant(
    key: str,
    spec: Mapping[str, Any],
    Q: float,
    H_surface: float,
    main_length: float,
    hmt_study: float | None,
    cfg: Mapping[str, Any],
    k: Constants,
) -> tuple[VariantResult, list[CalcStep]]:
    """Losses, HMT and power of the surface pump with one rising-main variant."""
    p = cfg["pumping"]
    prefix = f"M11.PMP.{key}"
    steps: list[CalcStep] = []
    sections: list[SectionResult] = []
    for i, s in enumerate(spec["sections"], 1):
        L = main_length if s["length_m"] is None else float(s["length_m"])
        r, st = section_losses(f"{prefix}.T{i}", Q, float(s["DE_mm"]), float(s["PN_bar"]), L, k)
        sections.append(r)
        steps += st
    rec = Recorder(prefix, REF)
    length = rec(
        "L", SECTION, f"Longueur de la conduite de refoulement {spec['label']}", "L = somme(L_i)",
        {f"L_{i}": s.length_m for i, s in enumerate(sections, 1)}, lambda **v: sum(v.values()),
        "m", "etude_aep.projects.pumping.rising_main_variants ; project.yaml rising_main.length_m",
    )  # fmt: skip
    if all(s["length_m"] is None for s in spec["sections"]):
        # every length IS project.yaml's: a check L = L_projet could never fail (not a check)
        if len(spec["sections"]) > 1:
            raise ValueError(
                f"Variante {key} : plusieurs tronçons sans longueur (length_m) ; un seul tronçon "
                "peut prendre la longueur de project.yaml"
            )
        rec.info(
            "L_coherence", SECTION, f"Longueur de la variante ({key})",
            f"L = {length:g} m = longueur de project.yaml (rising_main.length_m) : pas de "
            "vérification de cohérence possible. 2783 m du rapport §5.5 : note INCONSISTENT, "
            "non utilisé.",
            "project.yaml rising_main.length_m",
        )  # fmt: skip
    else:
        gap = rec(
            "L_ecart", SECTION, f"Écart relatif de longueur avec project.yaml ({key})",
            "ecart = abs(L - L_projet) / L_projet", {"L": length, "L_projet": main_length},
            lambda L, L_projet: abs(L - L_projet) / L_projet, "-",
            "project.yaml rising_main.length_m",
            note="2783 m du rapport §5.5 : note INCONSISTENT, non utilisé.",
        )  # fmt: skip
        rec.check(
            "L_coherence", SECTION, f"Longueur de la variante = longueur de project.yaml ({key})",
            "ecart <= tol", gap, float(cfg["project_file"]["consistency_tol_rel"]), "-", "ecart",
            "tol", reference="etude_aep.project_file.consistency_tol_rel",
        )  # fmt: skip
    out: dict[str, dict[str, float]] = {n: {} for n in (
        "lin", "tot", "raw", "hmt", "P", "im", "imp", "diff")}  # fmt: skip
    status: dict[str, Status] = {}
    for m in p["head_loss_methods"]:
        lab = METHOD_LABEL[m]
        out["lin"][m] = rec(
            f"dH_lin_{m}", SECTION, f"Pertes linéaires du refoulement {key} ({lab})",
            "dH_lin = somme(dH_i)", {f"dH_{i}": s.dH_m[m] for i, s in enumerate(sections, 1)},
            lambda **v: sum(v.values()), "m",
        )  # fmt: skip
        out["tot"][m] = rec(
            f"dH_{m}", SECTION, f"Pertes de charge totales du refoulement {key} ({lab})",
            "dH = dH_lin * (1 + s / 100)", {"dH_lin": out["lin"][m], "s": p["singular_pct"]},
            lambda dH_lin, s: dH_lin * (1.0 + s / 100.0), "m",
            "etude_aep.pumping.singular_pct (DEMO)",
        )  # fmt: skip
        out["raw"][m] = rec(
            f"HMT_brute_{m}", SECTION, f"HMT de la pompe de surface sans marge {key} ({lab})",
            "HMT_brute = H_surface + dH", {"H_surface": H_surface, "dH": out["tot"][m]},
            lambda H_surface, dH: H_surface + dH, "m",
        )  # fmt: skip
        out["hmt"][m] = rec(
            f"HMT_{m}", SECTION, f"HMT de la pompe de surface {key} ({lab})",
            "HMT = (H_surface + dH) * (1 + marge / 100)",
            {"H_surface": H_surface, "dH": out["tot"][m], "marge": p["margin_pct"]},
            lambda H_surface, dH, marge: hmt(H_surface, dH, marge), "m",
            "etude_aep.pumping.margin_pct (DEMO)",
        )  # fmt: skip
        out["P"][m] = rec(
            f"P_{m}", SECTION, f"Puissance absorbée de la pompe de surface {key} ({lab})",
            "P = rho * g * Q * HMT / eta / 1000",
            {"rho": k.rho, "g": k.g, "Q": Q, "HMT": out["hmt"][m], "eta": p["efficiency"]},
            power_kw, "kW", "etude_aep.pumping.efficiency (DEMO)",
        )  # fmt: skip
        if hmt_study is None:
            continue
        out["im"][m] = rec(
            f"marge_implicite_{m}", SECTION,
            f"Marge implicite de la HMT de l'étude {key} ({lab})",
            "m_impl = HMT_etude - HMT_brute", {"HMT_etude": hmt_study, "HMT_brute": out["raw"][m]},
            lambda HMT_etude, HMT_brute: HMT_etude - HMT_brute, "m",
            "project.yaml pumping.design_hmt_m",
            note="Part de la HMT de l'étude non expliquée par la hauteur statique et nos pertes.",
        )  # fmt: skip
        out["imp"][m] = rec(
            f"marge_implicite_pct_{m}", SECTION,
            f"Marge implicite de la HMT de l'étude en % {key} ({lab})",
            "m_pct = m_impl / HMT_brute * 100",
            {"m_impl": out["im"][m], "HMT_brute": out["raw"][m]},
            lambda m_impl, HMT_brute: m_impl / HMT_brute * 100.0, "%",
        )  # fmt: skip
        diff = rec(
            f"ecart_{m}", SECTION, f"Écart avec la HMT de l'étude {key} ({lab})",
            "ecart = (HMT - HMT_etude) / HMT_etude * 100",
            {"HMT": out["hmt"][m], "HMT_etude": hmt_study},
            lambda HMT, HMT_etude: (HMT - HMT_etude) / HMT_etude * 100.0, "%",
            "project.yaml pumping.design_hmt_m ; etude_aep.pumping.compare",
        )  # fmt: skip
        out["diff"][m] = diff
        status[m] = compare_status(diff, p["compare"])
        rec.steps[-1] = rec.steps[-1].model_copy(update={"note": status[m]})
    return VariantResult(
        key=key, label=spec["label"], length_m=length, sections=sections, dH_lin_m=out["lin"],
        dH_m=out["tot"], hmt_raw_m=out["raw"], hmt_m=out["hmt"], power_kw=out["P"],
        implied_margin_m=out["im"], implied_margin_pct=out["imp"], diff_pct=out["diff"],
        status=status,
    ), steps + rec.steps  # fmt: skip


def conclusion_text(
    variants: Mapping[str, VariantResult],
    hmt_study: float | None,
    cfg: Mapping[str, Any],
    hmt_forage: float,
    diff_forage: float | None,
) -> str:
    """French sentence: which variant / margin explains the study's HMT (report, never tuned)."""
    if hmt_study is None:
        return "HMT de l'étude non donnée : pas de comparaison."
    p = cfg["pumping"]
    parts = [
        f"{v.key} {METHOD_LABEL[m]} : HMT {v.hmt_m[m]:.1f} m (sans marge {v.hmt_raw_m[m]:.1f} m, "
        f"écart {v.diff_pct[m]:+.1f} %, marge implicite {v.implied_margin_m[m]:.1f} m = "
        f"{v.implied_margin_pct[m]:.0f} %, {v.status[m]})"
        for v in variants.values()
        for m in p["head_loss_methods"]
    ]
    ok = [f"{v.key} ({METHOD_LABEL[m]})" for v in variants.values() for m in v.status
          if v.status[m] != "non cohérent"]  # fmt: skip
    head = (
        f"HMT de l'étude {hmt_study:g} m expliquée (marge DEMO {p['margin_pct']:g} %) par : "
        + ", ".join(ok)
        if ok
        else f"Aucune variante n'explique la HMT de l'étude ({hmt_study:g} m) par la hauteur "
        f"statique, les pertes et la marge DEMO de {p['margin_pct']:g} % : la marge implicite de "
        "l'étude est plus grande (valeur non ajustée, à confirmer avec le bureau d'études)"
    )
    assert diff_forage is not None
    st = compare_status(diff_forage, p["compare"])
    forage = (
        f" Pompe immergée : HMT {hmt_forage:.1f} m (pertes de la colonne et marge DEMO), écart "
        f"{diff_forage:+.1f} % avec {hmt_study:g} m ({st})"
        + (
            " : la HMT de l'étude pourrait être celle de la pompe immergée, à confirmer."
            if st != "non cohérent"
            else "."
        )
    )
    return head + ". " + " ; ".join(parts) + "." + forage


# --------------------------------------------------------------------------- #
# Study
# --------------------------------------------------------------------------- #


def run(
    project: ProjectData,
    demand_res: dem.DemandResult,
    cfg: Mapping[str, Any] | None = None,
    k: Constants | None = None,
) -> tuple[PumpingResult, list[CalcStep]]:
    """Static lifts, both rising-main variants, power, hours and energy, checks."""
    cfg = load_config("etude_aep") if cfg is None else cfg
    raw = project.raw
    p = cfg["pumping"]
    pp = settings(cfg, project.name)["pumping"]
    k = constants(cfg, raw, project.name) if k is None else k
    src, res, main = raw["source"], raw["reservoir"], raw["rising_main"]
    q_l_s = project.pumping.design_q_l_s
    Q = q_l_s / 1000.0
    hmt_study = raw["pumping"].get("design_hmt_m")
    hmt_study = None if hmt_study is None else float(hmt_study)
    rec = Recorder("M11.PMP", REF)

    z_head = float(src["ground_level_m"])
    H_f = rec(
        "H_forage", SECTION,
        "Hauteur statique de la pompe immergée (niveau dynamique → tête de forage)",
        "H_forage = ND", {"ND": float(src["dynamic_level_depth_m"])}, lambda ND: ND, "m",
        "project.yaml source.dynamic_level_depth_m",
    )  # fmt: skip
    H_s = rec(
        "H_surface", SECTION,
        "Hauteur statique de la pompe de surface (tête de forage → arrivée réservoir)",
        "H_surface = z_arrivee - z_tete",
        {"z_arrivee": float(res["inlet_level_m"]), "z_tete": z_head},
        lambda z_arrivee, z_tete: lift(z_arrivee, z_tete), "m",
        "project.yaml reservoir.inlet_level_m, source.ground_level_m",
    )  # fmt: skip
    H_t = rec(
        "H_total", SECTION, "Hauteur statique totale (niveau dynamique → arrivée réservoir)",
        "H_total = H_forage + H_surface", {"H_forage": H_f, "H_surface": H_s},
        lambda H_forage, H_surface: H_forage + H_surface, "m",
    )  # fmt: skip
    hmt_f = rec(
        "HMT_forage", SECTION, "HMT de la pompe immergée",
        "HMT_forage = (H_forage + dH_col) * (1 + marge / 100)",
        {"H_forage": H_f, "dH_col": p["riser_loss_m"], "marge": p["margin_pct"]},
        lambda H_forage, dH_col, marge: hmt(H_forage, dH_col, marge), "m",
        "etude_aep.pumping.riser_loss_m, margin_pct (DEMO)",
    )  # fmt: skip
    P_f = rec(
        "P_forage", SECTION, "Puissance absorbée de la pompe immergée",
        "P = rho * g * Q * HMT / eta / 1000",
        {"rho": k.rho, "g": k.g, "Q": Q, "HMT": hmt_f, "eta": p["efficiency"]}, power_kw, "kW",
        "etude_aep.pumping.efficiency (DEMO)",
    )  # fmt: skip
    diff_f: float | None = None
    if hmt_study is not None:
        diff_f = rec(
            "ecart_forage", SECTION, "Écart de la HMT de la pompe immergée avec la HMT de l'étude",
            "ecart = (HMT_forage - HMT_etude) / HMT_etude * 100",
            {"HMT_forage": hmt_f, "HMT_etude": hmt_study},
            lambda HMT_forage, HMT_etude: (HMT_forage - HMT_etude) / HMT_etude * 100.0, "%",
            "project.yaml pumping.design_hmt_m ; etude_aep.pumping.compare",
        )  # fmt: skip
        rec.steps[-1] = rec.steps[-1].model_copy(
            update={"note": compare_status(diff_f, p["compare"])}
        )
    steps = list(rec.steps)

    main_length = float(main["length_m"])
    variants: dict[str, VariantResult] = {}
    for key, spec in pp["rising_main_variants"].items():
        v, st = variant(key, spec, Q, H_s, main_length, hmt_study, cfg, k)
        variants[key] = v
        steps += st

    # Checks on the borehole
    rc = Recorder("M11.PMP.CHK", REF)
    q_yield = float(src["proposed_yield_l_s"])
    yield_ok = rc.check(
        "debit_forage", SECTION, "Débit de pompage ≤ débit d'exploitation proposé du forage",
        "Q_p <= Q_exp", q_l_s, q_yield, "L/s", "Q_p", "Q_exp",
        reference="project.yaml pumping.design_q_l_s, source.proposed_yield_l_s",
    )  # fmt: skip
    imm = rc(
        "immersion", SECTION, "Immersion de la pompe sous le niveau dynamique",
        "h_imm = z_calage - ND",
        {"z_calage": float(src["pump_setting_depth_m"]), "ND": float(src["dynamic_level_depth_m"])},
        lambda z_calage, ND: lift(z_calage, ND), "m",
        "project.yaml source.pump_setting_depth_m, dynamic_level_depth_m",
    )  # fmt: skip
    sub_ok = rc.check(
        "immersion_min", SECTION, "Immersion minimale de la pompe", "h_imm >= h_min", imm,
        float(p["min_submergence_m"]), "m", "h_imm", "h_min", sense=">=",
        reference="etude_aep.pumping.min_submergence_m (DEMO)",
    )  # fmt: skip
    for pump, P_val in [("forage", P_f)] + [
        (f"surface.{key}", v.power_kw[p["adopted_method"]]) for key, v in variants.items()
    ]:
        rc.check(
            f"puissance.{pump}", SECTION,
            f"Puissance absorbée ≤ puissance indicative de l'étude (pompe {pump})",
            "P <= P_inst", P_val, float(pp["installed_kw"][pump.split(".")[0]]), "kW",
            "P", "P_inst",
            reference="etude_aep.projects.pumping.installed_kw "
            "(project.yaml pumping.configuration)",
            note=f"Méthode {METHOD_LABEL[p['adopted_method']]}, rendement global DEMO "
            f"{p['efficiency']:g} ; pompes de l'étude indicatives.",
        )  # fmt: skip
    steps += rc.steps

    # Hours of pumping and daily energy (the study's hours and ours)
    rows: list[HoursRow] = []
    rh = Recorder("M11.PMP.H", REF)
    m_ad = p["adopted_method"]
    bases: list[tuple[int, str, str, float, str]] = []
    for y, h in sorted(project.pumping.hours_per_day.items()):
        bases.append((y, "etude", "étude", float(h), f"project.yaml pumping.hours_per_day.{y}"))
    for y, dy in sorted(demand_res.years.items()):
        bases.append((y, "moy", "calcul jour moyen", dy.H_moy_h, f"M11.DEM.{y}.H_moy"))
        bases.append((y, "jmax", "calcul jour de pointe", dy.H_jmax_h, f"M11.DEM.{y}.H_jmax"))
    for y, code, label, hours, ref in bases:
        ok = rh.check(
            f"{code}.{y}", SECTION, f"Durée de pompage {label} {y} ≤ durée maximale",
            "H <= H_max", hours, float(p["max_hours_per_day"]), "h/d", "H", "H_max",
            reference=f"{ref} ; etude_aep.pumping.max_hours_per_day (DEMO)",
        )  # fmt: skip
        energy = {
            key: rh(
                f"{code}.{y}.E.{key}",
                SECTION,
                f"Énergie journalière {label} {y} ({key})",
                "E = (P_forage + P_surface) * H",
                {"P_forage": P_f, "P_surface": v.power_kw[m_ad], "H": hours},
                lambda P_forage, P_surface, H: (P_forage + P_surface) * H,
                "kWh/d",
                ref,
            )  # fmt: skip
            for key, v in variants.items()
        }
        rows.append(HoursRow(year=y, basis=label, hours=hours, ok=ok, energy_kwh_d=energy))
    for y, dy in sorted(demand_res.years.items()):
        rh.check(
            f"volume_forage.{y}", SECTION,
            f"Besoin du jour de pointe {y} ≤ volume exploitable du forage en H_max",
            "Q_jmax <= Q_exp * 3.6 * H_max", dy.Q_jmax_m3_d,
            q_yield * 3.6 * float(p["max_hours_per_day"]), "m3/d", "Q_jmax", "Q_exp * 3.6 * H_max",
            reference=f"M11.DEM.{y}.Q_jmax ; source.proposed_yield_l_s ; max_hours_per_day (DEMO)",
        )  # fmt: skip
    steps += rh.steps

    text = conclusion_text(variants, hmt_study, cfg, hmt_f, diff_f)
    steps.append(_info("HMT_etude.conclusion", "Cohérence de la HMT de l'étude", text))
    notes = [n for n in project.notes if n.key.startswith(("rising_main.", "pumping.", "source."))]
    return PumpingResult(
        name=project.name, q_l_s=q_l_s, q_yield_l_s=q_yield, H_forage_m=H_f, H_surface_m=H_s,
        H_total_m=H_t, hmt_forage_m=hmt_f, power_forage_kw=P_f, variants=variants,
        hmt_study_m=hmt_study, adopted_method=m_ad, hours=rows, yield_ok=yield_ok,
        submergence_ok=sub_ok, conclusion=text, notes=notes,
    ), steps  # fmt: skip


def _info(id: str, title: str, text: str) -> CalcStep:
    """A step without calculation (comparison sentence)."""
    r = Recorder("M11.PMP", REF)
    r.info(id, SECTION, title, text, "project.yaml pumping.design_hmt_m")
    return r.steps[0]


def run_pumping(name: str, data_dir: Path) -> tuple[PumpingResult, list[CalcStep]]:
    """project.yaml of data/real/<name>/ -> pumping (loader steps M11.PRJ.* first). The demand is
    computed for the hours (its steps M11.DEM.* are not repeated here: see run_demand)."""
    cfg = load_config("etude_aep")
    project, s0 = read_project(name, data_dir, cfg)
    demand_res, _ = dem.run(project, cfg)
    res, s1 = run(project, demand_res, cfg)
    return res, s0 + s1
