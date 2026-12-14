"""``uidrive tap``, ``swipe``, ``key`` and ``type`` act exactly as the uiprobe commands.

Each case runs the same arguments twice, once as ``uiprobe`` and once as
``uidrive``, each time on a fresh fake adb server and device, and compares
stdout, stderr, the exit code, the commands, the whole request log (transport
selection included), the bytes on the wire (clipboard payloads included), the
files pushed and the inputs the device took. The random name of the dump file
is replaced by a fixed one. The wall clock is frozen in both runs: ``type``
prints ``captured_at`` and a dump records one (the two places that read the
wall clock for these commands are `uiprobe.cli.commands` and
`uiprobe.device.reads`).
"""

from __future__ import annotations

import io
import json
import re
import sys
from datetime import UTC, datetime, tzinfo
from typing import TYPE_CHECKING, Self

import pytest

from adbwire.adb import ExecStream
from tests.fake_adb_server import FakeAdbServer
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import __version__, cli
from uiprobe.cli import commands as cli_commands
from uiprobe.device import reads

if TYPE_CHECKING:
    from collections.abc import Callable

    from uiprobe.cli.parser import _Parser

Result = tuple[int, str, str, list[tuple[str, str]], list[str]]
Trace = tuple[list[str], bytes, list[tuple[str, str, int, bytes, tuple[int, ...]]]]
REAL_READ_LINE = ExecStream.read_line

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
FIELD = f"{SHOP}:id/query"
EDIT = "android.widget.EditText"
JAPANESE = "日本語テスト"
SCREENS = (
    Screen(
        "main",
        f"{SHOP}/.Main",
        (
            El(
                (10, 100, 300, 160),
                hint="Search",
                rid=FIELD,
                cls=EDIT,
                focusable=True,
                focused=True,
            ),
            El((10, 10, 300, 60), text="Title"),
        ),
    ),
    Screen("other", "com.example.other/.Main", (El((0, 0, 320, 640)),)),
)


class FrozenDatetime(datetime):
    """The wall clock the commands print or record, always one value."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(2026, 12, 14, 9, 0, 0, tzinfo=UTC).astimezone(tz)


def anonymous(text: str) -> str:
    """Replace the random name of the dump file."""
    return re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", text)


def run_as(
    build: Callable[[], _Parser],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    stdin: bytes | None = None,
    refuse_input: str | None = None,
    interrupt: bool = False,
) -> tuple[Result, Trace]:
    """Run `argv` with the parser of one program on a fresh fake device.

    With `interrupt` the first read of the clipboard helper's output raises
    ``KeyboardInterrupt``, as Ctrl+C would.
    """
    monkeypatch.setattr(cli_commands, "datetime", FrozenDatetime)
    monkeypatch.setattr(reads, "datetime", FrozenDatetime)
    reads_seen: list[int] = []

    def read_line(self, timeout=None):
        reads_seen.append(1)
        if len(reads_seen) == 1:
            raise KeyboardInterrupt
        return REAL_READ_LINE(self, timeout)

    monkeypatch.setattr(
        ExecStream, "read_line", read_line if interrupt else REAL_READ_LINE
    )
    if stdin is not None:
        monkeypatch.setattr(
            "sys.stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
        )
    with FakeAdbServer() as server:
        android = FakeAndroid(
            server,
            SERIAL,
            SCREENS,
            start="main",
            clipboard=True,
            transport_id=7,
            general_swipes=True,
        )
        if refuse_input is not None:
            android.answer_input(output=refuse_input)
        code = cli._run(["--adb-server", server.address, *argv], build)
        commands = [(kind, anonymous(command)) for _, kind, command in server.commands]
        trace: Trace = (
            [anonymous(request) for request in server.requests],
            re.sub(rb"uiprobe-[0-9a-f]{16}", b"uiprobe-<id>", b"".join(server.wire)),
            [
                (push.serial, push.path, push.mode, push.data, push.chunks)
                for push in server.pushes
            ],
        )
        assert not server.protocol_errors, server.protocol_errors
        assert not server.handler_errors, server.handler_errors
        assert not server.unexpected, server.unexpected
        inputs = [repr(item) for item in android.inputs]
    captured = capsys.readouterr()
    return (code, captured.out, captured.err, commands, inputs), trace


def both(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    stdin: bytes | None = None,
    refuse_input: str | None = None,
    interrupt: bool = False,
) -> Result:
    """Return the result of `argv` as uidrive, after checking it equals uiprobe's."""
    first = run_as(
        cli._build_parser,
        capsys,
        monkeypatch,
        argv,
        stdin=stdin,
        refuse_input=refuse_input,
        interrupt=interrupt,
    )
    second = run_as(
        cli._build_uidrive_parser,
        capsys,
        monkeypatch,
        argv,
        stdin=stdin,
        refuse_input=refuse_input,
        interrupt=interrupt,
    )
    assert second[1] == first[1]
    assert second[0] == first[0]
    return second[0]


