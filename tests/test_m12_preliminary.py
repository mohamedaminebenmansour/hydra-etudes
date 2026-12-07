"""New reservoir, steps 1-4 (spec_M12 §0, spec_M12_llm §2, V7 step N4): intake, need and capacity,
levels, type candidates. Hand values, tolerance 1 %. Deterministic: no network access, no AI."""

from pathlib import Path

import pytest
import yaml

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import intake, levels, preliminary
from hydra_etudes.trace import Trace

REL = 0.01
DEMO = preliminary.DEMO_FILE
SRC = Path(preliminary.__file__).parent


def demo_raw() -> dict:
    return yaml.safe_load(DEMO.read_text(encoding="utf-8"))


def run_raw(tmp_path, raw):
    path = tmp_path / "reservoir_project.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return preliminary.run(path)


def with_answers(**changes) -> dict:
    """Demo answers with some replaced: key 'group.id' -> value (None removes the answer)."""
    raw = demo_raw()
    for key, value in changes.items():
        group, qid = key.split(".")
        if value is None:
            raw[group].pop(qid, None)
        else:
            raw.setdefault(group, {})[qid] = value
    return raw


@pytest.fixture(scope="module")
def demo():
    return preliminary.run()


# --------------------------------------------------------------------------- #
# Step 1: intake
# --------------------------------------------------------------------------- #


def test_questions_are_data_six_groups():
    cfg = load_config("intake_reservoir")
    assert [g["id"] for g in cfg["groups"]] == [
        "projet", "besoin", "reseau", "site", "environnement", "preferences",
    ]  # fmt: skip
    qs = intake.questions()
    assert len(qs) == sum(len(g["questions"]) for g in cfg["groups"])
    for q in qs:
        assert q.text and q.why and q.used_by and q.unit
        if q.type == "choice":
            assert q.choices
        if q.required and q.type == "number":
            assert q.default is not None
    # no question text in the code
    code = "".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.py"))
    for q in qs:
        assert q.text not in code


def test_defaults_come_from_one_source():
    qs = {q.id: q for q in intake.questions()}
    assert qs["population"].default == load_config("ui_fr")["demo_project"]["population"] == 900
    assert qs["pression_min_kpa"].default == pytest.approx(100.0)
    assert qs["reserve_incendie_m3"].default == load_config("hydraulics")["fire_reserve_m3"]
    assert (qs["population"].min, qs["population"].max) == tuple(
        load_config("checks")["input_limits"]["population"]
    )


def test_demo_intake_sourced_and_assumptions(demo):
    res, steps = demo
    p = res.project
    assert p.name == "Village DEMO (synthétique)"
    given = [a for a in p.answers.values() if a.value is not None and not a.default_used]
    assert given and all(a.origin == "demo" and a.to_confirm for a in given)
    assert all("DEMO" in a.label for a in given)
    assert [a.id for a in p.assumptions] == [
        "plan_type", "nombre_cuves", "acces", "etude_geotechnique", "agressivite", "materiaux",
    ]  # fmt: skip
    assert all(a.origin == "demo" and a.source.startswith("défaut") for a in p.assumptions)
    assert p.not_given == ["volume_impose_m3", "etude_reseau", "budget_tnd", "delai_mois"]
    rows = intake.assumptions_table(p)
    assert rows[1]["valeur"] == "auto" and "intake_reservoir" in rows[1]["source"]
    s = Trace(steps=steps).get("M12.IN.population")
    assert s.value == 900 and "DEMO" in s.note


def test_missing_answers_take_demo_defaults(tmp_path):
    raw = {"site": {"cote_tn_m": 100.0}, "besoin": {"population": 1200}}
    project, steps = intake.parse(raw)
    assert project.answers["cote_tn_m"].origin == "user"
    assert project.answers["population"].value == 1200
    assert project.answers["dotation_l_j"].value == pytest.approx(120.0)
    listed = {a.id for a in project.assumptions}
    assert {"dotation_l_j", "taux_croissance", "cote_point_critique_m", "nom"} <= listed
    assert "population" not in listed and "cote_tn_m" not in listed
    assert project.answers["dotation_l_j"].origin == "demo"
    assert Trace(steps=steps).get("M12.IN.dotation_l_j").reference.endswith("(DEMO)")


