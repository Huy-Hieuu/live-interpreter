"""What the copilot knows: the notes with every kind of file, the terms, and the call so far."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

import pytest
from support import write_config

from live_interpreter.cli import main
from live_interpreter.client.copilot import notes
from live_interpreter.client.copilot.gate import People
from live_interpreter.client.copilot.memory import LIMIT, Memory
from live_interpreter.client.copilot.notes import NotesError
from live_interpreter.client.copilot.terms import Terms
from live_interpreter.client.copilot.turns import ME, THEM, Line
from live_interpreter.eval.copilot.scenario import DEV, load

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def paragraph(text: str, style: str = "") -> str:
    kind = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    runs = "<w:r><w:br/></w:r>".join(f"<w:r><w:t>{part}</w:t></w:r>" for part in text.split("\n"))
    return f"<w:p>{kind}{runs}</w:p>"


def word(path: Path, *parts: str) -> None:
    """A document whose heading styles have the IDs that a German Word gives them."""
    styles = "".join(
        f'<w:style w:styleId="berschrift{n}"><w:name w:val="heading {n}"/></w:style>'
        for n in (1, 2)
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{styles}</w:styles>')
        body = f'<w:document xmlns:w="{W}"><w:body>{"".join(parts)}</w:body></w:document>'
        archive.writestr("word/document.xml", body)


def pdf(path: Path, *lines: str) -> None:
    """One page of text, written by hand so that no other library is needed."""
    shown = "".join(f"({line}) Tj T* " for line in lines)
    stream = f"BT /F1 12 Tf 14 TL 72 720 Td {shown}ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for n, text in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{text}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    start = len(out)
    out += f"xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\n"
    path.write_text(out + f"startxref\n{start}\n%%EOF\n")


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    folder = tmp_path / "contexts" / "shop"
    folder.mkdir(parents=True)
    return folder


def test_word_files_keep_headings_tables_and_the_private_part(tmp_path: Path, shop: Path) -> None:
    table = (
        f"<w:tbl><w:tr><w:tc>{paragraph('Support')}</w:tc>"
        f"<w:tc>{paragraph('90 dollars')}</w:tc></w:tr></w:tbl>"
    )
    word(
        shop / "offer.docx",
        paragraph("Me: Minh"),
        table,
        paragraph("(private) Lowest price\n8800 dollars."),
        paragraph("Private limits", "berschrift2"),
        paragraph("Never on Sundays."),
        paragraph("Dates", "berschrift1"),
        paragraph("Start on 1 June."),
    )
    found = notes.load(tmp_path, "shop")
    assert found.public.splitlines() == [
        "Me: Minh",
        "Support | 90 dollars",
        "# Dates",
        "Start on 1 June.",
    ]
    assert "8800" in found.private and "Sundays" in found.private
    assert found.left_out() == []


def test_everything_after_a_private_mark_in_a_pdf_is_private(tmp_path: Path, shop: Path) -> None:
    pdf(shop / "a.pdf", "The bike costs 300 dollars.", "Private notes", "Lowest price", "250.")
    pdf(shop / "b.pdf", "It is blue.", "Private: he may pay", "only 260 dollars.")
    found = notes.load(tmp_path, "shop")
    assert found.public.split("\n\n") == ["The bike costs 300 dollars.", "It is blue."]
    assert "250" in found.private and "260" in found.private


@pytest.mark.parametrize("heading", ["Private notes:", "PRIVATE", "**Private**", "- Private -"])
def test_a_line_that_looks_like_a_private_heading_is_one(heading: str) -> None:
    found = notes.parse(f"## Offer\nIt costs 90.\n{heading}\nLowest is 80.\n## Dates\nJune.")
    assert "80" not in found.public and "June" in found.public


def test_a_sentence_about_private_things_is_no_heading() -> None:
    assert "June" in notes.parse("Their data must stay private.\nStart in June.").public


def test_what_cannot_be_read_is_named_and_the_rest_is_used(tmp_path: Path, shop: Path) -> None:
    (shop / "a.md").write_text("The bike costs 300 dollars.")
    (shop / "broken.docx").write_bytes(b"PK not a document")
    (shop / "broken.pdf").write_bytes(b"%PDF-1.4 nothing")
    (shop / "empty.txt").write_text("<!-- to do -->\n")
    (shop / "latin.txt").write_bytes("Größe".encode("latin-1"))
    (shop / "old").mkdir()
    (shop / "photo.png").write_bytes(b"\xff\xfe")
    (shop / ".DS_Store").write_bytes(b"\0")
    (shop / "~$offer.docx").write_bytes(b"\0")
    found = notes.load(tmp_path, "shop")
    assert found.public == "The bike costs 300 dollars."
    named = [text.split(":")[0] for text in found.left_out()]
    assert named == ["broken.docx", "broken.pdf", "empty.txt", "latin.txt", "old", "photo.png"]


def test_notes_over_the_limit_keep_whole_lines_and_the_private_part(
    tmp_path: Path, shop: Path
) -> None:
    line = "The price is 1,000 dollars.\n"
    (shop / "a.md").write_text(line * 600)
    (shop / "b.md").write_text(line * 600 + "# Private\nThe limit is 10 days.")
    (shop / "c.md").write_text(line * 600)
    found = notes.load(tmp_path, "shop")
    assert len(found.public) + len(found.private) <= notes.LIMIT
    assert set(found.public.splitlines()) == {line.strip(), ""}
    assert "10 days" in found.private
    [part, nothing] = found.left_out()
    assert part.startswith("b.md: only") and nothing.startswith("c.md: not used")


@pytest.mark.parametrize("name", ["missing", "../shop", ".hidden", "/etc"])
def test_a_wrong_folder_name_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(NotesError):
        notes.load(tmp_path, name)


def test_the_commands_create_list_and_check_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = ["--config", str(write_config(tmp_path))]

    def li(*args: str) -> tuple[int, str]:
        code = main([*config, "context", *args])
        out = capsys.readouterr()
        return code, out.out + out.err

    code, text = li("new", "bike-shop")
    file = Path(text.strip())
    assert code == 0 and file.is_relative_to(tmp_path / "data" / "contexts" / "bike-shop")
    assert li("list") == (0, "bike-shop\n")
    # the examples in the new file are no facts
    fresh = notes.load(tmp_path / "data", "bike-shop")
    assert "Karen" not in fresh.public and "8800" not in fresh.private
    assert People.of(fresh.public) == People.of("")
    assert li("new", "bike-shop")[0] == 1  # what he wrote is never overwritten
    assert li("check", "bike-shop")[0] == 0
    file.write_text("The bike costs 300 dollars.\n" * 2000)
    code, text = li("check", "bike-shop")
    assert code == 1
    assert "notes.md: only 23,995 of 55,999" in text and "the limit is 24,000" in text
    assert li("check", "nothing")[0] == 1


# Terms ----------------------------------------------------------------------------------------

TERMS = Terms.of(
    """We use GitHub.
