"""Static checks of a package's source: network, processes and files.

They check which files import network and process modules, and flag each use of
the names listed here that open or change a file, unless the package's table
allows the call. Reading by another name (`Path.read_text()`) is not flagged.
What a package talks to is said in its own tests.

The rules are the same for every package; what differs per package is a table,
one `Rules`: its folders, the modules it may import, the file calls it may
make. Each function below reads source text with ast and returns what breaks a
rule. A package's own test file holds its table and applies the checks:

    @pytest.mark.parametrize("path", RULES.sources(), ids=RULES.key)
    def test_the_source_keeps_the_rules(path):
        source = path.read_text(encoding="utf-8")
        assert source_problems(source, RULES, RULES.key(path)) == []

    def test_the_table_holds_nothing_spare():
        assert table_problems(RULES) == []

These two apply every check below; the optional entries of the table switch on
those that only some files need (`read_flags`, `plain_os_sys`, `write_handles`).
What they cannot see stays with the package, in tests of its own: the value of
a flags constant at run time (see below), and that the project declares no
dependencies. A package that wants a review of each new source file or allowed
call also pins those lists, as the table itself may grow.

Network and process rules: no network library anywhere (FORBIDDEN_MODULES),
`socket` and `subprocess` only in the files of `Rules.restricted_imports`, no
import by name, no process started through `os`. The last one knows `os` by that
name only, so an import that gives it another (`import os as x`) is a problem of
its own, used or not (`os_aliases`). Its other names `posix` and `nt` are in
NEVER_APPROVE, and `x = os` is flagged as a bare use of `os` (see below). A
process pool and the other names of PROCESS_NAMES start one through a module that
may be approved for something else; they are found through any import.

Rules for files (an allowlist, not a denylist): instead of listing what is
dangerous after the fact, `file_changes` flags every REFERENCE (a call, but
also `writer = open`, `opener=open`, `getattr(os, "replace")`) to a name that
can open or change a file, and every import of a module that is not in
`Rules.approved_imports`. What stays is allowed only through
`Rules.allowed_calls`. What is flagged:
  * the builtin `open`, and the names in FLAGGED_NAMES (`io.open`,
    `os.open`, `os.remove`, `os.replace`, `os.ftruncate`, ...), through any
    `import x as y` or `from x import y` alias (a name that stands for several
    things in one file, whatever the scope, is taken for each of them);
  * the `Path` and writer methods in PATH_METHODS, matched by name on any
    receiver (a false positive on an unrelated method is accepted and goes
    into `allowed_calls`), and `copy` when it is given an argument
    (`dict.copy()` passes, `path.copy(target)` does not);
  * any import (``import x``, ``from x import y``, any submodule) of a module
    that is not approved, stdlib or not; relative imports and the package's
    own modules (`Rules.is_own`) are fine;
  * a bare use of `os`, `io`, `builtins`, ... as a value (`x = os`,
    `f(os)`, `from os import *`), `__import__`, `eval`, `exec`, `globals`;
  * `getattr`/`setattr`/`delattr`/`__import__`/`import_module` calls with a
    string that names one of the above (or, for getattr, a name that is not
    a literal).

How to approve a module: add its full dotted name to `approved_imports` with a
reason that says why it cannot write a file except through the names flagged
here (FLAGGED_NAMES, PATH_METHODS). Approve only a module you have read about:
the writers in NEVER_APPROVE (shutil, tempfile, cProfile, pstats, wave, zipfile,
...) write files through ordinary-looking calls such as ``dump_stats(path)``
and must stay out. A submodule needs its own entry
(``xml.etree.ElementTree``); ``from x import y`` needs ``x``, and ``x.y`` as
well when ``y`` is a submodule. That is asked of the running Python, so a missing
approval of a submodule that only some versions have shows on those alone.

How to allow a call site: add an entry to `allowed_calls`, keyed by the path
relative to the source folder (`package/module.py`), holding the call exactly
as `ast.unparse` prints it (so quotes, spacing and argument order must match;
an alias, an extra argument or other flags no longer match). The entry exempts
only that call's function reference; its arguments are checked as usual. An
entry covers exactly one call site in exactly one file: a second identical
call is flagged.

`table_problems` does not judge what a call does. It accepts the few texts that
are safe as they stand: MAKE_FOLDER, CREATE_TEXT and CREATE_BINARY create and
never replace, DISCARD_OUTPUT opens the null device, and two more are safe with
an entry that has them checked (`Rules.read_flags`, `Rules.write_handles`). Any
other text needs a written reason in `Rules.explained_calls`, whatever it does:
`path.write_text(data)`, `io.FileIO(path, 'w')` and `os.fdopen(fd, 'w')` are
flagged like every call, and once explained nothing more is checked. Nor is what
`path` holds: `open` also takes the number of an open descriptor.

A read-only `os.open` may take its flags from a module constant; its
definition is checked by `read_flags_problems` (only READ_FLAG_NAMES, combined
with `|`, assigned directly or under a `sys.platform` branch). `Rules.read_flags`
names the file and its constant, and no other file of the same table may touch
that name. A sibling with a table of its own does not see it: that table lists
the name in `Rules.sibling_flags`, and then none of its files may touch it.
The value at run time cannot be read from the source, so a package with such a
constant adds:

    def test_the_read_flags_cannot_write_at_runtime():
        from package import module

        for name in WRITE_FLAG_NAMES:
            assert not module._READ_FLAGS & getattr(os, name, 0), name
        assert os.O_RDONLY == 0  # so no access-mode bit is set

WRITE_DATA says nothing about where its handle comes from. `Rules.write_handles`
names the function that must create the file and write to it
(`write_handle_problems`); any other call of that file needs a reason. In a file
without that entry WRITE_DATA itself needs one.

Routes to a module's globals (`__globals__`, `__dict__`, `f_globals`,
`f_locals`, the builtin `vars` and `locals`, `sys.modules`, any attribute named
`__setattr__` or `__delattr__`, and `getattr`/`setattr`/`delattr` called with
one of those names as a literal) are flagged (`namespace_routes`), because
they could rebind such a constant. So is a store, augmented store or delete
whose target is an attribute of an imported module name (`os.O_NONBLOCK = ...`,
`del os.x`, `sys.platform = ...`; `module_attribute_changes`). In the files of
`Rules.read_flags` and `Rules.plain_os_sys`, `os` and `sys` may be bound only by
the top-level `import os` and `import sys` (`unapproved_bindings`), and in a file
with an allowed call that names `os` or `open`, that name keeps its meaning too.

Scope: these checks are a review aid. They catch mistakes and the routes listed
here; they are not a defense against deliberate evasion, whether written out or
built at runtime. Known limits include routes through re-exported modules (for
example os.path.os or subprocess.os), reflection, and names or keys built at
runtime; review covers those. (`io._io.open` is caught: `open` is matched by
name.)

This module uses the standard library alone, so it can be copied as it is.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from dataclasses import KW_ONLY, dataclass, field, replace
from keyword import iskeyword
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping
    from pathlib import Path


@dataclass(frozen=True)
class Rules:
    """What the checks need to know about the package or packages they read.

    A file is named by its key: its path below `src`, with forward slashes
    (``package/module.py``), so that a file of one package cannot take the
    allowance of a file of the same name in another, or in a folder below it.
    """

    # The folder that holds the packages.
    src: Path
    # The packages to check: folders directly below `src`.
    packages: tuple[str, ...]
    # Every module they may import, their own aside: full name -> why it
    # cannot write a file except through names that are flagged anyway.
    approved_imports: Mapping[str, str]
    _: KW_ONLY
    # Key -> the permitted call sites, as `ast.unparse` prints them.
    allowed_calls: Mapping[str, frozenset[str]] = field(default_factory=dict)
    # Key -> exactly what `banned_imports(source, RESTRICTED_MODULES)` finds in
    # that file; every other file may import none of those modules.
    restricted_imports: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Key -> exactly what `namespace_routes` finds in that file.
    namespace_uses: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Key -> the constant that holds the read-only flags of that file's
    # `os.open(path, NAME)`. Its definition is checked, no other file may touch
    # the name, and the file is held to `plain_os_sys` as well.
    read_flags: Mapping[str, str] = field(default_factory=dict)
    # Flags constants of siblings: no file of this table may touch these names.
    sibling_flags: frozenset[str] = frozenset()
    # Keys of the files that may bind `os` and `sys` only by the plain imports.
    plain_os_sys: frozenset[str] = frozenset()
    # Key -> the function that creates the file and writes to it, and the
    # call that creates it (CREATE_TEXT or CREATE_BINARY).
    write_handles: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    # Key -> allowed call -> why it is harmless, for each call whose text is not
    # known to be safe.
    explained_calls: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    # Other top-level packages held to these rules by a check of their own;
    # importing them needs no approval.
    siblings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Refuse names that would make the checks read or refuse too little."""
        if isinstance(self.packages, str) or isinstance(self.siblings, str):
            msg = "packages and siblings are tuples of names, not one string"
            raise ValueError(msg)
        if not self.packages:
            msg = "a table needs at least one package to check"
            raise ValueError(msg)
        names = [*self.packages, *self.siblings]
        for name in names:
            if names.count(name) > 1:
                msg = f"{name} is named more than once in packages and siblings"
                raise ValueError(msg)
            if not name.isidentifier() or iskeyword(name):
                msg = f"{name!r} is not a plain top-level package name"
                raise ValueError(msg)
            # An own module needs no approval, so none may hide one of these.
            if name in _FOREIGN_NAMES or name in sys.stdlib_module_names:
                msg = f"{name} is a module that must not count as an own package"
                raise ValueError(msg)
        for key, calls in self.allowed_calls.items():
            for call in calls:
                try:
                    ast.parse(call)
                except SyntaxError as error:
                    msg = f"{key}: the allowed call {call!r} is not Python: {error}"
                    raise ValueError(msg) from error
        flags = list(self.read_flags.values())
        if len(set(flags)) < len(flags):
            msg = f"two files in read_flags have a constant of one name: {flags}"
            raise ValueError(msg)
        if both := self.sibling_flags & set(flags):
            msg = f"{sorted(both)} in read_flags are flags constants of siblings too"
            raise ValueError(msg)

    def sources(self) -> list[Path]:
        """Return every source file; a package without any is an error."""
        found: list[Path] = []
        for package in self.packages:
            files = list((self.src / package).rglob("*.py"))
            if not files:
                msg = f"no source found for {package} in {self.src}"
                raise ValueError(msg)
            found += files
        return sorted(found)

    def key(self, path: Path) -> str:
        """Return the key of `path`: its path below `src`."""
        return path.relative_to(self.src).as_posix()

    def path(self, key: str) -> Path:
        """Return the file that `key` names."""
        return self.src / key

    def is_own(self, module: str) -> bool:
        """Return True for a module of the packages or of their siblings."""
        return module.split(".")[0] in {*self.packages, *self.siblings}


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
        "venv",  # these five start a process of their own
        "ensurepip",
        "pydoc",
        "_posixsubprocess",
        "_winapi",
        "pickle",  # loading one runs code
    }
)
# Allowed only in the files of `Rules.restricted_imports`.
RESTRICTED_MODULES = frozenset({"socket", "_socket", "subprocess"})

