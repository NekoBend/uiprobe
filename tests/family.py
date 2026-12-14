"""Run a command line of the family in a test: the program that has the command.

`run(argv)` finds the command word as every program does (after the options
before it) and runs `argv` with the program that offers that command:
``uidrive`` for tap, swipe, key and type, ``stateset`` for launch and
vibrate, ``uicrawl`` for crawl, init and tree, and ``uiprobe`` for the rest
(and when there is no command). It is for tests that run commands of several
programs in a row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import stateset.cli
import uicrawl.cli
import uidrive.cli
import uiprobe.cli
from uiprobe._clishared import _command_index

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PROGRAMS: dict[str, Callable[[Sequence[str]], int]] = {
    **dict.fromkeys(("tap", "swipe", "key", "type"), uidrive.cli.run),
    **dict.fromkeys(("launch", "vibrate"), stateset.cli.run),
    **dict.fromkeys(("crawl", "init", "tree"), uicrawl.cli.run),
}
NAMES: dict[str, str] = {
    **dict.fromkeys(("tap", "swipe", "key", "type"), "uidrive"),
    **dict.fromkeys(("launch", "vibrate"), "stateset"),
    **dict.fromkeys(("crawl", "init", "tree"), "uicrawl"),
}


def program_of(argv: Sequence[str]) -> str:
    """Return the name of the program that has the command of `argv`."""
    where = _command_index(argv)
    return "uiprobe" if where is None else NAMES.get(argv[where], "uiprobe")


def run(argv: Sequence[str]) -> int:
    """Run `argv` with the program that has its command; return the exit code."""
    where = _command_index(argv)
    word = None if where is None else argv[where]
    return PROGRAMS.get(word or "", uiprobe.cli.run)(argv)
