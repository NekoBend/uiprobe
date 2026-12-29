# Copied from NekoBend/adbwire, tests/connect_diagnostic.py, commit 2e00ed0feb2fa780cbfa0f42660838d52d29ccff.
"""What the machine looked like when a connect to a fake adb server timed out.

CI has seen rare "cannot connect to the adb server: timed out" failures on a
loopback connect, which normally completes in well under a millisecond. This
module tells the possible causes apart when it happens again:

* the number of 0.25 s waits (`adbwire.adb.WAIT_SLICE`) the connect made: about
  one per slice of the timeout means the process kept running, one or two over
  the whole timeout means it was paused (left out when a test put in its own
  selector, whose waits are not counted);
* the TCP state of the pending socket (Linux ``TCP_INFO``): ``SYN_SENT`` with
  retransmits means the kernel dropped the SYN;
* the fake listener's accept queue and its limit, the kernel's listen-drop,
  PAWS and TIME-WAIT counters since the test's first connect, and the TIME-WAIT
  socket count (Linux ``/proc``);
* the fake server's accept loop: alive or not, the time since its last accept
  and the gap before it, and its live handler threads;
* where every thread stood.

Only numbers, TCP state names, and thread, file and function names that
match an allowlist (others become placeholders) are reported: CI logs are
public, so no address, port, path or environment value. Where ``TCP_INFO``
or ``/proc`` is missing (Windows, macOS) those items are left out. Nothing
here may change a test's result: every step is guarded. A connect that does
not time out costs two clock reads and a counter per wait; a test that
connects also reads ``/proc/net/netstat`` once.
"""

from __future__ import annotations

import os
import re
import selectors
import socket
import struct
import sys
import threading
import time
from typing import TYPE_CHECKING, Protocol

from adbwire import adb

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from types import FrameType

# The real clock, bound before any test can patch `time` (some tests replace
# time.perf_counter itself).
_perf_counter = time.perf_counter

# include/net/tcp_states.h
_TCP_STATES = {
    1: "ESTABLISHED",
    2: "SYN_SENT",
    3: "SYN_RECV",
    4: "FIN_WAIT1",
    5: "FIN_WAIT2",
    6: "TIME_WAIT",
    7: "CLOSE",
    8: "CLOSE_WAIT",
    9: "LAST_ACK",
    10: "LISTEN",
    11: "CLOSING",
    12: "NEW_SYN_RECV",
}
# struct tcp_info (include/uapi/linux/tcp.h): byte offsets of the fields read.
_STATE_AT, _RETRANSMITS_AT = 0, 2
_UNACKED_AT, _SACKED_AT, _TOTAL_RETRANS_AT = 24, 28, 100
_TCP_INFO_SIZE = 104

NETSTAT_COUNTERS = (
    "ListenOverflows",
    "ListenDrops",
    "PAWSEstab",  # LINUX_MIB_PAWSESTABREJECTED
    "TCPTimeWaitOverflow",
)
# Whether the /proc files below are there (Linux).
_PROC = sys.platform.startswith("linux")
_NETSTAT = "/proc/net/netstat"
_SOCKSTAT = "/proc/net/sockstat"
# The file functions, bound before any test can patch them (a test may patch
# pathlib, and its outcome would replace the timeout).
_os_open, _os_read, _os_close, _READ_ONLY = os.open, os.read, os.close, os.O_RDONLY
_basename = os.path.basename

# Every field a report line may carry, in order. The formatter writes these
# and nothing else (plus the thread lines).
FIELDS = (
    "elapsed_s",
    "timeout_s",
    "select_slices",
    "socket_state",
    "retransmits",
    "total_retrans",
    "listen_queue",
    "listen_limit",
    *(f"{name}_delta" for name in NETSTAT_COUNTERS),
    "time_wait_sockets",
    "accept_thread_alive",
    "since_last_accept_s",
    "last_accept_gap_s",
    "handler_threads",
)

type Value = int | float | str | bool | None


class _Local(threading.local):
    counting = False
    slices = 0


_local = _Local()
# What the current test has seen: the counters at its first connect, and one
# capture per timed-out connect.
_baseline: dict[str, int] | None = None
_captures: list[tuple[dict[str, Value], list[str]]] = []


class Listener(Protocol):
    """What a fake adb server tells about itself (`fake_adb_server`)."""

    def accept_state(self) -> Mapping[str, Value]: ...

    def listening_socket(self) -> socket.socket: ...


