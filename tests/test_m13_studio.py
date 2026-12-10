"""V8 R9 Studio group « Réseau depuis la carte » (spec_M13 §2, §9): editor operations of the engine
(snap, automatic nodes and names, split, move with lengths recalculated, delete, undo / redo),
georeferencing of a scanned plan (affine transform, hand values), the routes /api/carte/... and
their JSON contract, auto-fix through the route, deliverables listed, no network (tiles are asked by
the page only; OpenTopography only on the POST of a click; never in these tests), the assistant
(number guard, fixes = actions of the checks, the model never asked without the click), views and
the Présentation chapter (60 s), ref_09 simple_install.

Hand values: synthetic networks of topology.demo_network (EPSG 22391, pipes of 100 m)."""

import base64
import http.client
import json
import math
import re
import threading
import time

import pytest
import uvicorn

from hydra_etudes import ai_layer, api
from hydra_etudes.ai_layer import Reply
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import studio as m11_studio
from hydra_etudes.m13_reseau import edit, pains, topology
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import studio as st
from hydra_etudes.validation_registry import m13_pains_adapter

X0, Y0 = topology.X0, topology.Y0
T = load_config("ui_fr")["carte"]
JS = api.STUDIO_DIR / "js"
PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAAB"
           "JRU5ErkJggg==")  # fmt: skip


def _name(p, nid):
    return p.nodes[nid].name if nid in p.nodes else p.pipes[nid].name


def dangling_project():
    """R - A - B - C (pipes of 100 m) + E 0.4 m from B, pipe C -> E: one dangling end (warning,
    auto-fix « merge E into B »)."""
    p = topology.demo_network(loop=False)
    p, e, _ = m.add_node(p, "junction", xy=(X0 + 200.4, Y0), props={"elevation_m": 85.0})
    c = next(k for k, n in p.nodes.items() if n.name == "N4")
    return m.add_pipe(p, c, e, de_mm=110, pn_bar=10, material="PE100").project


# ---- engine: affine transform of a scanned plan (hand values) ----


def test_affine_two_points_similarity():
    """(0, 0) -> (1000, 2000), (100, 0) -> (1100, 2000): s = 1, no rotation, rows go down."""
    a = edit.affine_fit([[0, 0], [100, 0]], [[1000, 2000], [1100, 2000]])
    assert a.kind == "similarity"
    (ma, mb, mc), (md, me, mf) = a.matrix
    assert (ma, mb, mc, md, me, mf) == pytest.approx((1, 0, 1000, 0, -1, 2000), abs=1e-9)
    assert edit.apply_affine(a.matrix, (0, 100)) == pytest.approx((1000, 1900))
    assert a.scale_m_per_px == pytest.approx(1.0) and a.rms_m == pytest.approx(0, abs=1e-9)


def test_affine_three_points_exact():
    """0.5 m per pixel, north up: x = 0.5 u + 500000, y = -0.5 v + 400000."""
    px = [[0, 0], [1000, 0], [0, 1000]]
    xy = [[500000, 400000], [500500, 400000], [500000, 399500]]
    a = edit.affine_fit(px, xy)
    assert a.kind == "affine"
    assert [v for row in a.matrix for v in row] == pytest.approx([0.5, 0, 500000, 0, -0.5, 400000], abs=1e-6)
    assert a.scale_m_per_px == pytest.approx(0.5)
    assert edit.apply_affine(a.matrix, (500, 500)) == pytest.approx((500250, 399750))


