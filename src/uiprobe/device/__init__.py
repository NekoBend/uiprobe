"""One Android device, read only: choosing it, reading it, dumping its screen."""

from __future__ import annotations

from adbwire.select import DeviceDetails, select_device
from uiprobe.device.listing import UIPROBE_ADB, device_details, devices
from uiprobe.device.readdevice import Device

__all__ = [
    "UIPROBE_ADB",
    "Device",
    "DeviceDetails",
    "device_details",
    "devices",
    "select_device",
]
