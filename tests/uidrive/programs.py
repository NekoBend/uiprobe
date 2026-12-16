"""Run a command line in a test: the program that has the command.

`run(argv)` finds the command word as every program does (after the options
before it) and runs `argv` with ``uidrive`` for tap, swipe, key and type, and
with ``uiprobe`` for every other command (and when there is no command). It
is for tests that run commands of both programs in a row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import uidrive.cli
import uiprobe.cli
from uiprobe._clishared import _command_index

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

UIDRIVE_COMMANDS = ("tap", "swipe", "key", "type")
PROGRAMS: dict[str, Callable[[Sequence[str]], int]] = dict.fromkeys(
    UIDRIVE_COMMANDS, uidrive.cli.run
)


def run(argv: Sequence[str]) -> int:
    """Run `argv` with the program that has its command; return the exit code."""
    where = _command_index(argv)
    word = None if where is None else argv[where]
    return PROGRAMS.get(word or "", uiprobe.cli.run)(argv)
