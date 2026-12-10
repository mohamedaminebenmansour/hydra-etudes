"""M11 Studio view « Réseau – Schéma » (spec_M11 §4): layout of the tree by hand, view registered
and served. The API data of the view: tests/test_m11_network.py (test_api_schema_view_data)."""

import csv
import http.client
import json
import re
import threading
import time

import pytest
import uvicorn

from hydra_etudes import api
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.layout import tree_layout
from hydra_etudes.m11_etude_aep.network import Node, Pipe

REL = 0.01
JS = api.STUDIO_DIR / "js"
VIEW = JS / "views" / "aepschema.js"


def _net(edges):
    """edges = [(id, from, to, length)] -> nodes, pipes (reservoir R)."""
    ids = ["R", *dict.fromkeys(e for _, a, b, _ in edges for e in (a, b) if e != "R")]
    nodes = [Node(id=i, type="reservoir" if i == "R" else "junction", elevation_m=0.0) for i in ids]
    pipes = [
        Pipe(id=i, from_node=a, to_node=b, length_m=length, diam_int_m=0.1, hw_c=120.0)
        for i, a, b, length in edges
    ]
    return nodes, pipes


def test_layout_proportional():
    """R -1000- A, A -500- B, C -200- A (listed against the flow). Farthest end B at 1500 m:
    k = 1/1500 per m; 500 k = 0.333 and 200 k = 0.133 are above the minimum 0.1, so
    x(A) = 1000/1500 = 0.667, x(B) = 1, x(C) = 0.667 + 0.133 = 0.8.
    A's longest branch (B, 1500 m) stays on row 0, C starts row 1."""
    nodes, pipes = _net([("1", "R", "A", 1000.0), ("2", "A", "B", 500.0), ("3", "C", "A", 200.0)])
    s = tree_layout(nodes, pipes, "R", 0.1)
    assert s["R"].x == 0.0 and s["R"].parent is None and s["R"].pipe is None
    assert s["A"].x == pytest.approx(0.6667, rel=REL)
    assert s["B"].x == pytest.approx(1.0, rel=REL)
    assert s["C"].x == pytest.approx(0.8, rel=REL)
    assert {k: v.row for k, v in s.items()} == {"R": 0, "A": 0, "B": 0, "C": 1}
    assert (s["C"].parent, s["C"].pipe, s["C"].distance_m) == ("A", "3", 1200.0)


def test_layout_short_pipes_get_the_minimum():
    """R -10- A, A -1000- B, A -100- C, minimum 0.1. Path to B: max(10 k, 0.1) + 1000 k = 1
    -> k = 0.0009 (10 k = 0.009 < 0.1: minimum); x(A) = 0.1, x(B) = 1,
    x(C) = 0.1 + max(0.09, 0.1) = 0.2."""
    nodes, pipes = _net([("1", "R", "A", 10.0), ("2", "A", "B", 1000.0), ("3", "A", "C", 100.0)])
    s = tree_layout(nodes, pipes, "R", 0.1)
    assert s["A"].x == pytest.approx(0.1, rel=REL)
    assert s["B"].x == pytest.approx(1.0, rel=REL)
    assert s["C"].x == pytest.approx(0.2, rel=REL)


def test_layout_rows_do_not_overlap():
    """A has two branches: B (-> D 900 m, -> E 50 m) and C (100 m). Depth-first, main line first:
    row 0 = R, A, B, D; E (second child of B) = row 1; C comes after B's whole subtree = row 2.
    Too deep for the minimum (4 levels x 0.3 > 1): every pipe gets 1/4 at least, so here
    x = 0.25 per level."""
    edges = [("1", "R", "A", 100.0), ("2", "A", "B", 100.0), ("3", "A", "C", 100.0),
             ("4", "B", "D", 900.0), ("5", "B", "E", 50.0), ("6", "D", "F", 10.0)]  # fmt: skip
    nodes, pipes = _net(edges)
    s = tree_layout(nodes, pipes, "R", 0.3)
    assert {k: v.row for k, v in s.items()} == {
        "R": 0, "A": 0, "B": 0, "D": 0, "F": 0, "E": 1, "C": 2,
    }  # fmt: skip
    assert [s[k].x for k in "RABDF"] == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0], rel=REL)
    # no two nodes in the same place
    assert len({(round(v.x, 6), v.row) for v in s.values()}) == len(s)


