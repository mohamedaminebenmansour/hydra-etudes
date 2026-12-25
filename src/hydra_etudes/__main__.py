"""CLI: python -m hydra_etudes <command>."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any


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


def _studio(
    port: int,
    browser: bool,
    profiles: Path | None = None,
    reseau_out: Path | None = None,
    path: str = "/",
) -> int:
    """Serve the Studio on this computer only; open the browser once the server answers.

    `profiles` / `reseau_out`: another set of pipe profiles (import-pl --out) and its results
    (reseau-batch --out), shown in the « Réseau » views instead of data/real/profiles + outputs/.
    """
    import threading
    import webbrowser

    import uvicorn

    from hydra_etudes.api import create_app

    url = f"http://127.0.0.1:{port}"
    extra: dict[str, Path] = {}
    if profiles is not None:
        extra["profiles_dir"] = profiles.resolve()
    if reseau_out is not None:
        extra["network_out_root"] = reseau_out.resolve()
    app = create_app(**extra)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )

    def announce() -> None:
        while not server.started:
            time.sleep(0.1)
        print(f"PROTOTYPE - NOT FOR CONSTRUCTION\nHydra Studio: {url} (Ctrl+C to stop)", flush=True)
        if browser:
            webbrowser.open(url + path)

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


DXF_HELP = """Read the pipes of a plan drawing (Covadis / AutoCAD, DXF) as profiles for `reseau`.

A pipe needs its route in plan, the ground level (TN) and the pipe level (projet): two 3D polylines,
or survey points / blocks with attributes. DWG files are not read: see README.md.

Exit code:
  0  profile(s) written
  1  nothing written: the message says what is missing in the drawing
  2  file not found"""


def _import_dxf(path: Path, out: Path | None, **options: Any) -> int:
    """Convert the pipes of a DXF plan and print a table (no engineering here)."""
    from hydra_etudes.m10_reseau import dxf_import, pdf_import
    from hydra_etudes.m10_reseau.studio import PROFILES_DIR

    if not path.is_file():
        print(f"Fichier introuvable : {path}", file=sys.stderr)
        return 2
    out = out or PROFILES_DIR
    try:
        results, refused = dxf_import.import_file(path, out, **options)
    except dxf_import.DxfError as exc:
        print(f"{path.name} : aucun profil écrit", *exc.errors, sep="\n  ", file=sys.stderr)
        return 1
    print(pdf_import.DISCLAIMER)
    print(pdf_import.table(results))
    for r in results:
        c = r.meta["coordinates"]
        where = "pas de coordonnées utilisables"
        if c:
            where = f"EPSG:{c['epsg']} {c['system']}, position à {c['accuracy_m']:g} m près"
        print(f"Carte {r.name} : {where}")
    if refused:
        print("Tracés non écrits :", *refused, sep="\n  ")
    print(f"Profils écrits : {len(results)} -> {out}")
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


PROFIL_HELP = """Any profile drawing (PDF, DXF, DWG, CSV, XLSX) -> checked profile -> all the studies.

Per PL, in outputs/profil-<file>/<PL>/: the M10 files (DXF with the layer PROJET_OPTIMISE, Excel with
the sheet « Profondeur et pente », Word note with the chapter « Profondeur, pentes et ligne
optimisée », EPANET, trace), profondeur.json; a synthesis Excel when the file holds several PLs.
What the drawing does not give (pump head or level H0, flow Q with its unit, stop / closure time) is
asked: give it with --answers answers.yaml; unknown = DEMO value flagged « à confirmer ». A
refoulement never takes the gravity default « TN + 30 m ».

