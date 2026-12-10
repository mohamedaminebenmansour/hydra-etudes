"""Project core of the general workflow (plan phase 1, docs/spec_project.md).

Hand values: the demo tank (1147 steps, 119 checks, 0 fail: PROGRESS T11), the DEMO profile
(9 checks, 1 fail = cavitation: PROGRESS M10 R5) and Chaâmba run through a project must give the
same steps and checks as the module run directly; the DGGREE profile sets the rising-main
velocities 0.40 - 1.20 m/s (JICA / DGGREE study) and leaves the rest of the base.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from hydra_etudes import config as cfgmod
from hydra_etudes.config import config_dir, load_config
from hydra_etudes.projet import examples, profiles
from hydra_etudes.projet.model import Ouvrage, Project
from hydra_etudes.projet.ouvrages import RUNNERS, run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.projet.sourced import Sourced, as_sourced

ROOT = Path(__file__).resolve().parents[1]



@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


# --------------------------------------------------------------------------- Sourced values
def test_sourced_origins_and_acceptance():
    plain = as_sourced(120)
    assert (plain.value, plain.origin, plain.label, plain.usable) == (
        120,
        "user",
        "valeur saisie",
        True,
    )
    assert plain.to_yaml() == 120
    ai = as_sourced({"value": 200.0, "unit": "kPa", "origin": "ai", "source": "texte"})
    assert ai.accepted is False and not ai.usable and ai.to_confirm
    assert ai.accept().usable
    demo = Sourced(value=0.1, unit="g", origin="demo")
    assert demo.to_confirm and demo.usable
    with pytest.raises(ValueError, match="origine"):
        Sourced(value=1, origin="devine")
    with pytest.raises(ValueError):
        as_sourced({"valeur": 1})


def test_origin_words_match_the_pipe_module():
    """user / owner / plan / demo: same words as network_scenarios.yaml (one vocabulary)."""
    ours = load_config("projects")["origins"]
    for key, item in load_config("network_scenarios")["origins"].items():
        assert ours[key]["label"] == item["label"]
        assert ours[key]["to_confirm"] == item["to_confirm"]


# --------------------------------------------------------------------------- model + repository
def test_create_save_load_round_trip(repo):
    p = repo.create("Réservoir Dahmani 500 m3", maitre_ouvrage="SONEDE", mission="APD")
    assert p.id == "reservoir-dahmani-500-m3"
    p = Project.model_validate({**p.model_dump(), "data": {"site": {
        "cote_tn_m": {"value": 676.4, "unit": "m NGT", "origin": "plan", "source": "plan topo"},
        "sol_q_adm_kpa": {"value": 200.0, "unit": "kPa", "origin": "ai", "source": "« 2 bars »"},
        "nom_village": "Jraa"}}})  # fmt: skip
    repo.save(p)
    back = repo.load(p.id)
    assert back == p
    assert back.pending() == ["data.site.sol_q_adm_kpa"]
    assert back.to_confirm() == ["data.site.sol_q_adm_kpa"]
    text = repo.manifest(p.id).read_text(encoding="utf-8")
    assert "nom_village: Jraa" in text  # a typed value stays a plain value in the file
    assert repo.new_id("Réservoir Dahmani 500 m3") == "reservoir-dahmani-500-m3-2"
    with pytest.raises(ProjectError):
        repo.create("x", id=p.id)


def test_model_refuses_bad_values(repo):
    with pytest.raises(ProjectError, match="mission"):
        repo.create("A", mission="APX")
    with pytest.raises(ProjectError, match="maître d'ouvrage"):
        repo.create("B", maitre_ouvrage="Inconnu")
    with pytest.raises(ValueError, match="type d'ouvrage"):
        Ouvrage(id="r1", kind="piscine")
    with pytest.raises(ValueError, match="absent de `files`"):
        Project(
            id="c", name="C", ouvrages=[Ouvrage(id="r1", kind="conduite_profil", inputs=["a.csv"])]
        )
    with pytest.raises(ValueError, match="en double"):
        Project(id="d", name="D", ouvrages=[Ouvrage(id="r1", kind="etude_aep")] * 2)


def test_files_are_copied_hashed_and_watched(repo, tmp_path):
    src = tmp_path / "plan.csv"
    src.write_text("a,b\n1,2\n", encoding="utf-8")
    p = repo.create("Fichiers")
    p, added = repo.add_file(p, src, dest="c1/plan.csv", source="envoi du client")
    repo.save(p)
    assert added == ["c1/plan.csv"] and len(p.files[0].sha256) == 64
    assert repo.check_files(p) == []
    (repo.inputs(p.id) / "c1/plan.csv").write_text("changé", encoding="utf-8")
    assert repo.check_files(p) == ["c1/plan.csv : modifié depuis l'import"]
    with pytest.raises(ProjectError, match="déjà"):
        repo.add_file(p, src, dest="c1/plan.csv")


# --------------------------------------------------------------------------- .hydra archives
def test_archive_round_trip(repo, tmp_path):
    p = examples.materialise("chaamba", repo)
    archive = repo.export_archive(p.id, tmp_path)
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
    assert "project.yaml" in names and "inputs/etude/chaamba/project.yaml" in names
    assert not any(n.startswith("outputs/") for n in names)
    other = ProjectRepository(tmp_path / "elsewhere")
    q = other.import_archive(archive)
    assert q == p and other.check_files(q) == []
    r = other.import_archive(archive)  # id taken: a new one, nothing overwritten
    assert r.id == "chaamba-2"


def _zip(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


def test_archive_refuses_unsafe_content(repo, tmp_path):
    manifest = yaml.safe_dump({"format": "hydra_project/1", "id": "x", "name": "X"}).encode()
    bad = _zip(tmp_path / "a.hydra", {"project.yaml": manifest, "../evil.txt": b"x"})
    with pytest.raises(ProjectError, match="chemin refusé"):
        repo.import_archive(bad)
    outside = _zip(tmp_path / "b.hydra", {"project.yaml": manifest, "autre/f.txt": b"x"})
    with pytest.raises(ProjectError, match="hors de inputs"):
        repo.import_archive(outside)
    with pytest.raises(ProjectError, match="project.yaml absent"):
        repo.import_archive(_zip(tmp_path / "c.hydra", {"inputs/f.txt": b"x"}))
    with pytest.raises(ProjectError, match="lisible"):
        repo.import_archive(tmp_path / "c.hydra.missing")
    # a file changed inside the archive is caught by its hash
    p = repo.create("Haché")
    src = tmp_path / "f.csv"
    src.write_text("1", encoding="utf-8")
    p, _ = repo.add_file(p, src)
    repo.save(p)
    arch = repo.export_archive(p.id, tmp_path / "out")
    tampered = _zip(tmp_path / "t.hydra", {
        "project.yaml": repo.manifest(p.id).read_bytes(), "inputs/f.csv": b"2"})  # fmt: skip
    assert arch.is_file()
    with pytest.raises(ProjectError, match="contenu différent"):
        ProjectRepository(tmp_path / "r2").import_archive(tampered)
    assert not (tmp_path / "evil.txt").exists()


# --------------------------------------------------------------------------- criteria profiles
def test_profiles_list_and_dggree_values():
    assert {"base", "dggree", "sonede", "onas", "entreprise"} <= set(profiles.names())
    assert profiles.overrides("base") == []
    eff = profiles.effective("dggree", "project_criteria")
    assert eff["velocity"]["refoulement"] == {"min_m_s": 0.40, "max_m_s": 1.20}
    base = load_config("project_criteria")
    assert eff["velocity"]["distribution"] == base["velocity"]["distribution"]
    assert eff["pressure"]["service_min_m"] == 10.0
    assert os.environ.get("HYDRA_CONFIG_DIR") is None  # restored after the run
    assert load_config("project_criteria") == base


def test_profile_reaches_referencing_files(tmp_path, monkeypatch):
    """A value changed by a profile is seen through every `!ref` (network_criteria, M13 kPa)."""
    cfg = tmp_path / "config"
    shutil.copytree(config_dir(), cfg)
    (cfg / "profiles" / "essai.yaml").write_text(yaml.safe_dump({
        "name": "essai", "status": "test",
        "overrides": {"project_criteria": {"pressure": {"service_min_m": 15.0}}}}),
        encoding="utf-8")  # fmt: skip
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(cfg))
    cfgmod.clear_cache()
    try:
        gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
        with profiles.profile_config("essai"):
            assert load_config("network_criteria")["hydraulics"]["pressure_min_service_m"] == 15.0
            assert load_config("network_design")["design"]["p_min_kpa"] == pytest.approx(
                15.0 * gamma
            )
        assert os.environ["HYDRA_CONFIG_DIR"] == str(cfg)
    finally:
        cfgmod.clear_cache()


def test_profile_typo_is_refused(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    shutil.copytree(config_dir(), cfg)
    (cfg / "profiles" / "faux.yaml").write_text(yaml.safe_dump({
        "name": "faux", "status": "test",
        "overrides": {"project_criteria": {"pressure": {"service_mini_m": 15.0}}}}),
        encoding="utf-8")  # fmt: skip
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(cfg))
    cfgmod.clear_cache()
    try:
        with pytest.raises(ValueError, match="clé absente"):
            profiles.load("faux")
        with pytest.raises(KeyError, match="inconnu"):
            profiles.load("absent")
    finally:
        cfgmod.clear_cache()


# --------------------------------------------------------------------------- examples + runs
def test_every_kind_has_a_runner_and_examples_are_listed():
    assert set(RUNNERS) == set(load_config("projects")["ouvrage_kinds"])
    cat = examples.catalogue()
    assert {"demo-chateau", "demo-conduite", "chaamba", "demo-reseau-carte",
            "demo-nouveau-reservoir"} <= set(cat)  # fmt: skip
    if not (ROOT / "data/real/guattar").exists():
        assert "guattar" not in cat  # private data: listed only on the owner's computer


def test_demo_tank_through_a_project(repo):
    p = examples.materialise("demo-chateau", repo)
    o = p.ouvrage("chateau")
    assert o.data["population"].value == 900 and o.data["population"].origin == "demo"
    s = run_ouvrage(repo, p.id, "chateau")
    assert (s.n_steps, s.n_checks, s.failed) == (1196, 119, [])  # 1147 before review C6-C10
    assert (repo.outputs(p.id) / "chateau" / "run.json").is_file()


def test_profile_run_equals_the_module_run(repo, tmp_path):
    from hydra_etudes.m10_reseau.outputs import run_outputs

    p = examples.materialise("demo-conduite", repo)
    s = run_ouvrage(repo, p.id, "conduite")
    direct = run_outputs(ROOT / "data/demo/DEMO_profil_synthetique.csv", tmp_path / "direct")
    checks = direct.bundle.trace.checks()
    assert s.n_checks == len(checks) == 9
    assert s.failed == [c.id for c in checks if not c.check.ok] == ["M10.WH.NOM.check_cavitation"]


def test_chaamba_through_a_project(repo, tmp_path):
    from hydra_etudes.m11_etude_aep.outputs import run_outputs

    p = examples.materialise("chaamba", repo)
    s = run_ouvrage(repo, p.id, "etude")
    direct = run_outputs(ROOT / "data/real/chaamba/project.yaml", tmp_path / "direct")
    assert s.n_steps == len(direct.bundle.trace.steps)
    assert s.failed == [c.id for c in direct.bundle.trace.failed_checks()]


def test_ai_value_blocks_the_run_until_accepted(repo):
    p = examples.materialise("demo-chateau", repo)
    o = p.ouvrage("chateau")
    data = dict(o.data)
    data["soil_q_adm_kpa"] = Sourced(
        value=200.0, unit="kPa", origin="ai", source="« sol à 2 bars »"
    )
    p = p.model_copy(update={"ouvrages": [o.model_copy(update={"data": data})]})
    repo.save(p)
    with pytest.raises(ProjectError, match="proposé par l'IA"):
        run_ouvrage(repo, p.id, "chateau")


def test_changed_input_blocks_the_run(repo):
    p = examples.materialise("demo-conduite", repo)
    f = repo.inputs(p.id) / p.ouvrage("conduite").inputs[0]
    f.write_text(f.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="modifié"):
        run_ouvrage(repo, p.id, "conduite")


# --------------------------------------------------------------------------- CLI + API
def test_cli(tmp_path, capsys):
    from hydra_etudes.__main__ import main

    root = ["projet", "--root", str(tmp_path)]
    assert main([*root, "exemple", "demo-conduite"]) == 0
    assert main([*root, "nouveau", "Village test", "--profil", "dggree", "--mission", "APD"]) == 0
    assert main([*root, "voir", "village-test"]) == 0
    out = capsys.readouterr().out
    assert "Profil : dggree" in out and "Mission : APD" in out
    assert main([*root, "exporter", "demo-conduite", "--out", str(tmp_path / "x.hydra")]) == 0
    assert main([*root, "importer", str(tmp_path / "x.hydra")]) == 0
    assert main([*root, "liste"]) == 0
    assert "3 projet(s)" in capsys.readouterr().out
    assert main([*root, "voir", "absent"]) == 1


def test_api(tmp_path):
    from hydra_etudes.api import create_app

    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    client = TestClient(app, base_url="http://127.0.0.1")  # trusted hosts only
    r = client.get("/api/projets")
    assert r.status_code == 200 and r.json()["projects"] == []
    assert "dggree" in {x["id"] for x in r.json()["profiles"]}
    r = client.post("/api/projets", json={"name": "Brise-charge Jraa", "maitre_ouvrage": "CRDA"})
    assert r.status_code == 201 and r.json()["id"] == "brise-charge-jraa"
    assert client.post("/api/projets", json={"name": "x", "mission": "ZZZ"}).status_code == 422
    r = client.post("/api/projets/exemples/demo-conduite")
    assert r.status_code == 201
    r = client.post("/api/projets/demo-conduite/ouvrages/conduite/calcul")
    assert r.status_code == 200 and r.json()["n_checks"] == 9
    blob = client.get("/api/projets/demo-conduite/export")
    assert blob.status_code == 200 and blob.content[:2] == b"PK"
    r = client.post("/api/projets/import", content=blob.content)
    assert r.status_code == 201 and r.json()["id"] == "demo-conduite-2"
    assert client.get("/api/projets/nope").status_code == 404
    assert client.post("/api/projets/import", content=b"not a zip").status_code == 422


def test_profile_keeps_references_of_an_overridden_file(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    shutil.copytree(config_dir(), cfg)
    (cfg / "profiles" / "marge.yaml").write_text(yaml.safe_dump({
        "name": "marge", "status": "test",
        "overrides": {"network_criteria": {"hydraulics": {"static_margin_pct": 10.0}}}}),
        encoding="utf-8")  # fmt: skip
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(cfg))
    cfgmod.clear_cache()
    try:
        out = profiles.write_config("marge", tmp_path / "patched")
        text = (out / "network_criteria.yaml").read_text(encoding="utf-8")
        assert (
            "!ref 'project_criteria:pressure.service_min_m'" in text
            or "!ref project_criteria:pressure.service_min_m" in text
        )
        with profiles.profile_config("marge"):
            h = load_config("network_criteria")["hydraulics"]
            assert h["static_margin_pct"] == 10.0
            assert (
                h["pressure_min_service_m"]
                == load_config("project_criteria")["pressure"]["service_min_m"]
            )
    finally:
        cfgmod.clear_cache()
