"""Reservoir behaviour over one day (spec_M11 §2.2). PROTOTYPE, not for construction.

Hour h = the interval [h, h+1) h; the volume of hour h is the volume at the end of that hour:
  consumption  c(h) = Q_j x pct(h) / 100                                   [m3]
  pumping      p(h) = Q_pompe x dt x m(h)      m = 1 if the pump runs     [m3]
  volume       V(h) = min(V_u, max(0, V(h-1) + p(h) - c(h)))               [m3]
The part above V_u is the « excédent » (overflow, or pump stopped by the float valve), the part
below 0 the « déficit » (demand not served). Checks (etude_aep.reservoir_behaviour.checks):
never empty (V_min > 0), minimum volume (V_min >= pct x V_u), time full, day repeatable
(V_fin >= V_init), no pumping in the STEG peak.

Two modes:
  - ETUDE: the pumping hours of the study (reservoir_behaviour.csv), reproduced as given;
  - AUTO: the engine proposes the pumping from the rules of `auto_schedule` (night window from
    start_hour, no pumping in the STEG peak, stop when full, day top-up), then both are compared.
Every value is a CalcStep (ids M11.RES.<case>.*, M11.RES.AUTO.<case>.*, M11.RES.CMP.<case>.*).
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.study_input import Inconsistency, ProjectData, read_project
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "2.2"
REF = "spec_M11 §2.2"
Mode = Literal["ETUDE", "AUTO"]


class StudyCase(BaseModel):
    """One case of the study's annex (input columns of reservoir_behaviour.csv only)."""

    case: str
    daily_m3: float
    q_m3_h: float
    v_init_m3: float
    capacity_m3: float
    pump_hours: list[int]
    hours: list[int]  # order of the rows of the file


class HourRow(BaseModel):
    hour: int
    pct: float
    consumption_m3: float
    pump_on: bool
    pumping_m3: float
    volume_m3: float
    excess_m3: float
    deficit_m3: float
    peak: bool  # STEG peak hour


class CaseBehaviour(BaseModel):
    case: str
    mode: Mode
    daily_m3: float
    q_m3_h: float
    capacity_m3: float
    v_init_m3: float
    rows: list[HourRow]
    pump_hours: list[int]  # hours with the pump running (order of the day)
    windows: list[str]  # « 23 h – 3 h » (end excluded)
    starts: int
    hours_on: int  # hours with the pump running (whole hours)
    pumped_m3: float
    effective_hours: float  # pumped / Q
    v_min_m3: float
    hour_min: int
    v_end_m3: float
    full_hours: float
    first_full_hour: int | None
    excess_m3: float
    deficit_m3: float
    peak_hours_on: int
    v_crit_m3: float
    never_empty: bool
    min_volume_ok: bool
    full_ok: bool
    cycle_ok: bool
    peak_ok: bool


class ScheduleComparison(BaseModel):
    case: str
    study_hours_on: int
    auto_hours_on: int
    study_effective_hours: float
    auto_effective_hours: float
    study_v_min_m3: float
    auto_v_min_m3: float
    study_never_empty: bool
    auto_never_empty: bool
    study_peak_hours_on: int
    auto_peak_hours_on: int
    study_windows: list[str]
    auto_windows: list[str]


class ReservoirResult(BaseModel):
    name: str
    hourly_pct: dict[int, float]
    cases: list[CaseBehaviour]
    auto: list[CaseBehaviour]
    comparisons: list[ScheduleComparison]
    notes: list[Inconsistency]
    remarks: list[str]


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #


def day_hours(cfg: Mapping[str, Any]) -> list[int]:
    """Hours of the day in the order of the table, from `first_hour`."""
    r = cfg["reservoir_behaviour"]
    n = int(r["hours_per_day"])
    return [(int(r["first_hour"]) + i) % n for i in range(n)]


def peak_hours(cfg: Mapping[str, Any]) -> set[int]:
    """STEG peak [start, end) as a set of hours (wraps over midnight)."""
    r = cfg["reservoir_behaviour"]
    n = int(r["hours_per_day"])
    a, b = (int(x) for x in r["auto_schedule"]["steg_peak_h"])
    return {(a + i) % n for i in range((b - a) % n)}


