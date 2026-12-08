"""M13 R5: demand allocation (spec_M13 §4): point, zones, along pipes, M11 study, cases.

Hand values below (tolerance 1 %, CLAUDE.md). DEMO values: config/network_design.yaml `demand`
(standpipe 0.5 L/s, connection 0.05 L/s, potence 2.0 L/s, dotation 50 L/hab/d, peak 1, static
0.01) and config/etude_aep.yaml `demand` (losses 15 %, Kj 1.25).

Network (EPSG 22391, metres from X0, Y0):
  R reservoir (0, 0) - J1 (100, 0) - J2 (300, 0); J2 - BF standpipe (300, 100);
  J2 - C connection (400, 0) drawn 100 m, study length 150 m.
"""

import math

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.m11_etude_aep.study_input import read_project
from hydra_etudes.m13_reseau import demand, topology
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.topology import X0, Y0
from hydra_etudes.trace import Trace
from hydra_etudes.validation_registry import m13_demand_along_pipes_adapter

REL = 0.01
CFG = load_config("network_design")
AEP = load_config("etude_aep")
CHAAMBA = ETUDE_ROOT / "chaamba"
SEC = {"de_mm": 110, "pn_bar": 10, "material": "PE100"}


@pytest.fixture(scope="module")
def net():
    p = m.new_project("demande")
    ids = {}
    for key, kind, dx, dy in [("R", "reservoir", 0, 0), ("J1", "junction", 100, 0),
                              ("J2", "junction", 300, 0), ("BF", "standpipe", 300, 100),
                              ("C", "connection", 400, 0)]:  # fmt: skip
        p, ids[key], _ = m.add_node(p, kind, xy=(X0 + dx, Y0 + dy), props={"elevation_m": 90.0})
    for a, b in [("R", "J1"), ("J1", "J2"), ("J2", "BF")]:
        p, _, _ = m.add_pipe(p, ids[a], ids[b], **SEC)
    p, _, _ = m.add_pipe(p, ids["J2"], ids["C"], length_study_m=150.0, **SEC)
    p, ids["Z"], _ = m.add_zone(
        p, polygon_xy=[(X0 + 50, Y0 - 50), (X0 + 350, Y0 - 50), (X0 + 350, Y0 + 50),
                       (X0 + 50, Y0 + 50)], population=1000)  # fmt: skip
    return p, ids


def _l_s(d, ids, key):
    return d.values_m3_s[ids[key]] * 1000.0


def test_config_demand_is_demo():
    d = CFG["demand"]
    assert d["point_l_s"]["standpipe"] == 0.5
    assert d["cases"] == {"peak": 1.0, "static": 0.01}
    assert {"source", "reservoir", "tank"} <= set(d["no_demand_kinds"])
    assert d["zone"]["split"] in ("equal", "length")


# --------------------------------------------------------------------------- #
# 3. Along pipes (ref_09 distributed_demand)
# --------------------------------------------------------------------------- #


def test_ref09_chain_by_hand():
    """A-B 100, B-C 200, C-D 300 m, source A, 6 L/s: q = 6 / 600 = 0.01 L/s/m;
    B = 0.5 + 0.5 (A's half moved) + 1.0 = 2.0; C = 1.0 + 1.5 = 2.5; D = 1.5; Σ = 6.0."""
    r = demand.demand_along_pipes(
        [("P1", "A", "B", 100.0), ("P2", "B", "C", 200.0), ("P3", "C", "D", 300.0)], 0.006, ["A"]
    )
    assert r.unit_flow_m3_s_per_m == pytest.approx(1e-5, rel=REL)
    assert r.demands_m3_s == pytest.approx({"B": 0.002, "C": 0.0025, "D": 0.0015}, rel=REL)
    assert "A" not in r.demands_m3_s and r.moved == {"A": "B"}
    assert math.isclose(sum(r.demands_m3_s.values()), 0.006, rel_tol=1e-12)
    ids = [s.id for s in r.steps]
    assert len(ids) == len(set(ids)) and all(i.startswith("M13.DEM.ROUTE.") for i in ids)
    b = next(s for s in r.steps if s.id == "M13.DEM.ROUTE.B.D")
    assert b.unit == "m3/s" and "reportée" in b.note and b.reference.startswith("spec_M13 §4")


