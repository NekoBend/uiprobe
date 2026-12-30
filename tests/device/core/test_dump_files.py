"""Tests for the dump itself: its folder and file, failures and bad XML."""

from __future__ import annotations

import re
from datetime import datetime

import pytest

import uiprobe
from tests.adbwire.fake_adb_server import Fail, Reset, Stall
from tests.device.core.helpers import (
    SERIAL,
    requests_of,
    script_dump,
)
from tests.fake_device import FakeAndroid, Screen
from uiprobe import Device
from uiprobe.device.reads import _MKDIR_FAILED, _NoDumpError
from uiprobe.errors import (
    DumpError,
)


def test_dump_end_to_end(phone):
    script_dump(phone)
    screen = Device(adb_server=phone.address).dump()
    assert screen.serial == SERIAL
    assert screen.package == "com.example.shop"
    assert screen.activity == ".LoginActivity"
    assert screen.api_level == 36
    assert screen.display == (1080, 2400)
    assert [e.id for e in screen.elements][:2] == ["e1", "e2"]
    assert screen.elements[1].text == "ようこそ"
    assert screen.captured_at.utcoffset() is not None
    assert screen.captured_at.microsecond == 0
    assert isinstance(screen.captured_at, datetime)


NAME = "0123456789abcdef"
FOLDER = f"/data/local/tmp/uiprobe-{NAME}"
DUMP = f"shell:mkdir -m 700 {FOLDER} && uiautomator dump {FOLDER}/screen.xml"
READ = f"exec:cat {FOLDER}/screen.xml"
CLEAN_UP = f"shell:rm -f {FOLDER}/screen.xml; rmdir {FOLDER}"


@pytest.fixture
def named(monkeypatch):
    """Every dump gets the folder `FOLDER`."""
    monkeypatch.setattr("secrets.token_hex", lambda _nbytes: NAME)


def about_the_dump(server):
    """The requests that name a dump's folder, in the order they came."""
    return [r for r in server.requests if "/data/local/tmp" in r]


@pytest.mark.usefixtures("named")
def test_a_dump_makes_its_folder_reads_the_file_and_removes_both(phone):
    script_dump(phone)
    Device(adb_server=phone.address).dump()
    assert about_the_dump(phone) == [DUMP, READ, CLEAN_UP]


def test_each_dump_has_a_folder_of_its_own(phone):
    script_dump(phone)
    device = Device(adb_server=phone.address)
    device.dump()
    device.dump()
    made = [r.split()[3] for r in requests_of(phone, "shell:mkdir ")]
    removed = [r.rsplit(" ", 1)[1] for r in requests_of(phone, "shell:rm ")]
    assert made == removed
    assert len(set(made)) == 2


@pytest.mark.usefixtures("named")
@pytest.mark.parametrize(
    ("output", "reason"),
    [
        (f"mkdir: '{FOLDER}': File exists\n", f"mkdir: '{FOLDER}': File exists"),
        (
            f"mkdir: '{FOLDER}': No space left on device\r\n",
            f"mkdir: '{FOLDER}': No space left on device",
        ),
        (
            f"mkdir: \x1b[31m'{FOLDER}': Permission denied\n",
            f"mkdir: '{FOLDER}': Permission denied",
        ),
        (
            f"\r\n \tmkdir: '{FOLDER}': File exists\n",
            f"mkdir: '{FOLDER}': File exists",
        ),
        (
            "/system/bin/sh: mkdir: inaccessible or not found\n",
            "/system/bin/sh: mkdir: inaccessible or not found",
        ),
        ("sh: mkdir: not found\n", "sh: mkdir: not found"),
        ("/system/bin/sh: 1: mkdir: not found\n",) * 2,
        ("sh: <stdin>[1]: mkdir: not found\n",) * 2,
        ("sh: line 1: mkdir: not found\n",) * 2,
    ],
    ids=[
        "exists",
        "no space",
        "no right",
        "white space first",
        "no mkdir",
        "short name of the shell",
        "line number",
        "line in brackets",
        "word and line number",
    ],
)
def test_a_folder_that_cannot_be_made_ends_the_dump(phone, output, reason):
    script_dump(phone)
    phone.on_shell(SERIAL, re.compile(r"^mkdir "), output.encode(), first=True)
    with pytest.raises(DumpError) as caught:
        Device(adb_server=phone.address).dump()
    assert type(caught.value) is _NoDumpError
    assert caught.value.code == "dump_failed"
    assert caught.value.message == (
        "the folder for the dump could not be made on the device"
        f" (the device said: {reason.strip()})"
    )
    assert caught.value.details == {
        "output": output.strip(),
        "device_reason": reason.strip(),
    }
    # Nothing is read, and nothing is removed: there is nothing of this dump.
    assert about_the_dump(phone) == [DUMP]