@pytest.mark.parametrize(
    "raw, words",
    [
        ({"besoin": {"population": 0}}, "besoin.population"),
        ({"besoin": {"taux_croissance": {"value": 0.5, "origin": "owner"}}}, "hors du domaine"),
        ({"reseau": {"pression_min_kpa": 900}}, "pression_min_kpa"),
        ({"besoin": {"horizon_annees": 12.5}}, "entier"),
        ({"besoin": {"nombre_cuves": "3"}}, "choix possibles"),
        ({"site": {"nappe": 3}}, "question inconnue"),
        ({"divers": {"x": 1}}, "groupe inconnu"),
        ({"site": {"cote_tn_m": {"value": 100, "origin": "voisin"}}}, "origine"),
        ({"site": {"cote_tn_m": "haut"}}, "nombre attendu"),
    ],
)
def test_loader_refuses_invalid_answers(raw, words):
    with pytest.raises(ValueError, match=words):
        intake.parse(raw)


def test_loader_lists_every_error_at_once():
    with pytest.raises(ValueError) as e:
        intake.parse({"besoin": {"population": 0, "dotation_l_j": 1000}})
    assert "population" in str(e.value) and "dotation_l_j" in str(e.value)


def test_required_without_default_is_an_error(monkeypatch):
    cfg = load_config("intake_reservoir")
    q = cfg["groups"][3]["questions"][0]
    assert q["id"] == "cote_tn_m"
    del q["default_from"]
    with pytest.raises(ValueError, match="site.cote_tn_m : réponse obligatoire"):
        intake.parse({}, cfg=cfg)


# --------------------------------------------------------------------------- #
# Step 2: need and capacity (M1 + M11 simulation) on the demo input
# --------------------------------------------------------------------------- #


def test_need_demo_hand_values(demo):
    res, steps = demo
    n, h = res.need, res.need.hydraulics
    # Pn = 900 x 1.02^25 = 1476.5 -> 1477 ; Qdom = 1477 x 120 / 1000 = 177.24 m3/d
    assert h.Pn == round(900 * 1.02**25) == 1477
    assert h.Qdom_m3_day == pytest.approx(177.24, rel=REL)
    # Qmax_j_tot = 1.3 x 177.24 x 1.20 = 276.49 m3/d
    assert h.Qmax_j_total == pytest.approx(276.49, rel=REL)
    # supply 20 h from 23 h, 5 %/h, class lt_10k: cumulative max +21 % (5 h), min -4 % (22 h)
    assert h.distribution_class == "lt_10k"
    assert h.dV_plus_pct == pytest.approx(21.0, rel=REL)
    assert h.dV_minus_pct == pytest.approx(4.0, rel=REL)
    # V_reg = 25 % x 276.49 = 69.12 ; V_total = 69.12 + 30 = 99.12 -> class 100 m3
    assert h.V_reg_m3 == pytest.approx(69.12, rel=REL)
    assert n.V_need_m3 == pytest.approx(99.12, rel=REL)
    assert n.V_adopted_m3 == 100.0 and not n.imposed
    assert n.n_cells == 1  # 100 < 500 m3
    # 24 h: Q_p = 276.49 / 20 = 13.82 m3/h, full at 6 h (R_05 = dV_plus),
    # V_min = 100 - 25 % x 276.49
    assert n.q_supply_m3_h == pytest.approx(13.82, rel=REL)
    assert n.v_init_m3 == pytest.approx(100.0, rel=REL)
    assert n.behaviour.v_min_m3 == pytest.approx(30.88, rel=REL)
    assert n.behaviour.hour_min == 22
    assert n.behaviour.peak_hours_on == 0 and n.fire_kept
    trace = Trace(steps=steps)
    assert all(s.ok for s in trace.checks())
    assert len(trace.checks()) == 12
    assert trace.get("M1.CAP.check_volume").ok
    assert trace.get("M12.NEED.check_incendie").check.lhs == pytest.approx(30.88, rel=REL)


def test_imposed_volume_too_small_is_said(tmp_path):
    res, steps = run_raw(
        tmp_path, with_answers(**{"besoin.volume_impose_m3": {"value": 80, "origin": "owner"}})
    )
    assert res.need.imposed and res.need.V_adopted_m3 == 80.0
    t = Trace(steps=steps)
    assert not t.get("M1.CAP.check_volume").ok
    assert res.need.hydraulics.V_other_reservoir_m3 == pytest.approx(19.12, rel=REL)
    assert not t.get("M12.NEED.check_incendie").ok  # 80 - 69.12 = 10.9 < 30 m3


