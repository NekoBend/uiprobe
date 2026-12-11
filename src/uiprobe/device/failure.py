"""Reading the failure of an `input` or `am` command from its output."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from uiprobe.errors import InputFailedError

if TYPE_CHECKING:
    from collections.abc import Mapping


# Input commands. The device-side exit status is read through a marker, because
# the adb ``shell:`` service does not return it. Measured on API 24-36: the
# status is 0 even for a nonexistent ``input`` subcommand, so 0 does not prove
# success by itself; failure also prints usage text or an exception.
EXIT_MARKER: Final = "uiprobe-exit:"


_EXIT_SUFFIX: Final = f"; echo {EXIT_MARKER}$?"


_OUTPUT_LIMIT: Final = 200


_EXIT_VALUE: Final = re.compile(r"0|[1-9][0-9]{0,9}")


# The highest status an input command's marker line can report: the shell
# reports 0 to 255. A higher number is not read as a status.
_MAX_INPUT_STATUS: Final = 255


# The longest last line, CR included, that can hold a marker with a status.
_MARKER_LINE_MAX: Final = len(f"{EXIT_MARKER}{_MAX_INPUT_STATUS}\r")


# A character that makes its line not empty: one that is not CR or LF, or a CR
# that no LF follows (a line is empty when it is nothing, or one CR, before
# its LF).
_NOT_EMPTY: Final = re.compile(r"[^\r\n]|\r(?!\n)")


_NOT_SPACE: Final = re.compile(r"\S")


# How much of the end of a reply is read at a time to find its last character
# that is not CR or LF.
_TAIL_CHUNK: Final = 1024


def _escaped(text: str, limit: int = 200) -> str:
    """Return `text` cut to `limit` characters and escaped to printable ASCII."""
    return ascii(text[:limit])[1:-1]


def _lines(text: str) -> list[str]:
    """Split shell output at line feeds only, dropping one CR at each line end."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def _escaped_line(text: str) -> str:
    """Return the first line of `text` that is not blank, cut and escaped.

    Spaces and tabs around it are removed; a line made only of them is blank.
    """
    lines = (line.strip(" \t") for line in _lines(text))
    return _escaped(next((line for line in lines if line), ""))


def _input_status(line: str) -> int | None:
    """The status of an exit status marker line, None if it is not one."""
    if not line.startswith(EXIT_MARKER):
        return None
    value = line[len(EXIT_MARKER) :]
    if _EXIT_VALUE.fullmatch(value) is None or int(value) > _MAX_INPUT_STATUS:
        return None
    return int(value)


def _empty_tail(text: str) -> int:
    """Where the empty lines at the end of `text` start, ``len(text)`` if none.

    They are the LF after the last line that is not empty and every line
    after it, each empty (nothing, or one CR). The end is read in bounded
    parts, so a long run of empty lines costs no copy of the text.
    """
    run = len(text)
    while run:
        part = text[max(0, run - _TAIL_CHUNK) : run]
        kept = len(part.rstrip("\r\n"))
        run -= len(part) - kept
        if kept:
            break
    # In the CR and LF run, the empty lines start at an LF after the last two
    # CRs in a row (the first of those is part of a line that is not empty).
    double = text.rfind("\r\r", run)
    tail = text.find("\n", run if double < 0 else double + 1)
    return len(text) if tail < 0 else tail


def _shown_output(text: str, end: int) -> str:
    """The ``output`` detail for ``text[:end]``, built from a bounded part.

    It is the text's lines (one CR removed from each line end, empty lines
    left out) joined with line feeds, stripped, cut to `_OUTPUT_LIMIT`
    characters and stripped again on the right. The text is never split into
    a list: what comes before its first character that is not white space
    is skipped, runs of empty lines are skipped by a search, and reading
    stops once the cut is full.
    """
    found = _NOT_SPACE.search(text, 0, end)
    if found is None:
        return ""
    shown: list[str] = []
    size = 0
    start = found.start()
    while True:
        line_end = text.find("\n", start, end)
        stop = end if line_end < 0 else line_end
        piece = text[start : min(stop, start + _OUTPUT_LIMIT - size)]
        if start + len(piece) == stop:
            piece = piece.removesuffix("\r")
        shown.append(piece)
        size += len(piece)
        if size >= _OUTPUT_LIMIT or line_end < 0:
            break
        found = _NOT_EMPTY.search(text, line_end + 1, end)
        if found is None:
            break
        shown.append("\n")
        size += 1
        start = text.rfind("\n", line_end, found.start()) + 1
    return "".join(shown)[:_OUTPUT_LIMIT].rstrip()


def _input_failure(
    command: str, where: Mapping[str, object], text: str
) -> InputFailedError | None:
    """Judge the output of an input command; None means the device reported 0.

    `where` names what was sent (``point``, or ``from``, ``to`` and
    ``duration_ms``, or ``key``) and goes into the details after ``command``.

    The command prints nothing when it works, and ``echo`` prints the marker
    line, so success needs the line ``uiprobe-exit:0`` with its line feed (one
    CR before it is removed) as the last line that is not empty, and no other
    line that is not empty; empty lines (nothing, or one CR) are ignored. A
    status must be 0 to 255 in canonical digits, and the marker line must end
    in a line feed (text after the last line feed is a cut reply), or the
    reason is ``no_exit_status``. A nonzero status is ``exit_status``; status
    0 after another line that is not empty is ``unexpected_output``.

    Only the end of the output is read to judge it, and ``output`` is built
    from at most its first `_OUTPUT_LIMIT` characters that are shown, so a
    long reply costs no list with an entry per line.
    """
    details: dict[str, object] = {"command": command, **where}
    tail = _empty_tail(text)
    line_start = text.rfind("\n", 0, tail) + 1
    status = None
    if tail < len(text) and tail - line_start <= _MARKER_LINE_MAX:
        status = _input_status(text[line_start:tail].removesuffix("\r"))
    shown_end = len(text) if status is None else line_start
    if status is None:
        reason = "no_exit_status"
    elif status:
        reason = "exit_status"
        details["exit_status"] = status
    elif _NOT_EMPTY.search(text, 0, line_start):
        reason = "unexpected_output"
    else:
        return None
    details["reason"] = reason
    output = _shown_output(text, shown_end)
    if output:
        details["output"] = output
    messages = {
        "no_exit_status": "the device did not report an exit status for the input",
        "exit_status": f"input failed on the device with exit status {status}",
        "unexpected_output": "input printed a line other than the exit status marker",
    }
    return InputFailedError(messages[reason], details=details)
