"""Final review (docs/REVIEW.md): a failed study is never shown as passing, clear French errors."""

import math
import tomllib
from pathlib import Path
from typing import get_args

import docx
import ezdxf
import openpyxl
import pytest
from streamlit.testing.v1 import AppTest

from hydra_etudes import api, design_loop, m1b_epanet, pipeline
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.m7_drawing import write_dxf
from hydra_etudes.models import ColumnFoundation, ProjectInput, SoilClass, SupportType
from hydra_etudes.pipeline import slugify
from hydra_etudes.serialize import to_contract

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

ROOT = Path(__file__).resolve().parents[1]
REL = 0.01
DEMO = load_config("ui_fr")["demo_project"]
BAD_BARS = "M5.SLAB.sup.check_bars"


def project(**changes):
    return ProjectInput(**{**DEMO, **changes})


@pytest.fixture(scope="module")
def large(tmp_path_factory):
    """300 m3: the strength checks pass, but the bars of the bottom slab (top) do not fit."""
    root = tmp_path_factory.mktemp("large")
    p = project(project_name="Grand", tank_volume_m3=300, population=3500, tower_height_m=25)
    study, _ = ui.launch(p, root)
    return study, root / "grand"


# --------------------------------------------------------------------------- #
# Bars that do not fit are a failed check
# --------------------------------------------------------------------------- #


def test_bars_hand(large):
    """Largest bar HA25: a = pi 2.5^2 / 4 = 4.909 cm2; n = ceil(As / a) bars per metre, s = 1 / n,
    to compare with s_min = 10 cm (10 bars per metre at most, i.e. 49.1 cm2/m)."""
    study, _ = large
    as_req = study.trace.get("M5.SLAB.sup.As_req").value * 1e4
    n = math.ceil(as_req / 4.909)
    assert as_req > 49.1 and n > 10
    s = study.trace.get(BAD_BARS)
    assert s.value == pytest.approx(1 / n, rel=REL) and s.check.rhs == pytest.approx(0.10)
    assert s.ok is False and s.check.margin_pct is None and s.section == "9.4"
    ring = study.trace.get("M5.RING.top.check_bars")
    assert ring.ok and ring.check.rhs == 16 and ring.value == int(ring.value)


def test_one_bar_check_per_element_and_they_do_not_drive_the_sizing(large):
    study, _ = large
    elements = [*study.results["M5"]["elements"], *study.results["M6"]["steel"]]
    for e in elements:
        assert study.trace.get(f"{e['step']}.check_bars").ok is e["bars"]["fits"]
    failing = [i for x in study.results["LOOP"]["iterations"] for i in x["failing"]]
    assert not [i for i in failing if i.endswith(".check_bars")]


def test_failed_study_is_red_everywhere(large):
    study, out = large
    assert study.checks.failed_ids == [BAD_BARS]
    c = to_contract(study)
    assert (c["meta"]["checks_ko"], {m["id"]: m["status"] for m in c["modules"]}["M5"]) == (
        1,
        "error",
    )
    row = next(s for s in c["trace"] if s["id"] == BAD_BARS)
    assert row["title_fr"] == "Dalle de fond, nappe supérieure : espacement des barres"
    text = "\n".join(p.text for p in docx.Document(str(out / "note_de_calcul.docx")).paragraphs)
    assert f"1 check(s) are NOT satisfied: {BAD_BARS}" in text
    assert "All checks are satisfied" not in text
    ws = openpyxl.load_workbook(out / "structure_results.xlsx")["RC_elements"]
    heads = [x.value for x in ws[1]]
    verdicts = {r[1]: r[heads.index("All checks (engine)")] for r in ws.values}
    assert verdicts["bottom slab (top face)"] == "NOT OK" and verdicts["roof slab"] == "OK"
    drawing = ezdxf.readfile(out / "plan_chateau.dxf").modelspace()
    texts = [t.dxf.text for t in drawing.query("TEXT")]
    assert "1 CHECK(S) NOT OK" in texts


def test_drawing_of_a_good_study_has_no_warning(large, tmp_path):
    good = large[0].model_copy(deep=True)
    good.trace.steps[:] = [s for s in good.trace.steps if s.id != BAD_BARS]
    write_dxf(good, tmp_path / "good.dxf")
    texts = [t.dxf.text for t in ezdxf.readfile(tmp_path / "good.dxf").modelspace().query("TEXT")]
    assert not [t for t in texts if "NOT OK" in t or "CONVERGED" in t]


def test_check_titles_are_all_in_french(large):
    for s in large[0].trace.checks():
        if s.id.endswith(".check_bars"):
            assert ui.translate(s.title, "check_titles") != s.title, s.title


def test_failed_shear_marks_both_faces():
    """3000 m3: tau of the bottom slab exceeds its limit, neither face may be shown as OK."""
    d = design_loop.design_for_project(project(tank_volume_m3=3000, population=40000))
    by_id = {s.id: s for s in d.steps}
    assert not d.converged and by_id["M5.SLAB.check_tau"].ok is False
    faces = [e for e in d.rc.elements if e.part == "bottom_slab"]
    assert len(faces) == 2 and not any(e.checks_ok for e in faces)


