"""Equipment of the ouvrages (docs/spec_equipement.md). Hand-calculated values, 1 % tolerance.

The bordereaux below are SYNTHETIC test files written by the test (two real layouts: one row per
article, and the « L'unité : … » row under the article); the private real bordereaux are read
only when they are on the machine (data/real/equipement/).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from openpyxl import Workbook

from hydra_etudes.equipement.calcul import calculer, calculer_ouvrage
from hydra_etudes.equipement.lecture import composition, lire_bordereau, nom_court, piece_from_text
from hydra_etudes.equipement.model import Donnee, Ligne, Nomenclature, Ouvrage, read, write
from hydra_etudes.equipement.sortie import ecrire

REL = 0.01
REAL = Path(__file__).resolve().parents[1] / "data" / "real" / "equipement"


def _steps(r):
    return {s.id.split(".", 2)[-1]: s for s in r.steps}


# --------------------------------------------------------------------------- designations
def test_piece_from_text_reads_dn_length_angle_flanges():
    p = piece_from_text("6.1", "Collet à souder en PEHD avec MES DE 160 PN 10 à bride DN 150")
    assert (p.kind, p.de_mm, p.dn_mm, p.pn_bar, p.brides) == ("collet", 160, 150, 10.0, 1)
    p = piece_from_text("6.24", "Cone de réduction en fonte bridé DN200/150")
    assert (p.kind, p.dn_mm, p.dn2_mm) == ("cone", 200, 150)
    p = piece_from_text("6.2", "Coude 1/8 bridé en fonte DN 150")
    assert (p.kind, p.dn_mm, p.angle_deg) == ("coude", 150, 45.0)
    p = piece_from_text("4.10.3.1", "Manchette à une bride avec collorette, en fonte, L= 1 m DN 150 mm")
    assert (p.kind, p.brides, p.longueur_m, p.dn_mm) == ("manchette", 1, 1.0, 150)
    p = piece_from_text("6.30", "Té en A.G. DN 200/150/200 à brides")
    assert (p.kind, p.dn_mm, p.dn2_mm, p.materiau) == ("te", 200, 150, "acier galvanisé")
    p = piece_from_text("6.12", "Robinet vanne à flotteur bridé type compensé,DN 80")
    assert (p.kind, p.dn_mm) == ("robinet_flotteur", 80)
    p = piece_from_text("2.7", "Té en PEHD 200/200/200 PN 10 y compris MES")
    assert p.brides == 0  # welded PE piece
    # a pipe article that mentions its couplings is a pipe; works are not pieces
    assert piece_from_text("2.1", "Tuyaux en PEHD DE 160 mm PN16 y compris les manchons").kind == "tuyau"
    assert piece_from_text("3.19", "Essai de pression de service du réseau avec bouchons") is None


def test_composition_of_a_network_structure():
    text = ("Ouvrage de vidange directe clé en main sur conduite en PEHD DE 200 (1,50m*1,30m) : y compris "
            "fourniture, transport et pose des pièces spéciales (robinet vanne à passage direct DN 80, "
            "03 manchettes L=0,75m, 2*DN 200 et 1* DN 80 , joint de démontage DN 80, Té 200/80/200 , "
            "02 collets à souder à bride mobile DN 200 avec MES type long DE 200, 01 collets à souder à "
            "bride mobile DN 80 avec MES type long DE 90,... et toutes sujétions)")  # fmt: skip
    got = sorted((p.kind, p.dn_mm, p.quantite) for p in composition("4.11", text))
    assert got == sorted([("robinet_vanne", 80, 1), ("manchette", 200, 2), ("manchette", 80, 1),
                          ("joint_demontage", 80, 1), ("te", 200, 1), ("collet", 200, 2),
                          ("collet", 80, 1)])  # fmt: skip


def test_short_name_of_a_series():
    t = "SERIE 6 : FOURNITURE ,TRANSPORT ET POSE DES PIECES SPECIALES ET APPAREILLAGE D'UN RESERVOIR SUR PILIERS DE20 m"
    assert nom_court(t) == "Reservoir sur piliers de20 m"


# --------------------------------------------------------------------------- bordereau
def _bordereau(path: Path) -> Path:
    """Synthetic bordereau: layout « one row per article » (série 8) and « L'unité » rows (série 3)."""
    wb = Workbook()
    ws = wb.active
    ws.append(["Projet de test", None, None, None, "Prix unitaire", "Prix unitaire", "Prix Total", "Prix Total"])
    ws.append(["N° prix", "Désignation", "Unité", "Qté", "HTVA", "TTC", "HTVA", "TTC"])
    ws.append(["SERIE 8: FOURNITURE ,TRANSPORT ET POSE DES PIECES SPECIALES ET APPAREILLAGE DU RESERVOIR S/E DE 50 m3"])
    ws.append([None, "Arrivée DN 150"])
    ws.append(["8.1", "Collet à souder DE 160 avec bride mobile DN 150 et MES type long DE 160", "U", 1, 420, 499.8, 420, 499.8])
    ws.append(["8.2", "Coude 1/4 bridée en fonte, DN 150", "U", 2, 620, 737.8, 1240, 1475.6])
    ws.append(["8.3", "Robinet vanne à joint en élastomère et à passage direct en fonte, DN 150", "U", 1, 1500, 1785, 1500, 1785])
    ws.append(["8.4", "Joint de démontage en fonte auto buté, DN 150", "U", 1, 900, 1071, 900, 1071])
    ws.append(["8.5", "Cone de réduction en fonte, DN 150/80", "U", 1, 520, 618.8, 520, 618.8])
    ws.append(["8.6", "Limiteur de débit 4 l/s DN 80", "U", 1, 570, 678.3, 570, 678.3])
    ws.append([None, "Trop-plein DN 200 :"])
    ws.append(["8.7", "Manchette de passage mur à 1 bride en fonte avec collorette L = 0.5 m DN 200", "U", 1, 1000, 1190, 1000, 1190])
    ws.append([None, "Vidange DN 150 :"])
    ws.append(["8.8", "Robinet vanne à joint en élastomère et à passage direct en fonte, DN 150", "U", 1, 1500, 1785, 1500, 1785])
    ws.append(["8.9", "Manchette à deux brides en AG DN 200; L= 1,00m", "U", 1, 2300, 2737, 2300, 2737])
    ws.append([None, None, None, None, None, "Montant total H.T.V.A", 9950, 11840.5])
    ws.append(["SERIE 4 : CONSTRUCTION ET EQUIPEMENT DES OUVRAGES COURANTS"])
    ws.append(["4.18", "Ouvrage d'un réducteur de pression clé en main sur conduite en PEHD DE 90 (Rp1 Pression "
               "d'entrée : 9 bars ; Pression de sortie : 4bars) (3,00m*1,50m): y compris fourniture, transport et "
               "pose des pièces spéciales (Réducteur de pression DN 80 , 2 robinets vanne à passage direct DN 80, "
               "filtre DN 80 , 2 manchettes DN 80 , joint de démontage DN 80, 2 collets à souder avec MES type "
               "long DE 90,... et toutes sujétions).", "U", 2, 11500, 13685, 23000, 27370])
    ws.append([None, None, None, None, None, "Montant total H.T.V.A", 23000, 27370])
    wb.save(path)
    return path


