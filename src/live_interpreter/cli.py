"""The `li` command."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from live_interpreter import __version__
from live_interpreter.client.transcript.model import TranscriptError
from live_interpreter.config import ConfigError, load_config, redact, redact_data, render_toml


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
    except ImportError as exc:
        extra = "engine-cuda" if profile.asr.adapter == "faster-whisper" else "engine-mlx"
        print(
            f"li: {exc.name or 'a dependency'} is not installed; "
            f"install the engine dependencies with uv sync --extra {extra}",
            file=sys.stderr,
        )
        return 1
    except (EngineError, OSError, ValueError, RuntimeError) as exc:
        print(f"li: setup failed: {redact(str(exc))}", file=sys.stderr)
        return 1
    print(redact(f"{profile.name} recognition ready: {profile.asr.describe()}"))
    if profile.mt:
        print(redact(f"{profile.name} translation ready: {profile.mt.describe()}"))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from live_interpreter.doctor import capture_findings, endpoint_findings, report

    config = load_config(args.config)
    return report(endpoint_findings(config) + capture_findings(config))


CLIENT_HINT = "install the client dependencies with uv sync --extra client"


def cmd_start(args: argparse.Namespace) -> int:
    overrides: dict[str, object] = {}
    if args.source:
        overrides["capture.source"] = args.source
    if args.mic:
        overrides["capture.mic"] = True
    if args.copilot is not None:
        overrides["copilot.enabled"] = True
        if args.copilot:
            overrides["copilot.notes"] = args.copilot
    config = load_config(args.config, overrides)
    if args.no_ui:
        from live_interpreter.client.headless import run_headless

        return run_headless(config, args.config, args.file, args.fast, args.title)
    try:
        from live_interpreter.client.ui.captions_window import run_window_session
    except ImportError as exc:
        raise UsageError(f"the caption window needs Qt: {CLIENT_HINT}, or use --no-ui") from exc
    return run_window_session(config, args.config, args.file, args.fast, args.title)


def cmd_copilot_check(args: argparse.Namespace) -> int:
    """Ask the configured model one invented question, to know before a call that it works."""
    from live_interpreter.client.copilot import trial
    from live_interpreter.client.copilot.models import ModelError
    from live_interpreter.client.copilot.notes import NotesError

    try:
        return trial.run(load_config(args.config), args.model, agree=args.agree)
    except (ModelError, NotesError) as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1


def cmd_context(args: argparse.Namespace) -> int:
    """Lists, creates or checks the notes folders of the copilot."""
    from live_interpreter.client.copilot import notes

    data_dir = load_config(args.config).data_dir
    try:
        if args.context_command == "list":
            for name in notes.names(data_dir):
                print(name)
            return 0
        if args.context_command == "new":
            print(notes.new(data_dir, args.name))
            return 0
        found = notes.load(data_dir, args.name)
    except (notes.NotesError, OSError) as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 1
    for file in found.files:
        private = f", {file.private:,} of them private" if file.private else ""
        print(file.left_out() or f"{file.name}: {file.size:,} characters{private}")
    size, used = sum(f.size for f in found.files), sum(f.used for f in found.files)
    print(f"{used:,} of {size:,} characters are used; the limit is {notes.LIMIT:,}.")
    return 1 if found.left_out() else 0


def cmd_app(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    try:
        from live_interpreter.client.ui.menu import run_app
    except ImportError as exc:
        raise UsageError(f"the menu bar app needs Qt: {CLIENT_HINT}") from exc
    return run_app(config, args.config)


def cmd_apps(args: argparse.Namespace) -> int:
    from live_interpreter.client.audio import AudioError
    from live_interpreter.client.audio.tap import helper_path, running_apps

    try:
        apps = running_apps(helper_path())
    except AudioError as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    for bundle, name in sorted(apps, key=lambda app: app[1].casefold()):
        print(f"{name}\t{bundle}")
    return 0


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
    from live_interpreter.client.transcript import history

    directory = _session(args)
    try:
        history.open_markdown(directory)
    except OSError as exc:
        print(f"li: cannot open the transcript of {args.id}: {redact(str(exc))}", file=sys.stderr)
        return 1
    return 0


def cmd_recap(args: argparse.Namespace) -> int:
    from live_interpreter.client.copilot import notes, recap
    from live_interpreter.client.copilot.models import ModelError

    config = load_config(args.config)
    directory = _session(args)
    try:
        if args.again or not (directory / recap.RECAP_JSON).is_file():
            chosen = notes.load(config.data_dir, args.notes or config.copilot.notes)
            recap.create(config, directory, chosen)
        if args.message:
            print(recap.message(directory))
        else:
            print((directory / recap.RECAP_MD).read_text(encoding="utf-8"), end="")
    except (ModelError, notes.NotesError, OSError) as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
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
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    print(f"{len(samples)} public samples ready in {args.cache}")
    return 0


def cmd_eval_run(args: argparse.Namespace) -> int:
    import asyncio
    import json
    from datetime import datetime

    import soundfile as sf

    from live_interpreter.client.endpoints import EndpointError, EnginePool
    from live_interpreter.config import secret
    from live_interpreter.eval.datasets import DatasetError, load_samples
    from live_interpreter.eval.metrics import score
    from live_interpreter.eval.replay import Replay, ReplayError, layout, replay
    from live_interpreter.eval.report import build

    if args.client and (args.url or args.fast):
        raise UsageError("--client plays at real time to the configured endpoints")
    try:
        samples = load_samples(args.cache)
    except DatasetError as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    built = layout(
        [(sf.read(s.audio, dtype="float32")[0], s.english, s.vietnamese) for s in samples]
    )
    realtime = not args.fast

    async def run() -> Replay:
        if args.url:
            token = secret(args.token_env) if args.token_env else None
            return await replay(args.url, token, built.pcm, realtime)
        config = load_config(args.config)
        async with EnginePool(config, args.config) as pool:
            connection = await pool.start()
            return await replay(connection.url, connection.token, built.pcm, realtime)

    shown = screen = None
    try:
        if args.client:
            import numpy as np

            from live_interpreter.eval.client import replay_through_client
            from live_interpreter.eval.screen import score_screen
            from live_interpreter.protocol import SAMPLE_RATE

            wav = args.cache / "stream.wav"  # public samples only, like the rest of the cache
            sf.write(wav, np.frombuffer(built.pcm, "<i2"), SAMPLE_RATE, subtype="PCM_16")
            result = replay_through_client(load_config(args.config), args.config, wav)
            shown = result.shown
            screen = score_screen(result.frames, result.received, result.sent or [])
        else:
            result = asyncio.run(run())
    except (EndpointError, ReplayError, OSError) as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    metrics = score(built.utterances, result.received, result.sent, shown)
    metrics["screen"] = screen
    pace = "realtime" if realtime else "fast"
    report = build(result.engine, pace, metrics, "client" if args.client else "engine")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = args.out or Path("eval/reports") / f"{result.engine.profile}-{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(redact_data(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"word error rate {report['wer']:.1%}, time accuracy {report['time_accuracy']:.0%}, "
        f"non-speech segments {report['nonspeech_segments']}, "
        f"first partial {report['first_partial_ms']}, final {report['final_ms']}, "
        f"pause {report['pause_ms']}"
    )
    if report["chrf"] is not None:
        print(
            f"chrF {report['chrf']}, translation {report['translation_ms']}, "
            f"failed translations {report['failed_translations']}"
        )
    if args.client:
        print(f"caption {report['caption_ms']}")
        print("on screen: " + ", ".join(f"{k} {v}" for k, v in report["screen"].items()))
    print(f"report saved: {out}")
    return 0


def cmd_eval_cases(args: argparse.Namespace) -> int:
    import asyncio
    import json
    from dataclasses import asdict
    from datetime import UTC, datetime

    from live_interpreter.engine.models import EngineError, load_translator
    from live_interpreter.eval.translation_cases import run_cases

    profile = load_config(args.config).profiles.get(args.profile)
    if profile is None or profile.mt is None:
        raise UsageError(f"profile {args.profile!r} does not exist or has no translation model")
    try:
        results = asyncio.run(run_cases(load_translator(profile.mt)))
    except (EngineError, ImportError) as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    for result in results:
        problems = "; ".join(result.problems)
        print(redact(f"FAIL  {result.name}: {problems}" if problems else f"pass  {result.name}"))
    if args.out:
        report = {
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "profile": profile.name,
            "mt": profile.mt.describe(),
            "cases": [asdict(result) for result in results],
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(redact_data(report), ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
    return 1 if any(result.problems for result in results) else 0


def cmd_eval_copilot(args: argparse.Namespace) -> int:
    import json
    from datetime import datetime

    from live_interpreter.client.copilot.models import ModelError
    from live_interpreter.eval.copilot.run import SYSTEMS, evaluate, note_held_out_run
    from live_interpreter.eval.copilot.scenario import DEV, HELD_OUT, load, set_summary
    from live_interpreter.eval.copilot.voice import VoiceError

    held_out = load(HELD_OUT)
    scenarios = held_out if args.held_out else load(DEV)
    if args.only:
        names = {scenario.name for scenario in scenarios}
        for name in args.only:
            if not args.held_out and name in {scenario.name for scenario in held_out}:
                raise UsageError(f"{name} is held out; run the held-out set with --held-out")
            if name not in names:
                raise UsageError(f"no scenario {name!r}; there are {', '.join(sorted(names))}")
        scenarios = [scenario for scenario in scenarios if scenario.name in args.only]
    print(", ".join(f"{k.replace('_', ' ')} {v}" for k, v in set_summary(scenarios).items()))
    if args.list:
        for scenario in scenarios:
            print(f"  {scenario.name}: {scenario.title}")
        return 0
    judge_model = None if args.no_judge else args.judge_model
    try:
        systems = ["copilot"] if args.voice else args.system or list(SYSTEMS)
        report = evaluate(systems, scenarios, args.model, judge_model, print, args.voice)
    except (ModelError, VoiceError) as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
    if args.held_out:
        note_held_out_run(report)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = args.out or Path("eval/reports") / f"copilot-{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, totals in report["systems"].items():
        print(f"\n{name}")
        for key, value in totals.items():
            print(f"  {key.replace('_', ' ')}: {value}")
    print(f"\nmodel requests {report['usage']}, judge {report.get('judge_usage')}")
    print(f"report saved: {out}")
    for name, missed in report["missed_limits"].items():
        print(f"FAIL  {name}: {'; '.join(missed)}")
    return 1 if report["missed_limits"] else 0


def cmd_eval_check(args: argparse.Namespace) -> int:
    import json

    from live_interpreter.eval.report import check, default_baseline

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        path = args.baseline or default_baseline(report)
        baseline = (
            json.loads(path.read_text(encoding="utf-8"))
            if args.baseline or path.is_file()
            else None
        )
    except (OSError, ValueError) as exc:
        print(f"li: cannot read the report or baseline: {redact(str(exc))}", file=sys.stderr)
        return 2
    checks = check(report, baseline)
    for item in checks:
        state = "skip" if item.ok is None else "pass" if item.ok else "FAIL"
        print(redact(f"{state}  {item.name}: {item.detail}"))
    return 1 if any(item.ok is False for item in checks) else 0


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

    doctor = commands.add_parser("doctor", help="check endpoints, models and the LLM server")
    doctor.set_defaults(func=cmd_doctor)

    apps = commands.add_parser("apps", help="list running applications that can be captured")
    apps.set_defaults(func=cmd_apps)

    start = commands.add_parser("start", help="run one session in the foreground")
    start.add_argument("--file", type=Path, help="read audio from a file instead of capturing")
    start.add_argument(
        "--source",
        help="system, or app:<name> to capture one application (default: capture.source)",
    )
    start.add_argument("--mic", action="store_true", help="also capture the microphone")
    start.add_argument(
        "--copilot",
        nargs="?",
        const="",
        metavar="NOTES",
        help="suggest what to say; NOTES names a folder in contexts/ of the data directory",
    )
    start.add_argument("--fast", action="store_true", help="read the file as fast as possible")
    start.add_argument(
        "--no-ui", action="store_true", help="print captions in the terminal, no caption window"
    )
    start.add_argument("--title", help="session title (default: built from the start time)")
    start.set_defaults(func=cmd_start)

    app = commands.add_parser("app", help="run in the menu bar, with the caption window")
    app.set_defaults(func=cmd_app)

    copilot = commands.add_parser("copilot", help="suggestions for what to say in a meeting")
    copilot_commands = copilot.add_subparsers(
        dest="copilot_command", metavar="COMMAND", required=True
    )
    copilot_check = copilot_commands.add_parser(
        "check", help="show who receives the text of a call, and time one invented question"
    )
    copilot_check.add_argument("--model", help="name of a [models.<name>] table")
    copilot_check.add_argument(
        "--agree", action="store_true", help="agree to the recipient without being asked"
    )
    copilot_check.set_defaults(func=cmd_copilot_check)

    context = commands.add_parser("context", help="folders with notes for the copilot")
    context_commands = context.add_subparsers(
        dest="context_command", metavar="COMMAND", required=True
    )
    context_commands.add_parser("list", help="list the folders")
    for name, text in [
        ("new", "create a folder with a file to fill in"),
        ("check", "show what the copilot can use of a folder, and what it leaves out"),
    ]:
        context_commands.add_parser(name, help=text).add_argument("name", metavar="NAME")
    context.set_defaults(func=cmd_context)

    sessions = commands.add_parser("sessions", help="list saved sessions, newest first")
    sessions.set_defaults(func=cmd_sessions)

    for name, func, text in [
        ("show", cmd_show, "print a session's transcript"),
        ("open", cmd_open, "open a session's Markdown transcript in the default application"),
        ("recap", cmd_recap, "print what is left to do after a session; the model writes it once"),
        ("rename", cmd_rename, "change a session's title"),
        ("delete", cmd_delete, "delete a session and all its files"),
        ("export", cmd_export, "regenerate a session's Markdown and JSON files"),
    ]:
        command = commands.add_parser(name, help=text)
        command.add_argument("id", help="session identifier")
        command.set_defaults(func=func)
        if name == "recap":
            command.add_argument("--message", action="store_true", help="only the draft to send")
            command.add_argument("--again", action="store_true", help="write it anew")
            command.add_argument(
                "--notes", metavar="NAME", help="notes folder whose terms correct the transcript"
            )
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
    run = eval_commands.add_parser("run", help="replay the public samples and save a report")
    run.add_argument("--url", help="engine URL (default: the first configured endpoint)")
    run.add_argument("--token-env", help="environment variable that holds the engine token")
    run.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="sample cache directory")
    run.add_argument("--fast", action="store_true", help="send as fast as possible (no latency)")
    run.add_argument(
        "--client",
        action="store_true",
        help="play through the complete client with an offscreen caption window, "
        "and measure caption latency",
    )
    run.add_argument("--out", type=Path, help="report file (default: eval/reports/...)")
    run.set_defaults(func=cmd_eval_run)
    check = eval_commands.add_parser("check", help="compare a report with limits and a baseline")
    check.add_argument("report", type=Path, help="report from li eval run")
    check.add_argument(
        "--baseline", type=Path, help="baseline report (default: eval/baselines/<profile>.json)"
    )
    check.set_defaults(func=cmd_eval_check)
    cases = eval_commands.add_parser(
        "cases", help="translate the invented check set: facts, short and split segments"
    )
    cases.add_argument("--profile", required=True, help="engine profile whose translator to use")
    cases.add_argument("--out", type=Path, help="also save the results as JSON")
    cases.set_defaults(func=cmd_eval_cases)
    copilot = eval_commands.add_parser(
        "copilot", help="play invented meetings to the meeting copilot and score its suggestions"
    )
    copilot.add_argument(
        "--system",
        action="append",
        choices=["copilot", "prototype"],
        help="what to measure (default: all)",
    )
    copilot.add_argument("--only", nargs="+", metavar="NAME", help="only these scenarios")
    copilot.add_argument(
        "--held-out",
        action="store_true",
        help="use the held-out scenarios instead; every such run is written down",
    )
    copilot.add_argument("--list", action="store_true", help="show the set and stop")
    copilot.add_argument(
        "--model",
        default="anthropic/claude-opus-5-6",
        help="model for the suggestions: provider/model through the omp command, or the name of "
        "a [models.<name>] table such as local (default: %(default)s)",
    )
    copilot.add_argument(
        "--judge-model",
        default="anthropic/claude-opus-5-6",
        help="model that judges the wording (default: %(default)s)",
    )
    copilot.add_argument("--no-judge", action="store_true", help="measure timing only")
    copilot.add_argument(
        "--voice",
        action="store_true",
        help="the copilot in a complete session, with the lines spoken by macOS voices",
    )
    copilot.add_argument("--out", type=Path, help="report file (default: eval/reports/...)")
    copilot.set_defaults(func=cmd_eval_copilot)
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
        print(f"li: configuration error: {redact(str(exc))}", file=sys.stderr)
        return 2
    except UsageError as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 2
    except TranscriptError as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 1
