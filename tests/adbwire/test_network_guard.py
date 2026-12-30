# Copied from NekoBend/adbwire, tests/test_network_guard.py, commit 13afa2ff69147a1beade9d7d19a9d1162163a61c.
"""Tests for the network guard in conftest.py."""

from __future__ import annotations

import _socket
import contextlib
import importlib.util
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from .conftest import (
    _ADDRESS_VARIABLES,
    _STATE,
    NetworkAccessBlockedError,
    ProcessLaunchBlockedError,
    _check_process,
    _command_of,
    _is_loopback_host,
    split_windows_command_line,
)
from .helpers import allow_port, recording_adb, unused_port

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator


class ReachedTheSystemError(AssertionError):
    """A call that the guard had to refuse got past it."""


class _Backstop:
    """The thread whose calls end here when the guard lets them through."""

    thread: int | None = None


# Every event of a call in this file that could send, look up or start something.
_REAL_EVENTS = frozenset(
    {
        *("socket.connect", "socket.sendto", "socket.sendmsg"),
        *("socket.getaddrinfo", "socket.getnameinfo"),
        *("socket.gethostbyname", "socket.gethostbyaddr"),
        *("subprocess.Popen", "os.posix_spawn", "os.system", "os.exec"),
        *("os.spawn", "os.fork", "os.forkpty"),
    }
)


def _stop_here(event: str, _args: tuple[object, ...]) -> None:
    if event in _REAL_EVENTS and _Backstop.thread == threading.get_ident():
        raise ReachedTheSystemError(event)


# Asked after the hook of conftest.py, which was added before it, and like that
# one before the call does anything.
sys.addaudithook(_stop_here)


@contextlib.contextmanager
def _ending_here() -> Generator[None]:
    before = _Backstop.thread
    _Backstop.thread = threading.get_ident()
    try:
        yield
    finally:
        _Backstop.thread = before  # one inside another leaves the outer one on


@contextlib.contextmanager
def refused(error: type[Exception], match: str | None = None) -> Generator[None]:
    """`pytest.raises` for a real call that the guard refuses with `error`.

    When the guard is broken the call does no harm and does not hide it: it
    ends with `ReachedTheSystemError`. A real ``os.execv``, for example, would
    take the place of pytest, and its exit status that of the tests.
    """
    with pytest.raises(error, match=match), _ending_here():
        yield


def mdns_off() -> dict[str, str]:
    """Return the test's environment with ``ADB_MDNS=0``, as a start needs it.

    A function, not a constant: the module is imported before the guard fixture
    cleans the environment, so a constant would keep the adb address variables
    of whoever runs the tests, and the guard refuses a start that has them.
    """
    return {**os.environ, "ADB_MDNS": "0"}


@pytest.fixture(autouse=True)
def _expect_blocked_attempts(blocked_attempts: list[str]) -> Iterator[None]:
    """These tests block on purpose; the guard fixture would fail them."""
    yield
    blocked_attempts.clear()


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.5.6.7", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("localhost", True),
        ("192.0.2.1", False),
        ("8.8.8.8", False),
        ("example.com", False),
        ("::2", False),
        (None, False),
    ],
)
def test_is_loopback_host(host, expected):
    assert _is_loopback_host(host) is expected


def test_non_loopback_connect_is_blocked_before_any_packet(connections):
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        refused(NetworkAccessBlockedError),
    ):
        sock.connect(("192.0.2.1", 5037))
    assert connections == [("192.0.2.1", 5037)]


def test_non_loopback_connect_ex_is_blocked():
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        refused(NetworkAccessBlockedError),
    ):
        sock.connect_ex(("192.0.2.1", 5037))


def test_create_connection_to_non_loopback_is_blocked(monkeypatch, connections):
    # Without a lookup, which the guard would refuse first.
    target = ("192.0.2.1", 5037)
    answer = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", target)]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args: answer)
    # `create_connection` closes its socket only after an OSError.
    made: list[socket.socket] = []

    class Kept(socket.socket):
        def __init__(self, *args: Any) -> None:  # noqa: ANN401
            super().__init__(*args)
            made.append(self)

    monkeypatch.setattr(socket, "socket", Kept)
    try:
        with refused(NetworkAccessBlockedError):
            socket.create_connection(target, timeout=0.2)
    finally:
        for sock in made:
            sock.close()
    assert connections == [target]


