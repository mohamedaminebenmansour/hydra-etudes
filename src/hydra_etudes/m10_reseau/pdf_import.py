"""Import of Covadis "profil en long" PDF drawings: PDF -> profile CSV + meta.json (spec_M10 §1).

The bands under each sheet ("Planche") are read as a table, from the POSITION of every text:
a point is a column of values with the same abscissa, a band is found by its printed label.
The reading order of the PDF is not used, so titles may be anywhere in the file.

Nothing is invented. Each row is checked against independent data of the same sheet:
TN - projet = profondeur, PK differences = partial distances = distances on the drawing, and
the point shared by two sheets. A value that is corrected or deduced from others printed on the
sheet is written in `source_note`; a point that stays uncertain is left out and counted.
No OCR: a scanned PDF gives a status, never a profile.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import statistics
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.profile import COLUMNS, ProfileError, depth_gap, parse_profile

log = logging.getLogger(__name__)

GENERATOR = "hydra_etudes import-pl"
DISCLAIMER = "PROTOTYPE - NOT FOR CONSTRUCTION"
OK = "ok"
TO_CHECK = "à vérifier"
INCOMPLETE = "incomplet"
REJECTED = "rejeté : trop peu de points fiables"
NO_BANDS = "aucune planche de profil en long reconnue"
SCANNED = "PDF scanné, sans texte : OCR nécessaire"
FAILED = "erreur de lecture"

# Printed label (start, without accents) of each band.
BANDS = {
    "number": "numeros des points",
    "tn": "altitudes tn",
    "projet": "altitude projet",
    "partial": "distances partielles",
    "pk": "distance cumul",
    "depth": "profondeur",
}
VALUE_BANDS = ("tn", "projet", "pk", "depth")
PIPE_BAND = "conduite en pehd"
# AutoCAD plots ("guitare" table, page rotated): same bands, other labels. Tried only when the
# Covadis labels are not found, on the texts turned back to the reading direction.
AUTOCAD_BANDS = {
    "number": "numero de profils",
    "tn": "altitudes tn",
    "projet": "altitudes projet",
    "partial": "distances partielles",
    "pk": "abcisses",
    "depth": "ecarts projet - tn",
}
AUTOCAD_PIPE_BAND = "conduite"
COVADIS, AUTOCAD = "covadis", "autocad"

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SHEET = re.compile(r"Planche\s*N°\s*:?\s*(\d+)\s*-\s*(\d+)", re.I)
FEUILLE = re.compile(r"Feuille\s*n\W*\s*(\d+)\s*/\s*(\d+)", re.I)
PROFIL = re.compile(r"Profil\s*n\W*\s*([A-Za-z0-9][\w-]*)", re.I)
POINT_NO = re.compile(r"P(\d+)")
PIPE = re.compile(r"DE[\s_]*(\d+)[\s_]*PN[\s_]*(\d+(?:[.,]\d+)?)", re.I)
USE = re.compile(r"\b(refoulement|distribution|adduction)\b", re.I)
WORKS = re.compile(r"\b(raccorde\w*|fon[cç]age|coude\s*\S+)", re.I)
CONNECTION = re.compile(r"^\s*raccorde\w*\s+(?:sur\s+)?", re.I)  # "raccordement sur X" -> X
SLOPE_TEXT = re.compile(r"\bP\s*=\s*(-?\d+(?:[.,]\d+)?)\s*%")  # "P = -0.40 %" of the slope band
PLAIN_FILLS = {(0.0,), (1.0,), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 1.0),
               (0.0, 0.0, 0.0, 0.0)}  # black / white: lines, hatching, text boxes
PLAN = re.compile(r"PL-\S+")
FROM = re.compile(r"A\s+partir\s+d[ue]\s*(.+?)\s*(?=Vers|Sens d|$)", re.I)
TO = re.compile(r"\bVers\s*(.+?)\s*(?=Sens d|$)", re.I)
EQUIPMENT = re.compile(r"\b(Ventouse|Vidange)\b", re.I)
STRUCTURE = re.compile(r"\b(OSS|OSD|BC|RSE|RSP)(?:[ -]?(\d+)(?!\d*\s*m[3³]))?(?![A-Za-z])")


class Shape(NamedTuple):
    """One filled path of a page: fill colour and its points (pt, page coordinates)."""

    fill: tuple[float, ...]
    points: tuple[tuple[float, float], ...]


class Text(NamedTuple):
    """One text of a page: origin (pt), direction (unit vector), font size (pt)."""

    x: float
    y: float
    ux: float
    uy: float
    size: float
    text: str

    @property
    def centre(self) -> tuple[float, float]:
        """Centre of the text (Helvetica-like widths, enough for digits)."""
        half = 0.5 * self.size * sum(0.278 if c in " .," else 0.556 for c in self.text)
        up = 0.36 * self.size  # half the height of a digit
        return self.x + self.ux * half - self.uy * up, self.y + self.uy * half + self.ux * up

    @property
    def vertical(self) -> bool:
        return self.uy > 0.99


@dataclass
class Point:
    """One column of the bands. `None` = not printed."""

    x: float
    page: int
    number: int | None = None
    pk: float | None = None
    tn: float | None = None
    projet: float | None = None
    depth: float | None = None
    partial: float | None = None  # printed distance from the previous point
    drawn: float | None = None  # the same, measured on the drawing
    notes: list[str] = field(default_factory=list)


@dataclass
class Sheet:
    page: int
    points: list[Point]
    scale: float | None  # pt per m, measured
    dropped: list[str]
    plan: str = ""
    start: str = ""
    end: str = ""
    sheet_no: int | None = None
    sheet_total: int | None = None
    pipes: list[tuple[float, float]] = field(default_factory=list)  # (DE, PN)
    pipe_title: str = ""
    labels: list[tuple[str, str, float | None]] = field(default_factory=list)  # name, text, x
    layout: str = COVADIS
    table_top: float | None = None  # height of the point numbers (AutoCAD symbols stand above)
    slopes_pct: list[float] = field(default_factory=list)  # slopes printed in the slope band
    use: str = ""  # refoulement / distribution / adduction, printed in the pipe band


@dataclass
class Conduit:
    """Consecutive sheets of one pipe."""

    sheets: list[Sheet]
    points: list[Point]
    dropped: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    incomplete: list[str] = field(default_factory=list)
    joints_checked: int = 0
    counts: dict[str, int] = field(default_factory=dict)


@dataclass
class ImportResult:
    """One line of the table of `import-pl` (one per conduit, or per PDF without profile)."""

    source_pdf: str
    name: str
    status: str
    meta: dict[str, Any]
    csv_text: str | None = None


# --------------------------------------------------------------------------- #
# One sheet
# --------------------------------------------------------------------------- #


def read_texts(page: Any) -> list[Text]:
    """Texts of a pypdf page with their position."""
    out: list[Text] = []

    def visit(text: str, cm: Sequence[float], tm: Sequence[float], _font: Any, size: float) -> None:
        a = tm[0] * cm[0] + tm[1] * cm[2]
        b = tm[0] * cm[1] + tm[1] * cm[3]
        norm = math.hypot(a, b)
        if text.strip() and norm:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            out.append(Text(x, y, a / norm, b / norm, norm * (size or 1.0), text.strip()))

    page.extract_text(visitor_text=visit)
    return out


def align(a: Sequence[float], b: Sequence[float], max_gap: float) -> list[tuple[int, int]]:
    """Pairs (i, j) of two sorted lists, in order, at most `max_gap` apart (least total gap)."""
    n, m, skip = len(a), len(b), max_gap / 2.0
    cost = [[skip * (n - i + m - j) for j in range(m + 1)] for i in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            cost[i][j] = min(
                abs(a[i] - b[j]) + cost[i + 1][j + 1], skip + cost[i + 1][j], skip + cost[i][j + 1]
            )
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if cost[i][j] == abs(a[i] - b[j]) + cost[i + 1][j + 1]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif cost[i][j] == skip + cost[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def read_any_sheet(
    texts: Sequence[Text], page: int, cfg: Mapping[str, Any], shapes: Sequence[Shape] = ()
) -> Sheet | None:
    """Covadis sheet as before; else an AutoCAD "guitare" sheet, read on the texts turned by a
    quarter turn either way (plots on a rotated page: the PK runs along the page height).
    shapes: filled paths of the page, for the equipment drawn as a symbol (AutoCAD only)."""
    sheet = read_sheet(texts, page, cfg)
    if sheet is not None:
        return sheet
    for turn in (_turn_left, _turn_right):
        turned = [turn(t) for t in texts]
        turned = [t._replace(text=m[1]) if (m := POINT_NO.fullmatch(t.text)) else t for t in turned]
        sheet = read_sheet(turned, page, cfg, AUTOCAD_BANDS, AUTOCAD_PIPE_BAND)
        if sheet is not None and len(sheet.points) >= 2:
            sheet.labels += read_symbols(sheet, [_turn_shape(sh, turn) for sh in shapes], cfg)
            return sheet
    return None


def _turn_shape(sh: Shape, turn: Callable[[Text], Text]) -> Shape:
    return sh._replace(points=tuple(
        (t.x, t.y) for t in (turn(Text(x, y, 1.0, 0.0, 1.0, "")) for x, y in sh.points)
    ))  # fmt: skip


def read_shapes(page: Any) -> list[Shape]:
    """Filled paths of a pypdf page in page coordinates (coloured ones only)."""
    out: list[Shape] = []
    state: dict[str, Any] = {"fill": None, "points": []}

    def at(cm: Sequence[float], x: Any, y: Any) -> tuple[float, float]:
        x, y = float(x), float(y)
        return cm[0] * x + cm[2] * y + cm[4], cm[1] * x + cm[3] * y + cm[5]

    def visit(op: bytes, args: Sequence[Any], cm: Sequence[float], _tm: Any) -> None:
        pts = state["points"]
        try:
            if op in (b"rg", b"g", b"k"):
                state["fill"] = tuple(round(float(a), 2) for a in args)
            elif op in (b"m", b"l"):
                pts.append(at(cm, args[0], args[1]))
            elif op == b"c":
                pts.append(at(cm, args[4], args[5]))
            elif op == b"re":
                x, y, w, h = (float(a) for a in args)
                pts += [at(cm, x, y), at(cm, x + w, y + h)]
            elif op in (b"f", b"f*", b"F", b"b", b"B", b"b*", b"B*"):
                if pts and state["fill"] is not None and state["fill"] not in PLAIN_FILLS:
                    out.append(Shape(state["fill"], tuple(pts)))
                state["points"] = []
            elif op in (b"S", b"s", b"n"):
                state["points"] = []
        except (TypeError, ValueError, IndexError):  # unusual operand: the path is skipped
            state["points"] = []

    page.extract_text(visitor_operand_before=visit)
    return out


def _box(shapes: Iterable[Shape]) -> tuple[float, float, float, float]:
    xs = [x for sh in shapes for x, _ in sh.points]
    ys = [y for sh in shapes for _, y in sh.points]
    return min(xs), max(xs), min(ys), max(ys)


def _touch(a: Sequence[float], b: Sequence[float], gap: float) -> bool:
    """Boxes (x0, x1, y0, y1) at most `gap` apart."""
    return a[0] <= b[1] + gap and b[0] <= a[1] + gap and a[2] <= b[3] + gap and b[2] <= a[3] + gap


def read_symbols(
    sheet: Sheet, shapes: Sequence[Shape], cfg: Mapping[str, Any]
) -> list[tuple[str, str, float | None]]:
    """Equipment drawn as an arrow above a profile column (AutoCAD, reading direction).

    Touching filled paths of one colour are one symbol; an arrow has a head (a triangle, or a
    curved outline) and a stem. Head below the stem = vidange, above = ventouse. Kept only small,
    above the table, within `symbol_zone_pt` of it and on a column: the plan view is left out.
    """
    if not sheet.points or sheet.table_top is None:
        return []
    gap, size = cfg["symbol_join_pt"], cfg["symbol_size_max_pt"]
    groups: list[list[Shape]] = []
    for sh in shapes:
        x0, x1, y0, y1 = _box([sh])
        if x1 - x0 > size or y1 - y0 > size:
            continue
        box = (x0, x1, y0, y1)
        near = [g for g in groups if g[0].fill == sh.fill and _touch(_box(g), box, gap)]
        groups = [g for g in groups if all(g is not n for n in near)]
        groups.append([sh, *(s for g in near for s in g)])
    out: list[tuple[str, str, float | None]] = []
    for g in groups:
        x0, x1, y0, y1 = _box(g)
        curve = cfg["symbol_curve_points"]
        heads = [sh for sh in g if len(sh.points) == 3 or len(sh.points) >= curve]
        if len(g) < 2 or len(heads) != 1 or x1 - x0 > size or y1 - y0 > size:
            continue
        if not 0 < y0 - sheet.table_top <= cfg["symbol_zone_pt"]:
            continue
        x = (x0 + x1) / 2.0
        if min(abs(p.x - x) for p in sheet.points) > cfg["symbol_column_max_pt"]:
            continue
        head_y = statistics.fmean(y for _, y in heads[0].points)
        stem_y = statistics.fmean(y for sh in g if sh is not heads[0] for _, y in sh.points)
        name = "Vidange" if head_y < stem_y else "Ventouse"
        out.append((name, f"symbole {name.lower()} (flèche dessinée)", x))
    return out


def _turn_left(t: Text) -> Text:
    """Page shown with /Rotate 270: (x, y) -> (-y, x)."""
    return Text(-t.y, t.x, -t.uy, t.ux, t.size, t.text)


def _turn_right(t: Text) -> Text:
    """Page shown with /Rotate 90: (x, y) -> (y, -x)."""
    return Text(t.y, -t.x, t.uy, -t.ux, t.size, t.text)


def read_sheet(
    texts: Sequence[Text],
    page: int,
    cfg: Mapping[str, Any],
    bands: Mapping[str, str] = BANDS,
    pipe_band: str = PIPE_BAND,
) -> Sheet | None:
    """Points and titles of one page; None if the page has no profile bands."""
    anchors: dict[str, Text] = {}
    for t in texts:
        label = _plain(t.text)
        for band, start in (*bands.items(), ("pipe", pipe_band)):
            if label.startswith(start):
                anchors.setdefault(band, t)
    if any(b not in anchors for b in BANDS):
        return None
    heights = {b: anchors[b].centre[1] for b in anchors}
    levels = sorted(heights.values())
    half_band = min(q - p for p, q in zip(levels, levels[1:], strict=False)) / 2.0
    if half_band <= 0:
        return None

    cells: dict[str, list[tuple[float, float, int]]] = {b: [] for b in BANDS}  # x, value, rank
    unreadable: list[str] = []
    for rank, t in enumerate(texts):
        if t.x <= anchors["number"].x or not t.text[0].isdigit():
            continue
        x, y = t.centre
        band = next((b for b in BANDS if abs(y - heights[b]) < half_band), None)
        if band is None:
            continue
        if not NUMBER.fullmatch(t.text):
            unreadable.append(f"page {page} : texte « {t.text} » illisible dans les bandeaux")
        # A text printed twice at the same place counts once.
        elif not any(abs(c[0] - x) < 0.5 and c[1] == _float(t.text) for c in cells[band]):
            cells[band].append((x, _float(t.text), rank))

    points, dropped = _columns(cells, page, cfg)
    sheet = Sheet(page, points, _scale(points), unreadable + dropped)
    sheet.layout = COVADIS if bands is BANDS else AUTOCAD
    sheet.table_top = heights["number"]
    if sheet.scale:
        for prev, cur in zip(points, points[1:], strict=False):
            cur.drawn = (cur.x - prev.x) / sheet.scale
    _read_titles(sheet, texts, anchors, half_band)
    return sheet


def _columns(
    cells: Mapping[str, list[tuple[float, float, int]]], page: int, cfg: Mapping[str, Any]
) -> tuple[list[Point], list[str]]:
    """Group the cells of one sheet in columns: (points, what was left out)."""
    groups: list[list[tuple[float, float, str]]] = []
    for x, value, band in sorted((c[0], c[1], b) for b in VALUE_BANDS for c in cells[b]):
        if groups and x - groups[-1][0][0] <= cfg["column_tolerance_pt"]:
            groups[-1].append((x, value, band))
        else:
            groups.append([(x, value, band)])

    points: list[Point] = []
    dropped: list[str] = []
    lost: list[float] = []  # abscissa of the columns left out
    for group in groups:
        values = {band: value for _, value, band in group}
        where = f"page {page}, " + ", ".join(f"{b} {v:.2f}" for _, v, b in group)
        if len(values) < len(group):
            dropped.append(f"{where} : valeurs superposées")
            lost.append(group[0][0])
            continue
        p = Point(x=statistics.median(x for x, _, _ in group), page=page, **values)
        if p.pk is None or p.tn is None or (p.projet is None and p.depth is None):
            dropped.append(f"{where} : colonne incomplète")
            lost.append(group[0][0])
            continue
        points.append(p)
    xs = [p.x for p in points]

    # Partial distances: printed in the middle of each interval.
    partials = sorted(cells["partial"])
    middles = [(p + q) / 2.0 for p, q in zip(xs, xs[1:], strict=False)]
    for i, j in align(middles, [c[0] for c in partials], cfg["partial_shift_max_pt"]):
        points[i + 1].partial = partials[j][1]

    # Point numbers: printed above the column, sometimes moved sideways.
    numbers = sorted(cells["number"])
    first_value = min((c[2] for c in cells["tn"]), default=math.inf)
    used = set()
    for i, j in align(xs, [c[0] for c in numbers], cfg["number_shift_max_pt"]):
        used.add(j)
        points[i].number = int(numbers[j][1])
        if numbers[j][2] > first_value:  # the software writes the numbers of the survey first
            points[i].notes.append("point intercalé (équipement/ouvrage)")
    for j, (x, value, _) in enumerate(numbers):
        # A number after the last column is the first point of the next sheet, read there.
        elsewhere = bool(xs) and x > xs[-1]
        counted = any(abs(x - q) <= cfg["number_shift_max_pt"] for q in lost)
        if j not in used and not elsewhere and not counted:
            dropped.append(f"page {page} : numéro {value:.0f} imprimé sans valeurs")
    kept = []
    for i, p in enumerate(points):
        if p.number is None:  # certain only if one single number fits between the neighbours
            before = points[i - 1].number if i else None
            after = points[i + 1].number if i + 1 < len(points) else None
            if before is None or after != before + 2:
                dropped.append(f"page {page}, PK {p.pk:.2f} : numéro de point non imprimé")
                if i + 1 < len(points):  # its interval starts at a point left out
                    points[i + 1].partial = None
                continue
            p.number = before + 1
            p.notes.append("numéro non imprimé, déduit des points voisins")
        kept.append(p)
    return kept, dropped


def _scale(points: Sequence[Point]) -> float | None:
    """Horizontal scale of the sheet [pt/m]: median over the intervals, so one wrong PK is
    harmless. None with fewer than 3 intervals."""
    ratios = [
        (q.x - p.x) / (q.pk - p.pk) for p, q in zip(points, points[1:], strict=False) if q.pk > p.pk
    ]
    return statistics.median(ratios) if len(ratios) >= 3 else None


def _read_titles(
    sheet: Sheet, texts: Sequence[Text], anchors: Mapping[str, Text], half_band: float
) -> None:
    """Title, sheet number, pipe, equipment and structures (not those of the legend)."""
    # The legend and the band labels stand on the left of the first point.
    left = sheet.points[0].x - half_band if sheet.points else math.inf
    pipe = anchors.get("pipe")
    pipe_titles = []
    autocad = sheet.layout == AUTOCAD
    for t in texts:
        if m := SHEET.search(t.text) or FEUILLE.search(t.text):
            sheet.sheet_no, sheet.sheet_total = int(m[1]), int(m[2])
        if not sheet.plan and (m := PLAN.match(t.text)):
            sheet.plan = m[0]
        if autocad and not sheet.plan and (m := PROFIL.search(t.text)):
            sheet.plan = m[1]
        if autocad:
            sheet.slopes_pct += [_float(v) for v in SLOPE_TEXT.findall(t.text)]
        # AutoCAD: "Vers ..." are street names of the plan view, not the ends of the pipe.
        start, end = (None, None) if autocad else (FROM.search(t.text), TO.search(t.text))
        if start:
            sheet.start = re.sub(r"\s+", " ", start[1])
        if end:
            sheet.end = re.sub(r"\s+", " ", end[1])
        if pipe and t is not pipe and abs(t.centre[1] - pipe.centre[1]) < half_band:
            if found := PIPE.findall(t.text):
                pipe_titles.append(re.sub(r"[\s_]+", " ", t.text).strip())
                sheet.pipes += [(float(de), _float(pn)) for de, pn in found]
            if not sheet.use and (m := USE.search(t.text)):
                sheet.use = m[1].lower()
            continue
        if start or end or t.x < left:
            continue
        x = t.centre[0] if t.vertical else None  # a vertical label stands at its PK
        if autocad:  # the plan view above the profile is written across: only labels at a PK
            if x is None:
                continue
            if m := WORKS.search(t.text):
                name = re.sub(r"\s+", " ", _plain(m[1]))
                name = "Raccordement" if name.startswith("raccorde") else name.capitalize()
                sheet.labels.append((name.replace("Foncage", "Fonçage"), t.text, x))
                continue
        if m := EQUIPMENT.search(t.text):
            sheet.labels.append((m[1].capitalize(), t.text, x))
        elif (m := STRUCTURE.search(t.text)) and not PLAN.match(t.text):
            sheet.labels.append((m[1] + (f"-{m[2]}" if m[2] else ""), t.text, x))
    sheet.pipes = list(dict.fromkeys(sheet.pipes))
    sheet.pipe_title = " + ".join(dict.fromkeys(pipe_titles))


# --------------------------------------------------------------------------- #
# Conduits: sheets put together and checked
# --------------------------------------------------------------------------- #


def group_sheets(sheets: Iterable[Sheet], cfg: Mapping[str, Any]) -> list[Conduit]:
    """Put consecutive sheets together. A PK or a numbering that restarts = another conduit."""
    conduits: list[Conduit] = []
    for s in sheets:
        cur = conduits[-1] if conduits else None
        same_title = cur is not None and _title(s) == _title(cur.sheets[-1])
        known = {p.number: p for p in cur.points} if cur else {}
        joined = False
        if s.points and s.points[0].number in known:
            first = s.points[0]
            gap = abs(known[first.number].pk - first.pk)
            # Every pipe starts at point 1, PK 0: that one is not a joint.
            restart = first.number == cur.points[0].number
            joined = gap <= cfg["partial_distance_max_m"] and not restart
        if cur is None or not (joined or (same_title and _follows(s, cur))):
            conduits.append(Conduit([s], list(s.points), list(s.dropped)))
            cur = conduits[-1]
        else:
            if joined:
                cur.joints_checked += 1
            elif s.points and cur.points:
                cur.incomplete.append(
                    f"page {s.page} : raccord avec la planche précédente non vérifié "
                    f"(point {cur.points[-1].number} puis {s.points[0].number})"
                )
            cur.sheets.append(s)
            cur.dropped += s.dropped
            for p in s.points:
                if p.number in known:
                    _merge(known[p.number], p)
                else:
                    cur.points.append(p)
        if not s.points:
            cur.incomplete.append(f"page {s.page} : planche sans valeurs lisibles")
    for c in conduits:
        _check_sheet_numbers(c)
    return conduits


def _follows(s: Sheet, c: Conduit) -> bool:
    """True if the sheet does not restart (same title, no shared point with the same PK)."""
    if not s.points or not c.points:
        return True
    first, last = s.points[0], c.points[-1]
    return first.number == last.number or (first.number > last.number and first.pk > last.pk)


def _merge(a: Point, b: Point) -> None:
    """The same point on two sheets: compare, and fill what one sheet does not print."""
    for name in ("pk", "tn", "projet", "depth"):
        u, v = getattr(a, name), getattr(b, name)
        if u is None:
            setattr(a, name, v)
        elif v is not None and abs(u - v) > 0.005:  # printed with two decimals
            a.notes.append(
                f"ATTENTION valeurs différentes pages {a.page} et {b.page} ({u:.2f} / {v:.2f})"
            )


def _check_sheet_numbers(c: Conduit) -> None:
    """Sheets announced by the title ("Planche 03-20") against the sheets found."""
    totals = {s.sheet_total for s in c.sheets if s.sheet_total}
    numbers = [s.sheet_no for s in c.sheets]
    if not totals:
        c.flags.append("numéro de planche non imprimé")
    elif max(totals) != len(c.sheets):
        c.incomplete.append(f"{len(c.sheets)} planches lues sur {max(totals)} annoncées")
    elif numbers != list(range(1, len(c.sheets) + 1)):
        printed = ", ".join("?" if n is None else str(n) for n in numbers)
        c.flags.append(f"numéros de planche incohérents ({printed})")


def check_points(c: Conduit, cfg: Mapping[str, Any], depth_max_m: float) -> None:
    """Cross-check every row of a conduit; correct, deduce, flag or leave out (see the module)."""
    corrected = _check_pks(c, cfg)
    spanning = _spanning_partials(c.points, cfg["partial_distance_max_m"])
    _fill_levels(c.points, cfg)
    errors = {"partial": 0, "drawing": 0, "depth": 0}
    checked = {"partial": 2 * spanning, "drawing": 0}
    for prev, cur in zip(c.points, c.points[1:], strict=False):
        gap = cur.pk - prev.pk
        if cur.partial is not None:
            checked["partial"] += 1
            if abs(gap - cur.partial) > cfg["partial_distance_max_m"]:
                errors["partial"] += 1
                cur.notes.append(
                    f"ATTENTION distance partielle imprimée {cur.partial:.2f} m, "
                    f"différence des PK {gap:.2f} m"
                )
        if cur.drawn is not None:
            checked["drawing"] += 1
            if abs(gap - cur.drawn) > cfg["drawing_position_max_m"]:
                errors["drawing"] += 1
                cur.notes.append(
                    f"ATTENTION distance mesurée sur le dessin {cur.drawn:.1f} m, "
                    f"différence des PK {gap:.2f} m"
                )
    for p in c.points:
        if depth_gap(p.tn, p.projet, p.depth) > depth_max_m:
            errors["depth"] += 1
            p.notes.append("ATTENTION profondeur incohérente")

    def noted(text: str) -> int:
        return sum(any(text in n for n in p.notes) for p in c.points)

    intervals = max(len(c.points) - 1, 0)
    c.counts = {
        "points": len(c.points),
        "dropped": len(c.dropped),
        "pk_corrected": corrected,
        "projet_deduced": noted("projet non imprimé"),
        "projet_off_line": noted("hors de la droite"),
        "depth_deduced": noted("profondeur non imprimée"),
        "number_deduced": noted("numéro non imprimé"),
        "depth_errors": errors["depth"],
        "intervals": intervals,
        "partials_checked": checked["partial"],
        "partials_over_two_intervals": spanning,
        "partial_errors": errors["partial"],
        "drawing_checked": checked["drawing"],
        "drawing_errors": errors["drawing"],
        "joints_checked": c.joints_checked,
        "joint_errors": noted("valeurs différentes"),
    }
    for key, text in (
        ("dropped", "point(s) ou valeur(s) incertains écartés"),
        ("pk_corrected", "PK corrigé(s)"),
        ("projet_deduced", "altitude(s) projet non imprimées, déduites de TN - profondeur"),
        ("projet_off_line", "altitude(s) projet déduites hors de la pente voisine"),
        ("depth_deduced", "profondeur(s) non imprimées, déduites de TN - projet"),
        ("number_deduced", "numéro(s) de point déduits des voisins"),
        ("depth_errors", "profondeur(s) incohérentes"),
        ("partial_errors", "distance(s) partielles différentes des PK"),
        ("drawing_errors", "position(s) sur le dessin différentes des PK"),
        ("joint_errors", "point(s) différents d'une planche à l'autre"),
    ):
        if c.counts[key]:
            c.flags.append(f"{c.counts[key]} {text}")
    if missing := intervals - checked["partial"]:
        c.flags.append(f"{missing} intervalle(s) sans distance partielle pour contrôle")
    numbers = {p.number for p in c.points}
    absent = [
        n for n in range(min(numbers, default=0), max(numbers, default=0)) if n not in numbers
    ]
    if absent:
        c.flags.append(f"numéros de point absents : {', '.join(map(str, absent))}")


def _check_pks(c: Conduit, cfg: Mapping[str, Any]) -> int:
    """Correct an isolated wrong PK = previous PK + partial distance; leave out other disorder.

    A correction needs a second proof, the next point or the drawing, and no contrary one.
    Returns the number of corrections.
    """
    tol, tol_drawn = cfg["partial_distance_max_m"], cfg["drawing_position_max_m"]
    pts, corrected = c.points, 0
    for i in range(1, len(pts)):
        prev, cur = pts[i - 1], pts[i]
        if cur.partial is None or abs(cur.pk - prev.pk - cur.partial) <= tol:
            continue
        fixed = round(prev.pk + cur.partial, 2)
        proofs: dict[str, bool] = {}
        if i + 1 < len(pts) and pts[i + 1].partial is not None:
            proofs["le point suivant"] = abs(pts[i + 1].pk - fixed - pts[i + 1].partial) <= tol
        if cur.drawn is not None:
            proofs["le dessin"] = abs(cur.drawn - cur.partial) <= tol_drawn
        if not proofs or not all(proofs.values()):
            continue
        cur.notes.append(
            f"PK imprimé {cur.pk:.2f} incohérent, corrigé {fixed:.2f} = point {prev.number} "
            f"+ {cur.partial:.2f} m (confirmé par {' et '.join(proofs)})"
        )
        cur.pk = fixed
        corrected += 1
    kept: list[Point] = []
    cut = False  # the previous point was left out: the printed interval does not start at kept[-1]
    for p in pts:
        if kept and (p.pk <= kept[-1].pk or p.number <= kept[-1].number):
            last = kept[-1]
            c.dropped.append(
                f"page {p.page} : point {p.number} au PK {p.pk:.2f} après le point {last.number} "
                f"au PK {last.pk:.2f}, ordre incohérent"
            )
            cut = True
            continue
        if cut:
            p.partial = p.drawn = None
        kept.append(p)
        cut = False
    c.points = kept
    return corrected


def _spanning_partials(points: Sequence[Point], tol: float) -> int:
    """Number of partial distances that cover two intervals, removed from their point.

    A point added later on the drawing has no partial distance of its own: the printed one still
    goes from the point before it to the point after it, and checks the sum of the two.
    """
    found = 0
    for a, b, c in zip(points, points[1:], points[2:], strict=False):
        given = [p for p in (b, c) if p.partial is not None]
        if len(given) != 1:
            continue
        alone = given[0].pk - (a if given[0] is b else b).pk
        if abs(alone - given[0].partial) > tol >= abs(c.pk - a.pk - given[0].partial):
            given[0].partial = None
            found += 1
    return found


def _fill_levels(points: Sequence[Point], cfg: Mapping[str, Any]) -> None:
    """A level or a depth that is not printed follows from the two other printed values.

    The drawing often leaves the pipe level out where the slope does not change: the deduced
    level is then compared with the straight line between the neighbours that have one.
    """
    printed = [p for p in points if p.projet is not None]
    for p in points:
        if p.depth is None:
            p.depth = round(p.tn - p.projet, 2)
            p.notes.append("profondeur non imprimée, déduite = TN - projet")
        elif p.projet is None:
            p.projet = round(p.tn - p.depth, 2)
            p.notes.append("projet non imprimé, déduit = TN - profondeur")
            a = next((q for q in reversed(printed) if q.pk < p.pk), None)
            b = next((q for q in printed if q.pk > p.pk), None)
            if a and b:
                line = a.projet + (b.projet - a.projet) * (p.pk - a.pk) / (b.pk - a.pk)
                if abs(line - p.projet) > cfg["projet_line_max_m"]:
                    p.notes.append(
                        f"ATTENTION projet hors de la droite entre points voisins ({line:.2f})"
                    )


def locate(c: Conduit, cfg: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(equipment, structures) of a conduit with their approximate PK, read on the drawing."""
    equipment: list[dict[str, Any]] = []
    structures: list[dict[str, Any]] = []
    by_number = {p.number: p for p in c.points}
    for s in c.sheets:
        columns = [(p.x, by_number[p.number]) for p in s.points if p.number in by_number]
        for name, text, x in s.labels:
            pk = point = None
            if x is not None and columns and s.scale:
                if EQUIPMENT.fullmatch(name):
                    key = "equipment_label_offset_pt"
                    x += cfg[key if s.layout == COVADIS else "autocad_" + key]
                x0, p = min(columns, key=lambda q: abs(q[0] - x))
                pk = round(p.pk + (x - x0) / s.scale, 1)
                point = min(c.points, key=lambda q: abs(q.pk - pk)).number
            target = equipment if EQUIPMENT.fullmatch(name) else structures
            same = [e for e in target if e["name"] == name]
            if target is structures and any(e["nearest_point"] is None for e in same) and point:
                target[:] = [e for e in target if e["name"] != name or e["nearest_point"]]
            elif any(point in (e["nearest_point"], None) for e in same):
                continue  # printed again: plan view, or the next sheet at the shared point
            target.append(
                {"name": name, "label": text, "page": s.page, "pk_approx_m": pk}
                | {"nearest_point": point}
            )
    return equipment, structures


