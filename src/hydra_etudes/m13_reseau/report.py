"""Note APD (docx) and Excel annexes of a network drawn on the map (spec_M13 §8, step R8).

Reuses the writers of the M11 study and the M10 pipe study: docx tables / paragraphs / steps
(m10_reseau.note), header and footer of the M9 note, chapters by step prefix and annex tables of
repeated steps (m11_etude_aep.note), sheet helpers and the « Calcul hydraulique » layout of the
Chaâmba study (m11_etude_aep.workbook, config/etude_aep.yaml outputs.workbook). Texts in French;
labels in config/reseau_carte_outputs.yaml. No engineering here: values of the chain only.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes import m9_report as m9
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.bundle import number, substituted
from hydra_etudes.m10_reseau.note import ORANGE, _bullets, _para, _step, annex_groups, table
from hydra_etudes.m11_etude_aep.note import chapter_of
from hydra_etudes.m11_etude_aep.workbook import RED, RED_FILL, TITLE, _head, _num, _title
from hydra_etudes.m13_reseau import calc, topology
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.outputs import Chain, section_changes, summary
from hydra_etudes.report_xlsx import new_workbook
from hydra_etudes.trace import CalcStep, pretty_ops

SEVERITY_FR = {"failure": "BLOQUANT", "warning": "à vérifier", "info": "information"}


# --------------------------------------------------------------------------- #
# Shared texts
# --------------------------------------------------------------------------- #


def verdict(ch: Chain) -> str:
    tr = ch.trace
    bad = tr.failed_checks()
    if not bad:
        return f"Toutes les vérifications sont satisfaites ({len(tr.checks())})."
    return (f"{len(bad)} vérification(s) non satisfaite(s) sur {len(tr.checks())} : ce sont des "
            "résultats, listés ci-dessous.")  # fmt: skip


def demo_rows(ch: Chain) -> list[tuple[str, str, str, str]]:
    """(object, field, value, note) of every DEMO value of the project, then the DEMO rules of
    the project (copy of config/network_design.yaml `design`)."""
    p = ch.project
    rows: list[tuple[str, str, str, str]] = []
    for n in p.nodes.values():
        for k, sv in n.props.items():
            if sv.source == "demo":
                rows.append((f"Nœud {n.name}", k, f"{sv.value} {sv.unit}", sv.note))
    for x in p.pipes.values():
        for k in m.PIPE_UNITS:
            sv = getattr(x, k)
            if sv is not None and sv.source == "demo":
                rows.append((f"Conduite {x.name}", k, f"{sv.value} {sv.unit}", sv.note))
        for i, v in enumerate(x.vertices):
            if v.z is not None and v.z.source == "demo":
                rows.append((f"Conduite {x.name}", f"sommet {i} z", f"{v.z.value} m", v.z.note))
    for z in p.zones.values():
        for k in ("population", "demand_m3_s"):
            sv = getattr(z, k)
            if sv is not None and sv.source == "demo":
                rows.append((f"Zone {z.name}", k, f"{sv.value} {sv.unit}", sv.note))
    for k, v in p.rules.items():
        rows.append(("Règles du projet", k, f"{v}", "config/network_design.yaml design (DEMO)"))
    return rows


def _choices(ch: Chain) -> list[CalcStep]:
    """Automatic design choices (M13.DESIGN steps of M13 itself, not the M10 per-pipe ones)."""
    return [s for s in ch.trace.steps if s.id.startswith("M13.DESIGN.") and ".M10." not in s.id]


def _money(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _reason(s: CalcStep) -> str:
    if s.note:
        return s.note
    if s.check is not None:
        return "VÉRIFIÉ" if s.ok else "NON VÉRIFIÉ"
    return "-"


def _case_lines(res: calc.CalcResult | None) -> list[str]:
    if res is None:
        return ["Calcul non effectué."]
    out = []
    for r in res.cases.values():
        out.append(calc.summary(r) if r.valid else
                   f"{r.title} : SIMULATION EN ÉCHEC ({r.invalid_reason}) – aucun résultat n'est "
                   "donné pour ce cas")  # fmt: skip
    return out


def _alerts(res: calc.CalcResult | None) -> list[str]:
    return [f"{case} : {a.message}" for case, a in calc.iter_alerts(res)] if res else []


# --------------------------------------------------------------------------- #
# Note APD
# --------------------------------------------------------------------------- #


def _cover(doc: DocxDocument, ch: Chain, date: str) -> None:
    cfg, ncfg = ch.cfg, ch.cfg["note"]

    def centred(text: str, size: float, **kw: Any) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.bold, r.font.size = kw.get("bold"), Pt(size)
        if "color" in kw:
            r.font.color.rgb = kw["color"]

    for _ in range(3):
        doc.add_paragraph()
    centred(ncfg["title"], 28, bold=True)
    centred(ncfg["subtitle"], 16)
    centred(ch.loaded.name, 14)
    doc.add_paragraph()
    crs = f"EPSG:{ch.loaded.crs_epsg}" if ch.loaded.crs_epsg else "coordonnées locales"
    table(doc, ("Rubrique", ""), [
        ("Date", date), ("Fichier lu", ch.source.name), ("Système de coordonnées", crs),
        ("Établi par", "hydra-etudes (calcul automatique)"), ("Vérifié par", "[non vérifié]"),
    ], (5.0, 12.0), size_pt=10)  # fmt: skip
    centred(cfg["notice"], 14, bold=True, color=m9.RED)
    centred(cfg["notice_en"], 11, color=m9.RED)
    doc.add_page_break()


def _summary(doc: DocxDocument, ch: Chain) -> None:
    s = summary(ch)
    doc.add_heading("Résumé", level=1)
    if ch.stopped:
        _para(doc, f"{ch.cfg['note']['stopped_title']} : {ch.stopped}", bold=True, color=m9.RED)
    _para(doc, verdict(ch), bold=True, color=m9.RED if s["failed"] else m9.GREEN)
    _bullets(doc, [f"{i} : {ch.trace.get(i).title}" for i in s["failed"]], m9.RED)
    rows = [("Nœuds", str(s["n_nodes"])), ("Conduites", str(s["n_pipes"])),
            ("Longueur totale", f"{s['length_m']:.1f} m"),
            ("Contrôles topologiques", ", ".join(f"{SEVERITY_FR[k]} {v}"
                                                 for k, v in s["topology"].items()) or "aucun")]
    if ch.result is not None:
        pk, st = s["peak_pressure_m"], s["static_pressure_m"]
        rows += [
            ("Pression de pointe min / max", "invalide" if pk is None else
             f"{pk[0]:.2f} / {pk[1]:.2f} m"),
            ("Pression statique min / max", "invalide" if st is None else
             f"{st[0]:.2f} / {st[1]:.2f} m"),
            ("DE dessinés", ", ".join(f"{k} x {v}" for k, v in s["de_before"].items())),
            ("DE dimensionnés", ", ".join(f"{k} x {v}" for k, v in s["de_after"].items())),
            ("Conduites agrandies / réduites", f"{s['n_upsized']} / {s['n_downsized']}"),
            ("PN retenus", ", ".join(f"{k} x {v}" for k, v in s["pn_after"].items())),
            ("Ventouses / vidanges proposées", f"{s['ventouses']} / {s['vidanges']}"),
            ("Protections proposées", ", ".join(f"{k} x {v}" for k, v in s["protections"].items())
             or "aucune"),
            ("Montant DEMO", f"{_money(s['cost'])} {s['currency']} ({s['price_label']})"),
        ]  # fmt: skip
    table(doc, ("Grandeur", "Valeur"), rows, (7.0, 10.0))
    _para(doc, "Les valeurs DEMO (cotes du village synthétique, demandes ponctuelles, règles de "
          "dimensionnement, prix) sont à confirmer par l'ingénieur avant toute conclusion ; la "
          "liste complète est au chapitre « Valeurs DEMO ».", color=ORANGE)  # fmt: skip


def _data(doc: DocxDocument, ch: Chain) -> None:
    s = summary(ch)
    table(doc, ("Type de nœud", "Nombre"), list(s["nodes_by_kind"].items()), (8.0, 4.0))
    if ch.import_warnings:
        _para(doc, "Remarques de l'import :", bold=True, color=ORANGE)
        _bullets(doc, ch.import_warnings, ORANGE)
    _para(doc, "Cotes : valeurs du projet (levé, saisie ou DEMO) ; aucune donnée n'est téléchargée "
          "par la commande (pas de MNT).")  # fmt: skip


def _topology(doc: DocxDocument, ch: Chain) -> None:
    f = sorted(ch.findings, key=lambda x: topology.SEVERITY_ORDER.get(x.severity, 9))
    if not f:
        _para(doc, "Aucune anomalie de topologie.")
        return
    table(doc, ("Gravité", "Code", "Message", "Correction proposée"),
          [(SEVERITY_FR.get(x.severity, x.severity), x.code, x.message, x.fix) for x in f],
          (2.2, 3.0, 6.6, 5.2), size_pt=7.5,
          red=[i for i, x in enumerate(f) if x.severity == "failure"])  # fmt: skip


def _demand(doc: DocxDocument, ch: Chain) -> None:
    rows = []
    for n in ch.project.nodes.values():
        d = n.props.get("demand_m3_s")
        if d is not None and float(d.value):  # type: ignore[arg-type]
            rows.append((n.name, n.kind, f"{1000 * float(d.value):.3f}", d.source, d.note))  # type: ignore[arg-type]
    if rows:
        table(doc, ("Nœud", "Type", "Demande [L/s]", "Source", "Origine"), rows,
              (2.0, 2.4, 2.4, 2.0, 8.2), size_pt=7.5)  # fmt: skip
        total = sum(float(r[2]) for r in rows)
        _para(doc, f"Demande totale de pointe (avant coefficient de cas) : {total:.3f} L/s")


def _before(doc: DocxDocument, ch: Chain) -> None:
    _para(doc, "Réseau tel que dessiné (sections saisies) :", bold=True)
    _bullets(doc, _case_lines(ch.before))


def _design(doc: DocxDocument, ch: Chain) -> None:
    r = ch.result
    if r is None:
        _para(doc, "Dimensionnement non effectué.", color=m9.RED, bold=True)
        return
    rows = section_changes(ch)
    pipes = {x.pipe_id: x for x in r.pipes.values()}
    table(doc, ("Conduite", "DE avant", "DE après", "PN avant", "PN après", "Q [L/s]", "V [m/s]",
                "Choix du diamètre", "Choix du PN"),
          [(x["pipe"], f"{x['de_before']:g}", f"{x['de_after']:g}", f"{x['pn_before']:g}",
            f"{x['pn_after']:g}", f"{1000 * pipes[x['id']].Q_m3_s:.2f}",
            f"{pipes[x['id']].V_m_s:.2f}", pipes[x["id"]].economic_reason,
            pipes[x["id"]].pn_reason) for x in rows],
          (1.3, 1.1, 1.1, 1.1, 1.1, 1.2, 1.1, 5.0, 4.0), size_pt=6.5)  # fmt: skip
    dd = r.diameters
    _para(doc, f"Boucle EPANET : {dd.n_iterations} passe(s), "
          f"{'convergée' if dd.converged else 'NON convergée'} ; pressions minimales "
          f"{'atteintes' if dd.pressures_ok else 'NON atteintes'}.")  # fmt: skip
    if dd.upsizing:
        _para(doc, "Agrandissements pour la pression minimale :", bold=True)
        table(doc, ("Passe", "Conduite", "DE avant", "DE après", "Nœud", "Raison"),
              [(u.pass_no, u.pipe, f"{u.de_before_mm:g}", f"{u.de_after_mm:g}", u.node, u.reason)
               for u in dd.upsizing], (1.2, 1.6, 1.4, 1.4, 1.6, 9.8), size_pt=7)  # fmt: skip
    _bullets(doc, r.messages)
    if r.protections:
        _para(doc, "Protections proposées (brise-charge, réducteurs) :", bold=True)
        table(doc, ("Type", "Conduite", "PK [m]", "x", "y", "Cote / consigne [m]", "Texte"),
              [(x.kind, x.pipe, f"{x.pk_m:.1f}", f"{x.x:.1f}", f"{x.y:.1f}", f"{x.level_m:.2f}",
                x.text) for x in r.protections],
              (2.0, 1.4, 1.3, 2.2, 2.2, 2.0, 5.9), size_pt=7)  # fmt: skip
    o = r.optimisation
    if o is not None:
        _para(doc, f"Option à coût optimal (montrée, non adoptée) : {o.n_evaluated} options "
              f"évaluées, {o.n_compliant} conformes ; coût du dimensionnement "
              f"{_money(o.design_cost)} {o.currency}", bold=True)  # fmt: skip
        table(doc, ("Rang", "Option", "Coût DEMO", "Marge min [m]", "Pareto"),
              [(x.rank, x.label, _money(x.cost), f"{x.min_margin_m:.2f}",
                "oui" if x.pareto else "") for x in o.options],
              (1.2, 9.0, 2.6, 2.2, 2.0), size_pt=7)  # fmt: skip
    _para(doc, "Chaque choix automatique et sa raison (étapes M13.DESIGN) :", bold=True)
    choices = _choices(ch)
    table(doc, ("Id", "Choix", "Raison"),
          [(s.id, s.title, _reason(s)) for s in choices], (4.4, 6.6, 6.0), size_pt=6.5,
          red=[i for i, s in enumerate(choices) if s.check is not None and not s.ok])  # fmt: skip


def _profiles(doc: DocxDocument, ch: Chain) -> None:
    r = ch.result
    if r is None:
        return
    rows = sorted(r.pipes.values(), key=lambda x: topology.natural_key(x.pipe))
    table(doc, ("Conduite", "Profil", "P stat max [m]", "Ventouses", "Vidanges", "Refoulement",
                "Coup de bélier / remarques"),
          [(x.pipe, x.profile_source, "-" if x.P_stat_max_m is None else f"{x.P_stat_max_m:.2f}",
            x.n_ventouses, x.n_vidanges, "oui" if x.rising_main else "",
            " ; ".join([t for t in (x.water_hammer, *x.remarks) if t])) for x in rows],
          (1.4, 3.4, 1.6, 1.4, 1.4, 1.6, 6.2), size_pt=6.5)  # fmt: skip
    _para(doc, "Dessins des profils : un fichier par conduite (profils/<conduite>.dxf, dessin M10). "
          "Le calcul M10 du dessin suit ses propres réglages (Colebrook) : les vérifications "
          "retenues sont celles de la trace (M13.DESIGN.<conduite>.M10, Hazen-Williams).")  # fmt: skip


def _final(doc: DocxDocument, ch: Chain) -> None:
    _bullets(doc, _case_lines(ch.final))
    peak = ch.final.cases.get("peak") if ch.final else None
    static = ch.final.cases.get("static") if ch.final else None
    if peak is not None and peak.valid and static is not None and static.valid:
        names = [n for n, r in peak.nodes.items() if r.id is not None]
        table(doc, ("Nœud", "Type", "Charge pointe [m]", "Pression pointe [m]",
                    "Pression statique [m]"),
              [(n, peak.nodes[n].kind, f"{peak.nodes[n].head_m:.2f}",
                f"{peak.nodes[n].pressure_m:.2f}",
                f"{static.nodes[n].pressure_m:.2f}" if n in static.nodes else "-")
               for n in names], (2.4, 2.6, 3.6, 4.0, 4.4), size_pt=7)  # fmt: skip
    alerts = _alerts(ch.final)
    if alerts:
        _para(doc, "Avertissements du calcul :", bold=True, color=ORANGE)
        _bullets(doc, alerts, ORANGE)


def _quantities(doc: DocxDocument, ch: Chain) -> None:
    r = ch.result
    if r is None:
        return
    _para(doc, f"Tous les montants : {r.price_label}. Ce n'est pas un devis.", bold=True,
          color=ORANGE)  # fmt: skip
    for q in r.quantities:
        table(doc, ("Poste", "Quantité", "Prix unitaire", f"Montant [{r.currency}]"),
              [(x.label, f"{x.quantity:.2f} {x.unit}", f"{x.unit_price:.2f}", f"{x.amount:.0f}")
               for x in q.rows], (8.0, 3.0, 3.0, 3.0), size_pt=7.5)  # fmt: skip
    _para(doc, f"Montant total DEMO : {_money(r.total_cost)} {r.currency}",
          bold=True)  # fmt: skip


def _demo(doc: DocxDocument, ch: Chain) -> None:
    rows = demo_rows(ch)
    table(doc, ("Objet", "Donnée", "Valeur", "Note"), rows, (3.4, 3.4, 3.4, 6.8), size_pt=7)


CHAPTERS = (
    ("Données du projet", _data), ("Contrôles topologiques", _topology),
    ("Demandes", _demand), ("Calcul avant dimensionnement", _before),
    ("Dimensionnement automatique", _design), ("Profils, équipements et coup de bélier (M10)",
                                               _profiles),
    ("Calcul du réseau dimensionné", _final), ("Quantités et coût DEMO", _quantities),
    ("Valeurs DEMO", _demo),
)  # fmt: skip


def build(ch: Chain, date: str, files: Sequence[str] = ()) -> DocxDocument:
    cfg, ncfg = ch.cfg, ch.cfg["note"]
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.title = f"{ncfg['subtitle']} – {ch.loaded.name} – {cfg['watermark']}"
    doc.core_properties.author = "hydra-etudes"
    m9._header_footer(doc, cfg["watermark"], cfg["notice"], ch.loaded.name)
    _cover(doc, ch, date)
    _summary(doc, ch)
    for n, (title, fn) in enumerate(CHAPTERS, 1):
        doc.add_heading(f"{n} {title}", level=1)
        fn(doc, ch)
    n = len(CHAPTERS) + 1
    tr = ch.trace
    doc.add_heading(f"{n} Récapitulatif des vérifications", level=1)
    _para(doc, verdict(ch), bold=True, color=m9.RED if tr.failed_checks() else m9.GREEN)
    checks = tr.checks()
    table(doc, ("Id", "Vérification", "Valeur", "Limite", "Unité", "Verdict"),
          [(s.id, s.title, number(s.check.lhs, s.check.unit), number(s.check.rhs, s.check.unit),
            s.check.unit, "VÉRIFIÉ" if s.check.ok else "NON VÉRIFIÉ") for s in checks
           if s.check],
          (4.8, 5.8, 1.6, 1.6, 1.1, 2.1), size_pt=6.5,
          red=[i for i, s in enumerate(checks) if not s.ok])  # fmt: skip
    main, annex = annex_groups(tr.steps, ncfg["annex_patterns"])
    by_chapter: dict[str | None, list[CalcStep]] = {}
    for s in main:
        by_chapter.setdefault(chapter_of(s.id, ncfg["chapters"]), []).append(s)
    doc.add_heading(f"{n + 1} Calculs", level=1)
    for ch_cfg in [*ncfg["chapters"], {"key": None, "title": "Autres calculs"}]:
        own = by_chapter.get(ch_cfg["key"], [])
        if own:
            doc.add_heading(ch_cfg["title"], level=2)
        for s in own:
            _step(doc, s)
    if files:
        doc.add_heading("Fichiers joints", level=2)
        _bullets(doc, files)
    doc.add_heading("Références", level=2)
    _bullets(doc, sorted({s.reference for s in tr.steps if s.reference}))
    doc.add_page_break()
    doc.add_heading("Annexe : calculs répétés", level=1)
    doc.add_paragraph("Une ligne par calcul, avec le même identifiant que dans la trace.")
    for k, (title, steps) in enumerate(annex, 1):
        doc.add_heading(f"A{k} {title}", level=2)
        for f in dict.fromkeys(pretty_ops(s.formula) for s in steps if not m9.is_info(s)):
            _para(doc, f)
        table(doc, ("Id", "Objet", "Calcul", "Valeur", "Unité"),
              [(s.id, s.title, str(s.value) if m9.is_info(s) else substituted(s),
                number(s.value, s.unit), s.unit) for s in steps],
              (4.4, 4.6, 5.4, 1.5, 1.1), size_pt=6.5)  # fmt: skip
    return doc


def write_docx(ch: Chain, path: Path, date: str, files: Sequence[str] = ()) -> None:
    build(ch, date, files).save(str(path))


# --------------------------------------------------------------------------- #
# Excel annexes (Chaâmba layout)
# --------------------------------------------------------------------------- #


def _sheet(ch: Chain, wb: Any, name: str, widths: Sequence[float]) -> Worksheet:
    """Same page as the M11 annexes: notice in red, title, header / footer, landscape."""
    ws = wb.create_sheet(name[:31])
    ws.append([ch.cfg["notice"]])
    ws["A1"].font = Font(bold=True, color="C00000", size=12)
    ws.append([ch.loaded.name])
    ws["A2"].font = TITLE
    ws.oddHeader.center.text = ch.cfg["notice"]
    ws.oddFooter.center.text = f"{ch.loaded.name} – {ch.cfg['notice_en']}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def _x_summary(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    ws = _sheet(ch, wb, sheets["summary"], (50, 60))
    if ch.stopped:
        ws.append([ch.cfg["note"]["stopped_title"], ch.stopped])
        ws.cell(ws.max_row, 1).font = RED
    ws.append([verdict(ch)])
    for sid in summary(ch)["failed"]:
        ws.append([sid, ch.trace.get(sid).title])
        ws.cell(ws.max_row, 1).fill = RED_FILL
    _title(ws, "CHIFFRES CLÉS")
    _head(ws, ("GRANDEUR", "VALEUR"))
    for k, v in summary(ch).items():
        if k != "failed":
            ws.append([k, str(v)])
    _title(ws, "CALCULS")
    for line in _case_lines(ch.before):
        ws.append(["avant dimensionnement", line])
    for line in _case_lines(ch.final):
        ws.append(["réseau dimensionné", line])


def _x_hydraulic(ch: Chain, wb: Any, case: str, label: str, sheets: dict[str, str],
                 wcfg: dict[str, Any]) -> None:  # fmt: skip
    """« Calcul hydraulique » sheet of the Chaâmba annexes: COND DU AU LONG DIAM HWC DEBIT
    VITESSE PERTE DE CHARGE (+ head loss as a formula), then NOEUD DEBIT COTE HGL PRESSION."""
    res = ch.final.cases.get(case) if ch.final else None
    ws = _sheet(ch, wb, sheets["hydraulic"].format(case=label),
                (9, 9, 9, 11, 9, 8, 10, 10, 14, 12, 12))  # fmt: skip
    if res is None or not res.valid:
        ws.append([f"Cas {label} : simulation en échec, aucun résultat donné"
                   + (f" ({res.invalid_reason})" if res else "")])  # fmt: skip
        ws.cell(ws.max_row, 1).font = RED
        return
    p = ch.designed
    _title(ws, f"CALCUL HYDRAULIQUE – CAS {label.upper()} (EPANET, Hazen-Williams exposant "
               f"{res.options.hw_exponent:g})")  # fmt: skip
    first = _head(ws, [*wcfg["pipe_headers"], "PERTE [m]", "DE / PN"],
                  [*wcfg["pipe_units"], "m", ""])  # fmt: skip
    k = 0
    for x in sorted(p.pipes.values(), key=lambda y: topology.natural_key(y.name)):
        lk = res.links.get(x.name)
        if lk is None:
            continue
        row = first + k
        k += 1
        up, down = (p.nodes[x.from_node].name, p.nodes[x.to_node].name)
        if lk.flow_m3_s < 0:
            up, down = down, up
        ws.append([x.name, up, down, x.length_m, 1000 * float(x.di_m.value),  # type: ignore[arg-type]
                   float(x.hw_c.value) if x.hw_c else None, 1000 * abs(lk.flow_m3_s),  # type: ignore[arg-type]
                   abs(lk.velocity_m_s),
                   1000 * abs(lk.headloss_m) / x.length_m if x.length_m else 0.0,
                   f"=I{row}*D{row}/1000",
                   f"DE{float(x.de_mm.value):g} PN{float(x.pn_bar.value):g}"])  # type: ignore[arg-type]  # fmt: skip
        _num(ws, row)
    _title(ws, "NOEUDS")
    first = _head(ws, [*wcfg["node_headers"], "CONTRÔLE PRESSION"], [*wcfg["node_units"], "m"])
    k = 0
    for name, r in res.nodes.items():
        if r.id is None:
            continue
        row = first + k
        k += 1
        ws.append([name, 1000 * r.demand_m3_s, r.head_m - r.pressure_m, r.head_m, r.pressure_m,
                   f"=D{row}-C{row}"])  # fmt: skip
        _num(ws, row)
        ws.cell(row, 2).number_format = "0.000"


def _x_pipes(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    r = ch.result
    ws = _sheet(ch, wb, sheets["pipes"], (10, 10, 10, 10, 10, 10, 10, 80, 60))
    first = _head(ws, ("COND", "DE AVANT", "DE APRÈS", "PN AVANT", "PN APRÈS", "DEBIT", "VITESSE",
                       "CHOIX DU DIAMÈTRE", "CHOIX DU PN"),
                  ("", "mm", "mm", "bar", "bar", "l/s", "m/s", "", ""))  # fmt: skip
    if r is None:
        return
    for k, x in enumerate(section_changes(ch)):
        d = r.pipes[x["id"]]
        ws.append([x["pipe"], x["de_before"], x["de_after"], x["pn_before"], x["pn_after"],
                   1000 * d.Q_m3_s, d.V_m_s, d.economic_reason, d.pn_reason])  # fmt: skip
        _num(ws, first + k)


def _x_pn(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    r = ch.result
    ws = _sheet(ch, wb, sheets["pn"], (10, 10, 10, 14, 12, 90))
    first = _head(ws, ("COND", "DE", "PN", "P STAT MAX", "REFOULEMENT", "RAISON"),
                  ("", "mm", "bar", "m", "", ""))  # fmt: skip
    if r is None:
        return
    for k, d in enumerate(sorted(r.pipes.values(), key=lambda y: topology.natural_key(y.pipe))):
        ws.append([d.pipe, d.de_mm, d.pn_bar, d.P_stat_max_m, "oui" if d.rising_main else "",
                   d.pn_reason])  # fmt: skip
        _num(ws, first + k)


def _x_equipment(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    r = ch.result
    ws = _sheet(ch, wb, sheets["equipment"], (12, 10, 10, 12, 14, 14, 14, 80))
    if r is None:
        return
    _title(ws, "VENTOUSES ET VIDANGES PROPOSÉES (M10, PAR CONDUITE)")
    _head(ws, ("COND", "VENTOUSES", "VIDANGES", "BLOCS", "PROFIL"))
    for d in sorted(r.pipes.values(), key=lambda y: topology.natural_key(y.pipe)):
        ws.append([d.pipe, d.n_ventouses, d.n_vidanges, d.n_blocks, d.profile_source])
    _title(ws, "BRISE-CHARGE ET RÉDUCTEURS DE PRESSION")
    _head(ws, ("TYPE", "COND", "PK", "X", "Y", "COTE", "VIABLE", "TEXTE"),
          ("", "", "m", "m", "m", "m", "", ""))  # fmt: skip
    for x in r.protections:
        ws.append([x.kind, x.pipe, x.pk_m, x.x, x.y, x.level_m, "oui" if x.viable else "non",
                   x.text])  # fmt: skip
        _num(ws, ws.max_row)


def _x_quantities(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    r = ch.result
    ws = _sheet(ch, wb, sheets["quantities"], (50, 10, 14, 14, 16))
    if r is None:
        return
    ws.append([r.price_label])
    ws.cell(ws.max_row, 1).font = RED
    for q in r.quantities:
        _title(ws, q.label.upper())
        if q.classes:
            _head(ws, ("CLASSE", "LONGUEUR", "À COMMANDER", "DÉBLAI", "REMBLAI"),
                  ("", "m", "m", "m3", "m3"))  # fmt: skip
            for c in q.classes:
                ws.append([c.key, c.length_m, c.length_order_m, c.excavation_m3, c.backfill_m3])
                _num(ws, ws.max_row)
        first = _head(ws, ("POSTE", "UNITÉ", "QUANTITÉ", "PRIX UNITAIRE", "MONTANT"),
                      ("", "", "", r.currency, r.currency))  # fmt: skip
        for k, x in enumerate(q.rows):
            row = first + k
            ws.append([x.label, x.unit, x.quantity, x.unit_price, f"=C{row}*D{row}"])
            _num(ws, row)
        last = first + len(q.rows) - 1
        ws.append(["TOTAL", None, None, None, f"=SUM(E{first}:E{last})" if q.rows else 0])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.append([])
    ws.append(["MONTANT TOTAL DEMO", None, None, None, r.total_cost])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    _num(ws, ws.max_row)


def _x_checks(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    ws = _sheet(ch, wb, sheets["checks"], (50, 60, 14, 14, 10, 16))
    first = _head(ws, ("ID", "VÉRIFICATION", "VALEUR", "LIMITE", "UNITÉ", "VERDICT"))
    for k, s in enumerate(ch.trace.checks()):
        c = s.check
        assert c is not None
        ws.append([s.id, s.title, c.lhs, c.rhs, c.unit, "VÉRIFIÉ" if c.ok else "NON VÉRIFIÉ"])
        if not c.ok:
            ws.cell(first + k, 6).font = RED
        _num(ws, first + k, 3)


def _x_demo(ch: Chain, wb: Any, sheets: dict[str, str]) -> None:
    ws = _sheet(ch, wb, sheets["demo"], (24, 24, 24, 90))
    _head(ws, ("OBJET", "DONNÉE", "VALEUR", "NOTE"))
    for row in demo_rows(ch):
        ws.append(list(row))
    _title(ws, "CONTRÔLES TOPOLOGIQUES")
    _head(ws, ("GRAVITÉ", "CODE", "OBJETS", "MESSAGE"))
    for f in ch.findings:
        ws.append([SEVERITY_FR.get(f.severity, f.severity), f.code, ", ".join(f.objects),
                   f.message])  # fmt: skip


def write_xlsx(ch: Chain, path: Path, date: str) -> None:
    sheets = ch.cfg["workbook"]["sheets"]
    wcfg = load_config("etude_aep")["outputs"]["workbook"]
    wb = new_workbook()
    _x_summary(ch, wb, sheets)
    wb[sheets["summary"]].cell(2, 2).value = f"Date : {date}"
    labels = ch.cfg["case_labels"]
    for case in ("peak", "static"):
        _x_hydraulic(ch, wb, case, labels[case].split(" ")[0], sheets, wcfg)
    _x_pipes(ch, wb, sheets)
    _x_pn(ch, wb, sheets)
    _x_equipment(ch, wb, sheets)
    _x_quantities(ch, wb, sheets)
    _x_checks(ch, wb, sheets)
    _x_demo(ch, wb, sheets)
    wb.save(path)

