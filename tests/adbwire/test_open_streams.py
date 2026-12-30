# Copied from NekoBend/adbwire, tests/test_open_streams.py, commit 13afa2ff69147a1beade9d7d19a9d1162163a61c.
"""What the fake adb server does with ``exec:`` streams that a test leaves open.

The handler of such a stream waits for input that never comes. On Windows the
end of the test could then wait for minutes without a word.
"""

from __future__ import annotations

import contextlib
import itertools
import socket
import threading
import time
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any, cast

import pytest

from adbwire.adb import AdbClient, ServerAddress

from . import fake_adb_server
from .fake_adb_server import FakeAdbServer, Stall, frame

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from .fake_adb_server import Stream


LEFT_OPEN = "a stream was left open (the test has to close it): exec:cat on d1"


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fake_adb_server, "_STREAM_GRACE", 0.1)
    monkeypatch.setattr(fake_adb_server, "_JOIN_LIMIT", 5.0)


@pytest.fixture
def server() -> Iterator[FakeAdbServer]:
    """A running server; the test stops it."""
    fake = FakeAdbServer()
    fake.start()
    fake.add_device("d1")
    try:
        yield fake
    finally:
        problems_of_stop(fake)  # also with a limit, when a test has failed


def client_for(server: FakeAdbServer) -> AdbClient:
    return AdbClient(ServerAddress("127.0.0.1", server.port), timeout=5)


def within_limit[T](work: Callable[[], T]) -> T:
    """The result of `work`; the test fails when it does not come back."""
    done: Future[T] = Future()

    def run() -> None:
        try:
            done.set_result(work())
        except BaseException as error:  # noqa: BLE001 (raised by `result`)
            done.set_exception(error)

    # A daemon: one that hangs does not hold the end of the suite either.
    threading.Thread(target=run, daemon=True).start()
    return done.result(20)


def problems_of_stop(server: FakeAdbServer) -> list[str]:
    return within_limit(server._stop_and_report)


def no_shutdown(server: FakeAdbServer) -> None:
    """Let the shutdown of the handlers' connections do nothing."""

    class Deaf:
        def shutdown(self, how: int) -> None: ...

    running = server._server
    assert running is not None
    end = time.monotonic() + 20
    while not running.workers:  # the client may be ahead of the accept loop
        assert time.monotonic() < end, "no connection arrived"
        time.sleep(0.001)
    running.workers[:] = [
        (thread, cast("Any", Deaf())) for thread, _ in running.workers
    ]


def echo(stream: Stream) -> None:
    while (line := stream.read_line()) is not None:
        stream.send(line + b"\n")


def waits_for(event: threading.Event) -> Callable[[Stream], None]:
    """A handler that reads nothing and ends when `event` is set."""

    def handler(_stream: Stream) -> None:
        event.wait(20)

    return handler


def wait_long(stream: Stream) -> None:
    stream.wait_byte(1000)


@pytest.mark.parametrize("handler", [echo, wait_long])
def test_stop_names_the_streams_that_a_test_left_open(
    server: FakeAdbServer, handler: Callable[[Stream], None]
) -> None:
    server.on_stream("d1", "cat", handler)
    client = client_for(server)
    with contextlib.ExitStack() as left:
        left.callback(client.open_exec("d1", "cat").close)
        left.callback(client.open_exec("d1", "cat").close)
        assert problems_of_stop(server) == [LEFT_OPEN, LEFT_OPEN]
        assert server._server is None  # stopped all the same
        assert server.handler_errors == []


@pytest.mark.parametrize("handler", [echo, wait_long])
def test_a_handler_ends_also_when_a_shutdown_does_not_wake_it(
    server: FakeAdbServer, handler: Callable[[Stream], None]
) -> None:
    server.on_stream("d1", "cat", handler)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")):
        no_shutdown(server)
        assert problems_of_stop(server) == [LEFT_OPEN]


def test_a_client_that_never_asks_does_not_hold_the_stop(server: FakeAdbServer) -> None:
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
        sock.sendall(b"00")  # half of a header
        no_shutdown(server)
        assert problems_of_stop(server) == []


