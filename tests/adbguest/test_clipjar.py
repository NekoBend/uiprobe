"""The clipboard helper jar: built in memory, byte for byte the one that was tried."""

from __future__ import annotations

import hashlib
import io
import zipfile
import zlib

import pytest

from adbguest import clipjar

from .dex_check import DexError, check_jar, load_jar

# The pinned hash again, written out here on purpose: changing the helper has
# to change this line and `clipjar.JAR_SHA256` together, in one change.
TRIED_ON_EMULATORS = "1b0ebd2892e8ec5cd49226c1ed30ffa776cb9bcc605f8d7a207c3c7f1432be0f"


def test_the_build_is_the_pinned_jar_byte_for_byte():
    data = clipjar.build_jar()
    assert hashlib.sha256(data).hexdigest() == TRIED_ON_EMULATORS
    assert clipjar.JAR_SHA256 == TRIED_ON_EMULATORS
    assert len(data) == 2990


def test_two_builds_are_identical():
    assert clipjar.build_jar() == clipjar.build_jar()


def test_pinned_jar_returns_the_bytes_when_they_match():
    assert clipjar.pinned_jar() == clipjar.build_jar()


def test_pinned_jar_refuses_other_bytes(monkeypatch):
    changed = bytearray(clipjar.build_jar())
    changed[100] ^= 1
    monkeypatch.setattr(clipjar, "build_jar", lambda: bytes(changed))
    with pytest.raises(ValueError, match="not the pinned one"):
        clipjar.pinned_jar()


@pytest.mark.parametrize("data", [b"", b"x", b"PK\x05\x06" + bytes(18)])
def test_pinned_jar_refuses_any_different_bytes(monkeypatch, data):
    monkeypatch.setattr(clipjar, "build_jar", lambda: data)
    with pytest.raises(ValueError, match="not the pinned one"):
        clipjar.pinned_jar()


def test_the_independent_checker_accepts_the_build():
    dex = check_jar(clipjar.build_jar())
    assert clipjar.DEVICE_JAR in dex.strings  # the path the helper deletes
    assert "Luiprobe/ClipHelper;" in dex.types


def test_an_input_that_ends_before_its_line_exits_without_the_clipboard():
    # Read back from the built jar. The helper reads its text up to a newline;
    # when the input ends first, it must do nothing but exit with status 1.
    dex = check_jar(clipjar.build_jar())
    (code,) = [c for m, _, c in dex.methods_of if dex.methods[m][1] == "main"]
    at = {insn.addr: insn for insn in code.insns}

    def called(insn):
        return dex.methods[insn.index][:2] if insn.name.startswith("invoke") else None

    # The one read of the input, and the two branches on what it returned.
    (read,) = [i for i in code.insns if called(i) == ("Ljava/io/InputStream;", "read")]
    result = at[read.addr + read.width]
    ended = at[result.addr + result.width]
    newline = at[ended.addr + ended.width]
    assert (result.name, ended.name, newline.name) == ("move-result", "if-ltz", "if-eq")
    assert ended.regs == result.regs
    # A line feed, in the register compared with the result, goes on to the text.
    assert result.regs[0] in newline.regs
    (feed,) = set(newline.regs) - set(result.regs)
    values = [i.lit for i in code.insns if i.addr < read.addr and i.regs == [feed]]
    assert values == [10]
    # Any other byte is kept, and the next one is read.
    write = at[newline.addr + newline.width]
    again = at[write.addr + write.width]
    assert called(write) == ("Ljava/io/ByteArrayOutputStream;", "write")
    assert write.regs[1:] == result.regs
    assert again.name.startswith("goto")
    assert again.target == read.addr
    onward = [i for i in code.insns if i.addr >= newline.target and called(i)]
    assert called(onward[0]) == ("Ljava/io/ByteArrayOutputStream;", "toString")

    status = at[ended.target]
    leave = at[status.addr + status.width]
    assert status.name.startswith("const/")
    assert status.lit == 1
    assert called(leave) == ("Ljava/lang/System;", "exit")
    assert leave.regs == status.regs


def test_the_checker_rejects_a_changed_helper():
    data = bytearray(clipjar.build_jar())
    start = data.index(b"classes.dex") + len(b"classes.dex") + 7
    data[start + 200] ^= 0xFF  # a byte inside the dex: the checksum no longer fits
    with pytest.raises(DexError):
        check_jar(bytes(data))


def test_the_jar_is_what_zipfile_writes_for_the_same_entry():
    # The tried jar came from `zipfile` with exactly these settings; the
    # hand-written zip must equal it.
    info = zipfile.ZipInfo("classes.dex", date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o644 << 16
    info.extra = (0xD935).to_bytes(2, "little") + (3).to_bytes(2, "little")
    info.extra += (4).to_bytes(2, "little") + b"\0"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as jar:
        jar.writestr(info, load_jar(clipjar.build_jar()))
    assert out.getvalue() == clipjar.build_jar()


def test_the_jar_holds_one_stored_classes_dex():
    with zipfile.ZipFile(io.BytesIO(clipjar.build_jar())) as jar:
        assert jar.namelist() == ["classes.dex"]
        assert jar.testzip() is None
        info = jar.getinfo("classes.dex")
        assert info.compress_type == zipfile.ZIP_STORED
        assert info.date_time == (1980, 1, 1, 0, 0, 0)


def test_the_device_path_is_the_one_the_plan_names():
    assert clipjar.DEVICE_JAR == "/data/local/tmp/uiprobe-clip.jar"


@pytest.mark.parametrize("data", [b"", b"a", bytes(range(256)) * 300])
def test_the_checksums_equal_zlib(data):
    assert clipjar.crc32(data) == zlib.crc32(data)
    assert clipjar.adler32(data) == zlib.adler32(data)


def test_require_pinned_accepts_only_the_exact_bytes():
    data = clipjar.build_jar()
    assert clipjar.require_pinned(data) is data
    for other in (b"", data + b"x", data[:-1], bytearray(data), "text"):
        with pytest.raises(ValueError, match="not the pinned one"):
            clipjar.require_pinned(other)


def test_require_pinned_refuses_a_bytes_subclass():
    class Sneaky(bytes):
        __slots__ = ()

    with pytest.raises(ValueError, match="not the pinned one"):
        clipjar.require_pinned(Sneaky(clipjar.build_jar()))
