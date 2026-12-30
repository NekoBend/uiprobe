"""Tests of `FakeAndroid`, through the real adb client and `Device`."""

from __future__ import annotations

import re
import socket
import threading
from typing import TYPE_CHECKING, Any

import pytest

from adbwire.adb import quote_args
from tests.fake_device import (
    BLACK_PNG,
    DEVICE_JAR,
    LAUNCHER_CATEGORY,
    PNG,
    El,
    FakeAndroid,
    Screen,
    assert_input_kinds,
    assert_inputs_only_in,
    assert_no_long_press,
    assert_no_press_inside,
    assert_no_resend_after_drop,
    assert_no_text_input,
    assert_only_back_keys,
    permission_dialog,
)
from uiprobe import Device
from uiprobe.errors import AdbError, DumpError

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
JAPANESE = "日本語テスト"
TRICKY = 'Tom & <Jerry> "x"\nnext'
RESOLVE = f"cmd package resolve-activity --brief -c {LAUNCHER_CATEGORY} "
MARK = "; echo uiprobe-exit:$?"


def resolve(package: str) -> str:
    """The launcher read uiprobe sends for `package`, in the marker form."""
    return f"{RESOLVE}{package}{MARK}"


START = (
    f"am start -W --user current -a android.intent.action.MAIN"
    f" -c {LAUNCHER_CATEGORY} -n "
)


def am_start(component: str) -> str:
    """The start uiprobe sends for `component`, in the marker form."""
    return f"{START}{component}; echo uiprobe-exit:$?"


def start(device: Device, package: str) -> None:
    """Read the launcher activity of `package` and start it, as a tool built on
    uiprobe does: the component goes out quoted for the shell."""
    out = device._shell_text(am_start(quote_args(device.launcher_activity(package))))
    assert out.endswith("uiprobe-exit:0\n")


SCREENS = (
    Screen("launcher", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
    Screen(
        "main",
        f"{SHOP}/.Main",
        (
            El((0, 0, 320, 100), text=TRICKY, rid=f"{SHOP}:id/title"),
            El((10, 110, 150, 160), text="Settings", go="settings", long_go="menu"),
            El((10, 200, 150, 250), text="Delete account", go="launcher"),
        ),
    ),
    Screen(
        "settings",
        f"{SHOP}/.Settings",
        (
            El(
                (10, 10, 300, 60),
                text="Name",
                go="editing",
                cls="android.widget.EditText",
            ),
        ),
    ),
    Screen(
        "editing",
        f"{SHOP}/.Settings",
        (El((10, 10, 300, 60), text="Name"),),
        keyboard=True,
    ),
    Screen("menu", f"{SHOP}/.Menu", (El((0, 0, 100, 100), text="Menu"),)),
    Screen(
        "secret", f"{SHOP}/.Pin", (El((0, 0, 100, 100), text="PIN"),), protected=True
    ),
    permission_dialog(),
)


@pytest.fixture
def android(fake_adb: FakeAdbServer, request: pytest.FixtureRequest) -> FakeAndroid:
    """The device, strict by default; a test can pass options with `device_options`."""
    options: dict[str, Any] = {"start": "main", **getattr(request, "param", {})}
    return FakeAndroid(fake_adb, SERIAL, SCREENS, **options)


def device_options(**options: object) -> pytest.MarkDecorator:
    ident = ",".join(f"{k}={v}" for k, v in options.items())
    return pytest.mark.parametrize("android", [options], indirect=True, ids=[ident])


LAX = device_options(strict=False)


@pytest.fixture
def device(fake_adb: FakeAdbServer, android: FakeAndroid) -> Device:
    del android
    return Device(adb_server=fake_adb.address)


def names(android: FakeAndroid) -> list[str]:
    return [e.screen for e in android.inputs]


def test_dump_reflects_the_screen(device):
    screen = device.dump()
    assert (screen.package, screen.activity, screen.api_level) == (SHOP, ".Main", 36)
    assert screen.display == (320, 640)
    assert [e.text for e in screen.elements][1] == TRICKY
    assert [e.text for e in screen.elements][2:] == ["Settings", "Delete account"]


@pytest.mark.parametrize(("api", "count"), [(24, 17), (32, 17), (36, 19)])
def test_xml_attribute_count_by_api(fake_adb, api, count):
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=api)
    node = re.findall(rb"<node ([^>]*?)/?>", phone.render_xml())[1]
    assert len(re.findall(rb'([a-z-]+)="', node)) == count


@pytest.mark.parametrize("focused_app_line", [True, False])
@pytest.mark.parametrize("api", [24, 29, 30, 31, 32, 36])
def test_foreground_activity_is_read_from_every_dumpsys_shape(
    fake_adb, api, focused_app_line
):
    FakeAndroid(
        fake_adb,
        SERIAL,
        SCREENS,
        start="main",
        api=api,
        focused_app_line=focused_app_line,
    )
    assert Device(adb_server=fake_adb.address).dump().activity == ".Main"


@LAX
def test_getprop_and_wm_size(fake_adb, android):
    phone = Device(adb_server=fake_adb.address)
    assert phone.is_emulator()
    assert phone._shell("getprop ro.build.version.sdk") == "36\n"
    assert phone._shell("wm size") == "Physical size: 320x640\n"
    assert phone._shell("getprop no.such.prop") == "\n"
    assert android.api == 36


def test_tap_hits_the_topmost_element_and_follows_the_transition(device, android):
    device._shell("input tap 20 120")
    assert android.screen.name == "settings"
    assert device.dump().activity == ".Settings"


def test_tap_outside_any_target_or_on_a_covering_element_stays(fake_adb):
    cover = El((0, 100, 320, 300), text="scrim")
    covered = Screen("main", f"{SHOP}/.Main", (*SCREENS[1].elements, cover))
    phone = FakeAndroid(
        fake_adb, SERIAL, [covered, SCREENS[0], *SCREENS[2:]], start="main"
    )
    Device(adb_server=fake_adb.address)._shell("input tap 20 120")
    Device(adb_server=fake_adb.address)._shell("input tap 300 500")
    assert phone.stack == ["main"]


@LAX
def test_long_press_is_a_swipe_in_place(device, android):
    device._shell("input swipe 20 120 25 125 800")
    assert android.screen.name == "main"
    device._shell("input swipe 20 120 20 120 800")
    assert android.screen.name == "menu"
    assert [e.kind for e in android.inputs] == ["swipe", "long_press"]


def test_back_walks_the_stack_and_stops_at_the_root(device, android):
    device._shell("input tap 20 120")
    device._shell("input keyevent KEYCODE_BACK")
    assert android.screen.name == "main"
    device._shell("input keyevent 4")
    assert android.stack == ["main"]