def test_name_resolution_of_remote_host_is_blocked():
    with refused(NetworkAccessBlockedError):
        socket.getaddrinfo("example.com", 80)


def test_udp_sendto_non_loopback_is_blocked():
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock,
        refused(NetworkAccessBlockedError),
    ):
        sock.sendto(b"x", ("192.0.2.1", 53))


def test_loopback_connect_is_allowed_and_recorded(connections):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        allow_port(port)
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    assert ("127.0.0.1", port) in connections


def test_loopback_port_that_is_not_a_fake_adb_is_blocked(connections):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        with (
            socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client,
            refused(NetworkAccessBlockedError, match="not a fake adb"),
        ):
            client.connect(("127.0.0.1", port))
    assert connections == [("127.0.0.1", port)]


def test_the_real_adb_port_can_never_be_allowed():
    with pytest.raises(ValueError, match="real adb"):
        allow_port(5037)
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client,
        refused(NetworkAccessBlockedError),
    ):
        client.connect(("127.0.0.1", 5037))


def test_the_port_of_a_fake_server_is_allowed(fake_adb, connections):
    socket.create_connection(("127.0.0.1", fake_adb.port), timeout=2).close()
    assert connections == [("127.0.0.1", fake_adb.port)]


def test_an_unused_port_is_allowed_so_that_refusal_can_be_tested():
    port = unused_port()
    with pytest.raises(ConnectionRefusedError):
        # Windows reports a refused connection only after its SYN retries,
        # about two seconds; a short timeout would end in TimeoutError first.
        socket.create_connection(("127.0.0.1", port), timeout=10)


def test_raw_socket_module_is_guarded(connections):
    # `_socket.socket` bypasses every Python-level wrapper; the audit hook does not.
    sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    try:
        with refused(NetworkAccessBlockedError):
            sock.connect(("192.0.2.1", 9))
    finally:
        sock.close()
    assert connections == [("192.0.2.1", 9)]


def posix_call(owner: object, name: str) -> Callable[..., object]:
    """Return a POSIX-only function; type checkers on Windows do not know it."""
    return getattr(owner, name)


def posix_int(owner: object, name: str) -> int:
    """Return a POSIX-only constant; type checkers on Windows do not know it."""
    return int(getattr(owner, name))


@pytest.mark.skipif(
    not hasattr(socket.socket, "sendmsg"), reason="socket.sendmsg is POSIX only"
)
def test_sendmsg_to_remote_host_is_blocked():
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock,
        refused(NetworkAccessBlockedError),
    ):
        posix_call(sock, "sendmsg")([b"x"], [], 0, ("192.0.2.1", 53))


@pytest.mark.parametrize(
    "lookup",
    [
        lambda: socket.gethostbyname("example.invalid"),
        lambda: socket.gethostbyaddr("192.0.2.1"),
        lambda: socket.getnameinfo(("192.0.2.1", 80), 0),
    ],
)
def test_other_name_lookups_are_blocked(lookup):
    with refused(NetworkAccessBlockedError):
        lookup()


@pytest.mark.skipif(
    not hasattr(socket, "AF_UNIX"), reason="Unix domain sockets are unavailable"
)
def test_unix_socket_connect_is_blocked(tmp_path):
    with (
        socket.socket(posix_int(socket, "AF_UNIX"), socket.SOCK_STREAM) as sock,
        refused(NetworkAccessBlockedError),
    ):
        sock.connect(str(tmp_path / "sock"))


def test_path_is_empty_so_no_real_adb_can_be_found():
    assert os.environ["PATH"]
    assert not any(os.scandir(os.environ["PATH"]))


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_adb_start_server_is_allowed_and_recorded(tmp_path, processes):
    script, log = recording_adb(tmp_path)
    subprocess.run([str(script), "start-server"], check=True, env=mdns_off())
    assert processes == [[str(script), "start-server"]]
    assert log.read_text().splitlines() == ["start-server"]
    assert (tmp_path / "env.log").read_text().splitlines() == [
        "ADB_MDNS=0",
        "ADDRESS=||",
    ]


