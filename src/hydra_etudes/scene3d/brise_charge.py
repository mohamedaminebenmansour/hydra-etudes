"""Scene of a brise-charge chamber (catalogue type brise_charge).

Sizes come from `CAT.BC.CONC` (inner side a, wall e, raft e_r, roof e_d, height H), `CAT.BC.V_a`
(water depth Hw), `CAT.BC.D` (inlet and outlet) and `CAT.BC.Q_o` (overflow D_o). Where the pipes
cross the walls is a drawing choice (written in the part note). Origin: inner corner, raft top.
"""

from __future__ import annotations

from hydra_etudes.m12_reservoir.scene.model import Vec

from .base import Builder, register_builder

CONC = "CAT.BC.CONC"


@register_builder
class BriseChargeBuilder(Builder):
    key = "brise_charge"

    def draw(self) -> None:
        g = self.ix.step(CONC).inputs
        a, e, er, ed, H = (float(g[k]) for k in ("a", "e", "e_r", "e_d", "H"))
        hw = self.ix.i("CAT.BC.V_a", "Hw")
        conc = [self.qty("Béton (ouvrage)", CONC)]

        def box(
            pid: str,
            kind: str,
            group: str,
            lo: Vec,
            hi: Vec,
            src: list[str],
            material: str = "concrete",
            suffix: str = "",
            **kw,
        ) -> None:
            self.add(
                pid,
                kind,
                group,
                "box",
                src,
                suffix=suffix,
                material=material,
                min=lo,
                size=(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]),
                **kw,
            )

        box("raft", "raft", "structure", (-e, -e, -er), (a + e, a + e, 0), [CONC])
        box(
            "chamber",
            "chamber",
            "structure",
            (-e, -e, 0),
            (0, a + e, H),
            [CONC, "CAT.BC.a"],
            suffix="– voile ouest",
            quantities=conc,
        )
        box(
            "wall_e",
            "chamber",
            "structure",
            (a, -e, 0),
            (a + e, a + e, H),
            [CONC],
            suffix="– voile est",
        )
        box("wall_s", "chamber", "structure", (0, -e, 0), (a, 0, H), [CONC], suffix="– voile sud")
        box(
            "wall_n",
            "chamber",
            "structure",
            (0, a, 0),
            (a, a + e, H),
            [CONC],
            suffix="– voile nord",
        )
        box(
            "roof",
            "roof",
            "structure",
            (-e, -e, H),
            (a + e, a + e, H + ed),
            [CONC],
            material="roof",
        )
        box(
            "water",
            "water",
            "water",
            (0, 0, 0),
            (a, a, hw),
            ["CAT.BC.V_a", "CAT.BC.a"],
            material="water",
            quantities=[self.qty("Volume", "CAT.BC.V_a")],
        )
        d = self.ix.v("CAT.BC.D")
        stub = self.lay["pipe_stub_m"]
        note = "traversée du voile : position choisie pour le dessin"
        z_in = (hw + H) / 2
        self.add(
            "inlet",
            "inlet",
            "equipment",
            "cylinder",
            ["CAT.BC.D"],
            start=(-e - stub, a / 2, z_in),
            end=(a / 3, a / 2, z_in),
            radius=d / 2,
            material="pipe",
            note=note,
        )
        self.add(
            "outlet",
            "outlet",
            "equipment",
            "cylinder",
            ["CAT.BC.D"],
            start=(2 * a / 3, a / 2, d),
            end=(a + e + stub, a / 2, d),
            radius=d / 2,
            material="pipe",
            note=note,
        )
        if "CAT.BC.Q_o" in self.ix:
            d_o = self.ix.i("CAT.BC.Q_o", "D_o")
            self.add(
                "overflow",
                "overflow",
                "equipment",
                "cylinder",
                ["CAT.BC.Q_o", "CAT.BC.V_a"],
                start=(a / 2, 3 * a / 4, -er),
                end=(a / 2, 3 * a / 4, hw),
                radius=d_o / 2,
                material="fitting",
                note="crête du trop-plein au niveau maximal ; " + note,
            )
        m, t = self.lay["terrain_margin_m"], self.lay["terrain_thickness_m"]
        box(
            "terrain",
            "terrain",
            "ground",
            (-e - m, -e - m, -t),
            (a + e + m, a + e + m, 0),
            [],
            material="ground",
            note="niveau de référence z = 0 et étendue : choix du dessin",
        )
        self.dim((0, -e - 0.4, H + ed + 0.3), (a, -e - 0.4, H + ed + 0.3), "CAT.BC.a", "a")
        self.dim((a + e + 0.4, 0, 0), (a + e + 0.4, 0, hw), "CAT.BC.V_a", "Hw", key="Hw")
        self.dim((-e - 0.4, -e - 0.4, 0), (-e - 0.4, -e - 0.4, H), CONC, "H", key="H")
