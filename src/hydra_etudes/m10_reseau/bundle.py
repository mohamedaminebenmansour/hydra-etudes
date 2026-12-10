"""What the writers of the pipe study need: study, trace, names of the drawing, French verdicts.

Nothing is calculated here: the sentences repeat the values of the study and of its checks.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.equipment import KINDS, RealEquipment, real_from_meta
from hydra_etudes.m10_reseau.profile import ProfilePoint
from hydra_etudes.m10_reseau.scenarios import ProfileStudy
from hydra_etudes.trace import CalcStep, Trace, fmt_sig, pretty_ops, substitute

_CRITERION = re.compile(r"\s*(<=|>=|<|>)\s*")


@dataclass(frozen=True)
class Labels:
    """Names printed on the drawing (never used by a calculation)."""

    plan: str
    title: str
    start: str
    end: str


@dataclass(frozen=True)
class Structure:
    name: str
    label: str
    pk_m: float


@dataclass
class NetworkBundle:
    name: str  # CSV file name without .csv
    study: ProfileStudy
    trace: Trace
    labels: Labels
    structures: list[Structure]  # read on the drawing
    real: list[RealEquipment] | None  # ventouses and vidanges of the drawing; None: not available
    meta: Mapping[str, Any] | None
    date: str
    cfg: dict[str, Any] = field(repr=False)  # config/network_outputs.yaml
    # M14 (profil universel): depth review and optimised line; None for a plain M10 study. Written
    # by m14_profil.outputs into the Excel sheet, the DXF layer PROJET_OPTIMISE and the note.
    m14: Any = field(default=None, repr=False)

    @property
    def subtitle(self) -> str:
        """Title of the study from the type of pipe read on the drawing (refoulement...)."""
        note = self.cfg["note"]
        return note.get("subtitle_by_kind", {}).get(self.study.resolved.kind, note["subtitle"])

    @property
    def demo_head(self) -> bool:
        """H0 or Q is not confirmed: the heads and the pressures are DEMO values."""
        values = self.study.resolved.values
        return any(values[k].to_confirm for k in ("H0_m_ngt", "Q_l_s"))

    @property
    def failed(self) -> list[CalcStep]:
        return self.trace.failed_checks()

    @property
    def flagged(self) -> list[ProfilePoint]:
        """Surveyed points with a corrected or deduced value (text in source_note)."""
        pattern = re.compile(self.cfg["flagged_note_pattern"])
        return [p for p in self.study.profile.points if pattern.search(p.note)]


def make_bundle(
    name: str,
    study: ProfileStudy,
    steps: list[CalcStep],
    meta: Mapping[str, Any] | None,
    date: str,
    cfg: dict[str, Any] | None = None,
) -> NetworkBundle:
    cfg = cfg or load_config("network_outputs")
    lcfg, pipe, m = cfg["labels"], study.resolved.pipe, meta or {}
    given, defaults = lcfg["profiles"].get(name, {}), lcfg["defaults"]

    def pick(key: str, default: str) -> str:
        return str(given.get(key) or m.get(key) or default)

    trace = Trace()
    trace.add(*steps)
    return NetworkBundle(
        name=name, study=study, trace=trace,
        labels=Labels(
            plan=pick("plan", name),
            title=pick("title", defaults["title"].format(DE=pipe.DE_mm, PN=pipe.PN_bar)),
            start=pick("from", defaults["unknown"]), end=pick("to", defaults["unknown"]),
        ),
        structures=[
            Structure(name=str(s["name"]), label=str(s.get("label") or s["name"]),
                      pk_m=float(s["pk_approx_m"]))
            for s in m.get("structures", []) if s.get("pk_approx_m") is not None
        ],
        real=real_from_meta(meta), meta=meta, date=date, cfg=cfg,
    )  # fmt: skip


# --------------------------------------------------------------------------- #
# Numbers: levels need centimetres, where the trace shows 3 significant figures
# --------------------------------------------------------------------------- #


def number(x: Any, unit: str = "") -> str:
    """Metres: 2 decimals ("411.37"); other values: 2 decimals from 100, else 4 figures at most."""
    if isinstance(x, bool) or not isinstance(x, int | float):
        return str(x)
    if isinstance(x, int):
        return str(x)
    if unit == "m" or 100.0 <= abs(x) < 1e6:
        return f"{x:.2f}"
    text = fmt_sig(x, 4)
    return text.rstrip("0").rstrip(".") if "." in text else text


def with_unit(x: Any, unit: str) -> str:
    return f"{number(x, unit)} {unit}".rstrip(" -") if unit != "-" else number(x)


def substituted(s: CalcStep) -> str:
    """Formula of the step with its values, with enough digits to redo the subtraction."""
    if not s.inputs:
        return s.substituted
    return substitute(
        s.formula, {k: v if isinstance(v, str) else number(v) for k, v in s.inputs.items()}
    )


def check_numbers(s: CalcStep) -> str:
    """'P_min = -9.30 m ; limite : P_min ≥ -7.40 m'."""
    c = s.check
    assert c is not None
    if c.lhs is None or c.rhs is None:
        return pretty_ops(c.criterion)
    parts = _CRITERION.split(c.criterion, maxsplit=1)
    symbol, sense = (parts[0], parts[1]) if len(parts) == 3 else ("valeur", "<=")
    return pretty_ops(
        f"{symbol} = {with_unit(c.lhs, c.unit)} ; limite : {symbol} {sense} "
        f"{with_unit(c.rhs, c.unit)}"
    )


# --------------------------------------------------------------------------- #
# Sentences shared by the drawing, the workbook and the note
# --------------------------------------------------------------------------- #


def failures(b: NetworkBundle) -> list[str]:
    """One sentence per failed check; the water hammer ones give the closure time."""
    first = b.study.resolved.scenarios[0].id
    titles = {f".{r.scenario.id}.": f" ({r.scenario.title})" for r in b.study.results
              if r.scenario.id != first}  # fmt: skip

    def case(step_id: str) -> str:
        return next((t for key, t in titles.items() if key in step_id), "")

    out = [f"{s.title}{case(s.id)} : NON VÉRIFIÉ. {check_numbers(s)}" for s in b.failed]
    out += [closure_text(b, i) + case(f".{w.scenario_id}.")
            for i, w in enumerate(b.study.water_hammer) if not w.ok]  # fmt: skip
    return out


def closure_text(b: NetworkBundle, i: int) -> str:
    """Closure time of the calculation and shortest one that respects the limits."""
    w, given = b.study.water_hammer[i], b.study.resolved.values.get("T_ferm_s")
    how = "instantanée" if w.closure_time_s == 0 else f"en {w.closure_time_s:g} s"
    origin = given.label if given else "valeur DEMO – à confirmer"
    text = f"Coup de bélier calculé avec une fermeture de vanne {how} ({origin})"
    if w.T_min_s is None:
        return (f"{text} ; aucun temps de fermeture ne suffit : les limites sont déjà dépassées "
                "sans coup de bélier")  # fmt: skip
    if w.T_min_s == 0:
        return f"{text} ; aucun temps de fermeture minimal n'est nécessaire"
    first = ("" if b.study.results[i].ok
             else ", une fois corrigées les pressions en régime permanent")  # fmt: skip
    return (f"{text} ; temps de fermeture minimal à respecter : {w.T_min_s:.0f} s "
            f"(Michaud, fermeture linéaire){first}")  # fmt: skip


def verdict(b: NetworkBundle) -> str:
    """A pipe that is not read to its end is never announced as entirely satisfactory."""
    n, total = len(b.failed), len(b.trace.checks())
    texts = b.cfg["drawing"]["texts"]
    part = texts["read_part"] if b.study.resolved.incomplete else ""
    if n:
        return f"{texts['failed'].format(n=n)} sur {total}{part}"
    return f"{texts['all_ok']} ({total}){texts['with_demo'] if b.demo_head else ''}{part}"


def input_rows(b: NetworkBundle) -> list[tuple[str, float, str, str, str]]:
    """(name, value, unit, origin, 'à confirmer' or '') of DE, PN, Q, H0..."""
    names = {
        "DE_mm": "DE, diamètre extérieur", "PN_bar": "PN, classe de pression",
        "Q_l_s": "Q, débit", "H0_m_ngt": "H0, cote piézométrique amont (NGT)",
        "Hs_m_ngt": "Hs, cote statique amont maximale (NGT)",
        "T_ferm_s": "Temps de fermeture de la vanne",
    }  # fmt: skip
    values = b.study.resolved.values
    rows = [
        (title, values[k].value, values[k].unit, values[k].text,
         "à confirmer" if values[k].to_confirm else "")
        for k, title in names.items() if k in values
    ]  # fmt: skip
    if "T_ferm_s" not in values:
        rows.append((
            names["T_ferm_s"], b.study.water_hammer[0].closure_time_s, "s",
            "valeur DEMO – à confirmer (0 = fermeture instantanée)", "à confirmer",
        ))  # fmt: skip
    return rows


def criteria_rows(b: NetworkBundle) -> list[tuple[str, float, str, str]]:
    """(label, value, unit, config key) of the DEMO criteria."""
    crit, out = load_config("network_criteria"), []
    for key, label, unit in b.cfg["criteria"]:
        node: Any = crit
        for part in key.split("."):
            node = node[part]
        out.append((label, node, unit, f"network_criteria.{key}"))
    return out


def import_flags(b: NetworkBundle) -> list[str]:
    """Reservations on the profile itself: what the import of the drawing corrected or missed."""
    m, geo = b.meta or {}, b.study.geometry
    out = [f"Lecture du plan : {f}" for f in m.get("flags", [])]
    if not b.meta:
        out.append("Profil sans fichier meta.json : pas de compte rendu de lecture du plan, "
                   "équipements du plan non disponibles")  # fmt: skip
        if geo.missing_points:
            out.append(f"Numéros de point absents : {', '.join(map(str, geo.missing_points))}")
        if b.flagged:
            out.append("Valeurs corrigées ou déduites aux points : "
                       + ", ".join(str(p.point) for p in b.flagged))  # fmt: skip
    if b.study.resolved.incomplete:
        out.insert(0, b.cfg["drawing"]["texts"]["incomplete"])
    if geo.inconsistent_points:
        out.append("Profondeur imprimée incohérente avec les altitudes aux points : "
                   + ", ".join(map(str, geo.inconsistent_points)))  # fmt: skip
    return out


def equipment_rows(b: NetworkBundle) -> list[dict[str, Any]]:
    """Drawing and proposals on one list, by PK. A pair found by the comparison = one row."""
    pts, eq = b.study.profile.points, b.study.equipment
    matched = {(m.type, m.real_pk_m): m.proposed_pk_m for m in eq.comparison.matches} \
        if eq.comparison else {}  # fmt: skip
    proposals = {(p.type, p.pk_m): p for p in eq.proposals}
    rows = []
    for r in b.real or []:
        pk = matched.get((r.type, r.pk_m))
        rows.append({"type": r.type, "real_pk_m": r.pk_m, "proposal": proposals.pop((r.type, pk))
                     if pk is not None else None})  # fmt: skip
    rows += [{"type": p.type, "real_pk_m": None, "proposal": p} for p in proposals.values()]
    for row in rows:
        p, pk = row["proposal"], row["real_pk_m"]
        row["real_point"] = None if pk is None else min(pts, key=lambda q: abs(q.pk_m - pk)).point
        row["status"] = (
            "plan et proposition" if p and pk is not None
            else "proposition à examiner" if p and b.real is not None
            else "proposition" if p else "plan, sans proposition"
        )  # fmt: skip
    return sorted(rows, key=lambda r: (
        r["real_pk_m"] if r["real_pk_m"] is not None else r["proposal"].pk_m,
        KINDS.index(r["type"]),
    ))  # fmt: skip
