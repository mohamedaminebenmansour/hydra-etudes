"""Free AI assistant of the new-reservoir workflow (spec_M12_llm_gratuit). Not used by the engine.

The AI asks, organises and explains: it never calculates, never chooses a result number, never
decides a check.
- Intake: the questions of config/intake_reservoir.yaml, one group at a time; a free-text answer
  is read by the provider (ai_layer.ask) or by the rules; every value is checked against its
  question (type, choices, range) and a model's number must be written in the answer; a
  confirmation table is shown before any run.
- Explanation paragraphs, review sheet, chat: written from a compact JSON of the optimiser results
  only, then checked by the NUMBER GUARD (llm_guard.py). A text with a number absent from the
  JSON is replaced by the rules template, with the reason. A « what if » question gets a proposed
  input change and « Relancer », never a computed answer.
Every answer carries the provider and the model that wrote it (« ollama · llama3 », or
« règles intégrées »). Texts, prompts and words: config/ai.yaml `assistant`, French.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes import ai_layer, llm_guard, text_rules
from hydra_etudes.ai_layer import RULES, AiError, Reply
from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import intake

Ask = Callable[..., Reply]  # ai_layer.ask(provider, system, user, properties, required)
ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = ROOT / "data" / "demo"


def _cfg() -> dict[str, Any]:
    return load_config("ai")["assistant"]


class Answered(BaseModel):
    """Who wrote an answer: shown on every answer of the assistant."""

    provider: str = RULES
    model: str | None = None
    answered_by: str = ""
    notice: str | None = None  # French: why the rules answered, or model replaced
    elapsed_s: float = 0.0


def _who(provider: str, model: str | None, notice: str | None = None, t: float = 0.0) -> Answered:
    return Answered(provider=provider, model=model, notice=notice, elapsed_s=round(t, 2),
                    answered_by=ai_layer.answered_by(provider, model))  # fmt: skip


def _ask_model(
    provider: str | None, system: str, user: str, properties: Mapping[str, Any],
    required: Sequence[str], ask: Ask | None,
) -> tuple[Reply | None, str | None]:  # fmt: skip
    """(reply, notice). None = the rules answer (provider rules, unavailable or failing)."""
    provider = provider or ai_layer.configured()
    if provider == RULES:
        return None, None
    reason = ai_layer.unavailable(provider)
    if reason:
        return None, ai_layer.fallback_notice(provider, AiError([reason], 503))
    try:
        return (ask or ai_layer.ask)(provider, system, user, properties, list(required)), None
    except AiError as exc:
        return None, ai_layer.fallback_notice(provider, exc)


# --------------------------------------------------------------------------- #
# Intake: questions as data, answers in free text
# --------------------------------------------------------------------------- #


class IntakeReading(Answered):
    values: dict[str, Any] = {}  # question id -> value, checked against its question
    rejected: list[str] = []  # French: values not kept and why
    warnings: list[str] = []
    ignored: list[str] = []  # model values absent from the answer (question ids)


def question_groups() -> list[dict[str, Any]]:
    """Groups of config/intake_reservoir.yaml with their questions (for the dialogue)."""
    titles = {g["id"]: g["title"] for g in load_config("intake_reservoir")["groups"]}
    groups: dict[str, dict[str, Any]] = {}
    for q in intake.questions():
        g = groups.setdefault(q.group, {"id": q.group, "title": titles[q.group], "questions": []})
        g["questions"].append(q.model_dump(mode="json"))
    return list(groups.values())


def next_group(answers: Mapping[str, Any], asked: Sequence[str] = ()) -> dict[str, Any] | None:
    """First group not asked yet that has questions without answer, with these questions only."""
    for g in question_groups():
        if g["id"] in asked:
            continue
        missing = [q for q in g["questions"] if answers.get(q["id"]) in (None, "")]
        if missing:
            return {**g, "questions": missing}
    return None


def _units() -> list[tuple[re.Pattern[str], dict[str, float]]]:
    return [(re.compile(rf"\s*(?:{rx})(?![\w/^])"), {k: float(v) for k, v in m.items()})
            for rx, m in _cfg()["intake"]["units"]]  # fmt: skip


def read_rules(text: str) -> tuple[dict[str, Any], list[str]]:
    """Answers stated in `text`, read without AI: the rules of the text box (text_rules.py) for
    the fields they share with the questions, then words and units of config/ai.yaml. Returns
    (question id -> raw value, ids with several values)."""
    cfg = _cfg()["intake"]
    qs = {q.id: q for q in intake.questions()}
    found: dict[str, list[Any]] = {}

    def add(qid: str, value: Any) -> None:
        values = found.setdefault(qid, [])
        if value not in values:
            values.append(value)

    reading = text_rules.read(text)
    for field, value in reading.values.items():
        qid = cfg["from_text_rules"].get(field)
        if field == "support_type":
            value = cfg["support_to_type"].get(value)
        if qid and value is not None:
            add(qid, value)
    ambiguous = [cfg["from_text_rules"][f] for f in reading.ambiguous
                 if f in cfg["from_text_rules"]]  # fmt: skip

    raw = text_rules._clean(text)
    plain = text_rules._plain(raw)
    # numbers: the nearest word of a question whose unit fits the written unit
    words = cfg["words"]
    units = _units()
    number = re.compile(rf"(?<![\w.,'])(-\s?)?({text_rules.NUMBER})")
    for m in number.finditer(plain):
        if re.match(r"\s*(?:/|par\b)", plain[m.end() :]) and not re.match(
            r"\s*par (?:an|jour)", plain[m.end() :]
        ):
            continue
        fits: dict[str, float] | None = None
        for rx, by_unit in units:
            u = rx.match(plain, m.end())
            if u:
                fits = by_unit
                break
        if fits is None and re.match(r"\s*[a-z%]", plain[m.end() :]) and not re.match(
            r"\s*(?:et|ou|a|de|d'|du|pour|sur|par)\b", plain[m.end() :]
        ):
            continue  # an unknown unit: not one of these questions
        cands = {qid: w for qid, w in words.items() if qs[qid].type == "number"
                 and (fits is None or qs[qid].unit in fits)}  # fmt: skip
        breaks = [c.end() for c in text_rules.CLAUSE.finditer(plain, 0, m.start()) if c[0] != ":"]
        before = plain[breaks[-1] if breaks else 0 : m.start()]
        end = text_rules.CLAUSE.search(plain, m.end())
        after = plain[m.end() : end.start() if end else len(plain)]
        qid = text_rules._nearest(cands, before, after) if cands else None
        if qid is None and fits is not None:
            alone = [cfg["unit_alone"][u] for u in fits if u in cfg["unit_alone"]]
            qid = alone[0] if len(alone) == 1 else None
        if qid is None:
            continue
        value = text_rules._number(m[2], grouped=True)
        if value is None:
            continue
        value *= fits.get(qs[qid].unit, 1.0) if fits else 1.0
        add(qid, -round(value, 9) if m[1] else round(value, 9))
    for qid, rx in cfg["texts"].items():
        for m in re.finditer(rx, raw):
            add(qid, m[1].strip())
    for qid, choices in cfg["choices"].items():
        for value, rx in choices.items():
            if re.search(rx, plain):
                add(qid, value)
    values = {k: v[0] for k, v in found.items() if len(v) == 1}
    return values, sorted({*ambiguous, *(k for k, v in found.items() if len(v) > 1)})


def _properties(qs: Sequence[intake.Question]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for q in qs:
        if q.type == "number":
            out[q.id] = {"type": "number", "description": f"{q.text} [{q.unit}]"}
        elif q.type == "choice":
            out[q.id] = {"type": "string", "enum": list(q.choices), "description": q.text}
        else:
            out[q.id] = {"type": "string", "description": q.text}
    return out


def _intake_prompt(qs: Sequence[intake.Question]) -> str:
    cfg = _cfg()["intake"]
    lines = []
    for q in qs:
        choices = f" choix : {', '.join(q.choices)}" if q.choices else ""
        lines.append(cfg["question_line"].format(id=q.id, text=q.text, unit=q.unit,
                                                 choices=choices))  # fmt: skip
    return cfg["system_prompt"] + "\n" + "\n".join(lines)


def _support(value: float, unit: str, text: str) -> frozenset[int]:
    """Positions of the numbers of the answer that give a model's number (once multiplied by a
    factor of its unit)."""
    factors = [float(f) for f in _cfg()["intake"]["unit_factors"].get(unit, [1])]
    return frozenset(
        i for i, w in enumerate(llm_guard.written_numbers(text))
        if any(abs(w.value * f - abs(value)) <= 1e-9 * max(1.0, abs(value)) + 1e-12
               for f in factors)
    )  # fmt: skip


def _stated(value: float, unit: str, text: str) -> bool:
    """A model's number is written in the answer (once multiplied by a factor of its unit)."""
    return bool(_support(value, unit, text))


