"""Scénarios « et si… » (docs/spec_simulation.md): scenario file, checks, comparator, run, CLI, API.

Hand values (semi-buried circular tank, V asked 160 m³, D imposed 8.00 m):
- base Hw 3.00 m:     V = π·8²/4·3.00 = 150.80 m³ < 160 -> M2.GEO.check_V not satisfied;
- scenario Hw 3.20 m: V = π·8²/4·3.20 = 160.85 m³ ≥ 160 -> satisfied;
- ΔV = +6.667 % (= 3.20/3.00 − 1), the same ratio as Hw.
Comparator on synthetic steps: 10 -> 11 is +10 %; a step only in the scenario is « ajouté ».
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hydra_etudes.projet.model import Ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.simulation import Scenario, apply, check, compare, service
from hydra_etudes.trace import CalcStep, Check

ROOT = Path(__file__).resolve().parents[1]


def _step(id_: str, value: float, ok: bool | None = None) -> CalcStep:
    c = None if ok is None else Check(criterion="x <= y", lhs=value, rhs=10.5, ok=ok)
    return CalcStep(id=id_, title=id_, formula="x", value=value, unit="m", reference="test", check=c)


def test_comparator_on_synthetic_steps():
    base = [_step("M2.GEO.V", 10.0, ok=True), _step("A.same", 1.0), _step("A.gone", 2.0)]
    scen = [_step("M2.GEO.V", 11.0, ok=False), _step("A.same", 1.0), _step("A.new", 3.0)]
    c = compare(base, scen)
    by = {r.id: r for r in c.lignes}
    assert set(by) == {"M2.GEO.V", "A.gone", "A.new"}  # an unchanged step is not listed
    v = by["M2.GEO.V"]
    assert v.kind == "modifie" and v.delta == pytest.approx(1.0) and v.delta_pct == pytest.approx(10.0)
    assert v.check_change == "devenu_non_conforme" and v.indicateur
    assert by["A.gone"].kind == "retire" and by["A.new"].kind == "ajoute"
    assert c.checks_base == (1, 1) and c.checks_scenario == (0, 1)
    assert [r.id for r in c.devenues_non_conformes] == ["M2.GEO.V"]


def test_comparator_repeated_ids_are_matched_in_order():
    base = [_step("B.x", 1.0), _step("B.x", 2.0)]
    scen = [_step("B.x", 1.0), _step("B.x", 4.0)]
    c = compare(base, scen)
    assert len(c.lignes) == 1 and c.lignes[0].base == 2.0 and c.lignes[0].scenario == 4.0


def _tank(repo: ProjectRepository, hw: float = 3.0) -> str:
    p = repo.create("Essai scénario", maitre_ouvrage="CRDA", mission="APD", criteria_profile="dggree")
    vals = {
        "type": "semi_enterre",
        "V_m3": {"value": 160.0, "origin": "user"},
        "D_impose_m": {"value": 8.0, "origin": "user"},
        "Hw_impose_m": {"value": hw, "origin": "user"},
        "e_paroi_impose_m": {"value": 0.25, "origin": "user"},
        "buried_depth_m": {"value": 0.65, "origin": "user"},
        "q_adm_kpa": {"value": 200.0, "origin": "demo"},
        "ag_g": {"value": 0.10, "origin": "demo"},
        "soil_class": {"value": "B", "origin": "demo"},
    }
    p.ouvrages.append(Ouvrage(id="r160", kind="reservoir", name="R160", data=vals))
    repo.save(p)
    return p.id


def _hw(value: float = 3.2, origin: str = "user") -> Scenario:
    return Scenario(id="hw-320", titre="Hw 3,20 m", question="Et si Hw = 3,20 m ?", ouvrage="r160",
                    changements=[{"cible": "r160.Hw_impose_m",
                                  "valeur": {"value": value, "unit": "m", "origin": origin}}])  # fmt: skip


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


def test_check_and_apply(repo):
    pid = _tank(repo)
    p = repo.load(pid)
    assert check(p, _hw()) == []
    assert apply(p, _hw()).ouvrage("r160").data["Hw_impose_m"].value == 3.2
    assert repo.load(pid).ouvrage("r160").data["Hw_impose_m"].value == 3.0  # project untouched
    assert any("même valeur" in e for e in check(p, _hw(3.0)))
    assert any("IA" in e for e in check(p, _hw(origin="ai")))
    bad = Scenario(id="x", titre="x", ouvrage="r160", changements=[{"cible": "r160.inconnu", "valeur": 1}])
    assert any("absente" in e for e in check(p, bad))
    assert check(p, Scenario(id="y", titre="y", ouvrage="zz", changements=[])) == ["ouvrage 'zz' absent du projet"]
    with pytest.raises(ProjectError):
        apply(p, bad)
    with pytest.raises(ValueError):
        Scenario(id="Pas Bon", titre="x", ouvrage="r160")


def test_run_hw_scenario_hand_values(repo):
    pid = _tank(repo)
    service.enregistrer(repo, pid, _hw())
    assert [s.id for s in service.lister(repo, pid)] == ["hw-320"]
    assert service.resultat_json(repo, pid, "hw-320") is None
    res = service.calculer(repo, pid, "hw-320")
    c = res.comparaison
    v = {r.id: r for r in c.lignes}["M2.GEO.V"]
    assert v.base == pytest.approx(math.pi * 8**2 / 4 * 3.0, rel=0.01)  # 150.80 m³
    assert v.scenario == pytest.approx(math.pi * 8**2 / 4 * 3.2, rel=0.01)  # 160.85 m³
    assert v.delta_pct == pytest.approx((3.2 / 3.0 - 1) * 100, rel=0.01)  # +6.667 %
    assert "M2.GEO.check_V" in [r.id for r in c.devenues_conformes]
    assert c.checks_scenario[0] > c.checks_base[0]
    assert repo.load(pid).ouvrage("r160").data["Hw_impose_m"].value == 3.0  # project untouched
    out = service.resultat_json(repo, pid, "hw-320")
    assert out["changements"][0]["base"]["value"] == 3.0 and out["changements"][0]["scenario"]["value"] == 3.2
    run_dir = service.folder(repo, pid) / "hw-320"
    assert (run_dir / out["fichier_docx"]).is_file()
    assert all((run_dir / n).is_file() for n in out["notes"].values())
    # a new definition of the scenario removes the old result
    service.enregistrer(repo, pid, _hw(3.3), remplacer=True)
    assert service.resultat_json(repo, pid, "hw-320") is None
    with pytest.raises(ProjectError):
        service.enregistrer(repo, pid, _hw(3.4))  # exists, remplacer not asked


def test_api_routes(tmp_path):
    from hydra_etudes.api import create_app

    client = TestClient(create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p"),
                        base_url="http://127.0.0.1")  # fmt: skip
    pid = _tank(ProjectRepository(tmp_path / "p"))
    r = client.get(f"/api/projets/{pid}/simulation")
    assert r.status_code == 200
    assert "r160.Hw_impose_m" in [v["path"] for v in r.json()["valeurs"]["r160"]]
    body = _hw().to_yaml()
    assert client.post(f"/api/projets/{pid}/simulation", json=body).status_code == 200
    assert client.post(f"/api/projets/{pid}/simulation", json=body | {"ouvrage": "zz"}).status_code == 422
    r = client.post(f"/api/projets/{pid}/simulation/hw-320/calcul")
    assert r.status_code == 200
    res = r.json()["resultat"]
    assert "M2.GEO.check_V" in res["comparaison"]["devenues_conformes"]
    assert client.get(f"/api/projets/{pid}/simulation/hw-320/fichier/{res['fichier_docx']}").status_code == 200
    assert client.get(f"/api/projets/{pid}/simulation/hw-320/fichier/%2E%2E/%2E%2E/project.yaml").status_code == 404
    assert client.delete(f"/api/projets/{pid}/simulation/hw-320").status_code == 200
    assert client.get(f"/api/projets/{pid}/simulation").json()["scenarios"] == []


def test_cli(tmp_path, monkeypatch, capsys):
    from hydra_etudes.__main__ import main

    root = tmp_path / "projects"
    monkeypatch.setenv("HYDRA_PROJECTS_DIR", str(root))
    pid = _tank(ProjectRepository(root))
    assert main(["simulation", "nouveau", pid, "hw-320", "Hw 3,20 m", "--ouvrage", "r160",
                 "--changer", "r160.Hw_impose_m=3.2"]) == 0  # fmt: skip
    assert main(["simulation", "calculer", pid, "hw-320"]) == 0
    assert main(["simulation", "liste", pid]) == 0
    assert "hw-320" in capsys.readouterr().out
    data = json.loads((root / pid / "simulation" / "hw-320" / "comparaison.json").read_text(encoding="utf-8"))
    assert "M2.GEO.check_V" in data["comparaison"]["devenues_conformes"]


REAL = ROOT / "data/real/scenarios_reels.yaml"


@pytest.mark.skipif(not REAL.is_file(), reason="private real data absent")
def test_real_guattar_r250(repo):
    """Owner's R250 (plan D 10.00, Hw 2.95): 231.7 m³ < 250; Hw 3.20 gives 251.3 m³ (π·25·3.2)."""
    p = repo.create("R250", maitre_ouvrage="CRDA", mission="APD", criteria_profile="dggree")
    vals = {"type": "semi_enterre", "V_m3": {"value": 250.0, "origin": "owner"},
            "D_impose_m": {"value": 10.0, "origin": "plan"}, "Hw_impose_m": {"value": 2.95, "origin": "plan"},
            "e_paroi_impose_m": {"value": 0.25, "origin": "plan"}, "buried_depth_m": {"value": 0.65, "origin": "plan"},
            "q_adm_kpa": {"value": 200.0, "origin": "demo"}, "ag_g": {"value": 0.10, "origin": "demo"},
            "soil_class": {"value": "B", "origin": "demo"}}  # fmt: skip
    p.ouvrages.append(Ouvrage(id="r250", kind="reservoir", name="R250", data=vals))
    repo.save(p)
    s = Scenario(id="hw", titre="Hw 3,20", ouvrage="r250",
                 changements=[{"cible": "r250.Hw_impose_m", "valeur": {"value": 3.2, "unit": "m"}}])  # fmt: skip
    service.enregistrer(repo, p.id, s)
    v = {r.id: r for r in service.calculer(repo, p.id, "hw").comparaison.lignes}["M2.GEO.V"]
    assert v.base == pytest.approx(math.pi * 25 * 2.95, rel=0.01)
    assert v.scenario == pytest.approx(math.pi * 25 * 3.2, rel=0.01)
