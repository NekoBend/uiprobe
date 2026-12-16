"""Fail every adb request of a fixed script once, in turn, and check the rule
of the pin, with adbwire alone.

The rule: an input goes out only through a number that is the current proof,
that is, the number of the last identity read that came from the pinned
device, with no call that failed and no listing without that number since;
once the pin has ended (an interrupt, another device's identity, a failed
call before the first proof), nothing goes out at all.

The script covers every client call from `pin_transport()` on (the listing of
the constructor comes before): it pins a device, reads and sends, has the
device renumbered and has it away for a moment; its caller swallows every
error and goes on. Each run injects exactly one fault, into one call of the
adb client (the N-th) with one kind of error, for every N; a later call may
fail because of it. The kind ``reply_lost`` lets the request reach the adb
server first.

In the swapped variant the device turns into another one (another boot id) at
the moment of the failure: the next identity read then ends the pin, so no
input may go out after it at all.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, NamedTuple

import pytest

from adbwire import pin
from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    AdbwireError,
    DeviceNotFoundError,
    DeviceOfflineError,
)
from adbwire.select import (
    IDENTITY_COMMAND,
    OFFLINE_STATE,
    READY_STATE,
    _Dispatch,
)

from .pin_device import (
    BOOT,
    INPUT,
    INPUT_REQUEST,
    OTHER_BOOT,
    OTHER_SERIAL,
    SERIAL,
    TRANSPORT,
    Phone,
    Waits,
    pinned,
    read,
    selected,
    send,
    unpinned,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from adbwire.adb import DeviceInfo

    from .pin_device import BarePin

NEW = TRANSPORT + 1

KINDS: dict[str, Callable[[], BaseException]] = {
    "offline": lambda: DeviceOfflineError("device offline"),
    "not_found": lambda: DeviceNotFoundError("device not found"),
    "server_gone": lambda: AdbServerUnavailableError("adb server is unavailable"),
    "broken": lambda: AdbError("connection closed"),
    "reply_lost": lambda: AdbError("connection closed"),
    # Not an adb error at all: the rule must not depend on the kind of error.
    "other": lambda: ValueError("address family not supported"),
    "interrupt": KeyboardInterrupt,
}


class Entry(NamedTuple):
    """One call of the adb client."""

    command: str | None  # None: the listing
    number: object  # the transport it was sent through
    ok: bool = True
    broken: bool = False  # the pin had failed before it
    # The adb server received ``shell:<command>`` during the call, also when
    # the call raised.
    sent: bool = False
    # An identity read, judged by the bytes it returned: "same" (the pinned
    # device's), "other" (four lines, but not its own) or "unreadable".
    answer: str = ""
    # The call was left by an interrupt, not by an error.
    interrupted: bool = False
    # A listing: the number it showed ready for the serial, or None when it
    # showed no such number or left it unsure (see `ready_number`).
    ready: int | None = None


def ready_number(listing: Iterable[DeviceInfo]) -> int | None:
    """The one number that `listing` shows ready for the serial; None when
    the serial has another entry that is not offline, or the number has
    another entry."""
    entries = list(listing)
    usable = [d for d in entries if d.serial == SERIAL and d.state != OFFLINE_STATE]
    if len(usable) != 1 or usable[0].state != READY_STATE:
        return None
    number = usable[0].transport_id
    return number if [d.transport_id for d in entries].count(number) == 1 else None


def judge(answer: bytes, expected: bytes) -> str:
    """What an identity answer says: see `Entry.answer`."""
    if answer == expected:
        return "same"
    if len(answer.decode("utf-8", errors="replace").splitlines()) == 4:
        return "other"
    return "unreadable"


class Faults:
    """Counts and logs the calls of a device's adb client; fails one."""

    def __init__(
        self,
        phone: Phone,
        device: BarePin,
        fail_at: int | None,
        kind: str,
        *,
        swap: bool,
    ) -> None:
        self.phone = phone
        self.device = device
        self.fail_at = fail_at
        self.kind = kind
        self.swap = swap
        self.expected = phone.identity_bytes()  # the device the run starts with
        self.log: list[Entry] = []
        for method in ("devices", "shell"):
            original = getattr(device._client, method)
            setattr(device._client, method, self._wrap(original))

    def _wrap(self, original: Callable[..., object]) -> Callable[..., object]:
        def call(*args: object, **kwargs: object) -> object:
            # The command is the second positional argument or `command`.
            if "command" in kwargs:
                given = kwargs["command"]
            else:
                given = args[1] if len(args) > 1 else None
            command = None if given is None else str(given)
            number = kwargs.get("transport_id")
            broken = self.device._broken is not None
            requests = self.phone.server.requests
            seen = len(requests)

            def entry(
                *,
                ok: bool = True,
                interrupted: bool = False,
                answer: str = "",
                ready: int | None = None,
            ) -> Entry:
                sent = f"shell:{command}" in requests[seen:]
                return Entry(
                    command, number, ok, broken, sent, answer, interrupted, ready
                )

            try:
                if len(self.log) + 1 == self.fail_at:
                    if self.kind == "reply_lost":
                        original(*args, **kwargs)  # it reached the adb server
                    if self.swap:
                        self.phone.identity = self.phone.identity._replace(
                            boot_id=OTHER_BOOT
                        )
                    error = KINDS[self.kind]()
                    raise error
                result = original(*args, **kwargs)
            except BaseException as error:
                interrupted = not isinstance(error, Exception)
                self.log.append(entry(ok=False, interrupted=interrupted))
                raise
            if command is None:
                ready = ready_number(result)  # ty: ignore[invalid-argument-type]
                self.log.append(entry(ready=ready))
            elif command == IDENTITY_COMMAND:
                answer = judge(result, self.expected)  # ty: ignore[invalid-argument-type]
                self.log.append(entry(answer=answer))
            else:
                self.log.append(entry())
            return result

        return call