DYNAMIC_IMPORTS = frozenset({"__import__", "import_module"})
# `os` functions that start a process or replace this one.
PROCESS_FUNCTIONS = frozenset({"system", "popen", "startfile", "fork", "forkpty"})
PROCESS_PREFIXES = ("exec", "spawn", "posix_spawn")
# What starts a process in modules that may be approved for the rest of them.
PROCESS_POOL = "ProcessPoolExecutor"
PROCESS_NAMES = frozenset(
    {
        f"concurrent.futures.{PROCESS_POOL}",
        "platform.architecture",  # these four run `file` or `uname`
        "platform.platform",
        "platform.processor",
        "platform.uname",
        "uuid.getnode",  # these three may run `ip`, `ifconfig` or the like
        "uuid.uuid1",
        "uuid.uuid6",
    }
)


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


def os_aliases(source: str) -> list[int]:
    """Return the lines of the imports that give `os` another name."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.alias)
        and node.name == "os"
        and node.asname not in {None, "os"}
    ]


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


def _starts_process(
    node: ast.Attribute | ast.ImportFrom, aliases: dict[str, set[str]]
) -> bool:
    if isinstance(node, ast.Attribute):
        return (
            isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and _is_process_function(node.attr)
        ) or bool(
            {node.attr, *_qualified(node, aliases)} & {PROCESS_POOL, *PROCESS_NAMES}
        )
    names = {alias.name for alias in node.names}
    if node.module == "os" and any(map(_is_process_function, names)):
        return True
    listed = {name for name in PROCESS_NAMES if name.startswith(f"{node.module}.")}
    return (
        PROCESS_POOL in names
        or bool({f"{node.module}.{name}" for name in names} & listed)
        or ("*" in names and bool(listed))
    )


def process_starters(source: str) -> list[int]:
    """Return the lines that use a function or class that starts a process."""
    tree = ast.parse(source)
    aliases = _import_aliases(tree)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute | ast.ImportFrom)
        and _starts_process(node, aliases)
    ]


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
# Names that no package or sibling may have, the standard library aside.
_FOREIGN_NAMES = FORBIDDEN_MODULES | RESTRICTED_MODULES | frozenset(NEVER_APPROVE)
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

# The calls that create without replacing, as `ast.unparse` prints them (it
# prints the literal 0o700 as 448), and the one write into such a new file.
# None is allowed anywhere until a table lists it.
MAKE_FOLDER = "os.mkdir(path, 448)"
CREATE_TEXT = "open(path, 'x', encoding='utf-8', newline='\\n')"
CREATE_BINARY = "open(path, 'xb')"
WRITE_DATA = "handle.write(data)"
# Opens the null device, which keeps nothing.
DISCARD_OUTPUT = "os.open(os.devnull, os.O_WRONLY)"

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

NAMESPACE_ATTRIBUTES = frozenset(
    {"__globals__", "__dict__", "f_globals", "f_locals", "__setattr__", "__delattr__"}
)


def _import_aliases(tree: ast.AST) -> dict[str, set[str]]:
    """Map every name an import binds to all that it may stand for in the file.

    Scopes are not told apart, so a name keeps the target of each import that
    binds it, and also itself: elsewhere it may be the builtin.
    """
    aliases: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:  # `import os.path` binds `os`
                name = alias.asname or alias.name.split(".", 1)[0]
                target = alias.name if alias.asname else name
                aliases.setdefault(name, {name}).add(target)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                name = alias.asname or alias.name
                aliases.setdefault(name, {name}).add(f"{node.module}.{alias.name}")
    return aliases


def _qualified(node: ast.AST, aliases: dict[str, set[str]]) -> set[str]:
    """Return the dotted names a name or attribute chain may stand for."""
    if isinstance(node, ast.Name):
        return aliases.get(node.id, {node.id})
    if isinstance(node, ast.Attribute):
        return {f"{base}.{node.attr}" for base in _qualified(node.value, aliases)}
    return set()


def _is_submodule(name: str) -> bool:
    """Return True when `name` (``pkg.x``) is a module.

    ``pkg`` may have an attribute of the same name as well (``unittest.main``).
    Asking imports ``pkg`` and all that it needs, so ask only when it is approved.
    """
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _is_no_module(name: str) -> bool:
    """Return True when `name` (``pkg.x``) is known to be no module, like a class.

    A name that is not found is not known: another Python version or system may
    have it as a module. Like `_is_submodule`, this imports ``pkg``. The name is
    then read from what ``pkg`` holds, not through its ``__getattr__``, which may
    import more.
    """
    if _is_submodule(name):
        return False
    package, _, member = name.rpartition(".")
    module = sys.modules.get(package)
    names = vars(module) if module else {}
    return member in names and not isinstance(names[member], ModuleType)


def _approval_problem(name: str, rules: Rules) -> str:
    """Return why the approval of `name` does not count, or an empty string."""
    if not rules.approved_imports[name].strip():
        return f"{name} is approved without a reason"
    if is_under(name, FORBIDDEN_MODULES | frozenset(NEVER_APPROVE)):
        return f"{name} must not be approved"
    if rules.is_own(name):
        return f"{name} is an own module and needs no approval"
    return ""


def _unapproved_module(name: str, rules: Rules) -> bool:
    return not rules.is_own(name) and (
        name not in rules.approved_imports or bool(_approval_problem(name, rules))
    )


def _flagged_import(node: ast.Import | ast.ImportFrom, rules: Rules) -> bool:
    if isinstance(node, ast.Import):
        return any(_unapproved_module(alias.name, rules) for alias in node.names)
    if node.level or not node.module:
        return False  # a relative import names the package's own modules
    module = node.module
    if _unapproved_module(module, rules):
        return True
    return any(
        f"{module}.{alias.name}" in FLAGGED_NAMES
        or (alias.name == "*" and module in FILE_ACCESS_MODULES)
        or (
            not rules.is_own(module)
            and _unapproved_module(f"{module}.{alias.name}", rules)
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


def _allowed_functions(tree: ast.AST, rules: Rules, filename: str) -> set[ast.AST]:
    """Return the function nodes of the calls allowed in the file `filename`."""
    calls = rules.allowed_calls.get(filename, frozenset())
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


def file_changes(source: str, rules: Rules, filename: str = "") -> list[int]:
    """Return the lines that can open, create-over, delete or change a file.

    Everything that is not reading or in `rules.allowed_calls` is flagged: see
    the module docstring. `filename` is the key that selects the allowed calls.
    """
    tree = ast.parse(source)
    aliases = _import_aliases(tree)
    parents = {
        child: parent
        for parent in ast.walk(tree)
        for child in ast.iter_child_nodes(parent)
    }
    exempt = _allowed_functions(tree, rules, filename)
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            if _flagged_import(node, rules):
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
            if qualified & FLAGGED_NAMES or is_method:
                lines.add(node.lineno)
            elif isinstance(node, ast.Name):
                parent = parents.get(node)
                is_base = isinstance(parent, ast.Attribute) and parent.value is node
                if node.id in DYNAMIC_NAMES or (
                    qualified & FILE_ACCESS_MODULES and not is_base
                ):
                    lines.add(node.lineno)
    return sorted(lines)


def allowed_call_counts(source: str, rules: Rules, filename: str) -> dict[str, int]:
    """Return how many call sites match each allowed call of `filename`."""
    calls = rules.allowed_calls.get(filename, frozenset())
    texts = [
        ast.unparse(n) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
    ]
    return {call: texts.count(call) for call in sorted(calls)}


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


def foreign_bindings(tree: ast.AST, name: str) -> list[str]:
    """Return every binding of `name` that is not a Name store or a read.

    Import aliases, `del`, attribute stores (`module.NAME = ...`), what
    `_binding_kind` names (parameters, captures, def, class and type parameter
    names, global and nonlocal declarations), and the name as a string
    (`setattr(module, "NAME", ...)`) all change or shadow the constant without
    an `ast.Name` store. So may any star import.
    """
    found: list[str] = []
    for node in ast.walk(tree):
        if kind := _binding_kind(node, frozenset({name})):
            found.append(kind)
        elif isinstance(node, ast.alias) and name in (node.asname, node.name):
            found.append("import alias")
        elif isinstance(node, ast.alias) and node.name == "*":
            found.append("star import")
        elif isinstance(node, ast.Name) and node.id == name:
            if isinstance(node.ctx, ast.Del):
                found.append("del")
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
    `f_locals`, `__setattr__` or `__delattr__`, any call of the builtin `vars`,
    `locals` or `globals`, a `getattr`, `setattr` or `delattr` call with a
    literal "__globals__", "__dict__" or "f_globals" argument, and any use of
    `sys.modules` (attribute, subscript or `from sys import modules`). A builtin
    is found by its name, through `builtins` and through an alias.
    """
    found: list[str] = []
    tree = ast.parse(source)
    aliases = _import_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in NAMESPACE_ATTRIBUTES:
                found.append(node.attr)
            elif node.attr == "modules" and "sys" in _qualified(node.value, aliases):
                found.append("sys.modules")
        elif isinstance(node, ast.Call):
            called = _qualified(node.func, aliases)
            builtin = {name.removeprefix("builtins.") for name in called}
            found.extend(sorted(builtin & {"vars", "locals", "globals"}))
            for name in sorted(builtin & {"getattr", "setattr", "delattr"}):
                found.extend(
                    f"{name} {arg.value}"
                    for arg in [*node.args, *(k.value for k in node.keywords)]
                    if isinstance(arg, ast.Constant)
                    and arg.value in NAMESPACE_ATTRIBUTES
                )
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            found.extend("sys.modules" for a in node.names if a.name == "modules")
    return found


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


