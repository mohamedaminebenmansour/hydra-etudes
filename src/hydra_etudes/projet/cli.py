"""`python -m hydra_etudes projet ...`: projects from the command line (French output)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hydra_etudes.config import load_config
from hydra_etudes.projet import examples, profiles
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

HELP = """Projects of the general workflow (one folder per project, or a .hydra file).

  projet liste                         projects of the folder
  projet exemples                      example projects available on this computer
  projet exemple <id> [--id ID]        create a project from an example
  projet nouveau "<nom>" [--maitre-ouvrage CRDA] [--mission APD] [--profil dggree]
  projet voir <id>                     identity, ouvrages, files, values to confirm
  projet calculer <id> <ouvrage> [--pdf]  run one ouvrage (outputs/<ouvrage>/), note de calcul
                                       in 12 chapters (+ PDF with LibreOffice)
  projet exporter <id> [--out F]       write <id>.hydra (project.yaml + inputs/)
  projet importer <fichier.hydra>      unpack a .hydra into a new project
  projet profils                       criteria profiles (config/profiles/)
  projet catalogue                     types of reservoirs / structures (config/catalogue.yaml)
  projet reservoir <id> <type> "<nom>" add an ouvrage of the catalogue, form filled with defaults
  projet valeur <id> <ouvrage>.<clé> <valeur>   type a value (origin « valeur saisie »)
  projet lire <id> <type> <fichier>    import a file: valeurs_xlsx, prix_xlsx, points_topo, reseau
  projet ecrire <id> <type> [--ouvrage O] [--formats inp,dxf] [--out DIR]   export files
  projet dossier <id> [--mission APD] [--out F]  zip of the mission (bordereau, DXF with cartouche)

