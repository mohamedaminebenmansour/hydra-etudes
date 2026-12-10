"""Readers of spec_M14 §1, tried by file type. Each returns a list of `ReadProfile`."""

from __future__ import annotations

from pathlib import Path

from hydra_etudes.m14_profil.model import ReadProfile
from hydra_etudes.m14_profil.readers.base import ReadError
from hydra_etudes.m14_profil.readers.pdf_text import read_pdf_text
from hydra_etudes.m14_profil.readers.table import read_table

NOT_YET = {
    ".dxf": "La lecture d'un DXF de profil en long n'est pas encore disponible dans cette version.",
    ".dwg": ("Exportez le DWG en DXF (AutoCAD : ENREGISTRER SOUS → DXF) ou en PDF avec PDFSHX = 1."),
}


def read_file(path: str | Path) -> list[ReadProfile]:
    """Read a drawing or table. Raises ReadError (French message) when it cannot be read."""
    path = Path(path)
    ext = path.suffix.lower()
    if not path.is_file():
        raise ReadError(f"Fichier introuvable : {path}")
    if ext in (".csv", ".xlsx", ".xlsm"):
        return read_table(path)
    if ext == ".pdf":
        return read_pdf_text(path)
    if ext in NOT_YET:
        raise ReadError(NOT_YET[ext])
    raise ReadError(f"Format non pris en charge : {path.suffix} (PDF, DXF, DWG, CSV, XLSX).")


__all__ = ["ReadError", "read_file", "read_pdf_text", "read_table"]
