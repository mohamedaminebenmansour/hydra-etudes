"""M14 P6: project data asked by type of pipe (spec_M14 §4). Expected values calculated by hand."""

import shutil
from pathlib import Path

import pytest
import yaml

from hydra_etudes import config
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import scenarios
from hydra_etudes.m10_reseau.profile import Profile, ProfilePoint
from hydra_etudes.m14_profil import intake


def test_flow_unit_m3h_is_converted_with_the_m13_table():
    # 29 m3/h / 3600 s/h = 0.0080556 m3/s = 8.0556 L/s (ref_10 units)
    assert intake.parse_answer("Q_l_s", "29 m3/h").value == pytest.approx(8.0556, rel=1e-3)
    assert intake.parse_answer("Q_l_s", {"value": 29, "unit": "m³/h"}).value == pytest.approx(8.0556, rel=1e-3)
    assert intake.parse_answer("Q_l_s", "8,5 L/s").value == pytest.approx(8.5)
    assert intake.parse_answer("Q_l_s", "864 m3/j").value == pytest.approx(10.0)  # 864 / 86.4
    assert intake.flow_factors() == load_config("network_design")["units"]["flow_per_m3_s"]


def test_flow_without_unit_is_read_in_l_s_and_warned():
    p = intake.parse_answer("Q_l_s", 12)
    assert p.value == 12.0 and "Donnez l'unité" in p.warnings[0]


def test_flow_unit_refused_in_french():
    with pytest.raises(intake.IntakeError, match="Unité « kg » non acceptée"):
        intake.parse_answer("Q_l_s", "5 kg")
    with pytest.raises(intake.IntakeError, match="un nombre est attendu"):
        intake.parse_answer("Q_l_s", "beaucoup")


def test_velocity_check_suggests_the_other_unit():
    # Di 0.1 m: A = pi 0.01 / 4 = 0.007854 m2. 29 typed in L/s: V = 0.029 / 0.007854 = 3.69 m/s > 3.
    # 29 m3/h would be 8.0556 L/s: V = 1.03 m/s (plausible).
    p = intake.parse_answer("Q_l_s", "29 L/s", Di_m=0.1)
    assert p.value == 29.0 and "3.69" in p.warnings[0] and "m3/h" in p.warnings[0] and "1.03" in p.warnings[0]
    assert intake.parse_answer("Q_l_s", "29 m3/h", Di_m=0.1).warnings == []


def test_unknown_and_range():
    for word in ("inconnu", "Inconnue", "?", None):
        assert intake.parse_answer("HMT_m", word).value is None
    with pytest.raises(intake.IntakeError, match="hors de la plage plausible"):
        intake.parse_answer("HMT_m", "0")
    assert intake.parse_answer("T_ferm_s", "0").value == 0.0  # instantaneous closure is allowed
    with pytest.raises(intake.IntakeError, match="Origine"):
        intake.parse_answer("HMT_m", 85, origin="plan")


def resolve(kind, answers, tn=530.0, Di=0.131):
    return intake.resolve_answers("PL_X", answers, pipe_kind=kind, tn_first_m=tn, Di_m=Di)


def test_refoulement_hmt_gives_the_head_level():
    # H0 = suction level (TN of the first point, 530) + HMT 85 = 615 m NGT
    r, steps = resolve("refoulement", {"HMT_m": 85, "Q_l_s": "29 m3/h", "T_ferm_s": 4, "origin": "owner"})
    assert r.override["H0_m_ngt"]["value"] == pytest.approx(615.0)
    assert r.override["H0_m_ngt"]["origin"] == "owner"
    assert "TN du premier point" in r.override["H0_m_ngt"]["detail"]
    assert r.override["Q_l_s"]["value"] == pytest.approx(8.0556, rel=1e-3)
    assert r.override["T_ferm_s"]["value"] == 4.0 and r.unknown == []
    assert {s.id for s in steps} == {"M14.INTAKE.H0", "M14.INTAKE.Q", "M14.INTAKE.T"}
    assert "615.00" in r.echo and "8.06" in r.echo  # numbers of the answers only (number guard)


def test_refoulement_suction_level_and_manometric_level():
    r, _ = resolve("refoulement", {"HMT_m": 85, "z_aspiration_m_ngt": 520})
    assert r.override["H0_m_ngt"]["value"] == pytest.approx(605.0)
    r, _ = resolve("refoulement", {"H0_m_ngt": 621.3})  # a level replaces the HMT question
    assert r.override["H0_m_ngt"]["value"] == pytest.approx(621.3)
    assert "HMT_m" not in r.unknown


def test_unknown_answers_stay_out_of_the_override():
    r, _ = resolve("refoulement", {"HMT_m": "inconnu", "T_ferm_s": "inconnu"})
    assert r.override == {} and r.unknown == ["HMT_m", "Q_l_s", "T_ferm_s"]
    r, _ = resolve("gravity", {})
    assert r.unknown == ["H0_m_ngt", "Q_l_s", "T_ferm_s"] and "DEMO" in r.echo


