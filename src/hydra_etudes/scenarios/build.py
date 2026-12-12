"""Build the training pack: every scenario of data/scenarios/scenarios.yaml as a saved project.

For each scenario: create the project (identity, criteria profile), type its values (origin
`demo`, source = the pack), add its ouvrages and their files, import its files through the
exchange adapters (the same code as the Studio's « Importer un fichier »), calculate every
ouvrage (the same runner as the Studio's « Calculer »), export the .hydra. Then the pack folder:

    1_projets/                 <id>.hydra of every scenario (open with « Importer un projet »)
    2_fichiers_a_importer/     <id>/ the files of each scenario, to practise the imports
    3_exercices/               FICHES_EXERCICES.md (values to type) + solutions/<id>.hydra
    4_exemple_dossier/         the APD dossier (zip) of the complete AEP project
    GUIDE_SCENARIOS.md         beginner guide (docs/GUIDE_SCENARIOS.md)
    SCENARIOS.md               list of the scenarios (context, what to learn), French + English
    RESULTATS.md / .json       what each calculation gave here (steps, checks, failed checks)

Outside the engine (no calculation here, only orchestration of existing entry points).
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import REPO_ROOT, ProjectError, ProjectRepository
from hydra_etudes.scenarios import files as F

SCENARIOS_FILE = REPO_ROOT / "data" / "scenarios" / "scenarios.yaml"
GUIDE_FILE = REPO_ROOT / "docs" / "GUIDE_SCENARIOS.md"
PACK_NAME = "hydra-pack-scenarios"


def load(path: Path = SCENARIOS_FILE) -> dict[str, Any]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if doc.get("format") != "hydra_scenarios/1":
        raise ProjectError(f"{path} : format hydra_scenarios/1 attendu")
    ids = [s["id"] for s in doc["scenarios"]]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise ProjectError(f"{path} : identifiants en double {sorted(dup)}")
    return doc


@dataclass
class Result:
    id: str
    title: str
    exercise: bool = False
    runs: list[dict[str, Any]] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    hydra: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors and all(r.get("error") is None for r in self.runs)


# --------------------------------------------------------------------------- one scenario
def _demo(value: Any, source: str, unit: str = "") -> dict[str, Any]:
    """A scenario value: plain = DEMO; {value, origin, source[, unit]} = given origin (real data:
    owner, plan, imported) so that real and invented values stay apart on every screen."""
    if isinstance(value, dict):
        return {"unit": unit, "origin": "demo", "source": source, **value}
    return {"value": value, "unit": unit, "origin": "demo", "source": source}


def _units() -> dict[str, str]:
    from hydra_etudes.echange.base import cfg

    return dict(cfg()["values_sheet"]["besoins_units"])


def _add_reservoir(p: Project, o: Mapping[str, Any], src: str) -> Project:
    from hydra_etudes.catalogue import CatalogueError, form

    try:
        fields = {f.key: f for f in form(o["type"])}
    except CatalogueError as exc:
        raise ProjectError(exc.errors) from None
    p = wf.add_ouvrage(p, "reservoir", o["name"], oid=o["id"])
    p = wf.set_value(p, f"{o['id']}.type", o["type"])
    values = dict(o.get("values") or {})
    unknown = set(values) - set(fields)
    values = {k: v for k, v in values.items()}
    if unknown:
        raise ProjectError(f"{o['id']} : champs inconnus du type {o['type']} : {sorted(unknown)}")
    for key, f in fields.items():
        if key in values:
            p = wf.set_value(p, f"{o['id']}.{key}", _demo(values[key], src, f.unit))
        elif f.default is not None:  # same as the Studio: default, to confirm
            p = wf.set_value(
                p,
                f"{o['id']}.{key}",
                {
                    "value": f.default,
                    "unit": f.unit,
                    "origin": "default",
                    "source": "config/catalogue.yaml",
                },
            )
    return p


def _attach(repo: ProjectRepository, p: Project, oid: str, paths: Iterable[Path]) -> Project:
    for path in paths:
        p = wf.attach_file(repo, p, oid, path.name, path.read_bytes())
        p = _set_file_origin(p, f"{oid}/{path.name}")
    return p


def _set_file_origin(p: Project, rel: str) -> Project:
    files = [
        f.model_copy(update={"origin": "demo", "source": f"pack de formation : {Path(rel).name}"})
        if f.path == rel
        else f
        for f in p.files
    ]
    return p.model_copy(update={"files": files})


def _patched_yaml(src: Path, patch: Mapping[str, Any], source: str) -> str:
    doc = yaml.safe_load(src.read_text(encoding="utf-8"))
    for dotted, value in patch.items():
        block, key = dotted.split(".", 1)
        doc[block][key] = {"value": value, "origin": "demo", "source": source}
    head = "# reservoir_project.yaml du pack de formation (DEMO : lieu réel, valeurs inventées)\n"
    return head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)


def build_project(
    repo: ProjectRepository, sc: Mapping[str, Any], files_dir: Path, source_label: str
) -> tuple[Project, list[str]]:
    """Create scenario `sc` in `repo` (no run). Returns the project and the imports done."""
    src = f"{source_label} ({sc['id']})"
    if sc.get("real"):
        src = sc.get("real_source", "étude réelle publique (data/real/chaamba)")
    p = repo.create(
        sc["title"],
        id=sc["id"],
        maitre_ouvrage=sc["maitre_ouvrage"],
        mission=sc["mission"],
        gouvernorat=sc.get("gouvernorat", ""),
        delegation=sc.get("delegation", ""),
        epsg=sc.get("epsg"),
        criteria_profile=sc.get("profile", "base"),
    )
    units = _units()
    for block, values in (sc.get("data") or {}).items():
        for key, value in values.items():
            p = wf.set_value(p, f"data.{block}.{key}", _demo(value, src, units.get(key, "")))
    for o in sc.get("ouvrages") or []:
        kind = o["kind"]
        if kind == "reservoir":
            p = _add_reservoir(p, o, src)
            continue
        p = wf.add_ouvrage(p, kind, o["name"], oid=o["id"])
        for key, value in (o.get("values") or {}).items():
            p = wf.set_value(p, f"{o['id']}.{key}", _demo(value, src))
        if o.get("files"):
            paths: list[str] = []
            for f in o["files"]:
                srcp = REPO_ROOT / f
                p, added = repo.add_file(
                    p,
                    srcp,
                    dest=f"{o['id']}/{srcp.name}",
                    origin=o.get("files_origin", "imported"),
                    source=f,
                )
                paths += added
            raw = p.model_dump()
            next(x for x in raw["ouvrages"] if x["id"] == o["id"])["inputs"] = paths
            p = Project.model_validate(raw)
        elif kind == "conduite_profil":
            written = F.write_profile_csv(o["profile"], files_dir)
            p = _attach(repo, p, o["id"], written)
        elif kind == "profil_import":
            spec = o["profile"]
            writer = F.write_profile_xlsx if spec.get("format") == "xlsx" else F.write_profile_csv
            p = _attach(repo, p, o["id"], writer(spec, files_dir))
        elif kind == "nouveau_reservoir":
            text = _patched_yaml(REPO_ROOT / o["file_from"], o.get("patch") or {}, src)
            out = files_dir / o.get("file_name", "reservoir_project.yaml")
            files_dir.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            p = _attach(repo, p, o["id"], [out])
    repo.save(p)
    done = _imports(repo, p.id, sc, files_dir)
    _simulations(repo, p.id, sc)
    return repo.load(p.id), done


def _simulations(repo: ProjectRepository, pid: str, sc: Mapping[str, Any]) -> None:
    """Scenarios « et si… » of the pack file (`simulations:`), same format as simulation/<id>.yaml."""
    from hydra_etudes.simulation import Scenario, service

    for s in sc.get("simulations") or []:
        service.enregistrer(repo, pid, Scenario(**s))


def run_simulations(repo: ProjectRepository, pid: str, log: Any = print) -> list[str]:
    """Calculate every saved scenario of a project; returns the French errors (never raised)."""
    from hydra_etudes.simulation import service

    errors = []
    for s in service.lister(repo, pid):
        try:
            c = service.calculer(repo, pid, s.id).comparaison
            log(f"   et si « {s.titre} » : vérifications {c.checks_base[0]}/{c.checks_base[1]} -> "
                f"{c.checks_scenario[0]}/{c.checks_scenario[1]}")  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - one scenario never stops the others
            msg = "; ".join(exc.errors) if isinstance(exc, ProjectError) else f"{type(exc).__name__}: {exc}"
            errors.append(f"{pid} / {s.id} : {msg}")
            log(f"   et si « {s.titre} » : ERREUR {msg}")
    return errors


def _imports(
    repo: ProjectRepository, pid: str, sc: Mapping[str, Any], files_dir: Path
) -> list[str]:
    from hydra_etudes.echange.base import export_files, import_file

    done: list[str] = []
    site, epsg = sc.get("site"), sc.get("epsg")
    for imp in sc.get("imports") or []:
        key, path = imp["adapter"], files_dir / imp["file"]
        if key == "reseau":
            writer = F.write_geojson if path.suffix == ".geojson" else F.write_inp
            writer(imp["network"], site, epsg, path, title=imp.get("ouvrage_name", sc["title"]))
            rep = import_file(repo, pid, key, path, ouvrage_name=imp.get("ouvrage_name"))
        elif key == "points_topo":
            F.write_survey(imp["survey"], site, epsg, path)
            rep = import_file(repo, pid, key, path)
        elif key == "prix_xlsx":
            with tempfile.TemporaryDirectory() as t:
                tpl = export_files(repo, pid, key, Path(t))[0]
                F.fill_bpu(tpl, imp["prices"], path)
            rep = import_file(repo, pid, key, path)
        elif key == "valeurs_xlsx":
            with tempfile.TemporaryDirectory() as t:
                tpl = export_files(repo, pid, key, Path(t))[0]
                F.edit_values(tpl, imp["changes"], path)
            rep = import_file(repo, pid, key, path)
        else:
            raise ProjectError(f"{sc['id']} : import {key!r} non prévu par le pack")
        done.append(f"{key}: {imp['file']} – {' ; '.join(rep.messages) or 'importé'}")
    return done


def _failed_text(st: Any) -> str:
    """« title : criterion (lhs / rhs unit) » of a failed check, for RESULTATS.md."""
    c = st.check
    nums = ""
    if c.lhs is not None and c.rhs is not None:
        nums = f" ({c.lhs:.4g} / {c.rhs:.4g} {c.unit})".replace(" )", ")")
    return f"{st.title} : {c.criterion}{nums}"


def run_all(repo: ProjectRepository, pid: str) -> list[dict[str, Any]]:
    """Calculate every ouvrage, as the Studio's « Calculer » does; an error is kept, not raised."""
    from hydra_etudes.projet.ouvrages import run_ouvrage

    out = []
    for o in repo.load(pid).ouvrages:
        t0 = time.perf_counter()
        try:
            s = run_ouvrage(repo, pid, o.id)
            titles = {st.id: _failed_text(st) for st in s.steps or [] if st.id in set(s.failed)}
            out.append(
                {
                    "ouvrage": o.id,
                    "kind": o.kind,
                    "name": o.name,
                    "n_steps": s.n_steps,
                    "n_checks": s.n_checks,
                    "failed": list(s.failed),
                    "failed_text": titles,
                    "notes": list(s.notes),
                    "runtime_s": round(time.perf_counter() - t0, 1),
                    "error": None,
                    "note": bool(s.note),
                    "scene": bool(s.scene),
                }
            )
        except Exception as exc:  # noqa: BLE001 - reported in RESULTATS, never hidden
            errs = exc.errors if isinstance(exc, ProjectError) else [f"{type(exc).__name__}: {exc}"]
            out.append(
                {
                    "ouvrage": o.id,
                    "kind": o.kind,
                    "name": o.name,
                    "runtime_s": round(time.perf_counter() - t0, 1),
                    "error": errs,
                }
            )
    return out


