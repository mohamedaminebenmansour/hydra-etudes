"""Files of a marché (docs/spec_paiement.md §3): one folder, plain YAML that an engineer can read.

    <folder>/marche.yaml                  identity, parameters, revision, articles
    <folder>/attachements/att-01.yaml     one file per attachement (quantities, métré, décompte data)

For a project of the Studio the folder is <project>/paiement/<marché id>/.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from hydra_etudes.paiement.model import Attachement, Marche

ATT_RE = re.compile(r"^att-(\d{2,3})\.yaml$")


class MarcheStore:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    @property
    def marche_file(self) -> Path:
        return self.folder / "marche.yaml"

    @property
    def att_folder(self) -> Path:
        return self.folder / "attachements"

    def exists(self) -> bool:
        return self.marche_file.is_file()

    # ---------------------------------------------------------------- read
    def marche(self) -> Marche:
        return Marche.model_validate(_load(self.marche_file))

    def attachements(self) -> list[Attachement]:
        if not self.att_folder.is_dir():
            return []
        files = sorted(
            (int(m[1]), f) for f in self.att_folder.iterdir() if (m := ATT_RE.match(f.name))
        )
        return [Attachement.model_validate(_load(f)) for _, f in files]

    # ---------------------------------------------------------------- write
    def save_marche(self, m: Marche) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        _dump(self.marche_file, m.model_dump(mode="json", exclude_defaults=False))
        return self.marche_file

    def save_attachement(self, a: Attachement) -> Path:
        self.att_folder.mkdir(parents=True, exist_ok=True)
        f = self.att_folder / f"att-{a.numero:02d}.yaml"
        _dump(f, a.model_dump(mode="json", exclude_defaults=True) | {"numero": a.numero})
        return f

    def delete_attachement(self, numero: int) -> None:
        last = len(self.attachements())
        if numero != last:
            raise ValueError(f"seul le dernier attachement (N°{last}) peut être supprimé")
        (self.att_folder / f"att-{numero:02d}.yaml").unlink()


def _load(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"{path.name} : YAML illisible ({exc})") from None


def _dump(path: Path, data: Any) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8"
    )
