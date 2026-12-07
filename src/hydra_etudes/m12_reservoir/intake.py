"""Intake of a new reservoir (spec_M12_nouveau_reservoir §0 step 1, spec_M12_llm_gratuit §2).
PROTOTYPE, not for construction.

The questions are data (config/intake_reservoir.yaml): this module holds no question text.
`reservoir_project.yaml` gives the answers by group, each one sourced like the M10 inputs:

    besoin:
      population: {value: 900, origin: demo, source: "village synthétique"}
      dotation_l_j: 120          # a plain value = origin user (« valeur saisie »)

`load(path)` / `parse(raw)` validate every answer against its question (type, choices, range;
unknown question or out of range = ValueError in French, every problem listed at once). A question
not answered takes its DEMO default (origin demo) and is listed in `assumptions` (« hypothèses
retenues »); a required question without answer and without default is an error. Each value is a
CalcStep M12.IN.<id> (section 12.1) whose note gives its origin.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import get, load_config
from hydra_etudes.trace import CalcStep, make_step

SECTION = "12.1"
REF = "spec_M12 §0 étape 1 ; config/intake_reservoir.yaml"
Origin = Literal["user", "owner", "plan", "demo"]
Value = float | int | str


class Question(BaseModel):
    """One question of config/intake_reservoir.yaml, defaults and ranges resolved."""

    model_config = ConfigDict(frozen=True)

    id: str
    group: str
    text: str
    type: Literal["number", "choice", "text"]
    unit: str
    integer: bool = False
    required: bool
    default: Value | None = None
    default_ref: str = ""  # where the default comes from (config key)
    min: float | None = None
    max: float | None = None
    choices: dict[str, str] = {}  # value -> French label
    why: str
    used_by: str


class Answer(BaseModel):
    """One answer and where it comes from (the M10 `Sourced`, with a text value allowed)."""

    model_config = ConfigDict(frozen=True)

    id: str
    group: str
    text: str  # the question
    value: Value | None
    unit: str
    origin: Origin
    label: str  # French wording of the origin
    to_confirm: bool
    source: str = ""
    default_used: bool = False

    @property
    def display(self) -> str:
        if self.value is None:
            return "non renseigné"
        v = f"{self.value:g}" if isinstance(self.value, float) else str(self.value)
        return f"{v} {self.unit}".rstrip() if self.unit != "-" else v


class ReservoirProject(BaseModel):
    name: str
    answers: dict[str, Answer]  # question id -> answer
    assumptions: list[Answer]  # « hypothèses retenues »: DEMO defaults used for missing answers
    not_given: list[str]  # optional questions left empty (no default)
    warnings: list[str] = []

    def value(self, qid: str) -> Any:
        return self.answers[qid].value

    def replace(self, qid: str, value: Value, origin: Origin, source: str) -> ReservoirProject:
        """Copy with one answer replaced (e.g. the critical node read on an M11 network)."""
        cfg = load_config("intake_reservoir")
        a = self.answers[qid].model_copy(
            update={"value": value, "origin": origin, "source": source, "default_used": False,
                    **_origins(cfg)[origin]}
        )  # fmt: skip
        answers = {**self.answers, qid: a}
        return self.model_copy(
            update={
                "answers": answers,
                "assumptions": [x for x in self.assumptions if x.id != qid],
            }
        )


def _from_config(ref: str) -> Any:
    name, _, key = ref.partition(".")
    return get(name, key)


def _origins(cfg: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return dict(_from_config(cfg["origins_from"]))


def questions(cfg: Mapping[str, Any] | None = None) -> list[Question]:
    """Every question of config/intake_reservoir.yaml, in order, with defaults / ranges resolved."""
    cfg = load_config("intake_reservoir") if cfg is None else cfg
    out: list[Question] = []
    for g in cfg["groups"]:
        for q in g["questions"]:
            default, ref = q.get("default"), ""
            if "default_from" in q:
                default, ref = _from_config(q["default_from"]), q["default_from"]
            elif default is not None:
                ref = f"intake_reservoir.{g['id']}.{q['id']}.default"
            lo, hi = q.get("min"), q.get("max")
            if "range_from" in q:
                lo, hi = _from_config(q["range_from"])
            out.append(
                Question(
                    id=q["id"], group=g["id"], text=q["text"], type=q["type"], unit=q["unit"],
                    integer=bool(q.get("integer", False)), required=bool(q["required"]),
                    default=default, default_ref=ref, min=lo, max=hi,
                    choices={str(c["value"]): c["label"] for c in q.get("choices", [])},
                    why=q["why"], used_by=q["used_by"],
                )
            )  # fmt: skip
    ids = [q.id for q in out]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise ValueError(f"intake_reservoir.yaml : questions en double {dup}")
    return out


def _validate(q: Question, raw: Any) -> tuple[Value | None, str | None]:
    """(value, error in French)."""
    where = f"{q.group}.{q.id}"
    if q.type == "text":
        return str(raw), None
    if q.type == "choice":
        v = str(raw)
        if v not in q.choices:
            return None, f"{where} = {raw!r} : choix possibles {', '.join(q.choices)}"
        return v, None
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        try:
            raw = float(str(raw).replace(",", "."))
        except ValueError:
            return None, f"{where} = {raw!r} : nombre attendu ({q.unit})"
    v: float | int = float(raw)
    if q.integer:
        if v != int(v):
            return None, f"{where} = {raw!r} : nombre entier attendu"
        v = int(v)
    if (q.min is not None and v < q.min) or (q.max is not None and v > q.max):
        lo = "-∞" if q.min is None else f"{q.min:g}"
        hi = "+∞" if q.max is None else f"{q.max:g}"
        return None, (
            f"{where} = {v:g} {q.unit} hors du domaine admis [{lo} ; {hi}] "
            f"(config/intake_reservoir.yaml)"
        )
    return v, None


def check_answer(q: Question, raw: Any) -> tuple[Value | None, str | None]:
    """One answer against its question (type, choices, range): (value, error in French)."""
    return _validate(q, raw)


def parse(
    raw: Mapping[str, Any], name: str = "", cfg: Mapping[str, Any] | None = None
) -> tuple[ReservoirProject, list[CalcStep]]:
    """Answers of a reservoir_project.yaml (already read) -> ReservoirProject + M12.IN steps."""
    cfg = load_config("intake_reservoir") if cfg is None else cfg
    file = cfg["file"]["name"]
    origins = _origins(cfg)
    qs = questions(cfg)
    by_group: dict[str, dict[str, Question]] = {}
    for q in qs:
        by_group.setdefault(q.group, {})[q.id] = q
    errors: list[str] = []
    given: dict[str, tuple[Any, Origin, str]] = {}
    for group, items in raw.items():
        if group in ("format", "meta"):
            continue
        if group not in by_group:
            errors.append(f"groupe inconnu {group!r} (groupes : {', '.join(by_group)})")
            continue
        if not isinstance(items, Mapping):
            errors.append(f"{group} : dictionnaire attendu")
            continue
        for qid, item in items.items():
            if qid not in by_group[group]:
                errors.append(f"{group}.{qid} : question inconnue")
                continue
            if isinstance(item, Mapping):
                if "value" not in item:
                    errors.append(f"{group}.{qid} : clé « value » absente")
                    continue
                origin = item.get("origin", "user")
                if origin not in origins:
                    known = ", ".join(origins)
                    errors.append(f"{group}.{qid} : origine {origin!r} inconnue ({known})")
                    continue
                given[qid] = (item["value"], origin, str(item.get("source", "")))
            else:
                given[qid] = (item, "user", "")
    answers: dict[str, Answer] = {}
    assumptions: list[Answer] = []
    not_given: list[str] = []
    steps: list[CalcStep] = []
    for q in qs:
        raw_value = given.get(q.id, (None, "user", ""))[0]
        if raw_value is not None:
            value, err = _validate(q, raw_value)
            if err:
                errors.append(err)
                continue
            _, origin, source = given[q.id]
            default_used = False
            ref = f"{file} {q.group}.{q.id}"
        elif q.default is not None:
            value, origin, default_used = q.default, "demo", True
            source = f"défaut {q.default_ref}"
            ref = f"{q.default_ref} (DEMO)"
        elif q.required:
            errors.append(f"{q.group}.{q.id} : réponse obligatoire, sans valeur par défaut")
            continue
        else:
            not_given.append(q.id)
            answers[q.id] = Answer(
                id=q.id, group=q.group, text=q.text, value=None, unit=q.unit, origin="user",
                label="non renseigné", to_confirm=False,
            )  # fmt: skip
            continue
        a = Answer(
            id=q.id, group=q.group, text=q.text, value=value, unit=q.unit, origin=origin,
            source=source, default_used=default_used, **origins[origin],
        )  # fmt: skip
        answers[q.id] = a
        if default_used:
            assumptions.append(a)
        note = a.label + (f" ; {source}" if source else "")
        steps.append(
            make_step(
                f"M12.IN.{q.id}", q.text, f"{q.id} = valeur retenue", {}, value, q.unit, ref,
                section=SECTION, note=note,
            )  # fmt: skip
        )
    if errors:
        raise ValueError(f"{file} : " + " ; ".join(errors))
    title = str(answers["nom"].value) if "nom" in answers else name
    return ReservoirProject(
        name=title or name, answers=answers, assumptions=assumptions, not_given=not_given
    ), steps


def load(path: Path | str) -> tuple[ReservoirProject, list[CalcStep]]:
    """Read and validate a reservoir_project.yaml (FileNotFoundError, ValueError in French)."""
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} : le fichier doit contenir un dictionnaire")
    return parse(raw, path.stem)


def assumptions_table(project: ReservoirProject) -> list[dict[str, str]]:
    """« Hypothèses retenues »: one row per DEMO default used (question, value, source)."""
    return [
        {"question": a.text, "valeur": a.display, "source": a.source, "origine": a.label}
        for a in project.assumptions
    ]
