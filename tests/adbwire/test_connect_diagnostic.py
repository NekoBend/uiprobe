# Copied from NekoBend/adbwire, tests/test_connect_diagnostic.py, commit b29265aca871b58a40096a20645eb40c4e8bb90f.
"""The connect diagnostic (connect_diagnostic.py): what a timed-out
connect to a fake adb server reports, and that it reports nothing else."""

from __future__ import annotations

import contextlib
import errno
import gc
import os
import pathlib
import re
import selectors
import socket
import sys
import threading
import warnings
from types import SimpleNamespace
from typing import Any

import pytest

from adbwire import adb

from . import conftest, connect_diagnostic, fake_adb_server
from .fake_adb_server import FakeAdbServer
from .helpers import allow_port

# A report line: the fields, then thread names and frames as file base names.
_FIELD = re.compile(r"(\w+)=(\S+)")
_FRAME = re.compile(r"\s+[^/\\:]+:\d+ in [^/\\\s]+")
_THREAD = re.compile(r"\s+thread [^/\\:]+:")


def _section(*, failed: bool = True) -> str | None:
    """The "adbwire error details" section the report hook adds."""
    report = SimpleNamespace(failed=failed, sections=[])
    hook = conftest.pytest_runtest_makereport(
        call=SimpleNamespace(excinfo=None),  # ty: ignore[invalid-argument-type]
    )
    next(hook)
    with pytest.raises(StopIteration):
        hook.send(report)  # ty: ignore[invalid-argument-type]
    if not report.sections:
        return None
    title, text = report.sections[0]
    assert title == "adbwire error details"
    return text


def _fields(text: str) -> dict[str, str]:
    """The ``name=value`` fields of the report's first line."""
    return dict(_FIELD.findall(text.splitlines()[0]))


def _check_only_allowed(text: str, port: int) -> dict[str, str]:
    """Every line is the field line, a thread name or a frame; return the fields."""
    first, *rest = text.splitlines()
    assert first.startswith("connect timed out: ")
    fields = dict(_FIELD.findall(first))
    assert set(fields) <= set(connect_diagnostic.FIELDS)
    assert first == "connect timed out: " + " ".join(
        f"{k}={v}" for k, v in fields.items()
    )
    for line in rest:
        assert _THREAD.fullmatch(line) or _FRAME.fullmatch(line), line
    for absent in ("127.0.0.1", f":{port} ", f"={port}", "/", "\\"):
        assert absent not in text
    return fields


def _fill_accept_queue(listener: socket.socket) -> list[socket.socket]:
    """Connect until the kernel stops completing connects (a full accept queue)."""
    address = listener.getsockname()
    with contextlib.ExitStack() as probes:  # closes every probe on any error
        made: list[socket.socket] = []
        for _ in range(16):
            sock = probes.enter_context(socket.socket())
            made.append(sock)
            sock.settimeout(0.0)
            sock.connect_ex(address)
            with selectors.DefaultSelector() as selector:
                selector.register(sock, selectors.EVENT_WRITE)
                if not selector.select(0.2):
                    probes.pop_all()  # the caller closes them
                    return made  # this SYN was dropped: the queue is full
    pytest.skip("the accept queue never filled")


_LINUX_ONLY = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="a full accept queue drops the SYN on Linux (Windows refuses it)",
)


def _timeout_on_a_full_queue(monkeypatch, *, paused: bool) -> tuple[str, int]:
    """Time out a connect to a fake server whose accept loop stopped after two
    requests, with a full queue of one; return the report section and port.

    `paused`: the clock jumps past the deadline right after the connect
    starts, as when the process is paused before its first wait.
    """
    monkeypatch.setattr(fake_adb_server._Server, "request_queue_size", 0)
    with FakeAdbServer() as server, contextlib.ExitStack() as stack:
        client = adb.AdbClient(adb.ServerAddress("127.0.0.1", server.port))
        assert client.server_version() == client.server_version()
        accept_loop = server._server
        assert accept_loop is not None
        accept_loop.shutdown()
        for probe in _fill_accept_queue(server.listening_socket()):
            stack.enter_context(probe)
        sock = stack.enter_context(socket.socket())
        with monkeypatch.context() as clock:
            if paused:
                reads = iter([0.0])
                clock.setattr(adb.time, "perf_counter", lambda: next(reads, 100.0))
            with pytest.raises(TimeoutError):
                adb._connect_sliced(sock, ("127.0.0.1", server.port), 0.6)
        text = _section()
        assert text is not None
        return text, server.port


