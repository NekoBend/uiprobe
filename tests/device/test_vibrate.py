"""Tests for `Device.vibrate` and ``uiprobe vibrate``: one command per API level."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.fake_adb_server import Fail
from tests.fake_device import El, FakeAndroid, Screen, assert_no_resend_after_drop
from uiprobe import cli
from uiprobe.device import (
    _CHANGING_COMMANDS,
    DEFAULT_VIBRATE_MS,
    MAX_VIBRATE_MS,
    MIN_VIBRATE_API,
    Device,
)
from uiprobe.errors import InputFailedError

if TYPE_CHECKING:
    from tests.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SUFFIX = "; echo uiprobe-exit:$?"
SCREENS = (Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="A"),)),)

# The command for 500 ms at each API level; the help text of each form was
# read on an emulator of that level (cmd vibrator help at 26, 28 and 30, cmd
# vibrator_manager help at 31, 33, 35, 36 and 37).
EXPECTED = {
    26: "cmd vibrator vibrate 500 uiprobe",
    28: "cmd vibrator vibrate 500 uiprobe",
    30: "cmd vibrator vibrate 500 uiprobe",
    31: "cmd vibrator_manager synced -d uiprobe oneshot 500",
    32: "cmd vibrator_manager synced -d uiprobe oneshot 500",
    33: "cmd vibrator_manager synced -B -d uiprobe oneshot 500",
    35: "cmd vibrator_manager synced -B -d uiprobe oneshot 500",
    36: "cmd vibrator_manager synced -B -d uiprobe oneshot 500",
    37: "cmd vibrator_manager synced -B -d uiprobe oneshot 500",
}


def make_android(fake_adb: FakeAdbServer, api: int) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=api, vibrator=True)


def sent_commands(fake_adb: FakeAdbServer) -> list[str]:
    """The commands that are not the API level read."""
    return [c for _, _, c in fake_adb.commands if c != "getprop ro.build.version.sdk"]


def invoke(capsys, fake_adb: FakeAdbServer, *argv: str) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- the command per API level ---


@pytest.mark.parametrize(("api", "command"), list(EXPECTED.items()))
def test_one_command_for_the_api_level(fake_adb, api, command):
    android = make_android(fake_adb, api)
    device = Device(adb_server=fake_adb.address)
    assert device.vibrate() == command
    assert sent_commands(fake_adb) == [command + SUFFIX]
    assert [(i.kind, i.args) for i in android.inputs] == [("vibrate", ("500",))]
    assert fake_adb.unexpected == []


@pytest.mark.parametrize(("api", "command"), list(EXPECTED.items()))
def test_cli_prints_what_was_sent(capsys, fake_adb, api, command):
    make_android(fake_adb, api)
    code, out, err = invoke(capsys, fake_adb, "vibrate")
    assert (code, err) == (0, "")
    assert out == f"sent a 500 ms vibration: {command}\n"


def test_no_force_option_is_ever_sent(fake_adb):
    make_android(fake_adb, 37)
    Device(adb_server=fake_adb.address).vibrate(MAX_VIBRATE_MS)
    (command,) = sent_commands(fake_adb)
    assert "-f" not in command.split()


def test_api_24_is_refused_before_anything_is_sent(fake_adb):
    android = make_android(fake_adb, 24)
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(InputFailedError) as info:
        device.vibrate()
    assert info.value.exit_code == 14
    assert info.value.message == (
        "vibrate needs Android API 26 or later and this device has API 24;"
        " nothing was sent"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "unsupported_api_level",
        "api_level": 24,
    }
    assert sent_commands(fake_adb) == []
    assert android.inputs == []
    assert MIN_VIBRATE_API == 26


def test_cli_api_24_json(capsys, fake_adb):
    make_android(fake_adb, 24)
    code, out, err = invoke(capsys, fake_adb, "vibrate", "--json")
    assert (code, err) == (14, "")
    error = json.loads(out)["error"]
    assert error["code"] == "input_failed"
    assert error["details"]["reason"] == "unsupported_api_level"
    assert sent_commands(fake_adb) == []


def test_cli_api_24_text(capsys, fake_adb):
    make_android(fake_adb, 24)
    code, out, err = invoke(capsys, fake_adb, "vibrate")
    assert (code, out) == (14, "")
    assert err == (
        "uiprobe: error: vibrate needs Android API 26 or later and this device"
        " has API 24; nothing was sent\n"
    )


@pytest.mark.parametrize("value", ["", "abc", "-1", "99999999999"])
def test_an_unreadable_api_level_sends_nothing(fake_adb, value):
    android = make_android(fake_adb, 36)
    android.props["ro.build.version.sdk"] = value
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(InputFailedError) as info:
        device.vibrate()
    assert info.value.message == (
        "the device's API level could not be read; nothing was sent"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "api_level_unknown",
    }
    assert sent_commands(fake_adb) == []


def test_the_api_level_is_read_once_per_device(fake_adb):
    android = make_android(fake_adb, 33)
    device = Device(adb_server=fake_adb.address)
    device.vibrate(100)
    device.vibrate(200)
    reads = [c for _, _, c in fake_adb.commands if c.startswith("getprop")]
    assert reads == ["getprop ro.build.version.sdk"]
    assert [i.args for i in android.inputs] == [("100",), ("200",)]


def test_the_vibrate_commands_change_the_device():
    # So they go out only on a proven pin, never after a renumbered transport.
    for command in set(EXPECTED.values()):
        assert (command + SUFFIX).startswith(_CHANGING_COMMANDS)


# --- duration ---


@pytest.mark.parametrize("ms", [1, 4999, MAX_VIBRATE_MS])
def test_the_duration_is_sent_as_given(fake_adb, ms):
    make_android(fake_adb, 30)
    sent = Device(adb_server=fake_adb.address).vibrate(ms)
    assert sent == f"cmd vibrator vibrate {ms} uiprobe"


@pytest.mark.parametrize(
    ("ms", "error"),
    [
        (0, ValueError),
        (-1, ValueError),
        (MAX_VIBRATE_MS + 1, ValueError),
        (True, TypeError),
        (1.0, TypeError),
        ("500", TypeError),
    ],
)
def test_a_bad_duration_raises_before_the_server_is_contacted(fake_adb, ms, error):
    make_android(fake_adb, 36)
    device = Device(adb_server=fake_adb.address)
    before = list(fake_adb.requests)
    with pytest.raises(error):
        device.vibrate(ms)
    assert fake_adb.requests == before


@pytest.mark.parametrize("value", ["1", "5000", "0500"])
def test_cli_ms_in_range(capsys, fake_adb, value):
    make_android(fake_adb, 31)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--ms", value)
    ms = int(value)
    assert (code, out) == (
        0,
        f"sent a {ms} ms vibration: cmd vibrator_manager synced -d uiprobe"
        f" oneshot {ms}\n",
    )


@pytest.mark.parametrize(
    "value", ["0", "5001", "10000", "-5", "1.5", "abc", "", "\u0665"]
)
def test_cli_ms_out_of_range_is_a_usage_error(capsys, fake_adb, value):
    android = make_android(fake_adb, 36)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", f"--ms={value}", "--json")
    assert code == 2
    error = json.loads(out)["error"]
    assert error["code"] == "usage_error"
    assert error["message"] == f"--ms needs an integer from 1 to 5000, not {value!r}"
    assert fake_adb.requests == []
    assert android.inputs == []


def test_cli_default_duration(capsys, fake_adb):
    make_android(fake_adb, 26)
    assert invoke(capsys, fake_adb, "vibrate")[0] == 0
    assert sent_commands(fake_adb) == [
        f"cmd vibrator vibrate {DEFAULT_VIBRATE_MS} uiprobe" + SUFFIX
    ]


# --- JSON ---


def test_cli_json(capsys, fake_adb):
    make_android(fake_adb, 33)
    code, out, err = invoke(capsys, fake_adb, "vibrate", "--ms", "1200", "--json")
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "schema": "uiprobe.action/1",
        "action": "vibrate",
        "duration_ms": 1200,
        "api_level": 33,
        "command": "cmd vibrator_manager synced -B -d uiprobe oneshot 1200",
        "device": {"serial": SERIAL},
    }


def test_cli_json_before_the_command(capsys, fake_adb):
    make_android(fake_adb, 26)
    code, out, _ = invoke(capsys, fake_adb, "--json", "-s", SERIAL, "vibrate")
    assert code == 0
    assert json.loads(out)["command"] == "cmd vibrator vibrate 500 uiprobe"


# --- failures on the device ---


def test_exit_status_failure(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.answer_input(status=255, output="Error: boom\n")
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 14
    error = json.loads(out)["error"]
    assert error == {
        "code": "input_failed",
        "message": "the vibrate command failed on the device with exit status 255",
        "details": {
            "command": "vibrate",
            "duration_ms": 500,
            "api_level": 36,
            "reason": "exit_status",
            "exit_status": 255,
            "output": "Error: boom",
        },
    }
    assert len(android.inputs) == 1


def test_missing_marker(fake_adb):
    android = make_android(fake_adb, 30)
    android.answer_input(marker=False)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        "the device did not report an exit status for the vibrate command"
    )
    assert info.value.details["reason"] == "no_exit_status"


def test_other_output_with_status_zero(fake_adb):
    android = make_android(fake_adb, 31)
    android.answer_input(output="Vibrating\n")
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        "the vibrate command printed a line other than the exit status marker"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "api_level": 31,
        "reason": "unexpected_output",
        "output": "Vibrating",
    }


def test_a_missing_service_is_a_failure(fake_adb):
    # A device whose API level reads 30 but that has only vibrator_manager.
    android = make_android(fake_adb, 31)
    android.props["ro.build.version.sdk"] = "30"
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "api_level": 30,
        "reason": "exit_status",
        "exit_status": 20,
        "output": "cmd: Can't find service: vibrator",
    }
    assert android.inputs == []


def test_status_zero_with_the_api_24_answer_is_not_a_success(fake_adb):
    # API 24 answers any cmd vibrator with this line and exit status 0.
    android = make_android(fake_adb, 24)
    android.props["ro.build.version.sdk"] = "26"
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details["reason"] == "unexpected_output"
    assert info.value.details["output"] == "No shell command implementation."


def test_never_resent_after_a_drop(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.drop_after_input(1)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 10
    assert json.loads(out)["error"]["code"] == "adb_error"
    assert len(android.inputs) == 1
    assert_no_resend_after_drop(android, fake_adb)


def test_a_failed_api_level_read_is_reported_as_itself(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.override("getprop ro.build.version.sdk", Fail("closed"))
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 10
    assert json.loads(out)["error"]["code"] == "adb_error"
    assert sent_commands(fake_adb) == []
    assert android.inputs == []


# --- help ---


def test_help_says_what_is_sent_and_what_exit_0_means(capsys):
    assert cli.run(["vibrate", "--help"]) == 0
    text = " ".join(capsys.readouterr().out.split())
    for part in (
        "device send of its own kind",
        "cmd vibrator vibrate MS uiprobe on API 26 to 30",
        "cmd vibrator_manager synced -d uiprobe oneshot MS on API 31 and 32",
        "cmd vibrator_manager synced -B -d uiprobe oneshot MS from API 33",
        "It never sends -f",
        "silent mode, Do Not Disturb and the vibration settings",
        "Exit 0 does not prove that the device vibrated",
        "Below API 26",
        "sent once and never resent",
        "1 to 5000 (default 500)",
    ):
        assert part in text, part


def test_the_top_help_lists_vibrate(capsys):
    assert cli.run(["--help"]) == 0
    assert "vibrate" in capsys.readouterr().out
