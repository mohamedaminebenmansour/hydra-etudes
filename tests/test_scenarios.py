"""Training scenarios pack (data/scenarios/scenarios.yaml, src/hydra_etudes/scenarios/).

Hand values:
- profile: control points (0, 100) and (100, 90), depth 1.00 m -> first point TN 100.00,
  projet 100.00 - 1.00 = 99.00; last point PK 100, TN 90.00, projet 89.00 (no noise on the
  control points, end depths exact).
- EPANET: junction 300 m east and 400 m south of the reservoir -> straight 500 m x 1.05 = 525.0 m;
  demand 0.5 L/s = 0.0005 m3/s; head 120 m.
- survey: z = z0 + sx dx + sy dy (+ noise sd 0.05 m): z0 50, sx 0.02, point (10, 0) -> 50.20 m.
- GeoJSON: PE100 SDR 17 inner diameter 141.0 mm -> DE 160 mm (160 - 2 x 9.5 = 141.0).
- brise-charge s03 (Q 8 L/s, 230 -> 160 m): 15 steps, 3 checks, 0 failed (catalogue engine).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hydra_etudes.projet.model import Ouvrage
from hydra_etudes.projet.ouvrages import pipe_override
from hydra_etudes.projet.repository import ProjectRepository
from hydra_etudes.scenarios import build as B
from hydra_etudes.scenarios import files as F

SITE = {"lon": 10.0, "lat": 36.0}


def test_scenarios_file_is_complete() -> None:
    from hydra_etudes.catalogue import form, type_keys

    doc = B.load()
    sc = doc["scenarios"]
    types = {o["type"] for s in sc for o in s.get("ouvrages") or [] if o["kind"] == "reservoir"}
    assert set(type_keys()) <= types  # the 8 catalogue types are all trained
    kinds = {o["kind"] for s in sc for o in s.get("ouvrages") or []}
    assert {
        "chateau_eau",
        "conduite_profil",
        "etude_aep",
        "nouveau_reservoir",
        "profil_import",
        "reservoir",
    } <= kinds
    for s in sc:
        assert s["title_en"] and s["story"] and s["story_en"] and s["learn"] and s["learn_en"]
        for o in s.get("ouvrages") or []:
            if o["kind"] == "reservoir":
                fields = {f.key: f for f in form(o["type"])}
                for k, v in o["values"].items():
                    f = fields[k]
                    assert f.min is None or v >= f.min, (s["id"], k)
                    assert f.max is None or v <= f.max, (s["id"], k)
    assert sum(1 for s in sc if s.get("exercise")) == 3
    assert sum(1 for s in sc if not s.get("exercise")) == 16


def test_profile_points_hand_values(tmp_path: Path) -> None:
    spec = {
        "name": "t",
        "title": "CONDUITE PEHD DE 110 PN 10",
        "from": "A",
        "to": "B",
        "DE_mm": 110,
        "PN_bar": 10,
        "spacing_m": 50,
        "depth_m": 1.0,
        "seed": 0,
        "control": [[0, 100.0], [100, 90.0]],
    }
    pts = F.profile_points(spec)
    assert (pts[0]["tn_m_ngt"], pts[0]["projet_m_ngt"]) == (100.0, 99.0)
    assert (pts[-1]["pk_m"], pts[-1]["tn_m_ngt"], pts[-1]["projet_m_ngt"]) == (100.0, 90.0, 89.0)
    for p in pts:
        assert p["projet_m_ngt"] == pytest.approx(p["tn_m_ngt"] - p["profondeur_m"], abs=0.011)
    assert F.profile_points(spec) == pts  # deterministic
    csv_path, meta = F.write_profile_csv(spec, tmp_path)
    from hydra_etudes.m10_reseau.profile import load_profile

    prof = load_profile(csv_path)
    assert len(prof.points) == len(pts)
    assert meta.exists()


def test_inp_hand_values(tmp_path: Path) -> None:
    import wntr

    net = {
        "reservoir": {"id": "R", "dx": 0, "dy": 0, "head": 120.0, "elevation": 115.0},
        "nodes": [["N1", 300, -400, 90.0, 0.5]],
        "pipes": [["P1", "R", "N1", 96.8]],
    }
    path = F.write_inp(net, SITE, 22391, tmp_path / "t.inp", title="test")
    wn = wntr.network.WaterNetworkModel(str(path))
    assert wn.get_link("P1").length == pytest.approx(525.0, rel=0.01)
    assert wn.get_node("N1").base_demand == pytest.approx(0.0005, rel=0.01)
    assert wn.get_node("R").base_head == pytest.approx(120.0, rel=0.01)
    assert wn.get_link("P1").diameter == pytest.approx(0.0968, rel=0.01)


def test_survey_hand_values(tmp_path: Path) -> None:
    from hydra_etudes.echange.survey import read_file

    spec = {
        "dx0": 0,
        "dy0": 0,
        "nx": 2,
        "ny": 2,
        "step_m": 10.0,
        "z0": 50.0,
        "slope_x": 0.02,
        "slope_y": 0.0,
        "seed": 1,
    }
    path = F.write_survey(spec, SITE, 22391, tmp_path / "leve.csv")
    assert "," in path.read_text(encoding="utf-8").splitlines()[1]  # decimal comma
    pts = read_file(path)
    assert len(pts) == 4 and {p.code for p in pts} == {"BORNE"}
    assert pts[1].z == pytest.approx(50.20, abs=0.2)
    assert pts[1].x - pts[0].x == pytest.approx(10.0, abs=0.01)


def test_pipe_override_origins() -> None:
    o = Ouvrage(
        id="c",
        kind="conduite_profil",
        data={
            "Q_l_s": {"value": 6.0, "origin": "demo", "source": "pack"},
            "H0_m_ngt": {"value": 263.0, "origin": "imported", "source": "x.xlsx"},
            "DE_mm": {"value": 110, "origin": "default", "source": "config"},
            "autre": 1.0,
        },
    )
    ov = pipe_override(o)
    assert set(ov) == {"Q_l_s", "H0_m_ngt", "DE_mm"}
    assert ov["Q_l_s"] == {"value": 6.0, "origin": "demo", "detail": "pack"}
    assert ov["H0_m_ngt"]["origin"] == "user"
    assert ov["DE_mm"]["origin"] == "demo"


def test_pipe_values_reach_m10(tmp_path: Path) -> None:
    """Q and H0 typed on the ouvrage are the ones the pipe study uses (not the DEMO rules)."""
    from hydra_etudes.projet.ouvrages import run_ouvrage

    doc = B.load()
    sc = next(s for s in doc["scenarios"] if s["id"] == "s11-gravitaire-beja")
    repo = ProjectRepository(tmp_path / "p")
    B.build_project(repo, sc, tmp_path / "f", doc["source_label"])
    s = run_ouvrage(repo, sc["id"], "conduite")
    by_id = {st.id: st for st in s.steps}
    h0 = next(st for i, st in by_id.items() if i.endswith(".H0"))
    q = next(st for i, st in by_id.items() if i.endswith(".Q"))
    assert (h0.value, q.value) == (263.0, 6.0)
    assert "DEMO" in (h0.note or "")  # origin demo of the scenario is said in the note


def test_geojson_network_has_de_pn(tmp_path: Path) -> None:
    import json

    net = {
        "reservoir": {"id": "R", "dx": 0, "dy": 0, "head": 120.0, "elevation": 115.0},
        "nodes": [["N1", 300, -400, 90.0, 0.5]],
        "pipes": [["P1", "R", "N1", 141.0]],
    }
    path = F.write_geojson(net, SITE, 22391, tmp_path / "r.geojson", title="t")
    feats = json.loads(path.read_text(encoding="utf-8"))["features"]
    pipe = next(f for f in feats if f["geometry"]["type"] == "LineString")["properties"]
    assert (pipe["de_mm"], pipe["pn_bar"], pipe["materiau"]) == (160, 10.0, "PE100")
    from hydra_etudes.echange.network import read_network

    imp = read_network(path, "r.geojson", 22391)
    p = next(iter(imp.project.pipes.values()))
    assert p.de_mm.value == 160 and p.de_mm.source == "import"


def test_build_run_export_and_install(tmp_path: Path) -> None:
    out, results = B.build_pack(tmp_path, only=["s03-brise-charge-zaghouan"], log=lambda *_: None)
    assert out.suffix == ".zip" and out.exists()
    r = results[0]
    assert r.ok
    run = r.runs[0]
    assert (run["n_steps"], run["n_checks"], run["failed"]) == (15, 3, [])
    pack = tmp_path / B.PACK_NAME
    hydra = pack / "1_projets" / "s03-brise-charge-zaghouan.hydra"
    assert hydra.exists()
    for name in ("SCENARIOS.md", "RESULTATS.md", "RESULTATS.json", "GUIDE_SCENARIOS.md"):
        assert (pack / name).exists(), name
    repo = ProjectRepository(tmp_path / "studio")
    assert B.install(pack, repo) == ["s03-brise-charge-zaghouan"]
    assert B.install(pack, repo) == []  # a scenario already there is left as it is
    p = repo.load("s03-brise-charge-zaghouan")
    v = p.ouvrage("bc").data["Q_l_s"]
    assert (v.value, v.origin) == (8.0, "demo")
    assert p.gouvernorat == "Zaghouan" and p.epsg == 22391 and p.criteria_profile == "dggree"


def test_own_file_keeps_real_origins(tmp_path: Path) -> None:
    """--fichier: a private scenarios file (real data) builds its own pack, and a value given as
    {value, origin, source} keeps its origin (plan) while a plain value stays DEMO."""
    src = tmp_path / "reel.yaml"
    src.write_text(
        """format: hydra_scenarios/1