# --------------------------------------------------------------------------- #
# Step 3: levels
# --------------------------------------------------------------------------- #


def test_levels_demo(demo):
    res, steps = demo
    lv = res.levels
    # Cr = 105 + 100 / 10 + 5 = 120 m ; Hs = 120 - 100 = 20 m ; CTP = 120 + 3.55 = 123.55 m
    assert lv.Cr_m == pytest.approx(120.0, rel=REL)
    assert lv.Hs_m == pytest.approx(20.0, rel=REL)
    assert lv.CTP_m == pytest.approx(123.55, rel=REL)
    # fire: S = 100 / 3.55 = 28.17 m2, C_fire = 120 + 30 / 28.17 = 121.07 m
    assert lv.C_fire_m == pytest.approx(121.065, rel=REL)
    # ground: 100 - 0 - 120 = -20 m ; semi-buried: 100 - 2 - 120 = -22 m
    assert lv.margin_m["ground"] == pytest.approx(-20.0, rel=REL)
    assert lv.margin_m["semi_buried"] == pytest.approx(-22.0, rel=REL)
    assert lv.category == "elevated"
    assert "surélevé" in Trace(steps=steps).get("M12.LEV.categorie").value


def test_levels_high_site_ground_types(tmp_path):
    res, _ = run_raw(tmp_path, with_answers(**{"site.cote_tn_m": 125.0}))
    lv = res.levels
    assert lv.Hs_m == pytest.approx(-5.0, rel=REL)
    assert lv.margin_m["ground"] == pytest.approx(5.0, rel=REL)
    assert lv.margin_m["semi_buried"] == pytest.approx(3.0, rel=REL)
    assert lv.category == "semi_buried"


def test_critical_node_from_m11_study():
    """Chaâmba (public study): dynamic case, z + (H0 - H) is largest at node 18:
    751.67 + (774.79 - 763.79) = 762.67 m from nodes.csv (our solver within 0.10 m)."""
    c, steps = levels.critical_from_study("chaamba")
    assert c.node == "18"
    assert c.z_m == pytest.approx(751.67)
    assert c.dH_m == pytest.approx(11.00, abs=0.10)
    assert c.required_head_m == pytest.approx(762.67, abs=0.10)
    assert "M12.LEV.NET.critique" in Trace(steps=steps)


def test_preliminary_with_m11_study(tmp_path):
    raw = with_answers(
        **{"reseau.etude_reseau": {"value": "chaamba", "origin": "owner"},
           "site.cote_tn_m": 774.04, "site.nappe_profondeur_m": 1.0}
    )  # fmt: skip
    res, steps = run_raw(tmp_path, raw)
    a = res.project.answers["cote_point_critique_m"]
    assert a.value == pytest.approx(751.67) and a.origin == "owner" and "nœud 18" in a.source
    assert res.project.warnings
    # Cr = 751.67 + 10 + 11.03 = 772.70 m ; Hs = 772.70 - 774.04 = -1.34 m
    assert res.levels.Cr_m == pytest.approx(772.70, abs=0.10)
    assert res.levels.Hs_m == pytest.approx(-1.34, abs=0.10)
    assert res.types.feasible == ["ground"]
    t = Trace(steps=steps)
    assert t.get("M12.IN.cote_point_critique_m").value == pytest.approx(751.67)


# --------------------------------------------------------------------------- #
# Step 4: types
# --------------------------------------------------------------------------- #


