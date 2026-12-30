# Copied from NekoBend/adbwire, tests/fake_adb_server.py, commit 13afa2ff69147a1beade9d7d19a9d1162163a61c.
"""A scripted adb server for tests.

It speaks the part of the adb server protocol that adbwire uses, on a loopback
port, and records every request it receives. Behaviour is scripted from
Python: the device list, the output of shell and exec commands, requests that
fail, and connections that break in the middle of a response. It also serves
the ``sync:`` service (files sent with SEND are kept in `pushes`) and an
``exec:`` command that talks while it runs (`on_stream`).
"""

from __future__ import annotations

import contextlib
import re
import selectors
import socket
import socketserver
import struct
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self, cast

from .helpers import allow_port

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

type Reply = bytes | Fail | Stall | Trickle | Reset
type StreamHandler = Callable[[Stream], None]
type PushHandler = Callable[[str, int, bytes], str | None]
type Response = Reply | Callable[[str], Reply]
type Matcher = str | re.Pattern[str]
# An allowlist: one list for every kind, or a list per service kind.
type Allowlist = Sequence[Matcher] | Mapping[str, Sequence[Matcher]]
KINDS = ("shell", "exec")

OKAY = b"OKAY"
FAIL = b"FAIL"

# The real clock, bound before any test can patch `time`.
_perf_counter = time.perf_counter
# The running servers by port, for the connect diagnostic
# (`connect_diagnostic`).
_running: dict[int, FakeAdbServer] = {}


def running_on(port: int) -> FakeAdbServer | None:
    """The fake server listening on loopback `port`, if one is running."""
    return _running.get(port)


@dataclass(frozen=True, slots=True)
class Fail:
    """A scripted FAIL answer carrying `message`."""

    message: str


@dataclass(frozen=True, slots=True)
class Stall:
    """Answer OKAY, send `prefix`, then go silent until the server stops."""

    prefix: bytes = b""


@dataclass(frozen=True, slots=True)
class Trickle:
    """Answer OKAY, wait `lead` s, then send `data` in `chunk_size` pieces.

    The pieces are `delay` s apart. `lead` is the silence of a slow command.
    """

    data: bytes
    chunk_size: int = 1
    delay: float = 0.0
    lead: float = 0.0


@dataclass(frozen=True, slots=True)
class Reset:
    """Reset the connection (RST) instead of answering.

    From a callable this is evaluated before OKAY, so a command can take
    effect on the device and then lose its connection before any reply.
    """


@dataclass(frozen=True, slots=True)
class Push:
    """One file received through the ``sync:`` service."""

    serial: str
    path: str
    mode: int
    data: bytes
    mtime: int
    chunks: tuple[int, ...]


# How often a handler that waits for input looks whether the server stops.
_STOP_SLICE = 0.05
# How long a stream may still wait for the end of its input once it stops.
_STREAM_GRACE = 1.0
# How long `FakeAdbServer.stop` waits for handlers that nothing else ends.
_JOIN_LIMIT = 10.0


def _receive(
    sock: socket.socket,
    size: int,
    given_up: Callable[[], float],
    timeout: float | None = None,
) -> bytes | None:
    """``sock.recv(size)``, or None when nothing is there at `given_up`.

    That is a time by `_perf_counter`; the stop of the server sets it. `timeout`
    is the most time to wait, by default the one `sock` has, which stays as it
    is. When both have passed, the earlier one counts. The wait looks for the
    stop itself: on Windows a read that has begun does not always end when
    another thread shuts the socket down.
    """
    limit = sock.gettimeout() if timeout is None else timeout
    end = float("inf") if limit is None else _perf_counter() + limit
    with selectors.DefaultSelector() as selector:
        if sock.fileno() != -1:
            selector.register(sock, selectors.EVENT_READ)
        while True:
            left = min(end, given_up()) - _perf_counter()
            # A closed socket is never readable: recv says what is wrong.
            if sock.fileno() == -1 or selector.select(min(max(left, 0), _STOP_SLICE)):
                return sock.recv(size)
            if left <= 0:
                if end <= given_up():  # asked again: it may have been set since
                    raise TimeoutError
                return None


