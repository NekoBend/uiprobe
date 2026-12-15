"""``uidrive key`` with a settings file: which file is used and what it refuses.

A key that is refused, and a settings file that cannot be used, end the
command before the adb server is contacted.
"""

from __future__ import annotations

import json
import sys
import tomllib
from typing import TYPE_CHECKING

import pytest

from tests.fake_device import El, FakeAndroid, Screen
from uidrive.cli import run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"

SCREEN = Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="Hello"),))

# Refuses KEYCODE_F1 and the keys that start with KEYCODE_MEDIA_ or
# KEYCODE_NUMPAD_, and allows KEYCODE_VOLUME_UP and KEYCODE_STEM_1, which are
# refused without a settings file.
SETTINGS = """\
format_version = 1
defaults_version = 16

[keys]
refuse = ["KEYCODE_F1", "KEYCODE_MEDIA_STOP"]
refuse_prefixes = ["KEYCODE_MEDIA_", "KEYCODE_NUMPAD_"]
"""

# Refuses KEYCODE_F2 and nothing else but the fixed keys.
OTHER_SETTINGS = """\
format_version = 1
defaults_version = 16

[keys]
refuse = ["KEYCODE_F2"]
refuse_prefixes = []
"""


def whole_device(code: str) -> str:
    return (
        f"{code} acts on the whole device, not on the app in front; "
        "uidrive does not send it"
    )


def listed(code: str, source: str) -> str:
    return f"{code} is refused by {source}; remove it there to send it"


class Cli:
    """Runs ``uidrive key`` against the fake device and checks the outcome."""

    def __init__(
        self,
        capsys: pytest.CaptureFixture[str],
        fake_adb: FakeAdbServer,
        connections: list[tuple[object, ...]],
    ) -> None:
        self.capsys = capsys
        self.fake_adb = fake_adb
        self.connections = connections

    def key(self, *argv: str) -> tuple[int, str, str]:
        """Run the command; return the exit code, stdout and stderr."""
        code = run(["--adb-server", self.fake_adb.address, "key", *argv])
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err

    def sends(self, code: str, *argv: str, warnings: str = "") -> None:
        """Check that the command presses the key `code`, once."""
        before = len(self.fake_adb.commands)
        assert self.key(*argv) == (0, f"pressed key {code}\n", warnings)
        assert self.fake_adb.commands[before:] == [
            (SERIAL, "shell", f"input keyevent {code}; echo uiprobe-exit:$?")
        ]

    def fails(self, message: str, *argv: str, warnings: str = "") -> None:
        """Check the usage error `message`, as text and as JSON, and that the
        adb server was not contacted."""
        before = list(self.connections)
        expected_err = f"{warnings}uidrive: error: {message}\n"
        assert self.key(*argv) == (2, "", expected_err)
        code, out, err = self.key(*argv, "--json")
        assert (code, err) == (2, warnings)
        assert json.loads(out) == {
            "schema": "uiprobe.error/1",
            "error": {"code": "usage_error", "message": message},
        }
        assert self.connections == before


@pytest.fixture
def cli(
    capsys: pytest.CaptureFixture[str],
    fake_adb: FakeAdbServer,
    connections: list[tuple[object, ...]],
) -> Cli:
    FakeAndroid(fake_adb, SERIAL, (SCREEN,), start="main")
    return Cli(capsys, fake_adb, connections)


@pytest.fixture(autouse=True)
def write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """Run in an empty folder; return a function that writes a file there."""
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)

    def write_file(text: str, name: str = "uiprobe.toml") -> Path:
        path = folder / name
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    return write_file


# -- which lists are used -----------------------------------------------------------


@pytest.mark.parametrize("code", ["KEYCODE_VOLUME_UP", "KEYCODE_MEDIA_PLAY"])
def test_without_a_file_the_built_in_lists_are_used(cli, code: str) -> None:
    cli.fails(whole_device(code), code)
    cli.sends("KEYCODE_F1", "KEYCODE_F1")


def test_the_file_in_the_current_folder_replaces_the_built_in_lists(cli, write) -> None:
    write(SETTINGS)
    cli.fails(listed("KEYCODE_F1", "uiprobe.toml"), "KEYCODE_F1")
    cli.sends("KEYCODE_VOLUME_UP", "KEYCODE_VOLUME_UP")
    cli.sends("KEYCODE_STEM_1", "KEYCODE_STEM_1")
    cli.sends("KEYCODE_F2", "KEYCODE_F2")


def test_a_file_of_an_older_defaults_version_is_used(cli, write) -> None:
    write(SETTINGS.replace("defaults_version = 16", "defaults_version = 1"))
    cli.fails(listed("KEYCODE_F1", "uiprobe.toml"), "KEYCODE_F1")
    cli.sends("KEYCODE_BACK", "back")


def test_only_the_current_folder_is_looked_at(
    cli, write, monkeypatch: pytest.MonkeyPatch
) -> None:
    below = write(SETTINGS).parent / "below"
    below.mkdir()
    monkeypatch.chdir(below)
    cli.sends("KEYCODE_F1", "KEYCODE_F1")
    cli.fails(whole_device("KEYCODE_VOLUME_UP"), "KEYCODE_VOLUME_UP")


