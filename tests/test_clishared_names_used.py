"""Every name of `uiprobe._clishared` that stateset, uidrive and uicrawl use
is on its promised list.

`uiprobe._clishared` holds the command-line parts that every program of the
family shares. It stays in uiprobe; stateset, uidrive and uicrawl import it.
The names they rely on are listed in tests/test_clishared_promised_names.py
(`PROMISED`), which checks that each one exists. This test reads the source
of the three packages and their tests with ast (tests/names_reader.py, with
``uiprobe._clishared`` as its target), and checks that each name of the
module they use is on that list, and each one their source uses is on its
list of the source's names (`SOURCE`). Only the module counts: ``uiprobe``
is followed to reach it, and a use of ``uiprobe.device`` or ``uiprobe.cli``
is not a use of it.

The tests of the three packages are those whose imports reach stateset,
uidrive or uicrawl, directly or through the tests' own modules, and those
under a conftest.py whose imports do (its fixtures hand them the devices of
those packages). Imports by a string count, as in
``importlib.import_module(f"{program}.cli")``: their strings are worked out
from literals, and one that is not counts as reaching the three unless it
surely starts with another package. A test outside them that uses the module is named in
`OUT_OF_SCOPE`, with the reason; a test named there is left out even when
its imports reach those packages (tests/test_cli.py, uiprobe's own command
line). The list is exactly the tests left out that use the module. The reader
fails closed: a use of the module (or of the uiprobe package that leads to
it) that it cannot follow is an escape, and the escapes of the files checked
must be exactly those in `ESCAPES`.
"""

from __future__ import annotations

import ast
import functools
import re
from typing import TYPE_CHECKING

from tests import names_reader
from tests.names_reader import ROOT, SRC, Escapes, Uses, escapes, names
from tests.test_clishared_promised_names import PROMISED, SOURCE
from uiprobe import _clishared

if TYPE_CHECKING:
    from pathlib import Path

CLISHARED = names_reader.target("uiprobe._clishared")
# The packages that import uiprobe._clishared and will leave uiprobe.
USERS = ("stateset", "uicrawl", "uidrive")
TESTS = ROOT / "tests"

# The tests that use uiprobe._clishared (or hold an escape of it) and are not
# tests of stateset, uidrive or uicrawl, with the reason. They test uiprobe's
# own command line or uiprobe's own parts, and stay with uiprobe.
OUT_OF_SCOPE = {
    # It runs only uiprobe's commands (through tests.family, which imports
    # the other programs), and reads two uicrawl classes only as names for
    # the annotations of uiprobe's command line. Its cases that run commands
    # of the other programs, or a uicrawl Device, are in
    # tests/test_family_cli.py.
    "tests/test_cli.py": "uiprobe's own command line",
    # The others import only uiprobe.
    "tests/test_cli_find.py": "uiprobe's find command and its output streams",
    "tests/test_model.py": "the error object of uiprobe's model",
    "tests/device/core/test_arguments.py": "the names uiprobe exports",
    "tests/device/core/test_dump_timeouts.py": "uiprobe's dump",
    "tests/device/test_screenshot.py": "uiprobe's screenshot",
    # This check: the list it checks is uiprobe's promise.
    "tests/test_clishared_names_used.py": "the check of uiprobe's promise",
}


def _running_names() -> tuple[str, ...]:
    """What test_the_reporting_parts_take_the_name_and_keep_none reads from
    the module: its names that hold "running" (there are none)."""
    return tuple(
        sorted(
            f"uiprobe._clishared.{name}"
            for name in vars(_clishared)
            if "running" in name.lower()
        )
    )


def _version_of_each_program() -> tuple[str, ...]:
    """What test_version.PROGRAMS leads to: the ``__version__`` of the package
    of each program (patched by
    test_a_program_prints_the_version_of_its_own_package), where that package
    is uiprobe._clishared or inside it (none is)."""
    from tests.test_version import PROGRAMS

    return tuple(
        sorted(
            f"{package.__name__}.__version__"
            for package, _ in PROGRAMS.values()
            if CLISHARED.covers(package.__name__)
        )
    )


