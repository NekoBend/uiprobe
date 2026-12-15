"""Static checks: the code talks only to local adb and only creates new files.

The code is src/uiprobe, src/adbwire, src/adbguest, src/stateset, src/uidrive and
src/uicrawl, held to the same rules.

Network and process rules: no network library anywhere, `socket` and
`subprocess` only in adbwire/adb.py, and `subprocess` also in uicrawl/desktop.py
(the desktop notification), no import by name, no process started through `os`.

Rules for files (an allowlist, not a denylist):

uiprobe's code (src/uiprobe) must never delete, rename, truncate or overwrite
a file. It creates files in three places only, each through the call sites
listed in ALLOWED_CALLS. settings.py creates the settings file through its
create-only `open(path, 'x', encoding='utf-8', newline='\\n')` (an existing
file is an error) and has one read-only `os.open(path, _READ_FLAGS)` (see
below). runlog.py creates files and folders through four calls, each with
exactly one call site there: `os.mkdir(path, 0o700)` (a new folder only its
owner can open; no `exist_ok`, no parents),
`open(path, 'x', encoding='utf-8', newline='\\n')` and `open(path, 'xb')`
(create-only: an existing file is an error), and `handle.write(data)` (the
write into a file that was just created). pngfile.py (the screenshot file)
has only two of them, `open(path, 'xb')` and `handle.write(data)`, each with
exactly one call site there. htmlfile.py (the page of `uiprobe tree --html`)
has the other two, the create-only text `open(path, 'x', encoding='utf-8',
newline='\\n')` and `handle.write(data)`, each with exactly one call site
there. Each
allowance holds only in its own file: a changed call, or an allowed call in a
file whose entry does not list it, is flagged. Instead of listing what is
dangerous after the fact, this check flags every REFERENCE (a call, but also
`writer = open`, `opener=open`, `getattr(os, "replace")`) to a name that can
open or change a file, and every import of a module that is not on the
APPROVED_IMPORTS list. What stays is allowed only through ALLOWED_CALLS below.

What is flagged (see `file_changes`):
  * the builtin `open`, and the names in FLAGGED_NAMES (`io.open`,
    `os.open`, `os.remove`, `os.replace`, `os.ftruncate`, ...), through any
    `import x as y` or `from x import y` alias;
  * the `Path` and writer methods in PATH_METHODS, matched by name on any
    receiver (a false positive on an unrelated method is accepted and goes
    into ALLOWED_CALLS), and `copy` when it is given an argument (`dict.copy()`
    passes, `path.copy(target)` does not);
  * any import (``import x``, ``from x import y``, any submodule) of a module
    that is not in APPROVED_IMPORTS, stdlib or not; relative imports and
    ``uiprobe`` itself are fine (see below);
  * a bare use of `os`, `io`, `builtins`, ... as a value (`x = os`,
    `f(os)`, `from os import *`), `__import__`, `eval`, `exec`, `globals`;
  * `getattr`/`setattr`/`delattr`/`__import__`/`import_module` calls with a
    string that names one of the above (or, for getattr, a name that is not
    a literal).

How to approve a module: add its full dotted name to APPROVED_IMPORTS with a
reason that says why it cannot write a file except through the names flagged
here (FLAGGED_NAMES, PATH_METHODS). Approve only a module you have read about:
the writers in NEVER_APPROVE (shutil, tempfile, cProfile, pstats, wave, zipfile,
...) write files through ordinary-looking calls such as ``dump_stats(path)``
and must stay out. A submodule needs its own entry
(``xml.etree.ElementTree``); ``from x import y`` needs ``x``, and ``x.y`` as
well when ``y`` is a submodule. Add a regression vector to
`test_file_changes_are_found` or `test_a_never_approved_import_is_flagged`.

How to allow a call site: add an entry to ALLOWED_CALLS, keyed by the path
relative to src (`uiprobe/_clishared.py`, `uicrawl/runlog.py`), holding the
call exactly as `ast.unparse` prints it (so quotes, spacing and argument
order must match; an alias, an extra argument or other flags no longer match). The entry
exempts only that call's function reference; its arguments are checked as
usual. An entry covers exactly one call site: a second identical call is
flagged, and `test_each_allowed_call_has_exactly_one_site` fails.
The settings reader has one read-only call, `os.open(path, _READ_FLAGS)`, in
uidrive/settingsfile.py only. It is allowed because its flags cannot write:
the flags are passed through the module constant `_READ_FLAGS`, whose
definition is checked by AST (`read_flags_problems`: only O_RDONLY,
O_NONBLOCK, O_CLOEXEC, O_NOCTTY, O_BINARY and O_NOINHERIT, combined with `|`,
assigned directly or under a
`sys.platform` branch) and whose runtime value is checked to hold
none of O_WRONLY, O_RDWR, O_CREAT, O_TRUNC, O_APPEND, O_EXCL and O_TEMPORARY.
A future file-creating call must create and never replace, for example:
    "store.py": {"os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 384)"}
(or `open(path, "x")`), and the same change must show up in review. A stale
entry (one that no longer matches any call) fails `test_allowed_calls_are_used`.

Routes to a module's globals (`__globals__`, `__dict__`, `f_globals`, `f_locals`, the
builtin `vars` and `locals`, `sys.modules`, any attribute named `__setattr__`
or `__delattr__`, and `getattr`/`setattr`/`delattr` called with a
literal "__globals__", "__dict__" or "f_globals") are flagged in every file
under src/uiprobe (`namespace_routes`), because they could rebind the constant.
Every file is also checked for a store, augmented store or delete whose target
is an attribute of an imported module name (`os.O_NONBLOCK = ...`,
`os.O_NONBLOCK |= ...`, `del os.x`, `sys.platform = ...`;
`module_attribute_changes`). In the reader (settingsfile.py) and in settings.py,
`os` and `sys` may be bound only by
the top-level `import os` and `import sys` (`unapproved_bindings`): a class,
def, import alias, assignment, parameter, loop or with target, except name,
match capture or global/nonlocal of those names is flagged.

Scope: the guard is a review aid. It catches mistakes and the routes listed
here; it is not a defense against deliberate evasion, whether written out or
built at runtime. Known limits include routes through re-exported modules (for
example os.path.os or subprocess.os), reflection, and names or keys built at
runtime; review covers those. (`io._io.open` is caught: `open` is matched by
name.) `sys.modules["os"].remove` and
`os.__dict__["remove"]` are flagged now (`namespace_routes`). The runtime guard
in conftest.py judges deletes, renames and truncates, and also blocks
write-mode opens inside the repository.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import tomllib
from pathlib import Path

import pytest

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
SOURCES = sorted(
    [
        *SOURCE_DIR.rglob("*.py"),
        *ADBWIRE_DIR.rglob("*.py"),
        *ADBGUEST_DIR.rglob("*.py"),
        *STATESET_DIR.rglob("*.py"),
        *UIDRIVE_DIR.rglob("*.py"),
        *UICRAWL_DIR.rglob("*.py"),
    ]
)


def source_id(path):
    """Return a test id that tells the packages apart."""
    return path.relative_to(ROOT / "src").as_posix()


def allowlist_key(path):
    """Return the key of `path` in ALLOWED_CALLS: its path under src.

    Every package is keyed the same way (``uiprobe/_clishared.py``,
    ``uicrawl/runlog.py``), so a file of one package cannot take the
    allowance of a file of the same name in another, or in a folder below it.
    """
    return path.relative_to(ROOT / "src").as_posix()


def key_path(key):
    """Return the file that the key `key` of ALLOWED_CALLS names."""
    return ROOT / "src" / key


# A module is forbidden when its dotted name equals an entry or lies under it.
FORBIDDEN_MODULES = frozenset(
    {
        "http",
        "urllib",
        "ftplib",
        "smtplib",
        "poplib",
        "imaplib",
        "nntplib",
        "telnetlib",
        "xmlrpc",
        "ssl",
        "_ssl",
        "socketserver",
        "webbrowser",
        "asyncio",
        "requests",
        "httpx",
        "aiohttp",
        "urllib3",
        "logging.handlers",  # HTTPHandler and SysLogHandler open sockets
        "multiprocessing",  # connections, managers, process pools
        "concurrent.futures.process",
        "pty",
        "ctypes",  # could call anything
        "importlib",  # could import any of the above by name
        "runpy",
        "pickle",  # loading one runs code
    }
)
ADB_ONLY_MODULES = frozenset({"socket", "_socket", "subprocess"})
ADB_MODULE = ADBWIRE_DIR / "adb.py"
# desktop.py starts the desktop notification tool: `subprocess`, not `socket`.
DESKTOP_MODULE = "desktop.py"  # in src/uicrawl
DESKTOP_ALLOWED = ["subprocess"]

DYNAMIC_IMPORTS = frozenset({"__import__", "import_module"})
# `os` functions that start a process or replace this one.
PROCESS_FUNCTIONS = frozenset({"system", "popen", "startfile", "fork", "forkpty"})
PROCESS_PREFIXES = ("exec", "spawn", "posix_spawn")


def imported_modules(source: str) -> set[str]:
    """Return the dotted name of every module the source imports.

    ``from a import b`` counts both ``a`` and ``a.b``, since ``b`` may be a
    submodule.
    """
    modules: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def is_under(module: str, banned: frozenset[str]) -> bool:
    """Return True when `module` is, or is inside, one of the `banned` modules."""
    parts = module.split(".")
    return any(".".join(parts[:i]) in banned for i in range(1, len(parts) + 1))


def banned_imports(source: str, banned: frozenset[str]) -> list[str]:
    return sorted(m for m in imported_modules(source) if is_under(m, banned))


def _is_process_function(name: str) -> bool:
    return name in PROCESS_FUNCTIONS or name.startswith(PROCESS_PREFIXES)


def dynamic_imports(source: str) -> list[int]:
    """Return the lines that import by name, such as ``__import__(...)``."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else None
        if isinstance(func, ast.Attribute):
            name = func.attr
        if name in DYNAMIC_IMPORTS:
            lines.append(node.lineno)
    return lines