def _shared_numbers(
    values: dict[str, Any], by_id: Mapping[str, intake.Question], text: str,
    rules: Mapping[str, Any],
) -> tuple[list[str], list[str]]:  # fmt: skip
    """Model numbers that share fewer written numbers than questions (« sol à 2 bars » given to
    the soil and to the minimum pressure). In such a group only the questions the rules read with
    the same value keep it. Returns (question ids set aside, French warnings)."""
    groups: dict[frozenset[int], list[str]] = {}
    for qid, v in values.items():
        q = by_id[qid]
        if q.type == "number" and isinstance(v, int | float) and not isinstance(v, bool):
            s = _support(float(v), q.unit, text)
            if s:
                groups.setdefault(s, []).append(qid)
    written = llm_guard.written_numbers(text)
    dropped: list[str] = []
    warnings: list[str] = []
    for s, ids in groups.items():
        if len(ids) <= len(s):
            continue
        keep = [q for q in ids if isinstance(rules.get(q), int | float)
                and abs(float(rules[q]) - float(values[q])) <= 1e-9 * max(1.0, abs(values[q]))][
            : len(s)
        ]  # fmt: skip
        out = [q for q in ids if q not in keep]
        dropped += out
        warnings.append(_cfg()["intake"]["shared"].format(
            number=" / ".join(written[i].text for i in sorted(s)), ids=", ".join(ids),
            dropped=", ".join(out)))  # fmt: skip
    return dropped, warnings