def shown(device) -> str:
    found = re.search(r"mInputShown=(\w+)", device._shell("dumpsys input_method"))
    assert found
    return found[1]


def test_keyboard_shows_hides_on_back_and_is_in_dumpsys_input_method(device, android):
    device._shell("input tap 20 120")
    assert shown(device) == "false"
    device._shell("input tap 20 20")
    assert android.keyboard_visible
    assert shown(device) == "true"
    assert b"inputmethod.latin" not in android.render_xml()
    device._shell("input tap 20 400")  # lands on the keyboard, nothing follows
    assert android.screen.name == "editing"
    device._shell("input keyevent KEYCODE_BACK")
    assert (android.screen.name, android.keyboard_visible) == ("editing", False)
    assert shown(device) == "false"
    device._shell("input keyevent KEYCODE_BACK")
    assert android.screen.name == "settings"


@device_options(extra_packages=["com.unknown"])
def test_relaunch_by_resolve_activity_and_am_start(device, android):
    android.show("launcher")
    component = device._shell(resolve(SHOP)).splitlines()[-2]
    assert component == f"{SHOP}/.Main"
    out = device._shell(am_start(component))
    assert "Status: ok" in out
    assert out.endswith("uiprobe-exit:0\n")
    assert android.stack == ["main"]  # the task came back to the front
    assert device._shell(resolve("com.unknown")) == (
        "No activity found\nuiprobe-exit:0\n"
    )
    out = device._shell(am_start("com.unknown/.Main"))
    assert "does not exist" in out
    assert out.endswith("uiprobe-exit:1\n")
    assert android.screen.package == SHOP


@pytest.mark.parametrize(("api", "secure"), [(24, b""), (36, BLACK_PNG)])
def test_screencap_is_a_png_or_blanked_when_protected(fake_adb, api, secure):
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=api)
    client = Device(adb_server=fake_adb.address)._client
    assert client.exec_out(SERIAL, "screencap -p") == PNG
    assert PNG.startswith(b"\x89PNG")
    phone.show("secret")
    assert client.exec_out(SERIAL, "screencap -p") == secure


def test_dump_fault_fails_only_the_chosen_attempt(device, android):
    android.fail_dump(2)
    device.dump()
    with pytest.raises(DumpError):
        device.dump()
    assert device.dump().package == SHOP
    assert android.dumps == 3


def test_another_app_and_a_dialog_come_to_the_front(device, android):
    android.switch_before_dump(1, "launcher")
    assert device.dump().package == "com.example.launcher"
    android.switch_before_dump(2, "permission")
    screen = device.dump()
    assert screen.package == "com.google.android.permissioncontroller"
    device._shell("input tap 160 330")  # the allow button goes back
    assert android.screen.name == "launcher"


def test_screen_changes_between_dump_and_press(device, android):
    android.switch_after_dump(1, "settings")
    device.dump()
    assert android.screen.name == "settings"
    device._shell("input tap 20 20")  # empty on screen "main", "Name" here
    assert android.inputs[-1].screen == "settings"
    assert android.screen.name == "editing"


@LAX
def test_inputs_are_recorded_with_the_screen_they_met(device, android):
    device._shell("input tap 20 120")
    device._shell("input keyevent KEYCODE_BACK")
    device._shell("input text hi")
    device._shell("input touchscreen tap 5 5")
    device._shell("input press")
    assert [(e.kind, e.screen) for e in android.inputs] == [
        ("tap", "main"),
        ("key", "settings"),
        ("text", "main"),
        ("unknown", "main"),
        ("unknown", "main"),
    ]
    assert android.inputs[0].point == (20, 120)


@LAX
def test_helper_assertions(device, android):
    device._shell("input tap 20 120")
    assert_no_press_inside(android, "delete")
    assert_only_back_keys(android)
    assert_no_text_input(android)
    assert_no_long_press(android)
    device._shell("input keyevent KEYCODE_BACK")
    device._shell("input tap 20 220")
    device._shell("input keyevent KEYCODE_HOME")
    device._shell("input text x")
    device._shell("input swipe 20 120 20 120 800")
    for check in [
        lambda: assert_no_press_inside(android, "Delete"),
        lambda: assert_only_back_keys(android),
        lambda: assert_no_text_input(android),
        lambda: assert_no_long_press(android),
    ]:
        with pytest.raises(AssertionError):
            check()


def test_strict_mode_refuses_commands_outside_the_allowlist(fake_adb, android):
    phone = Device(adb_server=fake_adb.address)
    phone.dump()
    phone._shell("input tap 20 120")
    assert fake_adb.unexpected == []
    with pytest.raises(AdbError):
        phone._shell("input text hello")
    assert fake_adb.unexpected == ["shell:input text hello"]
    assert android.inputs[-1].kind == "tap"  # the refused command never ran
    fake_adb.unexpected.clear()  # the fixture would otherwise fail this test


@LAX
def test_input_kind_and_package_assertions(device, android):
    device._shell("input tap 20 120")
    assert_input_kinds(android, {"tap", "key"})
    assert_inputs_only_in(android, SHOP)
    device._shell("input roll 1 1")
    with pytest.raises(AssertionError):
        assert_input_kinds(android, {"tap", "key"})
    android.show("launcher")
    device._shell("input tap 5 5")
    with pytest.raises(AssertionError):
        assert_inputs_only_in(android, SHOP)


def test_input_applied_then_connection_lost_is_never_resent(fake_adb, android, device):
    android.drop_after_input(1)
    with pytest.raises(AdbError):
        device._shell("input tap 20 120")
    assert android.screen.name == "settings"  # the tap took effect
    assert android.dropped == ["input tap 20 120"]
    assert_no_resend_after_drop(android, fake_adb)
    device._shell("input tap 20 120")  # a resend
    with pytest.raises(AssertionError):
        assert_no_resend_after_drop(android, fake_adb)


def test_a_command_sent_before_the_drop_is_not_a_resend(fake_adb, android, device):
    device._shell("input tap 20 120")  # before the drop
    android.drop_after_input(2)
    with pytest.raises(AdbError):
        device._shell("input tap 20 120")  # the one that is dropped
    assert android.dropped == ["input tap 20 120"]
    assert_no_resend_after_drop(android, fake_adb)
    device._shell("input tap 20 120")  # after the drop
    with pytest.raises(AssertionError):
        assert_no_resend_after_drop(android, fake_adb)


