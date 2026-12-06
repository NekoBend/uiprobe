"""`_ClipboardMixin`: pasting text through the device clipboard."""

from __future__ import annotations

import contextlib
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from uiprobe.adb import ExecStream, quote_args
from uiprobe.clipjar import DEVICE_JAR, pinned_jar
from uiprobe.crawl_preview import check_package
from uiprobe.device.state import _DeviceState
from uiprobe.device.text import _clipboard_text
from uiprobe.errors import (
    AdbError,
    ElementNotFoundError,
    InputFailedError,
    UiprobeError,
)
from uiprobe.model import Element, parse_uiautomator_dump

if TYPE_CHECKING:
    from collections.abc import Sequence

HELPER_COMMAND: Final = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"
"""The exec command that runs the helper; the text goes to its input."""

PASTE_KEY: Final = "KEYCODE_PASTE"

HELPER_START_TIMEOUT: Final = 20.0
"""Seconds of silence allowed while the helper starts and sets the clipboard."""

HELPER_CLEAR_TIMEOUT: Final = 10.0
"""Seconds of silence allowed while the helper clears the clipboard."""

CLEANUP_CLEAR_TIMEOUT: Final = 3.0
"""Seconds the clean-up waits for the helper's last word."""

MAX_HELPER_NOISE: Final = 20
"""Lines the helper may print besides its own words before it is given up on."""

EDIT_TEXT: Final = "android.widget.EditText"

_CLEAR_BYTE: Final = b"x"
_NAME: Final = re.compile(r"[A-Za-z0-9_.$]{1,200}")
_HELPER_ERROR: Final = re.compile(r"error: ([A-Za-z0-9_.$]{1,200})")


def _details(**more: object) -> dict[str, object]:
    """The details every error of the clipboard path starts with."""
    return {"command": "type", "via": "clipboard", **more}


def _safe_name(value: str | None) -> str | None:
    """`value` when it looks like a package or class name, else None.

    Names read from the device are shown only in this form.
    """
    return value if value is not None and _NAME.fullmatch(value) else None


@dataclass(frozen=True, slots=True)
class _Field:
    """The one focused field of a dump, and what its text was."""

    element: Element
    hints_listed: bool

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
    holds: bool = False  # the clipboard may hold the text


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


def _judge_paste(sent: str, field_texts: Sequence[str], after: str) -> int | None:
    """Judge the text of the field after the paste.

    Returns None when `after` is an earlier text with all of `sent` inserted
    at one place. Otherwise returns how many characters of `sent` arrived
    when `after` is an earlier text with only the first part of `sent`
    inserted (1 to len - 1), or 0 for any other difference.
    """
    if any(_inserted(base, sent, after) for base in field_texts):
        return None
    for base in field_texts:
        shown = len(after) - len(base)
        if 0 < shown < len(sent) and _inserted(base, sent[:shown], after):
            return shown
    return 0


