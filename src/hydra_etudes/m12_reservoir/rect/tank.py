"""Rectangular ground / semi-buried tank, 1 or 2 cells (reservoir plan R1). PROTOTYPE, not for
construction.

`design(inp)` -> (RectTankResult, steps M12.RECT.*). Pure apart from the FEM run of each panel.

Panels (plates, plates.py): long-wall panel a = L / n_cells (held by the short walls or the
partition), short wall a = B, partition a = B; height H = Hw + freeboard (raft top to roof
underside); edge conditions from rect_tank.yaml `edges`.
Load components (one FEM run each, then combined, the plate being linear):
- W: water inside, p = gamma_w (Hw - y) (tank full, no backfill: the leak-test state);
- G: earth at rest outside, K0 = 1 - sin(phi) (Jaky), groundwater below its level (tank empty);
- Q: surcharge near the wall, p = K0 q over the buried height (variable action);
- partition: one cell full, the other empty.
Wall steel per 1 m strip, per face and per direction (vertical: My, horizontal: Mx), with the
M5 BAEL section design (`m5._rect_bending`, `m5.choose_bars`); the horizontal steel adds the
direct tension from the side reactions of the wall beside it, As_N = N / (n_faces sigma_s).
Settlement of the raft (rigid plate, equivalent circle) checked against a limit.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.m5_rc_design import ElementDesign, _Ctx, _rect_bending, choose_bars
from hydra_etudes.trace import CalcStep, Recorder

from .plates import PlateProblem, PlateResult, get_solver

PI = math.pi
SEC = "9.6"  # note section: rectangular tank
REF = "reservoir plan R1 (rect_tank.yaml)"

Face = Literal["in", "out"]
DIRS = {"V": "vertical", "H": "horizontal"}
FACES = {"in": "inner", "out": "outer"}


class RectTankInput(BaseModel):
    """Internal plan dimensions; None = rect_tank.yaml `defaults`."""

    model_config = ConfigDict(extra="forbid")

    L_m: float = Field(gt=0, description="Internal length (along the long walls), cells included.")
    B_m: float = Field(gt=0, description="Internal width.")
    Hw_m: float = Field(gt=0, description="Water depth.")
    n_cells: Literal[1, 2] = 1
    freeboard_m: float | None = None
    e_wall_m: float | None = None
    e_partition_m: float | None = None
    raft_thickness_m: float | None = None
    roof_thickness_m: float | None = None
    buried_depth_m: float | None = None
    groundwater_depth_m: float | None = None
    phi_deg: float | None = None
    surcharge_kpa: float | None = None
    ground_slope_deg: float | None = Field(
        default=None, description="Ground rising behind the walls (R8, site.py); 0 = flat."
    )

    def resolved(self, defaults: Mapping[str, Any]) -> RectTankInput:
        upd = {k: defaults[k] for k, v in self.model_dump().items() if v is None and k in defaults}
        return self.model_copy(update=upd)


class PanelForces(BaseModel):
    """Plate results of one panel kind for each load component (ELS, unfactored)."""

    panel: str
    a_m: float
    H_m: float
    count: int
    results: dict[str, PlateResult]


class RectTankResult(BaseModel):
    inp: RectTankInput
    volume_m3: float
    H_m: float
    K0: float
    panels: list[PanelForces]
    elements: list[ElementDesign]
    steel_kg: float
    concrete_m3: float
    settlement_m: float
    settlement_ok: bool
    all_ok: bool


def k0_jaky(phi_deg: float) -> float:
    """Earth pressure at rest, K0 = 1 - sin(phi) (Jaky)."""
    return 1.0 - math.sin(math.radians(phi_deg))


def earth_profile(
    k0: float, gamma_s: float, gamma_sat: float, gamma_w: float, h_e: float, h_gw: float
) -> tuple[tuple[float, float], ...]:
    """(y, p) breakpoints of earth at rest + groundwater on a wall buried over h_e, groundwater
    h_gw above the raft top (0 <= h_gw <= h_e). y from the raft top."""
    if h_e <= 0:
        return ()
    p0 = k0 * (gamma_s * (h_e - h_gw) + (gamma_sat - gamma_w) * h_gw) + gamma_w * h_gw
    pts = [(0.0, p0)]
    if 0 < h_gw < h_e:
        pts.append((h_gw, k0 * gamma_s * (h_e - h_gw)))
    pts.append((h_e, 0.0))
    return tuple(pts)


def settlement(k: float, q_kpa: float, b_eq_m: float, nu: float, e_kpa: float) -> float:
    """Rigid plate on an elastic half-space: s = k q B (1 - nu^2) / E [m]."""
    return k * q_kpa * b_eq_m * (1 - nu**2) / e_kpa


def design(
    inp: RectTankInput,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[RectTankResult, list[CalcStep]]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    rc_cfg = cfg("rect_tank")
    x = inp.resolved(rc_cfg["defaults"])
    cx = _Ctx(cfgs)
    rec = Recorder("M12", REF)
    soil = rc_cfg["soil"]
    solver = get_solver(rc_cfg["solver"], rc_cfg)

    # Geometry ----------------------------------------------------------------------------
    n = x.n_cells
    h = rec("RECT.H", SEC, "Hauteur des voiles (radier -> sous-face de la couverture)",
            "H = Hw + f", {"Hw": x.Hw_m, "f": x.freeboard_m}, lambda Hw, f: Hw + f,
            "m")  # fmt: skip
    vol = rec("RECT.V", SEC, "Volume utile", "V = (L - (n - 1) * e_p) * B * Hw",
              {"L": x.L_m, "n": n, "e_p": x.e_partition_m, "B": x.B_m, "Hw": x.Hw_m},
              lambda L, n, e_p, B, Hw: (L - (n - 1) * e_p) * B * Hw, "m3")  # fmt: skip
    a_long = rec("RECT.a_long", SEC, "Portée d'un panneau de grand voile (entre appuis)",
                 "a = (L - (n - 1) * e_p) / n", {"L": x.L_m, "n": n, "e_p": x.e_partition_m},
                 lambda L, n, e_p: (L - (n - 1) * e_p) / n, "m")  # fmt: skip

    # Soil --------------------------------------------------------------------------------
    beta = x.ground_slope_deg or 0.0
    if beta > 0:  # R8: sloping ground behind the uphill wall governs every wall (conservative)
        k0 = rec("RECT.K0", SEC, "Coefficient de poussée au repos, terrain incliné (Jaky)",
                 "K0 = (1 - sin(phi)) * (1 + sin(beta))", {"phi": x.phi_deg, "beta": beta},
                 lambda phi, beta: k0_jaky(phi) * (1 + math.sin(math.radians(beta))), "-",
                 "EN 1997-1 Annex C (C.4), beta <= phi; phi: soil report (DEMO)")  # fmt: skip
    else:
        k0 = rec("RECT.K0", SEC, "Coefficient de poussée des terres au repos (Jaky)",
                 "K0 = 1 - sin(phi)", {"phi": x.phi_deg}, lambda phi: k0_jaky(phi), "-",
                 "Jaky (1944); phi: soil report (rect_tank.yaml defaults, DEMO)")  # fmt: skip
    h_e = min(x.buried_depth_m, h)
    h_gw = 0.0
    if x.groundwater_depth_m is not None:
        h_gw = rec("RECT.h_gw", SEC, "Hauteur de nappe contre le voile (au-dessus du radier)",
                   "h_gw = min(max(H_e - d_w, 0), H_e)", {"H_e": h_e, "d_w": x.groundwater_depth_m},
                   lambda H_e, d_w: min(max(H_e - d_w, 0.0), H_e), "m")  # fmt: skip
    earth = earth_profile(k0, soil["unit_weight_kn_m3"], soil["saturated_unit_weight_kn_m3"],
                          cx.gw, h_e, h_gw)  # fmt: skip
    if earth:
        rec("RECT.p_earth", SEC, "Pression des terres (+ nappe) en pied de voile, réservoir vide",
            "p = K0 * (gamma_s * (H_e - h_gw) + (gamma_sat - gamma_w) * h_gw) + gamma_w * h_gw",
            {"K0": k0, "gamma_s": soil["unit_weight_kn_m3"], "H_e": h_e, "h_gw": h_gw,
             "gamma_sat": soil["saturated_unit_weight_kn_m3"], "gamma_w": cx.gw},
            lambda K0, gamma_s, H_e, h_gw, gamma_sat, gamma_w: (
                K0 * (gamma_s * (H_e - h_gw) + (gamma_sat - gamma_w) * h_gw) + gamma_w * h_gw),
            "kPa")  # fmt: skip
    p_q = 0.0
    if h_e > 0:
        p_q = rec("RECT.p_Q", SEC, "Poussée de la surcharge près du voile",
                  "p_Q = K0 * q", {"K0": k0, "q": x.surcharge_kpa}, lambda K0, q: K0 * q, "kPa",
                  "rect_tank.yaml defaults surcharge_kpa (DEMO)")  # fmt: skip
    water = ((0.0, cx.gw * x.Hw_m), (x.Hw_m, 0.0))
    rec("RECT.p_W", SEC, "Pression de l'eau en pied de voile", "p_W = gamma_w * Hw",
        {"gamma_w": cx.gw, "Hw": x.Hw_m}, lambda gamma_w, Hw: gamma_w * Hw, "kPa")  # fmt: skip
    loads: dict[str, tuple[tuple[float, float], ...]] = {"W": water}
    if earth:
        loads["G"] = earth
    if p_q > 0:
        loads["Q"] = ((0.0, p_q), (h_e, p_q))

    # Panels (FEM) ----------------------------------------------------------------------
    common = {
        "E_kpa": cx.m.Eij_mpa * 1000.0,
        "nu": rc_cfg["plate_nu"],
        "mesh_size_m": rc_cfg["mesh"]["size_m"],
        "min_divisions": rc_cfg["mesh"]["min_divisions"],
        "max_divisions": rc_cfg["mesh"]["max_divisions"],
    }
    ew, ep = rc_cfg["edges"]["wall"], rc_cfg["edges"]["partition"]
    kinds: list[tuple[str, float, int, float, dict[str, str], tuple[str, ...]]] = [
        ("LONG", a_long, 2 * n, x.e_wall_m, ew, tuple(loads)),
        ("SHORT", x.B_m, 2, x.e_wall_m, ew, tuple(loads)),
    ]
    if n == 2:
        kinds.append(("PART", x.B_m, 1, x.e_partition_m, ep, ("W",)))
    panels: list[PanelForces] = []
    for name, a, count, t, edges, comps in kinds:
        res: dict[str, PlateResult] = {}
        for comp in comps:
            pb = PlateProblem(a_m=a, b_m=h, t_m=t, base=edges["base"], right=edges["sides"],
                              left=edges["sides"], top=edges["top"], pressure=loads[comp],
                              **common)  # fmt: skip
            r = solver.solve(pb)
            res[comp] = r
            for key, label in (("My_base", "My pied"), ("My_span", "My travée"),
                               ("Mx_edge", "Mx bords"), ("Mx_span", "Mx travée")):  # fmt: skip
                rec(f"RECT.{name}.{comp}.{key}", SEC,
                    f"Plaque {name.lower()} ({comp}) : {label}, ELS",
                    f"{key} = FEM plaque(a, H, t, appuis)", {"a": a, "H": h, "t": t,
                                                            "appuis": pb.edges_label},
                    lambda r=r, key=key, **_: getattr(r, key), "kNm/m",
                    f"{r.solver} solver, {r.n_elements} éléments (rect_tank.yaml mesh)",
                    )  # fmt: skip
            rec(f"RECT.{name}.{comp}.R_side", SEC,
                f"Plaque {name.lower()} ({comp}) : réaction max sur les bords latéraux",
                "R = max(R_z / dy) sur les bords", {"a": a, "H": h},
                lambda r=r, **_: r.side_reaction_max, "kN/m")  # fmt: skip
        panels.append(PanelForces(panel=name, a_m=a, H_m=h, count=count, results=res))
    by = {p.panel: p for p in panels}

    # Design per panel, direction and face -----------------------------------------------
    def demand(p: PanelForces, direction: str, face: Face) -> tuple[float, float]:
        """(Mser, Mu) >= 0 on this face. Water loads the inner face: span tension outer,
        support tension inner; earth / surcharge the reverse; partition: both faces."""
        span_k, sup_k = ("My_span", "My_base") if direction == "V" else ("Mx_span", "Mx_edge")
        r = p.results
        cases: list[tuple[float, float]] = []
        if "W" in r:
            m_w = abs(getattr(r["W"], sup_k if face == "in" else span_k))
            if p.panel == "PART":
                m_w = max(abs(getattr(r["W"], sup_k)), abs(getattr(r["W"], span_k)))
            cases.append((m_w, cx.kWa * m_w))
        if p.panel != "PART":
            k = span_k if face == "in" else sup_k
            g = abs(getattr(r["G"], k)) if "G" in r else 0.0
            q = abs(getattr(r["Q"], k)) if "Q" in r else 0.0
            cases.append((g + q, cx.kG * g + cx.kQ * q))
        return max(c[0] for c in cases), max(c[1] for c in cases)

    neighbour = {"LONG": "SHORT", "SHORT": "LONG", "PART": None}
    faces_n = rc_cfg["tension_faces"]
    cover = cx.rc["cover"]["water_m"]
    elements: list[ElementDesign] = []
    for p in panels:
        t = x.e_partition_m if p.panel == "PART" else x.e_wall_m
        area = p.a_m * p.H_m * p.count
        nb = neighbour[p.panel]
        for direction in ("V", "H"):
            for face in ("in", "out"):
                pid = f"RECT.{p.panel}.{direction}_{face}"
                m_s, m_u = demand(p, direction, face)
                rec(f"{pid}.Mser", SEC, f"Moment de calcul {p.panel} {direction} face {face}, ELS",
                    "Mser = max des cas (eau / terres + surcharge)", {"panel": p.panel},
                    lambda m_s=m_s, **_: m_s, "kNm/m")  # fmt: skip
                rec(f"{pid}.Mu", SEC, f"Moment de calcul {p.panel} {direction} face {face}, ELU",
                    "Mu = max(k_Wa * M_W, k_G * M_G + k_Q * M_Q)", {"k_Wa": cx.kWa, "k_G": cx.kG,
                                                                    "k_Q": cx.kQ},
                    lambda m_u=m_u, **_: m_u, "kNm/m")  # fmt: skip
                as_req, as_min, ok = _rect_bending(rec, cx, pid, SEC, m_u, m_s, t, cover,
                                                   cx.sigma_s_w)  # fmt: skip
                n_ser = 0.0
                if direction == "H" and nb and nb in by and "W" in by[nb].results:
                    n_ser = by[nb].results["W"].side_reaction_max
                    as_req = rec(f"{pid}.As_N", SEC,
                                 "Acier horizontal + traction directe (réaction du voile voisin)",
                                 "As = As_M + N / (n_f * sigma_s)",
                                 {"As_M": as_req, "N": n_ser, "n_f": faces_n,
                                  "sigma_s": cx.sigma_s_w},
                                 lambda As_M, N, n_f, sigma_s: As_M + N / (n_f * sigma_s), "m2/m",
                                 "PCA Rectangular Concrete Tanks (direct tension shared by the "
                                 "faces)")  # fmt: skip
                bars = choose_bars(as_req, 1, cx.rc)
                rec(f"{pid}.As_prov", SEC, f"Acier en place ({bars.label})",
                    "As_prov = n * pi * phi^2 / 4",
                    {"n": int(bars.count), "phi": bars.bar_mm / 1000},
                    lambda n, phi: n * PI * phi**2 / 4, "m2/m")  # fmt: skip
                kg = bars.As_prov_m2 * area * cx.rho_s
                elements.append(ElementDesign(
                    element=f"rect {p.panel.lower()} {DIRS[direction]} {FACES[face]} face",
                    force=f"Mu = {m_u:.1f} kNm/m" + (f", N = {n_ser:.1f} kN/m" if n_ser else ""),
                    As_req_m2=as_req, As_min_m2=as_min, bars=bars, checks_ok=ok and bars.fits,
                    steel_kg=kg, part=p.panel.lower(), step=f"M12.{pid}"))  # fmt: skip
    steel = rec("RECT.steel", SEC, "Acier des voiles (et cloison)", "W = somme des faces",
                {f"W{i + 1}": e.steel_kg for i, e in enumerate(elements)},
                lambda **w: sum(w.values()), "kg")  # fmt: skip

    # Weights and settlement -------------------------------------------------------------
    ov = rc_cfg["defaults"].get("raft_overhang_m", 0.0)
    lx, ly = x.L_m + 2 * x.e_wall_m, x.B_m + 2 * x.e_wall_m
    v_c = rec("RECT.Vc", SEC, "Volume de béton (voiles, cloison, radier, couverture)",
              "Vc = 2 * (Lx + B) * e * H + (n - 1) * B * e_p * H"
              " + (Lx + 2 * ov) * (Ly + 2 * ov) * t_r + Lx * Ly * t_c",
              {"Lx": lx, "Ly": ly, "B": x.B_m, "e": x.e_wall_m, "H": h, "n": n,
               "e_p": x.e_partition_m, "ov": ov, "t_r": x.raft_thickness_m,
               "t_c": x.roof_thickness_m},
              lambda Lx, Ly, B, e, H, n, e_p, ov, t_r, t_c: (
                  2 * (Lx + B) * e * H + (n - 1) * B * e_p * H
                  + (Lx + 2 * ov) * (Ly + 2 * ov) * t_r + Lx * Ly * t_c), "m3")  # fmt: skip
    a_r = (lx + 2 * ov) * (ly + 2 * ov)
    q_m = rec("RECT.SETTLE.q", SEC, "Pression moyenne sous le radier (plein), ELS",
              "q = (gamma_c * Vc + gamma_w * V) / A_r",
              {"gamma_c": cx.gc, "Vc": v_c, "gamma_w": cx.gw, "V": vol, "A_r": a_r},
              lambda gamma_c, Vc, gamma_w, V, A_r: (gamma_c * Vc + gamma_w * V) / A_r,
              "kPa")  # fmt: skip
    b_eq = rec("RECT.SETTLE.B_eq", SEC, "Diamètre du cercle équivalent au radier",
               "B_eq = sqrt(4 * A_r / pi)", {"A_r": a_r}, lambda A_r: math.sqrt(4 * A_r / PI),
               "m")  # fmt: skip
    st = rc_cfg["settlement"]
    s = rec("RECT.SETTLE.s", SEC, "Tassement (plaque rigide, sol élastique)",
            "s = k * q * B_eq * (1 - nu^2) / E",
            {"k": st["k_rigid"], "q": q_m, "B_eq": b_eq, "nu": soil["nu"], "E": soil["E_kpa"]},
            lambda k, q, B_eq, nu, E: settlement(k, q, B_eq, nu, E), "m",
            "rect_tank.yaml soil / settlement (DEMO, modulus from the soil report)")  # fmt: skip
    s_ok = rec.check("RECT.SETTLE.check", SEC, "Tassement admissible", "s <= s_lim", s,
                     st["limit_m"], "m", "s", "s_lim",
                     reference="rect_tank.yaml settlement.limit_m (DEMO)")  # fmt: skip
    all_ok = s_ok and all(e.checks_ok for e in elements)
    return RectTankResult(
        inp=x, volume_m3=vol, H_m=h, K0=k0, panels=panels, elements=elements, steel_kg=steel,
        concrete_m3=v_c, settlement_m=s, settlement_ok=s_ok, all_ok=all_ok,
    ), rec.steps  # fmt: skip
