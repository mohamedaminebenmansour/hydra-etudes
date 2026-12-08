"""M13 R3: topology and data checks, auto-fixes, automatic names, explicit units (spec_M13 §2, §5).

Small hand-built networks in EPSG 22391 (metres); expected findings and values by hand, tol 1 %.
"""

import math
import time

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import naming, pains, topology, units
from hydra_etudes.m13_reseau.topology import X0, Y0
from hydra_etudes.validation_registry import m13_pains_adapter, m13_topology_adapter

SEC = {"de_mm": 110, "pn_bar": 10, "material": "PE100"}


def _net(nodes, pipes, *, project=None):
    """nodes: [(key, kind, dx, dy, props)], pipes: [(from key, to key, vertices dx dy)]."""
    p = project or m.new_project("essai")
    ids = {}
    for key, kind, dx, dy, props in nodes:
        p, ids[key], _ = m.add_node(p, kind, xy=(X0 + dx, Y0 + dy), props=props)
    for a, b, *rest in pipes:
        verts = [(X0 + x, Y0 + y) for x, y in rest[0]] if rest else None
        p, _, _ = m.add_pipe(p, ids[a], ids[b], vertices_xy=verts, **SEC)
    return p, ids


def _res(z=100.0):
    return {"elevation_m": z, "head_m": z + 20.0}


def _j(z=90.0):
    return {"elevation_m": z}


def _codes(findings):
    return [f.code for f in findings if f.severity != "info"]


def _pid(p, a, b):
    return next(k for k, q in p.pipes.items() if {q.from_node, q.to_node} == {a, b})


def test_config_thresholds_are_demo():
    cfg = load_config("network_design")
    assert cfg["meta"]["status"] == "DEMO"
    t = cfg["topology"]
    assert cfg["snap"]["tolerance_m"] == 0.5 and t["duplicate_node_m"] < cfg["snap"]["tolerance_m"]
    assert set(t["severity"].values()) <= {"failure", "warning", "info"}
    assert cfg["units"]["flow_per_m3_s"]["m3/h"] / cfg["units"]["flow_per_m3_s"]["L/s"] == 3.6


def test_clean_network_only_loop_info_and_traced():
    p = topology.demo_network()
    f = topology.check(p)
    assert _codes(f) == []
    (info,) = f
    assert info.code == "loop_count" and info.severity == "info"
    assert "1 boucle" in info.message and info.step.check.ok
    assert info.step.value == 1  # E - V + C = 4 - 4 + 1
    tree = topology.check(topology.demo_network(loop=False))
    assert tree[0].step.value == 0 and "ramifié" in tree[0].message


def test_every_finding_is_a_traced_check_with_unique_id():
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, {}),
         ("B", "junction", 500, 0, _j()), ("C", "junction", 600, 0, _j())],
        [("R", "A"), ("B", "C")],
    )  # fmt: skip
    p, _, _ = m.add_pipe(p, ids["R"], ids["A"])  # duplicate R-A with DEMO section
    f = topology.check(p)
    steps = [x.step for x in f]
    assert len({s.id for s in steps}) == len(steps)
    assert all(s.id.startswith("M13.TOPO.") and s.check is not None for s in steps)
    assert all(not s.check.ok for x, s in zip(f, steps, strict=True) if x.severity != "info")
    order = [topology.SEVERITY_ORDER[x.severity] for x in f]
    assert order == sorted(order)
    assert {"duplicate_pipe", "missing_elevation", "disconnected_component",
            "missing_de_pn"} <= set(_codes(f))  # fmt: skip


def test_disconnected_component_names_its_nodes():
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, _j()),
         ("B", "junction", 500, 0, _j()), ("C", "junction", 600, 0, _j()),
         ("D", "junction", 700, 0, _j())],
        [("R", "A"), ("B", "C"), ("C", "D")],
    )  # fmt: skip
    (fail,) = topology.failures(topology.check(p))
    assert fail.code == "disconnected_component" and fail.severity == "failure"
    assert fail.objects == [ids["B"], ids["C"], ids["D"]]
    assert "3 nœuds : N3, N4, N5" in fail.message
    assert fail.location == (X0 + 500, Y0) and fail.action is None and fail.fix


