"""Tests for the settings file reader in `uidrive.settingsfile`.

They cover reading one file safely (`read_toml`, `_read_bytes`), decoding it,
the wording of its errors, the `_Reader` checks, the text helpers and
`merge_versioned`, without any other package.
"""

from __future__ import annotations

import errno
import ntpath
import os
import posixpath
import sys
import threading
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from uidrive import settingsfile
from uidrive.settingsfile import (
    MAX_SETTINGS_BYTES,
    SettingsError,
    _capped,
    _capped_parse_error,
    _decode,
    _folder_form_base,
    _read_bytes,
    _read_descriptor,
    _Reader,
    _shown,
    _value_text,
    _without_trailing_separators,
    merge_versioned,
    read_toml,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

POSIX_ONLY = pytest.mark.skipif(
    sys.platform == "win32", reason="needs POSIX file system behaviour"
)
NO_LINKS = pytest.mark.skipif(
    sys.platform == "win32", reason="creating symbolic links needs a privilege"
)
TEXT = 'format_version = 1\n\n[keys]\nrefuse = ["KEYCODE_POWER"]\n'
HUGE = "0x" + "f" * 5000  # 20000 bits; too long to print as decimal digits


def write(folder: Path, data: bytes | str = TEXT, name: str = "uiprobe.toml") -> Path:
    path = folder / name
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    return path


def refusal(path: str | os.PathLike[str], call: Callable[..., object] = read_toml):
    """Return the `SettingsError` that `call(path)` raises."""
    with pytest.raises(SettingsError) as info:
        call(path)
    assert isinstance(info.value, ValueError)
    return info.value


@pytest.fixture
def digit_limit() -> Iterator[None]:
    """Use Python's default int-to-str digit limit, whatever the host set."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        yield
    finally:
        sys.set_int_max_str_digits(before)


def after_first_read(monkeypatch: pytest.MonkeyPatch, action: Callable[[], object]):
    """Run `action()` once, right after the reader's first `os.read`."""
    real = os.read
    calls: list[int] = []

    def read(fd: int, size: int) -> bytes:
        data = real(fd, size)
        calls.append(size)
        if len(calls) == 1:
            action()
        return data

    monkeypatch.setattr(settingsfile.os, "read", read)
    return calls


def fail_for(
    monkeypatch: pytest.MonkeyPatch, name: str, target: str, error: Exception
) -> None:
    """Make `os.<name>(target)` raise `error`; other arguments work as usual."""
    real = getattr(os, name)

    def patched(path: object, *args: object, **kwargs: object):
        if path == target:
            raise error
        return real(path, *args, **kwargs)

    monkeypatch.setattr(settingsfile.os, name, patched)


# -- read_toml -----------------------------------------


def test_read_toml_returns_the_path_a_reader_and_the_tables(tmp_path):
    path = write(tmp_path)
    location, reader, parsed = read_toml(path)
    assert location == path
    assert isinstance(location, Path)
    assert isinstance(reader, _Reader)
    assert reader.shown == str(path)
    assert parsed == {"format_version": 1, "keys": {"refuse": ["KEYCODE_POWER"]}}


def test_read_toml_takes_a_str_and_a_path_alike(tmp_path):
    path = write(tmp_path)
    assert read_toml(str(path))[2] == read_toml(path)[2]
    assert read_toml(str(path))[0] == path


def test_read_toml_reads_an_empty_file_as_an_empty_table(tmp_path):
    assert read_toml(write(tmp_path, b""))[2] == {}


def test_read_toml_names_the_path_once_as_given(tmp_path):
    reader = read_toml(write(tmp_path))[1]
    assert reader.fail("key", "bad").args == (f"{tmp_path / 'uiprobe.toml'}: key: bad",)


def test_read_toml_uses_one_string_for_the_whole_read(tmp_path):
    path = write(tmp_path)
    other = write(tmp_path, "format_version = 2\n", "other.toml")

    class Shifting:
        """A path-like that names another file each time it is asked."""

        def __init__(self) -> None:
            self.names = [str(path), str(other)]

        def __fspath__(self) -> str:
            return self.names.pop(0)

    location, _reader, parsed = read_toml(Shifting())  # type: ignore[arg-type]
    assert location == path
    assert parsed["format_version"] == 1


@POSIX_ONLY
def test_a_path_with_a_trailing_dot_part_is_opened_as_given(tmp_path):
    path = write(tmp_path)
    error = refusal(f"{path}/.")
    assert str(error).startswith(f"{path}/.: cannot be read: ")
    assert "Not a directory" in str(error)


# -- _read_bytes: what is at the path -----------------------------------------


def test_a_missing_file_is_refused(tmp_path):
    path = tmp_path / "none.toml"
    assert str(refusal(path)) == f"{path}: no such file"
    assert str(refusal(path, lambda p: _read_bytes(p, "shown"))) == (
        "shown: no such file"
    )


@NO_LINKS
def test_a_broken_link_says_its_target_is_missing(tmp_path):
    link = tmp_path / "link.toml"
    link.symlink_to(tmp_path / "gone.toml")
    assert str(refusal(link)) == f"{link}: no such file: the link's target is missing"


@NO_LINKS
def test_a_link_to_a_file_is_read(tmp_path):
    link = tmp_path / "link.toml"
    link.symlink_to(write(tmp_path))
    assert _read_bytes(str(link), "x") == TEXT.encode()
    assert read_toml(link)[2]["format_version"] == 1


def test_a_directory_is_refused(tmp_path):
    assert str(refusal(tmp_path)) == f"{tmp_path}: not a regular file"


@POSIX_ONLY
def test_a_fifo_is_refused_without_blocking(tmp_path):
    fifo = tmp_path / "pipe.toml"
    os.mkfifo(fifo)
    outcome: list[SettingsError] = []

    def run() -> None:
        try:
            read_toml(fifo)
        except SettingsError as error:
            outcome.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=10)
    if thread.is_alive():
        # Release the blocked open, then fail.
        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        thread.join(timeout=5)
        pytest.fail("reading a FIFO blocked")
    assert [str(error) for error in outcome] == [f"{fifo}: not a regular file"]


