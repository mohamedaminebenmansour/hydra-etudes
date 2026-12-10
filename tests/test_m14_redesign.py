"""M14 optimised line (spec_M14 §6.2): small cases solved by hand (tolerance 1 %).

DEMO rules: depth_min 0.80, depth_target 1.20, warn 1.50, max 2.00; slopes rising 0.20 % / falling
0.40 %; trench 0.60 m; excavation 12 TND/m3, ventouse 900 + chamber 700, vidange 1100 + chamber 700.
"""

import pytest

from hydra_etudes.m10_reseau import pipes
from hydra_etudes.m10_reseau.hydraulics import Scenario
from hydra_etudes.m14_profil import redesign
from hydra_etudes.m14_profil.model import ReadPoint, ReadProfile, ReadValue, TitleData

MOUND = dict(pk_m=[0, 50, 100, 150, 200], tn_m=[100.0, 100.0, 103.0, 100.0, 100.0],
             projet_m=[98.4, 98.5, 98.6, 98.7, 98.8])  # fmt: skip
DEEP = dict(pk_m=[0, 100, 200, 300], tn_m=[101.0, 101.5, 102.0, 103.0], projet_m=[99.0, 99.2, 99.4, 99.6])


def test_already_optimal_mound():
    # P5 at TN - 1.20 = 98.8 and rising 0.20 % backwards (0.10 m per 50 m) fixes every level
    r, steps = redesign.optimise(**MOUND)
    assert r.status == "already_optimal" and r.message_code == "already_optimal"
    assert r.projet_after_m == pytest.approx(MOUND["projet_m"], abs=0.005)
    assert r.volume_saved_m3 == pytest.approx(0, abs=0.01)
    assert "déjà optimale" in r.message and r.adopted is False and "PROTOTYPE" in r.label
    assert r.new_equipment == []


def test_variant_b_prices_new_high_and_low_points():
    # P3 (TN 103) at depth 4.4 > 2.00: free direction on P2-P3 / P3-P4 -> P3 rises to TN - 1.20 = 101.8,
    # P4 stays 98.7 (rising 0.10 m to P5 98.8): depths 1.3 1.2 1.2 1.3 1.2, excess area 2.5 + 2.5 + 2.5 = 7.5 m2
    r, _ = redesign.optimise(**MOUND)
    b = r.variant_b
    assert b is not None
    assert b.projet_after_m == pytest.approx([98.7, 98.8, 101.8, 98.7, 98.8], abs=0.005)
    assert b.excess_volume_m3 == pytest.approx(7.5 * 0.6, rel=0.01)
    assert b.volume_saved_vs_drawn_m3 == pytest.approx(114.0 - 4.5, rel=0.01)
    assert [(e.type, e.number) for e in b.new_equipment] == [("ventouse", 3), ("vidange", 4)]
    assert b.equipment_cost == pytest.approx(900 + 700 + 1100 + 700, rel=0.01)
    # saved excavation 109.5 m3 * 12 = 1314 TND < 3400 TND of equipment
    assert b.excavation_saved_cost == pytest.approx(109.5 * 12, rel=0.01)
    assert b.net_gain == pytest.approx(1314 - 3400, rel=0.01) and not b.worthwhile
    assert "+1 ventouse" in b.message and "+1 vidange" in b.message and "m³ de déblai" in b.message
    assert r.projet_after_m == pytest.approx(MOUND["projet_m"], abs=0.005)  # main proposal untouched


