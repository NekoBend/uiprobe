"""`_VibrateMixin`: one vibration of the device, sent through ``cmd``.

Measured on emulators at API 24, 26, 28, 30, 31, 33, 35, 36 and 37 (the help
text of ``cmd vibrator`` and ``cmd vibrator_manager`` on each):

- API 24: ``cmd vibrator`` prints ``No shell command implementation.`` with
  exit status 0, and there is no ``vibrator_manager`` service. No shell
  command vibrates, so uiprobe sends none there.
- API 26 to 30: ``cmd vibrator vibrate duration [description]``. API 30 adds
  the common option ``-f`` (ignore Do Not Disturb), which uiprobe never sends.
  The service uses the description as the package name of the app-op check:
  on an API 30 emulator ``uiprobe`` failed that check (a SecurityException in
  the log) and the vibration was dropped with exit status 0, while
  ``com.android.shell``, the shell's own package, was accepted and played.
  API 26, 27 and 28 refuse more than 200 ms (``IllegalArgumentException:
  maximum duration is 200``, seen on API 26 and 28 emulators; API 27 read from
  the Android source), so there the script runs no command for a longer
  vibration. API 29 and 30 have no such limit.
- API 31 and later: the ``vibrator`` service is gone (``cmd: Can't find
  service: vibrator``, exit status 20) and ``cmd vibrator_manager synced
  [options] <effect>...`` with the effect ``oneshot <duration>`` takes its
  place, with the common options ``-f`` and ``-d <description>``.
- API 33 and later: the common option ``-B`` runs the vibration in the
  background; without it the command waits until the vibration has ended.

The API level is read and the form chosen on the device, in the same shell
request that vibrates (`_vibrate_script`), so the level that chose the form is
the level of the device that runs it. Whether a device really vibrates is not
seen by uiprobe: it never requests force, and the device's settings and policy
(silent mode, Do Not Disturb, vibration intensity) can suppress the vibration
while the command still reports success; an emulator has no physical vibrator.
"""

from __future__ import annotations

import re
from typing import Final, NamedTuple

from adbwire.adb import quote_args
from adbwire.errors import InputFailedError
from adbwire.failure import (
    _OUTPUT_LIMIT,
    EXIT_MARKER,
)
from stateset.state import _StateSetState

# The start of the script: it reads the level as ``getprop`` printed it, and
# only when ``getprop`` exited with 0 and its output ends in a line feed.
# ``echo ".$?"`` after the output keeps every trailing line feed (command
# substitution would drop them) and appends the exit status; the value is
# used only when it ends in ``$nl.0`` (``$nl``: one line feed, made the same
# way from ``echo``), and then with that suffix removed. Anything else empties
# it, so it matches no level pattern. ``getprop``'s error output is
# discarded: the ``shell:`` service sends it in the same stream as the rest,
# where a failed read's message would make the reply unreadable. `_VibrateMixin`
# lists it in its `_CHANGING_PREFIXES`, so a request that starts with it always
# counts as one that changes the device.
_SCRIPT_START: Final = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)


DEFAULT_VIBRATE_MS: Final = 500


MAX_VIBRATE_MS: Final = 5000


# The lowest API level that has a shell command which vibrates.
MIN_VIBRATE_API: Final = 26


# Up to this API level ``cmd vibrator vibrate`` refuses more than
# `_CAPPED_MAX_MS` (``maximum duration is 200``).
_CAPPED_API: Final = 28


_CAPPED_MAX_MS: Final = 200


# From this API level ``cmd vibrator_manager`` replaces ``cmd vibrator``.
_VIBRATOR_MANAGER_API: Final = 31


# From this API level ``-B`` (do not wait for the vibration to end) exists.
_BACKGROUND_API: Final = 33


# The description the device records with the vibration (API 31 and later).
_DESCRIPTION: Final = "uiprobe"


# The description argument of ``cmd vibrator vibrate`` (API 26 to 30). The
# service uses it as the package name of the app-op check, so it is the shell's
# own package; another name makes the check fail and the vibration is dropped.
_SHELL_PACKAGE: Final = "com.android.shell"


# Seconds added to the vibration's own length for the shell call's read
# timeout (the command may wait for the vibration to end).
_VIBRATE_SLACK: Final = 10.0


# The script's first line: the API level that chose the form. Only the
# canonical spelling of 0 to 999 reaches it (no leading zero); the case
# patterns admit nothing else.
_API_MARKER: Final = "uiprobe-api:"


# A reply longer than this (in characters) is not split into lines: it is
# ``unexpected_output`` with an excerpt. The script prints a few short lines.
_REPLY_LIMIT: Final = 65536


# An exit status the shell can report: 0 to 255, canonical digits.
_SHELL_STATUS: Final = re.compile(r"0|[1-9][0-9]{0,2}")


_MAX_SHELL_STATUS: Final = 255


