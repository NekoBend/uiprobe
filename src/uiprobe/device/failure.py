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


# The status of an input command's marker line: an exit status the shell can
# report, 0 to 255, in canonical digits (no leading zero).
_INPUT_STATUS: Final = re.compile(r"0|[1-9][0-9]{0,2}")


_MAX_INPUT_STATUS: Final = 255


# The only replies of an input command that are success: the marker line with
# status 0, ended by a line feed, with or without one CR before it.
_INPUT_SUCCESS: Final = (f"{EXIT_MARKER}0\n", f"{EXIT_MARKER}0\r\n")


# The longest last line, CR included, that can hold a marker with a status.
_MARKER_LINE_MAX: Final = len(f"{EXIT_MARKER}{_MAX_INPUT_STATUS}\r")


# Where one shown line ends and the next starts: a line feed with one CR
# before it, and the empty lines after it (each with or without one CR).
_LINE_BREAKS: Final = re.compile(r"\r?\n(?:\r?\n)*")


_NOT_SPACE: Final = re.compile(r"\S")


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
    if _INPUT_STATUS.fullmatch(value) is None or int(value) > _MAX_INPUT_STATUS:
        return None
    return int(value)


def _shown_output(text: str, end: int) -> str:
    """The ``output`` detail for ``text[:end]``, built from a bounded part.

    It is the text's lines (one CR removed from each line end, empty lines
    left out) joined with line feeds, stripped, cut to `_OUTPUT_LIMIT`
    characters and stripped again on the right. The text is never split into
    a list: what comes before its first character that is not white space
    is skipped, and reading stops once the cut is full.
    """
    found = _NOT_SPACE.search(text, 0, end)
    if found is None:
        return ""
    shown: list[str] = []
    size = 0
    position = found.start()
    for brk in _LINE_BREAKS.finditer(text, position, end):
        piece = text[position : min(brk.start(), position + _OUTPUT_LIMIT - size)]
        shown.append(piece)
        size += len(piece)
        if size >= _OUTPUT_LIMIT:
            break
        shown.append("\n")
        size += 1
        position = brk.end()
    else:
        shown.append(text[position : min(end, position + _OUTPUT_LIMIT - size)])
    return "".join(shown)[:_OUTPUT_LIMIT].rstrip()


def _input_failure(
    command: str, where: Mapping[str, object], text: str
) -> InputFailedError | None:
    """Judge the output of an input command; None means the device reported 0.

    `where` names what was sent (``point``, or ``from``, ``to`` and
    ``duration_ms``, or ``key``) and goes into the details after ``command``.

    The command prints nothing when it works, and ``echo`` prints the marker
    line, so success is exactly ``uiprobe-exit:0`` and one line feed, with
    or without one CR before it. Otherwise the last line (one CR removed from
    its end) must be a marker whose status is 0 to 255 in canonical digits,
    followed by the output's last line feed, or the reason is
    ``no_exit_status`` (text after the last line feed is a cut reply). A
    nonzero status is ``exit_status``; status 0 after any other line, an empty
    one included, is ``unexpected_output``.

    Only the end of the output is read to judge it, and ``output`` is built
    from at most its first `_OUTPUT_LIMIT` characters that are shown, so a
    long reply costs no list with an entry per line.
    """
    if text in _INPUT_SUCCESS:
        return None
    details: dict[str, object] = {"command": command, **where}
    status = None
    shown_end = len(text)
    if text.endswith("\n"):
        line_end = len(text) - 1
        line_start = text.rfind("\n", 0, line_end) + 1
        if line_end - line_start <= _MARKER_LINE_MAX:
            status = _input_status(text[line_start:line_end].removesuffix("\r"))
        if status is not None:
            shown_end = line_start
    if status is None:
        reason = "no_exit_status"
    elif status:
        reason = "exit_status"
        details["exit_status"] = status
    else:
        reason = "unexpected_output"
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
