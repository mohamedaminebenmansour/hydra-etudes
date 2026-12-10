"""Steady state hydraulics of one pipe on its profile (spec_M10 §3).

Velocity, head losses (Colebrook, Swamee-Jain and Hazen-Williams, all recorded), hydraulic grade
line, static and dynamic pressures at every point, checks, and the options when the static
pressure exceeds the PN (higher PN, break-pressure tank, pressure reducer).
Water flows in the direction of increasing PK. Pressures in m of water above the pipe axis; bar =
gamma_w P / 100 with gamma_w of config/materials.yaml. Criteria: config/network_criteria.yaml.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pipes
from hydra_etudes.m10_reseau.pipes import Pipe
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §3"
REF = "spec_M10 §3 ; config/network_criteria.yaml hydraulics"
_EPS = 1e-9  # floating point noise on levels, m


class Scenario(BaseModel):
    """One flow case. H0 = upstream level in service, Hs = highest static level (default H0)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(default="NOM", pattern=r"^[A-Za-z0-9_]+$")
    title: str = "Débit nominal"
    Q_m3_s: float = Field(gt=0)
    H0_m: float
    Hs_m: float | None = None
    delivery_points: tuple[int, ...] = ()  # point numbers; empty = last point
    delivery_open: bool = False  # the pipe ends in an open structure (BC, tank)
    # Rising main (refoulement): pump stopped, check valve closed, the static line stands at the
    # level downstream H0 - dH (below H0). The true highest is the shut-off head of the pump.
    static_downstream: bool = False
    # Rising main: H0_vanne_fermee = r x Hm (pump at zero flow, no curve given), review C4
    shutoff_ratio: float | None = None
    note: str = ""  # origin of H0 and Q, written on every check that uses them


class PointRow(BaseModel):
    point: int
    pk_m: float
    tn_m: float
    z_pipe_m: float  # pipe axis
    H_m: float  # hydraulic grade line
    P_dyn_m: float
    P_stat_m: float
    P_dyn_bar: float
    P_stat_bar: float


class Option(BaseModel):
    """One answer to a static pressure above the PN. Not viable = shown with the reason."""

    kind: Literal["PN", "BC", "RED_P"]
    viable: bool
    text: str
    pk_m: list[float] = []  # PK of the change of class, of each BC, of the reducer
    level_m: list[float] = []  # water level of each BC; lowest and highest head after the reducer
    PN_bar: float | None = None


class Proposal(BaseModel):
    needed: bool  # the static pressure exceeds the limit of the pipe
    PN_required_bar: float | None  # smallest class of the catalogue; None = none is enough
    pk_limit_m: float | None = None  # PK where the static pressure reaches the limit
    options: list[Option] = []
    text: str


class HydraulicsResult(BaseModel):
    scenario: Scenario
    Di_mm: float
    V_m_s: float
    Re: float
    f_colebrook: float
    f_swamee_jain: float
    J_colebrook: float  # m/m
    J_swamee_jain: float
    J_hazen_williams: float
    method: str
    J: float  # adopted method, linear losses only
    singular_ratio: float
    dH_lin_m: float
    dH_sing_m: float
    dH_total_m: float
    P_stat_max_m: float
    P_stat_max_bar: float
    P_stat_max_point: int
    P_dyn_min_m: float
    P_dyn_min_point: int
    P_dyn_end_m: float
    PN_limit_bar: float
    H0_required_m: float  # lowest H0 that respects the minimum pressures at this flow
    H0_allowed_m: float  # highest static level that respects the PN
    ok: bool
    failed: list[str]  # ids of the failed checks
    proposal: Proposal
    points: list[PointRow]
    remarks: list[str]


# --------------------------------------------------------------------------- #
# Formulas
# --------------------------------------------------------------------------- #


def velocity(Q: float, Di: float) -> float:
    """V = 4 Q / (pi Di²) [m/s]."""
    return 4.0 * Q / (math.pi * Di**2)


def reynolds(V: float, Di: float, nu: float) -> float:
    return V * Di / nu


def friction_swamee_jain(
    Re: float, eps: float, Di: float, sj: Mapping[str, float], laminar: Mapping[str, float]
) -> float:
    """Darcy friction factor, explicit (Swamee-Jain 1976); laminar: f = 64 / Re."""
    if Re < laminar["re_max"]:
        return laminar["f_re"] / Re
    return sj["a"] / math.log10(eps / (sj["b"] * Di) + sj["c"] / Re ** sj["d"]) ** 2


