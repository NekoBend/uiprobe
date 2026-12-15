"""`Device`: one connected Android device that takes input."""

from __future__ import annotations

from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uiprobe.device import Device as _ReadDevice


class Device(_ReadDevice, _InputMixin, _ClipboardMixin):
    """One connected Android device that can be read and given input.

    It is `uiprobe.Device` (every read) plus the input: taps, swipes, scrolls,
    key presses, typed text and pasted text (`tap`, `swipe`, `scroll`,
    `scroll_display`, `key`, `type_text`, `paste_text`). The device is chosen
    when the object is created, with the same arguments as `uiprobe.Device`.

    Raises:
        TypeError: An argument has the wrong type.
        ValueError: An argument has a bad value.

    Both are raised before the adb server is contacted.
    """
