"""Shared project criteria (review C5): one value per criterion, the same verdict in every module.

Hand values: DE 110 PE100 SDR 17 (PN 10): e = 6.6 mm, Di = 96.8 mm, A = pi 0.0968² / 4 =
7.3594e-3 m2. Q = 10 L/s -> V = 1.3588 m/s: between the former M10 / M11 limit (1.2) and the
M13 one (1.5); with one shared limit the four modules now agree.
"""

from __future__ import annotations

import math
import shutil

import pytest

from hydra_etudes import config, criteria
from hydra_etudes.config import load_config, references
from hydra_etudes.m10_reseau import hydraulics, pipes
from hydra_etudes.m10_reseau.hydraulics import Scenario
from hydra_etudes.m10_reseau.profile import parse_profile
from hydra_etudes.m11_etude_aep import network as m11_net
from hydra_etudes.m11_etude_aep import project as m11_prj
from hydra_etudes.m13_reseau import calc, design
from hydra_etudes.m13_reseau import model as m

REL = 0.01
Q = 0.010
V_HAND = Q / (math.pi * 0.0968**2 / 4.0)  # 1.3588 m/s


@pytest.fixture(autouse=True)
def _fresh_cache():
    config.clear_cache()
    yield
    config.clear_cache()


# --------------------------------------------------------------------------- #
# One source per value (`!ref`)
# --------------------------------------------------------------------------- #


def test_velocity_pressure_and_losses_point_to_the_shared_file():
    crit = load_config("project_criteria")
    dist = crit["velocity"]["distribution"]
    assert (dist["min_m_s"], dist["max_m_s"]) == (0.30, 1.50)  # DEMO values
    nc = load_config("network_criteria")["hydraulics"]
    fc = load_config("etude_aep")["flow_checks"]
    nd = load_config("network_design")["design"]
    for lo, hi in ((nc["velocity_min_m_s"], nc["velocity_max_m_s"]),
                   (fc["velocity_min_m_s"], fc["velocity_max_m_s"]),
                   (nd["v_min_m_s"], nd["v_max_m_s"])):  # fmt: skip
        assert (lo, hi) == (dist["min_m_s"], dist["max_m_s"])
    tank = crit["velocity"]["tank_pipework"]
    hy = load_config("hydraulics")
    assert (hy["velocity_min_m_s"], hy["velocity_max_m_s"]) == (tank["min_m_s"], tank["max_m_s"])
    # pressures: m of water in M10, kPa in M13 (gamma_w of materials.yaml)
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    assert nc["pressure_min_service_m"] == crit["pressure"]["service_min_m"]
    assert nd["p_min_kpa"] == pytest.approx(crit["pressure"]["service_min_m"] * gamma)
    assert nd["p_max_kpa"] == pytest.approx(crit["pressure"]["static_max_m"] * gamma)
    # minor losses: M10 network, M13 EPANET and M10 checks, M11 rising main
    ml = crit["minor_losses"]
    assert nc["singular_pct"] == nd["minor_loss_pct"] == ml["distribution_pct"]
    assert load_config("etude_aep")["pumping"]["singular_pct"] == ml["refoulement_pct"]


def test_one_roughness_per_material():
    pe = load_config("pipes")["materials"]["PE100"]
    pehd = load_config("hydraulics")["materials"]["pehd"]
    assert pehd["roughness_m"] == pe["roughness_m"] == 1.0e-5  # was 7e-6 in M1, 1e-5 in M10
    assert pehd["hazen_williams_c"] == pe["hazen_williams_c"]


def test_references_are_listed_and_the_text_says_where_the_value_lives():
    refs = references("network_design")
    assert refs["design.v_max_m_s"] == "project_criteria:velocity.distribution.max_m_s"
    assert refs["design.p_min_kpa"] == "project_criteria:pressure.service_min_m|kPa"
    assert references("project_criteria") == {}  # the shared file holds values only


def _copy_config(tmp_path, monkeypatch):
    dst = tmp_path / "config"
    shutil.copytree(config.config_dir(), dst)
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(dst))
    config.clear_cache()
    return dst


