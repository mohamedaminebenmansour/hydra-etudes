"""Network section of the Studio (spec_studio_reseau): slider grid, API routes, empty states.

Synthetic profiles in a temporary folder; the private ones are only read at run time, if present.
"""

import http.client
import io
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

import openpyxl
import pytest
import uvicorn

from hydra_etudes import api
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import batch, grid, hydraulics, scenarios, water_hammer
from hydra_etudes.m10_reseau.outputs import run_outputs
from hydra_etudes.m10_reseau.studio import DEMO_DIR, PROFILES_DIR, NetworkData, NetworkError

REL = 0.01
T = load_config("ui_fr")["network"]
CFG = load_config("network_outputs")
DEMO = "DEMO_profil_synthetique"
HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
# 300 m down at 2 %, then 300 m up at 3 %; pipe 1.10 m under the ground; H0 DEMO = 110 + 30 m
VALLEY = [110.0 - 0.6 * i if i <= 10 else 104.0 + 0.9 * (i - 10) for i in range(21)]
META = {
    "status": "ok", "flags": ["1 planche lue sur 2"], "DE_mm": 110.0, "PN_bar": 16.0, "plan": "P-1",
    "from": "OSD 1", "to": "N1", "equipment": [{"name": "Vidange", "pk_approx_m": 300.0}],
}  # fmt: skip


def put(folder, name):
    rows = (f"{i + 1},{30 * i},{z:.2f},{z - 1.1:.2f},1.10,\n" for i, z in enumerate(VALLEY))
    (folder / f"{name}.csv").write_text(HEADER + "".join(rows), encoding="utf-8")
    (folder / f"{name}.meta.json").write_text(json.dumps(META), encoding="utf-8")
    return folder / f"{name}.csv"


@pytest.fixture(scope="module")
def folders(tmp_path_factory):
    """(profiles, outputs): "valley" is calculated, "not yet" is not."""
    root = tmp_path_factory.mktemp("network")
    profiles, out = root / "profiles", root / "outputs"
    profiles.mkdir()
    put(profiles, "valley")
    batch.run_batch(profiles, out, date="2026-12-04")
    put(profiles, "not yet")
    (profiles / "secret.txt").write_text("secret", encoding="utf-8")
    (out / "secret.json").write_text('"secret"', encoding="utf-8")
    (out / "reseau-valley" / "secret.json").write_text('"secret"', encoding="utf-8")
    return profiles, out


@pytest.fixture(scope="module")
def study(folders):
    return scenarios.run_profile(folders[0] / "valley.csv", epanet=False)[0]


@pytest.fixture(scope="module")
def port(folders):
    app = api.create_app(folders[1], folders[1] / "validation", profiles_dir=folders[0])
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    yield srv.servers[0].sockets[0].getsockname()[1]
    srv.should_exit = True
    thread.join(10)


