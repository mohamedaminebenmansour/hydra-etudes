"""M13 outputs (spec_M13 §8, step R8): whole chain on the DEMO village, every file written and
readable, PROTOTYPE on every file, every design choice and its reason in the note, CLI.

Hand values (tolerance 1 %, CLAUDE.md):
- Pipe P1 (borehole F1 -> pumping station SP1): straight 8 m east -> L = 8.00 m.
- Standpipe BF6 (outside the zone Z1): DEMO point demand 0.5 L/s, only consumer behind pipe P30 ->
  Q = 0.5 L/s; DE 63 PN 10 (SDR17, e = 3.8 mm): Di = 63 - 7.6 = 55.4 mm,
  V = 4 Q / (pi Di²) = 4 x 0.0005 / (pi x 0.0554²) = 0.2074 m/s.
- Hazen-Williams check of the « Calcul hydraulique » sheet: PERTE = J [m/km] x L / 1000.
"""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from html import unescape
from pathlib import Path

import ezdxf
import pytest
from docx import Document
from openpyxl import load_workbook

from hydra_etudes.__main__ import main
from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import calc, demo_village, io_gis
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import outputs as o

REL = 0.01
CFG = load_config("reseau_carte_outputs")
DEMO = demo_village.PATH
NOTICE = "PROTOTYPE"


@pytest.fixture(scope="module")
def demo_out(tmp_path_factory):
    return o.run_outputs(DEMO, tmp_path_factory.mktemp("carte"), date="2026-12-08")


def docx_text(path: Path) -> str:
    """Every text of the document (paragraphs, tables, header), one w:t per line."""
    with zipfile.ZipFile(path) as z:
        xml = "".join(z.read(n).decode("utf-8") for n in z.namelist()
                      if n.startswith("word/") and n.endswith(".xml"))  # fmt: skip
    return "\n".join(unescape(t) for t in re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml))


# --------------------------------------------------------------------------- #
# Demo village
# --------------------------------------------------------------------------- #


def test_demo_file_is_the_generator_output(tmp_path):
    path = demo_village.write(tmp_path / "demo.json")
    assert path.read_bytes() == DEMO.read_bytes()
    p = m.load(DEMO)
    kinds = [n.kind for n in p.nodes.values()]
    assert len(p.pipes) == 30 and p.crs_epsg == 22391
    assert kinds.count("source") == 1 and kinds.count("tank") == 1
    assert kinds.count("standpipe") == 6 and kinds.count("pump") == 1
    assert all(n.props["elevation_m"].source == "demo" for n in p.nodes.values())
    assert all("DEMO" in n.props["elevation_m"].note for n in p.nodes.values())
    lon, lat = p.nodes["node-1"].point.lon, p.nodes["node-1"].point.lat
    assert 7.5 < lon < 11.6 and 30.2 < lat < 37.6  # Tunisia (fictitious place)


def test_hand_values(demo_out):
    ch = demo_out.chain
    p1 = next(x for x in ch.designed.pipes.values() if x.name == "P1")
    assert p1.length_m == pytest.approx(8.0, rel=REL)
    peak = ch.final.cases["peak"]
    assert abs(peak.links["P30"].flow_m3_s) == pytest.approx(0.0005, rel=REL)
    assert abs(peak.links["P30"].velocity_m_s) == pytest.approx(0.2074, rel=REL)


def test_demo_design_is_meaningful(demo_out):
    s = o.summary(demo_out.chain)
    assert demo_out.chain.stopped is None
    assert s["n_nodes"] == 25 and s["n_pipes"] == 30
    assert s["topology"].get("failure", 0) == 0
    assert s["n_upsized"] >= 3  # trunk and rising main upsized from the drawn DE 63 / 90
    assert s["ventouses"] >= 1 and s["vidanges"] >= 1
    assert s["protections"].get("RED_SERVICE", 0) >= 1  # hamlet static pressure > p_max
    assert s["cost"] > 0 and s["currency"]
    assert all(s["cases_valid"].values())
    lo, hi = s["peak_pressure_m"]
    assert 0 < lo < hi
    assert s["n_steps"] == len(demo_out.chain.trace) and s["n_checks"] > 100


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #


