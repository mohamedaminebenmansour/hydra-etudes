"""M4 structure — shaft of the demo 100 m3 / 20 m, ag = 0.15 g, soil B.

Shaft: base z = -1.20 (raft top), top z = 19.75 (slab underside), L = 20.95 m,
A = pi (3.6^2 - 3.1^2)/4 = 2.631 m2, I = 3.711 m4, E = 32.16e6 kPa.
"""

import math

import pytest

from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes import m4_structure as m4
from hydra_etudes.config import load_config
from hydra_etudes.trace import Trace

REL = 0.01


@pytest.fixture(scope="module")
def geo():
    return m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20))[0]


@pytest.fixture(scope="module")
def loads(geo):
    return m3.run(geo, ag_g=0.15, soil_class="B")[0]


@pytest.fixture(scope="module")
def demo(geo, loads, tmp_path_factory):
    out = tmp_path_factory.mktemp("m4")
    res, steps = m4.analyze_support(geo, loads, out_dir=out)
    t = Trace()
    t.add(*steps)
    return res, t


def _row(res, name, case, x=0.0):
    return next(
        r for r in res.table if r.combination == name and r.case == case and abs(r.x_m - x) < 1e-9
    )


def test_sections(demo):
    res, _ = demo
    assert res.z_base_m == pytest.approx(-1.2) and res.z_top_m == pytest.approx(19.75)
    assert res.L_m == pytest.approx(20.95)
    assert res.A_m2 == pytest.approx(2.631, rel=REL)
    z = res.sections_z_m
    assert len(z) == 12 and z[1] - z[0] == pytest.approx(2.0) and z[-1] == pytest.approx(19.75)


def test_statics_axial(demo):
    res, _ = demo
    # base ELU1 FULL: 1.35*(845.18 + 25*2.631*20.95) + 1.35*1003.7 + 1.5*59.31 = 4445.3
    assert _row(res, "ELU1", "FULL").N_kn == pytest.approx(4445.3, rel=REL)
    # top: no shaft weight above -> 1.35*845.18 + 1.35*1003.7 + 1.5*59.31 = 2585.0
    assert _row(res, "ELU1", "FULL", x=20.95).N_kn == pytest.approx(2585.0, rel=REL)
    # N decreases linearly with height: 1.35 * 25 * 2.631 = 88.80 kN per metre
    n0, n1 = _row(res, "ELU1", "EMPTY").N_kn, _row(res, "ELU1", "EMPTY", x=2.0).N_kn
    assert n0 - n1 == pytest.approx(2 * 88.80, rel=REL)


def test_statics_base_equals_m3_combinations(demo, loads):
    res, _ = demo
    m3rows = {(c.name, c.case): c for c in loads.combinations}
    for b in res.base:
        c = m3rows[b.combination, b.case]
        assert b.N_kn == pytest.approx(c.N_shaft_base_kn, rel=1e-6)
        assert b.V_kn == pytest.approx(c.V_shaft_base_kn, rel=1e-6, abs=1e-9)
        assert b.M_knm == pytest.approx(c.M_shaft_base_knm, rel=1e-6, abs=1e-9)


def test_statics_seismic_at_top(demo, loads, geo):
    res, _ = demo
    s, td = loads.seismic, loads.takedown
    z_t = 19.75
    # impulsive moment at the shaft top: forces above it times their lever arms
    mi = s.mi_t * s.Sd_i_m_s2 * (20 + s.hi_m - z_t) + s.ms_t * s.Sd_i_m_s2 * (
        td.zg_container_m - z_t
    )
    mc = s.mc_t * s.Sd_c_m_s2 * (20 + s.hc_m - z_t)
    assert _row(res, "ACC1", "FULL", x=20.95).M_knm == pytest.approx(math.hypot(mi, mc), rel=REL)
    assert _row(res, "ACC1", "FULL", x=20.95).V_kn == pytest.approx(s.V_kn, rel=REL)


def test_statics_traced_every_section(demo, loads, geo):
    """Every section x combination x case has N, V, M CalcSteps with real inputs."""
    res, t = demo
    stat = [s for s in t.steps if s.id.startswith("M4.STAT.") and not s.id.endswith("_max")]
    assert len(stat) == 6 * 2 * 12 * 3 == 3 * len(res.table)
    # ELU2 FULL, section S01 (z = 0.80 m): M = 1.5 * sum F (z_i - 0.80), wind slices above
    w = loads.wind
    zs, f = m3.wind_slices(geo, load_config("wind"), w.delta)
    m_hand = 1.5 * sum(fi * (z - 0.8) for z, fi in zip(zs, f * w.q10_kpa, strict=True) if z > 0.8)
    s = t.get("M4.STAT.ELU2.FULL.S01.M")
    assert s.value == pytest.approx(m_hand, rel=REL)
    assert s.inputs and s.value == pytest.approx(_row(res, "ELU2", "FULL", x=2.0).M_knm)
    # N at S01, ELU1 EMPTY: 1.35 * (845.18 + 25 * 2.631 * (20.95 - 2)) + 1.5 * 59.31
    #   = 1.35 * (845.18 + 1246.4) + 89.0 = 2912.6
    assert t.get("M4.STAT.ELU1.EMPTY.S01.N").value == pytest.approx(2912.6, rel=REL)
    m_max = t.get("M4.STAT.M_max")
    assert len(m_max.inputs) == 12 and m_max.value == max(b.M_knm for b in res.base)


