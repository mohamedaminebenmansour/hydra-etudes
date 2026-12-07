"""M2 — Geometry and pre-sizing (spec_M2), v1 shape.

Cylindrical tank with flat bottom slab, flat or dome roof, on a cylindrical
shaft and a circular raft. `run(GeometryInput) -> (Geometry, list[CalcStep])`,
note chapter 5 (5.1 main dimensions, 5.2 elements).

Vertical axis: z = 0 at ground level. The tank floor (top of the bottom slab,
"radier") is at z = H_tower. Stacking, bottom to top:
  raft [-d, -d + t_r] -> shaft [-d + t_r, H - t_b] -> bottom slab [H - t_b, H]
  (bottom ring beam around it, [H - h_rb, H]) -> wall [H, H + Hp]
  -> top ring beam [H + Hp, H + Hp + h_rt] -> roof (flat slab or dome).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import CalcStep, Recorder

RoofType = Literal["flat", "dome"]
Group = Literal["container", "shaft", "foundation"]


class GeometryInput(BaseModel):
    """Either V (D and Hw are then sized) or D and Hw (V is then computed)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    V_m3: float | None = Field(default=None, gt=0, description="Required useful volume.")
    D_m: float | None = Field(default=None, gt=0, description="Imposed internal diameter.")
    Hw_m: float | None = Field(default=None, gt=0, description="Imposed water depth.")
    tower_height_m: float | None = Field(
        default=None, gt=0, description="Ground -> tank floor (None = geometry.yaml default)."
    )
    roof_type: RoofType | None = None
    support_type: Literal["shaft", "columns", "ground", "semi_buried"] = "shaft"
    # dimension overrides (set by the design loop when a check fails; None = config)
    e_wall_m: float | None = Field(default=None, gt=0)
    bottom_slab_thickness_m: float | None = Field(default=None, gt=0)
    shaft_thickness_m: float | None = Field(default=None, gt=0)
    raft_d_m: float | None = Field(default=None, gt=0)
    raft_thickness_m: float | None = Field(default=None, gt=0)
    freeboard_m: float | None = Field(default=None, gt=0)
    # columns support (spec_M12 §1.1); None = config/columns.yaml. raft_d_m / raft_thickness_m are
    # then the side of the footings (or the width of the ring raft) and their thickness.
    n_columns: int | None = None
    columns_batter: float | None = Field(default=None, ge=0)
    bracing_levels: int | None = Field(default=None, ge=0)
    column_foundation: Literal["footings", "ring_raft"] | None = None
    column_d_m: float | None = Field(default=None, gt=0)
    beam_h_m: float | None = Field(default=None, gt=0)
    # ground / semi-buried tank (spec_M12 §1.2); None = config/ground_tank.yaml. tower_height_m is
    # then not used (the raft top is buried_depth_m below the ground); raft_d_m / raft_thickness_m
    # are those of the raft under the wall (start: D_ext + 2 overhang).
    buried_depth_m: float | None = Field(default=None, ge=0)
    groundwater_depth_m: float | None = Field(default=None, ge=0)
    base_fixity: Literal["fixed", "pinned", "sliding"] | None = None
    n_cells: Literal[1, 2] | None = None
    partition_e_m: float | None = Field(default=None, gt=0)  # None = wall thickness

    @model_validator(mode="after")
    def _enough_data(self) -> GeometryInput:
        if self.V_m3 is None and (self.D_m is None or self.Hw_m is None):
            raise ValueError("give V_m3, or both D_m and Hw_m")
        return self

    @classmethod
    def from_project(cls, p: ProjectInput, **overrides: Any) -> GeometryInput:
        data: dict[str, Any] = {
            "V_m3": p.tank_volume_m3,
            "tower_height_m": p.tower_height_m,
            "support_type": p.support_type,
        }
        if p.support_type == "columns":
            data.update({k: getattr(p, k) for k in
                         ("n_columns", "columns_batter", "bracing_levels", "column_foundation")})  # fmt: skip
        data.update(overrides)
        return cls(**data)


class Element(BaseModel):
    name: str
    group: Group
    dims: dict[str, float]
    volume_m3: float
    z_bottom_m: float
    z_top_m: float
    z_centroid_m: float
    area_m2: float  # section (prismatic) or middle surface (dome) area; V = A * thickness
    wind_width_m: float  # width exposed to wind (0 = not exposed)


class Geometry(BaseModel):
    D_ratio_m: float | None
    D_fonlladosa_m: float | None
    diameter_method: str
    D_m: float  # internal diameter
    R_int_m: float
    Hw_m: float
    V_useful_m3: float
    freeboard_m: float
    Hp_m: float  # wall height
    e_wall_m: float
    D_ext_m: float
    tower_height_m: float  # ground -> tank floor
    roof_type: RoofType
    shaft_d_ext_m: float
    shaft_d_int_m: float
    shaft_thickness_m: float
    L_shaft_m: float  # raft top -> underside of bottom slab
    raft_d_m: float
    raft_thickness_m: float
    raft_depth_m: float  # raft underside below ground
    z_floor_m: float
    z_top_m: float
    elements: list[Element]

    def element(self, name: str) -> Element:
        return next(e for e in self.elements if e.name == name)

    def characteristics_table(self) -> list[dict[str, Any]]:
        """Note table "Caractéristiques géométriques": one row per element."""
        return [
            {
                "element": e.name,
                "group": e.group,
                **{f"dim_{k}": v for k, v in e.dims.items()},
                "A_m2": e.area_m2,
                "V_m3": e.volume_m3,
                "z_bottom_m": e.z_bottom_m,
                "z_top_m": e.z_top_m,
                "z_centroid_m": e.z_centroid_m,
            }
            for e in self.elements
        ]

    @property
    def support_type(self) -> str:
        return "shaft"

    def width_at(self, z: float) -> float:
        """Largest wind width of the elements covering level z."""
        return max(
            (e.wind_width_m for e in self.elements if e.z_bottom_m <= z <= e.z_top_m),
            default=0.0,
        )


