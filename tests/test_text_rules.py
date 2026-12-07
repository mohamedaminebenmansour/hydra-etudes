"""Rules parser (text_rules.py): French and English sentences with the fields a reader expects."""

import sys

import pytest

from hydra_etudes import ai_layer, text_rules
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput

DEMO = load_config("ui_fr")["demo_project"]
P, D, V, H = "population", "dotation_l_per_day", "tank_volume_m3", "tower_height_m"
G, U, S, Q = "ground_level_m", "critical_user_level_m", "support_type", "soil_q_adm_kpa"
W, AG, C, N = "wind_q_kpa", "seismic_ag_g", "soil_class", "project_name"

SENTENCES = [
    ("château d'eau 150 m3 à 25 m, village de 1200 habitants, sol 2 bars, zone sismique moyenne, "
     "vent 0.7 kPa", {V: 150, H: 25, P: 1200, Q: 200, AG: 0.10, W: 0.7}),
    ("Château d'eau 150 m3 à 25 m pour 1200 habitants, sol 2 bars, sismicité moyenne",
     {V: 150, H: 25, P: 1200, Q: 200, AG: 0.10}),
    # units and number formats
    ("Réservoir de 1 000 m³ sur fût de 18,5 m, 12\u202f500 hab., portance 0,25 MPa",
     {V: 1000, H: 18.5, S: "shaft", P: 12500, Q: 250}),
    ("Cuve de 200 mètres cubes, hauteur 30 mètres, 1.500 habitants, dotation de 150 l/hab/j",
     {V: 200, H: 30, P: 1500, D: 150}),
    ("120 litres par jour et par habitant, population : 2400", {D: 120, P: 2400}),
    ("Village de Beni Khalled, capacité 150000 litres", {N: "Beni Khalled", V: 150}),
    ("Zone de forte sismicité, vent de 70 daN/m², contrainte admissible du sol 20 t/m2",
     {AG: 0.20, W: 0.7, Q: 200}),
    ("0,7 kPa de vent et 2 bars pour le sol", {W: 0.7, Q: 200}),
    ("Sol de classe C, séisme ag 1,5 m/s2", {C: "C", AG: 0.1529}),  # 1.5 / 9.81
    ("SOL A 2 BARS, CHATEAU D'EAU DE 100 M3 A 20 M", {Q: 200, V: 100, H: 20}),  # not class A
    ("Sol à 2 bars, sol B, accélération 0.25g", {Q: 200, C: "B", AG: 0.25}),
    # levels, heights and the other lengths
    ("terrain à la cote 52 m, usager le plus haut à 55 m, fût de 18 m",
     {G: 52, U: 55, H: 18, S: "shaft"}),
    ("Cote du terrain naturel 102,50 m NGF, cote de l'usager critique : 98,2", {G: 102.5, U: 98.2}),
    ("hauteur d'eau 3 m, hauteur sous cuve 24 m, fût de 6 m de diamètre", {H: 24, S: "shaft"}),
    ("Hauteur sol - fond de cuve : 21 m", {H: 21}),
    ("Forage à 120 m, conduite de 800 m, usager le plus éloigné à 500 m", {}),
    # numbers that are something else
    ("Cuve 150 m3 dont 30 m3 de réserve incendie, débit 20 m3/h", {V: 150}),
    ("Cuve 150 m3, réserve incendie 30 m3, pression de service 3 bars", {V: 150}),
    ("Béton de classe C25/30, acier 500 MPa, hauteur 22 m", {H: 22}),
    ("10 personnes par foyer, 100 hab/km2, population de 2 millions", {}),
    # words
    ("Château d'eau sur poteaux, 25 m de haut, sans séisme", {S: "columns", H: 25, AG: 0}),
    ("Vent fort, sismicité faible", {AG: 0.05}),
    ("sismicité : moyenne (0,12 g)", {AG: 0.12}),  # the number wins
    ("Nom du projet : Aïn Salah Nord, capacité 300 m3", {N: "Aïn Salah Nord", V: 300}),
    # unknown words are ignored, never guessed
    ("Je voudrais un joli château d'eau bleu pour 2040", {}),
    ("zone sismique 2, sol argileux, vent 120 km/h", {}),
    # English
    ("Water tower 250 m3, 20 m high, 3,000 inhabitants, soil 150 kPa, low seismicity strong wind, "
     "soil class D", {V: 250, H: 20, P: 3000, Q: 150, AG: 0.05, C: "D"}),
]  # fmt: skip