def _in_answer(q: intake.Question, raw: Any, text: str, rules: Mapping[str, Any]) -> bool:
    """A model's value is in the answer: a number written there, a choice whose value, label or
    rules words are there, a text found there. Models in JSON mode tend to fill every field."""
    if q.type == "number":
        try:
            return _stated(float(raw), q.unit, text)
        except (TypeError, ValueError):
            return True  # not a number: refused by the question check, with its reason
    plain = text_rules._plain(text_rules._clean(text))
    value = text_rules._plain(str(raw)).strip()
    if q.type == "choice":
        label = text_rules._plain(q.choices.get(str(raw), "")).split(" (")[0].strip()
        return rules.get(q.id) == str(raw) or any(
            len(w) >= 2 and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", plain) for w in (value, label)
        )
    return len(value) >= 2 and value in plain


def extract(text: str, provider: str | None = None, ask: Ask | None = None) -> IntakeReading:
    """Answers of the questionnaire stated in a free-text answer. Nothing is run. The provider of
    config/ai.yaml reads it, or the rules when it cannot (notice). A model's value that is not in
    the answer is ignored (one warning); a value out of its question's range is refused."""
    cfg = _cfg()["intake"]
    qs = intake.questions()
    by_id = {q.id: q for q in qs}
    reply, notice = _ask_model(provider, _intake_prompt(qs), text, _properties(qs), [], ask)
    warnings: list[str] = []
    rejected: list[str] = []
    ignored: list[str] = []
    rules: dict[str, Any] = {}
    if reply is not None:
        raw = {k: v for k, v in reply.data.items() if v not in (None, "")}
        who = _who(reply.provider, reply.model, reply.notice, reply.elapsed_s)
        rules = read_rules(text)[0]
    else:
        raw, ambiguous = read_rules(text)
        who = _who(RULES, None, notice)
        warnings += [cfg["ambiguous"].format(question=by_id[q].text) for q in ambiguous]
    values: dict[str, Any] = {}
    for key, value in raw.items():
        q = by_id.get(key)
        if q is None:
            warnings.append(cfg["unknown"].format(key=key))
            continue
        if reply is not None and not _in_answer(q, value, text, rules):
            ignored.append(key)
            continue
        checked, err = intake.check_answer(q, value)
        if err:
            rejected.append(err)
            continue
        values[key] = checked
    if ignored:
        warnings.append(cfg["ignored"].format(ids=", ".join(ignored)))
    if reply is not None:  # one written number, several questions: set aside (own warning)
        shared, shared_warnings = _shared_numbers(values, by_id, text, rules)
        for key in shared:
            del values[key]
        ignored += shared
        warnings += shared_warnings
    return IntakeReading(values=values, rejected=rejected, warnings=warnings, ignored=ignored,
                         **who.model_dump())  # fmt: skip


