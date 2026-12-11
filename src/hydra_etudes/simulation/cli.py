"""`python -m hydra_etudes simulation ...`: scénarios « et si… » of a project (French output)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hydra_etudes.projet.repository import ProjectError, ProjectRepository

HELP = """Scénarios « et si… » of a project (docs/spec_simulation.md). The project is never changed:
a scenario is a child copy with a few values changed; base and scenario are run by the engine
and compared step by step.

  simulation liste <projet>
  simulation nouveau <projet> <sid> "<titre>" --ouvrage O --changer CLE=VALEUR [--changer ...]
                     [--question "..."] [--source "..."] [--remplacer]
        CLE = <ouvrage>.<clé> or data.<bloc>.<clé> ; the value keeps the origin « valeur saisie »
  simulation calculer <projet> <sid>     run base + scenario, write comparaison.docx / .json
  simulation supprimer <projet> <sid>

Folder of the projects: --root, else env HYDRA_PROJECTS_DIR, else projects/.
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("simulation", help="scénarios « et si… » : base contre scénario",
                       description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--root", type=Path, default=None, help="folder of the projects")
    a = p.add_subparsers(dest="action", required=True)
    a.add_parser("liste").add_argument("projet")
    n = a.add_parser("nouveau")
    n.add_argument("projet")
    n.add_argument("sid")
    n.add_argument("titre")
    n.add_argument("--ouvrage", required=True)
    n.add_argument("--changer", action="append", required=True, metavar="CLE=VALEUR")
    n.add_argument("--question", default="")
    n.add_argument("--source", default="hypothèse de l'ingénieur")
    n.add_argument("--remplacer", action="store_true")
    for name in ("calculer", "supprimer"):
        x = a.add_parser(name)
        x.add_argument("projet")
        x.add_argument("sid")


def _value(text: str) -> object:
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return text


def run(args: argparse.Namespace) -> int:
    repo = ProjectRepository(args.root)
    try:
        return _run(repo, args)
    except ProjectError as exc:
        print("Scénario non valide :", *exc.errors, sep="\n  ", file=sys.stderr)
        return 1


def _run(repo: ProjectRepository, args: argparse.Namespace) -> int:
    from hydra_etudes.simulation import service
    from hydra_etudes.simulation.model import Scenario

    if args.action == "liste":
        items = service.lister(repo, args.projet)
        print(f"{len(items)} scénario(s)")
        for s in items:
            done = service.resultat_json(repo, args.projet, s.id) is not None
            print(f"  {s.id:24} {s.ouvrage:16} {'calculé' if done else 'à calculer':10} {s.titre}")
        return 0
    if args.action == "nouveau":
        ch = []
        for item in args.changer:
            key, sep, val = item.partition("=")
            if not sep:
                raise ProjectError(f"--changer {item!r} : CLE=VALEUR attendu")
            ch.append({"cible": key.strip(), "valeur": {"value": _value(val.strip()), "origin": "user",
                                                       "source": args.source}})  # fmt: skip
        try:
            s = Scenario(id=args.sid, titre=args.titre, question=args.question, ouvrage=args.ouvrage,
                         changements=ch)  # fmt: skip
        except ValueError as exc:
            raise ProjectError(str(exc)) from None
        path = service.enregistrer(repo, args.projet, s, remplacer=args.remplacer)
        print(f"Scénario écrit : {path}")
        return 0
    if args.action == "calculer":
        r = service.calculer(repo, args.projet, args.sid)
        c = r.comparaison
        (ob, nb), (os_, ns) = c.checks_base, c.checks_scenario
        print(f"Scénario {r.scenario.id} : base {r.runtime_s['base']:.1f} s, scénario {r.runtime_s['scenario']:.1f} s")
        print(f"  Vérifications satisfaites : base {ob}/{nb}, scénario {os_}/{ns}")
        print(f"  Pas modifiés {len(c.by_kind('modifie'))}, apparus {len(c.by_kind('ajoute'))}, "
              f"disparus {len(c.by_kind('retire'))}")  # fmt: skip
        for x in c.devenues_non_conformes:
            print(f"    DEVENUE NON SATISFAITE {x.id} – {x.title}")
        for x in c.devenues_conformes:
            print(f"    DEVENUE SATISFAITE {x.id} – {x.title}")
        for x in c.indicateurs:
            print(f"  {x.indicateur} ({x.id}) : {x.base} -> {x.scenario} {x.unit}")
        print(f"  Note de comparaison : {r.files['docx']}")
        return 0
    if args.action == "supprimer":
        service.supprimer(repo, args.projet, args.sid)
        print(f"Scénario {args.sid} supprimé")
        return 0
    return 2  # pragma: no cover
