"""Every test of stateset runs under the guards of tests/adbwire/conftest.py.

The guards refuse a connection to another address, the start of a program and a
write outside the test's folder. The tests get them, and the fake adb server,
through the conftest.py of the whole suite, so this fails when the tests are run
without that file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.adbwire import conftest as source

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
