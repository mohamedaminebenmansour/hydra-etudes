"""Run an ouvrage of a project with the engine module that already designs it (registry).

One runner per kind of config/projects.yaml `ouvrage_kinds`, registered with `@register(kind)`.
A runner reads the files of inputs/ and the values of the ouvrage, calls the module's entry point
with outputs/<ouvrage id>/ as the output root, and returns a RunSummary. The run happens inside
the project's criteria profile (profiles.profile_config). Values proposed by the AI and not yet
accepted stop the run (the AI fills forms, never results). No engineering here.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.projet import profiles
from hydra_etudes.projet.model import Ouvrage, Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


@dataclass
class RunContext:
    project: Project
    ouvrage: Ouvrage
    inputs: list[Path]  # absolute paths of the ouvrage's files
    out_dir: Path  # outputs/<ouvrage id>/

    def values(self) -> dict[str, Any]:
        return {k: v.value for k, v in self.ouvrage.data.items()}

    def first_input(self, suffixes: Iterable[str] | None = None) -> Path:
        wanted = {s.lower() for s in suffixes} if suffixes else None
        for p in self.inputs:
            if wanted is None or p.suffix.lower() in wanted:
                return p
        raise ProjectError(
            f"ouvrage {self.ouvrage.id!r} : aucun fichier "
            f"{'/'.join(sorted(wanted or []))} dans ses entrées"
        )


@dataclass
class RunSummary:
    ouvrage: str
    kind: str
    folder: Path
    files: list[Path] = field(default_factory=list)
    n_steps: int | None = None
    n_checks: int | None = None
    failed: list[str] = field(default_factory=list)  # step ids of failed checks
    runtime_s: float = 0.0
    profile: str = ""
    notes: list[str] = field(default_factory=list)
    inputs_hash: str = ""  # workflow.inputs_hash at the run: a later change = « à revoir »
    note: str = ""  # 12-chapter note (note_template.yaml), relative to the ouvrage's outputs
    scene: str = ""  # 3D scene (scene3d.yaml), relative to the ouvrage's outputs; "" = no tank
    steps: list[Any] | None = field(default=None, repr=False)  # trace of the run (not in run.json)
    note_source: Any = field(default=None, repr=False)  # NoteSource given by the runner, if any

    def to_json(self) -> dict[str, Any]:
        return {
            "ouvrage": self.ouvrage, "kind": self.kind, "folder": str(self.folder),
            "files": [str(f) for f in self.files], "n_steps": self.n_steps,
            "n_checks": self.n_checks, "failed": self.failed, "runtime_s": round(self.runtime_s, 2),
            "profile": self.profile, "notes": self.notes, "inputs_hash": self.inputs_hash,
            "note": self.note, "scene": self.scene,
        }  # fmt: skip


Runner = Callable[[RunContext], RunSummary]
RUNNERS: dict[str, Runner] = {}


def register(kind: str) -> Callable[[Runner], Runner]:
    def deco(fn: Runner) -> Runner:
        if kind not in load_config("projects")["ouvrage_kinds"]:
            raise KeyError(f"type d'ouvrage {kind!r} absent de config/projects.yaml")
        RUNNERS[kind] = fn
        return fn

    return deco


def _summary(ctx: RunContext, folder: Path, files: Iterable[Path], steps: list[Any] | None,
             **kw: Any) -> RunSummary:  # fmt: skip
    checks = [s for s in steps if s.check is not None] if steps is not None else None
    return RunSummary(
        ouvrage=ctx.ouvrage.id, kind=ctx.ouvrage.kind, folder=folder, files=list(files),
        n_steps=None if steps is None else len(steps),
        n_checks=None if checks is None else len(checks),
        failed=[s.id for s in checks or [] if not s.check.ok], steps=steps, **kw,
    )  # fmt: skip


# --------------------------------------------------------------------------- runners
@register("chateau_eau")
def _chateau(ctx: RunContext) -> RunSummary:
    from hydra_etudes.models import ProjectInput
    from hydra_etudes.pipeline import run_study

    study = run_study(ProjectInput(**ctx.values()), ctx.out_dir)
    folder = ctx.out_dir / study.results["meta"]["slug"]
    files = sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []
    return _summary(ctx, folder, files, study.trace.steps)


@register("nouveau_reservoir")
def _nouveau(ctx: RunContext) -> RunSummary:
    from hydra_etudes.m12_reservoir.optimise_outputs import run_outputs

    r = run_outputs(ctx.first_input([".yaml", ".yml"]), ctx.out_dir)
    return _summary(ctx, r.folder, r.files.values(), r.trace.steps)


@register("conduite_profil")
def _conduite(ctx: RunContext) -> RunSummary:
    from hydra_etudes.m10_reseau.outputs import run_outputs

    r = run_outputs(ctx.first_input([".csv"]), ctx.out_dir, override=pipe_override(ctx.ouvrage))
    return _summary(ctx, r.folder, r.files.values(), r.bundle.trace.steps)


def pipe_override(o: Ouvrage) -> dict[str, Any]:
    """Values typed on a pipe ouvrage (DE, PN, Q, H0, Hs, closure time) -> M10 override.

    They win over the drawing and the DEMO defaults. The M10 origins are user / owner / plan /
    demo: a value imported from a file counts as typed, a configuration default as DEMO.
    """
    from hydra_etudes.m10_reseau.scenarios import UNITS

    m10 = load_config("network_scenarios")["origins"]
    out: dict[str, Any] = {}
    for key, v in o.data.items():
        if key in UNITS:
            origin = v.origin if v.origin in m10 else ("demo" if v.origin == "default" else "user")
            out[key] = {"value": float(v.value), "origin": origin, "detail": v.source}
    return out


@register("profil_import")
def _profil(ctx: RunContext) -> RunSummary:
    from hydra_etudes.m14_profil.run import run_profil

    r = run_profil(ctx.first_input([".pdf", ".dxf", ".dwg", ".csv", ".xlsx"]), ctx.out_dir)
    return _summary(ctx, r.folder, r.files, None,
                    notes=[f"{len(r.pls)} profil(s) lu(s)"])  # fmt: skip


@register("etude_aep")
def _etude(ctx: RunContext) -> RunSummary:
    from hydra_etudes.m11_etude_aep.outputs import run_outputs

    project_yaml = next((p for p in ctx.inputs if p.name == "project.yaml"), None)
    if project_yaml is None:
        raise ProjectError(f"ouvrage {ctx.ouvrage.id!r} : project.yaml absent de ses entrées")
    try:
        r = run_outputs(project_yaml, ctx.out_dir)
    except KeyError as exc:
        raise ProjectError(
            f"ouvrage {ctx.ouvrage.id!r} : étude {exc.args[0]!r} inconnue ; ajouter à ses entrées "
            "un fichier etude.yaml (bloc etude_aep : title, source, hw_exponent, cases, pumping)"
        ) from None
    return _summary(ctx, r.folder, r.files.values(), r.bundle.trace.steps)


@register("reseau_carte")
def _carte(ctx: RunContext) -> RunSummary:
    from hydra_etudes.m13_reseau.outputs import run_outputs

    r = run_outputs(ctx.first_input([".json"]), ctx.out_dir)
    notes = [r.chain.stopped] if r.chain.stopped else []
    return _summary(ctx, r.folder, r.files.values(), r.chain.steps, notes=notes)


@register("reservoir")
def _reservoir(ctx: RunContext) -> RunSummary:
    from hydra_etudes.catalogue import CatalogueError
    from hydra_etudes.catalogue.run import run_type

    values = ctx.values()
    kind = values.pop("type", None)
    if not kind:
        raise ProjectError(f"ouvrage {ctx.ouvrage.id!r} : valeur « type » (réservoir) absente")
    origins = {k: (v.label, v.source) for k, v in ctx.ouvrage.data.items()}
    try:
        r = run_type(str(kind), values, ctx.out_dir, title=ctx.ouvrage.name or ctx.ouvrage.id,
                     origins=origins)  # fmt: skip
    except CatalogueError as exc:
        raise ProjectError(exc.errors) from None
    from hydra_etudes.note.sources import from_catalogue

    return _summary(ctx, r.folder, r.files.values(), r.result.steps, notes=r.result.notes,
                    note_source=(from_catalogue(r), run_section_names(r)))  # fmt: skip


@register("equipement")
def _equipement(ctx: RunContext) -> RunSummary:
    from hydra_etudes.equipement.service import etude
    from hydra_etudes.equipement.sortie import note_source

    src = next((p for p in ctx.inputs if p.suffix.lower() in (".xlsx", ".xlsm")), None)
    if src is None:
        src = next((p for p in ctx.inputs if p.suffix.lower() in (".yaml", ".yml")
                    and not p.name.startswith("validations")), None)  # fmt: skip
    if src is None:
        raise ProjectError(f"ouvrage {ctx.ouvrage.id!r} : aucun bordereau (.xlsx) ni nomenclature (.yaml)")
    val = next((p for p in ctx.inputs if p.name.startswith("validations") and p.suffix.lower() in (".yaml", ".yml")), None)
    e = etude(src, ctx.out_dir, val, projet=ctx.project.name)
    s = _summary(ctx, ctx.out_dir, e.files.values(), e.steps,
                 notes=[f"{sum(1 for a in e.avis if a.statut == 'a_valider')} avis à valider par l'ingénieur"],
                 note_source=note_source(e.nomenclature, e.results, e.avis))  # fmt: skip
    if "scene" in e.files:
        s.scene = e.files["scene"].relative_to(ctx.out_dir).as_posix()
    return s


@register("terrain")
def _terrain(ctx: RunContext) -> RunSummary:
    from hydra_etudes.terrain.calcul import calculer
    from hydra_etudes.terrain.model import read
    from hydra_etudes.terrain.sortie import ecrire, note_source

    reg = read(ctx.first_input([".yaml", ".yml", ".xlsx"]))
    results, total = calculer(reg)
    files = ecrire(reg, results, total, ctx.out_dir)
    steps = [st for r in results for st in r.steps] + total
    return _summary(ctx, ctx.out_dir, files.values(), steps, note_source=note_source(reg, results, total))


def run_section_names(r: Any) -> dict[str, str]:
    from hydra_etudes.catalogue.run import section_names

    return section_names(r.type_key)


# --------------------------------------------------------------------------- note
def write_project_note(p: Project, o: Ouvrage, s: RunSummary, out_dir: Path) -> dict[str, Path]:
    """The 12-chapter note of the ouvrage in outputs/<ouvrage>/ (none for a run without trace),
    then its 3D scene (scene.json, scene.glb) when the trace describes a tank."""
    from hydra_etudes.note import cfg as note_cfg
    from hydra_etudes.note import write_note
    from hydra_etudes.note.sources import files_list, from_steps, with_project

    if s.steps is None:
        return {}
    if s.note_source is not None:
        src, names = s.note_source
    else:
        src, names = from_steps(o.name or o.id, o.kind, s.steps), None
    nc = note_cfg()
    src = with_project(src, p, o)
    src.files = files_list(s.files, out_dir, skip=(nc["file"], nc["json_file"], nc["pdf_file"]))
    files = write_note(src, out_dir, section_names=names)
    s.note = files["note"].relative_to(out_dir).as_posix()
    s.files = [f for f in s.files if f not in files.values()] + list(files.values())
    files.update(write_project_scene(src, s, out_dir))
    return files


def write_project_scene(src: Any, s: RunSummary, out_dir: Path) -> dict[str, Path]:
    """3D scene of a tank from the trace (scene3d); the cartouche is the note's identity."""
    from hydra_etudes.scene3d import build_scene, write_scene

    inputs = [{"label": d.label, "value": d.value, "unit": d.unit, "origin": d.origin,
               "source": d.source, "to_confirm": d.to_confirm} for d in src.data]  # fmt: skip
    scene = build_scene(src.steps, title=src.title, kind=src.kind_label, cartouche=src.identity,
                        inputs=inputs)  # fmt: skip
    if scene is None:
        return {}
    files = write_scene(scene, out_dir)
    s.scene = files["scene"].relative_to(out_dir).as_posix()
    s.files = [f for f in s.files if f not in files.values()] + list(files.values())
    return files