def test_a_failed_open_of_a_directory_still_says_not_a_regular_file(
    tmp_path, monkeypatch
):
    # Windows cannot open a directory at all (PermissionError).
    fail_for(
        monkeypatch,
        "open",
        str(tmp_path),
        PermissionError(errno.EACCES, "Permission denied"),
    )
    assert str(refusal(str(tmp_path))) == f"{tmp_path}: not a regular file"


def test_a_failed_open_of_a_file_gives_the_system_text(tmp_path, monkeypatch):
    path = write(tmp_path)
    fail_for(
        monkeypatch,
        "open",
        str(path),
        PermissionError(errno.EACCES, "Permission denied"),
    )
    assert str(refusal(str(path))) == (
        f"{path}: cannot be read: [Errno 13] Permission denied"
    )


def test_a_failed_open_of_something_that_cannot_be_looked_up_is_cannot_be_read(
    tmp_path, monkeypatch
):
    target = str(tmp_path / "x.toml")
    fail_for(monkeypatch, "open", target, OSError(errno.EIO, "boom"))
    fail_for(monkeypatch, "stat", target, OSError(errno.EIO, "no stat"))
    assert str(refusal(target)) == f"{target}: cannot be read: [Errno 5] boom"


def test_a_path_with_nul_is_refused_with_the_escaped_name():
    message = str(refusal("a\x00b.toml"))
    assert message.startswith("a\\x00b.toml: cannot be read: ")
    assert "null" in message
    assert "\x00" not in message


def test_the_message_names_the_path_escaped(tmp_path):
    path = str(tmp_path / "a\x1bb.toml")
    message = str(refusal(path))
    # Windows gives its own reason: the name is not valid there at all.
    assert message.startswith(f"{_shown(path)}: ")
    assert "\x1b" not in message


# -- _read_bytes: size limit -----------------------------------------


def test_a_file_of_exactly_the_limit_is_read(tmp_path):
    path = write(tmp_path, b"#" * MAX_SETTINGS_BYTES)
    assert len(_read_bytes(str(path), "x")) == MAX_SETTINGS_BYTES
    assert read_toml(path)[2] == {}


def test_a_file_one_byte_over_the_limit_is_refused(tmp_path):
    path = write(tmp_path, b"#" * (MAX_SETTINGS_BYTES + 1))
    assert str(refusal(path)) == f"{path}: larger than {MAX_SETTINGS_BYTES} bytes"


def test_the_limit_can_be_given_by_the_caller(tmp_path):
    path = write(tmp_path, b"0123456789")
    assert _read_bytes(str(path), "x", 10) == b"0123456789"
    with pytest.raises(SettingsError) as info:
        _read_bytes(str(path), "shown", 9)
    assert str(info.value) == "shown: larger than 9 bytes"


def test_the_default_limit_is_looked_up_when_the_file_is_read(tmp_path, monkeypatch):
    path = write(tmp_path, b"123456")
    monkeypatch.setattr(settingsfile, "MAX_SETTINGS_BYTES", 5)
    assert str(refusal(path)) == f"{path}: larger than 5 bytes"
    monkeypatch.setattr(settingsfile, "MAX_SETTINGS_BYTES", 6)
    assert _read_bytes(str(path), "x") == b"123456"


def test_a_large_file_is_refused_before_it_is_read(tmp_path, monkeypatch):
    path = write(tmp_path, b"#" * (MAX_SETTINGS_BYTES + 1))

    def must_not_read(*_args: object) -> bytes:
        raise AssertionError("the file was read")

    monkeypatch.setattr(settingsfile.os, "read", must_not_read)
    assert str(refusal(path)).endswith(f"larger than {MAX_SETTINGS_BYTES} bytes")


def test_a_growing_file_stops_at_one_byte_past_the_limit(tmp_path, monkeypatch):
    limit = 100_000
    path = write(tmp_path, b"#" * (limit - 10))
    real = os.read
    sizes: list[int] = []
    total = [0]

    def growing(fd: int, size: int) -> bytes:
        data = real(fd, size)
        sizes.append(size)
        total[0] += len(data)
        with path.open("ab") as handle:
            handle.write(b"#" * 50_000)
        return data

    monkeypatch.setattr(settingsfile.os, "read", growing)
    with pytest.raises(SettingsError) as info:
        _read_bytes(str(path), "x", limit)
    assert str(info.value) == f"x: larger than {limit} bytes"
    assert total[0] == limit + 1
    assert sizes == [65536, limit + 1 - 65536]


def test_a_file_is_read_in_chunks_of_at_most_64_kib(tmp_path, monkeypatch):
    data = b"#" * (3 * 65536 + 5)
    path = write(tmp_path, data)
    sizes = after_first_read(monkeypatch, lambda: None)
    assert _read_bytes(str(path), "x") == data
    assert sizes == [65536] * 5  # the last read finds the end


# -- _read_bytes: changes during the read -----------------------------------------


def test_a_file_that_grew_during_the_read_is_refused(tmp_path, monkeypatch):
    path = write(tmp_path, "# a\n")
    after_first_read(monkeypatch, lambda: path.write_bytes(b"# a\n# b\n"))
    assert str(refusal(path)) == (
        f"{path}: the file changed while it was read; try again"
    )


def test_a_same_size_rewrite_with_a_new_mtime_is_refused(tmp_path, monkeypatch):
    path = write(tmp_path, "# aaaa\n")

    def rewrite() -> None:
        info = path.stat()
        path.write_bytes(b"# bbbb\n")
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))

    after_first_read(monkeypatch, rewrite)
    assert str(refusal(path)).endswith("the file changed while it was read; try again")


@POSIX_ONLY
def test_a_same_size_rewrite_with_a_restored_mtime_is_refused(tmp_path, monkeypatch):
    path = write(tmp_path, "# aaaa\n")

    def rewrite() -> None:
        info = path.stat()
        path.write_bytes(b"# bbbb\n")
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        for _ in range(200):  # a coarse clock may need a few ticks to move ctime
            if path.stat().st_ctime_ns != info.st_ctime_ns:
                break
            time.sleep(0.01)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        after = path.stat()
        assert after.st_mtime_ns == info.st_mtime_ns
        assert after.st_ctime_ns != info.st_ctime_ns

    after_first_read(monkeypatch, rewrite)
    assert str(refusal(path)).endswith("the file changed while it was read; try again")


