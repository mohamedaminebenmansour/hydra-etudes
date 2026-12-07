"""View models of the Streamlit app: StudyResult -> French table rows and KPI cards.

No engineering calculation: values are read from the StudyResult / trace; only display
unit conversions, rounding and labels (config/ui_fr.yaml) happen here.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel, ValidationError

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m1b_epanet import EpanetError
from hydra_etudes.models import ProjectInput, StudyResult
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, run_study
from hydra_etudes.trace import is_cm2

Row = dict[str, Any]
OK_MARK, KO_MARK = "✔", "✘"
NBSP = " "  # narrow no-break space: French thousands separator

# Writers share outputs/<slug>/ and matplotlib.pyplot: one run at a time per process.
_RUN_LOCK = threading.Lock()


class Download(NamedTuple):
    label: str
    file_name: str
    mime: str
    data: bytes


class Kpi(BaseModel):
    label: str
    value: str
    unit: str
    detail: str
    ok: bool | None = None  # None = no acceptance criterion


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #


def fr(x: float, decimals: int = 0) -> str:
    """French number: fr(16041.06) -> '16 041', fr(4.083, 2) -> '4,08'."""
    return f"{x:,.{decimals}f}".replace(",", NBSP).replace(".", ",")


def input_text(name: str, value: Any) -> str:
    """French text of one ProjectInput value, without rounding: 1234.5 -> '1 234,5'."""
    if isinstance(value, str):
        ui = load_config("ui_fr")
        return {**ui["support_types"], **ui["column_foundations"]}.get(value, value)
    return fr(value, 6).rstrip("0").rstrip(",")


def input_rows(project: ProjectInput, assumptions: Sequence[str]) -> list[Row]:
    """Inputs read in a text, to confirm: `assumed` = demo default, absent from the text."""
    labels = load_config("ui_fr")["fields"]
    # the column geometry of a shaft project is a default value, used by no calculation
    unused = set() if project.support_type == "columns" else set(
        load_config("columns")["project_defaults"]
    )
    return [
        {"field": k, "label": labels[k], "text": input_text(k, v),
         "assumed": k in assumptions or k in unused}
        for k, v in project.model_dump().items()
    ]  # fmt: skip


def mark(ok: Any) -> str:
    return OK_MARK if ok else KO_MARK


def translate(text: str, group: str) -> str:
    """French text from the [regex, replacement] list `group`; unknown text is unchanged."""
    ui = load_config("ui_fr")
    for pattern, repl in ui[group]:
        m = re.fullmatch(pattern, text)
        if m:
            out = m.expand(repl)
            for en, label in ui["cases"].items():
                out = out.replace(en, label)
            return out
    return text


def input_errors(exc: ValidationError) -> list[str]:
    """French messages of an invalid ProjectInput."""
    return error_messages((e["loc"], e) for e in exc.errors())


def error_messages(errors: Iterable[tuple[Sequence[Any], Mapping[str, Any]]]) -> list[str]:
    """French messages of pydantic errors, given as (location in ProjectInput, error)."""
    ui = load_config("ui_fr")
    out = []
    for loc, e in errors:
        msg = ui["errors"].get(e["type"], ui["errors"]["default"]).format(**e.get("ctx", {}))
        out.append(f"{ui['fields'].get(loc[0], loc[0])} : {msg}" if loc else msg)
    return out


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def launch(
    p: ProjectInput, out_root: Path = DEFAULT_OUT_ROOT
) -> tuple[StudyResult, list[Download]]:
    """Run the study and read its files at once (a later run may overwrite them)."""
    with _RUN_LOCK:
        study = run_study(p, out_root)
        files = study.results["files"]
        downloads = [
            Download(label, Path(files[kind]).name, mime, Path(files[kind]).read_bytes())
            for kind, (label, mime) in load_config("ui_fr")["downloads"].items()
        ]
    return study, downloads


def run_error(exc: Exception) -> tuple[int, list[str]]:
    """(HTTP status, French messages) of a study that stopped: both apps say the same thing."""
    texts = load_config("ui_fr")["run_errors"]
    if isinstance(exc, NotImplementedError):
        return 501, [texts["columns"]]
    if isinstance(exc, PermissionError) and exc.filename:  # e.g. the note is open in Word
        return 409, [texts["file_open"].format(name=Path(exc.filename).name)]
    if isinstance(exc, EpanetError):
        return 422, [texts["epanet"], texts["detail"].format(error=exc)]
    detail = f"{type(exc).__name__}: {exc}"
    return 500, [texts["default"], texts["detail"].format(error=detail)]


def validation_report(refresh: bool = False, out_dir: Path = validation.OUTPUT_DIR) -> Row:
    """Content of validation.json + VALIDATION_REPORT.html; generated if missing."""
    path, page = out_dir / "validation.json", out_dir / "VALIDATION_REPORT.html"
    if refresh or not (path.is_file() and page.is_file()):
        with _RUN_LOCK:
            validation.write_outputs(validation.run(), out_dir)
    return {**json.loads(path.read_text(encoding="utf-8")), "html": page.read_bytes()}


# --------------------------------------------------------------------------- #
# KPI cards
# --------------------------------------------------------------------------- #


def kpis(st: StudyResult) -> list[Kpi]:
    r = st.results
    m1, epa, geo, cost = r["M1"], r["M1b"], r["M2"], r["M8"]
    fs = st.trace.get("M6.STAB.overturning")
    assert fs.check is not None and fs.check.rhs is not None
    governing = translate(fs.title, "check_titles").partition("(")[2].rstrip(")")
    ok = {s.id: s.ok for s in st.trace.checks()}
    return [
        Kpi(label="Volume utile", value=fr(geo["V_useful_m3"], 1), unit="m³",
            detail=f"Besoin calculé : {fr(m1['V_total_m3'])} m³", ok=ok["M1.CAP.check_volume"]),
        Kpi(label="Hauteur sous cuve", value=fr(geo["tower_height_m"], 1), unit="m",
            detail=f"Minimum : {fr(m1['levels']['Hs_m'], 1)} m · "
                   f"sommet : {fr(geo['z_top_m'], 1)} m",
            ok=ok["M1.LEV.check_height"]),
        Kpi(label="Pression minimale", value=fr(epa["worst_pressure_m"], 1), unit="mCE",
            detail=f"Minimum requis : {fr(epa['p_min_m'])} mCE · nœud {epa['worst_pressure_node']}",
            ok=ok["M1b.EPA.check_Pmin"]),
        Kpi(label="Pression maximale", value=fr(epa["max_pressure_m"], 1), unit="mCE",
            detail=f"Maximum admis : {fr(epa['p_max_m'])} mCE · nœud {epa['max_pressure_node']}",
            ok=ok["M1b.EPA.check_Pmax"]),
        Kpi(label="Renversement (FS)", value=fr(float(fs.value), 2), unit="",
            detail=f"Minimum requis : {fr(fs.check.rhs, 2)} · {governing}", ok=fs.ok),
        Kpi(label="Acier", value=fr(cost["steel_kg"]), unit="kg",
            detail=f"Coût : {fr(cost['cost_steel'])} {cost['currency']}"),
        Kpi(label="Béton", value=fr(cost["concrete_m3"], 1), unit="m³",
            detail=f"Coût : {fr(cost['cost_concrete'])} {cost['currency']}"),
        Kpi(label="Coût béton + acier", value=fr(cost["cost_total"]), unit=cost["currency"],
            detail="Prix unitaires de démonstration"),
    ]  # fmt: skip


# --------------------------------------------------------------------------- #
# Tables
# --------------------------------------------------------------------------- #


def hourly_rows(st: StudyResult) -> list[Row]:
    return [
        {
            "Heure": f"{h['hour']} h",
            "Consommation [%]": round(h["consumption_pct"], 2),
            "Apport [%]": round(h["supply_pct"], 2),
            "Excédent [%]": round(h["surplus_pct"], 2),
            "Déficit [%]": round(h["deficit_pct"], 2),
            "Cumul [%]": round(h["cumulative_pct"], 2),
        }
        for h in st.results["M1"]["hourly_table"]
    ]


def need_rows(st: StudyResult) -> list[Row]:
    m = st.results["M1"]
    items = (
        ("Population à l'horizon du projet", m["Pn"], 0, "hab"),
        ("Débit moyen journalier", m["Qmoy_j"], 1, "m³/j"),
        ("Débit maximal journalier, pertes comprises", m["Qmax_j_total"], 1, "m³/j"),
        ("Débit de pointe horaire, pertes comprises", m["Qp_total_m3_h"], 1, "m³/h"),
        ("Volume de régulation", m["V_reg_m3"], 1, "m³"),
        ("Réserve incendie", m["V_fire_m3"], 1, "m³"),
        ("Volume total nécessaire", m["V_total_m3"], 1, "m³"),
        ("Cote du trop-plein", m["levels"]["CTP_m"], 2, "m"),
    )
    return [{"Grandeur": a, "Valeur": f"{fr(v, d)} {u}"} for a, v, d, u in items]


def pipe_rows(st: StudyResult) -> list[Row]:
    roles = load_config("ui_fr")["pipe_roles"]
    return [
        {
            "Conduite": roles[p["role"]],
            "Matériau": p["material"],
            "Débit [L/s]": round(p["Q_m3_s"] * 1e3, 2),
            "DN [mm]": p["DN_mm"],
            "Vitesse [m/s]": round(p["V_m_s"], 2),
            "Perte de charge [m]": None if p["dH_m"] is None else round(p["dH_m"], 2),
        }
        for p in st.results["M1"]["pipes"]
    ]


def node_rows(st: StudyResult) -> list[Row]:
    e = st.results["M1b"]
    low = {n["id"]: n for n in e["nodes_min"]}
    return [
        {
            "Nœud": n["id"],
            "Cote [m]": round(n["elevation_m"], 2),
            "Demande en pointe [L/s]": round(n["demand_l_s"], 3),
            "Pression en pointe [mCE]": round(n["pressure_m"], 2),
            "Pression à faible demande [mCE]": round(low[n["id"]]["pressure_m"], 2),
            "Conforme": mark(
                all(x[k] for x in (n, low[n["id"]]) for k in ("p_min_ok", "p_max_ok"))
            ),
        }
        for n in e["nodes_peak"]
    ]


def link_rows(st: StudyResult) -> list[Row]:
    return [
        {
            "Conduite": x["id"],
            "Matériau": x["material"],
            "Longueur [m]": round(x["length_m"], 1),
            "DN [mm]": x["DN_mm"],
            "Débit [L/s]": round(x["flow_l_s"], 2),
            "Vitesse [m/s]": round(x["velocity_m_s"], 2),
            "Perte de charge [m/km]": round(x["headloss_m_per_km"], 2),
            "Conforme": mark(x["velocity_ok"]),
        }
        for x in st.results["M1b"]["links_peak"]
    ]


def tank_rows(st: StudyResult) -> list[Row]:
    return [
        {"Heure": h, "Niveau [m]": round(v, 2)} for h, v in st.results["M1b"]["tank_level_series"]
    ]


def nvm_rows(st: StudyResult, case: str) -> list[Row]:
    return [
        {
            "Combinaison": r["combination"],
            "Niveau z [m]": round(r["z_m"], 2),
            "N [kN]": round(r["N_kn"], 1),
            "V [kN]": round(r["V_kn"], 1),
            "M [kNm]": round(r["M_knm"], 1),
        }
        for r in st.results["M4"]["table"]
        if r["case"] == case
    ]


def steel_rows(st: StudyResult) -> list[Row]:
    return [
        {
            "Élément": translate(e["element"], "elements"),
            "Sollicitation": e["force"],
            "As calculé [cm²]": round(e["As_req_m2"] * 1e4, 2),
            "As minimal [cm²]": round(e["As_min_m2"] * 1e4, 2),
            "Barres": e["bars"]["label"],
            "As réel [cm²]": round(e["bars"]["As_prov_m2"] * 1e4, 2),
            "Acier [kg]": round(e["steel_kg"]),
            "Conforme": mark(e["checks_ok"]),
        }
        for m, key in (("M5", "elements"), ("M6", "steel"))
        for e in st.results[m][key]
    ]


def check_rows(st: StudyResult) -> list[Row]:
    """All the checks; steel areas in cm², small lengths in mm for display."""
    modules = load_config("ui_fr")["modules"]
    out = []
    for s in st.trace.checks():
        c = s.check
        assert c is not None
        unit, k = _display_unit(c.unit)
        if unit == "m" and all(x is not None and abs(x) < 0.1 for x in (c.lhs, c.rhs)):
            unit, k = "mm", 1e3
        out.append(
            {
                "État": mark(c.ok),
                "Module": modules.get(s.module, s.module),
                "Vérification": translate(s.title, "check_titles"),
                "Critère": c.criterion.replace("<=", "≤").replace(">=", "≥"),
                "Valeur": _sig(c.lhs, k),
                "Limite": _sig(c.rhs, k),
                "Unité": unit,
                "Marge [%]": None if c.margin_pct is None else round(c.margin_pct, 1),
                "Référence": s.reference,
                "Identifiant": s.id,
            }
        )
    return out


def _sig(x: float | None, k: float) -> float | None:
    """x * k with 4 significant figures (small displacements stay readable)."""
    return None if x is None else float(f"{x * k:.4g}")


def _display_unit(unit: str) -> tuple[str, float]:
    if unit in ("m2", "m2/m"):
        return unit.replace("m2", "cm²", 1), 1e4
    if is_cm2(unit):
        return unit.replace("cm2", "cm²"), 1.0
    return {"m3": "m³", "-": ""}.get(unit, unit), 1.0


def validation_summary_rows(report: Row) -> list[Row]:
    return [
        {
            "Référence": s["ref_id"],
            "Conformes [%]": None if s.get("skipped") else round(s["pct_green"]),
            "OK": s["counts"]["GREEN"],
            "Écarts": s["counts"]["RED"],
            "Source incohérente": s["counts"]["ORANGE"],
            "Non calculés": s["counts"]["GREY"],
            "Source": s.get("skipped") or s["source"],
        }
        for s in report["summaries"]
    ]


_RESULT_FR = {
    "GREEN": f"{OK_MARK} conforme",
    "RED": f"{KO_MARK} écart",
    "ORANGE": "source incohérente",
    "GREY": "non calculé",
    "INFO": "information",
}


def validation_item_rows(report: Row) -> list[Row]:
    def text(x: Any) -> str:
        if isinstance(x, int | float) and not isinstance(x, bool):
            return f"{x:.6g}".replace(".", ",")
        return "–" if x is None else str(x)

    return [
        {
            "Référence": i["ref_id"],
            "Bloc": i["block"],
            "Grandeur": i["key"],
            "Attendu": f"≥ {text(i['min'])}" if i.get("min") is not None
            else f"≤ {text(i['max'])}" if i["max"] is not None else text(i["expected"]),
            "Calculé": text(i["computed"]),
            "Écart [%]": None if i["diff_pct"] is None else round(i["diff_pct"], 2),
            "Résultat": _RESULT_FR[i["result"]],
        }
        for i in report["items"]
    ]
