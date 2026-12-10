"""Scene of a rectangular tank from its results (Builder). PROTOTYPE, not for construction.

`RectSceneBuilder(tank, cfgs).structure().water().rebar().chamber(ch).access(acc).build()`:
each method adds the parts of one layer from the engine results; nothing is sized here. Sizes
come from the resolved input and results of `rect.tank.design`, `equipment.chamber.design` and
`equipment.access.run`; layout positions (where a pipe crosses the wall, where a hatch sits) are
layout choices read from config, and are labelled as such in the part note.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.equipment.access import AccessResult
from hydra_etudes.m12_reservoir.equipment.chamber import ChamberResult
from hydra_etudes.m12_reservoir.rect.site import SiteResult
from hydra_etudes.m12_reservoir.rect.tank import RectTankResult

from .model import Part, Scene, Track, Vec

FACE_LABEL = {"in": "face intérieure", "out": "face extérieure"}
DIR_LABEL = {"V": "verticales", "H": "horizontales"}


def _add(a: Vec, b: Vec, k: float = 1.0) -> Vec:
    return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])


class RectSceneBuilder:
    def __init__(self, tank: RectTankResult, cfgs: Mapping[str, Mapping[str, Any]] | None = None):
        cfgs = dict(cfgs or {})
        for name in ("rc_design", "valve_chamber", "access_safety", "durability"):
            cfgs.setdefault(name, load_config(name))
        self.c = cfgs
        self.t = tank
        x = tank.inp
        self.L, self.B, self.H, self.Hw = x.L_m, x.B_m, tank.H_m, x.Hw_m
        self.e, self.ep, self.n = x.e_wall_m, x.e_partition_m, x.n_cells
        self.a = next(p.a_m for p in tank.panels if p.panel == "LONG")
        self.z_ground = x.buried_depth_m
        self.slope_axis: str | None = None
        self.tan_b = 0.0
        self.site_sources: list[str] = []
        self.parts: list[Part] = []
        self.tracks: list[Track] = []

    # -- helpers -------------------------------------------------------------------------
    def _box(
        self,
        pid: str,
        label: str,
        group: str,
        lo: Vec,
        hi: Vec,
        material: str,
        sources: list[str],
        checks: list[str] | None = None,
        note: str = "",
    ) -> None:
        self.parts.append(
            Part(
                id=pid,
                label=label,
                group=group,
                shape="box",
                min=lo,
                size=(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]),
                material=material,
                sources=sources,
                checks=checks or [],
                note=note,
            )
        )

    def _cyl(
        self,
        pid: str,
        label: str,
        group: str,
        a: Vec,
        b: Vec,
        r: float,
        material: str,
        sources: list[str],
        note: str = "",
    ) -> None:
        self.parts.append(
            Part(
                id=pid,
                label=label,
                group=group,
                shape="cylinder",
                start=a,
                end=b,
                radius=r,
                material=material,
                sources=sources,
                note=note,
            )
        )

    def ground_z(self, xp: float, yp: float) -> float:
        """Natural ground level above the raft top at (xp, yp): z_ground at the tank centre,
        rising at tan(beta) along the slope axis (R8)."""
        if self.slope_axis is None:
            return self.z_ground
        u, uc = (xp, self.L / 2) if self.slope_axis == "x" else (yp, self.B / 2)
        return self.z_ground + (u - uc) * self.tan_b

    def site(self, site: SiteResult, centre_depth_m: float) -> RectSceneBuilder:
        """Sloping ground, drain behind the uphill wall, lean concrete under the raft (R8)."""

        self.z_ground = centre_depth_m
        beta = site.site.slope_deg
        if beta > 0:
            self.slope_axis = site.site.slope_axis
            self.tan_b = math.tan(math.radians(beta))
            self.site_sources = ["M12.SITE.dz", "M12.SITE.h_up"]
        e, t_r = self.e, self.t.inp.raft_thickness_m
        ov = load_config("rect_tank")["defaults"].get("raft_overhang_m", 0.0)
        g = site.geometry
        if site.drain_m > 0:
            b = load_config("rect_tank")["site"]["drain"]["gravel_width_m"]
            if self.slope_axis == "x":
                lo, hi = (self.L + e, -e, -t_r), (self.L + e + b, self.B + e, g.h_up_m)
            else:
                lo, hi = (-e, self.B + e, -t_r), (self.L + e, self.B + e + b, g.h_up_m)
            self._box("drain_up", "Drain et gravier derrière le voile amont", "site", lo, hi,
                      "gravel", ["M12.SITE.drain_L", "M12.SITE.drain_V"])  # fmt: skip
        if site.lean_concrete_m3 > 0:
            f = -(g.g_down_m + t_r)
            run = f / self.tan_b
            z0 = -t_r - f
            if self.slope_axis == "x":
                lo, hi = (-e - ov, -e - ov, z0), (-e - ov + run, self.B + e + ov, -t_r)
            else:
                lo, hi = (-e - ov, -e - ov, z0), (self.L + e + ov, -e - ov + run, -t_r)
            self._box("lean_down", "Gros béton sous le radier (aval)", "site", lo, hi, "lean",
                      ["M12.SITE.fill", "M12.SITE.V_lean"],
                      note="enveloppe du coin (volume exact : M12.SITE.V_lean)")  # fmt: skip
        return self

    def cell_x(self, k: int) -> tuple[float, float]:
        x0 = (k - 1) * (self.a + self.ep)
        return x0, x0 + self.a

    # -- layers --------------------------------------------------------------------------
    def structure(self) -> RectSceneBuilder:
        L, B, H, e = self.L, self.B, self.H, self.e
        x = self.t.inp
        ov = load_config("rect_tank")["defaults"].get("raft_overhang_m", 0.0)
        tr, tc = x.raft_thickness_m, x.roof_thickness_m
        src = ["M12.RECT.Vc"]
        self._box(
            "raft",
            "Radier",
            "structure",
            (-e - ov, -e - ov, -tr),
            (L + e + ov, B + e + ov, 0.0),
            "concrete",
            src,
            ["M12.RECT.SETTLE."],
        )
        walls = {
            "wall_s": ("Grand voile sud", (-e, -e, 0.0), (L + e, 0.0, H), "LONG"),
            "wall_n": ("Grand voile nord", (-e, B, 0.0), (L + e, B + e, H), "LONG"),
            "wall_w": ("Petit voile ouest", (-e, 0.0, 0.0), (0.0, B, H), "SHORT"),
            "wall_e": ("Petit voile est", (L, 0.0, 0.0), (L + e, B, H), "SHORT"),
        }
        for pid, (label, lo, hi, kind) in walls.items():
            self._box(
                pid,
                label,
                "structure",
                lo,
                hi,
                "concrete",
                ["M12.RECT.H", "M12.RECT.a_long"],
                [f"M12.RECT.{kind}."],
            )
        if self.n == 2:
            self._box(
                "partition",
                "Voile de séparation",
                "structure",
                (self.a, 0.0, 0.0),
                (self.a + self.ep, B, H),
                "concrete",
                ["M12.RECT.H", "M12.RECT.a_long"],
                ["M12.RECT.PART."],
            )
        self._box(
            "roof", "Couverture", "structure", (-e, -e, H), (L + e, B + e, H + tc), "roof", src
        )
        return self

    def water(self) -> RectSceneBuilder:
        for k in range(1, self.n + 1):
            x0, x1 = self.cell_x(k)
            self._box(
                f"water_c{k}",
                f"Eau, cuve {k} (Hw)",
                "water",
                (x0, 0.0, 0.0),
                (x1, self.B, self.Hw),
                "water",
                ["M12.RECT.V", "M12.RECT.p_W"],
            )
        return self

    def rebar(self) -> RectSceneBuilder:
        """Bars of every panel, face and direction at the designed diameter and spacing, at the
        cover of rc_design.yaml (bar axis)."""
        c = self.c["rc_design"]["cover"]["water_m"]
        e, B, H, L = self.e, self.B, self.H, self.L
        el = {e_.step: e_ for e_ in self.t.elements}
        # (kind, tag, inner-face origin, unit along the wall, outward normal, width)
        places: list[tuple[str, str, Vec, Vec, Vec, float]] = []
        for k in range(1, self.n + 1):
            x0, _ = self.cell_x(k)
            places.append(("LONG", f"s{k}", (x0, 0.0, 0.0), (1, 0, 0), (0, -1, 0), self.a))
            places.append(("LONG", f"n{k}", (x0, B, 0.0), (1, 0, 0), (0, 1, 0), self.a))
        places.append(("SHORT", "w", (0.0, 0.0, 0.0), (0, 1, 0), (-1, 0, 0), B))
        places.append(("SHORT", "e", (L, 0.0, 0.0), (0, 1, 0), (1, 0, 0), B))
        if self.n == 2:
            places.append(("PART", "p", (self.a, 0.0, 0.0), (0, 1, 0), (1, 0, 0), B))
        for kind, tag, o, u, nrm, w in places:
            t = self.ep if kind == "PART" else e
            for face in ("in", "out"):
                off = c if face == "in" else t - c
                base = _add(o, nrm, off)
                for d in ("V", "H"):
                    step = f"M12.RECT.{kind}.{d}_{face}"
                    des = el[step]
                    along: Vec = (0.0, 0.0, H) if d == "V" else (u[0] * w, u[1] * w, u[2] * w)
                    across: Vec = (u[0] * w, u[1] * w, u[2] * w) if d == "V" else (0.0, 0.0, H)
                    self.parts.append(
                        Part(
                            id=f"bars_{tag}_{face}_{d}",
                            group="rebar",
                            shape="bars",
                            label=f"{des.bars.label} {DIR_LABEL[d]}, {FACE_LABEL[face]} "
                            f"({kind.lower()} {tag})",
                            origin=base,
                            along=along,
                            across=across,
                            spacing=des.bars.spacing_m or 1.0 / des.bars.count,
                            diameter=des.bars.bar_mm / 1000,
                            material="steel",
                            sources=[f"{step}.As_prov", f"{step}.As_req"],
                            checks=[f"{step}."],
                        )
                    )
        return self

    def chamber(self, ch: ChamberResult) -> RectSceneBuilder:
        """Chamber against the south wall, centred on the tank; lines cross the wall (y) and are
        placed across the chamber (x) cell 1 first, shared lines, then cell 2."""
        lay = self.c["valve_chamber"]["layout"]
        st = self.c["valve_chamber"]["flow_meter_straight"]
        t, ts = lay["wall_thickness_m"], lay["slab_thickness_m"]
        xc = self.L / 2
        y_in = -self.e  # chamber inner face on the tank side = outer face of the tank wall
        y_out = y_in - ch.L_int_m
        x_lo = xc - ch.W_int_m / 2
        src = ["M12.CHAMBER.L", "M12.CHAMBER.W", "M12.CHAMBER.Vc"]
        note = "position = choix de mise en page (contre le grand voile sud, centrée)"
        self._box(
            "chamber_floor",
            "Chambre des vannes : radier",
            "chamber",
            (x_lo - t, y_out - t, -ts),
            (x_lo + ch.W_int_m + t, y_in, 0.0),
            "chamber",
            src,
            ["M12.CHAMBER."],
            note,
        )
        for pid, label, lo, hi in (
            (
                "chamber_wall_w",
                "Chambre : voile ouest",
                (x_lo - t, y_out - t, 0.0),
                (x_lo, y_in, ch.H_int_m),
            ),
            (
                "chamber_wall_e",
                "Chambre : voile est",
                (x_lo + ch.W_int_m, y_out - t, 0.0),
                (x_lo + ch.W_int_m + t, y_in, ch.H_int_m),
            ),
            (
                "chamber_wall_s",
                "Chambre : voile sud",
                (x_lo - t, y_out - t, 0.0),
                (x_lo + ch.W_int_m + t, y_out, ch.H_int_m),
            ),
        ):
            self._box(pid, label, "chamber", lo, hi, "chamber", src, ["M12.CHAMBER."], note)
        lines = sorted(ch.lines, key=lambda ln: 1.5 if ln.cell is None else ln.cell)
        x = x_lo + lay["wall_clearance_m"]
        z_axis = lay["pipe_axis_m"]
        for ln in lines:
            r = ln.dn_mm / 2000
            xi = x + r
            x += 2 * r + lay["line_gap_m"]
            z = r if ln.role == "drain" else z_axis
            tag = f"{ln.role}{ln.cell or ''}"
            name = {
                "inlet": "Arrivée",
                "outlet": "Départ",
                "overflow": "Trop-plein",
                "drain": "Vidange",
                "bypass": "By-pass",
            }.get(ln.role, ln.role)
            lab = f"{name} DN {ln.dn_mm}" + (f", cuve {ln.cell}" if ln.cell else "")
            srcs = [f"{ln.step}.L"]
            if ln.role == "bypass":
                self._cyl(
                    f"pipe_{tag}",
                    lab,
                    "equipment",
                    (xi, y_out + 0.3, z),
                    (xi, y_in - 0.3, z),
                    r,
                    "pipe",
                    srcs,
                )
            else:
                self._cyl(
                    f"pipe_{tag}",
                    lab,
                    "equipment",
                    (xi, y_out + 0.3, z),
                    (xi, 0.25, z),
                    r,
                    "pipe",
                    srcs,
                    "traversée du voile sud",
                )
            # fittings along the line, from the tank side
            y = y_in - lay["end_clearance_m"]
            for f in ln.fittings:
                if f.key == "flow_meter":
                    y -= st["upstream_dn"] * ln.dn_mm / 1000
                if f.length_m > 0:
                    self._cyl(
                        f"fit_{tag}_{f.key}",
                        f"{f.label} DN {f.dn_mm}",
                        "equipment",
                        (xi, y, z),
                        (xi, y - f.length_m, z),
                        r * 1.35,
                        "valve" if "valve" in f.key else "fitting",
                        srcs,
                    )
                y -= f.length_m
                if f.key == "flow_meter":
                    y -= st["downstream_dn"] * ln.dn_mm / 1000
            self._inside(ln.role, tag, lab, xi, z, r, ln.step)
        return self

    def _inside(
        self, role: str, tag: str, lab: str, x: float, z: float, r: float, step: str
    ) -> None:
        """Pipe inside the tank: inlet riser to its mouth, overflow funnel at the top water level,
        outlet strainer, drain sump."""
        y = 0.25
        vc = self.c["valve_chamber"]
        if role == "inlet":
            z_m = self.Hw + vc["inlet"]["air_gap_m"]
            self._cyl(
                f"riser_{tag}",
                f"{lab} : colonne jusqu'au débouché",
                "equipment",
                (x, y, z),
                (x, y, z_m),
                r,
                "pipe",
                [f"{step}.z_mouth"],
            )
        elif role == "overflow":
            self._cyl(
                f"riser_{tag}",
                f"{lab} : colonne",
                "equipment",
                (x, y, z),
                (x, y, self.Hw),
                r,
                "pipe",
                [f"{step}.Q_cap"],
            )
            self._cyl(
                f"funnel_{tag}",
                f"{lab} : entonnoir au niveau Hw",
                "equipment",
                (x, y, self.Hw - 0.15),
                (x, y, self.Hw),
                2 * r,
                "valve",
                [f"{step}.Q_cap", "M12.RECT.p_W"],
            )
        elif role == "outlet":
            z_s = vc["outlet"]["strainer_above_floor_m"]
            self._cyl(
                f"strainer_{tag}",
                f"{lab} : crépine",
                "equipment",
                (x, y + 0.1, z_s),
                (x, y + 0.1, z),
                r * 1.5,
                "fitting",
                [f"{step}.L"],
            )
        elif role == "drain":
            s = vc["drain"]["sump_m"]
            self._box(
                f"sump_{tag}",
                f"{lab} : puisard",
                "equipment",
                (x - s[0] / 2, 0.0, -s[2]),
                (x + s[0] / 2, s[1], 0.0),
                "water_dark",
                [f"{step}.t"],
            )

    def access(self, acc: AccessResult) -> RectSceneBuilder:
        a = self.c["access_safety"]
        q = {i.key: i for i in acc.items}
        roof_top = self.H + self.t.inp.roof_thickness_m
        hx, hy = a["hatch_m"]
        w = a["ladder_width_m"]
        rung = a["ladder"]["rung_spacing_m"]
        for k in range(1, self.n + 1):
            x0, x1 = self.cell_x(k)
            xm = (x0 + x1) / 2
            y_h = self.B - 0.2 - hy
            self._box(
                f"hatch_{k}",
                f"Trappe d'accès, cuve {k}",
                "access",
                (xm - hx / 2, y_h, roof_top),
                (xm + hx / 2, y_h + hy, roof_top + 0.10),
                "steel_light",
                ["M12.ACCESS.items"],
            )
            y_l = self.B - 0.15
            for side, xs in (("a", xm - w / 2), ("b", xm + w / 2)):
                self._cyl(
                    f"ladder_{k}_{side}",
                    f"Échelle intérieure, cuve {k}",
                    "access",
                    (xs, y_l, 0.0),
                    (xs, y_l, self.H + a["ladder"]["above_landing_m"]),
                    0.02,
                    "steel_light",
                    ["M12.ACCESS.L_in"],
                )
            self.parts.append(
                Part(
                    id=f"rungs_{k}",
                    label=f"Échelons, cuve {k}",
                    group="access",
                    shape="bars",
                    origin=(xm - w / 2, y_l, rung),
                    along=(w, 0.0, 0.0),
                    across=(0.0, 0.0, self.H),
                    spacing=rung,
                    diameter=0.025,
                    material="steel_light",
                    sources=["M12.ACCESS.L_in"],
                )
            )
            d_v = self.c["durability"]["ventilation"]["vent_d_m"]
            self._cyl(
                f"vent_{k}",
                f"Ventilation, cuve {k}",
                "access",
                (xm + 1.0, y_h, roof_top),
                (xm + 1.0, y_h, roof_top + a["vent_height_m"]),
                d_v / 2,
                "steel_light",
                ["M12.ACCESS.items"],
            )
        if "ladder_outer" in q:
            xo = self.L + self.e + 0.3
            for side, ys in (("a", self.B / 2 - w / 2), ("b", self.B / 2 + w / 2)):
                self._cyl(
                    f"ladder_out_{side}",
                    "Échelle extérieure",
                    "access",
                    (xo, ys, self.ground_z(xo, ys)),
                    (xo, ys, roof_top + 1.1),
                    0.02,
                    "steel_light",
                    ["M12.ACCESS.L_out"],
                )
        if acc.guard_rail:
            e, z = self.e, roof_top + a["guard_rail"]["height_m"]
            pts = [
                (-e, -e, z),
                (self.L + e, -e, z),
                (self.L + e, self.B + e, z),
                (-e, self.B + e, z),
                (-e, -e, z),
            ]
            self.parts.append(
                Part(
                    id="guard_rail",
                    label="Garde-corps de toiture",
                    group="access",
                    shape="polyline",
                    points=pts,
                    radius=0.025,
                    material="steel_light",
                    sources=["M12.ACCESS.L_rail"],
                )
            )
        if self.z_ground > 0:
            g, gz = 1.5, self.ground_z
            corners = [
                (-g, -g - 4),
                (self.L + g, -g - 4),
                (self.L + g, self.B + g),
                (-g, self.B + g),
            ]
            pts = [(cx, cy, gz(cx, cy)) for cx, cy in [*corners, corners[0]]]
            self.parts.append(
                Part(
                    id="ground",
                    label="Terrain naturel (profondeur d'enfouissement)",
                    group="ground",
                    shape="polyline",
                    points=pts,
                    radius=0.01,
                    material="ground",
                    sources=(["M12.RECT.p_earth"] if self.t.inp.buried_depth_m > 0 else [])
                    + self.site_sources,
                )
            )
        return self

    def track(self, tr: Track) -> RectSceneBuilder:
        self.tracks.append(tr)
        return self

    def build(self, title: str) -> Scene:
        xs = [v for p in self.parts for v in _extent(p)]
        lo = (min(v[0] for v in xs), min(v[1] for v in xs), min(v[2] for v in xs))
        hi = (max(v[0] for v in xs), max(v[1] for v in xs), max(v[2] for v in xs))
        return Scene(
            title=title, kind="rect", bounds=(lo, hi), parts=self.parts, tracks=self.tracks
        )


def _extent(p: Part) -> list[Vec]:
    if p.shape == "box":
        return [p.min, _add(p.min, p.size)]
    if p.shape == "cylinder":
        return [p.start, p.end]
    if p.shape == "bars":
        return [p.origin, _add(_add(p.origin, p.along), p.across)]
    return list(p.points or [])
