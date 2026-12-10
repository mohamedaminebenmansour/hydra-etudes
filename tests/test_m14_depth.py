"""M14 P4: depth and slope review (spec_M14 §6.1). Expected values calculated by hand."""

from pathlib import Path

import pytest

from hydra_etudes.config import get, load_config
from hydra_etudes.m14_profil import depth

PK = [0, 50, 100, 150, 200]
TN = [100.0, 100.0, 103.0, 100.0, 100.0]
PROJET = [98.4, 98.5, 98.6, 98.7, 98.8]
TRUTH = Path(__file__).resolve().parents[1] / "data/real/guattar/PL1_guattar_messiouta_refoulement.csv"


def mound():
    return depth.review(PK, TN, PROJET)


def test_rules_come_from_config():
    r = load_config("profile_rules")
    assert r["depth"]["depth_min_m"] == 0.80 and r["depth"]["depth_target_m"] == 1.20
    assert r["depth"]["depth_warn_m"] == 1.50 and r["depth"]["depth_max_m"] == 2.00
    assert r["slope"]["slope_min_rising_pct"] == 0.20 and r["slope"]["slope_min_falling_pct"] == 0.40
    assert r["trench"]["trench_width_m"] == 0.60


def test_depths_and_classes():
    res, _ = mound()
    assert [p.depth_m for p in res.points] == pytest.approx([1.6, 1.5, 4.4, 1.3, 1.2], abs=1e-6)
    # 1.50 is not above 1.50
    assert [p.depth_class for p in res.points] == ["avertissement", "normale", "forte", "normale", "normale"]
    assert res.points_above_warn == [1, 3] and res.points_above_max == [3] and res.points_below_min == []


def test_class_below_minimum_and_max():
    res, _ = depth.review([0, 10, 20, 30], [10, 10, 10, 10], [9.3, 9.0, 8.5, 7.5])  # 0.7, 1.0, 1.5, 2.5
    assert [p.depth_class for p in res.points] == ["insuffisante", "normale", "normale", "forte"]
    assert res.points_below_min == [1]


def test_excess_area_volume_cost_by_hand():
    res, _ = mound()
    # excess over 1.20: 0.4, 0.3, 3.2, 0.1, 0.0 -> 50 x (0.35 + 1.75 + 1.65 + 0.05) = 190
    assert res.excess_area_m2 == pytest.approx(190.0, rel=0.01)
    assert res.excess_volume_m3 == pytest.approx(114.0, rel=0.01)  # x 0.60 m
    assert res.unit_price == get("network_costs", "unit_prices.excavation_per_m3") == 12.0
    assert res.excess_cost == pytest.approx(114.0 * 12.0, rel=0.01)  # 1368 TND (DEMO)


def test_mean_depth_length_weighted():
    res, _ = mound()
    # 50 x (1.55 + 2.95 + 2.85 + 1.25) = 430 m2 over 200 m
    assert res.mean_depth_m == pytest.approx(2.15, rel=0.01)
    assert res.max_depth_m == pytest.approx(4.4) and res.min_depth_m == pytest.approx(1.2)
    assert res.length_m == 200


def test_rising_at_the_limit_is_accepted():
    res, _ = mound()  # every segment rises 0.10 / 50 = 0.20 %
    assert res.flat_segments == []


def test_flat_stretch_refoulement():
    res, _ = depth.review([0, 100, 200], [101.2, 101.25, 101.3], [100.0, 100.05, 100.10])
    assert [(s.i0, s.i1) for s in res.flat_segments] == [(0, 1), (1, 2)]
    assert res.flat_segments[0].slope_pct == pytest.approx(0.05, rel=0.01)
    assert len(res.flat_stretches) == 1 and res.flat_stretches[0].L_m == pytest.approx(200.0)
    assert res.flat_length_m == pytest.approx(200.0)


def test_falling_limit_and_gravity():
    pk, tn = [0, 100], [102.0, 102.0]
    falling = [100.7, 100.4]  # 0.30 % falling: below 0.40
    rising = [100.4, 100.7]  # 0.30 % rising: above 0.20 for a refoulement
    assert len(depth.review(pk, tn, falling)[0].flat_segments) == 1
    assert depth.review(pk, tn, rising)[0].flat_segments == []
    # gravity: every segment judged by the falling limit 0.40 %
    assert len(depth.review(pk, tn, rising, pipe_type="gravity")[0].flat_segments) == 1
    ok = [100.8, 100.3]  # 0.50 % falling
    assert depth.review(pk, tn, ok)[0].flat_segments == []


