"""Tests for the window with focus that is read with the focused activity.

`_component_and_focus` takes the activity from ``dumpsys window`` and gives
the window that has the focus in that same dump with it, for a caller that
checked the window a moment earlier.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from tests.adbwire.fake_adb_server import Fail
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import Device
from uiprobe.errors import AdbError

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
APP = "com.example.app"
WINDOW = re.compile(r"^dumpsys window\Z")
ACTIVITIES = re.compile(r"^dumpsys activity activities\Z")

RECORD = f"ActivityRecord{{def456 u0 {APP}/.Main t14}}"
FOCUS = f"Window{{abc123 u0 {APP}/{APP}.Main}}"
OVERLAY = "Window{bcd234 u0 Overlay}"
COVER = "Window{aaa111 u0 Cover}"
ACTIVITY = (APP, ".Main")
APP_WINDOW = ("abc123", f"{APP}/{APP}.Main", "0")


def one_display(focus: str, app: str = f"  mFocusedApp={RECORD}\n") -> bytes:
    return f"  mCurrentFocus={focus}\n{app}".encode()


def two_displays(focus: str, *, top: int = 0, cover: str = "null") -> bytes:
    """``dumpsys window`` of a foldable: the cover screen is display 1."""
    return (
        f"  Display: mDisplayId=1 (organized)\n  mCurrentFocus={cover}\n"
        f"  Display: mDisplayId=0 (organized)\n  mCurrentFocus={focus}\n"
        f"  mFocusedApp={RECORD}\n  mTopFocusedDisplayId={top}\n"
    ).encode()


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    screen = Screen("main", f"{APP}/.Main", (El((0, 0, 9, 9), text="Hi"),))
    android = FakeAndroid(fake_adb, SERIAL, (screen,), start="main", api=36)
    android.override(
        ACTIVITIES,
        f"  ResumedActivity: {RECORD}\n  topResumedActivity={RECORD}\n".encode(),
    )
    return android


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


@pytest.mark.parametrize("dump", [one_display, two_displays])
def test_the_window_comes_from_the_dump_that_gave_the_activity(device, android, dump):
    android.override(WINDOW, dump(FOCUS))
    assert device._component_and_focus() == (ACTIVITY, APP_WINDOW)
    # The activity can stay while another window takes the focus.
    android.override(WINDOW, dump(OVERLAY))
    assert device._component_and_focus() == (ACTIVITY, ("bcd234", "Overlay", "0"))
    assert device._trusted_component() == ACTIVITY


def test_the_window_is_kept_when_the_activity_dump_has_to_tell_the_activity(
    device, android
):
    android.override(WINDOW, one_display(FOCUS, app=""))
    assert device._component_and_focus() == (ACTIVITY, APP_WINDOW)


def test_the_window_of_another_android_user_is_told_apart(device, android):
    android.override(WINDOW, one_display(FOCUS.replace(" u0 ", " u10 ")))
    assert device._component_and_focus() == (ACTIVITY, (*APP_WINDOW[:2], "10"))


@pytest.mark.parametrize(
    ("dump", "activity"),
    [
        (one_display("null"), True),
        (one_display("Window{bad"), True),
        (one_display(FOCUS) + f"  mCurrentFocus={OVERLAY}\n".encode(), True),
        (two_displays("null"), True),
        (two_displays(FOCUS, cover=COVER), True),
        (two_displays(FOCUS, top=1), False),
    ],
    ids=[
        "null",
        "malformed",
        "two windows",
        "two displays, null",
        "two displays, both with focus",
        "two displays, the other in front",
    ],
)
def test_a_dump_that_does_not_tell_the_window_gives_none(
    device, android, dump, activity
):
    android.override(WINDOW, dump)
    assert device._component_and_focus() == (ACTIVITY if activity else None, None)


def test_a_read_that_fails_raises(device, android):
    android.override(WINDOW, Fail("closed"))
    with pytest.raises(AdbError):
        device._component_and_focus()
