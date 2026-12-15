"""The ``uiprobe`` command line: devices, dump, find, screenshot and diagnose.

Results go to stdout; progress and warnings go to stderr. With ``--json``
every failure is one ``uiprobe.error/1`` object on stdout. Exit codes: 0 ok,
1 unexpected, 2 usage, 3 adb server, 4 device not chosen, 5 device unusable,
130 interrupted, 10-19 specific to the tools (`uiprobe._clishared.EXIT_CODES`).
A closed output pipe, on the success path or while an error is being
reported, ends with status 1 and nothing more is written to the closed stream.

The commands that moved to the other programs (`MOVED`) are refused with one
line that names the new command, ``uiprobe: error: "uiprobe tap" moved to
"uidrive tap"``, and exit code 2. Only the command word is read: no argument
is parsed or shown, and nothing is contacted.

JSON is written with terminal and bidirectional control characters escaped as
``\\uXXXX``; other text stays readable.
"""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from collections.abc import Callable, Sequence  # noqa: TC003
from typing import Final

from uiprobe._clishared import (
    INTERRUPTED,
    USAGE_ERROR,
    _command_index,
    _fail,
    _printable,
    _Program,
)
from uiprobe._clishared import _main as _main_program
from uiprobe._clishared import _run as _run_program
from uiprobe.cli.commands import _cmd_devices, _cmd_dump, _cmd_find, _cmd_screenshot
from uiprobe.cli.diagnose import _DIAGNOSE_USAGE_MESSAGE, _cmd_diagnose
from uiprobe.cli.name import PROGRAM
from uiprobe.cli.parser import _build_parser
from uiprobe.pngfile import PngInterruptedError

__all__ = ["main", "run"]

_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "devices": _cmd_devices,
    "dump": _cmd_dump,
    "find": _cmd_find,
    "screenshot": _cmd_screenshot,
    "diagnose": _cmd_diagnose,
}

# The commands that moved, with the program that has them now. The pointer is
# kept until the first release.
MOVED: Final[dict[str, str]] = {
    "tap": "uidrive",
    "swipe": "uidrive",
    "key": "uidrive",
    "type": "uidrive",
    "launch": "stateset",
    "vibrate": "stateset",
    "crawl": "uicrawl",
    "init": "uicrawl",
    "tree": "uicrawl",
}


def _moved(argv: Sequence[str], *, as_json: bool) -> int | None:
    """Refuse a command that moved to another program; None for any other.

    Only the command word is read, where argparse would find it (after the
    options before the command and their values): the arguments are neither
    parsed nor shown, since those of ``type`` can hold the text to type.
    """
    where = _command_index(argv)
    word = None if where is None else argv[where]
    program = None if word is None else MOVED.get(word)
    if program is None:
        return None
    moved_to = f"{program} {word}"
    message = f'"uiprobe {word}" moved to "{moved_to}"'
    return _fail(
        USAGE_ERROR,
        message,
        as_json=as_json,
        program=PROGRAM,
        details={"moved_to": moved_to},
    )


def _diagnose_words(argv: Sequence[str]) -> str | None:
    """The arguments are not shown whenever they hold the word ``diagnose``,
    whose arguments can name the device.

    Any argv naming diagnose counts: an unknown option before it (--ser
    SERIAL) can make argparse take its value for the command and quote it.
    """
    return _DIAGNOSE_USAGE_MESSAGE if "diagnose" in argv else None


def _interrupt_failure(exc: KeyboardInterrupt, *, as_json: bool) -> int:
    """Report Ctrl+C, naming a screenshot file that was created and may be
    incomplete."""
    if isinstance(exc, PngInterruptedError):
        shown = _printable(exc.path)
        msg = f"interrupted; {shown} was created and may be incomplete"
        details: dict[str, object] = {"path": exc.path, "created": True}
        return _fail(
            INTERRUPTED, msg, as_json=as_json, program=PROGRAM, details=details
        )
    return _fail(INTERRUPTED, "interrupted", as_json=as_json, program=PROGRAM)


def _program() -> _Program:
    """Return the `uiprobe` program."""
    return _Program(
        PROGRAM,
        _build_parser,
        _HANDLERS,
        hidden_words=_diagnose_words,
        interrupted=_interrupt_failure,
        before=_moved,
    )


def run(argv: Sequence[str]) -> int:
    """Run the command line `argv` (without the program name); return the exit code."""
    return _run_program(argv, _program())


def main() -> None:
    """Console-script entry point."""
    _main_program(_program())
