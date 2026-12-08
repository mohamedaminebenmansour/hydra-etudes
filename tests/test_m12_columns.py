"""Support on columns + bracing rings (spec_M12 §1.1, V7 step N1): hand values, tolerance 1 %
(the portal of ref_08: 2 %). PyNite runs locally, no network."""

import math

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m2_geometry as m2
from hydra_etudes import m3_loads as m3
from hydra_etudes import m4_structure as m4
from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import columns_foundation, columns_frame
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import Trace
from hydra_etudes.validation_registry import get_adapter

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

CC = load_config("columns")
DEMO = load_config("ui_fr")["demo_project"]
E_KPA = 11000 * 25 ** (1 / 3) * 1000  # BAEL Eij = 11000 fc28^(1/3), fc28 = 25 MPa


def columns_project(**kw):
    return ProjectInput(**{**DEMO, "project_name": "Poteaux", "support_type": "columns", **kw})


@pytest.fixture(scope="module")
def study():
    """Demo tank (100 m3, 20 m, ag 0.10 g) on 6 columns, 3 rings, footings: full design loop."""
    return dl.design_for_project(columns_project())


@pytest.fixture(scope="module")
def trace(study):
    t = Trace()
    t.add(*study.steps)
    return t


# --------------------------------------------------------------------------- #
# Portal of ref_08 and frame stiffness
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("n", "h", "force"), [(4, 4.0, 100.0), (6, 5.0, 120.0), (8, 3.0, 80.0)])
def test_portal_fixed_base(n, h, force):
    """Rigid top, fixed base: V = H / n, M = V h / 2 (hand portal)."""
    out, steps = columns_frame.portal(n, h, force)
    assert out["shear_per_column_kN"] == pytest.approx(force / n, rel=0.02)
    assert out["moment_base_kNm"] == pytest.approx(force / n * h / 2, rel=0.02)
    assert {s.id for s in steps} == {"M4.PORTAL.V", "M4.PORTAL.M_base"}


def test_portal_pinned_base_and_ref_08_adapter():
    out, _ = columns_frame.portal(4, 4.0, 100.0, base="pinned")
    assert out["shear_per_column_kN"] == pytest.approx(25.0, rel=0.01)
    assert out["moment_base_kNm"] == pytest.approx(0.0, abs=0.01)
    adapter = get_adapter("m12_reservoir.columns_frame")
    inputs = {"n_columns": 4, "height_m": 4.0, "base": "fixed", "top": "rigid_ring",
              "H_top_kN": 100.0, "vertical": True}  # fmt: skip
    got = adapter(inputs)
    assert got["shear_per_column_kN"] == pytest.approx(25.0, rel=0.02)
    assert got["moment_base_kNm"] == pytest.approx(50.0, rel=0.02)
    with pytest.raises(NotImplementedError):
        columns_frame.portal(4, 4.0, 100.0, vertical=False)


def test_lateral_stiffness_hand():
    """No bracing ring, rigid top (translation u, rotation t), fixed bases; with the axial
    shortening of the columns: K = n 12 EI / L^3 - n 36 E I^2 / L^3 / (4 I + A r^2 / 2)
    (sum of x^2 over the columns = n r^2 / 2)."""
    g, _ = m2.run(m2.GeometryInput(V_m3=100, tower_height_m=12, support_type="columns",
                                   n_columns=4, bracing_levels=0))  # fmt: skip
    k, steps = columns_frame.lateral_stiffness(g)
    d = 0.50  # columns.yaml column_d_m
    i_, a = math.pi * d**4 / 64, math.pi * d**2 / 4
    length = g.z_frame_top_m - g.z_base_m  # 12 - 0.25 + 2.0 - 0.6 = 13.15 m
    r = g.r_top_m  # D = 6.00 m (100 m3, Hw/D = 0.6, rounded up): 6.00 / 2 + 0.40 / 2 = 3.2 m
    assert length == pytest.approx(13.15) and r == pytest.approx(3.2)
    hand = 4 * 12 * E_KPA * i_ / length**3 - 4 * 36 * E_KPA * i_**2 / length**3 / (4 * i_ + a * r**2 / 2)
    assert k == pytest.approx(hand, rel=0.01)  # about 1 670 kN/m
    assert [s.id for s in steps] == ["M4.COL.dx_unit", "M4.COL.K"]