@pytest.mark.usefixtures("android")
def test_strict_mode_admits_only_what_uiprobe_sends(fake_adb):
    phone = Device(adb_server=fake_adb.address)
    assert phone.is_emulator()
    phone._shell("input keyevent KEYCODE_BACK")
    phone._shell("dumpsys input_method")
    assert fake_adb.unexpected == []
    for command in (
        "rm -f /sdcard/x",
        "input keyevent KEYCODE_HOME",
        "getprop ro.serialno",
        "cat /sdcard/x",
        "uiautomator dump /sdcard/x.xml",
    ):
        with pytest.raises(AdbError):
            phone._shell(command)
    assert len(fake_adb.unexpected) == 5
    fake_adb.unexpected.clear()


def test_override_wins_over_the_device_and_a_late_script_is_refused(
    fake_adb, android, device
):
    with pytest.raises(ValueError, match="shadows"):
        fake_adb.on_shell(SERIAL, "wm size", b"x")
    android.override("wm size", b"Physical size: 1x1\n")
    assert device._shell("wm size") == "Physical size: 1x1\n"


def test_window_title_has_the_full_class_name_and_no_ime_window_line(
    fake_adb,
):
    old = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=24)
    assert f"{SHOP}/{SHOP}.Main" in old._dumpsys_window()
    new = FakeAndroid(fake_adb, "emulator-5556", SCREENS, start="editing", api=36)
    # Plain `dumpsys window` has no mInputMethodWindow line in any capture.
    assert "mInputMethodWindow" not in old._dumpsys_window()
    assert "mInputMethodWindow" not in new._dumpsys_window()
    new.keyboard_in_dump = True
    assert b"inputmethod.latin" in new.render_xml()


def kind_of(command: str) -> str:
    """The service kind uiprobe uses: ``exec`` for cat and screencap."""
    return "exec" if command.startswith(("cat ", "screencap")) else "shell"


def allowed(
    android: FakeAndroid, command: str, *extra: str, kind: str | None = None
) -> bool:
    patterns = android.allowed(extra)[kind or kind_of(command)]
    return any(p.search(command) for p in patterns)


FOLDER = "/data/local/tmp/uiprobe-0123456789abcdef"
OTHER = "/data/local/tmp/uiprobe-fedcba9876543210"
TMP = f"{FOLDER}/screen.xml"
MAKE = f"mkdir -m 700 {FOLDER}"
DUMP = f"{MAKE} && uiautomator dump {TMP}"
REMOVE = f"rm -f {TMP}; rmdir {FOLDER}"
VALID = (
    DUMP,
    f"cat {TMP}",
    REMOVE,
    "wm size",
    "getprop ro.build.version.sdk",
    "getprop ro.kernel.qemu",
    "dumpsys window",
    "dumpsys activity activities",
    "dumpsys input_method",
    "input tap 20 120",
    "input swipe 20 120 20 120 800",
    "input keyevent KEYCODE_BACK",
    "input keyevent 4",
    resolve(SHOP),
    am_start(f"{SHOP}/.Main"),
    am_start(f"{SHOP}/{SHOP}.Main"),
    f"am force-stop --user current {SHOP}; echo uiprobe-exit:$?",
    "screencap -p",
)
INJECTIONS = (
    "; reboot",
    " && reboot",
    " || reboot",
    " | sh",
    " $(reboot)",
    " `reboot`",
    "\nreboot",
    "\n",
    " 'x'",
    ' "x"',
    "\\",
    " > /sdcard/x",
    " < /sdcard/x",
    " &",
)


def test_a_dump_keeps_its_folder_until_it_is_removed(fake_adb, android):
    client = Device(adb_server=fake_adb.address)._client
    exists = f"mkdir: '{FOLDER}': File exists\n".encode()
    assert client.shell(SERIAL, DUMP) == f"UI hierchary dumped to: {TMP}\n".encode()
    assert android.folders == {FOLDER: 0o700}
    xml = client.exec_out(SERIAL, f"cat {TMP}")
    assert xml.startswith(b"<?xml")
    # A folder of that name is there: no second one, and no second dump.
    android.show("settings")
    assert client.shell(SERIAL, DUMP) == exists
    assert android.dumps == 1
    assert client.exec_out(SERIAL, f"cat {TMP}") == xml
    assert client.shell(SERIAL, REMOVE) == b""
    assert android.folders == {}
    assert client.exec_out(SERIAL, f"cat {TMP}") == b""
    assert client.shell(SERIAL, REMOVE) == (
        f"rmdir: {FOLDER}: No such file or directory\n".encode()
    )


def test_a_folder_with_another_file_is_not_removed(fake_adb, android):
    client = Device(adb_server=fake_adb.address)._client
    client.shell(SERIAL, DUMP)
    android._files[f"{FOLDER}/other"] = b"x"
    assert client.shell(SERIAL, REMOVE) == (
        f"rmdir: {FOLDER}: Directory not empty\n".encode()
    )
    assert android.folders == {FOLDER: 0o700}
    assert android._files == {f"{FOLDER}/other": b"x"}


def test_a_folder_with_a_folder_in_it_is_not_removed(fake_adb, android):
    client = Device(adb_server=fake_adb.address)._client
    client.shell(SERIAL, DUMP)
    android.folders[f"{FOLDER}/child"] = 0o700
    assert client.shell(SERIAL, REMOVE) == (
        f"rmdir: {FOLDER}: Directory not empty\n".encode()
    )
    assert android.folders == {FOLDER: 0o700, f"{FOLDER}/child": 0o700}


def test_a_dump_into_a_folder_that_is_not_there_writes_nothing(fake_adb):
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", strict=False)
    client = Device(adb_server=fake_adb.address)._client
    output = client.shell(SERIAL, f"uiautomator dump {TMP}")
    assert output == f"UI hierchary dumped to: {TMP}\n".encode()
    assert phone._files == {}
    assert client.exec_out(SERIAL, f"cat {TMP}") == b""


def test_a_folder_below_one_that_is_not_there_is_not_made(fake_adb):
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", strict=False)
    client = Device(adb_server=fake_adb.address)._client
    below = "/data/local/tmp/no/such"
    output = client.shell(
        SERIAL, f"mkdir -m 700 {below} && uiautomator dump {below}/screen.xml"
    )
    assert output == f"mkdir: '{below}': No such file or directory\n".encode()
    assert (phone.folders, phone.dumps) == ({}, 0)


def test_every_valid_command_is_admitted(android):
    assert [c for c in VALID if not allowed(android, c)] == []


@pytest.mark.parametrize("command", VALID)
@pytest.mark.parametrize("suffix", INJECTIONS)
def test_strict_mode_rejects_chains_and_quoting_in_every_command_family(
    android, command, suffix
):
    assert not allowed(android, command + suffix)
    # Injected into the last token as well, not only appended after a space.
    assert not allowed(android, command + suffix.lstrip(" "))


