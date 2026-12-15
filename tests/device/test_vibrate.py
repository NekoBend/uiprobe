"""Tests for `Device.vibrate` and ``uiprobe vibrate``: one request per vibration.

The device reads its API level and chooses the form in the same shell request,
so every test checks the whole ordered command log the fake server received.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from adbwire.errors import InputFailedError
from adbwire.pin import _FIXED_FLOOR as _CHANGING_COMMANDS
from stateset import (
    DEFAULT_VIBRATE_MS,
    MAX_VIBRATE_MS,
    MIN_VIBRATE_API,
    Device,
    VibrateResult,
    cli,
)
from stateset.vibrate import _vibrate_script
from tests.adbwire.fake_adb_server import Fail
from tests.fake_device import El, FakeAndroid, Screen, assert_no_resend_after_drop
from uiprobe._clishared import EXIT_CODES

if TYPE_CHECKING:
    from tests.adbwire.conftest import LocalShell
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SCREENS = (Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="A"),)),)
OLD = "cmd vibrator vibrate {} com.android.shell"
MANAGER = "cmd vibrator_manager synced -d uiprobe oneshot {}"
BACKGROUND = "cmd vibrator_manager synced -B -d uiprobe oneshot {}"

# The vibrate command each API level runs. The help text was captured on
# emulators at 24, 26, 28, 30, 31, 33, 35, 36 and 37. 27, 29 and 34 lie
# between captures with the same syntax on both sides; 25 (between 24, which
# has no vibrate command, and 26) and 32 (between 31, without -B, and 33) lie
# where the syntax changes, and the script gives them the form of the level
# below (none for 25, no -B for 32), which is not captured.
EXPECTED = {
    26: OLD,
    27: OLD,
    28: OLD,
    29: OLD,
    30: OLD,
    31: MANAGER,
    32: MANAGER,
    33: BACKGROUND,
    34: BACKGROUND,
    35: BACKGROUND,
    36: BACKGROUND,
    37: BACKGROUND,
}


def script(ms: int = DEFAULT_VIBRATE_MS) -> str:
    """The one request, from the fake's own typed-out copy of the script."""
    return FakeAndroid.vibrate_request(ms)


def make_android(fake_adb: FakeAdbServer, api: int) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=api, vibrator=True)


def log(fake_adb: FakeAdbServer) -> list[tuple[str, str, str]]:
    return list(fake_adb.commands)


def one_request(ms: int = DEFAULT_VIBRATE_MS) -> list[tuple[str, str, str]]:
    return [(SERIAL, "shell", script(ms))]


def invoke(capsys, fake_adb: FakeAdbServer, *argv: str) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_script_is_the_typed_out_one():
    for ms in (1, 200, 201, 500, 4999, MAX_VIBRATE_MS):
        assert _vibrate_script(ms) == script(ms)
        assert FakeAndroid.VIBRATE_SCRIPT.fullmatch(_vibrate_script(ms))
        assert "-f" not in _vibrate_script(ms).split()


def test_the_script_is_a_request_that_changes_the_device():
    # So that it goes out only on a proven pin, never after a renumbered one.
    assert _vibrate_script(500).startswith(_CHANGING_COMMANDS)


# --- the command per API level ---


def longest(api: int) -> int:
    """A duration the level runs: 200 ms at API 26 to 28 (their limit), else 500."""
    return 200 if api <= 28 else 500


@pytest.mark.parametrize(("api", "form"), list(EXPECTED.items()))
def test_one_request_runs_the_form_of_the_level(fake_adb, api, form):
    android = make_android(fake_adb, api)
    ms = longest(api)
    result = Device(adb_server=fake_adb.address).vibrate(ms)
    assert result == VibrateResult(api, form.format(ms))
    assert log(fake_adb) == one_request(ms)
    # What the fake ran, word for word, not what uiprobe reports.
    ran = [(i.kind, i.args) for i in android.inputs]
    assert ran == [("vibrate", tuple(form.format(ms).split()))]
    assert fake_adb.unexpected == []


@pytest.mark.parametrize(("api", "form"), list(EXPECTED.items()))
def test_cli_prints_what_was_sent(capsys, fake_adb, api, form):
    make_android(fake_adb, api)
    ms = longest(api)
    code, out, err = invoke(capsys, fake_adb, "vibrate", "--ms", str(ms))
    assert (code, err) == (0, "")
    assert out == f"sent a {ms} ms vibration (API {api}): {form.format(ms)}\n"
    assert log(fake_adb) == one_request(ms)


