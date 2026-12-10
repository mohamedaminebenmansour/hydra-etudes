"""M13 calculation (spec_M13 §6, step R6): EPANET via WNTR + M11 tree solver, cases, options,
French alerts, ref_09 adapters (chaamba_round_trip, negative_pressure_flagged,
non_convergence_reported).

Hand values (tolerance 1 %, CLAUDE.md):
- single pipe R -> J, L 1000 m, Di 100 mm, C 120, Q 5 L/s:
  Hazen-Williams dH = 10.67 L Q^1.852 / (C^1.852 D^4.87) = 6.11 m (exponent 1.85: 6.23 m);
  Darcy-Weisbach, eps 0.1 mm: V = 0.637 m/s, Re = 63 000, f (Swamee-Jain) = 0.0235,
  dH = f L / D V² / 2g = 4.85 m;
- leakage: C_e = 2e-5 x 500 / 1000 = 1e-5 m3/s/m^0.5 at J, q = C_e sqrt(P) = 1e-5 sqrt(43.9)
  = 6.62e-5 m3/s.
"""

import math
import time
import xml.etree.ElementTree as ET

import pytest
import wntr

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.m13_reseau import calc, io_gis, io_inp, pains
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.validation_registry import m13_chaamba_rebuild_adapter, m13_pains_adapter

REL = 0.01
CFG = load_config("network_design")
CHAAMBA = ETUDE_ROOT / "chaamba"
needs_chaamba = pytest.mark.skipif(
    not (CHAAMBA / "nodes.csv").is_file() or not (CHAAMBA / "pipes.csv").is_file(),
    reason="données de Chaâmba absentes",
)


def single_pipe(*, roughness_m: float | None = None) -> m.Project:
    """R (z 50, head 100) -> P1 (1000 m, Di 100 mm, C 120) -> J (z 50, 5 L/s), plane x, y."""
    p = m.new_project("tuyau unique", local=True)
    p, r, _ = m.add_node(p, "reservoir", xy=(0, 0), props={"elevation_m": 50.0, "head_m": 100.0})
    p, j, _ = m.add_node(p, "junction", xy=(1000, 0), props={"elevation_m": 50.0,
                                                             "demand_m3_s": 0.005})  # fmt: skip
    p, _, _ = m.add_pipe(p, r, j, di_m=0.1, hw_c=120, de_mm=110, pn_bar=10, material="PE100",
                         **({"roughness_m": roughness_m} if roughness_m else {}))  # fmt: skip
    return p


def pumped_tank() -> m.Project:
    """Source S (level 10 m) -> P1 -> pump PU drawn as a node (curve 10 L/s at 70 m) -> P2 ->
    tank T (z 60 m, levels 0.5 / 2 / 4 m, D 8 m) -> P3 -> J (z 30 m, 4 L/s)."""
    p = m.new_project("pompe et réservoir", local=True)
    p, s, _ = m.add_node(p, "source", xy=(0, 0), props={"elevation_m": 10.0,
                                                        "dynamic_level_m": 10.0})  # fmt: skip
    p, pu, _ = m.add_node(p, "pump", xy=(10, 0), props={"elevation_m": 10.0,
                                                        "head_curve": [(0.01, 70.0)]})  # fmt: skip
    p, t, _ = m.add_node(p, "tank", xy=(510, 0), props={
        "elevation_m": 60.0, "init_level_m": 2.0, "min_level_m": 0.5, "max_level_m": 4.0,
        "diameter_m": 8.0})  # fmt: skip
    p, j, _ = m.add_node(p, "junction", xy=(1010, 0), props={"elevation_m": 30.0,
                                                             "demand_m3_s": 0.004})  # fmt: skip
    for a, b, length in ((s, pu, None), (pu, t, None), (t, j, None)):
        p, _, _ = m.add_pipe(p, a, b, di_m=0.1, hw_c=120, de_mm=110, pn_bar=10,
                             material="PE100", length_study_m=length)  # fmt: skip
    return p


# minor losses of the shared criteria (C5): EPANET C lowered so that J = (1 + s/100) J_HW
K = 1.0 + calc.minor_loss_pct(single_pipe()) / 100.0


