"""M13 automatic design (spec_M13 §7, step R7): economic diameter, EPANET iterations, pressure
upsizing, cost-optimal option (M12 optimiser machinery), PN per pipe, BC / reducer proposals,
profiles -> M10 equipment / water hammer, quantities, ref_09 economic_diameter.

Hand values (tolerance 1 %, CLAUDE.md), Hazen-Williams J = 10.67 Q^n / (C^n Di^4.87), n = 1.852:
- ref_09, Q = 5 L/s, C 120: J(51) = 162.2, J(64) = 53.69, J(74) = 26.48, J(90) = 10.21 m/km;
  V = 4 Q / (pi Di²): V(64) = 1.554, V(74) = 1.163, V(90) = 0.786 m/s.
- PE100 C 150, PN 10 (SDR17): Di = DE - 2 e: DE 110 -> 96.8, DE 125 -> 110.2, DE 160 -> 141.0,
  DE 90 -> 79.2, DE 75 -> 66.0, DE 63 -> 55.4 mm.
  Tree (R head 135 -> N2 10 L/s through P1 1000 m; N2 -> N3 4 L/s P2 1000 m; N2 -> N4 2 L/s P3
  800 m): P1: J(110) = 17.09 > 10 m/km, J(125) = 9.09 -> DE 125; P2: J(75) = 20.22, J(90) = 8.32
  -> DE 90; P3: J(63) = 13.14, J(75) = 5.60 -> DE 75.
- Pressure upsizing (R head 122): P_N3 = 122 - 9.09 - 8.32 - 100 = 4.6 m < 10 m; P1 has the
  largest head loss: DE 160, dH' = 9.09 (110.2 / 141.0)^4.87 = 2.74 m -> P_N3 = 10.9 m.
- PN (gamma_w 10 kN/m3, cover 0.8 m, R head 300): J at z 220: P_stat = 300 - 219.2 = 80.8 m =
  808 kPa <= 1000 -> PN 10; z 180: 120.8 m = 1208 kPa > 1000 -> PN 16.
- BC (R 290 / head 300 -> J z 50, 2000 m): 250.8 m > PN 20 (200 m, highest of the catalogue):
  axis level of the limit 300 - 200 = 100 m, ground 100.8 m at PK (290 - 100.8) / 240 x 2000
  = 1576.7 m, BC water level 100.8 + 1.5 = 102.3 m; service reducer 50 + 60 = 110 m.
- Quantities DE 90 PN 10, L = 1200 m: L_cde = 1260 m; m = pi (0.090 - 0.0054) 0.0054 x 955 =
  1.3706 kg/m, M = 1727.0 kg; V_d = 0.6 x (0.8 + 0.09) x 1200 = 640.8 m3; equipment 1 ventouse
  900 + 1 vidange 1100 + 2 regards x 700 = 3400 TND (DEMO).
"""

import math
import time

import pytest

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import equipment as m10_equipment
from hydra_etudes.m10_reseau.profile import Profile, ProfilePoint
from hydra_etudes.m13_reseau import design, pains
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.validation_registry import (
    ECONOMIC_CASES,
    economic_case_limits,
    get_adapter,
    m13_economic_diameter_adapter,
)

REL = 0.01
CFG = load_config("network_design")
REF09 = {"Q_l_s": 5.0, "catalogue_internal_mm": [51, 64, 74, 90], "hw_c": 120,
         "hw_exponent": 1.852, "v_min_m_s": 0.3}  # fmt: skip


def hw_j(q: float, c: float, d: float, n: float = 1.852) -> float:
    return 10.67 * q**n / (c**n * d**4.87)