def test_changing_the_shared_value_changes_every_module(tmp_path, monkeypatch):
    dst = _copy_config(tmp_path, monkeypatch)
    f = dst / "project_criteria.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("max_m_s: 1.50                # DEMO – to "
                 "confirm\n  adduction", "max_m_s: 1.20                # DEMO – to confirm\n  "
                 "adduction", 1), encoding="utf-8")  # fmt: skip
    assert load_config("network_criteria")["hydraulics"]["velocity_max_m_s"] == 1.2
    assert load_config("etude_aep")["flow_checks"]["velocity_max_m_s"] == 1.2
    assert load_config("network_design")["design"]["v_max_m_s"] == 1.2


def test_bad_references_raise(tmp_path, monkeypatch):
    dst = _copy_config(tmp_path, monkeypatch)
    (dst / "loop_a.yaml").write_text("x: !ref loop_b:y\n", encoding="utf-8")
    (dst / "loop_b.yaml").write_text("y: !ref loop_a:x\n", encoding="utf-8")
    (dst / "missing.yaml").write_text("x: !ref project_criteria:velocity.nope\n", encoding="utf-8")
    (dst / "badform.yaml").write_text("x: !ref project_criteria\n", encoding="utf-8")
    (dst / "badunit.yaml").write_text("x: !ref project_criteria:pressure.air_min_m|bar\n",
                                      encoding="utf-8")  # fmt: skip
    with pytest.raises(ValueError, match="circulaires"):
        load_config("loop_a")
    with pytest.raises(KeyError, match="velocity.nope"):
        load_config("missing")
    with pytest.raises(ValueError, match="fichier:clé"):
        load_config("badform")
    with pytest.raises(ValueError, match="Conversion inconnue"):
        load_config("badunit")


# --------------------------------------------------------------------------- #
# Typed access, roles, overrides
# --------------------------------------------------------------------------- #


def test_roles_of_the_m10_profile_kinds():
    assert criteria.role_of_kind("refoulement") == "refoulement"
    assert criteria.role_of_kind("") == criteria.role_of_kind("inconnu") == "distribution"
    ref = criteria.network_hydraulics("refoulement")
    dist = criteria.network_hydraulics("")
    assert (ref["velocity_min_m_s"], ref["velocity_max_m_s"]) == (0.50, 1.50)
    assert (dist["velocity_min_m_s"], dist["velocity_max_m_s"]) == (0.30, 1.50)
    assert ref["singular_pct"] == dist["singular_pct"] == 5.0
    assert dist["colebrook"] == load_config("network_criteria")["hydraulics"]["colebrook"]


def test_project_overrides_and_validation():
    c = criteria.load_criteria({"velocity": {"distribution": {"max_m_s": 1.2}}})
    assert c.velocity_for("distribution").max_m_s == 1.2
    assert c.velocity_for("distribution").min_m_s == 0.30  # untouched
    assert criteria.load_criteria().velocity_for("distribution").max_m_s == 1.5
    with pytest.raises(KeyError, match="inconnu"):
        criteria.load_criteria({"colour": {"x": 1}})
    with pytest.raises(ValueError, match="incohérentes"):
        criteria.load_criteria({"velocity": {"distribution": {"min_m_s": 2.0}}})
    with pytest.raises(KeyError, match="Rôle"):
        criteria.load_criteria().velocity_for("aqueduc")
    rows = criteria.describe()
    assert ("Vitesse", "distribution max", 1.5, "m/s") in rows
    assert ("Pertes singulières", "distribution_pct", 5.0, "%") in rows


# --------------------------------------------------------------------------- #
# Same pipe, same verdict in M10, M11, M13
# --------------------------------------------------------------------------- #


def test_same_pipe_same_velocity_verdict_in_m10_m11_m13():
    pipe = pipes.select(110, series="SDR17")[0]
    assert pipe.Di_mm == pytest.approx(96.8)
    assert V_HAND == pytest.approx(1.3588, rel=1e-4)

    # M10: one pipe on a flat profile
    text = ("point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
            "1,0,101,100,1.00,\n2,500,101,100,1.00,\n")  # fmt: skip
    prof = parse_profile(text, {"level_reference": "axis"})
    res, steps = hydraulics.run(prof, pipe, Scenario(Q_m3_s=Q, H0_m=150.0),
                                cfg=criteria.network_hydraulics("distribution"))  # fmt: skip
    by = {s.id.rsplit(".", 1)[-1]: s for s in steps}
    assert res.V_m_s == pytest.approx(V_HAND, rel=REL)
    m10_ok = by["check_Vmax"].check.ok and by["check_Vmin"].check.ok

    # M11: flow check of a solved tree pipe
    crit11 = m11_prj.flow_criteria(load_config("etude_aep"))
    pipe11 = m11_net.PipeResult.model_construct(J_m_m=0.001, V_m_s=V_HAND)
    tree = m11_net.TreeResult.model_construct(case="dynamic", pipes={"1": pipe11})
    _, _, s11 = m11_net.flow_checks(tree, crit11)
    m11_ok = next(s for s in s11 if ".VMAX." in s.id).check.ok

    # M13: class of the pipe in the results (project rules = config design block)
    p = m.new_project("critères", local=True)
    m13_ok = calc.pipe_class(V_HAND, calc.result_limits(p)) == "ok"

    assert m10_ok and m11_ok and m13_ok  # 1.36 m/s <= 1.50 m/s everywhere


