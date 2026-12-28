"""The Python examples of docs/uidrive/python.md import what exists.

Every ```python block of the file is parsed, and each of its imports is run:
the module must import and every name taken from it must be there. Nothing
else of an example runs here (the examples talk to a device).
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

import pytest

ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)
FILES = [ROOT / "docs" / "uidrive" / "python.md"]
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


def test_the_docs_have_python_examples() -> None:
    assert len(EXAMPLES) >= 1
    assert any("from uidrive import" in code for _, code in EXAMPLES)


@pytest.mark.parametrize(("where", "code"), EXAMPLES, ids=[w for w, _ in EXAMPLES])
def test_every_import_of_an_example_exists(where: str, code: str) -> None:
    tree = ast.parse(code, filename=where)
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
