"""Tests for how the reply of an input command is judged (`_input_failure`).

The command (``input ...`` or ``am force-stop ...``) prints nothing when it
works and ``echo uiprobe-exit:$?`` prints the marker line, so success is
exactly ``uiprobe-exit:0`` and one line feed, with or without one CR before
it (the adb ``shell:`` service gives CR LF on some devices). The earlier check
dropped empty lines before it looked, so a reply with an empty line, cut
before its last line feed, or with a CR after it also counted as success, and
it read a status of up to 10 digits. Each reply below that is refused was
success before, unless its test says it was refused before as well.
"""

from __future__ import annotations

import tracemalloc

import pytest

from uiprobe.device.failure import _input_failure

SUCCESS = ("uiprobe-exit:0\n", "uiprobe-exit:0\r\n")


def judged(text: str) -> dict[str, object] | None:
    failure = _input_failure("tap", {"point": [1, 2]}, text)
    return None if failure is None else failure.details


@pytest.mark.parametrize("text", SUCCESS)
def test_the_marker_line_alone_is_success(text):
    # The success replies of the other tests: the fake device answers
    # ``uiprobe-exit:0`` and a line feed; a CR LF device adds one CR.
    assert judged(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "\nuiprobe-exit:0\n",
        "\r\nuiprobe-exit:0\r\n",
        "\n\nuiprobe-exit:0\n",
        "\r\n\nuiprobe-exit:0\n",  # mixed endings
    ],
)
def test_an_empty_line_before_the_marker_is_unexpected_output(text):
    assert judged(text) == {
        "command": "tap",
        "point": [1, 2],
        "reason": "unexpected_output",
    }


@pytest.mark.parametrize(
    "text",
    [
        "uiprobe-exit:0\n\n",
        "uiprobe-exit:0\r\n\r\n",
        "uiprobe-exit:0\n\r\n",
        # Success in the earlier tap test that ignored empty lines.
        "\r\nuiprobe-exit:0\r\n\r\n",
        "\n\nuiprobe-exit:0\n\n",
    ],
)
def test_an_empty_line_after_the_marker_is_no_exit_status(text):
    assert judged(text) == {
        "command": "tap",
        "point": [1, 2],
        "reason": "no_exit_status",
        "output": "uiprobe-exit:0",
    }


@pytest.mark.parametrize(
    "text",
    [
        "uiprobe-exit:0",  # cut before its line feed
        "uiprobe-exit:0\r",  # a CR without the line feed
        "\nuiprobe-exit:0",
        "uiprobe-exit:0\n\r",  # a CR after the last line feed
        "uiprobe-exit:0\r\n\r",
    ],
)
def test_text_after_the_last_line_feed_is_no_exit_status(text):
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


# Far more than a reply that is not split costs, and far less than a list with
# an entry per line of the replies below (8 bytes or more per line).
_MEMORY_LIMIT = 64 * 1024


def _judged_with_peak(text: str) -> tuple[dict[str, object] | None, int]:
    tracemalloc.start()
    try:
        details = judged(text)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return details, peak


@pytest.mark.parametrize(
    ("text", "details"),
    [
        (
            "\n" * (2 << 20) + "uiprobe-exit:0\n",
            {"reason": "unexpected_output"},
        ),
        (
            "\r\n" * (1 << 20) + "uiprobe-exit:0\r\n",
            {"reason": "unexpected_output"},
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
def test_a_long_reply_is_judged_without_a_list_per_line(text, details):
    # The adb transport accepts replies up to 64 MiB; the check reads only the
    # end of the reply and at most the first 200 shown characters.
    judged_details, peak = _judged_with_peak(text)
    assert judged_details == {"command": "tap", "point": [1, 2], **details}
    assert peak < _MEMORY_LIMIT
