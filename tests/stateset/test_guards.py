"""Every test of stateset runs under the guards of tests/adbwire/conftest.py.

The guards refuse a connection to another address, the start of a program and
the opening of a file of the repository for writing. The tests get them, the
hooks of the session and the fake adb server through tests/conftest.py, so this
fails when that file is missing or leaves one of them out.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import tests.conftest
from tests.adbwire import conftest as source

# The class of a fixture function as pytest makes it, taken from a known one.
_FIXTURE_TYPE = type(source.fake_adb)

# The fixtures that arm the guards.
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


def test_every_fixture_and_hook_is_offered_to_the_suite() -> None:
    names = {
        name
        for name, value in vars(source).items()
        if isinstance(value, _FIXTURE_TYPE)
        or (name.startswith("pytest_") and callable(value))
    }
    assert {"fake_adb", "pytest_sessionstart", *GUARDS} <= names
    assert set(tests.conftest.__all__) == names
    for name in names:
        assert getattr(tests.conftest, name) is getattr(source, name), name


def test_the_hooks_are_registered(request: pytest.FixtureRequest) -> None:
    hooks = request.config.hook.pytest_sessionstart.get_hookimpls()
    assert source.pytest_sessionstart in {hook.function for hook in hooks}


def test_every_test_here_runs_the_guards(request: pytest.FixtureRequest) -> None:
    here = Path(__file__).parent
    items = [item for item in request.session.items if item.path.is_relative_to(here)]
    assert request.node in items
    functions = {name: getattr(source, name)._get_wrapped_function() for name in GUARDS}
    wrong = {}
    for item in items:
        assert isinstance(item, pytest.Function)
        definitions = item._fixtureinfo.name2fixturedefs
        for name in GUARDS:
            closest = definitions[name][-1].func if name in definitions else None
            if name not in item.fixturenames or closest is not functions[name]:
                wrong[item.nodeid, name] = closest
    assert wrong == {}
