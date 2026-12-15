"""stateset: change the state of an Android device.

Start and stop an app and vibrate (`Device`, which is `uiprobe.Device` plus
these), and the clipboard helper that the paste route of `uidrive` uses to
put text on the clipboard and clear it.
"""

# Also written in pyproject.toml; tests/test_version.py checks that they match.
__version__ = "0.1.0a1.dev0"

from adbwire.errors import InputFailedError
from stateset.apps import START_MIN_WAIT
from stateset.device import Device
from stateset.vibrate import (
    DEFAULT_VIBRATE_MS,
    MAX_VIBRATE_MS,
    MIN_VIBRATE_API,
    VibrateResult,
)
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
    DumpError,
    ElementNotFoundError,
    ElementNotVisibleError,
    LaunchFailedError,
    MultipleDevicesError,
    MultipleElementsError,
    ScreenshotFailedError,
    UiprobeError,
)

__all__ = [
    "DEFAULT_VIBRATE_MS",
    "MAX_VIBRATE_MS",
    "MIN_VIBRATE_API",
    "START_MIN_WAIT",
    "AdbError",
    "AdbServerUnavailableError",
    "Device",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DumpError",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "InputFailedError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "ScreenshotFailedError",
    "UiprobeError",
    "VibrateResult",
]
