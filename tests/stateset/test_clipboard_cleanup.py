"""Tests for the removal of the clipboard helper's file from the device.

One command proves the device, removes the helper's jar and its compiled
copies, and prints fixed markers; `_remove_helper` says True only when all of
them say that everything is gone. The command is compared as text and answered
by the fake device; no shell runs it here.
"""

from __future__ import annotations

import pytest

from adbwire import adb
from stateset.clipboard import _ClipboardSetMixin
from tests.adbwire.fake_adb_server import Fail, Reset
from tests.fake_device import El, FakeAndroid, Screen
from tests.pin_requests import IDENTITY, LISTING, violations
from uiprobe.device import Device

SERIAL = "emulator-5554"
SCREENS = (Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="A"),)),)
JAR = "/data/local/tmp/uiprobe-clip.jar"
NEW_BOOT = "11111111-2222-3333-4444-555555555555"
# The whole command for the fake device's boot id, typed out: no part of it is
# taken from the module, so a change of one character fails the tests.
CLEANUP = (
    'if [ "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)" ='
    " 3ea6a12b-8379-445f-852a-73a2c4c3ff17 ]; then"
    " rm -f /data/local/tmp/uiprobe-clip.jar; echo uiprobe-rm:$?;"
    " if [ -e /data/local/tmp/uiprobe-clip.jar ]; then echo uiprobe-jar:present;"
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


class ClipDevice(Device, _ClipboardSetMixin):
    """The reading device with the clipboard methods, for these tests only."""


@pytest.fixture
def android(fake_adb) -> FakeAndroid:
    """A device with the helper's jar on it."""
    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="main", clipboard=True, transport_id=7
    )
    android._files[JAR] = b"jar"
    return android


@pytest.fixture
def device(android, fake_adb) -> ClipDevice:
    """A pinned device; the requests recorded are those after the pin."""
    assert android.serial == SERIAL
    device = ClipDevice(adb_server=fake_adb.address, pin=True)
    fake_adb.requests.clear()
    return device


def removals(fake_adb) -> list[str]:
    """Every command sent that names the helper's file."""
    return [c for _, _, c in fake_adb.commands if "uiprobe-clip" in c]


# --- the command ---


def test_the_command_is_this_text(device):
    assert device._cleanup_command() == CLEANUP


def test_the_command_names_three_files_and_removes_no_folder(device):
    command = device._cleanup_command()
    assert "for n in odex vdex art" in command
    assert command.count("rm -f ") == 2  # the jar, and one copy at a time
    assert "rm -r" not in command
    assert "rmdir" not in command
    assert "dalvik" not in command
    assert SERIAL not in command


def test_the_command_counts_a_failed_removal_as_a_remaining_file(device):
    command = device._cleanup_command()
    assert 'rm -f "$d/uiprobe-clip.$n" || left=1;' in command
    assert 'if [ -e "$d/uiprobe-clip.$n" ]; then left=1; fi;' in command


@pytest.mark.parametrize("folder", ["/data/local/tmp/oat", '"$d"'])
def test_the_command_checks_for_a_link_before_it_takes_a_folder(device, folder):
    # The other way round, a link to a folder would be followed.
    command = device._cleanup_command()
    assert command.count(f"[ -L {folder} ]") == 1
    assert command.index(f"[ -L {folder} ]") < command.index(f"[ -d {folder} ]")


@pytest.mark.parametrize("folder", ["/data/local/tmp/oat", '"$d"'])
def test_the_command_checks_that_a_folder_can_be_read_searched_and_listed(
    device, folder
):
    assert (
        f"if [ ! -r {folder} ] || [ ! -x {folder} ]"
        f" || ! ls {folder} >/dev/null 2>&1; then left=1; else"
    ) in device._cleanup_command()


def test_a_boot_id_with_shell_characters_is_quoted(device):
    # A boot id read from a device is a plain UUID; the quoting is a second guard.
    device._pinned_identity = device._pinned_identity._replace(boot_id="a b; $(id) 'c'")
    command = device._cleanup_command()
    assert command.startswith(
        'if [ "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)" ='
        """ 'a b; $(id) '"'"'c'"'"'' ]; then rm -f """
    )