@pytest.mark.parametrize("variable", sorted(_ADDRESS_VARIABLES))
def test_an_address_variable_set_before_collection_reaches_no_launch(
    monkeypatch, tmp_path, variable
):
    # As pytest does it: this module is imported while the variable is set, and
    # the guard fixture removes the variable before the test runs.
    monkeypatch.setenv(variable, "5038")
    spec = importlib.util.spec_from_file_location(
        f"{__package__}.collected_with_an_address", __file__
    )
    assert spec is not None
    assert spec.loader is not None
    collected = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(collected)
    # Names only: a failure must not print the values of the environment.
    assert variable in set(collected.mdns_off())  # set during the import
    monkeypatch.delenv(variable)
    env = collected.mdns_off()
    assert variable not in set(env)
    command = [str(tmp_path / "adb"), "start-server"]
    _check_process([], tmp_path.resolve(), command, env, record=True)


def _adb_under(tmp_path: Path) -> tuple[Path, Path | None]:
    """Return an adb path under `tmp_path` and the log it writes, if it can run.

    Where no recording script exists (Windows), the path is a placeholder file:
    a blocked launch is refused before anything starts, so it is never run.
    """
    if sys.platform == "win32":
        placeholder = tmp_path / "adb.exe"
        placeholder.write_bytes(b"")
        return placeholder, None
    return recording_adb(tmp_path)


@pytest.mark.parametrize("env", [None, {"ADB_MDNS": "1"}, {"PATH": "/bin"}])
def test_start_server_without_adb_mdns_off_is_blocked(tmp_path, env):
    script, log = _adb_under(tmp_path)
    with refused(ProcessLaunchBlockedError, match="ADB_MDNS=0"):
        subprocess.run([str(script), "start-server"], check=False, env=env)
    assert log is None or not log.exists()


def test_every_blocked_attempt_is_recorded(blocked_attempts):
    with refused(NetworkAccessBlockedError):
        socket.getaddrinfo("example.com", 80)
    with refused(ProcessLaunchBlockedError):
        os.system("true")  # noqa: S605, S607
    assert len(blocked_attempts) == 2


@pytest.mark.parametrize("arguments", [["devices"], [], ["start-server", "-a"]])
def test_any_other_adb_command_is_blocked(tmp_path, processes, arguments):
    script, log = _adb_under(tmp_path)
    with refused(ProcessLaunchBlockedError):
        subprocess.run([str(script), *arguments], check=False, env=mdns_off())
    assert processes == [[str(script), *arguments]]
    assert log is None or not log.exists()


def test_adb_start_server_outside_the_test_directory_is_blocked(tmp_path, processes):
    # A full path on every system, beside the directory of the test.
    adb = tmp_path.parent / "absent" / ("adb.exe" if sys.platform == "win32" else "adb")
    command = [str(adb), "start-server"]
    with refused(ProcessLaunchBlockedError, match="only `adb start-server`"):
        subprocess.run(command, check=False, env=mdns_off())
    assert processes == [command]


@pytest.mark.parametrize(
    "arguments",
    [
        ["adb", "start-server"],
        [r"C:\Program Files\adb\adb.exe", "start-server"],
        ["adb", 'say "hi"', "back\\slash\\", "", "a b\\\\"],
        ["C:\\tmp\\x y\\", "end"],
    ],
)
def test_windows_command_lines_are_split_into_the_original_arguments(arguments):
    line = subprocess.list2cmdline(arguments)
    assert split_windows_command_line(line) == arguments


