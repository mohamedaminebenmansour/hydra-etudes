"""Demand of an AEP project (spec_M11 §2.1). PROTOTYPE, not for construction.

Per year of the horizon (the years of `demand.dotation_grouped_l_d`):
  population  P = P0 (1 + r)^n, n = year - survey year (grouped and dispersed apart)
  domestic    Q_dom = (P_agg d_agg + P_disp d_disp) / 1000                       [m3/d]
  livestock   Q_liv = min(N d_liv / 1000, cap % x Q_dom)                         [m3/d] (DEMO)
  mean day    Q_moy = (Q_dom + Q_liv) (1 + losses)                               [m3/d] (DEMO)
  peak day    Q_jmax = Kj Q_moy ; annual V_an = 365 Q_moy                        (DEMO Kj)
  pumping     H = Q / (Q_pompe x 3.6) hours per day (Q_pompe in L/s)
Monthly distribution: Q_m = V_an pct_m / 100 / days_m, H_m = Q_m / (Q_pompe x 3.6), computed
twice: from the study's annual volume (reproduces the study, ref_07 monthly_pumping) and from ours.
Our values are compared with the study's (project.yaml); a value the data cannot give is said
« non reproduit », never tuned. Every value is a CalcStep (ids M11.DEM.*).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.study_input import (
    Inconsistency,
    ProjectData,
    per_year,
    read_project,
)
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "2.1"
REF = "spec_M11 §2.1"
Basis = Literal["ETUDE", "CALC"]
Status = Literal["reproduit", "approché", "non reproduit"]


class DemandYear(BaseModel):
    year: int
    n_years: int
    P_agg: float
    P_disp: float
    P_total: float
    d_agg_l_d: float
    d_disp_l_d: float
    Q_dom_m3_d: float
    Q_liv_m3_d: float
    Q_cons_m3_d: float
    Q_moy_m3_d: float
    Q_jmax_m3_d: float
    Q_jmax_l_s: float
    V_an_m3: float
    H_moy_h: float
    H_jmax_h: float
    implied_extra_m3_d: float | None = None  # study's mean day - our domestic need


class MonthRow(BaseModel):
    code: str
    label: str
    days: int
    pct: float
    daily_m3: float
    pump_hours: float


class MonthlyPumping(BaseModel):
    year: int
    basis: Basis  # ETUDE: annual volume of the study; CALC: ours
    annual_m3: float
    q_l_s: float
    months: list[MonthRow]
    max_daily_m3: float
    max_hours: float


class Comparison(BaseModel):
    key: str
    label: str
    year: int
    ours: float
    study: float
    diff_pct: float
    status: Status
    note: str = ""


class DemandResult(BaseModel):
    name: str
    years: dict[int, DemandYear]
    monthly: list[MonthlyPumping]
    comparisons: list[Comparison]
    notes: list[Inconsistency]


def project_population(P0: float, r: float, n: int) -> float:
    return P0 * (1.0 + r) ** n


def domestic_need(P_agg: float, d_agg: float, P_disp: float = 0.0, d_disp: float = 0.0) -> float:
    """Q_dom = (P_agg d_agg + P_disp d_disp) / 1000 [m3/d] (dotations in L/hab/d)."""
    return (P_agg * d_agg + P_disp * d_disp) / 1000.0


def mean_day(Q_cons: float, p: float) -> float:
    """Q_moy = Q_cons (1 + p / 100) [m3/d], p = losses in %."""
    return Q_cons * (1.0 + p / 100.0)


def peak_day(Kj: float, Q_moy: float) -> float:
    """Q_jmax = Kj Q_moy [m3/d]."""
    return Kj * Q_moy


def demand_year(
    project: ProjectData, year: int, cfg: Mapping[str, Any]
) -> tuple[DemandYear, list[CalcStep]]:
    """Needs of one year from the project's population, dotations and the DEMO coefficients."""
    d = cfg["demand"]
    pop, dem = project.population, project.demand
    rec = Recorder(f"M11.DEM.{year}", REF)
    n = year - project.survey_year
    rec.info(
        "n", SECTION, f"Années de projection {year}",
        f"n = {year} - {project.survey_year} = {n} (recensement : {pop.survey})",
        "project.yaml population.survey, project.horizon",
    )  # fmt: skip
    proj = "P = P0 * (1 + r)^n"
    P_agg = rec(
        "P_agg", SECTION, f"Population agglomérée {year}", proj,
        {"P0": pop.agglomerated, "r": pop.growth_rate, "n": n}, project_population, "hab",
        "project.yaml population.agglomerated, growth_rate",
    )  # fmt: skip
    P_disp = rec(
        "P_disp", SECTION, f"Population dispersée {year}", proj,
        {"P0": pop.dispersed, "r": pop.growth_rate, "n": n}, project_population, "hab",
        "project.yaml population.dispersed, growth_rate",
    )  # fmt: skip
    P_total = rec(
        "P_total", SECTION, f"Population totale {year}", "P = P_agg + P_disp",
        {"P_agg": P_agg, "P_disp": P_disp}, lambda P_agg, P_disp: P_agg + P_disp, "hab",
    )  # fmt: skip
    d_agg = per_year(dem.dotation_grouped_l_d, year, "demand.dotation_grouped_l_d")
    d_disp = per_year(dem.dotation_dispersed_l_d, year, "demand.dotation_dispersed_l_d")
    Q_dom = rec(
        "Q_dom", SECTION, f"Besoin domestique {year}",
        "Q_dom = (P_agg * d_agg + P_disp * d_disp) / 1000",
        {"P_agg": P_agg, "d_agg": d_agg, "P_disp": P_disp, "d_disp": d_disp},
        domestic_need, "m3/d", "project.yaml demand.dotation_grouped_l_d, dotation_dispersed_l_d",
    )  # fmt: skip
    liv = d["livestock"]
    N = (
        project_population(pop.livestock_heads, pop.growth_rate, n)
        if liv["projected"]
        else float(pop.livestock_heads)
    )
    Q_liv_raw = rec(
        "Q_liv_brut", SECTION, f"Besoin du cheptel sans plafond {year}",
        "Q_liv_brut = N * d_liv / 1000", {"N": N, "d_liv": liv["dotation_l_head_d"]},
        lambda N, d_liv: N * d_liv / 1000.0, "m3/d",
        "project.yaml population.livestock_heads ; "
        "etude_aep.demand.livestock.dotation_l_head_d (DEMO)",
    )  # fmt: skip
    Q_liv_cap = rec(
        "Q_liv_plafond", SECTION, f"Plafond du besoin du cheptel {year}",
        "Q_liv_plafond = c_liv / 100 * Q_dom",
        {"c_liv": liv["cap_pct_of_domestic"], "Q_dom": Q_dom},
        lambda c_liv, Q_dom: c_liv / 100.0 * Q_dom, "m3/d",
        "etude_aep.demand.livestock.cap_pct_of_domestic (DEMO)",
    )  # fmt: skip
    Q_liv = rec(
        "Q_liv", SECTION, f"Besoin du cheptel retenu {year}",
        "Q_liv = min(Q_liv_brut, Q_liv_plafond)",
        {"Q_liv_brut": Q_liv_raw, "Q_liv_plafond": Q_liv_cap}, lambda Q_liv_brut, Q_liv_plafond:
        min(Q_liv_brut, Q_liv_plafond), "m3/d", note="Valeurs DEMO, non données par l'étude.",
    )  # fmt: skip
    Q_cons = rec(
        "Q_cons", SECTION, f"Consommation moyenne {year}", "Q_cons = Q_dom + Q_liv",
        {"Q_dom": Q_dom, "Q_liv": Q_liv}, lambda Q_dom, Q_liv: Q_dom + Q_liv, "m3/d",
    )  # fmt: skip
    Q_moy = rec(
        "Q_moy", SECTION, f"Besoin moyen journalier (pertes comprises) {year}",
        "Q_moy = Q_cons * (1 + p / 100)", {"Q_cons": Q_cons, "p": d["losses_pct"]},
        mean_day, "m3/d", "etude_aep.demand.losses_pct (DEMO)",
    )  # fmt: skip
    Q_jmax = rec(
        "Q_jmax", SECTION, f"Besoin du jour de pointe {year}", "Q_jmax = Kj * Q_moy",
        {"Kj": d["peak_day_coef"], "Q_moy": Q_moy}, peak_day, "m3/d",
        "etude_aep.demand.peak_day_coef (DEMO)",
    )  # fmt: skip
    Q_jmax_l_s = rec(
        "Q_jmax_l_s", SECTION, f"Débit moyen du jour de pointe {year}", "q = Q_jmax / 86.4",
        {"Q_jmax": Q_jmax}, lambda Q_jmax: Q_jmax / 86.4, "L/s",
    )  # fmt: skip
    V_an = rec(
        "V_an", SECTION, f"Consommation annuelle {year}", "V_an = j * Q_moy",
        {"j": d["days_per_year"], "Q_moy": Q_moy}, lambda j, Q_moy: j * Q_moy, "m3",
        "etude_aep.demand.days_per_year",
    )  # fmt: skip
    q = project.pumping.design_q_l_s
    hours = "H = Q / (q_p * 3.6)"
    H_moy = rec(
        "H_moy", SECTION, f"Durée de pompage du jour moyen {year}", hours,
        {"Q": Q_moy, "q_p": q}, lambda Q, q_p: Q / (q_p * 3.6), "h/d",
        "project.yaml pumping.design_q_l_s",
    )  # fmt: skip
    H_jmax = rec(
        "H_jmax", SECTION, f"Durée de pompage du jour de pointe {year}", hours,
        {"Q": Q_jmax, "q_p": q}, lambda Q, q_p: Q / (q_p * 3.6), "h/d",
        "project.yaml pumping.design_q_l_s",
    )  # fmt: skip
    implied = None
    if year in dem.mean_daily_m3:
        implied = rec(
            "implicite", SECTION,
            f"Part du besoin moyen de l'étude non expliquée par le besoin domestique {year}",
            "Q_impl = Q_moy_etude - Q_dom",
            {"Q_moy_etude": dem.mean_daily_m3[year], "Q_dom": Q_dom},
            lambda Q_moy_etude, Q_dom: Q_moy_etude - Q_dom, "m3/d",
            "project.yaml demand.mean_daily_m3",
            note="Cheptel et pertes de l'étude réunis : le rapport ne les donne pas séparément.",
        )  # fmt: skip
    return DemandYear(
        year=year, n_years=n, P_agg=P_agg, P_disp=P_disp, P_total=P_total, d_agg_l_d=d_agg,
        d_disp_l_d=d_disp, Q_dom_m3_d=Q_dom, Q_liv_m3_d=Q_liv, Q_cons_m3_d=Q_cons, Q_moy_m3_d=Q_moy,
        Q_jmax_m3_d=Q_jmax, Q_jmax_l_s=Q_jmax_l_s, V_an_m3=V_an, H_moy_h=H_moy, H_jmax_h=H_jmax,
        implied_extra_m3_d=implied,
    ), rec.steps  # fmt: skip


