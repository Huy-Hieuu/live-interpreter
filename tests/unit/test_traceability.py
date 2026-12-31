"""The traceability documents map every spec scenario to tests that exist, to a checklist section,
or, while a change is being built, to a task that is still open."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHANGES = ROOT / "openspec" / "changes"
ACCEPTANCE = ROOT / "docs" / "acceptance.md"
TEST = re.compile(r"`(tests/[\w/]+\.py)::(\w+)`")
CHECKLIST = re.compile(r"acceptance: ([^;|]+)")
TASK = re.compile(r"\btask (\d+\.\d+)")
DOCUMENTS = [
    ("add-mvp-live-interpreter", "traceability.md", 85),
    ("add-meeting-copilot", "traceability-copilot.md", 65),
    ("add-live-app", "traceability-live.md", 20),
    ("redesign-call-screen", "traceability-call-screen.md", 15),
]


def scenarios(change: str) -> dict[str, list[str]]:
    return {
        spec.parent.name: re.findall(r"^#### Scenario: (.+?)\s*$", spec.read_text(), re.M)
        for spec in sorted((CHANGES / change / "specs").glob("*/spec.md"))
    }


def open_tasks(change: str) -> set[str]:
    tasks = (CHANGES / change / "tasks.md").read_text()
    return set(re.findall(r"^- \[ \] (\d+\.\d+) ", tasks, re.M))


def entries(document: str) -> dict[str, dict[str, str]]:
    """Per capability section: scenario name to its coverage cell."""
    found: dict[str, dict[str, str]] = {}
    section = None
    for line in (ROOT / "docs" / document).read_text().splitlines():
        if line.startswith("## "):
            section = found.setdefault(line[3:].strip(), {})
        elif section is not None and line.startswith("| ") and not line.startswith("| ---"):
            name, coverage = (cell.strip() for cell in line.strip("| ").split(" | ", 1))
            if name != "Scenario":
                section[name] = coverage
    return found


@pytest.mark.parametrize(("change", "document", "at_least"), DOCUMENTS)
def test_every_scenario_has_an_entry_and_nothing_else_does(
    change: str, document: str, at_least: int
) -> None:
    expected = scenarios(change)
    mapped = entries(document)
    assert sum(map(len, expected.values())) > at_least
    for capability, names in expected.items():
        assert list(mapped.get(capability, {})) == names, f"docs/{document}: {capability}"
    assert set(mapped) == set(expected)


@pytest.mark.parametrize(("change", "document"), [row[:2] for row in DOCUMENTS])
def test_every_entry_points_at_an_existing_check_or_an_open_task(
    change: str, document: str
) -> None:
    sections = set(re.findall(r"^## (.+?)\s*$", ACCEPTANCE.read_text(), re.M))
    still_open = open_tasks(change)
    for capability, rows in entries(document).items():
        for scenario, coverage in rows.items():
            where = f"{capability}: {scenario}"
            tests = TEST.findall(coverage)
            checklist = [name.strip() for name in CHECKLIST.findall(coverage)]
            tasks = TASK.findall(coverage)
            assert tests or checklist or tasks, f"{where} has no coverage"
            for path, name in tests:
                source = ROOT / path
                assert source.is_file(), f"{where}: {path} does not exist"
                assert f"def {name}(" in source.read_text(), f"{where}: no {name} in {path}"
            for name in checklist:
                assert name in sections, f"{where}: no section {name!r} in docs/acceptance.md"
            for number in tasks:
                assert number in still_open, f"{where}: task {number} is done; name its test"
