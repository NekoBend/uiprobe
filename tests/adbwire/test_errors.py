"""The error classes of adbwire (`adbwire.errors`).

Each class carries only its code, with the message and the details. Which exit
status and which JSON a command line prints for a code is up to that command
line: adbwire knows neither the numbers nor the schema of an error object.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

import adbwire.errors
from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    AdbwireError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
    InputFailedError,
    MultipleDevicesError,
)

from .conftest import _PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

# The source of adbwire in this checkout (the repository the guard checked).
ADBWIRE = _PROJECT_ROOT / "src" / "adbwire"

# Every class of adbwire.errors with its code.
TABLE = [
    (AdbwireError, "internal_error"),
    (AdbServerUnavailableError, "adb_server_unavailable"),
    (DeviceNotFoundError, "device_not_found"),
    (MultipleDevicesError, "multiple_devices"),
    (DeviceOfflineError, "device_offline"),
    (DeviceUnauthorizedError, "device_unauthorized"),
    (AdbError, "adb_error"),
    (InputFailedError, "input_failed"),
]


@pytest.mark.parametrize(("cls", "code"), TABLE)
def test_the_code_of_each_class(cls: type[AdbwireError], code: str) -> None:
    assert cls.code == code
    assert not hasattr(cls, "exit_code")
    assert not hasattr(cls, "to_dict")
    assert issubclass(cls, AdbwireError)
    assert issubclass(cls, Exception)


def test_every_class_is_in_the_table_and_exported() -> None:
    classes = {
        obj
        for obj in vars(adbwire.errors).values()
        if isinstance(obj, type) and issubclass(obj, AdbwireError)
    }
    assert classes == {row[0] for row in TABLE}
    # `AdbVariableError` is a `ValueError`: a wrong setting, with no code.
    names = {"AdbVariableError", *(cls.__name__ for cls in classes)}
    assert sorted(adbwire.errors.__all__) == sorted(names)


def test_codes_are_unique_per_class() -> None:
    codes = [code for _, code in TABLE]
    assert len(codes) == len(set(codes))


def test_message_and_str() -> None:
    err = AdbError("bad reply")
    assert err.message == "bad reply"
    assert str(err) == "bad reply"
    assert err.details == {}


def test_details_are_copied():
    source = {"a": 1}
    err = AdbError("boom", details=source)
    source["b"] = 2
    assert err.details == {"a": 1}


def test_empty_details_are_an_empty_dict() -> None:
    assert AdbError("x", details={}).details == {}
    assert AdbError("x", details=None).details == {}


def test_can_be_caught_as_base() -> None:
    with pytest.raises(AdbwireError) as info:
        raise DeviceNotFoundError("missing")
    assert info.value.code == "device_not_found"


def test_message_is_required_and_details_keyword_only():
    cls = cast("Callable[..., AdbwireError]", AdbwireError)
    with pytest.raises(TypeError):
        cls()
    with pytest.raises(TypeError):
        cls("m", {"a": 1})


def test_the_table_is_on_the_command_line_side() -> None:
    # Not in adbwire, whose errors are the transport's.
    assert not hasattr(adbwire.errors, "EXIT_CODES")


def test_adbwire_holds_no_exit_code_and_no_error_schema() -> None:
    paths = sorted(ADBWIRE.rglob("*.py"))
    assert ADBWIRE / "errors.py" in paths
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "exit_code" not in text, path
        assert "uiprobe.error" not in text, path
        assert "UiprobeError" not in text, path
        assert "EXIT_CODES" not in text, path
    assert not hasattr(adbwire.errors, "ERROR_SCHEMA")
