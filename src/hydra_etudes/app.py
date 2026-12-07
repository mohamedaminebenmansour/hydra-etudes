"""Streamlit interface (French): `streamlit run src/hydra_etudes/app.py`.

Rendering only: inputs -> ProjectInput, `ui_data.launch` runs the engine and the
`ui_data` view models feed the cards, tables and charts.
"""

from __future__ import annotations

import logging
from html import escape
from typing import Any, get_args

import streamlit as st
from pydantic import ValidationError

from hydra_etudes import ai_layer
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ColumnFoundation, ProjectInput, SoilClass, StudyResult, SupportType

log = logging.getLogger(__name__)

BLUE, ORANGE, RED, GREY = "#257de0", "#f47230", "#dc3c3d", "#666666"
SERIES = [BLUE, ORANGE, "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]

CSS = """
<style>
.block-container {padding-top: 3.2rem; max-width: 1500px;}
.hy-head {border-bottom: 1px solid #d9e0e8; padding-bottom: .8rem; margin-bottom: 1rem;}
.hy-head h1 {font-size: 1.7rem; font-weight: 650; padding: 0; margin: 0; color: #0e3d7e;}
.hy-head p {margin: .25rem 0 0; color: #666;}
.hy-grid {display: grid; gap: .75rem; margin-bottom: 1rem;
          grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));}
.hy-card {border: 1px solid #d9e0e8; border-radius: 8px; padding: .8rem 1rem; background: #fff;}
.hy-top {display: flex; justify-content: space-between; gap: .5rem; font-size: .85rem;
         color: #4a5563;}
.hy-val {font-size: 1.65rem; font-weight: 650; line-height: 1.35; color: #191919;
         white-space: nowrap;}
.hy-val small {font-size: .95rem; font-weight: 400; color: #666;}
.hy-det {font-size: .8rem; color: #666;}
.hy-ok {color: #006c10; white-space: nowrap;}
.hy-ko {color: #b42324; font-weight: 600; white-space: nowrap;}
</style>
"""


# --------------------------------------------------------------------------- #
# Form
# --------------------------------------------------------------------------- #


def project_form() -> dict[str, Any] | None:
    """The ProjectInput form; returns the raw values when submitted."""
    cfg = load_config("ui_fr")
    demo, label = cfg["demo_project"], cfg["fields"]
    v: dict[str, Any] = {}
    # The starting values are the widgets' own defaults. Written to session_state only, they reach
    # the browser once: a click while the page is still being drawn loses them, and the form then
    # submits soil class A or no earthquake, which the user never chose.
    start = {**demo, **st.session_state.get("form_start", {})}

    def number(name: str, **kw: Any) -> None:
        v[name] = st.number_input(
            label[name], value=start[name], key=f"in_{name}", **kw
        )

    def choice(name: str, options: tuple[str, ...], **kw: Any) -> None:
        v[name] = st.selectbox(
            label[name], options, index=options.index(start[name]), key=f"in_{name}", **kw
        )

    with st.form("project", border=False):
        st.subheader("Données du projet")
        sent = st.form_submit_button("Lancer l'étude", type="primary", width="stretch")
        v["project_name"] = st.text_input(
            label["project_name"], value=start["project_name"], key="in_project_name", max_chars=80
        ).strip()
        st.markdown("**Besoins en eau**")
        number("population", min_value=0, step=100)
        number("dotation_l_per_day", min_value=0.0, step=5.0, format="%.0f")
        st.markdown("**Ouvrage**")
        number("tank_volume_m3", min_value=0.0, step=10.0, format="%.0f")
        number("tower_height_m", min_value=0.0, step=1.0, format="%.1f")
        number("ground_level_m", step=1.0, format="%.2f")
        number("critical_user_level_m", step=1.0, format="%.2f")
        choice("support_type", get_args(SupportType), format_func=cfg["support_types"].get)
        with st.expander("Géométrie des poteaux (support sur poteaux seulement)"):
            number("n_columns", min_value=1, step=2)
            number("columns_batter", min_value=0.0, step=0.01, format="%.2f")
            number("bracing_levels", min_value=0, step=1)
            choice(
                "column_foundation", get_args(ColumnFoundation),
                format_func=cfg["column_foundations"].get,
            )
        st.markdown("**Site**")
        number("soil_q_adm_kpa", min_value=0.0, step=10.0, format="%.0f")
        choice("soil_class", get_args(SoilClass))
        number("wind_q_kpa", min_value=0.0, step=0.05, format="%.2f")
        number("seismic_ag_g", min_value=0.0, step=0.01, format="%.2f")
    return v if sent else None


def fill_form(parsed: ai_layer.ParsedRequest, launch: bool) -> None:
    """Button callback: runs before the widgets of the form are drawn."""
    values = parsed.project.model_dump()
    st.session_state["form_start"] = values
    for name, value in values.items():
        st.session_state[f"in_{name}"] = value
    st.session_state.pop("ai_parsed", None)
    if launch:
        st.session_state["ai_run"] = values


def drop_parsed() -> None:
    st.session_state.pop("ai_parsed", None)


def description_box() -> None:
    """Text -> ProjectInput (ai_layer), confirmed by the user before any run."""
    texts, box = load_config("ui_fr")["ai"], ai_layer.status()
    with st.expander("Décrivez votre projet", expanded="study" not in st.session_state):
        text = st.text_area(
            "Description du projet", key="ai_text", placeholder=texts["example"],
            on_change=drop_parsed,
        )  # fmt: skip
        if box["notice"]:
            st.info(box["notice"])
        st.caption(box["hint"])
        if st.button("Lire le texte", key="ai_read"):
            drop_parsed()
            try:
                with st.spinner("Lecture du texte en cours…"):
                    st.session_state["ai_parsed"] = ai_layer.parse_request(text)
            except ai_layer.AiError as exc:
                st.error("\n\n".join(exc.messages))
        parsed = st.session_state.get("ai_parsed")
        if parsed is None:
            return
        st.markdown(texts["read_by"].format(provider=ai_layer.provider_label(parsed.provider)))
        if parsed.notice and parsed.notice != box["notice"]:
            st.info(parsed.notice)
        rows = ui.input_rows(parsed.project, parsed.assumptions)
        for column, title, assumed in zip(
            st.columns(2), ("Lu dans le texte", "Hypothèses retenues (valeurs de démonstration)"),
            (False, True), strict=True,
        ):  # fmt: skip
            with column:
                st.markdown(f"**{title}**")
                kept = [r for r in rows if r["assumed"] is assumed]
                st.dataframe(
                    [{"Donnée": r["label"], "Valeur": r["text"]} for r in kept],
                    hide_index=True, width="stretch",
                )  # fmt: skip
        for message in parsed.warnings:
            st.warning(message)
        with st.container(horizontal=True):
            st.button("Confirmer et lancer l'étude", key="ai_confirm", type="primary",
                      on_click=fill_form, args=(parsed, True))  # fmt: skip
            st.button("Modifier dans le formulaire", key="ai_edit",
                      on_click=fill_form, args=(parsed, False))  # fmt: skip
            st.button("Annuler", key="ai_cancel", on_click=drop_parsed)


def run(values: dict[str, Any]) -> None:
    """Run the engine and store the result; the previous study is dropped first."""
    st.session_state.pop("study", None)
    try:
        project = ProjectInput(**values)
    except ValidationError as exc:
        st.error("Données non valides :\n\n" + "\n".join(f"- {m}" for m in ui.input_errors(exc)))
        return
    try:
        with st.spinner("Calcul de l'étude en cours…"):
            st.session_state["study"] = ui.launch(project)
    except Exception as exc:  # engine limit reached by unusual inputs: show it, keep the app up
        if not isinstance(exc, NotImplementedError):
            log.exception("study failed")
        message, *details = ui.run_error(exc)[1]
        st.error(message)
        for text in details:
            st.caption(text)


# --------------------------------------------------------------------------- #
# Charts (Vega-Lite specs)
# --------------------------------------------------------------------------- #


def chart(title: str, rows: list[ui.Row], spec: dict[str, Any], height: int = 300) -> None:
    st.markdown(f"**{title}**")
    number = {"decimal": ",", "thousands": ui.NBSP, "grouping": [3], "currency": ["", ""]}
    base = {
        "height": height,
        "config": {
            "locale": {"number": number},
            "axis": {"gridColor": "#e8ecf1", "labelColor": GREY, "titleColor": GREY,
                     "titleFontWeight": "normal"},
            "legend": {"orient": "bottom", "title": None, "labelLimit": 300},
        },
    }  # fmt: skip
    st.vega_lite_chart(rows, {**base, **spec}, width="stretch")


def field(name: str, kind: str = "quantitative", **kw: Any) -> dict[str, Any]:
    # brackets and dots are path syntax in Vega field names
    path = name.replace("[", "\\[").replace("]", "\\]").replace(".", "\\.")
    return {"field": path, "type": kind, "title": name, **kw}


def scale(names: list[str], colors: list[str] | None = None) -> dict[str, Any]:
    return {"domain": names, "range": (colors or SERIES)[: len(names)]}


def limit(value: float, text: str, color: str = RED) -> list[dict[str, Any]]:
    """Dashed horizontal line with its label."""
    y = {"datum": value, "type": "quantitative"}
    one = {"values": [{}]}
    return [
        {"data": one, "mark": {"type": "rule", "color": color, "strokeDash": [5, 4]},
         "encoding": {"y": y}},
        {"data": one, "mark": {"type": "text", "align": "left", "dy": -7, "color": "#4a5563",
                               "text": text}, "encoding": {"y": y, "x": {"value": 4}}},
    ]  # fmt: skip


def folded(rows: list[ui.Row], key: str, names: list[str]) -> list[ui.Row]:
    return [{key: r[key], "Série": n, "Valeur": r[n]} for r in rows for n in names]


# --------------------------------------------------------------------------- #
# Tabs
# --------------------------------------------------------------------------- #


def table(rows: list[ui.Row], **kw: Any) -> None:
    numeric = {
        k: st.column_config.NumberColumn(format="localized")
        for k in (rows[0] if rows else {})
        if any(isinstance(r[k], int | float) for r in rows)
    }
    st.dataframe(rows, hide_index=True, width="stretch", column_config=numeric, **kw)


def tab_hydraulics(s: StudyResult) -> None:
    rows = ui.hourly_rows(s)
    hour = field("Heure", "ordinal", sort=None, axis={"labelAngle": -45})
    names = ["Consommation [%]", "Apport [%]"]
    left, right = st.columns(2)
    with left:
        color = {"field": "Série", "type": "nominal", "scale": scale(names)}
        tip = [field("Heure", "nominal"), field("Série", "nominal"), field("Valeur")]
        y = field("Valeur", title="Part du jour [%]")
        enc = {"x": hour, "y": y, "color": color, "tooltip": tip}
        pick = {"transform": [{"filter": {"field": "Série", "equal": names[0]}}]}
        line = {"transform": [{"filter": {"field": "Série", "equal": names[1]}}]}
        chart("Consommation et apport par heure", folded(rows, "Heure", names), {
            "layer": [
                {**pick, "mark": {"type": "bar", "cornerRadiusEnd": 3}, "encoding": enc},
                {**line, "mark": {"type": "line", "strokeWidth": 2, "point": {"size": 40}},
                 "encoding": enc},
            ]})  # fmt: skip
    with right:
        chart("Cumul apport – consommation", rows, {
            "mark": {"type": "line", "strokeWidth": 2, "color": BLUE,
                     "point": {"size": 50, "color": BLUE}},
            "encoding": {"x": hour, "y": field("Cumul [%]"),
                         "tooltip": [field("Heure", "nominal"), field("Cumul [%]")]}})  # fmt: skip
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Bilan horaire sur 24 h**")
        table(rows, height=880)
    with right:
        st.markdown("**Besoins et stockage**")
        table(ui.need_rows(s))
        st.markdown("**Conduites du réservoir**")
        table(ui.pipe_rows(s))


def tab_epanet(s: StudyResult) -> None:
    e = s.results["M1b"]
    st.caption(
        f"Simulation de {e['duration_h']:g} h sur un village de démonstration de "
        f"{e['n_junctions']} nœuds. Heure de pointe : {e['peak_hour']:g} h."
    )
    nodes, links = ui.node_rows(s), ui.link_rows(s)
    left, right = st.columns(2)
    with left:
        x = field("Heure", title="Heure [h]", axis={"tickMinStep": 1, "grid": False})
        enc = {"x": x, "y": field("Niveau [m]"), "tooltip": [field("Heure"), field("Niveau [m]")]}
        chart("Niveau d'eau dans la cuve", ui.tank_rows(s), {"layer": [
            {"mark": {"type": "line", "strokeWidth": 2, "color": BLUE,
                      "point": {"size": 50, "color": BLUE}}, "encoding": enc},
            *limit(e["Hw_m"], "Niveau maximal"),
        ]})  # fmt: skip
    with right:
        names = ["Pression en pointe [mCE]", "Pression à faible demande [mCE]"]
        enc = {
            "x": field("Nœud", "nominal", axis={"labelAngle": -45}),
            "y": field("Valeur", title="Pression [mCE]"),
            "color": {"field": "Série", "type": "nominal", "scale": scale(names)},
            "tooltip": [field("Nœud", "nominal"), field("Série", "nominal"), field("Valeur")],
        }
        chart("Pression aux nœuds", folded(nodes, "Nœud", names), {"layer": [
            {"mark": {"type": "point", "filled": True, "size": 80, "opacity": 1}, "encoding": enc},
            *limit(e["p_min_m"], "Pression minimale"),
            *limit(e["p_max_m"], "Pression maximale"),
        ]})  # fmt: skip
    chart("Vitesse dans les conduites à l'heure de pointe", links, {
        "mark": {"type": "bar", "color": BLUE, "cornerRadiusEnd": 3},
        "encoding": {"x": field("Conduite", "nominal", sort=None, axis={"labelAngle": -45}),
                     "y": field("Vitesse [m/s]"),
                     "tooltip": [field("Conduite", "nominal"), field("Vitesse [m/s]"),
                                 field("Débit [L/s]"), field("DN [mm]")]}}, 240)  # fmt: skip
    left, right = st.columns(2)
    with left:
        st.markdown("**Nœuds**")
        table(nodes)
    with right:
        st.markdown("**Conduites à l'heure de pointe**")
        table(links)


def tab_structure(s: StudyResult) -> None:
    cases = load_config("ui_fr")["cases"]
    names = list(dict.fromkeys(c["name"] for c in s.results["M3"]["combinations"]))
    left, right = st.columns([1, 3])
    case = left.segmented_control(
        "État", list(cases), default="FULL", required=True, key="nvm_case",
        format_func=lambda c: cases[c].capitalize(),
    )  # fmt: skip
    shown = right.multiselect("Combinaisons affichées", names, default=names, key="nvm_combos",
                              placeholder="Choisir une combinaison")  # fmt: skip
    rows = [r for r in ui.nvm_rows(s, case) if r["Combinaison"] in shown]
    if not rows:
        st.info("Choisissez au moins une combinaison pour afficher les diagrammes.")
        return
    z = field("Niveau z [m]")
    titles = {"N [kN]": "Effort normal N", "V [kN]": "Effort tranchant V",
              "M [kNm]": "Moment fléchissant M"}  # fmt: skip
    for column, (key, title) in zip(st.columns(3), titles.items(), strict=True):
        with column:
            color = {"field": "Combinaison", "type": "nominal", "scale": scale(names),
                     "legend": {"columns": 3}}
            chart(title, rows, {
                "mark": {"type": "line", "strokeWidth": 2, "point": {"size": 35}},
                "encoding": {"x": field(key, scale={"zero": True}), "y": z,
                             "order": field("Niveau z [m]"), "color": color,
                             "tooltip": [field("Combinaison", "nominal"), z, field(key)]},
            }, 440)  # fmt: skip
    st.caption("Efforts dans le fût. Niveau 0 = terrain. Compression positive. "
               "Des combinaisons de même valeur se superposent : filtrez-les ci-dessus.")
    st.markdown("**Efforts par section**")
    table(rows)


def tab_steel(s: StudyResult) -> None:
    rows = ui.steel_rows(s)
    table(rows, height=35 * (len(rows) + 1) + 3)
    st.caption("Sections en cm² par mètre pour les dalles, le voile, le fût et le radier ; "
               "en cm² pour les ceintures.")  # fmt: skip


def tab_checks(s: StudyResult) -> None:
    rows = ui.check_rows(s)
    modules = list(dict.fromkeys(r["Module"] for r in rows))
    left, right = st.columns([2, 3])
    state = left.segmented_control(
        "État", ["Toutes", "✔ Conformes", "✘ Non conformes"], default="Toutes", required=True,
        key="chk_state",
    )  # fmt: skip
    kept = right.multiselect("Modules", modules, key="chk_modules", placeholder="Tous les modules")
    rows = [r for r in rows
            if (state == "Toutes" or state.startswith(r["État"]))
            and (not kept or r["Module"] in kept)]  # fmt: skip
    st.caption(f"{len(rows)} vérification(s) affichée(s)")
    if rows:
        table(rows, height=560)
    else:
        st.info("Aucune vérification ne correspond à ces filtres.")


def tab_validation() -> None:
    st.markdown("Le moteur est comparé à des calculs de référence : formules BAEL 91, un mémoire "
                "publié, un calcul à la main et un réseau EPANET standard.")  # fmt: skip
    refresh = st.button("Relancer la validation", key="validate")
    try:
        with st.spinner("Validation en cours…"):
            report = ui.validation_report(refresh)
    except Exception as exc:
        log.exception("validation failed")
        st.error("La validation n'a pas abouti.")
        st.caption(f"Détail technique : {type(exc).__name__}: {exc}")
        return
    if report["ok"]:
        st.success("Validation réussie : aucun écart sur les valeurs exactes.", icon="✅")
    else:
        st.error("Validation en échec : au moins une valeur exacte est en écart.", icon="❌")
    table(ui.validation_summary_rows(report))
    with st.expander("Détail des valeurs comparées"):
        table(ui.validation_item_rows(report), height=500)
    st.download_button("Rapport de validation (.html)", report["html"],
                       "VALIDATION_REPORT.html", "text/html", on_click="ignore")  # fmt: skip


def tab_downloads(downloads: list[ui.Download]) -> None:
    columns = st.columns(2)
    for i, d in enumerate(downloads):
        with columns[i % 2]:
            st.download_button(d.label, d.data, d.file_name, d.mime, key=f"dl_{d.file_name}",
                               on_click="ignore", icon=":material/download:",
                               width="stretch")  # fmt: skip
            st.caption(f"{d.file_name} · {ui.fr(len(d.data) / 1024)} Ko")


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #


def kpi_cards(s: StudyResult) -> None:
    cards = []
    for k in ui.kpis(s):
        state = {True: '<span class="hy-ok">✔ conforme</span>',
                 False: '<span class="hy-ko">✘ non conforme</span>', None: ""}[k.ok]  # fmt: skip
        cards.append(
            f'<div class="hy-card"><div class="hy-top"><span>{escape(k.label)}</span>{state}</div>'
            f'<div class="hy-val">{escape(k.value)} <small>{escape(k.unit)}</small></div>'
            f'<div class="hy-det">{escape(k.detail)}</div></div>'
        )
    st.html(f'<div class="hy-grid">{"".join(cards)}</div>')


def verdict(s: StudyResult) -> None:
    c = s.checks
    if not s.results["LOOP"]["converged"]:
        st.error("Le dimensionnement n'a pas convergé : les résultats ne sont pas exploitables.")
    if c.all_ok:
        st.success(f"Les {c.total} vérifications sont satisfaites.")
        return
    failed = [ui.translate(s.trace.get(i).title, "check_titles") for i in c.failed_ids]
    st.warning(f"{c.passed} vérifications sur {c.total} sont satisfaites. Non satisfaites :\n\n"
               + "\n".join(f"- {t}" for t in failed))  # fmt: skip


def main() -> None:
    st.set_page_config(page_title="Hydra Études – Château d'eau", page_icon="💧", layout="wide")
    st.html(CSS)
    with st.sidebar:
        values = project_form() or st.session_state.pop("ai_run", None)
    st.html('<div class="hy-head"><h1>Étude de château d\'eau en béton armé</h1>'
            "<p>Prototype de démonstration. Ne pas utiliser pour la construction.</p></div>")
    description_box()
    if values is not None:
        run(values)
    if "study" not in st.session_state:
        if values is None:
            st.info(
                "Complétez les données du projet à gauche, puis cliquez sur "
                "« Lancer l'étude ». Les valeurs de démonstration sont déjà remplies."
            )
        return
    study, downloads = st.session_state["study"]
    st.subheader(study.inputs.project_name)
    kpi_cards(study)
    verdict(study)
    tabs = st.tabs(["Hydraulique", "EPANET", "Structure", "Ferraillage", "Vérifications",
                    "Validation", "Téléchargements"])  # fmt: skip
    with tabs[0]:
        tab_hydraulics(study)
    with tabs[1]:
        tab_epanet(study)
    with tabs[2]:
        tab_structure(study)
    with tabs[3]:
        tab_steel(study)
    with tabs[4]:
        tab_checks(study)
    with tabs[5]:
        tab_validation()
    with tabs[6]:
        tab_downloads(downloads)


if __name__ == "__main__":
    main()