def confirmation_table(answers: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Every question with its value and origin, DEMO defaults listed (« hypothèses retenues »),
    and the reservoir_project.yaml content to confirm. Never runs anything.

    `answers`: question id -> {value, origin (user | owner | plan | demo), source}."""
    qs = {q.id: q for q in intake.questions()}
    icfg = load_config("intake_reservoir")
    raw: dict[str, Any] = {"format": icfg["file"]["format"]}
    for qid, a in answers.items():
        if qid in qs and a.get("value") not in (None, ""):
            raw.setdefault(qs[qid].group, {})[qid] = {
                "value": a["value"], "origin": a.get("origin", "user"),
                "source": a.get("source", ""),
            }  # fmt: skip
    titles = {g["id"]: g["title"] for g in icfg["groups"]}
    try:
        project, _ = intake.parse(raw)
    except ValueError as exc:
        return {"rows": [], "errors": [str(exc)], "project_yaml": raw, "confirmed": False,
                "message": _cfg()["intake"]["confirm"]}  # fmt: skip
    rows = [
        {"group": titles[a.group], "id": a.id, "question": a.text, "value": a.display,
         "origin": a.label, "source": a.source, "to_confirm": a.to_confirm,
         "hypothese": a.default_used}
        for a in project.answers.values()
    ]  # fmt: skip
    return {
        "rows": rows,
        "assumptions": intake.assumptions_table(project),
        "errors": [],
        "project_yaml": raw,
        "confirmed": False,
        "message": _cfg()["intake"]["confirm"],
    }


def intake_turn(
    text: str, answers: Mapping[str, Mapping[str, Any]] | None = None, asked: Sequence[str] = (),
    provider: str | None = None, ask: Ask | None = None,
) -> dict[str, Any]:  # fmt: skip
    """One turn of the dialogue: read the answer, merge it, the table to confirm, the next group."""
    cfg = _cfg()["intake"]
    reading = extract(text, provider, ask) if text.strip() else None
    merged = {k: dict(v) for k, v in (answers or {}).items()}
    if reading is not None:
        source = cfg["origin_read"].format(by=reading.answered_by)
        for qid, value in reading.values.items():
            merged[qid] = {"value": value, "origin": "user", "source": source}
    nxt = next_group({k: v.get("value") for k, v in merged.items()}, asked)
    return {
        "reading": reading.model_dump(mode="json") if reading else None,
        "answers": merged,
        "table": confirmation_table(merged),
        "next_group": nxt,
        "message": cfg["done"] if nxt is None else None,
        **(reading or _who(RULES, None)).model_dump(include=set(Answered.model_fields)),
    }


# --------------------------------------------------------------------------- #
# Compact results JSON (input of every text written by a model)
# --------------------------------------------------------------------------- #


def _r(v: Any) -> Any:
    """Short value for the compact JSON: integers for large values, else 4 significant digits."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return v
    if isinstance(v, int) or abs(v) >= 1000:
        return round(v)
    return float(f"{v:.4g}")


def _variant(row: Mapping[str, Any], types: Mapping[str, str]) -> dict[str, Any]:
    return {
        "rang": row.get("rang"),
        "type": types.get(row["type"], row["type"]),
        "premier_etablissement_tnd": _r(row["premier_etablissement"]),
        "cout_global_tnd": _r(row["cout_global"]),
        "cout_par_m3_tnd": _r(row["cout_par_m3"]),
        "marge_min_pct": _r(row["marge_min_pct"]),
        "marge_min_verification": row["marge_min_verification"],
        "diametre_m": _r(row["D_m"]),
        "hauteur_eau_m": _r(row["Hw_m"]),
        "beton_m3": _r(row["beton_m3"]),
        "acier_kg": _r(row["acier_kg"]),
        "parametres": {k: _r(v) for k, v in row["parametres"].items()},
        "dimensions": {k: _r(v) for k, v in row["dimensions_finales"].items()},
    }


def compact(results: Mapping[str, Any], project: intake.ReservoirProject | None = None) -> dict:
    """The few values a model may read (never the trace): project, counts, finalists, cheapest
    per type, rejections, demo comparison, sensitivity, inputs. Keys end with their unit."""
    ecfg = _cfg()["explain"]
    types = ecfg["types"]
    p = results["projet"]
    demo = results.get("comparaison_demo") or {}
    out: dict[str, Any] = {
        "projet": {
            "nom": p["nom"],
            "volume_m3": _r(p["volume_m3"]),
            "types_retenus": [types.get(t, t) for t in p["types_retenus"]],
            "types_faisables": [types.get(t, t) for t in p["types_faisables"]],
        },
        "devise": results["devise"],
        "classement_par": results["classement_par"],
        "nombre": {
            "variantes": results["nombre"]["variantes"],
            "conformes": results["nombre"]["conformes"],
            "rejetees": results["nombre"]["rejetees"],
            "finalistes": len(results["finalistes"]),
        },
        "finalistes": [_variant(r, types) for r in results["finalistes"]],
        "moins_chere_par_type": {
            types.get(t, t): {"rang": r["rang"], "cout_global_tnd": _r(r["cout_global"]),
                              "premier_etablissement_tnd": _r(r["premier_etablissement"])}
            for t, r in results["moins_chere_par_type"].items() if r
        },  # fmt: skip
        "rejets_par_motif": dict(results["rejets_par_motif"]),
        "dimensionnement_demo": {
            "premier_etablissement_tnd": _r(demo.get("first_cost")),
            "cout_global_tnd": _r(demo.get("lifecycle_cost")),
            "conforme": demo.get("demo_variant_compliant"),
            "motif": demo.get("demo_variant_reason"),
            "economie_du_premier_pct": _r(demo.get("saving_pct")),
        }
        if demo
        else None,
        "sensibilite": [
            {"finaliste": s["finalist"], "cas": s["label"], "verifie": s["passes"],
             "variation_cout_pct": _r(s["change_pct"])}
            for s in results.get("sensibilite", [])
        ],  # fmt: skip
    }
    if project is not None:
        suffix = _cfg()["guard"]["question_suffix"]
        entrees: dict[str, Any] = {}
        for a in project.answers.values():
            if isinstance(a.value, int | float) and not isinstance(a.value, bool):
                s = suffix.get(a.unit, "")
                entrees[a.id if a.id.endswith(s) else a.id + s] = _r(a.value)
        out["entrees"] = entrees
        out["valeurs_demo"] = [a.id for a in project.answers.values() if a.origin == "demo"]
    return out


# --------------------------------------------------------------------------- #
# Paragraphs: model text checked by the NUMBER GUARD, or the rules template
# --------------------------------------------------------------------------- #


class Paragraph(Answered):
    kind: str
    title: str
    text: str
    label: str  # « Texte rédigé par l'assistant IA – à relire » or the rules label
    source: str  # ia | regles
    rejected_numbers: list[str] = []
    reason: str | None = None  # French: why the model text was replaced


def fr(v: Any) -> str:
    """French writing of a value of the compact JSON (thousands with a space, decimal comma)."""
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, str):
        return v
    a = abs(v)
    if float(v).is_integer() or a >= 100:
        s = f"{round(v):,}".replace(",", " ")
    elif a >= 10:
        s = f"{v:.1f}"
    elif a >= 1:
        s = f"{v:.2f}"
    else:
        s = f"{v:.3g}"
    return s.replace(".", ",")


