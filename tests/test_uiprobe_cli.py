"""The commands that only ``uiprobe`` has: devices, dump, find, screenshot, diagnose.

Each case runs one command line as ``uiprobe`` on a fresh fake adb server and
device, in a fresh working folder, and returns what the other parity tests
compare (tests/stateset/test_stateset_cli.py, tests/uidrive/test_uidrive_cli.py,
tests/test_uicrawl_cli.py): stdout, stderr, the exit code, the commands, the
whole request log (transport selection included), the bytes on the wire, the
files pushed, the inputs the device took and every file the command wrote in
the working folder. The checks here pin what matters of each result; the
same cases, run on two versions of the source, compare the whole result. The
random name of the dump file is replaced by a fixed one, and the wall clock
is frozen (the places that read it for these commands are
`uiprobe.cli.commands` and `uiprobe.device.reads`). The top-level options of
the uiprobe program (``--version``, ``--help``, no command, an unknown one)
are run the same way.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, tzinfo
from typing import TYPE_CHECKING, Self

import pytest

from tests.adbwire.fake_adb_server import FakeAdbServer
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import __version__, cli
from uiprobe.cli import commands as cli_commands
from uiprobe.device import reads

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


Result = tuple[int, str, str, list[tuple[str, str]], list[str]]
Trace = tuple[list[str], bytes, list[tuple[str, str, int, bytes, tuple[int, ...]]]]
Files = dict[str, bytes]

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
FIELD = f"{SHOP}:id/query"
SCREENS = (
    Screen(
        "main",
        f"{SHOP}/.Main",
        (
            El(
                (10, 100, 300, 160),
                hint="Search",
                rid=FIELD,
                cls="android.widget.EditText",
                focusable=True,
                focused=True,
            ),
            El((10, 10, 300, 60), text="Title", desc="The title"),
            El((10, 200, 300, 260), text="Buy", go="secret"),
        ),
    ),
    Screen("secret", f"{SHOP}/.Secret", (El((0, 0, 320, 640)),), protected=True),
)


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
    """The wall clock the commands print or record, always one value."""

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


def anonymous(text: str) -> str:
    """Replace the random name of the dump file."""
    return re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", text)


def snapshot(folder: Path) -> Files:
    """Return every file under `folder` by relative name, with its bytes."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def run_as(
    run: Callable[[Sequence[str]], int],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    where: Path,
    argv: list[str],
    *,
    start: str = "main",
    api: int = 36,
    seed: Files | None = None,
    with_device: bool = True,
) -> tuple[Result, Trace, Files]:
    """Run `argv` with the parser of one program on a fresh fake device.

    The working folder is `where`, with the files of `seed` in it. Without
    `with_device` no ``--adb-server`` is put before `argv`.
    """
    monkeypatch.setattr(cli_commands, "datetime", FrozenDatetime)
    monkeypatch.setattr(reads, "datetime", FrozenDatetime)
    where.mkdir(parents=True)
    monkeypatch.chdir(where)
    for name, data in (seed or {}).items():
        (where / name).write_bytes(data)
    before = snapshot(where)
    with FakeAdbServer() as server:
        android = FakeAndroid(
            server, SERIAL, SCREENS, start=start, api=api, transport_id=7
        )
        device_options = ["--adb-server", server.address] if with_device else []
        code = run([*device_options, *argv])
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
    after = snapshot(where)
    written = {name: data for name, data in after.items() if before.get(name) != data}
    return (code, captured.out, captured.err, commands, inputs), trace, written


def uiprobe(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argv: list[str],
    *,
    start: str = "main",
    api: int = 36,
    seed: Files | None = None,
    with_device: bool = True,
) -> tuple[Result, Files]:
    """Return the result of `argv` as uiprobe, and the files it wrote."""
    result, _, written = run_as(
        cli.run,
        capsys,
        monkeypatch,
        tmp_path / "uiprobe",
        argv,
        start=start,
        api=api,
        seed=seed,
        with_device=with_device,
    )
    return result, written


def error_code(out: str) -> str:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]["code"]


# --- devices ---


def test_devices(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, inputs), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["devices"]
    )
    assert (code, err, inputs) == (0, "", [])
    assert out.splitlines()[0].split() == ["SERIAL", "STATE", "MODEL"]
    assert SERIAL in out
    assert commands == []