def test_a_command_line_string_is_one_program_name_on_posix(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert _command_of("/usr/bin/adb start-server") == ["/usr/bin/adb start-server"]


def test_a_windows_command_line_string_is_split_before_it_is_checked(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert _command_of("/usr/bin/adb start-server") == ["/usr/bin/adb", "start-server"]


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_an_executable_override_outside_the_test_directory_is_blocked(
    tmp_path, processes
):
    # The command line names an adb under tmp_path, but `executable` is what runs.
    script, log = recording_adb(tmp_path)
    with refused(ProcessLaunchBlockedError):
        subprocess.run(
            [str(script), "start-server"],
            executable="/bin/true",
            check=False,
            env=mdns_off(),
        )
    assert processes == [[str(script), "start-server"]]
    assert not log.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_an_executable_override_inside_the_test_directory_is_allowed(tmp_path):
    script, log = recording_adb(tmp_path)
    subprocess.run(
        [str(script), "start-server"], executable=script, check=True, env=mdns_off()
    )
    assert log.read_text().splitlines() == ["start-server"]


def test_a_windows_executable_override_outside_the_test_directory_is_blocked(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(sys, "platform", "win32")
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    line = subprocess.list2cmdline([str(adb), "start-server"])
    outside = Path(sys.executable).resolve()
    processes: list[list[str]] = []
    root = tmp_path.resolve()
    with refused(ProcessLaunchBlockedError):
        _check_process(processes, root, line, mdns_off(), str(outside), record=True)
    # The same launch without an override, or with one under tmp_path, passes.
    _check_process(processes, root, line, mdns_off(), None, record=True)
    _check_process(processes, root, line, mdns_off(), str(adb), record=True)


def test_posix_spawn_path_outside_the_test_directory_is_blocked(tmp_path):
    adb = tmp_path / "adb"
    adb.write_bytes(b"")
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [],
            tmp_path.resolve(),
            [str(adb), "start-server"],
            None,
            "/bin/true",
            record=False,
        )


def test_other_ways_to_start_a_process_are_blocked(tmp_path):
    with refused(ProcessLaunchBlockedError):
        os.system("true")  # noqa: S605, S607
    with refused(ProcessLaunchBlockedError):
        os.execv(tmp_path / "absent", ["absent"])  # noqa: S606


@pytest.mark.skipif(not hasattr(os, "fork"), reason="os.fork is POSIX only")
def test_fork_is_blocked():
    with refused(ProcessLaunchBlockedError):
        posix_call(os, "fork")()


@pytest.mark.skipif(
    not hasattr(os, "posix_spawn"), reason="os.posix_spawn is POSIX only"
)
def test_posix_spawn_is_blocked():
    with refused(ProcessLaunchBlockedError):
        posix_call(os, "posix_spawn")("/bin/true", ["/bin/true"], {})


def test_no_event_is_missing_from_the_second_hook():
    # Written out once more: an event taken out above is not missed otherwise.
    assert {
        "os.exec",
        "os.fork",
        "os.forkpty",
        "os.posix_spawn",
        "os.spawn",
        "os.system",
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyaddr",
        "socket.gethostbyname",
        "socket.getnameinfo",
        "socket.sendmsg",
        "socket.sendto",
        "subprocess.Popen",
    } == _REAL_EVENTS


@pytest.mark.parametrize("event", sorted(_REAL_EVENTS))
def test_a_call_that_the_guard_lets_through_ends_here(monkeypatch, event):
    monkeypatch.setattr(_STATE, "connections", None)  # the guard does nothing now
    # The event alone, not the call: nothing happens if this hook is broken too.
    sys.audit(event)
    with (
        pytest.raises(ReachedTheSystemError, match=event),
        refused(NetworkAccessBlockedError),
    ):
        sys.audit(event)
    sys.audit(event)


def test_one_expected_refusal_inside_another_leaves_the_outer_one_on():
    with _ending_here():
        with _ending_here():
            pass
        assert _Backstop.thread == threading.get_ident()
    assert _Backstop.thread is None


def _only_empty_path() -> dict[str, str]:
    """Return an env that passes the ADB_MDNS check but whose PATH is empty.

    The guard fixture points PATH at an empty directory outside tmp_path, so
    even a launch the guard wrongly allowed could not run a real program.
    """
    path = os.environ["PATH"]
    assert not any(os.scandir(path))
    return mdns_off()


@pytest.fixture
def no_real_launch(monkeypatch):
    """Make sure that no negative test below can start a real program.

    On Windows, CreateProcessW searches the directory of python.exe before the
    current directory, so an adb.exe beside python.exe would run if the guard
    regressed. The guard's audit event fires before _winapi.CreateProcess is
    called, so a stub that refuses to launch turns such a regression into a
    test failure instead of a real launch. On POSIX nothing is needed: PATH is
    empty and the placeholders are not executable.
    """
    if sys.platform == "win32":

        def refuse(*_args, **_kwargs):
            message = "a blocked launch reached CreateProcess"
            raise AssertionError(message)

        monkeypatch.setattr("_winapi.CreateProcess", refuse)


@pytest.mark.parametrize("executable", ["adb", "./adb"])
@pytest.mark.usefixtures("no_real_launch")
def test_a_relative_executable_is_blocked_even_if_it_exists_in_the_cwd(
    monkeypatch, tmp_path, processes, executable
):
    # The command line names an absolute adb under tmp_path, but Popen would
    # search PATH (empty here) for the bare name, or resolve "./adb" to a
    # non-executable placeholder, so nothing can run.
    script, log = _adb_under(tmp_path)
    (tmp_path / "adb").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    with refused(ProcessLaunchBlockedError):
        subprocess.run(
            [str(script), "start-server"],
            executable=executable,
            check=False,
            env=_only_empty_path(),
        )
    assert processes == [[str(script), "start-server"]]
    assert log is None or not log.exists()


@pytest.mark.parametrize("program", ["adb", "./adb"])
@pytest.mark.usefixtures("no_real_launch")
def test_a_relative_argv0_is_blocked_even_if_it_exists_in_the_cwd(
    monkeypatch, tmp_path, processes, program
):
    _script, log = _adb_under(tmp_path)
    (tmp_path / "adb").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    with refused(ProcessLaunchBlockedError):
        subprocess.run(
            [program, "start-server"],
            check=False,
            env=_only_empty_path(),
        )
    assert processes == [[program, "start-server"]]
    assert log is None or not log.exists()


@pytest.mark.parametrize("relative", ["adb", "./adb", "tools/adb"])
@pytest.mark.parametrize("as_executable", [False, True])
@pytest.mark.usefixtures("no_real_launch")
def test_a_relative_program_with_a_popen_cwd_inside_tmp_path_is_blocked(
    monkeypatch, tmp_path, processes, relative, as_executable
):
    # From the test's cwd (tmp_path) the relative name points at a placeholder
    # under tmp_path, but Popen resolves it against cwd=sub, where nothing
    # exists. A guard that resolved it against the test's cwd would allow it.
    script, log = _adb_under(tmp_path)
    (tmp_path / "adb").write_bytes(b"")
    (tmp_path / "tools").mkdir(exist_ok=True)
    (tmp_path / "tools" / "adb").write_bytes(b"")
    sub = tmp_path / "sub"
    sub.mkdir()
    monkeypatch.chdir(tmp_path)
    argv = [str(script) if as_executable else relative, "start-server"]
    with refused(ProcessLaunchBlockedError):
        subprocess.run(
            argv,
            executable=relative if as_executable else None,
            cwd=sub,
            check=False,
            env=_only_empty_path(),
        )
    assert processes == [argv]
    assert log is None or not log.exists()


@pytest.mark.skipif(
    not hasattr(os, "posix_spawn"), reason="os.posix_spawn is POSIX only"
)
@pytest.mark.parametrize("name", ["posix_spawn", "posix_spawnp"])
@pytest.mark.parametrize("relative", ["adb", "./adb", "tools/adb"])
def test_posix_spawn_with_a_relative_program_is_blocked(
    monkeypatch, tmp_path, name, relative
):
    # A non-executable placeholder: nothing can run even if the guard failed.
    (tmp_path / "tools").mkdir(exist_ok=True)
    (tmp_path / "adb").write_bytes(b"")
    (tmp_path / "tools" / "adb").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    for path, argv in (
        (relative, [str(tmp_path / "adb"), "start-server"]),
        (str(tmp_path / "adb"), [relative, "start-server"]),
    ):
        with refused(ProcessLaunchBlockedError):
            posix_call(os, name)(path, argv, _only_empty_path())


@pytest.mark.parametrize(
    "convert", [str, os.fsencode, Path], ids=["str", "bytes", "path"]
)
@pytest.mark.parametrize(
    "relative", ["adb", "./adb", "tools/adb", "tools/../adb", "../adb"]
)
def test_check_process_blocks_relative_programs(
    monkeypatch, tmp_path, convert, relative
):
    adb = tmp_path / "adb"
    adb.write_bytes(b"")
    root = tmp_path.resolve()
    monkeypatch.chdir(tmp_path)
    command = [str(adb), "start-server"]
    # A relative executable, with an absolute argv[0].
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [], root, command, {"ADB_MDNS": "0"}, convert(relative), record=True
        )
    # A relative argv[0] of the same type (Popen passes it unconverted).
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [],
            root,
            [convert(relative), "start-server"],
            {"ADB_MDNS": "0"},
            record=True,
        )
    # The absolute form of the same executable is still allowed.
    _check_process([], root, command, {"ADB_MDNS": "0"}, convert(str(adb)), record=True)


