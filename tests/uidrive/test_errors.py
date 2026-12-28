"""The exception classes that uidrive defines itself.

None of them is a `UiprobeError`, so none has an error code: the command line
reports a text that cannot be typed and a bad settings file as usage errors,
and a paste cut by Ctrl+C as an interrupt. `DisplaySizeUnknownError` is caught
by `swipe --direction`, which then dumps the screen. `uidrive.InputFailedError`
is adbwire's class, not one of `uiprobe.errors`.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

import uidrive
from adbwire.errors import InputFailedError
from uidrive.settingsfile import SettingsError
from uiprobe import errors

UIDRIVE_DIR = Path(uidrive.__file__).parent

OWN = {
    uidrive.DisplaySizeUnknownError: ValueError,
    uidrive.PasteInterrupted: KeyboardInterrupt,
    uidrive.TextNotTypedError: ValueError,
    SettingsError: ValueError,
}


def test_uidrive_defines_exactly_these_exception_classes() -> None:
    files = sorted(UIDRIVE_DIR.rglob("*.py"))
    assert len(files) > 10, files
    found = set()
    for path in files:
        parts = ["uidrive", *path.relative_to(UIDRIVE_DIR).with_suffix("").parts]
        if parts[-1] == "__init__":
            parts.pop()
        module = importlib.import_module(".".join(parts))
        found |= {
            value
            for value in vars(module).values()
            if isinstance(value, type)
            and issubclass(value, BaseException)
            and value.__module__ == module.__name__
        }
    assert found == set(OWN)


@pytest.mark.parametrize(("cls", "base"), OWN.items(), ids=[c.__name__ for c in OWN])
def test_an_own_class_has_its_base_and_no_code(
    cls: type[BaseException], base: type[BaseException]
) -> None:
    assert cls.__bases__ == (base,)
    assert not issubclass(cls, errors.UiprobeError)
    assert not hasattr(cls, "code")
    assert not hasattr(cls, "exit_code")


def test_input_failed_is_the_class_of_adbwire() -> None:
    assert uidrive.InputFailedError is InputFailedError
    assert issubclass(InputFailedError, errors.UiprobeError)
    assert InputFailedError.code == "input_failed"
    assert not hasattr(errors, "InputFailedError")
    assert not hasattr(InputFailedError, "exit_code")
    assert not hasattr(InputFailedError, "to_dict")