# --------------------------------------------------------------------------- #
# One PDF
# --------------------------------------------------------------------------- #


def import_texts(
    pages: Sequence[Sequence[Text]],
    source_pdf: str,
    cfg: Mapping[str, Any] | None = None,
    shapes: Sequence[Sequence[Shape]] | None = None,
) -> list[ImportResult]:
    """Profiles of one PDF from the texts of its pages (the file itself is not read).
    shapes: filled paths of each page (symbols of an AutoCAD plot), None = not read."""
    cfg = cfg or load_config("network_criteria")
    crit = cfg["pdf_import"]
    stem = safe_name(Path(source_pdf).stem)
    if not any(pages):
        return [_no_profile(source_pdf, stem, SCANNED, len(pages))]
    shapes = shapes or [()] * len(pages)
    sheets = [
        read_any_sheet(texts, n, crit, shapes[n - 1]) for n, texts in enumerate(pages, start=1)
    ]
    conduits = group_sheets([s for s in sheets if s is not None], crit)
    if not conduits:
        return [_no_profile(source_pdf, stem, NO_BANDS, len(pages))]
    out = []
    for i, c in enumerate(conduits, start=1):
        check_points(c, crit, cfg["profile"]["depth_consistency_max_m"])
        name, s = stem, c.sheets[0]
        if s.layout == AUTOCAD and s.plan:  # named by "Profil n°" (sheets may be several PDFs)
            name = safe_name(s.plan if len(conduits) == 1 else f"{s.plan}_{i:02d}")
        elif len(conduits) > 1:
            name = safe_name(f"{stem}_{i:02d}_{s.plan}_{s.start}_{s.end}")
        out.append(_result(c, source_pdf, name, cfg))
        out[-1].meta |= {"pdf_pages": len(pages), "profile_in_pdf": f"{i}/{len(conduits)}"}
    return out


