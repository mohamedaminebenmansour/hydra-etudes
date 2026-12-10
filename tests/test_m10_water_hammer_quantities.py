"""M10 water hammer and quantities (spec_M10 §6-7), synthetic profiles, hand values (1 %)."""

import json

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics, pipes, quantities, scenarios
from hydra_etudes.m10_reseau import water_hammer as wh
from hydra_etudes.m10_reseau.equipment import EquipmentResult, Proposal
from hydra_etudes.m10_reseau.hydraulics import Scenario
from hydra_etudes.m10_reseau.profile import parse_profile
from hydra_etudes.trace import Trace

HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
# (pk, pipe level), ground 1 m above: L = 1500 m, lowest 60 m, highest 100 m
VALLEY = HEADER + "".join(
    f"{i},{pk},{z + 1},{z},1.00,\n"
    for i, (pk, z) in enumerate([(10, 100), (510, 60), (1010, 90), (1510, 80)], 1)
)


@pytest.fixture
def cfg():
    """Criteria of the hand calculations, whatever the DEMO values of the config become."""
    return load_config("network_criteria")["water_hammer"] | {
        "water_bulk_modulus_pa": 2.2e9, "water_density_kg_m3": 1000.0,
        "celerity_reference_m_s": 400.0, "closure_time_s": 0.0, "k_surge": 1.25,
        "cavitation_margin_m": 2.0, "vapour_pressure_kpa": 2.34,
    }  # fmt: skip


def study(cfg, H0, series="SDR11", **kw):
    """DE 110, Q = 5 L/s: V = 0.7860 m/s (SDR 11) or 0.6794 m/s (SDR 17); E = 1100 MPa."""
    crit = load_config("network_criteria")["hydraulics"] | {
        "head_loss_method": "colebrook", "singular_pct": 5.0, "static_margin_pct": 0.0,
        "pressure_min_air_m": 2.0, "water_temperature_c": kw.pop("T_water", 20.0),
    }  # fmt: skip
    prof = parse_profile(VALLEY, {"level_reference": "axis"})
    pipe = pipes.select(110, series=series)[0]
    hyd, _ = hydraulics.run(prof, pipe, Scenario(Q_m3_s=0.005, H0_m=H0), cfg=crit, gamma_w=10.0)
    res, steps = wh.run(
        prof, pipe, hyd, cfg=cfg, hyd_cfg=crit, gamma_w=10.0, elastic_modulus_mpa=1100.0, **kw
    )
    Trace().add(*steps)  # unique ids
    return res, {s.id.removeprefix("M10.WH.NOM."): s for s in steps}, hyd


# Water hammer ------------------------------------------------------------------------


def test_celerity_and_surge_per_class(cfg):
    # SDR 11: a = sqrt(2.2e6 / (1 + 2 * 90/10 = 19)) = 340.28
    # dH = 340.28 * 0.7860 / 9.81 = 27.26
    # SDR 17: a = sqrt(2.2e6 / (1 + 2 * 96.8/6.6 = 30.33)) = 269.3
    # dH = 269.3 * 0.6794 / 9.81 = 18.65
    # T_c = 2 * 1500 / a = 8.816 s and 11.14 s ; 400 m/s: 400 * 0.7860 / 9.81 = 32.05 m
    res, s, hyd = study(cfg, 130)
    c10, c16, _ = res.classes  # PN 10, 16, 20 of DE 110
    assert (c10.PN_bar, c10.adopted, c16.PN_bar, c16.adopted) == (10, False, 16, True)
    assert c16.celerity_m_s == res.celerity_m_s == pytest.approx(340.28, rel=0.001)
    assert c16.dH_joukowsky_m == res.dH_m == pytest.approx(27.26, rel=0.001)
    assert c16.T_critical_s == pytest.approx(8.816, rel=0.001)
    assert res.dH_reference_m == s["PN16.dH_ref"].value == pytest.approx(32.05, rel=0.001)
    assert c10.celerity_m_s == pytest.approx(269.3, rel=0.001)
    assert c10.dH_m == pytest.approx(18.65, rel=0.001)
    assert c10.T_critical_s == pytest.approx(11.14, rel=0.001)
    # P_stat = 130 - 60 = 70 m ; P_max = 97.26 m = 9.726 bar ; P_min = 30 - 27.26 = 2.74 m (point 1)
    assert (res.P_max_m, res.P_max_bar) == pytest.approx((97.26, 9.726), rel=0.001)
    assert (res.P_max_point, res.P_min_point) == (2, 1)
    assert res.P_min_m == pytest.approx(2.74, rel=0.01)
    assert c16.P_dyn_min_m == pytest.approx(hyd.P_dyn_min_m)  # same grade line as hydraulics
    assert res.ok and res.rapid and res.T_min_s == 0 and res.PN_required_bar == 10
    assert s["P_min.P3"].value == pytest.approx(130 - 7.302 - 90 - 27.26, rel=0.01)
    assert s["PN10.verdict"].value == s["PN16.verdict"].value == "VÉRIFIÉ"


