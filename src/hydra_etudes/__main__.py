"""CLI: python -m hydra_etudes <command>."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


def _demo(out_root: Path | None) -> int:
    """Run the default demo through the pipeline and print a summary (no engineering here)."""
    from hydra_etudes.config import load_config
    from hydra_etudes.models import ProjectInput
    from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, run_study

    project = ProjectInput(**load_config("ui_fr")["demo_project"])
    root = out_root or DEFAULT_OUT_ROOT
    t0 = time.perf_counter()
    study = run_study(project, root)
    run_time = time.perf_counter() - t0
    checks = study.checks
    print("PROTOTYPE - NOT FOR CONSTRUCTION")
    print(f"Steps         : {len(study.trace.steps)}")
    print(f"Checks        : {checks.total} ({checks.failed} fail)")
    for sid in checks.failed_ids:
        print(f"  FAIL {sid}: {study.trace.get(sid).title}")
    if not study.results["LOOP"]["converged"]:
        print("Design loop   : NOT converged, the dimensions are not final")
    print(f"Raft diameter : {study.results['M6']['raft_d_m']:.2f} m")
    print(f"Run time      : {run_time:.1f} s")
    print(f"Output folder : {root / study.results['meta']['slug']}")
    return 0


def _studio(port: int, browser: bool) -> int:
    """Serve the Studio on this computer only; open the browser once the server answers."""
    import threading
    import webbrowser

    import uvicorn

    from hydra_etudes.api import create_app

    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
    )

    def announce() -> None:
        while not server.started:
            time.sleep(0.1)
        print(f"PROTOTYPE - NOT FOR CONSTRUCTION\nHydra Studio: {url} (Ctrl+C to stop)", flush=True)
        if browser:
            webbrowser.open(url)

    threading.Thread(target=announce, daemon=True).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    return 0


def _import_pl(folder: Path, out: Path | None) -> int:
    """Convert the "profil en long" PDFs of a folder and print a table (no engineering here)."""
    import logging

    from hydra_etudes.m10_reseau import pdf_import

    if not folder.is_dir():
        print(f"Dossier introuvable : {folder}", file=sys.stderr)
        return 2
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # harmless notices on many PDFs
    out = out or folder.resolve().parent / "profiles"
    results = pdf_import.import_folder(folder, out)
    print(pdf_import.DISCLAIMER)
    if not results:
        print(f"Aucun PDF dans {folder}")
        return 1
    print(pdf_import.table(results))
    print(f"Profils écrits : {sum(r.csv_text is not None for r in results)} -> {out}")
    return 0


def _reseau(csv_path: Path, out_root: Path | None) -> int:
    """Study of one pipe profile: files in outputs/reseau-<name>/ and a summary."""
    from hydra_etudes.config import load_config
    from hydra_etudes.m10_reseau.bundle import failures, import_flags, input_rows, verdict
    from hydra_etudes.m10_reseau.outputs import run_outputs
    from hydra_etudes.m10_reseau.profile import ProfileError

    if not csv_path.is_file():
        print(f"Fichier introuvable : {csv_path}", file=sys.stderr)
        return 2
    try:
        r = run_outputs(csv_path, *([out_root] if out_root else []))
    except ProfileError as exc:
        print("Profil en long non valide :", *exc.errors, sep="\n  ", file=sys.stderr)
        return 1
    except PermissionError as exc:  # e.g. the workbook is open in Excel
        from hydra_etudes.ui_data import run_error

        print(*run_error(exc)[1], sep="\n", file=sys.stderr)
        return 1
    b = r.bundle
    print(load_config("network_outputs")["notice"])
    print(f"Conduite      : {b.labels.plan}, {b.labels.title}, "
          f"de {b.labels.start} vers {b.labels.end}")  # fmt: skip
    for name, value, unit, origin, _ in input_rows(b):
        print(f"  {name} = {value:.2f} {unit} : {origin}")
    for text in import_flags(b):
        print(f"  Réserve : {text}")
    print(f"Étapes        : {len(b.trace)}")
    print(f"Vérifications : {verdict(b)}")
    for text in failures(b):
        print(f"  {text}")
    print(f"Planches      : {r.n_sheets}")
    print(f"Durée         : {r.runtime_s:.1f} s")
    print(f"Dossier       : {r.folder}")
    for path in r.files.values():
        print(f"  {path.name} ({path.stat().st_size / 1024:.0f} Ko)")
    return 0


BATCH_HELP = """Study of every profile CSV of a folder, and one synthesis (xlsx + json).