def test_fewer_bytes_than_the_size_is_refused_as_a_change(tmp_path, monkeypatch):
    path = write(tmp_path, "# some text\n")
    monkeypatch.setattr(settingsfile.os, "read", lambda _fd, _size: b"")
    assert str(refusal(path)) == (
        f"{path}: the file changed while it was read; try again"
    )


@POSIX_ONLY
def test_a_path_replaced_by_another_file_is_refused(tmp_path, monkeypatch):
    path = write(tmp_path)

    def replace() -> None:
        path.unlink()
        path.write_bytes(TEXT.encode())  # same bytes, another file

    after_first_read(monkeypatch, replace)
    assert str(refusal(path)).endswith("the file changed while it was read; try again")


@POSIX_ONLY
def test_a_path_removed_after_the_read_is_refused(tmp_path, monkeypatch):
    path = write(tmp_path)
    after_first_read(monkeypatch, path.unlink)
    assert str(refusal(path)) == (
        f"{path}: the file changed while it was read; try again"
    )


@POSIX_ONLY
def test_a_path_removed_after_the_last_descriptor_check_is_refused(
    tmp_path, monkeypatch
):
    path = write(tmp_path)
    real_fstat = os.fstat
    calls: list[int] = []

    def fstat(fd: int) -> os.stat_result:
        calls.append(fd)
        result = real_fstat(fd)
        if len(calls) == 2:  # the check after the read; only the path is left
            path.unlink()
        return result

    monkeypatch.setattr(settingsfile.os, "fstat", fstat)
    assert str(refusal(path)) == (
        f"{path}: the file changed while it was read; try again"
    )
    assert len(calls) == 2


@NO_LINKS
def test_a_link_switched_to_another_file_is_refused(tmp_path, monkeypatch):
    first = write(tmp_path, TEXT, "a.toml")
    second = write(tmp_path, TEXT, "b.toml")
    link = tmp_path / "link.toml"
    link.symlink_to(first)

    def switch() -> None:
        link.unlink()
        link.symlink_to(second)

    after_first_read(monkeypatch, switch)
    assert str(refusal(link)).endswith("the file changed while it was read; try again")


