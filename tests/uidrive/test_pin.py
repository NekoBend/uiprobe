"""Input of a pinned ``uidrive.Device`` whose transport number changed.

adbwire's own tests check the pin with a bare device. These check that every
input method goes through it as a request that changes the device: it never
follows the device to a new transport number by itself, goes out again once a
read has proven the device there, and is not sent at all when the device
cannot be proven.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

import pytest

from adbwire.errors import InputFailedError
from adbwire.pin import MAX_RECONNECTS, SEND_STOPPED
from adbwire.select import PIN_NOT_PROVEN
from tests.fake_device import El, FakeAndroid, Screen
from tests.pin_requests import IDENTITY, LISTING, through, violations
from uidrive import Device
from uiprobe.errors import DeviceNotFoundError, DeviceOfflineError

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
TRANSPORT = 7
RENUMBERED = 8
OTHER_BOOT = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 640), text="Shop", go="main"),)),
)

# Every method that sends one input without reading the device first.
SENDS: dict[str, Callable[[Device], object]] = {
    "tap": lambda d: d.tap((50, 60)),
    "long_tap": lambda d: d.tap((50, 60), long=True),
    "swipe": lambda d: d.swipe((50, 300), (50, 100)),
    "scroll": lambda d: d.scroll("up"),
    "key": lambda d: d.key("back"),
    "type_text": lambda d: d.type_text("abc"),
    "wheel": lambda d: d._wheel_scroll((50, 60), 1),
}
each_send = pytest.mark.parametrize("send", SENDS.values(), ids=SENDS)


class Waits:
    """The device's clock and pause; no test here really waits."""

    def __init__(self, device: Device, *changes: Callable[[], None]) -> None:
        self.now = 100.0
        self.pauses: list[float] = []
        self.changes = list(changes)
        device._clock = self.clock  # the test seam of Device
        device._sleep = self.sleep

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds
        if self.changes:
            self.changes.pop(0)()


def list_as(fake_adb: FakeAdbServer, number: int, state: str = "device") -> None:
    fake_adb.devices[:] = [{"serial": SERIAL, "state": state, "transport_id": number}]


def refused(send: Callable[[Device], object], device: Device, reason: str) -> None:
    with pytest.raises(DeviceNotFoundError) as caught:
        send(device)
    details = caught.value.details
    if details.get("command") == "type" and reason == "device_changed":
        # `type_text` words its errors itself and leaves this reason out.
        assert (details["pieces_done"], "reason" in details) == (0, False)
        return
    assert details["reason"] == reason


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb,
        SERIAL,
        SCREENS,
        start="main",
        transport_id=TRANSPORT,
        general_swipes=True,
        wheel=True,
    )


def pinned(fake_adb: FakeAdbServer) -> Device:
    """A pinned device that has read the screen once (`scroll` needs that)."""
    device = Device(adb_server=fake_adb.address, pin=True)
    Waits(device)
    device.dump()
    assert device.transport_id == TRANSPORT
    return device


@each_send
def test_an_input_goes_to_a_new_number_only_after_a_read_proved_it(
    fake_adb, android, send
) -> None:
    device = pinned(fake_adb)
    waits = Waits(device)
    list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    for _ in range(2):  # refused again until a read
        refused(send, device, PIN_NOT_PROVEN)
    assert waits.pauses == []
    assert device.repins == ()
    assert fake_adb.requests[since:] == [LISTING, LISTING]
    assert android.inputs == []
    # The next read proves the device on the new number; inputs go again.
    assert device.foreground() == SHOP
    assert violations(fake_adb.requests[since:], RENUMBERED) == []
    since = len(fake_adb.requests)
    send(device)
    assert len(android.inputs) == 1
    assert violations(fake_adb.requests[since:], RENUMBERED, proven=True) == []
    [service] = through(fake_adb.requests[since:], RENUMBERED)
    assert service.startswith("shell:input ")


def test_scroll_display_reads_the_display_and_so_proves_the_device(
    fake_adb, android
) -> None:
    device = pinned(fake_adb)
    list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    device.scroll_display("up")
    assert violations(fake_adb.requests[since:], RENUMBERED) == []
    services = through(fake_adb.requests[since:], RENUMBERED)
    assert services[0] == IDENTITY
    assert services[-1].startswith("shell:input swipe ")
    assert len(android.inputs) == 1


