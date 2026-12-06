"""What the files of an AEP study share (spec_M11 §3): the study, its steps, the comparison with
the real study and the display settings (config etude_aep.yaml `outputs`). No engineering here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.m10_reseau.bundle import number
from hydra_etudes.m11_etude_aep.compare import Comparison
from hydra_etudes.m11_etude_aep.study import AepStudy
from hydra_etudes.trace import CalcStep, Trace


@dataclass
class AepBundle:
    study: AepStudy
    trace: Trace
    comparison: Comparison
    date: str
    cfg: Mapping[str, Any]  # etude_aep.yaml `outputs`
    acfg: Mapping[str, Any] = field(repr=False)  # the whole etude_aep.yaml

    @property
    def failed(self) -> list[CalcStep]:
        return self.trace.failed_checks()

    @property
    def case_label(self) -> Mapping[str, str]:
        return self.cfg["case_labels"]


def make_bundle(
    study: AepStudy, steps: list[CalcStep], comparison: Comparison, date: str,
    acfg: Mapping[str, Any],
) -> AepBundle:  # fmt: skip
    return AepBundle(
        study=study, trace=Trace(steps=steps), comparison=comparison, date=date,
        cfg=acfg["outputs"], acfg=acfg,
    )  # fmt: skip


def show(x: Any, unit: str = "") -> str:
    """Value of a table cell: numbers as the M10 outputs, booleans « oui / non », None « - »."""
    if x is None:
        return "-"
    if isinstance(x, bool):
        return "oui" if x else "non"
    return number(x, unit)


def verdict(b: AepBundle) -> str:
    checks = b.trace.checks()
    n_bad = len(b.failed)
    if not n_bad:
        return f"Toutes les vérifications sont satisfaites ({len(checks)})."
    return f"{n_bad} vérification(s) non satisfaite(s) sur {len(checks)} : ce sont des résultats."


def failures(b: AepBundle) -> list[str]:
    return [f"{s.id} : {s.title}" for s in b.failed]


def comparison_text(b: AepBundle) -> str:
    c = b.comparison.counts
    return f"{len(b.comparison.rows)} valeurs comparées : " + ", ".join(
        f"{n} {s}" for s, n in c.items()
    )
