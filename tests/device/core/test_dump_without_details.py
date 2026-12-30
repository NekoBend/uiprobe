"""`Device.dump(details=False)`: without the activity and the API level."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.device.core.helpers import script_dump
from tests.fake_device import El, FakeAndroid
from tests.fake_device import Screen as FakeScreen
from uiprobe import Device
from uiprobe.errors import ElementNotVisibleError

if TYPE_CHECKING:
    from uiprobe.model import Element, Screen

SERIAL = "emulator-5558"
# "Pay" is covered by "Promo", 7 pixels of "Sliver" are on the display and
# 8 pixels of "Eight".
COVER_SCREEN = FakeScreen(
    "c",
    "com.example.shop/.Cover",
    (
        El((20, 100, 300, 160), text="Pay", go="c"),
        El((100, 110, 200, 150), text="Promo"),
        El((20, 633, 300, 700), text="Sliver", go="c"),
        El((20, 632, 300, 700), text="Eight", go="c"),
    ),
)


def commands(server) -> list[str]:
    return [command for _, _, command in server.commands]


def test_the_two_reads_are_skipped(phone):
    script_dump(phone, wm_size=b"Physical size: 1080x2400\n")
    screen = Device(adb_server=phone.address).dump(details=False)
    assert (screen.activity, screen.api_level) == (None, None)
    assert screen.display == (1080, 2400)
    sent = commands(phone)
    assert not [c for c in sent if c.startswith(("dumpsys window", "getprop"))]
    assert "wm size" in sent
    data = json.loads(screen.to_json())
    assert "activity" not in data["app"]
    assert "api_level" not in data["device"]


def test_by_default_both_are_read(phone):
    script_dump(phone)
    device = Device(adb_server=phone.address)
    for screen in (device.dump(), device.dump(details=True)):
        assert (screen.activity, screen.api_level) == (".LoginActivity", 36)


def point_or_reason(screen: Screen, element: Element) -> object:
    try:
        return screen.tap_point(element)
    except ElementNotVisibleError as error:
        return error.details["reason"]


def test_the_points_to_press_are_those_of_a_full_dump(fake_adb):
    FakeAndroid(fake_adb, SERIAL, (COVER_SCREEN,), start="c")
    device = Device(adb_server=fake_adb.address)
    light, full = device.dump(details=False), device.dump()
    found = [
        {e.text: point_or_reason(screen, e) for e in screen.elements if e.text}
        for screen in (light, full)
    ]
    expected = {
        "Pay": "covered",
        "Promo": (150, 130),
        "Sliver": "too_small",
        "Eight": (160, 636),
    }
    assert found == [expected, expected]


@pytest.mark.parametrize("details", ["False", 0, None])
def test_details_must_be_a_bool_and_nothing_is_sent(phone, details):
    device = Device(adb_server=phone.address)
    before = len(phone.requests)
    with pytest.raises(TypeError, match="details must be a bool"):
        device.dump(details=details)
    assert len(phone.requests) == before
