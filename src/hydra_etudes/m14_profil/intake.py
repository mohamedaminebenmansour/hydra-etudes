"""Project data of a pipe read from a drawing (spec_M14 §4): what the drawing cannot give is asked,
by type of pipe, one question at a time; never invented. PROTOTYPE - NOT FOR CONSTRUCTION.

- refoulement: pump head (HMT, m) or manometric level H0 (m NGT), flow Q (L/s or m3/h, unit
  checked), pump stop time or unknown -> DEMO flagged;
- gravity: upstream level H0 (m NGT), flow Q, closure time of the downstream valve.

Answers go to `override` of M10 (`scenarios.resolve`, same keys as `profiles.<name>` of
config/network_scenarios.yaml, origin owner | user) and may be saved in that file (`save_answers`).
An unknown answer is simply left out: M10 then takes its DEMO value with the « à confirmer »
wording; for a refoulement that DEMO value is never the gravity default « TN + 30 m ».
No LLM here: a model may only help to turn a sentence into an answer (the assistant of M12), the
numbers come from `parse_answer`, and the sentence echoed to the user is checked by the number guard
(`llm_guard.check`): a number that is not a value of the answers is never shown.

Units: SI inside (m, s; Q in L/s as M10 keeps it). The flow units and their factors are the table
of M13 (config/network_design.yaml units.flow_per_m3_s, `m13_reseau.units`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes import config as cfgmod
from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, make_step

SECTION = "M14 §4"
REF = "spec_M14 §4 ; config/profile_intake.yaml ; m13_reseau.units"
PipeKind = Literal["refoulement", "gravity"]
NUMBER = re.compile(r"^\s*([-+]?\d+(?:[.,]\d+)?)\s*(.*?)\s*$")
SAVE_KEYS = ("DE_mm", "PN_bar", "H0_m_ngt", "Q_l_s", "T_ferm_s")
ORIGIN_LABEL = {"owner": "donnée du maître d'ouvrage", "user": "valeur saisie"}
OTHER_KEYS = ("z_aspiration_m_ngt", "DE_mm", "PN_bar", "origin")


class IntakeError(ValueError):
    """An answer that cannot be used: French message(s) in `errors`."""

    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = list(errors)


class Question(BaseModel):
    """One question for the user (Studio assistant or terminal)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    text: str
    unit: str
    why: str
    demo_fallback: str  # what is used when the answer is unknown, flagged « à confirmer »
    choices: list[str] = Field(default_factory=list)


class Parsed(BaseModel):
    """One answer, read and converted to the unit of M10."""

    model_config = ConfigDict(extra="forbid")

    id: str
    value: float | None  # None = unknown
    unit: str
    typed: str
    origin: str
    detail: str = ""
    warnings: list[str] = Field(default_factory=list)


class IntakeResult(BaseModel):
    """Everything the answers of one pipe say."""

    model_config = ConfigDict(extra="forbid")

    name: str
    kind: PipeKind
    kind_known: bool  # False: the type is not read on the drawing and was not answered
    override: dict[str, Any]  # for scenarios.resolve
    parsed: dict[str, Parsed]
    unknown: list[str]  # ids answered « inconnu » or never answered: DEMO values (à confirmer)
    warnings: list[str] = Field(default_factory=list)
    echo: str = ""  # one French sentence, numbers checked by the number guard


# --------------------------------------------------------------------------- #
# Units (the rule of M13)
# --------------------------------------------------------------------------- #


def _cfg() -> dict[str, Any]:
    return load_config("profile_intake")


def flow_factors() -> dict[str, float]:
    """Units of a flow per m3/s (config/network_design.yaml, as m13_reseau.units.to_si)."""
    return {k: float(v) for k, v in load_config("network_design")["units"]["flow_per_m3_s"].items()}


def flow_unit(text: str) -> str | None:
    """Unit key of a typed unit ('m3/h', 'm³/h', 'l/s'); None if it is not a flow unit."""
    return _cfg()["flow"]["aliases"].get(re.sub(r"\s+", "", text.lower()))


def flow_to_l_s(value: float, unit: str) -> float:
    """A flow typed in `unit` -> L/s (ref_10 `units`: 29 m3/h = 8.0556 L/s)."""
    f = flow_factors()
    if unit not in f:
        raise IntakeError([_cfg()["messages"]["bad_unit"].format(
            unit=unit, id="Q_l_s", accepted=", ".join(f))])
    return value / f[unit] * f["L/s"]