# Each place where uiprobe._clishared, or the uiprobe package that leads to
# it, escapes the reader in the files checked: (file, scope, line), with how
# many escapes it holds, the names of the module reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {
    # The module is given to vars(), to find the names that hold "running".
    (
        "tests/test_program_names.py",
        "test_the_reporting_parts_take_the_name_and_keep_none",
        113,
    ): (1, (), _running_names),
    # The uiprobe package is kept in a tuple inside a dict of the programs.
    ("tests/test_version.py", "<module>", 53): (1, (), _version_of_each_program),
}


def all_tests() -> list[Path]:
    """Every test outside tests/adbwire."""
    return [p for p in TESTS.rglob("*.py") if not p.is_relative_to(TESTS / "adbwire")]


def users_files() -> list[Path]:
    """The source of the three packages and every test outside tests/adbwire
    (read together, so that names resolve across them)."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    missing = [p for p in USERS if not any(f.is_relative_to(SRC / p) for f in files)]
    assert not missing, f"no source found for {missing}"
    return files + all_tests()


def in_scope(imports: dict[tuple[str, str], set[str]], left_out: set[str]) -> set[str]:
    """The test modules of stateset, uidrive and uicrawl, from what each
    test module imports (keyed by its module and package, as
    `names_reader.imports_of` gives it): those whose imports reach one of the
    three, directly or through other test modules (not through those
    `left_out`), or that sit under a conftest.py whose imports do. An import
    by a string that is not worked out counts as reaching them, unless the
    package it starts with is known and another. Paths play no part, so tests
    may move between folders."""
    reaching = {
        module
        for (module, _), names in imports.items()
        if any(_reaches(name) for name in names)
    } - left_out
    while True:
        more = {
            module
            for (module, _), names in imports.items()
            if module not in left_out and names & reaching
        }
        if more <= reaching:
            break
        reaching |= more
    found = set()
    for module, package in imports:
        parts = package.split(".")
        conftests = {
            ".".join([*parts[:end], "conftest"]) for end in range(1, len(parts) + 1)
        }
        if module not in left_out and ({module} | conftests) & reaching:
            found.add(module)
    return found


def _reaches(name: str) -> bool:
    """Whether an imported name is, or may be, one of the three packages."""
    known = name.split(names_reader.UNKNOWN)[0]
    top = known.split(".")[0]
    if names_reader.UNKNOWN not in name:
        return top in USERS
    # A module of the tests may lead to them too.
    return "." not in known or top in {*USERS, "tests"}


def scope() -> set[str]:
    """The tests of stateset, uidrive and uicrawl (paths as in reports)."""
    paths = {names_reader.module_of(path): path for path in all_tests()}
    imports = names_reader.module_imports(list(paths.values()))
    left_out = {
        module
        for (module, _), path in paths.items()
        if path.relative_to(ROOT).as_posix() in OUT_OF_SCOPE
    }
    modules = in_scope(imports, left_out)
    return {
        path.relative_to(ROOT).as_posix()
        for (module, _), path in paths.items()
        if module in modules
    }


@functools.cache
def scanned_uses() -> tuple[Uses, set[str]]:
    """The uses of all files read, and the files whose uses are checked: the
    source of the three packages and their tests (read once; not changed by
    the tests)."""
    uses = names_reader.names_used(CLISHARED, users_files())
    source = {
        path.relative_to(ROOT).as_posix()
        for package in USERS
        for path in (SRC / package).rglob("*.py")
    }
    return uses, source | scope()


def test_every_clishared_name_used_is_promised() -> None:
    uses, checked = scanned_uses()
    missing, in_source = names_reader.not_promised(uses.only(checked), PROMISED, SOURCE)
    assert missing == {}
    # A name the three packages' source uses is on the list of the source's
    # names.
    assert in_source == {}


def test_the_escapes_are_exactly_the_listed_ones() -> None:
    uses, checked = scanned_uses()
    found = uses.only(checked).escapes
    assert names_reader.wrong_escapes(found, ESCAPES, PROMISED) == {}


def test_the_tests_left_out_are_exactly_those_named() -> None:
    uses, checked = scanned_uses()
    assert sorted(uses.files() - checked) == sorted(OUT_OF_SCOPE)


def test_the_scope_follows_imports_helpers_and_conftests() -> None:
    imports = {
        ("tests.test_drive", "tests"): {"uidrive", "uidrive.cli"},
        ("tests.gestures.helpers", "tests.gestures"): {"uidrive.Device"},
        ("tests.gestures.test_swipe", "tests.gestures"): {"tests.gestures.helpers"},
        ("tests.launch.conftest", "tests.launch"): {"stateset.Device"},
        ("tests.launch.test_stop", "tests.launch"): {"uiprobe._clishared"},
        ("tests.test_find", "tests"): {"uiprobe", "uiprobe._clishared"},
        ("tests.test_cli", "tests"): {"uicrawl.Device", "uiprobe._clishared"},
        ("tests.test_brief", "tests"): {"tests.test_cli", "tests.test_cli.invoke"},
        ("tests.conftest", "tests"): {"adbwire"},
    }
    assert in_scope(imports, {"tests.test_cli"}) == {
        # Imports uidrive itself.
        "tests.test_drive",
        # Reach uidrive through a helper.
        "tests.gestures.helpers",
        "tests.gestures.test_swipe",
        # Gets a stateset Device from the conftest.py of its folder.
        "tests.launch.conftest",
        "tests.launch.test_stop",
    }
    # Out: a test of uiprobe alone (test_find), the test named (test_cli), and
    # a test that reaches uicrawl only through it (test_brief). Without the
    # name, those two are in.
    assert "tests.test_cli" in in_scope(imports, set())
    assert "tests.test_brief" in in_scope(imports, set())


# An import statement of one of the three packages, found as plain text.
_IMPORT_LINE = re.compile(
    r"^\s*(?:import|from)\s+(?:stateset|uidrive|uicrawl)(?:[.\s]|$)", re.MULTILINE
)


def test_the_scope_holds_every_test_that_imports_the_three() -> None:
    found = scope()
    direct = {
        path.relative_to(ROOT).as_posix()
        for path in all_tests()
        if _IMPORT_LINE.search(path.read_text(encoding="utf-8"))
    }
    assert len(direct) > 100
    assert direct - set(OUT_OF_SCOPE) <= found
    assert not found & set(OUT_OF_SCOPE)
    assert not {path for path in found if path.startswith("tests/adbwire/")}


def test_the_scope_follows_imports_by_a_string() -> None:
    imports = {
        ("tests.test_codes", "tests"): {"importlib", "uiprobe.cli", "uidrive.cli"},
        ("tests.test_hints", "tests"): {"importlib", "uiprobe.cli"},
        ("tests.test_other", "tests"): {"os.*"},
        ("tests.test_unknown", "tests"): {"*"},
        ("tests.test_ours", "tests"): {"tests.*"},
        ("tests.test_guards", "tests"): {"uicrawl.guards.*"},
    }
    assert in_scope(imports, set()) == {
        "tests.test_codes",
        "tests.test_unknown",
        "tests.test_ours",
        "tests.test_guards",
    }


def imported(source: str) -> set[str]:
    """What one piece of test source imports (module ``tests.probe``)."""
    file = names_reader.File("<test>", "tests.probe", "tests", ast.parse(source))
    return names_reader.imports_of([file])["tests.probe", "tests"]


def test_an_import_of_a_literal_is_seen() -> None:
    assert "uidrive.cli" in imported("""\
