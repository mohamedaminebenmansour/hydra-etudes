"""Loader for config/*.yaml (cached).

The config directory is `<repo>/config` unless the HYDRA_CONFIG_DIR
environment variable points elsewhere. Call `clear_cache()` after changing it.
"""

from __future__ import annotations

import copy
import os
from functools import cache
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAMES = (
    "materials",
    "demo_assumptions",
    "checks",
    "hydraulics",
    "epanet",
    "geometry",
    "loads",
    "wind",
    "seismic",
    "combinations",
    "structure",
    "rc_design",
    "foundation",
    "outputs",
    "costs",
    "ui_fr",
)


def config_dir() -> Path:
    env = os.environ.get("HYDRA_CONFIG_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "config"


@cache
def _load_raw(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Config {path} must contain a mapping at top level")
    return data


def load_config(name: str) -> dict[str, Any]:
    """Return a deep copy of config/<name>.yaml (parsed once, then cached)."""
    path = config_dir() / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    return copy.deepcopy(_load_raw(str(path)))


def get(name: str, key: str) -> Any:
    """Fetch a value by dotted key, e.g. get('materials', 'concrete.fck_mpa')."""
    node: Any = load_config(name)
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"Missing config key {key!r} in {name}.yaml")
        node = node[part]
    return node


def clear_cache() -> None:
    _load_raw.cache_clear()
