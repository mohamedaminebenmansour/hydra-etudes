"""M10 pipes and PV de réception: synthetic lots, hand-calculated values (tolerance 1 %)."""

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pipes, pv_reception
from hydra_etudes.m10_reseau.pv_reception import PVLot


def by_id(steps):
    return {s.id: s for s in steps}


def test_select_sdr11_hand_values():
    # DE 110 SDR 11: e = 10.0, sigma_s = 10 / 1.25 = 8 MPa, PN = 20*8/10 = 16 bar,
    # Di = 110 - 20 = 90 mm, DE / e = 11.0
    p, steps = pipes.select(110, series="SDR11")
    assert (p.e_mm, p.sdr) == (10.0, 11)
    assert p.sigma_s_mpa == pytest.approx(8.0)
    assert p.PN_bar == pytest.approx(16.0) and p.PN_kpa == pytest.approx(1600.0)
    assert p.Di_mm == pytest.approx(90.0) and p.Di_m == pytest.approx(0.090)
    assert p.sdr_real == pytest.approx(11.0)
    assert p.roughness_m == pytest.approx(1e-5) and p.hazen_williams_c == 150
    assert p.designation == "PEHD PE100 DE 110 PN 16 (SDR11)"
    s = by_id(steps)["M10.PIPE.DE110_SDR11.Di"]
    assert s.title == "Diamètre intérieur" and s.substituted == "Di = 110 - 2 × 10.0"
    assert len(steps) == 4


def test_select_by_pn():
    # PN 10 -> 20*8/(17-1) = 10 -> SDR 17 ; DE 110: e = 6.6, Di = 110 - 13.2 = 96.8
    p, _ = pipes.select(110, PN_bar=10)
    assert p.series == "SDR17" and p.Di_mm == pytest.approx(96.8)
    assert pipes.series_for_pn(16) == "SDR11"


def test_pn_follows_the_design_coefficient():
    # C = 1.6 -> sigma_s = 6.25 MPa -> SDR 11: 20*6.25/10 = 12.5 bar
    cfg = load_config("pipes")
    cfg["materials"]["PE100"]["design_coefficient"] = 1.6
    assert pipes.select(110, series="SDR11", cfg=cfg)[0].PN_bar == pytest.approx(12.5)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"DE_mm": 115, "series": "SDR11"}, "DE 115 SDR11 absent du catalogue"),
        ({"DE_mm": 110, "series": "SDR26"}, "Série SDR26 absente"),
        ({"DE_mm": 110, "PN_bar": 25}, "PN 25 absent du catalogue"),
        ({"DE_mm": 110}, "soit la série"),
        ({"DE_mm": 110, "PN_bar": 16, "series": "SDR11"}, "soit la série"),
        ({"DE_mm": 110, "PN_bar": 16, "material": "PVC"}, "Matériau PVC absent"),
    ],
)
def test_select_errors_in_french(kwargs, message):
    with pytest.raises(ValueError, match=message):
        pipes.select(**kwargs)


def test_catalogue_is_consistent():
    """Typing errors: ISO 4065 wall e = DE / (2 S + 1),
    S = 10^0.6 (SDR 9), 10^0.7 (SDR 11) or 10^0.9 (SDR 17).

    The standard rounds up to 0.1 mm (a few hundredths of a tenth are dropped), minimum 2.0 mm:
    0 to 0.1 mm above the formula, so a wall typed 0.1 mm wrong is seen.
    DE 280 SDR 11: 280 / 11.024 = 25.40 ; DE 110 SDR 17: 110 / 16.887 = 6.51 -> 6.6.
    """
    all_pipes = pipes.catalogue()
    tolerances = load_config("pipes")["tolerances"]["od_plus_mm"]
    assert len(all_pipes) == 66
    for p in all_pipes:
        ratio = 2 * 10 ** {9: 0.6, 11: 0.7, 17: 0.9}[p.sdr] + 1
        wall = p.DE_mm / ratio
        assert -0.005 <= p.e_mm - wall < 0.1 or p.e_mm == 2.0, p.designation
        assert p.DE_mm in tolerances


def test_catalogue_agrees_with_the_pehd_of_m1():
    """hydraulics.yaml has its own DEMO PEHD PN10 list (M1): same internal diameters."""
    for row in load_config("hydraulics")["materials"]["pehd"]["dn_list"]:
        p, _ = pipes.select(row["dn_mm"], PN_bar=10)
        assert p.Di_m == pytest.approx(row["d_int_m"], rel=1e-3)


# --------------------------------------------------------------------------- #
# PV de réception (synthetic lot)
# --------------------------------------------------------------------------- #

LOT = {
    "lot": "A1", "DE_mm": 110, "e_mm": 10.0,
    "measured_OD_mm": [110.2, 110.4], "measured_e_min_mm": [10.1, 10.2],
    "measured_e_max_mm": [10.4, 10.5], "elongation_pct": 500.0,
    "mfr_compound": 0.25, "mfr_pipe": 0.27, "oit_minutes": 30.0, "shrinkage_pct": 1.5,
}  # fmt: skip