import importlib
importlib.import_module("uidrive.cli")
""")


def test_an_import_by_a_loop_over_a_literal_tuple_is_seen() -> None:
    # The form of tests/test_type_hints.py.
    assert {"uiprobe", "stateset.cli"} <= imported("""\
import importlib
PACKAGES = ("uiprobe", "stateset.cli")
def public():
    for package in PACKAGES:
        module = importlib.import_module(package)
""")


def test_an_import_by_a_parametrized_f_string_is_seen() -> None:
    # The form of tests/test_exit_codes.py.
    assert {"uiprobe.cli", "uicrawl.cli"} <= imported("""\
import importlib
PROGRAMS = ("uiprobe", "uicrawl")
@pytest.mark.parametrize("program", PROGRAMS)
def test(program):
    importlib.import_module(f"{program}.cli")
""")


def test_an_import_by_a_string_not_worked_out_keeps_what_is_known() -> None:
    assert imported("""\
import importlib
def load(name, stem):
    importlib.import_module(name)
    importlib.import_module(f"uicrawl.guards.{stem}")
    __import__("." + name)
""") == {"importlib", "*", "uicrawl.guards.*"}


def read(source: str, **others: str) -> Uses:
    """Read the uiprobe._clishared uses of one piece of source (file
    ``<test>``, module ``probe``), with other modules given by name."""
    return names_reader.read(CLISHARED, source, **others)


def test_the_target_is_the_module_and_uiprobe_leads_to_it() -> None:
    assert CLISHARED.modules == {"uiprobe._clishared"}
    assert CLISHARED.outer == {"uiprobe"}
    assert names_reader.target("adbwire").outer == frozenset()


def test_only_the_module_counts_not_the_rest_of_uiprobe() -> None:
    uses = read("""\
