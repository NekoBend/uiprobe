"""Tests for ``Device.screenshot``, ``uiprobe screenshot`` and the PNG file writer.

Every device is a strict `FakeAndroid`, so a command other than the allowed
``screencap -p`` (exec) and ``wm size`` (shell) would be refused. Files are made
only under `tmp_path`.
"""

from __future__ import annotations

import builtins
import errno
import json
import os
import re
import struct
import zlib
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.adbwire.helpers import unused_address
from tests.device.test_displays import make as make_display_text
from tests.fake_device import BLACK_PNG, PNG, El, FakeAndroid, Screen
from uiprobe import Device, cli, pngfile
from uiprobe._clishared import EXIT_CODES
from uiprobe.errors import ScreenshotFailedError
from uiprobe.pngfile import PngFileError, check_png, save_png

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 100, 40), text="Hello"),)),
    Screen("secret", f"{SHOP}/.Secret", protected=True),
)


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def make_png(width: int = 2, height: int = 3, pixels: bytes | None = None) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = pixels if pixels is not None else bytes(range(256)) * 2
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", raw)  # not valid image data; only the bytes matter here
        + chunk(b"IEND", b"")
    )


# Raw bytes that a text-mode copy or a CRLF conversion would change.
CRLF_PNG = make_png(pixels=b"\r\n\x1a\n\r\r\n\n\r" * 40 + b"\x00\x0d\x0a")


@pytest.fixture(autouse=True)
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main")


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def invoke(capsys, *argv: str) -> tuple[int, str, str]:
    code = cli.run(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def shoot(capsys, fake_adb: FakeAdbServer, path, *extra: str):
    return invoke(
        capsys, "screenshot", "-o", str(path), "--adb-server", fake_adb.address, *extra
    )


def exec_requests(server: FakeAdbServer) -> list[str]:
    return [r for r in server.requests if r.startswith("exec:")]


def script(android: FakeAndroid, data: bytes) -> None:
    android.override(re.compile(r"^screencap -p\Z"), data)


# --- check_png ---

BAD_IMAGES = {
    "empty": b"",
    "text": b"not an image",
    "html": b"<html><body>error</body></html>",
    "signature only": PNG[:8],
    "cut in the header": PNG[:20],
    "cut after the header": PNG[:33],
    "cut in the data": PNG[:-13],
    "cut in the last chunk": PNG[:-1],
    "newlines converted": PNG.replace(b"\r\n", b"\n"),
    "no signature": PNG[1:],
    "wrong first chunk": PNG[:12] + b"IHDX" + PNG[16:],
    "short header length": PNG[:8] + struct.pack(">I", 12) + PNG[12:],
    "long header length": PNG[:8] + struct.pack(">I", 14) + PNG[12:],
    "width 0": PNG[:16] + struct.pack(">I", 0) + PNG[20:],
    "height 0": PNG[:20] + struct.pack(">I", 0) + PNG[24:],
    "width too big": PNG[:16] + struct.pack(">I", 2**31) + PNG[20:],
    "height too big": PNG[:20] + struct.pack(">I", 2**32 - 1) + PNG[24:],
    "no closing chunk": PNG[:-12],
    "trailing bytes": PNG + b"\x00",
}


def png_with(header: bytes, *chunks: bytes) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + b"".join(chunks)


def ihdr(depth: int = 8, color: int = 0, *rest: int) -> bytes:
    methods = rest or (0, 0, 0)
    return struct.pack(">IIBB", 2, 3, depth, color) + bytes(methods)


IDAT = chunk(b"IDAT", b"xx")
IEND = chunk(b"IEND", b"")
BAD_IMAGES.update(
    {
        "no image data": png_with(ihdr(), IEND),
        "bit depth 0": png_with(ihdr(0), IDAT, IEND),
        "bit depth 3": png_with(ihdr(3), IDAT, IEND),
        "16-bit palette": png_with(ihdr(16, 3), chunk(b"PLTE", b"\0\0\0"), IDAT, IEND),
        "color type 5": png_with(ihdr(8, 5), IDAT, IEND),
        "compression 1": png_with(ihdr(8, 0, 1, 0, 0), IDAT, IEND),
        "filter 1": png_with(ihdr(8, 0, 0, 1, 0), IDAT, IEND),
        "interlace 2": png_with(ihdr(8, 0, 0, 0, 2), IDAT, IEND),
        "palette missing": png_with(ihdr(8, 3), IDAT, IEND),
        "palette after the data": png_with(
            ihdr(8, 3), IDAT, chunk(b"PLTE", b"\0\0\0"), IEND
        ),
        # A chunk claims more bytes than there are, although the file ends with IEND.
        "cut chunk before the end": png_with(
            ihdr(), IDAT, struct.pack(">I", 99) + b"tEXt", IEND
        ),
        "chunk type not letters": png_with(ihdr(), IDAT, chunk(b"ID1T", b""), IEND),
        "chunk length too big": png_with(
            ihdr(), struct.pack(">I", 2**31) + b"IDAT", IEND
        ),
        "data after the end": png_with(ihdr(), IDAT, IEND, IDAT),
        # The last 12 bytes look like the closing chunk, but IEND claims 8 bytes.
        "closing chunk with data": png_with(
            ihdr(), IDAT, struct.pack(">I", 8) + b"IEND\0\0\0\0IEND\xaeB`\x82"
        ),
        "second header": png_with(ihdr(), chunk(b"IHDR", ihdr()), IDAT, IEND),
        "empty palette": png_with(ihdr(8, 3), chunk(b"PLTE", b""), IDAT, IEND),
        "palette of 4 bytes": png_with(
            ihdr(8, 3), chunk(b"PLTE", b"\0" * 4), IDAT, IEND
        ),
        "palette of 257 colors": png_with(
            ihdr(8, 3), chunk(b"PLTE", b"\0" * 771), IDAT, IEND
        ),
        "1-bit image with 3 colors": png_with(
            ihdr(1, 3), chunk(b"PLTE", b"\0" * 9), IDAT, IEND
        ),
        "4-bit image with 17 colors": png_with(
            ihdr(4, 3), chunk(b"PLTE", b"\0" * 51), IDAT, IEND
        ),
        "suggested palette of 257 colors": png_with(
            ihdr(8, 2), chunk(b"PLTE", b"\0" * 771), IDAT, IEND
        ),
        "palette for gray": png_with(ihdr(8, 0), chunk(b"PLTE", b"\0" * 3), IDAT, IEND),
        "two palettes": png_with(
            ihdr(8, 2), chunk(b"PLTE", b"\0" * 3), chunk(b"PLTE", b"\0" * 3), IDAT, IEND
        ),
        "split image data": png_with(ihdr(), IDAT, chunk(b"tEXt", b"a\0b"), IDAT, IEND),
    }
)

GOOD_IMAGES = {
    "palette": png_with(ihdr(4, 3), chunk(b"PLTE", b"\0\0\0"), IDAT, IEND),
    "256 colors": png_with(ihdr(8, 3), chunk(b"PLTE", b"\0" * 768), IDAT, IEND),
    "1-bit image with 2 colors": png_with(
        ihdr(1, 3), chunk(b"PLTE", b"\0" * 6), IDAT, IEND
    ),
    "4-bit image with 16 colors": png_with(
        ihdr(4, 3), chunk(b"PLTE", b"\0" * 48), IDAT, IEND
    ),
    "suggested palette of 256 colors": png_with(
        ihdr(16, 6), chunk(b"PLTE", b"\0" * 768), IDAT, IEND
    ),
    "suggested palette for color": png_with(
        ihdr(8, 2), chunk(b"PLTE", b"\0" * 6), IDAT, IEND
    ),
    "interlaced 16-bit color": png_with(ihdr(16, 6, 0, 0, 1), IDAT, IEND),
    "1-bit gray": png_with(ihdr(1, 0), IDAT, IEND),
    "ancillary chunks and split data": png_with(
        ihdr(8, 2), chunk(b"sRGB", b"\0"), IDAT, chunk(b"IDAT", b""), IDAT, IEND
    ),
}


@pytest.mark.parametrize("name", sorted(GOOD_IMAGES))
def test_well_formed_images_pass(name):
    assert check_png(GOOD_IMAGES[name]) == (2, 3)


def test_the_fake_images_are_valid():
    assert check_png(PNG) == (1, 1)
    assert check_png(BLACK_PNG) == (1, 1)
    assert check_png(make_png(1080, 2400)) == (1080, 2400)
    assert check_png(CRLF_PNG) == (2, 3)


@pytest.mark.parametrize("name", sorted(BAD_IMAGES))
def test_a_broken_image_is_refused(name):
    with pytest.raises(ValueError, match=r"screenshot|PNG"):
        check_png(BAD_IMAGES[name])


def test_check_png_wants_bytes():
    with pytest.raises(TypeError):
        check_png("text")  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError):
        check_png(bytearray(PNG))  # ty: ignore[invalid-argument-type]


