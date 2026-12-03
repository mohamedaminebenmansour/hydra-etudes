"""Text -> ProjectInput: the real SDK on a fake transport. No test calls the Claude API."""

import json
import re
from pathlib import Path

import anthropic
import httpx2
import pytest
from streamlit.testing.v1 import AppTest

from hydra_etudes import ai_layer
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput
from test_api import fetch, server  # noqa: F401  (fixture: a running Studio server)

SRC = Path(ai_layer.__file__).parent
DEMO = load_config("ui_fr")["demo_project"]
TEXT = "Château d'eau de 150 m3 à Aïn Test, fût de 18 m, sol à 2,5 bars."
READ = {"project_name": "Aïn Test", "tank_volume_m3": 150, "tower_height_m": 18,
        "support_type": "shaft", "soil_q_adm_kpa": 250}  # fmt: skip
KEY = "sk-ant-test-not-a-real-key"


def tool_use(values):
    return {"type": "tool_use", "id": "toolu_1", "name": ai_layer.TOOL_NAME, "input": values}


def message(*content, stop_reason="tool_use"):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": list(content), "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}  # fmt: skip


def fake_client(answer, status=200, sent=None):
    """SDK client whose transport returns `answer` (dict, text or exception) and fills `sent`."""

    def handle(request):
        if sent is not None:
            sent.append(json.loads(request.content))
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return httpx2.Response(status, text=answer, headers={"content-type": "text/html"})
        return httpx2.Response(status, json=answer)

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    return anthropic.Anthropic(api_key=KEY, http_client=http, max_retries=0)


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv(ai_layer.KEY_VARIABLE, raising=False)


@pytest.fixture
def claude(monkeypatch):
    """Set a key and the answer of the model; returns the list of the requests sent."""
    sent = []

    def answer(content, **kw):
        monkeypatch.setenv(ai_layer.KEY_VARIABLE, KEY)
        monkeypatch.setattr(ai_layer, "make_client", lambda: fake_client(content, sent=sent, **kw))
        return sent

    return answer


def test_missing_values_are_demo_defaults():
    # the sentence of the model is ignored, whatever numbers it gives
    note = {"type": "text", "text": "Le radier fera 9 m et coûtera 100 000 TND."}
    parsed = ai_layer.parse_request(TEXT, fake_client(message(note, tool_use(READ))))
    assert parsed.project == ProjectInput(**{**DEMO, **READ})
    assert parsed.assumptions == [
        "population", "dotation_l_per_day", "ground_level_m", "critical_user_level_m",
        "wind_q_kpa", "seismic_ag_g", "soil_class"]  # fmt: skip
    assert parsed.warnings == []


def test_request_sent():
    """Strict tool made of the ProjectInput fields only; no forced tool (refused by the model)."""
    sent = []
    ai_layer.parse_request(f"  {TEXT}\n", fake_client(message(tool_use(READ)), sent=sent))
    (body,) = sent
    assert body["messages"] == [{"role": "user", "content": TEXT}]
    assert body["model"] == load_config("ai")["model"]
    assert body["tool_choice"]["type"] == "auto" and "thinking" not in body
    (tool,) = body["tools"]
    schema = tool["input_schema"]
    assert tool["strict"] is True and schema["additionalProperties"] is False
    assert set(schema["properties"]) == set(ProjectInput.model_fields) == set(DEMO)
    assert schema["required"] == []
    assert schema["properties"]["soil_class"]["enum"] == ["A", "B", "C", "D", "E"]
    for prop in schema["properties"].values():  # bounds are not accepted in a strict tool
        assert set(prop) <= {"type", "enum", "description"} and "type" in prop


def test_zero_is_a_value_and_null_is_not():
    values = {"seismic_ag_g": 0, "population": None}
    parsed = ai_layer.parse_request("Sans séisme.", fake_client(message(tool_use(values))))
    assert parsed.project.seismic_ag_g == 0 and "seismic_ag_g" not in parsed.assumptions
    assert parsed.project.population == DEMO["population"] and "population" in parsed.assumptions


def test_warnings():
    values = {"ground_level_m": 95, "support_type": "columns"}
    parsed = ai_layer.parse_request("x", fake_client(message(tool_use(values))))
    assert len(parsed.warnings) == 2
    assert "cotes" in parsed.warnings[0] and "poteaux" in parsed.warnings[1]


