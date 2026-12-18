"""The `li` command."""

import argparse
from collections.abc import Sequence

from live_interpreter import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="li", description="Live English to Vietnamese interpreter."
    )
    parser.add_argument("--version", action="version", version=f"li {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0
