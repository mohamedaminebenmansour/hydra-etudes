"""The note de calcul as data: 12 chapters built from a NoteSource (plan phase 4).

Pure functions. `Classifier` sends each traced step to its chapter by the rules of
config/note_template.yaml; `build_model` returns a NoteModel that the Word writer
(note/docx_writer.py) and the Studio (JSON) both print, so the screen and the file cannot
disagree. No engineering here: every number comes from the steps.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, fmt_value


def cfg() -> dict[str, Any]:
    return load_config("note_template")


# --------------------------------------------------------------------------- classification
@dataclass(frozen=True)
class Rule:
    id: re.Pattern[str]
    section: re.Pattern[str] | None
    chapter: int


class Classifier:
    """Step -> chapter, first matching rule of note_template.yaml `rules` (None = unclassified)."""

    def __init__(self, c: Mapping[str, Any] | None = None) -> None:
        c = c or cfg()
        chapters = set(int(k) for k in c["chapters"])
        self.rules: list[Rule] = []
        for r in c["rules"]:
            ch = int(r["chapter"])
            if ch not in chapters:
                raise ValueError(f"note_template.yaml : règle {r['id']!r}, chapitre {ch} inconnu")
            sec = re.compile(r["section"]) if r.get("section") else None
            self.rules.append(Rule(re.compile(r["id"]), sec, ch))

    def chapter(self, step_id: str, section: str = "") -> int | None:
        for r in self.rules:
            if r.id.match(step_id) and (r.section is None or r.section.match(section)):
                return r.chapter
        return None


# --------------------------------------------------------------------------- source (adapters)
@dataclass
class DataLine:
    label: str
    value: Any
    unit: str = ""
    origin: str = ""  # French wording of the origin
    source: str = ""
    to_confirm: bool = False


@dataclass
class Table:
    title: str
    headers: list[str]
    rows: list[list[Any]]


@dataclass
class KeyResult:
    label: str
    value: Any
    unit: str = ""
    step: str = ""


@dataclass
class NoteSource:
    """Everything a note needs, whatever the ouvrage (filled by note/sources.py)."""

    title: str  # name of the ouvrage
    kind: str  # projects.yaml ouvrage kind (`reservoir` for the catalogue)
    kind_label: str
    steps: list[CalcStep]
    identity: list[tuple[str, str]] = field(default_factory=list)
    date: str = ""
    data: list[DataLine] = field(default_factory=list)
    project_data: list[DataLine] = field(default_factory=list)
    key_results: list[KeyResult] = field(default_factory=list)
    tables: list[tuple[int, Table]] = field(default_factory=list)  # (chapter, table)
    notes: list[str] = field(default_factory=list)
    files: list[tuple[str, str]] = field(default_factory=list)  # (relative path, kind)
    trace_file: str = "trace.json"


# --------------------------------------------------------------------------- model
@dataclass
class StepLine:
    """One printed step: what the Word file and the screen show."""

    anchor: str
    id: str
    title: str
    formula: str
    result: str
    ref: str
    check: str
    ok: bool | None
    note: str

    def to_json(self) -> dict[str, Any]:
        return dict(vars(self))


@dataclass
class Section:
    key: str
    title: str
    steps: list[StepLine]


@dataclass
class CheckRow:
    n: int
    anchor: str
    step: str
    title: str
    criterion: str
    margin: str
    ok: bool
    chapter: int


@dataclass
class Chapter:
    number: int
    title: str
    intro: str
    sections: list[Section] = field(default_factory=list)
    key_results: list[KeyResult] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    n_steps: int = 0
    n_checks: int = 0
    n_failed: int = 0

    @property
    def empty(self) -> bool:
        return not (self.sections or self.key_results or self.tables)


@dataclass
class NoteModel:
    title: str
    kind_label: str
    identity: list[tuple[str, str]]
    references: list[str]
    cited: list[tuple[str, int]]
    data: list[DataLine]
    project_data: list[DataLine]
    chapters: list[Chapter]
    checks: list[CheckRow]
    files: list[tuple[str, str]]
    trace_text: str
    notes: list[str]
    unclassified: list[StepLine]
    words: dict[str, Any]

    @property
    def n_steps(self) -> int:
        return sum(c.n_steps for c in self.chapters)

    def chapter(self, n: int) -> Chapter:
        return next(c for c in self.chapters if c.number == n)

    def step_ids(self) -> list[str]:
        """Every step printed in the note (chapters + unclassified), in note order."""
        out = [s.id for c in self.chapters for sec in c.sections for s in sec.steps]
        return out + [s.id for s in self.unclassified]

    def to_json(self) -> dict[str, Any]:
        w = self.words
        return {
            "title": self.title,
            "kind_label": self.kind_label,
            "identity": [list(x) for x in self.identity],
            "references": self.references,
            "cited": [list(x) for x in self.cited],
            "data": [vars(d) for d in self.data],
            "project_data": [vars(d) for d in self.project_data],
            "chapters": [
                {
                    "number": c.number,
                    "title": c.title,
                    "intro": c.intro,
                    "n_steps": c.n_steps,
                    "n_checks": c.n_checks,
                    "n_failed": c.n_failed,
                    "key_results": [vars(k) for k in c.key_results],
                    "tables": [vars(t) for t in c.tables],
                    "sections": [
                        {"key": s.key, "title": s.title, "steps": [x.to_json() for x in s.steps]}
                        for s in c.sections
                    ],
                }
                for c in self.chapters
            ],
            "checks": [vars(r) for r in self.checks],
            "files": [list(f) for f in self.files],
            "trace_text": self.trace_text,
            "notes": self.notes,
            "unclassified": [s.to_json() for s in self.unclassified],
            "words": {
                k: w[k]
                for k in (
                    "empty",
                    "summary_ok",
                    "summary_ko",
                    "data_headers",
                    "summary_headers",
                    "key_results_title",
                )
            },
        }


# --------------------------------------------------------------------------- building
def _value(x: Any, unit: str = "") -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, bool):
        return str(cfg()["yes_no"][0 if x else 1])
    if x is None:
        return ""
    if isinstance(x, list):
        return ", ".join(_value(v, unit) for v in x)
    return fmt_value(x, unit)


def _unit(unit: str) -> str:
    return "" if unit in ("", "-") else f" {unit}"


def step_line(s: CalcStep, anchor: str, words: Mapping[str, str]) -> StepLine:
    """French lines of one step: formula, substituted = value unit, reference, verdict."""
    info = isinstance(s.value, str) and s.check is None
    if info:
        formula, result = "", str(s.value)
    elif s.check is not None:
        formula = s.formula
        result = f"{s.substituted}   →   {fmt_value(s.value, s.unit)}{_unit(s.unit)}"
    else:
        formula = s.formula
        result = f"{s.substituted} = {fmt_value(s.value, s.unit)}{_unit(s.unit)}"
    check = ""
    if s.check is not None:
        c = s.check
        margin = "" if c.margin_pct is None else " (" + words["margin"].format(m=c.margin_pct) + ")"
        check = f"{words['ok'] if c.ok else words['ko']} : {c.criterion}{margin}"
    return StepLine(
        anchor,
        s.id,
        s.title,
        formula,
        result,
        f"{words['ref']}{s.reference}" if s.reference else "",
        check,
        s.ok,
        f"{words['note']}{s.note}" if s.note else "",
    )


def section_names(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Section titles: outputs.yaml (English), then note_template.yaml (French), then extra."""
    out = dict(load_config("outputs").get("sections", {}))
    out.update(cfg()["sections"])
    out.update(extra or {})
    return {str(k): str(v) for k, v in out.items()}