def test_pynite_matches_statics(demo, loads):
    """PyNite base N, V, M equal the statics within 1 % for every combination."""
    res, t = demo
    s, td = loads.seismic, loads.takedown
    assert res.fe_max_diff_pct < 1.0
    assert t.get("M4.FE.check_base").ok
    assert len(res.fe_check) == 12
    for row in res.fe_check:
        assert row.N_fe_kn == pytest.approx(row.N_statics_kn, rel=REL)
        assert row.V_fe_kn == pytest.approx(row.V_statics_kn, rel=REL, abs=1e-6)
        assert row.M_fe_knm == pytest.approx(row.M_statics_knm, rel=REL, abs=1e-6)
    # ACC1 FULL base moment by hand: forces x lever arms to the raft top (z = -1.2), SRSS
    mi = s.mi_t * s.Sd_i_m_s2 * (20 + s.hi_m + 1.2) + s.ms_t * s.Sd_i_m_s2 * (
        td.zg_container_m + 1.2
    )
    mc = s.mc_t * s.Sd_c_m_s2 * (20 + s.hc_m + 1.2)
    acc = next(r for r in res.fe_check if r.combination == "ACC1" and r.case == "FULL")
    assert acc.M_fe_knm == pytest.approx(math.hypot(mi, mc), rel=REL)
    r = next(x for x in res.reactions if x.combination == "ELU1" and x.case == "FULL")
    assert r.RY_kn == pytest.approx(4445.3, rel=REL)  # vertical reaction = N at base


def test_top_displacement_hand_calc(demo, loads, geo):
    """delta = sum over shaft wind slices F x^2 (3L - x) / (6EI)
    + (F_top L^3 / 3EI + M_top L^2 / 2EI) for the wind above the shaft top."""
    res, t = demo
    w = loads.wind
    zs, f = m3.wind_slices(geo, load_config("wind"), w.delta)
    e, i_, z_b, L = loads.periods.E_kpa, loads.periods.I_m4, -1.2, 20.95
    d = f_top = m_top = 0.0
    for z, fi in zip(zs, f * w.q10_kpa, strict=True):
        x = z - z_b
        if x >= L:
            f_top += fi
            m_top += fi * (x - L)
        else:
            d += fi * x**2 * (3 * L - x) / (6 * e * i_)
    d += f_top * L**3 / (3 * e * i_) + m_top * L**2 / (2 * e * i_)
    assert res.top_displacement_m == pytest.approx(d, rel=REL)  # ELS2 W factor = 1.0
    assert res.top_displacement_fe_m == pytest.approx(d, rel=REL)  # PyNite
    assert t.get("M4.FE.check_disp").ok
    assert res.displacement_limit_m == pytest.approx(20 / 500)  # H = tower height 20 m
    assert t.get("M4.DISP.check").ok


def test_pdelta(demo):
    res, _ = demo
    assert set(res.pdelta_amplification) == {"ELU2_FULL", "ELS2_FULL"}
    assert all(1.0 < a < 1.05 for a in res.pdelta_amplification.values())


def test_modal_periods(demo, loads):
    res, t = demo
    # Rayleigh: m = container + 33/140 shaft mass (+ water)
    # EMPTY (845.18 + 0.2357*1378.0)/10 = 117.0 t -> T = 2 pi sqrt(117.0/38948) = 0.3444 s
    assert t.get("M4.MODAL.T_rayleigh_empty").value == pytest.approx(0.3444, rel=REL)
    assert res.T_fe_dist_empty_s == pytest.approx(0.3444, rel=REL)
    assert res.T_fe_dist_full_s == pytest.approx(0.4694, rel=REL)
    assert t.get("M4.MODAL.check_rayleigh_empty").ok and t.get("M4.MODAL.check_rayleigh_full").ok
    # spec model: M3 lumped mass at the top, K = 3EI/L^3 = 38948 kN/m
    # EMPTY (845.18 + 1378.0/3)/10 = 130.45 t -> T = 2 pi sqrt(130.45/38948) = 0.3636 s
    # FULL  130.45 + 100.37 = 230.83 t        -> T = 2 pi sqrt(230.83/38948) = 0.4837 s
    assert res.T_fe_empty_s == pytest.approx(0.3636, rel=REL)
    assert res.T_fe_full_s == pytest.approx(0.4837, rel=REL)
    assert abs(res.period_diff_empty_pct) < 5.0 and abs(res.period_diff_full_pct) < 5.0
    assert t.get("M4.MODAL.check_empty").ok and t.get("M4.MODAL.check_full").ok
    # distributed shaft mass vs M3 (1/3 lumped): (0.3444 - 0.3636)/0.3636 = -5.3 %, reported
    d = t.get("M4.MODAL.diff_dist_M3_empty")
    assert d.value == pytest.approx((0.3444 - 0.3636) / 0.3636 * 100, abs=0.2)
    assert d.check is None and "distributed" in d.note


