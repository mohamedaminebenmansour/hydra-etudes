"""M11 quantities (spec_M11 §2.6): hand calculations, Chaâmba, ref_07.

Per DE / PN: L = sum(L_i), L_cde = L x 1.05, m = pi (DE - e) e 955, h = 0.80 + DE,
V_d = 0.60 h L, V_c = pi DE² / 4 L, V_r = V_d - V_c (DEMO values of network_costs.yaml /
etude_aep.yaml). Tolerance 1 % (CLAUDE.md).
"""

import math

import pytest

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import quantities as qty
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.trace import Trace

REL = 0.01
CFG = load_config("etude_aep")
COSTS = load_config("network_costs")
CHAAMBA = ETUDE_ROOT / "chaamba"


def test_group_and_trench_by_hand():
    g = qty.group_lengths(
        {"1": 100.0, "2": 50.0, "3": 25.0, "4": 10.0},
        {"1": (63, 10), "2": (110, 10), "3": (63, 10), "4": (63, 16)},
    )
    assert list(g) == ["DE110_PN10", "DE63_PN16", "DE63_PN10"]
    assert g["DE63_PN10"] == {"1": 100.0, "3": 25.0}
    # h = 0.8 + 0.11 = 0.91 ; V_d = 0.6 x 0.91 x 100 = 54.6 ; V_c = pi 0.0121 / 4 x 100 = 0.950
    h, Vd, Vc, Vr, Ve = qty.trench(0.110, 100.0, 0.60, 0.80)
    assert (h, Vd) == (pytest.approx(0.91), pytest.approx(54.6))
    assert Vc == pytest.approx(0.9503, rel=REL) and Vr == pytest.approx(53.65, rel=REL)
    assert Ve == pytest.approx(Vc)


def test_line_by_hand():
    """DE110 PN10 (e 6.6), 1000 m: L_cde 1050 m, m = pi x 0.1034 x 0.0066 x 955 = 2.0475 kg/m,
    M = 2149.9 kg ; V_d = 0.6 x 0.91 x 1000 = 546 m3 ; V_c = 9.503 m3 ; cost DEMO
    = 2149.9 x 8 + 1000 x 5 + 546 x 12 + 536.5 x 6 + 9.503 x 8 = 31 942 TND."""
    r, steps = qty.line(
        "T", "test", {"DE110_PN10": {"a": 600.0, "b": 400.0}}, {"DE110_PN10": (110.0, 10.0)},
        CFG, COSTS,
    )  # fmt: skip
    c = r.classes[0]
    assert c.length_m == pytest.approx(1000.0) and c.pipes == ["a", "b"]
    assert c.length_order_m == pytest.approx(1050.0)
    assert c.mass_kg == pytest.approx(2.0475 * 1050, rel=REL)
    assert c.excavation_m3 == pytest.approx(546.0, rel=REL)
    assert c.backfill_m3 == pytest.approx(536.5, rel=REL)
    expected = 2.0475 * 1050 * 8 + 1000 * 5 + 546 * 12 + 536.5 * 6 + 9.503 * 8
    assert r.total == pytest.approx(expected, rel=REL)
    assert len({s.id for s in steps}) == len(steps)


def test_appurtenances_by_hand():
    """5 x 3000 + 1 x 2500 + 2 x 400 + 8 x 900 + 13 x 1100 + 4 x 800 = 43 000 ;
    chambers (8 + 13 + 4) x 700 = 17 500 ; total 60 500 TND (DEMO)."""
    counts = {"bornes_fontaines": 5, "potence": 1, "branchements_prives": 2, "ventouses": 8,
              "vidanges": 13, "vannes_sectionnement": 4}  # fmt: skip
    r, _ = qty.appurtenances(counts, CFG, COSTS)
    assert next(x for x in r.rows if x.id == "regard").quantity == 25
    assert r.total == pytest.approx(60500.0)
    with pytest.raises(ValueError):
        qty.appurtenances({"inconnu": 1}, CFG, COSTS)