def _check_full_queue(text: str, port: int) -> dict[str, str]:
    """What a timeout on a full queue reports, paused or not."""
    fields = _check_only_allowed(text, port)
    assert list(fields) == list(connect_diagnostic.FIELDS)  # every field
    assert fields["socket_state"] == "SYN_SENT"
    assert fields["timeout_s"] == "0.600"
    # One wait or more: a pause before the first wait leaves only the last
    # look of the connect.
    assert int(fields["select_slices"]) >= 1
    assert fields["accept_thread_alive"] == "False"
    assert fields["listen_limit"] == "0"
    assert int(fields["listen_queue"]) >= 1
    assert int(fields["ListenOverflows_delta"]) >= 1
    assert int(fields["time_wait_sockets"]) >= 0
    assert int(fields["handler_threads"]) == 0  # both requests were answered
    assert float(fields["last_accept_gap_s"]) >= 0
    assert "thread MainThread:" in text
    assert "connect_diagnostic.py" in text
    return fields


@_LINUX_ONLY
def test_a_connect_to_a_full_accept_queue_reports_the_state(monkeypatch) -> None:
    fields = _check_full_queue(*_timeout_on_a_full_queue(monkeypatch, paused=False))
    assert float(fields["elapsed_s"]) >= 0.6
    assert float(fields["since_last_accept_s"]) >= 0.6


@_LINUX_ONLY
def test_a_pause_past_the_deadline_reports_one_wait(monkeypatch) -> None:
    fields = _check_full_queue(*_timeout_on_a_full_queue(monkeypatch, paused=True))
    assert fields["select_slices"] == "1"  # the last look only: a pause


def test_a_selector_error_while_filling_closes_every_probe(monkeypatch) -> None:
    class Failing(selectors.SelectSelector):
        def register(self, fileobj, events, data=None) -> selectors.SelectorKey:
            del fileobj, events, data
            raise OSError("no")

    with socket.create_server(("127.0.0.1", 0)) as listener:
        allow_port(listener.getsockname()[1])
        monkeypatch.setattr(selectors, "DefaultSelector", Failing)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with pytest.raises(OSError, match="no"):
                _fill_accept_queue(listener)
            gc.collect()
    assert [w for w in caught if issubclass(w.category, ResourceWarning)] == []


def test_the_report_names_only_the_known_fields() -> None:
    fields: dict[str, connect_diagnostic.Value] = dict.fromkeys(
        connect_diagnostic.FIELDS, 1
    )
    fields |= {"elapsed_s": 10.00049, "socket_state": "SYN_SENT", "address": "x"}
    line = connect_diagnostic.format_fields(fields)
    names = [name for name, _ in _FIELD.findall(line)]
    assert names == list(connect_diagnostic.FIELDS)
    assert "elapsed_s=10.000" in line
    assert "socket_state=SYN_SENT" in line
    assert "address" not in line


def test_a_connect_that_does_not_time_out_reports_nothing(fake_adb) -> None:
    client = adb.AdbClient(adb.ServerAddress("127.0.0.1", fake_adb.port))
    assert client.devices() == []
    assert _section() is None


def test_a_timeout_whose_state_cannot_be_read_still_times_out(monkeypatch) -> None:
    def broken(*_args: object) -> None:
        raise OSError("no")

    def slow_connect(sock, address, timeout) -> None:
        del sock, address, timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(connect_diagnostic, "_original_connect", slow_connect)
    monkeypatch.setattr(connect_diagnostic, "tcp_info", broken)
    monkeypatch.setattr(connect_diagnostic, "_netstat", broken)
    monkeypatch.setattr(connect_diagnostic, "_time_wait_count", broken)
    monkeypatch.setattr(connect_diagnostic, "_thread_lines", broken)
    with socket.socket() as sock, pytest.raises(TimeoutError):
        adb._connect_sliced(sock, ("127.0.0.1", 1), 0.1)
    text = _section()
    assert text is not None
    assert text.startswith("connect timed out: elapsed_s=")
    assert "socket_state" not in text


