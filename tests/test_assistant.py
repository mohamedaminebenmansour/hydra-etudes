"""Reservoir assistant (spec_M12_llm_gratuit, step N7): number guard, intake, explanations, review,
chat, providers and fallbacks. Fake transports only: no test calls a real model or the network."""

import copy
import json
from urllib.error import URLError

import pytest

from hydra_etudes import ai_layer, assistant, llm_guard
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import intake
from test_api import fetch, server  # noqa: F401  (fixture: a running Studio server)

CFG = load_config("ai")
LABEL_AI = CFG["assistant"]["label_ai"]
MODEL = CFG["ollama"]["model"]
ROW = {
    "rang": 1, "type": "columns", "premier_etablissement": 117536.84, "cout_global": 171243.35,
    "cout_par_m3": 1166.10, "marge_min_pct": 0.0019963,
    "marge_min_verification": "M5.COL.check_MRd",
    "D_m": 5.7, "Hw_m": 3.95, "beton_m3": 75.065, "acier_kg": 5756.77,
    "parametres": {"n_columns": 6, "hw_over_d": 0.7, "fc28_mpa": 25.0},
    "dimensions_finales": {"e_wall_m": 0.2, "raft_thickness_m": 0.6},
}  # fmt: skip
ROW2 = {**ROW, "rang": 2, "type": "shaft", "cout_global": 211009.58,
        "premier_etablissement": 156144.83, "marge_min_pct": 0.1973}  # fmt: skip
RESULTS = {
    "projet": {"nom": "Village DEMO", "volume_m3": 100.0, "types_retenus": ["shaft", "columns"],
               "types_faisables": ["shaft", "columns"]},
    "devise": "TND", "classement_par": "lifecycle_cost",
    "nombre": {"variantes": 256, "conformes": 154, "rejetees": 102},
    "finalistes": [ROW, ROW2], "moins_chere_par_type": {"columns": ROW, "shaft": ROW2},
    "rejets_par_motif": {"M12.DUR.COVER.check_water": 74, "M12.DUR.COVER.check_other": 9},
    "comparaison_demo": {"first_cost": 160628.18, "lifecycle_cost": 220600.02,
                         "demo_variant_compliant": False,
                         "demo_variant_reason": "M12.DUR.COVER.check_water", "saving_pct": 22.374},
    "sensibilite": [
        {"finalist": 1, "label": "sol q_adm -25 %", "passes": False, "change_pct": 3.0096},
        {"finalist": 1, "label": "vent +20 %", "passes": True, "change_pct": 0.0},
    ],
}  # fmt: skip
STEPS = [
    {"id": "M5.COL.check_MRd", "title": "Résistance des poteaux", "check": {"ok": True,
     "margin_pct": 0.002}},
    {"id": "M6.SOIL.check_pressure", "title": "Contrainte du sol", "check": {"ok": True,
     "margin_pct": 12.5}},
    {"id": "M12.SENS.F1.soil.check_raft", "title": "Sensibilité", "check": {"ok": False,
     "margin_pct": -50.0}},
    {"id": "M12.DUR.EXPO", "title": "Béton des parois en contact avec l'eau (règle)",
     "check": None},
    {"id": "M12.DUR.DRAIN.t", "title": "Durée de vidange", "check": None},
]  # fmt: skip


@pytest.fixture
def c():
    project, _ = intake.load("data/demo/nouveau_reservoir.yaml")
    return assistant.compact(copy.deepcopy(RESULTS), project)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_layer, "_post", lambda *_: pytest.fail("a test used the network"))


@pytest.fixture
def ollama(monkeypatch):
    """Ollama chosen; `answer(content or exception, installed=None)`: answer of /api/chat and
    the installed models (None = list not readable). Returns the requests sent."""

    def choose(answer, installed=None):
        sent = []

        def post(url, body, headers):
            sent.append((url, body))
            if isinstance(answer, Exception):
                raise answer
            content = answer if isinstance(answer, str) else json.dumps(answer)
            return {"message": {"role": "assistant", "content": content}}

        def get(url, timeout):
            assert url == "http://localhost:11434/api/tags"
            if installed is None:
                raise URLError("refused")
            return {"models": [{"name": n} for n in installed]}

        monkeypatch.setattr(ai_layer, "configured", lambda: "ollama")
        monkeypatch.setattr(ai_layer, "_post", post)
        monkeypatch.setattr(ai_layer, "_get", get)
        return sent

    return choose