class GroundGeometry(Geometry):
    """Ground / semi-buried circular tank (spec_M12 §1.2): wall on a raft, no shaft. The shaft
    fields of Geometry describe the wall as the support of the tank on the raft: shaft_d_ext_m =
    D_ext, shaft_d_int_m = D, shaft_thickness_m = e, L_shaft_m = 0; tower_height_m = z_floor_m =
    -buried depth (raft top); raft_depth_m = buried depth + raft thickness."""

    tank_type: Literal["ground", "semi_buried"]
    buried_depth_m: float  # raft top below the ground
    groundwater_depth_m: float  # groundwater level below the ground
    base_fixity: Literal["fixed", "pinned", "sliding"]
    n_cells: int
    raft_overhang_m: float  # start value of the raft beyond the wall (the raft may grow in M6)

    @property
    def support_type(self) -> str:
        return self.tank_type


class ColumnsGeometry(Geometry):
    """Geometry of a tank on columns + bracing rings (spec_M12 §1.1). The shaft fields of
    Geometry describe the staging envelope: shaft_d_ext_m = 2 r_base + D_col, shaft_thickness_m
    = D_col, L_shaft_m = foundation top -> underside of the bottom slab; raft_d_m = side of the
    footings (or width of the ring raft), raft_thickness_m = their thickness."""

    n_columns: int
    columns_batter: float  # horizontal / vertical
    column_d_m: float  # circular columns
    r_top_m: float  # column axis radius at the frame top (bottom ring beam axis)
    r_base_m: float  # at the foundation top
    z_base_m: float  # foundation top (column base nodes)
    z_frame_top_m: float  # frame top level = bottom ring beam axis
    bracing_z_m: list[float]
    brace_b_m: float
    brace_h_m: float
    radial_enabled: bool
    radial_b_m: float
    radial_h_m: float
    ring_b_m: float  # bottom ring beam of the tank = ring beam under the tank
    ring_h_m: float
    column_foundation: Literal["footings", "ring_raft"]
    tie_b_m: float
    tie_h_m: float

    @property
    def support_type(self) -> str:
        return "columns"

    def radius_at(self, z: float) -> float:
        """Column axis radius at level z (batter: wider at the base)."""
        return self.r_base_m - self.columns_batter * (z - self.z_base_m)

    def panel_bounds(self) -> list[tuple[float, float]]:
        """(z_bottom, z_top) of each panel between rings, from the base."""
        zs = [self.z_base_m, *self.bracing_z_m, self.z_frame_top_m]
        return list(zip(zs[:-1], zs[1:], strict=True))


def _round_up(x: float, step: float) -> float:
    return round(math.ceil(x / step - 1e-9) * step, 10)