def test_impossible_values_are_explained():
    with pytest.raises(ai_layer.AiError) as e:
        ai_layer.parse_request("x", fake_client(message(tool_use({"population": -5}))))
    assert e.value.status == 422
    assert "Population (habitants) : doit être supérieur à 0" in e.value.messages
    # ground 50 + tower 20 = 70 m < critical user 105 m of the demo: the default is named
    with pytest.raises(ai_layer.AiError) as e:
        ai_layer.parse_request("x", fake_client(message(tool_use({"ground_level_m": 50}))))
    assert "Cote de l'usager critique (m) = 105" in e.value.messages[-1]
    # a field that is not an input (a result) is never accepted
    with pytest.raises(ai_layer.AiError) as e:
        ai_layer.parse_request("x", fake_client(message(tool_use({**READ, "raft_d_m": 9}))))
    assert "raft_d_m : champ inconnu" in e.value.messages


ERROR = {"type": "error", "error": {"type": "x", "message": f"secret {KEY}"}}
SENTENCE = {"type": "text", "text": "Bonjour"}


@pytest.mark.parametrize(
    ("answer", "http", "status", "text"),
    [
        (ERROR, 401, 502, "refusée"),
        (ERROR, 403, 502, "refusée"),
        (ERROR, 400, 502, "code 400"),
        (ERROR, 429, 503, "saturé"),
        (ERROR, 529, 503, "saturé"),
        (httpx2.ConnectError("no network"), 0, 503, "connexion internet"),
        (httpx2.ReadTimeout("slow"), 0, 503, "connexion internet"),
        ("<html>proxy</html>", 200, 502, "Reformulez"),
        (message(SENTENCE, stop_reason="end_turn"), 200, 502, "Reformulez"),
        (message(stop_reason="refusal"), 200, 502, "Reformulez"),
        (message(tool_use({"population": 9}), stop_reason="max_tokens"), 200, 502, "Reformulez"),
        (message(tool_use({})), 200, 422, "Aucune donnée"),
    ],
)
def test_errors_in_french_without_the_key(answer, http, status, text, caplog):
    with pytest.raises(ai_layer.AiError) as e:
        ai_layer.parse_request("x", fake_client(answer, http))
    assert e.value.status == status and text in str(e.value)
    assert KEY not in str(e.value) and KEY not in caplog.text


def test_text_is_checked_before_any_call():
    for text in ("  \n", "a" * (load_config("ai")["max_text_chars"] + 1)):
        with pytest.raises(ai_layer.AiError) as e:
            ai_layer.parse_request(text)  # no client: a call would fail with another message
        assert e.value.status == 422


def test_key_comes_from_the_environment(monkeypatch):
    assert "ANTHROPIC_API_KEY" in ai_layer.unavailable()
    for value, status in ((None, 503), ("  ", 503), ("clé-é", 502), ("a\nb", 502)):
        if value is not None:
            monkeypatch.setenv(ai_layer.KEY_VARIABLE, value)
        with pytest.raises(ai_layer.AiError) as e:
            ai_layer.make_client()
        assert e.value.status == status
    monkeypatch.setenv(ai_layer.KEY_VARIABLE, f" {KEY}\n")
    client = ai_layer.make_client()
    assert client.api_key == KEY and client.timeout == load_config("ai")["timeout_s"]
    assert ai_layer.unavailable() is None


def test_engine_never_uses_the_llm():
    users = {f.name for f in SRC.rglob("*.py") if "ai_layer" in f.read_text(encoding="utf-8")}
    assert users - {"ai_layer.py"} == {"api.py", "app.py"}
    imports = re.compile(r"^\s*(import|from) anthropic", re.M)
    assert [f.name for f in SRC.rglob("*.py") if imports.search(f.read_text(encoding="utf-8"))] == [
        "ai_layer.py"
    ]


def test_input_text_is_not_rounded():
    assert ui.input_text("tank_volume_m3", 1234.56) == f"1{ui.NBSP}234,56"
    assert ui.input_text("population", 900) == "900"
    assert ui.input_text("seismic_ag_g", 0.0) == "0"
    assert ui.input_text("support_type", "shaft") == "Fût en béton armé"


