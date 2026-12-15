"""Following one pinned device when the adb server renumbers it, with adbwire
alone.

A read that finds the pinned number gone or offline, or that comes after a
failed request, proves the device again: the identity is read through the one
ready number of the serial before anything else goes there, and only the same
device is followed. How often that may happen is limited.
"""

from __future__ import annotations

import pytest

from adbwire.errors import AdbServerUnavailableError, DeviceOfflineError
from adbwire.pin import MAX_RECONNECTS, MAX_REPINS, REPIN_POLL, REPIN_WAIT
from adbwire.select import PIN_NOT_PROVEN

from .fake_adb_server import FakeAdbServer, Reset
from .pin_device import (
    DEVICE_CHANGED,
    IDENTITY_REQUEST,
    INPUT_REQUEST,
    LISTING,
    OTHER_BOOT,
    READ_REQUEST,
    TRANSPORT,
    Phone,
    before_call,
    pinned,
    raising,
    read,
    refused,
    selected,
    send,
)

NEW = TRANSPORT + 1


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


def test_a_renumbered_transport_with_the_same_boot_id_is_followed(phone):
    device, waits = pinned(phone)
    phone.listed((NEW, "device"))
    assert read(device) == "ok\n"
    assert device.transport_id == NEW
    assert device.repins == ((TRANSPORT, NEW),)
    assert device.reconnects == 1
    assert waits.pauses == []
    # The identity is the first thing asked through the new number.
    assert phone.asked == [
        *(LISTING, LISTING),
        *(selected(NEW), IDENTITY_REQUEST),
        *(selected(NEW), READ_REQUEST),
    ]
    phone.mark()
    assert send(device) == "ok\n"
    assert phone.asked == [LISTING, selected(NEW), INPUT_REQUEST]


def test_offline_then_gone_then_a_new_number_is_followed(phone):
    # The order a real adb server showed.
    device, waits = pinned(phone, phone.to_list(), phone.to_list((NEW, "device")))
    phone.listed((TRANSPORT, "offline"))
    assert read(device) == "ok\n"
    assert device.repins == ((TRANSPORT, NEW),)
    assert waits.pauses == [REPIN_POLL, REPIN_POLL]
    assert selected(TRANSPORT) not in phone.asked


@pytest.mark.parametrize(
    "away", [[], [(TRANSPORT, "offline")]], ids=["gone", "offline"]
)
def test_the_same_number_back_is_no_move(phone, away):
    device, waits = pinned(phone, phone.to_list((TRANSPORT, "device")))
    phone.listed(*away)
    phone.mark()
    assert read(device) == "ok\n"
    assert device.transport_id == TRANSPORT
    assert device.repins == ()
    assert device.reconnects == 1
    assert waits.pauses == [REPIN_POLL]
    # The device is proven again on the number it came back to, before the read.
    assert phone.asked[-4:] == [
        *(selected(TRANSPORT), IDENTITY_REQUEST),
        *(selected(TRANSPORT), READ_REQUEST),
    ]
    assert send(device) == "ok\n"


def test_a_number_used_before_is_proven_like_any_other(phone):
    # 7 -> 8, then the device is listed on 7 again: the identity is read
    # through 7 before anything else goes there.
    device, _ = pinned(phone)
    phone.listed((NEW, "device"))
    read(device)
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    assert read(device) == "ok\n"
    assert device.transport_id == TRANSPORT
    assert device.repins == ((TRANSPORT, NEW), (NEW, TRANSPORT))
    assert phone.asked == [
        *(LISTING, LISTING),
        *(selected(TRANSPORT), IDENTITY_REQUEST),
        *(selected(TRANSPORT), READ_REQUEST),
    ]


def test_a_number_used_before_with_another_device_is_refused_for_good(phone):
    device, _ = pinned(phone)
    phone.listed((NEW, "device"))
    read(device)
    phone.identity = phone.identity._replace(boot_id=OTHER_BOOT)
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "came back as another device")
    assert phone.asked == [LISTING, LISTING, selected(TRANSPORT), IDENTITY_REQUEST]
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        refused(call, DEVICE_CHANGED, "came back as another device")
    assert phone.asked == []