@NO_LINKS
def test_a_switch_away_and_back_gives_the_opened_files_bytes(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = write(tmp_path / "a", TEXT)
    second = write(tmp_path / "b", "# other\n")
    link = tmp_path / "link.toml"
    link.symlink_to(first)
    real_open, real_fstat = os.open, os.fstat
    fstats: list[int] = []

    def open_then_switch(path: str, flags: int, *args: int) -> int:
        fd = real_open(path, flags, *args)
        link.unlink()
        link.symlink_to(second)  # the other file right after the open
        return fd

    def fstat(fd: int) -> os.stat_result:
        fstats.append(fd)
        if len(fstats) == 2:  # the first file again before the final path check
            link.unlink()
            link.symlink_to(first)
        return real_fstat(fd)

    monkeypatch.setattr(settingsfile.os, "open", open_then_switch)
    monkeypatch.setattr(settingsfile.os, "fstat", fstat)
    assert _read_bytes(str(link), "x") == TEXT.encode()


# -- _read_bytes: errors from the system -----------------------------------------


def test_a_read_error_is_reported_with_the_system_text(tmp_path, monkeypatch):
    path = write(tmp_path)

    def broken(_fd: int, _size: int) -> bytes:
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(settingsfile.os, "read", broken)
    assert str(refusal(path)) == (
        f"{path}: cannot be read: [Errno 5] input/output error"
    )


def test_a_failing_fstat_is_reported_with_the_system_text(tmp_path, monkeypatch):
    path = write(tmp_path)

    def broken(_fd: int) -> os.stat_result:
        raise OSError(errno.EIO, "no status")

    with monkeypatch.context() as scoped:  # os is shared: keep the patch short
        scoped.setattr(settingsfile.os, "fstat", broken)
        message = str(refusal(path))
    assert message == f"{path}: cannot be read: [Errno 5] no status"


def test_a_value_error_while_reading_is_reported_as_cannot_be_read(
    tmp_path, monkeypatch
):
    path = write(tmp_path)

    def broken(_fd: int, _size: int) -> bytes:
        raise ValueError("odd value")

    monkeypatch.setattr(settingsfile.os, "read", broken)
    assert str(refusal(path)) == f"{path}: cannot be read: odd value"


def test_the_system_text_is_shown_escaped(tmp_path, monkeypatch):
    path = write(tmp_path)

    def broken(_fd: int, _size: int) -> bytes:
        raise OSError(errno.EIO, "bad\x1btext")

    monkeypatch.setattr(settingsfile.os, "read", broken)
    assert str(refusal(path)).endswith("[Errno 5] bad\\x1btext")


@pytest.mark.parametrize(
    "error", [PermissionError(errno.EACCES, "denied"), ValueError("odd")]
)
def test_a_failing_final_path_check_is_reported_as_cannot_be_read(
    tmp_path, monkeypatch, error
):
    path = write(tmp_path)
    fail_for(monkeypatch, "stat", str(path), error)
    assert str(refusal(str(path))) == f"{path}: cannot be read: {error}"


def test_an_error_that_is_not_about_the_file_is_not_hidden(tmp_path, monkeypatch):
    path = write(tmp_path)

    def broken(_fd: int) -> os.stat_result:
        raise RuntimeError("unexpected")

    with monkeypatch.context() as scoped:  # os is shared: keep the patch short
        scoped.setattr(settingsfile.os, "fstat", broken)
        with pytest.raises(RuntimeError, match="unexpected"):
            read_toml(path)


def test_read_descriptor_wording_comes_from_the_caller(tmp_path):
    path = write(tmp_path, b"abcdef")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        assert _read_descriptor(fd, str(path), lambda t: SettingsError(f"w: {t}")) == (
            b"abcdef"
        )
        os.lseek(fd, 0, os.SEEK_SET)
        with pytest.raises(SettingsError) as info:
            _read_descriptor(fd, str(path), lambda t: SettingsError(f"w: {t}"), 5)
        assert str(info.value) == "w: larger than 5 bytes"
    finally:
        os.close(fd)


# -- _read_bytes: the descriptor -----------------------------------------


def count_descriptors(monkeypatch: pytest.MonkeyPatch):
    opened: list[int] = []
    closed: list[int] = []
    real_open, real_close = os.open, os.close

    def counting_open(path: str, flags: int, *args: int) -> int:
        fd = real_open(path, flags, *args)
        opened.append(fd)
        return fd

    def counting_close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(settingsfile.os, "open", counting_open)
    monkeypatch.setattr(settingsfile.os, "close", counting_close)
    return opened, closed


@pytest.mark.parametrize(
    "case", ["ok", "large", "directory", "read-error", "changed", "missing"]
)
def test_the_descriptor_is_closed_on_every_path(tmp_path, monkeypatch, case):
    opened, closed = count_descriptors(monkeypatch)
    path = write(tmp_path)
    if case == "large":
        path = write(tmp_path, b"#" * (MAX_SETTINGS_BYTES + 1), "big.toml")
    elif case == "directory":
        path = tmp_path
    elif case == "missing":
        path = tmp_path / "none.toml"
    elif case == "read-error":

        def broken(_fd: int, _size: int) -> bytes:
            raise OSError(errno.EIO, "input/output error")

        monkeypatch.setattr(settingsfile.os, "read", broken)
    elif case == "changed":
        after_first_read(monkeypatch, lambda: path.write_bytes(b"# changed\n"))
    if case == "ok":
        read_toml(path)
    else:
        refusal(path)
    assert closed == opened
    # No descriptor exists when the open itself fails (always for a missing
    # path, and for a directory on Windows).
    no_open = case == "missing" or (case == "directory" and sys.platform == "win32")
    assert len(opened) == (0 if no_open else 1)


def test_a_failing_close_does_not_hide_the_refusal(tmp_path, monkeypatch):
    path = write(tmp_path, b"#" * (MAX_SETTINGS_BYTES + 1))
    real_close = os.close

    def failing(fd: int) -> None:
        real_close(fd)
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(settingsfile.os, "close", failing)
    assert str(refusal(path)) == f"{path}: larger than {MAX_SETTINGS_BYTES} bytes"


def test_a_failing_close_after_a_good_read_does_not_fail_the_read(
    tmp_path, monkeypatch
):
    path = write(tmp_path)
    real_close = os.close

    def failing(fd: int) -> None:
        real_close(fd)
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(settingsfile.os, "close", failing)
    assert _read_bytes(str(path), "x") == TEXT.encode()


def test_the_descriptor_is_closed_after_an_unexpected_error(tmp_path, monkeypatch):
    opened, closed = count_descriptors(monkeypatch)
    path = write(tmp_path)

    def boom(_fd: int) -> os.stat_result:
        raise RuntimeError("unexpected")

    with monkeypatch.context() as scoped:  # os is shared: keep the patch short
        scoped.setattr(settingsfile.os, "fstat", boom)
        with pytest.raises(RuntimeError):
            read_toml(path)
    assert closed == opened
    assert len(opened) == 1


def test_the_file_is_opened_once_with_read_only_flags(tmp_path, monkeypatch):
    path = write(tmp_path)
    calls: list[tuple[object, int]] = []
    real_open = os.open

    def recording(target: str, flags: int, *args: int) -> int:
        calls.append((target, flags))
        return real_open(target, flags, *args)

    monkeypatch.setattr(settingsfile.os, "open", recording)
    read_toml(path)
    assert len(calls) == 1
    target, flags = calls[0]
    assert target == str(path)
    writing = (
        os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_EXCL
    )
    assert flags & writing == 0
    assert flags & 0b11 == os.O_RDONLY
    if sys.platform == "win32":
        assert flags & os.O_BINARY
        assert flags & os.O_NOINHERIT
    else:
        assert flags & os.O_NONBLOCK
        assert flags & os.O_CLOEXEC
        assert flags & os.O_NOCTTY
        assert not flags & os.O_NOFOLLOW


# -- _decode -----------------------------------------


def test_decode_returns_plain_utf8_unchanged():
    assert _decode("a = 'é日'\r\n".encode(), "f") == "a = 'é日'\r\n"
    assert _decode(b"", "f") == ""


def test_decode_drops_one_utf8_bom():
    assert _decode(b"\xef\xbb\xbfa = 1\n", "f") == "a = 1\n"
    assert _decode(b"\xef\xbb\xbf", "f") == ""


@pytest.mark.parametrize("bom", [b"\xff\xfe", b"\xfe\xff"])
def test_decode_refuses_utf16_by_its_bom(bom):
    with pytest.raises(SettingsError) as info:
        _decode(bom + "a = 1\n".encode("utf-16-le"), "f.toml")
    assert str(info.value) == "f.toml: the file is UTF-16; save it as UTF-8"


def test_decode_refuses_nul_with_the_utf16_hint():
    expected = "f.toml: the file holds NUL; it looks like UTF-16, save it as UTF-8"
    for data in (
        "a = 1\n".encode("utf-16-le"),
        b"a = 1\n\x00",
        b"\xef\xbb\xbfa\x00",
    ):
        with pytest.raises(SettingsError) as info:
            _decode(data, "f.toml")
        assert str(info.value) == expected


@pytest.mark.parametrize(
    ("data", "line"),
    [
        (b"\xff", 1),
        (b"a = 1\n# \xff\n", 2),
        (b"a\nb\nc\xc3\n", 3),
        (b"a\r\nb\r\n\x80", 3),
        (b"\xef\xbb\xbfa\n\xff", 2),
        (b"x\n\xed\xa0\x80", 2),  # an encoded surrogate is not UTF-8
        (b"ok\n\n\n\xe6\x97", 4),  # cut inside a character at the end
    ],
)
def test_decode_names_the_line_of_the_first_bad_byte(data, line):
    with pytest.raises(SettingsError) as info:
        _decode(data, "f.toml")
    assert str(info.value) == (
        f"f.toml: line {line} is not valid UTF-8; save the file as UTF-8"
    )
    assert isinstance(info.value.__cause__, UnicodeDecodeError)


def test_decode_counts_lines_only_up_to_the_first_bad_byte():
    with pytest.raises(SettingsError) as info:
        _decode(b"a\n\xff\nb\n\xfe\n", "f")
    assert str(info.value).startswith("f: line 2 ")


def test_a_file_in_bad_utf8_is_refused_by_read_toml(tmp_path):
    path = write(tmp_path, b"a = 1\n# \xff\xfe\n")
    assert str(refusal(path)) == (
        f"{path}: line 2 is not valid UTF-8; save the file as UTF-8"
    )


def test_read_toml_accepts_a_bom_and_crlf(tmp_path):
    data = b"\xef\xbb\xbf" + TEXT.replace("\n", "\r\n").encode()
    assert read_toml(write(tmp_path, data))[2]["keys"] == {"refuse": ["KEYCODE_POWER"]}


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_read_toml_refuses_utf16_files(tmp_path, encoding):
    path = write(tmp_path, TEXT.encode(encoding))
    message = str(refusal(path))
    if encoding == "utf-16-be":  # no BOM: the first byte is NUL
        assert message == (
            f"{path}: the file holds NUL; it looks like UTF-16, save it as UTF-8"
        )
    elif encoding == "utf-16":  # Python writes a BOM
        assert message == f"{path}: the file is UTF-16; save it as UTF-8"
    else:
        assert message.startswith(f"{path}: the file holds NUL")


# -- parse errors -----------------------------------------


def tomllib_message(text: str) -> str:
    with pytest.raises(tomllib.TOMLDecodeError) as info:
        tomllib.loads(text)
    return str(info.value)


def test_a_parse_error_carries_the_parsers_text(tmp_path):
    text = "format_version = \n"
    path = write(tmp_path, text)
    error = refusal(path)
    assert str(error) == (
        f"{path}: the TOML could not be parsed: {tomllib_message(text)}"
    )
    assert "(at line 1, column " in str(error)
    assert error.__cause__ is None
    assert error.__suppress_context__


def test_a_parse_error_names_the_line_and_column_of_the_problem(tmp_path):
    path = write(tmp_path, "a = 1\nb = 2\nc = = 3\n")
    assert str(refusal(path)).endswith("(at line 3, column 5)")


def test_a_huge_parser_message_is_capped_but_keeps_the_position(tmp_path):
    name = "a" * 500_000
    text = f"[{name}]\n[{name}]\n"
    path = write(tmp_path, text)
    message = str(refusal(path))
    prefix = f"{path}: the TOML could not be parsed: "
    assert message.startswith(prefix)
    detail = message.removeprefix(prefix)
    assert detail == _capped_parse_error(tomllib_message(text))
    assert len(detail) < 100
    assert "..." in detail
    assert detail.endswith("(at line 2, column 500002)")


def test_a_deeply_nested_array_is_a_settings_error(tmp_path):
    path = write(tmp_path, "a = " + "[" * 600 + "]" * 600 + "\n")
    message = str(refusal(path))
    assert message.startswith(f"{path}: the TOML could not be parsed: ")
    assert len(message) < len(str(path)) + 200


@pytest.mark.usefixtures("digit_limit")
def test_an_integer_with_too_many_digits_is_a_settings_error(tmp_path):
    path = write(tmp_path, "a = 1" + "0" * 4999 + "\n")
    message = str(refusal(path))
    assert message.startswith(f"{path}: the TOML could not be parsed: ")
    assert "Exceeds the limit" in message or "digits" in message


def test_a_parser_value_error_text_is_shown_escaped(tmp_path, monkeypatch):
    path = write(tmp_path)

    def loads(_text: str) -> dict[str, object]:
        raise ValueError("bad\x1bchar (at line 1, column 2)")

    monkeypatch.setattr(settingsfile.tomllib, "loads", loads)
    assert str(refusal(path)) == (
        f"{path}: the TOML could not be parsed: bad\\x1bchar (at line 1, column 2)"
    )


def test_capped_parse_error_keeps_the_position_tail():
    tail = " (at line 12, column 345)"
    assert _capped_parse_error("x" * 100 + tail) == "x" * 60 + "..." + tail
    assert _capped_parse_error("short" + tail) == "short" + tail
    assert _capped_parse_error("y" * 100 + " (at end of document)") == (
        "y" * 60 + "... (at end of document)"
    )


def test_capped_parse_error_caps_a_text_without_a_tail():
    assert _capped_parse_error("z" * 100) == "z" * 60 + "..."
    assert _capped_parse_error("z" * 60) == "z" * 60
    # The tail counts only at the very end, in the exact form.
    middle = "x" * 100 + " (at line 1, column 2) more"
    assert _capped_parse_error(middle) == "x" * 60 + "..."
    assert _capped_parse_error("x" * 100 + " (at line 1, column 2)\n") == (
        "x" * 60 + "..."
    )
    assert _capped_parse_error("x" * 100 + " (at line a, column 2)") == "x" * 60 + "..."


# -- _Reader -----------------------------------------


def reader(name: str = "/dir/uiprobe.toml") -> _Reader:
    return _Reader(Path(name))


def test_fail_names_the_file_the_place_and_the_problem():
    error = reader().fail("[keys] refuse", "unknown key")
    assert isinstance(error, SettingsError)
    assert str(error) == f"{Path('/dir/uiprobe.toml')}: [keys] refuse: unknown key"


def test_fail_shows_the_file_and_the_place_escaped_and_caps_the_place():
    error = _Reader(Path("a\x1bb.toml")).fail("k\x1b" + "p" * 100, "bad")
    assert str(error) == "a\\x1bb.toml: k\\x1b" + "p" * 55 + "...: bad"


def test_fail_does_not_cap_the_problem_text():
    assert str(reader("f").fail("k", "t" * 100)) == "f: k: " + "t" * 100


def test_a_windows_style_file_name_is_shown_as_it_is():
    assert _Reader(Path("C:\\Users\\me\\x.toml")).shown == (
        str(Path("C:\\Users\\me\\x.toml"))
    )


ALLOWED = frozenset({"a", "b"})


def test_table_returns_the_table():
    data = {"t": {"a": 1}}
    assert reader().table(data, "t", ALLOWED) is data["t"]
    assert reader().table({"t": {}}, "t", ALLOWED) == {}


def test_a_missing_table_is_refused_unless_optional():
    with pytest.raises(SettingsError) as info:
        reader("f").table({}, "keys", ALLOWED)
    assert str(info.value) == "f: [keys]: the table is missing"
    assert reader("f").table({}, "keys", ALLOWED, optional=True) == {}


def test_an_optional_table_that_is_present_is_still_checked():
    data = {"keys": {"a": 1}}
    assert reader().table(data, "keys", ALLOWED, optional=True) is data["keys"]
    for bad, text in (({"keys": 3}, "must be a table"), ({"keys": {"z": 1}}, None)):
        with pytest.raises(SettingsError) as info:
            reader("f").table(bad, "keys", ALLOWED, optional=True)
        assert str(info.value) == (
            f"f: [keys]: {text}" if text else "f: [keys] z: unknown key"
        )


@pytest.mark.parametrize("value", [3, "text", ["a"], True, None, 1.5])
def test_a_table_that_is_not_a_table_is_refused(value):
    with pytest.raises(SettingsError) as info:
        reader("f").table({"keys": value}, "keys", ALLOWED)
    assert str(info.value) == "f: [keys]: must be a table"


def test_an_unknown_key_is_named_with_its_table():
    with pytest.raises(SettingsError) as info:
        reader("f").table({"keys": {"a": 1, "zz": 2}}, "keys", ALLOWED)
    assert str(info.value) == "f: [keys] zz: unknown key"


def test_an_unknown_key_name_is_shown_escaped_and_capped():
    with pytest.raises(SettingsError) as info:
        reader("f").table({"t": {"k\x1b" + "q" * 100: 1}}, "t", ALLOWED)
    assert str(info.value) == "f: [t] k\\x1b" + "q" * 51 + "...: unknown key"


def test_boolean_returns_true_and_false():
    assert reader().boolean({"x": True}, "t", "x") is True
    assert reader().boolean({"x": False}, "t", "x") is False
    assert reader().boolean({"x": False}, "t", "x", default=True) is False


def test_boolean_uses_the_default_only_when_the_key_is_missing():
    assert reader().boolean({}, "t", "x", default=False) is False
    assert reader().boolean({}, "t", "x", default=True) is True


def test_a_missing_boolean_without_a_default_is_refused():
    with pytest.raises(SettingsError) as info:
        reader("f").boolean({}, "keys", "x")
    assert str(info.value) == "f: [keys] x: is missing"
    with pytest.raises(SettingsError) as info:
        reader("f").boolean({}, "", "x")
    assert str(info.value) == "f: x: is missing"


@pytest.mark.parametrize("value", [1, 0, "true", None, [True]])
def test_a_boolean_that_is_not_true_or_false_is_refused(value):
    with pytest.raises(SettingsError) as info:
        reader("f").boolean({"x": value}, "keys", "x", default=True)
    assert str(info.value) == "f: [keys] x: must be true or false"


def test_integer_returns_values_up_to_and_including_the_bounds():
    for value in (1, 5, 10):
        assert reader().integer({"n": value}, "t", "n", 1, 10) == value


def test_integer_uses_the_default_only_when_the_key_is_missing():
    assert reader().integer({}, "t", "n", 1, 10, default=7) == 7
    assert reader().integer({}, "t", "n", 1, 10, default=0) == 0
    assert reader().integer({"n": 2}, "t", "n", 1, 10, default=7) == 2


def test_a_missing_integer_without_a_default_is_refused():
    with pytest.raises(SettingsError) as info:
        reader("f").integer({}, "t", "n", 1, 10)
    assert str(info.value) == "f: [t] n: is missing"
    with pytest.raises(SettingsError) as info:
        reader("f").integer({}, "", "n", 1, 10)
    assert str(info.value) == "f: n: is missing"


@pytest.mark.parametrize("value", [True, False, 1.0, "3", None, [3]])
def test_a_value_that_is_not_an_integer_is_refused(value):
    with pytest.raises(SettingsError) as info:
        reader("f").integer({"n": value}, "t", "n", 0, 10)
    assert str(info.value) == "f: [t] n: must be an integer"


@pytest.mark.parametrize("value", [0, 11, -5])
def test_an_integer_outside_the_range_is_refused_with_the_range(value):
    with pytest.raises(SettingsError) as info:
        reader("f").integer({"n": value}, "t", "n", 1, 10)
    assert str(info.value) == f"f: [t] n: must be from 1 to 10, not {value}"


def test_an_integer_with_a_single_allowed_value_names_it():
    assert reader().integer({"n": 1}, "t", "n", 1, 1) == 1
    with pytest.raises(SettingsError) as info:
        reader("f").integer({"n": 2}, "t", "n", 1, 1)
    assert str(info.value) == "f: [t] n: must be 1, not 2"


@pytest.mark.usefixtures("digit_limit")
def test_a_huge_integer_is_described_by_its_size():
    big = int(HUGE, 16)
    with pytest.raises(SettingsError) as info:
        reader("f").integer({"n": big}, "t", "n", 1, 10)
    assert (
        str(info.value)
        == "f: [t] n: must be from 1 to 10, not an integer with 20000 bits"
    )
    with pytest.raises(SettingsError) as info:
        reader("f").integer({"n": big}, "t", "n", 1, 1)
    assert str(info.value) == "f: [t] n: must be 1, not an integer with 20000 bits"


def keep(item: str) -> str:
    return item


def lowered(item: str) -> str:
    if not item:
        msg = "empty name"
        raise ValueError(msg)
    return item.lower()


def test_strings_returns_the_items_as_a_tuple_in_order():
    table = {"w": ["B", "a", "C"]}
    assert reader().strings(table, "t", "w", keep) == ("B", "a", "C")
    assert reader().strings({"w": []}, "t", "w", keep) == ()


def test_strings_returns_the_original_not_the_checked_form():
    assert reader().strings({"w": ["Ab", "cD"]}, "t", "w", lowered) == ("Ab", "cD")


def test_a_missing_list_is_refused_unless_optional():
    with pytest.raises(SettingsError) as info:
        reader("f").strings({}, "t", "w", keep)
    assert str(info.value) == "f: [t] w: is missing"
    assert reader().strings({}, "t", "w", keep, optional=True) == ()
    assert reader().strings({"w": ["a"]}, "t", "w", keep, optional=True) == ("a",)
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": 3}, "t", "w", keep, optional=True)
    assert str(info.value) == "f: [t] w: must be a list of strings"


@pytest.mark.parametrize("value", ["abc", 3, {"a": "b"}, ("a",), None])
def test_a_value_that_is_not_a_list_is_refused(value):
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": value}, "", "w", keep)
    assert str(info.value) == "f: w: must be a list of strings"


def test_an_item_that_is_not_a_string_is_named():
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": ["a", 3]}, "t", "w", keep)
    assert str(info.value) == "f: [t] w: must hold only strings, found 3"
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": [["x"]]}, "t", "w", keep)
    assert str(info.value) == "f: [t] w: must hold only strings, found ['x']"


@pytest.mark.usefixtures("digit_limit")
def test_a_huge_integer_item_is_described_by_its_size():
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": [int(HUGE, 16)]}, "t", "w", keep)
    assert str(info.value) == (
        "f: [t] w: must hold only strings, found an integer with 20000 bits"
    )


def test_a_check_error_becomes_a_settings_error_with_its_text():
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": ["a", ""]}, "t", "w", lowered)
    assert str(info.value) == "f: [t] w: empty name"
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_a_check_error_text_is_shown_escaped_and_capped():
    def check(_item: str) -> str:
        msg = "bad\x1b" + "m" * 100
        raise ValueError(msg)

    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": ["a"]}, "t", "w", check)
    assert str(info.value) == "f: [t] w: bad\\x1b" + "m" * 53 + "..."


def test_a_duplicate_is_found_after_the_check():
    with pytest.raises(SettingsError) as info:
        reader("f").strings({"w": ["Go", "stop", "GO"]}, "t", "w", lowered)
    assert str(info.value) == "f: [t] w: duplicate entry 'GO'"
    assert reader().strings({"w": ["Go", "stop"]}, "t", "w", lowered) == ("Go", "stop")


def test_a_check_error_in_a_later_item_is_found_after_good_items():
    seen: list[str] = []

    def check(item: str) -> str:
        seen.append(item)
        return lowered(item)

    with pytest.raises(SettingsError):
        reader("f").strings({"w": ["a", "", "never"]}, "t", "w", check)
    assert seen == ["a", ""]


# -- _value_text -----------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (3, "3"),
        (-7, "-7"),
        (True, "True"),
        (None, "None"),
        (1.5, "1.5"),
        ([1, "a"], "[1, 'a']"),
        ({"k": 1}, "{'k': 1}"),
        ("abc", "'abc'"),
        ("", "''"),
        ("a\x1b", "'a\\\\\\\\x1b'"),
    ],
)
def test_value_text_describes_a_value(value, text):
    assert _value_text(value) == text


