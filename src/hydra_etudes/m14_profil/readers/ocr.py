"""PDF without text layer (strokes or scan): OCR reader of the guitar table (spec_M14 §1 row 5, §2).

Method (spec_M14 §2): never the full page. The page is rendered once at low resolution only to find
the grid (long horizontal lines = row borders, vertical ticks = one column per profile); the table and
the band of labels above it are then rendered at >= 1200 dpi of the page, in slices. Rows are identified
by the left label cells (fuzzy match to the 6 French labels), every value cell is cropped, cleaned of
its ruled lines, rotated by -90 degrees and read alone by an OCR engine with the whitelist 0123456789.-P.
The repair rules of `repair.py` (projet = TN - ecart, abscisse = previous + partial) then confirm,
repair or put in review each value. Labels above the table (ventouse, vidange...) go to the nearest
column; the title block below the table gives PL / sheet / DE / PN so that sheets can be joined.

The OCR engine is a swappable function `(cell image, CellInfo) -> text`: the grid, crops, repair,
equipment, join and report are tested with a fake engine, Tesseract is only the default engine.
No LLM: geometry, OCR and rules only.
"""

from __future__ import annotations

import difflib
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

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
from hydra_etudes.m14_profil.readers.dxf_profile import letters, row_of
from hydra_etudes.m14_profil.title import parse_title

ROW_ORDER = ("number", "tn", "projet", "depth", "pk", "partial")

INSTALL_DEPS = (
    "Lecture OCR indisponible : les bibliothèques pypdfium2, pytesseract et Pillow ne sont pas installées. "
    "Installez-les avec :  pip install pypdfium2 pytesseract Pillow  (extra « ocr » du projet)."
)
INSTALL_TESSERACT = (
    "Ce PDF n'a pas de couche de texte (tracés ou scan) : il faut le moteur OCR Tesseract, qui n'est pas "
    "installé ou introuvable. Windows : installez Tesseract-OCR (installateur « UB-Mannheim », dossier "
    "C:\\Program Files\\Tesseract-OCR), puis relancez. Linux : sudo apt install tesseract-ocr. "
    "Sinon, exportez le plan en DXF, ou en PDF avec le texte (PDFSHX = 1), ou fournissez un CSV / XLSX."
)
NO_TABLE = (
    "Aucun tableau de profil en long (lignes « Numéro de profils », « Altitudes TN », « Altitudes Projet »...) "
    "n'a été reconnu dans ce PDF sans texte."
)


@dataclass(frozen=True)
class CellInfo:
    """What the engine is asked to read. `kind`: value (guitar cell), label (left cell), text (equipment
    label above the table), title (title block line). `field` = row field of a value / label cell,
    `col` = column (value), band (label) or order (text, title) index; `rect` in PDF points."""

    kind: str
    field: str | None
    col: int
    page: int
    rect: tuple[float, float, float, float]
    sheet: int = 0


OcrEngine = Callable[[np.ndarray, CellInfo], str]  # cell image (uint8, ink = 0, white = 255) -> text


# --------------------------------------------------------------------------- #
# Dependencies and Tesseract (lazy: importing this module never needs them)
# --------------------------------------------------------------------------- #


def _cfg() -> dict[str, Any]:
    return load_config("profile_import")["ocr"]


def _pdfium() -> Any:
    try:
        import pypdfium2
    except ImportError as exc:
        raise ReadError(INSTALL_DEPS) from exc
    return pypdfium2


def find_tesseract(cfg: dict[str, Any] | None = None) -> str | None:
    """Path of the tesseract program: PATH, then the usual Windows folders, else None."""
    cfg = cfg or _cfg()
    found = shutil.which("tesseract")
    if found:
        return found
    for p in cfg["tesseract"]["windows_paths"]:
        if os.path.isfile(p):
            return p
    return None


