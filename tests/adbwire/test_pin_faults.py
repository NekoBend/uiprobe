"""Fail every adb request of a fixed script once, in turn, and check the rule
of the pin, with adbwire alone.

The rule: an input goes out only through a number that is the current proof,
that is, the number of the last identity read that came from the pinned
device, with no call that failed since; once the pin has ended (an interrupt,
another device's identity, a failed call before the first proof), nothing
goes out at all. The script covers every client call from `pin_transport()`
on (the listing of the constructor comes before): it pins a device, reads and
sends, has the device renumbered and has it away for a moment; its caller
swallows every error and goes on. Each run fails exactly one call of the adb
client (the N-th) with one kind of error, for every N. The kind
``reply_lost`` lets the request reach the adb server first.

In the swapped variant the device turns into another one (another boot id) at
the moment of the failure: the next identity read then ends the pin, so no
input may go out after it at all.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, NamedTuple

import pytest

from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    AdbwireError,
    DeviceNotFoundError,
    DeviceOfflineError,
)
from adbwire.select import IDENTITY_COMMAND, _Dispatch

from .pin_device import (
    BOOT,
    INPUT,
    OTHER_BOOT,
    TRANSPORT,
    Phone,
    Waits,
    read,
    send,
    unpinned,
)

if TYPE_CHECKING:
    from collections.abc import Callable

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
    # An identity read that was answered by the pinned device.
    same: bool = False
    # The call was left by an interrupt, not by an error.
    interrupted: bool = False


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
        self.pinned_identity = phone.identity  # the device the run starts with
        self.log: list[Entry] = []
        for method in ("devices", "shell"):
            original = getattr(device._client, method)
            setattr(device._client, method, self._wrap(original))

    def _wrap(self, original: Callable[..., object]) -> Callable[..., object]:
        def call(*args: object, **kwargs: object) -> object:
            command = str(args[1]) if args else None
            number = kwargs.get("transport_id")
            broken = self.device._broken is not None
            requests = self.phone.server.requests
            seen = len(requests)

            def entry(**more: bool) -> Entry:
                sent = f"shell:{command}" in requests[seen:]
                return Entry(command, number, broken=broken, sent=sent, **more)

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
            same = (
                command == IDENTITY_COMMAND
                and self.phone.identity == self.pinned_identity
            )
            self.log.append(entry(same=same))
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
        if (
            entry.sent
            and entry.command == INPUT
            and (not isinstance(entry.number, int) or entry.number != proven)
        ):
            found.append(f"#{index} {INPUT!r} on {entry.number} without a proof")
        if not entry.ok:
            proven = None
            if entry.interrupted or not first_proof:
                ended = True
        elif entry.command == IDENTITY_COMMAND:
            if not entry.same:
                ended = True  # another device answered
            else:
                first_proof = True
                if isinstance(entry.number, int):
                    proven = entry.number
    return found


def inputs(log: list[Entry]) -> list[object]:
    """The numbers the inputs of `log` went to."""
    return [entry.number for entry in log if entry.ok and entry.command == INPUT]


def test_the_script_without_faults_sends_every_input(fake_adb):
    # So the faults have inputs to hit, before and after a move and a wait.
    # One more input meets the renumbered transport and is refused.
    log = run_script(Phone(fake_adb), None, "broken", swap=False)
    assert inputs(log) == [TRANSPORT] * 3 + [NEW] * 3
    assert all(entry.ok for entry in log)
    assert violations(log) == []


def test_the_check_judges_the_current_proof():
    listing = Entry(None, None)
    failed = Entry(None, None, ok=False)
    proof = Entry(IDENTITY_COMMAND, TRANSPORT, same=True)
    proof_new = proof._replace(number=NEW)
    good = Entry(INPUT, TRANSPORT, sent=True)
    good_new = good._replace(number=NEW)
    assert violations([listing, proof, good, failed, proof, good]) == []
    # A refused input, or one that only reached the client, is none.
    assert violations([proof, failed, good._replace(sent=False, ok=False)]) == []
    assert len(violations([listing, proof, failed, good])) == 1
    # A proof from before the failure, or through another number, is none.
    assert len(violations([proof, failed, good])) == 1
    assert len(violations([proof, failed, proof_new, good])) == 1
    # The current proof is the last one: the one before it is replaced.
    assert len(violations([proof, proof_new, good])) == 1
    assert violations([proof, proof_new, good_new]) == []
    # A failure after a proof takes it back.
    assert len(violations([proof, failed, proof, failed, good])) == 1
    # An input that was sent and then raised was sent all the same.
    assert len(violations([proof, failed, good._replace(ok=False)])) == 1
    # A proof and an input by serial name no transport.
    by_serial = Entry(IDENTITY_COMMAND, None, same=True)
    assert len(violations([proof, failed, by_serial, good._replace(number=None)])) == 1
    assert len(violations([by_serial, good._replace(number=None)])) == 1


def test_the_check_ends_the_pin_by_itself():
    listing = Entry(None, None)
    failed = Entry(None, None, ok=False)
    proof = Entry(IDENTITY_COMMAND, TRANSPORT, same=True)
    # Whatever the device says about itself, a later call is one too many after
    # the identity of another device, an interrupt, or a failed first proof.
    other = proof._replace(same=False)
    assert len(violations([proof, other, listing])) == 1
    assert len(violations([proof, failed._replace(interrupted=True), listing])) == 1
    assert len(violations([failed, listing])) == 1
    assert len(violations([listing, failed, proof])) == 1
    # A failure after the first proof does not end the pin.
    assert violations([proof, failed, proof, listing]) == []
    # What the device itself reports as failed counts too.
    assert len(violations([proof, failed, listing._replace(broken=True)])) == 1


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