def monthly_pumping(
    year: int,
    annual_m3: float,
    pct_by_month: Mapping[str, float],
    q_l_s: float,
    months: list[Mapping[str, Any]],
    basis: Basis,
    reference: str,
) -> tuple[MonthlyPumping, list[CalcStep]]:
    """Daily volume and pumping hours of each month: Q_m = V_an pct / 100 / days_m."""
    missing = [m["code"] for m in months if m["code"] not in pct_by_month]
    if missing:
        raise ValueError(f"répartition mensuelle {year} : mois absents {', '.join(missing)}")
    rec = Recorder(f"M11.DEM.MOIS.{basis}.{year}", REF)
    origin = "de l'étude" if basis == "ETUDE" else "calculée"
    rows = []
    for m in months:
        code, label, days = m["code"], m["label"], int(m["days"])
        Q = rec(
            f"{code}.Q", SECTION,
            f"Volume journalier moyen de {label} {year} (consommation annuelle {origin})",
            "Q_m = V_an * pct / 100 / j_m",
            {"V_an": annual_m3, "pct": pct_by_month[code], "j_m": days},
            lambda V_an, pct, j_m: V_an * pct / 100.0 / j_m, "m3/d",
            f"{reference} ; etude_aep.demand.months",
        )  # fmt: skip
        H = rec(
            f"{code}.H", SECTION, f"Durée de pompage de {label} {year}", "H_m = Q_m / (q_p * 3.6)",
            {"Q_m": Q, "q_p": q_l_s}, lambda Q_m, q_p: Q_m / (q_p * 3.6), "h/d",
            "project.yaml pumping.design_q_l_s",
        )  # fmt: skip
        rows.append(
            MonthRow(
                code=code, label=label, days=days, pct=pct_by_month[code], daily_m3=Q, pump_hours=H
            )
        )
    peak = max(rows, key=lambda r: r.pump_hours)
    rec.info(
        "max", SECTION, f"Mois le plus chargé {year}",
        f"{peak.label} : {peak.daily_m3:.2f} m3/j, {peak.pump_hours:.2f} h de pompage",
    )  # fmt: skip
    return MonthlyPumping(
        year=year, basis=basis, annual_m3=annual_m3, q_l_s=q_l_s, months=rows,
        max_daily_m3=peak.daily_m3, max_hours=peak.pump_hours,
    ), rec.steps  # fmt: skip