# --------------------------------------------------------------------------- #
# Geometry (M2) and inputs
# --------------------------------------------------------------------------- #


def test_geometry_hand_values():
    g, steps = m2.run(m2.GeometryInput(V_m3=100, tower_height_m=20, support_type="columns",
                                       n_columns=6, columns_batter=0.05, bracing_levels=3))  # fmt: skip
    assert isinstance(g, m2.ColumnsGeometry) and g.support_type == "columns"
    # D = 6.00 m (Hw/D = 0.6, rounded up): r_top = 6.00 / 2 + 0.40 / 2 = 3.2 m
    assert g.r_top_m == pytest.approx(3.2)
    # z_base = -2.0 + 0.6 = -1.4; z_top = 20 - 0.5 / 2 = 19.75; r_base = 3.125 + 0.05 * 21.15
    assert (g.z_base_m, g.z_frame_top_m) == pytest.approx((-1.4, 19.75))
    assert g.r_base_m == pytest.approx(3.2 + 0.05 * 21.15)
    assert g.bracing_z_m == pytest.approx([-1.4 + j * 21.15 / 4 for j in (1, 2, 3)])
    # columns concrete: 6 x pi 0.5^2 / 4 x (20 - 0.5 + 1.4) x sqrt(1 + 0.05^2)
    vol = 6 * math.pi * 0.25 / 4 * 20.9 * math.sqrt(1.0025)
    assert g.element("columns").volume_m3 == pytest.approx(vol, rel=1e-6)
    names = [e.name for e in g.elements]
    assert names[-7:] == ["columns", "bracing_1", "bracing_2", "bracing_3", "radial_beams",
                          "footings", "tie_beams"]  # fmt: skip
    assert "shaft" not in names and "raft" not in names
    assert "M2.GEO.shaft_D_ext" not in {s.id for s in steps}


def test_project_defaults_and_limits():
    p = ProjectInput(**{k: v for k, v in DEMO.items() if k not in CC["project_defaults"]})
    assert {k: getattr(p, k) for k in CC["project_defaults"]} == CC["project_defaults"]
    assert {k: DEMO[k] for k in CC["project_defaults"]} == CC["project_defaults"]
    for bad in ({"n_columns": 5}, {"columns_batter": 0.5}, {"bracing_levels": 20},
                {"column_foundation": "piles"}):  # fmt: skip
        with pytest.raises(ValueError):
            columns_project(**bad)
    # the shaft ignores the column fields
    shaft = ProjectInput(**{**DEMO, "n_columns": 8, "bracing_levels": 1})
    assert m2.GeometryInput.from_project(shaft) == m2.GeometryInput.from_project(ProjectInput(**DEMO))


# --------------------------------------------------------------------------- #
# Full design of the demo tank on columns
# --------------------------------------------------------------------------- #


def test_design_loop_converges_and_passes(study, trace):
    assert study.converged
    assert trace.failed_checks() == []
    assert isinstance(study.geometry, m2.ColumnsGeometry)
    assert study.structure.support_type == "columns"
    assert study.structure.directions_deg == pytest.approx([0.0, 30.0])  # 0 and 180 / n
    for prefix in ("M4.COL.check_lambda_P0", "M4.COL.check_theta_P0", "M4.COL.check_soft_storey",
                   "M4.FE.check_base", "M4.MODAL.check_full", "M5.COL.check_MRd",
                   "M5.BEAM.brace_1.check_tau", "M6.UPLIFT.check", "M6.SOIL.check_pressure",
                   "M6.STAB.overturning", "M6.TIE.check_As"):  # fmt: skip
        assert trace.get(prefix).ok, prefix


def test_statics_of_the_frame(study):
    """Sum of the frame reactions = M3 (N, V, M at the column bases), every combination."""
    assert study.structure.fe_max_diff_pct < 0.01
    s = study.structure
    full = next(r for r in s.base if r.combination == "ELS1" and r.case == "FULL")
    td = study.loads.takedown
    assert full.N_kn == pytest.approx(td.G_container_kn + td.G_shaft_kn + td.W_water_kn + td.Q_live_kn,
                                      rel=1e-6)  # fmt: skip
    # base moment of ELS2 EMPTY = wind moment of M3 about the column bases
    w = next(r for r in s.base if r.combination == "ELS2" and r.case == "EMPTY")
    assert w.M_knm == pytest.approx(study.loads.wind.M_shaft_base_knm, rel=1e-6)


