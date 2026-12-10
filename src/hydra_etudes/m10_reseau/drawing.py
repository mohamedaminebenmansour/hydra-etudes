"""DXF "profil en long" (spec_M10 §8.1): A3 sheets like the drawings of the design offices.

Model space: every sheet side by side, 1 unit = 1 m along the pipe = 1 mm on paper at 1/1000;
levels are drawn at 1/100 (10 units per metre) above the reference level (PC). One paper layout per
sheet. The grade line is far above the pipe: it has its own panel, at a smaller vertical scale.
Layout, colours and labels: config/network_outputs.yaml `drawing`.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import colors
from ezdxf.document import Drawing
from ezdxf.enums import TextEntityAlignment
from ezdxf.fonts import fonts
from ezdxf.layouts import BaseLayout

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.bundle import (
    NetworkBundle,
    equipment_rows,
    failures,
    import_flags,
    verdict,
)
from hydra_etudes.m10_reseau.equipment import KINDS, level_at

_EPS = 1e-6
STYLE = "HYDRA"
LINE_LAYERS = {
    "line_tn": "TN", "line_projet": "PROJET", "line_piezo": "PIEZO", "line_static": "STATIQUE",
    "line_pn": "LIMITE_PN",
}  # fmt: skip
Point = tuple[float, float]


# --------------------------------------------------------------------------- #
# Sheets and reference levels (pure)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Vertex:
    """Surveyed point, or cut of a very long or very steep interval."""

    pk: float
    low: float  # lowest of the pipe level and of the ground level
    high: float


@dataclass(frozen=True)
class Run:
    """Stretch drawn above one reference level."""

    pk_start: float
    pk_end: float
    pc: float


@dataclass(frozen=True)
class Sheet:
    pk_start: float
    pk_end: float
    runs: tuple[Run, ...]


def _vertices(
    pk: Sequence[float], z: Sequence[float], tn: Sequence[float], length: float, height: float
) -> list[Vertex]:
    out = [Vertex(pk[0], min(z[0], tn[0]), max(z[0], tn[0]))]
    for a in range(len(pk) - 1):
        b = a + 1
        span = max(z[a], z[b], tn[a], tn[b]) - min(z[a], z[b], tn[a], tn[b])
        rise = max(abs(z[b] - z[a]), abs(tn[b] - tn[a]))
        n = max(1, math.ceil((pk[b] - pk[a]) / length - _EPS))
        if span > height:
            n = max(n, math.ceil(rise / max(height - (span - rise), height / 4) - _EPS))
        for k in range(1, n + 1):
            t = k / n
            p, g = z[a] + t * (z[b] - z[a]), tn[a] + t * (tn[b] - tn[a])
            x = pk[b] if k == n else pk[a] + t * (pk[b] - pk[a])
            out.append(Vertex(x, min(p, g), max(p, g)))
    return out


def _runs(v: Sequence[Vertex], frame_m: float, cfg: Mapping[str, Any]) -> tuple[Run, ...]:
    bottom, top = cfg["frame_bottom_m"], cfg["frame_top_m"]

    def reach(a: int, pc: float) -> int:
        """Last vertex that stays in the frame from a (a itself: not even the next one)."""
        b = a
        while b < len(v) and v[b].low >= pc + bottom - _EPS and v[b].high <= pc + frame_m - top:
            b += 1
        return max(b - 1, a)

    out, a = [], 0
    while a < len(v) - 1:
        best: tuple[int, float, float, float] | None = None  # (reach, step, centring, pc)
        for step in (*cfg["pc_steps_m"], cfg["pc_fallback_m"]):
            if best is not None and step == cfg["pc_fallback_m"]:
                break
            base = math.floor(v[a].low / step) * step
            for k in range(math.ceil(frame_m / step) + 1):
                pc = float(base - k * step)
                b = reach(a, pc)
                low, high = min(q.low for q in v[a : b + 1]), max(q.high for q in v[a : b + 1])
                off = -abs((low + high) / 2 - pc - frame_m / 2)  # the best centred of equals
                if b > a and (best is None or (b, step, off) > best[:3]):
                    best = (b, step, off, pc)
        if best is None:  # cannot happen with the cuts of _vertices; the line is then clipped
            best = (a + 1, 0, 0.0, float(math.floor(min(v[a].low, v[a + 1].low) - bottom)))
        out.append(Run(v[a].pk, v[best[0]].pk, best[3]))
        a = best[0]
    return tuple(out)


def plan_sheets(
    pk: Sequence[float], z: Sequence[float], tn: Sequence[float], frame_m: float,
    cfg: Mapping[str, Any],
) -> list[Sheet]:  # fmt: skip
    """Sheets that end on a surveyed point (repeated on the next one), each with its PC runs.

    As few sheets as possible, then about the same length for all of them.
    """
    usable = frame_m - cfg["frame_bottom_m"] - cfg["frame_top_m"] - cfg["pc_fallback_m"]
    longest = float(cfg["sheet_length_m"])
    v = _vertices(pk, z, tn, longest, usable)

    def cuts(length: float) -> list[int]:
        out = [0]
        while out[-1] < len(v) - 1:
            b = out[-1] + 1
            while b + 1 < len(v) and v[b + 1].pk - v[out[-1]].pk <= length + _EPS:
                b += 1
            out.append(b)
        return out

    best = cuts(longest)
    for length in range(int(longest), int((pk[-1] - pk[0]) / (len(best) - 1)) - 1, -1):
        shorter = cuts(length)
        if len(shorter) > len(best):
            break
        best = shorter
    return [
        Sheet(v[a].pk, v[b].pk, _runs(v[a : b + 1], frame_m, cfg))
        for a, b in zip(best, best[1:], strict=False)
    ]


def spread(x: Sequence[float], gap: float, low: float, high: float) -> list[float]:
    """Positions at least `gap` apart, moved as little as possible (vertical texts of close points).

    Crowded texts stay centred on their points; all stay in [low, high] when there is room.
    """
    groups: list[tuple[float, int]] = []  # (sum of x_i - i gap, count)
    for i, v in enumerate(x):
        s, n = v - i * gap, 1
        while groups and groups[-1][0] / groups[-1][1] > s / n:
            s0, n0 = groups.pop()
            s, n = s + s0, n + n0
        groups.append((s, n))
    flat = [s / n for s, n in groups for _ in range(n)]
    limit = high - (len(x) - 1) * gap
    return [max(min(f, limit), low) + i * gap for i, f in enumerate(flat)]


# --------------------------------------------------------------------------- #
# Texts and primitives
# --------------------------------------------------------------------------- #


@cache
def _font(name: str) -> Any:
    return fonts.make_font(name, 1.0)


def text_width(s: str, h: float, font: str) -> float:
    return float(_font(font).text_width(s)) * h


def wrap(s: str, width: float, h: float, font: str) -> list[str]:
    lines: list[str] = []
    for word in s.split():
        if lines and text_width(f"{lines[-1]} {word}", h, font) <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


class Pen:
    """Drawing primitives of one sheet, in sheet coordinates (mm, origin bottom left)."""

    def __init__(self, space: BaseLayout, cfg: Mapping[str, Any], ox: float = 0.0) -> None:
        self.space, self.ox, self.tcfg = space, ox, cfg["text"]

    def at(self, x: float, y: float) -> Point:
        return (self.ox + x, y)

    def line(self, a: Point, b: Point, layer: str) -> None:
        self.space.add_line(self.at(*a), self.at(*b), dxfattribs={"layer": layer})

    def poly(self, pts: Sequence[Point], layer: str, close: bool = False) -> None:
        self.space.add_lwpolyline(
            [self.at(*p) for p in pts], close=close, dxfattribs={"layer": layer}
        )

    def rect(self, x0: float, y0: float, x1: float, y1: float, layer: str) -> None:
        self.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], layer, close=True)

    def text(
        self, s: str, x: float, y: float, h: float, *, align: str = "MIDDLE_LEFT",
        rotation: float = 0.0, layer: str = "TEXTE", width: float | None = None,
    ) -> None:  # fmt: skip
        """Write a text; `width`: reduced to fit, then cut with "…"."""
        if width is not None:
            font = self.tcfg["font"]
            full = text_width(s, h, font)
            if full > width:
                h = max(h * width / full, min(h, self.tcfg["min"]))
                while len(s) > 2 and text_width(s, h, font) > width + _EPS:
                    s = s[:-2].rstrip() + "…"
        self.space.add_text(
            s, height=h, rotation=rotation,
            dxfattribs={"layer": layer, "style": STYLE, "color": colors.BYLAYER},
        ).set_placement(self.at(x, y), align=TextEntityAlignment[align])  # fmt: skip

    def symbol(self, key: str, x: float, y: float, layer: str) -> None:
        self.space.add_blockref(block_name(key), self.at(x, y), dxfattribs={"layer": layer})


# --------------------------------------------------------------------------- #
# Symbols of the legend (blocks, about 5 mm)
# --------------------------------------------------------------------------- #


def block_name(key: str) -> str:
    return f"SYM_{key.upper()}"


def _add_symbols(doc: Drawing) -> None:
    def block(key: str) -> Any:
        return doc.blocks.new(block_name(key))

    def solid(b: Any, *pts: Point) -> None:  # 3 points, or 4 in order around the shape
        b.add_solid(pts if len(pts) == 3 else (pts[0], pts[1], pts[3], pts[2]))

    def box(b: Any, x: float, y: float) -> None:
        b.add_lwpolyline([(-x, -y), (x, -y), (x, y), (-x, y)], close=True)

    b = block("flow")
    b.add_line((-4, 0), (4, 0))
    solid(b, (-1, 0.9), (-1, -0.9), (2, 0))

    b = block("osd")
    box(b, 2.0, 2.0)
    for s in (1, -1):
        solid(b, (-1.5, 2.0 * s), (1.5, 2.0 * s), (0, 0.3 * s))
        solid(b, (2.0 * s, -1.5), (2.0 * s, 1.5), (0.3 * s, 0))

    b = block("oss")
    box(b, 1.4, 1.9)
    for s in (1, -1):
        solid(b, (-1.0, 1.9 * s), (1.0, 1.9 * s), (0, 0))

    b = block("red_p")
    box(b, 2.4, 1.6)
    solid(b, (-2.4, -1.6), (-1.2, -1.6), (2.4, 1.6), (1.2, 1.6))

    b = block("sr")
    b.add_circle((0, 0), 1.9)
    for a0 in (0, 180):
        arc = [(1.9 * math.cos(math.radians(a0 + t)), 1.9 * math.sin(math.radians(a0 + t)))
               for t in range(0, 91, 15)]  # fmt: skip
        for p, q in zip(arc, arc[1:], strict=False):
            solid(b, (0.0, 0.0), p, q)

    b = block("rse")
    b.add_lwpolyline([(-1.5, 0.8), (-1.5, -1.9), (1.5, -1.9), (1.5, 0.8)])
    b.add_lwpolyline([(2.2, 0.8, 0.5), (-2.2, 0.8, 0)], format="xyb", close=True)

    b = block("rsp")
    b.add_lwpolyline([(-1.7, 0.7), (1.7, 0.7), (1.7, 2.1), (-1.7, 2.1)], close=True)
    b.add_lwpolyline([(-0.5, 0.7), (-1.2, -2.1), (1.2, -2.1), (0.5, 0.7)])

    for key, s in (("ventouse", 1), ("vidange", -1)):
        b = block(key)
        for r in (0.6, 1.0):
            b.add_circle((0, 0), r)
        for x in (-0.2, 0.2):
            b.add_line((x, 1.0 * s), (x, 3.4 * s))
        b.add_lwpolyline([(-0.8, 2.6 * s), (0, 3.9 * s), (0.8, 2.6 * s)])

    b = block("bc")
    b.add_lwpolyline([(-2, -1.9), (2, -1.9), (2, 0), (0, 0), (0, 1.9), (-2, 1.9)], close=True)
    b.add_lwpolyline([(-1.4, -1.3), (-0.6, -1.3), (-0.6, 1.3), (-1.4, 1.3)], close=True)
    b.add_lwpolyline([(0.1, -1.3), (1.4, -1.3), (1.4, -0.6), (0.1, -0.6)], close=True)


# --------------------------------------------------------------------------- #
# Layout and contents common to the sheets
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Layout:
    """Zones of a sheet, mm."""

    left: float  # left edge of the frame
    x_data: float  # right edge of the left column
    x_first: float  # first point of the sheet
    right: float
    bottom: float
    y_bands: float  # top of the bands = level of the PC
    y_frame: float  # top of the profile
    y_piezo: float  # top of the panel of the grade line
    top: float


def layout(cfg: Mapping[str, Any]) -> Layout:
    w, h = cfg["paper"]
    m = cfg["margin"]
    y_piezo = h - m - cfg["header_height"]
    return Layout(
        left=m, x_data=m + cfg["left_column"],
        x_first=m + cfg["left_column"] + cfg["first_point_gap"], right=w - m, bottom=m,
        y_bands=m + sum(b["height"] for b in cfg["bands"]),
        y_frame=y_piezo - cfg["piezo"]["height"], y_piezo=y_piezo, top=h - m,
    )  # fmt: skip


@dataclass(frozen=True)
class Mark:
    """Equipment or structure drawn at one surveyed point."""

    index: int
    symbol: str  # "" = label only
    label: str
    layer: str


def symbol_of(name: str, cfg: Mapping[str, Any]) -> str:
    """'OSS-12' -> 'oss'; '' when the legend has no symbol (node, standpipe)."""
    plain = name.strip().upper()
    return next((key for prefix, key in cfg["structures"] if plain.startswith(prefix)), "")


def marks(b: NetworkBundle) -> list[Mark]:
    """Ventouses, vidanges (plan and proposals) and structures, each at the nearest point."""
    texts, pts = b.cfg["drawing"]["texts"], b.study.profile.points

    def nearest(pk: float) -> int:
        return min(range(len(pts)), key=lambda i: abs(pts[i].pk_m - pk))

    out = []
    for row in equipment_rows(b):
        p, name = row["proposal"], row["type"].capitalize()
        at_real = None if row["real_pk_m"] is None else nearest(row["real_pk_m"])
        at_prop = None if p is None else nearest(p.pk_m)
        if at_real is not None:
            key = "drawn_and_proposed" if at_real == at_prop else "drawn"
            out.append(Mark(at_real, row["type"], texts[key].format(name=name), "EQUIPEMENT_PLAN"))
        if at_prop is not None and at_prop != at_real:
            out.append(Mark(at_prop, row["type"], texts["proposed"].format(name=name),
                            "EQUIPEMENT_PROPOSE"))  # fmt: skip
    ends = {0: b.labels.start, len(pts) - 1: b.labels.end}
    for s in b.structures:
        i = nearest(s.pk_m)
        ends.pop(i, None)  # the label read at the end of the pipe is more precise
        out.append(Mark(i, symbol_of(s.name, b.cfg), s.label, "EQUIPEMENT_PLAN"))
    unknown = b.cfg["labels"]["defaults"]["unknown"]
    out += [Mark(i, symbol_of(n, b.cfg), n, "EQUIPEMENT_PLAN")
            for i, n in ends.items() if n != unknown]  # fmt: skip
    return out


@dataclass(frozen=True)
class Piezo:
    """Vertical scale of the panel of the grade line, common to all the sheets."""

    scale: int
    datum: float
    step_m: float

    def y(self, z: float, y0: float) -> float:
        return y0 + (z - self.datum) * 1000.0 / self.scale


def piezo_scale(low: float, high: float, room_mm: float, cfg: Mapping[str, Any]) -> Piezo:
    """Largest drawing of [low, high] in `room_mm`, among the usual scales."""
    for scale in cfg["scales"]:
        step = cfg["grid_mm"] * scale / 1000.0
        datum = math.floor((low - 0.05 * step) / step) * step
        if (high - datum) * 1000.0 / scale <= room_mm:
            return Piezo(scale, datum, step)
    scale = math.ceil((high - low) * 1000.0 / room_mm) + 1
    return Piezo(scale, low, cfg["grid_mm"] * scale / 1000.0)


# --------------------------------------------------------------------------- #
# One sheet
# --------------------------------------------------------------------------- #


class SheetDrawer:
    PIEZO_TITLE = 5.0  # mm, title line of the panel

    def __init__(self, b: NetworkBundle) -> None:
        self.b, self.cfg = b, b.cfg["drawing"]
        self.texts, self.tcfg, self.lay = self.cfg["texts"], self.cfg["text"], layout(self.cfg)
        self.pts = b.study.profile.points
        self.pk = [p.pk_m for p in self.pts]
        self.z = [p.projet_m for p in self.pts]
        self.tn = [p.tn_m for p in self.pts]
        self.kx = 1000.0 / self.cfg["scale_x"]  # mm per metre of pipe
        self.kz = 1000.0 / self.cfg["scale_y"]  # mm per metre of level
        self.frame_m = (self.lay.y_frame - self.lay.y_bands) / self.kz
        self.sheets = plan_sheets(self.pk, self.z, self.tn, self.frame_m, self.cfg)
        self.marks = marks(b)
        self.flagged = {p.point for p in b.flagged}
        self.demo = self.texts["demo"] if b.demo_head else ""
        self.hyd = b.study.results[0]
        rows = self.hyd.points
        self.static = rows[0].P_stat_m + rows[0].z_pipe_m
        self.p_max = self.hyd.H0_allowed_m - min(r.z_pipe_m for r in rows)  # static limit, m
        self.p_min = load_config("network_criteria")["hydraulics"]["pressure_min_air_m"]
        self.weak = {  # delivery points below the service pressure
            int(i.rpartition(".P")[2]) for i in self.hyd.failed if "check_P_service" in i
        }
        levels = [v for r in b.study.results for q in r.points for v in (q.H_m, q.z_pipe_m)]
        self.piezo = piezo_scale(
            min(levels), max(*levels, self.static),
            self.lay.y_piezo - self.lay.y_frame - self.PIEZO_TITLE, self.cfg["piezo"],
        )  # fmt: skip

    def inside(self, a: float, b: float) -> list[int]:
        return [i for i, p in enumerate(self.pk) if a - _EPS <= p <= b + _EPS]

    def polyline(self, values: Sequence[float], a: float, b: float) -> list[Point]:
        """(PK, value) between two PK, the ends interpolated when they are not surveyed."""
        x = [a, *(p for p in self.pk if a + _EPS < p < b - _EPS), b]
        return [(p, level_at(self.pk, values, p)) for p in x]

    def draw(self, space: BaseLayout, n: int, ox: float) -> None:
        pen, sheet = Pen(space, self.cfg, ox), self.sheets[n]

        def x(pk: float) -> float:
            return self.lay.x_first + (pk - sheet.pk_start) * self.kx

        self.frame(pen)
        self.header(pen, n)
        self.left_column(pen, n)
        self.profile(pen, n, x)
        self.piezo_panel(pen, sheet, x)
        self.bands(pen, sheet, x)

    # Frame, header, left column --------------------------------------------------

    def frame(self, pen: Pen) -> None:
        lay = self.lay
        pen.text(self.b.cfg["watermark"], (lay.x_data + lay.right) / 2,
                 (lay.y_bands + lay.y_frame) / 2, self.cfg["watermark_height"],
                 align="MIDDLE_CENTER", rotation=15, layer="FILIGRANE")  # fmt: skip
        pen.rect(lay.left, lay.bottom, lay.right, lay.top, "CADRE")
        pen.line((lay.x_data, lay.bottom), (lay.x_data, lay.top), "CADRE")
        for y in (lay.y_bands, lay.y_frame, lay.y_piezo):
            pen.line((lay.x_data, y), (lay.right, y), "CADRE")

    def sheet_number(self, n: int) -> str:
        return str(self.texts["sheet"].format(n=n + 1, total=len(self.sheets)))

    def header(self, pen: Pen, n: int) -> None:
        lay, lab, t = self.lay, self.b.labels, self.texts
        y1, y2 = lay.top - 4.3, lay.top - 9.8
        x0, x1 = lay.x_data + 4, lay.right - 4
        pen.text(lab.title, x0, y1, self.tcfg["title"], width=180)
        pen.text(f"{t['profile']} – {self.sheet_number(n)}", x1, y1, self.tcfg["title"],
                 align="MIDDLE_RIGHT", width=125)  # fmt: skip
        pen.text(self.b.cfg["notice"], x1, y2, self.tcfg["label"], align="MIDDLE_RIGHT",
                 layer="ALERTE", width=125)  # fmt: skip
        h = self.tcfg["label"]
        start = t["start"].format(name=lab.start)
        pen.text(start, x0, y2, h, width=65)
        xa = x0 + min(text_width(start, h, self.tcfg["font"]), 65) + 4
        pen.text(t["flow"], xa + 20, y2 + 1.6, self.tcfg["small"], align="MIDDLE_CENTER")
        pen.line((xa, y2 - 0.6), (xa + 42, y2 - 0.6), "CADRE")
        pen.poly([(xa + 38, y2 + 0.4), (xa + 42, y2 - 0.6), (xa + 38, y2 - 1.6)], "CADRE")
        pen.text(t["end"].format(name=lab.end), xa + 46, y2, h, width=60)

    def left_column(self, pen: Pen, n: int) -> None:
        lay, t = self.lay, self.texts
        x0, x1 = lay.left + 3, lay.x_data - 3
        y = lay.top - 6
        pen.text(self.b.labels.plan, x0, y, 5.0, width=x1 - x0)

        items, step = self.cfg["legend"], self.cfg["legend_step"]
        y -= 5
        pen.rect(x0, y - 6.5 - step * len(items), x1, y, "LEGENDE")
        pen.text(t["legend"], (x0 + x1) / 2, y - 3, self.tcfg["label"], align="MIDDLE_CENTER")
        y -= 8.5
        for key, label in items:
            xs = x0 + 7
            if key in LINE_LAYERS:
                pen.line((xs - 5, y), (xs + 5, y), LINE_LAYERS[key])
            elif key == "bad":
                pen.text("0.00", xs, y, self.tcfg["value"], align="MIDDLE_CENTER", layer="ALERTE")
            elif key == "proposed":
                pen.symbol("ventouse", xs, y - 1.5, "EQUIPEMENT_PROPOSE")
            else:
                shift = {"ventouse": -1.5, "vidange": 1.5}.get(key, 0.0)
                pen.symbol(key, xs, y + shift, "LEGENDE")
            pen.text(label, x0 + 14, y, self.tcfg["value"] * 0.9, width=x1 - x0 - 16)
            y -= step
        y -= 1.5
        pen.text(f"{t['scale_x'].format(scale=self.cfg['scale_x'])}    "
                 f"{t['scale_y'].format(scale=self.cfg['scale_y'])}", x0, y, self.tcfg["value"],
                 width=x1 - x0)  # fmt: skip
        y -= 3

        bottom = lay.y_bands + 1.5
        pen.rect(x0, bottom, x1, y, "CADRE")
        self.title_block(pen, n, x0 + 1.5, x1 - 1.5, y - 1, bottom + 1)

    def title_block(
        self, pen: Pen, n: int, x0: float, x1: float, top: float, bottom: float
    ) -> None:
        """Neutral title block, origin of H0 and Q, then the verdict, as large as it fits."""
        tb, r, t = self.b.cfg["title_block"], self.b.study.resolved, self.texts
        lines = [(tb[k], "TEXTE") for k in ("project", "owner", "office", "author", "checker")]
        lines += [
            (f"{tb['revision']} – {self.b.date} – {self.sheet_number(n)}", "TEXTE"),
            (f"Tube du calcul : {r.pipe.designation}", "TEXTE"),
        ]
        for name, key in (("H0", "H0_m_ngt"), ("Q", "Q_l_s")):
            v = r.values[key]
            lines.append((f"{name} = {v.value:.2f} {v.unit} : {v.label}",
                          "ALERTE" if v.to_confirm else "TEXTE"))  # fmt: skip
        bad = failures(self.b)
        notes = [(t["incomplete"], "ALERTE")] if r.incomplete else []
        notes += [(verdict(self.b) + (f". {t['see_note']}" if bad else ""),
                   "ALERTE" if bad else "TEXTE")]  # fmt: skip
        notes += [(s, "ALERTE") for s in bad]
        notes += [(s, "TEXTE") for s in import_flags(self.b) if s != t["incomplete"]]
        if self.flagged:
            notes.append((t["flagged"], "TEXTE"))

        h = self.tcfg["block"]
        while True:
            rows = lines + [(w, layer) for s, layer in notes
                            for w in wrap(s, x1 - x0, h, self.tcfg["font"])]  # fmt: skip
            room = int((top - bottom) / (1.55 * h))
            if len(rows) <= room or h <= self.tcfg["min"]:
                break
            h -= 0.1
        if len(rows) > room:  # many failures: the first ones here, all of them in the note
            rows = [*rows[: room - 1], (t["see_note"], "ALERTE")]
        for k, (s, layer) in enumerate(rows):
            pen.text(s, x0, top - (k + 0.6) * 1.55 * h, h, layer=layer, width=x1 - x0)

    # Profile -----------------------------------------------------------------------

    def profile(self, pen: Pen, n: int, x: Callable[[float], float]) -> None:
        lay, sheet = self.lay, self.sheets[n]
        for run in sheet.runs:
            for i in self.inside(run.pk_start, run.pk_end):
                xi = x(self.pk[i])
                pen.line((xi, lay.y_bands), (xi, self.y_level(self.tn[i], run.pc)), "ORDONNEES")
            lines = [(self.tn, "TN"), (self.z, "PROJET")]
            if self.b.m14 is not None and self.b.m14.projet_optimise_m:  # M14: proposal, dashed
                lines.append((self.b.m14.projet_optimise_m, "PROJET_OPTIMISE"))
            for values, layer in lines:
                line = self.polyline(values, run.pk_start, run.pk_end)
                pen.poly([(x(p), self.y_level(v, run.pc)) for p, v in line], layer)
            pen.text(self.texts["pc"].format(level=run.pc), x(run.pk_start) + self.pc_side(run, n),
                     lay.y_bands + 1, self.tcfg["label"], align="BOTTOM_LEFT",
                     rotation=90)  # fmt: skip

        # Each mark once: on the sheet, and above the PC, that start at its point
        columns: dict[int, int] = {}
        for m in self.marks:
            pk = self.pk[m.index]
            end = n == len(self.sheets) - 1 and abs(pk - sheet.pk_end) < _EPS
            if not (end or sheet.pk_start - _EPS <= pk < sheet.pk_end - _EPS):
                continue
            col = columns.get(m.index, 0)
            columns[m.index] = col + 1
            self.mark(pen, sheet, m, x(pk), col)

    def pc_side(self, run: Run, n: int) -> float:
        """Offset of the PC label: on the left, unless the end of the previous run is there."""
        h, left = self.tcfg["label"], -0.8
        k = self.sheets[n].runs.index(run)
        room = text_width(self.texts["pc"].format(level=run.pc), h, self.tcfg["font"]) + 2
        if k == 0:
            low = (level_at(self.pk, self.z, run.pk_start) - run.pc) * self.kz < room + 3
            symbol = any(m.symbol and abs(self.pk[m.index] - run.pk_start) < _EPS
                         for m in self.marks)  # fmt: skip
            return left - 2.0 if low and symbol else left
        before, after = run.pk_start - (h + 1) / self.kx, run.pk_start + (h + 1) / self.kx
        z0 = min(level_at(self.pk, self.z, p) for p in (before, run.pk_start))
        z1 = min(level_at(self.pk, self.z, p) for p in (run.pk_start, after))
        low = z0 - self.sheets[n].runs[k - 1].pc
        return h + 1.2 if low * self.kz < room and z1 - run.pc > low else left

    def y_level(self, level: float, pc: float) -> float:
        return min(self.lay.y_bands + (level - pc) * self.kz, self.lay.y_frame)

    def mark(self, pen: Pen, sheet: Sheet, m: Mark, x: float, col: int) -> None:
        """Symbol on the pipe and vertical label, above the ground or below the pipe."""
        lay, pk, h = self.lay, self.pk[m.index], self.tcfg["value"] * 1.1
        run = [r for r in sheet.runs if r.pk_start <= pk + _EPS][-1]
        yz, yt = self.y_level(self.z[m.index], run.pc), self.y_level(self.tn[m.index], run.pc)
        shared = m.symbol not in KINDS and any(
            q.index == m.index and q.symbol in KINDS for q in self.marks
        )
        if m.symbol:  # structure with a ventouse or a vidange: drawn on the ground instead
            pen.symbol(m.symbol, x, yt + 2.2 if shared else yz, m.layer)
        above, below = lay.y_frame - yt - 6, yz - lay.y_bands - 8
        left = 1.0 + col * (h + 1.0)  # several marks at one point: one column each
        beside = level_at(self.pk, self.tn, max(pk - (left + h) / self.kx, run.pk_start))
        y = max(yt, self.y_level(beside, run.pc)) + 4
        if above < below:
            y = lay.y_bands + 1.5
            if any(abs(pk - r.pk_start) < _EPS for r in sheet.runs):
                left += self.tcfg["label"] + 0.8  # beside the PC
        pen.text(m.label, x - left, y, h, align="BOTTOM_LEFT", rotation=90, layer=m.layer,
                 width=max(above, below))  # fmt: skip

    # Grade line ------------------------------------------------------------------------

    def piezo_panel(self, pen: Pen, sheet: Sheet, x: Callable[[float], float]) -> None:
        lay, pz, y0 = self.lay, self.piezo, self.lay.y_frame
        a, b = sheet.pk_start, sheet.pk_end
        k = 0
        while (yl := pz.y(pz.datum + k * pz.step_m, y0)) <= lay.y_piezo - self.PIEZO_TITLE + _EPS:
            if k:
                pen.line((lay.x_first, yl), (lay.right, yl), "ORDONNEES")
            pen.text(f"{pz.datum + k * pz.step_m:.0f}", lay.x_first - 1, yl if k else yl + 1.2,
                     self.tcfg["small"], align="MIDDLE_RIGHT")  # fmt: skip
            k += 1
        title = " ; ".join(r.scenario.title for r in self.b.study.results)
        pen.text(self.texts["piezo_title"].format(scenario=title, scale=pz.scale) + self.demo,
                 lay.x_first, lay.y_piezo - 2.5, self.tcfg["value"])  # fmt: skip

        def level(values: Sequence[float], layer: str) -> None:
            pen.poly([(x(p), pz.y(v, y0)) for p, v in self.polyline(values, a, b)], layer)

        n = len(self.pk)
        level([self.static] * n, "STATIQUE")
        if self.static - self.p_max > pz.datum:  # below this level: more than the PN
            level([self.static - self.p_max] * n, "LIMITE_PN")
        level([r.z_pipe_m for r in self.hyd.points], "PROJET")
        for res in self.b.study.results:
            level([r.H_m for r in res.points], "PIEZO")

    # Bands ---------------------------------------------------------------------------------

    def bands(self, pen: Pen, sheet: Sheet, x: Callable[[float], float]) -> None:
        lay, h, font = self.lay, self.tcfg["value"], self.tcfg["font"]
        idx = self.inside(sheet.pk_start, sheet.pk_end)
        xs = [x(self.pk[i]) for i in idx]
        xt = spread(xs, 1.25 * h, lay.x_data + h, lay.right - h)
        rows = [self.hyd.points[i] for i in idx]
        columns: dict[str, list[tuple[str, bool]]] = {  # (text, out of limits)
            "tn": [(f"{self.tn[i]:.2f}", False) for i in idx],
            "projet": [(f"{self.z[i]:.2f}", False) for i in idx],
            "cumulative": [(f"{self.pk[i]:.2f}", False) for i in idx],
            "depth": [(f"{self.pts[i].depth_m:.2f}", False) for i in idx],
            "head": [(f"{r.H_m:.2f}", False) for r in rows],
            "p_dyn": [(f"{r.P_dyn_m:.2f}", r.P_dyn_m < self.p_min - _EPS or r.point in self.weak)
                      for r in rows],
            "p_stat": [(f"{r.P_stat_m:.2f}", r.P_stat_m > self.p_max + _EPS) for r in rows],
        }  # fmt: skip
        top = lay.y_bands
        for band in self.cfg["bands"]:
            key, height = band["key"], band["height"]
            y0, yc = top - height, top - height / 2
            top = y0
            pen.line((lay.left, y0), (lay.right, y0), "BANDES")
            calc = key in ("head", "p_dyn", "p_stat")
            pen.text(band["label"] + (self.demo if calc else ""), lay.left + 2, yc,
                     self.tcfg["label"], width=self.cfg["left_column"] - 4)  # fmt: skip
            if key == "number":
                for k, i in enumerate(idx):
                    p = self.pts[i].point
                    s = f"{p}*" if p in self.flagged else str(p)
                    near = min((abs(v - xs[k]) for j, v in enumerate(xs) if j != k), default=99.0)
                    tight = near < text_width(s, h, font) + 1
                    pen.text(s, xt[k] if tight else xs[k], yc, h, align="MIDDLE_CENTER",
                             rotation=90 if tight else 0)  # fmt: skip
            elif key == "partial":
                self.partial(pen, sheet, x, y0, height)
            elif key == "slope":
                self.slopes(pen, sheet, x, y0, height)
            elif key == "pipe":
                pen.text(self.b.labels.title, (lay.x_data + lay.right) / 2, yc,
                         1.2 * self.tcfg["label"], align="MIDDLE_CENTER", width=300)  # fmt: skip
            else:
                for xk, (s, bad) in zip(xt, columns[key], strict=True):
                    pen.text(s, xk, yc, h, align="MIDDLE_CENTER", rotation=90, width=height - 0.6,
                             layer="ALERTE" if bad else "TEXTE")  # fmt: skip

    def partial(
        self, pen: Pen, sheet: Sheet, x: Callable[[float], float], y0: float, height: float
    ) -> None:
        h, font = self.tcfg["value"], self.tcfg["font"]
        for i in self.inside(sheet.pk_start, sheet.pk_end):
            pen.line((x(self.pk[i]), y0), (x(self.pk[i]), y0 + height), "BANDES")
        for p, q in zip(self.pk, self.pk[1:], strict=False):
            a, b = max(p, sheet.pk_start), min(q, sheet.pk_end)
            if b - a <= _EPS:
                continue
            s, width = f"{q - p:.2f}", (b - a) * self.kx
            flat = text_width(s, h, font) + 1 <= width
            pen.text(s, x((a + b) / 2), y0 + height / 2, h if flat else min(h, 0.8 * width),
                     align="MIDDLE_CENTER", rotation=0 if flat else 90,
                     width=None if flat else height - 0.6)  # fmt: skip

    def slopes(
        self, pen: Pen, sheet: Sheet, x: Callable[[float], float], y0: float, height: float
    ) -> None:
        """RAMPE / PENTE blocks; a block cut by the sheet keeps its whole L and P."""
        h, font, yc = self.tcfg["value"], self.tcfg["font"], y0 + height / 2
        for blk in self.b.study.slopes.blocks:
            a, b = max(blk.pk_start_m, sheet.pk_start), min(blk.pk_end_m, sheet.pk_end)
            if b - a <= _EPS:
                continue
            xa, xb = x(a), x(b)
            width, xc = xb - xa, (xa + xb) / 2
            for v in (xa, xb):
                pen.line((v, y0), (v, y0 + height), "BANDES")
            cut = b - a < blk.L_m - _EPS
            layer = "ALERTE" if blk.too_flat else "TEXTE"
            lines = (blk.type + (self.texts["continued"] if cut else ""), f"L = {blk.L_m:.2f} m",
                     f"P = {blk.P:.3f} m/m")  # fmt: skip
            w = text_width("  ".join(lines), h, font)
            if w + 2 <= width:
                pen.text("  ".join(lines), xc, yc, h, align="MIDDLE_CENTER", layer=layer)
                if width - w > 14:  # ends of the diagonal, like on the drawings
                    out, start = width / 2 - 0.8, w / 2 + 1.5
                    dy = 0.0 if blk.type == "PALIER" else math.copysign(height / 2 - 0.8, blk.P)
                    for s in (-1, 1):
                        pen.line((xc + s * out, yc + s * dy),
                                 (xc + s * start, yc + s * dy * start / out), "PENTE")  # fmt: skip
                continue
            size = h * min(1.0, (width - 1) / max(text_width(s, h, font) for s in lines))
            if size >= self.tcfg["min"]:
                size = min(size, height / 4.8)
                for k, s in enumerate(lines):
                    pen.text(s, xc, yc + (1 - k) * 1.6 * size, size, align="MIDDLE_CENTER",
                             layer=layer)  # fmt: skip
                continue
            # narrow block: vertical lines, as many as the width allows (P kept first)
            short = [f"P={blk.P:.3f}", f"L={blk.L_m:.2f}", blk.type]
            size = min(0.8 * h, width / 1.5)
            n = max(1, min(3, int(width / (1.4 * size))))
            for k, s in enumerate(reversed(short[:n])):
                pen.text(s, xc + (k - (n - 1) / 2) * 1.4 * size, yc, size, align="MIDDLE_CENTER",
                         rotation=90, layer=layer, width=height - 0.6)  # fmt: skip


# --------------------------------------------------------------------------- #
# Document
# --------------------------------------------------------------------------- #


def build(b: NetworkBundle) -> Drawing:
    """DXF document of the whole pipe (no file I/O)."""
    cfg = b.cfg["drawing"]
    doc = ezdxf.new("R2010", setup=["linetypes"])
    doc.header["$INSUNITS"] = 6  # metres along the pipe
    doc.header["$LTSCALE"] = cfg["linetype_scale"]
    doc.styles.add(STYLE, font=cfg["text"]["font"])
    for name, lc in cfg["layers"].items():
        layer = doc.layers.add(name, color=lc["color"], linetype=lc.get("linetype", "CONTINUOUS"))
        layer.dxf.lineweight = lc["weight"]
        if "transparency" in lc:
            layer.transparency = lc["transparency"]
    if b.m14 is not None:
        for name, lc in cfg["layers_m14"].items():
            doc.layers.add(name, color=lc["color"], linetype=lc["linetype"]).dxf.lineweight = lc["weight"]
    _add_symbols(doc)
    drawer = SheetDrawer(b)
    msp = doc.modelspace()
    w, h = cfg["paper"]
    for n in range(len(drawer.sheets)):
        ox = n * (w + cfg["sheet_gap"])
        drawer.draw(msp, n, ox)
        name = cfg["texts"]["layout"].format(n=n + 1)
        if n == 0:
            doc.layouts.rename("Layout1", name)
            page = doc.layouts.get(name)
        else:
            page = doc.layouts.new(name)
        page.page_setup(size=(w, h), margins=(0, 0, 0, 0), units="mm")
        page.add_viewport(center=(w / 2, h / 2), size=(w, h),
                          view_center_point=(ox + w / 2, h / 2), view_height=h)  # fmt: skip
    doc.set_modelspace_vport(height=1.1 * h, center=(w / 2, h / 2))
    return doc


def write_dxf(b: NetworkBundle, path: Path) -> int:
    """Write the file; returns the number of sheets."""
    doc = build(b)
    doc.saveas(path)
    return len(doc.layouts) - 1  # the model space is one of the layouts
