"""Free tools connected to Hydra (docs/spec_outils.md). Hand values, tolerance 1 %.

No Internet here: the elevation tiles are synthetic GeoTIFF files given by an opener.
"""

from __future__ import annotations

import io
import json
import math
import urllib.error
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from hydra_etudes import __main__ as main
from hydra_etudes.config import load_config
from hydra_etudes.note.sources import from_steps
from hydra_etudes.outils import mnt, qualite, service
from hydra_etudes.outils.base import OUTILS, Entree, OutilError, check_values
from hydra_etudes.projet import examples
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.repository import ProjectRepository

PROFILE = "data/demo/DEMO_profil_synthetique.csv"
SOIL = {"phi_deg": 30, "c_kpa": 10, "gamma_kn_m3": 18, "forme": "rectangulaire", "B_m": 2, "D_m": 1.5}


def value(r, sid):
    return next(s.value for s in r.steps if s.id == sid)


# ---- registry and form ----


def test_registry_config_and_catalogue_agree():
    c = load_config("outils")
    assert set(OUTILS) == set(c["outils"])
    for t in c["catalogue"]:
        assert t["domaine"] in c["domaines"] and t["decision"] in c["decisions"]
        assert t["licence"] and t["pourquoi"] and t["url"].startswith("https://")
    kinds = set(load_config("projects")["ouvrage_kinds"])
    assert all(set(t["kinds"]) <= kinds for t in c["outils"].values())


def test_values_are_checked_together_in_french():
    with pytest.raises(OutilError) as e:
        check_values(OUTILS["portance"], {"phi_deg": "abc", "c_kpa": -1, "inconnu": 3, "forme": "ovale"})
    text = " ".join(e.value.errors)
    assert "champ inconnu : inconnu" in text and "nombre attendu" in text
    assert "hors de l'intervalle" in text and "ovale" in text and "donnée manquante" in text
    v = check_values(OUTILS["portance"], {**SOIL, "D_m": "1,5"})
    assert v["D_m"] == 1.5 and v["FS"] == 3.0


def test_missing_library_is_said(monkeypatch):
    monkeypatch.setattr(type(OUTILS["portance"]), "version", lambda self: "")
    with pytest.raises(OutilError, match="n'est pas installé"):
        service.lancer("portance", SOIL)


# ---- bearing capacity: formulas written again by hand ----


def test_portance_three_methods():
    pytest.importorskip("geofound")
    f, c, g, b, d = math.radians(30), 10.0, 18.0, 2.0, 1.5
    nq = math.exp(math.pi * math.tan(f)) * math.tan(math.pi / 4 + f / 2) ** 2  # 18.40
    nc = (nq - 1) / math.tan(f)  # 30.14
    assert nq == pytest.approx(18.40, rel=1e-3) and nc == pytest.approx(30.14, rel=1e-3)
    k = d / b
    sc, sg_v = 1 + nq / nc, 0.6
    dc, dq = 1 + 0.4 * k, 1 + 2 * math.tan(f) * (1 - math.sin(f)) ** 2 * k
    vesic = (c * nc * sc * dc + g * d * nq * (1 + math.tan(f)) * dq
             + 0.5 * g * b * 2 * (nq + 1) * math.tan(f) * sg_v)  # fmt: skip
    kp = math.tan(math.pi / 4 + f / 2) ** 2
    ngm = (nq - 1) * math.tan(1.4 * f)
    meyerhof = (c * nc * (1 + 0.2 * kp) * (1 + 0.2 * math.sqrt(kp) * k)
                + (g * d * nq + 0.5 * g * b * ngm) * (1 + 0.1 * kp) * (1 + 0.1 * math.sqrt(kp) * k))  # fmt: skip
    r = service.lancer("portance", {**SOIL, "q_adm_kpa": 600})
    assert value(r, "OUT.POR.vesic.q_ult") == pytest.approx(vesic, rel=0.01)
    assert value(r, "OUT.POR.meyerhof.q_ult") == pytest.approx(meyerhof, rel=0.01)
    assert value(r, "OUT.POR.hansen.q_ult") == pytest.approx(1700.4, rel=0.01)  # hand sheet of the PR
    assert [s.id for s in r.failed] == ["OUT.POR.check_q_adm"]  # 600 > 1700.4 / 3 = 566.8 kPa