def tree(head: float = 135.0) -> m.Project:
    p = m.new_project("arbre", local=True)
    p, r, _ = m.add_node(p, "reservoir", xy=(0, 0), props={"elevation_m": 100.0, "head_m": head})
    p, a, _ = m.add_node(p, "junction", xy=(1000, 0), props={"elevation_m": 95.0,
                                                             "demand_m3_s": 0.004})  # fmt: skip
    p, b, _ = m.add_node(p, "junction", xy=(2000, 0), props={"elevation_m": 100.0,
                                                             "demand_m3_s": 0.004})  # fmt: skip
    p, d, _ = m.add_node(p, "junction", xy=(1000, 800), props={"elevation_m": 98.0,
                                                               "demand_m3_s": 0.002})  # fmt: skip
    for x, y in ((r, a), (a, b), (a, d)):
        p, _, _ = m.add_pipe(p, x, y, de_mm=110, pn_bar=10, material="PE100")
    return p


def single(z_end: float, length: float = 1000.0, q: float = 0.002) -> tuple[m.Project, str]:
    p = m.new_project("une conduite", local=True)
    p, r, _ = m.add_node(p, "reservoir", xy=(0, 0), props={"elevation_m": 290.0, "head_m": 300.0})
    p, j, _ = m.add_node(p, "junction", xy=(length, 0), props={"elevation_m": z_end,
                                                               "demand_m3_s": q})  # fmt: skip
    p, pid, _ = m.add_pipe(p, r, j, de_mm=110, pn_bar=10, material="PE100")
    return p, pid


def by_name(project: m.Project, name: str) -> m.Pipe:
    return next(p for p in project.pipes.values() if p.name == name)


@pytest.fixture(scope="module")
def tree_dd():
    return design.design_diameters(tree())


@pytest.fixture(scope="module")
def upsized():
    return design.design(tree(122.0))


# --------------------------------------------------------------------------- #
# 1. Economic diameter (pure), ref_09 cases by hand
# --------------------------------------------------------------------------- #


def test_hand_values_of_the_ref09_catalogue():
    q = 0.005
    for d, j in ((0.090, 10.21), (0.074, 26.48), (0.064, 53.69)):
        assert hw_j(q, 120, d) * 1000 == pytest.approx(j, rel=REL)
    assert 4 * q / (math.pi * 0.064**2) == pytest.approx(1.554, rel=REL)


@pytest.mark.parametrize(("j_max_km", "expected"), [(12, 90), (30, 74), (60, 74), (5, None)])
def test_economic_diameter_ref09_cases(j_max_km, expected):
    r = design.economic_diameter(0.005, [51, 64, 74, 90], 120, 1.852, 0.3, 1.5, j_max_km / 1000)
    assert r.di_mm == expected
    assert r.found == (expected is not None)
    c74 = next(c for c in r.candidates if c.di_mm == 74)
    assert c74.J_m_per_m * 1000 == pytest.approx(26.48, rel=REL)
    assert c74.V_m_s == pytest.approx(1.163, rel=REL)


def test_economic_diameter_reasons_in_french():
    r = design.economic_diameter(0.005, [51, 64, 74, 90], 120, 1.852, 0.3, 1.5, 0.060)
    assert r.reason.startswith("Di 74 mm retenu")
    assert "Di 64 mm donnait V = 1,55 m/s > 1,5 m/s" in r.reason  # J 53.7 <= 60 but V too high
    r = design.economic_diameter(0.005, [51, 64, 74, 90], 120, 1.852, 0.3, 1.5, 0.012)
    assert "Di 74 mm donnait J = 26,48 m/km > 12 m/km" in r.reason


def test_economic_diameter_explicit_failure_with_best_candidate():
    r = design.economic_diameter(0.005, [90, 51, 74, 64], 120, 1.852, 0.3, 1.5, 0.005)
    assert r.index is None and r.di_mm is None
    assert r.adopted.di_mm == 90  # closest to the criteria: J 10.21 vs 5 m/km
    assert "Aucun diamètre" in r.reason and "meilleur candidat Di 90 mm" in r.reason
    assert [c.di_mm for c in r.candidates] == [51, 64, 74, 90]  # sorted
    # very small flow: V < V_min everywhere -> best = smallest diameter
    r = design.economic_diameter(0.0001, [51, 64, 74, 90], 120, 1.852, 0.3, 1.5, 0.010)
    assert r.index is None and r.adopted.di_mm == 51


