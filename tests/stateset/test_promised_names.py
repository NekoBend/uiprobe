"""The stateset names that uidrive, uicrawl and the family's tests use.

They import these names from stateset, reach them through a stateset module,
or call them on a device object whose class is built on stateset's. They are
listed so that a change to any of them is seen as a change of what stateset
promises. SOURCE holds the names the programs' own code uses; TESTS holds the
names only their tests use. Methods that are called on an object, such as
`Device.stop_app`, and fields that are read from one, such as
`_ClipState.step`, are listed with their class. This file checks only that
each listed name exists. A name may be listed before anything uses it.
"""

from __future__ import annotations

import importlib

import pytest

# Used by the source of the other packages. adbwire's pin reads the two
# `_CHANGING_PREFIXES` from the class of the device.
SOURCE = (
    "stateset.apps.DEFAULT_LAUNCH_TIMEOUT",
    "stateset.apps._AppsMixin._CHANGING_PREFIXES",
    "stateset.clipboard.CLEANUP_CLEAR_TIMEOUT",
    "stateset.clipboard.CLIP_MAY_REMAIN",
    "stateset.clipboard.HELPER_CLEAR_TIMEOUT",
    "stateset.clipboard.HELPER_COMMAND",
    "stateset.clipboard.HELPER_START_TIMEOUT",
    "stateset.clipboard.JAR_MAY_REMAIN",
    "stateset.clipboard.KNOWN_HELPER_ERRORS",
    "stateset.clipboard.MAX_HELPER_NOISE",
    "stateset.clipboard.OAT_DIRECTORY",
    "stateset.clipboard._CLEAR_BYTE",
    "stateset.clipboard._ClipState",
    "stateset.clipboard._ClipState.deadline",
    "stateset.clipboard._ClipState.jar_removed",
    "stateset.clipboard._ClipState.started",
    "stateset.clipboard._ClipState.step",
    "stateset.clipboard._ClipboardSetMixin",
    "stateset.clipboard._ClipboardSetMixin._clear_clip",
    "stateset.clipboard._ClipboardSetMixin._dispatch",
    "stateset.clipboard._ClipboardSetMixin._helper_jar",
    "stateset.clipboard._ClipboardSetMixin._left_behind",
    "stateset.clipboard._ClipboardSetMixin._prove_boot",
    "stateset.clipboard._ClipboardSetMixin._release",
    "stateset.clipboard._ClipboardSetMixin._remove_helper",
    "stateset.clipboard._ClipboardSetMixin._set_clip",
    "stateset.clipboard._ClipboardSetMixin._start_helper",
    "stateset.clipboard._ClipboardSetMixin._time",
    "stateset.clipboard._HELPER_ERROR",
    "stateset.clipboard._details",
    "stateset.clipboard._helper_ended",
    "stateset.device.Device",
    "stateset.device.Device._launch_component",
    "stateset.device.Device._start_component",
    "stateset.device.Device.stop_app",
    "stateset.device.Device.vibrate",
    "stateset.vibrate.DEFAULT_VIBRATE_MS",
    "stateset.vibrate._VibrateMixin._CHANGING_PREFIXES",
)
# Used only by tests outside this folder: values they patch, the modules and
# methods they reach into, the names each package has to export, and the names
# that were in uiprobe before the packages were separated
# (tests/test_old_names.py with tests/data/base_modules.json).
TESTS = (
    "stateset",
    "stateset.AdbError",
    "stateset.AdbServerUnavailableError",
    "stateset.DEFAULT_VIBRATE_MS",
    "stateset.Device",
    "stateset.Device.launch",
    "stateset.Device.stop_app",
    "stateset.Device.vibrate",
    "stateset.DeviceNotFoundError",
    "stateset.DeviceOfflineError",
    "stateset.DeviceUnauthorizedError",
    "stateset.DumpError",
    "stateset.ElementNotFoundError",
    "stateset.ElementNotVisibleError",
    "stateset.InputFailedError",
    "stateset.LaunchFailedError",
    "stateset.MAX_VIBRATE_MS",
    "stateset.MIN_VIBRATE_API",
    "stateset.MultipleDevicesError",
    "stateset.MultipleElementsError",
    "stateset.START_MIN_WAIT",
    "stateset.ScreenshotFailedError",
    "stateset.UiprobeError",
    "stateset.VibrateResult",
    "stateset.__all__",
    "stateset.__file__",
    "stateset.__name__",
    "stateset.__version__",
    "stateset.apps",
    "stateset.apps.AdbError",
    "stateset.apps.DeviceNotFoundError",
    "stateset.apps.HOME_COMMAND",
    "stateset.apps.LAUNCHER_CATEGORY",
    "stateset.apps.LAUNCH_POLL_INTERVAL",
    "stateset.apps.LaunchFailedError",
    "stateset.apps.MAIN_ACTION",
    "stateset.apps.MULTIPLE_DISPLAYS_WARNING",
    "stateset.apps.PIN_NOT_PROVEN",
    "stateset.apps.SCREENSHOT_TIMEOUT",
    "stateset.apps.START_MIN_WAIT",
    "stateset.apps.UiprobeError",
    "stateset.apps._AppsMixin",
    "stateset.apps._png_error",
    "stateset.apps._stock_screenshot",
    "stateset.apps.check_package",
    "stateset.apps.quote_args",
    "stateset.cli",
    "stateset.cli._HANDLERS",
    "stateset.cli.__all__",
    "stateset.cli.__name__",
    "stateset.cli._program",
    "stateset.cli.commands",
    "stateset.cli.main",
    "stateset.cli.parser",
    "stateset.cli.run",
    "stateset.clipboard",
    "stateset.clipboard.AdbError",
    "stateset.clipboard.DEVICE_JAR",
    "stateset.clipboard.DeviceNotFoundError",
    "stateset.clipboard.ExecStream",
    "stateset.clipboard.InputFailedError",
    "stateset.clipboard.STREAM_RESET",
    "stateset.clipboard.UiprobeError",
    "stateset.clipboard._ClipboardSetMixin._cleanup_command",
    "stateset.clipboard._ClipboardSetMixin._cleanup_shell",
    "stateset.clipboard._ClipboardSetMixin._helper_said",
    "stateset.clipboard._ClipboardSetMixin._send_stream",
    "stateset.clipboard._ClipboardSetMixin._stream_failed",
    "stateset.clipboard._monotonic",
    "stateset.clipboard.pinned_jar",
    "stateset.clipboard.require_pinned",
    "stateset.device",
    "stateset.device.Device._force_stop",
    "stateset.device.Device._start",
    "stateset.device.Device.launch",
    "stateset.launch",
    "stateset.launch.EXIT_MARKER",
    "stateset.launch.MAX_LAUNCH_TIMEOUT",
    "stateset.launch.MAX_PACKAGE_LENGTH",
    "stateset.launch.SYSTEM_PACKAGE",
    "stateset.launch._CLASS_NAME",
    "stateset.launch._MAX_CLASS_NAME",
    "stateset.launch._RESOLVE_INFO",
    "stateset.launch._home_package",
    "stateset.launch._is_component",
    "stateset.launch._launcher_component",
    "stateset.state",
    "stateset.vibrate",
    "stateset.vibrate.EXIT_MARKER",
    "stateset.vibrate.InputFailedError",
    "stateset.vibrate.MAX_VIBRATE_MS",
    "stateset.vibrate.MIN_VIBRATE_API",
    "stateset.vibrate.VibrateResult",
    "stateset.vibrate._VibrateMixin",
    "stateset.vibrate.quote_args",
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
    assert name.split(".")[0] == "stateset"
    _resolve(name)


def test_the_lists_are_sorted_and_apart() -> None:
    assert list(SOURCE) == sorted(set(SOURCE))
    assert list(TESTS) == sorted(set(TESTS))
    assert not set(SOURCE) & set(TESTS)
    assert len(SOURCE) > 0
    assert len(TESTS) > 0


def test_a_missing_name_is_seen() -> None:
    with pytest.raises(AttributeError):
        _resolve("stateset.cli.NO_SUCH_NAME")
    with pytest.raises(ModuleNotFoundError):
        _resolve("stateset_no_such_package.name")
