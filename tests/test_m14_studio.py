"""V9 P7 Studio group « Profil en long » (spec_M14 §3, §7): the review screen and the views after it, through the
routes /api/profil/... and their JSON contract, the corrections kept in history (origin user), « Valider la lecture »
only without red cell, the crop of the drawing (PDF and DXF), the progress per sheet, the French install message when
the OCR engine is missing, the dialogue (one question at a time, « je ne sais pas » -> DEMO), the run (files, depth review,
optimised line = proposal never adopted), the assistant (number guard, model never asked without the click), the views
and the Présentation chapter (45 s).

Hand values: data/demo/DEMO_profil_synthetique.csv (50 points, synthetic): P21 TN 176.66, projet 175.92 -> depth 0.74 m;
P22 TN 178.20, projet 177.00 -> 1.20 m; maximum depth 1.62 m (P34); DEMO H0 = TN of the first point + 1.5 = 201.50 m NGT.
"""

import base64
import http.client
import json
import re
import threading
import time
from pathlib import Path

import ezdxf
import pytest
import uvicorn
import yaml

from hydra_etudes import ai_layer, api
from hydra_etudes.ai_layer import Reply
from hydra_etudes.config import load_config
from hydra_etudes.m14_profil import studio as st
from hydra_etudes.m14_profil.model import SourceBox
from hydra_etudes.m14_profil.readers import ocr as ocr_mod

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/demo/DEMO_profil_synthetique.csv"
T = load_config("ui_fr")["profil"]
JS = api.STUDIO_DIR / "js"
PNG = b"\x89PNG\r\n\x1a\n"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("profil")
    ws = st.ProfilWorkspace(root / "outputs")
    app = api.create_app(root / "outputs", root / "validation", profil=ws)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    yield ws, srv.servers[0].sockets[0].getsockname()[1], root
    srv.should_exit = True
    thread.join(10)
    ws.close()