# --------------------------------------------------------------------------- the pack
def build_pack(
    out: Path,
    *,
    only: Iterable[str] | None = None,
    skip_slow: bool = False,
    run: bool = True,
    zip_it: bool = True,
    log: Any = print,
    source: Path | None = None,
    pack_name: str | None = None,
) -> tuple[Path, list[Result]]:
    doc = load(source or SCENARIOS_FILE)
    name = pack_name or doc.get("pack_name") or PACK_NAME
    wanted = set(only or [])
    scen = [
        s
        for s in doc["scenarios"]
        if (not wanted or s["id"] in wanted) and not (skip_slow and s.get("slow"))
    ]
    pack = Path(out) / name
    if pack.exists():
        shutil.rmtree(pack)
    (pack / "1_projets").mkdir(parents=True)
    (pack / "3_exercices" / "solutions").mkdir(parents=True)
    results: list[Result] = []
    with tempfile.TemporaryDirectory() as t:
        repo = ProjectRepository(Path(t) / "projects")
        for sc in scen:
            r = Result(sc["id"], sc["title"], exercise=bool(sc.get("exercise")))
            files_dir = pack / "2_fichiers_a_importer" / sc["id"]
            log(f"[{sc['id']}] {sc['title']}")
            try:
                _p, r.imports = build_project(repo, sc, files_dir, doc["source_label"])
                if run:
                    r.runs = run_all(repo, sc["id"])
                    for x in r.runs:
                        log(
                            f"   {x['ouvrage']}: "
                            + (
                                f"ERREUR {x['error']}"
                                if x["error"]
                                else f"{x['n_steps']} étapes, {x['n_checks']} vérifications, "
                                f"{len(x['failed'])} en échec ({x['runtime_s']} s)"
                            )
                        )
                dest = pack / ("3_exercices/solutions" if r.exercise else "1_projets")
                r.hydra = str(
                    repo.export_archive(sc["id"], dest / f"{sc['id']}.hydra").relative_to(pack)
                )
                if run and sc.get("imports") and any(x["error"] is None for x in r.runs):
                    from hydra_etudes.echange.dossier import build as dossier

                    z = dossier(repo, sc["id"])
                    (pack / "4_exemple_dossier").mkdir(exist_ok=True)
                    shutil.copy2(z, pack / "4_exemple_dossier" / z.name)
            except Exception as exc:  # noqa: BLE001 - one scenario never stops the pack
                errs = (
                    exc.errors
                    if isinstance(exc, ProjectError)
                    else [f"{type(exc).__name__}: {exc}"]
                )
                r.errors = list(errs)
                log(f"   ERREUR {r.errors}")
            if files_dir.exists() and not any(files_dir.iterdir()):
                files_dir.rmdir()
            results.append(r)
    _write_docs(pack, scen, results, ran=run)
    if not zip_it:
        return pack, results
    z = Path(out) / f"{name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(pack.rglob("*")):
            if f.is_file():
                zf.write(f, f.relative_to(out).as_posix())
    return z, results