# The script's last line when the level is below `MIN_VIBRATE_API`.
_UNSUPPORTED_LINE: Final = "uiprobe-vibrate:unsupported"


# The script's last line when the level is 26 to `_CAPPED_API` and the
# duration is over `_CAPPED_MAX_MS`.
_OVER_LIMIT_LINE: Final = "uiprobe-vibrate:duration_over_limit"


# The script's only line when the level is not 0 to 999 in canonical form.
_UNKNOWN_LINE: Final = "uiprobe-vibrate:unknown_api"


_API_LINE: Final = re.compile(rf"{_API_MARKER}(0|[1-9][0-9]{{0,2}})")


# The levels each form of the script runs at, as shell case patterns, with a
# level of that form for `_vibrate_command`: 26 to 28 (the first, where the
# duration is limited), 29 and 30, 31 and 32, 33 to 999.
_FORM_PATTERNS: Final = (
    (MIN_VIBRATE_API, "2[6-8]"),
    (_CAPPED_API + 1, "29|30"),
    (_VIBRATOR_MANAGER_API, "3[12]"),
    (_BACKGROUND_API, "3[3-9]|[4-9][0-9]|[1-9][0-9][0-9]"),
)


# 0 to 25: no vibrate command.
_UNSUPPORTED_PATTERN: Final = "[0-9]|1[0-9]|2[0-5]"


_VIBRATE_MESSAGES: Final = {
    "no_exit_status": (
        "the device did not report an exit status for the vibrate command"
    ),
    "exit_status": "the vibrate command failed on the device with exit status {status}",
    "unexpected_output": (
        "the vibrate command printed a line other than the exit status marker"
    ),
}


class VibrateResult(NamedTuple):
    """What `Device.vibrate` sent.

    ``api_level`` is the level the device read in the same request.
    ``command`` is the vibrate command uiprobe rebuilt on this computer from
    that level and the duration, without the exit status marker: the command
    the script runs at that level, not text taken from the device's reply.
    """

    api_level: int
    command: str


def _check_vibrate_ms(ms: object) -> int:
    """Return `ms` when it is an int from 1 to `MAX_VIBRATE_MS` (not a bool)."""
    if type(ms) is not int:
        msg = f"ms must be an int, not {type(ms).__name__}"
        raise TypeError(msg)
    if not 1 <= ms <= MAX_VIBRATE_MS:
        msg = f"ms must be from 1 to {MAX_VIBRATE_MS}, not {ms}"
        raise ValueError(msg)
    return ms


def _vibrate_command(api_level: int, ms: int) -> str:
    """Return the command that vibrates for `ms` ms at `api_level` (26 or more).

    The command is without the exit status marker. It never has ``-f``.

    Raises:
        TypeError: `api_level` or `ms` is not an int (a bool is not one).
        ValueError: `api_level` is below `MIN_VIBRATE_API`, `ms` is outside
            1 to `MAX_VIBRATE_MS`, or `ms` is over `_CAPPED_MAX_MS` at a level
            up to `_CAPPED_API`.
    """
    if type(api_level) is not int:
        msg = f"api_level must be an int, not {type(api_level).__name__}"
        raise TypeError(msg)
    duration = str(_check_vibrate_ms(ms))
    if api_level < MIN_VIBRATE_API:
        msg = f"no shell command vibrates below API {MIN_VIBRATE_API}"
        raise ValueError(msg)
    if api_level <= _CAPPED_API and int(duration) > _CAPPED_MAX_MS:
        msg = f"API {api_level} accepts at most {_CAPPED_MAX_MS} ms"
        raise ValueError(msg)
    if api_level < _VIBRATOR_MANAGER_API:
        return quote_args("cmd", "vibrator", "vibrate", duration, _SHELL_PACKAGE)
    background = ("-B",) if api_level >= _BACKGROUND_API else ()
    words = ("cmd", "vibrator_manager", "synced", *background, "-d", _DESCRIPTION)
    return quote_args(*words, "oneshot", duration)


def _vibrate_script(ms: int) -> str:
    """Return the one shell request of `Device.vibrate` for `ms` ms.

    The device reads its API level, and the case statement runs at most one
    vibrate command, the one `_vibrate_command` gives for that level, after a
    line naming the level and followed by the exit status marker. Below API 26
    it runs none and prints `_UNSUPPORTED_LINE`; at API 26 to 28 with `ms` over
    200 it runs none and prints `_OVER_LIMIT_LINE`; for a value that is not 0 to
    999 in canonical form (no leading zero, nothing around it) it runs none and
    prints only `_UNKNOWN_LINE`.
    """
    duration = _check_vibrate_ms(ms)
    branches = [
        f"{patterns}) echo {_API_MARKER}$sdk; echo {_OVER_LIMIT_LINE};;"
        if level <= _CAPPED_API and duration > _CAPPED_MAX_MS
        else f"{patterns}) echo {_API_MARKER}$sdk;"
        f" {_vibrate_command(level, duration)}; echo {EXIT_MARKER}$?;;"
        for level, patterns in _FORM_PATTERNS
    ]
    branches.append(
        f"{_UNSUPPORTED_PATTERN}) echo {_API_MARKER}$sdk; echo {_UNSUPPORTED_LINE};;"
    )
    branches.append(f"*) echo {_UNKNOWN_LINE};;")
    return _SCRIPT_START + " ".join(branches) + " esac"


