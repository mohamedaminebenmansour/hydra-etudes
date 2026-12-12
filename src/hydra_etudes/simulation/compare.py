"""Comparator of two traces, base and scenario (docs/spec_simulation.md §4). Pure, no engineering.

Steps are matched by id and occurrence (an id may repeat, e.g. loop iterations). A row says how a
step moved: value changed, check limit or verdict changed, step added or removed. The order is the scenario
trace order (the calculation chain), then the removed steps in base order.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep


def cfg() -> dict[str, Any]:
    return load_config("simulation")


@dataclass
class Ligne:
    """One step that moved."""

    id: str
    title: str
    unit: str
    kind: str  # modifie | ajoute | retire
    chapter: int | None
    base: Any = None
    scenario: Any = None
    delta: float | None = None
    delta_pct: float | None = None
    ok_base: bool | None = None  # check verdict (None = not a check, or absent)
    ok_scenario: bool | None = None
    limite_base: float | None = None  # right-hand side of the check (e.g. the soil stress allowed)
    limite_scenario: float | None = None
    formula: str = ""
    reference: str = ""
    indicateur: str = ""  # label of config `indicateurs` when the id matches

    @property
    def check_change(self) -> str:
        """`devenu_non_conforme`, `devenu_conforme` or ''."""
        if self.ok_scenario is False and self.ok_base is not False:
            return "devenu_non_conforme"
        if self.ok_scenario is True and self.ok_base is False:
            return "devenu_conforme"
        return ""


@dataclass
class Comparaison:
    lignes: list[Ligne] = field(default_factory=list)
    n_base: int = 0
    n_scenario: int = 0
    checks_base: tuple[int, int] = (0, 0)  # (satisfied, total)
    checks_scenario: tuple[int, int] = (0, 0)

    def by_kind(self, kind: str) -> list[Ligne]:
        return [r for r in self.lignes if r.kind == kind]

    @property
    def devenues_non_conformes(self) -> list[Ligne]:
        return [r for r in self.lignes if r.check_change == "devenu_non_conforme"]

    @property
    def devenues_conformes(self) -> list[Ligne]:
        return [r for r in self.lignes if r.check_change == "devenu_conforme"]

    @property
    def indicateurs(self) -> list[Ligne]:
        return [r for r in self.lignes if r.indicateur]

    def to_json(self) -> dict[str, Any]:
        return {
            "n_base": self.n_base, "n_scenario": self.n_scenario,
            "checks_base": list(self.checks_base), "checks_scenario": list(self.checks_scenario),
            "n_modifies": len(self.by_kind("modifie")), "n_ajoutes": len(self.by_kind("ajoute")),
            "n_retires": len(self.by_kind("retire")),
            "devenues_non_conformes": [r.id for r in self.devenues_non_conformes],
            "devenues_conformes": [r.id for r in self.devenues_conformes],
            "lignes": [asdict(r) | {"check_change": r.check_change} for r in self.lignes],
        }  # fmt: skip


def _is_num(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(float(x))


def _keyed(steps: Sequence[CalcStep]) -> dict[tuple[str, int], CalcStep]:
    seen: dict[str, int] = {}
    out: dict[tuple[str, int], CalcStep] = {}
    for s in steps:
        n = seen.get(s.id, 0)
        seen[s.id] = n + 1
        out[(s.id, n)] = s
    return out


def _ok(s: CalcStep | None) -> bool | None:
    return None if s is None or s.check is None else bool(s.check.ok)


def _limit(s: CalcStep | None) -> float | None:
    return None if s is None or s.check is None else s.check.rhs


def _moved(a: Any, b: Any, rel: float, abs_: float) -> bool:
    if _is_num(a) and _is_num(b):
        d = abs(float(b) - float(a))
        return d > abs_ and d > rel * abs(float(a))
    return a != b


def _counts(steps: Sequence[CalcStep]) -> tuple[int, int]:
    checks = [s for s in steps if s.check is not None]
    return sum(1 for s in checks if s.check.ok), len(checks)


def compare(base: Sequence[CalcStep], scenario: Sequence[CalcStep],
            c: Mapping[str, Any] | None = None) -> Comparaison:  # fmt: skip
    """Every step that moved between `base` and `scenario`."""
    from hydra_etudes.note.model import Classifier

    c = c or cfg()
    rel, abs_ = float(c["tolerance"]["rel"]), float(c["tolerance"]["abs"])
    rules = [(re.compile(i["id"]), str(i["label"])) for i in c["indicateurs"]]
    classify = Classifier()

    def label(sid: str) -> str:
        return next((lab for rx, lab in rules if rx.search(sid)), "")

    def row(kind: str, a: CalcStep | None, b: CalcStep | None) -> Ligne:
        s = b or a
        assert s is not None
        r = Ligne(id=s.id, title=s.title, unit=s.unit, kind=kind,
                  chapter=classify.chapter(s.id, s.section), base=None if a is None else a.value,
                  scenario=None if b is None else b.value, ok_base=_ok(a), ok_scenario=_ok(b),
                  limite_base=_limit(a), limite_scenario=_limit(b),
                  formula=s.formula, reference=s.reference, indicateur=label(s.id))  # fmt: skip
        if a is not None and b is not None and _is_num(a.value) and _is_num(b.value):
            r.delta = float(b.value) - float(a.value)
            r.delta_pct = None if float(a.value) == 0 else 100.0 * r.delta / abs(float(a.value))
        return r

    ka, kb = _keyed(base), _keyed(scenario)
    out = Comparaison(n_base=len(base), n_scenario=len(scenario),
                      checks_base=_counts(base), checks_scenario=_counts(scenario))  # fmt: skip
    for key, b in kb.items():
        a = ka.get(key)
        if a is None:
            out.lignes.append(row("ajoute", None, b))
        elif (_moved(a.value, b.value, rel, abs_) or _moved(_limit(a), _limit(b), rel, abs_)
              or _ok(a) != _ok(b)):  # fmt: skip
            out.lignes.append(row("modifie", a, b))
    out.lignes += [row("retire", a, None) for key, a in ka.items() if key not in kb]
    return out