import uiprobe
import uiprobe.device
import uiprobe._clishared
import uiprobe._clishared as shared
from uiprobe import _clishared, device, errors as uiprobe_errors
from uiprobe.device import Device
from uiprobe._clishared import _emit as emit
from uiprobe.cli import _run

uiprobe.device.Device
uiprobe.cli.commands._emit
uiprobe.__version__
device.listing
uiprobe_errors.UiprobeError
uiprobe._clishared._warn
shared._fail
_clishared.EXIT_CODES
getattr(uiprobe, "_clishared")._printable
getattr(uiprobe, "device").EXIT_CODES

def test(monkeypatch):
    monkeypatch.setattr(uiprobe._clishared, "_flush", None)
    monkeypatch.setattr(uiprobe, "_clishared", None)
    monkeypatch.setattr(uiprobe, "Device", None)
    monkeypatch.setattr("uiprobe._clishared._main", None)
    monkeypatch.setattr("uiprobe.cli._emit", None)
    monkeypatch.setattr("uiprobe.device.Device", None)
    assert not hasattr(uiprobe._clishared, "GONE")
""")
    assert names(uses) == {
        "uiprobe._clishared",
        "uiprobe._clishared.EXIT_CODES",
        "uiprobe._clishared._emit",
        "uiprobe._clishared._fail",
        "uiprobe._clishared._flush",
        "uiprobe._clishared._main",
        "uiprobe._clishared._printable",
        "uiprobe._clishared._warn",
    }
    assert escapes(uses) == {}


def test_uiprobe_itself_escapes_where_it_cannot_be_followed() -> None:
    uses = read("""\
import uiprobe
from uiprobe import *

def test(monkeypatch, name):
    getattr(uiprobe, name)
    monkeypatch.setattr(uiprobe, name, None)
    check(uiprobe)

PROGRAMS = {"uiprobe": (uiprobe, None)}
for package in (uiprobe,):
    package.__version__

class Holder:
    import uiprobe
""")
    assert escapes(uses) == {
        ("<module>", 2): 1,
        ("test", 5): 1,
        ("test", 6): 1,
        ("test", 7): 1,
        ("<module>", 9): 1,
        ("Holder", 14): 1,
    }
    assert names(uses) == set()


def test_a_module_held_by_another_scanned_module_is_followed() -> None:
    uses = read(
        """\
from helpers import shared, uiprobe
import helpers
shared._emit
helpers.shared._warn
uiprobe._clishared._fail
helpers.uiprobe.device
""",
        helpers="import uiprobe\nfrom uiprobe import _clishared as shared\n",
    )
    assert names(uses) == {
        "uiprobe._clishared",
        "uiprobe._clishared._emit",
        "uiprobe._clishared._fail",
        "uiprobe._clishared._warn",
    }
    assert escapes(uses) == {}


def test_a_literal_path_to_the_module_itself_uses_the_module() -> None:
    uses = read("""\
