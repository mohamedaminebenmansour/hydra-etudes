"""Settings of one AEP study: config/etude_aep.yaml `projects.<name>`, or the study's own file.

A study listed in the config keeps its block there (Chaâmba). Any other study carries the same
block in `<data folder>/etude.yaml` (key `etude_aep`), so that M11 runs on any project without
editing the config: `register(name, data_dir)` reads it once per process (cached by file content),
`settings(cfg, name)` returns the block wherever it comes from.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

STUDY_FILE = "etude.yaml"
REQUIRED = ("title", "source", "hw_exponent", "cases", "pumping")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
_EXTRA: dict[str, dict[str, Any]] = {}


def _check(block: Any, path: Path) -> dict[str, Any]:
    if not isinstance(block, dict):
        raise ValueError(f"{path} : bloc « etude_aep » absent ou vide")
    missing = [k for k in REQUIRED if k not in block]
    if missing:
        raise ValueError(f"{path} : clé(s) manquante(s) {', '.join(missing)} (modèle : projects)")
    for case, c in (block["cases"] or {}).items():
        for k in ("title", "demand_column", "reservoir_head_m"):
            if k not in (c or {}):
                raise ValueError(f"{path} : cases.{case}.{k} manquant")
    return block


def register(name: str, data_dir: str | Path) -> bool:
    """Read `<data_dir>/etude.yaml` for a study absent from the config; False when there is none."""
    if not _NAME.match(name):
        return False
    path = Path(data_dir) / STUDY_FILE
    if not path.is_file():
        return False
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    _EXTRA[name] = _check(raw.get("etude_aep"), path)
    return True


def known(cfg: Mapping[str, Any], name: str, data_dir: str | Path | None = None) -> bool:
    if name in cfg["projects"]:
        return True
    if data_dir is not None and register(name, data_dir):
        return True
    return name in _EXTRA


def settings(
    cfg: Mapping[str, Any], name: str, data_dir: str | Path | None = None
) -> dict[str, Any]:
    if name not in cfg["projects"] and data_dir is not None:
        register(name, data_dir)
    if name in cfg["projects"]:
        return cfg["projects"][name]
    if name in _EXTRA:
        return _EXTRA[name]
    raise KeyError(name)
