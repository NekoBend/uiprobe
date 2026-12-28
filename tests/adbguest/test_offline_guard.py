"""adbguest's own table for the offline checks of tests/adbwire/offline_rules.py.

adbguest only builds bytes in memory. Its source imports nothing that reaches
the network, starts a process or opens a file, so its table allows no call.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import adbguest
from tests.adbwire.offline_rules import Rules, source_problems, table_problems

RULES = Rules(
    src=Path(adbguest.__file__).parents[1],
    packages=("adbguest",),
    # Module -> why it cannot write a file except through a flagged name.
    approved_imports={
        "__future__": "compiler flags only",
        "dataclasses": "class generation; no file access",
        "hashlib": "digests of bytes already read",
        "typing": "annotations",
    },
)
CLIPJAR = "adbguest/clipjar.py"


@pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
def test_the_source_keeps_the_rules(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    assert source_problems(source, RULES, RULES.key(path)) == []


def test_the_table_holds_nothing_spare() -> None:
    assert table_problems(RULES) == []


@pytest.mark.parametrize(
    "line",
    [
        "import socket",
        "import subprocess",
        "import urllib.request",
        "import json",
        "import os; os.system('true')",
        "__import__('json')",
        "open('jar', 'wb')",
        "vars()['JAR_SHA256'] = ''",
        "hashlib.sha256 = None",
    ],
)
def test_the_table_lets_none_of_these_into_the_helper_builder(line: str) -> None:
    source = RULES.path(CLIPJAR).read_text(encoding="utf-8")
    assert source_problems(f"{source}\n{line}\n", RULES, CLIPJAR)