def test_slope_judged_at_shown_precision():
    # 0.17 m over 42.74 m = 0.3978 % shown 0.40 %: not below 0.40 (levels printed to 0.01 m)
    res, _ = depth.review([0, 42.74], [102, 102], [100.0, 99.83])
    assert res.flat_segments == []


def test_high_and_low_points():
    res, _ = depth.review([0, 100, 200, 300, 400], [103, 103, 103, 103, 103], [100, 101, 100.5, 100.5, 102])
    assert [p.number for p in res.high_points] == [2]
    assert [p.number for p in res.low_points] == [3]  # first point of the level run
    assert depth.review([0, 10, 20], [5, 5, 5], [1, 2, 3])[0].high_points == []


def test_point_numbers_and_segment_numbers():
    res, _ = depth.review([0, 100, 200], [101.2, 101.25, 101.3], [100.0, 100.05, 100.10], numbers=[7, 8, 9])
    assert (res.flat_segments[0].number_0, res.flat_segments[1].number_1) == (7, 9)
    assert "P7 - P9" in res.flat_stretches[0].message


def test_trench_width_above_configured_de_is_flagged():
    res, _ = depth.review(PK, TN, PROJET, DE_mm=250)
    assert res.warnings and "250" in res.warnings[0]
    assert depth.review(PK, TN, PROJET, DE_mm=160)[0].warnings == []


def test_every_value_is_a_complete_calcstep():
    res, steps = mound()
    ids = [s.id for s in steps]
    assert len(ids) == len(set(ids)) and all(i.startswith("M14.") for i in ids)
    for s in steps:
        assert s.title and s.formula and s.unit and s.reference
    for key in ("M14.DEPTH.d.1", "M14.DEPTH.mean", "M14.SLOPE.1-2", "M14.EXC.area", "M14.EXC.volume",
                "M14.EXC.cost", "M14.LINE.high", "M14.LINE.low", "M14.SLOPE.count"):
        assert key in ids
    by = {s.id: s for s in steps}
    assert by["M14.EXC.area"].value == pytest.approx(190.0)
    assert by["M14.EXC.volume"].value == pytest.approx(114.0)
    assert by["M14.EXC.cost"].value == pytest.approx(1368.0)
    assert by["M14.DEPTH.d.3"].value == pytest.approx(4.4)
    assert by["M14.DEPTH.min.1"].check is not None and by["M14.DEPTH.min.1"].check.ok


def test_minimum_depth_is_a_failed_check():
    _, steps = depth.review([0, 10], [10, 10], [9.3, 9.0])  # 0.7 and 1.0
    by = {s.id: s for s in steps}
    assert by["M14.DEPTH.min.1"].check.ok is False and by["M14.DEPTH.min.2"].check.ok is True


def test_result_is_typed_and_labelled():
    res, _ = mound()
    again = depth.DepthReview.model_validate(res.model_dump())
    assert again.label.startswith("PROTOTYPE") and again.rules["depth_warn_m"] == 1.5
    assert any("Déblai en excès" in m for m in res.messages)


def test_bad_input_refused_in_french():
    with pytest.raises(ValueError, match="strictement croissants"):
        depth.review([0, 0], [1, 1], [0, 0])
    with pytest.raises(ValueError, match="au moins 2 points"):
        depth.review([0], [1], [0])


@pytest.mark.skipif(not TRUTH.is_file(), reason="données privées absentes (data/real/guattar)")
def test_private_pl1_reference_values():
    from hydra_etudes.m10_reseau.profile import load_profile

    pts = load_profile(TRUTH).points
    res, _ = depth.review([p.pk_m for p in pts], [p.tn_m for p in pts], [p.projet_m for p in pts],
                          numbers=[p.point for p in pts], DE_mm=160)  # fmt: skip
    assert res.points_above_max == [60, 72, 73] and len(res.points_above_warn) == 25
    assert res.mean_depth_m == pytest.approx(1.430, rel=0.01)
    assert res.excess_area_m2 == pytest.approx(475.60, rel=0.01)
    assert res.excess_volume_m3 == pytest.approx(285.36, rel=0.01)
    assert [p.number for p in res.high_points] == [20, 37, 60]
    assert [p.number for p in res.low_points] == [2, 31, 39, 62]
