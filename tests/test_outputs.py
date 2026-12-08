"""Outputs (spec_outputs): pipeline files, note de calcul, Excel formulas, DXF layers."""

import json
import math

import docx
import ezdxf
import openpyxl
import pytest

from hydra_etudes import m9_report as m9
from hydra_etudes.config import load_config
from hydra_etudes.m7_drawing import LAYERS
from hydra_etudes.m8_quantities import (
    ConcreteRow,
    Quantities,
    SteelRow,
    cost,
    quantities,
    steel_ratios,
)
from hydra_etudes.models import ProjectInput
from hydra_etudes.pipeline import run_study, slugify
from hydra_etudes.trace import check, step

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

REL = 0.01
DEMO = ProjectInput(
    project_name="Démo Château 100 m3",
    population=2500,
    dotation_l_per_day=120.0,
    tank_volume_m3=100.0,
    tower_height_m=20.0,
    ground_level_m=100.0,
    critical_user_level_m=105.0,
    support_type="shaft",
    soil_q_adm_kpa=200.0,
    wind_q_kpa=0.7,
    seismic_ag_g=0.15,
    soil_class="B",
)


@pytest.fixture(scope="module")
def study(tmp_path_factory, former_config_dir):
    root = tmp_path_factory.mktemp("outputs")
    with pytest.MonkeyPatch.context() as mp:  # pinned: hand values use the former demo rules
        mp.setenv("HYDRA_CONFIG_DIR", str(former_config_dir))
        st = run_study(DEMO, root, date="2026-11-30")
    return st, root / slugify(DEMO.project_name)


def _all_text(d: docx.document.Document) -> str:
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #


def test_slug():
    assert slugify("Démo Château 100 m3") == "demo-chateau-100-m3"
    assert slugify("***") == "study"


