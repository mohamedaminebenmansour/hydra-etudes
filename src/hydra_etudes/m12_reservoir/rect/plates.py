"""Plate solvers for rectangular tank panels (Strategy + registry). PROTOTYPE, not for construction.

A `PlateProblem` is one rectangular panel: width a (horizontal, local x), height b (vertical,
local y from the base), thickness, an edge condition per edge (fixed | pinned | free) and a
pressure profile p(y) given as breakpoints (linear between them, 0 outside).

Two strategies share the `PlateSolver` interface:
- `PyniteSolver`: PyNite DKMQ quads (FEM), nodal moments averaged over the quads at each node;
- `TableSolver`: coefficients M = coef * p_base * b^2 from rect_tank.yaml `plate_tables`
  (PCA / Bares tables supplied by the owner), for cross-checks.
New solvers register with `@register("name")`; callers use `get_solver(name, cfg)`.

Sign convention of the results: positive moment = tension on the face opposite the loaded face
(span), negative = tension on the loaded face (supports). Mx bends the horizontal bars, My the
vertical bars. Units: m, kPa, kNm/m, kN/m.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Edge = Literal["fixed", "pinned", "free"]
EDGE_NAMES = ("base", "right", "top", "left")


class PlateProblem(BaseModel):
    """One rectangular panel and its out-of-plane pressure."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    a_m: float = Field(gt=0, description="Width (horizontal, local x).")
    b_m: float = Field(gt=0, description="Height (vertical, local y from the base).")
    t_m: float = Field(gt=0)
    base: Edge = "fixed"
    right: Edge = "fixed"
    top: Edge = "free"
    left: Edge = "fixed"
    pressure: tuple[tuple[float, float], ...] = Field(
        description="(y, p) breakpoints, y ascending, p in kPa; p = 0 outside the first / last y."
    )
    E_kpa: float = 3.2e7
    nu: float = 0.2
    mesh_size_m: float = 0.40
    min_divisions: int = 8
    max_divisions: int = 24

    def p_at(self, y: float) -> float:
        pts = self.pressure
        if not pts or y < pts[0][0] or y > pts[-1][0]:
            return 0.0
        for (y0, p0), (y1, p1) in zip(pts, pts[1:], strict=False):
            if y0 <= y <= y1:
                return p0 if y1 == y0 else p0 + (p1 - p0) * (y - y0) / (y1 - y0)
        return pts[-1][1]

    @property
    def p_base(self) -> float:
        return self.p_at(0.0)

    @property
    def edges_label(self) -> str:
        return "/".join(f"{n}:{getattr(self, n)}" for n in EDGE_NAMES)

    def divisions(self) -> tuple[int, int]:
        def n(length: float) -> int:
            k = math.ceil(length / self.mesh_size_m)
            return max(self.min_divisions, min(self.max_divisions, k))

        return n(self.a_m), n(self.b_m)


class PlateResult(BaseModel):
    """Extreme moments and edge reactions of one panel (per metre)."""

    model_config = ConfigDict(frozen=True)

    solver: str
    Mx_span: float = Field(description="Largest positive Mx (horizontal bars, span).")
    Mx_edge: float = Field(description="Most negative Mx (horizontal bars, at the side edges).")
    My_span: float = Field(description="Largest positive My (vertical bars, span).")
    My_base: float = Field(description="Most negative My (vertical bars, at the base).")
    side_reaction_max: float = Field(
        description="Largest out-of-plane reaction per metre along a side edge (kN/m): the direct "
        "tension this panel puts into the wall beside it."
    )
    n_elements: int = 0
    field: tuple[tuple[float, float, float, float], ...] = Field(
        default=(), description="(x, y, Mx, My) at the nodes, for drawings and colour maps."
    )


class PlateSolver(Protocol):
    name: str

    def solve(self, problem: PlateProblem) -> PlateResult: ...


_REGISTRY: dict[str, Callable[[Mapping[str, Any]], PlateSolver]] = {}


def register(name: str) -> Callable[[type], type]:
    def deco(cls: type) -> type:
        _REGISTRY[name] = cls
        return cls

    return deco


def get_solver(name: str, cfg: Mapping[str, Any] | None = None) -> PlateSolver:
    if name not in _REGISTRY:
        raise ValueError(f"Unknown plate solver {name!r}; known: {sorted(_REGISTRY)}")
    return _REGISTRY[name](cfg or {})


def solver_names() -> list[str]:
    return sorted(_REGISTRY)


# --------------------------------------------------------------------------- #
# PyNite FEM
# --------------------------------------------------------------------------- #

_TOL = 1e-9