def test_ref09_adapter_and_validation_items_green():
    out = m13_economic_diameter_adapter(REF09)
    assert {k: out[k] for k in ECONOMIC_CASES} == {
        "case_Jmax_12_Vmax_1_5": 90, "case_Jmax_30_Vmax_1_5": 74,
        "case_Jmax_60_Vmax_1_5": 74, "case_Jmax_5": None,
    }  # fmt: skip
    assert economic_case_limits("case_Jmax_12_Vmax_1_5", 9.9) == (0.012, 1.5)
    assert economic_case_limits("case_Jmax_5", 1.5) == (0.005, 1.5)
    assert get_adapter("m13_reseau.economic_diameter") is m13_economic_diameter_adapter
    _, _, blocks = validation.load_reference(validation.REFERENCE_DIR / "ref_09_reseau_carte.yaml")
    block = next(b for b in blocks if b.name == "economic_diameter")
    assert block.inputs == REF09
    items = validation.evaluate_block(block, get_adapter(block.module))
    assert len(items) == 4 and all(i.result == validation.GREEN for i in items)


# --------------------------------------------------------------------------- #
# 2. Network: EPANET iterations, pressure upsizing
# --------------------------------------------------------------------------- #


def test_iterations_converge_on_a_tree(tree_dd):
    dd, steps = tree_dd
    assert dd.converged and dd.n_iterations == 2 and dd.pressures_ok and not dd.upsizing
    first = {r.pipe: (r.de_before_mm, r.de_after_mm) for r in dd.iterations if r.iteration == 1}
    assert first == {"P1": (110, 125), "P2": (110, 90), "P3": (110, 75)}
    assert all(r.de_before_mm == r.de_after_mm for r in dd.iterations if r.iteration == 2)
    p1 = next(r for r in dd.iterations if r.pipe == "P1" and r.iteration == 1)
    assert p1.Q_m3_s == pytest.approx(0.010, rel=1e-6)
    assert p1.J_m_per_m == pytest.approx(hw_j(0.010, 150, 0.1102), rel=REL)
    assert p1.J_m_per_m * 1000 == pytest.approx(9.09, rel=REL)
    assert "DE 110 donnait J = 17,09 m/km > 10 m/km" in p1.reason
    eco = {s.id: s for s in steps if s.id.startswith("M13.DESIGN.ECO.it1.")}
    assert eco["M13.DESIGN.ECO.it1.P2"].value == 90 and "DE 75 donnait" in eco[
        "M13.DESIGN.ECO.it1.P2"].note  # fmt: skip
    conv = next(s for s in steps if s.id == "M13.DESIGN.ECO.CONV")
    assert conv.check is not None and conv.check.ok
    # the model carries the new sections, Di from the catalogue, history by "design"
    pr = dd.project
    assert design._de(by_name(pr, "P1")) == 125 and design._di(by_name(pr, "P1")) == pytest.approx(
        0.1102)  # fmt: skip
    assert any(c.by == "design" and c.field == "de_mm" for c in pr.history)


def test_iterations_converge_on_a_loop():
    p = m.new_project("maille", local=True)
    p, r, _ = m.add_node(p, "reservoir", xy=(0, 0), props={"elevation_m": 100.0, "head_m": 140.0})
    ids = [r]
    for x, y, q in ((500, 0, 0.003), (1000, 0, 0.004), (1000, 500, 0.003), (500, 500, 0.002)):
        p, n, _ = m.add_node(p, "junction", xy=(x, y), props={"elevation_m": 100.0,
                                                              "demand_m3_s": q})  # fmt: skip
        ids.append(n)
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 4), (4, 1)):
        p, _, _ = m.add_pipe(p, ids[a], ids[b], de_mm=110, pn_bar=10, material="PE100")
    dd, _ = design.design_diameters(p)
    assert dd.valid and dd.converged and dd.n_iterations <= int(CFG["design"]["iteration_limit"])
    last = max(r.iteration for r in dd.iterations)
    assert all(r.de_before_mm == r.de_after_mm for r in dd.iterations if r.iteration == last)