@pytest.mark.parametrize("api", [26, 27, 28])
@pytest.mark.parametrize("ms", [201, DEFAULT_VIBRATE_MS, MAX_VIBRATE_MS])
def test_api_26_to_28_refuse_more_than_200_ms_on_the_device(fake_adb, api, ms):
    android = make_android(fake_adb, api)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate(ms)
    assert EXIT_CODES[info.value.code] == 14
    assert info.value.message == (
        f"Android API {api} accepts at most 200 ms for a shell vibration and"
        f" {ms} ms was asked; no vibration command ran"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": ms,
        "reason": "duration_over_limit",
        "api_level": api,
        "max_duration_ms": 200,
    }
    assert log(fake_adb) == one_request(ms)
    assert android.inputs == []


def test_a_service_that_limits_refuses_what_its_level_line_allows(fake_adb):
    # The device names API 29, but its vibrator service is the API 28 one:
    # the service refuses 201 ms, and nothing is recorded as vibrated.
    android = make_android(fake_adb, 28)
    android.props["ro.build.version.sdk"] = "29"
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate(201)
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 201,
        "api_level": 29,
        "exit_status": 255,
        "reason": "exit_status",
        "output": "Exception occurred while executing:\n"
        "java.lang.IllegalArgumentException: maximum duration is 200",
    }
    assert android.inputs == []
    assert log(fake_adb) == one_request(201)


@pytest.mark.parametrize("api", [29, 30])
def test_api_29_and_30_have_no_limit(fake_adb, api):
    android = make_android(fake_adb, api)
    sent = Device(adb_server=fake_adb.address).vibrate(201)
    assert sent == VibrateResult(api, OLD.format(201))
    assert [i.args for i in android.inputs] == [tuple(OLD.format(201).split())]


def test_cli_the_default_is_refused_on_api_26(capsys, fake_adb):
    make_android(fake_adb, 26)
    code, out, err = invoke(capsys, fake_adb, "vibrate")
    assert (code, out) == (14, "")
    assert err == (
        "stateset: error: Android API 26 accepts at most 200 ms for a shell"
        " vibration and 500 ms was asked; no vibration command ran\n"
    )
    code, out, err = invoke(capsys, fake_adb, "vibrate", "--json")
    assert (code, err) == (14, "")
    error = json.loads(out)["error"]
    assert error["code"] == "input_failed"
    assert error["details"] == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "duration_over_limit",
        "api_level": 26,
        "max_duration_ms": 200,
    }
    assert log(fake_adb) == one_request() * 2


def test_dnd_on_api_27_to_30_is_other_output(fake_adb):
    # API 27 to 30 print this line (the rest of it is not modelled) and exit
    # with 0 without vibrating while Do Not Disturb is on.
    android = make_android(fake_adb, 28)
    android.answer_input(output="Ignoring because device is on DND mode\n")
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate(200)
    assert EXIT_CODES[info.value.code] == 14
    assert info.value.message == (
        "the vibrate command printed a line other than the exit status marker"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 200,
        "api_level": 28,
        "reason": "unexpected_output",
        "output": "Ignoring because device is on DND mode",
    }


@pytest.mark.parametrize("api", [24, 25])
def test_below_api_26_no_vibration_command_runs(fake_adb, api):
    android = make_android(fake_adb, api)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert EXIT_CODES[info.value.code] == 14
    assert info.value.message == (
        f"vibrate needs Android API 26 or later and this device has API {api};"
        " no vibration command ran"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "unsupported_api_level",
        "api_level": api,
    }
    assert log(fake_adb) == one_request()
    assert android.inputs == []
    assert MIN_VIBRATE_API == 26


def test_cli_api_24_json_and_text(capsys, fake_adb):
    make_android(fake_adb, 24)
    code, out, err = invoke(capsys, fake_adb, "vibrate", "--json")
    assert (code, err) == (14, "")
    error = json.loads(out)["error"]
    assert error["code"] == "input_failed"
    assert error["details"]["reason"] == "unsupported_api_level"
    code, out, err = invoke(capsys, fake_adb, "vibrate")
    assert (code, out) == (14, "")
    assert err == (
        "stateset: error: vibrate needs Android API 26 or later and this device"
        " has API 24; no vibration command ran\n"
    )
    assert log(fake_adb) == one_request() * 2


