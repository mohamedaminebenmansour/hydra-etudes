"""M10 hydraulics (spec_M10 §3) on small synthetic profiles, hand-calculated values (1 %)."""

import json

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import epanet, hydraulics, pipes, scenarios
from hydra_etudes.m10_reseau.hydraulics import Line, Scenario
from hydra_etudes.m10_reseau.profile import parse_profile
from hydra_etudes.trace import Trace
from hydra_etudes.validation import ROOT

HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
PROFILES_DIR = ROOT / "data" / "real" / "profiles"


def csv_text(points):
    """(pk, z pipe) -> CSV; ground 1 m above the pipe; point numbers 1, 2, ..."""
    rows = [f"{i},{pk},{z + 1},{z},1.00," for i, (pk, z) in enumerate(points, 1)]
    return HEADER + "\n".join(rows) + "\n"


VALLEY = csv_text([(10, 100), (510, 60), (1010, 90), (1510, 80)])


@pytest.fixture
def crit():
    """Criteria used by the hand calculations, whatever the DEMO values of the config become."""
    return load_config("network_criteria")["hydraulics"] | {
        "head_loss_method": "colebrook", "singular_pct": 5.0, "static_margin_pct": 0.0,
        "velocity_min_m_s": 0.4, "velocity_max_m_s": 1.2, "pressure_min_air_m": 2.0,
        "pressure_min_service_m": 10.0, "pressure_min_open_m": 2.0, "bc_water_above_ground_m": 1.5,
        "water_temperature_c": 20.0,  # PN not derated (f_T = 1): derating tested in test_criteria
    }  # fmt: skip


def study(text, crit, H0, Q=0.005, series="SDR11", level_reference="axis", **kw):
    """DE 110: Di = 90.0 mm (SDR 11, PN 16) or 96.8 mm (SDR 17, PN 10); gamma_w = 10 kN/m3."""
    pipe = pipes.select(110, series=series)[0]
    prof = parse_profile(text, {"level_reference": level_reference})
    res, steps = hydraulics.run(
        prof, pipe, Scenario(Q_m3_s=Q, H0_m=H0, **kw), cfg=crit, gamma_w=10.0
    )
    return res, {s.id.removeprefix("M10.HYD.NOM."): s for s in steps}, pipe


# Formulas --------------------------------------------------------------------


def test_head_loss_hand_values(crit):
    # Q = 5 L/s, Di = 0.090: V = 0.02/(pi 0.0081) = 0.7860 m/s ; Re = 0.7860*0.09/1.01e-6 = 70035
    # Colebrook: 1/sqrt(f) = -2 log10(3.003e-5 + 2.51*7.093/70035 = 2.542e-4) = 7.093 -> 0.01988
    # Swamee-Jain: Re^0.9 = 22951 ; 0.25 / log10(3.003e-5 + 2.501e-4)^2 = 0.25/12.62 = 0.01981
    # J = f/0.09 * 0.6177/19.62 -> 6.954 m/km ; Hazen-Williams: 5.842e-4/(10718*8.075e-6) = 6.751
    res, s, _ = study(VALLEY, crit, 130)
    assert res.V_m_s == pytest.approx(0.7860, rel=0.001)
    assert res.Re == pytest.approx(70035, rel=0.001)
    assert res.f_colebrook == pytest.approx(0.01988, rel=0.001)
    assert res.f_swamee_jain == pytest.approx(0.01981, rel=0.001)
    assert res.J_colebrook == res.J == pytest.approx(6.954e-3, rel=0.002)
    assert res.J_hazen_williams == pytest.approx(6.751e-3, rel=0.002)
    assert {"J_CW", "J_SJ", "J_HW", "J"} <= set(s)  # every formula is recorded
    assert s["J"].note == "Formule retenue : colebrook"


