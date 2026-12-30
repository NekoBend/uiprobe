"""Every adbguest name the other packages use is on adbguest's promised list.

adbguest, a dependency, keeps the list of the names that the tools built on it
use. tests/adbguest/test_promised_names.py is a copy of it (`SOURCE` and
`TESTS`), and checks that each name exists in the adbguest that is installed.
This test reads the source of the packages here and every test outside
tests/adbguest and tests/adbwire with ast, and checks that each adbguest name
they use is on that list, and each one their source uses is on its list of the
source's names (`SOURCE`).

The reader (tests/names_reader.py, with adbguest as its target) fails closed:
a use of an adbguest module that it cannot follow is an escape, and the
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
from tests.adbguest.test_promised_names import SOURCE, TESTS
from tests.names_reader import ROOT, SRC, Escapes, Uses
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, in_uicrawl, is_gone

if TYPE_CHECKING:
    from pathlib import Path

PROMISED = frozenset({*SOURCE, *TESTS})
# The packages that may use adbguest. adbwire, the other dependency, is not one of
# them: it imports nothing of adbguest, so its tests are left out.
USERS = ("stateset", "uidrive", "uiprobe")
ADBGUEST = names_reader.target("adbguest")

# Each place where an adbguest module escapes the reader: (file, scope, line),
# with how many escapes it holds, the adbguest names reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {}


def read(source: str, **others: str) -> Uses:
    """Read the adbguest uses of one piece of source (file ``<test>``, module
    ``probe``), with other modules given by name."""
    return names_reader.read(ADBGUEST, source, **others)


def names_used(paths: list[Path]) -> Uses:
    """Each adbguest name the files use, with the files, and the escapes."""
    return names_reader.names_used(ADBGUEST, paths)


def users_files() -> list[Path]:
    """The source of the packages on adbguest and every test outside
    tests/adbguest and tests/adbwire."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    missing = [p for p in USERS if not any(f.is_relative_to(SRC / p) for f in files)]
    assert not missing, f"no source found for {missing}"
    tests = ROOT / "tests"
    files += [
        path
        for path in tests.rglob("*.py")
        if not path.is_relative_to(tests / "adbguest")
        and not path.is_relative_to(tests / "adbwire")
    ]
    return files


def old_names_paths() -> set[str]:
    """The adbguest paths that tests/test_old_names.py needs to resolve: the new
    names of its table, and the names of the tree before the split that it
    looks for at an adbguest module (in
    `test_every_public_name_of_the_base_still_has_a_place`)."""
    table = dict(OLD_NAMES)
    needed = {new for _, new in OLD_NAMES if new and new.split(".")[0] == "adbguest"}
    for module, names in BASE.items():
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        if in_uicrawl(module):  # not looked up: it may be installed beside uiprobe
            continue
        target = table.get(module) if is_gone(module) else module
        if target is None or target.split(".")[0] != "adbguest":
            continue
        needed |= {
            f"{target}.{name}" for name in names if f"{module}.{name}" not in table
        }
    return needed


def test_every_adbguest_name_used_is_promised() -> None:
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


ADBWIRE_TESTS = ROOT / "tests" / "adbwire"
# Any mention of adbguest as a word: an import, a string, a dotted path.
_MENTION = re.compile(r"\badbguest\b")


# The test modules of adbwire that import by a string that is not worked out
# at all, with the reason. A string cannot be shown not to be adbguest, so the
# plain-text check below stands for it.
UNKNOWN_IMPORTS = {
    # It imports each name of adbwire's own promised list, to check it exists.
    "tests.adbwire.test_promised_names": "the names of adbwire's own list",
}


def adbwire_tests() -> list[Path]:
    return sorted(ADBWIRE_TESTS.rglob("*.py"))


def imports_adbguest(imports: set[str]) -> list[str]:
    """What of `imports` (as `names_reader.imports_of` gives it) is adbguest, or
    may be: a string not worked out whose known start may begin it."""
    found = []
    for name in sorted(imports):
        known = name.split(names_reader.UNKNOWN)[0]
        if names_reader.UNKNOWN in name:
            if "adbguest".startswith(known) or known.startswith("adbguest"):
                found.append(name)
        elif name.split(".")[0] == "adbguest":
            found.append(name)
    return found


def adbguest_imports_of(source: str) -> list[str]:
    file = names_reader.File("<test>", "probe", "", ast.parse(source))
    return imports_adbguest(names_reader.imports_of([file])["probe", ""])


def test_the_check_sees_each_way_to_import_adbguest() -> None:
    for source in (
        "import adbguest",
        "from adbguest import clipjar",
        "def test():\n    from adbguest import clipjar\n",
        "import importlib\nimportlib.import_module('adbguest.clipjar')",
        "__import__('adbguest')",
        "import importlib\nimportlib.import_module(name)",
        "import importlib\nimportlib.import_module(f'adb{name}')",
    ):
        assert adbguest_imports_of(source), source
    for source in (
        "import adbwire",
        "import importlib\nimportlib.import_module('adbwire.cli')",
        "import importlib\nimportlib.import_module(f'adbwire.{name}')",
    ):
        assert adbguest_imports_of(source) == [], source
    assert _MENTION.search("monkeypatch.setattr('adbguest.clipjar.x', None)")
    assert not _MENTION.search("adbwire")
    uses = read(
        "def test(monkeypatch):\n    monkeypatch.setattr('adbguest.clipjar.x', 1)\n"
    )
    assert uses.names


def test_no_test_of_adbwire_uses_adbguest() -> None:
    # The copied tests of adbwire are left out of the check above, as adbwire
    # does not use adbguest. That holds only while none of them uses it.
    files = adbwire_tests()
    assert len(files) > 14
    # Every import: at module level, in a function, and by a string.
    imports = names_reader.module_imports(files)
    found = {
        module: imports_adbguest(names)
        for (module, _), names in imports.items()
        if imports_adbguest(names)
    }
    assert {m: n for m, n in found.items() if n != [names_reader.UNKNOWN]} == {}
    assert sorted(found) == sorted(UNKNOWN_IMPORTS)
    # Monkeypatch's dotted strings and attribute reads of an adbguest module.
    uses = names_used(files)
    assert uses.names == {}
    # The one place left is a path of a module that exists on Windows only
    # (``_winapi``), which cannot be walked elsewhere: no adbguest path.
    assert {(file, scope) for file, scope, _ in uses.escapes} <= {
        ("tests/adbwire/test_network_guard.py", "no_real_launch")
    }
    # A second check, independent of the reader: the text itself.
    mentions = {
        path.relative_to(ROOT).as_posix()
        for path in files
        if _MENTION.search(path.read_text(encoding="utf-8"))
    }
    assert mentions == set()
