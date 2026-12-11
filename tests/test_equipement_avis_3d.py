"""Engineer's avis and 3D schematic of the equipment (docs/spec_equipement.md §6-7)."""

from __future__ import annotations

import json

import pytest

from hydra_etudes.equipement.avis import ValidationError, avis_de, lire_validations
from hydra_etudes.equipement.calcul import calculer
from hydra_etudes.equipement.lecture import lire_bordereau
from hydra_etudes.equipement.service import etude

from test_equipement import _bordereau

REL = 0.01


def test_failed_check_becomes_an_avis_never_a_fix(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    results = calculer(n)
    avis = avis_de(results)
    cont = [a for a in avis if a.id.endswith("vidange_dn150.DN_continuite")]
    assert len(cont) == 1 and cont[0].statut == "a_valider"
    assert cont[0].pistes and "adaptation de chantier" in " ".join(cont[0].pistes)
    # the check itself is unchanged (still failed in the trace)
    st = next(s for r in results for s in r.steps if s.id == cont[0].id)
    assert st.check is not None and not st.check.ok


def test_engineer_decision_is_read_and_must_give_a_reason(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    sid = next(a.id for a in avis_de(calculer(n)) if a.id.endswith("DN_continuite"))
    v = tmp_path / "validations.yaml"
    v.write_text(f"{sid}:\n  decision: accepte\n  motif: manchette spéciale réemployée\n  par: Ing\n", encoding="utf-8")
    a = next(x for x in avis_de(calculer(n), lire_validations(v)) if x.id == sid)
    assert a.statut == "accepte" and a.motif == "manchette spéciale réemployée"
    v.write_text(f"{sid}: accepte\n", encoding="utf-8")
    with pytest.raises(ValidationError):  # an acceptance without reason is refused
        lire_validations(v)
    v.write_text(f"{sid}: {{decision: corrige}}\n", encoding="utf-8")
    with pytest.raises(ValidationError):  # unknown decision word
        lire_validations(v)


def test_drawing_sizes_are_steps_with_their_reference(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    st = {s.id: s for r in calculer(n) for s in r.steps}
    # gate valve DN150, EN 558 series 14: 210 mm face to face
    g = next(s for k, s in st.items() if k.startswith("EQP.serie_8.arrivee_dn150.G") and "8.3" in s.title)
    assert g.value == pytest.approx(0.210, rel=REL) and "EN 558" in g.reference
    assert "D bride 285" in g.note  # EN 1092-2 flange D of DN150
    # manchette with its written length
    m = next(s for k, s in st.items() if ".G" in k and "8.7" in s.title)
    assert m.value == pytest.approx(0.5, rel=REL)


def test_study_writes_avis_validations_and_scene(tmp_path):
    bp = _bordereau(tmp_path / "bp.xlsx")
    e = etude(bp, tmp_path / "out")
    for k in ("avis", "validations", "scene", "glb", "note", "excel"):
        assert e.files[k].is_file(), k
    sc = json.loads(e.files["scene"].read_text(encoding="utf-8"))
    assert sc["kind"] == "equipement"
    groups = {p["group"] for p in sc["parts"]}
    assert {"arrivee", "trop_plein", "vidange"} <= groups
    valve = next(p for p in sc["parts"] if "art. 8.3" in p["label"] and p["values"])
    texts = {v["label"]: v["text"] for v in valve["values"]}
    assert texts["Article"] == "8.3" and "Vitesse" in texts
    # every size of the drawing names a step of the trace
    assert all(s in sc["steps"] for p in sc["parts"] for s in p["sources"])
    md = e.files["avis"].read_text(encoding="utf-8")
    assert "Hydra ne corrige aucun document" in md and "Continuité des diamètres" in md


def test_project_runner_equipement(tmp_path, monkeypatch):
    from hydra_etudes.projet.model import Ouvrage
    from hydra_etudes.projet.ouvrages import run_ouvrage
    from hydra_etudes.projet.repository import ProjectRepository

    repo = ProjectRepository(tmp_path / "projects")
    p = repo.create("Test équipements")
    p, added = repo.add_file(p, _bordereau(tmp_path / "bp.xlsx"))
    p.ouvrages.append(Ouvrage(id="equip", kind="equipement", name="Équipements", inputs=added))
    repo.save(p)
    s = run_ouvrage(repo, p.id, "equip")
    assert s.note and s.scene == "scene.json" and s.n_checks
    assert (repo.outputs(p.id) / "equip" / "avis_ingenieur.md").is_file()
