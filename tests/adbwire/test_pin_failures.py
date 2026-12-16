"""What a failed or interrupted request does to the pin, with adbwire alone.

A request that did not succeed makes the proof of the device stale, whatever
the error was and whoever swallows it: the next input is refused, and the
next read proves the device again. An interrupt ends the pin. `pin_epoch`
moves on each of these events, so a caller can tell that one happened.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from adbwire import pin
from adbwire.errors import AdbError, AdbServerUnavailableError
from adbwire.select import PIN_NOT_PROVEN, _Dispatch

from .fake_adb_server import Reset
from .pin_device import (
    DEVICE_CHANGED,
    LISTING,
    OTHER_BOOT,
    TRANSPORT,
    Phone,
    Waits,
    before_call,
    pinned,
    raising,
    read,
    refused,
    selected,
    send,
    unpinned,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from .pin_device import BarePin

NEW = TRANSPORT + 1


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


def fail_a_request(device: BarePin, request_of: Callable[[BarePin], str]) -> None:
    """One request fails, and its caller swallows the error."""
    before_call(device, "shell", raising(AdbError("connection closed")))
    with pytest.raises(AdbError, match="connection closed"):
        request_of(device)


def fail_a_read(device: BarePin) -> None:
    """One read fails, and its caller swallows the error."""
    fail_a_request(device, read)


# --- a failed request ---


def test_a_swallowed_failure_then_another_device_ends_the_pin(phone):
    # The same serial on the same number, but another boot.
    device, _ = pinned(phone)
    fail_a_read(device)
    phone.identity = phone.identity._replace(boot_id=OTHER_BOOT)
    phone.mark()
    refused(lambda: send(device), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    refused(lambda: read(device), DEVICE_CHANGED, "came back as another device")
    phone.mark()
    refused(lambda: send(device), DEVICE_CHANGED, "came back as another device")
    assert phone.asked == []


def test_a_swallowed_failure_refuses_the_approved_input_until_a_new_approval(phone):
    device, _ = pinned(phone)
    approved = device.pin_epoch
    fail_a_read(device)
    read(device)  # proves the device again
    phone.mark()
    refused(lambda: send(device, _Dispatch(None, approved)), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING, selected(TRANSPORT)]
    read(device)
    assert send(device, _Dispatch(None, device.pin_epoch)) == "ok\n"


@pytest.mark.parametrize("request_of", [read, send])
@pytest.mark.parametrize("make", [unpinned, lambda phone: pinned(phone)[0]])
def test_a_failed_request_is_counted_pinned_or_not(phone, make, request_of):
    device = make(phone)
    request_of(device)
    assert device._failed_requests == 0
    fail_a_request(device, request_of)
    assert device._failed_requests == 1


def test_a_doubtful_input_needs_a_new_proof(phone):
    # An input whose answer does not say that it worked may have been cut off.
    device, _ = pinned(phone)
    failure = AdbError("no answer")
    send(device)
    assert device._doubt(failure) is failure
    phone.mark()
    refused(lambda: send(device), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    read(device)
    assert device.reconnects == 1
    assert send(device) == "ok\n"


def test_a_doubtful_input_without_a_boot_id_ends_the_pin(phone):
    # Nothing could prove the device again, so the pin does not stay usable.
    phone.hide_boot_id()
    device, _ = pinned(phone)
    send(device)
    device._doubt(AdbError("no answer"))
    phone.mark()
    refused(lambda: send(device), DEVICE_CHANGED, "without a boot id")
    assert phone.asked == []


def test_doubt_on_an_unpinned_device_changes_nothing(phone):
    device = unpinned(phone)
    epoch = device.pin_epoch
    device._doubt(AdbError("no answer"))
    assert device.pin_epoch == epoch


def test_a_held_launch_starts_no_server(phone, processes):
    device = unpinned(phone)
    phone.server.stop()
    device._launch_holds = 1
    with pytest.raises(AdbServerUnavailableError) as caught:
        read(device)
    assert caught.value.details["start_skipped"] == "in_launch"
    device._launch_holds = 0
    with pytest.raises(AdbServerUnavailableError) as caught:
        read(device)
    assert caught.value.details["start_skipped"] != "in_launch"
    assert processes == []


# --- the epoch ---


def _failed_listing(phone: Phone, device: BarePin) -> None:
    del phone
    before_call(device, "devices", raising(AdbError("connection closed")))
    with pytest.raises(AdbError):
        read(device)


def _refused_input(phone: Phone, device: BarePin) -> None:
    phone.listed((NEW, "device"))
    refused(lambda: send(device), PIN_NOT_PROVEN)


def _wait(phone: Phone, device: BarePin) -> None:
    Waits(device, [phone.to_list((TRANSPORT, "device"))])
    phone.listed((TRANSPORT, "offline"))
    read(device)
    assert device.reconnects == 1
    assert device.repins == ()


def _move(phone: Phone, device: BarePin) -> None:
    phone.listed((NEW, "device"))
    read(device)
    assert device.transport_id == NEW


def _failed_pin(phone: Phone, device: BarePin) -> None:
    phone.listed((TRANSPORT, "unauthorized"))
    refused(lambda: read(device), DEVICE_CHANGED)


@pytest.mark.parametrize(
    "event",
    [
        lambda _phone, device: fail_a_read(device),
        _failed_listing,
        _refused_input,
        _wait,
        _move,
        _failed_pin,
    ],
    ids=[
        "failed_request",
        "failed_listing",
        "refused_input",
        "wait",
        "move",
        "failed_pin",
    ],
)
def test_every_event_moves_the_epoch(phone, event):
    device, _ = pinned(phone)
    before = device.pin_epoch
    read(device)
    send(device)
    assert device.pin_epoch == before  # requests that succeed do not
    event(phone, device)
    assert device.pin_epoch > before


def test_a_move_moves_the_epoch_after_the_last_look_of_the_watch(phone):
    # A reader that took the epoch at that look must see that the pin moved.
    device, _ = pinned(phone)
    looked: list[int] = []

    def watch() -> bool:
        looked.append(device.pin_epoch)
        return False

    device.set_pin_watch(watch)
    phone.listed((NEW, "device"))
    read(device)
    assert device.transport_id == NEW
    assert looked[-1] < device.pin_epoch


def test_a_failed_identity_read_moves_the_epoch_before_the_next_look(phone):
    device, _ = pinned(phone)
    looked: list[int] = []

    def watch() -> bool:
        looked.append(device.pin_epoch)
        return False

    device.set_pin_watch(watch)
    phone.identity_replies.append(Reset())
    phone.listed((NEW, "device"))
    read(device)
    assert len(looked) == 3  # at the start, after the failed read, before the move
    assert looked[1] > looked[0]


# --- an interrupt ---


def _at_the_listing(phone, device, waits, monkeypatch) -> Callable[[], object]:
    del phone, waits, monkeypatch
    before_call(device, "devices", raising(KeyboardInterrupt()))
    return lambda: read(device)


def _at_the_request(phone, device, waits, monkeypatch) -> Callable[[], object]:
    del phone, waits, monkeypatch
    before_call(device, "shell", raising(KeyboardInterrupt()))
    return lambda: read(device)


def _at_the_last_check(phone, device, waits, monkeypatch) -> Callable[[], object]:
    del phone, waits
    monkeypatch.setattr(pin, "_monotonic", raising(KeyboardInterrupt()))
    return lambda: send(device, _Dispatch(1.0, None))


def _in_a_pause(phone, device, waits, monkeypatch) -> Callable[[], object]:
    del monkeypatch
    phone.listed()
    waits.changes.append(raising(KeyboardInterrupt()))
    return lambda: read(device)


def _at_the_identity(phone, device, waits, monkeypatch) -> Callable[[], object]:
    del waits, monkeypatch
    phone.listed((NEW, "device"))
    before_call(device, "shell", raising(KeyboardInterrupt()))
    return lambda: read(device)


@pytest.mark.parametrize(
    ("arrange", "why"),
    [
        (_at_the_listing, "interrupted while it was in use"),
        (_at_the_request, "interrupted while it was in use"),
        (_at_the_last_check, "interrupted while it was in use"),
        (_in_a_pause, r"not be proven again \(KeyboardInterrupt\)"),
        (_at_the_identity, r"not be proven again \(KeyboardInterrupt\)"),
    ],
    ids=["listing", "request", "last_check", "pause", "identity"],
)
def test_an_interrupt_fails_the_pin(phone, monkeypatch, arrange, why):
    # Where the exchange stood is not known, so the device is not used again;
    # the interrupt itself comes out as it is.
    device, waits = pinned(phone)
    call = arrange(phone, device, waits, monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        call()
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    for later in (read, send):
        refused(lambda later=later: later(device), DEVICE_CHANGED, why)
    assert phone.asked == []
