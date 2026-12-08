"""N9 Studio group « Nouveau réservoir » (spec_M12 §4, spec_M12_llm_gratuit §5): routes
/api/reservoir/..., their JSON contract, the message without results, only the study folders and
files on disk can be reached, foreign host refused, assistant answers name their provider (rules
only: conftest forces them, no network, no model), « Relancer » only on a JSON POST (fake launcher:
no process), the views and the Présentation chapter (60 s, stored results only).

The contract tests read a copy of outputs/nouveau-reservoir-nouveau-reservoir/ (written by
`python -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml`); skipped without it."""

import http.client
import json
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
import uvicorn
import yaml

from hydra_etudes import api
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import studio as st

ROOT = Path(__file__).resolve().parents[1]
NAME = "nouveau-reservoir-nouveau-reservoir"
SOURCE = ROOT / "outputs" / NAME
HAS_RUN = (SOURCE / "results.json").is_file() and (SOURCE / "trace.json").is_file()
needs_run = pytest.mark.skipif(not HAS_RUN, reason="outputs of the nouveau-reservoir demo absent")
T = load_config("ui_fr")["reservoir"]
JS = api.STUDIO_DIR / "js"


class FakeProcess:
    """Stands for the CLI process of « Relancer »: running until `code` is set."""

    def __init__(self) -> None:
        self.code = None

    def poll(self):
        return self.code


@pytest.fixture(scope="module")
def roots(tmp_path_factory):
    """(empty output root, output root with a copy of the demo study + a stray file)."""
    empty = tmp_path_factory.mktemp("empty")
    full = tmp_path_factory.mktemp("full")
    if HAS_RUN:
        dest = full / NAME
        dest.mkdir()
        for f in SOURCE.iterdir():
            if f.is_file():
                shutil.copy2(f, dest / f.name)
        (dest / "secret.json").write_text('{"TOPSECRET": 1}', encoding="utf-8")
    (full / "secret.txt").write_text("TOPSECRET", encoding="utf-8")
    return empty, full


launched: list[tuple[Path, Path, Path, FakeProcess]] = []


def fake_launch(path, out_root, log):
    proc = FakeProcess()
    launched.append((Path(path), Path(out_root), Path(log), proc))
    Path(log).write_text("PROTOTYPE\n", encoding="utf-8")
    return proc


def _serve(root):
    app = api.create_app(root, root / "validation", reservoir_launch=fake_launch)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    return srv, thread, srv.servers[0].sockets[0].getsockname()[1]


@pytest.fixture(scope="module")
def ports(roots):
    servers = [_serve(r) for r in roots]
    yield [p for _, _, p in servers]
    for srv, thread, _ in servers:
        srv.should_exit = True
        thread.join(10)


