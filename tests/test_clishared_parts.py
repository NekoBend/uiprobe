"""Parts of `uiprobe._clishared` that the command lines in other repositories need.

`uidrive type` refuses the device options after the command, so that no word of the
text is read as one, and it prints a warning line; no command of uiprobe
does. It also relies on where the command word is found.
"""

from __future__ import annotations

import json

import pytest

from uiprobe._clishared import (
    _command_index,
    _device_option_after_type,
    _new_parser,
    _Program,
    _report_failure,
    _warn,
)


@pytest.mark.parametrize(
    "words",
    [
        ["-s", "word"],
        ["-sword"],
        ["-s=word"],
        ["--s"],
        ["--serial", "word"],
        ["--serial=word"],
        ["--ser", "word"],
        ["--adb", "word"],
        ["--adb=word"],
        ["--ad", "word"],
        ["--a"],
        ["--adb-server", "word"],
        ["--adb-server=word"],
        ["--adb-s", "word"],
        # anywhere before a ``--``
        ["first", "--json", "-s", "word"],
        ["-s", "--"],
    ],
)
def test_a_device_option_among_the_words_is_seen(words: list[str]) -> None:
    assert _device_option_after_type(words)


@pytest.mark.parametrize(
    "words",
    [
        [],
        ["hello"],
        ["s", "serial", "adb"],
        ["-"],
        ["--json", "--no-start-server"],
        ["--via", "clipboard"],
        ["-x"],
        ["--serial-number"],
        # argparse takes a word with a space for text
        ["-s word"],
        ["--serial word"],
        # after a ``--`` every word is text
        ["--", "-s"],
        ["first", "--", "--adb", "word"],
    ],
)
def test_other_words_are_no_device_option(words: list[str]) -> None:
    assert not _device_option_after_type(words)


@pytest.mark.parametrize("option", ["-s", "--serial", "--adb", "--adb-server"])
def test_the_value_of_an_option_before_the_command_is_not_the_command(
    option: str,
) -> None:
    assert _command_index([option, "type", "dump"]) == 2
    assert _command_index(["--json", option, "type", "dump", "type"]) == 3
    assert _command_index([option, "type"]) is None
    assert _command_index([f"{option}=type", "dump"]) == 1


def test_where_the_command_word_is() -> None:
    assert _command_index([]) is None
    assert _command_index(["--json"]) is None
    assert _command_index(["dump", "-s", "x"]) == 0
    assert _command_index(["--json", "dump"]) == 1
    assert _command_index(["-", "dump"]) == 0
    assert _command_index(["--", "-s"]) == 1
    assert _command_index(["--"]) is None


def test_a_warning_is_one_line_on_stderr_with_the_name_of_the_program(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _warn("the file may remain", program="sometool")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "sometool: warning: the file may remain\n"


@pytest.mark.parametrize("as_json", [False, True])
def test_a_program_without_a_report_of_its_own_says_interrupted(
    capsys: pytest.CaptureFixture[str], *, as_json: bool
) -> None:
    # uiprobe has a report of its own, which can name a file.
    program = _Program("sometool", lambda: _new_parser("sometool", "1.2.3"), {})
    assert _report_failure(KeyboardInterrupt(), program, as_json=as_json) == 130
    captured = capsys.readouterr()
    if as_json:
        assert captured.err == ""
        assert json.loads(captured.out) == {
            "schema": "uiprobe.error/1",
            "error": {"code": "interrupted", "message": "interrupted"},
        }
    else:
        assert captured.out == ""
        assert captured.err == "sometool: error: interrupted\n"