def test_surge_failure_is_a_fail_and_gives_the_closure_time(cfg):
    # H0 = 150, PN 10, k = 1: P_stat = 9.0 bar, P_max = 9 + 1.865 = 10.865 > 10
    # dH_adm = 10 m -> T_min = 2 * 1500 * 0.6794 / (9.81 * 10) = 20.78 s
    cfg["k_surge"] = 1.0
    res, s, _ = study(cfg, 150, "SDR17")
    assert res.P_max_bar == pytest.approx(10.865, rel=0.001)
    assert not res.ok and res.failed == ["M10.WH.NOM.check_surge"]
    assert s["check_surge"].ok is False and s["check_cavitation"].ok is True
    c10, c16, _ = res.classes  # PN 10, 16, 20 of DE 110
    assert c10.static_ok and not c10.surge_ok and not c10.ok and c16.ok
    assert "NON VÉRIFIÉ (surpression" in res.text and s["PN10.verdict"].value == "NON VÉRIFIÉ"
    assert res.PN_required_bar == 16
    assert res.T_min_s == pytest.approx(20.78, rel=0.001)
    # Michaud with T = 15 s: 2 * 1500 * 0.6794 / (9.81 * 15) = 13.85 m ; accepted from T_min
    slow, s, _ = study(cfg, 150, "SDR17", closure_time_s=15.0, closure_note="essai")
    assert not slow.rapid and slow.dH_m == pytest.approx(13.85, rel=0.001) and not slow.ok
    assert s["T"].note == "essai"
    assert study(cfg, 150, "SDR17", closure_time_s=res.T_min_s * 1.001)[0].ok
    # below T_c = 11.14 s the closure stays rapid
    assert study(cfg, 150, "SDR17", closure_time_s=11.0)[0].dH_m == pytest.approx(18.65, rel=0.001)


def test_comparison_class_fails_without_failing_the_pipe(cfg):
    cfg["k_surge"] = 1.0
    res, s, _ = study(cfg, 150)  # PN 16: 9.0 + 2.73 = 11.73 bar
    assert res.ok and [c.ok for c in res.classes][:2] == [False, True]
    assert [x.id for x in s.values() if x.check] == [
        "M10.WH.NOM.check_surge", "M10.WH.NOM.check_cavitation"]


def test_water_at_30_c_derates_the_class(cfg):
    # f_T(30 °C) = 0.85 (ISO 13761): P_adm = 1.25 x 0.85 x 10 = 10.625 bar < P_max 10.865 bar
    # (accepted at 20 °C, 12.5 bar); P_stat 9.0 bar > 0.85 x 10 = 8.5 bar: the static fails too
    res, s, hyd = study(cfg, 150, "SDR17", T_water=30.0)
    assert s["f_T"].value == pytest.approx(0.85) and "ISO 13761" in s["f_T"].reference
    c10 = res.classes[0]
    assert c10.limit_bar == pytest.approx(10.625, rel=1e-6)
    assert not c10.static_ok and not c10.surge_ok and not res.ok
    assert "f_T x PN = 8.50 bar" in c10.text
    assert hyd.PN_limit_bar == pytest.approx(8.5)
    assert res.PN_required_bar == 16  # 1.25 x 0.85 x 16 = 17.0 bar >= 9.0 + 1.865