def test_laminar_and_transition_regimes(crit):
    # Q = 0.1 L/s: V = 0.015719, Re = 1400.7 -> f = 64/Re = 0.04569 for both formulas
    res, s, _ = study(VALLEY, crit, 130, Q=1e-4)
    assert res.f_colebrook == res.f_swamee_jain == pytest.approx(0.04569, rel=0.001)
    assert "laminaire" in res.remarks[0] and "M10.HYD.NOM.check_Vmin" in res.failed
    res, _, _ = study(VALLEY, crit, 130, Q=2e-4)  # Re = 2801
    assert "transition" in res.remarks[0]


@pytest.mark.parametrize("method", ["swamee_jain", "hazen_williams"])
def test_other_adopted_method(crit, method):
    crit["head_loss_method"] = method
    res, _, _ = study(VALLEY, crit, 130)
    assert res.J == getattr(res, f"J_{method}") != res.J_colebrook


def test_unknown_method_is_refused(crit):
    crit["head_loss_method"] = "manning"
    with pytest.raises(ValueError, match="manning"):
        study(VALLEY, crit, 130)


# Grade line, pressures, checks -------------------------------------------------


def test_pressures_hand_values(crit):
    # dH_lin = 6.954e-3 * 1500 = 10.43 ; singular 5 % = 0.522 ; total 10.95 (3.651 per 500 m)
    # P_dyn = 30 ; 130-3.65-60 = 66.35 ; 130-7.30-90 = 32.70 ; 130-10.95-80 = 39.05
    res, s, _ = study(VALLEY, crit, 130)
    assert res.dH_lin_m == pytest.approx(10.43, rel=0.002)
    assert res.dH_sing_m == pytest.approx(0.5216, rel=0.002)
    assert res.dH_total_m == pytest.approx(10.95, rel=0.002)
    assert [p.P_dyn_m for p in res.points] == pytest.approx([30, 66.35, 32.70, 39.05], rel=0.001)
    assert [p.P_stat_m for p in res.points] == pytest.approx([30, 70, 40, 50])
    assert (res.P_stat_max_point, res.P_stat_max_bar) == (2, pytest.approx(7.0))
    assert (res.P_dyn_min_point, res.P_dyn_end_m) == (1, pytest.approx(39.05, rel=0.001))
    # H0 needed: max(100+2, 60+2+3.65, 90+2+7.30, 80+10+10.95) = 102 ; allowed: 60+160 = 220
    assert res.H0_required_m == pytest.approx(102.0)
    assert res.H0_allowed_m == pytest.approx(220.0)
    assert res.ok and not res.failed and not res.proposal.needed
    assert res.proposal.PN_required_bar == 10  # 7 bar
    assert "PN 10 suffirait" in res.proposal.text
    assert all(f"{k}.P{i}" in s for k in ("H", "P_dyn", "P_stat") for i in (1, 2, 3, 4))
    assert s["P_stat_max"].note == "Point déterminant : 2 (PK 510.00 m, axe 60.00 m NGT)"


def test_negative_pressure_is_a_failed_check(crit):
    # H0 = 95: P_dyn = -5 at point 1 ; end 95-10.95-80 = 4.05 < 10
    res, s, _ = study(VALLEY, crit, 95, note="H0 = 95.00 m : valeur DEMO")
    assert not res.ok and res.P_dyn_min_m == pytest.approx(-5.0)
    assert [f.split(".", 3)[3] for f in res.failed] == ["check_P_air", "check_P_service.P4"]
    assert s["check_P_air"].ok is False and "valeur DEMO" in s["check_P_air"].note
    assert "entre 102.00 et 220.00" in s["H0_plage"].value


def test_velocity_limits(crit):
    # Vmax 1.2 m/s -> Q = 7.63 L/s in Di 90 mm
    assert study(VALLEY, crit, 150, Q=0.0076)[1]["check_Vmax"].ok is True
    res, s, _ = study(VALLEY, crit, 150, Q=0.0077)
    assert s["check_Vmax"].ok is False and not res.ok