def _starts_process(node: ast.Attribute | ast.ImportFrom) -> bool:
    if isinstance(node, ast.Attribute):
        return (
            isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and _is_process_function(node.attr)
        )
    return node.module == "os" and any(
        _is_process_function(alias.name) for alias in node.names
    )


def process_starters(source: str) -> list[int]:
    """Return the lines that use an ``os`` function that starts a process."""
    tree = ast.parse(source)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute | ast.ImportFrom) and _starts_process(node)
    ]


# The only modules src/uiprobe may import (relative imports and `uiprobe.*`
# aside): full dotted name -> why it cannot write a file except through names
# this check already flags. Anything else is flagged, whatever it is.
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
# Never approve these: why each one writes or deletes files through calls this
# check cannot tell from reading (a path or a name goes in, a file comes out).
NEVER_APPROVE: dict[str, str] = {
    "shutil": "copies, moves and deletes trees",
    "tempfile": "creates and removes files and directories",
    "zipfile": "writes and extracts archives",
    "tarfile": "writes and extracts archives",
    "gzip": "GzipFile writes a file by name",
    "bz2": "BZ2File writes a file by name",
    "lzma": "LZMAFile writes a file by name",
    "logging": "file handlers",
    "mmap": "writes through a mapping",
    "fileinput": "in-place editing",
    "dbm": "opens a database file for writing",
    "shelve": "opens a database file for writing",
    "sqlite3": "creates and writes database files",
    "cProfile": "Profile().dump_stats(path) writes a file",
    "profile": "dump_stats(path) writes a file",
    "pstats": "Stats().dump_stats(path) writes a file",
    "wave": "open(path, 'wb') writes a file",
    "aifc": "open(path, 'wb') writes a file",
    "sunau": "open(path, 'wb') writes a file",
    "pickle": "dump writes to a stream; loading runs code",
    "marshal": "dump writes to a stream",
    "csv": "writers write to streams, often a file opened elsewhere",
    "configparser": "ConfigParser.write(fp) writes to streams",
    "plistlib": "dump(value, fp) writes to streams",
    "trace": "writes coverage files",
    "py_compile": "compile() writes a .pyc",
    "compileall": "writes .pyc files",
    "zipapp": "creates archives",
    "posix": "os under its other name",
    "nt": "os under its other name",
    "_io": "io under its other name",
}
# Modules whose attributes open or change files: using the module itself as a
# value would hide the attribute access from this check.
FILE_ACCESS_MODULES = frozenset(
    {"os", "io", "builtins", "codecs", "posix", "nt", "_io", "argparse"}
)
FLAGGED_NAMES = frozenset(
    {
        "open",  # the builtin
        "builtins.open",
        "codecs.open",
        "io.open",
        "io.FileIO",
        "io.open_code",
        "pathlib.Path.open",
        "pathlib.Path.replace",
        "os.open",
        "os.fdopen",
        "os.remove",
        "os.unlink",
        "os.rename",
        "os.renames",
        "os.replace",
        "os.rmdir",
        "os.removedirs",
        "os.truncate",
        "os.ftruncate",
        "os.link",
        "os.symlink",
        "os.mkfifo",
        "os.mknod",
        "os.chmod",
        "os.chown",
        "os.utime",
        "os.mkdir",
        "os.makedirs",
        "os.lchmod",
        "os.lchown",
        "os.fchmod",
        "os.fchown",
        "os.posix_fallocate",
        "os.copy_file_range",
        "os.write",
        "os.writev",
        "os.pwrite",
        "os.pwritev",
        "os.eventfd_write",
        "os.sendfile",
        "os.splice",
        "os.setxattr",
        "os.removexattr",
        "os.chflags",
        "os.lchflags",
        "argparse.FileType",  # opens (and truncates) the file it is given
    }
)
# Matched by name on any receiver: the type of the receiver is not known here.
PATH_METHODS = frozenset(
    {
        "open",
        "write_text",
        "write_bytes",
        "touch",
        "unlink",
        "rename",
        "replace",
        "rmdir",
        "mkdir",
        "symlink_to",
        "hardlink_to",
        "link_to",
        "chmod",
        "lchmod",
        "move",
        "move_into",
        "copy_into",  # Python 3.14: overwrites an existing target
        "write",  # file objects and ElementTree.write
        "writelines",
        "write_c14n",  # ElementTree.write_c14n
        "truncate",  # file objects and streams: `stream.seek(0); stream.truncate(0)`
    }
)
# Flagged only when called with an argument or used as a value: `dict.copy()`
# takes none, `Path.copy(target)` (Python 3.14) overwrites `target`.
ARGUMENT_METHODS = frozenset({"copy"})
# Names that reach the above by a string or hide a module, never needed here.
DYNAMIC_NAMES = frozenset({"__import__", "__builtins__", "eval", "exec", "globals"})
STRING_LOOKUPS = frozenset(
    {"getattr", "setattr", "delattr", "__import__", "import_module", "__getattribute__"}
)
_FLAGGED_LEAVES = frozenset(name.rsplit(".", 1)[-1] for name in FLAGGED_NAMES)

