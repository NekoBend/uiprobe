"""The ``stateset`` command line: launch and vibrate.

Results go to stdout; progress and warnings go to stderr, each line starting
with ``stateset:``. With ``--json`` every failure is one ``uiprobe.error/1``
object on stdout. The exit codes are those of every program of uiprobe
(`uiprobe._clishared.EXIT_CODES`).
"""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from collections.abc import Callable, Sequence  # noqa: TC003

from stateset.cli.commands import _cmd_launch, _cmd_vibrate
from stateset.cli.parser import PROGRAM, _build_parser
from uiprobe._clishared import _main as _main_program
from uiprobe._clishared import _Program
from uiprobe._clishared import _run as _run_program

__all__ = ["main", "run"]

_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "launch": _cmd_launch,
    "vibrate": _cmd_vibrate,
}


def _program() -> _Program:
    """Return the `stateset` program."""
    return _Program(PROGRAM, _build_parser, _HANDLERS)


def run(argv: Sequence[str]) -> int:
    """Run the command line `argv` (without the program name); return the exit code."""
    return _run_program(argv, _program())


def main() -> None:
    """Console-script entry point of ``stateset``."""
    _main_program(_program())