def test_isolated_node_and_delete_fix():
    p, ids = _net([("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, _j()),
                   ("X", "junction", 300, 300, _j())], [("R", "A")])  # fmt: skip
    f = topology.check(p)
    assert _codes(f) == ["isolated_node"]
    fixed = topology.apply_fix(p, f[0].action).project
    assert ids["X"] not in fixed.nodes and _codes(topology.check(fixed)) == []
    assert fixed.history[-1].action == "delete" and fixed.history[-1].target == ids["X"]
    with pytest.raises(ValueError, match="suppression refusée"):
        topology.delete_node(p, ids["A"])


def test_dangling_end_04m_warning_and_merge_fix():
    # R - A - B; A -> F -> E with E 0.4 m from B (snap 0.5 m)
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, _j()),
         ("B", "junction", 200, 0, _j(85)), ("F", "junction", 300, 100, _j(87)),
         ("E", "junction", 200.4, 0, {})],
        [("R", "A"), ("A", "B"), ("A", "F"), ("F", "E")],
    )  # fmt: skip
    f = topology.check(p)
    assert _codes(f) == ["missing_elevation", "dangling_end"]
    d = next(x for x in f if x.code == "dangling_end")
    assert d.severity == "warning" and d.objects == [ids["E"], ids["B"]]
    assert "0.40 m de N3" in d.message and d.step.check.lhs == pytest.approx(0.4, rel=1e-6)
    assert d.action.kind == "merge_nodes" and d.action.args == {"keep": ids["B"], "drop": ids["E"]}
    fixed, steps = topology.apply_fix(p, d.action)
    assert _codes(topology.check(fixed)) == []
    fe = _pid(fixed, ids["F"], ids["B"])
    assert fixed.pipes[fe].to_node == ids["B"]
    # hand: F (300, 100) -> B (200, 0) = 100 * sqrt(2) = 141.42 m (was sqrt(99.6^2 + 100^2))
    assert fixed.pipes[fe].length_m == pytest.approx(141.42, rel=0.01)
    assert steps[0].id == f"M13.PIPE.{fe}.L_geom"
    assert steps[0].value == pytest.approx(141.421, rel=1e-4)
    new = fixed.history[len(p.history) :]
    assert [(c.target, c.action, c.field) for c in new] == [
        (fe, "set", "to_node"), (fe, "set", "vertices"), (fe, "set", "length_geom_m"),
        (ids["E"], "delete", "*"),
    ]  # fmt: skip
    assert all(c.by == topology.BY for c in new)
    assert m.from_json(m.to_json(fixed)) == fixed


def test_duplicate_nodes_merge_copies_missing_values():
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, {}),
         ("D", "junction", 100.005, 0, {"elevation_m": 91.0, "demand_m3_s": 0.002}),
         ("C", "junction", 100, 100, _j())],
        [("R", "A"), ("C", "D"), ("A", "C", [(150, 50)])],
    )  # fmt: skip
    f = topology.check(p)
    dup = next(x for x in f if x.code == "duplicate_node")
    assert dup.severity == "failure" and set(dup.objects) == {ids["A"], ids["D"]}
    assert dup.action.args == {"keep": ids["A"], "drop": ids["D"]}  # A: 2 links, D: 1
    fixed = topology.apply_fix(p, dup.action).project
    a = fixed.nodes[ids["A"]]
    assert a.props["elevation_m"].value == 91.0 and a.props["demand_m3_s"].value == 0.002
    assert _codes(topology.check(fixed)) == []