def test_saves_volume_start_fixed():
    # z <= TN - 1.20 = [99.8, 100.3, 100.8, 101.8]; z0 fixed 99.0; rising 0.20 m per 100 m is loose
    r, steps = redesign.optimise(**DEEP, fixed_points=[0])
    assert r.status == "proposal" and r.message_code == "proposal"
    assert r.projet_after_m == pytest.approx([99.0, 100.3, 100.8, 101.8], abs=0.005)
    assert [p.depth_after_m for p in r.points] == pytest.approx([2.0, 1.2, 1.2, 1.2], abs=0.005)
    assert r.excess_area_before_m2 == pytest.approx(400.0, rel=0.01)  # 100 (0.95 + 1.25 + 1.80)
    assert r.excess_area_after_m2 == pytest.approx(40.0, rel=0.01)  # 100 (0.80 / 2)
    assert r.volume_saved_m3 == pytest.approx(360 * 0.6, rel=0.01)
    assert r.cost_saved == pytest.approx(216 * 12, rel=0.01)
    assert r.max_depth_before_m == pytest.approx(3.4) and r.max_depth_after_m == pytest.approx(2.0)
    assert r.new_equipment == [] and r.variant_b is None  # directions kept, no point above 2.00 m free
    assert r.points[0].fixed and r.points[0].change_m == pytest.approx(0, abs=1e-6)
    ids = [s.id for s in steps]
    assert len(ids) == len(set(ids))  # every id unique, every value a CalcStep
    assert {"M14.RED.z.1", "M14.RED.z.4", "M14.RED.saved.volume", "M14.RED.saved.cost"} <= set(ids)
    assert next(s for s in steps if s.id == "M14.RED.saved.volume").value == pytest.approx(216.0, rel=0.01)


def test_m10_checks_rerun_on_new_line():
    # M10 slope blocks, equipment and hydraulics run again on the optimised line
    pipe = pipes.select(110, series="SDR11")[0]
    r, steps = redesign.optimise(**DEEP, pipe=pipe, scenario=Scenario(Q_m3_s=0.005, H0_m=130))
    assert r.m10 is not None and r.m10.hydraulics is not None
    # H0 = 130 m, lowest point 99.0 -> 99.8 once free: static (130 - z) = 31 m -> 30.2 m (gamma_w 10 kN/m3)
    assert r.m10.hydraulics["avant"]["P_stat_max_bar"] == pytest.approx(3.1, rel=0.01)
    assert r.m10.hydraulics["après"]["P_stat_max_bar"] == pytest.approx(3.02, rel=0.01)
    assert r.m10.flat_length_after_m <= r.m10.flat_length_before_m
    assert any(s.id.startswith("M14.RED.apres.M10.") for s in steps)
    assert any("Hydraulique" in m for m in r.m10.messages)


def test_falling_line_keeps_direction_and_falling_limit():
    # TN 100, drawn 98.0 / 97.5 / 97.0 (falling). Limit 0.40 % = 0.40 m per 100 m: z0 = 98.8, z1 = 98.4,
    # z2 = 98.0 (depths 1.2 1.6 2.0): excess area 100 (0.2 + 0.6) = 80 m2 vs 260 m2 drawn
    r, _ = redesign.optimise([0, 100, 200], [100.0] * 3, [98.0, 97.5, 97.0])
    assert r.projet_after_m == pytest.approx([98.8, 98.4, 98.0], abs=0.005)
    assert r.excess_area_before_m2 == pytest.approx(260.0, rel=0.01)
    assert r.excess_area_after_m2 == pytest.approx(80.0, rel=0.01)
    assert r.volume_saved_m3 == pytest.approx(108.0, rel=0.01)


def test_level_segment_stays_level():
    # P2-P3 level (palier): z1 = z2 ; rising P1-P2 and P3-P4 by >= 0.20 m per 100 m
    r, _ = redesign.optimise([0, 100, 200, 300], [101.0, 101.0, 101.0, 101.0], [98.0, 98.3, 98.3, 98.9])
    z = r.projet_after_m
    assert z[1] == pytest.approx(z[2], abs=1e-6)
    assert z == pytest.approx([99.4, 99.6, 99.6, 99.8], abs=0.005)  # z3 = 99.8 = TN - 1.20, back by 0.20


def test_keep_directions_false_goes_to_cover_everywhere():
    r, _ = redesign.optimise(**DEEP, keep_directions=False)
    assert r.projet_after_m == pytest.approx([99.8, 100.3, 100.8, 101.8], abs=0.005)
    assert r.variant_b is None


