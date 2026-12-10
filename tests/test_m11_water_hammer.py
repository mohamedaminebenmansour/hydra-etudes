"""M11 water hammer of the rising main (spec_M11 §2.5): hand calculations, Chaâmba, ref_07.

a = sqrt((K / rho) / (1 + K / E * Di / e)), K 2.2 GPa, E 1.1 GPa (DEMO), rho 1000;
dH = a V / g (Joukowsky), g 9.81; P_cav = (p_v - p_atm) / gamma_w + 2, gamma_w 10 (DEMO);
dH_adm = min(100 (k PN - P_stat) / gamma_w ; P_dyn_haut - P_cav), k 1.25. Tolerance 1 % (CLAUDE.md).
"""

import math

import pytest

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import water_hammer as wh
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.trace import Trace

REL = 0.01
CFG = load_config("etude_aep")
CHAAMBA = ETUDE_ROOT / "chaamba"
VARIANTS = CFG["projects"]["chaamba"]["pumping"]["rising_main_variants"]
Q = 1.0e-3


def _k():
    return wh.Constants(
        g=9.81, K=2.2e9, rho=1000.0, E_pa=1.1e9, a_ref=400.0, k_surge=1.25, gamma_w=10.0,
        p_vapour_kpa=2.34, cavitation_margin_m=2.0,
        atmosphere={"p0_kpa": 101.325, "c_per_m": 2.25577e-5, "n": 5.25588},
        pump_trip=load_config("network_criteria")["water_hammer"]["pump_trip"],
    )  # fmt: skip


def _variant(key, T=0.0, study=None):
    return wh.variant(
        key, VARIANTS[key], Q, 3124.0, 777.19, 676.4, 776.54, T, _k(), study,
        {"tol_pct": 1.0, "approx_pct": 5.0},
    )  # fmt: skip


# --------------------------------------------------------------------------- #
# Hand calculations
# --------------------------------------------------------------------------- #


def test_formulas_by_hand():
    assert wh.travel_time([600.0, 2524.0], [339.75, 269.31]) == pytest.approx(11.138, rel=REL)
    # one section: = M10 Michaud 2 L V / (g T)
    assert wh.michaud_line([1000.0], [0.5], 9.81, 20.0) == pytest.approx(5.097, rel=REL)
    # min(100 x 12.5 / 10 - 100.79 ; 0.65 + 7.0) = min(24.21 ; 7.65)
    assert wh.allowed_surge([20.0, 12.5], 100.79, 10.0, 0.65, -7.0) == pytest.approx(7.65, rel=REL)
    assert wh.allowed_surge([12.5], 120.0, 10.0, 0.65, -7.0) == pytest.approx(5.0, rel=REL)


def test_de75_by_hand():
    """T1 DE75 PN16 (Di 61.4, e 6.8): a = sqrt(2.2e6 / 19.06) = 339.75 m/s, V = 0.3377 m/s,
    dH = 339.75 x 0.3377 / 9.81 = 11.70 m (400 m/s: 13.77 m). T2 DE75 PN10 (Di 66, e 4.5):
    a = 269.31 m/s, V = 0.2923 m/s. t = 600 / 339.75 + 2524 / 269.31 = 11.14 s, T_c = 22.28 s.
    P_stat = 777.19 - 676.4 = 100.79 m ; P_dyn_haut = 0.65 m ; p_atm(776.54) = 92.33 kPa,
    P_cav = (2.34 - 92.33) / 10 + 2 = -7.00 m ; P_min = 0.65 - 11.70 = -11.05 m < P_cav
    -> protection required ; dH_adm = 7.65 m."""
    v, steps = _variant("DE75")
    s1, s2 = v.sections
    assert s1.celerity_m_s == pytest.approx(339.75, rel=REL)
    assert s1.V_m_s == pytest.approx(0.3377, rel=REL)
    assert s2.celerity_m_s == pytest.approx(269.31, rel=REL)
    assert s2.V_m_s == pytest.approx(0.2923, rel=REL)
    assert v.travel_time_s == pytest.approx(11.138, rel=REL)
    assert v.T_critical_s == pytest.approx(22.28, rel=REL)
    assert v.rapid and v.dH_m == pytest.approx(11.70, rel=REL)
    assert v.dH_reference_m == pytest.approx(13.77, rel=REL)
    assert v.P_stat_m == pytest.approx(100.79, rel=1e-6)
    assert v.P_cav_m == pytest.approx(-7.00, rel=REL)
    assert v.P_min_high_m == pytest.approx(-11.05, rel=REL)
    assert v.dH_allowed_m == pytest.approx(7.65, rel=REL)
    assert v.protection_required
    assert any("cavitation" in r for r in v.reasons)
    # P_max = (100.79 + 11.70) / 10 = 11.25 bar <= 20 (PN16) and 12.5 (PN10)
    assert s1.P_max_bar == pytest.approx(11.25, rel=REL) and s1.surge_ok and s2.surge_ok
    t = Trace(steps=steps)
    assert not t.get("M11.WH.DE75.protection").ok
    assert not t.get("M11.WH.DE75.check_cavitation").ok


