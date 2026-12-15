"""The settings file `uiprobe.toml`: how it is read, shared by `uidrive key`
and the crawl.

The file is read once from one descriptor and parsed as TOML here
(`read_toml`); each command then checks the parts it uses with `_Reader`:
`uidrive key` reads only the two version numbers and ``[keys]``
(`uidrive.keyrules.read_key_rules`), the crawl reads the whole file
(`uicrawl.settings.load_settings`). The versions of the file format and of
the defaults are here too, as both readers need them.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

SETTINGS_FILE: Final = "uiprobe.toml"
FORMAT_VERSION: Final = 1
# The defaults version of the lists the file receives; see the history in
# `uicrawl.settings`. To add a default in a later version, raise it here.
DEFAULTS_VERSION: Final = 16
MAX_SETTINGS_BYTES: Final = 1024 * 1024

_UTF8_BOM: Final = b"\xef\xbb\xbf"
_UTF16_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")


class SettingsError(ValueError):
    """The settings file cannot be read or holds an invalid value."""


def _separators() -> str:
    """The path separators of this platform: also a backslash on Windows."""
    return "/\\" if sys.platform == "win32" else "/"


def _folder_form_base(path: str) -> str | None:
    """Return `path` without a trailing separator or ``.`` part, if it has one.

    ``rules.toml/``, ``rules.toml/.`` and ``rules.toml/./`` are the folder
    form of ``rules.toml``; None means `path` has no such ending. On Windows a
    backslash counts as a separator too. The end is scanned by index, once.
    """
    separators = _separators()
    end = len(path)
    while end:
        if path[end - 1] in separators:
            end -= 1
        elif end >= 2 and path[end - 1] == "." and path[end - 2] in separators:
            end -= 2
        else:
            break
    return None if end == len(path) else path[:end]


def _without_trailing_separators(
    path: str,
    *,
    windows: bool | None = None,
    splitdrive: Callable[[str], tuple[str, str]] = os.path.splitdrive,
) -> str:
    """Return `path` without trailing separators, keeping a root (``/``, ``C:\\``).

    A path made only of separators is kept exactly as written: on POSIX
    ``//`` can be a root of its own, and on Windows it starts a UNC name.
    `windows` and `splitdrive` default to this platform's rules (tests pass
    Windows ones). The end is scanned by index, once.
    """
    if windows is None:
        windows = sys.platform == "win32"
    separators = "/\\" if windows else "/"
    if all(char in separators for char in path):
        return path
    drive = splitdrive(path)[0] if windows else ""
    keep = len(drive) + 1  # the drive and one separator: the root
    end = len(path)
    while end > keep and path[end - 1] in separators:
        end -= 1
    return path[:end]


# What `_shown` writes for an escape; typed out in a name, it is the lookalike.
_ESCAPE_LOOKALIKE: Final = re.compile(r"\\(?:x[0-9a-f]{2}|u[0-9a-f]{4}|U[0-9a-f]{8})")


def _shown(text: str) -> str:
    """Escape characters that must not reach a terminal raw.

    The escapes are Python's: ``\\xNN``, ``\\uNNNN`` or ``\\UNNNNNNNN``, so a
    code point never reads as a shorter escape followed by digits. Text that
    needs no escape and holds nothing that reads like one is shown as it is, so
    a Windows path stays readable. Otherwise every backslash is doubled as
    well: then a character and the same characters typed out as an escape
    (``\\u202e``) show differently, and two different texts never show alike.
    """
    if text.isprintable() and _ESCAPE_LOOKALIKE.search(text) is None:
        return text
    parts = []
    for char in text:
        point = ord(char)
        if char == "\\":
            parts.append("\\\\")
        elif char.isprintable():
            parts.append(char)
        elif point < 0x100:
            parts.append(f"\\x{point:02x}")
        elif point < 0x10000:
            parts.append(f"\\u{point:04x}")
        else:
            parts.append(f"\\U{point:08x}")
    return "".join(parts)


_SHOWN_LIMIT: Final = 60


def _value_text(value: object) -> str:
    """Describe a value from the file for a message; never raises, always short.

    TOML allows huge integers (hexadecimal, octal, binary), and Python refuses
    to turn one into decimal digits past its limit, so such an integer is
    described by its size instead.
    """
    try:
        text = repr(_shown(value)) if isinstance(value, str) else repr(value)
    except (ValueError, RecursionError):
        if isinstance(value, int):
            return f"an integer with {value.bit_length()} bits"
        return f"a value of type {type(value).__name__}"
    return _capped(_shown(text))


def _capped(text: str) -> str:
    if len(text) > _SHOWN_LIMIT:
        return text[:_SHOWN_LIMIT] + "..."
    return text


_PARSE_TAIL: Final = re.compile(r" \(at (?:line \d+, column \d+|end of document)\)\Z")


def _capped_parse_error(text: str) -> str:
    """Cap the parser's text but keep its "(at line L, column C)" tail."""
    tail = _PARSE_TAIL.search(text)
    if tail is None:
        return _capped(text)
    return _capped(text[: tail.start()]) + tail.group()