def test_above_pn_but_accepted_by_k_is_said(cfg):
    res, _, _ = study(cfg, 150, "SDR17")  # 10.865 <= 12.5 but 109 % of PN 10
    assert res.ok and res.classes[0].ratio_PN == pytest.approx(1.0865, rel=0.001)
    assert any("PN 10" in r and "109 %" in r and "k = 1.25" in r for r in res.remarks)


def test_cavitation(cfg):
    # p_atm = 101.325 (1 - 2.25577e-3)^5.25588 = 100.13 kPa
    # P_cav = (2.34 - 100.13)/10 + 2 = -7.78 m
    # H0 = 110: P_min = 10 - 27.26 = -17.26 ; dH_adm = 17.78
    # T_min = 3000*0.786/(9.81*17.78) = 13.52 s
    res, s, _ = study(cfg, 110)
    assert s["p_atm"].value == pytest.approx(100.13, rel=0.001)
    assert res.cavitation_limit_m == pytest.approx(-7.78, rel=0.001)
    assert res.P_min_m == pytest.approx(-17.26, rel=0.001)
    assert res.failed == ["M10.WH.NOM.check_cavitation"]
    assert res.T_min_s == pytest.approx(13.52, rel=0.001)
    assert res.PN_required_bar == 10  # a higher class does not solve the cavitation
    assert any("majorant" in r for r in res.remarks)
    assert any("plan d'eau libre" in r for r in res.remarks)  # reflection point not known
    assert not any("plan d'eau libre" in r for r in study(cfg, 110, upstream_open=True)[0].remarks)
    # H0 = 85: -15 m at point 1 without any surge, no closure time is enough
    res, _, _ = study(cfg, 85)
    assert res.T_min_s is None and "Aucun temps de fermeture ne suffit" in res.text
    assert "régime permanent" in res.remarks[0]


def test_verdict_that_depends_on_the_celerity(cfg):
    # H0 = 121: P_min = 21 - 27.26 = -6.26 (accepted) ; with 400 m/s: 21 - 32.05 = -11.05
    res, _, _ = study(cfg, 121)
    assert res.ok and not res.classes[1].ok_reference
    assert any("PN 16 : le verdict change" in r for r in res.remarks)


def test_negative_closure_time(cfg):
    with pytest.raises(ValueError, match="négatif"):
        study(cfg, 130, closure_time_s=-1.0)


# Quantities ------------------------------------------------------------------------------


@pytest.fixture
def costs():
    c = load_config("network_costs")
    c["quantities"] = {
        "length_extra_pct": 5.0, "trench_width_m": 0.60, "sand_bed_m": 0.10,
        "sand_cover_m": 0.15,
        "chamber_length_m": 0.90, "chamber_width_m": 0.60, "chambers_per_equipment": 1,
        "pe_density_kg_m3": 955.0,
    }  # fmt: skip
    c["unit_prices"] = {
        "pipe_supply_per_kg": 8, "pipe_laying_per_m": 5, "excavation_per_m3": 12,
        "excavation_rock_per_m3": 45, "sand_per_m3": 40, "backfill_per_m3": 6, "spoil_per_m3": 8,
        "ventouse_each": 900, "vidange_each": 1100, "chamber_each": 700,
    }  # fmt: skip
    return c


def bill(costs, level_reference="axis", **kw):
    props = [
        Proposal(type=t, point=p, pk_m=pk, z_m=z, prominence_m=10, reason="")
        for t, p, pk, z in (("vidange", 2, 510, 60), ("ventouse", 3, 1010, 90))
    ]
    equip = EquipmentResult(
        proposals=props, discarded=[], comparison=None, comparison_text="non disponible", remarks=[]
    )
    res, steps = quantities.run(
        parse_profile(VALLEY, {"level_reference": level_reference}),
        pipes.select(110, series="SDR11")[0], equip, cfg=costs, **kw
    )  # fmt: skip
    Trace().add(*steps)
    return res, steps


def test_depth_area():
    pk, d = [0, 100, 300], [1, 2, 1]
    assert quantities.depth_area(pk, d) == pytest.approx(450)  # 150 + 300
    # 50 -> 200: (1.5 + 2)/2 * 50 + (2 + 1.5)/2 * 100 = 87.5 + 175
    assert quantities.depth_area(pk, d, 50, 200) == pytest.approx(262.5)


