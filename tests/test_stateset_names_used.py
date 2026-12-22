"""Every stateset name the other packages use is on stateset's promised list.

stateset keeps the list of the names that the tools built on it use
(`SOURCE` and `TESTS` in tests/stateset/test_promised_names.py) and checks that
each one exists. This test reads the source of the packages on stateset and
every test outside tests/stateset, tests/adbwire and tests/adbguest with ast,
and checks that each stateset name they use is on that list, and each one their
source uses is on its list of the source's names (`SOURCE`).

The reader (tests/names_reader.py, with stateset as its target) fails closed:
a use of a stateset module that it cannot follow is an escape, and the
escapes must be exactly those in `ESCAPES`, which names what each one reaches
and works those names out again from the test's own data. The paths that
tests/test_old_names.py looks up from its tables are checked against the list
too.
"""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING

from tests import names_reader
from tests.names_reader import ROOT, SRC, Escapes, Uses
from tests.stateset.test_promised_names import SOURCE, TESTS
from tests.test_layer_moves import APPS_RE_EXPORTS, LAUNCH_RE_EXPORTS
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, is_gone
from tests.test_version import PROGRAMS

if TYPE_CHECKING:
    from pathlib import Path

PROMISED = frozenset({*SOURCE, *TESTS})
# The packages that use stateset. adbwire and adbguest are not among them: they
# sit below stateset and import nothing of it (tests/test_layers.py), so their
# tests are left out.
USERS = ("uicrawl", "uidrive")
STATESET = names_reader.target("stateset")


def _apps_re_exports() -> tuple[str, ...]:
    """What test_apps_re_exports_the_screen_names reads from stateset.apps."""
    return tuple(sorted(f"stateset.apps.{name}" for name in APPS_RE_EXPORTS))


def _launch_re_exports() -> tuple[str, ...]:
    """What test_launch_re_exports_the_launcher_parsers reads from
    stateset.launch."""
    return tuple(sorted(f"stateset.launch.{name}" for name in LAUNCH_RE_EXPORTS))


def _stateset_of_the_programs() -> tuple[str, ...]:
    """What the tests of tests/test_version.py read from the stateset package
    held in PROGRAMS: its name, and the version that one of them patches."""
    return tuple(
        sorted(
            f"{package.__name__}.{attribute}"
            for package, _ in PROGRAMS.values()
            if package.__name__ == "stateset"
            for attribute in ("__name__", "__version__")
        )
    )


# Each place where a stateset module escapes the reader: (file, scope, line),
# with how many escapes it holds, the stateset names reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {
    # The names to read are those of a tuple of another scope.
    ("tests/test_layer_moves.py", "test_apps_re_exports_the_screen_names", 246): (
        1,
        (
            "stateset.apps.HOME_COMMAND",
            "stateset.apps.LAUNCHER_CATEGORY",
            "stateset.apps.MULTIPLE_DISPLAYS_WARNING",
            "stateset.apps.SCREENSHOT_TIMEOUT",
            "stateset.apps._png_error",
            "stateset.apps._stock_screenshot",
        ),
        _apps_re_exports,
    ),
    ("tests/test_layer_moves.py", "test_launch_re_exports_the_launcher_parsers", 253): (
        1,
        (
            "stateset.launch._CLASS_NAME",
            "stateset.launch._MAX_CLASS_NAME",
            "stateset.launch._RESOLVE_INFO",
            "stateset.launch._home_package",
            "stateset.launch._is_component",
            "stateset.launch._launcher_component",
        ),
        _launch_re_exports,
    ),
    # The stateset package is kept in a tuple inside a dict of the programs.
    ("tests/test_version.py", "<module>", 54): (
        1,
        ("stateset.__name__", "stateset.__version__"),
        _stateset_of_the_programs,
    ),
}


def read(source: str, **others: str) -> Uses:
    """Read the stateset uses of one piece of source (file ``<test>``, module
    ``probe``), with other modules given by name."""
    return names_reader.read(STATESET, source, **others)


def names_used(paths: list[Path]) -> Uses:
    """Each stateset name the files use, with the files, and the escapes."""
    return names_reader.names_used(STATESET, paths)