Folder of the projects: --root, else env HYDRA_PROJECTS_DIR, else projects/ (config/projects.yaml).
"""


def add_parser(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "projet",
        help="projects: create, open, run, export / import .hydra",
        description=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--root", type=Path, default=None, help="folder of the projects")
    a = p.add_subparsers(dest="action", required=True)
    a.add_parser("liste")
    a.add_parser("exemples")
    a.add_parser("profils")
    a.add_parser("catalogue")
    r = a.add_parser("reservoir")
    r.add_argument("id")
    r.add_argument("type")
    r.add_argument("name")
    w = a.add_parser("valeur")
    w.add_argument("id")
    w.add_argument("path")
    w.add_argument("value")
    e = a.add_parser("exemple")
    e.add_argument("example")
    e.add_argument("--id", default=None)
    n = a.add_parser("nouveau")
    n.add_argument("name")
    n.add_argument("--maitre-ouvrage", default="Autre")
    n.add_argument("--mission", default="APS")
    n.add_argument("--profil", default=None)
    v = a.add_parser("voir")
    v.add_argument("id")
    c = a.add_parser("calculer")
    c.add_argument("id")
    c.add_argument("ouvrage")
    c.add_argument("--pdf", action="store_true", help="also the PDF of the note (LibreOffice)")
    x = a.add_parser("exporter")
    x.add_argument("id")
    x.add_argument("--out", type=Path, default=None)
    i = a.add_parser("importer")
    i.add_argument("file", type=Path)
    r = a.add_parser("lire")
    r.add_argument("id")
    r.add_argument("type")
    r.add_argument("file", type=Path)
    r.add_argument("--nom-ouvrage", default=None)
    w = a.add_parser("ecrire")
    w.add_argument("id")
    w.add_argument("type")
    w.add_argument("--ouvrage", default=None)
    w.add_argument("--formats", default=None)
    w.add_argument("--out", type=Path, default=None)
    d = a.add_parser("dossier")
    d.add_argument("id")
    d.add_argument("--mission", default=None)
    d.add_argument("--out", type=Path, default=None)


def run(args: argparse.Namespace) -> int:
    repo = ProjectRepository(args.root)
    try:
        return _run(repo, args)
    except ProjectError as exc:
        print("Projet non valide :", *exc.errors, sep="\n  ", file=sys.stderr)
        return 1


def _run(repo: ProjectRepository, args: argparse.Namespace) -> int:
    cfg = load_config("projects")
    act = args.action
    if act == "liste":
        ids = repo.ids()
        print(f"{len(ids)} projet(s) dans {repo.root}")
        for p in repo.list():
            print(f"  {p.id:32} {p.mission:4} {p.maitre_ouvrage:8} {p.name}")
        return 0
    if act == "exemples":
        for eid, ex in examples.catalogue().items():
            print(f"  {eid:24} {ex['title']}")
        return 0
    if act == "profils":
        for name in profiles.names():
            d = profiles.load(name)
            print(
                f"  {name:12} {d['name']}  [{d['status']}] "
                f"{len(profiles.overrides(name))} valeur(s)"
            )
        return 0
    if act == "catalogue":
        from hydra_etudes.catalogue import catalogue_json

        c = catalogue_json()
        for fam, label in c["families"].items():
            print(label)
            for key, t in c["types"].items():
                if t["family"] == fam:
                    print(f"  {key:18} {t['label']}  ({len(t['fields'])} champs)")
        return 0
    if act in ("reservoir", "valeur"):
        from hydra_etudes.projet import workflow as wf

        p = repo.load(args.id)
        if act == "reservoir":
            p, oid = wf.add_reservoir(p, args.type, args.name)
            print(f"Ouvrage ajouté : {oid} ({args.type}), formulaire rempli des valeurs par défaut")
        else:
            try:
                value: object = float(args.value.replace(",", "."))
            except ValueError:
                value = args.value
            p = wf.set_value(p, args.path, value)
            print(f"{args.path} = {value} (valeur saisie)")
        repo.save(p)
        return 0
    if act == "exemple":
        p = examples.materialise(args.example, repo, pid=args.id)
        print(f"Projet créé : {p.id} ({repo.folder(p.id)})")
        return 0
    if act == "nouveau":
        fields = {"maitre_ouvrage": args.maitre_ouvrage, "mission": args.mission}
        if args.profil:
            profiles.load(args.profil)
            fields["criteria_profile"] = args.profil
        p = repo.create(args.name, **fields)
        print(f"Projet créé : {p.id} ({repo.folder(p.id)})")
        return 0
    if act == "voir":
        p = repo.load(args.id)
        print(f"{p.name} ({p.id})")
        print(f"  Maître d'ouvrage : {p.maitre_ouvrage}   Mission : {p.mission} "
              f"({cfg['missions'][p.mission]})   Profil : {p.criteria_profile}")  # fmt: skip
        for o in p.ouvrages:
            kind = cfg["ouvrage_kinds"][o.kind]
            print(f"  Ouvrage {o.id} : {o.name} – {kind['label']} ({kind['module']}), "
                  f"{len(o.inputs)} fichier(s), {len(o.data)} valeur(s)")  # fmt: skip
        print(f"  Fichiers : {len(p.files)}")
        for line in repo.check_files(p):
            print(f"    ATTENTION {line}")
        pend, conf = p.pending(), p.to_confirm()
        print(f"  Valeurs à confirmer : {len(conf)} ; à valider (IA) : {len(pend)}")
        for path in pend:
            print(f"    À VALIDER {path}")
        return 0
    if act == "calculer":
        from hydra_etudes.projet.ouvrages import run_ouvrage

        s = run_ouvrage(repo, args.id, args.ouvrage)
        print(f"Ouvrage {s.ouvrage} ({s.kind}), profil {s.profile} : {s.runtime_s:.1f} s")
        if s.n_checks is not None:
            print(f"  Étapes : {s.n_steps} ; vérifications : {s.n_checks} "
                  f"({len(s.failed)} non satisfaite(s))")  # fmt: skip
        for sid in s.failed:
            print(f"    NON VÉRIFIÉ {sid}")
        for note in s.notes:
            print(f"  {note}")
        print(f"  Dossier : {s.folder}")
        if s.note:
            print(f"  Note de calcul : {repo.outputs(args.id) / s.ouvrage / s.note}")
        if args.pdf:
            from hydra_etudes.projet.ouvrages import note_pdf

            print(f"  PDF : {note_pdf(repo, args.id, args.ouvrage)}")
        return 0
    if act == "exporter":
        path = repo.export_archive(args.id, args.out)
        print(f"Archive écrite : {path} ({path.stat().st_size / 1024:.0f} Ko)")
        return 0
    if act == "importer":
        p = repo.import_archive(args.file)
        print(f"Projet importé : {p.id} ({repo.folder(p.id)})")
        return 0
    if act == "lire":
        from hydra_etudes.echange import import_file

        rep = import_file(repo, args.id, args.type, args.file, name=args.file.name,
                          ouvrage_name=args.nom_ouvrage)  # fmt: skip
        for line in rep.messages:
            print(f"  {line}")
        print(f"  {len(rep.changed)} élément(s) ajouté(s) ou modifié(s)")
        return 0
    if act == "ecrire":
        from hydra_etudes.echange import export_files

        opts: dict[str, object] = {}
        if args.ouvrage:
            opts["ouvrage"] = args.ouvrage
        if args.formats:
            opts["formats"] = [f.strip() for f in args.formats.split(",") if f.strip()]
        for f in export_files(repo, args.id, args.type, args.out, **opts):
            print(f"  {f}")
        return 0
    if act == "dossier":
        from hydra_etudes.echange import dossier

        path = dossier.build(repo, args.id, args.mission, args.out)
        print(f"Dossier écrit : {path} ({path.stat().st_size / 1024:.0f} Ko)")
        return 0
    return 2  # pragma: no cover
