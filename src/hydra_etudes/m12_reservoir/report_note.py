"""Note de justification of a new reservoir and the engineer review sheet (spec_M12 §0 steps 10-11,
spec_M12_llm §3-4, step N8), in French. PROTOTYPE, not for construction.

Note (note_reservoir.docx):
- part A, justification: présentation, choix du type, comparaison des 3 finalistes, sensibilité,
  durabilité et risques, valeurs à confirmer; the paragraphs come from assistant.py (rules
  templates, or a model text that passed the NUMBER GUARD: labelled « Texte rédigé par
  l'assistant IA – à relire » with the provider · model);
- part B, the note de calcul of the chosen variant: every step of the trace (preliminary study,
  chosen variant, optimiser, sensitivity) in the chapters of its section (M9 `group_steps`), printed
  as in the M10 / M11 notes; then the summary of the checks and the references.
Review sheet (fiche_revue.docx): one page: 10 smallest margins, DEMO values to confirm, risks
covered by a rule only, questions to the owner, synthesis paragraph (NUMBER GUARD).
Reuses the M9 header / footer (PROTOTYPE watermark) and the M10 docx helpers. Texts:
config/reservoir_outputs.yaml `note`, `review`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from hydra_etudes import m9_report as m9
from hydra_etudes.assistant import Paragraph, fr
from hydra_etudes.m10_reseau.bundle import number
from hydra_etudes.m10_reseau.note import ORANGE, _bullets, _para, _step, table
from hydra_etudes.m12_reservoir.report_bundle import ReportBundle

# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _page(doc: DocxDocument, b: ReportBundle, margin_cm: float = 2.0) -> None:
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(margin_cm)
    sec.top_margin = sec.bottom_margin = Cm(margin_cm)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.author = "hydra-etudes"
    name = str(b.prelim.project.value("nom"))
    m9._header_footer(doc, b.cfg["watermark"], b.cfg["notice"], name)


def label_text(p: Paragraph | Mapping[str, Any], cfg: Mapping[str, Any]) -> str:
    """« Texte rédigé par l'assistant IA – à relire — ollama · llama3 » or the rules label."""
    d = p if isinstance(p, Mapping) else p.model_dump()
    if d["source"] == "ia":
        return cfg["note"]["ai_label"].format(label=d["label"], by=d["answered_by"])
    return cfg["note"]["rules_label"].format(label=d["label"])


def _assistant_para(
    doc: DocxDocument,
    p: Paragraph | Mapping[str, Any] | None,
    cfg: Mapping[str, Any],
    size: float | None = None,
) -> None:
    if p is None:
        return
    d = p if isinstance(p, Mapping) else p.model_dump()
    para = doc.add_paragraph()
    r = para.add_run(d["text"])
    if size:
        r.font.size = Pt(size)
    lab = doc.add_paragraph()
    lr = lab.add_run(label_text(d, cfg))
    lr.italic, lr.font.size, lr.font.color.rgb = True, Pt(size or 8), m9.GREY
    if d.get("reason"):
        nr = lab.add_run(" " + cfg["note"]["guard_reason"].format(reason=d["reason"]))
        nr.italic, nr.font.size, nr.font.color.rgb = True, Pt(size or 8), ORANGE


def money(x: Any, cur: str) -> str:
    return "-" if x is None else f"{fr(round(float(x)))} {cur}"


def pct(x: Any) -> str:
    return "-" if x is None else f"{float(x):.1f}"


def _demo_answers(b: ReportBundle) -> list[Any]:
    return [a for a in b.prelim.project.answers.values() if a.origin == "demo"]


# --------------------------------------------------------------------------- #
# Part A: justification
# --------------------------------------------------------------------------- #


