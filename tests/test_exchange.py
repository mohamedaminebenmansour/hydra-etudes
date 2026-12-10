"""Import / export of bureau d'études files and the dossier of a mission (plan phase 5).

Hand values
- Survey « N;X;Y;Z;code » with decimal commas: points 1 (523100.25, 3912000.10, 675.40),
  2 (523110.00, 3912005.00, 676.10), 3 (523120.00, 3912010.00, 677.00):
  count 3, z min 675.40, z max 677.00, extent x 523120 - 523100.25 = 19.75 m,
  extent y 3912010 - 3912000.10 = 9.90 m.
- BPU template: béton armé = costs.yaml unit_prices.concrete_per_m3 (350 TND/m3, DEMO).
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import ezdxf
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from hydra_etudes.config import load_config
from hydra_etudes.echange import adapters_json, cartouche, dossier, export_files, get, import_file
from hydra_etudes.echange.survey import parse_points, summary
from hydra_etudes.m13_reseau.io_inp import library_inp
from hydra_etudes.projet import examples
from hydra_etudes.projet.ouvrages import run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

LEVE = (
    "Point;X;Y;Z;Code\n1;523100,25;3912000,10;675,40;TN\n2;523110,00;3912005,00;676,10;TN\n"
    "3;523120;3912010;677.0;ROUTE\n"
)


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


@pytest.fixture
def leve(tmp_path: Path) -> Path:
    f = tmp_path / "leve.csv"
    f.write_text(LEVE, encoding="utf-8")
    return f


# --------------------------------------------------------------------------- registry
def test_every_configured_adapter_is_registered():
    assert list(adapters_json()) == list(load_config("exchange")["adapters"])
    with pytest.raises(ProjectError, match="inconnu"):
        get("zz")


def test_wrong_suffix_is_refused(repo, leve):
    p = repo.create("P")
    with pytest.raises(ProjectError, match="non lu"):
        import_file(repo, p.id, "valeurs_xlsx", leve)


# --------------------------------------------------------------------------- survey points
def test_survey_hand_values():
    pts, notes = parse_points(LEVE)
    assert [q.n for q in pts] == ["1", "2", "3"] and pts[0].x == pytest.approx(523100.25)
    assert pts[2].code == "ROUTE" and "en-tête lu" in notes[0]
    s = summary(pts)
    assert s["nb_points"][0] == 3
    assert s["z_min"][0] == pytest.approx(675.40) and s["z_max"][0] == pytest.approx(677.0)
    assert s["emprise_x"][0] == pytest.approx(19.75) and s["emprise_y"][0] == pytest.approx(9.90)


@pytest.mark.parametrize(
    "text",
    [
        "1 523100.25 3912000.10 675.40\n2 523110 3912005 676.1 TN\n",
        "1\t523100.25\t3912000.10\t675.40\n2\t523110\t3912005\t676.1\n",
        "1,523100.25,3912000.10,675.40\n2,523110,3912005,676.1\n",
    ],
)
def test_survey_without_header_any_separator(text):
    pts, _ = parse_points(text)
    assert (
        len(pts) == 2 and pts[0].z == pytest.approx(675.40) and pts[1].y == pytest.approx(3912005)
    )


def test_survey_errors_list_every_bad_line():
    with pytest.raises(ProjectError) as e:
        parse_points("1;1;2;3\n1;4;5;6\n2;a;5;6\n")
    msgs = " ".join(e.value.errors)
    assert "ligne 2" in msgs and "déjà lu ligne 1" in msgs and "ligne 3" in msgs
    with pytest.raises(ProjectError, match="Z"):
        parse_points("N;X;Y;code\n1;1;2;a\n")
    with pytest.raises(ProjectError, match="séparateur"):
        parse_points("1;2\n")


def test_survey_import_export_round_trip(repo, leve, tmp_path):
    p = repo.create("Levé")
    rep = import_file(repo, p.id, "points_topo", leve)
    p = repo.load(p.id)
    assert "topo/leve.csv" in [f.path for f in p.files]
    v = p.data["topo"]["leve_emprise_x"]
    assert v.value == pytest.approx(19.75) and v.origin == "imported" and v.unit == "m"
    assert "3 point(s)" in rep.messages[0]
    rep2 = import_file(repo, p.id, "points_topo", leve)  # same name again: kept beside
    assert "topo/leve-2.csv" in rep2.changed
    files = export_files(repo, p.id, "points_topo", tmp_path / "ex")
    csv = next(f for f in files if f.name == "leve-points.csv")
    again, _ = parse_points(csv.read_text(encoding="utf-8"))
    assert [(q.n, q.x, q.y, q.z, q.code) for q in again] == [
        (q.n, q.x, q.y, q.z, q.code) for q in parse_points(LEVE)[0]
    ]
    dxf = ezdxf.readfile(next(f for f in files if f.name == "leve-points.dxf"))
    assert len(dxf.modelspace().query("POINT")) == 3
    assert not any(f.suffix == ".geojson" for f in files)  # no EPSG: no WGS 84


def test_survey_geojson_with_epsg(repo, leve, tmp_path):
    from hydra_etudes.m10_reseau.geo import from_wgs84

    p = repo.create("Levé", epsg=22391)
    repo.save(p)
    import_file(repo, p.id, "points_topo", leve)
    files = export_files(repo, p.id, "points_topo", tmp_path / "ex")
    gj = json.loads(next(f for f in files if f.suffix == ".geojson").read_text(encoding="utf-8"))
    lon, lat, z = gj["features"][0]["geometry"]["coordinates"]
    x, y = from_wgs84([(lon, lat)], 22391)[0]
    assert x == pytest.approx(523100.25, abs=0.01) and y == pytest.approx(3912000.10, abs=0.01)
    assert z == pytest.approx(675.40)


# --------------------------------------------------------------------------- values and prices
def test_values_round_trip_changes_nothing_then_one_edit(repo, tmp_path):
    p = examples.materialise("demo-chateau", repo)
    f = export_files(repo, p.id, "valeurs_xlsx", tmp_path)[0]
    assert import_file(repo, p.id, "valeurs_xlsx", f).changed == []
    wb = load_workbook(f)
    ws = wb["Valeurs"]
    rows = {r[0].value: r for r in ws.iter_rows(min_row=2) if r[0].value}
    assert "data.besoins.population" in rows or any(k.endswith(".population") for k in rows)
    key = next(k for k in rows if k.startswith("chateau."))
    rows[key][1].value = 123.5
    rows["data.besoins.taux_croissance"][1].value = "2,5"  # comma typed in Excel as text
    wb.save(f)
    rep = import_file(repo, p.id, "valeurs_xlsx", f)
    assert sorted(rep.changed) == sorted([key, "data.besoins.taux_croissance"])
    p = repo.load(p.id)
    v = p.data["besoins"]["taux_croissance"]
    assert v.value == pytest.approx(2.5) and v.unit == "%" and v.origin == "imported"
    assert v.source.startswith(f"{f.name}, ligne ")


def test_values_bad_path_names_the_line(repo, tmp_path):
    p = repo.create("P")
    f = export_files(repo, p.id, "valeurs_xlsx", tmp_path)[0]
    wb = load_workbook(f)
    wb["Valeurs"].append(["nimporte.quoi.ici.x", 3, "", "", ""])
    wb.save(f)
    with pytest.raises(ProjectError) as e:
        import_file(repo, p.id, "valeurs_xlsx", f)
    assert e.value.errors[0].startswith("ligne ")


def test_prices_template_and_import(repo, tmp_path):
    p = repo.create("P")
    f = export_files(repo, p.id, "prix_xlsx", tmp_path)[0]
    ws = load_workbook(f)["BPU"]
    first = next(ws.iter_rows(min_row=2, values_only=True))
    assert first[0] == "beton_arme" and first[3] == pytest.approx(350.0)
    rep = import_file(repo, p.id, "prix_xlsx", f)
    assert len(rep.changed) == len(load_config("exchange")["prices_sheet"]["demo"])
    v = repo.load(p.id).data["prix"]["beton_arme"]
    assert v.value == pytest.approx(350.0) and v.unit == "TND/m3" and v.origin == "imported"
    wb = load_workbook(f)
    wb["BPU"].append(["Béton!", "x", "m3", 10])
    wb["BPU"].append(["acier", "x", "kg", -1])
    wb.save(f)
    with pytest.raises(ProjectError) as e:
        import_file(repo, p.id, "prix_xlsx", f)
    assert len(e.value.errors) == 2


# --------------------------------------------------------------------------- networks
def test_network_inp_in_and_out(repo, tmp_path):
    from hydra_etudes.m13_reseau import model as m13

    p = repo.create("Réseau")
    rep = import_file(repo, p.id, "reseau", library_inp("Net1"), ouvrage_name="Net1 EPANET")
    p = repo.load(p.id)
    o = p.ouvrage(rep.ouvrage)
    assert o.kind == "reseau_carte" and o.name == "Net1 EPANET"
    net = m13.load(repo.inputs(p.id) / o.inputs[0])
    files = export_files(
        repo, p.id, "reseau", tmp_path / "ex", ouvrage=o.id, formats=["inp", "dxf"]
    )
    assert sorted(f.suffix for f in files) == [".dxf", ".inp"]
    back = import_file(repo, p.id, "reseau", next(f for f in files if f.suffix == ".inp"))
    net2 = m13.load(repo.inputs(p.id) / repo.load(p.id).ouvrage(back.ouvrage).inputs[0])
    assert (len(net2.nodes), len(net2.pipes)) == (len(net.nodes), len(net.pipes))
    with pytest.raises(ProjectError, match="inconnu"):
        export_files(repo, p.id, "reseau", tmp_path / "ex", ouvrage=o.id, formats=["xyz"])


def test_network_shapefile_zip(repo, tmp_path):
    p = repo.create("Réseau", epsg=22391)
    repo.save(p)
    import_file(repo, p.id, "reseau", examples_net(tmp_path))
    files = export_files(repo, p.id, "reseau", tmp_path / "shp", formats=["shp"])
    z = tmp_path / "reseau_shp.zip"
    with zipfile.ZipFile(z, "w") as zz:
        for f in files:
            zz.write(f, f"couches/{f.name}")
    rep = import_file(repo, p.id, "reseau", z)
    assert "nœud" in rep.messages[0]
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zz:
        zz.writestr("../evil.shp", b"x")
    with pytest.raises(ProjectError, match="refusée"):
        import_file(repo, p.id, "reseau", bad)


def examples_net(tmp_path: Path) -> Path:
    """The demo village of M13 as GeoJSON (a projected network with a CRS)."""
    from hydra_etudes.m13_reseau import io_gis
    from hydra_etudes.m13_reseau.demo_village import build

    f = tmp_path / "village.geojson"
    io_gis.export_geojson(build(), f)
    return f


# --------------------------------------------------------------------------- cartouche, dossier
def test_cartouche_on_a_copy(repo, tmp_path):
    p = repo.create("Projet X", maitre_ouvrage="CRDA", mission="APD")
    src = tmp_path / "plan.dxf"
    doc = ezdxf.new()
    doc.modelspace().add_line((0, 0), (100, 50))
    doc.saveas(src)
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    out = cartouche.stamp(
        src, tmp_path / "out" / "plan.dxf", cartouche.fields(p, "Château", "plan.dxf", "2026-12-10")
    )
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before
    texts = [t.dxf.text for t in ezdxf.readfile(out).modelspace().query("TEXT[layer=='CARTOUCHE']")]
    for word in ("CRDA", "Projet X", "Château", "2026-12-10", "plan.dxf"):
        assert word in texts
    assert any(t.startswith("APD") for t in texts) and any("PROTOTYPE" in t for t in texts)


def test_dossier_by_mission(repo, tmp_path):
    p = examples.materialise("demo-conduite", repo)
    with pytest.raises(ProjectError, match="calcul"):
        dossier.build(repo, p.id, "APD")
    run_ouvrage(repo, p.id, "conduite")
    with pytest.raises(ProjectError, match="inconnue"):
        dossier.build(repo, p.id, "ZZ")
    aps = zipfile.ZipFile(dossier.build(repo, p.id, "APS", tmp_path / "aps.zip"))
    apd = zipfile.ZipFile(dossier.build(repo, p.id, "APD", tmp_path / "apd.zip"))
    na, nd = aps.namelist(), apd.namelist()
    assert f"00_projet/{p.id}.hydra" in na and "00_bordereau_d_envoi.xlsx" in na
    assert not any(n.endswith(".dxf") for n in na) and any(n.endswith(".dxf") for n in nd)
    assert any("bpu-" in n for n in nd) and not any("bpu-" in n for n in na)
    assert "01_conduite/note_de_calcul.docx" in nd
    ws = load_workbook(io.BytesIO(apd.read("00_bordereau_d_envoi.xlsx")))["Bordereau"]
    listed = [r[3] for r in ws.iter_rows(min_row=3, values_only=True) if r[3]]
    assert sorted(listed) == sorted(n for n in nd if n != "00_bordereau_d_envoi.xlsx")
    dxf_name = next(n for n in nd if n.endswith(".dxf"))
    stamped = tmp_path / "s.dxf"
    stamped.write_bytes(apd.read(dxf_name))
    assert "CARTOUCHE" in ezdxf.readfile(stamped).layers


# --------------------------------------------------------------------------- routes
def test_exchange_routes(tmp_path, leve):
    from hydra_etudes.api import create_app

    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    c = TestClient(app, base_url="http://127.0.0.1")
    assert "points_topo" in c.get("/api/echange").json()["adapters"]
    pid = c.post("/api/projets/exemples/demo-conduite").json()["id"]
    r = c.post(f"/api/projets/{pid}/importer/points_topo?nom=leve.csv", content=leve.read_bytes())
    assert r.status_code == 200 and r.json()["import"]["changed"][0] == "topo/leve.csv"
    assert any(v["path"] == "data.topo.leve_nb_points" for v in r.json()["values"])
    r = c.post(f"/api/projets/{pid}/importer/points_topo?nom=x.csv", content=b"1;2\n")
    assert r.status_code == 422 and "séparateur" in r.json()["detail"][0]
    r = c.post(f"/api/projets/{pid}/exporter/points_topo")
    assert r.status_code == 200 and r.json()["files"][0].startswith("_exports/points_topo/")
    assert c.get(f"/api/projets/{pid}/sorties/{r.json()['files'][0]}").status_code == 200
    assert c.post(f"/api/projets/{pid}/dossier?mission=APD").status_code == 422  # no run yet
    c.post(f"/api/projets/{pid}/ouvrages/conduite/calcul")
    r = c.post(f"/api/projets/{pid}/dossier?mission=APD")
    assert r.status_code == 200 and r.json()["path"].endswith("APD.zip")
    assert "missions" in c.get("/api/workflow").json()
