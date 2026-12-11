"""`python -m hydra_etudes equipement …` (docs/spec_equipement.md §6)."""

from __future__ import annotations

import argparse
from pathlib import Path

HELP = """Équipements des ouvrages (robinetterie, brides, collets, pièces spéciales).

  equipement lire Bordereau.xlsx [-o nomenclature.yaml] [--projet NOM]
      lit le bordereau des prix : une nomenclature éditable (pièces, DN, articles, prix)
  equipement calculer nomenclature.yaml|Bordereau.xlsx [-o dossier]
      calculs justifiés, note de calcul, Excel, questions au propriétaire

Les données absentes du bordereau (débits, hauteurs, PN …) s'ajoutent dans la nomenclature :
  donnees: {Q_l_s: {value: 4, unit: l/s, origin: owner, source: "…"}}
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("equipement", help="équipements des ouvrages (vannes, brides, collets)",
                       description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    s = p.add_subparsers(dest="action", required=True)
    r = s.add_parser("lire", help="lire un bordereau des prix")
    r.add_argument("fichier", type=Path)
    r.add_argument("-o", "--out", type=Path, default=None)
    r.add_argument("--projet", default="")
    c = s.add_parser("calculer", help="calculer et écrire la note")
    c.add_argument("fichier", type=Path)
    c.add_argument("-o", "--out", type=Path, default=None)
    c.add_argument("--projet", default="")


def _load(path: Path, projet: str):  # noqa: ANN202
    from hydra_etudes.equipement.lecture import lire_bordereau
    from hydra_etudes.equipement.model import read

    if path.suffix.lower() in (".yaml", ".yml"):
        return read(path)
    return lire_bordereau(path, projet=projet)


def run(args: argparse.Namespace) -> int:
    from hydra_etudes.equipement.model import write

    n = _load(args.fichier, args.projet)
    if args.action == "lire":
        out = args.out or args.fichier.with_name(args.fichier.stem + "_equipements.yaml")
        write(n, out)
        pieces = sum(len(ln.pieces) for o in n.ouvrages for ln in o.lignes)
        print(f"{len(n.ouvrages)} ouvrages, {pieces} pièces -> {out}")
        return 0
    from hydra_etudes.equipement.calcul import calculer
    from hydra_etudes.equipement.sortie import ecrire

    results = calculer(n)
    out = args.out or Path("outputs") / f"equipements-{args.fichier.stem}"
    files = ecrire(n, results, out)
    for r in results:
        print(f"Série {r.ouvrage.serie:>3} {r.ouvrage.type:15s} {len(r.steps):4d} étapes, "
              f"{len(r.failed)} en échec, {len(r.questions)} questions")  # fmt: skip
        for s in r.failed:
            print(f"   ✘ {s.title} : {s.substituted}")
    for k, f in files.items():
        print(f"  {k:10s} {f}")
    return 0
