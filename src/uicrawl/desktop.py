"""The desktop notification of ``uiprobe crawl --press --notify-desktop``.

When a pressing run stops and needs a person, and only when asked, the CLI
shows one notification on the PC through a notification tool: the title
``uiprobe`` and the text ``the crawl stopped and needs a person: <words>``,
where the words are the fixed words of `uiprobe.crawl_driver.person`. No
package, serial, path or text of the app goes into it: a notification shows
over other windows, can show on a locked screen and stays in the system's
history.

This is the one place besides adb.py that starts a process. The tool gets an
argument list, never a shell, and 10 seconds; its output is thrown away.

- Linux: ``notify-send -- uiprobe TEXT``, with the first ``notify-send``
  found in an absolute folder of ``PATH`` (the user's own choice of tool).
- macOS: ``/usr/bin/osascript`` with a fixed AppleScript that takes the title
  and the text as its arguments (``on run argv``), so the text is never
  script.
- Windows: Windows PowerShell 5.1 (under ``%SystemRoot%``, only when that is
  a drive path such as ``C:\\Windows``; PowerShell 7 lacks the WinRT types)
  with the fixed script `WINDOWS_SCRIPT`, which reads the title and the text from two
  variables set only in the child's environment, so the text is never quoted
  into a command line.

Only the Windows form has been tried: once, on one Windows 11 PC, where it
exited 0 and the toast was in the notification center's history. The Linux
and macOS forms come from the tools' documentation as remembered.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

TITLE: Final = "uiprobe"
TIMEOUT_SECONDS: Final = 10

OSASCRIPT: Final = "/usr/bin/osascript"
_OSASCRIPT_LINES: Final = (
    "on run argv",
    "display notification (item 2 of argv) with title (item 1 of argv)",
    "end run",
)

# Windows PowerShell 5.1, below %SystemRoot%, which must be a drive path (a
# drive letter, then a separator): a relative one would find a program in the
# folder the crawl was started from, a UNC one probe a network share. Whether
# the drive itself is local is not checked.
_LOCAL_ROOT: Final = re.compile(r"[A-Za-z]:[\\/]")
_POWERSHELL_UNDER_ROOT: Final = "\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
TITLE_VARIABLE: Final = "UIPROBE_NOTIFY_TITLE"
TEXT_VARIABLE: Final = "UIPROBE_NOTIFY_TEXT"

# The fixed PowerShell script: one statement per line, joined with "; " into
# one argument. The title and the text come only from the two variables above;
# the script has no double quote, so the command line escapes nothing in it.
# A toast needs the AppUserModelID of an app that Windows knows: the script
# uses the one of Windows PowerShell's own Start menu entry
# ({1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe),
# so uiprobe registers nothing (tried once on Windows 11, see above).
_WINDOWS_LINES: Final = (
    "$ErrorActionPreference = 'Stop'",
    "$null = [Windows.UI.Notifications.ToastNotificationManager,"
    " Windows.UI.Notifications, ContentType = WindowsRuntime]",
    "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
    "[Windows.UI.Notifications.ToastTemplateType]::ToastText02)",
    "$lines = $xml.GetElementsByTagName('text')",
    "$null = $lines.Item(0).AppendChild("
    "$xml.CreateTextNode($env:UIPROBE_NOTIFY_TITLE))",
    "$null = $lines.Item(1).AppendChild($xml.CreateTextNode($env:UIPROBE_NOTIFY_TEXT))",
    "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)",
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
    "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'"
    ").Show($toast)",
)
WINDOWS_SCRIPT: Final = "; ".join(_WINDOWS_LINES)

_NO_TOOL: Final = "no desktop notification tool on this system"


def _is_program(path: str) -> bool:
    return Path(path).is_file() and os.access(path, os.X_OK)


def notify(
    words: str,
    *,
    platform: str = sys.platform,
    environ: Mapping[str, str] = os.environ,
    is_program: Callable[[str], bool] = _is_program,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> str | None:
    """Show that the crawl stopped and needs a person (`words`: why).

    Return None when the tool reported success, else the note to print. A
    file that cannot be probed is not the tool; any other OSError is a failed
    tool, so the crawl's result is never replaced. Nothing is retried. Ctrl+C
    is not caught: `run` stops the tool and the caller decides. `platform`,
    `environ`, `is_program` (whether a path is a file that can run) and `run`
    are there for the tests.
    """
    text = f"the crawl stopped and needs a person: {words}"
    found = _find(platform, environ, is_program)
    if found is None:
        return _note(_NO_TOOL)
    name, path = found
    if path is None:
        return _note(f"{name} was not found")
    env = dict(environ)
    if platform == "win32":
        argv = [path, "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SCRIPT]
        env |= {TITLE_VARIABLE: TITLE, TEXT_VARIABLE: text}
    elif platform == "darwin":
        argv = [path, *_osascript_options(), TITLE, text]
    else:
        argv = [path, "--", TITLE, text]
    try:
        done = run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _maybe(f"{name} did not finish within {TIMEOUT_SECONDS} seconds")
    except OSError:
        return _maybe(f"{name} failed")
    return None if done.returncode == 0 else _maybe(f"{name} failed")


def _note(why: str) -> str:
    """The note when no tool was started."""
    return f"note: no desktop notification was shown ({why})"


def _maybe(why: str) -> str:
    """The note when the tool was started (or tried) and did not report
    success: it may have shown the notification all the same."""
    return f"note: the desktop notification may not have been shown ({why})"


def _probe(is_program: Callable[[str], bool], path: str) -> bool:
    """`is_program(path)`, with a path that cannot be probed (a folder that
    cannot be searched, for example) taken as not the tool."""
    try:
        return is_program(path)
    except OSError:
        return False


def _osascript_options() -> list[str]:
    return [part for line in _OSASCRIPT_LINES for part in ("-e", line)]


def _find(
    platform: str, environ: Mapping[str, str], is_program: Callable[[str], bool]
) -> tuple[str, str | None] | None:
    """The tool's name and its path (None: not found), or None when the
    system has no tool this module knows."""
    if platform == "linux":
        return "notify-send", _on_path("notify-send", environ, is_program)
    if platform == "darwin":
        return "osascript", OSASCRIPT if _probe(is_program, OSASCRIPT) else None
    if platform == "win32":
        root = environ.get("SystemRoot", "")
        if not _LOCAL_ROOT.match(root):
            return "powershell.exe", None
        path = root.rstrip("\\/") + _POWERSHELL_UNDER_ROOT
        return "powershell.exe", path if _probe(is_program, path) else None
    return None


def _on_path(
    name: str, environ: Mapping[str, str], is_program: Callable[[str], bool]
) -> str | None:
    """The first `name` in the folders of ``PATH``. A folder that is not
    absolute (an empty entry, ``.``) is skipped: it would find a program in
    whatever folder the crawl was started from."""
    for folder in environ.get("PATH", "").split(":"):
        if folder.startswith("/"):
            path = folder.rstrip("/") + "/" + name
            if _probe(is_program, path):
                return path
    return None
