"""Workflow of a project: the steps of config/workflow.yaml, their status, and the edits the
Studio makes (identity, values, acceptance of an AI proposal, ouvrages, files).

Status of a step (ok / warning / error / pending / none) from the project file and the run.json
of each ouvrage. A run is « à revoir » (warning) when the ouvrage's inputs changed after it: each
run.json keeps `inputs_hash` = hash of the ouvrage, its files and the criteria profile.
No engineering here.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.projet import profiles
from hydra_etudes.projet.model import Ouvrage, Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.projet.sourced import Sourced, as_sourced

IDENTITY_KEYS = ("name", "maitre_ouvrage", "mission", "gouvernorat", "delegation", "epsg",
                 "criteria_profile")  # fmt: skip


def cfg() -> dict[str, Any]:
    return load_config("workflow")


def inputs_hash(p: Project, oid: str) -> str:
    """Hash of what a run of ouvrage `oid` reads: its values, its files, the profile."""
    o = p.ouvrage(oid)
    files = {f.path: f.sha256 for f in p.files if f.path in o.inputs}
    blob = {
        "ouvrage": o.model_dump(mode="json"), "files": files, "profile": p.criteria_profile,
        "data": {b: {k: v.model_dump(mode="json") for k, v in blk.items()}
                 for b, blk in p.data.items()},
    }  # fmt: skip
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()[:16]


def last_run(repo: ProjectRepository, p: Project, oid: str) -> dict[str, Any] | None:
    path = repo.outputs(p.id) / oid / "run.json"
    if not path.is_file():
        return None
    run = json.loads(path.read_text(encoding="utf-8"))
    run["stale"] = run.get("inputs_hash") != inputs_hash(p, oid)
    return run


def output_files(
    repo: ProjectRepository, p: Project, suffixes: list[str] | None = None
) -> list[dict]:
    root = repo.outputs(p.id)
    if not root.is_dir():
        return []
    out = []
    for f in sorted(root.rglob("*")):
        if f.is_file() and f.name != "run.json" and (not suffixes or f.suffix.lower() in suffixes):
            rel = f.relative_to(root).as_posix()
            out.append({"path": rel, "ouvrage": rel.split("/", 1)[0], "name": f.name,
                        "size": f.stat().st_size})  # fmt: skip
    return out


def statuses(repo: ProjectRepository, p: Project) -> dict[str, dict[str, Any]]:
    """Step id -> {status, count, text} for the menu."""
    words = cfg()["status_words"]
    runs = {o.id: last_run(repo, p, o.id) for o in p.ouvrages}
    pend, conf = p.pending(), p.to_confirm()
    st: dict[str, tuple[str, str]] = {}
    st["projet"] = ("ok", "") if p.name else ("pending", "")
    # count = values still to accept (AI) or, when none, values to confirm (DEMO, defaults)
    st["donnees"] = ("warning", str(len(pend))) if pend else ("ok", str(len(conf)) if conf else "")
    besoins = besoins_values(p)
    st["besoins"] = ("ok", str(len(besoins))) if besoins else ("none", "")
    st["ouvrages"] = ("ok", str(len(p.ouvrages))) if p.ouvrages else ("pending", "0")
    done = [r for r in runs.values() if r]
    if not p.ouvrages or not done:
        st["calcul"] = ("pending", "")
    else:
        failed = sum(len(r["failed"]) for r in done)
        stale = any(r["stale"] for r in done) or len(done) < len(p.ouvrages)
        checks = sum(r["n_checks"] or 0 for r in done)
        status = "warning" if stale else ("error" if failed else "ok")
        st["calcul"] = (status, f"{checks - failed}/{checks}" if checks else "")
    for step in ("note", "plans", "dossier"):
        n = len(output_files(repo, p, cfg()["outputs"][step]))
        st[step] = ("ok", str(n)) if n else ("pending", "")
    st["paiements"] = _paiement_status(repo, p)
    st["simulation"] = _simulation_status(repo, p)
    st["outils"] = _outils_status(repo, p)
    return {k: {"status": s, "count": c, "text": words[s]} for k, (s, c) in st.items()}


def _outils_status(repo: ProjectRepository, p: Project) -> tuple[str, str]:
    """Free tools: optional step, so « none » until one is run; then the state of the results."""
    from hydra_etudes.outils import service

    try:
        done = service.resultats(repo, p.id)
    except (ValueError, KeyError, OSError):
        return ("error", "")
    if not done:
        return ("none", "")
    status = "warning" if any(r["perime"] for r in done) else "error" if any(r["failed"] for r in done) else "ok"
    return (status, str(len(done)))


def _simulation_status(repo: ProjectRepository, p: Project) -> tuple[str, str]:
    """Scenarios: number defined; warning when one is not computed since its last change."""
    from hydra_etudes.simulation import service

    try:
        items = service.lister(repo, p.id)
    except (ValueError, KeyError, FileNotFoundError):
        return ("error", "")
    if not items:
        return ("none", "")
    done = sum(1 for s in items if service.resultat_json(repo, p.id, s.id) is not None)
    return ("ok" if done == len(items) else "warning", str(len(items)))


def _paiement_status(repo: ProjectRepository, p: Project) -> tuple[str, str]:
    """Payments: number of décomptes; red when the last one has a failed check."""
    from hydra_etudes.paiement import service
    from hydra_etudes.paiement.store import MarcheStore

    s = MarcheStore(repo.folder(p.id) / "paiement")
    if not s.exists():
        return ("none", "")
    try:
        e = service.etat(s)
    except (ValueError, KeyError, FileNotFoundError):
        return ("error", "")
    if not e.decomptes:
        return ("pending", "0")
    return ("error" if e.decomptes[-1].failed else "ok", str(len(e.decomptes)))


def besoins_values(p: Project) -> list[tuple[str, Sourced]]:
    keys = set(cfg()["besoins_keys"])
    return [(path, v) for path, v in p.values() if path.rsplit(".", 1)[-1] in keys]


# --------------------------------------------------------------------------- edits
def update_identity(p: Project, fields: dict[str, Any]) -> Project:
    bad = sorted(set(fields) - set(IDENTITY_KEYS))
    if bad:
        raise ProjectError([f"champ {b!r} non modifiable ici" for b in bad])
    if "criteria_profile" in fields:
        try:
            profiles.load(fields["criteria_profile"])
        except KeyError as exc:
            raise ProjectError(str(exc.args[0])) from None
    return _valid({**p.model_dump(), **fields})


def _valid(raw: dict[str, Any]) -> Project:
    from pydantic import ValidationError

    from hydra_etudes.projet.repository import _errors

    try:
        return Project.model_validate(raw)
    except ValidationError as exc:
        raise ProjectError(_errors(exc)) from None


def _split(path: str) -> tuple[str, str, str]:
    """`data.<block>.<key>` -> ("data", block, key); `<ouvrage>.<key>` -> ("ouvrage", id, key)."""
    parts = path.split(".")
    if len(parts) == 3 and parts[0] == "data":
        return "data", parts[1], parts[2]
    if len(parts) == 2:
        return "ouvrage", parts[0], parts[1]
    raise ProjectError(f"chemin de valeur {path!r} : data.<bloc>.<clé> ou <ouvrage>.<clé>")


def set_value(p: Project, path: str, item: Any) -> Project:
    """Put a value (plain = typed by the user, or {value, unit, origin, source})."""
    try:
        v = as_sourced(item)
    except ValueError as exc:
        raise ProjectError(str(exc)) from None
    where, owner, key = _split(path)
    raw = p.model_dump()
    if where == "data":
        raw["data"].setdefault(owner, {})[key] = v.model_dump()
    else:
        o = next((o for o in raw["ouvrages"] if o["id"] == owner), None)
        if o is None:
            raise ProjectError(f"ouvrage {owner!r} absent du projet")
        o["data"][key] = v.model_dump()
    return _valid(raw)


def get_value(p: Project, path: str) -> Sourced:
    where, owner, key = _split(path)
    try:
        return p.data[owner][key] if where == "data" else p.ouvrage(owner).data[key]
    except KeyError:
        raise ProjectError(f"valeur {path!r} absente du projet") from None


def accept(p: Project, path: str) -> Project:
    return set_value(p, path, get_value(p, path).accept())


def remove_value(p: Project, path: str) -> Project:
    get_value(p, path)
    where, owner, key = _split(path)
    raw = p.model_dump()
    if where == "data":
        del raw["data"][owner][key]
        if not raw["data"][owner]:
            del raw["data"][owner]
    else:
        del next(o for o in raw["ouvrages"] if o["id"] == owner)["data"][key]
    return _valid(raw)


def add_ouvrage(p: Project, kind: str, name: str, oid: str | None = None) -> Project:
    from hydra_etudes.pipeline import slugify

    base = oid or slugify(name)[:40].strip("-") or kind.replace("_", "-")
    taken = {o.id for o in p.ouvrages}
    new, n = base, 2
    while new in taken:
        new, n = f"{base}-{n}", n + 1
    try:
        o = Ouvrage(id=new, kind=kind, name=name)
    except ValueError as exc:
        raise ProjectError(str(exc)) from None
    return _valid({**p.model_dump(), "ouvrages": [*p.model_dump()["ouvrages"], o.model_dump()]})


def add_reservoir(p: Project, type_key: str, name: str) -> tuple[Project, str]:
    """Add an ouvrage `reservoir` of a catalogue type, its form filled with the defaults.

    Every default is written with origin « default » (to confirm) so that the engineer sees and
    edits the whole form; `type` is the engineer's choice (origin user).
    """
    from hydra_etudes.catalogue import CatalogueError, form

    try:
        fields = form(type_key)
    except CatalogueError as exc:
        raise ProjectError(exc.errors) from None
    before = {o.id for o in p.ouvrages}
    p = add_ouvrage(p, "reservoir", name)
    oid = next(o.id for o in p.ouvrages if o.id not in before)
    p = set_value(p, f"{oid}.type", type_key)
    for f in fields:
        if f.default is not None:
            p = set_value(p, f"{oid}.{f.key}", {"value": f.default, "unit": f.unit,
                                                "origin": "default",
                                                "source": "config/catalogue.yaml"})  # fmt: skip
    return p, oid


def attach_file(repo: ProjectRepository, p: Project, oid: str, name: str, data: bytes) -> Project:
    """Store an uploaded file in inputs/<ouvrage>/<name> and list it among the ouvrage's inputs."""
    import tempfile

    p.ouvrage(oid)
    safe = Path(name).name
    if not safe or safe in (".", ".."):
        raise ProjectError("nom de fichier vide")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / safe
        src.write_bytes(data)
        p, added = repo.add_file(p, src, dest=f"{oid}/{safe}", source=safe)
    raw = p.model_dump()
    o = next(o for o in raw["ouvrages"] if o["id"] == oid)
    o["inputs"] = [*o["inputs"], *added]
    return _valid(raw)
