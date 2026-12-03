"""M9: note de calcul (python-docx), spec_outputs §5.

Built only from StudyResult (inputs, trace, results) and config/outputs.yaml
(labels). Chapters follow spec_00 §4; each CalcStep goes to the chapter given by
the first number of its section and is printed as: id — title, formula,
substituted = value unit, reference, check ✔/✘. Watermark PROTOTYPE on every page.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from hydra_etudes.config import load_config
from hydra_etudes.m8_quantities import quantities
from hydra_etudes.models import StudyResult
from hydra_etudes.trace import CalcStep, fmt_value

OK_MARK, KO_MARK = "✔", "✘"
GREEN, RED, GREY = (
    RGBColor(0x1A, 0x7F, 0x37),
    RGBColor(0xCF, 0x22, 0x2E),
    RGBColor(0x55, 0x5F, 0x66),
)
MONO = "Consolas"
SUMMARY_CHAPTER = 11


# --------------------------------------------------------------------------- #
# Pure formatting (tested)
# --------------------------------------------------------------------------- #


def chapter_of(s: CalcStep) -> int:
    head = s.section.split(".", 1)[0].strip()
    return int(head) if head.isdigit() else SUMMARY_CHAPTER


def section_key(section: str) -> tuple[int, ...]:
    return tuple(int(p) if p.isdigit() else 0 for p in section.split("."))


def _unit(unit: str) -> str:
    return "" if unit in ("", "-") else f" {unit}"


def is_info(s: CalcStep) -> bool:
    """Text-only step (Recorder.info): value is the text itself."""
    return isinstance(s.value, str) and s.check is None


def check_text(s: CalcStep) -> str:
    c = s.check
    if c is None:
        return ""
    margin = "" if c.margin_pct is None else f" (margin {c.margin_pct:.1f} %)"
    return f"{OK_MARK if c.ok else KO_MARK} {'OK' if c.ok else 'NOT OK'}: {c.criterion}{margin}"


def step_lines(s: CalcStep) -> dict[str, str]:
    """The printed lines of one step (empty string = line omitted)."""
    if is_info(s):
        return {"head": f"{s.id} — {s.title}", "formula": "", "result": str(s.value),
                "ref": f"Ref.: {s.reference}", "check": "", "note": s.note}  # fmt: skip
    if s.check is not None:
        result = f"{s.substituted}   →   {fmt_value(s.value, s.unit)}{_unit(s.unit)}"
    else:
        result = f"{s.substituted} = {fmt_value(s.value, s.unit)}{_unit(s.unit)}"
    return {
        "head": f"{s.id} — {s.title}",
        "formula": s.formula,
        "result": result,
        "ref": f"Ref.: {s.reference}",
        "check": check_text(s),
        "note": s.note,
    }


def group_steps(steps: Sequence[CalcStep]) -> dict[int, dict[str, list[CalcStep]]]:
    """chapter -> section -> steps (sections sorted numerically, trace order inside)."""
    out: dict[int, dict[str, list[CalcStep]]] = {}
    for s in steps:
        out.setdefault(chapter_of(s), {}).setdefault(s.section, []).append(s)
    return {
        ch: dict(sorted(secs.items(), key=lambda kv: section_key(kv[0])))
        for ch, secs in sorted(out.items())
    }


# --------------------------------------------------------------------------- #
# docx helpers
# --------------------------------------------------------------------------- #

_WATERMARK = (
    '<w:pict xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">'
    '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800" '
    'path="m@7,l@8,m@5,21600l@6,21600e"><v:formulas><v:f eqn="sum #0 0 10800"/>'
    '<v:f eqn="prod #0 2 1"/><v:f eqn="sum 21600 0 @1"/><v:f eqn="sum 0 0 @2"/>'
    '<v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/><v:f eqn="if @0 21600 @1"/>'
    '<v:f eqn="if @0 0 @2"/><v:f eqn="if @0 @4 21600"/><v:f eqn="mid @5 @6"/>'
    '<v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/><v:f eqn="mid @6 @7"/>'
    '<v:f eqn="sum @6 0 @5"/></v:formulas><v:path textpathok="t" o:connecttype="custom" '
    'o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800" o:connectangles="270,180,90,0"/>'
    '<v:textpath on="t" fitshape="t"/><o:lock v:ext="edit" text="t" shapetype="t"/>'
    '</v:shapetype><v:shape id="HydraWatermark" o:spid="_x0000_s1025" type="#_x0000_t136" '
    'style="position:absolute;margin-left:0;margin-top:0;width:470pt;height:120pt;'
    "rotation:315;z-index:-251657216;mso-position-horizontal:center;"
    "mso-position-horizontal-relative:margin;mso-position-vertical:center;"
    'mso-position-vertical-relative:margin" o:allowincell="f" fillcolor="silver" '
    'stroked="f"><v:fill opacity=".4"/><v:textpath style="font-family:&quot;Calibri&quot;;'
    'font-size:1pt" string="{text}"/></v:shape></w:pict>'
)


def _field(paragraph: Any, code: str) -> None:
    """Insert a Word field (PAGE, TOC ...); Word computes it when the file is opened."""
    run = paragraph.add_run()
    for kind, text in (("begin", None), (None, code), ("separate", None), ("end", None)):
        if kind is None:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        run._r.append(el)


def _header_footer(doc: DocxDocument, watermark: str, disclaimer: str, title: str) -> None:
    sec = doc.sections[0]
    hp = sec.header.paragraphs[0]
    hp.text = f"{title} — {disclaimer}"
    hp.runs[0].font.size = Pt(8)
    hp.runs[0].font.color.rgb = GREY
    hp.add_run()._r.append(parse_xml(_WATERMARK.replace("{text}", watermark)))
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.add_run(f"{watermark} — page ").font.size = Pt(8)
    _field(fp, "PAGE")


def _table(doc: DocxDocument, headers: Sequence[str], rows: Sequence[Sequence[Any]],
           widths: Sequence[float] | None = None) -> None:  # fmt: skip
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, headers, strict=True):
        c.text = str(h)
        c.paragraphs[0].runs[0].font.bold = True
    for row in rows:
        cells = t.add_row().cells
        for c, v in zip(cells, row, strict=True):
            c.text = v if isinstance(v, str) else fmt_value(v)
    for r in t.rows:
        for i, c in enumerate(r.cells):
            for p in c.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(8)
            if widths:
                c.width = Cm(widths[i])
    doc.add_paragraph()


def _write_step(doc: DocxDocument, s: CalcStep) -> None:
    ln = step_lines(s)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_together = True
    head = p.add_run(ln["head"])
    head.bold = True
    for key in ("formula", "result"):
        if ln[key]:
            p.add_run().add_break(WD_BREAK.LINE)
            r = p.add_run(ln[key])
            r.font.name = MONO
            r.font.size = Pt(9)
    p.add_run().add_break(WD_BREAK.LINE)
    r = p.add_run(ln["ref"])
    r.font.size = Pt(8)
    r.font.color.rgb = GREY
    if ln["check"]:
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(ln["check"])
        r.bold = True
        r.font.color.rgb = GREEN if s.ok else RED
    if ln["note"]:
        p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(f"Note: {ln['note']}")
        r.italic = True
        r.font.size = Pt(8)


def _image(doc: DocxDocument, path: str | None, caption: str) -> None:
    if path and Path(path).is_file():
        doc.add_picture(path, width=Cm(15))
        cap = doc.add_paragraph(caption)
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.runs[0].italic = True


# --------------------------------------------------------------------------- #
# Chapter-specific result tables (from StudyResult.results)
# --------------------------------------------------------------------------- #


def _ch2(doc: DocxDocument, st: StudyResult) -> None:
    g, p = st.results["M2"], st.inputs
    doc.add_paragraph(
        f"The structure is an elevated reinforced-concrete water tank for {p.project_name}: "
        f"a cylindrical tank of internal diameter D = {fmt_value(g['D_m'])} m and water depth "
        f"Hw = {fmt_value(g['Hw_m'])} m (useful volume {fmt_value(g['V_useful_m3'])} m3, "
        f"freeboard {fmt_value(g['freeboard_m'])} m), wall thickness "
        f"{fmt_value(g['e_wall_m'])} m, {g['roof_type']} roof and flat bottom slab. The tank "
        f"floor is {fmt_value(g['tower_height_m'])} m above ground, carried by a cylindrical "
        f"{p.support_type} (external diameter {fmt_value(g['shaft_d_ext_m'])} m, thickness "
        f"{fmt_value(g['shaft_thickness_m'])} m) founded on a circular raft "
        f"Dr = {fmt_value(g['raft_d_m'])} m, thickness {fmt_value(g['raft_thickness_m'])} m, "
        f"underside {fmt_value(g['raft_depth_m'])} m below ground. Levels z are measured "
        f"from the ground (z = 0)."
    )
    _table(
        doc,
        ("Element", "Group", "Dimensions [m]", "V [m3]", "z bottom [m]", "z top [m]"),
        [
            (
                e["name"],
                e["group"],
                ", ".join(f"{k} = {fmt_value(v)}" for k, v in e["dims"].items()),
                e["volume_m3"],
                e["z_bottom_m"],
                e["z_top_m"],
            )  # fmt: skip
            for e in g["elements"]
        ],
    )


def _ch3(doc: DocxDocument, st: StudyResult) -> None:
    r = st.results["M1"]
    doc.add_heading("Hydraulic result tables", level=2)
    _table(
        doc,
        ("Hour", "Consumption %", "Supply %", "Surplus %", "Deficit %", "Cumulative %"),
        [
            (
                h["hour"],
                h["consumption_pct"],
                h["supply_pct"],
                h["surplus_pct"],
                h["deficit_pct"],
                h["cumulative_pct"],
            )
            for h in r["hourly_table"]
        ],  # fmt: skip
    )
    _table(
        doc,
        ("Pipe", "Material", "Q [m3/s]", "DN [mm]", "V [m/s]", "ΔH [m]"),
        [
            (x["role"], x["material"], x["Q_m3_s"], x["DN_mm"], x["V_m_s"], x["dH_m"])
            for x in r["pipes"]
        ],  # fmt: skip
    )
    e = st.results["M1b"]
    _table(
        doc,
        ("EPANET demo village", "Value"),
        [
            ("Junctions", str(e["n_junctions"])),
            (
                "Worst pressure [m]",
                f"{fmt_value(e['worst_pressure_m'])} ({e['worst_pressure_node']})",
            ),
            ("Max pressure [m]", f"{fmt_value(e['max_pressure_m'])} ({e['max_pressure_node']})"),
            (
                "Worst velocity [m/s]",
                f"{fmt_value(e['worst_velocity_m_s'])} ({e['worst_velocity_link']})",
            ),
            (
                "Tank level min / max [m]",
                f"{fmt_value(e['tank_level_min_m'])} / {fmt_value(e['tank_level_max_m'])}",
            ),
        ],  # fmt: skip
    )
    files = e.get("files", {})
    _image(doc, files.get("tank_level"), "Tank level over the simulation (EPANET)")
    _image(doc, files.get("pressure_range"), "Pressure range per node (EPANET)")


def _ch4(doc: DocxDocument, st: StudyResult) -> None:
    doc.add_heading("Project data", level=2)
    _table(doc, ("Input", "Value"),
           [(k, v if isinstance(v, str) else fmt_value(v))
            for k, v in st.inputs.model_dump().items()])  # fmt: skip
    doc.add_heading("Standards, materials, loads and soil", level=2)
    _table(doc, ("Assumption", "Value"),
           [(k, v if isinstance(v, str) else fmt_value(v))
            for k, v in st.results["hypotheses"].items()])  # fmt: skip


def _ch6(doc: DocxDocument, st: StudyResult) -> None:
    m3 = st.results["M3"]
    doc.add_heading("Load take-down and combination tables", level=2)
    _table(
        doc,
        ("Element", "V [m3]", "γ [kN/m3]", "Weight [kN]", "Weight [t]", "z [m]"),
        [
            (
                r["name"],
                r["volume_m3"],
                r["unit_weight_kn_m3"],
                r["weight_kn"],
                r["weight_t"],
                r["z_m"],
            )
            for r in m3["takedown"]["rows"]
        ],  # fmt: skip
    )
    _table(
        doc,
        (
            "Combination",
            "Case",
            "N base [kN]",
            "V base [kN]",
            "M base [kNm]",
            "N raft [kN]",
            "M raft [kNm]",
        ),  # fmt: skip
        [
            (
                c["name"],
                c["case"],
                c["N_shaft_base_kn"],
                c["V_shaft_base_kn"],
                c["M_shaft_base_knm"],
                c["N_raft_kn"],
                c["M_raft_knm"],
            )
            for c in m3["combinations"]
        ],  # fmt: skip
    )


def _ch9(doc: DocxDocument, st: StudyResult) -> None:
    res = st.results
    doc.add_heading("Reinforcement summary", level=2)
    elems = [*res["M5"]["elements"], *res["M6"]["steel"]]
    _table(
        doc,
        (
            "Element",
            "As req [cm²]",
            "As min [cm²]",
            "Bars",
            "As prov [cm²]",
            "Steel [kg]",
            "Checks",
        ),  # fmt: skip
        [
            (
                e["element"],
                e["As_req_m2"] * 1e4,
                e["As_min_m2"] * 1e4,
                e["bars"]["label"],
                e["bars"]["As_prov_m2"] * 1e4,
                e["steel_kg"],
                OK_MARK if e["checks_ok"] else KO_MARK,
            )
            for e in elems
        ],  # fmt: skip
    )
    _image(doc, res["M4"].get("files", {}).get("nvm_diagrams"), "Shaft internal forces N, V, M")
    loop = res["LOOP"]
    _table(
        doc,
        ("Iteration", "Failing checks", "Changes"),
        [
            (
                str(i["iteration"]),
                ", ".join(i["failing"]) or "none",
                ", ".join(f"{k} → {fmt_value(v)}" for k, v in i["changes"].items()) or "none",
            )
            for i in loop["iterations"]
        ],  # fmt: skip
    )


def _ch10(doc: DocxDocument, st: StudyResult) -> None:
    doc.add_heading("Soil table", level=2)
    _table(
        doc,
        (
            "Combination",
            "Case",
            "N [kN]",
            "M [kNm]",
            "e [m]",
            "σ ref [kPa]",
            "q [kPa]",
            "FS overt.",
            "FS slid.",
            "OK",
        ),  # fmt: skip
        [
            (
                r["combination"],
                r["case"],
                r["N_kn"],
                r["M_knm"],
                r["e_m"],
                r["sigma_ref_kpa"],
                r["q_allowed_kpa"],
                "-" if r["fs_overturning"] is None else r["fs_overturning"],
                "-" if r["fs_sliding"] is None else r["fs_sliding"],
                OK_MARK
                if all(
                    r[k] for k in ("ok_pressure", "ok_eccentricity", "ok_overturning", "ok_sliding")
                )
                else KO_MARK,
            )
            for r in st.results["M6"]["rows"]
        ],  # fmt: skip
    )


CHAPTER_TABLES: Mapping[int, Callable[[DocxDocument, StudyResult], None]] = {
    2: _ch2, 3: _ch3, 4: _ch4, 6: _ch6, 9: _ch9, 10: _ch10,
}  # fmt: skip


def _summary(doc: DocxDocument, st: StudyResult, cfg: Mapping[str, Any]) -> None:
    checks = st.trace.checks()
    summ = st.checks
    doc.add_heading(f"{SUMMARY_CHAPTER}.1 Summary of the checks", level=2)
    doc.add_paragraph(f"{summ.total} checks: {summ.passed} {OK_MARK} OK, "
                      f"{summ.failed} {KO_MARK} NOT OK.")  # fmt: skip
    _table(
        doc,
        ("Id", "Criterion", "lhs", "rhs", "Unit", "Margin %", ""),
        [
            (
                s.id,
                s.check.criterion,
                s.check.lhs if s.check.lhs is not None else "-",
                s.check.rhs if s.check.rhs is not None else "-",
                s.check.unit,
                "-" if s.check.margin_pct is None else f"{s.check.margin_pct:.1f}",
                OK_MARK if s.check.ok else KO_MARK,
            )
            for s in checks
            if s.check is not None
        ],  # fmt: skip
        widths=(4.5, 5.0, 1.6, 1.6, 1.4, 1.5, 0.8),
    )

    q = quantities(st.results)
    doc.add_heading(f"{SUMMARY_CHAPTER}.2 Quantities", level=2)
    _table(doc, ("Element", "Group", "Concrete [m3]"),
           [(r.element, r.group, r.volume_m3) for r in q.concrete]
           + [("TOTAL", "", q.concrete_m3)])  # fmt: skip
    _table(doc, ("Element", "Bars", "Steel [kg]"),
           [(r.element, r.bars, r.steel_kg) for r in q.steel]
           + [("TOTAL", "", q.steel_kg)])  # fmt: skip
    doc.add_paragraph(f"Steel ratio: {fmt_value(q.ratio_kg_m3)} kg/m3 of concrete.")

    doc.add_heading(f"{SUMMARY_CHAPTER}.3 Drawings and files", level=2)
    for kind, path in st.results.get("files", {}).items():
        doc.add_paragraph(f"{kind}: {Path(path).name}", style="List Bullet")

    doc.add_heading(f"{SUMMARY_CHAPTER}.4 Conclusion", level=2)
    loop = st.results["LOOP"]
    failed = ", ".join(summ.failed_ids)
    verdict = (
        "All checks are satisfied."
        if summ.all_ok
        else f"{summ.failed} check(s) are NOT satisfied: {failed}."
    )
    doc.add_paragraph(
        f"The design loop {'converged' if loop['converged'] else 'did NOT converge'} after "
        f"{len(loop['iterations'])} iteration(s). {verdict} Total quantities: "
        f"{fmt_value(q.concrete_m3)} m3 of concrete and {fmt_value(q.steel_kg)} kg of steel. "
        f"{cfg['disclaimer']}"
    )

    doc.add_heading(f"{SUMMARY_CHAPTER}.5 References", level=2)
    for ref in sorted({s.reference for s in st.trace.steps}):
        doc.add_paragraph(ref, style="List Bullet")


# --------------------------------------------------------------------------- #
# Document
# --------------------------------------------------------------------------- #


def _cover(doc: DocxDocument, st: StudyResult, cfg: Mapping[str, Any]) -> None:
    c = cfg["cover"]
    for _ in range(4):
        doc.add_paragraph()
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run(c["title"])
    r.bold, r.font.size = True, Pt(28)
    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    s.add_run(c["subtitle"]).font.size = Pt(14)
    g = st.results["M2"]
    s2 = doc.add_paragraph()
    s2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    s2.add_run(f"V = {fmt_value(g['V_useful_m3'])} m3 — H = {fmt_value(g['tower_height_m'])} m")
    doc.add_paragraph()
    _table(
        doc,
        ("Item", ""),
        [
            ("Project", st.inputs.project_name),
            ("Owner", c["owner"]),
            ("Location", c["location"]),
            ("Date", str(st.results.get("meta", {}).get("date", ""))),
            ("Revision", c["revision"]),
            ("Author", c["author"]),
            ("Checker", c["checker"]),
            ("Code system", str(st.results["hypotheses"]["code_system"])),
        ],
    )
    w = doc.add_paragraph()
    w.alignment = WD_ALIGN_PARAGRAPH.CENTER
    wr = w.add_run(f"{cfg['watermark']} — {cfg['disclaimer']}")
    wr.bold, wr.font.color.rgb = True, RED
    doc.add_page_break()
    doc.add_heading("Contents", level=1)
    _field(doc.add_paragraph(), 'TOC \\o "1-2" \\h \\z \\u')
    doc.add_paragraph("(Right-click → Update field to refresh the table of contents.)")


def build(study: StudyResult, cfg: Mapping[str, Any] | None = None) -> DocxDocument:
    cfg = cfg or load_config("outputs")
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    _header_footer(doc, cfg["watermark"], cfg["disclaimer"], study.inputs.project_name)

    _cover(doc, study, cfg)  # chapter 1
    grouped = group_steps(study.trace.steps)
    names: Mapping[Any, str] = cfg["chapters"]
    secs: Mapping[str, str] = cfg["sections"]
    for ch in range(2, SUMMARY_CHAPTER + 1):
        doc.add_page_break()
        doc.add_heading(f"{ch} {names[ch]}", level=1)
        if ch in CHAPTER_TABLES and ch in (2, 4):  # descriptive data before the steps
            CHAPTER_TABLES[ch](doc, study)
        if ch == SUMMARY_CHAPTER:  # 11.1-11.5, then the traced steps (11.6 cost, 11.7 steel ratios)
            _summary(doc, study, cfg)
        for section, steps in grouped.get(ch, {}).items():
            if ch != SUMMARY_CHAPTER or section:
                doc.add_heading(f"{section} {secs.get(section, '')}".strip(), level=2)
            for s in steps:
                _write_step(doc, s)
        if ch in CHAPTER_TABLES and ch not in (2, 4):  # result tables after the steps
            CHAPTER_TABLES[ch](doc, study)
    return doc


def write_docx(study: StudyResult, path: Path) -> Path:
    build(study).save(str(path))
    return path