def test(monkeypatch):
    monkeypatch.setattr("uiprobe._clishared", None)
""")
    assert names(uses) == {"uiprobe._clishared"}
    assert escapes(uses) == {}


def test_an_f_string_path_over_a_literal_tuple_is_walked() -> None:
    # The form of tests/test_tree_html.py.
    uses = read("""\
def test(monkeypatch):
    for name in ("_report_failure", "_flush_streams"):
        monkeypatch.setattr(f"uiprobe._clishared.{name}", None)
""")
    assert names(uses) == {
        "uiprobe._clishared._report_failure",
        "uiprobe._clishared._flush_streams",
    }
    assert escapes(uses) == {}


def test_a_path_held_by_a_name_is_walked() -> None:
    uses = read("""\
PATH = "uiprobe._clishared._emit"
def test(monkeypatch, as_json):
    monkeypatch.setattr(PATH if as_json else "uiprobe._clishared._warn", None)
    monkeypatch.delattr("uiprobe._clishared." + "_fail")
""")
    assert names(uses) == {
        "uiprobe._clishared._emit",
        "uiprobe._clishared._warn",
        "uiprobe._clishared._fail",
    }
    assert escapes(uses) == {}


def test_a_path_not_worked_out_that_may_reach_the_module_escapes() -> None:
    uses = read("""\
def test(monkeypatch, name, where):
    monkeypatch.setattr(f"uiprobe._clishared.{name}", None)
    monkeypatch.setattr(f"uiprobe.{name}", None)
    monkeypatch.setattr(where, None)
    monkeypatch.delattr(f"{where}.{name}")
""")
    assert names(uses) == set()
    assert escapes(uses) == {
        ("test", 2): 1,
        ("test", 3): 1,
        ("test", 4): 1,
        ("test", 5): 1,
    }


def test_a_path_not_worked_out_inside_another_module_is_not_a_use() -> None:
    # json.decoder holds no module that leads to uiprobe._clishared.
    uses = read("""\
def test(monkeypatch, name):
    monkeypatch.setattr(f"json.decoder.{name}", None)
    monkeypatch.setattr(obj, name, None)
""")
    assert names(uses) == set()
    assert escapes(uses) == {}


def test_a_class_parametrize_binds_the_parameter_of_its_methods() -> None:
    uses = read("""\
import uiprobe

@pytest.mark.parametrize("package", (uiprobe,))
class TestCli:
    def test_reporting(self, package):
        assert package._clishared._report_failure

    class TestInner:
        def test_inner(self, package):
            package._clishared._emit
""")
    assert names(uses) == {
        "uiprobe._clishared",
        "uiprobe._clishared._report_failure",
        "uiprobe._clishared._emit",
    }
    assert escapes(uses) == {}


def test_a_parametrize_whose_parameters_are_not_bound_escapes() -> None:
    uses = read("""\
import uiprobe

pytestmark = pytest.mark.parametrize("package", (uiprobe,))

@pytest.mark.parametrize("package", (uiprobe,), indirect=True)
def test(package):
    pass
""")
    assert names(uses) == set()
    assert escapes(uses) == {("<module>", 3): 1, ("<module>", 5): 1}


def test_a_collection_that_is_changed_is_not_known() -> None:
    # The path is built from a list that grows after it is written down.
    uses = read("""\
import stateset.cli

def test_patches(monkeypatch):
    names = ["_emit"]
    names.append("_flush_streams")
    for name in names:
        monkeypatch.setattr(f"uiprobe._clishared.{name}", None)
""")
    assert names(uses) == set()
    assert escapes(uses) == {("test_patches", 7): 1}


def test_a_collection_changed_in_any_way_is_not_known() -> None:
    changes = (
        'names.extend(["_flush_streams"])',
        'names.insert(0, "_flush_streams")',
        'names += ["_flush_streams"]',
        'names[0] = "_flush_streams"',
        "del names[0]",
        "grow(names)",
        "other = names",
        "grow(*names)",
        "grow(items=names)",
    )
    for change in changes:
        uses = read(f"""\
