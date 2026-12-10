"""M14 P6: `python -m hydra_etudes profil <file>` end to end (spec_M14 §4-§6).

Hand-checked values of data/demo/DEMO_profil_synthetique.csv: P21 TN 176.66, projet 175.92 -> depth
0.74 m (below the 0.80 minimum); P34 TN 161.34, projet 159.72 -> 1.62 m (above 1.50, the maximum);
the pipe starts at « BC fictif » (open structure), so the DEMO H0 = 200.00 + 1.5 = 201.50 m NGT.
"""

import json
import shutil
from pathlib import Path

import ezdxf
import openpyxl
import pytest
from docx import Document

from hydra_etudes import config
from hydra_etudes.__main__ import main
from hydra_etudes.m14_profil import intake
from hydra_etudes.m14_profil.run import ReviewPending, run_profil, write_synthesis

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/DEMO_profil_synthetique.csv"
GUATTAR = ROOT / "data/real/guattar/PL1_guattar_messiouta_refoulement.csv"
EXPECTED_FILES = {
    "profil_en_long.dxf", "etude_adduction.xlsx", "note_adduction.docx", "profil_piezometrique.png",
    "trace.json", "results.json", "profondeur.json", "DEMO_profil_synthetique_NOM.inp",
}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("profil_demo")
    run = run_profil(DEMO, out)
    return run, run.pls[0]


def test_demo_writes_every_file(demo):
    run, pl = demo
    assert run.folder.name == "profil-demo-profil-synthetique" and pl.ok
    assert {p.name for p in pl.outputs.files.values()} == EXPECTED_FILES
    assert all(p.stat().st_size > 0 for p in pl.outputs.files.values())
    assert run.synthesis is None  # one PL: no synthesis


def test_demo_depth_review_values(demo):
    d = json.loads(demo[1].outputs.files["profondeur"].read_text(encoding="utf-8"))
    dep = d["depth"]
    assert dep["min_depth_m"] == pytest.approx(0.74) and dep["max_depth_m"] == pytest.approx(1.62)
    assert dep["points_below_min"] == [21] and dep["points_above_warn"] == [34]
    # trench 0.60 m: V = A x 0.60, A = 45.335 m2 by the trapezoid rule of M14 §6.1
    assert dep["excess_volume_m3"] == pytest.approx(0.6 * dep["excess_area_m2"], rel=1e-6)
    assert dep["excess_area_m2"] == pytest.approx(45.335, rel=0.01)
    r = d["redesign"]
    assert d["adopted"] is False and r["adopted"] is False and r["status"] == "proposal"
    assert r["volume_saved_m3"] == pytest.approx(dep["excess_volume_m3"] - r["review_after"]["excess_volume_m3"])
    assert r["volume_saved_m3"] > 0 and r["max_depth_after_m"] <= dep["max_depth_m"]
    assert r["points"][0]["fixed"] and r["points"][0]["projet_after_m"] == pytest.approx(198.9)  # start fixed
    assert r["m10"] is not None  # M10 checks run again on the optimised line


def test_demo_gravity_demo_values_flagged(demo):
    pl = demo[1]
    h0 = pl.outputs.bundle.study.resolved.values["H0_m_ngt"]
    assert h0.value == pytest.approx(201.5) and h0.origin == "demo" and h0.to_confirm
    assert pl.kind == "gravity" and pl.intake.unknown == ["type", "H0_m_ngt", "Q_l_s", "T_ferm_s"]
    assert pl.outputs.bundle.study.water_hammer[0].case == "fermeture de vanne"


def test_demo_excel_sheet_dxf_layer_and_note_chapter(demo):
    files = demo[1].outputs.files
    wb = openpyxl.load_workbook(files["workbook"])
    assert "Profondeur et pente" in wb.sheetnames
    ws = wb["Profondeur et pente"]
    assert ws["H2"].value == "=C2-D2" and ws["A22"].value == 21 and ws["C22"].value == pytest.approx(176.66)
    doc = ezdxf.readfile(files["drawing"])
    assert "PROJET_OPTIMISE" in {layer.dxf.name for layer in doc.layers}
    assert any(e.dxf.layer == "PROJET_OPTIMISE" for e in doc.modelspace())
    note = Document(files["note"])
    heads = [p.text for p in note.paragraphs if p.style.name == "Heading 1"]
    assert "9 Profondeur, pentes et ligne optimisée" in heads and heads[-2].startswith("10 Synthèse")
    text = "\n".join(p.text for p in note.paragraphs)
    assert "jamais adoptée automatiquement" in text and "PROTOTYPE" in text


