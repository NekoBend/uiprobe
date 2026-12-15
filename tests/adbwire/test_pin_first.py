"""The first pin, with adbwire alone: which device is kept, and what a first
pin that failed leaves behind.

`pin_transport` (or ``pin=True``) keeps the transport number the device was
chosen on and the identity read through it. When that does not succeed, for
any reason, the device is not usable any more: no later request goes out, not
even by serial.
"""

from __future__ import annotations

from typing import Any

import pytest

from adbwire import adb
from adbwire.adb import AdbClient, ServerAddress
from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
)
from adbwire.select import PIN_NOT_PROVEN

from .fake_adb_server import FakeAdbServer, Reset
from .pin_device import (
    DEVICE_CHANGED,
    IDENTITY_REQUEST,
    INPUT_REQUEST,
    LISTING,
    OTHER_SERIAL,
    READ_REQUEST,
    SERIAL,
    TRANSPORT,
    BarePin,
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


@pytest.fixture
def phone(fake_adb):
    return Phone(fake_adb)


def test_pin_true_pins_the_chosen_transport_and_reads_the_identity(phone):
    device = BarePin(adb_server=phone.server.address, pin=True)
    assert device.transport_id == TRANSPORT
    assert device.pinned_identity == phone.identity
    assert device.can_repin
    assert (device.repins, device.reconnects) == ((), 0)
    # Listed for the choice and again for the pin, then read by number.
    assert phone.asked == [LISTING, LISTING, selected(TRANSPORT), IDENTITY_REQUEST]
    phone.mark()
    assert read(device) == "ok\n"
    assert phone.asked == [LISTING, selected(TRANSPORT), READ_REQUEST]


def test_pin_must_be_a_bool_and_nothing_is_asked(phone):
    loose: Any = BarePin
    with pytest.raises(TypeError, match="pin must be a bool"):
        loose(adb_server=phone.server.address, pin="yes")
    assert phone.asked == []


def test_without_pin_nothing_is_pinned_and_requests_go_by_serial(phone):
    device = unpinned(phone)
    assert device.transport_id is None
    assert device.pinned_identity is None
    assert not device.can_repin
    assert read(device) == "ok\n"
    assert phone.asked == [f"host:transport:{SERIAL}", READ_REQUEST]


@pytest.mark.parametrize(
    "answer",
    [
        b"1\nserial\n\nboot\n",  # no build fingerprint
        b"1\nserial\nfingerprint\n",
        b"1\nserial\nfingerprint\nboot\nmore\n",
        b"",
    ],
    ids=["no_fingerprint", "three_lines", "five_lines", "empty"],
)
def test_an_identity_that_cannot_be_read_pins_nothing(phone, answer):
    device = unpinned(phone)
    phone.identity_replies.append(answer)
    with pytest.raises(AdbError, match="could not be read") as caught:
        device.pin_transport()
    assert device.transport_id is None
    assert device.pinned_identity is None
    phone.mark()
    with pytest.raises(DeviceNotFoundError) as later:
        read(device)
    assert str(later.value) == str(caught.value)
    assert phone.asked == []


@pytest.mark.parametrize(
    "entries",
    [
        [],
        [(TRANSPORT, "offline")],
        [(TRANSPORT, "device", OTHER_SERIAL)],
        [(TRANSPORT, "device"), (TRANSPORT, "offline", OTHER_SERIAL)],
        [(TRANSPORT + 1, "device")],  # the serial is ready, on another number
    ],
    ids=["gone", "offline", "another_serial", "listed_twice", "renumbered"],
)
def test_a_failed_first_pin_is_kept_and_nothing_goes_out(phone, entries):
    device = unpinned(phone)
    epoch = device.pin_epoch
    phone.listed(*entries)
    first = refused(device.pin_transport, DEVICE_CHANGED, "does not lead")
    assert phone.asked == [LISTING]
    assert device.transport_id is None
    assert device.pin_epoch > epoch
    phone.listed((TRANSPORT, "device"))  # the device is back
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        assert str(refused(call, DEVICE_CHANGED)) == str(first)
    assert phone.asked == []


def test_a_first_identity_read_that_fails_is_kept(phone):
    device = unpinned(phone)
    phone.identity_replies.append(Reset())
    with pytest.raises(AdbError) as caught:
        device.pin_transport()
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        with pytest.raises(DeviceNotFoundError) as later:
            call()
        # The kept failure is the one of the read, so it has no reason.
        assert str(later.value) == str(caught.value)
        assert later.value.details == caught.value.details
    assert phone.asked == []


@pytest.mark.parametrize(
    "error",
    [KeyboardInterrupt(), ValueError("no such family")],
    ids=["interrupt", "other_error"],
)
def test_a_first_pin_that_did_not_finish_is_kept(phone, error):
    # Not an adbwire error: it comes out as it is, and the pin has failed.
    device = unpinned(phone)
    epoch = device.pin_epoch
    before_call(device, "shell", raising(error))
    with pytest.raises(type(error)) as caught:
        device.pin_transport()
    assert caught.value is error
    assert device.pin_epoch > epoch
    phone.mark()
    for call in (lambda: read(device), lambda: send(device), device.pin_transport):
        refused(call, DEVICE_CHANGED, "did not finish")
    assert phone.asked == []


def test_no_transport_id_means_no_pin(phone):
    # An adb server that lists no number: nothing could be kept.
    phone.server.devices[:] = [{"serial": SERIAL, "state": "device"}]
    device = unpinned(phone)
    with pytest.raises(AdbError, match="no transport id"):
        device.pin_transport()
    with pytest.raises(DeviceNotFoundError, match="no transport id"):
        send(device)
    assert phone.asked == []


def test_a_second_pin_keeps_the_first(phone):
    device, _ = pinned(phone)
    identity = device.pinned_identity
    assert device.pin_transport() == TRANSPORT
    assert device.pinned_identity is identity
    assert phone.asked == []
    phone.listed((TRANSPORT + 1, "device"))
    read(device)  # follows the device
    phone.mark()
    assert device.pin_transport() == TRANSPORT + 1
    assert phone.asked == []


def test_pinning_again_does_not_prove_the_device_again(phone):
    device, _ = pinned(phone)
    before_call(device, "shell", raising(AdbError("connection closed")))
    with pytest.raises(AdbError):
        read(device)
    assert device.pin_transport() == TRANSPORT
    phone.mark()
    refused(lambda: send(device), PIN_NOT_PROVEN)
    assert phone.asked == [LISTING]
    assert read(device) == "ok\n"  # a read proves it
    assert send(device) == "ok\n"


def test_the_candidate_is_not_published_while_it_is_proven(phone):
    device = unpinned(phone)
    seen: list[int | None] = []

    def identity(command: str) -> bytes:
        del command
        seen.append(device.transport_id)
        return phone.identity_bytes()

    phone.identity_replies.append(identity)
    assert device.pin_transport() == TRANSPORT
    assert seen == [None]
    assert device.transport_id == TRANSPORT


def test_events_before_the_pin_do_not_make_it_stale(phone):
    device = unpinned(phone)
    device._epoch += 3
    device.pin_transport()
    phone.mark()
    assert send(device) == "ok\n"
    assert phone.asked == [LISTING, selected(TRANSPORT), INPUT_REQUEST]


@pytest.fixture
def startable(phone, monkeypatch, tmp_path):
    """What a device needs to be able to start an adb server: the default
    address and an adb program. Gives the program and the list of clients
    that started one (the start itself is replaced)."""
    started = []

    def start(client: AdbClient) -> adb._StartFailure:
        started.append(client)
        return adb._StartFailure("not started by the test")

    monkeypatch.setattr(AdbClient, "_run_start_server", start)
    monkeypatch.setattr(
        adb,
        "DEFAULT_SERVER",
        ServerAddress("127.0.0.1", phone.server.port, is_default=True),
    )
    # Any file that can be executed; Windows takes only an .exe.
    program = tmp_path / "adb.exe"
    program.touch(mode=0o755)
    return program, started


def test_a_pinned_device_never_starts_a_server(phone, startable):
    # A server started anew numbers its transports anew, so one that went away
    # stays away. This device could start one.
    program, started = startable
    device = BarePin(adb=program, pin=True)
    other = BarePin(adb=program)
    phone.server.stop()
    with pytest.raises(AdbServerUnavailableError) as caught:
        read(device)
    assert caught.value.details["start_skipped"] == "disabled"
    assert started == []
    with pytest.raises(AdbServerUnavailableError):
        read(other)  # not pinned: it does try
    assert started == [other._client]


def test_a_server_that_is_gone_before_the_first_proof_is_not_started(phone, startable):
    program, started = startable
    device = BarePin(adb=program)
    port = phone.server.port
    phone.server.stop()
    with pytest.raises(AdbServerUnavailableError) as caught:
        device.pin_transport()
    assert caught.value.details["start_skipped"] == "disabled"
    assert started == []
    assert device.transport_id is None
    # A server on the same port, numbering anew: the failed pin asks it nothing.
    with FakeAdbServer(port=port) as restarted:
        Phone(restarted, number=1)
        for call in (lambda: read(device), lambda: send(device), device.pin_transport):
            with pytest.raises(DeviceNotFoundError):
                call()
        assert restarted.requests == []
    assert started == []


@pytest.mark.parametrize("proof", ["succeeds", "fails"])
@pytest.mark.parametrize("during", ["devices", "shell"])
@pytest.mark.parametrize("request_of", [read, send, BarePin.pin_transport])
def test_a_request_during_the_first_proof_is_refused(phone, during, request_of, proof):
    # Made from inside the pin's own listing or identity read, as another user
    # of the same device could.
    device = unpinned(phone)
    if proof == "fails":
        phone.identity_replies.append(b"")  # an identity that cannot be read
    failures = []
    epochs = []

    def ask() -> None:
        before = list(phone.asked)
        epochs.append(device.pin_epoch)
        failures.append(
            refused(lambda: request_of(device), DEVICE_CHANGED, "during a proof")
        )
        epochs.append(device.pin_epoch)
        assert phone.asked == before

    before_call(device, during, ask)
    # pin_transport() itself says that the pin failed. Nothing but the proof
    # went out, and the pin does not recover. It is the first failure that is
    # kept, whatever came of the proof.
    phone.mark()
    failures.append(refused(device.pin_transport, DEVICE_CHANGED))
    assert phone.asked == [LISTING, selected(TRANSPORT), IDENTITY_REQUEST]
    phone.mark()
    failures += [
        refused(lambda call=call: call(device), DEVICE_CHANGED)
        for call in (read, send, BarePin.pin_transport)
    ]
    assert phone.asked == []
    assert len({str(error) for error in failures}) == 1
    assert all(error.details == failures[0].details for error in failures)
    # One failure, noted when it happened, and no device is shown as pinned.
    assert epochs == [0, 1]
    assert device.pin_epoch == 1
    assert (device.transport_id, device.pinned_identity) == (None, None)


def test_a_request_while_an_interrupted_proof_ends_is_refused(phone):
    class Asking(BarePin):
        """Asks once when its serial is read while `armed`, as the code that
        notes an unfinished proof does."""

        armed = False

        @property
        def serial(self) -> str:
            if self.armed:
                self.armed = False
                asked.append(refused(lambda: send(self), DEVICE_CHANGED))
            return super().serial

    asked = []
    device = Asking(adb_server=phone.server.address)

    def interrupt() -> None:
        device.armed = True
        raise KeyboardInterrupt

    before_call(device, "shell", interrupt)
    phone.mark()
    with pytest.raises(KeyboardInterrupt):
        device.pin_transport()
    later = refused(lambda: send(device), DEVICE_CHANGED)
    assert phone.asked == [LISTING]
    # The first failure is the one that is kept, and it is counted once.
    assert [str(error) for error in asked] == [str(later)]
    assert device.pin_epoch == 1


def test_a_device_made_with_pin_says_that_its_first_proof_failed(phone):
    class Sharing(BarePin):
        """Another user of the device asks during its first proof."""

        def _first_proof(self):
            refused(lambda: send(self), DEVICE_CHANGED, "during a proof")
            return super()._first_proof()

    with pytest.raises(DeviceNotFoundError, match="during a proof") as caught:
        Sharing(adb_server=phone.server.address, pin=True)
    assert caught.value.details["reason"] == DEVICE_CHANGED
    assert INPUT_REQUEST not in phone.asked
