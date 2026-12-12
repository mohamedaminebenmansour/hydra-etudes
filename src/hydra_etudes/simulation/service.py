"""Scenarios of a project: files, run of base and scenario, comparison (docs/spec_simulation.md §3).

Layout: <project>/simulation/<sid>.yaml (the scenario) and <project>/simulation/<sid>/ (the run:
two project copies `base` and `scenario`, comparaison.json, comparaison.docx). The project itself
is never changed. Both copies run through projet.ouvrages.run_ouvrage: same criteria profile,
same runner, same note de calcul and 3D as a normal run.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from hydra_etudes.config import load_config
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.simulation.compare import Comparaison, compare
from hydra_etudes.simulation.model import Scenario, apply, check


def cfg() -> dict[str, Any]:
    return load_config("simulation")


def folder(repo: ProjectRepository, pid: str) -> Path:
    return repo.folder(pid) / cfg()["folder"]


def _path(repo: ProjectRepository, pid: str, sid: str) -> Path:
    return folder(repo, pid) / f"{sid}.yaml"


# --------------------------------------------------------------------------- scenario files
def read(path: Path) -> Scenario:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Scenario(**(raw or {}))
    except yaml.YAMLError as exc:
        raise ProjectError(f"{path.name} illisible : {exc}") from None
    except ValidationError as exc:
        raise ProjectError([f"{'.'.join(str(x) for x in e['loc'])} : {e['msg']}"
                            for e in exc.errors()]) from None  # fmt: skip


def lister(repo: ProjectRepository, pid: str) -> list[Scenario]:
    repo.load(pid)
    d = folder(repo, pid)
    return [read(p) for p in sorted(d.glob("*.yaml"))] if d.is_dir() else []


def charger(repo: ProjectRepository, pid: str, sid: str) -> Scenario:
    path = _path(repo, pid, sid)
    if not path.is_file():
        raise ProjectError(f"scénario {sid!r} introuvable dans le projet {pid!r}")
    return read(path)


def enregistrer(repo: ProjectRepository, pid: str, s: Scenario, *, remplacer: bool = False) -> Path:
    """Write simulation/<sid>.yaml after `check` against the project (French errors)."""
    p = repo.load(pid)
    errors = check(p, s)
    if errors:
        raise ProjectError(errors)
    path = _path(repo, pid, s.id)
    if path.exists() and not remplacer:
        raise ProjectError(f"le scénario {s.id!r} existe déjà")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(s.to_yaml(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    run_dir = path.with_suffix("")
    if run_dir.is_dir():  # old results do not belong to the new definition
        shutil.rmtree(run_dir)
    return path


def supprimer(repo: ProjectRepository, pid: str, sid: str) -> None:
    path = _path(repo, pid, sid)
    if not path.is_file():
        raise ProjectError(f"scénario {sid!r} introuvable")
    path.unlink()
    shutil.rmtree(path.with_suffix(""), ignore_errors=True)


# --------------------------------------------------------------------------- run
@dataclass
class Resultat:
    scenario: Scenario
    comparaison: Comparaison
    dossier: Path
    files: dict[str, Path] = field(default_factory=dict)
    runtime_s: dict[str, float] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)  # base / scenario -> note, relative to the run folder


def _copy(repo: ProjectRepository, p: Project, run_repo: ProjectRepository, new_id: str,
          name: str) -> None:  # fmt: skip
    q = p.model_copy(update={"id": new_id, "name": name})
    dst = run_repo.folder(new_id)
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(repo.inputs(p.id), run_repo.inputs(new_id))
    run_repo.save(q)


def calculer(repo: ProjectRepository, pid: str, sid: str) -> Resultat:
    """Run base and scenario of `sid`, compare, write comparaison.json / .docx."""
    from hydra_etudes.projet.ouvrages import run_ouvrage
    from hydra_etudes.projet.workflow import inputs_hash
    from hydra_etudes.simulation.note import write_docx

    c = cfg()
    s = charger(repo, pid, sid)
    p = repo.load(pid)
    q = apply(p, s)  # raises with the French errors
    run_dir = _path(repo, pid, sid).with_suffix("")
    run_dir.mkdir(parents=True, exist_ok=True)
    run_repo = ProjectRepository(run_dir)
    ids = c["run_ids"]
    _copy(repo, p, run_repo, ids["base"], f"{p.name} – {c['texts']['base']}")
    _copy(repo, q, run_repo, ids["scenario"], f"{p.name} – {c['texts']['scenario']} : {s.titre}")
    runs, times = {}, {}
    for key in ("base", "scenario"):
        t0 = time.perf_counter()
        runs[key] = run_ouvrage(run_repo, ids[key], s.ouvrage)
        times[key] = round(time.perf_counter() - t0, 2)
    if runs["base"].steps is None or runs["scenario"].steps is None:
        raise ProjectError(f"ouvrage {s.ouvrage!r} : ce type de calcul ne garde pas de trace, "
                           "pas de comparaison possible")  # fmt: skip
    comp = compare(runs["base"].steps, runs["scenario"].steps)
    notes = {k: (run_repo.outputs(ids[k]) / s.ouvrage / r.note).relative_to(run_dir).as_posix()
             for k, r in runs.items() if r.note}  # fmt: skip
    res = Resultat(s, comp, run_dir, runtime_s=times, notes=notes)
    base_vals = {ch.cible: _value(p, ch.cible) for ch in s.changements}
    res.files["docx"] = write_docx(res, base_vals, p, run_dir / c["files"]["docx"])
    res.files["json"] = run_dir / c["files"]["json"]  # last: its presence means « calculé »
    out = to_json(res, base_vals) | {"inputs_hash": inputs_hash(p, s.ouvrage)}
    res.files["json"].write_text(json.dumps(out, ensure_ascii=False, default=str),
                                 encoding="utf-8")  # fmt: skip
    return res


def _value(p: Project, path: str) -> dict[str, Any]:
    from hydra_etudes.projet.workflow import get_value

    v = get_value(p, path)
    return {"value": v.value, "unit": v.unit, "origin": v.origin, "label": v.label, "source": v.source}


def to_json(res: Resultat, base_vals: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s = res.scenario
    return {
        "scenario": s.to_yaml(),
        "changements": [
            {"cible": ch.cible, "base": base_vals[ch.cible],
             "scenario": {"value": ch.valeur.value, "unit": ch.valeur.unit, "origin": ch.valeur.origin,
                          "label": ch.valeur.label, "source": ch.valeur.source}}
            for ch in s.changements
        ],
        "comparaison": res.comparaison.to_json(),
        "chapitres": {str(k): v["title"] for k, v in load_config("note_template")["chapters"].items()},
        "runtime_s": res.runtime_s,
        "notes": res.notes,
        "fichier_docx": res.files["docx"].name if "docx" in res.files else "",
    }  # fmt: skip


def resultat_json(repo: ProjectRepository, pid: str, sid: str) -> dict[str, Any] | None:
    """The last comparison of `sid` (None when not run since its last definition); `perime` = the
    project changed after the run, the base of the comparison is no longer the project."""
    from hydra_etudes.projet.workflow import inputs_hash

    s = charger(repo, pid, sid)
    path = _path(repo, pid, sid).with_suffix("") / cfg()["files"]["json"]
    if not path.is_file():
        return None
    r = json.loads(path.read_text(encoding="utf-8"))
    p = repo.load(pid)
    known = any(o.id == s.ouvrage for o in p.ouvrages)
    r["perime"] = not known or r.get("inputs_hash") != inputs_hash(p, s.ouvrage)
    return r
