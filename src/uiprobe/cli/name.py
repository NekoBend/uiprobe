"""The name of the ``uiprobe`` program, apart from its parser.

It starts the program's usage, error and warning lines. It is a module of its
own so that ``uiprobe diagnose`` can name the program without importing the
parser of the other commands.
"""

from __future__ import annotations

from typing import Final

PROGRAM: Final = "uiprobe"