def friction_colebrook(
    Re: float, eps: float, Di: float, cb: Mapping[str, float], laminar: Mapping[str, float]
) -> float:
    """Darcy friction factor, Colebrook-White by fixed point iterations; laminar: f = 64 / Re."""
    if Re < laminar["re_max"]:
        return laminar["f_re"] / Re
    x = 8.0  # x = 1 / sqrt(f): start value only, the iteration converges from any usual f
    for _ in range(int(cb["max_iterations"])):
        new = cb["k"] * math.log10(eps / (cb["b"] * Di) + cb["c"] * x / Re)
        if abs(new - x) <= cb["tolerance"] * abs(new):
            return 1.0 / new**2
        x = new
    raise ArithmeticError(f"Colebrook : pas de convergence (Re = {Re:g})")


def gradient_darcy(f: float, Di: float, V: float, g: float) -> float:
    """J = f / Di · V² / (2 g) [m/m]."""
    return f / Di * V**2 / (2.0 * g)


def gradient_hazen_williams(Q: float, C: float, Di: float, hw: Mapping[str, float]) -> float:
    """J = 10.67 Q^1.852 / (C^1.852 Di^4.87) [m/m]."""
    return hw["k"] * Q ** hw["n_q"] / (C ** hw["n_q"] * Di ** hw["n_d"])


def gradient(Q: float, pipe: Pipe, cfg: Mapping[str, Any], hcfg: Mapping[str, Any]) -> float:
    """Linear head loss per metre with the adopted method (config head_loss_method)."""
    method = cfg["head_loss_method"]
    if method == "hazen_williams":
        return gradient_hazen_williams(Q, pipe.hazen_williams_c, pipe.Di_m, hcfg["hazen_williams"])
    V = velocity(Q, pipe.Di_m)
    Re = reynolds(V, pipe.Di_m, hcfg["kinematic_viscosity_m2_s"])
    if method == "colebrook":
        f = friction_colebrook(Re, pipe.roughness_m, pipe.Di_m, cfg["colebrook"], cfg["laminar"])
    elif method == "swamee_jain":
        f = friction_swamee_jain(
            Re, pipe.roughness_m, pipe.Di_m, hcfg["swamee_jain"], cfg["laminar"]
        )
    else:
        raise ValueError(f"head_loss_method inconnu : {method!r}")
    return gradient_darcy(f, pipe.Di_m, V, hcfg["g_m_s2"])


def to_bar(P_m: float, gamma_w: float) -> float:
    """Metres of water -> bar: gamma_w P / 100 (gamma_w in kN/m3)."""
    return gamma_w * P_m / 100.0


def axis_levels(profile: Profile, pipe: Pipe) -> list[float]:
    """Level of the pipe axis at every point ("projet" = axis, or invert: + Di / 2)."""
    up = pipe.Di_m / 2.0 if profile.level_reference == "invert" else 0.0
    return [p.projet_m + up for p in profile.points]


def minimum_pressures(
    profile: Profile, scenario: Scenario, cfg: Mapping[str, Any]
) -> tuple[set[int], float, list[float]]:
    """(delivery points, pressure required there, dynamic pressure required at every point)."""
    numbers = [p.point for p in profile.points]
    unknown = set(scenario.delivery_points) - set(numbers)
    if unknown:
        raise ValueError(f"Points de livraison absents du profil : {sorted(unknown)}")
    delivery = set(scenario.delivery_points) or {numbers[-1]}
    into_open = scenario.delivery_open and not scenario.delivery_points
    service = cfg["pressure_min_open_m" if into_open else "pressure_min_service_m"]
    air = cfg["pressure_min_air_m"]
    return delivery, service, [max(service, air) if n in delivery else air for n in numbers]


# --------------------------------------------------------------------------- #
# Temperature derating of the pressure class (review C3)
# --------------------------------------------------------------------------- #


def temperature_step(rec: Recorder, pipe: Pipe, cfg: Mapping[str, Any]) -> float:
    """f_T of the pipe material at cfg water_temperature_c, recorded as step `f_T`."""
    T = float(cfg["water_temperature_c"])
    f, source = pipes.temperature_factor(pipe.material, T)
    return rec(
        "f_T", SECTION, "Coefficient de déclassement du PN en température",
        "f_T = table(T_eau)", {"T_eau": T}, lambda T_eau: f, "-",
        reference=f"{source} ; config/pipes.yaml temperature_derating ; "
        "project_criteria.yaml water.temperature_c",
        note="PFA = f_T * PN. Valeur DEMO – à confirmer avec le catalogue du fournisseur.",
    )  # fmt: skip