@pytest.mark.timing
def test_files_and_runtime(demo):
    res, _ = demo
    with open(res.files["nvm_diagrams"], "rb") as f:
        assert f.read(8) == b"\x89PNG\r\n\x1a\n"
    assert res.runtime_s < 3.0


def test_steps(demo):
    _, t = demo
    assert t.modules() == ["M4"]
    assert all(s.section.startswith("9.5.") for s in t.steps)
    assert t.get("M4.STAT.M_max").note == "ACC1 FULL"


def test_statics_only_checks_displacement_and_draws(geo, loads, tmp_path):
    """fe=False (design loop): displacement still checked, diagrams still drawn."""
    res, steps = m4.analyze_support(geo, loads, out_dir=tmp_path, fe=False)
    ids = {s.id for s in steps}
    assert {"M4.DISP.delta", "M4.DISP.check"} <= ids and "M4.FE.check_base" not in ids
    assert res.top_displacement_m == pytest.approx(0.000630, rel=REL)
    assert res.T_fe_empty_s is None
    with open(res.files["nvm_diagrams"], "rb") as f:
        assert f.read(8) == b"\x89PNG\r\n\x1a\n"


def test_no_seismic(geo):
    loads0, _ = m3.run(geo, ag_g=0.0)
    res, _ = m4.analyze_support(geo, loads0)
    assert {r.combination for r in res.base} == {"ELU1", "ELU2", "ELS1", "ELS2"}
    assert res.fe_max_diff_pct < 1.0 and res.files == {}


def test_support_types(geo, loads):
    # V7 step N1: columns are calculated (was NotImplementedError "columns support: v2"), on the
    # columns geometry of M2 only (tests/test_m12_columns.py)
    with pytest.raises(ValueError, match="support_type='columns'"):
        m4.analyze_support(geo, loads, "columns")
    with pytest.raises(ValueError):
        m4.analyze_support(geo, loads, "tripod")  # type: ignore[arg-type]


def test_deformed_shape_hand_calc(demo, loads):
    """Horizontal force V above the shaft top, moment M at the base: M_top = M - V L,
    u = V L^3 / 3EI + M_top L^2 / 2EI, slope = V L^2 / 2EI + M_top L / EI; SRSS of the impulsive
    and convective parts, as for the forces."""
    res, t = demo
    s, ei, L, z_b = loads.seismic, loads.periods.E_kpa * loads.periods.I_m4, 20.95, -1.2
    z_s = loads.takedown.zg_container_m
    parts = (
        ((s.mi_t * s.Sd_i_m_s2, 20 + s.hi_m), (s.ms_t * s.Sd_i_m_s2, z_s)),
        ((s.mc_t * s.Sd_c_m_s2, 20 + s.hc_m),),
    )
    u, slope = [], []
    for loads_ in parts:
        v = sum(h for h, _ in loads_)
        m_top = sum(h * (z - z_b) for h, z in loads_) - v * L
        u.append(v * L**3 / (3 * ei) + m_top * L**2 / (2 * ei))
        slope.append(v * L**2 / (2 * ei) + m_top * L / ei)
    rows = [r for r in res.deformed if (r.combination, r.case) == ("ACC1", "FULL")]
    assert [r.z_m for r in rows] == res.sections_z_m
    assert (rows[0].u_m, rows[0].slope_rad) == (0.0, 0.0)  # fixed base
    assert rows[-1].u_m == pytest.approx(math.hypot(*u), rel=REL)
    assert rows[-1].slope_rad == pytest.approx(math.hypot(*slope), rel=REL)
    assert t.get("M4.DEF.ACC1.FULL").value == rows[-1].u_m
    # wind: the same top value as the displacement check (0.630 mm); no horizontal load: straight
    top = {(r.combination, r.case): r.u_m for r in res.deformed if r.z_m == res.z_top_m}
    assert top["ELS2", "FULL"] == pytest.approx(0.000630, rel=REL)
    assert top["ELU2", "FULL"] == pytest.approx(1.5 * 0.000630, rel=REL)
    assert top["ELU1", "FULL"] == 0.0 and len(top) == 12
