"""The connect diagnostic (tests/connect_diagnostic.py): what a timed-out
connect to a fake adb server reports, and that it reports nothing else."""

from __future__ import annotations

import re
import selectors
import socket
import sys
from types import SimpleNamespace

import pytest

from tests import conftest, connect_diagnostic, fake_adb_server
from tests.fake_adb_server import FakeAdbServer
from uiprobe import adb

# A report line: the fields, then thread names and frames as file base names.
_FIELD = re.compile(r"(\w+)=(\S+)")
_FRAME = re.compile(r"\s+[^/\\:]+:\d+ in [^/\\\s]+")
_THREAD = re.compile(r"\s+thread [^/\\:]+:")


def _section(*, failed: bool = True) -> str | None:
    """The "uiprobe error details" section the report hook adds."""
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
    assert title == "uiprobe error details"
    return text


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
    made: list[socket.socket] = []
    for _ in range(16):
        sock = socket.socket()
        made.append(sock)
        sock.settimeout(0.0)
        sock.connect_ex(address)
        with selectors.DefaultSelector() as selector:
            selector.register(sock, selectors.EVENT_WRITE)
            if not selector.select(0.2):
                return made  # this SYN was dropped: the queue is full
    for sock in made:
        sock.close()
    pytest.skip("the accept queue never filled")


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="a full accept queue drops the SYN on Linux (Windows refuses it)",
)
def test_a_connect_to_a_full_accept_queue_reports_the_state(monkeypatch) -> None:
    # A fake server whose accept loop stops after two requests, with a queue
    # of one.
    monkeypatch.setattr(fake_adb_server._Server, "request_queue_size", 0)
    with FakeAdbServer() as server:
        client = adb.AdbClient(adb.ServerAddress("127.0.0.1", server.port))
        assert client.server_version() == client.server_version()
        accept_loop = server._server
        assert accept_loop is not None
        accept_loop.shutdown()
        listener = server.listening_socket()
        made = _fill_accept_queue(listener)
        sock = socket.socket()
        try:
            with pytest.raises(TimeoutError):
                adb._connect_sliced(sock, ("127.0.0.1", server.port), 0.6)
        finally:
            sock.close()
            for other in made:
                other.close()
        text = _section()
        port = server.port
    assert text is not None
    fields = _check_only_allowed(text, port)
    assert list(fields) == list(connect_diagnostic.FIELDS)  # every field
    assert fields["socket_state"] == "SYN_SENT"
    assert float(fields["elapsed_s"]) >= 0.6
    assert fields["timeout_s"] == "0.600"
    assert int(fields["select_slices"]) >= 3  # slices of WAIT_SLICE: not paused
    assert fields["accept_thread_alive"] == "False"
    assert fields["listen_limit"] == "0"
    assert int(fields["listen_queue"]) >= 1
    assert int(fields["ListenOverflows_delta"]) >= 1
    assert int(fields["time_wait_sockets"]) >= 0
    assert int(fields["handler_threads"]) == 0  # both requests were answered
    assert float(fields["since_last_accept_s"]) >= 0.6
    assert float(fields["last_accept_gap_s"]) >= 0
    assert "thread MainThread:" in text
    assert "connect_diagnostic.py" in text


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