def test_thread_file_and_function_names_outside_the_allowlist_are_hidden() -> None:
    # A thread named like a runner path with a port, running a function whose
    # file and name hold a host and a port.
    namespace: dict[str, object] = {}
    # It tells when it is inside, so the snapshot cannot come before.
    source = "def wait(entered, release):\n    entered.set()\n    release.wait(10)\n"
    exec(compile(source, "C:\\runner\\host:8080.py", "exec"), namespace)  # noqa: S102 - a frame with that file name
    wait: Any = namespace["wait"]
    wait.__code__ = wait.__code__.replace(co_name="wait@host:8081")
    entered, release = threading.Event(), threading.Event()
    thread = threading.Thread(
        target=wait, args=(entered, release), name="/home/runner/work/uiprobe:45969"
    )
    thread.start()
    try:
        assert entered.wait(10)
        text = "\n".join(connect_diagnostic._thread_lines())
    finally:
        release.set()
        thread.join()
    for leaked in ("host:", "@host", "8080", "8081", "45969", "/", "\\"):
        assert leaked not in text
    assert "thread MainThread:" in text
    assert re.search(r"^\s+<file>:\d+ in <func>$", text, re.MULTILINE)
    assert re.search(r"^thread \d+:$", text, re.MULTILINE)


class _Outcome(BaseException):
    """What `pytest.fail` raises: not an `Exception`."""


def test_a_mocked_socket_is_never_asked_for_its_state(monkeypatch) -> None:
    # A socket mock that fails the test on any option it does not expect must
    # not be touched, so the timeout stays the one the test sees.
    asked: list[object] = []

    class Mock:
        def getsockopt(self, *args: object) -> bytes:
            asked.append(args)
            raise _Outcome

    def times_out(sock, address, timeout) -> None:
        del sock, address, timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(connect_diagnostic, "_original_connect", times_out)
    with pytest.raises(TimeoutError):
        adb._connect_sliced(Mock(), ("127.0.0.1", 1), 0.1)  # ty: ignore[invalid-argument-type]
    assert asked == []
    text = _section()
    assert text is not None
    assert "socket_state" not in text


def _three_waits_then_timeout(sock, address, timeout) -> None:
    """A connect that waits three times on the default selector, then times out.

    It waits on a listening socket nothing connects to: Winsock refuses a
    select with no socket in it, and a socket pair is made with a loopback
    connect on Windows, which the network guard refuses.
    """
    del sock, address, timeout
    quiet = socket.create_server(("127.0.0.1", 0))
    with quiet, selectors.DefaultSelector() as selector:
        selector.register(quiet, selectors.EVENT_READ)
        for _ in range(3):
            selector.select(0)
    raise TimeoutError("timed out")


def test_the_waiting_connect_never_waits_on_an_empty_selector(monkeypatch) -> None:
    # Winsock refuses a select with no socket in it (WSAEINVAL): the
    # stand-in connect must wait on a socket, or the timeout never comes.
    class Winsock(connect_diagnostic._CountingSelector):
        def select(self, timeout=None) -> list[tuple[selectors.SelectorKey, int]]:
            if not self.get_map():
                raise OSError(errno.EINVAL, "no socket to wait on")
            return super().select(timeout)

    monkeypatch.setattr(selectors, "DefaultSelector", Winsock)
    with socket.socket() as sock, pytest.raises(TimeoutError):
        _three_waits_then_timeout(sock, ("127.0.0.1", 1), 0.1)


def test_the_waits_are_counted_on_the_default_selector(monkeypatch) -> None:
    monkeypatch.setattr(
        connect_diagnostic, "_original_connect", _three_waits_then_timeout
    )
    with socket.socket() as sock, pytest.raises(TimeoutError):
        adb._connect_sliced(sock, ("127.0.0.1", 1), 0.1)
    text = _section()
    assert text is not None
    assert _fields(text)["select_slices"] == "3"