def ask(port, path, body=None, host=None, kind="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
    headers = {"Host": host or f"127.0.0.1:{port}", "Content-Type": kind}
    data = None if body is None else (body if isinstance(body, str) else json.dumps(body))
    c.request("POST" if body is not None else "GET", path, data, headers)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


def get(port, path):
    status, data = ask(port, path)
    return status, json.loads(data)


def post(port, path, body):
    status, data = ask(port, path, body)
    return status, json.loads(data)


def until(port, key, timeout=120.0):
    """GET /api/profil until the job `key` (job | run) is no longer running."""
    t0 = time.perf_counter()
    while True:
        _, d = get(port, "/api/profil")
        if d[key]["state"] not in ("reading", "running") or time.perf_counter() - t0 > timeout:
            return d
        time.sleep(0.05)


def load_demo(port):
    status, _ = post(port, "/api/profil/demo", {})
    assert status == 200
    return until(port, "job")


CSV_WITH_RED_CELL = DEMO.read_text(encoding="utf-8").replace("21,604.00,176.66,175.92,0.74", "21,604.00,176.66,175.30,0.74")


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def refuse(*a, **k):
        calls.append(a)
        raise AssertionError("model call in a test")

    monkeypatch.setattr(ai_layer, "ask", refuse)
    return calls


# ---- reading: contract, review cells, corrections, validation ----


def test_demo_contract_all_green(server, no_network):
    ws, port, _ = server
    d = load_demo(port)
    assert d["job"]["state"] == "done" and d["source"] == "DEMO_profil_synthetique.csv"
    assert set(d) >= {"meta", "revision", "ocr", "job", "validated", "review_total", "profiles", "history", "run", "rules"}
    assert d["meta"]["labels"] == T and d["meta"]["prototype"].startswith("PROTOTYPE")
    [p] = d["profiles"]
    assert len(p["points"]) == 50 and p["reader"] == "table" and p["title"]["DE_mm"] == 110 and p["title"]["PN_bar"] == 10
    assert p["counts"] == {"cells": 250, "confirmed": 250, "repaired": 0, "review": 0}
    p21 = p["points"][20]
    assert p21["name"] == "P21" and p21["cells"]["tn"]["value"] == 176.66 and p21["cells"]["projet"]["value"] == 175.92
    assert p21["cells"]["depth"]["value"] == 0.74 and p21["cells"]["tn"]["status"] == "confirmed"
    assert p21["cells"]["tn"]["crop"] is False  # a table has no drawing to crop
    assert p["plot"]["tn"][0] == 200.0 and len(p["plot"]["pk"]) == 50
    assert d["review_total"] == 0 and d["validated"] is False
    assert not no_network


def test_red_cell_blocks_validation_until_corrected(server):
    ws, port, _ = server
    status, _ = post(port, "/api/profil/upload", {"name": "rouge.csv", "content_b64": b64(CSV_WITH_RED_CELL.encode())})
    assert status == 200
    d = until(port, "job")
    [p] = d["profiles"]
    # TN 176.66 - depth 0.74 = 175.92 differs from the typed projet 175.30: the projet cell is red
    cell = p["points"][20]["cells"]["projet"]
    assert cell["status"] == "review" and d["review_total"] == 1
    assert p["review_cells"][0]["point"] == "P21" and p["review_cells"][0]["field"] == "projet"
    status, err = post(port, "/api/profil/validate", {})
    assert status == 409 and "P21 projet" in " ".join(err["detail"])
    # correction typed by the user: origin user, status confirmed, history kept
    status, c = post(port, "/api/profil/correct", {"profile": p["name"], "point": 20, "field": "projet", "value": "175,92"})
    assert status == 200 and c["warning"] is None
    new = c["profiles"][0]["points"][20]["cells"]["projet"]
    assert new["value"] == 175.92 and new["status"] == "confirmed" and new["origin"] == "user"
    assert c["review_total"] == 0 and c["profiles"][0]["counts"]["review"] == 0
    [h] = c["history"]
    assert h["origin"] == "user" and h["before"] == 175.30 and h["after"] == 175.92 and h["field"] == "projet" and h["point"] == "P21"
    status, v = post(port, "/api/profil/validate", {})
    assert status == 200 and v["validated"] is True
    # a new correction asks for a new validation
    status, c2 = post(port, "/api/profil/correct", {"profile": p["name"], "point": 21, "field": "tn", "value": 178.5})
    assert status == 200 and c2["validated"] is False
    # TN - projet = 178.50 - 177.00 = 1.50 but the depth read is 1.20: a French warning, the value is kept
    assert "1.5" in c2["warning"] and "1.2" in c2["warning"] and c2["profiles"][0]["points"][21]["cells"]["tn"]["value"] == 178.5
    assert len(c2["history"]) == 2


def test_correction_errors_and_json_only(server):
    ws, port, _ = server
    load_demo(port)
    status, e = post(port, "/api/profil/correct", {"profile": "DEMO_profil_synthetique", "point": 0, "field": "tn", "value": "abc"})
    assert status == 422 and "abc" in e["detail"][0]
    assert post(port, "/api/profil/correct", {"profile": "DEMO_profil_synthetique", "point": 999, "field": "tn", "value": 1})[0] == 404
    assert post(port, "/api/profil/correct", {"profile": "absent", "point": 0, "field": "tn", "value": 1})[0] == 404
    assert ask(port, "/api/profil/validate", "{}", kind="text/plain")[0] == 415
    assert ask(port, "/api/profil/upload", "{}", kind="application/x-www-form-urlencoded")[0] == 415
    assert ask(port, "/api/profil", host="evil.example")[0] == 400
    assert post(port, "/api/profil/upload", {"name": "plan.exe", "content_b64": b64(b"x")})[0] == 422
    assert post(port, "/api/profil/upload", {"name": "../x.csv", "content_b64": b64(b"x")})[0] == 422
    assert post(port, "/api/profil/upload", {"name": "a.csv", "content_b64": "***"})[0] == 422
    assert ask(port, "/api/profil/crop?profile=DEMO_profil_synthetique&point=0&field=tn")[0] == 404  # a table: no crop


# ---- crop of the drawing, progress per sheet, OCR missing ----


@pytest.fixture(scope="module")
def stroke_pdf(tmp_path_factory):
    ocr_tests = pytest.importorskip("test_m14_ocr")
    path = tmp_path_factory.mktemp("stroke") / "stroke_profile.pdf"
    ocr_tests._build_pdf(path)
    return path, ocr_tests.FakeEngine


def test_pdf_progress_per_sheet_and_crop(stroke_pdf, tmp_path):
    path, fake = stroke_pdf
    ws = st.ProfilWorkspace(tmp_path / "outputs", ocr_engine=fake())
    app = api.create_app(tmp_path / "outputs", tmp_path / "v", profil=ws)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.02)
    port = srv.servers[0].sockets[0].getsockname()[1]
    try:
        status, first = post(port, "/api/profil/upload", {"name": path.name, "content_b64": b64(path.read_bytes())})
        assert status == 200 and first["job"]["state"] in ("reading", "done")
        d = until(port, "job")
        assert d["job"]["state"] == "done" and d["job"]["pages"] == 2 and d["job"]["page"] == 2  # one step per sheet
        [p] = d["profiles"]
        assert [x["name"] for x in p["points"]] == ["P1", "P2", "P3", "P4", "P5", "P6"] and p["reader"] == "ocr"
        assert p["counts"]["repaired"] == 1 and p["counts"]["review"] == 0
        assert p["points"][2]["cells"]["projet"]["status"] == "repaired" and p["points"][2]["cells"]["projet"]["raw"] == "569.0?"
        tn = p["points"][0]["cells"]["tn"]
        assert tn["box"]["page"] == 1 and tn["crop"] is True
        status, png = ask(port, "/api/profil/crop?profile=%s&point=0&field=tn" % p["name"])
        assert status == 200 and png.startswith(PNG) and len(png) > 800
        # a correction of a cell read on a drawing keeps its box (the crop still shows where it was read)
        status, c = post(port, "/api/profil/correct", {"profile": p["name"], "point": 2, "field": "projet", "value": 569.05})
        assert status == 200 and c["profiles"][0]["points"][2]["cells"]["projet"]["box"] is not None
        assert ask(port, "/api/profil/crop?profile=%s&point=99&field=tn" % p["name"])[0] == 404
    finally:
        srv.should_exit = True
        thread.join(10)


