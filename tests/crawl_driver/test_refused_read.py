"""Tests for the read that refused a tap: kept in the run folder.

Right before a tap or scroll the gate reads the screen again. When that read
refuses the action, the action's ``not_sent`` end line is written as before,
then the read as ``screens/refused-<action_id>.json`` and a line of
``refused.jsonl`` that names it. Keeping it changes no decision and sends
nothing.
"""

from __future__ import annotations

import json
from dataclasses import replace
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
from uicrawl.crawl_tree import GATE_WARNING, read_tree, tree_to_dict
from uicrawl.runlog import RunWriter

if TYPE_CHECKING:
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer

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


def refused_lines(out: Path) -> list[dict]:
    path = out / "refused.jsonl"
    return lines(path) if path.exists() else []


def first_tap_end(out: Path) -> dict:
    """The end line of action 2: the first tap (action 1 is the launch)."""
    return next(e for e in end_lines(out) if e["action_id"] == 2)


def texts(screen: dict) -> list[str]:
    return [e["text"] for e in screen["elements"] if e.get("text")]


def every_text(out: Path) -> str:
    return "\n".join(
        path.read_bytes().decode("utf-8", "replace")
        for path in sorted(out.rglob("*"))
        if path.is_file()
    )


def tap_endings(out: Path) -> list[dict]:
    """What `uiprobe tree` says about every tap it lists."""
    data = tree_to_dict(read_tree(out))
    screens = data["screens"]
    assert isinstance(screens, dict)
    return [
        element["to"]
        for node in screens.values()
        for element in node["elements"]
        if "to" in element
    ]


def test_a_refused_tap_keeps_its_read_and_a_line_names_it(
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
    # The end line has the shape of earlier versions.
    assert set(end) == {"schema", "recorded_at", "action_id", "not_sent", "reason"}
    assert end["reason"] == "changed_before_press"
    (line,) = refused_lines(out)
    # Same layout, so the same id as the screen the tap was decided on.
    assert line == {
        "schema": "uiprobe.refused_read/1",
        "recorded_at": line["recorded_at"],
        "action_id": 2,
        "reason": "changed_before_press",
        "screen_id": start["from_screen_id"],
        "file": "screens/refused-2.json",
    }
    files = refused_files(out)
    assert set(files) == {2}
    refused = files[2]
    assert refused["schema"] == "uiprobe.screen/1"
    assert refused["screen_id"] == line["screen_id"]
    assert NEW_BROWSE in texts(refused)
    assert NEW_HELP in texts(refused)
    # The screen's own file keeps its first sight; the summary is not touched.
    own = json.loads((out / "screens" / f"{start['from_screen_id']}.json").read_bytes())
    assert "Browse" in texts(own)
    assert NEW_BROWSE not in texts(own)
    assert "refusedmarker" not in (out / "summary.txt").read_text(encoding="utf-8")
    # `uiprobe tree` takes the folder and shows the tap as not sent.
    assert GATE_WARNING not in read_tree(out).warnings
    assert {"not_sent": "changed_before_press"} in tap_endings(out)


def test_with_record_text_off_the_refused_read_hides_its_texts(
    tmp_path, device, android, clock
):
    android.switch_before_dump(2, "main_relabelled")
    out = tmp_path / "run"
    run(device, clock, out, record_text=False)
    assert first_tap_end(out)["reason"] == "changed_before_press"
    refused = refused_files(out)[2]
    assert [r["screen_id"] for r in refused_lines(out)] == [refused["screen_id"]]
    for element in refused["elements"]:
        assert element.get("text", "") == ""
        assert element.get("content_desc", "") == ""
    labelled = [e for e in refused["elements"] if e.get("hidden")]
    assert len(labelled) == 4
    assert all(e["hidden"] == ["text"] for e in labelled)
    assert "refusedmarker" not in every_text(out)
    assert GATE_WARNING not in read_tree(out).warnings


def test_a_failed_gate_dump_gives_nothing_to_keep(tmp_path, device, android, clock):
    android.fail_dump(2)
    out = tmp_path / "run"
    run(device, clock, out)
    assert first_tap_end(out)["reason"] == "changed_before_press"
    assert refused_files(out) == {}
    assert refused_lines(out) == []
    assert GATE_WARNING not in read_tree(out).warnings


def test_a_read_of_another_app_is_not_kept(tmp_path, device, android, clock):
    # A screen of another app gets no file, as everywhere in the run folder.
    android.switch_before_dump(2, "ext1")
    out = tmp_path / "run"
    run(device, clock, out)
    assert first_tap_end(out)["reason"] == "focus_other"
    assert refused_files(out) == {}
    assert refused_lines(out) == []
    assert not any(
        "com.example.other" in path.read_text(encoding="utf-8")
        for path in (out / "screens").glob("*.json")
    )


def test_a_read_with_a_node_of_another_package_is_not_kept(
    tmp_path, device, android, clock, monkeypatch
):
    # The gate's dump is the app's by its first node and by the foreground,
    # but one node inside it is SystemUI's (same layout, so the same screen
    # id). The tap is refused for its changed label; the read is not kept.
    android.switch_before_dump(2, "main_relabelled")
    original = device.dump
    calls: list[int] = []

    def dump(*args: object, **kwargs: object) -> object:
        screen = original(*args, **kwargs)
        calls.append(1)
        if len(calls) != 2:
            return screen
        elements = tuple(
            replace(e, package="com.android.systemui", text="systemuimarker")
            if e.text == "Shop"
            else e
            for e in screen.elements
        )
        assert elements != screen.elements
        mixed = replace(screen, elements=elements)
        assert mixed.package == SHOP
        assert mixed.screen_id == screen.screen_id
        return mixed

    monkeypatch.setattr(device, "dump", dump)
    out = tmp_path / "run"
    run(device, clock, out)
    assert first_tap_end(out)["reason"] == "changed_before_press"
    assert refused_files(out) == {}
    assert refused_lines(out) == []
    assert "systemuimarker" not in every_text(out)


@pytest.mark.parametrize("where", ["file", "line"])
def test_an_interrupt_while_keeping_the_read_leaves_the_tap_not_sent(
    tmp_path, device, android, clock, monkeypatch, where
):
    # Ctrl+C arrives in the screen file's write or between the file and its
    # line: the end line is already on disk, so the tap stays "not sent".
    android.switch_before_dump(2, "main_relabelled")
    write_new = RunWriter._write_new
    append = RunWriter._append

    def interrupted_file(self, path, data, *, in_screens=False):
        if path.name.startswith("refused-"):
            raise KeyboardInterrupt
        return write_new(self, path, data, in_screens=in_screens)

    def interrupted_line(self, name, line, *, start=False):
        if name == "refused.jsonl":
            raise KeyboardInterrupt
        return append(self, name, line, start=start)

    if where == "file":
        monkeypatch.setattr(RunWriter, "_write_new", interrupted_file)
    else:
        monkeypatch.setattr(RunWriter, "_append", interrupted_line)
    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        run(device, clock, out)
    assert len([i for i in android.inputs if i.kind == "tap"]) == 0
    entries = lines(out / "transitions.jsonl")
    assert entries[-1]["action_id"] == 2
    assert entries[-1]["not_sent"] is True
    assert entries[-1]["reason"] == "changed_before_press"
    assert refused_lines(out) == []
    # With the file written and no line naming it, `tree` ignores the file.
    assert set(refused_files(out)) == ({2} if where == "line" else set())
    assert GATE_WARNING not in read_tree(out).warnings
    assert tap_endings(out) == [{"not_sent": "changed_before_press"}]