def _reply(output: str) -> tuple[list[str], str]:
    """Split the script's reply into its complete lines and the rest.

    A complete line ends in a line feed, with one CR before it removed (a
    CRLF reply); the rest is the text after the last line feed, empty when
    the reply ends in one. Empty lines are kept. The reply is at most
    `_REPLY_LIMIT` characters (see `_VibrateMixin.vibrate`).
    """
    *complete, rest = output.split("\n")
    return [line.removesuffix("\r") for line in complete], rest


def _failure(
    where: dict[str, object], reason: str, text: str, status: int | None = None
) -> InputFailedError:
    """The failure for `reason`, with `text` as ``output`` when not blank."""
    details: dict[str, object] = {"command": "vibrate", **where}
    if status is not None:
        details["exit_status"] = status
    details["reason"] = reason
    shown = text.strip()[:_OUTPUT_LIMIT].rstrip()
    if shown:
        details["output"] = shown
    return InputFailedError(
        _VIBRATE_MESSAGES[reason].format(status=status), details=details
    )


def _unexpected(
    where: dict[str, object], lines: list[str], rest: str
) -> InputFailedError:
    """The failure for a reply that does not have the script's shape."""
    reason = "unexpected_output" if lines or rest else "no_exit_status"
    return _failure(where, reason, "\n".join([*lines, rest]))


def _shell_status(line: str) -> int | None:
    """The status of an exit status marker line, None if it is not one.

    A shell status is 0 to 255 in canonical digits (no leading zero).
    """
    if not line.startswith(EXIT_MARKER):
        return None
    value = line[len(EXIT_MARKER) :]
    if _SHELL_STATUS.fullmatch(value) is None or int(value) > _MAX_SHELL_STATUS:
        return None
    return int(value)


def _vibrated(
    where: dict[str, object], lines: list[str], rest: str
) -> InputFailedError | None:
    """Judge what followed the API line of a level that runs a vibrate
    command; None is success.

    Success is exactly one complete line, ``uiprobe-exit:0``. Nothing at all,
    or text after the last line feed (a cut reply), is ``no_exit_status``.
    Otherwise the last line must be an exit status marker with a shell status
    (`_shell_status`), else ``unexpected_output``. A nonzero status is
    ``exit_status``, whatever the lines before it (the service's message,
    empty lines included); status 0 after other lines, empty ones included,
    is ``unexpected_output``.
    """
    if rest or not lines:
        return _failure(where, "no_exit_status", "\n".join([*lines, rest]))
    *others, last = lines
    status = _shell_status(last)
    if status is None:
        return _failure(where, "unexpected_output", "\n".join(lines))
    if status:
        return _failure(where, "exit_status", "\n".join(others), status)
    if others:
        return _failure(where, "unexpected_output", "\n".join(others))
    return None


