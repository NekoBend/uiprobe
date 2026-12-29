# Copied from NekoBend/adbwire, tests/pin_device.py, commit 2e00ed0feb2fa780cbfa0f42660838d52d29ccff.
"""A small fake device behind the fake adb server, for the tests of the pin.

`Phone` is the device: how the adb server lists it and what it answers to the
identity read. `pinned` makes a bare `_PinMixin` device pinned to it, with a
clock that only its own pause moves (`Waits`), so no test waits. Every test
reads what the adb server was asked (`Phone.asked`): a request refused before
the device was selected leaves only the listing there; one stopped by the last
check leaves the listing and the selection.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from adbwire.errors import DeviceNotFoundError
from adbwire.pin import _PinMixin
from adbwire.select import IDENTITY_COMMAND, DeviceIdentity

if TYPE_CHECKING:
    from collections.abc import Callable

    from adbwire.select import _Dispatch

    from .fake_adb_server import FakeAdbServer, Reply, Response

SERIAL = "emulator-5554"
OTHER_SERIAL = "emulator-5556"
# The number the adb server gives the device at first.
TRANSPORT = 7
BOOT = "3ea6a12b-8379-445f-852a-73a2c4c3ff17"
OTHER_BOOT = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"

# A read and an input, and the requests they end in.
READ = "getprop ro.product.model"
INPUT = "input keyevent 4"
LISTING = "host:devices-l"
IDENTITY_REQUEST = f"shell:{IDENTITY_COMMAND}"
READ_REQUEST = f"shell:{READ}"
INPUT_REQUEST = f"shell:{INPUT}"

# details["reason"] of a failed pin (a literal in adbwire.pin).
DEVICE_CHANGED = "device_changed"


def selected(number: int) -> str:
    """The request that selects transport `number`."""
    return f"host:transport-id:{number}"


class BarePin(_PinMixin):
    """A pinned device with no other mixin."""


class Phone:
    """The device behind the fake adb server.

    The server runs in strict mode: a command other than the identity read,
    `READ`, `INPUT` and `commands` fails the test.

    Attributes:
        identity: What the identity read answers now. Another `boot_id` makes
            it another device, an empty one a device that hides it.
        identity_replies: Answers to the next identity reads, each used once,
            before `identity` counts again. A callable is asked when the
            command arrives, so it can also move a clock.
    """

    def __init__(
        self,
        server: FakeAdbServer,
        *,
        number: int = TRANSPORT,
        commands: tuple[str, ...] = (),
    ) -> None:
        self.server = server
        self.identity = DeviceIdentity(
            emulator=True,
            serialno="EMULATOR36X1X9X0",
            fingerprint="google/sdk/emu:16/BP22/1:userdebug/dev-keys",
            boot_id=BOOT,
        )
        self.identity_replies: list[Response] = []
        self._mark = 0
        server.allow_only(
            {"shell": [IDENTITY_COMMAND, READ, INPUT, *commands]}, serial=SERIAL
        )
        server.on_shell(SERIAL, IDENTITY_COMMAND, self._answer_identity)
        server.on_shell(SERIAL, re.compile(""), b"ok\n")
        self.listed((number, "device"))

    def listed(self, *entries: tuple[int, str] | tuple[int, str, str]) -> None:
        """List exactly `entries`: (number, state), or with another serial."""
        self.server.devices[:] = [
            {
                "serial": entry[2] if len(entry) > 2 else SERIAL,
                "state": entry[1],
                "transport_id": entry[0],
            }
            for entry in entries
        ]

    def to_list(
        self, *entries: tuple[int, str] | tuple[int, str, str]
    ) -> Callable[[], None]:
        """`listed` for later, as a change of `Waits`."""
        return lambda: self.listed(*entries)

    def hide_boot_id(self) -> None:
        self.identity = self.identity._replace(boot_id="")

    def identity_bytes(self) -> bytes:
        """`identity` as the device prints it."""
        emulator, *rest = self.identity
        return "".join(
            f"{line}\n" for line in ("1" if emulator else "0", *rest)
        ).encode()

    def _answer_identity(self, command: str) -> Reply:
        if not self.identity_replies:
            return self.identity_bytes()
        reply = self.identity_replies.pop(0)
        return reply(command) if callable(reply) else reply  # ty: ignore[invalid-explicit-return]

    def mark(self) -> None:
        """Let `asked` start here."""
        self._mark = len(self.server.requests)

    @property
    def asked(self) -> list[str]:
        """What the adb server was asked since `mark`, in order."""
        return self.server.requests[self._mark :]


class Waits:
    """The device's clock and pause: each pause runs the next change."""

    def __init__(self, device: BarePin, changes: list[Callable[[], None]]) -> None:
        self.now = 100.0
        self.pauses: list[float] = []
        self.changes = changes
        device._clock = self.clock  # the test seam of the device state
        device._sleep = self.sleep

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds
        if self.changes:
            self.changes.pop(0)()


def unpinned(phone: Phone) -> BarePin:
    """A device chosen but not pinned yet; `Phone.asked` starts after it."""
    device = BarePin(adb_server=phone.server.address)
    Waits(device, [])
    phone.mark()
    return device


def pinned(phone: Phone, *changes: Callable[[], None]) -> tuple[BarePin, Waits]:
    """A pinned device and its clock; `Phone.asked` starts after the pin."""
    device = BarePin(adb_server=phone.server.address, pin=True)
    waits = Waits(device, list(changes))
    phone.mark()
    return device, waits


def read(device: BarePin) -> str:
    """A request that may follow the device."""
    return device._shell_text(READ, read_only=True)


def send(device: BarePin, dispatch: _Dispatch | None = None) -> str:
    """A request that changes the device."""
    return device._shell_text(INPUT, dispatch=dispatch)


def refused(
    call: Callable[[], object], reason: str, match: str | None = None
) -> DeviceNotFoundError:
    """Check that `call` is refused with `reason`; return the error."""
    with pytest.raises(DeviceNotFoundError, match=match) as caught:
        call()
    assert caught.value.details["reason"] == reason
    return caught.value


def raising(error: BaseException) -> Callable[[], None]:
    """A function that raises `error`."""

    def fail() -> None:
        raise error

    return fail


def before_call(
    device: BarePin, method: str, action: Callable[[], object], *, skip: int = 0
) -> None:
    """Run `action` once, right before a later call of `method` (``devices``
    or ``shell``) of the device's adb client: the next one, or the one after
    `skip` more. An action that raises fails that call before it reaches the
    adb server."""
    client = device._client
    original = getattr(client, method)
    left = [skip + 1]

    def call(*args: object, **kwargs: object) -> object:
        left[0] -= 1
        if left[0] == 0:
            action()
        return original(*args, **kwargs)

    setattr(client, method, call)
