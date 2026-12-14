"""`Device`: one connected Android device, read only.

It is built from the pin and the read mixins alone, so none of its public
methods sends input, starts or stops an app, pastes or vibrates. Its private
transport (`_shell_text`, from the pin) can still carry any command; the
layer rule (tests/test_layers.py) keeps send code out of the read modules.
The devices that also send are built on it in their own packages:
`uidrive.Device` (input), `stateset.Device` (app start and stop, vibration)
and `uicrawl.Device` (both, for the crawl).
"""

from __future__ import annotations

from adbwire.pin import _PinMixin
from uiprobe.device.foreground import _ForegroundMixin
from uiprobe.device.listing import UIPROBE_ADB
from uiprobe.device.reads import _ReadsMixin
from uiprobe.device.screen import _ScreenMixin


class Device(_PinMixin, _ReadsMixin, _ForegroundMixin, _ScreenMixin):
    """One connected Android device, read only.

    The device is chosen when the object is created (see `select_device`), so
    a missing or ambiguous device fails here and not at the first operation.
    Its methods read the device and the screen; none of them sends input,
    starts or stops an app, changes the clipboard or vibrates.

    Raises:
        TypeError: An argument has the wrong type.
        ValueError: An argument has a bad value.

    Both are raised before the adb server is contacted.
    """

    _TOOL_ADB_VARIABLE = UIPROBE_ADB
