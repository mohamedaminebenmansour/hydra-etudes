"""DWG of a profile drawing (spec_M14 §1, reader 4).

HYDRA has no DWG parser. An external converter, installed by the user and named in
`config/profile_import.yaml` (`dwg:`), or found on the PATH (LibreDWG `dwg2dxf`), is run as a
separate program. Its DXF goes to `dxf_profile`. No converter: French message, nothing is guessed.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m14_profil.model import ReadProfile
from hydra_etudes.m14_profil.readers.base import ReadError
from hydra_etudes.m14_profil.readers.dxf_profile import read_dxf_profile

NO_CONVERTER = ("Exportez le DWG en DXF (AutoCAD : ENREGISTRER SOUS → DXF) ou en PDF avec PDFSHX = 1. "
                "Sans AutoCAD : installer LibreDWG (gratuit, dwg2dxf), Hydra le trouve seul.")  # fmt: skip


def _configured(cfg: dict[str, Any]) -> tuple[str, str] | None:
    """(kind, path): the first converter named in the config and present on the disk, else a
    `dwg2dxf` (LibreDWG, GPL, free for a company) found on the PATH."""
    for kind in ("dwg2dxf", "oda_file_converter"):
        exe = str(cfg.get(kind) or "").strip()
        if exe and Path(exe).is_file():
            return kind, exe
    found = shutil.which("dwg2dxf")
    return ("dwg2dxf", found) if found else None


def convert_to_dxf(path: Path, out_dir: Path, cfg: dict[str, Any]) -> Path:
    """Run the converter; returns the DXF. Raises ReadError (French) when it fails."""
    found = _configured(cfg)
    if found is None:
        raise ReadError(NO_CONVERTER)
    kind, exe = found
    out = out_dir / (path.stem + ".dxf")
    if kind == "oda_file_converter":
        src_dir = out_dir / "src"
        src_dir.mkdir()
        (src_dir / path.name).write_bytes(path.read_bytes())
        cmd = [exe, str(src_dir), str(out_dir), str(cfg["output_version"]), "DXF", "0", "1", path.name]
    else:
        cmd = [exe, "-y", "-o", str(out), str(path)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=float(cfg["timeout_s"]))  # noqa: S603
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"La conversion du DWG a échoué ({Path(exe).name} : {exc}). " + NO_CONVERTER) from exc
    if not out.is_file():
        raise ReadError("Le convertisseur n'a produit aucun DXF. " + NO_CONVERTER)
    return out


def read_dwg(path: str | Path) -> list[ReadProfile]:
    """Profiles of a DWG, through the external converter configured by the user."""
    path = Path(path)
    cfg = load_config("profile_import")["dwg"]
    if _configured(cfg) is None:
        raise ReadError(NO_CONVERTER)
    with tempfile.TemporaryDirectory(prefix="hydra_dwg_") as tmp:
        dxf = convert_to_dxf(path, Path(tmp), cfg)
        profiles = read_dxf_profile(dxf)
    for p in profiles:
        p.source = path.name
        p.reader = "dwg+dxf_profile"
    return profiles
