"""The offline rules for src/uidrive alone: its table, and the checks.

uidrive opens no socket, starts no process and writes no file; it reaches the
device only through the packages it is built on. It opens a file in one place,
the reader of the settings file, and read-only. The shared rules are in
tests/adbwire/offline_rules.py; `local_problems` adds two of uidrive's own: no
other way to read a file (the reader of the settings file serves no other
module), and no other name for `os`, by which the shared rules would not know
its calls.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from tests.adbwire.offline_rules import (
    WRITE_FLAG_NAMES,
    Rules,
    source_problems,
    table_problems,
)
from uidrive import settingsfile

SETTINGS_FILE = "uidrive/settingsfile.py"
# The source next to these tests, not a package that is installed.
ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)

RULES = Rules(
    src=ROOT / "src",
    packages=("uidrive",),
    siblings=("adbguest", "adbwire", "stateset", "uiprobe"),
    # Module -> why it cannot write a file except through a flagged name.
    approved_imports={
        "__future__": "compiler flags only",
        "argparse": "reads arguments; FileType is flagged",
        "collections.abc": "abstract base classes",
        "contextlib": "no file access",
        "dataclasses": "class generation",
        "datetime": "dates and times",
        "os": "every opener, writer and remover is flagged",
        "pathlib": "its writers are matched on any receiver",
        "re": "regular expressions",
        "shlex": "string quoting (kept as a name of uidrive.clipboard)",
        "stat": "mode constants",
        "sys": "streams that are already open",
        "tomllib": "parses text that was already read",
        "typing": "annotations",
        "unicodedata": "character tables",
    },
    # The settings file's reader: one read-only open.
    allowed_calls={SETTINGS_FILE: frozenset({"os.open(path, _READ_FLAGS)"})},
    read_flags={SETTINGS_FILE: "_READ_FLAGS"},
)


# Each opens a file: the two readers of a path, and the option by which argparse
# reads arguments from a file that an argument names.
FILE_READERS = frozenset({"read_text", "read_bytes", "fromfile_prefix_chars"})
# The reader of the settings file: no other module may use it for another file.
OWN_READER = "_read_bytes"


def names_in(node: ast.AST) -> list[str]:
    """Return the names that `node` itself uses, imports or passes by keyword."""
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.keyword):
        return [node.arg or ""]
    if isinstance(node, ast.ImportFrom):
        return [alias.name for alias in node.names]
    return []


def local_problems(source: str, filename: str) -> list[str]:
    """Return what breaks the rules that hold for uidrive only."""
    refused = FILE_READERS | (set() if filename == SETTINGS_FILE else {OWN_READER})
    found = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, "lineno", 0)
        found += [
            f"line {line}: {n} reads a file" for n in names_in(node) if n in refused
        ]
        if isinstance(node, ast.Import):
            found += [
                f"line {line}: os is imported as {alias.asname}"
                for alias in node.names
                if alias.name.split(".")[0] == "os" and alias.asname not in {None, "os"}
            ]
    return found


def test_every_source_file_is_checked() -> None:
    keys = {RULES.key(path) for path in RULES.sources()}
    assert len(keys) > 10
    assert {SETTINGS_FILE, "uidrive/input.py", "uidrive/cli/commands.py"} <= keys


@pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
def test_the_source_keeps_the_rules(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    assert source_problems(source, RULES, RULES.key(path)) == []
    assert local_problems(source, RULES.key(path)) == []


def test_the_table_holds_nothing_spare() -> None:
    assert table_problems(RULES) == []


@pytest.mark.parametrize(
    ("added", "problem"),
    [
        ("import socket", "of socket and subprocess"),
        ("import subprocess", "of socket and subprocess"),
        ("import urllib.request", "imports forbidden modules"),
        # A module that is not in the table may open files.
        ("import uicrawl", "can open or change files"),
        ("def f(path):\n    path.write_text('x')", "can open or change files"),
        ("def f(path):\n    return open(path, 'w')", "can open or change files"),
        ("def f(p):\n    return os.open(p, os.O_WRONLY)", "can open or change files"),
        ("def f():\n    os.system('adb devices')", "starts a process"),
        ("_READ_FLAGS = os.O_WRONLY", "not a read-only os flag"),
    ],
)
def test_a_forbidden_line_in_the_settings_reader_is_found(
    added: str, problem: str
) -> None:
    path = RULES.src / SETTINGS_FILE
    source = path.read_text(encoding="utf-8")
    found = source_problems(f"{source}\n\n{added}\n", RULES, SETTINGS_FILE)
    assert any(problem in text for text in found), found


@pytest.mark.parametrize(
    ("added", "problem"),
    [
        ("def f(path):\n    return path.read_text()", "read_text reads a file"),
        ("def f(path):\n    return Path(path).read_bytes()", "read_bytes reads a file"),
        ("def f(path):\n    read = path.read_text", "read_text reads a file"),
        (
            "ArgumentParser(fromfile_prefix_chars='@')",
            "fromfile_prefix_chars reads a file",
        ),
        (
            "def f(parser):\n    parser.fromfile_prefix_chars = '@'",
            "fromfile_prefix_chars reads a file",
        ),
        ("from uidrive.settingsfile import _read_bytes", "_read_bytes reads a file"),
        ("def f(p):\n    settingsfile._read_bytes(p, p)", "_read_bytes reads a file"),
        ("import os as _os\n_os.popen('x')", "os is imported as _os"),
        ("def f():\n    import os.path as p", "os is imported as p"),
    ],
)
def test_the_local_rules_find_each_form(added: str, problem: str) -> None:
    key = "uidrive/cli/commands.py"
    source = (RULES.src / key).read_text(encoding="utf-8")
    assert local_problems(source, key) == []
    found = local_problems(f"{source}\n\n{added}\n", key)
    assert len(found) == 1
    assert found[0].endswith(problem)


def test_the_read_flags_cannot_write_at_runtime() -> None:
    for name in WRITE_FLAG_NAMES:
        assert not settingsfile._READ_FLAGS & getattr(os, name, 0), name
    assert os.O_RDONLY == 0  # so no access-mode bit is set
