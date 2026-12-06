"""Note APD of an AEP study, in French (spec_M11 §3), and its figure (reservoir behaviour).

Chapters: config etude_aep.yaml `outputs.note.chapters`; each one starts with its summary tables,
then prints its steps (one paragraph each). Repeated steps (per hour, month, node, pipe) are rows
of the annex tables. Then the summary of the checks and the comparison with the real study.
Reuses the docx helpers of the M10 note and the header / footer of the M9 note.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from hydra_etudes import m9_report as m9
from hydra_etudes.m10_reseau.bundle import number, substituted
from hydra_etudes.m10_reseau.note import ORANGE, _bullets, _para, _step, annex_groups, table
from hydra_etudes.m11_etude_aep.bundle import (
    AepBundle,
    comparison_text,
    failures,
    show,
    verdict,
)
from hydra_etudes.m11_etude_aep.compare import INCONSISTENT, OK, TO_DECIDE
from hydra_etudes.trace import CalcStep, pretty_ops

# --------------------------------------------------------------------------- #
# Figure
# --------------------------------------------------------------------------- #


def write_figure(b: AepBundle, path: Path) -> None:
    """Volume in the tank over the day, the 4 cases of the study (schedule of the study)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(10, 4.8), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    cases = b.study.reservoir.cases
    for c in cases:
        x = list(range(len(c.rows)))
        ax.plot(x, [r.volume_m3 for r in c.rows], marker="o", ms=3, lw=1.5, label=c.case)
    if cases:
        first = cases[0]
        ax.set_xticks(range(len(first.rows)), [f"{r.hour} h" for r in first.rows], fontsize=7)
        ax.axhline(first.capacity_m3, color="#666666", ls="--", lw=1, label="Volume utile")
    ax.set_ylabel("Volume [m3]")
    ax.set_xlabel("Heure (fin de l'heure)")
    ax.grid(alpha=0.3)
    ax.set_title("Comportement du réservoir (horaires de pompage de l'étude)", loc="left",
                 fontsize=10)  # fmt: skip
    ax.text(0.5, 0.5, b.cfg["watermark"], transform=ax.transAxes, ha="center", va="center",
            fontsize=54, color="#888888", alpha=0.15, rotation=15)  # fmt: skip
    fig.legend(*ax.get_legend_handles_labels(), loc="outside lower center", ncols=5, fontsize=8,
               title=b.cfg["notice"], title_fontsize=8)  # fmt: skip
    fig.savefig(path, dpi=150)


# --------------------------------------------------------------------------- #
# Tables of the chapters
# --------------------------------------------------------------------------- #


def _notes_table(doc: DocxDocument, notes: Sequence[Any]) -> None:
    if not notes:
        return
    _para(doc, "Incohérences de l'étude (INCONSISTENT) : valeurs montrées telles quelles, "
          "aucune correction.", bold=True, color=ORANGE)  # fmt: skip
    table(doc, ("Donnée", "Valeurs de l'étude", "Retenue", "Pourquoi"),
          [(n.key, " ; ".join(f"{k} : {v}" for k, v in n.values.items()), str(n.used), n.why)
           for n in notes], (3.2, 5.6, 2.6, 5.6), size_pt=7.5)  # fmt: skip


def _data(doc: DocxDocument, b: AepBundle) -> None:
    raw = b.study.project.raw
    p, pop = raw.get("project") or {}, raw.get("population") or {}
    rows = [
        ("Projet", p.get("name", b.study.name)),
        ("Gouvernorat / délégation / secteur",
         " / ".join(str(p.get(k, "-")) for k in ("governorate", "delegation", "secteur"))),
        ("Groupements", ", ".join(map(str, p.get("groups") or []))),
        ("Horizon", f"{b.study.project.horizon_start} – {b.study.project.horizon_end}"),
        ("Recensement", str(pop.get("survey", "-"))),
        ("Population totale / agglomérée / dispersée",
         f"{pop.get('total')} / {pop.get('agglomerated')} / {pop.get('dispersed')} hab."),
        ("Ménages", str(pop.get("households", "-"))),
        ("Taux d'accroissement", f"{pop.get('growth_rate', '-')}"),
        ("Cheptel", f"{pop.get('livestock_heads', '-')} têtes"),
    ]  # fmt: skip
    table(doc, ("Donnée", "Valeur (project.yaml)"), rows, (6.0, 11.0))
    _para(doc, f"{b.cfg['note']['source_label']} : {b.study.source}")
    _notes_table(doc, b.study.project.notes)