def test_value_text_caps_a_long_value():
    assert _value_text("x" * 100) == "'" + "x" * 59 + "..."
    assert _value_text(list(range(100))) == repr(list(range(100)))[:60] + "..."


@pytest.mark.usefixtures("digit_limit")
def test_value_text_describes_a_huge_integer_by_its_bits():
    assert _value_text(int(HUGE, 16)) == "an integer with 20000 bits"
    assert _value_text(-int(HUGE, 16)) == "an integer with 20000 bits"
    assert _value_text(2**4000) == _capped(repr(2**4000))


@pytest.mark.usefixtures("digit_limit")
def test_value_text_names_the_type_of_a_container_it_cannot_print():
    assert _value_text([int(HUGE, 16)]) == "a value of type list"
    assert _value_text({"k": int(HUGE, 16)}) == "a value of type dict"


@pytest.mark.parametrize("kind", [list, dict])
def test_value_text_survives_deep_nesting(kind):
    value: object = kind()
    for _ in range(100_000):
        value = [value] if kind is list else {"k": value}
    assert _value_text(value) == f"a value of type {kind.__name__}"


# -- _shown and _capped -----------------------------------------


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("", ""),
        ("plain text", "plain text"),
        ("naive \u00e9 \u65e5 \U0001f600", "naive \u00e9 \u65e5 \U0001f600"),
        ("C:\\Users\\x\\u12\\Uabc", "C:\\Users\\x\\u12\\Uabc"),
        ("\\x1B \\xZZ \\x1", "\\x1B \\xZZ \\x1"),
        ("a\x1bb", "a\\x1bb"),
        ("a\nb", "a\\x0ab"),
        ("\x7f", "\\x7f"),
        ("\x85", "\\x85"),
        ("\xa0", "\\xa0"),
        ("\u202e", "\\u202e"),
        ("\ud800", "\\ud800"),
        ("\U000e0001", "\\U000e0001"),
        ("\x1b2e", "\\x1b2e"),
        ("\u202e1", "\\u202e1"),
        ("C:\\a\x1bb", "C:\\\\a\\x1bb"),
        ("\\", "\\"),
        ("\\\x1b", "\\\\\\x1b"),
        ("\\u202e", "\\\\u202e"),
        ("\\x1b", "\\\\x1b"),
        ("\\U0001f600", "\\\\U0001f600"),
        ("ok \\u202e \u00e9", "ok \\\\u202e \u00e9"),
    ],
)
def test_shown_escapes_what_must_not_reach_a_terminal(text, shown):
    assert _shown(text) == shown