def test_dxf_crop(tmp_path):
    dxf = tmp_path / "cell.dxf"
    doc = ezdxf.new("R2010")
    doc.modelspace().add_text("176.66", dxfattribs={"insert": (10, 10), "height": 2})
    doc.modelspace().add_line((0, 0), (40, 0))
    doc.saveas(dxf)
    ws = st.ProfilWorkspace(tmp_path / "outputs", demo_path=DEMO)
    ws.load_demo()
    ws.wait()
    ws.source = dxf  # the profile of the demo, with a cell « read » on this drawing
    ws.profiles[0].points[0].tn.source_box = SourceBox(None, (9.0, 9.0, 18.0, 12.5))
    data, mime = ws.crop(ws.profiles[0].name, 0, "tn")
    assert mime == "image/png" and data.startswith(PNG) and len(data) > 1500


def test_ocr_missing_gives_french_install_message(stroke_pdf, tmp_path, monkeypatch):
    path, _ = stroke_pdf
    msg = ocr_mod.INSTALL_TESSERACT
    monkeypatch.setattr(ocr_mod, "ocr_status", lambda: (False, msg))
    ws = st.ProfilWorkspace(tmp_path / "outputs")  # no engine given: Tesseract is needed
    ws.upload(path.name, b64(path.read_bytes()))
    ws.wait()
    c = ws.contract()
    assert c["job"]["state"] == "error" and c["job"]["install"] is True
    assert "Tesseract" in c["job"]["messages"][0] and "installe" in c["job"]["messages"][0].lower()
    assert c["ocr"] == {"ok": False, "message": msg} and c["profiles"] == []


# ---- dialogue: one question at a time ----


def test_dialogue_one_question_at_a_time_unknown_is_demo(server, no_network):
    ws, port, _ = server
    load_demo(port)
    name = "DEMO_profil_synthetique"
    status, t = post(port, "/api/profil/answer", {"profile": name})
    # the demo title does not say refoulement or gravity: the type is asked first, then nothing else
    assert status == 200 and t["next_question"]["id"] == "type" and t["asked"] == [] and t["kind_known"] is False
    assert t["next_question"]["choices"] == ["refoulement", "gravitaire"]
    status, t = post(port, "/api/profil/answer", {"profile": name, "text": "gravitaire"})
    assert t["next_question"]["id"] == "H0_m_ngt" and t["kind"] == "gravity" and t["kind_known"] is True
    assert t["next_question"]["demo_fallback"]  # what is used when the user does not know
    status, t = post(port, "/api/profil/answer", {"profile": name, "text": "je ne sais pas"})
    assert t["next_question"]["id"] == "Q_l_s" and t["asked"][-1]["unknown"] is True
    s = t["summary"]
    # H0 is DEMO (à confirmer), and so are the questions not asked yet; nothing is invented in the override
    assert [u["id"] for u in s["unknown"]] == ["H0_m_ngt", "Q_l_s", "T_ferm_s"] and "H0_m_ngt" not in s["override"]
    status, t = post(port, "/api/profil/answer", {"profile": name, "text": "12 xyz"})  # bad unit: same question again
    assert status == 200 and t["next_question"]["id"] == "Q_l_s" and t["messages"]
    status, t = post(port, "/api/profil/answer", {"profile": name, "text": "43,2 m3/h"})  # 43.2 m3/h = 12 L/s
    assert t["next_question"]["id"] == "T_ferm_s"
    assert t["summary"]["override"]["Q_l_s"]["value"] == pytest.approx(12.0, rel=0.01)
    status, t = post(port, "/api/profil/answer", {"profile": name, "text": "inconnu"})
    assert t["done"] is True and t["next_question"] is None and len(t["asked"]) == 4
    assert [u["id"] for u in t["summary"]["unknown"]] == ["H0_m_ngt", "T_ferm_s"]
    # without text: nothing changes
    _, again = post(port, "/api/profil/answer", {"profile": name})
    assert again["answers"] == t["answers"]
    _, reset = post(port, "/api/profil/answer", {"profile": name, "reset": True})
    assert reset["asked"] == [] and reset["next_question"]["id"] == "type"
    assert ask(port, "/api/profil/answer", {"profile": "absent"})[0] == 404
    assert not no_network