Exit code:
  0  every PL was calculated
  1  at least one PL stopped on an error (the others are written)
  2  nothing run: file not found or unreadable, answers file wrong, or cells of the reading still to
     review (red) without --accept-review"""


def _profil(file: Path, out_root: Path | None, answers: Path | None, accept_review: bool,
            no_save: bool) -> int:  # fmt: skip
    """Run the whole study of a profile file and print a summary (no engineering here)."""
    from hydra_etudes.m14_profil import intake
    from hydra_etudes.m14_profil.readers import ReadError
    from hydra_etudes.m14_profil.run import ReviewPending, run_profil, summary_lines

    try:
        raw = intake.read_answers_file(answers) if answers else None
        run = run_profil(file, out_root, answers=raw, accept_review=accept_review,
                         save=bool(raw) and not no_save)  # fmt: skip
    except (ReadError, intake.IntakeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    except ReviewPending as exc:
        print("Lecture à revoir : le calcul n'est pas lancé.", *exc.messages, sep="\n  ", file=sys.stderr)
        return 2
    print(*summary_lines(run), sep="\n")
    print(f"Durée         : {run.runtime_s:.1f} s")
    print(f"Dossier       : {run.folder}")
    for path in run.files:
        print(f"  {path.relative_to(run.folder)} ({path.stat().st_size / 1024:.0f} Ko)")
    return 0 if all(pl.ok for pl in run.pls) else 1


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


ETUDE_HELP = """Whole AEP study of a project (spec_M11): needs, reservoir, pumping, network,
water hammer, quantities, and the comparison with the real study. Files in
outputs/etude-<folder of project.yaml>/: note APD (docx), Excel annexes, EPANET .inp of each
case, synoptic DXF, figure, trace and results.

Exit code:
  0  study calculated (checks that are not satisfied are results, not errors: they are listed)
  1  data not valid, project not in config/etude_aep.yaml `projects`, or a file of the output
     folder is open in another program (nothing written then)
  2  project.yaml not found"""


def _etude_aep(project_yaml: Path, out_root: Path | None) -> int:
    """Run the AEP study of a project and print a summary (no engineering here). See ETUDE_HELP."""
    from hydra_etudes.m11_etude_aep.bundle import comparison_text, failures, verdict
    from hydra_etudes.m11_etude_aep.outputs import run_outputs

    if not project_yaml.is_file():
        print(f"Fichier introuvable : {project_yaml}", file=sys.stderr)
        return 2
    try:
        r = run_outputs(project_yaml, *([out_root] if out_root else []))
    except KeyError as exc:
        print(f"Projet {exc.args[0]!r} : ni dans config/etude_aep.yaml (projects), ni de fichier "
              "etude.yaml à côté de project.yaml (même contenu, sous la clé etude_aep)",
              file=sys.stderr)  # fmt: skip
        return 1
    except (FileNotFoundError, ValueError) as exc:
        print("Données du projet non valides :", exc, sep="\n  ", file=sys.stderr)
        return 1
    except PermissionError as exc:  # e.g. the workbook is open in Excel
        from hydra_etudes.ui_data import run_error

        print(*run_error(exc)[1], sep="\n", file=sys.stderr)
        return 1
    b = r.bundle
    print(b.cfg["notice"])
    print(f"Étude         : {b.study.title}")
    print(f"Source        : {b.study.source}")
    print(f"Étapes        : {len(b.trace)}")
    print(f"Vérifications : {verdict(b)}")
    for text in failures(b):
        print(f"  {text}")
    print(f"Comparaison   : {comparison_text(b)}")
    for key in b.comparison.to_decide:
        print(f"  À DÉCIDER : {key}")
    print(f"Durée         : {r.runtime_s:.1f} s")
    print(f"Dossier       : {r.folder}")
    for path in r.files.values():
        print(f"  {path.name} ({path.stat().st_size / 1024:.0f} Ko)")
    return 0


NOUVEAU_HELP = """New reservoir from a reservoir_project.yaml (spec_M12 §0 steps 1-9): need, levels,
feasible types, then variants (each one a full engine run), ranking by cost, Pareto front, rejected
variants counted by failing check, top 3, sensitivity, comparison with the demo design; then the
justification file (steps 10-11). Files in outputs/nouveau-reservoir-<name>/: results.json,
trace.json (chosen variant), ranking.csv, note_reservoir.docx, annexes_reservoir.xlsx,
plan_variante.dxf, fiche_revue.docx.

Paragraphs of the note and of the review sheet: rules templates (deterministic, offline) unless
--ia is given: then the provider of config/ai.yaml writes them, every number checked against the
results (NUMBER GUARD), labelled « Texte rédigé par l'assistant IA – à relire ».

