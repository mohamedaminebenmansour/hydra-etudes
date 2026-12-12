"""Scénarios « et si… » of a project: child copy, run of base and scenario, comparator, note
(docs/spec_simulation.md). No AI and no engineering here: the engine computes, this package
only says what changed."""

from hydra_etudes.simulation.compare import Comparaison, Ligne, compare
from hydra_etudes.simulation.model import Changement, Scenario, apply, check
from hydra_etudes.simulation.prets import prets

__all__ = ["Changement", "Comparaison", "Ligne", "Scenario", "apply", "check", "compare", "prets"]