# --------------------------------------------------------------------------- #
# Inputs and errors
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("ground_level_m", math.nan, "doit être un nombre fini"),  # nan passes every comparison
        ("wind_q_kpa", math.inf, "doit être un nombre fini"),
        ("project_name", "a\x00b", "caractères non imprimables"),  # refused by Word and Excel
        ("project_name", "   ", "est vide"),
        ("tower_height_m", 2000.0, "doit être entre 1 et 100"),  # 20.00 m typed in cm: no end
        ("tank_volume_m3", 1e6, "doit être entre 1 et 20000"),  # infinite values
        ("tank_volume_m3", 0.01, "doit être entre 1 et 20000"),  # math domain error
        ("population", 10**30, "doit être entre 1 et 10000000"),
    ],
)
def test_unusable_inputs(field, value, message):
    with pytest.raises(ValueError) as e:
        project(**{field: value})
    assert message in ui.input_errors(e.value)[0]


def test_epanet_failure_is_explained(tmp_path):
    """User 300 m below the tower: the pump head is negative and EPANET refuses the network."""
    with pytest.raises(m1b_epanet.EpanetError) as e:
        pipeline.run_study(project(critical_user_level_m=-200), None)
    status, messages = ui.run_error(e.value)
    assert status == 422 and messages[0].startswith("EPANET ne peut pas simuler")


def test_run_errors_in_french():
    status, messages = ui.run_error(PermissionError(13, "denied", "C:/x/note_de_calcul.docx"))
    assert status == 409 and "note_de_calcul.docx est ouvert" in messages[0]
    assert ui.run_error(NotImplementedError("v2"))[0] == 501
    status, messages = ui.run_error(ValueError("boom"))
    assert status == 500 and messages[-1] == "Détail technique : ValueError: boom"


def test_slugs_do_not_collide():
    arabic = [slugify("قرية الماء"), slugify("خزان المدينة")]
    assert len(set(arabic)) == 2
    long = [slugify("chateau " * 400 + x) for x in "ab"]
    assert len(set(long)) == 2 and all(len(s) <= pipeline.MAX_SLUG for s in long)
    for name in (*arabic, *long, slugify("CON"), slugify("Validation"), slugify("Œuvre n° 1")):
        assert slugify(name) == name  # the API only accepts such folder names
        assert name not in ("con", "validation")


def test_api_answers_only_to_this_computer(tmp_path):
    """DNS rebinding: a web site whose name points to 127.0.0.1 must get nothing."""
    import asyncio

    app = api.create_app(tmp_path, tmp_path)

    def status(host):
        sent = []

        async def call():
            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            scope = {"type": "http", "method": "GET", "path": "/api/form", "query_string": b"",
                     "headers": [(b"host", host)], "http_version": "1.1", "scheme": "http",
                     "raw_path": b"/api/form", "root_path": "", "server": ("127.0.0.1", 8000),
                     "client": ("127.0.0.1", 1)}  # fmt: skip
            await app(scope, receive, send)

        asyncio.run(call())
        return sent[0]["status"]

    assert status(b"127.0.0.1:8000") == status(b"localhost:8000") == 200
    assert status(b"evil.example") == 400


# --------------------------------------------------------------------------- #
# Labels of the output files
# --------------------------------------------------------------------------- #


def test_every_output_file_says_prototype(large):
    _, out = large
    for name in ("quantities", "rapport_epanet", "structure_results"):
        wb = openpyxl.load_workbook(out / f"{name}.xlsx")
        for ws in wb:
            assert any("PROTOTYPE" in str(c.value) for c in ws[1]), (name, ws.title)
            assert "NOT FOR CONSTRUCTION" in ws.oddHeader.center.text
    for name in ("trace.json", "results.json", "epanet/demo_village.inp"):
        head = (out / name).read_text(encoding="utf-8")[:600]
        assert "PROTOTYPE" in head and "NOT FOR CONSTRUCTION" in head, name


def test_epanet_workbook_covers_all_hours(large):
    """The node sheets hold two hours only: the extremes of the day are given beside them."""
    study, out = large
    rows = {
        r[0]: r[1] for r in openpyxl.load_workbook(out / "rapport_epanet.xlsx")["Summary"].values
    }
    e = study.results["M1b"]
    nodes = [f"N{r}{c}" for r in range(1, 5) for c in range(1, 5)]
    by_hour = [p for n in nodes for p in e["network"]["pressure_m"][n]]
    assert rows["Lowest pressure, all hours [m]"] == pytest.approx(min(by_hour))
    assert rows["Highest pressure, all hours [m]"] == pytest.approx(max(by_hour))
    assert rows["Checks NOT OK (engine)"] == 0


def test_drawing_names_both_faces_of_the_slab(large):
    study, out = large
    texts = [
        t.dxf.text for t in ezdxf.readfile(out / "plan_chateau.dxf").modelspace().query("TEXT")
    ]
    bars = {e["element"]: e["bars"]["label"] for e in study.results["M5"]["elements"]}
    for face in ("top", "bottom"):
        assert f"Bottom slab ({face}): {bars[f'bottom slab ({face} face)']}" in texts


def test_streamlit_fields_carry_their_own_default():
    """Seen in the browser: a click while the page was being drawn reset the soil class to A."""
    at = AppTest.from_file(str(ROOT / "src/hydra_etudes/app.py"), default_timeout=60).run()
    for name, value in load_config("ui_fr")["demo_project"].items():
        widget = next(
            w for w in [*at.text_input, *at.number_input, *at.selectbox] if w.key == f"in_{name}"
        )
        default = widget.proto.default  # what the browser uses if it misses the session value
        if widget.type == "selectbox":
            kinds = {"soil_class": SoilClass, "column_foundation": ColumnFoundation}
            options = get_args(kinds.get(name, SupportType))
            default = options[default]
        assert default == value, name


def test_streamlit_listens_on_this_computer_only():
    config = tomllib.loads((ROOT / ".streamlit/config.toml").read_text(encoding="utf-8"))
    assert config["server"]["address"] == "localhost"