# --------------------------------------------------------------------------- texts of the pack
LEVELS = {
    1: ("débutant", "beginner"),
    2: ("intermédiaire", "intermediate"),
    3: ("avancé", "advanced"),
}


def _write_docs(
    pack: Path, scen: list[Mapping[str, Any]], results: list[Result], *, ran: bool
) -> None:
    if GUIDE_FILE.exists():
        shutil.copy2(GUIDE_FILE, pack / GUIDE_FILE.name)
    (pack / "SCENARIOS.md").write_text(scenarios_md(scen, results), encoding="utf-8")
    (pack / "RESULTATS.md").write_text(results_md(results, ran=ran), encoding="utf-8")
    (pack / "RESULTATS.json").write_text(
        json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=1, default=str) + "\n",
        encoding="utf-8",
    )
    ex = [s for s in scen if s.get("exercise")]
    if ex:
        (pack / "3_exercices" / "FICHES_EXERCICES.md").write_text(
            exercises_md(ex), encoding="utf-8"
        )


def _files_of(pack_rel: str, r: Result | None) -> str:
    return r.hydra if r and r.hydra else "—"


def scenarios_md(scen: list[Mapping[str, Any]], results: list[Result]) -> str:
    by = {r.id: r for r in results}
    L = [
        "# Scénarios du pack / Pack scenarios",
        "",
        "> PROTOTYPE – NOT FOR CONSTRUCTION. Lieux réels, **valeurs DEMO inventées** (sauf "
        "Chaâmba, étude publique réelle). / Real places, **invented DEMO values** (except "
        "Chaâmba, a real public study).",
        "",
    ]
    for s in scen:
        fr, en = LEVELS[int(s.get("level", 1))]
        r = by.get(s["id"])
        L += [
            f"## {s['title']}",
            "",
            f"*{s['title_en']}*",
            "",
            f"- **Niveau / level** : {fr} / {en}",
            f"- **Maître d'ouvrage** : {s['maitre_ouvrage']} – **mission** : {s['mission']} – "
            f"**profil de critères** : {s.get('profile', 'base')}",
            f"- **Fichier projet / project file** : `{_files_of(s['id'], r)}`",
        ]
        fdir = f"2_fichiers_a_importer/{s['id']}/"
        if s.get("imports") or any(
            o.get("profile") or o.get("file_from") for o in s.get("ouvrages") or []
        ):
            L.append(f"- **Fichiers à importer / files to import** : `{fdir}`")
        L += [
            "",
            f"**Contexte** : {s['story']}",
            "",
            f"**Context**: {s['story_en']}",
            "",
            "**Ce que vous apprenez** : " + " ; ".join(s.get("learn", [])),
            "",
            "**What you learn**: " + "; ".join(s.get("learn_en", [])),
            "",
        ]
    return "\n".join(L)


