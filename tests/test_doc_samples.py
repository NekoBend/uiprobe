"""The sample output in README.md and docs/ is what the commands print.

Each ```console block there shows commands (`$ uiprobe ...`) with their output. They
run here in order, against a fake device, and each has to print the same lines. The
device shows
the login screen of tests/data/dump_login.xml, but for the commands in `OTHER_SCREENS`.

The blocks have one form: the fences are at the start of their lines with nothing
after them, and each command begins with `$ uiprobe ` and needs nothing of a shell but
quotes. Any other form is an error, so that no sample is left out unseen.
"""

from __future__ import annotations

import re
import shlex
import struct
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.device.core.helpers import dumped
from tests.fake_device import _chunk
from tests.test_windowdiag import CASES
from uiprobe import cli

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
LOGIN_XML = (Path(__file__).parent / "data" / "dump_login.xml").read_bytes()

BLOCK = re.compile(r"^```console\n(.*?)^```$", re.MULTILINE | re.DOTALL)
# A prompt with uiprobe, and a fence that says console, in whatever form and place.
PROMPT = re.compile(r"\$[ \t]+uiprobe\b")
FENCE = re.compile(r"(?:`{3}|~{3})[ \t]*console\b", re.IGNORECASE)
COMMAND = re.compile(r"\$ (uiprobe [^\n$`\\|&;<>*?~#]*)\n((?:(?!\$).*\n)*)")


def samples(text: str) -> list[list[tuple[str, str]]]:
    """The console blocks of `text`: each command, with the output shown for it."""
    blocks = BLOCK.findall(text)
    assert len(blocks) == len(FENCE.findall(text)), "a console block has another form"
    found = []
    for block in blocks:
        commands = list(COMMAND.finditer(block))
        assert commands, "a console block without a command"
        assert "".join(m.group() for m in commands) == block, f"not read: {block!r}"
        found.append([(m.group(1), m.group(2)) for m in commands])
    assert sum(map(len, found)) == len(PROMPT.findall(text)), "a prompt is not read"
    return found


def _node(cls: str, text: str = "", *flags: str, inside: str = "") -> str:
    on = " ".join(f'{flag}="true"' for flag in flags)
    return (
        f'<node class="android.widget.{cls}" package="com.example.settings"'
        f' text="{text}" {on} bounds="[0,0][1080,2400]">{inside}</node>'
    )


SETTINGS_XML = (
    '<hierarchy rotation="0">'
    + _node(
        "FrameLayout",
        inside=_node("ImageButton", "", "clickable")
        + _node("TextView", "Settings")
        + _node(
            "ScrollView",
            "",
            "scrollable",
            inside=_node(
                "LinearLayout",
                "",
                "clickable",
                inside=_node("ImageView")
                + _node("TextView", "Network &amp; internet")
                + _node("TextView", "Mobile, Wi-Fi, hotspot"),
            )
            + _node(
                "LinearLayout",
                "",
                "clickable",
                inside=_node("TextView", "Battery") + _node("TextView", "100%"),
            ),
        ),
    )
    + "</hierarchy>"
).encode()


def _picture(width: int, height: int, size: int) -> bytes:
    """A gray PNG of exactly `size` bytes."""
    start = b"\x89PNG\r\n\x1a\n" + _chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    )
    end = _chunk(b"IDAT", zlib.compress(bytes((width + 1) * height)))
    end += _chunk(b"IEND", b"")
    comment = b"Comment\0"
    fill = size - len(start) - len(end) - len(_chunk(b"tEXt", comment))
    return start + _chunk(b"tEXt", comment + b"x" * fill) + end


# What is in front, and its dump, for the commands that do not show the login screen.
OTHER_SCREENS = {
    "uiprobe -s emulator-5554 dump --brief": (
        "com.example.settings/.Settings",
        SETTINGS_XML,
    ),
}

ALL = [
    (f"{path.relative_to(ROOT).as_posix()}#{number}", block)
    for path in FILES
    for number, block in enumerate(samples(path.read_text(encoding="utf-8")), 1)
]


def test_the_samples_are_found() -> None:
    assert {"README.md#1", "docs/commands.md#1"} <= {where for where, _ in ALL}
    there = {command for _, block in ALL for command, _ in block}
    assert set(OTHER_SCREENS) <= there
    text = "```console\n$ uiprobe a\n1\n  2\n$ uiprobe b\n```\n\n```sh\n$ c\n```\n"
    assert samples(text) == [[("uiprobe a", "1\n  2\n"), ("uiprobe b", "")]]


@pytest.mark.parametrize(
    "text",
    [
        "~~~console\n$ uiprobe a\n~~~\n",
        "````console\n$ uiprobe a\n````\n",
        "``` console\n$ uiprobe a\n```\n",
        "```console \n$ uiprobe a\n```\n",
        "```console title\n$ uiprobe a\n```\n",
        "  ```console\n  $ uiprobe a\n  ```\n",
        "- ```console\n  $ uiprobe a\n  ```\n",
        "> ```console\n> $ uiprobe a\n> ```\n",
        "```console\n$ uiprobe a\n",
        "```console\n```\n",
        "```console\n1\n$ uiprobe a\n```\n",
        "```console\n  $ uiprobe a\n```\n",
        "```console\n$ uiprobe a\n$\tuiprobe b\n```\n",
        "```console\n$ uiprobe a\n$ other\n```\n",
        "```sh\n$ uiprobe a\n```\n",
        "```\n$ uiprobe a\n```\n",
        "```console\n$ uiprobe a > b\n```\n",
        "```console\n$ uiprobe a | b\n```\n",
        "```console\n$ uiprobe $A\n```\n",
    ],
)
def test_a_block_of_another_form_is_an_error(text: str) -> None:
    with pytest.raises(
        AssertionError, match=r"another form|without a command|not read"
    ):
        samples("```console\n$ uiprobe first\n```\n\n" + text)


def add_phone(server: FakeAdbServer, serial: str, app: str, xml: bytes) -> None:
    server.add_device(serial, model="sdk_gphone64_x86_64")
    for command, answer in {
        "getprop ro.build.version.sdk": b"36\n",
        "getprop ro.kernel.qemu": b"1\n",
        "dumpsys window": f"  mFocusedApp=ActivityRecord{{1 u0 {app} t3}}\n".encode(),
        "dumpsys input": CASES["unknown_flag"][0].encode(),
        re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "): dumped,
    }.items():
        server.on_shell(serial, command, answer)
    server.on_exec(serial, re.compile(r"^cat "), xml)
    server.on_exec(serial, "screencap -p", _picture(1080, 2400, 84213))


@pytest.mark.parametrize("block", [pytest.param(b, id=where) for where, b in ALL])
def test_a_sample_shows_what_the_commands_print(
    block: list[tuple[str, str]],
    fake_adb: FakeAdbServer,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)  # a screenshot is saved in the current folder
    # Not as an option: that would take the place of an address in the sample.
    monkeypatch.setenv("ADB_SERVER_SOCKET", fake_adb.address)
    login = ("com.example.shop/.LoginActivity", LOGIN_XML)
    for command, output in block:
        argv = shlex.split(command)[1:]
        serial = "SERIAL" if "SERIAL" in argv else "emulator-5554"
        fake_adb.devices.clear()
        add_phone(fake_adb, serial, *OTHER_SCREENS.get(command, login))
        fake_adb.add_device("0123456789ABCDEF", "unauthorized")
        code = cli.run(argv)
        captured = capsys.readouterr()
        assert (code, captured.err) == (0, ""), command
        assert captured.out == output, command