def test_affine_four_points_least_squares():
    """4th point 2 m off in x: a = 1002 / 2000 = 0.501, b = 2 / 2000 = 0.001, c = 499999.5;
    every residual 0.5 m, RMS 0.5 m <= 2 m (check satisfied)."""
    px = [[0, 0], [1000, 0], [0, 1000], [1000, 1000]]
    xy = [[500000, 400000], [500500, 400000], [500000, 399500], [500502, 399500]]
    a = edit.affine_fit(px, xy)
    assert a.kind == "least_squares"
    assert a.matrix[0] == pytest.approx((0.501, 0.001, 499999.5))
    assert a.matrix[1] == pytest.approx((0, -0.5, 400000), abs=1e-6)
    assert a.residuals_m == pytest.approx([0.5] * 4)
    assert a.rms_m == pytest.approx(0.5)
    rms = next(s for s in a.steps if s.id == "M13.PLAN.rms")
    assert rms.check.ok and rms.check.rhs == load_config("network_design")["plan"]["residual_warn_m"]


def test_affine_refused():
    with pytest.raises(ValueError, match="alignés"):
        edit.affine_fit([[0, 0], [1, 1], [2, 2]], [[0, 0], [1, 1], [2, 2]])
    with pytest.raises(ValueError, match="2 à 4"):
        edit.affine_fit([[0, 0]], [[0, 0]])
    with pytest.raises(ValueError, match="2 à 4"):
        edit.affine_fit([[0, 0]] * 5, [[0, 0]] * 5)


# ---- engine: editor operations ----


def test_draw_pipe_snaps_and_creates_named_nodes():
    """Start 0.3 m from N2 (tolerance 0.5 m) -> snapped; end free -> new junction N5; pipe P4 of
    50 m; the history records the creation."""
    p = topology.demo_network(loop=False)
    e = edit.draw_pipe(p, [{"xy": [X0 + 100.3, Y0]}, {"xy": [X0 + 100, Y0 + 50]}])
    q = e.project
    pipe = q.pipes[e.ids[0]]
    assert pipe.name == "P4" and pipe.length_m == pytest.approx(50.0)
    assert _name(q, pipe.from_node) == "N2" and _name(q, pipe.to_node) == "N5"
    assert len(q.nodes) == 5 and q.nodes[pipe.to_node].kind == "junction"
    assert any(c.target == pipe.id and c.action == "create" for c in q.history)
    assert any(s.id == f"M13.PIPE.{pipe.id}.L_geom" for s in e.steps)
    # beyond the tolerance: a new node, not a snap
    e2 = edit.draw_pipe(p, [{"xy": [X0 + 100.6, Y0 + 10]}, {"xy": [X0 + 100, Y0 + 50]}])
    assert len(e2.project.nodes) == 6
    with pytest.raises(ValueError, match="même nœud"):
        edit.draw_pipe(p, [{"xy": [X0, Y0]}, {"xy": [X0 + 0.2, Y0]}])


def test_draw_pipe_ending_on_a_pipe_splits_it():
    """End 0.2 m from the middle of P2 (N2 -> N3): P2 is cut at (X0 + 150, Y0), new junction N6;
    the drawn pipe from N5 is sqrt(50² + 50²) = 70.71 m; P2 keeps 50 m, the new piece 50 m."""
    p = topology.demo_network(loop=False)
    e = edit.draw_pipe(p, [{"xy": [X0 + 100, Y0]}, {"xy": [X0 + 100, Y0 + 50]}])
    n5 = e.ids[1]
    e2 = edit.draw_pipe(e.project, [{"node": n5}, {"xy": [X0 + 150, Y0 + 0.2]}])
    q = e2.project
    assert len(q.pipes) == 6 and q.pipes[e2.ids[0]].length_m == pytest.approx(math.hypot(50, 50))
    p2 = next(x for x in q.pipes.values() if x.name == "P2")
    assert p2.length_m == pytest.approx(50.0)
    cut = q.nodes[p2.to_node]
    assert cut.name == "N6" and (cut.point.x, cut.point.y) == pytest.approx((X0 + 150, Y0))
    assert cut.props["elevation_m"].value == pytest.approx((90 + 85) / 2)  # interpolated, source calc
    # a pipe chosen on screen (pixels): cut at its nearest point even beyond the metres tolerance
    e3 = edit.draw_pipe(e.project, [{"node": n5}, {"pipe": p2.id, "xy": [X0 + 160, Y0 + 3]}])
    assert len(e3.project.pipes) == 6