Exit code:
  0  calculated (variants that fail a check are results, not errors: they are counted)
  1  data not valid, or a file of the output folder is open in another program
  2  file not found"""


def _speed_lines(sp: dict[str, float], types: list[str], lab: dict[str, str]) -> list[str]:
    """French speed lines of an optimiser run. A run read entirely from the cache has no measured
    speed: say so and give the cache hits (review N10: it printed « 0.00 variantes/s »)."""
    cached = f"{sp.get('cached', 0):.0f} en cache"
    if not sp.get("computed"):
        return [f"Vitesse       : non mesurée, aucune variante calculée ({cached})"]
    lines = [f"Vitesse       : {sp['variants_per_s']:.2f} variantes/s ({sp['computed']:.0f} "
             f"calculées en {sp['compute_s']:.0f} s, {cached}, {sp['workers']:.0f} processus)"]
    for t in types:
        if f"variants_per_s_{t}" in sp:
            lines.append(f"  {lab[t]} : {sp[f'variants_per_s_{t}']:.2f} variantes/s "
                         f"({sp[f'computed_{t}']:.0f} calculées)")  # fmt: skip
    return lines


def _nouveau_reservoir(
    path: Path, out_root: Path | None, workers: int | None, ia: bool = False
) -> int:
    """Run the optimiser and print a French summary (no engineering here). See NOUVEAU_HELP."""
    from hydra_etudes.assistant import RULES
    from hydra_etudes.config import load_config
    from hydra_etudes.m12_reservoir.optimise_outputs import run_outputs

    if not path.is_file():
        print(f"Fichier introuvable : {path}", file=sys.stderr)
        return 2
    print(load_config("outputs")["notice"], flush=True)
    try:
        r = run_outputs(path, *([out_root] if out_root else []), workers=workers,
                        progress=lambda text: print(f"  {text}", flush=True),
                        provider=None if ia else RULES)  # fmt: skip
    except (FileNotFoundError, ValueError) as exc:
        print("Données du projet non valides :", exc, sep="\n  ", file=sys.stderr)
        return 1
    except PermissionError as exc:  # e.g. ranking.csv open in Excel
        from hydra_etudes.ui_data import run_error

        print(*run_error(exc)[1], sep="\n", file=sys.stderr)
        return 1
    res, cur = r.result, r.result.currency
    lab = load_config("optimiser")["labels"]["types"]

    def money(x: float) -> str:
        return f"{x:,.0f} {cur}".replace(",", " ")

    print(f"Projet        : {r.prelim.project.value('nom')}, {r.prelim.need.V_adopted_m3:g} m3")
    print(f"Types retenus : {', '.join(lab[t] for t in res.types)}")
    for t, sp in res.space.items():
        print(f"  {lab[t]} : espace {sp['size']} combinaisons, "
              f"{'grille complète' if sp['method'] == 'grid' else 'hypercube latin'} "
              f"{sp['samples']} + affinage")  # fmt: skip
    print(f"Variantes     : {res.n_variants} ({res.n_computed} calculées, {res.n_cached} en cache)"
          f" ; conformes {res.n_compliant} ; rejetées {res.n_rejected}")  # fmt: skip
    for reason, n in list(res.rejected_by_reason.items())[:5]:
        print(f"  rejet {n} x {reason}")
    what = "coût global" if res.rank_by == "lifecycle_cost" else "coût de premier établissement"
    if not res.ranking:
        print("Aucune variante ne satisfait toutes les vérifications.")
    for i, k in enumerate(res.finalists, start=1):
        v = res.by_key(k)
        print(f"Finaliste {i}   : {v.label}")
        print(f"  premier établissement {money(v.first_cost)} ; coût global "
              f"{money(v.lifecycle_cost)}"
              + (f" ; marge min {v.min_margin_pct:.2f} % ({v.min_margin_id})"
                 if v.min_margin_pct is not None else ""))  # fmt: skip
    print(f"Pareto        : {len(res.pareto)} variante(s) non dominée(s) (coût / marge)")
    for t, k in res.cheapest_per_type.items():
        if k:
            print(f"  moins chère, {lab[t]} : {money(res.by_key(k).metric)}")
    if res.demo:
        d = res.demo
        verdict = "OUI" if d.best_le_demo else "NON"
        print(f"Démo (100 m3, fût 20 m) : premier établissement {money(d.first_cost)}, "
              f"coût global {money(d.lifecycle_cost)}")
        if d.demo_variant_key:
            st = "conforme" if d.demo_variant_compliant else f"rejetée ({d.demo_variant_reason})"
            print(f"  la conception de démonstration dans l'espace des variantes : {st}")
        if d.saving_pct is not None:
            print(f"  meilleure variante <= démo ({what}) : {verdict}, "
                  f"économie {d.saving_pct:.1f} %")
    bad = [s for s in res.sensitivity if not s.passes]
    print(f"Sensibilité   : {len(res.sensitivity)} cas, {len(bad)} en échec sans redimensionnement")
    for s in res.sensitivity:
        state = "OK" if s.passes else "ÉCHEC"
        print(f"  F{s.finalist} {s.label} : {state}, coût {s.change_pct:+.1f} %"
              + (f" ({s.note})" if s.note and not s.passes else ""))
    print(*_speed_lines(res.speed, res.types, lab), sep="\n")
    print(f"Étapes       : {len(r.trace)} (variante retenue)")
    if r.report is not None:
        paras = [*r.report.paragraphs.values()]
        by = sorted({p.answered_by for p in paras})
        n_ia = sum(p.source == "ia" for p in paras)
        print(f"Textes        : {', '.join(by)} ({n_ia} paragraphe(s) de l'assistant IA sur "
              f"{len(paras)})")
    print(f"Durée         : {r.runtime_s:.1f} s")
    print(f"Dossier       : {r.folder}")
    for p in r.files.values():
        print(f"  {p.name} ({p.stat().st_size / 1024:.0f} Ko)")
    return 0


CARTE_HELP = """Network drawn on the map (spec_M13): checks, elevations, demands, EPANET calculation,
automatic design (diameters, PN, equipment, cost), calculation of the designed network, files.
Input: Hydra project JSON, or a network file (.kml .kmz .geojson .shp .gpkg .dxf .inp).
Files in outputs/reseau-carte-<name>/: note_APD.docx, annexes.xlsx, synoptique.dxf,
profils/<pipe>.dxf, reseau_dynamique.inp, reseau_statique.inp, reseau.kml, reseau.geojson,
results.json, trace.json. No data is fetched on the network.