def test_compare_table():
    rows, _ = qty.compare_table(
        {"A": 2566.84, "B": 500.62, "C": 419.02}, {"A": 2567, "B": 920}, 0.5, {"B": "pourquoi"}
    )
    by = {r.key: r for r in rows}
    assert by["A"].status == "conforme" and by["A"].diff_m == pytest.approx(-0.16)
    assert by["B"].status == "différent" and by["B"].note == "pourquoi"
    assert by["C"].study_m is None and by["C"].status == "différent"


# --------------------------------------------------------------------------- #
# Chaâmba study
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def chaamba():
    if not (CHAAMBA / "project.yaml").is_file():
        pytest.skip("data/real/chaamba absent")
    return qty.run_quantities("chaamba", CHAAMBA)


def test_chaamba_lengths(chaamba):
    """Sum of pipes.csv = 8512.93 m. PN rule as written: pipes 9 (DE90) and 10 (DE63) PN16."""
    res, _ = chaamba
    assert res.total_length_m == pytest.approx(8512.93, abs=1e-6)
    assert res.by_DE_PN_m == pytest.approx({
        "DE110_PN10": 2566.84, "DE90_PN16": 419.02, "DE90_PN10": 500.62, "DE75_PN10": 1468.93,
        "DE63_PN16": 1001.76, "DE63_PN10": 2555.76,
    })  # fmt: skip
    # information only: PN of the study's table for pipe 9 (never in the engine's quantities)
    assert res.by_DE_PN_study_pn_m == pytest.approx({
        "DE110_PN10": 2566.84, "DE90_PN10": 919.64, "DE75_PN10": 1468.93, "DE63_PN16": 1001.76,
        "DE63_PN10": 2555.76,
    })  # fmt: skip
    status = {c.key: c.status for c in res.comparison}
    assert status == {"DE110_PN10": "conforme", "DE90_PN16": "différent",
                      "DE90_PN10": "différent", "DE75_PN10": "conforme", "DE63_PN16": "conforme",
                      "DE63_PN10": "conforme"}  # fmt: skip
    assert "Conduite 9" in next(c for c in res.comparison if c.key == "DE90_PN10").note


def test_chaamba_rising_main_and_cost(chaamba):
    res, steps = chaamba
    assert set(res.rising_main) == {"DE75", "DE110"}
    de75 = {c.key: c.length_m for c in res.rising_main["DE75"].classes}
    assert de75 == {"DE75_PN16": 600.0, "DE75_PN10": 2524.0}
    assert res.rising_main["DE110"].length_m == pytest.approx(3124.0)
    assert res.appurtenances.total == pytest.approx(60500.0)
    assert res.total_distribution == pytest.approx(res.distribution.total + 60500.0)
    for key, r in res.rising_main.items():
        assert res.total_with_variant[key] == pytest.approx(res.total_distribution + r.total)
    assert "DEMO" in res.price_label
    trace = Trace(steps=steps)
    assert len({s.id for s in trace.steps}) == len(trace.steps)
    assert {s.id.split(".")[1] for s in trace.steps} == {"PRJ", "QTY"}
    assert all(s.module == "M11" and s.reference for s in trace.steps)
    assert math.isfinite(res.distribution.total)


@pytest.mark.slow
def test_ref_07_quantities():
    report = validation.run()
    items = {i.key: i for i in report.items if i.block == "quantities"}
    if not items:
        pytest.skip("ref_07 skipped (data absent)")
    assert items["total_length_m"].result == validation.GREEN, validation.summary_text(report)
    # INCONSISTENT in the study (PN of pipe 9): not compared, explained in the note
    by = items["by_DE_PN_m"]
    assert by.result == validation.GREY
    assert "DE90_PN16 419.02" in by.note and "DE90_PN10 919.64" in by.note