def test_move_node_recomputes_lengths_and_delete():
    p = topology.demo_network(loop=False)
    b = next(k for k, n in p.nodes.items() if n.name == "N3")
    e = edit.move_node(p, b, {"xy": [X0 + 200, Y0 + 10]})
    q = e.project
    lengths = {x.name: x.length_m for x in q.pipes.values()}
    assert lengths["P2"] == pytest.approx(math.hypot(100, 10)) and lengths["P3"] == pytest.approx(90)
    assert lengths["P1"] == pytest.approx(100)
    assert q.nodes[b].point.x == pytest.approx(X0 + 200) and len(e.steps) == 2
    d = edit.delete_object(q, b)
    assert b not in d.project.nodes and len(d.project.pipes) == 1  # its two pipes go with it
    d2 = edit.delete_object(q, next(k for k, x in q.pipes.items() if x.name == "P3"))
    assert len(d2.project.pipes) == 2


def test_set_field_in_display_unit_and_place_node_on_pipe():
    p = topology.demo_network(loop=False)
    a = next(k for k, n in p.nodes.items() if n.name == "N2")
    e = edit.set_field(p, a, "demand_m3_s", 2.5, "L/s")
    assert e.project.nodes[a].props["demand_m3_s"].value == pytest.approx(0.0025)
    pid = next(k for k, x in p.pipes.items() if x.name == "P1")
    e2 = edit.set_field(p, pid, "de_mm", 90)
    assert e2.project.pipes[pid].de_mm.value == 90 and e2.project.pipes[pid].di_m.source == "calc"
    e3 = edit.place_node(p, "standpipe", {"xy": [X0 + 50, Y0 + 0.3]})
    q = e3.project
    assert len(q.pipes) == 4 and q.nodes[e3.ids[0]].kind == "standpipe"
    assert sorted(x.length_m for x in q.pipes.values())[:2] == pytest.approx([50.0, 50.0], abs=0.01)


# ---- server ----


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("carte")
    ws = st.Workspace(root / "outputs", dem_dir=root / "dem", dem_cache=root / "cache", env={})
    app = api.create_app(root / "outputs", root / "validation", carte=ws)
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