def ocr_status() -> tuple[bool, str]:
    """(True, "") when pypdfium2, pytesseract, Pillow and Tesseract are all usable, else (False, reason)."""
    try:
        import PIL  # noqa: F401
        import pypdfium2  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        return False, INSTALL_DEPS
    if find_tesseract() is None:
        return False, INSTALL_TESSERACT
    return True, ""


def tesseract_engine(cfg: dict[str, Any] | None = None) -> OcrEngine:
    """Default engine: one single-line Tesseract call per image. Raises ReadError (French) if missing."""
    cfg = cfg or _cfg()
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise ReadError(INSTALL_DEPS) from exc
    exe = find_tesseract(cfg)
    if exe is None:
        raise ReadError(INSTALL_TESSERACT)
    pytesseract.pytesseract.tesseract_cmd = exe
    t = cfg["tesseract"]

    def engine(img: np.ndarray, info: CellInfo) -> str:
        opts = f"--psm {int(t['psm'])} --dpi 300"
        if info.kind == "value":
            opts += f" -c tessedit_char_whitelist={t['whitelist_value']}"
        try:
            return str(pytesseract.image_to_string(Image.fromarray(img), lang=t["lang"], config=opts,
                                                   timeout=float(t["timeout_s"]))).strip()
        except (RuntimeError, pytesseract.TesseractError):  # timeout or engine error: unreadable cell
            return ""

    return engine


# --------------------------------------------------------------------------- #
# Image helpers (numpy only)
# --------------------------------------------------------------------------- #


