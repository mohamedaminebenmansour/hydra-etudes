"""Operations on the marché of a folder (docs/spec_paiement.md §3, §7): used by the CLI, the API
and the Studio. Nothing here calculates: calcul.py does, classeur.py / note / dossier format."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font

from hydra_etudes.paiement import classeur
from hydra_etudes.paiement.calcul import Decompte, decomptes
from hydra_etudes.paiement.importer import lire_classeur, marche_depuis
from hydra_etudes.paiement.model import Attachement, Marche, cfg
from hydra_etudes.paiement.store import MarcheStore


@dataclass
class Etat:
    marche: Marche
    attachements: list[Attachement]
    decomptes: list[Decompte]

    def get(self, numero: int | None) -> tuple[Attachement, Decompte, Decompte | None]:
        if not self.decomptes:
            raise ValueError("aucun attachement : saisissez ou importez l'attachement N°1")
        n = numero or len(self.decomptes)
        if not 1 <= n <= len(self.decomptes):
            raise ValueError(f"décompte N°{n} inexistant (1 à {len(self.decomptes)})")
        return self.attachements[n - 1], self.decomptes[n - 1], (
            self.decomptes[n - 2] if n > 1 else None)  # fmt: skip

    def to_json(self) -> dict[str, Any]:
        return {
            "marche": self.marche.model_dump(mode="json"),
            "parametres": {k: self.marche.param(k) for k in cfg()["defaults"]},
            "attachements": [a.model_dump(mode="json") for a in self.attachements],
            "decomptes": [
                {"numero": d.numero, "type": d.type, "montants": d.montants, "lettres": d.lettres,
                 "lignes": [ln.__dict__ for ln in d.etat.lignes if ln.cumul or ln.mois or ln.appro],
                 "echecs": [{"id": s.id, "title": s.title, "substituted": s.substituted,
                             "note": s.note} for s in d.failed],
                 "nb_verifications": len(d.checks)}
                for d in self.decomptes
            ],
        }  # fmt: skip


def etat(store: MarcheStore) -> Etat:
    if not store.exists():
        raise FileNotFoundError("aucun marché : importez un classeur ou créez le marché")
    m = store.marche()
    atts = store.attachements()
    return Etat(m, atts, decomptes(m, atts))


def importer(store: MarcheStore, path: Path, marche_id: str, *, remplacer: bool = False,
             **identity: Any) -> tuple[Etat, list[str]]:  # fmt: skip
    """Marché and attachements of an Excel décompte workbook into the folder."""
    if store.exists() and not remplacer:
        raise FileExistsError("un marché existe déjà dans ce dossier (remplacer pour l'écraser)")
    m, atts, warnings = marche_depuis(lire_classeur(path), marche_id, **identity)
    decomptes(m, atts)  # refuse a workbook the engine cannot calculate before writing
    if store.att_folder.is_dir():
        for f in store.att_folder.glob("att-*.yaml"):
            f.unlink()
    store.save_marche(m)
    for a in atts:
        store.save_attachement(a)
    return etat(store), warnings


def enregistrer_attachement(store: MarcheStore, att: Attachement) -> Etat:
    """Add the next attachement or replace an existing one; the whole chain must calculate."""
    m = store.marche()
    atts = store.attachements()
    if att.numero > len(atts) + 1:
        raise ValueError(f"le prochain attachement est le N°{len(atts) + 1}")
    new = [*atts[: att.numero - 1], att, *atts[att.numero :]]
    decomptes(m, new)
    store.save_attachement(att)
    return etat(store)


# --------------------------------------------------------------------------- note (Word)
def note(m: Marche, d: Decompte, path: Path) -> Path:
    doc = Document()
    w = cfg()["words"]
    doc.add_heading(f"{w['types'][d.type]} N°{d.numero} – note de calcul", 0)
    for line in (m.intitule, m.maitre_ouvrage, m.entreprise and f"Entreprise : {m.entreprise}"):
        if line:
            doc.add_paragraph(line)
    doc.add_paragraph("PROTOTYPE – à vérifier par l'ingénieur avant signature.")
    mt = d.montants
    doc.add_heading("Synthèse", 1)
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for label, key in (("Total HT", "HT"), ("TVA", "TVA"), ("Total TTC", "TTC"),
                       ("Retenue de garantie", "RG"), ("Acomptes antérieurs", "ANTERIEURS"),
                       ("Acompte à délivrer", "ACOMPTE"), ("Retenue à la source", "RAS"),
                       ("Retenue sur TVA", "RAS.TVA"), ("Net à virer", "NET")):  # fmt: skip
        row = t.add_row().cells
        row[0].text = label
        row[1].text = f"{mt[key]:,.3f} DT".replace(",", " ")
    doc.add_paragraph(f"Arrêté le présent acompte à la somme de : {d.lettres}.")
    if d.failed:
        doc.add_heading("Vérifications non satisfaites", 1)
        for s in d.failed:
            doc.add_paragraph(f"{s.title} : {s.substituted}. {s.note}", style="List Bullet")
    doc.add_heading("Étapes de calcul", 1)
    t = doc.add_table(rows=1, cols=5)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ("Étape", "Formule", "Application", "Unité", "Référence"),
                    strict=True):  # fmt: skip
        c.text = h
    for s in d.steps:
        row = t.add_row().cells
        row[0].text = s.title
        row[1].text = s.formula
        row[2].text = s.substituted + ("" if s.check is None else
                                       (" ✔" if s.check.ok else " ✘"))  # fmt: skip
        row[3].text = s.unit
        row[4].text = s.reference
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path


# --------------------------------------------------------------------------- dossier
def dossier(store: MarcheStore, numero: int | None, out: Path) -> Path:
    """Zip of the payment folder of décompte N: bordereau d'envoi + workbook + note + data."""
    e = etat(store)
    att, d, prev = e.get(numero)
    c = cfg()["dossier"]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = out / f"_paiement-{d.numero:02d}"
    work.mkdir(exist_ok=True)
    wbk = classeur.ecrire(e.marche, att, d, work / f"decompte-{d.numero:02d}.xlsx", prev)
    nt = note(e.marche, d, work / f"note-decompte-{d.numero:02d}.docx")
    files = {"workbook": wbk, "note": nt}
    bord = Workbook()
    ws = bord.active
    ws.title = "Bordereau"
    ws.append([e.marche.intitule or e.marche.id])
    ws.append([f"{cfg()['words']['types'][d.type]} N°{d.numero} – {date.today().isoformat()}"])
    ws.append([])
    ws.append(c["bordereau_headers"])
    for cell in ws[4]:
        cell.font = Font(bold=True)
    k = 1
    for piece in c["pieces_produites"]:
        f = files.get(piece["file"])
        name = f.name if f else "donnees/"
        ws.append([k, piece["piece"], name, "Hydra (bureau d'études)", ""])
        k += 1
    for piece in c["pieces_a_joindre"]:
        ws.append([k, piece, "", "À joindre", "☐"])
        k += 1
    for col, wdt in zip("ABCDE", (5, 70, 30, 24, 12), strict=True):
        ws.column_dimensions[col].width = wdt
    bpath = work / "00_bordereau_d_envoi.xlsx"
    bord.save(bpath)
    zpath = out / c["file"].format(marche=e.marche.id, numero=d.numero)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(bpath, bpath.name)
        z.write(wbk, f"01_{wbk.name}")
        z.write(nt, f"02_{nt.name}")
        z.write(store.marche_file, "03_donnees/marche.yaml")
        for f in sorted(store.att_folder.glob("att-*.yaml")):
            if int(f.stem.split("-")[1]) <= d.numero:
                z.write(f, f"03_donnees/attachements/{f.name}")
    for f in work.iterdir():
        f.unlink()
    work.rmdir()
    return zpath