def unapproved_bindings(
    source: str, names: frozenset[str] = frozenset({"os", "sys"})
) -> list[str]:
    """Return every binding of `names` except the top-level plain imports.

    Only a top-level `import os` / `import sys` (one name, no alias) is
    approved. Everything else that binds or declares the name is returned:
    imports and aliases anywhere else, assignments, for, with, walrus and
    comprehension targets, parameters, except names, match captures, def, class
    and type-parameter names, `del`, and global/nonlocal declarations. A star
    import is returned whatever the names are, as it may bind any of them.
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
                if a.name == "*" or (a.asname or a.name) in names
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
        for kind in foreign_bindings(tree, name)
        # `global NAME` is the one way a function may rebind it: flagged too.
    )
    if definitions == 0:
        problems.append("no definition")
    return problems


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


def _own_scope(node: ast.AST) -> Iterator[ast.AST]:
    """Yield the nodes below `node` that run in its own scope, in order.

    Nested defs, classes, lambdas, comprehensions and generator expressions are
    not entered: their bodies may run later, or never.
    """
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _NESTED_SCOPES):
            yield from _own_scope(child)


def write_handle_problems(source: str, saver: str, opener: str) -> list[str]:
    """Why the one write in `source` may not go to the file `saver` creates.

    The write must sit in `saver`'s own scope, inside `with handle:`, where
    `handle` is bound exactly once in the module: by the create-only `opener`
    in `saver`, before that `with`. Any other binding of `handle` anywhere (a
    parameter, a match capture, an except name, `with ... as handle`, `del`, ...)
    is a problem.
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
        if isinstance(n, ast.Call) and ast.unparse(n) == WRITE_DATA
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
        if isinstance(n, ast.Call) and ast.unparse(n) == WRITE_DATA
    ]
    if len(all_writes) != 1 or len(guarded) != 1:
        problems.append(f"the write is not the one inside `with handle:` in {saver}")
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
    elif any(block.lineno <= opens[0].lineno for block in blocks):
        problems.append("`with handle:` comes before the create-only open")
    return problems