@pytest.mark.parametrize(
    "value",
    # getprop prints each with one line feed after it; "33\n" is printed as
    # 33 and two line feeds, which a plain $(getprop ...) would cut to 33.
    ["", "abc", "05", "036", "1000", "3 3", "$(reboot)", "33\n", "\n33", "33\r"],
)
def test_a_value_that_is_not_canonical_0_to_999_runs_nothing(fake_adb, value):
    android = make_android(fake_adb, 36)
    android.props["ro.build.version.sdk"] = value
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        "the device's API level could not be read as a number; no vibration command ran"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "api_level_unknown",
    }
    assert log(fake_adb) == one_request()
    assert android.inputs == []


@pytest.mark.parametrize(
    ("printed", "status"),
    [
        ("33", 0),  # no line feed at the end
        ("33", 1),
        ("33\n", 1),  # a failed getprop, even with a whole line
        ("33\n", 127),
        ("33\n\n", 0),
        ("", 0),
    ],
)
def test_a_level_without_a_whole_line_and_status_0_runs_nothing(
    fake_adb, printed, status
):
    android = make_android(fake_adb, 33)
    android.sdk_getprop = (printed, status)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "reason": "api_level_unknown",
    }
    assert log(fake_adb) == one_request()
    assert android.inputs == []


def test_a_level_with_one_line_feed_and_status_0_is_used(fake_adb):
    android = make_android(fake_adb, 33)
    android.sdk_getprop = ("33\n", 0)
    sent = Device(adb_server=fake_adb.address).vibrate()
    assert sent == VibrateResult(33, BACKGROUND.format(500))
    assert log(fake_adb) == one_request()


# --- the generated script in a real shell ---

UNKNOWN = b"uiprobe-vibrate:unknown_api\n"


def _octal(text: str) -> str:
    """`text` in UTF-8 as printf escapes, one per byte, so a stand-in prints
    those bytes exactly."""
    return "".join(f"\\{byte:03o}" for byte in text.encode())


