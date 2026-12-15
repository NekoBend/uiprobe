"""What ends a pin, with adbwire alone: another device, a listing that rules
the device out, a device without a boot id (its pin ends when its proof is
lost), an error in the wait.

Each of these fails the pin for good: the failure is kept, and every later
request raises it again without asking the adb server anything.
"""

from __future__ import annotations

import re

import pytest

from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceUnauthorizedError,
)
from adbwire.pin import REPIN_POLL

from .pin_device import (
    BOOT,
    DEVICE_CHANGED,
    IDENTITY_REQUEST,
    INPUT,
    INPUT_REQUEST,
    LISTING,
    OTHER_BOOT,
    OTHER_SERIAL,
    TRANSPORT,
    Phone,
    before_call,
    pinned,
    raising,
    read,
    refused,
    selected,
    send,
    unpinned,
)

NEW = TRANSPORT + 1


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


def nothing_more_goes_out(phone, device, match=None):
    """The pin has failed: the device is back and gets nothing."""
    phone.listed((TRANSPORT, "device"))
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        refused(call, DEVICE_CHANGED, match)
    assert phone.asked == []


# --- another device ---


@pytest.mark.parametrize(
    "change",
    [
        {"boot_id": OTHER_BOOT},
        {"boot_id": ""},  # cannot be read any more
        {"fingerprint": "google/sdk/emu:15/AP31/2:userdebug/dev-keys"},
        {"serialno": "EMULATOR35X1X9X0"},
        {"emulator": False},
    ],
    ids=["boot_id", "boot_id_unreadable", "fingerprint", "serialno", "no_emulator"],
)
def test_another_identity_behind_the_new_number_is_not_followed(phone, change):
    # The listing looks right; the identity read through the number decides,
    # at once and with every field.
    device, waits = pinned(phone)
    phone.identity = phone.identity._replace(**change)
    phone.listed((NEW, "device"))
    refused(lambda: read(device), DEVICE_CHANGED, "came back as another device")
    assert phone.asked == [LISTING, LISTING, selected(NEW), IDENTITY_REQUEST]
    assert waits.pauses == []
    assert device.transport_id == TRANSPORT
    assert device.repins == ()
    nothing_more_goes_out(phone, device, "came back as another device")


@pytest.mark.parametrize(
    ("pinned_boot", "found", "same"),
    [
        (BOOT, {}, True),
        (BOOT, {"boot_id": OTHER_BOOT}, False),
        (BOOT, {"boot_id": ""}, False),
        (BOOT, {"fingerprint": "other"}, False),
        # Without a pinned boot id the three other fields are compared, and
        # one that is readable only later is ignored.
        ("", {"boot_id": ""}, True),
        ("", {"boot_id": BOOT}, True),
        ("", {"boot_id": BOOT, "serialno": "other"}, False),
    ],
)
def test_the_comparison_of_identities(phone, pinned_boot, found, same):
    phone.identity = phone.identity._replace(boot_id=pinned_boot)
    device, _ = pinned(phone)
    identity = phone.identity._replace(**found)
    assert device._same_device(identity) is same
    assert device._same_device(None) is False


def test_an_unpinned_device_is_the_same_as_none(phone):
    assert unpinned(phone)._same_device(phone.identity) is False


# --- listings that rule the device out ---


@pytest.mark.parametrize(
    "entries",
    [
        [(NEW, "device"), (NEW + 1, "device")],
        [(TRANSPORT, "device"), (NEW, "device")],  # the pinned one is fine
    ],
    ids=["both_new", "beside_the_pinned_one"],
)
def test_two_ready_entries_are_not_followed(phone, entries):
    device, waits = pinned(phone)
    phone.listed(*entries)
    refused(lambda: read(device), DEVICE_CHANGED, "listed more than once")
    assert phone.asked == [LISTING]
    # Refused at once: no wait was begun.
    assert device.reconnects == 0
    assert waits.pauses == []
    nothing_more_goes_out(phone, device, "listed more than once")


