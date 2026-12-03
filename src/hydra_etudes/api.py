"""Hydra Studio backend (spec_studio §1-2): JSON API + static pages of studio/.

The engine runs through ui_data.launch (pipeline.run_study, one run at a time);
serialize.py builds the JSON. No engineering here. PROTOTYPE, not for construction.
"""

from __future__ import annotations

import json
import logging
import mimetypes
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from hydra_etudes import __version__, validation
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify
from hydra_etudes.serialize import form_contract, to_contract, validation_contract

# the Windows registry may say "text/plain", and browsers then refuse ES modules
mimetypes.add_type("text/javascript", ".js")

STUDIO_DIR = Path(__file__).resolve().parents[2] / "studio"
log = logging.getLogger(__name__)


def demo_project() -> ProjectInput:
    return ProjectInput(**load_config("ui_fr")["demo_project"])


def create_app(
    out_root: Path = DEFAULT_OUT_ROOT,
    validation_dir: Path = validation.OUTPUT_DIR,
    studio_dir: Path = STUDIO_DIR,
) -> FastAPI:
    app = FastAPI(title="Hydra Studio (PROTOTYPE, not for construction)", version=__version__)

    @app.exception_handler(RequestValidationError)
    def invalid_input(_: Request, exc: RequestValidationError) -> JSONResponse:
        # loc = ("body", field, ...): keep the field
        messages = ui.error_messages((e["loc"][1:], e) for e in exc.errors())
        return JSONResponse({"detail": messages}, status_code=422)

    @app.middleware("http")
    async def revalidate(request: Request, call_next: Any) -> Any:
        # a new run rewrites the same file names: the browser must always ask again
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response

    def run(project: ProjectInput) -> JSONResponse:
        try:
            study, _ = ui.launch(project, out_root)
        except NotImplementedError as exc:
            raise HTTPException(
                501, ["Le support sur poteaux n'est pas encore calculé. Choisissez le fût."]
            ) from exc
        except Exception as exc:  # engine limit reached by unusual inputs: explained to the user
            log.exception("study failed")
            raise HTTPException(
                500,
                ["L'étude n'a pas abouti avec ces données.", f"{type(exc).__name__}: {exc}"],
            ) from exc
        path = validation_dir / "validation.json"  # shown if present, never generated here
        report = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        return JSONResponse(to_contract(study, report))

    @app.get("/api/form")
    def get_form() -> JSONResponse:
        return JSONResponse(form_contract())

    @app.post("/api/study")
    def post_study(project: ProjectInput) -> JSONResponse:
        return run(project)

    @app.get("/api/study/demo")
    def get_demo() -> JSONResponse:
        return run(demo_project())

    @app.get("/api/validation")
    def get_validation() -> JSONResponse:
        """Validation report; generated on the first call if it does not exist."""
        return JSONResponse(validation_contract(ui.validation_report(out_dir=validation_dir)))

    @app.get("/api/files/{name}")
    def get_file(name: str, slug: str | None = None) -> FileResponse:
        """File of outputs/<slug>/ (default: the demo study), found by its name only."""
        slug = slug or slugify(demo_project().project_name)
        folder = out_root / slug
        # only names listed on disk are served: no path can leave the study folder
        found = None
        if slug == slugify(slug) and folder.is_dir():
            found = next((f for f in folder.rglob("*") if f.is_file() and f.name == name), None)
        if found is None:
            raise HTTPException(404, ["Fichier introuvable. Lancez d'abord l'étude."])
        return FileResponse(found, filename=name)

    app.mount("/", StaticFiles(directory=studio_dir, html=True), name="studio")
    return app