def ask(port, path, body=None, host=None, kind="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    headers = {"Host": host or f"127.0.0.1:{port}", "Content-Type": kind}
    data = None if body is None else (body if isinstance(body, str) else json.dumps(body))
    c.request("POST" if body is not None else "GET", path, data, headers)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


# ---- without results ----


def test_no_outputs_message_and_command(ports):
    status, data = ask(ports[0], "/api/reservoir")
    d = json.loads(data)
    assert status == 200 and d["studies"] == []
    assert d["messages"] == [T["messages"]["none"], T["messages"]["run_hint"]]
    assert d["commands"] == ["python -m hydra_etudes nouveau-reservoir data/demo/nouveau_reservoir.yaml"]
    assert d["prototype"].startswith("PROTOTYPE") and d["questions"]["lead"]
    status, data = ask(ports[0], f"/api/reservoir/{NAME}/study")
    d = json.loads(data)
    assert status == 404 and d["commands"] == [st.command()]
    assert d["detail"] == [T["messages"]["no_results"].format(name=NAME)]


# ---- contract ----


@pytest.mark.timing
@needs_run
def test_index_and_contract(ports, roots):
    st.clear_cache()
    status, data = ask(ports[1], "/api/reservoir")
    idx = json.loads(data)
    assert status == 200 and [s["name"] for s in idx["studies"]] == [NAME] and not idx["commands"]
    t0 = time.perf_counter()
    status, data = ask(ports[1], f"/api/reservoir/{NAME}/study")
    first_s = time.perf_counter() - t0
    d = json.loads(data)
    assert status == 200
    assert set(d) == {"meta", "results", "elements", "columns", "geometry", "day", "review",
                      "paragraphs", "files", "steps"}  # fmt: skip
    trace = json.loads((SOURCE / "trace.json").read_text(encoding="utf-8"))["steps"]
    results = json.loads((SOURCE / "results.json").read_text(encoding="utf-8"))
    assert len(d["steps"]) == len(trace) == d["meta"]["n_steps"]
    checks = [s for s in trace if s["check"]]
    assert d["meta"]["checks_ok"] + d["meta"]["checks_ko"] == len(checks)
    assert d["meta"]["checks_ok"] == sum(1 for s in checks if s["check"]["ok"])
    # values = the files, unchanged (no engineering in the Studio)
    assert d["results"]["nombre"] == results["nombre"]
    assert d["results"]["finalistes"][0]["cout_global"] == results["finalistes"][0]["cout_global"]
    assert all("cle" not in r for r in d["results"]["variantes"])
    assert all(set(s) >= {"id", "formula", "value", "links", "title_fr"} for s in d["steps"].values())
    # elements of the 3D view: levels and sizes = inputs of the M2 steps, checks exist
    for e in d["elements"]:
        a = d["steps"][f"M2.EL.{e['name']}.A"]
        assert e["dims"] == a["inputs"] and e["z0"] == d["steps"][f"M2.EL.{e['name']}.z"]["inputs"]["z_b"]
        assert all(d["steps"][c]["check"] for c in e["checks"])
        assert e["shape"] in {"disc", "annulus", "shaft", "columns", "ring", "radial", "ring_raft",
                              "footings", "partition"}  # fmt: skip
    if results["finalistes"] and results["finalistes"][0]["type"] == "columns":
        names = {e["name"] for e in d["elements"]}
        assert {"columns", "roof", "wall"} <= names and any(n.startswith("bracing_") for n in names)
        assert d["columns"]["r_base"] > 0
    # 24 h of the adopted tank, from the M11 steps
    assert len(d["day"]["hours"]) == 24 and all(d["steps"][i["V"]]["value"] == v
                                                for i, v in zip(d["day"]["ids"], d["day"]["V"]))  # fmt: skip
    # texts of the rules, stored results only: the provider is named
    assert d["review"]["paragraphe"]["answered_by"] == "règles intégrées"
    assert all(p["answered_by"] == "règles intégrées" for p in d["paragraphs"])
    assert d["meta"]["presentation"] == T["presentation"] and d["meta"]["labels"] == T["views"]
    assert [f["name"] for f in d["files"]] == [f["name"] for f in T["files"]
                                               if (SOURCE / f["name"]).is_file()]  # fmt: skip
    # cached until a file of the folder changes
    t0 = time.perf_counter()
    assert json.loads(ask(ports[1], f"/api/reservoir/{NAME}/study")[1]) == d
    assert time.perf_counter() - t0 < max(first_s, 0.5)
    folder = roots[1] / NAME
    key = str(folder.resolve())
    assert key in st._cache
    (folder / "results.json").touch()
    sig = st._signature(folder)
    st.study_contract(NAME, roots[1])
    assert st._cache[key][0] == sig


@needs_run
def test_files_and_previews(ports):
    for f in T["files"]:
        if not (SOURCE / f["name"]).is_file():
            continue
        status, data = ask(ports[1], f"/api/reservoir/{NAME}/files/{f['name']}")
        assert status == 200 and data == (SOURCE / f["name"]).read_bytes()
    status, data = ask(ports[1], f"/api/reservoir/{NAME}/preview/fiche_revue.docx")
    d = json.loads(data)
    assert status == 200 and d["type"] == "docx" and d["blocks"]
    assert any(b["kind"] == "heading" or b["kind"] == "p" for b in d["blocks"])
    status, data = ask(ports[1], f"/api/reservoir/{NAME}/preview/annexes_reservoir.xlsx")
    assert status == 200 and json.loads(data)["type"] == "sheet"


BAD = ["inconnu", "..", "../outputs", "..\\x", NAME + "/..", "%2e%2e%2f", "secret.txt",
       "C:\\Windows\\win.ini", "nouveau-reservoir-", "nouveau-reservoir-../x", " "]  # fmt: skip


@pytest.mark.parametrize("name", BAD)
def test_only_study_folders(ports, name):
    at = quote(name, safe="")
    for port in ports:
        for path in (f"/api/reservoir/{at}/study", f"/api/reservoir/{at}/files/results.json",
                     f"/api/reservoir/{at}/preview/results.json"):  # fmt: skip
            status, data = ask(port, path)
            assert status in (404, 405) and b"TOPSECRET" not in data, path


@needs_run
@pytest.mark.parametrize("file", ["secret.json", "../secret.txt", "..\\secret.txt", "..",
                                  "trace.json/../secret.json", "ranking.csv.bak", "absent.docx"])  # fmt: skip
def test_only_listed_files(ports, file):
    for at in (quote(file, safe=""), quote(file)):
        for kind in ("files", "preview"):
            status, data = ask(ports[1], f"/api/reservoir/{NAME}/{kind}/{at}")
            assert status == 404 and b"TOPSECRET" not in data, (kind, file)


def test_other_host_is_refused(ports):
    for path in ("/api/reservoir", f"/api/reservoir/{NAME}/study", "/api/reservoir/run"):
        assert ask(ports[1], path, host="evil.example")[0] == 400
    assert ask(ports[1], "/api/reservoir/run", {}, host="evil.example")[0] == 400


# ---- assistant: provider and model on every answer (rules only in the tests) ----


@needs_run
def test_assistant_answers_carry_answered_by(ports):
    p = ports[1]
    status, data = ask(p, "/api/assistant/chat", {"study": NAME, "question": "Pourquoi ce type ?"})
    d = json.loads(data)
    assert status == 200 and d["answered_by"] == "règles intégrées" and d["provider"] == "rules"
    assert d["text"] and d["proposal"] is None
    status, data = ask(p, "/api/assistant/chat",
                       {"study": NAME, "question": "Et si le sol est à 1,5 bar ?"})  # fmt: skip
    d = json.loads(data)
    assert status == 200 and d["answered_by"] == "règles intégrées"
    assert d["action"] == "Relancer" and d["proposal"][0]["id"] == "sol_q_adm_kpa"
    assert d["proposal"][0]["propose"] == pytest.approx(150.0)  # 1,5 bar read, not computed
    status, data = ask(p, "/api/assistant/explain", {"study": NAME, "kinds": ["justification"]})
    assert status == 200 and all(x["answered_by"] for x in json.loads(data)["paragraphs"])
    status, data = ask(p, "/api/assistant/review", {"study": NAME})
    assert status == 200 and json.loads(data)["paragraphe"]["answered_by"] == "règles intégrées"
    status, data = ask(p, "/api/assistant/intake", {"text": "900 habitants", "answers": {}, "asked": []})
    d = json.loads(data)
    assert status == 200 and d["answered_by"] == "règles intégrées" and d["reading"]["answered_by"]
    assert d["reading"]["values"]["population"] == 900 and not d["table"]["confirmed"]
    assert ask(p, "/api/assistant/questions")[0] == 200


# ---- « Relancer »: only an explicit JSON POST starts the CLI (fake launcher here) ----


def test_run_only_on_json_post(ports, roots):
    p = ports[0]
    launched.clear()
    assert json.loads(ask(p, "/api/reservoir/run")[1])["running"] is False
    assert ask(p, "/api/reservoir/run", "x=1", kind="application/x-www-form-urlencoded")[0] == 415
    assert ask(p, "/api/reservoir/run", "{", kind="application/json")[0] == 422
    assert not launched  # GETs and refused POSTs start nothing
    status, data = ask(p, "/api/reservoir/run", {})
    d = json.loads(data)
    assert status == 200 and d["running"] and d["study"] == NAME
    assert launched[-1][0] == ROOT / T["demo_input"] and launched[-1][1] == roots[0]
    assert ask(p, "/api/reservoir/run", {})[0] == 409  # one run at a time
    assert json.loads(ask(p, "/api/reservoir/run")[1])["running"]
    launched[-1][3].code = 0  # the fake run ends
    d = json.loads(ask(p, "/api/reservoir/run")[1])
    assert not d["running"] and d["returncode"] == 0 and d["message"] == T["messages"]["done"].format(study=NAME)
    status, data = ask(p, "/api/reservoir/run", {"base": NAME, "changes": {"sol_q_adm_kpa": 150}})
    d = json.loads(data)
    # « what if »: a copy of the input with the proposed change, then the same CLI
    assert status == 200 and d["study"] == f"{NAME}-si"
    path = launched[-1][0]
    assert path.parent == roots[0] / T["inputs_folder"] and path.name == "nouveau_reservoir_si.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert raw["site"]["sol_q_adm_kpa"] == {"value": 150, "origin": "user",
                                            "source": T["messages"]["source_change"]}  # fmt: skip
    assert raw["besoin"]["population"]["value"] == 900  # the rest of the demo input is kept
    launched[-1][3].code = 0
    # refused changes: unknown question, value out of range; nothing launched
    n = len(launched)
    assert ask(p, "/api/reservoir/run", {"base": NAME, "changes": {"inconnu": 1}})[0] == 422
    assert ask(p, "/api/reservoir/run", {"base": NAME, "changes": {"sol_q_adm_kpa": -5}})[0] == 422
    assert ask(p, "/api/reservoir/run", {"base": "nouveau-reservoir-absent", "changes": {"sol_q_adm_kpa": 150}})[0] == 404
    assert len(launched) == n