def windows(on: Iterable[int], order: list[int]) -> list[str]:
    """Contiguous runs of the pump in the order of the day: « 15 h – 20 h » (end excluded).
    A run that crosses the end of the table and its start is one window (the day repeats)."""
    on = set(on)
    n = len(order)
    flags = [h in on for h in order]
    if not any(flags):
        return []
    if all(flags):
        return [f"{order[0]} h – {order[0]} h (24 h)"]
    start = next(i for i in range(n) if flags[i] and not flags[i - 1])  # a run start
    runs: list[str] = []
    i = start
    for _ in range(n):
        if flags[i % n] and not flags[(i - 1) % n]:
            j = i
            while flags[j % n]:
                j += 1
            runs.append(f"{order[i % n]} h – {order[j % n]} h")
        i += 1
    return runs


def _hh(h: int) -> str:
    return f"{h:02d}h"


# --------------------------------------------------------------------------- #
# Simulation
# --------------------------------------------------------------------------- #


def simulate(
    case: str,
    daily_m3: float,
    pct_by_hour: Mapping[int, float],
    q_m3_h: float,
    capacity_m3: float,
    v_init_m3: float,
    cfg: Mapping[str, Any],
    pump_hours: Iterable[int] | None = None,
) -> tuple[CaseBehaviour, list[CalcStep]]:
    """One day of the tank. `pump_hours` given = mode ETUDE (the study's schedule, as it is);
    None = mode AUTO (rules of etude_aep.reservoir_behaviour.auto_schedule)."""
    r = cfg["reservoir_behaviour"]
    auto = r["auto_schedule"]
    eps = float(r["volume_eps_m3"])
    dt = float(r["time_step_h"])
    mode: Mode = "ETUDE" if pump_hours is not None else "AUTO"
    schedule = set(int(h) for h in pump_hours) if pump_hours is not None else set()
    order = day_hours(cfg)
    peak = peak_hours(cfg)
    if not set(pct_by_hour) <= set(order):
        raise ValueError(f"répartition horaire : heures hors de 0-23 {sorted(pct_by_hour)}")
    if not schedule <= set(order):
        raise ValueError(f"{case} : heures de pompage hors de 0-23 {sorted(schedule)}")
    prefix = f"M11.RES.{case}" if mode == "ETUDE" else f"M11.RES.AUTO.{case}"
    rec = Recorder(prefix, REF)
    label = "horaire de l'étude" if mode == "ETUDE" else "pompage proposé (mode automatique)"
    src_q = "reservoir_behaviour.csv pump_q_m3_h ; etude_aep.reservoir_behaviour.time_step_h"
    rows: list[HourRow] = []
    V = v_init_m3
    night = False  # AUTO without day top-up: inside the night window
    for h in order:
        hh = _hh(h)
        pct = float(pct_by_hour.get(h, 0.0))
        c = rec(
            f"{hh}.c", SECTION, f"Consommation de {h} h ({case})", "c = Q_j * pct / 100",
            {"Q_j": daily_m3, "pct": pct}, lambda Q_j, pct: Q_j * pct / 100.0, "m3",
            "reservoir_behaviour.csv cons_m3_day ; consumption_hourly_distribution.csv",
        )  # fmt: skip
        if mode == "ETUDE":
            m = 1 if h in schedule else 0
            p = rec(
                f"{hh}.p", SECTION, f"Pompage de {h} h ({case}, {label})", "p = Q_p * dt * m",
                {"Q_p": q_m3_h, "dt": dt, "m": m}, lambda Q_p, dt, m: Q_p * dt * m, "m3",
                f"{src_q} ; reservoir_behaviour.csv pump_hours",
            )  # fmt: skip
        else:
            if h == int(auto["start_hour"]):
                night = True
            allowed = h not in peak and (bool(auto["day_top_up"]) or night)
            if not allowed:
                why = "heure de pointe STEG" if h in peak else "hors de la fenêtre de nuit"
                p = rec(
                    f"{hh}.p", SECTION, f"Pompage de {h} h ({case}, {label})", "p = 0", {},
                    lambda: 0.0, "m3", "etude_aep.reservoir_behaviour.auto_schedule",
                    note=f"Pompe arrêtée : {why}.",
                )  # fmt: skip
            elif auto["stop_when_full"]:
                p = rec(
                    f"{hh}.p", SECTION, f"Pompage de {h} h ({case}, {label})",
                    "p = min(Q_p * dt, max(0, V_u - V_prec + c))",
                    {"Q_p": q_m3_h, "dt": dt, "V_u": capacity_m3, "V_prec": V, "c": c},
                    lambda Q_p, dt, V_u, V_prec, c: min(Q_p * dt, max(0.0, V_u - V_prec + c)),
                    "m3", f"{src_q} ; etude_aep.reservoir_behaviour.auto_schedule.stop_when_full",
                )  # fmt: skip
            else:
                p = rec(
                    f"{hh}.p", SECTION, f"Pompage de {h} h ({case}, {label})", "p = Q_p * dt",
                    {"Q_p": q_m3_h, "dt": dt}, lambda Q_p, dt: Q_p * dt, "m3", src_q,
                )  # fmt: skip
            m = 1 if p > eps else 0
        V_prec = V
        V = rec(
            f"{hh}.V", SECTION, f"Volume à la fin de {h} h ({case})",
            "V = min(V_u, max(0, V_prec + p - c))",
            {"V_u": capacity_m3, "V_prec": V_prec, "p": p, "c": c},
            lambda V_u, V_prec, p, c: min(V_u, max(0.0, V_prec + p - c)), "m3",
            "reservoir_behaviour.csv capacity_m3, v_init_m3",
        )  # fmt: skip
        raw = V_prec + p - c
        e = d = 0.0
        if raw > capacity_m3 + eps:
            e = rec(
                f"{hh}.excedent", SECTION, f"Excédent de {h} h ({case})",
                "e = V_prec + p - c - V_u", {"V_prec": V_prec, "p": p, "c": c, "V_u": capacity_m3},
                lambda V_prec, p, c, V_u: V_prec + p - c - V_u, "m3",
                note="Volume non stocké : trop-plein ou arrêt de la pompe par le flotteur.",
            )  # fmt: skip
        if raw < -eps:
            d = rec(
                f"{hh}.deficit", SECTION, f"Déficit de {h} h ({case})", "d = c - V_prec - p",
                {"c": c, "V_prec": V_prec, "p": p}, lambda c, V_prec, p: c - V_prec - p, "m3",
                note="Demande non servie : le réservoir est vide.",
            )  # fmt: skip
        if mode == "AUTO" and night and V >= capacity_m3 - eps:
            night = False  # the night window ends when the tank is full
        rows.append(
            HourRow(
                hour=h, pct=pct, consumption_m3=c, pump_on=bool(m), pumping_m3=p, volume_m3=V,
                excess_m3=e, deficit_m3=d, peak=h in peak,
            )
        )  # fmt: skip
    return _summary(case, mode, daily_m3, q_m3_h, capacity_m3, v_init_m3, rows, rec, cfg)


