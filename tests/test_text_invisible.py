"""`--text` ignores invisible characters in the label and in the pattern."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import pytest

from tests import family
from tests.fake_device import El, FakeAndroid, Screen
from tests.test_model import make_element, make_screen
from tests.uicrawl.guards.helpers import el, reasons, run
from uicrawl.guards import normalize
from uiprobe.errors import ElementNotFoundError
from uiprobe.model import Bounds

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
IGNORED = [
    "\u200b",
    "\u200c",
    "\u200d",
    "\u2060",
    "\ufeff",
    "\u00ad",
    "\u200e",
    "\u200f",
    *(chr(c) for c in range(0x202A, 0x202F)),
    *(chr(c) for c in range(0x2066, 0x206A)),
]
KEPT = [chr(0xA0), chr(0x3000), "x"]  # NBSP, ideographic space, a letter


def _label(mark: str) -> str:
    return f"Wi{mark}-Fi"


SCREENS = (
    Screen(
        "main",
        f"{SHOP}/.Main",
        (
            El((10, 10, 150, 60), text=_label("\u200b"), go="main"),
            El((10, 300, 150, 350), text="Plain", go="main"),
        ),
    ),
)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="main")


def _cli(capsys, fake_adb, *argv):
    code = family.run(["--adb-server", fake_adb.address, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.parametrize("mark", IGNORED, ids=lambda m: f"U+{ord(m):04X}")
def test_model_text_matches_through_each_ignored_character(mark):
    screen = make_screen([make_element("e1", text=_label(mark))])
    assert [e.id for e in screen.find(text="Wi-Fi")] == ["e1"]
    assert screen.find_one(text="Wi-Fi").id == "e1"


@pytest.mark.parametrize("mark", IGNORED, ids=lambda m: f"U+{ord(m):04X}")
def test_pattern_with_an_ignored_character_matches_the_plain_label(mark):
    screen = make_screen([make_element("e1", text="Wi-Fi")])
    assert [e.id for e in screen.find(text=_label(mark))] == ["e1"]
    assert [e.id for e in screen.find(text=f"{mark} Wi-Fi{mark}")] == ["e1"]


@pytest.mark.parametrize("mark", KEPT, ids=lambda m: f"U+{ord(m):04X}")
def test_other_characters_still_split_the_text(mark):
    screen = make_screen([make_element("e1", text=_label(mark))])
    assert screen.find(text="Wi-Fi") == []
    assert [e.id for e in screen.find(text=_label(mark))] == ["e1"]


def test_matching_keeps_case_and_exactness():
    screen = make_screen([make_element("e1", text="Wi\u200b-Fi")])
    assert screen.find(text="wi-fi") == []
    assert screen.find(text="Wi-") == []


def test_find_one_suggestions_ignore_the_characters():
    screen = make_screen(
        [make_element("e1", text="Wi\u200b-Fi settings", resource_id="a:id/x")]
    )
    with pytest.raises(ElementNotFoundError) as info:
        screen.find_one(text="Wi-Fi")
    assert info.value.details["total"] == 1
    candidates = cast("list[dict[str, str]]", info.value.details["candidates"])
    candidate = candidates[0]
    assert candidate["id"] == "e1"
    assert candidate["text"] == "Wi\u200b-Fi settings"
    with pytest.raises(ElementNotFoundError) as info:
        screen.find_one(text="Wi\u200b-Fi")
    assert info.value.details["total"] == 1
    assert info.value.details["criteria"] == {"text": "Wi\u200b-Fi"}


@pytest.mark.usefixtures("android")
def test_cli_find_json_keeps_the_label_unchanged(fake_adb, capsys):
    code, out, _ = _cli(capsys, fake_adb, "find", "--json", "--text", "Wi-Fi")
    assert code == 0
    payload = json.loads(out)
    assert payload["total"] == 1
    assert payload["elements"][0]["text"] == "Wi\u200b-Fi"
    code, out, _ = _cli(capsys, fake_adb, "find", "--text", "Wi-Fi")
    assert code == 0
    assert '"Wi\\u200b-Fi"' in out  # the text view shows it escaped


@pytest.mark.usefixtures("android")
def test_cli_find_pattern_with_an_ignored_character(fake_adb, capsys):
    _, out, _ = _cli(capsys, fake_adb, "find", "--json", "--text", "Pl\u200dain")
    assert json.loads(out)["total"] == 1


def test_cli_tap_by_text_reaches_the_label(fake_adb, android, capsys):
    code, _, _ = _cli(capsys, fake_adb, "tap", "--text", "Wi-Fi")
    assert code == 0
    assert [i.point for i in android.inputs if i.kind == "tap"] == [(80, 35)]


def test_cli_tap_by_text_with_an_ignored_pattern(fake_adb, android, capsys):
    code, _, _ = _cli(capsys, fake_adb, "tap", "--text", "Plain\u200b")
    assert code == 0
    assert [i.point for i in android.inputs if i.kind == "tap"] == [(80, 325)]


def test_guards_do_not_use_the_selector_rule():
    deny = "Log\u200bout"
    judgement = run([el("e2", text=deny)])
    assert reasons(judgement, "e2")
    assert normalize(deny) == "log\u200bout"


def test_a_literal_match_is_never_joined_by_a_fallback_match():
    screen = make_screen(
        [
            make_element("e1", text="Wi-Fi"),
            make_element("e2", text="Wi\u200b-Fi", bounds=Bounds(0, 10, 10, 20)),
        ]
    )
    assert [e.id for e in screen.find(text="Wi-Fi")] == ["e1"]
    assert [e.id for e in screen.find(text="Wi\u200b-Fi")] == ["e2"]
    assert screen.find_one(text="Wi-Fi").id == "e1"
    assert screen.find_one(text="Wi\u200b-Fi").id == "e2"
    # a third spelling matches neither literally, so the fallback finds both
    assert [e.id for e in screen.find(text="Wi\u200c-Fi")] == ["e1", "e2"]


def test_a_pattern_empty_without_the_characters_stays_literal():
    screen = make_screen(
        [
            make_element("e1", text="", flags=("clickable",)),
            make_element("e2", text="Go", bounds=Bounds(0, 10, 10, 20)),
        ]
    )
    for pattern in ["\u200b", "\u200b\ufeff", " \u200b "]:
        assert screen.find(text=pattern) == []
        with pytest.raises(ElementNotFoundError):
            screen.find_one(text=pattern)
    assert [e.id for e in screen.find(text="")] == ["e1"]
    assert [e.id for e in screen.find(text=" ")] == ["e1"]


def test_cli_tap_with_both_spellings_on_screen(fake_adb, capsys):
    both = Screen(
        "main",
        f"{SHOP}/.Main",
        (
            El((10, 10, 150, 60), text="Wi-Fi", go="main"),
            El((10, 100, 150, 150), text="Wi\u200b-Fi", go="main"),
        ),
    )
    android = FakeAndroid(fake_adb, SERIAL, (both,), start="main")
    assert _cli(capsys, fake_adb, "tap", "--text", "Wi-Fi")[0] == 0
    assert _cli(capsys, fake_adb, "tap", "--text", "Wi\u200b-Fi")[0] == 0
    assert [i.point for i in android.inputs if i.kind == "tap"] == [(80, 35), (80, 125)]


def test_cli_empty_pattern_does_not_tap_the_unlabeled_button(fake_adb, capsys):
    blank = Screen(
        "main", f"{SHOP}/.Main", (El((10, 10, 150, 60), text="", go="main"),)
    )
    android = FakeAndroid(fake_adb, SERIAL, (blank,), start="main")
    code, _, _ = _cli(capsys, fake_adb, "tap", "--text", "\u200b")
    assert code != 0
    assert not [i for i in android.inputs if i.kind == "tap"]
