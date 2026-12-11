"""Site events register (docs/spec_terrain.md). Hand-calculated values, 1 % tolerance."""

from __future__ import annotations

import json
import math

import pytest

from hydra_etudes.terrain.calcul import calculer, calculer_evenement
from hydra_etudes.terrain.model import Evenement, Registre, read
from hydra_etudes.terrain.sortie import ecrire, guide_md

REL = 0.01
G = 9.81

REG = """projet: Test
marche_ht: 10000
evenements:
  - id: E1
    type: refus_acces
    description: le propriétaire refuse le passage
    solution: déviation par la piste
    conduite: {materiau: pehd, dn_mm: 110, pn_bar: 10}
    Q_l_s: 5
    L_projet_m: 170
    L_variante_m: 236
    coudes: [{angle_deg: 45, nombre: 2}, {angle_deg: 90, nombre: 1}]
    P_aval_m: 12
    couverture_m: 0.7
    profil: [[0, 10], [50, 12], [100, 11], [150, 9], [200, 10]]
    prix_ml_ht: 40
    jours_arret: 6
  - id: E2
    type: rocher
    description: rocher à 0.6 m
"""


def _reg(tmp_path):
    p = tmp_path / "registre.yaml"
    p.write_text(REG, encoding="utf-8")
    return read(p)


def test_deviation_hand_values(tmp_path):
    results, total = calculer(_reg(tmp_path))
    st = {s.id: s for s in results[0].steps}
    assert st["TER.E1.dL"].value == pytest.approx(66.0)
    D = 0.0968  # PE100 DE110 internal diameter (hydraulics.yaml pehd)
    V = 4 * 0.005 / (math.pi * D**2)
    assert st["TER.E1.V"].value == pytest.approx(V, rel=REL) and V == pytest.approx(0.679, rel=REL)
    # 2 bends 45 deg: N n fT V^2/2g, n = 16, fT(DN 80 class) = 0.018
    assert st["TER.E1.dH_coude1"].value == pytest.approx(2 * 16 * 0.018 * V**2 / (2 * G), rel=REL)
    # thrust 45 deg at PN10 on DE110: 2 p A sin 22.5
    A = math.pi * 0.11**2 / 4
    assert st["TER.E1.F_coude1"].value == pytest.approx(2 * 1000 * A * math.sin(math.radians(22.5)), rel=REL)
    dH = st["TER.E1.dH"].value
    assert st["TER.E1.P_aval_mod"].value == pytest.approx(12 - dH, rel=REL) and st["TER.E1.check_P"].check.ok
    assert not st["TER.E1.check_couverture"].check.ok  # 0.70 < 0.80: an avis, not a fix
    assert st["TER.E1.dM"].value == pytest.approx(66 * 40)
    assert "TER.E1.point_haut_1" in st and "TER.E1.point_bas_3" in st
    tot = {s.id: s for s in total}
    assert tot["TER.TOTAL.pct"].value == pytest.approx(26.4, rel=REL)
    assert not tot["TER.TOTAL.check_avenant"].check.ok  # 26.4 % > 20 %: avenant to consider


def test_missing_values_listed_not_assumed():
    r = calculer_evenement(Evenement(id="X", type="rocher", description="rocher"))
    assert r.steps == [] and any("couverture" in m for m in r.manques)
    with pytest.raises(ValueError):
        calculer_evenement(Evenement(id="Y", type="inconnu", description="?"))


def test_outputs_and_guide(tmp_path):
    reg = _reg(tmp_path)
    results, total = calculer(reg)
    files = ecrire(reg, results, total, tmp_path / "out")
    for k in ("excel", "avis", "guide", "trace", "note", "json"):
        assert files[k].is_file()
    assert json.loads(files["json"].read_text(encoding="utf-8"))["unclassified"] == []
    md = files["avis"].read_text(encoding="utf-8")
    assert "Documents à établir" in md and "ventouse" in md
    g = guide_md()
    assert "Refus d'accès" in g and "plan de récolement" in g


def test_xlsx_register(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Evenements"
    ws.append(["id", "type", "description", "materiau", "dn_mm", "Q_l_s", "L_projet_m", "L_variante_m", "coudes"])
    ws.append(["E1", "batiment_obstacle", "maison", "pehd", 110, 5, 100, 120, "90x2"])
    wb.save(tmp_path / "r.xlsx")
    reg = read(tmp_path / "r.xlsx")
    assert isinstance(reg, Registre) and reg.evenements[0].coudes[0].nombre == 2
    results, _ = calculer(reg)
    assert any(s.id == "TER.E1.dL" and s.value == 20 for s in results[0].steps)


def test_cli(tmp_path, capsys):
    from hydra_etudes.__main__ import main

    p = tmp_path / "registre.yaml"
    p.write_text(REG, encoding="utf-8")
    assert main(["terrain", "calculer", str(p), "-o", str(tmp_path / "o")]) == 0
    assert main(["terrain", "modele", "-o", str(tmp_path / "m.yaml")]) == 0
    assert read(tmp_path / "m.yaml").evenements[0].type == "refus_acces"