def test_de110_by_hand():
    """DE110 PN10 (Di 96.8, e 6.6): a = 269.31 m/s, V = 0.1359 m/s, dH = 3.73 m (400 m/s: 5.54 m)
    <= 7.65 m: no protection by the criterion."""
    v, _ = _variant("DE110")
    assert v.length_m == pytest.approx(3124.0)
    assert v.sections[0].celerity_m_s == pytest.approx(269.31, rel=REL)
    assert v.dH_m == pytest.approx(3.73, rel=REL)
    assert v.dH_reference_m == pytest.approx(5.54, rel=REL)
    assert v.P_min_high_m == pytest.approx(0.65 - 3.73, rel=REL)
    assert not v.protection_required and v.reasons == []


def test_slow_stop_uses_michaud():
    """T = 60 s > T_c = 22.28 s: dH = 2 (600 x 0.3377 + 2524 x 0.2923) / (9.81 x 60) = 3.195 m."""
    v, steps = _variant("DE75", T=60.0)
    assert not v.rapid
    assert v.dH_m == pytest.approx(3.195, rel=REL)
    assert "Michaud" in Trace(steps=steps).get("M11.WH.DE75.dH").reference
    with pytest.raises(ValueError):
        _variant("DE75", T=-1.0)


def test_study_envelope_by_hand():
    """790.96 - 777.19 = 13.77 ; 777.19 - 763.03 = 14.16 ; band 778.48 - 775.51 = 2.97 ;
    777.19 - 773.05 = 4.14."""
    env = {
        "arret_sans_protection": [(1, 790.96, 763.03), (2, 777.19, 777.19)],
        "demarrage_avec_protection": [(1, 778.48, 775.51), (2, 777.19, 777.19)],
        "arret_avec_protection": [(1, 790.96, 773.05), (2, 777.19, 777.19)],
    }
    st, _ = wh.study_envelope(env, CFG["water_hammer"]["envelope_cases"], 777.19, True, "f.csv")
    assert st.surge_up_m == pytest.approx(13.77, abs=1e-9)
    assert st.surge_down_m == pytest.approx(14.16, abs=1e-9)
    assert st.start_band_m == pytest.approx(2.97, abs=1e-9)
    assert st.stop_down_with_m == pytest.approx(4.14, abs=1e-9)
    v, _ = _variant("DE75", study=st)
    assert v.study_diff_pct == pytest.approx((11.70 - 13.77) / 13.77 * 100, rel=REL)
    assert v.study_status == "non reproduit"
    assert abs(v.study_diff_400_pct) < 0.1  # the study used a = 400 m/s
    with pytest.raises(ValueError):
        wh.study_envelope({}, CFG["water_hammer"]["envelope_cases"], 777.19, True, "f.csv")