def test_zero_length_and_short_pipes():
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("A", "junction", 100, 0, _j()),
         ("Z", "junction", 100, 0, _j()), ("S", "junction", 100, 0.6, _j())],
        [("R", "A"), ("A", "Z"), ("A", "S")],
    )  # fmt: skip
    f = topology.check(p)
    assert sorted(_codes(f)) == ["short_pipe", "zero_length_pipe"]
    z = next(x for x in f if x.code == "zero_length_pipe")
    s = next(x for x in f if x.code == "short_pipe")
    assert z.severity == "failure" and s.severity == "warning"
    assert s.step.check.lhs == pytest.approx(0.6, rel=0.01)
    fixed = topology.apply_fix(p, z.action).project
    assert _pid(p, ids["A"], ids["Z"]) not in fixed.pipes and ids["Z"] not in fixed.nodes
    assert _codes(topology.check(fixed)) == ["short_pipe"]


def test_study_length_hides_a_zero_geometric_length():
    p = m.new_project("inp", local=True)
    p, a, _ = m.add_node(p, "reservoir", xy=(0.0, 0.0), props={"head_m": 50.0})
    p, b, _ = m.add_node(p, "junction", xy=(0.0, 0.0), props=_j())
    p, _, _ = m.add_pipe(p, a, b, length_study_m=250.0, **SEC)
    assert "zero_length_pipe" not in _codes(topology.check(p))


def test_node_on_pipe_and_split_at_node():
    # R (0,0) - B (200,0); R -> A (100,100) -> T (100, 0.3): T lies 0.3 m off the pipe R-B
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("B", "junction", 200, 0, _j()),
         ("A", "junction", 100, 100, _j()), ("T", "junction", 100, 0.3, _j())],
        [("R", "B"), ("R", "A"), ("A", "T")],
    )  # fmt: skip
    f = topology.check(p)
    assert _codes(f) == ["node_on_pipe"]
    rb = _pid(p, ids["R"], ids["B"])
    assert f[0].action.args == {"pipe": rb, "node": ids["T"]}
    assert f[0].step.check.lhs == pytest.approx(0.3, rel=1e-6)
    fixed, steps = topology.apply_fix(p, f[0].action)
    assert len(fixed.pipes) == 4 and fixed.pipes[rb].to_node == ids["T"]
    tail = next(q for q in fixed.pipes.values() if q.from_node == ids["T"])
    assert tail.to_node == ids["B"] and tail.de_mm == p.pipes[rb].de_mm
    # hand: sqrt(100^2 + 0.3^2) = 100.00045 m each
    assert fixed.pipes[rb].length_m == pytest.approx(100.00045, rel=1e-6)
    assert tail.length_m == pytest.approx(100.00045, rel=1e-6)
    assert _codes(topology.check(fixed)) == []
    assert any(c.target == tail.id and c.action == "create" for c in fixed.history)


def test_split_pipe_at_point_creates_junction_interpolated():
    p, ids = _net([("R", "reservoir", 0, 0, _res(100.0)), ("B", "junction", 200, 0, _j(80.0))],
                  [("R", "B")])  # fmt: skip
    rb = _pid(p, ids["R"], ids["B"])
    p = m.set_value(p, rb, "length_study_m", 300.0)
    fixed, steps = topology.split_pipe(p, rb, (X0 + 50.0, Y0 + 2.0))
    new_node = next(n for n in fixed.nodes.values() if n.id not in ids.values())
    assert new_node.kind == "junction" and (new_node.point.x, new_node.point.y) == (X0 + 50, Y0)
    # hand: z = 100 + (80 - 100) * 50 / 200 = 95 m; lengths 50 / 150, study 75 / 225 m
    assert new_node.props["elevation_m"].value == pytest.approx(95.0, rel=0.01)
    assert new_node.props["elevation_m"].source == "calc"
    assert steps[0].id == f"M13.TOPO.split.{rb}.z" and steps[0].value == pytest.approx(95.0)
    head = fixed.pipes[rb]
    tail = next(q for q in fixed.pipes.values() if q.id != rb)
    assert head.length_geom_m.value == pytest.approx(50.0) and tail.length_geom_m.value == \
        pytest.approx(150.0)  # fmt: skip
    assert head.length_m == pytest.approx(75.0) and tail.length_m == pytest.approx(225.0)
    assert tail.name == "P2" and tail.name_auto
    with pytest.raises(ValueError, match="extrémité"):
        topology.split_pipe(p, rb, (X0, Y0))


