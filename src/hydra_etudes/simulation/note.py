"""Note de comparaison Word of a scenario (docs/spec_simulation.md §5). Words from simulation.yaml;
every number is a value of the two traces (no calculation here)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from docx import Document
from docx.shared import Pt

from hydra_etudes.config import load_config
from hydra_etudes.projet.model import Project
from hydra_etudes.trace import fmt_value

if TYPE_CHECKING:
    from hydra_etudes.simulation.compare import Ligne
    from hydra_etudes.simulation.service import Resultat


def _v(x: Any, unit: str = "") -> str:
    if x is None:
        return "–"
    return fmt_value(x, unit) if isinstance(x, int | float) and not isinstance(x, bool) else str(x)


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{x:+.1f} %".replace(".", ",")


def _verdict(ok: bool | None) -> str:
    return {None: "", True: "satisfaite", False: "NON satisfaite"}[ok]


def _table(doc: Any, headers: list[str], rows: list[list[str]]) -> None:
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    for cell, h in zip(t.rows[0].cells, headers, strict=True):
        cell.text = h
        for r in cell.paragraphs[0].runs:
            r.bold = True
    for row in rows:
        cells = t.add_row().cells
        for cell, x in zip(cells, row, strict=True):
            cell.text = x
    for row in t.rows:
        for cell in row.cells:
            for par in cell.paragraphs:
                for run in par.runs:
                    run.font.size = Pt(8)


def _line(r: Ligne, kinds: dict[str, str]) -> list[str]:
    verdict = " → ".join(x for x in (_verdict(r.ok_base), _verdict(r.ok_scenario)) if x)
    return [r.id, r.title, kinds[r.kind], _v(r.base, r.unit), _v(r.scenario, r.unit), r.unit,
            _pct(r.delta_pct), verdict]  # fmt: skip


def write_docx(res: Resultat, base_vals: dict[str, dict[str, Any]], p: Project, path: Path) -> Path:
    t = load_config("simulation")["texts"]
    chapters = load_config("note_template")["chapters"]
    s, comp = res.scenario, res.comparaison
    doc = Document()
    doc.add_heading(t["title"], level=0)
    doc.add_paragraph(t["disclaimer"]).runs[0].italic = True
    doc.add_paragraph(f"Projet : {p.name} ({p.id}) – ouvrage : {s.ouvrage}")
    doc.add_paragraph(f"Scénario : {s.titre} ({s.id})")
    if s.question:
        doc.add_paragraph(f"Question : {s.question}")

    doc.add_heading("1. Changements", level=1)
    _table(doc, ["Valeur", t["base"], t["scenario"], "Unité", "Origine du scénario", "Source"],
           [[ch.cible, _v(base_vals[ch.cible]["value"]), _v(ch.valeur.value), ch.valeur.unit or base_vals[ch.cible]["unit"],
             ch.valeur.label, ch.valeur.source] for ch in s.changements])  # fmt: skip

    doc.add_heading("2. Synthèse", level=1)
    (ob, nb), (os_, ns) = comp.checks_base, comp.checks_scenario
    doc.add_paragraph(f"Vérifications satisfaites : {t['base']} {ob}/{nb} ; {t['scenario']} {os_}/{ns}.")
    doc.add_paragraph(f"Pas de calcul : {comp.n_base} ({t['base']}), {comp.n_scenario} ({t['scenario']}) ; "
                      f"{len(comp.by_kind('modifie'))} modifié(s), {len(comp.by_kind('ajoute'))} apparu(s), "
                      f"{len(comp.by_kind('retire'))} disparu(s).")  # fmt: skip
    for title, rows in (("Vérifications devenues NON satisfaites", comp.devenues_non_conformes),
                        ("Vérifications devenues satisfaites", comp.devenues_conformes)):  # fmt: skip
        doc.add_paragraph(f"{title} : {len(rows)}", style="List Bullet")
        for r in rows:
            doc.add_paragraph(f"{r.id} – {r.title} : {_v(r.base, r.unit)} → {_v(r.scenario, r.unit)} {r.unit}",
                              style="List Bullet 2")  # fmt: skip
    ind = comp.indicateurs
    if ind:
        doc.add_paragraph("Résultats clés (pas du moteur) :")
        _table(doc, ["Pas", "Résultat", t["base"], t["scenario"], "Unité", "Écart"],
               [[r.id, r.indicateur, _v(r.base, r.unit), _v(r.scenario, r.unit), r.unit, _pct(r.delta_pct)]
                for r in ind])  # fmt: skip
    if not any(r.indicateur.lower().startswith(("coût", "montant", "jours")) for r in ind):
        doc.add_paragraph(t["no_cost"])

    doc.add_heading("3. Chaîne des conséquences, par chapitre de la note", level=1)
    doc.add_paragraph("Ordre du calcul du scénario : chaque ligne est un pas du moteur dont la valeur ou le verdict a changé.")
    groups: dict[int | None, list[Ligne]] = defaultdict(list)
    for r in comp.lignes:
        groups[r.chapter].append(r)
    heads = ["Pas", "Titre", "Changement", t["base"], t["scenario"], "Unité", "Écart", "Vérification"]
    for ch in sorted(groups, key=lambda x: (x is None, x or 0)):
        name = f"Chapitre {ch} – {chapters[ch]['title']}" if ch is not None else t["unclassified"]
        doc.add_heading(f"{name} ({len(groups[ch])})", level=2)
        _table(doc, heads, [_line(r, t["kinds"]) for r in groups[ch]])

    doc.add_heading("4. Notes de calcul complètes", level=1)
    for k, rel in res.notes.items():
        doc.add_paragraph(f"{t[k]} : {res.dossier.name}/{rel}", style="List Bullet")
    doc.add_paragraph(f"Durée des calculs : {t['base']} {res.runtime_s.get('base', 0):.1f} s, "
                      f"{t['scenario']} {res.runtime_s.get('scenario', 0):.1f} s.")  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path