def test_bordereau_reading_and_series_totals(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    s8 = n.ouvrage("serie-8")
    assert s8.type == "reservoir" and s8.total_ht_bordereau == 9950
    assert s8.donnees["somme_articles_ht"].value == pytest.approx(9950)
    roles = {ln.role: ln for ln in s8.lignes}
    assert set(roles) == {"arrivee", "trop_plein", "vidange"}
    assert roles["arrivee"].dn_mm == 150 and len(roles["arrivee"].pieces) == 6
    assert roles["arrivee"].donnees["Q_l_s"].value == 4.0  # read on the flow limiter (origin bordereau)
    s4 = n.ouvrage("serie-4")
    red = s4.lignes[0]
    assert (red.role, red.nombre, red.donnees["P_entree_bar"].value, red.donnees["P_sortie_bar"].value) == (
        "reducteur", 2, 9.0, 4.0)
    # round trip of the editable nomenclature
    p = write(n, tmp_path / "n.yaml")
    assert read(p) == n


def test_calculations_hand_values(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    s8 = n.ouvrage("serie-8")
    s8.donnees["PN_bar"] = Donnee(value=10, unit="bar", origin="owner", source="test")
    vid = next(ln for ln in s8.lignes if ln.role == "vidange")
    vid.donnees["S_m2"] = Donnee(value=34.63, unit="m2", origin="plan")
    vid.donnees["Hw_m"] = Donnee(value=2.99, unit="m", origin="plan")
    r = calculer_ouvrage(s8)
    st = _steps(r)
    # velocity DN 150, Q = 4 l/s: V = 4 * 0.004 / (pi * 0.15^2) = 0.2264 m/s
    assert st["arrivee_dn150.V_DN150"].value == pytest.approx(0.2264, rel=REL)
    # gate valve DN150: K = 8 * 0.015 = 0.12 ; dH = 0.12 * 0.2264^2 / 19.62 = 3.13e-4 m
    dh = [s for k, s in st.items() if k.startswith("arrivee_dn150.dH_8_3")][0]
    assert dh.value == pytest.approx(3.135e-4, rel=REL)
    # overflow DN 200 must pass 4 l/s: weir h = (0.004 / (1.84 pi 0.2))^(2/3) = 0.02288 m
    assert st["trop_plein_dn200.h_requis"].value == pytest.approx(0.02288, rel=REL)
    # drain DN150 (smallest DN of the line): t = 2 S (sqrt(Hw + h0) - sqrt(h0)) / (Cd A sqrt(2g))
    A = math.pi * 0.15**2 / 4
    t = 2 * 34.63 * (math.sqrt(2.99 + 0.5) - math.sqrt(0.5)) / (0.6 * A * math.sqrt(2 * 9.81))
    assert st["vidange_dn150.t"].value == pytest.approx(t, rel=REL) and t == pytest.approx(1712, rel=REL)
    # thrust of a 90 deg bend DN150 at PN10: F = 2 * 1000 kPa * 0.017671 * sin 45 = 24.99 kN
    f = [s for k, s in st.items() if k.startswith("arrivee_dn150.F_8_2")][0]
    assert f.value == pytest.approx(24.99, rel=REL)
    # flanges DN150 of the inlet: collet 1 + 2 bends x 2 + valve 2 + joint 2 + cone 1 = 10 -> 5 joints,
    # EN 1092-2 PN10 DN150 = 8 x M20 -> 40 bolts
    assert st["arrivee_dn150.joints_DN150"].value == 5
    assert st["arrivee_dn150.boulons_DN150"].value == 40
    # the drain line holds a DN 200 piece without a cone: continuity fails, a question is asked
    assert not st["vidange_dn150.DN_continuite"].check.ok
    assert any("DN 200" in q.question for q in r.questions)
    # bordereau arithmetic: the series sum equals the printed total
    assert st["total_serie"].check.ok


def test_reducer_and_network_structures(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    r = calculer_ouvrage(n.ouvrage("serie-4"))
    st = _steps(r)
    k = next(k for k in st if k.endswith(".ratio"))
    assert st[k].value == pytest.approx(2.25, rel=REL)
    ps = next(s for s in st.values() if s.id.endswith("check_Ps"))
    assert ps.check.lhs == pytest.approx(400 / 9.81, rel=REL) and ps.check.ok  # 40.8 m >= 10 m
    assert any("cavitation" in q.question for q in r.questions)
    # nomenclature counts multiply by the number of structures (2)
    rows = {(row[0], row[1]): row[3] for row in r.nomenclature}
    assert rows[("Robinet-vanne", 80)] == 4 and rows[("Réducteur de pression", 80)] == 2


def test_missing_values_become_questions_not_defaults():
    o = Ouvrage(id="x", nom="Réservoir test", type="reservoir",
                lignes=[Ligne(id="depart", role="depart", titre="Départ",
                              pieces=[piece_from_text("1", "Robinet vanne DN 150")])])  # fmt: skip
    r = calculer_ouvrage(o)
    assert not any(s.id.endswith("V_DN150") for s in r.steps)  # no flow -> no velocity
    assert any(q.sujet == "Q" for q in r.questions)


def test_outputs_note_excel_questions(tmp_path):
    n = lire_bordereau(_bordereau(tmp_path / "bp.xlsx"))
    files = ecrire(n, calculer(n), tmp_path / "out")
    for k in ("excel", "questions", "results", "trace", "note", "json"):
        assert files[k].is_file()
    note = json.loads(files["json"].read_text(encoding="utf-8"))
    assert note["unclassified"] == []
    assert "Questions pour le propriétaire" in files["questions"].read_text(encoding="utf-8")


def test_cli(tmp_path, capsys):
    from hydra_etudes.__main__ import main

    bp = _bordereau(tmp_path / "bp.xlsx")
    assert main(["equipement", "lire", str(bp), "-o", str(tmp_path / "n.yaml")]) == 0
    assert main(["equipement", "calculer", str(tmp_path / "n.yaml"), "-o", str(tmp_path / "o")]) == 0
    assert "Série" in capsys.readouterr().out


@pytest.mark.skipif(not REAL.is_dir(), reason="private real bordereaux absent (data/real/equipement)")
def test_real_bordereaux_series_sums_equal_printed_totals():
    files = sorted(p for p in REAL.iterdir() if p.suffix.lower() in (".xlsx", ".xls"))
    assert files
    for f in files:
        n = lire_bordereau(f)
        for o in n.ouvrages:
            if o.total_ht_bordereau is not None:
                assert o.donnees["somme_articles_ht"].value == pytest.approx(o.total_ht_bordereau, abs=0.01), (f.name, o.serie)
