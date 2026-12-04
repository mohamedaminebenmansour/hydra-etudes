"""Previews of the output files for the Studio (spec_studio §5.10): DXF -> SVG, first sheet of
an Excel file -> rows, first lines of a text file. Display only, no engineering here.

openpyxl writes formulas without their result, so an unopened workbook has no values to show.
`Workbook` computes the few functions that our writers use; an unknown formula stays a text.
"""

from __future__ import annotations

import operator
import re
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import ezdxf
import openpyxl
from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg
from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
from ezdxf.colors import RGB

from hydra_etudes.config import load_config

Json = dict[str, Any]

_TOKEN = re.compile(
    r"""\s*(?:(?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
    |"(?P<str>[^"]*)"
    |(?P<ref>(?:\w+!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)(?!\w|\()
    |(?P<func>[A-Z]+)(?=\()
    |(?P<op><=|>=|<>|[-+*/&=<>(),]))""",
    re.VERBOSE,
)
_COMPARE: dict[str, Callable[[Any, Any], bool]] = {
    "=": operator.eq, "<>": operator.ne, "<": operator.lt, ">": operator.gt,
    "<=": operator.le, ">=": operator.ge,
}  # fmt: skip


class FormulaError(ValueError):
    """Formula outside the small set that the engine writes."""


def _numbers(args: list[Any]) -> list[float]:
    flat = [x for a in args for x in (a if isinstance(a, list) else [a])]
    return [x for x in flat if isinstance(x, int | float) and not isinstance(x, bool)]


def _matches(criterion: Any) -> Callable[[Any], bool]:
    """Excel criterion: "<10", ">=3", or a value to equal."""
    m = re.fullmatch(r"(<=|>=|<>|<|>|=)?(.*)", str(criterion))
    assert m is not None
    compare, text = _COMPARE[m[1] or "="], m[2]
    try:
        limit = float(text)
    except ValueError:
        return lambda x: isinstance(x, str) and compare(x, text)
    return lambda x: bool(_numbers([x])) and compare(x, limit)


def _sumif(cells: list[Any], criterion: Any, values: list[Any]) -> float:
    ok = _matches(criterion)
    return sum(_numbers([v for c, v in zip(cells, values, strict=True) if ok(c)]))


_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "SUM": lambda *a: sum(_numbers(list(a))),
    "MIN": lambda *a: min(_numbers(list(a))),
    "MAX": lambda *a: max(_numbers(list(a))),
    "ABS": abs,
    "AND": lambda *a: all(a),
    "COUNTA": lambda *a: sum(x is not None for v in a for x in v),
    "COUNTIF": lambda cells, criterion: sum(map(_matches(criterion), cells)),
    "SUMIF": _sumif,
}


class Workbook:
    """Cell values of a workbook written by openpyxl, formulas computed."""

    def __init__(self, path: Path) -> None:
        self.book = openpyxl.load_workbook(path)

    def value(self, sheet: str, cell: str) -> Any:
        raw = self.book[sheet][cell].value
        if not (isinstance(raw, str) and raw.startswith("=")):
            return raw
        return _Parser(self, sheet, raw[1:]).run()

    def range(self, sheet: str, ref: str) -> Any:
        if "!" in ref:
            sheet, ref = ref.split("!")
        ref = ref.replace("$", "")
        if ":" not in ref:
            return self.value(sheet, ref)
        return [self.value(sheet, c.coordinate) for row in self.book[sheet][ref] for c in row]


class _Parser:
    """comparison > text (&) > sum > product > sign > atom; values computed while reading."""

    def __init__(self, book: Workbook, sheet: str, text: str) -> None:
        self.book, self.sheet, self.text = book, sheet, text
        self.tokens: list[tuple[str, str]] = []
        at = 0
        while at < len(text.rstrip()):
            m = _TOKEN.match(text, at)
            if m is None or m.lastgroup is None:
                raise FormulaError(text)
            self.tokens.append((m.lastgroup, m[m.lastgroup]))
            at = m.end()

    def run(self) -> Any:
        out = self.compare()
        if self.tokens:
            raise FormulaError(self.text)
        return out

    def take(self, *ops: str) -> str | None:
        if self.tokens and self.tokens[0][0] == "op" and self.tokens[0][1] in ops:
            return self.tokens.pop(0)[1]
        return None

    def need(self, op: str) -> None:
        if not self.take(op):
            raise FormulaError(self.text)

    def compare(self) -> Any:
        out = self.join()
        while op := self.take(*_COMPARE):
            out = _COMPARE[op](out, self.join())
        return out

    def join(self) -> Any:
        out = self.add()
        while self.take("&"):
            out = f"{out}{self.add()}"
        return out

    def add(self) -> Any:
        out = self.multiply()
        while op := self.take("+", "-"):
            right = self.multiply()
            out = out + right if op == "+" else out - right
        return out

    def multiply(self) -> Any:
        out = self.atom()
        while op := self.take("*", "/"):
            right = self.atom()
            out = out * right if op == "*" else out / right
        return out

    def atom(self) -> Any:
        if self.take("-"):
            return -self.atom()
        if self.take("("):
            out = self.compare()
            self.need(")")
            return out
        if not self.tokens:
            raise FormulaError(self.text)
        kind, text = self.tokens.pop(0)
        if kind == "num":
            return float(text)
        if kind == "str":
            return text
        if kind == "ref":
            return self.book.range(self.sheet, text)
        if kind == "func":
            return self.call(text)
        raise FormulaError(self.text)

    def call(self, name: str) -> Any:
        self.need("(")
        if name == "IF":
            return self.choose()
        args = [self.compare()]
        while self.take(","):
            args.append(self.compare())
        self.need(")")
        if name not in _FUNCTIONS:
            raise FormulaError(self.text)
        return _FUNCTIONS[name](*args)

    def choose(self) -> Any:
        """IF: only the chosen branch is computed (the other one may divide by zero)."""
        condition = self.compare()
        self.need(",")
        out = None
        for wanted, end in ((True, ","), (False, ")")):
            if bool(condition) is wanted:
                out = self.compare()
            else:
                self.skip()
            self.need(end)
        return out

    def skip(self) -> None:
        depth = 0
        while self.tokens:
            kind, text = self.tokens[0]
            if depth == 0 and kind == "op" and text in ",)":
                return
            depth += (text == "(") - (text == ")") if kind == "op" else 0
            self.tokens.pop(0)