def velocity_m_s(q_l_s: float, Di_m: float) -> float:
    """V = Q / A of the pipe (A = pi Di^2 / 4), the relation M10 uses for its default flow."""
    return q_l_s / 1000.0 / (math.pi * Di_m**2 / 4.0)


def _check_flow(q_l_s: float, typed_unit: str, Di_m: float | None) -> list[str]:
    """Warnings of the unit check: the velocity of the flow in the pipe must be plausible."""
    if Di_m is None or q_l_s <= 0:
        return []
    msg = _cfg()["messages"]
    lo, hi = _cfg()["flow"]["plausible_velocity_m_s"]
    v = velocity_m_s(q_l_s, Di_m)
    if lo <= v <= hi:
        return []
    typed_number = q_l_s / flow_to_l_s(1.0, typed_unit)
    for alt in flow_factors():
        if alt == typed_unit:
            continue
        v_alt = velocity_m_s(flow_to_l_s(typed_number, alt), Di_m)
        if lo <= v_alt <= hi:
            return [msg["velocity"].format(q=q_l_s, v=v, lo=lo, hi=hi, typed=typed_unit,
                                           alt=alt, v_alt=v_alt)]
    return [msg["velocity_ok_alt"].format(q=q_l_s, v=v, lo=lo, hi=hi)]


# --------------------------------------------------------------------------- #
# Reading one answer
# --------------------------------------------------------------------------- #


def is_unknown(raw: Any) -> bool:
    if isinstance(raw, Mapping):
        raw = raw.get("value")
    if raw is None:
        return True
    words = {w.lower() for w in _cfg()["unknown_words"]}
    return isinstance(raw, str) and raw.strip().lower() in words


def _number(raw: Any, qid: str) -> tuple[float, str]:
    """(value, unit text) of 29, '29', '29 m3/h', '8,5 L/s', {value, unit}."""
    bad = IntakeError([_cfg()["messages"]["bad_number"].format(raw=raw, id=qid)])
    if isinstance(raw, Mapping):
        return _number(raw["value"], qid)[0], str(raw.get("unit", ""))
    if isinstance(raw, bool):
        raise bad
    if isinstance(raw, int | float):
        return float(raw), ""
    m = NUMBER.match(str(raw))
    if not m:
        raise bad
    return float(m[1].replace(",", ".")), m[2]


def parse_answer(
    qid: str, raw: Any, *, Di_m: float | None = None, origin: str | None = None
) -> Parsed:
    """Read one answer. HMT_m / H0_m_ngt / z_aspiration_m_ngt (m), Q_l_s (flow, any unit of M13),
    T_ferm_s (s), type (refoulement | gravity). IntakeError (French) if it cannot be used."""
    cfg = _cfg()
    msg = cfg["messages"]
    origin = origin or (raw.get("origin") if isinstance(raw, Mapping) else None) or cfg["default_origin"]
    if origin not in cfg["origins"]:
        raise IntakeError([msg["bad_origin"].format(origin=origin)])
    typed = str(raw.get("value") if isinstance(raw, Mapping) else raw)
    if is_unknown(raw):
        return Parsed(id=qid, value=None, unit="", typed=typed, origin=origin)
    if qid == "type":
        text = typed.lower()
        if "refoul" in text or "pomp" in text:
            return Parsed(id=qid, value=1.0, unit="refoulement", typed=typed, origin=origin)
        if any(w in text for w in ("gravit", "adduction", "distribution")):
            return Parsed(id=qid, value=0.0, unit="gravity", typed=typed, origin=origin)
        raise IntakeError([msg["bad_type"].format(raw=typed)])
    value, unit_text = _number(raw, qid)
    if qid == "Q_l_s":
        warnings: list[str] = []
        unit = flow_unit(unit_text) if unit_text else None
        if unit_text and unit is None:
            raise IntakeError([msg["bad_unit"].format(unit=unit_text, id=qid,
                                                      accepted=", ".join(flow_factors()))])
        if unit is None:
            unit = cfg["flow"]["default_unit"]
            warnings.append(msg["no_unit"].format(unit=unit))
        q = flow_to_l_s(value, unit)
        warnings += _check_flow(q, unit, Di_m)
        detail = f"saisi : {value:g} {unit}" if unit != "L/s" else ""
        return Parsed(id=qid, value=q, unit="L/s", typed=typed, origin=origin, detail=detail,
                      warnings=warnings)
    si = {"HMT_m": "m", "H0_m_ngt": "m", "z_aspiration_m_ngt": "m", "T_ferm_s": "s"}.get(qid)
    if si is None:
        raise IntakeError([f"Question inconnue : {qid}."])
    if unit_text and unit_text.lower().replace(" ", "") not in (si, "mngt", "ngt", "sec"):
        raise IntakeError([msg["bad_unit"].format(unit=unit_text, id=qid, accepted=si)])
    low, high = cfg["ranges"][qid]
    if not low <= value <= high:
        raise IntakeError([msg["out_of_range"].format(id=qid, value=value, unit=si, low=low,
                                                      high=high)])
    return Parsed(id=qid, value=value, unit=si, typed=typed, origin=origin)


