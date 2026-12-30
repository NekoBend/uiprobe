"""uiprobe: read the screen of an Android app through the adb server.

uiprobe only reads: `Device` dumps the screen and reads the device, and sends
no input. Input is `uidrive`, the app start and stop and the vibration are
`stateset`, both packages of the same distribution. The crawler, `uicrawl`, is
a distribution of its own that is built on these three.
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