def test_depth_warn_penalty_trades_between_points():
    # fixed end at depth 2.0 (z = 98.0), falling 0.40 m per 100 m: z1 = 98.4 (depth 1.6 > warn 1.50 is
    # forced by the fixed end, the soft penalty cannot lift it), z0 = 98.8 = TN - 1.20
    r, _ = redesign.optimise([0, 100, 200], [100.0] * 3, [98.5, 98.3, 98.0], fixed_points=[2])
    assert r.projet_after_m == pytest.approx([98.8, 98.4, 98.0], abs=0.005)


def test_infeasible_gives_french_message_not_exception():
    # rising line, P2 and P3 fixed only 0.05 m apart over 100 m: needs 0.20 m at 0.20 %
    r, steps = redesign.optimise([0, 100, 200, 300], [101.0, 101.5, 102.0, 103.0],
                                 [99.0, 99.5, 99.55, 99.6], fixed_points=[1, 2])  # fmt: skip
    assert r.status == "infeasible" and r.message_code == "infeasible"
    assert "Aucune ligne" in r.message and "pentes" in r.message and r.points == []
    assert r.volume_saved_m3 is None and r.adopted is False
    assert any(s.id == "M14.RED.lp" for s in steps)


def test_cover_alone_infeasible_fixed_deeper_than_nothing():
    # a fixed point cannot make the line infeasible by cover (its own cover is kept), but a free point
    # between two fixed points with no room does: z1 <= TN - 1.20 = 99.8 while z0 = 99.9 must stay below z1 - 0.2
    r, _ = redesign.optimise([0, 100, 200], [101.0, 101.0, 101.0], [99.9, 100.2, 100.5], fixed_points=[0, 2])
    assert r.status == "infeasible" and "couverture" in r.message


def test_bad_input_raises_value_error():
    with pytest.raises(ValueError):
        redesign.optimise([0, 100], [100.0], [99.0, 98.0])
    with pytest.raises(ValueError):
        redesign.optimise([0, 100, 100], [100.0] * 3, [99.0] * 3)
    with pytest.raises(ValueError):
        redesign.optimise([0, 100], [100.0, 100.0], [98.0, 98.5], fixed_points=[5])


def _rp(n=5):
    pts = []
    for i in range(n):
        v = lambda x: ReadValue(value=float(x), raw=str(x))  # noqa: E731
        pts.append(ReadPoint(number=v(i + 1), pk=v(100 * i), tn=v(101 + 0.5 * i), projet=v(99 + 0.2 * i)))
    return ReadProfile(name="t", source="t.csv", reader="table", points=pts, title=TitleData(type="refoulement", DE_mm=160),
                       equipment=[{"name": "Foncage route", "label": "Fonçage RN", "nearest_point": 3, "pk_approx_m": 200.0},
                                  {"name": "Ventouse", "label": "", "nearest_point": 2, "pk_approx_m": 100.0}])  # fmt: skip


def test_fixed_points_from_read_profile_labels():
    rp = _rp()
    assert redesign.fixed_points_from_profile(rp) == [0, 2, 4]  # start, fonçage at P3, end
    assert redesign.fixed_points_from_profile(rp, pins=[1]) == [0, 1, 2, 4]
    r, _ = redesign.optimise_read_profile(rp)
    assert [p.fixed for p in r.points] == [True, False, True, False, True]
    assert r.points[2].projet_after_m == pytest.approx(r.points[2].projet_before_m)
    assert r.DE_mm == 160


def test_no_threshold_in_code_all_from_config():
    # changing the config changes the result: the cover bound follows depth_target
    from hydra_etudes.config import load_config

    rules = load_config("profile_rules")
    rules = {**rules, "depth": {**rules["depth"], "depth_target_m": 1.00}}
    r, _ = redesign.optimise(**DEEP, fixed_points=[0], rules=rules)
    assert r.projet_after_m == pytest.approx([99.0, 100.5, 101.0, 102.0], abs=0.005)
