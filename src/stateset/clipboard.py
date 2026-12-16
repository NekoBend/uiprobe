"""`_ClipboardSetMixin`: text on the device clipboard, through a helper.

The helper (`adbguest.clipjar`) is pushed to the device, run with
``app_process``, given the text on its input and later told to clear the
clipboard; afterwards one command proves the device and removes the jar and
its compiled copies. These methods send nothing on their own: the paste route
of the input side (`Device.paste_text` in `uidrive.clipboard`) calls
them around its own steps (the checks of the field and the paste key).
"""

from __future__ import annotations

import contextlib
import re
import shlex
from dataclasses import dataclass
from typing import Final

from adbguest.clipjar import DEVICE_JAR, pinned_jar, require_pinned
from adbwire.adb import STREAM_RESET, ExecStream
from adbwire.errors import AdbError, DeviceNotFoundError, InputFailedError
from adbwire.pin import _monotonic
from adbwire.select import _Dispatch
from stateset.state import _StateSetState
from uiprobe.errors import UiprobeError

OAT_DIRECTORY: Final = "/data/local/tmp/oat"
"""Where ART may leave the compiled copies of the jar (``<abi>/uiprobe-clip.odex``,
``.vdex`` and ``.art``) on some Android versions."""

HELPER_COMMAND: Final = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"
"""The exec command that runs the helper; the text goes to its input."""

HELPER_START_TIMEOUT: Final = 20.0
"""Seconds of silence allowed while the helper starts and sets the clipboard."""

HELPER_CLEAR_TIMEOUT: Final = 10.0
"""Seconds of silence allowed while the helper clears the clipboard."""

CLEANUP_CLEAR_TIMEOUT: Final = 3.0
"""Seconds the clean-up waits for the helper's last word."""

KNOWN_HELPER_ERRORS: Final = frozenset(
    {
        "java.lang.NoSuchMethodException",
        "java.lang.SecurityException",
        "java.lang.ClassNotFoundException",
        "java.lang.IllegalAccessException",
        "java.lang.IllegalArgumentException",
        "java.lang.IllegalStateException",
        "java.lang.NullPointerException",
        "java.lang.RuntimeException",
        "java.lang.Exception",
        "java.io.IOException",
        "android.os.RemoteException",
    }
)
"""The exception classes a helper error is reported as; any other is ``other``."""

JAR_MAY_REMAIN: Final = f"the helper jar may remain on the device at {DEVICE_JAR}"
CLIP_MAY_REMAIN: Final = (
    "the text may remain on the device clipboard: copy something else"
)

MAX_HELPER_NOISE: Final = 20
"""Lines the helper may print besides its own words before it is given up on."""

# The lines the clean-up command prints (`_cleanup_command`): how each starts,
# and the three that together say that everything is gone.
_CLEANUP_MARKERS: Final = (
    "uiprobe-rm:",
    "uiprobe-jar:",
    "uiprobe-oat:",
    "uiprobe-identity:",
)
_ALL_GONE: Final = frozenset({"uiprobe-rm:0", "uiprobe-jar:gone", "uiprobe-oat:gone"})

_CLEAR_BYTE: Final = b"x"
_HELPER_ERROR: Final = re.compile(r"error: ([A-Za-z0-9_.$]{1,200})")


def _details(**more: object) -> dict[str, object]:
    """The details every error of the clipboard path starts with."""
    return {"command": "type", "via": "clipboard", **more}


@dataclass(slots=True)
class _ClipState:
    """Where putting text on the clipboard has got to, for the error and the
    clean-up (the paste route keeps more, in a class built on this one)."""

    step: str = "guard"
    stream: ExecStream | None = None
    started: bool = False  # the push began: something may be on the device
    sent: bool = False  # the text was sent to the helper
    cleared: bool = False  # the helper printed ``cleared``
    jar_removed: bool = False  # the jar is confirmed gone
    deadline: float = 0.0  # when the whole route must be over


