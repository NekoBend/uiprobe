"""What a run folder holds about the text part of switch rows: the writer's
``uiprobe.switch_row/1`` lines, the check in ``uiprobe tree``, and how the
driver writes the engine's results (also when the run ends with an error).
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from types import MethodType, SimpleNamespace

import pytest

from tests.switch_row_screens import PKG, flag_flipped, page
from tests.test_tree import (
    Folder,
    _log,
    full_run,
    run_tree,
)
from uiprobe import runlog
from uiprobe.crawl import Back, CrawlEngine, Limits, Observation, Relaunch, Tap
from uiprobe.crawl_driver import _end
from uiprobe.crawl_driver.loop import _LoopMixin
from uiprobe.crawl_driver.observe import _ObserveMixin
from uiprobe.crawl_tree import GATE_WARNING
from uiprobe.guards import Policy
from uiprobe.runlog import RunWriter

SCREEN = "s-0123456789ab"
OTHER = "s-ba9876543210"


def row_line(folder, action_id=2, **more):
    folder.writer.write_switch_row(
        action_id,
        toggled=more.pop("toggled", False),
        title=more.pop("title", "Wi-Fi"),
        screen_id=SCREEN,
        to_screen_id=more.pop("to_screen_id", OTHER),
        before=False,
        after=more.pop("after", False),
        **more,
    )


def lines(folder):
    return [
        json.loads(x) for x in _log(folder).read_text(encoding="utf-8").splitlines()
    ]


# -- the writer -----------------------------------------------------------------------


def test_a_switch_row_line_has_its_own_schema_and_the_facts(tmp_path):
    folder = Folder(tmp_path)
    folder.start("tap", SCREEN)
    row_line(folder, 1, toggled="unknown", after=None, reason="the run ended")
    folder.end(OTHER)
    row_line(folder, 1, toggled=True, after=True, late=True)
    found = [x for x in lines(folder) if x["schema"] == "uiprobe.switch_row/1"]
    stamp = found[0].pop("recorded_at")
    assert stamp
    assert found[0] == {
        "schema": "uiprobe.switch_row/1",
        "action_id": 1,
        "toggled": "unknown",
        "title": "Wi-Fi",
        "screen_id": SCREEN,
        "to_screen_id": OTHER,
        "before": False,
        "reason": "the run ended",
    }
    assert (found[1]["toggled"], found[1]["after"], found[1]["late"]) == (
        True,
        True,
        True,
    )


def test_the_writer_names_only_a_tap_that_was_not_closed_as_not_sent(tmp_path):
    folder = Folder(tmp_path)
    assert not folder.writer.can_write_switch_row(1)
    folder.start("launch")
    assert not folder.writer.can_write_switch_row(1)  # not a tap
    folder.end(SCREEN)
    folder.start("tap", SCREEN)
    assert folder.writer.can_write_switch_row(2)
    folder.end(not_sent="covered")
    assert not folder.writer.can_write_switch_row(2)
    with pytest.raises(ValueError, match="start line of a tap"):
        row_line(folder, 2)
    with pytest.raises(ValueError, match="start line of a tap"):
        row_line(folder, 1)


def test_a_title_is_not_recorded_without_record_text(tmp_path):
    folder = Folder(tmp_path, record_text=False)
    folder.start("tap", SCREEN)
    row_line(folder, 1, title="Private name")
    text = _log(folder).read_text(encoding="utf-8")
    assert "Private name" not in text
    last = json.loads(text.splitlines()[-1])
    assert (last["title"], last["hidden"]) == ("", ["title"])


def test_the_values_are_checked(tmp_path):
    folder = Folder(tmp_path)
    folder.start("tap", SCREEN)
    with pytest.raises(ValueError, match="toggled"):
        row_line(folder, 1, toggled="maybe")
    with pytest.raises(ValueError, match="bools"):
        folder.writer.write_switch_row(
            1,
            toggled=True,
            title="x",
            screen_id=SCREEN,
            to_screen_id=None,
            before=1,  # ty: ignore[invalid-argument-type]
        )


# -- uiprobe tree accepts them --------------------------------------------------------


def test_tree_accepts_the_lines_wherever_they_fall_after_the_start(tmp_path, capsys):
    (tmp_path / "plain").mkdir()
    (tmp_path / "other").mkdir()
    plain = full_run(tmp_path / "plain")
    code, expected, _ = run_tree(capsys, str(plain.path))
    assert code == 0
    # the same run, with switch row lines of the tap 2 (it was sent), written
    # after its end line and after later lines
    other = full_run(tmp_path / "other", finish=False)
    for late in (False, True):
        other.writer.write_switch_row(
            2,
            toggled=late,
            title="Network",
            screen_id=SCREEN,
            to_screen_id=None,
            before=False,
            after=late,
            late=late,
        )
    other.finish()
    code, out, err = run_tree(capsys, str(other.path))
    assert (code, err) == (0, "")
    assert out == expected


def test_tree_gates_a_switch_row_line_that_is_not_as_written(tmp_path, capsys):
    (tmp_path / "base").mkdir()
    base = full_run(tmp_path / "base", finish=False)
    base.writer.write_switch_row(
        2,
        toggled=False,
        title="Network",
        screen_id=SCREEN,
        to_screen_id=None,
        before=False,
        after=False,
    )
    base.finish()
    good = _log(base).read_bytes().split(b"\n")[:-1]
    index = next(i for i, x in enumerate(good) if b"switch_row" in x)

    def broken(**changes):
        data = json.loads(good[index])
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        return (
            b"\n".join([*good[:index], json.dumps(data).encode(), *good[index + 1 :]])
            + b"\n"
        )

    for changes in (
        {"toggled": "maybe"},
        {"before": 1},
        {"after": "no"},
        {"screen_id": "s-xyz"},
        {"title": None},
        {"extra": 1},
        {"late": False},
        {"hidden": ["title"]},  # a title that is not blank
        {"action_id": 1},  # the launch is not a tap
        {"action_id": 99},  # no such action
    ):
        _log(base).write_bytes(broken(**changes))
        code, _, err = run_tree(capsys, str(base.path))
        assert code == 0
        assert err == f"uiprobe: warning: {GATE_WARNING}\n", changes


def test_tree_gates_a_line_before_its_start_or_for_a_tap_not_sent(tmp_path, capsys):
    (tmp_path / "base").mkdir()
    base = full_run(tmp_path / "base", finish=False)
    base.writer.write_switch_row(
        2,
        toggled=False,
        title="Network",
        screen_id=SCREEN,
        to_screen_id=None,
        before=False,
        after=False,
    )
    base.finish()
    raw = _log(base).read_bytes().split(b"\n")[:-1]
    row = next(i for i, x in enumerate(raw) if b"switch_row" in x)
    moved = [raw[row], *raw[:row], *raw[row + 1 :]]  # before every start line
    _log(base).write_bytes(b"\n".join(moved) + b"\n")
    _, _, err = run_tree(capsys, str(base.path))
    assert err == f"uiprobe: warning: {GATE_WARNING}\n"
    # a line that names the tap closed as not sent (action 10 of full_run)
    not_sent = json.loads(raw[row])
    not_sent["action_id"] = next(
        json.loads(x)["action_id"] for x in raw if b'"not_sent"' in x
    )
    _log(base).write_bytes(b"\n".join([*raw, json.dumps(not_sent).encode()]) + b"\n")
    _, _, err = run_tree(capsys, str(base.path))
    assert err == f"uiprobe: warning: {GATE_WARNING}\n"


# -- the driver's seams ---------------------------------------------------------------


class Stub:
    """Just enough of a `_Run` for `write_row_parts`, `end_not_sent` and `_end`."""

    def __init__(self, engine, writer):
        self.engine = engine
        self.writer = writer
        self._row_parts_written = 0
        self.notes = []
        self.not_sent = {}
        self.cover_unknown = None
        self.cover_rule = None
        self.device = SimpleNamespace(repins=[], serial="emulator-5554", pin_epoch=0)
        self._row_part_epoch = 0
        self.check_row_part_epoch = MethodType(_ObserveMixin.check_row_part_epoch, self)
        self.repins_before = 0
        self.write_row_parts = MethodType(_ObserveMixin.write_row_parts, self)
        self.end_not_sent = MethodType(_LoopMixin.end_not_sent, self)
        self.unreadable_note = MethodType(_LoopMixin.unreadable_note, self)
        self.unreadable_screens = 0
        # What `_end` reads for a stop that needs a person.
        self.stop_refused = ""
        self.last_foreground = None
        self.package = "com.example.shop"
        self.also = frozenset()

    def count(self):
        return 1, self.writer.starts_written


_OPEN: list[RunWriter] = []


@pytest.fixture(autouse=True)
def _close_writers():
    yield
    while _OPEN:
        _OPEN.pop().close()


def make(tmp_path, *, text=True, back_on_other_screens=False):
    engine = CrawlEngine(
        PKG,
        Policy(
            press_row_part_of_switch_rows=True,
            back_on_other_screens=back_on_other_screens,
        ),
        Limits(),
        started_at=0.0,
    )
    writer = RunWriter.create(
        tmp_path / "run",
        package=PKG,
        limits=Limits(),
        deny_words=[],
        serial="emulator-5554",
        record_text=text,
    )
    engine.start()
    _OPEN.append(writer)
    return Stub(engine, writer), engine, writer


def seen(screen, now=0.0):
    return Observation(screen, PKG, keyboard_shown=False, now=now)


def approved_tap(stub, engine, screen, writer_action_id):
    """The driver's order of events for a tap: its start line, the writer's id
    given to the engine, then the gate's re-check."""
    tap = engine.next(seen(screen))
    assert isinstance(tap, Tap)
    stub.writer.write_transition_start(
        writer_action_id, "tap", screen.screen_id, None, tap.point
    )
    engine.note_action_id(writer_action_id)
    assert engine.recheck(tap, seen(screen, 0.1))
    return tap