@pytest.fixture(scope="module")
def pipe_peak():
    return calc.run_case(single_pipe(), "peak")


# --------------------------------------------------------------------------- #
# Hand values
# --------------------------------------------------------------------------- #


def test_single_pipe_hazen_williams_hand_value(pipe_peak):
    r, steps = pipe_peak
    assert r.valid and r.trials_max is not None and r.trials_max <= 40
    assert r.options.hw_exponent == 1.852 and r.equivalent_c_passes == 0
    assert K == pytest.approx(1.05)  # DEMO 5 %
    assert r.links["P1"].headloss_m == pytest.approx(6.11 * K, rel=REL)
    assert r.nodes["N2"].head_m == pytest.approx(100.0 - 6.11 * K, rel=REL)
    assert r.nodes["N2"].pressure_m == pytest.approx(50.0 - 6.11 * K, rel=REL)
    assert r.links["P1"].flow_m3_s == pytest.approx(0.005, rel=1e-4)
    assert r.links["P1"].velocity_m_s == pytest.approx(0.637, rel=REL)
    ids = {s.id for s in steps}
    for sid in ("M13.CALC.peak.H.N2", "M13.CALC.peak.P.N2", "M13.CALC.peak.Q.P1",
                "M13.CALC.peak.V.P1", "M13.CALC.peak.DH.P1", "M13.CALC.peak.CONV",
                "M13.CALC.peak.P_NEG", "M13.CALC.peak.ARBRE",
                "M13.CALC.peak.MINOR"):  # fmt: skip
        assert sid in ids, sid
    assert r.tree_check is not None and r.tree_check.ok  # M11 tree solver cross-check


def test_exponent_185_equivalent_c_matches_m11_formula():
    r, steps = calc.run_case(single_pipe(), "peak", calc.options(hw_exponent="legacy"))
    assert r.valid and r.options.hw_exponent == 1.85 and r.equivalent_c_passes >= 1
    assert r.links["P1"].headloss_m == pytest.approx(6.23 * K, rel=REL)
    assert r.tree_check.max_diff_m < 1e-3  # same formula as the M11 solver (exponent 1.85)
    c_eq = next(s for s in steps if s.id == "M13.CALC.peak.C_EQ.P1")
    assert c_eq.value < 120.0  # 1.85 gives more loss than EPANET's 1.852 at Q < 1 m3/s


def test_darcy_weisbach_option_hand_value():
    r, _ = calc.run_case(single_pipe(roughness_m=1e-4), "peak", calc.options(headloss="D-W"))
    assert r.valid and r.options.headloss == "D-W" and r.tree_check is None
    assert r.links["P1"].headloss_m == pytest.approx(4.85, rel=REL)


def test_static_vs_dynamic(pipe_peak):
    peak, _ = pipe_peak
    static, steps = calc.run_case(single_pipe(), "static")
    assert static.valid
    # static = 0.01 x peak demand (config demand.cases): loss x 0.01^1.852, pressure ~ 50 m
    assert static.nodes["N2"].demand_m3_s == pytest.approx(0.01 * 0.005, rel=REL)
    assert static.links["P1"].headloss_m == pytest.approx(6.11 * K * 0.01**1.852, rel=0.02)
    assert static.nodes["N2"].pressure_m > peak.nodes["N2"].pressure_m
    assert static.nodes["N2"].pressure_m == pytest.approx(50.0, abs=0.01)
    assert any(s.id.startswith("M13.DEM.static.") for s in steps)


def test_leakage_option_hand_value():
    r, steps = calc.run_case(single_pipe(), "peak", calc.options(leakage=True))
    assert r.valid and r.leakage_m3_s is not None
    p = r.nodes["N2"].pressure_m
    assert r.leakage_m3_s == pytest.approx(1e-5 * math.sqrt(p), rel=REL)
    assert r.leakage_m3_s == pytest.approx(6.62e-5, rel=REL)
    assert any(s.id == "M13.CALC.FUITE.N2" for s in steps)


