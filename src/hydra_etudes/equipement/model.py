"""Data of the equipment of the ouvrages (docs/spec_equipement.md §2). PROTOTYPE.

Nomenclature (one project file) -> Ouvrage (reservoir, brise-charge, chambre des vannes, réseau)
-> Ligne (arrivée, départ, trop-plein, vidange …, or one network structure « clé en main »)
-> Piece (one article of the bordereau, or one item of a structure's composition).
Every piece keeps its article number and the document it was read from: nothing is added.
Values the calculation needs and the documents do not give (flows, levels, PN) are `Donnee`s
with their origin; a missing one becomes a question to the owner, never a default.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config

FORMAT = "hydra_equipement/1"
Origin = Literal["bordereau", "plan", "owner", "demo"]


def cfg() -> dict[str, Any]:
    return load_config("equipement")


class Piece(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article: str = Field(description="N° d'article du bordereau (« 6.12 », « 4.3/2 » …).")
    kind: str = Field(description="Clé de equipement.yaml kinds.")
    designation: str
    dn_mm: int | None = None
    dn2_mm: int | None = Field(default=None, description="Petit DN d'un cône / DN de la dérivation d'un té.")
    de_mm: int | None = Field(default=None, description="DE du tuyau PE côté soudure (collet, manchon).")
    angle_deg: float | None = None
    longueur_m: float | None = None
    brides: int = 0
    quantite: float = 1.0
    unite: str = "U"
    pu_ht: float | None = None
    pt_ht: float | None = None
    pn_bar: float | None = None
    materiau: str = ""


class Donnee(BaseModel):
    """A value of the project used by the calculation, with where it comes from."""

    model_config = ConfigDict(extra="forbid")

    value: float
    unit: str = ""
    origin: Origin = "owner"
    source: str = ""


class Ligne(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    role: str = Field(description="Clé de equipement.yaml roles, ou d'ouvrages_courants pour le réseau.")
    titre: str = ""
    dn_mm: int | None = None
    nombre: float = Field(default=1.0, description="Nombre d'ouvrages identiques (réseau clé en main).")
    article: str = ""
    pu_ht: float | None = None
    pt_ht: float | None = None
    pieces: list[Piece] = Field(default_factory=list)
    donnees: dict[str, Donnee] = Field(default_factory=dict)


class Ouvrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    nom: str
    type: str = Field(description="Clé de equipement.yaml ouvrages.")
    serie: str = ""
    pose_seule: bool = False
    total_ht_bordereau: float | None = None
    lignes: list[Ligne] = Field(default_factory=list)
    donnees: dict[str, Donnee] = Field(default_factory=dict)


class Nomenclature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str = FORMAT
    projet: str = ""
    source: str = Field(default="", description="Document lu (nom du fichier).")
    avertissement: str = ""
    ouvrages: list[Ouvrage] = Field(default_factory=list)

    def ouvrage(self, oid: str) -> Ouvrage:
        for o in self.ouvrages:
            if o.id == oid:
                return o
        raise KeyError(oid)


def read(path: Path) -> Nomenclature:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if data.get("format") != FORMAT:
        raise ValueError(f"{Path(path).name} : format {data.get('format')!r}, attendu {FORMAT!r}")
    return Nomenclature.model_validate(data)


def write(n: Nomenclature, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = n.model_dump(exclude_none=True, exclude_defaults=False)
    path.write_text(
        "# Nomenclature des équipements (hydra-etudes). Éditable : corriger une pièce, ajouter une\n"
        "# donnée {value, unit, origin, source} ; puis `python -m hydra_etudes equipement calculer`.\n"
        + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110),
        encoding="utf-8",
    )
    return path
