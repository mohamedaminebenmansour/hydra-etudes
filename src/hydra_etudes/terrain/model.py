"""Register of site events (docs/spec_terrain.md §2). PROTOTYPE.

registre.yaml (or an Excel sheet with the same column names):

    projet: "AEP …"
    marche_ht: 845997.0          # optional: masse des travaux HT, for the avenant threshold
    evenements:
      - id: E1
        type: refus_acces        # terrain.yaml types
        date: 2026-03-14
        pk_debut: 1250
        pk_fin: 1420
        description: "Le propriétaire de la parcelle … refuse le passage"
        solution: "Déviation par la piste communale"
        statut: a_valider       # a_valider | validee | realisee | abandonnee
        conduite: {materiau: pehd, dn_mm: 110, pn_bar: 10}   # DN = DE for PE
        Q_l_s: 4.5
        L_projet_m: 170
        L_variante_m: 236
        coudes: [{angle_deg: 45, nombre: 2}, {angle_deg: 90, nombre: 1}]
        P_aval_m: 18.0          # pressure at the downstream delivery point before the change
        couverture_m: 0.70      # cover of the variant (smallest)
        profil: [[1250, 512.3], [1300, 514.1], [1350, 513.0]]   # PK, z of the pipe (variant)
        prix_ml_ht: 38.5        # DT per metre of pipe laid (bordereau article)
        article: "4.3"
        jours_arret: 6

Every value is optional except id, type and description: a missing value only removes the check
that needs it (and is listed). Values carry their origin like the rest of Hydra (chantier = read
on site, plan, owner, demo).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class Conduite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    materiau: str = ""
    dn_mm: int | None = Field(default=None, description="DN (fonte) ou DE (PE).")
    pn_bar: float | None = None


class Coude(BaseModel):
    model_config = ConfigDict(extra="forbid")

    angle_deg: float
    nombre: int = 1


class Evenement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: str
    description: str
    date: str = ""
    pk_debut: float | None = None
    pk_fin: float | None = None
    solution: str = ""
    statut: str = "a_valider"
    conduite: Conduite = Field(default_factory=Conduite)
    Q_l_s: float | None = None
    L_projet_m: float | None = None
    L_variante_m: float | None = None
    coudes: list[Coude] = Field(default_factory=list)
    P_aval_m: float | None = None
    couverture_m: float | None = None
    profil: list[tuple[float, float]] = Field(default_factory=list)
    prix_ml_ht: float | None = None
    article: str = ""
    jours_arret: float | None = None
    origine: str = "chantier"
    decision: str = ""  # engineer's decision text (free), shown in the note
    par: str = ""


class Registre(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projet: str = ""
    marche_ht: float | None = None
    evenements: list[Evenement] = Field(default_factory=list)


def read(path: Path) -> Registre:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for e in data.get("evenements", []) or []:
        for k in ("date", "id", "article"):
            if k in e and e[k] is not None:
                e[k] = str(e[k])
    return Registre.model_validate(data)


def _read_xlsx(path: Path) -> Registre:
    """Sheet « Evenements »: one row per event, headers = field names; conduite as materiau, dn_mm,
    pn_bar columns; coudes as « 45x2; 90x1 »; profil as « pk:z; pk:z »."""
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    ws = wb["Evenements"] if "Evenements" in wb.sheetnames else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    head = [str(h).strip() if h is not None else "" for h in rows[0]]
    meta = wb["Projet"] if "Projet" in wb.sheetnames else None
    reg: dict[str, Any] = {"evenements": []}
    if meta is not None:
        for k, v in meta.iter_rows(values_only=True):
            if k in ("projet", "marche_ht") and v is not None:
                reg[k] = v
    for row in rows[1:]:
        if not any(v is not None for v in row):
            continue
        e: dict[str, Any] = {"conduite": {}}
        for h, v in zip(head, row, strict=False):
            if v is None or not h:
                continue
            if h in ("materiau", "dn_mm", "pn_bar"):
                e["conduite"][h] = v
            elif h == "coudes":
                e["coudes"] = [{"angle_deg": float(a), "nombre": int(n)} for a, n in
                               (x.strip().split("x") for x in str(v).split(";") if x.strip())]  # fmt: skip
            elif h == "profil":
                e["profil"] = [tuple(float(t) for t in x.split(":")) for x in str(v).split(";") if x.strip()]
            elif h in ("id", "date", "article", "type", "description", "solution", "statut"):
                e[h] = str(v)
            else:
                e[h] = v
        reg["evenements"].append(e)
    return Registre.model_validate(reg)


def write(r: Registre, path: Path) -> Path:
    path.write_text(yaml.safe_dump(r.model_dump(mode="json", exclude_defaults=True), allow_unicode=True,
                                   sort_keys=False), encoding="utf-8")  # fmt: skip
    return path