def test_portance_circle_is_the_square_of_same_area():
    pytest.importorskip("geofound")
    r = service.lancer("portance", {**SOIL, "forme": "circulaire", "B_m": 10})
    assert value(r, "OUT.POR.B_eq") == pytest.approx(8.862, rel=1e-3)  # sqrt(pi 5^2)


# ---- water hammer: frictionless line, exact solutions ----


@pytest.mark.parametrize(
    ("T", "hand", "pump"),
    [(0.0, 38.94, False),  # a V / g = 400 x 0.9549 / 9.81
     (40.0, 9.734, False),  # Michaud 2 L V / (g T) = 4000 x 0.9549 / 392.4
     (0.0, 38.94, True)],
)  # fmt: skip
def test_tsnet_against_joukowsky_and_michaud(T, hand, pump):
    pytest.importorskip("tsnet")
    o = OUTILS["transitoire"]._simulate(
        {"L": 2000, "D": 0.2, "Q": 0.03, "a": 400, "T": T, "hf": 0.0, "H_up": 100.0, "H_valve": 10.0,
         "n": 20, "tf": T + 20.0, "pump": pump})  # fmt: skip
    i = 0 if pump else -1
    swing = o["H0"][i] - o["Hmin"][i] if pump else o["Hmax"][i] - o["H0"][i]
    assert swing == pytest.approx(hand, rel=0.01)


