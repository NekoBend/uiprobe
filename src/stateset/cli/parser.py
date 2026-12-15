"""The parsers of the ``stateset`` commands."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import stateset
from stateset.vibrate import DEFAULT_VIBRATE_MS, MAX_VIBRATE_MS
from uiprobe._clishared import _add_common_options, _new_parser, _Parser, _UsageError

if TYPE_CHECKING:
    from collections.abc import Callable


# The name of the program: the start of its usage, error and warning lines.
PROGRAM: Final = "stateset"


def _add_launch_parser(add_parser: Callable[..., _Parser]) -> None:
    launch = add_parser(
        "launch",
        allow_abbrev=False,
        help="start an app and wait until it is in front",
        description=(
            "Start the app PACKAGE through its launcher activity (read with"
            " cmd package resolve-activity, started with am start -W --user"
            " current) and wait until it is the foreground app. With --restart"
            " the app is stopped first (am force-stop --user current), so it"
            " starts a fresh task; state it has not saved is lost. It starts"
            " the app on whatever device is selected. Exit 15 (launch_failed)"
            " when the launcher activity cannot be read (nothing is started"
            " then), the stop of --restart fails, am start does not report"
            " success, or the app is not in front within the timeout."
        ),
    )
    _add_common_options(launch, in_command=True)
    launch.add_argument("package", metavar="PACKAGE", help="the app's package name")
    launch.add_argument(
        "--restart",
        action="store_true",
        help="stop the app first, so it starts a fresh task",
    )
    launch.add_argument(
        "--timeout",
        metavar="SECONDS",
        help=(
            "how long the start may stay silent, then how long to wait for the"
            " app to come to the front (default 10)"
        ),
    )


def _add_vibrate_parser(add_parser: Callable[..., _Parser]) -> None:
    vibrate = add_parser(
        "vibrate",
        allow_abbrev=False,
        help="make the device vibrate once, for example to find it",
        description=(
            "Make the selected device vibrate once, for example to find which"
            " phone it is. This is a device send of its own kind: it is not"
            " input to the screen, and it reaches the device whatever app is in"
            " front. stateset sends one shell request in which the device reads"
            " its API level (getprop ro.build.version.sdk, used only when getprop"
            " exits with 0 and its output ends in a line feed, and then kept as"
            " the text getprop printed, less that one line feed; the shell drops"
            " NUL bytes from it) and runs at most one"
            " vibrate command chosen by it, followed by echo uiprobe-exit:$?:"
            " cmd vibrator vibrate MS com.android.shell on API 26 to 30; cmd"
            " vibrator_manager synced -d uiprobe oneshot MS on API 31 and 32; cmd"
            " vibrator_manager synced -B -d uiprobe oneshot MS on API 33 to 999"
            " (-B: the command does not wait for the vibration to end). Below API"
            " 26, or when the level cannot be read as a number from 0 to 999"
            " written without leading zeros, it runs none (exit 14, input_failed,"
            " reason unsupported_api_level or api_level_unknown); nor does it on"
            " API 26 to 28 for more than 200 ms (reason duration_over_limit)."
            " A reply that does not report success (another exit status, other"
            " output, an empty line, a missing or cut marker line, a reply over"
            " 65536 characters) also exits with 14, and so does a reply cut by"
            " an orderly end of the connection, so exit 14 does not prove that"
            " the device completed the request; a connection error that adb"
            " reports exits with its own code instead, for example 10"
            " (adb_error). After such a reply or such an error the device may"
            " have vibrated. A reply over 64 MiB is refused first by adb's"
            " transport: exit 10 (adb_error). stateset never requests force"
            " (-f); the device's settings and policy, such as silent mode, Do"
            " Not Disturb or the vibration intensity, can suppress the"
            " vibration, so exit 0 does not prove that the device vibrated, and"
            " an emulator has no"
            " physical vibrator. The request is sent once and never resent."
        ),
    )
    _add_common_options(vibrate, in_command=True)
    vibrate.add_argument(
        "--ms",
        metavar="N",
        type=_vibrate_ms,
        help=(
            f"how long to vibrate in ms, 1 to {MAX_VIBRATE_MS}"
            f" (default {DEFAULT_VIBRATE_MS}); every repeated value is checked"
            " and the last one is used. API 26 to 28 accept at most 200 ms, so"
            " there the default is refused and --ms 200 or less must be given"
        ),
    )


def _vibrate_ms(text: str) -> int:
    """Check one ``--ms`` of ``vibrate`` as it is read: a plain decimal integer
    from 1 to 5000 (leading zeros allowed)."""
    digits = text.lstrip("0") if text.isascii() and text.isdigit() else None
    if digits is None or len(digits) > len(str(MAX_VIBRATE_MS)):
        number = 0
    else:
        number = int(digits or "0")
    if not 1 <= number <= MAX_VIBRATE_MS:
        shown = repr(text[:40]) + ("..." if len(text) > 40 else "")
        msg = f"--ms needs an integer from 1 to {MAX_VIBRATE_MS}, not {shown}"
        raise _UsageError(msg)
    return number


def _build_parser() -> _Parser:
    """Return the parser of the `stateset` program: ``launch`` and ``vibrate``."""
    parser = _new_parser(PROGRAM, stateset.__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _add_launch_parser(commands.add_parser)
    _add_vibrate_parser(commands.add_parser)
    return parser
