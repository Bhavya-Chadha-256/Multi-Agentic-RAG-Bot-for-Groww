"""Who may import what (Architecture section 4; Implementation task 0.1)."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
PACKAGES = ("guard", "rag", "agents", "link", "approvals", "insights", "store", "jobs", "app", "pulse")

# Project packages each new package may import. Anything missing here is forbidden.
ALLOWED = {
    "guard": set(),
    "store": set(),
    "rag": {"guard", "store", "pulse"},  # rag may import guard (the allowlist)
    "agents": {"rag", "guard", "store", "pulse"},
    "link": {"rag", "guard", "store", "pulse"},
    "insights": {"guard", "store", "pulse"},
    "approvals": {"store", "pulse"},
    "jobs": {"pulse", "link", "rag", "store", "guard"},
    "app": {"agents", "approvals", "link", "insights", "store", "rag", "guard", "pulse"},
}


def imported_packages(package: str) -> set[str]:
    found: set[str] = set()
    for path in (SRC / package).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            found.update(name.split(".")[0] for name in names)
    return (found & set(PACKAGES)) - {package}


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_package_exists_and_imports_only_what_it_may(package: str) -> None:
    assert (SRC / package / "__init__.py").exists()
    assert imported_packages(package) <= ALLOWED[package]


def test_guard_stands_alone() -> None:
    assert imported_packages("guard") == set()


def test_jobs_never_import_the_approval_gate() -> None:  # rule 3
    assert "approvals" not in imported_packages("jobs")
