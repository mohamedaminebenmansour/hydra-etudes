"""M11 network (spec_M11 §2.4): tree solver by hand, Chaâmba study (private data), Studio route.

The Chaâmba files (data/real/chaamba/) are read at run time only: tests that need them skip.
"""

import csv
import http.client
import json
import threading
import time

import pytest
import uvicorn

from hydra_etudes import api, validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import epanet
from hydra_etudes.m11_etude_aep.network import (
    FlowCriteria,
    HazenWilliams,
    Node,
    Pipe,
    PnRule,
    PressureCriteria,
    flow_checks,
    orient,
    pipe_classes,
    solve_tree,
)
from hydra_etudes.m11_etude_aep.project import exponent_variants, hazen_williams, run_network
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT

REL = 0.01
CFG = load_config("etude_aep")
TEXTS = load_config("ui_fr")["etude_aep"]
CHAAMBA = ETUDE_ROOT / "chaamba"
private = pytest.mark.skipif(
    not (CHAAMBA / "nodes.csv").is_file() or not (CHAAMBA / "pipes.csv").is_file(),
    reason="données privées absentes",
)

# Tiny tree: R -> A (P1), A -> B (P2), A -> C (P3, listed from C to A)
HW = HazenWilliams(k=10.67, n=1.852, n_d=4.87)
NODES = [
    Node(id="R", type="reservoir", elevation_m=100.0),
    Node(id="A", type="junction", elevation_m=90.0),
    Node(id="B", type="junction", elevation_m=80.0, demand_m3_s=0.002),
    Node(id="C", type="junction", elevation_m=95.0, demand_m3_s=0.001),
]
PIPES = [
    Pipe(id="1", from_node="R", to_node="A", length_m=1000.0, diam_int_m=0.10, hw_c=100.0),
    Pipe(id="2", from_node="A", to_node="B", length_m=500.0, diam_int_m=0.08, hw_c=100.0),
    Pipe(id="3", from_node="C", to_node="A", length_m=200.0, diam_int_m=0.05, hw_c=100.0),
]


@pytest.fixture(scope="module")
def tree():
    return solve_tree(NODES, PIPES, "R", 150.0, HW, "dyn", PressureCriteria(min_m=50.0, max_m=50.0))


def test_flows_and_velocities_by_hand(tree):
    """Q1 = 2 + 1 = 3 L/s; Q2 = 2 L/s; Q3 = -1 L/s (pipe listed against the flow).
    V1 = 4 x 0.003 / (pi x 0.1^2) = 0.3820 m/s; V2 = 0.008 / (pi x 0.0064) = 0.3979 m/s;
    V3 = 0.004 / (pi x 0.0025) = 0.5093 m/s."""
    res, _ = tree
    assert res.pipes["1"].Q_m3_s == pytest.approx(0.003, rel=REL)
    assert res.pipes["2"].Q_m3_s == pytest.approx(0.002, rel=REL)
    assert res.pipes["3"].Q_m3_s == pytest.approx(-0.001, rel=REL)
    assert (res.pipes["3"].upstream, res.pipes["3"].downstream) == ("A", "C")
    assert res.pipes["1"].V_m_s == pytest.approx(0.3820, rel=REL)
    assert res.pipes["2"].V_m_s == pytest.approx(0.3979, rel=REL)
    assert res.pipes["3"].V_m_s == pytest.approx(0.5093, rel=REL)


