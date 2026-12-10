"""M11 Studio views of the whole study (spec_M11 §2, §4): route GET /api/etude/<name>/study and its
JSON contract, the step ids the views open, the views registered and served, no threshold, status
or address written in the JS. Real data: data/real/chaamba (private, tests skipped without it)."""

import http.client
import json
import re
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from hydra_etudes import api
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import studio_study as ss

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data" / "real"
HAS_DATA = (REAL / "chaamba" / "project.yaml").is_file()
needs_data = pytest.mark.skipif(not HAS_DATA, reason="data/real/chaamba absent")
JS = api.STUDIO_DIR / "js"
VIEWS = {  # route path -> (file, key of the labels)
    "besoins": ("aepbesoins.js", "besoins"),
    "reservoir": ("aepreservoir.js", "reservoir"),
    "pompage": ("aeppompage.js", "pompage"),
    "belier": ("aepbelier.js", "belier"),
    "quantites": ("aepquantites.js", "quantites"),
    "comparaison": ("aepcomparaison.js", "comparaison"),
}
SHARED = JS / "views" / "aepstudy.js"
CFG = load_config("etude_aep")
LABELS = load_config("ui_fr")["etude_aep"]["study"]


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
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    out = r.status, r.getheader("content-type"), r.read()
    c.close()
    return out


@pytest.fixture(scope="module")
def study():
    if not HAS_DATA:
        pytest.skip("data/real/chaamba absent")
    ss.clear_cache()
    return ss.study_contract("chaamba", REAL)


# ---- route and JSON contract ----


@pytest.mark.timing
@needs_data
def test_route_json_contract(tmp_path):
    """GET /api/etude/chaamba/study: 200, the sections of the study, the texts of ui_fr.yaml, the
    display settings of the config; a second call is served from the cache (same object)."""
    ss.clear_cache()
    srv, thread, port = _serve(api.create_app(tmp_path, tmp_path / "v", etude_root=REAL))
    try:
        status, kind, body = _get(port, "/api/etude/chaamba/study")
        t0 = time.perf_counter()
        status2, _, body2 = _get(port, "/api/etude/chaamba/study")
        cached_s = time.perf_counter() - t0
    finally:
        srv.should_exit = True
        thread.join(10)
    assert status == status2 == 200 and "json" in kind and body == body2
    d = json.loads(body)
    assert set(d) == {"meta", "project", "demand", "reservoir", "pumping", "water_hammer",
                      "quantities", "comparison", "steps"}  # fmt: skip
    m = d["meta"]
    assert m["project"] == "chaamba" and m["labels"] == LABELS
    assert m["notice"] == CFG["outputs"]["notice"] and "PROTOTYPE" in m["notice"]
    assert m["presentation"] == load_config("ui_fr")["etude_aep"]["presentation"]
    disp = m["display"]
    assert disp["statuses"] == CFG["compare"]["statuses"]
    assert set(disp["status_kinds"]) == set(disp["statuses"])
    assert disp["steg_peak_h"] == CFG["reservoir_behaviour"]["auto_schedule"]["steg_peak_h"]
    assert disp["hours_per_second"] == CFG["studio"]["study"]["hours_per_second"]
    assert "raw" not in d["project"] and "network" not in d
    assert cached_s < 2.0
    assert ss.study_contract("chaamba", REAL) is ss.study_contract("chaamba", REAL)


@needs_data
def test_counts_and_steps(study):
    """Same study as the CLI etude-aep: 1639 steps, 127 checks of which 13 fail (RUN_LOG E6;
    E8: the DE110 length « check » that could never fail became an info step);
    every step is in the inspector form (title_fr, links)."""
    m = study["meta"]
    assert m["n_steps"] == len(study["steps"]) == 1653
    # + f_T x 3 (C3) ; Hm, C, K x 2, P_vanne_fermee x 2, check_vanne_fermee x 3 (C2, C4)
    # C3: DE75 T2 surge > 1.25 x 0.85 x PN 10
    # C4: closed valve 12.60 bar > 0.85 x PN 10 (DE75 T2, DE110)
    assert (m["checks_ok"], m["checks_ko"]) == (114, 16)
    s = study["steps"]["M11.PMP.HMT_forage"]
    assert {"id", "formula", "inputs", "value", "unit", "title_fr", "links"} <= set(s)
    assert s["value"] == pytest.approx(129.745, rel=1e-3)  # (115.95 + 2) x 1.10


