"""Loader for config/*.yaml (cached).

The config directory is `<repo>/config` unless the HYDRA_CONFIG_DIR
environment variable points elsewhere. Call `clear_cache()` after changing it.
"""

from __future__ import annotations

import copy
import os
import re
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
    "ai",
    "ui_fr",
)
# Pipe study (M10): apart, so that its DEMO values are not listed in the tank study.
NETWORK_CONFIG_NAMES = (
    "pipes",
    "network_criteria",
    "network_scenarios",
    "network_costs",
    "network_outputs",
    "network_dxf",
)
# Drinking-water study (M11): apart too, for the same reason.
AEP_CONFIG_NAMES = ("etude_aep",)
# New reservoir (M12, V7): apart too; the columns support is not part of the demo shaft study.
RESERVOIR_CONFIG_NAMES = (
    "columns",
    "ground_tank",
    "durability",
    "intake_reservoir",
    "reservoir_selection",
    "optimiser",
    "reservoir_outputs",
    "rect_tank",
    "valve_chamber",
    "access_safety",
    "ifc_export",
)
# Network drawn on the map (M13, V8): apart too.
MAP_NETWORK_CONFIG_NAMES = ("network_design", "reseau_carte_outputs")
# Profile import (M14, V9): apart too.
PROFILE_IMPORT_CONFIG_NAMES = ("profile_import", "profile_rules", "profile_intake")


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


def demo_values(name: str) -> list[dict[str, Any]]:
    """Values of config/<name>.yaml whose comment (same line, or just above) says DEMO.

    Returns [{key, value, note}]; value is None for a table or a list.
    """
    text = (config_dir() / f"{name}.yaml").read_text(encoding="utf-8")
    lines = text.splitlines()
    out: list[dict[str, Any]] = []

    def note_of(line: int) -> str:
        same = re.search(r"\s#\s*(.*)$", lines[line])
        if same:
            return same[1]
        above: list[str] = []
        while line > 0 and lines[line - 1].lstrip().startswith("#"):
            line -= 1
            above.insert(0, lines[line].strip("# "))
        return " ".join(above)

    def walk(node: yaml.Node, path: str) -> None:
        if not isinstance(node, yaml.MappingNode):
            return
        for k, v in node.value:
            key = f"{path}{k.value}"
            if key == "meta":
                continue
            note = note_of(k.start_mark.line)
            if "DEMO" in note:
                value = get(name, key) if isinstance(v, yaml.ScalarNode) else None
                out.append({"key": f"{name}.{key}", "value": value, "note": note})
            walk(v, f"{key}.")

    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is not None:
        walk(root, "")
    return out


def clear_cache() -> None:
    _load_raw.cache_clear()