Exit code:
  0  chain calculated (checks that are not satisfied are results, not errors: they are listed)
  1  file not readable, chain stopped (blocking topology check, design impossible: the report is
     written), or a file of the output folder is open in another program
  2  file not found"""


def _pairs(counts: dict[str, int]) -> str:
    return ", ".join(f"{k} x {v}" for k, v in counts.items()) or "-"


def _reseau_carte(path: Path, out_root: Path | None) -> int:
    """Run the M13 chain and print a French summary (no engineering here). See CARTE_HELP."""
    from hydra_etudes.config import load_config
    from hydra_etudes.m13_reseau.outputs import run_outputs, summary

    if not path.is_file():
        print(f"Fichier introuvable : {path}", file=sys.stderr)
        return 2
    cfg = load_config("reseau_carte_outputs")
    print(cfg["notice"], flush=True)
    try:
        r = run_outputs(path, *([out_root] if out_root else []))
    except (FileNotFoundError, ValueError) as exc:
        print(f"Fichier illisible : {path.name}", exc, sep="\n  ", file=sys.stderr)
        return 1
    except PermissionError as exc:  # e.g. the workbook is open in Excel
        from hydra_etudes.ui_data import run_error

        print(*run_error(exc)[1], sep="\n", file=sys.stderr)
        return 1
    s = summary(r.chain)
    topo = s["topology"]
    print(f"Projet        : {s['name']} ({path.name})")
    print(f"Nœuds         : {s['n_nodes']} ({_pairs(s['nodes_by_kind'])})")
    print(f"Conduites     : {s['n_pipes']}, {s['length_m']:.0f} m")
    print(f"Contrôles     : {topo.get('failure', 0)} bloquant(s), {topo.get('warning', 0)} à "
          f"vérifier, {topo.get('info', 0)} information(s)")  # fmt: skip
    if r.chain.stopped:
        print(f"ARRÊT         : {r.chain.stopped}")
    else:
        for label, key in (("Pression pointe", "peak_pressure_m"),
                           ("Pression stat. ", "static_pressure_m")):  # fmt: skip
            v = s[key]
            print(f"{label}: " + ("simulation en échec, pas de résultat" if v is None
                                  else f"min {v[0]:.2f} m, max {v[1]:.2f} m"))  # fmt: skip
        print(f"DE avant      : {_pairs(s['de_before'])}")
        print(f"DE après      : {_pairs(s['de_after'])} ({s['n_upsized']} agrandie(s), "
              f"{s['n_downsized']} réduite(s))")  # fmt: skip
        print(f"PN            : {_pairs(s['pn_after'])}")
        print(f"Équipements   : {s['ventouses']} ventouse(s), {s['vidanges']} vidange(s) ; "
              f"protections {_pairs(s['protections'])}")  # fmt: skip
        cost = f"{s['cost']:,.0f}".replace(",", " ")
        print(f"Coût DEMO     : {cost} {s['currency']} ({s['price_label']})")
    print(f"Étapes        : {s['n_steps']}")
    print(f"Vérifications : {s['n_checks']} ({len(s['failed'])} non satisfaite(s))")
    for sid in s["failed"]:
        print(f"  NON VÉRIFIÉ {sid}")
    print(f"Durée         : {r.runtime_s:.1f} s")
    print(f"Dossier       : {r.folder}")
    profiles = [p for k, p in r.files.items() if k.startswith("profile_")]
    for k, p in r.files.items():
        if not k.startswith("profile_"):
            print(f"  {p.name} ({p.stat().st_size / 1024:.0f} Ko)")
    if profiles:
        print(f"  {cfg['profiles_dir']}/ : {len(profiles)} profil(s) DXF")
    return 1 if r.chain.stopped else 0


def main(argv: list[str] | None = None) -> int:
    if not (sys.argv[1:] if argv is None else argv):  # no command: start the Studio (phase 7)
        from hydra_etudes.launcher import main as launch

        return launch([])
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
    s.add_argument("--profiles", type=Path, default=None, help="profile CSV folder (import-pl --out)")
    s.add_argument("--reseau-out", type=Path, default=None, help="results folder (reseau-batch --out)")
    i = sub.add_parser("import-pl", help="convert 'profil en long' PDF drawings to profile CSV")
    i.add_argument("folder", type=Path, help="folder of the PDFs, e.g. data/real/pl_pdf/")
    i.add_argument("--out", type=Path, default=None, help="default: 'profiles' next to the folder")
    x = sub.add_parser(
        "import-dxf", help="convert the pipes of a DXF plan (Covadis) to profile CSV",
        description=DXF_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    x.add_argument("file", type=Path, help="e.g. data/real/dxf/plan.dxf")
    x.add_argument("--out", type=Path, default=None, help="default: data/real/profiles/")
    x.add_argument("--epsg", type=int, default=None,
                   help="coordinate system of the plan: 22391 (Nord Tunisie), 22332 (Carthage "
                   "UTM), 22392, 32632 (GPS); default: guessed between the first two, to confirm")
    x.add_argument("--layer", action="append", default=[], dest="layers",
                   help="only the routes of this layer (may be repeated)")
    x.add_argument("--tn-layer", help="layer whose Z is the ground level (TN)")
    x.add_argument("--projet-layer", help="layer whose Z is the pipe level (projet)")
    x.add_argument("--unit", choices=["m", "mm", "cm", "km"], help="unit of the drawing")
    x.add_argument("--reverse", action="store_true", help="PK 0 at the other end of the route")
    n = sub.add_parser("reseau", help="study of one pipe from its profile CSV (DXF, Excel, note)")
    n.add_argument("profile", type=Path, help="e.g. data/real/zaghdoud_pl07_profile.csv")
    n.add_argument("--out", type=Path, default=None, help="output root folder")
    b = sub.add_parser(
        "reseau-batch", help="study of every profile CSV of a folder, with one synthesis",
        description=BATCH_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    b.add_argument("folder", type=Path, help="e.g. data/real/profiles/")
    b.add_argument("--out", type=Path, default=None, help="output root folder")
    q = sub.add_parser(
        "profil", help="any profile drawing -> checked profile -> every study, depth and optimised line",
        description=PROFIL_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    q.add_argument("file", type=Path, help="e.g. data/demo/DEMO_profil_synthetique.csv")
    q.add_argument("--out", type=Path, default=None, help="output root folder")
    q.add_argument("--answers", type=Path, default=None, help="answers.yaml: HMT_m or H0_m_ngt, Q_l_s, T_ferm_s")
    q.add_argument("--accept-review", action="store_true",
                   help="calculate although reading cells are red (flagged in every output)")
    q.add_argument("--no-save", action="store_true",
                   help="do not write the answers into config/network_scenarios.yaml")
    e = sub.add_parser(
        "etude-aep", help="whole AEP study of a project (note APD, Excel annexes, EPANET, DXF)",
        description=ETUDE_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    e.add_argument("project", type=Path, help="e.g. data/real/chaamba/project.yaml")
    e.add_argument("--out", type=Path, default=None, help="output root folder")
    r = sub.add_parser(
        "nouveau-reservoir", help="new reservoir: variants, cheapest compliant design, sensitivity",
        description=NOUVEAU_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    r.add_argument("project", type=Path, help="e.g. data/demo/nouveau_reservoir.yaml")
    r.add_argument("--out", type=Path, default=None, help="output root folder")
    r.add_argument("--workers", type=int, default=None, help="processes (config/optimiser.yaml)")
    r.add_argument("--ia", action="store_true",
                   help="paragraphs by the AI provider of config/ai.yaml (default: rules)")
    c = sub.add_parser(
        "reseau-carte", help="network drawn on the map: checks, design, note, annexes, DXF, INP",
        description=CARTE_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )  # fmt: skip
    c.add_argument("file", type=Path, help="e.g. data/demo/reseau_carte_demo.json")
    c.add_argument("--out", type=Path, default=None, help="output root folder")
    from hydra_etudes.projet import cli as projet_cli

    projet_cli.add_parser(sub)
    from hydra_etudes.scenarios import cli as scenarios_cli

    scenarios_cli.add_parser(sub)
    from hydra_etudes.paiement import cli as paiement_cli

    paiement_cli.add_parser(sub)
    from hydra_etudes.equipement import cli as equipement_cli

    equipement_cli.add_parser(sub)
    from hydra_etudes.terrain import cli as terrain_cli

    terrain_cli.add_parser(sub)
    from hydra_etudes.simulation import cli as simulation_cli

    simulation_cli.add_parser(sub)
    from hydra_etudes.outils import cli as outils_cli

    outils_cli.add_parser(sub)
    args = parser.parse_args(argv)
    # A Windows console or a redirected output is often cp1252: a « ≤ » in a check title must
    # not stop the run after the files are written. Unencodable characters are replaced.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    if args.command == "validate":
        from hydra_etudes import validation

        return validation.main(
            args.refs or validation.REFERENCE_DIR, args.out or validation.OUTPUT_DIR
        )
    if args.command == "demo":
        return _demo(args.out)
    if args.command == "studio":
        return _studio(args.port, not args.no_browser, args.profiles, args.reseau_out)
    if args.command == "import-pl":
        return _import_pl(args.folder, args.out)
    if args.command == "import-dxf":
        return _import_dxf(
            args.file, args.out, epsg=args.epsg, layers=args.layers, tn_layer=args.tn_layer,
            projet_layer=args.projet_layer, unit=args.unit, reverse=args.reverse,
        )  # fmt: skip
    if args.command == "reseau":
        return _reseau(args.profile, args.out)
    if args.command == "profil":
        return _profil(args.file, args.out, args.answers, args.accept_review, args.no_save)
    if args.command == "reseau-batch":
        return _reseau_batch(args.folder, args.out)
    if args.command == "etude-aep":
        return _etude_aep(args.project, args.out)
    if args.command == "nouveau-reservoir":
        return _nouveau_reservoir(args.project, args.out, args.workers, args.ia)
    if args.command == "reseau-carte":
        return _reseau_carte(args.file, args.out)
    if args.command == "projet":
        return projet_cli.run(args)
    if args.command == "scenarios":
        return scenarios_cli.run(args)
    if args.command == "paiement":
        return paiement_cli.run(args)
    if args.command == "equipement":
        return equipement_cli.run(args)
    if args.command == "terrain":
        return terrain_cli.run(args)
    if args.command == "simulation":
        return simulation_cli.run(args)
    if args.command == "outils":
        return outils_cli.run(args)
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
