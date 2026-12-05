"""M11 optional elevation check (spec_M11 §4, « Vérifier les altitudes »): AAIGrid reading and
sampling by hand, cache, disabled without key, mocked API, the key never leaks. No network: the
fetch is always replaced (monkeypatch), no real key is used."""

import json
import logging
import re
import urllib.error
from pathlib import Path
from urllib.parse import quote

import pytest

from hydra_etudes import api
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import elevation as dem
from hydra_etudes.m11_etude_aep.studio import elevation_contract, network_contract
from test_m11_studio import SYNTH_NODES, SYNTH_PIPES, _get, _post, _serve

REL = 0.01
ECFG = load_config("etude_aep")["studio"]["map"]["elevation"]
MSG = load_config("ui_fr")["etude_aep"]["elevation_messages"]
KEY = "SeCrEt+Key/42=="  # invented; + / = to test the URL-encoded forms too
ENV = {ECFG["env_var"]: KEY}
CARTE = api.STUDIO_DIR / "js" / "views" / "aepcarte.js"

# 3 x 3 grid, corners: centres lon 8.005, 8.015, 8.025; lat 35.025 (row 0), 35.015, 35.005
SMALL = """ncols 3
nrows 3
xllcorner 8.0
yllcorner 35.0
cellsize 0.01
NODATA_value -9999
100 110 120
130 140 150
160 170 -9999
"""


def test_parse_and_sample_by_hand():
    """Point lat 35.018, lon 8.0125: column = (8.0125 - 8.005) / 0.01 = 0.75,
    row = (35.025 - 35.018) / 0.01 = 0.7. Bilinear: north row 100 + 0.75 x 10 = 107.5,
    next row 130 + 7.5 = 137.5, z = 107.5 + 0.7 x 30 = 128.5. Nearest: column 1, row 1 -> 140."""
    g = dem.parse_aaigrid(SMALL)
    assert g.shape == (3, 3)
    assert (g.x0, g.y_top, g.dx, g.dy) == pytest.approx((8.005, 35.025, 0.01, 0.01))
    s = g.sample(35.018, 8.0125, "bilinear")
    assert (s["z_00"], s["z_10"], s["z_01"], s["z_11"]) == (100, 110, 130, 140)
    assert (s["t"], s["u"]) == pytest.approx((0.75, 0.7))
    z, diff, steps = dem.dem_steps("7", s, 120.0, "bilinear", "GLO-30", 10.0)
    assert z == pytest.approx(128.5, rel=REL) and diff == pytest.approx(8.5, rel=REL)
    assert [x.id for x in steps] == ["M11.MAP.DEM.N7", "M11.MAP.DEMDIFF.N7"]
    assert all(x.check is None for x in steps)  # display only: check counts unchanged
    assert g.sample(35.018, 8.0125, "nearest") == {"z_ij": 140.0}
    z, _, steps = dem.dem_steps("7", {"z_ij": 140.0}, 120.0, "nearest", "GLO-30", 10.0)
    assert z == 140.0 and steps[0].formula == "z_DEM = z_ij"
    # no data among the 4 neighbours (row 2, column 2) -> None; outside the centres -> None
    assert g.sample(35.008, 8.022, "bilinear") is None
    assert g.sample(35.03, 8.01, "bilinear") is None and not g.covers(35.03, 8.01)
    # xllcenter form + dx / dy: same centres
    centre = (
        SMALL.replace("xllcorner 8.0", "xllcenter 8.005")
        .replace("yllcorner 35.0", "yllcenter 35.005")
        .replace("cellsize 0.01", "dx 0.01\ndy 0.01")
    )
    g2 = dem.parse_aaigrid(centre)
    assert g2.sample(35.018, 8.0125, "bilinear") == pytest.approx(s)
    for bad in ("hello", SMALL.replace("160 170 -9999\n", ""), SMALL.replace("ncols 3\n", "")):
        with pytest.raises(ValueError):
            dem.parse_aaigrid(bad)


def test_bbox_and_cache_name():
    """Points 35.94-35.95 N, 8.80-8.82 E, margin 0.005, step 0.01: south floor(35.935) = 35.93,
    north ceil(35.955) = 35.96, west floor(8.795) = 8.79, east ceil(8.825) = 8.83."""
    bbox = dem.request_bbox([(35.95, 8.80), (35.94, 8.82)], 0.005, 0.01)
    assert bbox == pytest.approx((35.93, 35.96, 8.79, 8.83))
    assert dem.cache_name("COP30", bbox) == "COP30_S+35.9300_N+35.9600_W+8.7900_E+8.8300.asc"
    assert dem.redact(f"x {KEY} {quote(KEY, safe='')} y", KEY) == "x *** *** y"


