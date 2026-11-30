"""CLI: python -m hydra_etudes <command>."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hydra_etudes")
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate", help="compare the engine with tests/reference/ref_*.yaml")
    v.add_argument("--refs", type=Path, default=None, help="reference folder")
    v.add_argument("--out", type=Path, default=None, help="output folder")
    args = parser.parse_args(argv)

    if args.command == "validate":
        from hydra_etudes import validation

        return validation.main(
            args.refs or validation.REFERENCE_DIR, args.out or validation.OUTPUT_DIR
        )
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
