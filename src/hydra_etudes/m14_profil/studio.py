"""Studio group « Profil en long » (spec_M14 §3, §7, step P7): the server side.

One `ProfilWorkspace` per Studio server holds the file being imported (in memory), what the readers
found (`ReadProfile`), the corrections of the user (kept in a history, origin `user`), the answers of
the project-data dialogue, and the result of the run (every M10 file + the depth review and the
optimised line). Every number shown comes from an engine function of m14_profil (readers, repair,
intake, depth, redesign, outputs, run) or of M10 (profile_contract): no engineering here, only JSON
contracts, a crop of the drawing, file listing and two background jobs (reading, run).

Nothing leaves this computer. The configured model is asked only on POST /api/profil/assistant
(button « Demander »): its text goes through the number guard (llm_guard) against a compact JSON of
the results; it never reads a value of the drawing and never writes a result. The answers of the
dialogue are read by the rules of intake.py, never by a model.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import shutil
import tempfile
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from hydra_etudes import llm_guard
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m10_reseau.bundle import failures, verdict
from hydra_etudes.m10_reseau.studio import NetworkError, profile_contract
from hydra_etudes.m14_profil import intake as itk
from hydra_etudes.m14_profil.model import (
    CONFIRMED,
    REPORT_FIELDS,
    REVIEW,
    ReadProfile,
    ReadValue,
    parse_number,
)
from hydra_etudes.m14_profil.readers import ReadError, read_file
from hydra_etudes.m14_profil.readers import ocr as ocr_mod
from hydra_etudes.m14_profil.readers.pdf_text import read_pdf_text
from hydra_etudes.m14_profil.run import PLResult, ProfilRun, ReviewPending, run_profiles
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify

Json = dict[str, Any]
ROOT = Path(__file__).resolve().parents[3]
DEMO_PATH = ROOT / "data" / "demo" / "DEMO_profil_synthetique.csv"
CELL_FIELDS = ("pk", "tn", "projet", "depth", "partial")  # columns of the table shown (number = row name)
DECISIONS = ("accepted", "rejected", "pending")


def texts() -> Json:
    return load_config("ui_fr")["profil"]


def _msg(key: str, **values: Any) -> str:
    return texts()["messages"][key].format(**values)


def require_json(content_type: str) -> None:
    if content_type.split(";")[0].strip() != "application/json":
        raise NetworkError(415, [_msg("content_type")])


def _short(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text[:400]


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


def _box(v: ReadValue) -> Json | None:
    b = v.source_box
    if b is None or b.rect is None:
        return None
    return {"page": b.page, "rect": [round(float(x), 2) for x in b.rect]}


def profile_state(prof: ReadProfile, origins: Mapping[tuple[str, int, str], str], source_ext: str) -> Json:
    """One profile read: the table (every cell with status, confidence, box), counts, plot data."""
    rep = prof.reading_report
    can_crop = source_ext in (".pdf", ".dxf")
    pts = []
    for i, p in enumerate(prof.points):
        cells = {}
        for f in CELL_FIELDS:
            c = getattr(p, f)
            box = _box(c)
            cells[f] = {
                "value": c.value, "raw": c.raw, "status": c.status, "confidence": round(c.confidence, 2),
                "note": c.note, "box": box, "crop": bool(box) and can_crop and (
                    box["page"] is not None if source_ext == ".pdf" else True),
                "origin": origins.get((prof.name, i, f), "lu"),
            }  # fmt: skip
        pts.append({"i": i, "name": p.name, "number": p.number.value, "notes": p.notes,
                    "number_status": p.number.status, "cells": cells})
    t = prof.title
    kind = t.type if t.type in ("refoulement", "gravity") else None
    return {
        "name": prof.name, "source": prof.source, "reader": prof.reader, "status": prof.status,
        "kind": kind, "title": {"raw": t.raw, "DE_mm": t.DE_mm, "PN_bar": t.PN_bar, "pl": t.pl,
                                "usage": t.usage}, "flags": prof.flags,
        "equipment": prof.equipment,
        "sheets": [{"page": s.page, "index": s.index, "total": s.total, "n_points": s.n_points,
                    "first": s.first_point, "last": s.last_point} for s in prof.sheets],
        "counts": {"cells": rep["cells"], "confirmed": rep["confirmed"], "repaired": rep["repaired"],
                   "review": rep["review"]},
        "review_cells": [{"point": c["point"], "field": c["field"], "note": c["note"]} for c in rep["review_cells"]],
        "points": pts,
        "plot": {"pk": [p.pk.value for p in prof.points], "tn": [p.tn.value for p in prof.points],
                 "projet": [p.projet.value for p in prof.points]},
    }  # fmt: skip


def _files(pl: PLResult, root: Path, labels: Mapping[str, str]) -> list[Json]:
    rows = []
    if pl.outputs is None:
        return rows
    for kind, path in pl.outputs.files.items():
        if not path.is_file():
            continue
        base = "epanet" if kind.startswith("epanet_") else kind
        rows.append({"kind": kind, "name": path.name, "label": labels.get(base, kind),
                     "size": path.stat().st_size, "group": base,
                     "url": f"/api/profil/files/{pl.name}/{kind}"})  # fmt: skip
    return rows


def result_contract(pl: PLResult, decision: str, labels: Mapping[str, str]) -> Json:
    """Everything the views 3-8 show for one PL: M10 profile contract, depth review, optimised
    line (proposal, never adopted), quantities, files."""
    out: Json = {"name": pl.name, "ok": pl.ok, "error": pl.error, "kind": pl.kind,
                 "decision": decision, "accepted_review": pl.accepted_review}  # fmt: skip
    if not pl.ok or pl.outputs is None or pl.m14 is None:
        return out
    b = pl.outputs.bundle
    prof = profile_contract(b)
    prof.pop("steps", None)  # the inspector is not used here: the trace is in trace.json
    prof.pop("note", None)
    m = pl.m14
    q = b.study.quantities
    out |= {
        "verdict": verdict(b), "failures": failures(b), "profile": prof,
        "depth": m.depth.model_dump(mode="json"), "redesign": m.redesign.model_dump(mode="json"),
        "flags": m.flags, "proposal_note": m.to_dict()["proposal_note"], "adopted": False,
        "intake": None if pl.intake is None else {
            "kind_known": pl.intake.kind_known, "unknown": pl.intake.unknown,
            "warnings": pl.intake.warnings, "echo": pl.intake.echo},
        "quantities": q.model_dump(mode="json"),
        "files": _files(pl, pl.folder, labels), "folder": pl.folder.name,
    }  # fmt: skip
    return out


# --------------------------------------------------------------------------- #
# Workspace
# --------------------------------------------------------------------------- #


class ProfilWorkspace:
    """The import being worked on: file, profiles read, corrections, answers, run results."""

    def __init__(self, out_root: Path = DEFAULT_OUT_ROOT, demo_path: Path = DEMO_PATH,
                 ocr_engine: Callable[..., str] | None = None) -> None:  # fmt: skip
        self.out_root = Path(out_root)
        self.demo_path = Path(demo_path)
        self.ocr_engine = ocr_engine  # tests: a fake OCR engine; None = Tesseract
        self.lock = threading.RLock()
        self.revision = 0
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._reset()

    def _reset(self) -> None:
        self.source: Path | None = None
        self.profiles: list[ReadProfile] = []
        self.origins: dict[tuple[str, int, str], str] = {}
        self.history: list[Json] = []
        self.answers: dict[str, dict[str, Any]] = {}
        self.validated = False
        self.run_result: ProfilRun | None = None
        self.preview_run = False
        self.decisions: dict[str, str] = {}
        self.job: Json = {"state": "idle", "name": None, "page": 0, "pages": 0, "messages": [],
                          "install": False, "read_s": None}  # fmt: skip
        self.run_job: Json = {"state": "idle", "messages": [], "preview": False}
        self._crops: dict[tuple[Any, ...], bytes] = {}
        self._results: dict[str, Json] = {}

    # ---- state ----

    @property
    def inputs_dir(self) -> Path:
        return self.out_root / texts()["inputs_folder"]

    @property
    def ext(self) -> str:
        return self.source.suffix.lower() if self.source else ""

    def _bump(self) -> None:
        self.revision += 1

    def review_total(self) -> int:
        return sum(p.reading_report["review"] for p in self.profiles)

    def ocr(self) -> Json:
        ok, message = ocr_mod.ocr_status()
        return {"ok": ok, "message": message}

    def meta(self) -> Json:
        t = texts()
        return {"labels": t, "prototype": t["prototype"], "suffixes": list(t["suffixes"]),
                "fields": list(CELL_FIELDS), "max_upload_bytes": t["max_upload_bytes"]}  # fmt: skip

    def contract(self) -> Json:
        with self.lock:
            return {
                "meta": self.meta(), "revision": self.revision, "ocr": self.ocr(),
                "source": None if self.source is None else self.source.name,
                "job": dict(self.job), "validated": self.validated,
                "review_total": self.review_total(),
                "profiles": [profile_state(p, self.origins, self.ext) for p in self.profiles],
                "rules": self.rules_answer(), "history": list(self.history), "answers": {k: dict(v) for k, v in self.answers.items()},
                "run": self.run_state(),
            }  # fmt: skip

    def run_state(self) -> Json:
        r = self.run_result
        out = dict(self.run_job)
        out["pls"] = [] if r is None else [{"name": p.name, "ok": p.ok, "error": p.error} for p in r.pls]
        out["folder"] = None if r is None else r.folder.name
        out["runtime_s"] = None if r is None else round(r.runtime_s, 2)
        out["preview"] = self.preview_run
        return out

    # ---- upload / read ----

    def upload(self, name: str, content_b64: str) -> Json:
        t = texts()
        suffix = Path(name).suffix.lower()
        if suffix not in t["suffixes"] or Path(name).name != name or not name.strip():
            raise NetworkError(422, [_msg("upload_type", types=", ".join(t["suffixes"]))])
        try:
            data = base64.b64decode(content_b64, validate=True)
        except (binascii.Error, ValueError):
            raise NetworkError(422, [_msg("body")]) from None
        if not data:
            raise NetworkError(422, [_msg("upload_empty")])
        if len(data) > int(t["max_upload_bytes"]):
            raise NetworkError(413, [_msg("upload_size", mb=int(t["max_upload_bytes"]) // 1_000_000)])
        with self.lock:
            if self.job["state"] == "reading" or self.run_job["state"] == "running":
                raise NetworkError(409, [_msg("busy")])
            self.inputs_dir.mkdir(parents=True, exist_ok=True)
            path = self.inputs_dir / name
            path.write_bytes(data)
            self._start_read(path)
            return self.contract()

    def load_demo(self) -> Json:
        """The synthetic profile of data/demo/: read in place, nothing is written."""
        if not self.demo_path.is_file():
            raise NetworkError(404, [_msg("demo_missing")])
        with self.lock:
            if self.job["state"] == "reading" or self.run_job["state"] == "running":
                raise NetworkError(409, [_msg("busy")])
            self._start_read(self.demo_path)
            return self.contract()

    def _start_read(self, path: Path) -> None:
        self._reset()
        self.source = path
        self.job = {"state": "reading", "name": path.name, "page": 0, "pages": 0, "messages": [],
                    "install": False, "read_s": None}  # fmt: skip
        self._bump()
        threading.Thread(target=self._read_worker, args=(path, self.revision), daemon=True).start()

    def wait(self, timeout: float = 120.0) -> None:
        """Test helper: wait for the reading job."""
        import time

        t0 = time.perf_counter()
        while self.job["state"] == "reading" and time.perf_counter() - t0 < timeout:
            time.sleep(0.02)

    def _read(self, path: Path, progress: Callable[[int, int], None]) -> list[ReadProfile]:
        """read_file with the progress of a PDF read by OCR (one step per page)."""
        if path.suffix.lower() == ".pdf":
            found = read_pdf_text(path)
            if found and all(p.status == pi.SCANNED for p in found):
                if self.ocr_engine is None:
                    ok, message = ocr_mod.ocr_status()
                    if not ok:
                        raise ReadError(message)
                pdfium = ocr_mod._pdfium()
                doc = pdfium.PdfDocument(str(path))
                total = len(doc)
                doc.close()
                base = self.ocr_engine or ocr_mod.tesseract_engine()
                seen = {"page": 0}

                def engine(img: Any, info: Any) -> str:
                    if info.page != seen["page"]:
                        seen["page"] = info.page
                        progress(info.page, total)
                    return base(img, info)

                progress(0, total)
                out = ocr_mod.read_pdf_ocr(path, engine=engine)
                progress(total, total)
                return out
            return found
        return read_file(path)

    def _read_worker(self, path: Path, revision: int) -> None:
        import time

        t0 = time.perf_counter()

        def progress(page: int, total: int) -> None:
            with self.lock:
                if self.revision == revision:
                    self.job["page"], self.job["pages"] = page, total

        try:
            profiles = self._read(path, progress)
            if not profiles:
                raise ReadError(_msg("nothing_read", name=path.name))
            state, messages, install = "done", [], False
        except ReadError as exc:
            profiles, state, messages = [], "error", [str(exc.args[0])]
            install = "Tesseract" in messages[0] or "pytesseract" in messages[0]
        except Exception as exc:  # noqa: BLE001 - a broken file never stops the Studio
            profiles, state, messages, install = [], "error", [_msg("read_failed", error=_short(exc))], False
        with self.lock:
            if self.revision != revision:
                return
            self.profiles = profiles
            for p in profiles:
                self.answers.setdefault(p.name, {})
            self.job = {**self.job, "state": state, "messages": messages, "install": install,
                        "read_s": round(time.perf_counter() - t0, 2)}
            if state == "done" and self.job["pages"]:
                self.job["page"] = self.job["pages"]
            self._bump()

    # ---- review: crop, correction, validation ----

    def _profile(self, name: str) -> ReadProfile:
        for p in self.profiles:
            if p.name == name:
                return p
        raise NetworkError(404, [_msg("no_profile")])

    def _cell(self, profile: str, point: int, field: str) -> tuple[ReadProfile, ReadValue]:
        prof = self._profile(profile)
        if field not in CELL_FIELDS or not 0 <= point < len(prof.points):
            raise NetworkError(404, [_msg("no_cell")])
        return prof, getattr(prof.points[point], field)

    def crop(self, profile: str, point: int, field: str) -> tuple[bytes, str]:
        """PNG of the drawing where the cell was read (source_box), from the file kept by the server."""
        with self.lock:
            _, cell = self._cell(profile, point, field)
            box = cell.source_box
            path = self.source
            if box is None or box.rect is None or path is None or path.suffix.lower() not in (".pdf", ".dxf"):
                raise NetworkError(404, [_msg("no_crop")])
            key = (self.revision, profile, point, field)
            if key not in self._crops:
                try:
                    cfg = texts()["crop"]
                    self._crops[key] = (_crop_pdf(path, box.page, box.rect, cfg) if path.suffix.lower() == ".pdf"
                                        else _crop_dxf(path, box.rect, cfg))
                except NetworkError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    raise NetworkError(404, [_msg("crop_failed", error=_short(exc))]) from None
            return self._crops[key], "image/png"

    def correct(self, body: Mapping[str, Any]) -> Json:
        """The user types the value of a cell: origin `user`, status confirmed, old value kept in history."""
        name, field = str(body.get("profile", "")), str(body.get("field", ""))
        try:
            point = int(body.get("point"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise NetworkError(404, [_msg("no_cell")]) from None
        raw = body.get("value")
        value, text = parse_number(raw if not isinstance(raw, bool) else None)
        if value is None:
            raise NetworkError(422, [_msg("bad_value", value=text or "")])
        with self.lock:
            prof, cell = self._cell(name, point, field)
            before = cell.value if cell.value is not None else cell.raw
            self.history.append({
                "n": len(self.history) + 1, "profile": name, "point": prof.points[point].name,
                "index": point, "field": field, "before": cell.value, "before_raw": cell.raw,
                "before_status": cell.status, "after": value, "origin": "user",
            })  # fmt: skip
            cell.value, cell.raw, cell.confidence, cell.status = value, str(text), 1.0, CONFIRMED
            cell.note = _msg("corrected_note", before="?" if before is None else before)
            self.origins[(name, point, field)] = "user"
            warn = self._coherence(prof, point, field)
            self.validated = False
            self._invalidate()
            return {**self.contract(), "warning": warn}

    def _coherence(self, prof: ReadProfile, i: int, field: str) -> str | None:
        """French warning when TN - projet and the depth of the point disagree after the correction."""
        if field not in ("tn", "projet", "depth"):
            return None
        p = prof.points[i]
        if None in (p.tn.value, p.projet.value, p.depth.value):
            return None
        tol = float(load_config("profile_import")["repair"]["projet_tol_m"])
        gap = abs(p.tn.value - p.projet.value - p.depth.value)  # type: ignore[operator]
        if gap > tol:
            return _msg("incoherent", point=p.name, tn=p.tn.value, projet=p.projet.value,
                        computed=round(p.tn.value - p.projet.value, 3), depth=p.depth.value,  # type: ignore[operator]
                        gap=round(gap, 3))
        return None

    def validate(self) -> Json:
        with self.lock:
            if not self.profiles:
                raise NetworkError(409, [_msg("nothing_to_validate")])
            n = self.review_total()
            if n:
                lines = [f"{c['point']} {c['field']}" for prof in self.profiles
                         for c in prof.reading_report["review_cells"]]
                raise NetworkError(409, [_msg("review_left", n=n, cells=", ".join(lines))])
            self.validated = True
            self._bump()
            return self.contract()

    # ---- project data dialogue ----

    def _kind(self, prof: ReadProfile) -> tuple[str, bool]:
        """(kind, kind_known) of a pipe: the title, else the answer « type », else gravity (not known)."""
        t = prof.title.type
        if t in ("refoulement", "gravity"):
            return t, True
        ans = self.answers.get(prof.name, {}).get("type")
        if ans is not None:
            try:
                p = itk.parse_answer("type", ans)
            except itk.IntakeError:
                p = None
            if p is not None and p.value is not None:
                return p.unit, True
        return "gravity", False

    def _Di_m(self, prof: ReadProfile) -> float | None:
        from hydra_etudes.m14_profil.run import _pipe_di

        return _pipe_di(prof)

    def answer(self, body: Mapping[str, Any]) -> Json:
        """One turn of the dialogue of one profile: reads the answer to the question asked last (rules of
        intake.py, never a model), returns the next question (one at a time), the questions already
        answered and the summary of what is understood. Without `text` nothing is changed."""
        name = str(body.get("profile", ""))
        text = body.get("text")
        with self.lock:
            prof = self._profile(name)
            before = dict(self.answers.get(name, {}))
            if body.get("reset"):
                before, self.answers[name], text = {}, {}, None
                self._invalidate()
            kind, known = self._kind(prof)
            got = itk.turn(kind, self.answers.get(name, {}), None if text is None else str(text),  # type: ignore[arg-type]
                           kind_known=known, Di_m=self._Di_m(prof))
            self.answers[name] = got["answers"]
            if got["answers"] != before:
                self._invalidate()
            kind, known = self._kind(prof)  # the type may have just been answered
            nq = itk.next_question(kind, got["answers"], kind_known=known)  # type: ignore[arg-type]
            got["next_question"], got["done"] = (nq.model_dump() if nq else None), nq is None
            asked = [{"question": itk.make_question(q, kind).model_dump(),  # type: ignore[arg-type]
                      "answer": str(got["answers"][q]), "unknown": itk.is_unknown(got["answers"][q])}
                     for q in [*(["type"] if "type" in got["answers"] else []), *itk.question_ids(kind, True)]
                     if q in got["answers"]]  # type: ignore[arg-type]
            return {**got, "profile": name, "kind": kind, "kind_known": known, "asked": asked,
                    "summary": self.summary(prof)}

    def _invalidate(self) -> None:
        """A change of the data: the results of the former run are no longer those of the answers."""
        self.run_result = None
        self._results.clear()
        self.run_job = {"state": "idle", "messages": [], "preview": False}
        self._bump()

    def summary(self, prof: ReadProfile) -> Json:
        """What the answers say (override of M10), the unknown ones (DEMO, à confirmer), warnings."""
        pts = [p for p in prof.points if p.tn.value is not None]
        kind, known = self._kind(prof)
        try:
            res, _ = itk.resolve_answers(
                prof.name, self.answers.get(prof.name, {}), pipe_kind=kind if known else None,
                Di_m=self._Di_m(prof), tn_first_m=pts[0].tn.value if pts else 0.0)  # type: ignore[arg-type]
        except itk.IntakeError as exc:
            return {"ok": False, "errors": exc.errors}
        return {"ok": True, "echo": res.echo, "unknown": [
                    {"id": q, "demo": itk.make_question(q, res.kind).demo_fallback} for q in res.unknown],
                "warnings": res.warnings, "override": res.override, "kind_known": res.kind_known}

    # ---- run ----

    def start_run(self, *, preview: bool = False) -> Json:
        """Click « Lancer l'étude »: every PL, in outputs/profil-<file>/ (or in a temporary folder for the
        Présentation). Only a validated reading may be run."""
        with self.lock:
            if not self.profiles:
                raise NetworkError(409, [_msg("nothing_to_validate")])
            if not self.validated:
                raise NetworkError(409, [_msg("not_validated")])
            if self.run_job["state"] == "running" or self.job["state"] == "reading":
                raise NetworkError(409, [_msg("busy")])
            self.run_job = {"state": "running", "messages": [], "preview": preview}
            self.run_result, self._results = None, {}
            self.preview_run = preview
            self._bump()
            threading.Thread(target=self._run_worker, args=(self.revision, preview), daemon=True).start()
            return self.contract()

    def _run_worker(self, revision: int, preview: bool) -> None:
        with self.lock:
            assert self.source is not None
            source, profiles = self.source, list(self.profiles)
            answers = {p.name: dict(self.answers.get(p.name, {})) for p in profiles}
            if preview:
                if self._tmp is None:
                    self._tmp = tempfile.TemporaryDirectory(prefix="hydra-profil-", ignore_cleanup_errors=True)
                root = Path(self._tmp.name)
            else:
                root = self.out_root
        messages: list[str] = []
        result: ProfilRun | None = None
        try:
            result = run_profiles(profiles, source, root, answers=answers)
        except ReviewPending as exc:
            messages = exc.messages
        except itk.IntakeError as exc:
            messages = exc.errors
        except PermissionError as exc:
            from hydra_etudes.ui_data import run_error

            messages = list(run_error(exc)[1])
        except Exception as exc:  # noqa: BLE001
            messages = [_msg("run_failed", error=_short(exc))]
        with self.lock:
            if self.revision != revision:
                return
            self.run_result = result
            self.run_job = {"state": "done" if result else "error", "messages": messages, "preview": preview}
            self._bump()

    def wait_run(self, timeout: float = 300.0) -> None:
        import time

        t0 = time.perf_counter()
        while self.run_job["state"] == "running" and time.perf_counter() - t0 < timeout:
            time.sleep(0.05)

    def result(self, name: str) -> Json:
        with self.lock:
            r = self.run_result
            pl = None if r is None else next((p for p in r.pls if p.name == name), None)
            if pl is None:
                raise NetworkError(404, [_msg("no_result")])
            if name not in self._results:
                self._results[name] = result_contract(pl, self.decisions.get(name, "pending"),
                                                      texts()["files"])
            return {**self._results[name], "decision": self.decisions.get(name, "pending"),
                    "revision": self.revision}

    def decide(self, name: str, decision: str) -> Json:
        """The user's own decision on the proposed line: recorded here only. The files are never changed
        and the proposal is never adopted automatically."""
        if decision not in DECISIONS:
            raise NetworkError(422, [_msg("bad_decision")])
        self.result(name)
        with self.lock:
            self.decisions[name] = decision
            self._bump()
        return self.result(name)

    def file_path(self, name: str, kind: str) -> Path:
        with self.lock:
            r = self.run_result
            pl = None if r is None else next((p for p in r.pls if p.name == name), None)
            if pl is None or pl.outputs is None or kind not in pl.outputs.files \
                    or not pl.outputs.files[kind].is_file():
                raise NetworkError(404, [_msg("no_file")])
            return pl.outputs.files[kind]

    def close(self) -> None:
        if self._tmp is not None:
            shutil.rmtree(self._tmp.name, ignore_errors=True)
            self._tmp = None

    # ---- assistant ----

    def compact(self) -> Json:
        """What the assistant may read (and the only numbers it may write): counts of the reading, the answers
        given, and the results of the run, all produced by the engine."""
        with self.lock:
            c: Json = {"fichier": None if self.source is None else self.source.name,
                       "cellules_a_verifier": self.review_total(), "lecture_validee": self.validated,
                       "profils": []}  # fmt: skip
            for p in self.profiles:
                rep = p.reading_report
                c["profils"].append({"nom": p.name, "points": len(p.points), "confirmees": rep["confirmed"],
                                     "reparees": rep["repaired"], "a_verifier": rep["review"],
                                     "reponses": self.answers.get(p.name, {})})  # fmt: skip
            r = self.run_result
            if r is not None:
                for pl in r.pls:
                    if not pl.ok or pl.m14 is None:
                        continue
                    d, rd = pl.m14.depth, pl.m14.redesign
                    c.setdefault("etudes", []).append({
                        "nom": pl.name, "profondeur_max_m": d.max_depth_m, "profondeur_moyenne_m": round(d.mean_depth_m, 2),
                        "deblai_en_exces_m3": d.excess_volume_m3, "longueur_plate_m": round(d.flat_length_m, 1),
                        "ligne_optimisee": rd.message, "deblai_economise_m3": rd.volume_saved_m3,
                        "cout_economise": rd.cost_saved, "monnaie": rd.currency,
                        "messages": d.messages, "verdict_M10": verdict(pl.outputs.bundle) if pl.outputs else "",
                    })  # fmt: skip
            return c

    def rules_answer(self) -> str:
        """Rules text (no AI): what the engine says, sentence by sentence, with no number of its own."""
        T = texts()["assistant"]
        c = self.compact()
        if not self.profiles:
            return T["nothing"]
        lines = [T["reading"]]
        if c["cellules_a_verifier"]:
            lines.append(T["review_left"])
        elif self.validated:
            lines.append(T["validated"])
        for e in c.get("etudes", []):
            lines += e["messages"] + [e["ligne_optimisee"]]
        return " ".join(lines)

    def assistant(self, question: str, *, provider: str | None = None,
                  ask: Callable[..., Any] | None = None) -> Json:  # fmt: skip
        from hydra_etudes import assistant as nr

        a = load_config("ai")["assistant"]
        cfg = a["profil"]
        c = self.compact()
        rules = self.rules_answer()
        user = cfg["user"].format(question=question, json=json.dumps(c, ensure_ascii=False))
        reply, notice = nr._ask_model(provider, cfg["system_prompt"], user,
                                      {"texte": {"type": "string"}}, ["texte"], ask)
        base = {"question": question}
        if reply is None:
            who = nr._who(nr.RULES, None, notice)
            return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                    "rejected": [], "reason": None, **who.model_dump()}  # fmt: skip
        text = nr._model_text(reply)
        who = nr._who(reply.provider, reply.model, reply.notice, reply.elapsed_s)
        if text is None:
            reason = a["explain"]["invalid"]
            return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                    "rejected": [], "reason": reason,
                    **nr._who(nr.RULES, None, reason, reply.elapsed_s).model_dump()}  # fmt: skip
        g = llm_guard.check(text, c)
        if not g.ok:
            reason = a["explain"]["rejected"].format(numbers=", ".join(g.rejected))
            return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                    "rejected": g.rejected, "reason": reason,
                    **nr._who(nr.RULES, None, f"{who.answered_by} : {reason}",
                              reply.elapsed_s).model_dump()}  # fmt: skip
        return {**base, "text": text, "source": "ia", "label": a["label_ai"], "rejected": [],
                "reason": None, **who.model_dump()}  # fmt: skip


# --------------------------------------------------------------------------- #
# Crops of the drawing
# --------------------------------------------------------------------------- #


def _png(img: Any) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _crop_pdf(path: Path, page: int | None, rect: tuple[float, ...], cfg: Mapping[str, Any]) -> bytes:
    """Rectangle (PDF points, origin bottom left) of one page, with a margin; vertical text laid flat."""
    pdfium = ocr_mod._pdfium()
    doc = pdfium.PdfDocument(str(path))
    try:
        pg = doc[int(page or 1) - 1]
        try:
            pw, ph = pg.get_size()
            x0, y0, x1, y1 = rect
            pad = float(cfg["pad_pt"])
            left, bottom = max(0.0, x0 - pad), max(0.0, y0 - pad)
            right, top = min(pw, x1 + pad), min(ph, y1 + pad)
            img = pg.render(scale=float(cfg["scale"]),
                            crop=(left, bottom, pw - right, ph - top)).to_pil()
        finally:
            pg.close()
    finally:
        doc.close()
    if img.height > float(cfg["flat_ratio"]) * img.width:
        img = img.rotate(-90, expand=True)  # numbers written upwards are shown horizontally
    return _png(img)


def _crop_dxf(path: Path, rect: tuple[float, ...], cfg: Mapping[str, Any]) -> bytes:
    """Same for a DXF: the modelspace drawn by ezdxf around the rectangle."""
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from matplotlib.figure import Figure

    doc = ezdxf.readfile(str(path))
    x0, y0, x1, y1 = rect
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    pad = max(w, h) * float(cfg["dxf_context"])
    fig = Figure(figsize=(float(cfg["dxf_width_in"]), float(cfg["dxf_height_in"])), dpi=int(cfg["dxf_dpi"]))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_axis_off()
    config = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=config).draw_layout(doc.modelspace(), finalize=False)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ratio = float(cfg["dxf_width_in"]) / float(cfg["dxf_height_in"])
    half_h = max(h / 2 + pad, (w / 2 + pad) / ratio)
    ax.set_xlim(cx - half_h * ratio, cx + half_h * ratio)
    ax.set_ylim(cy - half_h, cy + half_h)
    ax.set_aspect("equal", adjustable="box")
    # the cell itself is framed, so that the eye finds the value among its neighbours
    ax.add_patch(__import__("matplotlib.patches", fromlist=["Rectangle"]).Rectangle(
        (x0, y0), w, h, fill=False, edgecolor="#b02318", linewidth=1.2))
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()


def slug(name: str) -> str:
    return slugify(Path(name).stem)


__all__ = ["ProfilWorkspace", "REPORT_FIELDS", "REVIEW", "profile_state", "result_contract", "texts"]