# ---- the check of a project (synthetic folder) ----
XY = (
    "node,lat,lon,placed_by,date\n11,35.95,8.80,t,2026-12-05\n"
    "1,35.945,8.81,t,2026-12-05\n2,35.94,8.82,t,2026-12-05\n"
)
# plane z = 700 + 10 column + 20 row (bilinear is exact on it); box of the 3 nodes
# (35.93-35.96, 8.79-8.83): centres lon 8.795 .. 8.825, lat 35.955 (row 0), 35.945, 35.935
PLANE = (
    "ncols 4\nnrows 3\nxllcorner 8.79\nyllcorner 35.93\ncellsize 0.01\nNODATA_value -9999\n"
    "700 710 720 730\n720 730 740 750\n740 750 760 770\n"
)


def _project(tmp_path, xy=XY):
    d = tmp_path / "chaamba"
    d.mkdir(exist_ok=True)
    (d / "nodes.csv").write_text(SYNTH_NODES, encoding="utf-8")
    (d / "pipes.csv").write_text(SYNTH_PIPES, encoding="utf-8")
    if xy is not None:
        (d / "nodes_xy.csv").write_text(xy, encoding="utf-8")
    return d


@pytest.fixture
def calls(monkeypatch):
    """Replace the outside request: returns PLANE, records the addresses asked."""
    asked = []

    def fake(url, timeout_s, user_agent):
        asked.append((url, timeout_s, user_agent))
        return PLANE.encode("ascii")

    monkeypatch.setattr(dem, "fetch_dem", fake)
    return asked


def test_no_key_disabled(tmp_path, calls):
    _project(tmp_path)
    out = elevation_contract("chaamba", tmp_path, tmp_path / "cache", allow_fetch=True, env={})
    assert out["enabled"] is False and out["rows"] == [] and not calls
    assert out["message"] == "Vérification d'altitude désactivée (clé API absente)"
    assert not (tmp_path / "cache").exists()


def test_mocked_fetch_rows_then_cache(tmp_path, calls):
    """Node 11 (35.95, 8.80): column 0.5, row 0.5 -> 700 + 5 + 10 = 715, study 770 -> -55 m
    (orange).
    Node 1 (35.945, 8.81): column 1.5, row 1 -> 735, study 760 -> -25 m (orange).
    Node 2 (35.94, 8.82): column 2.5, row 1.5 -> 755, study 750 -> +5 m. Node 3 not placed."""
    _project(tmp_path)
    cache = tmp_path / "cache"
    # GET (no click): cache empty -> nothing asked
    out = elevation_contract("chaamba", tmp_path, cache, allow_fetch=False, env=ENV)
    assert out["enabled"] and not out["ok"] and out["message"] == MSG["click"] and not calls
    out = elevation_contract("chaamba", tmp_path, cache, allow_fetch=True, env=ENV)
    assert len(calls) == 1
    url, timeout, agent = calls[0]
    assert timeout == ECFG["timeout_s"] and agent == ECFG["user_agent"]
    assert url.startswith(ECFG["api_url"] + "?") and "demtype=COP30" in url
    assert "outputFormat=AAIGrid" in url and "south=35.930000" in url and "east=8.830000" in url
    assert out["ok"] and out["fetched"] and not out["cached"] and out["missing"] == ["3"]
    rows = {r["node"]: r for r in out["rows"]}
    assert list(rows) == ["11", "1", "2"]
    for node, z, study, diff, warn in (("11", 715, 770, -55, True), ("1", 735, 760, -25, True),
                                       ("2", 755, 750, 5, False)):  # fmt: skip
        r = rows[node]
        assert r["elev_dem_m"] == pytest.approx(z, rel=REL) and r["elev_study_m"] == study
        assert r["diff_m"] == pytest.approx(diff, rel=REL) and r["warn"] is warn
        assert r["steps"] == [f"M11.MAP.DEM.N{node}", f"M11.MAP.DEMDIFF.N{node}"]
        assert out["steps"][r["steps"][0]]["value"] == pytest.approx(z, rel=REL)
    assert all(s["check"] is None for s in out["steps"].values())
    assert out["threshold_m"] == ECFG["elevation_diff_warn_m"] == 10.0
    assert out["message"] == MSG["done"].format(n=3, warn=2, threshold="10", origin=MSG["from_api"])
    files = [p.name for p in cache.iterdir()]
    assert files == ["COP30_S+35.9300_N+35.9600_W+8.7900_E+8.8300.asc"]
    # second click: cache hit, nothing asked; GET reads the cache too
    for allow in (True, False):
        again = elevation_contract("chaamba", tmp_path, cache, allow_fetch=allow, env=ENV)
        assert again["cached"] and not again["fetched"] and again["rows"] == out["rows"]
    assert len(calls) == 1