## Terms
Kubernetes, PostgreSQL, Kafka (cough car, calf car), Argo CD
- Harbor Point: the new building
- Terraform, Prometheus, Databricks, Snowflake, Vietcombank, Sentry
## Dates
The Redis move is in June.
"""
)


@pytest.mark.parametrize(
    ("heard", "meant"),
    [
        ("an outage with cough car. What happened?", "an outage with Kafka. What happened?"),
        ("Is Calf  Car slow?", "Is Kafka slow?"),
        ("How many cooper netties clusters?", "How many Kubernetes clusters?"),
        ("which version of post grass sequel are you on", "which version of PostgreSQL are you on"),
        ("terra form, snow flake and data bricks", "Terraform, Snowflake and Databricks"),
        ("Is it at harbour point?", "Is it at Harbor Point?"),
    ],
)
def test_misheard_terms_are_corrected(heard: str, meant: str) -> None:
    assert TERMS.correct(heard) == meant


def test_ordinary_sentences_stay_as_they_are() -> None:
    lines = [line.text for scenario in load(DEV) for line in scenario.lines]
    lines += [
        "It breaks on a Sunday.",  # the sounds of Databricks
        "He always promotes the same people.",  # of Prometheus
        "There is no flag, so no flag is needed.",  # of Snowflake
        "We avoid combining the two.",  # of Vietcombank
        "My car makes me cough, and the calf is sick.",
        "Send three of them to the harbour, that's the point.",
        "Post it on the grass. Sequel comes later.",
    ]
    assert len(lines) > 200
    known = {"PostgreSQL", "Kubernetes", "Argo CD", "Kafka"}
    for line in lines:
        if not any(term in line for term in known):
            assert TERMS.correct(line) == line


# Memory ---------------------------------------------------------------------------------------


def long_call(minutes: int) -> list[Line]:
    """One line every ten seconds, with a figure in every sixth."""
    talk = ["The garden is green in summer and white in winter.", "We painted all the walls."]
    return [
        Line(
            ME if i % 5 == 0 else THEM,
            f"Room {i} is on floor {i % 9}." if i % 6 == 0 else talk[i % 2],
            i * 10_000,
            i * 10_000 + 4000,
        )
        for i in range(minutes * 6)
    ]


def test_a_date_from_forty_minutes_ago_comes_back() -> None:
    call = long_call(45)
    call[20] = Line(THEM, "We start on the ninth of March, by the way.", 200_000, 204_000)
    call[24] = Line(THEM, "How often do we get a version?", 240_000, 244_000)
    call[25] = Line(ME, "Every Friday.", 245_000, 246_000)
    now = call[-1].end_ms
    memory = Memory()
    start = memory.recall(call, now, "Does the start still work for you?")
    assert "We start on the ninth of March, by the way." in [line.text for line in start]
    version = memory.recall(call, now, "When will we see a new version?")
    # the answer is found through its question, and keeps its speaker
    assert (ME, "Every Friday.") in [(line.who, line.text) for line in version]
    assert [line.end_ms for line in version] == sorted(line.end_ms for line in version)
    assert not any(line.end_ms >= 100_000 for line in memory.recall(call, 100_000, "the start"))


def test_three_hours_make_a_request_neither_longer_nor_slow() -> None:
    sizes = []
    for minutes in (30, 180):
        call = long_call(minutes)
        memory = Memory()
        memory.recall(call, call[-1].end_ms, "Which room is green?")
        started = time.perf_counter()
        found = memory.recall(call, call[-1].end_ms, "Which room is green?")
        assert time.perf_counter() - started < 0.1
        sizes.append(sum(len(line.text) for line in found))
    assert max(sizes) <= LIMIT and abs(sizes[0] - sizes[1]) < 100
