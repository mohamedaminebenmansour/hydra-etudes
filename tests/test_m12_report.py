"""Justification file of a new reservoir (spec_M12 §0 steps 10-11, spec_M12_llm §3-4, V7 step N8):
note_reservoir.docx, annexes_reservoir.xlsx, plan_variante.dxf, fiche_revue.docx.

Small optimiser runs (one process, no disk cache, few variants) for each type: shaft (reduced
`validation` set through `run_outputs`, as the CLI), columns (one layout), ground and semi-buried
(high site). Paragraphs by the rules, or by a mocked model (NUMBER GUARD).
No network, no real AI."""

import dataclasses
import re
from pathlib import Path

import docx
import ezdxf
import openpyxl
import pytest
import yaml

from hydra_etudes import __main__ as cli
from hydra_etudes.ai_layer import RULES, Reply
from hydra_etudes.config import RESERVOIR_CONFIG_NAMES, load_config
from hydra_etudes.m12_reservoir import optimise as op
from hydra_etudes.m12_reservoir import optimise_outputs as oo
from hydra_etudes.m12_reservoir import preliminary, report_drawing, report_note, report_workbook
from hydra_etudes.m12_reservoir.optimise_outputs import results_json
from hydra_etudes.m12_reservoir.report_bundle import make_bundle

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

CFG = load_config("reservoir_outputs")
LABEL_AI = load_config("ai")["assistant"]["label_ai"]
LABEL_RULES = load_config("ai")["assistant"]["label_rules"]
NOTICE = "PROTOTYPE – NE PAS UTILISER POUR LA CONSTRUCTION"
REL = 1e-6


def docx_text(path: Path) -> str:
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


def small_config(t: str, levels: dict) -> dict:
    """optimiser.yaml with one level per axis for type t, also the `default` design: one variant."""
    oc = op.optimiser_config()
    oc.update(workers=1, cache={"disk": False}, finalists=1, only_types=[t])
    oc["default"] = {**oc["default"], **levels}
    oc["common_axes"] = {k: [levels[k]] for k in oc["common_axes"]}
    oc["types"][t]["axes"] = {k: [levels[k]] for k in oc["types"][t]["axes"]}
    return oc


def bundle_for(prelim, oc, **kw):
    """Optimiser run (no sensitivity, no demo pricing) and its report bundle."""
    res, steps, chosen = op.run(prelim, oc, use_cache=False, sensitivity=False, demo=False)
    return make_bundle(prelim, res, results_json(prelim, res), steps, chosen, **kw)


# --------------------------------------------------------------------------- #
# Shaft, through run_outputs (the CLI path)
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def shaft(tmp_path_factory):
    oc = op.optimiser_config("validation")
    oc["finalists"] = 1
    out = tmp_path_factory.mktemp("n8")
    return oo.run_outputs(preliminary.DEMO_FILE, out, ocfg=oc, date="2026-12-07")


def test_config_registered():
    assert "reservoir_outputs" in RESERVOIR_CONFIG_NAMES
    assert CFG["notice"] == NOTICE
    assert set(CFG["files"]) == {"note", "workbook", "drawing", "review"}


def test_files_written(shaft):
    names = {p.name for p in shaft.files.values()}
    assert {
        "note_reservoir.docx",
        "annexes_reservoir.xlsx",
        "plan_variante.dxf",
        "fiche_revue.docx",
        "results.json",
        "trace.json",
        "ranking.csv",
    } <= names
    for p in shaft.files.values():
        assert p.is_file() and p.stat().st_size > 0


def test_note_chapters_and_every_step(shaft):
    b = shaft.report
    text = docx_text(shaft.files["note"])
    assert NOTICE in text
    for title in CFG["note"]["chapters"].values():
        assert title in text
    assert "Comparaison des 3 finalistes" in text and "Valeurs à confirmer" in text
    # every step of the chosen variant (design, durability, cost) and of the whole trace
    assert len(b.chosen_ids) > 1000
    missing = [i for i in {s.id for s in b.steps} if f"{i} — " not in text]
    assert missing == []
    # the chosen variant is the first of the ranking
    assert b.chosen_row["variante"] in text
    assert b.chosen_row["cle"] == shaft.result.ranking[0]


def test_rules_text_without_ai_label(shaft):
    b = shaft.report
    assert not b.ai_used
    note, review = docx_text(shaft.files["note"]), docx_text(shaft.files["review"])
    for text in (note, review):
        assert LABEL_AI not in text
        assert LABEL_RULES in text
    assert b.paragraphs["presentation"].text in note


