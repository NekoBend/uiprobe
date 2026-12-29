"""Every adbwire name the other packages use is on adbwire's promised list.

adbwire, a dependency, keeps the list of the names that the tools built on it
use. tests/adbwire/test_promised_names.py is a copy of it (`PROMISED`), and
checks that each name exists in the adbwire that is installed. This test reads
the source of the four packages here and every test outside tests/adbwire with
ast, and checks that each adbwire name they use is on that list, and each one
their source uses is on its list of the source's names (`SOURCE`).

The reader (tests/names_reader.py, with adbwire as its target) fails closed:
a use of an adbwire module that it cannot follow is an escape, and the
escapes must be exactly those in `ESCAPES`, which names what each one
reaches and works those names out again from the test's own data. The paths
that tests/test_old_names.py looks up from its tables are checked against the
list too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import uiprobe.errors
from tests import names_reader
from tests.adbwire.test_promised_names import PROMISED, SOURCE
from tests.names_reader import ROOT, SRC, Escapes, Uses
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, in_uicrawl, is_gone
from tests.test_packages import ERRORS

if TYPE_CHECKING:
    from pathlib import Path

# The packages built on adbwire.
USERS = ("stateset", "uidrive", "uiprobe")
ADBWIRE = names_reader.target("adbwire")


def _errors_only_adbwire_has() -> tuple[str, ...]:
    """What test_each_package_offers_the_errors_of_its_api reads from
    adbwire.errors: each class of its table that uiprobe.errors does not
    hold."""
    return tuple(
        sorted(
            {
                f"adbwire.errors.{name}"
                for names in ERRORS.values()
                for name in names
                if not hasattr(uiprobe.errors, name)
            }
        )
    )


# Each place where an adbwire module escapes the reader: (file, scope, line),
# with how many escapes it holds, the adbwire names reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {
    # The home of an error class is uiprobe.errors, else adbwire.errors.
    (
        "tests/test_packages.py",
        "test_each_package_offers_the_errors_of_its_api",
        56,
    ): (1, ("adbwire.errors.InputFailedError",), _errors_only_adbwire_has),
}


def read(source: str, **others: str) -> Uses:
    """Read the adbwire uses of one piece of source (file ``<test>``, module
    ``probe``), with other modules given by name."""
    return names_reader.read(ADBWIRE, source, **others)


def names_used(paths: list[Path]) -> Uses:
    """Each adbwire name the files use, with the files, and the escapes."""
    return names_reader.names_used(ADBWIRE, paths)


def users_files() -> list[Path]:
    """The source of the packages on adbwire and every test outside tests/adbwire."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    missing = [p for p in USERS if not any(f.is_relative_to(SRC / p) for f in files)]
    assert not missing, f"no source found for {missing}"
    tests = ROOT / "tests"
    files += [
        path
        for path in tests.rglob("*.py")
        if not path.is_relative_to(tests / "adbwire")
    ]
    return files


def old_names_paths() -> set[str]:
    """The adbwire paths that tests/test_old_names.py needs to resolve: the new
    names of its table, and the names of the tree before the split that it
    looks for at an adbwire module (in
    `test_every_public_name_of_the_base_still_has_a_place`)."""
    table = dict(OLD_NAMES)
    needed = {new for _, new in OLD_NAMES if new and new.split(".")[0] == "adbwire"}
    for module, names in BASE.items():
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        if in_uicrawl(module):  # not looked up: it may be installed beside uiprobe
            continue
        target = table.get(module) if is_gone(module) else module
        if target is None or target.split(".")[0] != "adbwire":
            continue
        needed |= {
            f"{target}.{name}" for name in names if f"{module}.{name}" not in table
        }
    return needed


def test_every_adbwire_name_used_is_promised() -> None:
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
    assert len(paths) > 80
    assert sorted(paths - PROMISED) == []


names = names_reader.names
escapes = names_reader.escapes


