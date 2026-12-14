"""The parsers of the ``uiprobe`` commands.

The usage errors, the parser class that raises them, the ``--version`` option,
the device options and the top-level parser are shared by every program and
live in `uiprobe._clishared`.
"""

from __future__ import annotations

import argparse  # noqa: TC003 (a runtime import in the former cli.py)
from typing import TYPE_CHECKING, Final

from uiprobe._clishared import _add_common_options, _new_parser, _Parser

if TYPE_CHECKING:
    from collections.abc import Callable


# The name of the program: the start of its usage, error and warning lines.
PROGRAM: Final = "uiprobe"

# The line under the commands in ``uiprobe --help``.
MOVED_EPILOG: Final = (
    "tap, swipe, key and type moved to uidrive; launch and vibrate moved to"
    " stateset; crawl, init and tree moved to uicrawl."
)


def _build_parser() -> _Parser:
    """Return the parser of the `uiprobe` program: devices, dump, find,
    screenshot and diagnose."""
    parser = _new_parser(PROGRAM, epilog=MOVED_EPILOG)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for name, text in (
        ("devices", "list devices"),
        ("dump", "print the current screen"),
    ):
        command = commands.add_parser(name, allow_abbrev=False, help=text)
        _add_common_options(command, in_command=True)
        if name == "dump":
            command.add_argument(
                "--brief",
                action="store_true",
                help=(
                    "text view only: list just the elements with text, a"
                    " description, a hint, [tap] or [scroll] (not with --json)"
                ),
            )
    find = commands.add_parser(
        "find",
        allow_abbrev=False,
        help="find elements on the current screen",
        description=(
            "List the elements of the current screen that match all of --text,"
            " --id and --desc. Only visible elements count: at least 8 x 8"
            " pixels of the element must be on the display. An element that"
            " another element covers at its press point is listed without a"
            " center, because tap refuses it."
        ),
    )
    _add_common_options(find, in_command=True)
    find.add_argument("--text", help="the element's text (surrounding space ignored)")
    find.add_argument("--id", dest="resource_id", help="the resource id, full or short")
    find.add_argument("--desc", help="the element's content description")
    screenshot = commands.add_parser(
        "screenshot",
        allow_abbrev=False,
        help="save a screenshot as a new PNG file",
        description=(
            "Take a screenshot of the screen showing now and save it as a PNG"
            " file at PATH, which must not exist (an existing file, link or"
            " folder is a usage error and is left as it is). The image is"
            " checked before the file is made; a failed screenshot (exit 16,"
            " screenshot_failed) makes no file. A screen can forbid"
            " screenshots, for example a private browser tab; its structure can"
            " still be dumped. A screenshot can contain personal data."
        ),
    )
    _add_common_options(screenshot, in_command=True)
    screenshot.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="PATH",
        help="the new PNG file to write (required)",
    )
    _add_diagnose_parser(commands.add_parser)
    return parser


def _add_diagnose_parser(add_parser: Callable[..., argparse.ArgumentParser]) -> None:
    """The diagnose command, whose one check so far is tap-window."""
    diagnose = add_parser(
        "diagnose",
        allow_abbrev=False,
        help="tell why a check cannot read a device, without its values",
        description=(
            "Run one of uiprobe's device checks and tell why it cannot read"
            " the device, in a report that holds no device values, so that it"
            " can be shared. CHECK is tap-window."
        ),
    )
    checks = diagnose.add_subparsers(dest="check", required=True, metavar="CHECK")
    tap_window = checks.add_parser(
        "tap-window",
        allow_abbrev=False,
        help="why the window list of a tap cannot be read",
        description=(
            "Read dumpsys input once and run the crawl's tap window check on"
            " it (without a point). Print whether the window list reads or"
            " which rule refused it and at which line, the window lists found"
            " and how many windows were read, and for the lines around the"
            " failure their kind and length. No text of the device's"
            " output is printed: no serial, app or window names, coordinates,"
            " accounts or network values (unless --show-device-text). Nothing"
            " is sent to the device but that one read, and with --package the"
            " read of the app's uid (dumpsys package PKG) before it."
        ),
    )
    _add_common_options(tap_window, in_command=True)
    tap_window.add_argument(
        "--package",
        metavar="PKG",
        help=(
            "test the samsungFlags=0x1 windows as a crawl of PKG does: read"
            " PKG's uid first (dumpsys package PKG) and accept that value on"
            " PKG's own windows (the crawl's owner uid and title test); PKG is"
            " not printed"
        ),
    )
    tap_window.add_argument(
        "--show-device-text",
        action="store_true",
        help=(
            "also print the shapes of the lines: field names, values and flags"
            " from the device, where window names and app text can appear"
        ),
    )