def compare_value(
    key: str,
    label: str,
    year: int,
    ours: float,
    study: float,
    cfg: Mapping[str, Any],
    note: str = "",
) -> tuple[Comparison, CalcStep]:
    """Ours vs study: écart % and status from etude_aep.demand.compare."""
    c = cfg["demand"]["compare"]
    rec = Recorder("M11.DEM.CMP", REF)
    diff = rec(
        f"{key}.{year}", SECTION, f"Écart avec l'étude : {label} {year}",
        "ecart = (calcul - etude) / etude * 100", {"calcul": ours, "etude": study},
        lambda calcul, etude: (calcul - etude) / etude * 100.0, "%",
        "project.yaml ; etude_aep.demand.compare", note,
    )  # fmt: skip
    if abs(diff) <= c["tol_pct"]:
        status: Status = "reproduit"
    elif abs(diff) <= c["approx_pct"]:
        status = "approché"
    else:
        status = "non reproduit"
    text = (
        note
        if status != "non reproduit"
        else " ".join(filter(None, [note, c["reason_not_reproduced"]]))
    )
    step = rec.steps[0].model_copy(update={"note": f"{status} ; {text}".rstrip(" ;")})
    return Comparison(
        key=key, label=label, year=year, ours=ours, study=study, diff_pct=diff, status=status,
        note=text,
    ), step  # fmt: skip


