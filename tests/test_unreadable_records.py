"""``on_unreadable_screen`` in the settings file and the records: the key is
optional and reads "stop" when missing, ``uiprobe init`` writes it as a
comment, the writer checks ``unreadable_screen`` in a start line, and
``uiprobe tree`` accepts it only where uiprobe writes it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.test_settings import default_file, edited
from tests.test_tree import _WRITERS, GATE_WARNING, NETWORK, Folder, home_screen
from uiprobe.crawl import Limits
from uiprobe.crawl_tree import read_tree
from uiprobe.runlog import RunWriter
from uiprobe.settings import (
    SettingsError,
    load_settings,
    policy_from_settings,
    render_default_settings,
)

if TYPE_CHECKING:
    from pathlib import Path

COMMENTED = '# on_unreadable_screen = "stop"\n'


# -- the settings file --------------------------------------------------------------


def test_init_writes_the_key_only_as_a_comment_and_a_missing_key_reads_stop(tmp_path):
    text = render_default_settings()
    assert text.count(COMMENTED) == 1
    assert "\non_unreadable_screen" not in text
    loaded = load_settings(default_file(tmp_path))
    assert loaded.on_unreadable_screen == "stop"
    assert policy_from_settings(loaded).on_unreadable_screen == "stop"


@pytest.mark.parametrize("value", ["stop", "relaunch"])
def test_each_value_is_read_into_the_policy(tmp_path, value):
    path = edited(tmp_path, COMMENTED, f'on_unreadable_screen = "{value}"\n')
    loaded = load_settings(path)
    assert loaded.on_unreadable_screen == value
    assert policy_from_settings(loaded).on_unreadable_screen == value
    # the defaults version is unchanged: the key needs none
    assert (
        loaded.defaults_version
        == load_settings(default_file(tmp_path)).defaults_version
    )


@pytest.mark.parametrize(
    "value", ['"back"', '"home"', '"Relaunch"', '""', "true", "1", '["relaunch"]']
)
def test_any_other_value_is_refused(tmp_path, value):
    path = edited(tmp_path, COMMENTED, f"on_unreadable_screen = {value}\n")
    with pytest.raises(SettingsError, match="on_unreadable_screen") as caught:
        load_settings(path)
    assert 'must be "stop" or "relaunch"' in str(caught.value)


def test_the_key_is_not_known_outside_rules(tmp_path):
    text = render_default_settings().replace(
        "[limits]\n", '[limits]\non_unreadable_screen = "relaunch"\n'
    )
    path = tmp_path / "uiprobe.toml"
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(SettingsError, match="unknown key"):
        load_settings(path)


# -- the writer ---------------------------------------------------------------------


def _writer(tmp_path: Path, **more) -> RunWriter:
    writer = RunWriter.create(
        tmp_path / "run",
        package="com.example.shop",
        limits=Limits(),
        deny_words=[],
        serial="emulator-5554",
        **more,
    )
    _WRITERS.append(writer)
    return writer


def test_run_start_names_the_value_only_when_given(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _writer(tmp_path / "a")
    _writer(tmp_path / "b", on_unreadable_screen="relaunch")
    plain = json.loads((tmp_path / "a" / "run" / "run-start.json").read_bytes())
    given = json.loads((tmp_path / "b" / "run" / "run-start.json").read_bytes())
    assert "on_unreadable_screen" not in plain
    assert given["on_unreadable_screen"] == "relaunch"
    with pytest.raises(ValueError, match="on_unreadable_screen"):
        _writer(tmp_path, on_unreadable_screen="back")


@pytest.mark.parametrize(
    ("kind", "from_id", "value"),
    [
        ("tap", "s-1", {"failed_reads": 3}),
        ("launch", None, {"failed_reads": 3}),
        ("relaunch", "s-1", {"failed_reads": 3}),
        ("back", None, {"failed_reads": 3}),
        ("relaunch", None, {"failed_reads": 0}),
        ("relaunch", None, {"foreground": "com.example.shop"}),
        ("relaunch", None, {"failed_reads": 3, "screen": "x"}),
    ],
)
def test_the_writer_refuses_an_unreadable_screen_it_would_not_write(
    tmp_path, kind, from_id, value
):
    writer = _writer(tmp_path)
    point = (1, 1) if kind == "tap" else None
    with pytest.raises((ValueError, TypeError)):
        writer.write_transition_start(
            1, kind, from_id, None, point, unreadable_screen=value
        )


# -- uiprobe tree ---------------------------------------------------------------------


def _unreadable_run(tmp_path: Path, *, after: int = 2) -> Folder:
    """A run whose tap on home led to a screen that could not be read: the app
    was restarted."""
    folder = Folder(tmp_path)
    home = home_screen()
    home_id = folder.screen(home)
    folder.screen(NETWORK)
    folder.start("launch")
    folder.end(home_id)
    folder.tap(home, 3, None, dump_failed=True)
    folder.start(
        "relaunch",
        unreadable_screen={
            "failed_reads": 3,
            "foreground": "com.example.settings",
            "focus": "com.example.settings",
            "after_action_id": after,
        },
    )
    folder.end(home_id)
    folder.finish()
    return folder


def _log(folder: Folder) -> Path:
    return folder.path / "transitions.jsonl"


def test_tree_accepts_the_start_line_of_an_unreadable_screen(tmp_path):
    folder = _unreadable_run(tmp_path)
    assert read_tree(folder.path).warnings == []


def test_tree_refuses_an_after_action_id_whose_dump_did_not_fail(tmp_path):
    folder = _unreadable_run(tmp_path, after=1)  # the launch's dump worked
    assert read_tree(folder.path).warnings == [GATE_WARNING]


def test_tree_refuses_the_key_on_a_tap(tmp_path):
    folder = _unreadable_run(tmp_path)
    log = _log(folder)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    tap = next(r for r in rows if r.get("action", {}).get("kind") == "tap")
    tap["unreadable_screen"] = {"failed_reads": 3}
    log.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n"
    )
    assert read_tree(folder.path).warnings == [GATE_WARNING]


def test_tree_refuses_the_key_with_a_from_screen_id(tmp_path):
    folder = _unreadable_run(tmp_path)
    log = _log(folder)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    relaunch = next(r for r in rows if r.get("action", {}).get("kind") == "relaunch")
    relaunch["from_screen_id"] = rows[1]["to_screen_id"]
    log.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n"
    )
    assert read_tree(folder.path).warnings == [GATE_WARNING]
