"""Adapters of bureau d'études files (plan phase 5): one interface for every kind of file.

An adapter reads a file into a project (`read`) and/or writes files from a project (`write`).
Registry by key (config/exchange.yaml `adapters`), like the runners of projet/ouvrages.py. The
engine never calculates here: an import only puts values (origin « importé d'un fichier ») and
files into the project; an export only copies or formats what the project and its runs hold.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


def cfg() -> dict[str, Any]:
    return load_config("exchange")


@dataclass
class ImportReport:
    """What an import changed (French lines for the screen and the CLI)."""

    project: Project
    changed: list[str] = field(default_factory=list)  # value paths or files added
    messages: list[str] = field(default_factory=list)
    ouvrage: str = ""  # new ouvrage, if the import made one

    def to_json(self) -> dict[str, Any]:
        return {"changed": self.changed, "messages": self.messages, "ouvrage": self.ouvrage}


class Adapter(ABC):
    key: str = ""

    @property
    def conf(self) -> dict[str, Any]:
        return cfg()["adapters"][self.key]

    @property
    def suffixes(self) -> list[str]:
        return [s.lower() for s in self.conf["suffixes"]]

    def check_suffix(self, name: str) -> None:
        if Path(name).suffix.lower() not in self.suffixes:
            raise ProjectError(
                f"{self.conf['label']} : fichier {Path(name).name!r} non lu "
                f"(attendu {', '.join(self.suffixes)})"
            )

    @abstractmethod
    def read(self, repo: ProjectRepository, p: Project, path: Path, **options: Any) -> ImportReport:
        """Put the content of the file `path` into the project (not saved: the caller saves)."""

    @abstractmethod
    def write(
        self, repo: ProjectRepository, p: Project, folder: Path, **options: Any
    ) -> list[Path]:
        """Write the export files in `folder`; returns them."""


ADAPTERS: dict[str, Adapter] = {}


def register(cls: type[Adapter]) -> type[Adapter]:
    if cls.key not in cfg()["adapters"]:
        raise KeyError(f"adaptateur {cls.key!r} absent de config/exchange.yaml")
    ADAPTERS[cls.key] = cls()
    return cls


def get(key: str) -> Adapter:
    _load_all()
    if key not in ADAPTERS:
        raise ProjectError(f"type de fichier {key!r} inconnu ({', '.join(sorted(ADAPTERS))})")
    return ADAPTERS[key]


def _load_all() -> None:
    from hydra_etudes.echange import network, prices, survey, values  # noqa: F401


def adapters_json() -> dict[str, Any]:
    _load_all()
    return {k: dict(v) for k, v in cfg()["adapters"].items() if k in ADAPTERS}


def import_file(
    repo: ProjectRepository, pid: str, key: str, path: Path, **options: Any
) -> ImportReport:
    """Read `path` with the adapter `key` into project `pid` and save it."""
    p = repo.load(pid)
    a = get(key)
    a.check_suffix(options.get("name") or path.name)
    rep = a.read(repo, p, Path(path), **options)
    repo.save(rep.project)
    return rep


def export_files(
    repo: ProjectRepository, pid: str, key: str, folder: Path | None = None, **options: Any
) -> list[Path]:
    """Write the export of adapter `key` in `folder` (default outputs/_exports/<key>/)."""
    p = repo.load(pid)
    folder = Path(folder) if folder else repo.outputs(pid) / "_exports" / key
    folder.mkdir(parents=True, exist_ok=True)
    return get(key).write(repo, p, folder, **options)


Reader = Callable[..., Any]
