"""What `FakeAndroid` answers to the requests of tools that change a device.

uiprobe only reads. The tools built on it have repositories of their own and copy
tests/fake_device.py from here, so its answers to an app stop, a vibration and the
clean-up of the clipboard helper are checked here, on uiprobe's own `Device`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.adbwire.request_checks import VIBRATE_SCRIPT_START
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import Device

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
MARK = "; echo uiprobe-exit:$?"
STOP = f"am force-stop --user current {SHOP}{MARK}"
START = (
    "am start -W --user current -a android.intent.action.MAIN"
    f" -c android.intent.category.LAUNCHER -n {SHOP}/.Main{MARK}"
)
FULL = (El((0, 0, 320, 640), text="A"),)
SCREENS = (
    Screen("home", "com.example.launcher/.Home", FULL),
    Screen("main", f"{SHOP}/.Main", FULL),
    Screen("detail", f"{SHOP}/.Detail", FULL),
)
JAR = "/data/local/tmp/uiprobe-clip.jar"


def make(
    fake_adb: FakeAdbServer, start: str = "main", **options: object
) -> tuple[FakeAndroid, Device]:
    android = FakeAndroid(fake_adb, SERIAL, SCREENS, start=start, **options)  # ty: ignore[invalid-argument-type]
    return android, Device(adb_server=fake_adb.address)


# --- starting and stopping an app ---


def test_a_stopped_app_starts_fresh_from_its_first_screen(fake_adb) -> None:
    android, device = make(fake_adb, "home")
    device._shell(START)
    android.show("detail")
    device._shell(START)
    assert android.screen.name == "detail"  # without a stop it goes on there
    assert device._shell(STOP) == "uiprobe-exit:0\n"
    assert android.stopped == [SHOP]
    assert android.stack == ["home"]
    assert "LaunchState: COLD" in device._shell(START)
    assert android.stack == ["home", "main"]


def test_an_app_alone_on_the_device_is_started_fresh_after_a_stop(fake_adb) -> None:
    # The fake keeps the screens of the only app in sight, but its task is gone.
    android, device = make(fake_adb, "detail")
    device._shell(STOP)
    assert android.stack == ["detail"]
    assert "LaunchState: COLD" in device._shell(START)
    assert android.stack == ["main"]
    assert "LaunchState: UNKNOWN (0)" in device._shell(START)  # it runs again


def test_a_start_may_report_success_and_stay_behind(fake_adb) -> None:
    android, device = make(fake_adb, "home")
    android.launch_in_front = False
    out = device._shell(START)
    assert f"Status: ok\nLaunchState: COLD\nActivity: {SHOP}/.Main\n" in out
    assert android.stack == ["home"]


def test_a_test_can_choose_how_a_stop_or_an_input_ends(fake_adb) -> None:
    android, device = make(fake_adb, strict=False)
    android.answer_input(status=3, output="some error\n")
    assert device._shell(STOP) == "some error\nuiprobe-exit:3\n"
    assert device._shell(f"input tap 1 2{MARK}") == "some error\nuiprobe-exit:3\n"
    android.answer_input(marker=False, output="cut")
    assert device._shell(STOP) == "cut"
    android.answer_input()
    assert device._shell(STOP) == "uiprobe-exit:0\n"
    # The commands ran all the same.
    assert android.stopped == [SHOP] * 3
    assert [i.kind for i in android.inputs] == ["tap"]


# --- the vibrate script ---

SHELL_FORM = "cmd vibrator vibrate {} com.android.shell"
MANAGER_FORM = "cmd vibrator_manager synced -d uiprobe oneshot {}"
BACKGROUND_FORM = "cmd vibrator_manager synced -B -d uiprobe oneshot {}"


def vibrations(android: FakeAndroid) -> list[tuple[str, str]]:
    return [(i.kind, " ".join(i.args)) for i in android.inputs]


def test_the_script_starts_as_the_checks_of_requests_write_it() -> None:
    for ms in (1, 200, 201, 5000):
        script = FakeAndroid.vibrate_request(ms)
        assert script.startswith(VIBRATE_SCRIPT_START)
        assert FakeAndroid.VIBRATE_SCRIPT.fullmatch(script)
    for ms in (0, 5001):
        assert not FakeAndroid.VIBRATE_SCRIPT.fullmatch(FakeAndroid.vibrate_request(ms))


@pytest.mark.parametrize(
    ("api", "form"),
    [
        *((api, SHELL_FORM) for api in range(26, 31)),
        *((api, MANAGER_FORM) for api in (31, 32)),
        *((api, BACKGROUND_FORM) for api in range(33, 38)),
    ],
)
def test_the_script_runs_the_command_of_the_api_level(fake_adb, api, form) -> None:
    android, device = make(fake_adb, api=api, vibrator=True)
    out = device._shell(FakeAndroid.vibrate_request(200))
    assert out == f"uiprobe-api:{api}\nuiprobe-exit:0\n"
    assert vibrations(android) == [("vibrate", form.format(200))]


@pytest.mark.parametrize("api", [24, 25])
def test_the_script_runs_nothing_where_no_command_vibrates(fake_adb, api) -> None:
    android, device = make(fake_adb, api=api, vibrator=True)
    out = device._shell(FakeAndroid.vibrate_request(200))
    assert out == f"uiprobe-api:{api}\nuiprobe-vibrate:unsupported\n"
    assert android.inputs == []


@pytest.mark.parametrize("api", [26, 28, 29])
def test_a_long_vibration_runs_only_from_api_29_on(fake_adb, api) -> None:
    android, device = make(fake_adb, api=api, vibrator=True)
    out = device._shell(FakeAndroid.vibrate_request(201))
    if api < 29:
        assert out == f"uiprobe-api:{api}\nuiprobe-vibrate:duration_over_limit\n"
        assert android.inputs == []
    else:
        assert out == f"uiprobe-api:{api}\nuiprobe-exit:0\n"
        assert vibrations(android) == [("vibrate", SHELL_FORM.format(201))]


@pytest.mark.parametrize(
    ("printed", "status"),
    [("33", 0), ("33\n", 1), ("33\n\n", 0), ("", 0), ("05\n", 0), ("1000\n", 0)],
)
def test_a_level_that_was_not_read_whole_runs_nothing(
    fake_adb, printed, status
) -> None:
    android, device = make(fake_adb, api=33, vibrator=True)
    android.sdk_getprop = (printed, status)
    out = device._shell(FakeAndroid.vibrate_request(200))
    assert out == "uiprobe-vibrate:unknown_api\n"
    assert android.inputs == []


@pytest.mark.parametrize(
    ("api", "named", "ms", "status", "output"),
    [
        # The service is of another level than the property says.
        (24, "26", 100, 0, "No shell command implementation.\n"),
        (24, "31", 100, 20, "Can't find service: vibrator_manager\n"),
        (28, "31", 100, 20, "cmd: Can't find service: vibrator_manager\n"),
        (33, "28", 100, 20, "cmd: Can't find service: vibrator\n"),
        (31, "33", 100, 255, "Error: Unknown option: -B\n"),
        (
            28,
            "29",
            201,
            255,
            "\nException occurred while executing:\n"
            "java.lang.IllegalArgumentException: maximum duration is 200\n",
        ),
    ],
)
def test_a_service_refuses_what_its_own_level_does_not_know(
    fake_adb, api, named, ms, status, output
) -> None:
    android, device = make(fake_adb, api=api, vibrator=True)
    android.props["ro.build.version.sdk"] = named
    out = device._shell(FakeAndroid.vibrate_request(ms))
    assert out == f"uiprobe-api:{named}\n{output}uiprobe-exit:{status}\n"
    assert android.inputs == []


def test_a_test_can_choose_how_a_vibration_ends(fake_adb) -> None:
    android, device = make(fake_adb, api=33, vibrator=True)
    android.answer_input(status=1, output="not now\n")
    out = device._shell(FakeAndroid.vibrate_request(200))
    assert out == "uiprobe-api:33\nnot now\nuiprobe-exit:1\n"
    android.answer_input(marker=False)
    out = device._shell(FakeAndroid.vibrate_request(200))
    assert out == "uiprobe-api:33\n"
    assert [i.kind for i in android.inputs] == ["vibrate"] * 2


def test_only_a_device_with_a_vibrator_admits_the_script(fake_adb) -> None:
    android, _ = make(fake_adb)
    script = FakeAndroid.vibrate_request(200)
    assert not any(p.search(script) for p in android.allowed()["shell"])
    other = FakeAndroid(fake_adb, "emulator-5556", SCREENS, start="main", vibrator=True)
    assert any(p.search(script) for p in other.allowed()["shell"])
    longer = script + "; reboot"
    assert not any(p.search(longer) for p in other.allowed()["shell"])


# --- the clean-up of the clipboard helper ---


def cleanup(boot_id: str) -> str:
    """The one command that removes the helper's jar, typed out."""
    return (
        f'if [ "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)" = {boot_id} ];'
        f" then rm -f {JAR}; echo uiprobe-rm:$?;"
        f" if [ -e {JAR} ]; then echo uiprobe-jar:present;"
        " else echo uiprobe-jar:gone; fi;"
        " left=0; if [ -L /data/local/tmp/oat ]; then left=1;"
        " elif [ -d /data/local/tmp/oat ]; then"
        " if [ ! -r /data/local/tmp/oat ] || [ ! -x /data/local/tmp/oat ]"
        " || ! ls /data/local/tmp/oat >/dev/null 2>&1; then left=1; else"
        " for d in /data/local/tmp/oat/*; do"
        ' if [ -L "$d" ]; then left=1;'
        ' elif [ -d "$d" ]; then'
        ' if [ ! -r "$d" ] || [ ! -x "$d" ] || ! ls "$d" >/dev/null 2>&1;'
        " then left=1; else"
        " for n in odex vdex art; do"
        ' rm -f "$d/uiprobe-clip.$n" || left=1;'
        ' if [ -e "$d/uiprobe-clip.$n" ]; then left=1; fi; done;'
        " fi; fi; done; fi; fi;"
        " if [ $left = 0 ]; then echo uiprobe-oat:gone;"
        " else echo uiprobe-oat:present; fi;"
        " else echo uiprobe-identity:mismatch; fi"
    )