def segments_1d(v: np.ndarray, gap: int = 0) -> list[tuple[int, int]]:
    """Runs [s, e) of True in a 1-D bool array; runs closer than `gap` + 1 are merged."""
    if v.size == 0:
        return []
    d = np.diff(np.concatenate(([0], v.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    out: list[tuple[int, int]] = []
    for s, e in zip(starts.tolist(), ends.tolist(), strict=True):
        if out and s - out[-1][1] <= gap:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def longest_run(v: np.ndarray, gap: int = 0) -> tuple[int, int]:
    """(start, end) of the longest run of True (gaps <= `gap` bridged); (0, 0) when none."""
    segs = segments_1d(v, gap)
    return max(segs, key=lambda se: se[1] - se[0]) if segs else (0, 0)


def erase_rules(mask: np.ndarray, min_h: int, min_v: int) -> np.ndarray:
    """Copy of `mask` without the straight horizontal runs >= min_h and vertical runs >= min_v pixels."""
    out = mask.copy()
    if min_v > 0:
        for x in np.flatnonzero(mask.sum(axis=0) >= min_v).tolist():
            for s, e in segments_1d(mask[:, x]):
                if e - s >= min_v:
                    out[s:e, x] = False
    if min_h > 0:
        for y in np.flatnonzero(mask.sum(axis=1) >= min_h).tolist():
            for s, e in segments_1d(mask[y, :]):
                if e - s >= min_h:
                    out[y, s:e] = False
    return out


def prepare_cell(gray: np.ndarray, cfg: dict[str, Any], rotate: bool = True,
                 rule_fraction: float | None = None) -> np.ndarray | None:  # fmt: skip
    """Cell crop -> engine image: ruled lines erased, rotated by -90 degrees (text bottom -> top becomes
    left -> right), strokes touching the end of the crop (the neighbour's overlap) dropped, padded.
    None when the cell holds no ink."""
    mask = gray < int(cfg["ink_threshold"])
    if not mask.any():
        return None
    frac = float(cfg["rule_min_fraction"] if rule_fraction is None else rule_fraction)
    mask = erase_rules(mask, int(frac * mask.shape[1]), int(frac * mask.shape[0]))
    if rotate:
        mask = np.rot90(mask, k=-1)  # clockwise
    if cfg["drop_edge_segments"] and mask.any():
        mask = mask.copy()
        segs = segments_1d(mask.any(axis=0))
        ends = []
        if segs and segs[0][0] == 0:
            ends.append(segs[0])
        if segs and segs[-1][1] == mask.shape[1] and segs[-1] not in ends:
            ends.append(segs[-1])
        for a, b in ends:
            mask[:, a:b] = False
    if not mask.any():
        return None
    ys, xs = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    pad = int(cfg["pad_px"])
    core = mask[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    img = np.full((core.shape[0] + 2 * pad, core.shape[1] + 2 * pad), 255, dtype=np.uint8)
    img[pad:pad + core.shape[0], pad:pad + core.shape[1]][core] = 0
    return img


class Region:
    """A rectangle of a page (points, origin top-left) rendered at `dpi`; crops by points."""

    def __init__(self, page: Any, rect: tuple[float, float, float, float], dpi: float) -> None:
        w, h = page.get_size()
        x0, y0 = max(0.0, rect[0]), max(0.0, rect[1])
        x1, y1 = min(float(w), rect[2]), min(float(h), rect[3])
        if x1 - x0 < 1 or y1 - y0 < 1:
            raise ReadError("Zone de lecture vide sur la page du PDF.")
        bitmap = page.render(scale=dpi / 72.0, crop=(x0, h - y1, w - x1, y0), grayscale=True)
        img = np.asarray(bitmap.to_numpy())
        self.img = img.reshape(img.shape[0], img.shape[1]) if img.ndim == 3 else img
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.sx = self.img.shape[1] / (x1 - x0)
        self.sy = self.img.shape[0] / (y1 - y0)

    def px(self, x: float, y: float) -> tuple[int, int]:
        return round((x - self.x0) * self.sx), round((y - self.y0) * self.sy)

    def pt(self, u: float, v: float) -> tuple[float, float]:
        return self.x0 + u / self.sx, self.y0 + v / self.sy

    def crop(self, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
        u0, v0 = self.px(x0, y0)
        u1, v1 = self.px(x1, y1)
        h, w = self.img.shape
        return self.img[max(0, v0):min(h, v1), max(0, u0):min(w, u1)]


# --------------------------------------------------------------------------- #
# Grid
# --------------------------------------------------------------------------- #


@dataclass
class HLine:
    y: float  # points, origin top
    x0: float
    x1: float


@dataclass
class Grid:
    """Grid of one table, points, origin top-left of the page."""

    x0: float
    x1: float
    ys: list[float]  # row borders, top to bottom
    separator: float  # right edge of the label cells
    ticks: list[float]  # one per column
    columns: list[tuple[float, float]] = field(default_factory=list)  # x range of the crop of each column

    @property
    def top(self) -> float:
        return self.ys[0]

    @property
    def bottom(self) -> float:
        return self.ys[-1]

    @property
    def n_bands(self) -> int:
        return len(self.ys) - 1


def horizontal_lines(low: Region, cfg: dict[str, Any], thr: int) -> list[HLine]:
    """Long horizontal lines of the low resolution render (points)."""
    mask = low.img < thr
    width = mask.shape[1]
    min_len = int(float(cfg["h_line_min_fraction"]) * width)
    gap = max(1, round(float(cfg["gap_pt"]) * low.sx))
    rows: list[tuple[int, int, int]] = []
    for y in np.flatnonzero(mask.sum(axis=1) >= min_len).tolist():
        s, e = longest_run(mask[y], gap)
        if e - s >= min_len:
            rows.append((y, s, e))
    lines: list[HLine] = []
    group: list[tuple[int, int, int]] = []
    for r in rows + [(10**9, 0, 0)]:
        if group and r[0] - group[-1][0] > 2:
            ys = [g[0] for g in group]
            lines.append(HLine(low.pt(0, sum(ys) / len(ys) + 0.5)[1],
                               low.pt(min(g[1] for g in group), 0)[0],
                               low.pt(max(g[2] for g in group), 0)[0]))  # fmt: skip
            group = []
        group.append(r)
    return lines


def table_blocks(lines: list[HLine], page_w: float, page_h: float, cfg: dict[str, Any]) -> list[list[HLine]]:
    """Consecutive lines with the same x extent and a bounded gap = the borders of one table."""
    tol = float(cfg["block_x_tol_fraction"]) * page_w
    gap_max = float(cfg["row_gap_max_fraction"]) * page_h
    blocks: list[list[HLine]] = []
    for ln in sorted(lines, key=lambda s: s.y):
        cur = blocks[-1] if blocks else None
        if cur and abs(ln.x0 - cur[0].x0) <= tol and abs(ln.x1 - cur[0].x1) <= tol and ln.y - cur[-1].y <= gap_max:
            cur.append(ln)
        else:
            blocks.append([ln])
    return [b for b in blocks if len(b) >= 3]


def vertical_ticks(low: Region, x0: float, x1: float, ys: list[float], cfg: dict[str, Any],
                   thr: int) -> list[float]:  # fmt: skip
    """x (points) of the vertical lines of the table at least `tick_min_row_fraction` of a row high."""
    u0, v0 = low.px(x0, ys[0])
    u1, v1 = low.px(x1, ys[-1])
    mask = low.img[v0:v1 + 1, max(0, u0 - 3):u1 + 4] < thr
    row_h = min(b - a for a, b in zip(ys, ys[1:], strict=False)) * low.sy
    min_len = float(cfg["tick_min_row_fraction"]) * row_h
    gap = 0  # strict: glyph tops of a rotated text must not bridge into a tick
    hit = np.zeros(mask.shape[1], dtype=bool)
    for x in np.flatnonzero(mask.sum(axis=0) >= min_len).tolist():
        s_, e_ = longest_run(mask[:, x], gap)
        hit[x] = e_ - s_ >= min_len
    left = max(0, u0 - 3)
    centres = [(a + b - 1) / 2 + left for a, b in segments_1d(hit, 1)]
    return [low.pt(c + 0.5, 0)[0] for c in centres]


def build_grid(low: Region, block: list[HLine], cfg: dict[str, Any]) -> Grid:
    """Grid of one block of lines: label / values separator, one column per tick."""
    thr = int(cfg.get("locate_threshold", cfg["ink_threshold"]))
    ys = [ln.y for ln in block]
    x0 = float(np.median([ln.x0 for ln in block]))
    x1 = float(np.median([ln.x1 for ln in block]))
    cands = sorted(vertical_ticks(low, x0, x1, ys, cfg, thr))
    if len(cands) < 2:
        raise ReadError("Colonnes introuvables : traits verticaux du tableau non détectés dans le PDF.")
    spacing = float(np.median(np.diff(cands)))
    cands = [c for c in cands if x1 - c > 0.35 * spacing] if len(cands) > 2 else cands  # right border
    cands = [c for c in cands if c - x0 > 0.35 * spacing]
    sep = next((c for c in cands if c - x0 > float(cfg["separator_gap_factor"]) * spacing), cands[0])
    ticks = [c for c in cands if c > sep + 0.35 * spacing]
    if cfg["column_mode"] == "cell":
        edges = [sep] + ticks if ticks and ticks[0] - sep > 0.35 * spacing else ticks
        if edges[-1] < x1 - 0.35 * spacing:
            edges.append(x1)
        cols = list(zip(edges, edges[1:], strict=False))
        ticks = [(a + b) / 2 for a, b in cols]
    else:
        if not ticks:
            raise ReadError("Colonnes introuvables : aucun trait vertical après les cellules de libellés.")
        mid = [(a + b) / 2 for a, b in zip(ticks, ticks[1:], strict=False)]
        lo = [max(sep, ticks[0] - spacing / 2)] + mid
        hi = mid + [min(x1 + spacing / 2, ticks[-1] + spacing / 2)]
        cols = list(zip(lo, hi, strict=True))
    return Grid(x0, x1, ys, sep, ticks, cols)


# --------------------------------------------------------------------------- #
# Rows, values, labels
# --------------------------------------------------------------------------- #


def match_label(text: str, cfg: dict[str, Any], dxf_cfg: dict[str, Any]) -> tuple[str | None, float]:
    """(row field, similarity) of the OCR text of a left cell: French label regexes, then fuzzy match."""
    comp = letters(text)
    if not comp:
        return None, 0.0
    key = row_of(text, dxf_cfg)
    if key:
        return key, 1.0
    best, score = None, 0.0
    for field_, canon in cfg["row_label_text"].items():
        r = difflib.SequenceMatcher(None, comp, letters(canon)).ratio()
        if r > score:
            best, score = field_, r
    return (best, score) if score >= float(cfg["label_min_ratio"]) else (None, score)


def identify_rows(texts: list[str], cfg: dict[str, Any], dxf_cfg: dict[str, Any]) -> tuple[dict[int, str], list[str]]:
    """Band index -> row field. A field is given to its best band only; with one band and one field left
    the elimination is used (flagged)."""
    scored = []
    for i, t in enumerate(texts):
        f, s = match_label(t, cfg, dxf_cfg)
        if f:
            scored.append((s, i, f))
    rows: dict[int, str] = {}
    used: set[str] = set()
    for _s, i, f in sorted(scored, key=lambda x: -x[0]):
        if i not in rows and f not in used:
            rows[i] = f
            used.add(f)
    flags: list[str] = []
    left_b = [i for i in range(len(texts)) if i not in rows]
    left_f = [f for f in ROW_ORDER if f not in used]
    if len(left_b) == 1 and len(left_f) == 1 and len(rows) >= int(dxf_cfg["min_rows"]):
        rows[left_b[0]] = left_f[0]
        flags.append(f"ligne « {left_f[0]} » déduite par élimination (libellé illisible)")
    return rows, flags


NUM_FULL = re.compile(r"-?\d+\.\d{2}")
NUM_SHORT = re.compile(r"(-?\d+)\.(\d{0,1})")
NUMBER = re.compile(r"P?\d+")


def clean_text(text: str, field_: str, cfg: dict[str, Any], decimals: int = 2) -> tuple[str | None, float]:
    """Raw text of a cell and its confidence. A missing last decimal (hidden by the neighbour) becomes
    « ? » so that the repair rules can give it; nothing else is guessed."""
    t = re.sub(r"\s+", "", text or "").replace(",", ".").lstrip(".")
    ok, odd = float(cfg["confidence_format_ok"]), float(cfg["confidence_format_odd"])
    if not t:
        return None, ok
    if field_ == "number":
        return t, ok if NUMBER.fullmatch(t) else odd
    if NUM_FULL.fullmatch(t) and len(t.split(".")[1]) == decimals:
        return t, ok
    m = NUM_SHORT.fullmatch(t)
    if m and len(m[2]) < decimals:
        return f"{m[1]}.{m[2]}{'?' * (decimals - len(m[2]))}", odd
    return t, odd


def read_cells(region: Region, grid: Grid, rows: dict[int, str], page: int, sheet: int, engine: OcrEngine,
               cfg: dict[str, Any], page_h: float) -> list[ReadPoint]:  # fmt: skip
    """One ReadPoint per column: every value cell cropped, cleaned, rotated and read alone."""
    margin = float(cfg["cell_margin_pt"])
    decimals = int(load_config("profile_import")["repair"]["decimals"])
    points: list[ReadPoint] = []
    for c, (cx0, cx1) in enumerate(grid.columns):
        p = ReadPoint()
        for b, f in rows.items():
            rect = (cx0, grid.ys[b] + margin, cx1, grid.ys[b + 1] - margin)
            pdf_rect = (rect[0], page_h - rect[3], rect[2], page_h - rect[1])
            img = prepare_cell(region.crop(*rect), cfg)
            raw, conf = (None, 1.0)
            if img is not None:
                text = engine(img, CellInfo("value", f, c, page, pdf_rect, sheet))
                raw, conf = clean_text(text, f, cfg, decimals)
            v = ReadValue.from_raw(raw, conf, SourceBox(page, pdf_rect))
            setattr(p, f, v)
            if f == "number" and raw and raw.strip()[:1].isalpha():
                p.label = raw.strip()
        points.append(p)
    return points


# --------------------------------------------------------------------------- #
# Equipment labels above the table, title block below it
# --------------------------------------------------------------------------- #


def equipment_name(text: str, dxf_cfg: dict[str, Any], cfg: dict[str, Any]) -> str | None:
    """Printed name of the equipment a (noisy) OCR text names, None when it names none."""
    comp = letters(text).lower()
    best, score = None, 0.0
    for word, name in dxf_cfg["equipment_words"].items():
        if word in comp:
            return str(name)
        n = len(word)
        for i in range(max(1, len(comp) - n + 1)):
            r = difflib.SequenceMatcher(None, word, comp[i:i + n]).ratio()
            if r > score:
                best, score = str(name), r
    return best if score >= float(cfg["fuzzy_min_ratio"]) else None


def read_equipment(region: Region, grid: Grid, page: int, sheet: int, engine: OcrEngine, cfg: dict[str, Any],
                   dxf_cfg: dict[str, Any], points: list[ReadPoint], page_h: float) -> list[tuple[str, str, ReadPoint, int]]:  # fmt: skip
    """Rotated labels of the band above the table -> (name, text, nearest point, page)."""
    top = max(0.0, grid.top - float(cfg["label_band_pt"]))
    band = region.img[region.px(0, top)[1]:region.px(0, grid.top)[1] - 1, :]
    if band.size == 0:
        return []
    mask = band < int(cfg["ink_threshold"])
    sx = region.sx
    mask = erase_rules(mask, int(0.8 * mask.shape[1]), int(0.8 * mask.shape[0]))
    gap = max(1, round(float(cfg["text_block_gap_pt"]) * sx))
    min_w = float(cfg["text_block_min_pt"]) * sx
    out: list[tuple[str, str, ReadPoint, int]] = []
    done = 0
    for bx0, bx1 in segments_1d(mask.any(axis=0), gap):
        if bx1 - bx0 < min_w or done >= int(cfg["max_label_blocks"]):
            continue
        rows_ = np.flatnonzero(mask[:, bx0:bx1].any(axis=1))
        by0, by1 = int(rows_[0]), int(rows_[-1]) + 1
        x_a, y_a = region.pt(bx0, region.px(0, top)[1] + by0)
        x_b, y_b = region.pt(bx1, region.px(0, top)[1] + by1)
        gray = band[by0:by1, bx0:bx1]
        img = prepare_cell(gray, {**cfg, "drop_edge_segments": False}, rotate=True, rule_fraction=2.0)
        if img is None:
            continue
        done += 1
        text = engine(img, CellInfo("text", None, done - 1, page, (x_a, page_h - y_b, x_b, page_h - y_a), sheet))
        name = equipment_name(text, dxf_cfg, cfg)
        if name and grid.ticks and points:
            i = min(range(len(grid.ticks)), key=lambda k: abs(grid.ticks[k] - (x_a + x_b) / 2))
            out.append((name, text.strip(), points[i], page))
    return out


def read_title(page_obj: Any, grid: Grid, limit_y: float, page: int, sheet: int, engine: OcrEngine,
               cfg: dict[str, Any], page_h: float, page_w: float) -> str:  # fmt: skip
    """Text lines of the strip below the table (title block), read segment by segment."""
    tcfg = cfg["title"]
    y0, y1 = grid.bottom + 2.0, min(limit_y, page_h)
    if y1 - y0 < 6:
        return ""
    reg = Region(page_obj, (0.0, y0, page_w, y1), float(tcfg["dpi"]))
    mask = reg.img < int(cfg["ink_threshold"])
    rule = int(float(tcfg.get("rule_min_pt", 15)) * reg.sx)
    mask = erase_rules(mask, rule, rule)
    texts: list[str] = []
    n = 0
    for ly0, ly1 in segments_1d(mask.any(axis=1), max(1, round(0.4 * reg.sy))):
        if ly1 - ly0 < 3 * reg.sy / 2:
            continue
        line = mask[ly0:ly1]
        gap = max(1, round(float(tcfg["segment_gap_factor"]) * (ly1 - ly0)))
        for sx0, sx1 in segments_1d(line.any(axis=0), gap):
            if n >= int(tcfg["max_segments"]):
                break
            gray = np.where(line[:, sx0:sx1], 0, 255).astype(np.uint8)
            img = prepare_cell(gray, {**cfg, "drop_edge_segments": False}, rotate=False, rule_fraction=2.0)
            if img is None:
                continue
            xa, ya = reg.pt(sx0, ly0)
            xb, yb = reg.pt(sx1, ly1)
            texts.append(engine(img, CellInfo("title", None, n, page, (xa, page_h - yb, xb, page_h - ya), sheet)).strip())
            n += 1
    return " ".join(t for t in texts if t)


# --------------------------------------------------------------------------- #
# Page, file
# --------------------------------------------------------------------------- #


@dataclass
class PageRead:
    sheets: list[ReadSheet] = field(default_factory=list)
    equipment: list[tuple[str, str, ReadPoint, int]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def read_page(page_obj: Any, number: int, engine: OcrEngine, cfg: dict[str, Any], sheet0: int = 0) -> PageRead:
    """Tables of one page. Pages without a table give an empty result."""
    dxf_cfg = load_config("profile_import")["dxf"]
    pw, ph = (float(v) for v in page_obj.get_size())
    low = Region(page_obj, (0.0, 0.0, pw, ph), float(cfg["locate_dpi"]))
    thr = int(cfg.get("locate_threshold", 200))
    blocks = table_blocks(horizontal_lines(low, cfg, thr), pw, ph, cfg)
    res = PageRead()
    for k, block in enumerate(blocks):
        sheet = sheet0 + len(res.sheets)
        try:
            grid = build_grid(low, block, cfg)
        except ReadError as exc:
            res.flags.append(f"page {number} : {exc.args[0]}")
            continue
        top = max(0.0, grid.top - float(cfg["label_band_pt"]))
        # label cells at the left, values and label band: rendered at the spec resolution, in slices
        dpi = float(cfg["dpi"])
        left = Region(page_obj, (grid.x0 - 1, grid.top - 1, grid.separator + 1, grid.bottom + 1), dpi)
        texts: list[str] = []
        rows: dict[int, str] = {}
        flags: list[str] = []
        for rot in (int(cfg["label_rotation_deg"]), 90 - int(cfg["label_rotation_deg"])):
            texts = []
            for b in range(grid.n_bands):
                rect = (grid.x0, grid.ys[b] + 0.6, grid.separator, grid.ys[b + 1] - 0.6)
                img = prepare_cell(left.crop(*rect), cfg, rotate=bool(rot), rule_fraction=0.9)
                pdf_rect = (rect[0], ph - rect[3], rect[2], ph - rect[1])
                texts.append("" if img is None else engine(img, CellInfo("label", None, b, number, pdf_rect, sheet)))
            rows, flags = identify_rows(texts, cfg, dxf_cfg)
            if len(rows) >= int(dxf_cfg["min_rows"]):
                break
        if len(rows) < int(dxf_cfg["min_rows"]):
            res.flags.append(f"page {number} : cellules de libellés non reconnues ({'; '.join(texts)})")
            continue
        n_cols = len(grid.columns)
        points: list[ReadPoint] = [ReadPoint() for _ in range(n_cols)]
        equip: list[tuple[str, str, ReadPoint, int]] = []
        step_w = float(cfg["chunk_width_pt"])
        c = 0
        while c < n_cols:
            c1 = c + 1
            while c1 < n_cols and grid.columns[c1][1] - grid.columns[c][0] <= step_w:
                c1 += 1
            sub = Grid(grid.x0, grid.x1, grid.ys, grid.separator, grid.ticks[c:c1], grid.columns[c:c1])
            reg = Region(page_obj, (sub.columns[0][0], top, sub.columns[-1][1], grid.bottom + 1), dpi)
            got = read_cells(reg, sub, rows, number, sheet, engine, cfg, ph)
            for j, pt in enumerate(got):
                points[c + j] = pt
            equip += read_equipment(reg, sub, number, sheet, engine, cfg, dxf_cfg, got, ph)
            c = c1
        for i, p in enumerate(points):
            if "number" not in rows.values():
                p.number = ReadValue(float(i + 1), None, 1.0, note="numéro déduit de l'ordre des colonnes")
            if "depth" not in rows.values() and p.tn.value is not None and p.projet.value is not None:
                p.depth = ReadValue(round(p.tn.value - p.projet.value, 2), None, 1.0,
                                    note="profondeur calculée : TN - projet")  # fmt: skip
        points = [p for p in points if any(c_.raw for c_ in p.cells().values())]
        if not points:
            continue
        limit = blocks[k + 1][0].y - 1 if k + 1 < len(blocks) else ph
        title = parse_title(read_title(page_obj, grid, limit, number, sheet, engine, cfg, ph, pw))
        info = SheetInfo(page=number, index=title.sheet_index, total=title.sheet_total, pl=title.pl,
                         first_point=points[0].name, last_point=points[-1].name, n_points=len(points))  # fmt: skip
        res.sheets.append(ReadSheet(points, title, info))
        res.equipment += equip
        res.flags += [f"page {number} : {f}" for f in flags]
    return res


def read_pdf_ocr(path: str | Path, engine: OcrEngine | None = None) -> list[ReadProfile]:
    """Profiles of a PDF without text, read by OCR cell by cell. `engine` swaps the OCR (tests);
    by default Tesseract, whose absence gives a French installation message."""
    path = Path(path)
    cfg = _cfg()
    pdfium = _pdfium()
    engine = engine or tesseract_engine(cfg)
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"PDF illisible : {path.name} ({exc})") from exc
    sheets: list[ReadSheet] = []
    equipment: list[tuple[str, str, ReadPoint, int]] = []
    notes: list[str] = []
    try:
        for i in range(len(doc)):
            pg = doc[i]
            try:
                r = read_page(pg, i + 1, engine, cfg, len(sheets))
            finally:
                pg.close()
            sheets += r.sheets
            equipment += r.equipment
            notes += r.flags
    finally:
        doc.close()
    if not sheets:
        raise ReadError(NO_TABLE + (" " + " ".join(notes) if notes else ""))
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
        prof = ReadProfile(name=name, source=path.name, reader="ocr", points=joined.points,
                           sheets=[s.info for s in group], title=title, flags=list(joined.flags) + notes)  # fmt: skip
        if pl is None and len(groups) == 1 and len(sheets) > 1:
            prof.flags.append("titres non lus : numéro de PL et feuilles inconnus, feuilles jointes dans l'ordre des pages")
        finalize(prof)
        prof.repair_steps = joined.steps + prof.repair_steps
        by_number = {p.number.value: p for p in joined.points}
        seen: set[tuple[str, float | None]] = set()
        on_sheets = {id(p) for s in group for p in s.points}
        for nm, label, p, pg_no in equipment:
            if id(p) not in on_sheets:
                continue
            q = by_number.get(p.number.value)
            if q is None or (nm, q.number.value) in seen:
                continue
            seen.add((nm, q.number.value))
            prof.equipment.append({"name": nm, "label": label, "page": pg_no,
                                   "pk_approx_m": q.pk.value, "nearest_point": q.number.value})  # fmt: skip
        out.append(prof)
    return out
