"""HTTP routes of the scénarios « et si… » (Studio step « Scénarios », docs/spec_simulation.md §6).

GET    /api/projets/{pid}/simulation                 scenarios, last results, values that can change
POST   /api/projets/{pid}/simulation?remplacer=      one scenario (JSON), checked against the project
GET    /api/projets/{pid}/simulation/{sid}           the scenario and its last comparison
POST   /api/projets/{pid}/simulation/{sid}/calcul    run base + scenario, comparison
DELETE /api/projets/{pid}/simulation/{sid}
GET    /api/projets/{pid}/simulation/{sid}/fichier/{path}   a file of the run (notes, comparaison)
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from hydra_etudes.projet.repository import ProjectError, ProjectRepository
from hydra_etudes.simulation import service
from hydra_etudes.simulation.model import Scenario


def _messages(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"{'.'.join(map(str, e['loc']))} : {e['msg']}" for e in exc.errors()]
    if isinstance(exc, ProjectError):
        return exc.errors
    return [str(exc).strip("'\"")]


def register(app: FastAPI, repo: ProjectRepository) -> None:
    def guard(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (ValueError, KeyError, ValidationError, ProjectError) as exc:
            raise HTTPException(422, _messages(exc)) from None

    def load(pid: str) -> None:
        try:
            repo.load(pid)
        except ProjectError as exc:
            raise HTTPException(404, exc.errors) from None

    @app.get("/api/projets/{pid}/simulation")
    def get_all(pid: str) -> JSONResponse:
        load(pid)
        p = repo.load(pid)
        items = []
        for s in guard(lambda: service.lister(repo, pid)):
            r = service.resultat_json(repo, pid, s.id)
            items.append({"scenario": s.to_yaml(), "calcule": r is not None,
                          "resume": None if r is None else {k: v for k, v in r["comparaison"].items() if k != "lignes"}})  # fmt: skip
        values = {o.id: [{"path": f"{o.id}.{k}", "key": k, "value": v.value, "unit": v.unit,
                          "label": v.label, "source": v.source} for k, v in o.data.items()]
                  for o in p.ouvrages}  # fmt: skip
        return JSONResponse({"scenarios": items, "ouvrages": [{"id": o.id, "name": o.name, "kind": o.kind}
                                                               for o in p.ouvrages], "valeurs": values})  # fmt: skip

    @app.post("/api/projets/{pid}/simulation")
    def post_one(pid: str, body: dict[str, Any], remplacer: bool = False) -> JSONResponse:
        load(pid)
        s = guard(lambda: Scenario(**body))
        guard(lambda: service.enregistrer(repo, pid, s, remplacer=remplacer))
        return JSONResponse({"scenario": s.to_yaml()})

    @app.get("/api/projets/{pid}/simulation/{sid}")
    def get_one(pid: str, sid: str) -> JSONResponse:
        load(pid)
        s = guard(lambda: service.charger(repo, pid, sid))
        return JSONResponse({"scenario": s.to_yaml(), "resultat": service.resultat_json(repo, pid, sid)})

    @app.post("/api/projets/{pid}/simulation/{sid}/calcul")
    def run(pid: str, sid: str) -> JSONResponse:
        load(pid)
        guard(lambda: service.calculer(repo, pid, sid))
        return JSONResponse({"scenario": service.charger(repo, pid, sid).to_yaml(),
                             "resultat": service.resultat_json(repo, pid, sid)})  # fmt: skip

    @app.delete("/api/projets/{pid}/simulation/{sid}")
    def delete(pid: str, sid: str) -> JSONResponse:
        load(pid)
        guard(lambda: service.supprimer(repo, pid, sid))
        return JSONResponse({"ok": True})

    @app.get("/api/projets/{pid}/simulation/{sid}/fichier/{path:path}")
    def get_file(pid: str, sid: str, path: str) -> FileResponse:
        load(pid)
        root = (service.folder(repo, pid) / sid).resolve()
        f = (root / path).resolve()
        if root not in f.parents or not f.is_file():
            raise HTTPException(404, [f"fichier {path!r} introuvable"])
        return FileResponse(f, filename=f.name)
