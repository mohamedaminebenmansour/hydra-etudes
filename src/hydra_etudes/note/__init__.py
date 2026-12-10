"""One note de calcul for every ouvrage, 12 chapters (plan phase 4, docs/spec_note.md).

    src = sources.from_steps(...) | sources.from_catalogue(run)   # adapters
    files = write_note(src, folder)                               # docx + note.json (+ pdf)

The chapters, the rules sending each step to a chapter and every word: config/note_template.yaml.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

from hydra_etudes.note.model import (
    Classifier,
    DataLine,
    KeyResult,
    NoteModel,
    NoteSource,
    Table,
    build_model,
    cfg,
)

__all__ = [
    "Classifier",
    "DataLine",
    "KeyResult",
    "NoteModel",
    "NoteSource",
    "Table",
    "build_model",
    "cfg",
    "to_pdf",
    "write_note",
]


def to_pdf(docx: Path, timeout_s: float = 180) -> Path | None:
    """PDF next to the docx with LibreOffice when it is installed, else None (Word file only)."""
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if exe is None:
        return None
    try:
        subprocess.run(
            [exe, "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)],
            check=True,
            capture_output=True,
            timeout=timeout_s,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    pdf = docx.with_suffix(".pdf")
    return pdf if pdf.is_file() else None


def write_note(
    src: NoteSource,
    folder: Path,
    *,
    section_names: Mapping[str, str] | None = None,
    pdf: bool = False,
) -> dict[str, Path]:
    """Write note_de_calcul.docx and note.json (the screen copy) in `folder`."""
    from hydra_etudes.note.docx_writer import write

    c = cfg()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    model = build_model(src, section_names)
    out = {"note": write(model, folder / c["file"])}
    j = folder / c["json_file"]
    j.write_text(json.dumps(model.to_json(), ensure_ascii=False, default=str), encoding="utf-8")
    out["json"] = j
    if pdf:
        p = to_pdf(out["note"])
        if p is not None:
            out["pdf"] = p
    return out
