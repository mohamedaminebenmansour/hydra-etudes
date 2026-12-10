"""Streamlit app: view models (ui_data) and a full run of the page with AppTest."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput

APP = Path(__file__).resolve().parents[1] / "src" / "hydra_etudes" / "app.py"
# pinned: the hand values below use the former demo population and ag
DEMO = {**load_config("ui_fr")["demo_project"], "population": 2500, "seismic_ag_g": 0.15}



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def launched(tmp_path_factory, former_config_dir):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HYDRA_CONFIG_DIR", str(former_config_dir))
        return ui.launch(ProjectInput(**DEMO), tmp_path_factory.mktemp("outputs"))


def test_french_numbers():
    assert ui.fr(16041.06) == f"16{ui.NBSP}041"
    assert ui.fr(4.083, 2) == "4,08"


def test_kpis(launched):
    st, _ = launched
    k = {x.label: x for x in ui.kpis(st)}
    assert k["Volume utile"].value == "100,4"  # pi * 3^2 * 3.55 = 100.37
    assert k["Volume utile"].ok is False  # need 293 m3
    assert k["Béton"].value == "214,8"  # hand total of test_outputs
    assert k["Renversement (FS)"].ok and "cuve pleine" in k["Renversement (FS)"].detail
    assert len(k) == 8


def test_every_engine_text_is_translated(launched):
    st, _ = launched
    ui_cfg = load_config("ui_fr")
    for group, texts in (
        ("check_titles", [s.title for s in st.trace.checks()]),
        ("elements", [e["element"] for e in st.results["M5"]["elements"]]
                     + [e["element"] for e in st.results["M6"]["steel"]]),
    ):  # fmt: skip
        missing = [t for t in texts if not any(re.fullmatch(p, t) for p, _ in ui_cfg[group])]
        assert missing == []


def test_tables(launched):
    st, _ = launched
    assert len(ui.hourly_rows(st)) == 24
    assert len(ui.check_rows(st)) == st.checks.total
    assert sum(r["État"] == ui.KO_MARK for r in ui.check_rows(st)) == st.checks.failed
    hoop = next(r for r in ui.check_rows(st) if r["Identifiant"] == "M5.WALL.B1.check_As")
    assert (hoop["Valeur"], hoop["Unité"]) == (pytest.approx(11.0, rel=0.01), "cm²/m")  # 14 HA10
    disp = next(r for r in ui.check_rows(st) if r["Identifiant"] == "M4.DISP.check")
    assert (disp["Limite"], disp["Unité"]) == (pytest.approx(40.0), "mm")  # 20 m / 500
    assert len(ui.steel_rows(st)) == 13


def test_downloads(launched):
    _, files = launched
    assert {Path(d.file_name).suffix for d in files} == {".docx", ".xlsx", ".dxf", ".inp", ".json"}
    assert all(d.data for d in files)


def test_input_errors_in_french():
    with pytest.raises(ValidationError) as e:
        ProjectInput(**{**DEMO, "population": 0, "project_name": ""})
    assert set(ui.input_errors(e.value)) == {
        "Population (habitants) : doit être supérieur à 0",
        "Nom du projet : est obligatoire",
    }
    with pytest.raises(ValidationError) as e:
        ProjectInput(**{**DEMO, "critical_user_level_m": 500.0})
    assert "usager critique" in ui.input_errors(e.value)[0]


@pytest.mark.slow
def test_validation_report_is_generated(tmp_path):
    from hydra_etudes.validation import reference_files

    r = ui.validation_report(out_dir=tmp_path)
    assert r["ok"] and len(ui.validation_summary_rows(r)) == len(reference_files())
    assert len(ui.validation_item_rows(r)) == len(r["items"])


def _launch(at):
    return next(b for b in at.button if b.label == "Lancer l'étude").click()


def test_app_run(launched, monkeypatch):
    monkeypatch.setattr(ui, "launch", lambda p: launched)
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception and not at.tabs
    _launch(at).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == [
        "Hydraulique", "EPANET", "Structure", "Ferraillage", "Vérifications", "Validation",
        "Téléchargements"]  # fmt: skip
    assert len(at.dataframe) >= 9
    # invalid input: French error, the previous study disappears
    at.number_input(key="in_population").set_value(0)
    _launch(at).run()
    assert not at.exception and "Population" in at.error[0].value and not at.tabs


def test_app_columns_support_message():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    at.selectbox(key="in_support_type").set_value("columns")
    _launch(at).run()
    assert not at.exception and "poteaux" in at.error[0].value
