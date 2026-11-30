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
    tower_height_m: float = Field(default=20.0, gt=0, description="Ground -> tank floor.")
    roof_type: RoofType | None = None
    support_type: Literal["shaft", "columns"] = "shaft"
    # dimension overrides (set by the design loop when a check fails; None = config)
    e_wall_m: float | None = Field(default=None, gt=0)
    bottom_slab_thickness_m: float | None = Field(default=None, gt=0)
    shaft_thickness_m: float | None = Field(default=None, gt=0)
    raft_d_m: float | None = Field(default=None, gt=0)
    raft_thickness_m: float | None = Field(default=None, gt=0)
    freeboard_m: float | None = Field(default=None, gt=0)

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

    def width_at(self, z: float) -> float:
        """Largest wind width of the elements covering level z."""
        return max(
            (e.wind_width_m for e in self.elements if e.z_bottom_m <= z <= e.z_top_m),
            default=0.0,
        )


def _round_up(x: float, step: float) -> float:
    return round(math.ceil(x / step - 1e-9) * step, 10)


def run(
    inp: GeometryInput, *, cfg: Mapping[str, Any] | None = None
) -> tuple[Geometry, list[CalcStep]]:
    if inp.support_type != "shaft":
        raise NotImplementedError("v1 geometry supports a shaft (fût) only; columns in v2")
    c = load_config("geometry") if cfg is None else cfg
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
        hw = rec(
            "GEO.Hw",
            "5.1",
            "Water depth",
            "Hw = ceil(4 * V / (pi * D^2), step)",
            {"V": inp.V_m3, "D": d, "step": c["round_up_hw_m"]},
            lambda V, D, step: _round_up(4 * V / (pi * D**2), step),
            "m",
        )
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

    h = inp.tower_height_m
    t_b = c["bottom_slab_thickness_m"]
    if inp.bottom_slab_thickness_m is not None:
        t_b = inp.bottom_slab_thickness_m
    rb_b, rb_h = c["bottom_ring_beam"]["b_m"], c["bottom_ring_beam"]["h_m"]
    rt_b, rt_h = c["top_ring_beam"]["b_m"], c["top_ring_beam"]["h_m"]
    sh = c["shaft"]
    ra = c["raft"]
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

    # 5.2 Elements --------------------------------------------------------------
    elements: list[Element] = []

    def add(
        name: str,
        group: Group,
        dims: dict[str, float],
        v_formula: str,
        v_vars: dict[str, float],
        v_func: Any,
        z0: float,
        z1: float,
        zc: float,
        width: float,
    ) -> None:
        vol = rec(
            f"EL.{name}.V", "5.2", f"Concrete volume — {name}", v_formula, v_vars, v_func, "m3"
        )
        elements.append(
            Element(
                name=name,
                group=group,
                dims=dims,
                volume_m3=vol,
                z_bottom_m=z0,
                z_top_m=z1,
                z_centroid_m=zc,
                wind_width_m=width,
            )
        )

    def annulus(r_in: float, width: float, height: float) -> tuple[str, dict[str, float], Any]:
        return (
            "V = pi * ((r + b)^2 - r^2) * h",
            {"r": r_in, "b": width, "h": height},
            lambda r, b, h: pi * ((r + b) ** 2 - r**2) * h,
        )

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
            "V = pi * D^2 / 4 * t",
            {"D": d_roof, "t": t_roof},
            lambda D, t: pi * D**2 / 4 * t,
            z_ring_top,
            z_ring_top + t_roof,
            z_ring_top + t_roof / 2,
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
        add(
            "roof",
            "container",
            {"R_d": r_d, "f_d": f_d, "t": t_d},
            "V = 2 * pi * R_d * f_d * t",
            {"R_d": r_d, "f_d": f_d, "t": t_d},
            lambda R_d, f_d, t: 2 * pi * R_d * f_d * t,
            z_ring_top,
            z_ring_top + f_d,
            z_ring_top + f_d / 2,
            2 / 3 * d_roof,
        )
        z_top = z_ring_top + f_d
    else:
        raise ValueError(f"Unknown roof type {roof_type!r}")
    fo, va, fu = annulus(r_int, rt_b, rt_h)
    add(
        "top_ring_beam",
        "container",
        {"b": rt_b, "h": rt_h},
        fo,
        va,
        fu,
        z_wall_top,
        z_ring_top,
        z_wall_top + rt_h / 2,
        d + 2 * rt_b,
    )
    fo, va, fu = annulus(r_int, e, hp)
    add(
        "wall",
        "container",
        {"e": e, "Hp": hp, "R_int": r_int},
        fo,
        va,
        fu,
        h,
        z_wall_top,
        h + hp / 2,
        d_ext,
    )
    fo, va, fu = annulus(r_int, rb_b, rb_h)
    add(
        "bottom_ring_beam",
        "container",
        {"b": rb_b, "h": rb_h},
        fo,
        va,
        fu,
        h - rb_h,
        h,
        h - rb_h / 2,
        d + 2 * rb_b,
    )
    add(
        "bottom_slab",
        "container",
        {"D": d, "t": t_b},
        "V = pi * D^2 / 4 * t",
        {"D": d, "t": t_b},
        lambda D, t: pi * D**2 / 4 * t,
        h - t_b,
        h,
        h - t_b / 2,
        d,
    )
    z_s0 = -depth + t_r
    add(
        "shaft",
        "shaft",
        {"D_ext": d_s, "t": t_s, "L": l_s},
        "V = pi * (Ds^2 - (Ds - 2 * t)^2) / 4 * L",
        {"Ds": d_s, "t": t_s, "L": l_s},
        lambda Ds, t, L: pi * (Ds**2 - (Ds - 2 * t) ** 2) / 4 * L,
        z_s0,
        z_s0 + l_s,
        z_s0 + l_s / 2,
        d_s,
    )
    add(
        "raft",
        "foundation",
        {"D": d_r, "t": t_r},
        "V = pi * D^2 / 4 * t",
        {"D": d_r, "t": t_r},
        lambda D, t: pi * D**2 / 4 * t,
        -depth,
        z_s0,
        -depth + t_r / 2,
        0.0,
    )

    geo = Geometry(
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
    return geo, rec.steps