def _demand(doc: DocxDocument, b: AepBundle) -> None:
    years = b.study.demand.years.values()
    table(
        doc, ("Année", "Population", "Q dom. [m3/j]", "Q cheptel [m3/j]", "Q moy. [m3/j]",
              "Q j. pointe [m3/j]", "Q j. pointe [L/s]", "V annuel [m3]", "Pompage moy. [h]"),
        [(y.year, f"{y.P_total:.0f}", f"{y.Q_dom_m3_d:.2f}", f"{y.Q_liv_m3_d:.2f}",
          f"{y.Q_moy_m3_d:.2f}", f"{y.Q_jmax_m3_d:.2f}", f"{y.Q_jmax_l_s:.3f}",
          f"{y.V_an_m3:.1f}", f"{y.H_moy_h:.2f}") for y in years],
        (1.3, 1.8, 1.8, 1.9, 1.8, 2.0, 2.0, 2.2, 2.2),
    )  # fmt: skip
    _para(doc, "Consommation mensuelle (base « ETUDE » = volume annuel de l'étude) : mois le plus "
          "chargé", bold=True)  # fmt: skip
    table(doc, ("Année", "Base", "Volume annuel [m3]", "Volume journalier max [m3/j]",
                "Pompage max [h/j]"),
          [(m.year, m.basis, f"{m.annual_m3:.1f}", f"{m.max_daily_m3:.2f}", f"{m.max_hours:.2f}")
           for m in b.study.demand.monthly], (1.5, 1.8, 4.0, 5.0, 4.7))  # fmt: skip


def _resource(doc: DocxDocument, b: AepBundle) -> None:
    s, p = b.study.project.raw.get("source") or {}, b.study.pumping
    labels = (("name", "Ouvrage", ""), ("aquifer", "Nappe", ""),
              ("ground_level_m", "Cote du terrain", "m"),
              ("static_level_depth_m", "Niveau statique (profondeur)", "m"),
              ("dynamic_level_depth_m", "Niveau dynamique (profondeur)", "m"),
              ("drawdown_m", "Rabattement", "m"), ("proposed_yield_l_s", "Débit d'exploitation",
              "L/s"), ("depth_m", "Profondeur", "m"),
              ("pump_setting_depth_m", "Calage de la pompe", "m"))  # fmt: skip
    table(doc, ("Donnée", "Valeur", "Unité"),
          [(t, show(s.get(k), u), u) for k, t, u in labels], (7.0, 7.0, 3.0))  # fmt: skip
    _bullets(doc, [
        f"Débit de pompage {p.q_l_s:.2f} L/s pour un débit d'exploitation de "
        f"{p.q_yield_l_s:.2f} L/s : {'VÉRIFIÉ' if p.yield_ok else 'NON VÉRIFIÉ'}",
        f"Immersion de la pompe : {'VÉRIFIÉE' if p.submergence_ok else 'NON VÉRIFIÉE'}",
    ])  # fmt: skip


def _reservoir(doc: DocxDocument, b: AepBundle, figure: Path | None) -> None:
    r = b.study.reservoir
    _notes_table(doc, r.notes)
    for title, cases in (("Horaires de pompage de l'étude", r.cases),
                         ("Pompage proposé (mode automatique)", r.auto)):  # fmt: skip
        _para(doc, title, bold=True)
        table(
            doc, ("Cas", "Q jour [m3]", "V utile [m3]", "Pompage", "Heures", "V min [m3]",
                  "Jamais vide", "Plein [h]", "Pointe STEG [h]"),
            [(c.case, f"{c.daily_m3:.2f}", f"{c.capacity_m3:g}", ", ".join(c.windows),
              c.hours_on, f"{c.v_min_m3:.2f} ({c.hour_min} h)", show(c.never_empty),
              f"{c.full_hours:g}", c.peak_hours_on) for c in cases],
            (2.0, 1.6, 1.5, 3.6, 1.2, 2.2, 1.5, 1.4, 2.0),
            red=[i for i, c in enumerate(cases) if not c.never_empty],
        )  # fmt: skip
    _bullets(doc, r.remarks)
    if figure is not None and figure.is_file():
        doc.add_picture(str(figure), width=Cm(17))


