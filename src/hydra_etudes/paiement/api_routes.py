"""HTTP routes of the payments of a project (Studio step « Paiements », docs/spec_paiement.md §7).

GET    /api/projets/{pid}/paiement                     marché, parameters, attachements, décomptes
POST   /api/projets/{pid}/paiement/importer?nom=&id=&remplacer=   body = .xls / .xlsx workbook
POST   /api/projets/{pid}/paiement/verifier?nom=       body = workbook; nothing is saved
PUT    /api/projets/{pid}/paiement/marche              identity and parameters (JSON)
POST   /api/projets/{pid}/paiement/attachements        one attachement (JSON), added or replaced
DELETE /api/projets/{pid}/paiement/attachements/{n}    the last one only
POST   /api/projets/{pid}/paiement/classeur/{n}        workbook in outputs/_paiement/
POST   /api/projets/{pid}/paiement/dossier/{n}         zip in outputs/_paiement/
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from hydra_etudes.paiement import classeur, service
from hydra_etudes.paiement.calcul import decomptes
from hydra_etudes.paiement.model import Attachement, Marche
from hydra_etudes.paiement.store import MarcheStore
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

MAX_BYTES = 30 * 1024 * 1024


def _messages(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"{'.'.join(map(str, e['loc']))} : {e['msg']}" for e in exc.errors()]
    if isinstance(exc, ProjectError):
        return exc.errors
    return [str(exc).strip("'\"")]


def register(app: FastAPI, repo: ProjectRepository) -> None:
    def store(pid: str) -> MarcheStore:
        try:
            repo.load(pid)
        except ProjectError as exc:
            raise HTTPException(404, exc.errors) from None
        return MarcheStore(repo.folder(pid) / "paiement")

    def guard(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (ValueError, KeyError, FileExistsError, FileNotFoundError, ValidationError,
                ProjectError) as exc:  # fmt: skip
            raise HTTPException(422, _messages(exc)) from None

    def state(s: MarcheStore, **extra: Any) -> JSONResponse:
        if not s.exists():
            return JSONResponse({"marche": None, **extra})
        return JSONResponse({**guard(lambda: service.etat(s)).to_json(), **extra})

    async def upload(request: Request, nom: str) -> Path:
        body = await request.body()
        if not body or len(body) > MAX_BYTES:
            raise HTTPException(422, ["fichier vide ou trop gros (30 Mo au plus)"])
        suffix = Path(nom).suffix.lower()
        if suffix not in (".xls", ".xlsx", ".xlsm"):
            raise HTTPException(422, [f"{nom} : classeur .xls ou .xlsx attendu"])
        tmp = Path(tempfile.mkdtemp(prefix="hydra-paiement-"))
        f = tmp / f"classeur{suffix}"
        f.write_bytes(body)
        return f

    @app.get("/api/projets/{pid}/paiement")
    def get_paiement(pid: str) -> JSONResponse:
        return state(store(pid))

    @app.post("/api/projets/{pid}/paiement/importer")
    async def post_import(request: Request, pid: str, nom: str, id: str = "marche",
                          remplacer: bool = False) -> JSONResponse:  # fmt: skip
        s = store(pid)
        f = await upload(request, nom)
        _, warnings = guard(lambda: service.importer(s, f, id, remplacer=remplacer))
        return state(s, lecture=warnings)

    @app.post("/api/projets/{pid}/paiement/verifier")
    async def post_verify(request: Request, pid: str, nom: str) -> JSONResponse:
        from hydra_etudes.paiement.verifier import verifier

        store(pid)
        f = await upload(request, nom)
        return JSONResponse(guard(lambda: verifier(f)).to_json() | {"fichier": nom})

    @app.put("/api/projets/{pid}/paiement/marche")
    async def put_marche(request: Request, pid: str) -> JSONResponse:
        s = store(pid)
        changes = await request.json()
        if s.exists():
            data = s.marche().model_dump(mode="json")
            data.update(changes)
        else:
            data = changes
        m = guard(lambda: Marche.model_validate(data))
        guard(lambda: decomptes(m, s.attachements()))
        s.save_marche(m)
        return state(s)

    @app.post("/api/projets/{pid}/paiement/attachements")
    async def post_attachement(request: Request, pid: str) -> JSONResponse:
        s = store(pid)
        data = await request.json()
        att = guard(lambda: Attachement.model_validate(data))
        guard(lambda: service.enregistrer_attachement(s, att))
        return state(s)

    @app.delete("/api/projets/{pid}/paiement/attachements/{n}")
    def delete_att(pid: str, n: int) -> JSONResponse:
        s = store(pid)
        guard(lambda: s.delete_attachement(n))
        return state(s)

    @app.post("/api/projets/{pid}/paiement/classeur/{n}")
    def post_workbook(pid: str, n: int) -> JSONResponse:
        s = store(pid)
        e = guard(lambda: service.etat(s))
        att, d, prev = guard(lambda: e.get(n))
        out = repo.outputs(pid) / "_paiement" / f"decompte-{d.numero:02d}.xlsx"
        classeur.ecrire(e.marche, att, d, out, prev)
        return JSONResponse({"path": out.relative_to(repo.outputs(pid)).as_posix()})

    @app.post("/api/projets/{pid}/paiement/dossier/{n}")
    def post_dossier(pid: str, n: int) -> JSONResponse:
        s = store(pid)
        z = guard(lambda: service.dossier(s, n, repo.outputs(pid) / "_paiement"))
        return JSONResponse({"path": z.relative_to(repo.outputs(pid)).as_posix()})