def test_the_reader_sees_each_form() -> None:
    uses = read("""\
import adbwire
import adbwire.pin
import adbwire.errors as errors
from adbwire import adb as adb_module, select
from adbwire.pin import _PinMixin, _class_floor
from adbwire._json import dumps

adbwire.pin._FIXED_FLOOR
errors.AdbError
adb_module.DEFAULT_SERVER = None
select.IDENTITY_COMMAND.split
monkeypatch.setattr(adb_module, "START_RETRY_SECONDS", 0.1)
getattr(adbwire.state, "_DeviceState")
assert not hasattr(adbwire.errors, "NOT_A_PROMISE")
adbwire.__version__
monkeypatch.setattr("adbwire.failure.EXIT_MARKER", "x")
""")
    assert names(uses) == {
        "adbwire",
        "adbwire.__version__",
        "adbwire._json.dumps",
        "adbwire.adb",
        "adbwire.adb.DEFAULT_SERVER",
        "adbwire.adb.START_RETRY_SECONDS",
        "adbwire.errors",
        "adbwire.errors.AdbError",
        "adbwire.failure.EXIT_MARKER",
        "adbwire.pin",
        "adbwire.pin._FIXED_FLOOR",
        "adbwire.pin._PinMixin",
        "adbwire.pin._class_floor",
        "adbwire.select",
        "adbwire.select.IDENTITY_COMMAND",
        "adbwire.state",
        "adbwire.state._DeviceState",
    }
    assert escapes(uses) == {}


def test_each_function_has_its_own_bindings() -> None:
    uses = read("""\
def one():
    from adbwire import pin as m
    m.AdbError

def two():
    from adbwire import errors as m
    m.AdbError
""")
    assert {"adbwire.pin.AdbError", "adbwire.errors.AdbError"} <= names(uses)
    assert escapes(uses) == {}


def test_a_name_bound_twice_stands_for_both_modules() -> None:
    uses = read("""\
from adbwire import pin as m
m.SEND_STOPPED
from adbwire import errors as m
m.AdbError
""")
    assert {
        "adbwire.pin.SEND_STOPPED",
        "adbwire.pin.AdbError",
        "adbwire.errors.SEND_STOPPED",
        "adbwire.errors.AdbError",
    } <= names(uses)


def test_scopes_follow_python() -> None:
    uses = read("""\
from adbwire import pin

class Holder:
    pin = pin.DeviceInfo  # a class body sees the module's names
    def method(self):
        pin.FROM_THE_MODULE  # a method does not see the class's names

class Other:
    from adbwire import errors as pin  # a class-local module (an escape)
    def method(self):
        pin.NOT_FROM_THE_CLASS

def outer():
    from adbwire import state as near
    def inner():
        near.FROM_OUTER
    def rebound():
        nonlocal near
        near = pin
    return inner

def set_global():
    global far
    from adbwire import select as far

def read_global():
    far.FROM_GLOBAL

[pin.IN_COMPREHENSION for pin in range(3)]
""")
    assert {
        "adbwire.pin.DeviceInfo",
        "adbwire.pin.FROM_THE_MODULE",
        "adbwire.state.FROM_OUTER",
        "adbwire.pin.FROM_OUTER",
        "adbwire.select.FROM_GLOBAL",
    } <= names(uses)
    assert "adbwire.pin.NOT_FROM_THE_CLASS" in names(uses)
    assert "adbwire.errors.NOT_FROM_THE_CLASS" not in names(uses)
    assert not {n for n in names(uses) if n.endswith("IN_COMPREHENSION")}
    assert escapes(uses) == {("Other", 9): 1}


def test_keyword_forms_and_aliases_are_seen() -> None:
    uses = read("""\
from adbwire import pin

def test(monkeypatch):
    monkeypatch.setattr(pin, name="AdbError", value=None)
    monkeypatch.delattr(target=pin, name="REMOVED")
    subject = pin
    subject.THROUGH_ALIAS
    again = subject
    setattr(again, "SET", 1)
    (walrus := pin).IN_PLACE
    walrus.THROUGH_WALRUS
""")
    assert {
        "adbwire.pin.AdbError",
        "adbwire.pin.REMOVED",
        "adbwire.pin.THROUGH_ALIAS",
        "adbwire.pin.SET",
        "adbwire.pin.IN_PLACE",
        "adbwire.pin.THROUGH_WALRUS",
    } <= names(uses)
    assert escapes(uses) == {}


def test_a_module_reached_by_getattr_or_a_walrus_is_followed() -> None:
    uses = read("""\
import adbwire.pin
from adbwire import pin
getattr(adbwire, "pin").DeviceInfo
(p := pin).OTHER
p.AFTER
""")
    assert {
        "adbwire.pin",
        "adbwire.pin.DeviceInfo",
        "adbwire.pin.OTHER",
        "adbwire.pin.AFTER",
    } <= names(uses)
    assert escapes(uses) == {}


