"""M14 title parsing and sheet join (spec_M14 §1, §4), hand-calculated values."""

import pytest

from hydra_etudes.m14_profil import title as ti
from hydra_etudes.m14_profil.join_sheets import JoinError, group_by_pl, join_sheets
from hydra_etudes.m14_profil.model import ReadPoint, ReadSheet, ReadValue, TitleData


def test_title_types_de_pn():
    t = ti.parse_title("CONDUITE DE REFOULEMENT   DE160 PEHD PN 20")
    assert (t.type, t.DE_mm, t.PN_bar, t.usage) == ("refoulement", 160, 20, "refoulement")
    t = ti.parse_title("Conduite de distribution DE90 PEHD PN 10")
    assert (t.type, t.DE_mm, t.PN_bar) == ("gravity", 90, 10)
    assert ti.parse_title("CONDUITE D'ADDUCTION DE 110 PEHD PN16").type == "gravity"
    t = ti.parse_title("CONDUITE FICTIVE PEHD DE 110 PN 10")  # no use printed: nothing invented
    assert (t.type, t.DE_mm, t.PN_bar) == (None, 110, 10)


def test_title_block_pl_sheet_from_to_comparison():
    text = ("PROFIL EN LONG PL 1  Feuille n° 2/2  DU P.K: P45 AU P.K: P73  "
            "Plan de Comparaison : 570.00")  # fmt: skip
    t = ti.parse_title(text)
    assert (t.pl, t.sheet_index, t.sheet_total) == (1, 2, 2)
    assert (t.from_point, t.to_point) == ("P45", "P73")
    assert t.plan_comparison_m == pytest.approx(570.00)


def test_refoulement_never_takes_gravity_default():
    assert ti.requires_pump_head("refoulement") and not ti.requires_pump_head("gravity")
    assert not ti.requires_pump_head(None)


def _sheet(pl, a, b, rows):
    pts = []
    for n, pk, tn, pr in rows:
        p = ReadPoint(label=f"P{n}")
        p.number, p.pk = ReadValue.from_raw(n), ReadValue.from_raw(pk)
        p.tn, p.projet = ReadValue.from_raw(tn), ReadValue.from_raw(pr)
        pts.append(p)
    return ReadSheet(pts, TitleData(pl=pl, sheet_index=a, sheet_total=b))


S1 = [(44, 1020.0, 580.0, 578.7), (45, 1062.14, 579.74, 578.49)]
S2 = [(45, 1062.14, 579.74, 578.49), (46, 1100.0, 579.0, 577.8)]


def test_join_keeps_the_repeated_point_once():
    j = join_sheets([_sheet(1, 1, 2, S1), _sheet(1, 2, 2, S2)])
    assert [p.name for p in j.points] == ["P44", "P45", "P46"]
    assert j.joints == 1 and j.dropped == ["P45"] and j.flags == []
    assert j.steps[0].check is not None and j.steps[0].check.ok


def test_join_within_tolerance_and_mismatch_failure():
    ok = [(45, 1062.15, 579.74, 578.49), *S2[1:]]  # 0.01 m <= 0.015 m
    assert join_sheets([_sheet(1, 1, 2, S1), _sheet(1, 2, 2, ok)]).joints == 1
    bad = [(45, 1062.14, 579.74, 578.52), *S2[1:]]  # 0.03 m > 0.015 m
    with pytest.raises(JoinError) as e:
        join_sheets([_sheet(1, 1, 2, S1), _sheet(1, 2, 2, bad)])
    assert "feuille 1/2" in e.value.message and "feuille 2/2" in e.value.message
    assert "P45" in e.value.message


def test_missing_sheet_and_numbering_break_are_flagged():
    far = [(60, 1500.0, 570.0, 568.8)]
    j = join_sheets([_sheet(1, 1, 3, S1), _sheet(1, 3, 3, far)])
    assert any("2/3" in f for f in j.flags) and any("rupture de numérotation" in f for f in j.flags)


def test_group_by_pl_orders_by_sheet_number():
    a, b, c = _sheet(1, 2, 2, S2), _sheet(1, 1, 2, S1), _sheet(2, 1, 1, S1)
    g = group_by_pl([a, b, c])
    assert [s.title.sheet_index for s in g[1]] == [1, 2] and len(g[2]) == 1
