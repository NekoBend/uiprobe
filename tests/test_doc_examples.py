"""The Python examples of the docs import what exists.

Every ```python block of README.md and docs/ is parsed, and each of its
imports is run: the module must import and every name taken from it must be
there. Nothing else of an example runs here (the examples talk to a device).
"""

from __future__ import annotations

import ast
import importlib
import re
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
# A block in a list is indented; its lines lose what stands before the fence. The
# last fence may be longer than the first and have spaces or tabs after it.
BLOCK = re.compile(r"^ *```python\n(.*?)^ *`{3,}[ \t]*$", re.MULTILINE | re.DOTALL)


def blocks(text: str) -> list[str]:
    return [textwrap.dedent(match.group(1)) for match in BLOCK.finditer(text)]


def examples() -> list[tuple[str, str]]:
    """Every python example of the docs, with where it is."""
    found = []
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        where = path.relative_to(ROOT).as_posix()
        found += [(f"{where}#{n}", code) for n, code in enumerate(blocks(text), 1)]
    return found


EXAMPLES = examples()
MOVED = {"adbguest", "stateset", "uidrive", "uicrawl"}


def test_a_block_in_a_list_is_found_too() -> None:
    text = "- so:\n\n  ```python\n  import a\n  if a:\n      a.b()\n   ```\n"
    assert blocks(text + "\n```python\nimport c\n```\n") == [
        "import a\nif a:\n    a.b()\n",
        "import c\n",
    ]


def test_a_fence_inside_an_example_does_not_end_it() -> None:
    code = 'x = """\n ```xml\n"""\n'
    assert blocks(f"```python\n{code}```\n") == [code]


@pytest.mark.parametrize("fence", ["```", "````", "``````", "```\t", "```` \t "])
def test_a_longer_last_fence_or_a_tab_after_it_ends_an_example(fence: str) -> None:
    text = f"```python\nimport a\n{fence}\n\ntext\n\n```python\nimport b\n```\n"
    assert blocks(text) == ["import a\n", "import b\n"]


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
