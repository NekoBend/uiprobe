"""The wait for a pinned device that is away, with adbwire alone: its
deadline, its pauses and the watch that can end it.

The adb server's listing is read until the device is back or `REPIN_WAIT`
seconds have passed on the device's clock. The deadline and the watch are
asked again wherever something in between can have taken time. A wait that
ends without the device fails the pin for good.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from adbwire.pin import PIN_WAIT_STOPPED, REPIN_POLL, REPIN_WAIT

from .pin_device import (
    DEVICE_CHANGED,
    IDENTITY_REQUEST,
    LISTING,
    OTHER_SERIAL,
    READ_REQUEST,
    SERIAL,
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
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

NEW = TRANSPORT + 1


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


def answering(answers: Sequence[bool]) -> Callable[[], bool]:
    """A watch that gives `answers` in turn; it must not be asked more often."""
    left = list(answers)
    return lambda: left.pop(0)


def waited_until_the_deadline(waits: Waits, start: float) -> None:
    """The pauses of a wait that ended at the deadline: each one a full poll,
    the last one possibly shorter, and the clock exactly `REPIN_WAIT` on."""
    *full, last = waits.pauses
    assert set(full) <= {REPIN_POLL}
    assert 0 < last <= REPIN_POLL
    assert waits.now == pytest.approx(start + REPIN_WAIT)


# --- the deadline ---


@pytest.mark.parametrize(
    "away", [[], [(TRANSPORT, "offline")]], ids=["gone", "offline"]
)
def test_a_device_that_does_not_come_back_ends_after_the_wait(phone, away):
    device, waits = pinned(phone)
    start = waits.now
    phone.listed(*away)
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    waited_until_the_deadline(waits, start)
    assert set(phone.asked) == {LISTING}
    assert device.transport_id == TRANSPORT
    phone.listed((TRANSPORT, "device"))  # too late
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert phone.asked == []


def test_no_probe_starts_at_the_deadline(phone):
    # The wait's own listing took all the time: the device it shows is not
    # asked any more.
    device, waits = pinned(phone)

    def slow() -> None:
        waits.now += REPIN_WAIT

    before_call(device, "devices", slow, skip=1)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert phone.asked == [LISTING, LISTING]


def test_an_identity_that_answers_after_the_deadline_moves_nothing(phone):
    device, waits = pinned(phone)

    def late(command: str) -> bytes:
        del command
        waits.now += REPIN_WAIT
        return phone.identity_bytes()  # the right device, too late

    phone.identity_replies.append(late)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert phone.asked == [LISTING, LISTING, selected(NEW), IDENTITY_REQUEST]
    assert device.transport_id == TRANSPORT
    assert device.repins == ()


def test_a_watch_that_uses_up_the_time_ends_the_wait_without_a_listing(phone):
    device, waits = pinned(phone)

    def slow() -> bool:
        waits.now += REPIN_WAIT
        return False

    device.set_pin_watch(slow)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert phone.asked == [LISTING]  # the one that found the number gone


def test_a_watch_that_uses_up_the_time_before_the_move_ends_the_wait(phone):
    # The second look comes after the identity was read: if it takes the rest
    # of the time, the device is not moved and nothing is read through it.
    device, waits = pinned(phone)
    looks: list[int] = []

    def watch() -> bool:
        looks.append(0)
        if len(looks) == 2:
            waits.now += REPIN_WAIT
        return False

    device.set_pin_watch(watch)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert len(looks) == 2
    assert phone.asked == [LISTING, LISTING, selected(NEW), IDENTITY_REQUEST]
    assert READ_REQUEST not in phone.asked
    assert device.transport_id == TRANSPORT
    assert device.repins == ()


def test_an_entry_of_another_serial_is_not_a_candidate(phone):
    # Only another device is listed on a new number while the wait is on; the
    # pinned device is followed to the number it comes back on.
    device, waits = pinned(phone, phone.to_list((NEW + 1, "device")))
    phone.listed((NEW, "device", OTHER_SERIAL))
    assert read(device) == "ok\n"
    assert device.transport_id == NEW + 1
    assert device.repins == ((TRANSPORT, NEW + 1),)
    assert waits.pauses == [REPIN_POLL]
    assert selected(NEW) not in phone.asked


def test_the_last_pause_ends_at_the_deadline(phone):
    # The first look takes part of a poll, so the pauses do not fit exactly.
    device, waits = pinned(phone)
    start = waits.now
    delays = [REPIN_POLL * 0.5]

    def slow_once() -> bool:
        waits.now += delays.pop() if delays else 0.0
        return False

    device.set_pin_watch(slow_once)
    phone.listed()
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    assert waits.pauses[-1] == pytest.approx(REPIN_POLL * 0.5)
    assert waits.now == pytest.approx(start + REPIN_WAIT)


def test_a_ready_entry_without_a_number_is_not_used(phone):
    device, waits = pinned(phone)
    start = waits.now
    phone.server.devices[:] = [{"serial": SERIAL, "state": "device"}]
    refused(lambda: read(device), DEVICE_CHANGED, "did not come back")
    waited_until_the_deadline(waits, start)
    assert set(phone.asked) == {LISTING}


# --- the watch ---


@pytest.mark.parametrize(
    ("answers", "pauses", "listings"),
    [((True,), [], 1), ((False, True), [REPIN_POLL], 2)],
    ids=["first_look", "second_look"],
)
def test_the_watch_ends_the_wait(phone, answers, pauses, listings):
    device, waits = pinned(phone)
    device.set_pin_watch(answering(answers))
    phone.listed()
    refused(lambda: read(device), PIN_WAIT_STOPPED)
    assert waits.pauses == pauses
    assert phone.asked == [LISTING] * listings


def test_the_watch_is_asked_again_before_the_move(phone):
    device, _ = pinned(phone)
    device.set_pin_watch(answering([False, True]))  # yes after the identity read
    phone.listed((NEW, "device"))
    refused(lambda: read(device), PIN_WAIT_STOPPED)
    assert phone.asked == [LISTING, LISTING, selected(NEW), IDENTITY_REQUEST]
    assert device.transport_id == TRANSPORT
    assert device.repins == ()


def test_a_stopped_wait_is_kept_when_the_device_comes_back(phone):
    # A caller may swallow the error; the device is on its number again.
    device, _ = pinned(phone)
    device.set_pin_watch(answering([True]))
    phone.listed()
    refused(lambda: read(device), PIN_WAIT_STOPPED)
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    for call in (read, send):
        refused(lambda call=call: call(device), PIN_WAIT_STOPPED)
    assert phone.asked == []


@pytest.mark.parametrize("request_of", [read, send])
def test_a_request_from_the_watch_asks_nothing_and_fails_the_pin(phone, request_of):
    # The watch swallows the refusal and says "go on"; the wait ends all the
    # same, before it reads the listing.
    device, waits = pinned(phone)
    epochs: list[int] = []

    def ask() -> bool:
        before = list(phone.asked)
        epochs.append(device.pin_epoch)
        refused(lambda: request_of(device), DEVICE_CHANGED, "during a proof")
        epochs.append(device.pin_epoch)
        assert phone.asked == before
        return False

    device.set_pin_watch(ask)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "during a proof")
    assert phone.asked == [LISTING]
    assert epochs[1] > epochs[0]  # at once, not only when the wait ends
    assert device.reconnects == 1
    assert waits.pauses == []
    assert device.transport_id == TRANSPORT


def test_a_watch_that_raises_fails_the_pin(phone):
    device, _ = pinned(phone)
    device.set_pin_watch(raising(ValueError("the watch broke")))  # ty: ignore[invalid-argument-type]
    phone.listed((NEW, "device"))
    with pytest.raises(ValueError, match="the watch broke"):
        read(device)
    assert phone.asked == [LISTING]
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, r"not be proven again \(ValueError\)")
    assert phone.asked == []


def test_set_pin_watch_takes_a_callable_or_none(phone):
    device, _ = pinned(phone)
    loose: Any = device
    assert device.pin_watch is None
    watch = answering([True])
    device.set_pin_watch(watch)
    assert device.pin_watch is watch
    with pytest.raises(TypeError, match="watch must be callable or None"):
        loose.set_pin_watch("yes")
    assert device.pin_watch is watch
    device.set_pin_watch(None)
    assert device.pin_watch is None
    phone.listed((NEW, "device"))
    assert read(device) == "ok\n"  # the watch that says stop is gone