# --- Device.screenshot ---


def test_the_exec_request_is_exactly_screencap(device, fake_adb):
    assert device.screenshot() == PNG
    assert exec_requests(fake_adb) == ["exec:screencap -p"]
    assert [r for r in fake_adb.requests if r.startswith("shell:")] == []
    assert fake_adb.unexpected == []


def test_a_screenshot_does_not_become_the_latest_screen(device):
    device.screenshot()
    assert device._latest_screen is None


def test_the_bytes_come_back_unchanged(device, android):
    script(android, CRLF_PNG)
    assert device.screenshot() == CRLF_PNG
    assert b"\r\n" in CRLF_PNG


# --- Device.screenshot on a device with two displays ---

WARNING = (
    b"[Warning] Multiple displays were found, but no display id was specified!"
    b" Defaulting to the first display found, however this default is not"
    b" guaranteed to be consistent across captures. A display id should be"
    b" specified.\nA display ID can be specified with the [-d display-id]"
    b' option.\nSee "dumpsys SurfaceFlinger --display-id" for valid display IDs.\n'
)
FAKE_ID_A = "1111111111111111111"
FAKE_ID_B = "2222222222222222222"
SECOND_PNG = make_png(width=3, height=2)


def two_display_text(
    viewport_id: str = FAKE_ID_A, logical_id: str = FAKE_ID_A, *, folded: bool = False
) -> str:
    # Built like a real two-display phone's text, with invented values.
    return make_display_text(
        [(0, viewport_id), (1, FAKE_ID_B)],
        [(0, logical_id), (1, FAKE_ID_B)],
        folded=folded,
    )


def two_displays(
    android: FakeAndroid,
    *,
    dumpsys: str = "",
    second: bytes = SECOND_PNG,
    first: bytes = WARNING,
) -> None:
    android.override(re.compile(r"^screencap -p\Z"), first)
    android.override(re.compile(r"^screencap -p -d [0-9]+\Z"), second)
    text = dumpsys or two_display_text()
    android.override(re.compile(r"^dumpsys display\Z"), text.encode())


def commands(server: FakeAdbServer) -> list[str]:
    return [r for r in server.requests if r.startswith(("exec:", "shell:"))]


def test_the_warning_text_is_the_real_one_of_347_bytes():
    assert len(WARNING) == 347


def test_a_single_display_device_sends_one_command_only(device, fake_adb):
    assert device.screenshot() == PNG
    assert commands(fake_adb) == ["exec:screencap -p"]


def test_two_displays_are_captured_by_the_id_of_logical_display_zero(
    device, android, fake_adb
):
    two_displays(android)
    assert device.screenshot() == SECOND_PNG
    assert commands(fake_adb) == [
        "exec:screencap -p",
        "shell:dumpsys display",
        f"exec:screencap -p -d {FAKE_ID_A}",
    ]


def test_the_folded_phone_uses_the_display_that_is_on(device, android, fake_adb):
    two_displays(android, dumpsys=two_display_text(folded=True))
    assert device.screenshot() == SECOND_PNG
    assert commands(fake_adb)[-1] == f"exec:screencap -p -d {FAKE_ID_B}"


def test_a_warning_before_a_valid_png_is_still_recaptured(device, android, fake_adb):
    two_displays(android, first=WARNING + PNG)
    assert device.screenshot() == SECOND_PNG
    assert len(commands(fake_adb)) == 3