def _shutoff_check(rec: Recorder, rows: Sequence[Any], scn: Scenario, limit: float,
                   gamma_w: float) -> list[str]:  # fmt: skip
    """Pump running against a closed valve downstream (review C4): the head rises to the
    shut-off head H_sh = z_pompe + r * Hm, above the level of the reservoir."""
    from hydra_etudes.m10_reseau import transient

    z0 = rows[0].z_pipe_m
    low = min(rows, key=lambda r: r.z_pipe_m)
    Hm = rec(
        "Hm_pompe", SECTION, "Hauteur manométrique approchée de la pompe", "Hm = H0 - z_pompe",
        {"H0": scn.H0_m, "z_pompe": z0}, lambda H0, z_pompe: H0 - z_pompe, "m",
        note="Pompe au premier point du profil ; aspiration inconnue (à confirmer).",
    )  # fmt: skip
    H_sh = rec(
        "H_vanne_fermee", SECTION, "Charge de la pompe à débit nul (vanne aval fermée)",
        "H_sh = z_pompe + r * Hm", {"z_pompe": z0, "r": scn.shutoff_ratio, "Hm": Hm},
        lambda z_pompe, r, Hm: z_pompe + transient.shutoff_head(Hm, r), "m",
        reference="network_criteria.yaml water_hammer.pump_trip.shutoff_ratio",
        note="r DEMO – à remplacer par la hauteur à débit nul de la courbe de la pompe.",
    )  # fmt: skip
    p_sh = rec(
        "P_vanne_fermee", SECTION, "Pression statique maximale, vanne aval fermée",
        "P_sh = gamma_w * (H_sh - z_min) / 100",
        {"gamma_w": gamma_w, "H_sh": H_sh, "z_min": low.z_pipe_m},
        lambda gamma_w, H_sh, z_min: to_bar(H_sh - z_min, gamma_w), "bar",
        note=f"Point {low.point} (PK {low.pk_m:.2f} m)",
    )  # fmt: skip
    ok = rec.check(
        "check_PN_vanne_fermee", SECTION, "Pompe en marche contre une vanne fermée et PN",
        "P_sh <= PN_lim", p_sh, limit, "bar", "P_sh", "PN_lim",
        note=f"Point {low.point} (PK {low.pk_m:.2f} m) ; {scn.note}".rstrip(" ;"),
    )  # fmt: skip
    if ok:
        return []
    return [
        f"Vanne aval fermée pompe en marche : {p_sh:.2f} bar > {limit:.2f} bar : soupape de "
        "décharge / pressostat haute pression à la station, ou PN supérieur"
    ]


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def run(
    profile: Profile,
    pipe: Pipe,
    scenario: Scenario,
    cfg: Mapping[str, Any] | None = None,
    hcfg: Mapping[str, Any] | None = None,
    gamma_w: float | None = None,
) -> tuple[HydraulicsResult, list[CalcStep]]:
    """One scenario. cfg = network_criteria.hydraulics, hcfg = hydraulics.yaml (constants)."""
    cfg = cfg or load_config("network_criteria")["hydraulics"]
    hcfg = hcfg or load_config("hydraulics")
    if gamma_w is None:
        gamma_w = load_config("materials")["water"]["unit_weight_kn_m3"]
    pts, scn = profile.points, scenario
    delivery, service, p_min = minimum_pressures(profile, scn, cfg)
    rec = Recorder(f"M10.HYD.{scn.id}", REF)
    remarks: list[str] = []
    Di, eps, lam = pipe.Di_m, pipe.roughness_m, cfg["laminar"]
    nu, g = hcfg["kinematic_viscosity_m2_s"], hcfg["g_m_s2"]
    sj, cb, hw = hcfg["swamee_jain"], cfg["colebrook"], hcfg["hazen_williams"]

    # Velocity and gradients --------------------------------------------------
    V = rec(
        "V", SECTION, "Vitesse moyenne", "V = 4 * Q / (pi * Di^2)", {"Q": scn.Q_m3_s, "Di": Di},
        velocity, "m/s", note=scn.note,
    )  # fmt: skip
    rec.check(
        "check_Vmin", SECTION, "Vitesse minimale", "V >= V_min", V, cfg["velocity_min_m_s"], "m/s",
        "V", "V_min", sense=">=", note=scn.note,
    )  # fmt: skip
    rec.check(
        "check_Vmax", SECTION, "Vitesse maximale", "V <= V_max", V, cfg["velocity_max_m_s"], "m/s",
        "V", "V_max", note=scn.note,
    )  # fmt: skip
    Re = rec(
        "Re", SECTION, "Nombre de Reynolds", "Re = V * Di / nu", {"V": V, "Di": Di, "nu": nu},
        reynolds, "-",
    )  # fmt: skip
    regime = ""
    if Re < lam["re_max"]:
        regime = "Régime laminaire : f = 64 / Re"
    elif Re < lam["re_turbulent"]:
        regime = "Régime de transition : coefficient de frottement incertain"
    if regime:
        remarks.append(regime)
    f_sj = rec(
        "f_SJ", SECTION, "Coefficient de frottement (Swamee-Jain)",
        "f_SJ = a / log10(eps / (b * Di) + c / Re^d)^2",
        {"a": sj["a"], "eps": eps, "b": sj["b"], "Di": Di, "c": sj["c"], "Re": Re, "d": sj["d"]},
        lambda a, eps, b, Di, c, Re, d: friction_swamee_jain(
            Re, eps, Di, {"a": a, "b": b, "c": c, "d": d}, lam
        ),
        "-", reference="Swamee-Jain (1976)", note=regime,
    )  # fmt: skip
    f_cw = rec(
        "f_CW", SECTION, "Coefficient de frottement (Colebrook, itératif)",
        "1 / sqrt(f_CW) = k * log10(eps / (b * Di) + c / (Re * sqrt(f_CW)))",
        {"k": cb["k"], "eps": eps, "b": cb["b"], "Di": Di, "c": cb["c"], "Re": Re},
        lambda k, eps, b, Di, c, Re: friction_colebrook(
            Re, eps, Di, {**cb, "k": k, "b": b, "c": c}, lam
        ),
        "-", reference="Colebrook-White (1939)", note=regime,
    )  # fmt: skip
    darcy = "J = f / Di * V^2 / (2 * g)"
    J_sj = rec(
        "J_SJ", SECTION, "Perte de charge unitaire (Darcy-Weisbach, Swamee-Jain)", darcy,
        {"f": f_sj, "Di": Di, "V": V, "g": g}, gradient_darcy, "m/m", reference="Darcy-Weisbach",
    )  # fmt: skip
    J_cw = rec(
        "J_CW", SECTION, "Perte de charge unitaire (Darcy-Weisbach, Colebrook)", darcy,
        {"f": f_cw, "Di": Di, "V": V, "g": g}, gradient_darcy, "m/m", reference="Darcy-Weisbach",
    )  # fmt: skip
    J_hw = rec(
        "J_HW", SECTION, "Perte de charge unitaire (Hazen-Williams)",
        "J = k * Q^n_q / (C^n_q * Di^n_d)",
        {"k": hw["k"], "Q": scn.Q_m3_s, "n_q": hw["n_q"], "C": pipe.hazen_williams_c, "Di": Di,
         "n_d": hw["n_d"]},
        lambda k, Q, n_q, C, Di, n_d: gradient_hazen_williams(
            Q, C, Di, {"k": k, "n_q": n_q, "n_d": n_d}
        ),
        "m/m", reference="Hazen-Williams",
    )  # fmt: skip
    method = cfg["head_loss_method"]
    adopted = {"colebrook": ("J_CW", J_cw), "swamee_jain": ("J_SJ", J_sj),
               "hazen_williams": ("J_HW", J_hw)}  # fmt: skip
    if method not in adopted:
        raise ValueError(f"head_loss_method inconnu : {method!r}")
    symbol, j_value = adopted[method]
    J = rec(
        "J", SECTION, "Perte de charge unitaire retenue", f"J = {symbol}", {symbol: j_value},
        lambda **v: v[symbol], "m/m", note=f"Formule retenue : {method}",
    )  # fmt: skip
    s = rec(
        "s", SECTION, "Pertes singulières, part des pertes linéaires", "s = pct / 100",
        {"pct": cfg["singular_pct"]}, lambda pct: pct / 100.0, "-",
        note="Valeur forfaitaire DEMO, à confirmer par la liste des pièces",
    )  # fmt: skip
    dh_lin = rec(
        "dH_lin", SECTION, "Perte de charge linéaire totale", "dH_lin = J * L",
        {"J": J, "L": pts[-1].pk_m - pts[0].pk_m}, lambda J, L: J * L, "m",
    )  # fmt: skip
    dh_sing = rec(
        "dH_sing", SECTION, "Pertes de charge singulières", "dH_sing = s * dH_lin",
        {"s": s, "dH_lin": dh_lin}, lambda s, dH_lin: s * dH_lin, "m",
    )  # fmt: skip
    dh = rec(
        "dH", SECTION, "Perte de charge totale", "dH = dH_lin + dH_sing",
        {"dH_lin": dh_lin, "dH_sing": dh_sing}, lambda dH_lin, dH_sing: dH_lin + dH_sing, "m",
    )  # fmt: skip
    if scn.static_downstream and scn.Hs_m is None:
        Hs = rec(
            "Hs", SECTION, "Ligne statique du refoulement (niveau aval, pompe arrêtée)",
            "Hs = H0 - dH", {"H0": scn.H0_m, "dH": dh}, lambda H0, dH: H0 - dH, "m",
            note="Le vrai maximum est la hauteur à débit nul de la pompe (courbe à fournir). "
            + scn.note,
        )  # fmt: skip
    else:
        Hs = rec(
            "Hs", SECTION, "Ligne statique (débit nul)", "Hs = max(H0, Hs_max)",
            {"H0": scn.H0_m, "Hs_max": scn.H0_m if scn.Hs_m is None else scn.Hs_m},
            lambda H0, Hs_max: max(H0, Hs_max), "m", note=scn.note,
        )  # fmt: skip

    # Grade line and pressures at every point -----------------------------------
    z = axis_levels(profile, pipe)
    Jt, pk0 = J * (1.0 + s), pts[0].pk_m
    rows = []
    for p, zp in zip(pts, z, strict=True):
        where = f"Point {p.point} (PK {p.pk_m:.2f} m)"
        h = rec(
            f"H.P{p.point}", SECTION, f"Cote piézométrique, point {p.point}",
            "H = H0 - J * (1 + s) * (PK - PK_0)",
            {"H0": scn.H0_m, "J": J, "s": s, "PK": p.pk_m, "PK_0": pk0},
            lambda H0, J, s, PK, PK_0: H0 - J * (1 + s) * (PK - PK_0), "m", note=where,
        )  # fmt: skip
        pd = rec(
            f"P_dyn.P{p.point}", SECTION, f"Pression dynamique, point {p.point}",
            "P_dyn = H - z", {"H": h, "z": zp}, lambda H, z: H - z, "m", note=where,
        )  # fmt: skip
        ps = rec(
            f"P_stat.P{p.point}", SECTION, f"Pression statique, point {p.point}",
            "P_stat = Hs - z", {"Hs": Hs, "z": zp}, lambda Hs, z: Hs - z, "m", note=where,
        )  # fmt: skip
        rows.append(PointRow(
            point=p.point, pk_m=p.pk_m, tn_m=p.tn_m, z_pipe_m=zp, H_m=h, P_dyn_m=pd, P_stat_m=ps,
            P_dyn_bar=to_bar(pd, gamma_w), P_stat_bar=to_bar(ps, gamma_w),
        ))  # fmt: skip

    # Governing points and checks -------------------------------------------------
    def governing(r: PointRow) -> str:
        text = f"Point déterminant : {r.point} (PK {r.pk_m:.2f} m, axe {r.z_pipe_m:.2f} m NGT)"
        return f"{text}. {scn.note}" if scn.note else text

    top = max(rows, key=lambda r: r.P_stat_m)
    low = min(rows, key=lambda r: r.P_dyn_m)
    ps_max = rec(
        "P_stat_max", SECTION, "Pression statique maximale", "P_stat_max = max(P_stat)", {},
        lambda: top.P_stat_m, "m", note=governing(top),
    )  # fmt: skip
    ps_bar = rec(
        "P_stat_max_bar", SECTION, "Pression statique maximale en bar",
        "P = gamma_w * P_stat_max / 100", {"gamma_w": gamma_w, "P_stat_max": ps_max},
        lambda gamma_w, P_stat_max: to_bar(P_stat_max, gamma_w), "bar",
    )  # fmt: skip
    f_T = temperature_step(rec, pipe, cfg)
    limit = rec(
        "PN_lim", SECTION, "Pression statique admissible", "PN_lim = f_T * PN * (1 - m / 100)",
        {"f_T": f_T, "PN": pipe.PN_bar, "m": cfg["static_margin_pct"]},
        lambda f_T, PN, m: f_T * PN * (1.0 - m / 100.0), "bar",
        note=f"{pipe.designation} ; PFA = f_T * PN (eau à {cfg['water_temperature_c']:g} °C)",
    )  # fmt: skip
    rec.check(
        "check_PN", SECTION, "Pression statique et classe du tube", "P_stat_max <= PN_lim",
        ps_bar, limit, "bar", "P_stat_max", "PN_lim", note=governing(top),
    )  # fmt: skip
    if scn.shutoff_ratio is not None:
        remarks += _shutoff_check(rec, rows, scn, limit, gamma_w)
    pd_min = rec(
        "P_dyn_min", SECTION, "Pression dynamique minimale", "P_dyn_min = min(P_dyn)", {},
        lambda: low.P_dyn_m, "m", note=governing(low),
    )  # fmt: skip
    rec.check(
        "check_P_air", SECTION, "Pas de dépression sur le tracé (points hauts)",
        "P_dyn_min >= P_min", pd_min, cfg["pressure_min_air_m"], "m", "P_dyn_min", "P_min",
        sense=">=", note=governing(low),
    )  # fmt: skip
    into_open = scn.delivery_open and not scn.delivery_points
    for r in rows:
        if r.point in delivery:
            rec.check(
                f"check_P_service.P{r.point}", SECTION,
                f"Pression de service au point de livraison {r.point}", "P_dyn >= P_service",
                r.P_dyn_m, service, "m", "P_dyn", "P_service", sense=">=",
                note=("Arrivée dans un ouvrage à l'air libre. " if into_open else "")
                + governing(r),
            )  # fmt: skip
    i = max(range(len(rows)), key=lambda k: p_min[k] - rows[k].P_dyn_m)
    h0_req = rec(
        "H0_requis", SECTION, "Cote piézométrique amont minimale nécessaire",
        "H0_requis = max(z + P_min + dH_PK)",
        {"z": z[i], "P_min": p_min[i], "dH_PK": scn.H0_m - rows[i].H_m},
        lambda z, P_min, dH_PK: z + P_min + dH_PK, "m",
        note=f"Point {rows[i].point} (PK {rows[i].pk_m:.2f} m). Pour ce débit ; ne dépend pas de "
        "la cote H0 retenue",
    )  # fmt: skip
    h0_max = rec(
        "H0_max", SECTION, "Cote statique maximale compatible avec le PN",
        "H0_max = z_min + 100 * PN_lim / gamma_w",
        {"z_min": min(z), "PN_lim": limit, "gamma_w": gamma_w},
        lambda z_min, PN_lim, gamma_w: z_min + 100.0 * PN_lim / gamma_w, "m",
    )  # fmt: skip

    h0_range = (
        f"Pressions respectées pour H0 entre {h0_req:.2f} et {h0_max:.2f} m NGT, à ce débit"
        if h0_req <= h0_max
        else "Aucune cote H0 ne respecte à la fois les pressions minimales et le PN, à ce débit"
    )
    rec.info("H0_plage", SECTION, "Plage admissible de la cote piézométrique amont", h0_range)
    remarks.append(h0_range)

    line = Line(
        pk=[p.pk_m for p in pts], z=z, tn=[p.tn_m for p in pts], p_min=p_min,
        limit_m=100.0 * limit / gamma_w,
    )  # fmt: skip
    proposal = _propose(rec, line, pipe, scn, Hs, Jt, ps_bar, limit, gamma_w, cfg, hcfg)
    failed = [c.id for c in rec.steps if c.check is not None and not c.check.ok]
    result = HydraulicsResult(
        scenario=scn, Di_mm=pipe.Di_mm, V_m_s=V, Re=Re, f_colebrook=f_cw, f_swamee_jain=f_sj,
        J_colebrook=J_cw, J_swamee_jain=J_sj, J_hazen_williams=J_hw, method=method, J=J,
        singular_ratio=s, dH_lin_m=dh_lin, dH_sing_m=dh_sing, dH_total_m=dh, P_stat_max_m=ps_max,
        P_stat_max_bar=ps_bar, P_stat_max_point=top.point, P_dyn_min_m=pd_min,
        P_dyn_min_point=low.point, P_dyn_end_m=rows[-1].P_dyn_m, PN_limit_bar=limit,
        H0_required_m=h0_req, H0_allowed_m=h0_max, ok=not failed, failed=failed,
        proposal=proposal, points=rows, remarks=remarks,
    )  # fmt: skip
    return result, rec.steps