def error_code(out: str) -> str:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]["code"]


# --- tap ---


def test_tap_a_point(capsys, monkeypatch):
    code, out, err, commands, inputs = both(
        capsys, monkeypatch, ["tap", "--xy", "10", "20"]
    )
    assert (code, err) == (0, "")
    assert out.startswith("tapped ")
    assert commands
    assert inputs


def test_tap_a_point_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys, monkeypatch, ["tap", "--xy", "10", "20", "--json"]
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["action"] == "tap"


def test_tap_an_element(capsys, monkeypatch):
    code, out, err, commands, inputs = both(
        capsys, monkeypatch, ["tap", "--text", "Title", "--long"]
    )
    assert (code, err) == (0, "")
    assert out
    assert any("uiautomator dump" in command for _, command in commands)
    assert inputs


def test_tap_usage_error(capsys, monkeypatch):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["tap"])
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_tap_usage_error_json(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["tap", "--xy", "1", "2", "--text", "Title", "--json"]
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert commands == []


def test_tap_element_not_found(capsys, monkeypatch):
    code, out, err, _, inputs = both(capsys, monkeypatch, ["tap", "--text", "Nothing"])
    assert (code, out) == (12, "")
    assert err.startswith("uiprobe: error: ")
    assert inputs == []


def test_tap_element_not_found_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys, monkeypatch, ["tap", "--text", "Nothing", "--json"]
    )
    assert (code, err) == (12, "")
    assert error_code(out) == "element_not_found"


def test_tap_device_error(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["tap", "--xy", "5", "5"], refuse_input="input: no\n"
    )
    assert (code, out) == (14, "")
    assert err.startswith("uiprobe: error: ")
    assert commands


def test_tap_device_error_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys,
        monkeypatch,
        ["tap", "--xy", "5", "5", "--json"],
        refuse_input="input: no\n",
    )
    assert (code, err) == (14, "")
    assert error_code(out) == "input_failed"


# --- swipe ---


def test_swipe_between_points(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys,
        monkeypatch,
        ["swipe", "--from", "10", "20", "--to", "30", "40", "--ms", "250"],
    )
    assert (code, err) == (0, "")
    assert out == "swiped 10,20 -> 30,40 in 250 ms\n"
    assert commands


def test_swipe_between_points_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys,
        monkeypatch,
        ["--json", "swipe", "--from", "10", "20", "--to", "30", "40"],
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["action"] == "swipe"


def test_swipe_a_direction(capsys, monkeypatch):
    code, out, err, *_ = both(capsys, monkeypatch, ["swipe", "--direction", "up"])
    assert (code, err) == (0, "")
    assert out.startswith("swiped ")


def test_swipe_usage_error(capsys, monkeypatch):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["swipe"])
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_swipe_usage_error_json(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys,
        monkeypatch,
        ["swipe", "--from", "1", "1", "--to", "1", "1", "--json"],
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert commands == []


def test_swipe_device_error(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys,
        monkeypatch,
        ["swipe", "--from", "1", "2", "--to", "30", "40"],
        refuse_input="input: no\n",
    )
    assert (code, out) == (14, "")
    assert err.startswith("uiprobe: error: ")


def test_swipe_device_error_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys,
        monkeypatch,
        ["swipe", "--from", "1", "2", "--to", "30", "40", "--json"],
        refuse_input="input: no\n",
    )
    assert (code, err) == (14, "")
    assert error_code(out) == "input_failed"


# --- key ---


def test_key_back(capsys, monkeypatch):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["key", "back"])
    assert (code, err) == (0, "")
    assert out
    assert commands


def test_key_json(capsys, monkeypatch):
    code, out, err, *_ = both(capsys, monkeypatch, ["key", "KEYCODE_F1", "--json"])
    assert (code, err) == (0, "")
    assert json.loads(out)["action"] == "key"


@pytest.mark.parametrize("name", ["KEYCODE_POWER", "no such key", "26"])
def test_key_usage_error(capsys, monkeypatch, name):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["key", name])
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_key_usage_error_json(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["key", "KEYCODE_POWER", "--json"]
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert commands == []


def test_key_device_error(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys, monkeypatch, ["key", "back"], refuse_input="input: no\n"
    )
    assert (code, out) == (14, "")
    assert err.startswith("uiprobe: error: ")


def test_key_device_error_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys, monkeypatch, ["key", "back", "--json"], refuse_input="input: no\n"
    )
    assert (code, err) == (14, "")
    assert error_code(out) == "input_failed"


# --- type ---


