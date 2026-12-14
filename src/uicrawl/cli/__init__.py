"""The ``uicrawl`` command line: crawl, init and tree.

Results go to stdout; progress and warnings go to stderr, each line starting
with ``uicrawl:``. With ``--json`` every failure is one ``uiprobe.error/1``
object on stdout. The exit codes are those of every program of uiprobe
(`uiprobe._clishared.EXIT_CODES`).
"""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from collections.abc import Callable, Sequence  # noqa: TC003

from uicrawl.cli.commands import _cmd_init
from uicrawl.cli.crawl_press import _cmd_crawl
from uicrawl.cli.parser import PROGRAM, _build_parser
from uicrawl.cli.tree import _cmd_tree
from uicrawl.htmlfile import HtmlInterruptedError
from uicrawl.settings import InterruptedFileError
from uiprobe._clishared import INTERRUPTED, _fail, _printable, _Program
from uiprobe._clishared import _main as _main_program
from uiprobe._clishared import _run as _run_program
from uiprobe.pngfile import PngInterruptedError

__all__ = ["main", "run"]

_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "crawl": _cmd_crawl,
    "init": _cmd_init,
    "tree": _cmd_tree,
}


def _interrupt_failure(exc: KeyboardInterrupt, *, as_json: bool) -> int:
    """Report Ctrl+C, naming a file that was created and may be incomplete."""
    if isinstance(exc, InterruptedFileError):
        msg = (
            f"interrupted; {_printable(exc.path)} was created and may be"
            " incomplete, so delete it before running uicrawl init again"
        )
        return _fail(INTERRUPTED, msg, as_json=as_json, program=PROGRAM)
    if isinstance(exc, PngInterruptedError | HtmlInterruptedError):
        shown = _printable(exc.path)
        msg = f"interrupted; {shown} was created and may be incomplete"
        details: dict[str, object] = {"path": exc.path, "created": True}
        return _fail(
            INTERRUPTED, msg, as_json=as_json, program=PROGRAM, details=details
        )
    return _fail(INTERRUPTED, "interrupted", as_json=as_json, program=PROGRAM)


def _program() -> _Program:
    """Return the `uicrawl` program."""
    return _Program(PROGRAM, _build_parser, _HANDLERS, interrupted=_interrupt_failure)


def run(argv: Sequence[str]) -> int:
    """Run the command line `argv` (without the program name); return the exit code."""
    return _run_program(argv, _program())


def main() -> None:
    """Console-script entry point of ``uicrawl``."""
    _main_program(_program())
