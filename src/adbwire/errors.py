"""The error types of the adb transport.

Every problem with a device or adb is an `AdbwireError` whose `code` is a
fixed string. The code, and the entries of `details` that a class names in its
docstring, are the whole contract: which exit status and which JSON a command
line prints for it is up to that command line. The tools built on adbwire
re-export these classes, so their names are the same objects.

A wrong argument or environment variable is not an `AdbwireError`: it raises
`TypeError`, `ValueError` or `OverflowError` before anything is contacted.
`AdbVariableError` is the `ValueError` of a variable.
"""

from __future__ import annotations

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from collections.abc import Mapping  # noqa: TC003
from typing import ClassVar

__all__ = [
    "AdbError",
    "AdbServerUnavailableError",
    "AdbVariableError",
    "AdbwireError",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "InputFailedError",
    "MultipleDevicesError",
]


class AdbVariableError(ValueError):
    """An environment variable that names the adb server or adb has a bad value.

    Attributes:
        variable: The name of the variable, such as ``ADB_SERVER_SOCKET``.
    """

    def __init__(self, message: str, variable: str) -> None:
        super().__init__(message)
        self.variable = variable

    def __reduce__(self) -> tuple[type[AdbVariableError], tuple[str, str]]:
        # `args` holds the message alone, which is not enough to copy or
        # unpickle the error.
        return type(self), (str(self), self.variable)


class AdbwireError(Exception):
    """Base class of every error raised on purpose by adbwire and the tools on it.

    Attributes:
        code: The fixed string that names the kind of error.
        message: Human-readable description.
        details: Machine-readable context; empty when there is none.
    """

    code: ClassVar[str] = "internal_error"

    def __init__(
        self, message: str, *, details: Mapping[str, object] | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, object] = dict(details) if details else {}


class AdbServerUnavailableError(AdbwireError):
    """The adb server cannot be reached."""

    code = "adb_server_unavailable"


class DeviceNotFoundError(AdbwireError):
    """No device matches the request."""

    code = "device_not_found"


class MultipleDevicesError(AdbwireError):
    """More than one usable device is connected and none was chosen."""

    code = "multiple_devices"


class DeviceOfflineError(AdbwireError):
    """The device is connected but not usable (offline or similar)."""

    code = "device_offline"


class DeviceUnauthorizedError(AdbwireError):
    """The device has not authorized this computer for debugging."""

    code = "device_unauthorized"


class AdbError(AdbwireError):
    """The adb server answered FAIL, or the protocol broke.

    Two entries of `details` can be relied on:

    - ``reason`` is ``"timeout"`` when an answer or a command's output did not
      come within the timeout.
    - ``message`` is the text of the server's (or, for a pushed file, the
      device's) FAIL, unchanged but for bytes that are not UTF-8. It is
      missing when the FAIL is malformed or cut short, or, for a pushed file,
      longer than 4096 bytes. A `DeviceNotFoundError`, `DeviceOfflineError` or
      `DeviceUnauthorizedError` made from a FAIL has it too.
    """

    code = "adb_error"


class InputFailedError(AdbwireError):
    """The device did not report success for an input command.

    Success needs the marker line ``uiprobe-exit:0`` with its line feed (a
    carriage return before the line feed is allowed) as the last line that is
    not empty, and no other line that is not empty; empty lines are ignored. A
    status that is not 0 to 255, or a marker line cut before its line feed, is
    a failure.

    This does not prove that nothing was pressed: ``input`` may have acted
    before it failed, so the input must not be repeated blindly.
    """

    code = "input_failed"