# --------------------------------------------------------------------------- #
# NUMBER GUARD
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("Le coût global est de 171 243 TND.", True),
        ("Le coût global est de 171 000 TND environ.", True),  # rounding within 0.5 %
        ("Le coût global est de 171,2 k TND.", True),  # thousands
        ("Le coût global est de 175 000 TND.", False),  # 2.2 % off
        ("Diamètre 5,7 m, hauteur d'eau 3,95 m, Hw/D 0,7.", True),
        ("Diamètre 5,8 m.", False),
        ("Un volume de 100 m3.", True),
        ("Un volume de 100 kg.", False),  # same number, other unit
        ("Économie de 22,4 % sur le dimensionnement de démonstration.", True),
        ("Horizon de 25 ans.", True),  # in the inputs of the JSON
        ("Mise en service en 2027.", False),  # a year that is not in the JSON
        ("Voir le paragraphe 12.5 de la note.", False),  # a section number not in the JSON
        ("Rejet principal : M12.DUR.COVER.check_water (74 variantes).", True),
        ("Cas sol q_adm -25 % non vérifié (+3,01 %).", True),
        ("Béton C25/37.", False),  # 37 is not a value of the results
        ("Réserve incendie de 30 m3, devise TND.", True),
        ("Sans aucun nombre.", True),
    ],
)
def test_guard(text, ok, c):
    assert llm_guard.check(text, c).ok is ok, llm_guard.check(text, c)


@pytest.mark.parametrize(
    "text",
    [
        "Une hauteur de 256 m.",  # 256 = number of variants (no unit), not a length
        "Un surcoût de 74 TND.",  # 74 = rejections by cover (no unit), not an amount
        "Un volume de 154 m3.",  # 154 = compliant variants
    ],
)
def test_guard_a_number_with_a_unit_needs_a_value_of_that_unit(text, c):
    """Review N10: a number written with a unit was accepted when it equalled a unitless value of
    the JSON (a count): « 256 m » passed because there are 256 variants."""
    g = llm_guard.check(text, c)
    assert not g.ok and g.rejected, g
    assert llm_guard.check(text.split(" de ")[1].split()[0] + " variantes", c).ok  # count alone


def test_guard_tolerance_comes_from_the_config(c):
    cfg = copy.deepcopy(CFG["assistant"]["guard"])
    assert llm_guard.check("171 000 TND", c, cfg).ok
    cfg["rel_tol"] = 0.0001
    assert not llm_guard.check("171 000 TND", c, cfg).ok
    assert llm_guard.check("171 243 TND", c, cfg).ok  # written rounding to the unit


def test_rules_templates_pass_the_guard(c):
    for kind in [*CFG["assistant"]["explain"]["order"]]:
        text = assistant.rules_text(kind, c)
        assert llm_guard.check(text, c).ok, (kind, text)
    assert "171 243 TND" in assistant.rules_text("justification", c)


def test_invented_number_replaced_by_the_rules_template(c, ollama):
    sent = ollama({"texte": "Le coût global est de 171 243 TND, soit 48 000 TND de moins."})
    p = assistant.paragraph("justification", c)
    assert p.source == "regles" and p.text == assistant.rules_text("justification", c)
    assert p.rejected_numbers == ["48 000 TND"] and "48 000 TND" in p.reason
    assert p.label != LABEL_AI and p.answered_by == "règles intégrées"
    assert f"ollama · {MODEL}" in p.notice  # who wrote the refused text
    ((url, body),) = sent
    assert body["model"] == MODEL and body["format"]["required"] == ["texte"]
    assert "171243" in body["messages"][1]["content"]  # the compact JSON, not the trace