def test_head_losses_hgl_pressures_by_hand(tree):
    """C^1.852 = 100^1.852 = 5058.2.
    P1: 0.003^1.852 = 2.1263e-5, 0.1^4.87 = 1.3490e-5
        J = 10.67 x 2.1263e-5 / (5058.2 x 1.3490e-5) = 3.325e-3 m/m; dH = 3.325 m
    P2: J = 4.652e-3 m/m, dH = 4.652e-3 x 500 = 2.326 m
    P3: J = 12.71e-3 m/m, dH = 12.71e-3 x 200 = 2.542 m
    H_A = 150 - 3.325 = 146.675 -> P = 56.68 m; H_B = 144.349 -> P = 64.35 m;
    H_C = 144.133 -> P = 49.13 m; reservoir P = 150 - 100 = 50 m."""
    res, _ = tree
    assert res.pipes["1"].J_m_m == pytest.approx(3.325e-3, rel=REL)
    assert res.pipes["2"].dH_m == pytest.approx(2.326, rel=REL)
    assert res.pipes["3"].dH_m == pytest.approx(2.542, rel=REL)
    assert res.nodes["A"].H_m == pytest.approx(146.675, rel=REL)
    assert res.nodes["A"].P_m == pytest.approx(56.68, rel=REL)
    assert res.nodes["B"].P_m == pytest.approx(64.35, rel=REL)
    assert res.nodes["C"].P_m == pytest.approx(49.13, rel=REL)
    assert res.nodes["R"].P_m == pytest.approx(50.0, rel=REL)


def test_steps_and_checks(tree):
    """min 50 m at the demand nodes (B 64.35 ok, C 49.13 fails), max 50 m elsewhere (A fails);
    no check at the reservoir."""
    res, steps = tree
    by = {s.id: s for s in steps}
    assert len(by) == len(steps)
    for kind in ("Q", "V", "J", "DH"):
        assert all(f"M11.NET.dyn.{kind}.P{p}" in by for p in "123")
    for kind in ("H", "P"):
        assert all(f"M11.NET.dyn.{kind}.N{n}" in by for n in "RABC")
    assert by["M11.NET.dyn.Q.P1"].formula == "Q = q_N_A + Q_P_2 + Q_P_3"
    assert by["M11.NET.dyn.Q.P1"].value == pytest.approx(0.003, rel=REL)
    assert by["M11.NET.dyn.P.NB"].check.ok and by["M11.NET.dyn.P.NB"].check.rhs == 50.0
    assert not by["M11.NET.dyn.P.NC"].check.ok
    assert (
        not by["M11.NET.dyn.P.NA"].check.ok
        and by["M11.NET.dyn.P.NA"].check.criterion == "P <= P_max"
    )
    assert by["M11.NET.dyn.P.NR"].check is None
    assert res.nodes["B"].steps == ["M11.NET.dyn.H.NB", "M11.NET.dyn.P.NB"]
    assert res.pipes["2"].steps == [f"M11.NET.dyn.{k}.P2" for k in ("Q", "V", "J", "DH")]
    assert by["M11.NET.dyn.J.P1"].inputs["k"] == 10.67


def test_static_case_and_classes():
    """Demands x 0.01: losses ~0 -> pressures = H0 - z. P_stat(B) = 150 - 80 = 70 m > 60 -> PN16;
    A: 60 m, not above 60 -> PN10 (rule: strictly above). DE from the mapping."""
    stat = [n.model_copy(update={"demand_m3_s": n.demand_m3_s * 0.01}) for n in NODES]
    res, _ = solve_tree(stat, PIPES, "R", 150.0, HW, "stat")
    assert res.nodes["B"].P_m == pytest.approx(70.0, rel=REL)
    rule = PnRule(threshold_m=60.0, pn_above=16, pn_default=10)
    classes, steps = pipe_classes(PIPES, res, {100: 110, 80: 90}, rule)
    assert {k: (c.de_mm, c.pn) for k, c in classes.items()} == {
        "1": (110, 10), "2": (90, 16), "3": (None, 10),
    }  # fmt: skip
    assert classes["2"].steps == ["M11.NET.DE.P2", "M11.NET.PN.P2"]
    assert {s.id for s in steps} >= {"M11.NET.PN.P3", "M11.NET.DE.P1"}


def test_not_a_tree():
    with pytest.raises(ValueError, match="non ramifié"):
        orient(NODES, PIPES[:2], "R")
    loop = [
        *PIPES[:2],
        Pipe(id="4", from_node="B", to_node="A", length_m=1, diam_int_m=0.1, hw_c=100),
    ]
    with pytest.raises(ValueError, match="non reliés"):
        orient(NODES, loop, "R")


def test_config_exponents():
    assert hazen_williams(CFG, "default").n == pytest.approx(1.852)
    assert hazen_williams(CFG, "legacy").n == pytest.approx(1.85)
    assert CFG["projects"]["chaamba"]["hw_exponent"] == "legacy"