# --------------------------------------------------------------------------- #
# Questions, one at a time
# --------------------------------------------------------------------------- #


def question_ids(kind: PipeKind, kind_known: bool = True) -> list[str]:
    return ([] if kind_known else ["type"]) + list(_cfg()["order"][kind])


def _pump_stop_text(trip: dict) -> str:
    """How the stop time of a pump trip is set (review C2): Mendiluce or a fixed value."""
    if trip["stop_time_method"] == "fixed":
        return f"{trip['fixed_s']:g} s"
    return "par la formule de Mendiluce (T = C + K L V / (g Hm))"


def _demo_text(qid: str, kind: PipeKind) -> str:
    t = _cfg()["texts"][qid]
    d = load_config("network_scenarios")["defaults"]
    crit = load_config("network_criteria")["water_hammer"]
    text = t.get("demo") or t[f"demo_{kind}"]
    return text.format(
        head=d["refoulement_head_above_highest_ground_m"] if kind == "refoulement"
        else d["head_above_ground_m"],
        head_open=d["head_above_ground_open_m"], velocity=d["design_velocity_m_s"],
        pump_stop=_pump_stop_text(crit["pump_trip"]),
    )


def make_question(qid: str, kind: PipeKind) -> Question:
    t = _cfg()["texts"][qid]
    return Question(
        id=qid, text=t.get("question") or t[f"question_{kind}"], unit=t["unit"],
        why=t.get("why") or t[f"why_{kind}"], demo_fallback=_demo_text(qid, kind),
        choices=["refoulement", "gravitaire"] if qid == "type" else [],
    )


def _answered(qid: str, answers: Mapping[str, Any]) -> bool:
    return any(k in answers for k in (qid, *_cfg()["alternatives"].get(qid, [])))


def next_question(
    kind: PipeKind, answers: Mapping[str, Any], *, kind_known: bool = True
) -> Question | None:
    """The next question not answered yet (« inconnu » counts as answered); None when done. Only
    this question is shown: the assistant asks one at a time (spec_M14 §4)."""
    for qid in question_ids(kind, kind_known):
        if not _answered(qid, answers):
            return make_question(qid, kind)
    return None


def all_questions(kind: PipeKind, kind_known: bool = True) -> list[Question]:
    return [make_question(q, kind) for q in question_ids(kind, kind_known)]


def turn(
    kind: PipeKind, answers: Mapping[str, Any], text: str | None = None, *, kind_known: bool = True,
    Di_m: float | None = None,
) -> dict[str, Any]:
    """One turn of the dialogue of the Studio assistant: reads `text`, the answer to the question
    that was asked (a number with its unit, « inconnu »...), returns the new answers and the next
    question (None = all asked). An answer that cannot be used comes back as French messages and
    the same question is asked again."""
    answers = dict(answers)
    messages: list[str] = []
    q = next_question(kind, answers, kind_known=kind_known)
    if text is not None and q is not None:
        try:
            p = parse_answer(q.id, text, Di_m=Di_m)
            answers[q.id] = text if p.value is not None else "inconnu"
            messages += p.warnings
        except IntakeError as exc:
            messages += exc.errors
    nxt = next_question(kind, answers, kind_known=kind_known)
    return {"answers": answers, "messages": messages,
            "next_question": nxt.model_dump() if nxt else None, "done": nxt is None}


# --------------------------------------------------------------------------- #
# Answers of a whole pipe -> override of M10
# --------------------------------------------------------------------------- #


