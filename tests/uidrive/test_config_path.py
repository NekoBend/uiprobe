"""Tests for the `--config` path rules in `uidrive.configpath`.

They cover the missing-path test, the refusal of a folder-like path and the
shell-safe path shown in a hint, under the POSIX and the Windows rules.
"""

from __future__ import annotations

import errno
import sys
from typing import TYPE_CHECKING

import pytest

from uidrive import configpath
from uidrive.configpath import _check_config_path, _hint_path, _is_missing
from uidrive.settingsfile import SettingsError

if TYPE_CHECKING:
    import os

NO_LINKS = pytest.mark.skipif(
    sys.platform == "win32", reason="creating symbolic links needs a privilege"
)
ENDING = (
    'a settings file path cannot end with a path separator or "/."'
    " (that is the folder form of a path)"
)


def use_rules(monkeypatch: pytest.MonkeyPatch, *, windows: bool) -> None:
    """Make the module and the path scan follow the Windows or POSIX rules."""
    monkeypatch.setattr(configpath, "_ON_WINDOWS", windows)
    monkeypatch.setattr(sys, "platform", "win32" if windows else "linux")


def refused(path: str) -> str:
    with pytest.raises(SettingsError) as info:
        _check_config_path(path)
    assert isinstance(info.value, ValueError)
    return str(info.value)


# -- _is_missing --------------------------------------------------------------


def test_a_path_with_nothing_there_is_missing(tmp_path):
    assert _is_missing(str(tmp_path / "none.toml")) is True
    assert _is_missing(str(tmp_path / "no" / "such" / "folder.toml")) is True


def test_a_file_or_folder_is_not_missing(tmp_path):
    (tmp_path / "x.toml").write_text("")
    assert _is_missing(str(tmp_path / "x.toml")) is False
    assert _is_missing(str(tmp_path)) is False


@NO_LINKS
def test_a_broken_link_counts_as_there(tmp_path):
    link = tmp_path / "link.toml"
    link.symlink_to(tmp_path / "gone.toml")
    assert _is_missing(str(link)) is False


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX path lookup")
def test_a_dot_after_a_file_is_looked_up_as_given(tmp_path):
    (tmp_path / "x.toml").write_text("")
    assert _is_missing(f"{tmp_path}/x.toml/.") is True
    assert _is_missing(f"{tmp_path}/x.toml/") is True
    assert _is_missing(f"{tmp_path}/./") is False


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(errno.ENOENT, "nothing"),
        NotADirectoryError(errno.ENOTDIR, "below a file"),
    ],
)
def test_a_lookup_that_finds_nothing_is_missing(monkeypatch, error):
    def lstat(_path: str) -> os.stat_result:
        raise error

    monkeypatch.setattr(configpath.os, "lstat", lstat)
    assert _is_missing("x.toml") is True


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(errno.EACCES, "denied"),
        OSError(errno.ELOOP, "too many links"),
        OSError(errno.EIO, "input/output error"),
        ValueError("embedded null byte"),
    ],
)
def test_a_lookup_that_fails_for_another_reason_is_not_missing(monkeypatch, error):
    def lstat(_path: str) -> os.stat_result:
        raise error

    monkeypatch.setattr(configpath.os, "lstat", lstat)
    assert _is_missing("x.toml") is False


def test_a_path_with_nul_is_not_missing():
    assert _is_missing("a\x00b.toml") is False


def test_the_path_is_looked_up_exactly_as_given(monkeypatch):
    seen: list[object] = []

    def lstat(path: object) -> os.stat_result:
        seen.append(path)
        raise FileNotFoundError

    monkeypatch.setattr(configpath.os, "lstat", lstat)
    _is_missing("dir/./x.toml/.")
    assert seen == ["dir/./x.toml/."]


# -- _check_config_path -------------------------------------------------------


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize(
    "path", [None, "", "rules.toml", "dir/rules.toml", ".", "..", "a/..", "a/.b"]
)
def test_a_path_that_is_not_folder_like_is_accepted(monkeypatch, windows, path):
    use_rules(monkeypatch, windows=windows)
    assert _check_config_path(path) is None


@pytest.mark.parametrize(
    ("path", "hint"),
    [
        ("rules.toml/", "rules.toml"),
        ("rules.toml//", "rules.toml"),
        ("rules.toml/.", "rules.toml"),
        ("rules.toml/./", "rules.toml"),
        ("sub/my.toml/", "sub/my.toml"),
        ("/etc/x.toml/", "/etc/x.toml"),
        ("./", "."),
    ],
)
def test_a_folder_form_is_refused_with_the_file_in_the_hint_on_posix(
    monkeypatch, path, hint
):
    use_rules(monkeypatch, windows=False)
    assert (
        refused(path)
        == f"--config {path}: {ENDING}; to use the file, give --config {hint}"
    )


@pytest.mark.parametrize(
    "path", ["my rules.toml/", "-x.toml/", "a'b.toml/.", "~/x.toml/", "$HOME/x/"]
)
def test_a_folder_form_that_needs_quoting_gets_the_placeholder(monkeypatch, path):
    use_rules(monkeypatch, windows=False)
    assert refused(path) == (
        f"--config {path}: {ENDING}; to use the file,"
        " give --config PATH, the same path without that ending"
    )


