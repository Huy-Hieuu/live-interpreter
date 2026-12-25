"""The notes for a call: the Markdown, text, Word and PDF files of one folder. What is marked
private helps the model to decide and is never said."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

CONTEXTS = "contexts"
LIMIT = 24_000  # characters: about 6,000 tokens in every request
READ = 4 * LIMIT  # of a PDF, whose pages take time; the rest could not be used anyway


class NotesError(Exception):
    """The notes cannot be used; the message names the folder."""


_FIGURE = re.compile(r"\d[\d,.:]*\d|\d")


@dataclass(frozen=True)
class File:
    """What became of one file of the folder."""

    name: str
    size: int = 0  # characters
    private: int = 0  # of them, never said
    used: int = 0
    problem: str = ""  # why nothing of it could be read

    def left_out(self) -> str:
        """What the user has to know about it, or an empty text when all of it is used."""
        if self.problem:
            return f"{self.name}: {self.problem}"
        if self.used == self.size:
            return ""
        size = f"{'more than ' if self.size >= READ else ''}{self.size:,}"
        if not self.used:
            return f"{self.name}: not used, no room for its {size} characters"
        return f"{self.name}: only {self.used:,} of {size} characters are used"


@dataclass(frozen=True)
class Notes:
    public: str = ""
    private: str = ""
    files: tuple[File, ...] = ()

    def guidance(self) -> str:
        """The private part for the model, without its figures: what it does not know, it
        cannot say, and the figures never leave this Mac."""
        return _FIGURE.sub("(hidden)", self.private)

    def left_out(self) -> list[str]:
        return [text for file in self.files if (text := file.left_out())]


_MARK = re.compile(r"[\s\-*•]*(?:\(private\)|private:)", re.IGNORECASE)
# A line that looks like a heading to a reader: "Private notes:", "PRIVATE", "**Private**"
_HEADING = re.compile(r"[\W_]*private(?:\s+\w+){0,2}[\W_]*$", re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_LOWEST = 6  # level of a heading that any other heading ends


def parse(text: str) -> Notes:
    """Private are lines that begin with "(private)" or "Private:", and sections whose heading
    contains "private", up to the next heading of the same or a higher level."""
    public: list[str] = []
    private: list[str] = []
    level = 0  # of the private section, 0 outside of one
    for line in _COMMENT.sub("", text).splitlines():
        depth = len(line) - len(line.lstrip("#"))
        if depth and line[depth : depth + 1] == " ":
            if "private" in line.lower():
                level = min(level, depth) if level else depth
            elif level and depth <= level:
                level = 0
        elif _HEADING.match(line):
            level = level or _LOWEST
        (private if level or _MARK.match(line) else public).append(line)
    return Notes("\n".join(public).strip(), "\n".join(private).strip())


# Files ----------------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class _Unreadable(Exception):
    """The message is the reason for the user."""


def _plain(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise _Unreadable("is not saved as UTF-8 text") from None


def _paragraph(node: ElementTree.Element, headings: dict[str, int]) -> str:
    """One line. A line break inside the paragraph becomes a space, so that "(private)" at its
    beginning covers all of it."""
    kinds = {f"{_W}t": None, f"{_W}br": " ", f"{_W}cr": " ", f"{_W}tab": " "}
    parts = [n.text or "" if n.tag == f"{_W}t" else " " for n in node.iter() if n.tag in kinds]
    text = " ".join("".join(parts).split())
    style = node.find(f"{_W}pPr/{_W}pStyle")
    level = headings.get(style.get(f"{_W}val", ""), 0) if style is not None else 0
    return f"{'#' * level} {text}" if level and text else text


def _word(path: Path) -> str:
    """The paragraphs of a .docx file, which is zipped XML; a table row becomes one line."""
    try:
        with zipfile.ZipFile(path) as archive:
            body = ElementTree.fromstring(archive.read("word/document.xml")).find(f"{_W}body")
            styles = "word/styles.xml"
            known = archive.read(styles) if styles in archive.namelist() else b"<none/>"
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, RuntimeError):
        raise _Unreadable("is damaged or protected by a password") from None
    headings: dict[str, int] = {}
    for style in ElementTree.fromstring(known).iter(f"{_W}style"):  # their IDs are translated
        name = style.find(f"{_W}name")
        found = re.match(r"heading (\d)", name.get(f"{_W}val", "") if name is not None else "")
        if found:
            headings[style.get(f"{_W}styleId", "")] = int(found[1])
    lines: list[str] = []

    def add(node: ElementTree.Element) -> None:
        for child in node:
            if child.tag == f"{_W}p":
                lines.append(_paragraph(child, headings))
            elif child.tag == f"{_W}tr":
                cells = child.iter(f"{_W}tc")
                texts = [" ".join(_paragraph(p, {}) for p in c.iter(f"{_W}p")) for c in cells]
                lines.append(" | ".join(text for text in texts if text))
            else:  # a table, a content control and so on
                add(child)

    if body is not None:
        add(body)
    return "\n".join(lines)


def _pdf(path: Path) -> str:
    """A PDF has neither headings nor paragraphs, only lines. So nobody can tell where something
    private ends, and all that follows it is private as well."""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise _Unreadable("PDF files need uv sync --extra client") from None
    lines: list[str] = []
    size = 0
    try:
        for page in PdfReader(path).pages:
            found = [line.strip().lstrip("#") for line in page.extract_text().splitlines()]
            lines += found
            size += sum(map(len, found))
            if size >= READ:
                break
    except Exception:  # the library raises many kinds for damaged and protected files
        raise _Unreadable("is damaged or protected by a password") from None
    for i, line in enumerate(lines):
        if _MARK.match(line) or _HEADING.match(line):
            lines.insert(i, "# Private")
            break
    return "\n".join(lines)


READERS: dict[str, Callable[[Path], str]] = {
    ".md": _plain,
    ".txt": _plain,
    ".docx": _word,
    ".pdf": _pdf,
}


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


def _read(path: Path) -> tuple[Notes, str]:
    """What one file says, and why it says nothing."""
    if path.is_dir():
        return Notes(), "is a folder; put the files beside it"
    if not (reader := READERS.get(path.suffix.lower())):
        return Notes(), f"cannot be read; use {', '.join(READERS)}"
    try:
        found = parse(reader(path))
    except _Unreadable as exc:
        return Notes(), str(exc)
    except OSError as exc:
        return Notes(), f"cannot be read ({exc.strerror})"
    return found, "" if found.public or found.private else "contains no text"


def load(data_dir: Path, name: str) -> Notes:
    """All notes of the folder in the order of their names; an empty name means no notes.
    `files` says what is left out."""
    if not name:
        return Notes()
    path = folder(data_dir, name)
    if not path.is_dir():
        raise NotesError(f"there is no notes folder {path}")
    # Each file is parsed alone, so that a private section ends with its file. The private
    # part is kept first: leaving it out could make a suggestion cross a limit he has set.
    listed = [p for p in sorted(path.iterdir()) if not p.name.startswith((".", "~$"))]
    found = [(p.name, *_read(p)) for p in listed]
    private = "\n\n".join(n.private for _, n, _ in found if n.private)
    if len(private) > LIMIT:
        raise NotesError(f"the private notes in {path} are longer than {LIMIT} characters")
    room = LIMIT - len(private)
    public: list[str] = []
    files: list[File] = []
    for file, n, problem in found:
        text = n.public
        if len(text) > room:  # up to the end of a line: half a figure would be a wrong one
            text = text[: text.rfind("\n", 0, room + 1) + 1].rstrip()
        room -= len(text)
        if text:
            public.append(text)
        own = len(n.private)
        files.append(File(file, len(n.public) + own, own, len(text) + own, problem))
    return Notes("\n\n".join(public), private, tuple(files))


TEMPLATE = """\
# {name}
<!-- Short facts, one per line. Text in these brackets is not read. Example:
Me: Minh (Min, Ming)
Others: Karen (owner), Tom
First version: product list and repair calendar, 6 weeks, 9500 dollars.
Not included: card payment.
-->
Me:
Others:

## Limits (private)
<!-- This section guides the copilot and is never said. Example:
Lowest price 8800 dollars.
-->
"""


def new(data_dir: Path, name: str) -> Path:
    """A folder with a file to fill in."""
    path = folder(data_dir, name)
    if path.exists():
        raise NotesError(f"{path} exists already")
    path.mkdir(parents=True)
    file = path / "notes.md"
    file.write_text(TEMPLATE.format(name=name), encoding="utf-8")
    return file