# ---- views and Présentation ----

VIEWS = {  # route path -> (file, key of ui_fr.yaml reservoir.views)
    "nouveau-reservoir-questions": ("nrquestions.js", "questions"),
    "nouveau-reservoir-besoin": ("nrbesoin.js", "besoin"),
    "nouveau-reservoir-types": ("nrtypes.js", "types"),
    "nouveau-reservoir-variantes": ("nrvariantes.js", "variantes"),
    "nouveau-reservoir-comparaison": ("nrcomparaison.js", "comparaison"),
    "nouveau-reservoir-retenue": ("nrretenue.js", "retenue"),
    "nouveau-reservoir-sensibilite": ("nrsensibilite.js", "sensibilite"),
    "nouveau-reservoir-risques": ("nrrisques.js", "risques"),
    "nouveau-reservoir-revue": ("nrrevue.js", "revue"),
    "nouveau-reservoir-livrables": ("nrlivrables.js", "livrables"),
}


def test_views_registered_and_served(ports):
    app = (JS / "app.js").read_text(encoding="utf-8")
    for path, (file, key) in VIEWS.items():
        assert re.search(rf'path: "{path}",[^\n]*reservoir: true', app), path
        text = (JS / "views" / file).read_text(encoding="utf-8")
        assert f'reservoirView("{key}", draw' in text and key in T["views"]
        assert "insertAdjacentHTML" not in text
        for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
            assert not (value.startswith("`") and "${" in value), (file, value)
        status, _ = ask(ports[0], f"/js/views/{file}")
        assert status == 200
    for file in ("nrstudy.js", "nrassistant.js"):
        assert ask(ports[0], f"/js/views/{file}")[0] == 200
    assert ask(ports[0], "/js/viz/reservoir3d.js")[0] == 200
    assert 'group: "Nouveau réservoir"' in app and "setReservoirScope(Boolean(route.reservoir))" in app