def _summary(
    case: str,
    mode: Mode,
    daily_m3: float,
    q_m3_h: float,
    capacity_m3: float,
    v_init_m3: float,
    rows: list[HourRow],
    rec: Recorder,
    cfg: Mapping[str, Any],
) -> tuple[CaseBehaviour, list[CalcStep]]:
    r = cfg["reservoir_behaviour"]
    eps = float(r["volume_eps_m3"])
    chk = r["checks"]
    order = [x.hour for x in rows]
    Vs = {f"V_{_hh(x.hour)}": x.volume_m3 for x in rows}
    ps = {f"p_{_hh(x.hour)}": x.pumping_m3 for x in rows}
    ms = {f"m_{_hh(x.hour)}": int(x.pump_on) for x in rows}
    msp = {k: v for k, v, x in zip(ms, ms.values(), rows, strict=True) if x.peak}

    def listed(d: Mapping[str, Any], f: str) -> str:
        return f"{f}({', '.join(d)})" if d else f"{f}()"

    V_min = rec(
        "V_min", SECTION, f"Volume minimal de la journée ({case})", "V_min = " + listed(Vs, "min"),
        Vs, lambda **v: min(v.values()), "m3",
    )  # fmt: skip
    low = min(rows, key=lambda x: x.volume_m3)
    rec.info(
        "heure_min", SECTION, f"Heure du volume minimal ({case})",
        f"V_min = {V_min:.3f} m3 à la fin de {low.hour} h",
    )  # fmt: skip
    P = rec(
        "P", SECTION, f"Volume pompé dans la journée ({case})", "P = " + listed(ps, "sum"), ps,
        lambda **v: sum(v.values()), "m3",
    )  # fmt: skip
    n_on = rec(
        "n_marche", SECTION, f"Heures de marche de la pompe ({case})",
        "n_marche = " + listed(ms, "sum"), ms, lambda **v: sum(v.values()), "h",
        note="Heures entières où la pompe tourne, même si le flotteur l'arrête avant la fin.",
    )  # fmt: skip
    n_peak = rec(
        "n_pointe", SECTION, f"Heures de marche en pointe STEG ({case})",
        "n_pointe = " + listed(msp, "sum"), msp, lambda **v: sum(v.values()), "h",
        "etude_aep.reservoir_behaviour.auto_schedule.steg_peak_h",
    )  # fmt: skip
    E = rec(
        "excedent", SECTION, f"Excédent total de la journée ({case})", "E = sum(e)",
        {"e": sum(x.excess_m3 for x in rows)}, lambda e: e, "m3",
    )  # fmt: skip
    D = rec(
        "deficit", SECTION, f"Déficit total de la journée ({case})", "D = sum(d)",
        {"d": sum(x.deficit_m3 for x in rows)}, lambda d: d, "m3",
    )  # fmt: skip
    H_eff = rec(
        "H_eff", SECTION, f"Durée de pompage équivalente au volume stocké ({case})",
        "H_eff = (P - E) / Q_p", {"P": P, "E": E, "Q_p": q_m3_h},
        lambda P, E, Q_p: (P - E) / Q_p, "h",
        note="Le volume pompé qui ne tient pas dans le réservoir (excédent) n'est pas compté.",
    )  # fmt: skip
    full_flags = {f"plein_{_hh(x.hour)}": int(x.volume_m3 >= capacity_m3 - eps) for x in rows}
    n_full = rec(
        "n_plein", SECTION, f"Durée où le réservoir est plein ({case})",
        "n_plein = " + listed(full_flags, "sum") + " * dt",
        {**full_flags, "dt": float(r["time_step_h"])},
        lambda dt, **v: sum(v.values()) * dt, "h",
        note="Heures dont le volume de fin est V_u.",
    )  # fmt: skip
    first_full = next((x.hour for x in rows if x.volume_m3 >= capacity_m3 - eps), None)
    rec.info(
        "premier_plein", SECTION, f"Première heure où le réservoir est plein ({case})",
        f"plein à la fin de {first_full} h" if first_full is not None else "jamais plein",
    )  # fmt: skip
    V_crit = rec(
        "V_crit", SECTION, f"Volume minimal admis ({case})", "V_crit = k / 100 * V_u",
        {"k": float(chk["min_volume_pct_of_useful"]), "V_u": capacity_m3},
        lambda k, V_u: k / 100.0 * V_u, "m3",
        "etude_aep.reservoir_behaviour.checks.min_volume_pct_of_useful (DEMO)",
    )  # fmt: skip
    never_empty = rec.check(
        "jamais_vide", SECTION, f"Le réservoir ne se vide jamais ({case})", "V_min > 0",
        V_min, 0.0, "m3", "V_min", "0", sense=">",
        note=f"déficit total {D:.3f} m3",
    )  # fmt: skip
    min_ok = rec.check(
        "volume_min", SECTION, f"Volume minimal conservé ({case})", "V_min >= V_crit",
        V_min, V_crit, "m3", "V_min", "V_crit", sense=">=",
        reference="etude_aep.reservoir_behaviour.checks.min_volume_pct_of_useful (DEMO)",
    )  # fmt: skip
    full_ok = rec.check(
        "temps_plein", SECTION, f"Le réservoir se remplit dans la journée ({case})",
        "n_plein >= n_plein_min", n_full, float(chk["min_full_hours"]), "h", "n_plein",
        "n_plein_min", sense=">=",
        reference="etude_aep.reservoir_behaviour.checks.min_full_hours (DEMO)",
    )  # fmt: skip
    V_end = rows[-1].volume_m3
    cycle_ok = rec.check(
        "cycle", SECTION, f"Journée répétable : volume de fin >= volume initial ({case})",
        "V_fin >= V_init", V_end, v_init_m3 - eps, "m3", "V_fin", "V_init", sense=">=",
        reference="etude_aep.reservoir_behaviour.volume_eps_m3",
        note=f"V_init = {v_init_m3:g} m3, moins le zéro numérique {eps:g} m3",
    )  # fmt: skip
    peak_ok = rec.check(
        "pointe_STEG", SECTION, f"Pas de pompage en heure de pointe STEG ({case})",
        "n_pointe <= 0", float(n_peak), 0.0, "h", "n_pointe", "0",
        reference="etude_aep.reservoir_behaviour.auto_schedule.steg_peak_h ; "
        "project.yaml pumping.steg_peak_avoidance",
        note="Heure h = intervalle [h, h+1) ; pointe [19 h, 23 h) : 19, 20, 21, 22 h.",
    )  # fmt: skip
    on = [x.hour for x in rows if x.pump_on]
    w = windows(on, order)
    return CaseBehaviour(
        case=case, mode=mode, daily_m3=daily_m3, q_m3_h=q_m3_h, capacity_m3=capacity_m3,
        v_init_m3=v_init_m3, rows=rows, pump_hours=on, windows=w, starts=len(w),
        hours_on=int(n_on), pumped_m3=P, effective_hours=H_eff, v_min_m3=V_min,
        hour_min=low.hour, v_end_m3=V_end, full_hours=n_full, first_full_hour=first_full,
        excess_m3=E, deficit_m3=D, peak_hours_on=int(n_peak), v_crit_m3=V_crit,
        never_empty=never_empty, min_volume_ok=min_ok, full_ok=full_ok, cycle_ok=cycle_ok,
        peak_ok=peak_ok,
    ), rec.steps  # fmt: skip