class Stream:
    """The device side of an open ``exec:`` service with input and output.

    A handler registered with `FakeAdbServer.on_stream` gets one, after the
    server has answered OKAY. Reads and writes are blocking and bounded by
    the server's stop; the handler ends the service by returning. A read that
    still waits a moment after the stop shows that the client did not close
    the stream, and the stop names it.
    """

    def __init__(self, sock: socket.socket, server: _Server, name: str) -> None:
        self._sock = sock
        self._server = server
        self._name = name
        self._pending = b""
        self.eof = False

    def send(self, data: bytes) -> None:
        """Print `data` as the command's output."""
        self._sock.sendall(data)

    def abort(self) -> None:
        """End the connection with a reset (RST), as a host that closes a socket
        with unread data does (Windows reports that as a connection reset)."""
        self._sock.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
        )
        self._sock.close()

    def _read(self, size: int, timeout: float | None = None) -> bytes:
        """Some input; nothing at its end, or when the server stops."""
        server = self._server
        chunk = _receive(self._sock, size, lambda: server.stream_end, timeout)
        if chunk is None and not self.eof:
            server.left_open.append(self._name)
        self.eof = self.eof or not chunk
        return chunk or b""

    def read_line(self) -> bytes | None:
        """Read the input up to a line feed (not included); None at its end."""
        while b"\n" not in self._pending:
            chunk = self._read(4096)
            if not chunk:
                rest, self._pending = self._pending, b""
                return rest or None
            self._pending += chunk
        line, _, self._pending = self._pending.partition(b"\n")
        return line

    def wait_byte(self, timeout: float) -> bool:
        """Wait up to `timeout` s for one more input byte, or the input's end.

        True when a byte came (it is consumed) or the input ended: on an API
        36 emulator the helper's wait ended at once when its input had been
        closed, so it cleared the clipboard before the paste (trial-36.log).
        False on silence.
        """
        if self._pending:
            self._pending = self._pending[1:]
            return True
        if self.eof:
            return True
        try:
            self._read(1, timeout)
        except TimeoutError:
            return False
        return True


_HEADER = re.compile(rb"[0-9a-fA-F]{4}")


def frame(payload: bytes) -> bytes:
    """Return `payload` with its 4-hex-digit length prefix."""
    return f"{len(payload):04x}".encode("ascii") + payload