# ast.unparse prints the literal 0o700 as 448.
RUNLOG_MKDIR = "os.mkdir(path, 448)"
RUNLOG_OPEN_TEXT = "open(path, 'x', encoding='utf-8', newline='\\n')"
RUNLOG_OPEN_BINARY = "open(path, 'xb')"
RUNLOG_WRITE = "handle.write(data)"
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
    # The page writer of `uiprobe tree --html` creates one new text file and
    # writes the page into it: mode 'x' fails when anything is at the path, a
    # link included. It makes no folder and opens no binary file.
    "uicrawl/htmlfile.py": frozenset(HTMLFILE_CALLS),
}


def _import_aliases(tree: ast.AST) -> dict[str, str]:
    """Map every name an import binds to the qualified name it stands for."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:  # `import os.path` binds `os`
                    top = alias.name.split(".", 1)[0]
                    aliases[top] = top
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def _qualified(node: ast.AST, aliases: dict[str, str]) -> str | None:
    """Return the dotted name of a name or attribute chain, aliases resolved."""
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = _qualified(node.value, aliases)
        return None if base is None else f"{base}.{node.attr}"
    return None


def _is_own_module(name: str) -> bool:
    return name in (
        "uiprobe",
        "adbwire",
        "adbguest",
        "stateset",
        "uidrive",
        "uicrawl",
    ) or name.startswith(
        ("uiprobe.", "adbwire.", "adbguest.", "stateset.", "uidrive.", "uicrawl.")
    )


def _is_submodule(name: str) -> bool:
    """Return True when `name` (``pkg.x``) is a module, not an attribute of pkg.

    Only asked after ``pkg`` is approved, so importing it here runs approved
    code only.
    """
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _unapproved_module(name: str) -> bool:
    return not _is_own_module(name) and name not in APPROVED_IMPORTS


def _flagged_import(node: ast.Import | ast.ImportFrom) -> bool:
    if isinstance(node, ast.Import):
        return any(_unapproved_module(alias.name) for alias in node.names)
    if node.level or not node.module:
        return False  # a relative import names uiprobe's own modules
    module = node.module
    if _unapproved_module(module):
        return True
    return any(
        f"{module}.{alias.name}" in FLAGGED_NAMES
        or (alias.name == "*" and module in FILE_ACCESS_MODULES)
        or (
            not _is_own_module(module)
            and _unapproved_module(f"{module}.{alias.name}")
            and _is_submodule(f"{module}.{alias.name}")
        )
        for alias in node.names
    )


def _names_something_flagged(text: str) -> bool:
    parts = set(text.split("."))
    return bool(
        parts & (frozenset(NEVER_APPROVE) | FILE_ACCESS_MODULES | _FLAGGED_LEAVES)
        or parts & PATH_METHODS
    )


def _is_flagged_string_lookup(call: ast.Call) -> bool:
    func = call.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    if name not in STRING_LOOKUPS:
        return False
    arguments = [*call.args, *(k.value for k in call.keywords)]
    if name in {"getattr", "setattr", "delattr"}:
        attribute = call.args[1] if len(call.args) > 1 else None
        if not (
            isinstance(attribute, ast.Constant) and isinstance(attribute.value, str)
        ):
            return True  # a computed name cannot be shown to be harmless
    return any(
        isinstance(a, ast.Constant)
        and isinstance(a.value, str)
        and _names_something_flagged(a.value)
        for a in arguments
    )


def _allowed_functions(tree: ast.AST, filename: str, allowed: dict) -> set[ast.AST]:
    """Return the function nodes of the calls listed in `allowed` for `filename`."""
    calls = allowed.get(filename, frozenset())
    exempt: set[ast.AST] = set()
    seen: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            text = ast.unparse(node)
            # Each allowed call is one site: a second identical call is flagged.
            if text in calls and text not in seen:
                seen.add(text)
                exempt.add(node.func)
    return exempt


def _used_with_argument(node: ast.Attribute, parents: dict) -> bool:
    """Return False only for a call of the method that passes no argument."""
    parent = parents.get(node)
    if isinstance(parent, ast.Call) and parent.func is node:
        return bool(parent.args or parent.keywords)
    return True


def file_changes(
    source: str,
    filename: str = "",
    allowed: dict[str, frozenset[str]] | None = None,
) -> list[int]:
    """Return the lines that can open, create-over, delete or change a file.

    Everything that is not reading or `ALLOWED_CALLS` is flagged: see the
    module docstring for the rules. `filename` selects the allowlist entries.
    """
    allowed = ALLOWED_CALLS if allowed is None else allowed
    tree = ast.parse(source)
    aliases = _import_aliases(tree)
    parents = {
        child: parent
        for parent in ast.walk(tree)
        for child in ast.iter_child_nodes(parent)
    }
    exempt = _allowed_functions(tree, filename, allowed)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            if _flagged_import(node):
                lines.add(node.lineno)
        elif isinstance(node, ast.Call):
            if node.func not in exempt and _is_flagged_string_lookup(node):
                lines.add(node.lineno)
        elif isinstance(node, ast.Name | ast.Attribute) and node not in exempt:
            qualified = _qualified(node, aliases)
            is_method = isinstance(node, ast.Attribute) and (
                node.attr in PATH_METHODS
                or (
                    node.attr in ARGUMENT_METHODS and _used_with_argument(node, parents)
                )
            )
            if qualified in FLAGGED_NAMES or is_method:
                lines.add(node.lineno)
            elif isinstance(node, ast.Name):
                parent = parents.get(node)
                is_base = isinstance(parent, ast.Attribute) and parent.value is node
                if node.id in DYNAMIC_NAMES or (
                    qualified in FILE_ACCESS_MODULES and not is_base
                ):
                    lines.add(node.lineno)
    return sorted(lines)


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
    found = banned_imports(path.read_text(encoding="utf-8"), ADB_ONLY_MODULES)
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


def allowed_call_counts(source: str, filename: str) -> dict[str, int]:
    """Return how many call sites match each allowlist entry of `filename`."""
    calls = ALLOWED_CALLS.get(filename, frozenset())
    texts = [
        ast.unparse(n) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
    ]
    return {call: texts.count(call) for call in sorted(calls)}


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
    own = {name for name in imported if _is_own_module(name)}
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
    assert banned_imports(source, ADB_ONLY_MODULES)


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
READ_FLAG_NAMES = frozenset(
    {"O_RDONLY", "O_NONBLOCK", "O_CLOEXEC", "O_NOCTTY", "O_BINARY", "O_NOINHERIT"}
)
WRITE_FLAG_NAMES = (
    "O_WRONLY",
    "O_RDWR",
    "O_CREAT",
    "O_TRUNC",
    "O_APPEND",
    "O_EXCL",
    "O_TEMPORARY",
)


def _flag_expression_problem(node: ast.expr) -> str | None:
    """Return why `node` is not `os.O_A | os.O_B ...` of read-only names."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _flag_expression_problem(node.left) or _flag_expression_problem(
            node.right
        )
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
        and node.attr in READ_FLAG_NAMES
    ):
        return None
    return f"not a read-only os flag combined with |: {ast.unparse(node)}"