def test_type_parameters_are_read() -> None:
    uses = read("""\
from adbwire import pin

def f[T: pin.DeviceInfo](x: T) -> None:
    pass

class C[U: (pin.SEND_STOPPED, int)]:
    pass
""")
    assert {"adbwire.pin.DeviceInfo", "adbwire.pin.SEND_STOPPED"} <= names(uses)


def test_hasattr_uses_the_name_unless_under_assert_not() -> None:
    uses = read("""\
from adbwire import pin
assert hasattr(pin, "DeviceInfo")
if hasattr(pin, "MAYBE"):
    pass
assert not hasattr(pin, "GONE")
""")
    assert {"adbwire.pin.DeviceInfo", "adbwire.pin.MAYBE"} <= names(uses)
    assert "adbwire.pin.GONE" not in names(uses)


def test_a_use_that_cannot_be_followed_is_counted_where_it_is() -> None:
    uses = read("""\
import adbwire
from adbwire import pin, errors

def test(monkeypatch, name):
    monkeypatch.setattr(pin, name, None)
    getattr(errors, name)
    check(adbwire.state)
    name = "re"
    assert getattr(adbwire.packagename, name) is not None

MODULES = (pin,)
print(MODULES)
first, second = pin, errors

class Holder:
    from adbwire import select
    alias = pin

def give():
    return pin
""")
    assert escapes(uses) == {
        ("test", 5): 1,
        ("test", 6): 1,
        ("test", 7): 1,
        ("test", 9): 1,
        ("<module>", 12): 1,
        ("<module>", 13): 1,
        ("Holder", 16): 1,
        ("Holder", 17): 1,
        ("give", 20): 1,
    }


def test_a_star_import_from_adbwire_escapes() -> None:
    uses = read("""\
from adbwire.pin import *
DeviceInfo
""")
    assert escapes(uses) == {("<module>", 1): 1}


def test_a_dotted_path_is_walked_through_the_modules_it_names() -> None:
    uses = read("""\
def test(monkeypatch):
    monkeypatch.setattr("uiprobe.device.listing.select._getprop", None)
    monkeypatch.setattr("adbwire.failure.EXIT_MARKER", "x")
    monkeypatch.delattr("adbwire.pin.NOT_THERE_YET", raising=False)
    monkeypatch.setattr("time.sleep", None)
    monkeypatch.setattr("uiprobe.no_such_module.x", None)
""")
    assert names(uses) == {
        "adbwire.select._getprop",
        "adbwire.failure.EXIT_MARKER",
        "adbwire.pin.NOT_THERE_YET",
    }
    assert escapes(uses) == {("test", 6): 1}


def test_containers_of_modules_are_followed_where_they_are_iterated() -> None:
    uses = read("""\
import adbwire
from adbwire import pin, errors

PACKAGES = (adbwire, errors)

@pytest.mark.parametrize("package", PACKAGES, ids=lambda package: package.__name__)
def test(package):
    package.__version__

for module in [pin]:
    module.IN_A_LOOP
[m.IN_A_COMPREHENSION for m in (errors,)]
PACKAGES[0].BY_INDEX
""")
    assert {
        "adbwire.__name__",
        "adbwire.__version__",
        "adbwire.errors.__name__",
        "adbwire.errors.__version__",
        "adbwire.pin.IN_A_LOOP",
        "adbwire.errors.IN_A_COMPREHENSION",
        "adbwire.BY_INDEX",
        "adbwire.errors.BY_INDEX",
    } <= names(uses)
    assert escapes(uses) == {}


def test_a_module_held_by_another_scanned_module_is_followed() -> None:
    uses = read(
        """\
from helpers import device_pin
import helpers
device_pin.FROM_THE_NAME
helpers.device_pin.THROUGH_THE_MODULE
""",
        helpers="from adbwire import pin as device_pin\n",
    )
    assert {
        "adbwire.pin.FROM_THE_NAME",
        "adbwire.pin.THROUGH_THE_MODULE",
    } <= names(uses)
    assert escapes(uses) == {}
    star = read("from helpers import *\n", helpers="from adbwire import pin\n")
    assert escapes(star) == {("<module>", 1): 1}
