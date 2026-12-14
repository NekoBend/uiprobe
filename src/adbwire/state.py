"""`_DeviceState`: the state of one `Device`, set in `__init__`."""

from __future__ import annotations

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of Device's methods.
import os  # noqa: TC003
import time
from typing import TYPE_CHECKING

from adbwire.select import (
    DeviceIdentity,
    _check_serial,
    _Dispatch,
    _make_client,
    select_device,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import ClassVar

    from adbwire.adb import DeviceInfo
    from adbwire.errors import DeviceNotFoundError


class _DeviceState:
    """Where every mixin of `Device` finds the state of one device.

    `_TOOL_ADB_VARIABLE` is the tool's own variable that names adb, read
    before ``ADBWIRE_ADB`` when adb is looked for (see `find_adb`); None
    reads ``ADBWIRE_ADB`` only. A tool's `Device` class sets it.
    """

    # No annotation here: the class keeps no run-time annotation (see below).
    _TOOL_ADB_VARIABLE = None

    def __init__(
        self,
        serial: str | None = None,
        *,
        adb_server: str | None = None,
        adb: str | os.PathLike[str] | None = None,
        start_server: bool = True,
        pin: bool = False,
    ) -> None:
        if isinstance(serial, str):
            serial = str.__str__(serial)  # a plain str from here on
        _check_serial(serial)
        if not isinstance(pin, bool):
            msg = f"pin must be a bool, not {type(pin).__name__}"
            raise TypeError(msg)
        self._client = _make_client(
            adb_server,
            adb,
            start_server=start_server,
            tool_variable=self._TOOL_ADB_VARIABLE,
        )
        self._info = select_device(self._client.devices(), serial)
        self._api_level: int | None = None
        self._api_level_known = False
        self._several_seen = False  # see _displays_seen
        # The latest dump with several displays named another focused display.
        self._other_display = False
        # Typed in _ReadState (the read layer owns the Screen type).
        self._latest_screen = None
        # True when the latest screen's display came from `wm size`, False when
        # it is the extent of the dumped windows; always set with the screen.
        self._latest_display_measured = False
        # The clock and the pause of `launch`; tests replace them.
        self._clock: Callable[[], float] = time.monotonic
        self._sleep: Callable[[float], None] = time.sleep
        # Set by `pin_transport`: every later request uses this transport, and
        # the identity read through it is what the device must keep.
        self._transport_id: int | None = None
        self._pinned_identity: DeviceIdentity | None = None
        self._repins: list[tuple[int, int]] = []
        self._pin_watch: Callable[[], bool] | None = None
        self._repinning = False  # inside a re-pin: no second one
        self._reconnects = 0  # times the device had to be proven again
        # Moves on every event that makes earlier reads doubtful: a failed
        # request on the pin, a wait, a move, a failed pin. `_proven` is its
        # value when the identity was last proven on the current number.
        self._epoch = 0
        self._proven = 0
        self._broken: tuple[str, dict[str, object]] | None = None  # failed pin
        # Requests that did not succeed, pinned or not; and how many launches
        # are past their first request (no adb server is started for them).
        self._failed_requests = 0
        # Starts (``am start -W``) the device answered: the crawl counts a
        # restart when this grows, whatever happens after the answer.
        self._starts_answered = 0
        self._launch_holds = 0
        if pin:
            # Right after the listing, so the identity is the chosen device's.
            self.pin_transport()

    if TYPE_CHECKING:
        # How the commands a mixin sends that change the device start: each
        # sending mixin assigns its own in its class body, and `_PinMixin`
        # gathers them into the floor of every Device class.
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]]
        _TOOL_ADB_VARIABLE: ClassVar[str | None]

        # What the mixins define, for the type checker only (these lines do not
        # run).
        @property
        def serial(self) -> str: ...
        @property
        def transport_id(self) -> int | None: ...
        def _pin(self, *, strict: bool = False) -> dict[str, int]: ...
        def _call[T](
            self,
            send: Callable[..., T],
            *,
            strict: bool,
            changing: bool,
            dispatch: _Dispatch | None = None,
        ) -> T: ...
        def _time_up(self) -> DeviceNotFoundError: ...
        def _dispatch_guard(
            self, epoch: int, dispatch: _Dispatch | None
        ) -> Callable[[], None]: ...
        def _check_listed(self, *, strict: bool = False) -> None: ...
        def _changed(
            self, why: str = "does not lead to that device any more"
        ) -> DeviceNotFoundError: ...
        def _fail(self, error: DeviceNotFoundError) -> DeviceNotFoundError: ...
        def _doubt[E: Exception](self, failure: E) -> E: ...
        def _interrupted(self, error: BaseException) -> None: ...
        def _broken_error(self) -> DeviceNotFoundError: ...
        def _same_device(self, found: DeviceIdentity | None) -> bool: ...
        def _stop_if_watched(self) -> None: ...
        def _count_reconnect(self) -> None: ...
        def _repin(self) -> None: ...
        def _candidate(self, old: int) -> int | None: ...
        def _move(self, old: int, new: int) -> None: ...
        def _identity_through(self, transport: int) -> DeviceIdentity | None: ...
        def _first_proof(self) -> tuple[int, DeviceIdentity]: ...
        def pin_transport(self) -> int: ...
        @property
        def pinned_identity(self) -> DeviceIdentity | None: ...
        @property
        def can_repin(self) -> bool: ...
        @property
        def repins(self) -> tuple[tuple[int, int], ...]: ...
        @property
        def reconnects(self) -> int: ...
        @property
        def pin_epoch(self) -> int: ...
        @property
        def pin_watch(self) -> Callable[[], bool] | None: ...
        def set_pin_watch(self, watch: Callable[[], bool] | None) -> None: ...
        @property
        def info(self) -> DeviceInfo: ...
        def _shell(self, command: str, *, read_only: bool = False) -> str: ...
        def _extras(self, guard: Callable[[], None] | None) -> dict[str, object]: ...
        def _shell_text(
            self,
            command: str,
            *,
            timeout: float | None = None,
            strict: bool = False,
            dispatch: _Dispatch | None = None,
            read_only: bool = False,
        ) -> str: ...
