"""The ``--config`` path of a settings file on the command line.

`uidrive key` and `uicrawl crawl` both take ``--config PATH``: a path in the
folder form is refused the same way, and a path is shown in a printed hint
only when it needs no shell quoting. A refused path raises `SettingsError`
(a `ValueError`), which every command line reports as a usage error. It is
not part of a command line package, so that no command line imports
another's.
"""

from __future__ import annotations

import os
import re
import sys

from uidrive.settingsfile import SettingsError, _folder_form_base, _shown

_PLAIN_PATH_RE = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./-]*")


# On Windows a backslash and a colon need no quoting in cmd or PowerShell, so a
# drive path such as C:\Users\me\uiprobe.toml is named as it is.
_PLAIN_WINDOWS_PATH_RE = re.compile(r"[A-Za-z0-9_./\\:][A-Za-z0-9_./\\:-]*")


# A drive with nothing after it: ``C:`` is the current folder on that drive, not
# its root ``C:\``.
_BARE_DRIVE_RE = re.compile(r"[A-Za-z]:")


_ON_WINDOWS = sys.platform == "win32"


def _is_missing(path: str) -> bool:
    """Tell whether nothing is at `path`; a broken link or entry counts as there.

    The path is looked up as given, not normalised by `Path` (which drops a
    trailing ``/.``), so ``rules.toml/.`` after a file is missing, as the
    settings reader, which opens it as given, would find it.
    """
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False  # let the reader name the problem
    return False


def _check_config_path(path: str | None) -> None:
    """Refuse a ``--config`` value that ends with a path separator or ``/.``.

    A folder-like name such as ``rules.toml/`` or ``rules.toml/.`` would
    otherwise lose its ending when turned into a path and name the file
    ``rules.toml``. The message names the file itself, never an init command
    for the folder form. A root (``/``, or ``C:\\`` on Windows) has no file to
    name.
    """
    if path is None:
        return
    file = _folder_form_base(path)
    if file is None:
        return
    msg = (
        f"--config {_shown(path)}: a settings file path cannot end with a path"
        ' separator or "/." (that is the folder form of a path)'
    )
    if file and not (_ON_WINDOWS and _BARE_DRIVE_RE.fullmatch(file)):
        hint = _hint_path(file)
        if hint == "PATH":
            hint = "PATH, the same path without that ending"
        msg += f"; to use the file, give --config {hint}"
    raise SettingsError(msg)


def _hint_path(path: str) -> str:
    """Return `path` for a printed hint; one that needs shell quoting gives PATH."""
    pattern = _PLAIN_WINDOWS_PATH_RE if _ON_WINDOWS else _PLAIN_PATH_RE
    if pattern.fullmatch(str(path)) is None:
        return "PATH"
    return path