def render_devices(devices: list[dict[str, object]]) -> str:
    """Render device dicts the way ``host:devices-l`` prints them."""
    lines = []
    for device in devices:
        parts = [f"{device['serial']:<22}", str(device.get("state", "device"))]
        parts.extend(
            f"{key}:{device[key]}"
            for key in ("product", "model", "device", "transport_id")
            if key in device
        )
        lines.append(" ".join(parts))
    return "".join(f"{line}\n" for line in lines)


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    # The listen backlog (Python's default is 5). The gate opens several
    # connections in quick succession; on a busy CI runner a short stall of
    # the accept loop could fill a backlog of 5, and the client then gets
    # "cannot connect to the adb server: timed out".
    request_queue_size = 128
    # `FakeAdbServer.stop` waits for the handlers itself, and not without end.
    daemon_threads = True
    block_on_close = False

    def __init__(self, fake: FakeAdbServer, port: int) -> None:
        self.fake = fake
        self.stop = threading.Event()
        self.stopped_at = float("inf")
        # When a stream that still waits for input counts as left open.
        self.stream_end = float("inf")
        self.left_open: list[str] = []
        # Every handler's thread and connection, and the last request it serves.
        self.workers: list[tuple[threading.Thread, socket.socket]] = []
        self.serving: dict[threading.Thread, str] = {}
        super().__init__(("127.0.0.1", port), _Handler)
        # A client that is gone again must not leave the accept loop waiting.
        self.socket.settimeout(0)

    def process_request(
        self,
        request: socket.socket | tuple[bytes, socket.socket],
        client_address: object,
    ) -> None:
        """Serve a connection in a thread that `join_workers` knows."""
        thread = threading.Thread(
            target=self.process_request_thread,
            args=(request, client_address),
            daemon=self.daemon_threads,
        )
        thread.start()
        self.workers.append((thread, cast("socket.socket", request)))

    def join_workers(
        self, limit: float
    ) -> list[tuple[threading.Thread, socket.socket]]:
        """Wait up to `limit` s for the handlers; those that still run."""
        end = _perf_counter() + limit
        for thread, _ in self.workers:
            thread.join(max(end - _perf_counter(), 0))
        return [worker for worker in self.workers if worker[0].is_alive()]

    def get_request(self) -> tuple[socket.socket, object]:
        request = super().get_request()
        # On Windows an accepted socket takes over the mode of the listening one.
        request[0].settimeout(socket.getdefaulttimeout())
        self.fake._note_accept()
        return request

    def handle_error(self, request: object, client_address: object) -> None:
        """Keep a crashed handler's exception instead of printing it."""
        del request, client_address
        exc = sys.exception()
        self.fake.handler_errors.append(repr(exc))


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        fake = cast("_Server", self.server).fake
        # Without this, Nagle's algorithm may merge small writes into one
        # segment, and "chunked" replies would not really arrive in pieces.
        self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            self._serve(fake)
        except OSError:
            return

    @property
    def _stop(self) -> threading.Event:
        """The stop of the run that this handler belongs to."""
        return cast("_Server", self.server).stop

    def _recv(self, size: int) -> bytes | None:
        server = cast("_Server", self.server)
        return _receive(self.request, size, lambda: server.stopped_at)

    def _recv_exact(self, size: int) -> bytes | None:
        data = b""
        while len(data) < size:
            chunk = self._recv(size - len(data))
            if not chunk:
                return None
            data += chunk
        return data

    def _send(self, fake: FakeAdbServer, data: bytes) -> None:
        """Write `data`, in small pieces when the fake is told to trickle."""
        size = fake.chunk_size
        if size is None:
            self.request.sendall(data)
            return
        for start in range(0, len(data), size):
            self.request.sendall(data[start : start + size])
            self._stop.wait(fake.chunk_delay)

    def _read_request(self, fake: FakeAdbServer) -> str | None:
        """Read one request; a framing violation is recorded and answered FAIL."""
        header = self._recv_exact(4)
        if header is None:
            return None
        if not _HEADER.fullmatch(header):
            return self._protocol_error(fake, f"invalid length header {header!r}")
        payload = self._recv_exact(int(header, 16))
        if payload is None:
            return None
        fake.wire.append(header + payload)
        try:
            return payload.decode("utf-8")
        except UnicodeDecodeError:
            return self._protocol_error(fake, f"request is not UTF-8: {payload!r}")

    def _protocol_error(self, fake: FakeAdbServer, problem: str) -> None:
        fake.protocol_errors.append(problem)
        self.request.sendall(FAIL + frame(b"protocol fault"))
        # Closing with unread input would send a RST that can destroy the FAIL
        # before the client reads it: finish the reply, then discard to EOF.
        self.request.shutdown(socket.SHUT_WR)
        while self._recv(4096):
            pass

    def _serve(self, fake: FakeAdbServer) -> None:
        bound: str | None = None
        serving = cast("_Server", self.server).serving
        while (request := self._read_request(fake)) is not None:
            serving[threading.current_thread()] = request
            fake.requests.append(request)
            if self._refused(fake, bound, request):
                return
            if self._scripted(fake, request):
                return
            if request.startswith(("host:transport:", "host:transport-id:")):
                bound = self._select(fake, request)
                if bound is None:
                    return
            elif bound is not None and (
                request.startswith(("shell:", "exec:")) or request == "sync:"
            ):
                self._answer_device_service(fake, bound, request)
                return
            elif request.startswith("host:"):
                self._answer_host(fake, request)
                return
            else:
                fake._note_unknown(f"request {request}")
                self._send(fake, FAIL + frame(b"unknown request"))
                return

    def _refused(self, fake: FakeAdbServer, bound: str | None, request: str) -> bool:
        """Judge a shell or exec command before any script can end the request.

        A script does not admit a command. Answers FAIL and returns True when
        strict mode refuses it, or when no transport was selected first.
        """
        if not request.startswith(("shell:", "exec:")):
            return False
        kind, _, command = request.partition(":")
        if bound is None:
            if not fake._note_unbound(request):
                return False
            message = b"no transport selected"
        elif fake._admit(bound, kind, command):
            return False
        else:
            message = b"command is not allowed by the test"
        self._send(fake, FAIL + frame(message))
        return True

    def _scripted(self, fake: FakeAdbServer, request: str) -> bool:
        """Apply per-request scripts; return True when the connection is done."""
        if request in fake._stalls:
            self._stop.wait()
            return True
        if request in fake._resets:
            self._reset()
            return True
        if request in fake._raw:
            self._send(fake, fake._raw[request])
            return True
        if request in fake._fails:
            self._send(fake, FAIL + frame(fake._fails[request].encode()))
            return True
        return False

    def _reset(self) -> None:
        self.request.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
        )
        # Close here: the server would otherwise send a FIN (shutdown)
        # before the close, and the client would see an orderly EOF.
        self.request.close()

    def _answer_transport(
        self,
        fake: FakeAdbServer,
        serial: str,
        entry: dict[str, object] | None = None,
    ) -> bool:
        """Answer OKAY or FAIL for `serial`; `entry` is the listing entry that
        a transport id selected (its own state counts, not the first entry
        with that serial)."""
        match = entry or next((d for d in fake.devices if d["serial"] == serial), None)
        message = None
        if match is None:
            message = f"device '{serial}' not found"
        elif match.get("state", "device") == "offline":
            message = "device offline"
        elif match.get("state") == "unauthorized":
            message = "device unauthorized."
        if message is None:
            self._send(fake, OKAY)
            return True
        self._send(fake, FAIL + frame(message.encode()))
        return False

    def _select(self, fake: FakeAdbServer, request: str) -> str | None:
        """Answer a transport request; return the bound serial, or None on FAIL."""
        if request.startswith("host:transport-id:"):
            return self._answer_transport_id(
                fake, request.removeprefix("host:transport-id:")
            )
        serial = request.removeprefix("host:transport:")
        return serial if self._answer_transport(fake, serial) else None

    def _answer_transport_id(self, fake: FakeAdbServer, wanted: str) -> str | None:
        """Select the device listed with that ``transport_id``; return its serial.

        A missing id answers FAIL with the message adb prints for it.
        """
        match = next(
            (d for d in fake.devices if str(d.get("transport_id", "")) == wanted), None
        )
        if match is None:
            self._send(
                fake, FAIL + frame(f"no device with transport id '{wanted}'".encode())
            )
            return None
        serial = str(match["serial"])
        return serial if self._answer_transport(fake, serial, match) else None

    def _answer_host(self, fake: FakeAdbServer, request: str) -> None:
        if request == "host:version":
            body = f"{fake.version:04x}".encode("ascii")
        elif request == "host:devices-l":
            body = render_devices(fake.devices).encode("utf-8")
        else:
            fake._note_unknown(f"host service {request}")
            self._send(fake, FAIL + frame(b"unknown host service"))
            return
        self._send(fake, OKAY + frame(body))

    def _answer_device_service(
        self, fake: FakeAdbServer, serial: str, request: str
    ) -> None:
        if request == "sync:":
            self._answer_sync(fake, serial)
        elif not self._answer_stream(fake, serial, request):
            self._answer_service(fake, serial, request)

    def _answer_stream(self, fake: FakeAdbServer, serial: str, request: str) -> bool:
        """Run a registered stream handler for `request`; False when none is."""
        kind, _, command = request.partition(":")
        if kind != "exec":
            return False
        for matcher, handler in fake._streams.get(serial, []):
            if _matches(matcher, command):
                self._send(fake, OKAY)
                server = cast("_Server", self.server)
                name = f"{request} on {serial}"
                server.serving[threading.current_thread()] = name
                handler(Stream(self.request, server, name))
                return True
        return False

    def _answer_sync(self, fake: FakeAdbServer, serial: str) -> None:
        """Serve the ``sync:`` service: files sent with SEND, DATA and DONE."""
        if not fake._admit_sync(serial):
            self._send(fake, FAIL + frame(b"sync is not allowed by the test"))
            return
        self._send(fake, OKAY)
        path, mode, data, chunks = "", 0, b"", []
        while (head := self._recv_exact(8)) is not None:
            tag, size = head[:4], int.from_bytes(head[4:], "little")
            body = self._recv_exact(size) if tag in (b"SEND", b"DATA") else b""
            if body is None or tag == b"QUIT":
                break
            if tag == b"SEND":
                spec, _, mode_text = body.decode().rpartition(",")
                path, mode, data, chunks = spec, int(mode_text), b"", []
            elif tag == b"DATA":
                data += body
                chunks.append(len(body))
            elif tag == b"DONE":
                push = Push(serial, path, mode, data, size, tuple(chunks))
                error = fake._receive_push(push)
                if error is None:
                    self._send(fake, b"OKAY" + fake.sync_ok_length)
                else:
                    message = error.encode()
                    self._send(fake, b"FAIL" + len(message).to_bytes(4, "little"))
                    self._send(fake, message)
            else:
                fake.protocol_errors.append(f"unknown sync message {tag!r}")
                break

    def _answer_service(self, fake: FakeAdbServer, serial: str, request: str) -> None:
        kind, _, command = request.partition(":")
        table = fake._shell if kind == "shell" else fake._exec
        reply: Response = b""
        for matcher, candidate in table.get(serial, []):
            if _matches(matcher, command):
                reply = candidate
                break
        # A callable is evaluated before OKAY, so it may answer with a FAIL.
        response = reply(command) if callable(reply) else reply
        if isinstance(response, Reset):
            self._reset()
            return
        if isinstance(response, Fail):
            self._send(fake, FAIL + frame(response.message.encode()))
            return
        # A real server answers OKAY as soon as the service is open and streams
        # the output afterwards, so a slow command is a silence after OKAY.
        self._send(fake, OKAY)
        if isinstance(response, Stall):
            self._send(fake, response.prefix)
            self._stop.wait()
        elif isinstance(response, Trickle):
            self._stop.wait(response.lead)
            for start in range(0, len(response.data), response.chunk_size):
                self.request.sendall(response.data[start : start + response.chunk_size])
                self._stop.wait(response.delay)
        elif isinstance(response, bytes):
            self._send(fake, response)


