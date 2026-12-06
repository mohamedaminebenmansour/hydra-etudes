"""Description of an AEP project (spec_M11 §1): data/real/<name>/project.yaml -> ProjectData.

PROTOTYPE, not for construction. The file is read as it is: no value is corrected. Inconsistencies
are `INCONSISTENT` notes (`Inconsistency`), from two origins:
  - « config »: the known inconsistencies of the study's report, listed in config/etude_aep.yaml
    `projects.<name>.inconsistencies` (project.yaml carries them as comments only), each with the
    line of project.yaml that flags it. The value of `key` in project.yaml must still be `used`.
  - « détectée »: a value given twice in project.yaml (e.g. annual and mean daily volume) whose two
    forms differ by more than `project_file.consistency_tol_rel`. Each comparison is a CalcStep
    with a Check (ids M11.PRJ.*), passed or not.
The network files (nodes.csv, pipes.csv) stay read by project.py (`run_network`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, check

SECTION = "1"
Value = float | int | str


class Inconsistency(BaseModel):
    """One INCONSISTENT note: several values for one quantity, the one used and why."""

    model_config = ConfigDict(frozen=True)

    status: Literal["INCONSISTENT"] = "INCONSISTENT"
    key: str  # dotted key of project.yaml
    values: dict[str, Value]  # label -> value
    used: Value
    why: str
    source: str
    origin: Literal["config", "détectée"]


class Population(BaseModel):
    model_config = ConfigDict(extra="ignore")

    survey: str
    total: int
    agglomerated: int
    dispersed: int
    per_group: dict[str, int] = Field(default_factory=dict)
    growth_rate: float = Field(ge=0)
    livestock_heads: int = Field(default=0, ge=0)


class StudyDemand(BaseModel):
    """Section `demand` of project.yaml: dotations (inputs) and the study's results (compared)."""

    model_config = ConfigDict(extra="ignore")

    dotation_grouped_l_d: dict[int, float] | float
    dotation_dispersed_l_d: dict[int, float] | float
    monthly_distribution_pct: list[float]
    peak_day_m3_d: dict[int, float] = Field(default_factory=dict)
    annual_m3: dict[int, float] = Field(default_factory=dict)
    mean_daily_m3: dict[int, float] = Field(default_factory=dict)
    hourly_distribution: str | None = None


class Pumping(BaseModel):
    model_config = ConfigDict(extra="ignore")

    design_q_l_s: float = Field(gt=0)
    design_q_m3_h: float | None = None
    hours_per_day: dict[int, float] = Field(default_factory=dict)
    start_hour: int | None = None


class ProjectData(BaseModel):
    name: str
    title: str
    data_dir: str
    horizon_start: int
    horizon_end: int
    survey_year: int
    population: Population
    demand: StudyDemand
    pumping: Pumping
    raw: dict[str, Any]  # the whole file, for the next modules (source, reservoir, ...)
    notes: list[Inconsistency]


def per_year(value: Mapping[int, float] | float, year: int, key: str) -> float:
    """Value of a quantity given per year ({2002: 25, 2017: 36}) or once (20)."""
    if isinstance(value, Mapping):
        if year not in value:
            raise ValueError(f"project.yaml : {key} ne donne pas de valeur pour {year}")
        return float(value[year])
    return float(value)


def dotted(data: Mapping[str, Any], key: str) -> Any:
    node: Any = data
    for part in key.split("."):
        if not isinstance(node, Mapping) or part not in node:
            raise ValueError(f"project.yaml : clé {key!r} absente")
        node = node[part]
    return node


def _config_notes(raw: Mapping[str, Any], listed: list[Mapping[str, Any]]) -> list[Inconsistency]:
    notes = []
    for n in listed:
        actual = dotted(raw, n["key"])
        if actual != n["used"]:
            raise ValueError(
                f"etude_aep.yaml : la note INCONSISTENT de {n['key']!r} retient {n['used']!r}, "
                f"project.yaml donne {actual!r} : note à mettre à jour"
            )
        notes.append(
            Inconsistency(
                key=n["key"],
                values=dict(n["values"]),
                used=n["used"],
                why=n["why"],
                source=n["source"],
                origin="config",
            )  # fmt: skip
        )
    return notes


def _agree(
    id: str,
    title: str,
    key: str,
    given: float,
    computed: float,
    formula: str,
    tol: float,
    file: str,
) -> tuple[CalcStep, Inconsistency | None]:
    """Check |given - computed| / |computed| <= tol; above it, an INCONSISTENT note."""
    gap = abs(given - computed) / (abs(computed) or 1.0)
    s = check(
        f"M11.PRJ.{id}",
        f"Cohérence des données : {title}",
        "ecart <= tol",
        gap,
        tol,
        "-",
        f"{file} {key} ; etude_aep.project_file.consistency_tol_rel",
        lhs_symbol="ecart",
        rhs_symbol="tol",
        section=SECTION,
        note=f"{key} = {given:g} (donné) ; {formula} = {computed:.6g} (recalculé)",
    )
    if s.ok:
        return s, None
    return s, Inconsistency(
        key=key,
        values={"project.yaml": given, f"recalculé ({formula})": round(computed, 6)},
        used=given,
        why=f"Écart relatif {gap * 100:.2f} % > {tol * 100:g} % : la valeur de project.yaml est "
        "gardée telle quelle, aucune correction.",
        source=f"{file} {key} (contrôle M11.PRJ.{id})",
        origin="détectée",
    )


