"""Water hammer of the rising main (spec_M11 §2.5). PROTOTYPE, not for construction.

Formulas of M10 reused (m10_reseau.water_hammer: celerity, joukowsky, critical_time, michaud,
atmospheric_pressure); constants from config (etude_aep.yaml water_hammer header). Per variant of
the rising main (config projects.<name>.pumping.rising_main_variants, sections pump -> reservoir):
  per section  Di, e (pipes.yaml), V = 4 Q / (pi Di²), a (M10), dH_J = a V / g, dH_400 = 400 V / g
  line         t = sum(L_i / a_i), a_eq = L / t, T_c = 2 t ; dH = a_1 V_1 / g if T <= T_c, else
               Michaud 2 sum(L_i V_i) / (g T)
  pressures    P_stat = H_aval - z_pompe (lowest point) ; P_max = P_stat + dH <= k PN per section ;
               P_min_haut = H_aval - dH - z_haut (highest point = arrival) >= P_cav
  protection   dH_adm = min(100 (k PN_i - P_stat) / gamma_w ; P_dyn_haut - P_cav) ;
               dH > dH_adm -> « protection anti-bélier nécessaire » (failed check)
The study's envelopes (water_hammer_envelopes.csv) are only compared: surge at the pump, down
surge, band with the air vessel. Every value is a CalcStep (ids M11.WH.*).
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics as hyd
from hydra_etudes.m10_reseau import pipes as pe
from hydra_etudes.m10_reseau import transient
from hydra_etudes.m10_reseau import water_hammer as wh
from hydra_etudes.m10_reseau.profile import load_profile
from hydra_etudes.m11_etude_aep.pumping import compare_status
from hydra_etudes.m11_etude_aep.settings import settings
from hydra_etudes.m11_etude_aep.study_input import (
    Inconsistency,
    ProjectData,
    dotted,
    read_project,
)
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "2.5"
REF = "spec_M11 §2.5 ; config/etude_aep.yaml water_hammer ; network_criteria.yaml water_hammer"
ENVELOPE_COLUMNS = ("case", "node", "h_max_m", "h_min_m")
STATUS_LABEL = {"cohérent": "reproduit", "approché": "approché", "non cohérent": "non reproduit"}


class Constants(BaseModel):
    """Values of the configs (no value in the code)."""

    g: float
    K: float
    rho: float
    E_pa: float
    a_ref: float
    k_surge: float
    gamma_w: float
    p_vapour_kpa: float
    cavitation_margin_m: float
    atmosphere: dict[str, float]
    water_temperature_c: float = 20.0  # PE derating of the pressure class (review C3)
    pump_trip: dict[str, Any] = {}  # network_criteria.yaml water_hammer.pump_trip (C1, C2, C4)


class SectionSurge(BaseModel):
    DE_mm: float
    PN_bar: float
    series: str
    e_mm: float
    Di_mm: float
    length_m: float
    V_m_s: float
    celerity_m_s: float
    dH_joukowsky_m: float  # own Joukowsky of the section (information)
    dH_reference_m: float  # with the usual celerity 400 m/s (information)
    P_max_bar: float  # P_stat + dH of the line
    limit_bar: float  # k PN
    surge_ok: bool


class VariantSurge(BaseModel):
    key: str
    label: str
    length_m: float
    sections: list[SectionSurge]
    travel_time_s: float
    celerity_eq_m_s: float
    T_critical_s: float
    stop_time_s: float
    rapid: bool
    dH_m: float  # retained surge at the pump
    dH_reference_m: float  # same with 400 m/s
    P_stat_m: float  # at the pump (lowest point)
    P_min_high_m: float  # at the highest point, without protection
    P_cav_m: float
    dH_allowed_m: float
    protection_required: bool
    reasons: list[str]
    study_diff_pct: float | None  # (dH - dH_study) / dH_study
    study_status: str | None
    study_diff_400_pct: float | None  # same with the usual celerity (comparison only)
    text: str
    P_shutoff_m: float = 0.0  # pump against a closed valve at the pump (C4)
    high_point_m: float | None = None  # PK of the governing point of the down-surge (C1)
    high_point_checked: bool = False  # True only with a long profile (C1)
    screening: bool = True  # pump trip: screening only, transient study required (C2)


class StudyEnvelope(BaseModel):
    """The study's water hammer, read from its envelopes (compared only)."""

    nodes: int
    H_down_m: float
    surge_up_m: float  # h_max(pump) - H_down, without protection
    surge_down_m: float  # H_down - h_min(pump), without protection
    start_band_m: float  # max(h_max - h_min), start with the air vessel
    stop_down_with_m: float  # H_down - min(h_min), stop with the air vessel
    stop_up_with_m: float  # max(h_max) - H_down, stop with the air vessel
    air_vessel: bool


class WaterHammerResult(BaseModel):
    name: str
    q_l_s: float
    H_down_m: float
    z_pump_m: float
    z_high_m: float
    variants: dict[str, VariantSurge]
    study: StudyEnvelope | None
    study_protects: bool
    conclusion: str
    notes: list[Inconsistency]