def test_flow_checks_by_hand(tree):
    """J (m/km): P1 3.325, P2 4.652, P3 12.71; V (m/s): 0.382, 0.398, 0.509.
    J max 4 m/km -> P2 and P3 flagged « HI »; V max 0.45 -> P3 fails; V min 0.39 -> remark P1."""
    res, _ = tree
    crit = FlowCriteria(j_max_m_km=4.0, v_max_m_s=0.45, v_min_m_s=0.39, flag="HI")
    flags, ids, steps = flow_checks(res, crit)
    assert flags == {"1": "", "2": "HI", "3": "HI"}
    by = {s.id: s for s in steps}
    j3 = by["M11.NET.dyn.JMAX.P3"]
    assert j3.value == pytest.approx(12.71, rel=REL) and not j3.check.ok and "HI" in j3.note
    assert by["M11.NET.dyn.JMAX.P1"].check.ok and by["M11.NET.dyn.JMAX.P1"].note == ""
    assert not by["M11.NET.dyn.VMAX.P3"].check.ok and by["M11.NET.dyn.VMAX.P2"].check.ok
    assert by["M11.NET.dyn.VMAX.P3"].check.lhs == pytest.approx(0.5093, rel=REL)
    assert "lent" in by["M11.NET.dyn.VMAX.P1"].note and by["M11.NET.dyn.VMAX.P3"].note == ""
    assert ids["2"] == ["M11.NET.dyn.JMAX.P2", "M11.NET.dyn.VMAX.P2"]


def test_flow_checks_config():
    f = CFG["flow_checks"]
    assert f["case"] == "dynamic" and f["j_max_m_per_km"] == 10.0 and f["flag"] == "HI"
    assert f["velocity_min_m_s"] < f["velocity_max_m_s"]


def test_exponent_variants():
    """Adopted 1.85 -> the other one is 1.852 (and the reverse); a free value -> both."""
    assert list(exponent_variants(CFG, hazen_williams(CFG, "legacy"))) == ["1.852"]
    assert list(exponent_variants(CFG, hazen_williams(CFG, "default"))) == ["1.85"]
    assert list(exponent_variants(CFG, hazen_williams(CFG, 1.9))) == ["1.852", "1.85"]


def test_epanet_cross_check_by_hand(tree):
    """Invented EPANET heads: A +0.02 m, B -0.05 m, C 0, R 0 vs the solver (same exponent).
    dH total = 150 - H_C = 150 - 144.133 = 5.867 m; allowed = max(1 % x 5.867, 0.001) = 0.0587 m
    -> |-0.05| ok. Against an adopted result 0.3 m higher everywhere: B -0.35 m (shown only)."""
    res, _ = tree
    heads = {n: res.nodes[n].H_m for n in "RABC"}
    heads["A"] += 0.02
    heads["B"] -= 0.05
    shifted = res.model_copy(
        update={
            "nodes": {k: v.model_copy(update={"H_m": v.H_m + 0.3}) for k, v in res.nodes.items()}
        }
    )
    ecfg = {"max_diff_pct": 1.0, "head_resolution_m": 0.001}
    chk, steps = epanet.cross_check(heads, res, shifted, 1.852, 1.85, ecfg)
    assert chk.worst_node == "B" and chk.max_diff_m == pytest.approx(0.05, rel=REL)
    assert chk.allowed_m == pytest.approx(0.05867, rel=REL) and chk.ok
    assert chk.diff_adopted_m["B"] == pytest.approx(-0.35, rel=REL)
    by = {s.id: s for s in steps}
    assert by["M11.NET.dyn.EPA.check_ecart"].check.ok
    assert "exposants différents" in by["M11.NET.dyn.EPA.DIFF_ADOPTE.NB"].note
    assert chk.steps["A"] == [f"M11.NET.dyn.EPA.{k}.NA" for k in ("H", "DIFF", "DIFF_ADOPTE")]
    chk, _ = epanet.cross_check(heads, res, res, 1.852, 1.852, ecfg | {"max_diff_pct": 0.5})
    assert not chk.ok  # 0.05 > 0.5 % x 5.867 = 0.0293 m


