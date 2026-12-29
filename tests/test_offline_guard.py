"""Static checks: the code talks only to adb and only creates new files.

It talks to the configured adb server alone, on localhost by default.

The code is src/uiprobe, src/adbwire, src/adbguest, src/stateset, src/uidrive and
src/uicrawl, held to the same rules. The checks are in
tests/adbwire/offline_rules.py, whose docstring says what is flagged and how to
approve an import or allow a call. This file holds the table of the six
packages (`RULES`), applies the checks to every source file, and tests the
checks themselves.

Network and process rules: no network library anywhere, `socket` and
`subprocess` only in adbwire/adb.py, and `subprocess` also in uicrawl/desktop.py
(the desktop notification), no import by name, no process started through `os`,
and no import that gives `os` another name.

Rules for files:

The packages must never delete, rename, truncate or overwrite a file. Four
modules create files, three in src/uicrawl (settings.py, runlog.py,
htmlfile.py) and one in src/uiprobe (pngfile.py), each through the call sites
listed in ALLOWED_CALLS. settings.py creates the settings file through its
create-only `open(path, 'x', encoding='utf-8', newline='\\n')` (an existing
file is an error); the one read-only open of a path is in its reader,
settingsfile.py (see below). runlog.py creates files and folders through four
calls, each with exactly one call site there: `os.mkdir(path, 0o700)` (a new
folder with mode 0o700, on which src/uicrawl/runlog.py says more; no
`exist_ok`, no parents), `open(path, 'x', encoding='utf-8', newline='\\n')` and
`open(path, 'xb')` (create-only: an existing file is an error), and
`handle.write(data)` (the write into a file that was just created). pngfile.py
(the screenshot file) has only two of them, `open(path, 'xb')` and
`handle.write(data)`, each with exactly one call site there. htmlfile.py (the
page of `uicrawl tree --html`) has the other two, the create-only text
`open(path, 'x', encoding='utf-8', newline='\\n')` and `handle.write(data)`,
each with exactly one call site there. Each allowance holds only in its own
file: a changed call, or an allowed call in a file whose entry does not list
it, is flagged. An entry covers exactly one call site: a second identical call
is flagged, and `test_each_allowed_call_has_exactly_one_site` fails. A stale
entry (one that no longer matches any call) fails
`test_allowed_calls_are_used`.

The settings reader has one read-only call, `os.open(path, _READ_FLAGS)`, in
uidrive/settingsfile.py only. It is allowed because its flags cannot write:
the flags are passed through the module constant `_READ_FLAGS`, whose
definition is checked by AST (`read_flags_problems`) and whose runtime value is
checked to hold none of O_WRONLY, O_RDWR, O_CREAT, O_TRUNC, O_APPEND, O_EXCL and
O_TEMPORARY. In the reader and in settings.py, `os` and `sys` may be bound only
by the top-level `import os` and `import sys` (`unapproved_bindings`).

After approving a module, add a regression vector to
`test_file_changes_are_found` or `test_a_never_approved_import_is_flagged`.

Scope: the guard is a review aid, not a defense against deliberate evasion.
Known limits include routes through re-exported modules (for example os.path.os
or subprocess.os), reflection, and names or keys built at runtime; review covers
those. The runtime guard in conftest.py judges deletes, renames and truncates,
and also blocks write-mode opens inside the repository.
"""

from __future__ import annotations

import ast
import os
import sys
import tomllib
from dataclasses import fields, replace
from pathlib import Path

import pytest

from tests.adbwire import offline_rules
from tests.adbwire.offline_rules import (
    FORBIDDEN_MODULES,
    NEVER_APPROVE,
    READ_FLAG_NAMES,
    RESTRICTED_MODULES,
    WRITE_FLAG_NAMES,
    Rules,
    banned_imports,
    dynamic_imports,
    foreign_bindings,
    imported_modules,
    is_under,
    module_attribute_changes,
    namespace_routes,
    process_starters,
    read_flags_problems,
    source_problems,
    table_problems,
    unapproved_bindings,
)

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "src" / "uiprobe"
# The adb transport package: held to the same rules as uiprobe.
ADBWIRE_DIR = ROOT / "src" / "adbwire"
# The helpers placed on a device: held to the same rules too.
ADBGUEST_DIR = ROOT / "src" / "adbguest"
# The app start and stop and the vibration: held to the same rules too.
STATESET_DIR = ROOT / "src" / "stateset"
# The input that is sent to a device: held to the same rules too.
UIDRIVE_DIR = ROOT / "src" / "uidrive"
# The crawler, the settings file, the run folder and the tree: held to the same
# rules too; its per-file allowances are keyed "uicrawl/<file>".
UICRAWL_DIR = ROOT / "src" / "uicrawl"
# The settings file reader, the one place with a read-only open of a path.
READER = UIDRIVE_DIR / "settingsfile.py"
ADB_MODULE = ADBWIRE_DIR / "adb.py"
# desktop.py starts the desktop notification tool: `subprocess`, not `socket`.
DESKTOP_MODULE = "desktop.py"  # in src/uicrawl
DESKTOP_ALLOWED = ["subprocess"]

# The only modules the packages may import (relative imports and their own
# modules aside): full dotted name -> why it cannot write a file except through
# names this check already flags. Anything else is flagged, whatever it is.
APPROVED_IMPORTS: dict[str, str] = {
    "__future__": "compiler flags only",
    "html": "html.escape() returns a string; the module has no file access",
    "argparse": "reads arguments; FileType is flagged, output goes to given streams",
    "collections.abc": "abstract base classes",
    "contextlib": "context-manager helpers; no file access",
    "dataclasses": "class generation; no file access",
    "datetime": "dates and times",
    "errno": "error number constants",
    "hashlib": "digests of bytes already read",
    "io": "its openers (open, FileIO, open_code) are flagged; BytesIO is memory",
    "ipaddress": "address parsing",
    "json": "dump() writes only to a stream that something else opened",
    "os": "every opener, writer and remover is in FLAGGED_NAMES; bare use is flagged",
    "pathlib": "its writers are in PATH_METHODS and matched on any receiver",
    "re": "regular expressions",
    "secrets": "random values",
    "selectors": "waits on sockets that are already open; no file access",
    "shlex": "string quoting",
    "socket": "network, not files (adbwire/adb.py only, see the test of that name)",
    "stat": "mode constants",
    "subprocess": (
        "starts processes, not files (adbwire/adb.py and desktop.py only, and the"
        " process guard)"
    ),
    "sys": (
        "streams; .write/.truncate are flagged on any receiver (sys.stdout.write "
        "too), but print(..., file=sys.stdout) is not flagged and only reaches "
        "streams that are already open"
    ),
    "time": "clocks",
    "tomllib": "parses TOML text that the caller already read; no file access",
    "typing": "annotations",
    "unicodedata": "character tables",
    "xml.etree.ElementTree": "parses text; write() and write_c14n() are flagged",
}

RUNLOG_MKDIR = offline_rules.MAKE_FOLDER
RUNLOG_OPEN_TEXT = offline_rules.CREATE_TEXT
RUNLOG_OPEN_BINARY = offline_rules.CREATE_BINARY
RUNLOG_WRITE = offline_rules.WRITE_DATA
RUNLOG_CALLS = (RUNLOG_MKDIR, RUNLOG_OPEN_TEXT, RUNLOG_OPEN_BINARY, RUNLOG_WRITE)
# The screenshot file: one create-only binary open and the one write after it.
PNGFILE_CALLS = (RUNLOG_OPEN_BINARY, RUNLOG_WRITE)
# The page of `tree --html`: one create-only text open and the one write after it.
HTMLFILE_CALLS = (RUNLOG_OPEN_TEXT, RUNLOG_WRITE)

# The permitted call sites: path under src -> calls as `ast.unparse`
# prints them. Each has a reason; keep the list short.
ALLOWED_CALLS: dict[str, frozenset[str]] = {
    # Discard output after a broken pipe: only the null device, write-only.
    "uiprobe/_clishared.py": frozenset({"os.open(os.devnull, os.O_WRONLY)"}),
    # Not files: `datetime.replace` and `bytes.replace`.
    "uiprobe/device/reads.py": frozenset(
        {"datetime.now(UTC).astimezone().replace(microsecond=0)"}
    ),
    # Not files: `bytes.replace`, and `getattr(element, field)` in `find`, which
    # reads the text, resource_id or content_desc attribute of a UI element
    # (`field` is one of those three literals, never a file name).
    "uiprobe/model.py": frozenset(
        {"raw.replace(b'\\x00', b'')", "getattr(element, field)"}
    ),
    # Settings file. Creates the file for `uicrawl init`: mode "x" fails
    # when the path exists, so an existing file is never opened for writing.
    "uicrawl/settings.py": frozenset(
        {"open(path, 'x', encoding='utf-8', newline='\\n')"}
    ),
    # The settings file's reader, shared by `uidrive key` and the crawl: the
    # one read-only open, whose flags are the constant `_READ_FLAGS`, whose
    # definition and value are checked below (`test_the_read_flags_are_read_only_*`).
    "uidrive/settingsfile.py": frozenset({"os.open(path, _READ_FLAGS)"}),
    # The run folder writer creates new files and one folder per call site, and
    # never opens an existing one: mode 'x' fails when the file exists and
    # os.mkdir fails when the folder exists or its parent is missing.
    "uicrawl/runlog.py": frozenset(RUNLOG_CALLS),
    # The screenshot writer creates one new file and writes the image into it:
    # mode 'xb' fails when anything is at the path, a link and a folder
    # included. It makes no folder and opens no text file.
    "uiprobe/pngfile.py": frozenset(PNGFILE_CALLS),
    # The page writer of `uicrawl tree --html` creates one new text file and
    # writes the page into it: mode 'x' fails when anything is at the path, a
    # link included. It makes no folder and opens no binary file.
    "uicrawl/htmlfile.py": frozenset(HTMLFILE_CALLS),
}

RULES = Rules(
    src=ROOT / "src",
    packages=("uiprobe", "adbwire", "adbguest", "stateset", "uidrive", "uicrawl"),
    approved_imports=APPROVED_IMPORTS,
    allowed_calls=ALLOWED_CALLS,
    restricted_imports={
        "adbwire/adb.py": ("socket", "subprocess"),
        "uicrawl/desktop.py": ("subprocess",),
    },
    # adbwire/adb.py sets a field of a frozen dataclass in `__post_init__` with
    # `object.__setattr__`.
    namespace_uses={"adbwire/adb.py": ("__setattr__",)},
    read_flags={"uidrive/settingsfile.py": "_READ_FLAGS"},
    plain_os_sys=frozenset({"uidrive/settingsfile.py", "uicrawl/settings.py"}),
    write_handles={
        "uiprobe/pngfile.py": ("save_png", RUNLOG_OPEN_BINARY),
        "uicrawl/htmlfile.py": ("save_html", RUNLOG_OPEN_TEXT),
    },
    explained_calls={
        "uiprobe/device/reads.py": {
            "datetime.now(UTC).astimezone().replace(microsecond=0)": "a date, no file"
        },
        "uiprobe/model.py": {
            "raw.replace(b'\\x00', b'')": "bytes, no file",
            "getattr(element, field)": "reads one of three text fields of an element",
        },
        "uicrawl/runlog.py": {
            RUNLOG_WRITE: (
                "one helper writes to the handle that it is given; its callers open"
                " that handle with the two create-only helpers of the file"
            ),
        },
    },
)
SOURCES = RULES.sources()
source_id = RULES.key  # a test id that tells the packages apart
allowlist_key = RULES.key
key_path = RULES.path


