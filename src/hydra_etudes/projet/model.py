"""Project model (project.yaml, format config/projects.yaml `format`)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hydra_etudes.config import load_config
from hydra_etudes.projet.sourced import Sourced, as_sourced

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _cfg() -> dict[str, Any]:
    return load_config("projects")


class FileRef(BaseModel):
    """A file of inputs/ (path relative to inputs/, forward slashes)."""

    model_config = ConfigDict(extra="forbid")

    path: str
    kind: str = ""  # e.g. "profile.csv", "drawing", "folder"
    origin: str = "imported"
    source: str = ""  # where it came from (original file name, page, sender)
    sha256: str = ""

    @field_validator("path")
    @classmethod
    def _relative(cls, v: str) -> str:
        p = v.replace("\\", "/")
        if p.startswith("/") or ".." in p.split("/") or re.match(r"^[A-Za-z]:", p):
            raise ValueError(f"chemin {v!r} : relatif à inputs/, sans '..'")
        return p


class Ouvrage(BaseModel):
    """One structure or network studied by the project (a reservoir, a pipe, a network...)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str
    name: str = ""
    inputs: list[str] = Field(default_factory=list)  # paths of inputs/ this ouvrage reads
    data: dict[str, Sourced] = Field(default_factory=dict)  # values typed for this ouvrage

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError(f"identifiant d'ouvrage {v!r} : minuscules, chiffres et '-'")
        return v

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        kinds = _cfg()["ouvrage_kinds"]
        if v not in kinds:
            raise ValueError(f"type d'ouvrage {v!r} inconnu ({', '.join(kinds)})")
        return v

    @field_validator("data", mode="before")
    @classmethod
    def _data(cls, v: Any) -> Any:
        return {k: as_sourced(x) for k, x in (v or {}).items()}


class Project(BaseModel):
    """The whole project file."""

    model_config = ConfigDict(extra="forbid")

    format: str = Field(default_factory=lambda: _cfg()["format"])
    id: str
    name: str
    maitre_ouvrage: str = "Autre"
    mission: str = "APS"
    gouvernorat: str = ""
    delegation: str = ""
    epsg: int | None = None
    criteria_profile: str = Field(default_factory=lambda: _cfg()["criteria_profiles"]["default"])
    example: str = ""  # id of the example it was made from
    data: dict[str, dict[str, Sourced]] = Field(default_factory=dict)  # block -> key -> value
    ouvrages: list[Ouvrage] = Field(default_factory=list)
    files: list[FileRef] = Field(default_factory=list)

    @field_validator("format")
    @classmethod
    def _format(cls, v: str) -> str:
        if v != _cfg()["format"]:
            raise ValueError(f"format {v!r} non lu (attendu {_cfg()['format']!r})")
        return v

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError(f"identifiant de projet {v!r} : minuscules, chiffres et '-'")
        return v

    @field_validator("mission")
    @classmethod
    def _mission(cls, v: str) -> str:
        if v not in _cfg()["missions"]:
            raise ValueError(f"mission {v!r} inconnue ({', '.join(_cfg()['missions'])})")
        return v

    @field_validator("maitre_ouvrage")
    @classmethod
    def _owner(cls, v: str) -> str:
        known = _cfg()["maitres_ouvrage"]
        if v not in known:
            raise ValueError(f"maître d'ouvrage {v!r} inconnu ({', '.join(known)})")
        return v

    @field_validator("data", mode="before")
    @classmethod
    def _data(cls, v: Any) -> Any:
        if not isinstance(v, Mapping):
            return v
        return {b: {k: as_sourced(x) for k, x in (block or {}).items()} for b, block in v.items()}

    @model_validator(mode="after")
    def _consistent(self) -> Project:
        errors: list[str] = []
        ids = [o.id for o in self.ouvrages]
        for dup in sorted({i for i in ids if ids.count(i) > 1}):
            errors.append(f"ouvrage {dup!r} en double")
        paths = {f.path for f in self.files}
        for o in self.ouvrages:
            for p in o.inputs:
                if p not in paths:
                    errors.append(f"ouvrage {o.id!r} : fichier {p!r} absent de `files`")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    # ------------------------------------------------------------------ #
    def ouvrage(self, oid: str) -> Ouvrage:
        for o in self.ouvrages:
            if o.id == oid:
                return o
        raise KeyError(f"ouvrage {oid!r} absent du projet {self.id!r}")

    def values(self) -> list[tuple[str, Sourced]]:
        """Every Sourced value with its dotted path (`data.<block>.<key>`, `<ouvrage>.<key>`)."""
        out = [(f"data.{b}.{k}", v) for b, block in self.data.items() for k, v in block.items()]
        out += [(f"{o.id}.{k}", v) for o in self.ouvrages for k, v in o.data.items()]
        return out

    def pending(self) -> list[str]:
        """Values that need the engineer's acceptance before a run (AI proposals)."""
        return [path for path, v in self.values() if not v.usable]

    def to_confirm(self) -> list[str]:
        """Values whose origin says « à confirmer » (DEMO, defaults, AI)."""
        return [path for path, v in self.values() if v.to_confirm]

    def to_yaml(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "format": self.format, "id": self.id, "name": self.name,
            "maitre_ouvrage": self.maitre_ouvrage, "mission": self.mission,
            "gouvernorat": self.gouvernorat, "delegation": self.delegation, "epsg": self.epsg,
            "criteria_profile": self.criteria_profile, "example": self.example,
            "data": {b: {k: v.to_yaml() for k, v in blk.items()} for b, blk in self.data.items()},
            "ouvrages": [
                {"id": o.id, "kind": o.kind, "name": o.name, "inputs": list(o.inputs),
                 "data": {k: v.to_yaml() for k, v in o.data.items()}}
                for o in self.ouvrages
            ],
            "files": [f.model_dump() for f in self.files],
        }  # fmt: skip
        return out
