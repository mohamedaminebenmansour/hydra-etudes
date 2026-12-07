"""DXF of the chosen variant of a new reservoir (spec_M12 §0 step 10, step N8): plan_variante.dxf.
PROTOTYPE, not for construction. Units m (1 drawing unit = 1 m), z = 0 at the ground.

- shaft: the M7 drawing of the château d'eau (`m7_drawing.build`, section + plan of raft and shaft),
  from the M2 / M5 / M6 results of the chosen variant;
- columns: vertical section through the axis (columns, bracing rings, radial beams, ring beam
  under the tank, tank of M7, footings + tie beams or ring raft, ground line) + plan (tank outline,
  columns at the base and at the top, bracing ring, footings or ring raft);
- ground / semi-buried: section (raft, wall, partition, roof, water, ground line, water table) +
  plan (raft, wall, partition).
Same six layers as M7 (outputs.yaml `drawing`); French texts: reservoir_outputs.yaml `drawing`.
Geometry read from the M2 result of the chosen variant only: no calculation here.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.document import Drawing
from ezdxf.layouts import Modelspace

from hydra_etudes import m7_drawing as m7
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.report_bundle import ReportBundle

Point = tuple[float, float]


def _new(dcfg: Mapping[str, Any]) -> Drawing:
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6  # metres
    for name in m7.LAYERS:
        lc = dcfg["layers"][name]
        doc.layers.add(name, color=lc["color"], linetype=lc["linetype"])
    return doc


def _dim(msp: Modelspace, p1: Point, p2: Point, base: Point, angle: float, th: float) -> None:
    ov = {
        "dimtxt": th,
        "dimasz": th,
        "dimexe": th / 2,
        "dimexo": th / 2,
        "dimdec": 2,
        "dimlfac": 1.0,
    }
    msp.add_linear_dim(
        base=base, p1=p1, p2=p2, angle=angle, override=ov, dxfattribs={"layer": "DIMENSIONS"}
    ).render()


def _poly(msp: Modelspace, pts: list[Point], layer: str = "CONCRETE") -> None:
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})


def _title(msp: Modelspace, b: ReportBundle, g: Any, y: float, dcfg: Mapping[str, Any]) -> None:
    rcfg, th, h = b.cfg["drawing"], dcfg["text_height_m"], dcfg["title_height_m"]
    lines = [
        (f"{rcfg['title']} - {rcfg['elevation']}", h),
        (b.chosen_row["variante"] if b.chosen_row else "", th),
        (rcfg["subtitle"].format(V=g.V_useful_m3, D=g.D_m, Hw=g.Hw_m) + f"  -  {b.date}", th),
        (b.cfg["notice_dxf"], h),
    ]
    for text, size in lines:
        m7._text(msp, text, (0.0, y), size, "TOP_CENTER")
        y -= 2.5 * size


def _tank(msp: Modelspace, b: ReportBundle, g: Any, th: float) -> dict[str, Any]:
    """Tank of M7 (bottom slab, ring beams, wall, roof) and the water; returns the elements."""
    el = {e["name"]: e for e in g.model_dump(mode="json")["elements"]}
    m7.container(msp, el, g.R_int_m, g.roof_type)
    m7.water(msp, g.R_int_m, g.z_floor_m, g.z_floor_m + g.Hw_m, th, b.cfg["drawing"]["water"])
    return el


def _levels(msp: Modelspace, zs: list[float], x: float, th: float) -> None:
    for z in zs:
        m7._text(msp, f"{z:+.2f}", (x, z), th * 0.8, "MIDDLE_LEFT")


# --------------------------------------------------------------------------- #
# Shaft: M7
# --------------------------------------------------------------------------- #


def _shaft(b: ReportBundle, dcfg: Mapping[str, Any]) -> Drawing:
    d = b.design
    rc = (b.chosen.get("cfgs") or {}).get("rc_design") or load_config("rc_design")
    results = {
        "M2": d.geometry.model_dump(mode="json"),
        "M5": d.rc.model_dump(mode="json"),
        "M6": d.foundation.model_dump(mode="json"),
        "hypotheses": {
            "cover_water_m": rc["cover"]["water_m"],
            "cover_other_m": rc["cover"]["other_m"],
            "cover_foundation_m": rc["cover"]["foundation_m"],
        },
        "meta": {"date": b.date},
    }
    doc = m7.build(results, {"drawing": dcfg})
    g = d.geometry
    y = g.raft_depth_m * -1 - 4 * dcfg["dim_offset_m"] - 7 * dcfg["title_height_m"]
    _title(doc.modelspace(), b, g, y, dcfg)
    return doc


# --------------------------------------------------------------------------- #
# Columns
# --------------------------------------------------------------------------- #


def _columns(b: ReportBundle, dcfg: Mapping[str, Any]) -> Drawing:
    g = b.design.geometry
    lab = b.cfg["drawing"]["labels"]
    th, off = dcfg["text_height_m"], dcfg["dim_offset_m"]
    doc = _new(dcfg)
    msp = doc.modelspace()
    el = _tank(msp, b, g, th)
    col, dc = el["columns"], g.column_d_m
    z0, z1 = col["z_bottom_m"], col["z_top_m"]
    r0, r1 = g.radius_at(z0), g.radius_at(z1)
    for s in (1, -1):  # the two columns of the section plane
        _poly(
            msp,
            [
                (s * r0 - dc / 2, z0),
                (s * r0 + dc / 2, z0),
                (s * r1 + dc / 2, z1),
                (s * r1 - dc / 2, z1),
            ],
        )
    z_lab = 0.5 * (max(z0, 0.0) + (g.bracing_z_m[0] if g.bracing_z_m else z1))  # first panel
    m7._text(
        msp,
        lab["columns"].format(d=dc, n=g.n_columns, f=g.columns_batter),
        (g.radius_at(z_lab) + dc + 0.5, z_lab),
        th,
        "MIDDLE_LEFT",
    )
    for j, zj in enumerate(g.bracing_z_m, start=1):
        rj = g.radius_at(zj)
        m7._rect(msp, -rj, rj, zj - g.brace_h_m / 2, zj + g.brace_h_m / 2, "CONCRETE")
        m7._text(
            msp,
            lab["ring"].format(j=j, b=g.brace_b_m, h=g.brace_h_m),
            (rj + dc + 0.5, zj),
            th,
            "MIDDLE_LEFT",
        )
    if "radial_beams" in el:
        rb = el["radial_beams"]
        m7._rect(msp, -r1, r1, rb["z_bottom_m"], rb["z_top_m"], "CONCRETE")
    rbm = el["bottom_ring_beam"]
    m7._text(
        msp,
        lab["ring_beam"].format(b=g.ring_b_m, h=g.ring_h_m),
        (g.R_int_m + g.ring_b_m + 0.5, rbm["z_bottom_m"]),
        th,
        "MIDDLE_LEFT",
    )
    if g.column_foundation == "ring_raft":
        f = el["ring_raft"]
        w, t = f["dims"]["w"], f["dims"]["t"]
        text = lab["ring_raft"].format(b=w, t=t)
    else:
        f = el["footings"]
        w, t = f["dims"]["B"], f["dims"]["t"]
        text = lab["footing"].format(b=w, t=t)
        if "tie_beams" in el:
            tb = el["tie_beams"]
            m7._rect(msp, -(r0 - w / 2), r0 - w / 2, tb["z_bottom_m"], tb["z_top_m"], "CONCRETE")
    for s in (1, -1):
        m7._rect(msp, s * r0 - w / 2, s * r0 + w / 2, f["z_bottom_m"], f["z_top_m"], "CONCRETE")
    m7._text(msp, text, (r0 + w / 2 + 0.5, f["z_bottom_m"]), th, "MIDDLE_LEFT")
    half = max(r0 + w / 2, g.D_ext_m / 2)
    _ground(msp, b, half, th)
    z_top = g.z_top_m
    m7._line(msp, (0.0, f["z_bottom_m"] - 1.0), (0.0, z_top + 1.0), "AXIS")
    _dim(msp, (-g.R_int_m, g.z_floor_m), (g.R_int_m, g.z_floor_m), (0.0, z_top + off), 0, th)
    _dim(msp, (-r0, f["z_bottom_m"]), (r0, f["z_bottom_m"]), (0.0, f["z_bottom_m"] - off), 0, th)
    x_left = -half
    _dim(msp, (x_left, 0.0), (x_left, g.z_floor_m), (x_left - 2 * off, 0.0), 90, th)
    _dim(msp, (x_left, f["z_bottom_m"]), (x_left, z_top), (x_left - 3 * off, 0.0), 90, th)
    _levels(msp, [f["z_bottom_m"], 0.0, *g.bracing_z_m, g.z_floor_m, z_top], half + 8.0, th)
    _title(msp, b, g, f["z_bottom_m"] - 4 * off, dcfg)

    # plan
    cx, cy = half * 2 + dcfg["plan_gap_m"] + 8.0, f["z_bottom_m"] + half + 2.0
    n = g.n_columns
    msp.add_circle((cx, cy), g.D_ext_m / 2, dxfattribs={"layer": "CONCRETE"})
    angles = [2 * math.pi * k / n for k in range(n)]
    top = [(cx + r1 * math.cos(a), cy + r1 * math.sin(a)) for a in angles]
    _poly(msp, top)  # bracing ring / ring beam line between the columns
    for a in angles:
        c, s_ = math.cos(a), math.sin(a)
        msp.add_circle((cx + r0 * c, cy + r0 * s_), dc / 2, dxfattribs={"layer": "CONCRETE"})
        if g.column_foundation == "footings":
            u = [(-w / 2, -w / 2), (w / 2, -w / 2), (w / 2, w / 2), (-w / 2, w / 2)]
            _poly(
                msp, [(cx + r0 * c + x * c - y * s_, cy + r0 * s_ + x * s_ + y * c) for x, y in u]
            )
    if g.column_foundation == "ring_raft":
        for rad in (r0 - w / 2, r0 + w / 2):
            msp.add_circle((cx, cy), rad, dxfattribs={"layer": "CONCRETE"})
    m7._line(msp, (cx - half - 0.5, cy), (cx + half + 0.5, cy), "AXIS")
    m7._line(msp, (cx, cy - half - 0.5), (cx, cy + half + 0.5), "AXIS")
    _dim(msp, (cx - r0, cy), (cx + r0, cy), (cx, cy - half - off), 0, th)
    m7._text(msp, b.cfg["drawing"]["plan"], (cx, cy + half + off), th * 1.5, "BOTTOM_CENTER")
    return doc


def _ground(msp: Modelspace, b: ReportBundle, half: float, th: float) -> None:
    m7._line(msp, (-half - 2.0, 0.0), (half + 2.0, 0.0), "AXIS")
    m7._text(msp, b.cfg["drawing"]["ground"], (-half - 2.0, 0.1), th, "BOTTOM_LEFT")


# --------------------------------------------------------------------------- #
# Ground / semi-buried
# --------------------------------------------------------------------------- #


def _ground_tank(b: ReportBundle, dcfg: Mapping[str, Any]) -> Drawing:
    g = b.design.geometry
    lab = b.cfg["drawing"]["labels"]
    th, off = dcfg["text_height_m"], dcfg["dim_offset_m"]
    doc = _new(dcfg)
    msp = doc.modelspace()
    el = _tank(msp, b, g, th)
    raft = el["raft"]
    dr = raft["dims"]["D"]
    m7._rect(msp, -dr / 2, dr / 2, raft["z_bottom_m"], raft["z_top_m"], "CONCRETE")
    if "partition" in el:
        p = el["partition"]
        e = p["dims"]["e"]
        m7._rect(msp, -e / 2, e / 2, p["z_bottom_m"], p["z_top_m"], "CONCRETE")
        m7._text(msp, lab["partition"].format(e=e), (0.2, p["z_bottom_m"] + 0.3), th)
    half = max(dr / 2, g.D_ext_m / 2)
    _ground(msp, b, half, th)
    z_gw = -g.groundwater_depth_m
    m7._line(msp, (-half - 2.0, z_gw), (half + 2.0, z_gw), "WATER")
    m7._text(
        msp, f"{b.cfg['drawing']['water_table']} {z_gw:+.2f}", (half + 2.2, z_gw), th, "MIDDLE_LEFT"
    )
    wall = el["wall"]
    m7._text(
        msp,
        lab["wall"].format(e=g.e_wall_m),
        (g.R_int_m + g.e_wall_m + 0.5, 0.5 * (wall["z_bottom_m"] + wall["z_top_m"])),
        th,
        "MIDDLE_LEFT",
    )
    m7._text(
        msp,
        lab["raft"].format(d=dr, t=raft["dims"]["t"]),
        (dr / 2 + 0.5, raft["z_bottom_m"]),
        th,
        "MIDDLE_LEFT",
    )
    z_top = g.z_top_m
    zb = min(raft["z_bottom_m"], z_gw)
    m7._line(msp, (0.0, zb - 1.0), (0.0, z_top + 1.0), "AXIS")
    _dim(msp, (-g.R_int_m, g.z_floor_m), (g.R_int_m, g.z_floor_m), (0.0, z_top + off), 0, th)
    _dim(
        msp,
        (-dr / 2, raft["z_bottom_m"]),
        (dr / 2, raft["z_bottom_m"]),
        (0.0, raft["z_bottom_m"] - off),
        0,
        th,
    )
    _dim(msp, (-half, g.z_floor_m), (-half, g.z_floor_m + g.Hw_m), (-half - off, 0.0), 90, th)
    _dim(msp, (-half, raft["z_bottom_m"]), (-half, z_top), (-half - 2 * off, 0.0), 90, th)
    _levels(msp, [raft["z_bottom_m"], g.z_floor_m, 0.0, z_top], half + 6.0, th)
    _title(msp, b, g, zb - 4 * off, dcfg)

    cx, cy = half * 2 + dcfg["plan_gap_m"] + 6.0, raft["z_bottom_m"] + half + 2.0
    for rad in (dr / 2, g.R_int_m + g.e_wall_m, g.R_int_m):
        msp.add_circle((cx, cy), rad, dxfattribs={"layer": "CONCRETE"})
    if "partition" in el:
        e = el["partition"]["dims"]["e"]
        m7._rect(msp, cx - g.R_int_m, cx + g.R_int_m, cy - e / 2, cy + e / 2, "CONCRETE")
    m7._line(msp, (cx - half - 0.5, cy), (cx + half + 0.5, cy), "AXIS")
    m7._line(msp, (cx, cy - half - 0.5), (cx, cy + half + 0.5), "AXIS")
    _dim(msp, (cx - dr / 2, cy), (cx + dr / 2, cy), (cx, cy - half - off), 0, th)
    m7._text(msp, b.cfg["drawing"]["plan"], (cx, cy + half + off), th * 1.5, "BOTTOM_CENTER")
    return doc


def build(b: ReportBundle) -> Drawing:
    """DXF of the chosen variant (ValueError: no compliant variant)."""
    if not b.chosen:
        raise ValueError("no chosen variant: no drawing")
    dcfg = load_config("outputs")["drawing"]
    kind = b.design.geometry.support_type
    if kind == "shaft":
        return _shaft(b, dcfg)
    if kind == "columns":
        return _columns(b, dcfg)
    return _ground_tank(b, dcfg)


def write_dxf(b: ReportBundle, path: Path) -> Path:
    build(b).saveas(path)
    return path
