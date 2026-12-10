"""HTTP routes of the projects (Studio). JSON in French; errors = list of French sentences.

GET  /api/projets                       projects + examples + profiles + vocabulary
POST /api/projets                       {name, maitre_ouvrage?, mission?, criteria_profile?}
POST /api/projets/exemples/{eid}        project from an example
GET  /api/projets/{pid}                 the project (values with origin and its French word)
POST /api/projets/{pid}/ouvrages/{oid}/calcul   run one ouvrage (synchronous in phase 1)
GET  /api/projets/{pid}/export          the .hydra file
POST /api/projets/import                body = the .hydra bytes
GET  /api/echange                       adapters of files (phase 5), missions
POST /api/projets/{pid}/importer/{key}?nom=   body = the file (values, prices, survey, network)
POST /api/projets/{pid}/exporter/{key}  files in outputs/_exports/<key>/
POST /api/projets/{pid}/dossier?mission=      zip of the mission in outputs/_dossier/
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.projet import examples, profiles
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


class NewProject(BaseModel):
    name: str
    maitre_ouvrage: str = "Autre"
    mission: str = "APS"
    criteria_profile: str | None = None


def project_json(p: Project) -> dict[str, Any]:
    out = p.to_yaml()
    out["values"] = [
        {"path": path, "value": v.value, "unit": v.unit, "origin": v.origin, "label": v.label,
         "source": v.source, "to_confirm": v.to_confirm, "accepted": v.accepted}
        for path, v in p.values()
    ]  # fmt: skip
    out["pending"] = p.pending()
    return out


def register(app: FastAPI, repo: ProjectRepository) -> None:
    def fail(exc: ProjectError, status: int = 422) -> HTTPException:
        return HTTPException(status, exc.errors)

    @app.get("/api/projets")
    def list_projects() -> JSONResponse:
        cfg = load_config("projects")
        projects, broken = [], []
        for pid in repo.ids():
            try:
                p = repo.load(pid)
            except ProjectError as exc:
                broken.append({"id": pid, "errors": exc.errors})
                continue
            projects.append({"id": p.id, "name": p.name, "mission": p.mission,
                             "maitre_ouvrage": p.maitre_ouvrage, "example": p.example,
                             "ouvrages": len(p.ouvrages)})  # fmt: skip
        exs = [{"id": k, "title": v["title"]} for k, v in examples.catalogue().items()]
        profs = [{"id": n, "name": profiles.load(n)["name"]} for n in profiles.names()]
        return JSONResponse({
            "projects": projects, "broken": broken, "examples": exs, "profiles": profs,
            "missions": cfg["missions"], "maitres_ouvrage": cfg["maitres_ouvrage"],
            "kinds": {k: v["label"] for k, v in cfg["ouvrage_kinds"].items()},
        })  # fmt: skip

    @app.post("/api/projets")
    def create_project(body: NewProject) -> JSONResponse:
        fields: dict[str, Any] = {"maitre_ouvrage": body.maitre_ouvrage, "mission": body.mission}
        if body.criteria_profile:
            try:
                profiles.load(body.criteria_profile)
            except KeyError as exc:
                raise HTTPException(422, [str(exc.args[0])]) from None
            fields["criteria_profile"] = body.criteria_profile
        try:
            p = repo.create(body.name, **fields)
        except ProjectError as exc:
            raise fail(exc) from None
        return JSONResponse(project_json(p), status_code=201)

    @app.post("/api/projets/exemples/{eid}")
    def from_example(eid: str) -> JSONResponse:
        try:
            p = examples.materialise(eid, repo)
        except ProjectError as exc:
            raise fail(exc, 404) from None
        return JSONResponse(project_json(p), status_code=201)

    @app.post("/api/projets/import")
    async def import_project(request: Request) -> JSONResponse:
        data = await request.body()
        limit = load_config("projects")["archive"]["max_total_mb"] * 1024 * 1024
        if not data or len(data) > limit:
            raise HTTPException(422, ["fichier .hydra vide ou trop gros"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "import.hydra"
            path.write_bytes(data)
            try:
                p = repo.import_archive(path)
            except ProjectError as exc:
                raise fail(exc) from None
        return JSONResponse(project_json(p), status_code=201)

    @app.get("/api/projets/{pid}")
    def get_project(pid: str) -> JSONResponse:
        try:
            p = repo.load(pid)
        except ProjectError as exc:
            raise fail(exc, 404) from None
        out = project_json(p)
        out["file_problems"] = repo.check_files(p)
        return JSONResponse(out)

    @app.post("/api/projets/{pid}/ouvrages/{oid}/calcul")
    def run(pid: str, oid: str) -> JSONResponse:
        from hydra_etudes.projet.ouvrages import run_ouvrage

        try:
            s = run_ouvrage(repo, pid, oid)
        except ProjectError as exc:
            raise fail(exc) from None
        except KeyError as exc:
            raise HTTPException(404, [str(exc.args[0])]) from None
        return JSONResponse(s.to_json())

    @app.get("/api/projets/{pid}/export")
    def export(pid: str) -> FileResponse:
        if not repo.exists(pid):
            raise HTTPException(404, [f"projet {pid!r} introuvable"])
        tmp = Path(tempfile.mkdtemp(prefix="hydra-export-"))
        try:
            path = repo.export_archive(pid, tmp)
        except ProjectError as exc:
            raise fail(exc) from None
        return FileResponse(path, filename=path.name, media_type="application/zip")


# --------------------------------------------------------------------------- workflow (phase 2)
class ValueEdit(BaseModel):
    path: str
    item: Any = None  # plain value or {value, unit, origin, source}; None with action
    action: str = "set"  # set | accept | remove


class NewOuvrage(BaseModel):
    kind: str
    name: str
    type: str | None = None  # kind « reservoir »: type of config/catalogue.yaml


def register_workflow(app: FastAPI, repo: ProjectRepository) -> None:
    from hydra_etudes.projet import workflow as wf

    def load(pid: str) -> Project:
        try:
            return repo.load(pid)
        except ProjectError as exc:
            raise HTTPException(404, exc.errors) from None

    def saved(p: Project) -> JSONResponse:
        try:
            repo.save(p)
        except ProjectError as exc:
            raise HTTPException(422, exc.errors) from None
        return state(p)

    def state(p: Project) -> JSONResponse:
        out = project_json(p)
        out["file_problems"] = repo.check_files(p)
        out["steps"] = wf.statuses(repo, p)
        out["runs"] = {o.id: wf.last_run(repo, p, o.id) for o in p.ouvrages}
        out["besoins"] = [path for path, _ in wf.besoins_values(p)]
        out["outputs"] = wf.output_files(repo, p)
        return JSONResponse(out)

    def guard(fn: Any) -> Any:
        try:
            return fn()
        except ProjectError as exc:
            raise HTTPException(422, exc.errors) from None

    @app.get("/api/workflow")
    def workflow_config() -> JSONResponse:
        c = wf.cfg()
        pc = load_config("projects")
        form = []
        for f in c["identity_form"]:
            f = dict(f)
            src = f.pop("choices_from", None)
            if src == "profiles":
                f["choices"] = {n: profiles.load(n)["name"] for n in profiles.names()}
            elif src:
                v = load_config(src.split(":")[0])[src.split(":")[1]]
                f["choices"] = v if isinstance(v, dict) else {x: x for x in v}
            form.append(f)
        kinds = {k: v["label"] for k, v in pc["ouvrage_kinds"].items()}
        origins = {k: v["label"] for k, v in pc["origins"].items()}
        from hydra_etudes.catalogue import catalogue_json

        return JSONResponse({"steps": c["steps"], "identity_form": form, "kinds": kinds,
                             "origins": origins, "outputs": c["outputs"],
                             "missions": pc["missions"], "viewer3d": c["viewer3d"],
                             "catalogue": catalogue_json()})  # fmt: skip

    @app.get("/api/projets/{pid}/etat")
    def get_state(pid: str) -> JSONResponse:
        return state(load(pid))

    @app.put("/api/projets/{pid}")
    def put_identity(pid: str, body: dict[str, Any]) -> JSONResponse:
        p = load(pid)
        return saved(guard(lambda: wf.update_identity(p, body)))

    @app.post("/api/projets/{pid}/valeurs")
    def post_value(pid: str, body: ValueEdit) -> JSONResponse:
        p = load(pid)
        if body.action == "accept":
            return saved(guard(lambda: wf.accept(p, body.path)))
        if body.action == "remove":
            return saved(guard(lambda: wf.remove_value(p, body.path)))
        if body.action != "set":
            raise HTTPException(422, [f"action {body.action!r} inconnue (set, accept, remove)"])
        return saved(guard(lambda: wf.set_value(p, body.path, body.item)))

    @app.post("/api/projets/{pid}/ouvrages")
    def post_ouvrage(pid: str, body: NewOuvrage) -> JSONResponse:
        p = load(pid)
        if body.kind == "reservoir":
            if not body.type:
                raise HTTPException(422, ["choisir le type de réservoir"])
            return saved(guard(lambda: wf.add_reservoir(p, body.type, body.name)[0]))
        return saved(guard(lambda: wf.add_ouvrage(p, body.kind, body.name)))

    @app.post("/api/projets/{pid}/ouvrages/{oid}/fichiers")
    async def post_file(pid: str, oid: str, nom: str, request: Request) -> JSONResponse:
        p = load(pid)
        data = await request.body()
        if not data:
            raise HTTPException(422, ["fichier vide"])
        try:
            p.ouvrage(oid)
        except KeyError as exc:
            raise HTTPException(404, [str(exc.args[0])]) from None
        return saved(guard(lambda: wf.attach_file(repo, p, oid, nom, data)))

    @app.get("/api/projets/{pid}/ouvrages/{oid}/note")
    def get_note(pid: str, oid: str) -> FileResponse:
        """The 12-chapter note of the last run, as data (note.json): the screen of step Note."""
        from hydra_etudes.note import cfg as note_cfg

        p = load(pid)
        try:
            p.ouvrage(oid)
        except KeyError as exc:
            raise HTTPException(404, [str(exc.args[0])]) from None
        f = repo.outputs(pid) / oid / note_cfg()["json_file"]
        if not f.is_file():
            raise HTTPException(404, [f"ouvrage {oid!r} : pas encore de note, lancer le calcul"])
        return FileResponse(f, media_type="application/json")

    @app.get("/api/projets/{pid}/ouvrages/{oid}/scene")
    def get_scene(pid: str, oid: str) -> FileResponse:
        """3D scene of the last run (scene.json): the viewer of step « Plans et 3D »."""
        from hydra_etudes.scene3d import cfg as scene_cfg

        p = load(pid)
        try:
            p.ouvrage(oid)
        except KeyError as exc:
            raise HTTPException(404, [str(exc.args[0])]) from None
        f = repo.outputs(pid) / oid / scene_cfg()["files"]["json"]
        if not f.is_file():
            raise HTTPException(404, [f"ouvrage {oid!r} : pas de vue 3D, lancer le calcul"])
        return FileResponse(f, media_type="application/json")

    @app.post("/api/projets/{pid}/ouvrages/{oid}/note/pdf")
    def post_note_pdf(pid: str, oid: str) -> JSONResponse:
        from hydra_etudes.projet.ouvrages import note_pdf

        p = load(pid)
        try:
            p.ouvrage(oid)
        except KeyError as exc:
            raise HTTPException(404, [str(exc.args[0])]) from None
        f = guard(lambda: note_pdf(repo, pid, oid))
        return JSONResponse({"path": f.relative_to(repo.outputs(pid)).as_posix()})

    # ---------------------------------------------------------------- exchange (phase 5)
    @app.get("/api/echange")
    def exchange_config() -> JSONResponse:
        from hydra_etudes.echange import adapters_json
        from hydra_etudes.echange.base import cfg as ex_cfg

        missions = load_config("projects")["missions"]
        dossier_missions = list(ex_cfg()["dossier"]["missions"])
        return JSONResponse({"adapters": adapters_json(), "missions": missions,
                             "dossier_missions": dossier_missions})  # fmt: skip

    @app.post("/api/projets/{pid}/importer/{key}")
    async def post_import(pid: str, key: str, nom: str, request: Request,
                          ouvrage_nom: str | None = None) -> JSONResponse:  # fmt: skip
        from hydra_etudes.echange import import_file

        load(pid)
        data = await request.body()
        if not data:
            raise HTTPException(422, ["fichier vide"])
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / (Path(nom).name or "fichier")
            f.write_bytes(data)
            rep = guard(lambda: import_file(repo, pid, key, f, name=nom, ouvrage_name=ouvrage_nom))
        out = json.loads(state(repo.load(pid)).body)
        out["import"] = rep.to_json()
        return JSONResponse(out)

    @app.post("/api/projets/{pid}/exporter/{key}")
    def post_export(pid: str, key: str, ouvrage: str | None = None,
                    formats: str | None = None) -> JSONResponse:  # fmt: skip
        from hydra_etudes.echange import export_files

        load(pid)
        opts: dict[str, Any] = {}
        if ouvrage:
            opts["ouvrage"] = ouvrage
        if formats:
            opts["formats"] = [f.strip() for f in formats.split(",") if f.strip()]
        files = guard(lambda: export_files(repo, pid, key, **opts))
        root = repo.outputs(pid)
        return JSONResponse({"files": [f.relative_to(root).as_posix() for f in files]})

    @app.post("/api/projets/{pid}/dossier")
    def post_dossier(pid: str, mission: str | None = None) -> JSONResponse:
        from hydra_etudes.echange import dossier

        load(pid)
        f = guard(lambda: dossier.build(repo, pid, mission))
        return JSONResponse({"path": f.relative_to(repo.outputs(pid)).as_posix()})

    @app.get("/api/projets/{pid}/sorties/{path:path}")
    def get_output(pid: str, path: str) -> FileResponse:
        load(pid)
        root = repo.outputs(pid).resolve()
        f = (root / path).resolve()
        if root not in f.parents or not f.is_file():
            raise HTTPException(404, [f"fichier {path!r} introuvable"])
        return FileResponse(f, filename=f.name)