def run(
    inp: GeometryInput,
    *,
    cfg: Mapping[str, Any] | None = None,
    ccfg: Mapping[str, Any] | None = None,
) -> tuple[Geometry, list[CalcStep]]:
    if inp.support_type not in ("shaft", "columns", "ground", "semi_buried"):
        raise ValueError(f"Unknown support type {inp.support_type!r}")
    c = load_config("geometry") if cfg is None else cfg
    columns = inp.support_type == "columns"
    ground = inp.support_type in ("ground", "semi_buried")
    gcfg: Mapping[str, Any] = load_config("ground_tank") if ground else {}
    rec = Recorder("M2", "spec_M2")
    pi = math.pi

    # 5.1 Main dimensions ------------------------------------------------------
    d_ratio = d_fonl = None
    method = "imposed"
    if inp.D_m is not None:
        d = rec(
            "GEO.D",
            "5.1",
            "Internal diameter (imposed)",
            "D = D_given",
            {"D_given": inp.D_m},
            lambda D_given: D_given,
            "m",
            "project input",
        )
    else:
        v = inp.V_m3
        step_d = c["round_up_d_m"]
        d_ratio = rec(
            "GEO.D_ratio",
            "5.1",
            "Diameter from the Hw/D ratio",
            "D = ceil((4 * V / (pi * ratio))^(1/3), step)",
            {"V": v, "ratio": c["hw_over_d"], "step": step_d},
            lambda V, ratio, step: _round_up((4 * V / (pi * ratio)) ** (1 / 3), step),
            "m",
        )
        d_fonl = rec(
            "GEO.D_fonlladosa",
            "5.1",
            "Diameter by the Fonlladosa rule",
            "D = ceil(k * V^(1/3), step)",
            {"k": c["fonlladosa_k"], "V": v, "step": step_d},
            lambda k, V, step: _round_up(k * V ** (1 / 3), step),
            "m",
            "Fonlladosa rule",
        )
        method = c["diameter_method"]
        if method not in ("ratio", "fonlladosa"):
            raise ValueError(f"Unknown diameter_method {method!r}")
        d = rec(
            "GEO.D",
            "5.1",
            f"Internal diameter adopted ({method})",
            "D = D_method",
            {"D_method": d_ratio if method == "ratio" else d_fonl},
            lambda D_method: D_method,
            "m",
        )
    if inp.Hw_m is not None:
        hw = rec(
            "GEO.Hw",
            "5.1",
            "Water depth (imposed)",
            "Hw = Hw_given",
            {"Hw_given": inp.Hw_m},
            lambda Hw_given: Hw_given,
            "m",
            "project input",
        )
    else:
        hw_exact = rec(
            "GEO.Hw_exact",
            "5.1",
            "Water depth (spec formula)",
            "Hw0 = 4 * V / (pi * D^2)",
            {"V": inp.V_m3, "D": d},
            lambda V, D: 4 * V / (pi * D**2),
            "m",
        )
        step_hw = c["round_up_hw_m"]
        if step_hw:
            hw = rec(
                "GEO.Hw",
                "5.1",
                "Water depth adopted (rounded up)",
                "Hw = ceil(Hw0, step)",
                {"Hw0": hw_exact, "step": step_hw},
                lambda Hw0, step: _round_up(Hw0, step),
                "m",
                "geometry.yaml round_up_hw_m",
            )
        else:
            hw = rec("GEO.Hw", "5.1", "Water depth adopted", "Hw = Hw0", {"Hw0": hw_exact},
                     lambda Hw0: Hw0, "m")  # fmt: skip
    v_useful = rec(
        "GEO.V",
        "5.1",
        "Useful volume",
        "V = pi * D^2 / 4 * Hw",
        {"D": d, "Hw": hw},
        lambda D, Hw: pi * D**2 / 4 * Hw,
        "m3",
    )
    if inp.V_m3 is not None:
        rec.check(
            "GEO.check_V",
            "5.1",
            "Useful volume covers the required volume",
            "V >= V_req",
            v_useful,
            inp.V_m3,
            "m3",
            "V",
            "V_req",
            sense=">=",
        )
    f = c["freeboard_m"] if inp.freeboard_m is None else inp.freeboard_m
    hp = rec(
        "GEO.Hp", "5.1", "Wall height", "Hp = Hw + f", {"Hw": hw, "f": f}, lambda Hw, f: Hw + f, "m"
    )
    e_row = next(
        r
        for r in c["wall_thickness"]
        if r["max_volume_m3"] is None or v_useful <= r["max_volume_m3"]
    )
    if inp.e_wall_m is None:
        e = rec(
            "GEO.e_wall",
            "5.1",
            "Wall thickness (minimum, checked in M5)",
            "e = e_min(V)",
            {"V": v_useful},
            lambda V: float(e_row["e_m"]),
            "m",
            "geometry.yaml wall_thickness",
        )
    else:
        e = rec("GEO.e_wall", "5.1", "Wall thickness (increased by the design loop)",
                "e = e_design", {"e_design": inp.e_wall_m}, lambda e_design: e_design, "m",
                "design loop")  # fmt: skip
    r_int = d / 2
    d_ext = rec(
        "GEO.D_ext",
        "5.1",
        "External diameter of the wall",
        "D_ext = D + 2 * e",
        {"D": d, "e": e},
        lambda D, e: D + 2 * e,
        "m",
    )

    if ground:
        h = rec("GEO.H", "5.1", "Niveau du dessus du radier (sous le terrain naturel)",
                "H = -d_b", {"d_b": _buried_depth(inp, gcfg)}, lambda d_b: -d_b, "m",
                "ground_tank.yaml buried_depth_m" if inp.buried_depth_m is None else "input",
                note="réservoir posé au sol ou semi-enterré: z = 0 au terrain naturel")  # fmt: skip
    elif inp.tower_height_m is None:
        h = rec("GEO.H", "5.1", "Tower height (ground -> tank floor, default)", "H = H_default",
                {"H_default": c["default_tower_height_m"]}, lambda H_default: H_default, "m",
                "geometry.yaml default_tower_height_m")  # fmt: skip
    else:
        h = rec("GEO.H", "5.1", "Tower height (ground -> tank floor)", "H = H_given",
                {"H_given": inp.tower_height_m}, lambda H_given: H_given, "m",
                "project input")  # fmt: skip
    t_b = c["bottom_slab_thickness_m"]
    if inp.bottom_slab_thickness_m is not None:
        t_b = inp.bottom_slab_thickness_m
    rb_b, rb_h = c["bottom_ring_beam"]["b_m"], c["bottom_ring_beam"]["h_m"]
    rt_b, rt_h = c["top_ring_beam"]["b_m"], c["top_ring_beam"]["h_m"]
    sh = c["shaft"]
    ra = c["raft"]
    if ground:
        grd = _ground_main(rec, inp, gcfg, v_useful, hp, h, d_ext, e)
        depth, t_r, l_s, d_r, d_s, t_s = (grd[k] for k in ("depth", "t_r", "L", "Dr", "d_s", "t_s"))
    elif not columns:
        d_s = rec(
            "GEO.shaft_D_ext",
            "5.1",
            "Shaft external diameter",
            "Ds = ratio * D",
            {"ratio": sh["d_ext_ratio"], "D": d},
            lambda ratio, D: round(ratio * D, 6),
            "m",
        )
        t_s = sh["thickness_m"] if inp.shaft_thickness_m is None else inp.shaft_thickness_m
        depth = ra["depth_m"]
        t_r = ra["thickness_m"] if inp.raft_thickness_m is None else inp.raft_thickness_m
        l_s = rec(
            "GEO.L_shaft",
            "5.1",
            "Shaft height (raft top to underside of bottom slab)",
            "L = H - t_b + d_f - t_r",
            {"H": h, "t_b": t_b, "d_f": depth, "t_r": t_r},
            lambda H, t_b, d_f, t_r: H - t_b + d_f - t_r,
            "m",
            note="spec 'tower height - raft depth': clear height between the raft top "
            "(-d_f + t_r) and the underside of the bottom slab (H - t_b)",
        )
        if inp.raft_d_m is None:
            d_r = rec(
                "GEO.raft_D",
                "5.1",
                "Raft diameter (start value, resized in M6)",
                "Dr = ratio * Ds",
                {"ratio": ra["d_ratio"], "Ds": d_s},
                lambda ratio, Ds: round(ratio * Ds, 6),
                "m",
            )
        else:
            d_r = rec("GEO.raft_D", "5.1", "Raft diameter (from M6)", "Dr = Dr_design",
                      {"Dr_design": inp.raft_d_m}, lambda Dr_design: Dr_design, "m", "M6")  # fmt: skip
    else:
        cc = load_config("columns") if ccfg is None else ccfg
        col = _columns_main(rec, inp, cc, d, rb_b, rb_h, h, t_b)
        depth, t_r, l_s, d_r = col["depth"], col["t_f"], col["L"], col["B"]
        d_s, t_s = col["d_s"], col["D"]
    # 5.2 Elements --------------------------------------------------------------
    elements: list[Element] = []

    Formula = tuple[str, dict[str, float], Any]

    def add(
        name: str,
        group: Group,
        dims: dict[str, float],
        area: Formula,
        t: float,
        z0: float,
        z1: float,
        width: float,
    ) -> None:
        """Element: area A, volume V = A * t, centroid z = mid-height (3 CalcSteps)."""
        a = rec(f"EL.{name}.A", "5.2", f"Area — {name}", *area, "m2")
        vol = rec(
            f"EL.{name}.V",
            "5.2",
            f"Concrete volume — {name}",
            "V = A * t",
            {"A": a, "t": t},
            lambda A, t: A * t,
            "m3",
        )
        zc = rec(
            f"EL.{name}.z",
            "5.2",
            f"Centroid height — {name}",
            "z = (z_b + z_t) / 2",
            {"z_b": z0, "z_t": z1},
            lambda z_b, z_t: (z_b + z_t) / 2,
            "m",
            note="z = 0 at ground level",
        )
        elements.append(
            Element(
                name=name,
                group=group,
                dims=dims,
                volume_m3=vol,
                area_m2=a,
                z_bottom_m=z0,
                z_top_m=z1,
                z_centroid_m=zc,
                wind_width_m=width,
            )
        )

    def annulus(r_in: float, b: float) -> Formula:
        return (
            "A = pi * ((r + b)^2 - r^2)",
            {"r": r_in, "b": b},
            lambda r, b: pi * ((r + b) ** 2 - r**2),
        )

    def disc(diam: float) -> Formula:
        return "A = pi * D^2 / 4", {"D": diam}, lambda D: pi * D**2 / 4

    z_wall_top = h + hp
    z_ring_top = z_wall_top + rt_h
    roof_type: RoofType = inp.roof_type or c["roof"]["type"]
    d_roof = d + 2 * max(e, rt_b)
    if roof_type == "flat":
        t_roof = c["roof"]["flat_thickness_m"]
        add(
            "roof",
            "container",
            {"D": d_roof, "t": t_roof},
            disc(d_roof),
            t_roof,
            z_ring_top,
            z_ring_top + t_roof,
            d_roof,
        )
        z_top = z_ring_top + t_roof
    elif roof_type == "dome":
        t_d = c["roof"]["dome_thickness_m"]
        f_d = rec(
            "GEO.dome_f",
            "5.1",
            "Dome rise",
            "f_d = ratio * D",
            {"ratio": c["roof"]["dome_rise_ratio"], "D": d},
            lambda ratio, D: ratio * D,
            "m",
        )
        r_d = rec(
            "GEO.dome_R",
            "5.1",
            "Dome radius of curvature",
            "R_d = (r^2 + f_d^2) / (2 * f_d)",
            {"r": r_int, "f_d": f_d},
            lambda r, f_d: (r**2 + f_d**2) / (2 * f_d),
            "m",
        )
        # cap surface 2 pi R_d f_d; its centroid is at mid-rise (Archimedes)
        add(
            "roof",
            "container",
            {"R_d": r_d, "f_d": f_d, "t": t_d},
            (
                "A = 2 * pi * R_d * f_d",
                {"R_d": r_d, "f_d": f_d},
                lambda R_d, f_d: 2 * pi * R_d * f_d,
            ),
            t_d,
            z_ring_top,
            z_ring_top + f_d,
            c["roof"]["dome_wind_width_ratio"] * d_roof,
        )
        z_top = z_ring_top + f_d
    else:
        raise ValueError(f"Unknown roof type {roof_type!r}")
    add(
        "top_ring_beam",
        "container",
        {"b": rt_b, "h": rt_h},
        annulus(r_int, rt_b),
        rt_h,
        z_wall_top,
        z_ring_top,
        d + 2 * rt_b,
    )
    add(
        "wall",
        "container",
        {"e": e, "Hp": hp, "R_int": r_int},
        annulus(r_int, e),
        hp,
        h,
        z_wall_top,
        d_ext,
    )
    if ground:  # wall on the raft: no bottom ring beam, no bottom slab, no shaft
        _ground_elements(add, grd, d, hp, h, disc)
    else:
        add(
            "bottom_ring_beam",
            "container",
            {"b": rb_b, "h": rb_h},
            annulus(r_int, rb_b),
            rb_h,
            h - rb_h,
            h,
            d + 2 * rb_b,
        )
        add("bottom_slab", "container", {"D": d, "t": t_b}, disc(d), t_b, h - t_b, h, d)
    if not columns and not ground:
        z_s0 = -depth + t_r
        add(
            "shaft",
            "shaft",
            {"D_ext": d_s, "t": t_s, "L": l_s},
            (
                "A = pi * (Ds^2 - (Ds - 2 * t)^2) / 4",
                {"Ds": d_s, "t": t_s},
                lambda Ds, t: pi * (Ds**2 - (Ds - 2 * t) ** 2) / 4,
            ),
            l_s,
            z_s0,
            z_s0 + l_s,
            d_s,
        )
        add("raft", "foundation", {"D": d_r, "t": t_r}, disc(d_r), t_r, -depth, z_s0, 0.0)
    elif columns:
        _columns_elements(add, col, rec, cc)
    common = dict(
        D_ratio_m=d_ratio,
        D_fonlladosa_m=d_fonl,
        diameter_method=method,
        D_m=d,
        R_int_m=r_int,
        Hw_m=hw,
        V_useful_m3=v_useful,
        freeboard_m=f,
        Hp_m=hp,
        e_wall_m=e,
        D_ext_m=d_ext,
        tower_height_m=h,
        roof_type=roof_type,
        shaft_d_ext_m=d_s,
        shaft_d_int_m=d_s - 2 * t_s,
        shaft_thickness_m=t_s,
        L_shaft_m=l_s,
        raft_d_m=d_r,
        raft_thickness_m=t_r,
        raft_depth_m=depth,
        z_floor_m=h,
        z_top_m=z_top,
        elements=elements,
    )
    if ground:
        geo: Geometry = GroundGeometry(**common, **grd["fields"])
    elif columns:
        geo = ColumnsGeometry(**common, **col["fields"])
    else:
        geo = Geometry(**common)
    return geo, rec.steps