def test_pressure_driven_upsizing(upsized):
    res, steps = upsized
    up = res.diameters.upsizing
    assert [(r.pipe, r.de_before_mm, r.de_after_mm, r.node) for r in up] == [
        ("P1", 125, 160, "N3")]  # fmt: skip
    k = 1.0 + CFG["design"]["minor_loss_pct"] / 100.0  # minor losses of the shared criteria (C5)
    assert up[0].pressure_m == pytest.approx(122 - (9.09 + 8.32) * k - 100, abs=0.1)
    assert up[0].dH_before_m == pytest.approx(9.09 * k, rel=REL)
    assert up[0].dH_after_m == pytest.approx(9.09 * k * (110.2 / 141.0) ** 4.87, rel=REL)
    assert up[0].dH_after_m == pytest.approx(2.74 * k, rel=REL)
    s = next(x for x in steps if x.id == "M13.DESIGN.UP1.P1.DE160")
    assert s.title.startswith("DE 160 retenu pour P1 : pression au nœud N3 = 3,")
    assert res.peak.nodes["N3"].pressure_m == pytest.approx(122 - (2.74 + 8.32) * k - 100, abs=0.1)
    assert res.diameters.pressures_ok and res.ok
    chk = next(x for x in steps if x.id == "M13.DESIGN.CHK.P_MIN.N3")
    assert chk.check is not None and chk.check.ok


# --------------------------------------------------------------------------- #
# 3. Cost-optimal option (M12 optimiser machinery)
# --------------------------------------------------------------------------- #


def test_cost_ranking_compliant_only(upsized):
    res, steps = upsized
    o = res.optimisation
    # with the 5 % minor losses (C5) P3 also feeds a node near p_min: varied too
    assert o is not None and set(o.axes) == {"P1", "P2", "P3"}
    assert o.n_evaluated >= len(o.options) and o.n_compliant < o.n_evaluated
    assert o.rejected.get("P_MIN", 0) >= 1  # e.g. P1 DE 125 + P2 DE 110: N3 below 10 m
    costs = [x.cost for x in o.options]
    assert costs == sorted(costs) and o.best_cost == costs[0]
    assert all(x.min_margin_m >= -1e-9 for x in o.options)  # compliant only
    assert o.options[0].is_design and o.best_cost == pytest.approx(o.design_cost)
    assert o.design_cost == pytest.approx(design.pipes_cost(res.project), rel=1e-9)
    # the option cost is the M11 quantity line cost of the same pipes
    assert res.quantities[0].total == pytest.approx(o.design_cost, rel=1e-9)
    best = next(x for x in steps if x.id == "M13.DESIGN.OPT.best")
    assert best.value == pytest.approx(o.best_cost)
    # a more expensive compliant option, applied, keeps the PN and records the history
    other = o.options[1]
    p2 = design.apply_option(res.project, other)
    for nm, (_, de) in other.changes.items():
        assert design._de(by_name(p2, nm)) == de
        assert design._pn(by_name(p2, nm)) == design._pn(by_name(res.project, nm))


def test_cost_per_m_matches_m11_line():
    c = design.cost_per_m(90, 10, "PE100", 0.8)
    q = load_config("network_costs")
    pr = q["unit_prices"]
    mass = math.pi * (0.090 - 0.0054) * 0.0054 * 955 * 1.05
    vd = 0.6 * 0.89
    vc = math.pi * 0.09**2 / 4
    hand = (mass * pr["pipe_supply_per_kg"] + pr["pipe_laying_per_m"] + vd * pr["excavation_per_m3"]
            + (vd - vc) * pr["backfill_per_m3"] + vc * pr["spoil_per_m3"])  # fmt: skip
    assert c == pytest.approx(hand, rel=REL)


