"""What the justification files of a new reservoir read (spec_M12 §0 steps 10-11, step N8).
PROTOTYPE, not for construction.

A ReportBundle holds the results of the optimiser (results.json content), the trace (trace.json
steps), the objects of the chosen variant (design, durability, cost: the same run as its trace),
the French paragraphs and the review sheet of assistant.py (NUMBER GUARD applied), and the texts of
config/reservoir_outputs.yaml. The writers (report_note, report_workbook, report_drawing) read only
this bundle and the config: no calculation, no formula. The assistant is outside the engine:
provider « rules » by default (deterministic, offline); a model only when the caller asks for it.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes import assistant
from hydra_etudes.assistant import RULES
from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep


@dataclass
class ReportBundle:
    prelim: Any  # preliminary.PreliminaryResult
    res: Any  # optimise.OptimiseResult
    results: dict[str, Any]  # results.json
    steps: list[CalcStep]  # trace.json: preliminary + chosen variant + M12.OPT / M12.SENS
    chosen: dict[str, Any]  # design, durability, cost, steps, cfgs ({} = no compliant variant)
    paragraphs: dict[str, assistant.Paragraph]  # kind -> paragraph (presentation, ...)
    review: dict[str, Any]  # assistant.review
    date: str
    provider: str
    cfg: dict[str, Any] = field(default_factory=lambda: load_config("reservoir_outputs"))

    @property
    def chosen_row(self) -> dict[str, Any] | None:
        fins = self.results.get("finalistes") or []
        return fins[0] if fins else None

    @property
    def design(self) -> Any:
        return self.chosen.get("design")

    @property
    def cost(self) -> Any:
        return self.chosen.get("cost")

    @property
    def chosen_ids(self) -> list[str]:
        """Step ids of the chosen variant (design, durability, cost)."""
        return [s.id for s in self.chosen.get("steps", [])]

    def type_label(self, t: str) -> str:
        return load_config("optimiser")["labels"]["types"].get(t, t)

    @property
    def ai_used(self) -> bool:
        paras = [*self.paragraphs.values()]
        rp = self.review.get("paragraphe")
        return any(p.source == "ia" for p in paras) or bool(rp and rp["source"] == "ia")


def make_bundle(
    prelim: Any,
    res: Any,
    results: Mapping[str, Any],
    steps: Sequence[CalcStep],
    chosen: Mapping[str, Any],
    *,
    provider: str | None = RULES,
    ask: assistant.Ask | None = None,
    date: str | None = None,
) -> ReportBundle:
    """Paragraphs and review sheet from the compact results JSON (assistant.py, NUMBER GUARD).
    provider RULES (default) = the rules templates; None = the provider of config/ai.yaml."""
    c = assistant.compact(results, prelim.project)
    paras = {p.kind: p for p in assistant.explain(c, provider=provider, ask=ask)}
    rev = assistant.review(
        results,
        [s.model_dump(mode="json") for s in steps],
        prelim.project,
        provider=provider,
        ask=ask,
    )
    return ReportBundle(
        prelim=prelim,
        res=res,
        results=dict(results),
        steps=list(steps),
        chosen=dict(chosen),
        paragraphs=paras,
        review=rev,
        date=date or _dt.date.today().isoformat(),
        provider=provider or "configured",
    )
