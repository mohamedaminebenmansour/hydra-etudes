"""DXF of a profile drawing (spec_M14 §1, reader 3): the guitar table is read from TEXT / MTEXT / ATTRIB.

Rows are found by their French labels (accents, case, blanks ignored), the column of a value is the
one of the nearest vertical tick (LINE / LWPOLYLINE), rotated texts (90 / 270 degrees) are accepted.
Several tables in the drawing = several sheets, joined by `join_sheets` (repeated point checked).
Equipment labels drawn above the table are attached to the nearest column. Every value keeps the
rectangle it was read in (modelspace) as `source_box`. The engine reads geometry only: no LLM.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import ezdxf
import ezdxf.recover

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.pdf_import import safe_name
from hydra_etudes.m14_profil.join_sheets import JoinError, group_by_pl, join_sheets
from hydra_etudes.m14_profil.model import (
    ReadPoint,
    ReadProfile,
    ReadSheet,
    ReadValue,
    SheetInfo,
    SourceBox,
)  # fmt: skip
from hydra_etudes.m14_profil.readers.base import ReadError, finalize
from hydra_etudes.m14_profil.title import parse_title, plain

ROW_FIELDS = ("number", "tn", "projet", "depth", "pk", "partial")
NOT_A_PROFILE = (
    "Ce DXF ne contient pas de tableau de profil en long (lignes « Numéro de profils », « Altitudes TN », "
    "« Altitudes Projet », « Abscisses »...). S'il s'agit d'un plan, utilisez la commande import-dxf."
)


@dataclass
class TextItem:
    text: str
    x: float  # centre of the text box (modelspace)
    y: float
    height: float
    rotation: float = 0.0
    rect: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @property
    def box(self) -> SourceBox:
        return SourceBox(page=None, rect=self.rect)


@dataclass
class Table:
    labels: dict[str, TextItem] = field(default_factory=dict)  # row field -> label
    x_label: float = 0.0  # left of the table (smallest label x)
    spacing: float = 1.0  # distance between two rows
    ticks: list[float] = field(default_factory=list)
    cand: list[float] = field(default_factory=list)


def _cfg() -> dict[str, Any]:
    return load_config("profile_import")["dxf"]


def letters(text: str) -> str:
    return re.sub(r"[^A-Z]", "", plain(text))


def row_of(text: str, cfg: dict[str, Any]) -> str | None:
    """Row field a label names (« Altitudes TN » -> tn), None when it is not a row label."""
    comp = letters(text)
    if not comp or len(comp) > 40:
        return None
    for key in ("projet", "tn", "depth", "pk", "partial", "number"):
        if any(re.search(p, comp) for p in cfg["row_labels"][key]):
            return key
    return None


# --------------------------------------------------------------------------- #
# Texts and ticks of the modelspace
# --------------------------------------------------------------------------- #


def _box(text: str, x: float, y: float, h: float, rot: float, halign: str, valign: str,
         cfg: dict[str, Any], width: float | None = None) -> TextItem:  # fmt: skip
    """Text box (rotated rectangle -> its axis-aligned bounds) and its centre.

    halign: left / center / right of the insertion point along the text; valign: bottom / middle / top.
    """
    w = width if width else max(len(text), 1) * h * float(cfg["char_width_factor"])
    a = math.radians(rot)
    dx, dy = math.cos(a), math.sin(a)  # along the text
    nx, ny = -dy, dx  # normal (up of the text)
    s = {"left": 0.5, "center": 0.0, "right": -0.5}[halign] * w
    t = {"bottom": 0.5, "middle": 0.0, "top": -0.5}[valign] * h
    cx, cy = x + dx * s + nx * t, y + dy * s + ny * t
    ex = abs(dx) * w / 2 + abs(nx) * h / 2
    ey = abs(dy) * w / 2 + abs(ny) * h / 2
    return TextItem(text, cx, cy, h, rot % 360, (cx - ex, cy - ey, cx + ex, cy + ey))


def _from_text(e: Any, cfg: dict[str, Any], value: str | None = None) -> TextItem | None:
    text = (value if value is not None else e.dxf.text).strip()
    if not text:
        return None
    h = float(e.dxf.height) or 1.0
    hi = int(e.dxf.halign) if e.dxf.hasattr("halign") else 0
    vi = int(e.dxf.valign) if e.dxf.hasattr("valign") else 0
    halign = {0: "left", 1: "center", 2: "right", 4: "center"}.get(hi, "left")
    valign = "middle" if hi == 4 else {0: "bottom", 1: "bottom", 2: "middle", 3: "top"}[vi]
    p = e.dxf.align_point if (hi in (1, 2, 4) or vi) and e.dxf.hasattr("align_point") else e.dxf.insert
    rot = float(e.dxf.rotation) if e.dxf.hasattr("rotation") else 0.0
    width = None
    if e.dxf.hasattr("width") and float(e.dxf.width) not in (0.0, 1.0):
        width = len(text) * h * float(cfg["char_width_factor"]) * float(e.dxf.width)
    return _box(text, p[0], p[1], h, rot, halign, valign, cfg, width)


def _from_mtext(e: Any, cfg: dict[str, Any]) -> TextItem | None:
    text = " ".join(e.plain_text().split())
    if not text:
        return None
    h = float(e.dxf.char_height) or 1.0
    ap = int(e.dxf.attachment_point) if e.dxf.hasattr("attachment_point") else 1
    halign = {1: "left", 2: "center", 3: "right"}[(ap - 1) % 3 + 1]
    valign = {0: "top", 1: "middle", 2: "bottom"}[(ap - 1) // 3]
    rot = float(e.dxf.rotation) if e.dxf.hasattr("rotation") else 0.0
    if e.dxf.hasattr("text_direction") and not e.dxf.hasattr("rotation"):
        d = e.dxf.text_direction
        rot = math.degrees(math.atan2(d[1], d[0]))
    return _box(text, e.dxf.insert[0], e.dxf.insert[1], h, rot, halign, valign, cfg)


def collect(msp: Any, cfg: dict[str, Any], depth: int = 0) -> tuple[list[TextItem], list[tuple]]:
    """Texts (TEXT, MTEXT, ATTRIB of blocks) and vertical ticks (x, y0, y1) of a layout."""
    texts: list[TextItem] = []
    ticks: list[tuple[float, float, float]] = []
    for e in msp:
        kind = e.dxftype()
        item = None
        if kind == "TEXT":
            item = _from_text(e, cfg)
        elif kind == "MTEXT":
            item = _from_mtext(e, cfg)
        elif kind == "INSERT":
            for att in e.attribs:
                if it := _from_text(att, cfg):
                    texts.append(it)
            if depth < 2:
                try:
                    sub_t, sub_k = collect(e.virtual_entities(), cfg, depth + 1)
                    texts += sub_t
                    ticks += sub_k
                except (ezdxf.DXFError, AttributeError, TypeError, ValueError):
                    pass
        elif kind == "LINE":
            (x0, y0, _), (x1, y1, _) = e.dxf.start, e.dxf.end
            if abs(x1 - x0) <= 1e-3 * max(abs(y1 - y0), 1e-9) and y1 != y0:
                ticks.append((x0, min(y0, y1), max(y0, y1)))
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            pts = [(v[0], v[1]) for v in (e.get_points("xy") if kind == "LWPOLYLINE" else
                                          [tuple(v.dxf.location) for v in e.vertices])]
            if kind == "LWPOLYLINE" and e.closed or (kind == "POLYLINE" and e.is_closed):
                pts.append(pts[0])
            for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
                if abs(x1 - x0) <= 1e-3 * max(abs(y1 - y0), 1e-9) and y1 != y0:
                    ticks.append((x0, min(y0, y1), max(y0, y1)))
        if item:
            texts.append(item)
    if depth == 0:  # an ATTRIB can be met twice (attribs + block content)
        seen: set[tuple[str, float, float]] = set()
        unique = []
        for t in texts:
            key = (t.text, round(t.x, 4), round(t.y, 4))
            if key not in seen:
                seen.add(key)
                unique.append(t)
        texts = unique
    return texts, ticks


# --------------------------------------------------------------------------- #
# Tables (one per sheet), columns, cells
# --------------------------------------------------------------------------- #


def find_tables(labels: list[tuple[str, TextItem]], cfg: dict[str, Any]) -> list[Table]:
    """Row labels -> tables. Labels in the same column of the drawing (x within a few heights) form a
    stack; a row label repeated in the stack starts the next table (second sheet below the first)."""
    if not labels:
        return []
    htol = float(cfg["table_x_tol_heights"])
    groups: list[list[tuple[str, TextItem]]] = []
    for key, it in sorted(labels, key=lambda kv: kv[1].rect[0]):
        for g in groups:
            if abs(g[0][1].rect[0] - it.rect[0]) <= htol * it.height:
                g.append((key, it))
                break
        else:
            groups.append([(key, it)])
    tables: list[Table] = []
    for g in groups:
        current: dict[str, TextItem] = {}
        for key, it in sorted(g, key=lambda kv: -kv[1].y):
            if key in current:
                tables.append(_table(current))
                current = {}
            current[key] = it
        if current:
            tables.append(_table(current))
    return tables


def _table(labels: dict[str, TextItem]) -> Table:
    ys = sorted(i.y for i in labels.values())
    gaps = sorted(b - a for a, b in zip(ys, ys[1:], strict=False))
    spacing = gaps[len(gaps) // 2] if gaps else 3 * next(iter(labels.values())).height
    return Table(labels, min(i.rect[2] for i in labels.values()) - 1e-9, spacing or 1.0)


def _row_assign(it: TextItem, tables: list[Table], cfg: dict[str, Any]) -> tuple[Table, str] | None:
    """Table and row of a value: closest row in y among the labels to its left; the label nearest
    in x wins when several tables are side by side."""
    best = None
    for t in tables:
        if it.x < t.x_label:
            continue
        for key, lab in t.labels.items():
            dy = abs(it.y - lab.y)
            if dy <= float(cfg["row_tol_fraction"]) * t.spacing:
                score = (round(dy / (0.25 * it.height + 1e-9)), -lab.x)
                if best is None or score < best[0]:
                    best = (score, t, key)
    return None if best is None else (best[1], best[2])


def _table_ticks(tables: list[Table], ticks: list[tuple], cfg: dict[str, Any], height: float) -> None:
    merge = float(cfg["tick_merge_heights"]) * height
    for t in tables:
        t.cand = []
    for x, y0, y1 in ticks:
        best = None
        for t in tables:
            if x < t.x_label:
                continue
            ys = [lab.y for lab in t.labels.values()]
            lo, hi = min(ys) - t.spacing / 2, max(ys) + t.spacing / 2
            ov = min(hi, y1) - max(lo, y0)
            if ov <= 0 or (y1 - y0) > 3 * (hi - lo) + 4 * t.spacing:
                continue
            score = (ov, t.x_label)
            if best is None or score > best[0]:
                best = (score, t)
        if best:
            best[1].cand.append(x)
    for t in tables:
        xs = sorted(t.cand)
        t.ticks = []
        for x in xs:
            if not t.ticks or x - t.ticks[-1] > merge:
                t.ticks.append(x)


def _nearest(xs: list[float], x: float) -> int:
    return min(range(len(xs)), key=lambda i: abs(xs[i] - x))


def read_table(t: Table, items: list[TextItem], cfg: dict[str, Any], tables: list[Table]) -> tuple[
        list[ReadPoint], dict[int, float], list[TextItem]]:  # fmt: skip
    """Points of one table, x of each column, texts not in a row (title, equipment)."""
    cells: dict[tuple[int, str], list[TextItem]] = {}
    free: list[TextItem] = []
    own: list[tuple[TextItem, str]] = []
    for it in items:
        a = _row_assign(it, tables, cfg)
        if a is None:
            free.append(it)
        elif a[0] is t:
            own.append((it, a[1]))
    numbers = [(i, k) for i, k in own if k == "number" or re.search(r"[\d?_*#]", i.text)]
    xs = list(t.ticks)
    if not xs:  # no tick drawn: columns = x of the first row read (spec: nearest vertical tick)
        ref = "number" if any(k == "number" for _, k in numbers) else numbers[0][1] if numbers else ""
        xs = sorted({round(i.x, 6) for i, k in numbers if k == ref})
    if not xs:
        return [], {}, free
    for it, k in numbers:
        cells.setdefault((_nearest(xs, it.x), k), []).append(it)
    used = sorted({c for c, _ in cells})
    spacing = (xs[-1] - xs[0]) / max(len(xs) - 1, 1) if len(xs) > 1 else 1.0
    points: list[ReadPoint] = []
    colx: dict[int, float] = {}
    for n, c in enumerate(used):
        p = ReadPoint()
        for k in ROW_FIELDS:
            its = cells.get((c, k))
            if not its:
                continue
            its.sort(key=lambda i: (-i.y, i.x) if i.rotation in (0.0, 180.0) else (i.y, i.x))
            raw = "".join(i.text for i in its) if len(its) > 1 else its[0].text
            dist = min(abs(i.x - xs[c]) for i in its) / spacing if spacing else 0.0
            conf = max(0.5, 1.0 - min(0.5, dist))
            if len(its) > 1:
                conf = min(conf, 0.7)
            x0 = min(i.rect[0] for i in its)
            y0 = min(i.rect[1] for i in its)
            x1 = max(i.rect[2] for i in its)
            y1 = max(i.rect[3] for i in its)
            v = ReadValue.from_raw(raw, conf, SourceBox(None, (x0, y0, x1, y1)))
            setattr(p, k, v)
            if k == "number" and raw.strip()[:1].isalpha():
                p.label = raw.strip()
        if "number" not in t.labels:
            p.number = ReadValue(float(n + 1), None, 1.0, note="numéro déduit de l'ordre des colonnes")
        if "depth" not in t.labels and p.tn.value is not None and p.projet.value is not None:
            p.depth = ReadValue(round(p.tn.value - p.projet.value, 2), None, 1.0,
                                note="profondeur calculée : TN - projet")  # fmt: skip
        points.append(p)
        colx[len(points) - 1] = xs[c]
    return points, colx, free


def _equipment(free: list[TextItem], found: list[tuple[Table, dict[int, float], list[ReadPoint]]],
               cfg: dict[str, Any]) -> list[tuple[str, str, ReadPoint]]:  # fmt: skip
    """Equipment labels above a table (words of the config) -> nearest column of the closest table."""
    out = []
    for it in free:
        comp = letters(it.text).lower()
        name = next((n for w, n in cfg["equipment_words"].items() if w in comp), None)
        if name is None:
            continue
        best = None
        for table, cols, points in found:
            if not cols:
                continue
            top = max(lab.y for lab in table.labels.values())
            if it.y < top or it.x < table.x_label or it.x > max(cols.values()) + table.spacing:
                continue
            if best is None or it.y - top < best[0]:
                i = min(cols, key=lambda c: abs(cols[c] - it.x))
                best = (it.y - top, points[i])
        if best:
            out.append((name, it.text, best[1]))
    return out


def _title(free: list[TextItem], table: Table, cols: dict[int, float], points: list[ReadPoint],
           cfg: dict[str, Any], tables: list[Table]) -> str:  # fmt: skip
    """Texts of the title block nearest to this table, in reading order."""
    x_lo = table.x_label
    x_hi = (max(cols.values()) if cols else x_lo) + table.spacing
    words = [plain(w) for w in cfg["title_words"]]

    def dist(it: TextItem, t: Table, hi: float) -> float:
        tys = [lab.y for lab in t.labels.values()]
        dx = max(t.x_label - it.x, 0.0, it.x - hi)
        dy = max(min(tys) - it.y, 0.0, it.y - max(tys))
        return math.hypot(dx, dy)

    mine = []
    for it in free:
        if not any(w in plain(it.text) for w in words):
            continue
        d_own = dist(it, table, x_hi)
        others = [dist(it, t, t.x_label + 10 * (x_hi - x_lo)) for t in tables if t is not table]
        if all(d_own <= d for d in others):
            mine.append(it)
    mine.sort(key=lambda i: (-round(i.y / (i.height * 0.5 + 1e-9)), i.x))
    return " ".join(i.text for i in mine)


# --------------------------------------------------------------------------- #
# Reader
# --------------------------------------------------------------------------- #


def _open(path: Path) -> Any:
    try:
        return ezdxf.readfile(path)
    except ezdxf.DXFError:
        try:
            doc, _ = ezdxf.recover.readfile(path)
            return doc
        except Exception as exc:  # noqa: BLE001
            raise ReadError(f"DXF illisible : {path.name} ({exc})") from exc
    except OSError as exc:
        raise ReadError(f"DXF illisible : {path.name} ({exc})") from exc


def is_profile_drawing(path: str | Path) -> bool:
    """True when the DXF carries at least `min_rows` distinct row labels of a guitar table."""
    cfg = _cfg()
    texts, _ = collect(_open(Path(path)).modelspace(), cfg)
    return len({k for t in texts if (k := row_of(t.text, cfg))}) >= int(cfg["min_rows"])


def read_dxf_profile(path: str | Path) -> list[ReadProfile]:
    """Profiles of a DXF profile drawing (one per PL; the sheets of a PL are joined)."""
    path = Path(path)
    cfg = _cfg()
    texts, ticks = collect(_open(path).modelspace(), cfg)
    labels = [(k, t) for t in texts if (k := row_of(t.text, cfg))]
    if len({k for k, _ in labels}) < int(cfg["min_rows"]):
        raise ReadError(NOT_A_PROFILE)
    # a long text is not a row label (title block mentioning « Profil »)
    tables = find_tables(labels, cfg)
    label_ids = {id(t) for _, t in labels}
    items = [t for t in texts if id(t) not in label_ids]
    h = sorted(t.height for _, t in labels)[len(labels) // 2]
    _table_ticks(tables, ticks, cfg, h)
    sheets: list[ReadSheet] = []
    found: list[tuple[Table, dict[int, float], list[ReadPoint]]] = []
    free_all: list[TextItem] = []
    for t in tables:
        points, cols, free = read_table(t, items, cfg, tables)
        if not points:
            continue
        title = parse_title(_title(free, t, cols, points, cfg, tables))
        found.append((t, cols, points))
        free_all += free
        info = SheetInfo(index=title.sheet_index, total=title.sheet_total, pl=title.pl,
                         first_point=points[0].name, last_point=points[-1].name,
                         n_points=len(points))  # fmt: skip
        sheets.append(ReadSheet(points, title, info))
    if not sheets:
        raise ReadError("Aucune colonne de valeurs trouvée dans le tableau du profil en long "
                        "(vérifiez les traits verticaux et les textes du tableau).")
    equipment_all = _equipment(list({id(i): i for i in free_all}.values()), found, cfg)
    out: list[ReadProfile] = []
    groups = group_by_pl(sheets)
    for pl, group in groups.items():
        try:
            joined = join_sheets(group)
        except JoinError as exc:
            raise ReadError(exc.message) from exc
        title = replace(group[0].title, sheet_index=None)
        for s in group[1:]:
            title.DE_mm = title.DE_mm or s.title.DE_mm
            title.PN_bar = title.PN_bar or s.title.PN_bar
            title.type = title.type or s.title.type
        name = safe_name(path.stem if len(groups) == 1 or pl is None else f"{path.stem}_PL{pl}")
        prof = ReadProfile(name=name, source=path.name, reader="dxf_profile", points=joined.points,
                           sheets=[s.info for s in group], title=title, flags=list(joined.flags))  # fmt: skip
        finalize(prof)
        prof.repair_steps = joined.steps + prof.repair_steps
        seen: set[tuple[str, float | None]] = set()
        by_number = {p.number.value: p for p in joined.points}
        for nm, label, p in equipment_all:
            if p.number.value not in by_number:
                continue
            q = by_number[p.number.value]
            key = (nm, q.number.value)
            if key in seen:
                continue
            seen.add(key)
            prof.equipment.append({"name": nm, "label": label, "page": None,
                                   "pk_approx_m": q.pk.value, "nearest_point": q.number.value})  # fmt: skip
        out.append(prof)
    return out