def test_devices_json(capsys, monkeypatch, tmp_path):
    (code, out, err, _, inputs), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["devices", "--json"]
    )
    assert (code, err, inputs) == (0, "", [])
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.devices/1"
    assert [entry["serial"] for entry in payload["devices"]] == [SERIAL]


def test_devices_usage_error(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["devices", "--brief"]
    )
    assert (code, out, commands) == (2, "", [])
    assert err.startswith("uiprobe: error: unrecognized arguments: --brief")


# --- dump ---


def test_dump(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, inputs), written = uiprobe(
        capsys, monkeypatch, tmp_path, ["dump"]
    )
    assert (code, err, inputs, written) == (0, "", [], {})
    assert "Title" in out
    assert any("uiautomator dump" in command for _, command in commands)


def test_dump_json(capsys, monkeypatch, tmp_path):
    (code, out, err, _, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["dump", "--json"]
    )
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.screen/1"
    assert same_instant(payload["captured_at"], FROZEN)


def test_dump_brief(capsys, monkeypatch, tmp_path):
    (code, out, err, _, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["dump", "--brief"]
    )
    assert (code, err) == (0, "")
    assert "Title" in out


def test_dump_brief_with_json_is_refused(capsys, monkeypatch, tmp_path):
    argv = ["dump", "--brief", "--json"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err, commands) == (2, "", [])
    assert error_code(out) == "usage_error"


def test_dump_of_a_device_that_is_not_there(capsys, monkeypatch, tmp_path):
    argv = ["-s", "emulator-5556", "dump"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, out, commands) == (4, "", [])
    assert err.startswith("uiprobe: error: ")


def test_dump_of_a_device_that_is_not_there_json(capsys, monkeypatch, tmp_path):
    argv = ["-s", "emulator-5556", "dump", "--json"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (4, "")
    assert error_code(out) == "device_not_found"


def test_dump_with_two_serials_is_refused(capsys, monkeypatch, tmp_path):
    argv = ["-s", SERIAL, "dump", "-s", SERIAL]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, out, commands) == (2, "", [])
    assert err == "uiprobe: error: --serial may be given only once\n"


def test_dump_with_the_device_options_after_the_command(capsys, monkeypatch, tmp_path):
    argv = ["dump", "-s", SERIAL, "--json"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)["device"]["serial"] == SERIAL


# --- find ---


def test_find_by_text(capsys, monkeypatch, tmp_path):
    argv = ["find", "--text", "Title"]
    (code, out, err, _, inputs), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err, inputs) == (0, "", [])
    assert "Title" in out


def test_find_by_id_json(capsys, monkeypatch, tmp_path):
    argv = ["find", "--id", "query", "--json"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.find/1"
    assert payload["total"] == 1


def test_find_by_description(capsys, monkeypatch, tmp_path):
    argv = ["find", "--desc", "The title", "--json"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)["total"] == 1


def test_find_with_no_match(capsys, monkeypatch, tmp_path):
    argv = ["find", "--text", "Nothing"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert out


def test_find_without_a_criterion(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, ["find"])
    assert (code, out, commands) == (2, "", [])
    assert err.startswith("uiprobe: error: ")


# --- screenshot ---


def test_screenshot(capsys, monkeypatch, tmp_path):
    argv = ["screenshot", "-o", "shot.png"]
    (code, out, err, _, inputs), written = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err, inputs) == (0, "", [])
    assert "shot.png" in out
    assert list(written) == ["shot.png"]
    assert written["shot.png"].startswith(b"\x89PNG\r\n\x1a\n")


def test_screenshot_json(capsys, monkeypatch, tmp_path):
    argv = ["screenshot", "--json", "--output", "shot.png"]
    (code, out, err, _, _), written = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)["schema"] == "uiprobe.screenshot/1"
    assert list(written) == ["shot.png"]


def test_screenshot_never_overwrites(capsys, monkeypatch, tmp_path):
    argv = ["screenshot", "-o", "shot.png"]
    seed = {"shot.png": b"mine"}
    (code, out, err, commands, _), written = uiprobe(
        capsys, monkeypatch, tmp_path, argv, seed=seed
    )
    assert (code, out, commands, written) == (2, "", [], {})
    assert err.startswith("uiprobe: error: ")


