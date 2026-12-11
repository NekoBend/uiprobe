"""Tests for how the reply of an input command is judged (`_input_failure`).

The command (``input ...`` or ``am force-stop ...``) prints nothing when it
works and ``echo uiprobe-exit:$?`` prints the marker line, so success is the
line ``uiprobe-exit:0`` with its line feed, with or without one CR before it
(the adb ``shell:`` service gives CR LF on some devices), as the last line
that is not empty, and no other line that is not empty. Empty lines (nothing,
or one CR) are ignored. The earlier check also read a marker line cut before
its line feed as complete, and a status of up to 10 digits.
"""

from __future__ import annotations

import pytest

from uiprobe.device.failure import _input_failure

SUCCESS = (
    "uiprobe-exit:0\n",
    "uiprobe-exit:0\r\n",
    # Empty lines are ignored, as before.
    "\nuiprobe-exit:0\n",
    "uiprobe-exit:0\n\n",
    "\r\nuiprobe-exit:0\r\n\r\n",
    "\n\nuiprobe-exit:0\n\n",
    "\r\n\nuiprobe-exit:0\n",  # mixed endings
    "uiprobe-exit:0\n\r",  # a CR alone after the last line feed is empty
    "uiprobe-exit:0\r\n\r",
)


def judged(text: str) -> dict[str, object] | None:
    failure = _input_failure("tap", {"point": [1, 2]}, text)
    return None if failure is None else failure.details


@pytest.mark.parametrize("text", SUCCESS)
def test_the_marker_line_and_empty_lines_are_success(text):
    # The fake device of the other tests answers ``uiprobe-exit:0`` and a line
    # feed; a CR LF device adds one CR.
    assert judged(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "uiprobe-exit:0",  # cut before its line feed
        "uiprobe-exit:0\r",  # a CR without the line feed
        "\nuiprobe-exit:0",
        "\r\n\r\nuiprobe-exit:0\r",
    ],
)
def test_a_marker_line_cut_before_its_line_feed_is_no_exit_status(text):
    assert judged(text) == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": "uiprobe-exit:0",
    }


@pytest.mark.parametrize("value", ["256", "999", "1234567890", "9999999999"])
def test_a_status_over_255_is_no_exit_status(value):
    # Refused before as well, but as ``exit_status`` with this number, which
    # no shell reports.
    assert judged(f"uiprobe-exit:{value}\n") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": f"uiprobe-exit:{value}",
    }


@pytest.mark.parametrize("value", ["00", "01", "007", "0255", "0000000000"])
def test_a_status_with_a_leading_zero_is_no_exit_status(value):
    # Refused before as well, with the same details.
    assert judged(f"uiprobe-exit:{value}\n") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": f"uiprobe-exit:{value}",
    }


@pytest.mark.parametrize("status", [1, 20, 255])
@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_a_status_from_1_to_255_is_exit_status(status, ending):
    # Refused before as well, with the same details.
    assert judged(f"boom{ending}{ending}uiprobe-exit:{status}{ending}") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "exit_status",
        "exit_status": status,
        "output": "boom",
    }


def test_a_nonzero_status_cut_before_its_line_feed_is_no_exit_status():
    # Refused before as well, as ``exit_status`` 1; a cut status may have
    # lost digits.
    assert judged("uiprobe-exit:1") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": "uiprobe-exit:1",
    }


def test_other_output_and_an_empty_line_keep_the_output_without_it():
    # Refused before as well, with the same details.
    assert judged("Usage: input\n\nmore\nuiprobe-exit:0\n") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "unexpected_output",
        "output": "Usage: input\nmore",
    }


@pytest.mark.parametrize("value", ["0", "1"])
def test_a_second_cr_before_the_line_feed_is_no_exit_status(value):
    # Refused before as well: only one CR is removed from the line end.
    assert judged(f"uiprobe-exit:{value}\r\r\n") == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": f"uiprobe-exit:{value}",
    }


@pytest.mark.parametrize(
    ("text", "details"),
    [
        ("\n" * (2 << 20) + "uiprobe-exit:0\n", None),
        ("\r\n" * (1 << 20) + "uiprobe-exit:0\r\n", None),
        ("uiprobe-exit:0\n" + "\n" * (2 << 20), None),
        (
            "x" + "\n" * (2 << 20) + "y\nuiprobe-exit:0\n",
            {"reason": "unexpected_output", "output": "x\ny"},
        ),
        (
            "\n" * (2 << 20) + "uiprobe-exit:7\n",
            {"reason": "exit_status", "exit_status": 7},
        ),
        (
            "\n" * (2 << 20) + "uiprobe-exit:0",
            {"reason": "no_exit_status", "output": "uiprobe-exit:0"},
        ),
        (
            "x\n" * (1 << 20) + "uiprobe-exit:0\n",
            {"reason": "unexpected_output", "output": "x\n" * 99 + "x"},
        ),
        (
            "y" * (2 << 20) + "\nuiprobe-exit:0\n",
            {"reason": "unexpected_output", "output": "y" * 200},
        ),
    ],
)
def test_a_long_reply_is_judged_as_a_short_one(text, details):
    expected = (
        None if details is None else {"command": "tap", "point": [1, 2], **details}
    )
    assert judged(text) == expected
