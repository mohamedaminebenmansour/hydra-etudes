"""Loader for config/*.yaml (cached).

The config directory is `<repo>/config` unless the HYDRA_CONFIG_DIR
environment variable points elsewhere. Call `clear_cache()` after changing it.

A value may point to another file instead of repeating it (one source per value):
    velocity_max_m_s: !ref project_criteria:velocity.distribution.max_m_s
    p_min_kpa: !ref project_criteria:pressure.service_min_m|kPa
`|kPa` converts a pressure head [m of water] to kPa with materials.yaml water.unit_weight_kn_m3.
References are resolved when the file is loaded; a missing target raises KeyError.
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
# Criteria shared by M1, M10, M11, M13 (review C5): referenced with `!ref`, listed with them.
CRITERIA_CONFIG_NAMES = ("project_criteria",)
# Profile import (M14, V9): apart too.
PROFILE_IMPORT_CONFIG_NAMES = ("profile_import", "profile_rules", "profile_intake")
# Reservoir catalogue (plan phase 3): types and their forms.
CATALOGUE_CONFIG_NAMES = ("catalogue",)
# One note de calcul template (plan phase 4): chapters, step -> chapter rules, words.
NOTE_CONFIG_NAMES = ("note_template",)
# Import / export of files and dossiers (plan phase 5).
EXCHANGE_CONFIG_NAMES = ("exchange",)
# 3D scene of every reservoir type (plan phase 6): layout, callouts, gauges.
SCENE_CONFIG_NAMES = ("scene3d",)
# Attachements, décomptes and payment folders of a works contract (docs/spec_paiement.md).
PAIEMENT_CONFIG_NAMES = ("paiement",)
# Equipment of the ouvrages read from the bordereau des prix (docs/spec_equipement.md).
EQUIPEMENT_CONFIG_NAMES = ("equipement", "terrain")
# Scénarios « et si… » of a project (docs/spec_simulation.md).
SIMULATION_CONFIG_NAMES = ("simulation",)


def config_dir() -> Path:
    env = os.environ.get("HYDRA_CONFIG_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "config"


REF_TAG = "!ref"
_CONVERSIONS = ("kPa",)


class Ref:
    """`!ref <file>:<dotted key>[|<unit>]` of a config file, resolved at load time."""

    def __init__(self, text: str) -> None:
        target, _, unit = text.strip().partition("|")
        name, sep, key = target.partition(":")
        if not sep or not name or not key:
            raise ValueError(f"Référence de configuration invalide : {text!r} (fichier:clé)")
        if unit and unit not in _CONVERSIONS:
            known = ", ".join(_CONVERSIONS)
            raise ValueError(f"Conversion inconnue {unit!r} dans {text!r} ({known})")
        self.name, self.key, self.unit = name, key, unit

    def __repr__(self) -> str:
        return f"Ref({self.name}:{self.key}{'|' + self.unit if self.unit else ''})"


class _Loader(yaml.SafeLoader):
    """SafeLoader + the `!ref` tag."""


_Loader.add_constructor(REF_TAG, lambda loader, node: Ref(loader.construct_scalar(node)))


def _lookup(data: Any, key: str, where: str) -> Any:
    node = data
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"Missing config key {key!r} in {where}")
        node = node[part]
    return node


def _resolve(node: Any, chain: tuple[str, ...]) -> Any:
    if isinstance(node, Ref):
        here = f"{node.name}:{node.key}"
        if here in chain:
            loop = " -> ".join((*chain, here))
            raise ValueError(f"Références de configuration circulaires : {loop}")
        target = _lookup(_load_resolved(node.name, (*chain, here)), node.key, f"{node.name}.yaml")
        if node.unit == "kPa":
            gamma = float(_lookup(_load_resolved("materials", chain), "water.unit_weight_kn_m3",
                                  "materials.yaml"))
            return float(target) * gamma
        return copy.deepcopy(target)
    if isinstance(node, dict):
        return {k: _resolve(v, chain) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(v, chain) for v in node]
    return node


def _load_resolved(name: str, chain: tuple[str, ...]) -> dict[str, Any]:
    path = config_dir() / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    return _resolve(_parse(str(path)), chain)


@cache
def _parse(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.load(f, Loader=_Loader)  # noqa: S506 - SafeLoader subclass + !ref only
    if not isinstance(data, dict):
        raise ValueError(f"Config {path} must contain a mapping at top level")
    return data


@cache
def _load_raw(path: str) -> dict[str, Any]:
    """The file with its `!ref` values resolved (cached)."""
    return _resolve(_parse(path), ())


def references(name: str) -> dict[str, str]:
    """Dotted key -> `file:key[|unit]` of every `!ref` value of config/<name>.yaml."""
    out: dict[str, str] = {}

    def walk(node: Any, path: str) -> None:
        if isinstance(node, Ref):
            out[path] = f"{node.name}:{node.key}" + (f"|{node.unit}" if node.unit else "")
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))

    walk(_parse(str(config_dir() / f"{name}.yaml")), "")
    return out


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

    root = yaml.compose(text, Loader=_Loader)
    if root is not None:
        walk(root, "")
    return out


def clear_cache() -> None:
    _parse.cache_clear()
    _load_raw.cache_clear()