def test_types_demo(demo):
    res, steps = demo
    ty = res.types
    assert ty.feasible == ["shaft", "columns"] == ty.retained
    g, sb = ty.option("ground"), ty.option("semi_buried")
    assert not g.feasible and "il manque 20.00 m" in g.reasons[0]
    assert not sb.feasible and "il manque 22.00 m" in sb.reasons[0]
    shaft = ty.option("shaft")
    assert shaft.tower_height_m == pytest.approx(20.0, rel=REL)
    assert "tour de 20.00 m" in shaft.reasons[0]
    # footprint: S = 28.17 m2 ; shaft 1.5 S = 42 m2 <= 400 m2 ; ground 2 S = 56 m2
    assert "42 m2" in shaft.reasons[1] and "56 m2" in g.reasons[1]
    # the demo shaft design (config/ui_fr.yaml: 100 m3, 20 m) is one of the feasible types
    d = load_config("ui_fr")["demo_project"]
    assert d["support_type"] in ty.feasible
    assert d["tank_volume_m3"] == res.need.V_adopted_m3
    assert d["tower_height_m"] == pytest.approx(shaft.tower_height_m, rel=REL)
    # columns: k = ceil(20 / 5) - 1 = 3 bracing levels (= columns.yaml default), 4/6/8 x 2 batters
    col = ty.option("columns")
    assert len(col.columns_variants) == 6
    assert all(v.feasible and v.bracing_levels == 3 for v in col.columns_variants)
    assert {v.batter for v in col.columns_variants} == {0.0, 0.10}
    t = Trace(steps=steps)
    assert t.get("M12.TYPE.columns.k").value == 3
    assert t.get("M12.TYPE.shaft.verdict").value.startswith("retenu")
    assert not [s for s in steps if s.id.startswith("M12.TYPE") and s.check is not None]


def test_types_high_site(tmp_path):
    res, _ = run_raw(tmp_path, with_answers(**{"site.cote_tn_m": 125.0}))
    ty = res.types
    assert ty.feasible == ["ground", "semi_buried"]
    assert "pas nécessaire" in ty.option("shaft").reasons[0]
    assert ty.option("shaft").tower_height_m == pytest.approx(3.0)  # max(-5, 3)


def test_types_groundwater_excludes_semi_buried(tmp_path):
    res, steps = run_raw(
        tmp_path, with_answers(**{"site.cote_tn_m": 125.0, "site.nappe_profondeur_m": 2.0})
    )
    sb = res.types.option("semi_buried")
    assert not sb.feasible and "sous-pression" in sb.reasons[-2]
    # z_lim = 2.0 + 0.5 = 2.5 m > 2.0 m
    assert Trace(steps=steps).get("M12.TYPE.semi_buried.nappe_lim").value == pytest.approx(2.5)
    assert res.types.feasible == ["ground"]


def test_types_owner_preference(tmp_path):
    res, _ = run_raw(tmp_path, with_answers(**{"preferences.type_souhaite": "columns"}))
    ty = res.types
    assert ty.feasible == ["shaft", "columns"]
    assert ty.retained == ["columns"]
    assert "maître d'ouvrage" in ty.option("shaft").reasons[-1]
    # an infeasible preference keeps every feasible type and says so
    res, _ = run_raw(tmp_path, with_answers(**{"preferences.type_souhaite": "ground"}))
    assert res.types.retained == ["shaft", "columns"] and res.types.warnings


def test_types_volume_cells_and_columns_count(tmp_path):
    # 600 m3, 1 cell: columns only with 8 (4 <= 150, 6 <= 500, 8 <= 1000 m3)
    raw = with_answers(**{"besoin.volume_impose_m3": 600, "besoin.nombre_cuves": "1"})
    col = run_raw(tmp_path, raw)[0].types.option("columns")
    ok = {(v.n_columns, v.batter) for v in col.columns_variants if v.feasible}
    assert ok == {(8, 0.0), (8, 0.10)} and col.feasible
    # 600 m3, cells by the volume rule: 2 cells -> elevated types excluded
    res, _ = run_raw(tmp_path, with_answers(**{"besoin.volume_impose_m3": 600}))
    assert res.need.n_cells == 2
    assert res.types.feasible == []
    assert "2 cuves" in res.types.option("shaft").reasons[-1]


def test_too_high_for_columns(tmp_path):
    # Cr = 105 + 10 + 5 = 120 ; ground 90 -> Hs = 30 m: shaft (<= 40) yes, columns (<= 25) no
    res, _ = run_raw(tmp_path, with_answers(**{"site.cote_tn_m": 90.0}))
    assert res.types.feasible == ["shaft"]
    assert "30.00 m > 25.00 m" in res.types.option("columns").reasons[0]
    assert res.types.option("columns").columns_variants == []


def test_steps_unique_and_referenced(demo):
    _, steps = demo
    Trace(steps=steps)
    assert all(s.reference for s in steps)
    res, _ = demo
    n_in = len([s for s in steps if s.id.startswith("M12.IN.")])
    assert n_in == len(intake.questions()) - len(res.project.not_given) == 30
