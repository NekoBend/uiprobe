"""Reads of a pinned ``uiprobe.Device``, and `Device.check_pin`.

adbwire's own tests check the pin with a bare device. These check that the
reads of uiprobe's `Device` go through it: a read follows the same device to a
new transport number, only after the identity was read there, and no read goes
to a device that is not proven to be the same.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from adbwire.pin import PIN_WAIT_STOPPED, REPIN_POLL
from tests.fake_device import El, FakeAndroid, Screen
from tests.pin_requests import IDENTITY, LISTING, through, violations
from uiprobe import Device
from uiprobe.errors import AdbError, DeviceNotFoundError, DeviceOfflineError
from uiprobe.model import Screen as ReadScreen

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
TRANSPORT = 7
RENUMBERED = 8
OTHER_BOOT = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
# What `check_pin` asks for, and nothing else.
CHECK = [LISTING, f"host:transport-id:{TRANSPORT}", IDENTITY]
SCREENS = (Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 100), text="Shop"),)),)


class Waits:
    """The device's clock and pause: each pause runs the next change."""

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


def list_as(fake_adb: FakeAdbServer, *entries: tuple[int, str]) -> None:
    """Make the server list `SERIAL` under each (transport number, state)."""
    fake_adb.devices[:] = [
        {"serial": SERIAL, "state": state, "transport_id": number}
        for number, state in entries
    ]


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", transport_id=TRANSPORT)


def pinned(fake_adb: FakeAdbServer, *changes: Callable[[], None]) -> Device:
    device = Device(adb_server=fake_adb.address, pin=True)
    Waits(device, *changes)
    assert device.transport_id == TRANSPORT
    return device


READS: dict[str, Callable[[Device], object]] = {
    "api_level": lambda d: d.api_level(),
    "diagnose_tap_window": lambda d: d.diagnose_tap_window(),
    "display_for_image": lambda d: d.display_for_image(320, 640),
    "dump": lambda d: d.dump(),
    "focused_window": lambda d: d.focused_window(),
    "foreground": lambda d: d.foreground(),
    "home_package": lambda d: d.home_package(),
    "identity": lambda d: d.identity(),
    "is_emulator": lambda d: d.is_emulator(),
    "keyboard_shown": lambda d: d.keyboard_shown(),
    "launcher_activity": lambda d: d.launcher_activity(SHOP),
    "package_uid": lambda d: d.package_uid(SHOP),
    "screenshot": lambda d: d.screenshot(),
    "window_at": lambda d: d.window_at((10, 10)),
}
# The readers that say "unknown" when their request failed.
SWALLOWING = {"api_level", "display_for_image"}


def comparable(found: object) -> object:
    """What a read returned, without the time a dump was taken at."""
    if isinstance(found, ReadScreen):
        return dataclasses.replace(found, captured_at=datetime(2026, 1, 1, tzinfo=UTC))
    return found


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize("read", READS.values(), ids=READS)
def test_a_read_follows_the_device_after_its_identity_was_read(fake_adb, read) -> None:
    before = read(pinned(fake_adb))
    device = pinned(fake_adb)
    list_as(fake_adb, (RENUMBERED, "device"))
    since = len(fake_adb.requests)
    found = read(device)
    assert violations(fake_adb.requests[since:], RENUMBERED) == []
    services = through(fake_adb.requests[since:], RENUMBERED)
    assert services[0] == IDENTITY
    assert len(services) > 1  # the read itself, after the proof
    assert device.repins == ((TRANSPORT, RENUMBERED),)
    assert found is not None
    assert comparable(found) == comparable(before)


@pytest.mark.parametrize(("name", "read"), READS.items(), ids=READS)
@pytest.mark.parametrize("boot_id", [OTHER_BOOT, None], ids=["other", "unreadable"])
def test_no_read_goes_to_a_device_that_is_not_proven(
    fake_adb, android, name, read, boot_id
) -> None:
    device = pinned(fake_adb)
    android.boot_id = boot_id
    list_as(fake_adb, (RENUMBERED, "device"))
    since = len(fake_adb.requests)
    if name in SWALLOWING:
        assert read(device) is None
    else:
        with pytest.raises(DeviceNotFoundError) as refused:
            read(device)
        assert refused.value.details["reason"] == "device_changed"
    asked = fake_adb.requests[since:]
    assert violations(asked, RENUMBERED, same=False) == []
    assert set(through(asked, RENUMBERED)) == {IDENTITY}
    assert device.transport_id == TRANSPORT
    # The failure is kept, also when the device is listed as before.
    list_as(fake_adb, (TRANSPORT, "device"))
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as caught:
        device.foreground()
    assert caught.value.details["reason"] == "device_changed"
    assert fake_adb.requests[since:] == []


def test_a_device_pinned_without_a_boot_id_is_not_followed(fake_adb, android) -> None:
    android.boot_id = None
    device = pinned(fake_adb)
    assert not device.can_repin
    assert device.foreground() == SHOP
    list_as(fake_adb, (RENUMBERED, "device"))
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as caught:
        device.foreground()
    assert caught.value.details["reason"] == "device_changed"
    assert fake_adb.requests[since:] == [LISTING]


@pytest.mark.usefixtures("android")
def test_a_read_waits_for_a_device_that_is_away(fake_adb) -> None:
    device = pinned(fake_adb)
    waits = Waits(
        device,
        lambda: list_as(fake_adb),
        lambda: list_as(fake_adb, (RENUMBERED, "device")),
    )
    list_as(fake_adb, (TRANSPORT, "offline"))
    since = len(fake_adb.requests)
    assert device.keyboard_shown() is False
    assert violations(fake_adb.requests[since:], RENUMBERED) == []
    assert waits.pauses == [REPIN_POLL, REPIN_POLL]
    assert device.repins == ((TRANSPORT, RENUMBERED),)


