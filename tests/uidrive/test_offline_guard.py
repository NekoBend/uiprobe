"""The offline rules for src/uidrive alone: its table, and the checks.

uidrive opens no socket, starts no process and writes no file; it reaches the
device only through the packages it is built on. Its one file access is the
settings file, opened read-only. The rules themselves are in
tests/adbwire/offline_rules.py.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import uidrive
from tests.adbwire.offline_rules import (
    WRITE_FLAG_NAMES,
    Rules,
    source_problems,
    table_problems,
)
from uidrive import settingsfile

SETTINGS_FILE = "uidrive/settingsfile.py"

RULES = Rules(
    src=Path(uidrive.__file__).parent.parent,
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
        "shlex": "string quoting",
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


def test_every_source_file_is_checked() -> None:
    keys = {RULES.key(path) for path in RULES.sources()}
    assert len(keys) > 10
    assert {SETTINGS_FILE, "uidrive/input.py", "uidrive/cli/commands.py"} <= keys


@pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
def test_the_source_keeps_the_rules(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    assert source_problems(source, RULES, RULES.key(path)) == []


def test_the_table_holds_nothing_spare() -> None:
    assert table_problems(RULES) == []


@pytest.mark.parametrize(
    "added",
    [
        "import socket",
        "import subprocess",
        "import urllib.request",
        "import uicrawl",
        "def f(path):\n    path.write_text('x')",
        "def f(path):\n    return open(path, 'w')",
        "def f(path):\n    return os.open(path, os.O_WRONLY)",
        "def f():\n    os.system('adb devices')",
        "_READ_FLAGS = os.O_WRONLY",
    ],
)
def test_a_forbidden_line_in_the_settings_reader_is_found(added: str) -> None:
    path = RULES.src / SETTINGS_FILE
    source = path.read_text(encoding="utf-8")
    assert source_problems(f"{source}\n\n{added}\n", RULES, SETTINGS_FILE) != []


def test_the_read_flags_cannot_write_at_runtime() -> None:
    for name in WRITE_FLAG_NAMES:
        assert not settingsfile._READ_FLAGS & getattr(os, name, 0), name
    assert os.O_RDONLY == 0  # so no access-mode bit is set
