"""`_ClipboardMixin`: pasting text through the device clipboard.

Putting the text on the clipboard and clearing it (the helper, its push, its
run and its clean-up) is `stateset.clipboard`; this module checks the field,
presses the paste key and checks the result, and calls those methods. The
names that moved are still offered here, as the same objects.
"""

from __future__ import annotations

import contextlib  # noqa: F401
import re  # noqa: F401
import shlex  # noqa: F401
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, NamedTuple, NoReturn

from adbguest.clipjar import DEVICE_JAR, pinned_jar, require_pinned  # noqa: F401
from adbwire.adb import STREAM_RESET, ExecStream, quote_args  # noqa: F401
from adbwire.errors import InputFailedError
from adbwire.failure import _EXIT_SUFFIX, _input_failure
from adbwire.packagename import check_package
from adbwire.pin import SEND_STOPPED, _monotonic  # noqa: F401
from adbwire.select import PIN_NOT_PROVEN, _Dispatch  # noqa: F401
from stateset.clipboard import (  # noqa: F401
    _CLEAR_BYTE,
    _HELPER_ERROR,
    CLEANUP_CLEAR_TIMEOUT,
    CLIP_MAY_REMAIN,
    HELPER_CLEAR_TIMEOUT,
    HELPER_COMMAND,
    HELPER_START_TIMEOUT,
    JAR_MAY_REMAIN,
    KNOWN_HELPER_ERRORS,
    MAX_HELPER_NOISE,
    OAT_DIRECTORY,
    _ClipboardSetMixin,
    _ClipState,
    _details,
    _helper_ended,
)
from uidrive.keys import _key_code
from uidrive.sendstate import _SendState
from uidrive.text import _clipboard_text
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
    DumpError,
    ElementNotFoundError,
    MultipleDevicesError,
    UiprobeError,
)
from uiprobe.model import Element, parse_uiautomator_dump

if TYPE_CHECKING:
    from collections.abc import Sequence

    from uiprobe.device.focus import FocusedWindow

PASTE_KEY: Final = "KEYCODE_PASTE"

ROUTE_LIMIT: Final = 60.0
"""Seconds the whole paste route may take, from the first request to the check."""

PASTE_WINDOW: Final = 10.0
"""Seconds from the helper's ``ok`` to the end of the paste key.

A helper that keeps running tries to clear the clipboard on its own about 15
seconds after it set it (a fixed value of the pinned jar), so the key must be
done well before that. The timer is no clean-up to rely on: the device can
stop the helper when the adb connection closes, and the text then stays.
"""

KEY_AFTER_DUMP: Final = 3.0
"""Most seconds from the end of the dump right before the key to the key.

The reads that follow that dump (the window again, the activity) take well
under a second on an adb connection, and the key's own handshake about as
much; three seconds leaves room for a slow device and still bounds how old
the screen the check rests on can be when the key is handled.
"""

EDIT_TEXT: Final = "android.widget.EditText"

SYSTEM_UI_PACKAGES: Final = frozenset({"com.android.systemui"})
"""The packages that are never taken as the app in front when `package` is None:
the system UI (notification shade, lock screen, status bar), not an app."""


class PasteResult(NamedTuple):
    """What `Device.paste_text` reports when the paste was checked and worked.

    ``jar_removed`` is False when the removal of the helper's jar on the device
    could not be confirmed (the text is in the field all the same).
    ``package`` is the package that was selected and checked: the one given,
    or, when None was given, the app that was read as in front. Like the
    result itself it does not prove where the text landed.
    """

    jar_removed: bool
    package: str


class PasteInterrupted(KeyboardInterrupt):
    """Ctrl+C during a paste, carrying what the clean-up left.

    ``message`` says it in words and ``details`` has the same facts as an
    error of the route (``jar_may_remain``, ``clip_cleared`` or
    ``clip_may_hold_text``). Only fixed words and numbers.
    """

    def __init__(self, message: str, details: dict[str, object]) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class _Where(NamedTuple):
    """Where the focused field is: the window with focus, the activity, the
    chain of classes and ids from the root to the field, and the labels of
    its nearest labelled neighbours (see `_neighbours`)."""

    window: tuple[object, ...]
    activity: tuple[str, str] | None
    chain: tuple[tuple[str, str], ...]
    neighbours: tuple[tuple[str, str] | None, tuple[str, str] | None] = (None, None)