def file_changes(
    source: str,
    filename: str = "",
    allowed: dict[str, frozenset[str]] | None = None,
) -> list[int]:
    """Apply `offline_rules.file_changes` with this table, or with `allowed`."""
    rules = RULES if allowed is None else replace(RULES, allowed_calls=allowed)
    return offline_rules.file_changes(source, rules, filename)


def allowed_call_counts(source: str, filename: str) -> dict[str, int]:
    """Apply `offline_rules.allowed_call_counts` with this table."""
    return offline_rules.allowed_call_counts(source, RULES, filename)


def write_handle_problems(
    source: str, saver: str = "save_png", opener: str = RUNLOG_OPEN_BINARY
) -> list[str]:
    """Apply `offline_rules.write_handle_problems`, to pngfile.py by default."""
    return offline_rules.write_handle_problems(source, saver, opener)


def test_sources_were_found():
    assert SOURCE_DIR.joinpath("errors.py") in SOURCES
    assert SOURCE_DIR.joinpath("model.py") in SOURCES
    assert ADBWIRE_DIR.joinpath("errors.py") in SOURCES
    assert ADBWIRE_DIR.joinpath("adb.py") in SOURCES
    assert ADBGUEST_DIR.joinpath("clipjar.py") in SOURCES
    assert STATESET_DIR.joinpath("apps.py") in SOURCES
    assert UIDRIVE_DIR.joinpath("input.py") in SOURCES
    assert UICRAWL_DIR.joinpath("settings.py") in SOURCES
    assert READER in SOURCES


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_no_network_libraries(path):
    found = banned_imports(path.read_text(encoding="utf-8"), FORBIDDEN_MODULES)
    assert not found, f"{path.name} imports forbidden modules: {found}"


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_socket_and_subprocess_only_in_adb(path):
    found = banned_imports(path.read_text(encoding="utf-8"), RESTRICTED_MODULES)
    if path == UICRAWL_DIR / DESKTOP_MODULE:
        assert found == DESKTOP_ALLOWED, f"{path.name} imports {found}"
    elif path != ADB_MODULE:
        assert not found, f"{path.name} imports {found}; only adbwire/adb.py may"


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_no_dynamic_imports(path):
    lines = dynamic_imports(path.read_text(encoding="utf-8"))
    assert not lines, f"{path.name} imports by name at lines {lines}"


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_processes_are_started_only_by_subprocess_in_adb(path):
    lines = process_starters(path.read_text(encoding="utf-8"))
    assert not lines, f"{path.name} starts a process through os at lines {lines}"


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_sources_only_create_new_files(path):
    key = allowlist_key(path)
    lines = file_changes(path.read_text(encoding="utf-8"), key)
    assert not lines, f"{path.name} can open or change files at lines {lines}"


def test_every_allowlist_key_names_one_existing_file():
    """Keys are paths under src, so none can stand for two files."""
    assert len(set(ALLOWED_CALLS)) == len(ALLOWED_CALLS)
    for key in ALLOWED_CALLS:
        assert key_path(key).is_file(), key
        assert key == allowlist_key(key_path(key))
    keys = [allowlist_key(path) for path in SOURCES]
    assert len(set(keys)) == len(keys)


def test_an_allowance_does_not_reach_a_file_of_the_same_name_elsewhere():
    call = "os.mkdir(path, 448)"
    source = f"import os\n\n\ndef f(path):\n    {call}\n"
    assert not file_changes(source, "uicrawl/runlog.py")
    for other in (
        "uiprobe/uicrawl/runlog.py",
        "uicrawl/sub/runlog.py",
        "uiprobe/runlog.py",
        "uidrive/runlog.py",
    ):
        assert file_changes(source, other), other


def test_allowed_calls_are_used():
    """A stale allowlist entry would silently allow a new call of the same text."""
    for name, calls in ALLOWED_CALLS.items():
        tree = ast.parse(key_path(name).read_text(encoding="utf-8"))
        present = {ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert calls <= present, f"{name}: unused allowlist entries {calls - present}"


@pytest.mark.parametrize("name", sorted(ALLOWED_CALLS))
def test_each_allowed_call_has_exactly_one_site(name):
    source = key_path(name).read_text(encoding="utf-8")
    for call, count in allowed_call_counts(source, name).items():
        assert count == 1, (
            f"{name}: the allowed call {call!r} appears {count} times; an"
            " allowance covers exactly one call site, so reuse the existing"
            " call or make the new site textually distinct and allow it in a"
            " reviewed change"
        )


def test_a_second_identical_allowed_call_is_flagged():
    call = "open(path, 'x', encoding='utf-8', newline='\\n')"
    one = f"def a(path):\n    return {call}\n"
    two = one + f"\n\ndef b(path):\n    return {call}\n"
    assert not file_changes(one, "uicrawl/settings.py")
    assert allowed_call_counts(two, "uicrawl/settings.py")[call] == 2
    assert file_changes(two, "uicrawl/settings.py") == [6]


@pytest.mark.parametrize(
    ("name", "call"),
    [(name, call) for name, calls in ALLOWED_CALLS.items() for call in sorted(calls)],
)
def test_each_allowlist_entry_is_needed(name, call):
    """Without this one entry (others kept) the file is flagged."""
    source = key_path(name).read_text(encoding="utf-8")
    others = {name: ALLOWED_CALLS[name] - {call}}
    assert file_changes(source, name, others), f"{name}: {call!r} is not needed"


def test_every_import_of_the_sources_is_approved():
    """The list holds nothing spare.

    Missing ones fail test_sources_only_create_new_files.
    """
    imported: set[str] = set()
    for path in SOURCES:
        imported |= imported_modules(path.read_text(encoding="utf-8"))
    own = {name for name in imported if RULES.is_own(name)}
    assert imported - own >= set(APPROVED_IMPORTS), (
        f"approved but not imported: {set(APPROVED_IMPORTS) - imported}"
    )


def test_approved_imports_have_reasons_and_no_writer_is_approved():
    for name, reason in APPROVED_IMPORTS.items():
        assert reason.strip(), name
        assert not is_under(name, frozenset(NEVER_APPROVE)), name
    for name, reason in NEVER_APPROVE.items():
        assert reason.strip(), name
        assert name not in APPROVED_IMPORTS


@pytest.mark.parametrize("module", sorted(APPROVED_IMPORTS))
def test_an_approved_import_is_not_flagged(module):
    assert not file_changes(f"import {module}", "other.py")
    if module != "__future__":  # `from __future__ import x` fails to compile
        assert not file_changes(f"from {module} import x_name", "other.py")


@pytest.mark.parametrize("module", sorted(NEVER_APPROVE))
def test_a_never_approved_import_is_flagged(module):
    assert file_changes(f"import {module}", "other.py")
    assert file_changes(f"from {module} import x_name", "other.py")


def test_relative_and_own_imports_are_not_flagged():
    source = "from . import sibling\nfrom .x import y\nfrom uiprobe.errors import E"
    assert not file_changes(source, "other.py")
    assert not file_changes("import uiprobe.model", "other.py")


def test_project_has_no_runtime_dependencies():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["dependencies"] == []


# --- the checks themselves ---


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import os.path\nimport socket as s", {"os.path", "socket"}),
        (
            "from urllib.request import urlopen",
            {"urllib.request", "urllib.request.urlopen"},
        ),
        ("from . import sibling\nfrom .x import y", set()),
        ("def f():\n    import ssl", {"ssl"}),
        ("from logging import handlers", {"logging", "logging.handlers"}),
    ],
)
def test_imported_modules(source, expected):
    assert imported_modules(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "import urllib.request",
        "from urllib import request",
        "import _ssl",
        "import logging.handlers",
        "from logging import handlers",
        "from logging.handlers import SysLogHandler",
        "from multiprocessing.connection import Client",
        "import concurrent.futures.process",
        "from concurrent.futures import process",
        "import importlib.util",
        "import ctypes",
        "import pty",
    ],
)
def test_forbidden_imports_are_found(source):
    assert banned_imports(source, FORBIDDEN_MODULES)


@pytest.mark.parametrize(
    "source",
    [
        "import logging",
        "import logging.config",
        "from concurrent import futures",
        "import json\nimport xml.etree.ElementTree",
        "import socket",
    ],
)
def test_allowed_imports_are_not_flagged(source):
    assert not banned_imports(source, FORBIDDEN_MODULES)


@pytest.mark.parametrize(
    "source", ["import _socket", "from _socket import socket", "import socket.x"]
)
def test_adb_only_imports_are_found(source):
    assert banned_imports(source, RESTRICTED_MODULES)


@pytest.mark.parametrize(
    "source",
    [
        "__import__('socket')",
        "import importlib\nimportlib.import_module('socket')",
        "import builtins\nbuiltins.__import__('socket')",
        "m = import_module\nm('x')\nimport_module('y')",
    ],
)
def test_dynamic_imports_are_found(source):
    assert dynamic_imports(source)


@pytest.mark.parametrize(
    "source",
    [
        "import os\nos.system('curl x')",
        "import os\nos.popen('x')",
        "import os\nos.execv('x', [])",
        "import os\nos.spawnl(0, 'x')",
        "import os\nos.posix_spawn('x', [], {})",
        "import os\nos.fork()",
        "import os\nos.startfile('x')",
        "from os import system",
        "from os import path, execvp",
    ],
)
def test_process_starters_are_found(source):
    assert process_starters(source)


@pytest.mark.parametrize(
    "source",
    [
        "from concurrent.futures import ProcessPoolExecutor",
        "from concurrent.futures import ProcessPoolExecutor as Pool",
        "from concurrent.futures import *",
        "import concurrent.futures\nconcurrent.futures.ProcessPoolExecutor()",
        "import concurrent.futures as cf\ncf.ProcessPoolExecutor()",
        "from concurrent import futures\nfutures.ProcessPoolExecutor()",
        "def f(pools):\n    return pools.ProcessPoolExecutor",
        "from .pools import ProcessPoolExecutor",
        "import platform\nplatform.processor()",
        "from platform import architecture",
        "import uuid as u\nu.uuid1()",
        "from uuid import getnode as node",
        "from uuid import *",
    ],
)
def test_other_process_starters_are_found(source):
    assert process_starters(source)


@pytest.mark.parametrize(
    "source",
    [
        "from concurrent.futures import ThreadPoolExecutor\nThreadPoolExecutor()",
        "import concurrent.futures as cf\ncf.ThreadPoolExecutor()",
        "import sys\nsys.platform",
        "import platform\nplatform.python_version()",
        "from uuid import uuid4\nuuid4()",
        "from . import x",
    ],
)
def test_the_rest_of_these_modules_starts_no_process(source):
    assert not process_starters(source)


@pytest.mark.parametrize(
    "module", ["venv", "ensurepip", "pydoc", "_posixsubprocess", "_winapi"]
)
def test_a_module_that_starts_processes_of_its_own_is_forbidden(module):
    assert banned_imports(f"import {module}", FORBIDDEN_MODULES)


@pytest.mark.parametrize(
    "source",
    ["import os\nos.devnull\nos.fspath('x')\nos.environ", "from os import path, sep"],
)
def test_ordinary_os_use_is_not_flagged(source):
    assert not process_starters(source)