@pytest.mark.parametrize("relative", ["adb", "./adb", "adb.exe", "bin/adb.exe"])
def test_check_process_blocks_relative_programs_in_a_windows_command_line(
    monkeypatch, tmp_path, relative
):
    monkeypatch.setattr(sys, "platform", "win32")
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    root = tmp_path.resolve()
    monkeypatch.chdir(tmp_path)
    line = subprocess.list2cmdline([relative, "start-server"])
    with refused(ProcessLaunchBlockedError):
        _check_process([], root, line, {"ADB_MDNS": "0"}, None, record=True)
    with refused(ProcessLaunchBlockedError):
        _check_process([], root, line, {"ADB_MDNS": "0"}, relative, record=True)
    absolute_line = subprocess.list2cmdline([str(adb), "start-server"])
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [], root, absolute_line, {"ADB_MDNS": "0"}, relative, record=True
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path forms")
@pytest.mark.parametrize("form", ["root_relative", "drive_relative"])
def test_check_process_blocks_windows_relative_path_forms(monkeypatch, tmp_path, form):
    # pathlib treats both forms as not absolute on Windows.
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    root = tmp_path.resolve()
    # Resolving against the current directory must not make the forms look
    # like paths under tmp_path, so work from inside it.
    monkeypatch.chdir(tmp_path)
    if form == "root_relative":
        relative = str(tmp_path)[len(tmp_path.drive) :] + "\\adb.exe"
    else:
        relative = tmp_path.drive + "adb.exe"
    line = subprocess.list2cmdline([relative, "start-server"])
    with refused(ProcessLaunchBlockedError):
        _check_process([], root, line, {"ADB_MDNS": "0"}, None, record=True)
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [], root, [relative, "start-server"], {"ADB_MDNS": "0"}, record=True
        )
    with refused(ProcessLaunchBlockedError):
        _check_process(
            [],
            root,
            [str(adb), "start-server"],
            {"ADB_MDNS": "0"},
            relative,
            record=True,
        )