# --------------------------------------------------------------------------- #
# Columns + bracing rings (spec_M12 §1.1)
# --------------------------------------------------------------------------- #


def _columns_main(
    rec: Recorder,
    inp: GeometryInput,
    cc: Mapping[str, Any],
    d: float,
    rb_b: float,
    rb_h: float,
    h: float,
    t_b: float,
) -> dict[str, Any]:
    """Main dimensions of the staging and of its foundation (note 5.1)."""
    pd, fd = cc["project_defaults"], cc["foundation"]
    n = int(inp.n_columns if inp.n_columns is not None else pd["n_columns"])
    batter = float(inp.columns_batter if inp.columns_batter is not None else pd["columns_batter"])
    k = int(inp.bracing_levels if inp.bracing_levels is not None else pd["bracing_levels"])
    kind = inp.column_foundation or pd["column_foundation"]
    ring = kind == "ring_raft"
    src = "columns.yaml"
    depth = rec("GEO.COL.d_f", "5.1", "Profondeur des fondations des poteaux (sous-face)",
                "d_f = d_f0", {"d_f0": fd["depth_m"]}, lambda d_f0: d_f0, "m",
                f"{src} foundation.depth_m")  # fmt: skip
    t_key = "ring_thickness_m" if ring else "footing_thickness_m"
    if inp.raft_thickness_m is None:
        t_f = rec("GEO.COL.t_f", "5.1", "Épaisseur de la fondation (valeur de départ)",
                  "t_f = t_f0", {"t_f0": fd[t_key]}, lambda t_f0: t_f0, "m",
                  f"{src} foundation.{t_key}")  # fmt: skip
    else:
        t_f = rec("GEO.COL.t_f", "5.1", "Épaisseur de la fondation (boucle de dimensionnement)",
                  "t_f = t_design", {"t_design": inp.raft_thickness_m}, lambda t_design: t_design,
                  "m", "design loop")  # fmt: skip
    if inp.column_d_m is None:
        dc = rec("GEO.COL.D", "5.1", "Diamètre des poteaux (valeur de départ, vérifié en M5)",
                 "D_c = D_c0", {"D_c0": cc["column_d_m"]}, lambda D_c0: D_c0, "m",
                 f"{src} column_d_m")  # fmt: skip
    else:
        dc = rec("GEO.COL.D", "5.1", "Diamètre des poteaux (boucle de dimensionnement)",
                 "D_c = D_design", {"D_design": inp.column_d_m}, lambda D_design: D_design, "m",
                 "design loop")  # fmt: skip
    z_b = rec("GEO.COL.z_base", "5.1", "Niveau des pieds de poteaux (dessus des fondations)",
              "z_b = -d_f + t_f", {"d_f": depth, "t_f": t_f}, lambda d_f, t_f: -d_f + t_f, "m",
              note="z = 0 at ground level")  # fmt: skip
    z_t = rec("GEO.COL.z_top", "5.1", "Niveau du haut du portique (axe de la ceinture sous cuve)",
              "z_t = H - h_rb / 2", {"H": h, "h_rb": rb_h}, lambda H, h_rb: H - h_rb / 2, "m",
              note="the bottom ring beam of the tank is the ring beam under the tank")  # fmt: skip
    r_t = rec("GEO.COL.r_top", "5.1", "Rayon des axes des poteaux en tête",
              "r_t = D / 2 + b_rb / 2", {"D": d, "b_rb": rb_b}, lambda D, b_rb: D / 2 + b_rb / 2,
              "m", note="columns under the axis of the bottom ring beam")  # fmt: skip
    r_b = rec("GEO.COL.r_base", "5.1", "Rayon des axes des poteaux au pied",
              "r_b = r_t + f * (z_t - z_b)", {"r_t": r_t, "f": batter, "z_t": z_t, "z_b": z_b},
              lambda r_t, f, z_t, z_b: r_t + f * (z_t - z_b), "m",
              note="f = batter (horizontal / vertical)")  # fmt: skip
    l_s = rec("GEO.L_shaft", "5.1", "Hauteur du support (dessus des fondations à sous-face du radier de cuve)",
              "L = H - t_b + d_f - t_f", {"H": h, "t_b": t_b, "d_f": depth, "t_f": t_f},
              lambda H, t_b, d_f, t_f: H - t_b + d_f - t_f, "m")  # fmt: skip
    rec("GEO.COL.L", "5.1", "Longueur d'un poteau (pied à haut du portique, selon son axe)",
        "L_c = (z_t - z_b) * sqrt(1 + f^2)", {"z_t": z_t, "z_b": z_b, "f": batter},
        lambda z_t, z_b, f: (z_t - z_b) * math.sqrt(1 + f**2), "m")  # fmt: skip
    z_rings = [
        rec(f"GEO.COL.z_ring{j}", "5.1", f"Niveau de la ceinture {j}",
            "z_j = z_b + j * (z_t - z_b) / (k + 1)", {"z_b": z_b, "j": j, "z_t": z_t, "k": k},
            lambda z_b, j, z_t, k: z_b + j * (z_t - z_b) / (k + 1), "m",
            note="rings at equal spacing between the column bases and the frame top")  # fmt: skip
        for j in range(1, k + 1)
    ]
    b_key = "ring_width_m" if ring else "footing_b_m"
    what = "Largeur du radier annulaire" if ring else "Côté des semelles carrées"
    if inp.raft_d_m is None:
        b_f = rec("GEO.COL.B", "5.1", f"{what} (valeur de départ, redimensionné en M6)",
                  "B = B0", {"B0": fd[b_key]}, lambda B0: B0, "m", f"{src} foundation.{b_key}")  # fmt: skip
    else:
        b_f = rec("GEO.COL.B", "5.1", f"{what} (de M6)", "B = B_design",
                  {"B_design": inp.raft_d_m}, lambda B_design: B_design, "m", "M6")  # fmt: skip
    brace_h = cc["brace"]["h_m"] if inp.beam_h_m is None else inp.beam_h_m
    radial_h = cc["radial"]["h_m"] if inp.beam_h_m is None else inp.beam_h_m
    return {
        "n": n, "f": batter, "k": k, "depth": depth, "t_f": t_f, "D": dc, "z_b": z_b,
        "z_t": z_t, "r_t": r_t, "r_b": r_b, "L": l_s, "B": b_f, "z_rings": z_rings, "H": h,
        "rb_b": rb_b, "rb_h": rb_h, "t_b": t_b, "ring": ring, "d_s": 2 * r_b + dc,
        "fields": {
            "n_columns": n, "columns_batter": batter, "column_d_m": dc, "r_top_m": r_t,
            "r_base_m": r_b, "z_base_m": z_b, "z_frame_top_m": z_t, "bracing_z_m": z_rings,
            "brace_b_m": cc["brace"]["b_m"], "brace_h_m": brace_h,
            "radial_enabled": bool(cc["radial"]["enabled"]), "radial_b_m": cc["radial"]["b_m"],
            "radial_h_m": radial_h, "ring_b_m": rb_b, "ring_h_m": rb_h, "column_foundation": kind,
            "tie_b_m": fd["tie_beam"]["b_m"], "tie_h_m": fd["tie_beam"]["h_m"],
        },
    }  # fmt: skip


