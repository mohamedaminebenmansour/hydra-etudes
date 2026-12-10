"""Common end of every reader: the repair rules, then the flags of the reading."""

from __future__ import annotations

from hydra_etudes.m14_profil.model import REVIEW, ReadProfile
from hydra_etudes.m14_profil.repair import repair_points


class ReadError(Exception):
    """A file cannot be read; `args[0]` is the French message shown to the user."""


def finalize(profile: ReadProfile) -> ReadProfile:
    """Apply the repair rules (spec_M14 §2.5) and say how many cells are in review."""
    profile.repair_steps = repair_points(profile.points)
    n_review = profile.reading_report["review"]
    if n_review:
        profile.flags.append(f"{n_review} valeur(s) à vérifier (lecture en désaccord avec la règle)")
    profile.sheets = profile.sheets or []
    return profile


def review_cells(profile: ReadProfile) -> list[tuple[str, str]]:
    return [(p.name, f) for p in profile.points for f, c in p.cells().items() if c.status == REVIEW]