def _section_title(key: str, names: Mapping[str, str]) -> str:
    name = names.get(key)
    if name is None:  # 9.3.1 -> 9.3
        parent = key.rsplit(".", 1)[0] if "." in key else ""
        name = names.get(parent, "")
    return f"{key} {name}".strip() if key else name


def _cited(steps: Sequence[CalcStep], limit: int) -> list[tuple[str, int]]:
    count: dict[str, int] = {}
    for s in steps:
        if s.reference:
            count[s.reference] = count.get(s.reference, 0) + 1
    return sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


def build_model(src: NoteSource, section_extra: Mapping[str, str] | None = None) -> NoteModel:
    c = cfg()
    words = {
        **c["step_words"],
        **{
            k: c[k]
            for k in (
                "empty",
                "summary_ok",
                "summary_ko",
                "data_headers",
                "summary_headers",
                "key_results_title",
            )
        },
    }
    classifier = Classifier(c)
    names = section_names(section_extra)
    chapters = {int(n): Chapter(int(n), v["title"], v["intro"]) for n, v in c["chapters"].items()}
    order = sorted(chapters)

    # steps -> chapter -> section (first appearance order), anchors = position in the trace
    by_chapter: dict[int, dict[str, list[StepLine]]] = {}
    unclassified: list[StepLine] = []
    chapter_of: dict[str, int] = {}
    checks: list[tuple[CalcStep, str, int]] = []
    for i, s in enumerate(src.steps):
        anchor = f"s{i}"
        line = step_line(s, anchor, words)
        ch = classifier.chapter(s.id, s.section)
        if ch is None:
            unclassified.append(line)
            ch = int(c["annex_chapter"])
        else:
            by_chapter.setdefault(ch, {}).setdefault(s.section, []).append(line)
        chapter_of[s.id] = ch
        cc = chapters[ch]
        cc.n_steps += 1
        if s.check is not None:
            cc.n_checks += 1
            cc.n_failed += 0 if s.check.ok else 1
            checks.append((s, anchor, ch))
    for ch, secs in by_chapter.items():
        chapters[ch].sections = [Section(k, _section_title(k, names), v) for k, v in secs.items()]

    for k in src.key_results:
        ch = chapter_of.get(k.step, int(c["data_chapter"]))
        chapters[ch].key_results.append(k)
    for ch, t in src.tables:
        chapters[int(ch)].tables.append(t)

    # chapter 11: failed first, then trace order
    ordered = sorted(checks, key=lambda x: bool(x[0].check.ok))  # stable
    rows = []
    for n, (s, anchor, ch) in enumerate(ordered, start=1):
        m = s.check.margin_pct
        rows.append(
            CheckRow(
                n,
                anchor,
                s.id,
                s.title,
                s.substituted or s.check.criterion,
                "" if m is None else f"{m:.1f} %",
                bool(s.check.ok),
                ch,
            )
        )

    refs = c["references"]
    references = list(refs.get("common", [])) + list(refs.get(src.kind, []))
    a = c["annex"]
    return NoteModel(
        title=src.title,
        kind_label=src.kind_label,
        identity=list(src.identity),
        references=references,
        cited=_cited(src.steps, int(c["cited_max"])),
        data=list(src.data),
        project_data=list(src.project_data),
        chapters=[chapters[n] for n in order],
        checks=rows,
        files=list(src.files),
        trace_text=a["trace_text"].format(file=src.trace_file, n=len(src.steps)),
        notes=list(src.notes),
        unclassified=unclassified,
        words=words,
    )


def value_text(x: Any, unit: str = "") -> str:
    """A data value as printed in the tables."""
    return _value(x, unit)