def test_epanet_runs_the_tiny_tree(tree):
    """WNTR EpanetSimulator on the same data, exponent 1.852: heads of the hand calculation
    within 1 % of the losses (EPANET has its own Hazen-Williams constants)."""
    res, _ = tree
    nodes = NODES
    wn = epanet.build(nodes, PIPES, "R", 150.0, CFG["epanet"])
    heads = epanet.run_heads(wn)
    assert heads["R"] == pytest.approx(150.0)
    for n, h in {"A": 146.675, "B": 144.349, "C": 144.133}.items():
        assert abs(heads[n] - h) <= 0.01 * (150.0 - 144.133)


def test_run_network_variants_epanet_flags(roots):
    """Synthetic folder (no project.yaml): adopted 1.85, variant 1.852 without checks, EPANET in
    both cases, flow checks on the dynamic case only, no INCONSISTENT note."""
    net, steps = run_network("chaamba", roots[0] / "chaamba")
    assert list(net.variants) == ["1.852"] and set(net.variants["1.852"]) == {"dynamic", "static"}
    v = net.variants["1.852"]["dynamic"]
    assert v.case == "dynamic.HW1852"
    assert v.pipes["1"].J_m_m < net.cases["dynamic"].pipes["1"].J_m_m  # Q < 1 m3/s: n larger
    assert set(net.epanet) == {"dynamic", "static"} and all(c.ok for c in net.epanet.values())
    assert net.epanet["dynamic"].exponent_epanet == pytest.approx(1.852)
    assert net.notes == []
    ids = {s.id for s in steps}
    assert len(ids) == len(steps)
    assert not any(s.check for s in steps if ".HW1852." in s.id)
    assert "M11.NET.dynamic.JMAX.P1" in ids and "M11.NET.static.JMAX.P1" not in ids
    assert "M11.NET.dynamic.JMAX.P1" in net.cases["dynamic"].pipes["1"].steps
    assert "M11.NET.static.EPA.DIFF.N2" in net.cases["static"].nodes["2"].steps
    net2, steps2 = run_network("chaamba", roots[0] / "chaamba", run_epanet=False)
    assert net2.epanet == {} and not any(".EPA." in s.id for s in steps2)


# Chaâmba (private data) ------------------------------------------------------------------------