@pytest.mark.parametrize(
    "dumpsys",
    [
        two_display_text(FAKE_ID_A, FAKE_ID_B),
        two_display_text("12ab", "12ab"),
        "nothing useful here\n",
        make_display_text(
            [(0, FAKE_ID_A), (1, FAKE_ID_B)],
            [(0, FAKE_ID_A), (1, FAKE_ID_B)],
            on=(True, True),
        ),
        make_display_text(
            [(0, FAKE_ID_A), (1, FAKE_ID_B)],
            [(0, FAKE_ID_A), (1, FAKE_ID_B)],
            on=(False, False),
        ),
    ],
    ids=["disagree", "not_digits", "no_ids", "both_on", "none_on"],
)
def test_an_unresolved_display_raises_and_sends_nothing_more(
    device, android, fake_adb, dumpsys
):
    two_displays(android, dumpsys=dumpsys)
    with pytest.raises(ScreenshotFailedError) as raised:
        device.screenshot()
    error = raised.value
    assert (error.code, EXIT_CODES[error.code]) == ("screenshot_failed", 16)
    assert error.details == {
        "reason": "multiple_displays_unresolved",
        "bytes": len(WARNING),
    }
    assert "more than one display" in error.message
    assert "if so, turn the screen on and try again" in error.message
    assert "DISPLAY MANAGER" not in error.message + repr(error.details)
    assert commands(fake_adb) == ["exec:screencap -p", "shell:dumpsys display"]


@pytest.mark.parametrize(
    "second",
    [b"", b"not an image", WARNING + SECOND_PNG],
    ids=["empty", "text", "warn"],
)
def test_a_second_capture_that_is_no_png_raises_and_sends_nothing_more(
    device, android, fake_adb, second
):
    two_displays(android, second=second)
    with pytest.raises(ScreenshotFailedError) as raised:
        device.screenshot()
    assert raised.value.details == {
        "reason": "empty" if not second else "invalid",
        "bytes": len(second),
    }
    assert commands(fake_adb) == [
        "exec:screencap -p",
        "shell:dumpsys display",
        f"exec:screencap -p -d {FAKE_ID_A}",
    ]


def test_only_the_warning_still_triggers_the_recapture(device, android):
    two_displays(android, first=WARNING)
    assert device.screenshot() == SECOND_PNG


def test_the_png_error_stays_chained(device, android):
    script(android, b"nope")
    with pytest.raises(ScreenshotFailedError) as raised:
        device.screenshot()
    assert isinstance(raised.value.__cause__, ValueError)


def test_a_changed_warning_line_does_not_read_the_displays(device, android, fake_adb):
    first_line = WARNING.split(b"\n")[0]
    for data in (first_line + b"X\n", first_line, first_line + b"\r\n"):
        script(android, data)
        with pytest.raises(ScreenshotFailedError):
            device.screenshot()
    assert commands(fake_adb) == ["exec:screencap -p"] * 3


def test_other_bad_bytes_do_not_read_the_displays(device, android, fake_adb):
    script(android, b"[Warning] something else\n")
    with pytest.raises(ScreenshotFailedError) as raised:
        device.screenshot()
    assert raised.value.details["reason"] == "invalid"
    assert commands(fake_adb) == ["exec:screencap -p"]


@pytest.mark.parametrize("name", sorted(BAD_IMAGES))
def test_a_bad_image_is_screenshot_failed(device, android, name):
    script(android, BAD_IMAGES[name])
    with pytest.raises(ScreenshotFailedError) as raised:
        device.screenshot()
    error = raised.value
    assert (error.code, EXIT_CODES[error.code]) == ("screenshot_failed", 16)
    assert "may forbid screenshots" in error.message
    assert "private browser tab" in error.message
    assert "uiprobe dump" in error.message
    assert error.details["bytes"] == len(BAD_IMAGES[name])
    assert error.details["reason"] == ("empty" if name == "empty" else "invalid")


def test_a_protected_screen_is_empty_on_api_24_and_black_on_api_36(fake_adb):
    old = FakeAndroid(fake_adb, "old-1", SCREENS, start="secret", api=24)
    new = FakeAndroid(fake_adb, "new-1", SCREENS, start="secret", api=36)
    with pytest.raises(ScreenshotFailedError, match="empty"):
        Device("old-1", adb_server=fake_adb.address).screenshot()
    assert Device("new-1", adb_server=fake_adb.address).screenshot() == BLACK_PNG
    assert (old.secure_screencap, new.secure_screencap) == ("empty", "black")


def test_display_for_image_follows_the_orientation_of_the_image(device, android):
    assert android.display == (320, 640)
    assert device.display_for_image(1, 1) == (320, 640)
    assert device.display_for_image(1080, 2400) == (320, 640)
    assert device.display_for_image(2400, 1080) == (640, 320)
    assert device.dump().display == (320, 640)


def test_display_for_image_is_none_when_the_size_is_unreadable(device, android):
    android.override(re.compile(r"^wm size\Z"), b"unknown\n")
    assert device.display_for_image(10, 20) is None


# --- save_png ---


def test_save_png_writes_the_bytes_into_a_new_file(tmp_path):
    target = tmp_path / "shot.png"
    save_png(target, CRLF_PNG)
    assert target.read_bytes() == CRLF_PNG


def test_save_png_leaves_an_existing_file_alone(tmp_path):
    target = tmp_path / "shot.png"
    target.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        save_png(target, PNG)
    assert target.read_bytes() == b"old"


@pytest.mark.parametrize("name", sorted(BAD_IMAGES))
def test_save_png_makes_no_file_for_a_bad_image(tmp_path, name):
    with pytest.raises(ValueError, match=r"screenshot|PNG"):
        save_png(tmp_path / "shot.png", BAD_IMAGES[name])
    assert list(tmp_path.iterdir()) == []


def _deny_lstat(monkeypatch, target):
    """Make os.lstat fail with EACCES for `target` only."""
    real = os.lstat

    def lstat(path, *args, **kwargs):
        if os.fspath(path) == str(target):
            raise PermissionError(errno.EACCES, "Permission denied", str(target))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(pngfile.os, "lstat", lstat)


