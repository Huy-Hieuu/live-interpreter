"""The `li` command."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from live_interpreter import __version__
from live_interpreter.client.transcript.model import TranscriptError
from live_interpreter.config import ConfigError, load_config, render_toml


class UsageError(Exception):
    """A command was asked for something it cannot do; exits with code 2."""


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


def cmd_setup(args: argparse.Namespace) -> int:
    from live_interpreter.engine.models import EngineError, setup_profile

    config = load_config(args.config)
    profile = config.profiles.get(args.profile)
    if profile is None:
        known = ", ".join(config.profiles)
        raise UsageError(f"unknown profile {args.profile!r}; choose from {known}")
    try:
        setup_profile(profile)
    except ImportError:
        print(
            "li: install the mac engine dependencies with uv sync --extra engine-mlx",
            file=sys.stderr,
        )
        return 1
    except (EngineError, OSError, ValueError) as exc:
        print(f"li: setup failed: {exc}", file=sys.stderr)
        return 1
    print(f"{profile.name} recognition ready: {profile.asr.describe()}")
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    if not args.no_ui:
        raise UsageError("the caption window is not available yet; use --no-ui")
    if args.file is None:
        raise UsageError("live capture is not available yet; use --file <path>")
    from live_interpreter.client.headless import run_headless

    return run_headless(load_config(args.config), args.config, args.file, args.fast, args.title)


def _sessions_root(args: argparse.Namespace) -> Path:
    """The sessions directory, after finishing any session a crashed client left open."""
    from live_interpreter.client.transcript import history

    root = history.sessions_dir(load_config(args.config).data_dir)
    for session_id in history.recover_all(root):
        print(f"li: recovered unfinished session {session_id}", file=sys.stderr)
    return root


def _session(args: argparse.Namespace) -> Path:
    from live_interpreter.client.transcript import history

    return history.find_session(_sessions_root(args), args.id)


def cmd_export(args: argparse.Namespace) -> int:
    from live_interpreter.client.transcript import history

    for path in history.write_exports(_session(args)):
        print(path)
    return 0


def cmd_sessions(args: argparse.Namespace) -> int:
    from live_interpreter.client.transcript import history
    from live_interpreter.client.transcript.model import duration

    summaries = history.list_sessions(_sessions_root(args))
    if not summaries:
        print("No sessions yet.")
        return 0
    for s in summaries:
        info = s.info
        marker = " (recovered)" if info.recovered else ""
        print(
            f"{info.id}  {info.started_at:%Y-%m-%d %H:%M}  "
            f"{duration(info.started_at, info.ended_at):>7}  {s.segments:>4} segments  "
            f"{info.title}{marker}"
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from live_interpreter.client.transcript import history
    from live_interpreter.client.transcript.export_md import export_markdown

    print(export_markdown(history.load_transcript(_session(args))), end="")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    import subprocess

    from live_interpreter.client.transcript import history

    directory = _session(args)
    markdown = directory / history.TRANSCRIPT_MD
    if not markdown.is_file():
        history.write_exports(directory)
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.run([opener, str(markdown)], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"li: cannot open {markdown}: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_rename(args: argparse.Namespace) -> int:
    from live_interpreter.client.transcript import history

    history.rename(_session(args), args.title)
    print(f"Renamed {args.id} to {args.title!r}.")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    from live_interpreter.client.transcript import history
    from live_interpreter.client.transcript.journal import read_session

    directory = _session(args)
    if not args.yes:
        title = read_session(directory).title
        try:
            answer = input(f"Delete session {args.id} ({title}) and all its files? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Not deleted.")
            return 0
    history.delete(directory)
    print(f"Deleted {args.id}.")
    return 0


def cmd_eval_fetch(args: argparse.Namespace) -> int:
    from live_interpreter.eval.datasets import DatasetError, fetch

    try:
        samples = fetch(args.cache)
    except (DatasetError, OSError) as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 1
    print(f"{len(samples)} public samples ready in {args.cache}")
    return 0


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

    setup = commands.add_parser("setup", help="download the models for an engine profile")
    setup.add_argument("--profile", required=True, help="engine profile from the configuration")
    setup.set_defaults(func=cmd_setup)

    start = commands.add_parser("start", help="run one session in the foreground")
    start.add_argument("--file", type=Path, help="read audio from a file instead of capturing")
    start.add_argument("--fast", action="store_true", help="read the file as fast as possible")
    start.add_argument("--no-ui", action="store_true", help="print captions in the terminal")
    start.add_argument("--title", help="session title (default: built from the start time)")
    start.set_defaults(func=cmd_start)

    sessions = commands.add_parser("sessions", help="list saved sessions, newest first")
    sessions.set_defaults(func=cmd_sessions)

    for name, func, text in [
        ("show", cmd_show, "print a session's transcript"),
        ("open", cmd_open, "open a session's Markdown transcript in the default application"),
        ("rename", cmd_rename, "change a session's title"),
        ("delete", cmd_delete, "delete a session and all its files"),
        ("export", cmd_export, "regenerate a session's Markdown and JSON files"),
    ]:
        command = commands.add_parser(name, help=text)
        command.add_argument("id", help="session identifier")
        command.set_defaults(func=func)
        if name == "rename":
            command.add_argument("title", help="new title")
        if name == "delete":
            command.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    from live_interpreter.eval.datasets import DEFAULT_CACHE

    evaluation = commands.add_parser("eval", help="measure accuracy and latency on public audio")
    eval_commands = evaluation.add_subparsers(dest="eval_command", metavar="COMMAND", required=True)
    fetch = eval_commands.add_parser("fetch", help="download and verify the public samples")
    fetch.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="sample cache directory")
    fetch.set_defaults(func=cmd_eval_fetch)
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
    except UsageError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 2
    except TranscriptError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 1
