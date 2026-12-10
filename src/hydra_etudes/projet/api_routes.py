"""HTTP routes of the projects (Studio). JSON in French; errors = list of French sentences.

GET  /api/projets                       projects + examples + profiles + vocabulary
POST /api/projets                       {name, maitre_ouvrage?, mission?, criteria_profile?}
POST /api/projets/exemples/{eid}        project from an example
GET  /api/projets/{pid}                 the project (values with origin and its French word)
POST /api/projets/{pid}/ouvrages/{oid}/calcul   run one ouvrage (synchronous in phase 1)
GET  /api/projets/{pid}/export          the .hydra file
POST /api/projets/import                body = the .hydra bytes
"""

from __future__ import annotations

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