def _no_server(port: int) -> Listener | None:
    del port
    return None


# The running fake server on a loopback port (conftest sets it, so this module
# does not import the fixture).
find_server: Callable[[int], Listener | None] = _no_server


class _CountingSelector(selectors.DefaultSelector):
    """The default selector, counting its waits while a connect is timed."""

    def select(
        self, timeout: float | None = None
    ) -> list[tuple[selectors.SelectorKey, int]]:
        if _local.counting:
            _local.slices += 1
        return super().select(timeout)


_original_connect = adb._connect_sliced


def _timed_connect(
    sock: socket.socket,
    address: tuple[str, int] | tuple[str, int, int, int],
    timeout: float,
) -> None:
    """`adbwire.adb._connect_sliced`, noting the state when it times out."""
    global _baseline
    if _baseline is None:
        _baseline = _guarded(_netstat, {})
    # A test may have put its own selector in; its waits are not counted, and
    # no count is reported rather than a wrong 0.
    counted = selectors.DefaultSelector is _CountingSelector
    started = _perf_counter()
    _local.counting, _local.slices = True, 0
    try:
        _original_connect(sock, address, timeout)
    except TimeoutError:
        elapsed = _perf_counter() - started
        slices = _local.slices if counted else None
        _local.counting = False
        _guarded(lambda: _capture(sock, address, timeout, elapsed, slices), None)
        raise
    finally:
        _local.counting = False


def install() -> None:
    """Time every connect of the client from now on (once, at import)."""
    if adb._connect_sliced is not _timed_connect:
        adb._connect_sliced = _timed_connect  # ty: ignore[invalid-assignment]
        selectors.DefaultSelector = _CountingSelector  # ty: ignore[invalid-assignment]


def start_test() -> None:
    """Forget the previous test's baseline and captures."""
    global _baseline
    _baseline = None
    _captures.clear()


def report_lines() -> list[str]:
    """The lines for the failure report, once; empty without a capture."""
    lines: list[str] = []
    for fields, threads in _captures:
        lines.append("connect timed out: " + format_fields(fields))
        lines.extend(f"  {line}" for line in threads)
    _captures.clear()
    return lines


def format_fields(fields: dict[str, Value]) -> str:
    """``name=value`` for every known field present, in `FIELDS` order."""
    shown = []
    for name in FIELDS:
        if name not in fields:
            continue
        value = fields[name]
        if isinstance(value, float):
            value = f"{value:.3f}"
        shown.append(f"{name}={value}")
    return " ".join(shown)


def _guarded[T](step: Callable[[], T], default: T) -> T:
    try:
        return step()
    except Exception:  # noqa: BLE001 - a diagnostic never fails a test
        return default


def _capture(
    sock: socket.socket,
    address: tuple[str, int] | tuple[str, int, int, int],
    timeout: float,
    elapsed: float,
    slices: int | None,
) -> None:
    fields: dict[str, Value] = {"elapsed_s": elapsed, "timeout_s": float(timeout)}
    if slices is not None:
        fields["select_slices"] = slices
    fields.update(_guarded(lambda: _client_info(sock), {}))
    if address[0] == "127.0.0.1":
        fields.update(_guarded(lambda: _server_fields(address[1]), {}))
    now = _guarded(_netstat, {})
    before = _baseline or {}
    for name in NETSTAT_COUNTERS:
        if name in now and name in before:
            fields[f"{name}_delta"] = now[name] - before[name]
    time_wait = _guarded(_time_wait_count, None)
    if time_wait is not None:
        fields["time_wait_sockets"] = time_wait
    _captures.append((fields, _guarded(_thread_lines, [])))


def tcp_info(sock: socket.socket) -> dict[str, int] | None:
    """The raw fields read from Linux ``TCP_INFO``, or None where it is missing
    (its layout is Linux's own)."""
    option = getattr(socket, "TCP_INFO", None)
    if option is None or not sys.platform.startswith("linux"):
        return None
    raw = sock.getsockopt(socket.IPPROTO_TCP, option, _TCP_INFO_SIZE)
    if len(raw) < _SACKED_AT + 4:
        return None
    info = {
        "state": raw[_STATE_AT],
        "retransmits": raw[_RETRANSMITS_AT],
        "unacked": struct.unpack_from("I", raw, _UNACKED_AT)[0],
        "sacked": struct.unpack_from("I", raw, _SACKED_AT)[0],
    }
    if len(raw) >= _TOTAL_RETRANS_AT + 4:
        info["total_retrans"] = struct.unpack_from("I", raw, _TOTAL_RETRANS_AT)[0]
    return info


