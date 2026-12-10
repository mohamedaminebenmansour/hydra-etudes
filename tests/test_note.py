"""One note de calcul, 12 chapters, for every ouvrage (plan phase 4, docs/spec_note.md).

Hand cases
- Classifier: M1.CAP.V_total -> 3 Besoins; M1.PIPE.inlet.DN -> 4 Hydraulique; M2.GEO.D -> 5;
  M3.SEIS.Vi -> 6 Charges; M4.STAT.ELU1.N_0 -> 7 Sollicitations; M5.WALL.As_u -> 8 Ferraillage;
  M6.RAFT.x in section 9.6 (raft steel) -> 8, in section 10.1 (raft size) -> 9 Fondation;
  M12.RECT.LONG.W.My_base (plate moment of a load case) -> 7, M12.RECT.LONG.V_in.As_u -> 8;
  CAT.BR.V_reg (section 2.1) -> 3, CAT.BR.D (section 2.2) -> 4; M12.DUR.COVER.x -> 10;
  M8.COST.total -> 12 Annexes; an unknown module -> None (printed in the annexes).
- Synthetic note of 5 steps (2 checks, one failed): chapter 3 has 2 steps / 1 check / 0 failed,
  chapter 8 has 2 steps / 1 check / 1 failed; synthesis row 1 = the failed check (failed first),
  margin -20.0 %; the unknown step goes to the annex chapter.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

from hydra_etudes.catalogue import type_keys
from hydra_etudes.catalogue.run import run_type
from hydra_etudes.config import load_config
from hydra_etudes.note import Classifier, KeyResult, NoteSource, build_model, to_pdf, write_note
from hydra_etudes.note import cfg as note_cfg
from hydra_etudes.note.sources import from_steps
from hydra_etudes.projet import examples
from hydra_etudes.projet.ouvrages import note_pdf, run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.trace import CalcStep, Check


def _step(sid: str, section: str, value=1.0, check: Check | None = None) -> CalcStep:
    return CalcStep(
        id=sid,
        section=section,
        title=f"titre {sid}",
        formula="x = a",
        substituted="x = 1",
        value=value,
        unit="m",
        reference="réf. A",
        check=check,
    )


def _ids(note: dict) -> list[str]:
    out = [s["id"] for c in note["chapters"] for sec in c["sections"] for s in sec["steps"]]
    return out + [s["id"] for s in note["unclassified"]]


# --------------------------------------------------------------------------- template and rules
def test_twelve_chapters_and_rules_point_to_them():
    c = note_cfg()
    assert sorted(int(k) for k in c["chapters"]) == list(range(1, 13))
    assert c["summary_chapter"] == 11 and c["annex_chapter"] == 12
    Classifier()  # every rule compiles and names a known chapter
    bad = {**c, "rules": [{"id": "X", "chapter": 13}]}
    with pytest.raises(ValueError, match="chapitre 13"):
        Classifier(bad)


@pytest.mark.parametrize(
    ("sid", "section", "chapter"),
    [
        ("M1.CAP.V_total", "3.5", 3),
        ("M1.PIPE.inlet.DN", "3.8.1", 4),
        ("M2.GEO.D", "5.1", 5),
        ("M3.SEIS.Vi", "8.5", 6),
        ("M4.STAT.ELU1.N_0", "9.5", 7),
        ("M5.WALL.As_u", "9.3", 8),
        ("M5.MAT.fbu", "4", 2),
        ("M6.RAFT.As_u", "9.6", 8),
        ("M6.RAFT.D", "10.1", 9),
        ("M6.SOIL.q_max", "10.2", 9),
        ("M12.RECT.LONG.W.My_base", "9.6", 7),
        ("M12.RECT.LONG.V_in.As_u", "9.6", 8),
        ("M12.RECT.H", "9.6", 5),
        ("M12.RECT.p_W", "9.6", 6),
        ("M12.RSLAB.BEARING", "9.7", 9),
        ("M12.RSLAB.ROOF.span_x.As_u", "9.7", 8),
        ("CAT.BR.V_reg", "2.1", 3),
        ("CAT.BR.D", "2.2", 4),
        ("CAT.BC.V_c", "3.1", 12),
        ("M12.DUR.COVER.wall", "11.8.1", 10),
        ("M12.EC8.T", "7.3", 6),
        ("M8.COST.total", "11.6", 12),
        ("M10.WH.NOM.check_cavitation", "M10 §6.2", 6),
        ("M13.DESIGN.X", "M10 §4.1", 5),
        ("M13.DESIGN.CHK.P_MAX.BF6", "M13 §7", 4),
        ("M11.PMP.H", "2.3", 4),
        ("ZZ.unknown", "", None),
    ],
)
def test_classifier_hand_cases(sid, section, chapter):
    assert Classifier().chapter(sid, section) == chapter


# --------------------------------------------------------------------------- model (pure)
def _synthetic() -> NoteSource:
    steps = [
        _step("M1.NEED.Q", "3.2"),
        _step(
            "M1.CAP.check_volume",
            "3.5",
            check=Check(criterion="V >= V_req", ok=True, margin_pct=8.4),
        ),
        _step("M5.WALL.As_u", "9.3"),
        _step(
            "M5.WALL.check_sigma",
            "9.3",
            check=Check(criterion="s <= s_adm", ok=False, margin_pct=-20.0),
        ),
        _step("ZZ.x", "", value="texte"),
    ]
    src = from_steps("Réservoir R1", "chateau_eau", steps)
    src.key_results = [KeyResult("Débit", 1.0, "m3/s", "M1.NEED.Q"), KeyResult("Sans étape", 2.0)]
    return src


def test_model_counts_order_and_synthesis():
    m = build_model(_synthetic())
    assert [c.number for c in m.chapters] == list(range(1, 13))
    ch3, ch8, ch12 = m.chapter(3), m.chapter(8), m.chapter(12)
    assert (ch3.n_steps, ch3.n_checks, ch3.n_failed) == (2, 1, 0)
    assert (ch8.n_steps, ch8.n_checks, ch8.n_failed) == (2, 1, 1)
    assert ch12.n_steps == 1 and [s.id for s in m.unclassified] == ["ZZ.x"]
    assert [r.step for r in m.checks] == ["M5.WALL.check_sigma", "M1.CAP.check_volume"]
    assert m.checks[0].margin == "-20.0 %" and m.checks[0].chapter == 8 and not m.checks[0].ok
    assert m.checks[0].anchor == "s3"
    assert [k.label for k in ch3.key_results] == ["Débit"]  # placed with its step
    assert [k.label for k in m.chapter(2).key_results] == ["Sans étape"]
    assert m.chapter(7).empty and not ch3.empty
    assert sorted(m.step_ids()) == sorted(s.id for s in _synthetic().steps)
    line = m.chapter(8).sections[0].steps[1]
    assert line.check.startswith("✘ NON VÉRIFIÉ") and "marge -20.0 %" in line.check
    assert line.ref == "Réf. : réf. A" and line.result == "x = 1   →   1.00 m"
    assert m.chapter(3).sections[0].title == "3.2 Besoins en eau"  # French section names


def test_docx_has_12_chapters_bookmarks_and_links(tmp_path: Path):
    files = write_note(_synthetic(), tmp_path)
    assert set(files) == {"note", "json"}
    doc = Document(str(files["note"]))
    h1 = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    titles = [f"{n} {v['title']}" for n, v in note_cfg()["chapters"].items()]
    assert h1 == [note_cfg()["toc_title"], *titles]
    body = doc.element.body
    marks = {b.get(qn("w:name")) for b in body.iter(qn("w:bookmarkStart"))}
    assert marks == {f"s{i}" for i in range(5)}
    links = [h.get(qn("w:anchor")) for h in body.iter(qn("w:hyperlink"))]
    assert links == ["s3", "s1"] and set(links) <= marks
    text = "\n".join(p.text for p in doc.paragraphs)
    assert note_cfg()["empty"] in text  # chapter 7 has no step
    assert "1 / 2 vérifications satisfaites." in text
    js = json.loads(files["json"].read_text(encoding="utf-8"))
    assert len(js["chapters"]) == 12 and js["checks"][0]["step"] == "M5.WALL.check_sigma"


# --------------------------------------------------------------------------- catalogue types
FAST_TYPES = ["brise_charge", "sol_circulaire", "semi_enterre", "chateau_fut"]


def _check_catalogue_note(key: str, tmp_path: Path) -> None:
    r = run_type(key, {}, tmp_path)
    note = json.loads(r.files["json"].read_text(encoding="utf-8"))
    assert sorted(_ids(note)) == sorted(s.id for s in r.result.steps)  # every step, once
    assert note["unclassified"] == []
    assert len(note["checks"]) == len(r.result.checks)
    doc = Document(str(r.files["note"]))
    assert len([p for p in doc.paragraphs if p.style.name == "Heading 1"]) == 13


@pytest.mark.parametrize("key", FAST_TYPES)
def test_catalogue_type_note_has_every_step(key, tmp_path: Path):
    _check_catalogue_note(key, tmp_path)


@pytest.mark.slow
@pytest.mark.parametrize("key", [k for k in type_keys() if k not in FAST_TYPES])
def test_catalogue_type_note_has_every_step_slow(key, tmp_path: Path):
    _check_catalogue_note(key, tmp_path)


def test_bache_tables_go_to_chapter_3(tmp_path: Path):
    r = run_type("bache_reprise", {"calcul_structure": False}, tmp_path)
    note = json.loads(r.files["json"].read_text(encoding="utf-8"))
    ch3 = note["chapters"][2]
    assert [t["title"] for t in ch3["tables"]] == ["Bilan horaire (m3)"]
    assert "Volume utile retenu" in [
        k["label"] for k in note["chapters"][3]["key_results"] + ch3["key_results"]
    ]


# --------------------------------------------------------------------------- projects
@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


def test_project_run_writes_the_note(repo: ProjectRepository):
    p = examples.materialise("demo-conduite", repo)
    s = run_ouvrage(repo, p.id, "conduite")
    out = repo.outputs(p.id) / "conduite"
    assert s.note == "note_de_calcul.docx" and (out / s.note).is_file()
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["note"] == "note_de_calcul.docx"
    note = json.loads((out / "note.json").read_text(encoding="utf-8"))
    assert note["unclassified"] == [] and len(note["checks"]) == s.n_checks == 9
    assert sum(c["n_steps"] for c in note["chapters"]) == s.n_steps
    ident = dict(note["identity"])
    assert ident["Projet"] == p.name and ident["Mission"].startswith(p.mission)
    assert any(f[0].endswith(".dxf") and f[1] == "Plan DXF" for f in note["files"])
    assert not any(f[0].endswith("note_de_calcul.docx") for f in note["files"])
    assert [r["step"] for r in note["checks"] if not r["ok"]] == s.failed


def test_note_routes(tmp_path: Path):
    from hydra_etudes.api import create_app

    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    c = TestClient(app, base_url="http://127.0.0.1")
    pid = c.post("/api/projets/exemples/demo-conduite").json()["id"]
    assert c.get(f"/api/projets/{pid}/ouvrages/conduite/note").status_code == 404
    assert c.get(f"/api/projets/{pid}/ouvrages/zz/note").status_code == 404
    c.post(f"/api/projets/{pid}/ouvrages/conduite/calcul")
    js = c.get(f"/api/projets/{pid}/ouvrages/conduite/note").json()
    assert [ch["number"] for ch in js["chapters"]] == list(range(1, 13))
    st = c.get(f"/api/projets/{pid}/etat").json()
    assert st["runs"]["conduite"]["note"] == "note_de_calcul.docx"


def test_pdf_without_libreoffice_says_so(repo: ProjectRepository, monkeypatch):
    p = examples.materialise("demo-conduite", repo)
    with pytest.raises(ProjectError, match="pas encore de note"):
        note_pdf(repo, p.id, "conduite")
    run_ouvrage(repo, p.id, "conduite")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(ProjectError, match="LibreOffice"):
        note_pdf(repo, p.id, "conduite")


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice needed for the PDF")
def test_pdf_with_libreoffice(tmp_path: Path):
    files = write_note(_synthetic(), tmp_path)
    pdf = to_pdf(files["note"])
    assert pdf is not None and pdf.read_bytes()[:4] == b"%PDF"


@pytest.mark.slow
def test_chateau_project_note_has_every_step(repo: ProjectRepository):
    p = examples.materialise("demo-chateau", repo)
    s = run_ouvrage(repo, p.id, "chateau")
    note = json.loads((repo.outputs(p.id) / "chateau" / "note.json").read_text(encoding="utf-8"))
    assert len(_ids(note)) == s.n_steps and note["unclassified"] == []
    counts = {c["number"]: c["n_steps"] for c in note["chapters"]}
    assert all(counts[n] > 0 for n in (2, 3, 4, 5, 6, 7, 8, 9))
    values = {d["label"]: d for d in note["data"]}
    assert values and all(d["origin"] for d in values.values())


def test_words_are_in_the_config_not_the_code():
    src = Path(__file__).parents[1] / "src/hydra_etudes/note"
    code = "\n".join(f.read_text(encoding="utf-8") for f in src.glob("*.py"))
    for word in ("Synthèse des vérifications", "Ferraillage", "Sans objet", "NON VÉRIFIÉ"):
        assert word not in code
    assert re.search(r"note_template", code)
    assert load_config("note_template")["meta"]["status"] == "DEMO"
