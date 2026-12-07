"""M7: DXF drawing of the château d'eau (spec_outputs §2), ezdxf, units m.

Vertical section through the axis (x = radius, y = level, 0 = ground) + plan of
the raft and shaft. Geometry from M2, bar labels from M5/M6, covers from the
study hypotheses. Six layers: CONCRETE, REBAR, WATER, AXIS, DIMENSIONS, TEXT.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.document import Drawing
from ezdxf.layouts import Modelspace

from hydra_etudes.config import load_config
from hydra_etudes.models import StudyResult

LAYERS = ("CONCRETE", "REBAR", "WATER", "AXIS", "DIMENSIONS", "TEXT")
Point = tuple[float, float]


def _rect(msp: Modelspace, x0: float, x1: float, z0: float, z1: float, layer: str) -> None:
    msp.add_lwpolyline([(x0, z0), (x1, z0), (x1, z1), (x0, z1)], close=True,
                       dxfattribs={"layer": layer})  # fmt: skip


def _both_sides(msp: Modelspace, x0: float, x1: float, z0: float, z1: float, layer: str) -> None:
    """Annular element: one rectangle on each side of the axis."""
    _rect(msp, x0, x1, z0, z1, layer)
    _rect(msp, -x1, -x0, z0, z1, layer)


def _line(msp: Modelspace, a: Point, b: Point, layer: str) -> None:
    msp.add_line(a, b, dxfattribs={"layer": layer})


def _text(msp: Modelspace, s: str, at: Point, h: float, align: str = "LEFT") -> None:
    from ezdxf.enums import TextEntityAlignment

    msp.add_text(s, height=h, dxfattribs={"layer": "TEXT"}).set_placement(
        at, align=TextEntityAlignment[align]
    )


def container(msp: Modelspace, el: Mapping[str, Any], r_int: float, roof_type: str) -> None:
    """Section of the tank: bottom slab, ring beams and wall (those present), roof (flat slab or
    dome arcs springing on the top ring beam). el: M2 elements by name (JSON)."""
    if "bottom_slab" in el:
        bs = el["bottom_slab"]
        _rect(msp, -bs["dims"]["D"] / 2, bs["dims"]["D"] / 2, bs["z_bottom_m"], bs["z_top_m"],
              "CONCRETE")  # fmt: skip
    for name, w in (("bottom_ring_beam", "b"), ("wall", "e"), ("top_ring_beam", "b")):
        if name not in el:
            continue
        x = el[name]
        _both_sides(msp, r_int, r_int + x["dims"][w], x["z_bottom_m"], x["z_top_m"], "CONCRETE")
    roof = el["roof"]
    if roof_type == "flat":
        d_roof = roof["dims"]["D"]
        _rect(msp, -d_roof / 2, d_roof / 2, roof["z_bottom_m"], roof["z_top_m"], "CONCRETE")
    else:  # dome: intrados and extrados arcs, springing on the top ring beam
        r_d, f_d, t_d = roof["dims"]["R_d"], roof["dims"]["f_d"], roof["dims"]["t"]
        centre = (0.0, roof["z_bottom_m"] + f_d - r_d)
        for rad in (r_d, r_d + t_d):
            half = math.degrees(math.asin(min(1.0, r_int / rad)))
            msp.add_arc(centre, rad, 90 - half, 90 + half, dxfattribs={"layer": "CONCRETE"})


def water(msp: Modelspace, r_int: float, z_floor: float, z_w: float, th: float,
          label: str = "Water level") -> None:  # fmt: skip
    """Hatched water body, water line and its level."""
    hatch = msp.add_hatch(color=ezdxf.const.BYLAYER, dxfattribs={"layer": "WATER"})
    hatch.set_pattern_fill("ANSI31", color=ezdxf.const.BYLAYER, scale=0.05)
    hatch.paths.add_polyline_path([(-r_int, z_floor), (r_int, z_floor), (r_int, z_w),
                                   (-r_int, z_w)], is_closed=True)  # fmt: skip
    _line(msp, (-r_int, z_w), (r_int, z_w), "WATER")
    _text(msp, f"{label} +{z_w:.2f}", (0.0, z_w + th * 0.5), th, "BOTTOM_CENTER")


def _bar_label(results: Mapping[str, Any], module: str, key: str, prefix: str) -> str:
    for e in results[module][key]:
        if e["element"].startswith(prefix):
            return str(e["bars"]["label"])
    return ""


def build(
    results: Mapping[str, Any], cfg: Mapping[str, Any] | None = None, warning: str = ""
) -> Drawing:
    """DXF document from StudyResult.results (pure: no file I/O); `warning` in the title block."""
    dcfg = (cfg or load_config("outputs"))["drawing"]
    th, dim_off = dcfg["text_height_m"], dcfg["dim_offset_m"]
    g = results["M2"]
    hyp = results["hypotheses"]
    el = {e["name"]: e for e in g["elements"]}

    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6  # metres
    for name in LAYERS:
        lc = dcfg["layers"][name]
        doc.layers.add(name, color=lc["color"], linetype=lc["linetype"])
    msp = doc.modelspace()

    r_int, e_w = g["R_int_m"], g["e_wall_m"]
    z_floor, hw = g["z_floor_m"], g["Hw_m"]

    # ---- concrete -----------------------------------------------------------
    raft = el["raft"]
    dr = raft["dims"]["D"]
    _rect(msp, -dr / 2, dr / 2, raft["z_bottom_m"], raft["z_top_m"], "CONCRETE")
    sh = el["shaft"]
    rs_ext = sh["dims"]["D_ext"] / 2
    rs_int = rs_ext - sh["dims"]["t"]
    _both_sides(msp, rs_int, rs_ext, sh["z_bottom_m"], sh["z_top_m"], "CONCRETE")
    container(msp, el, r_int, g["roof_type"])
    bs = el["bottom_slab"]

    # ---- water --------------------------------------------------------------
    z_w = z_floor + hw
    water(msp, r_int, z_floor, z_w, th)

    # ---- axis and ground ---------------------------------------------------
    z_top = g["z_top_m"]
    _line(msp, (0.0, raft["z_bottom_m"] - 1.0), (0.0, z_top + 1.0), "AXIS")
    _line(msp, (-dr / 2 - 2.0, 0.0), (dr / 2 + 2.0, 0.0), "AXIS")

    # ---- schematic bars ----------------------------------------------------
    c_w, c_o, c_f = hyp["cover_water_m"], hyp["cover_other_m"], hyp["cover_foundation_m"]
    wall = el["wall"]
    for s in (1, -1):
        for x in (r_int + c_w, r_int + e_w - c_w):
            _line(msp, (s * x, z_floor), (s * x, wall["z_top_m"]), "REBAR")
        for x in (rs_int + c_o, rs_ext - c_o):
            _line(msp, (s * x, sh["z_bottom_m"]), (s * x, sh["z_top_m"]), "REBAR")
    for z in (bs["z_bottom_m"] + c_w, bs["z_top_m"] - c_w):
        _line(msp, (-r_int + c_w, z), (r_int - c_w, z), "REBAR")
    for z in (raft["z_bottom_m"] + c_f, raft["z_top_m"] - c_f):
        _line(msp, (-dr / 2 + c_f, z), (dr / 2 - c_f, z), "REBAR")
    x_lab = max(dr / 2, r_int + e_w) + 0.5
    labels = [
        (wall["z_bottom_m"] + 0.5 * hw, "Wall hoop (band 1): "
         + _bar_label(results, "M5", "elements", "wall hoop band 1")),
        (wall["z_bottom_m"] + 0.2 * hw, "Wall vertical: "
         + _bar_label(results, "M5", "elements", "wall vertical")),
        (bs["z_bottom_m"] - 0.6, "Bottom slab (top): "
         + _bar_label(results, "M5", "elements", "bottom slab (top")),
        (bs["z_bottom_m"] - 1.2, "Bottom slab (bottom): "
         + _bar_label(results, "M5", "elements", "bottom slab (bottom")),
        (0.5 * (sh["z_bottom_m"] + sh["z_top_m"]), "Shaft vertical: "
         + _bar_label(results, "M5", "elements", "shaft")),
        (raft["z_top_m"] + 0.3, "Raft top: " + _bar_label(results, "M6", "steel", "raft (top")),
        (raft["z_bottom_m"] - 0.6, "Raft bottom: "
         + _bar_label(results, "M6", "steel", "raft (bottom")),
    ]  # fmt: skip
    for z, s in labels:
        _text(msp, s, (x_lab, z), th)

    # ---- dimensions --------------------------------------------------------
    # dimlfac = 1: drawing units are m (the default EZDXF style measures in cm)
    ov = {"dimtxt": th, "dimasz": th, "dimexe": th / 2, "dimexo": th / 2, "dimdec": 2,
          "dimlfac": 1.0}  # fmt: skip
    attrs = {"layer": "DIMENSIONS"}

    def dim(p1: Point, p2: Point, base: Point, angle: float) -> None:
        msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, override=ov,
                           dxfattribs=attrs).render()  # fmt: skip

    dim((-r_int, z_floor), (r_int, z_floor), (0.0, z_top + dim_off), 0)
    dim((-dr / 2, raft["z_bottom_m"]), (dr / 2, raft["z_bottom_m"]),
        (0.0, raft["z_bottom_m"] - dim_off), 0)  # fmt: skip
    x_left = -max(dr / 2, r_int + e_w)
    dim((-r_int, z_floor), (-r_int, z_w), (x_left - dim_off, 0.0), 90)
    dim((x_left, 0.0), (x_left, z_floor), (x_left - 2 * dim_off, 0.0), 90)
    dim((x_left, raft["z_bottom_m"]), (x_left, z_top), (x_left - 3 * dim_off, 0.0), 90)

    # ---- levels and title --------------------------------------------------
    for z in (raft["z_bottom_m"], 0.0, z_floor, wall["z_top_m"], z_top):
        _text(msp, f"{z:+.2f}", (-x_left + 0.3, z), th * 0.8, "MIDDLE_LEFT")
    meta = results.get("meta", {})
    y_title = raft["z_bottom_m"] - 4 * dim_off
    _text(msp, "CHATEAU D'EAU - VERTICAL SECTION", (0.0, y_title), dcfg["title_height_m"],
          "TOP_CENTER")  # fmt: skip
    _text(msp, f"V = {g['V_useful_m3']:.0f} m3, D = {g['D_m']:.2f} m, Hw = {hw:.2f} m, "
          f"H = {g['tower_height_m']:.2f} m  -  {meta.get('date', '')}",
          (0.0, y_title - 1.5 * dcfg["title_height_m"]), th, "TOP_CENTER")  # fmt: skip
    _text(msp, "PROTOTYPE - NOT FOR CONSTRUCTION", (0.0, y_title - 3 * dcfg["title_height_m"]),
          dcfg["title_height_m"], "TOP_CENTER")  # fmt: skip
    if warning:
        _text(msp, warning, (0.0, y_title - 4.5 * dcfg["title_height_m"]),
              dcfg["title_height_m"], "TOP_CENTER")  # fmt: skip

    # ---- plan of raft and shaft -------------------------------------------
    cx = dr / 2 + dcfg["plan_gap_m"] + dr / 2 + 4.0
    cy = raft["z_bottom_m"] + dr / 2 + 2.0
    for rad in (dr / 2, rs_ext, rs_int):
        msp.add_circle((cx, cy), rad, dxfattribs={"layer": "CONCRETE"})
    _line(msp, (cx - dr / 2 - 0.5, cy), (cx + dr / 2 + 0.5, cy), "AXIS")
    _line(msp, (cx, cy - dr / 2 - 0.5), (cx, cy + dr / 2 + 0.5), "AXIS")
    dim((cx - dr / 2, cy), (cx + dr / 2, cy), (cx, cy - dr / 2 - dim_off), 0)
    _text(msp, "PLAN - RAFT AND SHAFT", (cx, cy + dr / 2 + dim_off), th * 1.5, "BOTTOM_CENTER")
    return doc


def write_dxf(study: StudyResult, path: Path) -> Path:
    warning = [f"{study.checks.failed} CHECK(S) NOT OK"] if study.checks.failed else []
    if not study.results["LOOP"]["converged"]:
        warning.append("DESIGN LOOP NOT CONVERGED")
    build(study.results, warning=" - ".join(warning)).saveas(path)
    return path