def listen_queue(sock: socket.socket) -> dict[str, Value]:
    """A listening socket's accept queue: its length and its limit (Linux)."""
    info = tcp_info(sock)
    if info is None:
        return {}
    # For a listener the kernel reports the queue in these two fields.
    return {"listen_queue": info["unacked"], "listen_limit": info["sacked"]}


def _client_info(sock: socket.socket) -> dict[str, Value]:
    # Only a real socket: a test's mock may fail the test on an option it does
    # not expect (pytest's outcomes are not an Exception), which would replace
    # the timeout the test sees.
    if type(sock) is not socket.socket:
        return {}
    info = tcp_info(sock)
    if info is None:
        return {}
    fields: dict[str, Value] = {
        "socket_state": _TCP_STATES.get(info["state"], str(info["state"])),
        "retransmits": info["retransmits"],
    }
    if "total_retrans" in info:
        fields["total_retrans"] = info["total_retrans"]
    return fields


def _server_fields(port: int) -> dict[str, Value]:
    server = find_server(port)
    if server is None:
        return {}
    fields: dict[str, Value] = dict(_guarded(server.accept_state, {}))
    fields.update(_guarded(lambda: listen_queue(server.listening_socket()), {}))
    return fields


def _read(path: str) -> str:
    """The text of a small /proc file, read with the functions bound above."""
    fd = _os_open(path, _READ_ONLY)
    try:
        chunks = []
        while chunk := _os_read(fd, 65536):
            chunks.append(chunk)
    finally:
        _os_close(fd)
    return b"".join(chunks).decode("ascii")


def _netstat() -> dict[str, int]:
    """The `NETSTAT_COUNTERS` from ``/proc/net/netstat`` (empty without it)."""
    if not _PROC:
        return {}
    lines = _read(_NETSTAT).splitlines()
    counters: dict[str, int] = {}
    for names, values in zip(lines[::2], lines[1::2], strict=False):
        for name, value in zip(names.split()[1:], values.split()[1:], strict=False):
            if name in NETSTAT_COUNTERS:
                counters[name] = int(value)
    return counters


def _time_wait_count() -> int | None:
    """The ``tw`` count of the TCP line of ``/proc/net/sockstat``."""
    if not _PROC:
        return None
    for line in _read(_SOCKSTAT).splitlines():
        words = line.split()
        if words[:1] == ["TCP:"] and "tw" in words:
            return int(words[words.index("tw") + 1])
    return None


# What a thread, file or function name may show in a public log: anything
# else (a path, a host, a port) is replaced by a placeholder.
_THREAD_NAME = re.compile(r"(MainThread|fake-adb|Thread)(?:-\d+)?(?: \(.*\))?")
_FILE_NAME = re.compile(r"[A-Za-z0-9_]+\.py")
_FUNCTION_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_<>]*|<[a-z]+>")


def thread_name(name: str, number: int) -> str:
    """`name` when allowed (``Thread-N`` shows as ``Thread``, without its
    number or parenthesised target), else `number`."""
    match = _THREAD_NAME.fullmatch(name)
    return match.group(1) if match else str(number)


def file_name(path: str) -> str:
    """The base name of `path` when allowed, else ``<file>``."""
    name = _basename(path)
    return name if _FILE_NAME.fullmatch(name) else "<file>"


def function_name(name: str) -> str:
    """`name` when allowed, else ``<func>``."""
    return name if _FUNCTION_NAME.fullmatch(name) else "<func>"


def _thread_lines() -> list[str]:
    """Every thread's stack, innermost frame last, with allowed names only."""
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    lines = []
    for number, (ident, frame) in enumerate(sys._current_frames().items()):
        lines.append(f"thread {thread_name(names.get(ident, ''), number)}:")
        lines.extend(f"  {entry}" for entry in _frames(frame))
    return lines


def _frames(frame: FrameType | None) -> Iterable[str]:
    stack = []
    while frame is not None:
        code = frame.f_code
        stack.append(
            f"{file_name(code.co_filename)}:{frame.f_lineno}"
            f" in {function_name(code.co_name)}"
        )
        frame = frame.f_back
    return reversed(stack)
