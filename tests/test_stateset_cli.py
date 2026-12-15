"""``stateset launch`` and ``stateset vibrate``: the commands that left uiprobe.

Each case runs one command line as ``stateset`` on a fresh fake adb server
and device and returns stdout, stderr, the exit code and the commands the
server received. The checks here pin what matters of each result; the same
cases, run as ``uiprobe`` on the source before the switch, give the same
results but for the program name at the start of an error line.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, tzinfo
from types import SimpleNamespace
from typing import TYPE_CHECKING, Self

import pytest

from adbwire import pin as device_pin
from adbwire import state as device_state
from stateset import cli
from stateset.cli import commands as cli_commands
from tests.device.launch.helpers import MISSING, SCREENS, SERIAL, SHOP, Clock
from tests.fake_adb_server import FakeAdbServer
from tests.fake_device import FakeAndroid
from uiprobe import __version__

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


Result = tuple[int, str, str, list[tuple[str, str, str]]]


# The instant the frozen wall clock gives, in UTC.
FROZEN = datetime(2026, 12, 14, 9, 0, 0, tzinfo=UTC)


def same_instant(text: str, instant: datetime) -> bool:
    """Whether the ISO 8601 time `text` (local time, with its offset) is `instant`.

    The commands print the local time, so only the instant is compared, and
    the test holds in every time zone.
    """
    parsed = datetime.fromisoformat(text)
    return parsed.tzinfo is not None and parsed.astimezone(UTC) == instant


class FrozenDatetime(datetime):
    """The wall clock the commands print as ``captured_at``, always one value."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        fixed = datetime(2026, 12, 14, 9, 0, 0, tzinfo=UTC).astimezone(tz)
        return cls(
            fixed.year,
            fixed.month,
            fixed.day,
            fixed.hour,
            fixed.minute,
            fixed.second,
            fixed.microsecond,
            fixed.tzinfo,
            fold=fixed.fold,
        )


def run_as(
    run: Callable[[Sequence[str]], int],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    api: int = 33,
) -> Result:
    """Run `argv` with the parser of one program on a fresh fake device."""
    clock = Clock()
    fake_time = SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep)
    monkeypatch.setattr(device_pin, "time", fake_time)
    monkeypatch.setattr(device_state, "time", fake_time)
    monkeypatch.setattr(cli_commands, "datetime", FrozenDatetime)
    with FakeAdbServer() as server:
        FakeAndroid(
            server,
            SERIAL,
            SCREENS,
            start="launcher",
            extra_packages=(MISSING,),
            api=api,
            vibrator=True,
        )
        code = run(["--adb-server", server.address, *argv])
        commands = list(server.commands)
        assert not server.protocol_errors, server.protocol_errors
        assert not server.handler_errors, server.handler_errors
        assert not server.unexpected, server.unexpected
    captured = capsys.readouterr()
    return code, captured.out, captured.err, commands


def both(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    api: int = 33,
) -> Result:
    """Return the result of `argv` as stateset."""
    return run_as(cli.run, capsys, monkeypatch, argv, api=api)


def test_launch_success(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["launch", SHOP])
    assert (code, out, err) == (0, f"launched {SHOP}\n", "")
    assert commands


def test_launch_usage_error(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["launch", "not a package"])
    assert (code, out) == (2, "")
    assert err.startswith("stateset: error: ")
    assert commands == []


def test_launch_usage_error_json(capsys, monkeypatch):
    code, out, err, _ = both(capsys, monkeypatch, ["launch", "x", "--json"])
    assert (code, err) == (2, "")
    assert json.loads(out)["error"]["code"] == "usage_error"


def test_launch_device_error(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["launch", MISSING])
    assert (code, out) == (15, "")
    assert err.startswith("stateset: error: ")
    assert commands


def test_launch_device_error_json(capsys, monkeypatch):
    code, out, err, _ = both(capsys, monkeypatch, ["launch", MISSING, "--json"])
    assert (code, err) == (15, "")
    assert json.loads(out)["error"]["code"] == "launch_failed"


def test_launch_options_before_and_after_the_command(capsys, monkeypatch):
    argv = ["--json", "-s", SERIAL, "launch", SHOP, "--restart", "--timeout", "5"]
    code, out, err, _ = both(capsys, monkeypatch, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)["restart"] is True
    assert same_instant(json.loads(out)["captured_at"], FROZEN)


def test_vibrate_success(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["vibrate", "--ms", "200"])
    assert (code, err) == (0, "")
    assert out.startswith("sent a 200 ms vibration")
    assert len(commands) == 1


def test_vibrate_success_json(capsys, monkeypatch):
    code, out, err, _ = both(capsys, monkeypatch, ["vibrate", "--json"])
    assert (code, err) == (0, "")
    assert json.loads(out)["action"] == "vibrate"


def test_vibrate_usage_error(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["vibrate", "--ms", "0"])
    assert (code, out) == (2, "")
    assert err.startswith("stateset: error: --ms needs an integer from 1 to 5000")
    assert commands == []


def test_vibrate_device_error(capsys, monkeypatch):
    code, out, err, commands = both(capsys, monkeypatch, ["vibrate"], api=26)
    assert (code, out) == (14, "")
    assert err.startswith("stateset: error: Android API 26 accepts at most 200 ms")
    assert len(commands) == 1


def test_vibrate_device_error_json(capsys, monkeypatch):
    code, out, err, _ = both(capsys, monkeypatch, ["vibrate", "--json"], api=26)
    assert (code, err) == (14, "")
    assert json.loads(out)["error"]["details"]["reason"] == "duration_over_limit"


def test_help_lists_only_launch_and_vibrate(capsys):
    assert cli.run(["--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: stateset ")
    assert "{launch,vibrate}" in out or "COMMAND" in out
    for name in ("launch", "vibrate"):
        assert f"\n    {name} " in out
    for name in ("tap", "swipe", "key", "type", "dump", "crawl", "devices", "tree"):
        assert f"\n    {name} " not in out


def test_each_command_has_its_help(capsys):
    for command in ("launch", "vibrate"):
        assert cli.run([command, "--help"]) == 0
        assert capsys.readouterr().out.startswith(f"usage: stateset {command} ")


def test_version_names_the_program(capsys):
    assert cli.run(["--version"]) == 0
    assert capsys.readouterr().out == f"stateset {__version__}\n"


@pytest.mark.parametrize("word", ["tap", "swipe", "key", "type", "dump", "crawl"])
def test_another_command_is_an_invalid_choice(capsys, word):
    code = cli.run([word])
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    # The wording of argparse's message differs between Python versions (the
    # choices are quoted from 3.13 on), so check the parts that matter.
    assert captured.err.startswith(
        f"stateset: error: argument COMMAND: invalid choice: {word!r}"
    )
    for allowed in ("launch", "vibrate"):
        assert allowed in captured.err
    assert captured.err.count("\n") == 1


def test_no_command_is_a_usage_error(capsys):
    code = cli.run([])
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    assert captured.err.startswith("stateset: error: ")


def test_the_entry_point_runs_the_stateset_parser(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["stateset", "tap"])
    with pytest.raises(SystemExit) as info:
        cli.main()
    assert info.value.code == 2
    assert "invalid choice: 'tap'" in capsys.readouterr().err
