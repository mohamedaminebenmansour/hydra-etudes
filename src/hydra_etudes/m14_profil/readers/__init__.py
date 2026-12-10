"""Readers of spec_M14 §1, tried by file type. Each returns a list of `ReadProfile`."""

from __future__ import annotations

from pathlib import Path

from hydra_etudes.m10_reseau import pdf_import as pi
from hydra_etudes.m14_profil.model import ReadProfile
from hydra_etudes.m14_profil.readers.base import ReadError
from hydra_etudes.m14_profil.readers.dwg import read_dwg
from hydra_etudes.m14_profil.readers.dxf_profile import read_dxf_profile
from hydra_etudes.m14_profil.readers.ocr import read_pdf_ocr
from hydra_etudes.m14_profil.readers.pdf_text import read_pdf_text
from hydra_etudes.m14_profil.readers.table import read_table


def read_file(path: str | Path) -> list[ReadProfile]:
    """Read a drawing or table. Raises ReadError (French message) when it cannot be read."""
    path = Path(path)
    ext = path.suffix.lower()
    if not path.is_file():
        raise ReadError(f"Fichier introuvable : {path}")
    if ext in (".csv", ".xlsx", ".xlsm"):
        return read_table(path)
    if ext == ".pdf":
        found = read_pdf_text(path)
        if found and all(p.status == pi.SCANNED for p in found):
            return read_pdf_ocr(path)  # no text layer (strokes or scan): OCR, spec_M14 §2
        return found
    if ext == ".dxf":
        return read_dxf_profile(path)  # a plan DXF is refused with a French message (import-dxf)
    if ext == ".dwg":
        return read_dwg(path)
    raise ReadError(f"Format non pris en charge : {path.suffix} (PDF, DXF, DWG, CSV, XLSX).")


__all__ = ["ReadError", "read_dwg", "read_dxf_profile", "read_file", "read_pdf_ocr", "read_pdf_text", "read_table"]