def test_the_same_number_back_after_a_move_as_another_device_is_refused(phone):
    # 7 -> 8, away for a moment, and then another device on 8.
    def another_device_is_there() -> None:
        phone.identity = phone.identity._replace(boot_id=OTHER_BOOT)
        phone.listed((NEW, "device"))

    device, waits = pinned(phone)
    phone.listed((NEW, "device"))
    read(device)
    assert device.repins == ((TRANSPORT, NEW),)
    waits.changes.append(another_device_is_there)
    phone.listed((NEW, "offline"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "came back as another device")
    assert READ_REQUEST not in phone.asked
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        refused(call, DEVICE_CHANGED, "came back as another device")
    assert phone.asked == []


def test_the_same_number_back_as_another_device_is_refused_for_good(phone):
    def another_device_is_there() -> None:
        phone.identity = phone.identity._replace(boot_id=OTHER_BOOT)
        phone.listed((TRANSPORT, "device"))

    device, waits = pinned(phone, another_device_is_there)
    phone.listed((TRANSPORT, "offline"))
    refused(lambda: read(device), DEVICE_CHANGED, "came back as another device")
    assert waits.pauses == [REPIN_POLL]
    assert READ_REQUEST not in phone.asked
    assert IDENTITY_REQUEST in phone.asked
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        refused(call, DEVICE_CHANGED, "came back as another device")
    assert phone.asked == []


def test_an_offline_old_entry_beside_a_ready_new_one_is_followed(phone):
    device, waits = pinned(phone)
    phone.listed((TRANSPORT, "offline"), (NEW, "device"))
    assert read(device) == "ok\n"
    assert device.repins == ((TRANSPORT, NEW),)
    assert waits.pauses == []


def test_a_read_after_a_failure_proves_the_device_in_place(phone):
    device, _ = pinned(phone)
    before_call(device, "shell", raising(DeviceOfflineError("device offline")))
    with pytest.raises(DeviceOfflineError):
        read(device)
    phone.mark()
    assert read(device) == "ok\n"
    assert phone.asked == [
        *(LISTING, LISTING),
        *(selected(TRANSPORT), IDENTITY_REQUEST),
        *(selected(TRANSPORT), READ_REQUEST),
    ]
    assert (device.repins, device.reconnects) == ((), 1)
    assert send(device) == "ok\n"


@pytest.mark.parametrize(
    "failure", [Reset(), b"not an identity\n"], ids=["device_error", "unreadable"]
)
def test_a_failed_identity_read_is_waited_on_and_counted(phone, failure):
    # Nothing is known about the device then, so it is asked again. A launch
    # in progress ends on the count of failed requests.
    device, waits = pinned(phone)
    failed = device._failed_requests
    phone.identity_replies.append(failure)
    phone.listed((NEW, "device"))
    assert read(device) == "ok\n"
    assert device.repins == ((TRANSPORT, NEW),)
    assert device.reconnects == 1
    assert waits.pauses == [REPIN_POLL]
    assert phone.asked.count(IDENTITY_REQUEST) == 2
    assert device._failed_requests == failed + 1


def test_the_documented_limits():
    # Written out, so that a change of a limit is a change of this test.
    assert MAX_REPINS == 5
    assert MAX_RECONNECTS == 10
    assert REPIN_WAIT == 10.0
    assert REPIN_POLL == 0.5


def test_the_candidate_is_not_published_while_the_device_is_proven_again(phone):
    device, _ = pinned(phone)
    seen: list[int | None] = []

    def identity(command: str) -> bytes:
        del command
        seen.append(device.transport_id)  # still the old number
        return phone.identity_bytes()

    phone.identity_replies.append(identity)
    phone.listed((NEW, "device"))
    assert read(device) == "ok\n"
    assert seen == [TRANSPORT]
    assert device.transport_id == NEW


def test_no_more_than_max_repins(phone):
    device, _ = pinned(phone)
    last = TRANSPORT + MAX_REPINS
    for number in range(NEW, last + 1):
        phone.listed((number, "device"))
        assert read(device) == "ok\n"
    assert len(device.repins) == MAX_REPINS
    phone.listed((last + 1, "device"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "renumbered more than")
    assert READ_REQUEST not in phone.asked
    assert device.transport_id == last
    assert len(device.repins) == MAX_REPINS
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "renumbered more than")
    assert phone.asked == []


def test_after_max_repins_the_same_number_may_come_back(phone):
    device, waits = pinned(phone)
    last = TRANSPORT + MAX_REPINS
    for number in range(NEW, last + 1):
        phone.listed((number, "device"))
        read(device)
    waits.changes.append(phone.to_list((last, "device")))
    phone.listed((last, "offline"))
    assert read(device) == "ok\n"
    assert device.transport_id == last
    assert len(device.repins) == MAX_REPINS


def test_no_more_than_max_reconnects(phone):
    device, waits = pinned(phone)
    for _ in range(MAX_RECONNECTS):
        waits.changes.append(phone.to_list((TRANSPORT, "device")))
        phone.listed((TRANSPORT, "offline"))
        assert read(device) == "ok\n"
    assert device.reconnects == MAX_RECONNECTS
    waits.changes.append(phone.to_list((TRANSPORT, "device")))
    phone.listed((TRANSPORT, "offline"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "away more than")
    assert device.reconnects == MAX_RECONNECTS
    assert phone.asked == [LISTING]


def test_a_restarted_server_with_new_numbers_is_followed(phone):
    # The adb server goes away for real; one started by someone else on its
    # port numbers the device anew.
    device, _ = pinned(phone)
    port = phone.server.port
    phone.server.stop()
    with pytest.raises(AdbServerUnavailableError):
        read(device)
    with FakeAdbServer(port=port) as restarted:
        again = Phone(restarted, number=1)
        refused(lambda: send(device), PIN_NOT_PROVEN)
        assert again.asked == [LISTING]
        again.mark()
        assert read(device) == "ok\n"
        assert again.asked[:4] == [LISTING, LISTING, selected(1), IDENTITY_REQUEST]
        assert device.repins == ((TRANSPORT, 1),)
        assert send(device) == "ok\n"
    assert (restarted.protocol_errors, restarted.handler_errors) == ([], [])
    assert restarted.unexpected == []
