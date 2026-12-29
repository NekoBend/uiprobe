"""The exception classes of stateset: it defines none of its own.

Every error that stateset raises for the device is a class of `uiprobe.errors`
or `adbwire.errors` (a bad argument is a `TypeError` or `ValueError`).
`stateset.InputFailedError` is adbwire's class, not one of `uiprobe.errors`.
"""

from __future__ import annotations

import importlib
import types
from pathlib import Path

import stateset
from adbwire.errors import InputFailedError
from uiprobe import errors

STATESET_DIR = Path(stateset.__file__).parent


def own_classes(module: types.ModuleType) -> set[type[BaseException]]:
    """Return the exception classes that `module` itself defines."""
    return {
        value
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, BaseException)
        and value.__module__ == module.__name__
    }


def test_stateset_defines_no_exception_class() -> None:
    files = sorted(STATESET_DIR.rglob("*.py"))
    assert len(files) > 8, files
    found = set()
    for path in files:
        parts = ["stateset", *path.relative_to(STATESET_DIR).with_suffix("").parts]
        if parts[-1] == "__init__":
            parts.pop()
        found |= own_classes(importlib.import_module(".".join(parts)))
    assert found == set()


def test_the_finder_sees_a_class_of_the_module_alone() -> None:
    module = types.ModuleType("stateset._made_for_this_test")
    own = type("OwnError", (ValueError,), {"__module__": module.__name__})
    vars(module).update(OwnError=own, InputFailedError=InputFailedError)
    assert own_classes(module) == {own}


def test_input_failed_is_the_class_of_adbwire() -> None:
    assert stateset.InputFailedError is InputFailedError
    assert issubclass(InputFailedError, errors.UiprobeError)
    assert InputFailedError.code == "input_failed"
    assert not hasattr(errors, "InputFailedError")
    assert not hasattr(InputFailedError, "exit_code")
    assert not hasattr(InputFailedError, "to_dict")