def _fields(c: Mapping[str, Any]) -> dict[str, str]:
    """Values of the rules templates, all from the compact JSON."""
    e = _cfg()["explain"]
    n = c["nombre"]
    f: dict[str, str] = {
        "nom": c["projet"]["nom"], "volume": fr(c["projet"]["volume_m3"]),
        "types_faisables": ", ".join(c["projet"]["types_faisables"]),
        "variantes": fr(n["variantes"]), "conformes": fr(n["conformes"]),
        "rejetees": fr(n["rejetees"]),
        "classement": e["ranking"].get(c["classement_par"], c["classement_par"]),
        "rejets": ", ".join(f"{k} {fr(v)}" for k, v in c["rejets_par_motif"].items())
        or e["kinds"]["vigilance"]["none"],
    }  # fmt: skip
    fins = c["finalistes"]
    if fins:
        b = fins[0]
        f.update(type1=b["type"], D1=fr(b["diametre_m"]), Hw1=fr(b["hauteur_eau_m"]),
                 beton1=fr(b["beton_m3"]), acier1=fr(b["acier_kg"]),
                 cg1=fr(b["cout_global_tnd"]), pe1=fr(b["premier_etablissement_tnd"]),
                 cm3_1=fr(b["cout_par_m3_tnd"]), marge1=fr(b["marge_min_pct"]),
                 verif1=b["marge_min_verification"])  # fmt: skip
    f["liste"] = "; ".join(
        e["kinds"]["comparaison"]["item"].format(rang=fr(x["rang"]), type=x["type"],
                                        cg=fr(x["cout_global_tnd"]), marge=fr(x["marge_min_pct"]))
        for x in fins
    )  # fmt: skip
    d = c.get("dimensionnement_demo")
    j = e["kinds"]["justification"]
    f["demo"] = (
        j["demo"].format(
            demo_cg=fr(d["cout_global_tnd"]),
            demo_conf=j["demo_ok"] if d["conforme"] else j["demo_ko"].format(motif=d["motif"]),
        )
        if d and d.get("cout_global_tnd") is not None
        else ""
    )
    v = e["kinds"]["vigilance"]
    failing = [s for s in c["sensibilite"] if not s["verifie"]]
    f["sens"] = "; ".join(
        v["sens_item"].format(finaliste=fr(s["finaliste"]), cas=s["cas"], etat=v["sens_ko"],
                              variation=fr(s["variation_cout_pct"]))
        for s in failing
    ) or v["none"]  # fmt: skip
    for k, val in c.get("revue", {}).items():
        f[k] = fr(val)
    return f