def test_a_path_that_cannot_be_looked_up_is_not_taken_as_missing(tmp_path, monkeypatch):
    target = tmp_path / "shot.png"
    with monkeypatch.context() as scoped:  # os is global: keep the patch short
        _deny_lstat(scoped, target)
        with pytest.raises(PermissionError):
            pngfile.check_new_path(str(target))
        with pytest.raises(PngFileError) as raised:
            save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": False}
    assert "cannot check" in raised.value.message
    assert list(tmp_path.iterdir()) == []


def test_a_parent_that_is_a_file_is_a_file_that_cannot_be_created(tmp_path):
    parent = tmp_path / "plain"
    parent.write_bytes(b"mine")
    target = parent / "shot.png"
    pngfile.check_new_path(str(target))  # nothing can be there
    with pytest.raises(PngFileError) as raised:
        save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": False}
    assert parent.read_bytes() == b"mine"


def test_save_png_names_a_file_it_could_not_create(tmp_path):
    target = tmp_path / "missing" / "shot.png"
    with pytest.raises(PngFileError) as raised:
        save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": False}
    assert str(target) in raised.value.message
    assert not (tmp_path / "missing").exists()


def test_save_png_does_not_take_a_descriptor(tmp_path):
    target = tmp_path / "old.bin"
    target.write_bytes(b"old")
    fd = os.open(target, os.O_RDWR)
    try:
        with pytest.raises(TypeError, match="int"):
            save_png(fd, PNG)  # ty: ignore[invalid-argument-type]
        assert os.fstat(fd).st_size == 3  # still open
    finally:
        os.close(fd)
    assert target.read_bytes() == b"old"
    with pytest.raises(TypeError, match="bytes"):
        save_png(os.fsencode(tmp_path / "b.png"), PNG)  # ty: ignore[invalid-argument-type]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["old.bin"]


def test_save_png_uses_text_that_could_act_as_a_descriptor_as_text(tmp_path):
    target = tmp_path / "old.bin"
    target.write_bytes(b"old")
    fd = os.open(target, os.O_RDWR)

    class Indexable(str):
        __slots__ = ()

        def __index__(self) -> int:
            return fd

    class Shot:
        def __fspath__(self) -> str:
            return Indexable(str(tmp_path / "via-pathlike.png"))

    try:
        save_png(Indexable(str(tmp_path / "new.png")), PNG)
        save_png(Shot(), PNG)
        assert os.fstat(fd).st_size == 3  # still open, nothing written to it
    finally:
        os.close(fd)
    assert target.read_bytes() == b"old"
    assert (tmp_path / "new.png").read_bytes() == PNG
    assert (tmp_path / "via-pathlike.png").read_bytes() == PNG


class Shots(StrEnum):
    HOME = "home.png"


def test_save_png_takes_a_str_enum_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    save_png(Shots.HOME, PNG)
    assert (tmp_path / "home.png").read_bytes() == PNG


@pytest.mark.parametrize("path", [3, True, False, 2.0, b"x.png", None])
def test_save_png_refuses_a_path_that_is_not_text(tmp_path, monkeypatch, path):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(TypeError):
        save_png(path, PNG)
    assert list(tmp_path.iterdir()) == []


def test_an_os_error_inside_a_callers_interrupt_handler_is_a_file_error(
    tmp_path, monkeypatch
):
    fail_writes(monkeypatch)
    target = tmp_path / "shot.png"
    try:
        raise KeyboardInterrupt  # the caller's own handler
    except KeyboardInterrupt:
        with pytest.raises(PngFileError) as raised:
            save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": True}


def test_save_png_refuses_a_dangling_link_and_makes_no_target(tmp_path):
    target = tmp_path / "absent.png"
    link = tmp_path / "link.png"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    with pytest.raises(FileExistsError):
        save_png(link, PNG)
    assert not target.exists()
    assert link.is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="Windows follows a link at the open")
def test_a_link_made_after_the_check_is_refused_by_the_open(tmp_path, monkeypatch):
    target = tmp_path / "absent.png"
    link = tmp_path / "link.png"
    link.symlink_to(target)
    monkeypatch.setattr(pngfile, "check_new_path", lambda _path: None)
    with pytest.raises(FileExistsError):
        save_png(link, PNG)
    assert not target.exists()


@pytest.mark.parametrize("name", ["a.png:extra", "a.png::$DATA", "dir:x/a.png"])
def test_on_windows_a_stream_path_is_refused(tmp_path, monkeypatch, name):
    monkeypatch.setattr(pngfile, "_WINDOWS", True)
    with pytest.raises(ValueError, match="stream"):
        save_png(tmp_path / name, PNG)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "path", ["C:\\Users\\me\\shot.png", "\\\\?\\C:\\shot.png", "shots\\a.png"]
)
def test_on_windows_a_drive_is_not_a_stream(monkeypatch, path):
    monkeypatch.setattr(pngfile, "_WINDOWS", True)
    assert not pngfile._names_a_stream(path)


def test_elsewhere_a_colon_is_an_ordinary_character(tmp_path, monkeypatch):
    monkeypatch.setattr(pngfile, "_WINDOWS", False)
    assert not pngfile._names_a_stream(str(tmp_path / "a.png:extra"))


# A caller that keeps a path for later (a run folder, say) asks this first.
@pytest.mark.parametrize(
    "path", ["C:", "C:run", "c:runs/x", "\\run", "/run", "\\runs\\x"]
)
def test_on_windows_a_path_can_depend_on_the_folder_of_a_drive(monkeypatch, path):
    monkeypatch.setattr(pngfile, "_WINDOWS", True)
    assert pngfile.depends_on_a_drive_folder(path)
    monkeypatch.setattr(pngfile, "_WINDOWS", False)
    assert not pngfile.depends_on_a_drive_folder(path)


@pytest.mark.parametrize(
    "path",
    [
        "C:\\runs\\x",
        "c:/runs/x",
        "\\\\server\\share\\x",
        "//server/share/x",
        "\\\\?\\C:\\x",
        "runs\\x",
        "runs/x",
    ],
)
def test_on_windows_other_paths_do_not_depend_on_a_drive_folder(monkeypatch, path):
    monkeypatch.setattr(pngfile, "_WINDOWS", True)
    assert not pngfile.depends_on_a_drive_folder(path)


