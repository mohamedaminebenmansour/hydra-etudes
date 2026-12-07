"""Waterproofing and durability checks of a new reservoir (spec_M12 §1.3, step N3).
PROTOTYPE, not for construction.

`run(design, hyd)` takes a finished design (design_loop.DesignResult: elevated on a shaft, on
columns, ground or semi-buried) and the M1 hydraulics (flows and DN of the four pipes), and
records under M12.DUR, section 11.8 of the note:
- 11.8.1 cover (clear cover = axis distance of rc_design.yaml - largest bar / 2 >= minimum of its
  class, check), exposure / cement content / w/c (rule);
- 11.8.2 steel stress FTP (the M5 checks, summarised, not repeated) and, as an option
  (durability.yaml crack_control.enabled, OFF by default), crack width of the wall hoop bands per
  EN 1992-1-1 7.3.4 against the EN 1992-3 7.3.1 tightness class limit (checks);
- 11.8.3 waterstop at every construction joint with its length, puddle flanges on each pipe
  (rules; lengths and counts in the result for the quantities);
- 11.8.4 roof slope (check), waterproofing area, ventilation area (check), hatch and ladders;
- 11.8.5 overflow capacity >= largest inlet flow, drain time <= hydraulics.yaml drain_hours
  (checks);
- 11.8.6 columns only: soft storey and buckling = the N1 checks of M4 (summarised, not recomputed),
  minimum bracing stiffness of every ring (check).
Pure: config from `cfgs` or config/durability.yaml (+ rc_design, materials, hydraulics). Not called
by the demo shaft study (pipeline / design loop): their results do not change.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m1_hydraulics import HydraulicsResult, PipeRow
from hydra_etudes.m2_geometry import ColumnsGeometry, Geometry, GroundGeometry
from hydra_etudes.m5_rc_design import ElementDesign, _Ctx
from hydra_etudes.m12_reservoir.columns_frame import circle_section, rect_section
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
SEC = "11.8"
S_COVER, S_CRACK, S_JOINT, S_ROOF, S_PIPES, S_COL = (f"{SEC}.{i}" for i in range(1, 7))
REF = "spec_M12 §1.3 (durability.yaml)"


# --------------------------------------------------------------------------- #
# Pure formulas (also used by the tests)
# --------------------------------------------------------------------------- #


def crack_width(sigma_s: float, phi: float, c: float, rho: float, fct: float, es: float,
                ccfg: Mapping[str, Any]) -> tuple[float, float, float]:  # fmt: skip
    """EN 1992-1-1 7.3.4: (eps_sm - eps_cm, s_r,max, w_k). Stresses in MPa, lengths in m."""
    eps = max((sigma_s - ccfg["kt"] * fct / rho * (1 + ccfg["alpha_e"] * rho)) / es,
              ccfg["eps_min_k"] * sigma_s / es)  # fmt: skip
    sr = ccfg["k3"] * c + ccfg["k1"] * ccfg["k2"] * ccfg["k4"] * phi / rho
    return eps, sr, sr * eps


def wk_limit(h_d: float, h: float, ccfg: Mapping[str, Any]) -> float | None:
    """EN 1992-3 7.3.1(111): class 0 -> fixed value; class 1 -> linear in h_D / h between the
    two table points (flat outside); classes 2, 3 -> None (no through crack, not coded)."""
    cls = ccfg["tightness_class"]
    if cls == 0:
        return float(ccfg["class_0_wk_max_m"])
    if cls != 1:
        return None
    t = ccfg["class_1_wk_m"]
    x = min(max(h_d / h, t["ratio_lo"]), t["ratio_hi"])
    return t["wk_lo"] + (t["wk_hi"] - t["wk_lo"]) * (x - t["ratio_lo"]) / (
        t["ratio_hi"] - t["ratio_lo"]
    )


def drain_time(s: float, a: float, cd: float, hw: float, h0: float, g: float) -> float:
    """Falling head through an orifice (Torricelli) from Hw to 0 above the floor, outlet h0 below
    the floor: t = 2 S (sqrt(Hw + h0) - sqrt(h0)) / (Cd A sqrt(2 g))  [s]."""
    return 2 * s * (math.sqrt(hw + h0) - math.sqrt(h0)) / (cd * a * math.sqrt(2 * g))


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #


class Joint(BaseModel):
    name: str
    count: int
    length_m: float  # total of this joint type


class PuddleFlange(BaseModel):
    role: str
    DN_mm: int
    count: int


class DurabilityResult(BaseModel):
    support_type: str
    joints: list[Joint]
    waterstop_total_m: float
    puddle_flanges: list[PuddleFlange]
    puddle_flange_count: int
    roof_waterproofing_m2: float
    ladder_inside_m: float
    ladder_outside_m: float
    vent_area_m2: float
    overflow_capacity_m3_s: float
    inlet_max_m3_s: float
    drain_time_s: float
    crack_control: bool
    all_ok: bool
    failing: list[str]


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #


def _cover_class(part: str, of_part: Mapping[str, str]) -> str:
    if part in of_part:
        return of_part[part]
    head = part.rsplit("_", 1)[0]  # bracing_1 -> bracing
    if head in of_part:
        return of_part[head]
    raise ValueError(f"durability.yaml cover_class_of_part has no class for part {part!r}")


def _cover(rec: Recorder, rc_cfg: Mapping[str, Any], dcfg: Mapping[str, Any],
           elements: Sequence[ElementDesign]) -> None:  # fmt: skip
    of_part = dcfg["cover_class_of_part"]
    by_class: dict[str, list[ElementDesign]] = {}
    for e in elements:
        by_class.setdefault(_cover_class(e.part, of_part), []).append(e)
    titles = {"water": "face eau", "other": "autres éléments", "foundation": "fondations"}
    for cls in ("water", "other", "foundation"):
        els = by_class.get(cls)
        if not els:
            continue
        big = max(els, key=lambda e: e.bars.bar_mm)
        c_nom = rec(f"DUR.COVER.{cls}", S_COVER, f"Enrobage net, {titles[cls]} ({big.element})",
                    "c_nom = c - phi_max / 2",
                    {"c": rc_cfg["cover"][f"{cls}_m"], "phi_max": big.bars.bar_mm / 1000},
                    lambda c, phi_max: c - phi_max / 2, "m",
                    f"rc_design.yaml cover.{cls}_m (distance to the bar axis)",
                    note=f"plus grosse barre HA{big.bars.bar_mm} : {big.step}")  # fmt: skip
        rec.check(f"DUR.COVER.check_{cls}", S_COVER, f"Enrobage minimal, {titles[cls]}",
                  "c_nom >= c_min", c_nom, dcfg["cover_min_m"][cls], "m", "c_nom", "c_min",
                  sense=">=", reference=f"durability.yaml cover_min_m.{cls}")  # fmt: skip
    ex = dcfg["exposure"]
    rec.info("DUR.EXPO", S_COVER, "Béton des parois en contact avec l'eau (règle)",
             f"classe d'exposition {ex['class']} ; ciment >= {ex['cement_min_kg_m3']} kg/m³ ; "
             f"E/C <= {ex['wc_max']:.2f} ; "
             f"classe de résistance minimale {ex['strength_class_min']} "
             "(le calcul garde le fc28 de materials.yaml)",
             reference="EN 206 annexe F / Fascicule 74 (durability.yaml exposure)")  # fmt: skip


def _cracking(rec: Recorder, cx: _Ctx, dcfg: Mapping[str, Any], design: Any,
              steps: Sequence[CalcStep]) -> None:  # fmt: skip
    ftp = [s for s in steps if s.check is not None and s.id.startswith("M5.")
           and s.id.endswith(".check_sigma_s")]  # fmt: skip
    bad = [s.id for s in ftp if not s.ok]
    margin = min((s.check.margin_pct for s in ftp if s.check and s.check.margin_pct is not None),
                 default=None)  # fmt: skip
    rec.info("DUR.FTP", S_CRACK,
             f"Contrainte de l'acier ({cx.cracking}) des éléments en contact avec l'eau",
             f"{len(ftp)} vérifications en M5 (*.check_sigma_s) : "
             + (f"{len(bad)} non satisfaite(s) : {', '.join(bad)}" if bad else "toutes satisfaites")
             + (f" ; marge minimale {margin:.1f} %" if margin is not None else ""),
             reference="BAEL 91 A.4.5,34 (vérifié en M5, non répété)")  # fmt: skip
    ccfg = dcfg["crack_control"]
    if not ccfg["enabled"]:
        rec.info("DUR.CRACK", S_CRACK, "Ouverture des fissures EN 1992-3 (option)",
                 "option non activée (durability.yaml crack_control.enabled = false) : maîtrise de "
                 "la fissuration par la contrainte limite de l'acier (M5)")  # fmt: skip
        return
    geom: Geometry = design.geometry
    e = geom.e_wall_m
    c_axis = cx.rc["cover"]["water_m"]
    fct = cx.ft28 if ccfg["fct_eff"] == "ft28" else float(ccfg["fct_eff"])
    es = cx.es / 1000  # MPa
    by_step = {el.step: el for el in design.rc.elements}
    for band in design.loads.hoop.bands:
        el = by_step.get(f"M5.WALL.B{band.band}")
        if el is None:
            continue
        b = band.band
        tag = f"DUR.CRACK.B{b}"
        what = f"cerce bande {b}"
        lim = wk_limit(band.h_m, e, ccfg)
        if lim is None:
            rec.info(tag, S_CRACK, f"Ouverture des fissures, {what}",
                     f"classe d'étanchéité {ccfg['tightness_class']} : pas de fissure traversante "
                     "(zone comprimée), non calculé", reference="EN 1992-3 7.3.1")  # fmt: skip
            continue
        phi = el.bars.bar_mm / 1000
        a_s = el.bars.As_prov_m2
        sig = rec(f"{tag}.sigma_s", S_CRACK, f"Contrainte de l'acier ELS, {what}",
                  "sigma_s = T / As_prov", {"T": band.T_kn_per_m, "As_prov": a_s},
                  lambda T, As_prov: T / As_prov / 1000, "MPa",
                  "M3 hoop band, M5 bars")  # fmt: skip
        hc = rec(f"{tag}.hc_eff", S_CRACK, f"Hauteur du béton tendu efficace par face, {what}",
                 "hc = min(k * c, e / 2)", {"k": ccfg["hc_eff_k"], "c": c_axis, "e": e},
                 lambda k, c, e: min(k * c, e / 2), "m", "EN 1992-1-1 7.3.2(3)")  # fmt: skip
        rho = rec(f"{tag}.rho", S_CRACK, f"Pourcentage d'acier efficace, {what}",
                  "rho = As_prov / (n * hc)", {"As_prov": a_s, "n": el.bars.layers, "hc": hc},
                  lambda As_prov, n, hc: As_prov / (n * hc), "-",
                  "EN 1992-1-1 7.3.4(2)")  # fmt: skip
        c_cl = c_axis - phi / 2
        # both values from crack_width (one formula); the step shows the symbols of EN 1992-1-1
        eps = rec(f"{tag}.eps", S_CRACK, f"Allongement moyen relatif acier - béton, {what}",
                  "eps = max((sigma_s - kt * fct / rho * (1 + alpha_e * rho)) / Es, "
                  "k * sigma_s / Es)",
                  {"sigma_s": sig, "kt": ccfg["kt"], "fct": fct, "rho": rho,
                   "alpha_e": ccfg["alpha_e"], "Es": es, "k": ccfg["eps_min_k"]},
                  lambda sigma_s, rho, fct, Es, **_: crack_width(
                      sigma_s, 0.0, 0.0, rho, fct, Es, ccfg)[0], "-",
                  "EN 1992-1-1 7.3.4(2)", note=f"fct = {ccfg['fct_eff']}")  # fmt: skip
        sr = rec(f"{tag}.sr_max", S_CRACK, f"Espacement maximal des fissures, {what}",
                 "sr = k3 * c + k1 * k2 * k4 * phi / rho",
                 {"k3": ccfg["k3"], "c": c_cl, "k1": ccfg["k1"], "k2": ccfg["k2"],
                  "k4": ccfg["k4"], "phi": phi, "rho": rho},
                 lambda c, phi, rho, **_: crack_width(0.0, phi, c, rho, fct, es, ccfg)[1], "m",
                 "EN 1992-1-1 7.3.4(3)", note="c = enrobage net des barres")  # fmt: skip
        wk = rec(f"{tag}.wk", S_CRACK, f"Ouverture des fissures, {what}", "wk = sr * eps",
                 {"sr": sr, "eps": eps}, lambda sr, eps: sr * eps, "m",
                 "EN 1992-1-1 7.3.4(1)")  # fmt: skip
        lim = rec(f"{tag}.wk_lim", S_CRACK,
                  f"Ouverture limite (classe {ccfg['tightness_class']}), {what}",
                  "wk_lim = f(h_D / e)", {"h_D": band.h_m, "e": e},
                  lambda h_D, e: wk_limit(h_D, e, ccfg), "m", "EN 1992-3 7.3.1(111)",
                  note="h_D = hauteur d'eau au bas de la bande")  # fmt: skip
        rec.check(f"{tag}.check", S_CRACK, f"Ouverture des fissures, {what}", "wk <= wk_lim",
                  wk, lim, "m", "wk", "wk_lim", reference="EN 1992-3 7.3.1")  # fmt: skip


def _joints(rec: Recorder, geom: Geometry, dcfg: Mapping[str, Any], pipes: Mapping[str, PipeRow],
            n_cells: int) -> tuple[list[Joint], list[PuddleFlange]]:  # fmt: skip
    ws = dcfg["waterstop"]
    ground = isinstance(geom, GroundGeometry)
    circ = rec("DUR.JOINT.L_ring", S_JOINT, "Longueur d'un joint circulaire du voile (axe)",
               "L = pi * (D + e)", {"D": geom.D_m, "e": geom.e_wall_m},
               lambda D, e: PI * (D + e), "m")  # fmt: skip
    n_lift = rec("DUR.JOINT.n_lift", S_JOINT, "Joints horizontaux de reprise du voile (levées)",
                 "n = ceil(Hp / h_lev) - 1", {"Hp": geom.Hp_m, "h_lev": ws["lift_height_m"]},
                 lambda Hp, h_lev: max(math.ceil(Hp / h_lev - 1e-9) - 1, 0), "-",
                 "durability.yaml waterstop.lift_height_m")  # fmt: skip
    rows = [("voile – radier" if ground else "voile – dalle de fond", 1, circ)]
    if n_lift:
        rows.append(("reprises du voile", int(n_lift), n_lift * circ))
    if ws["wall_roof_joint"]:
        rows.append(("voile – toiture", 1, circ))
    if n_cells == 2:  # partition along a diameter: on the raft and against the wall (both ends)
        rows.append(("cloison – radier", 1, geom.D_m))
        rows.append(("cloison – voile", 2, 2 * geom.Hp_m))
    joints: list[Joint] = []
    for i, (name, count, length) in enumerate(rows, 1):
        rec.info(f"DUR.JOINT.J{i}", S_JOINT, f"Joint waterstop : {name}",
                 f"{count} joint(s), longueur {length:.2f} m, {ws['type']}",
                 reference="spec_M12 §1.3 (durability.yaml waterstop)")  # fmt: skip
        joints.append(Joint(name=name, count=count, length_m=length))
    rec("DUR.JOINT.L_total", S_JOINT, "Longueur totale de waterstop (métré)", "L = sum(L_i)",
        {f"L_{i}": j.length_m for i, j in enumerate(joints, 1)},
        lambda **v: sum(v.values()), "m")  # fmt: skip
    pf = dcfg["puddle_flanges"]
    k = n_cells if pf["per_cell"] else 1
    flanges = [PuddleFlange(role=r, DN_mm=pipes[r].DN_mm, count=k) for r in pf["roles"]]
    for f in flanges:
        rec.info(f"DUR.PIPE.{f.role}", S_JOINT,
                 f"Traversée de paroi à collerette, {pf['labels'][f.role]} DN {f.DN_mm}",
                 f"{f.count} manchon(s) à collerette d'étanchéité scellé(s) au coulage, "
                 f"DN {f.DN_mm}",
                 reference="spec_M12 §1.3 (DN de M1)")  # fmt: skip
    rec("DUR.PIPE.count", S_JOINT, "Nombre de manchons à collerette (métré)", "n = n_roles * k",
        {"n_roles": len(flanges), "k": k}, lambda n_roles, k: n_roles * k, "-",
        note="k = nombre de cuves si chaque cuve a ses conduites")  # fmt: skip
    return joints, flanges


def _roof_access(
    rec: Recorder, geom: Geometry, dcfg: Mapping[str, Any]
) -> tuple[float, float, float]:
    rcfg = dcfg["roof"]
    roof = geom.element("roof")
    if geom.roof_type == "dome":
        slope = rec("DUR.ROOF.slope", S_ROOF, "Pente moyenne de la coupole", "i = f_d / R_int",
                    {"f_d": roof.dims["f_d"], "R_int": geom.R_int_m},
                    lambda f_d, R_int: f_d / R_int, "m/m", "M2 dome rise")  # fmt: skip
    else:
        slope = rec("DUR.ROOF.slope", S_ROOF, "Pente de la forme de pente (toiture plate)",
                    "i = i_forme", {"i_forme": rcfg["flat_slope"]}, lambda i_forme: i_forme,
                    "m/m", "durability.yaml roof.flat_slope")  # fmt: skip
    rec.check("DUR.ROOF.check_slope", S_ROOF, "Pente de la toiture (pas d'eau stagnante)",
              "i >= i_min", slope, rcfg["min_slope"], "m/m", "i", "i_min", sense=">=",
              reference="durability.yaml roof.min_slope")  # fmt: skip
    area = rec("DUR.ROOF.A_etanch", S_ROOF, "Surface d'étanchéité de la toiture (métré)",
               "A = A_roof", {"A_roof": roof.area_m2}, lambda A_roof: A_roof, "m2",
               "M2 roof element area")  # fmt: skip
    acc = dcfg["access"]
    rec.info("DUR.ACCESS.hatch", S_ROOF, "Trappe d'accès (règle)", acc["hatch"])
    rec.info("DUR.ACCESS.ladder", S_ROOF, "Échelles (règle)", acc["ladder"])
    ring = geom.element("top_ring_beam")
    l_in = rec("DUR.ACCESS.L_in", S_ROOF, "Longueur de l'échelle intérieure (métré)",
               "L_in = z_toit - z_fond", {"z_toit": ring.z_top_m, "z_fond": geom.z_floor_m},
               lambda z_toit, z_fond: z_toit - z_fond, "m", "M2 levels")  # fmt: skip
    l_out = rec("DUR.ACCESS.L_out", S_ROOF, "Longueur de l'échelle d'accès depuis le sol (métré)",
                "L_out = max(z_toit, 0)", {"z_toit": ring.z_top_m},
                lambda z_toit: max(z_toit, 0.0), "m", "M2 levels (z = 0 au sol)")  # fmt: skip
    return area, l_in, l_out


def _pipes(rec: Recorder, geom: Geometry, dcfg: Mapping[str, Any], hcfg: Mapping[str, Any],
           pipes: Mapping[str, PipeRow],
           n_cells: int) -> tuple[float, float, float, float]:  # fmt: skip
    g = hcfg["g_m_s2"]
    ov = dcfg["overflow"]
    q_in = rec("DUR.OVER.Q_in", S_PIPES, "Débit d'arrivée maximal", "Q_in = k * Q_arrivee",
               {"k": ov["inlet_peak_factor"], "Q_arrivee": pipes["inlet"].Q_m3_s},
               lambda k, Q_arrivee: k * Q_arrivee, "m3/s",
               "M1 inlet flow x durability.yaml overflow.inlet_peak_factor")  # fmt: skip
    h_ov = rec("DUR.OVER.h", S_PIPES, "Charge sur l'entonnoir du trop-plein", "h = f - a",
               {"f": geom.freeboard_m, "a": ov["air_gap_m"]}, lambda f, a: f - a, "m",
               "M2 freeboard - durability.yaml overflow.air_gap_m")  # fmt: skip
    d_ov = pipes["overflow"].D_int_m
    dn_ov = pipes["overflow"].DN_mm
    q_or = rec("DUR.OVER.Q_orifice", S_PIPES, f"Débit du trop-plein DN {dn_ov}, orifice",
               "Q_o = Cd * pi * D^2 / 4 * sqrt(2 * g * h)",
               {"Cd": ov["cd"], "D": d_ov, "g": g, "h": h_ov},
               lambda Cd, D, g, h: Cd * PI * D**2 / 4 * math.sqrt(2 * g * h), "m3/s",
               "orifice (Torricelli)")  # fmt: skip
    q_wr = rec("DUR.OVER.Q_weir", S_PIPES, f"Débit du trop-plein DN {dn_ov}, déversoir",
               "Q_d = C * pi * D * h^1.5", {"C": ov["weir_c"], "D": d_ov, "h": h_ov},
               lambda C, D, h: C * PI * D * h**1.5, "m3/s",
               "déversoir circulaire (Francis)")  # fmt: skip
    q_cap = rec("DUR.OVER.Q_cap", S_PIPES, "Capacité du trop-plein", "Q_cap = min(Q_o, Q_d)",
                {"Q_o": q_or, "Q_d": q_wr}, lambda Q_o, Q_d: min(Q_o, Q_d), "m3/s")  # fmt: skip
    rec.check("DUR.OVER.check", S_PIPES, "Capacité du trop-plein >= débit d'arrivée maximal",
              "Q_cap >= Q_in", q_cap, q_in, "m3/s", "Q_cap", "Q_in", sense=">=")  # fmt: skip
    dr = dcfg["drain"]
    elevated = not isinstance(geom, GroundGeometry)
    h0 = rec("DUR.DRAIN.h0", S_PIPES, "Chute sous le fond de cuve jusqu'à la sortie de vidange",
             "h0 = H" if elevated else "h0 = h_sortie",
             {"H": geom.tower_height_m} if elevated else {"h_sortie": dr["outlet_drop_ground_m"]},
             (lambda H: H) if elevated else (lambda h_sortie: h_sortie), "m",
             "M2 tower height (sortie au sol)" if elevated
             else "durability.yaml drain.outlet_drop_ground_m")  # fmt: skip
    a_dr = PI * pipes["drain"].D_int_m ** 2 / 4
    s_cell = rec("DUR.DRAIN.S", S_PIPES, "Surface d'eau d'une cuve", "S = pi * D^2 / 4 / n",
                 {"D": geom.D_m, "n": n_cells}, lambda D, n: PI * D**2 / 4 / n, "m2")  # fmt: skip
    t = rec("DUR.DRAIN.t", S_PIPES, f"Durée de vidange (DN {pipes['drain'].DN_mm})",
            "t = 2 * S * (sqrt(Hw + h0) - sqrt(h0)) / (Cd * A * sqrt(2 * g))",
            {"S": s_cell, "Hw": geom.Hw_m, "h0": h0, "Cd": dr["cd"], "A": a_dr, "g": g},
            lambda S, Hw, h0, Cd, A, g: drain_time(S, A, Cd, Hw, h0, g), "s",
            "vidange à charge variable (Torricelli)", note="A = pi D_int^2 / 4 (M1)")  # fmt: skip
    rec.check("DUR.DRAIN.check", S_PIPES, "Durée de vidange", "t <= N_d * 3600", t,
              hcfg["drain_hours"] * 3600, "s", "t", "N_d * 3600",
              reference="hydraulics.yaml drain_hours")  # fmt: skip
    q0 = rec("DUR.DRAIN.Q0", S_PIPES, "Débit de vidange en début de vidange (cuve pleine)",
             "Q0 = Cd * A * sqrt(2 * g * (Hw + h0))",
             {"Cd": dr["cd"], "A": a_dr, "g": g, "Hw": geom.Hw_m, "h0": h0},
             lambda Cd, A, g, Hw, h0: Cd * A * math.sqrt(2 * g * (Hw + h0)), "m3/s")  # fmt: skip
    return q_cap, q_in, t, q0


def _ventilation(rec: Recorder, dcfg: Mapping[str, Any], pipes: Mapping[str, PipeRow],
                 q0: float) -> float:  # fmt: skip
    v = dcfg["ventilation"]
    q_air = rec("DUR.VENT.Q_air", S_ROOF, "Débit d'air à faire passer (plus grand débit d'eau)",
                "Q_air = max(Q_arrivee, Q_distrib, Q0)",
                {"Q_arrivee": pipes["inlet"].Q_m3_s, "Q_distrib": pipes["outlet"].Q_m3_s, "Q0": q0},
                lambda Q_arrivee, Q_distrib, Q0: max(Q_arrivee, Q_distrib, Q0), "m3/s",
                note="Q0 = vidange cuve pleine (11.8.5)")  # fmt: skip
    a_req = rec("DUR.VENT.A_req", S_ROOF, "Section de ventilation nécessaire",
                "A_req = Q_air / v_air",
                {"Q_air": q_air, "v_air": v["air_velocity_max_m_s"]},
                lambda Q_air, v_air: Q_air / v_air, "m2",
                "durability.yaml ventilation.air_velocity_max_m_s")  # fmt: skip
    a_prov = rec("DUR.VENT.A_prov", S_ROOF, "Section de ventilation prévue", "A = n * pi * d^2 / 4",
                 {"n": v["n_vents"], "d": v["vent_d_m"]}, lambda n, d: n * PI * d**2 / 4, "m2",
                 "durability.yaml ventilation")  # fmt: skip
    rec.check("DUR.VENT.check", S_ROOF, "Ventilation de la cuve (pas de dépression à la vidange)",
              "A >= A_req", a_prov, a_req, "m2", "A", "A_req", sense=">=")  # fmt: skip
    return a_prov


def _columns(rec: Recorder, geom: ColumnsGeometry, st: Any, dcfg: Mapping[str, Any],
             steps: Sequence[CalcStep]) -> None:  # fmt: skip
    """Soft storey and buckling: the N1 checks of M4 (summarised); bracing stiffness: new check."""
    by_id = {s.id: s for s in steps}
    soft = by_id.get("M4.COL.check_soft_storey")
    panels = st.panels
    if soft is not None and soft.check is not None:
        rec("DUR.COL.K_ratio", S_COL,
            "Régularité de la palée : raideur du panneau inférieur / panneau 1",
            "r = K_0 / K_1", {"K_0": panels[0].K_kn_m, "K_1": panels[1].K_kn_m},
            lambda K_0, K_1: K_0 / K_1, "-", "M4 (N1, non recalculé)",
            note=f"pas de niveau souple : M4.COL.check_soft_storey "
                 f"{'satisfaite' if soft.ok else 'NON satisfaite'}")  # fmt: skip
    else:
        rec.info("DUR.COL.K_ratio", S_COL, "Régularité de la palée",
                 "un seul panneau (pas de ceinture) : pas de niveau souple possible")  # fmt: skip
    lam = [s for s in steps if s.check is not None and s.id.startswith("M4.COL.check_lambda_")]
    bad = [s.id for s in lam if not s.ok]
    rec.info("DUR.COL.buckling", S_COL, "Flambement des poteaux (M4, N1)",
             f"élancement maximal {max(p.slenderness for p in panels):.1f} ; "
             f"{len(lam)} vérifications "
             + (f"dont {len(bad)} non satisfaite(s) : {', '.join(bad)}" if bad
                else "toutes satisfaites"),
             reference="BAEL A.8.4 (vérifié en M4, non répété)")  # fmt: skip
    i_c = circle_section(geom.column_d_m)["Iz"]
    brace = rect_section(geom.brace_b_m, geom.brace_h_m)["Iz"]
    spans = {b.group: b.length_m for b in st.beam_envelopes}
    for j in range(1, len(geom.bracing_z_m) + 1):
        l_b = spans.get(f"brace_{j}")
        if l_b is None:
            continue
        l_c = min(panels[j - 1].l0_m, panels[j].l0_m)
        ratio = rec(f"DUR.COL.brace_{j}", S_COL, f"Raideur relative de la ceinture {j}",
                    "r = (I_b / L_b) / (I_c / l_c)",
                    {"I_b": brace, "L_b": l_b, "I_c": i_c, "l_c": l_c},
                    lambda I_b, L_b, I_c, l_c: (I_b / L_b) / (I_c / l_c), "-",
                    "columns_frame sections, M4 spans and panels",
                    note="l_c = plus court des deux panneaux voisins")  # fmt: skip
        rec.check(f"DUR.COL.check_brace_{j}", S_COL, f"Raideur minimale de la ceinture {j}",
                  "r >= r_min", ratio, dcfg["bracing_stiffness_ratio_min"], "-", "r", "r_min",
                  sense=">=", reference="durability.yaml bracing_stiffness_ratio_min")  # fmt: skip


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def run(
    design: Any,
    hyd: HydraulicsResult,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[DurabilityResult, list[CalcStep]]:
    """Durability of a finished design (design_loop.DesignResult) with its M1 pipes."""
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    dcfg, hcfg = cfg("durability"), cfg("hydraulics")
    cx = _Ctx(cfgs)
    geom: Geometry = design.geometry
    n_cells = geom.n_cells if isinstance(geom, GroundGeometry) else 1
    pipes = {p.role: p for p in hyd.pipes}
    rec = Recorder("M12", REF)
    _cover(rec, cx.rc, dcfg, [*design.rc.elements, *design.foundation.steel])
    _cracking(rec, cx, dcfg, design, design.steps)
    joints, flanges = _joints(rec, geom, dcfg, pipes, n_cells)
    area, l_in, l_out = _roof_access(rec, geom, dcfg)
    q_cap, q_in, t_dr, q0 = _pipes(rec, geom, dcfg, hcfg, pipes, n_cells)
    a_vent = _ventilation(rec, dcfg, pipes, q0)
    if isinstance(geom, ColumnsGeometry):
        _columns(rec, geom, design.structure, dcfg, design.steps)
    failing = [s.id for s in rec.steps if s.check is not None and not s.ok]
    result = DurabilityResult(
        support_type=geom.support_type,
        joints=joints,
        waterstop_total_m=sum(j.length_m for j in joints),
        puddle_flanges=flanges,
        puddle_flange_count=sum(f.count for f in flanges),
        roof_waterproofing_m2=area,
        ladder_inside_m=l_in,
        ladder_outside_m=l_out,
        vent_area_m2=a_vent,
        overflow_capacity_m3_s=q_cap,
        inlet_max_m3_s=q_in,
        drain_time_s=t_dr,
        crack_control=bool(dcfg["crack_control"]["enabled"]),
        all_ok=not failing,
        failing=failing,
    )
    return result, rec.steps