def test_crossing_overlap_and_duplicate_pipe():
    # R-B along y = 0; C (100, -50) - D (100, 50) crosses it at (100, 0) without node
    p, ids = _net(
        [("R", "reservoir", 0, 0, _res()), ("B", "junction", 200, 0, _j()),
         ("C", "junction", 100, -50, _j()), ("D", "junction", 100, 50, _j())],
        [("R", "B"), ("R", "C"), ("C", "D")],
    )  # fmt: skip
    f = topology.check(p)
    assert _codes(f) == ["crossing_without_node"]
    assert f[0].severity == "warning" and f[0].action is None
    assert f[0].location == pytest.approx((X0 + 100, Y0))
    # S (50, 50) -> (50, 0) -> (150, 0) -> T (150, 50): 100 m along R-B
    p2, ids2 = _net(
        [("R", "reservoir", 0, 0, _res()), ("B", "junction", 200, 0, _j()),
         ("S", "junction", 50, 50, _j()), ("T", "junction", 150, 50, _j())],
        [("R", "B"), ("R", "S"), ("S", "T", [(50, 0), (150, 0)])],
    )  # fmt: skip
    f2 = topology.check(p2)
    assert _codes(f2) == ["overlapping_pipes"]
    assert f2[0].step.check.lhs == pytest.approx(100.0, rel=0.01)
    # same pipe twice: failure, delete fix
    p3, _, _ = m.add_pipe(p2, ids2["B"], ids2["R"], **SEC)
    f3 = topology.check(p3)
    dup = next(x for x in f3 if x.code == "duplicate_pipe")
    fixed = topology.apply_fix(p3, dup.action).project
    assert len(fixed.pipes) == 3 and _codes(topology.check(fixed)) == ["overlapping_pipes"]
    assert fixed.history[-1].action == "delete"


def test_data_checks_missing_de_pn_elevation_jump_demand_at_supply():
    p = m.new_project("data")
    p, r, _ = m.add_node(p, "reservoir", xy=(X0, Y0), props={"head_m": 160.0})  # no elevation
    p, a, _ = m.add_node(p, "junction", xy=(X0 + 100, Y0), props=_j(140.0))
    p, t, _ = m.add_node(p, "tank", xy=(X0 + 200, Y0))  # no elevation: failure
    p, _, _ = m.add_pipe(p, r, a)  # DEMO DE / PN
    p, _, _ = m.add_pipe(p, a, t, **SEC)
    f = topology.check(p)
    assert sorted(_codes(f)) == ["missing_de_pn", "missing_elevation"]
    assert next(x for x in f if x.code == "missing_elevation").objects == [t]
    p = m.set_value(p, t, "elevation_m", 100.0)
    jump = [x for x in topology.check(p) if x.code == "elevation_jump"]
    assert len(jump) == 1 and jump[0].step.check.lhs == pytest.approx(40.0)  # 140 - 100 > 30
    bad = m.Node.model_construct(
        **{
            **p.nodes[t].__dict__,
            "props": {
                **p.nodes[t].props,
                "demand_m3_s": m.Sourced(value=0.001, unit="m3/s", source="user"),
            },
        }
    )
    q = p.model_copy(update={"nodes": {**p.nodes, t: bad}})
    assert "demand_at_supply" in _codes(topology.check(q))