@pytest.mark.parametrize(("text", "expected"), SENTENCES, ids=[t[:40] for t, _ in SENTENCES])
def test_sentence(text, expected):
    values, ambiguous = text_rules.read(text)
    assert ambiguous == [] and set(values) == set(expected)
    for name, value in expected.items():
        assert values[name] == (value if isinstance(value, str) else pytest.approx(value, rel=1e-3))


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ("Sol entre 2 et 3 bars, hauteur 20 à 25 m, 1000 à 1200 habitants", {Q, H, P}),
        ("réservoir 150 m3 et 200 m3", {V}),
        ("sismicité moyenne à forte", {AG}),
        ("fût ou poteaux", {S}),
    ],
)
def test_several_values_are_not_chosen(text, fields):
    values, ambiguous = text_rules.read(text)
    assert values == {} and set(ambiguous) == fields


def test_missing_fields_are_listed_as_assumptions():
    parsed = ai_layer.parse_request(
        "Château d'eau 150 m3 à 25 m pour 1200 habitants, sol 2 bars, sismicité moyenne", "rules"
    )
    read = {V: 150, H: 25, P: 1200, Q: 200, AG: 0.10}
    assert parsed.project == ProjectInput(**{**DEMO, **read})
    assert set(parsed.assumptions) == set(DEMO) - set(read)
    assert (parsed.provider, parsed.notice) == ("rules", None)
    assert len(parsed.warnings) == 1 and "DEMO" in parsed.warnings[0]


def test_ambiguous_field_is_told_and_takes_the_default():
    parsed = ai_layer.parse_request("1200 habitants, sol entre 2 et 3 bars", "rules")
    assert parsed.project.soil_q_adm_kpa == DEMO[Q] and Q in parsed.assumptions
    assert "Contrainte admissible du sol" in parsed.warnings[0]


def test_impossible_value_and_empty_text():
    for text, word in (("population -5 habitants", "supérieur à 0"), ("Bonjour", "Aucune donnée")):
        with pytest.raises(ai_layer.AiError) as e:
            ai_layer.parse_request(text, "rules")
        assert e.value.status == 422 and word in str(e.value)


def test_shipped_provider_is_local_ollama_with_rules_fallback(monkeypatch):
    """V7: config/ai.yaml ships Ollama (local, private); never a coder or ':cloud' model; when
    Ollama does not answer, the rules read the text and a visible notice says so."""
    from urllib.error import URLError

    cfg = load_config("ai")
    assert cfg["provider"] == "ollama" and cfg["timeout_s"] == 120
    o = cfg["ollama"]
    assert o["url"].startswith("http://localhost:11434") and o["temperature"] == 0.1
    assert o["json_output"] is True and o["model"] in o["models_preference"]
    for model in [o["model"], *o["models_preference"]]:
        assert "coder" not in model and not model.endswith(":cloud")
    monkeypatch.setattr(ai_layer, "configured", lambda: "ollama")

    def down(*_):
        raise URLError("refused")

    monkeypatch.setattr(ai_layer, "_post", down)
    parsed = ai_layer.parse_request("1200 habitants")
    assert parsed.provider == "rules" and parsed.project.population == 1200
    assert parsed.notice and "règles intégrées" in parsed.notice.lower()


def test_rules_are_the_test_default_and_use_no_network(monkeypatch):
    assert ai_layer.configured() == "rules"  # tests/conftest.py; shipped provider: see below
    monkeypatch.setattr("socket.socket.connect", lambda *_: pytest.fail("network used"))
    monkeypatch.setitem(sys.modules, "anthropic", None)  # an import would fail
    assert ai_layer.parse_request("1200 habitants").project.population == 1200
