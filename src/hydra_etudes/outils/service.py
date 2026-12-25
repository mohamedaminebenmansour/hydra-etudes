"""Run a connected tool, alone or on an ouvrage of a project, and keep its result."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.outils import mnt, portance, qualite, transitoire  # noqa: F401 - fill the registry
from hydra_etudes.outils.base import OUTILS, Entree, Outil, OutilError, Resultat, check_values
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

INSTALL = "pip install -e .[outils]"


def outil(tid: str) -> Outil:
    if tid not in OUTILS:
        raise OutilError(f"outil {tid!r} inconnu ({', '.join(OUTILS)})")
    if not OUTILS[tid].version():
        raise OutilError(f"{OUTILS[tid].conf['package']} n'est pas installé : {INSTALL}")
    return OUTILS[tid]


def liste() -> dict[str, Any]:
    """Connected tools (installed or not) and the catalogue of the tools looked at."""
    c = load_config("outils")
    tools = []
    for tid in c["outils"]:  # order of the config
        t = OUTILS[tid]
        keep = ("label", "question", "licence", "url", "kinds", "fichier_requis", "fields")
        tools.append({"id": tid, "version": t.version(), "note": t.settings.get("note", ""),
                      **{k: t.conf[k] for k in keep}})  # fmt: skip
    return {"outils": tools, "catalogue": c["catalogue"], "domaines": c["domaines"],
            "decisions": c["decisions"], "date": c["meta"]["date"],
            "installer": INSTALL}  # fmt: skip


def _note(r: Resultat, folder: Path) -> Path:
    from hydra_etudes.note import write_note
    from hydra_etudes.note.sources import from_steps

    files = write_note(from_steps(r.titre, r.outil, r.steps), folder)
    files["json"].unlink()
    return files["note"].replace(folder / f"note_{r.outil}.docx")


def ecrire(r: Resultat, folder: Path, entree: Mapping[str, Any], **more: str) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    note = _note(r, folder)
    data = {**r.to_json(), "valeurs": dict(entree), "note": note.name, **more}
    text = json.dumps(data, ensure_ascii=False, indent=1, default=str)
    (folder / load_config("outils")["result_file"]).write_text(text, encoding="utf-8")
    return json.loads(text)


def lancer(tid: str, values: Mapping[str, Any], file: Path | None = None) -> Resultat:
    """One tool on typed values and an optional file, without a project."""
    t = outil(tid)
    if file is not None and not file.is_file():
        raise OutilError(f"Fichier introuvable : {file}")
    if file is not None and file.suffix.lower() not in t.conf["suffixes"]:
        wanted = ", ".join(t.conf["suffixes"]) or "aucun fichier"
        raise OutilError(f"{file.name} : format non lu par cet outil ({wanted})")
    return t.run(Entree(values=check_values(t, values), file=file))


def lancer_projet(repo: ProjectRepository, pid: str, oid: str, tid: str,
                  values: Mapping[str, Any]) -> dict[str, Any]:  # fmt: skip
    """One tool on an ouvrage: its file, its values, the criteria profile of the project. The
    result goes to outputs/<ouvrage>/outils/<tool>/."""
    from hydra_etudes.projet import profiles
    from hydra_etudes.projet.ouvrages import pipe_override
    from hydra_etudes.projet.workflow import inputs_hash

    t = outil(tid)
    p = repo.load(pid)
    o = p.ouvrage(oid)
    if o.kind not in t.conf["kinds"]:
        raise OutilError(f"{t.conf['label']} ne s'applique pas à l'ouvrage « {o.name or oid} »")
    pending = [x for x in p.pending() if x.startswith((f"{oid}.", "data."))]
    if pending:
        raise OutilError([f"{x} : proposé par l'IA, à valider avant le calcul" for x in pending])
    problems = repo.check_files(p)
    if problems:
        raise ProjectError(problems)
    file = next((repo.inputs(pid) / f for f in o.inputs
                 if Path(f).suffix.lower() in t.conf["suffixes"]), None)  # fmt: skip
    override = pipe_override(o) if o.kind == "conduite_profil" else {}
    with profiles.profile_config(p.criteria_profile):
        e = Entree(values=check_values(t, values), file=file, override=override,
                   ouvrage={k: v.value for k, v in o.data.items()})  # fmt: skip
        r = t.run(e)
        return ecrire(r, dossier(repo, pid, oid, tid), values, inputs_hash=inputs_hash(p, oid))


def dossier(repo: ProjectRepository, pid: str, oid: str, tid: str) -> Path:
    return repo.outputs(pid) / oid / load_config("outils")["folder"] / tid


def resultats(repo: ProjectRepository, pid: str) -> list[dict[str, Any]]:
    """Last result of every tool on every ouvrage, with the path of its note; `perime` when the
    ouvrage changed after it."""
    from hydra_etudes.projet.workflow import inputs_hash

    out = []
    p = repo.load(pid)
    for o in p.ouvrages:
        for tid in OUTILS:
            d = dossier(repo, pid, o.id, tid)
            f = d / load_config("outils")["result_file"]
            if f.is_file():
                r = json.loads(f.read_text(encoding="utf-8"))
                rel = (d / r["note"]).relative_to(repo.outputs(pid)).as_posix()
                out.append({**r, "ouvrage": o.id, "note_path": rel,
                            "perime": r.get("inputs_hash") != inputs_hash(p, o.id)})  # fmt: skip
    return out