def test_units_rule_hand_ratios():
    assert units.flow_mismatch(0.036, 0.010) == pytest.approx((3.6, "m3/h", "L/s", 3.6))
    assert units.flow_mismatch(0.010 / 3.6, 0.010)[1:3] == ("L/s", "m3/h")
    assert units.flow_mismatch(10.0, 0.010)[1:3] == ("L/s", "m3/s")  # x 1000: L/s read as m3/s
    assert units.flow_mismatch(0.0101, 0.010) is None  # 1 % < 2 %
    assert units.flow_mismatch(0.020, 0.010) is None  # x 2: not a unit factor
    assert units.to_si(36.0, "m3/h", "demand_m3_s") == pytest.approx(0.01)
    assert units.to_si(864.0, "m3/j", "yield_m3_s") == pytest.approx(0.01)
    assert units.to_si(5.0, "kW", "power_w") == pytest.approx(5000.0)
    with pytest.raises(ValueError, match="non acceptée"):
        units.to_si(1.0, "L/s", "elevation_m")


def test_every_field_has_a_unit_and_mismatch_found():
    table = units.field_table()
    assert {(r.owner, r.field) for r in table} >= {
        ("node:junction", "demand_m3_s"),
        ("pipe", "de_mm"),
        ("zone", "population"),
    }
    demand = next(r for r in table if r.field == "demand_m3_s")
    assert (demand.si_unit, demand.display_unit, demand.display_factor) == ("m3/s", "L/s", 1000.0)
    bad = [x for x in topology.check(pains.units_project(True)) if x.code == "units_mismatch"]
    assert len(bad) == 1 and bad[0].severity == "failure"
    assert "3.6 × demande déclarée" in bad[0].message and "m3/h saisies comme des L/s" in \
        bad[0].message  # fmt: skip
    assert _codes(topology.check(pains.units_project(False))) == []


# --------------------------------------------------------------------------- #
# Automatic names
# --------------------------------------------------------------------------- #


def _tree():
    """R - A - B - C (main), A - D (branch); created in scrambled order."""
    return _net(
        [("D", "junction", 100, 100, _j()), ("C", "junction", 300, 0, _j()),
         ("A", "junction", 100, 0, _j()), ("R", "reservoir", 0, 0, _res()),
         ("B", "junction", 200, 0, _j())],
        [("A", "D"), ("B", "C"), ("R", "A"), ("A", "B")],
    )  # fmt: skip


def test_renumber_flow_order_main_line_first():
    p, ids = _tree()
    assert p.nodes[ids["R"]].name == "N4"
    out = naming.renumber(p, at="2026-12-08T10:00")
    names = {k: out.nodes[v].name for k, v in ids.items()}
    assert names == {"R": "N1", "A": "N2", "B": "N3", "C": "N4", "D": "N5"}
    pipes = {(out.nodes[q.from_node].name, out.nodes[q.to_node].name): q.name
             for q in out.pipes.values()}  # fmt: skip
    assert pipes == {("N1", "N2"): "P1", ("N2", "N3"): "P2", ("N3", "N4"): "P3",
                     ("N2", "N5"): "P4"}  # fmt: skip
    renamed = [c for c in out.history[len(p.history) :]]
    assert all(c.field == "name" and c.at == "2026-12-08T10:00" for c in renamed)
    assert naming.renumber(out).history == out.history  # stable: nothing to rename
    # the next drawn object gets a free name
    q, nid, _ = m.add_node(out, "junction", xy=(X0 + 400, Y0))
    assert q.nodes[nid].name == "N6" and not naming.duplicates(q)


