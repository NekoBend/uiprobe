"""`_ReadDevice`: a device that can only be read.

It is built from the pin and the read mixins alone, so none of its methods
sends input, starts or stops an app, pastes or vibrates. `Device` adds the
send mixins on top of it. The class is private while the layers settle.
"""

from __future__ import annotations

from uiprobe.device.foreground import _ForegroundMixin
from uiprobe.device.pin import _PinMixin
from uiprobe.device.reads import _ReadsMixin
from uiprobe.device.screen import _ScreenMixin


class _ReadDevice(_PinMixin, _ReadsMixin, _ForegroundMixin, _ScreenMixin):
    """One connected Android device, read only (see the module docstring)."""