class _Reader:
    """Validates one parsed file; every problem names the key and the file."""

    def __init__(self, path: Path) -> None:
        self.shown = _shown(str(path))

    def fail(self, where: str, text: str) -> SettingsError:
        return SettingsError(f"{self.shown}: {_capped(_shown(where))}: {text}")

    def table(
        self,
        data: Mapping[str, object],
        name: str,
        allowed: frozenset[str],
        *,
        optional: bool = False,
    ) -> Mapping[str, object]:
        if name not in data and optional:
            return {}
        if name not in data:
            raise self.fail(f"[{name}]", "the table is missing")
        value = data[name]
        if not isinstance(value, dict):
            raise self.fail(f"[{name}]", "must be a table")
        for key in value:
            if key not in allowed:
                raise self.fail(f"[{name}] {key}", "unknown key")
        return value

    def boolean(
        self,
        table: Mapping[str, object],
        name: str,
        key: str,
        default: bool | None = None,  # noqa: FBT001 - the value of a missing key
    ) -> bool:
        value = table.get(key)
        if key not in table and default is not None:
            return default
        if key not in table:
            raise self.fail(self._where(name, key), "is missing")
        if not isinstance(value, bool):
            raise self.fail(self._where(name, key), "must be true or false")
        return value

    def integer(
        self,
        table: Mapping[str, object],
        name: str,
        key: str,
        low: int,
        high: int,
        default: int | None = None,
    ) -> int:
        value = table.get(key)
        where = self._where(name, key)
        if key not in table:
            if default is not None:
                return default
            raise self.fail(where, "is missing")
        if type(value) is not int:
            raise self.fail(where, "must be an integer")
        if low == high and value != low:
            raise self.fail(where, f"must be {low}, not {_value_text(value)}")
        if not low <= value <= high:
            raise self.fail(
                where, f"must be from {low} to {high}, not {_value_text(value)}"
            )
        return value

    def strings(
        self,
        table: Mapping[str, object],
        name: str,
        key: str,
        check: Callable[[str], str],
        *,
        optional: bool = False,
    ) -> tuple[str, ...]:
        """Return a list of valid, distinct strings (distinct after `check`)."""
        where = self._where(name, key)
        if key not in table and optional:
            return ()
        value = table.get(key)
        if key not in table:
            raise self.fail(where, "is missing")
        if not isinstance(value, list):
            raise self.fail(where, "must be a list of strings")
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise self.fail(
                    where, f"must hold only strings, found {_value_text(item)}"
                )
            try:
                identity = check(item)
            except ValueError as error:
                raise self.fail(where, _capped(_shown(str(error)))) from None
            if identity in seen:
                raise self.fail(where, f"duplicate entry {_value_text(item)}")
            seen.add(identity)
        return tuple(value)

    @staticmethod
    def _where(name: str, key: str) -> str:
        return f"[{name}] {key}" if name else key


# The flags of the one read-only open in `_read_bytes`. Only read-only names
# may appear here (the offline guard checks the definition by AST and the value
# at runtime). POSIX: O_NONBLOCK so that opening a FIFO or a device does not
# block (it has no effect on reading a regular file). Windows has no
# O_NONBLOCK. O_NOCTTY so that opening a terminal device cannot make it the
# controlling terminal. No O_NOFOLLOW: a settings file that is a symbolic link is fine,
# because the opened file is what gets validated.
_READ_FLAGS: int
if sys.platform == "win32":
    _READ_FLAGS = os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT
else:
    _READ_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY

_READ_CHUNK = 65536


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _close_quietly(fd: int) -> None:
    """Close `fd`; an error here must not hide a refusal in flight."""
    try:
        os.close(fd)
    except OSError:
        return  # nothing is lost by failing to close a read-only descriptor


