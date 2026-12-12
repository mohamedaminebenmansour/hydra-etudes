"""CLI `python -m hydra_etudes scenarios`: build the training pack (docs/GUIDE_SCENARIOS.md)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HELP = """Construit le pack de scénarios de formation (data/scenarios/scenarios.yaml) :
chaque scénario devient un projet enregistré (.hydra), calculé, avec ses fichiers à importer,
le guide débutant et un zip.

  python -m hydra_etudes scenarios                       -> outputs/hydra-pack-scenarios.zip
  python -m hydra_etudes scenarios --sans-lent           (sans le scénario de variantes, ~4 min)
  python -m hydra_etudes scenarios --seulement s02-bache-bou-salem s03-brise-charge-zaghouan
  python -m hydra_etudes scenarios --installer        (ajoute aussi chaque projet à vos Projets)
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "scenarios",
        help="build the training pack of scenarios (zip)",
        description=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--out", type=Path, default=None, help="dossier de sortie (défaut outputs/)")
    p.add_argument("--seulement", nargs="+", default=None, metavar="ID", help="ces scénarios")
    p.add_argument("--sans-lent", action="store_true", help="sauter les scénarios lents")
    p.add_argument("--sans-calcul", action="store_true", help="ne pas calculer (plus rapide)")
    p.add_argument(
        "--installer",
        action="store_true",
        help="importer aussi chaque .hydra dans le dossier des projets du Studio",
    )
    p.add_argument("--liste", action="store_true", help="lister les scénarios et quitter")
    p.add_argument(
        "--fichier",
        type=Path,
        default=None,
        help="autre fichier de scénarios (ex. data/real/scenarios_reels.yaml, privé)",
    )


def run(args: argparse.Namespace) -> int:
    from hydra_etudes.projet.repository import ProjectRepository
    from hydra_etudes.scenarios import build

    if args.liste:
        for s in build.load(args.fichier or build.SCENARIOS_FILE)["scenarios"]:
            print(f"{s['id']:34s} {s['title']}")
        return 0
    out = args.out or build.default_out()
    z, results = build.build_pack(
        out,
        only=args.seulement,
        skip_slow=args.sans_lent,
        run=not args.sans_calcul,
        source=args.fichier,
    )
    if args.installer:
        installed = build.install(z.with_suffix(""))
        print(f"{len(installed)} projet(s) ajouté(s) au Studio : {', '.join(installed)}")
        if not args.sans_calcul:  # results visible at once in the Studio
            repo = ProjectRepository()
            for pid in installed:
                print(f"[{pid}] calcul dans le Studio")
                build.run_all(repo, pid)
                build.run_simulations(repo, pid)
    bad = [r.id for r in results if not r.ok]
    print(f"\nPack : {z}")
    print(
        f"{len(results)} scénario(s), {len(bad)} avec erreur"
        + (f" : {', '.join(bad)}" if bad else "")
    )
    return 1 if bad else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(run(argparse.Namespace()))
