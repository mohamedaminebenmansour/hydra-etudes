"""One call for a whole equipment study (CLI, project runner): read, calculate, review, write.

etude(fichier, out, validations=None) reads a bordereau (.xlsx) or a nomenclature (.yaml),
calculates every ouvrage, builds the engineer's avis (with the decisions of `validations`, or of a
« validations*.yaml » beside the file), writes the files and the 3D schematic (scene.json + .glb).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.equipement.avis import Avis, avis_de, inconnues, lire_validations
from hydra_etudes.equipement.calcul import OuvrageResult, calculer
from hydra_etudes.equipement.model import Nomenclature, cfg


@dataclass
class Etude:
    nomenclature: Nomenclature
    results: list[OuvrageResult]
    avis: list[Avis]
    files: dict[str, Path]
    folder: Path
    validations: Path | None = None
    decisions_inconnues: list[str] = field(default_factory=list)

    @property
    def steps(self) -> list[Any]:
        return [s for r in self.results for s in r.steps]


def charger(path: Path, projet: str = "") -> Nomenclature:
    from hydra_etudes.equipement.lecture import lire_bordereau
    from hydra_etudes.equipement.model import read

    path = Path(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        return read(path)
    return lire_bordereau(path, projet=projet)


def validations_voisines(path: Path) -> Path | None:
    hits = sorted(Path(path).parent.glob("validations*.y*ml"))
    hits = [h for h in hits if h.name != "validations_modele.yaml"]
    return hits[0] if hits else None


def etude(path: Path, out: Path, validations: Path | None = None, projet: str = "",
          scene: bool = True) -> Etude:  # fmt: skip
    from hydra_etudes.equipement.sortie import ecrire

    n = charger(path, projet)
    results = calculer(n)
    vpath = validations or validations_voisines(Path(path))
    decisions = lire_validations(vpath)
    avis = avis_de(results, decisions)
    files = ecrire(n, results, Path(out), avis)
    e = Etude(n, results, avis, files, Path(out), vpath, inconnues(decisions, avis))
    if scene:
        from hydra_etudes.scene3d import write_scene
        from hydra_etudes.scene3d.equipement import build_equipment_scene

        sc = build_equipment_scene(n, results, e.steps, title=f"Équipements – {n.projet or n.source}",
                                   avis=avis, cartouche=[("Document lu", n.source),
                                                         ("Dessin", "schéma de principe – positions non issues du plan")],
                                   cfg=cfg())  # fmt: skip
        if sc is not None:
            e.files.update(write_scene(sc, Path(out)))
    return e