def run_script(
    phone: Phone, fail_at: int | None, kind: str, *, swap: bool
) -> list[Entry]:
    """Run the script on a new device with one fault; return its calls."""
    phone.identity = phone.identity._replace(boot_id=BOOT)
    phone.listed((TRANSPORT, "device"))
    device = unpinned(phone)
    waits = Waits(device, [])
    faults = Faults(phone, device, fail_at, kind, swap=swap)

    def step(call: Callable[..., object], *args: object) -> None:
        with contextlib.suppress(AdbwireError, ValueError, KeyboardInterrupt):
            call(*args)

    step(device.pin_transport)
    step(read, device)
    approved = _Dispatch(None, device.pin_epoch)
    step(send, device)
    step(read, device)
    step(send, device, approved)
    step(send, device)
    phone.listed((NEW, "device"))
    step(send, device)
    step(read, device)
    step(send, device)
    phone.listed((NEW, "offline"))
    waits.changes.append(phone.to_list((NEW, "device")))
    step(read, device)
    phone.listed((NEW, "device"))  # also when the fault left no wait
    step(send, device, _Dispatch(None, device.pin_epoch))
    step(send, device)
    return faults.log


def violations(log: list[Entry]) -> list[str]:
    """Inputs that went out through a number that had no current proof, and
    anything that was asked after the pin had ended."""
    proven: object = None  # the number of the current proof
    first_proof = False
    ended = False
    found = []
    for index, entry in enumerate(log):
        if entry.broken or ended:
            found.append(f"#{index} {entry.command!r} after the pin failed")
        by_number = isinstance(entry.number, int)
        if entry.sent and entry.command == IDENTITY_COMMAND and not by_number:
            found.append(f"#{index} an identity read through {entry.number!r}")
        if (
            entry.sent
            and entry.command == INPUT
            and (not by_number or entry.number != proven)
        ):
            found.append(f"#{index} {INPUT!r} on {entry.number} without a proof")
        if not entry.ok:
            proven = None
            if entry.interrupted or not first_proof:
                ended = True
        elif entry.command == IDENTITY_COMMAND:
            # The last identity read counts: one that proves nothing also takes
            # an earlier proof back.
            proven = None
            if entry.answer == "other":
                ended = True
            elif entry.answer == "unreadable":
                ended = ended or not first_proof
            elif entry.answer == "same" and entry.sent and by_number:
                first_proof = True
                proven = entry.number
        elif entry.command is None and entry.ready != proven:
            proven = None  # the number is gone, not ready, or not the only one
    return found


def inputs(log: list[Entry]) -> list[object]:
    """The numbers the inputs of `log` went to."""
    return [entry.number for entry in log if entry.sent and entry.command == INPUT]