def _pumping(doc: DocxDocument, b: AepBundle) -> None:
    p = b.study.pumping
    _notes_table(doc, p.notes)
    table(doc, ("Grandeur", "Valeur [m]"),
          [("Hauteur géométrique de la pompe immergée (niveau dynamique -> tête de forage)",
            f"{p.H_forage_m:.2f}"),
           ("Hauteur géométrique de la pompe de surface (tête de forage -> réservoir)",
            f"{p.H_surface_m:.2f}"), ("Hauteur géométrique totale", f"{p.H_total_m:.2f}"),
           ("HMT de la pompe immergée", f"{p.hmt_forage_m:.2f}"),
           ("HMT de l'étude", show(p.hmt_study_m))], (13.0, 4.0))  # fmt: skip
    rows = []
    for v in p.variants.values():
        for m in v.hmt_m:
            rows.append((v.label, m, f"{v.dH_m[m]:.2f}", f"{v.hmt_m[m]:.2f}",
                         f"{v.power_kw[m]:.2f}", f"{v.diff_pct[m]:+.1f}", v.status[m]))  # fmt: skip
    table(doc, ("Refoulement", "Méthode", "Pertes [m]", "HMT [m]", "Puissance [kW]",
                "Écart étude [%]", "Statut"), rows,
          (4.6, 2.2, 1.7, 1.7, 2.0, 2.0, 2.8))  # fmt: skip
    table(doc, ("Année", "Base", "Heures/j", "Admissible"),
          [(h.year, h.basis, f"{h.hours:.2f}", show(h.ok)) for h in p.hours],
          (2.0, 8.0, 3.0, 4.0))  # fmt: skip
    _para(doc, p.conclusion)


def _network(doc: DocxDocument, b: AepBundle) -> None:
    net = b.study.network
    _notes_table(doc, net.notes)
    _para(doc, f"Hazen-Williams, exposant adopté {net.hw.n:g} (logiciel de l'étude) ; résultats "
          "avec l'exposant 1,852 (EPANET) en annexe et dans le classeur.")  # fmt: skip
    for case, res in net.cases.items():
        label = b.case_label.get(case, case)
        _para(doc, f"Calcul hydraulique – cas {label} (H réservoir = {res.H0_m:.2f} m)", bold=True)
        flag = b.acfg["flow_checks"]["flag"]
        table(doc, ("COND", "DU", "AU", "LONG [m]", "DIAM [mm]", "DE / PN", "DEBIT [l/s]",
                    "VITESSE [m/s]", "J [m/km]", ""),
              [(pid, r.upstream, r.downstream, f"{_pipe(b, pid).length_m:.2f}",
                f"{_pipe(b, pid).diam_int_m * 1000:.0f}",
                f"DE{net.classes[pid].de_mm} PN{net.classes[pid].pn}", f"{r.Q_m3_s * 1000:.2f}",
                f"{r.V_m_s:.2f}", f"{r.J_m_m * 1000:.2f}", r.flag) for pid, r in res.pipes.items()],
              (1.1, 1.1, 1.1, 1.8, 1.6, 2.4, 1.9, 2.0, 1.8, 1.0),
              red=[i for i, r in enumerate(res.pipes.values()) if r.flag == flag])  # fmt: skip
        dem = net.input.demands_l_s[case]
        table(doc, ("NOEUD", "DEBIT [l/s]", "COTE [m]", "HGL [m]", "PRESSION [m]"),
              [(nid, f"{dem.get(nid, 0.0):.3f}", f"{n.H_m - n.P_m:.2f}", f"{n.H_m:.2f}",
                f"{n.P_m:.2f}") for nid, n in res.nodes.items()],
              (2.4, 3.4, 3.6, 3.6, 4.0))  # fmt: skip
        chk = net.epanet.get(case)
        if chk is not None:
            _para(doc, f"Contrôle EPANET (WNTR, exposant {chk.exponent_epanet:g}) : écart maximal "
                  f"{chk.max_diff_m:.3f} m au nœud {chk.worst_node} (admissible "
                  f"{chk.allowed_m:.3f} m) : {'VÉRIFIÉ' if chk.ok else 'NON VÉRIFIÉ'}")  # fmt: skip


def _pipe(b: AepBundle, pid: str) -> Any:
    return next(p for p in b.study.network.input.pipes if p.id == pid)


def _water_hammer(doc: DocxDocument, b: AepBundle) -> None:
    w = b.study.water_hammer
    _notes_table(doc, w.notes)
    table(
        doc, ("Refoulement", "dH [m]", "dH 400 m/s [m]", "T crit. [s]", "P stat [m]",
              "dH adm. [m]", "Protection"),
        [(v.label, f"{v.dH_m:.2f}", f"{v.dH_reference_m:.2f}", f"{v.T_critical_s:.2f}",
          f"{v.P_stat_m:.2f}", f"{v.dH_allowed_m:.2f}",
          "NÉCESSAIRE" if v.protection_required else "non") for v in w.variants.values()],
        (4.6, 1.6, 2.2, 1.8, 1.8, 2.0, 3.0),
        red=[i for i, v in enumerate(w.variants.values()) if v.protection_required],
    )  # fmt: skip
    if w.study is not None:
        s = w.study
        _bullets(doc, [
            f"Étude, sans protection : surpression {s.surge_up_m:.2f} m, dépression "
            f"{s.surge_down_m:.2f} m à la pompe ({s.nodes} nœuds)",
            f"Étude, avec réservoir d'air : bande de {s.start_band_m:.2f} m au démarrage, "
            f"dépression de {s.stop_down_with_m:.2f} m à l'arrêt",
        ])  # fmt: skip
    _para(doc, w.conclusion)


