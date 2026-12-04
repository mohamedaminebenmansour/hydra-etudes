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
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
