"""What M14 adds to the M10 files of one pipe (spec_M14 §5, §6): the depth and slope review, the
optimised line and the project data that were asked. PROTOTYPE - NOT FOR CONSTRUCTION.

- `analyse(study, prof, intake)`: depth review + optimised line, on the profile M10 calculated
  (same levels as the other outputs), hydraulics run again by M10 on the new line;
- `add_sheet`: Excel sheet « Profondeur et pente » (called by m10_reseau.workbook);
- `add_chapter`: Word chapter « Profondeur, pentes et ligne optimisée » (m10_reseau.note);
- DXF layer PROJET_OPTIMISE: `ProfilM14.projet_optimise_m` is read by m10_reseau.drawing.
Nothing is calculated here: every number is a value of depth.review / redesign.optimise.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from docx.document import Document as DocxDocument
from openpyxl import Workbook
from openpyxl.styles import Font

from hydra_etudes.m10_reseau import equipment as m10_equipment
from hydra_etudes.m10_reseau.scenarios import ProfileStudy
from hydra_etudes.m14_profil import depth as dp
from hydra_etudes.m14_profil import redesign as rd
from hydra_etudes.m14_profil.intake import IntakeResult
from hydra_etudes.m14_profil.model import ReadProfile
from hydra_etudes.trace import CalcStep, Trace

SHEET = "Profondeur et pente"
CHAPTER = "Profondeur, pentes et ligne optimisée"
PROPOSAL = (
    "La ligne optimisée est une proposition à valider par l'ingénieur : elle n'est jamais adoptée "
    "automatiquement ; les contrôles hydrauliques de M10 sont relancés sur elle, avant et après."
)


@dataclass
class ProfilM14:
    """Everything M14 adds to the study of one pipe."""

    name: str
    pipe_type: str
    depth: dp.DepthReview
    redesign: rd.RedesignResult
    steps: list[CalcStep]
    intake: IntakeResult | None = None
    accepted_review: list[str] = field(default_factory=list)  # reading cells accepted without review
    flags: list[str] = field(default_factory=list)

    @property
    def projet_optimise_m(self) -> list[float] | None:
        """Levels of the optimised line (one per point of the M10 profile), None if none."""
        return self.redesign.projet_after_m if self.redesign.points else None

    def to_dict(self) -> dict[str, Any]:
        trace = Trace()
        trace.add(*self.steps)
        return {
            "name": self.name, "pipe_type": self.pipe_type, "proposal_note": PROPOSAL,
            "adopted": False, "flags": self.flags, "accepted_review_cells": self.accepted_review,
            "intake": self.intake.model_dump(mode="json") if self.intake else None,
            "depth": self.depth.model_dump(mode="json"),
            "redesign": self.redesign.model_dump(mode="json"),
            "trace": trace.to_dict(),
        }


def analyse(
    study: ProfileStudy, prof: ReadProfile, intake: IntakeResult | None = None,
    accepted_review: list[str] | None = None,
) -> ProfilM14:
    """Depth review and optimised line of the profile M10 calculated (study.profile)."""
    pts = study.profile.points
    pk, tn, z = [p.pk_m for p in pts], [p.tn_m for p in pts], [p.projet_m for p in pts]
    nums = [p.point for p in pts]
    pipe_type = "refoulement" if study.resolved.kind == "refoulement" else "gravity"
    # fixed points: start, end, fonçages named on the drawing (same rule as optimise_read_profile)
    shadow = replace(prof, points=[p for p in prof.points if p.number.value in nums])
    fixed = (rd.fixed_points_from_profile(shadow) if len(shadow.points) == len(pts)
             else [0, len(pts) - 1])  # fmt: skip
    real = [
        m10_equipment.RealEquipment(type=str(e["name"]).lower(), pk_m=e["pk_approx_m"],
                                    point=e.get("nearest_point"))
        for e in prof.equipment
        if str(e.get("name", "")).lower() in m10_equipment.KINDS and e.get("pk_approx_m") is not None
    ]  # fmt: skip
    pipe = study.resolved.pipe
    result, steps = rd.optimise(
        pk, tn, z, pipe_type=pipe_type, numbers=nums, DE_mm=pipe.DE_mm,  # type: ignore[arg-type]
        fixed_points=fixed, real_equipment=real or None, pipe=pipe,
        scenario=study.resolved.scenarios[0],
    )  # fmt: skip
    review = result.review_before
    assert review is not None
    flags = list(result.flags)
    if intake is not None:
        flags += intake.warnings
    return ProfilM14(
        name=study.resolved.name, pipe_type=pipe_type, depth=review, redesign=result,
        steps=steps, intake=intake, accepted_review=accepted_review or [], flags=flags,
    )


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #


def add_sheet(b: Any, wb: Workbook) -> None:
    """Sheet « Profondeur et pente »: survey, depth (formula), class, optimised line, summary."""
    from hydra_etudes.m10_reseau.workbook import _table

    m: ProfilM14 = b.m14
    d, r = m.depth, m.redesign
    after = {p.index: p for p in r.points}
    rows = []
    for dpnt in d.points:
        a = after.get(dpnt.index)
        rows.append((dpnt.number, dpnt.pk_m, dpnt.tn_m, dpnt.projet_m, dpnt.depth_class,
                     a.projet_after_m if a else None, ("oui" if a.fixed else "non") if a else ""))
    n = len(rows)
    ws = _table(
        b, wb, SHEET,
        ("Point", "PK [m]", "Altitude TN [m NGT]", "Altitude projet [m NGT]", "Classe de profondeur",
         "Projet optimisé [m NGT]", "Point fixe"),
        rows,
        [
            ("Profondeur [m]", lambda i: f"=C{i}-D{i}"),
            ("Profondeur optimisée [m]", lambda i: f'=IF(F{i}="","",C{i}-F{i})'),
            ("Variation du projet [m]", lambda i: f'=IF(F{i}="","",F{i}-D{i})'),
            ("Pente du tronçon suivant [%]",
             lambda i: f'=IF(B{i + 1}="","",(D{i + 1}-D{i})/(B{i + 1}-B{i})*100)'),
        ],
        widths=(8, 10, 12, 12, 24, 14, 10, 12, 14, 14, 16),
    )  # fmt: skip
    ws.freeze_panes = "C2"
    row = n + 4
    bold = Font(bold=True)
    ws.cell(row, 1, "Synthèse").font = bold
    summary = [
        ("Profondeur moyenne (pondérée par la longueur)", d.mean_depth_m, "m"),
        ("Profondeur maximale", d.max_depth_m, "m"),
        ("Profondeur minimale", d.min_depth_m, "m"),
        ("Longueur sous la pente minimale", d.flat_length_m, "m"),
        ("Surface d'excès au-dessus de la profondeur cible", d.excess_area_m2, "m2"),
        ("Volume de déblai en excès", d.excess_volume_m3, "m3"),
        (f"Coût du déblai en excès (prix DEMO, {d.currency})", d.excess_cost, d.currency),
    ]
    if r.points:
        summary += [
            ("Volume de déblai économisé par la ligne optimisée", r.volume_saved_m3, "m3"),
            (f"Coût économisé (prix DEMO, {d.currency})", r.cost_saved, d.currency),
            ("Profondeur maximale après optimisation", r.max_depth_after_m, "m"),
        ]
    for k, (label, value, unit) in enumerate(summary, row + 1):
        ws.cell(k, 1, label)
        c = ws.cell(k, 8, value)
        c.number_format = "0.00"
        ws.cell(k, 9, unit)
    k = row + len(summary) + 2
    ws.cell(k, 1, "Remarques").font = bold
    texts = [*d.messages, r.message, *(["Variante B : " + r.variant_b.message] if r.variant_b else []),
             *m.flags, PROPOSAL]  # fmt: skip
    for text in dict.fromkeys(t for t in texts if t):
        k += 1
        ws.cell(k, 1, text)


# --------------------------------------------------------------------------- #
# Word
# --------------------------------------------------------------------------- #


def add_chapter(doc: DocxDocument, b: Any, number: int) -> None:
    """Chapter « Profondeur, pentes et ligne optimisée » of the note."""
    from hydra_etudes import m9_report as m9
    from hydra_etudes.m10_reseau.note import _bullets, _para, table

    m: ProfilM14 = b.m14
    d, r = m.depth, m.redesign
    doc.add_heading(f"{number} {CHAPTER}", level=1)
    _para(doc, PROPOSAL, bold=True, color=m9.RED)
    if m.accepted_review:
        doc.add_heading("Lecture du plan non revue", level=2)
        _bullets(doc, [f"{len(m.accepted_review)} cellule(s) à vérifier acceptée(s) telles que lues "
                       "(option --accept-review) : " + ", ".join(m.accepted_review)], color=m9.RED)
    if m.intake is not None and (m.intake.override or m.intake.unknown):
        doc.add_heading("Données du projet", level=2)
        rows = [f"{k} = {v['value']:.2f} ({'donnée du maître d’ouvrage' if v['origin'] == 'owner' else 'valeur saisie'}"
                f"{' ; ' + v['detail'] if v.get('detail') else ''})" for k, v in m.intake.override.items()]  # fmt: skip
        rows += [f"{k} : non fournie, valeur DEMO – à confirmer avec le maître d'ouvrage" for k in m.intake.unknown]
        _bullets(doc, rows)
    doc.add_heading("Profondeur et pentes du tracé dessiné", level=2)
    _bullets(doc, d.messages + d.warnings)
    after = {p.index: p for p in r.points}
    red = [i for i, p in enumerate(d.points) if p.depth_class in ("insuffisante", "forte")]
    table(
        doc, ("Point", "PK [m]", "TN [m]", "Projet [m]", "Profondeur [m]", "Classe", "Projet opt. [m]",
              "Prof. opt. [m]"),
        [(p.number, p.pk_m, p.tn_m, p.projet_m, p.depth_m, p.depth_class,
          after[p.index].projet_after_m if p.index in after else "",
          after[p.index].depth_after_m if p.index in after else "") for p in d.points],
        (1.2, 1.9, 1.9, 1.9, 2.1, 3.2, 2.4, 2.4), size_pt=7.5, red=red,
    )  # fmt: skip
    if d.flat_stretches:
        doc.add_heading("Tronçons sous la pente minimale", level=2)
        _bullets(doc, [s.message for s in d.flat_stretches])
    doc.add_heading("Points hauts et points bas du tracé", level=2)
    _bullets(doc, [f"Points hauts (ventouses) : {', '.join(f'P{x}' for x in d.numbers(d.high_points)) or 'aucun'}.",
                   f"Points bas (vidanges) : {', '.join(f'P{x}' for x in d.numbers(d.low_points)) or 'aucun'}."])  # fmt: skip
    doc.add_heading("Ligne optimisée (calque PROJET_OPTIMISE du dessin)", level=2)
    _para(doc, r.message)
    if r.m10 is not None:
        _bullets(doc, r.m10.messages)
    if r.variant_b is not None:
        doc.add_heading("Variante B (sens des tronçons libéré où la profondeur dépasse le maximum)", level=3)
        _para(doc, r.variant_b.message)
    _bullets(doc, [f for f in m.flags if f not in d.warnings])

