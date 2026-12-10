"""Pump-trip screening of rising mains (review C1, C2, C4): m10_reseau/transient.py and the
closed-valve check of M10 hydraulics. Hand values, tolerance 1 %."""

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics, pipes, transient
from hydra_etudes.m10_reseau.hydraulics import Scenario
from hydra_etudes.m10_reseau.profile import parse_profile

TRIP = load_config("network_criteria")["water_hammer"]["pump_trip"]
HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
VALLEY = HEADER + "".join(
    f"{i},{pk},{z + 1},{z},1.00,\n"
    for i, (pk, z) in enumerate([(10, 100), (510, 60), (1010, 90), (1510, 80)], 1)
)


# Mendiluce ---------------------------------------------------------------------------


@pytest.mark.parametrize(("slope", "C"), [(0.05, 1.0), (0.20, 1.0), (0.30, 0.5), (0.40, 0.0),
                                          (0.60, 0.0)])  # fmt: skip
def test_mendiluce_C(slope, C):
    assert transient.mendiluce_C(slope, 0.20, 0.40) == pytest.approx(C)


@pytest.mark.parametrize(("L", "K"), [(300, 2.0), (500, 2.0), (900, 1.5), (1500, 1.5), (3000, 1.0)])
def test_mendiluce_K(L, K):
    assert transient.mendiluce_K(L, TRIP["mendiluce"]["k_by_length"]) == K


def test_mendiluce_time_by_hand():
    # L 2000 m, V 1.2 m/s, Hm 60 m: C = 1 (3 %), K = 1 -> T = 1 + 2000 x 1.2 / (9.81 x 60) = 5.077 s
    s = transient.stop_strategy(TRIP)
    assert isinstance(s, transient.MendiluceStop)
    assert s.time(2000.0, 1.2, 60.0, 9.81) == pytest.approx(5.077, rel=1e-3)
    with pytest.raises(ValueError, match="manométrique"):
        transient.mendiluce_time(2000.0, 1.2, 0.0, 9.81, 1.0, 1.0)
    with pytest.raises(ValueError, match="dernière ligne"):
        transient.mendiluce_K(5000.0, [{"max_m": 500, "K": 2.0}])


def test_given_value_wins_and_fixed_method():
    assert transient.stop_strategy(TRIP, 3.5).time(1.0, 1.0, 1.0, 9.81) == 3.5
    fixed = transient.stop_strategy({**TRIP, "stop_time_method": "fixed"})
    assert fixed.time(1.0, 1.0, 1.0, 9.81) == TRIP["fixed_s"]
    with pytest.raises(ValueError, match="inconnue"):
        transient.stop_strategy({**TRIP, "stop_time_method": "guess"})
    with pytest.raises(ValueError, match="négatif"):
        transient.FixedStop(-1.0)


# Envelope --------------------------------------------------------------------------


def test_envelopes_by_hand():
    # L 1000 m, a 300 m/s, T 4 s: x0 = 1000 - 600 = 400 m ; x = 700 m -> 10 x 300 / 600 = 5 m
    assert transient.plateau_length(1000.0, 300.0, 4.0) == 400.0
    lin = transient.envelope("pump_trip_linear", 1000.0, 300.0, 4.0, 10.0)
    assert (lin(0.0), lin(400.0), lin(700.0), lin(1000.0)) == pytest.approx((10, 10, 5, 0))
    # slow stop (T >= 2 L / a): no plateau, linear from the pump
    slow = transient.envelope("pump_trip_linear", 1000.0, 300.0, 10.0, 10.0)
    assert slow(500.0) == pytest.approx(5.0)
    uni = transient.envelope("uniform", 1000.0, 300.0, 4.0, 10.0)
    assert uni(1000.0) == 10.0
    with pytest.raises(ValueError, match="inconnue"):
        transient.envelope("cfd", 1.0, 1.0, 1.0, 1.0)


def test_local_high_points():
    assert transient.local_high_points([1, 3, 2, 5, 4]) == [1, 3]
    assert transient.local_high_points([5, 3, 4]) == [0, 2]  # both ends higher than neighbour
    assert transient.local_high_points([1, 2, 2, 1]) == [1, 2]  # a flat top counted on both


# Closed valve (C4) -------------------------------------------------------------------


def _hyd(H0, series, ratio):
    crit = load_config("network_criteria")["hydraulics"] | {"water_temperature_c": 20.0}
    prof = parse_profile(VALLEY, {"level_reference": "axis"})
    pipe = pipes.select(110, series=series)[0]
    scn = Scenario(Q_m3_s=0.005, H0_m=H0, static_downstream=True, shutoff_ratio=ratio)
    res, steps = hydraulics.run(prof, pipe, scn, cfg=crit, gamma_w=10.0)
    return res, {s.id.removeprefix("M10.HYD.NOM."): s for s in steps}


def test_closed_valve_head_by_hand():
    # H0 150, pump at z 100: Hm = 50 m, H_sh = 100 + 1.25 x 50 = 162.5 m ; z_min 60 ->
    # P_sh = 102.5 m = 10.25 bar > PN 10 (SDR 17): fails, with the relief valve remark
    res, s = _hyd(150.0, "SDR17", 1.25)
    assert s["Hm_pompe"].value == pytest.approx(50.0)
    assert s["H_vanne_fermee"].value == pytest.approx(162.5)
    assert s["P_vanne_fermee"].value == pytest.approx(10.25)
    assert not s["check_PN_vanne_fermee"].check.ok
    assert "M10.HYD.NOM.check_PN_vanne_fermee" in res.failed
    assert any("soupape de décharge" in r for r in res.remarks)
    # PN 16 (SDR 11) holds it
    _, s16 = _hyd(150.0, "SDR11", 1.25)
    assert s16["check_PN_vanne_fermee"].check.ok
    # gravity pipe: no shut-off check
    _, sg = _hyd(150.0, "SDR17", None)
    assert "check_PN_vanne_fermee" not in sg
    with pytest.raises(ValueError, match="< 1"):
        transient.shutoff_head(50.0, 0.9)