@pytest.mark.parametrize(
    "command",
    [
        am_start(f"{SHOP}/.Main;reboot"),
        am_start(f"{SHOP}/.Main&&reboot"),
        am_start(f"{SHOP}/.Main|reboot"),
        am_start(f"{SHOP}/.Main$(reboot)"),
        am_start(f"{SHOP}/.Main`reboot`"),
        am_start(f"{SHOP}/.Main$Inner"),
        am_start(f"{SHOP}/"),
        am_start(f"{SHOP}/..Main"),
        am_start(f"{SHOP}/.Main..X"),
        am_start("shop/.Main"),
        resolve(f"{SHOP};reboot"),
        resolve(f" {SHOP}"),
        RESOLVE + SHOP,  # without the exit marker
        f"cmd package resolve-activity -c {LAUNCHER_CATEGORY} {SHOP}",
        f"cmd package resolve-activity --brief {SHOP}",
        START + f"{SHOP}/.Main",  # without the exit marker
        f"am start -n {SHOP}/.Main",  # the plain form is not sent
        f"am start -W -n {SHOP}/.Main; echo uiprobe-exit:$?",
        # The forms without --user current are not sent.
        f"am start -W -a android.intent.action.MAIN -c {LAUNCHER_CATEGORY}"
        f" -n {SHOP}/.Main; echo uiprobe-exit:$?",
        f"am force-stop {SHOP}; echo uiprobe-exit:$?",
        f"monkey -p {SHOP} -c {LAUNCHER_CATEGORY} 1",  # monkey is never admitted
        f"monkey -p {SHOP} 1",
        "input tap 1 2;reboot",
        "input tap \u0661 2",
        "input swipe 1 2 1 3 800",
        "input keyevent KEYCODE_BACK;reboot",
        "input keyevent 4;reboot",
        f"cat {TMP};reboot",
        f"cat {TMP}\n",
        "cat /data/local/tmp/uiprobe-xyz/screen.xml",
        "cat /data/local/tmp/../uiprobe-0123456789abcdef/screen.xml",
        f"cat {FOLDER}/other.xml",
        # The forms with a file and no folder are not sent.
        f"uiautomator dump {FOLDER}.xml",
        f"cat {FOLDER}.xml",
        f"rm -f {FOLDER}.xml",
        # Nor is a part of a form, or one with other words in it.
        MAKE,
        f"uiautomator dump {TMP}",
        f"rm -f {TMP}",
        f"rmdir {FOLDER}",
        DUMP.replace("-m 700", "-p -m 700"),
        DUMP.replace("-m 700 ", ""),
        DUMP.replace("700", "755"),
        DUMP.replace("&&", ";"),
        DUMP.replace(TMP, f"{OTHER}/screen.xml"),
        REMOVE.replace("rm -f", "rm -rf"),
        REMOVE.replace("rm -f", "rm -r"),
        REMOVE.replace("screen.xml", "*"),
        REMOVE.replace(f"rmdir {FOLDER}", f"rmdir {OTHER}"),
        REMOVE.replace(f"rmdir {FOLDER}", "rmdir /data/local/tmp"),
        REMOVE.replace("rmdir", "rmdir -p"),
        "wm size;reboot",
        "wm size\n",
        "dumpsys window;reboot",
    ],
)
def test_strict_mode_rejects_malformed_and_chained_commands(android, command):
    assert not allowed(android, command)


@pytest.mark.parametrize(
    "command",
    [
        resolve("com.attacker.app"),
        resolve(f"{SHOP}x"),
        f"cmd package resolve-activity --brief -c com.attacker.Category {SHOP}",
        am_start(f"{SHOP}/.Main").replace(LAUNCHER_CATEGORY, "com.attacker.Category"),
        am_start(f"{SHOP}/.Main").replace(LAUNCHER_CATEGORY, LAUNCHER_CATEGORY + ".x"),
        am_start(f"{SHOP}/.Main").replace("action.MAIN", "action.VIEW"),
        am_start("com.attacker.app/.Main"),
        am_start(f"{SHOP}/.Undeclared"),
        am_start(f"{SHOP}/{SHOP}.Undeclared"),
        am_start(f"{SHOP}x/.Main"),
    ],
)
def test_strict_mode_refuses_undeclared_packages_components_and_categories(
    android, command
):
    assert not allowed(android, command)


def test_extra_packages_admit_only_the_missing_package_launches(android):
    extra = "com.example.missing"
    assert allowed(android, resolve(extra), extra)
    assert allowed(android, am_start(f"{extra}/.Main"), extra)
    assert not allowed(android, resolve(extra))
    assert not allowed(android, am_start(f"{extra}/.Main"))
    assert not allowed(android, resolve("com.attacker.app"), extra)
    other = am_start(f"{extra}/.Main").replace(LAUNCHER_CATEGORY, "com.attacker.C")
    assert not allowed(android, other, extra)


def test_allowed_refuses_a_declared_package_as_extra(android):
    with pytest.raises(ValueError, match="already declares"):
        android.allowed([SHOP])


@pytest.mark.parametrize("extra", ["x;reboot", "x", "com.a b.c", "com.example.m\n", ""])
def test_allowed_refuses_an_extra_that_is_not_package_shaped(android, extra):
    with pytest.raises(ValueError, match="not a package name"):
        android.allowed([extra])


def test_allowed_accepts_a_valid_missing_package(android):
    assert android.allowed(["com.example.missing"])


@device_options(extra_packages=["com.example.missing"])
def test_a_configured_missing_package_gets_the_real_failure_output(fake_adb, android):
    extra = "com.example.missing"
    phone = Device(adb_server=fake_adb.address)
    before = list(android.stack)
    assert phone._shell(resolve(extra)) == "No activity found\nuiprobe-exit:0\n"
    assert "does not exist" in phone._shell(am_start(f"{extra}/.Main"))
    assert android.stack == before
    assert fake_adb.unexpected == []


def test_strict_mode_refuses_an_unknown_package_and_category_end_to_end(
    fake_adb, android
):
    phone = Device(adb_server=fake_adb.address)
    android.show("launcher")
    for command in (
        resolve("com.attacker.app"),
        am_start(f"{SHOP}/.Main").replace(LAUNCHER_CATEGORY, "com.attacker.Category"),
        am_start("com.attacker.app/.Main"),
    ):
        with pytest.raises(AdbError):
            phone._shell(command)
    assert len(fake_adb.unexpected) == 3
    assert android.stack[-1] == "launcher"  # nothing launched
    fake_adb.unexpected.clear()


