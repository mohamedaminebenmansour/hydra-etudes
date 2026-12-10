"""Reservoir catalogue: one plug-in per type (registry), forms from config/catalogue.yaml.

A type is a class with `key` and `run(x, rules) -> TypeResult`; it is registered with
`@register_type`. Its form (fields with unit, default, range, choices) is data in
config/catalogue.yaml `types.<key>.fields`; `resolve` turns the values of a project into the
input of `run`, fills the missing ones with the defaults and lists them (« hypothèses retenues »).
No engineering here: the plug-ins call pure functions that record CalcSteps.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep


class CatalogueError(ValueError):
    """Bad input of a type; `errors` lists every problem at once."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class FormField:
    key: str
    label: str
    unit: str = ""
    default: Any = None
    min: float | None = None
    max: float | None = None
    choices: tuple[Any, ...] | None = None
    integer: bool = False
    help: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "unit": self.unit,
            "default": self.default,
            "min": self.min,
            "max": self.max,
            "choices": self.choices,
            "integer": self.integer,
            "help": self.help,
        }


@dataclass
class Row:
    """One key result shown on the screen and at the head of the note."""

    label: str
    value: Any
    unit: str = ""
    step: str = ""  # id of the step that gives it


@dataclass
class TypeResult:
    steps: list[CalcStep]
    rows: list[Row] = field(default_factory=list)
    tables: dict[str, tuple[list[str], list[list[Any]]]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def checks(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None]

    @property
    def failed(self) -> list[str]:
        return [s.id for s in self.checks if not s.check.ok]


class ReservoirType(ABC):
    key: ClassVar[str]

    @abstractmethod
    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        """Design the structure from the resolved form values `x` and the type's config rules."""


REGISTRY: dict[str, type[ReservoirType]] = {}


def cfg() -> dict[str, Any]:
    return load_config("catalogue")


def register_type(cls: type[ReservoirType]) -> type[ReservoirType]:
    if cls.key not in cfg()["types"]:
        raise KeyError(f"type {cls.key!r} absent de config/catalogue.yaml")
    REGISTRY[cls.key] = cls
    return cls


def _load_plugins() -> None:
    from hydra_etudes.catalogue import bache_reprise, brise_charge, engine_types  # noqa: F401


def get_type(key: str) -> ReservoirType:
    _load_plugins()
    if key not in REGISTRY:
        raise CatalogueError([f"type de réservoir {key!r} inconnu ({', '.join(type_keys())})"])
    return REGISTRY[key]()


def type_keys() -> list[str]:
    _load_plugins()
    return [k for k in cfg()["types"] if k in REGISTRY]


def form(key: str) -> list[FormField]:
    t = cfg()["types"].get(key)
    if t is None:
        raise CatalogueError([f"type de réservoir {key!r} inconnu"])
    out = []
    for k, f in t["fields"].items():
        f = dict(f)
        if f.get("choices") is not None:
            f["choices"] = tuple(f["choices"])
        out.append(FormField(key=k, **f))
    return out


def catalogue_json() -> dict[str, Any]:
    """Families and types with their forms, for the Studio."""
    c = cfg()
    return {
        "families": c["families"],
        "types": {
            k: {
                "label": c["types"][k]["label"],
                "family": c["types"][k]["family"],
                "engine": c["types"][k]["engine"],
                "fields": [f.to_json() for f in form(k)],
            }
            for k in type_keys()
        },
    }


def _coerce(f: FormField, v: Any) -> tuple[Any, str | None]:
    if f.choices is not None:
        for c in f.choices:
            if v == c or str(v).strip().lower() == str(c).lower():
                return c, None
        return v, f"{f.label} : {v!r} n'est pas dans {list(f.choices)}"
    if isinstance(f.default, (int, float)) and not isinstance(f.default, bool):
        try:
            x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
        except (TypeError, ValueError):
            return v, f"{f.label} : {v!r} n'est pas un nombre"
        if not math.isfinite(x):
            return v, f"{f.label} : {v!r} n'est pas un nombre"
        if f.integer:
            if x != int(x):
                return v, f"{f.label} : {v!r} doit être un entier"
            x = int(x)
        if f.min is not None and x < f.min:
            return x, f"{f.label} : {x} < minimum {f.min} {f.unit}".rstrip()
        if f.max is not None and x > f.max:
            return x, f"{f.label} : {x} > maximum {f.max} {f.unit}".rstrip()
        return x, None
    return v, None


def resolve(key: str, values: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Form values of a project -> input of the type, and the keys filled from the defaults.

    Unknown keys are refused (a typo would else be ignored silently); every error is listed.
    """
    fields = {f.key: f for f in form(key)}
    errors = [
        f"{k} : champ inconnu pour ce type ({', '.join(fields)})" for k in values if k not in fields
    ]
    x: dict[str, Any] = {}
    defaulted: list[str] = []
    for k, f in fields.items():
        v = values.get(k)
        if v is None or v == "":
            if f.default is None:
                errors.append(f"{f.label} : valeur requise")
                continue
            v = f.default
            defaulted.append(k)
        x[k], err = _coerce(f, v)
        if err:
            errors.append(err)
    if errors:
        raise CatalogueError(errors)
    return x, defaulted