@needs_data
def test_comparison_rows_open_their_steps(study):
    """Every compared row (except the inconsistencies of the documents) has at least one step, and
    every id it gives exists; counts as the CLI (283 rows: 260 OK, 4 APPROX, 6 INCONSISTENT,
    9 NON REPRODUIT, 4 À DÉCIDER for the 3 items of config compare.to_decide)."""
    c = study["comparison"]
    assert len(c["rows"]) == 283
    assert c["counts"] == {"OK": 260, "APPROX": 4, "INCONSISTENT": 6, "NON REPRODUIT": 9, "À DÉCIDER": 4}
    assert set(c["to_decide"]) == set(CFG["compare"]["to_decide"]) and len(c["to_decide"]) == 3
    for r in c["rows"]:
        assert all(i in study["steps"] for i in r["steps"]), r
        assert r["steps"] or r["status"] == "INCONSISTENT", r["item"]
    # by hand: pipe 10 of the static case, PN16 (node 24: 101.71 m > 100 m)
    pn = next(r for r in c["rows"] if r["item"].startswith("Conduite 10 ") and r["key"].endswith("pn_choice"))
    assert pn["ours"] == "PN16" and pn["steps"] == ["M11.NET.PN.P10", "M11.NET.static.P.N24"]
    hour = next(r for r in c["rows"] if r["item"] == "hiver_2002 : volume à 6 h")
    assert hour["steps"] == ["M11.RES.hiver_2002.06h.V"]
    assert hour["ours"] == pytest.approx(17.924, abs=0.01)  # 20 - 10 % x 20.76


@needs_data
def test_envelopes_of_the_study(study):
    """water_hammer_envelopes.csv by role: 17 nodes each, last node = H aval 777.19 m."""
    env = study["water_hammer"]["envelopes"]
    assert env["file"] == CFG["water_hammer"]["envelopes_file"]
    assert set(env["cases"]) == set(CFG["water_hammer"]["envelope_cases"])
    for e in env["cases"].values():
        assert e["nodes"] == list(range(1, 18))
        assert e["h_max_m"][-1] == e["h_min_m"][-1] == pytest.approx(777.19)
    # surge of the study at the pump = 790.96 - 777.19 = 13.77 m
    assert env["cases"]["without"]["h_max_m"][0] - study["water_hammer"]["H_down_m"] == pytest.approx(13.77, abs=0.01)


