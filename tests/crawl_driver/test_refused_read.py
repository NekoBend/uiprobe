"""Tests for the read that refused a tap: kept in the run folder.

Right before a tap or scroll the gate reads the screen again. When that read
refuses the action, the read is written as ``screens/refused-<action_id>.json``
and the action's ``not_sent`` end line names it (``refused_read_screen_id``).
Writing it changes no decision and sends nothing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.crawl_driver.helpers import (
    SCREENS,
    SERIAL,
    SHOP,
    TRANSPORT,
    button,
    end_lines,
    lines,
    run,
)
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe.crawl_tree import GATE_WARNING, read_tree

if TYPE_CHECKING:
    from pathlib import Path

    from tests.fake_adb_server import FakeAdbServer

# Labels only the gate's read shows: the screen keeps its layout, so its id.
NEW_BROWSE = "Browse refusedmarkerone"
NEW_HELP = "Help refusedmarkertwo"
RELABELLED = Screen(
    "main_relabelled",
    f"{SHOP}/.Main",
    (
        El((0, 0, 320, 100), text="Shop"),
        button(200, NEW_BROWSE, "browse"),
        button(260, NEW_HELP, "cart"),
        button(320, "Delete account", "main"),
    ),
)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, (*SCREENS, RELABELLED), start="home", transport_id=TRANSPORT
    )


def refused_files(out: Path) -> dict[int, dict]:
    """The refused reads in the folder, by action id."""
    return {
        int(path.stem.removeprefix("refused-")): json.loads(path.read_bytes())
        for path in (out / "screens").glob("refused-*.json")
    }


def first_tap_end(out: Path) -> dict:
    """The end line of action 2: the first tap (action 1 is the launch)."""
    return next(e for e in end_lines(out) if e["action_id"] == 2)


def texts(screen: dict) -> list[str]:
    return [e["text"] for e in screen["elements"] if e.get("text")]


def test_a_refused_tap_keeps_its_read_and_the_end_line_names_it(
    tmp_path, device, android, clock
):
    # Dump 1 follows the launch; dump 2 is the gate's read before the first tap.
    android.switch_before_dump(2, "main_relabelled")
    out = tmp_path / "run"
    run(device, clock, out)
    end = first_tap_end(out)
    start = next(
        r
        for r in lines(out / "transitions.jsonl")
        if r["action_id"] == 2 and "action" in r
    )
    assert end["not_sent"] is True
    assert end["reason"] == "changed_before_press"
    # Same layout, so the same id as the screen the tap was decided on.
    assert end["refused_read_screen_id"] == start["from_screen_id"]
    assert list(end) == [
        "schema",
        "recorded_at",
        "action_id",
        "not_sent",
        "reason",
        "refused_read_screen_id",
    ]
    files = refused_files(out)
    assert set(files) == {2}
    refused = files[2]
    assert refused["schema"] == "uiprobe.screen/1"
    assert refused["screen_id"] == end["refused_read_screen_id"]
    assert NEW_BROWSE in texts(refused)
    assert NEW_HELP in texts(refused)
    # The screen's own file keeps its first sight; the summary is not touched.
    own = json.loads((out / "screens" / f"{start['from_screen_id']}.json").read_bytes())
    assert "Browse" in texts(own)
    assert NEW_BROWSE not in texts(own)
    assert "refusedmarker" not in (out / "summary.txt").read_text(encoding="utf-8")
    # Every refused read is named by exactly one end line, and the other way round.
    named = {
        e["action_id"]: e["refused_read_screen_id"]
        for e in end_lines(out)
        if "refused_read_screen_id" in e
    }
    assert named == {n: f["screen_id"] for n, f in files.items()}
    # `uiprobe tree` takes the folder as uiprobe writes it.
    tree = read_tree(out)
    assert GATE_WARNING not in tree.warnings


def test_with_record_text_off_the_refused_read_hides_its_texts(
    tmp_path, device, android, clock
):
    android.switch_before_dump(2, "main_relabelled")
    out = tmp_path / "run"
    run(device, clock, out, record_text=False)
    end = first_tap_end(out)
    assert end["reason"] == "changed_before_press"
    refused = refused_files(out)[2]
    assert refused["screen_id"] == end["refused_read_screen_id"]
    for element in refused["elements"]:
        assert element.get("text", "") == ""
        assert element.get("content_desc", "") == ""
    labelled = [e for e in refused["elements"] if e.get("hidden")]
    assert len(labelled) == 4
    assert all(e["hidden"] == ["text"] for e in labelled)
    every = "\n".join(
        path.read_bytes().decode("utf-8", "replace")
        for path in sorted(out.rglob("*"))
        if path.is_file()
    )
    assert "refusedmarker" not in every
    assert GATE_WARNING not in read_tree(out).warnings


def test_a_failed_gate_dump_gives_nothing_to_keep(tmp_path, device, android, clock):
    android.fail_dump(2)
    out = tmp_path / "run"
    run(device, clock, out)
    end = first_tap_end(out)
    assert end["reason"] == "changed_before_press"
    assert "refused_read_screen_id" not in end
    assert refused_files(out) == {}
    assert GATE_WARNING not in read_tree(out).warnings


def test_a_read_of_another_app_is_not_kept(tmp_path, device, android, clock):
    # A screen of another app gets no file, as everywhere in the run folder.
    android.switch_before_dump(2, "ext1")
    out = tmp_path / "run"
    run(device, clock, out)
    end = first_tap_end(out)
    assert end["reason"] == "focus_other"
    assert "refused_read_screen_id" not in end
    assert refused_files(out) == {}
    assert not any(
        "com.example.other" in path.read_text(encoding="utf-8")
        for path in (out / "screens").glob("*.json")
    )