def test_patches(monkeypatch):
    names = ["_emit"]
    {change}
    for name in names:
        monkeypatch.setattr(f"uiprobe._clishared.{{name}}", None)
""")
        assert names(uses) == set(), change
        assert escapes(uses) == {("test_patches", 5): 1}, change
    # A set and a dict (its keys) are not known either, once changed.
    for literal, change in (
        ("{'_emit'}", "names.add('_x')"),
        ("{'_emit': 1}", "names.update(x=1)"),
    ):
        uses = read(f"""\
def test_patches(monkeypatch):
    names = {literal}
    {change}
    for name in names:
        monkeypatch.setattr(f"uiprobe._clishared.{{name}}", None)
""")
        assert escapes(uses) == {("test_patches", 5): 1}, change


def test_a_collection_that_is_only_read_stays_known() -> None:
    uses = read("""\
def test_patches(monkeypatch):
    names = ["_emit"]
    for name in sorted(names):
        monkeypatch.setattr(f"uiprobe._clishared.{name}", None)
    assert len(names) == "".join(names).count("_")
""")
    assert names(uses) == {"uiprobe._clishared._emit"}
    assert escapes(uses) == {}


def test_a_collection_changed_in_an_inner_function_is_not_known() -> None:
    uses = read("""\
names = ["_emit"]

def add():
    names.append("_flush_streams")

def test_patches(monkeypatch):
    for name in names:
        monkeypatch.setattr(f"uiprobe._clishared.{name}", None)
""")
    assert escapes(uses) == {("test_patches", 8): 1}


def test_an_import_by_a_string_from_a_changed_collection_is_not_known() -> None:
    assert "*" in imported("""\
import importlib
programs = ["uiprobe"]
programs.append("stateset")
for name in programs:
    importlib.import_module(f"{name}.cli")
""")
    # Unchanged, the strings are known.
    assert imported("""\
import importlib
for name in ["uiprobe", "stateset"]:
    importlib.import_module(f"{name}.cli")
""") >= {"uiprobe.cli", "stateset.cli"}


def test_a_class_parametrize_taken_through_a_fixture_escapes() -> None:
    uses = read("""\
import pytest
import stateset.cli
import uiprobe

@pytest.fixture
def flush(package):
    return package._clishared._flush_streams

@pytest.mark.parametrize("package", (uiprobe,))
class TestCli:
    def test_reporting(self, flush):
        assert callable(flush)
""")
    assert names(uses) == set()
    assert escapes(uses) == {("<module>", 9): 1}


def test_a_function_parametrize_taken_through_a_fixture_escapes() -> None:
    uses = read("""\
import pytest
import uiprobe

@pytest.mark.parametrize("package", (uiprobe,))
def test_reporting(flush):
    assert callable(flush)
""")
    assert escapes(uses) == {("<module>", 4): 1}


def test_a_parametrize_taken_by_every_test_does_not_escape() -> None:
    uses = read("""\
import pytest
import uiprobe

@pytest.mark.parametrize("package", (uiprobe,))
class TestCli:
    def helper(self):
        pass

    def test_one(self, package):
        package._clishared._emit

    def test_two(self, package, flush):
        package._clishared._report_failure
""")
    assert names(uses) == {
        "uiprobe._clishared",
        "uiprobe._clishared._emit",
        "uiprobe._clishared._report_failure",
    }
    assert escapes(uses) == {}


def test_a_parametrize_of_values_that_are_no_module_does_not_escape() -> None:
    uses = read("""\
import pytest

@pytest.mark.parametrize("flag", (True, False))
class TestCli:
    def test_one(self, other):
        pass
""")
    assert escapes(uses) == {}


def test_the_exit_code_and_type_hint_tests_are_in_the_scope() -> None:
    # They load each program's command line by a string
    # (``importlib.import_module(f"{program}.cli")``), which reaches the three.
    found = scope()
    assert "tests/test_exit_codes.py" in found
    assert "tests/test_type_hints.py" in found