@pytest.mark.parametrize(
    "entries",
    [
        [(TRANSPORT, "unauthorized")],
        [(TRANSPORT, "recovery")],
        [(TRANSPORT, "device"), (NEW, "unauthorized")],
        [(TRANSPORT, "device"), (NEW, "recovery")],
        [(TRANSPORT, "device", OTHER_SERIAL)],
        [(TRANSPORT, "device", OTHER_SERIAL), (NEW, "device")],
        [(TRANSPORT, "offline", OTHER_SERIAL), (NEW, "device")],
        [(TRANSPORT, "device"), (TRANSPORT, "offline", OTHER_SERIAL)],
    ],
    ids=[
        "unauthorized",
        "recovery",
        "unauthorized_beside_the_pinned_one",
        "recovery_beside_the_pinned_one",
        "another_serial",
        "another_serial_and_a_new_number",
        "another_serial_offline",
        "number_listed_twice",
    ],
)
def test_only_a_gone_or_offline_number_is_waited_for(phone, entries):
    device, waits = pinned(phone)
    phone.listed(*entries)
    refused(lambda: read(device), DEVICE_CHANGED)
    assert phone.asked == [LISTING]
    assert device.reconnects == 0
    assert waits.pauses == []
    nothing_more_goes_out(phone, device)


@pytest.mark.parametrize(
    ("entries", "why"),
    [
        ([(TRANSPORT, "unauthorized")], "not usable any more"),
        ([(TRANSPORT, "recovery")], "not usable any more"),
        (
            [(TRANSPORT, "device", OTHER_SERIAL), (NEW, "device")],
            "given to another device",
        ),
        ([(NEW, "device"), (NEW + 1, "device")], "listed more than once"),
    ],
    ids=["unauthorized", "recovery", "another_serial", "two_ready"],
)
def test_an_entry_that_rules_the_device_out_ends_the_wait(phone, entries, why):
    # Offline first, so the wait has begun when the entry shows up.
    device, waits = pinned(phone, phone.to_list(*entries))
    phone.listed((TRANSPORT, "offline"))
    refused(lambda: read(device), DEVICE_CHANGED, why)
    assert waits.pauses == [REPIN_POLL]
    assert phone.asked == [LISTING, LISTING, LISTING]
    assert device.repins == ()
    nothing_more_goes_out(phone, device, why)


def test_the_current_number_given_to_another_device_ends_the_wait(phone):
    # After a move it is the new number that counts, not the first one.
    device, waits = pinned(phone)
    phone.listed((NEW, "device"))
    read(device)
    back = phone.to_list((NEW, "device", OTHER_SERIAL), (NEW + 1, "device"))
    waits.changes.append(back)
    phone.listed((NEW, "offline"))
    phone.mark()
    refused(lambda: read(device), DEVICE_CHANGED, "given to another device")
    assert phone.asked == [LISTING, LISTING, LISTING]
    assert device.transport_id == NEW
    nothing_more_goes_out(phone, device, "given to another device")


# --- without a boot id ---


def test_without_a_boot_id_an_input_goes_to_the_pinned_number(phone):
    phone.hide_boot_id()
    device, _ = pinned(phone)
    assert send(device) == "ok\n"
    assert phone.asked == [LISTING, selected(TRANSPORT), INPUT_REQUEST]


@pytest.mark.parametrize("emulator", [True, False], ids=["emulator", "hardware"])
@pytest.mark.parametrize("request_of", [read, send])
@pytest.mark.parametrize(
    "entries",
    [[(NEW, "device")], [(TRANSPORT, "offline")], []],
    ids=["renumbered", "offline", "gone"],
)
def test_without_a_boot_id_a_renumbered_transport_ends_the_pin(
    phone, entries, request_of, emulator
):
    phone.hide_boot_id()
    phone.identity = phone.identity._replace(emulator=emulator)
    device, waits = pinned(phone)
    assert not device.can_repin
    phone.listed(*entries)
    refused(lambda: request_of(device), DEVICE_CHANGED, "does not lead to that device")
    assert phone.asked == [LISTING]
    assert device.reconnects == 0
    assert waits.pauses == []
    nothing_more_goes_out(phone, device)


