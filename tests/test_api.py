"""Studio API: a real server on a free port, queried over HTTP (contract of spec_studio §2)."""

import asyncio
import json
import math
import re
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import uvicorn

from hydra_etudes import api
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput, StudyResult
from hydra_etudes.serialize import to_contract

REL = 0.01
DEMO = load_config("ui_fr")["demo_project"]
SLUG = "demo-chateau-100-m3"



@pytest.fixture(scope="module", autouse=True)
def _pre_review(pre_review_config):
    """Hand values of this module: config before review C6-C10 (tests/conftest.py)."""
    yield

@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """(base url, output root) of a running Studio server."""
    root = tmp_path_factory.mktemp("outputs")
    app = api.create_app(root, root / "validation")
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    t0 = time.perf_counter()
    while not srv.started:
        assert thread.is_alive() and time.perf_counter() - t0 < 20
        time.sleep(0.02)
    port = srv.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}", root
    srv.should_exit = True
    thread.join(10)


def fetch(url, body=None):
    """(status, headers, bytes); `body` -> POST JSON."""
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(Request(url, data, {"Content-Type": "application/json"}), timeout=60) as r:
            return r.status, r.headers, r.read()
    except HTTPError as e:
        return e.code, e.headers, e.read()


@pytest.fixture(scope="module")
def demo(server):
    """(demo JSON, seconds seen by the client)."""
    t0 = time.perf_counter()
    status, _, data = fetch(f"{server[0]}/api/study/demo")
    assert status == 200
    return json.loads(data), time.perf_counter() - t0


@pytest.mark.timing
def test_demo_under_10_s(demo):
    d, seconds = demo
    assert seconds < 10
    assert 0 < d["meta"]["run_time_s"] <= seconds


def test_contract_keys(demo):
    d, _ = demo
    expected = {
        "meta": "project run_time_s engine_version code_system demo_assumptions",
        "hydraulics": "hourly_table levels pipes",
        "epanet": "nodes links times pressure velocity flow tank_level",
        "geometry": "elements",
        "loads": "table wind_profile housner combinations",
        "structure": "sections top_displacement periods",
        "rc": "elements wall_bands",
        "foundation": "cases raft iterations",
    }
    for key, names in expected.items():
        assert set(names.split()) <= set(d[key]), key
    assert {"modules", "trace", "validation"} <= set(d)
    rows = (
        (d["modules"], "id name status run_time_ms checks_ok checks_ko"),
        (d["epanet"]["nodes"], "id x y elev"),
        (d["epanet"]["links"], "id from to dn length"),
        (d["geometry"]["elements"], "name type dims volume z0 z1"),
        (d["loads"]["wind_profile"], "z q t"),
        (d["structure"]["sections"], "z N V M"),
        (d["rc"]["elements"], "name As_req As_min bars As_prov checks"),
        (d["rc"]["wall_bands"], "band h T As_req bars"),
        (d["foundation"]["cases"], "combo N M e smax smin s34 FS_overturning FS_sliding ok"),
    )
    for items, names in rows:
        assert items and all(set(names.split()) <= set(x) for x in items), names
    assert set(d["loads"]["housner"]) == {"mi", "mc", "hi", "hc", "Ti", "Tc", "Vi", "Vc"}


def test_hydraulics_for_the_studio(demo):
    """Data of the Hydraulique and EPANET views: 900 * 1.02^10 = 1097.1 inhabitants at year 10."""
    h = demo[0]["hydraulics"]
    years = h["population_by_year"]
    assert len(years) == 26 and years[0] == 900 and years[-1] == h["Pn"] == 1477
    assert years[10] == pytest.approx(1097.1, rel=REL)
    assert {p["role"] for p in h["pipes"]} == set(load_config("ui_fr")["pipe_roles"])
    e = demo[0]["epanet"]
    ids = {n["id"] for n in e["nodes"]}
    assert all({x["from"], x["to"]} <= ids for x in e["links"])
    assert all(len(v) == 24 for k in ("pressure", "velocity", "flow") for v in e[k].values())