def test_pressure_driven_option_runs():
    """Valve network with a negative pressure in DDA: PDA delivers less than the demand and the
    pressure stays at or above the minimum pressure (0)."""
    r, _ = calc.run_case(pains.valve_network(), "peak", calc.options(demand_model="PDA"))
    assert r.valid and r.options.demand_model == "PDA"
    j = r.nodes["N3"]
    assert 0.0 <= j.demand_m3_s < 0.002
    assert j.pressure_m >= -0.01


def test_extended_24h_with_tank_and_pump():
    res, steps = calc.run(pumped_tank(), cases=("extended",))
    r = res.cases["extended"]
    assert r.valid and r.series is not None, r.invalid_reason
    s = r.series
    assert len(s.times_s) == 25 and s.times_s[-1] == 86400.0
    assert set(s.tank_level_m) == {"N3"} and set(s.pump_status) == {"N2"}
    # M11 rules: no pumping in the STEG peak (19 h - 23 h, etude_aep.yaml)
    st = dict(zip(s.times_s, s.pump_status["N2"], strict=True))
    assert all(st[h * 3600.0] == 0.0 for h in (20, 21, 22))
    assert max(s.tank_level_m["N3"]) <= 4.0 + 1e-6
    ids = {x.id for x in steps}
    assert {"M13.CALC.extended.P_MIN", "M13.CALC.extended.RES.N3"} <= ids
    assert any(a.code == "pump" and "N3" in a.objects for a in r.alerts)
    assert any(a.code == "status_change" for a in r.alerts)  # pump stops / starts, in French
    assert all("passe de" in a.message for a in r.alerts_of("status_change"))


# --------------------------------------------------------------------------- #
# Warnings: negative pressure, non-convergence, report parsing
# --------------------------------------------------------------------------- #


def test_negative_pressure_flagged_with_node_and_value():
    assert pains.negative_pressure_flagged() is None
    r, steps = calc.run_case(pains.valve_network(), "peak")
    assert r.valid and r.nodes["N3"].pressure_m == pytest.approx(115 - 14.1 * K - 110, abs=0.2)
    (a,) = r.alerts_of("negative_pressure")
    assert a.objects == ["N3"] and f"{r.nodes['N3'].pressure_m:.2f} m" in a.message
    assert "Pression négative" in a.message
    chk = next(s for s in steps if s.id == "M13.CALC.peak.P_NEG")
    assert chk.check is not None and not chk.check.ok and "N3" in chk.note


def test_non_convergence_reported_and_invalid():
    assert pains.non_convergence_reported() is None
    r, steps = calc.run_case(pains.loop_network(), "peak", calc.options(trials=1))
    assert not r.valid and not r.nodes and not r.links and r.series is None
    assert "non convergé" in r.invalid_reason
    msg = r.alerts_of("non_convergence")[0].message
    assert "2 itérations (limite 1)" in msg and "variation relative des débits" in msg
    calc_steps = [s for s in steps if s.id.startswith("M13.CALC.")]  # the rest: case demands
    assert [s.id for s in calc_steps] == ["M13.CALC.peak.MINOR", "M13.CALC.peak.CONV"]
    assert not calc_steps[-1].check.ok
    with pytest.raises(ValueError, match="invalide"):
        calc.result_colours(pains.loop_network(), r)
    assert "INVALIDE" in calc.summary(r)


def test_report_parsing_in_french():
    text = "\n".join([
        "     0:00:00: Balanced after 3 trials",
        "     1:00:00: Pump PU changed from open to closed",
        "     2:00:00: Tank T is closed",
        "  WARNING: Node J9 disconnected at 2:00:00 hrs",
        "  WARNING: Pump PU open but cannot deliver head at 3:00:00 hrs.",
        "  WARNING: PRV V1 open but cannot deliver pressure at 4:00:00 hrs.",
        "  WARNING: Something new at 5:00:00 hrs.",
    ])  # fmt: skip
    alerts, n = calc.parse_report(text, trials=40, accuracy=1e-6, max_per_code=50)
    codes = [a.code for a in alerts]
    assert n == 3 and codes == ["status_change", "tank", "disconnected", "pump", "valve", "other"]
    assert "pompe PU passe de « ouvert » à « fermé »" in alerts[0].message
    assert alerts[2].objects == ["J9"] and "déconnecté" in alerts[2].message
    assert alerts[2].time_s == 7200.0
    assert all(a.severity != "failure" for a in alerts)


