"""Word writer of the note de calcul (python-docx): prints a NoteModel, nothing else.

Cover and identity, sommaire (Word field), chapters 1-12, every step with a bookmark, the
synthesis table of chapter 11 linked to the steps, annexes. Watermark PROTOTYPE on every page
(M9 header helper). Words: config/note_template.yaml.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from hydra_etudes.m9_report import GREEN, GREY, MONO, RED, _field, _header_footer
from hydra_etudes.note.model import Chapter, NoteModel, StepLine, cfg, value_text


class Link:
    """A cell or paragraph text that jumps to a bookmark of the document."""

    def __init__(self, text: str, anchor: str) -> None:
        self.text, self.anchor = text, anchor


def _bookmark(paragraph: Any, name: str, bid: int) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bid))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bid))
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _link(paragraph: Any, text: str, anchor: str, size: float = 8) -> None:
    h = OxmlElement("w:hyperlink")
    h.set(qn("w:anchor"), anchor)
    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(size * 2)))
    for el in (color, u, sz):
        rpr.append(el)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    r.append(rpr)
    r.append(t)
    h.append(r)
    paragraph._p.append(h)


def _table(
    doc: DocxDocument,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float] | None = None,
    colors: Sequence[Any] | None = None,
) -> None:
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, headers, strict=True):
        run = c.paragraphs[0].add_run(str(h))
        run.font.bold, run.font.size = True, Pt(8)
    for i, row in enumerate(rows):
        cells = t.add_row().cells
        for c, v in zip(cells, row, strict=True):
            p = c.paragraphs[0]
            if isinstance(v, Link):
                _link(p, v.text, v.anchor)
            else:
                run = p.add_run(v if isinstance(v, str) else value_text(v))
                run.font.size = Pt(8)
                if colors and colors[i] is not None and c is cells[-2]:
                    run.font.bold, run.font.color.rgb = True, colors[i]
    if widths:  # grid + cells: Word reads the cells, LibreOffice the grid
        t.autofit = False
        for i, col in enumerate(t.columns):
            col.width = Cm(widths[i])
        for r in t.rows:
            for i, c in enumerate(r.cells):
                c.width = Cm(widths[i])
    doc.add_paragraph()


def _step(doc: DocxDocument, s: StepLine, bid: int) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_together = True
    p.add_run(f"{s.id} — {s.title}").bold = True
    for text in (s.formula, s.result):
        if text:
            p.add_run().add_break(WD_BREAK.LINE)
            r = p.add_run(text)
            r.font.name, r.font.size = MONO, Pt(9)
    if s.ref:
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(s.ref)
        r.font.size, r.font.color.rgb = Pt(8), GREY
    if s.check:
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(s.check)
        r.bold, r.font.color.rgb = True, GREEN if s.ok else RED
    if s.note:
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(s.note)
        r.italic, r.font.size = True, Pt(8)
    _bookmark(p, s.anchor, bid)


def _cover(doc: DocxDocument, m: NoteModel, c: dict[str, Any]) -> None:
    for _ in range(3):
        doc.add_paragraph()
    for text, size in ((c["title"], 28), (m.title, 16), (m.kind_label, 12)):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.bold, r.font.size = size > 12, Pt(size)
    doc.add_paragraph()
    _table(doc, c["identity_headers"], [list(x) for x in m.identity], [5.0, 12.0])
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(f"{c['watermark']} — {c['disclaimer']}")
    r.bold, r.font.color.rgb = True, RED
    doc.add_page_break()
    doc.add_heading(c["toc_title"], level=1)
    _field(doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
    doc.add_paragraph(c["toc_hint"]).runs[0].italic = True


def _chapter_head(doc: DocxDocument, ch: Chapter, c: dict[str, Any], with_counts: bool) -> None:
    doc.add_page_break()
    doc.add_heading(f"{ch.number} {ch.title}", level=1)
    doc.add_paragraph(ch.intro).runs[0].italic = True
    if with_counts and ch.n_steps:
        doc.add_paragraph(c["chapter_line"].format(n=ch.n_steps, c=ch.n_checks, f=ch.n_failed))


def _data_table(doc: DocxDocument, title: str, lines: Sequence[Any], headers: list[str]) -> None:
    if not lines:
        return
    doc.add_heading(title, level=2)
    _table(
        doc,
        headers,
        [[d.label, value_text(d.value, d.unit), d.unit, d.origin, d.source] for d in lines],
        [6.0, 2.5, 1.5, 3.5, 3.5],
    )


def _body(doc: DocxDocument, ch: Chapter, m: NoteModel, bid: list[int]) -> None:
    if ch.key_results:
        doc.add_heading(m.words["key_results_title"], level=2)
        _table(
            doc,
            ["Résultat", "Valeur", "Unité", "Étape"],
            [[k.label, value_text(k.value, k.unit), k.unit, k.step] for k in ch.key_results],
            [6.0, 4.0, 2.0, 5.0],
        )
    for t in ch.tables:
        doc.add_heading(t.title, level=2)
        _table(doc, t.headers, t.rows)
    for sec in ch.sections:
        doc.add_heading(sec.title or ch.title, level=2)
        for s in sec.steps:
            _step(doc, s, bid[0])
            bid[0] += 1


def build(m: NoteModel) -> DocxDocument:
    c = cfg()
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    _header_footer(doc, c["watermark"], c["disclaimer"], m.title)
    _cover(doc, m, c)
    bid = [1]
    n_id, n_data, n_sum, n_annex = (
        int(c[k]) for k in ("identity_chapter", "data_chapter", "summary_chapter", "annex_chapter")
    )
    for ch in m.chapters:
        _chapter_head(doc, ch, c, ch.number not in (n_sum,))
        if ch.number == n_id:
            project = next((v for k, v in m.identity if k == c["identity"][0]["label"]), "")
            text = c["object_text"].format(ouvrage=m.title, kind=m.kind_label)
            doc.add_paragraph(
                text + (c["object_project"].format(project=project) if project else ".")
            )
            _table(doc, c["identity_headers"], [list(x) for x in m.identity], [5.0, 12.0])
            doc.add_heading(c["references_title"], level=2)
            for r in m.references:
                doc.add_paragraph(r, style="List Bullet")
            if m.cited:
                doc.add_heading(c["cited_title"], level=2)
                for ref, n in m.cited:
                    doc.add_paragraph(f"{ref} ({n})", style="List Bullet")
        if ch.number == n_data:
            headers = list(c["data_headers"])
            _data_table(doc, c["data_title"], m.data, headers)
            _data_table(doc, c["project_data_title"], m.project_data, headers)
            confirm = [d for d in m.data + m.project_data if d.to_confirm]
            if confirm:
                doc.add_heading(c["to_confirm_title"], level=2)
                for d in confirm:
                    doc.add_paragraph(
                        f"{d.label} = {value_text(d.value, d.unit)} {d.unit}".rstrip()
                        + f" ({d.origin})",
                        style="List Bullet",
                    )
            for n in m.notes:
                doc.add_paragraph(n).runs[0].italic = True
        if ch.number == n_sum:
            ok = sum(1 for r in m.checks if r.ok)
            line = c["summary_line"].format(ok=ok, n=len(m.checks))
            if ok < len(m.checks):
                line += " " + c["summary_failed_first"]
            doc.add_paragraph(line)
            if m.checks:
                _table(
                    doc,
                    c["summary_headers"],
                    [
                        [
                            str(r.n),
                            Link(r.step, r.anchor),
                            r.title,
                            r.criterion,
                            r.margin,
                            c["summary_ok"] if r.ok else c["summary_ko"],
                            str(r.chapter),
                        ]
                        for r in m.checks
                    ],
                    [0.8, 4.0, 4.0, 4.5, 1.4, 1.8, 0.8],
                    colors=[GREEN if r.ok else RED for r in m.checks],
                )
            continue
        if ch.number == n_annex:
            a = c["annex"]
            if ch.key_results or ch.tables or ch.sections:
                doc.add_heading(a["quantities"], level=2)
            _body(doc, ch, m, bid)
            if m.files:
                doc.add_heading(a["files"], level=2)
                _table(doc, ["Fichier", "Nature"], [list(f) for f in m.files], [11.0, 6.0])
            doc.add_heading(a["trace"], level=2)
            doc.add_paragraph(m.trace_text)
            if m.unclassified:
                doc.add_heading(c["unclassified_title"], level=2)
                for s in m.unclassified:
                    _step(doc, s, bid[0])
                    bid[0] += 1
            continue
        if ch.empty and ch.number not in (n_id, n_data):
            doc.add_paragraph(c["empty"]).runs[0].italic = True
        _body(doc, ch, m, bid)
    return doc


def write(m: NoteModel, path: Path) -> Path:
    build(m).save(str(path))
    return path