def _result(c: Conduit, source_pdf: str, name: str, cfg: Mapping[str, Any]) -> ImportResult:
    """CSV text, status and meta data of a checked conduit."""
    pipes = list(dict.fromkeys(p for s in c.sheets for p in s.pipes))
    if len(pipes) > 1:
        c.flags.append("plusieurs DE/PN imprimés : limites à relever sur le dessin")
    elif not pipes:
        c.flags.append("DE et PN non imprimés")
    printed = len(c.points) + len(c.dropped)
    crit = cfg["pdf_import"]
    status = INCOMPLETE if c.incomplete else TO_CHECK if c.flags else OK
    text = None
    if len(c.points) < crit["min_points"] or len(c.points) < crit["min_read_ratio"] * printed:
        status = REJECTED
    else:
        if c.incomplete:  # the CSV alone must not pass for a whole pipe
            c.points[-1].notes.append("ATTENTION profil incomplet : " + " ; ".join(c.incomplete))
        text = to_csv(c.points)
        try:
            parse_profile(text, cfg["profile"])
        except ProfileError as exc:
            status, text = REJECTED, None
            c.flags += exc.errors
    equipment, structures = locate(c, crit)
    totals = [s.sheet_total for s in c.sheets if s.sheet_total]
    meta = {
        "generator": GENERATOR,
        "disclaimer": DISCLAIMER,
        "source_pdf": source_pdf,
        "status": status,
        "flags": c.incomplete + c.flags,
        "title": next((s.pipe_title for s in c.sheets if s.pipe_title), ""),
        "usage": next((s.use for s in c.sheets if s.use), ""),
        "kind": next((s.use for s in c.sheets if s.use), ""),
        "layout": c.sheets[0].layout,
        "plan": next((s.plan for s in c.sheets if s.plan), ""),
        "from": next((s.start for s in c.sheets if s.start), "") or _connection(structures, c, 0),
        "to": next((s.end for s in c.sheets if s.end), "") or _connection(structures, c, -1),
        "DE_mm": pipes[0][0] if len(pipes) == 1 else None,
        "PN_bar": pipes[0][1] if len(pipes) == 1 else None,
        "pipes": [
            {"DE_mm": de, "PN_bar": pn, "pages": [s.page for s in c.sheets if (de, pn) in s.pipes]}
            for de, pn in pipes
        ],
        "sheets": len(c.sheets),
        "sheets_announced": max(totals, default=None),
        "pages": [s.page for s in c.sheets],
        "length_m": round(c.points[-1].pk - c.points[0].pk, 2) if c.points else None,
        "points_printed": printed,
        "counts": c.counts,
        "dropped": c.dropped,
        "equipment": equipment,
        "structures": structures,
    }
    slopes = [v for s in c.sheets for v in s.slopes_pct]
    if slopes:  # the rule the designer applied: smallest slope printed each way
        rising, falling = [v for v in slopes if v > 0], [-v for v in slopes if v < 0]
        meta["slope_rule_pct"] = {
            "rising": min(rising) if rising else None, "falling": min(falling) if falling else None
        }  # fmt: skip
    return ImportResult(source_pdf, name, status, meta, text)