def test_plain_m10_outputs_have_no_m14_additions(tmp_path):
    """The M10 command is unchanged: no sheet, layer or chapter without M14."""
    from hydra_etudes.m10_reseau.outputs import run_outputs

    r = run_outputs(DEMO, tmp_path)
    assert r.bundle.m14 is None
    assert "Profondeur et pente" not in openpyxl.load_workbook(r.files["workbook"]).sheetnames
    assert "PROJET_OPTIMISE" not in {layer.dxf.name for layer in ezdxf.readfile(r.files["drawing"]).layers}
    assert "profondeur" not in r.files


def test_cli_prints_summary_in_french(tmp_path, capsys):
    assert main(["profil", str(DEMO), "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PL DEMO_profil_synthetique" in out and "Ligne optimisée" in out
    assert "À confirmer" in out and "profondeur.json" in out and "profil_en_long.dxf" in out


def test_answers_for_a_refoulement(tmp_path):
    answers = {"type": "refoulement", "HMT_m": 40, "Q_l_s": "20 m3/h", "T_ferm_s": 5, "origin": "owner"}
    run = run_profil(DEMO, tmp_path, answers=answers)
    b = run.pls[0].outputs.bundle
    v = b.study.resolved.values
    # H0 = 200.00 (TN of the first point) + 40 = 240 m NGT; Q = 20 / 3.6 = 5.5556 L/s
    assert v["H0_m_ngt"].value == pytest.approx(240.0) and v["H0_m_ngt"].origin == "owner"
    assert v["Q_l_s"].value == pytest.approx(5.5556, rel=1e-3) and not v["Q_l_s"].to_confirm
    assert v["T_ferm_s"].value == 5.0 and b.study.resolved.kind == "refoulement"
    assert b.study.water_hammer[0].case == "disjonction de pompe" and b.study.water_hammer[0].closure_time_s == 5.0
    assert run.pls[0].m14.pipe_type == "refoulement" and run.pls[0].intake.unknown == []
    assert not b.demo_head


def test_refoulement_without_answers_never_takes_gravity_default(tmp_path):
    run = run_profil(DEMO, tmp_path, answers={"type": "refoulement", "HMT_m": "inconnu"})
    h0 = run.pls[0].outputs.bundle.study.resolved.values["H0_m_ngt"]
    # highest ground of the demo profile + 25 m, never 200.00 + 30
    tn_max = max(p.tn_m for p in run.pls[0].outputs.bundle.study.profile.points)
    assert h0.value == pytest.approx(tn_max + 25.0) and abs(h0.value - 230.0) > 1.0
    assert h0.origin == "demo" and h0.to_confirm


def test_bad_answer_stops_with_french_message(tmp_path, capsys):
    f = tmp_path / "answers.yaml"
    f.write_text("type: refoulement\nHMT_m: 0\n", encoding="utf-8")
    assert main(["profil", str(DEMO), "--out", str(tmp_path / "o"), "--answers", str(f)]) == 1
    assert "hors de la plage plausible" in capsys.readouterr().out
    assert main(["profil", str(DEMO), "--out", str(tmp_path), "--answers", str(tmp_path / "x.yaml")]) == 2
    assert "introuvable" in capsys.readouterr().err


def test_answers_saved_in_config_unless_no_save(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    shutil.copytree(config.config_dir(), cfg)
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(cfg))
    config.clear_cache()
    try:
        f = tmp_path / "answers.yaml"
        f.write_text("type: refoulement\nHMT_m: 40\nQ_l_s: 20 m3/h\norigin: owner\n", encoding="utf-8")
        before = (cfg / "network_scenarios.yaml").read_text(encoding="utf-8")
        assert main(["profil", str(DEMO), "--out", str(tmp_path / "o1"), "--answers", str(f), "--no-save"]) == 0
        assert (cfg / "network_scenarios.yaml").read_text(encoding="utf-8") == before
        assert main(["profil", str(DEMO), "--out", str(tmp_path / "o2"), "--answers", str(f)]) == 0
        prof = config.load_config("network_scenarios")["profiles"]["DEMO_profil_synthetique"]
        assert prof["H0_m_ngt"] == {"value": 240.0, "origin": "owner"}
        assert prof["Q_l_s"]["value"] == pytest.approx(5.555556, rel=1e-5)
    finally:
        monkeypatch.undo()
        config.clear_cache()


@pytest.fixture()
def bad_reading(tmp_path):
    """Demo CSV where the projet of P6 contradicts TN - depth (190.00 instead of 194.96...)."""
    lines = DEMO.read_text(encoding="utf-8").splitlines()
    fields = lines[5].split(",")
    fields[3] = "190.00"
    lines[5] = ",".join(fields)
    path = tmp_path / "in" / "mauvaise_lecture.csv"
    path.parent.mkdir()
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_review_cells_stop_the_run(bad_reading, tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["profil", str(bad_reading), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "cellule(s) à vérifier" in err and "--accept-review" in err
    assert not out.exists()  # nothing calculated
    with pytest.raises(ReviewPending):
        run_profil(bad_reading, out)


def test_accept_review_flags_every_output(bad_reading, tmp_path):
    run = run_profil(bad_reading, tmp_path, accept_review=True)
    pl = run.pls[0]
    assert pl.ok and len(pl.accepted_review) == 1
    d = json.loads(pl.outputs.files["profondeur"].read_text(encoding="utf-8"))
    assert d["accepted_review_cells"] == pl.accepted_review
    note = "\n".join(p.text for p in Document(pl.outputs.files["note"]).paragraphs)
    assert "Lecture du plan non revue" in note
    assert any("Lecture non revue" in w for w in pl.outputs.bundle.study.resolved.warnings)


def test_synthesis_excel_for_several_pls(tmp_path, demo):
    second = run_profil(DEMO, tmp_path / "b", answers={"type": "refoulement", "HMT_m": 40}).pls[0]
    path = write_synthesis([demo[1], second], tmp_path / "synthese_profils.xlsx")
    ws = openpyxl.load_workbook(path)["Synthèse des PL"]
    rows = list(ws.iter_rows(min_row=2, max_col=17, values_only=True))
    assert len(rows) == 2 and rows[0][1] == "gravitaire" and rows[1][1] == "refoulement"
    assert rows[0][2] == 50 and rows[0][10] == pytest.approx(1.62)  # 50 points, max depth
    assert rows[0][15] == "proposée" and "H0" in rows[0][8] and rows[1][8] == "Q"


def test_unreadable_file_message(tmp_path, capsys):
    assert main(["profil", str(tmp_path / "absent.csv")]) == 2
    assert "introuvable" in capsys.readouterr().err.lower()


def test_studio_intake_endpoint():
    from fastapi.testclient import TestClient

    from hydra_etudes.api import create_app

    client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
    r = client.post("/api/profil/intake", json={"kind": "refoulement", "answers": {}}).json()
    q = r["next_question"]
    assert q["id"] == "HMT_m" and q["unit"] == "m" and q["why"] and "à confirmer" in q["demo_fallback"]
    r = client.post("/api/profil/intake", json={"kind": "refoulement", "answers": {}, "text": "85 m"}).json()
    assert r["answers"] == {"HMT_m": "85 m"} and r["next_question"]["id"] == "Q_l_s"
    assert client.post("/api/profil/intake", json={"kind": "x"}).status_code == 422


@pytest.mark.skipif(not GUATTAR.is_file(), reason="données privées absentes (data/real/guattar)")
def test_guattar_pl1_refoulement(tmp_path):
    answers = {"HMT_m": 95, "Q_l_s": "36 m3/h", "T_ferm_s": 5, "origin": "owner"}
    run = run_profil(GUATTAR, tmp_path, answers=answers)
    pl = run.pls[0]
    b = pl.outputs.bundle
    first_tn = b.study.profile.points[0].tn_m
    v = b.study.resolved.values
    assert pl.ok and pl.kind == "refoulement" and b.study.resolved.pipe.DE_mm == 160
    assert v["H0_m_ngt"].value == pytest.approx(first_tn + 95.0) and v["Q_l_s"].value == pytest.approx(10.0)
    assert b.study.water_hammer[0].case == "disjonction de pompe"
    assert len(b.study.profile.points) == 73
    assert [e.point for e in b.real or []] == [18, 37, 60]  # the 3 drawn ventouses
    d = json.loads(pl.outputs.files["profondeur"].read_text(encoding="utf-8"))
    assert d["redesign"]["adopted"] is False and d["depth"]["max_depth_m"] == pytest.approx(2.53, abs=0.01)