def _cover(doc: DocxDocument, b: ReportBundle) -> None:
    n = b.cfg["note"]

    def centred(text: str, size: float, **kw: Any) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.bold, r.font.size = kw.get("bold"), Pt(size)
        if "color" in kw:
            r.font.color.rgb = kw["color"]

    for _ in range(3):
        doc.add_paragraph()
    centred(n["title"], 28, bold=True)
    centred(n["subtitle"], 14)
    row = b.chosen_row
    if row:
        centred(row["variante"], 11)
    doc.add_paragraph()
    p = b.prelim.project
    rows = [(lab, str(p.value(q) if q in p.answers else "-")) for lab, q in n["cover_rows"]]
    rows += [
        ("Volume utile", f"{fr(b.results['projet']['volume_m3'])} m3"),
        ("Date", b.date),
        ("Révision", n["revision"]),
        ("Auteur", n["author"]),
        ("Vérificateur", n["checker"]),
    ]
    table(doc, ("Rubrique", ""), rows, (6.0, 11.0), size_pt=10)
    centred(b.cfg["notice"], 14, bold=True, color=m9.RED)
    doc.add_page_break()
    doc.add_heading(n["contents"], level=1)
    m9._field(doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
    doc.add_paragraph(n["contents_hint"])


def _presentation(doc: DocxDocument, b: ReportBundle) -> None:
    n, r = b.cfg["note"], b.results
    _assistant_para(doc, b.paragraphs.get("presentation"), b.cfg)
    _para(
        doc,
        n["counts_line"].format(
            n=r["nombre"]["variantes"],
            ok=r["nombre"]["conformes"],
            ko=r["nombre"]["rejetees"],
            by=n["rank_by"].get(r["classement_par"], r["classement_par"]),
        ),
    )


def _type(doc: DocxDocument, b: ReportBundle) -> None:
    n = b.cfg["note"]
    rows = [
        (
            o.label,
            n["word_yes"] if o.feasible else n["word_no"],
            n["word_yes"] if o.retained else n["word_no"],
            " ".join(o.reasons),
        )
        for o in b.prelim.types.options
    ]
    table(doc, n["type_table"], rows, (3.6, 1.6, 1.4, 10.4), size_pt=8)
    _assistant_para(doc, b.paragraphs.get("justification"), b.cfg)


def _finalists(doc: DocxDocument, b: ReportBundle) -> None:
    n, r, cur = b.cfg["note"], b.results, b.results["devise"]
    rows = [
        (
            f["rang"],
            b.type_label(f["type"]),
            f["variante"],
            money(f["premier_etablissement"], cur),
            money(f["cout_global"], cur),
            money(f["cout_par_m3"], cur),
            pct(f["marge_min_pct"]),
            number(f["beton_m3"]),
            number(f["acier_kg"]),
        )
        for f in r["finalistes"]
    ]
    table(doc, n["finalists_table"], rows, (1.0, 2.2, 4.6, 1.9, 1.9, 1.5, 1.3, 1.3, 1.3), size_pt=7)
    d = r.get("comparaison_demo")
    if d:
        conf = (
            n["demo_ok"]
            if d["demo_variant_compliant"]
            else n["demo_ko"].format(motif=d["demo_variant_reason"] or "-")
        )
        _para(
            doc,
            n["demo_line"].format(
                pe=money(d["first_cost"], cur), cg=money(d["lifecycle_cost"], cur), conf=conf
            ),
        )
    _assistant_para(doc, b.paragraphs.get("comparaison"), b.cfg)
    if r["rejets_par_motif"]:
        _para(doc, n["rejected_title"], bold=True)
        table(doc, n["rejected_table"], list(r["rejets_par_motif"].items()), (12.0, 3.0), size_pt=8)


def _sensitivity(doc: DocxDocument, b: ReportBundle) -> None:
    n, cur = b.cfg["note"], b.results["devise"]
    rows = [
        (
            s["finalist"],
            s["label"],
            n["word_yes"] if s["passes"] else n["word_no"],
            money(s["cost_base"], cur),
            money(s["cost_new"], cur),
            f"{s['change_pct']:+.1f}",
            s["note"],
        )
        for s in b.results.get("sensibilite", [])
    ]
    if not rows:
        _para(doc, n["sensitivity_none"])
        return
    table(
        doc,
        n["sensitivity_table"],
        rows,
        (1.4, 2.6, 1.3, 2.1, 2.1, 1.6, 5.9),
        size_pt=7.5,
        red=[i for i, s in enumerate(b.results["sensibilite"]) if not s["passes"]],
    )


def _durability(doc: DocxDocument, b: ReportBundle) -> None:
    n, rv = b.cfg["note"], b.review
    dur = [s for s in b.chosen.get("steps", []) if s.id.startswith("M12.DUR.") and s.check]
    if dur:
        _para(doc, n["durability_checks"], bold=True)
        table(
            doc,
            n["durability_table"],
            [
                (s.id, s.title, pct(s.check.margin_pct), b.cfg["review"]["ok" if s.ok else "ko"])
                for s in dur
            ],
            (5.0, 8.4, 1.6, 2.0),
            size_pt=7.5,
            red=[i for i, s in enumerate(dur) if not s.ok],
        )
    if rv["risques_regles"]:
        _para(doc, n["rules_title"], bold=True)
        table(
            doc,
            n["rules_table"],
            [(x["id"], x["titre"], x["note"]) for x in rv["risques_regles"]],
            (4.0, 5.0, 8.0),
            size_pt=7.5,
        )
    _assistant_para(doc, b.paragraphs.get("vigilance"), b.cfg)


def _confirm(doc: DocxDocument, b: ReportBundle) -> None:
    n = b.cfg["note"]
    demo = _demo_answers(b)
    _para(doc, n["confirm_intro"], color=ORANGE)
    table(
        doc,
        n["confirm_table"],
        [(a.text, a.display, a.source) for a in demo],
        (8.0, 3.0, 6.0),
        size_pt=7.5,
    )
    if b.prelim.project.assumptions:
        _para(doc, n["assumptions_title"], bold=True)
        _bullets(
            doc, [f"{a.text} : {a.display} ({a.source})" for a in b.prelim.project.assumptions]
        )
    _para(doc, n["config_title"], bold=True)
    _bullets(doc, n["config_files"])


PART_A = (
    ("presentation", _presentation),
    ("type", _type),
    ("finalists", _finalists),
    ("sensitivity", _sensitivity),
    ("durability", _durability),
    ("confirm", _confirm),
)


# --------------------------------------------------------------------------- #
# Part B: note de calcul of the chosen variant
# --------------------------------------------------------------------------- #


def _calculation(doc: DocxDocument, b: ReportBundle, files: Sequence[str]) -> None:
    n = b.cfg["note"]
    doc.add_page_break()
    doc.add_heading(n["part_b"], level=1)
    if not b.chosen:
        _para(doc, n["no_variant"], bold=True, color=m9.RED)
    else:
        _para(doc, b.chosen_row["variante"], bold=True)
    _para(doc, n["part_b_intro"])
    names, secs = n["calc_chapters"], n["sections"]
    for ch, sections in m9.group_steps(b.steps).items():
        doc.add_heading(f"{ch} {names.get(ch, '')}".strip(), level=2)
        for section, steps in sections.items():
            doc.add_heading(f"{section} {secs.get(section, '')}".strip(), level=3)
            for s in steps:
                _step(doc, s)
    checks = [s for s in b.chosen.get("steps", []) if s.check is not None]
    doc.add_heading(n["summary_title"], level=2)
    ko = [s for s in checks if not s.ok]
    _para(
        doc,
        n["summary_line"].format(n=len(checks), ok=len(checks) - len(ko), ko=len(ko)),
        bold=True,
        color=m9.RED if ko else m9.GREEN,
    )
    table(
        doc,
        n["summary_table"],
        [
            (
                s.id,
                s.title,
                number(s.check.lhs, s.check.unit),
                number(s.check.rhs, s.check.unit),
                s.check.unit,
                b.cfg["review"]["ok" if s.ok else "ko"],
            )
            for s in checks
        ],
        (5.0, 5.2, 1.7, 1.7, 1.2, 2.2),
        size_pt=7,
        red=[i for i, s in enumerate(checks) if not s.ok],
    )
    if files:
        doc.add_heading(n["files_title"], level=2)
        _bullets(doc, files)
    doc.add_heading(n["references_title"], level=2)
    _bullets(doc, sorted({s.reference for s in b.steps}))


def build_note(b: ReportBundle, files: Sequence[str] = ()) -> DocxDocument:
    n = b.cfg["note"]
    doc = Document()
    _page(doc, b)
    doc.core_properties.title = n["title"]
    _cover(doc, b)
    doc.add_page_break()
    doc.add_heading(n["part_a"], level=1)
    for i, (key, writer) in enumerate(PART_A, start=1):
        doc.add_heading(f"A{i} {n['chapters'][key]}", level=2)
        writer(doc, b)
    _calculation(doc, b, files)
    return doc


def write_note(b: ReportBundle, path: Path, files: Sequence[str] = ()) -> Path:
    build_note(b, files).save(str(path))
    return path


# --------------------------------------------------------------------------- #
# Review sheet (one page)
# --------------------------------------------------------------------------- #


def demo_line(b: ReportBundle) -> str:
    """DEMO values in one paragraph, cut at max_demo_chars (the note lists them all)."""
    rc = b.cfg["review"]
    items = [f"{v['id']} = {v['valeur']}" for v in b.review["valeurs_demo"]]
    out: list[str] = []
    for i, it in enumerate(items):
        if len("; ".join([*out, it])) > int(rc["max_demo_chars"]):
            return "; ".join(out) + " " + rc["more"].format(n=len(items) - i)
        out.append(it)
    return "; ".join(out)


def build_review(b: ReportBundle) -> DocxDocument:
    rc, rv = b.cfg["review"], b.review
    size = float(rc["font_pt"])
    doc = Document()
    _page(doc, b, margin_cm=1.5)
    doc.styles["Normal"].font.size = Pt(size)
    doc.styles["Normal"].paragraph_format.space_after = Pt(2)
    doc.styles["List Bullet"].paragraph_format.space_after = Pt(0)
    doc.core_properties.title = rc["title"]

    def head(text: str, big: float = size + 1) -> None:
        r = doc.add_paragraph().add_run(text)
        r.bold, r.font.size = True, Pt(big)

    head(rc["title"], 14)
    row = b.chosen_row
    _para(
        doc,
        rc["subtitle"].format(variante=row["variante"] if row else b.cfg["workbook"]["no_variant"]),
    )
    _para(doc, f"{b.cfg['notice']} — {b.date}", bold=True, color=m9.RED)
    m = rv["marges"]
    head(rc["margins"].format(n=len(m)))
    table(
        doc,
        rc["margins_table"],
        [(x["id"], x["titre"], f"{x['marge_pct']:.2f}", rc["ok" if x["ok"] else "ko"]) for x in m],
        (5.2, 9.6, 1.6, 1.6),
        size_pt=7,
        red=[i for i, x in enumerate(m) if not x["ok"]],
    )
    head(rc["demo"].format(n=len(rv["valeurs_demo"])))
    _para(doc, demo_line(b))
    head(rc["risks"])
    _bullets(
        doc, [f"{x['titre']} ({x['id']}) : {x['note']}".rstrip(" :") for x in rv["risques_regles"]]
    )
    head(rc["questions"])
    _bullets(doc, rv["questions"])
    if rv.get("paragraphe"):
        head(rc["synthesis"])
        _assistant_para(doc, rv["paragraphe"], b.cfg, size)
    _para(doc, rc["signature"], bold=True)
    return doc


def write_review(b: ReportBundle, path: Path) -> Path:
    build_review(b).save(str(path))
    return path