class _VibrateMixin(_StateSetState):
    """Making the device vibrate once."""

    # How the command this mixin sends starts (see `adbwire.pin._PinMixin`):
    # the vibrate script.
    _CHANGING_PREFIXES = (_SCRIPT_START,)

    def vibrate(self, ms: int = DEFAULT_VIBRATE_MS) -> VibrateResult:
        """Make the device vibrate once for `ms` ms; return what was sent.

        `ms` is an int from 1 to `MAX_VIBRATE_MS` (5000); a bool is not
        accepted. One shell request is sent, exactly once, never retried or
        resent, not even after a connection error (that error propagates
        unchanged). In it the device reads its own API level (``getprop
        ro.build.version.sdk``) and runs at most one vibrate command chosen by
        that level, followed by ``echo uiprobe-exit:$?``:

        - API 26 to 30: ``cmd vibrator vibrate MS com.android.shell`` (the
          service uses this argument as the package name of its app-op
          check, so it is the shell's own package); API 26 to 28 accept at
          most 200 ms, and for a longer `ms` it runs no command there
        - API 31 and 32: ``cmd vibrator_manager synced -d uiprobe oneshot MS``
        - API 33 to 999: ``cmd vibrator_manager synced -B -d uiprobe
          oneshot MS`` (``-B``: the command does not wait for the vibration
          to end)

        Below API 26 it runs no vibrate command. Nor does it when the level
        cannot be read: ``getprop`` did not exit with 0, its output does not
        end in a line feed, or what comes before that one line feed is not 0
        to 999 in canonical form (no leading zero; nothing around it, a second
        line feed included). That value is the property's text as the shell
        reads it: command substitution drops NUL bytes. Reading the level and
        vibrating in one request means the level that chose the form is the
        level of the device that runs it, whichever device is behind the
        serial at that moment; a level read earlier by `api_level` is not used.
        On a pinned `Device` the request is held to the rule of an input: it
        goes out only on the proven transport.

        The result holds the level the device reported and the vibrate command
        that ran. From API 31 ``uiprobe`` is the description the device
        records. ``-f`` is never sent: uiprobe never requests force, and the
        device's settings and policy (silent mode, Do Not Disturb, vibration
        intensity) can suppress the vibration, so a return does not prove that
        the device vibrated; an emulator has no physical vibrator. On API 31
        to 33, and API 34 before QPR2, the device's vibrator service often
        ignores the request because the shell counts as a background process;
        on API 35 and later, and API 34 from QPR2, it accepts it. Success needs a reply
        of exactly two complete lines, each ending in a line feed (or CR and
        line feed): the script's API line, then ``uiprobe-exit:0``. A reply
        cut before its last line feed, or with an empty line, is a failure.
        ``exit_status`` needs a last line ``uiprobe-exit:N`` with N from 1 to
        255 in canonical digits. The reply is read in full, up to the 64 MiB
        that adb's transport accepts (a longer one raises `AdbError` there),
        and its length is checked before it is split into lines: a reply over
        65536 characters is ``unexpected_output``, with only its start in
        ``output``.

        Raises:
            TypeError: `ms` is not an int.
            ValueError: `ms` is outside 1 to 5000.
            InputFailedError: The vibration was not reported as sent.
                ``details`` hold ``command`` (``"vibrate"``), ``duration_ms``
                and ``reason``. No vibrate command ran: ``api_level_unknown``
                (the level could not be read, see above) or
                ``unsupported_api_level`` (below API 26, with ``api_level``),
                or ``duration_over_limit`` (API 26 to 28 and `ms` over 200,
                with ``api_level`` and ``max_duration_ms``, 200).
                Otherwise, with ``api_level`` only when the reply starts with
                the line of a level from 26 to 999 at which the request runs a
                vibrate command:
                ``no_exit_status``, ``exit_status`` (with ``exit_status``) or
                ``unexpected_output``, and ``output`` when the device printed
                text that is not blank; the device may have vibrated then.
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone, or (pinned) it has to be
                proven again first; nothing was sent then.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.

        The first two are raised before the adb server is contacted.
        """
        duration = _check_vibrate_ms(ms)
        output = self._shell_text(
            _vibrate_script(duration), timeout=duration / 1000 + _VIBRATE_SLACK
        )
        where: dict[str, object] = {"command": "vibrate", "duration_ms": duration}
        if len(output) > _REPLY_LIMIT:
            excerpt = output[: 2 * _OUTPUT_LIMIT]
            raise self._doubt(_failure(where, "unexpected_output", excerpt))
        lines, rest = _reply(output)
        if lines == [_UNKNOWN_LINE] and not rest:
            msg = (
                "the device's API level could not be read as a number;"
                " no vibration command ran"
            )
            details = {**where, "reason": "api_level_unknown"}
            raise InputFailedError(msg, details=details)
        found = _API_LINE.fullmatch(lines[0]) if lines else None
        if found is None:
            raise self._doubt(_unexpected(where, lines, rest))
        level = int(found[1])
        if level < MIN_VIBRATE_API:
            if lines[1:] != [_UNSUPPORTED_LINE] or rest:
                raise self._doubt(_unexpected(where, lines, rest))
            msg = (
                f"vibrate needs Android API {MIN_VIBRATE_API} or later and this"
                f" device has API {level}; no vibration command ran"
            )
            details = {**where, "reason": "unsupported_api_level", "api_level": level}
            raise InputFailedError(msg, details=details)
        if level <= _CAPPED_API and duration > _CAPPED_MAX_MS:
            if lines[1:] != [_OVER_LIMIT_LINE] or rest:
                raise self._doubt(_unexpected(where, lines, rest))
            msg = (
                f"Android API {level} accepts at most {_CAPPED_MAX_MS} ms for a"
                f" shell vibration and {duration} ms was asked; no vibration"
                " command ran"
            )
            details = {
                **where,
                "reason": "duration_over_limit",
                "api_level": level,
                "max_duration_ms": _CAPPED_MAX_MS,
            }
            raise InputFailedError(msg, details=details)
        failure = _vibrated(
            {"duration_ms": duration, "api_level": level}, lines[1:], rest
        )
        if failure is not None:
            raise self._doubt(failure)
        return VibrateResult(level, _vibrate_command(level, duration))