def test_the_waits_are_counted_without_tcp_info_or_proc(monkeypatch) -> None:
    # As on Windows and macOS: the wait count is the last field of the line.
    monkeypatch.setattr(connect_diagnostic, "tcp_info", lambda _sock: None)
    monkeypatch.setattr(connect_diagnostic, "_netstat", dict)
    monkeypatch.setattr(connect_diagnostic, "_time_wait_count", lambda: None)
    monkeypatch.setattr(
        connect_diagnostic, "_original_connect", _three_waits_then_timeout
    )
    with socket.socket() as sock, pytest.raises(TimeoutError):
        adb._connect_sliced(sock, ("127.0.0.1", 1), 0.1)
    text = _section()
    assert text is not None
    assert _fields(text)["select_slices"] == "3"


def test_waits_on_a_selector_a_test_put_in_are_not_reported(monkeypatch) -> None:
    # A test's own selector factory is not counted: no count beats a wrong 0.
    plain = selectors.SelectSelector
    monkeypatch.setattr(selectors, "DefaultSelector", plain)
    monkeypatch.setattr(
        connect_diagnostic, "_original_connect", _three_waits_then_timeout
    )
    with socket.socket() as sock, pytest.raises(TimeoutError):
        adb._connect_sliced(sock, ("127.0.0.1", 1), 0.1)
    text = _section()
    assert text is not None
    assert "select_slices" not in text


# What the fake /proc files hold in the test below.
_PROC_FILES = {
    "/proc/net/netstat": (
        b"TcpExt: ListenOverflows ListenDrops PAWSEstab TCPTimeWaitOverflow\n"
        b"TcpExt: 1 2 3 4\n"
    ),
    "/proc/net/sockstat": b"TCP: inuse 1 orphan 0 tw 7 alloc 1 mem 0\n",
}


def test_a_test_patch_of_pathlib_is_never_hit(monkeypatch) -> None:
    # A test that fails on any file read through pathlib must not see the
    # diagnostic's reads of /proc: its outcome would replace the timeout. The
    # /proc files are fakes served through the bound reader, so the result
    # is the same on every machine and platform.
    def fail(*_args: object, **_kwargs: object) -> str:
        raise _Outcome

    opened: list[str] = []
    pending: dict[int, bytes] = {}

    def fake_open(path: str, flags: int) -> int:
        assert flags == os.O_RDONLY
        opened.append(path)
        pending[len(opened)] = _PROC_FILES[path]
        return len(opened)

    def fake_read(fd: int, size: int) -> bytes:
        data, pending[fd] = pending[fd][:size], pending[fd][size:]
        return data

    monkeypatch.setattr(connect_diagnostic, "_PROC", True)
    monkeypatch.setattr(connect_diagnostic, "_os_open", fake_open)
    monkeypatch.setattr(connect_diagnostic, "_os_read", fake_read)
    monkeypatch.setattr(connect_diagnostic, "_os_close", pending.pop)
    monkeypatch.setattr(
        connect_diagnostic, "_original_connect", _three_waits_then_timeout
    )
    monkeypatch.setattr(pathlib.Path, "read_text", fail)
    monkeypatch.setattr(pathlib.Path, "read_bytes", fail)
    monkeypatch.setattr(pathlib.Path, "open", fail)
    with socket.socket() as sock, pytest.raises(TimeoutError):
        adb._connect_sliced(sock, ("127.0.0.1", 1), 0.1)
    text = _section()
    assert text is not None
    fields = _fields(text)
    # The counters at the first connect and at the timeout, then the tw count.
    assert opened == ["/proc/net/netstat"] * 2 + ["/proc/net/sockstat"]
    assert pending == {}  # every descriptor closed
    assert fields["ListenDrops_delta"] == "0"
    assert fields["time_wait_sockets"] == "7"


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("MainThread", "MainThread"),
        ("fake-adb", "fake-adb"),
        ("Thread-123", "Thread"),
        ("Thread-123 (serve)", "Thread"),
        ("Thread-123 (host:8080)", "Thread"),
        ("/home/runner:45969", "7"),
    ],
)
def test_a_thread_shows_by_an_allowed_name_or_its_number(name, shown) -> None:
    assert connect_diagnostic.thread_name(name, 7) == shown
