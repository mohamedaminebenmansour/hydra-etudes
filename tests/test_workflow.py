"""Workflow of a project (plan phase 2): step statuses, edits, routes, and a click-through.

Hand values: the DEMO profile through a project = 9 checks, 1 not satisfied (PROGRESS M10 R5), so
the Calcul step reads 8/9 and is red; a value added after the run makes the run « à revoir ».
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from hydra_etudes.config import load_config
from hydra_etudes.projet import examples
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.ouvrages import run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


def test_steps_come_from_the_config():
    steps = [s["id"] for s in load_config("workflow")["steps"]]
    assert steps == [
        "projet",
        "donnees",
        "besoins",
        "ouvrages",
        "calcul",
        "simulation",
        "outils",
        "note",
        "plans",
        "dossier",
        "paiements",
    ]
    app_js = (ROOT / "studio/js/views/workflow.js").read_text(encoding="utf-8")
    exported = app_js.split("export const steps =")[1].split(";")[0]
    names = [x.strip(" {}\n") for x in exported.split(",")]
    assert names == steps  # every step of the config has its view, in the same order


def test_statuses_follow_the_project(repo):
    p = repo.create("Vide")
    st = wf.statuses(repo, p)
    assert st["ouvrages"]["status"] == "pending" and st["calcul"]["status"] == "pending"
    p = examples.materialise("demo-conduite", repo)
    run_ouvrage(repo, p.id, "conduite")
    st = wf.statuses(repo, p)
    assert (st["calcul"]["status"], st["calcul"]["count"]) == ("error", "8/9")
    assert st["note"]["status"] == "ok" and st["dossier"]["status"] == "ok"
    assert wf.last_run(repo, p, "conduite")["stale"] is False
    p = wf.set_value(p, "data.site.cote_tn_m", {"value": 676.4, "unit": "m NGT", "origin": "plan"})
    repo.save(p)
    assert wf.last_run(repo, p, "conduite")["stale"] is True
    assert wf.statuses(repo, p)["calcul"]["status"] == "warning"


def test_value_edits(repo):
    p = examples.materialise("demo-chateau", repo)
    p = wf.set_value(p, "chateau.population", {"value": 1200, "origin": "ai", "source": "texte"})
    assert p.pending() == ["chateau.population"]
    assert wf.statuses(repo, p)["donnees"] == {"status": "warning", "count": "1",
                                               "text": "à revoir"}  # fmt: skip
    p = wf.accept(p, "chateau.population")
    assert p.pending() == [] and p.ouvrage("chateau").data["population"].value == 1200
    p = wf.set_value(p, "data.besoins.dotation_l_j", 120)
    assert p.data["besoins"]["dotation_l_j"].origin == "user"
    assert "data.besoins.dotation_l_j" in [path for path, _ in wf.besoins_values(p)]
    p = wf.remove_value(p, "data.besoins.dotation_l_j")
    assert "besoins" not in p.data
    with pytest.raises(ProjectError):
        wf.set_value(p, "trop.de.points.ici", 1)
    with pytest.raises(ProjectError):
        wf.set_value(p, "absent.cle", 1)
    with pytest.raises(ProjectError):
        wf.accept(p, "data.x.y")


def test_identity_and_ouvrages(repo, tmp_path):
    p = repo.create("Étude")
    p = wf.update_identity(p, {"mission": "APD", "criteria_profile": "dggree", "epsg": 22391})
    assert (p.mission, p.criteria_profile, p.epsg) == ("APD", "dggree", 22391)
    with pytest.raises(ProjectError):
        wf.update_identity(p, {"id": "autre"})
    with pytest.raises(ProjectError):
        wf.update_identity(p, {"criteria_profile": "inconnu"})
    p = wf.add_ouvrage(p, "conduite_profil", "Conduite PL1")
    p = wf.add_ouvrage(p, "conduite_profil", "Conduite PL1")
    assert [o.id for o in p.ouvrages] == ["conduite-pl1", "conduite-pl1-2"]
    repo.save(p)
    data = (ROOT / "data/demo/DEMO_profil_synthetique.csv").read_bytes()
    p = wf.attach_file(
        repo, p, "conduite-pl1", "../../profil.csv", data
    )  # name reduced to its base
    assert p.ouvrage("conduite-pl1").inputs == ["conduite-pl1/profil.csv"]
    repo.save(p)
    s = run_ouvrage(repo, p.id, "conduite-pl1")
    assert s.n_checks == 9 and s.profile == "dggree"


def test_workflow_routes(tmp_path):
    from hydra_etudes.api import create_app

    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    c = TestClient(app, base_url="http://127.0.0.1")
    cfg = c.get("/api/workflow").json()
    assert [s["id"] for s in cfg["steps"]][0] == "projet"
    form = {f["key"]: f for f in cfg["identity_form"]}
    assert "dggree" in form["criteria_profile"]["choices"] and "APD" in form["mission"]["choices"]
    pid = c.post("/api/projets/exemples/demo-conduite").json()["id"]
    st = c.get(f"/api/projets/{pid}/etat").json()
    assert st["steps"]["calcul"]["status"] == "pending" and st["runs"] == {"conduite": None}
    r = c.put(f"/api/projets/{pid}", json={"mission": "EXE", "gouvernorat": "Kairouan"})
    assert r.status_code == 200 and r.json()["mission"] == "EXE"
    assert c.put(f"/api/projets/{pid}", json={"mission": "ZZ"}).status_code == 422
    r = c.post(f"/api/projets/{pid}/valeurs", json={"path": "data.site.z", "item": 5})
    assert r.status_code == 200 and r.json()["values"][0]["label"] == "valeur saisie"
    r = c.post(f"/api/projets/{pid}/valeurs", json={"path": "data.site.z", "action": "remove"})
    assert r.json()["values"] == []
    r = c.post(f"/api/projets/{pid}/ouvrages", json={"kind": "etude_aep", "name": "Étude B"})
    assert [o["id"] for o in r.json()["ouvrages"]] == ["conduite", "etude-b"]
    r = c.post(f"/api/projets/{pid}/ouvrages/etude-b/fichiers?nom=project.yaml", content=b"a: 1\n")
    assert r.status_code == 200 and "etude-b/project.yaml" in r.json()["ouvrages"][1]["inputs"]
    c.post(f"/api/projets/{pid}/ouvrages/conduite/calcul")
    st = c.get(f"/api/projets/{pid}/etat").json()
    note = [f for f in st["outputs"] if f["name"].endswith(".docx")]
    assert note and c.get(f"/api/projets/{pid}/sorties/{note[0]['path']}").status_code == 200
    assert c.get(f"/api/projets/{pid}/sorties/../project.yaml").status_code == 404


def _node_playwright() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True)
    return probe.returncode == 0


@pytest.mark.slow
@pytest.mark.skipif(not _node_playwright(), reason="node + playwright needed for the click-through")
def test_click_through_main_path(tmp_path):
    from hydra_etudes.api import create_app

    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.05)
    port = srv.servers[0].sockets[0].getsockname()[1]
    try:
        out = subprocess.run(["node", str(ROOT / "tests/ui/workflow_flow.cjs"),
                              f"http://127.0.0.1:{port}"],
                             capture_output=True, text=True, timeout=180)  # fmt: skip
    finally:
        srv.should_exit = True
        thread.join(10)
    seen = json.loads(out.stdout.strip().splitlines()[-1])
    assert "failure" not in seen, seen
    assert seen["menu"][:2] == ["Projets", "Projet"] and "Dossier" in seen["menu"]
    assert seen["checks"].replace(" ", "") == "8/9" and seen["calculCount"] == "8/9"
    assert any(n.endswith(".docx") for n in seen["note"])
    assert seen["chapters"] == 12  # phase 4: one note, 12 chapters
    assert seen["flashed"] == seen["failedLink"] == "M10.WH.NOM.check_cavitation"
    assert seen["chapterShown"].startswith("6.")
    assert seen["stale"] is True
    assert seen["export"].endswith("/export")
    assert seen["imported"] is True  # phase 5: survey import, dossier, export
    assert seen["dossier"].endswith(".zip") and "leve-points.csv" in seen["exported"]
    assert seen["formRows"] == 5 and seen["bc"].replace(" ", "") == "3/3"  # catalogue, phase 3
    # phase 6: 3D of the brise-charge (callouts and gauges are drawn even without WebGL)
    assert seen["callouts"] == ["1 Chambre", "2 Conduites", "3 Trop-plein", "4 Charge cassée"]
    assert seen["gauges"][0] == "Volume" and seen["glb"].endswith("bc/scene.glb")
    assert seen.get("part", "Eau (niveau maximal)") == "Eau (niveau maximal)"
    assert seen["errors"] == []