def test_a_handler_that_does_not_end_is_named(
    server: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fake_adb_server, "_JOIN_LIMIT", 0.1)
    released = threading.Event()
    server.on_stream("d1", "cat", waits_for(released))
    try:
        client_for(server).open_exec("d1", "cat").close()
        assert problems_of_stop(server) == ["a handler did not end: exec:cat on d1"]
    finally:
        released.set()


def test_a_stream_whose_handler_is_late_is_not_called_open(
    server: FakeAdbServer,
) -> None:
    # The client has closed it; the handler goes on until the server stops.
    server.on_stream("d1", "cat", waits_for(server._stop))
    client_for(server).open_exec("d1", "cat").close()
    assert problems_of_stop(server) == []


def test_input_that_was_not_read_does_not_hide_the_close(
    server: FakeAdbServer,
) -> None:
    def late(stream: Stream) -> None:
        server._stop.wait(20)
        while stream.read_line() is not None:
            pass

    server.on_stream("d1", "cat", late)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")) as stream:
        stream.send(b"one\ntwo\n")
    assert problems_of_stop(server) == []


def test_a_stream_that_the_device_aborted_is_not_called_open(
    server: FakeAdbServer,
) -> None:
    opened, aborted = threading.Event(), threading.Event()
    failed: list[str] = []

    def abort(stream: Stream) -> None:
        opened.wait(20)
        stream.abort()
        aborted.set()
        try:
            stream.read_line()
        except OSError:
            failed.append("closed")

    server.on_stream("d1", "cat", abort)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")):
        opened.set()
        assert aborted.wait(20)
        assert problems_of_stop(server) == []
    assert failed == ["closed"]
    assert server.handler_errors == []


def test_reads_leave_the_timeout_of_the_socket_alone(server: FakeAdbServer) -> None:
    seen: list[object] = []

    def handler(stream: Stream) -> None:
        stream._sock.settimeout(0.2)
        during = threading.Timer(0.1, lambda: seen.append(stream._sock.gettimeout()))
        during.start()
        try:
            stream.read_line()
        except TimeoutError:
            seen.append("timeout")
        during.join()

    server.on_stream("d1", "cat", handler)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")) as stream:
        assert stream.read_line(timeout=5) is None  # the handler has ended
    assert sorted(seen, key=str) == [0.2, "timeout"]


@pytest.mark.parametrize(
    ("timeout", "given_up", "expected"),
    [(0.02, 0.01, None), (0.01, 0.02, TimeoutError)],
)
def test_the_earlier_of_two_ends_counts_also_when_both_have_passed(
    server: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    timeout: float,
    given_up: float,
    expected: type[Exception] | None,
) -> None:
    main = threading.current_thread()
    real = fake_adb_server._perf_counter
    looks = itertools.chain([0.0], itertools.repeat(1000.0))

    def clock() -> float:
        """Far too late from the second look on, for this test alone."""
        return next(looks) if threading.current_thread() is main else real()

    with (
        socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock,
        monkeypatch.context() as patch,
    ):
        patch.setattr(fake_adb_server, "_perf_counter", clock)
        ends = contextlib.nullcontext() if expected is None else pytest.raises(expected)
        with ends:
            assert fake_adb_server._receive(sock, 1, lambda: given_up, timeout) is None


def test_a_stop_that_comes_during_the_last_look_is_not_missed(
    server: FakeAdbServer,
) -> None:
    ends = itertools.chain([float("inf")], itertools.repeat(0.0))
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
        # The first look finds the read's own end; the stop was earlier.
        assert fake_adb_server._receive(sock, 1, lambda: next(ends), 0) is None


def test_the_shutdown_of_the_stop_is_not_taken_for_a_close(
    server: FakeAdbServer,
) -> None:
    released = threading.Event()

    def late(stream: Stream) -> None:
        released.wait(20)
        stream.read_line()

    server.on_stream("d1", "cat", late)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")) as stream:

        def release() -> None:
            stream.read_line(timeout=10)  # the end that the shutdown makes
            released.set()

        waiting = threading.Thread(target=release, daemon=True)
        waiting.start()
        assert problems_of_stop(server) == [LEFT_OPEN]
        waiting.join(20)