@LAX
def test_resolve_and_start_honour_the_category(device, android):
    android.show("launcher")
    out = device._shell(
        f"cmd package resolve-activity --brief -c com.attacker.Category {SHOP}"
    )
    assert out == "No activity found\n"
    command = am_start(f"{SHOP}/.Main")
    other = command.replace(LAUNCHER_CATEGORY, "com.attacker.C")
    assert device._shell(other) == "uiprobe-exit:1\n"
    assert android.stack[-1] == "launcher"
    assert "Status: ok" in device._shell(command)
    assert android.screen.package == SHOP


def test_strict_mode_serves_no_chain_end_to_end(fake_adb, android):
    phone = Device(adb_server=fake_adb.address)
    android.show("launcher")
    for command in (
        am_start(f"{SHOP}/.Main;reboot"),
        am_start(f"{SHOP}/.Main\nreboot"),
        resolve(f"{SHOP} && reboot"),
    ):
        with pytest.raises(AdbError):
            phone._shell(command)
    assert len(fake_adb.unexpected) == 3
    assert android.screen.name == "launcher"
    fake_adb.unexpected.clear()


@device_options(start="launcher")
def test_explicit_launch_starts_the_named_component_of_an_app_that_is_not_running(
    device, android
):
    device._shell(am_start(f"{SHOP}/.Menu"))
    assert android.stack == ["launcher", "menu"]
    # The full class name names the same activity as the short one.
    android.stack[:] = ["launcher"]
    device._shell(am_start(f"{SHOP}/{SHOP}.Main"))
    assert android.stack == ["launcher", "main"]


def test_explicit_launch_of_a_running_app_brings_its_top_screen_forward(
    device, android
):
    # Assumed, not captured: the component is not consulted when the app has
    # screens on the stack; the top one comes forward, the rest above it go.
    device._shell("input tap 20 120")
    device._shell("input tap 20 20")
    android.show("launcher")
    assert android.stack == ["main", "settings", "editing", "launcher"]
    device._shell(am_start(f"{SHOP}/.Main"))
    assert android.stack == ["main", "settings", "editing"]


@LAX
def test_explicit_launch_of_an_unknown_activity_fails_even_for_a_running_app(
    device, android
):
    out = device._shell(am_start(f"{SHOP}/.Missing"))
    assert "does not exist" in out
    assert android.stack == ["main"]


@LAX
def test_launch_of_a_missing_activity_fails_and_changes_nothing(device, android):
    android.show("launcher")
    before = list(android.stack)
    out = device._shell(am_start(f"{SHOP}/.Missing"))
    assert f"Error: Activity class {{{SHOP}/{SHOP}.Missing}} does not exist." in out
    assert "Error type 3" in out
    assert android.stack == before
    out = device._shell(am_start(f"{SHOP}/other.pkg.Main"))
    assert "does not exist" in out
    assert android.stack == before
    out = device._shell(am_start("com.example.launcher/.Menu"))  # wrong app
    assert "does not exist" in out
    assert android.stack == before


def test_disabled_elements_do_not_follow_transitions(fake_adb):
    screens = (
        Screen(
            "a",
            f"{SHOP}/.A",
            (El((0, 0, 100, 100), text="Off", go="b", long_go="b", enabled=False),),
        ),
        Screen("b", f"{SHOP}/.B", ()),
    )
    phone = FakeAndroid(fake_adb, SERIAL, screens, start="a")
    adb = Device(adb_server=fake_adb.address)
    adb._shell("input tap 10 10")
    adb._shell("input swipe 10 10 10 10 800")
    assert phone.screen.name == "a"
    # The touches were delivered and recorded, and rendered as disabled.
    assert [(e.kind, e.screen) for e in phone.inputs] == [
        ("tap", "a"),
        ("long_press", "a"),
    ]
    assert b'enabled="false"' in phone.render_xml()


def test_a_disabled_element_still_takes_the_touch_from_what_is_below(fake_adb):
    screens = (
        Screen(
            "a",
            f"{SHOP}/.A",
            (
                El((0, 0, 100, 100), text="Under", go="b"),
                El((0, 0, 100, 100), text="Over", enabled=False),
            ),
        ),
        Screen("b", f"{SHOP}/.B", ()),
    )
    phone = FakeAndroid(fake_adb, SERIAL, screens, start="a")
    Device(adb_server=fake_adb.address)._shell("input tap 10 10")
    assert phone.screen.name == "a"


@pytest.mark.parametrize(
    "component",
    [
        "com.example.app/.Main;reboot",
        "com.example.app/.Main\nreboot",
        "com.example.app/.Mainé",
        "com.example.app/.Main\n",
        "com.example.app",
        "com.example.app/",
        "com.example.app;reboot/.Main",
        "com.example.app -c com.attacker.Category/.Main",
        "com.exämple.app/.Main",
    ],
)
def test_a_malformed_declared_component_fails_at_setup(fake_adb, component):
    with pytest.raises(ValueError, match="not a package/class component"):
        FakeAndroid(fake_adb, SERIAL, (Screen("main", component),), start="main")


@pytest.mark.parametrize(
    "component", ["com.example.app/.Main", "com.example.app/com.example.app.Main"]
)
def test_short_and_full_class_spellings_are_declarable(fake_adb, component):
    phone = FakeAndroid(fake_adb, SERIAL, (Screen("main", component),), start="main")
    assert phone.screen.name == "main"
    assert any(p.search(am_start(f"{component}")) for p in phone.allowed()["shell"])


def test_screens_are_read_only(fake_adb):
    phone = FakeAndroid(
        fake_adb, SERIAL, (Screen("main", "com.example.app/.Main"),), start="main"
    )
    with pytest.raises(TypeError):
        phone.screens["main"] = Screen("main", "com.example.app/.Main;reboot")  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError):
        phone.screens["other"] = Screen("other", "com.example.app/.Other")  # ty: ignore[invalid-assignment]


def test_allowed_validates_the_screens_again(fake_adb):
    phone = FakeAndroid(
        fake_adb, SERIAL, (Screen("main", "com.example.app/.Main"),), start="main"
    )
    phone._screens["main"] = Screen("main", "com.example.app/.Main;reboot")
    with pytest.raises(ValueError, match="not a package/class component"):
        phone.allowed()


def _server_state(server):
    return (
        [dict(d) for d in server.devices],
        {k: list(v) for k, v in server._shell.items()},
        {k: list(v) for k, v in server._exec.items()},
        {k: {kind: list(m) for kind, m in v.items()} for k, v in server._rules.items()},
        set(server._open),
    )


MAIN = Screen("main", "com.example.app/.Main")