def test_quantities_hand_values(costs):
    # trench 0.60 * 1500 * (1.00 + 0.055 + bed 0.10) = 1039.5 m3 ; pipe pi/4 * 0.11^2 * 1500 = 14.25
    # sand (bed + surround, whole length): 0.60 * (0.10 + 0.11 + 0.15) * 1500 - 14.25 = 309.75 m3
    # backfill 1039.5 - 309.75 - 14.25 = 715.5 ; spoil = sand + pipe = 324.0
    # mass pi * 0.10 * 0.010 * 955 = 3.000 kg/m ; 1500 * 1.05 = 1575 m -> 4725 kg
    q, steps = bill(costs)
    assert q.L_order_m == pytest.approx(1575) and q.pipe_mass_kg == pytest.approx(4725, rel=0.001)
    assert q.excavation_m3 == pytest.approx(1039.5) and q.excavation_rock_m3 == 0
    assert q.sand_m3 == pytest.approx(309.75, rel=0.001)
    assert q.backfill_m3 == pytest.approx(715.5, rel=0.001)
    assert (q.spoil_m3, q.pipe_volume_m3) == pytest.approx((324.0, 14.25), rel=0.001)
    assert q.trench_depth_mean_m == pytest.approx(1.155)
    assert (q.n_ventouses, q.n_vidanges, q.n_chambers) == (1, 1, 2)  # plan not read: proposals
    assert not q.rock_known and "Nature du terrain non connue" in q.remarks[0]
    # 37803 + 7500 + 12474 + 12390 + 4293 + 2592 + 900 + 1100 + 1400 = 80451 TND
    assert q.total == pytest.approx(80451, rel=0.001) == sum(r.amount for r in q.rows)
    for s in steps:  # a DEMO price is never shown without its label
        if ".COST." in s.id:
            assert "DEMO" in s.title and "à confirmer" in s.note and s.unit == "TND"
    assert "DEMO" in q.text and "à confirmer" in q.text


def test_rock_changes_the_excavation_type_only(costs):
    # PK 110 -> 610 in rock: 0.60 * 500 * (1 + 0.055 + 0.10) = 346.5
    # other: 0.60 * 1000 * 1.155 = 693 ; total, sand and backfill as without rock
    q, _ = bill(costs, rock_pk_m=[(110, 610)])
    assert q.excavation_rock_m3 == pytest.approx(346.5)
    assert q.excavation_m3 == pytest.approx(1039.5)
    assert q.sand_m3 == pytest.approx(309.75, rel=0.001)
    assert q.backfill_m3 == pytest.approx(715.5, rel=0.001)
    assert q.rock_known and not any("terrain non connue" in r for r in q.remarks)
    assert bill(costs, rock_pk_m=[])[0].rock_known  # known, and no rock
    for wrong in ([(0, 100)], [(600, 500)], [(100, 300), (200, 400)], [(1400, 1600)]):
        with pytest.raises(ValueError, match="Tronçon rocheux"):
            bill(costs, rock_pk_m=wrong)


def test_invert_reference_adds_the_wall_only(costs):
    q, _ = bill(costs, "invert")  # 0.60 * 1500 * (1.00 + 0.010 + bed 0.10)
    assert q.excavation_m3 == pytest.approx(999.0)


def test_every_price_is_marked_to_confirm():
    from hydra_etudes.config import demo_values

    marked = {d["key"]: d["note"] for d in demo_values("network_costs")}
    for key in load_config("network_costs")["unit_prices"]:
        assert "à confirmer" in marked[f"network_costs.unit_prices.{key}"]


# Entry point ------------------------------------------------------------------------------