def test_cache_larger_box_reused(tmp_path, calls):
    """A grid of another (larger) box that covers every node is reused; one that does not cover
    them is a miss."""
    _project(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    big = (
        PLANE.replace("ncols 4", "ncols 6")
        .replace("nrows 3", "nrows 4")
        .replace("yllcorner 35.93", "yllcorner 35.92")
        .replace("xllcorner 8.79", "xllcorner 8.78")
    )
    big = big.split("NODATA_value -9999\n")[0] + "NODATA_value -9999\n" + "\n".join(
        " ".join(str(500 + c) for c in range(6)) for _ in range(4)) + "\n"  # fmt: skip
    (cache / "COP30_S+35.9200_N+35.9600_W+8.7800_E+8.8400.asc").write_text(big, encoding="ascii")
    (cache / "COP30_S+0.0000_N+0.0100_W+0.0000_E+0.0100.asc").write_text(SMALL, encoding="ascii")
    out = elevation_contract("chaamba", tmp_path, cache, allow_fetch=True, env=ENV)
    assert out["cached"] and not calls
    # node 11 lon 8.80: column (8.80 - 8.785) / 0.01 = 1.5 -> 501.5
    assert out["rows"][0]["elev_dem_m"] == pytest.approx(501.5, rel=REL)
    (cache / "COP30_S+35.9200_N+35.9600_W+8.7800_E+8.8400.asc").unlink()
    out = elevation_contract("chaamba", tmp_path, cache, allow_fetch=True, env=ENV)
    assert out["fetched"] and len(calls) == 1


def test_no_nodes_and_too_large(tmp_path, calls):
    _project(tmp_path, xy=None)
    out = elevation_contract("chaamba", tmp_path, tmp_path / "c", allow_fetch=True, env=ENV)
    assert (
        out["enabled"]
        and out["message"] == MSG["no_nodes"]
        and out["missing"] == ["11", "1", "2", "3"]
    )
    far = "node,lat,lon\n11,35.95,8.80\n2,36.95,8.80\n"
    _project(tmp_path, xy=far)
    out = elevation_contract("chaamba", tmp_path, tmp_path / "c", allow_fetch=True, env=ENV)
    assert out["message"] == MSG["too_large"].format(deg=ECFG["max_bbox_deg"]) and not calls


def _raiser(exc):
    def fake(url, timeout_s, user_agent):
        raise exc(url) if callable(exc) else exc

    return fake


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda url: urllib.error.URLError(f"cannot reach {url}"), MSG["network"]),
        (
            lambda url: urllib.error.URLError(TimeoutError(f"slow {url}")),
            MSG["timeout"].format(s=ECFG["timeout_s"]),
        ),
        (lambda url: TimeoutError(f"timed out {url}"), MSG["timeout"].format(s=ECFG["timeout_s"])),
        (
            lambda url: urllib.error.HTTPError(url, 401, f"bad key {url}", {}, None),
            MSG["key_refused"],
        ),
        (
            lambda url: urllib.error.HTTPError(url, 500, f"oops {url}", {}, None),
            MSG["http_error"].format(status=500),
        ),
        (lambda url: RuntimeError(f"unexpected {url} {KEY}"), MSG["failed"]),
        (lambda url: ValueError(f"bad {url}"), MSG["invalid_response"]),
    ],
)
def test_errors_never_leak_the_key(tmp_path, monkeypatch, caplog, make, message):
    """The fetch fails with an exception holding the full address (with the key): French message
    of the config only; the key is in no JSON value, no log line and no cache file name."""
    _project(tmp_path)
    cache = tmp_path / "cache"

    def fake(url, timeout_s, user_agent):
        assert KEY in url or quote(KEY, safe="") in url
        raise make(url)

    monkeypatch.setattr(dem, "fetch_dem", fake)
    with caplog.at_level(logging.DEBUG):
        out = elevation_contract("chaamba", tmp_path, cache, allow_fetch=True, env=ENV)
    assert out["enabled"] and not out["ok"] and out["rows"] == [] and out["message"] == message
    text = json.dumps(out, ensure_ascii=False) + caplog.text
    for form in (KEY, quote(KEY, safe=""), "SeCrEt", "API_Key", ECFG["api_url"]):
        assert form not in text
    assert not cache.exists() or not any(cache.iterdir())