# ---- run: files, depth review, proposal never adopted ----


def test_run_needs_validation_then_gives_every_deliverable(server, no_network):
    ws, port, root = server
    load_demo(port)
    status, err = post(port, "/api/profil/run", {})
    assert status == 409 and err["detail"] == [T["messages"]["not_validated"]]
    assert post(port, "/api/profil/validate", {})[0] == 200
    name = "DEMO_profil_synthetique"
    for text in ("gravitaire", "inconnu", "inconnu", "inconnu"):
        post(port, "/api/profil/answer", {"profile": name, "text": text})
    status, started = post(port, "/api/profil/run", {})
    assert status == 200
    d = until(port, "run")
    assert d["run"]["state"] == "done" and d["run"]["pls"] == [{"name": name, "ok": True, "error": []}]
    assert d["run"]["folder"] == "profil-demo-profil-synthetique" and d["run"]["preview"] is False
    assert ask(port, "/api/profil/results/absent")[0] == 404
    status, r = get(port, f"/api/profil/results/{name}")
    assert status == 200 and r["ok"] is True and r["adopted"] is False and r["decision"] == "pending"
    dep, rd = r["depth"], r["redesign"]
    assert dep["max_depth_m"] == pytest.approx(1.62, abs=0.01) and dep["points"][20]["depth_class"] == "insuffisante"
    assert dep["points"][33]["depth_class"] == "avertissement"  # P34: 1.62 m > 1.50
    assert rd["status"] == "proposal" and rd["adopted"] is False and r["proposal_note"].startswith("La ligne optimisée est une proposition")
    assert rd["volume_saved_m3"] == pytest.approx(25.3, rel=0.01) and rd["cost_saved"] == pytest.approx(303.8, rel=0.01)
    assert rd["max_depth_before_m"] == pytest.approx(1.62, abs=0.01) and rd["max_depth_after_m"] == pytest.approx(1.33, abs=0.01)
    assert rd["m10"]["messages"] and r["quantities"]["total"] == pytest.approx(75819, abs=2)
    assert r["intake"]["unknown"] == ["H0_m_ngt", "Q_l_s", "T_ferm_s"] or "H0_m_ngt" in r["intake"]["unknown"]
    prof = r["profile"]
    assert "steps" not in prof and prof["levels"]["H"] and prof["hammer"]["envelope"] and prof["equipment"]["rows"]
    assert prof["demo_head"] is True and any(i["to_confirm"] for i in prof["inputs"])
    # deliverables: Word, Excel, DXF with the layer PROJET_OPTIMISE, EPANET
    groups = {f["group"] for f in r["files"]}
    assert {"note", "workbook", "drawing", "epanet", "trace", "profondeur"} <= groups
    got = {}
    for f in r["files"]:
        status, data = ask(port, f["url"])
        assert status == 200 and len(data) == f["size"] > 100
        got[f["group"]] = data
    assert got["note"][:2] == b"PK" and got["workbook"][:2] == b"PK"
    dxf = root / "outputs" / "profil-demo-profil-synthetique" / r["folder"] / "profil_en_long.dxf"
    assert "PROJET_OPTIMISE" in [layer.dxf.name for layer in ezdxf.readfile(dxf).layers]
    assert ask(port, f"/api/profil/files/{name}/absent")[0] == 404
    # the decision is only recorded: no file changes, the proposal stays « adopted: false »
    before = {k: v for k, v in got.items()}
    status, dec = post(port, "/api/profil/decision", {"profile": name, "decision": "accepted"})
    assert status == 200 and dec["decision"] == "accepted" and dec["adopted"] is False and dec["redesign"]["adopted"] is False
    assert ask(port, f["url"])[1] == before[f["group"]]
    assert post(port, "/api/profil/decision", {"profile": name, "decision": "adopt"})[0] == 422
    # a new answer invalidates the study of the former answers
    post(port, "/api/profil/answer", {"profile": name, "reset": True})
    assert get(port, "/api/profil")[1]["run"]["pls"] == [] and ask(port, f"/api/profil/results/{name}")[0] == 404
    assert not no_network


