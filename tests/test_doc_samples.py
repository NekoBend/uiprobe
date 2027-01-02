"""The sample output in README.md and docs/ is what the commands print.

Each ```console block there shows commands (`$ uiprobe ...`) with their output. They
run here against a fake device that shows the login screen of
tests/data/dump_login.xml, and have to print the same lines. The samples that need
another screen are named in `NOT_RUN`.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.device.core.helpers import dumped
from uiprobe import cli

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
LOGIN_XML = (Path(__file__).parent / "data" / "dump_login.xml").read_bytes()
SERIAL = "emulator-5554"
BLOCK = re.compile(r"^```console\n(.*?)^```$", re.MULTILINE | re.DOTALL)
NOT_RUN = {
    "uiprobe -s emulator-5554 dump --brief",  # a settings screen
    "uiprobe -s emulator-5554 screenshot -o login.png",  # a picture of 84213 bytes
    "uiprobe -s SERIAL diagnose tap-window",  # a window list that cannot be read
}


def samples(text: str) -> list[tuple[str, str]]:
    """Each command in the console blocks of `text`, with the output shown for it."""
    found = []
    for block in BLOCK.findall(text):
        before, *parts = re.split(r"^\$ ", block, flags=re.MULTILINE)
        assert before == "", f"output without a command: {before!r}"
        for part in parts:
            command, _, output = part.partition("\n")
            found.append((command, output))
    return found


SAMPLES = [
    pytest.param(command, output, id=f"{path.name}: {command}")
    for path in FILES
    for command, output in samples(path.read_text(encoding="utf-8"))
    if command not in NOT_RUN
]


def test_the_samples_are_found() -> None:
    text = "```console\n$ a b\n1\n2\n$ c\n```\n\n```sh\n$ d\n```\n"
    assert samples(text) == [("a b", "1\n2\n"), ("c", "")]
    everything = {
        command
        for path in FILES
        for command, _ in samples(path.read_text(encoding="utf-8"))
    }
    assert everything >= NOT_RUN
    assert {"README.md", "commands.md"} <= {
        path.name for path in FILES if BLOCK.search(path.read_text(encoding="utf-8"))
    }


@pytest.fixture
def phone(fake_adb: FakeAdbServer) -> FakeAdbServer:
    """The two devices of the samples; the ready one shows the login screen."""
    fake_adb.add_device(SERIAL, model="sdk_gphone64_x86_64")
    fake_adb.add_device("0123456789ABCDEF", "unauthorized")
    fake_adb.on_shell(SERIAL, "getprop ro.build.version.sdk", b"36\n")
    fake_adb.on_shell(SERIAL, "getprop ro.kernel.qemu", b"1\n")
    fake_adb.on_shell(
        SERIAL,
        "dumpsys window",
        b"  mFocusedApp=ActivityRecord{1 u0 com.example.shop/.LoginActivity t3}\n",
    )
    fake_adb.on_shell(
        SERIAL, re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "), dumped
    )
    fake_adb.on_exec(SERIAL, re.compile(r"^cat "), LOGIN_XML)
    return fake_adb


@pytest.mark.parametrize(("command", "output"), SAMPLES)
def test_a_sample_shows_what_the_command_prints(
    command: str,
    output: str,
    phone: FakeAdbServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    program, *argv = shlex.split(command)
    assert program == "uiprobe"
    code = cli.run([*argv, "--adb-server", phone.address])
    captured = capsys.readouterr()
    assert (code, captured.err) == (0, "")
    assert captured.out == output
