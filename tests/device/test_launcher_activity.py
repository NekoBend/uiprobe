"""`Device.launcher_activity`: the read, and which output names an activity.

No command of uiprobe uses it; tools that start apps do. They start what it
returns, so anything but the known shape has to be refused.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from adbwire.select import PIN_NOT_PROVEN
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import Device
from uiprobe.errors import DeviceNotFoundError, LaunchFailedError

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
SETTINGS = "com.android.settings"
READ = re.compile(r"^cmd package resolve-activity ")
# The line that the emulators (API 24 and 36) and a Samsung phone (API 36) printed
# before the component of Settings; the phone ended its lines in CR LF.
INFO = b"priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true"
DONE = b"uiprobe-exit:0\n"


def read_of(package: str) -> str:
    """The one request for `package`, typed out."""
    return (
        "cmd package resolve-activity --brief -c android.intent.category.LAUNCHER"
        f" {package}; echo uiprobe-exit:$?"
    )


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    element = El((0, 0, 9, 9), text="A")
    screens = (
        Screen("main", f"{SHOP}/.Main", (element,)),
        Screen("settings", f"{SETTINGS}/.Settings", (element,)),
    )
    return FakeAndroid(fake_adb, SERIAL, screens, start="main", transport_id=7)


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def refused(device: Device, package: str = SHOP) -> LaunchFailedError:
    with pytest.raises(LaunchFailedError) as info:
        device.launcher_activity(package)
    assert info.value.details["package"] == package
    assert info.value.details["reason"] == "launcher_unreadable"
    return info.value


def test_it_is_one_read_of_the_launcher(device, fake_adb) -> None:
    assert device.launcher_activity(SHOP) == f"{SHOP}/.Main"
    assert fake_adb.commands == [(SERIAL, "shell", read_of(SHOP))]


@pytest.mark.parametrize("end", [b"\n", b"\r\n"], ids=["emulators", "samsung"])
def test_the_captured_output_of_settings_is_read(device, android, end) -> None:
    lines = [INFO, b"com.android.settings/.Settings"]
    android.override(READ, b"".join(line + end for line in lines) + DONE)
    assert device.launcher_activity(SETTINGS) == f"{SETTINGS}/.Settings"


@pytest.mark.parametrize("end", [b"\n", b"\r\n"], ids=["emulators", "samsung"])
def test_a_package_without_a_launcher_is_refused_with_what_was_printed(
    device, android, end
) -> None:
    android.override(READ, b"No activity found" + end + DONE)
    error = refused(device)
    assert error.code == "launch_failed"
    assert error.details == {
        "package": SHOP,
        "reason": "launcher_unreadable",
        "output": "No activity found",
    }
    assert error.message == (
        f"the launcher activity of {SHOP} could not be read on this device,"
        " so it was not started; the output began 'No activity found'"
    )


@pytest.mark.parametrize(
    ("output", "component"),
    [
        (b"com.example.shop/.Main\n", f"{SHOP}/.Main"),
        (b"com.example.shop/.Main\r\n", f"{SHOP}/.Main"),
        (b"\ncom.example.shop/.Main\n\n", f"{SHOP}/.Main"),
        (b"com.example.shop/com.example.shop.Main\n", f"{SHOP}/{SHOP}.Main"),
        (b"com.example.shop/a.b.C$Inner_1\n", f"{SHOP}/a.b.C$Inner_1"),
        (b"com.example.shop/.9a\n", f"{SHOP}/.9a"),
        (b"com.example.shop/." + b"a" * 254 + b"\n", f"{SHOP}/." + "a" * 254),
        (
            b"priority=-5 preferredOrder=0 match=0x108000 specificIndex=-1"
            b" isDefault=false\npriority=0 preferredOrder=1 match=0xfff"
            b" specificIndex=-2 isDefault=true\ncom.example.shop/.Main\n",
            f"{SHOP}/.Main",
        ),
    ],
)
def test_the_known_shapes_are_accepted(device, android, output, component) -> None:
    android.override(READ, output + DONE)
    assert device.launcher_activity(SHOP) == component


@pytest.mark.parametrize(
    "output",
    [
        b"",
        b"\n\n",
        b"com.example.other/.Main\n",
        b"com.example.shopx/.Main\n",
        b"com.example.sho/.Main\n",
        b"com.example.shop/.Main\ncom.example.shop/.Other\n",
        b"com.example.shop/.Main\n" + INFO + b"\n",
        INFO + b"\n",
        INFO.replace(b"=true", b"=maybe") + b"\ncom.example.shop/.Main\n",
        b"priority=0 match=0x108000\ncom.example.shop/.Main\n",
        b"Warning: something\ncom.example.shop/.Main\n",
        b"com.example.shop/.Main extra\n",
        b" com.example.shop/.Main\n",
        b"com.example.shop/.Main \n",
        b"com.example.shop/\n",
        b"com.example.shop\n",
        b"com.example.shop/.Ma;in\n",
        b"com.example.shop/..Main\n",
        b"com.example.shop/.M\xc3\xa4in\n",
        b"com.example.shop/." + b"a" * 255 + b"\n",
        b"Error: java.lang.SecurityException\n",
        b"com.example.shop/.Main\x0bcom.example.shop/.Main\n",
    ],
)
def test_any_other_output_is_refused(device, android, output) -> None:
    # The body is at fault: the exit marker after it is in order.
    android.override(READ, output + DONE)
    refused(device)


@pytest.mark.parametrize(
    "output",
    [
        b"com.example.shop/.Main\n",  # the marker never came: cut short
        b"com.example.shop/.Main",
        b"com.example.shop/.Main\nuiprobe-exit:",
        b"com.example.shop/.Main\nuiprobe-exit:1\n",
        b"com.example.shop/.Main\nuiprobe-exit:255\n",
        b"com.example.shop/.Main\nuiprobe-exit:00\n",
        b"com.example.shop/.Main\nuiprobe-exit:0 \n",
        b"com.example.shop/.Main\nuiprobe-exit:0\nmore\n",
        b"com.example.shop/.Main\nuiprobe-exit:0\nuiprobe-exit:0\n",
        b"com.example.shop/.Mainuiprobe-exit:0\n",
        DONE,
    ],
)
def test_the_exit_marker_has_to_come_last_and_say_0(device, android, output) -> None:
    android.override(READ, output)
    refused(device)


def test_what_was_printed_is_escaped_and_cut(device, android) -> None:
    android.override(READ, b"\n\x1b[2Jbad" + b"a" * 300 + b"\n" + DONE)
    error = refused(device)
    shown = error.details["output"]
    assert isinstance(shown, str)
    assert shown.startswith("\\x1b[2Jbadaaa")
    assert len(shown) < 220
    assert "\x1b" not in error.message


@pytest.mark.parametrize(
    "package", ["", "shop", "com..shop", "com.shop;reboot", "com.shop\n", "com.shöp"]
)
def test_a_bad_package_name_sends_nothing(device, fake_adb, package) -> None:
    before = list(fake_adb.requests)
    with pytest.raises(ValueError, match="not a valid package name"):
        device.launcher_activity(package)
    assert fake_adb.requests == before


@pytest.mark.parametrize("package", [None, 5, b"com.shop"])
def test_a_package_that_is_no_text_sends_nothing(device, fake_adb, package) -> None:
    before = list(fake_adb.requests)
    with pytest.raises(TypeError):
        device.launcher_activity(package)
    assert fake_adb.requests == before


@pytest.mark.usefixtures("android")
def test_the_strict_read_goes_only_to_a_device_that_needs_no_new_proof(
    fake_adb,
) -> None:
    # A tool that starts what it read uses this form: the read must not prove the
    # device anew between its check and its start.
    device = Device(adb_server=fake_adb.address, pin=True)
    assert device._launcher_activity(SHOP, strict=True) == f"{SHOP}/.Main"
    fake_adb.devices[0]["transport_id"] = 8
    since = len(fake_adb.commands)
    with pytest.raises(DeviceNotFoundError) as info:
        device._launcher_activity(SHOP, strict=True)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert fake_adb.commands[since:] == []
    # The plain read proves the device on its new number, and goes out.
    assert device._launcher_activity(SHOP) == f"{SHOP}/.Main"
    assert device.transport_id == 8
