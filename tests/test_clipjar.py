"""The clipboard helper jar: built in memory, byte for byte the one that was tried."""

from __future__ import annotations

import hashlib
import io
import zipfile
import zlib

import pytest

from adbguest import clipjar
from tests.dex_check import DexError, check_jar, load_jar

# The pinned hash again, written out here on purpose: changing the helper has
# to change this line and `clipjar.JAR_SHA256` together, in one change.
TRIED_ON_EMULATORS = "3da7d77e720e15348efb71b529a09938a98a8c9da2a6d2099e166c4edf1ce7a6"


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
