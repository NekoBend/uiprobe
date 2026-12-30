"""What a dump leaves on the `Device` for the tools that press or scroll on it.

The latest screen, and whether its display size was measured (``wm size``) or only
worked out from the elements, belong together: a dump that fails changes neither.
"""

from __future__ import annotations

import re

import pytest

from tests.adbwire.fake_adb_server import Fail
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import Device
from uiprobe.errors import UiprobeError

SERIAL = "emulator-5554"
SCREEN = Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="A"),))
WM_SIZE = b"Physical size: 320x640\n"
NONSENSE = b"Physical size: nonsense\n"


@pytest.fixture
def android(fake_adb) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, (SCREEN,), start="main")


@pytest.fixture
def device(android, fake_adb) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def test_the_last_dump_is_the_latest_screen(device):
    assert device._latest_screen is None
    first = device.dump()
    assert device._latest_screen is first
    second = device.dump(details=False)
    assert device._latest_screen is second
    assert second is not first


@pytest.mark.parametrize(
    ("wm_size", "measured"),
    [(WM_SIZE, True), (b"", False), (NONSENSE, False), (Fail("closed"), False)],
)
def test_the_device_knows_whether_the_display_was_measured(
    device, android, wm_size, measured
):
    android.override("wm size", wm_size)
    device.dump()
    assert device._latest_display_measured is measured


@pytest.mark.parametrize(("before", "after"), [(WM_SIZE, b""), (b"", WM_SIZE)])
def test_a_failed_dump_keeps_the_screen_and_its_flag_together(
    device, android, before, after
):
    android.override("wm size", before)
    screen = device.dump()
    android.override("wm size", after)
    android.override(
        re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "), b"ERROR: boom\n"
    )
    with pytest.raises(UiprobeError):
        device.dump()
    assert device._latest_screen is screen
    assert device._latest_display_measured is (before == WM_SIZE)


@pytest.mark.parametrize(("before", "after"), [(WM_SIZE, b""), (b"", WM_SIZE)])
def test_a_dump_that_fails_after_the_measurement_changes_neither(
    device, android, fake_adb, monkeypatch, before, after
):
    android.override("wm size", before)
    screen = device.dump()
    android.override("wm size", after)

    def broken() -> int:
        msg = "the last read failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(device, "api_level", broken)
    since = len(fake_adb.requests)
    with pytest.raises(RuntimeError, match="the last read failed"):
        device.dump()
    assert "shell:wm size" in fake_adb.requests[since:]
    assert device._latest_screen is screen
    assert device._latest_display_measured is (before == WM_SIZE)


def test_a_dump_after_an_unmeasured_one_measures_again(device, android):
    android.override("wm size", b"")
    device.dump()
    android.override("wm size", WM_SIZE)
    device.dump()
    assert device._latest_display_measured is True


@pytest.mark.parametrize("wm_size", [b"", NONSENSE, Fail("closed")])
def test_a_dump_after_a_measured_one_does_not_keep_the_flag(device, android, wm_size):
    android.override("wm size", WM_SIZE)
    first = device.dump()
    assert device._latest_display_measured is True
    android.override("wm size", wm_size)
    second = device.dump()
    assert second is not first
    assert device._latest_screen is second
    assert device._latest_display_measured is False