def test_ref09_adapter_green():
    out = m13_demand_along_pipes_adapter({
        "chain": [{"from": "A", "to": "B", "length_m": 100}, {"from": "B", "to": "C",
                  "length_m": 200}, {"from": "C", "to": "D", "length_m": 300}],
        "source_node": "A", "total_flow_l_s": 6.0,
    })  # fmt: skip
    assert out["unit_flow_l_s_per_m"] == pytest.approx(0.01, abs=1e-9)
    assert out["demand_B_l_s"] == pytest.approx(2.0, abs=1e-9)
    assert out["demand_C_l_s"] == pytest.approx(2.5, abs=1e-9)
    assert out["demand_D_l_s"] == pytest.approx(1.5, abs=1e-9)
    assert out["total_l_s"] == pytest.approx(6.0, abs=1e-9)
    with pytest.raises(ValueError, match="unknown"):
        m13_demand_along_pipes_adapter({"chain": [], "source_node": "A", "total_flow_l_s": 1,
                                        "x": 1})  # fmt: skip


def test_along_pipes_on_project_uses_study_length_and_moves_reservoir_share(net):
    """Q 5 L/s, ΣL = 100 + 200 + 100 + 150 (study) = 550 m, q = 9.0909e-3 L/s/m;
    halves 0.4545 / 0.9091 / 0.4545 / 0.6818 L/s; J1 = 0.4545 + 0.4545 (R) + 0.9091 = 1.8182;
    J2 = 0.9091 + 0.4545 + 0.6818 = 2.0455; BF 0.4545; C 0.6818; Σ = 5.0."""
    p, ids = net
    d, steps = demand.allocate_along_pipes(p, 0.005)
    assert _l_s(d, ids, "J1") == pytest.approx(1.8182, rel=REL)
    assert _l_s(d, ids, "J2") == pytest.approx(2.0455, rel=REL)
    assert _l_s(d, ids, "BF") == pytest.approx(0.4545, rel=REL)
    assert _l_s(d, ids, "C") == pytest.approx(0.6818, rel=REL)
    assert ids["R"] not in d.values_m3_s
    assert d.total_m3_s == pytest.approx(0.005, rel=1e-12)
    assert any("Longueur de l'étude" in n for n in d.notes)
    assert any("reportée" in n for n in d.notes)
    Trace(steps=steps)  # unique ids


def test_pipe_between_two_supplies_carries_no_demand():
    """S-R 500 m (both no demand) excluded; R-A 100 m alone: A takes all 1 L/s."""
    r = demand.demand_along_pipes([("P1", "S", "R", 500.0), ("P2", "R", "A", 100.0)], 0.001,
                                  ["S", "R"])  # fmt: skip
    assert r.excluded == ["P1"] and r.total_length_m == 100.0
    assert r.demands_m3_s == pytest.approx({"A": 0.001})
    with pytest.raises(ValueError, match="Aucune conduite"):
        demand.demand_along_pipes([("P1", "S", "R", 5.0)], 0.001, ["S", "R"])


# --------------------------------------------------------------------------- #
# 1. Point demands
# --------------------------------------------------------------------------- #


def test_point_demands_demo_user_potence(net):
    """BF standpipe DEMO 0.5 L/s, C connection DEMO 0.05 L/s; user C 0.1 L/s; J1 potence 2.0."""
    p, ids = net
    d, steps = demand.point_demands(p)
    assert _l_s(d, ids, "BF") == pytest.approx(0.5, rel=REL)
    assert _l_s(d, ids, "C") == pytest.approx(0.05, rel=REL)
    assert d.sources[ids["BF"]] == "demo" and set(d.values_m3_s) == {ids["BF"], ids["C"]}
    assert all("DEMO" in s.reference for s in steps)
    d2, _ = demand.point_demands(p, user_m3_s={ids["C"]: 1e-4}, potences=[ids["J1"]])
    assert _l_s(d2, ids, "C") == pytest.approx(0.1, rel=REL) and d2.sources[ids["C"]] == "user"
    assert _l_s(d2, ids, "J1") == pytest.approx(2.0, rel=REL)
    with pytest.raises(ValueError, match="pas de demande ponctuelle"):
        demand.point_demands(p, potences=[ids["R"]])


