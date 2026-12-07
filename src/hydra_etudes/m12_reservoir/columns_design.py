"""M5 of a columns support (spec_M12 §1.1): RC design of the columns and of the beams.

Called by m5_rc_design.run in place of the shaft design; steps under M5 (note 9.5.5 columns,
9.5.6 beams). Reuses the M5 pieces: `_Annulus` (fibre section, BAEL pivots) as a solid circle
with one ring of bars, `_rect_bending` (1 m strip, scaled by the beam width b: M / b -> As per
metre -> x b), `_tau`.

Columns: circular, N + biaxial M taken as the resultant sqrt(My^2 + Mz^2) (exact for a circle
with bars all round). Design pairs (N, M) of M4 (per combination and panel: largest M, smallest
and largest N); BAEL A.4.3,5 eccentricities added for N > 0: M_Ed = M + N (e_a + e_2),
e_a = max(2 cm, l0 / 250), e_2 = 3 lf^2 (2 + alpha phi) / (10^4 h). ACC with the accidental
strengths. Minimum / maximum steel BAEL A.8.1,21; ELS N / A + M / W <= sigma_bc; shear
tau = V / (D 0.9 D).
Beams (ring beam under the tank, radial beams, bracing rings): M of the envelopes of M4,
symmetric bars (moments reverse under lateral loads); Mu = max(M_ELU, M_ACC fsu / fsu_acc).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import ColumnsGeometry
from hydra_etudes.m5_rc_design import (
    Bars,
    ElementDesign,
    _Annulus,
    _Ctx,
    _rect_bending,
    _tau,
)
from hydra_etudes.trace import Recorder

PI = math.pi
SEC_COL, SEC_BEAM = "9.5.5", "9.5.6"


def choose_column_bars(As_req: float, perimeter: float, rc: Mapping[str, Any],
                       cd: Mapping[str, Any]) -> Bars:  # fmt: skip
    """Bars around a circular column: smallest diameter >= min_bar_mm with
    n = max(n_min, ceil(As / a), ceil(perimeter / s_max)) and spacing >= s_min (rc_design)."""
    s_min = rc["spacing"]["min_m"]
    n_spacing = math.ceil(perimeter / cd["max_bar_spacing_m"] - 1e-9)
    sizes = [d for d in rc["bars_mm"] if d >= cd["min_bar_mm"]]
    for dmm in sizes:
        a = PI * (dmm / 1000) ** 2 / 4
        n = max(cd["min_bars"], math.ceil(As_req / a - 1e-9), n_spacing)
        if perimeter / n >= s_min - 1e-9:
            return Bars(bar_mm=dmm, count=n, layers=1, spacing_m=perimeter / n, As_prov_m2=n * a,
                        label=f"{n} HA{dmm} (s = {100 * perimeter / n:.0f} cm)", fits=True)  # fmt: skip
    dmm = sizes[-1]
    a = PI * (dmm / 1000) ** 2 / 4
    n = max(cd["min_bars"], math.ceil(As_req / a - 1e-9), n_spacing)
    return Bars(bar_mm=dmm, count=n, layers=1, spacing_m=perimeter / n, As_prov_m2=n * a,
                label=f"{n} HA{dmm} (s = {100 * perimeter / n:.0f} cm)", fits=False)  # fmt: skip


def choose_beam_bars(As_req: float, b: float, c: float, rc: Mapping[str, Any],
                     bd: Mapping[str, Any]) -> Bars:  # fmt: skip
    """Bars of one face of a beam: smallest diameter with n = max(n_min, ceil(As / a)) bars and a
    clear spacing (b - 2c - n phi) / (n - 1) >= s_min (columns.yaml beam_design)."""
    for dmm in rc["bars_mm"]:
        a = PI * (dmm / 1000) ** 2 / 4
        n = max(bd["min_bars_per_face"], math.ceil(As_req / a - 1e-9))
        if n <= rc["ring_bars"]["max_count"] and (b - 2 * c - n * dmm / 1000) / (n - 1) >= bd[
            "min_bar_spacing_m"
        ]:
            return Bars(bar_mm=dmm, count=n, layers=1, spacing_m=None, As_prov_m2=n * a,
                        label=f"{n} HA{dmm} par face", fits=True)  # fmt: skip
    dmm = rc["bars_mm"][-1]
    a = PI * (dmm / 1000) ** 2 / 4
    n = max(bd["min_bars_per_face"], math.ceil(As_req / a - 1e-9))
    return Bars(bar_mm=dmm, count=n, layers=1, spacing_m=None, As_prov_m2=n * a,
                label=f"{n} HA{dmm} par face", fits=False)  # fmt: skip


def design(
    rec: Recorder, cx: _Ctx, geom: ColumnsGeometry, st: Any
) -> tuple[list[ElementDesign], float]:
    """Columns + beams. Returns (designs, total vertical steel of the columns [m2])."""
    cc = load_config("columns")
    cols = _columns(rec, cx, cc, geom, st)
    beams = [_beam(rec, cx, cc, geom, st, g) for g in _beam_groups(geom)]
    return [cols[0], *beams], cols[1]


# --------------------------------------------------------------------------- #
# Columns
# --------------------------------------------------------------------------- #


def _columns(rec: Recorder, cx: _Ctx, cc: Mapping[str, Any], geom: ColumnsGeometry,
             st: Any) -> tuple[ElementDesign, float]:  # fmt: skip
    cd = cc["column_design"]
    d = geom.column_d_m
    c = cx.rc["cover"]["other_m"]
    area = PI * d**2 / 4
    sc = {**cx.rc["shaft_integration"], **cd["integration"]}
    sec = _Annulus(d / 2, 0.0, c, sc, layers=1)
    as_min = rec("COL.As_min", SEC_COL, "Acier longitudinal minimal d'un poteau",
                 "As_min = max(a_p * pi * D, rho_min * pi * D^2 / 4)",
                 {"a_p": cd["min_steel_per_m_perimeter_m2"], "D": d, "rho_min": cd["min_steel_ratio"]},
                 lambda a_p, D, rho_min: max(a_p * PI * D, rho_min * PI * D**2 / 4), "m2",
                 "BAEL A.8.1,21 (columns.yaml)")  # fmt: skip
    as_max = rec("COL.As_max", SEC_COL, "Acier longitudinal maximal d'un poteau",
                 "As_max = rho_max * pi * D^2 / 4", {"rho_max": cd["max_steel_ratio"], "D": d},
                 lambda rho_max, D: rho_max * PI * D**2 / 4, "m2", "BAEL A.8.1,21")  # fmt: skip
    # BAEL A.4.3,5 eccentricities per panel
    extra: dict[int, float] = {}
    for p in st.panels:
        tag = f"P{p.panel}"
        ea = rec(f"COL.ea_{tag}", SEC_COL, f"Excentricité additionnelle, panneau {p.panel}",
                 "e_a = max(e_min, l0 / k)", {"e_min": cd["ea_min_m"], "l0": p.l0_m, "k": cd["ea_ratio"]},
                 lambda e_min, l0, k: max(e_min, l0 / k), "m", "BAEL A.4.3,5")  # fmt: skip
        e2 = rec(f"COL.e2_{tag}", SEC_COL, f"Excentricité du second ordre, panneau {p.panel}",
                 "e_2 = k * lf^2 * (2 + alpha * phi) / (c * h)",
                 {"k": cd["e2_k"], "lf": p.lf_m, "alpha": cd["e2_alpha"], "phi": cd["e2_phi"],
                  "c": cd["e2_div"], "h": d},
                 lambda k, lf, alpha, phi, c, h: k * lf**2 * (2 + alpha * phi) / (c * h), "m",
                 "BAEL A.4.3,5 (columns.yaml)", note="h = D")  # fmt: skip
        extra[p.panel] = ea + e2
    rows = [r for r in st.column_pairs if r.type in ("ELU", "ACC")]

    def m_ed(r: Any) -> float:
        return r.M_knm + max(r.N_kn, 0.0) * extra[r.panel]

    def strengths(r: Any) -> tuple[float, float]:
        return (cx.fbu_acc, cx.fsu_acc) if r.type == "ACC" else (cx.fbu, cx.fsu)

    def ok_for(As: float) -> bool:
        return all(sec.m_rd(r.N_kn, As, *strengths(r), cx.es) >= m_ed(r)
                   for r in sorted(rows, key=lambda r: -m_ed(r)))  # fmt: skip

    fits = ok_for(as_max)
    if ok_for(as_min):
        as_req = as_min
    elif not fits:
        as_req = as_max
    else:
        lo, hi = as_min, as_max
        for _ in range(16):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if ok_for(mid) else (mid, hi)
        as_req = hi

    def utilisation(r: Any) -> float:
        m_r = sec.m_rd(r.N_kn, as_req, *strengths(r), cx.es)
        return m_ed(r) / m_r if m_r > 0 else math.inf

    gov = max(rows, key=utilisation)
    fb, fs = strengths(gov)
    gtag = f"{gov.combination} {gov.case} D{gov.direction}, {gov.member}"
    med = rec("COL.M_Ed", SEC_COL, f"Moment de calcul du poteau ({gtag})",
              "M_Ed = M + N * (e_a + e_2)", {"M": gov.M_knm, "N": gov.N_kn, "e": extra[gov.panel]},
              lambda M, N, e: M + max(N, 0.0) * e, "kNm", "BAEL A.4.3,5",
              note="M = sqrt(My^2 + Mz^2) of the frame; e = e_a + e_2 of the panel")  # fmt: skip
    as_cap = rec("COL.As_req", SEC_COL, "Acier longitudinal requis d'un poteau (N + M, ELU / ACC)",
                 "As = min As with M_Rd(N_Ed) >= M_Ed", {"As_min": as_min},
                 lambda As_min: max(as_req, As_min), "m2", "BAEL 91 A.4.3 (pivots A/B/C)",
                 note=f"circular section, {sc['n_theta']} x {sc['n_r']} fibres, one ring of bars; "
                 f"{len(rows)} design pairs (N, M)")  # fmt: skip
    m_rd = rec("COL.M_Rd", SEC_COL, f"Moment résistant du poteau ({gtag})",
               "M_Rd = M_Rd(N_Ed, As)", {"N_Ed": gov.N_kn, "As": as_cap},
               lambda N_Ed, As: sec.m_rd(N_Ed, As, fb, fs, cx.es), "kNm", "BAEL 91")  # fmt: skip
    ok = rec.check("COL.check_MRd", SEC_COL, "Résistance des poteaux en flexion composée déviée",
                   "M_Ed <= M_Rd", med, m_rd, "kNm", "M_Ed", "M_Rd",
                   note="" if fits else "max steel ratio exceeded: increase the column diameter")  # fmt: skip
    perimeter = PI * (d - 2 * c)
    bars = choose_column_bars(as_cap, perimeter, cx.rc, cd)
    a_prov = rec("COL.As_prov", SEC_COL, f"Acier longitudinal d'un poteau ({bars.label})",
                 "As_prov = n * pi * phi^2 / 4", {"n": int(bars.count), "phi": bars.bar_mm / 1000},
                 lambda n, phi: n * PI * phi**2 / 4, "m2")  # fmt: skip
    ok &= rec.check("COL.check_As", SEC_COL, "Acier longitudinal des poteaux",
                    "As_prov >= As_req", a_prov, as_cap, "m2", "As_prov", "As_req", sense=">=")  # fmt: skip
    # ELS: sigma = N / A + M / W
    els = [r for r in st.column_pairs if r.type == "ELS"]
    w_el = PI * d**3 / 32
    g_els = max(els, key=lambda r: r.N_kn / area + r.M_knm / w_el)
    s_max = rec("COL.sigma_els", SEC_COL, f"Contrainte du béton, ELS ({g_els.combination} {g_els.case})",
                "sigma = N / A + M / W", {"N": g_els.N_kn, "A": area, "M": g_els.M_knm, "W": w_el},
                lambda N, A, M, W: N / A + M / W, "kPa")  # fmt: skip
    ok &= rec.check("COL.check_sigma_els", SEC_COL, "Compression du béton des poteaux, ELS",
                    "sigma <= sigma_bc_lim", s_max, cx.sigma_bc, "kPa", "sigma", "sigma_bc_lim")  # fmt: skip
    # shear: tau = V / (D * 0.9 D) (as a 1 m strip: Vu = V / D, d = 0.9 D)
    gv = max(rows, key=lambda r: r.V_kn)
    ok &= _tau(rec, cx, "COL", SEC_COL, f"poteaux ({gv.combination} {gv.case})", gv.V_kn / d,
               cd["d_ratio"] * d, "beam", note="b0 = D, d = 0.9 D (circular section)")  # fmt: skip
    # steel weight: vertical bars + hoops, all columns
    col = geom.element("columns")
    hp = cd["hoops"]
    s_t = min(hp["spacing_k_phi"] * bars.bar_mm / 1000, hp["spacing_max_m"], d + 0.10)
    a_t = PI * (hp["bar_mm"] / 1000) ** 2 / 4
    kg = rec("COL.steel_kg", SEC_COL, "Poids d'acier des poteaux (barres + cadres)",
             "W = n_c * L * (As_prov + a_t * pi * (D - 2 * c) / s_t) * rho_s",
             {"n_c": geom.n_columns, "L": col.dims["L"], "As_prov": a_prov, "a_t": a_t, "D": d,
              "c": c, "s_t": s_t, "rho_s": cx.rho_s},
             lambda n_c, L, As_prov, a_t, D, c, s_t, rho_s:
                 n_c * L * (As_prov + a_t * PI * (D - 2 * c) / s_t) * rho_s, "kg",
             note=f"hoops HA{hp['bar_mm']}, s_t = min(15 phi_l, 40 cm, D + 10 cm) (BAEL A.8.1,3)")  # fmt: skip
    design = ElementDesign(
        element=f"poteaux (x{geom.n_columns}, par poteau)",
        force=f"N = {gov.N_kn:.0f} kN, M_Ed = {med:.0f} kNm, As = {as_cap * 1e4:.1f} cm2",
        As_req_m2=as_cap, As_min_m2=as_min, bars=bars, checks_ok=ok and bars.fits and fits,
        steel_kg=kg, part="columns", step="M5.COL",
    )  # fmt: skip
    return design, as_cap * geom.n_columns


# --------------------------------------------------------------------------- #
# Beams
# --------------------------------------------------------------------------- #


def _beam_groups(geom: ColumnsGeometry) -> list[str]:
    groups = ["ring"] + (["radial"] if geom.radial_enabled else [])
    return groups + [f"brace_{j}" for j in range(1, len(geom.bracing_z_m) + 1)]


def _beam(rec: Recorder, cx: _Ctx, cc: Mapping[str, Any], geom: ColumnsGeometry, st: Any,
          group: str) -> ElementDesign:  # fmt: skip
    bd = cc["beam_design"]
    env = {e.type: e for e in st.beam_envelopes if e.group == group}
    if group == "ring":
        b, h, part, name = geom.ring_b_m, geom.ring_h_m, "bottom_ring_beam", "ceinture sous cuve"
        sigma, c = cx.sigma_s_w, cx.rc["cover"]["water_m"]  # part of the tank (water side)
        total_l = geom.n_columns * env["ELU"].length_m
    elif group == "radial":
        b, h, part, name = geom.radial_b_m, geom.radial_h_m, "radial_beams", "poutres radiales"
        sigma, c = cx.sigma_s_fp, cx.rc["cover"]["other_m"]
        total_l = geom.element(part).dims["L"]
    else:
        j = int(group.split("_")[1])
        b, h, part, name = geom.brace_b_m, geom.brace_h_m, f"bracing_{j}", f"ceinture {j}"
        sigma, c = cx.sigma_s_fp, cx.rc["cover"]["other_m"]
        total_l = geom.element(part).dims["L"]
    pid = f"BEAM.{group}"
    m_acc = env["ACC"].M_max_knm if "ACC" in env else 0.0
    mu = rec(f"{pid}.Mu", SEC_BEAM, f"{name} : moment de calcul, ELU / ACC",
             "Mu = max(M_ELU, M_ACC * fsu / fsu_acc)",
             {"M_ELU": env["ELU"].M_max_knm, "M_ACC": m_acc, "fsu": cx.fsu, "fsu_acc": cx.fsu_acc},
             lambda M_ELU, M_ACC, fsu, fsu_acc: max(M_ELU, M_ACC * fsu / fsu_acc), "kNm",
             note=f"envelope of M4 ({env['ELU'].combination}); accidental strengths through "
             "fsu / fsu_acc; torsion and axial force not designed (joints detailing)")  # fmt: skip
    mser = rec(f"{pid}.Mser", SEC_BEAM, f"{name} : moment de service, ELS", "Mser = M_ELS",
               {"M_ELS": env["ELS"].M_max_knm}, lambda M_ELS: M_ELS, "kNm")  # fmt: skip
    as_m, as_min_m, ok = _rect_bending(rec, cx, pid, SEC_BEAM, mu / b, mser / b, h, c, sigma)
    as_face = rec(f"{pid}.As_face", SEC_BEAM, f"{name} : acier requis par face",
                  "As = As_m * b", {"As_m": as_m, "b": b}, lambda As_m, b: As_m * b, "m2",
                  note="1 m strip with M / b, times b; same steel on both faces (reversal)")  # fmt: skip
    bars = choose_beam_bars(as_face, b, c, cx.rc, bd)
    a_prov = rec(f"{pid}.As_prov", SEC_BEAM, f"{name} : acier prévu par face ({bars.label})",
                 "As_prov = n * pi * phi^2 / 4", {"n": int(bars.count), "phi": bars.bar_mm / 1000},
                 lambda n, phi: n * PI * phi**2 / 4, "m2")  # fmt: skip
    ok &= rec.check(f"{pid}.check_As", SEC_BEAM, f"{name} : acier prévu", "As_prov >= As_req",
                    a_prov, as_face, "m2", "As_prov", "As_req", sense=">=")  # fmt: skip
    v_acc = env["ACC"].V_max_kn * cx.fsu / cx.fsu_acc if "ACC" in env else 0.0
    vu = max(env["ELU"].V_max_kn, v_acc)
    ok &= _tau(rec, cx, pid, SEC_BEAM, name, vu / b, h - c, "beam",
               note="Vu = max(V_ELU, V_ACC fsu / fsu_acc), per metre of width: V / b")  # fmt: skip
    kg = rec(f"{pid}.steel_kg", SEC_BEAM, f"{name} : poids d'acier (2 faces + cadres)",
             "W = (2 * As_prov + k_t * b * h) * L * rho_s",
             {"As_prov": a_prov, "k_t": bd["stirrup_ratio"], "b": b, "h": h, "L": total_l,
              "rho_s": cx.rho_s},
             lambda As_prov, k_t, b, h, L, rho_s: (2 * As_prov + k_t * b * h) * L * rho_s, "kg",
             note="ring beam under the tank: bending steel only, its hoop steel is RING.bottom")  # fmt: skip
    return ElementDesign(
        element=f"{name} (flexion entre poteaux)" if group == "ring" else name,
        force=f"Mu = {mu:.1f} kNm, Vu = {vu:.1f} kN", As_req_m2=as_face, As_min_m2=as_min_m * b,
        bars=bars, checks_ok=ok and bars.fits, steel_kg=kg, part=part, step=f"M5.{pid}",
    )  # fmt: skip