def test_a_character_and_its_typed_escape_show_differently():
    texts = ["\u202e", "\\u202e", "\\\\u202e", "\x1b", "\\x1b"]
    assert len({_shown(text) for text in texts}) == len(texts)


def test_capped_keeps_up_to_60_characters():
    assert _capped("") == ""
    assert _capped("a" * 59) == "a" * 59
    assert _capped("a" * 60) == "a" * 60
    assert _capped("a" * 61) == "a" * 60 + "..."
    assert _capped("a" * 10_000) == "a" * 60 + "..."


# -- path helpers -----------------------------------------


@pytest.mark.parametrize(
    ("path", "base"),
    [
        ("rules.toml/", "rules.toml"),
        ("rules.toml//", "rules.toml"),
        ("rules.toml/.", "rules.toml"),
        ("rules.toml/./", "rules.toml"),
        ("rules.toml/./.", "rules.toml"),
        ("rules.toml/.//./", "rules.toml"),
        ("a/b/", "a/b"),
        ("/a/", "/a"),
        ("/", ""),
        ("//", ""),
        ("/.", ""),
        ("./", "."),
        ("rules.toml", None),
        ("", None),
        (".", None),
        ("..", None),
        ("a/..", None),
        ("a/.b", None),
        ("a.", None),
        ("a./b", None),
        ("a\\", None),
        ("a\\.", None),
    ],
)
def test_folder_form_base_on_posix(monkeypatch, path, base):
    monkeypatch.setattr(sys, "platform", "linux")
    assert _folder_form_base(path) == base


