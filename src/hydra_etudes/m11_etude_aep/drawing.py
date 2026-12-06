"""Schematic synoptic DXF of an AEP network (spec_M11 §3): borehole, rising main, reservoir, nodes,
pipes with DE / PN / length, standpipes. Not to scale: the tree is laid out as the Studio scheme
(layout.tree_layout), 1 drawing unit = 1 m on paper at 1/1000 (1 mm). Display only: config
etude_aep.yaml `outputs.drawing`."""

from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf.document import Drawing
from ezdxf.enums import TextEntityAlignment
from ezdxf.layouts import BaseLayout

from hydra_etudes.m11_etude_aep.bundle import AepBundle
from hydra_etudes.m11_etude_aep.layout import tree_layout

Point = tuple[float, float]


def _text(msp: BaseLayout, text: str, at: Point, h: float, layer: str = "AEP_TEXTE",
          align: TextEntityAlignment = TextEntityAlignment.LEFT) -> None:  # fmt: skip
    msp.add_text(text, height=h, dxfattribs={"layer": layer}).set_placement(at, align=align)


def node_points(b: AepBundle) -> dict[str, Point]:
    """Position of each node on the drawing (reservoir at the origin, rows downwards)."""
    d, net = b.cfg["drawing"], b.study.network
    slots = tree_layout(net.input.nodes, net.input.pipes, net.input.reservoir,
                        b.acfg["studio"]["min_edge_share"])  # fmt: skip
    return {nid: (s.x * d["width_m"], -s.row * d["row_pitch_m"]) for nid, s in slots.items()}