def test_delivery_points_and_open_structure(crit):
    # H0 = 103: point 3 = 103-7.30-90 = 5.70 ; end = 12.05
    res, s, _ = study(VALLEY, crit, 103, delivery_points=(3, 4))
    assert s["check_P_service.P3"].ok is False and s["check_P_service.P4"].ok is True
    # H0 = 97: end 97-10.95-80 = 6.05 m: too low for a standpipe, enough to enter a tank (2 m)
    assert study(VALLEY, crit, 97)[1]["check_P_service.P4"].ok is False
    s = study(VALLEY, crit, 97, delivery_open=True)[1]
    assert s["check_P_service.P4"].ok is True
    assert s["check_P_service.P4"].note.startswith("Arrivée dans un ouvrage à l'air libre")
    with pytest.raises(ValueError, match="absents du profil"):
        study(VALLEY, crit, 130, delivery_points=(9,))


def test_static_level_and_invert(crit):
    # Hs = 140 above H0 = 130 ; invert: axis = 60 + 0.045 -> P_stat_max = 79.955 m
    res, _, _ = study(VALLEY, crit, 130, Hs_m=140, level_reference="invert")
    assert res.P_stat_max_m == pytest.approx(79.955)
    assert res.points[0].P_dyn_m == pytest.approx(29.955)


# PN exceeded ---------------------------------------------------------------------


def test_pn_exceeded_options(crit):
    # PN 10 (100 m), H0 = 175: limit at z = 75 -> PK 10 + 25/40*500 = 322.5 ; 115 m = 11.5 bar
    res, s, _ = study(VALLEY, crit, 175, series="SDR17")
    assert "M10.HYD.NOM.check_PN" in res.failed and s["check_PN"].ok is False
    p = res.proposal
    assert p.needed and p.PN_required_bar == 16 and p.pk_limit_m == pytest.approx(322.5)
    pn, bc, red = p.options
    # Di 96.8: J_t = 4.889e-3 * 1.05 = 5.134e-3 ; Di 90 after PK 322.5: 7.302e-3
    # P_end = 175 - 5.134e-3*312.5 - 7.302e-3*1187.5 - 80 = 84.72 m
    assert (pn.kind, pn.viable, pn.PN_bar) == ("PN", True, 16)
    assert s["PN_P_dyn_fin"].value == pytest.approx(84.72, rel=0.002)
    # A BC at PK 322.5 (ground 76) is below the hill at 90: the BC moves up to point 1 (101 + 1.5)
    assert bc.viable and bc.pk_m == [10] and bc.level_m == pytest.approx([102.5])
    # Reducer: max(92 + 5.134e-3*687.5 = 95.53, 90 + 5.134e-3*1187.5 = 96.10) ; min(60+100, 173.4)
    assert red.viable and red.level_m == pytest.approx([96.10, 160.0], rel=0.001)
    assert p.text.startswith("PN 10 dépassé en statique à partir du PK 322 m")


def test_pn_exceeded_above_the_catalogue(crit):
    # H0 = 275: 215 m = 21.5 bar > PN 20, the highest class
    res, s, _ = study(VALLEY, crit, 275)
    assert res.proposal.PN_required_bar is None and s["PN_requis"].value == "> PN 20"
    assert res.proposal.options[0].viable is False and s["PROP.PN"].value.startswith("Classe")


def test_several_bc_on_a_long_slope():
    # z = 300 - pk/10, limit 100 m, ground +1, water +1.5 above ground:
    # 301.5-100 = 201.5 -> PK 985, level 204 ; 104 -> PK 1960, level 106.5 ; 6.5 -> PK 2935, level 9
    line = Line(pk=[0, 1500, 3000], z=[300, 150, 0], tn=[301, 151, 1], p_min=[1, 2, 2], limit_m=100)
    bc = hydraulics.place_bc(line, 301.5, 301.5, 0.001, 1.5)
    assert [x for x, _ in bc] == pytest.approx([985, 1960, 2935])
    assert [h for _, h in bc] == pytest.approx([204, 106.5, 9])