def test_preview_run_goes_to_a_temporary_folder(tmp_path, no_network):
    ws = st.ProfilWorkspace(tmp_path / "outputs", demo_path=DEMO)
    ws.load_demo()
    ws.wait()
    ws.validate()
    for text in ("gravitaire", "inconnu", "inconnu", "inconnu"):
        ws.answer({"profile": "DEMO_profil_synthetique", "text": text})
    ws.start_run(preview=True)
    ws.wait_run()
    r = ws.result("DEMO_profil_synthetique")
    assert r["ok"] and ws.run_state()["preview"] is True
    assert not (tmp_path / "outputs" / "profil-demo-profil-synthetique").exists()  # nothing written in outputs/
    assert ws.file_path("DEMO_profil_synthetique", "note").is_file()
    ws.close()


# ---- assistant ----


def test_assistant_rules_then_model_guarded(server, monkeypatch):
    ws, port, _ = server
    load_demo(port)
    calls = []
    replies = iter([
        Reply({"texte": "Il y a 999 cellules à vérifier."}, "ollama", "llama3"),
        Reply({"texte": "Aucune des 0 cellules ne reste à vérifier."}, "ollama", "llama3"),
    ])

    def fake_ask(*args, **kwargs):
        calls.append(args)
        return next(replies)

    monkeypatch.setattr(ai_layer, "ask", fake_ask)
    # no GET asks the model; rules text is given without any click
    for path in ("/api/profil", "/api/assistant/status"):
        assert ask(port, path)[0] == 200
    assert calls == []
    assert get(port, "/api/profil")[1]["rules"] == ws.rules_answer()
    status, a = post(port, "/api/profil/assistant", {"question": "Que vérifier ?"})  # provider « rules » (conftest)
    assert status == 200 and a["source"] == "regles" and a["answered_by"] == "règles intégrées" and calls == []
    monkeypatch.setattr(ai_layer, "configured", lambda: "ollama")
    status, a = post(port, "/api/profil/assistant", {"question": "Que vérifier ?"})
    assert status == 200 and len(calls) == 1 and a["source"] == "regles" and any("999" in x for x in a["rejected"])
    status, b = post(port, "/api/profil/assistant", {"question": "Que vérifier ?"})
    assert status == 200 and len(calls) == 2 and b["source"] == "ia" and b["answered_by"] == "ollama · llama3"
    assert ask(port, "/api/profil/assistant", {"question": "  "})[0] == 422
    c = ws.compact()  # counts and answers: the model is never given the cells of the drawing
    assert set(c) >= {"fichier", "cellules_a_verifier", "profils"} and set(c["profils"][0]) == {
        "nom", "points", "confirmees", "reparees", "a_verifier", "reponses"}


def test_model_never_reads_the_drawing():
    """The compact JSON given to the model holds counts and answers, never a value of a cell."""
    src = Path(st.__file__).read_text(encoding="utf-8")
    body = src[src.index("    def compact"): src.index("    def rules_answer")]
    assert ".tn" not in body and ".projet" not in body and "source_box" not in body and "points[" not in body


# ---- views and presentation ----

VIEWS = ["profil-importer", "profil-donnees", "profil-profil", "profil-profondeur", "profil-pression", "profil-belier",
         "profil-quantites", "profil-livrables"]