def test_an_empty_path_is_refused_as_empty():
    # `Path("")` is ``.``, so only a caller that has the text sees this.
    with pytest.raises(ValueError, match="the path must not be empty"):
        pngfile.check_new_path("")


def test_save_png_refuses_a_null_character_before_creating_anything(tmp_path):
    with pytest.raises(ValueError, match="null"):
        save_png(Path(str(tmp_path / "a") + "\x00b"), PNG)
    assert list(tmp_path.iterdir()) == []


class FailingHandle:
    """Writes half of the data, then fails like a full disk."""

    def __init__(self, handle):
        self.handle = handle

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.handle.close()

    def write(self, data):
        self.handle.write(data[: len(data) // 2])
        self.handle.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    def flush(self):
        self.handle.flush()

    def fileno(self):
        return self.handle.fileno()


def fail_writes(monkeypatch) -> None:
    real = builtins.open
    monkeypatch.setattr(
        pngfile, "open", lambda *a, **k: FailingHandle(real(*a, **k)), raising=False
    )


def test_a_failed_write_leaves_the_file_and_names_it(tmp_path, monkeypatch):
    target = tmp_path / "shot.png"
    fail_writes(monkeypatch)
    with pytest.raises(PngFileError) as raised:
        save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": True}
    assert str(target) in raised.value.message
    assert "No space left" in raised.value.message
    assert isinstance(raised.value.__cause__, OSError)
    assert target.read_bytes() == PNG[: len(PNG) // 2]


class InterruptedHandle(FailingHandle):
    """Writes half of the data, then gets Ctrl+C; can also fail to close."""

    def __init__(self, handle, *, close_fails: bool = False):
        super().__init__(handle)
        self.close_fails = close_fails

    def __exit__(self, *exc):
        self.handle.close()
        if self.close_fails:
            raise OSError(errno.EIO, "I/O error")

    def write(self, data):
        self.handle.write(data[: len(data) // 2])
        self.handle.flush()
        raise KeyboardInterrupt


def interrupt_writes(monkeypatch, *, close_fails: bool = False) -> None:
    real = builtins.open
    monkeypatch.setattr(
        pngfile,
        "open",
        lambda *a, **k: InterruptedHandle(real(*a, **k), close_fails=close_fails),
        raising=False,
    )


@pytest.mark.parametrize("close_fails", [False, True])
def test_an_interrupt_after_creation_names_the_file(tmp_path, monkeypatch, close_fails):
    target = tmp_path / "shot.png"
    interrupt_writes(monkeypatch, close_fails=close_fails)
    with pytest.raises(pngfile.PngInterruptedError) as raised:
        save_png(target, PNG)
    assert raised.value.path == str(target)
    assert isinstance(raised.value, KeyboardInterrupt)
    assert target.read_bytes() == PNG[: len(PNG) // 2]


def test_a_file_exists_error_after_creation_is_a_file_error(tmp_path, monkeypatch):
    class Exists(FailingHandle):
        def write(self, data):
            self.handle.write(data[:5])
            raise FileExistsError(errno.EEXIST, "File exists")

    real = builtins.open
    monkeypatch.setattr(
        pngfile, "open", lambda *a, **k: Exists(real(*a, **k)), raising=False
    )
    target = tmp_path / "shot.png"
    with pytest.raises(PngFileError) as raised:
        save_png(target, PNG)
    assert raised.value.details == {"path": str(target), "created": True}
    assert target.read_bytes() == PNG[:5]


# --- uiprobe screenshot ---


def test_the_command_saves_the_png_and_says_so(capsys, fake_adb, tmp_path):
    target = tmp_path / "shot.png"
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, err) == (0, "")
    assert out == f"saved {target} (1x1, {len(PNG)} bytes)\n"
    assert target.read_bytes() == PNG
    assert exec_requests(fake_adb) == ["exec:screencap -p"]


def test_the_command_writes_the_bytes_unchanged(capsys, android, fake_adb, tmp_path):
    script(android, CRLF_PNG)
    target = tmp_path / "shot.png"
    code, out, _ = shoot(capsys, fake_adb, target)
    assert code == 0
    assert out == f"saved {target} (2x3, {len(CRLF_PNG)} bytes)\n"
    assert target.read_bytes() == CRLF_PNG


def test_the_json_shape(capsys, fake_adb, tmp_path):
    target = tmp_path / "shot.png"
    code, out, err = shoot(capsys, fake_adb, target, "--json")
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert list(payload) == [
        "schema",
        "captured_at",
        "device",
        "path",
        "bytes",
        "width",
        "height",
        "display",
    ]
    assert payload["schema"] == "uiprobe.screenshot/1"
    assert datetime.fromisoformat(payload["captured_at"]).utcoffset() is not None
    assert "." not in payload["captured_at"]
    assert payload["device"] == {"serial": SERIAL}
    assert payload["path"] == str(target)
    assert payload["bytes"] == len(PNG) == target.stat().st_size
    assert (payload["width"], payload["height"]) == (1, 1)
    assert payload["display"] == {"width": 320, "height": 640}


def test_the_json_display_follows_the_image_orientation(
    capsys, android, fake_adb, tmp_path
):
    script(android, make_png(640, 320))
    _, out, _ = shoot(capsys, fake_adb, tmp_path / "wide.png", "--json")
    payload = json.loads(out)
    assert (payload["width"], payload["height"]) == (640, 320)
    assert payload["display"] == {"width": 640, "height": 320}


def test_the_json_leaves_display_out_when_it_is_unknown(
    capsys, android, fake_adb, tmp_path
):
    android.override(re.compile(r"^wm size\Z"), b"")
    target = tmp_path / "shot.png"
    code, out, _ = shoot(capsys, fake_adb, target, "--json")
    assert code == 0
    payload = json.loads(out)
    assert "display" not in payload
    assert target.read_bytes() == PNG
    code, out, _ = shoot(capsys, fake_adb, tmp_path / "two.png")
    assert (code, out.startswith("saved ")) == (0, True)


@pytest.mark.parametrize("name", sorted(BAD_IMAGES))
def test_a_failed_screenshot_makes_no_file(capsys, android, fake_adb, tmp_path, name):
    script(android, BAD_IMAGES[name])
    target = tmp_path / "shot.png"
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (16, "")
    assert "may forbid screenshots" in err
    assert list(tmp_path.iterdir()) == []
    code, out, err = shoot(capsys, fake_adb, target, "--json")
    assert (code, err) == (16, "")
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    assert payload["error"]["code"] == "screenshot_failed"
    assert "uiprobe dump" in payload["error"]["message"]
    assert list(tmp_path.iterdir()) == []


def test_a_protected_screen_gives_exit_16_on_old_android_only(
    capsys, fake_adb, tmp_path
):
    FakeAndroid(fake_adb, "old-1", SCREENS, start="secret", api=24)
    FakeAndroid(fake_adb, "new-1", SCREENS, start="secret", api=36)
    code, _, err = shoot(capsys, fake_adb, tmp_path / "old.png", "-s", "old-1")
    assert (code, "may forbid screenshots" in err) == (16, True)
    assert not (tmp_path / "old.png").exists()
    code, _, _ = shoot(capsys, fake_adb, tmp_path / "new.png", "-s", "new-1")
    assert code == 0
    assert (tmp_path / "new.png").read_bytes() == BLACK_PNG


def test_an_existing_file_is_a_usage_error_and_stays(capsys, fake_adb, tmp_path):
    target = tmp_path / "shot.png"
    target.write_bytes(b"precious")
    before = target.stat()
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (2, "")
    assert "already exists" in err
    assert target.read_bytes() == b"precious"
    assert target.stat().st_mtime_ns == before.st_mtime_ns
    code, out, err = shoot(capsys, fake_adb, target, "--json")
    assert (code, err) == (2, "")
    assert json.loads(out)["error"]["code"] == "usage_error"
    assert target.read_bytes() == b"precious"
    assert exec_requests(fake_adb) == []  # found before the device was asked


def test_an_existing_folder_is_a_usage_error(capsys, fake_adb, tmp_path):
    target = tmp_path / "shots"
    target.mkdir()
    (target / "keep").write_bytes(b"x")
    code, _, err = shoot(capsys, fake_adb, target)
    assert (code, "already exists" in err) == (2, True)
    assert [p.name for p in target.iterdir()] == ["keep"]
    assert exec_requests(fake_adb) == []  # found before the device was asked


def test_a_link_is_a_usage_error_and_its_target_is_not_made(capsys, fake_adb, tmp_path):
    elsewhere = tmp_path / "elsewhere.png"
    link = tmp_path / "link.png"
    try:
        link.symlink_to(elsewhere)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    code, _, err = shoot(capsys, fake_adb, link)
    assert (code, "already exists" in err) == (2, True)
    assert not elsewhere.exists()
    assert exec_requests(fake_adb) == []  # found before the device was asked
    elsewhere.write_bytes(b"target")
    code, _, _ = shoot(capsys, fake_adb, link)
    assert code == 2
    assert exec_requests(fake_adb) == []
    assert elsewhere.read_bytes() == b"target"


def test_a_file_that_appears_meanwhile_is_still_refused(
    capsys, fake_adb, tmp_path, monkeypatch
):
    target = tmp_path / "shot.png"
    target.write_bytes(b"late")
    monkeypatch.setattr(cli.commands, "_check_new_file", lambda _path: None)
    monkeypatch.setattr(pngfile, "check_new_path", lambda _path: None)
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (2, "")
    assert "already exists" in err
    assert target.read_bytes() == b"late"


@pytest.mark.parametrize("close_fails", [False, True])
def test_an_interrupt_while_writing_exits_130_and_names_the_file(
    capsys, fake_adb, tmp_path, monkeypatch, close_fails
):
    target = tmp_path / "shot.png"
    interrupt_writes(monkeypatch, close_fails=close_fails)
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (130, "")
    assert f"interrupted; {target} was created and may be incomplete" in err
    other = tmp_path / "other.png"
    code, out, _ = shoot(capsys, fake_adb, other, "--json")
    assert code == 130
    error = json.loads(out)["error"]
    assert error["code"] == "interrupted"
    assert error["details"] == {"path": str(other), "created": True}


def test_a_stream_path_on_windows_is_a_usage_error(
    capsys, fake_adb, tmp_path, monkeypatch
):
    monkeypatch.setattr(pngfile, "_WINDOWS", True)
    code, out, err = shoot(capsys, fake_adb, tmp_path / "a.png:hidden")
    assert (code, out) == (2, "")
    assert "names a stream of a file" in err
    assert fake_adb.requests == []  # refused before the device was asked
    assert list(tmp_path.iterdir()) == []


def test_o_is_required(capsys, fake_adb):
    code, out, err = invoke(capsys, "screenshot", "--adb-server", fake_adb.address)
    assert (code, out) == (2, "")
    assert "-o" in err
    code, out, _ = invoke(
        capsys, "screenshot", "--json", "--adb-server", fake_adb.address
    )
    assert code == 2
    assert json.loads(out)["error"]["code"] == "usage_error"
    assert exec_requests(fake_adb) == []


def test_a_null_character_is_refused_before_the_device_is_asked(capsys, fake_adb):
    code, out, err = shoot(capsys, fake_adb, "a\0b.png")
    assert (code, out) == (2, "")
    assert "null character" in err
    assert fake_adb.requests == []


def test_an_interrupt_while_reading_the_display_makes_no_file(
    capsys, fake_adb, tmp_path, monkeypatch
):
    def interrupt(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(Device, "display_for_image", interrupt)
    target = tmp_path / "shot.png"
    code, out, _ = shoot(capsys, fake_adb, target, "--json")
    assert code == 130
    assert json.loads(out)["error"]["code"] == "interrupted"
    assert list(tmp_path.iterdir()) == []  # the size is read before the file is made


def test_an_empty_path_is_a_usage_error(capsys, fake_adb):
    code, _, err = shoot(capsys, fake_adb, "")
    assert (code, "must not be empty" in err) == (2, True)


def test_a_missing_folder_is_an_error_that_names_the_file(capsys, fake_adb, tmp_path):
    target = tmp_path / "missing" / "shot.png"
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (1, "")
    assert str(target) in err
    code, out, _ = shoot(capsys, fake_adb, target, "--json")
    assert code == 1
    error = json.loads(out)["error"]
    assert error["code"] == "file_error"
    assert error["details"] == {"path": str(target), "created": False}
    assert not (tmp_path / "missing").exists()


def test_a_path_that_cannot_be_looked_up_is_a_file_error_before_the_device(
    capsys, fake_adb, tmp_path, monkeypatch
):
    target = tmp_path / "shot.png"
    with monkeypatch.context() as scoped:  # os is global: keep the patch short
        _deny_lstat(scoped, target)
        code, out, _ = shoot(capsys, fake_adb, target, "--json")
    assert code == 1
    error = json.loads(out)["error"]
    assert error["code"] == "file_error"
    assert error["details"] == {"path": str(target), "created": False}
    assert fake_adb.requests == []  # refused before the device was asked
    assert list(tmp_path.iterdir()) == []


def test_a_write_failure_after_create_keeps_the_file_and_names_it(
    capsys, fake_adb, tmp_path, monkeypatch
):
    target = tmp_path / "shot.png"
    fail_writes(monkeypatch)
    code, out, err = shoot(capsys, fake_adb, target)
    assert (code, out) == (1, "")
    assert str(target) in err
    assert target.read_bytes() == PNG[: len(PNG) // 2]  # stays, not deleted
    code, out, _ = shoot(capsys, fake_adb, tmp_path / "two.png", "--json")
    assert code == 1
    error = json.loads(out)["error"]
    assert error["code"] == "file_error"
    assert error["details"] == {"path": str(tmp_path / "two.png"), "created": True}
    assert (tmp_path / "two.png").exists()


def test_odd_path_names_are_written_and_shown_as_given(capsys, fake_adb, tmp_path):
    # Backslashes are part of a name on POSIX and separators on Windows; the
    # path is passed on and printed exactly as it was typed.
    names = ["my shots\\a b.png", "日本語 画面.png", "dir\\sub\\shot.png"]
    for name in names:
        path = f"{tmp_path}/{name}"
        code, out, err = shoot(capsys, fake_adb, path)
        if code != 0:  # only where backslash separates folders, and one is missing
            assert Path("a\\b").name == "b"
            assert (code, "cannot create" in err) == (1, True)
            continue
        assert out == f"saved {path} (1x1, {len(PNG)} bytes)\n"
        assert Path(path).read_bytes() == PNG
        code, out, _ = shoot(capsys, fake_adb, path, "--json")
        assert code == 2
        assert json.loads(out)["error"]["code"] == "usage_error"


def test_a_windows_style_name_is_one_file_name_on_posix(capsys, fake_adb, tmp_path):
    if Path("a\\b").name != "a\\b":
        pytest.skip("backslash separates folders on this system")
    path = f"{tmp_path}/C:\\Users\\me\\shot.png"
    code, out, _ = shoot(capsys, fake_adb, path, "--json")
    assert code == 0
    assert json.loads(out)["path"] == path
    assert (tmp_path / "C:\\Users\\me\\shot.png").read_bytes() == PNG


def test_a_relative_path_is_used_as_given(capsys, fake_adb, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, out, _ = shoot(capsys, fake_adb, "shot.png", "--json")
    assert code == 0
    assert json.loads(out)["path"] == "shot.png"
    assert (tmp_path / "shot.png").read_bytes() == PNG


@pytest.mark.skipif(os.name == "nt", reason="Windows file names cannot hold controls")
def test_control_characters_in_the_path_are_escaped(capsys, fake_adb, tmp_path):
    path = f"{tmp_path}/a\nb\x1b[2Jc.png"
    code, out, _ = shoot(capsys, fake_adb, path)
    assert code == 0
    assert out.count("\n") == 1
    assert "\x1b" not in out
    assert "a\\nb\\x1b[2Jc.png" in out
    code, out, _ = shoot(capsys, fake_adb, path, "--json")
    assert code == 2
    assert "\x1b" not in out
    assert json.loads(out)["error"]["code"] == "usage_error"


def test_a_refused_name_is_reported_escaped(capsys, fake_adb, tmp_path, monkeypatch):
    # What Windows does with a control character in a file name.
    def refuse(*_args, **_kwargs):
        raise OSError(errno.EINVAL, "Invalid argument")

    monkeypatch.setattr(pngfile, "open", refuse, raising=False)
    path = f"{tmp_path}/a\nb\x1b[2Jc.png"
    code, out, err = shoot(capsys, fake_adb, path)
    assert (code, out) == (1, "")
    assert err.count("\n") == 1
    assert "\x1b" not in err
    assert "a\\nb\\x1b[2Jc.png" in err
    code, out, _ = shoot(capsys, fake_adb, path, "--json")
    assert code == 1
    assert "\x1b" not in out
    error = json.loads(out)["error"]
    assert error["code"] == "file_error"
    assert error["details"] == {"path": path, "created": False}
    assert list(tmp_path.iterdir()) == []


def test_common_options_work_before_and_after_the_command(capsys, fake_adb, tmp_path):
    fake_adb.add_device("other-1")
    first = tmp_path / "one.png"
    code, out, _ = invoke(
        capsys,
        "-s",
        SERIAL,
        "--adb-server",
        fake_adb.address,
        "--no-start-server",
        "--json",
        "screenshot",
        "-o",
        str(first),
    )
    assert code == 0
    assert json.loads(out)["device"] == {"serial": SERIAL}
    second = tmp_path / "two.png"
    code, out, _ = invoke(
        capsys,
        "screenshot",
        "-o",
        str(second),
        "-s",
        SERIAL,
        "--adb-server",
        fake_adb.address,
        "--no-start-server",
        "--json",
    )
    assert code == 0
    assert json.loads(out)["device"] == {"serial": SERIAL}
    assert first.read_bytes() == second.read_bytes() == PNG


def test_two_devices_without_a_choice_make_no_file(capsys, fake_adb, tmp_path):
    fake_adb.add_device("other-1")
    code, out, err = shoot(capsys, fake_adb, tmp_path / "shot.png")
    assert (code, out) == (4, "")
    assert "choose one by its serial, or set ANDROID_SERIAL" in err
    assert list(tmp_path.iterdir()) == []


def test_no_server_gives_exit_3_and_no_file(capsys, tmp_path):
    target = tmp_path / "shot.png"
    code, _, _ = invoke(
        capsys,
        "screenshot",
        "-o",
        str(target),
        "--adb-server",
        unused_address(),
        "--no-start-server",
    )
    assert code == 3
    assert not target.exists()


def test_a_trailing_separator_makes_no_file_and_the_error_shows_it(
    capsys, fake_adb, tmp_path
):
    path = f"{tmp_path}/shots/"
    code, _, err = shoot(capsys, fake_adb, path)
    assert (code, "cannot create" in err) == (1, True)
    assert list(tmp_path.iterdir()) == []


def lit_number(device: Device) -> int | None:
    return device._screenshot_and_display()[1]


def test_the_public_screenshot_still_returns_only_the_bytes(device, android):
    two_displays(android, dumpsys=two_display_text(folded=True))
    assert device.screenshot() == SECOND_PNG
    assert isinstance(device.screenshot(), bytes)


def test_the_lit_number_is_none_on_a_single_display_device(device):
    assert device._screenshot_and_display() == (PNG, None)


def test_the_lit_number_comes_with_the_bytes(device, android):
    two_displays(android, dumpsys=two_display_text(folded=True))
    assert device._screenshot_and_display() == (SECOND_PNG, 1)
    two_displays(android)
    assert device._screenshot_and_display() == (SECOND_PNG, 0)


def test_no_state_is_stored_on_the_device(device, android):
    before = dict(vars(device))
    two_displays(android, dumpsys=two_display_text(folded=True))
    device.screenshot()
    lit_number(device)
    assert vars(device).keys() == before.keys()
    assert not [name for name in vars(device) if "lit" in name or "screenshot" in name]


def test_the_display_text_is_parsed_once_before_the_recapture(
    device, android, fake_adb, monkeypatch
):
    from uiprobe.device import screen

    calls: list[list[str]] = []
    real = screen.parse_active_display

    def counting(text):
        calls.append(commands(fake_adb))
        return real(text)

    monkeypatch.setattr(screen, "parse_active_display", counting)
    two_displays(android, dumpsys=two_display_text(folded=True))
    device.screenshot()
    assert len(calls) == 1
    assert calls[0] == ["exec:screencap -p", "shell:dumpsys display"]
    assert commands(fake_adb).count("shell:dumpsys display") == 1


def test_json_keeps_display_and_adds_display_on_when_another_display_is_on(
    capsys, android, fake_adb, tmp_path
):
    two_displays(android, dumpsys=two_display_text(folded=True))
    code, out, err = shoot(capsys, fake_adb, tmp_path / "fold.png", "--json")
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert list(payload)[-2:] == ["display", "display_on"]
    # wm size is 320x640, turned to the landscape image; as on main.
    assert payload["display"] == {"width": 640, "height": 320}
    assert payload["display_on"] == {"width": 3, "height": 2}
    assert "shell:wm size" in fake_adb.requests


@pytest.mark.parametrize("spelling", ["0", "00"])
def test_json_has_no_display_on_when_display_zero_is_on(
    capsys, android, fake_adb, tmp_path, spelling
):
    text = two_display_text()
    if spelling == "00":
        text = (
            text.replace("mDisplayId=0", "mDisplayId=00")
            .replace("displayId=0,", "displayId=00,")
            .replace("Display 0:", "Display 00:")
        )
    two_displays(android, dumpsys=text)
    code, out, _ = shoot(capsys, fake_adb, tmp_path / "open.png", "--json")
    assert code == 0
    payload = json.loads(out)
    assert "display_on" not in payload
    assert payload["display"] == {"width": 640, "height": 320}


def test_json_has_no_display_on_when_the_warning_is_odd(
    capsys, android, fake_adb, tmp_path
):
    script(android, b"[Warning] something else\n")
    target = tmp_path / "odd.png"
    code, _, _ = shoot(capsys, fake_adb, target, "--json")
    assert code != 0
    assert not target.exists()


def test_json_of_an_ordinary_device_has_no_display_on(capsys, fake_adb, tmp_path):
    _, out, _ = shoot(capsys, fake_adb, tmp_path / "x.png", "--json")
    assert "display_on" not in json.loads(out)


def test_plain_output_is_the_same_when_another_display_is_on(
    capsys, android, fake_adb, tmp_path
):
    two_displays(android, dumpsys=two_display_text(folded=True))
    target = tmp_path / "fold.png"
    code, out, _ = shoot(capsys, fake_adb, target)
    assert (code, out) == (0, f"saved {target} (3x2, {len(SECOND_PNG)} bytes)\n")


@pytest.mark.usefixtures("android")
def test_a_replaced_screenshot_method_is_still_used_by_the_command(
    tmp_path, monkeypatch, fake_adb
) -> None:
    from uiprobe import Device, cli
    from uiprobe.errors import ScreenshotFailedError

    def refuse(_self: Device) -> bytes:
        raise ScreenshotFailedError("replaced", details={"reason": "replaced"})

    monkeypatch.setattr(Device, "screenshot", refuse)
    code = cli.run(
        [
            "--adb-server",
            f"tcp:127.0.0.1:{fake_adb.port}",
            "--no-start-server",
            "screenshot",
            "-o",
            str(tmp_path / "shot.png"),
            "--json",
        ]
    )
    assert code == 16
    assert not (tmp_path / "shot.png").exists()


@pytest.mark.usefixtures("android")
def test_a_subclass_attribute_does_not_shadow_the_internal_capture(fake_adb) -> None:
    from uiprobe import Device

    class Odd(Device):
        _screenshot_and_display = None  # type: ignore[assignment]

    device = Odd(adb_server=f"tcp:127.0.0.1:{fake_adb.port}", start_server=False)
    assert device.screenshot().startswith(b"\x89PNG")