def test_transitoire_on_a_profile_and_cli_json(tmp_path, capsys):
    pytest.importorskip("tsnet")
    assert main.main(["outils", "lancer", "transitoire", "--fichier", PROFILE, "-o", str(tmp_path), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["n_checks"] == 2 and (tmp_path / "note_transitoire.docx").is_file()
    s = {x["id"]: x["value"] for x in d["steps"]}
    i = next(x["inputs"] for x in d["steps"] if x["id"] == "OUT.TSN.dH_J")
    assert s["OUT.TSN.dH_J"] == pytest.approx(i["a"] * i["V"] / i["g"])
    # instantaneous closure: at least Joukowsky, plus the head loss at most (line packing)
    dh = next(x["inputs"] for x in d["steps"] if x["id"] == "OUT.TSN.dH_max")["dH"]
    assert 0.99 * s["OUT.TSN.dH_J"] < s["OUT.TSN.dH_max"] < 1.01 * (s["OUT.TSN.dH_J"] + dh)
    assert len(d["tableaux"][1]["lignes"]) > 30


def test_transitoire_refuses_a_very_slow_closure(tmp_path):
    pytest.importorskip("tsnet")
    short = tmp_path / "court.csv"  # 270 m: 600 s are hundreds of wave returns
    short.write_text("\n".join(Path(PROFILE).read_text(encoding="utf-8").splitlines()[:11]), encoding="utf-8")
    with pytest.raises(OutilError, match="Michaud"):
        service.lancer("transitoire", {"T_s": 600}, short)


# ---- water quality: one pipe by hand ----


def one_pipe(tmp_path):
    import wntr

    wn = wntr.network.WaterNetworkModel()
    wn.options.hydraulic.headloss = "H-W"
    wn.add_reservoir("R", base_head=50.0)
    wn.add_junction("N", base_demand=0.001, elevation=0.0)
    wn.add_junction("BOUT", base_demand=0.0, elevation=0.0)
    wn.add_pipe("P", "R", "N", length=1000.0, diameter=0.1, roughness=130)
    wn.add_pipe("P2", "N", "BOUT", length=10.0, diameter=0.1, roughness=130)
    f = tmp_path / "un_tube.inp"
    wntr.network.write_inpfile(wn, str(f))
    return f


def test_qualite_one_pipe(tmp_path):
    # volume pi 0.05^2 x 1000 = 7.854 m3 at 1 L/s -> 7854 s = 2.182 h
    # C = 0.5 exp(-5 / 24 x 2.182) = 0.3174 mg/L
    r = service.lancer("qualite", {"kb_per_day": 5, "duree_h": 48, "Cmin_mg_l": 0.35}, one_pipe(tmp_path))
    assert value(r, "OUT.QUA.1.age") == pytest.approx(2.182, rel=0.01)
    assert value(r, "OUT.QUA.1.Cl") == pytest.approx(0.3174, rel=0.01)
    assert [s.id for s in r.failed] == ["OUT.QUA.1.check_Cl"]
    assert len(r.steps) == 3 and any("BOUT" in n for n in r.remarques)  # dead end: shown, not checked


def test_qualite_on_the_public_real_network():
    """Chaâmba, peak demands: the age at node 24 = sum of volume / flow along its path."""
    from hydra_etudes.m13_reseau import calc, rebuild

    study = load_config("etude_aep")["projects"]["chaamba"]
    head = float(study["cases"]["dynamic"]["reservoir_head_m"])
    p, _, _ = rebuild.build_project("chaamba", "data/real/chaamba", head)
    wn, _, _ = calc.build(p, "peak", calc.options(hw_exponent=study["hw_exponent"]))
    t: qualite.Qualite = OUTILS["qualite"]
    r = t.on_network(wn, Entree(values=check_values(t, {"duree_h": 48})), [])
    age = {row[0]: row[2] for row in r.tableaux[0].lignes}
    # flows of a branched network = demands below each pipe
    below = {n: j.demand_timeseries_list[0].base_value for n, j in wn.junctions()}
    up = {}
    seen, todo = {wn.reservoir_name_list[0]}, [wn.reservoir_name_list[0]]
    while todo:
        n = todo.pop(0)
        for name in wn.get_links_for_node(n):
            k = wn.get_link(name)
            other = k.end_node_name if k.start_node_name == n else k.start_node_name
            if other not in seen:
                seen.add(other)
                todo.append(other)
                up[other] = (n, k)

    def flow(n):
        return below.get(n, 0.0) + sum(flow(c) for c, (parent, _) in up.items() if parent == n)

    n, hand = "24", 0.0
    while n in up:
        parent, k = up[n]
        hand += k.length * math.pi * k.diameter**2 / 4 / (flow(n)) / 3600
        n = parent
    assert age["24"] == pytest.approx(hand, rel=0.02)  # table rounded to 0.1 h


# ---- elevations: a plane read back exactly ----


def tiles(n, plane, calls, dtype="float32"):
    """Opener of synthetic 1 degree tiles, pixel-is-point like Copernicus."""
    tifffile = pytest.importorskip("tifffile")
    rows, cols = np.mgrid[0:n, 0:n]

    def opener(url):
        name = url.rsplit("/", 1)[1]
        calls.append(name)
        lat, lon = int(name.split("_N")[1][:2]), int(name.split("_E")[1][:3])
        if lon > 10:
            raise urllib.error.HTTPError(url, 404, "sea", {}, io.BytesIO())
        z = plane(lat + 1 - rows / n, lon + cols / n).astype(dtype)
        f = io.BytesIO()
        tifffile.imwrite(f, z, tile=(16, 16) if n < 1000 else (1200, 1200), compression="zlib")
        f.seek(0)
        return f

    return opener


def test_mnt_across_four_tiles(monkeypatch):
    calls: list[str] = []
    s = {**load_config("outils")["outils"]["mnt"]["settings"], "cells_per_degree": 48}
    g = mnt.fetch((34.9, 35.1, 9.9, 10.1), s, tiles(48, lambda la, lo: 100 + 10 * la + 5 * lo, calls))
    assert len(calls) == 4
    for lat, lon in ((35.0, 10.0), (35.013, 9.987), (34.95, 10.07)):
        read = g.sample(lat, lon, "bilinear")
        z = ((1 - read["u"]) * ((1 - read["t"]) * read["z_00"] + read["t"] * read["z_10"])
             + read["u"] * ((1 - read["t"]) * read["z_01"] + read["t"] * read["z_11"]))  # fmt: skip
        assert z == pytest.approx(100 + 10 * lat + 5 * lon, abs=1e-3)
    with pytest.raises(OutilError, match="Aucune donnée"):
        mnt.fetch((35.2, 35.3, 11.2, 11.3), s, tiles(48, lambda la, lo: la, calls))


def test_mnt_tool_uses_the_cache(tmp_path, monkeypatch):
    calls: list[str] = []
    t = OUTILS["mnt"]
    monkeypatch.setattr(t, "cache_dir", tmp_path, raising=False)
    monkeypatch.setattr(t, "opener", tiles(3600, lambda la, lo: 0 * la + 123, calls, "int16"), raising=False)
    for _ in range(2):
        r = service.lancer("mnt", {"points": "forage ; 35,5012 ; 10,1005\n35.502 10.101"})
        assert [row[0] for row in r.tableaux[0].lignes] == ["forage", "point 2"]
        assert value(r, "OUT.MNT.1") == pytest.approx(123)
    assert len(calls) == 1 and any("cache" in n for n in r.remarques)
    with pytest.raises(OutilError, match="impossible"):
        service.lancer("mnt", {"points": "95 ; 10"})
    with pytest.raises(OutilError, match="trop grande"):
        service.lancer("mnt", {"points": "33 ; 9\n37 ; 10"})


@pytest.mark.parametrize(("raster", "x"), [(1, 10.005), (2, 10.0)])
def test_local_geotiff_point_or_area(tmp_path, raster, x):
    """The tie point is the corner of a cell (area) or already its centre (point)."""
    tifffile = pytest.importorskip("tifffile")
    from hydra_etudes.m13_reseau import elevation

    f = tmp_path / "t.tif"
    keys = (1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, raster, 2048, 0, 1, 4326)
    tifffile.imwrite(f, np.zeros((4, 4), "float32"), extratags=[
        (33550, "d", 3, (0.01, 0.01, 0.0)), (33922, "d", 6, (0, 0, 0, 10.0, 36.0, 0)), (34735, "H", 16, keys)])  # fmt: skip
    g = elevation._read_geotiff(f, str(tmp_path))
    assert g.x0 == pytest.approx(x) and g.y_top == pytest.approx(36.0 - (x - 10.0))


def test_editor_reads_copernicus_only_when_asked(tmp_path):
    pytest.importorskip("tifffile")
    from hydra_etudes.m13_reseau import studio

    calls: list[str] = []
    ws = studio.Workspace(tmp_path / "o", dem_dir=tmp_path / "d", dem_cache=tmp_path / "c", env={},
                          dem_opener=tiles(3600, lambda la, lo: 0 * la + 123, calls, "int16"))  # fmt: skip
    ws.elevations()
    assert not calls
    a = ws.assign({"source": "copernicus"})
    assert calls and {r["z"] for r in a["rows"]} == {123.0} and a["state"]["can_undo"]


# ---- project, notes, routes ----


def test_project_run_status_note_and_routes(tmp_path):
    from hydra_etudes import api

    repo = ProjectRepository(tmp_path / "projects")
    p = examples.materialise("demo-reseau-carte", repo)
    oid = p.ouvrages[0].id
    assert wf.statuses(repo, p)["outils"]["status"] == "none"
    c = TestClient(api.create_app(tmp_path / "o", tmp_path / "v", projects_root=tmp_path / "projects"), base_url="http://127.0.0.1")
    assert [t["id"] for t in c.get("/api/outils").json()["outils"]] == list(load_config("outils")["outils"])
    r = c.post(f"/api/projets/{p.id}/outils/qualite", json={"ouvrage": oid, "valeurs": {"duree_h": 48}})
    assert r.status_code == 200 and r.json()["n_checks"] == 20
    (last,) = c.get(f"/api/projets/{p.id}/outils").json()
    assert last["ouvrage"] == oid and not last["perime"]
    assert c.get(f"/api/projets/{p.id}/sorties/{last['note_path']}").status_code == 200
    assert wf.statuses(repo, p)["outils"]["count"] == "1"
    p = wf.set_value(p, f"{oid}.essai", 1)
    repo.save(p)
    assert wf.statuses(repo, p)["outils"]["status"] == "warning"  # the ouvrage changed
    bad = c.post(f"/api/projets/{p.id}/outils/transitoire", json={"ouvrage": oid})
    assert bad.status_code == 422 and "ne s'applique pas" in bad.json()["detail"][0]
    assert c.post("/api/outils/inconnu", json={}).status_code == 422
    assert c.get("/api/projets/absent/outils").status_code == 404


def test_every_step_has_a_chapter(tmp_path):
    r = service.lancer("qualite", {"duree_h": 48}, one_pipe(tmp_path))
    steps = list(r.steps)
    if OUTILS["portance"].version():
        steps += service.lancer("portance", SOIL).steps
    source = from_steps("t", "x", steps)
    from hydra_etudes.note import write_note

    data = json.loads(write_note(source, tmp_path / "n")["json"].read_text(encoding="utf-8"))
    assert data["unclassified"] == []