def sheet_preview(path: Path) -> Json:
    """First sheet: {sheet, sheets, rows: [[{value, formula}]]}; formula = None for a constant."""
    book = Workbook(path)
    first = book.book.worksheets[0]

    def cell(c: Any) -> Json:
        formula = c.value if isinstance(c.value, str) and c.value.startswith("=") else None
        try:
            value = book.value(first.title, c.coordinate)
        except (FormulaError, TypeError, ValueError, ZeroDivisionError, KeyError):
            value = formula  # shown as written, never replaced by a guess
        return {"value": value, "formula": formula}

    return {
        "type": "sheet",
        "sheet": first.title,
        "sheets": book.book.sheetnames,
        "rows": [[cell(c) for c in row] for row in first.iter_rows()],
    }


def drawing_preview(path: Path) -> Json:
    """Model space of the DXF file as SVG (ezdxf drawing add-on)."""
    cfg = load_config("outputs")["preview"]
    doc = ezdxf.readfile(path)
    for name, color in cfg["layer_colors"].items():
        doc.layers.get(name).rgb = RGB.from_hex(color)
    backend = svg.SVGBackend()
    config = Configuration(background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), backend, config=config).draw_layout(doc.modelspace())
    page = layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(5))
    settings = layout.Settings(fit_page=False, scale=cfg["drawing_mm_per_m"])
    return {"type": "drawing", "svg": backend.get_string(page, settings=settings)}


_DXF_LOCK = threading.Lock()  # an ezdxf document is not made for two threads


@lru_cache(maxsize=1)
def _network_doc(path: Path, _mtime: int) -> Any:
    return ezdxf.readfile(path)


@lru_cache(maxsize=40)
def _network_sheet(path: Path, mtime: int, sheet: int) -> str:
    """One A3 sheet of the longitudinal profile. The sheets are side by side in the model space:
    only the entities of this one are drawn (a viewport would draw the whole pipe each time)."""
    cfg = load_config("network_outputs")
    doc, d = _network_doc(path, mtime), cfg["drawing"]
    for name, color in cfg["studio"]["preview_layers"].items():
        doc.layers.get(name).rgb = RGB.from_hex(color)
    pitch = d["paper"][0] + d["sheet_gap"]

    def here(e: Any) -> bool:
        if e.dxftype() == "LWPOLYLINE":
            x = e[0][0]
        else:
            x = (e.dxf.start if e.dxftype() == "LINE" else e.dxf.insert).x
        return int(x // pitch) == sheet - 1

    backend = svg.SVGBackend()
    config = Configuration(background_policy=BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc), backend, config=config).draw_layout(
        doc.modelspace(), filter_func=here
    )
    page = layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(5))
    return backend.get_string(page, settings=layout.Settings(fit_page=False, scale=1))


def network_sheet_preview(path: Path, sheet: int) -> Json:
    """Sheet `sheet` (from 1) of a profil_en_long.dxf; a number out of range = the nearest sheet."""
    name = load_config("network_outputs")["drawing"]["texts"]["layout"]
    mtime = path.stat().st_mtime_ns
    with _DXF_LOCK:
        doc = _network_doc(path, mtime)
        sheets = [n for n in doc.layout_names_in_taborder() if n != "Model"]
        sheet = min(max(sheet, 1), len(sheets))
        picture = _network_sheet(path, mtime, sheet)
    return {
        "type": "drawing", "svg": picture, "sheet": sheet, "sheets": sheets,
        "title": name.format(n=sheet),
    }  # fmt: skip


def text_preview(path: Path) -> Json:
    lines = path.read_text(encoding="utf-8").splitlines()
    shown = lines[: load_config("outputs")["preview"]["max_lines"]]
    return {"type": "text", "text": "\n".join(shown), "shown": len(shown), "lines": len(lines)}


PREVIEWS: dict[str, Callable[[Path], Json]] = {
    ".xlsx": sheet_preview,
    ".dxf": drawing_preview,
    ".inp": text_preview,
    ".json": text_preview,
}
