"""Scene builders: one per family of reservoir, chosen from the trace (Registry + Template).

A builder reads sizes from a `StepIndex` and adds parts; it never computes a size. Layout
choices that the engine does not fix (where a column stands on its circle, the length of a pipe
stub, the terrain disc) come from config/scene3d.yaml `layout` and are written in the part
note. `Builder.run()` returns the parts, dimension lines and the step ids it used.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar

from hydra_etudes.m12_reservoir.scene.model import Dim, Part, Value, Vec
from hydra_etudes.trace import fmt_value

from .index import StepIndex

BUILDERS: dict[str, type[Builder]] = {}


def register_builder(cls: type[Builder]) -> type[Builder]:
    BUILDERS[cls.key] = cls
    return cls


def polar(r: float, angle: float, z: float) -> Vec:
    return (r * math.cos(angle), r * math.sin(angle), z)


class Builder(ABC):
    key: ClassVar[str]

    def __init__(self, ix: StepIndex, cfg: Mapping[str, Any]) -> None:
        self.ix = ix
        self.c = cfg
        self.lay = cfg["layout"]
        self.parts: list[Part] = []
        self.dims: list[Dim] = []

    @abstractmethod
    def draw(self) -> None:
        """Add the parts of the scene (structure, water, rebar, ground, equipment)."""

    def run(self) -> tuple[list[Part], list[Dim]]:
        self.draw()
        return self.parts, self.dims

    # -- helpers ------------------------------------------------------------------------
    def has(self, *ids: str) -> bool:
        return all(i in self.ix for i in ids)

    def add(
        self,
        pid: str,
        kind: str,
        group: str,
        shape: str,
        sources: list[str],
        *,
        suffix: str = "",
        material: str = "concrete",
        note: str = "",
        quantities: list[Value] | None = None,
        **geo: Any,
    ) -> Part:
        label = self.c["labels"].get(kind, kind) + (f" {suffix}" if suffix else "")
        part = Part(
            id=pid,
            label=label,
            group=group,
            shape=shape,
            material=material,
            sources=list(dict.fromkeys(sources)),
            checks=list(self.c["checks"].get(kind, [])),
            note=note,
            quantities=quantities or [],
            **geo,
        )
        self.parts.append(part)
        return part

    def qty(self, label: str, step: str) -> Value:
        """A quantity read from a step (volume of concrete, mass of steel)."""
        s = self.ix.step(step)
        text = f"{fmt_value(s.value, s.unit)} {s.unit}".strip()
        return Value(label=label, text=text, step=step, value=float(s.value), unit=s.unit)

    @staticmethod
    def drawn_volume(label: str, v: float) -> Value:
        """Volume of the drawn solid (no step: the drawing measures it, the engine did not)."""
        return Value(label=label, text=f"{fmt_value(v, 'm3')} m3", value=v, unit="m3")

    def dim(self, a: Vec, b: Vec, step: str, name: str, key: str | None = None) -> None:
        s = self.ix.step(step)
        val = float(s.inputs[key]) if key else float(s.value)
        unit = "m"
        self.dims.append(
            Dim(a=a, b=b, text=f"{name} = {fmt_value(val, unit)} {unit}", sources=[step])
        )

    def bar_set(self, step: str) -> tuple[float, float] | None:
        """(spacing, diameter) of an As_prov step: n bars of phi per metre (None if absent)."""
        if step not in self.ix:
            return None
        return 1.0 / self.ix.i(step, "n"), self.ix.i(step, "phi")

    def capped(self, length: float, spacing: float) -> float:
        """Drawn spacing: the real one, or wider when more than layout.max_bars would be drawn."""
        return max(spacing, length / self.lay["max_bars"])

    def note_spacing(self, spacing: float, drawn: float) -> str:
        if drawn <= spacing + 1e-9:
            return ""
        return (
            f"dessin : 1 barre sur {math.ceil(drawn / spacing)} (espacement réel {spacing:.3f} m)"
        )