def test_no_bc_possible_in_a_deep_valley():
    # valley at 0, then a hill at 95: below a BC at the start (102.5) the valley is above 100 m,
    # and from any lower BC the water cannot pass the hill
    line = Line(pk=[0, 500, 1000], z=[100, 0, 95], tn=[101, 1, 96], p_min=[2, 2, 2], limit_m=100)
    assert hydraulics.place_bc(line, 130, 130, 0.001, 1.5) is None


def test_static_limit_reached_at_the_start():
    line = Line(pk=[0, 100], z=[10, 20], tn=[11, 21], p_min=[2, 2], limit_m=50)
    assert line.static_limit(0, 70) == 0  # 60 m at the start
    assert line.static_limit(0, 60) is None  # exactly 50 m


# EPANET --------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["colebrook", "swamee_jain", "hazen_williams"])
@pytest.mark.parametrize("H0", [130, 95])  # 95: negative pressures, EPANET still runs
def test_epanet_cross_check(crit, method, H0):
    crit["head_loss_method"] = method
    res, _, pipe = study(VALLEY, crit, H0)
    wn = epanet.build(res, pipe, cfg=crit)
    assert wn.num_junctions == 4 and wn.num_pipes == 4
    check, steps = epanet.cross_check(wn, res, cfg=crit)
    assert check.ok and check.head_diff_pct < 1.0 and steps[-1].ok
    assert check.heads_m[4] == pytest.approx(H0 - 10.95, abs=0.35)  # hand value, J_HW 3 % lower


def test_epanet_finds_a_wrong_grade_line(crit):
    res, _, pipe = study(VALLEY, crit, 130)
    wn = epanet.build(res, pipe, cfg=crit)
    wrong = res.model_copy(update={"points": [
        p.model_copy(update={"H_m": p.H_m + 0.2}) for p in res.points
    ]})  # fmt: skip
    check, _ = epanet.cross_check(wn, wrong, cfg=crit)  # 0.2 / 10.95 = 1.8 %
    assert not check.ok and check.head_diff_pct > 1.0


# Origin of the inputs ----------------------------------------------------------------


@pytest.fixture
def scfg():
    cfg = load_config("network_scenarios")
    cfg["defaults"] = {
        "DE_mm": 110, "PN_bar": 10, "design_velocity_m_s": 0.6, "head_above_ground_open_m": 1.5,
        "head_above_ground_m": 30.0,
    }  # fmt: skip
    cfg["profiles"] = {"X": {"H0_m_ngt": {"value": 150.0, "origin": "owner"}}}
    return cfg


META = {"DE_mm": 90.0, "PN_bar": 10.0, "from": "OSS-3", "to": "N5", "status": "ok", "flags": []}


def test_defaults_are_marked_demo(scfg):
    # Di = 90 - 2*5.4 = 79.2 mm -> Q = 0.6 * pi * 0.0792^2/4 = 2.956 L/s ; H0 = 101 + 30
    r, steps = scenarios.resolve("Y", parse_profile(VALLEY), META, cfg=scfg)
    assert r.values["DE_mm"].label == r.values["PN_bar"].label == "lu sur le plan"
    assert r.values["Q_l_s"].value == pytest.approx(2.956, rel=0.001)
    assert r.values["H0_m_ngt"].value == pytest.approx(131.0)
    for key in ("Q_l_s", "H0_m_ngt"):
        assert r.values[key].to_confirm
        assert r.values[key].text.startswith(
            "valeur DEMO – à confirmer avec le maître d'ouvrage (")
    scn = r.scenarios[0]
    assert scn.Q_m3_s == pytest.approx(2.956e-3, rel=0.001)
    assert scn.note.count("valeur DEMO") == 2 and len(r.warnings) == 2
    d = {s.id: s for s in steps}
    assert d["M10.SCN.DE"].note == "lu sur le plan" and "valeur DEMO" in d["M10.SCN.H0"].note


