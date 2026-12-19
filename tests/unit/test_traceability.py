"""docs/traceability.md maps every spec scenario to tests that exist or to a checklist section."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "openspec" / "changes" / "add-mvp-live-interpreter" / "specs"
TRACEABILITY = ROOT / "docs" / "traceability.md"
ACCEPTANCE = ROOT / "docs" / "acceptance.md"
TEST = re.compile(r"`(tests/[\w/]+\.py)::(\w+)`")
CHECKLIST = re.compile(r"acceptance: ([^;|]+)")


def scenarios() -> dict[str, list[str]]:
    return {
        spec.parent.name: re.findall(r"^#### Scenario: (.+?)\s*$", spec.read_text(), re.M)
        for spec in sorted(SPECS.glob("*/spec.md"))
    }


def entries() -> dict[str, dict[str, str]]:
    """Per capability section: scenario name to its coverage cell."""
    found: dict[str, dict[str, str]] = {}
    section = None
    for line in TRACEABILITY.read_text().splitlines():
        if line.startswith("## "):
            section = found.setdefault(line[3:].strip(), {})
        elif section is not None and line.startswith("| ") and not line.startswith("| ---"):
            name, coverage = (cell.strip() for cell in line.strip("| ").split(" | ", 1))
            if name != "Scenario":
                section[name] = coverage
    return found


def test_every_scenario_has_an_entry_and_nothing_else_does() -> None:
    expected = scenarios()
    mapped = entries()
    assert sum(map(len, expected.values())) > 100
    for capability, names in expected.items():
        assert list(mapped.get(capability, {})) == names, f"docs/traceability.md: {capability}"
    assert set(mapped) == set(expected)


def test_every_entry_points_at_an_existing_test_or_checklist_section() -> None:
    sections = set(re.findall(r"^## (.+?)\s*$", ACCEPTANCE.read_text(), re.M))
    for capability, rows in entries().items():
        for scenario, coverage in rows.items():
            where = f"{capability}: {scenario}"
            tests = TEST.findall(coverage)
            checklist = [name.strip() for name in CHECKLIST.findall(coverage)]
            assert tests or checklist, f"{where} has no coverage"
            for path, name in tests:
                source = ROOT / path
                assert source.is_file(), f"{where}: {path} does not exist"
                assert f"def {name}(" in source.read_text(), f"{where}: no {name} in {path}"
            for name in checklist:
                assert name in sections, f"{where}: no section {name!r} in docs/acceptance.md"
