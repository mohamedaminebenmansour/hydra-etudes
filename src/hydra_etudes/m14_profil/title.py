"""Title block of a sheet: pipe type, DE, PN, PL number, sheet a/b, from / to P.K (spec_M14 §4).

« REFOULEMENT » = pumped main (`refoulement`); « DISTRIBUTION » / « ADDUCTION » = `gravity`.
Nothing is invented: a word that is not printed stays None / empty.
"""

from __future__ import annotations

import re
import unicodedata

from hydra_etudes.m14_profil.model import TitleData

TYPE_OF_USE = {"REFOULEMENT": "refoulement", "DISTRIBUTION": "gravity", "ADDUCTION": "gravity"}
USE = re.compile(r"\b(REFOULEMENT|DISTRIBUTION|ADDUCTION)\b")
DE = re.compile(r"(?:\bDE|Ø|\bPEHD\s*DE)\s*[:=]?\s*(\d{2,4})(?!\d)")
PN = re.compile(r"\bPN\s*[:=-]?\s*(\d+(?:[.,]\d+)?)")
PL = re.compile(r"\bPL\s*[-_.:]?\s*N?\W{0,2}\s*(\d+)(?!\d)")
FEUILLE = re.compile(r"\bFEUILLE\s*N\W*\s*(\d+)\s*/\s*(\d+)")
FROM_TO = re.compile(r"\bDU\s*P\s*\.?\s*K\s*[:.]?\s*(\S+?)\s+AU\s*P\s*\.?\s*K\s*[:.]?\s*(\S+)")
COMPARISON = re.compile(r"\bPLAN DE COMPARAISON\s*[:=]?\s*(.{0,40})")
LEVEL = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def plain(text: str) -> str:
    """Upper case without accents, blanks squeezed (printed titles come with any spelling)."""
    nfkd = unicodedata.normalize("NFKD", text)
    return re.sub(r"\s+", " ", "".join(c for c in nfkd if not unicodedata.combining(c))).upper()


def _num(text: str) -> float:
    v = float(text.replace(",", "."))
    return int(v) if v.is_integer() else v


def parse_title(text: str) -> TitleData:
    """Read the title block texts (one string, texts joined by blanks or line breaks)."""
    t = TitleData(raw=text)
    up = plain(text)
    use = USE.search(up)
    if use:
        t.usage = use[1].lower()
        t.type = TYPE_OF_USE[use[1]]
    if m := DE.search(up):
        t.DE_mm = _num(m[1])
    if m := PN.search(up):
        t.PN_bar = _num(m[1])
    if m := FEUILLE.search(up):
        t.sheet_index, t.sheet_total = int(m[1]), int(m[2])
    if m := PL.search(re.sub(r"FEUILLE\s*N\W*\s*\d+\s*/\s*\d+", " ", up)):
        t.pl = int(m[1])
    if m := FROM_TO.search(up):
        t.from_point, t.to_point = m[1].rstrip(".,;"), m[2].rstrip(".,;")
    if m := COMPARISON.search(up):
        t.plan_comparison = m[1].strip()
        if level := LEVEL.search(t.plan_comparison):
            t.plan_comparison_m = float(level[0].replace(",", "."))
    return t


def requires_pump_head(kind: str | None) -> bool:
    """A refoulement never takes the gravity default « H0 = TN + 30 m »: the pump head is asked,
    unknown = DEMO value flagged (spec_M14 §4). A gravity pipe is fed by its upstream level."""
    return kind == "refoulement"


def pipe_summary(text: str) -> dict[str, object]:
    """{type, DE_mm, PN_bar} of a title: the three values the pipe study needs first."""
    t = parse_title(text)
    return {"type": t.type, "DE_mm": t.DE_mm, "PN_bar": t.PN_bar}
