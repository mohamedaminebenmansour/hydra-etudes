"""Scene of a rectangular tank (M12): on the ground, buried, or a bâche de reprise.

Sizes come from `M12.RECT.Vc` (outer Lx, Ly, inner width B, wall e, height H, n cells, partition
e_p, raft overhang ov, raft t_r, roof t_c), `M12.RECT.V` (water depth Hw), `M12.RECT.a_long`
(cell length) and the bars chosen per wall face (`M12.RECT.<LONG|SHORT|PART>.<V|H>_<in|out>`).
Axes: x along the length, y across, z up; origin at the outer corner of the walls on the raft top.
Slabs have no bars drawn: M12 gives their required area only (As_req), not a chosen bar.
"""

from __future__ import annotations

from hydra_etudes.m12_reservoir.scene.model import Vec

from .base import Builder, register_builder

VC = "M12.RECT.Vc"


@register_builder
class RectBuilder(Builder):
    key = "rect"

    def draw(self) -> None:
        ix = self.ix
        g = ix.step(VC).inputs
        self.Lx, self.Ly, self.e = float(g["Lx"]), float(g["Ly"]), float(g["e"])
        self.H, self.n, self.ep = float(g["H"]), round(float(g["n"])), float(g["e_p"])
        self.ov, self.tr, self.tc = float(g["ov"]), float(g["t_r"]), float(g["t_c"])
        self.a = ix.v("M12.RECT.a_long")
        self.hw = ix.i("M12.RECT.V", "Hw")
        self.structure()
        self.water()
        self.rebar()
        self.ground()
        self.equipment()
        self.dimensions()

    def box(
        self,
        pid: str,
        kind: str,
        group: str,
        lo: Vec,
        hi: Vec,
        sources: list[str],
        suffix: str = "",
        material: str = "concrete",
        note: str = "",
        quantities: list | None = None,
    ) -> None:
        size = (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
        q = quantities
        if q is None and group == "structure":
            q = [self.drawn_volume("Béton (volume dessiné)", size[0] * size[1] * size[2])]
        self.add(
            pid,
            kind,
            group,
            "box",
            sources,
            suffix=suffix,
            material=material,
            note=note,
            min=lo,
            size=size,
            quantities=q or [],
        )

    def cell_x(self, k: int) -> float:
        """Inner start x of cell k (0-based)."""
        return self.e + k * (self.a + self.ep)

    def structure(self) -> None:
        Lx, Ly, e, H = self.Lx, self.Ly, self.e, self.H
        ov, tr, tc = self.ov, self.tr, self.tc
        raft = [VC, "M12.RSLAB.W_raft", "M12.RSLAB.A_r"]
        self.box("raft", "raft", "structure", (-ov, -ov, -tr), (Lx + ov, Ly + ov, 0), raft)
        walls = [VC]
        self.box("wall_long_s", "wall_long", "structure", (0, 0, 0), (Lx, e, H), walls, "sud")
        self.box(
            "wall_long_n", "wall_long", "structure", (0, Ly - e, 0), (Lx, Ly, H), walls, "nord"
        )
        self.box(
            "wall_short_w", "wall_short", "structure", (0, e, 0), (e, Ly - e, H), walls, "ouest"
        )
        self.box(
            "wall_short_e", "wall_short", "structure", (Lx - e, e, 0), (Lx, Ly - e, H), walls, "est"
        )
        for k in range(1, self.n):
            x0 = self.cell_x(k) - self.ep
            self.box(
                f"partition_{k}",
                "partition",
                "structure",
                (x0, e, 0),
                (x0 + self.ep, Ly - e, H),
                [VC, "M12.RECT.a_long"],
                str(k),
            )
        self.box(
            "roof",
            "roof",
            "structure",
            (0, 0, H),
            (Lx, Ly, H + tc),
            [VC, "M12.RSLAB.A_r"],
            material="roof",
        )
        steel = (
            [self.qty("Acier des voiles", "M12.RECT.steel")] if "M12.RECT.steel" in self.ix else []
        )
        self.parts[1].quantities += steel

    def water(self) -> None:
        e, Ly = self.e, self.Ly
        src = ["M12.RECT.V", "M12.RECT.a_long", VC]
        for k in range(self.n):
            x0 = self.cell_x(k)
            self.box(
                f"water_{k + 1}",
                "water",
                "water",
                (x0, e, 0),
                (x0 + self.a, Ly - e, self.hw),
                src,
                f"cellule {k + 1}",
                material="water",
                quantities=[
                    self.drawn_volume("Volume d'eau (dessiné)", self.a * (Ly - 2 * e) * self.hw)
                ],
            )
        if "CAT.BR.h_dead" in self.ix:  # bâche de reprise: dead water under the pump intake
            hd = self.ix.v("CAT.BR.h_dead")
            x0 = self.cell_x(0)
            self.box(
                "dead_water",
                "dead_water",
                "water",
                (x0, e, 0),
                (x0 + self.a, Ly - e, hd),
                ["CAT.BR.h_dead"],
                material="water_dark",
            )

    def _face_bars(
        self,
        wall: str,
        face: str,
        pid: str,
        o: Vec,
        length_vec: Vec,
        height: float,
        sources: list[str],
    ) -> None:
        """Vertical (V) and horizontal (H) bars of one face of a wall."""
        for d in ("V", "H"):
            sid = f"M12.RECT.{wall}.{d}_{face}.As_prov"
            bs = self.bar_set(sid)
            if bs is None:
                continue
            s, phi = bs
            up: Vec = (0, 0, height)
            along, across = (up, length_vec) if d == "V" else (length_vec, up)
            width = sum(c * c for c in across) ** 0.5
            drawn = self.capped(width, s)
            kind = {"LONG": "wall_long", "SHORT": "wall_short", "PART": "partition"}[wall]
            direction = "verticales" if d == "V" else "horizontales"
            words = f"– {direction} face {'int.' if face == 'in' else 'ext.'}"
            self.add(
                f"{pid}_{d}_{face}",
                kind,
                "rebar",
                "bars",
                [sid, *sources],
                suffix=words,
                origin=o,
                along=along,
                across=across,
                spacing=drawn,
                diameter=phi,
                material="steel" if face == "in" else "steel_light",
                note=self.note_spacing(s, drawn),
            )

    def rebar(self) -> None:
        ix = self.ix
        Lx, Ly, e, H = self.Lx, self.Ly, self.e, self.H

        def cover(wall: str, face: str) -> float:
            sid = f"M12.RECT.{wall}.V_{face}.d"
            return ix.i(sid, "c") if sid in ix else 0.0

        L_in, B_in = Lx - 2 * e, Ly - 2 * e
        for face in ("in", "out"):
            c = cover("LONG", face)
            y = e - c if face == "in" else c
            src = [VC, f"M12.RECT.LONG.V_{face}.d"]
            self._face_bars("LONG", face, "wall_long_s", (e, y, 0), (L_in, 0, 0), H, src)
            c = cover("SHORT", face)
            x = e - c if face == "in" else c
            src = [VC, f"M12.RECT.SHORT.V_{face}.d"]
            self._face_bars("SHORT", face, "wall_short_w", (x, e, 0), (0, B_in, 0), H, src)
        for k in range(1, self.n):
            x0 = self.cell_x(k) - self.ep
            c = cover("PART", "in")
            src = [VC, "M12.RECT.PART.V_in.d"]
            self._face_bars("PART", "in", f"partition_{k}", (x0 + c, e, 0), (0, B_in, 0), H, src)
            self._face_bars(
                "PART", "out", f"partition_{k}", (x0 + self.ep - c, e, 0), (0, B_in, 0), H, src
            )

    def ground(self) -> None:
        ix = self.ix
        m, t = self.lay["terrain_margin_m"], self.lay["terrain_thickness_m"]
        Lx, Ly, ov = self.Lx, self.Ly, self.ov
        if "CAT.ENT.z_top" in ix:  # buried: soil on the roof and around the walls
            h_c = ix.i("CAT.ENT.z_top", "h_c")
            z_g = self.H + self.tc + h_c
            note = "remblai autour de la cuve : largeur choisie pour le dessin"
            self.box(
                "cover",
                "cover",
                "ground",
                (0, 0, self.H + self.tc),
                (Lx, Ly, z_g),
                ["CAT.ENT.z_top", VC],
                material="backfill",
            )
            w = self.lay["backfill_width_m"]
            lo, hi = (-ov - w, -ov - w, -self.tr), (Lx + ov + w, Ly + ov + w, z_g)
            for pid, a, b in (
                ("s", lo, (hi[0], -ov, z_g)),
                ("n", (lo[0], Ly + ov, lo[2]), hi),
                ("w", (lo[0], -ov, lo[2]), (-ov, Ly + ov, z_g)),
                ("e", (Lx + ov, -ov, lo[2]), (hi[0], Ly + ov, z_g)),
            ):
                self.box(
                    f"backfill_{pid}",
                    "backfill",
                    "ground",
                    a,
                    b,
                    ["CAT.ENT.z_top", VC],
                    material="backfill",
                    note=note,
                )
            if "M12.RECT.h_gw" in ix and ix.v("M12.RECT.h_gw") > 0:
                z = ix.v("M12.RECT.h_gw")
                self.box(
                    "groundwater",
                    "groundwater",
                    "ground",
                    (lo[0], lo[1], z - t),
                    (hi[0], hi[1], z),
                    ["M12.RECT.h_gw"],
                    material="water_dark",
                )
            return
        self.box(
            "terrain",
            "terrain",
            "ground",
            (-ov - m, -ov - m, -t),
            (Lx + ov + m, Ly + ov + m, 0),
            [],
            material="ground",
            note="niveau de référence z = 0 et étendue : choix du dessin",
        )

    def equipment(self) -> None:
        ix = self.ix
        if "CAT.BR.D" not in ix:
            return
        d, c = ix.v("CAT.BR.D"), ix.v("CAT.BR.c")
        x = self.cell_x(0) + self.a / 2
        y = self.Ly / 2
        top = self.H + self.tc + self.lay["pipe_stub_m"]
        self.add(
            "suction",
            "suction",
            "equipment",
            "cylinder",
            ["CAT.BR.D", "CAT.BR.c"],
            start=(x, y, c),
            end=(x, y, top),
            radius=d / 2,
            material="pipe",
            note="position en plan : milieu de la cellule 1 (choix du dessin)",
        )

    def dimensions(self) -> None:
        z = self.H + self.tc + 0.4
        self.dim((0, -0.6, z), (self.Lx, -0.6, z), VC, "Lx", key="Lx")
        self.dim((-0.6, 0, z), (-0.6, self.Ly, z), VC, "Ly", key="Ly")
        self.dim((self.Lx + 0.6, -0.6, 0), (self.Lx + 0.6, -0.6, self.H), VC, "H", key="H")
        x = self.cell_x(0) + 0.3
        self.dim((x, self.e + 0.3, 0), (x, self.e + 0.3, self.hw), "M12.RECT.V", "Hw", key="Hw")
