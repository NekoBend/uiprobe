"""The parsers of the ``uicrawl`` commands: crawl, init and tree."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Final

import uicrawl
from uicrawl.guards import UNREADABLE_SCREEN_ACTIONS
from uicrawl.settings import (
    _DEFAULT_ACTIONS,
    _DEFAULT_DEPTH,
    _DEFAULT_MINUTES,
    SETTINGS_FILE,
    _shown,
)
from uiprobe._clishared import _add_common_options, _new_parser, _Parser, _UsageError

if TYPE_CHECKING:
    from collections.abc import Callable


# The name of the program: the start of its usage, error and warning lines.
PROGRAM: Final = "uicrawl"

# The limits of a pressing crawl from the command line: (lowest, highest,
# what). Each value is the option, else the settings file's [limits], else
# _DEFAULT_LIMITS, the values `uicrawl init` writes (see `_press_limits`).
_PRESS_LIMITS: dict[str, tuple[int, int, str]] = {
    "depth": (1, 50, "how deep it taps on one path (does not end the run)"),
    "actions": (1, 10000, "the most sent actions (launch, taps, BACK, restarts)"),
    "minutes": (1, 1440, "the longest run in minutes"),
}


_DEFAULT_LIMITS: Final[dict[str, int]] = {
    "depth": _DEFAULT_DEPTH,
    "actions": _DEFAULT_ACTIONS,
    "minutes": _DEFAULT_MINUTES,
}


_PRESS_SETTLE = 1.0


def _press_only(args: argparse.Namespace) -> list[tuple[str, bool]]:
    """Each option that only a pressing run takes, and whether it was given."""
    return [
        ("--out", args.out is not None),
        ("--depth", args.depth is not None),
        ("--actions", args.actions is not None),
        ("--minutes", args.minutes is not None),
        ("--settle", args.settle is not None),
        ("--screenshots", args.screenshots),
        ("--allow-real-device", args.allow_real_device),
        ("--back-on-other-screens", args.back_on_other_screens),
        ("--no-back-on-other-screens", args.no_back_on_other_screens),
        ("--on-unreadable-screen", args.on_unreadable_screen is not None),
        ("--scroll", args.scroll),
        ("--no-scroll", args.no_scroll),
        ("--notify-device", args.notify_device),
        ("--no-notify-device", args.no_notify_device),
        ("--notify-desktop", args.notify_desktop),
        ("--no-notify-desktop", args.no_notify_desktop),
        ("--no-tap-window-check", args.no_tap_window_check),
        ("--no-restart", args.no_restart),
        ("--no-record-text", args.no_record_text),
        ("--quiet", args.quiet),
    ]


def _build_parser() -> _Parser:
    """Return the parser of the `uicrawl` program: crawl, init and tree."""
    parser = _new_parser(PROGRAM, uicrawl.__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _add_crawl_parser(commands.add_parser)
    _add_init_parser(commands.add_parser)
    _add_tree_parser(commands.add_parser)
    return parser


def _add_init_parser(add_parser: Callable[..., argparse.ArgumentParser]) -> None:
    """The init command: the settings file written with every default."""
    init = add_parser(
        "init",
        allow_abbrev=False,
        help=f"create the settings file {SETTINGS_FILE}",
        description=(
            f"Write the settings file with every default written out, to PATH"
            f" (default ./{SETTINGS_FILE}). An existing file is never"
            " overwritten. The command does not contact the adb server."
        ),
    )
    init.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    init.add_argument(
        "path",
        nargs="?",
        default=SETTINGS_FILE,
        metavar="PATH",
        help=f"where to create the file (default ./{SETTINGS_FILE})",
    )


def _add_tree_parser(add_parser: Callable[..., argparse.ArgumentParser]) -> None:
    """The tree command: a run folder shown as a tree."""
    tree = add_parser(
        "tree",
        allow_abbrev=False,
        help="show a crawl run folder as a tree",
        description=(
            "Show what a crawl saw and pressed, as a tree of screens, from the"
            " files of its run folder. The command reads only that folder: it"
            " contacts no device and no adb server, and writes no file (except"
            " the one given with --html)."
        ),
    )
    tree.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    tree.add_argument(
        "--ids",
        action="store_true",
        help="add the screen id and activity to each screen",
    )
    tree.add_argument(
        "--why",
        action="store_true",
        help="add the reasons a row was not pressed",
    )
    tree.add_argument(
        "--html",
        metavar="OUT.html",
        default=None,
        help=(
            "write the tree as one self-contained HTML file with collapsible"
            " rows (no scripts) instead of printing it; the file must not exist"
            " and its folder must; cannot be combined with --json"
        ),
    )
    tree.add_argument("run_dir", metavar="RUN_DIR", help="the run folder")


def _add_crawl_parser(add_parser: Callable[..., argparse.ArgumentParser]) -> None:
    """The crawl command: the preview, and the pressing run with --press."""
    crawl = add_parser(
        "crawl",
        allow_abbrev=False,
        help="preview what a crawl would press, or crawl for real with --press",
        description=(
            "The preview is the default: crawl judges the screen showing now and"
            " lists what a crawl of PACKAGE would press and what it would skip,"
            " with the reasons. It presses nothing, does not start the app and"
            " writes no file on this computer. --dry-run forces the preview."
            " --press, or press = true in the settings file, runs a pressing"
            " crawl: it starts the app, presses what the rules allow, presses"
            " BACK and restarts the app, and records every step in a new run"
            " folder: --out DIR, or one inside runs_dir of the settings file."
            " It presses only on an emulator unless"
            " --allow-real-device is given, and stops at the settings file's"
            " [limits] unless --depth, --actions or --minutes say otherwise."
            f" The rules come from the settings file (./{SETTINGS_FILE}"
            " or --config PATH); without one the command stops. Create it with"
            " uicrawl init."
        ),
    )
    _add_common_options(crawl, in_command=True)
    crawl.add_argument("package", metavar="PACKAGE", help="the app's package name")
    crawl.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "force the preview (the default): judge the screen showing now,"
            " also when the settings file says press = true; cannot be"
            " combined with --press"
        ),
    )
    crawl.add_argument(
        "--press",
        action="store_true",
        help=(
            "press for real: start the app and press what the rules allow;"
            " needs --out DIR, or runs_dir in the settings file; cannot be"
            " combined with --dry-run"
        ),
    )
    _add_press_options(crawl)
    crawl.add_argument(
        "--deny",
        action="append",
        default=[],
        metavar="WORD",
        help="also never press elements containing WORD (repeatable)",
    )
    crawl.add_argument(
        "--config",
        metavar="PATH",
        help=f"the settings file (default ./{SETTINGS_FILE}; it must exist)",
    )
    crawl.add_argument(
        "--tap-unlabeled",
        action="store_true",
        help="allow pressing elements that have no text, description or hint",
    )


def _add_press_options(crawl: argparse.ArgumentParser) -> None:
    """The options that only a pressing crawl (--press or press = true) takes."""
    crawl.add_argument(
        "--out",
        metavar="DIR",
        help="when pressing: the new run folder to record into (must not exist)",
    )
    for name, (low, high, what) in _PRESS_LIMITS.items():
        crawl.add_argument(
            f"--{name}",
            type=_bounded_int(f"--{name}", low, high),
            metavar="N",
            help=(
                f"when pressing: {what}, {low} to {high} (default: [limits]"
                f" {name} of the settings file; uicrawl init writes"
                f" {_DEFAULT_LIMITS[name]})"
            ),
        )
    crawl.add_argument(
        "--settle",
        type=_settle_seconds,
        metavar="SEC",
        help=f"when pressing: the pause after a tap or BACK (default {_PRESS_SETTLE})",
    )
    crawl.add_argument(
        "--screenshots",
        action="store_true",
        help="when pressing: also save a screenshot of each new screen",
    )
    crawl.add_argument(
        "--allow-real-device",
        action="store_true",
        help="when pressing: also press on a device that is not an emulator",
    )
    crawl.add_argument(
        "--back-on-other-screens",
        action="store_true",
        help=(
            "when pressing: press BACK on a screen of another app for this run,"
            " whatever the settings file says (by default the app is restarted"
            " instead and nothing goes to the other app)"
        ),
    )
    crawl.add_argument(
        "--no-back-on-other-screens",
        action="store_true",
        help=(
            "when pressing: restart the app on a screen of another app for this"
            " run, whatever the settings file says"
        ),
    )
    crawl.add_argument(
        "--on-unreadable-screen",
        choices=UNREADABLE_SCREEN_ACTIONS,
        default=None,
        help=(
            "when pressing: what to do when uiautomator dump fails 3 times in a"
            " row on one screen, for this run, whatever the settings file says:"
            " stop the run (stop, the default) or restart the app once and then"
            " end the run (relaunch)"
        ),
    )
    crawl.add_argument(
        "--scroll",
        action="store_true",
        help=(
            "when pressing: turn a mouse wheel over lists to reach the rows below"
            " the fold for this run, whatever the settings file says (off by"
            " default: an app's own view can react to the wheel, see"
            " docs/safety.md)"
        ),
    )
    crawl.add_argument(
        "--no-scroll",
        action="store_true",
        help=(
            "when pressing: send no mouse wheel input for this run, whatever the"
            " settings file says"
        ),
    )
    crawl.add_argument(
        "--notify-device",
        action="store_true",
        help=(
            "when pressing: make the device vibrate once (500 ms) when the run"
            " stops and needs a person, for this run, whatever the settings file"
            " says (off by default)"
        ),
    )
    crawl.add_argument(
        "--no-notify-device",
        action="store_true",
        help=(
            "when pressing: send no vibration for this run, whatever the"
            " settings file says"
        ),
    )
    crawl.add_argument(
        "--notify-desktop",
        action="store_true",
        help=(
            "when pressing: also show a desktop notification (notify-send,"
            " osascript or PowerShell) when the run stops and needs a person,"
            " for this run, whatever the settings file says (off by default)"
        ),
    )
    crawl.add_argument(
        "--no-notify-desktop",
        action="store_true",
        help=(
            "when pressing: show no desktop notification for this run, whatever"
            " the settings file says"
        ),
    )
    crawl.add_argument(
        "--no-tap-window-check",
        action="store_true",
        help=(
            "when pressing: do not read which window takes a tap at its point (by"
            " default a tap goes out only when a window of the app takes it)"
        ),
    )
    crawl.add_argument(
        "--no-restart",
        action="store_true",
        help=(
            "when pressing: do not force-stop the app first; its launcher"
            " activity is still started, and some apps then go back to their"
            " first screen (by default the app is stopped first with am"
            " force-stop --user current; what it had not saved is lost)"
        ),
    )
    crawl.add_argument(
        "--no-record-text",
        action="store_true",
        help=(
            "when pressing: keep the texts of the screen out of the run folder"
            " (text, content description and hint are written as empty strings;"
            " password fields are always hidden); cannot be combined with"
            " --screenshots"
        ),
    )
    crawl.add_argument(
        "--quiet",
        action="store_true",
        help=(
            "when pressing: print no progress lines on stderr (by default one"
            " line goes out after an action, at most every 5 seconds); the"
            " result is printed as usual"
        ),
    )


def _bounded_int(option: str, low: int, high: int) -> Callable[[str], int]:
    """A converter that checks every occurrence of `option` as it is read.

    A wrong value is a usage error even when the option is given again later
    with a good one (argparse keeps only the last value).
    """

    def convert(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            msg = f"{option} must be a whole number, got {_shown(text)}"
            raise _UsageError(msg) from None
        if not low <= value <= high:
            msg = f"{option} must be from {low} to {high}, got {value}"
            raise _UsageError(msg)
        return value

    return convert


def _settle_seconds(text: str) -> float:
    """Check one ``--settle`` value as it is read (also refuses NaN)."""
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not 0 <= value <= 60:
        msg = f"--settle must be from 0 to 60 seconds, got {_shown(text)}"
        raise _UsageError(msg)
    return value
