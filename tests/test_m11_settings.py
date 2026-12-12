"""M11 on any project (plan phase 3b): a study absent from config/etude_aep.yaml `projects`
carries the same block in <data folder>/etude.yaml.

Hand check: the Chaâmba files copied under another name with the config block as etude.yaml give
exactly the steps (ids and values) and failed checks of the Chaâmba run.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import settings as st
from hydra_etudes.m11_etude_aep.outputs import run_outputs
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.ouvrages import run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

ROOT = Path(__file__).resolve().parents[1]
CHAAMBA = ROOT / "data" / "real" / "chaamba"


def _copy(tmp: Path, name: str, with_settings: bool = True) -> Path:
    d = tmp / name
    shutil.copytree(CHAAMBA, d)
    if with_settings:
        block = load_config("etude_aep")["projects"]["chaamba"]
        (d / st.STUDY_FILE).write_text(
            yaml.safe_dump({"etude_aep": block}, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
    return d


def test_same_study_under_another_name(tmp_path: Path):
    d = _copy(tmp_path, "autre-village")
    a = run_outputs(d / "project.yaml", tmp_path / "a")
    b = run_outputs(CHAAMBA / "project.yaml", tmp_path / "b")
    va = {s.id: s.value for s in a.bundle.trace.steps}
    vb = {s.id: s.value for s in b.bundle.trace.steps}
    assert va == vb
    assert "autre-village" in str(a.folder)


def test_unknown_study_without_its_file(tmp_path: Path):
    d = _copy(tmp_path, "sans-fichier", with_settings=False)
    with pytest.raises(KeyError):
        run_outputs(d / "project.yaml", tmp_path / "o")


def test_incomplete_study_file_is_refused(tmp_path: Path):
    d = tmp_path / "incomplet"
    d.mkdir()
    (d / st.STUDY_FILE).write_text(yaml.safe_dump({"etude_aep": {"title": "x"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="manquante"):
        st.register("incomplet", d)
    assert st.register("../evil", d) is False


def test_project_runner_reads_the_study_file(tmp_path: Path):
    repo = ProjectRepository(tmp_path / "projects")
    p = repo.create("Village")
    p = wf.add_ouvrage(p, "etude_aep", "Réseau", oid="reseau")
    src = _copy(tmp_path, "src")
    for f in sorted(src.iterdir()):
        p = wf.attach_file(repo, p, "reseau", f.name, f.read_bytes())
    repo.save(p)
    s = run_ouvrage(repo, p.id, "reseau")
    assert s.n_checks and len(s.failed) == 16
    # without the study file: a French message, no crash
    p = repo.create("Village 2")
    p = wf.add_ouvrage(p, "etude_aep", "Réseau", oid="reseau2")
    for f in sorted(src.iterdir()):
        if f.name != st.STUDY_FILE:
            p = wf.attach_file(repo, p, "reseau2", f.name, f.read_bytes())
    repo.save(p)
    with pytest.raises(ProjectError, match="etude.yaml"):
        run_ouvrage(repo, p.id, "reseau2")