def compare_schedules(
    study: CaseBehaviour, auto: CaseBehaviour
) -> tuple[ScheduleComparison, list[CalcStep]]:
    """Proposed pumping vs the study's: hours, minimum volume, never empty."""
    rec = Recorder(f"M11.RES.CMP.{study.case}", REF)
    rec(
        "dH", SECTION, f"Heures de marche : proposé - étude ({study.case})",
        "dH = n_auto - n_etude", {"n_auto": auto.hours_on, "n_etude": study.hours_on},
        lambda n_auto, n_etude: n_auto - n_etude, "h",
        note=f"étude : {', '.join(study.windows) or 'aucune'} ; "
        f"proposé : {', '.join(auto.windows) or 'aucune'}",
    )  # fmt: skip
    rec(
        "dH_eff", SECTION, f"Durée équivalente : proposé - étude ({study.case})",
        "dH_eff = H_auto - H_etude",
        {"H_auto": auto.effective_hours, "H_etude": study.effective_hours},
        lambda H_auto, H_etude: H_auto - H_etude, "h",
    )  # fmt: skip
    rec(
        "dV_min", SECTION, f"Volume minimal : proposé - étude ({study.case})",
        "dV_min = V_auto - V_etude", {"V_auto": auto.v_min_m3, "V_etude": study.v_min_m3},
        lambda V_auto, V_etude: V_auto - V_etude, "m3",
    )  # fmt: skip
    rec.info(
        "jamais_vide", SECTION, f"Jamais vide : étude / proposé ({study.case})",
        f"étude : {'oui' if study.never_empty else 'non'} ; "
        f"proposé : {'oui' if auto.never_empty else 'non'}",
    )  # fmt: skip
    return ScheduleComparison(
        case=study.case, study_hours_on=study.hours_on, auto_hours_on=auto.hours_on,
        study_effective_hours=study.effective_hours, auto_effective_hours=auto.effective_hours,
        study_v_min_m3=study.v_min_m3, auto_v_min_m3=auto.v_min_m3,
        study_never_empty=study.never_empty, auto_never_empty=auto.never_empty,
        study_peak_hours_on=study.peak_hours_on, auto_peak_hours_on=auto.peak_hours_on,
        study_windows=study.windows, auto_windows=auto.windows,
    ), rec.steps  # fmt: skip


