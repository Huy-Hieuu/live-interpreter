"""Check the dependency rules between the parts of the live_interpreter package.

The rules come from design.md, "Component boundaries and package layout".
Usage: python scripts/check_import_boundaries.py [PACKAGE_DIR]
"""

import ast
import sys
from pathlib import Path

PACKAGE = "live_interpreter"
QT_PACKAGES = ("PySide6", "PyQt6", "shiboken6")

# (modules the rule applies to, project modules they may import, rule text)
RULES: list[tuple[str, tuple[str, ...], str]] = [
    ("protocol", ("protocol",), "protocol imports nothing from the project"),
    ("engine", ("", "engine", "protocol", "config"), "engine imports only protocol and config"),
    ("client", ("", "client", "protocol", "config"), "client imports only protocol and config"),
    ("engine.adapters", ("engine.ports",), "adapters import only engine.ports"),
    ("client.transcript", ("client.transcript",), "transcript knows nothing outside itself"),
]


def module_name(package_dir: Path, path: Path) -> str:
    parts = [PACKAGE, *path.relative_to(package_dir).with_suffix("").parts]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imported_modules(tree: ast.Module, module: str, is_package: bool) -> list[str]:
    """Every module named by an import statement, with relative imports resolved."""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".")
                base = base[: len(base) - node.level + (1 if is_package else 0)]
                stem = ".".join([*base, node.module] if node.module else base)
            else:
                stem = node.module or ""
            names.append(stem)
            # `from pkg import name` may import the submodule pkg.name.
            names.extend(f"{stem}.{alias.name}" for alias in node.names)
    return names


def within(name: str, prefix: str) -> bool:
    """True when the dotted name is the prefix module or inside it ("" is the whole package)."""
    full = f"{PACKAGE}.{prefix}" if prefix else PACKAGE
    return name == full or name.startswith(full + ".")


def allowed_import(name: str, allowed: tuple[str, ...], top_modules: set[str]) -> bool:
    parts = name.split(".")
    if len(parts) == 1 or (len(parts) == 2 and parts[1] not in top_modules):
        return "" in allowed  # the package root itself or a name defined in it, like __version__
    return any(prefix and within(name, prefix) for prefix in allowed)


def violations(package_dir: Path) -> list[str]:
    found: list[str] = []
    top_modules = {p.stem for p in package_dir.glob("*.py")} | {
        p.parent.name for p in package_dir.glob("*/__init__.py")
    }
    for path in sorted(package_dir.rglob("*.py")):
        module = module_name(package_dir, path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imports = imported_modules(tree, module, path.name == "__init__.py")
        project = [name for name in imports if within(name, "")]
        where = path.relative_to(package_dir.parent)
        for scope, allowed, rule in RULES:
            if not within(module, scope):
                continue
            found += [
                f"{where}: imports {name} ({rule})"
                for name in project
                if not allowed_import(name, allowed, top_modules)
            ]
        if not within(module, "engine.models") and not within(module, "engine.adapters"):
            found += [
                f"{where}: imports {name} (only engine.models imports adapters)"
                for name in project
                if within(name, "engine.adapters")
            ]
        is_qt_module = within(module, "client.ui") and (
            module.endswith("_window") or module.endswith(".menu")
        )
        if not is_qt_module:
            found += [
                f"{where}: imports {name} (only client/ui windows and menu import Qt)"
                for name in imports
                if name.split(".")[0] in QT_PACKAGES
            ]
    return sorted(set(found))


def main(argv: list[str]) -> int:
    default = Path(__file__).resolve().parents[1] / "src" / PACKAGE
    package_dir = Path(argv[1]) if len(argv) > 1 else default
    found = violations(package_dir)
    for line in found:
        print(line, file=sys.stderr)
    if found:
        print(f"Import boundary check failed: {len(found)} violation(s).", file=sys.stderr)
        return 1
    print("Import boundary check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
