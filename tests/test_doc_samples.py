"""The sample output in README.md and docs/ is what the commands print.

Each ```console block there shows commands (`$ uiprobe ...`) with their output. They
run here against a fake device that shows the login screen of
tests/data/dump_login.xml, and have to print the same lines. The samples that need
another screen are named in `NOT_RUN`, each with its file.
"""

from __future__ import annotations

import re
import shlex
import textwrap
from collections import Counter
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
# A block in a list is indented; its lines lose what stands before the fence.
BLOCK = re.compile(
    r"^ *```console[ \t]*\n(.*?)^ *`{3,}[ \t]*$", re.MULTILINE | re.DOTALL
)
# Every line that could begin such a block, also in a form that `BLOCK` does not read.
FENCE = re.compile(
    r"^[ \t>]*(?:`{3,}|~{3,})[ \t]*console\b", re.MULTILINE | re.IGNORECASE
)
NOT_RUN = {
    # A settings screen; test_dump_brief.py makes it.
    ("docs/commands.md", "uiprobe -s emulator-5554 dump --brief"),
    # A picture of 84213 bytes.
    ("docs/commands.md", "uiprobe -s emulator-5554 screenshot -o login.png"),
    # A window list that cannot be read; test_windowdiag.py has it.
    ("docs/commands.md", "uiprobe -s SERIAL diagnose tap-window"),
}


def samples(text: str) -> list[tuple[str, str]]:
    """Each command in the console blocks of `text`, with the output shown for it."""
    found = []
    blocks = BLOCK.findall(text)
    assert len(blocks) == len(FENCE.findall(text)), "a console block is not read"
    for block in blocks:
        code = textwrap.dedent(block)
        before, *parts = re.split(r"^\$ ", code, flags=re.MULTILINE)
        assert before == "", f"output without a command: {before!r}"
        for part in parts:
            command, _, output = part.partition("\n")
            found.append((command, output))
    return found


ALL = [
    (path.relative_to(ROOT).as_posix(), command, output)
    for path in FILES
    for command, output in samples(path.read_text(encoding="utf-8"))
]
SAMPLES = [
    pytest.param(command, output, id=f"{where}: {command}")
    for where, command, output in ALL
    if (where, command) not in NOT_RUN
]


def test_the_blocks_are_read() -> None:
    text = "```console\n$ a b\n1\n2\n$ c\n```\n\n```sh\n$ d\n```\n"
    assert samples(text) == [("a b", "1\n2\n"), ("c", "")]
    assert samples("- so:\n\n  ```console \n  $ a\n  1\n    2\n  ````\t\n") == [
        ("a", "1\n  2\n")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "~~~console\n$ a\n~~~\n",
        "````console\n$ a\n````\n",
        "``` console\n$ a\n```\n",
        "```console title\n$ a\n```\n",
        "```console\n$ a\n",
        "```console\n1\n$ a\n```\n",
    ],
)
def test_a_block_that_cannot_be_read_is_an_error(text: str) -> None:
    with pytest.raises(AssertionError, match=r"is not read|without a command"):
        samples(text)


def test_each_sample_that_does_not_run_is_there_once() -> None:
    there = Counter((where, command) for where, command, _ in ALL)
    assert {key: there[key] for key in NOT_RUN} == dict.fromkeys(NOT_RUN, 1)
    assert {"README.md", "docs/commands.md"} <= {where for where, _, _ in ALL}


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