def _is_platform_test(node: ast.expr) -> bool:
    """Return True for a comparison of `sys.platform` with a string."""
    return (
        isinstance(node, ast.Compare)
        and ast.unparse(node.left) == "sys.platform"
        and all(isinstance(c, ast.Constant) for c in node.comparators)
    )


def _foreign_bindings(tree: ast.AST, name: str) -> list[str]:
    """Return every binding of `name` that is not a Name store or a read.

    Parameters, import aliases, except/match captures, def and class names,
    global and nonlocal declarations, attribute stores (`module.NAME = ...`),
    and the name as a string (`setattr(module, "NAME", ...)`) all change or
    shadow the constant without an `ast.Name` store.
    """
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.arg == name:
            found.append("parameter")
        elif isinstance(node, ast.alias) and name in (node.asname, node.name):
            found.append("import alias")
        elif isinstance(node, ast.ExceptHandler) and node.name == name:
            found.append("except-as")
        elif isinstance(node, ast.MatchAs | ast.MatchStar) and node.name == name:
            found.append("match capture")
        elif isinstance(node, ast.MatchMapping) and node.rest == name:
            found.append("match mapping rest")
        elif (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and node.name == name
        ):
            found.append("def or class name")
        elif isinstance(node, ast.Global | ast.Nonlocal) and name in node.names:
            found.append("global or nonlocal")
        elif isinstance(node, ast.Attribute) and node.attr == name:
            found.append("attribute access")
        elif isinstance(node, ast.keyword) and node.arg == name:
            found.append("keyword argument")
        elif isinstance(node, ast.Constant) and node.value == name:
            found.append("name as a string")
    return found