def test_minor_loss_factor_hand_value():
    # (1 + 5 / 100)^(-1 / 1.852) = exp(-ln(1.05) / 1.852) = exp(-0.026345) = 0.97400
    assert calc.minor_loss_factor(5.0, 1.852) == pytest.approx(0.97400, rel=1e-4)
    assert calc.minor_loss_factor(0.0, 1.852) == 1.0
    with pytest.raises(ValueError, match="négatives"):
        calc.minor_loss_factor(-1.0, 1.852)
    p = m.new_project("critères", local=True)
    assert calc.minor_loss_pct(p) == 5.0
    old = p.model_copy(update={"rules": {k: v for k, v in p.rules.items()
                                         if k != "minor_loss_pct"}})  # fmt: skip
    assert calc.minor_loss_pct(old) == 5.0  # project saved before C5: shared value
    own = p.model_copy(update={"rules": {**p.rules, "minor_loss_pct": 0.0}})
    assert calc.minor_loss_pct(own) == 0.0  # the project's own decision wins


# --------------------------------------------------------------------------- #
# C3: PE100 pressure class derated above 20 °C
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("T", "f"), [(15.0, 1.0), (20.0, 1.0), (25.0, 0.92), (30.0, 0.85),
                                      (32.5, 0.82), (40.0, 0.73)])  # fmt: skip
def test_derating_factor_iso_13761(T, f):
    # 32.5 °C: 0.85 + (0.79 - 0.85) x 2.5 / 5 = 0.82 (linear between rows)
    table = load_config("pipes")["materials"]["PE100"]["temperature_derating"]["table_c"]
    assert pipes.derating_factor(T, table) == pytest.approx(f, abs=1e-9)


def test_derating_outside_the_table_and_without_table():
    with pytest.raises(ValueError, match="non couvert"):
        pipes.temperature_factor("PE100", 45.0)
    f, src = pipes.temperature_factor("PE100", 30.0)
    assert f == pytest.approx(0.85) and "ISO 13761" in src
    cfg = load_config("pipes")
    del cfg["materials"]["PE100"]["temperature_derating"]
    assert pipes.temperature_factor("PE100", 30.0, cfg) == (1.0, "pas de table de déclassement "
                                                                  "pour PE100")  # fmt: skip


def test_water_temperature_is_shared():
    T = load_config("project_criteria")["water"]["temperature_c"]
    assert T == 30.0  # DEMO
    assert load_config("network_criteria")["hydraulics"]["water_temperature_c"] == T
    assert load_config("network_design")["design"]["water_temperature_c"] == T
    assert criteria.load_criteria().water.temperature_c == T


def test_m13_pn_rule_uses_the_derated_class():
    # P_stat 90 m = 900 kPa: PN 10 at 20 °C (1000 kPa) but PN 16 at 30 °C (0.85 x 1000 = 850 kPa)
    c = load_config("network_design")
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    rules = dict(c["design"])
    pn30, s30 = design._pn_rule(90.0, 110, "PE100", rules, c, gamma, "M13.X", "P1")
    pn20, s20 = design._pn_rule(90.0, 110, "PE100", {**rules, "water_temperature_c": 20.0}, c,
                                gamma, "M13.X", "P1")  # fmt: skip
    assert (pn20, pn30) == (10, 16)
    assert "f_T = 0,850 à 30 °C" in s30.note and "PN 10 insuffisant (850 kPa" in s30.note
    old = {k: v for k, v in rules.items() if k != "water_temperature_c"}  # saved before C3
    assert design._pn_rule(90.0, 110, "PE100", old, c, gamma, "M13.X", "P1")[0] == 16
