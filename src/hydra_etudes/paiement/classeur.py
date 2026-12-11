"""Excel workbook of a décompte, with live formulas (docs/spec_paiement.md §6).

Sheets: Attachement N, Métré (if any), Décompte N, Récapitulatif, Certificat, Contrôle (every key
amount of the Excel formulas next to the engine value, difference and verdict), Note de calcul
(every step). Amounts of the previous décompte are written as values (« report »), labelled.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from hydra_etudes.paiement.calcul import Decompte, ligne_metre, marche_ht
from hydra_etudes.paiement.model import Attachement, Marche, cfg

BOLD = Font(bold=True)
HEAD = PatternFill("solid", fgColor="DDE7F0")
THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY = "#,##0.000"
QTY = "#,##0.000"


def _header(ws: Any, marche: Marche, title: str) -> int:
    rows = [
        marche.maitre_ouvrage, marche.intitule,
        " – ".join(x for x in (marche.mode, marche.numero) if x),
        f"Marché approuvé le {marche.date_approbation}" if marche.date_approbation else "",
        f"Entreprise : {marche.entreprise}" if marche.entreprise else "",
    ]  # fmt: skip
    r = 1
    for text in rows:
        if text:
            ws.cell(r, 1, text)
            r += 1
    ws.cell(r + 1, 1, title).font = Font(bold=True, size=13)
    return r + 3


def _table_head(ws: Any, r: int, heads: list[str], widths: list[int]) -> None:
    for j, (h, w) in enumerate(zip(heads, widths, strict=True), start=1):
        c = ws.cell(r, j, h)
        c.font, c.fill, c.border = BOLD, HEAD, BOX
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(j)].width = w


def ecrire(marche: Marche, att: Attachement, d: Decompte, path: Path,
           precedent: Decompte | None = None) -> Path:  # fmt: skip
    p = marche.param
    words = cfg()["words"]
    wb = Workbook()
    n = d.numero
    an, dn = f"Attachement N°{n}", f"Décompte N°{n}"

    # ---------------------------------------------------------------- attachement
    ws = wb.active
    ws.title = an
    r0 = _header(ws, marche, f"ATTACHEMENT N°{n}" + (f" – {att.periode}" if att.periode else ""))
    _table_head(ws, r0, ["N°", "Désignation", "Unité", "Qté marché", "Précédente", "Du mois",
                         "Cumulée", "Approvisionné"], [10, 60, 7, 12, 12, 12, 12, 13])  # fmt: skip
    att_row: dict[str, int] = {}
    r = r0 + 1
    for ln in d.etat.lignes:
        ws.cell(r, 1, ln.code)
        ws.cell(r, 2, ln.designation).alignment = Alignment(wrap_text=True)
        ws.cell(r, 3, ln.unite)
        ws.cell(r, 4, ln.qte_marche)
        ws.cell(r, 5, ln.precedente)
        ws.cell(r, 6, ln.mois)
        ws.cell(r, 7, f"=E{r}+F{r}")
        ws.cell(r, 8, ln.appro)
        for j in range(4, 9):
            ws.cell(r, j).number_format = QTY
        att_row[ln.code] = r
        r += 1
    ws.freeze_panes = ws.cell(r0 + 1, 3)

    # ---------------------------------------------------------------- métré
    if att.metres:
        wm = wb.create_sheet("Métré")
        rm = _header(wm, marche, f"MÉTRÉ DE L'ATTACHEMENT N°{n}")
        _table_head(wm, rm, ["Article", "Libellé", "Signe", "Nombre", "Longueur", "Largeur",
                             "Hauteur", "Ø (mm)", "kg/m", "Quantité"],
                    [10, 40, 6, 9, 10, 10, 10, 8, 9, 12])  # fmt: skip
        rho = float(cfg()["acier"]["masse_volumique_kg_m3"])
        r = rm + 1
        for line in att.metres:
            wm.cell(r, 1, line.article)
            wm.cell(r, 2, line.libelle)
            wm.cell(r, 3, line.signe)
            wm.cell(r, 4, line.nombre)
            if line.type == "quantite":
                wm.cell(r, 10, ligne_metre(line)[0])
            elif line.type == "acier":
                wm.cell(r, 5, line.longueur)
                wm.cell(r, 8, line.diametre_mm)
                wm.cell(r, 9, f"={rho}*PI()*(H{r}/1000)^2/4")
                wm.cell(r, 10, f"=C{r}*D{r}*E{r}*I{r}")
            else:
                factors = [f"C{r}", f"D{r}"]
                for col, v in ((5, line.longueur), (6, line.largeur), (7, line.hauteur)):
                    if v is not None:
                        wm.cell(r, col, v)
                        factors.append(f"{get_column_letter(col)}{r}")
                wm.cell(r, 10, "=" + "*".join(factors))
            wm.cell(r, 10).number_format = QTY
            r += 1

    # ---------------------------------------------------------------- décompte
    wd = wb.create_sheet(dn)
    r0 = _header(wd, marche, f"{words['types'][d.type].upper()} N°{n}")
    _table_head(wd, r0, ["N°", "Désignation", "Unité", "Qté marché", "Précédente", "Du mois",
                         "Cumulée", "PU (DT HT)", "PT (DT HT)", "Approvisionné",
                         "Appro. (DT HT)", "Marché (DT HT)"],
                [10, 60, 7, 12, 12, 12, 12, 12, 15, 13, 14, 15])  # fmt: skip
    appro = float(p("appro_pct")) / 100.0
    r = r0 + 1
    first = r
    for ln in d.etat.lignes:
        ar = att_row[ln.code]
        wd.cell(r, 1, ln.code)
        wd.cell(r, 2, ln.designation).alignment = Alignment(wrap_text=True)
        wd.cell(r, 3, ln.unite)
        wd.cell(r, 4, ln.qte_marche)
        wd.cell(r, 5, f"='{an}'!E{ar}")
        wd.cell(r, 6, f"='{an}'!F{ar}")
        wd.cell(r, 7, f"=E{r}+F{r}")
        wd.cell(r, 8, ln.pu_ht)
        wd.cell(r, 9, f"=G{r}*H{r}")
        wd.cell(r, 10, f"='{an}'!H{ar}")
        wd.cell(r, 11, f"=J{r}*H{r}*{appro}")
        wd.cell(r, 12, f"=D{r}*H{r}")
        for j in range(4, 13):
            wd.cell(r, j).number_format = MONEY
        r += 1
    last = r - 1
    m = d.montants
    tva = float(p("tva_pct")) / 100.0
    tot: dict[str, str] = {}

    def total(label: str, key: str, formula: str, bold: bool = False) -> None:
        nonlocal r
        wd.cell(r, 2, label).font = Font(bold=bold)
        c = wd.cell(r, 9, formula)
        c.number_format, c.font = MONEY, Font(bold=bold)
        tot[key] = f"'{dn}'!I{r}"
        r += 1

    r += 1
    total("Travaux terminés (DT HT)", "HT.TRAVAUX", f"=ROUND(SUM(I{first}:I{last}),3)")
    total("Approvisionnements (DT HT)", "HT.APPRO", f"=ROUND(SUM(K{first}:K{last}),3)")
    total("Révision des prix cumulée (DT HT)", "REVISION.CUMUL", m["REVISION.CUMUL"])
    total("Total (DT HT)", "HT", f"=ROUND(I{r - 3}+I{r - 2}+I{r - 1},3)", True)
    total(f"TVA ({p('tva_pct'):g} %)", "TVA", f"=ROUND(I{r - 1}*{tva},3)")
    total("Total (DT TTC)", "TTC", f"=I{r - 2}+I{r - 1}", True)
    wd.cell(r - 4, 12, f"=ROUND(SUM(L{first}:L{last}),3)").number_format = MONEY
    wd.cell(r - 5, 12, "Montant du marché HT").font = BOLD
    wd.freeze_panes = wd.cell(r0 + 1, 3)

    # ---------------------------------------------------------------- récapitulatif
    wr = wb.create_sheet("Récapitulatif")
    rr = _header(wr, marche, f"RÉCAPITULATIF – {words['types'][d.type]} N°{n}")
    _table_head(wr, rr, ["", "Dépenses faites (TTC)", "Retenue de garantie", "Reste à payer"],
                [46, 20, 20, 20])  # fmt: skip
    pm = precedent.montants if precedent else {"TTC": 0.0, "RG": 0.0, "NET.CUMUL": 0.0}
    rg_pct = 0.0 if (p("retenue_garantie_caution") or att.decompte.liberer_retenue) else float(
        p("retenue_garantie_pct")) / 100.0  # fmt: skip
    base_col = "B" if p("retenue_garantie_base") == "ttc" else None
    R = rr + 1
    wr.cell(R, 1, f"Report des dépenses antérieures (décompte N°{n - 1})" if precedent
            else "Report des dépenses antérieures")  # fmt: skip
    wr.cell(R, 2, pm["TTC"])
    wr.cell(R, 3, pm["RG"])
    wr.cell(R, 4, pm["NET.CUMUL"])
    wr.cell(R + 1, 1, "Dépenses pour le mois")
    for col in "BCD":
        wr[f"{col}{R + 1}"] = f"={col}{R + 2}-{col}{R}"
    wr.cell(R + 2, 1, f"{words['lines']['travaux']} et {words['lines']['appro'][6:].lower()} "
            "(total)").font = BOLD  # fmt: skip
    wr[f"B{R + 2}"] = f"={tot['TTC']}"
    rg_base = f"B{R + 2}" if base_col else tot["HT"]
    wr[f"C{R + 2}"] = f"=ROUND({rg_base}*{rg_pct},3)"
    av, pen = m.get("AVANCE", 0.0), m.get("PENALITES", 0.0)
    wr.cell(R + 3, 1, "Remboursement de l'avance (cumul)")
    wr[f"D{R + 3}"] = av
    wr.cell(R + 4, 1, "Pénalités de retard (cumul)")
    wr[f"D{R + 4}"] = pen
    wr[f"D{R + 2}"] = f"=B{R + 2}-C{R + 2}-D{R + 3}-D{R + 4}"
    q = R + 6
    lines = [
        ("Acomptes antérieurs", m["ANTERIEURS"]),
        ("Montant de l'acompte à délivrer", f"=D{R + 2}-B{q}"),
        (words["ras"].format(pct=f"{p('ras_pct'):g}"),
         f"=IF(B{q + 1}>={p('seuil_retenues_dt')},ROUND(B{q + 1}*{float(p('ras_pct')) / 100},3),0)"),
        (words["ras_tva"].format(pct=f"{p('ras_tva_pct'):g}"),
         f"=IF(B{q + 1}>={p('seuil_retenues_dt')},ROUND(B{q + 1}*{tva}/(1+{tva})*"
         f"{float(p('ras_tva_pct')) / 100},3),0)"),
        (words["net"], f"=B{q + 1}-B{q + 2}-B{q + 3}"),
    ]  # fmt: skip
    for k, (label, v) in enumerate(lines):
        wr.cell(q + k, 1, label).font = BOLD if k in (1, 4) else Font()
        wr.cell(q + k, 2, v)
    for row in wr.iter_rows(min_row=R, max_row=q + 4, min_col=2, max_col=4):
        for c in row:
            c.number_format = MONEY
    keys = {"RG": f"Récapitulatif!C{R + 2}", "NET.CUMUL": f"Récapitulatif!D{R + 2}",
            "ACOMPTE": f"Récapitulatif!B{q + 1}", "RAS": f"Récapitulatif!B{q + 2}",
            "RAS.TVA": f"Récapitulatif!B{q + 3}", "NET": f"Récapitulatif!B{q + 4}"}  # fmt: skip
    tot.update(keys)

    # ---------------------------------------------------------------- certificat
    wc = wb.create_sheet("Certificat")
    rc = _header(wc, marche, words["certificat"])
    wc.column_dimensions["A"].width = 50
    wc.column_dimensions["B"].width = 22
    cert = [
        ("Montant du marché (DT TTC)", m["MARCHE.TTC"]),
        (f"Vu le {words['types'][d.type].lower()} N°{n} du {att.decompte.date or '…'}", None),
        ("Travaux exécutés et dépenses faites (DT TTC)", f"={tot['TTC']}"),
        ("Retenue de garantie", f"={tot['RG']}"),
        ("Sommes déjà payées", f"=Récapitulatif!B{q}"),
        ("Montant à payer", f"={tot['ACOMPTE']}"),
        ("Soit en toutes lettres", d.lettres),
        ("À déduire : " + lines[2][0], f"={tot['RAS']}"),
        ("À déduire : " + lines[3][0], f"={tot['RAS.TVA']}"),
        (words["net"], f"={tot['NET']}"),
    ]
    for k, (label, v) in enumerate(cert):
        wc.cell(rc + k, 1, label)
        if v is not None:
            c = wc.cell(rc + k, 2, v)
            c.number_format = MONEY
    wc.cell(rc + 5, 1).font = BOLD
    wc.cell(rc + 5, 2).font = BOLD

    # ---------------------------------------------------------------- contrôle
    wk = wb.create_sheet("Contrôle")
    _table_head(wk, 1, ["Montant", "Excel (formules)", "Hydra (moteur)", "Écart", "Verdict"],
                [40, 18, 18, 12, 10])  # fmt: skip
    k = 2
    names = {"HT.TRAVAUX": "Travaux terminés HT", "HT.APPRO": "Approvisionnements HT",
             "HT": "Total HT", "TVA": "TVA", "TTC": "Total TTC", "RG": "Retenue de garantie",
             "NET.CUMUL": "Reste à payer (cumul)", "ACOMPTE": "Acompte", "RAS": "Retenue à la source",
             "RAS.TVA": "Retenue sur TVA", "NET": "Net à virer"}  # fmt: skip
    for key, label in names.items():
        wk.cell(k, 1, label)
        wk.cell(k, 2, f"={tot[key]}").number_format = MONEY
        wk.cell(k, 3, m[key]).number_format = MONEY
        wk.cell(k, 4, f"=ROUND(B{k}-C{k},3)").number_format = MONEY
        wk.cell(k, 5, f'=IF(ABS(D{k})<0.0005,"OK","ÉCART")')
        k += 1
    wk.cell(k + 1, 1, f"Montant du marché HT (bordereau) : {marche_ht(marche):.3f} DT")

    # ---------------------------------------------------------------- note
    wn = wb.create_sheet("Note de calcul")
    _table_head(wn, 1, ["Étape", "Titre", "Formule", "Application", "Valeur", "Unité",
                        "Référence", "Vérification"], [22, 40, 34, 50, 16, 7, 30, 12])  # fmt: skip
    for i, s in enumerate(d.steps, start=2):
        verdict = "" if s.check is None else ("OK" if s.check.ok else "NON")
        for j, v in enumerate([s.id, s.title, s.formula, s.substituted, s.value, s.unit,
                               s.reference, verdict], start=1):  # fmt: skip
            wn.cell(i, j, v)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
