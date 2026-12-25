"""Hydra Studio backend (spec_studio §1-2, spec_studio_reseau): JSON API + pages of studio/.

The engine runs through ui_data.launch (pipeline.run_study, one run at a time);
serialize.py builds the JSON; the network section reads its own files (m10_reseau/studio.py).
No engineering here. PROTOTYPE, not for construction.
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import threading
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from hydra_etudes import __version__, ai_layer, assistant, validation
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import DEMO_DIR, PROFILES_DIR, NetworkData, NetworkError
from hydra_etudes.m11_etude_aep.studio import (
    ETUDE_ROOT,
    elevation_contract,
    network_contract,
    save_coordinates,
)
from hydra_etudes.m11_etude_aep.studio_study import study_contract
from hydra_etudes.m12_reservoir import studio as reservoir_studio
from hydra_etudes.m13_reseau import studio as carte_studio
from hydra_etudes.m14_profil import studio as profil_studio
from hydra_etudes.models import ProjectInput
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify
from hydra_etudes.previews import PREVIEWS
from hydra_etudes.serialize import form_contract, to_contract, validation_contract

# the Windows registry may say "text/plain", and browsers then refuse ES modules
mimetypes.add_type("text/javascript", ".js")

STUDIO_DIR = Path(__file__).resolve().parents[2] / "studio"
log = logging.getLogger(__name__)
CLOSE_WAIT_S = 5.0  # longest wait for a client that reads until the server closes


class Description(BaseModel):
    text: str


class IntakeTurn(BaseModel):
    """One answer of the reservoir dialogue: free text, answers so far, groups already asked."""

    text: str = ""
    answers: dict[str, dict[str, Any]] = {}
    asked: list[str] = []


class ProfilIntakeTurn(BaseModel):
    """One turn of the project-data dialogue of a pipe read from a drawing (M14, spec_M14 §4)."""

    kind: str = "refoulement"  # refoulement | gravity
    kind_known: bool = True  # False: the type is asked first
    text: str | None = None  # the answer to the question asked last (None: first turn)
    answers: dict[str, Any] = {}
    Di_m: float | None = None  # inside diameter, for the unit check of the flow


class StudyText(BaseModel):
    """Texts of an optimiser run (outputs/nouveau-reservoir-<name>/)."""

    study: str = "nouveau-reservoir-nouveau-reservoir"
    kinds: list[str] | None = None


class ChatQuestion(BaseModel):
    study: str = "nouveau-reservoir-nouveau-reservoir"
    question: str


class Decisions(BaseModel):
    """Choices of the Équipements view: key of the proposal -> accepted | rejected."""

    choices: dict[str, str]


class CloseAfterClient:
    """With `Connection: close`, let the client hang up first.

    uvicorn closes the socket right after the last write. On Windows loopback, a close queued
    behind unsent data can lose the end of a large response: the client waits about 20 s, then
    gets WinError 10054. So all the bytes are sent, but the response is only ended (and the socket
    closed) once the client, which knows Content-Length, has read them and left.
    """

    def __init__(self, app: Any, wait_s: float = CLOSE_WAIT_S) -> None:
        self.app, self.wait_s = app, wait_s

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        closing = scope["type"] == "http" and any(
            k == b"connection" and v.lower() == b"close" for k, v in scope["headers"]
        )
        if not closing:
            await self.app(scope, receive, send)
            return
        sized = False

        async def client_left() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        async def send_then_wait(message: Any) -> None:
            nonlocal sized
            if message["type"] == "http.response.start":
                sized = any(k.lower() == b"content-length" for k, _ in message["headers"])
            elif sized and not message.get("more_body", False):
                await send({**message, "more_body": True})
                try:
                    await asyncio.wait_for(client_left(), self.wait_s)
                except TimeoutError:
                    pass
                message = {"type": "http.response.body", "body": b""}
            await send(message)

        await self.app(scope, receive, send_then_wait)


def demo_project() -> ProjectInput:
    return ProjectInput(**load_config("ui_fr")["demo_project"])


def create_app(
    out_root: Path = DEFAULT_OUT_ROOT,
    validation_dir: Path = validation.OUTPUT_DIR,
    studio_dir: Path = STUDIO_DIR,
    profiles_dir: Path = PROFILES_DIR,
    network_demo_dir: Path = DEMO_DIR,
    etude_root: Path = ETUDE_ROOT,
    dem_cache: Path | None = None,
    reservoir_launch: Callable[[Path, Path, Path], Any] | None = None,
    carte: carte_studio.Workspace | None = None,
    profil: profil_studio.ProfilWorkspace | None = None,
    network_out_root: Path | None = None,
    projects_root: Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Hydra Studio (PROTOTYPE, not for construction)", version=__version__)
    network = NetworkData(network_out_root or out_root, profiles_dir, network_demo_dir)

    @app.exception_handler(NetworkError)
    def network_error(_: Request, exc: NetworkError) -> JSONResponse:
        body = {"detail": exc.messages, "commands": exc.commands}
        return JSONResponse(body, status_code=exc.status)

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
            path = validation_dir / "validation.json"  # shown if present, never generated here
            report = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
            return JSONResponse(to_contract(study, report))  # refuses infinite values
        except Exception as exc:  # engine limit reached by unusual inputs: explained to the user
            if not isinstance(exc, NotImplementedError):
                log.exception("study failed")
            status, messages = ui.run_error(exc)
            raise HTTPException(status, messages) from exc

    # ---- projects of the general workflow (plan phase 1, docs/spec_project.md) ----
    from hydra_etudes.projet import api_routes as projet_routes
    from hydra_etudes.projet.repository import ProjectRepository

    projects_repo = ProjectRepository(projects_root)
    projet_routes.register(app, projects_repo)
    projet_routes.register_workflow(app, projects_repo)
    from hydra_etudes.paiement import api_routes as paiement_routes

    paiement_routes.register(app, projects_repo)
    from hydra_etudes.simulation import api_routes as simulation_routes

    simulation_routes.register(app, projects_repo)
    from hydra_etudes.outils import api_routes as outils_routes

    outils_routes.register(app, projects_repo)

    @app.get("/api/form")
    def get_form() -> JSONResponse:
        example = load_config("ui_fr")["ai"]["example"]
        return JSONResponse({**form_contract(), "ai": {"example": example, **ai_layer.status()}})

    @app.post("/api/describe")
    def post_describe(body: Description) -> JSONResponse:
        """Text -> inputs to confirm. The study is not run."""
        try:
            parsed = ai_layer.parse_request(body.text)
        except ai_layer.AiError as exc:
            raise HTTPException(exc.status, exc.messages) from exc
        return JSONResponse(
            {
                "project": parsed.project.model_dump(mode="json"),
                "inputs": ui.input_rows(parsed.project, parsed.assumptions),
                "warnings": parsed.warnings,
                "provider": parsed.provider,
                "provider_label": ai_layer.provider_label(parsed.provider),
                "model": parsed.model,
                "answered_by": ai_layer.answered_by(parsed.provider, parsed.model),
                "notice": parsed.notice,
            }
        )

    @app.post("/api/study")
    def post_study(project: ProjectInput) -> JSONResponse:
        return run(project)

    # ---- reservoir assistant (spec_M12_llm_gratuit): every answer names provider and model ----

    def study_texts(name: str) -> tuple[dict[str, Any], list[dict[str, Any]], Any]:
        texts = load_config("ui_fr")["ai"]["errors"]
        try:
            results, steps = assistant.study_files(out_root, name)
        except ValueError:
            raise HTTPException(422, [texts["bad_name"].format(name=name)]) from None
        except FileNotFoundError:
            raise HTTPException(404, [texts["no_results"].format(name=name)]) from None
        return results, steps, assistant.demo_project_for(name)

    @app.get("/api/assistant/status")
    def get_assistant_status() -> JSONResponse:
        return JSONResponse(ai_layer.status())

    @app.get("/api/assistant/questions")
    def get_assistant_questions() -> JSONResponse:
        return JSONResponse({"groups": assistant.question_groups(),
                             "next_group": assistant.next_group({})})  # fmt: skip

    @app.post("/api/assistant/intake")
    def post_assistant_intake(body: IntakeTurn) -> JSONResponse:
        """Free-text answer -> values read, confirmation table, next questions. Nothing is run."""
        if len(body.text) > load_config("ai")["max_text_chars"]:
            raise HTTPException(422, [load_config("ui_fr")["ai"]["errors"]["too_long"].format(
                limit=load_config("ai")["max_text_chars"])])  # fmt: skip
        return JSONResponse(assistant.intake_turn(body.text, body.answers, body.asked))

    @app.post("/api/profil/intake")
    def post_profil_intake(body: ProfilIntakeTurn) -> JSONResponse:
        """One question at a time (unit, why, DEMO fallback); the number comes from the rules of
        m14_profil.intake, never from a model. Nothing is run."""
        from hydra_etudes.m14_profil import intake

        if body.kind not in ("refoulement", "gravity"):
            raise HTTPException(422, ["Type de conduite : refoulement ou gravity."])
        return JSONResponse(intake.turn(body.kind, body.answers, body.text,  # type: ignore[arg-type]
                                        kind_known=body.kind_known, Di_m=body.Di_m))

    @app.post("/api/assistant/explain")
    def post_assistant_explain(body: StudyText) -> JSONResponse:
        results, _, project = study_texts(body.study)
        c = assistant.compact(results, project)
        kinds = load_config("ai")["assistant"]["explain"]["kinds"]
        if body.kinds and any(k not in kinds for k in body.kinds):
            raise HTTPException(422, [f"Paragraphes possibles : {', '.join(kinds)}."])
        paragraphs = assistant.explain(c, body.kinds)
        return JSONResponse({"paragraphs": [p.model_dump(mode="json") for p in paragraphs],
                             "results": c})  # fmt: skip

    @app.post("/api/assistant/review")
    def post_assistant_review(body: StudyText) -> JSONResponse:
        results, steps, project = study_texts(body.study)
        return JSONResponse(assistant.review(results, steps, project))

    @app.post("/api/assistant/chat")
    def post_assistant_chat(body: ChatQuestion) -> JSONResponse:
        """Answer from the results only; a « what if » = proposed input change + Relancer."""
        if not body.question.strip():
            raise HTTPException(422, [load_config("ui_fr")["ai"]["errors"]["empty"]])
        results, _, project = study_texts(body.study)
        return JSONResponse(assistant.chat(body.question, assistant.compact(results, project)))

    @app.get("/api/study/demo")
    def get_demo() -> JSONResponse:
        return run(demo_project())

    @app.get("/api/validation")
    def get_validation() -> JSONResponse:
        """Validation report; generated on the first call if it does not exist."""
        return JSONResponse(validation_contract(ui.validation_report(out_dir=validation_dir)))

    @app.get("/api/validation/report")
    def get_validation_report() -> HTMLResponse:
        """Full HTML report, the same file as `python -m hydra_etudes validate` writes."""
        return HTMLResponse(ui.validation_report(out_dir=validation_dir)["html"])

    def find(name: str, slug: str | None) -> Path:
        """File of outputs/<slug>/ (default: the demo study), found by its name only."""
        slug = slug or slugify(demo_project().project_name)
        folder = out_root / slug
        # only names listed on disk are served: no path can leave the study folder
        found = None
        if slug == slugify(slug) and folder.is_dir():
            found = next((f for f in folder.rglob("*") if f.is_file() and f.name == name), None)
        if found is None:
            raise HTTPException(404, ["Fichier introuvable. Lancez d'abord l'étude."])
        return found

    @app.get("/api/files/{name}")
    def get_file(name: str, slug: str | None = None) -> FileResponse:
        return FileResponse(find(name, slug), filename=name)

    @app.get("/api/preview/{name}")
    def get_preview(name: str, slug: str | None = None) -> JSONResponse:
        """Content of a file to show on screen; the note is shown from the trace instead."""
        path = find(name, slug)
        build = PREVIEWS.get(path.suffix)
        if build is None:
            raise HTTPException(404, ["Aucun aperçu pour ce type de fichier."])
        return preview_of(lambda: build(path))

    def preview_of(build: Callable[[], Any]) -> JSONResponse:
        try:
            return JSONResponse(build())
        except NetworkError:
            raise
        except Exception as exc:  # file being rewritten, or changed by hand
            log.exception("preview failed")
            raise HTTPException(
                500, ["L'aperçu n'a pas pu être préparé. Le fichier reste téléchargeable."]
            ) from exc

    # Network section. `name` must be one of the profiles on disk, `file` one of its output files.
    @app.get("/api/reseau")
    def get_network() -> JSONResponse:
        return JSONResponse(network.index())

    @app.get("/api/reseau/profiles/{name}")
    def get_network_profile(name: str) -> JSONResponse:
        return JSONResponse(network.profile(name))

    @app.get("/api/reseau/profiles/{name}/grid")
    def get_network_grid(name: str) -> JSONResponse:
        """Variants calculated in advance for the sliders (Q, H0, closure time)."""
        return JSONResponse(network.grid(name))

    @app.post("/api/reseau/profiles/{name}/decisions")
    def post_network_decisions(name: str, body: Decisions) -> Response:
        """Workbook of the accepted and rejected proposals; nothing is written on disk."""
        file, data = network.decisions(name, body.choices)
        mime = load_config("ui_fr")["downloads"]["quantities"][1]
        disposition = f"attachment; filename*=UTF-8''{quote(file)}"
        return Response(data, media_type=mime, headers={"Content-Disposition": disposition})

    @app.get("/api/reseau/files/{file}")
    def get_network_file(file: str, profile: str) -> FileResponse:
        return FileResponse(network.file(profile, file), filename=file)

    @app.get("/api/reseau/preview/{file}")
    def get_network_preview(file: str, profile: str, sheet: int = 1) -> JSONResponse:
        return preview_of(lambda: network.preview(profile, file, sheet))

    # AEP study (M11): `name` = a project of config/etude_aep.yaml, data in <etude_root>/<name>/
    @app.get("/api/etude/{name}/network")
    def get_etude_network(name: str) -> JSONResponse:
        return JSONResponse(network_contract(name, etude_root))

    @app.get("/api/etude/{name}/study")
    def get_etude_study(name: str) -> JSONResponse:
        """Whole study (every module + comparison with the real study), computed on the first
        request and kept until a file of the project folder changes."""
        return JSONResponse(study_contract(name, etude_root))

    coord_lock = threading.Lock()

    @app.post("/api/etude/{name}/nodes_xy")
    async def post_etude_nodes_xy(name: str, request: Request) -> JSONResponse:
        """Nodes placed on the map -> <etude_root>/<name>/nodes_xy.csv. JSON only: a form or a
        text/plain request of another site is refused (a JSON one needs a CORS preflight, never
        granted here)."""
        errors = load_config("ui_fr")["etude_aep"]["placement_errors"]
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise NetworkError(415, [errors["content_type"]])
        try:
            payload = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            raise NetworkError(422, [errors["body"]]) from None
        with coord_lock:
            out = save_coordinates(name, payload, etude_root, date.today().isoformat())
        return JSONResponse(out)

    @app.get("/api/etude/{name}/elevation_check")
    def get_etude_elevation(name: str) -> JSONResponse:
        """Elevation check from the DEM cache only: never an outside request."""
        return JSONResponse(elevation_contract(name, etude_root, dem_cache, allow_fetch=False))

    dem_lock = threading.Lock()

    @app.post("/api/etude/{name}/elevation_check")
    def post_etude_elevation(name: str, request: Request) -> JSONResponse:
        """Click « Vérifier les altitudes »: the server may ask the DEM API (cache miss, key set).
        POST + JSON only, like nodes_xy: another site cannot make this server spend the quota of
        the key (a JSON request needs a CORS preflight, never granted here)."""
        msgs = load_config("ui_fr")["etude_aep"]["elevation_messages"]
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise NetworkError(415, [msgs["content_type"]])
        with dem_lock:
            return JSONResponse(elevation_contract(name, etude_root, dem_cache, allow_fetch=True))

    # New reservoir (spec_M12 §4): `name` = a folder outputs/nouveau-reservoir-<x>/ holding results.json,
    # `file` = one of the files listed in ui_fr.yaml reservoir.files. Read only, except « Relancer ».
    runner = reservoir_studio.Runner(out_root, *([reservoir_launch] if reservoir_launch else []))

    @app.get("/api/reservoir")
    def get_reservoir_index() -> JSONResponse:
        return JSONResponse(reservoir_studio.index_contract(out_root))

    @app.get("/api/reservoir/run")
    def get_reservoir_run() -> JSONResponse:
        return JSONResponse(runner.status())

    @app.post("/api/reservoir/run")
    async def post_reservoir_run(request: Request) -> JSONResponse:
        """Click « Relancer » or « Lancer l'étude »: the CLI `nouveau-reservoir` in another process
        (demo input, a copy with the proposed change, or the confirmed answers). JSON only, like
        nodes_xy: a form of another site cannot start a run."""
        msgs = reservoir_studio.texts()["messages"]
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise NetworkError(415, [msgs["content_type"]])
        try:
            body = json.loads(await request.body() or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise NetworkError(422, [msgs["body"]]) from None
        return JSONResponse(runner.start(body))

    @app.get("/api/reservoir/{name}/study")
    def get_reservoir_study(name: str) -> JSONResponse:
        """results.json + trace.json of the study, kept until a file of its folder changes."""
        return JSONResponse(reservoir_studio.study_contract(name, out_root))

    @app.get("/api/reservoir/{name}/files/{file}")
    def get_reservoir_file(name: str, file: str) -> FileResponse:
        return FileResponse(reservoir_studio.file_path(name, file, out_root), filename=file)

    @app.get("/api/cuve-rect/demo")
    def get_cuve_rect_demo() -> JSONResponse:
        """Reservoir plan R4-R5: rectangular tank, chamber, leak test, access, 24 h level and its
        3D scene (computed once per process)."""
        from hydra_etudes.m12_reservoir.scene.rect_study import demo_contract

        return JSONResponse(demo_contract())

    @app.get("/api/cuve-rect/demo.ifc")
    def get_cuve_rect_ifc() -> Response:
        """Reservoir plan R7: IFC4 of the same scene (ifcopenshell; 501 when not installed)."""
        from hydra_etudes.m12_reservoir.scene import ifc_export
        from hydra_etudes.m12_reservoir.scene.model import Scene
        from hydra_etudes.m12_reservoir.scene.rect_study import demo_contract

        try:
            text = ifc_export.to_text(Scene(**demo_contract()["scene"]))
        except RuntimeError as exc:
            raise HTTPException(501, str(exc)) from exc
        head = {"Content-Disposition": 'attachment; filename="cuve-rectangulaire.ifc"'}
        return Response(text, media_type="application/x-step", headers=head)

    @app.get("/api/reservoir/{name}/preview/{file}")
    def get_reservoir_preview(name: str, file: str) -> JSONResponse:
        return preview_of(lambda: reservoir_studio.preview(name, file, out_root))

    # Réseau depuis la carte (spec_M13 §2, §9): one project being edited, held by the server (memory) with
    # its undo / redo states; « Enregistrer » writes outputs/reseau-carte-entrees/<name>.json. Every POST is
    # JSON only (a form of another site cannot change the project, start a DEM request or write files).
    ws = carte or carte_studio.Workspace(out_root, dem_cache=dem_cache)

    async def carte_body(request: Request) -> dict[str, Any]:
        carte_studio.require_json(request.headers.get("content-type", ""))
        try:
            body = json.loads(await request.body() or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise NetworkError(422, [carte_studio.texts()["messages"]["body"]]) from None
        if not isinstance(body, dict):
            raise NetworkError(422, [carte_studio.texts()["messages"]["body"]])
        return body

    @app.get("/api/carte")
    def get_carte() -> JSONResponse:
        return JSONResponse(ws.contract())

    @app.post("/api/carte/demo")
    async def post_carte_demo(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.load_demo())

    @app.post("/api/carte/load")
    async def post_carte_load(request: Request) -> JSONResponse:
        return JSONResponse(ws.load_project((await carte_body(request)).get("project")))

    @app.post("/api/carte/import")
    async def post_carte_import(request: Request) -> JSONResponse:
        b = await carte_body(request)
        return JSONResponse(ws.import_file(str(b.get("name", "")), str(b.get("content_b64", ""))))

    @app.post("/api/carte/save")
    async def post_carte_save(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.save())

    @app.get("/api/carte/project.json")
    def get_carte_project() -> Response:
        name = f"{slugify(ws.project.name)}.json"
        return Response(carte_studio.m.to_json(ws.project), media_type="application/json",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @app.post("/api/carte/edit")
    async def post_carte_edit(request: Request) -> JSONResponse:
        return JSONResponse(ws.edit(await carte_body(request)))

    @app.post("/api/carte/undo")
    async def post_carte_undo(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.undo())

    @app.post("/api/carte/redo")
    async def post_carte_redo(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.redo())

    @app.post("/api/carte/plan")
    async def post_carte_plan(request: Request) -> JSONResponse:
        return JSONResponse(ws.set_plan(await carte_body(request)))

    @app.post("/api/carte/plan/fit")
    async def post_carte_plan_fit(request: Request) -> JSONResponse:
        return JSONResponse(ws.fit_plan(await carte_body(request)))

    @app.post("/api/carte/plan/clear")
    async def post_carte_plan_clear(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.clear_plan())

    @app.get("/api/carte/plan/image")
    def get_carte_plan_image() -> Response:
        data, mime = ws.plan_image()
        return Response(data, media_type=mime)

    @app.get("/api/carte/checks")
    def get_carte_checks() -> JSONResponse:
        return JSONResponse(ws.checks())

    @app.post("/api/carte/fix")
    async def post_carte_fix(request: Request) -> JSONResponse:
        return JSONResponse(ws.fix((await carte_body(request)).get("action") or {}))

    @app.get("/api/carte/elevations")
    def get_carte_elevations() -> JSONResponse:
        return JSONResponse(ws.elevations())

    @app.post("/api/carte/elevations")
    async def post_carte_elevations(request: Request) -> JSONResponse:
        """Click « Grille locale » or « MNT en ligne »: only here may the server ask OpenTopography."""
        return JSONResponse(ws.assign(await carte_body(request)))

    @app.get("/api/carte/demands")
    def get_carte_demands() -> JSONResponse:
        return JSONResponse(ws.demands())

    @app.get("/api/carte/calc")
    def get_carte_calc() -> JSONResponse:
        """Peak, static and 24 h of the drawn network: computed on the first request, kept until the
        project changes."""
        return JSONResponse(ws.calc())

    @app.get("/api/carte/design")
    def get_carte_design() -> JSONResponse:
        """Whole chain (outputs.run_chain on the saved project): kept until the project changes."""
        return JSONResponse(ws.design())

    @app.get("/api/carte/profile/{pipe_id}")
    def get_carte_profile(pipe_id: str) -> JSONResponse:
        return JSONResponse(ws.profile(pipe_id))

    @app.get("/api/carte/outputs")
    def get_carte_outputs() -> JSONResponse:
        return JSONResponse(ws.files())

    @app.post("/api/carte/outputs")
    async def post_carte_outputs(request: Request) -> JSONResponse:
        await carte_body(request)
        return JSONResponse(ws.run_outputs())

    @app.get("/api/carte/files/{kind}")
    def get_carte_file(kind: str) -> FileResponse:
        path = ws.file_path(kind)
        return FileResponse(path, filename=path.name)

    @app.post("/api/carte/assistant")
    async def post_carte_assistant(request: Request) -> JSONResponse:
        """Click « Demander »: the configured model may be asked (number guard, fixes = actions)."""
        question = str((await carte_body(request)).get("question", "")).strip()
        if not question:
            raise HTTPException(422, [carte_studio.texts()["messages"]["empty_question"]])
        if len(question) > load_config("ai")["max_text_chars"]:
            raise HTTPException(422, [load_config("ui_fr")["ai"]["errors"]["too_long"].format(
                limit=load_config("ai")["max_text_chars"])])  # fmt: skip
        return JSONResponse(ws.assistant(question))

    # Profil en long (spec_M14 §3, §7): one import being worked on, held by the server (memory); the file is
    # kept in outputs/profil-entrees/ (a click on « Lancer l'étude » writes outputs/profil-<file>/<PL>/).
    # Every POST is JSON only (a form of another site cannot upload, correct or run anything).
    pw = profil or profil_studio.ProfilWorkspace(out_root)

    async def profil_body(request: Request) -> dict[str, Any]:
        profil_studio.require_json(request.headers.get("content-type", ""))
        try:
            body = json.loads(await request.body() or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise NetworkError(422, [profil_studio.texts()["messages"]["body"]]) from None
        if not isinstance(body, dict):
            raise NetworkError(422, [profil_studio.texts()["messages"]["body"]])
        return body

    @app.get("/api/profil")
    def get_profil() -> JSONResponse:
        """State of the import: file, job of reading (progress per page), profiles read cell by cell."""
        return JSONResponse(pw.contract())

    @app.post("/api/profil/upload")
    async def post_profil_upload(request: Request) -> JSONResponse:
        b = await profil_body(request)
        return JSONResponse(pw.upload(str(b.get("name", "")), str(b.get("content_b64", ""))))

    @app.post("/api/profil/demo")
    async def post_profil_demo(request: Request) -> JSONResponse:
        await profil_body(request)
        return JSONResponse(pw.load_demo())

    @app.get("/api/profil/crop")
    def get_profil_crop(profile: str, point: int, field: str) -> Response:
        data, mime = pw.crop(profile, point, field)
        return Response(data, media_type=mime)

    @app.post("/api/profil/correct")
    async def post_profil_correct(request: Request) -> JSONResponse:
        return JSONResponse(pw.correct(await profil_body(request)))

    @app.post("/api/profil/validate")
    async def post_profil_validate(request: Request) -> JSONResponse:
        await profil_body(request)
        return JSONResponse(pw.validate())

    @app.post("/api/profil/answer")
    async def post_profil_answer(request: Request) -> JSONResponse:
        """One turn of the project-data dialogue of one profile (rules of intake.py, never a model)."""
        return JSONResponse(pw.answer(await profil_body(request)))

    @app.post("/api/profil/run")
    async def post_profil_run(request: Request) -> JSONResponse:
        """Click « Lancer l'étude »: background job; `preview` = temporary folder (Présentation)."""
        b = await profil_body(request)
        return JSONResponse(pw.start_run(preview=bool(b.get("preview"))))

    @app.get("/api/profil/results/{name}")
    def get_profil_result(name: str) -> JSONResponse:
        return JSONResponse(pw.result(name))

    @app.post("/api/profil/decision")
    async def post_profil_decision(request: Request) -> JSONResponse:
        """The user's decision on the proposed line (recorded only; the proposal is never adopted)."""
        b = await profil_body(request)
        return JSONResponse(pw.decide(str(b.get("profile", "")), str(b.get("decision", ""))))

    @app.get("/api/profil/files/{name}/{kind}")
    def get_profil_file(name: str, kind: str) -> FileResponse:
        path = pw.file_path(name, kind)
        return FileResponse(path, filename=path.name)

    @app.post("/api/profil/assistant")
    async def post_profil_assistant(request: Request) -> JSONResponse:
        """Click « Demander »: the configured model may be asked (number guard on a compact JSON)."""
        question = str((await profil_body(request)).get("question", "")).strip()
        if not question:
            raise HTTPException(422, [profil_studio.texts()["messages"]["empty_question"]])
        if len(question) > load_config("ai")["max_text_chars"]:
            raise HTTPException(422, [load_config("ui_fr")["ai"]["errors"]["too_long"].format(
                limit=load_config("ai")["max_text_chars"])])  # fmt: skip
        return JSONResponse(pw.assistant(question))

    # only pages of this computer: a web site cannot reach the API through its own domain name
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(CloseAfterClient)  # added last = outermost
    app.mount("/", StaticFiles(directory=studio_dir, html=True), name="studio")
    return app