# --------------------------------------------------------------------------- #
# Static pressure above the PN: options (spec_M10 §3.8)
# --------------------------------------------------------------------------- #


class Line(BaseModel):
    """Pipe line and limits; levels between two surveyed points are interpolated."""

    pk: list[float]
    z: list[float]  # pipe axis
    tn: list[float]
    p_min: list[float]  # required dynamic pressure at each point
    limit_m: float  # allowed static pressure

    def at(self, values: Sequence[float], pk: float) -> float:
        for k in range(1, len(self.pk)):
            a, b = self.pk[k - 1], self.pk[k]
            if pk <= b:
                return values[k - 1] + (values[k] - values[k - 1]) * (pk - a) / (b - a)
        return values[-1]

    def static_limit(self, pk: float, Hs: float) -> float | None:
        """First PK from `pk` where the static pressure reaches the limit (None: nowhere)."""
        z_lim = Hs - self.limit_m  # below this level the pressure is too high
        a, za = pk, self.at(self.z, pk)
        if za < z_lim - _EPS:
            return pk
        for b, zb in zip(self.pk, self.z, strict=True):
            if b <= pk:
                continue
            if zb < z_lim - _EPS:
                return a + max(za - z_lim, 0.0) / (za - zb) * (b - a)
            a, za = b, zb
        return None

    def dynamic_ok(self, pk: float, H: float, J: float, end: float = math.inf) -> bool:
        """Minimum pressures respected at the surveyed points of [pk, end], with H at pk."""
        return all(
            H - J * (b - pk) - zb >= pm - _EPS
            for b, zb, pm in zip(self.pk, self.z, self.p_min, strict=True)
            if pk <= b <= end
        )


