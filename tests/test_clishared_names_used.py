"""The names of `uiprobe._clishared` that a program built on it needs are promised.

`uiprobe._clishared` holds the command-line parts that every program of the
family shares. It stays in uiprobe; stateset, uidrive and uicrawl import it from
their own repositories. The names they rely on are listed in
tests/test_clishared_promised_names.py (`PROMISED`), which checks that each one
exists. No source here uses the module for another program, so whether those tools
keep to the list cannot be seen here. What is left to check are the tests that stand
in for such a program (`STAND_INS`): they are read with ast (tests/names_reader.py,
with ``uiprobe._clishared`` as its target), and each name of the module that they use
has to be on the list. Only the module counts: ``uiprobe`` is followed to reach it,
and a use of ``uiprobe.device`` or ``uiprobe.cli`` is not a use of it.

The reader fails closed: a use of the module (or of the uiprobe package that leads
to it) that it cannot follow is an escape, and the escapes of the files checked
must be exactly those in `ESCAPES`. The rest of this file tests the reader with a
module inside a package as its target; tests/test_adbwire_names_used.py does so with
a whole package.
"""

from __future__ import annotations

from tests import names_reader
from tests.names_reader import ROOT, Escapes, Uses, escapes, names
from tests.test_clishared_promised_names import PROMISED
from uiprobe import _clishared

CLISHARED = names_reader.target("uiprobe._clishared")

# The tests that use the module as a program in another repository does, with what
# they use.
STAND_INS = {
    "tests/test_clishared_parts.py": "parts that only other repositories use",
    "tests/test_program_names.py": "a made-up program built on the shared parts",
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


# Each place where uiprobe._clishared, or the uiprobe package that leads to
# it, escapes the reader in the files checked: (file, scope, line), with how
# many escapes it holds, the names of the module reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {
    # The module is given to vars(), to find the names that hold "running".
    (
        "tests/test_program_names.py",
        "test_the_reporting_parts_take_the_name_and_keep_none",
        130,
    ): (1, (), _running_names),
}


def uses_of_the_stand_ins() -> Uses:
    return names_reader.names_used(CLISHARED, [ROOT / path for path in STAND_INS])


def test_every_name_that_a_stand_in_uses_is_promised() -> None:
    uses = uses_of_the_stand_ins()
    assert uses.files() == set(STAND_INS)
    assert len(uses.names) > 8
    assert sorted(set(uses.names) - PROMISED) == []


def test_the_escapes_are_exactly_the_listed_ones() -> None:
    found = uses_of_the_stand_ins().escapes
    assert names_reader.wrong_escapes(found, ESCAPES, PROMISED) == {}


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
import uidrive.cli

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


def test_a_class_parametrize_taken_through_a_fixture_escapes() -> None:
    uses = read("""\
import pytest
import uidrive.cli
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
