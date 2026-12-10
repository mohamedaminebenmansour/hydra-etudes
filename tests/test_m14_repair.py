"""M14 repair rules (spec_M14 §2 step 5), hand-calculated values, tolerance 1 %."""

import pytest

from hydra_etudes.m14_profil import repair
from hydra_etudes.m14_profil.model import CONFIRMED, REPAIRED, REVIEW, ReadPoint, ReadValue


def test_projet_hidden_last_digit_is_repaired():
    # 576.36 - 1.18 = 575.18 ; "575.1?" allows 575.10 .. 575.19, so 575.18 fits
    r = repair.repair_projet(576.36, 1.18, "575.1?")
    assert r.status == REPAIRED and r.value == pytest.approx(575.18, rel=0.01)
    assert r.step.id.startswith("M14.REPAIR.projet") and r.step.value == pytest.approx(575.18)


def test_projet_unreadable_is_given_by_the_rule():
    r = repair.repair_projet(576.36, 1.18, None)
    assert (r.status, r.value) == (REPAIRED, pytest.approx(575.18))


def test_projet_disagreement_is_review_and_not_corrected():
    # 574.16 - 1.28 = 572.88 ; read 572.95 : 0.07 m > 0.015 m
    r = repair.repair_projet(574.16, 1.28, "572.95")
    assert r.status == REVIEW and r.value == pytest.approx(572.95)
    assert r.difference == pytest.approx(0.07, abs=1e-6)


def test_projet_rounding_is_accepted_and_value_read_is_kept():
    # 582.53 - 1.10 = 581.43 ; read 581.42 : 0.01 m <= 0.015 m
    r = repair.repair_projet(582.53, 1.10, "581.42")
    assert r.status == CONFIRMED and r.value == pytest.approx(581.42)


def test_hidden_digit_incompatible_with_the_rule_is_review():
    # 100.00 - 1.00 = 99.00 ; "98.?" allows 98.00 .. 98.99 : nearest 98.99, 0.01 m away -> repaired
    assert repair.repair_projet(100.0, 1.0, "98.9?").status == REPAIRED
    # "97.?": nearest 97.99, 1.01 m away -> review, nothing invented
    r = repair.repair_projet(100.0, 1.0, "97.?")
    assert r.status == REVIEW and r.value is None


def test_tn_and_ecart_from_the_two_others():
    # 575.18 + 1.18 = 576.36 ; 576.36 - 575.18 = 1.18
    assert repair.repair_tn(575.18, 1.18, "576.3?").value == pytest.approx(576.36)
    assert repair.repair_ecart(576.36, 575.18, None).value == pytest.approx(1.18)


def test_abscisse_from_partial_distance():
    # 1261.70 + 41.06 = 1302.76
    r = repair.repair_abscisse(1261.70, 41.06, "1302.7?")
    assert (r.status, r.value) == (REPAIRED, pytest.approx(1302.76))
    assert repair.repair_abscisse(1261.70, 41.06, 1302.77).status == CONFIRMED  # 0.01 m
    assert repair.repair_abscisse(1261.70, 41.06, 1302.80).status == REVIEW  # 0.04 m


def test_number_is_previous_plus_one():
    r = repair.repair_number(44, "4?")
    assert (r.status, r.value) == (REPAIRED, 45.0)
    assert repair.repair_number(44, 46).status == REVIEW  # exact: no tolerance


def _point(n, pk, tn, projet, depth, partial=None):
    p = ReadPoint()
    p.number, p.pk, p.tn = ReadValue.from_raw(n), ReadValue.from_raw(pk), ReadValue.from_raw(tn)
    p.projet, p.depth = ReadValue.from_raw(projet), ReadValue.from_raw(depth)
    p.partial = ReadValue.from_raw(partial)
    return p


def test_repair_points_whole_table_counts_and_no_cascade():
    pts = [
        _point(1, 0.00, 100.00, 98.80, 1.20),
        _point(2, 25.50, 99.40, "98.2?", 1.20, 25.50),  # 99.40 - 1.20 = 98.20 -> repaired
        _point(3, "55.8?", 98.70, 97.55, 1.15, 30.25),  # 25.50 + 30.25 = 55.75: 55.80 is 0.05 away
        _point(None, 65.75, 98.00, 96.85, 1.15, 10.00),  # 55.75 + 10.00 = 65.75 -> confirmed
    ]
    steps = repair.repair_points(pts)
    assert pts[1].projet.status == REPAIRED and pts[1].projet.value == pytest.approx(98.20)
    assert pts[2].pk.status == REVIEW  # the rule gives 55.75, the digits say 55.8x
    assert pts[3].pk.status == CONFIRMED  # judged against 55.75: the neighbour is not flagged
    assert pts[3].number.status == REPAIRED and pts[3].number.value == 4
    assert pts[1].projet.confidence <= 0.9 and pts[2].pk.confidence <= 0.5
    assert len(steps) >= 4 and all(s.id.startswith("M14.REPAIR") for s in steps)


def test_triplet_disagreement_flags_the_least_sure_cell():
    pts = [_point(1, 0.0, 100.0, 98.0, 1.2), _point(2, 10.0, 100.0, 98.8, 1.2, 10.0)]
    pts[1].tn.confidence = 0.4  # 100.0 - 1.2 = 98.8 agrees for P2 ; P1: 100 - 1.2 = 98.8 != 98.0
    repair.repair_points(pts)
    # P1: all confidences equal -> the projet (its last digit is the hidden one) is flagged
    assert [c for c in ("tn", "projet", "depth") if pts[0].cells()[c].status == REVIEW] == ["projet"]
    assert pts[1].projet.status == CONFIRMED