def test_a_run_that_ends_with_a_send_that_raised_records_unknown_and_says_so(tmp_path):
    screen = page(("samsung", "Wi-Fi", False))
    stub, engine, writer = make(tmp_path)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    approved_tap(stub, engine, screen, 2)  # the device took it; the send raised
    _end(stub, writer, "error", quiet=True, error_code="adb_error")
    records = lines_of(tmp_path / "run" / "transitions.jsonl")
    row = [x for x in records if x["schema"] == "uiprobe.switch_row/1"]
    assert [(x["action_id"], x["toggled"]) for x in row] == [(2, "unknown")]
    assert "ended" in row[0]["reason"]
    summary = (tmp_path / "run" / "summary.txt").read_text(encoding="utf-8")
    assert "is unknown" in summary
    assert "no more row parts were pressed" in summary
    assert engine.row_parts_stopped
    # and uiprobe tree reads the folder without a warning
    from uiprobe import cli

    assert cli.run(["tree", str(tmp_path / "run")]) == 0


def lines_of(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_a_press_closed_as_not_sent_is_released_and_leaves_no_line(tmp_path):
    screen = page(("samsung", "Wi-Fi", False))
    stub, engine, writer = make(tmp_path)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    approved_tap(stub, engine, screen, 2)
    stub.end_not_sent(2, "focus_changed")  # the gate refused after the re-check
    _end(stub, writer, "interrupted", quiet=True)
    assert [
        x
        for x in lines_of(tmp_path / "run" / "transitions.jsonl")
        if x["schema"] == "uiprobe.switch_row/1"
    ] == []
    assert engine.row_part_results == ()
    assert "row" not in (tmp_path / "run" / "summary.txt").read_text(encoding="utf-8")


def test_a_change_is_written_with_the_writers_id_and_noted_in_the_summary(tmp_path):
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    stub, engine, writer = make(tmp_path)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    tap = approved_tap(stub, engine, screen, 2)
    engine.tap_sent(tap)
    flipped = flag_flipped(screen, "r0s", checked=True)
    engine.next(seen(flipped, 1.0))
    writer.write_transition_end(2, flipped.screen_id)
    stub.write_row_parts()
    _end(stub, writer, "exhausted", quiet=False)
    records = lines_of(tmp_path / "run" / "transitions.jsonl")
    row = [x for x in records if x["schema"] == "uiprobe.switch_row/1"]
    assert [(x["action_id"], x["toggled"], x["before"], x["after"]) for x in row] == [
        (2, True, False, True)
    ]
    summary = (tmp_path / "run" / "summary.txt").read_text(encoding="utf-8")
    assert "the switch of the row pressed in action 2" in summary
    assert "may stay changed until someone sets it back" in summary
    assert "Wi-Fi" not in summary.split("\n\n")[0]  # no title in the notes


def test_nothing_is_written_when_a_result_has_no_tap_line_to_hang_on(tmp_path):
    screen = page(("samsung", "Wi-Fi", False))
    stub, engine, _writer = make(tmp_path)
    tap = engine.next(seen(screen))
    assert isinstance(tap, Tap)
    engine.note_action_id(5)  # the start line of action 5 was never written
    assert engine.recheck(tap, seen(screen, 0.1))
    engine.finish_row_parts("the run ended")
    stub.write_row_parts()
    assert len(engine.row_part_results) == 1  # still a result, for the notes
    assert not (tmp_path / "run" / "transitions.jsonl").exists()


def _pressed_and_flipped(tmp_path):
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    stub, engine, writer = make(tmp_path)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    tap = approved_tap(stub, engine, screen, 2)
    engine.tap_sent(tap)
    return screen, stub, engine, writer


def rows_written(tmp_path):
    return [
        x
        for x in lines_of(tmp_path / "run" / "transitions.jsonl")
        if x["schema"] == "uiprobe.switch_row/1"
    ]


def test_an_interrupt_before_the_append_does_not_lose_the_record(tmp_path, monkeypatch):
    screen, stub, engine, writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    assert len(engine.row_part_results) == 1

    def interrupted(*_args, **_kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(writer, "write_switch_row", interrupted)
        with pytest.raises(KeyboardInterrupt):
            stub.write_row_parts()
    assert stub._row_parts_written == 0  # not counted: nothing is on disk
    stub.write_row_parts()  # what the run's end does
    assert [x["toggled"] for x in rows_written(tmp_path)] == [True]
    assert stub._row_parts_written == 1


def test_an_interrupt_after_the_append_does_not_write_the_record_twice(
    tmp_path, monkeypatch
):
    screen, stub, engine, writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    assert len(engine.row_part_results) == 1
    real = writer.write_switch_row

    def interrupted(*args, **kwargs):
        real(*args, **kwargs)  # the line is on disk
        raise KeyboardInterrupt  # before the driver counts it

    with monkeypatch.context() as patch:
        patch.setattr(writer, "write_switch_row", interrupted)
        with pytest.raises(KeyboardInterrupt):
            stub.write_row_parts()
    assert stub._row_parts_written == 0
    # what the driver does on KeyboardInterrupt: write what is left, then end
    assert _end(stub, writer, "interrupted", quiet=True)
    assert [x["toggled"] for x in rows_written(tmp_path)] == [True]
    assert stub._row_parts_written == 1
    assert (tmp_path / "run" / "run.json").is_file()


def test_an_interrupt_right_after_the_append_leaves_one_line(tmp_path, monkeypatch):
    screen, stub, engine, writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    real = writer._append

    def interrupted(*args, **kwargs):
        real(*args, **kwargs)  # the line is on disk
        raise KeyboardInterrupt  # before the writer records it

    with monkeypatch.context() as patch:
        patch.setattr(writer, "_append", interrupted)
        with pytest.raises(KeyboardInterrupt):
            stub.write_row_parts()
    _end(stub, writer, "interrupted", quiet=True)  # whatever the writer's state
    assert [x["toggled"] for x in rows_written(tmp_path)] == [True]


def test_an_interrupt_in_the_writers_checks_leaves_the_line_to_the_end(
    tmp_path, monkeypatch
):
    screen, stub, engine, writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))

    def interrupted():
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(writer, "_check_usable", interrupted)
        with pytest.raises(KeyboardInterrupt):
            stub.write_row_parts()
    assert _end(stub, writer, "interrupted", quiet=True)  # the writer is usable
    assert [x["toggled"] for x in rows_written(tmp_path)] == [True]
    assert (tmp_path / "run" / "run.json").is_file()