def with_jar(fake_adb: FakeAdbServer) -> tuple[FakeAndroid, Device, str]:
    """A device that holds the jar and its compiled copy, and the command."""
    android, device = make(fake_adb, clipboard=True)
    device._client.push(SERIAL, JAR, b"jar")
    android.oat = {"x86_64/uiprobe-clip.odex", "x86_64/other.odex"}
    assert android.boot_id is not None
    return android, device, cleanup(android.boot_id)


def test_the_clean_up_removes_the_jar_and_its_copies_alone(fake_adb) -> None:
    android, device, command = with_jar(fake_adb)
    out = device._shell(command)
    assert out == "uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:gone\n"
    assert JAR not in android._files
    assert android.oat == {"x86_64/other.odex"}


@pytest.mark.parametrize("how", ["another boot id", "another device"])
def test_the_clean_up_of_another_device_removes_nothing(fake_adb, how) -> None:
    android, device, command = with_jar(fake_adb)
    if how == "another boot id":
        command = cleanup("00000000-0000-0000-0000-000000000000")
    else:
        android.cleanup_sees_another_device = True
    assert device._shell(command) == "uiprobe-identity:mismatch\n"
    assert JAR in android._files
    assert len(android.oat) == 2


@pytest.mark.parametrize("there", [True, False])
def test_a_jar_that_cannot_be_removed_is_reported(fake_adb, there) -> None:
    android, device, command = with_jar(fake_adb)
    android.jar_rm_denied = True
    if not there:
        del android._files[JAR]
    left = "present" if there else "gone"
    assert device._shell(command) == (
        f"rm: {JAR}: Permission denied\n"
        f"uiprobe-rm:1\nuiprobe-jar:{left}\nuiprobe-oat:gone\n"
    )
    assert (JAR in android._files) is there


