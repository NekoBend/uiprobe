"""Tests for launching, stopping and vibrating on a pinned ``Device``.

The device is pinned (``pin=True``) to the transport number the fake adb
server lists. Nothing that changes the device may be written when the pin has
to be proven again, and a launch that already stopped the app says so.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from adbwire.select import PIN_NOT_PROVEN
from stateset import Device
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe.errors import DeviceNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
TRANSPORT = 7
RENUMBERED = 8
SHOP = "com.example.shop"

SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 100), text="Shop"),)),
    Screen("home", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
)


class _Clock:
    """A fake clock that only the pause moves."""

    def __init__(self) -> None:
        self.now = 100.0
        self.pauses: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, vibrator=True
    )


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer) -> Device:
    assert android.serial == SERIAL
    pinned = Device(adb_server=fake_adb.address, pin=True)
    clock = _Clock()
    pinned._clock = clock.monotonic  # the test seam of Device
    pinned._sleep = clock.sleep
    assert pinned.transport_id == TRANSPORT
    return pinned


def _list_as(fake_adb: FakeAdbServer, number: int) -> None:
    """Make the server list the serial under another transport number."""
    fake_adb.devices[:] = [
        {"serial": SERIAL, "state": "device", "transport_id": number}
    ]


def _changing(fake_adb: FakeAdbServer) -> list[str]:
    return [c for _, _, c in fake_adb.commands if c.startswith("am ")]


def _through(fake_adb: FakeAdbServer, number: int, since: int = 0) -> list[str]:
    """The services asked for right after selecting transport `number`."""
    requests = fake_adb.requests[since:]
    selector = f"host:transport-id:{number}"
    return [
        requests[i + 1]
        for i, request in enumerate(requests[:-1])
        if request == selector
    ]


def _after_read(
    monkeypatch: pytest.MonkeyPatch,
    device: Device,
    number: int,
    action: Callable[[], None],
) -> list[str]:
    """Run `action` right after the `number`-th launcher read; return the
    packages read so far."""
    real = device._launcher_activity
    reads: list[str] = []

    def read(package: str, *, strict: bool) -> str:
        activity = real(package, strict=strict)
        reads.append(package)
        if len(reads) == number:
            action()
        return activity

    monkeypatch.setattr(device, "_launcher_activity", read)
    return reads


def _move_the_pin(fake_adb: FakeAdbServer, device: Device) -> Callable[[], None]:
    """A change that moves `pin_epoch`: the transport is renumbered and a read
    follows it (and proves the device on the new number)."""

    def move() -> None:
        before = device.pin_epoch
        _list_as(fake_adb, RENUMBERED)
        device.foreground()
        assert device.pin_epoch != before

    return move


def _spy_on_start(
    monkeypatch: pytest.MonkeyPatch, device: Device
) -> list[BaseException | None]:
    """Record each call of `_start` and the error it raised, if any."""
    real = device._start
    outcomes: list[BaseException | None] = []

    def start(*args: object, **kwargs: object) -> object:
        try:
            result = real(*args, **kwargs)  # ty: ignore[invalid-argument-type]
        except BaseException as error:
            outcomes.append(error)
            raise
        outcomes.append(None)
        return result

    monkeypatch.setattr(device, "_start", start)
    return outcomes


# --- the pin moves during the launcher read before the start ---


@pytest.mark.parametrize("restart", [False, True])
def test_a_pin_that_moves_during_the_first_read_sends_no_am_command(
    device, android, fake_adb, monkeypatch, restart
):
    reads = _after_read(monkeypatch, device, 1, _move_the_pin(fake_adb, device))
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert "force_stopped" not in info.value.details
    assert reads == [SHOP]
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- the pin moves after the force-stop ---


def test_a_pin_that_moves_during_the_second_read_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    reads = _after_read(monkeypatch, device, 2, _move_the_pin(fake_adb, device))
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert reads == [SHOP, SHOP]
    assert starts == []  # refused after the read, before the start
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


def test_a_transport_renumbered_by_the_stop_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    def stop_then_renumber(command: str) -> bytes:
        answer = android._shell(command)
        _list_as(fake_adb, RENUMBERED)
        return answer

    android.override(re.compile(r"^am force-stop "), stop_then_renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert starts == []
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]
    assert _through(fake_adb, RENUMBERED) == []


def test_a_transport_renumbered_before_the_start_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    def renumber() -> None:
        _list_as(fake_adb, RENUMBERED)

    reads = _after_read(monkeypatch, device, 2, renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert reads == [SHOP, SHOP]  # both reads were fine; the start was refused
    assert starts == [info.value]  # raised by the start itself
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]
    assert _through(fake_adb, RENUMBERED) == []


def test_a_transport_renumbered_before_a_start_without_restart_claims_no_stop(
    device, android, fake_adb, monkeypatch
):
    def renumber() -> None:
        _list_as(fake_adb, RENUMBERED)

    _after_read(monkeypatch, device, 1, renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP)
    assert len(starts) == 1
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert "force_stopped" not in info.value.details
    assert "force-stopped" not in str(info.value)
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- a renumbered transport ---


def test_stop_app_writes_nothing_to_a_renumbered_transport(device, android, fake_adb):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.stopped == []


@pytest.mark.parametrize("restart", [False, True])
def test_launch_writes_nothing_to_a_renumbered_transport(
    device, android, fake_adb, restart
):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.stopped == []
    assert _changing(fake_adb) == []


def test_vibrate_writes_nothing_to_a_renumbered_transport(device, android, fake_adb):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.vibrate(100)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.inputs == []


def test_the_calls_go_through_once_a_read_proved_the_new_transport(
    device, android, fake_adb
):
    _list_as(fake_adb, RENUMBERED)
    device.foreground()  # proves the device on the new number
    device.stop_app(SHOP)
    device.vibrate(100)
    assert android.stopped == [SHOP]
    assert [i.kind for i in android.inputs] == ["vibrate"]
