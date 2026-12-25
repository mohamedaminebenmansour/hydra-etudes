"""Free tools connected to Hydra (docs/spec_outils.md).

Each tool is an adapter (`base.Outil`, registry `base.OUTILS`): it prepares the inputs from a file
or an ouvrage of a project, calls the free library, and records what it gave as CalcSteps « OUT.* »
next to the value of Hydra's own engine. Words, fields and settings: config/outils.yaml.
A missing library only disables its own tool. No AI here.
"""

from hydra_etudes.outils.base import OUTILS, Entree, OutilError, Resultat

__all__ = ["OUTILS", "Entree", "OutilError", "Resultat"]
