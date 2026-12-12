"""Project folders and .hydra archives (Repository pattern).

Layout (config/projects.yaml): <root>/<id>/project.yaml, inputs/, outputs/. A .hydra file is a
zip of that folder without outputs/ (results are rebuilt by a run); the scenarios « et si… » are
in it (simulation/<id>.yaml, no result). Reading an archive refuses
absolute paths, '..', links, too many files and too large a content.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import ValidationError

from hydra_etudes.config import load_config
from hydra_etudes.pipeline import slugify
from hydra_etudes.projet.model import FileRef, Project

REPO_ROOT = Path(__file__).resolve().parents[3]


class ProjectError(Exception):
    """A project that cannot be read or written; `errors` = French sentences."""

    def __init__(self, errors: list[str] | str) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("; ".join(self.errors))


def _cfg() -> dict[str, Any]:
    return load_config("projects")


def default_root() -> Path:
    env = os.environ.get("HYDRA_PROJECTS_DIR")
    return Path(env) if env else REPO_ROOT / _cfg()["root_default"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _errors(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in e['loc']) or 'projet'} : {e['msg']}" for e in exc.errors()]


def _scenario_errors(paths: list[Path]) -> list[str]:
    """French errors of the scenario files of an archive (docs/spec_simulation.md §2)."""
    from hydra_etudes.simulation.service import read

    out: list[str] = []
    for f in paths:
        try:
            s = read(f)
        except ProjectError as exc:
            out += [f"{f.name} : {e}" for e in exc.errors]
            continue
        if s.id != f.stem:
            out.append(f"{f.name} : id {s.id!r} différent du nom du fichier")
    return out


class ProjectRepository:
    """All projects under one root folder."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else default_root()

    # ------------------------------------------------------------------ paths
    def folder(self, pid: str) -> Path:
        return self.root / pid

    def inputs(self, pid: str) -> Path:
        return self.folder(pid) / _cfg()["layout"]["inputs"]

    def outputs(self, pid: str) -> Path:
        return self.folder(pid) / _cfg()["layout"]["outputs"]

    def manifest(self, pid: str) -> Path:
        return self.folder(pid) / _cfg()["manifest"]

    # ------------------------------------------------------------------ CRUD
    def ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        name = _cfg()["manifest"]
        return sorted(p.name for p in self.root.iterdir() if (p / name).is_file())

    def list(self) -> list[Project]:
        return [self.load(pid) for pid in self.ids()]

    def exists(self, pid: str) -> bool:
        return self.manifest(pid).is_file()

    def new_id(self, name: str) -> str:
        base = slugify(name)[:56].strip("-") or "projet"
        pid, n = base, 2
        while self.folder(pid).exists():
            pid, n = f"{base}-{n}", n + 1
        return pid

    def create(self, name: str, **fields: Any) -> Project:
        pid = fields.pop("id", None) or self.new_id(name)
        if self.folder(pid).exists():
            raise ProjectError(f"le projet {pid!r} existe déjà")
        try:
            p = Project(id=pid, name=name, **fields)
        except ValidationError as exc:
            raise ProjectError(_errors(exc)) from None
        self.save(p)
        return p

    def load(self, pid: str) -> Project:
        path = self.manifest(pid)
        if not path.is_file():
            raise ProjectError(f"projet {pid!r} introuvable dans {self.root}")
        return self.read_manifest(path, expect_id=pid)

    @staticmethod
    def read_manifest(path: Path, expect_id: str | None = None) -> Project:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ProjectError(f"{path.name} illisible : {exc}") from None
        if not isinstance(raw, dict):
            raise ProjectError(f"{path.name} : un dictionnaire est attendu")
        try:
            p = Project(**raw)
        except ValidationError as exc:
            raise ProjectError(_errors(exc)) from None
        if expect_id and p.id != expect_id:
            raise ProjectError(f"{path} : id {p.id!r} différent du dossier {expect_id!r}")
        return p

    def save(self, p: Project) -> Path:
        folder = self.folder(p.id)
        self.inputs(p.id).mkdir(parents=True, exist_ok=True)
        missing = [f.path for f in p.files if not (self.inputs(p.id) / f.path).exists()]
        if missing:
            raise ProjectError([f"fichier {m!r} absent de inputs/" for m in missing])
        text = yaml.safe_dump(p.to_yaml(), allow_unicode=True, sort_keys=False)
        tmp = folder / (_cfg()["manifest"] + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.manifest(p.id))
        return self.manifest(p.id)

    def delete(self, pid: str) -> None:
        if not self.exists(pid):
            raise ProjectError(f"projet {pid!r} introuvable")
        shutil.rmtree(self.folder(pid))

    # ------------------------------------------------------------------ files
    def add_file(
        self,
        p: Project,
        src: Path,
        *,
        dest: str | None = None,
        kind: str = "",
        origin: str = "imported",
        source: str = "",
    ) -> tuple[Project, list[str]]:
        """Copy a file or a folder into inputs/ and record it. Returns the project and the paths
        added (a folder gives one FileRef per file). Never overwrites a recorded path."""
        src = Path(src)
        if not src.exists():
            raise ProjectError(f"fichier {src} introuvable")
        target = PurePosixPath(dest or src.name)
        items = [(src, target)] if src.is_file() else [
            (f, target / f.relative_to(src).as_posix())
            for f in sorted(src.rglob("*"))
            if f.is_file()
        ]  # fmt: skip
        known = {f.path for f in p.files}
        clash = [str(t) for _, t in items if str(t) in known]
        if clash:
            raise ProjectError([f"{c!r} déjà dans le projet" for c in clash])
        refs = list(p.files)
        added: list[str] = []
        for f, t in items:
            out = self.inputs(p.id) / t
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            refs.append(
                FileRef(
                    path=str(t),
                    kind=kind or f.suffix.lstrip("."),
                    origin=origin,
                    source=source or f.name,
                    sha256=sha256(out),
                )
            )
            added.append(str(t))
        p = p.model_copy(update={"files": refs})
        return p, added

    def check_files(self, p: Project) -> list[str]:
        """Files changed or gone since they were recorded (French sentences)."""
        out = []
        for f in p.files:
            path = self.inputs(p.id) / f.path
            if not path.is_file():
                out.append(f"{f.path} : absent")
            elif f.sha256 and sha256(path) != f.sha256:
                out.append(f"{f.path} : modifié depuis l'import")
        return out

    # ------------------------------------------------------------------ archives
    def export_archive(self, pid: str, dest: Path | None = None) -> Path:
        """project.yaml + inputs/ in a .hydra zip (outputs/ left out)."""
        p = self.load(pid)
        problems = self.check_files(p)
        if problems:
            raise ProjectError(problems)
        dest = (
            Path(dest)
            if dest
            else self.folder(pid).parent / f"{pid}{_cfg()['archive']['extension']}"
        )
        if dest.is_dir():
            dest = dest / f"{pid}{_cfg()['archive']['extension']}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        inputs = _cfg()["layout"]["inputs"]
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(self.manifest(pid), _cfg()["manifest"])
            for f in sorted(p.files, key=lambda f: f.path):
                z.write(self.inputs(pid) / f.path, f"{inputs}/{f.path}")
            sims = load_config("simulation")["folder"]  # definitions only, results are rebuilt
            for s in sorted((self.folder(pid) / sims).glob("*.yaml")):
                z.write(s, f"{sims}/{s.name}")
        return dest

    def import_archive(self, path: Path, *, new_id: str | None = None) -> Project:
        """Unpack a .hydra into a new project folder; the id is kept unless taken (-2, -3...)."""
        path = Path(path)
        cfg = _cfg()
        lim = cfg["archive"]
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ProjectError(f"{path.name} n'est pas un projet .hydra lisible ({exc})") from None
        with z:
            infos = z.infolist()
            errors: list[str] = []
            if len(infos) > lim["max_files"]:
                errors.append(f"trop de fichiers ({len(infos)} > {lim['max_files']})")
            if sum(i.file_size for i in infos) > lim["max_total_mb"] * 1024 * 1024:
                errors.append(f"contenu trop gros (> {lim['max_total_mb']} Mo)")
            inputs = cfg["layout"]["inputs"]
            sims = load_config("simulation")["folder"]
            for i in infos:
                name = i.filename
                parts = PurePosixPath(name).parts
                if name.startswith(("/", "\\")) or ".." in parts or ":" in name or "\\" in name:
                    errors.append(f"chemin refusé dans l'archive : {name!r}")
                elif (i.external_attr >> 16) & 0o170000 == 0o120000:
                    errors.append(f"lien refusé dans l'archive : {name!r}")
                elif len(parts) == 2 and parts[0] == sims and name.endswith(".yaml"):
                    continue  # a scenario « et si… », read and checked below
                elif not i.is_dir() and name != cfg["manifest"] and parts[0] != inputs:
                    errors.append(f"fichier hors de {inputs}/ : {name!r}")
            if cfg["manifest"] not in z.namelist():
                errors.append(f"{cfg['manifest']} absent de l'archive")
            if errors:
                raise ProjectError(errors)
            with tempfile.TemporaryDirectory() as tmp:
                z.extractall(tmp)
                p = self.read_manifest(Path(tmp) / cfg["manifest"])
                pid = new_id or p.id
                if self.folder(pid).exists():
                    pid = self.new_id(pid)
                p = p.model_copy(update={"id": pid})
                problems = []
                for f in p.files:
                    got = Path(tmp) / inputs / f.path
                    if not got.is_file():
                        problems.append(f"{f.path} : absent de l'archive")
                    elif f.sha256 and sha256(got) != f.sha256:
                        problems.append(f"{f.path} : contenu différent de project.yaml")
                scen = sorted((Path(tmp) / sims).glob("*.yaml"))
                problems += _scenario_errors(scen)
                if problems:
                    raise ProjectError(problems)
                self.root.mkdir(parents=True, exist_ok=True)
                unpacked = Path(tmp) / inputs
                if unpacked.is_dir():
                    shutil.copytree(unpacked, self.inputs(pid))
                else:
                    self.inputs(pid).mkdir(parents=True)
                if scen:
                    (self.folder(pid) / sims).mkdir()
                for s in scen:
                    shutil.copy2(s, self.folder(pid) / sims / s.name)
        self.save(p)
        return p