pack_name: pack-test-reel
source_label: "DEMO – à confirmer"
scenarios:
  - id: r-test
    level: 1
    real: true
    real_source: "DEMO – absente des documents"
    title: "Projet réel de test"
    title_en: "Real test project"
    maitre_ouvrage: CRDA
    mission: APD
    gouvernorat: "Kairouan"
    delegation: "Haffouz"
    epsg: 22391
    profile: dggree
    story: "Brise-charge lu sur un plan."
    story_en: "Break-pressure tank read on a drawing."
    learn: ["origine des valeurs"]
    learn_en: ["value origins"]
    ouvrages:
      - id: bc
        kind: reservoir
        type: brise_charge
        name: "BC1"
        values:
          z_radier_m: {value: 160.0, origin: plan, source: "Plan n°1"}
          H_up_m: 230.0
          Q_l_s: 8.0
""",
        encoding="utf-8",
    )
    out, results = B.build_pack(tmp_path / "o", source=src, log=lambda *_: None)
    assert out.name == "pack-test-reel.zip" and results[0].ok
    repo = ProjectRepository(tmp_path / "studio")
    assert B.install(out.with_suffix(""), repo) == ["r-test"]
    d = repo.load("r-test").ouvrage("bc").data
    assert (d["z_radier_m"].value, d["z_radier_m"].origin) == (160.0, "plan")
    assert d["H_up_m"].origin == "demo" and d["H_up_m"].source == "DEMO – absente des documents"