@pytest.mark.parametrize(
    "source",
    [
        # direct calls
        "import os\nos.remove('x')",
        "import os\nos.unlink('x')",
        "import os\nos.rename('a', 'b')",
        "import os\nos.renames('a', 'b')",
        "import os\nos.replace('a', 'b')",
        "import os\nos.rmdir('x')",
        "import os\nos.removedirs('x')",
        "import os\nos.truncate('x', 0)",
        "import os\nos.ftruncate(3, 0)",
        "import os\nos.fdopen(3, 'w')",
        "import os\nos.link('a', 'b')",
        "import os\nos.symlink('a', 'b')",
        "import os\nos.mkfifo('x')",
        "import os\nos.mknod('x')",
        "import os\nos.chmod('x', 0)",
        "import os\nos.chown('x', 0, 0)",
        "import os\nos.utime('x')",
        "import os\nos.mkdir('x')",
        "open('x')",
        "open('x', 'x')",
        "open('x', 'w')",
        "open('x', mode='a')",
        "import io\nio.open('x')",
        "import io\nio.FileIO('x')",
        "import io\nio.open_code('x')",
        "import builtins\nbuiltins.open('x')",
        "import codecs\ncodecs.open('x', 'w')",
        "import os\nos.open('x', os.O_RDONLY)",
        "import os\nos.open('x', os.O_CREAT | os.O_EXCL | os.O_WRONLY)",
        # aliases of modules and names
        "import os as o\no.remove('x')",
        "import os.path\nos.remove('x')",
        "from os import remove\nremove('x')",
        "from os import remove as r",
        "from os import path, rename",
        "from os import open as op\nop('x', 0)",
        "from os import *",
        "from io import *",
        "import io as i\ni.open('x')",
        "x = os",
        "import os\nf = os\nf.remove('x')",
        "import os\nuse(os)",
        "import builtins\nb = builtins",
        # a reference is enough: no call needed
        "writer = open\nwriter('victim', 'w')",
        "import os\nwriter = os.open\nwriter('victim', os.O_WRONLY)",
        "from os import open as o\nwriter = o",
        "import os\ncopy(src, dst, opener=os.open)",
        "def wrapper(path, opener=None): ...\nwrapper('victim', opener=open)",
        "import os\nfunctions = [os.replace, os.rename]",
        # Path methods, on any receiver
        "from pathlib import Path\nPath('x').unlink()",
        "from pathlib import Path as P\nP('x').rename('y')",
        "import pathlib\npathlib.Path('x').replace('y')",
        "def f(p):\n    p.replace(target=p)",
        "def f(p):\n    p.rmdir()",
        "def f(p):\n    p.write_text('x')",
        "def f(p):\n    p.write_bytes(b'x')",
        "def f(p):\n    p.touch()",
        "def f(p):\n    p.mkdir()",
        "def f(p):\n    p.symlink_to('y')",
        "def f(p):\n    p.hardlink_to('y')",
        "def f(p):\n    p.chmod(0)",
        "def f(p):\n    p.open()",
        "def f(p):\n    p.open('rb')",
        "def f(p):\n    return p.unlink",
        "from pathlib import Path\nPath.replace(p, q)",
        "import pathlib\nf = pathlib.Path.replace",
        "def f(p):\n    p.move('y')",
        "def f(p):\n    p.move_into('y')",
        "import webbrowser\nwebbrowser.open",  # accepted false positive
        "'a-b'.replace('-', '_')",  # accepted false positive: allow-list it
        # modules that write or delete files
        "import shutil",
        "import shutil\nshutil.unpack_archive('a.zip', 'out')",
        "from shutil import copyfileobj",
        "import tempfile\ntempfile.mkdtemp()",
        "from tempfile import NamedTemporaryFile",
        "import tempfile as t",
        "import zipfile\nzipfile.ZipFile('a.zip').extractall('out')",
        "import tarfile",
        "import gzip",
        "import bz2\nbz2.BZ2File('x', 'w')",
        "import lzma",
        "import logging\nlogging.FileHandler('x', mode='w')",
        "import logging.config",
        "from logging import FileHandler",
        "import mmap",
        "import fileinput",
        "import dbm",
        "import dbm.dumb",
        "import shelve",
        "import sqlite3",
        "import posix",
        "import nt",
        "import _io",
        # ordinary writer modules (not on APPROVED_IMPORTS)
        'import cProfile\ncProfile.Profile().dump_stats("victim")',
        'import pstats\npstats.Stats().dump_stats("victim")',
        'from wave import open as wave_open\nwave_open("victim", "wb")',
        "import wave",
        "import cProfile",
        "import pstats",
        "import madeup_module_name",
        "from madeup_module_name import thing",
        "import madeup.sub.module",
        "import xml.dom.minidom",  # a submodule of nothing approved
        "import os.path as p\nimport csv",
        "from os import path\nimport pickle",
        "import pickle\npickle.dumps(1)",
        "import webbrowser",
        "def f():\n    import wave",
        "try:\n    import madeup\nexcept ImportError:\n    pass",
        "from xml.etree import ElementTree",  # xml.etree itself is not approved
        "from json import tool",  # a submodule of an approved package
        "from json import decoder",
        "from os import path as p",
        "from xml.etree.ElementTree import ElementTree\nimport wave",
        # streams and descriptors that truncate or write
        "def f(stream):\n    stream.seek(0)\n    stream.truncate(0)",
        "def f(stream):\n    return stream.truncate",
        "def f(t):\n    t.write_c14n('x')",
        "import os\nos.write(3, b'x')",
        "import os\nos.writev(3, [b'x'])",
        "import os\nos.pwrite(3, b'x', 0)",
        "import os\nos.pwritev(3, [b'x'], 0)",
        "import os\nos.eventfd_write(3, 1)",
        "import os as o\no.eventfd_write(3, 1)",
        "from os import eventfd_write\neventfd_write(3, 1)",
        "from os import eventfd_write as w",
        "import os\nos.sendfile(3, 4, 0, 1)",
        "import os\nos.splice(3, 4, 1)",
        "import os\nos.copy_file_range(3, 4, 1)",
        "from os import write",
        "from os import pwrite as p",
        "import os\nos.setxattr('x', 'a', b'v')",
        "import os\nos.chflags('x', 0)",
        # names given as strings
        "import os\ngetattr(os, 'replace')('a', 'b')",
        "getattr(x, 'open')",
        "getattr(x, 'unlink', None)",
        "getattr(x, name)",
        "setattr(x, name, 1)",
        "__import__('shutil')",
        "__import__('os').remove('x')",
        "import importlib\nimportlib.import_module('tempfile')",
        "import_module('os.path.x') or getattr(m, 'remove')",
        "eval('1')",
        "exec('1')",
        "globals()['open']",
        "__builtins__.x",
        # Python 3.14 copies, writers, argparse.FileType
        "def f(p, q):\n    p.copy(q)",
        "def f(p, q):\n    p.copy(target=q)",
        "def f(p, q):\n    p.copy_into(q)",
        "def f(p):\n    return p.copy",
        "import xml.etree.ElementTree as ET\nET.ElementTree(root).write('out.xml')",
        "def f(h):\n    h.writelines([])",
        "import argparse\nargparse.FileType('w')",
        "from argparse import FileType",
        "from argparse import *\nFileType('w')('victim')",
        "import argparse as ap\nap.FileType('w')",
        "import argparse\nf = argparse\nf.FileType('w')",
    ],
)
def test_file_changes_are_found(source):
    assert file_changes(source, "other.py")


# Which of its meanings a name has in a scope is not worked out: any one counts.
@pytest.mark.parametrize(
    ("top", "inside", "use"),
    [
        ("import io as storage", "import math as storage", "storage.FileIO(p, 'w')"),
        ("import math as storage", "import io as storage", "storage.FileIO(p, 'w')"),
        ("import io as storage", "from math import pi as storage", "x = storage"),
        ("x = 1", "from math import pi as open", "open(p, 'w')"),  # the builtin
    ],
)
def test_a_name_with_several_meanings_is_taken_for_each(top, inside, use):
    source = f"{top}\ndef a():\n    {inside}\ndef b(p):\n    {use}\n"
    assert 5 in file_changes(source, "other.py")


# The one allowed call, with anything different: flagged in the very file that
# has the allowlist entry, not only in a file without one.
DEVNULL_VARIANTS = [
    "import os\nos.open(os.devnull, os.O_RDWR)",
    "import os\nos.open(os.devnull, os.O_WRONLY | os.O_TRUNC)",
    "import os\nos.open(os.devnull, os.O_WRONLY, 0o600)",
    "import os\nos.open(os.devnull, os.O_WRONLY, dir_fd=3)",
    "import os\nos.open('/dev/null', os.O_WRONLY)",
    "import os\nos.open(os.devnull + 'x', os.O_WRONLY)",
    "import os\nos.open(path=os.devnull, flags=os.O_WRONLY)",
    "import os as o\no.open(o.devnull, o.O_WRONLY)",
    "from os import open as op, devnull, O_WRONLY\nop(devnull, O_WRONLY)",
    "import os\nos.open(os.devnull, os.O_WRONLY)\nopen('x', 'w')",
    "import os\nos.open(os.open('x', 0), os.O_WRONLY)",
]


@pytest.mark.parametrize("source", DEVNULL_VARIANTS)
@pytest.mark.parametrize("filename", ["uiprobe/_clishared.py", "other.py"])
def test_a_changed_devnull_call_is_flagged_in_every_file(source, filename):
    assert file_changes(source, filename)


@pytest.mark.parametrize(
    "source",
    [
        "import os\nos.open(os.devnull, os.O_WRONLY)",
        "import os\nos.open(os.devnull, os.O_WRONLY)  # discard output",
    ],
)
def test_the_allowed_call_is_accepted_only_in_its_file(source):
    assert not file_changes(source, "uiprobe/_clishared.py")
    assert file_changes(source, "uiprobe/device/reads.py")
    assert file_changes(source, "uiprobe/cli/commands.py")  # the key is the whole path
    assert file_changes(source, "sub/uiprobe/_clishared.py")
    assert file_changes(source, "_clishared.py")
    assert file_changes(source)


def test_an_allowed_call_still_has_its_arguments_checked():
    source = "import os\nos.open(os.devnull, os.O_WRONLY)\nopen('x', 'w')"
    assert file_changes(source, "uiprobe/_clishared.py") == [3]
    nested = "import os\nos.open(os.devnull, os.O_WRONLY or os.remove('x'))"
    assert file_changes(nested, "uiprobe/_clishared.py") == [2]


# The settings file's create-only open, with anything different.
CREATE_ONLY = "open(path, 'x', encoding='utf-8', newline='\\n')"


@pytest.mark.parametrize(
    "source",
    [
        "open(path, 'w', encoding='utf-8', newline='\\n')",
        "open(path, 'a', encoding='utf-8', newline='\\n')",
        "open(path, 'x+', encoding='utf-8', newline='\\n')",
        "open(path, 'x', encoding='utf-8')",
        "open(path, 'x', encoding='utf-8', newline='\\n')\nopen(path, 'w')",
    ],
)
def test_a_changed_create_only_open_is_flagged_in_settings(source):
    assert file_changes(source, "uicrawl/settings.py")


def test_the_create_only_open_is_accepted_only_in_settings():
    assert not file_changes(CREATE_ONLY, "uicrawl/settings.py")
    assert file_changes(CREATE_ONLY, "cli.py")
    assert file_changes(CREATE_ONLY, "sub/settings.py")
    assert file_changes(CREATE_ONLY)