Exit code:
  0  every profile was calculated (checks that are not satisfied are results, not errors)
  1  at least one profile stopped on an error (its row gives the error; the other profiles and the
     synthesis are written), or the synthesis file is open in another program
  2  nothing to run: folder not found, or no CSV file in it"""


def _reseau_batch(folder: Path, out_root: Path | None) -> int:
    """Run the batch and print one line per profile (no engineering here). See BATCH_HELP."""
    from hydra_etudes.config import load_config
    from hydra_etudes.m10_reseau import batch

    if not folder.is_dir():
        print(f"Dossier introuvable : {folder}", file=sys.stderr)
        return 2
    n = len(batch.list_profiles(folder))
    if not n:
        print(f"Aucun profil CSV dans {folder}", file=sys.stderr)
        return 2
    cfg = load_config("network_outputs")
    states = cfg["batch"]["states"]
    print(cfg["notice"])
    print(f"Profils : {n}", flush=True)

    def show(row: batch.BatchRow) -> None:
        text = f"  {states[row.state]} ({row.runtime_s:.1f} s) {row.name} : {row.summary}"
        print(text, flush=True)

    try:
        res = batch.run_batch(folder, *([out_root] if out_root else []), on_row=show)
    except PermissionError as exc:  # the synthesis is open in Excel
        print(*batch.error_texts(exc), sep="\n", file=sys.stderr)
        return 1
    print(f"Calculés : {res.count('done')} ; en échec : {res.count('error')} ; "
          f"PDF sans profil : {res.count('unread')}")  # fmt: skip
    failed = res.failed_checks
    for c in cfg["batch"]["checks"]:
        if failed[c["key"]]:
            print(f"  Non vérifié sur {len(failed[c['key']])} profil(s) : {c['label']}")
    for row, d in res.pairs:
        print(f"  Doublon probable {row.group} : {row.name} / {d.name} ({d.text})")
    print(f"Durée totale : {res.runtime_s:.1f} s")
    for path in res.files.values():
        print(f"Synthèse : {path}")
    return 1 if res.count("error") else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hydra_etudes")
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate", help="compare the engine with tests/reference/ref_*.yaml")
    v.add_argument("--refs", type=Path, default=None, help="reference folder")
    v.add_argument("--out", type=Path, default=None, help="output folder")
    d = sub.add_parser("demo", help="run the default demo study (config/ui_fr.yaml)")
    d.add_argument("--out", type=Path, default=None, help="output root folder")
    s = sub.add_parser("studio", help="start Hydra Studio (API + web pages) and open the browser")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="do not open the browser")
    i = sub.add_parser("import-pl", help="convert 'profil en long' PDF drawings to profile CSV")
    i.add_argument("folder", type=Path, help="folder of the PDFs, e.g. data/real/pl_pdf/")
    i.add_argument("--out", type=Path, default=None, help="default: 'profiles' next to the folder")
    n = sub.add_parser("reseau", help="study of one pipe from its profile CSV (DXF, Excel, note)")
    n.add_argument("profile", type=Path, help="e.g. data/real/zaghdoud_pl07_profile.csv")
    n.add_argument("--out", type=Path, default=None, help="output root folder")
    b = sub.add_parser(
        "reseau-batch", help="study of every profile CSV of a folder, with one synthesis",
        description=BATCH_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    b.add_argument("folder", type=Path, help="e.g. data/real/profiles/")
    b.add_argument("--out", type=Path, default=None, help="output root folder")
    args = parser.parse_args(argv)

    if args.command == "validate":
        from hydra_etudes import validation

        return validation.main(
            args.refs or validation.REFERENCE_DIR, args.out or validation.OUTPUT_DIR
        )
    if args.command == "demo":
        return _demo(args.out)
    if args.command == "studio":
        return _studio(args.port, not args.no_browser)
    if args.command == "import-pl":
        return _import_pl(args.folder, args.out)
    if args.command == "reseau":
        return _reseau(args.profile, args.out)
    if args.command == "reseau-batch":
        return _reseau_batch(args.folder, args.out)
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
