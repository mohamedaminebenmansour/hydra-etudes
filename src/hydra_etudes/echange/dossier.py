"""Dossier of a mission (APS, APD, EXE): one zip with what the bureau d'études hands over.

00_bordereau_d_envoi.xlsx (the list of the pieces), 00_projet/ (the .hydra project, the values,
the BPU for the missions that need it), then one folder per ouvrage with the output files of its
last run kept for the mission (config/exchange.yaml `dossier.missions`). DXF copies get the
cartouche; the run folders are not changed. Nothing is calculated here.
"""

from __future__ import annotations

import datetime as _dt
import tempfile
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from hydra_etudes.config import load_config
from hydra_etudes.echange import cartouche
from hydra_etudes.echange.base import cfg, get
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


def pieces(repo: ProjectRepository, pid: str, mission: str) -> list[tuple[str, Path]]:
    """(folder in the zip, file) of the ouvrages' outputs kept for `mission`."""
    d = cfg()["dossier"]
    if mission not in d["missions"]:
        raise ProjectError(f"mission {mission!r} inconnue ({', '.join(d['missions'])})")
    keep = {s.lower() for s in d["missions"][mission]}
    p = repo.load(pid)
    out: list[tuple[str, Path]] = []
    for i, o in enumerate(p.ouvrages, start=1):
        root = repo.outputs(pid) / o.id
        if not root.is_dir():
            continue
        for f in sorted(root.rglob("*")):
            if f.is_file() and f.suffix.lower() in keep:
                rel = f.relative_to(root).as_posix()
                out.append((f"{i:02d}_{o.id}/{rel}", f))
    return out


def build(
    repo: ProjectRepository, pid: str, mission: str | None = None, dest: Path | None = None
) -> Path:
    d = cfg()["dossier"]
    p = repo.load(pid)
    mission = mission or p.mission
    items = pieces(repo, pid, mission)
    if not items:
        raise ProjectError("aucun fichier de calcul : lancer d'abord le calcul des ouvrages")
    today = _dt.date.today().isoformat()
    names = {o.id: o.name or o.id for o in p.ouvrages}
    dest = (
        Path(dest)
        if dest
        else repo.outputs(pid) / "_dossier" / d["file"].format(project=pid, mission=mission)
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows: list[list[str]] = []
    with tempfile.TemporaryDirectory() as t, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        tmp = Path(t)
        proj = tmp / "00_projet"
        proj.mkdir()
        extra: list[tuple[str, Path]] = []
        if d["project_files"].get("hydra"):
            extra.append(("00_projet/" + f"{pid}.hydra", repo.export_archive(pid, proj)))
        if d["project_files"].get("valeurs"):
            for f in get("valeurs_xlsx").write(repo, p, proj):
                extra.append((f"00_projet/{f.name}", f))
        prix = d["project_files"].get("prix") or []
        if prix is True or mission in prix:
            for f in get("prix_xlsx").write(repo, p, proj):
                extra.append((f"00_projet/{f.name}", f))
        stamped = tmp / "dxf"
        for arc, f in [*extra, *items]:
            src = f
            oid = arc.split("/", 1)[0].split("_", 1)[-1]
            if f.suffix.lower() == ".dxf" and d["stamp_dxf"]:
                rows_ = cartouche.fields(p, names.get(oid, ""), f.name, today)
                src = cartouche.stamp(f, stamped / arc, rows_)
            z.write(src, arc)
            ouvrage = "" if arc.startswith("00_projet/") else names.get(oid, oid)
            nature = d["natures"].get(f.suffix.lower(), f.suffix.lstrip("."))
            rows.append([str(len(rows) + 1), f.stem, ouvrage, arc, nature, mission, today])
        wb = Workbook()
        ws = wb.active
        ws.title = "Bordereau"
        missions = load_config("projects")["missions"]
        ws.append([f"{p.name} — {p.maitre_ouvrage} — {mission} ({missions.get(mission, '')})"])
        ws["A1"].font = Font(bold=True)
        ws.append(d["bordereau_headers"])
        for c in ws[2]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append(r)
        for col, w in zip("ABCDEFG", (5, 34, 24, 60, 24, 8, 12), strict=True):
            ws.column_dimensions[col].width = w
        bord = tmp / d["bordereau"]
        wb.save(bord)
        z.write(bord, d["bordereau"])
    return dest