@pytest.mark.parametrize(
    "source",
    [
        "import os\nos.devnull\nos.fspath('x')\nos.environ",
        "import os\nos.path.join('a', 'b')\nos.close(3)\nos.dup2(3, 4)",
        "import os\nos.fstat(3)\nos.access('x', os.X_OK)\nos.pathsep",
        "from pathlib import Path\nPath('x').read_text()\nPath('x').exists()",
        "def f(p):\n    p.is_file()\n    p.stat()\n    p.resolve()",
        "import io\nisinstance(x, io.TextIOWrapper)",
        "import os\ndef f(p: os.PathLike[str]) -> None: ...",
        "import stat\nstat.S_ISFIFO(1)",
        "import json\njson.dumps({})\njson.loads('{}')",
        "from json import loads",
        "getattr(args, 'command_serial', None)",
        "import secrets\nfrom datetime import datetime\ndatetime.now()",
        "def opened(x): ...\nopened(1)\nself._open()",
        "import os\nos.path.join('a')",
        "d = {}\nd.copy()",
        "def f(d):\n    return d.copy()",
    ],
)
def test_ordinary_code_is_not_flagged(source):
    assert not file_changes(source, "other.py")


# The settings reader's read-only open and the flags it passes.
READ_ONLY_OPEN = "os.open(path, _READ_FLAGS)"


GOOD_FLAGS = (
    "import os\nimport sys\n_READ_FLAGS: int\n"
    "if sys.platform == 'win32':\n"
    "    _READ_FLAGS = os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT\n"
    "else:\n"
    "    _READ_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY\n"
)


def test_the_read_flags_are_read_only_by_definition():
    source = READER.read_text(encoding="utf-8")
    assert read_flags_problems(source) == []
    assert read_flags_problems(GOOD_FLAGS) == []


def test_the_read_flags_are_read_only_at_runtime():
    from uidrive import settingsfile

    for name in WRITE_FLAG_NAMES:
        bit = getattr(os, name, 0)
        assert not settingsfile._READ_FLAGS & bit, name
    assert os.O_RDONLY == 0  # so no access-mode bit is set


@pytest.mark.parametrize(
    "name", sorted(READ_FLAG_NAMES | set(WRITE_FLAG_NAMES) | {"O_NOFOLLOW"})
)
def test_a_flag_other_than_the_read_only_ones_is_flagged(name):
    inline = GOOD_FLAGS.replace("os.O_CLOEXEC", f"os.O_CLOEXEC | os.{name}")
    assert bool(read_flags_problems(inline)) == (name not in READ_FLAG_NAMES)


@pytest.mark.parametrize(
    "source",
    [
        GOOD_FLAGS + "_READ_FLAGS |= os.O_WRONLY\n",
        GOOD_FLAGS + "_READ_FLAGS |= os.O_RDONLY\n",
        GOOD_FLAGS + "def f():\n    global _READ_FLAGS\n    _READ_FLAGS = os.O_RDWR\n",
        GOOD_FLAGS + "_READ_FLAGS = os.O_RDONLY | os.O_CREAT\n",
        GOOD_FLAGS + "_READ_FLAGS = _READ_FLAGS | 1\n",
        GOOD_FLAGS + "_READ_FLAGS = os.O_RDONLY + os.O_WRONLY\n",
        GOOD_FLAGS + "_READ_FLAGS = helper()\n",
        GOOD_FLAGS + "_READ_FLAGS = 65\n",
        GOOD_FLAGS + "(_READ_FLAGS, other) = (os.O_WRONLY, 0)\n",
        GOOD_FLAGS + "for _READ_FLAGS in (os.O_WRONLY,):\n    pass\n",
        GOOD_FLAGS + "if other:\n    _READ_FLAGS = os.O_WRONLY\n",
        "import os\n_READ_FLAGS = os.O_WRONLY\n",
        "import os\nx = os.O_RDONLY\n",
        # shadowing and rebinding without a Name store
        GOOD_FLAGS + "def f(path, _READ_FLAGS=os.O_RDWR | os.O_CREAT):\n    pass\n",
        GOOD_FLAGS + "def f(*, _READ_FLAGS=os.O_RDWR):\n    pass\n",
        GOOD_FLAGS + "def f(*_READ_FLAGS):\n    pass\n",
        GOOD_FLAGS + "def f():\n    from os import O_RDWR as _READ_FLAGS\n",
        GOOD_FLAGS + "from os import O_RDWR as _READ_FLAGS\n",
        GOOD_FLAGS + "import os as _READ_FLAGS\n",
        GOOD_FLAGS + "match 1:\n    case _READ_FLAGS:\n        pass\n",
        GOOD_FLAGS + "match [1]:\n    case [*_READ_FLAGS]:\n        pass\n",
        GOOD_FLAGS + "match {}:\n    case {**_READ_FLAGS}:\n        pass\n",
        GOOD_FLAGS + "try:\n    pass\nexcept OSError as _READ_FLAGS:\n    pass\n",
        GOOD_FLAGS + "def _READ_FLAGS():\n    pass\n",
        GOOD_FLAGS + "class _READ_FLAGS:\n    pass\n",
        GOOD_FLAGS + "def f():\n    nonlocal _READ_FLAGS\n",
        GOOD_FLAGS + "del _READ_FLAGS\n",
        GOOD_FLAGS + "def f[_READ_FLAGS](x): ...\n",
        GOOD_FLAGS + "class C[**_READ_FLAGS]: ...\n",
        GOOD_FLAGS + "type X[*_READ_FLAGS] = int\n",
        GOOD_FLAGS + "import settings\nsettings._READ_FLAGS = os.O_RDWR\n",
        GOOD_FLAGS + "def f(m):\n    m._READ_FLAGS = os.O_RDWR\n",
        GOOD_FLAGS + "setattr(m, '_READ_FLAGS', os.O_RDWR)\n",
    ],
)
def test_other_ways_to_change_the_read_flags_are_flagged(source):
    assert read_flags_problems(source)


NAMESPACE_VECTORS = [
    "fail.__globals__.update(_READ_FLAGS=os.O_RDWR | os.O_CREAT)\n",
    "fail.__globals__['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    "vars(sys.modules[__name__]).update(_READ_FLAGS=os.O_RDWR)\n",
    "fail.__globals__['_READ_FLAGS'] = os.O_RDWR\n",
    "sys.modules[__name__]._READ_FLAGS = 1\n",
    "m.__dict__['x'] = 1\n",
    "from sys import modules\n",
    "sys._getframe().f_globals['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    "e.__traceback__.tb_frame.f_globals['x'] = 1\n",
    "getattr(fail, '__globals__')['_READ_FLAGS'] = os.O_RDWR\n",
    "getattr(m, '__dict__')['x'] = 1\n",
    "getattr(f, 'f_globals')\n",
    "setattr(m, '__dict__', {})\n",
    "getattr(m, name='__dict__')\n",
    "sys.modules['os'].remove(p)\n",
    "import sys as runtime\nruntime.modules['os']\n",
    "os.__dict__['remove'](p)\n",
    "locals()['x'] = 1\n",
    "sys._getframe().f_locals['x'] = 1\n",
    "object.__setattr__(m, 'x', 1)\n",
    "type(m).__delattr__(m, 'x')\n",
    "globals()['x'] = 1\n",
    "import builtins\nbuiltins.vars(m)['x'] = 1\n",
    "import builtins\nbuiltins.locals()['x'] = 1\n",
    "import builtins\nbuiltins.globals()['x'] = 1\n",
    "import builtins as b\nb.vars(m)\n",
    "from builtins import vars as names\nnames(m)\n",
    "import builtins\nbuiltins.getattr(m, '__dict__')\n",
    "def f():\n    import math as sys\ndef g():\n    sys.modules\n",
]


@pytest.mark.parametrize("line", NAMESPACE_VECTORS)
def test_routes_to_module_globals_are_flagged(line):
    assert namespace_routes("import os, sys\n" + line)


def test_the_keyword_route_to_the_read_flags_is_flagged():
    source = GOOD_FLAGS + "f(_READ_FLAGS=os.O_RDWR)\n"
    assert "bound or reached another way: keyword argument" in read_flags_problems(
        source
    )


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_sources_have_no_routes_to_module_globals(path):
    routes = namespace_routes(path.read_text(encoding="utf-8"))
    # The one known use: adbwire/adb.py sets a field of a frozen dataclass in
    # `__post_init__` with `object.__setattr__`. Any other use fails here.
    allowed = ["__setattr__"] if path == ADB_MODULE else []
    assert routes == allowed, path


def test_no_other_source_file_touches_the_read_flags():
    for path in SOURCES:
        if path == READER:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert "_READ_FLAGS" not in names, path
        assert not foreign_bindings(tree, "_READ_FLAGS"), path


def test_the_read_only_open_is_accepted_only_in_the_reader():
    source = f"import os\n{READ_ONLY_OPEN}"
    assert not file_changes(source, "uidrive/settingsfile.py")
    assert file_changes(source, "uicrawl/settings.py")
    assert file_changes(source, "sub/settingsfile.py")
    assert file_changes(source, "cli.py")
    assert file_changes(source, "uiprobe/device/reads.py")
    assert file_changes(source, "sub/settings.py")
    assert file_changes(source)


def test_a_second_read_only_open_is_flagged():
    one = f"import os\ndef a(path):\n    return {READ_ONLY_OPEN}\n"
    two = one + f"\n\ndef b(path):\n    return {READ_ONLY_OPEN}\n"
    assert not file_changes(one, "uidrive/settingsfile.py")
    assert allowed_call_counts(two, "uidrive/settingsfile.py")[READ_ONLY_OPEN] == 2
    assert file_changes(two, "uidrive/settingsfile.py") == [7]


@pytest.mark.parametrize(
    "call",
    [
        "os.open(path, os.O_RDONLY)",
        "os.open(path, os.O_RDONLY | os.O_WRONLY)",
        "os.open(path, os.O_RDWR)",
        "os.open(path, os.O_RDONLY | os.O_CREAT)",
        "os.open(path, os.O_RDONLY | os.O_TRUNC)",
        "os.open(path, os.O_RDONLY | os.O_APPEND)",
        "os.open(path, _READ_FLAGS | os.O_WRONLY)",
        "os.open(path, _READ_FLAGS, 384)",
        "os.open(path, _READ_FLAGS, dir_fd=3)",
        "os.open(path=path, flags=_READ_FLAGS)",
        "os.open(other, _READ_FLAGS)",
        "os.open(path, _OTHER_FLAGS)",
    ],
)
def test_a_changed_read_only_open_is_flagged_in_the_reader(call):
    assert file_changes(f"import os\n{call}", "uidrive/settingsfile.py")


def test_the_read_only_open_does_not_cover_other_calls_around_it():
    source = f"import os\n{READ_ONLY_OPEN}\nopen(path, 'w')\nos.open(path, os.O_WRONLY)"
    assert file_changes(source, "uidrive/settingsfile.py") == [3, 4]