# --------------------------------------------------------------------------- #
# 4. PN per pipe, BC / reducer proposals
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("z_end", "pn", "p_stat"), [(220.0, 10, 80.8), (180.0, 16, 120.8)])
def test_pn_from_static_envelope(z_end, pn, p_stat):
    p, pid = single(z_end)
    res, steps = design.design(p, optimise=False)
    pd = res.pipes[pid]
    assert pd.pn_bar == pn and pd.P_stat_max_m == pytest.approx(p_stat, rel=REL)
    assert design._pn(res.project.pipes[pid]) == pn
    s = next(x for x in steps if x.id == "M13.DESIGN.PN.P1")
    assert s.value == pn and f"PN {pn} retenu" in s.note
    assert not [x for x in res.protections if x.kind in ("BC", "RED_P")]


def test_bc_proposal_above_highest_pn():
    p, pid = single(50.0, length=2000.0)
    res, steps = design.design(p, optimise=False)
    pd = res.pipes[pid]
    assert pd.pn_bar == 20 and pd.P_stat_max_m == pytest.approx(250.8, rel=REL)
    bc = next(x for x in res.protections if x.kind == "BC")
    assert bc.pipe == "P1" and bc.viable
    # P_stat(x) = 10.8 + 0.12 x reaches f_T x PN 20 = 0.85 x 200 = 170 m (30 °C, C3) at 1326.7 m
    x_bc = (0.85 * 200.0 - 10.8) / 0.12
    assert bc.pk_m == pytest.approx(x_bc, rel=REL) and bc.x == pytest.approx(x_bc, rel=REL)
    # the ground rises upstream: the BC water level moves up with it
    assert bc.level_m == pytest.approx(102.3 + 0.12 * (1576.7 - x_bc), rel=REL)
    assert any(x.kind == "RED_P" for x in res.protections)
    red = next(x for x in res.protections if x.kind == "RED_SERVICE")  # 250 m > 60 m at N2
    assert red.level_m == pytest.approx(110.0, rel=REL)
    assert "M13.DESIGN.P1.M10.HYD.P1.check_PN" in res.failed  # shown, never hidden
    assert not res.ok
    s = next(x for x in steps if x.id == "M13.DESIGN.PN.P1")
    assert "plus haut PN du catalogue" in s.note


# --------------------------------------------------------------------------- #
# 5. Profiles -> M10 (equipment, slopes, water hammer), quantities
# --------------------------------------------------------------------------- #


def survey_profile() -> Profile:
    pts = [(0, 100.0), (300, 96.0), (600, 104.0), (900, 92.0), (1200, 90.0)]
    return Profile(points=tuple(ProfilePoint(point=k, pk_m=s, tn_m=z, projet_m=z - 0.8,
                                             depth_m=0.8) for k, (s, z) in enumerate(pts, 1)),
                   level_reference="axis")  # fmt: skip


@pytest.fixture(scope="module")
def surveyed():
    p = m.new_project("levé", local=True)
    p, r, _ = m.add_node(p, "reservoir", xy=(0, 0), props={"elevation_m": 100.0, "head_m": 140.0})
    p, j, _ = m.add_node(p, "junction", xy=(1200, 0), props={"elevation_m": 90.0,
                                                             "demand_m3_s": 0.003})  # fmt: skip
    p, pid, _ = m.add_pipe(p, r, j, de_mm=110, pn_bar=10, material="PE100")
    res, steps = design.design(p, profiles={pid: survey_profile()}, optimise=False)
    return res, steps, pid


def test_profile_to_m10_equipment(surveyed):
    res, steps, pid = surveyed
    pd = res.pipes[pid]
    direct, _ = m10_equipment.run(survey_profile())
    assert pd.n_ventouses == sum(1 for e in direct.proposals if e.type == "ventouse") == 1
    assert pd.n_vidanges == sum(1 for e in direct.proposals if e.type == "vidange") == 1
    assert pd.n_blocks == 4 and pd.profile_source == "levé / MNT"
    ids = {s.id for s in steps}
    assert any(i.startswith("M13.DESIGN.P1.M10.EQP.") for i in ids)
    assert any(i.startswith("M13.DESIGN.P1.M10.PENTE.") for i in ids)
    assert len(ids) == len(steps)


