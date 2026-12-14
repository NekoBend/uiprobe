"""``uidrive tap``, ``swipe``, ``key`` and ``type`` act exactly as the uiprobe commands.

Each case runs the same arguments twice, once as ``uiprobe`` and once as
``uidrive``, each time on a fresh fake adb server and device, and compares
stdout, stderr, the exit code and the commands the server received (the random
name of the dump file is replaced by a fixed one). None of the four commands
prints a time, so no clock needs to be frozen.
"""

from __future__ import annotations

import io
import json
import re
from typing import TYPE_CHECKING

import pytest

from tests.fake_adb_server import FakeAdbServer
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import __version__, cli

if TYPE_CHECKING:
    from collections.abc import Callable

    from uiprobe.cli.parser import _Parser

Result = tuple[int, str, str, list[tuple[str, str]], list[str]]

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


def run_as(
    build: Callable[[], _Parser],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    stdin: bytes | None = None,
    refuse_input: str | None = None,
) -> Result:
    """Run `argv` with the parser of one program on a fresh fake device."""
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
        commands = [
            (kind, re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", command))
            for _, kind, command in server.commands
        ]
        assert not server.protocol_errors, server.protocol_errors
        assert not server.handler_errors, server.handler_errors
        assert not server.unexpected, server.unexpected
        inputs = [repr(item) for item in android.inputs]
    captured = capsys.readouterr()
    return code, captured.out, captured.err, commands, inputs


def both(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    stdin: bytes | None = None,
    refuse_input: str | None = None,
) -> Result:
    """Return the result of `argv` as uidrive, after checking it equals uiprobe's."""
    first = run_as(
        cli._build_parser,
        capsys,
        monkeypatch,
        argv,
        stdin=stdin,
        refuse_input=refuse_input,
    )
    second = run_as(
        cli._build_uidrive_parser,
        capsys,
        monkeypatch,
        argv,
        stdin=stdin,
        refuse_input=refuse_input,
    )
    assert second == first
    return second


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
