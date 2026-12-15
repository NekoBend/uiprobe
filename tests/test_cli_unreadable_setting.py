"""``[rules] on_unreadable_screen`` and ``--on-unreadable-screen``: the plan
line, what is sent, the notes and the JSON fields of a pressing run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT
from tests.fake_device import FakeAndroid
from uicrawl import cli
from uicrawl.cli.crawl_press import _press_hints
from uicrawl.crawl_driver import CrawlResult
from uicrawl.settings import SETTINGS_FILE, render_default_settings

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

FAST = ("--settle", "0", "--quiet")
COMMENTED = '# on_unreadable_screen = "stop"\n'
LINE = "screen that cannot be read (3 failed dumps in a row): "
STOP_HINT = (
    "note: uiautomator dump kept failing; a screen that never settles (a value"
    " that changes every second, an animation) makes it fail, so avoid that"
    f" screen (app in front at the last read: {SHOP}, last screen read: none);"
    ' [rules] on_unreadable_screen = "relaunch" restarts the app once instead,'
    " then ends the run"
)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT
    )
    android.make_unreadable("browse")
    return android


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write_file(here: Path, value: str | None) -> None:
    text = render_default_settings()
    assert text.count(COMMENTED) == 1
    if value is not None:
        text = text.replace(COMMENTED, f'on_unreadable_screen = "{value}"\n')
    (here / SETTINGS_FILE).write_text(text, encoding="utf-8", newline="\n")


def crawl(capsys, fake_adb, *argv: str) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, "crawl", SHOP, *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run(capsys, fake_adb, here: Path, *extra: str) -> tuple[int, str, str]:
    return crawl(capsys, fake_adb, "--press", *FAST, "--out", str(here / "run"), *extra)


def plan_line(text: str) -> str:
    [line] = [x for x in text.splitlines() if x.startswith(LINE)]
    return line.removeprefix(LINE)


def keys(android: FakeAndroid) -> list[str]:
    return [i.screen for i in android.inputs if i.kind == "key"]


# --- the default ------------------------------------------------------------------


@pytest.mark.parametrize("file_value", [None, "stop"])
def test_the_default_stops_and_says_how_to_go_on(
    fake_adb, android, capsys, here, file_value
):
    write_file(here, file_value)
    code, text, _err = run(capsys, fake_adb, here)
    assert code == 0
    assert "stopped: dump_failed_repeatedly" in text
    assert plan_line(text) == "stop the run (default)"
    assert keys(android) == []
    hint = next(x for x in text.splitlines() if "uiautomator dump kept" in x)
    assert hint.startswith(STOP_HINT.split("last screen read: ")[0])
    assert hint.endswith(STOP_HINT.split("none)")[1])
    start = json.loads((here / "run" / "run-start.json").read_bytes())
    assert "on_unreadable_screen" not in start


@pytest.mark.usefixtures("android")
def test_the_default_json_has_the_plan_fields_and_no_counts(fake_adb, capsys, here):
    write_file(here, None)
    code, text, _err = run(capsys, fake_adb, here, "--json")
    assert code == 0
    result = json.loads(text)
    assert result["on_unreadable_screen"] == "stop"
    assert result["on_unreadable_screen_source"] == "default"
    assert "unreadable_screens" not in result


# --- the file and the option -------------------------------------------------------


def test_the_file_value_restarts_the_app(fake_adb, android, capsys, here):
    write_file(here, "relaunch")
    code, text, _err = run(capsys, fake_adb, here)
    assert code == 0
    assert plan_line(text) == "restart the app, then end the run (settings file)"
    assert "stopped: unreadable_restarted" in text
    assert android.stopped == [SHOP, SHOP]
    assert [i.kind for i in android.inputs] == ["tap"]  # nothing after it
    notes = [x for x in text.splitlines() if x.startswith("note:")]
    assert notes == [
        "note: a screen could not be read (3 failed dumps in a row), so the app"
        " was restarted once and the run ended there (on_unreadable_screen ="
        ' "relaunch"); start a new run to continue the crawl (last screen read:'
        f" {notes[0].rsplit(': ', 1)[1]}"
    ]
    start = json.loads((here / "run" / "run-start.json").read_bytes())
    assert start["on_unreadable_screen"] == "relaunch"


def test_the_option_wins_over_the_file(fake_adb, android, capsys, here):
    write_file(here, None)
    code, text, _err = run(capsys, fake_adb, here, "--on-unreadable-screen", "relaunch")
    assert code == 0
    assert plan_line(text) == (
        "restart the app, then end the run (--on-unreadable-screen relaunch)"
    )
    assert android.stopped == [SHOP, SHOP]


def test_the_option_stop_over_a_file_that_goes_on(fake_adb, android, capsys, here):
    write_file(here, "relaunch")
    code, text, _err = run(capsys, fake_adb, here, "--on-unreadable-screen", "stop")
    assert code == 0
    assert plan_line(text) == "stop the run (--on-unreadable-screen stop)"
    assert "stopped: dump_failed_repeatedly" in text
    assert keys(android) == []


@pytest.mark.parametrize(
    ("file_value", "argv", "value", "source"),
    [
        (None, [], "stop", "default"),
        ("relaunch", [], "relaunch", "file"),
        (None, ["--on-unreadable-screen", "relaunch"], "relaunch", "option"),
        ("relaunch", ["--on-unreadable-screen", "stop"], "stop", "option"),
    ],
)
@pytest.mark.usefixtures("android")
def test_the_json_plan_names_the_value_and_its_source(
    fake_adb, capsys, here, file_value, argv, value, source
):
    write_file(here, file_value)
    code, text, _err = run(capsys, fake_adb, here, "--json", *argv)
    assert code == 0
    result = json.loads(text)
    assert result["on_unreadable_screen"] == value
    assert result["on_unreadable_screen_source"] == source
    if value == "stop":
        assert "unreadable_screens" not in result
    else:
        assert result["unreadable_screens"] == {"count": 1, "relaunch": 1}


# --- usage errors -------------------------------------------------------------------


@pytest.mark.parametrize("value", ["home", "back"])
def test_another_value_is_refused(fake_adb, android, capsys, here, value):
    write_file(here, None)
    code, _text, err = run(capsys, fake_adb, here, "--on-unreadable-screen", value)
    assert code == 2
    assert "--on-unreadable-screen" in err
    assert f"invalid choice: '{value}'" in err
    assert fake_adb.requests == []
    assert android.inputs == []


def test_the_option_is_press_only(fake_adb, android, capsys, here):
    write_file(here, None)
    option = "--on-unreadable-screen"
    code, _text, err = crawl(capsys, fake_adb, option, "relaunch")
    assert code == 2
    assert f"{option} is used only when the crawl presses" in err
    code, _text, err = crawl(capsys, fake_adb, "--dry-run", option, "relaunch")
    assert code == 2
    assert err.endswith(
        f"{option} is used only when the crawl presses, and --dry-run never presses\n"
    )
    assert android.inputs == []


# --- the hint after dump_failed_repeatedly ------------------------------------------


def test_the_hint_says_why_a_run_that_could_go_on_stopped():
    result = CrawlResult(
        Path("run"),
        "dump_failed_repeatedly",
        1,
        2,
        last_foreground=SHOP,
        last_screen_id="s-1",
    )
    [hint] = [
        h
        for h in _press_hints(result, package=SHOP, back=False, unreadable="relaunch")
        if "uiautomator" in h
    ]
    assert hint.endswith(
        "; nothing was sent because the 3 failed reads were not one clean"
        " streak (a timeout, the device proven again, another window or app"
        " in front, or one that could not be read)"
    )


@pytest.mark.parametrize("unreadable", ["stop", "relaunch"])
def test_the_hint_after_malformed_xml_has_its_own_wording(unreadable):
    result = CrawlResult(
        Path("run"),
        "dump_failed_repeatedly",
        1,
        2,
        last_foreground=SHOP,
        last_screen_id="s-1",
        failed_dumps=("malformed",),
    )
    [hint] = [
        h
        for h in _press_hints(result, package=SHOP, back=False, unreadable=unreadable)
        if "uiautomator" in h
    ]
    assert hint.endswith(
        "; the dump came back as XML the parser refused (a malformed"
        " hierarchy), and on_unreadable_screen never acts on that"
    )
    assert "foreground" not in hint.split(")", 1)[1]
    assert "proven again" not in hint


@pytest.mark.parametrize("value", [None, "relaunch"])
def test_a_run_on_malformed_xml_says_so_in_its_hint(
    fake_adb, android, capsys, here, monkeypatch, value
):
    from uicrawl import Device

    real = Device._dump_xml

    def dump_xml(self):
        if android.screen.name == "browse":
            return b"<hierarchy rotation='0'><node"
        return real(self)

    monkeypatch.setattr(Device, "_dump_xml", dump_xml)
    write_file(here, value)
    code, text, _err = run(capsys, fake_adb, here)
    assert code == 0
    assert "stopped: dump_failed_repeatedly" in text
    hint = next(x for x in text.splitlines() if "uiautomator dump kept" in x)
    assert hint.endswith(
        "; the dump came back as XML the parser refused (a malformed"
        " hierarchy), and on_unreadable_screen never acts on that"
    )
    assert android.stopped == [SHOP]


def test_the_note_follows_the_answered_start_also_when_a_limit_ends_the_run():
    # The time limit came after the device answered the restart's start: the
    # run stopped with max_duration, and the app was restarted all the same.
    result = CrawlResult(
        Path("run"),
        "max_duration",
        1,
        3,
        last_screen_id="s-1",
        unreadable_screens=1,
        unreadable_relaunches=1,
    )
    hints = _press_hints(result, package=SHOP, back=False, unreadable="relaunch")
    assert hints[0] == (
        "a screen could not be read (3 failed dumps in a row), so the app was"
        " restarted once and the run ended there (on_unreadable_screen ="
        ' "relaunch"); start a new run to continue the crawl (last screen read:'
        " s-1)"
    )
    assert not [h for h in hints if "not sent or not answered" in h]
    decided = CrawlResult(
        Path("run"), "not_sent", 1, 3, unreadable_screens=1, unreadable_relaunches=0
    )
    assert _press_hints(decided, package=SHOP, back=False, unreadable="relaunch")[
        0
    ].endswith("the restart of the app was decided but not sent or not answered")