def test_a_retry_a_second_later_does_not_write_the_line_again(tmp_path, monkeypatch):
    clock = [datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)]
    monkeypatch.setattr(runlog, "_now", lambda: clock[0])
    screen, stub, engine, writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    real = writer.write_switch_row

    def interrupted(*args, **kwargs):
        real(*args, **kwargs)  # the line is on disk
        raise KeyboardInterrupt  # before the driver counts it

    with monkeypatch.context() as patch:
        patch.setattr(writer, "write_switch_row", interrupted)
        with pytest.raises(KeyboardInterrupt):
            stub.write_row_parts()
    clock[0] += timedelta(seconds=1)  # the retry's recorded_at differs
    assert _end(stub, writer, "interrupted", quiet=True)
    rows = rows_written(tmp_path)
    assert [(x["toggled"], x["recorded_at"]) for x in rows] == [
        (True, "2026-12-11T12:00:00+00:00")
    ]


def test_a_move_of_the_transport_between_the_agreeing_reads_is_unknown(tmp_path):
    screen, stub, engine, _writer = _pressed_and_flipped(tmp_path)
    engine.next(seen(screen, 1.0))  # the first agreeing read
    stub.device.pin_epoch = 1  # the device was proven again
    stub.write_row_parts()
    engine.next(seen(screen, 2.5))  # the second would have proved "no change"
    stub.write_row_parts()
    assert [x["toggled"] for x in rows_written(tmp_path)] == ["unknown"]
    assert engine.row_parts_stopped