def _quantities(doc: DocxDocument, b: AepBundle) -> None:
    q = b.study.quantities
    _para(doc, f"Tous les montants : {q.price_label}. Ce n'est pas un devis. {q.excluded}",
          bold=True, color=ORANGE)  # fmt: skip
    table(doc, ("Classe", "Conduites", "Longueur [m]", "À commander [m]", "Déblai [m3]",
                "Remblai [m3]"),
          [(c.key, ", ".join(c.pipes), f"{c.length_m:.2f}", f"{c.length_order_m:.2f}",
            f"{c.excavation_m3:.1f}", f"{c.backfill_m3:.1f}") for c in q.distribution.classes],
          (2.6, 4.4, 2.4, 2.6, 2.4, 2.6))  # fmt: skip
    rows = [("Réseau de distribution", f"{q.distribution.length_m:.2f}",
             f"{q.distribution.total:.0f}")]  # fmt: skip
    rows += [(f"Refoulement {k}", f"{r.length_m:.2f}", f"{r.total:.0f}")
             for k, r in q.rising_main.items()]  # fmt: skip
    rows += [(r.label, f"{r.quantity:g} {r.unit}", f"{r.amount:.0f}") for r in q.appurtenances.rows]
    table(doc, ("Poste", "Quantité", f"Montant DEMO [{q.currency}]"), rows, (9.0, 4.0, 4.0))
    _para(doc, q.text)


TABLES: dict[str, Callable[..., None]] = {
    "data": _data, "demand": _demand, "resource": _resource, "pumping": _pumping,
    "network": _network, "water_hammer": _water_hammer, "quantities": _quantities,
}  # fmt: skip


# --------------------------------------------------------------------------- #
# Document
# --------------------------------------------------------------------------- #


def chapter_of(step_id: str, chapters: Sequence[dict[str, Any]]) -> str | None:
    """Key of the chapter whose prefix is the longest one matching the id (None: no chapter)."""
    best: tuple[int, str] | None = None
    for ch in chapters:
        for p in ch["prefixes"]:
            if step_id.startswith(p) and (best is None or len(p) > best[0]):
                best = (len(p), ch["key"])
    return None if best is None else best[1]


def _cover(doc: DocxDocument, b: AepBundle) -> None:
    ncfg = b.cfg["note"]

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
    centred(ncfg["subtitle"], 18)
    centred(b.study.title, 14)
    doc.add_paragraph()
    rows = [("Date", b.date), ("Établi par", "hydra-etudes (calcul automatique)"),
            ("Vérifié par", "[non vérifié]"), (ncfg["source_label"], b.study.source)]  # fmt: skip
    table(doc, ("Rubrique", ""), rows, (5.0, 12.0), size_pt=10)
    centred(b.cfg["notice"], 14, bold=True, color=m9.RED)
    centred(b.cfg["notice_en"], 11, color=m9.RED)
    doc.add_page_break()


def _summary(doc: DocxDocument, b: AepBundle) -> None:
    doc.add_heading("Résumé", level=1)
    _para(doc, verdict(b), bold=True, color=m9.RED if b.failed else m9.GREEN)
    _bullets(doc, failures(b), m9.RED)
    _para(doc, f"Comparaison avec l'étude de référence : {comparison_text(b)}.", bold=True)
    _para(doc, "Les valeurs DEMO de la configuration (pertes, cheptel, rendements, marges, prix) "
          "sont à confirmer par l'ingénieur avant toute conclusion.", color=ORANGE)  # fmt: skip


