"""The ``uidrive`` command line: tap, swipe, key and type.

Results go to stdout; progress and warnings go to stderr, each line starting
with ``uidrive:``. With ``--json`` every failure is one ``uiprobe.error/1``
object on stdout. The exit codes are those of every program of uiprobe
(`uiprobe._clishared.EXIT_CODES`). The words of ``type`` are never shown in a
message, as they can hold the text to type.
"""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from collections.abc import Callable, Sequence  # noqa: TC003

from uidrive.cli.commands import _cmd_key, _cmd_swipe, _cmd_tap, _cmd_type
from uidrive.cli.parser import PROGRAM, _build_parser
from uidrive.clipboard import PasteInterrupted
from uidrive.text import TextNotTypedError
from uiprobe._clishared import (
    INTERRUPTED,
    _command_index,
    _device_option_after_type,
    _fail,
    _Program,
    _UsageError,
)
from uiprobe._clishared import _main as _main_program
from uiprobe._clishared import _run as _run_program

__all__ = ["main", "run"]

_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "tap": _cmd_tap,
    "swipe": _cmd_swipe,
    "key": _cmd_key,
    "type": _cmd_type,
}


# argparse quotes the words it cannot place ("unrecognized arguments: two"),
# and with the type command those words can be part of the text.
_TYPE_USAGE_MESSAGE = (
    "the arguments could not be read (they are not shown, as they can hold the"
    " text to type); give TEXT as one quoted argument, after -- when it starts"
    " with -; for how to use it see uidrive type --help"
)


_DEVICE_OPTION_AFTER_TYPE = (
    "-s, --serial, --adb and --adb-server go before the type command, as in"
    " uidrive -s SERIAL type TEXT; after it they are refused (the value is not"
    " shown, as it can be part of the text to type). Give TEXT as one quoted"
    " argument, after -- when it starts with -"
)


def _type_words(argv: Sequence[str]) -> str | None:
    """The words of the ``type`` command are never shown (see `_parse`).

    A device option after ``type`` is refused at once; for any other argparse
    error the message is `_TYPE_USAGE_MESSAGE`. None when the command is not
    ``type``.
    """
    where = _command_index(argv)
    if where is None or argv[where] != "type":
        return None
    if _device_option_after_type(argv[where + 1 :]):
        raise _UsageError(_DEVICE_OPTION_AFTER_TYPE)
    return _TYPE_USAGE_MESSAGE


def _usage_details(exc: Exception) -> dict[str, object] | None:
    """The ``details`` of a usage error: a text that cannot be typed has some."""
    return exc.details if isinstance(exc, TextNotTypedError) else None


def _interrupt_failure(exc: KeyboardInterrupt, *, as_json: bool) -> int:
    """Report Ctrl+C; a paste that was cut says what it left behind."""
    if isinstance(exc, PasteInterrupted):
        return _fail(
            INTERRUPTED,
            exc.message,
            as_json=as_json,
            program=PROGRAM,
            details=exc.details,
        )
    return _fail(INTERRUPTED, "interrupted", as_json=as_json, program=PROGRAM)


def _program() -> _Program:
    """Return the `uidrive` program."""
    return _Program(
        PROGRAM,
        _build_parser,
        _HANDLERS,
        hidden_words=_type_words,
        usage_details=_usage_details,
        interrupted=_interrupt_failure,
    )


def run(argv: Sequence[str]) -> int:
    """Run the command line `argv` (without the program name); return the exit code."""
    return _run_program(argv, _program())


def main() -> None:
    """Console-script entry point of ``uidrive``."""
    _main_program(_program())
