"""Fail every request of a session of reads once, in turn, and check the pin rule.

The rule: every request selects the pinned number, never the serial. After a
request failed, nothing is read until the identity was read again through that
number and is the one that was pinned; once the pin failed, nothing goes out at
all. A session makes each read of ``uiprobe.Device`` and goes on after an error as
a careless caller would. It fails exactly one call of the adb client (the N-th)
with one kind of error, for every N of the session without faults. The kind
``reply_lost`` lets the request reach the server and then fails it. One more read
follows, which is never the one that fails, so that a proof that got lost in the last
read of the session shows too.

In the swapped variant the device turns into another one (another boot id) at the
moment of the failure: then only its identity may be read after it.

adbwire's own tests do the same with a bare device. This one shows that no read
goes around the pin, one that swallows an error included.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest

from adbwire.adb import AdbClient
from tests.adbwire.fake_adb_server import FakeAdbServer
from tests.device.test_pin import OTHER_BOOT, READS, SCREENS, SERIAL, TRANSPORT
from tests.fake_device import FakeAndroid
from tests.pin_requests import IDENTITY, through, violations
from uiprobe import Device
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    UiprobeError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

KINDS: dict[str, Callable[[], Exception]] = {
    "offline": lambda: DeviceOfflineError("device offline", details={}),
    "not_found": lambda: DeviceNotFoundError("not found", details={}),
    "server_gone": lambda: AdbServerUnavailableError("unavailable", details={}),
    "broken": lambda: AdbError("connection closed", details={}),
    "reply_lost": lambda: AdbError("connection closed", details={}),
    # Not an adb error at all: the rule must not depend on the kind of error.
    "other": lambda: ValueError("address family not supported"),
}


class Session:
    """Pins a device, then makes every read; the `fail_at`-th client call after
    the pin fails."""

    def __init__(self, fail_at: int | None, kind: str, *, swap: bool = False) -> None:
        self.fail_at = fail_at
        self.kind = kind
        self.swap = swap
        self.calls = 0  # those that can fail: the last read's are not counted
        self.faults = 0  # how many calls failed
        self.before: list[str] = []  # what the server got up to the fault
        self.after: list[str] = []  # and from it on
        self.late: list[str] = []  # and after a read that found the pin failed

    def run(self, monkeypatch: pytest.MonkeyPatch) -> Session:
        with FakeAdbServer() as server, monkeypatch.context() as patch:
            android = FakeAndroid(
                server, SERIAL, SCREENS, start="main", transport_id=TRANSPORT
            )
            device = Device(adb_server=server.address, pin=True)
            ticks = [0.0]

            def clock() -> float:
                ticks[0] += 0.25
                return ticks[0]

            device._clock = clock  # the test seam of Device: no real waiting
            device._sleep = lambda _seconds: None
            faults: list[int] = []

            def wrap(original: Callable[..., object]) -> Callable[..., object]:
                def call(*args: object, **kwargs: object) -> object:
                    self.calls += 1
                    if self.calls != self.fail_at:
                        return original(*args, **kwargs)
                    if self.kind == "reply_lost":
                        original(*args, **kwargs)  # it reached the server
                    if self.swap:
                        android.boot_id = OTHER_BOOT
                    faults.append(len(server.requests))
                    error = KINDS[self.kind]()
                    raise error

                return call

            for method in ("devices", "shell", "exec_out"):
                patch.setattr(AdbClient, method, wrap(getattr(AdbClient, method)))
            ended: int | None = None
            for number, read in enumerate([*READS.values(), Device.foreground]):
                if number == len(READS):
                    patch.undo()  # the last read goes to the client as it is
                with contextlib.suppress(UiprobeError, ValueError):
                    read(device)
                if ended is None and device._broken is not None:
                    ended = len(server.requests)
            self.faults = len(faults)
            [at] = faults or [len(server.requests)]
            self.before, self.after = server.requests[:at], server.requests[at:]
            self.late = [] if ended is None else server.requests[ended:]
        return self

    def violations(self) -> list[str]:
        """Everything that the rule forbids. The fault takes the proof away, so
        what follows it is checked on its own."""
        return [
            *violations(self.before, TRANSPORT),
            *violations(self.after, TRANSPORT, same=not self.swap),
            *(f"{request!r} after the pin failed" for request in self.late),
        ]


@pytest.mark.parametrize("swap", [False, True], ids=["same", "swapped"])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_request_failed_once_keeps_the_pin_rule(monkeypatch, kind, swap) -> None:
    whole = Session(None, kind).run(monkeypatch)
    assert whole.violations() == []
    assert whole.calls > 30
    broken: dict[int, list[str]] = {}
    read_after = 0
    for fail_at in range(1, whole.calls + 1):
        session = Session(fail_at, kind, swap=swap).run(monkeypatch)
        assert session.faults == 1, fail_at
        # Whatever failed, the next service that is asked for is the identity.
        assert through(session.after, TRANSPORT)[:1] == [IDENTITY], fail_at
        if found := session.violations():
            broken[fail_at] = found
        read_after += set(through(session.after, TRANSPORT)) > {IDENTITY}
    assert broken == {}, f"{kind}: {len(broken)} of {whole.calls} positions"
    # The same device is read again after a proof; another one never.
    assert (read_after > 0) is not swap
