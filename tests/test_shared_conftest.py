"""The whole suite runs under the guards of tests/adbwire/conftest.py.

tests/conftest.py re-exports every fixture and hook defined there, as the very
same objects, so a fixture or hook added there reaches every other test too;
every collected test runs those guard fixtures. tests/adbwire also imports as
a `tests` package of its own, with the other packages blocked.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import selectors
import sys
from pathlib import Path

import tests.conftest
from adbwire import adb
from tests.adbwire import conftest as source

# The class of a fixture function as pytest makes it, taken from a known one.
_FIXTURE_TYPE = type(source.fake_adb)


def _fixtures_and_hooks() -> set[str]:
    return {
        name
        for name, value in vars(source).items()
        if isinstance(value, _FIXTURE_TYPE)
        or (name.startswith("pytest_") and callable(value))
    }


def test_every_fixture_and_hook_is_re_exported() -> None:
    names = _fixtures_and_hooks()
    assert {"_guards", "fake_adb", "pytest_sessionstart"} <= names
    assert set(tests.conftest.__all__) == names
    for name in names:
        assert getattr(tests.conftest, name) is getattr(source, name), name


# The fixtures that arm the guards, autouse for every test.
GUARDS = frozenset(
    {
        "_clean_environment",
        "_guards",
        "_loopback_up",
        "blocked_attempts",
        "connections",
        "processes",
    }
)


def test_the_guard_fixtures_are_autouse_for_every_test(request) -> None:
    assert set(request.fixturenames) >= GUARDS


def test_every_collected_test_runs_the_guards_of_the_source(request) -> None:
    # Each collected test (of this run) gets each guard fixture, and the one
    # that applies to it is the function defined in tests/adbwire/conftest.py.
    items = request.session.items
    assert request.node in items
    wrong = {}
    for item in items:
        definitions = item._fixtureinfo.name2fixturedefs
        for name in GUARDS:
            closest = definitions[name][-1].func if name in definitions else None
            where = (
                None if closest is None else (closest.__module__, closest.__qualname__)
            )
            if name not in item.fixturenames or where != (source.__name__, name):
                wrong[item.nodeid, name] = where
    assert wrong == {}


# The packages built on adbwire, which adbwire's tests must not need.
OTHERS = ("adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")


class _Blocker(importlib.abc.MetaPathFinder):
    """Refuse every module of the other packages."""

    def find_spec(self, fullname, path, target=None):  # noqa: ARG002
        if fullname.split(".")[0] in OTHERS:
            msg = f"blocked: {fullname}"
            raise ImportError(msg)


def _ours(name: str) -> bool:
    top = name.split(".")[0]
    return top == "tests" or top in OTHERS


def test_the_adbwire_tests_import_as_a_package_of_their_own(monkeypatch) -> None:
    # tests/adbwire as the `tests` package of adbwire's own repository, with
    # the other packages blocked: every module of it imports. The modules
    # are imported afresh and taken away again; the connect diagnostic of
    # the fresh copy is undone with monkeypatch.
    folder = Path(source.__file__).parent
    stems = sorted(p.stem for p in folder.glob("*.py") if p.stem != "__init__")
    assert {"conftest", "fake_adb_server", "test_adb"} <= set(stems)
    monkeypatch.setattr(adb, "_connect_sliced", adb._connect_sliced)
    monkeypatch.setattr(selectors, "DefaultSelector", selectors.DefaultSelector)
    saved = {name: module for name, module in sys.modules.items() if _ours(name)}
    for name in saved:
        del sys.modules[name]
    blocker = _Blocker()
    sys.meta_path.insert(0, blocker)
    try:
        spec = importlib.util.spec_from_file_location(
            "tests", folder / "__init__.py", submodule_search_locations=[str(folder)]
        )
        assert spec is not None
        assert spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        sys.modules["tests"] = package
        spec.loader.exec_module(package)
        for stem in stems:
            module = importlib.import_module(f"tests.{stem}")
            assert Path(str(module.__file__)).parent == folder, stem
        loaded = sorted(name for name in sys.modules if name.split(".")[0] in OTHERS)
        assert loaded == []
    finally:
        sys.meta_path.remove(blocker)
        for name in [name for name in sys.modules if _ours(name)]:
            del sys.modules[name]
        sys.modules.update(saved)