def place_bc(
    line: Line, H0: float, Hs: float, J: float, water_m: float
) -> list[tuple[float, float]] | None:
    """Break-pressure tanks (PK, water level = ground + water_m) that respect every limit.

    Each BC is put at the PK where the static pressure reaches the limit or, if the pipe cannot
    work from there, at the nearest surveyed point upstream that works. None = no solution.
    """
    dead: set[float] = set()  # PK of a BC from which nothing works

    def solve(pk: float, H: float, stat: float, first: bool) -> list[tuple[float, float]] | None:
        x_lim = line.static_limit(pk, stat)
        if x_lim is None:
            return [] if line.dynamic_ok(pk, H, J) else None
        for x in (x_lim, *(b for b in reversed(line.pk) if b < x_lim)):
            if x < pk or (x == pk and not first):
                break
            level = line.at(line.tn, x) + water_m
            arrives = H - J * (x - pk) >= level
            if x in dead or not arrives or not line.dynamic_ok(pk, H, J, x):
                continue
            rest = solve(x, level, level, False)
            if rest is not None:
                return [(x, level), *rest]
            dead.add(x)
        return None

    return solve(line.pk[0], H0, Hs, True)


def _propose(
    rec: Recorder, line: Line, pipe: Pipe, scn: Scenario, Hs: float, Jt: float, ps_bar: float,
    limit_bar: float, gamma_w: float, cfg: Mapping[str, Any], hcfg: Mapping[str, Any],
) -> Proposal:  # fmt: skip
    """Required PN and, if the PN is exceeded, the options with their viability."""
    margin = 1.0 - cfg["static_margin_pct"] / 100.0
    margin *= pipes.temperature_factor(pipe.material, cfg["water_temperature_c"])[0]
    classes = sorted(
        (p for p in pipes.catalogue() if p.DE_mm == pipe.DE_mm and p.material == pipe.material),
        key=lambda p: p.PN_bar,
    )
    enough = next((p for p in classes if p.PN_bar * margin >= ps_bar), None)
    pn_req = enough.PN_bar if enough else None
    highest = max((p.PN_bar for p in classes), default=pipe.PN_bar)
    rec(
        "PN_requis", SECTION, "Classe de pression minimale (statique)",
        "PN_requis = plus petit PN du catalogue avec f_T * PN * (1 - m / 100) >= P_stat_max",
        {"m": cfg["static_margin_pct"], "P_stat_max": ps_bar},
        lambda m, P_stat_max: f"> PN {highest:g}" if pn_req is None else pn_req, "bar",
        note="Avant vérification au coup de bélier (spec §6)",
    )  # fmt: skip
    basis = f" [{scn.note}]" if scn.note else ""
    x = line.static_limit(line.pk[0], Hs)
    if x is None:
        text = f"PN {pipe.PN_bar:g} suffisant en statique : ni changement de classe, ni BC"
        if pn_req is not None and pn_req < pipe.PN_bar:
            text += f" (PN {pn_req:g} suffirait, avant coup de bélier)"
        text += basis
        rec.info("PROP", SECTION, "Proposition PN / BC", text)
        return Proposal(needed=False, PN_required_bar=pn_req, text=text)

    rec(
        "PK_lim", SECTION, "PK où la pression statique atteint la limite",
        "z(PK_lim) = Hs - 100 * PN_lim / gamma_w",
        {"Hs": Hs, "PN_lim": limit_bar, "gamma_w": gamma_w}, lambda Hs, PN_lim, gamma_w: x, "m",
        note=f"Axe à {Hs - line.limit_m:.2f} m NGT" if x > line.pk[0]
        else "Limite dépassée dès l'origine",
    )  # fmt: skip
    H_x = rec(
        "H_PK_lim", SECTION, "Cote piézométrique à PK_lim", "H = H0 - J_t * (PK_lim - PK_0)",
        {"H0": scn.H0_m, "J_t": Jt, "PK_lim": x, "PK_0": line.pk[0]},
        lambda H0, J_t, PK_lim, PK_0: H0 - J_t * (PK_lim - PK_0), "m",
        note="J_t : pertes singulières comprises",
    )  # fmt: skip
    upstream_ok = line.dynamic_ok(line.pk[0], scn.H0_m, Jt, x)
    options = []

    # 1. Higher class from PK_lim, with the head loss of its smaller internal diameter
    if enough is None:
        options.append(Option(
            kind="PN", viable=False, text=f"Classe supérieure insuffisante : PN {highest:g} est "
            f"la plus haute du catalogue, P_stat = {ps_bar:.2f} bar",
        ))  # fmt: skip
    else:
        J2 = rec(
            "PN_J", SECTION, f"Perte de charge unitaire du tronçon en PN {enough.PN_bar:g}",
            "J_2 = J(Q, Di_2) * (1 + s)",
            {"Q": scn.Q_m3_s, "Di_2": enough.Di_m, "s": cfg["singular_pct"] / 100.0},
            lambda Q, Di_2, s: gradient(Q, enough, cfg, hcfg) * (1.0 + s), "m/m",
            note=enough.designation,
        )  # fmt: skip
        end = rec(
            "PN_P_dyn_fin", SECTION, "Pression dynamique à l'extrémité avec ce tronçon",
            "P_dyn = H_PK_lim - J_2 * (PK_fin - PK_lim) - z_fin",
            {"H_PK_lim": H_x, "J_2": J2, "PK_fin": line.pk[-1], "PK_lim": x, "z_fin": line.z[-1]},
            lambda H_PK_lim, J_2, PK_fin, PK_lim, z_fin: H_PK_lim - J_2 * (PK_fin - PK_lim) - z_fin,
            "m",
        )  # fmt: skip
        ok = upstream_ok and line.dynamic_ok(x, H_x, J2)
        text = (f"PN {enough.PN_bar:g} à partir du PK {x:.0f} m "
                f"(pression dynamique à l'extrémité : {end:.2f} m)")  # fmt: skip
        options.append(Option(
            kind="PN", viable=ok, pk_m=[x], PN_bar=enough.PN_bar, text=text if ok else f"{text} : "
            "les pressions dynamiques minimales ne sont pas respectées sur tout le tracé",
        ))  # fmt: skip

    # 2. Break-pressure tanks
    water = cfg["bc_water_above_ground_m"]
    tanks = place_bc(line, scn.H0_m, Hs, Jt, water)
    if tanks is None:
        options.append(Option(
            kind="BC", viable=False, text="BC : aucune position ne respecte à la fois le PN et les "
            "pressions dynamiques minimales",
        ))  # fmt: skip
    else:
        levels = [
            rec(
                f"BC.{n}", SECTION, f"Plan d'eau du BC {n} proposé", "H_BC = z_TN + h_eau",
                {"z_TN": line.at(line.tn, pk), "h_eau": water},
                lambda z_TN, h_eau: z_TN + h_eau, "m", note=f"PK {pk:.2f} m",
            )
            for n, (pk, _) in enumerate(tanks, 1)
        ]  # fmt: skip
        where = ", ".join(f"PK {pk:.0f} m (plan d'eau {h:.2f} m NGT)" for pk, h in tanks)
        options.append(Option(
            kind="BC", viable=True, text=f"{len(tanks)} BC : {where}", pk_m=[pk for pk, _ in tanks],
            level_m=levels,
        ))  # fmt: skip

    # 3. Pressure reducer at PK_lim: range of the head just after it
    below = [(x, line.at(line.z, x), cfg["pressure_min_air_m"])]
    below += [q for q in zip(line.pk, line.z, line.p_min, strict=True) if q[0] >= x]
    pk_g, z_g, pm_g = max(below, key=lambda q: q[1] + q[2] + Jt * (q[0] - x))
    lo = rec(
        "RED.H_min", SECTION, "Cote aval minimale d'un réducteur de pression à PK_lim",
        "H_min = max(z + P_min + J_t * (PK - PK_lim))",
        {"z": z_g, "P_min": pm_g, "J_t": Jt, "PK": pk_g, "PK_lim": x},
        lambda z, P_min, J_t, PK, PK_lim: z + P_min + J_t * (PK - PK_lim), "m",
    )  # fmt: skip
    hi = rec(
        "RED.H_max", SECTION, "Cote aval maximale d'un réducteur de pression à PK_lim",
        "H_max = min(z_min_aval + 100 * PN_lim / gamma_w, H_PK_lim)",
        {"z_min_aval": min(q[1] for q in below), "PN_lim": limit_bar, "gamma_w": gamma_w,
         "H_PK_lim": H_x},
        lambda z_min_aval, PN_lim, gamma_w, H_PK_lim: min(
            z_min_aval + 100.0 * PN_lim / gamma_w, H_PK_lim
        ), "m",
    )  # fmt: skip
    ok = upstream_ok and lo <= hi
    options.append(Option(
        kind="RED_P", viable=ok, pk_m=[x], level_m=[lo, hi],
        text=f"réducteur de pression au PK {x:.0f} m, cote aval réglée entre {lo:.2f} et "
        f"{hi:.2f} m NGT" if ok else f"Réducteur de pression au PK {x:.0f} m : aucun réglage ne "
        "respecte à la fois le PN et les pressions dynamiques minimales",
    ))  # fmt: skip

    good = [o.text for o in options if o.viable]
    text = f"PN {pipe.PN_bar:g} dépassé en statique à partir du PK {x:.0f} m. " + (
        "Au choix de l'ingénieur : " + " ; ou ".join(good)
        if good
        else "Aucune option simple ne convient : revoir H0, le DE ou le tracé"
    )
    text += basis
    rec.info("PROP", SECTION, "Proposition PN / BC", text)
    for o in options:
        if not o.viable:
            rec.info(f"PROP.{o.kind}", SECTION, "Option écartée", o.text)
    return Proposal(
        needed=True, PN_required_bar=pn_req, pk_limit_m=x, options=options, text=text
    )