# --------------------------------------------------------------------------- #
# Formulas (M10 ones reused; only the compound-line ones are here)
# --------------------------------------------------------------------------- #


def travel_time(lengths: Sequence[float], celerities: Sequence[float]) -> float:
    """t = sum(L_i / a_i) [s]: one way along a line made of sections."""
    return sum(L / a for L, a in zip(lengths, celerities, strict=True))


def michaud_line(
    lengths: Sequence[float], velocities: Sequence[float], g: float, T: float
) -> float:
    """Michaud, sections in series: dH = 2 sum(L_i V_i) / (g T) (= M10 michaud, one section)."""
    return 2.0 * sum(L * V for L, V in zip(lengths, velocities, strict=True)) / (g * T)


def allowed_surge(
    limits_bar: Sequence[float], P_stat_m: float, gamma_w: float, P_dyn_high_m: float,
    P_cav: float, f_x: float = 1.0,
) -> float:  # fmt: skip
    """dH_adm = min(100 (k PN_i - P_stat) / gamma_w ; (P_dyn_haut - P_cav) / f_x) [m];
    f_x = share of the surge at the high point (envelope, 1 = full surge)."""
    over = min(100.0 * lim / gamma_w - P_stat_m for lim in limits_bar)
    return min(over, (P_dyn_high_m - P_cav) / f_x if f_x > 0 else float("inf"))


