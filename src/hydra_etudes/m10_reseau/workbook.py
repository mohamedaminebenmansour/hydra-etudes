"""Excel workbook of the pipe study (spec_M10 §8.2): values of the study, derived columns and
verdicts as Excel formulas. The notice is written beside every table and in the page header."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes import criteria
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.bundle import (
    NetworkBundle,
    criteria_rows,
    equipment_rows,
    failures,
    import_flags,
    input_rows,
    number,
    verdict,
)
from hydra_etudes.report_xlsx import FormulaCol, new_workbook, write_table

RED = Font(bold=True, color="C00000")
RED_FILL = PatternFill("solid", fgColor="F8D7DA")
OK, KO = "VÉRIFIÉ", "NON VÉRIFIÉ"


def _table(
    b: NetworkBundle, wb: Workbook, name: str, headers: Sequence[str],
    rows: Sequence[Sequence[Any]], formulas: Sequence[FormulaCol] = (),
    widths: Sequence[float] | None = None, decimals: int | None = 2,
) -> Worksheet:  # fmt: skip
    """write_table with the French notice, wrapped texts and a number format."""
    ws = wb.create_sheet(name)
    write_table(ws, headers, rows, formulas)
    n = len(headers) + len(formulas)
    ws.cell(1, n + 2, b.cfg["notice"]).font = RED
    ws.oddHeader.center.text = b.cfg["notice"]
    ws.oddFooter.center.text = f"{b.labels.plan} – {b.cfg['notice_en']}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    for c in ws[1][:n]:
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, w in enumerate(widths or (), start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2, max_col=n):
        for c in row:
            c.alignment = Alignment(wrap_text=isinstance(c.value, str), vertical="top")
            if decimals is not None and (isinstance(c.value, float) or c.data_type == "f"):
                c.number_format = f"0.{'0' * decimals}"
    return ws


def _sheet_name(prefix: str, sid: str, several: bool) -> str:
    return f"{prefix}_{sid}"[:31] if several else prefix


def _summary(b: NetworkBundle, wb: Workbook) -> None:
    st, res, q = b.study, b.study.results[0], b.study.quantities
    ws = wb.create_sheet("Synthèse")
    ws.append([b.cfg["notice"]])
    ws["A1"].font = Font(bold=True, color="C00000", size=14)
    ws.append([b.labels.title])
    ws["A2"].font = Font(bold=True, size=13)
    ws.append([f"{b.labels.plan} – de {b.labels.start} vers {b.labels.end} – {b.date}"])
    ws.append([])
    ws.append([verdict(b)])
    ws.cell(ws.max_row, 1).font = RED if b.failed else Font(bold=True)
    for text in failures(b):
        ws.append([text])
        ws.cell(ws.max_row, 1).fill = RED_FILL
    ws.append([])
    rows: list[tuple[str, Any, str, str]] = [
        ("Longueur du profil", st.geometry.total_length_m, "m", "en plan"),
        ("Nombre de points", st.geometry.n_points, "-", ""),
        *(
            (name, value, unit, f"{origin}{' – À CONFIRMER' if confirm else ''}")
            for name, value, unit, origin, confirm in input_rows(b)
        ),
        ("Vitesse", res.V_m_s, "m/s", ""),
        ("Perte de charge totale", res.dH_total_m, "m", f"formule retenue : {res.method}"),
        ("Pression statique maximale", res.P_stat_max_bar, "bar", f"point {res.P_stat_max_point}"),
        ("Pression dynamique minimale", res.P_dyn_min_m, "m", f"point {res.P_dyn_min_point}"),
        ("H0 minimal pour ce débit", max(r.H0_required_m for r in st.results), "m NGT",
         "pressions minimales"),
        ("H0 maximal", res.H0_allowed_m, "m NGT", "PN du tube"),
        *(
            ("Temps de fermeture minimal de la vanne", w.T_min_s if w.T_min_s is not None
             else "aucun ne suffit", "s", "Michaud, fermeture linéaire ; 0 = pas de minimum"
             + (f" ; {r.scenario.title}" if len(st.results) > 1 else ""))
            for r, w in zip(st.results, st.water_hammer, strict=True)
        ),
        ("Ventouses proposées", q.n_ventouses, "u", st.equipment.comparison_text),
        ("Vidanges proposées", q.n_vidanges, "u", ""),
        ("Montant total", q.total, q.currency, f"{q.price_label}. {q.excluded}"),
    ]  # fmt: skip
    ws.append(["Grandeur", "Valeur", "Unité", "Origine / remarque"])
    for c in ws[ws.max_row]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
    for row in rows:
        ws.append(row)
        ws.cell(ws.max_row, 2).number_format = "0.00" if isinstance(row[1], float) else "General"
        for k in (1, 4):
            ws.cell(ws.max_row, k).alignment = Alignment(wrap_text=True, vertical="top")
    for letter, w in zip("ABCD", (44, 16, 10, 80), strict=True):
        ws.column_dimensions[letter].width = w
    ws.oddHeader.center.text = b.cfg["notice"]
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _profile(b: NetworkBundle, wb: Workbook) -> None:
    """One sheet per scenario: survey, heads, pressures and water hammer envelope per point."""
    st, several = b.study, len(b.study.results) > 1
    crit = criteria.network_hydraulics(st.resolved.kind)
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    pts = st.profile.points
    for res, wh in zip(st.results, st.water_hammer, strict=True):
        static = res.points[0].P_stat_m + res.points[0].z_pipe_m
        name = _sheet_name("Paramètres", res.scenario.id, several)
        par = f"'{name}'!"
        ws = _table(
            b, wb, _sheet_name("Profil", res.scenario.id, several),
            ("Point", "PK [m]", "Altitude TN [m NGT]", "Altitude projet [m NGT]",
             "Profondeur [m]", "Axe du tube [m NGT]", "Cote piézométrique H [m NGT]",
             "Remarque du levé"),
            [(p.point, p.pk_m, p.tn_m, p.projet_m, p.depth_m, r.z_pipe_m, r.H_m, p.note)
             for p, r in zip(pts, res.points, strict=True)],
            [
                ("Distance partielle [m]", lambda r: f"=B{r}-B{r - 1}" if r > 2 else "=0"),
                ("P dynamique [m]", lambda r: f"=G{r}-F{r}"),
                ("P statique [m]", lambda r, q=par: f"={q}$B$2-F{r}"),
                ("P dynamique [bar]", lambda r, q=par: f"=J{r}*{q}$B$4/100"),
                ("P statique [bar]", lambda r, q=par: f"=K{r}*{q}$B$4/100"),
                ("P max, coup de bélier [m]", lambda r, q=par: f"=K{r}+{q}$B$3"),
                ("P min, coup de bélier [m]", lambda r, q=par: f"=J{r}-{q}$B$3"),
                ("Critères du tracé", lambda r, q=par: f"=IF(AND(J{r}>={q}$B$5,M{r}<={q}$B$6,"
                 f'O{r}>={q}$B$7,N{r}*{q}$B$4/100<={q}$B$8),"{OK}","{KO}")'),
            ],
            widths=(8, 10, 12, 12, 12, 12, 15, 42, 11, 12, 12, 12, 12, 13, 13, 16),
        )  # fmt: skip
        ws.freeze_panes = "C2"
        _table(
            b, wb, name, ("Paramètre", "Valeur", "Unité", "Origine"),
            [
                ("Hs, cote statique amont", static, "m NGT", res.scenario.note),
                ("dH, variation de charge du coup de bélier", wh.dH_m, "m",
                 f"fermeture en {wh.closure_time_s:g} s"),
                ("Poids volumique de l'eau", float(gamma), "kN/m3", "config/materials.yaml"),
                ("Pression dynamique minimale", crit["pressure_min_air_m"], "m",
                 "DEMO – à confirmer (point de livraison : voir Vérifications)"),
                ("Pression statique admissible", res.PN_limit_bar, "bar",
                 st.resolved.pipe.designation),
                ("Pression minimale admissible, coup de bélier", wh.cavitation_limit_m, "m",
                 "cavitation, marge DEMO – à confirmer"),
                ("Pression maximale admissible, coup de bélier",
                 next(c.limit_bar for c in wh.classes if c.adopted), "bar",
                 "k × PN, k DEMO – à confirmer"),
            ],
            widths=(46, 14, 10, 90), decimals=4,
        )  # fmt: skip


def _others(b: NetworkBundle, wb: Workbook) -> None:
    st = b.study
    _table(
        b, wb, "Pentes",
        ("N°", "Type", "Point début", "Point fin", "PK début [m]", "PK fin [m]",
         "Z début [m NGT]", "Z fin [m NGT]", "Remarque"),
        [(n, k.type, k.point_start, k.point_end, k.pk_start_m, k.pk_end_m, k.z_start_m, k.z_end_m,
          "pente inférieure au minimum : risque de poche d'air" if k.too_flat else "")
         for n, k in enumerate(st.slopes.blocks, 1)],
        [("L [m]", lambda r: f"=F{r}-E{r}"), ("P [m/m]", lambda r: f"=(H{r}-G{r})/J{r}")],
        widths=(6, 10, 9, 9, 12, 12, 12, 12, 48, 10, 10), decimals=3,
    )  # fmt: skip
    rows = []
    for e in equipment_rows(b):
        p = e["proposal"]
        rows.append((
            e["type"].capitalize(), e["status"], e["real_pk_m"], e["real_point"],
            p.pk_m if p else None, p.point if p else None, p.z_m if p else None,
            p.reason if p else "",
        ))  # fmt: skip
    rows += [
        (p.type.capitalize(), "non retenue", None, None, p.pk_m, p.point, p.z_m, p.reason)
        for p in st.equipment.discarded
    ]
    ws = _table(
        b, wb, "Équipements",
        ("Type", "Statut", "PK plan [m]", "Point plan", "PK calcul [m]", "Point calcul",
         "Z conduite [m NGT]", "Raison"),
        rows,
        [("Écart calcul - plan [m]", lambda r: f'=IF(OR(C{r}="",E{r}=""),"",E{r}-C{r})')],
        widths=(12, 24, 11, 9, 11, 9, 12, 70, 12),
    )  # fmt: skip
    ws.append([])
    ws.append([st.equipment.comparison_text])
    for s in b.structures:
        ws.append([f"Ouvrage du plan : {s.label}", None, s.pk_m])

    rows = []
    for w in st.water_hammer:
        for c in w.classes:
            rows.append((
                w.scenario_id, c.PN_bar, c.series, "oui" if c.adopted else "", c.Di_mm, c.V_m_s,
                c.celerity_m_s, c.T_critical_s, w.closure_time_s, c.dH_m, c.P_stat_max_bar,
                c.P_max_bar, c.limit_bar, c.P_dyn_min_m, c.P_min_m, w.cavitation_limit_m,
                w.T_min_s if c.adopted else None, OK if c.ok else KO,
            ))  # fmt: skip
    ws = _table(
        b, wb, "Coup de bélier",
        ("Scénario", "PN [bar]", "Série", "Tube de l'étude", "Di [mm]", "V [m/s]",
         "Célérité [m/s]", "2L/a [s]", "T fermeture [s]", "dH [m]", "P stat max [bar]",
         "P max [bar]", "k × PN [bar]", "P dyn min [m]", "P min [m]", "Limite cavitation [m]",
         "T fermeture minimal [s]", "Verdict (moteur)"),
        rows, [("P max / PN", lambda r: f"=L{r}/B{r}")], widths=(10,) * 17 + (16, 10),
    )  # fmt: skip
    ws.append([])
    for w in st.water_hammer:
        for t in (w.text, *w.remarks):
            ws.append([t])

    checks = b.trace.checks()
    ws = _table(
        b, wb, "Vérifications",
        ("Id", "Vérification", "Critère", "Valeur", "Limite", "Unité", "Verdict (moteur)", "Note"),
        [(s.id, s.title, s.check.criterion, s.check.lhs, s.check.rhs, s.check.unit,
          OK if s.check.ok else KO, s.note) for s in checks if s.check],
        widths=(34, 46, 30, 12, 12, 8, 16, 90), decimals=3,
    )  # fmt: skip
    for row in ws.iter_rows(min_row=2, max_col=8):
        if row[6].value == KO:
            for c in row:
                c.fill = RED_FILL
    last = len(checks) + 1
    ws.append([])
    ws.append(["Non vérifiées", f'=COUNTIF(G2:G{last},"{KO}")'])
    ws.append(["Total", f"=COUNTA(A2:A{last})"])

    q = st.quantities
    ws = _table(
        b, wb, "Quantités",
        ("Poste", "Unité", "Quantité", f"Prix unitaire [{q.currency}] – DEMO"),
        [(r.label, r.unit, r.quantity, r.unit_price) for r in q.rows],
        [(f"Montant [{q.currency}] – DEMO", lambda r: f"=C{r}*D{r}")], widths=(56, 8, 14, 18, 18),
    )  # fmt: skip
    last = len(q.rows) + 1
    ws.append([f"TOTAL ({q.price_label})", None, None, None, f"=SUM(E2:E{last})"])
    for c in ws[ws.max_row]:
        c.font, c.number_format = Font(bold=True), "0.00"
    ws.append([])
    for t in (f"{q.price_label}. {q.excluded}", *q.remarks):
        ws.append([t])

    _table(
        b, wb, "Hypothèses", ("Grandeur", "Valeur", "Unité", "Origine", "Statut"),
        [*input_rows(b),
         *((name, v, u, key, "DEMO – à confirmer") for name, v, u, key in criteria_rows(b))],
        widths=(52, 12, 8, 80, 20), decimals=None,
    )  # fmt: skip
    remarks = [
        *(("Profil", t) for t in import_flags(b)),
        *(("Profil", f"Point {p.point} (PK {number(p.pk_m, 'm')} m) : {p.note}")
          for p in b.flagged),
        *(("Données", t) for t in st.resolved.warnings if not t.startswith("Lecture du plan")),
        *(("Hydraulique", t) for r in st.results for t in (*r.remarks, r.proposal.text)),
        *(("Pentes", t) for t in (st.slopes.rule, *st.slopes.remarks) if t),
        *(("Équipements", t) for t in st.equipment.remarks),
    ]  # fmt: skip
    _table(b, wb, "Remarques", ("Sujet", "Remarque"), remarks, widths=(14, 150))


def build(b: NetworkBundle) -> Workbook:
    wb = new_workbook()
    _summary(b, wb)
    _profile(b, wb)
    _others(b, wb)
    if b.m14 is not None:  # « Profondeur et pente » (M14)
        from hydra_etudes.m14_profil import outputs as m14_outputs

        m14_outputs.add_sheet(b, wb)
    return wb


def write_xlsx(b: NetworkBundle, path: Path) -> None:
    build(b).save(path)
