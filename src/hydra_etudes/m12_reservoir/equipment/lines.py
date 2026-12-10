"""Equipment lines of a tank (Composite leaves + registry). PROTOTYPE, not for construction.

Each line sizes itself from the tank flows (`ChamberInput`) and lists its fittings; the valve
chamber (`chamber.py`) composes them. A new kind of line = one class with `@register_line(role)`
and its role in valve_chamber.yaml `lines`. Units: m, m3/s, s.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.m12_reservoir.durability import drain_time
from hydra_etudes.trace import Recorder

PI = math.pi
SEC = "11.10"


class ChamberInput(BaseModel):
    """Flows and levels of the tank that the chamber serves (any tank type)."""

    model_config = ConfigDict(extra="forbid")

    Q_in_m3_s: float = Field(gt=0, description="Largest inlet flow (pumping or gravity).")
    Q_out_m3_s: float = Field(gt=0, description="Peak-hour outflow to the network.")
    S_m2: float = Field(gt=0, description="Water surface of the whole tank (all cells).")
    Hw_m: float = Field(gt=0)
    freeboard_m: float = Field(gt=0)
    n_cells: int = Field(default=1, ge=1, le=2)
    V_fire_m3: float = Field(default=0.0, ge=0)
    floor_depth_m: float = Field(default=0.0, ge=0, description="Chamber floor below the ground.")
    pumped: bool | None = None


class Fitting(BaseModel):
    key: str
    label: str
    dn_mm: int
    count: int
    length_m: float = Field(description="Face-to-face length of one fitting along the line.")


class LineDesign(BaseModel):
    role: str
    cell: int | None = Field(description="Cell number (1, 2) or None for a shared line.")
    dn_mm: int
    d_int_m: float
    Q_m3_s: float
    fittings: list[Fitting]
    length_m: float = Field(description="Length of the line inside the chamber (fittings).")
    ok: bool
    step: str


class Ctx:
    """Configs and the recorder shared by the lines of one chamber."""

    def __init__(
        self, inp: ChamberInput, cfgs: Mapping[str, Mapping[str, Any]], rec: Recorder
    ) -> None:
        self.inp = inp
        self.vc, self.hyd, self.dur = cfgs["valve_chamber"], cfgs["hydraulics"], cfgs["durability"]
        self.rec = rec
        self.dn_list = self.hyd["materials"][self.vc["material"]]["dn_list"]
        self.g = self.hyd["g_m_s2"]

    def fittings(self, names: list[str], dn_mm: int) -> list[Fitting]:
        out = []
        for k in names:
            f = self.vc["fittings"][k]
            out.append(
                Fitting(
                    key=k,
                    label=f["label"],
                    dn_mm=dn_mm,
                    count=1,
                    length_m=f["a_m"] + f["b"] * dn_mm / 1000,
                )
            )
        return out


def smallest_dn(
    dn_list: list[Mapping[str, Any]], ok: Callable[[float], bool]
) -> tuple[Mapping[str, Any], bool]:
    """First DN of the catalogue (ascending) whose internal diameter passes `ok`; else the
    largest, flagged False."""
    rows = sorted(dn_list, key=lambda r: r["d_int_m"])
    for r in rows:
        if ok(r["d_int_m"]):
            return r, True
    return rows[-1], False


def velocity(q: float, d: float) -> float:
    return 4 * q / (PI * d**2)


_LINES: dict[str, type[Line]] = {}


def register_line(role: str) -> Callable[[type[Line]], type[Line]]:
    def deco(cls: type[Line]) -> type[Line]:
        cls.role = role
        _LINES[role] = cls
        return cls

    return deco


def line_class(role: str) -> type[Line]:
    if role not in _LINES:
        raise ValueError(f"Unknown equipment line {role!r}; known: {sorted(_LINES)}")
    return _LINES[role]


def line_roles() -> list[str]:
    return sorted(_LINES)


class Line:
    """Base of a line: `per_cell` lines are repeated for each cell."""

    role = ""
    per_cell = True

    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        raise NotImplementedError

    def _pressure_line(
        self, cx: Ctx, cell: int | None, q: float, title: str, names: list[str]
    ) -> LineDesign:
        """DN = smallest with V <= Vmax (hydraulics.yaml, shared criteria)."""
        dn, d, ok = self._pressure_dn(cx, cell, q, title)
        return self._finish(cx, cell, dn, d, q, cx.fittings(names, dn), ok)

    def _pressure_dn(
        self, cx: Ctx, cell: int | None, q: float, title: str
    ) -> tuple[int, float, bool]:
        rec, tag = cx.rec, self._tag(cell)
        vmax = cx.hyd["velocity_max_m_s"]
        row, fits = smallest_dn(cx.dn_list, lambda d: velocity(q, d) <= vmax)
        d = rec(
            f"{tag}.DN",
            SEC,
            f"{title} : DN {row['dn_mm']} (plus petit DN avec V <= Vmax)",
            "D_int = min DN : 4 * Q / (pi * D^2) <= Vmax",
            {"Q": q, "Vmax": vmax},
            lambda **_: float(row["d_int_m"]),
            "m",
            f"hydraulics.yaml materials.{cx.vc['material']}.dn_list, velocity_max_m_s",
        )
        v = rec(
            f"{tag}.V",
            SEC,
            f"{title} : vitesse",
            "V = 4 * Q / (pi * D^2)",
            {"Q": q, "D": d},
            lambda Q, D: velocity(Q, D),
            "m/s",
        )
        ok = rec.check(
            f"{tag}.check_V",
            SEC,
            f"{title} : vitesse maximale",
            "V <= Vmax",
            v,
            vmax,
            "m/s",
            "V",
            "Vmax",
            reference="hydraulics.yaml velocity_max_m_s",
        )
        return int(row["dn_mm"]), d, ok and fits

    def _finish(
        self,
        cx: Ctx,
        cell: int | None,
        dn: int,
        d: float,
        q: float,
        fittings: list[Fitting],
        ok: bool,
        extra_m: float = 0.0,
    ) -> LineDesign:
        tag = self._tag(cell)
        lengths = {f"L_{i + 1}": f.length_m for i, f in enumerate(fittings)}
        total = cx.rec(
            f"{tag}.L",
            SEC,
            f"Longueur de la ligne {self.role} dans la chambre",
            "L = somme des longueurs face à face + droites",
            {**lengths, "L_droit": extra_m},
            lambda **v: sum(v.values()),
            "m",
            "valve_chamber.yaml fittings (DEMO, catalogue fournisseur)",
        )
        return LineDesign(
            role=self.role,
            cell=cell,
            dn_mm=dn,
            d_int_m=d,
            Q_m3_s=q,
            fittings=fittings,
            length_m=total,
            ok=ok,
            step=f"M12.{tag}",
        )

    def _tag(self, cell: int | None) -> str:
        return f"CHAMBER.{self.role.upper()}" + (f".C{cell}" if cell else "")


@register_line("inlet")
class Inlet(Line):
    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        vc = cx.vc
        pumped = vc["inlet"]["pumped"] if cx.inp.pumped is None else cx.inp.pumped
        names = list(vc["line_fittings"]["inlet"])
        if pumped:
            names += vc["line_fittings"]["inlet_pumped_extra"]
        out = self._pressure_line(cx, cell, cx.inp.Q_in_m3_s, "Arrivée", names)
        tag = self._tag(cell)
        lip = cx.inp.Hw_m
        cx.rec(
            f"{tag}.z_mouth",
            SEC,
            "Arrivée par le haut : débouché au-dessus du trop-plein",
            "z = Hw + a",
            {"Hw": lip, "a": vc["inlet"]["air_gap_m"]},
            lambda Hw, a: Hw + a,
            "m",
            "valve_chamber.yaml inlet.air_gap_m (22S803 note 9: >= 0.15 m)",
        )
        ok = cx.rec.check(
            f"{tag}.check_mouth",
            SEC,
            "Débouché de l'arrivée sous la couverture",
            "Hw + a <= Hw + f",
            lip + vc["inlet"]["air_gap_m"],
            lip + cx.inp.freeboard_m,
            "m",
            "z",
            "Hw + f",
        )
        return out.model_copy(update={"ok": out.ok and ok})


@register_line("outlet")
class Outlet(Line):
    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        vc = cx.vc
        dn, d, ok = self._pressure_dn(cx, cell, cx.inp.Q_out_m3_s, "Départ distribution")
        tag = self._tag(cell)
        st = vc["flow_meter_straight"]
        straight = cx.rec(
            f"{tag}.L_straight",
            SEC,
            "Longueurs droites du compteur",
            "L = (n_amont + n_aval) * D",
            {"n_amont": st["upstream_dn"], "n_aval": st["downstream_dn"], "D": dn / 1000},
            lambda n_amont, n_aval, D: (n_amont + n_aval) * D,
            "m",
            "valve_chamber.yaml flow_meter_straight (type de compteur)",
        )
        cx.rec.info(
            f"{tag}.strainer",
            SEC,
            "Crépine du départ",
            f"crépine à {vc['outlet']['strainer_above_floor_m']:.2f} m au-dessus du radier "
            "(dépôts gardés dans la cuve)",
            "valve_chamber.yaml outlet",
        )
        if cx.inp.V_fire_m3 > 0:
            z_f = cx.rec(
                f"{tag}.z_fire",
                SEC,
                "Niveau de la réserve incendie (protection)",
                "z = V_inc / S",
                {"V_inc": cx.inp.V_fire_m3, "S": cx.inp.S_m2},
                lambda V_inc, S: V_inc / S,
                "m",
            )
            how = (
                "siphon à évent au niveau de la réserve incendie"
                if vc["outlet"]["fire_reserve"] == "siphon"
                else "deux prises, vanne incendie plombée"
            )
            cx.rec.info(
                f"{tag}.fire",
                SEC,
                "Protection de la réserve incendie",
                f"{how} (z = {z_f:.2f} m)",
                "valve_chamber.yaml outlet.fire_reserve",
            )
        return self._finish(
            cx,
            cell,
            dn,
            d,
            cx.inp.Q_out_m3_s,
            cx.fittings(vc["line_fittings"]["outlet"], dn),
            ok,
            straight,
        )


@register_line("overflow")
class Overflow(Line):
    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        ov, rec, tag = cx.dur["overflow"], cx.rec, self._tag(cell)
        q_in = cx.inp.Q_in_m3_s
        h = rec(
            f"{tag}.h",
            SEC,
            "Charge sur l'entonnoir du trop-plein",
            "h = f - a",
            {"f": cx.inp.freeboard_m, "a": ov["air_gap_m"]},
            lambda f, a: f - a,
            "m",
            "durability.yaml overflow.air_gap_m",
        )

        def cap(d: float) -> float:
            q_o = ov["cd"] * PI * d**2 / 4 * math.sqrt(2 * cx.g * h)
            q_w = ov["weir_c"] * PI * d * h**1.5
            return min(q_o, q_w)

        row, fits = smallest_dn(cx.dn_list, lambda d: cap(d) >= q_in)
        d = float(row["d_int_m"])
        q_cap = rec(
            f"{tag}.Q_cap",
            SEC,
            f"Capacité du trop-plein DN {row['dn_mm']}",
            "Q_cap = min(Cd * pi * D^2 / 4 * sqrt(2 * g * h), C * pi * D * h^1.5)",
            {"Cd": ov["cd"], "D": d, "g": cx.g, "h": h, "C": ov["weir_c"]},
            lambda Cd, D, g, h, C: min(
                Cd * PI * D**2 / 4 * math.sqrt(2 * g * h), C * PI * D * h**1.5
            ),
            "m3/s",
            "orifice (Torricelli) / déversoir circulaire (Francis), durability.yaml",
        )
        ok = rec.check(
            f"{tag}.check",
            SEC,
            "Trop-plein >= débit d'arrivée maximal",
            "Q_cap >= Q_in",
            q_cap,
            q_in,
            "m3/s",
            "Q_cap",
            "Q_in",
            sense=">=",
        )
        rec.info(
            f"{tag}.rule",
            SEC,
            "Trop-plein",
            "aucune vanne ; garde d'eau ou clapet contre les animaux ; rejoint la vidange en aval "
            "de sa vanne",
            "SVGW W6 9.11",
        )
        return self._finish(
            cx,
            cell,
            int(row["dn_mm"]),
            d,
            q_in,
            cx.fittings(cx.vc["line_fittings"]["overflow"], row["dn_mm"]),
            ok and fits,
        )


@register_line("drain")
class Drain(Line):
    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        dr, rec, tag = cx.dur["drain"], cx.rec, self._tag(cell)
        s_cell = cx.inp.S_m2 / cx.inp.n_cells
        h0 = dr["outlet_drop_ground_m"]
        t_max = cx.hyd["drain_hours"] * 3600
        row, fits = smallest_dn(
            cx.dn_list,
            lambda d: drain_time(s_cell, PI * d**2 / 4, dr["cd"], cx.inp.Hw_m, h0, cx.g) <= t_max,
        )
        d = float(row["d_int_m"])
        t = rec(
            f"{tag}.t",
            SEC,
            f"Durée de vidange d'une cuve (DN {row['dn_mm']})",
            "t = 2 * S * (sqrt(Hw + h0) - sqrt(h0)) / (Cd * A * sqrt(2 * g))",
            {
                "S": s_cell,
                "Hw": cx.inp.Hw_m,
                "h0": h0,
                "Cd": dr["cd"],
                "A": PI * d**2 / 4,
                "g": cx.g,
            },
            lambda S, Hw, h0, Cd, A, g: drain_time(S, A, Cd, Hw, h0, g),
            "s",
            "durability.yaml drain (Torricelli)",
        )
        ok = rec.check(
            f"{tag}.check",
            SEC,
            "Durée de vidange",
            "t <= N_d * 3600",
            t,
            t_max,
            "s",
            "t",
            "N_d * 3600",
            reference="hydraulics.yaml drain_hours",
        )
        sump = cx.vc["drain"]["sump_m"]
        rec.info(
            f"{tag}.sump",
            SEC,
            "Puisard et pente du radier",
            f"puisard {sump[0]:.2f} x {sump[1]:.2f} x {sump[2]:.2f} m, pente "
            f"{cx.vc['drain']['floor_slope'] * 100:.1f} % vers le puisard",
            "valve_chamber.yaml drain (22S803 note 5)",
        )
        return self._finish(
            cx,
            cell,
            int(row["dn_mm"]),
            d,
            s_cell * cx.inp.Hw_m / t,
            cx.fittings(cx.vc["line_fittings"]["drain"], row["dn_mm"]),
            ok and fits,
        )


@register_line("bypass")
class Bypass(Line):
    per_cell = False

    def design(self, cx: Ctx, cell: int | None) -> LineDesign:
        out = self._pressure_line(
            cx,
            None,
            cx.inp.Q_out_m3_s,
            "By-pass (arrivée -> départ)",
            cx.vc["line_fittings"]["bypass"],
        )
        cx.rec.info(
            f"{self._tag(None)}.rule",
            SEC,
            "By-pass",
            "vanne normalement fermée : alimente le réseau pendant le nettoyage",
        )
        return out
