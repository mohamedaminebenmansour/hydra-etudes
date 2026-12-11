"""Scenario « et si… » of a project: a few values changed on a child copy (docs/spec_simulation.md §2).

The scenario never computes: it says which values of the project change, with their origin and
source. Applying it gives a new Project (pure); the engine is run elsewhere (service.py).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hydra_etudes.projet.model import ID_RE, Project
from hydra_etudes.projet.repository import ProjectError
from hydra_etudes.projet.sourced import Sourced, as_sourced


class Changement(BaseModel):
    """One value of the project replaced in the scenario."""

    model_config = ConfigDict(extra="forbid")

    cible: str  # `<ouvrage>.<clé>` or `data.<bloc>.<clé>` (projet.workflow paths)
    valeur: Sourced

    @field_validator("valeur", mode="before")
    @classmethod
    def _sourced(cls, v: Any) -> Any:
        return as_sourced(v)


class Scenario(BaseModel):
    """The scenario file simulation/<id>.yaml."""

    model_config = ConfigDict(extra="forbid")

    id: str
    titre: str
    question: str = ""
    ouvrage: str
    changements: list[Changement] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError(f"identifiant de scénario {v!r} : minuscules, chiffres et '-'")
        return v

    def to_yaml(self) -> dict[str, Any]:
        return {
            "id": self.id, "titre": self.titre, "question": self.question, "ouvrage": self.ouvrage,
            "changements": [{"cible": c.cible, "valeur": c.valeur.to_yaml()} for c in self.changements],
        }  # fmt: skip


def check(p: Project, s: Scenario) -> list[str]:
    """French errors that stop the scenario (target absent, same value, AI not accepted)."""
    from hydra_etudes.projet.workflow import get_value

    errors: list[str] = []
    try:
        o = p.ouvrage(s.ouvrage)
    except KeyError:
        return [f"ouvrage {s.ouvrage!r} absent du projet"]
    if not s.changements:
        errors.append("aucun changement : le scénario serait identique à la base")
    seen: set[str] = set()
    for c in s.changements:
        if c.cible in seen:
            errors.append(f"{c.cible} : changé deux fois")
        seen.add(c.cible)
        try:
            base = get_value(p, c.cible)
        except ProjectError:
            keys = ", ".join(sorted(o.data)) or "aucune"
            errors.append(f"{c.cible} : valeur absente du projet (valeurs de l'ouvrage {o.id} : {keys})")
            continue
        if not c.cible.startswith(("data.", f"{s.ouvrage}.")):
            errors.append(f"{c.cible} : valeur d'un autre ouvrage que {s.ouvrage!r}")
        if base.value == c.valeur.value:
            errors.append(f"{c.cible} : même valeur que la base ({base.value!r})")
        if not c.valeur.usable:
            errors.append(f"{c.cible} : proposé par l'IA, à valider avant le calcul")
    return errors


def apply(p: Project, s: Scenario) -> Project:
    """The project with the scenario's values (ProjectError when `check` finds a problem)."""
    from hydra_etudes.projet.workflow import set_value

    errors = check(p, s)
    if errors:
        raise ProjectError(errors)
    for c in s.changements:
        p = set_value(p, c.cible, c.valeur)
    return p
