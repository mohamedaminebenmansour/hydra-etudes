"""Attachements, décomptes and payment folders (docs/spec_paiement.md).

Hand values (marché « essai », TVA 19 %, retenue de garantie 10 % of the TTC, supplies 80 %,
RAS 1 %, retenue TVA 25 %, threshold 1000 DT):
  articles  1.1 béton m3  Q 100  PU 300 | 1.2 acier kg Q 5000 PU 4 | 2.1 tuyau ml Q 1000 PU 50
  M_HT = 100×300 + 5000×4 + 1000×50 = 100 000 ; M_TTC = 119 000
Attachement 1: béton by métré 2 × 5 × 4 × 0.5 = 20 m3, acier 1000 kg, tuyau 400 ml on site
  HT_t = 20×300 + 1000×4 = 10 000 ; HT_a = 400×50×0.80 = 16 000 ; HT = 26 000
  TVA = 4 940 ; TTC = 30 940 ; RG = 3 094 ; acompte = 27 846
  RAS = 278.46 ; RTVA = 27 846 / 1.19 × 0.19 × 0.25 = 23 400 × 0.0475 = 1 111.50
  net = 27 846 − 278.46 − 1 111.50 = 26 456.04
Attachement 2: béton + 30, acier + 500, tuyau 400 ml laid (no more supply on site)
  HT_t = 50×300 + 1500×4 + 400×50 = 41 000 ; TVA 7 790 ; TTC 48 790 ; RG 4 879
  N = 43 911 ; acompte = 43 911 − 27 846 = 16 065 ; RAS 160.65 ;
  RTVA = 16 065 / 1.19 × 0.19 × 0.25 = 13 500 × 0.0475 = 641.25 ; net = 15 263.10
  avancement = 41 000 / 100 000 = 41 %
Revision a = 0.15, ciment b 0.35 I0 100, acier b 0.50 I0 200; indices 110 / 210:
  K = 0.15 + 0.35 × 1.10 + 0.50 × 1.05 = 1.06 ; R1 = 0.06 × 10 000 = 600 ; HT = 26 600
Avance 10 % of 119 000 = 11 900, repaid from 10 % to 80 % of the marché: at 41 %,
  x = (0.41 − 0.10) / 0.70 = 0.442857 ; AV = 5 270.000
Penalties 1 ‰ / day of 119 000: 10 days = 1 190 ; 100 days = 11 900 capped at 5 % = 5 950
Steel métré HA12, 10 bars × 6 m: kg/m = 7850 × π × 0.012² / 4 = 0.887 82 ; q = 53.269 kg
"""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from hydra_etudes.paiement import calcul, classeur, service
from hydra_etudes.paiement.lettres import en_lettres, montant_en_lettres
from hydra_etudes.paiement.model import Attachement, LigneMetre, Marche
from hydra_etudes.paiement.store import MarcheStore
from hydra_etudes.paiement.verifier import verifier

REL = 0.01  # CLAUDE.md: 1 % tolerance on hand values; money is also checked to the millime


def marche(**kw) -> Marche:
    return Marche(
        id="essai", intitule="Marché d'essai", articles=[
            {"code": "1.1", "designation": "Béton armé", "unite": "m3", "qte_marche": 100, "pu_ht": 300},
            {"code": "1.2", "designation": "Acier HA", "unite": "kg", "qte_marche": 5000, "pu_ht": 4},
            {"code": "2.1", "designation": "Tuyau PEHD DE 110", "unite": "ml", "qte_marche": 1000,
             "pu_ht": 50, "nature": "fourniture"},
        ], **kw,
    )  # fmt: skip


def att1(**kw) -> Attachement:
    data = {
        "numero": 1, "quantites": {"1.2": 1000},
        "metres": [LigneMetre(article="1.1", libelle="radier", nombre=2, longueur=5, largeur=4,
                              hauteur=0.5)],
        "approvisionnements": {"2.1": 400},
    }  # fmt: skip
    return Attachement(**(data | kw))


def att2(**kw) -> Attachement:
    return Attachement(**({"numero": 2, "quantites": {"1.1": 30, "1.2": 500, "2.1": 400}} | kw))