@needs_data
def test_step_ids_built_by_the_views_exist(study):
    """The views build step ids from the data (same patterns as below, written in the JS): each
    one exists, so every number opens its calculation."""
    st = study["steps"]
    years = list(study["demand"]["years"])
    for part in ("P_agg", "P_total", "Q_dom", "Q_liv", "Q_cons", "Q_moy", "Q_jmax", "Q_jmax_l_s", "V_an",
                 "H_moy", "H_jmax", "implicite"):  # fmt: skip
        assert all(f"M11.DEM.{y}.{part}" in st for y in years), part
    for mo in study["demand"]["monthly"]:
        for x in mo["months"]:
            assert f"M11.DEM.MOIS.{mo['basis']}.{mo['year']}.{x['code']}.Q" in st
            assert f"M11.DEM.MOIS.{mo['basis']}.{mo['year']}.{x['code']}.H" in st
    for auto, cases in (("", study["reservoir"]["cases"]), ("AUTO.", study["reservoir"]["auto"])):
        for c in cases:
            for r in c["rows"]:
                for x in ("c", "p", "V"):
                    assert f"M11.RES.{auto}{c['case']}.{r['hour']:02d}h.{x}" in st
            for part in ("volume_min", "n_marche", "pointe_STEG", "temps_plein", "H_eff", "V_min",
                         "jamais_vide", "n_pointe", "P", "cycle"):  # fmt: skip
                assert f"M11.RES.{auto}{c['case']}.{part}" in st, part
    hours = CFG["studio"]["study"]["pumping_hours_steps"]
    for h in study["pumping"]["hours"]:
        assert f"M11.PMP.H.{hours[h['basis']]}.{h['year']}" in st
    for v in study["pumping"]["variants"].values():
        for m in CFG["pumping"]["head_loss_methods"]:
            for part in ("dH_lin", "dH", "HMT_brute", "HMT", "ecart", "marge_implicite", "P"):
                assert f"M11.PMP.{v['key']}.{part}_{m}" in st
        for i, _ in enumerate(v["sections"]):
            assert all(f"M11.PMP.{v['key']}.T{i + 1}.{x}" in st for x in ("Di", "V", "Re", "f"))
    for v in study["water_hammer"]["variants"].values():
        for part in ("a_eq", "t", "T_c", "T", "dH", "P_stat", "P_min_haut", "dH_adm", "ecart_etude", "protection"):
            assert f"M11.WH.{v['key']}.{part}" in st, part
        for i, _ in enumerate(v["sections"]):
            assert all(f"M11.WH.{v['key']}.T{i + 1}.{x}" in st for x in ("V", "a", "dH_J", "P_max", "P_adm", "check_surpression"))
    q = study["quantities"]
    for g in [q["distribution"], q["appurtenances"], *q["rising_main"].values()]:
        assert f"M11.QTY.{g['id']}.COST.total" in st
        for c in g["classes"]:
            assert all(f"M11.QTY.{g['id']}.{c['key']}.{x}" in st for x in ("L", "L_cde", "M", "h", "V_d", "V_r", "V_e"))
        for r in g["rows"]:
            if "." in r["id"]:
                cls, item = r["id"].rsplit(".", 1)
                assert f"M11.QTY.{g['id']}.{cls}.COST.{item}" in st
            else:
                assert f"M11.QTY.{g['id']}.N_{r['id']}" in st and f"M11.QTY.{g['id']}.COST.{r['id']}" in st
    # every fixed id written in the views (between quotes or backticks, without ${}) exists
    for f, _ in VIEWS.values():
        for sid in re.findall(r"[\"`](M11\.[A-Za-z0-9_.]+)[\"`]", (JS / "views" / f).read_text(encoding="utf-8")):
            assert sid.endswith(".") or sid in st, (f, sid)
    # the same patterns are the ones written in the views
    text = {k: (JS / "views" / f).read_text(encoding="utf-8") for k, (f, _) in VIEWS.items()}
    assert "`M11.DEM.${y}.${part}`" in text["besoins"]
    assert "`M11.DEM.MOIS.${basis}.${y}.${code}.${q}`" in text["besoins"]
    assert '`M11.RES.${auto ? "AUTO." : ""}${c}.${part}`' in text["reservoir"]
    assert "`M11.PMP.H.${part[h.basis]}.${h.year}`" in text["pompage"]
    assert "`M11.WH.${v}.${part}`" in text["belier"]
    assert "`${prefix}.N_${row.id}`" in text["quantites"]


def test_without_data_and_unknown_project(tmp_path):
    """No folder: 404 with the French message of the config; a project not in the config: 404."""
    texts = load_config("ui_fr")["etude_aep"]
    srv, thread, port = _serve(api.create_app(tmp_path / "o", tmp_path / "v", etude_root=tmp_path))
    try:
        s1, _, b1 = _get(port, "/api/etude/chaamba/study")
        s2, _, b2 = _get(port, "/api/etude/inconnu/study")
    finally:
        srv.should_exit = True
        thread.join(10)
    assert s1 == 404 and json.loads(b1)["detail"] == [texts["missing_data"].format(name="chaamba")]
    assert s2 == 404 and json.loads(b2)["detail"] == [texts["unknown_project"]]