def test_frame_stiffness_feeds_housner(study, trace):
    """M3 uses K of the frame: T = 2 pi sqrt(m / K), Ti = 2 pi sqrt((mi + ms) / K); the PyNite
    modal period with the M3 mass equals it."""
    per, seis = study.loads.periods, study.loads.seismic
    k = trace.get("M4.COL.K").value
    assert per.K_kn_m == k and trace.get("M3.PER.K").inputs == {"K_frame": k}
    assert per.T_full_s == pytest.approx(2 * math.pi * math.sqrt(per.m_full_t / k), rel=1e-9)
    assert seis.Ti_s == pytest.approx(2 * math.pi * math.sqrt((seis.mi_t + seis.ms_t) / k), rel=1e-9)
    assert study.structure.T_fe_full_s == pytest.approx(per.T_full_s, rel=0.01)
    assert study.structure.T_fe_empty_s == pytest.approx(per.T_empty_s, rel=0.01)


def test_panels_buckling_and_lowest_panel(study):
    g, s = study.geometry, study.structure
    p0 = s.panels[0]
    l0 = (g.bracing_z_m[0] - g.z_base_m) * math.sqrt(1 + g.columns_batter**2)
    assert p0.l0_m == pytest.approx(l0)
    assert p0.lf_m == pytest.approx(0.7 * l0)  # columns.yaml buckling_k
    assert p0.slenderness == pytest.approx(0.7 * l0 / (g.column_d_m / 4))
    # fixed bases make the lowest panel stiffer than the panel above: no soft storey
    assert p0.K_kn_m > s.panels[1].K_kn_m
    assert all(p.theta < 0.10 and p.drift_els_m <= p.drift_limit_m for p in s.panels)


def test_column_design_eccentricities(study, trace):
    """BAEL A.4.3,5: e_a = max(2 cm, l0 / 250); e_2 = 3 lf^2 (2 + 0.5 x 2) / (10^4 D)."""
    p0 = study.structure.panels[0]
    d = study.geometry.column_d_m
    assert trace.get("M5.COL.ea_P0").value == pytest.approx(max(0.02, p0.l0_m / 250))
    assert trace.get("M5.COL.e2_P0").value == pytest.approx(3 * p0.lf_m**2 * 3 / (1e4 * d))
    # minimum steel BAEL A.8.1,21: max(4 cm2 / m x pi D, 0.2 % pi D^2 / 4)
    assert trace.get("M5.COL.As_min").value == pytest.approx(max(4e-4 * math.pi * d, 0.002 * math.pi * d**2 / 4))
    col = next(e for e in study.rc.elements if e.part == "columns")
    assert col.bars.As_prov_m2 >= col.As_req_m2 and col.bars.count >= 6


def test_uplift_of_the_windward_column(study, trace):
    """Tank empty + wind / seismic: the most tensile column base; the footing and its backfill
    hold it: f_G (W_f + W_s) >= max(-N, 0), W_f = 25 B^2 t, W_s = 18 (B^2 - pi D^2 / 4)(d_f - t)."""
    fd, s = study.foundation, study.structure
    assert isinstance(fd, columns_foundation.ColumnsFoundationResult)
    b, t, d = fd.raft_d_m, study.geometry.raft_thickness_m, study.geometry.column_d_m
    w_stab = 25 * b * b * t + 18 * (b * b - math.pi * d**2 / 4) * (2.0 - t)
    step = trace.get("M6.UPLIFT.W_stab")
    assert step.value == pytest.approx(step.inputs["f_G"] * w_stab)
    assert trace.get("M6.UPLIFT.N").value == fd.uplift_N_kn
    assert trace.get("M6.UPLIFT.check").check.rhs == pytest.approx(max(-fd.uplift_N_kn, 0.0))
    assert fd.uplift_ok and ("tendu" in fd.uplift_text or "Pas de traction" in fd.uplift_text)
    assert s.N_column_min_empty_kn == pytest.approx(min(
        r.N_kn for r in s.base_rows if r.case == "EMPTY" and r.combination in ("ELU2", "ELS2", "ACC1", "ACC2")))  # fmt: skip


