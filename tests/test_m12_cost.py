"""Cost model of a new reservoir (spec_M12 §2, V7 step N5): hand values, tolerance 1 %.
Demo tank 100 m3 (D 6.00 m, Hw 3.55 m, Hp 3.85 m, e 0.20 m) on a 20 m shaft (the demo design), on
6 columns, on the ground and semi-buried (2.0 m); DEMO prices of costs.yaml (TND). No network."""

import math

import pytest

from hydra_etudes import design_loop as dl
from hydra_etudes import m1_hydraulics as m1
from hydra_etudes import m2_geometry as m2
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import cost, durability
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import Trace

pytestmark = pytest.mark.slow  # heavy module fixtures: runs at R10 / full suite

PI = math.pi
REL = 0.01
DEMO = load_config("ui_fr")["demo_project"]
RC = load_config("costs")["reservoir"]
A_WET = PI * 6.0 * 3.85 + PI * 6.0**2 / 4  # 100.85 m2 (wall + floor)


def ground_run(tank_type):
    return dl.design_structure(m2.GeometryInput(V_m3=100, support_type=tank_type),
                               ag_g=0.10, soil_class="B", q10_kpa=0.7, q_adm_kpa=200.0)  # fmt: skip



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def hyd():
    return m1.run(m1.HydraulicsInput.from_project(ProjectInput(**DEMO)))[0]


@pytest.fixture(scope="module")
def designs():
    return {
        "columns": dl.design_for_project(ProjectInput(**{**DEMO, "support_type": "columns"})),
        "ground": ground_run("ground"),
        "semi_buried": ground_run("semi_buried"),
    }


@pytest.fixture(scope="module")
def runs(designs, hyd):
    out = {k: cost.run(d, durability.run(d, hyd)[0]) for k, d in designs.items()}
    out["shaft"] = cost.run_project(ProjectInput(**DEMO))  # the demo design, same prices
    return out


def items(res):
    return {i.code: i for i in res.items}


def steps_of(res_steps):
    t = Trace()
    t.add(*res_steps)  # unique ids
    return t


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #


def test_price_by_dn():
    t = RC["equipment_set_per_DN"]
    assert cost.price_by_dn(t, 80) == 2000.0  # smallest DN >= 80: DN 100
    assert cost.price_by_dn(t, 150) == 2800.0
    with pytest.raises(ValueError, match="DN 700"):
        cost.price_by_dn(t, 700)


def test_lifecycle_factors_hand():
    """r = 0: F = N = 30; r = 4 %: (1 - 1.04^-30) / 0.04 = 17.292; renewals every 10 y in 30 y at
    10, 20 (not at 30): 1.04^-10 + 1.04^-20 = 0.67556 + 0.45639 = 1.13195."""
    assert cost.present_factor(range(1, 31), 0.0) == 30
    assert cost.present_factor(range(1, 31), 0.04) == pytest.approx(17.292, rel=REL)
    assert cost.renewal_years(10, 30) == [10, 20]
    assert cost.renewal_years(15, 30) == [15]
    assert cost.present_factor([10, 20], 0.04) == pytest.approx(1.13195, rel=REL)


def test_crack_rate_bands():
    bands = RC["lifecycle"]["crack_repair_bands"]
    assert cost.crack_rate_pct(5.0, bands) == 0.30
    assert cost.crack_rate_pct(21.5, bands) == 0.20
    assert cost.crack_rate_pct(41.3, bands) == 0.10
    assert cost.part_key("bracing_2") == "bracing" and cost.part_key("tie_beams") == "tie_beams"


# --------------------------------------------------------------------------- #
# Every type
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("kind", ["shaft", "columns", "ground", "semi_buried"])
def test_items_are_quantity_times_price(runs, kind):
    res, steps = runs[kind]
    t = steps_of(steps)
    assert res.support_type == kind
    for i in res.items:
        assert i.amount == pytest.approx(i.quantity * i.unit_price, rel=1e-9)
    assert res.works == pytest.approx(sum(i.amount for i in res.items), rel=1e-9)
    # site installation 8 %, cost per m3 of useful volume (100.37 m3)
    assert res.first_cost == pytest.approx(1.08 * res.works, rel=REL)
    assert res.cost_per_m3 == pytest.approx(res.first_cost / 100.374, rel=REL)
    assert res.lifecycle_cost_per_m3 == pytest.approx(res.lifecycle_cost / 100.374, rel=REL)
    # common items: roof waterproofing pi 6.6^2 / 4 = 34.21 m2 x 40; waterstop 3 pi 6.2 = 58.43 m
    # x 55; internal coating 100.85 m2 x 25; railing pi 6.6 = 20.73 m x 120; one hatch 900
    it = items(res)
    assert it["roof_waterproofing"].amount == pytest.approx(PI * 6.6**2 / 4 * 40, rel=REL)
    assert it["waterstop"].amount == pytest.approx(3 * PI * 6.2 * 55, rel=REL)
    assert it["internal_coating"].amount == pytest.approx(A_WET * 25, rel=REL)
    assert it["railing"].amount == pytest.approx(PI * 6.6 * 120, rel=REL)
    assert it["hatches"].amount == 900.0
    # sets: DN 80 -> 2000, DN 100 -> 2000, DN 80 -> 2000, DN 150 -> 2800
    assert sum(i.amount for c, i in it.items() if c.startswith("EQ.set_")) == pytest.approx(8800)
    # no check in the cost: steel ratios are remarks
    assert not [s for s in steps if s.check is not None]
    assert all(s.section.startswith("11.9") for s in steps if s.id.startswith("M12."))
    assert t.get("M12.COST.first").value == res.first_cost


