"""Where tests/names_reader.py reads the source of a target from, and forms of source
that no file of this checkout has.

The other forms are tested in tests/test_adbwire_names_used.py and
tests/test_clishared_names_used.py.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests import names_reader

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty src that stands for the checkout's, on sys.path."""
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setattr(names_reader, "SRC", src)
    monkeypatch.syspath_prepend(str(src))
    return src


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """Make up an installed package; returns the folder it is installed in."""

    def make(package: str) -> Path:
        site = tmp_path / "site"
        (site / package).mkdir(parents=True)
        (site / package / "__init__.py").write_text("", encoding="utf-8")
        (site / package / "part.py").write_text("", encoding="utf-8")
        monkeypatch.syspath_prepend(str(site))
        return site

    return make


def test_a_package_of_this_checkout_is_read_from_src() -> None:
    assert names_reader.source_root("uiprobe") == names_reader.SRC
    assert "uiprobe.cli" in names_reader.target("uiprobe").modules


def test_an_installed_package_is_read_where_it_is(checkout, install) -> None:
    site = install("made_up_installed")
    assert not (checkout / "made_up_installed").exists()
    assert names_reader.source_root("made_up_installed") == site
    target = names_reader.target("made_up_installed")
    assert target.modules == {"made_up_installed", "made_up_installed.part"}


def test_a_package_in_src_and_installed_is_read_from_src(checkout, install) -> None:
    site = install("made_up_twice")  # comes first on sys.path
    (checkout / "made_up_twice").mkdir()
    (checkout / "made_up_twice" / "__init__.py").write_text("", encoding="utf-8")
    assert (site / "made_up_twice" / "part.py").is_file()
    assert names_reader.source_root("made_up_twice") == checkout
    assert names_reader.target("made_up_twice").modules == {"made_up_twice"}


def test_a_leftover_folder_gives_the_installed_package(checkout, install) -> None:
    cache = checkout / "made_up_leftover" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "part.cpython-312.pyc").write_bytes(b"")
    site = install("made_up_leftover")
    assert names_reader.source_root("made_up_leftover") == site
    target = names_reader.target("made_up_leftover.part")
    assert target.modules == {"made_up_leftover.part"}


def test_a_package_that_is_nowhere_raises(checkout) -> None:
    (checkout / "made_up_missing").mkdir()
    with pytest.raises(ModuleNotFoundError) as error:
        names_reader.target("made_up_missing")
    assert str(checkout) in str(error.value)
    assert "none is installed" in str(error.value)


ADBWIRE = names_reader.target("adbwire")


def test_a_relative_import_is_resolved_from_its_package() -> None:
    def file(module: str, source: str) -> names_reader.File:
        package = module.rpartition(".")[0]
        return names_reader.File(f"<{module}>", module, package, ast.parse(source))

    uses = names_reader.read_files(
        ADBWIRE,
        [
            file("pkg.helpers", "from adbwire import pin as held\n"),
            file("pkg.near", "from .helpers import held\nheld.NEAR\n"),
            file("pkg.sub.far", "from ..helpers import held\nheld.FAR\n"),
            file("pkg.sub.whole", "from .. import helpers\nhelpers.held.WHOLE\n"),
        ],
    )
    names = names_reader.names(uses)
    assert {f"adbwire.pin.{name}" for name in ("NEAR", "FAR", "WHOLE")} <= names


def test_a_global_name_is_read_in_the_module() -> None:
    uses = names_reader.read(
        ADBWIRE,
        """\
from adbwire import pin as held

def outer():
    from adbwire import errors as held
    def inner():
        global held
        held.OF_THE_MODULE
""",
    )
    names = names_reader.names(uses)
    assert "adbwire.pin.OF_THE_MODULE" in names
    assert "adbwire.errors.OF_THE_MODULE" not in names


def test_a_collection_changed_through_nonlocal_is_not_known() -> None:
    uses = names_reader.read(
        ADBWIRE,
        """\
def test(monkeypatch):
    names = ["AdbError"]
    def add():
        nonlocal names
        names.append("other")
    for name in names:
        monkeypatch.setattr(f"adbwire.errors.{name}", None)
""",
    )
    assert names_reader.names(uses) == set()
    assert names_reader.escapes(uses) == {("test", 7): 1}


@pytest.mark.parametrize(
    "path",
    [
        'give("adbwire.errors.AdbError")',  # a call
        '"adbwire.errors." + name',  # known only up to a point
        '"adb" + name',
        "name",
        '"no_such_package_here.adbwire"',  # cannot be walked
    ],
)
def test_a_path_that_cannot_be_worked_out_escapes(path: str) -> None:
    source = f"def test(monkeypatch, name):\n    monkeypatch.setattr({path}, None)\n"
    uses = names_reader.read(ADBWIRE, source)
    assert names_reader.names(uses) == set()
    assert names_reader.escapes(uses) == {("test", 2): 1}


def test_a_path_that_surely_starts_elsewhere_does_not_escape() -> None:
    source = "def test(patch, x):\n    patch.setattr('json.decoder.' + x, None)\n"
    uses = names_reader.read(ADBWIRE, source)
    assert names_reader.names(uses) == set()
    assert names_reader.escapes(uses) == {}


@pytest.mark.parametrize(
    "loop",
    [
        "for name in give():",  # elements of a call
        'for name in [n for n in ("AdbError",)]:',
        "for names in (ALL,):\n        for name in names:",  # elements of an element
    ],
)
def test_elements_that_cannot_be_worked_out_escape(loop: str) -> None:
    source = f"""\
ALL = ("AdbError",)
def test(monkeypatch):
    {loop}
            monkeypatch.setattr(f"adbwire.errors.{{name}}", None)
"""
    uses = names_reader.read(ADBWIRE, source)
    assert names_reader.names(uses) == set()
    assert len(names_reader.escapes(uses)) == 1


def test_a_decorator_that_is_no_parametrize_binds_nothing() -> None:
    uses = names_reader.read(
        ADBWIRE,
        """\
from adbwire import pin

@other("package", (pin,))
def test(package):
    package.NOT_KNOWN
""",
    )
    assert "adbwire.pin.NOT_KNOWN" not in names_reader.names(uses)
    assert names_reader.escapes(uses) == {("<module>", 3): 1}
