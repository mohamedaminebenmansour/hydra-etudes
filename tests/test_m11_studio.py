"""M11 Studio view « Réseau – Schéma » (spec_M11 §4): layout of the tree by hand, view registered
and served. The API data of the view: tests/test_m11_network.py (test_api_schema_view_data)."""

import http.client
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