def run_in_sh(
    shell: LocalShell, printed: str, status: int, ms: int, noise: str = ""
) -> tuple[bytes, list[str]]:
    """Run the generated script for `ms` ms with ``/bin/sh -c``, as the adb shell
    service runs a command; return its output and the ``cmd`` runs.

    The script is first checked against the fake's typed-out request for
    `ms`, and only that checked text runs. Its error output joins its standard
    output, as in the reply of the ``shell:`` service. The only programs it can
    find are two stand-ins in the fixture's directory: ``getprop`` writes `noise` to its
    error output, prints `printed` and exits with `status`; ``cmd`` writes its
    arguments, each in brackets, as one line of a log, and exits with 0.
    """
    directory = shell.directory
    log_file = directory.parent / "cmd.log"
    stand_ins = {
        "getprop": (
            '[ "$*" = ro.build.version.sdk ] || exit 99\n'
            f"printf '{_octal(noise)}' >&2\n"
            f"printf '{_octal(printed)}'\nexit {status}\n"
        ),
        "cmd": f"printf '[%s]' \"$@\" >> {shlex.quote(str(log_file))}\n"
        f"echo >> {shlex.quote(str(log_file))}\n",
    }
    for name, body in stand_ins.items():
        path = directory / name
        path.write_text("#!/bin/sh\n" + body, encoding="ascii")
        path.chmod(0o755)
    checked = _vibrate_script(ms)
    assert checked == FakeAndroid.vibrate_request(ms)
    done = subprocess.run(
        shell.allow(checked),
        env={"PATH": str(directory)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=30,
    )
    assert done.returncode == 0
    runs = (
        log_file.read_text(encoding="ascii").splitlines() if log_file.exists() else []
    )
    return done.stdout, runs


def ran(form: str, ms: int = 500) -> list[str]:
    """The ``cmd`` log line of `form` for `ms` ms (without ``cmd``)."""
    return ["".join(f"[{word}]" for word in form.format(ms).split()[1:])]


OVER = b"uiprobe-vibrate:duration_over_limit\n"


@pytest.mark.skipif(sys.platform == "win32", reason="runs /bin/sh")
@pytest.mark.parametrize(
    ("printed", "status", "ms", "output", "runs"),
    [
        ("33\n", 0, 500, b"uiprobe-api:33\nuiprobe-exit:0\n", ran(BACKGROUND)),
        # API 26 to 28 vibrate for at most 200 ms; 29 and 30 have no limit.
        ("26\n", 0, 200, b"uiprobe-api:26\nuiprobe-exit:0\n", ran(OLD, 200)),
        ("28\n", 0, 200, b"uiprobe-api:28\nuiprobe-exit:0\n", ran(OLD, 200)),
        ("26\n", 0, 201, b"uiprobe-api:26\n" + OVER, []),
        ("28\n", 0, 201, b"uiprobe-api:28\n" + OVER, []),
        ("28\n", 0, 500, b"uiprobe-api:28\n" + OVER, []),
        ("29\n", 0, 201, b"uiprobe-api:29\nuiprobe-exit:0\n", ran(OLD, 201)),
        ("30\n", 0, 500, b"uiprobe-api:30\nuiprobe-exit:0\n", ran(OLD)),
        ("31\n", 0, 500, b"uiprobe-api:31\nuiprobe-exit:0\n", ran(MANAGER)),
        ("32\n", 0, 500, b"uiprobe-api:32\nuiprobe-exit:0\n", ran(MANAGER)),
        ("99\n", 0, 500, b"uiprobe-api:99\nuiprobe-exit:0\n", ran(BACKGROUND)),
        ("100\n", 0, 500, b"uiprobe-api:100\nuiprobe-exit:0\n", ran(BACKGROUND)),
        ("999\n", 0, 500, b"uiprobe-api:999\nuiprobe-exit:0\n", ran(BACKGROUND)),
        ("0\n", 0, 500, b"uiprobe-api:0\nuiprobe-vibrate:unsupported\n", []),
        ("25\n", 0, 500, b"uiprobe-api:25\nuiprobe-vibrate:unsupported\n", []),
        # A failed read, whether or not it printed a whole line.
        ("33", 1, 500, UNKNOWN, []),
        ("33\n", 1, 500, UNKNOWN, []),
        # No line feed at the end, or one too many.
        ("33", 0, 500, UNKNOWN, []),
        ("33\n\n", 0, 500, UNKNOWN, []),
        ("", 0, 500, UNKNOWN, []),
        ("1000\n", 0, 500, UNKNOWN, []),
        ("036\n", 0, 500, UNKNOWN, []),
        ("33\r\n", 0, 500, UNKNOWN, []),
    ],
)
@pytest.mark.parametrize("noise", ["", "getprop: failed\n"])
def test_the_generated_script_in_the_local_shell(
    local_sh, fake_adb, printed, status, ms, output, runs, noise
):
    # A getprop that writes to its error output, failing or not, adds nothing
    # to the reply.
    assert run_in_sh(local_sh, printed, status, ms, noise) == (output, runs)
    # The same reply, from the device, is read as the script means it.
    android = make_android(fake_adb, 33)
    android.override(re.compile(r"^nl="), output)
    device = Device(adb_server=fake_adb.address)
    if runs:
        level = int(output.split(b"\n")[0].removeprefix(b"uiprobe-api:"))
        assert device.vibrate(ms).api_level == level
    else:
        with pytest.raises(InputFailedError) as info:
            device.vibrate(ms)
        reasons = {
            UNKNOWN: "api_level_unknown",
            OVER: "duration_over_limit",
            b"uiprobe-vibrate:unsupported\n": "unsupported_api_level",
        }
        last = output[output.rfind(b"\n", 0, -1) + 1 :]
        assert info.value.details["reason"] == reasons[last]


@pytest.mark.skipif(sys.platform == "win32", reason="runs /bin/sh")
def test_a_noisy_failed_read_keeps_a_proven_pin(local_sh, fake_adb):
    # The reply of a getprop that wrote to its error output and failed, from
    # the local shell, reaches a pinned Device: the pin is not doubted, and
    # the next vibration goes out on it.
    output, runs = run_in_sh(local_sh, "33\n", 1, 500, noise="getprop: failed\n")
    assert (output, runs) == (UNKNOWN, [])
    FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="main", api=33, vibrator=True, transport_id=7
    )
    replies = [output, b"uiprobe-api:33\nuiprobe-exit:0\n"]
    fake_adb.on_shell(SERIAL, re.compile(r"^nl="), lambda _: replies.pop(0), first=True)
    device = Device(adb_server=fake_adb.address, pin=True)
    epoch = device.pin_epoch
    with pytest.raises(InputFailedError) as info:
        device.vibrate()
    assert info.value.details["reason"] == "api_level_unknown"
    assert device.pin_epoch == epoch
    assert device.vibrate() == VibrateResult(33, BACKGROUND.format(500))
    assert device.pin_epoch == epoch
    vibrations = [r for r in fake_adb.requests if r.startswith("shell:nl=")]
    assert len(vibrations) == 2
    assert replies == []