def note_pdf(repo: ProjectRepository, pid: str, oid: str) -> Path:
    """PDF of the last note of the ouvrage (LibreOffice); ProjectError when it cannot be made."""
    from hydra_etudes.note import cfg as note_cfg
    from hydra_etudes.note import to_pdf

    repo.load(pid).ouvrage(oid)
    docx = repo.outputs(pid) / oid / note_cfg()["file"]
    if not docx.is_file():
        raise ProjectError(f"ouvrage {oid!r} : pas encore de note, lancer le calcul")
    pdf = to_pdf(docx)
    if pdf is None:
        raise ProjectError("PDF non créé : LibreOffice (soffice) introuvable sur cet ordinateur ; "
                           "ouvrir la note Word et l'enregistrer en PDF")  # fmt: skip
    return pdf


# --------------------------------------------------------------------------- entry point
def run_ouvrage(repo: ProjectRepository, pid: str, oid: str) -> RunSummary:
    """Run one ouvrage of project `pid`; writes outputs/<oid>/run.json with the summary."""
    p = repo.load(pid)
    o = p.ouvrage(oid)
    errors = [f"{path} : proposé par l'IA, à valider avant le calcul"
              for path in p.pending() if path.startswith((f"{oid}.", "data."))]  # fmt: skip
    errors += repo.check_files(p)
    if errors:
        raise ProjectError(errors)
    runner = RUNNERS.get(o.kind)
    if runner is None:
        raise ProjectError(f"aucun calcul enregistré pour le type {o.kind!r}")
    out_dir = repo.outputs(pid) / oid
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = RunContext(p, o, [repo.inputs(pid) / f for f in o.inputs], out_dir)
    t0 = time.perf_counter()
    with profiles.profile_config(p.criteria_profile):
        s = runner(ctx)
    from hydra_etudes.projet.workflow import inputs_hash

    s.runtime_s, s.profile = time.perf_counter() - t0, p.criteria_profile
    s.inputs_hash = inputs_hash(p, oid)
    write_project_note(p, o, s, out_dir)
    (out_dir / "run.json").write_text(json.dumps(s.to_json(), ensure_ascii=False, indent=1),
                                      encoding="utf-8")  # fmt: skip
    return s
