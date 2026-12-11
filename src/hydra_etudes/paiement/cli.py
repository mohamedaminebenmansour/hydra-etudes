"""`python -m hydra_etudes paiement …` (docs/spec_paiement.md §7)."""

from __future__ import annotations

import argparse
from pathlib import Path

HELP = """Attachements, décomptes et dossier de paiement d'un marché de travaux.

  paiement verifier Décompte.xls [--rapport ecarts.xlsx]
      recalcule un classeur réel (attachement + décompte + récap + certificat) et liste les écarts
  paiement importer <marché> Décompte.xls --id mon-marche [--remplacer]
      crée le marché (bordereau, attachements) à partir du classeur
  paiement calculer <marché> [--numero N]
  paiement classeur <marché> [--numero N] [--out fichier.xlsx]
  paiement dossier  <marché> [--numero N] [--out dossier]

<marché> = un dossier (marche.yaml + attachements/) ou l'identifiant d'un projet du Studio.
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("paiement", help="attachements, décomptes, dossier de paiement",
                       description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    s = p.add_subparsers(dest="action", required=True)
    v = s.add_parser("verifier", help="recalculer un classeur de décompte réel")
    v.add_argument("fichier", type=Path)
    v.add_argument("--rapport", type=Path, default=None, help="écrire les écarts en Excel")
    i = s.add_parser("importer", help="créer le marché depuis un classeur")
    i.add_argument("marche")
    i.add_argument("fichier", type=Path)
    i.add_argument("--id", required=True, help="identifiant court du marché")
    i.add_argument("--intitule", default="")
    i.add_argument("--remplacer", action="store_true")
    for name in ("calculer", "classeur", "dossier"):
        c = s.add_parser(name)
        c.add_argument("marche")
        c.add_argument("--numero", type=int, default=None)
        if name != "calculer":
            c.add_argument("--out", type=Path, default=None)


def _store(arg: str):  # noqa: ANN202
    from hydra_etudes.paiement.store import MarcheStore
    from hydra_etudes.projet.repository import ProjectRepository

    path = Path(arg)
    if path.is_dir() or path.suffix:
        return MarcheStore(path)
    repo = ProjectRepository()
    if not repo.exists(arg):
        return MarcheStore(path)
    return MarcheStore(repo.folder(arg) / "paiement")


def _money(x: float) -> str:
    return f"{x:,.3f}".replace(",", " ")


def _print_decompte(d) -> None:  # noqa: ANN001
    m = d.montants
    print(f"Décompte N°{d.numero} ({d.type})")
    for label, key in (("Total HT", "HT"), ("TVA", "TVA"), ("Total TTC", "TTC"),
                       ("Retenue de garantie", "RG"), ("Acomptes antérieurs", "ANTERIEURS"),
                       ("Acompte", "ACOMPTE"), ("Retenue à la source", "RAS"),
                       ("Retenue sur TVA", "RAS.TVA"), ("Net à virer", "NET")):  # fmt: skip
        print(f"  {label:24s} {_money(m[key]):>18s} DT")
    print(f"  soit : {d.lettres}")
    for s in d.failed:
        print(f"  ✘ {s.title} : {s.substituted}")


def run(args: argparse.Namespace) -> int:
    from hydra_etudes.paiement import service

    if args.action == "verifier":
        from hydra_etudes.paiement.verifier import verifier

        r = verifier(args.fichier)
        for d in r.decomptes:
            _print_decompte(d)
        bad = [e for e in r.ecarts if not e.ok]
        print(f"\n{len(r.ecarts) - len(bad)} montant(s) égal(aux) sur {len(r.ecarts)} comparé(s)")
        for e in bad:
            print(f"  ÉCART décompte N°{e.numero} – {e.poste} : classeur {e.classeur} / Hydra "
                  f"{e.hydra} (écart {e.ecart}) {e.note}")  # fmt: skip
        for x in r.remarques:
            print(f"  REMARQUE {x}")
        for x in r.lecture:
            print(f"  lecture : {x}")
        if args.rapport:
            from openpyxl import Workbook

            wb = Workbook()
            ws = wb.active
            ws.title = "Écarts"
            ws.append(["Décompte", "Poste", "Classeur", "Hydra", "Écart", "Verdict", "Note"])
            for e in r.ecarts:
                ws.append([e.numero, e.poste, e.classeur, e.hydra, e.ecart,
                           "OK" if e.ok else "ÉCART", e.note])  # fmt: skip
            ws2 = wb.create_sheet("Remarques")
            for x in r.remarques + r.lecture:
                ws2.append([x])
            args.rapport.parent.mkdir(parents=True, exist_ok=True)
            wb.save(args.rapport)
            print(f"rapport : {args.rapport}")
        return 0 if r.ok else 1
    store = _store(args.marche)
    if args.action == "importer":
        e, warnings = service.importer(store, args.fichier, args.id, remplacer=args.remplacer,
                                       intitule=args.intitule)  # fmt: skip
        print(f"marché {e.marche.id} : {len(e.marche.articles)} articles, "
              f"{len(e.attachements)} attachement(s) -> {store.folder}")  # fmt: skip
        for w in warnings:
            print(f"  lecture : {w}")
        return 0
    e = service.etat(store)
    att, d, prev = e.get(args.numero)
    if args.action == "calculer":
        _print_decompte(d)
        return 0 if not d.failed else 1
    if args.action == "classeur":
        from hydra_etudes.paiement import classeur

        out = args.out or store.folder / "sorties" / f"decompte-{d.numero:02d}.xlsx"
        print(classeur.ecrire(e.marche, att, d, out, prev))
        return 0
    out = args.out or store.folder / "sorties"
    print(service.dossier(store, d.numero, out))
    return 0
