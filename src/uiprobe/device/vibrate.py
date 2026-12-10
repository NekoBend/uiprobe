"""`_VibrateMixin`: one vibration of the device, sent through ``cmd``.

Measured on emulators at API 24, 26, 28, 30, 31, 33, 35, 36 and 37 (the help
text of ``cmd vibrator`` and ``cmd vibrator_manager`` on each):

- API 24: ``cmd vibrator`` prints ``No shell command implementation.`` with
  exit status 0, and there is no ``vibrator_manager`` service. No shell
  command vibrates, so uiprobe refuses before anything is sent.
- API 26 to 30: ``cmd vibrator vibrate duration [description]``. API 30 adds
  the common option ``-f`` (ignore Do Not Disturb), which uiprobe never sends.
- API 31 and later: the ``vibrator`` service is gone (``cmd: Can't find
  service: vibrator``, exit status 20) and ``cmd vibrator_manager synced
  [options] <effect>...`` with the effect ``oneshot <duration>`` takes its
  place, with the common options ``-f`` and ``-d <description>``.
- API 33 and later: the common option ``-B`` runs the vibration in the
  background; without it the command waits until the vibration has ended.

Whether a device really vibrates is not seen by uiprobe: an emulator has no
physical vibrator, and silent mode, Do Not Disturb and the vibration settings
can each suppress it while the command still reports success.
"""

from __future__ import annotations

from typing import Final

from uiprobe.adb import ascii_int, quote_args
from uiprobe.device.failure import _EXIT_SUFFIX, _input_failure
from uiprobe.device.state import _DeviceState
from uiprobe.errors import InputFailedError

DEFAULT_VIBRATE_MS: Final = 500


MAX_VIBRATE_MS: Final = 5000


# The lowest API level that has a shell command which vibrates.
MIN_VIBRATE_API: Final = 26


# From this API level ``cmd vibrator_manager`` replaces ``cmd vibrator``.
_VIBRATOR_MANAGER_API: Final = 31


# From this API level ``-B`` (do not wait for the vibration to end) exists.
_BACKGROUND_API: Final = 33


# The description the device records with the vibration.
_DESCRIPTION: Final = "uiprobe"


# Seconds added to the vibration's own length for the shell call's read
# timeout (the command may wait for the vibration to end).
_VIBRATE_SLACK: Final = 10.0


_VIBRATE_MESSAGES: Final = {
    "no_exit_status": (
        "the device did not report an exit status for the vibrate command"
    ),
    "exit_status": "the vibrate command failed on the device with exit status {status}",
    "unexpected_output": (
        "the vibrate command printed a line other than the exit status marker"
    ),
}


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
    """Return the shell command that vibrates for `ms` ms at `api_level`.

    The command is without the exit status marker. It never has ``-f``, so
    the device's silent mode, Do Not Disturb and vibration settings apply.

    Raises:
        TypeError: `api_level` or `ms` is not an int (a bool is not one).
        ValueError: `api_level` is below `MIN_VIBRATE_API`, or `ms` is
            outside 1 to `MAX_VIBRATE_MS`.
    """
    if type(api_level) is not int:
        msg = f"api_level must be an int, not {type(api_level).__name__}"
        raise TypeError(msg)
    duration = str(_check_vibrate_ms(ms))
    if api_level < MIN_VIBRATE_API:
        msg = f"no shell command vibrates below API {MIN_VIBRATE_API}"
        raise ValueError(msg)
    if api_level < _VIBRATOR_MANAGER_API:
        return quote_args("cmd", "vibrator", "vibrate", duration, _DESCRIPTION)
    background = ("-B",) if api_level >= _BACKGROUND_API else ()
    words = ("cmd", "vibrator_manager", "synced", *background, "-d", _DESCRIPTION)
    return quote_args(*words, "oneshot", duration)


class _VibrateMixin(_DeviceState):
    """Making the device vibrate once."""

    def _strict_api_level(self) -> int | None:
        """Return the API level; unlike `api_level`, a failed read raises."""
        if not self._api_level_known:
            text = self._shell_text("getprop ro.build.version.sdk").strip()
            self._api_level = ascii_int(text)
            self._api_level_known = True
        return self._api_level

    def vibrate(self, ms: int = DEFAULT_VIBRATE_MS) -> str:
        """Make the device vibrate once for `ms` ms; return the command sent.

        `ms` is an int from 1 to `MAX_VIBRATE_MS` (5000); a bool is not
        accepted. The API level is read first (``getprop
        ro.build.version.sdk``; a value read earlier by this object is used
        again), and it decides the one command that is sent:

        - API 26 to 30: ``cmd vibrator vibrate MS uiprobe``
        - API 31 and 32: ``cmd vibrator_manager synced -d uiprobe oneshot MS``
        - API 33 and later: ``cmd vibrator_manager synced -B -d uiprobe
          oneshot MS`` (``-B``: the command does not wait for the vibration
          to end)

        Each is followed by ``echo uiprobe-exit:$?`` and sent exactly once,
        never retried or resent, not even after a connection error (that
        error propagates unchanged). The returned value is the command
        without that marker. ``uiprobe`` is the description the device
        records with the vibration. ``-f`` is never sent, so the device's
        silent mode, Do Not Disturb and vibration settings are respected.

        A return does not prove that the device vibrated: the command reports
        success also when a setting suppressed the vibration, and an emulator
        has no physical vibrator. Success needs the marker line
        ``uiprobe-exit:0`` as the last line and no other line that is not
        empty.

        Raises:
            TypeError: `ms` is not an int.
            ValueError: `ms` is outside 1 to 5000.
            InputFailedError: Nothing vibrated as far as uiprobe can tell.
                ``details`` hold ``command`` (``"vibrate"``), ``duration_ms``
                and ``reason``. Before anything is sent: ``api_level_unknown``
                (the API level could not be read as a number) or
                ``unsupported_api_level`` (below API 26, with ``api_level``).
                After the send, with ``api_level``: ``no_exit_status``,
                ``exit_status`` (with ``exit_status``) or ``unexpected_output``,
                and ``output`` when the device printed other text; the device
                may still have vibrated.
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.

        The first two are raised before the adb server is contacted.
        """
        duration = _check_vibrate_ms(ms)
        level = self._strict_api_level()
        where: dict[str, object] = {"command": "vibrate", "duration_ms": duration}
        if level is None:
            msg = "the device's API level could not be read; nothing was sent"
            raise InputFailedError(
                msg, details={**where, "reason": "api_level_unknown"}
            )
        if level < MIN_VIBRATE_API:
            msg = (
                f"vibrate needs Android API {MIN_VIBRATE_API} or later and this"
                f" device has API {level}; nothing was sent"
            )
            details = {**where, "reason": "unsupported_api_level", "api_level": level}
            raise InputFailedError(msg, details=details)
        command = _vibrate_command(level, duration)
        output = self._shell_text(
            command + _EXIT_SUFFIX, timeout=duration / 1000 + _VIBRATE_SLACK
        )
        failure = _input_failure(
            "vibrate",
            {"duration_ms": duration, "api_level": level},
            output,
            _VIBRATE_MESSAGES,
        )
        if failure is not None:
            raise self._doubt(failure)
        return command