def _columns_elements(add: Any, col: Mapping[str, Any], rec: Recorder, cc: Mapping[str, Any]) -> None:
    """Elements of the staging (group 'shaft' = support) and of its foundation (note 5.2)."""
    pi = math.pi
    n, dc, f, z_b, h = col["n"], col["D"], col["f"], col["z_b"], col["H"]
    fl = col["fields"]
    z_c1 = h - col["rb_h"]  # columns stop under the ring beam under the tank
    l_c = rec("GEO.COL.L_concrete", "5.2", "Longueur de béton d'un poteau (sous la ceinture sous cuve)",
              "L = (H - h_rb - z_b) * sqrt(1 + f^2)", {"H": h, "h_rb": col["rb_h"], "z_b": z_b, "f": f},
              lambda H, h_rb, z_b, f: (H - h_rb - z_b) * math.sqrt(1 + f**2), "m")  # fmt: skip
    add("columns", "shaft", {"n": n, "D": dc, "L": l_c},
        ("A = n * pi * D^2 / 4", {"n": n, "D": dc}, lambda n, D: n * pi * D**2 / 4),
        l_c, z_b, z_c1, n * dc * cc["wind_exposed_ratio"])  # fmt: skip
    bb, bh = fl["brace_b_m"], fl["brace_h_m"]
    for j, zj in enumerate(col["z_rings"], start=1):
        r_j = col["r_b"] - f * (zj - z_b)
        lj = rec(f"GEO.COL.brace_L{j}", "5.2", f"Longueur nette des poutres de la ceinture {j}",
                 "L_j = n * (2 * r_j * sin(pi / n) - D_c)", {"n": n, "r_j": r_j, "D_c": dc},
                 lambda n, r_j, D_c: n * (2 * r_j * math.sin(pi / n) - D_c), "m",
                 note="chords between the column faces")  # fmt: skip
        add(f"bracing_{j}", "shaft", {"b": bb, "h": bh, "L": lj},
            ("A = b * h", {"b": bb, "h": bh}, lambda b, h: b * h), lj, zj - bh / 2, zj + bh / 2,
            2 * r_j + dc)  # fmt: skip
    if fl["radial_enabled"]:
        rb, rh = fl["radial_b_m"], fl["radial_h_m"]
        lr = rec("GEO.COL.radial_L", "5.2", "Longueur des poutres radiales (centre à la ceinture sous cuve)",
                 "L = n * (r_t - b_rb / 2)", {"n": n, "r_t": col["r_t"], "b_rb": col["rb_b"]},
                 lambda n, r_t, b_rb: n * (r_t - b_rb / 2), "m")  # fmt: skip
        z1 = h - col["t_b"]
        add("radial_beams", "shaft", {"b": rb, "h": rh, "L": lr},
            ("A = b * h", {"b": rb, "h": rh}, lambda b, h: b * h), lr, z1 - rh, z1, 0.0)  # fmt: skip
    b_f, t_f, depth = col["B"], col["t_f"], col["depth"]
    if col["ring"]:
        add("ring_raft", "foundation", {"r": col["r_b"], "w": b_f, "t": t_f},
            ("A = 2 * pi * r * w", {"r": col["r_b"], "w": b_f}, lambda r, w: 2 * pi * r * w),
            t_f, -depth, z_b, 0.0)  # fmt: skip
        return
    add("footings", "foundation", {"n": n, "B": b_f, "t": t_f},
        ("A = n * B^2", {"n": n, "B": b_f}, lambda n, B: n * B**2), t_f, -depth, z_b, 0.0)  # fmt: skip
    tb, th = fl["tie_b_m"], fl["tie_h_m"]
    lt = rec("GEO.COL.tie_L", "5.2", "Longueur nette des longrines (entre semelles)",
             "L = n * max(2 * r_b * sin(pi / n) - B, 0)", {"n": n, "r_b": col["r_b"], "B": b_f},
             lambda n, r_b, B: n * max(2 * r_b * math.sin(pi / n) - B, 0.0), "m")  # fmt: skip
    if lt > 0:
        add("tie_beams", "foundation", {"b": tb, "h": th, "L": lt},
            ("A = b * h", {"b": tb, "h": th}, lambda b, h: b * h), lt, z_b, z_b + th, 0.0)  # fmt: skip