def read_envelopes(path: Path) -> dict[str, list[tuple[int, float, float]]]:
    """case -> [(node, h_max, h_min)] by node. Raises ValueError (French) on a bad file."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in ENVELOPE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name} : colonnes absentes {', '.join(missing)}")
        out: dict[str, list[tuple[int, float, float]]] = {}
        for r in reader:
            try:
                row = (int(r["node"]), float(r["h_max_m"]), float(r["h_min_m"]))
            except ValueError:
                raise ValueError(f"{path.name} : ligne illisible {dict(r)}") from None
            out.setdefault(r["case"].strip(), []).append(row)
    return {c: sorted(rows) for c, rows in out.items()}


def rising_main_profile(
    project: ProjectData, w: Mapping[str, Any], data_dir: Path | None
) -> list[tuple[float, float]] | None:
    """[(x from the pump, pipe level)] of project.yaml `rising_main.profile` (M10 CSV), else
    None. Raises ValueError (French) when the file is named but missing."""
    try:
        name = dotted(project.raw, w["profile_key"])
    except ValueError:
        return None
    if not name:
        return None
    path = Path(str(name))
    if not path.is_absolute() and data_dir is not None:
        path = Path(data_dir) / path
    if not path.is_file():
        raise ValueError(f"Profil en long de la conduite de refoulement introuvable : {path}")
    prof = load_profile(path)
    pk0 = prof.points[0].pk_m
    return [(p.pk_m - pk0, p.projet_m) for p in prof.points]


def constants() -> Constants:
    c = load_config("network_criteria")["water_hammer"]
    pcfg = load_config("pipes")
    return Constants(
        g=load_config("hydraulics")["g_m_s2"], K=c["water_bulk_modulus_pa"],
        rho=c["water_density_kg_m3"],
        E_pa=pcfg["materials"][pcfg["default_material"]]["elastic_modulus_mpa"] * 1e6,
        a_ref=c["celerity_reference_m_s"], k_surge=c["k_surge"],
        gamma_w=load_config("materials")["water"]["unit_weight_kn_m3"],
        p_vapour_kpa=c["vapour_pressure_kpa"], cavitation_margin_m=c["cavitation_margin_m"],
        atmosphere=c["atmosphere"],
        water_temperature_c=load_config("network_criteria")["hydraulics"]["water_temperature_c"],
        pump_trip=c["pump_trip"],
    )  # fmt: skip


# --------------------------------------------------------------------------- #
# Study's envelopes
# --------------------------------------------------------------------------- #


def study_envelope(
    env: Mapping[str, list[tuple[int, float, float]]],
    cases: Mapping[str, str],
    H_down: float,
    air_vessel: bool,
    file: str,
) -> tuple[StudyEnvelope, list[CalcStep]]:
    """Surge at the pump and bands of the study (node 1 = pump), from its envelopes."""
    for c in cases.values():
        if c not in env:
            raise ValueError(f"{file} : cas {c!r} absent")
    rec = Recorder("M11.WH.ETUDE", REF)
    ref = f"{file} (étude, annexe coup de bélier) ; project.yaml rising_main.downstream_head_m"
    without, start, stop = env[cases["without"]], env[cases["start_with"]], env[cases["stop_with"]]
    up = rec(
        "dH_up", SECTION, "Surpression de l'étude à la pompe, arrêt sans protection",
        "dH_etude = h_max(pompe) - H_aval", {"h_max": without[0][1], "H_aval": H_down},
        lambda h_max, H_aval: h_max - H_aval, "m", ref, note=f"Nœud {without[0][0]} = pompe",
    )  # fmt: skip
    down = rec(
        "dH_down", SECTION, "Dépression de l'étude à la pompe, arrêt sans protection",
        "dH_bas = H_aval - h_min(pompe)", {"H_aval": H_down, "h_min": without[0][2]},
        lambda H_aval, h_min: H_aval - h_min, "m", ref,
    )  # fmt: skip
    band = rec(
        "bande_demarrage", SECTION, "Bande au démarrage avec réservoir d'air (étude)",
        "bande = max(h_max - h_min)", {}, lambda: max(r[1] - r[2] for r in start), "m", ref,
    )  # fmt: skip
    stop_down = rec(
        "dH_down_protege", SECTION, "Dépression de l'étude à l'arrêt avec réservoir d'air",
        "dH_bas = H_aval - min(h_min)", {"H_aval": H_down, "h_min": min(r[2] for r in stop)},
        lambda H_aval, h_min: H_aval - h_min, "m", ref,
    )  # fmt: skip
    stop_up = rec(
        "dH_up_protege", SECTION, "Surpression de l'étude à l'arrêt avec réservoir d'air",
        "dH_haut = max(h_max) - H_aval", {"h_max": max(r[1] for r in stop), "H_aval": H_down},
        lambda h_max, H_aval: h_max - H_aval, "m", ref,
    )  # fmt: skip
    rec.info(
        "protection", SECTION, "Protection de l'étude",
        "Réservoir d'air prévu par l'étude (project.yaml rising_main.air_vessel)" if air_vessel
        else "Aucune protection donnée par l'étude", "project.yaml rising_main.air_vessel",
    )  # fmt: skip
    return StudyEnvelope(
        nodes=len(without), H_down_m=H_down, surge_up_m=up, surge_down_m=down, start_band_m=band,
        stop_down_with_m=stop_down, stop_up_with_m=stop_up, air_vessel=air_vessel,
    ), rec.steps  # fmt: skip


# --------------------------------------------------------------------------- #
# One variant
# --------------------------------------------------------------------------- #


def variant(
    key: str,
    spec: Mapping[str, Any],
    Q: float,
    main_length: float,
    H_down: float,
    z_pump: float,
    z_high: float,
    T: float | None,
    k: Constants,
    study: StudyEnvelope | None,
    compare: Mapping[str, float],
    profile: Sequence[tuple[float, float]] | None = None,
) -> tuple[VariantSurge, list[CalcStep]]:
    """Surge of one rising-main variant at the pump, allowed surge, protection flag.

    T None = stop time of the pump_trip strategy (Mendiluce); profile = [(x from the pump, z)]
    of the rising main, else the high point is the arrival (C1)."""
    if T is not None and T < 0:
        raise ValueError(f"Temps d'arrêt de la pompe négatif : {T:g} s")
    rec = Recorder(f"M11.WH.{key}", REF)
    P_stat = rec(
        "P_stat", SECTION, f"Pression statique à la pompe (point bas), {key}",
        "P_stat = H_aval - z_pompe", {"H_aval": H_down, "z_pompe": z_pump},
        lambda H_aval, z_pompe: H_aval - z_pompe, "m",
        "project.yaml rising_main.downstream_head_m, source.ground_level_m",
        note="Profil en long non donné : point bas = pompe de surface en tête de forage.",
    )  # fmt: skip
    raw: list[tuple[pe.Pipe, float, float, float, float, float]] = []
    for i, s in enumerate(spec["sections"], 1):
        L = main_length if s["length_m"] is None else float(s["length_m"])
        pipe, _ = pe.select(float(s["DE_mm"]), PN_bar=float(s["PN_bar"]))
        des = f"T{i} {pipe.designation}"
        V = rec(
            f"T{i}.V", SECTION, f"Vitesse en régime permanent, {des}", "V = 4 * Q / (pi * Di^2)",
            {"Q": Q, "Di": pipe.Di_m}, hyd.velocity, "m/s", "project.yaml pumping.design_q_l_s",
            note=f"Di = DE - 2 e = {pipe.Di_mm:g} mm (config/pipes.yaml).",
        )  # fmt: skip
        a = rec(
            f"T{i}.a", SECTION, f"Célérité de l'onde, {des}",
            "a = sqrt((K / rho) / (1 + K / E * Di / e))",
            {"K": k.K, "rho": k.rho, "E": k.E_pa, "Di": pipe.Di_mm, "e": pipe.e_mm},
            wh.celerity, "m/s",
            "network_criteria.yaml water_hammer ; pipes.yaml elastic_modulus_mpa",
            note="Module E du PE100 DEMO – à confirmer (même valeur que M10).",
        )  # fmt: skip
        dJ = rec(
            f"T{i}.dH_J", SECTION, f"Joukowsky du tronçon, {des}", "dH_J = a * V / g",
            {"a": a, "V": V, "g": k.g}, lambda a, V, g: wh.joukowsky(a, V, g), "m", "Joukowsky",
        )  # fmt: skip
        dR = rec(
            f"T{i}.dH_400", SECTION, f"Même calcul avec la célérité usuelle, {des}",
            "dH_400 = a_ref * V / g", {"a_ref": k.a_ref, "V": V, "g": k.g},
            lambda a_ref, V, g: wh.joukowsky(a_ref, V, g), "m",
            "network_criteria.yaml water_hammer.celerity_reference_m_s",
            note="Célérité souvent prise dans les études tunisiennes : comparaison seulement.",
        )  # fmt: skip
        raw.append((pipe, L, V, a, dJ, dR))
    lengths = [r[1] for r in raw]
    L = rec(
        "L", SECTION, f"Longueur de la conduite de refoulement, {key}", "L = somme(L_i)",
        {f"L_{i}": v for i, v in enumerate(lengths, 1)}, lambda **v: sum(v.values()), "m",
        "etude_aep.projects.pumping.rising_main_variants ; project.yaml rising_main.length_m",
    )  # fmt: skip
    t = rec(
        "t", SECTION, f"Temps de parcours de l'onde, {key}", "t = somme(L_i / a_i)",
        {**{f"L_{i}": r[1] for i, r in enumerate(raw, 1)},
         **{f"a_{i}": r[3] for i, r in enumerate(raw, 1)}},
        lambda **v: travel_time(lengths, [r[3] for r in raw]), "s",
    )  # fmt: skip
    a_eq = rec(
        "a_eq", SECTION, f"Célérité équivalente de la conduite, {key}", "a_eq = L / t",
        {"L": L, "t": t}, lambda L, t: L / t, "m/s",
    )  # fmt: skip
    Tc = rec(
        "T_c", SECTION, f"Temps critique (aller-retour de l'onde), {key}", "T_c = 2 * t",
        {"t": t}, lambda t: 2.0 * t, "s",
    )  # fmt: skip
    strategy = transient.stop_strategy(k.pump_trip, T)
    if isinstance(strategy, transient.FixedStop):
        T = rec(
            "T", SECTION, "Temps d'arrêt de la pompe", "T = valeur retenue", {},
            lambda: strategy.T, "s", "etude_aep.water_hammer.stop_time_s",
            note="Valeur DEMO – à confirmer" + (" ; arrêt instantané (cas le plus défavorable)"
                                                if strategy.T == 0 else ""),
        )  # fmt: skip
    else:
        Hm = rec(
            "Hm", SECTION, f"Hauteur manométrique approchée de la pompe de surface, {key}",
            "Hm = H_aval - z_pompe", {"H_aval": H_down, "z_pompe": z_pump},
            lambda H_aval, z_pompe: H_aval - z_pompe, "m",
            note="Pertes de charge négligées (débit faible) ; à confirmer.",
        )  # fmt: skip
        C = rec(
            "C_Mendiluce", SECTION, "Coefficient C de Mendiluce (pente Hm / L)",
            "C = 1 si Hm/L <= s1 ; 0 si Hm/L >= s2 ; linéaire entre", {"Hm": Hm, "L": L},
            lambda Hm, L: strategy.C(L, Hm), "-",
            "Mendiluce ; network_criteria.yaml water_hammer.pump_trip.mendiluce",
        )  # fmt: skip
        Km = rec(
            "K_Mendiluce", SECTION, "Coefficient K de Mendiluce (longueur)", "K = table(L)",
            {"L": L}, lambda L: strategy.K(L), "-",
            "Mendiluce ; network_criteria.yaml water_hammer.pump_trip.mendiluce",
        )  # fmt: skip
        T = rec(
            "T", SECTION, f"Temps d'arrêt de la pompe (Mendiluce), {key}",
            "T = C + K * L * V_1 / (g * Hm)",
            {"C": C, "K": Km, "L": L, "V_1": raw[0][2], "g": k.g, "Hm": Hm},
            lambda C, K, L, V_1, g, Hm: transient.mendiluce_time(L, V_1, Hm, g, C, K), "s",
            "Mendiluce", note=f"DEMO – à confirmer. {transient.SCREENING}",
        )  # fmt: skip
    rapid = T <= Tc
    if rapid:
        dH = rec(
            "dH", SECTION, f"Surpression à la pompe (arrêt rapide, Joukowsky), {key}",
            "dH = a_1 * V_1 / g", {"a_1": raw[0][3], "V_1": raw[0][2], "g": k.g},
            lambda a_1, V_1, g: wh.joukowsky(a_1, V_1, g), "m", "Joukowsky",
            note="T <= T_c ; tronçon 1 = tronçon de la pompe. Appliquée à toute la conduite "
            "(côté sécurité, comme M10).",
        )  # fmt: skip
    else:
        dH = rec(
            "dH", SECTION, f"Surpression à la pompe (arrêt lent, Michaud), {key}",
            "dH = 2 * somme(L_i * V_i) / (g * T)",
            {**{f"L_{i}": r[1] for i, r in enumerate(raw, 1)},
             **{f"V_{i}": r[2] for i, r in enumerate(raw, 1)}, "g": k.g, "T": T},
            lambda **v: michaud_line(lengths, [r[2] for r in raw], k.g, T), "m", "Michaud",
            note="T > T_c : arrêt lent et linéaire du débit.",
        )  # fmt: skip
    dH_ref = rec(
        "dH_400", SECTION, f"Surpression à la pompe avec la célérité usuelle, {key}",
        "dH_400 = a_ref * V_1 / g" if rapid else "dH_400 = dH",
        {"a_ref": k.a_ref, "V_1": raw[0][2], "g": k.g} if rapid else {"dH": dH},
        (lambda a_ref, V_1, g: wh.joukowsky(a_ref, V_1, g)) if rapid else (lambda dH: dH), "m",
        "network_criteria.yaml water_hammer.celerity_reference_m_s",
        note="Comparaison seulement, la célérité calculée est retenue.",
    )  # fmt: skip

    sections: list[SectionSurge] = []
    limits: list[float] = []
    f_Ts: list[float] = []
    for i, (pipe, Li, V, a, dJ, dR) in enumerate(raw, 1):
        des = f"T{i} {pipe.designation}"
        pmax = rec(
            f"T{i}.P_max", SECTION, f"Pression maximale avec coup de bélier, {des}",
            "P_max = gamma_w * (P_stat + dH) / 100",
            {"gamma_w": k.gamma_w, "P_stat": P_stat, "dH": dH},
            lambda gamma_w, P_stat, dH: hyd.to_bar(P_stat + dH, gamma_w), "bar",
            "materials.yaml water.unit_weight_kn_m3",
            note="Cote du début du tronçon inconnue : point bas de la conduite (pompe), côté "
            "sécurité.",
        )  # fmt: skip
        f_val, f_src = pe.temperature_factor(pipe.material, k.water_temperature_c)
        f_T = rec(
            f"T{i}.f_T", SECTION, f"Coefficient de déclassement du PN en température, {des}",
            "f_T = table(T_eau)", {"T_eau": k.water_temperature_c},
            lambda T_eau, f=f_val: f, "-",
            f"{f_src} ; config/pipes.yaml temperature_derating",
            note="PFA = f_T * PN. Valeur DEMO – à confirmer avec le catalogue du fournisseur.",
        )  # fmt: skip
        lim = rec(
            f"T{i}.P_adm", SECTION, f"Pression admissible en régime transitoire, {des}",
            "P_adm = k * f_T * PN", {"k": k.k_surge, "f_T": f_T, "PN": pipe.PN_bar},
            lambda k, f_T, PN: k * f_T * PN, "bar",
            "network_criteria.yaml water_hammer.k_surge ; pipes.yaml temperature_derating",
            note="k DEMO – à confirmer par l'ingénieur.",
        )  # fmt: skip
        ok = rec.check(
            f"T{i}.check_surpression", SECTION, f"Surpression du coup de bélier, {des}",
            "P_max <= P_adm", pmax, lim, "bar", "P_max", "P_adm",
            reference="network_criteria.yaml water_hammer.k_surge",
        )  # fmt: skip
        limits.append(lim)
        f_Ts.append(f_T)
        sections.append(SectionSurge(
            DE_mm=pipe.DE_mm, PN_bar=pipe.PN_bar, series=pipe.series, e_mm=pipe.e_mm,
            Di_mm=pipe.Di_mm, length_m=Li, V_m_s=V, celerity_m_s=a, dH_joukowsky_m=dJ,
            dH_reference_m=dR, P_max_bar=pmax, limit_bar=lim, surge_ok=ok,
        ))  # fmt: skip

    # down-surge along the line (review C1): with a long profile every point, else the arrival
    ratio, x_high = 1.0, None
    if profile:
        env = transient.envelope(k.pump_trip["envelope"], L, a_eq, T, dH)
        g_i = min(range(len(profile)), key=lambda n: H_down - profile[n][1] - env(profile[n][0]))
        x_high, z_high = profile[g_i]
        ratio = env(x_high) / dH if dH > 0 else 1.0
        x0 = rec(
            "x0", SECTION, f"Longueur soumise à la variation complète (depuis la pompe), {key}",
            "x0 = max(0, L - a_eq * T / 2)", {"L": L, "a_eq": a_eq, "T": T},
            lambda L, a_eq, T: transient.plateau_length(L, a_eq, T), "m",
            note=f"Enveloppe {k.pump_trip['envelope']}. {transient.SCREENING}",
        )  # fmt: skip
        rec(
            "dH_haut", SECTION, f"Dépression au point déterminant du profil, {key}",
            "dH(x) = dH si x <= x0, sinon dH * (L - x) / (L - x0)",
            {"dH": dH, "x": x_high, "x0": x0, "L": L},
            lambda dH, x, x0, L: transient.surge_linear(x, L, x0, dH), "m",
            note=f"Point déterminant à {x_high:.0f} m de la pompe, cote {z_high:.2f} m "
            f"({len(profile)} points du profil vérifiés)",
        )  # fmt: skip
    atm = k.atmosphere
    p_atm = rec(
        "p_atm", SECTION, "Pression atmosphérique au point haut", "p_atm = p0 * (1 - c * z)^n",
        {"p0": atm["p0_kpa"], "c": atm["c_per_m"], "z": z_high, "n": atm["n"]},
        lambda p0, c, z, n: wh.atmospheric_pressure(z, p0, c, n), "kPa",
        "ISO 2533 (atmosphère type)",
    )  # fmt: skip
    P_cav = rec(
        "P_cav", SECTION, "Pression minimale admissible (cavitation, rupture de veine)",
        "P_cav = (p_v - p_atm) / gamma_w + m_cav",
        {"p_v": k.p_vapour_kpa, "p_atm": p_atm, "gamma_w": k.gamma_w,
         "m_cav": k.cavitation_margin_m},
        lambda p_v, p_atm, gamma_w, m_cav: (p_v - p_atm) / gamma_w + m_cav, "m",
        "network_criteria.yaml water_hammer", note="Pression relative. Marge DEMO – à confirmer.",
    )  # fmt: skip
    P_dyn_high = rec(
        "P_dyn_haut", SECTION, "Pression en régime permanent au point haut"
        + (" (point déterminant du profil)" if profile else " (arrivée)"),
        "P_dyn_haut = H_aval - z_haut", {"H_aval": H_down, "z_haut": z_high},
        lambda H_aval, z_haut: H_aval - z_haut, "m",
        "project.yaml rising_main.downstream_head_m, "
        + ("rising_main.profile" if profile else "reservoir.inlet_level_m"),
        note="Pertes de charge négligées (côté sécurité)." if profile else
        "Profil en long non donné : point haut = arrivée au réservoir avec la dépression "
        "complète (côté sécurité) ; POINTS HAUTS INTERMÉDIAIRES NON VÉRIFIÉS – profil en long "
        "requis.",
    )  # fmt: skip
    P_min = rec(
        "P_min_haut", SECTION, f"Pression minimale au point haut sans protection, {key}",
        "P_min = P_dyn_haut - f_x * dH", {"P_dyn_haut": P_dyn_high, "f_x": ratio, "dH": dH},
        lambda P_dyn_haut, f_x, dH: P_dyn_haut - f_x * dH, "m",
        note="f_x = dH(x) / dH de l'enveloppe (1 sans profil).",
    )  # fmt: skip
    cav_ok = rec.check(
        "check_cavitation", SECTION, f"Dépression du coup de bélier au point haut, {key}",
        "P_min >= P_cav", P_min, P_cav, "m", "P_min", "P_cav", sense=">=",
        reference="network_criteria.yaml water_hammer",
    )  # fmt: skip
    dh_adm = rec(
        "dH_adm", SECTION, f"Coup de bélier admissible sans protection, {key}",
        "dH_adm = min(100 * (P_adm_i - P_stat_bar) / gamma_w ; (P_dyn_haut - P_cav) / f_x)",
        {**{f"P_adm_{i}": v for i, v in enumerate(limits, 1)},
         "P_stat_bar": hyd.to_bar(P_stat, k.gamma_w), "gamma_w": k.gamma_w,
         "P_dyn_haut": P_dyn_high, "P_cav": P_cav, "f_x": ratio},
        lambda **v: allowed_surge(limits, P_stat, k.gamma_w, P_dyn_high, P_cav, ratio), "m",
    )  # fmt: skip
    free = rec.check(
        "protection", SECTION, f"Coup de bélier sans protection anti-bélier, {key}",
        "dH <= dH_adm", dH, dh_adm, "m", "dH", "dH_adm",
        reference="etude_aep.water_hammer ; network_criteria.yaml water_hammer",
        note="Non vérifié = protection anti-bélier nécessaire (réservoir d'air, à dimensionner).",
    )  # fmt: skip
    p_sh = rec(
        "P_vanne_fermee", SECTION, f"Pression à la pompe, vanne aval fermée pompe en marche, {key}",
        "P_sh = r * Hm", {"r": float(k.pump_trip["shutoff_ratio"]), "Hm": P_stat},
        lambda r, Hm: transient.shutoff_head(Hm, r), "m",
        "network_criteria.yaml water_hammer.pump_trip.shutoff_ratio",
        note="Hm ~ H_aval - z_pompe (aspiration en bâche, pertes négligées) ; r DEMO – à "
        "remplacer par la hauteur à débit nul de la courbe de la pompe.",
    )  # fmt: skip
    sh_fail = []
    for i, (s, f_T) in enumerate(zip(sections, f_Ts, strict=True), 1):
        ok_sh = rec.check(
            f"T{i}.check_vanne_fermee", SECTION,
            f"Pompe contre une vanne fermée et PN, T{i} DE{s.DE_mm:g} PN{s.PN_bar:g}",
            "gamma_w * P_sh / 100 <= f_T * PN", hyd.to_bar(p_sh, k.gamma_w), f_T * s.PN_bar,
            "bar", "P_sh", "PFA", reference="pipes.yaml temperature_derating",
            note="Cote du début du tronçon inconnue : pompe (point bas), côté sécurité.",
        )  # fmt: skip
        if not ok_sh:
            sh_fail.append(f"T{i}")
    reasons = [
        f"surpression {s.P_max_bar:.2f} bar > {s.limit_bar:.2f} bar (T{i})"
        for i, s in enumerate(sections, 1) if not s.surge_ok
    ]  # fmt: skip
    if not cav_ok:
        reasons.append(f"dépression au point haut {P_min:.2f} m < {P_cav:.2f} m (cavitation)")
    diff = status = d400 = None
    if study is not None:
        diff = rec(
            "ecart_etude", SECTION, f"Écart avec la surpression de l'étude à la pompe, {key}",
            "ecart = (dH - dH_etude) / dH_etude * 100", {"dH": dH, "dH_etude": study.surge_up_m},
            lambda dH, dH_etude: (dH - dH_etude) / dH_etude * 100.0, "%",
            "M11.WH.ETUDE.dH_up ; etude_aep.water_hammer.compare",
        )  # fmt: skip
        status = STATUS_LABEL[compare_status(diff, compare)]
        rec.steps[-1] = rec.steps[-1].model_copy(update={"note": status})
        d400 = rec(
            "ecart_etude_400", SECTION,
            f"Écart avec l'étude, célérité usuelle {k.a_ref:g} m/s, {key}",
            "ecart = (dH_400 - dH_etude) / dH_etude * 100",
            {"dH_400": dH_ref, "dH_etude": study.surge_up_m},
            lambda dH_400, dH_etude: (dH_400 - dH_etude) / dH_etude * 100.0, "%",
            "M11.WH.ETUDE.dH_up ; etude_aep.water_hammer.compare",
        )  # fmt: skip
        st400 = STATUS_LABEL[compare_status(d400, compare)]
        rec.steps[-1] = rec.steps[-1].model_copy(
            update={"note": f"{st400} : comparaison seulement (célérité calculée retenue)"}
        )
        if study.air_vessel:
            rec.info(
                "protection_etude", SECTION,
                f"Dépression de l'étude avec réservoir d'air et notre critère, {key}",
                f"dH_bas protégé (étude) = {study.stop_down_with_m:.2f} m "
                + ("<=" if study.stop_down_with_m <= dh_adm else ">")
                + f" dH_adm = {dh_adm:.2f} m ; bande au démarrage {study.start_band_m:.2f} m",
                "M11.WH.ETUDE.dH_down_protege, bande_demarrage",
            )  # fmt: skip
    verdict = ("PROTECTION ANTI-BÉLIER NÉCESSAIRE (" + " ; ".join(reasons) + ")") if not free \
        else "pas de protection nécessaire par ce critère"  # fmt: skip
    text = (
        f"{spec['label']} : dH = {dH:.2f} m à la pompe (a = {raw[0][3]:.0f} m/s, "
        f"V = {raw[0][2]:.3f} m/s ; {dH_ref:.2f} m avec {k.a_ref:g} m/s), admissible sans "
        f"protection {dh_adm:.2f} m : {verdict}"
        + (f" ; étude {study.surge_up_m:.2f} m, écart {diff:+.1f} % ({status}), avec "
           f"{k.a_ref:g} m/s {d400:+.1f} %"
           if study is not None and diff is not None and d400 is not None else "")
        + (f" ; vanne aval fermée pompe en marche : {hyd.to_bar(p_sh, k.gamma_w):.2f} bar > "
           f"f_T x PN sur {', '.join(sh_fail)} : soupape de décharge / pressostat haute pression "
           "à la station" if sh_fail else "")
        + ("" if profile else " ; points hauts intermédiaires non vérifiés (profil en long "
           "requis)")
        + f". {transient.SCREENING}"
    )  # fmt: skip
    rec.info("CONCL", SECTION, f"Conclusion du coup de bélier, {key}", text)
    return VariantSurge(
        key=key, label=spec["label"], length_m=L, sections=sections, travel_time_s=t,
        celerity_eq_m_s=a_eq, T_critical_s=Tc, stop_time_s=T, rapid=rapid, dH_m=dH,
        dH_reference_m=dH_ref, P_stat_m=P_stat, P_min_high_m=P_min, P_cav_m=P_cav,
        dH_allowed_m=dh_adm, protection_required=not free, reasons=reasons,
        study_diff_pct=diff, study_status=status, study_diff_400_pct=d400, text=text,
        P_shutoff_m=p_sh, high_point_m=x_high, high_point_checked=bool(profile),
    ), rec.steps  # fmt: skip


# --------------------------------------------------------------------------- #
# Study
# --------------------------------------------------------------------------- #


def run(
    project: ProjectData,
    cfg: Mapping[str, Any] | None = None,
    *,
    q_l_s: float | None = None,
    envelopes: Mapping[str, list[tuple[int, float, float]]] | None = None,
    envelopes_file: str = "",
    k: Constants | None = None,
    data_dir: Path | None = None,
) -> tuple[WaterHammerResult, list[CalcStep]]:
    """Both variants of the rising main; `envelopes` (the study's) only for the comparison;
    data_dir: folder of a relative `rising_main.profile`."""
    cfg = load_config("etude_aep") if cfg is None else cfg
    w = cfg["water_hammer"]
    k = constants() if k is None else k
    raw = project.raw
    q = project.pumping.design_q_l_s if q_l_s is None else float(q_l_s)
    if q <= 0:
        raise ValueError(f"Débit de pompage nul ou négatif : {q:g} L/s")
    H_down = float(dotted(raw, w["downstream_head_key"]))
    z_pump = float(dotted(raw, w["low_point_key"]))
    z_high = float(dotted(raw, w["high_point_key"]))
    try:
        vessel = bool(dotted(raw, w["air_vessel_key"]))
    except ValueError:
        vessel = False
    steps: list[CalcStep] = []
    study = None
    if envelopes is not None:
        study, s = study_envelope(
            envelopes, w["envelope_cases"], H_down, vessel, envelopes_file or w["envelopes_file"]
        )
        steps += s
    variants: dict[str, VariantSurge] = {}
    main_length = float(raw["rising_main"]["length_m"])
    profile = rising_main_profile(project, w, data_dir)
    for key, spec in settings(cfg, project.name)["pumping"]["rising_main_variants"].items():
        v, s = variant(
            key, spec, q / 1000.0, main_length, H_down, z_pump, z_high,
            None if w["stop_time_s"] is None else float(w["stop_time_s"]), k, study, w["compare"],
            profile=profile,
        )  # fmt: skip
        variants[key] = v
        steps += s
    need = [v.key for v in variants.values() if v.protection_required]
    free = [v.key for v in variants.values() if not v.protection_required]
    parts = [
        ("Protection anti-bélier nécessaire pour " + ", ".join(need)) if need else "",
        ("pas de protection nécessaire par ce critère pour " + ", ".join(free)) if free else "",
    ]
    conclusion = " ; ".join(p for p in parts if p) + "."
    if study is not None:
        conclusion += (
            f" Étude : surpression {study.surge_up_m:.2f} m et dépression "
            f"{study.surge_down_m:.2f} m "
            f"à la pompe sans protection ; "
            + ("réservoir d'air prévu : " if vessel else "aucune protection : ")
            + f"bande {study.start_band_m:.2f} m au démarrage, dépression "
            f"{study.stop_down_with_m:.2f}"
            " m à l'arrêt. "
            + ("Notre conclusion rejoint celle de l'étude pour " + ", ".join(need) + "."
               if vessel and need else "")
        )  # fmt: skip
        same = [
            f"{v.key} ({v.dH_reference_m:.2f} m)" for v in variants.values()
            if v.study_diff_400_pct is not None
            and abs(v.study_diff_400_pct) <= w["compare"]["tol_pct"]
        ]  # fmt: skip
        if same:
            conclusion += (
                f" Avec la célérité usuelle de {k.a_ref:g} m/s, la surpression à la pompe de "
                + ", ".join(same)
                + " retrouve celle de l'étude : l'étude a vraisemblablement "
                f"pris a = {k.a_ref:g} m/s ; le moteur garde la célérité calculée (E du PE100 "
                "DEMO, à confirmer)."
            )
    rc = Recorder("M11.WH", REF)
    rc.info("CONCL", SECTION, "Conclusion du coup de bélier de la conduite de refoulement",
            conclusion)  # fmt: skip
    steps += rc.steps
    notes = [n for n in project.notes if n.key.startswith("rising_main.")]
    return WaterHammerResult(
        name=project.name, q_l_s=q, H_down_m=H_down, z_pump_m=z_pump, z_high_m=z_high,
        variants=variants, study=study, study_protects=vessel, conclusion=conclusion, notes=notes,
    ), steps  # fmt: skip


def run_water_hammer(
    name: str, data_dir: Path, *, q_l_s: float | None = None, envelopes_path: Path | None = None
) -> tuple[WaterHammerResult, list[CalcStep]]:
    """project.yaml of data/real/<name>/ (+ the study's envelopes if the file exists)."""
    cfg = load_config("etude_aep")
    project, s0 = read_project(name, data_dir, cfg)
    path = envelopes_path or Path(data_dir) / cfg["water_hammer"]["envelopes_file"]
    env = read_envelopes(path) if path.is_file() else None
    res, s1 = run(project, cfg, q_l_s=q_l_s, envelopes=env, envelopes_file=path.name,
                  data_dir=Path(data_dir))  # fmt: skip
    return res, s0 + s1