def test_renumber_zone_prefix_kept_names_loops_and_islands():
    p, ids = _tree()
    p, _, _ = m.add_zone(p, polygon_xy=[(X0 + 50, Y0 + 50), (X0 + 150, Y0 + 50),
                                        (X0 + 150, Y0 + 150), (X0 + 50, Y0 + 150)],
                         name_prefix="H")  # fmt: skip
    # an imported node named "N3" keeps its name; generated names skip it
    p, k, _ = m.add_node(p, "junction", xy=(X0 + 300, Y0 + 100), props=_j(), name="N3",
                         source="import", by="import")  # fmt: skip
    p, _, _ = m.add_pipe(p, ids["C"], k, **SEC)
    p, _, _ = m.add_pipe(p, k, ids["D"], **SEC)  # closes a loop A-B-C-K-D
    p, i1, _ = m.add_node(p, "junction", xy=(X0 + 900, Y0), props=_j())  # island
    p, i2, _ = m.add_node(p, "junction", xy=(X0 + 950, Y0), props=_j())
    p, _, _ = m.add_pipe(p, i2, i1, **SEC)
    out = naming.renumber(p)
    n = {key: out.nodes[v].name for key, v in ids.items()}
    assert n["D"] == "H1" and out.nodes[k].name == "N3" and not out.nodes[k].name_auto
    assert [n["R"], n["A"], n["B"], n["C"]] == ["N1", "N2", "N4", "N5"]
    assert (out.nodes[i1].name, out.nodes[i2].name) == ("N6", "N7")
    assert not naming.duplicates(out)
    ad = out.pipes[_pid(out, ids["A"], ids["D"])]
    assert ad.name.startswith("PH")
    # hand: ranks R0 A1 D2 K3 B4 C5 (D before B: equal subtrees, lower id); a pipe takes the rank
    # of its later end: D-K -> K (outside the zone) = P2
    assert out.pipes[_pid(out, k, ids["D"])].name == "P2"
    full = naming.renumber(p, include_kept=True)
    assert full.nodes[k].name_auto and not naming.duplicates(full)


def test_two_sources_numbered_first_and_deterministic():
    p, ids = _net(
        [("A", "junction", 100, 0, _j()), ("S", "source", 200, 0, _j()),
         ("R", "reservoir", 0, 0, _res())],
        [("R", "A"), ("A", "S")],
    )  # fmt: skip
    order = naming.flow_order(p)
    # source before reservoir (config order); A is fed from S (first root), R comes after
    assert order == [ids["S"], ids["A"], ids["R"]]
    assert naming.new_names(p) == naming.new_names(p.model_copy())


# --------------------------------------------------------------------------- #
# 500 pipes (spec_M13 §10) and ref_09 adapters
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def net500():
    return pains.network_500()


def test_500_pipes_named_and_checked(net500):
    assert len(net500.pipes) == 500 and len(net500.nodes) == 501
    out = naming.renumber(net500)
    assert not naming.duplicates(out)
    assert _codes(topology.check(out)) == []
    assert pains.auto_naming_500_pipes() is None


@pytest.mark.timing
def test_500_pipes_checks_under_one_second(net500):
    t = time.perf_counter()
    findings = topology.check(net500)
    t_check = time.perf_counter() - t
    t = time.perf_counter()
    naming.renumber(net500)
    t_name = time.perf_counter() - t
    assert len(findings) == 1
    assert t_check < 1.0, f"checks {t_check:.3f} s"
    assert t_name < 1.0, f"renumber {t_name:.3f} s"


def test_ref09_topology_and_pains_adapters_green():
    out = m13_topology_adapter({})
    keys = [
        "disconnected_component_found",
        "dangling_end_found",
        "duplicate_nodes_found",
        "zero_length_pipe_found",
        "missing_elevation_found",
        "clean_network_passes",
    ]
    assert {k: out[k] for k in keys} == dict.fromkeys(keys), out
    assert all(k in out["_notes"] for k in keys)
    pains_out = m13_pains_adapter({})
    assert pains_out["auto_naming_500_pipes"] is None
    assert pains_out["units_explicit"] is None
    assert math.isclose(units.to_si(10.0, "L/s", "demand_m3_s"), 0.01)