# --------------------------------------------------------------------------- words
@pytest.mark.parametrize(
    ("n", "words"),
    [
        (1, "un"), (21, "vingt et un"), (71, "soixante et onze"), (80, "quatre-vingts"),
        (81, "quatre-vingt-un"), (99, "quatre-vingt-dix-neuf"), (200, "deux cents"),
        (280, "deux cent quatre-vingts"), (1000, "mille"), (80000, "quatre-vingt mille"),
        (200000, "deux cent mille"), (2_000_000, "deux millions"),
        (170880, "cent soixante-dix mille huit cent quatre-vingts"),
    ],
)  # fmt: skip
def test_en_lettres(n, words):
    assert en_lettres(n) == words


def test_montant_en_lettres():
    assert montant_en_lettres(170880.14) == (
        "cent soixante-dix mille huit cent quatre-vingts dinars et cent quarante millimes"
    )
    assert montant_en_lettres(1) == "un dinar"
    assert montant_en_lettres(0.001) == "zéro dinar et un millime"


# --------------------------------------------------------------------------- métré
def test_metre_acier_hand_value():
    line = LigneMetre(article="1.2", type="acier", nombre=10, longueur=6, diametre_mm=12)
    q, _, _ = calcul.ligne_metre(line)
    assert calcul.kg_par_m(12) == pytest.approx(0.88782, rel=REL)
    assert q == pytest.approx(53.269, rel=REL)


def test_metre_deduction_and_typed_mismatch():
    line = LigneMetre(article="1.1", nombre=1, longueur=2, largeur=1, signe=-1)
    assert calcul.ligne_metre(line)[0] == pytest.approx(-2.0)
    bad = att1(quantites={"1.1": 19, "1.2": 1000})
    with pytest.raises(ValueError, match="métré"):
        calcul.decomptes(marche(), [bad])


# --------------------------------------------------------------------------- décomptes
def test_decompte_1_and_2_hand_values():
    d1, d2 = calcul.decomptes(marche(), [att1(), att2()])
    m = d1.montants
    assert m["MARCHE.HT"] == 100000 and m["MARCHE.TTC"] == 119000
    assert m["HT.TRAVAUX"] == 10000 and m["HT.APPRO"] == 16000 and m["HT"] == 26000
    assert m["TVA"] == 4940 and m["TTC"] == 30940 and m["RG"] == 3094
    assert m["ACOMPTE"] == 27846 and m["RAS"] == 278.46 and m["RAS.TVA"] == 1111.5
    assert m["NET"] == 26456.04
    m = d2.montants
    assert m["HT.TRAVAUX"] == 41000 and m["HT.APPRO"] == 0 and m["TTC"] == 48790
    assert m["RG"] == 4879 and m["NET.CUMUL"] == 43911 and m["ANTERIEURS"] == 27846
    assert m["ACOMPTE"] == 16065 and m["RAS"] == 160.65 and m["RAS.TVA"] == 641.25
    assert m["NET"] == 15263.1 and m["AVANCEMENT"] == 41.0
    assert m["RECAP.PREC.TTC"] == 30940 and m["RECAP.MOIS.TTC"] == 17850
    assert d2.etat.lignes[0].precedente == 20 and d2.etat.lignes[0].cumul == 50
    assert d2.lettres == "seize mille soixante-cinq dinars"
    assert not d1.failed and not d2.failed


def test_every_step_is_traced_with_its_formula():
    d = calcul.decomptes(marche(), [att1()])[0]
    ids = {s.id for s in d.steps}
    for key in ("HT", "TVA", "TTC", "RG", "ACOMPTE", "RAS", "RAS.TVA", "NET"):
        assert f"PAI.D1.{key}" in ids
    s = next(s for s in d.steps if s.id == "PAI.D1.RAS.TVA")
    assert s.formula.startswith("RTVA") and "27846" in s.substituted and s.reference


def test_revision_of_prices():
    m = marche(revision={"active": True, "a": 0.15, "termes": [
        {"nom": "ciment", "b": 0.35, "i0": 100}, {"nom": "acier", "b": 0.5, "i0": 200}]})  # fmt: skip
    a = att1(decompte={"indices": {"ciment": 110, "acier": 210}})
    d = calcul.decomptes(m, [a])[0]
    k = next(s for s in d.steps if s.id == "PAI.D1.REVISION.K")
    assert k.value == pytest.approx(1.06, rel=1e-9)
    assert d.montants["REVISION.MOIS"] == 600 and d.montants["HT"] == 26600
    with pytest.raises(ValueError, match="indices"):
        calcul.decomptes(m, [att1()])


