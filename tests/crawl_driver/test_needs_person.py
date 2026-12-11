"""Tests for the stops that need a person: the words, ``CrawlResult.needs_person``
and the note in ``summary.txt``."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.crawl_driver.helpers import BACK_POLICY, SHOP, STOP_REASONS, TRANSPORT, run
from tests.repin.helpers import listing, pinned
from uiprobe.crawl_driver import STOP_ERROR, STOP_NOT_SENT
from uiprobe.crawl_driver.person import NOT_STARTED, needs_person
from uiprobe.device import Device
from uiprobe.errors import DumpError

if TYPE_CHECKING:
    from pathlib import Path

OWN = {SHOP, "com.example.helper"}


def _note(words: str) -> str:
    return (
        f'Note: "uiprobe: the crawl stopped and needs a person: {words};'
        ' fix the device, then start a new run"'
    )


def _notes(out: Path) -> list[str]:
    text = (out / "summary.txt").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.startswith("Note: ")]


# -- the words ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reason", "refused", "front", "words"),
    [
        ("keyboard_stuck", "", SHOP, "the keyboard did not go away"),
        ("dump_failed_repeatedly", "", None, "the screen could not be read"),
        ("relaunch_limit", "", "com.example.other", "another app stayed in front"),
        (
            "relaunch_limit",
            "",
            SHOP,
            "the app could not be brought back after 3 restarts",
        ),
        (
            "relaunch_limit",
            "",
            "com.example.helper",
            "the app could not be brought back after 3 restarts",
        ),
        (
            "relaunch_limit",
            "",
            None,
            "the app could not be brought back after 3 restarts",
        ),
        ("not_sent", "back", SHOP, "a BACK was refused at the last check"),
        ("not_sent", "relaunch", SHOP, "an app restart was refused at the last check"),
        ("not_sent", "start", None, "the app could not be started at the last check"),
    ],
)
def test_each_stop_that_needs_a_person_has_its_words(reason, refused, front, words):
    assert needs_person(reason, refused=refused, front=front, own=OWN) == words


@pytest.mark.parametrize(
    "reason",
    sorted(
        STOP_REASONS - {"relaunch_limit", "keyboard_stuck", "dump_failed_repeatedly"}
        | {"interrupted", STOP_ERROR}
    ),
)
def test_every_other_stop_needs_no_person(reason):
    assert needs_person(reason, refused="back", front="com.x", own=OWN) is None


def test_the_start_words_are_the_ones_the_cli_sends_nothing_for():
    assert (
        needs_person(STOP_NOT_SENT, refused="start", front=None, own=OWN) == NOT_STARTED
    )


# -- real runs ------------------------------------------------------------------------


def test_a_run_that_ends_by_itself_has_no_note(tmp_path, device, clock):
    out = tmp_path / "run"
    result = run(device, clock, out)
    assert result.stop_reason == "exhausted"
    assert result.needs_person is None
    assert "needs a person" not in (out / "summary.txt").read_text(encoding="utf-8")


def test_restarts_that_keep_landing_on_another_app(
    tmp_path, device, android, clock, monkeypatch
):
    original = device._launch_component

    def launch_into_another_app(*args, **kwargs):
        original(*args, **kwargs)
        android.show("ext1")

    monkeypatch.setattr(device, "_launch_component", launch_into_another_app)
    out = tmp_path / "run"
    result = run(device, clock, out)
    assert result.stop_reason == "relaunch_limit"
    assert result.needs_person == "another app stayed in front"
    assert _notes(out)[-1] == _note("another app stayed in front")


def test_a_screen_that_cannot_be_read(tmp_path, device, clock, monkeypatch):
    def failing_dump(_self: Device, **_kwargs: object) -> object:
        raise DumpError("uiautomator dump failed", details={"output": "x"})

    monkeypatch.setattr(Device, "dump", failing_dump)
    out = tmp_path / "run"
    result = run(device, clock, out)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert result.needs_person == "the screen could not be read"
    assert result.stop_after_reconnect is False
    assert _notes(out) == [_note("the screen could not be read")]


def test_a_back_refused_at_the_last_check(
    tmp_path, device, android, clock, monkeypatch
):
    original = device._launch_component

    def launch_into_another_app(*args, **kwargs):
        original(*args, **kwargs)
        android.show("ext1")  # the engine will want BACK

    monkeypatch.setattr(device, "_launch_component", launch_into_another_app)
    monkeypatch.setattr(device, "keyboard_shown", lambda: None)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=BACK_POLICY)
    assert result.stop_reason == "not_sent"
    assert result.needs_person == "a BACK was refused at the last check"
    assert _notes(out) == [
        'Note: "back was not sent: keyboard_unknown"',
        _note("a BACK was refused at the last check"),
    ]


@pytest.mark.usefixtures("android")
def test_a_first_launch_on_a_device_proven_again(
    tmp_path, fake_adb, clock, monkeypatch
):
    # The device comes back on a new number right before the force-stop: the
    # first launch is not sent, and the run ends.
    device = pinned(fake_adb)
    original = device.stop_app

    def renumber_then_stop(
        package: str, _send_by: float | None = None, _epoch: int | None = None
    ) -> None:
        listing(fake_adb, (TRANSPORT + 1, "device"))
        original(package, _send_by=_send_by, _epoch=_epoch)

    monkeypatch.setattr(device, "stop_app", renumber_then_stop)
    out = tmp_path / "run"
    result = run(device, clock, out)
    assert result.stop_reason == "not_sent"
    assert result.needs_person == NOT_STARTED
    assert result.stop_after_reconnect is True
    assert _notes(out)[-1] == _note(NOT_STARTED)
