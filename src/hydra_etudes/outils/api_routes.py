"""HTTP routes of the free tools (Studio step « Outils libres », docs/spec_outils.md §5).

GET  /api/outils                          connected tools, form fields, catalogue
POST /api/outils/{tool}                   run on typed values only: {"valeurs": {...}}
GET  /api/projets/{pid}/outils            last results on the ouvrages of the project
POST /api/projets/{pid}/outils/{tool}     run on an ouvrage: {"ouvrage": "...", "valeurs": {...}}
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from hydra_etudes.outils import service
from hydra_etudes.outils.base import OutilError
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


class Demande(BaseModel):
    ouvrage: str = ""
    valeurs: dict[str, Any] = {}


def register(app: FastAPI, repo: ProjectRepository) -> None:
    def guard(fn: Callable[[], Any]) -> JSONResponse:
        try:
            return JSONResponse(fn())
        except (OutilError, ProjectError) as exc:
            raise HTTPException(422, exc.errors) from None

    def load(pid: str) -> None:
        try:
            repo.load(pid)
        except ProjectError as exc:
            raise HTTPException(404, exc.errors) from None

    @app.get("/api/outils")
    def get_outils() -> JSONResponse:
        return JSONResponse(service.liste())

    @app.post("/api/outils/{tid}")
    def post_outil(tid: str, body: Demande) -> JSONResponse:
        return guard(lambda: service.lancer(tid, body.valeurs).to_json())

    @app.get("/api/projets/{pid}/outils")
    def get_resultats(pid: str) -> JSONResponse:
        load(pid)
        return guard(lambda: service.resultats(repo, pid))

    @app.post("/api/projets/{pid}/outils/{tid}")
    def post_projet(pid: str, tid: str, body: Demande) -> JSONResponse:
        load(pid)
        return guard(lambda: service.lancer_projet(repo, pid, body.ouvrage, tid, body.valeurs))