def rules_text(kind: str, c: Mapping[str, Any]) -> str:
    k = _cfg()["explain"]["kinds"][kind]
    # no compliant variant: no finalist to describe (template_none of the kinds that need one)
    template = k["template_none"] if not c["finalistes"] and "template_none" in k else k["template"]
    return re.sub(r"\s+", " ", template.format(**_fields(c))).strip()


def _model_text(reply: Reply) -> str | None:
    text = reply.data.get("texte")
    return text.strip() if isinstance(text, str) and text.strip() else None


def guarded(
    kind: str, title: str, c: Mapping[str, Any], reply: Reply | None, notice: str | None,
    fallback: str,
) -> Paragraph:  # fmt: skip
    """The model text if every number is in `c`, else `fallback` (rules) with the reason."""
    a = _cfg()
    if reply is not None:
        text = _model_text(reply)
        who = _who(reply.provider, reply.model, reply.notice, reply.elapsed_s)
        if text is None:
            reason = a["explain"]["invalid"]
            return Paragraph(kind=kind, title=title, text=fallback, label=a["label_rules"],
                             source="regles", reason=reason,
                             **_who(RULES, None, reason, reply.elapsed_s).model_dump())  # fmt: skip
        g = llm_guard.check(text, c)
        if g.ok:
            return Paragraph(kind=kind, title=title, text=text, label=a["label_ai"], source="ia",
                             **who.model_dump())  # fmt: skip
        reason = a["explain"]["rejected"].format(numbers=", ".join(g.rejected))
        return Paragraph(kind=kind, title=title, text=fallback, label=a["label_rules"],
                         source="regles", rejected_numbers=g.rejected, reason=reason,
                         **_who(RULES, None, f"{who.answered_by} : {reason}",
                                reply.elapsed_s).model_dump())  # fmt: skip
    return Paragraph(kind=kind, title=title, text=fallback, label=a["label_rules"],
                     source="regles", **_who(RULES, None, notice).model_dump())  # fmt: skip


