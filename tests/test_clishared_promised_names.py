"""The names of `uiprobe._clishared` that stateset, uidrive and uicrawl may
rely on.

`uiprobe._clishared` holds the command-line parts that every program of the
family shares; it stays in uiprobe, and stateset imports it, as do uidrive and
uicrawl, which have repositories of their own. Most of its names are internal
(their name starts with ``_``); the ones those three packages use are listed
here, so that a change to any of them is seen as a change of what uiprobe
promises them, and adding a name to this list is such a change too.
tests/test_clishared_names_used.py checks that every name of the module that
stateset uses is listed here; this test checks that each listed name exists. A
name may be listed before any of them uses it.
"""

from __future__ import annotations

import importlib

import pytest

# Used by the source of stateset, uidrive and uicrawl. The source of the last two
# is in their own repositories, so a name that nothing here uses may be one that
# they use.
SOURCE = (
    "uiprobe._clishared.INTERRUPTED",
    "uiprobe._clishared._GuidedUsageError",
    "uiprobe._clishared._Parser",
    "uiprobe._clishared._Program",
    "uiprobe._clishared._UsageError",
    "uiprobe._clishared._add_common_options",
    "uiprobe._clishared._command_index",
    "uiprobe._clishared._device_option_after_type",
    "uiprobe._clishared._emit",
    "uiprobe._clishared._fail",
    "uiprobe._clishared._flush",
    "uiprobe._clishared._main",
    "uiprobe._clishared._new_parser",
    "uiprobe._clishared._printable",
    "uiprobe._clishared._run",
    "uiprobe._clishared._single_serial",
    "uiprobe._clishared._warn",
)
# Used only by their tests: the exit-code table, the error object and the
# report of a failure they compare with, the parsing of a command line, and
# the module itself.
TESTS = (
    "uiprobe._clishared",
    "uiprobe._clishared.EXIT_CODES",
    "uiprobe._clishared.INTERNAL_ERROR",
    "uiprobe._clishared.USAGE_ERROR",
    "uiprobe._clishared._error_object",
    "uiprobe._clishared._parse_args",
    "uiprobe._clishared._report_failure",
)
PROMISED = frozenset({*SOURCE, *TESTS})


def _resolve(name: str) -> object:
    """The object `name` stands for: the longest importable module, then
    attributes."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        try:
            value: object = importlib.import_module(".".join(parts[:end]))
        except ModuleNotFoundError:
            continue
        for attribute in parts[end:]:
            value = getattr(value, attribute)
        return value
    msg = f"no module for {name}"
    raise ModuleNotFoundError(msg)


@pytest.mark.parametrize("name", sorted(PROMISED))
def test_each_promised_name_exists(name: str) -> None:
    assert name == "uiprobe._clishared" or name.startswith("uiprobe._clishared.")
    _resolve(name)


def test_the_lists_are_sorted_and_apart() -> None:
    assert list(SOURCE) == sorted(set(SOURCE))
    assert list(TESTS) == sorted(set(TESTS))
    assert not set(SOURCE) & set(TESTS)


def test_a_missing_name_is_seen() -> None:
    with pytest.raises(AttributeError):
        _resolve("uiprobe._clishared.NO_SUCH_NAME")
    with pytest.raises(ModuleNotFoundError):
        _resolve("uiprobe_no_such_package.name")