def build(b: AepBundle) -> Drawing:
    d, st = b.cfg["drawing"], b.study
    net, raw = st.network, st.project.raw
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6  # metres
    for name, color in d["layers"].items():
        doc.layers.add(name, color=color)
    msp = doc.modelspace()
    h, hs, r = d["text_height_m"], d["small_text_m"], d["node_radius_m"]
    pts = node_points(b)
    dyn, sta = net.cases["dynamic"], net.cases["static"]
    pipes = {p.id: p for p in net.input.pipes}

    # pipes: down from the parent, then along the row of the child
    for pid, res in dyn.pipes.items():
        (x0, y0), (x1, y1) = pts[res.upstream], pts[res.downstream]
        msp.add_lwpolyline([(x0, y0), (x0, y1), (x1, y1)], dxfattribs={"layer": "AEP_CONDUITE"})
        c = net.classes[pid]
        _text(msp, f"C{pid} DE{c.de_mm} PN{c.pn}", (x0 + 4 * r, y1 + 1.0), hs)
        _text(msp, f"L = {pipes[pid].length_m:.2f} m  Q = {res.Q_m3_s * 1000:.2f} L/s",
              (x0 + 4 * r, y1 - 1.0 - hs), hs)  # fmt: skip

    # nodes and standpipes (nodes with a demand in the dynamic case)
    demand = net.input.demands_l_s["dynamic"]
    for nid, (x, y) in pts.items():
        if nid == net.input.reservoir:
            continue
        msp.add_circle((x, y), r, dxfattribs={"layer": "AEP_NOEUD"})
        n, s = dyn.nodes[nid], sta.nodes[nid]
        _text(msp, f"N{nid}", (x, y + r + 2.4), h, "AEP_NOEUD", TextEntityAlignment.CENTER)
        t = 2.5 * r
        below = y - r - 0.6 - t  # under the standpipe symbol, drawn or not
        _text(msp, f"Z {n.H_m - n.P_m:.2f}  Pd {n.P_m:.2f}  Ps {s.P_m:.2f}",
              (x + 1.0, below - 2 * hs - 2.4), hs)  # fmt: skip
        if demand.get(nid, 0.0) > 0:
            msp.add_lwpolyline([(x - t / 2, below), (x + t / 2, below), (x, y - r - 0.6)],
                               close=True, dxfattribs={"layer": "AEP_BORNE"})  # fmt: skip
            _text(msp, f"BF {demand[nid]:.2f} L/s", (x + 1.0, below - hs - 1.0), hs, "AEP_BORNE")

    # reservoir
    res_cfg = raw.get("reservoir") or {}
    x, y = pts[net.input.reservoir]
    w, hh = 10.0, 7.0
    msp.add_lwpolyline([(x - w, y - hh / 2), (x, y - hh / 2), (x, y + hh / 2), (x - w, y + hh / 2)],
                       close=True, dxfattribs={"layer": "AEP_RESERVOIR"})  # fmt: skip
    _text(msp, f"RÉSERVOIR N{net.input.reservoir}", (x - w / 2, y + hh / 2 + 1.5), h,
          "AEP_RESERVOIR", TextEntityAlignment.CENTER)  # fmt: skip
    _text(
        msp,
        f"V utile {res_cfg.get('volume_useful_m3', '-')} m3 ; radier "
        f"{res_cfg.get('base_level_m', '-')} ; trop-plein {res_cfg.get('overflow_level_m', '-')}",
        (x - w / 2, y - hh / 2 - hs - 1.5),
        hs,
        "AEP_RESERVOIR",
        TextEntityAlignment.CENTER,
    )

    # borehole and rising main (schematic: not to scale)
    src, main = raw.get("source") or {}, raw.get("rising_main") or {}
    bx = x - w - d["source_offset_m"]
    msp.add_circle((bx, y), 3.0, dxfattribs={"layer": "AEP_FORAGE"})
    msp.add_line((bx - 3.0, y - 3.0), (bx + 3.0, y + 3.0), dxfattribs={"layer": "AEP_FORAGE"})
    msp.add_line((bx - 3.0, y + 3.0), (bx + 3.0, y - 3.0), dxfattribs={"layer": "AEP_FORAGE"})
    _text(msp, f"FORAGE {src.get('name', '')}", (bx, y + 5.0), h, "AEP_FORAGE",
          TextEntityAlignment.CENTER)  # fmt: skip
    _text(msp, f"TN {src.get('ground_level_m', '-')} ; Q {st.pumping.q_l_s:.2f} L/s",
          (bx, y - 5.0 - hs), hs, "AEP_FORAGE", TextEntityAlignment.CENTER)  # fmt: skip
    msp.add_line((bx + 3.0, y), (x - w, y), dxfattribs={"layer": "AEP_REFOULEMENT"})
    variants = " ou ".join(v.label for v in st.pumping.variants.values())
    _text(msp, f"REFOULEMENT L = {main.get('length_m', '-')} m", (bx + 5.0, y + 1.2), hs,
          "AEP_REFOULEMENT")  # fmt: skip
    _text(msp, variants, (bx + 5.0, y - 1.2 - hs), hs * 0.8, "AEP_REFOULEMENT")

    # title block below the scheme
    low = min(p[1] for p in pts.values()) - 3 * d["row_pitch_m"] / 2
    lines = [
        (b.cfg["notice"], 2 * h),
        (b.cfg["notice_en"], h),
        (f"{b.cfg['note']['title']} – {st.title} – synoptique du réseau (sans échelle)", h),
        (f"Source : {st.source}", hs),
        (
            "Légende : C = conduite (DE / PN / longueur, débit du cas dynamique) ; N = nœud "
            "(Z cote, Pd pression dynamique, Ps pression statique, m) ; BF = point de puisage",
            hs,
        ),
        (f"Date : {b.date}", hs),
    ]
    yy = low
    for text, size in lines:
        _text(msp, text, (bx - 5.0, yy), size, "AEP_CARTOUCHE")
        yy -= 1.8 * size
    doc.set_modelspace_vport(height=abs(yy) + 40.0, center=(d["width_m"] / 2, yy / 2))
    return doc


def write_dxf(b: AepBundle, path: Path) -> None:
    build(b).saveas(path)
