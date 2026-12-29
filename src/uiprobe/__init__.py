"""uiprobe: read the screen of an Android app through the adb server.

uiprobe only reads: `Device` dumps the screen and reads the device, and sends
no input. The app start and stop and the vibration are `stateset`, a package of
the same distribution. Input is `uidrive` and the crawler is `uicrawl`, each a
distribution of its own that is built on these two.
"""

# Also written in pyproject.toml; tests/test_version.py checks that the two match.
__version__ = "0.1.0a1.dev0"

from adbwire.adb import DeviceInfo
from uiprobe.device import Device, devices, select_device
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
from uiprobe.model import Bounds, Element, Screen

__all__ = [
    "AdbError",
    "AdbServerUnavailableError",
    "Bounds",
    "Device",
    "DeviceInfo",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DumpError",
    "Element",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "Screen",
    "ScreenshotFailedError",
    "UiprobeError",
    "devices",
    "select_device",
]