def ask(port, path, body=None, host=None, kind="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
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


@pytest.fixture
def no_network(monkeypatch):
    """Any DEM request or model call fails the test (tiles are never asked by the server)."""
    calls = []

    def refuse(*a, **k):
        calls.append(a)
        raise AssertionError("network request in a test")

    monkeypatch.setattr(m11_studio, "_fetch_grid", refuse)
    monkeypatch.setattr(ai_layer, "ask", refuse)
    return calls


def test_contract_and_demo(server, no_network):
    ws, port, _ = server
    status, d = post(port, "/api/carte/demo", {})
    assert status == 200
    assert set(d) >= {"meta", "project", "revision", "can_undo", "can_redo", "notes", "plan"}
    p = d["project"]
    assert p["name"] == "village_demo" and len(p["nodes"]) == 25 and len(p["pipes"]) == 30
    assert p["length_m"] == pytest.approx(6802.9, abs=0.1)
    n = p["nodes"][0]
    assert set(n) >= {"id", "name", "kind", "x", "y", "lon", "lat", "z", "z_source", "demand_l_s"}
    assert set(p["pipes"][0]) >= {"id", "name", "from", "to", "pts", "de_mm", "pn_bar", "length_m"}
    meta = d["meta"]
    cfg = load_config("network_design")
    assert meta["snap"] == {"px": cfg["snap"]["tolerance_px"], "m": cfg["snap"]["tolerance_m"]}
    assert meta["prototype"].startswith("PROTOTYPE") and meta["labels"] == T
    assert [x["url"] for x in meta["layers"]] == [
        x["url"] for x in load_config("etude_aep")["studio"]["map"]["layers"]]
    status, g = get(port, "/api/carte")
    assert status == 200 and g["revision"] == d["revision"]
    assert not no_network


def test_edit_undo_redo_through_routes(server, no_network):
    ws, port, _ = server
    _, d = post(port, "/api/carte/load", {"project": json.loads(m.to_json(topology.demo_network(loop=False)))})
    rev = d["revision"]
    n2 = next(x["id"] for x in d["project"]["nodes"] if x["name"] == "N2")
    lonlat = next([x["lon"], x["lat"]] for x in d["project"]["nodes"] if x["name"] == "N2")
    status, e = post(port, "/api/carte/edit", {"op": "draw_pipe", "points": [
        {"node": n2}, {"xy": [X0 + 100, Y0 + 50]}]})
    assert status == 200 and e["revision"] == rev + 1 and e["can_undo"] and not e["can_redo"]
    assert len(e["project"]["pipes"]) == 4 and e["changed"][0] == "pipe-4"
    new = next(x for x in e["project"]["pipes"] if x["id"] == "pipe-4")
    assert new["length_m"] == pytest.approx(50.0) and new["name"] == "P4"
    # a WGS 84 click (the page sends lon, lat): snapped on N2 within 0.5 m
    status, e = post(port, "/api/carte/edit", {"op": "draw_pipe", "points": [
        {"lonlat": lonlat}, {"xy": [X0 + 60, Y0 - 40]}]})
    assert status == 200 and len(e["project"]["nodes"]) == 6
    assert next(x for x in e["project"]["pipes"] if x["name"] == "P5")["from"] == n2
    status, u = post(port, "/api/carte/undo", {})
    assert status == 200 and len(u["project"]["pipes"]) == 4 and u["can_redo"]
    status, r = post(port, "/api/carte/redo", {})
    assert status == 200 and len(r["project"]["pipes"]) == 5
    status, mv = post(port, "/api/carte/edit", {"op": "move_node", "node": n2, "point": {"xy": [X0 + 100, Y0 + 10]}})
    assert next(x for x in mv["project"]["pipes"] if x["name"] == "P1")["length_m"] == pytest.approx(
        math.hypot(100, 10), abs=0.01)
    status, rn = post(port, "/api/carte/edit", {"op": "renumber"})
    assert status == 200 and rn["project"]["nodes"][0]["name"] == "N1"
    # refused: unknown op, missing field, a form of another site, a foreign host
    assert ask(port, "/api/carte/edit", {"op": "explode"})[0] == 422
    assert ask(port, "/api/carte/edit", {"op": "move_node"})[0] == 422
    assert ask(port, "/api/carte/edit", "op=renumber", kind="application/x-www-form-urlencoded")[0] == 415
    assert ask(port, "/api/carte", host="evil.example")[0] == 400
    for _ in range(ws.revision + 1):
        if not ws.undo_stack:
            break
        post(port, "/api/carte/undo", {})
    assert ask(port, "/api/carte/undo", {})[0] == 409
    status, s = post(port, "/api/carte/save", {})
    assert status == 200 and ws.file.is_file() and s["saved_file"].endswith(".json")
    assert m.load(ws.file) == ws.project
    status, raw = ask(port, "/api/carte/project.json")
    assert status == 200 and m.from_json(raw.decode("utf-8")) == ws.project
    assert not no_network


def test_checks_and_auto_fix_through_route(server, no_network):
    ws, port, _ = server
    post(port, "/api/carte/load", {"project": json.loads(m.to_json(dangling_project()))})
    status, c = get(port, "/api/carte/checks")
    assert status == 200 and c["counts"]["warning"] == 1
    f = next(x for x in c["findings"] if x["code"] == "dangling_end")
    assert f["action"]["kind"] == "merge_nodes" and f["location_lonlat"] is not None
    assert c["explanations"]["dangling_end"] == T["assistant"]["codes"]["dangling_end"]
    status, out = post(port, "/api/carte/fix", {"action": f["action"]})
    assert status == 200 and len(out["project"]["nodes"]) == 4
    assert not any(x["code"] == "dangling_end" for x in out["checks"]["findings"])
    # the same action again: not offered by the current checks any more
    assert ask(port, "/api/carte/fix", {"action": f["action"]})[0] == 409
    assert ask(port, "/api/carte/fix", {"action": {"kind": "explode", "args": {}, "label": "x"}})[0] == 422
    assert not no_network


def test_calc_contract_with_24_h(server, no_network):
    ws, port, _ = server
    post(port, "/api/carte/demo", {})
    status, r = get(port, "/api/carte/calc")
    assert status == 200 and r["valid"] and set(r["cases"]) == {"peak", "static", "extended"}
    peak = r["cases"]["peak"]
    assert peak["nodes"] and peak["pipes"]
    assert {v["cls"] for v in peak["pipes"].values()} <= {"slow", "ok", "fast"}
    assert {v["cls"] for v in peak["nodes"].values()} <= {"negative", "low", "ok", "high", None}
    lim = peak["limits"]
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    assert lim["p_min"] == pytest.approx(100 / gamma, rel=1e-3) and lim["v_max"] == 1.5
    ext = r["cases"]["extended"]
    assert len(ext["hours"]) == 25 and ext["hours"][1] == 1.0
    some = next(iter(ext["nodes"].values()))
    assert len(some["p_m"]) == len(some["cls"]) == 25
    assert all(k in {x.id for x in ws.project.pipes.values()} for k in ext["pipes"])
    # kept until the project changes
    assert get(port, "/api/carte/calc")[1]["revision"] == r["revision"]
    status, dmd = get(port, "/api/carte/demands")
    assert status == 200 and dmd["total_l_s"] == pytest.approx(sum(x["l_s"] for x in dmd["rows"]))
    assert not no_network


def test_design_profile_and_assistant_without_model(server, no_network):
    """Design = the chain of the CLI on the saved project (same cost as R8: 180 876 TND)."""
    ws, port, _ = server
    post(port, "/api/carte/demo", {})
    status, g = get(port, "/api/carte/design")
    assert status == 200 and g["stopped"] is None
    assert g["total_cost"] == pytest.approx(180876, abs=1) and g["n_iterations"] >= 1
    after = sorted(s["de_after"] for s in g["sections"])
    assert after.count(63) == 23 and after.count(75) == 2 and after.count(110) == 2 and after.count(125) == 3
    assert g["iterations"] and {"pipe_id", "reason", "de_before_mm", "de_after_mm"} <= set(g["iterations"][0])
    assert g["quantities"] and g["pipes"] and g["checks"]
    pid = g["sections"][0]["id"]
    status, prof = get(port, f"/api/carte/profile/{pid}")
    assert status == 200 and {"points", "levels", "pipe", "equipment", "hammer"} <= set(prof)
    assert ask(port, "/api/carte/profile/absent")[0] == 404
    # assistant: rules (conftest), provider named, no model call
    status, a = post(port, "/api/carte/assistant", {"question": "Que dois-je corriger ?"})
    assert status == 200 and a["answered_by"] == "règles intégrées" and a["source"] == "regles"
    assert ask(port, "/api/carte/assistant", {"question": "  "})[0] == 422
    assert not no_network


def test_ai_asked_only_on_click_and_guarded(server, monkeypatch):
    """With a model configured, no GET of the group asks it; the POST of « Demander » does, once.
    An invented number -> rules text + rejected numbers; a valid text keeps only the fixes of the
    current checks (fix-99 dropped)."""
    ws, port, _ = server
    calls = []
    replies = iter([
        Reply({"texte": "Il faut 999 m de conduite en plus.", "actions": ["fix-0"]}, "ollama", "llama3"),
        Reply({"texte": "Fusionnez l'extrémité libre : 5 conduites restent.", "actions": ["fix-0", "fix-99"]},
              "ollama", "llama3"),
    ])

    def fake_ask(*args, **kwargs):
        calls.append(args)
        return next(replies)

    monkeypatch.setattr(ai_layer, "configured", lambda: "ollama")
    monkeypatch.setattr(ai_layer, "ask", fake_ask)
    post(port, "/api/carte/load", {"project": json.loads(m.to_json(dangling_project()))})
    for path in ("/api/carte", "/api/carte/checks", "/api/carte/elevations", "/api/carte/demands",
                 "/api/assistant/status"):
        assert ask(port, path)[0] == 200
    assert calls == []
    status, a = post(port, "/api/carte/assistant", {"question": "Que corriger ?"})
    assert status == 200 and len(calls) == 1
    assert a["source"] == "regles" and any("999" in x for x in a["rejected"])
    assert "dangling" not in a["text"] and a["text"].startswith(T["assistant"]["intro"].format(n=2))
    status, b = post(port, "/api/carte/assistant", {"question": "Que corriger ?"})
    assert status == 200 and len(calls) == 2 and b["source"] == "ia"
    assert b["answered_by"] == "ollama · llama3"
    assert [x["id"] for x in b["actions"]] == ["fix-0"] and b["actions"][0]["action"]["kind"] == "merge_nodes"
    assert "fix-99" in b["reason"]


def test_elevations_never_fetch_without_click(server, no_network, monkeypatch):
    ws, port, root = server
    post(port, "/api/carte/demo", {})
    status, e = get(port, "/api/carte/elevations")
    assert status == 200 and e["opentopography"] is False and e["local_files"] == []
    assert len(e["rows"]) == 25 and not e["missing"]
    status, d = post(port, "/api/carte/elevations", {"source": "opentopography"})
    assert status == 422 and d["detail"] == [load_config("ui_fr")["etude_aep"]["elevation_messages"]["disabled"]]
    assert ask(port, "/api/carte/elevations", {"source": "local"})[0] == 404
    # a local grid dropped in data/dem/ (synthetic, plane coordinates of the project)
    (root / "dem").mkdir(exist_ok=True)
    xs = [n.point.x for n in ws.project.nodes.values()]
    ys = [n.point.y for n in ws.project.nodes.values()]
    x0, y0 = min(xs) - 100, min(ys) - 100
    ncols, nrows = int((max(xs) - x0) / 50) + 4, int((max(ys) - y0) / 50) + 4
    rows = "\n".join(" ".join("123" for _ in range(ncols)) for _ in range(nrows))
    (root / "dem" / "plat.asc").write_text(
        f"ncols {ncols}\nnrows {nrows}\nxllcorner {x0}\nyllcorner {y0}\ncellsize 50\nNODATA_value -9999\n{rows}\n",
        encoding="utf-8")  # fmt: skip
    status, a = post(port, "/api/carte/elevations", {"source": "local", "file": "plat.asc"})
    assert status == 200 and a["outside"] == [] and a["state"]["can_undo"]
    # demo elevations (source demo) are replaced by the DEM (higher priority), never the reverse
    assert {r["source"] for r in a["rows"]} == {"dem"} and {r["z"] for r in a["rows"]} == {123.0}
    # with a key in the environment, the request is made only by this POST (refused here: no network)
    monkeypatch.setattr(ws, "env", {"OPENTOPOGRAPHY_API_KEY": "secret-key-xyz"})
    status, data = ask(port, "/api/carte/elevations")
    assert status == 200 and json.loads(data)["opentopography"] is True and b"secret-key-xyz" not in data
    assert not no_network
    post(port, "/api/carte/undo", {})


def test_scanned_plan_through_routes(server, no_network):
    ws, port, _ = server
    post(port, "/api/carte/load", {"project": json.loads(m.to_json(topology.demo_network(loop=False)))})
    assert ask(port, "/api/carte/plan/fit", {"pixels": [[0, 0], [1, 0]], "points": []})[0] == 409
    status, d = post(port, "/api/carte/plan", {"name": "plan.png", "mime": "image/png",
                                                "content_b64": PNG_1PX, "width": 1000, "height": 1000})  # fmt: skip
    assert status == 200 and d["plan"]["fit"] is None and d["plan"]["url"].startswith("/api/carte/plan/image")
    status, img = ask(port, "/api/carte/plan/image")
    assert status == 200 and img == base64.b64decode(PNG_1PX)
    status, f = post(port, "/api/carte/plan/fit", {
        "pixels": [[0, 0], [1000, 0], [0, 1000]],
        "points": [{"xy": [X0, Y0]}, {"xy": [X0 + 500, Y0]}, {"xy": [X0, Y0 - 500]}]})
    fit = f["plan"]["fit"]
    assert status == 200 and fit["kind"] == "affine" and fit["scale_m_per_px"] == pytest.approx(0.5)
    assert fit["corners_xy"][3] == pytest.approx([X0 + 500, Y0 - 500]) and fit["ok"]
    assert len(fit["corners_lonlat"]) == 4
    assert ask(port, "/api/carte/plan", {"mime": "image/gif", "content_b64": PNG_1PX, "width": 1, "height": 1})[0] == 422
    assert post(port, "/api/carte/plan/clear", {})[1]["plan"] is None
    assert not no_network


def test_import_by_extension(server, no_network):
    ws, port, _ = server
    from hydra_etudes.m13_reseau import pains as pn

    text = pn.valves_inp().encode("utf-8")
    status, d = post(port, "/api/carte/import", {"name": "vannes.inp", "content_b64": base64.b64encode(text).decode()})
    assert status == 200 and any(n["kind"] == "valve" for n in d["project"]["nodes"])
    assert ask(port, "/api/carte/import", {"name": "x.exe", "content_b64": ""})[0] == 422
    assert ask(port, "/api/carte/import", {"name": "../x.json", "content_b64": ""})[0] == 422
    post(port, "/api/carte/demo", {})


def test_outputs_listed_and_served(server, no_network):
    """« Produire les livrables » = run_outputs on the saved project (about 10 s)."""
    ws, port, root = server
    post(port, "/api/carte/demo", {})
    assert get(port, "/api/carte/outputs")[0] == 200
    status, out = post(port, "/api/carte/outputs", {})
    assert status == 200 and out["folder"].endswith("reseau-carte-village-demo")
    kinds = {f["kind"] for f in out["files"]}
    assert {"note", "workbook", "drawing", "inp_dynamic", "inp_static", "kml", "geojson"} <= kinds
    assert out["summary"]["cost"] == pytest.approx(180876, abs=1)
    note = next(f for f in out["files"] if f["kind"] == "note")
    status, data = ask(port, note["url"])
    assert status == 200 and data[:2] == b"PK"
    assert ask(port, "/api/carte/files/..%2Fsecret")[0] == 404
    assert not no_network


# ---- assistant guard (pure) ----


def test_assistant_answer_guard_and_actions():
    found = topology.check(dangling_project())
    c = {"conduites": 4, "controles": [{"action": "fix-0", "code": f.code} for f in found]}
    bad = st.assistant_answer("?", c, found, provider="ollama",
                              ask=lambda *a: Reply({"texte": "Pression de 42 m.", "actions": []}, "ollama", "m"))  # fmt: skip
    assert bad["source"] == "regles" and bad["rejected"] and "42" in bad["rejected"][0]
    ok = st.assistant_answer("?", c, found, provider="ollama",
                             ask=lambda *a: Reply({"texte": "Les 4 conduites : corriger.", "actions": ["fix-0", "x"]}, "ollama", "m"))  # fmt: skip
    assert ok["source"] == "ia" and [x["id"] for x in ok["actions"]] == ["fix-0"]
    rules = st.assistant_answer("?", c, found, provider="rules")
    assert rules["answered_by"] == "règles intégrées" and T["assistant"]["codes"]["dangling_end"] in rules["text"]


# ---- views, Présentation, ref_09 ----

VIEWS = ["reseau-carte", "reseau-carte-controles", "reseau-carte-altitudes", "reseau-carte-demandes",
         "reseau-carte-calcul", "reseau-carte-dimensionnement", "reseau-carte-profils",
         "reseau-carte-equipements", "reseau-carte-quantites", "reseau-carte-livrables"]  # fmt: skip


def test_views_registered_and_served(server):
    _, port, _ = server
    app = (JS / "app.js").read_text(encoding="utf-8")
    for path in VIEWS:
        assert re.search(rf'path: "{path}",[^\n]*carte: true', app), path
    assert 'group: "Réseau depuis la carte"' in app and "!route.carte" in app
    for f in ("views/rcviews.js", "views/rcstudy.js", "viz/netedit.js"):
        assert ask(port, f"/js/{f}")[0] == 200
        text = (JS / f).read_text(encoding="utf-8")
        assert "insertAdjacentHTML" not in text and "https://" not in text
        for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
            assert not (value.startswith("`") and "${" in value), (f, value)
    edit_js = (JS / "viz" / "netedit.js").read_text(encoding="utf-8")
    # tiles only after setBackground (called by the consent button), snapping in pixels from meta
    assert "if (!background || !geo())" in edit_js and "meta.snap.px" in edit_js
    shared = (JS / "views" / "rcstudy.js").read_text(encoding="utf-8")
    assert 'cartePost("/assistant"' in shared and 'panel.addEventListener("toggle"' in shared
    assert shared.index("rules();") < shared.index('panel.addEventListener("toggle"')
    assert "a.answered_by" in shared and "data-fix" in shared


PRESENTATION = JS / "views" / "presentation.js"
SCENE = re.compile(r'\{ title: "([^"]+)", path: "([a-z-]+)", seconds: (\d+),(.*?)(?=\n  \{ title: |\n  // |\n\];)', re.S)


def test_presentation_chapter_60_s():
    text = PRESENTATION.read_text(encoding="utf-8")
    block = text[text.index("const SCENES = [") : text.index("\n];") + 3]
    scenes = [(t, p, int(s), "carte: true" in rest) for t, p, s, rest in SCENE.findall(block)]
    chapter = [s for s in scenes if s[3]]
    assert [p for _, p, _, _ in chapter] == ["reseau-carte", "reseau-carte-controles", "reseau-carte-calcul",
                                             "reseau-carte-dimensionnement", "reseau-carte-livrables"]  # fmt: skip
    assert sum(s for _, _, s, _ in chapter) == 60
    assert all(t.startswith("Réseau depuis la carte : ") for t, *_ in chapter)
    first = scenes.index(chapter[0])
    assert scenes[first - 1][1] == "nouveau-reservoir-revue" and scenes[first + 5][1] == "profil-importer"
    # captions from the config, the 24 h animation fits its scene, no model / tile / file written
    assert set(re.findall(r"\bC\.(\w+)", text)) == set(T["presentation"])
    assert 'stage.play(".rc-player")' in text
    assert not re.search(r"cartePost|/api/carte/assistant|rc-show|setBackground|rc-run", text)
    assert "const skippedCarte = (i) => SCENES[i]?.carte && carteState.missing && i !== FIRST_CARTE;" in text


def test_ref09_simple_install_green():
    assert pains.simple_install() is None
    assert m13_pains_adapter({})["simple_install"] is None
    readme = (pains.ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Simple install" in readme