def test_every_file_exists_and_opens(demo_out):
    f = demo_out.files
    for kind in ("note", "workbook", "drawing", "inp_dynamic", "inp_static", "kml", "geojson",
                 "results", "trace"):  # fmt: skip
        assert f[kind].is_file(), kind
    assert f["note"].name == CFG["files"]["note"]
    assert Document(str(f["note"])).paragraphs
    wb = load_workbook(f["workbook"])
    assert set(CFG["workbook"]["sheets"].values()) - {CFG["workbook"]["sheets"]["hydraulic"]} \
        <= set(wb.sheetnames)  # fmt: skip
    profiles = [p for k, p in f.items() if k.startswith("profile_")]
    assert len(profiles) == 30
    assert all(p.parent.name == CFG["profiles_dir"] for p in profiles)
    for path in [f["drawing"], *profiles[:3]]:
        doc = ezdxf.readfile(path)
        assert not doc.audit().has_errors, path.name
    ET.parse(f["kml"])
    gj = json.loads(f["geojson"].read_text(encoding="utf-8"))
    assert gj["type"] == "FeatureCollection" and len(gj["features"]) == 55
    json.loads(f["results"].read_text(encoding="utf-8"))
    assert len(json.loads(f["trace"].read_text(encoding="utf-8"))["steps"]) == len(
        demo_out.chain.trace)


def test_inp_files_load_and_run_in_wntr(demo_out):
    import wntr

    for kind, factor in (("inp_dynamic", 1.0), ("inp_static", 0.01)):
        wn = wntr.network.WaterNetworkModel(str(demo_out.files[kind]))
        res = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=str(demo_out.folder / f"t_{kind}"))
        assert res.node["pressure"].shape[1] == len(wn.node_name_list)
        q = wn.get_node("BF6").demand_timeseries_list[0].base_value
        assert q == pytest.approx(0.0005 * factor, rel=REL)


def test_synoptic_layers_and_georeference(demo_out):
    doc = ezdxf.readfile(demo_out.files["drawing"])
    layers = {x.dxf.name for x in doc.layers}
    for kind in ("SOURCE", "PUMP", "TANK", "JUNCTION", "STANDPIPE"):
        assert f"M13_{kind}" in layers
    assert {"M13_CONDUITES", "M13_NOEUDS", "M13_ETIQUETTES", "M13_PROTECTIONS"} <= layers
    assert doc.header.custom_vars.get("HYDRA_EPSG") == "22391"
    xs = [e.dxf.insert.x for e in doc.modelspace().query("INSERT")]
    assert min(xs) > 500000  # metres of EPSG:22391, not local coordinates
    # still read back by the M13 DXF import
    imp = io_gis.import_dxf(demo_out.files["drawing"])
    assert len(imp.project.pipes) == 30


def test_kml_colours_and_geojson_results(demo_out):
    ns = {"k": io_gis.KML_NS}
    root = ET.parse(demo_out.files["kml"]).getroot()
    colours = root.findall(".//k:LineStyle/k:color", ns)
    assert len(colours) == 30
    allowed = set(load_config("network_design")["calc"]["kml_colours"].values())
    assert {c.text for c in colours} <= allowed
    gj = json.loads(demo_out.files["geojson"].read_text(encoding="utf-8"))
    bf6 = next(f for f in gj["features"] if f["properties"].get("nom") == "BF6")
    peak = demo_out.chain.final.cases["peak"]
    assert bf6["properties"]["p_pointe_m"] == pytest.approx(peak.nodes["BF6"].pressure_m, abs=1e-3)


def test_prototype_on_every_file(demo_out):
    f = demo_out.files
    assert NOTICE in docx_text(f["note"])
    wb = load_workbook(f["workbook"])
    for ws in wb.worksheets:
        assert NOTICE in str(ws["A1"].value), ws.title
    for kind, path in f.items():
        if kind in ("note", "workbook"):
            continue
        assert NOTICE in path.read_text(encoding="utf-8", errors="replace"), path.name


def test_note_has_every_design_choice_and_reason(demo_out):
    text = docx_text(demo_out.files["note"])
    choices = [s for s in demo_out.chain.trace.steps
               if s.id.startswith("M13.DESIGN.") and ".M10." not in s.id]  # fmt: skip
    assert len(choices) > 50
    for s in choices:
        assert s.id in text, s.id
        assert s.title in text, s.id
        if s.note:
            assert s.note in text, s.id
    for pd in demo_out.chain.result.pipes.values():
        assert pd.economic_reason in text and pd.pn_reason in text
    # the M10 steps of each pipe are in the annex, by id
    m10 = [s for s in demo_out.chain.trace.steps if ".M10." in s.id]
    assert m10 and all(s.id in text for s in m10)
    assert "Valeurs DEMO" in text and "DEMO – village synthétique" in text
    for sid in o.summary(demo_out.chain)["failed"]:
        assert sid in text


