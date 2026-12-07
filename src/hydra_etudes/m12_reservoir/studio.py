"""Studio JSON of a new reservoir study (spec_M12 §4, spec_M12_llm §5): routes /api/reservoir/...

No engineering here: the views read the files of `python -m hydra_etudes nouveau-reservoir`
(outputs/nouveau-reservoir-<name>/: results.json, trace.json and the justification files). The JSON
is kept in this process until a file of the folder changes. The texts written without a model come
from assistant.review / assistant.explain with the rules (stored results only, no model, no
network). « Relancer » runs the same CLI in a separate process, only on an explicit POST.
PROTOTYPE, not for construction.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import docx
import yaml

from hydra_etudes import assistant
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError
from hydra_etudes.m12_reservoir import intake
from hydra_etudes.m12_reservoir.optimise_outputs import PREFIX, folder_name
from hydra_etudes.pipeline import slugify
from hydra_etudes.previews import PREVIEWS, text_preview
from hydra_etudes.serialize import step_contract
from hydra_etudes.trace import CalcStep
from hydra_etudes.trace_links import input_links
from hydra_etudes.ui_data import translate

Json = dict[str, Any]
ROOT = Path(__file__).resolve().parents[3]
NAME = re.compile(rf"{PREFIX}[a-z0-9-]+")
DAY = re.compile(r"M11\.RES\.(\w+)\.(\d\d)h\.(V|p|c)$")
LOG_LINES = 12  # last lines of the log of a « Relancer » run shown in the views

_cache: dict[str, tuple[tuple[tuple[str, int, int], ...], Json]] = {}
_lock = threading.Lock()


def texts() -> Json:
    return load_config("ui_fr")["reservoir"]


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _signature(folder: Path) -> tuple[tuple[str, int, int], ...]:
    """Name, modification time and size of every file of the study folder (cache key)."""
    return tuple(
        (p.name, p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(folder.iterdir())
        if p.is_file()
    )


def command(path: str | None = None) -> str:
    t = texts()
    return t["command"].format(path=path or t["demo_input"])


def studies(out_root: Path) -> list[str]:
    """Study folders of out_root that hold a results.json (newest first)."""
    root = Path(out_root)
    if not root.is_dir():
        return []
    found = [p for p in root.iterdir()
             if p.is_dir() and NAME.fullmatch(p.name) and (p / "results.json").is_file()]  # fmt: skip
    found.sort(key=lambda p: -(p / "results.json").stat().st_mtime)
    demo = folder_name(texts()["demo_input"])
    found.sort(key=lambda p: p.name != demo)  # the demo study first when it exists
    return [p.name for p in found]


def index_contract(out_root: Path) -> Json:
    """Studies on disk; without any: the message and the command to type."""
    t = texts()
    names = studies(out_root)
    rows = []
    for n in names:
        try:
            r = json.loads((Path(out_root) / n / "results.json").read_text(encoding="utf-8"))
            title = r.get("projet", {}).get("nom", n)
        except (OSError, ValueError):
            title = n
        rows.append({"name": n, "title": title})
    return {
        "studies": rows,
        "messages": [] if rows else [t["messages"]["none"], t["messages"]["run_hint"]],
        "commands": [] if rows else [command()],
        "prototype": t["prototype"],
        "common": t["common"],
        "questions": t["views"]["questions"],  # the Questions view works without any study
    }


def _folder(name: str, out_root: Path) -> Path:
    """Folder of the study `name`: only names listed on disk can be reached."""
    t = texts()["messages"]
    if not NAME.fullmatch(name):
        raise NetworkError(404, [t["unknown"].format(name=name)])
    folder = Path(out_root) / name
    if not (folder / "results.json").is_file():
        raise NetworkError(404, [t["no_results"].format(name=name)], [command()])
    return folder


def study_contract(name: str, out_root: Path) -> Json:
    """Whole JSON of the study `name` (NetworkError in French when it cannot be read)."""
    folder = _folder(name, out_root)
    sig = _signature(folder)
    key = str(folder.resolve())
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
        try:
            out = build(name, folder)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            msg = texts()["messages"]["unreadable"].format(name=name, error=exc)
            raise NetworkError(422, [msg], [command()]) from exc
        _cache[key] = (sig, out)
        return out


def _elements(steps: Mapping[str, CalcStep], checks: list[str], cfg: Json) -> list[Json]:
    """M2 elements of the chosen variant (levels and sizes = inputs of its M2.EL steps, drawing
    only) with the checks of each one (prefixes of ui_fr.yaml reservoir.elements)."""
    out = []
    names = []
    for sid in steps:
        m = re.fullmatch(r"M2\.EL\.(\w+)\.A", sid)
        if m:
            names.append(m.group(1))
    for name in names:
        rule, i = None, ""
        for key, r in cfg.items():
            m = re.fullmatch(re.escape(key).replace(r"\{i\}", r"(\d+)"), name)
            if m:
                rule, i = r, (m.group(1) if m.groups() else "")
                break
        if rule is None:
            continue
        prefixes = [p.replace("{i}", i) for p in rule["checks"]]
        z = steps.get(f"M2.EL.{name}.z")
        out.append({
            "name": name,
            "label": rule["label"].replace("{i}", i),
            "shape": rule["shape"],
            "dims": dict(steps[f"M2.EL.{name}.A"].inputs),
            "z0": z.inputs.get("z_b") if z else None,
            "z1": z.inputs.get("z_t") if z else None,
            "steps": [f"M2.EL.{name}.A", f"M2.EL.{name}.V", f"M2.EL.{name}.z"],
            "checks": [c for c in checks if c.startswith(tuple(prefixes))],
        })  # fmt: skip
    return out


def _value(steps: Mapping[str, CalcStep], sid: str) -> Any:
    s = steps.get(sid)
    return s.value if s is not None else None


def _day(steps: Mapping[str, CalcStep]) -> Json | None:
    """Hourly volume, pumping and consumption of the M11 simulation (first case), with step ids."""
    rows: dict[str, dict[str, dict[str, str]]] = {}
    for sid in steps:
        m = DAY.fullmatch(sid)
        if m:
            rows.setdefault(m.group(1), {}).setdefault(m.group(2), {})[m.group(3)] = sid
    if not rows:
        return None
    case, hours = next(iter(rows.items()))
    out: Json = {"case": case, "hours": [], "V": [], "p": [], "c": [], "ids": []}
    for h, ids in hours.items():
        out["hours"].append(int(h))
        for k in ("V", "p", "c"):
            out[k].append(_value(steps, ids[k]) if k in ids else None)
        out["ids"].append(ids)
    return out


def build(name: str, folder: Path) -> Json:
    t = texts()
    results = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    trace = folder / "trace.json"
    raw = json.loads(trace.read_text(encoding="utf-8"))["steps"] if trace.is_file() else []
    steps = [CalcStep.model_validate(s) for s in raw]
    by_id = {s.id: s for s in steps}
    links = input_links(steps, {}, [])
    contract_steps = {}
    for s in steps:
        title = translate(s.title, "check_titles") if s.check else s.title
        contract_steps[s.id] = step_contract(s, links[s.id], title if title != s.title else None)
    checks = [s.id for s in steps if s.check is not None]
    project = assistant.demo_project_for(name)
    review = assistant.review(results, raw, project, provider=assistant.RULES)
    paragraphs = assistant.explain(assistant.compact(results, project), provider=assistant.RULES)
    for rows in ("classement", "pareto", "finalistes", "variantes"):
        for r in results.get(rows, []):
            r.pop("cle", None)  # long key of the cache, not shown
    for r in (results.get("moins_chere_par_type") or {}).values():
        if r:
            r.pop("cle", None)
    for s in results.get("sensibilite", []):
        s.pop("key", None)
        s["steps"] = [i for i in by_id if i.startswith(f"M12.SENS.F{s['finalist']}.{s['case']}.")]
    files = []
    for f in t["files"]:
        p = folder / f["name"]
        if p.is_file():
            files.append({
                **f, "size": p.stat().st_size,
                "url": f"/api/reservoir/{name}/files/{f['name']}",
                "preview": f"/api/reservoir/{name}/preview/{f['name']}"
                if p.suffix in PREVIEWS or p.suffix in DOCS else None,
            })  # fmt: skip
    mtime = datetime.fromtimestamp((folder / "results.json").stat().st_mtime)
    ok = sum(1 for s in steps if s.check is not None and s.check.ok)
    return {
        "meta": {
            "name": name,
            "title": results.get("projet", {}).get("nom", name),
            "date": mtime.strftime("%d/%m/%Y %H:%M"),
            "notice": results.get("notice"),
            "prototype": t["prototype"],
            "labels": t["views"],
            "common": t["common"],
            "modules": t["modules"],
            "types": t["types"],
            "assistant": t["assistant"],
            "presentation": t["presentation"],
            "step_groups": t["steps"],
            "command": command(),
            "checks_ok": ok,
            "checks_ko": len(checks) - ok,
            "n_steps": len(steps),
            "lifecycle_years": load_config("costs")["reservoir"]["lifecycle"]["years"],
        },
        "results": results,
        "elements": _elements(by_id, checks, t["elements"]),
        "columns": {k: _value(by_id, f"M2.GEO.COL.{k}") for k in ("r_base", "r_top", "z_top")},
        "geometry": {k: _value(by_id, f"M2.GEO.{k}") for k in ("D", "Hw", "Hp", "e_wall", "H")},
        "day": _day(by_id),
        "review": review,
        "paragraphs": [p.model_dump(mode="json") for p in paragraphs],
        "files": files,
        "steps": contract_steps,
    }


# --------------------------------------------------------------------------- #
# Files and previews (only the files of ui_fr.yaml reservoir.files, in the study folder)
# --------------------------------------------------------------------------- #


def docx_preview(path: Path) -> Json:
    """Text of a Word file: headings, paragraphs, tables as rows (display only)."""
    d = docx.Document(str(path))
    blocks: list[Json] = []
    body = d.element.body
    paragraphs = {p._p: p for p in d.paragraphs}
    tables = {tb._tbl: tb for tb in d.tables}
    for child in body.iterchildren():
        if child in paragraphs:
            p = paragraphs[child]
            if not p.text.strip():
                continue
            style = (p.style.name if p.style is not None else "") or ""
            level = int(style.rsplit(" ", 1)[1]) if re.fullmatch(r"Heading \d", style) else 0
            blocks.append({"kind": "heading" if level else "p", "level": level, "text": p.text})
        elif child in tables:
            rows = [[c.text for c in r.cells] for r in tables[child].rows]
            blocks.append({"kind": "table", "rows": rows})
    limit = load_config("outputs")["preview"]["max_lines"]
    return {"type": "docx", "blocks": blocks[:limit], "shown": min(len(blocks), limit),
            "total": len(blocks)}  # fmt: skip


DOCS: dict[str, Callable[[Path], Json]] = {".docx": docx_preview, ".csv": text_preview}


def file_path(name: str, file: str, out_root: Path) -> Path:
    folder = _folder(name, out_root)
    known = {f["name"] for f in texts()["files"]}
    path = folder / file
    if file not in known or not path.is_file():
        raise NetworkError(404, [texts()["messages"]["no_file"]])
    return path


def preview(name: str, file: str, out_root: Path) -> Json:
    path = file_path(name, file, out_root)
    build_preview = PREVIEWS.get(path.suffix) or DOCS.get(path.suffix)
    if build_preview is None:
        raise NetworkError(404, [texts()["messages"]["no_preview"]])
    return build_preview(path)


# --------------------------------------------------------------------------- #
# « Relancer »: the CLI in another process, only on an explicit POST
# --------------------------------------------------------------------------- #


def _launch(path: Path, out_root: Path, log: Path) -> Any:
    """`python -m hydra_etudes nouveau-reservoir <path> --out <out_root>` in the background."""
    out = log.open("w", encoding="utf-8")
    cmd = [sys.executable, "-m", "hydra_etudes", "nouveau-reservoir", str(path),
           "--out", str(out_root)]  # fmt: skip
    return subprocess.Popen(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)


class Runner:
    """One run at a time. `launch(path, out_root, log)` returns an object with poll()."""

    def __init__(self, out_root: Path, launch: Callable[[Path, Path, Path], Any] = _launch) -> None:
        self.out_root, self.launch = Path(out_root), launch
        self.job: Json | None = None
        self.lock = threading.Lock()

    def _inputs(self) -> Path:
        d = self.out_root / texts()["inputs_folder"]
        d.mkdir(parents=True, exist_ok=True)
        return d

    def input_for(self, body: Mapping[str, Any]) -> Path:
        """Input file of the run: the demo input; a copy of the base study input with `changes`
        (« what if » of the assistant); or a project confirmed in the Questions view."""
        t = texts()["messages"]
        if not isinstance(body, Mapping):
            raise NetworkError(422, [t["body"]])
        project, changes = body.get("project"), body.get("changes")
        if project is None and not changes:
            return ROOT / texts()["demo_input"]
        if project is not None:
            if not isinstance(project, Mapping):
                raise NetworkError(422, [t["body"]])
            raw = dict(project)
            nom = (raw.get("projet") or {}).get("nom", {})
            given = nom.get("value", "") if isinstance(nom, Mapping) else nom
            stem = f"projet-{slugify(str(given)) or 'sans-nom'}"
            source = t["source_intake"]
            for items in raw.values():
                if isinstance(items, dict):
                    for a in items.values():
                        if isinstance(a, dict) and a.get("origin") == "user" and not a.get("source"):
                            a["source"] = source
        else:
            if not isinstance(changes, Mapping):
                raise NetworkError(422, [t["body"]])
            base = str(body.get("base") or folder_name(texts()["demo_input"]))
            src = self._base_input(base)
            raw = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
            qs = {q.id: q for q in intake.questions()}
            for qid, value in changes.items():
                if qid not in qs:
                    raise NetworkError(422, [t["invalid"].format(error=qid)])
                raw.setdefault(qs[qid].group, {})[qid] = {
                    "value": value, "origin": "user", "source": t["source_change"]}
            stem = f"{src.stem}-si"
        try:
            intake.parse(raw, stem)
        except ValueError as exc:
            raise NetworkError(422, [t["invalid"].format(error=exc)]) from None
        path = self._inputs() / f"{stem.replace('-', '_')}.yaml"
        path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    def _base_input(self, base: str) -> Path:
        demo = ROOT / texts()["demo_input"]
        for p in [*sorted(demo.parent.glob("*.yaml")), *sorted(self._inputs().glob("*.yaml"))]:
            if folder_name(p) == base:
                return p
        raise NetworkError(404, [texts()["messages"]["unknown"].format(name=base)])

    def start(self, body: Mapping[str, Any]) -> Json:
        t = texts()["messages"]
        with self.lock:
            if self.job and self.job["proc"].poll() is None:
                raise NetworkError(409, [t["busy"].format(study=self.job["study"])])
            path = self.input_for(body)
            study = folder_name(path)
            log = self._inputs() / f"{path.stem}.log"
            self.job = {"proc": self.launch(path, self.out_root, log), "study": study,
                        "log": log, "t0": time.monotonic(),
                        "command": command(self._shown(path))}  # fmt: skip
            clear_cache()
            return {**self.status(), "message": t["started"].format(study=study)}

    @staticmethod
    def _shown(path: Path) -> str:
        try:
            return path.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return str(path)

    def status(self) -> Json:
        t = texts()["messages"]
        job = self.job
        if job is None:
            return {"running": False, "study": None, "message": t["idle"], "log": []}
        code = job["proc"].poll()
        elapsed = round(time.monotonic() - job["t0"])
        try:
            lines = job["log"].read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        if code is None:
            msg = t["running"].format(study=job["study"], elapsed=elapsed)
        elif code == 0:
            msg = t["done"].format(study=job["study"])
        else:
            msg = t["failed"].format(study=job["study"], code=code)
        return {"running": code is None, "study": job["study"], "returncode": code,
                "elapsed_s": elapsed, "command": job["command"], "message": msg,
                "log": lines[-LOG_LINES:] if code not in (None, 0) else []}  # fmt: skip
