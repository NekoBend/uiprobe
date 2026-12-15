"""Requests that change the pinned device, with adbwire alone.

A changing shell request goes out only when the pinned number is listed,
ready, for the serial and nothing happened since the device was last proven.
It never follows the device and never waits; a caller of `_call` can allow
that. Right before it is written, on the connection that selected the device,
the epoch and the time limit its caller approved are compared once more.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

import pytest

from adbwire import pin
from adbwire.errors import DeviceNotFoundError
from adbwire.pin import MAX_RECONNECTS, SEND_STOPPED
from adbwire.select import PIN_NOT_PROVEN, _Dispatch

from .pin_device import (
    DEVICE_CHANGED,
    IDENTITY_REQUEST,
    INPUT,
    INPUT_REQUEST,
    LISTING,
    OTHER_SERIAL,
    READ,
    READ_REQUEST,
    SERIAL,
    TRANSPORT,
    BarePin,
    Phone,
    Waits,
    before_call,
    pinned,
    read,
    refused,
    selected,
    send,
)

if TYPE_CHECKING:
    from collections.abc import Callable

NEW = TRANSPORT + 1
# The start of the vibrate script, written out (an entry of the fixed floor).
VIBRATE_START = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


class DeclaringPin(BarePin):
    """A device whose class declares one more command that changes it."""

    _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = ("svc power ",)


# --- it never follows ---


# The commands that change the device, and how a caller may mark them: the mark
# does not help.
CHANGING_COMMANDS = [
    pytest.param("input tap 1 2", {"read_only": True}, id="input"),
    pytest.param("monkey -p pkg 1", {"read_only": True}, id="monkey"),
    pytest.param("am force-stop pkg", {"read_only": True}, id="am"),
    pytest.param(VIBRATE_START + "x", {"read_only": True}, id="vibrate"),
    pytest.param("svc power off", {"read_only": True}, id="declared"),  # by the class
    pytest.param(READ, {}, id="unmarked"),  # not marked as a read
]


@pytest.mark.parametrize(
    "entries",
    [[(NEW, "device")], [(TRANSPORT, "offline")], []],
    ids=["renumbered", "offline", "gone"],
)
@pytest.mark.parametrize(
    ("command", "marks"),
    [
        *CHANGING_COMMANDS,
        # A read that must not move.
        pytest.param(READ, {"read_only": True, "strict": True}, id="strict_read"),
    ],
)
def test_a_request_that_changes_the_device_never_follows(
    fake_adb, entries, command, marks
):
    phone = Phone(fake_adb, commands=(command,))
    device = DeclaringPin(adb_server=fake_adb.address, pin=True)
    waits = Waits(device, [])
    phone.mark()
    phone.listed(*entries)
    refused(lambda: device._shell_text(command, **marks), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    assert waits.pauses == []
    assert device.transport_id == TRANSPORT
    assert (device.repins, device.reconnects) == ((), 0)
    assert device._broken is None  # the pin is kept


def test_a_refused_input_keeps_the_pin_and_goes_after_a_proof(phone):
    device, _ = pinned(phone)
    phone.listed((NEW, "device"))
    refused(lambda: send(device), PIN_NOT_PROVEN, "nothing was sent")
    assert phone.asked == [LISTING]
    assert read(device) == "ok\n"  # proves the device on the new number
    phone.mark()
    assert send(device) == "ok\n"
    assert phone.asked == [LISTING, selected(NEW), INPUT_REQUEST]


def test_a_refused_input_is_refused_again_until_a_read(phone):
    # The listing is fine again, but the device was away in between.
    device, _ = pinned(phone)
    phone.listed((TRANSPORT, "offline"))
    refused(lambda: send(device), PIN_NOT_PROVEN)
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    refused(lambda: send(device), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    read(device)
    assert send(device) == "ok\n"


def test_an_input_after_the_last_reconnect_fails_the_pin(phone):
    # No read could prove the device any more, so the pin is not kept.
    device, waits = pinned(phone)
    for _ in range(MAX_RECONNECTS):
        waits.changes.append(phone.to_list((TRANSPORT, "device")))
        phone.listed((TRANSPORT, "offline"))
        read(device)
    phone.listed((TRANSPORT, "offline"))
    phone.mark()
    refused(lambda: send(device), DEVICE_CHANGED, "away more than")
    assert phone.asked == [LISTING]
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "away more than")
    assert phone.asked == []


# --- listings that fail the pin ---


@pytest.mark.parametrize(
    "entries",
    [
        [(TRANSPORT, "device", OTHER_SERIAL), (NEW, "device")],
        [(TRANSPORT, "offline", OTHER_SERIAL), (NEW, "device")],
        [(TRANSPORT, "device"), (TRANSPORT, "offline", OTHER_SERIAL)],
        [(TRANSPORT, "device", OTHER_SERIAL), (TRANSPORT, "device")],
    ],
    ids=["ready", "offline", "listed_twice", "listed_twice_other_first"],
)
def test_an_input_on_a_number_of_another_serial_fails_the_pin(phone, entries):
    device, _ = pinned(phone)
    phone.listed(*entries)
    refused(lambda: send(device), DEVICE_CHANGED)
    assert phone.asked == [LISTING]
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED)
    assert phone.asked == []


@pytest.mark.parametrize(
    ("state", "why"),
    [
        ("device", "listed more than once"),
        ("unauthorized", "not usable any more"),
        ("recovery", "not usable any more"),
    ],
)
def test_a_second_entry_of_the_serial_stops_an_input_on_a_proven_number(
    phone, state, why
):
    # The pinned number itself is listed, ready and proven. A second entry of
    # the serial that is ready or unusable leaves it unsure which device the
    # serial stands for.
    device, _ = pinned(phone)
    phone.listed((TRANSPORT, "device"), (NEW, state))
    refused(lambda: send(device), DEVICE_CHANGED, why)
    assert phone.asked == [LISTING]
    phone.mark()
    refused(lambda: send(device), DEVICE_CHANGED, why)
    assert phone.asked == []


def test_a_second_ready_entry_without_a_number_stops_an_input(phone):
    device, _ = pinned(phone)
    phone.server.devices.append({"serial": SERIAL, "state": "device"})
    refused(lambda: send(device), DEVICE_CHANGED, "listed more than once")
    assert phone.asked == [LISTING]


def test_an_offline_second_entry_does_not_stop_an_input(phone):
    device, _ = pinned(phone)
    phone.listed((TRANSPORT, "device"), (NEW, "offline"))
    assert send(device) == "ok\n"
    assert phone.asked == [LISTING, selected(TRANSPORT), INPUT_REQUEST]


# --- the last check, on the connection ---


def test_the_approved_epoch_is_compared_on_the_connection(phone):
    device, waits = pinned(phone, phone.to_list((TRANSPORT, "device")))
    approved = device.pin_epoch
    assert send(device, _Dispatch(None, approved)) == "ok\n"
    # The device was away and is proven again: the pin is fine, but what the
    # caller approved was seen before.
    phone.listed((TRANSPORT, "offline"))
    read(device)
    assert len(waits.pauses) == 1
    phone.mark()
    refused(lambda: send(device, _Dispatch(None, approved)), PIN_NOT_PROVEN)
    # Selected, then stopped: the input itself was never written.
    assert phone.asked == [LISTING, selected(TRANSPORT)]
    read(device)
    assert send(device, _Dispatch(None, device.pin_epoch)) == "ok\n"


@pytest.mark.parametrize(
    "dispatch",
    [None, _Dispatch(60.0, None)],
    ids=["no_dispatch", "time_limit_only"],
)
def test_an_epoch_that_moves_during_the_request_stops_it(phone, monkeypatch, dispatch):
    # No epoch was approved: the epoch at the start of the request counts, also
    # when the dispatch has a time limit that is not reached yet.
    device, _ = pinned(phone)
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)

    def event() -> None:
        device._epoch += 1

    before_call(device, "shell", event)  # after the listing was checked
    refused(lambda: send(device, dispatch), PIN_NOT_PROVEN, "nothing was sent")
    assert phone.asked == [LISTING, selected(TRANSPORT)]


# What the caller approved, against the epoch and the clock (50.0) when the
# input is about to be written: the time has run out with the epoch still the
# approved one, or the epoch is an old one with time left.
COMBINED = [
    pytest.param(
        lambda device: _Dispatch(49.0, device.pin_epoch), SEND_STOPPED, id="no_time"
    ),
    pytest.param(
        lambda device: _Dispatch(51.0, device.pin_epoch - 1),
        PIN_NOT_PROVEN,
        id="old_epoch",
    ),
]


@pytest.mark.parametrize(("dispatch_of", "reason"), COMBINED)
def test_each_part_of_what_was_approved_is_checked_beside_the_other(
    phone, monkeypatch, dispatch_of, reason
):
    device, _ = pinned(phone)
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)
    refused(lambda: send(device, dispatch_of(device)), reason)
    # The device was selected, and the input was not written.
    assert phone.asked == [LISTING, selected(TRANSPORT)]


@pytest.mark.parametrize(("command", "marks"), CHANGING_COMMANDS)
def test_a_request_that_changes_a_proven_device_obeys_its_time_limit(
    fake_adb, monkeypatch, command, marks
):
    phone = Phone(fake_adb, commands=(command,))
    device = DeclaringPin(adb_server=fake_adb.address, pin=True)
    phone.mark()
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)
    dispatch = _Dispatch(49.0, None)
    error = refused(
        lambda: device._shell_text(command, dispatch=dispatch, **marks), SEND_STOPPED
    )
    assert error.details["why"] == "time_limit"
    assert phone.asked == [LISTING, selected(TRANSPORT)]


@pytest.mark.parametrize(
    "dispatch",
    [_Dispatch(49.0, None), _Dispatch(None, -1)],
    ids=["no_time", "old_epoch"],
)
def test_a_stopped_input_makes_the_proof_stale(phone, monkeypatch, dispatch):
    # Whatever stops a request on the pinned transport, also the last check,
    # the device is proven again before the next input.
    device, _ = pinned(phone)
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)
    epoch = device.pin_epoch
    with pytest.raises(DeviceNotFoundError):
        send(device, dispatch)
    assert device.pin_epoch > epoch
    phone.mark()
    refused(lambda: send(device), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    phone.mark()
    assert read(device) == "ok\n"
    assert phone.asked == [
        *(LISTING, LISTING),
        *(selected(TRANSPORT), IDENTITY_REQUEST),
        *(selected(TRANSPORT), READ_REQUEST),
    ]
    assert send(device) == "ok\n"


@pytest.mark.parametrize("send_by", [49.0, 50.0], ids=["past", "exactly"])
def test_an_input_is_not_sent_once_its_time_is_up(phone, monkeypatch, send_by):
    device, _ = pinned(phone)
    looked: list[list[str]] = []

    def now() -> float:
        looked.append(list(phone.asked))
        return 50.0

    monkeypatch.setattr(pin, "_monotonic", now)
    error = refused(lambda: send(device, _Dispatch(send_by, None)), SEND_STOPPED)
    assert error.details["why"] == "time_limit"
    assert phone.asked == [LISTING, selected(TRANSPORT)]
    # The last look at the clock came after the device was selected.
    assert looked[-1] == [LISTING, selected(TRANSPORT)]


def test_an_input_in_time_is_sent(phone, monkeypatch):
    device, _ = pinned(phone)
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)
    assert send(device, _Dispatch(50.5, device.pin_epoch)) == "ok\n"


def test_a_call_that_may_follow_is_not_sent_on_an_approval_older_than_the_move(
    phone,
):
    # The caller of `_call` states both flags. This mix may follow the device,
    # but what was approved before the move does not go out after it.
    device, _ = pinned(phone)

    def call(dispatch: _Dispatch | None) -> bytes:
        return device._call(
            lambda pinned_to, guard=None: device._client.shell(
                SERIAL, INPUT, **pinned_to, **device._extras(guard)
            ),
            strict=False,
            changing=True,
            dispatch=dispatch,
        )

    phone.listed((NEW, "device"))
    assert call(None) == b"ok\n"
    assert device.transport_id == NEW
    approved = device.pin_epoch
    phone.listed((NEW + 1, "device"))
    phone.mark()
    refused(lambda: call(_Dispatch(None, approved)), PIN_NOT_PROVEN)
    assert phone.asked == [
        *(LISTING, LISTING),
        *(selected(NEW + 1), IDENTITY_REQUEST),
        selected(NEW + 1),
    ]


# --- what does not run, and what is passed on ---


@pytest.mark.parametrize("number", [TRANSPORT, NEW], ids=["proven", "stale"])
def test_a_request_that_changes_the_device_runs_no_watch_clock_or_pause(phone, number):
    # They can be a caller's code, which could change what was just checked.
    device, _ = pinned(phone)
    ran: list[str] = []

    def noting(name: str) -> Callable[..., float]:
        def note(*args: object) -> float:
            del args
            ran.append(name)
            return 0.0

        return note

    device._clock = noting("clock")
    device._sleep = noting("pause")  # ty: ignore[invalid-assignment]
    device.set_pin_watch(noting("watch"))  # ty: ignore[invalid-argument-type]
    phone.listed((number, "device"))
    if number == TRANSPORT:
        assert send(device) == "ok\n"
    else:
        refused(lambda: send(device), PIN_NOT_PROVEN)
    assert ran == []


def test_the_timeout_is_passed_on(phone, monkeypatch):
    device, _ = pinned(phone)
    given: list[object] = []

    def shell(serial: str, command: str, **kwargs: object) -> bytes:
        del serial, command
        given.append(kwargs["timeout"])
        return b""

    monkeypatch.setattr(device._client, "shell", shell)
    device._shell_text(READ, timeout=3.5, read_only=True)
    device._shell_text(READ, read_only=True)
    assert given == [3.5, None]