def test_a_server_on_a_refused_port_leaves_nothing_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ports: list[int] = []
    started: list[threading.Thread] = []

    def refuse(port: int) -> None:
        ports.append(port)
        raise ValueError("refused")

    fake = FakeAdbServer()
    with monkeypatch.context() as patch:
        patch.setattr(fake_adb_server, "allow_port", refuse)
        patch.setattr(threading.Thread, "start", lambda thread: started.append(thread))
        with pytest.raises(ValueError, match="refused"):
            fake.start()
    assert fake._server is None
    assert started == []
    with FakeAdbServer(port=ports[0]):  # the port is free again
        pass


def test_a_server_that_starts_again_has_its_new_state_before_it_serves(
    server: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert problems_of_stop(server) == []
    seen: list[bool] = []
    start = threading.Thread.start

    def look(thread: threading.Thread) -> None:
        if thread.name == "fake-adb":
            seen.append(server._stop.is_set())
        start(thread)

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", look)
        server.start()
    assert seen == [False]
    assert problems_of_stop(server) == []


def test_a_server_that_runs_does_not_start_again(server: FakeAdbServer) -> None:
    running = server._server
    with pytest.raises(RuntimeError, match="already running"):
        server.start()
    assert server._server is running


def test_a_handler_keeps_the_stop_of_its_own_run(
    server: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    own, later = server._stop, threading.Event()
    entered, replaced, waits = (threading.Event() for _ in range(3))
    wait = own.wait

    def noted(timeout: float | None = None) -> bool:
        waits.set()
        return wait(timeout)

    def stall(_command: str) -> Stall:
        entered.set()
        replaced.wait()  # set in any case, see `finally`
        return Stall()

    monkeypatch.setattr(own, "wait", noted)
    server.on_shell("d1", "wait", stall)
    with (
        socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock,
        sock.makefile("rb") as answers,
    ):
        try:
            sock.sendall(frame(b"host:transport:d1"))
            assert answers.read(4) == b"OKAY"
            sock.sendall(frame(b"shell:wait"))
            assert entered.wait(20)
            server._stop = later  # what a start after it would publish
            replaced.set()
            assert waits.wait(5), "the handler waits for another stop"
            assert problems_of_stop(server) == []
        finally:
            replaced.set()
            later.set()  # lets a handler go that waits for the wrong one


def test_a_server_whose_thread_cannot_start_leaves_nothing_to_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    fake = FakeAdbServer()
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(RuntimeError, match="new thread"):
            fake.start()
    assert problems_of_stop(fake) == []


def test_a_server_can_start_again_after_a_stream_was_left_open(
    server: FakeAdbServer,
) -> None:
    server.on_stream("d1", "cat", echo)
    with contextlib.closing(client_for(server).open_exec("d1", "cat")):
        assert problems_of_stop(server) == [LEFT_OPEN]
    stopped = server._stop
    server.start()
    assert server._stop is not stopped
    assert not server._stop.is_set()
    with contextlib.closing(client_for(server).open_exec("d1", "cat")) as stream:
        stream.send(b"hello\n")
        assert stream.read_line(timeout=5) == b"hello"
    assert problems_of_stop(server) == []


def leave_open(left: contextlib.ExitStack, error: Exception | None) -> None:
    """A test that leaves a stream open and then raises `error`, if any."""
    with FakeAdbServer() as server:
        server.add_device("d1")
        server.on_stream("d1", "cat", echo)
        left.callback(client_for(server).open_exec("d1", "cat").close)
        if error is not None:
            raise error


def test_an_open_stream_is_a_note_on_the_error_of_the_test() -> None:
    error = ZeroDivisionError()
    with contextlib.ExitStack() as left:
        with pytest.raises(ZeroDivisionError) as caught:
            within_limit(lambda: leave_open(left, error))
        assert caught.value is error
        assert "exec:cat on d1" in error.__notes__[0]


def test_an_open_stream_fails_a_test_that_has_no_error() -> None:
    with (
        contextlib.ExitStack() as left,
        pytest.raises(AssertionError, match="exec:cat on d1"),
    ):
        within_limit(lambda: leave_open(left, None))