def _read_bytes(
    path: str | os.PathLike[str], shown: str, limit: int | None = None
) -> bytes:
    """Read the file `path` (at most one byte more than `limit`, which is the
    current `MAX_SETTINGS_BYTES` unless the caller gives another; `uicrawl tree`
    reads its run folder files through here).

    The path is opened once, as given (a str is not normalised, so a trailing
    ``/.`` after a file fails as it does for any program); every check and
    every byte comes from that descriptor, never from the path again (the path
    is only stat-ed at the end to see that it still names the opened file).
    """

    def fail(text: str) -> SettingsError:
        return SettingsError(f"{shown}: {text}")

    try:
        fd = os.open(path, _READ_FLAGS)
    except FileNotFoundError:
        if os.path.lexists(path):
            raise fail("no such file: the link's target is missing") from None
        raise fail("no such file") from None
    except (OSError, ValueError) as error:
        # Windows cannot open a directory (PermissionError): name it as POSIX
        # does. Only the message is chosen here; no byte is read.
        try:
            kind = os.stat(path).st_mode  # noqa: PTH116 - the path as given
        except (OSError, ValueError):
            kind = stat.S_IFREG
        if not stat.S_ISREG(kind):
            raise fail("not a regular file") from None
        raise fail(f"cannot be read: {_shown(str(error))}") from None
    try:
        return _read_descriptor(fd, path, fail, limit)
    finally:
        _close_quietly(fd)


def _read_descriptor(
    fd: int,
    path: str | os.PathLike[str],
    fail: Callable[[str], SettingsError],
    cap: int | None = None,
) -> bytes:
    if cap is None:
        cap = MAX_SETTINGS_BYTES  # read now, so a reassignment still counts
    changed = "the file changed while it was read; try again"
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise fail("not a regular file")
        if before.st_size > cap:
            raise fail(f"larger than {cap} bytes")
        chunks: list[bytes] = []
        total = 0
        limit = cap + 1
        while total < limit:
            chunk = os.read(fd, min(_READ_CHUNK, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        after = os.fstat(fd)
    except SettingsError:
        raise  # a refusal above is already worded; do not wrap it again
    except (OSError, ValueError) as error:
        raise fail(f"cannot be read: {_shown(str(error))}") from None
    if total > cap:
        raise fail(f"larger than {cap} bytes")
    if total != before.st_size or _file_identity(after) != _file_identity(before):
        raise fail(changed)
    try:
        named = os.stat(path)  # noqa: PTH116 - the path as given, not Path()
    except FileNotFoundError:
        raise fail(changed) from None
    except (OSError, ValueError) as error:
        raise fail(f"cannot be read: {_shown(str(error))}") from None
    if (named.st_dev, named.st_ino) != (before.st_dev, before.st_ino):
        raise fail(changed)
    return b"".join(chunks)


def _decode(data: bytes, shown: str) -> str:
    if data.startswith(_UTF16_BOMS):
        msg = f"{shown}: the file is UTF-16; save it as UTF-8"
        raise SettingsError(msg)
    data = data.removeprefix(_UTF8_BOM)
    if b"\x00" in data:
        msg = f"{shown}: the file holds NUL; it looks like UTF-16, save it as UTF-8"
        raise SettingsError(msg)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        msg = f"{shown}: line {line} is not valid UTF-8; save the file as UTF-8"
        raise SettingsError(msg) from error


def read_toml(path: str | os.PathLike[str]) -> tuple[Path, _Reader, dict[str, object]]:
    """Read the settings file `path` and parse its TOML; check nothing more.

    The file must be a regular file of at most `MAX_SETTINGS_BYTES` bytes,
    strict UTF-8 (a UTF-8 BOM is accepted, UTF-16 is refused) and valid TOML
    (see `_read_bytes` for how it is opened). Returns the path as a `Path`, a
    `_Reader` that names the file in its messages, and the parsed tables.

    Raises:
        SettingsError: The file cannot be read or is not valid TOML; the
            message names the file.
    """
    # One string for the read and for `Settings.source`, so a PathLike that
    # answers differently each time cannot name two files.
    given = os.fspath(path)
    location = Path(given)
    reader = _Reader(location)
    # Open the path as given: Path() drops a trailing "/." (and "."
    # components), so "rules.toml/." would read rules.toml, which no other
    # program would. Messages about the read name the path as given.
    data = _read_bytes(given, _shown(given))
    text = _decode(data, reader.shown)
    try:
        parsed = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError, RecursionError) as error:
        detail = _capped_parse_error(_shown(str(error)))
        msg = f"{reader.shown}: the TOML could not be parsed: {detail}"
        raise SettingsError(msg) from None
    return location, reader, parsed


def merge_versioned(
    listed: Sequence[str],
    removed: Sequence[str],
    versioned: Sequence[tuple[int, str]],
    file_version: int,
    identity: Callable[[str], str],
    current: int,
) -> tuple[str, ...]:
    """Return listed items, plus defaults newer than the file, minus `removed`.

    A default of `versioned` is added when it came after `file_version` and
    not after `current`, the defaults version of the reader.
    """
    items: dict[str, str] = {}
    for item in listed:
        items.setdefault(identity(item), item)
    for version, item in versioned:
        if file_version < version <= current:
            items.setdefault(identity(item), item)
    gone = {identity(item) for item in removed}
    return tuple(item for key, item in items.items() if key not in gone)