def namespace_routes(source: str) -> list[str]:
    """Return the routes to a module's globals found in `source`.

    Flags any attribute named `__globals__`, `__dict__`, `f_globals`,
    `f_locals`, `__setattr__` or `__delattr__`, any call of the builtin `vars`
    or `locals`, a `getattr`, `setattr` or `delattr` call with a
    literal "__globals__", "__dict__" or "f_globals" argument, and any use of
    `sys.modules` (attribute, subscript or `from sys import modules`).
    """
    found: list[str] = []
    tree = ast.parse(source)
    aliases = _import_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in NAMESPACE_ATTRIBUTES:
                found.append(node.attr)
            elif node.attr == "modules" and "sys" in {
                ast.unparse(node.value),
                _qualified(node.value, aliases),
            }:
                found.append("sys.modules")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"vars", "locals"}:
                found.append(node.func.id)
            elif node.func.id in {"getattr", "setattr", "delattr"}:
                found.extend(
                    f"{node.func.id} {arg.value}"
                    for arg in [*node.args, *(k.value for k in node.keywords)]
                    if isinstance(arg, ast.Constant)
                    and arg.value in NAMESPACE_ATTRIBUTES
                )
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            found.extend("sys.modules" for a in node.names if a.name == "modules")
    return found


NAMESPACE_ATTRIBUTES = frozenset(
    {"__globals__", "__dict__", "f_globals", "f_locals", "__setattr__", "__delattr__"}
)


