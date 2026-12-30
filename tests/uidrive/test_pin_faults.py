"""Fail every request of a short session once, in turn, and check the pin rule.

The rule: every request selects the pinned number, never the serial. After a
request failed, no read and no input goes out until the identity was read again
through that number and is the one that was pinned; once the pin failed,
nothing goes out at all. Each session reads the
device and sends each kind of input, and goes on after an error as a careless
caller would. It fails exactly one call of the adb client (the N-th) with one
kind of error, for every N of the session without faults and every kind. The
kind ``reply_lost`` lets the request reach the server and then fails it.

In the swapped variant the device turns into another one (another boot id) at
the moment of the failure: then only its identity may be read after it.

adbwire's own tests do the same with a bare device. This one shows that no read
or input method of the tools goes around the pin, a reader that swallows an
error included.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest

from adbwire.adb import AdbClient
from adbwire.select import IDENTITY_COMMAND
from tests.adbwire.fake_adb_server import FakeAdbServer
from tests.fake_device import El, FakeAndroid, Screen
from tests.pin_requests import violations
from uidrive import Device
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    UiprobeError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
TRANSPORT = 7
OTHER_BOOT = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 640), text="Shop", go="main"),)),
)

KINDS: dict[str, Callable[[], Exception]] = {
    "offline": lambda: DeviceOfflineError("device offline", details={}),
    "not_found": lambda: DeviceNotFoundError("not found", details={}),
    "server_gone": lambda: AdbServerUnavailableError("unavailable", details={}),
    "broken": lambda: AdbError("connection closed", details={}),
    "reply_lost": lambda: AdbError("connection closed", details={}),
    # Not an adb error at all: the rule must not depend on the kind of error.
    "other": lambda: ValueError("address family not supported"),
}

STEPS: tuple[Callable[[Device], object], ...] = (
    lambda d: d.dump(),
    lambda d: d.tap((50, 60)),
    lambda d: d.api_level(),
    lambda d: d.swipe((50, 300), (50, 100)),
    lambda d: d.foreground(),
    lambda d: d.key("back"),
    lambda d: d.keyboard_shown(),
    lambda d: d.type_text("abc"),
    lambda d: d.scroll_display("up"),
    lambda d: d.focused_window(),
    lambda d: d.scroll("up"),
    lambda d: d.window_at((10, 10)),
    lambda d: d._wheel_scroll((50, 60), 1),
)


class Session:
    """Counts the adb client calls, fails the `fail_at`-th, logs every call."""

    def __init__(self, fail_at: int | None, kind: str, *, swap: bool = False) -> None:
        self.fail_at = fail_at
        self.kind = kind
        self.swap = swap
        self.calls = 0
        self.failed_at: int | None = None  # index in `log`
        # (went through, method, command, transport number, the pin had failed)
        self.log: list[tuple[bool, str, str, object, bool]] = []
        self.identities: dict[int, object] = {}  # index in `log`: the answer
        self.requests: list[str] = []  # all that the server received
        self.failed_request: int | None = None  # index in `requests`
        self.ended_request: int | None = None  # the same, once the pin failed
        self.android: FakeAndroid | None = None
        self.device: Device | None = None

    def wrap(self, name: str, original: Callable[..., object]) -> Callable[..., object]:
        def call(client: AdbClient, *args: object, **kwargs: object) -> object:
            self.calls += 1
            command = "" if name == "devices" else str(args[1])
            number = kwargs.get("transport_id")
            broken = self.device is not None and self.device._broken is not None
            if self.calls == self.fail_at:
                if self.kind == "reply_lost":
                    original(client, *args, **kwargs)  # it reached the server
                if self.swap and self.android is not None:
                    self.android.boot_id = OTHER_BOOT
                self.failed_at = len(self.log)
                self.failed_request = len(self.requests)
                self.log.append((False, name, command, number, broken))
                error = KINDS[self.kind]()
                raise error
            result = original(client, *args, **kwargs)
            if command == IDENTITY_COMMAND:
                self.identities[len(self.log)] = result
            self.log.append((True, name, command, number, broken))
            return result

        return call

    def run(self, monkeypatch: pytest.MonkeyPatch) -> Session:
        with FakeAdbServer() as server, monkeypatch.context() as patch:
            self.requests = server.requests
            self.android = FakeAndroid(
                server,
                SERIAL,
                SCREENS,
                start="main",
                transport_id=TRANSPORT,
                general_swipes=True,
                wheel=True,
            )
            for method in ("devices", "shell", "exec_out"):
                original = getattr(AdbClient, method)
                patch.setattr(AdbClient, method, self.wrap(method, original))
            try:
                device = Device(adb_server=server.address, pin=True)
            except (UiprobeError, ValueError):
                return self  # the fault hit the choice or the first pin
            self.device = device
            ticks = [0.0]

            def clock() -> float:
                ticks[0] += 0.25
                return ticks[0]

            device._clock = clock  # the test seam of Device: no real waiting
            device._sleep = lambda _seconds: None
            for step in STEPS:
                with contextlib.suppress(UiprobeError, ValueError):
                    step(device)
                if self.ended_request is None and device._broken is not None:
                    self.ended_request = len(self.requests)
        return self

    def inputs(self) -> list[str]:
        return [c for ok, _, c, _, _ in self.log if ok and c.startswith("input ")]

    def violations(self) -> list[str]:
        """Everything in the whole session that the rule forbids.

        The requests that the server received show all that went out, also
        past the logged client calls. The fault takes the proof away, so what
        follows it is checked on its own. The log of the calls also knows the
        answers and whether the pin had failed.
        """
        found = violations(self.requests, TRANSPORT)
        if self.failed_request is not None:
            after = self.requests[self.failed_request :]
            found += violations(after, TRANSPORT, same=not self.swap)
        if self.ended_request is not None:
            late = self.requests[self.ended_request :]
            found += [f"{request!r} after the pin failed" for request in late]
        pinned = next(iter(self.identities.values()), None)
        proven = False
        for index, (ok, name, command, number, broken) in enumerate(self.log):
            if broken:
                found.append(f"#{index} {name} {command!r} after the pin failed")
            if name != "devices" and number != TRANSPORT:
                found.append(f"#{index} {command!r} to {number}, not the pinned number")
            elif command == IDENTITY_COMMAND:
                proven = proven or (ok and self.identities[index] == pinned)
            elif name != "devices" and not proven:
                found.append(f"#{index} {command!r} without a proof")
            if not ok:
                proven = False
        return found


def test_a_session_without_faults_sends_every_input(monkeypatch) -> None:
    session = Session(None, "offline").run(monkeypatch)
    # tap, swipe, key, text, two scrolls and the wheel
    assert len(session.inputs()) == 7
    assert session.violations() == []


@pytest.mark.parametrize("swap", [False, True], ids=["same", "swapped"])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_request_failed_once_keeps_the_pin_rule(monkeypatch, kind, swap) -> None:
    total = Session(None, kind).run(monkeypatch).calls
    assert total > 30
    broken: dict[int, list[str]] = {}
    sent_after = 0
    for fail_at in range(1, total + 1):
        session = Session(fail_at, kind, swap=swap).run(monkeypatch)
        assert session.failed_at is not None
        if found := session.violations():
            broken[fail_at] = found
        after = session.log[session.failed_at :]
        sent_after += any(ok and c.startswith("input ") for ok, _, c, _, _ in after)
    assert broken == {}, f"{kind}: {len(broken)} of {total} positions"
    # The same device takes inputs again after a proof; another one never.
    assert (sent_after > 0) is not swap