def test_type_ascii_text(capsys, monkeypatch):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["type", "hello"])
    assert (code, err) == (0, "")
    assert out == "typed 5 characters\n"
    assert commands


def test_type_ascii_text_json(capsys, monkeypatch):
    code, out, err, *_ = both(capsys, monkeypatch, ["--json", "type", "hello"])
    assert (code, err) == (0, "")
    assert json.loads(out)["action"] == "type"
    assert "hello" not in out


def test_type_a_text_after_double_dash(capsys, monkeypatch):
    code, out, err, *_ = both(capsys, monkeypatch, ["type", "--", "-x"])
    assert (code, err) == (0, "")
    assert out == "typed 2 characters\n"


def test_type_through_the_clipboard(capsys, monkeypatch):
    argv = ["type", "--via", "clipboard", "--package", SHOP, JAPANESE]
    code, out, err, commands, _ = both(capsys, monkeypatch, argv)
    assert (code, err) == (0, "")
    assert out == "typed 6 characters via clipboard (checked)\n"
    assert any(kind == "sync" or "ClipHelper" in command for kind, command in commands)


def test_type_through_the_clipboard_json(capsys, monkeypatch):
    argv = ["--json", "type", "--via", "clipboard", "--package", SHOP, JAPANESE]
    code, out, err, *_ = both(capsys, monkeypatch, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)["via"] == "clipboard"
    assert JAPANESE not in out


@pytest.mark.parametrize("ending", [b"", b"\n"])
def test_type_the_text_from_standard_input(capsys, monkeypatch, ending):
    argv = ["type", "--via", "clipboard", "--package", SHOP, "--text-stdin"]
    code, out, err, commands, _ = both(
        capsys, monkeypatch, argv, stdin=JAPANESE.encode() + ending
    )
    assert (code, err) == (0, "")
    assert out == "typed 6 characters via clipboard (checked)\n"
    assert JAPANESE.encode() not in b"".join(
        command.encode() for _, command in commands
    )


def test_type_standard_input_without_the_clipboard_is_a_usage_error(
    capsys, monkeypatch
):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["--json", "type", "--text-stdin"], stdin=b"x"
    )
    assert (code, err) == (2, "")
    assert "only for --via clipboard" in json.loads(out)["error"]["message"]
    assert commands == []