def run(
    project: ProjectData, cfg: Mapping[str, Any] | None = None
) -> tuple[DemandResult, list[CalcStep]]:
    """Every year of the dotations, monthly pumping (study's and our annual volume), comparison."""
    cfg = load_config("etude_aep") if cfg is None else cfg
    dem, pump = project.demand, project.pumping
    months = cfg["demand"]["months"]
    pct = {m["code"]: p for m, p in zip(months, dem.monthly_distribution_pct, strict=True)}
    q = pump.design_q_l_s
    years_of = dem.dotation_grouped_l_d
    years = (
        sorted(years_of)
        if isinstance(years_of, Mapping)
        else [project.horizon_start, project.horizon_end]
    )
    steps: list[CalcStep] = []
    out: dict[int, DemandYear] = {}
    monthly: list[MonthlyPumping] = []
    comparisons: list[Comparison] = []

    def compare(key: str, label: str, year: int, ours: float, study: float, note: str = "") -> None:
        c, s = compare_value(key, label, year, ours, study, cfg, note)
        comparisons.append(c)
        steps.append(s)

    for y in years:
        dy, s = demand_year(project, y, cfg)
        out[y] = dy
        steps += s
        if y in dem.annual_m3:
            mp, s = monthly_pumping(
                y, dem.annual_m3[y], pct, q, months, "ETUDE", "project.yaml demand.annual_m3"
            )
            monthly.append(mp)
            steps += s
        mp, s = monthly_pumping(y, dy.V_an_m3, pct, q, months, "CALC", f"M11.DEM.{y}.V_an")
        monthly.append(mp)
        steps += s
        if y in dem.mean_daily_m3:
            compare("Q_moy", "besoin moyen journalier", y, dy.Q_moy_m3_d, dem.mean_daily_m3[y])
        if y in dem.peak_day_m3_d:
            compare("Q_jmax", "besoin du jour de pointe", y, dy.Q_jmax_m3_d, dem.peak_day_m3_d[y])
        if y in dem.peak_day_m3_d and y in dem.mean_daily_m3:
            k_study = dem.peak_day_m3_d[y] / dem.mean_daily_m3[y]
            compare(
                "Kj", "coefficient de pointe journalière (Q_jmax / Q_moy)", y,
                float(cfg["demand"]["peak_day_coef"]), k_study,
                f"étude : {dem.peak_day_m3_d[y]:g} / {dem.mean_daily_m3[y]:g} = {k_study:.3f} "
                "(rapport calculé, non utilisé ; Kj = valeur DEMO de la config)",
            )  # fmt: skip
        if y in dem.annual_m3:
            compare("V_an", "consommation annuelle", y, dy.V_an_m3, dem.annual_m3[y])
        if y in pump.hours_per_day:
            compare("H_moy", "durée de pompage du jour moyen", y, dy.H_moy_h, pump.hours_per_day[y])
            if y in dem.mean_daily_m3:
                h_study = dem.mean_daily_m3[y] / (q * 3.6)
                compare(
                    "H_moy_etude", "durée de pompage (volume moyen de l'étude / débit)", y, h_study,
                    pump.hours_per_day[y],
                    f"{dem.mean_daily_m3[y]:g} / ({q:g} × 3,6) = {h_study:.2f} h ; "
                    f"étude {pump.hours_per_day[y]:g} h",
                )  # fmt: skip
    return DemandResult(
        name=project.name, years=out, monthly=monthly, comparisons=comparisons, notes=project.notes
    ), steps


def run_demand(name: str, data_dir: Path) -> tuple[DemandResult, list[CalcStep]]:
    """project.yaml of data/real/<name>/ -> demand (loader steps M11.PRJ.* first)."""
    cfg = load_config("etude_aep")
    project, s0 = read_project(name, data_dir, cfg)
    res, s1 = run(project, cfg)
    return res, s0 + s1