def test_point_demand_typed_on_node_is_kept(net):
    p, ids = net
    p2 = m.set_value(p, ids["BF"], "demand_m3_s", 3e-4)
    d, _ = demand.point_demands(p2)
    assert _l_s(d, ids, "BF") == pytest.approx(0.3, rel=REL) and d.sources[ids["BF"]] == "user"


# --------------------------------------------------------------------------- #
# 2. Zones
# --------------------------------------------------------------------------- #


def test_point_in_polygon():
    sq = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert demand.point_in_polygon((5, 5), sq)
    assert not demand.point_in_polygon((15, 5), sq)
    assert demand.point_in_polygon((10, 5), sq)  # on an edge
    L = [(0.0, 0.0), (10.0, 0.0), (10.0, 4.0), (4.0, 4.0), (4.0, 10.0), (0.0, 10.0)]
    assert demand.point_in_polygon((2, 8), L) and not demand.point_in_polygon((8, 8), L)


def test_zone_population_split_by_length(net):
    """P 1000, d 50 L/hab/d: Q_dom = 50 m3/d, Q_moy = 50 × 1.15 = 57.5, Q_jmax = 1.25 × 57.5 =
    71.875 m3/d = 0.83189 L/s. Inside: J1, J2 (BF and C outside). w = ΣL/2: J1 (100 + 200) / 2
    = 150, J2 (200 + 100 + 150) / 2 = 225, W 375: J1 0.33275 L/s, J2 0.49913 L/s."""
    p, ids = net
    d, steps = demand.zone_demands(p, cfg=CFG, aep_cfg=AEP)
    q = {s.id.rsplit(".", 1)[-1]: s.value for s in steps if s.id.count(".") == 4}
    assert q["Q_dom"] == pytest.approx(50.0, rel=REL)
    assert q["Q_moy"] == pytest.approx(57.5, rel=REL)
    assert q["Q_jmax"] == pytest.approx(71.875, rel=REL)
    assert q["Q"] == pytest.approx(8.3189e-4, rel=REL)
    assert set(d.values_m3_s) == {ids["J1"], ids["J2"]}
    assert _l_s(d, ids, "J1") == pytest.approx(0.33275, rel=REL)
    assert _l_s(d, ids, "J2") == pytest.approx(0.49913, rel=REL)
    assert d.total_m3_s == pytest.approx(8.3189e-4, rel=REL)
    assert any("DEMO" in n for n in d.notes)


def test_zone_equal_split_and_declared_demand(net):
    """Equal: 0.83189 / 2 = 0.41594 L/s each. Declared 2 L/s: 1.0 each; dotation 100 -> × 2."""
    p, ids = net
    d, _ = demand.zone_demands(p, split="equal")
    assert _l_s(d, ids, "J1") == pytest.approx(0.41594, rel=REL)
    assert _l_s(d, ids, "J2") == pytest.approx(0.41594, rel=REL)
    d100, _ = demand.zone_demands(p, split="equal", dotation_l_hab_d=100.0)
    assert d100.total_m3_s == pytest.approx(2 * d.total_m3_s, rel=1e-9)
    p2 = m.set_value(p, ids["Z"], "demand_m3_s", 0.002)
    d2, _ = demand.zone_demands(p2, split="equal")
    assert _l_s(d2, ids, "J1") == pytest.approx(1.0, rel=REL)
    with pytest.raises(ValueError, match="Répartition"):
        demand.zone_demands(p, split="x")


def test_zone_reuses_m11_formulas():
    from hydra_etudes.m11_etude_aep import demand as m11

    assert m11.domestic_need(1000, 50) == pytest.approx(50.0)
    assert m11.mean_day(50.0, 15.0) == pytest.approx(57.5)
    assert m11.peak_day(1.25, 57.5) == pytest.approx(71.875)


# --------------------------------------------------------------------------- #
# Cases, sum, storage, display
# --------------------------------------------------------------------------- #