def test_the_script_without_faults_sends_every_input(fake_adb):
    # So the faults have inputs to hit, before and after a move and a wait.
    # One more input meets the renumbered transport and is refused.
    log = run_script(Phone(fake_adb), None, "broken", swap=False)
    assert inputs(log) == [TRANSPORT] * 3 + [NEW] * 3
    assert all(entry.ok for entry in log)
    assert violations(log) == []


LISTING_ENTRY = Entry(None, None, ready=TRANSPORT)
FAILED = Entry(None, None, ok=False)
PROOF = Entry(IDENTITY_COMMAND, TRANSPORT, sent=True, answer="same")
PROOF_NEW = PROOF._replace(number=NEW)
GOOD = Entry(INPUT, TRANSPORT, sent=True)
GOOD_NEW = GOOD._replace(number=NEW)


def test_the_check_judges_the_current_proof():
    assert violations([LISTING_ENTRY, PROOF, GOOD, FAILED, PROOF, GOOD]) == []
    # A refused input, or one that only reached the client, is none.
    refused_input = GOOD._replace(sent=False, ok=False)
    assert violations([PROOF, FAILED, refused_input]) == []
    assert len(violations([LISTING_ENTRY, PROOF, FAILED, GOOD])) == 1
    # A proof from before the failure, or through another number, is none.
    assert len(violations([PROOF, FAILED, GOOD])) == 1
    assert len(violations([PROOF, FAILED, PROOF_NEW, GOOD])) == 1
    # The current proof is the last one: the one before it is replaced.
    assert len(violations([PROOF, PROOF_NEW, GOOD])) == 1
    assert violations([PROOF, PROOF_NEW, GOOD_NEW]) == []
    # A failure after a proof takes it back.
    assert len(violations([PROOF, FAILED, PROOF, FAILED, GOOD])) == 1
    # An input that was sent and then raised was sent all the same.
    assert len(violations([PROOF, FAILED, GOOD._replace(ok=False)])) == 1


def test_the_check_wants_a_number_for_every_proof_and_input():
    by_serial = PROOF._replace(number=None)
    no_number = GOOD._replace(number=None)
    # A proof and an input by serial name no transport.
    assert len(violations([PROOF, FAILED, by_serial, no_number])) == 2
    assert len(violations([by_serial, no_number])) == 2
    # A proof by serial is none, and takes an earlier one back.
    assert len(violations([PROOF, FAILED, by_serial, GOOD])) == 2
    assert len(violations([PROOF, by_serial, GOOD])) == 2
    # ... and it is no first proof.
    assert len(violations([by_serial, FAILED, PROOF])) == 2
    # An identity that was never asked for, or never judged, proves nothing.
    assert len(violations([PROOF._replace(sent=False), GOOD])) == 1
    assert len(violations([PROOF._replace(answer=""), GOOD])) == 1


def test_the_check_follows_the_listings():
    gone = Entry(None, None, ready=NEW)
    nobody = Entry(None, None, ready=None)
    assert len(violations([PROOF, gone, LISTING_ENTRY, GOOD])) == 1
    assert len(violations([PROOF, nobody, LISTING_ENTRY, GOOD])) == 1
    assert violations([PROOF, LISTING_ENTRY, GOOD]) == []
    # The number is back, and proven again.
    assert violations([PROOF, gone, PROOF, LISTING_ENTRY, GOOD]) == []


def test_the_check_ends_the_pin_by_itself():
    # A later call is one too many after the identity of another device, an
    # interrupt, or a failed first proof.
    other = PROOF._replace(answer="other")
    unreadable = PROOF._replace(answer="unreadable")
    interrupt = FAILED._replace(interrupted=True)
    assert len(violations([PROOF, other, LISTING_ENTRY])) == 1
    assert len(violations([PROOF, interrupt, LISTING_ENTRY])) == 1
    assert len(violations([FAILED, LISTING_ENTRY])) == 1
    assert len(violations([LISTING_ENTRY, FAILED, PROOF])) == 1
    assert len(violations([unreadable, LISTING_ENTRY])) == 1
    # A failure, or an unreadable answer, after the first proof does not end it.
    assert violations([PROOF, FAILED, PROOF, LISTING_ENTRY]) == []
    assert violations([PROOF, unreadable, LISTING_ENTRY]) == []
    # ... but nothing is proven then.
    assert len(violations([PROOF, unreadable, GOOD])) == 1
    # What the device itself reports as failed counts too.
    assert len(violations([PROOF, FAILED, LISTING_ENTRY._replace(broken=True)])) == 1