def test_review_sheet_one_page(shaft):
    b = shaft.report
    d = docx.Document(str(shaft.files["review"]))
    text = docx_text(shaft.files["review"])
    # one page heuristic (A4, margins 1.5 cm, 8 pt): <= 30 paragraphs, one table of <= 11 rows,
    # <= 3200 characters
    assert len(d.paragraphs) <= 30
    assert len(d.tables) == 1 and len(d.tables[0].rows) <= 11
    assert len(text) <= 3200
    assert NOTICE in text
    rv = b.review
    assert len(rv["marges"]) == 10
    for m in rv["marges"]:
        assert m["id"] in text
    margins = [m["marge_pct"] for m in rv["marges"]]
    assert margins == sorted(margins)
    assert {x["id"] for x in rv["risques_regles"]} == {
        "M12.DUR.EXPO",
        "M12.DUR.ACCESS.hatch",
        "M12.DUR.ACCESS.ladder",
    }
    for q in rv["questions"]:
        assert q in text
    assert "Valeurs DEMO à confirmer" in text


# --------------------------------------------------------------------------- #
# Excel: formulas consistent with the engine values
# --------------------------------------------------------------------------- #

REF = re.compile(r"\$?([A-Z]+)\$?(\d+)")


def xl_eval(ws, value):
    """Value of a cell content: number, or the few formulas the writer uses (+ - * / SUM)."""
    if not (isinstance(value, str) and value.startswith("=")):
        return value
    expr = value[1:]

    def total(m):
        c0, r0, c1, r1 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        assert c0 == c1
        return repr(sum(xl_eval(ws, ws[f"{c0}{r}"].value) or 0.0 for r in range(r0, r1 + 1)))

    expr = re.sub(r"SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)", total, expr)
    expr = REF.sub(lambda m: repr(xl_eval(ws, ws[f"{m.group(1)}{m.group(2)}"].value)), expr)
    return eval(expr, {"__builtins__": {}})  # noqa: S307 (test only, writer formulas)


def test_excel_sheets_and_formulas(shaft):
    b = shaft.report
    wb = openpyxl.load_workbook(str(shaft.files["workbook"]))
    assert wb.sheetnames == list(CFG["workbook"]["sheets"].values())
    for ws in wb:
        assert NOTICE in [c.value for row in ws.iter_rows(max_row=2) for c in row]
    # Variantes: every variant, with status and first failing check
    ws = wb["Variantes"]
    assert ws.max_row - 1 == len(b.results["variantes"])
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    rejected = [r for r in rows if r[3] == "non"]
    assert rejected and all(r[5] for r in rejected)  # first failing check given
    # Estimation: q x p per row, works, site installation, first cost = engine values
    ws = wb["Estimation"]
    cost = b.cost
    n = len(cost.items)
    for r in range(2, n + 2):
        assert ws[f"G{r}"].value == f"=C{r}*E{r}"
        assert xl_eval(ws, ws[f"G{r}"].value) == pytest.approx(ws[f"H{r}"].value, rel=REL)
        assert ws[f"F{r}"].value == "DEMO (costs.yaml)"
    labels = {ws[f"B{r}"].value: r for r in range(n + 2, ws.max_row + 1)}
    for label, engine in (
        (CFG["workbook"]["works"], cost.works),
        (CFG["workbook"]["site"], cost.site_installation),
        (CFG["workbook"]["first"], cost.first_cost),
    ):
        r = labels[label]
        assert xl_eval(ws, ws[f"G{r}"].value) == pytest.approx(engine, rel=REL)
        assert ws[f"H{r}"].value == pytest.approx(engine, rel=REL)
    # Cycle de vie: sums = engine
    ws = wb["Cycle de vie"]
    labels = {ws[f"A{r}"].value: r for r in range(2, ws.max_row + 1)}
    for label, engine in (
        (CFG["workbook"]["maintenance"], cost.maintenance),
        (CFG["workbook"]["lifecycle_total"], cost.lifecycle_cost),
        (CFG["workbook"]["per_m3"], cost.lifecycle_cost_per_m3),
    ):
        assert xl_eval(ws, ws[f"B{labels[label]}"].value) == pytest.approx(engine, rel=REL)
    # BOQ = quantities of the chosen variant
    ws = wb["BOQ"]
    assert [ws[f"C{r}"].value for r in range(2, n + 2)] == pytest.approx(
        [i.quantity for i in cost.items], rel=1e-12
    )
    # Sensibilité: variation formula = engine change
    ws = wb["Sensibilité"]
    sens = b.results["sensibilite"]
    assert ws.max_row - 1 == len(sens) == 5
    for r, s in enumerate(sens, start=2):
        assert xl_eval(ws, ws[f"H{r}"].value) == pytest.approx(s["change_pct"], rel=1e-9, abs=1e-9)
    # Classement: gap to the first
    ws = wb["Classement"]
    assert ws.max_row - 1 == len(b.results["classement"])
    assert xl_eval(ws, ws["J2"].value) == pytest.approx(0.0, abs=1e-12)
    # Valeurs à confirmer: every DEMO answer
    ws = wb["Valeurs à confirmer"]
    demo = [a for a in b.prelim.project.answers.values() if a.origin == "demo"]
    assert ws.max_row - 1 == len(demo) == len(b.review["valeurs_demo"])