@pytest.mark.parametrize("why", ["oat_rm_denied", "oat_unlistable", "oat_linked"])
def test_copies_that_cannot_be_removed_are_reported(fake_adb, why) -> None:
    android, device, command = with_jar(fake_adb)
    setattr(android, why, True)
    out = device._shell(command)
    assert out == "uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:present\n"
    assert len(android.oat) == 2


def test_only_a_device_with_the_clipboard_helper_admits_its_requests(fake_adb) -> None:
    android, _ = make(fake_adb)
    boot = "00000000-0000-0000-0000-000000000000"
    helper = f"CLASSPATH={JAR} app_process / uiprobe.ClipHelper"
    other = FakeAndroid(
        fake_adb, "emulator-5556", SCREENS, start="main", clipboard=True
    )
    for kind, command in (("shell", cleanup(boot)), ("exec", helper)):
        assert not any(p.search(command) for p in android.allowed()[kind])
        assert any(p.search(command) for p in other.allowed()[kind])
        longer = command + "; reboot"
        assert not any(p.search(longer) for p in other.allowed()[kind])


def test_a_helper_that_fails_at_the_clear_leaves_the_text(fake_adb) -> None:
    android, device, _ = with_jar(fake_adb)
    android.helper_fault = "error_at_clear"
    helper = f"CLASSPATH={JAR} app_process / uiprobe.ClipHelper"
    with device._client.open_exec(SERIAL, helper) as stream:
        stream.send(b"text\n")
        assert stream.read_line() == b"ok"
        stream.send(b"x")
        assert stream.read_line() == b"error: java.lang.SecurityException"
    assert android.clipboard == "text"
    assert android.clipboard_log == ["set"]