def _csv(name):
    with open(CHAAMBA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


@private
def test_chaamba_reproduces_the_study():
    """Exponent 1.85: pressures within 0.15 m of the annex, flows within 0.01 L/s."""
    net, steps = run_network("chaamba", CHAAMBA)
    assert net.hw.n == pytest.approx(1.85)
    assert len(net.input.nodes) == 13 and len(net.input.pipes) == 12
    for r in _csv("nodes.csv"):
        assert net.cases["dynamic"].nodes[r["node"]].P_m == pytest.approx(
            float(r["p_dyn_m"]), abs=0.15
        )
        assert net.cases["static"].nodes[r["node"]].P_m == pytest.approx(
            float(r["p_stat_m"]), abs=0.15
        )
    for r in _csv("pipes.csv"):
        q = net.cases["dynamic"].pipes[r["pipe"]].Q_m3_s * 1000
        assert q == pytest.approx(float(r["Q_dyn_l_s"]), abs=0.01)
    assert len({s.id for s in steps}) == len(steps)


@private
def test_chaamba_both_exponents_epanet_and_hi():
    """Exponent 1.852: J about 2 % lower than with 1.85 (ref_07 standard_hw_1852); EPANET
    (exponent 1.852) vs the study's HGL within 1.0 m (ref_07 epanet_cross_check), vs our solver
    1.852 within the allowed difference. « HI » = pipes whose J in the annex is above 10 m/km."""
    net, _ = run_network("chaamba", CHAAMBA)
    dyn, v = net.cases["dynamic"], net.variants["1.852"]["dynamic"]
    for pid, r in dyn.pipes.items():
        assert v.pipes[pid].J_m_m / r.J_m_m - 1 == pytest.approx(-0.02, abs=0.005)
    chk = net.epanet["dynamic"]
    assert chk.ok and chk.max_diff_m <= chk.allowed_m
    study = {r["node"]: float(r["hgl_dyn_m"]) for r in _csv("nodes.csv")}
    gaps = {n: abs(h - study[n]) for n, h in chk.heads_m.items()}
    assert max(gaps.values()) <= 1.0
    assert max(abs(d) for d in chk.diff_adopted_m.values()) == pytest.approx(0.79, abs=0.05)
    hi = {r["pipe"] for r in _csv("pipes.csv") if float(r["J_dyn_m_km"]) > 10.0}
    assert {k for k, r in dyn.pipes.items() if r.flag == "HI"} == hi == {"1", "3", "9", "11"}
    assert all(not r.flag for r in net.cases["static"].pipes.values())
    assert [n.key for n in net.notes] == ["distribution.total_length_m", "distribution.pn_rule"]


@pytest.mark.slow
@private
def test_ref_07_network_items():
    """All network items green, except pn_choice: not compared (INCONSISTENT in the study,
    `exact` in ref_07), its note gives the rule and both pipes above 100 m."""
    report = validation.run()
    items = [i for i in report.items if i.module == "m11_etude_aep.network"]
    by_block = {
        b: [i for i in items if i.block == b] for b in ("network_dynamic", "network_static")
    }
    assert len(by_block["network_dynamic"]) == 3 * 12 + 2 * 13 + 1
    assert len(by_block["network_static"]) == 13 + 1
    pn = next(i for i in items if i.key == "pn_choice")
    assert pn.result == validation.GREY
    assert "INCONSISTENT" in pn.note and "conduite 9 (nœud 2 : 100.99 m)" in pn.note
    others = [i for i in items if i.key != "pn_choice"]
    assert all(
        i.result == (validation.INFO if i.status == "info" else validation.GREEN) for i in others
    ), validation.summary_text(report)
    assert next(i for i in items if i.key == "min_pressure_node").computed == "11"
    h29 = next(i for i in items if i.key == "hgl_m.29")
    assert "EPANET (WNTR, exposant 1.852)" in h29.note and "exposant 1.852 " in h29.note


@private
def test_ref_07_alternatives_include_the_adopted_value():
    """E8 review: the M11 adapters gave only the rejected options as alternatives, so the note
    « closest to reference » named exponent 1.852 for pipe 1 (12.18 m/km, -1.73 %) although the
    adopted 1.85 is at 12.42 m/km (+0.26 %) from the study's 12.39. The adopted value is now an
    alternative too (validation convention); the usual celerity 400 m/s stays closest for the
    surge (13.77 m) and the submersible pump for the HMT (129.7 m vs 132 m)."""
    from hydra_etudes import validation_registry as vr

    dyn = vr.m11_network_adapter({"case": "dynamic", "reservoir_head_m": 774.79})
    alts = dyn["_alternatives"]["headloss_m_per_km.1"]
    assert alts["exposant 1.85 (retenu)"] == dyn["headloss_m_per_km.1"]
    note = validation._alternatives_note(alts, 12.39)
    assert note.endswith("closest to reference: exposant 1.85 (retenu)")
    p = dyn["_alternatives"]["pressure_m.18"]
    assert p["exposant 1.85 (retenu)"] == pytest.approx(dyn["pressure_m.18"], abs=1e-9)
    wh = vr.m11_water_hammer_adapter(
        {"file": "data/real/chaamba/water_hammer_envelopes.csv", "q_l_s": 1.0}
    )
    alts = wh["_alternatives"]["surge_without_protection_m"]
    assert alts["DE75 (célérité calculée, retenu)"] == wh["surge_without_protection_m"]
    assert validation._alternatives_note(alts, 13.77).endswith("DE75 (célérité 400 m/s)")
    hmt = vr.m11_pumping_adapter({})["_alternatives"]["hmt_consistency"]
    assert "DE75 colebrook (retenu)" in hmt
    assert validation._alternatives_note(hmt, 132.0).endswith("pompe immergée")


@private
def test_chaamba_pn_and_de():
    """Rule P_stat(downstream) > 100 m -> PN16. Node 24: 776.49 - 674.78 = 101.71 m (pipe 10);
    node 2: 776.49 - 675.50 = 100.99 m (pipe 9, 3 -> 2): the rule gives PN16 too, the study's
    quantities keep the whole DE90 in PN10 (difference of the study, reported, not tuned)."""
    net, _ = run_network("chaamba", CHAAMBA)
    pn16 = {k for k, c in net.classes.items() if c.pn == 16}
    assert pn16 == {"9", "10"}
    assert all(c.pn == 10 for k, c in net.classes.items() if k not in pn16)
    assert net.classes["1"].de_mm == 110 and net.classes["10"].de_mm == 63
    assert net.classes["11"].de_mm == 75 and net.classes["4"].de_mm == 90


# Studio route ----------------------------------------------------------------------------------

SYNTH_NODES = (
    "node,type,elev_m,demand_dyn_l_s,demand_stat_l_s\n"
    "11,reservoir,770.00,,\n1,junction,760.00,0.000,0.000\n"
    "2,junction,750.00,2.000,0.020\n3,junction,765.00,1.000,0.010\n"
)
SYNTH_PIPES = (
    "pipe,from_node,to_node,length_m,diam_int_mm,hw_c\n"
    "1,11,1,1000,90,120\n2,1,2,500,74,120\n3,1,3,200,51,120\n"
)


@pytest.fixture(scope="module")
def roots(tmp_path_factory):
    """(synthetic root with a 'chaamba' folder and coordinates, empty root)."""
    root = tmp_path_factory.mktemp("etude")
    d = root / "full" / "chaamba"
    d.mkdir(parents=True)
    (d / "nodes.csv").write_text(SYNTH_NODES, encoding="utf-8")
    (d / "pipes.csv").write_text(SYNTH_PIPES, encoding="utf-8")
    (d / "nodes_xy.csv").write_text(
        "node,lat,lon,placed_by,date\n2,35.75,8.85,test,2026-12-05\n", encoding="utf-8"
    )
    (root / "empty").mkdir()
    return root / "full", root / "empty"


def _serve(app):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    return srv, thread


@pytest.fixture(scope="module")
def ports(roots, tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    servers = [_serve(api.create_app(out, out / "validation", etude_root=r)) for r in roots]
    yield [s.servers[0].sockets[0].getsockname()[1] for s, _ in servers]
    for s, t in servers:
        s.should_exit = True
        t.join(10)


def ask(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    out = r.status, json.loads(r.read())
    c.close()
    return out


def test_api_network(ports, roots):
    status, d = ask(ports[0], "/api/etude/chaamba/network")
    assert status == 200
    assert set(d) == {"meta", "nodes", "pipes", "steps"}
    meta = d["meta"]
    assert meta["hw_exponent"] == pytest.approx(1.85) and meta["coordinates_available"]
    assert meta["source"] == CFG["projects"]["chaamba"]["source"] and meta["units"]["flow"] == "L/s"
    nodes = {n["id"]: n for n in d["nodes"]}
    assert set(nodes["2"]) >= {"id", "type", "elevation_m", "demand_l_s", "hgl_m", "pressure_m",
                               "lat", "lon", "steps"}  # fmt: skip
    assert (nodes["2"]["lat"], nodes["2"]["lon"]) == (35.75, 8.85) and nodes["3"]["lat"] is None
    assert nodes["2"]["demand_l_s"] == {"dynamic": 2.0, "static": 0.02}
    # same engine as the solver: H0 dynamic from the config
    net, _ = run_network("chaamba", roots[0] / "chaamba")
    assert nodes["2"]["pressure_m"]["dynamic"] == pytest.approx(net.cases["dynamic"].nodes["2"].P_m)
    assert nodes["11"]["hgl_m"] == {
        c: CFG["projects"]["chaamba"]["cases"][c]["reservoir_head_m"] for c in ("dynamic", "static")
    }
    pipes = {p["id"]: p for p in d["pipes"]}
    p1 = pipes["1"]
    assert set(p1) >= {"id", "from", "to", "length_m", "diam_int_mm", "de_mm", "pn", "flow_l_s",
                       "velocity_m_s", "headloss_m_per_km", "headloss_m", "steps"}  # fmt: skip
    assert p1["flow_l_s"]["dynamic"] == pytest.approx(3.0, rel=REL)
    assert (p1["de_mm"], p1["pn"], pipes["3"]["de_mm"]) == (110, 10, 63)
    # J in m/km = 1000 x J (m/m) of the step
    j = d["steps"]["M11.NET.dynamic.J.P1"]["value"] * 1000
    assert p1["headloss_m_per_km"]["dynamic"] == pytest.approx(j)
    for item in [*d["nodes"], *d["pipes"]]:
        assert item["steps"] and all(s in d["steps"] for s in item["steps"])
    s = d["steps"]["M11.NET.dynamic.P.N2"]
    assert {"id", "title", "formula", "substituted", "inputs", "value", "unit", "reference",
            "check", "title_fr", "links"} <= set(s)  # fmt: skip
    assert s["check"]["ok"] and s["links"].get("H") == "M11.NET.dynamic.H.N2"


def test_api_schema_view_data(ports):
    """Data of the Studio view « Réseau – Schéma »: places (layout.py, by hand in
    test_m11_studio.py), limits and classes from the config, texts from ui_fr.yaml.
    Pipes 1000 / 500 / 200 m, 2 levels: k = 1 / 1500 -> x(1) = 2/3, x(2) = 1, x(3) = 0.8."""
    _, d = ask(ports[0], "/api/etude/chaamba/network")
    meta = d["meta"]
    assert meta["labels"] == load_config("ui_fr")["etude_aep"]["schema"]
    assert meta["display"] == {
        "pressure_limits": {
            "dynamic": {"min_m": CFG["pressure_checks"]["dynamic"]["min_m"], "max_m": None},
            "static": {"min_m": None, "max_m": CFG["pressure_checks"]["static"]["max_m"]},
        },
        "velocity_classes_m_s": CFG["studio"]["velocity_classes_m_s"],
        "line_width_px_per_mm_de": CFG["studio"]["line_width_px_per_mm_de"],
    }
    assert meta["case_titles"]["static"] == CFG["projects"]["chaamba"]["cases"]["static"]["title"]
    assert meta["layout_rows"] == 2
    lay = {n["id"]: n["layout"] for n in d["nodes"]}
    assert lay["11"] == {"x": 0.0, "row": 0, "distance_m": 0.0}
    assert lay["1"]["x"] == pytest.approx(2 / 3, rel=REL) and lay["1"]["row"] == 0
    assert lay["2"]["x"] == pytest.approx(1.0, rel=REL) and lay["2"]["row"] == 0
    assert lay["3"]["x"] == pytest.approx(0.8, rel=REL) and lay["3"]["row"] == 1
    assert lay["3"]["distance_m"] == pytest.approx(1200.0)
    pipes = {p["id"]: p["layout"] for p in d["pipes"]}
    assert pipes == {
        "1": {"upstream": "11", "downstream": "1"},
        "2": {"upstream": "1", "downstream": "2"},
        "3": {"upstream": "1", "downstream": "3"},
    }


def test_api_errors(ports):
    assert ask(ports[1], "/api/etude/chaamba/network") == (
        404,
        {"detail": [TEXTS["missing_data"].format(name="chaamba")], "commands": []},
    )
    status, d = ask(ports[0], "/api/etude/inconnu/network")
    assert status == 404 and d["detail"] == [TEXTS["unknown_project"]]


@private
def test_api_real_chaamba(tmp_path):
    srv, thread = _serve(api.create_app(tmp_path, tmp_path / "validation"))
    try:
        status, d = ask(srv.servers[0].sockets[0].getsockname()[1], "/api/etude/chaamba/network")
    finally:
        srv.should_exit = True
        thread.join(10)
    assert status == 200 and len(d["nodes"]) == 13 and len(d["pipes"]) == 12
    assert d["meta"]["coordinates_available"] == (CHAAMBA / "nodes_xy.csv").is_file()
    assert {p["id"] for p in d["pipes"] if p["pn"] == 16} == {"9", "10"}