def test_bad_or_empty_body(tmp_path, monkeypatch):
    _project(tmp_path)
    for body, message in ((b"", MSG["no_data"]), (b"<html>Error</html>", MSG["invalid_response"])):
        monkeypatch.setattr(dem, "fetch_dem", lambda *a, b=body: b)
        out = elevation_contract("chaamba", tmp_path, tmp_path / "c", allow_fetch=True, env=ENV)
        assert out["message"] == message and not out["ok"]
    assert not (tmp_path / "c").exists()


def test_zip_body_accepted(tmp_path, monkeypatch):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("output_COP30.asc", PLANE)
        z.writestr("output_COP30.prj", "GEOGCS")
    monkeypatch.setattr(dem, "fetch_dem", lambda *a: buf.getvalue())
    _project(tmp_path)
    out = elevation_contract("chaamba", tmp_path, tmp_path / "c", allow_fetch=True, env=ENV)
    assert out["ok"] and out["rows"][0]["elev_dem_m"] == pytest.approx(715, rel=REL)


def test_api_routes(tmp_path, monkeypatch, calls):
    """GET without key -> disabled (200); network meta.elevation; POST must be JSON; POST with a
    key -> rows; the key is in no response."""
    _project(tmp_path)
    monkeypatch.delenv(ECFG["env_var"], raising=False)
    app = api.create_app(
        tmp_path / "o", tmp_path / "v", etude_root=tmp_path, dem_cache=tmp_path / "c"
    )
    srv, thread, port = _serve(app)
    try:
        status, _, body = _get(port, "/api/etude/chaamba/elevation_check")
        assert status == 200 and json.loads(body)["enabled"] is False
        status, _, body = _get(port, "/api/etude/chaamba/network")
        assert json.loads(body)["meta"]["elevation"] == {
            "enabled": False,
            "message": MSG["disabled"],
        }
        monkeypatch.setenv(ECFG["env_var"], KEY)
        status, _, body = _get(port, "/api/etude/chaamba/network")
        assert json.loads(body)["meta"]["elevation"] == {"enabled": True, "message": ""}
        status, out = _post(port, "/api/etude/chaamba/elevation_check", b"{}", "text/plain")
        assert status == 415 and out["detail"] == [MSG["content_type"]] and not calls
        status, out = _post(port, "/api/etude/chaamba/elevation_check", {})
        assert (
            status == 200 and out["ok"] and [r["warn"] for r in out["rows"]] == [True, True, False]
        )
        assert KEY not in json.dumps(out) and len(calls) == 1
        status, out = _post(port, "/api/etude/nope/elevation_check", {})
        assert status == 404
    finally:
        srv.should_exit = True
        thread.join(10)
    assert not any(KEY in p.name for p in (tmp_path / "c").rglob("*"))


def test_network_counts_unchanged(tmp_path, monkeypatch):
    """The elevation steps never join the network JSON: same checks with or without a key."""
    _project(tmp_path)
    monkeypatch.delenv(ECFG["env_var"], raising=False)
    a = network_contract("chaamba", tmp_path)
    monkeypatch.setenv(ECFG["env_var"], KEY)
    b = network_contract("chaamba", tmp_path)
    assert (a["meta"]["checks_ok"], a["meta"]["checks_ko"]) == (
        b["meta"]["checks_ok"],
        b["meta"]["checks_ko"],
    )
    assert a["steps"].keys() == b["steps"].keys()
    assert not any(k.startswith("M11.MAP.DEM") for k in b["steps"])


def test_view_js_no_threshold_or_url():
    """The view takes the threshold from meta.map.elevation and the orange flag from the server;
    the address is in api.js only; texts from ui_fr.yaml; the button posts (no automatic call)."""
    text = CARTE.read_text(encoding="utf-8")
    assert "cfg.elevation.elevation_diff_warn_m" in text and "x.warn" in text
    assert not re.search(
        r"opentopography|copernicus|elevation_check|/api/|\b10(\.0)? ?m\b", text, re.I
    )
    assert not re.search(r"diff_m\)?\s*[<>]=?\s*\d", text)
    assert text.count("checkEtudeElevation(") == 1
    assert text.index('elevRun?.addEventListener("click"') < text.index("checkEtudeElevation(d.")
    api_js = (api.STUDIO_DIR / "js" / "api.js").read_text(encoding="utf-8")
    assert re.search(r"/elevation_check`, \{\s*method: \"POST\"", api_js)
    labels = load_config("ui_fr")["etude_aep"]["carte"]["elevation"]
    used = set(re.findall(r"\bT\.elevation\.(\w+)", text)) | set(re.findall(r"\bE\.(\w+)", text))
    assert used and used <= set(labels), used - set(labels)
    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"
    assert "data/cache/" in gitignore.read_text(encoding="utf-8").splitlines()
