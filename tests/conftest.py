"""The guards and the fake adb server for the whole suite.

They are defined once, in tests/adbwire/conftest.py, where adbwire's own tests
find them. This file re-exports the fixtures and hooks so that every other
test runs under the same guards. Under tests/adbwire pytest sees them twice:
each fixture there is the same function, which pytest runs once, and the hooks
are safe to run twice (`pytest_sessionstart` only checks, and
`pytest_runtest_makereport` adds its section once).
"""

from __future__ import annotations

from tests.adbwire.conftest import (
    _clean_environment,
    _empty_directory,
    _guards,
    _loopback_up,
    blocked_attempts,
    connections,
    fake_adb,
    local_sh,
    processes,
    pytest_runtest_makereport,
    pytest_sessionstart,
)

__all__ = [
    "_clean_environment",
    "_empty_directory",
    "_guards",
    "_loopback_up",
    "blocked_attempts",
    "connections",
    "fake_adb",
    "local_sh",
    "processes",
    "pytest_runtest_makereport",
    "pytest_sessionstart",
]