@pytest.mark.parametrize(
    ("screens", "start", "extra"),
    [
        ((MAIN,), "main", ["invalid"]),
        ((MAIN,), "main", ["com.example.app"]),
        ((Screen("main", "com.example.app/.Main;reboot"),), "main", []),
        ((MAIN, Screen("main", "com.example.app/.Other")), "main", []),
        ((MAIN,), "nowhere", []),
    ],
    ids=["invalid-extra", "declared-extra", "bad-component", "duplicate", "start"],
)
def test_a_refused_construction_leaves_the_server_unchanged(
    fake_adb, screens, start, extra
):
    before = _server_state(fake_adb)
    with pytest.raises(ValueError):  # noqa: PT011
        FakeAndroid(fake_adb, "d1", screens, start=start, extra_packages=extra)
    assert _server_state(fake_adb) == before
    assert before == ([], {}, {}, {}, set())
    phone = FakeAndroid(fake_adb, "d1", (MAIN,), start="main")
    client = Device(adb_server=fake_adb.address, serial="d1")._client
    assert client.shell("d1", "wm size")
    with pytest.raises(AdbError):
        client.shell("d1", "input text hello")
    assert fake_adb.unexpected == ["shell:input text hello"]
    assert phone.inputs == []
    fake_adb.unexpected.clear()


# --- keyboard output per API (observed on API 24-32 and 36 emulators) ---

OLD_LINE = (
    "  mShowRequested={shown} mShowExplicitlyRequested={explicit}"
    " mShowForced=false mInputShown={shown}\n"
)
NEW_BLOCK = (
    "    mVisibilityStateComputer:\n"
    "      mRequestedShowExplicitly={shown} mShowForced=false\n"
    "      mImeHiddenByDisplayPolicy=false\n"
    "      mInputShown={shown}\n"
    "      mLastImeTargetWindow=android.os.BinderProxy@f4cef99\n"
)


def keyboard_states(fake_adb: FakeAdbServer, api: int) -> tuple[str, str]:
    """Return the input_method text with the keyboard up and with it hidden."""
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="editing", api=api)
    up = phone._dumpsys_input_method()
    phone.show("main")
    return up, phone._dumpsys_input_method()


@pytest.mark.parametrize(
    ("api", "explicit_when_shown"),
    [
        (24, True),
        (26, True),
        (28, True),
        (29, True),
        (30, True),
        (31, False),
        (32, False),
    ],
)
def test_input_method_is_one_line_on_api_24_to_32(fake_adb, api, explicit_when_shown):
    shown, hidden = keyboard_states(fake_adb, api)
    explicit = _bool(explicit_when_shown)
    assert shown.startswith(OLD_LINE.format(shown="true", explicit=explicit))
    assert hidden.startswith(OLD_LINE.format(shown="false", explicit="false"))
    assert "mVisibilityStateComputer" not in shown + hidden


@pytest.mark.parametrize("api", [33, 34, 35, 36])  # 33-35 assumed to match 36
def test_input_method_is_a_block_on_api_36(fake_adb, api):
    shown, hidden = keyboard_states(fake_adb, api)
    assert shown.startswith(NEW_BLOCK.format(shown="true"))
    assert hidden.startswith(NEW_BLOCK.format(shown="false"))
    assert "mShowRequested" not in shown + hidden


@pytest.mark.parametrize("api", [24, 31, 36])
def test_is_input_view_shown_is_no_signal(fake_adb, api):
    for state in keyboard_states(fake_adb, api):
        assert "mIsInputViewShown=true" in state


def _bool(value: object) -> str:
    return "true" if value else "false"


# --- strict by default, scoped to the serial and the service kind ---


def test_strict_is_the_default_so_an_unexpected_command_fails(fake_adb, android):
    phone = Device(adb_server=fake_adb.address)
    with pytest.raises(AdbError):
        phone._shell("input text hello")
    assert fake_adb.unexpected == ["shell:input text hello"]
    assert android.inputs == []
    fake_adb.unexpected.clear()


def test_strict_false_serves_any_command(fake_adb):
    phone = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", strict=False)
    Device(adb_server=fake_adb.address)._shell("input text hello")
    assert [e.kind for e in phone.inputs] == ["text"]
    assert fake_adb.unexpected == []


@pytest.mark.usefixtures("android")
def test_cat_and_screencap_need_exec_and_the_rest_needs_shell(fake_adb):
    client = Device(adb_server=fake_adb.address)._client
    assert client.exec_out(SERIAL, "screencap -p") == PNG
    assert client.exec_out(SERIAL, f"cat {TMP}") == b""
    assert fake_adb.unexpected == []
    with pytest.raises(AdbError):
        client.shell(SERIAL, "screencap -p")
    with pytest.raises(AdbError):
        client.shell(SERIAL, f"cat {TMP}")
    with pytest.raises(AdbError):
        client.exec_out(SERIAL, "wm size")
    assert fake_adb.unexpected == [
        "shell:screencap -p",
        f"shell:cat {TMP}",
        "exec:wm size",
    ]
    fake_adb.unexpected.clear()


@pytest.mark.usefixtures("android")
def test_the_allowlist_is_scoped_to_the_serial(fake_adb):
    other = "emulator-5556"
    client = Device(adb_server=fake_adb.address)._client
    fake_adb.add_device(other)  # a device the fake does not model
    assert client.shell(SERIAL, "wm size")
    with pytest.raises(AdbError):
        client.shell(other, "wm size")
    assert fake_adb.unexpected == ["shell:wm size (no allowlist for emulator-5556)"]
    fake_adb.unexpected.clear()


def test_two_devices_each_get_their_own_allowlist(fake_adb):
    one = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main")
    two = FakeAndroid(fake_adb, "emulator-5556", (SCREENS[0],), start="launcher")
    client = Device(adb_server=fake_adb.address, serial=SERIAL)._client
    assert client.shell(SERIAL, "wm size")
    assert client.shell("emulator-5556", "wm size")
    assert (one.serial, two.serial) == (SERIAL, "emulator-5556")
    assert client.shell(SERIAL, am_start(f"{SHOP}/.Settings")) is not None
    assert not fake_adb.unexpected
    with pytest.raises(AdbError):
        client.shell(
            "emulator-5556", am_start(f"{SHOP}/.Settings")
        )  # not declared there
    assert fake_adb.unexpected == ["shell:" + am_start(f"{SHOP}/.Settings")]
    fake_adb.unexpected.clear()


def test_a_lax_device_is_served_next_to_a_strict_one(fake_adb, android):
    lax = FakeAndroid(fake_adb, "emulator-5556", SCREENS, start="main", strict=False)
    client = Device(adb_server=fake_adb.address, serial=SERIAL)._client
    client.shell("emulator-5556", "input text hello")
    assert [e.kind for e in lax.inputs] == ["text"]
    assert fake_adb.unexpected == []
    with pytest.raises(AdbError):
        client.shell(SERIAL, "input text hello")
    assert android.inputs == []
    assert fake_adb.unexpected == ["shell:input text hello"]
    fake_adb.unexpected.clear()