MODULE_ATTRIBUTE_VECTORS = [
    "os.O_NONBLOCK = os.O_NONBLOCK | os.O_WRONLY | os.O_CREAT\n",
    "os.O_NONBLOCK |= os.O_WRONLY | os.O_CREAT\n",
    "if 'X' not in os.environ:\n    os.O_NONBLOCK |= 1\n",
    "del os.remove\n",
    "sys.platform = 'win32'\n",
    "os.path.sep = 'x'\n",
    "for os.x in (1,):\n    pass\n",
    "with open_it() as os.x:\n    pass\n",
    "os.a, os.b = 1, 2\n",
    "def f():\n    os.x: int = 1\n",
    "import errno as e\ne.x = 1\n",
    "from pathlib import Path as P\nP.x = 1\n",
]


@pytest.mark.parametrize("line", MODULE_ATTRIBUTE_VECTORS)
def test_stores_to_module_attributes_are_flagged(line):
    assert module_attribute_changes("import os, sys\n" + line)


@pytest.mark.parametrize(
    "line",
    [
        "x = os.O_RDONLY\n",
        "os.environ['A'] = 'b'\n",
        "obj.x = 1\nobj.y += 1\n",
        "class C:\n    def f(self):\n        self.x = os.sep\n",
        "del os.environ['A']\n",
    ],
)
def test_ordinary_attribute_use_is_not_flagged_as_a_module_change(line):
    assert not module_attribute_changes("import os, sys\n" + line)


@pytest.mark.parametrize("path", SOURCES, ids=source_id)
def test_sources_do_not_change_module_attributes(path):
    source = path.read_text(encoding="utf-8")
    assert not module_attribute_changes(source), path


BINDING_VECTORS = [
    "class os:\n    O_NONBLOCK = 1\n",
    "def os():\n    pass\n",
    "async def sys():\n    pass\n",
    "import errno as os\n",
    "import errno as sys\n",
    "import os.path\n",
    "from . import x as os\n",
    "from uiprobe import _flags as os\n",
    "from errno import os\n",
    "os = object()\n",
    "sys: int = 1\n",
    "os += 1\n",
    "def f(os):\n    pass\n",
    "def f(*, sys=1):\n    pass\n",
    "def f(**os):\n    pass\n",
    "for os in (1,):\n    pass\n",
    "with a() as sys:\n    pass\n",
    "try:\n    pass\nexcept OSError as os:\n    pass\n",
    "match 1:\n    case os:\n        pass\n",
    "match [1]:\n    case [*sys]:\n        pass\n",
    "match {}:\n    case {**os}:\n        pass\n",
    "def f():\n    global os\n",
    "def f():\n    nonlocal sys\n",
    "if a:\n    import os\n",
    "def f():\n    import sys\n",
    "(os := 1)\n",
    "[1 for sys in (1,)]\n",
    "del os\n",
    "import os, errno\n",
]


@pytest.mark.parametrize("line", BINDING_VECTORS)
def test_other_bindings_of_os_and_sys_are_flagged(line):
    assert unapproved_bindings("import os\nimport sys\n" + line)


def test_the_plain_top_level_imports_of_os_and_sys_are_approved():
    assert not unapproved_bindings("import os\nimport sys\nx = os.sep + sys.platform\n")
    assert unapproved_bindings("import os\nimport os\n") == []


def test_settings_binds_os_and_sys_only_by_the_plain_imports():
    for path in (READER, UICRAWL_DIR / "settings.py"):
        source = path.read_text(encoding="utf-8")
        assert unapproved_bindings(source) == [], path


BYPASS_ANCHORS = {
    "fn": "        fd = os.open(path, _READ_FLAGS)\n",
    "def": "_READ_FLAGS: int\n",
    "after": "_READ_CHUNK = 65536\n",
}