def _connection(structures: Sequence[Mapping[str, Any]], c: Conduit, end: int) -> str:
    """"raccordement sur X" written at the first / last point: X is the start / end of the pipe."""
    if not c.points:
        return ""
    point = c.points[end].number
    for st in structures:
        if st["name"] == "Raccordement" and st["nearest_point"] == point:
            return re.sub(r"\s+", " ", CONNECTION.sub("", st["label"])).strip()
    return ""


def _no_profile(source_pdf: str, name: str, status: str, n_pages: int | None) -> ImportResult:
    meta = {
        "generator": GENERATOR,
        "disclaimer": DISCLAIMER,
        "source_pdf": source_pdf,
        "status": status,
        "flags": [],
        "pdf_pages": n_pages,
    }
    return ImportResult(source_pdf, name, status, meta)


def to_csv(points: Iterable[Point]) -> str:
    """CSV text read by `profile.parse_profile`."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    for p in points:
        levels = [f"{v:.2f}" for v in (p.pk, p.tn, p.projet, p.depth)]
        w.writerow([p.number, *levels, "; ".join(p.notes)])
    return out.getvalue()


def import_pdf(path: str | Path, cfg: Mapping[str, Any] | None = None) -> list[ImportResult]:
    """Profiles of one PDF. Raises whatever pypdf raises on a damaged file."""
    import pypdf

    path = Path(path)
    return import_texts([read_texts(p) for p in pypdf.PdfReader(path).pages], path.name, cfg)


# --------------------------------------------------------------------------- #
# A folder of PDFs
# --------------------------------------------------------------------------- #


def import_folder(
    folder: str | Path, out: str | Path, cfg: Mapping[str, Any] | None = None
) -> list[ImportResult]:
    """Convert every PDF of `folder`: <name>.csv and <name>.meta.json in `out`.

    A damaged PDF is logged and reported, the others are still converted. The files written by a
    former import of the same PDFs are replaced, so that no outdated profile stays.
    """
    import pypdf

    out = Path(out)
    pdfs = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() == ".pdf")
    results: list[ImportResult] = []
    # PDFs printing the same "Profil n°" (AutoCAD: one PDF per "Feuille n° k/n") are one conduit:
    # their pages are read together, in the order of the sheet numbers.
    groups: dict[str, list[tuple[int, str, list[list[Text]], list[list[Shape]]]]] = {}
    for pdf in pdfs:
        try:
            reader = pypdf.PdfReader(pdf)
            pages = [read_texts(p) for p in reader.pages]
            joined = [t.text for page in pages for t in page]
            # symbols are read on AutoCAD plots only (Covadis drawings print every label)
            plot = any(PROFIL.search(t) for t in joined) and any(FEUILLE.search(t) for t in joined)
            shapes = [read_shapes(p) for p in reader.pages] if plot else [[] for _ in pages]
        except Exception as exc:  # whatever the damage, the other files must be read
            log.warning("%s : lecture impossible (%s: %s)", pdf.name, type(exc).__name__, exc)
            failed = _no_profile(pdf.name, safe_name(pdf.stem), FAILED, None)
            failed.meta["flags"] = [f"{type(exc).__name__}: {exc}"]
            results.append(failed)
            continue
        texts = [t.text for page in pages for t in page]
        profil = next((m[1] for t in texts if (m := PROFIL.search(t))), None)
        feuille = next((int(m[1]) for t in texts if (m := FEUILLE.search(t))), 0)
        groups.setdefault(f"profil:{profil}" if profil and feuille else pdf.name, []).append(
            (feuille, pdf.name, pages, shapes)
        )
    for members in groups.values():
        members.sort(key=lambda m: (m[0], m[1]))
        names = [m[1] for m in members]
        pages = [page for m in members for page in m[2]]
        found = import_texts(pages, " + ".join(names), cfg, [sh for m in members for sh in m[3]])
        if len(names) > 1:
            for r in found:
                r.meta["source_pdfs"] = names
        results += found
    sources = {p.name for p in pdfs}

    def former(m: dict[str, Any]) -> bool:
        given = set(m.get("source_pdfs") or [m.get("source_pdf")])
        return m.get("generator") == GENERATOR and bool(given & sources)

    write_results(results, out, former)
    return results


def write_results(
    results: Iterable[ImportResult], out: str | Path, former: Callable[[dict[str, Any]], bool]
) -> None:
    """Write <name>.csv and <name>.meta.json in `out`; a name already taken gets -2, -3...

    The files whose meta data satisfies `former` (former import of the same drawings by the same
    command) are deleted first. No other file is changed.
    """
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    _remove_former(out, former)
    # Windows ignores the case of file names.
    taken = {re.sub(r"(\.meta\.json|\.csv)$", "", p.name.lower()) for p in out.iterdir()}
    for r in results:
        base, k = r.name, 2
        while r.name.lower() in taken:
            r.name, k = f"{base}-{k}", k + 1
        taken.add(r.name.lower())
        r.meta["csv"] = f"{r.name}.csv" if r.csv_text else None
        if r.csv_text:
            (out / f"{r.name}.csv").write_text(r.csv_text, encoding="utf-8", newline="\n")
        (out / f"{r.name}.meta.json").write_text(
            json.dumps(r.meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def _remove_former(out: Path, former: Callable[[dict[str, Any]], bool]) -> None:
    """Delete the profiles whose meta data satisfies `former`, and only them."""
    for path in list(out.glob("*.meta.json")):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and former(meta):
            if meta.get("csv"):
                (out / Path(meta["csv"]).name).unlink(missing_ok=True)
            path.unlink()


def table(results: Iterable[ImportResult]) -> str:
    """Text table of `import-pl`: file, points, length, DE/PN, status, then the flags."""
    rows = [("Profil", "Points", "Longueur", "DE/PN", "État")]
    flags: list[list[str]] = [[]]
    for r in results:
        m = r.meta
        length = m.get("length_m")
        pipes = ", ".join(f"{p['DE_mm']:g}/{p['PN_bar']:g}" for p in m.get("pipes", []))
        rows.append(
            (
                r.name,
                f"{m['counts']['points']}/{m['points_printed']}" if "counts" in m else "-",
                "-" if length is None else f"{length:.2f} m",
                pipes or "-",
                r.status,
            )
        )
        flags.append(m["flags"])
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = []
    for row, notes in zip(rows, flags, strict=True):
        lines.append("  ".join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip())
        lines += [f"    - {n}" for n in notes]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Texts
# --------------------------------------------------------------------------- #


def safe_name(text: str) -> str:
    """File name without accents, spaces or signs: "Plan é (2)" -> "Plan_e_2"."""
    text = re.sub(r"[^A-Za-z0-9.-]+", "_", _ascii(text.replace("'", "p")))
    return text.strip("_.") or "profil"


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", _ascii(text)).strip().lower()


def _title(s: Sheet) -> tuple[str, str]:
    return _plain(s.start), _plain(s.end)


def _float(text: str) -> float:
    return float(text.replace(",", "."))
