"""Start Hydra Studio the simple way (plan phase 7, docs/INSTALL_WINDOWS.md).

`hydra-studio` (or `python -m hydra_etudes` with no command, or the Windows shortcut) starts the
Studio on this computer and opens the browser. On the first start, when the projects folder is
empty, the example of config/projects.yaml `first_run_example` is created and opened, so a fresh
install shows a real project at once. Nothing here calculates.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from hydra_etudes.config import load_config
from hydra_etudes.projet.repository import ProjectRepository, default_root


def prepare(root: Path | None = None) -> str | None:
    """Create the first-run example when there is no project yet; returns its id (else None)."""
    from hydra_etudes.projet import examples

    repo = ProjectRepository(root or default_root())
    if repo.ids():
        return None
    eid = load_config("projects").get("first_run_example")
    if not eid or eid not in examples.catalogue():
        return None
    return examples.materialise(eid, repo).id


def start_path(pid: str | None) -> str:
    """Page opened in the browser: the new project's first step, or the list of projects."""
    return f"/?projet={pid}#/p-projet" if pid else "/#/projets"


def main(argv: list[str] | None = None) -> int:
    from hydra_etudes.__main__ import _studio

    parser = argparse.ArgumentParser(prog="hydra-studio", description="Hydra Studio (PROTOTYPE)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args(argv)
    pid = prepare()
    if pid:
        print(f"Premier démarrage : projet exemple « {pid} » créé dans {default_root()}")
    return _studio(args.port, not args.no_browser, path=start_path(pid))


if __name__ == "__main__":
    raise SystemExit(main())