# --------------------------------------------------------------------------- #
# Studio API and Streamlit page
# --------------------------------------------------------------------------- #


def test_studio_without_a_key(server):  # noqa: F811
    url = server[0]
    form = json.loads(fetch(f"{url}/api/form")[2])
    assert form["project"] == DEMO and "ANTHROPIC_API_KEY" in form["ai"]["unavailable"]
    status, _, data = fetch(f"{url}/api/describe", {"text": TEXT})
    assert status == 503 and json.loads(data)["detail"] == [form["ai"]["unavailable"]]


def test_studio_describe(server, claude, monkeypatch):  # noqa: F811
    url = server[0]
    claude(message(tool_use(READ)))
    monkeypatch.setattr(ui, "launch", lambda *_: pytest.fail("no run before the confirmation"))
    _, _, form = fetch(f"{url}/api/form")
    assert json.loads(form)["ai"]["unavailable"] is None and KEY.encode() not in form
    status, _, data = fetch(f"{url}/api/describe", {"text": TEXT})
    d = json.loads(data)
    assert status == 200 and KEY.encode() not in data
    assert set(d) == {"project", "inputs", "warnings"}
    assert d["project"] == {**DEMO, **READ}
    assert {r["field"] for r in d["inputs"] if not r["assumed"]} == set(READ)
    soil = next(r for r in d["inputs"] if r["field"] == "soil_q_adm_kpa")
    assert (soil["label"], soil["text"]) == ("Contrainte admissible du sol (kPa)", "250")


def _app():
    return AppTest.from_file(str(SRC / "app.py"), default_timeout=60).run()


def test_app_without_a_key():
    at = _app()
    assert not at.exception and at.text_area(key="ai_text").disabled
    assert any("ANTHROPIC_API_KEY" in i.value for i in at.info)
    assert at.number_input(key="in_population").value == DEMO["population"]


def test_app_confirmation(claude, monkeypatch):
    """Nothing runs until the user confirms; then the form has the same values as the run."""
    runs = []

    def launch(project):
        runs.append(project)
        raise NotImplementedError  # the run itself is tested in test_app

    monkeypatch.setattr(ui, "launch", launch)
    sent = claude(message(tool_use(READ)))
    at = _app()
    at.text_area(key="ai_text").set_value(TEXT).run()
    assert sent == []
    at.button(key="ai_read").click().run()
    assert not at.exception and len(sent) == 1 and runs == []
    read, assumed = (t.value for t in at.dataframe)
    assert len(read) == len(READ) and len(assumed) == len(DEMO) - len(READ)
    assert at.number_input(key="in_tank_volume_m3").value == DEMO["tank_volume_m3"]
    at.button(key="ai_confirm").click().run()
    assert not at.exception and runs == [ProjectInput(**{**DEMO, **READ})]
    assert at.number_input(key="in_tank_volume_m3").value == 150
    assert at.text_input(key="in_project_name").value == "Aïn Test"
    assert not at.warning  # no Streamlit message about a default value set twice
    at.run()
    assert len(runs) == 1 and len(sent) == 1  # a redraw starts nothing


def test_app_edit_cancel_and_changed_text(claude, monkeypatch):
    monkeypatch.setattr(ui, "launch", lambda p: pytest.fail("not confirmed"))
    claude(message(tool_use({**READ, "project_name": "A" * 100})))
    at = _app()
    at.text_area(key="ai_text").set_value(TEXT).run()
    at.button(key="ai_read").click().run()
    at.button(key="ai_cancel").click().run()
    assert not at.dataframe and at.number_input(key="in_tower_height_m").value == 20
    at.button(key="ai_read").click().run()
    assert at.dataframe
    at.text_area(key="ai_text").set_value("Autre texte").run()
    assert not at.dataframe  # read in the former text
    at.button(key="ai_read").click().run()
    at.button(key="ai_edit").click().run()
    assert not at.exception and at.number_input(key="in_tower_height_m").value == 18


def test_app_error(claude):
    claude(ERROR, status=401)
    at = _app()
    at.text_area(key="ai_text").set_value(TEXT).run()
    at.button(key="ai_read").click().run()
    assert not at.exception and "refusée" in at.error[0].value
