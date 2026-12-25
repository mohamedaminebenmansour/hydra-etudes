"""Contract of a connected tool: inputs, result, registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, ClassVar

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep


class OutilError(ValueError):
    """French messages for the user: value missing, file not usable, library absent."""

    def __init__(self, errors: str | list[str]) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__(" ; ".join(self.errors))


@dataclass(frozen=True)
class Entree:
    """What a tool receives: typed values, a file, and the values of the ouvrage if any."""

    values: Mapping[str, Any] = field(default_factory=dict)  # fields of config/outils.yaml, checked
    file: Path | None = None
    ouvrage: Mapping[str, Any] = field(default_factory=dict)  # key -> plain value
    override: Mapping[str, Any] = field(default_factory=dict)  # M10 values typed on a pipe ouvrage


@dataclass
class Tableau:
    titre: str
    colonnes: list[str]
    lignes: list[list[Any]]


@dataclass
class Resultat:
    outil: str
    titre: str
    resume: list[str]  # sentences, the answer first
    steps: list[CalcStep]
    tableaux: list[Tableau] = field(default_factory=list)
    remarques: list[str] = field(default_factory=list)

    @property
    def failed(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None and not s.check.ok]

    def to_json(self) -> dict[str, Any]:
        checks = [s for s in self.steps if s.check is not None]
        return {
            "outil": self.outil, "titre": self.titre, "version": OUTILS[self.outil].version(),
            "resume": self.resume, "remarques": self.remarques,
            "n_checks": len(checks), "failed": [s.id for s in self.failed],
            "steps": [s.model_dump() | {"display": s.display} for s in self.steps],
            "tableaux": [vars(t) for t in self.tableaux],
        }  # fmt: skip


class Outil(ABC):
    """One free tool. `run` never writes a file; the service does."""

    id: ClassVar[str]

    @property
    def conf(self) -> dict[str, Any]:
        return load_config("outils")["outils"][self.id]

    @property
    def settings(self) -> dict[str, Any]:
        return self.conf["settings"]

    def version(self) -> str:
        """Installed version of the library, '' when it is absent."""
        try:
            return metadata.version(self.conf["package"])
        except metadata.PackageNotFoundError:
            return ""

    @property
    def reference(self) -> str:
        return f"{self.conf['package']} {self.version()}".strip()

    @abstractmethod
    def run(self, e: Entree) -> Resultat: ...


OUTILS: dict[str, Outil] = {}


def register(cls: type[Outil]) -> type[Outil]:
    if cls.id not in load_config("outils")["outils"]:
        raise KeyError(f"outil {cls.id!r} absent de config/outils.yaml")
    OUTILS[cls.id] = cls()
    return cls


def check_values(tool: Outil, raw: Mapping[str, Any]) -> dict[str, Any]:
    """Typed values against the fields of the tool; defaults filled. Lists every error at once."""
    fields, out, errors = tool.conf["fields"], {}, []
    errors += [f"champ inconnu : {k}" for k in raw if k not in fields]
    for key, f in fields.items():
        v, name = raw.get(key), f["label"]
        if v is None or (isinstance(v, str) and not v.strip()):
            v = f.get("default")
        if v is None:
            if f.get("required"):
                errors.append(f"{name} : donnée manquante")
            continue
        kind = f.get("type", "number")
        if kind == "number":
            try:
                v = float(str(v).replace(",", "."))
            except ValueError:
                errors.append(f"{name} : nombre attendu, reçu {v!r}")
                continue
            if not f.get("min", v) <= v <= f.get("max", v):
                errors.append(f"{name} : {v:g} hors de l'intervalle {f['min']:g} à {f['max']:g} "
                              f"{f.get('unit', '')}".rstrip())  # fmt: skip
        elif kind == "choice" and v not in f["choices"]:
            errors.append(f"{name} : {v!r} inconnu ({', '.join(f['choices'])})")
        out[key] = v
    if errors:
        raise OutilError(errors)
    return out