def test_views_registered_and_served(server):
    _, port, _ = server
    app = (JS / "app.js").read_text(encoding="utf-8")
    for path in VIEWS:
        assert re.search(rf'path: "{path}",[^\n]*profil: true', app), path
    assert 'group: "Profil en long"' in app and "!route.profil" in app
    for f in ("views/plstudy.js", "views/plimport.js", "views/plviews.js", "viz/plplots.js"):
        assert ask(port, f"/js/{f}")[0] == 200
        text = (JS / f).read_text(encoding="utf-8")
        assert "insertAdjacentHTML" not in text and "https://" not in text and "http://" not in text
        for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
            assert not (value.startswith("`") and "${" in value), (f, value)
    shared = (JS / "views" / "plstudy.js").read_text(encoding="utf-8")
    assert 'profilPost("/assistant"' in shared and 'panel.addEventListener("toggle"' in shared and "a.answered_by" in shared
    assert "assistantName" in shared and "s.answered_by" in shared  # provider · model shown
    imp = (JS / "views" / "plimport.js").read_text(encoding="utf-8")
    assert '${n || d.validated ? html`disabled` : ""}' in imp  # « Valider la lecture » only without red cell
    assert 'profilPost("/validate"' in imp and 'profilPost("/correct"' in imp and "/api/profil/crop" in imp
    views = (JS / "views" / "plviews.js").read_text(encoding="utf-8")
    assert "profilPost(\"/run\"" in views and 'data-answer="inconnu"' in views  # « je ne sais pas »
    assert "data-decision" in views and "pl-proposal" in views


def labels_used(name):
    """Every T().<group>.<key> the view file reads, function by function (variable -> group of the function)."""
    text = (JS / name).read_text(encoding="utf-8")
    found = set()
    for chunk in re.split(r"\n(?=(?:async )?function |export (?:async )?function |const \w+ = (?:\(|profilView|resultView))", text):
        groups = dict(re.findall(r"const (\w+) = T\(\)\.(\w+);", chunk))
        groups |= {v: g for v, g in re.findall(r"(?:const|let) (\w+) = T\(\)\.(\w+)\b", chunk)}
        for var, group in groups.items():
            for key in set(re.findall(rf"\b{var}\.(\w+)", chunk)):
                found.add((group, key))
        for group, key in re.findall(r"T\(\)\.(\w+)\.(\w+)", chunk):
            found.add((group, key))
    return found


def test_every_label_the_views_read_exists_in_the_config():
    used = set()
    for f in ("views/plstudy.js", "views/plimport.js", "views/plviews.js"):
        used |= labels_used(f)
    assert len(used) > 80
    missing = [(g, k) for g, k in sorted(used) if g not in T or not isinstance(T[g], dict) or k not in T[g]]
    assert missing == []


PRESENTATION = JS / "views" / "presentation.js"
SCENE = re.compile(r'\{ title: "([^"]+)", path: "([a-z-]+)", seconds: (\d+),(.*?)(?=\n  \{ title: |\n  // |\n\];)', re.S)


def test_presentation_chapter_45_s():
    text = PRESENTATION.read_text(encoding="utf-8")
    block = text[text.index("const SCENES = [") : text.index("\n];") + 3]
    scenes = [(t, p, int(s), "profil: true" in rest) for t, p, s, rest in SCENE.findall(block)]
    chapter = [s for s in scenes if s[3]]
    assert [p for _, p, _, _ in chapter] == ["profil-importer", "profil-donnees", "profil-profondeur", "profil-livrables"]
    assert sum(s for _, _, s, _ in chapter) == 45
    assert all(t.startswith("Profil en long : ") for t, *_ in chapter)
    first = scenes.index(chapter[0])
    assert scenes[first - 1][1] == "reseau-carte-livrables" and scenes[first + 4][0] == "La validation"
    # captions from the config; only the demo is read, in place, and calculated in a temporary folder (preview)
    mine = text[text.index("// Profil en long: the demo profile") : text.index('{ title: "La validation"')]
    assert set(re.findall(r"\bL\.(\w+)", mine)) == set(T["presentation"])
    assert 'profilPost("/run", { preview: true })' in text and 'profilPost("/demo"' in text
    assert not re.search(r"/upload|/correct|/decision|/assistant|\"/validate\", \{ profile", text)
    assert "const skippedProfil = (i) => SCENES[i]?.profil && profilState.missing && i !== FIRST_PROFIL;" in text


def test_group_labels_and_prototype_in_french():
    assert T["group"] == "Profil en long" and "NE PAS UTILISER" in T["prototype"]
    assert yaml.safe_load((ROOT / "config/profile_intake.yaml").read_text(encoding="utf-8"))["unknown_words"].count("je ne sais pas") == 1
