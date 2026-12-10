"""Read sizes from the calculation trace (phase 6). PROTOTYPE.

`StepIndex(steps)` answers `v(id)` (the value of a step) and `i(id, key)` (one of its inputs);
a builder never computes a size, it only places what the engine computed. Steps may be
CalcStep objects or their JSON (trace.json), so a scene can be rebuilt from saved files.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from hydra_etudes.trace import CalcStep


class MissingStep(KeyError):
    """A step or an input the builder needs is not in the trace."""


class StepIndex:
    def __init__(self, steps: Iterable[CalcStep | dict[str, Any]]) -> None:
        self.by_id: dict[str, CalcStep] = {}
        for s in steps:
            step = s if isinstance(s, CalcStep) else CalcStep.model_validate(s)
            self.by_id.setdefault(step.id, step)

    def __contains__(self, step_id: str) -> bool:
        return step_id in self.by_id

    def step(self, step_id: str) -> CalcStep:
        try:
            return self.by_id[step_id]
        except KeyError:
            raise MissingStep(step_id) from None

    def v(self, step_id: str) -> float:
        """Numeric value of a step."""
        return float(self.step(step_id).value)

    def i(self, step_id: str, key: str) -> float:
        """Numeric input `key` of a step."""
        inputs = self.step(step_id).inputs
        if key not in inputs:
            raise MissingStep(f"{step_id}:{key}")
        return float(inputs[key])

    def ids(self, prefix: str) -> list[str]:
        return [k for k in self.by_id if k == prefix or k.startswith(prefix + ".")]

    def checks(self, prefixes: Iterable[str]) -> list[str]:
        """Ids of the steps carrying a check whose id starts with one of `prefixes`."""
        pre = tuple(prefixes)
        return [k for k, s in self.by_id.items() if s.check is not None and k.startswith(pre)]
