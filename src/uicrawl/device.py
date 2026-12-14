"""`Device`: the device a pressing crawl runs on."""

from __future__ import annotations

from stateset.device import Device as _StateDevice
from uidrive.device import Device as _InputDevice


class Device(_InputDevice, _StateDevice):
    """One connected Android device for the crawl: read, input and app state.

    It is `uidrive.Device` and `stateset.Device` together, the device
    `crawl_run` needs: it reads the screen, taps, presses keys, scrolls,
    starts and stops the app and vibrates. Every method is the one of the
    package that defines it. Create it with ``pin=True`` for `crawl_run`.

    Raises:
        TypeError: An argument has the wrong type.
        ValueError: An argument has a bad value.

    Both are raised before the adb server is contacted.
    """
