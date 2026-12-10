"""3D scene from the results (reservoir plan R4-R5): the picture cannot disagree with the numbers.

Demo of rect_tank.yaml `demo` (10 x 6 x 3.5 m, 2 cells, 10 / 20 L/s, fire 60 m3, 600 m3/day).
Every part names steps of the trace; sizes equal the result values; the level track equals the
M11 hourly volumes divided by the water surface.
"""

import threading
import time
from urllib.request import urlopen

import pytest
import uvicorn

from hydra_etudes import api
from hydra_etudes.m12_reservoir.scene import Part, Scene, Track, rect_study

REL = 0.01


@pytest.fixture(scope="module")
def demo():
    return rect_study.demo_contract()


def parts(d):
    return {p["id"]: p for p in d["scene"]["parts"]}


def test_every_part_names_existing_steps(demo):
    assert demo["meta"]["missing_sources"] == []
    ids = set(demo["steps"])
    for p in demo["scene"]["parts"]:
        assert p["sources"], p["id"]
        assert set(p["sources"]) <= ids, p["id"]
    for t in demo["scene"]["tracks"]:
        assert set(t["sources"]) <= ids


def test_structure_sizes_equal_results(demo):
    """H = Hw + freeboard = 3.5 + 0.3 = 3.80 m (step M12.RECT.H); partition at x = a_long =
    (10 - 0.25) / 2 = 4.875 m; water of a cell = a x B x Hw."""
    s, p = demo["steps"], parts(demo)
    h = s["M12.RECT.H"]["value"]
    assert h == pytest.approx(3.80, rel=REL)
    for wid in ("wall_s", "wall_n", "wall_w", "wall_e"):
        assert p[wid]["size"][2] == pytest.approx(h, rel=1e-9)
    a = s["M12.RECT.a_long"]["value"]
    assert p["partition"]["min"][0] == pytest.approx(a, rel=1e-9) == pytest.approx(4.875, rel=REL)
    assert p["water_c1"]["size"] == pytest.approx([a, 6.0, 3.5], rel=1e-9)


def test_rebar_spacing_and_diameter_equal_design(demo):
    s, p = demo["steps"], parts(demo)
    bars = [x for x in p.values() if x["shape"] == "bars" and x["group"] == "rebar"]
    assert len(bars) == 2 * 2 * (
        4 + 2 + 1
    )  # faces x directions x (4 long panels, 2 short, partition)
    for b in bars:
        step = b["sources"][0].rsplit(".", 1)[0]  # M12.RECT.<kind>.<dir>_<face>
        n = s[f"{step}.As_prov"]["inputs"]["n"]
        phi = s[f"{step}.As_prov"]["inputs"]["phi"]
        assert b["diameter"] == pytest.approx(phi, rel=1e-9)
        assert b["spacing"] == pytest.approx(1.0 / n, rel=0.15)  # spacing rounded to the cm


def test_chamber_sizes_equal_results(demo):
    """Chamber W x L = 5.26 x 3.25 m (test_m12_equipment by hand)."""
    s, p = demo["steps"], parts(demo)
    f = p["chamber_floor"]
    t = 0.20
    assert f["size"][0] == pytest.approx(s["M12.CHAMBER.W"]["value"] + 2 * t, rel=1e-9)
    assert f["size"][1] == pytest.approx(s["M12.CHAMBER.L"]["value"] + t, rel=1e-9)
    assert s["M12.CHAMBER.W"]["value"] == pytest.approx(5.26, rel=REL)
    pipes = [x for x in p.values() if x["id"].startswith("pipe_")]
    assert len(pipes) == 9
    riser = p["riser_inlet1"]
    assert riser["end"][2] == pytest.approx(s["M12.CHAMBER.INLET.C1.z_mouth"]["value"], rel=1e-9)


def test_level_track_from_m11_balance(demo):
    """Level = V(h) / S, S = 9.75 x 6 = 58.5 m2; first hour full: 205 / 58.5 = 3.50 m."""
    tr = demo["scene"]["tracks"][0]
    s = demo["steps"]
    assert tr["source"].startswith("bilan horaire M11")
    assert len(tr["values"]) == 24
    for v, sid in zip(tr["values"], tr["sources"], strict=True):
        assert v == pytest.approx(s[sid]["value"] / 58.5, rel=1e-9)
    assert tr["values"][0] == pytest.approx(3.50, rel=REL)
    assert min(tr["values"]) < 3.5  # the level moves over the day


def test_summary_and_checks(demo):
    sm = demo["summary"]
    assert sm["checks"]["failed"] == []
    assert sm["volume_m3"] == pytest.approx(204.75, rel=REL)
    assert sm["leak_test"]["loss_allowed_l_day"] == pytest.approx(105.4, rel=REL)
    assert demo["meta"]["texts"]["title"] == "Cuve rectangulaire 3D"


def test_missing_sources_catches_a_hand_drawn_part():
    sc = Scene(title="t", kind="rect", bounds=((0, 0, 0), (1, 1, 1)), parts=[
        Part(id="a", label="a", group="structure", shape="box", min=(0, 0, 0), size=(1, 1, 1),
             sources=["M12.X"]),
    ], tracks=[Track(id="t", label="t", source="s", target="a", t_h=[0], values=[1], unit="m",
                     sources=["M11.Y"])])  # fmt: skip
    assert sc.missing_sources({"M12.X"}) == ["M11.Y"]
    assert sc.part("a").size == (1, 1, 1)


def test_api_route(demo, monkeypatch, tmp_path):
    monkeypatch.setattr(rect_study, "demo_contract", lambda: demo)
    app = api.create_app(tmp_path, tmp_path / "validation")
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert th.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    port = srv.servers[0].sockets[0].getsockname()[1]
    try:
        import json

        with urlopen(f"http://127.0.0.1:{port}/api/cuve-rect/demo") as r:
            got = json.load(r)
        assert len(got["scene"]["parts"]) == len(demo["scene"]["parts"])
        with urlopen(f"http://127.0.0.1:{port}/js/views/cuve3d.js") as r:
            assert b"mountTank" in r.read()
        try:
            import ifcopenshell  # noqa: F401
        except ImportError:
            return
        with urlopen(f"http://127.0.0.1:{port}/api/cuve-rect/demo.ifc") as r:  # R7
            assert "cuve-rectangulaire.ifc" in r.headers["Content-Disposition"]
            assert r.read().startswith(b"ISO-10303-21;")
    finally:
        srv.should_exit = True
