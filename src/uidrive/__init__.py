"""uidrive: send input to an Android device.

Taps, swipes, scrolls, key presses and typed text, and the paste route that
types text through the device clipboard. `Device` is `uiprobe.Device` plus
the input.
"""

# Also written in pyproject.toml; tests/test_version.py checks that they match.
__version__ = "0.1.0a1.dev0"

from adbwire.errors import InputFailedError
from uidrive.clipboard import (
    PASTE_WINDOW,
    ROUTE_LIMIT,
    SYSTEM_UI_PACKAGES,
    PasteInterrupted,
    PasteResult,
)
from uidrive.device import Device
from uidrive.gestures import DisplaySizeUnknownError
from uidrive.keys import (
    DEVICE_WIDE_KEY_PREFIXES,
    DEVICE_WIDE_KEYS,
    FIXED_DEVICE_KEYS,
    KEY_ALIASES,
    RefusedKeys,
)
from uidrive.text import CLIPBOARD_TEXT_LIMIT, TYPE_PIECE_SIZE, TextNotTypedError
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
    "CLIPBOARD_TEXT_LIMIT",
    "DEVICE_WIDE_KEYS",
    "DEVICE_WIDE_KEY_PREFIXES",
    "FIXED_DEVICE_KEYS",
    "KEY_ALIASES",
    "PASTE_WINDOW",
    "ROUTE_LIMIT",
    "SYSTEM_UI_PACKAGES",
    "TYPE_PIECE_SIZE",
    "AdbError",
    "AdbServerUnavailableError",
    "Device",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DisplaySizeUnknownError",
    "DumpError",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "InputFailedError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "PasteInterrupted",
    "PasteResult",
    "RefusedKeys",
    "ScreenshotFailedError",
    "TextNotTypedError",
    "UiprobeError",
]