class _ClipboardSetMixin(_StateSetState):
    """Putting text on the device clipboard through the helper, and clearing
    it, with the clean-up after it and the report of what may remain.

    The paste route calls these methods; `state` is the route's own state
    (a `_ClipState`).
    """

    # --- time ---

    def _time(self, state: _ClipState) -> None:
        """Raise `InputFailedError` (``deadline``) when the route's time is up."""
        if self._clock() >= state.deadline:
            msg = "the paste took longer than its time limit"
            raise InputFailedError(
                msg, details=_details(step=state.step, reason="deadline")
            )

    def _dispatch(
        self, state: _ClipState, until: float, epoch: int | None = None
    ) -> _Dispatch:
        """The last check of a request that changes the device: it must be
        written before `until` (a value of the device's clock), and, with
        `epoch`, while the pin epoch is still that value."""
        send_by = _monotonic() + (min(until, state.deadline) - self._clock())
        return _Dispatch(send_by, epoch)

    # --- before anything is sent ---

    @staticmethod
    def _helper_jar() -> bytes:
        """The pinned helper bytes; an error before any contact when they differ."""
        try:
            return pinned_jar()
        except ValueError:
            msg = (
                "the clipboard helper built here is not the one uiprobe was"
                " tested with, so it is not sent; nothing was sent"
            )
            raise InputFailedError(
                msg, details=_details(step="build", reason="helper_not_pinned")
            ) from None

    # --- the steps on the device ---

    def _start_helper(self, jar: bytes, state: _ClipState) -> ExecStream:
        """Push the helper's jar and start the helper, ready for the text.

        The device is proven before the push and again right before the text
        goes to the helper. On return ``state.sent`` is True already: from
        then on the text may be on the clipboard. Returns the helper's stream,
        which ``state.stream`` keeps for the clean-up (`_release`).
        """
        state.step = "push"
        self._time(state)
        self._prove_boot(state)
        state.started = True
        self._call(
            lambda pin, guard=None: self._client.push(
                self.serial,
                DEVICE_JAR,
                require_pinned(jar),  # the very bytes, checked right before
                _before_send=guard,
                **pin,
            ),
            strict=True,
            changing=True,
            dispatch=self._dispatch(state, state.deadline),
        )
        state.step = "set_clip"
        self._time(state)
        state.stream = stream = self._call(
            lambda pin, guard=None: self._client.open_exec(
                self.serial, HELPER_COMMAND, _before_send=guard, **pin
            ),
            strict=True,
            changing=True,
            dispatch=self._dispatch(state, state.deadline),
        )
        self._prove_boot(state)  # right before the text goes to the helper
        self._time(state)  # a slow proof must not carry the text past the limit
        state.sent = True  # from here the text may be on the clipboard
        return stream

    def _set_clip(self, stream: ExecStream, text: str, state: _ClipState) -> None:
        """Give the helper `text` and wait for its ``ok``: the clipboard is set."""
        self._send_stream(stream, text.encode("utf-8") + b"\n", "set_clip")
        self._helper_said(stream, "ok", "set_clip", HELPER_START_TIMEOUT, state)

    def _clear_clip(self, stream: ExecStream, state: _ClipState) -> None:
        """Have the helper clear the clipboard and wait for its ``cleared``."""
        state.step = "clear"
        self._send_stream(stream, _CLEAR_BYTE, "clear")
        self._helper_said(stream, "cleared", "clear", HELPER_CLEAR_TIMEOUT, state)
        state.cleared = True

    def _prove_boot(self, state: _ClipState) -> None:
        """Read the device's identity again, through the pin, and compare it
        with the pinned one (the boot id above all), as the pin does.

        A device that is not the pinned one, or whose boot id cannot be read,
        stops the route at this step with a fixed message, before the next
        thing is sent. Nothing about the device is shown, the boot id included.
        """
        pinned = self.pinned_identity
        try:
            self.check_pin(emulator=pinned.emulator if pinned else False)
        except DeviceNotFoundError:
            msg = (
                "the device is not the one that was proven (its boot id differs"
                " or cannot be read); nothing more was sent"
            )
            raise InputFailedError(
                msg, details=_details(step=state.step, reason="device_changed")
            ) from None

    def _stream_failed(self) -> None:
        """The helper's stream broke or ended: what was proven about the
        device is stale, like after any failed request on the pin."""
        if self._transport_id is not None:
            self._epoch += 1

    def _send_stream(self, stream: ExecStream, data: bytes, step: str) -> None:
        """Send on the helper's input; a failed stream moves the pin epoch.

        A stream that was reset or closed (the helper ended) is the same
        outcome as a helper that ended without answering, on every host system.
        """
        try:
            stream.send(data)
        except AdbError as error:
            self._stream_failed()
            if error.details.get("reason") != STREAM_RESET:
                raise
            raise _helper_ended(step) from None

    def _helper_said(
        self,
        stream: ExecStream,
        word: str,
        step: str,
        timeout: float,
        state: _ClipState,
        *,
        until: float | None = None,
    ) -> None:
        """Wait for the helper to print `word` on a line of its own.

        Other lines are ignored (up to `MAX_HELPER_NOISE`) and never shown:
        only a class name from `KNOWN_HELPER_ERRORS` is. The wait ends at one
        absolute time (`timeout` from now, or `until`, and never after the
        route's own end), which lines and partial reads do not extend. A
        stream that fails or ends moves the pin epoch.
        """
        end = min(
            until if until is not None else self._clock() + timeout, state.deadline
        )
        for _ in range(MAX_HELPER_NOISE + 1):
            left = end - self._clock()
            if left <= 0:
                msg = "the paste took longer than its time limit"
                raise InputFailedError(
                    msg, details=_details(step=step, reason="deadline")
                )
            try:
                line = stream.read_line(left)
            except AdbError as error:
                self._stream_failed()
                if error.details.get("reason") == STREAM_RESET:
                    raise _helper_ended(step) from None
                if error.details.get("reason") != "timeout":
                    raise
                msg = "the clipboard helper did not answer in time"
                raise InputFailedError(
                    msg, details=_details(step=step, reason="helper_timeout")
                ) from None
            if line is None:
                self._stream_failed()
                raise _helper_ended(step)
            if line == word.encode("ascii"):
                return
            failed = _HELPER_ERROR.fullmatch(line.decode("utf-8", "replace"))
            if failed is not None:
                name = failed[1] if failed[1] in KNOWN_HELPER_ERRORS else "other"
                msg = "the clipboard helper reported an error"
                raise InputFailedError(
                    msg,
                    details=_details(
                        step=step, reason="helper_error", helper_error=name
                    ),
                )
        msg = "the clipboard helper printed unexpected output"
        raise InputFailedError(
            msg, details=_details(step=step, reason="unexpected_output")
        )

    @staticmethod
    def _left_behind(state: _ClipState, details: dict[str, object]) -> list[str]:
        """Say what may remain on the device, in `details`; return the notes.

        Only what was confirmed is called cleared or removed.
        """
        notes = []
        if not state.started:
            return notes
        if state.sent:
            if state.cleared:
                details["clip_cleared"] = True
            else:
                details["clip_may_hold_text"] = True
                notes.append(CLIP_MAY_REMAIN)
        if not state.jar_removed:
            details["jar_may_remain"] = True
            notes.append(JAR_MAY_REMAIN)
        return notes

    def _release(self, state: _ClipState) -> None:
        """Have the helper clear the clipboard if it must, and close its stream.

        Safe to call again. Nothing here raises an error: ``state.cleared``
        becomes True only when the helper printed ``cleared``.
        """
        stream, state.stream = state.stream, None
        if stream is None:
            return
        try:
            if state.sent and not state.cleared:
                with contextlib.suppress(Exception):
                    self._send_stream(stream, _CLEAR_BYTE, "clear")
                    self._helper_said(
                        stream,
                        "cleared",
                        "clear",
                        CLEANUP_CLEAR_TIMEOUT,
                        _ClipState(deadline=self._clock() + CLEANUP_CLEAR_TIMEOUT),
                    )
                    state.cleared = True
        finally:
            with contextlib.suppress(Exception):
                stream.close()

    def _remove_helper(self) -> bool:
        """Remove the helper's jar and check it is gone; say whether it is.

        One device-side command proves the device is the pinned one and
        removes the file: it compares the boot id with the pinned one (the
        route is refused up front when no boot id can be read) and runs
        ``rm -f`` only when they are equal. It prints only fixed markers, so
        no identifier comes back. The request goes through the pin check and
        the last check on its connection. The answer is True only when the
        output holds the three markers that say everything is gone and no
        marker that says otherwise; other lines are ignored. In every other
        case, a failure included, it is False (the jar may remain).
        """
        command = self._cleanup_command()
        if command is None:
            return False
        try:
            output = self._cleanup_shell(command)
        except UiprobeError:
            return False
        lines = (line.removesuffix("\r") for line in output.split("\n"))
        markers = {line for line in lines if line.startswith(_CLEANUP_MARKERS)}
        return markers == _ALL_GONE

    def _cleanup_command(self) -> str | None:
        """The one command that proves the device and removes the jar.

        None when the pinned identity has no boot id (the route does not start
        then, so this is only a guard). The boot id is the pinned device's own
        value, quoted for the shell; it is in the command line only, which is
        never printed. The command prints ``uiprobe-rm:STATUS``,
        ``uiprobe-jar:gone`` or ``:present`` and ``uiprobe-oat:gone`` or
        ``:present``, or ``uiprobe-identity:mismatch``, and nothing else of its
        own.
        """
        pinned = self.pinned_identity
        if pinned is None or not pinned.boot_id:
            return None
        same = (
            '[ "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)" = '
            f"{shlex.quote(pinned.boot_id)} ]"
        )
        path = DEVICE_JAR
        oat = OAT_DIRECTORY
        # The compiled copies of the jar that app_process may leave: only the
        # three files by name, in each real (not linked) abi folder directly
        # under a real oat folder. No folder is removed (an empty one stays:
        # uiprobe cannot tell that it made it), and nothing is removed
        # recursively. A link (the oat folder itself or any entry under it is
        # checked with -L before -d), a folder that cannot be read, searched
        # or listed, a failed `rm`, or a file still there, counts as present.
        compiled = (
            f"left=0; if [ -L {oat} ]; then left=1; elif [ -d {oat} ]; then"
            f" if [ ! -r {oat} ] || [ ! -x {oat} ] || ! ls {oat} >/dev/null 2>&1;"
            " then left=1; else"
            f" for d in {oat}/*; do"
            ' if [ -L "$d" ]; then left=1;'
            ' elif [ -d "$d" ]; then'
            ' if [ ! -r "$d" ] || [ ! -x "$d" ] || ! ls "$d" >/dev/null 2>&1;'
            " then left=1; else"
            " for n in odex vdex art; do"
            ' rm -f "$d/uiprobe-clip.$n" || left=1;'
            ' if [ -e "$d/uiprobe-clip.$n" ]; then left=1; fi; done;'
            " fi; fi; done; fi; fi;"
            " if [ $left = 0 ]; then echo uiprobe-oat:gone;"
            " else echo uiprobe-oat:present; fi;"
        )
        return (
            f"if {same}; then rm -f {path}; echo uiprobe-rm:$?;"
            f" if [ -e {path} ]; then echo uiprobe-jar:present;"
            " else echo uiprobe-jar:gone; fi;"
            f" {compiled}"
            " else echo uiprobe-identity:mismatch; fi"
        )

    def _cleanup_shell(self, command: str) -> str:
        """Run a clean-up command like a request that changes the device:
        the pin is proven first and checked again on the connection."""
        raw = self._call(
            lambda pin, guard=None: self._client.shell(
                self.serial, command, **pin, **self._extras(guard)
            ),
            strict=False,
            changing=True,
        )
        return raw.decode("utf-8", errors="replace")


def _helper_ended(step: str) -> InputFailedError:
    """The helper's stream ended, was reset or was aborted without its answer."""
    msg = "the clipboard helper ended without answering"
    return InputFailedError(msg, details=_details(step=step, reason="no_answer"))