def test_config_names_the_file_to_use(cli, write) -> None:
    write(SETTINGS, "rules.toml")
    config = ("--config", "rules.toml")
    cli.fails(listed("KEYCODE_F1", "rules.toml"), *config, "KEYCODE_F1")
    cli.sends("KEYCODE_VOLUME_UP", *config, "KEYCODE_VOLUME_UP")
    # A file that has another name is used only when --config names it.
    cli.sends("KEYCODE_F1", "KEYCODE_F1")


def test_config_takes_a_full_path_and_the_message_shows_it(cli, write) -> None:
    path = str(write(SETTINGS, "rules.toml"))
    cli.fails(listed("KEYCODE_F1", path), "KEYCODE_F1", "--config", path)


def test_config_wins_over_the_file_in_the_current_folder(cli, write) -> None:
    write(SETTINGS)
    write(OTHER_SETTINGS, "other.toml")
    config = ("--config", "other.toml")
    cli.sends("KEYCODE_F1", *config, "KEYCODE_F1")
    cli.fails(listed("KEYCODE_F2", "other.toml"), *config, "KEYCODE_F2")
    cli.fails(listed("KEYCODE_F1", "uiprobe.toml"), "KEYCODE_F1")
    cli.sends("KEYCODE_F2", "KEYCODE_F2")


def test_config_is_used_although_the_file_in_the_folder_is_broken(cli, write) -> None:
    write("[keys\n")
    write(OTHER_SETTINGS, "other.toml")
    config = ("--config", "other.toml")
    cli.fails(listed("KEYCODE_F2", "other.toml"), *config, "KEYCODE_F2")
    cli.sends("KEYCODE_F1", *config, "KEYCODE_F1")


# -- refusals -----------------------------------------------------------------------


def test_a_key_refused_by_a_prefix_names_the_file_and_the_prefix(cli, write) -> None:
    write(SETTINGS)
    message = (
        "KEYCODE_MEDIA_PLAY is refused because uiprobe.toml lists the prefix"
        " KEYCODE_MEDIA_; changing that prefix affects every key that starts with it"
    )
    cli.fails(message, "KEYCODE_MEDIA_PLAY")
    other = message.replace("KEYCODE_MEDIA_PLAY", "KEYCODE_NUMPAD_0")
    cli.fails(other.replace("KEYCODE_MEDIA_", "KEYCODE_NUMPAD_"), "KEYCODE_NUMPAD_0")


def test_a_key_refused_by_a_prefix_and_by_name_says_both(cli, write) -> None:
    write(SETTINGS)
    message = (
        "KEYCODE_MEDIA_STOP is refused because uiprobe.toml lists the prefix"
        " KEYCODE_MEDIA_; changing that prefix affects every key that starts with it;"
        " KEYCODE_MEDIA_STOP is also listed by name"
    )
    cli.fails(message, "KEYCODE_MEDIA_STOP")


def test_an_alias_is_refused_by_the_key_it_stands_for(cli, write) -> None:
    write(OTHER_SETTINGS.replace("KEYCODE_F2", "KEYCODE_HOME"))
    cli.fails(listed("KEYCODE_HOME", "uiprobe.toml"), "home")
    cli.sends("KEYCODE_BACK", "back")


@pytest.mark.parametrize(
    "code",
    [
        "KEYCODE_AVR_POWER",
        "KEYCODE_CALL",
        "KEYCODE_ENDCALL",
        "KEYCODE_HEADSETHOOK",
        "KEYCODE_LOCK",
        "KEYCODE_POWER",
        "KEYCODE_SLEEP",
        "KEYCODE_SOFT_SLEEP",
        "KEYCODE_STB_POWER",
        "KEYCODE_TV_POWER",
    ],
)
def test_no_file_allows_a_fixed_key(cli, write, code: str) -> None:
    write(OTHER_SETTINGS)
    cli.fails(whole_device(code), code)
    write(f'{OTHER_SETTINGS}remove = ["{code}"]\n')
    warning = (
        f"uidrive: warning: [keys] remove lists {code}, which is always refused;"
        " the entry has no effect\n"
    )
    cli.fails(whole_device(code), code, warnings=warning)


# -- warnings -----------------------------------------------------------------------


def test_the_warnings_go_to_stderr_and_the_key_is_sent(cli, write) -> None:
    write(f'{SETTINGS}remove = ["KEYCODE_MEDIA_PLAY", "KEYCODE_F1", "KEYCODE_CALL"]\n')
    warnings = (
        "uidrive: warning: [keys] remove lists KEYCODE_CALL, which is always refused;"
        " the entry has no effect\n"
        "uidrive: warning: [keys] remove lists KEYCODE_MEDIA_PLAY, which a refused"
        " prefix still covers; the entry has no effect\n"
    )
    cli.sends("KEYCODE_F1", "KEYCODE_F1", warnings=warnings)
    code, out, err = cli.key("back", "--json")
    assert (code, err) == (0, warnings)
    assert json.loads(out) == {
        "schema": "uiprobe.action/1",
        "action": "key",
        "key": "KEYCODE_BACK",
    }
    assert cli.fake_adb.commands[1:] == [
        (SERIAL, "shell", "input keyevent KEYCODE_BACK; echo uiprobe-exit:$?")
    ]