def test_model_profile_from_vertex_elevations():
    p, pid = single(220.0)
    pipe = p.pipes[pid]
    z = m.Sourced(value=250.0, unit="m", source="survey")
    verts = [pipe.vertices[0], m.Point(x=500.0, y=0.0, z=z), pipe.vertices[-1]]
    p = p.model_copy(update={"pipes": {pid: pipe.model_copy(update={"vertices": verts})}})
    prof = design.model_profile(p, p.pipes[pid])
    assert prof is not None
    assert [(q.pk_m, q.tn_m, q.projet_m) for q in prof.points] == [
        (0.0, 290.0, 289.2), (500.0, 250.0, 249.2), (1000.0, 220.0, 219.2)]  # fmt: skip
    rev = design.reverse_profile(prof)
    assert [(q.point, q.pk_m, q.tn_m) for q in rev.points] == [
        (1, 0.0, 220.0), (2, 500.0, 250.0), (3, 1000.0, 290.0)]  # fmt: skip


def test_quantities_hand_values(surveyed):
    res, steps, pid = surveyed
    assert design._de(res.project.pipes[pid]) == 90  # 3 L/s: J(75) > 10 m/km
    line, equip = res.quantities
    cls = line.classes[0]
    assert cls.key == "DE90_PN10" and cls.length_m == pytest.approx(1200.0)
    assert cls.length_order_m == pytest.approx(1260.0, rel=REL)
    assert cls.mass_kg == pytest.approx(1727.0, rel=REL)
    assert cls.excavation_m3 == pytest.approx(640.8, rel=REL)
    rows = {r.id: r for r in equip.rows}
    assert rows["ventouses"].quantity == 1 and rows["vidanges"].quantity == 1
    assert rows["regard"].quantity == 2
    assert equip.total == pytest.approx(3400.0, rel=REL)
    assert res.total_cost == pytest.approx(line.total + 3400.0, rel=1e-9)
    total = next(s for s in steps if s.id == "M13.DESIGN.QTY.total")
    assert total.value == pytest.approx(res.total_cost)


def test_rising_main_water_hammer():
    p = m.new_project("refoulement", local=True)
    p, s, _ = m.add_node(p, "source", xy=(0, 0), props={"elevation_m": 0.0,
                                                        "dynamic_level_m": 10.0})  # fmt: skip
    p, pu, _ = m.add_node(p, "pump", xy=(10, 0), props={"elevation_m": 0.0,
                                                        "head_curve": [(0.01, 70.0)]})  # fmt: skip
    p, t, _ = m.add_node(p, "tank", xy=(1010, 0), props={
        "elevation_m": 60.0, "init_level_m": 2.0, "min_level_m": 0.5, "max_level_m": 4.0,
        "diameter_m": 8.0})  # fmt: skip
    p, j, _ = m.add_node(p, "junction", xy=(1510, 0), props={"elevation_m": 30.0,
                                                             "demand_m3_s": 0.004})  # fmt: skip
    for a, b in ((s, pu), (pu, t), (t, j)):
        p, _, _ = m.add_pipe(p, a, b, de_mm=110, pn_bar=10, material="PE100")
    rising = design.rising_mains(p)
    assert {p.pipes[x].name for x in rising} == {"P2"}
    res, steps = design.design(p, optimise=False)
    p2 = next(x for x in res.pipes.values() if x.pipe == "P2")
    assert p2.rising_main and "PN" in p2.water_hammer
    assert any(x.id.startswith("M13.DESIGN.P2.M10.WH.") for x in steps)
    assert not any(x.id.startswith("M13.DESIGN.P3.M10.WH.") for x in steps)
    assert all(not x.rising_main for x in res.pipes.values() if x.pipe != "P2")


# --------------------------------------------------------------------------- #
# Performance (spec_M13 §10)
# --------------------------------------------------------------------------- #


@pytest.mark.timing
def test_500_pipes_diameter_design_under_30_s():
    p = pains.network_500()
    t0 = time.perf_counter()
    dd, _ = design.design_diameters(p)
    dt = time.perf_counter() - t0
    assert dd.valid and dd.converged and dd.pressures_ok and len(dd.project.pipes) == 500
    assert dt < 30.0, f"{dt:.2f} s"