def test_avance_and_penalties():
    m = marche(parametres={"avance_pct": 10, "avance_debut_pct": 10, "avance_fin_pct": 80})
    d2 = calcul.decomptes(m, [att1(), att2(decompte={"jours_retard": 10})])[1]
    assert d2.montants["AVANCE"] == pytest.approx(5270.0, abs=0.001)
    assert d2.montants["PENALITES"] == 1190
    assert d2.montants["NET.CUMUL"] == pytest.approx(48790 - 4879 - 5270 - 1190, abs=0.001)
    d = calcul.decomptes(marche(), [att1(decompte={"jours_retard": 100})])[0]
    assert d.montants["PENALITES"] == 5950


def test_caution_definitif_and_threshold():
    d = calcul.decomptes(marche(parametres={"retenue_garantie_caution": True}), [att1()])[0]
    assert d.montants["RG"] == 0 and d.montants["ACOMPTE"] == 30940
    d1, d2 = calcul.decomptes(
        marche(), [att1(), att2(decompte={"type": "definitif", "liberer_retenue": True})]
    )
    assert d2.montants["RG"] == 0 and d2.montants["ACOMPTE"] == 48790 - 27846
    small = Marche(id="petit", articles=[{"code": "1", "designation": "x", "unite": "U",
                                          "qte_marche": 10, "pu_ht": 50}])  # fmt: skip
    d = calcul.decomptes(small, [Attachement(numero=1, quantites={"1": 10})])[0]
    assert d.montants["ACOMPTE"] == pytest.approx(535.5) and d.montants["RAS"] == 0
    assert d.montants["NET"] == d.montants["ACOMPTE"]


def test_checks_catch_overrun_and_avenant():
    over = Attachement(numero=1, quantites={"1.1": 150, "2.1": 1600})  # 125 000 > 120 000
    d = calcul.decomptes(marche(), [over])[0]
    failed = {s.id for s in d.failed}
    assert {"PAI.D1.QTE.1.1", "PAI.D1.QTE.2.1", "PAI.D1.MASSE"} <= failed
    note = next(s for s in d.failed if s.id == "PAI.D1.QTE.1.1").note
    assert "150 %" in note


def test_input_errors():
    with pytest.raises(KeyError, match="9.9"):
        calcul.decomptes(marche(), [Attachement(numero=1, quantites={"9.9": 1})])
    with pytest.raises(ValueError, match="premier attachement"):
        calcul.decomptes(marche(), [att1(), att2(precedent_impose={"1.1": 1})])
    with pytest.raises(ValueError, match="dans l'ordre"):
        calcul.decomptes(marche(), [att2()])
    with pytest.raises(ValueError, match="paramètre"):
        marche(parametres={"tva": 7})


# --------------------------------------------------------------------------- files
def test_store_round_trip_and_dossier(tmp_path):
    s = MarcheStore(tmp_path / "m")
    s.save_marche(marche())
    s.save_attachement(att1())
    e = service.enregistrer_attachement(s, att2())
    assert [d.montants["ACOMPTE"] for d in e.decomptes] == [27846, 16065]
    with pytest.raises(ValueError, match="dernier"):
        s.delete_attachement(1)
    z = service.dossier(s, 2, tmp_path / "out")
    names = zipfile.ZipFile(z).namelist()
    assert names[0] == "00_bordereau_d_envoi.xlsx"
    assert "01_decompte-02.xlsx" in names and "02_note-decompte-02.docx" in names
    assert "03_donnees/attachements/att-02.yaml" in names
    wb = load_workbook(io.BytesIO(zipfile.ZipFile(z).read("00_bordereau_d_envoi.xlsx")))
    rows = [r[1] for r in wb.active.iter_rows(min_row=5, values_only=True)]
    assert any("situation fiscale" in (r or "") for r in rows)


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice needed to evaluate formulas")
def test_workbook_formulas_equal_engine(tmp_path):
    m = marche(parametres={"avance_pct": 10, "avance_debut_pct": 10, "avance_fin_pct": 80})
    a = [att1(), att2(decompte={"jours_retard": 10})]
    d1, d2 = calcul.decomptes(m, a)
    f = classeur.ecrire(m, a[1], d2, tmp_path / "d2.xlsx", d1)
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir",
                    str(tmp_path / "r"), str(f)], check=True, capture_output=True, timeout=180)  # fmt: skip
    ws = load_workbook(tmp_path / "r" / "d2.xlsx", data_only=True)["Contrôle"]
    rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[4]]
    assert len(rows) == 11 and all(r[4] == "OK" for r in rows), rows