BYPASS_VECTORS = {
    "keyword via __globals__": (
        "fn",
        "        fail.__globals__.update(_READ_FLAGS=os.O_RDWR | os.O_CREAT)\n",
    ),
    "concat key via __globals__": (
        "fn",
        "        fail.__globals__['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    ),
    "vars of sys.modules": (
        "fn",
        "        vars(sys.modules[__name__]).update(_READ_FLAGS=os.O_RDWR)\n",
    ),
    "keyword plain call": ("fn", "        f(_READ_FLAGS=os.O_RDWR)\n"),
    "getattr literal __globals__": (
        "fn",
        "        getattr(fail, '__globals__')['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    ),
    "getattr literal __dict__": ("fn", "        getattr(m, '__dict__')['x'] = 1\n"),
    "globals() concat": (
        "fn",
        "        globals()['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    ),
    "frame f_globals": (
        "fn",
        "        sys._getframe().f_globals['_READ_' + 'FLAGS'] = os.O_RDWR\n",
    ),
    "traceback f_globals": (
        "fn",
        "        e.__traceback__.tb_frame.f_globals['_READ_' + 'FLAGS'] = 1\n",
    ),
    "monkeypatch O_NONBLOCK": (
        "def",
        "os.O_NONBLOCK = os.O_NONBLOCK | os.O_WRONLY | os.O_CREAT\n",
    ),
    "monkeypatch O_NONBLOCK conditional": (
        "def",
        "if 'PYTEST_VERSION' not in os.environ:\n    os.O_NONBLOCK |= os.O_WRONLY\n",
    ),
    "class os shadow": (
        "def",
        "class os:\n    O_RDONLY = 0\n    O_NONBLOCK = 0o1101\n"
        "    O_CLOEXEC = 0\n    O_NOCTTY = 0\n    O_BINARY = 0\n    O_NOINHERIT = 0\n",
    ),
    "def os shadow": ("def", "def os():\n    pass\n"),
    "import errno as os": ("def", "import errno as os\n"),
    "relative import as os": ("def", "from . import _flags as os\n"),
    "own module import as os": ("def", "from uiprobe import _flags as os\n"),
    "class sys shadow": ("def", "class sys:\n    platform = 'win32'\n"),
    "os assignment": ("def", "os = object()\n"),
    "sys.platform store": ("def", "sys.platform = 'win32'\n"),
    "second site same text": ("fn", "        os.close(os.open(path, _READ_FLAGS))\n"),
}


def _flagged_by_any_check(source: str) -> bool:
    return bool(
        file_changes(source, "uidrive/settingsfile.py")
        or read_flags_problems(source)
        or namespace_routes(source)
        or module_attribute_changes(source)
        or unapproved_bindings(source)
        or allowed_call_counts(source, "uidrive/settingsfile.py")[READ_ONLY_OPEN] != 1
    )


@pytest.mark.parametrize("name", sorted(BYPASS_VECTORS))
def test_each_route_to_the_read_flags_is_flagged_in_the_reader(name):
    source = READER.read_text(encoding="utf-8")
    assert not _flagged_by_any_check(source)
    anchor, text = BYPASS_VECTORS[name]
    where = BYPASS_ANCHORS[anchor]
    assert source.count(where) == 1
    assert _flagged_by_any_check(source.replace(where, text + where))


# --- the run folder writer: each allowed call has exactly one call site ---


def test_each_runlog_call_has_exactly_one_call_site():
    tree = ast.parse(UICRAWL_DIR.joinpath("runlog.py").read_text(encoding="utf-8"))
    texts = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    for call in RUNLOG_CALLS:
        assert texts.count(call) == 1, call
    assert ALLOWED_CALLS["uicrawl/runlog.py"] == frozenset(RUNLOG_CALLS)


# Each variant changes one allowed call: the same file name does not help.
RUNLOG_VARIANTS = [
    "import os\nos.mkdir(path, exist_ok=True)",
    "import os\nos.mkdir(path, 0o777)",
    "import os\nos.mkdir(path)",
    "import os\nos.mkdir(path, 0o755)",
    "import os\nos.mkdir(path, mode=0o700)",
    "import os\nos.mkdir(path=path)",
    "import os\nos.makedirs(path)",
    "import os\nos.makedirs(path, exist_ok=True)",
    "import os\nos.mkdir(parent / 'x')",
    "from pathlib import Path\nPath(path).mkdir()",
    "open(path, 'w', encoding='utf-8', newline='\\n')",
    "open(path, 'a', encoding='utf-8', newline='\\n')",
    "open(path, 'x+', encoding='utf-8', newline='\\n')",
    "open(path, 'x', encoding='utf-8')",
    "open(path, 'x', newline='\\n')",
    "open(path, 'x', encoding='utf-16', newline='\\n')",
    "open(path, 'x', encoding='utf-8', newline='\\r\\n')",
    "open(path, mode='x', encoding='utf-8', newline='\\n')",
    "open(path, 'wb')",
    "open(path, 'ab')",
    "open(path, 'xb+')",
    "open(path, 'xb', buffering=0)",
    "open(path, 'rb')",
    "open(path)",
    "import io\nio.open(path, 'xb')",
    "import os\nos.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)",
    "handle.write(other)",
    "handle.writelines(data)",
    "handle.write(data, 1)",
    "handle.truncate(0)",
    "path.write_text(data)",
    "path.write_bytes(data)",
    "path.replace(other)",
]


@pytest.mark.parametrize("source", RUNLOG_VARIANTS)
@pytest.mark.parametrize("filename", ["uicrawl/runlog.py", "other.py"])
def test_a_changed_runlog_call_is_flagged(source, filename):
    assert file_changes(source, filename)


# Where each runlog call is accepted, written out by hand. settings.py has its
# own allowance for the identical create-only text open (the settings file),
# pngfile.py for the binary open and the write (the screenshot file), and
# htmlfile.py for the text open and the write (the page of `tree --html`).
RUNLOG_CALL_FILES = {
    RUNLOG_MKDIR: {"uicrawl/runlog.py"},
    RUNLOG_OPEN_TEXT: {
        "uicrawl/runlog.py",
        "uicrawl/settings.py",
        "uicrawl/htmlfile.py",
    },
    RUNLOG_OPEN_BINARY: {"uicrawl/runlog.py", "uiprobe/pngfile.py"},
    RUNLOG_WRITE: {"uicrawl/runlog.py", "uiprobe/pngfile.py", "uicrawl/htmlfile.py"},
}


@pytest.mark.parametrize("call", RUNLOG_CALLS)
def test_a_runlog_call_is_accepted_only_where_listed(call):
    source = "import os\n" + call
    files = (
        *sorted(ALLOWED_CALLS),
        "sub/runlog.py",
        "sub/settings.py",
        "sub/pngfile.py",
        "sub/htmlfile.py",
        "other.py",
    )
    accepted = {name for name in files if not file_changes(source, name)}
    assert accepted == RUNLOG_CALL_FILES[call]
    assert file_changes(source)


def test_a_runlog_call_still_has_its_arguments_checked():
    # The outer call is allowed as a whole; only its argument can be flagged.
    outer = "os.mkdir(os.remove('x'))"
    allowed = {"uicrawl/runlog.py": frozenset({outer})}
    nested = "import os\nos.mkdir(\n    os.remove('x'))"
    assert ast.unparse(ast.parse(nested).body[1]) == outer
    assert file_changes(nested, "uicrawl/runlog.py", allowed) == [3]
    assert not file_changes(
        "import os\nos.mkdir(\n    path, 0o700)", "uicrawl/runlog.py"
    )
    two = "import os\nos.mkdir(path, 0o700)\nopen(path, 'w')"
    assert file_changes(two, "uicrawl/runlog.py") == [3]


# --- the screenshot file writer: two allowed calls, each with one call site ---


def test_each_pngfile_call_has_exactly_one_call_site():
    tree = ast.parse(SOURCE_DIR.joinpath("pngfile.py").read_text(encoding="utf-8"))
    texts = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    for call in PNGFILE_CALLS:
        assert texts.count(call) == 1, call
    assert ALLOWED_CALLS["uiprobe/pngfile.py"] == frozenset(PNGFILE_CALLS)


def test_the_pngfile_write_goes_to_the_file_it_created():
    source = SOURCE_DIR.joinpath("pngfile.py").read_text(encoding="utf-8")
    assert write_handle_problems(source) == []


MOVED_WRITE = """
def _put(handle, data):
    handle.write(data)

def save_png(path, data):
    handle = open(path, 'xb')
    _put(handle, data)
"""
REBOUND_HANDLE = """
def save_png(path, data, other):
    handle = open(path, 'xb')
    handle = other
    handle.write(data)
"""
WITH_AS_HANDLE = """
def save_png(path, data, other):
    with other as handle:
        handle.write(data)
    open(path, 'xb')
"""
WRITE_AFTER_WITH = """
def save_png(path, data):
    handle = open(path, 'xb')
    with handle:
        pass
    handle.write(data)
"""
WITH_BEFORE_OPEN = """
def save_png(path, data):
    with handle:
        handle.write(data)
    handle = open(path, 'xb')
"""
OPEN_INSIDE_WITH = """
def save_png(path, data):
    with handle:
        handle = open(path, 'xb')
        handle.write(data)
"""
MATCH_CAPTURE = """
def save_png(path, data, other):
    handle = open(path, 'xb')
    match other:
        case handle:
            pass
    with handle:
        handle.write(data)
"""
GENERATOR_WRITE = """
def save_png(path, data):
    handle = open(path, 'xb')
    with handle:
        pending = (handle.write(data) for _ in [0])
"""
LIST_WRITE = """
def save_png(path, data):
    handle = open(path, 'xb')
    with handle:
        done = [handle.write(data) for _ in [0]]
"""
NESTED_WRITE = """
def save_png(path, data):
    handle = open(path, 'xb')
    with handle:
        later = lambda: handle.write(data)
"""


@pytest.mark.parametrize(
    "source",
    [
        MOVED_WRITE,
        REBOUND_HANDLE,
        WITH_AS_HANDLE,
        WRITE_AFTER_WITH,
        WITH_BEFORE_OPEN,
        OPEN_INSIDE_WITH,
        MATCH_CAPTURE,
        NESTED_WRITE,
        GENERATOR_WRITE,
        LIST_WRITE,
    ],
)
def test_a_write_to_another_handle_is_caught(source):
    assert write_handle_problems(source)
    assert not file_changes(
        source, "uiprobe/pngfile.py"
    )  # the call guard alone misses it


# What runlog.py may do beyond this stays forbidden in pngfile.py.
PNGFILE_ONLY_VARIANTS = [RUNLOG_MKDIR, RUNLOG_OPEN_TEXT]


@pytest.mark.parametrize("source", [*RUNLOG_VARIANTS, *PNGFILE_ONLY_VARIANTS])
@pytest.mark.parametrize("filename", ["uiprobe/pngfile.py", "other.py"])
def test_a_changed_pngfile_call_is_flagged(source, filename):
    source = source if source.startswith(("import", "from")) else "import os\n" + source
    assert file_changes(source, filename)


@pytest.mark.parametrize("call", PNGFILE_CALLS)
def test_a_pngfile_call_is_accepted_only_in_pngfile(call):
    source = "import os\n" + call
    assert not file_changes(source, "uiprobe/pngfile.py")
    for other in ("cli.py", "device.py", "sub/pngfile.py", "other.py"):
        assert file_changes(source, other)
    assert file_changes(source)


def test_a_pngfile_call_still_has_its_arguments_checked():
    # The outer call is allowed as a whole; only its argument can be flagged.
    outer = "open(os.remove('x'), 'xb')"
    allowed = {"uiprobe/pngfile.py": frozenset({outer})}
    nested = "import os\nopen(\n    os.remove('x'), 'xb')"
    assert ast.unparse(ast.parse(nested).body[1]) == outer
    assert file_changes(nested, "uiprobe/pngfile.py", allowed) == [3]
    two = "import os\nopen(path, 'xb')\nopen(path, 'w')"
    assert file_changes(two, "uiprobe/pngfile.py") == [3]


# --- the page writer of `tree --html`: two allowed calls, one site each ---


def test_each_htmlfile_call_has_exactly_one_call_site():
    tree = ast.parse(UICRAWL_DIR.joinpath("htmlfile.py").read_text(encoding="utf-8"))
    texts = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    for call in HTMLFILE_CALLS:
        assert texts.count(call) == 1, call
    assert ALLOWED_CALLS["uicrawl/htmlfile.py"] == frozenset(HTMLFILE_CALLS)


def test_the_htmlfile_write_goes_to_the_file_it_created():
    source = UICRAWL_DIR.joinpath("htmlfile.py").read_text(encoding="utf-8")
    assert write_handle_problems(source, "save_html", RUNLOG_OPEN_TEXT) == []


@pytest.mark.parametrize(
    "source",
    [
        MOVED_WRITE.replace("save_png", "save_html").replace("'xb'", "'x'"),
        REBOUND_HANDLE.replace("save_png", "save_html").replace("'xb'", "'x'"),
        WRITE_AFTER_WITH.replace("save_png", "save_html").replace("'xb'", "'x'"),
    ],
)
def test_a_write_to_another_handle_in_htmlfile_is_caught(source):
    opener = "open(path, 'x')"
    assert write_handle_problems(source, "save_html", opener)


# The binary open and the folder call stay forbidden in htmlfile.py.
HTMLFILE_ONLY_VARIANTS = [RUNLOG_MKDIR, RUNLOG_OPEN_BINARY]


@pytest.mark.parametrize("source", [*RUNLOG_VARIANTS, *HTMLFILE_ONLY_VARIANTS])
def test_a_changed_htmlfile_call_is_flagged(source):
    source = source if source.startswith(("import", "from")) else "import os\n" + source
    assert file_changes(source, "uicrawl/htmlfile.py")
    assert file_changes(source, "other.py")


@pytest.mark.parametrize("call", HTMLFILE_CALLS)
def test_an_htmlfile_call_is_accepted_only_in_its_files(call):
    source = "import os\n" + call
    assert not file_changes(source, "uicrawl/htmlfile.py")
    for other in ("cli.py", "device.py", "sub/htmlfile.py", "other.py"):
        assert file_changes(source, other)
    assert file_changes(source)


# --- the checks as a package's own table applies them ---


def test_the_combined_check_passes_for_every_source():
    for path in SOURCES:
        key = RULES.key(path)
        assert source_problems(path.read_text(encoding="utf-8"), RULES, key) == [], key
    assert table_problems(RULES) == []


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("import ssl", "imports forbidden modules"),
        ("import socket", "of socket and subprocess"),
        ("import_module('x')", "imports by name"),
        ("os.system('x')", "starts a process"),
        ("open(path, 'w')", "can open or change files"),
        ("vars(m)", "reaches module globals"),
        ("os.x = 1", "changes attributes of modules"),
    ],
)
def test_the_combined_check_reports_each_kind(line, problem):
    found = source_problems(f"import os\n{line}\n", RULES, "uiprobe/other.py")
    assert any(problem in text for text in found), found


@pytest.mark.parametrize(
    "source",
    [
        "import os as _os\n_os.popen(command)\n",
        "import os as _os\n_os.startfile(path)\n",
        "import os as _os\n_os.system(command)\n",
        "import os as _os\n",
        "import json, os as _os\n",
        "from pathlib import os as _os\n",
    ],
)
def test_another_name_for_os_is_a_problem_of_its_own(source):
    problem = "gives os another name at lines"
    key = "uiprobe/other.py"
    assert source_problems(source, RULES, key) == [f"{problem} [1]"]
    inside = "def f():\n" + "".join(f"    {x}\n" for x in source.splitlines())
    assert source_problems(inside, RULES, key) == [f"{problem} [2]"]


@pytest.mark.parametrize(
    "source",
    [
        "import os\nos.getpid()\n",
        "import os.path\nos.path.join('a')\n",
        "from os import fspath\nfspath('a')\n",
        "from os import fspath as name\n",
        "def f():\n    import os\n",
    ],
)
def test_the_plain_imports_of_os_are_no_problem(source):
    approved = {**APPROVED_IMPORTS, "os.path": "path names"}
    rules = replace(RULES, approved_imports=approved)
    assert source_problems(source, rules, "uiprobe/other.py") == []


@pytest.mark.parametrize(
    "source",
    ["import posix\n", "import nt as x\n", "import os\nx = os\n", "f = [os]\n"],
)
def test_other_ways_to_another_name_for_os_are_flagged_already(source):
    found = source_problems(source, RULES, "uiprobe/other.py")
    assert any("can open or change files" in text for text in found), found


def test_a_file_must_use_exactly_what_its_table_entry_says():
    assert source_problems("x = 1\n", RULES, "uicrawl/desktop.py")
    assert not source_problems("import subprocess\n", RULES, "uicrawl/desktop.py")
    assert source_problems("import socket\n", RULES, "uicrawl/desktop.py")
    assert source_problems("from subprocess import run\n", RULES, "uicrawl/desktop.py")


def test_a_wrong_table_is_reported(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    call = offline_rules.CREATE_BINARY
    (package / "a.py").write_text(f"import re\n{call}\n", encoding="utf-8")
    rules = Rules(
        src=tmp_path,
        packages=("pkg",),
        approved_imports={"re": "regular expressions"},
        allowed_calls={"pkg/a.py": frozenset({call})},
    )
    assert table_problems(rules) == []
    (package / "b.py").write_text(f"{call}\n{call}\nprint(1)\n", encoding="utf-8")

    def problems(**changes) -> str:
        return "\n".join(table_problems(replace(rules, **changes)))

    calls = rules.allowed_calls
    twice = {**calls, "pkg/b.py": frozenset({call})}
    assert "has 2 call sites" in problems(allowed_calls=twice)
    stale = {"pkg/a.py": frozenset({call, "open(path, 'x')"})}
    assert "has 0 call sites" in problems(allowed_calls=stale)
    harmless = {**calls, "pkg/b.py": frozenset({"print(1)"})}
    clean = "print(1)\n"
    (package / "b.py").write_text(clean, encoding="utf-8")
    assert "needs no entry" in problems(allowed_calls=harmless)
    for table in ("allowed_calls", "restricted_imports", "namespace_uses"):
        assert "pkg/gone.py names no source" in problems(**{table: {"pkg/gone.py": ()}})
    gone = {"pkg/gone.py": "_FLAGS"}
    assert "pkg/gone.py names no source" in problems(read_flags=gone)
    gone = {"pkg/gone.py": {call: "a reason"}}
    assert "pkg/gone.py names no source" in problems(explained_calls=gone)
    gone = {"pkg/gone.py": ("save", call)}
    assert "pkg/gone.py names no source" in problems(write_handles=gone)
    gone = frozenset({"pkg/gone.py"})
    assert "pkg/gone.py names no source" in problems(plain_os_sys=gone)
    approved = rules.approved_imports
    assert "without a reason" in problems(approved_imports={"re": " "})
    assert "not imported" in problems(approved_imports={**approved, "json": "x"})
    assert "must not be approved" in problems(
        approved_imports={**approved, "shutil": "x"}
    )
    with pytest.raises(ValueError, match="no source found for gone"):
        table_problems(replace(rules, packages=("pkg", "gone")))


@pytest.mark.parametrize("name", sorted(BYPASS_VECTORS))
def test_the_combined_checks_flag_each_route_to_the_read_flags(name):
    source = READER.read_text(encoding="utf-8")
    anchor, text = BYPASS_VECTORS[name]
    where = BYPASS_ANCHORS[anchor]
    changed = source.replace(where, text + where)
    key = RULES.key(READER)
    counts = allowed_call_counts(changed, key)
    assert source_problems(changed, RULES, key) or counts[READ_ONLY_OPEN] != 1


READ_FLAGS_SOURCE = "import os\n_READ_FLAGS = os.O_RDONLY\nos.open(path, _READ_FLAGS)\n"
READ_FLAGS_RULES = Rules(
    src=Path("src"),
    packages=("pkg",),
    approved_imports={"os": "a reason"},
    allowed_calls={"pkg/a.py": frozenset({"os.open(path, _READ_FLAGS)"})},
    read_flags={"pkg/a.py": "_READ_FLAGS"},
)


def test_the_combined_check_holds_a_file_to_its_read_flags_entry():
    source = READ_FLAGS_SOURCE
    assert source_problems(source, READ_FLAGS_RULES, "pkg/a.py") == []
    for wrong in (
        source.replace("os.O_RDONLY", "os.O_RDONLY | os.O_RDWR"),
        source + "_READ_FLAGS |= os.O_RDWR\n",
        source + "def f(_READ_FLAGS): ...\n",
        source + "def f(sys): ...\n",
        source + "def f(os): ...\n",
    ):
        assert source_problems(wrong, READ_FLAGS_RULES, "pkg/a.py"), wrong


@pytest.mark.parametrize(
    "line",
    [
        "from pkg.a import _READ_FLAGS",
        "a._READ_FLAGS = 1",
        "print(_READ_FLAGS)",
        "_READ_FLAGS = 1",
        "f(_READ_FLAGS=1)",
        "setitem(a, '_READ_FLAGS', 1)",
        "del _READ_FLAGS",
        "def f[_READ_FLAGS](x): ...",
    ],
)
def test_the_combined_check_keeps_other_files_off_the_read_flags(line):
    problem = "touches _READ_FLAGS, the flags constant of another file"
    assert problem in source_problems(line, READ_FLAGS_RULES, "pkg/b.py")
    without = replace(READ_FLAGS_RULES, read_flags={})
    assert problem not in source_problems(line, without, "pkg/b.py")


def test_the_combined_check_holds_a_file_to_plain_imports_of_os_and_sys():
    rules = Rules(
        Path("src"), ("pkg",), {"os": "x"}, plain_os_sys=frozenset({"pkg/a.py"})
    )
    source = "import os\ndef f(sys): ...\n"
    assert source_problems(source, rules, "pkg/a.py") == [
        "binds one of ['os', 'sys']: parameter"
    ]
    assert source_problems(source, rules, "pkg/b.py") == []


@pytest.mark.parametrize(
    "source",
    [MOVED_WRITE, REBOUND_HANDLE, WRITE_AFTER_WITH, MATCH_CAPTURE, GENERATOR_WRITE],
)
def test_the_combined_check_holds_a_file_to_its_write_handle(source):
    key = "uiprobe/pngfile.py"
    assert source_problems(source, RULES, key)
    assert not source_problems(source, replace(RULES, write_handles={}), key)


def _table_problems_of(tmp_path, source: str, **table) -> str:
    """Return the problems of a table for the one file pkg/a.py."""
    package = tmp_path / "pkg"
    package.mkdir(exist_ok=True)
    (package / "a.py").write_text(source, encoding="utf-8")
    rules = Rules(tmp_path, ("pkg",), {"os": "x"}, **table)
    return "\n".join(table_problems(rules))


@pytest.mark.parametrize(
    "call",
    [
        offline_rules.MAKE_FOLDER,
        offline_rules.CREATE_TEXT,
        offline_rules.CREATE_BINARY,
        offline_rules.DISCARD_OUTPUT,
    ],
)
def test_a_call_that_is_safe_as_it_stands_needs_no_reason(tmp_path, call):
    key, source = "pkg/a.py", f"import os\n{call}\n"
    table = {"allowed_calls": {key: frozenset({call})}}
    assert _table_problems_of(tmp_path, source, **table) == ""
    table["explained_calls"] = {key: {call: "a reason"}}
    assert "safe without a reason" in _table_problems_of(tmp_path, source, **table)


@pytest.mark.parametrize(
    "call",
    [
        "open(path, 'w')",
        "open(path, mode='xb')",
        "open(path, 'xb', opener=opener)",
        "open(output, 'w')",
        "open(os.devnull, 'wb', opener=opener)",
        "path.open('xb', size)",
        "path.write_text(data)",
        "io.FileIO(path, 'w')",
        "handle.write(data)",
        "out.writelines(lines)",
        "os.pwritev(fd, [data], 0)",
        "os.open(path, os.O_RDONLY)",
        "os.open(path, _READ_FLAGS)",
        "os.open(path, None)",
        "os.open(path, _READ_FLAGS | os.O_NOFOLLOW)",
        "os.open(os.devnull, get_flags())",
        "_os.open(path, _os.O_RDONLY)",
    ],
)
def test_any_other_allowed_call_needs_a_written_reason(tmp_path, call):
    key, source = "pkg/a.py", f"import os\n{call}\n"
    table = {"allowed_calls": {key: frozenset({call})}}
    missing = f"pkg/a.py: {call!r} needs a reason in explained_calls"
    assert _table_problems_of(tmp_path, source, **table) == missing
    for reason, problem in ((" ", missing), ("a reason", "")):
        table["explained_calls"] = {key: {call: reason}}
        assert _table_problems_of(tmp_path, source, **table) == problem
    del table["allowed_calls"]
    assert "is not allowed" in _table_problems_of(tmp_path, source, **table)


def test_the_open_with_a_flags_constant_is_safe_only_with_its_entry(tmp_path):
    key, source = "pkg/a.py", READ_FLAGS_SOURCE
    table = {"allowed_calls": {key: frozenset({READ_ONLY_OPEN})}}
    entry = {"read_flags": {key: "_READ_FLAGS"}}
    assert _table_problems_of(tmp_path, source, **table, **entry) == ""
    other = {"read_flags": {key: "_OTHER"}}
    found = _table_problems_of(tmp_path, source, **table, **other)
    assert f"{READ_ONLY_OPEN!r} needs a reason" in found
    assert "read_flags needs the allowed call os.open(path, _OTHER)" in found


def test_further_calls_beside_a_checked_write_need_a_reason(tmp_path):
    key, opener = "pkg/a.py", RUNLOG_OPEN_BINARY
    saver = (
        "import os\ndef save(path, data):\n    handle = open(path, 'xb')\n"
        "    with handle:\n        handle.write(data)\n"
    )
    created = {"write_handles": {key: ("save", opener)}}

    def problems(source: str, *calls: str, **table) -> str:
        table = {"allowed_calls": {key: frozenset(calls)}, **created, **table}
        return _table_problems_of(tmp_path, source, **table)

    assert problems(saver, opener, RUNLOG_WRITE) == ""
    for extra in (
        "out.writelines(lines)",
        "os.pwrite(fd, data, 0)",
        "os.writev(fd, [data])",
        RUNLOG_MKDIR,
    ):
        source = f"{saver}{extra}\n"
        found = problems(source, opener, RUNLOG_WRITE, extra)
        assert found == f"pkg/a.py: {extra!r} needs a reason in explained_calls"
        reason = {"explained_calls": {key: {extra: "a reason"}}}
        assert problems(source, opener, RUNLOG_WRITE, extra, **reason) == ""
    assert "write_handles needs ['handle.write(data)']" in problems(saver, opener)
    assert f"write_handles needs [{opener!r}]" in problems(saver, RUNLOG_WRITE)
    for wrong in ("open(path, 'wb')", "open(path, 'xb', opener=opener)"):
        source = saver.replace(opener, wrong)
        entry = {"write_handles": {key: ("save", wrong)}}
        found = problems(source, wrong, RUNLOG_WRITE, **entry)
        assert found == f"pkg/a.py: the opener {wrong} may replace a file"


@pytest.mark.parametrize(
    ("call", "line"),
    [
        (RUNLOG_MKDIR, "import errno as os"),
        (RUNLOG_MKDIR, "def f(os): ..."),
        (RUNLOG_OPEN_BINARY, "from base import replace_file as open"),
        (RUNLOG_OPEN_BINARY, "def f(open): ..."),
        (RUNLOG_OPEN_BINARY, "from base import *"),
        (RUNLOG_MKDIR, "from .storage import *"),
    ],
)
def test_the_names_in_an_allowed_call_keep_their_meaning(call, line):
    rules = replace(
        READ_FLAGS_RULES,
        read_flags={},
        siblings=("base",),
        approved_imports={"os": "x", "errno": "x"},
        allowed_calls={"pkg/a.py": frozenset({call})},
    )
    source = f"import os\n{call}\n"
    assert source_problems(source, rules, "pkg/a.py") == []
    found = source_problems(f"{source}{line}\n", rules, "pkg/a.py")
    assert any(text.startswith("binds one of") for text in found), found


def test_a_star_import_may_bind_the_open_of_a_checked_writer(tmp_path):
    """The sibling module exports an `open` that shadows the builtin."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "storage.py").write_text(
        "def open(path, mode):\n    return path\n", encoding="utf-8"
    )
    saver = (
        "def save(path, data):\n    handle = open(path, 'xb')\n"
        "    with handle:\n        handle.write(data)\n"
    )
    key = "pkg/a.py"
    rules = Rules(
        tmp_path,
        ("pkg",),
        {},
        allowed_calls={key: frozenset({RUNLOG_OPEN_BINARY, RUNLOG_WRITE})},
        write_handles={key: ("save", RUNLOG_OPEN_BINARY)},
    )
    assert source_problems(saver, rules, key) == []
    found = source_problems(f"from .storage import *\n{saver}", rules, key)
    assert "binds one of ['open']: from import *" in found
    # A file that has no name to protect may use one.
    assert source_problems("from .storage import *\n", rules, "pkg/b.py") == []


def test_a_star_import_may_bind_the_flags_constant_of_another_file():
    source = "from .reader import *\n"
    problem = "touches READ_FLAGS, the flags constant of another file"
    rules = Rules(Path("src"), ("pkg",), {})
    assert source_problems(source, rules, "pkg/__init__.py") == []
    own = replace(rules, read_flags={"pkg/reader.py": "READ_FLAGS"})
    assert problem in source_problems(source, own, "pkg/__init__.py")
    sibling = replace(rules, sibling_flags=frozenset({"READ_FLAGS"}))
    assert problem in source_problems(source, sibling, "pkg/__init__.py")


def test_an_allowed_call_that_is_no_python_is_refused_by_name():
    calls = {"pkg/a.py": frozenset({"open(path, 'x', newline='\n')"})}
    with pytest.raises(ValueError, match=r"pkg/a\.py: the allowed call .*newline"):
        Rules(Path("src"), ("pkg",), {}, allowed_calls=calls)


def _approvals_of(tmp_path, source: str, approved: dict[str, str]) -> list[str]:
    """Return the problems of a table with these approvals for one file."""
    package = tmp_path / "pkg"
    package.mkdir(exist_ok=True)
    (package / "a.py").write_text(source, encoding="utf-8")
    return table_problems(Rules(tmp_path, ("pkg",), approved, siblings=("base",)))


def test_an_approval_of_a_name_that_is_no_module_is_spare(tmp_path):
    source = "from pathlib import Path\nfrom concurrent import futures\n"
    names = ("pathlib", "concurrent", "concurrent.futures")
    approved = dict.fromkeys(names, "a reason")
    assert _approvals_of(tmp_path, source, approved) == []
    for name in ("pathlib.Path", "json"):
        spare = {**approved, name: "a reason"}
        assert _approvals_of(tmp_path, source, spare) == [
            f"{name} is approved but not imported as a module"
        ]


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("import madeup.sub", "madeup.sub"),
        # Not found here, as on a Python version that lacks the submodule.
        ("from concurrent import madeup", "concurrent.madeup"),
        # A class and also a submodule: importing it needs the approval.
        ("from unittest import main", "unittest.main"),
    ],
)
def test_an_approval_that_may_be_of_a_module_is_not_spare(tmp_path, source, name):
    approved = dict.fromkeys(("concurrent", "unittest", name), "a reason")
    source = f"import concurrent, unittest\n{source}\n"
    assert _approvals_of(tmp_path, source, approved) == []


def _set_import_traps(tmp_path, monkeypatch) -> None:
    """Put packages on the path that raise as soon as anything imports them."""
    monkeypatch.setitem(NEVER_APPROVE, "never", "made up")
    monkeypatch.syspath_prepend(tmp_path)
    for name in ("pkg", "base", "never", "requests", "other"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_text(
            f"raise RuntimeError('{name} was imported')\n", encoding="utf-8"
        )


@pytest.mark.parametrize(
    ("package", "approved", "problems"),
    [
        ("pkg", {"pkg": "x"}, ["pkg is an own", "pkg.child is an own"]),
        ("base", {"base": "x"}, ["base is an own", "base.child is an own"]),
        ("never", {"never": "x"}, ["never must not", "never.child must not"]),
        ("requests", {"requests": "x"}, ["requests must", "requests.child must"]),
        ("other", {"other": " "}, ["other is approved without a reason"]),
        ("other", {}, []),  # the import itself is flagged in the source
    ],
)
def test_a_wrong_approval_never_runs_the_code_of_a_package(
    tmp_path, monkeypatch, package, approved, problems
):
    _set_import_traps(tmp_path, monkeypatch)
    source = f"from {package} import child\n"
    approved = {**approved, f"{package}.child": "a reason"}
    found = _approvals_of(tmp_path, source, approved)
    assert len(found) == len(problems)
    for text, start in zip(found, problems, strict=True):
        assert text.startswith(start)


def test_a_blank_approval_is_not_looked_up_in_an_approved_package(
    tmp_path, monkeypatch
):
    _set_import_traps(tmp_path, monkeypatch)
    blank = {"other": "a reason", "other.child": " "}
    found = _approvals_of(tmp_path, "from other import child\n", blank)
    assert found == ["other.child is approved without a reason"]


def test_a_sound_approval_is_looked_up_and_springs_the_trap(tmp_path, monkeypatch):
    _set_import_traps(tmp_path, monkeypatch)
    source = "from other import child\n"
    sound = {"other": "a reason", "other.child": "a reason"}
    with pytest.raises(RuntimeError, match="other was imported"):
        _approvals_of(tmp_path, source, sound)
    rules = Rules(tmp_path, ("pkg",), {"other": "a reason"})
    with pytest.raises(RuntimeError, match="other was imported"):
        source_problems(source, rules, "pkg/a.py")
    key, source = "pkg/a.py", f"{source}{RUNLOG_OPEN_BINARY}\n"
    (tmp_path / key).write_text(source, encoding="utf-8")
    with pytest.raises(RuntimeError, match="other was imported"):
        table_problems(
            replace(rules, allowed_calls={key: frozenset({RUNLOG_OPEN_BINARY})})
        )


def test_the_getattr_of_a_module_is_not_run(tmp_path, monkeypatch):
    """A lazy package imports more when it is asked for a name."""
    monkeypatch.syspath_prepend(tmp_path)
    (tmp_path / "lazy_made_up").mkdir()
    (tmp_path / "lazy_made_up" / "__init__.py").write_text(
        "class Here: ...\ndef __getattr__(name):\n    raise RuntimeError(name)\n",
        encoding="utf-8",
    )
    source = "from lazy_made_up import Here, Later\n"
    names = ("lazy_made_up", "lazy_made_up.Here", "lazy_made_up.Later")
    try:
        found = _approvals_of(tmp_path, source, dict.fromkeys(names, "a reason"))
    finally:
        sys.modules.pop("lazy_made_up", None)
    assert found == ["lazy_made_up.Here is approved but not imported as a module"]


@pytest.mark.parametrize(
    ("package", "reason", "flagged"),
    [
        ("never", "a reason", True),
        ("requests", "a reason", True),
        ("other", " ", True),
        ("other", None, True),
        ("pkg", "a reason", False),
        ("base", "a reason", False),
    ],
)
def test_an_import_with_a_wrong_approval_is_flagged_and_not_looked_up(
    tmp_path, monkeypatch, package, reason, flagged
):
    _set_import_traps(tmp_path, monkeypatch)
    source = f"from {package} import child\n{RUNLOG_OPEN_BINARY}\n"
    (tmp_path / "pkg" / "a.py").write_text(source, encoding="utf-8")
    key = "pkg/a.py"
    rules = Rules(
        tmp_path,
        ("pkg",),
        {} if reason is None else {package: reason},
        allowed_calls={key: frozenset({RUNLOG_OPEN_BINARY})},
        siblings=("base",),
    )
    problem = ["can open or change files at lines [1]"] if flagged else []
    if package == "requests":
        problem.insert(0, "imports forbidden modules: ['requests', 'requests.child']")
    assert source_problems(source, rules, key) == problem
    table_problems(rules)  # looks at the calls of the same file, and must not raise


def test_the_files_held_to_the_plain_imports_are_these():
    expected = {"uidrive/settingsfile.py", "uicrawl/settings.py"}
    assert expected == RULES.plain_os_sys


def test_only_a_name_in_an_allowed_call_is_protected():
    """A method named `open`, or the word in a string, changes no builtin."""
    calls = frozenset({offline_rules.DISCARD_OUTPUT, "x.replace('open', '')"})
    rules = replace(READ_FLAGS_RULES, read_flags={}, allowed_calls={"pkg/a.py": calls})
    source = "import os\n" + "".join(f"{call}\n" for call in sorted(calls))
    method = "class C:\n    def open(self): ...\n"
    assert source_problems(source + method, rules, "pkg/a.py") == []


def test_a_table_can_keep_its_files_off_the_flags_of_a_sibling():
    rules = Rules(Path("src"), ("pkg",), {}, siblings=("base",))
    source = "from base.reader import _READ_FLAGS\n"
    assert source_problems(source, rules, "pkg/a.py") == []
    listed = replace(rules, sibling_flags=frozenset({"_READ_FLAGS"}))
    assert source_problems(source, listed, "pkg/a.py") == [
        "touches _READ_FLAGS, the flags constant of another file"
    ]
    with pytest.raises(ValueError, match="are flags constants of siblings too"):
        replace(listed, read_flags={"pkg/a.py": "_READ_FLAGS"})
    twice = {"pkg/a.py": "_READ_FLAGS", "pkg/b.py": "_READ_FLAGS"}
    with pytest.raises(ValueError, match="have a constant of one name"):
        replace(rules, read_flags=twice)


def test_the_optional_entries_of_a_table_are_given_by_name():
    by_position = [f.name for f in fields(Rules) if not f.kw_only]
    assert by_position == ["src", "packages", "approved_imports"]


@pytest.mark.parametrize(
    ("packages", "siblings", "problem"),
    [
        ((), (), "at least one package"),
        ("pkg", (), "not one string"),
        (("pkg",), "other", "not one string"),
        (("pkg", "pkg"), (), "pkg is named more than once"),
        (("pkg",), ("pkg",), "pkg is named more than once"),
        (("pkg",), ("other", "other"), "other is named more than once"),
        (("",), (), "not a plain top-level package name"),
        (("pkg.sub",), (), "not a plain top-level package name"),
        (("pkg/sub",), (), "not a plain top-level package name"),
        (("..",), (), "not a plain top-level package name"),
        (("class",), (), "not a plain top-level package name"),
        (("pkg",), ("other.sub",), "not a plain top-level package name"),
        (("aifc",), (), "aifc is a module that must not"),  # never approved
        (("pkg",), ("logging",), "logging is a module that must not"),
        (("pkg",), ("requests",), "requests is a module that must not"),  # forbidden
        (("pkg",), ("subprocess",), "subprocess is a module that must not"),
        (("pkg",), ("turtle",), "turtle is a module that must not"),  # stdlib
    ],
)
def test_a_table_with_wrong_package_names_is_refused(packages, siblings, problem):
    with pytest.raises(ValueError, match=problem):
        Rules(Path("src"), packages, {}, siblings=siblings)


def test_an_own_or_sibling_module_must_not_be_approved(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "a.py").write_text("import pkg.b\nimport other.c\n", encoding="utf-8")
    rules = Rules(tmp_path, ("pkg",), {}, siblings=("other",))
    assert table_problems(rules) == []
    for name in ("pkg.b", "other.c"):
        wrong = replace(rules, approved_imports={name: "a reason"})
        assert table_problems(wrong) == [
            f"{name} is an own module and needs no approval"
        ]


def test_a_package_of_its_own_is_held_to_its_table(tmp_path):
    """One made-up package, `pkg`, built on a sibling, `base`."""
    call = offline_rules.CREATE_BINARY
    (tmp_path / "pkg" / "sub").mkdir(parents=True)
    (tmp_path / "pkg" / "store.py").write_text(
        f"import json\nfrom base.errors import E\n{call}\n", encoding="utf-8"
    )
    (tmp_path / "pkg" / "sub" / "store.py").write_text("x = 1\n", encoding="utf-8")
    rules = Rules(
        src=tmp_path,
        packages=("pkg",),
        approved_imports={"json": "a reason"},
        allowed_calls={"pkg/store.py": frozenset({call})},
        siblings=("base",),
    )
    keys = [rules.key(path) for path in rules.sources()]
    assert keys == ["pkg/store.py", "pkg/sub/store.py"]
    for key in keys:
        source = rules.path(key).read_text(encoding="utf-8")
        assert source_problems(source, rules, key) == []
    assert table_problems(rules) == []
    # Its own modules and the sibling's pass; a name that only starts alike and
    # a package that is not in the table do not.
    for module in ("pkg", "pkg.sub", "base", "base.errors"):
        assert source_problems(f"import {module}\n", rules, "pkg/a.py") == [], module
        assert source_problems(f"from {module} import x\n", rules, "pkg/a.py") == []
    for module in ("pkg2", "pkgs.sub", "basement", "base_errors", "uiprobe"):
        for source in (f"import {module}\n", f"from {module} import x\n"):
            assert source_problems(source, rules, "pkg/a.py") == [
                "can open or change files at lines [1]"
            ], source
    # The allowance holds only in its file, and there for one call.
    assert source_problems(f"{call}\n", rules, "pkg/store.py") == []
    assert source_problems(f"{call}\n{call}\n", rules, "pkg/store.py")
    for key in ("pkg/sub/store.py", "pkg/other.py", "base/store.py", "store.py"):
        assert source_problems(f"{call}\n", rules, key), key