def test_modules_and_meta(demo):
    d, _ = demo
    ids = ["M1", "M1b", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9"]
    assert [m["id"] for m in d["modules"]] == ids
    assert all(m["status"] == "ok" and m["run_time_ms"] > 0 for m in d["modules"])
    assert sum(m["run_time_ms"] for m in d["modules"]) <= d["meta"]["run_time_s"] * 1e3
    checks = [s for s in d["trace"] if s["check"]]
    assert sum(m["checks_ok"] for m in d["modules"]) == len(checks) == d["meta"]["checks_ok"]
    assert d["meta"]["watermark"].startswith("PROTOTYPE")
    assumptions = {a["key"]: a for a in d["meta"]["demo_assumptions"]}
    assert assumptions["hydraulics.fire_reserve_m3"]["value"] == 30
    assert assumptions["project.seismic_ag_g"]["value"] == 0.10
    assert "to confirm by engineer" in assumptions["foundation.core_ratio.ACC"]["note"]
    assert assumptions["foundation.uplift_allowed.ACC"]["value"] is True
    assert "wind.q10_normal_kpa" not in assumptions  # given by the project


def test_epanet_series(demo):
    e = demo[0]["epanet"]
    assert e["times"] == list(range(24))
    nodes = {n["id"]: n for n in e["nodes"]}
    links = {x["id"]: x for x in e["links"]}
    assert len(nodes) == 16 + 3 and len(links) == 24 + 3  # SRC, PS, TANK; PUMP, INLET, MAIN
    assert set(e["pressure"]) == set(nodes) and set(e["velocity"]) == set(e["flow"]) == set(links)
    for group in (e["pressure"], e["velocity"], e["flow"], {"tank": e["tank_level"]}):
        assert all(len(v) == 24 and all(map(math.isfinite, v)) for v in group.values())
    # grid spacing 150 m: N44 (row 4, column 4) at (450, 450); critical user level 105 m
    assert [nodes["N44"][k] for k in ("x", "y", "elev")] == pytest.approx([450, 450, 105])
    assert (links["H11"]["from"], links["H11"]["to"], links["H11"]["length"]) == ("N11", "N12", 150)
    assert links["PUMP"]["dn"] is None and links["PUMP"]["type"] == "pump"
    # tank starts half full: 0.5 x 3.55 = 1.775 m
    assert e["tank_level"][0] == pytest.approx(1.775, rel=REL)
    # at 12 h: Qmoy 177.24 m3/day = 2.0514 L/s x 7.0 x 24 / 100 = 3.446 L/s leaves the tank
    assert e["flow"]["MAIN"][12] == pytest.approx(3.446, rel=REL)
    # V = Q / A in the main, at every hour
    d_int = next(p["D_int_m"] for p in demo[0]["hydraulics"]["pipes"] if p["role"] == "outlet")
    for q, v in zip(e["flow"]["MAIN"], e["velocity"]["MAIN"], strict=True):
        assert v == pytest.approx(abs(q) / 1000 / (math.pi * d_int**2 / 4), rel=REL)
    # same values as the peak-hour table
    for row in e["summary"]["nodes_peak"]:
        assert e["pressure"][row["id"]][12] == pytest.approx(row["pressure_m"])


def test_wind_profile(demo):
    """Top: q = 0.7 x 2.5 x (24.3 + 18) / (24.3 + 60) = 0.878 kPa. The profile integrates to
    the traced base shear and shaft base moment (shaft base at -1.20 m)."""
    ld = demo[0]["loads"]
    w = ld["wind_profile"]
    dz = 24.3 / len(w)
    assert w[-1]["q"] == pytest.approx(0.878, rel=REL)
    assert sum(x["t"] for x in w) * dz == pytest.approx(ld["wind"]["V_kn"])
    m = sum(x["t"] * (x["z"] + 1.2) for x in w) * dz
    assert m == pytest.approx(ld["wind"]["M_shaft_base_knm"])
    # same resultant for the drawing: sum(t z) / sum(t)
    z_r = sum(x["t"] * x["z"] for x in w) / sum(x["t"] for x in w)
    assert ld["wind"]["z_resultant_m"] == pytest.approx(z_r)


def test_geometry_and_loads_for_the_studio(demo):
    """Data of the Géométrie and Charges views."""
    d, _ = demo
    names = load_config("ui_fr")["tower_elements"]
    rows = {r["name"]: r for r in d["loads"]["table"]}
    assert set(rows) == set(names) and all(rows[k]["label"] == v for k, v in names.items())
    assert all(e["label"] == names[e["name"]] for e in d["geometry"]["elements"])
    steps = {s["id"]: s for s in d["trace"]}
    for name, row in rows.items():  # every weight opens its calculation
        assert steps[f"M3.TD.{name}"]["value"] == row["weight_kn"]
    assert all(f"M2.EL.{e['name']}.V" in steps for e in d["geometry"]["elements"])
    # ag = 0.10 g: Sd = 1.962 and 0.5898 m/s2 -> d = 1.5*1.962*0.07022^2, 1.0*0.5898*0.41283^2
    s = d["loads"]["seismic"]
    assert s["d_i_m"] == pytest.approx(0.01451, rel=REL)
    assert s["d_c_m"] == pytest.approx(0.1005, rel=REL)
    # governing combinations: same steps as the checks, named in the combinations table
    governing = {g["step"]: g["combo"] for g in d["loads"]["governing"]}
    assert set(governing) == set(load_config("ui_fr")["governing_steps"])
    cases = {c["combo"]: c["FS_overturning"] for c in d["foundation"]["cases"]}
    lowest = min((k for k in cases if cases[k] is not None), key=cases.get)
    assert governing["M6.STAB.overturning"] == lowest == "ACC2_FULL"
    assert set(governing.values()) <= {c["combo"] for c in d["loads"]["combinations"]}


def test_structure_sections(demo):
    d, _ = demo
    sections = d["structure"]["sections"]
    rows = {c["combo"]: c for c in d["loads"]["combinations"]}
    assert len(rows) == 12 and len(sections) == 12  # 6 combinations x 2 cases; every 2 m + top
    for s in sections:
        assert set(s["N"]) == set(s["V"]) == set(s["M"]) == set(rows)
    base = sections[0]
    assert base["z"] == pytest.approx(-1.2)
    for k, c in rows.items():  # M4 base = M3 combinations
        assert base["N"][k] == pytest.approx(c["N_shaft_base_kn"], rel=REL)
        assert base["V"][k] == pytest.approx(c["V_shaft_base_kn"], rel=REL, abs=1e-6)
        assert base["M"][k] == pytest.approx(c["M_shaft_base_knm"], rel=REL, abs=1e-6)


def test_wall_bands(demo):
    """Band 1 (bottom): T = 10 x 3.55 x 3.00 = 106.5 kN/m; `ok` is a real boolean."""
    band = demo[0]["rc"]["wall_bands"][0]
    assert (band["h"], band["T"]) == (pytest.approx(3.55), pytest.approx(106.5, rel=REL))
    assert band["ok"] is True and band["As_prov"] >= band["As_req"]


def test_foundation(demo):
    f = demo[0]["foundation"]
    assert f["raft"]["d"] == pytest.approx(8.45)
    assert len(f["cases"]) == 12 and all(c["ok"] for c in f["cases"])
    acc2 = next(c for c in f["cases"] if c["combo"] == "ACC2_FULL")
    assert acc2["e"] == pytest.approx(2.083, rel=REL)  # hand value of test_demo


def test_structure_rc_foundation_for_the_studio(demo):
    """Data of the Structure, Ferraillage and Fondation views: every number opens its step."""
    d, _ = demo
    steps = {s["id"]: s for s in d["trace"]}
    levels = [s["z"] for s in d["structure"]["sections"]]
    assert set(d["structure"]["deformed"]) == {c["combo"] for c in d["loads"]["combinations"]}
    for combo, points in d["structure"]["deformed"].items():
        assert [p["z"] for p in points] == levels
        assert steps[f"M4.DEF.{combo.replace('_', '.')}"]["value"] == points[-1]["u"]
        for k in range(len(levels)):
            assert f"M4.STAT.{combo.replace('_', '.')}.S{k:02d}.M" in steps
    parts = {e["name"] for e in d["geometry"]["elements"]}
    for e in d["rc"]["elements"] + d["foundation"]["raft"]["steel"]:
        assert e["part"] in parts and f"{e['step']}.As_req" in steps
    assert {r["part"] for r in d["cost"]["steel_ratios"]} == parts
    # bands from the tank floor to the water level
    bands = d["rc"]["wall_bands"]
    assert bands[0]["z0"] == 0 and bands[-1]["z1"] == pytest.approx(3.55)
    # raft diameters tried: 7.20 -> 8.45 by 0.25 m, then 8.45 confirmed by the second pass
    tries = [[t["Dr_m"] for t in i["raft"]] for i in d["design_loop"]["iterations"]]
    assert tries[0] == pytest.approx([7.2, 7.45, 7.7, 7.95, 8.2, 8.45])
    assert tries[1] == pytest.approx([8.45])
    acc2 = next(c for c in d["foundation"]["cases"] if c["combo"] == "ACC2_FULL")
    assert acc2["M_stab"] == pytest.approx(4272.0 * 8.45 / 2, rel=REL)


def test_files(server, demo):
    url, root = server
    files = demo[0]["files"]
    assert {f["kind"] for f in files} == set(load_config("ui_fr")["downloads"])
    for f in files:
        status, headers, data = fetch(url + f["url"])
        assert status == 200 and f["name"] in headers["Content-Disposition"]
        assert data == next((root / SLUG).rglob(f["name"])).read_bytes()
    assert fetch(f"{url}/api/files/plan_chateau.dxf")[0] == 200  # no slug: the demo study


@pytest.mark.parametrize(
    "path",
    [
        "absent.docx",
        "trace.json?slug=other",
        "secret.txt?slug=..",
        "secret.txt?slug=.",
        "..%2Fsecret.txt",
        "..%5Csecret.txt",
        "epanet",
    ],
)
def test_files_stay_in_the_study_folder(server, demo, path):
    url, root = server
    (root / "secret.txt").write_text("x", encoding="utf-8")
    assert fetch(f"{url}/api/files/{path}")[0] == 404


def test_previews(server, demo):
    """First sheets with computed formulas (same totals as M8 and M1b), drawing as SVG, texts."""
    d, url = demo[0], server[0]
    files = {f["kind"]: f for f in d["files"]}
    assert files["note"]["preview"] is None  # shown from the trace
    got = {}
    for kind, f in files.items():
        if f["preview"]:
            status, _, data = fetch(url + f["preview"])
            assert status == 200, kind
            got[kind] = json.loads(data)
    assert {k: v["type"] for k, v in got.items()} == {
        "quantities": "sheet", "epanet": "sheet", "structure": "sheet", "drawing": "drawing",
        "M1b_inp": "text", "results": "text", "trace": "text",
    }  # fmt: skip
    cells = {r[0]["value"]: r[1]["value"] for r in got["quantities"]["rows"]}
    assert cells["Concrete [m3]"] == pytest.approx(d["cost"]["concrete_m3"])
    assert cells["Steel [kg]"] == pytest.approx(d["cost"]["steel_kg"])
    assert cells["Steel [t]"] == pytest.approx(7.684, rel=REL)
    cells = {r[0]["value"]: r[1]["value"] for r in got["epanet"]["rows"]}
    assert cells["Nodes below Pmin at peak"] == 0
    assert cells["Max velocity [m/s]"] == pytest.approx(0.7234, rel=REL)
    for v in got.values():  # no formula is left without its value
        for row in v.get("rows", []):
            assert all(c["formula"] is None or c["value"] != c["formula"] for c in row)
    assert got["drawing"]["svg"].count("<path") > 50
    assert "[JUNCTIONS]" in got["M1b_inp"]["text"]
    for f in d["files"]:
        assert f["size"] == len(fetch(url + f["url"])[2])


@pytest.mark.parametrize(
    "path",
    [
        "absent.dxf",
        "trace.json?slug=other",
        "secret.inp?slug=..",
        "secret.inp?slug=.",
        "..%2Fsecret.inp",
        "..%5Csecret.inp",
        "epanet",
        "note_de_calcul.docx",  # exists, but has no preview
    ],
)
def test_previews_stay_in_the_study_folder(server, demo, path):
    url, root = server
    (root / "secret.inp").write_text("x", encoding="utf-8")
    status, _, data = fetch(f"{url}/api/preview/{path}")
    assert status == 404 and b'"x"' not in data


def test_broken_file_is_explained(server, demo):
    url, root = server
    (root / SLUG / "broken.xlsx").write_bytes(b"not a workbook")
    status, _, data = fetch(f"{url}/api/preview/broken.xlsx")
    assert status == 500 and "aperçu" in json.loads(data)["detail"][0]


def test_note_has_every_step_once(demo):
    """Same chapters as the Word file, every CalcStep in one of them."""
    d = demo[0]
    note, steps = d["note"], {s["id"]: s for s in d["trace"]}
    assert {c["number"]: c["title"] for c in note["chapters"]} == load_config("outputs")["chapters"]
    rows = [r for c in note["chapters"] for s in c["sections"] for r in s["steps"]]
    assert len(rows) == len(steps) and {r["id"] for r in rows} == set(steps)
    by_id = {r["id"]: r for r in rows}
    assert by_id["M1.POP.Pn"]["result"].endswith("= 1477 inhab")
    assert by_id["M1.LEV.check_height"]["check"].startswith("✔ OK")


def test_file_content_is_escaped_in_the_pages():
    """File content, project names and messages are only inserted by html`` (which escapes), as
    textContent, or as an image: no raw ${...} is given to innerHTML by the three last views."""
    for name in ("deliverables", "validation", "presentation"):
        text = (api.STUDIO_DIR / "js" / "views" / f"{name}.js").read_text(encoding="utf-8")
        for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
            assert not (value.startswith("`") and "${" in value), (name, value)
        assert "insertAdjacentHTML" not in text and "new Html" not in text


def test_post_study(server):
    """The posted inputs reach the engine: ag = 0 -> no Housner model, no ACC combination."""
    body = {**DEMO, "project_name": "Sans séisme", "seismic_ag_g": 0.0}
    status, _, data = fetch(f"{server[0]}/api/study", body)
    d = json.loads(data)
    assert status == 200
    assert d["meta"]["project"] == body and d["meta"]["slug"] == "sans-seisme"
    assert d["loads"]["housner"] is None
    assert not any(k.startswith("ACC") for k in d["structure"]["sections"][0]["N"])
    keys = {a["key"] for a in d["meta"]["demo_assumptions"]}
    assert "project.population" in keys and "project.seismic_ag_g" not in keys


def test_post_errors_in_french(server):
    url = f"{server[0]}/api/study"
    status, _, data = fetch(url, {**DEMO, "population": 0})
    assert status == 422
    assert json.loads(data)["detail"] == ["Population (habitants) : doit être supérieur à 0"]
    status, _, data = fetch(url, {**DEMO, "critical_user_level_m": 500})
    assert status == 422 and "cote de l'usager critique" in json.loads(data)["detail"][0]
    status, _, data = fetch(url, {"foo": 1})
    assert status == 422 and "foo : champ inconnu" in json.loads(data)["detail"]
    status, _, data = fetch(url, {**DEMO, "support_type": "columns"})
    assert status == 501 and "poteaux" in json.loads(data)["detail"][0]


@pytest.mark.slow
def test_validation(server, demo):
    from hydra_etudes.validation import reference_files

    assert demo[0]["validation"] is None  # validation.json did not exist yet
    status, _, data = fetch(f"{server[0]}/api/validation")
    v = json.loads(data)
    assert status == 200 and v["ok"] is True
    assert len(v["summary"]) == len(reference_files()) >= 4 and v["items"]
    status, headers, data = fetch(f"{server[0]}/api/validation/report")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert "Validation report" in data.decode("utf-8")


def test_static_page(server):
    status, headers, data = fetch(server[0] + "/")
    assert status == 200 and headers["Cache-Control"] == "no-cache"
    assert "PROTOTYPE – NE PAS UTILISER POUR EXÉCUTION" in data.decode("utf-8")


def test_studio_files(server, demo):
    """Every module is served as JavaScript, imports existing files, pins its CDN versions, and
    names steps that the demo study really has."""
    steps = {s["id"] for s in demo[0]["trace"]}
    files = [p for p in api.STUDIO_DIR.rglob("*") if p.suffix in (".html", ".js", ".css")
             and "vendor" not in p.relative_to(api.STUDIO_DIR).parts]  # fmt: skip (phase 7 copies)
    assert len(files) > 10
    for path in files:
        text = path.read_text(encoding="utf-8")
        for url in re.findall(r"https?://[^\s\"'`]+", text):
            assert url.startswith("https://cdn.jsdelivr.net/npm"), (path.name, url)
        for lib in re.findall(r"(?:npm|CDN\})/([^/\s]+)/", text):
            assert re.fullmatch(r"[\w.-]+@\d+\.\d+\.\d+", lib), (path.name, lib)
        if path.suffix == ".js":
            status, headers, _ = fetch(f"{server[0]}/{path.relative_to(api.STUDIO_DIR).as_posix()}")
            assert status == 200 and "javascript" in headers["Content-Type"]
            for ref in re.findall(r'from "(\.[^"]+)"', text):
                assert (path.parent / ref).is_file(), (path.name, ref)
            named = set(re.findall(r'"(M\d+b?\.[A-Z]+\.\w+)"', text))
            assert named <= steps, path.name


def test_form(server):
    status, _, data = fetch(f"{server[0]}/api/form")
    form = json.loads(data)
    assert status == 200 and form["project"] == DEMO
    assert set(form["fields"]) == set(DEMO) == set(ProjectInput.model_fields)
    assert form["pipe_roles"]["inlet"] == "Adduction"
    assert form["soil_classes"] == list("ABCDE") and "shaft" in form["support_types"]


def test_trace_titles_and_links(demo):
    steps = {s["id"]: s for s in demo[0]["trace"]}
    assert all(s["title_fr"] for s in steps.values() if s["check"])  # checks are all in French
    assert steps["M5.SHAFT.check_MRd"]["title_fr"] == "Résistance du fût en flexion composée"
    for s in steps.values():
        for symbol, target in s["links"].items():
            assert symbol in s["inputs"] and target != s["id"]
            assert target in steps or target.removeprefix("project:") in DEMO
    expected = {
        ("M1.POP.Pn", "P0"): "project:population",
        ("M1.NEED.Qdom", "Pn"): "M1.POP.Pn",
        ("M2.GEO.V", "Hw"): "M2.GEO.Hw",
        ("M5.WALL.B1.As_ser", "T"): "M3.HOOP.B1",
        ("M5.WALL.B1.As_u", "fsu"): "M5.MAT.fsu",  # kPa here, MPa in the materials
        ("M6.SOIL.ACC2.FULL.M", "M_sb"): "M3.COMB.ACC2.FULL.M_sb",  # ACC1 has the same value
        ("M4.STAT.N_max", "N_ELS1_FULL"): "M4.STAT.ELS1.FULL.S00.N",
        ("M6.STAB.overturning", "FS"): "M6.STAB.ACC2.FULL.FS_o",
    }
    assert {k: steps[k[0]]["links"].get(k[1]) for k in expected} == expected


def test_module_without_data_is_not_implemented():
    d = to_contract(StudyResult(inputs=ProjectInput(**DEMO)))
    assert {m["status"] for m in d["modules"]} == {"not_implemented"}
    for key in ("hydraulics", "epanet", "geometry", "loads", "structure", "rc", "foundation"):
        assert d[key] is None
    assert d["files"] == [] and d["trace"] == [] and d["note"] is None


@pytest.mark.parametrize(
    "connection, client_leaves, expected",
    [
        (b"close", True, ["body+", "left", "end"]),  # the server closes after the client
        (b"close", False, ["body+", "end"]),  # a client that never leaves: bounded wait
        (b"keep-alive", True, ["body"]),  # browsers: nothing changes
    ],
)
def test_server_closes_after_the_client(connection, client_leaves, expected):
    """Closing behind unsent data loses the end of the response on Windows (WinError 10054)."""
    events = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "headers": [(b"content-length", b"3")]})
        await send({"type": "http.response.body", "body": b"abc"})

    async def receive():
        if not client_leaves:
            await asyncio.sleep(60)
        events.append("left")
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            more = "+" if message.get("more_body") else ""
            events.append(("body" if message["body"] else "end") + more)

    scope = {"type": "http", "headers": [(b"connection", connection)]}
    asyncio.run(api.CloseAfterClient(app, wait_s=0.05)(scope, receive, send))
    assert events == expected


def test_failed_study_is_explained(server, monkeypatch):
    def boom(*_):
        raise ValueError("no DN large enough")

    monkeypatch.setattr(ui, "launch", boom)
    status, _, data = fetch(f"{server[0]}/api/study", DEMO)
    assert status == 500 and "no DN large enough" in json.loads(data)["detail"][1]