@pytest.mark.parametrize(
    ("path", "base"),
    [
        ("a\\", "a"),
        ("a\\\\", "a"),
        ("a\\.", "a"),
        ("a\\.\\", "a"),
        ("a/.\\", "a"),
        ("a\\./", "a"),
        ("C:\\Users\\me\\x.toml\\", "C:\\Users\\me\\x.toml"),
        ("a/", "a"),
        ("a\\..", None),
        ("a", None),
        ("a.\\b", None),
    ],
)
def test_folder_form_base_on_windows(monkeypatch, path, base):
    monkeypatch.setattr(sys, "platform", "win32")
    assert _folder_form_base(path) == base


def test_folder_form_base_handles_a_very_long_ending(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert _folder_form_base("a" + "/." * 100_000 + "/" * 100_000) == "a"


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        ("a", "a"),
        ("a/", "a"),
        ("a//", "a"),
        ("/a/b///", "/a/b"),
        ("a/b", "a/b"),
        ("/", "/"),
        ("//", "//"),
        ("///", "///"),
        ("", ""),
        ("a\\", "a\\"),
        ("a/ ", "a/ "),
        ("C:/", "C:"),
        ("C:\\x\\\\", "C:\\x\\\\"),
    ],
)
def test_trailing_separators_on_posix_rules(path, kept):
    assert _without_trailing_separators(path, windows=False) == kept


