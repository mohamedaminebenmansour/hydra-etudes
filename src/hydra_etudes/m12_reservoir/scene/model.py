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
Phase 6 (every reservoir type, src/hydra_etudes/scene3d/):
- tube: `start`, `end`, outer `radius` and `inner_radius` (walls, ring beams, shaft);
- beam: `start`, `end` (axis), `width` (horizontal) and `height` (vertical) of its section;
- dome: spherical cap of radius `radius` and rise `height` standing on `start`, thickness `width`;
- hoops: circles of `radius` around the `start` -> `end` axis every `spacing` (hoop bars);
- verticals: lines parallel to the axis on the circle of `radius`, every `spacing` along it;
- mesh: two orthogonal sets of bars every `spacing` inside the disc of `radius` centred on
  `start` (slab and raft mats).
`values` are the key calculated values of a part (callout and click panel), `quantities` its
bill of quantities. A Scene may carry the steps it names (`steps`, for the click panel), the
ouvrage inputs with their origin, the cartouche, numbered callouts, dimension lines and gauges.
Tracks (R5): a value over time for an animation, with its `source` label and steps.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Vec = tuple[float, float, float]
Group = Literal[
    "structure", "water", "rebar", "equipment", "access", "chamber", "ground", "site",
    # equipment lines (scene3d/equipement.py): one layer per line role
    "arrivee", "depart", "trop_plein", "vidange", "by_pass", "refoulement", "divers",
]
Shape = Literal[
    "box", "cylinder", "bars", "polyline", "tube", "beam", "dome", "hoops", "verticals", "mesh"
]


class Value(BaseModel):
    """A calculated value shown with a part (callout, click panel, gauge)."""

    label: str
    text: str = Field(
        description="Formatted value with its unit, e.g. « 0.25 m » or « HA12 e = 15 cm »."
    )
    step: str = ""
    value: float | None = None
    unit: str = ""


class Part(BaseModel):
    id: str
    label: str
    group: Group
    shape: Shape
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
    inner_radius: float | None = None
    width: float | None = None
    height: float | None = None
    material: str = Field(default="concrete", description="Colour key of the viewer.")
    sources: list[str] = Field(default_factory=list, description="Step ids of its sizes.")
    checks: list[str] = Field(default_factory=list, description="Step id prefixes of its checks.")
    note: str = ""
    values: list[Value] = Field(default_factory=list)
    quantities: list[Value] = Field(default_factory=list)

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


class Callout(BaseModel):
    """Numbered label pinned at `at`, pointing at a part (TestIt3D style)."""

    n: int
    part: str
    at: Vec
    title: str
    lines: list[str]


class Dim(BaseModel):
    """Dimension line (layer « cotes ») between two points, with its text and step."""

    a: Vec
    b: Vec
    text: str
    sources: list[str] = Field(default_factory=list)


class Scene(BaseModel):
    title: str
    kind: str
    bounds: tuple[Vec, Vec]
    parts: list[Part]
    tracks: list[Track] = Field(default_factory=list)
    prototype: str = "PROTOTYPE – NOT FOR CONSTRUCTION"
    callouts: list[Callout] = Field(default_factory=list)
    dims: list[Dim] = Field(default_factory=list)
    gauges: list[Value] = Field(default_factory=list)
    cartouche: list[tuple[str, str]] = Field(default_factory=list)
    inputs: list[dict] = Field(default_factory=list, description="Ouvrage values and origin.")
    steps: dict[str, dict] = Field(default_factory=dict, description="Steps named by parts.")

    def missing_sources(self, step_ids: set[str]) -> list[str]:
        """Source step ids of parts / tracks that are not in the trace (must be empty)."""
        miss = [s for p in self.parts for s in p.sources if s not in step_ids]
        miss += [s for t in self.tracks for s in t.sources if s not in step_ids]
        miss += [s for d in self.dims for s in d.sources if s not in step_ids]
        miss += [v.step for p in self.parts for v in p.values + p.quantities if v.step]
        miss += [g.step for g in self.gauges if g.step]
        return [s for s in miss if s not in step_ids]

    def part(self, part_id: str) -> Part:
        return next(p for p in self.parts if p.id == part_id)
