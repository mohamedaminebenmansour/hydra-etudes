"""PDF with a text layer (spec_M14 §1, reader 2): wraps `m10_reseau.pdf_import`, does not rewrite it.

M10 already finds the bands from the text positions, joins the sheets and checks PK / depth /
joint; this reader only turns its result into `ReadProfile` (and runs the same repair rules).
A PDF without text (strokes, scan) gives a profile without points and a French status.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m14_profil.model import ReadPoint, ReadProfile, ReadValue, SheetInfo, SourceBox
from hydra_etudes.m14_profil.readers.base import finalize
from hydra_etudes.m14_profil.title import parse_title


def from_import_result(r: pi.ImportResult) -> ReadProfile:
    """ReadProfile of one result of `pdf_import` (csv text + meta data)."""
    meta = dict(r.meta)
    title = parse_title(" ".join(str(meta.get(k) or "") for k in ("title", "usage")))
    if title.DE_mm is None and meta.get("DE_mm"):
        title.DE_mm = float(meta["DE_mm"])
    if title.PN_bar is None and meta.get("PN_bar"):
        title.PN_bar = float(meta["PN_bar"])
    pages = list(meta.get("pages") or [])
    box = SourceBox(page=pages[0] if len(pages) == 1 else None)
    prof = ReadProfile(
        name=r.name, source=str(meta.get("source_pdf", r.source_pdf)), reader="pdf_text",
        title=title, equipment=list(meta.get("equipment") or []), flags=list(meta.get("flags") or []),
        status="" if r.csv_text else r.status,
        extra={k: meta[k] for k in ("plan", "from", "to", "usage", "kind", "layout", "structures",
                                    "slope_rule_pct", "pdf_pages", "profile_in_pdf")
               if k in meta},
    )  # fmt: skip
    prof.sheets = [SheetInfo(page=p, total=meta.get("sheets_announced")) for p in pages]
    if r.csv_text:
        for row in csv.DictReader(io.StringIO(r.csv_text)):
            p = ReadPoint()
            for f, col in (("number", "point"), ("pk", "pk_m"), ("tn", "tn_m_ngt"),
                           ("projet", "projet_m_ngt"), ("depth", "profondeur_m")):  # fmt: skip
                setattr(p, f, ReadValue.from_raw(row[col], 1.0, box))
            if row.get("source_note"):
                p.notes.append(row["source_note"])
            prof.points.append(p)
    return finalize(prof)


def read_pdf_text(path: str | Path) -> list[ReadProfile]:
    """Profiles of a PDF with a text layer (one per pipe found)."""
    return [from_import_result(r) for r in pi.import_pdf(path)]