def results_md(results: list[Result], *, ran: bool) -> str:
    L = [
        "# Résultats obtenus en construisant le pack / Results when the pack was built",
        "",
        "Après « Calculer », vous devez retrouver ces nombres. Un écart = une valeur changée, ou "
        "un nouveau code. / After « Calculer » you should see these numbers.",
        "",
        "| Scénario | Ouvrage | Étapes | Vérifications | En échec | Temps (s) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in results:
        if r.errors:
            L.append(f"| {r.id} | — | ERREUR : {'; '.join(r.errors)} | | | |")
        if not ran:
            continue
        for x in r.runs:
            if x["error"]:
                L.append(f"| {r.id} | {x['ouvrage']} | ERREUR : {'; '.join(x['error'])} | | | |")
            else:
                failed = len(x["failed"])
                n = [("—" if v is None else v) for v in (x["n_steps"], x["n_checks"])]
                L.append(
                    f"| {r.id} | {x['ouvrage']} | {n[0]} | {n[1]} | {failed} | {x['runtime_s']} |"
                )
    L += ["", "## Vérifications en échec (à lire, c'est voulu pour apprendre) / failing checks", ""]
    for r in results:
        for x in r.runs:
            if x.get("failed"):
                L.append(f"- **{r.id} / {x['ouvrage']}** ({len(x['failed'])}) :")
                for fid in x["failed"][:8]:
                    L.append(f"  - `{fid}` – {x.get('failed_text', {}).get(fid, '')}")
                if len(x["failed"]) > 8:
                    L.append(f"  - … et {len(x['failed']) - 8} autre(s) du même genre")
    L += ["", "## Imports faits / imports done", ""]
    for r in results:
        for i in r.imports:
            L.append(f"- **{r.id}** : {i}")
    return "\n".join(L) + "\n"


def exercises_md(ex: list[Mapping[str, Any]]) -> str:
    from hydra_etudes.catalogue import form

    L = [
        "# Fiches d'exercices / exercise sheets",
        "",
        "Saisir ces projets **à la main** dans le Studio (voir GUIDE_SCENARIOS.md, partie 5). "
        "La solution est dans `solutions/` : importez-la seulement à la fin pour comparer.",
        "",
        "Type these projects **by hand** in the Studio (GUIDE_SCENARIOS.md, part 5). The solution "
        "is in `solutions/`: import it only at the end to compare.",
        "",
    ]
    for s in ex:
        L += [
            f"## {s['title']}",
            "",
            f"*{s['title_en']}*",
            "",
            s["story"],
            "",
            f"*{s['story_en']}*",
            "",
            "**Projet** (étape « Projet ») :",
            "",
            "| Champ | Valeur |",
            "|---|---|",
            f"| Nom | {s['title'].split('– ', 1)[-1]} |",
            f"| Maître d'ouvrage | {s['maitre_ouvrage']} |",
            f"| Mission | {s['mission']} |",
            f"| Gouvernorat | {s.get('gouvernorat', '')} |",
            f"| Délégation | {s.get('delegation', '')} |",
            f"| EPSG | {s.get('epsg', '')} |",
            f"| Profil de critères | {s.get('profile', 'base')} |",
            "",
        ]
        for o in s.get("ouvrages") or []:
            if o["kind"] != "reservoir":
                continue
            fields = {f.key: f for f in form(o["type"])}
            L += [
                f"**Ouvrage** (étape « Ouvrages ») : type « {o['type']} », nom « {o['name']} »",
                "",
                "| Champ | Valeur | Unité |",
                "|---|---:|---|",
            ]
            for k, v in (o.get("values") or {}).items():
                f = fields[k]
                L.append(f"| {f.label} (`{k}`) | {v} | {f.unit} |")
            L.append("")
    return "\n".join(L) + "\n"


def install(pack: Path, repo: ProjectRepository | None = None) -> list[str]:
    """Import every scenario .hydra of the pack into the Studio's projects. A scenario already
    there is left as it is (the engineer may have changed it): delete it in the Studio first to
    get the original back."""
    repo = repo or ProjectRepository()
    done = []
    for h in sorted(pack.glob("1_projets/*.hydra")):
        if not repo.exists(h.stem):
            done.append(repo.import_archive(h).id)
    return done


def default_out() -> Path:
    return REPO_ROOT / "outputs"


def copy_into(pack_zip: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy2(pack_zip, dest / pack_zip.name))


__all__ = ["build_pack", "build_project", "copy_into", "load", "run_all", "run_simulations"]