def split_answers(raw: Mapping[str, Any], names: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Answers file -> answers per profile name. Either one flat mapping (the answers of every
    profile), or one mapping per profile name; `"*"` holds answers common to all profiles."""
    known = {*_cfg()["texts"], *OTHER_KEYS, "H0_m_ngt", "HMT_m"}
    if raw and all(k in known for k in raw):
        return {n: dict(raw) for n in names}
    unknown = [str(k) for k in raw if k != "*" and k not in names]
    if unknown:
        raise IntakeError([_cfg()["messages"]["not_flat"].format(
            name="le fichier de réponses",
            keys=", ".join(unknown) + " (profils lus : " + ", ".join(names) + ")")])
    common = dict(raw.get("*") or {})
    return {n: {**common, **(raw.get(n) or {})} for n in names}


def read_answers_file(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise IntakeError([f"Fichier de réponses introuvable : {p}"])
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise IntakeError([f"Fichier de réponses illisible ({p.name}) : {exc}"]) from exc
    if not isinstance(data, dict):
        raise IntakeError([f"Fichier de réponses {p.name} : un dictionnaire est attendu."])
    return data


def _step(sid: str, title: str, formula: str, inputs: dict[str, float], value: float, unit: str,
          p: Parsed, note: str = "") -> CalcStep:
    label = ORIGIN_LABEL[p.origin]
    return make_step(f"M14.INTAKE.{sid}", title, formula, inputs, value, unit, REF,
                     section=SECTION, note=" ; ".join(t for t in (label, p.detail, note) if t))


def resolve_answers(
    name: str,
    answers: Mapping[str, Any],
    *,
    pipe_kind: str | None,
    tn_first_m: float,
    Di_m: float | None = None,
) -> tuple[IntakeResult, list[CalcStep]]:
    """Answers of pipe `name` -> override of M10, steps and warnings.

    pipe_kind: type read on the drawing (refoulement | gravity | None). tn_first_m: ground level at
    the first point, the suction level of the pump when none is given. Di_m: inside diameter, for
    the velocity check of the flow unit.
    """
    cfg = _cfg()
    msg = cfg["messages"]
    answers = dict(answers)
    origin = answers.pop("origin", None)
    bad = set(answers) - {*cfg["texts"], "z_aspiration_m_ngt", "H0_m_ngt", "DE_mm", "PN_bar"}
    if bad:
        raise IntakeError([msg["not_flat"].format(name=name, keys=", ".join(sorted(bad)))])
    parsed: dict[str, Parsed] = {}
    for qid, raw in answers.items():
        if qid not in ("DE_mm", "PN_bar"):
            parsed[qid] = parse_answer(qid, raw, Di_m=Di_m, origin=origin)

    kind_known = pipe_kind in ("refoulement", "gravity")
    kind: PipeKind = pipe_kind if kind_known else "gravity"  # type: ignore[assignment]
    t = parsed.get("type")
    if not kind_known and t is not None and t.value is not None:
        kind, kind_known = t.unit, True  # type: ignore[assignment]
    override: dict[str, Any] = {}
    steps: list[CalcStep] = []
    unknown: list[str] = []
    for qid in ("DE_mm", "PN_bar"):
        if qid in answers:
            override[qid] = {"value": float(answers[qid]), "origin": origin or cfg["default_origin"]}

    for qid in question_ids(kind, kind_known):
        p = parsed.get(qid)
        if qid == "type":
            if p is None or p.value is None:
                unknown.append("type")
        elif qid == "HMT_m":
            h0 = parsed.get("H0_m_ngt")
            if h0 is not None and h0.value is not None:  # manometric level given: no HMT needed
                override["H0_m_ngt"] = {"value": h0.value, "origin": h0.origin}
                steps.append(_step("H0", "Niveau manométrique au départ", "H0 = valeur donnée",
                                   {"H0": h0.value}, h0.value, "m", h0))
            elif p is None or p.value is None:
                unknown.append("HMT_m")
            else:
                asp = parsed.get("z_aspiration_m_ngt")
                if asp is not None and asp.value is not None:
                    z_asp, how = asp.value, "niveau d'aspiration donné"
                else:
                    z_asp, how = tn_first_m, msg["hmt_reference"].format(z=tn_first_m)
                h0v = z_asp + p.value
                override["H0_m_ngt"] = {"value": h0v, "origin": p.origin,
                                        "detail": f"HMT {p.value:g} m ; {how}"}
                steps.append(_step("H0", "Niveau manométrique au départ du refoulement",
                                   "H0 = z_aspiration + HMT",
                                   {"z_aspiration": z_asp, "HMT": p.value}, h0v, "m", p, how))
        elif p is None or p.value is None:
            unknown.append(qid)
        else:
            override[qid] = {"value": p.value, "origin": p.origin,
                             **({"detail": p.detail} if p.detail else {})}
            steps.append(_step(qid.split("_")[0], f"Donnée « {qid} » fournie", "valeur retenue",
                               {qid: p.value}, p.value, p.unit, p))
    warnings = [w for p in parsed.values() for w in p.warnings]
    if not kind_known:
        warnings.append(f"Type de conduite non lu et non donné : {_demo_text('type', 'gravity')}.")
    result = IntakeResult(name=name, kind=kind, kind_known=kind_known, override=override,
                          parsed=parsed, unknown=unknown, warnings=warnings)
    return result.model_copy(update={"echo": echo(result)}), steps


def echo(result: IntakeResult) -> str:
    """One sentence repeating the answers, checked by the number guard: every number written is a
    value of the answers (llm_guard.check). Falls back to a sentence without numbers."""
    from hydra_etudes import llm_guard

    # (words written, key of the JSON of the guard: the suffix _m gives the unit m, as in M12)
    words = {"H0_m_ngt": ("niveau amont", "niveau_amont_m", "m NGT"),
             "Q_l_s": ("débit", "debit_l_s", "L/s"), "T_ferm_s": ("durée d'arrêt", "duree_s", "s")}
    parts, data = [], {}
    for key, v in result.override.items():
        if key in words:
            label, jkey, unit = words[key]
            parts.append(f"{label} = {v['value']:.2f} {unit}")
            data[jkey] = round(v["value"], 2)
    if not parts:
        return "Aucune donnée fournie : valeurs DEMO, à confirmer."
    text = "J'ai compris : " + " ; ".join(parts) + "."
    try:
        if llm_guard.check(text, data).ok:
            return text
    except Exception:  # the guard never stops the dialogue
        pass
    return "J'ai compris vos réponses : elles sont reprises dans le tableau de confirmation."


def refoulement_default_is_not_gravity() -> bool:
    """ref_10 refoulement_never_takes_gravity_default, checked on the real code: M10 resolves a
    pumped main without pump head, and its H0 is the DEMO refoulement level (highest ground +
    head), never the gravity default (ground level of the first point + head), and flagged DEMO."""
    from hydra_etudes.m10_reseau import scenarios
    from hydra_etudes.m10_reseau.profile import Profile, ProfilePoint

    pts = [ProfilePoint(point=i + 1, pk_m=100.0 * i, tn_m=tn, projet_m=tn - 1.5, depth_m=1.5, note="")
           for i, tn in enumerate([100.0, 100.0, 110.0, 105.0])]
    resolved, _ = scenarios.resolve("verif", Profile(points=tuple(pts), level_reference="axis"), {"kind": "refoulement"})
    h0 = resolved.values["H0_m_ngt"]
    gravity = pts[0].tn_m + load_config("network_scenarios")["defaults"]["head_above_ground_m"]
    return h0.origin == "demo" and h0.to_confirm and abs(h0.value - gravity) > 1e-6


# --------------------------------------------------------------------------- #
# config/network_scenarios.yaml
# --------------------------------------------------------------------------- #


def save_answers(name: str, override: Mapping[str, Any], path: str | Path | None = None) -> Path:
    """Write the answers of `name` under `profiles:` of config/network_scenarios.yaml (or `path`).
    The rest of the file, comments included, is not changed; the entry of `name` is merged key by
    key with the entry that exists (a new answer replaces the old one of the same key)."""
    target = Path(path) if path else cfgmod.config_dir() / "network_scenarios.yaml"
    text = target.read_text(encoding="utf-8").replace("\r\n", "\n")
    data = yaml.safe_load(text) or {}
    new = dict((data.get("profiles") or {}).get(name) or {})
    for key in SAVE_KEYS:
        if key in override:
            v = override[key]
            new[key] = {"value": round(float(v["value"]), 6), "origin": v["origin"]}
    lines = [f"  {name}:"]
    for key, v in new.items():
        if isinstance(v, Mapping) and set(v) == {"value", "origin"}:
            lines.append(f"    {key}: {{value: {v['value']:g}, origin: {v['origin']}}}"
                         + ("   # DEMO: à confirmer avec le maître d'ouvrage" if v["origin"] == "demo" else ""))
        else:
            lines.append(f"    {key}: {yaml.safe_dump(v, default_flow_style=True).strip()}")
    block = "\n".join(lines) + "\n"
    own = re.search(rf"^  {re.escape(str(name))}:[^\n]*\n(?:(?:    |\s*#)[^\n]*\n)*", text, re.M)
    if own:
        text = text[: own.start()] + block + text[own.end():]
    else:
        sec = re.search(r"^profiles:[^\n]*\n(?:(?:[ \t]+|#)[^\n]*\n|\n)*", text, re.M)
        if sec is None:
            raise IntakeError([f"{target.name} : section « profiles: » absente."])
        head = text[: sec.end()].rstrip("\n") + "\n"
        text = head + block + text[sec.end():]
    target.write_text(text, encoding="utf-8", newline="\n")
    cfgmod.clear_cache()
    return target
