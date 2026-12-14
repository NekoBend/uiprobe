"""The error types of the adb transport, shared with uiprobe.

Every problem with a device or adb is a `UiprobeError` whose `code` is the
same string the command line prints with ``--json``. uiprobe re-exports these
classes from `adbwire.errors`, so both names are the same objects.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "AdbError",
    "AdbServerUnavailableError",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "InputFailedError",
    "MultipleDevicesError",
    "UiprobeError",
]

ERROR_SCHEMA = "uiprobe.error/1"


class UiprobeError(Exception):
    """Base class of every error uiprobe raises on purpose.

    Attributes:
        message: Human-readable description.
        details: Machine-readable context; empty when there is none.
    """

    code: ClassVar[str] = "internal_error"
    exit_code: ClassVar[int] = 1

    def __init__(
        self, message: str, *, details: Mapping[str, object] | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, object] = dict(details) if details else {}

    def to_dict(self) -> dict[str, object]:
        """Return the ``uiprobe.error/1`` JSON object for this error."""
        error: dict[str, object] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = self.details
        return {"schema": ERROR_SCHEMA, "error": error}


class AdbServerUnavailableError(UiprobeError):
    """The adb server cannot be reached."""

    code = "adb_server_unavailable"
    exit_code = 3


class DeviceNotFoundError(UiprobeError):
    """No device matches the request."""

    code = "device_not_found"
    exit_code = 4


class MultipleDevicesError(UiprobeError):
    """More than one usable device is connected and none was chosen."""

    code = "multiple_devices"
    exit_code = 4


class DeviceOfflineError(UiprobeError):
    """The device is connected but not usable (offline or similar)."""

    code = "device_offline"
    exit_code = 5


class DeviceUnauthorizedError(UiprobeError):
    """The device has not authorized this computer for debugging."""

    code = "device_unauthorized"
    exit_code = 5


class AdbError(UiprobeError):
    """The adb server answered FAIL, or the protocol broke."""

    code = "adb_error"
    exit_code = 10


class InputFailedError(UiprobeError):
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
    exit_code = 14