def test_hydrostatic_pressure_and_tolerance_by_hand():
    # p = 2 * 12 * 10 / (110 - 10) = 2.4 MPa = 24 bar
    assert pipes.hydrostatic_pressure(12.0, 110, 10.0) == pytest.approx(24.0)
    # 0.1 * 10 + 0.1 = 1.1 ; 0.1 * 6.6 + 0.1 = 0.76 -> 0.8
    assert pv_reception.wall_tolerance(10.0, 0.1, 0.1, 0.1) == pytest.approx(1.1)
    assert pv_reception.wall_tolerance(6.6, 0.1, 0.1, 0.1) == pytest.approx(0.8)


def test_accepted_lot():
    res, steps = pv_reception.run(PVLot(**LOT))
    assert res.dimensions_ok and res.elongation_ok and res.mfr_ok and res.oit_ok
    assert res.shrinkage_ok and res.not_given == []
    assert res.mfr_change_pct == pytest.approx(8.0)  # (0.27 - 0.25) / 0.25
    assert res.test_pressure_nominal_bar == pytest.approx(24.0)
    # mean OD 110.3, mean wall (10.1+10.2+10.4+10.5)/4 = 10.3: 240 * 10.3 / 100.0 = 24.72 bar
    assert res.test_pressure_measured_bar == pytest.approx(24.72, rel=1e-4)
    # minimum wall 10.1: 240 * 10.1 / 100.2 = 24.19 bar
    assert res.test_pressure_min_wall_bar == pytest.approx(24.19, rel=1e-3)
    d = by_id(steps)
    assert d["M10.PV.A1.OD_max"].value == pytest.approx(110.7)  # 110 + 0.7
    assert d["M10.PV.A1.e_max"].value == pytest.approx(11.1)
    assert sum(s.check is not None for s in steps) == 8
    assert d["M10.PV.A1.check_MFR"].substituted == "8.00 ≤ 20.0"


@pytest.mark.parametrize(
    ("change", "verdict"),
    [
        ({"measured_OD_mm": [109.9, 110.2]}, "dimensions_ok"),  # < DE
        ({"measured_OD_mm": [110.2, 110.8]}, "dimensions_ok"),  # > 110.7
        ({"measured_e_min_mm": [9.9, 10.2]}, "dimensions_ok"),  # < e
        ({"measured_e_max_mm": [10.4, 11.2]}, "dimensions_ok"),  # > 11.1
        ({"e_max_mm": 10.4}, "dimensions_ok"),  # limit printed on the PV: 10.5 > 10.4
        ({"elongation_pct": 349.0}, "elongation_ok"),
        ({"mfr_pipe": 0.19}, "mfr_ok"),  # -24 %
        ({"mfr_pipe": 0.31}, "mfr_ok"),  # +24 %
        ({"oit_minutes": 9.0}, "oit_ok"),
        ({"shrinkage_pct": 3.1}, "shrinkage_ok"),
    ],
)
def test_one_bad_measurement_fails_its_verdict_only(change, verdict):
    res, steps = pv_reception.run(PVLot(**{**LOT, **change}))
    verdicts = {k: v for k, v in res.model_dump().items() if k.endswith("_ok")}
    assert [k for k, v in verdicts.items() if v is False] == [verdict]
    assert sum(s.ok is False for s in steps) == 1


def test_missing_measurements_are_never_a_pass():
    res, steps = pv_reception.run(PVLot(lot="B", DE_mm=110, e_mm=10.0, measured_OD_mm=[110.1]))
    assert res.dimensions_ok is None and res.mfr_ok is None and res.oit_ok is None
    assert res.test_pressure_measured_bar is None
    assert "Allongement à la rupture" in res.not_given and len(res.not_given) == 6
    assert by_id(steps)["M10.PV.B.non_fourni"].title == "Mesures absentes du PV"
    # a failed dimension wins over a missing one
    res, _ = pv_reception.run(PVLot(lot="B", DE_mm=110, e_mm=10.0, measured_OD_mm=[109.0]))
    assert res.dimensions_ok is False


def test_adapters_on_synthetic_inputs():
    from hydra_etudes import validation_registry as vr

    cat = vr.m10_pipes_adapter({})
    assert cat["PN_SDR17_PE100_bar"] == 10.0 and cat["Di_110_SDR11_mm"] == pytest.approx(90.0)
    assert cat["SDR_110x10_0"] == pytest.approx(11.0)
    out = vr.m10_pv_adapter(
        {"lot_1": {"DE_nom": 110, "e_nom": 10.0, "OD_mean": 110.3, "e_measured": [10.2, 10.4],
                   "test_stress_mpa": 10.0}}
    )  # fmt: skip
    # 2 * 10 * 10.3 / 100 = 2.06 MPa = 20.6 bar
    assert out["lot_1_test_pressure_bar_measured"] == pytest.approx(20.6)
    assert out["lot_1_dimensions_ok"] is True and out["lot_1_OIT_ok"] is None
    with pytest.raises(ValueError, match="unknown input keys"):
        vr.m10_pv_adapter({"lot_1": {"DE_nom": 110, "e_nom": 10.0, "foo": 1}})


def test_select_sdr9_pn20_hand_values():
    # PN 20 -> 20*8/(9-1) = 20 -> SDR 9 ; DE 160: e = 17.9 (EN 12201-2), Di = 160 - 35.8 = 124.2
    p, _ = pipes.select(160, PN_bar=20)
    assert p.series == "SDR9" and p.e_mm == 17.9
    assert p.PN_bar == pytest.approx(20.0) and p.Di_mm == pytest.approx(124.2)