OTHER_PKG = "com.sec.android.app.launcher"


def another_apps_page():
    """A page of another package (as Edge panels opens), with rows that a
    press could hit."""
    return dataclasses.replace(
        page(("plain", "Panels", False), ("plain", "Handle", False)),
        package=OTHER_PKG,
        activity=".EdgeSettingMainActivity",
    )


def test_a_row_part_press_that_opens_another_app_is_answered_by_a_relaunch(tmp_path):
    screen, stub, engine, _writer = _pressed_and_flipped(tmp_path)
    foreign = Observation(another_apps_page(), OTHER_PKG, keyboard_shown=False, now=1.0)
    # off the target: only a relaunch (no BACK by default), never a tap there
    assert isinstance(engine.next(foreign), Relaunch)
    # the watch waits: no result and no stop yet, the other page proves nothing
    stub.write_row_parts()
    assert rows_written(tmp_path) == []
    assert not engine.row_parts_stopped
    # the app was started again before "no change" was proved: unknown, and the
    # feature stops for the run
    after = engine.next(seen(screen, 2.0))
    assert not isinstance(after, Tap) or after.element_id != "r0"  # not the row again
    stub.write_row_parts()
    rows = rows_written(tmp_path)
    assert [x["toggled"] for x in rows] == ["unknown"]
    assert rows[0]["reason"] == "the app was started again"
    assert engine.row_parts_stopped