def test_pipe_starting_or_ending_at_an_open_structure(scfg):
    meta = META | {"from": "BC2", "to": "RSE 50m3"}
    r, _ = scenarios.resolve("Y", parse_profile(VALLEY), meta, cfg=scfg)
    assert r.values["H0_m_ngt"].value == pytest.approx(102.5)  # 101 + 1.5
    assert r.scenarios[0].delivery_open


def test_order_of_the_sources(scfg):
    prof = parse_profile(VALLEY)
    r, _ = scenarios.resolve("X", prof, META, cfg=scfg)
    assert (r.values["H0_m_ngt"].value, r.values["H0_m_ngt"].origin) == (150.0, "owner")
    assert "H0 = 150.00 m : donnée du maître d'ouvrage" in r.scenarios[0].note
    r, _ = scenarios.resolve("X", prof, META, {"H0_m_ngt": 140, "PN_bar": 16, "Q_l_s": 4}, scfg)
    assert r.values["H0_m_ngt"].label == r.values["PN_bar"].label == "valeur saisie"
    assert r.pipe.designation == "PEHD PE100 DE 90 PN 16 (SDR11)"
    assert "DEMO" not in r.scenarios[0].note and r.warnings == []
    with pytest.raises(ValueError, match="clés inconnues"):
        scenarios.resolve("X", prof, META, {"H0": 140}, scfg)


def test_no_meta_several_pn_and_incomplete(scfg):
    prof = parse_profile(VALLEY)
    r, _ = scenarios.resolve("Y", prof, None, cfg=scfg)
    assert r.pipe.DE_mm == 110 and r.values["DE_mm"].origin == "demo"
    assert "DE = 110.00 mm : valeur DEMO" in r.scenarios[0].note
    printed = [{"DE_mm": 90.0, "PN_bar": 16.0}, {"DE_mm": 90.0, "PN_bar": 10.0}]
    meta = META | {"DE_mm": None, "PN_bar": None, "pipes": printed,
                   "status": "incomplet", "flags": ["2 planches"]}  # fmt: skip
    r, _ = scenarios.resolve("Y", prof, meta, cfg=scfg)
    assert (r.pipe.DE_mm, r.pipe.PN_bar) == (90, 10)
    assert r.values["PN_bar"].text.startswith("lu sur le plan (valeurs imprimées : 10, 16 ;")
    assert r.incomplete and r.scenarios[0].note.endswith("profil INCOMPLET")
    assert r.warnings[0] == "Lecture du plan : 2 planches" and "INCOMPLET" in r.warnings[1]