# -- files that cannot be used ------------------------------------------------------

BROKEN = [
    ("", "format_version: is missing"),
    (
        SETTINGS.replace("defaults_version = 16", "defaults_version = 17"),
        "defaults_version: must be from 1 to 16, not 17",
    ),
    (SETTINGS.replace("[keys]", "[keyz]"), "[keys]: the table is missing"),
    (SETTINGS.replace("refuse =", "refused ="), "[keys] refused: unknown key"),
    (
        SETTINGS.replace('"KEYCODE_F1"', '"KEYCODE_f1"'),
        "[keys] refuse: 'KEYCODE_f1' does not match KEYCODE_[A-Z0-9_]{1,40}",
    ),
    (
        SETTINGS.replace('"KEYCODE_NUMPAD_"', "26"),
        "[keys] refuse_prefixes: must hold only strings, found 26",
    ),
]


@pytest.mark.parametrize(
    ("text", "detail"),
    BROKEN,
    ids=["empty", "version", "no-table", "unknown-key", "bad-name", "number"],
)
def test_a_broken_file_stops_even_an_allowed_key(
    cli, write, text: str, detail: str
) -> None:
    write(text)
    cli.fails(f"uiprobe.toml: {detail}", "back")
    write(text, "rules.toml")
    cli.fails(f"rules.toml: {detail}", "--config", "rules.toml", "back")


def test_a_file_that_is_not_toml_stops_even_an_allowed_key(cli, write) -> None:
    text = "[keys\n"
    with pytest.raises(tomllib.TOMLDecodeError) as info:
        tomllib.loads(text)
    write(text)
    message = f"uiprobe.toml: the TOML could not be parsed: {info.value}"
    cli.fails(message, "back")


def test_a_mistake_in_another_table_does_not_stop_a_key(cli, write) -> None:
    write(f'{SETTINGS}\n[limits]\ndepth = "five"\n\n[surprise]\n')
    cli.sends("KEYCODE_BACK", "back")
    cli.fails(listed("KEYCODE_F1", "uiprobe.toml"), "KEYCODE_F1")


def test_a_missing_config_file_is_not_replaced_by_another(cli, write) -> None:
    write(SETTINGS)
    cli.fails("missing.toml: no such file", "--config", "missing.toml", "back")


def test_an_empty_config_path_is_not_taken_for_no_path(cli, write) -> None:
    write(SETTINGS)
    cli.fails(": no such file", "--config", "", "back")


def test_a_folder_in_place_of_the_file_is_an_error(cli, write) -> None:
    (write(SETTINGS, "rules.toml").parent / "uiprobe.toml").mkdir()
    cli.fails("uiprobe.toml: not a regular file", "back")


def test_a_link_to_nothing_in_place_of_the_file_is_an_error(cli, tmp_path) -> None:
    try:
        (tmp_path / "work" / "uiprobe.toml").symlink_to(tmp_path / "nowhere.toml")
    except OSError:
        pytest.skip("cannot create symlinks here")
    cli.fails("uiprobe.toml: no such file: the link's target is missing", "back")


def test_a_link_to_itself_in_place_of_the_file_is_an_error(cli, tmp_path) -> None:
    link = tmp_path / "work" / "uiprobe.toml"
    try:
        link.symlink_to(link.name)
        link.lstat()
    except OSError:
        pytest.skip("cannot create symlinks here")
    code, out, err = cli.key("back")
    assert (code, out) == (2, "")
    # The rest is the system's own text.
    assert err.startswith("uidrive: error: uiprobe.toml: ")
    assert "no such file" not in err
    assert cli.connections == []


@pytest.mark.parametrize("given", ["rules.toml/", "rules.toml/."])
def test_the_folder_form_of_a_path_is_an_error(cli, write, given: str) -> None:
    write(SETTINGS, "rules.toml")
    message = (
        f"--config {given}: a settings file path cannot end with a path separator"
        ' or "/." (that is the folder form of a path);'
        " to use the file, give --config rules.toml"
    )
    cli.fails(message, "--config", given, "back")


# -- a path with a newline ----------------------------------------------------------


@pytest.mark.skipif(
    sys.platform == "win32", reason="a Windows file name cannot hold a newline"
)
def test_a_newline_in_the_path_is_escaped(cli, write) -> None:
    config = ("--config", "a\nb.toml")
    cli.fails("a\\x0ab.toml: no such file", *config, "back")
    write(SETTINGS, "a\nb.toml")
    cli.fails(listed("KEYCODE_F1", "a\\x0ab.toml"), *config, "KEYCODE_F1")
    cli.sends("KEYCODE_VOLUME_UP", *config, "KEYCODE_VOLUME_UP")
