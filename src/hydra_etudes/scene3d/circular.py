"""Scene of a circular reservoir (M2-M6): on the ground, semi-buried, on a shaft or on columns.

Every element of M2 records `M2.EL.<name>.A` (its plan shape: disc D, annulus r + b, shaft Ds
and t, columns n and D, beams b and h, footings n and B, dome R_d and f_d), `.V` (A and the
thickness t) and `.z` (bottom z_b and top z_t). The scene places exactly those; the axis of the
tank is x = y = 0, z = 0 is the reference level of M2 (ground for an elevated tank).
"""

from __future__ import annotations

import math

from hydra_etudes.m12_reservoir.scene.model import Vec

from .base import Builder, polar, register_builder

DISCS = ("raft", "bottom_slab", "roof")
ANNULI = ("bottom_ring_beam", "wall", "top_ring_beam")


@register_builder
class CircularBuilder(Builder):
    key = "circular"

    # -- trace readers ------------------------------------------------------------------
    def el(self, name: str) -> list[str]:
        return [f"M2.EL.{name}.A", f"M2.EL.{name}.V", f"M2.EL.{name}.z"]

    def z(self, name: str) -> tuple[float, float]:
        sid = f"M2.EL.{name}.z"
        return self.ix.i(sid, "z_b"), self.ix.i(sid, "z_t")

    def concrete(self, name: str, n: int = 1) -> list:
        label = "Béton" if n == 1 else f"Béton ({n} éléments)"
        return [self.qty(label, f"M2.EL.{name}.V")]

    # -- drawing ------------------------------------------------------------------------
    def draw(self) -> None:
        self.structure()
        self.columns()
        self.water()
        self.rebar()
        self.ground()
        self.dimensions()

    def structure(self) -> None:
        ix = self.ix
        for name in DISCS:
            if f"M2.EL.{name}.A" not in ix:
                continue
            z_b, z_t = self.z(name)
            a = ix.step(f"M2.EL.{name}.A").inputs
            if "D" in a:
                self.add(
                    name,
                    name,
                    "structure",
                    "cylinder",
                    self.el(name),
                    start=(0, 0, z_b),
                    end=(0, 0, z_t),
                    radius=float(a["D"]) / 2,
                    material="roof" if name == "roof" else "concrete",
                    quantities=self.concrete(name),
                )
            else:  # dome: cap of radius R_d and rise f_d, thickness t
                self.add(
                    name,
                    name,
                    "structure",
                    "dome",
                    self.el(name),
                    start=(0, 0, z_b),
                    radius=float(a["R_d"]),
                    height=float(a["f_d"]),
                    width=ix.i(f"M2.EL.{name}.V", "t"),
                    material="roof",
                    quantities=self.concrete(name),
                )
        for name in ANNULI:
            if f"M2.EL.{name}.A" not in ix:
                continue
            z_b, z_t = self.z(name)
            r, b = ix.i(f"M2.EL.{name}.A", "r"), ix.i(f"M2.EL.{name}.A", "b")
            self.add(
                name,
                name,
                "structure",
                "tube",
                self.el(name),
                start=(0, 0, z_b),
                end=(0, 0, z_t),
                radius=r + b,
                inner_radius=r,
                quantities=self.concrete(name),
            )
        if "M2.EL.shaft.A" in ix:
            z_b, z_t = self.z("shaft")
            ds, t = ix.i("M2.EL.shaft.A", "Ds"), ix.i("M2.EL.shaft.A", "t")
            self.add(
                "shaft",
                "shaft",
                "structure",
                "tube",
                self.el("shaft"),
                start=(0, 0, z_b),
                end=(0, 0, z_t),
                radius=ds / 2,
                inner_radius=ds / 2 - t,
                quantities=self.concrete("shaft") + self._steel("M5.SHAFT.steel_kg"),
            )

    def _steel(self, step: str) -> list:
        return [self.qty("Acier", step)] if step in self.ix else []

    def columns(self) -> None:
        ix = self.ix
        if "M2.EL.columns.A" not in ix:
            return
        n = round(ix.i("M2.EL.columns.A", "n"))
        d = ix.i("M2.EL.columns.A", "D")
        r_top, r_base = ix.v("M2.GEO.COL.r_top"), ix.v("M2.GEO.COL.r_base")
        z_b, z_t = self.z("columns")
        geo = ["M2.GEO.COL.r_top", "M2.GEO.COL.r_base"]
        layout = "position sur le cercle : répartition régulière (choix du dessin)"
        angles = [2 * math.pi * k / n for k in range(n)]
        frac = (z_t - z_b) / max(ix.v("M2.GEO.COL.z_top") - ix.v("M2.GEO.COL.z_base"), 1e-9)
        r_at_top = r_base + (r_top - r_base) * frac
        for k, ang in enumerate(angles, 1):
            self.add(
                f"column_{k}",
                "column",
                "structure",
                "cylinder",
                self.el("columns") + geo,
                suffix=str(k),
                start=polar(r_base, ang, z_b),
                end=polar(r_at_top, ang, z_t),
                radius=d / 2,
                note=layout,
                quantities=self.concrete("columns", n) + self._steel("M5.COL.steel_kg"),
            )
        j = 1
        while f"M2.EL.bracing_{j}.A" in ix:
            name = f"bracing_{j}"
            r_j = ix.i(f"M2.GEO.COL.brace_L{j}", "r_j")
            self._ring_of_beams(
                name,
                "bracing",
                r_j,
                angles,
                d / 2,
                self.el(name) + [f"M2.GEO.COL.brace_L{j}"],
                suffix=str(j),
            )
            j += 1
        if "M2.EL.radial_beams.A" in ix:
            z0, z1 = self.z("radial_beams")
            b, h = ix.i("M2.EL.radial_beams.A", "b"), ix.i("M2.EL.radial_beams.A", "h")
            length = ix.v("M2.GEO.COL.radial_L") / n
            for k, ang in enumerate(angles, 1):
                self.add(
                    f"radial_beam_{k}",
                    "radial_beam",
                    "structure",
                    "beam",
                    self.el("radial_beams") + ["M2.GEO.COL.radial_L"],
                    suffix=str(k),
                    start=polar(0, ang, (z0 + z1) / 2),
                    end=polar(length, ang, (z0 + z1) / 2),
                    width=b,
                    height=h,
                    quantities=self.concrete("radial_beams", n),
                )
        if "M2.EL.footings.A" in ix:
            z0, z1 = self.z("footings")
            big_b = ix.i("M2.EL.footings.A", "B")
            for k, ang in enumerate(angles, 1):
                x, y, _ = polar(r_base, ang, 0)
                self.add(
                    f"footing_{k}",
                    "footing",
                    "structure",
                    "box",
                    self.el("footings") + ["M2.GEO.COL.r_base"],
                    suffix=str(k),
                    min=(x - big_b / 2, y - big_b / 2, z0),
                    size=(big_b, big_b, z1 - z0),
                    note=layout,
                    quantities=self.concrete("footings", n),
                )
        if "M2.EL.tie_beams.A" in ix and ix.v("M2.GEO.COL.tie_L") > 0:
            self._ring_of_beams(
                "tie_beams",
                "tie_beam",
                r_base,
                angles,
                ix.i("M2.EL.footings.A", "B") / 2,
                self.el("tie_beams") + ["M2.GEO.COL.tie_L"],
            )

    def _ring_of_beams(
        self,
        name: str,
        kind: str,
        r: float,
        angles: list[float],
        trim: float,
        sources: list[str],
        suffix: str = "",
    ) -> None:
        """Beams between neighbouring columns on the circle of radius r, cut at the columns."""
        z0, z1 = self.z(name)
        b, h = self.ix.i(f"M2.EL.{name}.A", "b"), self.ix.i(f"M2.EL.{name}.A", "h")
        z = (z0 + z1) / 2
        n = len(angles)
        for k in range(n):
            a = polar(r, angles[k], z)
            c = polar(r, angles[(k + 1) % n], z)
            length = math.dist(a, c)
            if length <= 2 * trim:
                continue
            u = tuple((c[i] - a[i]) / length for i in range(3))
            p0: Vec = (a[0] + trim * u[0], a[1] + trim * u[1], z)
            p1: Vec = (c[0] - trim * u[0], c[1] - trim * u[1], z)
            tag = f"{suffix}.{k + 1}" if suffix else str(k + 1)
            self.add(
                f"{name}_{k + 1}",
                kind,
                "structure",
                "beam",
                sources,
                suffix=tag,
                start=p0,
                end=p1,
                width=b,
                height=h,
                quantities=self.concrete(name, n),
            )

    def floor_z(self) -> float:
        return self.z("wall")[0]

    def water(self) -> None:
        d, hw = self.ix.v("M2.GEO.D"), self.ix.v("M2.GEO.Hw")
        z0 = self.floor_z()
        self.add(
            "water",
            "water",
            "water",
            "cylinder",
            ["M2.GEO.D", "M2.GEO.Hw", "M2.EL.wall.z"],
            start=(0, 0, z0),
            end=(0, 0, z0 + hw),
            radius=d / 2,
            material="water",
            quantities=[self.qty("Volume utile", "M2.GEO.V")],
        )

    def rebar(self) -> None:
        ix = self.ix
        if "M2.EL.wall.A" not in ix:
            return
        r, b = ix.i("M2.EL.wall.A", "r"), ix.i("M2.EL.wall.A", "b")
        z_w0, z_w1 = self.z("wall")
        hw = ix.v("M2.GEO.Hw")
        bands = [k for k in range(1, 9) if f"M3.HOOP.B{k}" in ix]
        for idx, k in enumerate(bands):
            bs = self.bar_set(f"M5.WALL.B{k}.As_prov")
            if bs is None:
                continue
            s, phi = bs
            z0 = z_w0 + hw - ix.i(f"M3.HOOP.B{k}", "h")
            nxt = bands[idx + 1] if idx + 1 < len(bands) else None
            z1 = z_w0 + hw - ix.i(f"M3.HOOP.B{nxt}", "h") if nxt else z_w1
            drawn = self.capped(z1 - z0, s)
            c = ix.i("M5.WALL.base.d", "c") if "M5.WALL.base.d" in ix else 0.0
            self.add(
                f"wall_hoops_B{k}",
                "wall",
                "rebar",
                "hoops",
                [f"M5.WALL.B{k}.As_prov", f"M3.HOOP.B{k}", "M2.EL.wall.A", "M2.EL.wall.z"],
                suffix=f"– cerces bande B{k}",
                start=(0, 0, z0),
                end=(0, 0, z1),
                radius=r + b - c,
                spacing=drawn,
                diameter=phi,
                material="steel",
                note=self.note_spacing(s, drawn),
            )
        bs = self.bar_set("M5.WALL.base.As_prov")
        if bs is not None:
            s, phi = bs
            c = ix.i("M5.WALL.base.d", "c")
            drawn = self.capped(2 * math.pi * r, s)
            self.add(
                "wall_verticals",
                "wall",
                "rebar",
                "verticals",
                ["M5.WALL.base.As_prov", "M5.WALL.base.d", "M2.EL.wall.A", "M2.EL.wall.z"],
                suffix="– barres verticales",
                start=(0, 0, z_w0),
                end=(0, 0, z_w1),
                radius=r + c,
                spacing=drawn,
                diameter=phi,
                material="steel_light",
                note=self.note_spacing(s, drawn),
            )
        mats = [
            ("raft", "M6.RAFT.bot", "nappe inférieure", False),
            ("raft", "M6.RAFT.top", "nappe supérieure", True),
            ("bottom_slab", "M5.SLAB.span", "travée", False),
            ("roof", "M5.ROOF", "nappe", False),
        ]
        for name, pre, words, top in mats:
            bs = self.bar_set(f"{pre}.As_prov")
            dstep = f"{pre}.d"
            if bs is None or f"M2.EL.{name}.A" not in ix or dstep not in ix:
                continue
            if "D" not in ix.step(f"M2.EL.{name}.A").inputs:
                continue  # dome: no flat mat to draw
            s, phi = bs
            z_b, z_t = self.z(name)
            c = ix.i(dstep, "c")
            rad = ix.i(f"M2.EL.{name}.A", "D") / 2 - c
            drawn = self.capped(2 * rad, s)
            self.add(
                f"{name}_mat_{pre.split('.')[-1]}",
                name,
                "rebar",
                "mesh",
                [f"{pre}.As_prov", dstep, f"M2.EL.{name}.A", f"M2.EL.{name}.z"],
                suffix=f"– {words}",
                start=(0, 0, z_t - c if top else z_b + c),
                radius=rad,
                spacing=drawn,
                diameter=phi,
                material="steel",
                note=self.note_spacing(s, drawn),
            )

    def ground(self) -> None:
        ix = self.ix
        foot = 0.0
        for sid, key in (("M2.EL.raft.A", "D"), ("M2.EL.roof.A", "D")):
            if sid in ix and key in ix.step(sid).inputs:
                foot = max(foot, ix.i(sid, key) / 2)
                break
        if "M2.GEO.COL.r_base" in ix:
            foot = max(foot, ix.v("M2.GEO.COL.r_base") + ix.v("M2.GEO.COL.B"))
        rad = foot + self.lay["terrain_margin_m"]
        t = self.lay["terrain_thickness_m"]
        self.add(
            "terrain",
            "terrain",
            "ground",
            "tube",
            [],
            start=(0, 0, -t),
            end=(0, 0, 0),
            radius=rad,
            inner_radius=self._outer_radius_at_ground(),
            material="ground",
            note="niveau de référence z = 0 et étendue : choix du dessin",
        )
        if "M2.GEO.GRD.z_gw" in ix:
            z = ix.v("M2.GEO.GRD.z_gw")
            self.add(
                "groundwater",
                "groundwater",
                "ground",
                "tube",
                ["M2.GEO.GRD.z_gw"],
                start=(0, 0, z - t),
                end=(0, 0, z),
                radius=rad,
                inner_radius=self._outer_radius_at(z),
                material="water_dark",
            )

    def _outer_radius_at(self, z: float) -> float:
        """Radius of the structure crossing level z (hole of the terrain disc)."""
        best = 0.0
        for p in self.parts:
            if p.group != "structure" or p.shape not in ("cylinder", "tube") or not p.start:
                continue
            lo, hi = sorted((p.start[2], p.end[2]))
            if lo <= z <= hi and abs(p.start[0]) < 1e-9 and abs(p.start[1]) < 1e-9:
                best = max(best, p.radius or 0.0)
        return best

    def _outer_radius_at_ground(self) -> float:
        return self._outer_radius_at(0.0)

    def dimensions(self) -> None:
        ix = self.ix
        d, hw = ix.v("M2.GEO.D"), ix.v("M2.GEO.Hw")
        z0 = self.floor_z()
        z_top = self.z("wall")[1]
        self.dim((-d / 2, 0, z_top + 0.4), (d / 2, 0, z_top + 0.4), "M2.GEO.D", "D")
        r_out = ix.v("M2.GEO.D_ext") / 2
        self.dim((r_out + 0.5, 0, z0), (r_out + 0.5, 0, z0 + hw), "M2.GEO.Hw", "Hw")
        if "M2.EL.raft.A" in ix and "D" in ix.step("M2.EL.raft.A").inputs:
            dr = ix.i("M2.EL.raft.A", "D")
            zr = self.z("raft")[0] - 0.4
            self.dim((-dr / 2, 0, zr), (dr / 2, 0, zr), "M2.EL.raft.A", "Ø radier", key="D")
        if "M2.GEO.H" in ix and ix.v("M2.GEO.H") > 0:
            x = -(r_out + 0.8)
            self.dim((x, 0, 0), (x, 0, ix.v("M2.GEO.H")), "M2.GEO.H", "H")
