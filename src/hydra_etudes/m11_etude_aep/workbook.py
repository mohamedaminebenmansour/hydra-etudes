"""Excel annexes of an AEP study in the layout of the study (spec_M11 §3): « Calcul hydraulique »
(static and dynamic), « Comportement du réservoir », « Consommation mensuelle », the comparison
with the study and the checks. Values of the engine; control columns as Excel formulas. Sheet
names and headers: config etude_aep.yaml `outputs.workbook`."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes.m11_etude_aep.bundle import AepBundle, comparison_text, failures, verdict
from hydra_etudes.m11_etude_aep.compare import INCONSISTENT, OK
from hydra_etudes.report_xlsx import HEAD_FILL, HEAD_FONT, new_workbook

RED = Font(bold=True, color="C00000")
RED_FILL = PatternFill("solid", fgColor="F8D7DA")
GREEN_FILL = PatternFill("solid", fgColor="D4EDDA")
ORANGE_FILL = PatternFill("solid", fgColor="FFE5B4")
TITLE = Font(bold=True, size=12)


def _sheet(b: AepBundle, wb: Any, name: str, widths: Sequence[float]) -> Worksheet:
    ws = wb.create_sheet(name[:31])
    ws.append([b.cfg["notice"]])
    ws["A1"].font = Font(bold=True, color="C00000", size=12)
    ws.append([b.study.title])
    ws["A2"].font = TITLE
    ws.oddHeader.center.text = b.cfg["notice"]
    ws.oddFooter.center.text = f"{b.study.title} – {b.cfg['notice_en']}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def _title(ws: Worksheet, text: str) -> None:
    ws.append([])
    ws.append([text])
    ws.cell(ws.max_row, 1).font = TITLE


def _head(ws: Worksheet, headers: Sequence[str], units: Sequence[str] | None = None) -> int:
    """Header row (and units row); returns the row of the first data line."""
    ws.append(list(headers))
    for c in ws[ws.max_row]:
        c.font, c.fill = HEAD_FONT, HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    if units is not None:
        ws.append(list(units))
        for c in ws[ws.max_row]:
            c.font, c.alignment = Font(italic=True), Alignment(horizontal="center")
    return ws.max_row + 1


def _num(ws: Worksheet, row: int, decimals: int = 2) -> None:
    for c in ws[row]:
        if isinstance(c.value, float) or (isinstance(c.value, str) and c.value.startswith("=")):
            c.number_format = f"0.{'0' * decimals}"


# --------------------------------------------------------------------------- #
# Sheets
# --------------------------------------------------------------------------- #


def _summary(b: AepBundle, wb: Any) -> None:
    ws = _sheet(b, wb, b.cfg["workbook"]["sheets"]["summary"], (60, 18, 12, 60))
    ws.append([f"{b.cfg['note']['source_label']} : {b.study.source}"])
    ws.append([f"Date : {b.date}"])
    ws.append([])
    ws.append([verdict(b)])
    ws.cell(ws.max_row, 1).font = RED if b.failed else Font(bold=True)
    for text in failures(b):
        ws.append([text])
        ws.cell(ws.max_row, 1).fill = RED_FILL
    ws.append([])
    ws.append([f"Comparaison avec l'étude : {comparison_text(b)}"])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    _head(ws, ("Statut", "Nombre"))
    for status, n in b.comparison.counts.items():
        ws.append([status, n])
    for key, text in b.comparison.to_decide.items():
        ws.append([f"À DÉCIDER – {key}", None, None, text])
        ws.cell(ws.max_row, 1).fill = ORANGE_FILL
        ws.cell(ws.max_row, 4).alignment = Alignment(wrap_text=True, vertical="top")


def _hydraulic(b: AepBundle, wb: Any, case: str) -> None:
    net, wcfg = b.study.network, b.cfg["workbook"]
    res = net.cases[case]
    label = b.case_label.get(case, case)
    ws = _sheet(b, wb, wcfg["sheets"]["hydraulic"].format(case=label),
                (8, 8, 8, 11, 9, 8, 10, 10, 14, 12, 12, 8, 14))  # fmt: skip
    pipes = {p.id: p for p in net.input.pipes}
    variants = {lbl: v[case] for lbl, v in net.variants.items()}
    _title(ws, f"CALCUL HYDRAULIQUE – CAS {label.upper()} (Hazen-Williams, exposant "
               f"{net.hw.n:g} ; H réservoir {res.H0_m:.2f} m)")  # fmt: skip
    extra = ["PERTE [m]", "DE / PN", "", *(f"J exposant {v}" for v in variants)]
    first = _head(ws, [*wcfg["pipe_headers"], *extra],
                  [*wcfg["pipe_units"], "m", "", "", *("m/km" for _ in variants)])  # fmt: skip
    for k, (pid, r) in enumerate(res.pipes.items()):
        row = first + k
        p, cl = pipes[pid], net.classes[pid]
        ws.append([pid, r.upstream, r.downstream, p.length_m, p.diam_int_m * 1000.0, p.hw_c,
                   r.Q_m3_s * 1000.0, r.V_m_s, r.J_m_m * 1000.0, f"=I{row}*D{row}/1000",
                   f"DE{cl.de_mm} PN{cl.pn}", r.flag,
                   *(v.pipes[pid].J_m_m * 1000.0 for v in variants.values())])  # fmt: skip
        _num(ws, row)
        if r.flag:
            ws.cell(row, 12).font = RED
    _title(ws, "NOEUDS")
    first = _head(ws, [*wcfg["node_headers"], "CONTRÔLE PRESSION", "",
                       *(f"HGL exposant {v}" for v in variants), "HGL EPANET"],
                  [*wcfg["node_units"], "m", "", *("m" for _ in variants), "m"])  # fmt: skip
    dem = net.input.demands_l_s[case]
    chk = net.epanet.get(case)
    for k, (nid, n) in enumerate(res.nodes.items()):
        row = first + k
        ws.append([nid, dem.get(nid, 0.0), n.H_m - n.P_m, n.H_m, n.P_m, f"=D{row}-C{row}", None,
                   *(v.nodes[nid].H_m for v in variants.values()),
                   chk.heads_m.get(nid) if chk else None])  # fmt: skip
        _num(ws, row)
        ws.cell(row, 2).number_format = "0.000"


def _reservoir(b: AepBundle, wb: Any) -> None:
    r = b.study.reservoir
    ws = _sheet(b, wb, b.cfg["workbook"]["sheets"]["reservoir"],
                (10, 8, 16, 12, 12, 12, 12, 12, 16))  # fmt: skip
    for title, cases in (("horaires de pompage de l'étude", r.cases),
                         ("pompage proposé (mode automatique)", r.auto)):  # fmt: skip
        for c in cases:
            _title(ws, f"COMPORTEMENT DU RÉSERVOIR – {c.case} ({title})")
            ws.append(["Q jour [m3]", c.daily_m3, "Q pompe [m3/h]", c.q_m3_h, "V utile [m3]",
                       c.capacity_m3, "V initial [m3]", c.v_init_m3])  # fmt: skip
            prow = ws.max_row
            first = _head(ws, ("HEURE", "%", "CONSOMMATION", "POMPAGE", "VOLUME", "EXCÉDENT",
                               "DÉFICIT", "POINTE STEG", "CONTRÔLE VOLUME"),
                          ("h", "%", "m3", "m3", "m3", "m3", "m3", "", "m3"))  # fmt: skip
            for k, h in enumerate(c.rows):
                row = first + k
                prev = f"H{prow}" if k == 0 else f"E{row - 1}"
                ws.append([h.hour, h.pct, h.consumption_m3, h.pumping_m3, h.volume_m3,
                           h.excess_m3, h.deficit_m3, "oui" if h.peak else "",
                           f"=MIN($F${prow},MAX(0,{prev}+D{row}-C{row}))"])  # fmt: skip
                _num(ws, row)
            ws.append(["Pompage", ", ".join(c.windows), None, "V min [m3]", c.v_min_m3,
                       "jamais vide", "oui" if c.never_empty else "NON"])  # fmt: skip
            if not c.never_empty:
                ws.cell(ws.max_row, 7).font = RED


def _monthly(b: AepBundle, wb: Any) -> None:
    ws = _sheet(b, wb, b.cfg["workbook"]["sheets"]["monthly"], (14, 8, 8, 20, 18, 20, 20))
    days = {m["code"]: m["days"] for m in b.acfg["demand"]["months"]}
    for m in b.study.demand.monthly:
        base = "volume annuel de l'étude" if m.basis == "ETUDE" else "volume annuel calculé"
        _title(ws, f"CONSOMMATION MENSUELLE {m.year} ({base})")
        ws.append(["Volume annuel [m3]", m.annual_m3, None, "Débit de pompage [L/s]", m.q_l_s])
        prow = ws.max_row
        first = _head(ws, ("MOIS", "JOURS", "%", "VOLUME JOURNALIER", "HEURES DE POMPAGE",
                           "CONTRÔLE VOLUME", "CONTRÔLE HEURES"),
                      ("", "j", "%", "m3/j", "h/j", "m3/j", "h/j"))  # fmt: skip
        for k, r in enumerate(m.months):
            row = first + k
            ws.append([r.label, days.get(r.code, r.days), r.pct, r.daily_m3, r.pump_hours,
                       f"=$B${prow}*C{row}/100/B{row}", f"=D{row}/($E${prow}*3.6)"])  # fmt: skip
            _num(ws, row)


def _compare(b: AepBundle, wb: Any) -> None:
    ws = _sheet(b, wb, b.cfg["workbook"]["sheets"]["compare"],
                (26, 46, 34, 8, 16, 16, 12, 8, 16, 70))  # fmt: skip
    ws.append([comparison_text(b)])
    first = _head(ws, ("TABLEAU", "ÉLÉMENT", "ITEM", "NATURE", "CALCUL", "ÉTUDE", "ÉCART",
                       "UNITÉ", "STATUT", "REMARQUE"))  # fmt: skip

    def cell(x: Any) -> Any:
        if isinstance(x, bool):
            return "oui" if x else "non"
        return x

    for k, r in enumerate(b.comparison.rows):
        row = first + k
        diff = f"=E{row}-F{row}" if r.diff is not None else None
        ws.append([r.table, r.item, r.key, r.kind, cell(r.ours), cell(r.study), diff, r.unit,
                   r.status, r.note])  # fmt: skip
        fill = GREEN_FILL if r.status == OK else ORANGE_FILL if r.status in (
            INCONSISTENT, "À DÉCIDER", "APPROX") else RED_FILL  # fmt: skip
        ws.cell(row, 9).fill = fill
        for c in (5, 6, 7):
            if isinstance(ws.cell(row, c).value, float) or c == 7:
                ws.cell(row, c).number_format = "0.000"
    ws.auto_filter.ref = f"A{first - 1}:J{ws.max_row}"
    ws.freeze_panes = f"A{first}"


def _checks(b: AepBundle, wb: Any) -> None:
    ws = _sheet(b, wb, b.cfg["workbook"]["sheets"]["checks"], (40, 60, 14, 14, 10, 16))
    first = _head(ws, ("ID", "VÉRIFICATION", "VALEUR", "LIMITE", "UNITÉ", "VERDICT"))
    for k, s in enumerate(b.trace.checks()):
        c = s.check
        assert c is not None
        ws.append([s.id, s.title, c.lhs, c.rhs, c.unit, "VÉRIFIÉ" if c.ok else "NON VÉRIFIÉ"])
        if not c.ok:
            ws.cell(first + k, 6).font = RED
        _num(ws, first + k, 3)


def write_xlsx(b: AepBundle, path: Path) -> None:
    wb = new_workbook()
    _summary(b, wb)
    for case in b.study.network.cases:
        _hydraulic(b, wb, case)
    _reservoir(b, wb)
    _monthly(b, wb)
    _compare(b, wb)
    _checks(b, wb)
    wb.save(path)