@dataclass(frozen=True, slots=True)
class _Field:
    """The one focused field of a dump, what its text was, and where it is."""

    element: Element
    hints_listed: bool
    where: _Where
    # the visible content of the whole window that holds the field (see
    # `_window_content`); compared before the key
    content: tuple[tuple[str, ...], ...] = ()

    @property
    def identity(self) -> tuple[object, ...]:
        """What tells this field from another one, without its text.

        The class, resource id, package, bounds, hint and password flag. The
        text is compared on its own, before the key (it changes by the paste);
        the window, activity, parent chain and neighbours are in `where`.
        """
        e = self.element
        return (
            e.class_name,
            e.resource_id,
            e.package,
            *e.bounds.to_list(),
            e.hint,
            e.content_desc,
            "password" in e.flags,
        )

    @property
    def identity_inside(self) -> tuple[object, ...]:
        """The field's identity without its bounds.

        After the paste the field's bounds can change (a clear button appears
        and the field narrows); the rest of what tells it apart stays.
        """
        e = self.element
        return (
            e.class_name,
            e.resource_id,
            e.package,
            e.hint,
            e.content_desc,
            "password" in e.flags,
        )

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
class _PasteState(_ClipState):
    """Where a paste has got to, for its error and its clean-up."""

    window_end: float = 0.0  # when the paste key must be done
    epoch: int = 0  # the pin epoch when the text was sent to the helper
    dump_start: float = 0.0  # when the latest dump was asked for
    guard_text: str = ""  # the field's text in the first check
    baseline_changed: bool = False  # the field's text changed before the key
    package: str = ""  # the app the paste is for, once it is known
    package_from: str = "given"  # or "foreground": read as the app in front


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
    """Whether `after` can be `base` with the first part of `piece` (all of it,
    or a cut of it) in place of a selected, non-empty part of `base`.

    When there are too many places to try, the answer is True: a selection
    cannot be ruled out.
    """
    prefix = 0
    while prefix < min(len(base), len(after)) and base[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < min(len(base), len(after)) and base[-1 - suffix] == after[-1 - suffix]
    ):
        suffix += 1
    if (prefix + 1) * (suffix + 1) > _SELECTION_TRIES:
        return True
    for at in range(prefix + 1):
        for end in range(max(len(base) - suffix, at + 1), len(base) + 1):
            kept = len(after) - at - (len(base) - end)
            if (
                0 < kept <= len(piece)
                and after[at : at + kept] == piece[:kept]
                and after[at + kept :] == base[end:]
            ):
                return True
    return False


_SELECTION_TRIES: Final = 200_000
_NORMAL_LIMIT: Final = 4000