# --- the level and the send are one request ---


def test_a_level_read_earlier_is_not_used(fake_adb):
    # The device behind the serial is replaced by an API 24 one after this
    # Device read API 33: the request still chooses on the device it reaches.
    android = make_android(fake_adb, 33)
    device = Device(adb_server=fake_adb.address)
    assert device.api_level() == 33
    android.api = 24
    android.props["ro.build.version.sdk"] = "24"
    with pytest.raises(InputFailedError) as info:
        device.vibrate()
    assert info.value.details["reason"] == "unsupported_api_level"
    assert info.value.details["api_level"] == 24
    assert log(fake_adb) == [
        (SERIAL, "shell", "getprop ro.build.version.sdk"),
        (SERIAL, "shell", script()),
    ]
    assert android.inputs == []


def test_a_same_serial_swap_between_two_calls_gets_its_own_form(fake_adb):
    android = make_android(fake_adb, 30)
    device = Device(adb_server=fake_adb.address)
    assert device.vibrate().command == OLD.format(500)
    android.api = 37
    android.props["ro.build.version.sdk"] = "37"
    assert device.vibrate() == VibrateResult(37, BACKGROUND.format(500))
    assert log(fake_adb) == one_request() * 2
    assert fake_adb.unexpected == []


def test_a_level_that_does_not_fit_the_services_fails(fake_adb):
    # The level reads 30, but the device has only vibrator_manager.
    android = make_android(fake_adb, 31)
    android.props["ro.build.version.sdk"] = "30"
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        "the vibrate command failed on the device with exit status 20"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "api_level": 30,
        "reason": "exit_status",
        "exit_status": 20,
        "output": "cmd: Can't find service: vibrator",
    }
    assert log(fake_adb) == one_request()
    assert android.inputs == []


# --- duration ---


@pytest.mark.parametrize("ms", [1, 4999, MAX_VIBRATE_MS])
def test_the_duration_is_sent_as_given(fake_adb, ms):
    android = make_android(fake_adb, 30)
    sent = Device(adb_server=fake_adb.address).vibrate(ms)
    assert sent == VibrateResult(30, OLD.format(ms))
    assert log(fake_adb) == one_request(ms)
    assert [i.args for i in android.inputs] == [tuple(OLD.format(ms).split())]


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
    assert log(fake_adb) == []


@pytest.mark.parametrize(
    ("value", "ms"), [("1", 1), ("5000", 5000), ("0500", 500), ("000001", 1)]
)
def test_cli_ms_in_range(capsys, fake_adb, value, ms):
    make_android(fake_adb, 31)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--ms", value)
    assert (code, out) == (
        0,
        f"sent a {ms} ms vibration (API 31): {MANAGER.format(ms)}\n",
    )
    assert log(fake_adb) == one_request(ms)