def _consistency(
    raw: Mapping[str, Any], pop: Population, dem: StudyDemand, pump: Pumping, cfg: Mapping[str, Any]
) -> tuple[list[CalcStep], list[Inconsistency]]:
    """Every value project.yaml gives twice, compared with its other form."""
    tol = float(cfg["project_file"]["consistency_tol_rel"])
    file = cfg["project_file"]["name"]
    days = float(cfg["demand"]["days_per_year"])
    pairs: list[tuple[str, str, str, float, float, str]] = [
        ("POP.total", "population totale = agglomérée + dispersée", "population.total",
         pop.total, pop.agglomerated + pop.dispersed, "agglomerated + dispersed"),
    ]  # fmt: skip
    if pop.per_group:
        pairs.append(
            ("POP.groupes", "population totale = somme des groupes", "population.total",
             pop.total, sum(pop.per_group.values()), "somme(per_group)")
        )  # fmt: skip
    pairs.append(
        ("DEM.pct", "somme de la répartition mensuelle = 100 %",
         "demand.monthly_distribution_pct", sum(dem.monthly_distribution_pct), 100.0, "100")
    )  # fmt: skip
    for y, annual in sorted(dem.annual_m3.items()):
        if y in dem.mean_daily_m3:
            pairs.append(
                (f"DEM.moyen.{y}", f"volume moyen journalier {y} = annuel / {days:g}",
                 f"demand.mean_daily_m3.{y}", dem.mean_daily_m3[y], annual / days,
                 f"annual_m3 / {days:g}")
            )  # fmt: skip
    demand_raw = raw.get("demand") or {}
    for k, v in demand_raw.items():
        m = re.fullmatch(r"peak_day_(\d{4})_l_s", str(k))
        if m and int(m[1]) in dem.peak_day_m3_d:
            y = int(m[1])
            pairs.append(
                (f"DEM.pointe_l_s.{y}", f"débit de pointe {y} en L/s = m3/j / 86,4",
                 f"demand.{k}", float(v), dem.peak_day_m3_d[y] / 86.4, "peak_day_m3_d / 86.4")
            )  # fmt: skip
    if pump.design_q_m3_h is not None:
        pairs.append(
            ("POMPE.q", "débit de pompage en m3/h = L/s x 3,6", "pumping.design_q_m3_h",
             pump.design_q_m3_h, pump.design_q_l_s * 3.6, "design_q_l_s * 3.6")
        )  # fmt: skip
    # hours of pumping = mean daily volume / pump flow (the study's 2017 values follow it)
    for y, hours in sorted(pump.hours_per_day.items()):
        if y in dem.mean_daily_m3:
            pairs.append(
                (f"POMPE.heures.{y}", f"heures de pompage {y} = volume moyen / débit",
                 f"pumping.hours_per_day.{y}", hours,
                 dem.mean_daily_m3[y] / (pump.design_q_l_s * 3.6),
                 "mean_daily_m3 / (design_q_l_s * 3.6)")
            )  # fmt: skip
    src = raw.get("source") or {}
    if {"drawdown_m", "dynamic_level_depth_m", "static_level_depth_m"} <= set(src):
        pairs.append(
            ("SOURCE.rabattement", "rabattement = niveau dynamique - niveau statique",
             "source.drawdown_m", float(src["drawdown_m"]),
             float(src["dynamic_level_depth_m"]) - float(src["static_level_depth_m"]),
             "dynamic_level_depth_m - static_level_depth_m")
        )  # fmt: skip
    dist = raw.get("distribution") or {}
    if "total_length_m" in dist and dist.get("by_DE_PN_m"):
        pairs.append(
            ("RESEAU.longueur", "longueur totale = somme des longueurs par DE / PN",
             "distribution.total_length_m", float(dist["total_length_m"]),
             float(sum(dist["by_DE_PN_m"].values())), "somme(by_DE_PN_m)")
        )  # fmt: skip
    steps: list[CalcStep] = []
    notes: list[Inconsistency] = []
    for id, title, key, given, computed, formula in pairs:
        s, note = _agree(id, title, key, float(given), float(computed), formula, tol, file)
        steps.append(s)
        if note is not None:
            notes.append(note)
    return steps, notes


def read_project(
    name: str, data_dir: Path, cfg: Mapping[str, Any] | None = None
) -> tuple[ProjectData, list[CalcStep]]:
    """Raises FileNotFoundError (no project.yaml) or ValueError (French, unreadable content)."""
    cfg = load_config("etude_aep") if cfg is None else cfg
    path = Path(data_dir) / cfg["project_file"]["name"]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} : le fichier doit contenir un dictionnaire")
    try:
        pop = Population.model_validate(raw["population"])
        dem = StudyDemand.model_validate(raw["demand"])
        pump = Pumping.model_validate(raw["pumping"])
        horizon = raw["project"]["horizon"]
    except KeyError as e:
        raise ValueError(f"{path.name} : section {e.args[0]!r} absente") from None
    survey = re.search(r"(\d{4})", pop.survey)
    if survey is None:
        raise ValueError(f"{path.name} : année du recensement illisible ({pop.survey!r})")
    months = len(cfg["demand"]["months"])
    if len(dem.monthly_distribution_pct) != months:
        raise ValueError(
            f"{path.name} : demand.monthly_distribution_pct doit avoir {months} valeurs"
        )
    project_cfg = (cfg.get("projects") or {}).get(name, {})
    notes = _config_notes(raw, project_cfg.get("inconsistencies") or [])
    steps, detected = _consistency(raw, pop, dem, pump, cfg)
    data = ProjectData(
        name=name,
        title=str(raw["project"].get("name", name)),
        data_dir=str(data_dir),
        horizon_start=int(horizon["start"]),
        horizon_end=int(horizon["end"]),
        survey_year=int(survey[1]),
        population=pop,
        demand=dem,
        pumping=pump,
        raw=raw,
        notes=notes + detected,
    )
    return data, steps