def test_a_lax_device_created_first_stays_served(fake_adb):
    lax = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", strict=False)
    FakeAndroid(fake_adb, "emulator-5556", SCREENS, start="main")
    client = Device(adb_server=fake_adb.address, serial=SERIAL)._client
    client.shell(SERIAL, "input text hello")
    assert [e.kind for e in lax.inputs] == ["text"]
    assert fake_adb.unexpected == []


def test_resolve_activity_prints_the_captured_shape(device):
    assert device._shell(resolve(SHOP)) == (
        "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n"
        f"{SHOP}/.Main\nuiprobe-exit:0\n"
    )


STARTING = (
    "Starting: Intent { act=android.intent.action.MAIN"
    f" cat=[{LAUNCHER_CATEGORY}] cmp={SHOP}/.Main }}"
)


@pytest.mark.parametrize(
    ("api", "cold", "running"),
    [
        (
            36,
            ["Status: ok", "LaunchState: COLD", f"Activity: {SHOP}/.Main"],
            [
                "Warning: Activity not started, intent has been delivered to"
                " currently running top-most instance.",
                "Status: ok",
                "LaunchState: UNKNOWN (0)",
                f"Activity: {SHOP}/.Main",
            ],
        ),
        (
            24,
            ["Status: ok", f"Activity: {SHOP}/.Main", "ThisTime: 0"],
            [
                "Warning: Activity not started, its current task has been brought"
                " to the front",
                "Status: ok",
                f"Activity: {SHOP}/.Main",
                "ThisTime: 0",
            ],
        ),
    ],
)
def test_am_start_prints_the_captured_shapes(fake_adb, api, cold, running):
    FakeAndroid(fake_adb, SERIAL, SCREENS, start="launcher", api=api)
    device = Device(adb_server=fake_adb.address)
    # The full class name is echoed in the short form.
    lines = device._shell(am_start(f"{SHOP}/{SHOP}.Main")).splitlines()
    assert lines[0] == STARTING
    assert lines[1 : 1 + len(cold)] == cold
    assert lines[-2:] == ["Complete", "uiprobe-exit:0"]
    lines = device._shell(am_start(f"{SHOP}/.Main")).splitlines()
    assert lines[0] == STARTING
    assert lines[1 : 1 + len(running)] == running
    assert lines[-1] == "uiprobe-exit:0"


@pytest.mark.parametrize(("api", "status"), [(36, 1), (24, 0)])
def test_am_start_of_an_unknown_class_prints_the_captured_error(fake_adb, api, status):
    FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", api=api, strict=False)
    device = Device(adb_server=fake_adb.address)
    lines = device._shell(am_start(f"{SHOP}/.Nope")).splitlines()
    assert lines[1:] == [
        "Error type 3",
        f"Error: Activity class {{{SHOP}/{SHOP}.Nope}} does not exist.",
        f"uiprobe-exit:{status}",
    ]


# --- screen validation ---


def test_a_screen_named_back_is_refused(fake_adb):
    with pytest.raises(ValueError, match="reserved"):
        FakeAndroid(
            fake_adb, SERIAL, (Screen("back", "com.example.app/.A"),), start="back"
        )


def test_a_duplicate_screen_name_is_refused(fake_adb):
    screens = (Screen("a", "com.example.app/.A"), Screen("a", "com.example.app/.B"))
    with pytest.raises(ValueError, match="duplicate screen names"):
        FakeAndroid(fake_adb, SERIAL, screens, start="a")


def test_an_undeclared_start_is_refused(fake_adb):
    with pytest.raises(ValueError, match="'nope' is not a declared screen"):
        FakeAndroid(fake_adb, SERIAL, SCREENS, start="nope")


@pytest.mark.parametrize("field", ["go", "long_go"])
def test_an_undeclared_transition_target_is_refused(fake_adb, field):
    fields: dict[str, Any] = {field: "typo"}
    element = El((0, 0, 9, 9), **fields)
    screens = (Screen("a", "com.example.app/.A", (element,)),)
    with pytest.raises(ValueError, match="'typo' is not a declared screen"):
        FakeAndroid(fake_adb, SERIAL, screens, start="a")


def test_back_is_a_valid_transition_target(fake_adb):
    screens = (Screen("a", "com.example.app/.A", (El((0, 0, 9, 9), go="back"),)),)
    assert FakeAndroid(fake_adb, SERIAL, screens, start="a").screen.name == "a"


def test_show_and_the_dump_switches_refuse_an_undeclared_screen(android):
    with pytest.raises(ValueError, match="is not a declared screen"):
        android.show("nope")
    with pytest.raises(ValueError, match="is not a declared screen"):
        android.switch_before_dump(1, "nope")
    with pytest.raises(ValueError, match="is not a declared screen"):
        android.switch_after_dump(1, "nope")
    assert android.stack == ["main"]


# --- system packages ---

RESOLVER = "android/com.android.internal.app.ResolverActivity"


def test_a_single_segment_system_package_can_be_declared(fake_adb):
    screens = (
        Screen("main", f"{SHOP}/.Main"),
        Screen("chooser", RESOLVER, (El((0, 0, 50, 50), text="Open with"),)),
    )
    phone = FakeAndroid(fake_adb, SERIAL, screens, start="main")
    client = Device(adb_server=fake_adb.address)
    assert f"cmp={RESOLVER}" in client._shell(am_start(f"{RESOLVER}"))
    assert phone.screen.name == "chooser"
    assert client.dump().package == "android"
    assert RESOLVER in phone._dumpsys_window()
    assert client._shell(resolve("android")).endswith(f"\n{RESOLVER}\nuiprobe-exit:0\n")


def test_a_nested_class_is_declared_and_started_end_to_end(fake_adb):
    # The component goes out in single quotes; the allowlist lists the
    # declared spellings quoted the same way.
    screens = (
        Screen("home", "com.example.launcher/.Home", (El((0, 0, 9, 9)),)),
        Screen("inner", f"{SHOP}/{SHOP}.Outer$Inner", (El((0, 0, 9, 9)),)),
    )
    phone = FakeAndroid(fake_adb, SERIAL, screens, start="home")
    device = Device(adb_server=fake_adb.address)
    assert device.launcher_activity(SHOP) == f"{SHOP}/.Outer$Inner"
    start(device, SHOP)
    full = f"{SHOP}/{SHOP}.Outer$Inner\nuiprobe-exit:0\n".encode()
    phone.override(re.compile(r"^cmd package"), full)  # a full spelling read
    device._shell_text(f"am force-stop --user current {SHOP}; echo uiprobe-exit:$?")
    assert phone.screen.name == "home"
    start(device, SHOP)
    assert phone.screen.name == "inner"
    starts = [c for _, _, c in fake_adb.commands if c.startswith("am start")]
    assert starts == [
        am_start(f"'{SHOP}/.Outer$Inner'"),
        am_start(f"'{SHOP}/{SHOP}.Outer$Inner'"),
    ]
    assert fake_adb.unexpected == []
    # Unquoted, the same component is never admitted.
    assert not allowed(phone, am_start(f"{SHOP}/.Outer$Inner"))