@pytest.mark.parametrize("path", ["/", "//", "/.", "/./"])
def test_a_path_of_only_separators_has_no_file_to_name(monkeypatch, path):
    use_rules(monkeypatch, windows=False)
    assert refused(path) == f"--config {path}: {ENDING}"


@pytest.mark.parametrize("path", ["C:\\", "c:/", "C:\\\\", "C:\\.", "C:/./"])
def test_a_drive_root_has_no_file_to_name_on_windows(monkeypatch, path):
    # Without its ending it would be "C:", the current folder on that drive.
    use_rules(monkeypatch, windows=True)
    assert refused(path) == f"--config {path}: {ENDING}"


def test_a_name_that_looks_like_a_drive_is_a_file_on_posix(monkeypatch):
    use_rules(monkeypatch, windows=False)
    assert refused("C:/") == (
        f"--config C:/: {ENDING}; to use the file,"
        " give --config PATH, the same path without that ending"
    )


def test_the_refused_path_is_shown_escaped(monkeypatch):
    use_rules(monkeypatch, windows=False)
    assert refused("a\x1bb/") == (
        f"--config a\\x1bb/: {ENDING}; to use the file,"
        " give --config PATH, the same path without that ending"
    )
    assert "\x1b" not in refused("\x1b/")


@pytest.mark.parametrize(
    ("path", "hint"),
    [
        ("C:\\Users\\me\\uiprobe.toml\\", "C:\\Users\\me\\uiprobe.toml"),
        ("C:\\Users\\me\\uiprobe.toml\\.", "C:\\Users\\me\\uiprobe.toml"),
        ("C:\\Users\\me\\uiprobe.toml/.\\", "C:\\Users\\me\\uiprobe.toml"),
        ("sub\\my.toml\\", "sub\\my.toml"),
        ("rules.toml/", "rules.toml"),
    ],
)
def test_a_folder_form_is_refused_on_windows_with_backslashes_too(
    monkeypatch, path, hint
):
    use_rules(monkeypatch, windows=True)
    assert (
        refused(path)
        == f"--config {path}: {ENDING}; to use the file, give --config {hint}"
    )


def test_a_windows_folder_form_that_needs_quoting_gets_the_placeholder(monkeypatch):
    use_rules(monkeypatch, windows=True)
    path = "C:\\Program Files\\x.toml\\"
    assert refused(path) == (
        f"--config {path}: {ENDING}; to use the file,"
        " give --config PATH, the same path without that ending"
    )


@pytest.mark.parametrize("path", ["C:\\x.toml\\", "a\\", "a\\."])
def test_a_trailing_backslash_is_not_a_folder_form_on_posix(monkeypatch, path):
    use_rules(monkeypatch, windows=False)
    assert _check_config_path(path) is None


# -- _hint_path ---------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["rules.toml", "a/b.toml", "./x", "/abs/x", "a-b", "a_b.c", "A9", "x-", "."],
)
def test_a_plain_path_is_named_as_it_is_on_posix(monkeypatch, path):
    monkeypatch.setattr(configpath, "_ON_WINDOWS", False)
    assert _hint_path(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "",
        "-x.toml",
        "my rules.toml",
        "a'b",
        'a"b',
        "~/x",
        "$x",
        "a;b",
        "a*",
        "a\nb",
        "a\n",
        "\u00e9.toml",
        "C:\\x.toml",
        "C:/x.toml",
        "a\\b",
        "a:b",
    ],
)
def test_a_path_needing_quoting_is_not_named_on_posix(monkeypatch, path):
    monkeypatch.setattr(configpath, "_ON_WINDOWS", False)
    assert _hint_path(path) == "PATH"


@pytest.mark.parametrize(
    "path",
    [
        "C:\\Users\\me\\uiprobe.toml",
        "C:/x.toml",
        "sub\\my.toml",
        "a:b-c",
        "\\\\server\\share\\x",
        "rules.toml",
        ".\\x",
    ],
)
def test_a_plain_path_is_named_as_it_is_on_windows(monkeypatch, path):
    monkeypatch.setattr(configpath, "_ON_WINDOWS", True)
    assert _hint_path(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "",
        "-x.toml",
        "C:\\Program Files\\x.toml",
        "a'b",
        "~\\x",
        "%HOME%\\x",
        "a;b",
        "a\nb",
        "\u00e9.toml",
    ],
)
def test_a_path_needing_quoting_is_not_named_on_windows(monkeypatch, path):
    monkeypatch.setattr(configpath, "_ON_WINDOWS", True)
    assert _hint_path(path) == "PATH"


def test_a_hint_is_judged_whole_not_by_a_part_of_it(monkeypatch):
    monkeypatch.setattr(configpath, "_ON_WINDOWS", False)
    assert _hint_path("ok/ then space") == "PATH"
    monkeypatch.setattr(configpath, "_ON_WINDOWS", True)
    assert _hint_path("C:\\ok then space") == "PATH"