def test_dxf_shaft_audit(shaft):
    doc = ezdxf.readfile(str(shaft.files["drawing"]))
    assert len(doc.audit().errors) == 0
    assert doc.header["$INSUNITS"] == 6
    texts = " ".join(e.dxf.text for e in doc.modelspace().query("TEXT"))
    assert "NE PAS UTILISER POUR LA CONSTRUCTION" in texts
    assert "CHATEAU D'EAU" in texts  # the M7 drawing, reused
    assert {lay.dxf.name for lay in doc.layers} >= set(("CONCRETE", "REBAR", "WATER", "AXIS"))


# --------------------------------------------------------------------------- #
# Assistant text (mocked model): label and NUMBER GUARD
# --------------------------------------------------------------------------- #


def test_ai_paragraphs_labelled_and_guarded(shaft, tmp_path):
    r = shaft.report
    calls = []

    def fake_ask(provider, system, user, properties, required):
        calls.append(user)
        if "Présentation" in user:  # every number is in the results JSON (100 m3)
            return Reply(
                {"texte": "Le réservoir étudié a un volume de 100 m3."}, "ollama", "llama3"
            )
        return Reply({"texte": "Le coût est de 12 345 TND."}, "ollama", "llama3")  # invented

    b = make_bundle(
        r.prelim, r.res, r.results, r.steps, r.chosen, provider="ollama", ask=fake_ask, date=r.date
    )
    assert calls  # the model was asked, with the compact JSON only
    p = b.paragraphs
    assert p["presentation"].source == "ia" and p["presentation"].answered_by == "ollama · llama3"
    for kind in ("justification", "comparaison", "vigilance"):
        assert p[kind].source == "regles" and p[kind].rejected_numbers
    assert b.review["paragraphe"]["source"] == "regles"  # guard on the review sheet too
    assert b.ai_used
    path = report_note.write_note(b, tmp_path / "note.docx")
    text = docx_text(path)
    assert f"{LABEL_AI} — ollama · llama3" in text
    assert text.count(LABEL_AI) == 1
    assert "Le réservoir étudié a un volume de 100 m3." in text
    assert "Le coût est de 12 345 TND." not in text
    assert p["justification"].text in text  # the rules template replaced the refused text
    rv = docx_text(report_note.write_review(b, tmp_path / "revue.docx"))
    assert LABEL_AI not in rv  # its paragraph was refused by the guard


# --------------------------------------------------------------------------- #
# Columns, ground and semi-buried
# --------------------------------------------------------------------------- #

COLUMNS = {
    "hw_over_d": 0.7,
    "fc28_mpa": 25.0,
    "fe_mpa": 400.0,
    "e_wall_m": 0.20,
    "bottom_slab_thickness_m": 0.25,
    "bracing_extra": 0,
    "column_foundation": "ring_raft",
    "column_d_m": 0.40,
}


def _check_files(b, tmp_path, kind):
    paths = {
        "dxf": report_drawing.write_dxf(b, tmp_path / f"{kind}.dxf"),
        "xlsx": report_workbook.write_xlsx(b, tmp_path / f"{kind}.xlsx"),
        "note": report_note.write_note(b, tmp_path / f"{kind}.docx"),
        "review": report_note.write_review(b, tmp_path / f"{kind}_revue.docx"),
    }
    doc = ezdxf.readfile(str(paths["dxf"]))
    assert len(doc.audit().errors) == 0
    text = docx_text(paths["note"])
    assert not [i for i in b.chosen_ids if f"{i} — " not in text]
    return doc, paths


@pytest.fixture(scope="module")
def columns_prelim():
    prelim = preliminary.run()[0]
    opt = prelim.types.option("columns")
    opt.columns_variants = [v for v in opt.columns_variants if v.n_columns == 6 and v.batter == 0]
    return prelim


@pytest.fixture(scope="module")
def columns_bundle(columns_prelim):
    return bundle_for(columns_prelim, small_config("columns", COLUMNS))