def test_tie_beams_hand(study, trace):
    """F = max(N_max / 12, 20 kN), As = F / (fe / gamma_s)."""
    n_max = max(r.N_kn for r in study.structure.base_rows if r.type in ("ELU", "ACC"))
    f = max(n_max / 12, 20.0)
    assert trace.get("M6.TIE.F").value == pytest.approx(f)
    assert trace.get("M6.TIE.Au").value == pytest.approx(f / (400 / 1.15 * 1000))


def test_footing_pressure_hand(study, trace):
    """sigma = N / B^2 (1 + 6 e_x / B + 6 e_z / B) on the governing footing of ELS1 FULL."""
    b = study.foundation.raft_d_m
    n_ = trace.get("M6.FOOT.ELS1.FULL.N").value
    ex, ez = trace.get("M6.FOOT.ELS1.FULL.e_x").value, trace.get("M6.FOOT.ELS1.FULL.e_z").value
    assert trace.get("M6.FOOT.ELS1.FULL.s_max").value == pytest.approx(
        n_ / b**2 * (1 + 6 * ex / b + 6 * ez / b))
    # ELS1 (no wind, no seismic): one sixth of the load per column
    td = study.loads.takedown
    total = td.G_container_kn + td.G_shaft_kn + td.W_water_kn + td.Q_live_kn
    assert trace.get("M6.FOOT.ELS1.FULL.N").inputs["N_c"] == pytest.approx(total / 6, rel=0.01)


# --------------------------------------------------------------------------- #
# Variants: ring raft, inclined columns, 4 columns
# --------------------------------------------------------------------------- #


def test_ring_raft_moments_hand():
    """Ring on n supports, phi = pi / n: M_sup = q R^2 (1 - phi cot phi), M_span = q R^2
    (phi / sin phi - 1); n -> large: q L^2 / 12 and q L^2 / 24 of a fixed beam (L = 2 R phi)."""
    r = dl.design_for_project(columns_project(column_foundation="ring_raft", n_columns=4))
    t = Trace()
    t.add(*r.steps)
    s = t.get("M6.RING.M_sup")
    p, w, rad, phi = (s.inputs[k] for k in ("p", "w", "r", "phi"))
    assert phi == pytest.approx(math.pi / 4)
    assert s.value == pytest.approx(p * w * rad**2 * (1 - (math.pi / 4) / math.tan(math.pi / 4)))
    assert s.value == pytest.approx(p * w * rad**2 * 0.2146, rel=0.001)  # 1 - pi/4
    span = t.get("M6.RING.M_span").value
    assert span == pytest.approx(p * w * rad**2 * (math.pi / 4 / math.sin(math.pi / 4) - 1))
    assert r.foundation.foundation_type == "ring_raft" and r.converged
    assert "M6.UPLIFT.check" in t and "M6.TIE.F" not in t


def test_inclined_columns_statics():
    p = columns_project(columns_batter=0.05, n_columns=4, bracing_levels=2, seismic_ag_g=0.0)
    geo_in = m2.GeometryInput.from_project(p)
    g, _ = m2.run(geo_in)
    k, _ = columns_frame.lateral_stiffness(g)
    loads, _ = m3.run(g, ag_g=0.0, q10_kpa=0.7, K_support_kn_m=k)
    st, steps = m4.analyze_support(g, loads, "columns", fe=False)
    assert st.fe_max_diff_pct < 0.01  # sum of the reactions = M3, inclined members included
    assert {r.combination for r in st.base} == {"ELU1", "ELU2", "ELS1", "ELS2"}
    assert st.directions_deg == pytest.approx([0.0, 45.0])
    assert st.T_fe_full_s is None and st.pdelta_amplification == {}  # fe=False: linear only
    # a batter makes the frame stiffer than the vertical one (same columns)
    g0, _ = m2.run(geo_in.model_copy(update={"columns_batter": 0.0}))
    assert k > columns_frame.lateral_stiffness(g0)[0]


def test_m4_columns_needs_a_columns_geometry():
    g, _ = m2.run(m2.GeometryInput(V_m3=100))
    loads, _ = m3.run(g)
    with pytest.raises(ValueError, match="support_type='columns'"):
        m4.analyze_support(g, loads, "columns")


def test_eij_is_the_m3_modulus():
    assert float(bael91.eij(mat=load_config("materials")).value) * 1000 == pytest.approx(E_KPA)
