"""`python -m hydra_etudes outils …` (docs/spec_outils.md §5). `--json` = for a program or an AI
agent that works from a prompt: it chooses the tool and the inputs, the tool gives the numbers."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from hydra_etudes.projet.repository import ProjectError, ProjectRepository

HELP = """Free tools connected to Hydra.

  outils liste [--tout] [--json]         connected tools and their fields (--tout: all tools looked at)
  outils lancer <outil> [--fichier F] [--val CLE=VALEUR ...] [-o DOSSIER] [--json]
  outils lancer <outil> --projet P --ouvrage O [--val ...] [--json]

  transitoire  full water hammer of a profile (CSV)      qualite  water age, chlorine (.inp, network)
  mnt          ground elevations, no key                 portance bearing capacity of the soil
Exit code: 0 done (checks may fail: read them), 1 refused with the reason."""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("outils", help="outils gratuits connectés (coup de bélier, qualité, MNT, portance)",
                       description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    s = p.add_subparsers(dest="action", required=True)
    li = s.add_parser("liste")
    li.add_argument("--tout", action="store_true")
    li.add_argument("--json", action="store_true")
    r = s.add_parser("lancer")
    r.add_argument("outil")
    r.add_argument("--fichier", type=Path)
    r.add_argument("--projet")
    r.add_argument("--ouvrage")
    r.add_argument("--val", action="append", default=[], metavar="CLE=VALEUR")
    r.add_argument("--root", type=Path, default=None, help="folder of the projects")
    r.add_argument("-o", "--out", type=Path, default=None)
    r.add_argument("--json", action="store_true")


def _values(items: list[str]) -> dict[str, str]:
    from hydra_etudes.outils.base import OutilError

    out = {}
    for item in items:
        key, sep, val = item.partition("=")
        if not sep:
            raise OutilError(f"--val {item!r} : CLE=VALEUR attendu")
        out[key.strip()] = val.replace("\\n", "\n")
    return out


@contextmanager
def _library_output_to_stderr() -> Iterator[None]:
    """EPANET (C code) may write a line on the standard output: it would break `--json`."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        os.dup2(saved, 1)
        os.close(saved)


def _print(r: dict[str, Any], folder: Path) -> None:
    print(f"{r['titre']} (version {r['version']})")
    for t in r["resume"]:
        print(f"  {t}")
    print(f"  Vérifications : {r['n_checks'] - len(r['failed'])}/{r['n_checks']} satisfaites")
    for t in r["remarques"]:
        print(f"  - {t}")
    print(f"  Note : {folder / r['note']}")


def run(args: argparse.Namespace) -> int:
    from hydra_etudes.outils import service
    from hydra_etudes.outils.base import OutilError

    if args.action == "liste":
        d = service.liste()
        if args.json:
            print(json.dumps(d, ensure_ascii=False, indent=1))
            return 0
        for t in d["outils"]:
            state = f"version {t['version']}" if t["version"] else f"absent : {d['installer']}"
            print(f"{t['id']:12} {t['label']} [{state}] {t['licence']}")
            for k, f in t["fields"].items():
                print(f"    {k:12} {f['label']} ({f.get('unit', '')}) {f.get('help', '')}")
        for t in d["catalogue"] if args.tout else []:
            print(f"{d['decisions'][t['decision']]:28} {t['nom']} [{t['licence']}] {t['pourquoi']}")
        return 0
    try:
        values = _values(args.val)
        if args.projet:
            repo = ProjectRepository(args.root)
            with _library_output_to_stderr():
                r = service.lancer_projet(repo, args.projet, args.ouvrage or "", args.outil, values)
            folder = service.dossier(repo, args.projet, args.ouvrage, args.outil)
        else:
            with _library_output_to_stderr():
                res = service.lancer(args.outil, values, args.fichier)
            name = args.outil + (f"-{args.fichier.stem}" if args.fichier else "")
            folder = args.out or Path("outputs") / "outils" / name
            r = service.ecrire(res, folder, values)
    except (OutilError, ProjectError) as exc:
        print("Outil non lancé :", *exc.errors, sep="\n  ", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        _print(r, folder)
    return 0