def _normal(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _normal_inserted(base: str, piece: str, after: str) -> bool:
    """Whether `after` is `base` with `piece` inserted, once all are normalised.

    The text is joined before it is normalised, so a mark that composes with
    the character before it across the border counts.
    """
    target = _normal(after)
    return any(
        _normal(base[:at] + piece + base[at:]) == target for at in range(len(base) + 1)
    )


_JOINED_LIMIT: Final = 40


_WINDOW: Final = 4


def _could_compose(base: str, sent: str, after: str) -> bool:
    """Whether a joined normalisation is still possible for texts too long to
    search one by one.

    When something is not in normal form already, it cannot be ruled out. When
    all three are, a join can only differ from its normal form near its
    joints, so the candidates are tried near the places where `after` stops
    being `base` at the front and at the back, with a few characters of slack:
    each candidate (an earlier text with the paste, or a first part of it,
    inserted or in place of a selected part) is compared with `after` after
    both are normalised (NFC), whatever the characters are.
    """
    if any(unicodedata.normalize("NFC", text) != text for text in (base, sent, after)):
        return True
    front = 0
    while front < min(len(base), len(after)) and base[front] == after[front]:
        front += 1
    back = 0
    while back < min(len(base), len(after)) and base[-1 - back] == after[-1 - back]:
        back += 1
    target = _normal(after)
    for start in range(max(0, front - _WINDOW), min(len(base), front + _WINDOW) + 1):
        low = max(start, len(base) - back - _WINDOW)
        for end in range(low, min(len(base), len(base) - back + _WINDOW) + 1):
            raw = len(after) - start - (len(base) - end)
            for kept in range(max(0, raw - _WINDOW), min(len(sent), raw + _WINDOW) + 1):
                if end == start and kept == 0:
                    continue
                joined = base[:start] + sent[:kept] + base[end:]
                if joined != after and _normal(joined) == target:
                    return True
    return False


def _normal_forms_explain(base: str, sent: str, after: str) -> bool:
    """Whether `after` is explained only by normalisation: once normalised (NFC)
    it equals `base` with the paste, or a first part of it, inserted or in
    place of a selected part, although it is not that text letter for letter.

    The pieces are joined first and normalised after, so a mark that composes
    with the character next to it across a border counts. The search tries
    every selection and every cut, so it is only done for texts up to
    `_JOINED_LIMIT` characters; for longer ones the answer is True when
    something is not in normal form already (it cannot be ruled out) and False
    otherwise.
    """
    if len(base) > _JOINED_LIMIT or len(sent) > _JOINED_LIMIT:
        return _could_compose(base, sent, after)
    target = _normal(after)
    for start in range(len(base) + 1):
        for end in range(start, len(base) + 1):
            for kept in range(len(sent) + 1):
                if end == start and kept == 0:
                    continue
                joined = base[:start] + sent[:kept] + base[end:]
                if joined != after and _normal(joined) == target:
                    return True
    return False


def _outcome_for(sent: str, base: str, after: str) -> _Outcome:
    """Judge `after` against one earlier text of the field."""
    if _inserted(base, sent, after):
        return _Outcome("ok")
    if _normal_forms_explain(base, sent, after):
        return _Outcome("unverified", why="normalisation")
    if _replaced(base, sent, after):
        return _Outcome("unverified", why="selection_replaced")
    shown = len(after) - len(base)
    if 0 < shown < len(sent) and _inserted(base, sent[:shown], after):
        return _Outcome("cut", shown)
    if len(base) > _NORMAL_LIMIT or _normal_inserted(base, sent, after):
        # too long to try the Unicode forms, or they explain it: not certain
        return _Outcome("unverified", why="normalisation")
    return _Outcome("differs")


def _judge_paste(
    sent: str, field_texts: Sequence[str], after_texts: Sequence[str]
) -> _Outcome:
    """Judge the text of the field after the paste.

    Every text the field may have held before is tried, against every text it
    may hold now (a field that shows its hint as its text may be empty). The
    answer is given only when they all give the same one; if they differ the
    paste is ``unverified`` (``hint_ambiguous``).
    """
    outcomes = {
        _outcome_for(sent, base, after) for base in field_texts for after in after_texts
    }
    if len(outcomes) == 1:
        return outcomes.pop()
    return _Outcome("unverified", why="hint_ambiguous")


# What an error that leaves the route may say, by class: fixed words, nothing
# the device or the adb server printed. `InputFailedError` and
# `ElementNotFoundError` are built here from fixed words and are kept.
_FIXED_MESSAGES: Final = (
    (AdbServerUnavailableError, "the adb server cannot be reached"),
    (MultipleDevicesError, "more than one device is connected; choose one with -s"),
    (DeviceUnauthorizedError, "the device has not authorized this computer"),
    (DeviceOfflineError, "the device is offline"),
    (DeviceNotFoundError, "the device is gone, or is not the one that was chosen"),
    (DumpError, "the screen could not be read (uiautomator dump failed)"),
    (AdbError, "the adb request failed"),
)
_KEPT_DETAILS: Final = frozenset(
    {
        "command",
        "via",
        "step",
        "package",
        "package_from",
        "count",
        "not_edit_text",
        "helper_error",
        "why",
        "sent_length",
        "shown_length",
        "length_before",
        "length_after",
        "clip_cleared",
        "clip_may_hold_text",
        "jar_may_remain",
    }
)
_KEPT_REASONS: Final = frozenset(
    {"timeout", "pin_not_proven", "device_changed", "dump_failed", "deadline"}
)


def _fixed_error(error: UiprobeError) -> UiprobeError:
    """A new error with a fixed message from the closed list above.

    Nothing the device, adb or the server said is kept: not in the message,
    not in the details, and not as a cause or context.
    """
    if isinstance(error, InputFailedError | ElementNotFoundError):
        fixed: UiprobeError = type(error)(error.message, details=error.details)
    else:
        kind, message = next(
            ((k, m) for k, m in _FIXED_MESSAGES if isinstance(error, k)),
            (UiprobeError, "the paste failed"),
        )
        details = {k: v for k, v in error.details.items() if k in _KEPT_DETAILS}
        reason = error.details.get("reason")
        if reason in _KEPT_REASONS:
            details["reason"] = reason
        fixed = kind(message, details=details)
    fixed.__cause__ = fixed.__context__ = None
    fixed.__suppress_context__ = True
    return fixed


class _ClipboardMixin(_SendState, _ClipboardSetMixin):
    """Pasting text through the device clipboard."""

    # How the commands this mixin sends that change the device start (see
    # `adbwire.pin._PinMixin`): the paste key. The helper's requests go
    # through `_call` with `changing` given (`stateset.clipboard`).
    _CHANGING_PREFIXES = ("input ",)

    def paste_text(self, text: str, *, package: str | None) -> PasteResult:
        """Enter `text` into the focused field of `package` by pasting it.

        With `package` None, the app in front is read once, before anything is
        sent (the read that checks a given `package`), and used as `package`
        for every later check, exactly as if it had been given. No helper, no
        clipboard text and no input is sent when that read does not name an
        app by a valid package name (none, unknown, ambiguous:
        ``foreground_unknown``) or names ``com.android.systemui``
        (``system_ui_in_front``, see `SYSTEM_UI_PACKAGES`).

        Unlike `type_text` this takes any text of 1 to 1000 characters
        (control characters, line breaks, text direction controls and broken
        surrogates are refused). It puts the text on the device clipboard with
        a small helper program, presses ``KEYCODE_PASTE`` and clears the
        clipboard. What was on the clipboard before is lost.

        The whole route runs on the pinned transport (`pin_transport` is
        called first), under one absolute time limit (`ROUTE_LIMIT`), with the
        key due within `PASTE_WINDOW` seconds of the helper's ``ok``.

        It sends nothing unless all of these hold in the first reads: `package`
        is the app in front and owns the window with focus, exactly one element
        has input focus, that element is an ``android.widget.EditText`` and it
        is not a password field. Right before the paste key the window that
        has focus (before and after a fresh dump), the activity, the chain of
        classes and ids above the field, and the field (class, resource id,
        package, bounds) are read again and must be the same, or the key is not
        sent. After the paste the same things are read once more and the
        field's text is compared with its text in the fresh dump.

        On the device, ``/data/local/tmp/uiprobe-clip.jar`` (2,990 bytes,
        built in memory and checked against a pinned SHA-256) is pushed, run
        with ``app_process`` and removed by the helper itself and again by
        uiprobe (``rm -f``, then a check that it is gone, through the pin
        check). The text goes to the helper on its input through the adb
        connection: it is in no command and no file.

        Returns:
            A `PasteResult`. ``jar_removed`` False means the removal of the
            jar was not confirmed although the text was pasted and checked;
            ``package`` is the package that was selected and checked.

        Raises:
            TypeError: `text` is not a str, or `package` is neither a str nor
                None.
            ValueError: `package` is not a package name, or `text` is empty,
                longer than 1000 characters or has a character that is not
                pasted (`TextNotTypedError`; nothing is sent).
            ElementNotFoundError: The paste key was not sent (nothing at all
                was sent when ``details`` has no ``step``):
                ``details["reason"]`` is ``other_app_in_front``,
                ``no_focused_field``, ``several_focused_fields``,
                ``password_field``, ``foreground_unknown``,
                ``system_ui_in_front`` or, right before the key,
                ``focus_changed``. ``details["package_from"]`` is ``given`` or
                ``foreground``, next to ``details["package"]`` (which
                ``foreground_unknown`` does not have).
            InputFailedError: ``details["step"]`` is ``build``, ``push``,
                ``set_clip``, ``paste``, ``clear`` or ``verify`` and
                ``details["reason"]`` says why. ``text_cut`` (with
                ``sent_length`` and ``shown_length``) means the field kept only
                the first part of the text, ``text_differs`` that it shows
                something else, ``not_verified`` that the dump cannot settle it,
                ``deadline`` that a time limit passed.
            DumpError, AdbError, AdbServerUnavailableError, DeviceNotFoundError,
            DeviceOfflineError, DeviceUnauthorizedError: With a fixed message
                from a closed list, never what the device or adb said, and no
                cause or context.
            PasteInterrupted: (a `KeyboardInterrupt`) after something was sent.

        ``details["clip_cleared"]`` is True only when the helper said it
        cleared the clipboard; ``details["clip_may_hold_text"]`` is True in
        every other case after the text was sent. ``details["jar_may_remain"]``
        is True when the jar's removal was not confirmed, or could not be sent.
        The first three exceptions are raised before anything is sent. No error
        and no output holds the text.
        """
        try:
            plain = _clipboard_text(text)
            # a plain str, or None for the app in front
            wanted = None if package is None else str.__str__(check_package(package))
            jar = self._helper_jar()
        except (TypeError, ValueError, UiprobeError) as invalid:
            # nothing was sent; leave without the caller's exception as context
            _raise_detached(invalid)
        state = _PasteState()
        failure: BaseException | None = None
        try:
            self._route(plain, wanted, jar, state)
        except UiprobeError as error:
            failure = self._sanitised(error, state)
            self._scrub_pin()
        except KeyboardInterrupt as interrupt:
            if not state.started:
                raise
            failure = self._interrupted_report(interrupt, state)
        if failure is not None:
            _raise_detached(failure)
        return PasteResult(state.jar_removed, state.package)

    def _route(
        self, text: str, wanted: str | None, jar: bytes, state: _PasteState
    ) -> None:
        """The whole route: pin, guard, steps, clean-up, check.

        `wanted` None means the app in front, read by the guard.
        """
        state.deadline = self._clock() + ROUTE_LIMIT
        self.pin_transport()
        pinned = self.pinned_identity
        if pinned is None or not pinned.boot_id:
            msg = (
                "the device's boot id could not be read, so the device cannot be"
                " proven later and the helper is not sent; nothing was sent"
            )
            raise InputFailedError(msg, details=_details(reason="no_boot_id"))
        before = self._guard(wanted, state)
        package = state.package
        state.guard_text = before.element.text
        fresh = before
        try:
            fresh = self._paste_steps(text, package, jar, before, state)
        finally:
            if state.started:
                try:
                    self._release(state)
                finally:  # also when Ctrl+C ends the wait for the helper
                    state.jar_removed = self._remove_helper()
        state.step = "verify"
        self._time(state)
        self._verify(text, package, fresh, state)
        self._time(state)  # a pause in the comparison is no success past the limit

    # --- before anything is sent ---

    def _guard(self, wanted: str | None, state: _PasteState) -> _Field:
        """Read the screen once; refuse unless the paste has one safe target.

        The app in front is read once. With `wanted` None that read is the
        package (`state.package_from` becomes ``foreground``), refused unless
        it is a valid package name and not the system UI; every check after it
        is the one a given package gets.
        """
        self._time(state)
        front = self.foreground()
        if wanted is None:
            state.package_from = "foreground"
            wanted = _front_package(front)
        state.package = wanted
        if front != wanted:
            raise _refusal("other_app_in_front", wanted, late=False)
        return self._read_field(wanted, late=False, state=state)

    def _read_field(self, package: str, *, late: bool, state: _PasteState) -> _Field:
        """The window with focus, a fresh dump, the window again, the activity.

        Raises `ElementNotFoundError` unless the window with focus is
        `package`'s both times, it did not change in between, the dump that
        names the activity still shows it with the focus, and exactly one
        focused non-password EditText of `package` is in the dump.
        """
        self._time(state)
        first = self.focused_window()
        if not _owns(first, package):
            raise _refusal("other_app_in_front", package, late=late)
        state.dump_start = self._clock()  # the key's 3 seconds count from here
        elements, hints_listed = self._read_elements()
        self._time(state)
        second = self.focused_window()
        if not _owns(second, package):
            raise _refusal("other_app_in_front", package, late=late)
        found = self._focused(elements, package, late=late)
        if isinstance(found, ElementNotFoundError):
            raise found
        activity, focus = self._component_and_focus()
        if activity is None:
            raise _refusal("activity_unknown", package, late=late)
        if activity[0] != package:
            raise _refusal("other_app_in_front", package, late=late)
        if first != second or not _still_focused(second, focus):
            raise _refusal("focus_changed", package, late=late)
        twins = _twins(elements, found)
        if twins:
            raise _refusal("field_not_unique", package, late=late, count=twins + 1)
        where = _Where(
            tuple(second or ()),
            activity,
            _chain(elements, found),
            _neighbours(elements, found),
        )
        return _Field(found, hints_listed, where, _window_content(elements, found))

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
        if "password" in element.flags or not element.password_false:
            # a missing attribute is not a statement that it is no password field
            unknown = "password" not in element.flags
            return _refusal("password_field", package, late=late, unknown=unknown)
        return element

    # --- the steps on the device ---

    def _paste_steps(
        self, text: str, package: str, jar: bytes, before: _Field, state: _PasteState
    ) -> _Field:
        """Push, start the helper, paste, and have the clipboard cleared.

        Returns the field as the fresh dump right before the key showed it.
        """
        stream = self._start_helper(jar, state)
        # The helper's own timer runs from the moment it has the text, so the
        # key's time and the pin epoch it is bound to start here, not at ``ok``.
        state.window_end = self._clock() + PASTE_WINDOW
        state.epoch = self._epoch
        self._set_clip(stream, text, state)
        state.step = "paste"
        self._epoch_unmoved(state)
        # The device is proven before the pre-key dump, so that nothing slow
        # (no device read) lies between the end of the final comparison and the
        # write of the key but the pin's own dispatch check.
        self._prove_boot(state)
        fresh = self._recheck(package, before, state)
        # Kept as a second guard: `_recheck` already refuses a field whose text
        # changed since the first check, so this is False whenever it is read.
        state.baseline_changed = fresh.element.text != before.element.text
        self._press_paste(state)
        self._clear_clip(stream, state)
        return fresh

    def _recheck(self, package: str, before: _Field, state: _PasteState) -> _Field:
        """Right before the paste key: the same field, in the same window.

        Reads the window with focus before and after a fresh dump, and the
        activity. Raises `ElementNotFoundError` (the key is then not sent)
        unless they all equal what the first reads showed: the window (owner,
        title, token, user), the activity, the chain of classes and ids above
        the field and the field itself.
        """
        try:
            now = self._read_field(package, late=True, state=state)
        except ElementNotFoundError as refusal:
            if refusal.details["reason"] in {
                "other_app_in_front",
                "password_field",
                "focus_changed",
                "field_not_unique",
                "activity_unknown",
            }:
                raise
            raise _refusal("focus_changed", package, late=True) from None
        if (
            now.where != before.where
            or now.identity != before.identity
            or now.element.text != before.element.text  # exactly as first read
        ):
            raise _refusal("focus_changed", package, late=True)
        if now.content != before.content:
            raise _refusal("screen_changed", package, late=True)
        return now

    def _press_paste(self, state: _PasteState) -> None:
        """Send the paste key, within the window the helper's own timer leaves.

        The time is checked again on the connection, right before the request
        is written, so a handshake that was slow cannot let it go late.
        """
        self._time(state)
        self._epoch_unmoved(state)
        now = self._clock()
        left = min(state.window_end, state.deadline) - now
        sent_by = min(state.window_end, state.dump_start + KEY_AFTER_DUMP)
        if left < 1.0:
            raise self._late_key()
        if now >= state.dump_start + KEY_AFTER_DUMP:
            raise self._stale_screen()
        code = _key_code(PASTE_KEY, None)
        try:
            output = self._shell_text(
                quote_args("input", "keyevent", code) + _EXIT_SUFFIX,
                timeout=left,
                dispatch=self._dispatch(state, sent_by, state.epoch),
            )
        except DeviceNotFoundError as error:
            reason = error.details.get("reason")
            if reason == SEND_STOPPED:
                raise self._stale_screen() from None
            if reason == PIN_NOT_PROVEN:
                raise self._epoch_moved() from None
            raise
        failure = _input_failure("key", {"key": code}, output)
        if failure is not None:
            reason = failure.details.get("reason")
            msg = "the device did not report that the paste key was sent"
            raise self._doubt(
                InputFailedError(msg, details=_details(step="paste", reason=reason))
            )

    def _epoch_unmoved(self, state: _PasteState) -> None:
        """Raise unless the pin epoch is still what it was when the helper got
        the text: after a reconnect or a renumbering the helper's own timer may
        have run out, so the key is not sent."""
        if self._epoch != state.epoch:
            raise self._epoch_moved()

    @staticmethod
    def _epoch_moved() -> InputFailedError:
        msg = (
            "the connection to the device changed after the helper got the"
            " text, so the helper may already have cleared the clipboard; the"
            " paste key was not sent"
        )
        return InputFailedError(
            msg, details=_details(step="paste", reason="connection_changed")
        )

    @staticmethod
    def _stale_screen() -> InputFailedError:
        msg = (
            f"more than {KEY_AFTER_DUMP:g} seconds passed since the screen was"
            " last read; the paste key was not sent"
        )
        return InputFailedError(msg, details=_details(step="paste", reason="deadline"))

    @staticmethod
    def _late_key() -> InputFailedError:
        msg = (
            "too little time is left before the helper clears the clipboard;"
            " the paste key was not sent"
        )
        return InputFailedError(msg, details=_details(step="paste", reason="deadline"))

    def _scrub_pin(self) -> None:
        """Keep a failed pin without the identifiers in its message.

        The pin keeps the message and details of its failure and raises them
        for every later request of this `Device`; they hold the device's serial
        and transport number. After a paste they are replaced by fixed words,
        so that a later read through the same object shows neither.
        """
        if self._broken is not None:
            self._broken = (
                "the device is not the one that was proven",
                {"reason": "device_changed"},
            )

    def _sanitised(self, error: UiprobeError, state: _PasteState) -> UiprobeError:
        """The error to raise for `error`: a fixed message, details from the
        closed list, and what is left on the device and the clipboard."""
        if isinstance(error, DeviceNotFoundError) and (
            error.details.get("reason") == SEND_STOPPED
        ):
            msg = "the paste took longer than its time limit; nothing more was sent"
            error = InputFailedError(
                msg, details=_details(step=state.step, reason="deadline")
            )
        fixed = _fixed_error(error)
        if isinstance(fixed, ElementNotFoundError):
            fixed.details = _with_origin(fixed.details, state.package_from)
        details = fixed.details
        details.setdefault("command", "type")
        details.setdefault("via", "clipboard")
        notes = self._left_behind(state, details)
        if state.started:
            details.setdefault("step", state.step)
        if notes:
            fixed.message = fixed.message + "; " + "; ".join(notes)
        fixed.args = (fixed.message,)
        return fixed

    def _interrupted_report(
        self, interrupt: KeyboardInterrupt, state: _PasteState
    ) -> PasteInterrupted:
        """Ctrl+C after something was sent: say what the clean-up left."""
        details = _details(step=state.step)
        notes = self._left_behind(state, details)
        message = "; ".join(["interrupted", *notes])
        report = PasteInterrupted(message, details)
        report.__cause__ = report.__context__ = None
        report.__suppress_context__ = True
        del interrupt
        return report

    # --- after the paste ---

    def _verify(
        self, sent: str, package: str, fresh: _Field, state: _PasteState
    ) -> None:
        """Read again and compare with the field as the pre-key dump showed it.

        Raises `InputFailedError` unless it matches.
        """
        numbers = {"sent_length": len(sent), "length_before": len(fresh.element.text)}
        try:
            now = self._read_field(package, late=True, state=state)
        except ElementNotFoundError:
            raise self._not_verified("field_changed", numbers, None) from None
        self._time(state)  # a check that ended after the limit is no success
        # The neighbours were compared before the key. After it they may change
        # because of the paste (a character counter, a validation message), so
        # only the window, activity, parent chain and the field's own
        # attributes are compared here.
        if not _same_after(fresh, now):
            raise self._not_verified("field_changed", numbers, None)
        if now.element.hint and now.element.text == now.element.hint:
            # the field shows its hint as its text: it may be empty now (a paste
            # handler can consume the key and clear the field)
            raise self._not_verified("hint_ambiguous", numbers, len(now.element.text))
        if not fresh.hints_listed and now.element.text in {
            fresh.element.text,
            state.guard_text,
        }:
            # a text the field showed before is no proof of a landed paste
            raise self._not_verified("hint_ambiguous", numbers, len(now.element.text))
        if _placeholder_replaced(fresh, now, sent):
            return
        if not fresh.hints_listed:
            # No element of this dump has a hint attribute (before Android 13
            # or so): a hint cannot be told from typed text, so only the plain
            # case is a success, and nothing else is judged.
            if _inserted(fresh.element.text, sent, now.element.text):
                return
            raise self._not_verified("hint_ambiguous", numbers, len(now.element.text))
        shown_now = now.element.text
        hint_now = now.element.hint
        # a field that shows its hint as its text may be empty now
        afters = (shown_now, "") if hint_now and shown_now == hint_now else (shown_now,)
        outcome = _judge_paste(sent, fresh.texts, afters)
        after = len(now.element.text)
        if outcome.kind != "ok" and state.baseline_changed:
            # the field changed by itself (autofill) between the two dumps
            raise self._not_verified("baseline_changed", numbers, after)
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


def _raise_detached(failure: BaseException) -> NoReturn:
    """Raise `failure` with no context, even when the caller is handling
    another exception (it would be kept as ``__context__`` otherwise)."""
    try:
        raise failure
    except BaseException as raised:
        raised.__context__ = None
        raised.__suppress_context__ = True
        raise


def fixed_failure(error: UiprobeError) -> UiprobeError:
    """`error` as the paste route reports it: fixed words, no cause or context.

    For what happens before `Device.paste_text` runs (choosing the device).
    """
    fixed = _fixed_error(error)
    fixed.details.setdefault("command", "type")
    fixed.details.setdefault("via", "clipboard")
    return fixed


_CONTENT_FLAGS: Final = frozenset(
    {"checked", "selected", "disabled", "checkable", "focusable"}
)
"""The state flags of an element that count as visible content: ``checked``,
``selected``, ``checkable``, ``focusable`` and ``disabled`` (not enabled).
``focused`` is not one of them (the field itself must be focused, which
`_focused` checks)."""


def _window_content(
    elements: Sequence[Element], field: Element
) -> tuple[tuple[str, ...], ...]:
    """The visible content of the whole window that holds `field`.

    The window is the top-level element above `field` and everything under
    it. The content is the list, in document order, of every element's
    (text, content description, hint, class, resource id, bounds, and the
    flags in `_CONTENT_FLAGS`). The field's own text is left out (it is
    compared on its own, exactly as it was first read).
    """
    by_id = {e.id: e for e in elements}
    root = field
    while root.parent is not None and root.parent in by_id:
        root = by_id[root.parent]
    inside: set[str] = set()
    content: list[tuple[str, ...]] = []
    for e in elements:
        if e.id != root.id and e.parent not in inside:
            continue
        inside.add(e.id)
        text = "" if e.id == field.id else e.text
        bounds = ",".join(str(v) for v in e.bounds.to_list())
        flags = ",".join(f for f in e.flags if f in _CONTENT_FLAGS)
        content.append(
            (text, e.content_desc, e.hint, e.class_name, e.resource_id, bounds, flags)
        )
    return tuple(content)


def _placeholder_replaced(fresh: _Field, now: _Field, sent: str) -> bool:
    """Whether the paste replaced the placeholder of an empty field.

    Before the key the field showed a text that is its placeholder: the text
    equals its listed hint or, on a dump without any hint attribute, it is
    simply the text shown in the first check and the pre-key dump. After the
    paste the field shows exactly the pasted text, so the placeholder is gone
    and the paste stands in its place. Accepted limit: a field whose real text
    equals its placeholder, fully selected, is judged as empty; when either
    dump marks the field as selected, nothing is judged here.
    """
    before = fresh.element.text
    if not before or before == sent or now.element.text != sent:
        return False
    if "selected" in fresh.element.flags or "selected" in now.element.flags:
        return False
    if fresh.hints_listed:
        return fresh.element.hint != "" and before == fresh.element.hint
    return True


BOUNDS_SHIFT: Final = 0.25
"""Most the right edge of the field may move after the paste, as a share of its
old width: room for one clear button, and no more."""


def _bounds_after_ok(old: Element, new: Element) -> bool:
    """Whether `new` can be the bounds of the field `old` after the paste.

    The left, top and bottom edges must be equal. Only the right edge may move,
    by at most `BOUNDS_SHIFT` of the old width (a clear button appears and
    narrows the field, or goes and widens it).
    """
    a, b = old.bounds, new.bounds
    if (a.left, a.top, a.bottom) != (b.left, b.top, b.bottom) or b.right <= b.left:
        return False
    return abs(b.right - a.right) <= a.width * BOUNDS_SHIFT


def _same_after(fresh: _Field, now: _Field) -> bool:
    """Whether `now`, read after the paste, is the field `fresh` was before it.

    The window, activity and parent chain, and the field's class, resource id,
    package, hint, content description and password flag must be the same. The
    left, top and bottom edges of the bounds must be equal and the right edge
    may move by at most a quarter of the width (a clear button appears and the
    field narrows). The neighbouring labels are not compared
    here: they were compared before the key, and after it a label can change
    because of the paste (a counter) or a neighbour in the field's own
    container can appear (the clear button). Two fields that look the same
    cannot be told apart without the bounds: the read refuses a field that is
    not unique before this is asked.
    """
    quiet = (None, None)
    return (
        now.where._replace(neighbours=quiet) == fresh.where._replace(neighbours=quiet)
        and now.identity_inside == fresh.identity_inside
        and _bounds_after_ok(fresh.element, now.element)
    )


def _chain(elements: Sequence[Element], field: Element) -> tuple[tuple[str, str], ...]:
    """The classes and resource ids from the root down to `field`."""
    by_id = {e.id: e for e in elements}
    chain: list[tuple[str, str]] = []
    current: Element | None = field
    while current is not None:
        chain.append((current.class_name, current.resource_id))
        current = by_id.get(current.parent) if current.parent is not None else None
    return tuple(reversed(chain))


def _is_label(element: Element) -> bool:
    return bool(element.text.strip() or element.content_desc.strip())


def _neighbours(
    elements: Sequence[Element], field: Element
) -> tuple[tuple[str, str] | None, tuple[str, str] | None]:
    """The labels of the nearest labelled neighbours of `field`.

    The elements are in document order (the dump's order). A neighbour is an
    element that is a sibling of `field` or a sibling of one of its ancestors
    (its parent is the field's parent or one of its ancestors), is not itself
    an ancestor of `field`, and has a text or a content description that is not
    blank. The previous neighbour is the nearest such element before `field`
    in document order, the next one the nearest after it. Each is given as
    ``(text, content_desc)``, or None when there is none. Elements of other
    windows (no parent in the chain) never count.
    """
    by_id = {e.id: e for e in elements}
    above: set[str] = set()
    parent = field.parent
    while parent is not None:
        above.add(parent)
        parent = by_id[parent].parent if parent in by_id else None
    previous = following = None
    seen = False
    for element in elements:
        if element.id == field.id:
            seen = True
            continue
        if element.parent not in above or element.id in above or not _is_label(element):
            continue
        label = (element.text, element.content_desc)
        if seen:
            following = label
            break
        previous = label
    return previous, following


def _twins(elements: Sequence[Element], field: Element) -> int:
    """How many other fields look the same as `field` in everything the dump shows.

    Another focusable element of the same class with the same resource id,
    hint, text, password flag, chain of parents and neighbouring labels
    (bounds do not count: two fields are never in one place).
    """

    def signature(e: Element) -> tuple[object, ...]:
        return (
            e.class_name,
            e.resource_id,
            e.hint,
            e.content_desc,
            e.text,
            "password" in e.flags,
            _chain(elements, e),
            _neighbours(elements, e),
        )

    mine = signature(field)
    return sum(
        1
        for e in elements
        if e.id != field.id
        and e.class_name == field.class_name
        and "focusable" in e.flags
        and signature(e) == mine
    )


def _owns(window: FocusedWindow | None, package: str) -> bool:
    """Whether the window with input focus belongs to `package` (Android user 0)."""
    return window is not None and window.owner == package and window.user == 0


def _still_focused(
    window: FocusedWindow | None, focus: tuple[str, str, str] | None
) -> bool:
    """Whether `focus`, the ``(hash, title, user)`` of a later dump, is `window`.

    A dump that does not tell the window with focus counts as a change.
    """
    return (
        window is not None
        and focus is not None
        and focus == (window.window, window.title, str(window.user))
    )


_REFUSALS: Final = {
    "other_app_in_front": "{package} is not the app in front",
    "foreground_unknown": "the app in front could not be told",
    "system_ui_in_front": "the system UI is in front, not an app",
    "no_focused_field": "no element has input focus in the dump",
    "several_focused_fields": "several elements have input focus in the dump",
    "password_field": "the focused field is a password field",
    "focus_changed": "the focused field is not the one that was checked",
    "activity_unknown": "the activity in front could not be told",
    "screen_changed": "the screen changed after it was checked",
    "field_not_unique": (
        "another field of the screen is the same in everything the dump shows"
    ),
}


def _front_package(front: str | None) -> str:
    """The app in front as the package of a paste, or the refusal.

    ``foreground_unknown`` when the read named none, or a name that is not a
    valid package name (it is not shown); ``system_ui_in_front`` for one of
    `SYSTEM_UI_PACKAGES`.
    """
    try:
        package = str.__str__(check_package(front))
    except (TypeError, ValueError):
        raise _refusal("foreground_unknown", None, late=False) from None
    if package in SYSTEM_UI_PACKAGES:
        raise _refusal("system_ui_in_front", package, late=False)
    return package


def _with_origin(details: dict[str, object], origin: str) -> dict[str, object]:
    """`details` with ``package_from`` (`origin`) right after ``package``, or
    at the end when there is no ``package``."""
    out: dict[str, object] = {}
    for key, value in details.items():
        if key != "package_from":
            out[key] = value
        if key == "package":
            out["package_from"] = origin
    out.setdefault("package_from", origin)
    return out


def _refusal(
    reason: str, package: str | None, *, late: bool, **extra: object
) -> ElementNotFoundError:
    """The refusal `reason`: before anything is sent, or (`late`) before the key.

    Fixed words and numbers only, and `package` (left out when None). The
    message of `no_focused_field` says so when the focused element is not an
    EditText (``not_edit_text``).
    """
    what = _REFUSALS[reason].format(package=package)
    if extra.get("not_edit_text"):
        what = f"the focused element is not an {EDIT_TEXT}"
    if extra.get("unknown"):
        what = "the dump does not say that the focused field is not a password field"
    end = "the paste key was not sent" if late else "nothing was sent"
    if reason == "screen_changed":
        end += "; try again on a still screen, or use plain uidrive type for ASCII text"
    kept = {k: v for k, v in extra.items() if k != "unknown"}
    if package is not None:
        kept = {"package": package, **kept}
    details = _details(reason=reason, **kept)
    return ElementNotFoundError(f"{what}; {end}", details=details)