def test_type_unknown_asks_the_type_and_assumes_gravity():
    r, _ = resolve(None, {})
    assert r.kind == "gravity" and not r.kind_known and r.unknown[0] == "type"
    assert any("gravitaire" in w for w in r.warnings)
    r, _ = resolve(None, {"type": "refoulement", "HMT_m": 50})
    assert r.kind == "refoulement" and r.kind_known and r.override["H0_m_ngt"]["value"] == 580.0


def test_questions_one_at_a_time_by_type():
    asked, answers = [], {}
    while (q := intake.next_question("refoulement", answers)) is not None:
        asked.append(q.id)
        assert q.unit and q.why and "à confirmer" in q.demo_fallback
        answers[q.id] = "inconnu"
    assert asked == ["HMT_m", "Q_l_s", "T_ferm_s"]
    assert [q.id for q in intake.all_questions("gravity")] == ["H0_m_ngt", "Q_l_s", "T_ferm_s"]
    assert [q.id for q in intake.all_questions("gravity", kind_known=False)][0] == "type"
    # a manometric level answers the HMT question
    assert intake.next_question("refoulement", {"H0_m_ngt": 600}).id == "Q_l_s"
    # the refoulement question never offers the gravity default
    q = intake.make_question("HMT_m", "refoulement")
    assert "TN + 30 m" in q.demo_fallback and "jamais" in q.demo_fallback


def test_turn_asks_again_after_a_bad_answer():
    t = intake.turn("refoulement", {})
    assert t["next_question"]["id"] == "HMT_m" and not t["done"]
    t = intake.turn("refoulement", t["answers"], "0")
    assert t["next_question"]["id"] == "HMT_m" and "plage plausible" in t["messages"][0]
    t = intake.turn("refoulement", t["answers"], "85 m")
    assert t["answers"] == {"HMT_m": "85 m"} and t["next_question"]["id"] == "Q_l_s"
    t = intake.turn("refoulement", t["answers"], "29 m3/h", Di_m=0.1)
    assert t["next_question"]["id"] == "T_ferm_s" and t["messages"] == []
    t = intake.turn("refoulement", t["answers"], "inconnu")
    assert t["done"] and t["answers"]["T_ferm_s"] == "inconnu"


def test_answers_file_flat_or_per_pl():
    assert intake.split_answers({"HMT_m": 80}, ["A", "B"]) == {"A": {"HMT_m": 80}, "B": {"HMT_m": 80}}
    got = intake.split_answers({"*": {"origin": "owner"}, "B": {"HMT_m": 80}}, ["A", "B"])
    assert got == {"A": {"origin": "owner"}, "B": {"origin": "owner", "HMT_m": 80}}
    with pytest.raises(intake.IntakeError, match="PL9"):
        intake.split_answers({"PL9": {"HMT_m": 80}}, ["A", "B"])
    with pytest.raises(intake.IntakeError, match="clé inconnue"):
        resolve("gravity", {"banane": 3})


def points(tns):
    return tuple(ProfilePoint(point=i + 1, pk_m=100.0 * i, tn_m=tn, projet_m=tn - 1.5, depth_m=1.5)
                 for i, tn in enumerate(tns))


def test_refoulement_never_takes_the_gravity_default():
    prof = Profile(points=points([100.0, 100.0, 110.0, 105.0]), level_reference="axis")
    pump, _ = scenarios.resolve("x", prof, {"kind": "refoulement"})
    h0 = pump.values["H0_m_ngt"]
    # refoulement: highest ground 110 + 25 = 135 (DEMO); the gravity rule would give 100 + 30 = 130
    assert h0.value == pytest.approx(135.0) and h0.origin == "demo" and h0.to_confirm
    assert "jamais la règle gravitaire" in h0.detail
    grav, _ = scenarios.resolve("x", prof, {"kind": "adduction"})
    assert grav.values["H0_m_ngt"].value == pytest.approx(130.0)
    assert intake.refoulement_default_is_not_gravity()


def test_save_answers_keeps_the_rest_of_the_file(tmp_path):
    dst = tmp_path / "network_scenarios.yaml"
    shutil.copy(Path(config.config_dir()) / "network_scenarios.yaml", dst)
    before = yaml.safe_load(dst.read_text(encoding="utf-8"))
    r, _ = resolve("refoulement", {"HMT_m": 85, "Q_l_s": "29 m3/h", "origin": "owner"})
    intake.save_answers("PL_NEW", r.override, dst)
    intake.save_answers("PL_1", r.override, dst)  # existing entry: merged, DE and PN kept
    after = yaml.safe_load(dst.read_text(encoding="utf-8"))
    assert after["profiles"]["PL_NEW"]["H0_m_ngt"] == {"value": 615.0, "origin": "owner"}
    assert after["profiles"]["PL_NEW"]["Q_l_s"]["value"] == pytest.approx(8.055556, rel=1e-5)
    assert after["profiles"]["PL_1"]["DE_mm"] == before["profiles"]["PL_1"]["DE_mm"]
    assert after["profiles"]["PL_1"]["H0_m_ngt"]["origin"] == "owner"
    assert after["profiles"]["PL_2"] == before["profiles"]["PL_2"]
    assert after["defaults"] == before["defaults"] and after["origins"] == before["origins"]
    assert "# DEMO: à confirmer" in dst.read_text(encoding="utf-8")  # comments of the other entries
