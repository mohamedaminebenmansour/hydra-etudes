"""Project core of the general workflow (plan phase 1, docs/spec_project.md).

A project is one folder (project.yaml + inputs/ + outputs/) or one .hydra zip of it. It holds the
identity of the study, its mission (APS / APD / EXE), its criteria profile, data blocks of Sourced
values (value + unit + origin + source), the ouvrages it studies and the files it uses. The engine
modules are unchanged: an ouvrage is run by the module that already designs it (ouvrages.py).
No engineering value in this package.
"""

from hydra_etudes.projet.model import FileRef, Ouvrage, Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.projet.sourced import Sourced, as_sourced

__all__ = [
    "FileRef",
    "Ouvrage",
    "Project",
    "ProjectError",
    "ProjectRepository",
    "Sourced",
    "as_sourced",
]