@pytest.mark.usefixtures("android")
def test_there_is_no_command_and_no_request_without_a_pinned_identity(fake_adb):
    device = ClipDevice(adb_server=fake_adb.address)
    fake_adb.requests.clear()
    assert device._cleanup_command() is None
    assert device._remove_helper() is False
    assert fake_adb.requests == []


def test_there_is_no_command_and_no_request_without_a_boot_id(android, fake_adb):
    android.boot_id = None
    device = ClipDevice(adb_server=fake_adb.address, pin=True)
    fake_adb.requests.clear()
    assert device._cleanup_command() is None
    assert device._remove_helper() is False
    assert fake_adb.requests == []


# --- the request ---


def test_the_removal_is_one_request_on_the_pinned_transport(device, android, fake_adb):
    assert device._remove_helper() is True
    assert fake_adb.requests == [
        "host:devices-l",  # the pin check
        "host:transport-id:7",
        f"shell:{CLEANUP}",
    ]
    assert JAR not in android._files


def test_the_removal_follows_the_same_device_to_a_new_transport(
    device, android, fake_adb
):
    fake_adb.devices[0]["transport_id"] = 8
    assert device._remove_helper() is True
    assert fake_adb.requests[-2:] == ["host:transport-id:8", f"shell:{CLEANUP}"]
    assert JAR not in android._files


def test_another_device_under_the_serial_is_sent_no_removal(device, android, fake_adb):
    fake_adb.devices[0]["transport_id"] = 8
    android.boot_id = NEW_BOOT
    assert device._remove_helper() is False
    assert removals(fake_adb) == []
    assert JAR in android._files


@pytest.mark.parametrize("same", [True, False], ids=["same", "other"])
def test_after_a_failed_request_the_removal_proves_the_device_first(
    device, android, fake_adb, same
):
    # The number is the pinned one all the time: only the identity tells.
    with pytest.raises(RuntimeError):
        device._call(stop, strict=False, changing=False)  # the proof is stale now
    if not same:
        android.boot_id = NEW_BOOT
    assert device._remove_helper() is same
    assert violations(fake_adb.requests, 7, same=same) == []
    services = [r for r in fake_adb.requests if not r.startswith("host:")]
    removal = [f"shell:{CLEANUP}"] if same else []
    assert services == [IDENTITY, *removal]
    assert (JAR in android._files) is not same


def test_a_pin_that_failed_before_sends_nothing(device, fake_adb):
    with pytest.raises(RuntimeError):
        device._call(stop, strict=False, changing=False)  # the proof is stale now
    fake_adb.devices[0]["state"] = "unauthorized"  # and cannot be made again
    assert device._remove_helper() is False
    fake_adb.devices[0]["state"] = "device"
    assert device._remove_helper() is False
    # The list before the request that failed, and the one that ended the pin.
    assert fake_adb.requests == [LISTING, LISTING]


def stop(_pin: dict[str, int]) -> None:
    msg = "the request failed"
    raise RuntimeError(msg)


def test_a_device_that_stays_away_is_sent_no_removal(device, fake_adb):
    now = [1000.0]
    device._clock = lambda: now[0]
    device._sleep = lambda seconds: now.append(now.pop() + seconds)
    fake_adb.devices.clear()
    assert device._remove_helper() is False
    assert set(fake_adb.requests) == {LISTING}


def test_a_proof_that_goes_stale_on_the_connection_stops_the_removal(
    device, android, fake_adb, monkeypatch
):
    real = adb._send_request

    def send_request(sock, request):
        answer = real(sock, request)
        if request.startswith("host:transport"):
            device._epoch += 1  # the transport is selected, nothing is sent yet
        return answer

    monkeypatch.setattr(adb, "_send_request", send_request)
    assert device._remove_helper() is False
    assert fake_adb.requests == [LISTING, "host:transport-id:7"]
    assert JAR in android._files


