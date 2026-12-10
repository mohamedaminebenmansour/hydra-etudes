"""DXF cartouche (title block) from the project identity, put on copies of the drawings.

`fields(project, ouvrage, piece)` gives the rows of config/exchange.yaml `cartouche.rows`;
`stamp(src, dest, rows)` writes a copy of the DXF with a framed table under the drawing,
right-aligned, sized from the drawing extents (any unit). The original drawing is not changed.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Sequence
from pathlib import Path

import ezdxf
import ezdxf.bbox
import ezdxf.recover

from hydra_etudes.config import load_config
from hydra_etudes.echange.base import cfg
from hydra_etudes.projet.model import Project


def fields(p: Project, ouvrage: str = "", piece: str = "", date: str = "") -> list[tuple[str, str]]:
    c = cfg()["cartouche"]
    missions = load_config("projects")["missions"]
    values = {
        "maitre_ouvrage": p.maitre_ouvrage,
        "name": p.name,
        "ouvrage": ouvrage,
        "mission": f"{p.mission} – {missions.get(p.mission, '')}".rstrip(" –"),
        "piece": piece,
        "date": date or _dt.date.today().isoformat(),
        "revision": c["revision"],
    }
    return [(r["label"], str(values.get(r["key"], ""))) for r in c["rows"]]


def stamp(src: Path, dest: Path, rows: Sequence[tuple[str, str]]) -> Path:
    """Copy of `src` with the cartouche; returns `dest`."""
    c = cfg()["cartouche"]
    try:
        doc = ezdxf.readfile(src)
    except ezdxf.DXFStructureError:
        doc, _ = ezdxf.recover.readfile(src)
    msp = doc.modelspace()
    box = ezdxf.bbox.extents(msp, fast=True)
    if box.has_data:
        (x0, y0), (x1, y1) = (box.extmin.x, box.extmin.y), (box.extmax.x, box.extmax.y)
    else:
        x0, y0, x1, y1 = 0.0, 0.0, 100.0, 100.0
    size = max(x1 - x0, y1 - y0, 1e-6)
    w = size * float(c["width_fraction"])
    rh = size * float(c["row_height_fraction"])
    th = size * float(c["text_fraction"])
    gap = size * float(c["gap_fraction"])
    lines = [*rows, ("", c["notice"])]
    h = rh * len(lines)
    right, top = x1, y0 - gap
    left, bottom = right - w, top - h
    if c["layer"] not in doc.layers:
        doc.layers.add(c["layer"], color=7)
    att = {"layer": c["layer"]}
    msp.add_lwpolyline(
        [(left, bottom), (right, bottom), (right, top), (left, top)], close=True, dxfattribs=att
    )
    split = left + w * 0.32
    msp.add_line((split, bottom + rh), (split, top), dxfattribs=att)
    for i, (label, value) in enumerate(lines):
        y = top - (i + 1) * rh
        if i < len(lines) - 1:
            msp.add_line((left, y), (right, y), dxfattribs=att)
        base = y + (rh - th) / 2
        if label:
            msp.add_text(label, height=th, dxfattribs={**att, "insert": (left + th, base)})
            msp.add_text(value, height=th, dxfattribs={**att, "insert": (split + th, base)})
        else:
            msp.add_text(
                value, height=th, dxfattribs={**att, "insert": (left + th, base), "color": 1}
            )
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(dest)
    return dest
