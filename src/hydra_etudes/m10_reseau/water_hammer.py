"""Water hammer of one pipe, analytical (spec_M10 §6): celerity, Joukowsky, Michaud, verdict per PN.

The surge dH is applied to the whole pipe (safe side): highest pressure P_stat + dH, lowest
pressure P_dyn - dH. Every class (PN) of the catalogue with the same DE is computed with its own
wall, velocity and celerity; only the class of the pipe carries the checks, the others are
compared. Criteria: config/network_criteria.yaml water_hammer. No transient simulation.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics, pipes, transient
from hydra_etudes.m10_reseau.hydraulics import HydraulicsResult, to_bar
from hydra_etudes.m10_reseau.pipes import Pipe
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §6"
REF = "spec_M10 §6 ; config/network_criteria.yaml water_hammer"


class ClassVerdict(BaseModel):
    """One class of the catalogue against the static pressure and the water hammer."""

    PN_bar: float
    series: str
    adopted: bool  # class of the pipe under study
    Di_mm: float
    V_m_s: float
    celerity_m_s: float
    dH_joukowsky_m: float
    T_critical_s: float  # 2 L / a: below, the closure is rapid
    dH_m: float  # retained surge, for the closure time T
    P_stat_max_bar: float
    P_max_bar: float
    limit_bar: float  # k_surge PN
    ratio_PN: float  # P_max / PN
    P_dyn_min_m: float
    P_min_m: float
    static_ok: bool  # P_stat <= PN
    surge_ok: bool  # P_stat + dH <= k_surge PN
    cavitation_ok: bool
    ok: bool
    ok_reference: bool  # same verdict with the celerity often used in Tunisian studies
    text: str


class SurgeRow(BaseModel):
    """Envelope at one surveyed point (pipe under study)."""

    point: int
    pk_m: float
    P_max_m: float
    P_min_m: float


class WaterHammerResult(BaseModel):
    scenario_id: str
    L_m: float
    closure_time_s: float
    rapid: bool  # T <= 2 L / a
    celerity_m_s: float
    celerity_reference_m_s: float
    dH_joukowsky_m: float
    dH_reference_m: float  # Joukowsky with the reference celerity
    T_critical_s: float
    dH_m: float  # retained
    P_max_m: float
    P_max_bar: float
    P_max_point: int
    P_min_m: float
    P_min_point: int
    cavitation_limit_m: float
    dH_allowed_m: float  # largest surge that respects both limits (<= 0: none)
    # Shortest closure that respects both limits; 0 = even an instantaneous closure does;
    # None = no closure time is enough (the pressures fail without any surge)
    T_min_s: float | None
    classes: list[ClassVerdict]  # by increasing PN
    PN_required_bar: float | None  # smallest class with P_stat and P_stat + dH accepted
    ok: bool
    failed: list[str]
    points: list[SurgeRow]
    text: str
    remarks: list[str]
    case: str = "fermeture de vanne"  # or "disjonction de pompe" (refoulement)
    screening: bool = False  # pump trip: screening only, transient study required (C2)
    envelope: str = "uniform"  # uniform | pump_trip_linear (C1)
    high_points_failed: list[int] = []  # local high points with P_min < P_cav (C1)


PUMP_TRIP = "disjonction de pompe"
PROTECTION = (
    "protection anti-bélier (réservoir anti-bélier à la station, à dimensionner par étude "
    "transitoire)"
)


# --------------------------------------------------------------------------- #
# Formulas
# --------------------------------------------------------------------------- #


def celerity(K: float, rho: float, E: float, Di: float, e: float) -> float:
    """a = sqrt((K / rho) / (1 + K / E * Di / e)) [m/s]; K, E in Pa, Di and e in the same unit."""
    return math.sqrt((K / rho) / (1.0 + K / E * Di / e))


def joukowsky(a: float, dV: float, g: float) -> float:
    """Rapid closure: dH = a dV / g [m]."""
    return a * dV / g


def critical_time(L: float, a: float) -> float:
    """Return time of the wave 2 L / a [s]."""
    return 2.0 * L / a


def michaud(L: float, V: float, g: float, T: float) -> float:
    """Slow linear closure (T > 2 L / a): dH = 2 L V / (g T) [m]."""
    return 2.0 * L * V / (g * T)


def surge(L: float, V: float, a: float, g: float, T: float) -> float:
    """Joukowsky up to the critical time, Michaud beyond (equal at T = 2 L / a)."""
    return joukowsky(a, V, g) if T <= critical_time(L, a) else michaud(L, V, g, T)


def atmospheric_pressure(z: float, p0: float, c: float, n: float) -> float:
    """Standard atmosphere [kPa] at the level z [m]."""
    return p0 * (1.0 - c * z) ** n


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def run(
    profile: Profile,
    pipe: Pipe,
    hyd: HydraulicsResult,
    *,
    closure_time_s: float | None = None,
    closure_note: str = "",
    upstream_open: bool | None = None,
    kind: str = "",
    cfg: Mapping[str, Any] | None = None,
    hyd_cfg: Mapping[str, Any] | None = None,
    hcfg: Mapping[str, Any] | None = None,
    gamma_w: float | None = None,
    elastic_modulus_mpa: float | None = None,
) -> tuple[WaterHammerResult, list[CalcStep]]:
    """Water hammer of one scenario, after `hydraulics.run` on the same profile and pipe.

    upstream_open: the pipe starts at an open water surface, where the wave is reflected
    (None = not known). hyd_cfg, hcfg: same configs as `hydraulics.run`.
    kind "refoulement": the case is the pump trip; T = stop time of the pump (not adjustable):
    no minimum closure time is given, a failed check calls for an anti-surge protection.
    """
    pumped = kind == "refoulement"
    cfg = cfg or load_config("network_criteria")["water_hammer"]
    hyd_cfg = hyd_cfg or load_config("network_criteria")["hydraulics"]
    hcfg = hcfg or load_config("hydraulics")
    if gamma_w is None:
        gamma_w = load_config("materials")["water"]["unit_weight_kn_m3"]
    if elastic_modulus_mpa is None:
        elastic_modulus_mpa = load_config("pipes")["materials"][pipe.material][
            "elastic_modulus_mpa"
        ]
    if closure_time_s is None and not pumped:
        closure_time_s = cfg["closure_time_s"]
        closure_note = "Valeur DEMO – à confirmer"
    if closure_time_s is not None and closure_time_s < 0:
        raise ValueError(f"Temps de fermeture négatif : {closure_time_s:g} s")
    scn, g, K, rho = hyd.scenario, hcfg["g_m_s2"], cfg["water_bulk_modulus_pa"], \
        cfg["water_density_kg_m3"]  # fmt: skip
    a_ref, k = cfg["celerity_reference_m_s"], cfg["k_surge"]
    E = elastic_modulus_mpa * 1e6
    rec = Recorder(f"M10.WH.{scn.id}", REF)
    basis = f". {scn.note}" if scn.note else ""
    pk = [p.pk_m for p in profile.points]
    trip = cfg["pump_trip"]
    shape = trip["envelope"] if pumped else "uniform"

    L = rec(
        "L", SECTION, "Longueur de la conduite", "L = PK_fin - PK_debut",
        {"PK_fin": pk[-1], "PK_debut": pk[0]}, lambda PK_fin, PK_debut: PK_fin - PK_debut, "m",
    )  # fmt: skip
    if pumped:
        T = _pump_stop_time(rec, profile, pipe, scn, L, g, trip, closure_time_s, closure_note)
    else:
        T = closure_time_s
        rec(
            "T", SECTION, "Temps de fermeture", "T = valeur retenue", {}, lambda: T, "s",
            note=". ".join(t for t in (closure_note, "Fermeture instantanée (cas le plus "
                                       "défavorable)" if T == 0 else "") if t),
        )  # fmt: skip
    f_T = hydraulics.temperature_step(rec, pipe, hyd_cfg)  # same material for every class
    atm = cfg["atmosphere"]
    z_top = max(hydraulics.axis_levels(profile, pipe))
    p_atm = rec(
        "p_atm", SECTION, "Pression atmosphérique au point le plus haut",
        "p_atm = p0 * (1 - c * z)^n",
        {"p0": atm["p0_kpa"], "c": atm["c_per_m"], "z": z_top, "n": atm["n"]},
        lambda p0, c, z, n: atmospheric_pressure(z, p0, c, n), "kPa",
        reference="ISO 2533 (atmosphère type)",
    )  # fmt: skip
    P_lim = rec(
        "P_cav", SECTION, "Pression minimale admissible (cavitation, rupture de veine)",
        "P_cav = (p_v - p_atm) / gamma_w + m_cav",
        {"p_v": cfg["vapour_pressure_kpa"], "p_atm": p_atm, "gamma_w": gamma_w,
         "m_cav": cfg["cavitation_margin_m"]},
        lambda p_v, p_atm, gamma_w, m_cav: (p_v - p_atm) / gamma_w + m_cav, "m",
        note="Pression relative. Marge DEMO – à confirmer",
    )  # fmt: skip

    def one_class(p: Pipe, adopted: bool) -> ClassVerdict:
        """Own velocity, head loss, celerity and surge of one class (same flow)."""
        pre, name = f"PN{p.PN_bar:g}", f"PN {p.PN_bar:g}"
        V = rec(
            f"{pre}.V", SECTION, f"Vitesse arrêtée, {name}", "V = 4 * Q / (pi * Di^2)",
            {"Q": scn.Q_m3_s, "Di": p.Di_m}, hydraulics.velocity, "m/s", note=p.designation,
        )  # fmt: skip
        a = rec(
            f"{pre}.a", SECTION, f"Célérité de l'onde, {name}",
            "a = sqrt((K / rho) / (1 + K / E * Di / e))",
            {"K": K, "rho": rho, "E": E, "Di": p.Di_mm, "e": p.e_mm}, celerity, "m/s",
            note=f"E = {elastic_modulus_mpa:g} MPa, module à court terme DEMO – à confirmer",
        )  # fmt: skip
        dh_j = rec(
            f"{pre}.dH_J", SECTION, f"Surpression de fermeture rapide (Joukowsky), {name}",
            "dH_J = a * V / g", {"a": a, "V": V, "g": g}, lambda a, V, g: joukowsky(a, V, g), "m",
            reference="Joukowsky",
        )  # fmt: skip
        rec(
            f"{pre}.dH_ref", SECTION, f"Même calcul avec la célérité usuelle, {name}",
            "dH_ref = a_ref * V / g", {"a_ref": a_ref, "V": V, "g": g},
            lambda a_ref, V, g: joukowsky(a_ref, V, g), "m",
            note="Célérité souvent prise en Tunisie (TUNISIE_CONTEXTE §3) : pour comparaison",
        )  # fmt: skip
        Tc = rec(
            f"{pre}.T_c", SECTION, f"Temps critique (aller-retour de l'onde), {name}",
            "T_c = 2 * L / a", {"L": L, "a": a}, critical_time, "s",
        )  # fmt: skip
        if Tc >= T:
            dh = rec(
                f"{pre}.dH", SECTION, f"Surpression retenue, {name}", "dH = dH_J", {"dH_J": dh_j},
                lambda dH_J: dH_J, "m", note="Fermeture rapide : T <= T_c",
            )  # fmt: skip
        else:
            dh = rec(
                f"{pre}.dH", SECTION, f"Surpression retenue, {name}", "dH = 2 * L * V / (g * T)",
                {"L": L, "V": V, "g": g, "T": T}, michaud, "m", reference="Michaud",
                note="Fermeture lente et linéaire : T > T_c",
            )  # fmt: skip
        z = hydraulics.axis_levels(profile, p)
        Hs = max(scn.H0_m, scn.H0_m if scn.Hs_m is None else scn.Hs_m)
        ps = rec(
            f"{pre}.P_stat", SECTION, f"Pression statique maximale, {name}",
            "P_stat = gamma_w * (Hs - z_min) / 100",
            {"gamma_w": gamma_w, "Hs": Hs, "z_min": min(z)},
            lambda gamma_w, Hs, z_min: to_bar(Hs - z_min, gamma_w), "bar",
        )  # fmt: skip
        env = transient.envelope(shape, L, a, T, dh)
        x = [q - pk[0] for q in pk]
        j_up = max(range(len(z)), key=lambda n: Hs - z[n] + env(x[n]))
        if shape == "uniform":
            pmax = rec(
                f"{pre}.P_max", SECTION, f"Pression maximale avec coup de bélier, {name}",
                "P_max = P_stat + gamma_w * dH / 100",
                {"P_stat": ps, "gamma_w": gamma_w, "dH": dh},
                lambda P_stat, gamma_w, dH: P_stat + to_bar(dH, gamma_w), "bar",
            )  # fmt: skip
        else:
            pmax = rec(
                f"{pre}.P_max", SECTION, f"Pression maximale avec coup de bélier, {name}",
                "P_max = max(gamma_w * (Hs - z + dH(x)) / 100)",
                {"gamma_w": gamma_w, "Hs": Hs, "z": z[j_up], "dH_x": env(x[j_up])},
                lambda gamma_w, Hs, z, dH_x: to_bar(Hs - z + dH_x, gamma_w), "bar",
                note=f"Enveloppe {shape} ; point déterminant {profile.points[j_up].point} "
                f"(x = {x[j_up]:.0f} m de la pompe)",
            )  # fmt: skip
        limit = rec(
            f"{pre}.P_adm", SECTION, f"Pression admissible en régime transitoire, {name}",
            "P_adm = k * f_T * PN", {"k": k, "f_T": f_T, "PN": p.PN_bar},
            lambda k, f_T, PN: k * f_T * PN, "bar",
            note="k DEMO – à confirmer par l'ingénieur ; f_T : déclassement en température",
        )  # fmt: skip
        Jt = rec(
            f"{pre}.J_t", SECTION, f"Perte de charge unitaire totale, {name}",
            "J_t = J(Q, Di) * (1 + s)",
            {"Q": scn.Q_m3_s, "Di": p.Di_m, "s": hyd.singular_ratio},
            lambda Q, Di, s: hydraulics.gradient(Q, p, hyd_cfg, hcfg) * (1.0 + s), "m/m",
        )  # fmt: skip
        i = min(range(len(z)),
                key=lambda n: scn.H0_m - Jt * (pk[n] - pk[0]) - z[n] - env(x[n]))  # fmt: skip
        pd = rec(
            f"{pre}.P_dyn", SECTION, f"Pression dynamique minimale, {name}",
            "P_dyn = H0 - J_t * (PK - PK_0) - z",
            {"H0": scn.H0_m, "J_t": Jt, "PK": pk[i], "PK_0": pk[0], "z": z[i]},
            lambda H0, J_t, PK, PK_0, z: H0 - J_t * (PK - PK_0) - z, "m",
            note=f"Point déterminant : {profile.points[i].point}",
        )  # fmt: skip
        if shape == "uniform":
            pmin = rec(
                f"{pre}.P_min", SECTION, f"Pression minimale avec coup de bélier, {name}",
                "P_min = P_dyn - dH", {"P_dyn": pd, "dH": dh}, lambda P_dyn, dH: P_dyn - dH, "m",
            )  # fmt: skip
        else:
            pmin = rec(
                f"{pre}.P_min", SECTION, f"Pression minimale avec coup de bélier, {name}",
                "P_min = P_dyn - dH(x)", {"P_dyn": pd, "dH_x": env(x[i])},
                lambda P_dyn, dH_x: P_dyn - dH_x, "m",
                note=f"Dépression de la disjonction, enveloppe {shape} : point "
                f"{profile.points[i].point} (x = {x[i]:.0f} m de la pompe)",
            )  # fmt: skip
        static_ok = ps <= f_T * p.PN_bar * (1.0 - hyd_cfg["static_margin_pct"] / 100.0)
        surge_ok, cav_ok = pmax <= limit, pmin >= P_lim
        ok = static_ok and surge_ok and cav_ok
        dh_r = surge(L, V, a_ref, g, T)
        ok_ref = static_ok and ps + to_bar(dh_r, gamma_w) <= limit and pd - dh_r >= P_lim
        faults = [
            t for good, t in (
                (static_ok,
                 f"pression statique {ps:.2f} bar > f_T x PN = {f_T * p.PN_bar:.2f} bar"),
                (surge_ok, f"surpression : {pmax:.2f} bar > {limit:.2f} bar"),
                (cav_ok, f"cavitation possible : {pmin:.2f} m < {P_lim:.2f} m"),
            ) if not good
        ]  # fmt: skip
        numbers = (f"P_stat + dH = {pmax:.2f} bar ({100.0 * pmax / p.PN_bar:.0f} % du PN, limite "
                   f"{limit:.2f} bar), P_dyn - dH = {pmin:.2f} m")  # fmt: skip
        text = f"{name} : " + (
            f"VÉRIFIÉ, {numbers}" if ok else f"NON VÉRIFIÉ ({' ; '.join(faults)}), {numbers}"
        )
        rec(
            f"{pre}.verdict", SECTION, f"Verdict coup de bélier, {name}",
            "P_stat <= f_T * PN ; P_max <= P_adm ; P_min >= P_cav",
            {"P_stat": ps, "PN": p.PN_bar, "f_T": f_T, "P_max": pmax, "P_adm": limit, "P_min": pmin,
             "P_cav": P_lim},
            lambda **_: "VÉRIFIÉ" if ok else "NON VÉRIFIÉ", "-",
            note=("Classe de la conduite. " if adopted else "Autre classe, pour comparaison. ")
            + text,
        )  # fmt: skip
        return ClassVerdict(
            PN_bar=p.PN_bar, series=p.series, adopted=adopted, Di_mm=p.Di_mm, V_m_s=V,
            celerity_m_s=a, dH_joukowsky_m=dh_j, T_critical_s=Tc, dH_m=dh, P_stat_max_bar=ps,
            P_max_bar=pmax, limit_bar=limit, ratio_PN=pmax / p.PN_bar, P_dyn_min_m=pd, P_min_m=pmin,
            static_ok=static_ok, surge_ok=surge_ok, cavitation_ok=cav_ok, ok=ok,
            ok_reference=ok_ref, text=text,
        )  # fmt: skip

    others = [
        p for p in pipes.catalogue()
        if p.DE_mm == pipe.DE_mm and p.material == pipe.material and p.PN_bar != pipe.PN_bar
    ]  # fmt: skip
    classes = [
        one_class(p, p is pipe) for p in sorted([*others, pipe], key=lambda p: p.PN_bar)
    ]  # fmt: skip
    own = next(c for c in classes if c.adopted)
    dH = own.dH_m

    # Envelope and checks of the pipe under study --------------------------------
    rows = []
    if shape != "uniform":
        x0 = rec(
            "x0", SECTION, "Longueur soumise à la variation complète (depuis la pompe)",
            "x0 = max(0, L - a * T / 2)", {"L": L, "a": own.celerity_m_s, "T": T},
            transient.plateau_length, "m",
            note="Au-delà, dH décroît linéairement jusqu'à 0 au réservoir (surface libre). "
            + transient.SCREENING,
        )  # fmt: skip
    for r in hyd.points:
        where = f"Point {r.point} (PK {r.pk_m:.2f} m)"
        if shape == "uniform":
            up = rec(
                f"P_max.P{r.point}", SECTION, f"Pression maximale transitoire, point {r.point}",
                "P_max = P_stat + dH", {"P_stat": r.P_stat_m, "dH": dH},
                lambda P_stat, dH: P_stat + dH, "m", note=where,
            )  # fmt: skip
            down = rec(
                f"P_min.P{r.point}", SECTION, f"Pression minimale transitoire, point {r.point}",
                "P_min = P_dyn - dH", {"P_dyn": r.P_dyn_m, "dH": dH},
                lambda P_dyn, dH: P_dyn - dH, "m", note=where,
            )  # fmt: skip
        else:
            xp = r.pk_m - pk[0]
            dx = rec(
                f"dH.P{r.point}", SECTION, f"Variation de charge de l'enveloppe, point {r.point}",
                "dH(x) = dH si x <= x0, sinon dH * (L - x) / (L - x0)",
                {"dH": dH, "x": xp, "x0": x0, "L": L},
                lambda dH, x, x0, L: transient.surge_linear(x, L, x0, dH), "m", note=where,
            )  # fmt: skip
            down = rec(
                f"P_min.P{r.point}", SECTION, f"Pression minimale transitoire, point {r.point}",
                "P_min = P_dyn - dH(x)", {"P_dyn": r.P_dyn_m, "dH_x": dx},
                lambda P_dyn, dH_x: P_dyn - dH_x, "m", note=f"{where} ; dépression d'abord",
            )  # fmt: skip
            up = rec(
                f"P_max.P{r.point}", SECTION, f"Pression maximale transitoire, point {r.point}",
                "P_max = P_stat + dH(x)", {"P_stat": r.P_stat_m, "dH_x": dx},
                lambda P_stat, dH_x: P_stat + dH_x, "m", note=f"{where} ; retour de l'onde",
            )  # fmt: skip
        rows.append(SurgeRow(point=r.point, pk_m=r.pk_m, P_max_m=up, P_min_m=down))
    top, low = max(rows, key=lambda r: r.P_max_m), min(rows, key=lambda r: r.P_min_m)

    def check_surge() -> None:
        rec.check(
            "check_surge", SECTION, "Surpression du coup de bélier et classe du tube",
            "P_max <= P_adm", own.P_max_bar, own.limit_bar, "bar", "P_max", "P_adm",
            note=f"Point déterminant : {top.point} (PK {top.pk_m:.2f} m)" + basis,
        )  # fmt: skip

    def check_cavitation() -> None:
        rec.check(
            "check_cavitation", SECTION, "Dépression du coup de bélier (cavitation)",
            "P_min >= P_cav", own.P_min_m, P_lim, "m", "P_min", "P_cav", sense=">=",
            note=f"Point déterminant : {low.point} (PK {low.pk_m:.2f} m)" + basis,
        )  # fmt: skip

    # a pump trip is a pressure drop first, the overpressure comes with the returning wave
    for chk in (check_cavitation, check_surge) if pumped else (check_surge, check_cavitation):
        chk()
    z_axis = hydraulics.axis_levels(profile, pipe)
    high_failed = [
        rows[n].point for n in transient.local_high_points(z_axis) if rows[n].P_min_m < P_lim
    ]  # fmt: skip

    # Closure time -----------------------------------------------------------------
    dh_adm = rec(
        "dH_adm", SECTION, "Variation de charge admissible",
        "dH_adm = min(100 * (P_adm - P_stat) / gamma_w, P_dyn - P_cav)",
        {"P_adm": own.limit_bar, "P_stat": own.P_stat_max_bar, "gamma_w": gamma_w,
         "P_dyn": own.P_dyn_min_m, "P_cav": P_lim},
        lambda P_adm, P_stat, gamma_w, P_dyn, P_cav: min(
            100.0 * (P_adm - P_stat) / gamma_w, P_dyn - P_cav
        ), "m",
    )  # fmt: skip
    T_min: float | None
    if pumped:  # the stop of a pump is not adjusted: protect instead
        T_min, closure = None, (
            "Refoulement : le coup de bélier vient de l'arrêt de la pompe, dont la durée n'est pas "
            "réglable ; aucun temps de fermeture n'est recommandé"
        )
        rec.info("T_min", SECTION, "Temps de fermeture minimal", closure)
    elif dh_adm >= own.dH_joukowsky_m:
        T_min, closure = 0.0, "Aucun temps de fermeture minimal : la fermeture rapide est admise"
        rec.info("T_min", SECTION, "Temps de fermeture minimal", closure)
    elif dh_adm <= 0:
        T_min, closure = None, ("Aucun temps de fermeture ne suffit : les limites sont déjà "
                                "dépassées sans coup de bélier")  # fmt: skip
        rec.info("T_min", SECTION, "Temps de fermeture minimal", closure)
    else:
        T_min = rec(
            "T_min", SECTION, "Temps de fermeture minimal", "T_min = 2 * L * V / (g * dH_adm)",
            {"L": L, "V": own.V_m_s, "g": g, "dH_adm": dh_adm},
            lambda L, V, g, dH_adm: 2.0 * L * V / (g * dH_adm), "s", reference="Michaud",
            note="Fermeture linéaire du débit ; une vanne réelle agit surtout en fin de course",
        )  # fmt: skip
        closure = f"Temps de fermeture d'au moins {T_min:.0f} s (Michaud, fermeture linéaire)"

    # Conclusion -------------------------------------------------------------------
    pn_req = next((c.PN_bar for c in classes if c.static_ok and c.surge_ok), None)
    rec(
        "PN_requis", SECTION, "Classe de pression minimale, coup de bélier compris",
        "PN_requis = plus petit PN avec P_stat <= f_T * PN et P_max <= k * f_T * PN",
        {"k": k, "f_T": f_T},
        lambda k, f_T: f"> PN {classes[-1].PN_bar:g}" if pn_req is None else pn_req, "bar",
        note="La cavitation ne se règle pas par le PN : temps de fermeture ou protection",
    )  # fmt: skip
    remarks = _remarks(classes, rows, own, P_lim, a_ref, k, T, T_min,
                       True if pumped else upstream_open)  # fmt: skip
    if pumped and not (own.cavitation_ok and own.surge_ok):
        closure += f" ; à prévoir : {PROTECTION}"
        remarks.insert(0, f"Coup de bélier à la disjonction de la pompe non vérifié : {PROTECTION}")
        rec.info("PROTECTION", SECTION, "Protection anti-bélier", PROTECTION)
    if high_failed:
        remarks.insert(0, (
            "Points hauts en dépression à la disjonction (P_min < P_cav) : "
            + ", ".join(f"P{n}" for n in high_failed)
            + " ; ventouse anti-bélier / protection à prévoir à chacun"
        ))  # fmt: skip
    if pumped:
        remarks.insert(0, transient.SCREENING)
    if own.P_dyn_min_m < hyd_cfg["pressure_min_air_m"]:
        remarks.insert(0, (
            f"Pression dynamique déjà insuffisante en régime permanent ({own.P_dyn_min_m:.2f} m) : "
            "à corriger d'abord, un temps de fermeture ne suffit pas"
        ))  # fmt: skip
    text = " | ".join(c.text for c in classes) + f". {closure}" + basis
    rec.info("CONCL", SECTION, "Conclusion du coup de bélier", text)
    for n, t in enumerate(remarks, 1):
        rec.info(f"REM.{n}", SECTION, "Remarque", t)
    failed = [s.id for s in rec.steps if s.check is not None and not s.check.ok]
    return WaterHammerResult(
        scenario_id=scn.id, L_m=L, closure_time_s=T, rapid=T <= own.T_critical_s,
        celerity_m_s=own.celerity_m_s, celerity_reference_m_s=a_ref,
        dH_joukowsky_m=own.dH_joukowsky_m, dH_reference_m=joukowsky(a_ref, own.V_m_s, g),
        T_critical_s=own.T_critical_s, dH_m=dH, P_max_m=top.P_max_m, P_max_bar=own.P_max_bar,
        P_max_point=top.point, P_min_m=own.P_min_m, P_min_point=low.point,
        cavitation_limit_m=P_lim, dH_allowed_m=dh_adm, T_min_s=T_min, classes=classes,
        PN_required_bar=pn_req, ok=not failed, failed=failed, points=rows, text=text,
        remarks=remarks, case=PUMP_TRIP if pumped else "fermeture de vanne",
        screening=pumped, envelope=shape, high_points_failed=high_failed,
    ), rec.steps  # fmt: skip


def _pump_stop_time(
    rec: Recorder, profile: Profile, pipe: Pipe, scn: Any, L: float, g: float,
    trip: Mapping[str, Any], given: float | None, given_note: str,
) -> float:  # fmt: skip
    """Stop time of the flow after a pump trip (review C2): a given value, else the strategy of
    the config (Mendiluce: T = C + K L V / (g Hm), Hm ~ H0 - z of the pump)."""
    strategy = transient.stop_strategy(trip, given)
    if isinstance(strategy, transient.FixedStop):
        note = given_note if given is not None else "Valeur de la configuration, DEMO – à confirmer"
        return rec(
            "T", SECTION, "Durée d'arrêt de la pompe", "T = valeur retenue", {},
            lambda: strategy.T, "s", note=f"{note}. {transient.SCREENING}",
        )  # fmt: skip
    z0 = hydraulics.axis_levels(profile, pipe)[0]
    V = rec(
        "V_T", SECTION, "Vitesse en régime permanent (temps d'arrêt)", "V = 4 * Q / (pi * Di^2)",
        {"Q": scn.Q_m3_s, "Di": pipe.Di_m}, hydraulics.velocity, "m/s", note=pipe.designation,
    )  # fmt: skip
    Hm = rec(
        "Hm", SECTION, "Hauteur manométrique approchée de la pompe", "Hm = H0 - z_pompe",
        {"H0": scn.H0_m, "z_pompe": z0}, lambda H0, z_pompe: H0 - z_pompe, "m",
        note="Pompe au premier point du profil ; aspiration inconnue (à confirmer).",
    )  # fmt: skip
    C = rec(
        "C_Mendiluce", SECTION, "Coefficient C de Mendiluce (pente Hm / L)",
        "C = 1 si Hm/L <= s1 ; 0 si Hm/L >= s2 ; linéaire entre",
        {"Hm": Hm, "L": L}, lambda Hm, L: strategy.C(L, Hm), "-",
        reference="Mendiluce ; network_criteria.yaml water_hammer.pump_trip.mendiluce",
    )  # fmt: skip
    K = rec(
        "K_Mendiluce", SECTION, "Coefficient K de Mendiluce (longueur)", "K = table(L)",
        {"L": L}, lambda L: strategy.K(L), "-",
        reference="Mendiluce ; network_criteria.yaml water_hammer.pump_trip.mendiluce",
    )  # fmt: skip
    return rec(
        "T", SECTION, "Durée d'arrêt de la pompe (Mendiluce)", "T = C + K * L * V / (g * Hm)",
        {"C": C, "K": K, "L": L, "V": V, "g": g, "Hm": Hm}, transient.mendiluce_time, "s",
        reference="Mendiluce", note=f"DEMO – à confirmer. {transient.SCREENING}",
    )  # fmt: skip


def _remarks(
    classes: Sequence[ClassVerdict], rows: Sequence[SurgeRow], own: ClassVerdict, P_lim: float,
    a_ref: float, k: float, T: float, T_min: float | None, upstream_open: bool | None,
) -> list[str]:  # fmt: skip
    out = []
    below = [r for r in rows if r.P_min_m < 0]
    if below:
        out.append(
            f"Dépression possible (P < 0) sur {len(below)} points, entre les PK "
            f"{below[0].pk_m:.0f} et {below[-1].pk_m:.0f} m : ventouses et joints à vérifier"
        )
    if not own.cavitation_ok:
        out.append(
            f"Sous {P_lim:.2f} m la veine liquide peut se rompre : la surpression au retour peut "
            "dépasser Joukowsky, la pression maximale calculée n'est alors plus un majorant "
            "(protection ou étude transitoire à prévoir)"
        )
    for c in classes:
        if c.static_ok and c.surge_ok and c.ratio_PN > 1:
            out.append(
                f"PN {c.PN_bar:g} : P_stat + dH dépasse le PN ({100.0 * c.ratio_PN:.0f} %), "
                f"admis seulement par le coefficient k = {k:g} (DEMO, à confirmer par l'ingénieur)"
            )
        if c.ok != c.ok_reference:
            out.append(
                f"PN {c.PN_bar:g} : le verdict change avec une célérité de {a_ref:g} m/s "
                f"({'VÉRIFIÉ' if c.ok_reference else 'NON VÉRIFIÉ'}) : module du PE à confirmer"
            )
    if upstream_open is not True and (T > 0 or T_min):
        out.append(
            "La conduite ne part pas d'un plan d'eau libre connu : l'onde est réfléchie plus en "
            "amont, la longueur L et les temps de fermeture calculés sont des minimums"
        )
    return out