def test_correct_paragraph_is_kept_and_labelled(c, ollama):
    text = "Le premier finaliste coûte 171 243 TND en coût global pour 100 m3."
    ollama({"texte": text})
    p = assistant.paragraph("justification", c)
    assert (p.source, p.text, p.label) == ("ia", text, LABEL_AI)
    assert (p.provider, p.model, p.answered_by) == ("ollama", MODEL, f"ollama · {MODEL}")
    assert LABEL_AI == "Texte rédigé par l'assistant IA – à relire"


# --------------------------------------------------------------------------- #
# Providers, model choice and fallbacks
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (URLError("refused"), "Ollama est démarré"),  # Ollama down
        (TimeoutError(), "ne répond pas"),  # slow: timeout of config/ai.yaml
        ("not json", "pas utilisable"),  # invalid JSON
        ("[1, 2]", "pas utilisable"),
    ],
)
def test_fallback_to_rules_with_a_notice(answer, reason, c, ollama):
    ollama(answer)
    p = assistant.paragraph("presentation", c)
    assert p.source == "regles" and p.text == assistant.rules_text("presentation", c)
    assert reason in p.notice and "règles intégrées" in p.notice.lower()
    reading = assistant.extract("La population actuelle est de 1 200 habitants.")
    assert reading.values == {"population": 1200} and reading.provider == "rules"
    assert reason in reading.notice and reading.answered_by == "règles intégrées"


def test_answer_without_text_falls_back(c, ollama):
    ollama({"autre": "x"})
    p = assistant.paragraph("presentation", c)
    assert p.source == "regles" and "inutilisable" in p.reason


def test_missing_model_takes_the_next_preferred(c, ollama):
    sent = ollama({"texte": "Volume de 100 m3."},
                  installed=["deepseek-coder:6.7b", "qwen2.5-coder:7b", "mistral:latest"])
    p = assistant.paragraph("presentation", c)
    assert p.source == "ia" and p.model == "mistral" and p.answered_by == "ollama · mistral"
    assert MODEL in p.notice and "mistral" in p.notice
    assert sent[0][1]["model"] == "mistral"


def test_installed_model_is_used_without_notice(c, ollama):
    ollama({"texte": "Volume de 100 m3."}, installed=["llama2:latest", f"{MODEL}:latest"])
    p = assistant.paragraph("presentation", c)
    assert (p.model, p.notice) == (MODEL, None)


def test_only_coder_or_cloud_models_installed(c, ollama):
    ollama({"texte": "Volume de 100 m3."},
           installed=["qwen2.5-coder:7b", "gemma4:12b:cloud", "llama3-coder"])
    p = assistant.paragraph("presentation", c)
    assert p.source == "regles" and "aucun modèle autorisé" in p.notice


def test_choose_model_rules():
    cfg = copy.deepcopy(CFG["ollama"])
    cfg["model"] = "llama3"
    assert ai_layer.choose_model(["llama3:latest"], cfg) == ("llama3", None)
    model, notice = ai_layer.choose_model(["mistral:latest", "llama2:latest"], cfg)
    assert model == "mistral" and "llama3" in notice
    cfg["models_preference"] = ["big:cloud", "mistral"]
    assert ai_layer.choose_model(["big:cloud", "mistral"], cfg)[0] == "mistral"
    cfg["cloud_models_allowed"] = ["big:cloud"]
    assert ai_layer.choose_model(["big:cloud", "mistral"], cfg)[0] == "big:cloud"
    cfg["model"] = "qwen2.5-coder:7b"  # configured but excluded
    assert ai_layer.choose_model(["qwen2.5-coder:7b", "big:cloud"], cfg)[0] == "big:cloud"
    assert ai_layer.choose_model(["llama2"], cfg)[0] is None
    assert not ai_layer.model_allowed("deepseek-coder:6.7b", cfg)


