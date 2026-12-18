"""The `li` command."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from live_interpreter import __version__
from live_interpreter.config import ConfigError, load_config, render_toml


def cmd_config_show(args: argparse.Namespace) -> int:
    print(render_toml(load_config(args.config)), end="")
    return 0


def cmd_engine(args: argparse.Namespace) -> int:
    from live_interpreter.engine.server import run_engine

    overrides = {
        k: v for k, v in (("engine.host", args.host), ("engine.port", args.port)) if v is not None
    }
    config = load_config(args.config, overrides)
    return run_engine(config, args.profile, config.engine.host, config.engine.port, args.managed)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="li", description="Live English to Vietnamese interpreter."
    )
    parser.add_argument("--version", action="version", version=f"li {__version__}")
    parser.add_argument(
        "--config", type=Path, help="configuration file (default: $LI_CONFIG or the user config)"
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    config = commands.add_parser("config", help="configuration")
    config_commands = config.add_subparsers(dest="config_command", metavar="COMMAND", required=True)
    show = config_commands.add_parser("show", help="print the effective configuration")
    show.set_defaults(func=cmd_config_show)

    engine = commands.add_parser("engine", help="run an engine")
    engine.add_argument("--profile", required=True, help="engine profile from the configuration")
    engine.add_argument("--host", help="listen address (default: engine.host, loopback)")
    engine.add_argument("--port", type=int, help="listen port; 0 picks a free one")
    engine.add_argument(
        "--managed", action="store_true", help="stop when standard input closes (used by li)"
    )
    engine.set_defaults(func=cmd_engine)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"li: configuration error: {exc}", file=sys.stderr)
        return 2
