"""adbguest's own table for the offline checks of tests/adbwire/offline_rules.py.

adbguest only builds bytes in memory. Its source imports nothing that reaches
the network, starts a process or opens a file, so its table allows no call.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.adbwire.offline_rules import Rules, source_problems, table_problems

# The folder of this checkout, not of whichever adbguest is installed.
ROOT = next(
    p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file()
)
RULES = Rules(
    src=ROOT / "src",
    packages=("adbguest",),
    # Module -> why it cannot write a file except through a flagged name.
    approved_imports={
        "__future__": "compiler flags only",
        "dataclasses": "class generation; no file access",
        "hashlib": "hashes bytes or an open stream it is given; opens no path",
        "typing": "annotations",
    },
    # The constant that holds uidrive's read-only flags.
    sibling_flags=frozenset({"_READ_FLAGS"}),
)
CLIPJAR = "adbguest/clipjar.py"


@pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
def test_the_source_keeps_the_rules(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    assert source_problems(source, RULES, RULES.key(path)) == []


def test_the_table_holds_nothing_spare() -> None:
    assert table_problems(RULES) == []


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("import socket", "imports ['socket'] of socket and subprocess"),
        ("import subprocess", "imports ['subprocess'] of socket and subprocess"),
        ("import urllib.request", "imports forbidden modules"),
        ("import json", "can open or change files"),  # not an approved module
        ("import os; os.system('true')", "starts a process through os"),
        ("__import__('json')", "imports by name"),
        ("open('jar', 'wb')", "can open or change files"),
        ("vars()['JAR_SHA256'] = ''", "reaches module globals"),
        ("import hashlib; hashlib.sha256 = None", "changes attributes of modules"),
        ("_READ_FLAGS = 0", "touches _READ_FLAGS"),
    ],
)
def test_each_rule_holds_for_the_helper_builder(line: str, problem: str) -> None:
    source = RULES.path(CLIPJAR).read_text(encoding="utf-8")
    found = source_problems(f"{source}\n{line}\n", RULES, CLIPJAR)
    assert any(text.startswith(problem) for text in found), found