def test_static_case_and_sum_stored_with_history(net):
    """Zone (length) + points: J1 0.33275, J2 0.49913, BF 0.5, C 0.05 L/s (Σ 1.38189);
    static × 0.01: BF 0.005 L/s."""
    p, ids = net
    dz, _ = demand.zone_demands(p)
    dp, _ = demand.point_demands(p)
    tot, sum_steps = demand.combine(dz, dp)
    assert tot.total_m3_s == pytest.approx(1.38189e-3, rel=REL)
    assert sum_steps == []  # no node fed by two methods
    st, steps = demand.case_demands(tot, "static")
    assert _l_s(st, ids, "BF") == pytest.approx(0.005, rel=REL)
    assert st.total_m3_s == pytest.approx(1.38189e-5, rel=REL)
    assert all(s.id.startswith("M13.DEM.static.") and "DEMO" in s.reference for s in steps)
    pk, _ = demand.case_demands(tot, "peak")
    assert pk.total_m3_s == pytest.approx(tot.total_m3_s)
    p2 = demand.store(p, pk, at="2026-12-08")
    sv = p2.nodes[ids["J1"]].props["demand_m3_s"]
    assert (
        sv.unit == "m3/s" and sv.source == "calc" and sv.value == pytest.approx(3.3275e-4, rel=REL)
    )
    hist = m.history_of(p2, ids["J1"], "demand_m3_s")
    assert hist[-1].new == sv.value and hist[-1].at == "2026-12-08"
    assert demand.store(p2, pk).history == p2.history  # same values: no new entry
    shown = demand.display_l_s(pk)
    assert shown[ids["BF"]] == pytest.approx(0.5, rel=REL)
    # stored demands pass the topology data checks (no demand at the reservoir)
    assert "demand_at_supply" not in [f.code for f in topology.check(p2)]
    with pytest.raises(ValueError, match="pas de demande possible"):
        demand.store(p, pk.model_copy(update={"values_m3_s": {ids["R"]: 1e-3},
                                              "sources": {ids["R"]: "calc"}}))  # fmt: skip


def test_combine_two_methods_on_one_node(net):
    """J1: zone 0.33275 + route 1.8182 = 2.1510 L/s, source calc, one sum step."""
    p, ids = net
    dz, _ = demand.zone_demands(p)
    dr, _ = demand.allocate_along_pipes(p, 0.005)
    tot, steps = demand.combine(dz, dr)
    assert _l_s(tot, ids, "J1") == pytest.approx(2.1510, rel=REL)
    assert f"M13.DEM.SUM.{ids['J1']}" in {s.id for s in steps}
    assert tot.method == "zone+route"


# --------------------------------------------------------------------------- #
# 4. From an M11 study (Chaâmba, read only through the M11 path)
# --------------------------------------------------------------------------- #


def test_from_m11_study_static_is_peak_times_coefficient():
    """nodes.csv: 7 delivery nodes at 0.5 L/s and node 29 (potence) at 2.0 L/s (dynamic),
    Σ = 5.5 L/s; static 0.005 / 0.020 L/s; project.yaml design_rules: peak 1, static 0.01
    -> static = 0.01 × dynamic at every node."""
    cases, steps = demand.from_m11_study("chaamba", CHAAMBA)
    pk, st = cases["peak"], cases["static"]
    assert len(pk.values_m3_s) == 8 and pk.values_m3_s["29"] == pytest.approx(2e-3, rel=REL)
    assert pk.total_m3_s == pytest.approx(5.5e-3, rel=REL)
    assert st.total_m3_s == pytest.approx(5.5e-5, rel=REL)
    raw = read_project("chaamba", CHAAMBA, AEP)[0].raw
    coefs = demand.case_coefficients(study_raw=raw)
    assert coefs["static"][0] == 0.01 and "design_rules" in coefs["static"][1]
    ours, _ = demand.case_demands(pk, "static", coefficients=coefs)
    assert ours.values_m3_s == pytest.approx(st.values_m3_s, rel=REL)
    assert all(s.unit == "m3/s" for s in steps)


def test_m11_total_flow_peak_day():
    """2017: P 485 × 36 + 176 × 20 = 20.98 m3/d; livestock min(18.49, 25 % = 5.245) = 5.245;
    Q_moy = 26.225 × 1.15 = 30.159; Q_jmax = 1.25 × 30.159 = 37.699 m3/d = 0.43633 L/s."""
    q, steps = demand.m11_total_flow("chaamba", CHAAMBA, 2017)
    assert q == pytest.approx(4.3633e-4, rel=REL)
    assert (
        steps[-1].id == "M13.DEM.M11.Q_total" and steps[-1].reference == "M11.DEM.2017.Q_jmax_l_s"
    )
    with pytest.raises(ValueError, match="absente"):
        demand.m11_total_flow("chaamba", CHAAMBA, 1990)