def _imported_names(tree: ast.AST) -> set[str]:
    """Return every name bound by an import or from-import, in any scope."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(a.asname or a.name for a in node.names if a.name != "*")
    return names


def module_attribute_changes(source: str) -> list[int]:
    """Return the lines that store to or delete an attribute of an imported name.

    `os.X = ...`, `os.X |= ...`, `del os.X`, `os.path.X = ...`, and the same as
    a for, with or tuple target. Any Attribute whose context is Store or Del and
    whose chain of attributes starts at a name bound by an import is flagged.
    """
    tree = ast.parse(source)
    imported = _imported_names(tree)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in imported:
                lines.add(node.lineno)
    return sorted(lines)


def _binding_kind(node: ast.AST, names: frozenset[str]) -> str | None:
    """Return how `node` binds or declares one of `names`, or None."""
    if isinstance(node, ast.arg) and node.arg in names:
        return "parameter"
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and (
        node.name in names
    ):
        return "except name or match capture"
    if isinstance(node, ast.MatchMapping) and node.rest in names:
        return "match mapping rest"
    if isinstance(
        node,
        ast.FunctionDef
        | ast.AsyncFunctionDef
        | ast.ClassDef
        | ast.TypeVar
        | ast.ParamSpec
        | ast.TypeVarTuple,
    ) and (node.name in names):
        return "def, class or type parameter name"
    if isinstance(node, ast.Global | ast.Nonlocal) and names & set(node.names):
        return "global or nonlocal"
    return None


def unapproved_bindings(source: str, names: frozenset[str] = frozenset({"os", "sys"})):
    """Return every binding of `names` except the top-level plain imports.

    Only a top-level `import os` / `import sys` (one name, no alias) is
    approved. Everything else that binds or declares the name is returned:
    imports and aliases anywhere else, assignments, for, with, walrus and
    comprehension targets, parameters, except names, match captures, def, class
    and type-parameter names, `del`, and global/nonlocal declarations.
    """
    tree = ast.parse(source)
    approved = {
        id(stmt)
        for stmt in tree.body
        if isinstance(stmt, ast.Import)
        and len(stmt.names) == 1
        and stmt.names[0].asname is None
        and stmt.names[0].name in names
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and id(node) not in approved:
            found.extend(
                f"import {a.name}"
                for a in node.names
                if (a.asname or a.name.split(".")[0]) in names
            )
        elif isinstance(node, ast.ImportFrom):
            found.extend(
                f"from import {a.name}"
                for a in node.names
                if (a.asname or a.name) in names
            )
        elif isinstance(node, ast.Name) and node.id in names:
            if not isinstance(node.ctx, ast.Load):
                found.append(f"name {type(node.ctx).__name__.lower()}")
        else:
            kind = _binding_kind(node, names)
            if kind:
                found.append(kind)
    return found


def read_flags_problems(source: str, name: str = "_READ_FLAGS") -> list[str]:
    """Return what is wrong with the definition of the constant `name`.

    Every binding of `name` must be a plain assignment of read-only flags at
    module level or directly inside `if sys.platform ...` branches. At least
    one definition must exist.
    """
    tree = ast.parse(source)
    problems: list[str] = []
    definitions = 0

    def visit(body: list[ast.stmt]) -> None:
        nonlocal definitions
        for statement in body:
            if isinstance(statement, ast.If):
                # Other branches are not entered: a binding inside one is
                # caught by the count of all bindings below.
                if _is_platform_test(statement.test):
                    visit(statement.body)
                    visit(statement.orelse)
                continue
            target, value = None, None
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                target, value = statement.targets[0], statement.value
            elif isinstance(statement, ast.AnnAssign):
                target, value = statement.target, statement.value
            if isinstance(target, ast.Name) and target.id == name:
                if value is None:
                    continue  # a bare annotation binds nothing
                definitions += 1
                if problem := _flag_expression_problem(value):
                    problems.append(problem)

    visit(tree.body)
    # Any binding of the name found by a full walk must be one that was visited.
    stores = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store)
    ]
    bare = sum(
        isinstance(n, ast.AnnAssign)
        and n.value is None
        and ast.unparse(n.target) == name
        for n in ast.walk(tree)
    )
    if len(stores) != definitions + bare:
        problems.append("the name is bound in a way that is not a plain assignment")
    problems.extend(
        f"bound or reached another way: {kind}"
        for kind in _foreign_bindings(tree, name)
        # `global NAME` is the one way a function may rebind it: flagged too.
    )
    if definitions == 0:
        problems.append("no definition")
    return problems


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
        assert not _foreign_bindings(tree, "_READ_FLAGS"), path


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


_NESTED_SCOPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.GeneratorExp,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
)


def _own_scope(node: ast.AST):
    """Yield the nodes below `node` that run in its own scope, in order.

    Nested defs, classes, lambdas, comprehensions and generator expressions are
    not entered: their bodies may run later, or never.
    """
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _NESTED_SCOPES):
            yield from _own_scope(child)


def write_handle_problems(
    source: str, saver: str = "save_png", opener: str = RUNLOG_OPEN_BINARY
) -> list[str]:
    """Why the one write in `source` may not go to the file `saver` creates.

    The write must sit in `saver`'s own scope, inside `with handle:`, where
    `handle` is bound exactly once in the module: by the create-only `opener`
    in `saver`. Any other binding of `handle` anywhere (a parameter, a match
    capture, an except name, `with ... as handle`, `del`, ...) is a problem.
    """
    tree = ast.parse(source)
    problems = []
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    save = next((f for f in functions if f.name == saver), None)
    if save is None:
        return [f"no {saver}"]
    all_writes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and ast.unparse(n) == RUNLOG_WRITE
    ]
    blocks = [
        n
        for n in _own_scope(save)
        if isinstance(n, ast.With)
        and len(n.items) == 1
        and ast.unparse(n.items[0]) == "handle"
    ]
    guarded = [
        n
        for block in blocks
        for n in _own_scope(block)
        if isinstance(n, ast.Call) and ast.unparse(n) == RUNLOG_WRITE
    ]
    if len(all_writes) != 1 or len(guarded) != 1:
        problems.append("the write is not the one inside `with handle:` in save_png")
    opens = [
        n
        for n in _own_scope(save)
        if isinstance(n, ast.Assign)
        and [ast.unparse(t) for t in n.targets] == ["handle"]
        and ast.unparse(n.value) == opener
    ]
    if unapproved_bindings(source, frozenset({"handle"})) != ["name store"] or (
        len(opens) != 1
    ):
        problems.append("handle is not bound only by the create-only open")
    return problems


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
