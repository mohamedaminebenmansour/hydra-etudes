"""CSV / XLSX reader (spec_M14 §1, reader 1): the columns of data/demo/DEMO_profil_synthetique.csv.

CSV: UTF-8 (or Windows-1252), `,` or `;`, decimal point or comma. XLSX: first sheet, header row
found among the first rows. French headers are accepted (« Altitudes TN », « Abscisses », ...).
The values are typed, not read from a picture: confidence 1. `profondeur` absent = TN - projet.
A `<name>.meta.json` next to the file gives the title, DE, PN and equipment, as for import-pl.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from hydra_etudes.m10_reseau.pdf_import import safe_name
from hydra_etudes.m14_profil.model import (
    ReadPoint,
    ReadProfile,
    ReadValue,
    TitleData,
)
from hydra_etudes.m14_profil.readers.base import ReadError, finalize
from hydra_etudes.m14_profil.title import parse_title, plain

# canonical column -> accepted headers (after `plain`: no accents, upper case)
HEADERS: dict[str, tuple[str, ...]] = {
    "number": ("POINT", "N POINT", "NUMERO", "NUMEROS DES POINTS", "NUMERO DE PROFILS",
               "NUMEROS DES POINTS TN", "N", "NO", "NUM", "N°", "Nº"),
    "pk": ("PK_M", "PK", "PK (M)", "ABSCISSE", "ABSCISSES", "ABCISSES", "DISTANCE CUMULEE",
           "DISTANCES CUMULEES", "DISTANCE CUMULES"),
    "tn": ("TN_M_NGT", "TN", "TN (M)", "ALTITUDE TN", "ALTITUDES TN", "COTE TN", "COTES TN",
           "TERRAIN NATUREL"),
    "projet": ("PROJET_M_NGT", "PROJET", "PROJET (M)", "ALTITUDE PROJET", "ALTITUDES PROJET",
               "COTE PROJET", "COTES PROJET"),
    "depth": ("PROFONDEUR_M", "PROFONDEUR", "PROFONDEUR (M)", "ECART", "ECARTS",
              "ECARTS PROJET - TN", "ECART PROJET - TN", "ECARTS PROJET-TN"),
    "partial": ("DISTANCE PARTIELLE", "DISTANCES PARTIELLES", "PARTIELLE", "DIST. PARTIELLE"),
    "note": ("SOURCE_NOTE", "NOTE", "NOTES", "REMARQUE", "REMARQUES", "OBSERVATION",
             "OBSERVATIONS"),
}
LOOKUP = {plain(h): col for col, names in HEADERS.items() for h in names}
REQUIRED = ("pk", "tn", "projet")
FRENCH = {"number": "numéro du point", "pk": "abscisse (PK)", "tn": "altitude TN",
          "projet": "altitude projet"}  # fmt: skip


def _columns(header: list[Any]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for i, h in enumerate(header):
        key = LOOKUP.get(plain(str(h))) if h is not None else None
        if key and key not in cols:
            cols[key] = i
    return cols


def _rows_csv(path: Path) -> list[list[Any]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    first = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def _rows_xlsx(path: Path) -> list[list[Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _header_row(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    for i, row in enumerate(rows[:20]):
        cols = _columns(row)
        if len(cols) >= 3 and "tn" in cols:
            return i, cols
    raise ReadError(
        "En-têtes de colonnes non reconnus : il faut au moins l'abscisse (PK), l'altitude TN et "
        "l'altitude projet (ex. pk_m, tn_m_ngt, projet_m_ngt, profondeur_m)."
    )


def _cell(row: list[Any], cols: dict[str, int], key: str) -> Any:
    i = cols.get(key)
    return row[i] if i is not None and i < len(row) else None


def read_table(path: str | Path) -> list[ReadProfile]:
    """The profile of a CSV or XLSX file (one profile per file)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".csv":
        rows = _rows_csv(path)
    elif ext in (".xlsx", ".xlsm"):
        rows = _rows_xlsx(path)
    else:
        raise ReadError(f"Format de tableau non pris en charge : {path.suffix}")
    h, cols = _header_row(rows)
    missing = [FRENCH[c] for c in REQUIRED if c not in cols]
    if missing:
        raise ReadError("Colonnes absentes : " + ", ".join(missing) + ".")
    points: list[ReadPoint] = []
    for row in rows[h + 1:]:
        if not any(str(_cell(row, cols, c) or "").strip() for c in REQUIRED):
            continue  # empty line
        p = ReadPoint()
        raw_no = _cell(row, cols, "number")
        p.number = ReadValue.from_raw(raw_no if raw_no is not None else len(points) + 1)
        if isinstance(raw_no, str) and raw_no.strip()[:1].isalpha():
            p.label = raw_no.strip()
        for f in ("pk", "tn", "projet", "partial"):
            setattr(p, f, ReadValue.from_raw(_cell(row, cols, f)))
        depth_raw = _cell(row, cols, "depth")
        p.depth = ReadValue.from_raw(depth_raw)
        if "depth" not in cols and p.tn.value is not None and p.projet.value is not None:
            p.depth = ReadValue(round(p.tn.value - p.projet.value, 2), None, 1.0,
                                note="profondeur calculée : TN - projet")  # fmt: skip
        if note := _cell(row, cols, "note"):
            p.notes.append(str(note))
        points.append(p)
    if not points:
        raise ReadError("Le tableau ne contient aucun point.")
    prof = ReadProfile(name=safe_name(path.stem), source=path.name, reader="table", points=points)
    _apply_meta(prof, path)
    return [finalize(prof)]


def _apply_meta(prof: ReadProfile, path: Path) -> None:
    """Title, DE, PN, equipment and place names of a sibling `<name>.meta.json`, when it exists."""
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.is_file():
        return
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prof.flags.append("fichier .meta.json illisible, ignoré")
        return
    title: TitleData = parse_title(str(meta.get("title") or ""))
    if title.DE_mm is None and meta.get("DE_mm"):
        title.DE_mm = float(meta["DE_mm"])
    if title.PN_bar is None and meta.get("PN_bar"):
        title.PN_bar = float(meta["PN_bar"])
    if title.type is None and meta.get("kind"):
        title.type = {"refoulement": "refoulement"}.get(str(meta["kind"]).lower(), "gravity")
    prof.title = title
    prof.equipment = list(meta.get("equipment") or [])
    prof.extra = {k: meta[k] for k in ("plan", "from", "to", "usage", "kind", "status") if k in meta}