def test_with_back_on_other_screens_the_watch_waits_for_the_page_it_came_from(
    tmp_path,
):
    screen, stub, engine, _writer = _pressed_and_flipped_with_back(tmp_path)
    foreign = Observation(another_apps_page(), OTHER_PKG, keyboard_shown=False, now=1.0)
    assert isinstance(engine.next(foreign), Back)  # BACK, never a tap there
    stub.write_row_parts()
    assert rows_written(tmp_path) == []
    assert not engine.row_parts_stopped
    engine.next(seen(screen, 2.0))  # back on the pressed page: the first read
    engine.next(seen(screen, 3.5))  # the agreeing read a second later
    stub.write_row_parts()
    assert [x["toggled"] for x in rows_written(tmp_path)] == [False]
    assert not engine.row_parts_stopped


def _pressed_and_flipped_with_back(tmp_path):
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    stub, engine, writer = make(tmp_path, back_on_other_screens=True)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    tap = approved_tap(stub, engine, screen, 2)
    engine.tap_sent(tap)
    return screen, stub, engine, writer


def test_a_change_of_another_switch_is_recorded_and_noted_as_such(tmp_path):
    screen = page(("samsung", "Wi-Fi", False), ("samsung", "Bluetooth", False))
    stub, engine, writer = make(tmp_path)
    writer.write_transition_start(1, "launch")
    writer.write_transition_end(1, screen.screen_id)
    tap = approved_tap(stub, engine, screen, 2)
    engine.tap_sent(tap)
    flipped = flag_flipped(screen, "r1s", checked=True)  # the other row's switch
    engine.next(seen(flipped, 1.0))
    writer.write_transition_end(2, flipped.screen_id)
    stub.write_row_parts()
    _end(stub, writer, "exhausted", quiet=False)
    row = rows_written(tmp_path)
    assert [(x["toggled"], x["reason"]) for x in row] == [
        (True, "another switch changed")
    ]
    summary = (tmp_path / "run" / "summary.txt").read_text(encoding="utf-8")
    assert (
        "a switch, check box or radio button other than the one of the row pressed "
        f"in action 2 on screen {screen.screen_id} changed after that press; if it "
        "is a setting, it may stay changed until someone sets it back (the crawl "
        "never presses a switch); no more row parts were pressed"
    ) in summary
    assert "the switch of the row pressed" not in summary