# --- the /bin/sh launch of `local_sh` ---

SCRIPT = "echo uiprobe-guard-check"
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="runs /bin/sh")


@POSIX_ONLY
def test_local_sh_runs_only_the_registered_script(local_sh, processes):
    command = local_sh.allow(SCRIPT)
    done = subprocess.run(
        command,
        env={"PATH": str(local_sh.directory)},
        capture_output=True,
        check=True,
    )
    assert done.stdout == b"uiprobe-guard-check\n"
    assert processes == [command]


def _blocked(command: list[str], env: dict[str, str] | None) -> None:
    with refused(ProcessLaunchBlockedError):
        subprocess.run(command, env=env, capture_output=True, check=False)


@POSIX_ONLY
def test_local_sh_blocks_a_script_that_was_not_registered(local_sh):
    env = {"PATH": str(local_sh.directory)}
    _blocked(["/bin/sh", "-c", SCRIPT], env)  # nothing registered yet
    local_sh.allow(SCRIPT)
    _blocked(["/bin/sh", "-c", SCRIPT + " >/dev/null"], env)
    _blocked(["/bin/sh", "-c", SCRIPT, "extra"], env)
    _blocked(["/bin/sh", SCRIPT], env)
    _blocked(["/bin/bash", "-c", SCRIPT], env)


@POSIX_ONLY
@pytest.mark.parametrize(
    "env",
    [
        None,
        {},
        {"PATH": "/usr/bin:/bin"},
        {"PATH": "LOCAL", "HOME": "/"},
    ],
)
def test_local_sh_blocks_another_environment(local_sh, env):
    command = local_sh.allow(SCRIPT)
    if env is not None and env.get("PATH") == "LOCAL":
        env = {**env, "PATH": str(local_sh.directory)}
    _blocked(command, env)


@POSIX_ONLY
@pytest.mark.skipif(not hasattr(os, "posix_spawn"), reason="POSIX only")
def test_local_sh_checks_the_environment_of_posix_spawn(local_sh):
    command = local_sh.allow(SCRIPT)
    spawn = posix_call(os, "posix_spawn")
    with refused(ProcessLaunchBlockedError):
        spawn("/bin/sh", command, {"PATH": "/usr/bin:/bin"})
    with refused(ProcessLaunchBlockedError):
        spawn("/bin/sh", ["/bin/sh", "-c", "true"], {"PATH": str(local_sh.directory)})
    pid = spawn("/bin/sh", command, {"PATH": str(local_sh.directory)})
    waited = posix_call(os, "waitpid")(pid, 0)
    assert isinstance(waited, tuple)
    assert waited[1] == 0


def test_without_local_sh_the_shell_stays_blocked():
    _blocked(["/bin/sh", "-c", SCRIPT], {"PATH": "/usr/bin:/bin"})