@pytest.mark.usefixtures("named")
@pytest.mark.parametrize(
    "output",
    [
        b"",
        b"ERROR: could not get idle state.\n",
        # A word of mkdir that does not begin the output is not about the folder.
        b"ERROR: mkdir: cannot create cache\n",
        b"WARNING: linker\nmkdir: cannot create cache\n",
        b"push: mkdir: cannot create cache\n",
        b"sh: uiautomator: mkdir failed\n",
        b"mkdirs: failed\n",
        # A message that was cut does not say that the folder was not made.
        b"mkdir:",
        b"mkdir: ",
        b"mkdir: \n",
        f"mkdir: '{FOLDER}': File ex".encode(),
        b"/system/bin/sh: mkdir: inacc",
    ],
)
def test_a_dump_that_fails_in_its_folder_is_cleaned_up(phone, output):
    script_dump(phone)
    phone.on_shell(SERIAL, re.compile(r"^mkdir "), output, first=True)
    with pytest.raises(DumpError, match=r"^uiautomator dump failed"):
        Device(adb_server=phone.address).dump()
    assert about_the_dump(phone) == [DUMP, CLEAN_UP]


def test_a_long_answer_without_a_line_end_is_judged_at_once():
    # Compared with a line that ends: a search that starts again at each character
    # would need minutes here.
    assert _MKDIR_FAILED.match("mkdir: " + "x" * 1_000_000) is None
    assert _MKDIR_FAILED.match("mkdir: " + "x" * 1_000_000 + "\n") is not None


@pytest.mark.usefixtures("named")
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (Fail("closed"), uiprobe.AdbError),
        (Reset(), uiprobe.AdbError),
        (Stall(), DumpError),
        (Stall(b"mkdir:"), DumpError),
    ],
    ids=["refused", "connection lost", "timeout", "timeout in a message"],
)
def test_a_dump_without_a_whole_answer_is_cleaned_up(phone, monkeypatch, answer, error):
    # It may have made the folder and written the file.
    monkeypatch.setattr("uiprobe.device.reads.DUMP_TIMEOUT", 0.2)
    script_dump(phone)
    phone.on_shell(SERIAL, re.compile(r"^mkdir "), answer, first=True)
    with pytest.raises(error):
        Device(adb_server=phone.address).dump()
    assert about_the_dump(phone) == [DUMP, CLEAN_UP]


@pytest.mark.usefixtures("named")
def test_a_folder_that_is_gone_before_the_dump_gives_no_dump(fake_adb, monkeypatch):
    # uiautomator says that it dumped, also when it could not write the file.
    screen = Screen("main", "com.example.shop/.Main", ())
    android = FakeAndroid(fake_adb, SERIAL, (screen,), start="main")
    monkeypatch.setattr(android, "_make_folder", lambda _folder, _mode: b"")
    with pytest.raises(DumpError) as caught:
        Device(adb_server=fake_adb.address).dump()
    assert type(caught.value) is _NoDumpError
    assert caught.value.code == "dump_failed"
    assert caught.value.message == "UI dump is not well-formed XML"
    assert android.dumps == 1
    assert about_the_dump(fake_adb) == [DUMP, READ, CLEAN_UP]


@pytest.mark.usefixtures("named")
def test_the_message_of_a_failed_cat_is_no_dump(phone):
    # The device may send what cat prints as an error in place of the file.
    script_dump(phone)
    phone._exec[SERIAL].clear()
    message = f"cat: {FOLDER}/screen.xml: No such file or directory\n"
    phone.on_exec(SERIAL, re.compile(r"^cat "), message.encode())
    with pytest.raises(DumpError) as caught:
        Device(adb_server=phone.address).dump()
    assert caught.value.code == "dump_failed"
    assert caught.value.message == "UI dump is not well-formed XML"
    assert about_the_dump(phone) == [DUMP, READ, CLEAN_UP]


@pytest.mark.usefixtures("named")
def test_a_folder_that_is_there_already_is_left_as_it_is(fake_adb):
    screen = Screen("main", "com.example.shop/.Main", ())
    android = FakeAndroid(fake_adb, SERIAL, (screen,), start="main")
    android.folders[FOLDER] = 0o755
    android._files[f"{FOLDER}/screen.xml"] = b"another file"
    with pytest.raises(DumpError, match="File exists"):
        Device(adb_server=fake_adb.address).dump()
    assert android.dumps == 0
    assert android.folders == {FOLDER: 0o755}
    assert android._files == {f"{FOLDER}/screen.xml": b"another file"}