def test_screenshot_without_a_path(capsys, monkeypatch, tmp_path):
    argv = ["screenshot"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, out, commands) == (2, "", [])
    assert "-o/--output" in err


def test_screenshot_of_a_screen_that_forbids_it(capsys, monkeypatch, tmp_path):
    argv = ["screenshot", "-o", "shot.png", "--json"]
    (code, out, err, _, _), written = uiprobe(
        capsys, monkeypatch, tmp_path, argv, start="secret", api=24
    )
    assert (code, err, written) == (16, "", {})
    assert error_code(out) == "screenshot_failed"


# --- diagnose ---


def test_diagnose_tap_window(capsys, monkeypatch, tmp_path):
    argv = ["diagnose", "tap-window"]
    (code, out, err, commands, inputs), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err, inputs) == (0, "", [])
    assert out
    assert any(command == "dumpsys input" for _, command in commands)


def test_diagnose_tap_window_json(capsys, monkeypatch, tmp_path):
    argv = ["diagnose", "tap-window", "--json"]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)


def test_diagnose_tap_window_for_a_package(capsys, monkeypatch, tmp_path):
    argv = ["diagnose", "tap-window", "--package", SHOP, "--json"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert json.loads(out)
    assert any(command == f"dumpsys package {SHOP}" for _, command in commands)


def test_diagnose_tap_window_with_the_device_text(capsys, monkeypatch, tmp_path):
    argv = ["diagnose", "tap-window", "--show-device-text", "--package", SHOP]
    (code, out, err, _, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err) == (0, "")
    assert out


def test_diagnose_refuses_a_package_without_showing_it(capsys, monkeypatch, tmp_path):
    argv = ["diagnose", "tap-window", "--package", "not.valid-name"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, out, commands) == (2, "", [])
    assert "not.valid-name" not in err
    assert err.startswith("uiprobe: error: --package is not a valid package name")


def test_diagnose_hides_arguments_it_cannot_read(capsys, monkeypatch, tmp_path):
    argv = ["--ser", "secret-serial", "diagnose", "tap-window"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, out, commands) == (2, "", [])
    assert "secret-serial" not in err
    assert err.startswith("uiprobe: error: the arguments of diagnose could not")


def test_diagnose_of_a_device_that_is_not_there(capsys, monkeypatch, tmp_path):
    argv = ["-s", "emulator-5556", "diagnose", "tap-window", "--json"]
    (code, out, err, commands, _), _ = uiprobe(capsys, monkeypatch, tmp_path, argv)
    assert (code, err, commands) == (4, "", [])
    assert error_code(out) == "device_not_found"
    assert "emulator-5556" not in out


# --- the uiprobe program itself ---


def test_version(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["--version"], with_device=False
    )
    assert (code, out, err, commands) == (0, f"uiprobe {__version__}\n", "", [])


@pytest.mark.parametrize(
    "argv",
    [
        ["--help"],
        ["dump", "--help"],
        ["diagnose", "tap-window", "--help"],
        ["screenshot", "--help"],
    ],
)
def test_help(capsys, monkeypatch, tmp_path, argv):
    (code, out, err, commands, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, argv, with_device=False
    )
    assert (code, err, commands) == (0, "", [])
    assert out.startswith("usage: uiprobe ")


@pytest.mark.parametrize("as_json", [False, True])
def test_no_command(capsys, monkeypatch, tmp_path, as_json):
    argv = ["--json"] if as_json else []
    (code, out, err, commands, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, argv, with_device=False
    )
    assert (code, commands) == (2, [])
    if as_json:
        assert (err, error_code(out)) == ("", "usage_error")
    else:
        assert (out, err.count("\n")) == ("", 1)
        assert err.startswith("uiprobe: error: ")


def test_an_unknown_command(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = uiprobe(
        capsys, monkeypatch, tmp_path, ["nosuch"]
    )
    assert (code, out, commands) == (2, "", [])
    assert err.startswith("uiprobe: error: argument COMMAND: invalid choice: 'nosuch'")
