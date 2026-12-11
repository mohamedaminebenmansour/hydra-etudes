"""Files of the equipment study (docs/spec_equipement.md §5).

ecrire(nomenclature, results, folder) writes in `folder`:
  note_de_calcul.docx + note.json  the 12-chapter note (one for all the ouvrages of the bordereau)
  equipements.xlsx                 nomenclature, assemblies, checks, questions (one sheet each)
  questions_proprietaire.md        what the documents do not give, ouvrage by ouvrage
  avis_ingenieur.md                what the engineer must validate (Hydra corrects nothing)
  validations_modele.yaml          the decisions file to fill (accepte | a_corriger | a_verifier)
  resultats.json, trace.json       results and every step
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font

from hydra_etudes.equipement.avis import Avis, modele_validations
from hydra_etudes.equipement.calcul import OuvrageResult
from hydra_etudes.equipement.model import Nomenclature, cfg
from hydra_etudes.trace import Trace

FILES = {
    "excel": "equipements.xlsx",
    "questions": "questions_proprietaire.md",
    "avis": "avis_ingenieur.md",
    "validations": "validations_modele.yaml",
    "results": "resultats.json",
    "trace": "trace.json",
}
NOMENCLATURE_HEADERS = ["Pièce", "DN", "DN 2", "Quantité", "Unité", "Articles"]
ASSEMBLY_HEADERS = ["Ligne", "DN", "Brides", "Joints", "Boulons", "Boulon"]


def questions(results: list[OuvrageResult]) -> list[dict[str, str]]:
    out = []
    for r in results:
        for q in r.questions:
            out.append({"ouvrage": r.ouvrage.nom, "serie": r.ouvrage.serie, "ligne": q.ligne,
                        "question": q.question, "pourquoi": q.pourquoi})  # fmt: skip
    return out


def _md(n: Nomenclature, results: list[OuvrageResult]) -> str:
    lines = [f"# Questions pour le propriétaire – équipements ({n.source})", "",
             "Valeurs absentes des documents du projet. Rien n'a été supposé : chaque réponse "
             "complète un calcul de la note.", ""]  # fmt: skip
    k = 0
    for r in results:
        if not r.questions:
            continue
        lines += [f"## Série {r.ouvrage.serie} – {r.ouvrage.nom[:90]}", ""]
        for q in r.questions:
            k += 1
            lines.append(f"{k}. {q.question}  \n   _Pourquoi : {q.pourquoi}_")
        lines.append("")
    if k == 0:
        lines.append("Aucune question : toutes les données nécessaires sont dans les documents.")
    return "\n".join(lines) + "\n"


AVIS_HEADERS = ["Série", "Sujet", "Constat", "Pratique usuelle", "Explications possibles", "Statut", "Motif", "Par"]


def _avis_rows(avis: list[Avis]) -> list[list[Any]]:
    return [[a.serie, a.sujet, a.constat, a.usuel, " ; ".join(a.pistes), a.statut_label, a.motif, a.par]
            for a in avis]  # fmt: skip


def _avis_md(n: Nomenclature, avis: list[Avis]) -> str:
    lines = [f"# Avis à valider par l'ingénieur – équipements ({n.source})", "",
             "Hydra ne corrige aucun document. Chaque écart ci-dessous peut être une erreur ou une "
             "adaptation acceptable (chantier, fournisseur, ouvrage existant). L'ingénieur décide dans "
             f"`{FILES['validations']}` (accepte avec motif, a_corriger, a_verifier).", ""]  # fmt: skip
    if not avis:
        lines.append("Aucun avis : toutes les vérifications faites sont satisfaites.")
    for k, a in enumerate(avis, 1):
        lines += [f"## {k}. Série {a.serie} – {a.sujet} ({a.statut_label})", "",
                  f"- **Constat :** {a.constat}", f"- **Pratique usuelle :** {a.usuel}" if a.usuel else "",
                  "- **Explications possibles :**"]  # fmt: skip
        lines += [f"  - {x}" for x in a.pistes]
        if a.motif:
            lines.append(f"- **Décision :** {a.statut_label} – {a.motif}" + (f" ({a.par}, {a.date})" if a.par else ""))
        lines += [f"- Étape : `{a.id}`", ""]
    return "\n".join(x for x in lines if x is not None) + "\n"


def _excel(n: Nomenclature, results: list[OuvrageResult], path: Path, avis: list[Avis]) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Nomenclature"
    ws.append(["Série", "Ouvrage", *NOMENCLATURE_HEADERS])
    for r in results:
        for row in r.nomenclature:
            ws.append([r.ouvrage.serie, r.ouvrage.nom[:80], *row])
    ws2 = wb.create_sheet("Pièces lues")
    ws2.append(["Série", "Ligne", "Nombre d'ouvrages", "Article", "Pièce", "DN", "DN 2", "DE", "L (m)",
                "Angle", "Brides", "Qté", "Unité", "PU HT", "PT HT", "Désignation"])  # fmt: skip
    c = cfg()
    for o in n.ouvrages:
        for ln in o.lignes:
            for p in ln.pieces:
                ws2.append([o.serie, ln.titre[:60], ln.nombre, p.article, c["kinds"][p.kind]["label"],
                            p.dn_mm, p.dn2_mm, p.de_mm, p.longueur_m, p.angle_deg, p.brides,
                            p.quantite, p.unite, p.pu_ht, p.pt_ht, p.designation])  # fmt: skip
    ws3 = wb.create_sheet("Assemblages")
    ws3.append(["Série", *ASSEMBLY_HEADERS])
    for r in results:
        for row in r.assemblages:
            ws3.append([r.ouvrage.serie, *row])
    ws4 = wb.create_sheet("Vérifications")
    ws4.append(["Série", "Étape", "Titre", "Critère", "Valeur", "Limite", "Unité", "OK", "Note"])
    for r in results:
        for s in r.steps:
            if s.check is not None:
                ws4.append([r.ouvrage.serie, s.id, s.title, s.check.criterion, s.check.lhs,
                            s.check.rhs, s.unit, "oui" if s.check.ok else "NON", s.note])  # fmt: skip
    ws5 = wb.create_sheet("Questions")
    ws5.append(["Série", "Ouvrage", "Ligne", "Question", "Pourquoi"])
    for q in questions(results):
        ws5.append([q["serie"], q["ouvrage"][:80], q["ligne"], q["question"], q["pourquoi"]])
    ws6 = wb.create_sheet("Avis ingénieur")
    ws6.append([*AVIS_HEADERS, "Étape"])
    for a, row in zip(avis, _avis_rows(avis), strict=True):
        ws6.append([*row, a.id])
    for w in wb.worksheets:
        for cell in w[1]:
            cell.font = Font(bold=True)
    wb.save(path)
    return path


def note_source(n: Nomenclature, results: list[OuvrageResult], avis: list[Avis]) -> tuple[Any, dict[str, str]]:
    from hydra_etudes.note.model import DataLine, KeyResult, NoteSource, Table
    from hydra_etudes.note.sources import today

    steps = [s for r in results for s in r.steps]
    data = []
    for r in results:
        for o in [r.ouvrage]:
            for k, d in o.donnees.items():
                data.append(DataLine(f"Série {o.serie} – {k}", d.value, d.unit, d.origin, d.source,
                                     d.origin == "demo"))  # fmt: skip
            for ln in o.lignes:
                for k, d in ln.donnees.items():
                    data.append(DataLine(f"Série {o.serie} – {ln.titre[:40]} – {k}", d.value, d.unit,
                                         d.origin, d.source, d.origin == "demo"))  # fmt: skip
    tables: list[tuple[int, Table]] = []
    for r in results:
        if r.nomenclature:
            tables.append((12, Table(f"Nomenclature – série {r.ouvrage.serie} ({r.ouvrage.nom[:60]})",
                                     NOMENCLATURE_HEADERS, [list(x) for x in r.nomenclature])))  # fmt: skip
        if r.assemblages:
            tables.append((12, Table(f"Assemblages à brides – série {r.ouvrage.serie}",
                                     ASSEMBLY_HEADERS, [list(x) for x in r.assemblages])))  # fmt: skip
    qs = questions(results)
    if qs:
        tables.append((2, Table("Données manquantes : questions au propriétaire",
                                ["Série", "Question", "Pourquoi"],
                                [[q["serie"], q["question"], q["pourquoi"]] for q in qs])))  # fmt: skip
    if avis:
        tables.append((11, Table("Avis à valider par l'ingénieur (Hydra ne corrige rien)", AVIS_HEADERS,
                                 _avis_rows(avis))))  # fmt: skip
    key = [KeyResult("Ouvrages équipés", len(results)),
           KeyResult("Pièces lues", sum(len(ln.pieces) for o in n.ouvrages for ln in o.lignes)),
           KeyResult("Vérifications en échec", sum(len(r.failed) for r in results)),
           KeyResult("Questions au propriétaire", len(qs)),
           KeyResult("Avis à valider par l'ingénieur", sum(1 for a in avis if a.statut == "a_valider")),
           KeyResult("Avis acceptés par l'ingénieur", sum(1 for a in avis if a.statut == "accepte"))]  # fmt: skip
    src = NoteSource(
        title=f"Équipements des ouvrages – {n.projet or n.source}", kind="equipement",
        kind_label="Équipements hydrauliques (robinetterie, pièces spéciales)", steps=steps,
        identity=[("Document lu", n.source), ("Lecture", n.avertissement)], date=today(),
        data=data, key_results=key, tables=tables,
        notes=[n.avertissement, "Pièces : uniquement celles des documents du projet (numéro d'article cité)."],
    )  # fmt: skip
    names = {"E4.1": "Continuité des diamètres", "E4.2": "Débits et vitesses",
             "E4.3": "Pertes de charge", "E4.4": "Trop-plein", "E4.5": "Vidange",
             "E4.6": "Réducteurs de pression", "E7.1": "Poussées sur les pièces",
             "E12.1": "Joints à brides et boulonnerie", "E12.2": "Prix et contrôle du bordereau",
             "E12.3": "Encombrement des pièces (dessin 3D)"}  # fmt: skip
    return src, names


def ecrire(n: Nomenclature, results: list[OuvrageResult], folder: Path,
           avis: list[Avis] | None = None) -> dict[str, Path]:  # fmt: skip
    from hydra_etudes.equipement.avis import avis_de

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    avis = avis_de(results) if avis is None else avis
    out: dict[str, Path] = {}
    out["excel"] = _excel(n, results, folder / FILES["excel"], avis)
    for key, text in (("avis", _avis_md(n, avis)), ("validations", modele_validations(avis))):
        f = folder / FILES[key]
        f.write_text(text, encoding="utf-8")
        out[key] = f
    q = folder / FILES["questions"]
    q.write_text(_md(n, results), encoding="utf-8")
    out["questions"] = q
    steps = [s for r in results for s in r.steps]
    t = folder / FILES["trace"]
    t.write_text(json.dumps(Trace(steps=steps).to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    out["trace"] = t
    res: dict[str, Any] = {
        "source": n.source,
        "ouvrages": [{"id": r.ouvrage.id, "serie": r.ouvrage.serie, "nom": r.ouvrage.nom,
                      "type": r.ouvrage.type, "n_steps": len(r.steps),
                      "n_checks": sum(1 for s in r.steps if s.check is not None),
                      "failed": [s.id for s in r.failed], "nomenclature": r.nomenclature,
                      "assemblages": r.assemblages} for r in results],  # fmt: skip
        "questions": questions(results),
        "avis": [a.to_dict() for a in avis],
    }
    p = folder / FILES["results"]
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    out["results"] = p
    from hydra_etudes.note import write_note

    src, names = note_source(n, results, avis)
    out.update(write_note(src, folder, section_names=names))
    return out
