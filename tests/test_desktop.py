"""Tests for `uicrawl.desktop`: the exact command per system, the notes, and
that the text reaches the tool only as an argument or (on Windows) in the
child's environment. A fake `run` stands in for the process: none starts."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from uicrawl import desktop

if TYPE_CHECKING:
    from collections.abc import Callable

WORDS = "the keyboard did not go away"
TEXT = "the crawl stopped and needs a person: the keyboard did not go away"
ROOT = "C:\\Windows"
POWERSHELL = "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
# The script, written out: a change to it must show here.
SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "$null = [Windows.UI.Notifications.ToastNotificationManager,"
    " Windows.UI.Notifications, ContentType = WindowsRuntime]; "
    "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
    "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
    "$lines = $xml.GetElementsByTagName('text'); "
    "$null = $lines.Item(0).AppendChild("
    "$xml.CreateTextNode($env:UIPROBE_NOTIFY_TITLE)); "
    "$null = $lines.Item(1).AppendChild("
    "$xml.CreateTextNode($env:UIPROBE_NOTIFY_TEXT)); "
    "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
    "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'"
    ").Show($toast)"
)
ENVIRON = {
    "linux": {"PATH": "/usr/local/bin:/usr/bin", "DISPLAY": ":0"},
    "darwin": {"PATH": "/usr/bin"},
    "win32": {"SystemRoot": ROOT, "PATH": "C:\\Tools"},
}
PROGRAM = {
    "linux": "/usr/bin/notify-send",
    "darwin": "/usr/bin/osascript",
    "win32": POWERSHELL,
}
TOOL = {"linux": "notify-send", "darwin": "osascript", "win32": "powershell.exe"}
ARGV = {
    "linux": ["/usr/bin/notify-send", "--", "uicrawl", TEXT],
    "darwin": [
        "/usr/bin/osascript",
        "-e",
        "on run argv",
        "-e",
        "display notification (item 2 of argv) with title (item 1 of argv)",
        "-e",
        "end run",
        "uicrawl",
        TEXT,
    ],
    "win32": [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
}
SYSTEMS = sorted(ARGV)


class FakeRun:
    """Records each call; answers with `returncode` or raises `raises`."""

    def __init__(self, returncode: int = 0, raises: BaseException | None = None):
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self.returncode = returncode
        self.raises = raises

    def __call__(
        self, argv: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kwargs))
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(argv, self.returncode)


def only(path: str) -> Callable[[str], bool]:
    return lambda candidate: candidate == path


def notify(
    system: str, run: FakeRun, *, is_program: Callable[[str], bool] | None = None
) -> str | None:
    return desktop.notify(
        WORDS,
        platform=system,
        environ=ENVIRON[system],
        is_program=is_program or only(PROGRAM[system]),
        run=run,
    )


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_command_of_each_system(system):
    run = FakeRun()
    assert notify(system, run) is None
    [(argv, kwargs)] = run.calls
    assert argv == ARGV[system]
    assert kwargs == {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": kwargs["env"],
        "timeout": 10,
        "check": False,
    }  # no shell, output thrown away


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_the_environment_is_passed_on_unchanged(system):
    run = FakeRun()
    notify(system, run)
    assert run.calls[0][1]["env"] == ENVIRON[system]


def test_windows_gets_the_text_only_in_the_environment():
    run = FakeRun()
    notify("win32", run)
    [(argv, kwargs)] = run.calls
    assert desktop.WINDOWS_SCRIPT == SCRIPT
    assert '"' not in SCRIPT
    assert not any(WORDS in part for part in argv)
    assert kwargs["env"] == {
        **ENVIRON["win32"],
        "UIPROBE_NOTIFY_TITLE": "uicrawl",
        "UIPROBE_NOTIFY_TEXT": TEXT,
    }


def test_notify_send_is_looked_up_only_in_absolute_folders():
    run = FakeRun()
    environ = {"PATH": ":.:bin:/opt/x/:/usr/bin"}
    seen: list[str] = []

    def is_program(path: str) -> bool:
        seen.append(path)
        return True

    got = desktop.notify(
        WORDS, platform="linux", environ=environ, is_program=is_program, run=run
    )
    assert got is None
    assert seen == ["/opt/x/notify-send"]  # the first absolute folder that has it
    assert run.calls[0][0][0] == "/opt/x/notify-send"


@pytest.mark.parametrize("system", SYSTEMS)
def test_a_missing_tool_is_a_note_and_nothing_runs(system):
    run = FakeRun()
    got = notify(system, run, is_program=lambda _path: False)
    assert got == (
        f"note: no desktop notification was shown ({TOOL[system]} was not found)"
    )
    assert run.calls == []


@pytest.mark.parametrize(
    "root",
    [
        "",
        ".",
        "Windows",
        "C:",  # the current folder of drive C
        "C:Windows",
        "\\Windows",
        "\\\\server\\share",
        "//server/share",
        "\\\\?\\C:\\Windows",
    ],
)
def test_windows_needs_a_local_absolute_systemroot(root):
    run = FakeRun()
    probed: list[str] = []

    def is_program(path: str) -> bool:
        probed.append(path)
        return True

    environ = {"SystemRoot": root} if root else {}
    got = desktop.notify(
        WORDS, platform="win32", environ=environ, is_program=is_program, run=run
    )
    assert got == (
        "note: no desktop notification was shown (powershell.exe was not found)"
    )
    assert (probed, run.calls) == ([], [])  # nothing probed, nothing started


@pytest.mark.parametrize(
    ("root", "program"),
    [
        ("C:\\Windows", POWERSHELL),
        ("C:\\Windows\\", POWERSHELL),
        ("d:/Win", "d:/Win\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"),
    ],
)
def test_windows_takes_a_local_absolute_systemroot(root, program):
    run = FakeRun()
    got = desktop.notify(
        WORDS,
        platform="win32",
        environ={"SystemRoot": root},
        is_program=only(program),
        run=run,
    )
    assert got is None
    assert run.calls[0][0][0] == program


def _unsearchable(*folders: str) -> Callable[[str], bool]:
    """A probe that cannot search `folders` and finds the program elsewhere."""

    def is_program(path: str) -> bool:
        if path.startswith(folders):
            raise PermissionError(13, "Permission denied", path)
        return True

    return is_program


def test_a_candidate_that_cannot_be_probed_is_skipped():
    run = FakeRun()
    got = desktop.notify(
        WORDS,
        platform="linux",
        environ={"PATH": "/locked:/usr/bin"},
        is_program=_unsearchable("/locked/"),
        run=run,
    )
    assert got is None
    assert run.calls[0][0][0] == "/usr/bin/notify-send"


@pytest.mark.parametrize("system", SYSTEMS)
def test_a_probe_error_everywhere_is_not_found(system):
    run = FakeRun()
    got = notify(system, run, is_program=_unsearchable("/", "C:"))
    assert got == (
        f"note: no desktop notification was shown ({TOOL[system]} was not found)"
    )
    assert run.calls == []


@pytest.mark.parametrize("system", ["freebsd14", "cygwin", "aix"])
def test_another_system_is_a_note_and_nothing_runs(system):
    run = FakeRun()
    got = desktop.notify(
        WORDS, platform=system, environ={}, is_program=lambda _path: True, run=run
    )
    assert got == (
        "note: no desktop notification was shown"
        " (no desktop notification tool on this system)"
    )
    assert run.calls == []


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize(
    ("run", "why"),
    [
        (FakeRun(returncode=1), "{tool} failed"),
        (FakeRun(raises=PermissionError(13, "denied")), "{tool} failed"),
        (FakeRun(raises=FileNotFoundError(2, "gone")), "{tool} failed"),
        (
            FakeRun(raises=subprocess.TimeoutExpired(["x"], 10)),
            "{tool} did not finish within 10 seconds",
        ),
    ],
    ids=["exit_status", "oserror", "gone_since_lookup", "timeout"],
)
def test_a_failure_is_a_note(system, run, why):
    run.calls.clear()
    got = notify(system, run)
    reason = why.format(tool=TOOL[system])
    assert got == f"note: the desktop notification may not have been shown ({reason})"
    assert len(run.calls) == 1  # never retried


def test_ctrl_c_is_left_to_the_caller():
    run = FakeRun(raises=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        notify("linux", run)