def _flags_problems(source: str, rules: Rules, filename: str) -> list[str]:
    """Return what `source` does to the flags constants that `rules` names."""
    problems = []
    own = rules.read_flags.get(filename)
    if own is not None:
        problems += [f"{own}: {text}" for text in read_flags_problems(source, own)]
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    problems.extend(
        f"touches {name}, the flags constant of another file"
        for name in sorted({*rules.read_flags.values(), *rules.sibling_flags} - {own})
        if name in names or foreign_bindings(tree, name)
    )
    return problems


def source_problems(source: str, rules: Rules, filename: str) -> list[str]:
    """Return every rule that `source` breaks as the file with key `filename`."""
    problems = []
    if found := banned_imports(source, FORBIDDEN_MODULES):
        problems.append(f"imports forbidden modules: {found}")
    found = banned_imports(source, RESTRICTED_MODULES)
    expected = list(rules.restricted_imports.get(filename, ()))
    if found != expected:
        problems.append(f"imports {found} of socket and subprocess, not {expected}")
    if lines := dynamic_imports(source):
        problems.append(f"imports by name at lines {lines}")
    if lines := process_starters(source):
        problems.append(
            f"starts a process through os or another module at lines {lines}"
        )
    if lines := os_aliases(source):
        problems.append(f"gives os another name at lines {lines}")
    if lines := file_changes(source, rules, filename):
        problems.append(f"can open or change files at lines {lines}")
    routes = namespace_routes(source)
    expected = list(rules.namespace_uses.get(filename, ()))
    if routes != expected:
        problems.append(f"reaches module globals by {routes}, not {expected}")
    if lines := module_attribute_changes(source):
        problems.append(f"changes attributes of modules at lines {lines}")
    problems += _flags_problems(source, rules, filename)
    trees = [ast.parse(c) for c in rules.allowed_calls.get(filename, ())]
    called = {n.id for t in trees for n in ast.walk(t) if isinstance(n, ast.Name)}
    names = called & {"os", "open"}
    if filename in rules.plain_os_sys or filename in rules.read_flags:
        names |= {"os", "sys"}
    if names:
        problems += [
            f"binds one of {sorted(names)}: {kind}"
            for kind in unapproved_bindings(source, frozenset(names))
        ]
    if filename in rules.write_handles:
        problems += write_handle_problems(source, *rules.write_handles[filename])
    return problems


