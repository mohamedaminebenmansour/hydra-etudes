"""Note de calcul of the pipe, chapter "Étude de l'adduction" (spec_M10 §8.4), and its figure.

The verdict and the DEMO values come first. Every CalcStep is printed: one paragraph each, except
the repeated ones (one per point, per slope block...), which are rows of the annex tables. Titles,
chapters and annex patterns: config/network_outputs.yaml `note`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Cm, Pt, RGBColor

from hydra_etudes import m9_report as m9
from hydra_etudes.m10_reseau.bundle import (
    NetworkBundle,
    closure_text,
    criteria_rows,
    equipment_rows,
    failures,
    import_flags,
    input_rows,
    number,
    substituted,
    verdict,
    with_unit,
)
from hydra_etudes.trace import CalcStep, pretty_ops

ORANGE = RGBColor(0x9A, 0x5B, 0x00)
TWIPS_PER_CM = 567


# --------------------------------------------------------------------------- #
# Text of one step
# --------------------------------------------------------------------------- #


def result_text(s: CalcStep) -> str:
    """'452.00 - 411.37 = 40.63 m'."""
    text, value = substituted(s), with_unit(s.value, s.unit)
    if s.check is not None:
        return f"{text}   →   {value}"
    return value if text == s.formula and not s.inputs else f"{text} = {value}"


def check_text(s: CalcStep) -> str:
    c = s.check
    if c is None:
        return ""
    margin = "" if c.margin_pct is None else f" (marge {c.margin_pct:.1f} %)"
    mark = f"{m9.OK_MARK} VÉRIFIÉ" if c.ok else f"{m9.KO_MARK} NON VÉRIFIÉ"
    return f"{mark} : {pretty_ops(c.criterion)}{margin}"


def annex_groups(
    steps: Sequence[CalcStep], patterns: Sequence[dict[str, str]]
) -> tuple[list[CalcStep], list[tuple[str, list[CalcStep]]]]:
    """(steps of the chapters, [(title, steps)] of the annex). A check is never in the annex."""
    rules = [(p["title"], re.compile(p["pattern"])) for p in patterns]
    groups: dict[str, list[CalcStep]] = {title: [] for title, _ in rules}
    main = []
    for s in steps:
        title = next((t for t, r in rules if s.check is None and r.search(s.id)), None)
        (main if title is None else groups[title]).append(s)
    return main, [(t, g) for t, g in groups.items() if g]


# --------------------------------------------------------------------------- #
# docx helpers
# --------------------------------------------------------------------------- #


def table(
    doc: DocxDocument, headers: Sequence[str], rows: Sequence[Sequence[Any]],
    widths: Sequence[float], size_pt: float = 8.0, red: Sequence[int] = (),
) -> None:  # fmt: skip
    """Table written as XML in one go (python-docx is too slow for a thousand rows).

    The first row is repeated on every page; `red` = indices of the rows in red.
    """
    half = round(2 * size_pt)

    def cell(text: Any, width: float, bold: bool, color: str) -> str:
        style = f'{"<w:b/>" if bold else ""}{color}<w:sz w:val="{half}"/>'
        return (
            f'<w:tc><w:tcPr><w:tcW w:w="{round(width * TWIPS_PER_CM)}" w:type="dxa"/></w:tcPr><w:p>'
            f'<w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr><w:r><w:rPr>{style}</w:rPr>'
            f'<w:t xml:space="preserve">{escape(number(text))}</w:t></w:r></w:p></w:tc>'
        )

    def line(values: Sequence[Any], head: bool = False, alert: bool = False) -> str:
        color = '<w:color w:val="CF222E"/>' if alert else ""
        cells = "".join(
            cell(v, w, head or alert, color) for v, w in zip(values, widths, strict=True)
        )
        props = "<w:cantSplit/>" + ("<w:tblHeader/>" if head else "")
        return f"<w:tr><w:trPr>{props}</w:trPr>{cells}</w:tr>"

    grid = "".join(f'<w:gridCol w:w="{round(w * TWIPS_PER_CM)}"/>' for w in widths)
    body = "".join(line(r, alert=i in red) for i, r in enumerate(rows))
    xml = (
        f'<w:tbl {nsdecls("w")}><w:tblPr><w:tblStyle w:val="TableGrid"/>'
        f'<w:tblW w:w="{round(sum(widths) * TWIPS_PER_CM)}" w:type="dxa"/>'
        f'<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>'
        f"{line(headers, head=True)}{body}</w:tbl>"
    )
    doc.add_paragraph()._p.addprevious(parse_xml(xml))


def _para(doc: DocxDocument, text: str, *, color: RGBColor | None = None, bold: bool = False,
          style: str | None = None) -> None:  # fmt: skip
    r = doc.add_paragraph(style=style).add_run(text)
    r.bold = bold
    if color is not None:
        r.font.color.rgb = color


def _bullets(doc: DocxDocument, texts: Sequence[str], color: RGBColor | None = None) -> None:
    for t in texts:
        _para(doc, t, color=color, style="List Bullet")


def _step(doc: DocxDocument, s: CalcStep) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_together = True
    p.add_run(f"{s.id} — {s.title}").bold = True

    def add(text: str, size: float, **kw: Any) -> None:
        if not text:
            return
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.bold, r.italic = kw.get("bold"), kw.get("italic")
        if "font" in kw:
            r.font.name = kw["font"]
        if "color" in kw:
            r.font.color.rgb = kw["color"]

    if m9.is_info(s):
        add(str(s.value), 9)
    else:
        add(pretty_ops(s.formula), 9, font=m9.MONO)
        add(result_text(s), 9, font=m9.MONO)
    add(f"Réf. : {s.reference}", 8, color=m9.GREY)
    add(check_text(s), 10, bold=True, color=m9.GREEN if s.ok else m9.RED)
    add(f"Note : {s.note}" if s.note else "", 8, italic=True)


# --------------------------------------------------------------------------- #
# Figure: whole profile with the heads and the water hammer envelope
# --------------------------------------------------------------------------- #


def write_figure(b: NetworkBundle, path: Path) -> None:
    """Pipe, ground, grade line, static line and envelope of the water hammer along the PK."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    st = b.study
    pts = st.profile.points
    pk = [p.pk_m for p in pts]
    fig = Figure(figsize=(10, 5.2), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    ax.plot(pk, [p.tn_m for p in pts], color="#9a6b3f", lw=1, label="Terrain naturel")
    ax.plot(pk, [p.projet_m for p in pts], color="#1f4e9c", lw=1.8, label="Conduite")
    res, wh = st.results[0], st.water_hammer[0]
    z = [r.z_pipe_m for r in res.points]
    static = res.points[0].P_stat_m + z[0]
    ax.plot(pk, [r.H_m for r in res.points], color="#b0208f", lw=1.8, label="Ligne piézométrique")
    ax.axhline(static, color="#666666", lw=1, ls="--", label="Ligne statique (débit nul)")
    for other in st.results[1:]:
        ax.plot(pk, [r.H_m for r in other.points], lw=1.2, label=other.scenario.title)
    low = [q.P_min_m + v for q, v in zip(wh.points, z, strict=True)]
    high = [q.P_max_m + v for q, v in zip(wh.points, z, strict=True)]
    ax.fill_between(pk, low, high, color="#f2a33a", alpha=0.18, lw=0,
                    label="Enveloppe du coup de bélier")  # fmt: skip
    limit = wh.cavitation_limit_m
    bad = [q.P_min_m < limit for q in wh.points]
    if any(bad):
        ax.plot([p for p, k in zip(pk, bad, strict=True) if k],
                [v for v, k in zip(z, bad, strict=True) if k], "o", ms=3.5, color="#cf222e",
                label=f"Cavitation possible (P min < {limit:.1f} m)")  # fmt: skip
    for kind, marker in (("ventouse", "^"), ("vidange", "v")):
        found = [p for p in st.equipment.proposals if p.type == kind]
        if found:
            ax.plot([p.pk_m for p in found], [p.z_m for p in found], marker, ms=6, color="#1a7f37",
                    ls="none", label=f"{kind.capitalize()} proposée")  # fmt: skip
    ax.set_xlabel("PK [m]")
    ax.set_ylabel("Altitude [m NGT]")
    ax.set_xlim(pk[0], pk[-1])
    ax.grid(alpha=0.3)
    ax.set_title(f"{b.labels.plan} – {b.labels.title}", loc="left", fontsize=10)
    ax.text(0.5, 0.5, b.cfg["watermark"], transform=ax.transAxes, ha="center", va="center",
            fontsize=54, color="#888888", alpha=0.15, rotation=15)  # fmt: skip
    demo = b.cfg["drawing"]["texts"]["demo"] if b.demo_head else ""
    fig.legend(*ax.get_legend_handles_labels(), loc="outside lower center", ncols=4, fontsize=8,
               title=f"{b.cfg['notice']}{demo}", title_fontsize=8)  # fmt: skip
    fig.savefig(path, dpi=150)


# --------------------------------------------------------------------------- #
# Tables of the chapters
# --------------------------------------------------------------------------- #


def _data(doc: DocxDocument, b: NetworkBundle) -> None:
    rows = input_rows(b)
    doc.add_heading("Valeurs de la conduite et leur origine", level=2)
    table(doc, ("Grandeur", "Valeur", "Unité", "Origine", "Statut"), rows,
          (5.0, 1.8, 1.2, 6.8, 2.2), red=[i for i, r in enumerate(rows) if r[4]])  # fmt: skip
    doc.add_heading("Critères de calcul (DEMO, à confirmer par l'ingénieur)", level=2)
    table(doc, ("Critère", "Valeur", "Unité", "Configuration"),
          [(n, f"{v:g}", u, k) for n, v, u, k in criteria_rows(b)],
          (7.6, 1.6, 1.3, 6.5))  # fmt: skip


def _profile(doc: DocxDocument, b: NetworkBundle) -> None:
    flags = import_flags(b)
    doc.add_heading("Réserves sur le profil", level=2)
    if flags:
        _bullets(doc, flags, ORANGE)
    else:
        doc.add_paragraph("Aucune réserve signalée à la lecture du plan.")
    if b.flagged:
        table(doc, ("Point", "PK [m]", "Remarque du levé (valeur corrigée ou déduite)"),
              [(p.point, number(p.pk_m, "m"), p.note) for p in b.flagged],
              (1.5, 2.2, 13.3))  # fmt: skip


def _hydraulics(doc: DocxDocument, b: NetworkBundle) -> None:
    for r in b.study.results:
        _bullets(doc, [r.proposal.text, *r.remarks])


def _slopes(doc: DocxDocument, b: NetworkBundle) -> None:
    s = b.study.slopes
    doc.add_paragraph(f"{len(s.blocks)} tronçons droits. Les remarques ci-dessous ne sont pas des "
                      "non-conformités.")  # fmt: skip
    _bullets(doc, s.remarks)


def _equipment(doc: DocxDocument, b: NetworkBundle) -> None:
    doc.add_paragraph(b.study.equipment.comparison_text)
    rows = []
    for e in equipment_rows(b):
        p = e["proposal"]
        rows.append((
            e["type"].capitalize(),
            "-" if e["real_pk_m"] is None else f"{e['real_pk_m']:.0f}",
            f"{p.pk_m:.0f} (point {p.point})" if p else "-", e["status"], p.reason if p else "",
        ))  # fmt: skip
    table(doc, ("Type", "PK plan [m]", "PK calcul [m]", "Statut", "Raison"), rows,
          (1.8, 1.9, 3.4, 3.6, 6.3))  # fmt: skip


def _hammer(doc: DocxDocument, b: NetworkBundle) -> None:
    for i, w in enumerate(b.study.water_hammer):
        _para(doc, closure_text(b, i), bold=True, color=None if w.ok else m9.RED)
        table(
            doc,
            ("PN", "Célérité [m/s]", "dH [m]", "P stat [bar]", "P max [bar]", "k × PN [bar]",
             "P min [m]", "Limite [m]", "Verdict"),
            [(f"{c.PN_bar:g}{' (étude)' if c.adopted else ''}", f"{c.celerity_m_s:.0f}",
              f"{c.dH_m:.2f}", f"{c.P_stat_max_bar:.2f}", f"{c.P_max_bar:.2f}",
              f"{c.limit_bar:.2f}", f"{c.P_min_m:.2f}", f"{w.cavitation_limit_m:.2f}",
              "VÉRIFIÉ" if c.ok else "NON VÉRIFIÉ") for c in w.classes],
            (2.1, 1.8, 1.6, 1.8, 1.8, 1.9, 1.7, 1.7, 2.6),
            red=[k for k, c in enumerate(w.classes) if not c.ok],
        )  # fmt: skip
        _bullets(doc, w.remarks)


def _quantities(doc: DocxDocument, b: NetworkBundle) -> None:
    q = b.study.quantities
    _para(doc, f"Tous les montants : {q.price_label}. Ce n'est pas un devis. {q.excluded}",
          bold=True, color=ORANGE)  # fmt: skip
    table(
        doc, ("Poste", "Unité", "Quantité", f"Prix DEMO [{q.currency}]", f"Montant [{q.currency}]"),
        [*((r.label, r.unit, f"{r.quantity:.2f}", f"{r.unit_price:.2f}", f"{r.amount:.2f}")
           for r in q.rows), ("TOTAL DEMO", "", "", "", f"{q.total:.2f}")],
        (7.6, 1.2, 2.6, 2.8, 2.8),
    )  # fmt: skip
    _bullets(doc, q.remarks)


CHAPTER_TABLES = {
    "M10.SCN.": _data, "M10.PROF.": _profile, "M10.HYD.": _hydraulics, "M10.PENTE.": _slopes,
    "M10.EQP.": _equipment, "M10.WH.": _hammer, "M10.QTY.": _quantities,
}  # fmt: skip


# --------------------------------------------------------------------------- #
# Document
# --------------------------------------------------------------------------- #


def _cover(doc: DocxDocument, b: NetworkBundle) -> None:
    ncfg, tb = b.cfg["note"], b.cfg["title_block"]

    def centred(text: str, size: float, **kw: Any) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.bold, r.font.size = kw.get("bold"), Pt(size)
        if "color" in kw:
            r.font.color.rgb = kw["color"]

    for _ in range(3):
        doc.add_paragraph()
    centred(ncfg["title"], 28, bold=True)
    centred(b.subtitle, 18)
    centred(b.labels.title, 14)
    centred(f"{b.labels.plan} : de {b.labels.start} vers {b.labels.end}", 12)
    doc.add_paragraph()
    rows = [tuple(str(tb[k]).partition(" : ")[::2]) for k in
            ("project", "owner", "office", "author", "checker", "revision")]  # fmt: skip
    table(doc, ("Rubrique", ""), [*rows, ("Date", b.date), ("Profil", f"{b.name}.csv")],
          (6.0, 11.0), size_pt=10)  # fmt: skip
    centred(b.cfg["notice"], 14, bold=True, color=m9.RED)
    centred(b.cfg["notice_en"], 11, color=m9.RED)
    doc.add_page_break()


def _summary(doc: DocxDocument, b: NetworkBundle, figure: Path | None) -> None:
    st, bad = b.study, failures(b)
    res, q = st.results[0], st.quantities
    doc.add_heading("Résumé et conclusion", level=1)
    _para(doc, verdict(b), bold=True, color=m9.RED if bad else m9.GREEN)
    _bullets(doc, bad, m9.RED)
    confirm = [r for r in input_rows(b) if r[4]]
    if confirm:
        _para(doc, "Les résultats dépendent de valeurs DEMO, à confirmer avant toute conclusion :",
              bold=True, color=ORANGE)  # fmt: skip
        _bullets(doc, [f"{n} = {with_unit(v, u)} : {o}" for n, v, u, o, _ in confirm], ORANGE)
    flags = import_flags(b)
    if flags:
        _para(doc, "Réserves sur le profil :", bold=True, color=ORANGE)
        _bullets(doc, flags, ORANGE)
    doc.add_paragraph(
        f"La conduite {b.labels.plan} va de {b.labels.start} à {b.labels.end} sur "
        f"{st.geometry.total_length_m:.2f} m ({st.geometry.n_points} points levés). Tube du "
        f"calcul : {st.resolved.pipe.designation}."
    )
    table(
        doc, ("Résultat", "Valeur", "Remarque"),
        [
            ("Vitesse", f"{res.V_m_s:.2f} m/s", res.scenario.title),
            ("Perte de charge totale", f"{res.dH_total_m:.2f} m",
             "linéaire et singulière, formule retenue : " + res.method),
            ("Pression statique maximale",
             f"{res.P_stat_max_m:.2f} m = {res.P_stat_max_bar:.2f} bar",
             f"point {res.P_stat_max_point}, limite {res.PN_limit_bar:g} bar"),
            ("Pression dynamique minimale", f"{res.P_dyn_min_m:.2f} m",
             f"point {res.P_dyn_min_point}"),
            ("Pression avec coup de bélier",
             f"{st.water_hammer[0].P_max_bar:.2f} bar / {st.water_hammer[0].P_min_m:.2f} m",
             "maximum / minimum"),
            ("Ventouses et vidanges proposées", f"{q.n_ventouses} et {q.n_vidanges}",
             st.equipment.comparison_text),
            ("Montant total DEMO", f"{q.total:.0f} {q.currency}", q.price_label),
        ],
        (5.2, 4.8, 7.0),
    )  # fmt: skip
    if figure is not None and figure.is_file():
        doc.add_picture(str(figure), width=Cm(17))


def build(b: NetworkBundle, figure: Path | None = None, files: Sequence[str] = ()) -> DocxDocument:
    ncfg = b.cfg["note"]
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.title = f"{b.subtitle} – {b.labels.plan}"
    doc.core_properties.author = "hydra-etudes"
    m9._header_footer(doc, b.cfg["watermark"], b.cfg["notice"], b.labels.plan)

    _cover(doc, b)
    _summary(doc, b, figure)
    main, annex = annex_groups(b.trace.steps, ncfg["annex_patterns"])
    left = list(main)
    extra_chapters = 0
    for n, ch in enumerate(ncfg["chapters"], 1):
        prefixes = tuple(ch["prefixes"])
        doc.add_heading(f"{n} {ch['title']}", level=1)
        for prefix in prefixes:
            if prefix in CHAPTER_TABLES:
                CHAPTER_TABLES[prefix](doc, b)
        own = [s for s in left if s.id.startswith(prefixes)]
        left = [s for s in left if not s.id.startswith(prefixes)]
        if own:
            doc.add_heading("Calculs", level=2)
        for s in own:
            _step(doc, s)
    if left:  # a new module without a chapter: never lost
        doc.add_heading("Autres calculs", level=1)
        for s in left:
            _step(doc, s)

    if b.m14 is not None:  # M14: « Profondeur, pentes et ligne optimisée »
        from hydra_etudes.m14_profil import outputs as m14_outputs

        extra_chapters = 1
        m14_outputs.add_chapter(doc, b, len(ncfg["chapters"]) + 1)
    n = len(ncfg["chapters"]) + 1 + extra_chapters
    doc.add_heading(f"{n} Synthèse des vérifications", level=1)
    _para(doc, verdict(b), bold=True, color=m9.RED if b.failed else m9.GREEN)
    checks = [s for s in b.trace.checks() if s.check]
    table(
        doc, ("Id", "Vérification", "Valeur", "Limite", "Unité", "Verdict"),
        [(s.id, s.title, number(s.check.lhs, s.check.unit), number(s.check.rhs, s.check.unit),
          s.check.unit, "VÉRIFIÉ" if s.check.ok else "NON VÉRIFIÉ") for s in checks],
        (5.0, 5.2, 1.7, 1.7, 1.2, 2.2), size_pt=7.5,
        red=[i for i, s in enumerate(checks) if not s.ok],
    )  # fmt: skip
    if files:
        doc.add_heading("Fichiers joints", level=2)
        _bullets(doc, files)
    doc.add_heading("Références", level=2)
    _bullets(doc, sorted({s.reference for s in b.trace.steps}))

    doc.add_page_break()
    doc.add_heading("Annexe : calculs répétés", level=1)
    doc.add_paragraph("Une ligne par calcul, avec le même identifiant que dans la trace.")
    for k, (title, steps) in enumerate(annex, 1):
        doc.add_heading(f"A{k} {title}", level=2)
        formulas = list(dict.fromkeys(pretty_ops(s.formula) for s in steps))
        info = all(m9.is_info(s) for s in steps)
        if info:
            table(doc, ("Id", "Remarque"), [(s.id, str(s.value)) for s in steps], (5.4, 11.6),
                  size_pt=7)  # fmt: skip
            continue
        for f in formulas:
            _para(doc, f)
        table(
            doc, ("Id", "Objet", "Calcul", "Valeur", "Unité"),
            [(s.id, s.note if s.note.startswith("Point") else s.title, substituted(s),
              number(s.value, s.unit), s.unit) for s in steps],
            (4.2, 4.6, 5.6, 1.5, 1.1), size_pt=7,
        )  # fmt: skip
    return doc


def write_docx(
    b: NetworkBundle, path: Path, figure: Path | None = None, files: Sequence[str] = ()
) -> None:
    build(b, figure, files).save(str(path))