def test_disconnected_node_has_no_value():
    """A closed pipe cuts J off: EPANET warns, the node is flagged and given no value."""
    p = single_pipe()
    pid = next(iter(p.pipes))
    p = m.set_value(p, pid, "status", "closed")
    r, steps = calc.run_case(p, "peak")
    assert "N2" in r.disconnected and "N2" not in r.nodes
    assert any("N2" in a.objects for a in r.alerts_of("disconnected"))
    chk = next(s for s in steps if s.id == "M13.CALC.peak.DECONNECTE")
    assert not chk.check.ok


# --------------------------------------------------------------------------- #
# Export of drawn devices (R2 left them to R6)
# --------------------------------------------------------------------------- #


def test_drawn_bc_valves_source_export_and_run(tmp_path):
    """Source -> BC (overflow 2 m above ground) -> isolation valve -> check valve -> junction:
    each drawn device = two EPANET junctions + link (PRV, TCV, CV pipe)."""
    p = m.new_project("appareils", local=True)
    p, s, _ = m.add_node(p, "source", xy=(0, 0), props={"elevation_m": 200.0,
                                                        "static_level_m": 198.0})  # fmt: skip
    p, bc, _ = m.add_node(p, "bc", xy=(500, 0), props={"elevation_m": 150.0,
                                                       "overflow_level_m": 152.0})  # fmt: skip
    p, iso, _ = m.add_node(p, "valve", xy=(800, 0), props={"elevation_m": 140.0,
                                                           "valve_type": "isolation"})  # fmt: skip
    p, cv, _ = m.add_node(p, "valve", xy=(900, 0), props={"elevation_m": 138.0,
                                                          "valve_type": "check"})  # fmt: skip
    p, j, _ = m.add_node(p, "junction", xy=(1400, 0), props={"elevation_m": 100.0,
                                                             "demand_m3_s": 0.002})  # fmt: skip
    for a, b in ((s, bc), (bc, iso), (iso, cv), (cv, j)):
        p, _, _ = m.add_pipe(p, a, b, di_m=0.1, hw_c=120, de_mm=110, pn_bar=10, material="PE100")
    wn = io_inp.read_wntr(io_inp.export_inp(p, tmp_path / "appareils.inp"))
    assert wn.get_link("N2").valve_type == "PRV"
    assert wn.get_link("N2").initial_setting == pytest.approx(2.0)
    assert wn.get_link("N3").valve_type == "TCV"
    assert wn.get_link("N4").link_type == "Pipe" and wn.get_link("N4").check_valve
    assert wn.get_node("N1").node_type == "Reservoir" and wn.get_node("N1").base_head == 198.0
    r, _ = calc.run_case(p, "peak")
    assert r.valid
    # the BC breaks the pressure: head downstream = overflow level 152 m
    assert r.nodes["N2_av"].head_m == pytest.approx(152.0, abs=0.01)
    assert r.links["N2"].kind == "valve" and r.links["N2"].id == bc
    # a device needs one pipe in and one pipe out
    lone = m.add_node(p, "bc", xy=(0, 900), props={"elevation_m": 10.0})[0]
    with pytest.raises(io_gis.NetworkFileError, match="sans équivalent EPANET"):
        io_inp.to_dict(lone)
    bad = calc.run_case(lone, "peak")[0]
    assert not bad.valid and bad.alerts_of("export") and not bad.nodes


# --------------------------------------------------------------------------- #
# KML colours of the results
# --------------------------------------------------------------------------- #