def test_several_pn_are_checked_with_the_thick_wall_too(tmp_path):
    """DE 90, PN 10 and PN 16 printed, Q = 3 L/s, L = 1500 m. Where the PN 16 is laid, Di = 73.6 mm
    and not 79.2 mm: the pressure at the end and the surge are worse than with the PN 10 alone."""
    meta = META | {"DE_mm": None, "PN_bar": None, "status": "à vérifier",
                   "pipes": [{"DE_mm": 90.0, "PN_bar": 10.0}, {"DE_mm": 90.0, "PN_bar": 16.0}]}
    (tmp_path / "mixte.csv").write_text(VALLEY, encoding="utf-8")
    (tmp_path / "mixte.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    # PN 10: V = 0.609 m/s, Re = 47750, f = 0.02154, J = 5.141 m/km, dH = 1.05 x 7.71 = 8.10 m
    # PN 16: V = 0.705 m/s, Re = 51380, f = 0.02125, J = 7.318 m/km, dH = 1.05 x 10.98 = 11.53 m
    # H0 = 100: end at 80 m -> 11.90 m (>= 10: passes) and 8.47 m (< 10: fails)
    given = {"H0_m_ngt": 110, "Q_l_s": 3}
    st, steps = scenarios.run_profile(tmp_path / "mixte.csv", given, inp_dir=tmp_path)
    Trace().add(*steps)  # unique ids
    thin, thick = st.results
    assert (thin.scenario.id, thick.scenario.id) == ("NOM", "NOM_ENV")
    assert (thin.Di_mm, thick.Di_mm) == (pytest.approx(79.2), pytest.approx(73.6))
    assert thin.dH_total_m == pytest.approx(8.10, rel=0.01)
    assert thick.dH_total_m == pytest.approx(11.53, rel=0.01)
    # the limit stays the one of the PN 10, derated at the water temperature (0.85 at 30 °C, C3)
    assert thin.PN_limit_bar == thick.PN_limit_bar == pytest.approx(10 * 0.85)
    # surge: a V / g with a = 269 m/s (e = 5.4 mm) and 341 m/s (e = 8.2 mm), limit 1.25 x 10 bar
    a, b = st.water_hammer
    assert a.dH_m == pytest.approx(269.3 * 0.609 / 9.81, rel=0.01)
    assert b.dH_m == pytest.approx(340.7 * 0.705 / 9.81, rel=0.01)
    adopted = next(c for c in b.classes if c.adopted)
    assert adopted.limit_bar == pytest.approx(1.25 * 0.85 * 10)  # f_T at 30 °C (C3)
    assert set(st.epanet) == {"NOM", "NOM_ENV"} and all(c.ok for c in st.epanet.values())
    assert [p.name for p in tmp_path.glob("*.inp")] == ["mixte_NOM.inp"]
    assert any("sous-estimés" in t for t in st.quantities.remarks)

    st, _ = scenarios.run_profile(tmp_path / "mixte.csv", given | {"H0_m_ngt": 100}, epanet=False)
    assert "M10.HYD.NOM.check_P_service.P4" not in st.results[0].failed
    assert st.results[0].P_dyn_end_m == pytest.approx(11.90, rel=0.01)
    assert "M10.HYD.NOM_ENV.check_P_service.P4" in st.results[1].failed
    assert st.results[1].P_dyn_end_m == pytest.approx(8.47, rel=0.01)
    # one PN, or a PN given by the user: no envelope
    st, _ = scenarios.run_profile(tmp_path / "mixte.csv", given | {"PN_bar": 10}, epanet=False)
    assert len(st.results) == 1 and st.resolved.envelopes == []


def test_run_profile_file(tmp_path):
    (tmp_path / "essai.csv").write_text(VALLEY, encoding="utf-8")
    (tmp_path / "essai.meta.json").write_text(json.dumps(META), encoding="utf-8")
    st, steps = scenarios.run_profile(tmp_path / "essai.csv", {"H0_m_ngt": 130}, inp_dir=tmp_path)
    Trace().add(*steps)  # unique ids
    assert len(st.results) == len(st.resolved.scenarios) >= 1
    assert all(c.ok for c in st.epanet.values())
    inp = (tmp_path / "essai_NOM.inp").read_text(encoding="utf-8")
    assert "NOT FOR CONSTRUCTION" in inp and "D-W" in inp and "LPS" in inp


def test_config_pl07_values_are_demo():
    cfg = load_config("network_scenarios")
    for name in ("PL-07_11-08-2025_1", "zaghdoud_pl07_profile"):
        assert cfg["profiles"][name]["H0_m_ngt"] == {"value": 452.0, "origin": "demo"}
        assert cfg["profiles"][name]["Q_l_s"] == {"value": 8.0, "origin": "demo"}


@pytest.mark.skipif(not any(PROFILES_DIR.glob("*.csv")), reason="données privées absentes")
def test_every_imported_profile_runs():
    for path in sorted(PROFILES_DIR.glob("*.csv")):
        st, steps = scenarios.run_profile(path)
        Trace().add(*steps)
        assert all(c.ok for c in st.epanet.values()), path.stem
        assert "maître d'ouvrage" in st.results[0].scenario.note, path.stem
