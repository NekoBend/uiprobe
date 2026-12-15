"""``AdbClient.push`` (the ``sync:`` service) and ``AdbClient.open_exec``."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest

from adbwire.adb import SYNC_CHUNK, AdbClient, ServerAddress
from adbwire.errors import AdbError, DeviceNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from .fake_adb_server import FakeAdbServer, Stream

SERIAL = "emulator-5554"
PATH = "/data/local/tmp/uiprobe-clip.jar"


@pytest.fixture
def server(fake_adb: FakeAdbServer) -> FakeAdbServer:
    fake_adb.add_device(SERIAL, transport_id=7)
    fake_adb.allow_sync(SERIAL)
    return fake_adb


def client_for(server: FakeAdbServer, timeout: float = 2) -> AdbClient:
    host, port = server.address.removeprefix("tcp:").rsplit(":", 1)
    return AdbClient(ServerAddress(host, int(port)), timeout=timeout)


# --- push ---


def test_push_sends_one_file_with_its_mode_and_time(server):
    client_for(server).push(SERIAL, PATH, b"abc", mtime=1234)
    assert server.requests == [f"host:transport:{SERIAL}", "sync:"]
    (push,) = server.pushes
    assert (push.serial, push.path, push.mode, push.data) == (
        SERIAL,
        PATH,
        0o100600,
        b"abc",
    )
    assert (push.mtime, push.chunks) == (1234, (3,))


def test_push_splits_data_into_chunks_of_at_most_the_sync_limit(server):
    data = bytes(range(256)) * (SYNC_CHUNK * 2 // 256 + 3)
    client_for(server).push(SERIAL, PATH, data)
    (push,) = server.pushes
    assert push.data == data
    assert push.chunks == (SYNC_CHUNK, SYNC_CHUNK, len(data) - 2 * SYNC_CHUNK)


def test_push_of_no_bytes_sends_an_empty_file(server):
    client_for(server).push(SERIAL, PATH, b"")
    assert [(p.data, p.chunks) for p in server.pushes] == [(b"", ())]


def test_push_by_transport_id(server):
    client_for(server).push(SERIAL, PATH, b"x", transport_id=7)
    assert server.requests[0] == "host:transport-id:7"


def test_push_keeps_the_mode_given(server):
    client_for(server).push(SERIAL, PATH, b"x", mode=0o100644)
    assert server.pushes[0].mode == 0o100644


def test_a_refused_file_is_an_adb_error_with_the_devices_message(server):
    server.fail_pushes("couldn't create file: Read-only file system")
    with pytest.raises(AdbError) as caught:
        client_for(server).push(SERIAL, PATH, b"x")
    assert caught.value.details["message"] == (
        "couldn't create file: Read-only file system"
    )
    assert caught.value.details["request"] == "sync:"


@pytest.mark.parametrize(("length", "kept"), [(4096, True), (4097, False)])
def test_the_message_of_a_refused_file_is_kept_up_to_4096_bytes(server, length, kept):
    server.fail_pushes("x" * length)
    with pytest.raises(AdbError) as caught:
        client_for(server).push(SERIAL, PATH, b"x")
    assert caught.value.details.get("message") == ("x" * length if kept else None)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "relative/x.jar",
        "/a,b",
        "/a\nb",
        "/a\0b",
        "/" + "x" * 1000,
        "/" + "\u3042" * 400,
    ],
)
def test_a_bad_path_is_refused_before_any_connection(server, path):
    with pytest.raises(ValueError, match="not a device file path"):
        client_for(server).push(SERIAL, path, b"x")
    assert server.requests == []


def test_push_to_a_missing_device_is_a_device_error(server):
    with pytest.raises(DeviceNotFoundError):
        client_for(server).push("other", PATH, b"x")
    assert server.pushes == []


def test_the_before_send_check_runs_after_the_transport_and_can_stop_it(server):
    seen = []

    def check() -> None:
        seen.append(list(server.requests))
        msg = "stop"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="stop"):
        client_for(server).push(SERIAL, PATH, b"x", _before_send=check)
    assert seen == [[f"host:transport:{SERIAL}"]]
    assert server.pushes == []


def test_sync_is_refused_in_strict_mode_unless_allowed(fake_adb):
    fake_adb.add_device(SERIAL)
    fake_adb.allow_only(["true"])
    with pytest.raises(AdbError, match="not allowed"):
        client_for(fake_adb).push(SERIAL, PATH, b"x")
    assert fake_adb.unexpected == [f"sync: (for {SERIAL})"]
    fake_adb.unexpected.clear()


# --- open_exec ---


def talker(log: list[object]) -> Callable[[Stream], None]:
    """A command that reads one line, answers ok, waits for a byte, then clears."""

    def handler(stream: Stream) -> None:
        log.append(("line", stream.read_line()))
        stream.send(b"ok\n")
        log.append(("byte", stream.wait_byte(2)))
        stream.send(b"cleared\r\n")

    return handler


def test_exec_stream_exchanges_input_and_output_while_the_command_runs(server):
    log: list[object] = []
    server.on_stream(SERIAL, "cat", talker(log))
    with client_for(server).open_exec(SERIAL, "cat") as stream:
        stream.send("日本語\n".encode())
        assert stream.read_line() == b"ok"
        assert log == [("line", "日本語".encode())]  # input arrived whole
        stream.send(b"x")
        assert stream.read_line() == b"cleared"  # the CR is dropped
        assert stream.read_line() is None  # the output ended
    assert log[1] == ("byte", True)
    assert server.requests == [f"host:transport:{SERIAL}", "exec:cat"]


def test_exec_stream_sees_the_end_of_input_when_it_is_closed(server):
    seen: list[object] = []

    def handler(stream: Stream) -> None:
        seen.append(stream.read_line())
        seen.append(stream.read_line())

    server.on_stream(SERIAL, "cat", handler)
    with client_for(server).open_exec(SERIAL, "cat") as stream:
        stream.send(b"one\n")
    deadline = threading.Event()
    for _ in range(100):
        if len(seen) == 2:
            break
        deadline.wait(0.02)
    assert seen == [b"one", None]


def test_a_silent_command_times_out_with_the_output_stage(server):
    release = threading.Event()
    server.on_stream(SERIAL, "cat", lambda _stream: release.wait(5))
    try:
        with (
            client_for(server).open_exec(SERIAL, "cat") as stream,
            pytest.raises(AdbError) as caught,
        ):
            stream.read_line(timeout=0.2)
        assert caught.value.details["reason"] == "timeout"
        assert caught.value.details["stage"] == "output"
    finally:
        release.set()


def test_a_last_line_without_a_line_feed_is_returned(server):
    server.on_stream(SERIAL, "cat", lambda stream: stream.send(b"tail"))
    with client_for(server).open_exec(SERIAL, "cat") as stream:
        assert stream.read_line() == b"tail"
        assert stream.read_line() is None


def test_a_line_over_the_limit_is_an_error(server):
    server.on_stream(SERIAL, "cat", lambda stream: stream.send(b"x" * 10000))
    with (
        client_for(server).open_exec(SERIAL, "cat") as stream,
        pytest.raises(AdbError, match="line over"),
    ):
        stream.read_line()


def test_open_exec_before_send_check_stops_the_request(server):
    server.on_stream(SERIAL, "cat", lambda _stream: None)

    def check() -> None:
        msg = "stop"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="stop"):
        client_for(server).open_exec(SERIAL, "cat", _before_send=check)
    assert server.requests == [f"host:transport:{SERIAL}"]


def test_an_unregistered_exec_command_is_not_a_stream(server):
    server.on_exec(SERIAL, "plain", b"hello\n")
    with client_for(server).open_exec(SERIAL, "plain") as stream:
        assert stream.read_line() == b"hello"


def test_a_sync_ok_with_a_length_is_refused(server):
    server.sync_ok_length = (5).to_bytes(4, "little")
    with pytest.raises(AdbError, match="length other than 0"):
        client_for(server).push(SERIAL, PATH, b"x")


def test_a_line_of_exactly_the_cap_is_read_and_one_byte_more_is_refused(server):
    from adbwire.adb import MAX_STREAM_LINE

    server.on_stream(
        SERIAL, "cat", lambda stream: stream.send(b"x" * MAX_STREAM_LINE + b"\nrest\n")
    )
    with client_for(server).open_exec(SERIAL, "cat") as stream:
        assert stream.read_line() == b"x" * MAX_STREAM_LINE
        assert stream.read_line() == b"rest"
    server.on_stream(
        SERIAL, "dog", lambda stream: stream.send(b"x" * (MAX_STREAM_LINE + 1) + b"\n")
    )
    with (
        client_for(server).open_exec(SERIAL, "dog") as stream,
        pytest.raises(AdbError, match="line over"),
    ):
        stream.read_line()


def test_a_long_line_that_arrives_whole_with_its_line_feed_is_refused(server):
    server.on_stream(SERIAL, "cat", lambda stream: stream.send(b"x" * 5000 + b"\n"))
    with (
        client_for(server).open_exec(SERIAL, "cat") as stream,
        pytest.raises(AdbError, match="line over"),
    ):
        stream.read_line()
