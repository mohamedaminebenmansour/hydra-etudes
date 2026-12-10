"""Criteria profiles (SONEDE, DGGREE, ONAS, company): values laid over the config files.

config/profiles/<name>.yaml: {name, status, overrides: {<config file>: {<nested keys>: value}},
sources}. An override must name a key that exists in that file (a typo is refused, never added).
`profile_config(name)` writes a copy of config/ with the overrides applied and points the loader
at it for the duration of a run, so every module (and every `!ref` to the overridden values)
sees the profile. Untouched values keep their `!ref` tags.
"""

from __future__ import annotations

import copy
import os
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml

from hydra_etudes import config as cfgmod
from hydra_etudes.config import Ref, config_dir, load_config


def folder() -> Path:
    return config_dir() / load_config("projects")["criteria_profiles"]["folder"]


def names() -> list[str]:
    return sorted(p.stem for p in folder().glob("*.yaml"))


def load(name: str) -> dict[str, Any]:
    path = folder() / f"{name}.yaml"
    if not path.is_file():
        raise KeyError(f"profil de critères {name!r} inconnu ({', '.join(names())})")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("name", "status", "overrides"):
        if key not in data:
            raise ValueError(f"profil {name!r} : clé {key!r} absente")
    errors = check(data["overrides"] or {})
    if errors:
        raise ValueError(f"profil {name!r} : " + "; ".join(errors))
    return data


def _flat(node: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, Any]]:
    for k, v in node.items():
        key = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, Mapping):
            yield from _flat(v, key)
        else:
            yield key, v


def overrides(name: str) -> list[tuple[str, str, Any]]:
    """(file, dotted key, value) of every override of the profile."""
    data = load(name)
    return [(f, k, v) for f, tree in (data["overrides"] or {}).items() for k, v in _flat(tree)]


def check(over: Mapping[str, Any]) -> list[str]:
    errors = []
    for fname, tree in over.items():
        try:
            base = load_config(fname)
        except FileNotFoundError:
            errors.append(f"fichier de configuration {fname!r} inconnu")
            continue
        for key, value in _flat(tree or {}):
            node: Any = base
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    errors.append(f"{fname}.{key} : clé absente de {fname}.yaml")
                    break
                node = node[part]
            else:
                if isinstance(node, (dict, list)):
                    errors.append(f"{fname}.{key} : remplace un bloc, pas une valeur")
                elif isinstance(node, (int, float)) and not isinstance(value, (int, float)):
                    errors.append(f"{fname}.{key} : nombre attendu, reçu {value!r}")
    return errors


def effective(name: str, fname: str) -> dict[str, Any]:
    """config/<fname>.yaml with the overrides of the profile (references resolved)."""
    with profile_config(name):
        return load_config(fname)


class _Dumper(yaml.SafeDumper):
    pass


def _ref_repr(dumper: yaml.SafeDumper, ref: Ref) -> yaml.Node:
    text = f"{ref.name}:{ref.key}" + (f"|{ref.unit}" if ref.unit else "")
    return dumper.represent_scalar(cfgmod.REF_TAG, text)


_Dumper.add_representer(Ref, _ref_repr)


def write_config(name: str, dest: Path) -> Path:
    """Copy of config/ in `dest` with the overrides of profile `name` applied."""
    src = config_dir()
    shutil.copytree(src, dest, dirs_exist_ok=True)
    for fname, tree in (load(name)["overrides"] or {}).items():
        raw = copy.deepcopy(cfgmod._parse(str(src / f"{fname}.yaml")))
        for key, value in _flat(tree or {}):
            node = raw
            *parents, last = key.split(".")
            for part in parents:
                node = node[part]
            node[last] = value
        text = (
            f"# {fname}.yaml with the overrides of criteria profile {name!r} "
            f"(config/profiles/{name}.yaml). Generated, do not edit.\n"
        )
        text += yaml.dump(raw, Dumper=_Dumper, allow_unicode=True, sort_keys=False)
        (dest / f"{fname}.yaml").write_text(text, encoding="utf-8")
    return dest


@contextmanager
def profile_config(name: str) -> Iterator[Path]:
    """Run the engine with profile `name`: HYDRA_CONFIG_DIR points at a patched copy meanwhile."""
    load(name)  # refuse an unknown or wrong profile before touching anything
    if not overrides(name):
        yield config_dir()
        return
    previous = os.environ.get("HYDRA_CONFIG_DIR")
    with tempfile.TemporaryDirectory(prefix=f"hydra-profile-{name}-") as tmp:
        write_config(name, Path(tmp))
        os.environ["HYDRA_CONFIG_DIR"] = tmp
        cfgmod.clear_cache()
        try:
            yield Path(tmp)
        finally:
            if previous is None:
                os.environ.pop("HYDRA_CONFIG_DIR", None)
            else:
                os.environ["HYDRA_CONFIG_DIR"] = previous
            cfgmod.clear_cache()