def test_status_shows_the_model(ollama):
    ollama({}, installed=["mistral:latest"])
    s = ai_layer.status()
    assert (s["provider"], s["model"]) == ("ollama", "mistral")
    assert s["answered_by"] == "ollama · mistral"
    assert "mistral" in s["notice"]


def test_gemini_mocked(c, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-tests")
    sent = []

    def post(url, body, headers):
        sent.append((url, body, headers))
        return {"candidates": [{"content": {"parts": [{"text": '{"texte": "Volume 100 m3."}'}]}}]}

    monkeypatch.setattr(ai_layer, "_post", post)
    p = assistant.paragraph("presentation", c, "gemini")
    model = CFG["gemini"]["model"]
    assert p.source == "ia" and p.answered_by == f"gemini · {model}"
    assert model in sent[0][0] and "fake-key" not in json.dumps(sent[0][1])
    monkeypatch.delenv("GEMINI_API_KEY")
    p = assistant.paragraph("presentation", c, "gemini")
    assert p.source == "regles" and "GEMINI_API_KEY" in p.notice


# --------------------------------------------------------------------------- #
# Intake: 20 French answers, rules and mocked provider
# --------------------------------------------------------------------------- #

ANSWERS = [
    ("Nom du projet : Aïn Test ; maître d'ouvrage : CRDA.",
     {"nom": "Aïn Test", "maitre_ouvrage": "CRDA"}),
    ("Gouvernorat de Sidi Test, délégation de Oued Demo.",
     {"gouvernorat": "Sidi Test", "delegation": "Oued Demo"}),
    ("La population actuelle est de 1 200 habitants.", {"population": 1200}),
    ("Taux d'accroissement 1,5 % par an sur un horizon de 30 ans.",
     {"taux_croissance": 0.015, "horizon_annees": 30}),
    ("Dotation : 150 litres par habitant et par jour.", {"dotation_l_j": 150}),
    ("Le cheptel consomme 12 m3/j et les équipements 8 m3/j.",
     {"besoin_cheptel_m3_j": 12, "besoin_equipements_m3_j": 8}),
    ("Réserve incendie de 60 m3.", {"reserve_incendie_m3": 60}),
    ("On veut deux cuves.", {"nombre_cuves": "2"}),
    ("Alimentation 18 heures par jour à partir de 22 h.",
     {"heures_alimentation": 18, "debut_alimentation_h": 22}),
    ("La cote du point critique est de 112 m et la pression minimale de 1,5 bar.",
     {"cote_point_critique_m": 112, "pression_min_kpa": 150}),
    ("Les pertes de charge jusqu'au point critique sont de 4 m.", {"pertes_point_critique_m": 4}),
    ("Le terrain naturel est à la cote 98,5 m.", {"cote_tn_m": 98.5}),
    ("Surface disponible : 600 m2.", {"surface_disponible_m2": 600}),
    ("Accès facile pour les camions.", {"acces": "facile"}),
    ("Nappe à 3 m de profondeur.", {"nappe_profondeur_m": 3}),
    ("Sol : contrainte admissible 1,8 bar, étude géotechnique disponible.",
     {"sol_q_adm_kpa": 180, "etude_geotechnique": "oui"}),
    ("Zone sismique : ag = 0,15 g ; vent 0,9 kPa.", {"ag_g": 0.15, "vent_q_kpa": 0.9}),
    ("Sol de classe C, eau moyennement agressive.", {"classe_sol": "C", "agressivite": "moyenne"}),
    ("Type souhaité : château d'eau sur poteaux, béton C30.",
     {"type_souhaite": "columns", "materiaux": "C30"}),
    ("Budget de 250 000 TND, délai de 10 mois.", {"budget_tnd": 250000, "delai_mois": 10}),
]  # fmt: skip


def test_twenty_answers_cover_the_questions():
    asked = {k for _, v in ANSWERS for k in v}
    # every question but volume imposé, plan type and étude réseau
    assert len(ANSWERS) == 20 and len(asked) == len(intake.questions()) - 3 == 31


@pytest.mark.parametrize(("text", "expected"), ANSWERS)
def test_intake_rules(text, expected):
    r = assistant.extract(text)
    assert r.values == pytest.approx(expected) and (r.rejected, r.warnings) == ([], [])
    assert (r.provider, r.model, r.answered_by) == ("rules", None, "règles intégrées")


@pytest.mark.parametrize(("text", "expected"), ANSWERS)
def test_intake_mocked_provider(text, expected, ollama):
    sent = ollama(expected)
    r = assistant.extract(text)
    assert r.values == pytest.approx(expected) and r.rejected == []
    assert (r.provider, r.answered_by) == ("ollama", f"ollama · {MODEL}")
    ((_, body),) = sent
    assert body["messages"][1]["content"] == text
    assert set(body["format"]["properties"]) == {q.id for q in intake.questions()}
    assert "cote_point_critique_m" in body["messages"][0]["content"]  # questions from the YAML


def test_model_values_are_checked(ollama):
    """Real run (N7, llama3 in JSON mode): the model fills every field; only what the answer
    holds is kept, and a value out of range is refused with its reason."""
    ollama({"population": 1500, "pression_min_kpa": 5, "dotation_l_j": 150, "inconnu": 3,
            "classe_sol": "Z", "maitre_ouvrage": "CRDA", "nom": "-", "acces": "facile",
            "materiaux": "indifferent", "agressivite": "faible", "nappe_profondeur_m": 0.0})  # fmt: skip
    r = assistant.extract("Population de 1 200 habitants, dotation 150 L/hab/j, pression 5 kPa.")
    assert r.values == {"dotation_l_j": 150}
    assert set(r.ignored) == {"population", "classe_sol", "maitre_ouvrage", "nom", "acces",
                              "materiaux", "agressivite", "nappe_profondeur_m"}  # fmt: skip
    text = " ".join(r.rejected)
    assert "pression_min_kpa = 5" in text and "hors du domaine" in text
    assert any("inconnu" in w for w in r.warnings) and any("absentes" in w for w in r.warnings)
    ollama({"classe_sol": "C", "maitre_ouvrage": "SONEDE", "type_souhaite": "columns",
            "gouvernorat": "Sidi Test"})  # fmt: skip
    r = assistant.extract("Gouvernorat de Sidi Test, SONEDE, sol de classe C, sur poteaux.")
    assert r.values == {"classe_sol": "C", "maitre_ouvrage": "SONEDE", "type_souhaite": "columns",
                        "gouvernorat": "Sidi Test"} and not r.ignored  # fmt: skip


def test_one_written_number_is_not_given_to_two_questions(ollama):
    """Review N10 (hand run N9, llama3): « sol à 2 bars » was read as the soil AND the minimum
    pressure. A number written once feeds one question only: the one the rules read keeps it,
    the other is set aside with a warning; when both are written, both are kept."""
    ollama({"sol_q_adm_kpa": 200, "pression_min_kpa": 200, "population": 1200})
    r = assistant.extract("Le sol est à 2 bars, 1 200 habitants.")
    assert r.values == {"sol_q_adm_kpa": 200, "population": 1200}
    assert "pression_min_kpa" in r.ignored
    assert any("pression_min_kpa" in w and "2" in w for w in r.warnings), r.warnings
    ollama({"sol_q_adm_kpa": 200, "pression_min_kpa": 200})
    r = assistant.extract("Sol à 2 bars et pression minimale de 2 bars.")
    assert r.values == {"sol_q_adm_kpa": 200, "pression_min_kpa": 200} and not r.ignored
    ollama({"nappe_profondeur_m": 3, "pertes_point_critique_m": 3})  # neither read by the rules
    r = assistant.extract("3 m.")
    assert r.values == {} and set(r.ignored) == {"nappe_profondeur_m", "pertes_point_critique_m"}


def test_rules_ambiguous_answer():
    r = assistant.extract("Réserve incendie de 60 m3 ou de 120 m3.")
    assert "reserve_incendie_m3" not in r.values and r.warnings


def test_dialogue_and_confirmation_table(monkeypatch):
    from hydra_etudes.m12_reservoir import optimise, preliminary

    monkeypatch.setattr(preliminary, "run", lambda *_: pytest.fail("no run before confirmation"))
    monkeypatch.setattr(optimise, "run", lambda *_: pytest.fail("no run before confirmation"))
    first = assistant.next_group({})
    assert first["id"] == "projet" and [q["id"] for q in first["questions"]][0] == "nom"
    turn = assistant.intake_turn("Nom du projet : Aïn Test ; maître d'ouvrage : CRDA.")
    assert turn["answered_by"] == "règles intégrées"
    assert turn["answers"]["nom"]["value"] == "Aïn Test"
    assert "règles intégrées" in turn["answers"]["nom"]["source"]
    assert turn["next_group"]["id"] == "projet"  # gouvernorat... still missing
    turn = assistant.intake_turn("La population actuelle est de 1 200 habitants.",
                                 turn["answers"], asked=["projet"])  # fmt: skip
    assert turn["next_group"]["id"] == "besoin"
    assert "population" not in [q["id"] for q in turn["next_group"]["questions"]]
    table = turn["table"]
    assert not table["errors"] and table["confirmed"] is False and "confirmez" in table["message"]
    rows = {r["id"]: r for r in table["rows"]}
    assert rows["population"]["value"] == "1200 hab" and not rows["population"]["hypothese"]
    assert rows["sol_q_adm_kpa"]["hypothese"] and "DEMO" in rows["sol_q_adm_kpa"]["origin"]
    assert {a["question"] for a in table["assumptions"]} >= {rows["sol_q_adm_kpa"]["question"]}
    assert table["project_yaml"]["besoin"]["population"]["value"] == 1200


# --------------------------------------------------------------------------- #
# Explanations, review, chat: provider and model shown on every answer
# --------------------------------------------------------------------------- #


def test_compact_json_is_small_and_has_units(c):
    assert len(json.dumps(c, ensure_ascii=False)) < 6000
    assert c["finalistes"][0]["cout_global_tnd"] == 171243
    assert c["entrees"]["horizon_annees"] == 25 and c["entrees"]["population_hab"] == 900
    assert "trace" not in c and "variantes" not in c


def test_explain_all_kinds_with_rules(c):
    ps = assistant.explain(c)
    assert [p.kind for p in ps] == CFG["assistant"]["explain"]["order"]
    assert all(p.source == "regles" and p.answered_by == "règles intégrées" for p in ps)


def test_review_sheet(c, ollama):
    ollama({"texte": "La plus petite marge est de 0,002 %."})
    project, _ = intake.load("data/demo/nouveau_reservoir.yaml")
    r = assistant.review(RESULTS, STEPS, project)
    assert [m["id"] for m in r["marges"]] == ["M5.COL.check_MRd", "M6.SOIL.check_pressure"]
    assert [x["id"] for x in r["risques_regles"]] == ["M12.DUR.EXPO"]
    assert len(r["valeurs_demo"]) >= 20 and r["questions"]
    assert r["paragraphe"]["source"] == "ia"
    assert r["paragraphe"]["answered_by"] == f"ollama · {MODEL}"
    ollama({"texte": "La plus petite marge est de 7 %."})
    r = assistant.review(RESULTS, STEPS, project)
    assert r["paragraphe"]["source"] == "regles" and r["paragraphe"]["rejected_numbers"] == ["7 %"]


def test_chat_what_if_proposes_a_change_and_relancer(c, ollama):
    sent = ollama({"sol_q_adm_kpa": 150})
    a = assistant.chat("Que se passe-t-il si le sol est à 1,5 bar ?", c)
    assert a["action"] == "Relancer" and a["proposal"][0]["id"] == "sol_q_adm_kpa"
    assert (a["proposal"][0]["actuel"], a["proposal"][0]["propose"]) == (200, 150)
    assert "Je ne calcule pas" in a["text"] and a["answered_by"] == f"ollama · {MODEL}"
    assert "171" not in a["text"]  # no result number in a what-if answer
    assert len(sent) == 1 and "texte" not in sent[0][1]["format"]["properties"]


def test_chat_question_answered_from_the_results(c, ollama):
    ollama({"texte": "Le type sur poteaux est le moins cher : 171 243 TND en coût global."})
    a = assistant.chat("Pourquoi ce type ?", c)
    assert a["source"] == "ia" and a["action"] is None and a["answered_by"] == f"ollama · {MODEL}"
    ollama({"texte": "Il coûtera 150 000 TND de moins en 2030."})
    a = assistant.chat("Pourquoi ce type ?", c)
    assert a["source"] == "regles" and a["text"] == assistant.rules_text("justification", c)
    assert a["rejected"] and a["answered_by"] == "règles intégrées"


def test_chat_with_rules_only(c):
    a = assistant.chat("Quels sont les risques ?", c)
    assert a["text"] == assistant.rules_text("vigilance", c) and a["provider"] == "rules"
    a = assistant.chat("Et si on change ?", c)
    assert a["action"] is None and "Relancer" in a["text"]


# --------------------------------------------------------------------------- #
# Studio API (rules provider: tests/conftest.py)
# --------------------------------------------------------------------------- #


def test_assistant_api(server):  # noqa: F811
    url, root = server
    folder = root / "nouveau-reservoir-nouveau-reservoir"
    folder.mkdir(exist_ok=True)
    (folder / "results.json").write_text(json.dumps(RESULTS), encoding="utf-8")
    (folder / "trace.json").write_text(json.dumps({"steps": STEPS}), encoding="utf-8")

    status, _, data = fetch(f"{url}/api/assistant/status")
    assert status == 200 and json.loads(data)["answered_by"] == "règles intégrées"
    status, _, data = fetch(f"{url}/api/assistant/questions")
    d = json.loads(data)
    assert status == 200 and len(d["groups"]) == 6 and d["next_group"]["id"] == "projet"
    status, _, data = fetch(f"{url}/api/assistant/intake", {"text": ANSWERS[9][0]})
    d = json.loads(data)
    assert status == 200 and d["reading"]["values"] == ANSWERS[9][1]
    assert d["answered_by"] == "règles intégrées" and d["table"]["rows"]
    status, _, data = fetch(f"{url}/api/assistant/explain", {})
    d = json.loads(data)
    assert status == 200 and len(d["paragraphs"]) == 4
    assert all(p["answered_by"] and p["provider"] == "rules" for p in d["paragraphs"])
    assert d["results"]["entrees"]["horizon_annees"] == 25  # demo intake file found
    status, _, data = fetch(f"{url}/api/assistant/review", {})
    assert status == 200 and json.loads(data)["paragraphe"]["answered_by"]
    status, _, data = fetch(f"{url}/api/assistant/chat",
                            {"question": "Et si la pression minimale est de 2 bars ?"})  # fmt: skip
    d = json.loads(data)
    assert status == 200 and d["action"] == "Relancer" and d["proposal"][0]["propose"] == 200
    assert d["provider"] == "rules" and d["answered_by"] == "règles intégrées"
    for body, code in (({"study": "../secret"}, 422), ({"study": "nouveau-reservoir-absent"}, 404),
                       ({"kinds": ["poeme"]}, 422)):  # fmt: skip
        status, _, data = fetch(f"{url}/api/assistant/explain", body)
        assert status == code and json.loads(data)["detail"]
    status, _, _ = fetch(f"{url}/api/assistant/chat", {"question": " "})
    assert status == 422


def test_one_letter_choice_needs_the_rules(ollama):
    """« à » is not the soil class A: a one-letter choice is kept only if the rules read it."""
    ollama({"classe_sol": "A", "nappe_profondeur_m": 3})
    r = assistant.extract("La nappe est à 3 m de profondeur.")
    assert r.values == {"nappe_profondeur_m": 3} and r.ignored == ["classe_sol"]
