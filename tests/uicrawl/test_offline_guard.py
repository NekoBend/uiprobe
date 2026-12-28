"""The source of uicrawl uses no network and creates only the files it should.

The rules are those of tests/adbwire/offline_rules.py. This file holds what is
particular to uicrawl, the table `RULES`, and applies the checks to every file
of src/uicrawl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.adbwire.offline_rules import (
    CREATE_BINARY,
    CREATE_TEXT,
    MAKE_FOLDER,
    WRITE_DATA,
    Rules,
    source_problems,
    table_problems,
)

ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)

RULES = Rules(
    src=ROOT / "src",
    packages=("uicrawl",),
    # Held to the same rules by checks of their own.
    siblings=("adbwire", "stateset", "uidrive", "uiprobe"),
    # Module -> why it cannot write a file except through a flagged name.
    approved_imports={
        "__future__": "compiler flags only",
        "argparse": "reads arguments; FileType is flagged",
        "collections.abc": "abstract base classes",
        "contextlib": "context-manager helpers; no file access",
        "dataclasses": "class generation; no file access",
        "datetime": "dates and times",
        "errno": "error number constants",
        "hashlib": "digests of bytes already read",
        "html": "html.escape() returns a string; no file access",
        "json": "dump() writes only to a stream that something else opened",
        "os": "every opener, writer and remover is flagged, and so is bare use",
        "pathlib": "its writers are matched on any receiver",
        "re": "regular expressions",
        "stat": "mode constants",
        "subprocess": "starts processes, not files (desktop.py only)",
        "sys": "streams that are already open; .write and .truncate are flagged",
        "time": "clocks",
        "typing": "annotations",
        "unicodedata": "character tables",
    },
    allowed_calls={
        # `uicrawl init` creates the settings file; an existing one is an error.
        "uicrawl/settings.py": frozenset({CREATE_TEXT}),
        # The run folder: new files and new folders only.
        "uicrawl/runlog.py": frozenset(
            {MAKE_FOLDER, CREATE_TEXT, CREATE_BINARY, WRITE_DATA}
        ),
        # The page of `tree --html`: one new file and the write into it.
        "uicrawl/htmlfile.py": frozenset({CREATE_TEXT, WRITE_DATA}),
    },
    # The desktop notification tool is started with `subprocess`.
    restricted_imports={"uicrawl/desktop.py": ("subprocess",)},
    # The read-only flags of uidrive/settingsfile.py: not to be touched here.
    sibling_flags=frozenset({"_READ_FLAGS"}),
    plain_os_sys=frozenset({"uicrawl/settings.py"}),
    write_handles={"uicrawl/htmlfile.py": ("save_html", CREATE_TEXT)},
    explained_calls={
        "uicrawl/runlog.py": {
            WRITE_DATA: (
                "one helper writes to the handle that it is given; its callers open"
                " that handle with the two create-only helpers of the file"
            ),
        },
    },
)


@pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
def test_the_source_keeps_the_rules(path):
    source = path.read_text(encoding="utf-8")
    assert source_problems(source, RULES, RULES.key(path)) == []


def test_every_file_of_the_package_is_checked():
    # The files are found from this checkout, not from an installed copy.
    found = [RULES.key(path) for path in RULES.sources()]
    package = ROOT / "src" / "uicrawl"
    assert found == [RULES.key(path) for path in sorted(package.rglob("*.py"))]
    assert {"uicrawl/__init__.py", "uicrawl/crawl_driver/send.py"} <= set(found)


def test_the_table_holds_nothing_spare():
    assert table_problems(RULES) == []


def test_only_these_files_have_an_exception():
    # Written out a second time: a wider table has to change this test as well.
    assert RULES.restricted_imports == {"uicrawl/desktop.py": ("subprocess",)}
    create_text = r"open(path, 'x', encoding='utf-8', newline='\n')"
    assert RULES.allowed_calls == {
        "uicrawl/settings.py": {create_text},
        "uicrawl/runlog.py": {
            "os.mkdir(path, 448)",  # 0o700
            create_text,
            "open(path, 'xb')",
            "handle.write(data)",
        },
        "uicrawl/htmlfile.py": {create_text, "handle.write(data)"},
    }


NETWORK = "imports forbidden modules"
RESTRICTED = "of socket and subprocess"
FILES = "can open or change files"


@pytest.mark.parametrize(
    ("name", "planted", "problem"),
    [
        ("uicrawl/crawl/engine.py", "import socket", RESTRICTED),
        ("uicrawl/crawl/engine.py", "import ssl", NETWORK),
        ("uicrawl/crawl/engine.py", "import subprocess", RESTRICTED),
        ("uicrawl/crawl/engine.py", 'open("x", "x")', FILES),
        ("uicrawl/desktop.py", "import socket", RESTRICTED),
        ("uicrawl/desktop.py", 'Path("x").write_text("")', FILES),
        ("uicrawl/htmlfile.py", 'os.replace("a", "b")', FILES),
        ("uicrawl/runlog.py", 'os.remove("x")', FILES),
        ("uicrawl/settings.py", 'open("x", "w")', FILES),
        ("uicrawl/settings.py", "import errno as os", "binds one of"),
        ("uicrawl/settings.py", "_READ_FLAGS = 0", "touches _READ_FLAGS"),
    ],
)
def test_a_planted_line_is_found(name, planted, problem):
    source = RULES.path(name).read_text(encoding="utf-8")
    found = source_problems(f"{source}\n{planted}\n", RULES, name)
    assert any(problem in text for text in found), found
