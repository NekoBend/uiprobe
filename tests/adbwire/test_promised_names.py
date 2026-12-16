"""The adbwire names that the tools built on adbwire use.

The tools import these names from adbwire, or reach them through an adbwire
module (their tests patch some of them). Several are internal (their name
starts with ``_``); they are listed so that a change to any of them is seen
as a change of what adbwire promises. The tools' tests check that every
adbwire name they use is listed here; this test checks that each listed name
exists. A name may be listed before any tool uses it.
"""

from __future__ import annotations

import importlib

import pytest

# Used by the source of the tools.
SOURCE = (
    "adbwire._json.dumps",
    "adbwire.adb.AdbError",
    "adbwire.adb.DeviceInfo",
    "adbwire.adb.ExecStream",
    "adbwire.adb.STREAM_RESET",
    "adbwire.adb.ascii_int",
    "adbwire.adb.quote_args",
    "adbwire.errors.AdbError",
    "adbwire.errors.AdbServerUnavailableError",
    "adbwire.errors.AdbVariableError",
    "adbwire.errors.AdbwireError",
    "adbwire.errors.DeviceNotFoundError",
    "adbwire.errors.DeviceOfflineError",
    "adbwire.errors.DeviceUnauthorizedError",
    "adbwire.errors.InputFailedError",
    "adbwire.errors.MultipleDevicesError",
    "adbwire.failure.EXIT_MARKER",
    "adbwire.failure._EXIT_SUFFIX",
    "adbwire.failure._EXIT_VALUE",
    "adbwire.failure._OUTPUT_LIMIT",
    "adbwire.failure._escaped",
    "adbwire.failure._escaped_line",
    "adbwire.failure._input_failure",
    "adbwire.failure._lines",
    "adbwire.packagename.MAX_PACKAGE_LENGTH",
    "adbwire.packagename.PACKAGE_PATTERN",
    "adbwire.packagename.check_package",
    "adbwire.pin.PIN_WAIT_STOPPED",
    "adbwire.pin.SEND_STOPPED",
    "adbwire.pin._PinMixin",
    "adbwire.pin._SCRIPT_START",
    "adbwire.pin._monotonic",
    "adbwire.select",
    "adbwire.select.DeviceDetails",
    "adbwire.select.DeviceIdentity",
    "adbwire.select.IDENTITY_COMMAND",
    "adbwire.select.PIN_NOT_PROVEN",
    "adbwire.select._Dispatch",
    "adbwire.select._OPTIONAL_ERRORS",
    "adbwire.select._dispatch",
    "adbwire.select._parse_identity",
    "adbwire.select.device_details",
    "adbwire.select.devices",
    "adbwire.select.select_device",
    "adbwire.state._DeviceState",
)
# Used only by the tools' tests: values they patch, seams they reach, and the
# paths their table of moved names looks up (tests/test_old_names.py).
TESTS = (
    "adbwire",
    "adbwire.__file__",
    "adbwire.__name__",
    "adbwire.__version__",
    "adbwire._json",
    "adbwire.adb",
    "adbwire.adb.AdbClient",
    "adbwire.adb.AdbServerUnavailableError",
    "adbwire.adb.DEFAULT_PORT",
    "adbwire.adb.DEFAULT_SERVER",
    "adbwire.adb.DeviceNotFoundError",
    "adbwire.adb.DeviceOfflineError",
    "adbwire.adb.DeviceUnauthorizedError",
    "adbwire.adb.MAX_INT_DIGITS",
    "adbwire.adb.MAX_OUTPUT_BYTES",
    "adbwire.adb.MAX_REMOTE_PATH",
    "adbwire.adb.MAX_STREAM_LINE",
    "adbwire.adb.START_RETRY_INTERVAL",
    "adbwire.adb.START_RETRY_SECONDS",
    "adbwire.adb.START_SERVER_TIMEOUT",
    "adbwire.adb.SYNC_CHUNK",
    "adbwire.adb.ServerAddress",
    "adbwire.adb.WAIT_SLICE",
    "adbwire.adb._connect_sliced",
    "adbwire.adb._send_request",
    "adbwire.adb.find_adb",
    "adbwire.adb.parse_devices_l",
    "adbwire.adb.resolve_server_address",
    "adbwire.adb.start_blocked_by_environment",
    "adbwire.errors",
    "adbwire.failure",
    "adbwire.failure.InputFailedError",
    "adbwire.packagename",
    "adbwire.pin",
    "adbwire.pin.AdbError",
    "adbwire.pin.AdbServerUnavailableError",
    "adbwire.pin.DeviceIdentity",
    "adbwire.pin.DeviceNotFoundError",
    "adbwire.pin.DeviceUnauthorizedError",
    "adbwire.pin.IDENTITY_COMMAND",
    "adbwire.pin.MAX_RECONNECTS",
    "adbwire.pin.MAX_REPINS",
    "adbwire.pin.OFFLINE_STATE",
    "adbwire.pin.PIN_NOT_PROVEN",
    "adbwire.pin.READY_STATE",
    "adbwire.pin.REPIN_POLL",
    "adbwire.pin.REPIN_WAIT",
    "adbwire.pin._FIXED_FLOOR",
    "adbwire.pin._class_floor",
    "adbwire.pin.time",
    "adbwire.select.AdbClient",
    "adbwire.select.AdbError",
    "adbwire.select.AdbServerUnavailableError",
    "adbwire.select.DeviceInfo",
    "adbwire.select.DeviceNotFoundError",
    "adbwire.select.DeviceOfflineError",
    "adbwire.select.DeviceUnauthorizedError",
    "adbwire.select.MultipleDevicesError",
    "adbwire.select.OFFLINE_STATE",
    "adbwire.select.READY_STATE",
    "adbwire.select.ascii_int",
    "adbwire.select.find_adb",
    "adbwire.select.quote_args",
    "adbwire.select.resolve_server_address",
    "adbwire.select.start_blocked_by_environment",
    "adbwire.state",
    "adbwire.state.DeviceIdentity",
    "adbwire.state.select_device",
    "adbwire.state.time",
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
    assert name.split(".")[0] == "adbwire"
    _resolve(name)


def test_the_lists_are_sorted_and_apart() -> None:
    assert list(SOURCE) == sorted(set(SOURCE))
    assert list(TESTS) == sorted(set(TESTS))
    assert not set(SOURCE) & set(TESTS)


def test_a_missing_name_is_seen() -> None:
    with pytest.raises(AttributeError):
        _resolve("adbwire.pin.NO_SUCH_NAME")
    with pytest.raises(ModuleNotFoundError):
        _resolve("adbwire_no_such_package.name")