def _comparison(doc: DocxDocument, b: AepBundle, n: int) -> None:
    c = b.comparison
    doc.add_heading(f"{n} {b.cfg['note']['compare_title']}", level=1)
    _para(doc, f"{b.cfg['note']['source_label']} : {b.study.source}")
    doc.add_paragraph("Valeurs de l'étude lues dans ses annexes (colonnes « attendues » des "
                      "fichiers CSV et project.yaml) : elles ne servent qu'à cette comparaison, "
                      "jamais dans un calcul.")  # fmt: skip
    table(doc, ("Statut", "Nombre"), [(s, k) for s, k in c.counts.items()], (6.0, 3.0))
    pending = [r for r in c.rows if r.status == TO_DECIDE]
    if pending:
        _para(doc, "À DÉCIDER (en attente de la décision du maître d'ouvrage) :", bold=True,
              color=ORANGE)  # fmt: skip
        _bullets(doc, [f"{key} : {text}" for key, text in c.to_decide.items()], ORANGE)
    for title in c.tables:
        rows = [r for r in c.rows if r.table == title]
        doc.add_heading(title, level=2)
        table(
            doc, ("Élément", "Calcul", "Étude", "Écart", "Unité", "Statut", "Remarque"),
            [(r.item, show(r.ours, r.unit), show(r.study, r.unit),
              "-" if r.diff is None else f"{r.diff:+.3f}", r.unit, r.status,
              r.note if r.status != OK else "") for r in rows],
            (4.0, 1.9, 1.9, 1.4, 1.1, 2.0, 4.7), size_pt=7,
            red=[i for i, r in enumerate(rows) if r.status not in (OK, INCONSISTENT)],
        )  # fmt: skip


def build(b: AepBundle, figure: Path | None = None, files: Sequence[str] = ()) -> DocxDocument:
    ncfg = b.cfg["note"]
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.title = f"{ncfg['subtitle']} – {b.study.title}"
    doc.core_properties.author = "hydra-etudes"
    m9._header_footer(doc, b.cfg["watermark"], b.cfg["notice"], b.study.title)

    _cover(doc, b)
    _summary(doc, b)
    main, annex = annex_groups(b.trace.steps, ncfg["annex_patterns"])
    by_chapter: dict[str | None, list[CalcStep]] = {}
    for s in main:
        by_chapter.setdefault(chapter_of(s.id, ncfg["chapters"]), []).append(s)
    for n, ch in enumerate(ncfg["chapters"], 1):
        doc.add_heading(f"{n} {ch['title']}", level=1)
        if ch["key"] == "reservoir":
            _reservoir(doc, b, figure)
        elif ch["key"] in TABLES:
            TABLES[ch["key"]](doc, b)
        own = by_chapter.get(ch["key"], [])
        if own:
            doc.add_heading("Calculs", level=2)
        for s in own:
            _step(doc, s)
    if by_chapter.get(None):  # a new module without a chapter: never lost
        doc.add_heading("Autres calculs", level=1)
        for s in by_chapter[None]:
            _step(doc, s)

    n = len(ncfg["chapters"]) + 1
    doc.add_heading(f"{n} {ncfg['checks_title']}", level=1)
    _para(doc, verdict(b), bold=True, color=m9.RED if b.failed else m9.GREEN)
    checks = [s for s in b.trace.checks() if s.check]
    table(
        doc, ("Id", "Vérification", "Valeur", "Limite", "Unité", "Verdict"),
        [(s.id, s.title, number(s.check.lhs, s.check.unit), number(s.check.rhs, s.check.unit),
          s.check.unit, "VÉRIFIÉ" if s.check.ok else "NON VÉRIFIÉ") for s in checks],
        (4.6, 6.0, 1.6, 1.6, 1.1, 2.1), size_pt=7,
        red=[i for i, s in enumerate(checks) if not s.ok],
    )  # fmt: skip
    _comparison(doc, b, n + 1)
    if files:
        doc.add_heading("Fichiers joints", level=2)
        _bullets(doc, files)
    doc.add_heading("Références", level=2)
    _bullets(doc, sorted({s.reference for s in b.trace.steps if s.reference}))

    doc.add_page_break()
    doc.add_heading("Annexe : calculs répétés", level=1)
    doc.add_paragraph("Une ligne par calcul, avec le même identifiant que dans la trace.")
    for k, (title, steps) in enumerate(annex, 1):
        doc.add_heading(f"A{k} {title}", level=2)
        if all(m9.is_info(s) for s in steps):
            table(doc, ("Id", "Remarque"), [(s.id, str(s.value)) for s in steps], (5.4, 11.6),
                  size_pt=7)  # fmt: skip
            continue
        for f in dict.fromkeys(pretty_ops(s.formula) for s in steps):
            _para(doc, f)
        table(
            doc, ("Id", "Objet", "Calcul", "Valeur", "Unité"),
            [(s.id, s.title, substituted(s), number(s.value, s.unit), s.unit) for s in steps],
            (4.4, 4.6, 5.4, 1.5, 1.1), size_pt=7,
        )  # fmt: skip
    return doc


def write_docx(
    b: AepBundle, path: Path, figure: Path | None = None, files: Sequence[str] = ()
) -> None:
    build(b, figure, files).save(str(path))