def paragraph(
    kind: str, c: Mapping[str, Any], provider: str | None = None, ask: Ask | None = None
) -> Paragraph:
    """One paragraph of the note (presentation, justification, comparaison, vigilance, revue)."""
    e = _cfg()["explain"]
    k = e["kinds"][kind]
    user = e["user"].format(title=k["title"], instruction=k["instruction"],
                            json=json.dumps(c, ensure_ascii=False))  # fmt: skip
    props = {"texte": {"type": "string"}}
    reply, notice = _ask_model(provider, e["system_prompt"], user, props, ["texte"], ask)
    return guarded(kind, k["title"], c, reply, notice, rules_text(kind, c))


def explain(
    c: Mapping[str, Any], kinds: Sequence[str] | None = None, provider: str | None = None,
    ask: Ask | None = None,
) -> list[Paragraph]:  # fmt: skip
    return [paragraph(k, c, provider, ask) for k in (kinds or _cfg()["explain"]["order"])]


# --------------------------------------------------------------------------- #
# Review sheet for the engineer
# --------------------------------------------------------------------------- #


def review(
    results: Mapping[str, Any], steps: Sequence[Mapping[str, Any]],
    project: intake.ReservoirProject | None = None, provider: str | None = None,
    ask: Ask | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Smallest margins of the chosen variant (trace), DEMO values to confirm, risks covered by a
    rule only (no calculation), questions to the owner; one paragraph through the guard."""
    rcfg = _cfg()["review"]
    checks = [s for s in steps if s.get("check") and s["check"].get("margin_pct") is not None
              and not s["id"].startswith(tuple(rcfg["margins_exclude"]))]  # fmt: skip
    checks.sort(key=lambda s: s["check"]["margin_pct"])
    margins = [{"id": s["id"], "titre": s["title"], "marge_pct": s["check"]["margin_pct"],
                "ok": s["check"]["ok"]} for s in checks[: int(rcfg["n_margins"])]]  # fmt: skip
    demo_values = (
        [{"id": a.id, "question": a.text, "valeur": a.display, "source": a.source}
         for a in project.answers.values() if a.origin == "demo"]
        if project is not None else []
    )  # fmt: skip
    risks = [{"id": s["id"], "titre": s["title"], "note": s.get("note", "")} for s in steps
             if s["id"].startswith(rcfg["rule_prefix"]) and not s.get("check")
             and rcfg["rule_marker"] in s["title"]]  # fmt: skip
    c = compact(results, project)
    c["revue"] = {
        "n_marges": len(margins),
        "marge_min_pct": _r(margins[0]["marge_pct"]) if margins else None,
        "n_demo": len(demo_values),
        "n_regles": len(risks),
        "verif_min": margins[0]["id"] if margins else None,
    }
    para = paragraph("revue", c, provider, ask) if margins else None
    return {
        "marges": margins,
        "valeurs_demo": demo_values,
        "risques_regles": risks,
        "questions": list(rcfg["questions"]),
        "paragraphe": para.model_dump(mode="json") if para else None,
    }


# --------------------------------------------------------------------------- #
# Chat: answers from the results; a « what if » = proposed change + Relancer
# --------------------------------------------------------------------------- #


def chat(
    question: str, c: Mapping[str, Any], provider: str | None = None, ask: Ask | None = None
) -> dict[str, Any]:
    ch = _cfg()["chat"]
    plain = text_rules._plain(question)
    if re.search(ch["what_if"], plain):
        reading = extract(question, provider, ask)
        qs = {q.id: q for q in intake.questions()}
        entrees = c.get("entrees", {})
        changes = []
        for qid, value in reading.values.items():
            current = next((v for k, v in entrees.items() if k.startswith(qid)), None)
            changes.append({"id": qid, "question": qs[qid].text.rstrip(" ?"), "actuel": current,
                            "propose": value, "unite": qs[qid].unit})  # fmt: skip
        if changes:
            text = ch["proposal"].format(changes="; ".join(
                ch["change"].format(question=x["question"],
                                    current=fr(x["actuel"]) if x["actuel"] is not None
                                    else ch["unknown_current"],
                                    proposed=f"{fr(x['propose'])} {x['unite']}".rstrip(" -"))
                for x in changes))  # fmt: skip
        else:
            text = ch["nothing"]
        return {
            "text": text, "label": _cfg()["label_rules"], "source": "regles",
            "proposal": changes or None, "action": ch["action"] if changes else None,
            "rejected": reading.rejected,
            **reading.model_dump(include=set(Answered.model_fields)),
        }  # fmt: skip
    kind = next((k for k, rx in ch["intents"].items() if re.search(rx, plain)), "presentation")
    user = ch["user"].format(question=question, json=json.dumps(c, ensure_ascii=False))
    props = {"texte": {"type": "string"}}
    reply, notice = _ask_model(provider, ch["system_prompt"], user, props, ["texte"], ask)
    p = guarded(kind, question, c, reply, notice, rules_text(kind, c))
    return {"text": p.text, "label": p.label, "source": p.source, "proposal": None,
            "action": None, "rejected": p.rejected_numbers, "reason": p.reason,
            **p.model_dump(include=set(Answered.model_fields))}  # fmt: skip


# --------------------------------------------------------------------------- #
# Files of a study (outputs/nouveau-reservoir-<name>/)
# --------------------------------------------------------------------------- #


def study_files(out_root: Path, name: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """results.json and the steps of trace.json of an optimiser run (FileNotFoundError)."""
    from hydra_etudes.m12_reservoir.optimise_outputs import FILES, PREFIX

    if not re.fullmatch(rf"{PREFIX}[a-z0-9-]+", name):
        raise ValueError(name)
    folder = Path(out_root) / name
    results = json.loads((folder / FILES["results"]).read_text(encoding="utf-8"))
    trace = folder / FILES["trace"]
    steps = json.loads(trace.read_text(encoding="utf-8"))["steps"] if trace.is_file() else []
    return results, steps


def demo_project_for(name: str, demo_dir: Path = DEMO_DIR) -> intake.ReservoirProject | None:
    """The reservoir_project.yaml of data/demo whose output folder is `name` (else None)."""
    from hydra_etudes.m12_reservoir.optimise_outputs import folder_name

    for path in sorted(demo_dir.glob("*.yaml")):
        if folder_name(path) == name:
            try:
                return intake.load(path)[0]
            except (ValueError, OSError):
                return None
    return None
