"""Files of the site-events study (docs/spec_terrain.md §4).

  registre_terrain.xlsx   events, recalculated values, checks, missing values, hints
  avis_terrain.md         one block per event: what changed, what to check, documents, who
  guide_aleas_chantier.md the knowledge base of terrain.yaml (every kind of event)
  note_de_calcul.docx     12-chapter note (T4 -> 4, T7 -> 7, T12 -> 12)
  trace.json              every step
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font

from hydra_etudes.terrain.calcul import EvenementResult, cfg
from hydra_etudes.terrain.model import Registre
from hydra_etudes.trace import CalcStep, Trace, fmt_value

FILES = {"excel": "registre_terrain.xlsx", "avis": "avis_terrain.md", "guide": "guide_aleas_chantier.md",
         "trace": "trace.json"}  # fmt: skip


def guide_md() -> str:
    c = cfg()
    out = ["# Aléas de chantier sur les conduites d'eau : ce qui arrive et comment on le règle", "",
           "Base de connaissances de Hydra (config/terrain.yaml, à compléter par l'expérience du bureau). "
           "Hydra recalcule l'effet d'une modification ; la solution est toujours décidée et signée par "
           "l'ingénieur et le maître d'ouvrage.", "", "## Règles communes", ""]  # fmt: skip
    out += [f"- {x}" for x in c["conseils"]] + [""]
    for t in c["types"].values():
        out += [f"## {t['label']}", ""]
        for title, key in (("Causes fréquentes", "causes"), ("Solutions pratiquées", "solutions"),
                           ("Documents à établir", "documents"), ("Intervenants", "intervenants")):  # fmt: skip
            if t.get(key):
                out += [f"**{title}**", ""] + [f"- {x}" for x in t[key]] + [""]
    return "\n".join(out) + "\n"


def _val(r: EvenementResult, end: str) -> str:
    s = next((s for s in r.steps if s.id.endswith(end)), None)
    return "" if s is None else f"{fmt_value(s.value, s.unit)} {s.unit}"


def _avis_md(reg: Registre, results: list[EvenementResult], total: list[CalcStep]) -> str:
    c = cfg()
    out = [f"# Aléas de chantier – avis à valider par l'ingénieur ({reg.projet})", "",
           "Hydra ne choisit pas la solution et ne modifie aucun plan : il recalcule ce que la "
           "modification change et rappelle les documents à établir.", ""]  # fmt: skip
    for r in results:
        e, t = r.evenement, c["types"][r.evenement.type]
        pk = f" PK {e.pk_debut:g}–{e.pk_fin:g}" if e.pk_debut is not None and e.pk_fin is not None else ""
        out += [f"## {e.id} – {t['label']}{pk} ({c['statuts'].get(e.statut, e.statut)})", "",
                f"- **Constat :** {e.description}"]  # fmt: skip
        if e.solution:
            out.append(f"- **Solution proposée :** {e.solution}")
        if e.decision:
            out.append(f"- **Décision :** {e.decision}" + (f" ({e.par})" if e.par else ""))
        for s in r.steps:
            if s.check is not None:
                v = "✓" if s.check.ok else "✗ à valider"
                out.append(f"- {s.title} : {fmt_value(s.check.lhs, s.check.unit)} pour "
                           f"{fmt_value(s.check.rhs, s.check.unit)} {s.check.unit} {v}")  # fmt: skip
            elif s.unit not in ("", "-") and not isinstance(s.value, str):
                out.append(f"- {s.title} : {fmt_value(s.value, s.unit)} {s.unit}")
        out += [f"- **À vérifier :** {x}" for x in r.avis]
        out += [f"- **Donnée manquante :** {x}" for x in r.manques]
        out += ["- **Documents à établir :** " + " ; ".join(t["documents"]),
                "- **Intervenants :** " + " ; ".join(t["intervenants"]), ""]  # fmt: skip
        if t["solutions"]:
            out += ["- **Solutions pratiquées dans ce cas :** " + " ; ".join(t["solutions"]), ""]
    if total:
        out += ["## Registre", ""]
        for s in total:
            if s.check is not None:
                v = "✓" if s.check.ok else "✗ avenant à prévoir (à valider)"
                out.append(f"- {s.title} : {fmt_value(s.check.lhs, '%')} % pour {fmt_value(s.check.rhs, '%')} % {v}")
            else:
                out.append(f"- {s.title} : {fmt_value(s.value, s.unit)} {s.unit}")
    return "\n".join(out) + "\n"


def _excel(reg: Registre, results: list[EvenementResult], total: list[CalcStep], path: Path) -> Path:
    c = cfg()
    wb = Workbook()
    ws = wb.active
    ws.title = "Evenements"
    ws.append(["Id", "Type", "Date", "PK début", "PK fin", "Constat", "Solution", "Statut", "Allongement",
               "Perte ajoutée", "Pression aval", "Couverture", "Montant HT", "Avis", "Données manquantes"])  # fmt: skip
    for r in results:
        e = r.evenement
        ws.append([e.id, c["types"][e.type]["label"], e.date, e.pk_debut, e.pk_fin, e.description, e.solution,
                   c["statuts"].get(e.statut, e.statut), _val(r, ".dL"), _val(r, ".dH"),
                   _val(r, ".P_aval_mod"), e.couverture_m, _val(r, ".dM"), " | ".join(r.avis),
                   " | ".join(r.manques)])  # fmt: skip
    ws2 = wb.create_sheet("Vérifications")
    ws2.append(["Étape", "Titre", "Critère", "Valeur", "Limite", "Unité", "OK"])
    for s in [s for r in results for s in r.steps] + total:
        if s.check is not None:
            ws2.append([s.id, s.title, s.check.criterion, s.check.lhs, s.check.rhs, s.check.unit,
                        "oui" if s.check.ok else "à valider"])  # fmt: skip
    ws3 = wb.create_sheet("Guide")
    ws3.append(["Aléa", "Causes", "Solutions pratiquées", "Documents", "Intervenants"])
    for t in c["types"].values():
        ws3.append([t["label"], " ; ".join(t["causes"]), " ; ".join(t["solutions"]), " ; ".join(t["documents"]),
                    " ; ".join(t["intervenants"])])  # fmt: skip
    for w in wb.worksheets:
        for cell in w[1]:
            cell.font = Font(bold=True)
    wb.save(path)
    return path


def note_source(reg: Registre, results: list[EvenementResult], total: list[CalcStep]) -> tuple[Any, dict[str, str]]:
    from hydra_etudes.note.model import KeyResult, NoteSource, Table
    from hydra_etudes.note.sources import today

    c = cfg()
    steps = [s for r in results for s in r.steps] + total
    rows = [[r.evenement.id, c["types"][r.evenement.type]["label"], r.evenement.description[:120],
             r.evenement.solution[:120], c["statuts"].get(r.evenement.statut, r.evenement.statut),
             " ; ".join(r.avis + [f"manque : {m}" for m in r.manques])] for r in results]  # fmt: skip
    tables: list[tuple[int, Any]] = [(1, Table("Registre des aléas de chantier", ["Id", "Aléa", "Constat", "Solution",
                                                                                 "Statut", "À vérifier"], rows))]  # fmt: skip
    key = [KeyResult("Événements", len(results)),
           KeyResult("À valider par l'ingénieur", sum(1 for r in results if r.evenement.statut == "a_valider")),
           KeyResult("Vérifications non satisfaites", sum(len(r.failed) for r in results)
                     + sum(1 for s in total if s.check is not None and not s.check.ok))]  # fmt: skip
    src = NoteSource(title=f"Aléas de chantier – {reg.projet}", kind="terrain",
                     kind_label="Modifications en cours de travaux (aléas de chantier)", steps=steps,
                     identity=[("Registre", reg.projet)], date=today(), key_results=key, tables=tables,
                     notes=["Hydra recalcule ; la solution est décidée par l'ingénieur et le maître d'ouvrage.",
                            *cfg()["conseils"]])  # fmt: skip
    names = {"T4.1": "Allongement et pertes de charge", "T4.2": "Coudes ajoutés", "T4.3": "Pression au point aval",
             "T4.4": "Couverture", "T4.5": "Points hauts et bas", "T7.1": "Poussées des nouveaux coudes",
             "T12.1": "Montant des modifications", "T12.2": "Délais", "T12.3": "Registre et seuil d'avenant"}  # fmt: skip
    return src, names


def ecrire(reg: Registre, results: list[EvenementResult], total: list[CalcStep], folder: Path) -> dict[str, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = {"excel": _excel(reg, results, total, folder / FILES["excel"])}
    for key, text in (("avis", _avis_md(reg, results, total)), ("guide", guide_md())):
        p = folder / FILES[key]
        p.write_text(text, encoding="utf-8")
        out[key] = p
    steps = [s for r in results for s in r.steps] + total
    t = folder / FILES["trace"]
    t.write_text(json.dumps(Trace(steps=steps).to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    out["trace"] = t
    from hydra_etudes.note import write_note

    src, names = note_source(reg, results, total)
    out.update(write_note(src, folder, section_names=names))
    return out