def test_assistant_panel_shows_provider_and_waits():
    """Every answer shows answered_by and the notice; a waiting state with the 1 min hint; « what
    if » = the proposed change + « Relancer » (an explicit click), never a number of the AI."""
    text = (JS / "views" / "nrassistant.js").read_text(encoding="utf-8")
    assert "a.answered_by" in text and "a.notice" in text and "A.waiting_hint" in text
    assert 'data-run="changes"' in text and "a.proposal" in text
    assert "getAssistantStatus" in text and 'panel.addEventListener("toggle"' in text
    a = T["assistant"]
    assert "1 min" in a["waiting_hint"] and "{by}" in a["by"]
    shared = (JS / "views" / "nrstudy.js").read_text(encoding="utf-8")
    assert "assistantPanel(" in shared and "PROTOTYPE" in shared


PRESENTATION = JS / "views" / "presentation.js"
SCENE = re.compile(r'\{ title: "([^"]+)", path: "([a-z-]+)", seconds: (\d+),(.*?)(?=\n  \{ title: |\n\];)', re.S)


def test_presentation_chapter_60_s():
    text = PRESENTATION.read_text(encoding="utf-8")
    block = text[text.index("const SCENES = [") : text.index("\n];") + 3]
    scenes = [(t, p, int(s), "reservoir: true" in rest) for t, p, s, rest in SCENE.findall(block)]
    chapter = [s for s in scenes if s[3]]
    assert [p for _, p, _, _ in chapter] == [
        "nouveau-reservoir-besoin", "nouveau-reservoir-variantes", "nouveau-reservoir-comparaison",
        "nouveau-reservoir-retenue", "nouveau-reservoir-revue",
    ]  # fmt: skip
    assert sum(s for _, _, s, _ in chapter) == 60
    assert all(t.startswith("Nouveau réservoir : ") for t, *_ in chapter)
    first = scenes.index(chapter[0])
    # followed by the chapter « Réseau depuis la carte » (V8 R9), then « La validation »
    assert scenes[first - 1][1] == "etude-chaamba-carte" and scenes[first + 5][1] == "reseau-carte"
    # captions from the config, every key used; stored results only: no model, no click that asks one
    assert set(re.findall(r"\bR\.(\w+)", text)) == set(T["presentation"])
    assert not re.search(r"askAssistant|reviewStudy|explainStudy|data-ask-ai|data-explain|/api/assistant|startReservoirRun|data-run", text)
    assert "const skippedReservoir = (i) => SCENES[i]?.reservoir && reservoirState.missing && i !== FIRST_RESERVOIR;" in text


@needs_run
def test_step_ids_named_in_the_views_exist():
    """Fixed step ids of the views are written between backticks (those between double quotes are
    checked against the tank demo by test_api.py): each one is a step of the demo trace."""
    trace = {s["id"] for s in json.loads((SOURCE / "trace.json").read_text(encoding="utf-8"))["steps"]}
    files = [*(JS / "views").glob("nr*.js"), JS / "views" / "presentation.js"]
    named = {i for f in files for i in re.findall(r"`(M\d+\.[A-Z]+\.\w+)`", f.read_text(encoding="utf-8"))}
    assert {"M12.NEED.V_u", "M1.LEV.Cr"} <= named
    assert named <= trace, named - trace