def _entry_problems(rules: Rules, key: str) -> list[str]:
    """Return what the allowed calls of `key` lack, by their text alone."""
    calls = rules.allowed_calls.get(key, frozenset())
    reasons = rules.explained_calls.get(key, {})
    flags = rules.read_flags.get(key)
    safe = {MAKE_FOLDER, CREATE_TEXT, CREATE_BINARY, DISCARD_OUTPUT}
    problems = []
    if flags is not None:
        flags_open = f"os.open(path, {flags})"
        safe.add(flags_open)
        if flags_open not in calls:
            problems.append(f"{key}: read_flags needs the allowed call {flags_open}")
    if key in rules.write_handles:
        opener = rules.write_handles[key][1]
        safe = {opener, WRITE_DATA}
        if opener not in {CREATE_TEXT, CREATE_BINARY}:
            problems.append(f"{key}: the opener {opener} may replace a file")
        if not safe <= calls:
            problems.append(f"{key}: write_handles needs {sorted(safe - calls)}")
    problems += [
        f"{key}: {call!r} needs a reason in explained_calls"
        for call in sorted(calls - safe)
        if not reasons.get(call, "").strip()
    ]
    problems += [
        f"{key}: the explained {call!r} is not allowed, or safe without a reason"
        for call in sorted(set(reasons) - (calls - safe))
    ]
    return problems


