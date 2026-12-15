"""The commands that left ``uiprobe``: a one-line pointer to the new program.

``uiprobe tap`` and the other moved commands print
``uiprobe: error: "uiprobe tap" moved to "uidrive tap"`` (or the error object
with ``--json``) and exit with 2. Only the command word is read: no argument
is parsed or shown, nothing is sent and no program is started. The source
names no moved command as a ``uiprobe`` command anywhere but in that table.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import uiprobe
from uiprobe import cli

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

MOVED = {
    "tap": "uidrive",
    "swipe": "uidrive",
    "key": "uidrive",
    "type": "uidrive",
    "launch": "stateset",
    "vibrate": "stateset",
    "crawl": "uicrawl",
    "init": "uicrawl",
    "tree": "uicrawl",
}
# A valid command line of each moved command, so that the old program would
# have sent something.
ARGUMENTS = {
    "tap": ["--xy", "10", "20"],
    "swipe": ["--direction", "up"],
    "key": ["back"],
    "type": ["SECRET-TEXT"],
    "launch": ["com.example.shop"],
    "vibrate": [],
    "crawl": ["com.example.shop", "--press", "--out", "run"],
    "init": [],
    "tree": ["run"],
}
SRC = Path(uiprobe.__file__).parents[1]


def test_the_table_is_the_one_of_the_program() -> None:
    assert cli.MOVED == MOVED


@pytest.mark.parametrize("word", sorted(MOVED))
@pytest.mark.parametrize("before", [[], ["-s", "emulator-5554"], ["--adb-server"]])
def test_a_moved_command_points_to_its_new_program(
    word: str,
    before: list[str],
    fake_adb: FakeAdbServer,
    capsys: pytest.CaptureFixture[str],
    processes: list[list[str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    fake_adb.add_device("emulator-5554", transport_id=3)
    if before == ["--adb-server"]:
        before = ["--adb-server", fake_adb.address]
    argv = [*before, word, *ARGUMENTS[word], "--adb-server", fake_adb.address]
    code = cli.run(argv)
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert captured.err == (
        f'uiprobe: error: "uiprobe {word}" moved to "{MOVED[word]} {word}"\n'
    )
    assert fake_adb.requests == []
    assert processes == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("word", sorted(MOVED))
def test_a_moved_command_with_json(
    word: str,
    fake_adb: FakeAdbServer,
    capsys: pytest.CaptureFixture[str],
    processes: list[list[str]],
) -> None:
    argv = ["--json", "--adb-server", fake_adb.address, word, *ARGUMENTS[word]]
    code = cli.run(argv)
    captured = capsys.readouterr()
    assert code == 2
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schema": "uiprobe.error/1",
        "error": {
            "code": "usage_error",
            "message": f'"uiprobe {word}" moved to "{MOVED[word]} {word}"',
            "details": {"moved_to": f"{MOVED[word]} {word}"},
        },
    }
    assert fake_adb.requests == []
    assert processes == []


@pytest.mark.parametrize("word", sorted(MOVED))
def test_the_help_of_a_moved_command_is_the_pointer(
    word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.run([word, "--help"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f'uiprobe: error: "uiprobe {word}" moved to "{MOVED[word]} {word}"\n'
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["type", "SECRET-TEXT"],
        ["type", "--text", "SECRET-TEXT"],
        ["type", "--via", "clipboard", "--package", "SECRET.pkg", "SECRET-TEXT"],
        ["-s", "SECRET-SERIAL", "type", "SECRET-TEXT", "--json"],
        ["--serial", "SECRET-SERIAL", "key", "SECRET-KEY"],
    ],
)
def test_the_arguments_are_never_read_or_shown(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.run(argv)
    captured = capsys.readouterr()
    assert code == 2
    assert "SECRET" not in captured.out + captured.err


def test_the_entry_point_points_too(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["uiprobe", "tap", "--xy", "1", "2"])
    with pytest.raises(SystemExit) as info:
        cli.main()
    assert info.value.code == 2
    assert capsys.readouterr().err == (
        'uiprobe: error: "uiprobe tap" moved to "uidrive tap"\n'
    )


MOVED_LINE = (
    "tap, swipe, key and type moved to uidrive; launch and vibrate moved to"
    " stateset; crawl, init and tree moved to uicrawl."
)


@pytest.mark.parametrize("columns", ["40", "80", "200"])
def test_the_help_lists_the_five_commands_and_says_where_the_others_went(
    columns: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The line is printed as it is written, one line whatever the width.
    monkeypatch.setenv("COLUMNS", columns)
    assert cli.run(["--help"]) == 0
    out = capsys.readouterr().out
    for name in ("devices", "dump", "find", "screenshot", "diagnose"):
        assert f"\n    {name} " in out
    for name in MOVED:
        assert f"\n    {name} " not in out
    assert out.splitlines()[-1] == MOVED_LINE


@pytest.mark.parametrize("word", ["devices", "dump", "find", "screenshot", "diagnose"])
def test_the_commands_that_stay_are_not_pointers(
    word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.run([word, "--help"]) == 0
    assert capsys.readouterr().out.startswith(f"usage: uiprobe {word}")


# An old command named as a uiprobe command: "uiprobe tap", "uiprobe -s SERIAL
# type", in text and in docstrings alike.
OLD_COMMAND = re.compile(
    r"\buiprobe(?:\s+-s\s+SERIAL)?\s+(" + "|".join(sorted(MOVED)) + r")\b"
)


def test_the_source_names_no_moved_command_as_a_uiprobe_command() -> None:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if OLD_COMMAND.search(line):
                found.append(
                    f"{path.relative_to(SRC).as_posix()}:{number}: {line.strip()}"
                )
    # The one place: the docstring of uiprobe's command line, which quotes
    # the pointer itself.
    assert found == [
        "uiprobe/cli/__init__.py:11: line that names the new command, ``uiprobe:"
        ' error: "uiprobe tap" moved to'
    ]


def test_the_source_checker_finds_each_form() -> None:
    for text in ("uiprobe tap", "use uiprobe key enter", "uiprobe -s SERIAL type T"):
        assert OLD_COMMAND.search(text), text
    for text in ("uidrive tap", "uiprobe dump", "uiprobe tapping", "uiprobe-exit"):
        assert not OLD_COMMAND.search(text), text
