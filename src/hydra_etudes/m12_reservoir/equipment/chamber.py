"""Valve chamber (chambre des vannes): the Composite of the equipment lines. PROTOTYPE.

`design(inp)` -> (ChamberResult, steps M12.CHAMBER.*). Lines from valve_chamber.yaml `lines`
(registry of lines.py), repeated per cell when `per_cell`. Layout: parallel lines across the
width, the longest line sets the length:
  W_int = 2 c_w + sum(DN) + (n - 1) g,   L_int = max(L_line) + 2 c_e,   H_int = headroom.
Quantities: concrete of walls and slabs, fittings by kind and DN, hatch, ladder.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

from .lines import SEC, ChamberInput, Ctx, LineDesign, line_class


class BoqItem(BaseModel):
    label: str
    dn_mm: int | None
    count: int


class ChamberResult(BaseModel):
    lines: list[LineDesign]
    L_int_m: float
    W_int_m: float
    H_int_m: float
    concrete_m3: float
    ladder: bool
    hatch_m: tuple[float, float]
    boq: list[BoqItem]
    all_ok: bool


def design(
    inp: ChamberInput, *, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[ChamberResult, list[CalcStep]]:
    cfgs = dict(cfgs or {})
    for name in ("valve_chamber", "hydraulics", "durability"):
        cfgs.setdefault(name, load_config(name))
    rec = Recorder("M12", "reservoir plan R2 (valve_chamber.yaml)")
    cx = Ctx(inp, cfgs, rec)
    vc, lay = cx.vc, cx.vc["layout"]

    lines: list[LineDesign] = []
    for role in vc["lines"]:
        obj = line_class(role)()
        cells = range(1, inp.n_cells + 1) if obj.per_cell and inp.n_cells > 1 else [None]
        for cell in cells:
            lines.append(obj.design(cx, cell))

    dns = {f"DN_{i + 1}": ln.dn_mm / 1000 for i, ln in enumerate(lines)}
    w = rec(
        "CHAMBER.W",
        SEC,
        "Largeur intérieure de la chambre (lignes parallèles)",
        "W = 2 * c_w + somme(DN) + (n - 1) * g",
        {"c_w": lay["wall_clearance_m"], "g": lay["line_gap_m"], "n": len(lines), **dns},
        lambda c_w, g, n, **d: 2 * c_w + sum(d.values()) + (n - 1) * g,
        "m",
        "valve_chamber.yaml layout (DEMO)",
    )
    lens = {f"L_{i + 1}": ln.length_m for i, ln in enumerate(lines)}
    length = rec(
        "CHAMBER.L",
        SEC,
        "Longueur intérieure de la chambre (ligne la plus longue)",
        "L = max(L_i) + 2 * c_e",
        {"c_e": lay["end_clearance_m"], **lens},
        lambda c_e, **ls: max(ls.values()) + 2 * c_e,
        "m",
        "valve_chamber.yaml layout (DEMO)",
    )
    h = lay["headroom_m"]
    t, ts = lay["wall_thickness_m"], lay["slab_thickness_m"]
    v_c = rec(
        "CHAMBER.Vc",
        SEC,
        "Béton de la chambre (voiles, radier, dalle)",
        "Vc = 2 * (L + W + 2 * t) * t * H + 2 * (L + 2 * t) * (W + 2 * t) * t_s",
        {"L": length, "W": w, "t": t, "H": h, "t_s": ts},
        lambda L, W, t, H, t_s: 2 * (L + W + 2 * t) * t * H + 2 * (L + 2 * t) * (W + 2 * t) * t_s,
        "m3",
    )
    ladder = inp.floor_depth_m > lay["ladder_from_depth_m"]
    rec.info(
        "CHAMBER.access",
        SEC,
        "Accès à la chambre",
        f"trappe {lay['hatch_m'][0]:.2f} x {lay['hatch_m'][1]:.2f} m"
        + (", échelle fixe" if ladder else "")
        + " ; armoires électriques hors du sous-sol ; "
        "plan d'eau visible depuis la chambre",
        "SVGW W6 9.2, 9.10",
    )

    counts: Counter[tuple[str, int]] = Counter()
    for ln in lines:
        for f in ln.fittings:
            counts[(f.label, f.dn_mm)] += f.count
    boq = [BoqItem(label=k[0], dn_mm=k[1], count=n) for k, n in sorted(counts.items())]
    boq.append(BoqItem(label="trappe d'accès", dn_mm=None, count=1))
    if ladder:
        boq.append(BoqItem(label="échelle fixe", dn_mm=None, count=1))
    return ChamberResult(
        lines=lines,
        L_int_m=length,
        W_int_m=w,
        H_int_m=h,
        concrete_m3=v_c,
        ladder=ladder,
        hatch_m=tuple(lay["hatch_m"]),
        boq=boq,
        all_ok=all(ln.ok for ln in lines),
    ), rec.steps