def ask(port, path, body=None, host=None):
    """(status, headers, bytes). http.client sends the path as it is: `..` is not simplified."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Host": host or f"127.0.0.1:{port}", "Content-Type": "application/json"}
    c.request("POST" if body is not None else "GET", path,
              None if body is None else json.dumps(body), headers)  # fmt: skip
    r = c.getresponse()
    out = r.status, r.headers, r.read()
    c.close()
    return out


# Grid ---------------------------------------------------------------------------------------------


def test_grid_by_hand(study):
    """DE 110 PN 16 (SDR11, e = 10 mm): Di = 90 mm, A = 6.362e-3 m2;
    Q DEMO at 0.6 m/s = 3.817 L/s."""
    g = grid.flow_head(study)
    i = next(k for k, f in enumerate(g.flows) if f.adopted)
    assert g.flows[i].Q_l_s == pytest.approx(3.817, rel=REL)
    half = next(k for k, f in enumerate(g.flows) if f.Q_l_s == pytest.approx(1.909, rel=REL))
    assert g.flows[half].V_m_s == pytest.approx(0.30, rel=REL)
    h = next(k for k, x in enumerate(g.heads) if x.H0_m == 150.0)
    # lowest point 11: pipe at 104.0 - 1.1 = 102.9; 150 - 102.9 = 47.1 m = 4.71 bar; PN 16 = 160 m
    assert g.heads[h].P_stat_max_bar == pytest.approx(4.71, rel=REL)
    assert g.heads[h].P_stat_max_point == 11
    assert g.heads[h].pn_line_m == pytest.approx(150.0 - 160.0 * 0.85)  # PFA at 30 °C (C3)
    # depth 1.10 = cover 1.00 + DE 0.11 at every point: projet = bottom of the pipe (deduced),
    # axis = projet + Di / 2. End: 113.0 - 1.1 + 0.045 = 111.945; 600 m, 5 % singular losses
    assert study.profile.level_reference == "invert"
    f = g.flows[i]
    assert f.dH_m == pytest.approx(600 * 1.05 * f.J_m_m, rel=1e-9)
    assert g.nodes[i][h].P_dyn_end_m == pytest.approx(150.0 - f.dH_m - 111.945, abs=1e-6)
    # V_min of the shared criteria (C5) = 0.30 m/s: met at half flow, failed at a quarter
    vmin = f"M10.HYD.{study.results[0].scenario.id}.check_Vmin"
    quarter = next(k for k, f in enumerate(g.flows) if f.Q_l_s == pytest.approx(0.954, rel=REL))
    assert vmin not in g.nodes[half][h].failed and vmin in g.nodes[quarter][h].failed


@pytest.mark.parametrize("csv", ["valley", DEMO])
def test_every_node_is_the_engine(folders, csv):
    """Each (Q, H0) of the grid gives what the engine gives when it runs with these values."""
    path = folders[0] / "valley.csv" if csv == "valley" else DEMO_DIR / f"{csv}.csv"
    st = scenarios.run_profile(path, epanet=False)[0]
    g, base = grid.flow_head(st), st.results[0]
    seen = set()
    for i, f in enumerate(g.flows):
        for j in range(0, len(g.heads), 3):
            h, n = g.heads[j], g.nodes[i][j]
            scn = base.scenario.model_copy(update={"Q_m3_s": f.Q_l_s / 1000, "H0_m": h.H0_m})
            r, _ = hydraulics.run(st.profile, st.resolved.pipe, scn)
            w, _ = water_hammer.run(st.profile, st.resolved.pipe, r, closure_time_s=0.0)
            assert n.H_m == pytest.approx([p.H_m for p in r.points], abs=1e-9)
            assert n.P_dyn_m == pytest.approx([p.P_dyn_m for p in r.points], abs=1e-9)
            assert h.P_stat_m == pytest.approx([p.P_stat_m for p in r.points], abs=1e-9)
            assert f.H0_required_m == pytest.approx(r.H0_required_m, abs=1e-9)
            assert f.V_m_s == pytest.approx(r.V_m_s)
            assert (n.P_min_m, n.P_max_bar) == pytest.approx((w.P_min_m, w.P_max_bar), abs=1e-9)
            assert set(n.failed) == {*r.failed, *w.failed}
            seen |= set(n.failed)
    assert len(seen) >= 3  # the grid goes beyond the limits (V_max 1.5 m/s of C5 not reached)


def test_closures(study):
    """Michaud: dH = 2 L V / (g T) = 2 x 600 x 0.6 / (9.81 x 20) = 3.67 m; 2 L / a = 3.5 s."""
    nodes = grid.closures(study)
    assert nodes[0].T_s == 0 and nodes[0].rapid and nodes[0].adopted
    at20 = next((n for n in nodes if n.T_s == 20), None) or grid.closure_node(
        study.results[0],
        water_hammer.run(study.profile, study.resolved.pipe, study.results[0],
                         closure_time_s=20.0)[0],
        adopted=False, minimum=False,
    )  # fmt: skip
    assert not at20.rapid and at20.dH_m == pytest.approx(3.67, rel=REL)
    # envelope: static level + dH everywhere, 140 + 3.67
    assert at20.H_max_m == pytest.approx([143.67] * 21, rel=1e-3)
    dH = [n.dH_m for n in nodes]
    assert dH == sorted(dH, reverse=True)


def test_nodes_and_classes():
    cfg = {"below_m": 10, "above_m": 20, "steps_m": [1, 2, 5, 10], "max_nodes": 24}
    # 130.5 to 160.5: 30 m, 1 m = 30 intervals, 2 m = 15 -> every 2 m from 130 to 162, and 140.5
    nodes = grid.head_nodes(140.5, 140.5, cfg)
    assert nodes == sorted([*map(float, range(130, 163, 2)), 140.5])
    assert grid.classes([-0.1, 1.9, 2.0], [2, 2, 2]) == "nlo"
    assert grid.static_classes([160.0, 160.1], 160.0) == "ox"
    times = {"times_s": [0, 5, 10, 20, 60], "critical_times": 3}
    assert grid.closure_nodes(0, 4.0, 8.2, times) == [0, 5, 9, 10]  # end: max(12, 16.4)
    assert grid.closure_nodes(7, 1.0, None, times) == [0, 5, 7]


# API ----------------------------------------------------------------------------------------------


def test_index(port):
    status, _, data = ask(port, "/api/reseau")
    d = json.loads(data)
    assert status == 200 and d["private"]["available"]
    by = {p["name"]: p for p in d["profiles"]}
    assert set(by) == {"valley", "not yet", DEMO}
    assert by["valley"]["computed"] and by["valley"]["length_m"] == 600
    assert not by["not yet"]["computed"] and by["not yet"]["state"] == T["states"]["missing"]
    assert by[DEMO]["demo"] and by[DEMO]["source_pdf"] == T["demo_label"]
    s = d["synthesis"]
    assert [r["name"] for r in s["rows"]] == ["valley"] and s["rows"][0]["selectable"]
    assert set(s["short"]) <= {c["key"] for c in s["columns"]}


def test_profile_and_grid(port, folders):
    status, _, data = ask(port, "/api/reseau/profiles/valley")
    d = json.loads(data)
    assert status == 200 and d["notice"] == CFG["notice"] and d["flags"] and not d["stale"]
    assert len(d["points"]["pk"]) == len(d["levels"]["H"]) == len(d["levels"]["classes"]) == 21
    # no H0 and no Q in the data: both are DEMO and say so
    demo = {x["key"]: x for x in d["inputs"]}
    assert all(demo[k]["to_confirm"] and "DEMO" in demo[k]["origin"] for k in ("Q_l_s", "H0_m_ngt"))
    ids = {s["id"] for s in d["steps"]}
    assert {x["step"] for x in d["inputs"] if x["step"]} <= ids
    assert {r["step"] for r in d["equipment"]["rows"] if r["step"]} <= ids
    assert {b["step"] for b in d["blocks"]} <= ids
    assert [r["real_pk_m"] for r in d["equipment"]["rows"] if r["matched"]] == [300.0]

    status, _, data = ask(port, "/api/reseau/profiles/valley/grid")
    g = json.loads(data)
    a = g["adopted"]
    assert status == 200 and g["agrees"] and not g["warning"]
    node = g["nodes"][a["flow"]][a["head"]]
    assert node["H_m"] == d["levels"]["H"] and node["classes"] == d["levels"]["classes"]
    assert g["closures"][a["closure"]]["P_min_at_m"] == d["hammer"]["envelope"]["P_min_at_m"]
    assert {c for row in g["nodes"] for n in row for c in n["failed"]} <= set(g["checks"])


def test_changed_settings_are_announced(folders, monkeypatch):
    """Sliders calculated with other settings than the stored results: the page must say it."""
    net = NetworkData(folders[1], folders[0], DEMO_DIR)
    stored = net._load("valley")[0]
    res = stored.study.results[0]
    shifted = [p.model_copy(update={"H_m": p.H_m + 1}) for p in res.points]
    stored.study.results[0] = res.model_copy(update={"points": shifted})
    monkeypatch.setattr(net, "_load", lambda name: (stored,))
    g = net.grid("valley")
    assert not g["agrees"] and g["warning"] == T["grid_differs"]


def test_files_and_previews(port, folders):
    files = json.loads(ask(port, "/api/reseau/profiles/valley")[2])["files"]
    assert {f["kind"] for f in files} == set(T["files"])
    for f in files:
        status, headers, data = ask(port, f["url"])
        assert status == 200 and len(data) == f["size"], f["name"]
        assert f["name"] in headers["Content-Disposition"]
        if f["preview"]:
            assert ask(port, f["preview"])[0] == 200, f["name"]
    dxf = next(f for f in files if f["kind"] == "drawing")
    one = json.loads(ask(port, f"{dxf['preview']}&sheet=1")[2])
    two = json.loads(ask(port, f"{dxf['preview']}&sheet=2")[2])
    assert (
        one["sheets"] == two["sheets"]
        and len(one["sheets"]) >= 2
        and (one["sheet"], two["sheet"]) == (1, 2)
    )
    assert one["svg"] != two["svg"]
    far = json.loads(ask(port, f"{dxf['preview']}&sheet=999")[2])
    assert far["sheet"] == len(far["sheets"])


BAD = ["inconnu", "..", "../valley", "..\\valley", "valley.csv", "../../secret", "/etc/passwd",
       "secret", "C:\\Windows\\win.ini", "valley\x00", "%2e%2e%2fvalley", "VALLEY/..",
       " "]  # fmt: skip


@pytest.mark.parametrize("name", BAD)
def test_only_known_profiles(port, name):
    at = quote(name, safe="")
    for path in (f"/api/reseau/profiles/{at}", f"/api/reseau/profiles/{at}/grid",
                 f"/api/reseau/files/results.json?profile={at}",
                 f"/api/reseau/preview/results.json?profile={at}"):  # fmt: skip
        status, _, data = ask(port, path)
        assert status in (404, 405) and b"secret" not in data, path
    assert ask(port, f"/api/reseau/profiles/{at}/decisions", {"choices": {}})[0] in (404, 405)


def test_unknown_profile_is_explained(port):
    status, _, data = ask(port, "/api/reseau/profiles/inconnu")
    assert (status, json.loads(data)) == (404, {"detail": [T["unknown"]], "commands": []})


@pytest.mark.parametrize("file", ["secret.json", "../secret.json", "..\\secret.json", "..",
                                  "../../profiles/valley.csv", "valley.csv", "absent.dxf",
                                  "not yet_NOM.inp", "results.json/../secret.json"])  # fmt: skip
def test_only_output_files(port, folders, file):
    for at in (quote(file, safe=""), quote(file)):
        for kind in ("files", "preview"):
            status, _, data = ask(port, f"/api/reseau/{kind}/{at}?profile=valley")
            assert status == 404 and b"secret" not in data and b"pk_m" not in data


def test_other_host_is_refused(port):
    for path in ("/api/reseau", "/api/reseau/profiles/valley",
                 "/api/reseau/files/results.json?profile=valley"):  # fmt: skip
        assert ask(port, path, host="evil.example")[0] == 400


def test_decisions(port, folders):
    rows = json.loads(ask(port, "/api/reseau/profiles/valley")[2])["equipment"]["rows"]
    key = next(r["key"] for r in rows if r["key"])
    before = sorted(p.name for p in (folders[1] / "reseau-valley").iterdir())
    at = "/api/reseau/profiles/valley/decisions"
    status, headers, data = ask(port, at, {"choices": {key: "rejected"}})
    assert status == 200 and "decisions_equipements_valley.xlsx" in headers["Content-Disposition"]
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    table = list(ws.values)
    assert table[0][0] == CFG["notice"]
    start = next(i for i, r in enumerate(table) if r[0] == T["decisions"]["columns"][0])
    choices = [r[-1] for r in table[start + 1 :]]
    assert len(choices) == len(rows) and choices.count(T["decisions"]["rejected"]) == 1
    assert sorted(p.name for p in (folders[1] / "reseau-valley").iterdir()) == before
    for bad in ({key: "maybe"}, {"vidange-999": "accepted"}, {"": "accepted"}):
        assert ask(port, at, {"choices": bad})[0] == 422
    assert ask(port, at, {"choices": "x"})[0] == 422


# States without data ------------------------------------------------------------------------------


def test_not_computed(port):
    status, _, data = ask(port, "/api/reseau/profiles/not%20yet")
    d = json.loads(data)
    assert status == 409 and d["detail"][0] == T["not_computed"]["title"]
    assert d["commands"][0] == T["commands"]["batch"] and '"not yet.csv"' in d["commands"][1]


def test_clone_without_private_data(tmp_path):
    """No profile, no output: French message, commands, and the synthetic profile, calculated."""
    net = NetworkData(tmp_path / "outputs", tmp_path / "absent", DEMO_DIR)
    d = net.index()
    assert not d["private"]["available"] and d["private"]["title"] == "Données privées absentes"
    assert d["private"]["commands"] == [T["commands"]["import"], T["commands"]["batch"]]
    assert d["synthesis"] is None and d["no_synthesis"]["commands"]
    assert [p["name"] for p in d["profiles"]] == [DEMO] and d["default"] == DEMO
    p = net.profile(DEMO)
    assert p["demo"] and p["demo_label"] == T["demo_label"] and p["demo_note"]
    assert any("cavitation" in f for f in p["failures"])  # a failure is shown, not hidden
    assert net.grid(DEMO)["agrees"]
    none = NetworkData(tmp_path / "outputs", tmp_path / "absent", tmp_path / "absent")
    assert none.index()["profiles"] == [] and none.index()["default"] is None


def test_old_or_broken_results(tmp_path):
    profiles, out = tmp_path / "p", tmp_path / "o"
    profiles.mkdir()
    csv = put(profiles, "x")
    run_outputs(csv, out)
    net = NetworkData(out, profiles, tmp_path / "absent")
    assert net.profile("x")["stale"] == []
    results = out / "reseau-x" / CFG["files"]["results"]
    later = results.stat().st_mtime + 10

    os.utime(csv, (later, later))
    assert net.profile("x")["stale"] == [T["stale"].format(what=T["stale_profile"])]
    results.write_text("{ pas du json", encoding="utf-8")
    with pytest.raises(NetworkError) as e:
        net.profile("x")
    assert e.value.status == 500 and e.value.commands
    (out / CFG["batch"]["files"]["results"]).write_text("[]", encoding="utf-8")
    d = net.index()
    assert d["synthesis"] is None and "n'est pas lisible" in d["no_synthesis"]["messages"][0]
    shutil.rmtree(out)


# Pages --------------------------------------------------------------------------------------------


def test_pages_of_the_network():
    """No map tile, no external library; content only through html`` (which escapes)."""
    js = api.STUDIO_DIR / "js"
    files = [*sorted((js / "views").glob("net*.js")), js / "viz" / "longprofile.js"]
    assert len(files) == 9
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://|openstreetmap|leaflet", text, re.I), path.name
        for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
            assert not (value.startswith("`") and "${" in value), (path.name, value)
        assert "insertAdjacentHTML" not in text and "new Html" not in text


def test_demo_profile_is_synthetic():
    meta = json.loads((Path(DEMO_DIR) / f"{DEMO}.meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "synthétique" and "Synthetic data" in meta["disclaimer"]


def test_real_profiles():
    """Every private profile already calculated opens, and its grid agrees with its results."""
    net = NetworkData()
    names = [p["name"] for p in net.index()["profiles"] if p["computed"] and not p["demo"]]
    if not names:
        pytest.skip(f"private data absent: {PROFILES_DIR.name}")
    default = CFG["studio"]["default_profile"]
    for name in {default if default in names else names[0], names[-1]}:
        d, g = net.profile(name), net.grid(name)
        assert len(d["levels"]["H"]) == len(d["points"]["pk"])
        assert g["agrees"] or d["stale"]