@pytest.mark.parametrize("fails", [False, True], ids=["dumped", "failed"])
def test_a_dump_leaves_nothing_on_the_device(fake_adb, fails):
    screen = Screen("main", "com.example.shop/.Main", ())
    android = FakeAndroid(fake_adb, SERIAL, (screen,), start="main")
    seen: list[dict[str, int]] = []
    android.dump_hooks[1] = lambda: seen.append(dict(android.folders))
    if fails:
        android.faults.fail_dumps.add(1)
        with pytest.raises(DumpError, match="could not get idle state"):
            Device(adb_server=fake_adb.address).dump()
    else:
        Device(adb_server=fake_adb.address).dump()
    [during] = seen
    assert list(during.values()) == [0o700]
    assert android.folders == {}
    assert android._files == {}


def test_dump_removes_file_when_cat_fails(phone):
    script_dump(phone)
    phone._exec[SERIAL].clear()
    phone.on_exec(SERIAL, re.compile(r"^cat "), Fail("read failed"))
    with pytest.raises(uiprobe.AdbError):
        Device(adb_server=phone.address).dump()
    assert len(requests_of(phone, "shell:rm -f ")) == 1


def test_dump_failure_keeps_the_original_error(phone):
    phone.on_shell(
        SERIAL,
        re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "),
        b"ERROR: " + b"x" * 800,
    )
    with pytest.raises(DumpError) as caught:
        Device(adb_server=phone.address).dump()
    output = caught.value.details["output"]
    assert isinstance(output, str)
    assert output.startswith("ERROR: x")
    assert len(output) == 500
    # The clean-up names exactly the dump's own file and folder, whatever the
    # output says.
    [dump] = requests_of(phone, "shell:mkdir ")
    folder = dump.split()[3]
    assert requests_of(phone, "shell:rm ") == [
        f"shell:rm -f {folder}/screen.xml; rmdir {folder}"
    ]


@pytest.mark.parametrize(
    "answer",
    [Fail("rm refused"), b"rmdir: /data/local/tmp/x: Directory not empty\n"],
    ids=["refused", "not empty"],
)
def test_dump_ignores_failing_cleanup(phone, answer):
    script_dump(phone)
    phone.on_shell(SERIAL, re.compile(r"^rm "), answer, first=True)
    assert Device(adb_server=phone.address).dump().package == "com.example.shop"


def test_dump_cleanup_error_does_not_mask_dump_error(phone):
    phone.on_shell(SERIAL, re.compile(r"^rm "), Fail("rm refused"))
    phone.on_shell(
        SERIAL, re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "), b"ERROR: no"
    )
    with pytest.raises(DumpError):
        Device(adb_server=phone.address).dump()


def test_dump_bad_xml_is_a_dump_error(phone):
    script_dump(phone)
    phone._exec[SERIAL].clear()
    phone.on_exec(SERIAL, re.compile(r"^cat "), b"<hierarchy><node")
    with pytest.raises(DumpError):
        Device(adb_server=phone.address).dump()
    assert len(requests_of(phone, "shell:rm -f ")) == 1


@pytest.mark.parametrize("output", [b"", b"  \n"], ids=["empty", "blank"])
def test_a_missing_dump_file_is_told_apart_from_bad_xml(phone, output):
    # A caller of the library can tell that nothing came out; the code and the
    # message are those of any unusable dump.
    script_dump(phone)
    phone._exec[SERIAL].clear()
    phone.on_exec(SERIAL, re.compile(r"^cat "), output)
    with pytest.raises(DumpError) as caught:
        Device(adb_server=phone.address).dump()
    assert type(caught.value) is _NoDumpError
    assert caught.value.code == "dump_failed"
    assert caught.value.message == "UI dump is not well-formed XML"
    phone._exec[SERIAL].clear()
    phone.on_exec(SERIAL, re.compile(r"^cat "), b"<other/>")
    with pytest.raises(DumpError) as caught:
        Device(adb_server=phone.address).dump()
    assert type(caught.value) is DumpError


def test_dump_empty_hierarchy(phone):
    script_dump(phone)
    phone._exec[SERIAL].clear()
    phone.on_exec(SERIAL, re.compile(r"^cat "), b"<hierarchy rotation='0'/>")
    screen = Device(adb_server=phone.address).dump()
    assert (screen.package, screen.display, screen.elements) == ("", (0, 0), ())