class _ClipboardMixin(_DeviceState):
    """Pasting text through the device clipboard."""

    def paste_text(self, text: str, *, package: str) -> None:
        """Enter `text` into the focused field of `package` by pasting it.

        Unlike `type_text` this takes any text of 1 to 1000 characters
        (control characters, line breaks, text direction controls and broken
        surrogates are refused). It puts the text on the device clipboard with
        a small helper program, presses ``KEYCODE_PASTE`` and clears the
        clipboard. What was on the clipboard before is lost.

        It sends nothing unless all of these hold in one dump taken first:
        `package` is the app in front, exactly one element has input focus,
        that element is an ``android.widget.EditText`` and it is not a
        password field. After the paste it dumps again and compares: the field
        must show its earlier text with the whole text inserted.

        On the device, ``/data/local/tmp/uiprobe-clip.jar`` (2,990 bytes,
        built in memory and checked against a pinned SHA-256) is pushed, run
        with ``app_process`` and removed by the helper itself and again by
        uiprobe, whatever happens. The text goes to the helper on its input
        through the adb connection: it is in no command and no file.

        Raises:
            TypeError: `text` or `package` is not a str.
            ValueError: `package` is not a package name, or `text` is empty,
                longer than 1000 characters or has a character that is not
                pasted (`TextNotTypedError`; nothing is sent).
            ElementNotFoundError: Nothing was sent (or, for the last reason,
                the paste key was not): ``details["reason"]`` is
                ``other_app_in_front``, ``no_focused_field``,
                ``several_focused_fields`` or ``password_field``.
            InputFailedError: ``details["step"]`` is ``build``, ``push``,
                ``set_clip``, ``paste``, ``clear`` or ``verify`` and
                ``details["reason"]`` says why. The reason ``text_cut`` (with
                ``sent_length`` and ``shown_length``) means the field kept only
                the first part of the text, ``text_differs`` that it shows
                something else. ``clip_may_hold_text`` is True when the text
                may still be on the clipboard. Nothing is repeated: look at
                the screen before you run it again.
            DumpError: The screen could not be read.
            AdbError: The adb protocol or a command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.

        The first three are raised before anything is sent to the adb server.
        No error, and no output, holds the text.
        """
        plain = _clipboard_text(text)
        check_package(package)
        jar = self._helper_jar()
        before = self._guard(package)
        state = _PasteState()
        try:
            self._paste_steps(plain, package, jar, state)
        except BaseException as error:
            self._release(state)
            if isinstance(error, UiprobeError):
                self._annotate(error, state)
            raise
        finally:
            self._release(state)
            self._remove_helper()
        self._verify(plain, package, before)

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
        front = self.foreground()
        if front != package:
            raise self._not_in_front(package, front, sent=False)
        elements, hints_listed = self._read_elements()
        found = self._focused(elements, package)
        if isinstance(found, ElementNotFoundError):
            raise found
        return _Field(found, hints_listed)

    @staticmethod
    def _not_in_front(package: str, front: str | None, *, sent: bool) -> UiprobeError:
        known = _safe_name(front)
        details = _details(reason="other_app_in_front", package=package)
        details["foreground"] = known
        what = f"{package} is not the app in front"
        if front is None:
            what = f"the app in front could not be told (wanted {package})"
        end = (
            "; the paste key was not sent and the clipboard is cleared"
            if sent
            else "; nothing was sent"
        )
        return ElementNotFoundError(what + end, details=details)

    def _read_elements(self) -> tuple[list[Element], bool]:
        """Dump the screen; return its elements and whether it lists hints."""
        xml = self._dump_xml()
        parsed = parse_uiautomator_dump(xml)
        return parsed.elements, b' hint="' in xml

    @staticmethod
    def _focused(
        elements: Sequence[Element], package: str
    ) -> Element | ElementNotFoundError:
        """The one focused EditText of `package` that is not a password field."""
        focused = [e for e in elements if "focused" in e.flags]
        if not focused:
            return ElementNotFoundError(
                "no element has input focus in the dump; nothing was sent",
                details=_details(reason="no_focused_field", package=package),
            )
        if len(focused) > 1:
            return ElementNotFoundError(
                f"{len(focused)} elements have input focus in the dump; nothing"
                " was sent",
                details=_details(
                    reason="several_focused_fields", package=package, count=len(focused)
                ),
            )
        (element,) = focused
        if element.package != package:
            front = _safe_name(element.package)
            return ElementNotFoundError(
                f"the focused element belongs to another app; nothing was sent"
                f" (wanted {package})",
                details=_details(
                    reason="other_app_in_front", package=package, foreground=front
                ),
            )
        if element.class_name != EDIT_TEXT:
            return ElementNotFoundError(
                f"the focused element is not an {EDIT_TEXT}; nothing was sent",
                details=_details(
                    reason="no_focused_field",
                    package=package,
                    focused_class=_safe_name(element.class_name),
                ),
            )
        if "password" in element.flags:
            return ElementNotFoundError(
                "the focused field is a password field; nothing was sent",
                details=_details(reason="password_field", package=package),
            )
        return element

    # --- the steps on the device ---

    def _paste_steps(
        self, text: str, package: str, jar: bytes, state: _PasteState
    ) -> None:
        """Push, start the helper, paste, and have the clipboard cleared."""
        state.step = "push"
        self._call(
            lambda pin, guard=None: self._client.push(
                self.serial,
                DEVICE_JAR,
                jar,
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
        state.holds = True  # from the moment the text is sent
        stream.send(text.encode("utf-8") + b"\n")
        try:
            self._helper_said(stream, "ok", "set_clip", HELPER_START_TIMEOUT)
        except InputFailedError as failure:
            # An error the helper itself reported came before it set the clip.
            state.holds = failure.details.get("reason") != "helper_error"
            raise
        state.step = "paste"
        front = self.foreground()
        if front != package:
            raise self._not_in_front(package, front, sent=True)
        try:
            self.key(PASTE_KEY)
        except InputFailedError as failure:
            msg = "the device did not report that the paste key was sent"
            reason = failure.details.get("reason")
            raise self._doubt(
                InputFailedError(msg, details=_details(step="paste", reason=reason))
            ) from None
        state.step = "clear"
        stream.send(_CLEAR_BYTE)
        self._helper_said(stream, "cleared", "clear", HELPER_CLEAR_TIMEOUT)
        state.holds = False

    @staticmethod
    def _helper_said(stream: ExecStream, word: str, step: str, timeout: float) -> None:
        """Wait for the helper to print `word` on a line of its own.

        Other lines are ignored (up to `MAX_HELPER_NOISE`) and never shown:
        only the name of an exception class the helper reports is.
        """
        for _ in range(MAX_HELPER_NOISE + 1):
            try:
                line = stream.read_line(timeout)
            except AdbError as error:
                if error.details.get("reason") != "timeout":
                    raise
                msg = f"the clipboard helper said nothing for {timeout:g} seconds"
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
                msg = "the clipboard helper reported an error"
                raise InputFailedError(
                    msg,
                    details=_details(
                        step=step, reason="helper_error", helper_error=failed[1]
                    ),
                )
        msg = "the clipboard helper printed unexpected output"
        raise InputFailedError(
            msg, details=_details(step=step, reason="unexpected_output")
        )

    @staticmethod
    def _annotate(error: UiprobeError, state: _PasteState) -> None:
        """Add where the paste stopped to an error that is leaving."""
        error.details.setdefault("command", "type")
        error.details.setdefault("via", "clipboard")
        error.details.setdefault("step", state.step)
        if state.holds:
            error.details["clip_may_hold_text"] = True

    def _release(self, state: _PasteState) -> None:
        """Have the helper clear the clipboard if it must, and close its stream.

        Safe to call again. A helper that is told to clear after it did so, or
        that is gone, does no harm; nothing here raises an error (a failure
        leaves ``state.holds`` True).
        """
        stream, state.stream = state.stream, None
        if stream is None:
            return
        try:
            if state.holds:
                with contextlib.suppress(Exception):
                    stream.send(_CLEAR_BYTE)
                    self._helper_said(stream, "cleared", "clear", CLEANUP_CLEAR_TIMEOUT)
                    state.holds = False
        finally:
            with contextlib.suppress(Exception):
                stream.close()

    def _remove_helper(self) -> None:
        """Send ``rm -f`` of the helper's file; the pin is not consulted.

        It must go out after an interrupt too, when the pin has failed, so it
        uses the client directly. A failure is not an error here: the helper
        deletes its own file when it starts, so this only matters when it did
        not start.
        """
        with contextlib.suppress(UiprobeError):
            self._client.shell(
                self.serial,
                quote_args("rm", "-f", DEVICE_JAR),
                transport_id=self._transport_id,
            )

    # --- after the paste ---

    def _verify(self, sent: str, package: str, before: _Field) -> None:
        """Dump again and compare; raise `InputFailedError` unless it matches."""
        elements, _ = self._read_elements()
        found = self._focused(elements, package)
        if isinstance(found, ElementNotFoundError):
            what = "the focused field is not there after the paste"
            raise InputFailedError(
                what,
                details=_details(
                    step="verify", reason="text_differs", sent_length=len(sent)
                ),
            )
        same = (found.resource_id, found.class_name) == (
            before.element.resource_id,
            before.element.class_name,
        )
        shown = None if same else 0
        if same:
            shown = _judge_paste(sent, before.texts, found.text)
        if shown is None:
            return
        if shown > 0:
            msg = (
                f"pasted text was cut by the field: {shown} of {len(sent)}"
                " characters shown; the field may have a length limit; do not"
                " simply run it again"
            )
            raise InputFailedError(
                msg,
                details=_details(
                    step="verify",
                    reason="text_cut",
                    sent_length=len(sent),
                    shown_length=shown,
                ),
            )
        msg = "the field does not show the pasted text"
        raise InputFailedError(
            msg,
            details=_details(
                step="verify",
                reason="text_differs",
                sent_length=len(sent),
                length_before=len(before.element.text),
                length_after=len(found.text),
            ),
        )