def test_scroll_display_sends_nothing_to_another_device(fake_adb, android) -> None:
    device = pinned(fake_adb)
    list_as(fake_adb, RENUMBERED)
    android.boot_id = OTHER_BOOT
    since = len(fake_adb.requests)
    refused(lambda d: d.scroll_display("up"), device, "device_changed")
    assert violations(fake_adb.requests[since:], RENUMBERED, same=False) == []
    assert through(fake_adb.requests[since:], RENUMBERED) == [IDENTITY]
    assert android.inputs == []


@each_send
def test_no_input_goes_out_when_the_device_behind_the_number_is_another(
    fake_adb, android, send
) -> None:
    device = pinned(fake_adb)
    list_as(fake_adb, RENUMBERED)
    android.boot_id = OTHER_BOOT
    since = len(fake_adb.requests)
    refused(lambda d: d.foreground(), device, "device_changed")
    assert violations(fake_adb.requests[since:], RENUMBERED, same=False) == []
    list_as(fake_adb, TRANSPORT)  # listed as before: the failure is kept
    since = len(fake_adb.requests)
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == []
    assert android.inputs == []


@each_send
def test_without_a_boot_id_a_new_number_ends_the_pin(fake_adb, android, send) -> None:
    android.boot_id = None
    device = pinned(fake_adb)
    assert not device.can_repin
    list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == [LISTING]
    list_as(fake_adb, TRANSPORT)
    since = len(fake_adb.requests)
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == []
    assert android.inputs == []


@each_send
def test_without_a_boot_id_an_input_goes_to_the_pinned_number(
    fake_adb, android, send
) -> None:
    android.boot_id = None
    device = pinned(fake_adb)
    since = len(fake_adb.requests)
    send(device)
    assert violations(fake_adb.requests[since:], TRANSPORT, proven=True) == []
    assert len(through(fake_adb.requests[since:], TRANSPORT)) == 1
    assert len(android.inputs) == 1


def _lose_one_read(device: Device, monkeypatch: pytest.MonkeyPatch) -> None:
    """One read fails as it does when the device drops out."""
    original = device._client.shell

    def shell(serial: str, command: str, **kwargs: object) -> bytes:
        if command == "wm size":
            raise DeviceOfflineError("device offline", details={"serial": serial})
        return original(serial, command, **kwargs)  # ty: ignore[invalid-argument-type]

    with monkeypatch.context() as patch:
        patch.setattr(device._client, "shell", shell)
        with pytest.raises(DeviceOfflineError):
            device._shell("wm size", read_only=True)


@each_send
def test_an_input_after_a_failed_request_waits_for_a_new_proof(
    fake_adb, android, monkeypatch, send
) -> None:
    device = pinned(fake_adb)
    since = len(fake_adb.requests)
    _lose_one_read(device, monkeypatch)
    refused(send, device, PIN_NOT_PROVEN)
    assert android.inputs == []
    assert fake_adb.requests[since:] == [LISTING, LISTING]
    assert device.foreground() == SHOP
    send(device)
    assert violations(fake_adb.requests[since:], TRANSPORT) == []
    assert len(android.inputs) == 1


# What the device answers to an input that it may or may not have carried out,
# and the reason that the error names.
UNCERTAIN: dict[str, tuple[dict[str, Any], str]] = {
    "no_marker": ({"marker": False}, "no_exit_status"),
    "status": ({"status": 1}, "exit_status"),
    "other_output": ({"output": "Error: boom\n"}, "unexpected_output"),
}