def test_workbook_chaamba_layout(demo_out):
    wb = load_workbook(demo_out.files["workbook"])
    ws = wb[CFG["workbook"]["sheets"]["hydraulic"].format(case="pointe")]
    heads = load_config("etude_aep")["outputs"]["workbook"]["pipe_headers"]
    rows = list(ws.iter_rows(values_only=True))
    k = next(i for i, r in enumerate(rows) if r[0] == heads[0])
    assert list(rows[k][: len(heads)]) == heads
    first = rows[k + 2]  # after the units row
    assert first[0] == "P1"
    assert first[9] == f"=I{k + 3}*D{k + 3}/1000"  # PERTE = J x L / 1000


def test_failed_simulation_is_never_a_result():
    bad = calc.CaseResult(case="peak", title="cas de pointe", valid=False,
                          invalid_reason="non convergence", options=calc.options())  # fmt: skip
    out = o._case_json(bad)
    assert out == {"valid": False, "invalid_reason": "non convergence", "alerts": []}
    assert o.pressure_range(bad) is None


# --------------------------------------------------------------------------- #
# Chain stopped, imports, CLI
# --------------------------------------------------------------------------- #


def test_topology_failure_stops_and_writes_the_report(tmp_path):
    p = m.load(DEMO)
    n = p.nodes["node-5"]
    props = {k: v for k, v in n.props.items() if k != "elevation_m"}
    p = p.model_copy(update={"nodes": {**p.nodes, n.id: n.model_copy(update={"props": props})}})
    src = m.save(p, tmp_path / "sans_cote.json")
    r = o.run_outputs(src, tmp_path / "out")
    assert r.chain.stopped and "topologique" in r.chain.stopped
    assert r.chain.result is None
    assert set(r.files) == {"note", "workbook", "results", "trace"}
    text = docx_text(r.files["note"])
    assert "Calcul arrêté" in text and "BLOQUANT" in text and NOTICE in text
    res = json.loads(r.files["results"].read_text(encoding="utf-8"))
    assert res["summary"]["stopped"] and "final" not in res
    assert main(["reseau-carte", str(src), "--out", str(tmp_path / "cli")]) == 1


def test_cli_summary_and_exit_code(tmp_path, capsys):
    code = main(["reseau-carte", str(DEMO), "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith(CFG["notice"])
    for text in ("Nœuds         : 25", "Conduites     : 30", "Pression pointe", "DE avant",
                 "DE après", "PN            :", "ventouse", "Coût DEMO", "Dossier",
                 "reseau-carte-village-demo"):  # fmt: skip
        assert text in out, text
    assert (tmp_path / "reseau-carte-village-demo" / CFG["files"]["note"]).is_file()


def test_cli_unreadable_input(tmp_path, capsys):
    bad = tmp_path / "abime.kml"
    bad.write_text("<kml><Document><Placemark>", encoding="utf-8")
    assert main(["reseau-carte", str(bad), "--out", str(tmp_path)]) == 1
    assert "Fichier illisible" in capsys.readouterr().err
    other = tmp_path / "reseau.txt"
    other.write_text("rien", encoding="utf-8")
    assert main(["reseau-carte", str(other), "--out", str(tmp_path)]) == 1
    assert "non pris en charge" in capsys.readouterr().err
    assert main(["reseau-carte", str(tmp_path / "absent.json"), "--out", str(tmp_path)]) == 2
    assert "introuvable" in capsys.readouterr().err
    assert not (tmp_path / "reseau-carte-abime").exists()


def test_cli_prints_on_a_cp1252_console(tmp_path):
    env = {"PYTHONIOENCODING": "cp1252"}
    r = subprocess.run([sys.executable, "-m", "hydra_etudes", "reseau-carte", str(DEMO), "--out",
                        str(tmp_path)], capture_output=True, env={**os.environ, **env},
                       timeout=300)  # fmt: skip
    assert r.returncode == 0, r.stderr.decode("cp1252", errors="replace")
    assert b"Dossier" in r.stdout


def test_kml_import_path(tmp_path):
    kml = io_gis.export_kml(m.load(DEMO), tmp_path / "village.kml")
    r = o.run_outputs(kml, tmp_path / "out")
    s = o.summary(r.chain)
    assert r.chain.stopped is None and s["n_pipes"] == 30 and s["n_nodes"] == 25
    assert r.folder.name == "reseau-carte-village"
    assert all(s["cases_valid"].values()) and s["cost"] > 0
    assert math.isfinite(s["peak_pressure_m"][0])
    shutil.rmtree(r.folder)
