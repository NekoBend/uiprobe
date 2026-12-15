"""Tests for ``Device.stop_app``: the request, its failures and its guards."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest

from adbwire.pin import SEND_STOPPED, _monotonic
from adbwire.select import PIN_NOT_PROVEN
from stateset import Device
from tests.adbwire.fake_adb_server import Reset
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe.errors import AdbError, DeviceNotFoundError, LaunchFailedError

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
NOTES = "org.example.notes"
STOP = f"am force-stop --user current {SHOP}; echo uiprobe-exit:$?"

SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 100), text="Shop"),)),
    Screen("notes", f"{NOTES}/.Main", (El((0, 0, 320, 100), text="Notes"),)),
    Screen("home", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
)


class _OddText(str):
    """Text that is false, compares without case and prints as something else."""

    __hash__ = str.__hash__

    def __bool__(self) -> bool:
        return False

    def __eq__(self, other: object) -> bool:
        return isinstance(other, str) and str.lower(self) == str.lower(other)

    def __str__(self) -> str:
        return ""

    def __format__(self, spec: str) -> str:
        return ""


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main")


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def _commands(fake_adb: FakeAdbServer) -> list[str]:
    return [command for _, _, command in fake_adb.commands]


def _changing(fake_adb: FakeAdbServer) -> list[str]:
    return [c for c in _commands(fake_adb) if c.startswith("am ")]


# --- the request ---


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize(
    ("package", "command"),
    [
        (SHOP, "am force-stop --user current com.example.shop; echo uiprobe-exit:$?"),
        (NOTES, "am force-stop --user current org.example.notes; echo uiprobe-exit:$?"),
    ],
)
def test_stop_app_sends_one_request_with_the_typed_out_command(
    device, fake_adb, package, command
):
    before = len(fake_adb.commands)
    device.stop_app(package)
    assert _commands(fake_adb)[before:] == [command]


def test_stop_app_stops_the_app_on_the_device(device, android):
    device.stop_app(SHOP)
    assert android.stopped == [SHOP]


def test_a_str_subclass_is_used_as_plain_text(device, android, fake_adb):
    device.stop_app(_OddText(SHOP))
    assert _changing(fake_adb) == [STOP]
    assert android.stopped == [SHOP]


# --- arguments ---


@pytest.mark.parametrize(
    "package", ["", "shop", "com.example.", "com.example.shop; reboot", "a b.c"]
)
def test_a_bad_package_name_is_refused_before_any_contact(device, fake_adb, package):
    requests = list(fake_adb.requests)
    commands = list(fake_adb.commands)
    with pytest.raises(ValueError, match="package"):
        device.stop_app(package)
    assert fake_adb.requests == requests
    assert fake_adb.commands == commands


@pytest.mark.parametrize("package", [None, 5, b"com.example.shop", ["com.example.a"]])
def test_a_package_that_is_not_text_is_refused_before_any_contact(
    device, fake_adb, package
):
    loose: Any = device.stop_app
    requests = list(fake_adb.requests)
    commands = list(fake_adb.commands)
    with pytest.raises(TypeError):
        loose(package)
    assert fake_adb.requests == requests
    assert fake_adb.commands == commands


# --- a reply that is not a clean success ---


@pytest.mark.parametrize(
    ("answer", "extra"),
    [
        ({"status": 1}, {"exit_status": 1}),
        ({"status": 255, "output": "Error\n"}, {"exit_status": 255, "output": "Error"}),
        ({"output": "Permission denied\n"}, {"output": "Permission denied"}),
        ({"output": "bad\x1b[2J\n"}, {"output": "bad\\x1b[2J"}),
        ({"marker": False}, {}),
    ],
)
def test_a_reply_that_is_not_a_success_is_stop_failed(
    device, android, fake_adb, answer, extra
):
    android.answer_input(**answer)
    before = len(fake_adb.commands)
    with pytest.raises(LaunchFailedError) as info:
        device.stop_app(SHOP)
    assert info.value.details == {"package": SHOP, "reason": "stop_failed", **extra}
    assert "\x1b" not in info.value.message
    assert _commands(fake_adb)[before:] == [STOP]


@pytest.mark.parametrize(
    ("answer", "extra"),
    [
        (b"uiprobe-exit:0", {"output": "uiprobe-exit:0"}),
        (b"uiprobe-exit:0\r", {"output": "uiprobe-exit:0"}),
        (b"\nuiprobe-exit:0", {"output": "uiprobe-exit:0"}),
        (b"", {}),
        (b"   \nuiprobe-exit:0\n", {}),
        (b"uiprobe-exit:256\n", {"output": "uiprobe-exit:256"}),
        (b"uiprobe-exit:00\n", {"output": "uiprobe-exit:00"}),
        (b"uiprobe-exit:-1\n", {"output": "uiprobe-exit:-1"}),
        (b"uiprobe-exit:0\nuiprobe-exit:0\n", {"output": "uiprobe-exit:0"}),
    ],
)
def test_a_raw_reply_that_is_not_a_clean_success_is_stop_failed(
    device, android, fake_adb, answer, extra
):
    android.override(re.compile(r"^am force-stop "), answer)
    before = len(fake_adb.commands)
    with pytest.raises(LaunchFailedError) as info:
        device.stop_app(SHOP)
    assert info.value.details == {"package": SHOP, "reason": "stop_failed", **extra}
    assert _commands(fake_adb)[before:] == [STOP]


@pytest.mark.parametrize(
    "answer",
    [b"uiprobe-exit:0\n", b"uiprobe-exit:0\r\n", b"\nuiprobe-exit:0\r\n\r\n"],
)
def test_a_marker_line_with_its_line_feed_is_a_success(
    device, android, fake_adb, answer
):
    android.override(re.compile(r"^am force-stop "), answer)
    before = len(fake_adb.commands)
    device.stop_app(SHOP)
    assert _commands(fake_adb)[before:] == [STOP]


# --- a transport error ---


def test_a_transport_error_propagates_and_is_not_resent(device, android, fake_adb):
    android.override(re.compile(r"^am force-stop "), Reset())
    with pytest.raises(AdbError):
        device.stop_app(SHOP)
    assert _changing(fake_adb) == [STOP]


# --- the private arguments of the crawl ---


def test_a_send_time_in_the_past_writes_nothing(device, android, fake_adb):
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP, _send_by=_monotonic() - 1.0)
    assert info.value.details["reason"] == SEND_STOPPED
    assert info.value.details["why"] == "time_limit"
    assert _changing(fake_adb) == []
    assert android.stopped == []


def test_an_epoch_that_no_longer_matches_writes_nothing(device, android, fake_adb):
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP, _epoch=device.pin_epoch - 1)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _changing(fake_adb) == []
    assert android.stopped == []


def test_the_approved_epoch_and_a_future_send_time_go_out(device, android, fake_adb):
    device.stop_app(SHOP, _send_by=_monotonic() + 60.0, _epoch=device.pin_epoch)
    assert _changing(fake_adb) == [STOP]
    assert android.stopped == [SHOP]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("_send_by", 5),
        ("_send_by", "5.0"),
        ("_send_by", True),
        ("_epoch", 1.0),
        ("_epoch", "1"),
        ("_epoch", True),
    ],
)
def test_a_private_argument_of_the_wrong_type_is_refused_before_any_contact(
    device, fake_adb, name, value
):
    loose: Any = device.stop_app
    requests = list(fake_adb.requests)
    with pytest.raises(TypeError, match=name):
        loose(SHOP, **{name: value})
    assert fake_adb.requests == requests
    assert fake_adb.commands == []