# --- the answer ---


@pytest.mark.parametrize(
    "answer",
    [
        b"uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\r\nuiprobe-jar:gone\r\nuiprobe-oat:gone\r\n",
        b"WARNING: linker\nuiprobe-rm:0\nuiprobe-jar:gone\n\xff\nuiprobe-oat:gone\n",
    ],
    ids=["LF", "CRLF", "other lines between"],
)
def test_the_three_markers_on_lines_of_their_own_confirm_the_removal(
    device, android, answer
):
    android.override(CLEANUP, answer)
    assert device._remove_helper() is True


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"uiprobe-jar:gone\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nuiprobe-jar:gone\n",
        b"uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:gon",
        b"uiprobe-rm:0 uiprobe-jar:gone uiprobe-oat:gone\n",
        b"uiprobe-rm:01\nuiprobe-jar:gone\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nxuiprobe-jar:gone\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:gone?\n",
        b"uiprobe-rm:1\nuiprobe-jar:gone\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nuiprobe-jar:present\nuiprobe-oat:gone\n",
        b"uiprobe-rm:0\nuiprobe-jar:gone\nuiprobe-oat:present\n",
        b"uiprobe-identity:mismatch\n",
    ],
    ids=[
        "nothing",
        "no rm",
        "no jar",
        "no oat",
        "cut line",
        "one line",
        "longer rm",
        "text before jar",
        "text after oat",
        "rm failed",
        "jar present",
        "oat present",
        "mismatch",
    ],
)
def test_an_answer_with_a_marker_missing_cut_or_different_is_not_confirmed(
    device, android, answer
):
    android.override(CLEANUP, answer)
    assert device._remove_helper() is False


@pytest.mark.parametrize("last", [False, True], ids=["first", "last"])
@pytest.mark.parametrize(
    "marker",
    [
        b"uiprobe-rm:1",
        b"uiprobe-jar:present",
        b"uiprobe-oat:present",
        b"uiprobe-identity:mismatch",
        b"uiprobe-jar:",
    ],
)
def test_a_marker_that_says_otherwise_is_not_outweighed_by_the_other_three(
    device, android, marker, last
):
    gone = [b"uiprobe-rm:0", b"uiprobe-jar:gone", b"uiprobe-oat:gone"]
    lines = [*gone, marker] if last else [marker, *gone]
    android.override(CLEANUP, b"\r\n".join(lines) + b"\r\n")
    assert device._remove_helper() is False


@pytest.mark.parametrize("answer", [Fail("closed"), Reset()], ids=["refused", "reset"])
def test_an_adb_error_does_not_confirm_the_removal(device, android, fake_adb, answer):
    android.override(CLEANUP, answer)
    assert device._remove_helper() is False
    assert removals(fake_adb) == [CLEANUP]  # sent once, not again


def test_a_device_that_finds_another_boot_id_removes_nothing(device, android):
    android.cleanup_sees_another_device = True
    assert device._remove_helper() is False
    assert JAR in android._files


def test_a_jar_that_cannot_be_removed_is_not_confirmed(device, android):
    android.jar_rm_denied = True
    assert device._remove_helper() is False
    assert JAR in android._files


# --- the compiled copies ---


def test_the_compiled_copies_are_removed_and_other_files_stay(device, android):
    android.oat = {
        "x86_64/uiprobe-clip.odex",
        "x86_64/uiprobe-clip.vdex",
        "arm64/uiprobe-clip.art",
        "x86_64/other.odex",
    }
    assert device._remove_helper() is True
    assert android.oat == {"x86_64/other.odex"}


@pytest.mark.parametrize("option", ["oat_rm_denied", "oat_linked", "oat_unlistable"])
def test_compiled_copies_that_may_stay_are_reported_though_the_jar_is_gone(
    device, android, option
):
    android.oat = {"x86_64/uiprobe-clip.odex"}
    setattr(android, option, True)
    assert device._remove_helper() is False
    assert JAR not in android._files
    assert android.oat == {"x86_64/uiprobe-clip.odex"}