def test_layout_needs_a_tree():
    nodes, pipes = _net([("1", "R", "A", 1.0), ("2", "A", "B", 1.0)])
    with pytest.raises(ValueError, match="non ramifié"):
        tree_layout(nodes, pipes[:1], "R", 0.1)


def test_view_registered_and_served(tmp_path):
    """Sidebar entry in its own group, JS file served by the Studio, French texts from ui_fr.yaml,
    no external library or tile, content only through html`` (which escapes)."""
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert 'import * as aepSchema from "./views/aepschema.js"' in app
    assert re.search(r'path: "etude-chaamba-schema",.*view: aepSchema, etude: "chaamba"', app)
    app_ = api.create_app(tmp_path, tmp_path / "validation", etude_root=tmp_path)
    srv = uvicorn.Server(uvicorn.Config(app_, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    port = srv.servers[0].sockets[0].getsockname()[1]

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
        r = c.getresponse()
        out = r.status, r.getheader("content-type"), r.read()
        c.close()
        return out

    try:
        status, kind, body = get("/js/views/aepschema.js")
        inspector = get("/js/inspector.js")[2]
    finally:
        srv.should_exit = True
        thread.join(10)
    assert status == 200 and "javascript" in kind
    assert body == VIEW.read_bytes()
    assert inspector.count(b"export function openSteps") == 1
    text = VIEW.read_text(encoding="utf-8")
    assert not re.search(r"https?://|openstreetmap|leaflet", text, re.I)
    for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
        assert not (value.startswith("`") and "${" in value), value
    labels = load_config("ui_fr")["etude_aep"]["schema"]
    used = set(re.findall(r"\bT\.(\w+)", text))
    assert used and used <= set(labels), used - set(labels)
    assert set(labels["cases"]) == set(load_config("etude_aep")["projects"]["chaamba"]["cases"])


# ---- M3: view « Réseau – Carte » (studio/js/views/aepcarte.js) ----
CARTE = JS / "views" / "aepcarte.js"
MAP = load_config("etude_aep")["studio"]["map"]
SYNTH_NODES = (
    "node,type,elev_m,demand_dyn_l_s,demand_stat_l_s\n"
    "11,reservoir,770.00,,\n1,junction,760.00,0.000,0.000\n"
    "2,junction,750.00,2.000,0.020\n3,junction,765.00,1.000,0.010\n"
)
SYNTH_PIPES = (
    "pipe,from_node,to_node,length_m,diam_int_mm,hw_c\n"
    "1,11,1,1000,90,120\n2,1,2,500,74,120\n3,1,3,200,51,120\n"
)


def _serve(app):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    return srv, thread, srv.servers[0].sockets[0].getsockname()[1]


def _get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    out = r.status, r.getheader("content-type"), r.read()
    c.close()
    return out


def test_map_config_pinned_and_hashed():
    """Leaflet: pinned version in both URLs, SRI sha256 (base64 of 32 bytes = 44 characters);
    OSM first with its attribution; every tile URL has the {z} {x} {y} placeholders."""
    lf = MAP["leaflet"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", lf["version"])
    for kind in ("js", "css"):
        assert f"leaflet@{lf['version']}/" in lf[kind]["url"] and lf[kind]["url"].startswith(
            "https://"
        )
        assert re.fullmatch(r"sha(256|384|512)-[A-Za-z0-9+/]+={0,2}", lf[kind]["integrity"])
    assert len(lf["js"]["integrity"]) == len("sha256-") + 44
    osm = MAP["layers"][0]
    assert "openstreetmap" in osm["url"] and osm["attribution"] == "© contributeurs OpenStreetMap"
    assert any("Esri" in layer["attribution"] for layer in MAP["layers"][1:])
    for layer in MAP["layers"]:
        assert all(k in layer["url"] for k in ("{z}", "{x}", "{y}")) and layer["attribution_url"]
    assert MAP["pressure_classes_m"] == sorted(MAP["pressure_classes_m"])
    area = load_config("etude_aep")["projects"]["chaamba"]["area"]
    assert 30 < area["lat"] < 38 and 7 < area["lon"] < 12 and area["radius_m"] > 0  # Tunisia


STUDY_ROUTES = ["besoins", "reservoir", "pompage", "schema", "carte", "belier", "quantites", "comparaison"]


def test_carte_registered_served_no_url(tmp_path):
    """Entry of the « Étude Chaâmba » group; JS served; no address, tile server or library
    name in the JS (they come from the config through the JSON); texts from ui_fr.yaml."""
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert 'import * as aepCarte from "./views/aepcarte.js"' in app
    routes = re.findall(r'path: "(etude-chaamba-[a-z]+)"', app)
    assert routes == [f"etude-chaamba-{v}" for v in STUDY_ROUTES]  # the group, in the order of the sidebar
    assert re.search(r'path: "etude-chaamba-carte",.*view: aepCarte, etude: "chaamba" }', app)
    srv, thread, port = _serve(
        api.create_app(tmp_path, tmp_path / "validation", etude_root=tmp_path)
    )
    try:
        status, kind, body = _get(port, "/js/views/aepcarte.js")
    finally:
        srv.should_exit = True
        thread.join(10)
    assert status == 200 and "javascript" in kind and body == CARTE.read_bytes()
    text = CARTE.read_text(encoding="utf-8")
    assert not re.search(
        r"https?://|//[a-z0-9.-]+\.(org|com|net)|unpkg|openstreetmap|arcgis|sha256-", text, re.I
    )
    # integrity and crossOrigin are set on the elements that load Leaflet
    assert "integrity: cfg.js.integrity" in text and "integrity: cfg.css.integrity" in text
    assert 'crossOrigin: "anonymous"' in text
    # Leaflet is asked only inside the click handler of the button
    assert text.count("loadLeaflet(cfg.leaflet)") == 1
    click = text.index('show.addEventListener("click"')
    assert click < text.index("loadLeaflet(cfg.leaflet)")
    for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
        assert not (value.startswith("`") and "${" in value), value
    labels = load_config("ui_fr")["etude_aep"]["carte"]
    used = set(re.findall(r"\bT\.(\w+)", text))
    assert used and used <= set(labels), used - set(labels)


@pytest.mark.parametrize("with_xy", [False, True])
def test_carte_json(tmp_path, with_xy):
    """meta.map = config studio.map + project area + texts; without nodes_xy.csv: lat/lon None."""
    d = tmp_path / "chaamba"
    d.mkdir()
    (d / "nodes.csv").write_text(SYNTH_NODES, encoding="utf-8")
    (d / "pipes.csv").write_text(SYNTH_PIPES, encoding="utf-8")
    if with_xy:
        (d / "nodes_xy.csv").write_text(
            "node,lat,lon,placed_by,date\n11,35.95,8.80,test,2026-12-05\n2,35.94,8.82,test,2026-12-05\n",
            encoding="utf-8",
        )
    srv, thread, port = _serve(api.create_app(tmp_path / "o", tmp_path / "v", etude_root=tmp_path))
    try:
        status, _, body = _get(port, "/api/etude/chaamba/network")
    finally:
        srv.should_exit = True
        thread.join(10)

    assert status == 200
    data = json.loads(body)
    meta = data["meta"]
    cfg = load_config("etude_aep")
    expected = {**MAP, "area": cfg["projects"]["chaamba"]["area"],
                "labels": load_config("ui_fr")["etude_aep"]["carte"]}  # fmt: skip
    assert meta["map"] == expected
    assert meta["coordinates_available"] is with_xy and meta["coordinates_file"] == "nodes_xy.csv"
    xy = {n["id"]: (n["lat"], n["lon"]) for n in data["nodes"]}
    if with_xy:
        assert xy == {"11": (35.95, 8.80), "1": (None, None), "2": (35.94, 8.82), "3": (None, None)}
    else:
        assert set(xy.values()) == {(None, None)}


# ---- M4: tool « Placer les nœuds » (placement.py, POST /api/etude/<name>/nodes_xy) ----
PLACEMENT = MAP["placement"]
TEXTS_AEP = load_config("ui_fr")["etude_aep"]
ERR = load_config("ui_fr")["etude_aep"]["placement_errors"]


def test_haversine_by_hand():
    """0.01° of latitude: d = R x 0.01 x pi / 180 = 6371008.8 x 1.74533e-4 = 1111.95 m.
    0.01° of longitude on the equator: same 1111.95 m; at 60° N: x cos 60° = 555.97 m
    (2 R asin(cos 60° sin 0.005°) = 555.97 m, the sphere and the flat formula agree at 1e-6)."""
    from hydra_etudes.m11_etude_aep.placement import drawn_length, haversine_m

    R = PLACEMENT["earth_radius_m"]
    assert R == 6371008.8
    assert haversine_m(35.0, 8.0, 35.01, 8.0, R) == pytest.approx(1111.95, rel=1e-5)
    assert haversine_m(0.0, 8.0, 0.0, 8.01, R) == pytest.approx(1111.95, rel=1e-5)
    assert haversine_m(60.0, 8.0, 60.0, 8.01, R) == pytest.approx(555.97, rel=1e-4)
    assert haversine_m(35.0, 8.0, 35.0, 8.0, R) == 0.0
    # pipe of 800 m drawn 1111.95 m: e = (1111.95 - 800) / 800 = +38.99 % > 30 -> orange
    r, steps = drawn_length("7", (35.0, 8.0), (35.01, 8.0), 800.0, R, 30.0)
    assert r.length_m == pytest.approx(1111.95, rel=1e-5)
    assert r.diff_pct == pytest.approx(38.99, rel=REL) and r.warn
    assert [s.id for s in steps] == ["M11.MAP.L.P7", "M11.MAP.DIFF.P7"]
    assert all(s.check is None for s in steps) and steps[0].inputs["R"] == R
    # 1000 m drawn 1111.95 m: +11.2 % -> not orange
    r, _ = drawn_length("7", (35.0, 8.0), (35.01, 8.0), 1000.0, R, 30.0)
    assert r.diff_pct == pytest.approx(11.195, rel=REL) and not r.warn


def _project(tmp_path, xy=None):
    d = tmp_path / "chaamba"
    d.mkdir(exist_ok=True)
    (d / "nodes.csv").write_text(SYNTH_NODES, encoding="utf-8")
    (d / "pipes.csv").write_text(SYNTH_PIPES, encoding="utf-8")
    if xy is not None:
        (d / "nodes_xy.csv").write_text(xy, encoding="utf-8")
    return d


def _post(port, path, body, content_type="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    c.request("POST", path, body=data,
              headers={"Host": f"127.0.0.1:{port}", "Content-Type": content_type})  # fmt: skip
    r = c.getresponse()
    out = r.status, json.loads(r.read())
    c.close()
    return out


def test_post_nodes_xy_writes_then_get(tmp_path):
    """Nodes 11 and 2 placed (1 and 3 not): the CSV has the 5 columns, the 2 rows in the order of
    nodes.csv, placed_by and today's date; GET gives them back with the drawn length of no pipe
    (11 and 2 are not joined by a pipe). A second POST that keeps 11 in place and moves 2 keeps
    the row of 11 (its placed_by), adds 1: pipe 1 (11 -> 1, 1000 m) drawn 0.01° of latitude
    = 1111.95 m -> +11.2 %, not orange; pipe 2 (1 -> 2, 500 m) drawn 0.01° = 1111.95 m ->
    +122.4 %, orange."""
    from datetime import date

    d = _project(tmp_path)
    srv, thread, port = _serve(api.create_app(tmp_path / "o", tmp_path / "v", etude_root=tmp_path))
    try:
        status, out = _post(
            port,
            "/api/etude/chaamba/nodes_xy",
            {
                "placed_by": "Amine B.",
                "nodes": [
                    {"node": "2", "lat": 35.93, "lon": 8.81},
                    {"node": "11", "lat": 35.95, "lon": 8.8},
                ],
            },
        )
        assert status == 200, out
        assert (out["written"], out["total"], out["file"]) == (2, 4, "nodes_xy.csv")
        rows = list(csv.DictReader(open(d / "nodes_xy.csv", encoding="utf-8", newline="")))
        today = date.today().isoformat()
        assert list(rows[0]) == ["node", "lat", "lon", "placed_by", "date"]
        assert rows == [
            {"node": "11", "lat": "35.95", "lon": "8.8", "placed_by": "Amine B.", "date": today},
            {"node": "2", "lat": "35.93", "lon": "8.81", "placed_by": "Amine B.", "date": today},
        ]
        assert not [p for p in d.iterdir() if p.suffix == ".tmp"]
        _, _, body = _get(port, "/api/etude/chaamba/network")
        net = json.loads(body)
        xy = {n["id"]: (n["lat"], n["lon"]) for n in net["nodes"]}
        assert xy == {"11": (35.95, 8.8), "1": (None, None), "2": (35.93, 8.81), "3": (None, None)}
        assert all(p["drawn"] is None for p in net["pipes"])

        status, out = _post(
            port,
            "/api/etude/chaamba/nodes_xy",
            {
                "nodes": [
                    {"node": "11", "lat": 35.95, "lon": 8.8},
                    {"node": "1", "lat": 35.96, "lon": 8.8},
                    {"node": "2", "lat": 35.97, "lon": 8.8},
                ]
            },
        )
        assert status == 200, out
        rows = {r["node"]: r for r in csv.DictReader(open(d / "nodes_xy.csv", encoding="utf-8"))}
        assert rows["11"]["placed_by"] == "Amine B."
        assert rows["1"]["placed_by"] == rows["2"]["placed_by"] == PLACEMENT["placed_by_default"]
        _, _, body = _get(port, "/api/etude/chaamba/network")
        net = json.loads(body)
    finally:
        srv.should_exit = True
        thread.join(10)
    pipes = {p["id"]: p["drawn"] for p in net["pipes"]}
    assert pipes["1"]["length_m"] == pytest.approx(1111.95, rel=1e-4)
    assert pipes["1"]["diff_pct"] == pytest.approx(11.195, rel=REL) and not pipes["1"]["warn"]
    assert pipes["2"]["diff_pct"] == pytest.approx(122.39, rel=REL) and pipes["2"]["warn"]
    assert pipes["3"] is None
    s = net["steps"]["M11.MAP.DIFF.P2"]
    assert s["value"] == pytest.approx(122.39, rel=REL) and s["check"] is None
    assert net["meta"]["map"]["placement"] == PLACEMENT
    # map steps have no check: the counts of the study do not change
    assert net["meta"]["checks_ok"] + net["meta"]["checks_ko"] == sum(
        1 for x in net["steps"].values() if x["check"] is not None
    )


def _n(node, lat=35.9, lon=8.8):
    return {"node": node, "lat": lat, "lon": lon}


NOT_NUMBER = [ERR["not_number"].format(node="2", key=k) for k in ("lat", "lon")]
LAT_OUT = [ERR["out_of_range"].format(node="2", key="lat", lo=-90.0, hi=90.0)]
LON_OUT = [ERR["out_of_range"].format(node="2", key="lon", lo=-180.0, hi=180.0)]
REJECTED = [
    ({"nodes": [_n("99")]}, [ERR["unknown_node"].format(node="99")]),
    ({"nodes": [_n("2", lat=95.0)]}, LAT_OUT),
    ({"nodes": [_n("2", lon=-181)]}, LON_OUT),
    ({"nodes": [_n("2", lat="35.9", lon=True)]}, NOT_NUMBER),
    ({"nodes": [_n("2"), _n("2", lat=35.8)]}, [ERR["duplicate_node"].format(node="2")]),
    ({"nodes": []}, [ERR["empty"]]),
    ({"nodes": "2"}, [ERR["body"]]),
    ([1, 2], [ERR["body"]]),
    ({"nodes": [_n("2")], "placed_by": "=cmd|' /C calc'!A0"},
     [ERR["placed_by"].format(n=PLACEMENT["placed_by_max_chars"])]),
]  # fmt: skip


@pytest.mark.parametrize(("body", "messages"), REJECTED)
def test_post_nodes_xy_rejects(tmp_path, body, messages):
    """French 422, nothing written (the old file stays as it was)."""
    old = "node,lat,lon,placed_by,date\n11,35.95,8.8,x,2026-01-01\n"
    d = _project(tmp_path, old)
    srv, thread, port = _serve(api.create_app(tmp_path / "o", tmp_path / "v", etude_root=tmp_path))
    try:
        status, out = _post(port, "/api/etude/chaamba/nodes_xy", body)
    finally:
        srv.should_exit = True
        thread.join(10)
    assert (status, out["detail"]) == (422, messages)
    assert (d / "nodes_xy.csv").read_text(encoding="utf-8") == old
    assert sorted(p.name for p in d.iterdir()) == ["nodes.csv", "nodes_xy.csv", "pipes.csv"]


def test_post_nodes_xy_other_refusals(tmp_path):
    """Unknown project (404, nothing created), project without data (404), not JSON (415, a form of
    another site), unreadable JSON (422). Never a file outside <root>/<project>/."""
    ok = {"nodes": [{"node": "2", "lat": 35.9, "lon": 8.8}]}
    srv, thread, port = _serve(api.create_app(tmp_path / "o", tmp_path / "v", etude_root=tmp_path))
    try:
        unknown = _post(port, "/api/etude/inconnu/nodes_xy", ok)
        traversal = _post(port, "/api/etude/..%2Fchaamba/nodes_xy", ok)
        missing = _post(port, "/api/etude/chaamba/nodes_xy", ok)
        _project(tmp_path)
        form = _post(port, "/api/etude/chaamba/nodes_xy", json.dumps(ok).encode(), "text/plain")
        broken = _post(port, "/api/etude/chaamba/nodes_xy", b"{nodes:", "application/json")
    finally:
        srv.should_exit = True
        thread.join(10)
    assert unknown == (404, {"detail": [TEXTS_AEP["unknown_project"]], "commands": []})
    assert traversal[0] in (404, 405)  # no route: the name never becomes a path
    assert missing == (
        404,
        {"detail": [TEXTS_AEP["missing_data"].format(name="chaamba")], "commands": []},
    )
    assert form == (415, {"detail": [ERR["content_type"]], "commands": []})
    assert broken == (422, {"detail": [ERR["body"]], "commands": []})
    assert not (tmp_path / "chaamba" / "nodes_xy.csv").exists()
    assert not (tmp_path / "inconnu").exists()


def test_write_is_atomic(tmp_path, monkeypatch):
    """A failure while replacing leaves the old file whole and no temporary file."""
    import os

    from hydra_etudes.m11_etude_aep import placement

    path = tmp_path / "nodes_xy.csv"
    path.write_text("old", encoding="utf-8")

    def fail(*_):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", fail)
    row = placement.Placed(node="1", lat=1.0, lon=2.0, placed_by="studio", date="2026-12-05")
    with pytest.raises(PermissionError):
        placement.write_coordinates(path, [row])
    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["nodes_xy.csv"]


def test_carte_placement_js_no_threshold_or_url():
    """The view takes the threshold and the radius from meta.map.placement, the POST address is in
    api.js only; texts from ui_fr.yaml (T.<key>)."""
    text = CARTE.read_text(encoding="utf-8")
    assert "P.length_diff_warn_pct" in text and "P.earth_radius_m" in text
    assert not re.search(r"6371|/api/|\b30(\.0)? ?%", text)
    assert re.search(r"warn: Math\.abs\(diff\) > P\.length_diff_warn_pct", text)
    assert not re.search(r"Math\.abs\([^)]*\)\s*>\s*\d", text)
    assert 'data-hook="place-nodes"' in text and "saveEtudeNodes(" in text
    api_js = (JS / "api.js").read_text(encoding="utf-8")
    assert "/nodes_xy`" in api_js and '"Content-Type": "application/json"' in api_js
    css = (api.STUDIO_DIR / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(
        r"\.leaflet-control-layers input\.leaflet-control-layers-selector \{[^}]*width: 13px", css
    )


# ---- Présentation: chapter « Étude Chaâmba » (studio/js/views/presentation.js) ----
PRESENTATION = JS / "views" / "presentation.js"
SCENE = re.compile(r'\{ title: "([^"]+)", path: "([a-z-]+)", seconds: (\d+),(.*?)(?=\n  \{ title: |\n\];)', re.S)


def _scenes():
    text = PRESENTATION.read_text(encoding="utf-8")
    block = text[text.index("const SCENES = [") : text.index("\n];") + 3]
    return [(t, p, int(s), "etude: true" in rest) for t, p, s, rest in SCENE.findall(block)]


def test_presentation_chaamba_chapter_scenes():
    """1 minute on the study, after the M10 chapter and before the chapter « Nouveau réservoir » (N9): comparison with the
    real study 12 s, reservoir over 24 h 15 s (the animation runs 24 h / 2 h/s = 12 s), standpipes
    (dynamic) 9 s, static pressure then PN class 14 s, map 10 s = 60 s."""
    scenes = _scenes()
    # 28 scenes until V7 N9, + 5 of the chapter « Réseau depuis la carte » (V8 R9), + 4 of « Profil en long » (V9 P7)
    assert len(scenes) == 37 and scenes[0][0] == "Le projet" and scenes[-1][0] == "La validation"
    chapter = [s for s in scenes if s[3]]
    assert [p for _, p, _, _ in chapter] == [
        "etude-chaamba-comparaison", "etude-chaamba-reservoir", "etude-chaamba-schema",
        "etude-chaamba-schema", "etude-chaamba-carte",
    ]  # fmt: skip
    assert [s for _, _, s, _ in chapter] == [12, 15, 9, 14, 10]
    assert sum(s for _, _, s, _ in chapter) == 60
    first = scenes.index(chapter[0])
    assert scenes[first - 1][1] == "livrables-reseau" and scenes[first + 5][1] == "nouveau-reservoir-besoin"
    assert all(t.startswith("Chaâmba : ") for t, *_ in chapter)
    # tank story, M10, this one, new reservoir (N9), network drawn on the map (V8 R9)
    assert sum(s for _, _, s, _ in scenes) == 180 + 60 + 60 + 60 + 60 + 45
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert {p for _, p, _, _ in scenes} <= set(re.findall(r'path: "([a-z-]+)"', app))
    # the reservoir animation fits in its scene: 24 h at the configured rate
    rate = load_config("etude_aep")["studio"]["study"]["hours_per_second"]
    assert 24 / rate <= chapter[1][2]
    text = PRESENTATION.read_text(encoding="utf-8")
    block = text[text.index('{ title: "Chaâmba : le réservoir'):]
    assert 'stage.play(".player")' in block[: block.index("\n  { title")]
    # the study scenes wait for the study, the network ones for the network
    assert text.count("etude: true, study: true") == 2
    assert "(scene.study ? state.etudeStudy : state.etude)?.meta.project !== ETUDE" in text


def test_presentation_chaamba_captions_from_config(tmp_path):
    """Caption texts in ui_fr.yaml etude_aep.presentation, given to the page in meta.presentation;
    every key the presentation uses exists, every key of the config is used."""
    from hydra_etudes.m11_etude_aep.studio import network_contract

    texts = load_config("ui_fr")["etude_aep"]["presentation"]
    text = PRESENTATION.read_text(encoding="utf-8")
    used = set(re.findall(r"\bP\.(\w+)", text))
    assert used == set(texts), used ^ set(texts)
    assert all(isinstance(v, str) and v for v in texts.values())
    for key in ("dynamic_ok", "dynamic_ko", "static_ok", "static_ko", "pn", "carte_none", "carte_placed"):
        assert "{" in texts[key]  # numbers come from the network, not from the text
    assert "ne contacte pas Internet" in texts["carte_none"] and "ne contacte pas Internet" in texts["carte_placed"]
    _project(tmp_path)
    assert network_contract("chaamba", tmp_path)["meta"]["presentation"] == texts


def test_presentation_never_loads_the_map_and_degrades():
    """No click on the consent button of the map or on the elevation check, no address; without data
    the first scene shows the message of the view and the others are skipped."""
    text = PRESENTATION.read_text(encoding="utf-8")
    assert not re.search(r"aep-show|aep-elev-run|loadLeaflet|checkEtudeElevation|https?://", text)
    assert "const skipped = (i) => SCENES[i]?.etude && etudeState.missing && i !== FIRST_ETUDE;" in text
    assert "while (skipped(next)) next += step;" in text
    assert 'etudeState.message = document.querySelector("#view .aep-body .errors")' in text
    for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
        assert not (value.startswith("`") and "${" in value), value
    # the caption of the map is the banner of the view: same function, exported
    assert "export function status(d)" in CARTE.read_text(encoding="utf-8")