@pytest.mark.parametrize("method", ["devices", "shell"])
@pytest.mark.parametrize("request_of", [read, send])
@pytest.mark.parametrize("failing", [read, send])
def test_without_a_boot_id_a_failure_ends_the_pin(phone, method, request_of, failing):
    # Another emulator of the same image would answer the identity read the
    # same way, so nothing could prove the device again. The next request ends
    # the pin without asking for the listing, so it ends also when the adb
    # server is not there.
    phone.hide_boot_id()
    device, _ = pinned(phone)
    before_call(device, method, raising(AdbServerUnavailableError("gone")))
    with pytest.raises(AdbServerUnavailableError):
        failing(device)
    phone.mark()
    refused(lambda: request_of(device), DEVICE_CHANGED, "without a boot id")
    assert phone.asked == []
    assert device.reconnects == 0
    nothing_more_goes_out(phone, device, "without a boot id")


# --- an error in the wait, and the kept failure ---


@pytest.mark.parametrize(
    ("method", "skip", "error", "code"),
    [
        ("devices", 1, AdbServerUnavailableError("gone"), "adb_server_unavailable"),
        ("shell", 0, AdbServerUnavailableError("gone"), "adb_server_unavailable"),
        ("shell", 0, DeviceUnauthorizedError("no"), "device_unauthorized"),
        ("shell", 0, ValueError("no such family"), "ValueError"),
    ],
    ids=[
        "server_gone_at_the_listing",
        "server_gone_at_the_identity",
        "unauthorized_at_the_identity",
        "other_error",
    ],
)
def test_an_error_while_waiting_fails_the_pin(phone, method, skip, error, code):
    # A later try would not help, so there is none.
    device, waits = pinned(phone)
    before_call(device, method, raising(error), skip=skip)
    phone.listed((NEW, "device"))
    with pytest.raises(type(error)) as caught:
        read(device)
    assert caught.value is error
    assert waits.pauses == []
    assert device.transport_id == TRANSPORT
    nothing_more_goes_out(phone, device, re.escape(f"not be proven again ({code})"))


def test_an_unauthorized_answer_to_the_selection_fails_the_pin(phone):
    # The same as the adb server itself says it, after a ready listing.
    device, waits = pinned(phone)
    phone.server.fail_request(selected(NEW), "device unauthorized.")
    phone.listed((NEW, "device"))
    with pytest.raises(DeviceUnauthorizedError):
        read(device)
    assert phone.asked == [LISTING, LISTING, selected(NEW)]
    assert waits.pauses == []
    nothing_more_goes_out(phone, device, "device_unauthorized")


def test_the_fake_device_takes_no_command_for_another_serial(phone):
    # The tests above rely on it: a request that went to another device would
    # fail the test, not pass unseen.
    device, _ = pinned(phone)
    phone.listed((TRANSPORT, "device"), (NEW, "device", OTHER_SERIAL))
    with pytest.raises(AdbError):
        device._client.shell(OTHER_SERIAL, INPUT, transport_id=NEW)
    assert len(phone.server.unexpected) == 1
    assert phone.server.unexpected[0].startswith(f"shell:{INPUT}")
    phone.server.unexpected.clear()  # expected here


def test_the_kept_failure_is_a_copy_without_the_exception(phone):
    device, _ = pinned(phone)
    phone.listed((TRANSPORT, "unauthorized"))
    first = refused(lambda: read(device), DEVICE_CHANGED)
    message, details = str(first), dict(first.details)
    assert device._broken == (message, details)  # no exception and no frames
    # A caller that changes the details of an error it caught changes nothing.
    first.details.clear()
    second = refused(lambda: read(device), DEVICE_CHANGED)
    second.details.clear()
    third = refused(lambda: read(device), DEVICE_CHANGED)
    assert (str(third), third.details) == (message, details)