@pytest.mark.parametrize(
    "value", ["0", "0000", "5001", "10000", "-5", "1.5", "abc", "", "\u0665", " 5"]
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


def test_cli_a_long_ms_value_is_cut_in_the_message(capsys, fake_adb):
    make_android(fake_adb, 36)
    value = "9" * 60
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--ms", value, "--json")
    assert code == 2
    message = json.loads(out)["error"]["message"]
    assert message == f"--ms needs an integer from 1 to 5000, not {'9' * 40!r}..."
    assert fake_adb.requests == []


@pytest.mark.parametrize(
    "argv",
    [
        ["--ms", "5001", "--ms", "500"],
        ["--ms", "500", "--ms", "5001"],
        ["--ms", "abc", "--ms", "1"],
    ],
)
def test_cli_every_repeated_ms_is_checked_before_any_contact(capsys, fake_adb, argv):
    android = make_android(fake_adb, 36)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", *argv, "--json")
    assert code == 2
    assert json.loads(out)["error"]["code"] == "usage_error"
    assert fake_adb.requests == []
    assert android.inputs == []


def test_cli_the_last_of_several_good_ms_values_is_used(capsys, fake_adb):
    make_android(fake_adb, 26)
    code, _, _ = invoke(capsys, fake_adb, "vibrate", "--ms", "100", "--ms", "200")
    assert code == 0
    assert log(fake_adb) == one_request(200)


def test_cli_default_duration(capsys, fake_adb):
    make_android(fake_adb, 29)
    assert invoke(capsys, fake_adb, "vibrate")[0] == 0
    assert log(fake_adb) == one_request(DEFAULT_VIBRATE_MS)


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
    assert log(fake_adb) == one_request(1200)


def test_cli_json_before_the_command(capsys, fake_adb):
    make_android(fake_adb, 29)
    code, out, _ = invoke(capsys, fake_adb, "--json", "-s", SERIAL, "vibrate")
    assert code == 0
    assert json.loads(out)["command"] == "cmd vibrator vibrate 500 com.android.shell"
    assert log(fake_adb) == one_request()


# --- failures on the device ---


def test_exit_status_failure(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.answer_input(status=255, output="Error: boom\n")
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 14
    assert json.loads(out)["error"] == {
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
    assert log(fake_adb) == one_request()
    assert len(android.inputs) == 1


def test_missing_marker(fake_adb):
    android = make_android(fake_adb, 30)
    android.answer_input(marker=False)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        "the device did not report an exit status for the vibrate command"
    )
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 500,
        "api_level": 30,
        "reason": "no_exit_status",
    }
    assert log(fake_adb) == one_request()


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
    assert log(fake_adb) == one_request()


def test_a_blank_line_gives_no_output_detail(fake_adb):
    android = make_android(fake_adb, 31)
    android.answer_input(output="  \n")
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details["reason"] == "unexpected_output"
    assert "output" not in info.value.details
    assert log(fake_adb) == one_request()


@pytest.mark.parametrize(
    ("answer", "reason", "output"),
    [
        # None: no ``output`` in the details at all.
        (b"", "no_exit_status", None),
        (b"uiprobe-exit:0\n", "unexpected_output", "uiprobe-exit:0"),
        (b"sh: syntax error\n", "unexpected_output", "sh: syntax error"),
        (
            b"uiprobe-api:24\nuiprobe-exit:0\n",
            "unexpected_output",
            "uiprobe-api:24\nuiprobe-exit:0",
        ),
        (
            b"uiprobe-vibrate:unknown_api\nx\n",
            "unexpected_output",
            "uiprobe-vibrate:unknown_api\nx",
        ),
        # A level line the script cannot print (a leading zero).
        (
            b"uiprobe-api:036\nuiprobe-exit:0\n",
            "unexpected_output",
            "uiprobe-api:036\nuiprobe-exit:0",
        ),
        # Two CRs before the line feed: one is removed, the other stays.
        (
            b"uiprobe-api:36\r\r\nuiprobe-exit:0\n",
            "unexpected_output",
            "uiprobe-api:36\r\nuiprobe-exit:0",
        ),
        # An empty line first, a cut reply, an empty line after.
        (
            b"\nuiprobe-api:36\nuiprobe-exit:0\n",
            "unexpected_output",
            "uiprobe-api:36\nuiprobe-exit:0",
        ),
        (
            b"uiprobe-vibrate:unknown_api",
            "unexpected_output",
            "uiprobe-vibrate:unknown_api",
        ),
        (
            b"uiprobe-vibrate:unknown_api\n\n",
            "unexpected_output",
            "uiprobe-vibrate:unknown_api",
        ),
        (
            b"uiprobe-api:24\nuiprobe-vibrate:unsupported",
            "unexpected_output",
            "uiprobe-api:24\nuiprobe-vibrate:unsupported",
        ),
        (
            b"uiprobe-api:24\nuiprobe-vibrate:unsupported\n\n",
            "unexpected_output",
            "uiprobe-api:24\nuiprobe-vibrate:unsupported",
        ),
        # 500 ms at API 26: only the limit line can follow the level.
        (
            b"uiprobe-api:26\nuiprobe-vibrate:duration_over_limit",
            "unexpected_output",
            "uiprobe-api:26\nuiprobe-vibrate:duration_over_limit",
        ),
        (
            b"uiprobe-api:26\nuiprobe-vibrate:duration_over_limit\n\n",
            "unexpected_output",
            "uiprobe-api:26\nuiprobe-vibrate:duration_over_limit",
        ),
        (
            b"uiprobe-api:26\nuiprobe-exit:0\n",
            "unexpected_output",
            "uiprobe-api:26\nuiprobe-exit:0",
        ),
        (
            b"uiprobe-api:24\nuiprobe-vibrate:duration_over_limit\n",
            "unexpected_output",
            "uiprobe-api:24\nuiprobe-vibrate:duration_over_limit",
        ),
    ],
)
def test_output_without_the_script_shape_is_never_a_success(
    fake_adb, answer, reason, output
):
    android = make_android(fake_adb, 36)
    android.override(re.compile(r"^nl="), answer)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details["reason"] == reason
    assert "api_level" not in info.value.details
    assert info.value.details.get("output", None) == output
    if output is None:
        assert "output" not in info.value.details
    assert log(fake_adb) == one_request()


def test_ordinary_crlf_line_ends_are_read(fake_adb):
    android = make_android(fake_adb, 36)
    android.override(re.compile(r"^nl="), b"uiprobe-api:36\r\nuiprobe-exit:0\r\n")
    sent = Device(adb_server=fake_adb.address).vibrate()
    assert sent == VibrateResult(36, BACKGROUND.format(500))
    assert log(fake_adb) == one_request()


def test_the_limit_line_is_not_a_refusal_when_200_ms_was_asked(fake_adb):
    android = make_android(fake_adb, 26)
    reply = b"uiprobe-api:26\nuiprobe-vibrate:duration_over_limit\n"
    android.override(re.compile(r"^nl="), reply)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate(200)
    assert info.value.details == {
        "command": "vibrate",
        "duration_ms": 200,
        "api_level": 26,
        "reason": "unexpected_output",
        "output": "uiprobe-vibrate:duration_over_limit",
    }
    assert log(fake_adb) == one_request(200)


NO_STATUS = "the device did not report an exit status for the vibrate command"
OTHER_LINE = "the vibrate command printed a line other than the exit status marker"


@pytest.mark.parametrize(
    ("answer", "message", "output"),
    [
        # Cut before the last line feed: at EOF, or after a lone CR.
        (b"uiprobe-api:36\nuiprobe-exit:0", NO_STATUS, "uiprobe-exit:0"),
        (b"uiprobe-api:36\nuiprobe-exit:0\r", NO_STATUS, "uiprobe-exit:0"),
        (b"uiprobe-api:36\r\nuiprobe-exit:0\r", NO_STATUS, "uiprobe-exit:0"),
        (b"uiprobe-api:36\nuiprobe-exit:1", NO_STATUS, "uiprobe-exit:1"),
        (b"uiprobe-api:36\n", NO_STATUS, None),
        # Two CRs before the line feed: one is removed, the other stays.
        (b"uiprobe-api:36\nuiprobe-exit:0\r\r\n", OTHER_LINE, "uiprobe-exit:0"),
        (b"uiprobe-api:36\n\r\r\nuiprobe-exit:0\n", OTHER_LINE, None),
        # Empty lines: the last line must be the marker.
        (b"uiprobe-api:36\nuiprobe-exit:0\n\n", OTHER_LINE, "uiprobe-exit:0"),
        (b"uiprobe-api:36\n\nuiprobe-exit:0\n", OTHER_LINE, None),
        (b"uiprobe-api:36\r\nuiprobe-exit:0\r\n\r\n", OTHER_LINE, "uiprobe-exit:0"),
        (b"uiprobe-api:36\nuiprobe-exit:20\n\n", OTHER_LINE, "uiprobe-exit:20"),
        # Not a shell status (0 to 255, canonical digits).
        (b"uiprobe-api:36\nuiprobe-exit:256\n", OTHER_LINE, "uiprobe-exit:256"),
        (
            b"uiprobe-api:36\nuiprobe-exit:9999999999\n",
            OTHER_LINE,
            "uiprobe-exit:9999999999",
        ),
        (b"uiprobe-api:36\nuiprobe-exit:020\n", OTHER_LINE, "uiprobe-exit:020"),
        (b"uiprobe-api:36\nuiprobe-exit:\n", OTHER_LINE, "uiprobe-exit:"),
        # Text and no marker at the end.
        (b"uiprobe-api:36\nVibrating\n", OTHER_LINE, "Vibrating"),
        # The limit line where the script prints none.
        (
            b"uiprobe-api:36\nuiprobe-vibrate:duration_over_limit\n",
            OTHER_LINE,
            "uiprobe-vibrate:duration_over_limit",
        ),
    ],
)
def test_after_the_level_only_one_complete_marker_line_is_success(
    fake_adb, answer, message, output
):
    android = make_android(fake_adb, 36)
    android.override(re.compile(r"^nl="), answer)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == message
    reason = "no_exit_status" if message == NO_STATUS else "unexpected_output"
    expected = {"command": "vibrate", "duration_ms": 500, "api_level": 36}
    expected["reason"] = reason
    if output is not None:
        expected["output"] = output
    assert info.value.details == expected
    assert log(fake_adb) == one_request()


@pytest.mark.parametrize(
    ("answer", "status", "output"),
    [
        (b"uiprobe-api:36\nuiprobe-exit:255\n", 255, None),
        (b"uiprobe-api:36\r\nuiprobe-exit:1\r\n", 1, None),
        # The service's message before the marker, an empty line included.
        (
            b"uiprobe-api:36\n\nException occurred while executing:\n"
            b"java.lang.IllegalArgumentException: x\nuiprobe-exit:255\n",
            255,
            "Exception occurred while executing:\n"
            "java.lang.IllegalArgumentException: x",
        ),
    ],
)
def test_a_shell_status_on_the_last_line_is_an_exit_status(
    fake_adb, answer, status, output
):
    android = make_android(fake_adb, 36)
    android.override(re.compile(r"^nl="), answer)
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.message == (
        f"the vibrate command failed on the device with exit status {status}"
    )
    expected: dict[str, object] = {
        "command": "vibrate",
        "duration_ms": 500,
        "api_level": 36,
        "exit_status": status,
        "reason": "exit_status",
    }
    if output is not None:
        expected["output"] = output
    assert info.value.details == expected


@pytest.mark.parametrize("size", [65536, 65537, 1_000_000])
def test_a_reply_over_64_kib_is_not_read_further(fake_adb, size):
    android = make_android(fake_adb, 36)
    head = "uiprobe-api:36\n"
    answer = head + "x" * (size - len(head) - 1) + "\n"
    android.override(re.compile(r"^nl="), answer.encode())
    with pytest.raises(InputFailedError) as info:
        Device(adb_server=fake_adb.address).vibrate()
    assert info.value.details["reason"] == "unexpected_output"
    if size <= 65536:
        # Read: the last line is not the marker.
        assert info.value.details["api_level"] == 36
        assert info.value.details["output"] == "x" * 200
    else:
        assert info.value.details == {
            "command": "vibrate",
            "duration_ms": 500,
            "reason": "unexpected_output",
            "output": answer[:200],
        }
    assert log(fake_adb) == one_request()


def test_never_resent_after_a_drop(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.drop_after_input(1)
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 10
    assert json.loads(out)["error"]["code"] == "adb_error"
    assert len(android.inputs) == 1
    assert log(fake_adb) == one_request()
    assert_no_resend_after_drop(android, fake_adb)


def test_a_refused_request_is_reported_as_itself(capsys, fake_adb):
    android = make_android(fake_adb, 36)
    android.override(re.compile(r"^nl="), Fail("closed"))
    code, out, _ = invoke(capsys, fake_adb, "vibrate", "--json")
    assert code == 10
    assert json.loads(out)["error"]["code"] == "adb_error"
    assert log(fake_adb) == one_request()
    assert android.inputs == []


# --- help ---


def test_help_says_what_is_sent_and_what_exit_0_means(capsys):
    assert cli.run(["vibrate", "--help"]) == 0
    text = " ".join(capsys.readouterr().out.split())
    for part in (
        "device send of its own kind",
        "one shell request in which the device reads its API level",
        "cmd vibrator vibrate MS com.android.shell on API 26 to 30",
        "cmd vibrator_manager synced -d uiprobe oneshot MS on API 31 and 32",
        "cmd vibrator_manager synced -B -d uiprobe oneshot MS on API 33 to 999",
        "used only when getprop exits with 0 and its output ends in a line feed",
        "kept as the text getprop printed, less that one line feed; the shell"
        " drops NUL bytes from it",
        "when the level cannot be read as a number from 0 to 999 written"
        " without leading zeros, it runs none",
        "a missing or cut marker line, a reply over 65536 characters) also"
        " exits with 14, and so does a reply cut by an orderly end of the"
        " connection, so exit 14 does not prove that the device completed the"
        " request",
        "a connection error that adb reports exits with its own code instead,"
        " for example 10 (adb_error)",
        "stateset never requests force (-f)",
        "can suppress the vibration",
        "exit 0 does not prove that the device vibrated",
        "sent once and never resent",
        "1 to 5000 (default 500)",
        "every repeated value is checked",
        "nor does it on API 26 to 28 for more than 200 ms (reason duration_over_limit)",
        "API 26 to 28 accept at most 200 ms, so there the default is refused"
        " and --ms 200 or less must be given",
    ):
        assert part in text, part


def test_the_top_help_lists_vibrate(capsys):
    assert cli.run(["--help"]) == 0
    assert "vibrate" in capsys.readouterr().out