def test_shaft_demo_design_hand(runs):
    """Demo design (20 m shaft, raft 8.45 x 0.80 m at 2.0 m): concrete 132.99 m3 x 350, steel
    7684 kg x 4.5 (= M8.COST of the demo). Curved formwork: wall 2 pi (6.2) 3.85 = 149.98, shaft
    pi (7.2 - 0.5) 20.95 = 440.97, rings 2 pi 6.3 x 0.3 = 11.88 and 2 pi 6.4 x 0.5 = 20.11, raft
    edge pi 8.45 x 0.8 = 21.24 -> 644.17 m2; flat: roof + bottom slab soffits 2 x 28.27 = 56.55.
    Excavation pi (8.45 + 1)^2 / 4 x (2.0 + 0.1) = 147.29 m3; spoil = raft 44.86 + shaft
    55.12 x 1.2 / 20.95 = 3.16 + blinding pi 8.45^2 / 4 x 0.1 = 5.61 -> 53.63; backfill 93.66.
    Pipes 20 + 5 = 25 m; ladders 4.15 + 24.15 = 28.30 m."""
    res, _ = runs["shaft"]
    it = items(res)
    assert it["concrete"].amount == pytest.approx(132.986 * 350, rel=REL)
    assert it["steel"].amount == pytest.approx(7684.5 * 4.5, rel=REL)
    assert it["formwork_curved"].quantity == pytest.approx(644.17, rel=REL)
    assert it["formwork_flat"].quantity == pytest.approx(56.55, rel=REL)
    assert it["excavation"].quantity == pytest.approx(147.29, rel=REL)
    assert it["spoil"].quantity == pytest.approx(53.63, rel=REL)
    assert it["backfill"].quantity == pytest.approx(93.66, rel=REL)
    assert it["EQ.pipe_drain"].amount == pytest.approx(25 * 110, rel=REL)
    assert it["ladders"].quantity == pytest.approx(28.30, rel=REL)
    assert "buried_coating" not in it
    assert res.first_cost == pytest.approx(160628, rel=REL)


def test_lifecycle_sum_shaft_hand(runs):
    """30 years, r = 0 (simple sum): inspection 1200 x 30 = 36000; cleaning 3 x 100.85 x 30 =
    9076; crack repair: smallest cracking margin 21.49 % (bottom ring beam sigma_s) -> 0.20 %/y x
    160628 x 30 = 9638; roof waterproofing renewed at 10 and 20 y: 2 x 1368.5 = 2737; internal
    coating at 15 y: 2521 -> maintenance 59972, life-cycle cost 220600 (2198 TND/m3)."""
    res, _ = runs["shaft"]
    lc = {x.code: x.amount for x in res.lifecycle}
    assert res.min_margin_pct == pytest.approx(21.49, rel=REL)
    assert res.crack_rate_pct == 0.20
    assert lc["inspection"] == pytest.approx(36000, rel=REL)
    assert lc["cleaning"] == pytest.approx(3 * A_WET * 30, rel=REL)
    assert lc["crack_repair"] == pytest.approx(0.002 * 160628 * 30, rel=REL)
    assert lc["renew_roof_waterproofing"] == pytest.approx(2 * PI * 6.6**2 / 4 * 40, rel=REL)
    assert lc["renew_internal_coating"] == pytest.approx(A_WET * 25, rel=REL)
    assert res.maintenance == pytest.approx(sum(lc.values()), rel=1e-9)
    assert res.lifecycle_cost == pytest.approx(220600, rel=REL)
    assert res.lifecycle_cost_per_m3 == pytest.approx(2198, rel=REL)


def test_columns_hand(runs):
    """6 columns D 0.50 m, 20.9 m long: curved formwork 6 pi 0.5 x 20.9 = 196.98 m2 (part of the
    curved total); bracing ring (2 x 0.5 + 0.3) x 16.2 = 21.06 m2 flat. Excavation: footings
    6 (2.5 + 1)^2 x 2.1 = 154.35 + tie beams (0.3 + 1) x 4.2 x 1.5 = 8.19 -> 162.54 m3.
    Steel ratios: columns 1150.7 / 24.62 = 46.7 kg/m3 < 80 (remark)."""
    res, steps = runs["columns"]
    t = steps_of(steps)
    assert t.get("M12.COST.FORM.columns").value == pytest.approx(196.98, rel=REL)
    assert t.get("M12.COST.FORM.bracing_1").value == pytest.approx(21.06, rel=REL)
    assert items(res)["excavation"].quantity == pytest.approx(162.54, rel=REL)
    col = next(r for r in res.ratios if r.part == "columns")
    assert col.ratio_kg_m3 == pytest.approx(46.7, rel=REL) and not col.in_range
    assert "columns" in res.ratios_out_of_range
    assert "Taux" in t.get("M12.COST.RATIO.columns").title
    assert "HORS" in t.get("M12.COST.RATIO.columns").note