@pytest.mark.parametrize(
    "argv",
    [
        ["type", JAPANESE],
        ["type", "a\nb"],
        ["type"],
        ["type", "--via", "clipboard", "--package", "not a package", "x"],
        ["type", "--via", "intent", "--package", SHOP, "x"],
    ],
)
def test_type_usage_error(capsys, monkeypatch, argv):
    code, out, err, commands, _ = both(capsys, monkeypatch, argv)
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_type_usage_error_json(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["--json", "type", JAPANESE]
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert JAPANESE not in out
    assert commands == []


def test_type_unreadable_arguments_are_not_shown(capsys, monkeypatch):
    # argparse would quote the words it cannot place; with type they can be
    # part of the text, so both programs replace the message.
    code, out, err, commands, _ = both(capsys, monkeypatch, ["type", "one", "two"])
    assert (code, out) == (2, "")
    assert "they are not shown" in err
    assert "one" not in err.replace("one quoted", "")
    assert commands == []


@pytest.mark.parametrize("option", [["-s", SERIAL], ["--serial", "secret-serial"]])
def test_type_refuses_a_device_option_after_the_command(capsys, monkeypatch, option):
    code, out, err, commands, _ = both(capsys, monkeypatch, ["type", *option, "hello"])
    assert (code, out) == (2, "")
    assert "go before the type command" in err
    assert "secret-serial" not in err
    assert commands == []


def test_type_device_error(capsys, monkeypatch):
    code, out, err, commands, _ = both(
        capsys, monkeypatch, ["type", "hello"], refuse_input="input: no\n"
    )
    assert (code, out) == (14, "")
    assert err.startswith("uiprobe: error: ")
    assert "hello" not in err
    assert commands


def test_type_device_error_json(capsys, monkeypatch):
    code, out, err, *_ = both(
        capsys,
        monkeypatch,
        ["--json", "type", "hello"],
        refuse_input="input: no\n",
    )
    assert (code, err) == (14, "")
    assert error_code(out) == "input_failed"
    assert "hello" not in out


def test_type_through_the_clipboard_device_error(capsys, monkeypatch):
    # The app in front is not the one named, so nothing is pasted.
    argv = ["type", "--via", "clipboard", "--package", "com.example.other", "x"]
    code, out, err, commands, inputs = both(capsys, monkeypatch, argv)
    assert code != 0
    assert (out, err.startswith("uiprobe: error: ")) == ("", True)
    assert commands
    assert inputs == []


def test_type_through_the_clipboard_device_error_json(capsys, monkeypatch):
    argv = ["--json", "type", "--via", "clipboard", "--package", "com.example.other"]
    code, out, err, *_ = both(capsys, monkeypatch, [*argv, "x"])
    assert code != 0
    assert err == ""
    assert json.loads(out)["schema"] == "uiprobe.error/1"


# --- Ctrl+C in the middle of the paste ---


@pytest.mark.parametrize("as_json", [False, True])
def test_type_through_the_clipboard_interrupted(capsys, monkeypatch, as_json):
    argv = ["type", "--via", "clipboard", "--package", SHOP, JAPANESE]
    if as_json:
        argv.insert(0, "--json")
    code, out, err, commands, _ = both(capsys, monkeypatch, argv, interrupt=True)
    assert code == cli.INTERRUPTED[1]
    assert JAPANESE not in out + err
    # the helper was told to clear and the jar was removed before the exit
    assert any("rm -f" in command for _, command in commands)
    if as_json:
        assert err == ""
        assert json.loads(out)["error"]["code"] == "interrupted"
        assert json.loads(out)["error"]["details"]["clip_cleared"] is True
    else:
        assert out == ""
        assert err.startswith("uiprobe: error: ")


def test_a_paste_interrupted_error_is_the_one_that_reaches_the_caller(
    capsys, monkeypatch
):
    # Through the console entry points, which end the process with the code.
    results = []
    for entry in (cli.main, cli.uidrive_main):
        monkeypatch.setattr(cli_commands, "datetime", FrozenDatetime)
        monkeypatch.setattr(ExecStream, "read_line", REAL_READ_LINE)
        with FakeAdbServer() as server:
            FakeAndroid(
                server, SERIAL, SCREENS, start="main", clipboard=True, transport_id=7
            )
            seen: list[int] = []

            def read_line(self, timeout=None, seen=seen):
                seen.append(1)
                if len(seen) == 1:
                    raise KeyboardInterrupt
                return REAL_READ_LINE(self, timeout)

            monkeypatch.setattr(ExecStream, "read_line", read_line)
            argv = ["--json", "--adb-server", server.address, "type", "--via"]
            argv += ["clipboard", "--package", SHOP, JAPANESE]
            monkeypatch.setattr(sys, "argv", ["prog", *argv])
            with pytest.raises(SystemExit) as info:
                entry()
        captured = capsys.readouterr()
        results.append((info.value.code, captured.out, captured.err))
    assert results[0] == results[1]
    assert results[0][0] == cli.INTERRUPTED[1]


# --- the program itself ---


def test_help_lists_only_the_four_commands(capsys):
    assert cli._run(["--help"], cli._build_uidrive_parser) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: uidrive ")
    for name in ("tap", "swipe", "key", "type"):
        assert f"\n    {name} " in out
    for name in (
        "launch",
        "vibrate",
        "dump",
        "find",
        "crawl",
        "devices",
        "tree",
        "screenshot",
        "diagnose",
        "init",
    ):
        assert f"\n    {name} " not in out


def test_the_command_help_is_the_one_of_uiprobe(capsys):
    for command in ("tap", "swipe", "key", "type"):
        assert cli._run([command, "--help"], cli._build_uidrive_parser) == 0
        uidrive = capsys.readouterr().out
        assert cli.run([command, "--help"]) == 0
        uiprobe = capsys.readouterr().out
        # The usage lines wrap at another width for the longer program name.
        uidrive = uidrive.replace("usage: uidrive ", "usage: uiprobe ")
        assert " ".join(uidrive.split()) == " ".join(uiprobe.split())


def test_version_names_the_program(capsys):
    assert cli._run(["--version"], cli._build_uidrive_parser) == 0
    assert capsys.readouterr().out == f"uidrive {__version__}\n"


@pytest.mark.parametrize(
    "word",
    ["launch", "vibrate", "dump", "find", "crawl", "devices", "diagnose", "init"],
)
def test_another_command_is_an_invalid_choice(capsys, word):
    code = cli._run([word], cli._build_uidrive_parser)
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    # The wording of argparse's message differs between Python versions (the
    # choices are quoted from 3.13 on), so check the parts that matter.
    assert captured.err.startswith(
        f"uiprobe: error: argument COMMAND: invalid choice: {word!r}"
    )
    for allowed in ("tap", "swipe", "key", "type"):
        assert allowed in captured.err
    assert captured.err.count("\n") == 1


def test_no_command_is_a_usage_error(capsys):
    code = cli._run([], cli._build_uidrive_parser)
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    assert captured.err.startswith("uiprobe: error: ")


def test_the_entry_point_runs_the_uidrive_parser(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["uidrive", "dump"])
    with pytest.raises(SystemExit) as info:
        cli.uidrive_main()
    assert info.value.code == 2
    assert "invalid choice: 'dump'" in capsys.readouterr().err