def users_files() -> list[Path]:
    """The source of the packages on stateset and every test outside
    tests/stateset, tests/adbwire and tests/adbguest."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    missing = [p for p in USERS if not any(f.is_relative_to(SRC / p) for f in files)]
    assert not missing, f"no source found for {missing}"
    tests = ROOT / "tests"
    left_out = [tests / name for name in ("stateset", "adbwire", "adbguest")]
    files += [
        path
        for path in tests.rglob("*.py")
        if not any(path.is_relative_to(folder) for folder in left_out)
    ]
    return files


def old_names_paths() -> set[str]:
    """The stateset paths that tests/test_old_names.py needs to resolve: the new
    names of its table, and the names of the tree before the split that it
    looks for at an stateset module (in
    `test_every_public_name_of_the_base_still_has_a_place`)."""
    table = dict(OLD_NAMES)
    needed = {new for _, new in OLD_NAMES if new and new.split(".")[0] == "stateset"}
    for module, names in BASE.items():
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        target = table.get(module) if is_gone(module) else module
        if target is None or target.split(".")[0] != "stateset":
            continue
        needed |= {
            f"{target}.{name}" for name in names if f"{module}.{name}" not in table
        }
    return needed


def test_every_stateset_name_used_is_promised() -> None:
    used = names_used(users_files()).names
    missing = {
        name: sorted(files) for name, files in used.items() if name not in PROMISED
    }
    assert missing == {}
    # A name the tools' source uses is on the list of the source's names.
    in_source = {
        name: sorted(files)
        for name, files in used.items()
        if name not in SOURCE and any(file.startswith("src/") for file in files)
    }
    assert in_source == {}


def test_the_escapes_are_exactly_the_listed_ones() -> None:
    escapes = names_used(users_files()).escapes
    listed = {place: count for place, (count, _, _) in ESCAPES.items()}
    assert dict(escapes) == listed
    for place, (_, reached, work_out) in ESCAPES.items():
        # The names reached there, worked out again, are exactly those listed.
        assert reached == work_out(), place
        assert set(reached) <= PROMISED, place


def test_the_paths_of_the_old_names_table_are_promised() -> None:
    paths = old_names_paths()
    assert len(paths) > 50
    assert sorted(paths - PROMISED) == []


# The tests of the packages below stateset.
LOWER_TESTS = (ROOT / "tests" / "adbwire", ROOT / "tests" / "adbguest")
# Any mention of stateset as a word: an import, a string, a dotted path.
_MENTION = re.compile(r"\bstateset\b")

# Their modules that import by a string that is not worked out at all, with the
# reason. A string cannot be shown not to be stateset, so each is listed here.
UNKNOWN_IMPORTS = {
    "tests.adbwire.test_promised_names": "the names of adbwire's own list",
    "tests.adbguest.test_promised_names": "the names of adbguest's own list",
    "tests.adbguest.test_imports": "names it expects to be blocked, and adbguest's own",
}

# Their files that hold the word, with what it is there. None of these is a use.
MENTIONS = {
    "tests/adbguest/test_imports.py": "a name it blocks, and its checker's examples",
    "tests/adbwire/test_pin_floor.py": "comments on a script stateset declares",
    "tests/adbwire/test_read_only_requests.py": "text on a script stateset declares",
}


def lower_tests() -> list[Path]:
    return sorted(path for folder in LOWER_TESTS for path in folder.rglob("*.py"))


def imports_stateset(imports: set[str]) -> list[str]:
    """What of `imports` (as `names_reader.imports_of` gives it) is stateset, or
    may be: a string not worked out whose known start may begin it."""
    found = []
    for name in sorted(imports):
        known = name.split(names_reader.UNKNOWN)[0]
        if names_reader.UNKNOWN in name:
            if "stateset".startswith(known) or known.startswith("stateset"):
                found.append(name)
        elif name.split(".")[0] == "stateset":
            found.append(name)
    return found


def stateset_imports_of(source: str) -> list[str]:
    file = names_reader.File("<test>", "probe", "", ast.parse(source))
    return imports_stateset(names_reader.imports_of([file])["probe", ""])


def test_the_check_sees_each_way_to_import_stateset() -> None:
    for source in (
        "import stateset",
        "from stateset import apps",
        "def test():\n    from stateset import apps\n",
        "import importlib\nimportlib.import_module('stateset.apps')",
        "__import__('stateset')",
        "import importlib\nimportlib.import_module(name)",
        "import importlib\nimportlib.import_module(f'sta{name}')",
    ):
        assert stateset_imports_of(source), source
    for source in (
        "import adbwire",
        "import importlib\nimportlib.import_module('adbwire.cli')",
        "import importlib\nimportlib.import_module(f'adbwire.{name}')",
    ):
        assert stateset_imports_of(source) == [], source
    assert _MENTION.search("monkeypatch.setattr('stateset.apps.x', None)")
    assert not _MENTION.search("adbwire")
    uses = read(
        "def test(monkeypatch):\n    monkeypatch.setattr('stateset.apps.x', 1)\n"
    )
    assert uses.names


def test_no_test_below_stateset_uses_it() -> None:
    # The tests of adbwire and adbguest are left out of the check
    # above, as those packages sit below stateset. That holds only while none of
    # them uses it.
    files = lower_tests()
    assert len(files) > 30
    for folder in LOWER_TESTS:
        assert any(path.is_relative_to(folder) for path in files), folder
    # Every import: at module level, in a function, and by a string.
    imports = names_reader.module_imports(files)
    found = {
        module: imports_stateset(names)
        for (module, _), names in imports.items()
        if imports_stateset(names)
    }
    assert {m: n for m, n in found.items() if n != [names_reader.UNKNOWN]} == {}
    assert sorted(found) == sorted(UNKNOWN_IMPORTS)
    # Monkeypatch's dotted strings and attribute reads of a stateset module.
    uses = names_used(files)
    assert uses.names == {}
    # The one place left is a path of a module that exists on Windows only
    # (``_winapi``), which cannot be walked elsewhere: no stateset path.
    assert {(file, scope) for file, scope, _ in uses.escapes} <= {
        ("tests/adbwire/test_network_guard.py", "no_real_launch")
    }
    # A second check, independent of the reader: the text itself.
    mentions = {
        path.relative_to(ROOT).as_posix()
        for path in files
        if _MENTION.search(path.read_text(encoding="utf-8"))
    }
    assert mentions == set(MENTIONS)