@pytest.mark.parametrize(
    ("entries", "number"),
    [
        ([(TRANSPORT, "device")], TRANSPORT),
        ([(TRANSPORT, "device"), (NEW, "offline")], TRANSPORT),
        ([(TRANSPORT, "device"), (NEW, "device", OTHER_SERIAL)], TRANSPORT),
        ([], None),
        ([(TRANSPORT, "offline")], None),
        ([(TRANSPORT, "recovery")], None),
        ([(TRANSPORT, "device"), (NEW, "device")], None),
        ([(TRANSPORT, "device"), (NEW, "recovery")], None),
        ([(TRANSPORT, "device"), (TRANSPORT, "offline", OTHER_SERIAL)], None),
    ],
)
def test_the_log_records_the_number_a_listing_shows(fake_adb, entries, number):
    phone = Phone(fake_adb)
    device, _ = pinned(phone)
    faults = Faults(phone, device, None, "broken", swap=False)
    phone.listed(*entries)
    device._client.devices()
    assert faults.log == [Entry(None, None, ready=number)]


def other_identity(phone: Phone) -> bytes:
    """What another device (another boot id) answers to the identity read."""
    mine = phone.identity
    phone.identity = mine._replace(boot_id=OTHER_BOOT)
    answer = phone.identity_bytes()
    phone.identity = mine
    return answer


def test_the_log_records_what_reached_the_server(fake_adb, monkeypatch):
    phone = Phone(fake_adb)
    device, _ = pinned(phone)
    faults = Faults(phone, device, None, "broken", swap=False)
    client = device._client

    send(device)
    listing, ordinary = faults.log
    assert listing == LISTING_ENTRY
    assert ordinary == Entry(INPUT, TRANSPORT, sent=True)

    # The same request by keyword arguments is the same entry.
    client.shell(serial=SERIAL, command=INPUT, transport_id=TRANSPORT)
    assert faults.log == [listing, ordinary, ordinary]

    # Stopped by the last check, after the device was selected: not written.
    monkeypatch.setattr(pin, "_monotonic", lambda: 50.0)
    with pytest.raises(DeviceNotFoundError):
        send(device, _Dispatch(49.0, None))
    assert faults.log[-1] == Entry(INPUT, TRANSPORT, ok=False)
    assert phone.asked[-1] == selected(TRANSPORT)

    # The identity read: the device's own, another one's, and one nobody can read.
    client.shell(SERIAL, IDENTITY_COMMAND, transport_id=TRANSPORT)
    assert faults.log[-1].answer == "same"
    phone.identity_replies.append(other_identity(phone))
    client.shell(SERIAL, IDENTITY_COMMAND, transport_id=TRANSPORT)
    assert faults.log[-1].answer == "other"
    phone.identity_replies.append(b"not an identity\n")
    client.shell(SERIAL, IDENTITY_COMMAND, transport_id=TRANSPORT)
    assert faults.log[-1].answer == "unreadable"
    assert all(entry.ok and not entry.broken for entry in faults.log[:3])


def test_a_lost_reply_is_logged_as_sent_and_failed(fake_adb):
    phone = Phone(fake_adb)
    device, _ = pinned(phone)
    faults = Faults(phone, device, 2, "reply_lost", swap=False)  # after the listing
    with pytest.raises(AdbError):
        send(device)
    assert faults.log[-1] == Entry(INPUT, TRANSPORT, ok=False, sent=True)
    assert inputs(faults.log) == [TRANSPORT]
    assert phone.asked[-1] == INPUT_REQUEST


@pytest.mark.parametrize("swap", [False, True], ids=["same", "swapped"])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_request_failed_once_keeps_the_rule(fake_adb, kind, swap):
    phone = Phone(fake_adb)
    total = len(run_script(phone, None, kind, swap=swap))
    broken_runs: dict[int, list[str]] = {}
    sent_after = 0
    for fail_at in range(1, total + 1):
        log = run_script(phone, fail_at, kind, swap=swap)
        assert len(log) >= fail_at
        assert not log[fail_at - 1].ok  # the fault happened
        sent_after += len(inputs(log[fail_at:]))
        if found := violations(log):
            broken_runs[fail_at] = found
    assert broken_runs == {}
    # The same device gets inputs again after a new proof, so the check had
    # something to judge; an interrupt ends the pin.
    assert (sent_after > 0) == (not swap and kind != "interrupt")
