"""Check the data-privacy requirements on a running system.

    uv run python scripts/check_privacy.py session --file PUBLIC.wav [--config FILE]
    uv run python scripts/check_privacy.py find-audio --since EPOCH [--root DIR ...]

`session` runs `li start --file ... --no-ui` with the configuration, records the network
destinations of the client and its child processes (the managed engine) with lsof while it
runs, then searches for audio files created meanwhile. Allowed destinations are loopback
addresses, the hosts of the configured URL endpoints and, when the copilot is on and the user
agreed to its recipient, the hosts of its model. Run it once with the default
configuration, once with the GPU endpoint, and once with the internet connection off.

`find-audio` only searches, for the machine that runs the engine: pass the start time that
`session` printed. Both exit with status 1 when they find a problem.
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

AUDIO_SUFFIXES = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".caf", ".pcm"}
AUDIO_MAGIC = (b"RIFF", b"fLaC", b"OggS", b"ID3", b"FORM", b"caff")
SAMPLE_S = 0.2


def descendants(pid: int) -> list[int]:
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    children = [int(line) for line in out.split()]
    return children + [grand for child in children for grand in descendants(child)]


def destinations(pids: list[int]) -> set[str]:
    """Remote ends of the open internet sockets of the processes, as host:port."""
    out = subprocess.run(
        ["lsof", "-nP", "-a", "-i", "-p", ",".join(map(str, pids))],
        capture_output=True,
        text=True,
    ).stdout
    found = set()
    for line in out.splitlines()[1:]:
        name = line.split()[8] if len(line.split()) > 8 else ""
        if "->" in name:
            found.add(name.split("->", 1)[1])
    return found


def host_of(destination: str) -> str:
    return destination.rsplit(":", 1)[0].strip("[]")


def allowed(destination: str, hosts: set[str]) -> bool:
    host = host_of(destination)
    try:
        return ipaddress.ip_address(host).is_loopback or host in hosts
    except ValueError:
        return host in hosts


def endpoint_hosts(config: Path | None) -> set[str]:
    from live_interpreter.config import load_config

    hosts = set()
    for endpoint in load_config(config).endpoints:
        if endpoint.url and (host := urlsplit(endpoint.url).hostname):
            hosts.add(host)
    return hosts


def copilot_hosts(config: Path | None) -> set[str]:
    """The addresses of the copilot's model now: lsof shows addresses, not names. Empty when
    the copilot is off or the user has not agreed to the recipient."""
    from live_interpreter.client.copilot import consent
    from live_interpreter.client.copilot.models.factory import create_model, model_hosts
    from live_interpreter.config import load_config

    settings = load_config(config)
    if not settings.copilot.enabled:
        return set()
    recipient = create_model(settings).recipient
    if recipient is None or not consent.agreed(settings.data_dir, recipient):
        return set()
    addresses: set[str] = set()
    for host in model_hosts(settings):
        try:
            addresses |= {str(info[4][0]) for info in socket.getaddrinfo(host, 443)}
        except OSError:
            continue  # without the network there is no connection to allow
    return addresses


def find_audio(since: float, roots: list[Path]) -> list[Path]:
    """Files changed after `since` that are audio by name or by their first bytes."""
    found = []
    for root in roots:
        for directory, _, files in os.walk(root, onerror=lambda error: None):
            for name in files:
                path = Path(directory, name)
                try:
                    info = path.lstat()  # links are not followed; pipes would block a read
                    if not stat.S_ISREG(info.st_mode) or info.st_mtime < since:
                        continue
                    with path.open("rb") as file:
                        head = file.read(4)
                except OSError:
                    continue
                if path.suffix.lower() in AUDIO_SUFFIXES or head.startswith(AUDIO_MAGIC):
                    found.append(path)
    return found


def default_roots() -> list[Path]:
    return [Path.home(), Path(tempfile.gettempdir())]


def report_audio(files: list[Path]) -> int:
    for path in files:
        print(f"FAIL  audio file created during the session: {path}")
    if not files:
        print("pass  no audio file was created")
    return 1 if files else 0


def cmd_session(args: argparse.Namespace) -> int:
    since = time.time()
    print(f"session started at {since:.0f} (pass it to find-audio on the engine's machine)")
    command = [sys.executable, "-m", "live_interpreter"]
    command += ["--config", str(args.config)] if args.config else []
    command += ["start", "--file", str(args.file), "--no-ui"]
    seen: set[str] = set()
    hosts = endpoint_hosts(args.config) | copilot_hosts(args.config)
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as client:
        while client.poll() is None:
            seen |= destinations([client.pid, *descendants(client.pid)])
            time.sleep(SAMPLE_S)
        stderr = client.stderr.read().decode() if client.stderr else ""
    problems = 0
    if client.returncode != 0:
        print(f"FAIL  the session did not complete:\n{stderr}")
        problems += 1
    else:
        print("pass  the session completed")
    hosts |= copilot_hosts(args.config)  # the addresses of a provider can change meanwhile
    for destination in sorted(seen):
        ok = allowed(destination, hosts)
        print(f"{'pass' if ok else 'FAIL'}  destination {destination}")
        problems += not ok
    if not seen:
        print("pass  no connection was open while sampling")
    roots = args.root or default_roots()
    played = args.file.resolve()
    problems += report_audio([p for p in find_audio(since, roots) if p.resolve() != played])
    return 1 if problems else 0


def cmd_find_audio(args: argparse.Namespace) -> int:
    return report_audio(find_audio(args.since, args.root or default_roots()))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Check the data-privacy requirements.")
    commands = parser.add_subparsers(dest="command", required=True)
    session = commands.add_parser("session", help="run a session and watch it")
    session.add_argument("--file", type=Path, required=True, help="public audio to play")
    session.add_argument("--config", type=Path, help="client configuration")
    session.add_argument("--root", type=Path, action="append", help="where to search for audio")
    session.set_defaults(func=cmd_session)
    find = commands.add_parser("find-audio", help="search for audio files created since")
    find.add_argument("--since", type=float, required=True, help="Unix time")
    find.add_argument("--root", type=Path, action="append", help="where to search")
    find.set_defaults(func=cmd_find_audio)
    args = parser.parse_args(argv[1:])
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