# --------------------------------------------------------------------------- import / check
def _real_like_workbook(path: Path, *, wrong_ttc_label: bool, typed_recap: bool) -> Path:
    """A workbook laid out like the real CRDA files: Attachement / Décompte / Recap sheets."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Attachement N°1"
    wd = wb.create_sheet("Décompte N°1")
    for sh in (ws, wd):
        sh["A7"] = "ATTACHEMENT N°1" if sh is ws else "Décompte provisoire N°1"
        sh.append([])
        sh["A9"], sh["B9"], sh["C9"], sh["D9"], sh["E9"] = (
            "Série",
            "Désignation",
            "Uté",
            "Qté\nMarché",
            "Quantité",
        )
        sh["E10"], sh["F10"], sh["G10"] = "Précédente ", "du mois", "cumuleé"
    wd["H9"], wd["I9"] = "PU (DT HT)", "PT (DT HT)"
    rows = [("Série 1", "Réservoir", None, None, None, None),
            ("1.1", "Béton armé", "m3", 100, 20, 300), ("1.2", "Acier HA", "kg", 5000, 1000, 4),
            ("2.1", "Tuyau PEHD DE 110", "ml", 1000, 320, 50)]  # fmt: skip
    r = 11
    for code, label, u, q, mois, pu in rows:
        for sh in (ws, wd):
            sh.cell(r, 1, code)
            sh.cell(r, 2, label)
            if u:
                sh.cell(r, 3, u)
                sh.cell(r, 4, q)
                sh.cell(r, 5, 0)
                sh.cell(r, 6, mois)
                sh.cell(r, 7, f"=E{r}+F{r}")
        if u:
            wd.cell(r, 8, pu)
            wd.cell(r, 9, f"=G{r}*H{r}")
        r += 1
    wd.cell(r + 1, 2, "Total général (DT HT)")
    wd.cell(r + 1, 9, f"=SUM(I11:I{r - 1})")
    wd.cell(r + 2, 2, "Montant TVA")
    wd.cell(r + 2, 9, f"=I{r + 1}*0.19")
    wd.cell(r + 3, 2, "Total général (DT HT)" if wrong_ttc_label else "Total général (DT TTC)")
    wd.cell(r + 3, 9, f"=I{r + 1}+I{r + 2}")
    rc = wb.create_sheet("Recap décompte N°1")
    rc["A6"], rc["D6"], rc["E6"], rc["F6"] = "Report des dépenses des mois antérieurs", 0, 0, 0
    rc["A11"] = "TOTAUX"
    rc["D11"] = 30940 if typed_recap else f"='Décompte N°1'!I{r + 3}"
    rc["E11"] = "=D11*0.1"
    rc["F11"] = "=D11-E11-0.001" if typed_recap else "=D11-E11"
    rc["A15"], rc["F15"] = "Montant de l'acompte à délivré ", "=F11"
    rc["A27"], rc["B27"] = "1% IRPP", "=F15*1%"
    rc["A28"], rc["B28"] = "25% TVA ", "=(F15/1.19)*0.19*0.25"
    rc["A31"], rc["B31"] = "Reste à payer", "=F15-B27-B28"
    wb.save(path)
    return path


def _recalc(path: Path, tmp: Path) -> Path:
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(tmp / "r"),
                    str(path)], check=True, capture_output=True, timeout=180)  # fmt: skip
    return tmp / "r" / path.name


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice needed to evaluate formulas")
def test_verifier_clean_and_flawed_workbooks(tmp_path):
    # 20×300 + 1000×4 + 320×50 = 26 000 HT -> TTC 30 940, acompte 27 846 (as attachement 1)
    clean = _recalc(_real_like_workbook(tmp_path / "clean.xlsx", wrong_ttc_label=False,
                                        typed_recap=False), tmp_path)  # fmt: skip
    r = verifier(clean)
    assert r.ok, (r.remarques, [e for e in r.ecarts if not e.ok])
    assert {e.poste for e in r.ecarts} >= {"Total TTC", "Récapitulatif : acompte", "Net à virer"}
    flawed = _recalc(_real_like_workbook(tmp_path / "flawed.xlsx", wrong_ttc_label=True,
                                         typed_recap=True), tmp_path)  # fmt: skip
    r = verifier(flawed)
    text = " ".join(r.remarques)
    assert "intitulée « Total général (DT HT) »" in text
    assert "saisi(s) à la main" in text and "D11" in text
    assert "-0.001" in text
    assert not r.ok


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice needed to evaluate formulas")
def test_import_then_studio_api(tmp_path):
    from fastapi.testclient import TestClient

    from hydra_etudes.api import create_app

    wbk = _recalc(_real_like_workbook(tmp_path / "m.xlsx", wrong_ttc_label=False,
                                      typed_recap=False), tmp_path)  # fmt: skip
    app = create_app(out_root=tmp_path / "out", projects_root=tmp_path / "p")
    c = TestClient(app, base_url="http://127.0.0.1")
    pid = c.post("/api/projets", json={"name": "Paiement"}).json()["id"]
    assert c.get(f"/api/projets/{pid}/paiement").json()["marche"] is None
    body = wbk.read_bytes()
    r = c.post(f"/api/projets/{pid}/paiement/importer?nom=m.xlsx&id=essai", content=body)
    assert r.status_code == 200, r.text
    st = r.json()
    assert len(st["marche"]["articles"]) == 3
    assert st["decomptes"][0]["montants"]["ACOMPTE"] == 27846
    r = c.post(f"/api/projets/{pid}/paiement/importer?nom=m.xlsx&id=essai", content=body)
    assert r.status_code == 422  # a marché exists: replace must be asked
    att = {"numero": 2, "quantites": {"1.1": 30, "1.2": 500, "2.1": 80}}
    st = c.post(f"/api/projets/{pid}/paiement/attachements", json=att).json()
    assert st["decomptes"][1]["montants"]["ACOMPTE"] == 16065
    bad = c.post(f"/api/projets/{pid}/paiement/attachements", json={"numero": 4})
    assert bad.status_code == 422 and "N°3" in bad.json()["detail"][0]
    out = c.post(f"/api/projets/{pid}/paiement/dossier/2").json()["path"]
    assert c.get(f"/api/projets/{pid}/sorties/{out}").status_code == 200
    v = c.post(f"/api/projets/{pid}/paiement/verifier?nom=m.xlsx", content=body).json()
    assert v["ok"] is True
    etat = c.get(f"/api/projets/{pid}/etat").json()
    assert etat["steps"]["paiements"]["count"] == "2"


def test_cli_calculer(tmp_path, capsys):
    from hydra_etudes.__main__ import main

    s = MarcheStore(tmp_path / "m")
    s.save_marche(marche())
    s.save_attachement(att1())
    assert main(["paiement", "calculer", str(s.folder)]) == 0
    out = capsys.readouterr().out
    assert "27 846.000" in out and "26 456.040" in out


# --------------------------------------------------------------------------- private data
REAL = Path(__file__).resolve().parents[1] / "data" / "real" / "guattar" / "decomptes"  # gitignored


@pytest.mark.skipif(not REAL.is_dir() or not shutil.which("soffice"),
                    reason="private Guattar décomptes (laptop only)")  # fmt: skip
def test_real_decomptes_1_and_2():
    """Private workbook: every printed amount of décomptes N°1 and N°2 equals the engine."""
    for f in REAL.glob("*.xls*"):
        r = verifier(f)
        compared = [e for e in r.ecarts if e.numero <= 2]
        assert compared and all(e.ok for e in compared), [e for e in compared if not e.ok]