@pytest.mark.parametrize(
    ("path", "kept"),
    [
        ("a", "a"),
        ("a\\", "a"),
        ("a/", "a"),
        ("a\\/\\", "a"),
        ("C:\\", "C:\\"),
        ("C:/", "C:/"),
        ("C:\\\\", "C:\\"),
        ("C:", "C:"),
        ("C:a\\", "C:a"),
        ("C:\\a\\", "C:\\a"),
        ("C:/a/b//", "C:/a/b"),
        ("\\", "\\"),
        ("\\\\", "\\\\"),
        ("/\\", "/\\"),
        ("\\a\\", "\\a"),
        ("\\\\server\\share\\", "\\\\server\\share\\"),
        ("\\\\server\\share\\\\", "\\\\server\\share\\"),
        ("\\\\server\\share\\dir\\", "\\\\server\\share\\dir"),
        ("", ""),
    ],
)
def test_trailing_separators_on_windows_rules(path, kept):
    result = _without_trailing_separators(
        path, windows=True, splitdrive=ntpath.splitdrive
    )
    assert result == kept


def test_the_drive_comes_from_the_given_function_only_on_windows_rules():
    def drive_of_two(path: str) -> tuple[str, str]:
        return path[:2], path[2:]

    # "ab" is taken as the drive, so the root is "ab" plus one character.
    assert _without_trailing_separators(
        "ab//", windows=True, splitdrive=drive_of_two
    ) == ("ab/")

    def must_not_be_called(_path: str) -> tuple[str, str]:
        raise AssertionError("splitdrive was called")

    assert _without_trailing_separators(
        "ab//", windows=False, splitdrive=must_not_be_called
    ) == ("ab")
    assert _without_trailing_separators(
        "///", windows=True, splitdrive=must_not_be_called
    ) == ("///")


@pytest.mark.parametrize(("platform", "kept"), [("win32", "a"), ("linux", "a\\")])
def test_trailing_separators_default_to_the_platform(monkeypatch, platform, kept):
    monkeypatch.setattr(sys, "platform", platform)
    assert _without_trailing_separators("a\\") == kept
    assert _without_trailing_separators("a/") == "a"


def test_trailing_separators_handle_a_very_long_ending():
    assert _without_trailing_separators("a" + "/" * 200_000, windows=False) == "a"
    assert _without_trailing_separators(
        "a" + "\\/" * 100_000, windows=True, splitdrive=posixpath.splitdrive
    ) == ("a")


# -- merge_versioned -----------------------------------------


def merge(
    listed: list[str],
    removed: list[str],
    versioned: list[tuple[int, str]],
    file_version: int,
    current: int,
    identity: Callable[[str], str] = str.lower,
) -> tuple[str, ...]:
    return merge_versioned(listed, removed, versioned, file_version, identity, current)


def test_merge_returns_a_tuple_and_keeps_listed_items_in_order():
    result = merge(["b", "a", "c"], [], [], 1, 1)
    assert isinstance(result, tuple)
    assert result == ("b", "a", "c")
    assert merge([], [], [], 1, 1) == ()


def test_merge_adds_only_defaults_newer_than_the_file_up_to_the_current_version():
    versioned = [(1, "one"), (2, "two"), (3, "three"), (4, "four")]
    assert merge([], [], versioned, 2, 3) == ("three",)
    assert merge([], [], versioned, 0, 3) == ("one", "two", "three")
    assert merge([], [], versioned, 4, 4) == ()
    assert merge([], [], versioned, 1, 1) == ()
    assert merge([], [], versioned, 3, 2) == ()


def test_merge_puts_defaults_after_listed_items_in_the_order_given():
    assert merge(["z"], [], [(2, "b"), (2, "a")], 1, 2) == ("z", "b", "a")


def test_merge_keeps_the_first_of_items_with_the_same_identity():
    assert merge(["Go", "GO", "go"], [], [], 1, 1) == ("Go",)
    assert merge(["Go"], [], [(2, "GO")], 1, 2) == ("Go",)
    assert merge([], [], [(2, "x"), (3, "X")], 1, 3) == ("x",)


def test_merge_removes_by_identity_from_listed_and_default_items():
    assert merge(["a", "B", "c"], ["b"], [], 1, 1) == ("a", "c")
    assert merge(["a"], ["A"], [(2, "New")], 1, 2) == ("New",)
    assert merge(["a"], [], [(2, "New")], 1, 2) == ("a", "New")
    assert merge(["a"], ["NEW"], [(2, "New")], 1, 2) == ("a",)
    assert merge(["a"], ["unrelated"], [], 1, 1) == ("a",)


def test_merge_does_not_remove_what_the_file_already_lists_by_another_name():
    assert merge(["a", "b"], ["c"], [], 1, 1) == ("a", "b")


def test_merge_uses_the_given_identity_function():
    result = merge(["ab", "cd"], [], [(2, "xb")], 1, 2, identity=lambda s: s[-1])
    assert result == ("ab", "cd")
    result = merge(["ab"], ["xb"], [], 1, 1, identity=lambda s: s[-1])
    assert result == ()
