"""The whole suite runs under the guards of tests/adbwire/conftest.py.

tests/conftest.py re-exports every fixture and hook defined there, as the very
same objects, so a fixture or hook added there reaches every other test too.
"""

from __future__ import annotations

import tests.conftest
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


def test_the_guard_fixtures_are_autouse_for_every_test(request) -> None:
    assert {
        "_clean_environment",
        "_guards",
        "_loopback_up",
        "blocked_attempts",
        "connections",
        "processes",
    } <= set(request.fixturenames)