def test_kml_export_with_result_colours(tmp_path):
    p = pains.valve_network().model_copy(update={"crs_epsg": None})
    r, _ = calc.run_case(p, "peak")
    pipe_col, node_col = calc.result_colours(p, r)
    col = CFG["calc"]["kml_colours"]
    j = next(n for n in p.nodes.values() if n.kind == "junction")
    assert node_col[j.id] == col["node_negative"]
    assert set(pipe_col) == set(p.pipes)
    # the KML needs WGS 84: same network placed in EPSG 22391
    q = m.new_project("kml", 22391)
    ids = {}
    for nid, n in p.nodes.items():
        q, ids[nid], _ = m.add_node(q, n.kind, xy=(500000 + n.point.x, 400000 + n.point.y),
                                    props=n.props)  # fmt: skip
    for pp in p.pipes.values():
        q, _, _ = m.add_pipe(q, ids[pp.from_node], ids[pp.to_node], di_m=float(pp.di_m.value),
                             hw_c=130, de_mm=110, pn_bar=10, material="PE100")  # fmt: skip
    rq, _ = calc.run_case(q, "peak")
    pc, nc = calc.result_colours(q, rq)
    out = io_gis.export_kml(q, tmp_path / "res.kml", colours=pc, node_colours=nc)
    text = out.read_text(encoding="utf-8")
    assert col["node_negative"] in text and "IconStyle" in text and "LineStyle" in text
    ET.fromstring(text.encode("utf-8"))


# --------------------------------------------------------------------------- #
# Chaâmba (ref_09 chaamba_round_trip), ref_09 adapters, 500 pipes
# --------------------------------------------------------------------------- #


@needs_chaamba
def test_chaamba_rebuilt_within_015_m_of_ref07():
    # inputs as YAML reads ref_09: `{from: data/real/chaamba (pipes.csv, nodes.csv, ...)}`
    out = m13_chaamba_rebuild_adapter({"from": "data/real/chaamba (pipes.csv", "nodes.csv": None,
                                       "nodes_xy.csv if present)": None})  # fmt: skip
    assert out["pressures_vs_ref_07_m"] <= 0.15, out["_notes"]
    assert out["lengths_kept"] is None, out["_notes"]
    assert "1.85" in out["_notes"]["pressures_vs_ref_07_m"]
    with pytest.raises(ValueError, match="unknown input keys"):
        m13_chaamba_rebuild_adapter({"from": "data/real/chaamba", "head": 3})


@needs_chaamba
def test_chaamba_rebuild_details():
    from hydra_etudes.m13_reseau import rebuild

    r, steps = rebuild.rebuild("chaamba", CHAAMBA)
    assert r.hw_exponent == 1.85 and r.lengths_overridden >= 1 and not r.lengths_wrong
    assert r.static_demand_diff_m3_s < 1e-12  # 0.01 x 0.5 L/s = static column of the study
    for case in ("peak", "static"):
        c = r.cases[case]
        assert c.valid and c.tree_check is not None and c.tree_check.ok
        assert c.tree_check.max_diff_m < 1e-3
    # reservoir node 11: P = H - z = 774.79 - 774.04 (dynamic case)
    assert r.cases["peak"].nodes["11"].pressure_m == pytest.approx(0.75, abs=0.01)
    assert any(s.id.startswith("M13.CALC.peak.C_EQ.") for s in steps)


def test_ref09_r6_pains_green():
    out = m13_pains_adapter({})
    assert out["negative_pressure_flagged"] is None
    assert out["non_convergence_reported"] is None


def test_options_from_config_and_unknown_refused():
    o = calc.options()
    assert (o.headloss, o.hw_exponent, o.demand_model, o.leakage) == ("H-W", 1.852, "DDA", False)
    assert calc.options(hw_exponent=1.85).hw_exponent == 1.85
    with pytest.raises(ValueError, match="inconnues"):
        calc.options(solver="x")
    with pytest.raises(ValueError, match="inconnu"):
        calc.run_case(single_pipe(), "hourly")


def test_case_model_is_the_inp_export():
    wn, steps, _ = calc.build(single_pipe(), "static", calc.options())
    assert isinstance(wn, wntr.network.WaterNetworkModel)
    assert wn.get_node("N2").demand_timeseries_list[0].base_value == pytest.approx(5e-5)
    assert wn.options.time.duration == 0 and wn.options.hydraulic.trials == 40


@pytest.mark.timing
def test_500_pipes_steady_under_2_s():
    p = pains.network_500()
    t0 = time.perf_counter()
    r, steps = calc.run_case(p, "peak")
    dt = time.perf_counter() - t0
    assert r.valid and len(r.links) == 500 and len(r.nodes) == 501
    assert r.tree_check is not None and r.tree_check.ok
    assert dt < 2.0, f"{dt:.2f} s"