def test_columns_files(columns_bundle, tmp_path):
    b = columns_bundle
    assert b.results["nombre"]["variantes"] == 1 and b.chosen
    g = b.design.geometry
    assert g.support_type == "columns" and g.column_foundation == "ring_raft"
    doc, paths = _check_files(b, tmp_path, "columns")
    msp = doc.modelspace()
    texts = " ".join(e.dxf.text for e in msp.query("TEXT"))
    assert "Poteaux" in texts and "Radier annulaire" in texts and "Ceinture 1" in texts
    # plan: one circle per column, the tank, the two edges of the ring raft
    assert len(msp.query("CIRCLE")) == g.n_columns + 1 + 2
    assert "M4.COL" in docx_text(paths["note"])


def test_columns_footings_drawing(columns_bundle):
    """Footings + tie beams (the demo layout): the drawing reads the M2 geometry only."""
    from types import SimpleNamespace

    from hydra_etudes import m2_geometry as m2

    b = columns_bundle
    g, _ = m2.run(
        m2.GeometryInput(
            V_m3=100,
            tower_height_m=20,
            support_type="columns",
            column_foundation="footings",
            columns_batter=0.1,
        )
    )
    b2 = dataclasses.replace(b, chosen={"design": SimpleNamespace(geometry=g)})
    doc = report_drawing.build(b2)
    assert len(doc.audit().errors) == 0
    texts = " ".join(e.dxf.text for e in doc.modelspace().query("TEXT"))
    assert "Semelles" in texts and "fruit 0.1" in texts
    # plan: one square footing per column
    squares = [p for p in doc.modelspace().query("LWPOLYLINE") if len(p) == 4]
    assert len(squares) >= g.n_columns


@pytest.fixture(scope="module")
def ground_prelim(tmp_path_factory):
    raw = yaml.safe_load(preliminary.DEMO_FILE.read_text(encoding="utf-8"))
    raw["site"]["cote_tn_m"] = {"value": 125.0, "origin": "demo", "source": "test"}
    raw["besoin"]["nombre_cuves"] = {"value": "2", "origin": "demo", "source": "test"}
    path = tmp_path_factory.mktemp("ground") / "reservoir_haut.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    prelim = preliminary.run(path)[0]
    assert {"ground", "semi_buried"} <= set(prelim.types.retained)
    return prelim


# 2 cells, Hw/D 0.5: compliant (Hw/D 0.6 fails the clear cover of the water face, N3)
GROUND = {
    "hw_over_d": 0.5,
    "fc28_mpa": 25.0,
    "fe_mpa": 400.0,
    "e_wall_m": 0.20,
    "base_fixity": "fixed",
    "raft_thickness_m": 0.30,
}


@pytest.mark.parametrize("kind", ["ground", "semi_buried"])
def test_ground_files(ground_prelim, tmp_path, kind):
    b = bundle_for(ground_prelim, small_config(kind, GROUND))
    assert b.results["nombre"]["variantes"] == 1 and b.chosen
    g = b.design.geometry
    assert g.support_type == kind and g.n_cells == 2
    doc, paths = _check_files(b, tmp_path, kind)
    texts = " ".join(e.dxf.text for e in doc.modelspace().query("TEXT"))
    assert "TN" in texts and "Nappe" in texts and "séparation" in texts
    assert f"{-g.groundwater_depth_m:+.2f}" in texts
    wb = openpyxl.load_workbook(str(paths["xlsx"]))
    assert wb["BOQ"].max_row - 1 == len(b.cost.items)


def test_no_compliant_variant(ground_prelim, tmp_path):
    """No variant passes: note, annexes and review sheet still written, no drawing, said."""
    b = bundle_for(ground_prelim, small_config("ground", {**GROUND, "hw_over_d": 0.6}))
    assert b.results["nombre"]["conformes"] == 0 and not b.chosen
    with pytest.raises(ValueError):
        report_drawing.build(b)
    note = docx_text(report_note.write_note(b, tmp_path / "n.docx"))
    assert CFG["note"]["no_variant"] in note
    assert "Aucune variante ne satisfait toutes les vérifications" in note  # rules template
    report_workbook.write_xlsx(b, tmp_path / "a.xlsx")
    rv = docx_text(report_note.write_review(b, tmp_path / "r.docx"))
    assert CFG["workbook"]["no_variant"] in rv


# --------------------------------------------------------------------------- #
# CLI: rules by default, the configured provider with --ia
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("args", "provider"), [([], RULES), (["--ia"], None)])
def test_cli_provider_flag(monkeypatch, tmp_path, args, provider):
    seen = {}

    def fake(path, *a, **kw):
        seen.update(kw)
        raise ValueError("arrêt du test")

    monkeypatch.setattr(oo, "run_outputs", fake)
    src = tmp_path / "p.yaml"
    src.write_text("{}", encoding="utf-8")
    assert cli.main(["nouveau-reservoir", str(src), *args]) == 1
    assert seen["provider"] == provider