def _call_problems(rules: Rules, key: str, source: str) -> list[str]:
    """Return what is wrong with the allowed calls of the file `key`."""
    problems = []
    calls = rules.allowed_calls.get(key, frozenset())
    for call, count in allowed_call_counts(source, rules, key).items():
        if count != 1:
            problems.append(f"{key}: {call!r} has {count} call sites, not one")
        without = replace(rules, allowed_calls={key: calls - {call}})
        if not file_changes(source, without, key):
            problems.append(f"{key}: {call!r} needs no entry")
    return problems


def _approval_problems(rules: Rules, sources: Iterable[str]) -> list[str]:
    """Return what is wrong with the approved imports."""
    named: set[str] = set()
    members: set[str] = set()
    for node in (node for source in sources for node in ast.walk(ast.parse(source))):
        if isinstance(node, ast.Import):
            named.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            named.add(node.module)
            members.update(f"{node.module}.{alias.name}" for alias in node.names)
    checked = {name: _approval_problem(name, rules) for name in rules.approved_imports}
    problems = [problem for problem in checked.values() if problem]
    # `from a import b` needs an approval of `a.b` only if that is a module.
    # Asking imports `a`, so only an approved `a` without a problem is asked.
    sound = {name for name, problem in checked.items() if not problem}
    for name in sorted(sound - named):
        askable = name in members and name.rpartition(".")[0] in sound
        if name not in members or (askable and _is_no_module(name)):
            problems.append(f"{name} is approved but not imported as a module")
    return problems


def table_problems(rules: Rules) -> list[str]:
    """Return what is wrong with the table itself, read against the sources.

    Each key must name a source file. Each allowed call must have exactly one
    call site and be flagged without its entry, and have a text that is safe or
    a reason in `explained_calls`. Each approved import must have a
    reason, be used, and be no own module and none of NEVER_APPROVE or
    FORBIDDEN_MODULES.
    """
    texts = {rules.key(p): p.read_text(encoding="utf-8") for p in rules.sources()}
    keys = {
        *rules.allowed_calls,
        *rules.restricted_imports,
        *rules.namespace_uses,
        *rules.read_flags,
        *rules.plain_os_sys,
        *rules.write_handles,
        *rules.explained_calls,
    }
    problems = [f"{key} names no source file" for key in sorted(keys - set(texts))]
    for key, source in texts.items():
        problems += _call_problems(rules, key, source)
        problems += _entry_problems(rules, key)
    return problems + _approval_problems(rules, texts.values())