def test_pipeline_writes_all_files(study):
    st, out = study
    files = load_config("outputs")["files"]
    for kind in ("trace", "results", "drawing", "quantities", "epanet", "structure", "note"):
        assert (out / files[kind]).is_file(), kind
    assert (out / "epanet" / "demo_village.inp").is_file()
    assert (out / "figures" / "shaft_NVM.png").is_file()
    trace = json.loads((out / "trace.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in trace["steps"]] == [s.id for s in st.trace.steps]


def test_trace_has_every_module_and_materials(study):
    st, _ = study
    assert set(st.trace.modules()) == {"M1", "M1b", "M2", "M3", "M4", "M5", "M6", "LOOP", "M8"}
    assert st.trace.get("M5.MAT.fbu").section == "4"
    # hand: fbu = 0.85 * 25 / (1.0 * 1.5) = 14.17 MPa
    assert st.trace.get("M5.MAT.fbu").value == pytest.approx(14.17, rel=REL)
    assert st.results["LOOP"]["converged"]


# --------------------------------------------------------------------------- #
# Note de calcul
# --------------------------------------------------------------------------- #


def test_step_lines_format():
    s = step("M3.HOOP.X", "Hoop tension", "T = gamma_w * h * R",
             {"gamma_w": 10, "h": 3.55, "R": 3.0}, lambda gamma_w, h, R: gamma_w * h * R,
             "kN/m", "Fascicule 74")  # fmt: skip
    ln = m9.step_lines(s)
    assert ln["head"] == "M3.HOOP.X — Hoop tension"
    assert ln["formula"] == "T = gamma_w * h * R"
    assert ln["result"] == "T = 10 × 3.55 × 3.00 = 107 kN/m"  # 10 * 3.55 * 3 = 106.5
    assert ln["ref"] == "Ref.: Fascicule 74"
    assert ln["check"] == ""
    ok = check("M5.X.ok", "Steel", "As_prov >= As_req", 7.7, 6.46, "cm2", "BAEL",
               sense=">=", lhs_symbol="As_prov", rhs_symbol="As_req")  # fmt: skip
    # margin = (7.70 - 6.46) / 6.46 = 19.2 %
    assert m9.step_lines(ok)["check"] == "✔ OK: As_prov >= As_req (margin 19.2 %)"
    ko = check("M5.X.ko", "Stress", "s <= s_adm", 250.0, 200.0, "MPa", "BAEL")
    assert m9.step_lines(ko)["check"].startswith("✘ NOT OK")


def test_group_steps_order():
    mk = [step(f"M.{i}", "t", "x = a", {"a": 1}, lambda a: a, "-", "r", section=sec)
          for i, sec in enumerate(("9.10", "9.2", "3.1", "", "9.2"))]  # fmt: skip
    g = m9.group_steps(mk)
    assert list(g) == [3, 9, 11]
    assert list(g[9]) == ["9.2", "9.10"]
    assert [s.id for s in g[9]["9.2"]] == ["M.1", "M.4"]


def test_docx_contains_every_step_id(study):
    st, out = study
    d = docx.Document(str(out / "note_de_calcul.docx"))
    text = _all_text(d)
    missing = [s.id for s in st.trace.steps if s.id not in text]
    assert missing == []
    assert "✔" in text
    assert ("✘" in text) == (st.checks.failed > 0)


def test_docx_chapters_in_spec_order(study):
    _, out = study
    d = docx.Document(str(out / "note_de_calcul.docx"))
    h1 = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    chapters = load_config("outputs")["chapters"]
    assert h1 == ["Contents"] + [f"{n} {chapters[n]}" for n in range(2, 12)]
    h2 = [p.text for p in d.paragraphs if p.style.name == "Heading 2"]
    for sub in ("11.1 Summary of the checks", "11.2 Quantities", "11.4 Conclusion"):
        assert sub in h2


def test_docx_watermark_and_cover(study):
    st, out = study
    d = docx.Document(str(out / "note_de_calcul.docx"))
    header_xml = d.sections[0].header._element.xml
    assert 'string="PROTOTYPE"' in header_xml
    text = _all_text(d)
    assert st.inputs.project_name in text
    assert "2026-11-30" in text


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #


def _is_formula(v) -> bool:
    return isinstance(v, str) and v.startswith("=")


def test_quantities_hand(study):
    """Concrete volumes of the demo (raft resized to 14.20 m by the loop):
    roof pi 6.6^2/4 0.15 = 5.132; top ring pi (3.3^2 - 3^2) 0.3 = 1.781;
    wall pi (3.2^2 - 3^2) 3.85 = 14.998; bottom ring pi (3.4^2 - 3^2) 0.5 = 4.021;
    slab pi 3^2 0.25 = 7.069; shaft pi (1.8^2 - 1.55^2) 20.95 = 55.121;
    raft pi 14.2^2/4 0.8 = 126.693.  Total = 214.815 m3."""
    st, _ = study
    q = quantities(st.results)
    hand = (math.pi * 6.6**2 / 4 * 0.15 + math.pi * (3.3**2 - 9) * 0.3
            + math.pi * (3.2**2 - 9) * 3.85 + math.pi * (3.4**2 - 9) * 0.5
            + math.pi * 9 * 0.25 + math.pi * (1.8**2 - 1.55**2) * 20.95
            + math.pi * 14.2**2 / 4 * 0.8)  # fmt: skip
    assert hand == pytest.approx(214.815, rel=1e-4)
    assert q.concrete_m3 == pytest.approx(hand, rel=REL)
    assert q.steel_kg == pytest.approx(
        st.results["M5"]["steel_total_kg"] + st.results["M6"]["steel_kg"], rel=1e-9
    )
    assert q.ratio_kg_m3 == pytest.approx(q.steel_kg / hand, rel=REL)


def test_cost_hand(study):
    """10 m3 * 350 + 1000 kg * 4.5 = 3500 + 4500 = 8000."""
    q = Quantities(concrete=[], steel=[], concrete_m3=10.0, steel_kg=1000.0)
    prices = {"concrete_per_m3": 350.0, "steel_per_kg": 4.5}
    r, steps = cost(q, {"currency": "TND", "unit_prices": prices})
    assert (r.cost_concrete, r.cost_steel) == pytest.approx((3500.0, 4500.0))
    assert r.cost_total == pytest.approx(8000.0)
    assert [s.id for s in steps] == ["M8.COST.concrete", "M8.COST.steel", "M8.COST.total"]
    st, _ = study
    assert st.results["M8"]["cost_total"] == st.trace.get("M8.COST.total").value


def test_quantities_xlsx_formulas(study):
    st, out = study
    wb = openpyxl.load_workbook(out / "quantities.xlsx")
    assert wb.sheetnames == ["Summary", "Concrete", "Steel"]
    c, s, sm = wb["Concrete"], wb["Steel"], wb["Summary"]
    n = len(st.results["M2"]["elements"])
    assert c["E2"].value == "=C2*D2"
    assert c[f"C{n + 2}"].value == f"=SUM(C2:C{n + 1})"
    assert sm["B2"].value == f"=Concrete!C{n + 2}"
    assert sm["B5"].value == "=B4/1000"
    assert sm["B6"].value == "=B4/B2"
    assert any(
        _is_formula(v) and "SUMIF" in v
        for (v,) in sm.iter_rows(min_col=2, max_col=2, values_only=True)
    )
    assert _is_formula(s[f"E{s.max_row}"].value)
    # data cells hold the engine values
    assert sum(r[2] for r in c.iter_rows(min_row=2, max_row=n + 1, values_only=True)) == (
        pytest.approx(quantities(st.results).concrete_m3)
    )


def test_epanet_xlsx_formulas(study):
    _, out = study
    wb = openpyxl.load_workbook(out / "rapport_epanet.xlsx")
    assert {"Summary", "Nodes_peak", "Nodes_min", "Links_peak", "Tank_level"} <= set(wb.sheetnames)
    summary = [v for (v,) in wb["Summary"].iter_rows(min_col=2, max_col=2, values_only=True)]
    assert any(_is_formula(v) and v.startswith("=MIN(Nodes_peak!") for v in summary)
    assert any(_is_formula(v) and "COUNTIF" in v for v in summary)
    assert wb["Nodes_peak"]["F2"].value.startswith("=IF(AND(E2>=Summary!$B$2")
    assert wb["Links_peak"]["H2"].value == "=C2*G2/1000"


def test_structure_xlsx_formulas(study):
    st, out = study
    wb = openpyxl.load_workbook(out / "structure_results.xlsx")
    for name in ("Combinations", "Shaft_NVM", "Shaft_base", "FE_check", "Soil", "RC_elements",
                 "Wall_bands", "Checks"):  # fmt: skip
        assert name in wb.sheetnames
    assert wb["Soil"]["P2"].value == '=IF(K2<=L2,"OK","NOT OK")'
    assert wb["RC_elements"]["I2"].value == "=G2/MAX(D2,E2)"
    assert wb["FE_check"]["I2"].value.startswith("=IF(C2=0")
    ck = wb["Checks"]
    assert ck.cell(ck.max_row, 2).value.startswith("=COUNTIF(")
    assert ck.max_row == len(st.trace.checks()) + 5  # header + rows + blank + 3 counters


# --------------------------------------------------------------------------- #
# DXF
# --------------------------------------------------------------------------- #


def test_dxf_opens_with_six_layers(study):
    st, out = study
    doc = ezdxf.readfile(out / "plan_chateau.dxf")
    names = {layer.dxf.name for layer in doc.layers}
    assert set(LAYERS) <= names
    assert len(LAYERS) == 6
    used = {e.dxf.layer for e in doc.modelspace()}
    assert set(LAYERS) <= used  # every layer carries entities
    assert doc.header["$INSUNITS"] == 6


def test_dxf_dimensions_in_metres(study):
    st, out = study
    doc = ezdxf.readfile(out / "plan_chateau.dxf")
    dims = sorted(round(d.get_measurement(), 2) for d in doc.modelspace().query("DIMENSION"))
    g = st.results["M2"]
    # D = 6.00, Dr = 14.20 (section + plan), Hw = 3.55, H = 20.00, total = 24.30 + 2.00
    assert dims == sorted([g["D_m"], g["raft_d_m"], g["raft_d_m"], g["Hw_m"],
                           g["tower_height_m"], g["z_top_m"] + g["raft_depth_m"]])  # fmt: skip
    assert dims == pytest.approx([3.55, 6.0, 14.2, 14.2, 20.0, 26.3], rel=REL)
    texts = " ".join(t.dxf.text for t in doc.modelspace().query("TEXT"))
    assert "PROTOTYPE" in texts


def test_steel_ratios_hand(study):
    """Wall: (100 + 50) kg / 3 m3 = 50 kg/m3; tower: 200 kg / 5 m3 = 40 kg/m3."""
    bars = {"bars": "", "As_prov_cm2": 0.0}
    q = Quantities(
        concrete=[
            ConcreteRow(element="wall", group="container", volume_m3=3.0, unit_weight_kn_m3=25.0),
            ConcreteRow(element="raft", group="foundation", volume_m3=2.0, unit_weight_kn_m3=25.0),
        ],
        steel=[
            SteelRow(module="M5", element="hoops", steel_kg=100.0, part="wall", **bars),
            SteelRow(module="M5", element="vertical", steel_kg=50.0, part="wall", **bars),
            SteelRow(module="M6", element="bottom", steel_kg=50.0, part="raft", **bars),
        ],
        concrete_m3=5.0,
        steel_kg=200.0,
    )
    rows, total, steps = steel_ratios(q)
    assert [r.ratio_kg_m3 for r in rows] == pytest.approx([50.0, 25.0])
    assert total == pytest.approx(40.0) == steps[-1].value
    # in the study every bar belongs to one concrete element
    r8 = study[0].results["M8"]
    assert sum(r["steel_kg"] for r in r8["steel_ratios"]) == pytest.approx(r8["steel_kg"])
