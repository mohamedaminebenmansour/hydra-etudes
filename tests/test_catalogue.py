"""Reservoir catalogue (plan phase 3): registry, forms, new types, project runner, note.

Hand values
- Bâche de reprise: Q_in 2 L/s over 24 h (7.2 m3/h), pumping 3 L/s (10.8 m3/h) 16 h from 0 h:
  V_in = V_p = 172.8 m3/d; cumulative balance -3.6 m3/h for 16 h -> -57.6, back to 0 at 24 h:
  V_reg = 57.6 m3 -> standard 75 m3. Suction D_req = sqrt(4 * 0.003 / (pi * 1.0)) = 0.0618 m
  -> DN 80; v = 0.003 / (pi 0.08^2 / 4) = 0.597 m/s; Fr = 0.597 / sqrt(9.81 * 0.08) = 0.674;
  S = 0.08 (1 + 2.3 * 0.674) = 0.204 m; c = 0.04 m; c + S = 0.244 < 0.50 -> dead depth 0.50;
  h_u = 3.0 - 0.5 = 2.5 m; S_p = 75 / 2.5 = 30 m2; B = ceil(sqrt(30 / 1.5) = 4.472, 0.05) = 4.50;
  L = ceil(30 / 4.5 = 6.667, 0.05) = 6.70; V_u = 6.70 * 4.50 * 2.5 = 75.375 >= 75.
- Brise-charge: Q 5 L/s, t_r 120 s -> V 0.6 m3, S 0.6 m2, sqrt = 0.775 < 1.20 -> a = 1.20 m;
  H_down = 150 + 1.0 = 151 m; dH = 180 - 151 = 29 m; D_req = sqrt(4 * 0.005 / (pi * 1.5))
  = 0.0651 -> DN 80, v = 0.995 m/s; overflow DN 80: 1.84 * pi * 0.08 * 0.1^1.5 = 0.01463 m3/s
  >= 0.005; concrete (1.6^2) * 0.35 + 4 * 1.4 * 0.2 * 1.3 = 0.896 + 1.456 = 2.352 m3.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

from hydra_etudes.catalogue import CatalogueError, catalogue_json, form, resolve, type_keys
from hydra_etudes.catalogue.base import ReservoirType, register_type
from hydra_etudes.catalogue.common import ceil_step, choose_dn, window
from hydra_etudes.catalogue.run import run_type
from hydra_etudes.config import load_config
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.ouvrages import run_ouvrage
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

BACHE = {"Q_in_l_s": 2, "in_start_h": 0, "in_hours": 24, "Q_p_l_s": 3, "p_start_h": 0,
         "p_hours": 16, "n_cells": 1, "calcul_structure": False}  # fmt: skip


def _v(run, sid):
    return next(s for s in run.result.steps if s.id == sid)


# --------------------------------------------------------------------------- registry, forms
def test_every_config_type_has_a_plugin_and_a_form():
    cfg = load_config("catalogue")
    assert type_keys() == list(cfg["types"])
    js = catalogue_json()
    assert set(js["types"]) == set(cfg["types"])
    assert {t["family"] for t in js["types"].values()} <= set(js["families"])
    for k in type_keys():
        assert all(f.label and f.default is not None for f in form(k))


def test_registering_a_type_absent_from_the_config_is_refused():
    class Nope(ReservoirType):
        key = "nope"

        def run(self, x, rules):  # pragma: no cover
            raise AssertionError

    with pytest.raises(KeyError):
        register_type(Nope)


def test_resolve_fills_defaults_and_lists_every_error():
    x, defaulted = resolve("brise_charge", {"Q_l_s": "7,5"})
    assert x["Q_l_s"] == pytest.approx(7.5)
    assert "Q_l_s" not in defaulted and "t_r_s" in defaulted
    with pytest.raises(CatalogueError) as e:
        resolve("bache_reprise", {"Q_in_l_s": "abc", "in_hours": 30, "p_hours": 2.5,
                                  "n_cells": 3, "typo": 1})  # fmt: skip
    assert len(e.value.errors) == 5


def test_helpers():
    assert ceil_step(4.472, 0.05) == pytest.approx(4.50)
    assert ceil_step(4.50, 0.05) == pytest.approx(4.50)
    dn_list = load_config("hydraulics")["materials"]["fonte"]["dn_list"]
    assert choose_dn(dn_list, 0.0618) == (80, 0.08)
    assert [h for h in range(24) if window(h, 20, 8)] == [0, 1, 2, 3, 20, 21, 22, 23]


# --------------------------------------------------------------------------- bâche de reprise
def test_bache_hand_values(tmp_path: Path):
    r = run_type("bache_reprise", BACHE, tmp_path)
    exp = {"CAT.BR.V_in": 172.8, "CAT.BR.V_p": 172.8, "CAT.BR.V_reg": 57.6, "CAT.BR.V": 75.0,
           "CAT.BR.D": 0.08, "CAT.BR.v": 0.597, "CAT.BR.Fr": 0.674, "CAT.BR.S_sub": 0.204,
           "CAT.BR.h_dead": 0.50, "CAT.BR.h_u": 2.5, "CAT.BR.B": 4.50, "CAT.BR.L": 6.70,
           "CAT.BR.V_u": 75.375}  # fmt: skip
    for sid, val in exp.items():
        assert _v(r, sid).value == pytest.approx(val, rel=0.01), sid
    assert r.result.failed == []
    assert any("Structure non calculée" in n for n in r.result.notes)


def test_bache_two_cells_adds_the_partition(tmp_path: Path):
    r = run_type("bache_reprise", {**BACHE, "n_cells": 2}, tmp_path)
    e_p = load_config("rect_tank")["defaults"]["e_partition_m"]
    assert _v(r, "CAT.BR.L").value == pytest.approx(6.70 + e_p)


def test_bache_larger_inflow_is_throttled(tmp_path: Path):
    # 4 L/s over 24 h = 345.6 m3/d for 172.8 pumped: k = 0.5 -> same balance as the hand case
    r = run_type("bache_reprise", {**BACHE, "Q_in_l_s": 4}, tmp_path)
    assert _v(r, "CAT.BR.k_in").value == pytest.approx(0.5)
    assert _v(r, "CAT.BR.V_reg").value == pytest.approx(57.6)


def test_bache_starved_pumping_fails(tmp_path: Path):
    r = run_type("bache_reprise", {**BACHE, "Q_in_l_s": 1}, tmp_path)
    assert "CAT.BR.FEED" in r.result.failed


# --------------------------------------------------------------------------- brise-charge
def test_brise_charge_hand_values(tmp_path: Path):
    r = run_type("brise_charge", {}, tmp_path)
    exp = {
        "CAT.BC.V": 0.6,
        "CAT.BC.a": 1.20,
        "CAT.BC.H_down": 151.0,
        "CAT.BC.dH": 29.0,
        "CAT.BC.D": 0.08,
        "CAT.BC.v": 0.995,
        "CAT.BC.Q_o": 0.01463,
        "CAT.BC.CONC": 2.352,
    }
    for sid, val in exp.items():
        assert _v(r, sid).value == pytest.approx(val, rel=0.01), sid
    assert r.result.failed == []


def test_brise_charge_without_head_fails(tmp_path: Path):
    r = run_type("brise_charge", {"H_up_m": 150.5}, tmp_path)
    assert "CAT.BC.DH" in r.result.failed


# --------------------------------------------------------------------------- note
def test_note_lists_inputs_with_origin_and_every_step(tmp_path: Path):
    r = run_type("brise_charge", {"Q_l_s": 5.0}, tmp_path,
                 origins={"Q_l_s": ("valeur saisie", "plan APD p. 3")})  # fmt: skip
    assert set(r.files) == {"results", "trace", "note", "json"}
    doc = Document(str(r.files["note"]))
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    for s in r.result.steps:
        assert s.id in text
    assert "plan APD p. 3" in cells and "valeur par défaut" in cells
    assert "Valeurs à confirmer" in text


# --------------------------------------------------------------------------- project runner
@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(tmp_path / "projects")


def test_project_reservoir_form_and_run(repo: ProjectRepository):
    p = repo.create("Adduction douar")
    p, oid = wf.add_reservoir(p, "brise_charge", "BC 1")
    o = p.ouvrage(oid)
    assert o.kind == "reservoir" and o.data["type"].value == "brise_charge"
    assert o.data["t_r_s"].origin == "default" and o.data["t_r_s"].unit == "s"
    p = wf.set_value(p, f"{oid}.H_up_m", 200.0)
    repo.save(p)
    s = run_ouvrage(repo, p.id, oid)
    assert s.failed == [] and s.n_checks == 3
    assert (s.folder / "note_de_calcul.docx").is_file()
    assert (repo.outputs(p.id) / oid / "run.json").is_file()
    # an AI proposal blocks the run until accepted
    p = wf.set_value(repo.load(p.id), f"{oid}.Q_l_s", {"value": 9.0, "origin": "ai"})
    repo.save(p)
    with pytest.raises(ProjectError):
        run_ouvrage(repo, p.id, oid)


def test_project_reservoir_bad_values_are_listed(repo: ProjectRepository):
    p = repo.create("Station")
    p, oid = wf.add_reservoir(p, "bache_reprise", "Bâche")
    p = wf.set_value(p, f"{oid}.in_hours", 30)
    repo.save(p)
    with pytest.raises(ProjectError) as e:
        run_ouvrage(repo, p.id, oid)
    assert any("maximum" in m for m in e.value.errors)
    with pytest.raises(ProjectError):
        wf.add_reservoir(p, "inconnu", "X")


def test_routes(tmp_path: Path):
    from hydra_etudes.api import create_app

    c = TestClient(create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p"),
                   base_url="http://127.0.0.1")  # fmt: skip
    cat = c.get("/api/workflow").json()["catalogue"]
    assert "bache_reprise" in cat["types"]
    pid = c.post("/api/projets", json={"name": "Essai"}).json()["id"]
    assert (
        c.post(f"/api/projets/{pid}/ouvrages", json={"kind": "reservoir", "name": "R"}).status_code
        == 422
    )
    r = c.post(f"/api/projets/{pid}/ouvrages",
               json={"kind": "reservoir", "name": "BC", "type": "brise_charge"})  # fmt: skip
    assert r.status_code == 200
    state = c.get(f"/api/projets/{pid}/etat").json()
    assert any(v["path"] == "bc.t_r_s" for v in state["values"])


# --------------------------------------------------------------------------- engine types (slow)
@pytest.mark.slow
@pytest.mark.parametrize("key", ["sol_circulaire", "semi_enterre", "chateau_fut",
                                 "chateau_poteaux", "rect_sol", "rect_enterre", "bache_reprise"])  # fmt: skip
def test_every_type_runs_with_its_defaults(tmp_path: Path, key: str):
    r = run_type(key, {}, tmp_path)
    assert r.result.failed == []
    assert len(r.result.checks) > 0
    assert r.files["note"].stat().st_size > 10_000


# --------------------------------------------------------------------------- imposed geometry
def _row(r, label):
    return next(x.value for x in r.result.rows if x.label == label)


@pytest.mark.slow
def test_imposed_geometry_checks_a_signed_plan(tmp_path: Path):
    """Checking an existing plan: D 10.00 m, Hw 2.95 m, wall 0.25 m are kept as drawn.

    Hand value: V = pi x 10^2 / 4 x 2.95 = 231.7 m3 < 250 m3 asked -> check_V fails;
    with 231 m3 asked the plan passes every check.
    """
    plan = {"D_impose_m": 10.0, "Hw_impose_m": 2.95, "e_paroi_impose_m": 0.25,
            "buried_depth_m": 0.65}  # fmt: skip
    r = run_type("semi_enterre", {**plan, "V_m3": 250.0}, tmp_path / "a")
    assert _row(r, "Diamètre intérieur") == pytest.approx(10.0)
    assert _row(r, "Hauteur d'eau") == pytest.approx(2.95)
    assert _row(r, "Épaisseur de paroi") == pytest.approx(0.25)
    assert _row(r, "Volume utile obtenu") == pytest.approx(231.7, rel=0.01)
    assert _row(r, "Volume utile demandé") == pytest.approx(250.0)
    assert "M2.GEO.check_V" in r.result.failed
    ok = run_type("semi_enterre", {**plan, "V_m3": 231.0}, tmp_path / "b")
    assert ok.result.failed == []


def test_imposed_zero_means_calculated():
    from hydra_etudes.catalogue.engine_types import imposed

    assert imposed({"D_impose_m": 0.0, "Hw_impose_m": 3.0}) == {"Hw_m": 3.0}
    assert imposed({}) == {}