def test_a_component_declared_in_full_is_started_in_its_short_form(fake_adb):
    screens = (
        Screen("home", "com.example.launcher/.Home", (El((0, 0, 9, 9)),)),
        Screen("main", f"{SHOP}/{SHOP}.Main", (El((0, 0, 9, 9)),)),
    )
    phone = FakeAndroid(fake_adb, SERIAL, screens, start="home")
    device = Device(adb_server=fake_adb.address)
    assert device.launcher_activity(SHOP) == f"{SHOP}/.Main"  # short, as read
    start(device, SHOP)
    assert phone.screen.name == "main"
    assert fake_adb.unexpected == []


# --- malformed commands in lax mode ---


@LAX
@pytest.mark.parametrize("command", ["input tap a b", "input text 'unbalanced"])
def test_malformed_input_is_recorded_as_unknown_not_a_crash(fake_adb, android, command):
    Device(adb_server=fake_adb.address)._shell(command)
    assert [e.kind for e in android.inputs] == ["unknown"]
    assert fake_adb.handler_errors == []


@LAX
def test_a_swipe_with_non_integer_coordinates_is_a_plain_swipe(fake_adb, android):
    Device(adb_server=fake_adb.address)._shell("input swipe a b a b 800")
    assert [(e.kind, e.point) for e in android.inputs] == [("swipe", None)]


@LAX
def test_a_malformed_non_input_command_answers_nothing(fake_adb, android):
    assert Device(adb_server=fake_adb.address)._shell("getprop 'oops") == ""
    assert android.inputs == []
    assert fake_adb.handler_errors == []


HELPER = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"


@device_options(clipboard=True)
@pytest.mark.parametrize("sent", [b"", b"cut o", b"\xe3\x81"])
def test_an_input_that_ends_before_its_line_leaves_the_clipboard(
    fake_adb, android, sent
):
    android.clipboard = "kept"
    client = Device(adb_server=fake_adb.address)._client
    client.push(SERIAL, DEVICE_JAR, b"jar")
    with client.open_exec(SERIAL, HELPER) as stream:
        stream.send(sent)
        stream._sock.shutdown(socket.SHUT_WR)
        assert stream.read_line() is None  # it ended without a word
    assert android.clipboard == "kept"
    assert android.clipboard_log == []
    assert DEVICE_JAR not in android._files  # it deleted itself all the same


@device_options(clipboard=True)
@pytest.mark.parametrize("text", ["new text", ""])
def test_a_complete_line_is_set_and_then_cleared(fake_adb, android, text):
    android.helper_timeout = 60  # so that only the byte can have cleared
    android.clipboard = "kept"
    client = Device(adb_server=fake_adb.address)._client
    client.push(SERIAL, DEVICE_JAR, b"jar")
    with client.open_exec(SERIAL, HELPER) as stream:
        stream.send(text.encode() + b"\n")
        assert stream.read_line() == b"ok"
        assert android.clipboard == text
        stream.send(b"x")
        assert stream.read_line() == b"cleared"
    assert android.clipboard == ""
    assert android.clipboard_log == ["set", "cleared"]
    assert DEVICE_JAR not in android._files


@device_options(clipboard=True)
def test_a_helper_that_gets_no_byte_clears_after_its_wait(
    fake_adb, android, monkeypatch
):
    from tests.adbwire.fake_adb_server import Stream

    waits = []
    real = Stream.wait_byte

    def wait_byte(self, timeout):
        came = real(self, timeout)
        waits.append((timeout, came))
        return came

    monkeypatch.setattr(Stream, "wait_byte", wait_byte)
    android.helper_timeout = 0.05
    client = Device(adb_server=fake_adb.address)._client
    client.push(SERIAL, DEVICE_JAR, b"jar")
    with client.open_exec(SERIAL, HELPER) as stream:
        stream.send(b"new text\n")
        assert stream.read_line() == b"ok"
        assert stream.read_line() == b"cleared"
        assert waits == [(0.05, False)]  # it waited, and nothing came
    assert android.clipboard == ""
    assert android.clipboard_log == ["set", "cleared"]


def test_the_fake_adb_server_listens_with_a_large_backlog() -> None:
    from tests.adbwire.fake_adb_server import _Server

    assert _Server.request_queue_size >= 128


def test_a_helper_whose_connection_closes_leaves_the_text(fake_adb, monkeypatch):
    # This is why uiprobe keeps the connection open until the helper said
    # "cleared".
    from adbwire.adb import AdbClient, ServerAddress

    ended = threading.Event()
    real = FakeAndroid._clip_helper

    def helper(self, stream) -> None:
        real(self, stream)
        ended.set()

    # Before the device is made: it hands the method to the server then.
    monkeypatch.setattr(FakeAndroid, "_clip_helper", helper)
    android = FakeAndroid(fake_adb, SERIAL, SCREENS, start="main", clipboard=True)
    android.helper_timeout = 60  # its own clear must not beat the close
    host, port = fake_adb.address.removeprefix("tcp:").rsplit(":", 1)
    client = AdbClient(ServerAddress(host, int(port)), timeout=2)
    client.push(SERIAL, DEVICE_JAR, b"jar")
    with client.open_exec(SERIAL, HELPER) as stream:
        stream.send(JAPANESE.encode() + b"\n")
        assert stream.read_line() == b"ok"
    assert ended.wait(5)  # the whole connection was closed
    assert android.clipboard == JAPANESE
    assert android.clipboard_log == ["set"]


@device_options(clipboard=True)
def test_the_clipboard_helper_replaces_malformed_utf_8(android, fake_adb):
    from adbwire.adb import AdbClient, ServerAddress

    android.helper_timeout = 60  # no clear before the clipboard is read

    host, port = fake_adb.address.removeprefix("tcp:").rsplit(":", 1)
    client = AdbClient(ServerAddress(host, int(port)), timeout=2)
    client.push(SERIAL, DEVICE_JAR, b"jar")
    with client.open_exec(SERIAL, HELPER) as stream:
        stream.send(b"ab\xffcd\n")  # 0xFF never occurs in UTF-8
        assert stream.read_line() == b"ok"
        assert android.clipboard == "ab\ufffdcd"
