"""The Python examples of the docs import what exists.

Every ```python block of README.md and docs/ is parsed, and each of its
imports is run: the module must import and every name taken from it must be
there. Nothing else of an example runs here (the examples talk to a device).
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
BLOCK = re.compile(r"^```python\n(.*?)^```", re.MULTILINE | re.DOTALL)


def examples() -> list[tuple[str, str]]:
    """Every python example of the docs, with where it is."""
    found = []
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for number, match in enumerate(BLOCK.finditer(text), 1):
            found.append(
                (f"{path.relative_to(ROOT).as_posix()}#{number}", match.group(1))
            )
    return found


EXAMPLES = examples()
MOVED = {"adbguest", "stateset", "uidrive", "uicrawl"}


def test_the_docs_have_python_examples() -> None:
    assert len(EXAMPLES) >= 4
    assert {where.split("#")[0] for where, _ in EXAMPLES} >= {
        "README.md",
        "docs/python.md",
    }


@pytest.mark.parametrize(("where", "code"), EXAMPLES, ids=[w for w, _ in EXAMPLES])
def test_every_import_of_an_example_exists(where: str, code: str) -> None:
    tree = ast.parse(code, filename=where)
    # These packages were part of uiprobe and may be installed beside it: an example
    # of theirs belongs to their documentation, and is not run here.
    named = {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    named |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {name.split(".")[0] for name in named} & MOVED, where
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                importlib.import_module(alias.name)
        elif isinstance(node, ast.ImportFrom):
            assert node.module is not None
            assert node.level == 0
            module = importlib.import_module(node.module)
            for alias in node.names:
                assert hasattr(module, alias.name), (where, node.module, alias.name)
