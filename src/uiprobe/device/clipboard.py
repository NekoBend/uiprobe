"""`_ClipboardMixin`: pasting text through the device clipboard."""

from __future__ import annotations

import contextlib
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, NamedTuple

from uiprobe.adb import ExecStream, quote_args
from uiprobe.clipjar import DEVICE_JAR, pinned_jar, require_pinned
from uiprobe.crawl_preview import check_package
from uiprobe.device.failure import _EXIT_SUFFIX, EXIT_MARKER, _input_failure
from uiprobe.device.keys import _key_code
from uiprobe.device.state import _DeviceState
from uiprobe.device.text import _clipboard_text
from uiprobe.errors import (
    AdbError,
    DumpError,
    ElementNotFoundError,
    InputFailedError,
    UiprobeError,
)
from uiprobe.model import Element, parse_uiautomator_dump

if TYPE_CHECKING:
    from collections.abc import Sequence

    from uiprobe.device.focus import FocusedWindow

HELPER_COMMAND: Final = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"
"""The exec command that runs the helper; the text goes to its input."""

PASTE_KEY: Final = "KEYCODE_PASTE"

HELPER_START_TIMEOUT: Final = 20.0
"""Seconds of silence allowed while the helper starts and sets the clipboard."""

HELPER_CLEAR_TIMEOUT: Final = 10.0
"""Seconds of silence allowed while the helper clears the clipboard."""

CLEANUP_CLEAR_TIMEOUT: Final = 3.0
"""Seconds the clean-up waits for the helper's last word."""

ROUTE_LIMIT: Final = 60.0
"""Seconds the whole paste route may take, from the first request to the check."""

PASTE_WINDOW: Final = 10.0
"""Seconds from the helper's ``ok`` to the end of the paste key.

The helper clears the clipboard on its own 15 seconds after it set it (a
fixed value of the pinned jar), so the key must be done well before that.
"""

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

EDIT_TEXT: Final = "android.widget.EditText"

_CLEAR_BYTE: Final = b"x"
_HELPER_ERROR: Final = re.compile(r"error: ([A-Za-z0-9_.$]{1,200})")


def _details(**more: object) -> dict[str, object]:
    """The details every error of the clipboard path starts with."""
    return {"command": "type", "via": "clipboard", **more}


class PasteResult(NamedTuple):
    """What `Device.paste_text` reports when the paste was checked and worked.

    ``jar_removed`` is False when the removal of the helper's jar on the device
    could not be confirmed (the text is in the field all the same).
    """

    jar_removed: bool


@dataclass(frozen=True, slots=True)
class _Field:
    """The one focused field of a dump, and what its text was."""

    element: Element
    hints_listed: bool

    @property
    def identity(self) -> tuple[object, ...]:
        """What tells this field from another one in the same app."""
        e = self.element
        return (e.class_name, e.resource_id, e.package, *e.bounds.to_list())

    @property
    def texts(self) -> tuple[str, ...]:
        """What the field may have held before a paste, as the dump shows it.

        An empty field can show its hint as its text, so when the text is the
        hint it also counts as empty. A dump that has no ``hint`` attribute at
        all (older Android) cannot tell a hint from typed text, so there the
        field may have been empty too.
        """
        text, hint = self.element.text, self.element.hint
        empty = (hint != "" and text == hint) or not self.hints_listed
        return (text, "") if empty and text else (text,)


@dataclass(slots=True)
class _PasteState:
    """Where a paste has got to, for its error and its clean-up."""

    step: str = "push"
    stream: ExecStream | None = None
    sent: bool = False  # the text was sent to the helper
    cleared: bool = False  # the helper printed ``cleared``
    jar_removed: bool = False  # the jar is confirmed gone
    window_end: float = 0.0  # when the paste key must be done


class _Outcome(NamedTuple):
    """How a paste ended: ``ok``, ``cut`` (with `shown`), ``differs`` or
    ``unverified`` (with `why`, a fixed word)."""

    kind: str
    shown: int = 0
    why: str = ""


