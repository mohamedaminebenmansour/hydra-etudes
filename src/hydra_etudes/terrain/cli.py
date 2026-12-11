"""`python -m hydra_etudes terrain …` (docs/spec_terrain.md §5)."""

from __future__ import annotations

import argparse
from pathlib import Path

HELP = """Aléas de chantier : refus d'accès, bâtiment, réseau existant, rocher, oued, route …

  terrain modele [-o registre.yaml]      registre à remplir (exemple commenté)
  terrain guide [-o guide.md]            ce qui arrive sur chantier et comment on le règle
  terrain calculer registre.yaml|.xlsx [-o dossier]
      recalcule chaque modification (allongement, pertes, pression aval, couverture, points hauts,
      poussées, montant vs seuil d'avenant) ; tout reste « à valider par l'ingénieur »
"""

MODELE = """# Registre des aléas de chantier (docs/spec_terrain.md). Une entrée par événement.
# Types : refus_acces, batiment_obstacle, reseau_existant, traversee_route, traversee_oued, rocher,
#         nappe, terrain_instable, niveaux_differents, ouvrage_existant_different,
#         vestiges_zone_protegee, autre
# Toute valeur est facultative sauf id, type, description : une valeur absente retire seulement
# la vérification qui en a besoin (elle est listée « donnée manquante »).
projet: "Nom du projet"
marche_ht: null            # masse des travaux HT du marché (seuil d'avenant)
evenements:
  - id: E1
    type: refus_acces
    date: ""
    pk_debut: null
    pk_fin: null
    description: "Ce qui a été constaté sur le chantier"
    solution: "Solution proposée (déviation, fonçage …)"
    statut: a_valider      # a_valider | validee | realisee | abandonnee
    conduite: {materiau: pehd, dn_mm: null, pn_bar: null}   # dn_mm = DE pour le PE
    Q_l_s: null
    L_projet_m: null
    L_variante_m: null
    coudes: []             # [{angle_deg: 45, nombre: 2}]
    P_aval_m: null         # pression au point aval avant la modification (m)
    couverture_m: null
    profil: []             # [[PK, z conduite], ...] de la variante
    prix_ml_ht: null
    article: ""
    jours_arret: null
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("terrain", help="aléas de chantier (registre, recalcul, guide)", description=HELP,
                       formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    s = p.add_subparsers(dest="action", required=True)
    m = s.add_parser("modele", help="registre à remplir")
    m.add_argument("-o", "--out", type=Path, default=Path("registre_terrain.yaml"))
    g = s.add_parser("guide", help="guide des aléas de chantier")
    g.add_argument("-o", "--out", type=Path, default=Path("guide_aleas_chantier.md"))
    c = s.add_parser("calculer", help="recalculer le registre")
    c.add_argument("fichier", type=Path)
    c.add_argument("-o", "--out", type=Path, default=None)


def run(args: argparse.Namespace) -> int:
    if args.action == "modele":
        args.out.write_text(MODELE, encoding="utf-8")
        print(f"registre à remplir -> {args.out}")
        return 0
    if args.action == "guide":
        from hydra_etudes.terrain.sortie import guide_md

        args.out.write_text(guide_md(), encoding="utf-8")
        print(f"guide -> {args.out}")
        return 0
    from hydra_etudes.terrain.calcul import calculer
    from hydra_etudes.terrain.model import read
    from hydra_etudes.terrain.sortie import ecrire

    reg = read(args.fichier)
    results, total = calculer(reg)
    out = args.out or Path("outputs") / f"terrain-{args.fichier.stem}"
    files = ecrire(reg, results, total, out)
    for r in results:
        print(f"{r.evenement.id:6s} {r.evenement.type:28s} {len(r.steps):3d} étapes, "
              f"{len(r.failed)} à valider, {len(r.manques)} données manquantes")  # fmt: skip
    for k, f in files.items():
        print(f"  {k:8s} {f}")
    return 0
