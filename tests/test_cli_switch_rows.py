"""The plan line, the JSON and the notes of ``uicrawl crawl --press`` about
pressing the text part of switch rows (``press_row_part_of_switch_rows``)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT
from tests.fake_device import FakeAndroid
from uicrawl import cli
from uicrawl.cli import crawl_press
from uicrawl.crawl import RowPartResult
from uicrawl.crawl_driver import CrawlResult
from uicrawl.guards import Policy
from uicrawl.settings import SETTINGS_FILE, render_default_settings

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

KEY_OFF = "press_row_part_of_switch_rows = false\n"
KEY_ON = "press_row_part_of_switch_rows = true\n"
ACTIVE_LINE = (
    "switch rows: the text part of rows with a separate switch is pressed, never"
    " the switch, only on screens whose rotation is 0; it stops when it notices a"
    " switch change or cannot tell (best effort, see docs/safety.md)"
)
IGNORED_LINE = (
    "switch rows: press_row_part_of_switch_rows is on in the settings file but not"
    " used, because skip_toggles, skip_two_target_rows and the tap window check"
    " (no --no-tap-window-check) must all be on"
)


@pytest.fixture(autouse=True)
def _no_settle_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        crawl_press,
        "_press_settle",
        lambda args: 0.0 if args.settle is None else args.settle,
    )


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, wheel=True
    )


def write_settings(folder: Path, *replacements: tuple[str, str]) -> None:
    text = render_default_settings()
    assert text.count(KEY_OFF) == 1
    for old, new in replacements:
        assert old in text
        text = text.replace(old, new)
    (folder / SETTINGS_FILE).write_text(text, encoding="utf-8", newline="\n")


def press(capsys, fake_adb, out: Path, *argv: str):
    code = cli.run(
        [
            "--adb-server",
            fake_adb.address,
            "crawl",
            SHOP,
            "--press",
            "--quiet",
            "--out",
            str(out),
            *argv,
        ]
    )
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.usefixtures("android")
def test_the_plan_names_the_setting_only_when_it_is_on(
    fake_adb, capsys, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    write_settings(tmp_path)
    code, off, err = press(capsys, fake_adb, tmp_path / "off")
    assert (code, err) == (0, "")
    assert "switch rows" not in off
    write_settings(tmp_path, (KEY_OFF, KEY_ON))
    code, on, err = press(capsys, fake_adb, tmp_path / "on")
    assert (code, err) == (0, "")
    lines = on.splitlines()
    assert ACTIVE_LINE in lines
    # the plan is printed before the run's own result lines
    assert lines.index(ACTIVE_LINE) < next(
        i for i, line in enumerate(lines) if line.startswith("stopped: ")
    )
    # and nothing else of the plan differs
    same = on.replace(str(tmp_path / "on"), str(tmp_path / "off")).splitlines()
    assert [line for line in same if line != ACTIVE_LINE] == off.splitlines()


@pytest.mark.usefixtures("android")
def test_the_plan_says_when_the_setting_is_on_but_not_used(
    fake_adb, capsys, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    write_settings(
        tmp_path, (KEY_OFF, KEY_ON), ("skip_toggles = true", "skip_toggles = false")
    )
    code, text, err = press(capsys, fake_adb, tmp_path / "run")
    assert (code, err) == (0, "")
    assert IGNORED_LINE in text.splitlines()
    assert ACTIVE_LINE not in text


def test_the_plan_lines_are_unit_checked():
    base: dict[str, object] = {"press_row_part_of_switch_rows": "active"}
    assert crawl_press._row_part_text(base) == [ACTIVE_LINE]
    assert crawl_press._row_part_text({"press_row_part_of_switch_rows": "ignored"}) == [
        IGNORED_LINE
    ]
    assert crawl_press._row_part_text({}) == []
    assert crawl_press._row_part_plan(Policy()) == {}
    assert (
        crawl_press._row_part_plan(Policy(press_row_part_of_switch_rows=True)) == base
    )
    assert crawl_press._row_part_plan(
        Policy(press_row_part_of_switch_rows=True, skip_two_target_rows=False)
    ) == {"press_row_part_of_switch_rows": "ignored"}


def result(*found: RowPartResult, stopped: str = "") -> CrawlResult:
    return CrawlResult(
        Path("run"),
        "exhausted",
        1,
        1,
        repin=True,
        row_parts=found,
        row_parts_stopped=stopped,
    )


def test_the_notes_and_json_name_a_change_and_an_unknown_result():
    changed = RowPartResult(
        action_id=4,
        toggled=True,
        title="Wi-Fi",
        screen_id="s-0123456789ab",
        to_screen_id=None,
        before=False,
        after=True,
    )
    unknown = RowPartResult(
        action_id=9,
        toggled="unknown",
        title="Bluetooth",
        screen_id="s-0123456789ab",
        to_screen_id=None,
        before=False,
        reason="the row is missing",
    )
    done = result(changed, unknown, stopped="a switch changed")
    hints = crawl_press._press_hints(done, package=SHOP, back=False)
    joined = "\n".join(hints)
    assert "the switch of the row pressed in action 4" in joined
    assert "may stay changed until someone sets it back" in joined
    assert "whether the switch of the row pressed in action 9" in joined
    assert "Wi-Fi" not in joined  # no row title in the notes
    plan: dict[str, object] = {"press_row_part_of_switch_rows": "active"}
    data = crawl_press._press_json(plan, done, hints, 0)
    parts = data["switch_row_parts"]
    assert isinstance(parts, dict)
    assert parts["stopped"] == "a switch changed"
    assert [r["toggled"] for r in parts["results"]] == [
        True,
        "unknown",
    ]
    # off: the JSON and the notes are as before
    quiet = result()
    assert crawl_press._press_hints(quiet, package=SHOP, back=False) == []
    assert "switch_row_parts" not in crawl_press._press_json({}, quiet, [], 0)
    assert "press_row_part_of_switch_rows" not in crawl_press._press_json(
        {}, quiet, [], 0
    )


@pytest.mark.usefixtures("android")
def test_the_json_plan_carries_the_state_only_with_the_setting_on(
    fake_adb, capsys, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    write_settings(tmp_path, (KEY_OFF, KEY_ON))
    code, out, err = press(capsys, fake_adb, tmp_path / "run", "--json")
    assert code == 0
    data = json.loads(out)
    assert data["press_row_part_of_switch_rows"] == "active"
    assert data["switch_row_parts"] == {"results": [], "stopped": ""}
    assert ACTIVE_LINE in err.splitlines()  # the plan goes to stderr with --json
    write_settings(tmp_path)
    code, out, err = press(capsys, fake_adb, tmp_path / "run2", "--json")
    data = json.loads(out)
    assert "press_row_part_of_switch_rows" not in data
    assert "switch_row_parts" not in data


def test_the_plan_says_why_the_feature_is_off_without_the_window_check():
    off = crawl_press._row_part_plan(
        Policy(press_row_part_of_switch_rows=True, check_tap_window=False)
    )
    assert off == {"press_row_part_of_switch_rows": "ignored"}
    (line,) = crawl_press._row_part_text(off)
    assert "tap window check" in line
    assert "--no-tap-window-check" in line


def test_a_change_of_another_switch_is_noted_as_another_switch():
    other = RowPartResult(
        action_id=4,
        toggled=True,
        title="Wi-Fi",
        screen_id="s-0123456789ab",
        to_screen_id=None,
        before=False,
        after=False,
        reason="another switch changed",
    )
    late = dataclasses.replace(other, action_id=6, late=True)
    done = result(other, late, stopped="a switch changed")
    joined = "\n".join(crawl_press._press_hints(done, package=SHOP, back=False))
    assert (
        "a switch, check box or radio button other than the one of the row"
        " pressed in action 4 on screen s-0123456789ab changed after that press;"
        " if it is a setting, it may stay changed until someone sets it back (the"
        " crawl never presses a switch); no more row parts were pressed"
    ) in joined
    assert (
        "a switch, check box or radio button other than the one of the row"
        " pressed in action 6 on screen s-0123456789ab changed after that press"
        " (found by a later read); if it is a setting, it may stay changed"
    ) in joined
    assert "the switch of the row pressed" not in joined
    assert "Wi-Fi" not in joined


def test_a_change_that_cannot_be_attributed_is_noted_as_such():
    unclear = RowPartResult(
        action_id=4,
        toggled=True,
        title="Wi-Fi",
        screen_id="s-0123456789ab",
        to_screen_id=None,
        before=False,
        reason="which switch changed cannot be told",
    )
    late = dataclasses.replace(unclear, action_id=6, late=True)
    done = result(unclear, late, stopped="a switch changed")
    joined = "\n".join(crawl_press._press_hints(done, package=SHOP, back=False))
    assert (
        "a switch, check box or radio button on screen s-0123456789ab changed"
        " after the row press in action 4; which one cannot be told; if it is a"
        " setting, it may stay changed until someone sets it back (the crawl never"
        " presses a switch); no more row parts were pressed"
    ) in joined
    assert (
        "changed after the row press in action 6 (found by a later read); which"
        " one cannot be told"
    ) in joined
    assert "the switch of the row pressed" not in joined