# --------------------------------------------------------------------------- #
# Files of a project
# --------------------------------------------------------------------------- #


def _rows(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def read_hourly_distribution(path: Path) -> dict[int, float]:
    """consumption_hourly_distribution.csv: hour, pct_of_daily -> {hour: %}."""
    out: dict[int, float] = {}
    for r in _rows(Path(path)):
        h = int(r["hour"])
        if h in out:
            raise ValueError(f"{Path(path).name} : heure {h} donnée deux fois")
        out[h] = float(r["pct_of_daily"])
    return out


_CASE_COLUMNS = ("cons_m3_day", "pump_q_m3_h", "v_init_m3", "capacity_m3", "pump_hours")


def read_cases(path: Path) -> list[StudyCase]:
    """reservoir_behaviour.csv: input columns only (expected_v_m3 is never read)."""
    by_case: dict[str, list[dict[str, str]]] = {}
    for r in _rows(Path(path)):
        by_case.setdefault(r["case"], []).append(r)
    cases = []
    for name, rows in by_case.items():
        for col in _CASE_COLUMNS:
            if len({r[col] for r in rows}) != 1:
                raise ValueError(
                    f"{Path(path).name} : {name}, colonne {col} différente selon l'heure"
                )
        r0 = rows[0]
        cases.append(
            StudyCase(
                case=name, daily_m3=float(r0["cons_m3_day"]), q_m3_h=float(r0["pump_q_m3_h"]),
                v_init_m3=float(r0["v_init_m3"]), capacity_m3=float(r0["capacity_m3"]),
                pump_hours=[int(h) for h in r0["pump_hours"].split(";") if h.strip()],
                hours=[int(r["hour"]) for r in rows],
            )
        )  # fmt: skip
    return cases


def check_distribution(pct: Mapping[int, float], cfg: Mapping[str, Any]) -> list[CalcStep]:
    r = cfg["reservoir_behaviour"]
    rec = Recorder("M11.RES.REPART", REF)
    vals = {f"pct_{_hh(h)}": v for h, v in sorted(pct.items())}
    total = rec(
        "somme", SECTION, "Somme de la répartition horaire de la consommation",
        f"S = sum({', '.join(vals)})", vals, lambda **v: sum(v.values()), "%",
        r["hourly_distribution_file"],
    )  # fmt: skip
    rec.check(
        "somme_100", SECTION, "Répartition horaire complète (100 %)", "abs(S - 100) <= tol",
        abs(total - 100.0), float(r["pct_sum_tol"]), "%", "abs(S - 100)", "tol",
        reference="etude_aep.reservoir_behaviour.pct_sum_tol",
    )  # fmt: skip
    return rec.steps


def _case_data_steps(c: StudyCase, project: ProjectData, cfg: Mapping[str, Any]) -> list[CalcStep]:
    """The case's capacity and pump flow vs project.yaml, day volume / mean day (shown only)."""
    tol = float(cfg["project_file"]["consistency_tol_rel"])
    rec = Recorder(f"M11.RES.{c.case}", REF)
    V_u = float(project.raw["reservoir"]["volume_useful_m3"])
    rec.check(
        "V_u_coherent", SECTION, f"Capacité du cas = volume utile de project.yaml ({c.case})",
        "abs(V_cas - V_u) / V_u <= tol", abs(c.capacity_m3 - V_u) / V_u, tol, "-",
        "abs(V_cas - V_u) / V_u", "tol",
        reference="reservoir_behaviour.csv capacity_m3 ; project.yaml reservoir.volume_useful_m3",
        note=f"V_cas = {c.capacity_m3:g} m3 ; V_u = {V_u:g} m3 (note INCONSISTENT : 50 / 20 m3)",
    )  # fmt: skip
    q = project.pumping.design_q_l_s * 3.6
    rec.check(
        "Q_coherent", SECTION, f"Débit de pompe du cas = débit de project.yaml ({c.case})",
        "abs(Q_cas - Q_p) / Q_p <= tol", abs(c.q_m3_h - q) / q, tol, "-",
        "abs(Q_cas - Q_p) / Q_p", "tol",
        reference="reservoir_behaviour.csv pump_q_m3_h ; project.yaml pumping.design_q_l_s",
        note=f"Q_cas = {c.q_m3_h:g} m3/h ; Q_p = {q:g} m3/h",
    )  # fmt: skip
    m = re.search(cfg["reservoir_behaviour"]["case_year_pattern"], c.case)
    annual = project.demand.annual_m3
    if m and int(m[1]) in annual:
        y = int(m[1])
        rec(
            "k_jour", SECTION, f"Volume du jour du cas / jour moyen {y} ({c.case})",
            "k = Q_j / (V_an / j)",
            {"Q_j": c.daily_m3, "V_an": annual[y], "j": cfg["demand"]["days_per_year"]},
            lambda Q_j, V_an, j: Q_j / (V_an / j), "-",
            "reservoir_behaviour.csv cons_m3_day ; project.yaml demand.annual_m3",
            note="Lu dans l'étude (non utilisé pour calculer) : hiver ≈ 0,75, été ≈ 1,25 "
            "× jour moyen.",
        )  # fmt: skip
    return rec.steps


def run(
    cases: list[StudyCase],
    pct: Mapping[int, float],
    cfg: Mapping[str, Any],
) -> tuple[list[CaseBehaviour], list[CaseBehaviour], list[ScheduleComparison], list[CalcStep]]:
    """Each case: the study's schedule, the proposed one, the comparison."""
    steps = check_distribution(pct, cfg)
    study, auto, cmp = [], [], []
    for c in cases:
        s, st = simulate(
            c.case, c.daily_m3, pct, c.q_m3_h, c.capacity_m3, c.v_init_m3, cfg, c.pump_hours
        )
        a, sa = simulate(c.case, c.daily_m3, pct, c.q_m3_h, c.capacity_m3, c.v_init_m3, cfg)
        k, sk = compare_schedules(s, a)
        study.append(s)
        auto.append(a)
        cmp.append(k)
        steps += st + sa + sk
    return study, auto, cmp, steps


def _remarks(study: list[CaseBehaviour], cfg: Mapping[str, Any]) -> list[str]:
    """Pumping of the study in the STEG peak, under both readings of the hour of the annex."""
    a, b = (int(x) for x in cfg["reservoir_behaviour"]["auto_schedule"]["steg_peak_h"])
    n = int(cfg["reservoir_behaviour"]["hours_per_day"])
    peak = peak_hours(cfg)
    shifted = {(h + 1) % n for h in peak}  # hour h of the annex = [h-1, h)

    def hits(s: CaseBehaviour, hours: set[int]) -> str:
        return ", ".join(f"{h} h" for h in s.pump_hours if h in hours)

    first = [f"{s.case} ({hits(s, peak)})" for s in study if hits(s, peak)]
    second = [f"{s.case} ({hits(s, shifted)})" for s in study if hits(s, shifted)]
    if not first and not second:
        return []
    return [
        f"Pointe STEG [{a} h, {b} h) : avec l'heure h = intervalle [h, h+1) (convention du "
        f"calcul), l'étude pompe en pointe dans {', '.join(first) or 'aucun cas'} ; si l'heure "
        f"h de l'annexe désigne [h-1, h), c'est dans {', '.join(second) or 'aucun cas'}. "
        "Aucune des deux lectures ne respecte la règle dans les 4 cas : horaire de l'étude "
        "reproduit tel quel, non corrigé."
        if first and second
        else f"Pointe STEG [{a} h, {b} h) : l'étude pompe en pointe dans "
        f"{', '.join(first or second)} ; horaire reproduit tel quel, non corrigé."
    ]


def run_reservoir(name: str, data_dir: Path) -> tuple[ReservoirResult, list[CalcStep]]:
    """project.yaml + the study's cases of data/real/<name>/ -> behaviour (loader steps first)."""
    cfg = load_config("etude_aep")
    r = cfg["reservoir_behaviour"]
    project, s0 = read_project(name, data_dir, cfg)
    dist_file = project.demand.hourly_distribution or r["hourly_distribution_file"]
    pct = read_hourly_distribution(Path(data_dir) / dist_file)
    cases = read_cases(Path(data_dir) / r["cases_file"])
    s1: list[CalcStep] = []
    for c in cases:
        s1 += _case_data_steps(c, project, cfg)
    study, auto, cmp, s2 = run(cases, pct, cfg)
    notes = [n for n in project.notes if n.key.startswith("reservoir.")]
    return ReservoirResult(
        name=name, hourly_pct=dict(pct), cases=study, auto=auto, comparisons=cmp, notes=notes,
        remarks=_remarks(study, cfg),
    ), s0 + s1 + s2  # fmt: skip