def test_run_profile_has_water_hammer_and_quantities(tmp_path):
    (tmp_path / "essai.csv").write_text(VALLEY, encoding="utf-8")
    meta = {"DE_mm": 110.0, "PN_bar": 16.0, "from": "BC1", "to": "N5", "status": "incomplet"}
    (tmp_path / "essai.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    over = {"H0_m_ngt": 110, "Q_l_s": 5, "T_ferm_s": 30, "rock_pk_m": [(110, 610)]}
    st, steps = scenarios.run_profile(tmp_path / "essai.csv", over, epanet=False)
    Trace().add(*steps)
    w = st.water_hammer[0]
    assert len(st.water_hammer) == len(st.results) and w.scenario_id == st.results[0].scenario.id
    assert w.closure_time_s == 30 and not w.rapid
    assert w.dH_m == pytest.approx(2 * 1500 * 0.7860 / (9.81 * 30), rel=0.001)  # 8.01 m
    assert next(s for s in steps if s.id == "M10.WH.NOM.T").note == "valeur saisie"
    assert st.quantities.rock_known and "INCOMPLET" in st.quantities.remarks[0]
    # default closure time: instantaneous, marked DEMO ; failed checks written on the quantities
    st, steps = scenarios.run_profile(
        tmp_path / "essai.csv", {"H0_m_ngt": 85, "Q_l_s": 5}, epanet=False
    )
    assert "DEMO" in next(s for s in steps if s.id == "M10.WH.NOM.T").note
    assert any("M10.WH.NOM.check_cavitation" in r for r in st.quantities.remarks)


def test_equipment_counted_from_the_plan_plus_proposals_not_on_it(costs):
    # plan: 2 ventouses, 0 vidange; proposals: 1 ventouse (matched) + 1 vidange (absent) -> 2 + 1
    from hydra_etudes.m10_reseau.equipment import RealEquipment, compare

    props = [
        Proposal(type=t, point=p, pk_m=pk, z_m=z, prominence_m=1, reason="")
        for t, p, pk, z in (("vidange", 2, 510, 60), ("ventouse", 3, 1010, 90))
    ]
    real = [RealEquipment(type="ventouse", pk_m=1000), RealEquipment(type="ventouse", pk_m=300)]
    c = compare(props, real, 60.0)
    equip = EquipmentResult(
        proposals=props, discarded=[], comparison=c, comparison_text="", remarks=[]
    )
    q, _ = quantities.run(
        parse_profile(VALLEY, {"level_reference": "axis"}), pipes.select(110, series="SDR11")[0],
        equip, cfg=costs,
    )  # fmt: skip
    assert (q.n_ventouses, q.n_vidanges, q.n_chambers) == (2, 1, 3)


# Rising main (refoulement) ------------------------------------------------------------------


def test_pump_trip_gives_no_closure_time(cfg):
    # Mendiluce (C2): Hm = 130 - 100 = 30 m, Hm / L = 0.02 -> C = 1 ; L = 1500 m -> K = 1.5 ;
    # T = 1 + 1.5 x 1500 x 0.7860 / (9.81 x 30) = 1 + 6.009 = 7.009 s < 2 L / a = 8.816 s:
    # Joukowsky, as an instantaneous closure (27.26 m)
    res, s, _ = study(cfg, 130, kind="refoulement")
    assert res.case == wh.PUMP_TRIP and res.screening and res.envelope == "pump_trip_linear"
    assert (s["Hm"].value, s["C_Mendiluce"].value, s["K_Mendiluce"].value) == pytest.approx(
        (30.0, 1.0, 1.5))  # fmt: skip
    assert res.closure_time_s == s["T"].value == pytest.approx(7.009, rel=0.001)
    assert res.dH_m == pytest.approx(27.26, rel=0.001) and res.ok
    assert res.T_min_s is None and "aucun temps de fermeture n'est recommandé" in res.text
    assert s["T"].title.startswith("Durée d'arrêt de la pompe") and "PROTECTION" not in s
    assert not any("plan d'eau libre" in r for r in res.remarks)
    assert res.remarks[0] == wh.transient.SCREENING  # screening only, said first


def test_pump_trip_envelope_by_hand(cfg):
    # C1: full surge over x0 = L - a T / 2 = 1500 - 340.28 x 7.009 / 2 = 307.5 m from the pump,
    # then linear to 0 at the reservoir: x = 500 m: 27.26 x 1000 / 1192.5 = 22.86 m ;
    # x = 1000 m: dH = 27.26 x 500 / 1192.5 = 11.43 m
    res, s, hyd = study(cfg, 130, kind="refoulement")
    assert s["x0"].value == pytest.approx(307.5, rel=0.002)
    assert s["dH.P1"].value == pytest.approx(27.26, rel=0.001)
    assert s["dH.P2"].value == pytest.approx(22.86, rel=0.002)
    assert s["dH.P3"].value == pytest.approx(11.43, rel=0.005)
    assert s["dH.P4"].value == pytest.approx(0.0, abs=1e-9)
    p3 = next(r for r in hyd.points if r.point == 3)
    assert s["P_min.P3"].value == pytest.approx(p3.P_dyn_m - 11.43, rel=0.005)
    # the drop is checked before the overpressure (pump trip)
    ids = [x.id for x in s.values() if x.check]
    assert ids.index("M10.WH.NOM.check_cavitation") < ids.index("M10.WH.NOM.check_surge")
    # same pipe, valve closure: uniform surge kept (safe side, former rule)
    valve, sv, _ = study(cfg, 130)
    assert valve.envelope == "uniform" and "x0" not in sv and not valve.screening
    assert sv["P_min.P3"].value == pytest.approx(p3.P_dyn_m - 27.26, rel=0.001)


def test_mid_line_hump_fails_while_the_arrival_passes(cfg):
    # C1: a hump at 1000 m (z 128) below a line ending at z 100: the old "arrival" view would see
    # only the end; the envelope checks every point. H0 140, Q 5 L/s SDR11.
    hump = HEADER + "".join(f"{i},{pk},{z + 1},{z},1.00,\n" for i, (pk, z) in
                             enumerate([(0, 100), (500, 110), (1000, 128), (1500, 100)], 1))
    crit = load_config("network_criteria")["hydraulics"] | {"water_temperature_c": 20.0}
    prof = parse_profile(hump, {"level_reference": "axis"})
    pipe = pipes.select(110, series="SDR11")[0]
    hyd, _ = hydraulics.run(prof, pipe, Scenario(Q_m3_s=0.005, H0_m=140.0), cfg=crit,
                            gamma_w=10.0)  # fmt: skip
    res, steps = wh.run(prof, pipe, hyd, cfg=cfg, hyd_cfg=crit, gamma_w=10.0,
                        elastic_modulus_mpa=1100.0, kind="refoulement")  # fmt: skip
    rows = {r.point: r for r in res.points}
    assert rows[4].P_min_m > res.cavitation_limit_m  # arrival: no surge at the reservoir
    assert rows[3].P_min_m < res.cavitation_limit_m  # the hump fails
    assert res.P_min_point == 3 and 3 in res.high_points_failed
    assert any("Points hauts en dépression" in r and "P3" in r for r in res.remarks)
    assert not res.ok and "M10.WH.NOM.check_cavitation" in res.failed


def test_pump_trip_failure_calls_for_a_protection(cfg):
    cfg["k_surge"] = 1.0  # H0 = 150, PN 10: P_max = 10.865 bar > 10 (see the closure test)
    res, s, _ = study(cfg, 150, "SDR17", kind="refoulement")
    assert not res.ok and res.T_min_s is None
    assert any(r.endswith(wh.PROTECTION) for r in res.remarks) and wh.PROTECTION in res.text
    assert "Temps de fermeture d'au moins" not in res.text
    assert s["PROTECTION"].value == wh.PROTECTION


def test_static_line_of_a_rising_main_is_the_level_downstream():
    # pump stopped: Hs = H0 - dH ; lowest pipe level of VALLEY 60 m
    prof = parse_profile(VALLEY, {"level_reference": "axis"})
    pipe = pipes.select(110, series="SDR11")[0]
    plain, _ = hydraulics.run(prof, pipe, Scenario(Q_m3_s=0.005, H0_m=130))
    res, steps = hydraulics.run(
        prof, pipe, Scenario(Q_m3_s=0.005, H0_m=130, static_downstream=True)
    )  # fmt: skip
    Hs = next(x for x in steps if x.id.endswith(".Hs"))
    assert Hs.value == pytest.approx(130 - res.dH_total_m) and "débit nul de la pompe" in Hs.note
    assert res.P_stat_max_m == pytest.approx(plain.P_stat_max_m - res.dH_total_m)