def test_read_envelopes_rejects_bad_file(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("case,node,h_max_m\nx,1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="colonnes absentes"):
        wh.read_envelopes(p)


# --------------------------------------------------------------------------- #
# Chaâmba study
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def chaamba():
    if not (CHAAMBA / "project.yaml").is_file():
        pytest.skip("data/real/chaamba absent")
    return wh.run_water_hammer("chaamba", CHAAMBA)


def test_chaamba_both_variants(chaamba):
    res, _ = chaamba
    assert set(res.variants) == {"DE75", "DE110"}
    assert res.variants["DE75"].dH_m == pytest.approx(11.70, rel=REL)
    assert res.variants["DE110"].dH_m == pytest.approx(3.73, rel=REL)
    assert res.variants["DE75"].protection_required
    assert not res.variants["DE110"].protection_required
    assert res.study is not None and res.study.nodes == 17 and res.study_protects
    assert res.study.surge_up_m == pytest.approx(13.77, abs=1e-6)
    assert "Protection anti-bélier nécessaire pour DE75" in res.conclusion
    assert "400 m/s" in res.conclusion
    assert {n.key for n in res.notes} >= {"rising_main.diameter", "rising_main.length_m"}


def test_chaamba_flow_input_and_steps(chaamba):
    """q 2 L/s doubles V and dH (Joukowsky is linear in V)."""
    res, steps = chaamba
    two, _ = wh.run_water_hammer("chaamba", CHAAMBA, q_l_s=2.0)
    assert two.variants["DE75"].dH_m == pytest.approx(2 * res.variants["DE75"].dH_m, rel=1e-9)
    trace = Trace(steps=steps)
    assert len({s.id for s in trace.steps}) == len(trace.steps)
    assert {s.id.split(".")[1] for s in trace.steps} == {"PRJ", "WH"}
    assert all(s.module == "M11" and s.reference for s in trace.steps)
    with pytest.raises(ValueError):
        wh.run_water_hammer("chaamba", CHAAMBA, q_l_s=0.0)


@pytest.mark.slow
def test_ref_07_water_hammer():
    report = validation.run()
    items = {i.key: i for i in report.items if i.block == "water_hammer"}
    if not items:
        pytest.skip("ref_07 skipped (data absent)")
    surge = items["surge_without_protection_m"]
    assert surge.result == validation.GREEN, validation.summary_text(report)
    assert surge.computed == pytest.approx(11.70, rel=REL)
    assert "DE110" in surge.note and "400 m/s" in surge.note
    # no expected value in ref_07: never compared, the flag is in the note
    prot = items["protection_effect"]
    assert prot.result == validation.GREY
    assert "PROTECTION NÉCESSAIRE" in prot.note
    assert math.isclose(len(items), 2)


# --------------------------------------------------------------------------- #
# Review C1, C2, C4: high point from the long profile, stop time, closed valve
# --------------------------------------------------------------------------- #


def test_high_point_from_the_long_profile_by_hand():
    """DE75, T = 10 s (< T_c 22.28 s): dH = 11.70 m. a_eq = 3124 / 11.138 = 280.5 m/s,
    x0 = 3124 - 280.5 x 10 / 2 = 1721.6 m. Hump at x = 2000 m, z = 777.0: dH(x) = 11.70 x
    1124 / 1402.4 = 9.377 m, P_min = 777.19 - 777.0 - 9.377 = -9.19 m < P_cav -7.00: fails,
    while the arrival (0.65 m, no surge at the reservoir) would pass."""
    prof = [(0.0, 676.4), (1000.0, 760.0), (2000.0, 777.0), (3124.0, 776.54)]
    v, steps = wh.variant(
        "DE75", VARIANTS["DE75"], Q, 3124.0, 777.19, 676.4, 776.54, 10.0, _k(), None,
        {"tol_pct": 1.0, "approx_pct": 5.0}, profile=prof,
    )  # fmt: skip
    t = Trace(steps=steps)
    assert t.get("M11.WH.DE75.x0").value == pytest.approx(1721.6, rel=REL)
    assert t.get("M11.WH.DE75.dH_haut").value == pytest.approx(9.377, rel=REL)
    assert v.high_point_checked and v.high_point_m == 2000.0
    assert v.P_min_high_m == pytest.approx(-9.19, rel=REL)
    assert not t.get("M11.WH.DE75.check_cavitation").ok
    assert "non vérifiés" not in v.text and wh.transient.SCREENING in v.text


def test_without_profile_the_arrival_is_said_unchecked():
    v, steps = _variant("DE75")
    assert not v.high_point_checked and v.high_point_m is None
    assert "points hauts intermédiaires non vérifiés" in v.text
    assert "NON VÉRIFIÉS" in Trace(steps=steps).get("M11.WH.DE75.P_dyn_haut").note


def test_mendiluce_stop_time_by_hand():
    """Hm = 777.19 - 676.4 = 100.79 m, Hm / L = 0.032 -> C = 1 ; L 3124 > 1500 -> K = 1 ;
    T = 1 + 3124 x 0.3377 / (9.81 x 100.79) = 1 + 1.067 = 2.067 s < T_c: Joukowsky kept."""
    v, steps = _variant("DE75", T=None)
    t = Trace(steps=steps)
    assert t.get("M11.WH.DE75.C_Mendiluce").value == 1.0
    assert t.get("M11.WH.DE75.K_Mendiluce").value == 1.0
    assert v.stop_time_s == pytest.approx(2.067, rel=REL)
    assert v.rapid and v.dH_m == pytest.approx(11.70, rel=REL)


def test_closed_valve_head_by_hand():
    """P_sh = 1.25 x 100.79 = 125.99 m = 12.60 bar (gamma_w 10): above PN 10 (f_T 1 here, 20 °C)
    -> T2 (PN 10) fails, T1 (PN 16) passes."""
    v, steps = _variant("DE75")
    t = Trace(steps=steps)
    assert v.P_shutoff_m == pytest.approx(125.99, rel=REL)
    assert t.get("M11.WH.DE75.T1.check_vanne_fermee").ok
    assert not t.get("M11.WH.DE75.T2.check_vanne_fermee").ok
    assert "soupape de décharge" in v.text and "T2" in v.text


def test_profile_file_is_read(tmp_path):
    csv = tmp_path / "refoulement.csv"
    csv.write_text("point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
                   "1,0,677.4,676.4,1.00,\n2,2000,778.0,777.0,1.00,\n"
                   "3,3124,777.54,776.54,1.00,\n", encoding="utf-8")  # fmt: skip
    project, _ = wh.read_project("chaamba", CHAAMBA, CFG)
    raw = {**project.raw, "rising_main": {**project.raw["rising_main"], "profile": csv.name}}
    project = project.model_copy(update={"raw": raw})
    prof = wh.rising_main_profile(project, CFG["water_hammer"], tmp_path)
    assert prof == [(0.0, 676.4), (2000.0, 777.0), (3124.0, 776.54)]
    raw["rising_main"]["profile"] = "absent.csv"
    with pytest.raises(ValueError, match="introuvable"):
        wh.rising_main_profile(project, CFG["water_hammer"], tmp_path)