@register("pynite")
class PyniteSolver:
    """DKMQ quads (PyNite), pressure at each quad centroid, in-plane movements restrained."""

    name = "pynite"

    def __init__(self, cfg: Mapping[str, Any] | None = None) -> None:
        self._cache: dict[str, PlateResult] = {}

    def solve(self, problem: PlateProblem) -> PlateResult:
        key = problem.model_dump_json()
        if key not in self._cache:
            self._cache[key] = self._solve(problem)
        return self._cache[key]

    @staticmethod
    def _solve(pb: PlateProblem) -> PlateResult:
        from Pynite import FEModel3D

        a, b = pb.a_m, pb.b_m
        nx, ny = pb.divisions()
        m = FEModel3D()
        m.add_material("c", pb.E_kpa, pb.E_kpa / (2 * (1 + pb.nu)), pb.nu, 0.0)
        m.add_rectangle_mesh(
            "P", min(a / nx, b / ny), a, b, pb.t_m, "c", plane="XY",
            x_control=[a * i / nx for i in range(nx + 1)],
            y_control=[b * j / ny for j in range(ny + 1)],
        )  # fmt: skip
        m.meshes["P"].generate()
        on = {
            "base": lambda x, y: abs(y) < _TOL,
            "right": lambda x, y: abs(x - a) < _TOL,
            "top": lambda x, y: abs(y - b) < _TOL,
            "left": lambda x, y: abs(x) < _TOL,
        }
        for name, node in m.nodes.items():
            dz = rx = ry = False
            for edge in EDGE_NAMES:
                cond = getattr(pb, edge)
                if cond != "free" and on[edge](node.X, node.Y):
                    dz = True
                    if cond == "fixed":
                        rx = ry = True
            m.def_support(name, True, True, dz, rx, ry, True)
        for qn, q in m.quads.items():
            yc = (q.i_node.Y + q.j_node.Y + q.m_node.Y + q.n_node.Y) / 4
            p = pb.p_at(yc)
            if p:
                m.add_quad_surface_pressure(qn, p, "W")
        m.add_load_combo("Combo 1", {"W": 1.0})
        m.analyze(check_statics=False)

        acc: dict[str, list[list[float]]] = {}
        corners = (("i_node", -1, -1), ("j_node", 1, -1), ("m_node", 1, 1), ("n_node", -1, 1))
        for q in m.quads.values():
            for attr, xi, eta in corners:
                node = getattr(q, attr)
                mom = q.moment(xi, eta, True, "Combo 1")
                acc.setdefault(node.name, []).append([float(mom[0][0]), float(mom[1][0])])
        field = []
        for name, vals in acc.items():
            nd = m.nodes[name]
            mx = sum(v[0] for v in vals) / len(vals)
            my = sum(v[1] for v in vals) / len(vals)
            field.append((nd.X, nd.Y, mx, my))
        field.sort(key=lambda r: (r[1], r[0]))

        dy = b / ny
        side = 0.0
        for edge in ("left", "right"):
            if getattr(pb, edge) == "free":
                continue
            for nd in m.nodes.values():
                if on[edge](nd.X, nd.Y) and _TOL < nd.Y < b - _TOL:
                    side = max(side, abs(nd.RxnFZ["Combo 1"]) / dy)
        return PlateResult(
            solver="pynite",
            Mx_span=max(0.0, max(r[2] for r in field)),
            Mx_edge=min(0.0, min(r[2] for r in field)),
            My_span=max(0.0, max(r[3] for r in field)),
            My_base=min(0.0, min(r[3] for r in field)),
            side_reaction_max=side,
            n_elements=len(m.quads),
            field=tuple(field),
        )


# --------------------------------------------------------------------------- #
# Coefficient tables (PCA / Bares), optional
# --------------------------------------------------------------------------- #


@register("table")
class TableSolver:
    """M = coef * p_base * b^2 from rect_tank.yaml `plate_tables[<edges>]` rows
    {b_over_a, Mx_span, Mx_edge, My_span, My_base, side}; linear in b/a between rows, no
    extrapolation (refused beyond the table: no silent last value)."""

    name = "table"

    def __init__(self, cfg: Mapping[str, Any]) -> None:
        self.tables = cfg.get("plate_tables") or {}

    def solve(self, problem: PlateProblem) -> PlateResult:
        rows = self.tables.get(problem.edges_label)
        if not rows:
            raise ValueError(
                f"No plate table for edges {problem.edges_label!r} in rect_tank.yaml plate_tables"
            )
        r = problem.b_m / problem.a_m
        rows = sorted(rows, key=lambda x: x["b_over_a"])
        if not rows[0]["b_over_a"] <= r <= rows[-1]["b_over_a"]:
            raise ValueError(
                f"b/a = {r:.3f} outside the plate table "
                f"[{rows[0]['b_over_a']}, {rows[-1]['b_over_a']}]"
            )

        def coef(k: str) -> float:
            for lo, hi in zip(rows, rows[1:] or rows, strict=False):
                if lo["b_over_a"] <= r <= hi["b_over_a"]:
                    span = hi["b_over_a"] - lo["b_over_a"]
                    w = 0.0 if span == 0 else (r - lo["b_over_a"]) / span
                    return lo[k] + (hi[k] - lo[k]) * w
            return rows[-1][k]

        k = problem.p_base * problem.b_m**2
        return PlateResult(
            solver="table",
            Mx_span=coef("Mx_span") * k,
            Mx_edge=coef("Mx_edge") * k,
            My_span=coef("My_span") * k,
            My_base=coef("My_base") * k,
            side_reaction_max=coef("side") * problem.p_base * problem.b_m,
        )
