"""Fail when the repository tracks audio, session data or large files.

Usage: python scripts/check_repo_hygiene.py [REPO_ROOT]
"""

import subprocess
import sys
from pathlib import Path, PurePosixPath

AUDIO_SUFFIXES = {
    ".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".caf", ".pcm",
    ".raw", ".mp4", ".mov", ".mkv", ".webm",
}  # fmt: skip
# Directory names that hold session data, and the file that marks a session directory.
SESSION_DIRS = {"sessions", "recordings", "transcripts"}
SESSION_FILES = {"journal.jsonl"}
MAX_BYTES = 1024 * 1024


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True, text=True
    ).stdout
    return [name for name in out.split("\0") if name]


def problems(root: Path) -> list[str]:
    found: list[str] = []
    for name in tracked_files(root):
        path = PurePosixPath(name)
        if path.suffix.lower() in AUDIO_SUFFIXES:
            found.append(f"{name}: audio file")
        elif SESSION_DIRS.intersection(path.parts[:-1]) or path.name in SESSION_FILES:
            found.append(f"{name}: session data")
        elif (root / name).is_file() and (size := (root / name).stat().st_size) > MAX_BYTES:
            found.append(f"{name}: {size} bytes, over the limit of {MAX_BYTES} bytes")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path.cwd()
    found = problems(root)
    for line in found:
        print(line, file=sys.stderr)
    if found:
        print(f"Repository hygiene check failed: {len(found)} file(s).", file=sys.stderr)
        return 1
    print("Repository hygiene check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