def test_ground_and_semi_buried_hand(runs):
    """Raft 7.40 x 0.30 m. Ground: excavation pi (7.4 + 1)^2 / 4 x (0.3 + 0.1) = 22.17 m3, spoil =
    raft 12.90 + blinding 4.30 = 17.20; pipes 5 m; ladders 4.15 + 4.15; inspection 800 x 30.
    Semi-buried (floor at -2.0 m): excavation x 2.4 = 133.00 m3; spoil = raft 12.90 + wall
    15.00 x 2 / 3.85 = 7.79 + blinding 4.30 + inner void pi 3^2 x 2 = 56.55 -> 81.54; buried
    coating pi 6.4 x 2 = 40.21 m2 x 15."""
    g, _ = runs["ground"]
    it = items(g)
    assert it["excavation"].quantity == pytest.approx(22.17, rel=REL)
    assert it["spoil"].quantity == pytest.approx(17.20, rel=REL)
    assert it["EQ.pipe_inlet"].quantity == pytest.approx(5.0, rel=REL)
    assert it["ladders"].quantity == pytest.approx(8.30, rel=REL)
    assert {x.code: x.amount for x in g.lifecycle}["inspection"] == pytest.approx(24000)
    s, _ = runs["semi_buried"]
    it = items(s)
    assert it["excavation"].quantity == pytest.approx(133.00, rel=REL)
    assert it["spoil"].quantity == pytest.approx(81.54, rel=REL)
    assert it["backfill"].quantity == pytest.approx(133.00 - 81.54, rel=REL)
    assert it["buried_coating"].amount == pytest.approx(PI * 6.4 * 2 * 15, rel=REL)
    # same tank, cheaper than the demo tower
    assert g.first_cost < runs["columns"][0].first_cost < runs["shaft"][0].first_cost


def test_steel_ratio_range_shaft(runs):
    """Bottom slab (348.6 + 1525.3) / 7.069 = 265.1 kg/m3 > 180: out of range (remark); wall
    1061 / 15.00 = 59.5 in [50, 150]; whole tower 7684 / 133.0 = 57.8 in [40, 150]."""
    res, _ = runs["shaft"]
    r = {x.part: x for x in res.ratios}
    assert r["bottom_slab"].ratio_kg_m3 == pytest.approx(265.1, rel=REL)
    assert not r["bottom_slab"].in_range
    assert r["wall"].in_range and r["wall"].ratio_kg_m3 == pytest.approx(59.5, rel=REL)
    assert res.ratio_total_kg_m3 == pytest.approx(57.8, rel=REL) and r["total"].in_range
    assert res.ratios_out_of_range == ["bottom_slab"]


def test_discount_rate_and_prices_from_config(designs, hyd):
    """r = 4 %: inspection 800 x 17.292 = 13834; roof renewals 1368.5 x 1.13195 = 1549.1.
    C30/37 + FeE500: concrete 350 + 35, steel 4.5 + 0.3."""
    d = designs["ground"]
    dur = durability.run(d, hyd)[0]
    c = load_config("costs")
    c["reservoir"]["lifecycle"]["discount_rate"] = 0.04
    res, _ = cost.run(d, dur, cfgs={"costs": c})
    lc = {x.code: x.amount for x in res.lifecycle}
    assert lc["inspection"] == pytest.approx(800 * 17.292, rel=REL)
    assert lc["renew_roof_waterproofing"] == pytest.approx(PI * 6.6**2 / 4 * 40 * 1.13195, rel=REL)
    mat = load_config("materials")
    mat["bael91"]["concrete"]["fc28_mpa"] = 30.0
    mat["bael91"]["steel"]["fe_mpa"] = 500.0
    res2, _ = cost.run(d, dur, cfgs={"materials": mat})
    it = items(res2)
    assert it["concrete"].unit_price == 385.0 and it["steel"].unit_price == pytest.approx(4.8)
    mat["bael91"]["concrete"]["fc28_mpa"] = 27.0
    with pytest.raises(ValueError, match="fc28 27"):
        cost.run(d, dur, cfgs={"materials": mat})


def test_demo_assumptions_unchanged_by_reservoir_prices():
    """The M12 prices of costs.yaml are not DEMO values of the demo tank study (Studio list)."""
    from hydra_etudes.config import demo_values
    from hydra_etudes.serialize import NOT_IN_TANK_STUDY

    keys = [d["key"] for d in demo_values("costs") if not d["key"].startswith(NOT_IN_TANK_STUDY)]
    assert keys == ["costs.unit_prices.concrete_per_m3", "costs.unit_prices.steel_per_kg"]
