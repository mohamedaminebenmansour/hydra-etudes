"""`python -m hydra_etudes equipement …` (docs/spec_equipement.md §6)."""

from __future__ import annotations

import argparse
from pathlib import Path

HELP = """Équipements des ouvrages (robinetterie, brides, collets, pièces spéciales).

  equipement lire Bordereau.xlsx [-o nomenclature.yaml] [--projet NOM]
      lit le bordereau des prix : une nomenclature éditable (pièces, DN, articles, prix)
  equipement calculer nomenclature.yaml|Bordereau.xlsx [-o dossier] [--validations fichier.yaml]
      calculs justifiés, note de calcul, Excel, questions au propriétaire, avis à valider par
      l'ingénieur (Hydra ne corrige rien), schéma 3D des pièces (scene.json / scene.glb)

Décisions de l'ingénieur : validations.yaml (modèle écrit à chaque calcul : validations_modele.yaml),
  <id d'étape>: {decision: accepte|a_corriger|a_verifier, motif: "…", par: "…", date: "…"}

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
    c.add_argument("--validations", type=Path, default=None,
                   help="décisions de l'ingénieur (défaut : validations*.yaml à côté du fichier)")


def _load(path: Path, projet: str):  # noqa: ANN202
    from hydra_etudes.equipement.lecture import lire_bordereau
    from hydra_etudes.equipement.model import read

    if path.suffix.lower() in (".yaml", ".yml"):
        return read(path)
    return lire_bordereau(path, projet=projet)


def run(args: argparse.Namespace) -> int:
    from hydra_etudes.equipement.model import write

    if args.action == "lire":
        n = _load(args.fichier, args.projet)
        out = args.out or args.fichier.with_name(args.fichier.stem + "_equipements.yaml")
        write(n, out)
        pieces = sum(len(ln.pieces) for o in n.ouvrages for ln in o.lignes)
        print(f"{len(n.ouvrages)} ouvrages, {pieces} pièces -> {out}")
        return 0
    from hydra_etudes.equipement.avis import ValidationError
    from hydra_etudes.equipement.service import etude

    out = args.out or Path("outputs") / f"equipements-{args.fichier.stem}"
    try:
        e = etude(args.fichier, out, args.validations, args.projet)
    except ValidationError as exc:
        print(f"Erreur : {exc}")
        return 2
    for r in e.results:
        print(f"Série {r.ouvrage.serie:>3} {r.ouvrage.type:15s} {len(r.steps):4d} étapes, "
              f"{len(r.failed)} écarts, {len(r.questions)} questions")  # fmt: skip
    for a in e.avis:
        print(f"   ◆ [{a.statut_label}] série {a.serie} – {a.sujet} : {a.constat[:110]}")
    if e.validations:
        print(f"Décisions lues : {e.validations}")
    for k in e.decisions_inconnues:
        print(f"   ! décision sans avis correspondant (ignorée) : {k}")
    for k, f in e.files.items():
        print(f"  {k:11s} {f}")
    return 0
