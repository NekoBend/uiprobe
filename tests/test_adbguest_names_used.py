"""Every adbguest name the other packages use is on adbguest's promised list.

adbguest keeps the list of the names that the tools built on it use
(`SOURCE` and `TESTS` in tests/adbguest/test_promised_names.py) and checks that
each one exists. This test reads the source of the packages on adbguest and
every test outside tests/adbguest and tests/adbwire with ast, and checks that
each adbguest name they use is on that list, and each one their source uses is
on its list of the source's names (`SOURCE`).

The reader (tests/names_reader.py, with adbguest as its target) fails closed:
a use of an adbguest module that it cannot follow is an escape, and the
escapes must be exactly those in `ESCAPES`, which names what each one reaches
and works those names out again from the test's own data. The paths that
tests/test_old_names.py looks up from its tables are checked against the list
too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests import names_reader
from tests.adbguest.test_promised_names import SOURCE, TESTS
from tests.names_reader import ROOT, SRC, Escapes, Uses
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, is_gone

if TYPE_CHECKING:
    from pathlib import Path

PROMISED = frozenset({*SOURCE, *TESTS})
# The packages that may use adbguest. adbwire is not one of them: it sits below
# adbguest and imports nothing of it (tests/test_layers.py), so its source and
# its tests are left out.
USERS = ("stateset", "uicrawl", "uidrive", "uiprobe")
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
