"""ReadProfile: what a reader found in a drawing, before any calculation (spec_M14 §1).

Every value carries its `confidence`, its `status` (confirmed / repaired / review) and the
`source_box` (page + rectangle of the value on the page image, None when the source has none).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

CONFIRMED, REPAIRED, REVIEW = "confirmed", "repaired", "review"
STATUSES = (CONFIRMED, REPAIRED, REVIEW)
VALUE_FIELDS = ("number", "pk", "tn", "projet", "depth", "partial")
# fields counted in the reading report (the partial distance is a control, not a result)
REPORT_FIELDS = ("number", "pk", "tn", "projet", "depth")


@dataclass
class SourceBox:
    """Where a value was read: page (1-based) and rectangle (x0, y0, x1, y1) in page points."""

    page: int | None = None
    rect: tuple[float, float, float, float] | None = None


def parse_number(raw: Any, unreadable: str = "?_*#") -> tuple[float | None, str | None]:
    """(value, raw text). A text with unreadable characters, or empty, has no value.

    "1 302,76" -> 1302.76; "575.1?" -> (None, "575.1?"); "P45" -> 45.0 (digits of a label).
    """
    if raw is None:
        return None, None
    if isinstance(raw, bool):
        raise TypeError("un booléen n'est pas une valeur lue")
    if isinstance(raw, int | float):
        return float(raw), str(raw)
    text = str(raw).strip()
    if not text or text.lower() in ("nan", "none", "-", "—"):
        return None, text or None
    if any(c in text for c in unreadable):
        return None, text
    compact = text.replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        return float(compact), text
    except ValueError:
        m = re.fullmatch(r"[A-Za-z]{0,3}[-_]?0*(\d+)", compact)  # point label P45
        return (float(m[1]), text) if m else (None, text)


@dataclass
class ReadValue:
    """One cell of the table."""

    value: float | None = None
    raw: str | None = None
    confidence: float = 1.0
    status: str = CONFIRMED
    source_box: SourceBox | None = None
    note: str = ""

    @classmethod
    def from_raw(
        cls,
        raw: Any,
        confidence: float = 1.0,
        source_box: SourceBox | None = None,
        unreadable: str = "?_*#",
    ) -> ReadValue:
        value, text = parse_number(raw, unreadable)
        return cls(value, text, confidence, CONFIRMED, source_box)

    @property
    def readable(self) -> bool:
        return self.value is not None


@dataclass
class ReadPoint:
    """One column of the guitar table. `label` is the printed name (P45), `number` its integer."""

    number: ReadValue = field(default_factory=ReadValue)
    pk: ReadValue = field(default_factory=ReadValue)
    tn: ReadValue = field(default_factory=ReadValue)
    projet: ReadValue = field(default_factory=ReadValue)
    depth: ReadValue = field(default_factory=ReadValue)
    partial: ReadValue = field(default_factory=ReadValue)  # distance from the previous point
    label: str = ""
    notes: list[str] = field(default_factory=list)

    def cells(self) -> dict[str, ReadValue]:
        return {f: getattr(self, f) for f in VALUE_FIELDS}

    @property
    def name(self) -> str:
        if self.label:
            return self.label
        return f"P{int(self.number.value)}" if self.number.value is not None else "P?"


@dataclass
class TitleData:
    """What the title block of a sheet says (title.py)."""

    raw: str = ""
    type: str | None = None  # refoulement | gravity
    usage: str = ""  # REFOULEMENT / DISTRIBUTION / ADDUCTION as printed (lower case)
    DE_mm: float | None = None
    PN_bar: float | None = None
    pl: int | None = None
    sheet_index: int | None = None
    sheet_total: int | None = None
    from_point: str = ""
    to_point: str = ""
    plan_comparison: str = ""  # text printed after « Plan de Comparaison »
    plan_comparison_m: float | None = None  # its level when it is a number

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SheetInfo:
    """One sheet of the drawing."""

    page: int | None = None
    index: int | None = None  # « Feuille n° a/b »: a
    total: int | None = None  # b
    pl: int | None = None
    first_point: str = ""
    last_point: str = ""
    n_points: int = 0


@dataclass
class ReadSheet:
    """Points of one sheet, before the sheets of a profile are joined."""

    points: list[ReadPoint]
    title: TitleData = field(default_factory=TitleData)
    info: SheetInfo = field(default_factory=SheetInfo)

    @property
    def label(self) -> str:
        t = self.title
        if t.sheet_index and t.sheet_total:
            return f"feuille {t.sheet_index}/{t.sheet_total}"
        return f"page {self.info.page}" if self.info.page else "feuille"


@dataclass
class ReadProfile:
    """One profile en long read from a file."""

    name: str
    source: str  # file name
    reader: str  # table | pdf_text | ...
    points: list[ReadPoint] = field(default_factory=list)
    sheets: list[SheetInfo] = field(default_factory=list)
    title: TitleData = field(default_factory=TitleData)
    equipment: list[dict[str, Any]] = field(default_factory=list)  # drawn labels (ventouse...)
    flags: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)  # meta keys of the source (plan, from, to)
    status: str = ""  # reader status when it is not a profile (scanned PDF...)
    repair_steps: list[Any] = field(default_factory=list)  # CalcStep of the repair rules

    @property
    def reading_report(self) -> dict[str, Any]:
        """Counts of cells per status and the list of cells to review."""
        counts = dict.fromkeys(STATUSES, 0)
        review: list[dict[str, Any]] = []
        for p in self.points:
            for f in REPORT_FIELDS:
                c = getattr(p, f)
                counts[c.status] += 1
                if c.status == REVIEW:
                    box = c.source_box
                    review.append({
                        "point": p.name, "field": f, "value": c.value, "raw": c.raw,
                        "note": c.note,
                        "source_box": None if box is None else {"page": box.page, "rect": box.rect},
                    })  # fmt: skip
        return {"cells": sum(counts.values()), **counts, "review_cells": review}