@pytest.mark.usefixtures("android")
def test_the_watch_ends_the_wait_of_a_read(fake_adb) -> None:
    device = pinned(fake_adb)
    device.set_pin_watch(lambda: True)
    list_as(fake_adb)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as caught:
        device.foreground()
    assert caught.value.details["reason"] == PIN_WAIT_STOPPED
    assert fake_adb.requests[since:] == [LISTING]


@pytest.mark.parametrize("same", [True, False], ids=["same", "other"])
def test_a_failure_that_the_dump_swallows_is_followed_by_a_proof(
    fake_adb, android, monkeypatch, same
) -> None:
    # The dump goes on when its temporary file cannot be removed. That request
    # failed all the same, so the next one proves the device first.
    device = pinned(fake_adb)
    original = device._client.shell
    failed_at: list[int] = []

    def shell(serial: str, command: str, **kwargs: object) -> bytes:
        if command.startswith("rm -f "):
            if not same:
                android.boot_id = OTHER_BOOT
            failed_at.append(len(fake_adb.requests))
            raise DeviceOfflineError("device offline", details={"serial": serial})
        return original(serial, command, **kwargs)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(device._client, "shell", shell)
    start = len(fake_adb.requests)
    assert device.dump().package == SHOP
    [since] = failed_at
    assert violations(fake_adb.requests[start:since], TRANSPORT, proven=True) == []
    if same:
        assert device.foreground() == SHOP
        assert violations(fake_adb.requests[since:], TRANSPORT) == []
        assert through(fake_adb.requests[since:], TRANSPORT)[0] == IDENTITY
        return
    with pytest.raises(DeviceNotFoundError) as caught:
        device.foreground()
    assert caught.value.details["reason"] == "device_changed"
    assert violations(fake_adb.requests[since:], TRANSPORT, same=False) == []
    assert through(fake_adb.requests[since:], TRANSPORT) == [IDENTITY]


# --- check_pin ---


@pytest.mark.usefixtures("android")
def test_check_pin_reads_the_identity_and_nothing_else(fake_adb) -> None:
    device = pinned(fake_adb)
    epoch = device.pin_epoch
    since = len(fake_adb.requests)
    device.check_pin(emulator=True)
    assert fake_adb.requests[since:] == CHECK
    assert device.pin_epoch == epoch


def test_check_pin_sees_another_device_on_the_same_number(fake_adb, android) -> None:
    # Nothing failed and the listing is unchanged: only this check sees it.
    device = pinned(fake_adb)
    android.boot_id = OTHER_BOOT
    assert device.foreground() == SHOP
    epoch = device.pin_epoch
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError, match="is not the one that") as caught:
        device.check_pin(emulator=True)
    assert caught.value.details == {"serial": SERIAL, "reason": "device_changed"}
    assert device.pin_epoch > epoch
    with pytest.raises(DeviceNotFoundError):  # the failure is kept
        device.foreground()
    assert fake_adb.requests[since:] == CHECK


def test_a_boot_id_that_can_no_longer_be_read_is_a_change(fake_adb, android) -> None:
    device = pinned(fake_adb)
    android.boot_id = None
    with pytest.raises(DeviceNotFoundError) as caught:
        device.check_pin(emulator=True)
    assert caught.value.details["reason"] == "device_changed"


def test_a_boot_id_readable_only_later_keeps_the_check_of_the_rest(
    fake_adb, android
) -> None:
    android.boot_id = None
    device = pinned(fake_adb)
    android.boot_id = OTHER_BOOT
    device.check_pin(emulator=True)  # the three other fields still match
    assert not device.can_repin
    android.props["ro.build.fingerprint"] = "other/build:1"
    with pytest.raises(DeviceNotFoundError):
        device.check_pin(emulator=True)


def test_check_pin_can_ask_for_an_emulator(fake_adb, android) -> None:
    android.props["ro.kernel.qemu"] = ""
    device = pinned(fake_adb)
    device.check_pin(emulator=False)
    with pytest.raises(DeviceNotFoundError) as caught:
        device.check_pin(emulator=True)
    assert caught.value.details["reason"] == "device_changed"


@pytest.mark.usefixtures("android")
def test_check_pin_needs_a_pin_and_a_bool(fake_adb) -> None:
    device = Device(adb_server=fake_adb.address)
    since = len(fake_adb.requests)
    with pytest.raises(AdbError, match="the transport is not pinned"):
        device.check_pin(emulator=True)
    with pytest.raises(TypeError, match="emulator must be a bool, not str"):
        device.check_pin(emulator="yes")  # ty: ignore[invalid-argument-type]
    assert fake_adb.requests[since:] == []


@pytest.mark.usefixtures("android")
def test_an_interrupt_during_check_pin_ends_the_pin(fake_adb, monkeypatch) -> None:
    device = pinned(fake_adb)
    epoch = device.pin_epoch

    def interrupted() -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(device, "identity", interrupted)
    since = len(fake_adb.requests)
    with pytest.raises(KeyboardInterrupt):
        device.check_pin(emulator=True)
    assert device.pin_epoch > epoch
    with pytest.raises(DeviceNotFoundError):
        device.foreground()
    assert fake_adb.requests[since:] == []