# --------------------------------------------------------------------------- #
# Ground / semi-buried tank (spec_M12 §1.2)
# --------------------------------------------------------------------------- #


def _buried_depth(inp: GeometryInput, gcfg: Mapping[str, Any]) -> float:
    if inp.buried_depth_m is not None:
        return inp.buried_depth_m
    return float(gcfg["buried_depth_m"][inp.support_type])


def _ground_main(
    rec: Recorder,
    inp: GeometryInput,
    gcfg: Mapping[str, Any],
    v: float,
    hp: float,
    h: float,
    d_ext: float,
    e: float,
) -> dict[str, Any]:
    """Main dimensions of a ground / semi-buried tank (note 5.1): raft, cells, groundwater."""
    src = "ground_tank.yaml"
    d_b = -h
    rec.check("GEO.GRD.check_above", "5.1", "Haut du voile au-dessus du terrain naturel",
              "Hp - d_b >= h_min", hp - d_b, gcfg["min_height_above_ground_m"], "m",
              "Hp - d_b", "h_min", sense=">=", reference=f"{src} min_height_above_ground_m")  # fmt: skip
    if hp - d_b <= 0:
        raise ValueError("buried tank: the wall top must stay above the ground (wind, access)")
    if inp.raft_thickness_m is None:
        t_r = rec("GEO.GRD.t_r", "5.1", "Épaisseur du radier (valeur de départ)", "t_r = t_r0",
                  {"t_r0": gcfg["raft_thickness_m"]}, lambda t_r0: t_r0, "m",
                  f"{src} raft_thickness_m")  # fmt: skip
    else:
        t_r = rec("GEO.GRD.t_r", "5.1", "Épaisseur du radier (boucle de dimensionnement)",
                  "t_r = t_design", {"t_design": inp.raft_thickness_m}, lambda t_design: t_design,
                  "m", "design loop")  # fmt: skip
    depth = rec("GEO.GRD.d_f", "5.1", "Profondeur de la sous-face du radier",
                "d_f = d_b + t_r", {"d_b": d_b, "t_r": t_r}, lambda d_b, t_r: d_b + t_r, "m")  # fmt: skip
    ov = gcfg["raft_overhang_m"]
    if inp.raft_d_m is None:
        d_r = rec("GEO.raft_D", "5.1", "Diamètre du radier (valeur de départ, redimensionné en M6)",
                  "Dr = D_ext + 2 * b_d", {"D_ext": d_ext, "b_d": ov},
                  lambda D_ext, b_d: round(D_ext + 2 * b_d, 6), "m", f"{src} raft_overhang_m")  # fmt: skip
    else:
        d_r = rec("GEO.raft_D", "5.1", "Diamètre du radier (de M6)", "Dr = Dr_design",
                  {"Dr_design": inp.raft_d_m}, lambda Dr_design: Dr_design, "m", "M6")  # fmt: skip
    gw = gcfg["groundwater_depth_m"] if inp.groundwater_depth_m is None else inp.groundwater_depth_m
    z_gw = rec("GEO.GRD.z_gw", "5.1", "Niveau de la nappe", "z_gw = -d_w", {"d_w": gw},
               lambda d_w: -d_w, "m",
               f"{src} groundwater_depth_m" if inp.groundwater_depth_m is None else "input",
               note="z = 0 au terrain naturel")  # fmt: skip
    if inp.n_cells is None:
        n_c = rec("GEO.GRD.n_cells", "5.1", "Nombre de cuves (règle de capacité)",
                  "n = 2 if V >= V_2 else 1", {"V": v, "V_2": gcfg["cells"]["two_cells_from_m3"]},
                  lambda V, V_2: 2 if V >= V_2 else 1, "-", f"{src} cells.two_cells_from_m3")  # fmt: skip
    else:
        n_c = rec("GEO.GRD.n_cells", "5.1", "Nombre de cuves (imposé)", "n = n_given",
                  {"n_given": inp.n_cells}, lambda n_given: n_given, "-", "input")  # fmt: skip
    e_p = 0.0
    if n_c == 2 and inp.partition_e_m is None:
        e_p = rec("GEO.GRD.e_part", "5.1", "Épaisseur du voile de séparation (valeur de départ)",
                  "e_p = e", {"e": e}, lambda e: e, "m",
                  note="start = wall thickness, increased by the design loop")  # fmt: skip
    elif n_c == 2:
        e_p = rec("GEO.GRD.e_part", "5.1", "Épaisseur du voile de séparation (boucle de dimensionnement)",
                  "e_p = e_design", {"e_design": inp.partition_e_m}, lambda e_design: e_design,
                  "m", "design loop")  # fmt: skip
    fixity = inp.base_fixity or gcfg["base_fixity"]
    rec.info("GEO.GRD.fixity", "5.1", "Liaison voile-radier",
             f"{fixity} (facteurs sur les coefficients de coque: {gcfg['fixity_factors'][fixity]})",
             f"{src} base_fixity")  # fmt: skip
    return {
        "depth": depth, "t_r": t_r, "L": 0.0, "Dr": d_r, "d_s": d_ext, "t_s": e, "n_cells": n_c,
        "e_p": e_p,
        "fields": {
            "tank_type": inp.support_type, "buried_depth_m": d_b, "groundwater_depth_m": -z_gw,
            "base_fixity": fixity, "n_cells": int(n_c), "raft_overhang_m": ov,
        },
    }  # fmt: skip


def _ground_elements(
    add: Any, grd: Mapping[str, Any], d: float, hp: float, h: float, disc: Any
) -> None:
    """Partition wall (2 cells, along a diameter) and raft of a ground tank (note 5.2)."""
    if grd["n_cells"] == 2:
        e_p = grd["e_p"]
        add("partition", "container", {"e": e_p, "Hp": hp, "L": d},
            ("A = L * e_p", {"L": d, "e_p": e_p}, lambda L, e_p: L * e_p), hp, h, h + hp, 0.0)  # fmt: skip
    d_r, t_r = grd["Dr"], grd["t_r"]
    add("raft", "foundation", {"D": d_r, "t": t_r}, disc(d_r), t_r, h - t_r, h, 0.0)