def _inserted(base: str, piece: str, after: str) -> bool:
    """Whether `after` is `base` with `piece` inserted at one place."""
    if len(after) != len(base) + len(piece):
        return False
    prefix = 0
    while prefix < len(base) and base[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while suffix < len(base) and base[-1 - suffix] == after[-1 - suffix]:
        suffix += 1
    # base[:at] must be a prefix of after and base[at:] its suffix
    return any(
        after[at : at + len(piece)] == piece
        for at in range(max(len(base) - suffix, 0), prefix + 1)
    )


def _replaced(base: str, piece: str, after: str) -> bool:
    """Whether `after` is `base` with `piece` in place of a selected part."""
    for at in range(len(base) + 1):
        if after[:at] != base[:at]:
            break
        end = len(base) - (len(after) - at - len(piece))
        if (
            at < end <= len(base)
            and after[at : at + len(piece)] == piece
            and after[at + len(piece) :] == base[end:]
        ):
            return True
    return False


def _normal(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _outcome_for(sent: str, base: str, after: str) -> _Outcome:
    """Judge `after` against one earlier text of the field."""
    if _inserted(base, sent, after):
        return _Outcome("ok")
    shown = len(after) - len(base)
    if 0 < shown < len(sent) and _inserted(base, sent[:shown], after):
        return _Outcome("cut", shown)
    if _replaced(base, sent, after):
        return _Outcome("unverified", why="selection_replaced")
    if _inserted(_normal(base), _normal(sent), _normal(after)):
        return _Outcome("unverified", why="normalisation")
    return _Outcome("differs")


def _judge_paste(sent: str, field_texts: Sequence[str], after: str) -> _Outcome:
    """Judge the text of the field after the paste.

    Every text the field may have held before is tried. The answer is given
    only when they all give the same one; if they differ (a hint that cannot
    be told from typed text) the paste is ``unverified`` (``hint_ambiguous``).
    """
    outcomes = {_outcome_for(sent, base, after) for base in field_texts}
    if len(outcomes) == 1:
        return outcomes.pop()
    return _Outcome("unverified", why="hint_ambiguous")


class _ClipboardMixin(_DeviceState):
    """Pasting text through the device clipboard."""

    def paste_text(self, text: str, *, package: str) -> PasteResult:
        """Enter `text` into the focused field of `package` by pasting it.

        Unlike `type_text` this takes any text of 1 to 1000 characters
        (control characters, line breaks, text direction controls and broken
        surrogates are refused). It puts the text on the device clipboard with
        a small helper program, presses ``KEYCODE_PASTE`` and clears the
        clipboard. What was on the clipboard before is lost.

        It sends nothing unless all of these hold in one dump taken first:
        `package` is the app in front, exactly one element has input focus,
        that element is an ``android.widget.EditText`` and it is not a
        password field. Right before the paste key the window that has focus
        (its owner must be `package`) and the dump are read again: it must be
        the same field (class, resource id, bounds) and still not a password
        field, or the key is not sent. After the paste it dumps again and
        compares: the same field must show its earlier text with the whole
        text inserted.

        On the device, ``/data/local/tmp/uiprobe-clip.jar`` (2,990 bytes,
        built in memory and checked against a pinned SHA-256) is pushed, run
        with ``app_process`` and removed by the helper itself and again by
        uiprobe (``rm -f``, then a check that it is gone). The text goes to
        the helper on its input through the adb connection: it is in no
        command and no file. The whole route has a time limit
        (`ROUTE_LIMIT`), and the key must be done within `PASTE_WINDOW`
        seconds of the helper's ``ok``.

        Returns:
            A `PasteResult`. ``jar_removed`` False means the removal of the
            jar was not confirmed although the text was pasted and checked.

        Raises:
            TypeError: `text` or `package` is not a str.
            ValueError: `package` is not a package name, or `text` is empty,
                longer than 1000 characters or has a character that is not
                pasted (`TextNotTypedError`; nothing is sent).
            ElementNotFoundError: The paste key was not sent (nothing at all
                was sent when ``details`` has no ``step``):
                ``details["reason"]`` is ``other_app_in_front``,
                ``no_focused_field``, ``several_focused_fields``,
                ``password_field`` or, right before the key, ``focus_changed``.
            InputFailedError: ``details["step"]`` is ``build``, ``push``,
                ``set_clip``, ``paste``, ``clear`` or ``verify`` and
                ``details["reason"]`` says why. ``text_cut`` (with
                ``sent_length`` and ``shown_length``) means the field kept only
                the first part of the text, ``text_differs`` that it shows
                something else, ``not_verified`` that the dump cannot settle it.
                ``clip_cleared`` is True only when the helper said it cleared
                the clipboard; ``clip_may_hold_text`` is True when it did not.
                ``jar_may_remain`` is True when the jar's removal was not
                confirmed. Nothing is repeated: look at the screen before you
                run it again.
            DumpError: The screen could not be read (a fixed message).
            AdbError: The adb protocol or a command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.

        The first three are raised before anything is sent to the adb server.
        No error and no output holds the text or anything the device printed.
        """
        plain = _clipboard_text(text)
        wanted = str.__str__(check_package(package))  # a plain str
        jar = self._helper_jar()
        start = self._clock()
        before = self._guard(wanted)
        state = _PasteState()
        try:
            try:
                self._paste_steps(plain, wanted, jar, before, state, start)
            finally:
                self._release(state)
                state.jar_removed = self._remove_helper()
            state.step = "verify"
            self._verify(plain, wanted, before)
        except UiprobeError as error:
            self._annotate(error, state)
            raise
        return PasteResult(state.jar_removed)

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

    def _guard(self, package: str) -> _Field:
        """Read the screen once; refuse unless the paste has one safe target."""
        if self.foreground() != package:
            raise _refusal("other_app_in_front", package, late=False)
        elements, hints_listed = self._read_elements()
        found = self._focused(elements, package, late=False)
        if isinstance(found, ElementNotFoundError):
            raise found
        return _Field(found, hints_listed)

    def _read_elements(self) -> tuple[list[Element], bool]:
        """Dump the screen; return its elements and whether it lists hints.

        A failure is reported with fixed words only: what the device printed
        about it can repeat text from the screen.
        """
        try:
            xml = self._dump_xml()
            parsed = parse_uiautomator_dump(xml)
        except DumpError:
            msg = "the screen could not be read (uiautomator dump failed)"
            raise DumpError(msg, details=_details(reason="dump_failed")) from None
        return parsed.elements, b' hint="' in xml

    @staticmethod
    def _focused(
        elements: Sequence[Element], package: str, *, late: bool
    ) -> Element | ElementNotFoundError:
        """The one focused EditText of `package` that is not a password field."""
        focused = [e for e in elements if "focused" in e.flags]
        if not focused:
            return _refusal("no_focused_field", package, late=late)
        if len(focused) > 1:
            return _refusal(
                "several_focused_fields", package, late=late, count=len(focused)
            )
        (element,) = focused
        if element.package != package:
            return _refusal("other_app_in_front", package, late=late)
        if element.class_name != EDIT_TEXT:
            return _refusal("no_focused_field", package, late=late, not_edit_text=True)
        if "password" in element.flags:
            return _refusal("password_field", package, late=late)
        return element

    # --- the steps on the device ---

    def _paste_steps(
        self,
        text: str,
        package: str,
        jar: bytes,
        before: _Field,
        state: _PasteState,
        start: float,
    ) -> None:
        """Push, start the helper, paste, and have the clipboard cleared."""
        limit = start + ROUTE_LIMIT
        state.step = "push"
        self._call(
            lambda pin, guard=None: self._client.push(
                self.serial,
                DEVICE_JAR,
                require_pinned(jar),  # the very bytes, checked right before
                mtime=int(time.time()),
                _before_send=guard,
                **pin,
            ),
            strict=True,
            changing=True,
        )
        state.step = "set_clip"
        state.stream = stream = self._call(
            lambda pin, guard=None: self._client.open_exec(
                self.serial, HELPER_COMMAND, _before_send=guard, **pin
            ),
            strict=True,
            changing=True,
        )
        state.sent = True  # from here the text may be on the clipboard
        stream.send(text.encode("utf-8") + b"\n")
        self._helper_said(stream, "ok", "set_clip", HELPER_START_TIMEOUT, limit)
        state.window_end = self._clock() + PASTE_WINDOW
        state.step = "paste"
        self._recheck(package, before)
        self._press_paste(state, limit)
        state.step = "clear"
        stream.send(_CLEAR_BYTE)
        self._helper_said(stream, "cleared", "clear", HELPER_CLEAR_TIMEOUT, limit)
        state.cleared = True

    def _recheck(self, package: str, before: _Field) -> None:
        """Right before the paste key: the same focused field of `package`.

        Reads the window that has input focus (its owner) and a fresh dump.
        Raises `ElementNotFoundError` (the key is then not sent) unless the
        owner is `package` and the one focused element is the field the guard
        saw: same class, resource id, package and bounds, not a password field.
        """
        window = self.focused_window()
        if not _owns(window, package):
            raise _refusal("other_app_in_front", package, late=True)
        elements, _ = self._read_elements()
        found = self._focused(elements, package, late=True)
        if isinstance(found, ElementNotFoundError):
            reason = found.details["reason"]
            if reason in {"other_app_in_front", "password_field"}:
                raise found
            raise _refusal("focus_changed", package, late=True)
        if _Field(found, before.hints_listed).identity != before.identity:
            raise _refusal("focus_changed", package, late=True)

    def _press_paste(self, state: _PasteState, limit: float) -> None:
        """Send the paste key, within the window the helper's own timer leaves."""
        now = self._clock()
        left = min(state.window_end, limit) - now
        if left < 1.0:
            msg = (
                "too little time is left before the helper clears the"
                " clipboard; the paste key was not sent"
            )
            raise InputFailedError(
                msg, details=_details(step="paste", reason="deadline")
            )
        code = _key_code(PASTE_KEY, None)
        output = self._shell_text(
            quote_args("input", "keyevent", code) + _EXIT_SUFFIX, timeout=left
        )
        failure = _input_failure("key", {"key": code}, output)
        if failure is not None:
            reason = failure.details.get("reason")
            msg = "the device did not report that the paste key was sent"
            raise self._doubt(
                InputFailedError(msg, details=_details(step="paste", reason=reason))
            )

    def _helper_said(
        self,
        stream: ExecStream,
        word: str,
        step: str,
        timeout: float,
        limit: float,
    ) -> None:
        """Wait for the helper to print `word` on a line of its own.

        Other lines are ignored (up to `MAX_HELPER_NOISE`) and never shown:
        only a class name from `KNOWN_HELPER_ERRORS` is. The route's time limit
        `limit` (a value of the device's clock) cuts every wait.
        """
        for _ in range(MAX_HELPER_NOISE + 1):
            left = limit - self._clock()
            if left <= 0:
                msg = "the paste took longer than its time limit"
                raise InputFailedError(
                    msg, details=_details(step=step, reason="deadline")
                )
            try:
                line = stream.read_line(min(timeout, left))
            except AdbError as error:
                if error.details.get("reason") != "timeout":
                    raise
                msg = "the clipboard helper did not answer in time"
                raise InputFailedError(
                    msg, details=_details(step=step, reason="helper_timeout")
                ) from None
            if line is None:
                msg = "the clipboard helper ended without answering"
                raise InputFailedError(
                    msg, details=_details(step=step, reason="no_answer")
                )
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
    def _annotate(error: UiprobeError, state: _PasteState) -> None:
        """Make an error that is leaving say where the paste stopped and what is left.

        Only fixed words and numbers are added, and nothing the device printed
        stays in the error: an adb refusal's own message, and the errors it was
        raised from, are dropped.
        """
        details = error.details
        details.setdefault("command", "type")
        details.setdefault("via", "clipboard")
        details.setdefault("step", state.step)
        notes = []
        if state.sent:
            if state.cleared:
                details["clip_cleared"] = True
            else:
                details["clip_may_hold_text"] = True
                notes.append(CLIP_MAY_REMAIN)
        if not state.jar_removed:
            details["jar_may_remain"] = True
            notes.append(JAR_MAY_REMAIN)
        if isinstance(error, AdbError) and "message" in details:
            del details["message"]
            error.message = "the adb request failed"
        if notes:
            error.message = error.message + "; " + "; ".join(notes)
        error.args = (error.message,)
        error.__cause__ = error.__context__ = None
        error.__suppress_context__ = True

    def _release(self, state: _PasteState) -> None:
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
                    stream.send(_CLEAR_BYTE)
                    self._helper_said(
                        stream,
                        "cleared",
                        "clear",
                        CLEANUP_CLEAR_TIMEOUT,
                        self._clock() + CLEANUP_CLEAR_TIMEOUT,
                    )
                    state.cleared = True
        finally:
            with contextlib.suppress(Exception):
                stream.close()

    def _remove_helper(self) -> bool:
        """Remove the helper's jar and check it is gone; say whether it is.

        Both requests go through the same pin check as any other request: when
        it fails nothing is sent and the answer is False (the jar may remain).
        ``rm -f`` must report exit status 0, and ``[ -e PATH ]`` must then
        report 1 (it does not exist).
        """
        path = DEVICE_JAR
        try:
            removed = self._shell_text(quote_args("rm", "-f", path) + _EXIT_SUFFIX)
            if _exit_status(removed) != 0:
                return False
            return _exit_status(self._shell_text(f"[ -e {path} ]{_EXIT_SUFFIX}")) == 1
        except UiprobeError:
            return False

    # --- after the paste ---

    def _verify(self, sent: str, package: str, before: _Field) -> None:
        """Dump again and compare; raise `InputFailedError` unless it matches."""
        elements, _ = self._read_elements()
        found = self._focused(elements, package, late=True)
        numbers = {"sent_length": len(sent), "length_before": len(before.element.text)}
        if isinstance(found, ElementNotFoundError):
            raise self._not_verified("field_changed", numbers, None)
        if _Field(found, before.hints_listed).identity != before.identity:
            raise self._not_verified("field_changed", numbers, None)
        outcome = _judge_paste(sent, before.texts, found.text)
        after = len(found.text)
        if outcome.kind == "ok":
            return
        if outcome.kind == "cut":
            msg = (
                f"pasted text was cut by the field: {outcome.shown} of {len(sent)}"
                " characters shown; the field may have a length limit; do not"
                " simply run it again"
            )
            raise InputFailedError(
                msg,
                details=_details(
                    step="verify",
                    reason="text_cut",
                    sent_length=len(sent),
                    shown_length=outcome.shown,
                ),
            )
        if outcome.kind == "unverified":
            raise self._not_verified(outcome.why, numbers, after)
        msg = "the field does not show the pasted text"
        raise InputFailedError(
            msg,
            details=_details(
                step="verify", reason="text_differs", **numbers, length_after=after
            ),
        )

    @staticmethod
    def _not_verified(
        why: str, numbers: dict[str, int], after: int | None
    ) -> InputFailedError:
        """The error for a paste the dump cannot settle."""
        msg = (
            "the paste could not be checked: the field's text does not settle"
            " whether it worked; look at the screen before you run it again"
        )
        details = _details(step="verify", reason="not_verified", why=why, **numbers)
        if after is not None:
            details["length_after"] = after
        return InputFailedError(msg, details=details)


def _owns(window: FocusedWindow | None, package: str) -> bool:
    """Whether the window with input focus belongs to `package` (Android user 0)."""
    return window is not None and window.owner == package and window.user == 0


_REFUSALS: Final = {
    "other_app_in_front": "{package} is not the app in front",
    "no_focused_field": "no element has input focus in the dump",
    "several_focused_fields": "several elements have input focus in the dump",
    "password_field": "the focused field is a password field",
    "focus_changed": "the focused field is not the one that was checked",
}


def _refusal(
    reason: str, package: str, *, late: bool, **extra: object
) -> ElementNotFoundError:
    """The refusal `reason`: before anything is sent, or (`late`) before the key.

    Fixed words and numbers only. The message of `no_focused_field` says so
    when the focused element is not an EditText (``not_edit_text``).
    """
    what = _REFUSALS[reason].format(package=package)
    if extra.get("not_edit_text"):
        what = f"the focused element is not an {EDIT_TEXT}"
    end = "the paste key was not sent" if late else "nothing was sent"
    details = _details(reason=reason, package=package, **extra)
    return ElementNotFoundError(f"{what}; {end}", details=details)


def _exit_status(output: str) -> int | None:
    """The status a command printed after the exit marker, or None."""
    lines = [line.removesuffix("\r") for line in output.split("\n") if line]
    if not lines or not lines[-1].startswith(EXIT_MARKER):
        return None
    value = lines[-1][len(EXIT_MARKER) :]
    return int(value) if value.isascii() and value.isdigit() else None