# ---- views registered, served, and free of thresholds, statuses and addresses ----


def test_views_registered_and_served(tmp_path):
    """Each view: imported in app.js, a route of the group « Étude Chaâmba » with the study step
    prefixes, served by the Studio as it is on disk; studyView(<key>) with <key> in the labels."""
    app = (JS / "app.js").read_text(encoding="utf-8")
    srv, thread, port = _serve(api.create_app(tmp_path, tmp_path / "v", etude_root=tmp_path))
    try:
        served = {f: _get(port, f"/js/views/{f}") for f, _ in [*VIEWS.values(), ("aepstudy.js", "")]}
    finally:
        srv.should_exit = True
        thread.join(10)
    for f, (status, kind, body) in served.items():
        assert status == 200 and "javascript" in kind and body == (JS / "views" / f).read_bytes(), f
    assert re.search(r'path: "etude-chaamba-besoins",.*etude: "chaamba", study: \[.*\], group: "Étude Chaâmba" \}', app)
    for path, (f, key) in VIEWS.items():
        name = re.sub(r"^aep|\.js$", "", f)
        var = "aep" + name[0].upper() + name[1:]
        assert f'import * as {var} from "./views/{f}"' in app
        assert re.search(rf'path: "etude-chaamba-{path}",.*view: {var}, etude: "chaamba", study: \[', app), path
        text = (JS / "views" / f).read_text(encoding="utf-8")
        assert f'studyView("{key}", draw)' in text and key in LABELS


@pytest.mark.parametrize("file", [f for f, _ in VIEWS.values()] + ["aepstudy.js"])
def test_view_texts_from_config_no_threshold_status_or_url(file):
    """Texts: T.<key> in labels[<view>], C.<key> in labels.common. No address, no API path, no
    status of the comparison, no threshold compared in the JS: limits and verdicts come from the
    steps and from meta.display. Content through html`` only (it escapes)."""
    text = (JS / "views" / file).read_text(encoding="utf-8")
    key = next((k for f, k in VIEWS.values() if f == file), None)
    if key:
        used = set(re.findall(r"\bT\.(\w+)", text))
        assert used and used <= set(LABELS[key]), used - set(LABELS[key])
    common = set(re.findall(r"\bC\.(\w+)", text))
    assert common <= set(LABELS["common"]), common - set(LABELS["common"])
    assert not re.search(r"https?://|/api/|openstreetmap|leaflet|unpkg", text, re.I)
    for status in CFG["compare"]["statuses"]:
        assert f'"{status}"' not in text, status
    # numbers compared in the code: only the zero of a test and the number formatting of a table
    for m in re.findall(r"[<>]=?\s*-?\d[\d.]*", text):
        assert m.replace(" ", "") in {"<0", ">0", ">=1000", ">=100"}, m
    assert "132" not in text and "777" not in text  # values of the study come from the JSON
    for value in re.findall(r"(?:inner|outer)HTML = (.{0,20})", text):
        assert not (value.startswith("`") and "${" in value), value


def test_status_kinds_have_a_style():
    """Each kind of status of the config has its badge class in app.css (colour language)."""
    css = (api.STUDIO_DIR / "css" / "app.css").read_text(encoding="utf-8")
    kinds = set(CFG["studio"]["study"]["status_kinds"].values())
    assert set(CFG["studio"]["study"]["status_kinds"]) == set(CFG["compare"]["statuses"])
    for k in kinds:
        assert f".badge.s-{k} " in css, k
    assert set(LABELS["common"]["status_names"]) == set(CFG["compare"]["statuses"])
    assert set(LABELS["comparaison"]["items"]) == set(CFG["compare"]["to_decide"])
