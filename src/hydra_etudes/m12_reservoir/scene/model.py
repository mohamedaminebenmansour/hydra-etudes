"""3D scene of a tank, built from the engine results only (reservoir plan R4). PROTOTYPE.

The scene is plain data (JSON) drawn by the Studio (studio/js/viz/tank3d.js) and later written to
IFC: the drawing never computes. Every part names the calculation steps its sizes come from
(`sources`) and the step prefixes whose checks it shows (`checks`), so a picture that disagrees
with the numbers is caught by `Scene.missing_sources(trace ids)`.

Axes: x along the tank length, y across, z up; origin at the inner corner of the raft top; m.
Shapes:
- box: `min` (x, y, z) and `size` (dx, dy, dz);
- cylinder: `start`, `end` (axis points) and `radius`;
- bars: a set of parallel bars in a rectangle: `origin`, `along` (bar direction and length,
  vector), `across` (spacing direction and width, vector), `spacing`, `diameter`;
- polyline: `points` (guard rails), `radius`.
Tracks (R5): a value over time for an animation, with its `source` label and steps.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Vec = tuple[float, float, float]
Group = Literal["structure", "water", "rebar", "equipment", "access", "chamber", "ground", "site"]


class Part(BaseModel):
    id: str
    label: str
    group: Group
    shape: Literal["box", "cylinder", "bars", "polyline"]
    min: Vec | None = None
    size: Vec | None = None
    start: Vec | None = None
    end: Vec | None = None
    radius: float | None = None
    origin: Vec | None = None
    along: Vec | None = None
    across: Vec | None = None
    spacing: float | None = None
    diameter: float | None = None
    points: list[Vec] | None = None
    material: str = Field(default="concrete", description="Colour key of the viewer.")
    sources: list[str] = Field(default_factory=list, description="Step ids of its sizes.")
    checks: list[str] = Field(default_factory=list, description="Step id prefixes of its checks.")
    note: str = ""

    def bar_starts(self) -> list[Vec]:
        """Start points of the bars of a `bars` part: n = floor(width / spacing) + 1 bars from
        `origin` across `across`, the last one capped at the width (same rule as tank3d.js)."""
        assert self.origin and self.across and self.spacing
        ox, oy, oz = self.origin
        ax, ay, az = self.across
        width = (ax * ax + ay * ay + az * az) ** 0.5
        n = int(width / self.spacing + 1e-9) + 1
        out: list[Vec] = []
        for i in range(n):
            k = min(i * self.spacing, width) / width
            out.append((ox + k * ax, oy + k * ay, oz + k * az))
        return out


class Track(BaseModel):
    """A calculated value over time, played by the viewer (R5)."""

    id: str
    label: str
    source: str = Field(description="Shown on screen, e.g. « bilan horaire M11 ».")
    sources: list[str] = Field(default_factory=list)
    target: str = Field(description="Part id it moves (e.g. the water of a cell).")
    prop: Literal["level"] = "level"
    t_h: list[float]
    values: list[float]
    unit: str


class Scene(BaseModel):
    title: str
    kind: str
    bounds: tuple[Vec, Vec]
    parts: list[Part]
    tracks: list[Track] = Field(default_factory=list)
    prototype: str = "PROTOTYPE – NOT FOR CONSTRUCTION"

    def missing_sources(self, step_ids: set[str]) -> list[str]:
        """Source step ids of parts / tracks that are not in the trace (must be empty)."""
        miss = [s for p in self.parts for s in p.sources if s not in step_ids]
        miss += [s for t in self.tracks for s in t.sources if s not in step_ids]
        return miss

    def part(self, part_id: str) -> Part:
        return next(p for p in self.parts if p.id == part_id)