@each_send
@pytest.mark.parametrize(("answer", "reason"), UNCERTAIN.values(), ids=UNCERTAIN)
@pytest.mark.parametrize("same", [True, False], ids=["same", "other"])
def test_an_input_without_a_reported_success_is_followed_by_a_proof(
    fake_adb, android, send, answer, reason, same
) -> None:
    device = pinned(fake_adb)
    android.answer_input(**answer)
    since = len(fake_adb.requests)
    with pytest.raises(InputFailedError) as caught:
        send(device)
    assert caught.value.details["reason"] == reason
    assert len(android.inputs) == 1
    asked = fake_adb.requests[since:]
    assert violations(asked, TRANSPORT, proven=True) == []
    # From here on the proof is stale, also for the input method itself.
    since += [r.startswith("shell:input ") for r in asked].index(True) + 1
    android.answer_input()
    if not same:
        android.boot_id = OTHER_BOOT
    for again in (send, SENDS["key"]):
        refused(again, device, PIN_NOT_PROVEN)
    assert fake_adb.requests[since:] == [LISTING, LISTING]
    if same:
        assert device.foreground() == SHOP
        send(device)
        assert violations(fake_adb.requests[since:], TRANSPORT) == []
        assert len(android.inputs) == 2
        return
    refused(lambda d: d.foreground(), device, "device_changed")
    assert violations(fake_adb.requests[since:], TRANSPORT, same=False) == []
    since = len(fake_adb.requests)
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == []
    assert len(android.inputs) == 1


@each_send
def test_without_a_boot_id_a_failed_request_ends_the_pin(
    fake_adb, android, monkeypatch, send
) -> None:
    android.boot_id = None
    device = pinned(fake_adb)
    since = len(fake_adb.requests)
    _lose_one_read(device, monkeypatch)
    assert fake_adb.requests[since:] == [LISTING]  # before the read that failed
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == [LISTING]  # not even the list is read again
    assert android.inputs == []


@each_send
def test_an_input_after_the_last_reconnect_fails_the_pin(
    fake_adb, android, send
) -> None:
    device = pinned(fake_adb)
    for _ in range(MAX_RECONNECTS):
        Waits(device, lambda: list_as(fake_adb, TRANSPORT))
        list_as(fake_adb, TRANSPORT, "offline")
        since = len(fake_adb.requests)
        device.foreground()
        assert violations(fake_adb.requests[since:], TRANSPORT) == []
    list_as(fake_adb, TRANSPORT, "offline")
    since = len(fake_adb.requests)
    refused(send, device, "device_changed")
    list_as(fake_adb, TRANSPORT)
    refused(send, device, "device_changed")
    assert fake_adb.requests[since:] == [LISTING]
    assert android.inputs == []


@each_send
def test_a_first_pin_that_failed_keeps_every_input_off_the_device(
    fake_adb, android, send
) -> None:
    device = Device(adb_server=fake_adb.address)
    device.dump()
    list_as(fake_adb, TRANSPORT, "offline")
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError):
        device.pin_transport()
    list_as(fake_adb, TRANSPORT)
    with pytest.raises(DeviceNotFoundError):
        send(device)
    assert fake_adb.requests[since:] == [LISTING]  # of the pin that failed
    assert android.inputs == []


# tap, key and the wheel take what a crawl approved: the epoch of its proof and
# the time by which the input has to go out.
APPROVED: dict[str, Callable[..., object]] = {
    "tap": lambda d, **kw: d.tap((50, 60), **kw),
    "key": lambda d, **kw: d.key("back", **kw),
    "wheel": lambda d, **kw: d._wheel_scroll((50, 60), 1, **kw),
}


@pytest.mark.parametrize("send", APPROVED.values(), ids=APPROVED)
def test_an_input_is_held_to_the_proof_and_the_time_it_was_approved_with(
    fake_adb, android, monkeypatch, send
) -> None:
    device = pinned(fake_adb)
    monkeypatch.setattr("adbwire.pin._monotonic", lambda: 100.0)
    approved = device.pin_epoch
    list_as(fake_adb, RENUMBERED)
    marks = [len(fake_adb.requests)]
    device.foreground()  # proven again, which is another epoch
    marks.append(len(fake_adb.requests))
    refused(lambda d: send(d, _epoch=approved), device, PIN_NOT_PROVEN)
    device.foreground()
    marks.append(len(fake_adb.requests))
    refused(lambda d: send(d, _send_by=99.0), device, SEND_STOPPED)
    assert android.inputs == []
    device.foreground()
    send(device, _epoch=device.pin_epoch, _send_by=101.0)
    assert len(android.inputs) == 1
    # Each refusal took the proof away, so each part has one of its own.
    for start, end in itertools.pairwise([*marks, len(fake_adb.requests)]):
        assert violations(fake_adb.requests[start:end], RENUMBERED) == []
