"""The parsers of the ``uidrive`` commands."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Final

import uidrive
from uidrive.gestures import DEFAULT_PRESS_MS, DEFAULT_SWIPE_MS, MAX_PRESS_MS
from uidrive.settingsfile import SETTINGS_FILE
from uiprobe._clishared import _add_common_options, _new_parser, _Parser

if TYPE_CHECKING:
    from collections.abc import Callable


# The name of the program: the start of its usage, error and warning lines.
PROGRAM: Final = "uidrive"

_MAX_MS = 10000


_NOT_CHECKED = (
    " The command acts on the screen showing now; it does not check which app"
    " is in front."
)


def _add_type_parser(add_parser: Callable[..., _Parser]) -> None:
    type_ = add_parser(
        "type",
        allow_abbrev=False,
        add_help=False,  # only --help: an unquoted text holding -h must not
        # end the run with the help and exit 0 while nothing is typed
        help="type text into the focused field",
        description=(
            "Type TEXT into the field that has focus, in whatever app is in"
            " front. Without --via, only printable ASCII (space to ~) is"
            " typed. A character outside ASCII, a newline, a tab or another"
            " control character, and empty text are usage errors and nothing"
            " is sent; to press Enter use the key command. The text is not"
            " written to the output and typing is not checked afterwards. Give"
            " -s, --adb and"
            " --adb-server before the command (uidrive -s SERIAL type TEXT):"
            " after it they are refused, so that no word of the text is ever"
            " read as one of them. With --via clipboard TEXT can be any text of"
            " 1 to 1000 characters, such as Japanese: the text is put on the"
            " device clipboard by a small helper (pushed to"
            " /data/local/tmp/uiprobe-clip.jar, run with app_process, removed"
            " afterwards), pasted with KEYCODE_PASTE, and"
            " the clipboard is cleared. WHAT WAS ON THE CLIPBOARD IS LOST. Nothing"
            " is sent unless PACKAGE is in front and exactly one element has"
            " focus and is an EditText that is not a password field (exit 12)."
            " Without --package the app in front is read once, before anything"
            " is sent, and used as PACKAGE; when it cannot be told, or is"
            " com.android.systemui, no helper, clipboard text or input is sent"
            " (exit 12). After the paste the field is"
            " read again, and exit 14 means it does"
            " not show the text (reason text_cut, text_differs or not_verified)."
            " TEXT is in this computer's process list and shell history; with"
            " --text-stdin it is read from standard input instead. Android 12 and"
            " later shows a notice that the app pasted from the clipboard."
        ),
    )
    type_.add_argument("--help", action="help", help="show this help message and exit")
    # Only the options that take no value; the device options go before type.
    type_.add_argument(
        "--no-start-server",
        dest="start_server",
        action="store_false",
        default=argparse.SUPPRESS,
        help="never start the adb server",
    )
    type_.add_argument(
        "--json", action="store_true", default=argparse.SUPPRESS, help="print JSON"
    )
    type_.add_argument(
        "--via",
        choices=["clipboard"],
        default=None,
        help=(
            "paste the text through the device clipboard instead of typing it"
            " (non-ASCII text; the clipboard is overwritten and then cleared)"
        ),
    )
    type_.add_argument(
        "--package",
        metavar="PACKAGE",
        default=None,
        help=(
            "with --via clipboard: the app that must be in front (default: the"
            " app in front, read before anything is sent)"
        ),
    )
    type_.add_argument(
        "--text-stdin",
        action="store_true",
        help=(
            "with --via clipboard: read the text from standard input (UTF-8, one"
            " final newline dropped) instead of the TEXT argument, so it is not"
            " in this computer's process list or shell history"
        ),
    )
    type_.add_argument(
        "text", metavar="TEXT", nargs="?", default=None, help="the text to type"
    )


def _add_tap_parser(add_parser: Callable[..., _Parser]) -> None:
    tap = add_parser(
        "tap",
        allow_abbrev=False,
        help="tap or long-press an element or a point",
        description=(
            "Tap (or, with --long, press for 800 ms) the element chosen by"
            " --text, --id and --desc, or the point given with --xy. A tap holds"
            f" still for {DEFAULT_PRESS_MS} ms by default (visible in the Pointer"
            " location developer option on a Galaxy S25 Ultra at 60 Hz);"
            " --press-ms changes the hold"
            f" (0 sends a plain input tap; the cap of {MAX_PRESS_MS} ms stays below"
            " Android's usual default long-press time, but an app may use a"
            " shorter threshold). The"
            " command acts on the screen showing now; it does not check which"
            " app is in front. Two or more matches (also a thin one) exit with 13"
            " (multiple_elements). An element is pressed only when at least 8 x 8"
            " pixels of it are on the display and the topmost element at its"
            " press point that has a clickable flag, text, description or hint"
            " is the element itself or one of its descendants. No match on the"
            " display exits with 12 (element_not_found). A sole match under 8 x 8"
            " pixels, a covered element and one with no press target exit with"
            " 12 (element_not_visible: too_small, covered or no_target). In all"
            " these cases nothing is sent. A point given with --xy is pressed as"
            " given."
        ),
    )
    _add_common_options(tap, in_command=True)
    tap.add_argument("--text", help="the element's text (surrounding space ignored)")
    tap.add_argument("--id", dest="resource_id", help="the resource id, full or short")
    tap.add_argument("--desc", help="the element's content description")
    tap.add_argument(
        "--xy",
        nargs=2,
        metavar=("X", "Y"),
        help="press this point instead of an element (0 to 32767)",
    )
    tap.add_argument("--long", action="store_true", help="press for 800 ms")
    tap.add_argument(
        "--press-ms",
        metavar="N",
        action="append",
        help=(
            f"hold a tap still for N ms, 0 to {MAX_PRESS_MS} (default"
            f" {DEFAULT_PRESS_MS}; 0 sends a plain input tap); not with --long; every"
            " repeated value is checked and the last one is used"
        ),
    )


def _add_swipe_parser(add_parser: Callable[..., _Parser]) -> None:
    swipe = add_parser(
        "swipe",
        allow_abbrev=False,
        help="swipe between two points, or scroll the screen or an element",
        description=(
            "Swipe from the point given with --from to the point given with --to,"
            " or scroll in the direction the finger moves (--direction up, down,"
            " left or right) along the middle of the screen or, with --text,"
            " --id and --desc, of one element (inset 20 percent, and 5 percent"
            " away from the display edges). A swipe that does not move is"
            " refused; use tap." + _NOT_CHECKED + " A swipe from a screen edge can"
            " trigger system gestures. The input is sent once and never resent."
        ),
    )
    _add_common_options(swipe, in_command=True)
    swipe.add_argument(
        "--from",
        dest="from_xy",
        nargs=2,
        metavar=("X", "Y"),
        help="start point (0 to 32767); needs --to",
    )
    swipe.add_argument(
        "--to",
        dest="to_xy",
        nargs=2,
        metavar=("X", "Y"),
        help="end point (0 to 32767); needs --from",
    )
    swipe.add_argument(
        "--direction",
        help="scroll the way the finger moves: up, down, left or right",
    )
    swipe.add_argument("--text", help="scroll inside the element with this text")
    swipe.add_argument(
        "--id", dest="resource_id", help="scroll inside this resource id"
    )
    swipe.add_argument("--desc", help="scroll inside the element with this description")
    swipe.add_argument(
        "--ms",
        help=f"duration in ms, 1 to {_MAX_MS} (default {DEFAULT_SWIPE_MS})",
    )


def _add_key_parser(add_parser: Callable[..., _Parser]) -> None:
    key = add_parser(
        "key",
        allow_abbrev=False,
        help="press a key such as back or home",
        description=(
            "Press one key: an alias (back, home, enter, delete, forward_delete,"
            " tab, escape, menu, search, recents, up, down, left, right, center,"
            " page_up, page_down, space; any case) or a full key code name such"
            " as KEYCODE_F1. Keys that act on the whole device, not on the app in"
            " front (power, calls, sound, brightness, screenshots, assistants,"
            " keys that open other apps, for example KEYCODE_POWER or"
            " KEYCODE_VOLUME_UP), are refused as a usage error; the settings file"
            " can change that list, except for the power, sleep and call keys."
            " Numbers are refused, and so is a KEYCODE_ name"
            " made only of two or more digits (KEYCODE_26), because Android may"
            " read it as a number; KEYCODE_0 to KEYCODE_9 are accepted." + _NOT_CHECKED
        ),
    )
    _add_common_options(key, in_command=True)
    key.add_argument(
        "--config",
        metavar="PATH",
        help=(
            f"the settings file whose [keys] lists decide what is refused"
            f" (default ./{SETTINGS_FILE} when it exists, else the built-in lists)"
        ),
    )
    key.add_argument("name", metavar="NAME", help="an alias or a KEYCODE_ name")


def _build_parser() -> _Parser:
    """Return the parser of the `uidrive` program: tap, swipe, key and type."""
    parser = _new_parser(PROGRAM, uidrive.__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _add_tap_parser(commands.add_parser)
    _add_swipe_parser(commands.add_parser)
    _add_key_parser(commands.add_parser)
    _add_type_parser(commands.add_parser)
    return parser
