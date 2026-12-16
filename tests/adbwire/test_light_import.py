"""What importing adbwire brings in: the standard library, and no asyncio.

A command-line tool pays for its imports at every run, so a tool that does not
use asyncio must not load it through adbwire. The tests may start no process,
so the source is read instead of a fresh interpreter: every import statement
of adbwire, at the top of a module or inside a function. A module of the
standard library can import asyncio in its turn (``unittest.mock`` does), so
the ones adbwire uses are listed.
"""

from __future__ import annotations

import ast
import sys

import pytest

from .conftest import _PROJECT_ROOT

# The modules as they are written in adbwire, since a package may load less than
# its parts do (``unittest`` and ``unittest.mock``). Before a name is added,
# ``python -c "import NAME, sys; print('asyncio' in sys.modules)"`` must print
# False.
USED = frozenset(
    {
        "__future__",
        "collections.abc",
        "contextlib",
        "dataclasses",
        "errno",
        "ipaddress",
        "json",
        "os",
        "pathlib",
        "re",
        "selectors",
        "shlex",
        "socket",
        "subprocess",
        "sys",
        "time",
        "typing",
        "unicodedata",
    }
)

SOURCE = sorted((_PROJECT_ROOT / "src" / "adbwire").glob("**/*.py"))


def imported(source: str) -> set[str]:
    """The modules that `source` imports, at any depth of it."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            # A relative import stays inside adbwire.
            found.add("adbwire" if node.level else str(node.module))
    return {name for name in found if name.partition(".")[0] != "adbwire"}


@pytest.mark.parametrize("path", SOURCE, ids=lambda path: path.name)
def test_a_module_imports_only_what_is_listed(path) -> None:
    assert imported(path.read_text(encoding="utf-8")) <= USED


def test_the_list_holds_the_standard_library_without_asyncio() -> None:
    packages = {name.partition(".")[0] for name in USED}
    assert packages <= sys.stdlib_module_names - {"asyncio"}


def test_the_modules_are_found() -> None:
    assert {"__init__.py", "adb.py", "pin.py"} <= {path.name for path in SOURCE}


def test_an_import_is_seen_wherever_it_stands() -> None:
    source = (
        "import asyncio.events as e\n"
        "def f():\n    from concurrent.futures import Future\n"
        "    from . import adb\n    import requests, adbwire.pin\n"
    )
    assert imported(source) == {"asyncio.events", "concurrent.futures", "requests"}