def _matches(matcher: Matcher, command: str) -> bool:
    if isinstance(matcher, str):
        return matcher == command
    return matcher.search(command) is not None


class FakeAdbServer:
    """A loopback adb server scripted from Python.

    Use it as a context manager. Unscripted shell and exec commands answer OKAY
    with empty output, as a real device does for a command that prints nothing.
    Strict mode (`allow_only`) is an allowlist: it refuses other commands, but
    a command on the list that has no script still answers with empty output.

    Attributes:
        version: Protocol version answered to ``host:version``.
        devices: Device dicts (`serial`, optional `state`, `product`, `model`,
            `device`, `transport_id`) rendered for ``host:devices-l``.
        requests: Every request received, in order.
        wire: The raw bytes of every request (length header and payload).
        chunk_size: When set, every server write is split into pieces of this
            size, `chunk_delay` seconds apart, to exercise short reads.
        protocol_errors: Requests that broke the framing rules (the fixture
            fails the test at teardown when there are any).
        handler_errors: Exceptions that crashed a connection handler.
        commands: Every shell and exec command on a bound transport as
            ``(serial, service, command)`` in arrival order (``service`` is
            ``"shell"`` or ``"exec"``), including those a script then resets,
            stalls or fails.
        pushes: Every file received through ``sync:``.
        unexpected: Commands refused by strict mode, and requests for services
            the fake does not implement while strict mode is on (see
            `allow_only`).
    """

    def __init__(self, *, port: int = 0) -> None:
        self.version = 41
        self.devices: list[dict[str, object]] = []
        self.requests: list[str] = []
        self.wire: list[bytes] = []
        self.chunk_size: int | None = None
        self.chunk_delay = 0.0
        self.protocol_errors: list[str] = []
        self.handler_errors: list[str] = []
        self.commands: list[tuple[str, str, str]] = []
        self.unexpected: list[str] = []
        self._open: set[str] = set()
        # Strict mode: serial (None = any device) -> service kind -> matchers.
        self._rules: dict[str | None, dict[str, list[Matcher]]] = {}
        self._local = threading.local()
        self._requested_port = port
        self._shell: dict[str, list[tuple[Matcher, Response]]] = {}
        self._exec: dict[str, list[tuple[Matcher, Response]]] = {}
        self._fails: dict[str, str] = {}
        self._raw: dict[str, bytes] = {}
        self._stalls: set[str] = set()
        self._resets: set[str] = set()
        self._streams: dict[str, list[tuple[Matcher, StreamHandler]]] = {}
        self._sync_allowed: set[str] = set()
        self._push_handlers: dict[str, PushHandler] = {}
        self._push_failure: str | None = None
        self.pushes: list[Push] = []
        # The four length bytes of the sync OKAY reply (a real device sends 0).
        self.sync_ok_length = bytes(4)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        # The time of the last accept and the gap before it (real clock).
        self._last_accept: float | None = None
        self._accept_gap: float | None = None

    def add_device(self, serial: str, state: str = "device", **fields: object) -> None:
        """Add a device to the list; a field given as None is left out."""
        given = {key: value for key, value in fields.items() if value is not None}
        self.devices.append({"serial": serial, "state": state, **given})

    def on_shell(
        self,
        serial: str,
        matcher: Matcher,
        response: Response,
        *,
        first: bool = False,
    ) -> None:
        """Script the answer to ``shell:`` commands that match `matcher`.

        A string matches the whole command; a pattern matches with `search`.
        Earlier scripts win; `first` puts this one in front of the others.
        Adding a script behind a catch-all (an empty pattern) raises, because
        it would never be reached.
        """
        self._add(self._shell, serial, matcher, response, first=first)

    def on_exec(
        self,
        serial: str,
        matcher: Matcher,
        response: Response,
        *,
        first: bool = False,
    ) -> None:
        """Script the answer to ``exec:`` commands that match `matcher`."""
        self._add(self._exec, serial, matcher, response, first=first)

    def on_stream(self, serial: str, matcher: Matcher, handler: StreamHandler) -> None:
        """Answer ``exec:`` commands that match `matcher` with a `Stream` handler.

        Unlike `on_exec` the handler talks to the client while the command
        runs: it reads the input and prints output, and the service ends when
        it returns. The command must still be admitted by `allow_only`.
        """
        self._streams.setdefault(serial, []).append((matcher, handler))

    def allow_sync(self, serial: str, handler: PushHandler | None = None) -> None:
        """Serve the ``sync:`` service for `serial` also in strict mode.

        `handler(path, mode, data)` is called for each file received and
        returns None to accept it, or the message the device refuses it with.
        """
        with self._lock:
            self._sync_allowed.add(serial)
            if handler is not None:
                self._push_handlers[serial] = handler

    def fail_pushes(self, message: str | None) -> None:
        """Refuse every file sent through ``sync:`` with `message` (None: accept)."""
        self._push_failure = message

    def _admit_sync(self, serial: str) -> bool:
        """Record a ``sync:`` request; in strict mode only an allowed device's."""
        with self._lock:
            if not self._rules or serial in self._sync_allowed or serial in self._open:
                return True
            self.unexpected.append(f"sync: (for {serial})")
            return False

    def _receive_push(self, push: Push) -> str | None:
        """Keep a received file; return the refusal message, or None."""
        with self._lock:
            self.pushes.append(push)
            handler = self._push_handlers.get(push.serial)
            failure = self._push_failure
        if failure is not None:
            return failure
        return handler(push.path, push.mode, push.data) if handler else None

    @staticmethod
    def _add(
        table: dict[str, list[tuple[Matcher, Response]]],
        serial: str,
        matcher: Matcher,
        response: Response,
        *,
        first: bool,
    ) -> None:
        scripts = table.setdefault(serial, [])
        if first:
            scripts.insert(0, (matcher, response))
            return
        if any(isinstance(m, re.Pattern) and not m.pattern for m, _ in scripts):
            msg = f"a catch-all script for {serial!r} already shadows {matcher!r}"
            raise ValueError(msg)
        scripts.append((matcher, response))

    def allow_only(
        self,
        patterns: Allowlist,
        *,
        serial: str | None = None,
        kinds: Sequence[str] = KINDS,
    ) -> None:
        """Turn on strict mode: only commands matching `patterns` are served.

        Any other shell or exec command is recorded in `unexpected`, answered
        with FAIL (so the client breaks at once), and fails the `fake_adb`
        fixture at teardown. So does a request for a service the fake does not
        implement. A command on the list that no script matches still answers
        OKAY with empty output.

        The list is checked before any request script, so a scripted reset,
        stall, raw answer or FAIL does not admit a shell or exec command; a
        command sent before a transport was selected is refused too. Scripts
        for other services (``host:...``, ``sync:``) are the test's explicit
        intent and are not checked.

        Args:
            patterns: Either one list of matchers, valid for every service
                kind in `kinds`, or a mapping from a service kind (``shell``
                or ``exec``) to its own list; a kind the mapping lacks admits
                nothing.
            serial: The device the list is for. A command for another device
                is refused unless that device has a list of its own (or this
                call left `serial` as None, which admits the list for any
                device). Calling again for the same `serial` replaces its list.
            kinds: The service kinds a plain list is valid for.

        Raises:
            ValueError: A service kind is not ``shell`` or ``exec``.
        """
        if isinstance(patterns, Mapping):
            per_kind = {kind: list(found) for kind, found in patterns.items()}
        else:
            per_kind = {kind: list(patterns) for kind in kinds}
        for kind in per_kind:
            if kind not in KINDS:
                msg = f"not a service kind: {kind!r}"
                raise ValueError(msg)
        with self._lock:
            self._rules[serial] = per_kind

    def allow_any(self, serial: str) -> None:
        """Serve every shell and exec command of `serial`, whatever `allow_only` says.

        For a device in lax mode that shares the server with strict devices.
        It does not turn strict mode on by itself.
        """
        with self._lock:
            self._open.add(serial)

    @property
    def admitted(self) -> int:
        """How many commands were recorded when this thread's command arrived.

        Read it from a script that answers a command: it is that command's
        1-based position in `commands`, fixed atomically with the recording
        (the length of `commands` could already have grown by then when
        several connections are open). Without an admitted command on this
        thread it is the current length.
        """
        with self._lock:
            return getattr(self._local, "admitted", len(self.commands))

    def _admit(self, serial: str, kind: str, command: str) -> bool:
        """Record a command; return False when strict mode refuses it."""
        with self._lock:
            self.commands.append((serial, kind, command))
            self._local.admitted = len(self.commands)
            if not self._rules or serial in self._open:
                return True
            for key in (None, serial):
                matchers = self._rules.get(key, {}).get(kind, ())
                if any(_matches(m, command) for m in matchers):
                    return True
            self.unexpected.append(f"{kind}:{command}")
            if serial not in self._rules and None not in self._rules:
                self.unexpected[-1] += f" (no allowlist for {serial})"
            return False

    def _note_unbound(self, request: str) -> bool:
        """In strict mode, record a command sent before a transport was chosen.

        Returns True when the request must be refused.
        """
        with self._lock:
            if not self._rules:
                return False
            self.unexpected.append(request)
            return True

    def _note_unknown(self, what: str) -> None:
        """In strict mode, keep an unimplemented request from passing silently."""
        with self._lock:
            if self._rules:
                self.unexpected.append(what)

    def fail_request(self, request: str, message: str) -> None:
        """Answer the exact `request` with FAIL and `message`.

        In strict mode a shell or exec `request` must still be admitted by
        `allow_only` (otherwise it is recorded in `unexpected` and refused);
        any other service is scripted unchecked.
        """
        self._fails[request] = message

    def send_raw(self, request: str, data: bytes) -> None:
        """Answer the exact `request` with `data`, then close the connection.

        In strict mode a shell or exec `request` must still be admitted by
        `allow_only` (otherwise it is recorded in `unexpected` and refused);
        any other service is scripted unchecked.
        """
        self._raw[request] = data

    def reset(self, request: str) -> None:
        """Reset the connection (RST, no orderly close) on the exact `request`.

        In strict mode a shell or exec `request` must still be admitted by
        `allow_only` (otherwise it is recorded in `unexpected` and refused);
        any other service is scripted unchecked.
        """
        self._resets.add(request)

    def stall(self, request: str) -> None:
        """Never answer the exact `request` (until the server stops).

        In strict mode a shell or exec `request` must still be admitted by
        `allow_only` (otherwise it is recorded in `unexpected` and refused);
        any other service is scripted unchecked.
        """
        self._stalls.add(request)

    @property
    def port(self) -> int:
        """The listening port."""
        if self._server is None:
            msg = "server is not running"
            raise RuntimeError(msg)
        return self._server.server_address[1]

    @property
    def address(self) -> str:
        """The server address in ``tcp:HOST:PORT`` form."""
        return f"tcp:127.0.0.1:{self.port}"

    def start(self) -> None:
        """Start listening in a background thread.

        A test calls `start` and `stop` one after the other, never at the same
        time from two threads.
        """
        if self._server is not None:
            msg = "server is already running"
            raise RuntimeError(msg)
        server = _Server(self, self._requested_port)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.001},
            name="fake-adb",
            daemon=True,
        )
        self._server, self._thread, self._stop = server, thread, server.stop
        try:
            allow_port(self.port)
            thread.start()
        except BaseException:  # nothing would answer a stop
            self._server = self._thread = None
            server.server_close()
            raise
        _running[self.port] = self

    def _stop_and_report(self) -> list[str]:
        """Stop the server; what a test has to be told, if anything."""
        server = self._server
        if server is None:
            return []
        _running.pop(self.port, None)
        server.stopped_at = _perf_counter()
        server.stream_end = server.stopped_at + _STREAM_GRACE
        server.stop.set()
        server.shutdown()  # no handler is started after this
        server.server_close()
        if self._thread is not None:
            self._thread.join()
        # The handlers end by themselves; a write that hangs needs the shutdown.
        for _, sock in server.join_workers(2 * _STREAM_GRACE):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_WR)  # not the input: see `Stream`
        running = server.join_workers(_JOIN_LIMIT)
        self._server = None
        self._thread = None
        return [
            f"a stream was left open (the test has to close it): {name}"
            for name in sorted(server.left_open)
        ] + [
            f"a handler did not end: {server.serving.get(thread, 'no request yet')}"
            for thread, _ in running
        ]

    def stop(self) -> None:
        """Stop the server and wait for its threads to end.

        A stream that the test did not close, or a handler that does not end,
        makes this fail and is named. The server is stopped all the same.
        """
        if problems := self._stop_and_report():
            raise AssertionError("; ".join(problems))

    def _note_accept(self) -> None:
        now = _perf_counter()
        if self._last_accept is not None:
            self._accept_gap = now - self._last_accept
        self._last_accept = now

    def accept_state(self) -> dict[str, int | float | bool]:
        """The accept loop's state, for the connect diagnostic: whether its
        thread is alive, the seconds since the last accept and the gap before
        that one, and the handler threads alive."""
        state: dict[str, int | float | bool] = {
            "accept_thread_alive": self._thread is not None and self._thread.is_alive()
        }
        if self._last_accept is not None:
            state["since_last_accept_s"] = _perf_counter() - self._last_accept
        if self._accept_gap is not None:
            state["last_accept_gap_s"] = self._accept_gap
        workers = self._server.workers if self._server else []
        state["handler_threads"] = sum(t.is_alive() for t, _ in list(workers))
        return state

    def listening_socket(self) -> socket.socket:
        """The listening socket (for its accept queue)."""
        if self._server is None:
            msg = "server is not running"
            raise RuntimeError(msg)
        return self._server.socket

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        problems = self._stop_and_report()
        if exc is None and problems:
            raise AssertionError("; ".join(problems))
        if exc is not None:  # the error of the test comes first
            for problem in problems:
                exc.add_note(f"fake adb server: {problem}")
