"""The notes for a call: Markdown and text files of one folder. What is marked private helps the
model to decide and is never said."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

CONTEXTS = "contexts"
LIMIT = 24_000  # characters: about 6,000 tokens in every request
SUFFIXES = {".md", ".txt"}


class NotesError(Exception):
    """The notes cannot be used; the message names the folder."""


_FIGURE = re.compile(r"\d[\d,.:]*\d|\d")


@dataclass(frozen=True)
class Notes:
    public: str = ""
    private: str = ""
    dropped: int = 0  # characters beyond the limit

    def guidance(self) -> str:
        """The private part for the model, without its figures: what it does not know, it
        cannot say, and the figures never leave this Mac."""
        return _FIGURE.sub("(hidden)", self.private)


def parse(text: str) -> Notes:
    """Private are lines that begin with "(private)" and sections whose heading contains
    "private", up to the next heading of the same or a higher level."""
    public: list[str] = []
    private: list[str] = []
    level = 0  # of the private section, 0 outside of one
    for line in text.splitlines():
        depth = len(line) - len(line.lstrip("#"))
        if depth and line[depth : depth + 1] == " ":
            if "private" in line.lower():
                level = min(level, depth) if level else depth
            elif level and depth <= level:
                level = 0
        marked = line.lstrip(" -*").lower().startswith("(private)")
        (private if level or marked else public).append(line)
    return Notes("\n".join(public).strip(), "\n".join(private).strip())


def folder(data_dir: Path, name: str) -> Path:
    if not name or name != Path(name).name or name.startswith("."):
        raise NotesError(f"{name!r} is not the name of a notes folder")
    return data_dir / CONTEXTS / name


def names(data_dir: Path) -> list[str]:
    """The notes folders there are."""
    root = data_dir / CONTEXTS
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def load(data_dir: Path, name: str) -> Notes:
    """All notes of the folder in the order of their names; an empty name means no notes."""
    if not name:
        return Notes()
    path = folder(data_dir, name)
    if not path.is_dir():
        raise NotesError(f"there is no notes folder {path}")
    texts = []
    for file in sorted(path.iterdir()):
        if file.suffix.lower() in SUFFIXES and file.is_file():
            try:
                texts.append(file.read_text(encoding="utf-8").strip())
            except (OSError, UnicodeDecodeError) as exc:
                raise NotesError(f"cannot read {file}: {type(exc).__name__}") from None
    # Each file is parsed alone, so that a private section ends with its file. The private
    # part is kept first: leaving it out could make a suggestion cross a limit he has set.
    found = [parse(text) for text in texts]
    private = "\n\n".join(n.private for n in found if n.private)
    public = "\n\n".join(n.public for n in found if n.public)
    if len(private) > LIMIT:
        raise NotesError(f"the private notes in {path} are longer than {LIMIT} characters")
    room = LIMIT - len(private)
    return Notes(public[:room], private, max(0, len(public) - room))
