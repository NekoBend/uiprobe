"""The engine's handling of switch rows pressed at their text part
(`uiprobe.crawl.rowpart`): the six ways an earlier attempt missed a change
(A to F), the fail-closed stop, and the setting off.

Screens are invented (`tests/switch_row_screens.py`).
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.switch_row_goldens import drive_static, screens
from tests.switch_row_screens import (
    PKG,
    clone,
    flag_flipped,
    page,
    retitled,
    s26_connections,
    scrolled_up,
    top_of,
)
from uiprobe.crawl import (
    CrawlEngine,
    Launch,
    Limits,
    Observation,
    Relaunch,
    Reread,
    RowPartResult,
    Stop,
    Tap,
)
from uiprobe.guards import Policy

ON = Policy(press_row_part_of_switch_rows=True)
DATA = Path(__file__).parent.parent / "data"


def engine(policy=ON, limits=None):
    eng = CrawlEngine(PKG, policy, limits or Limits(), started_at=0.0)
    assert eng.start() == Launch()
    return eng


def seen(screen, now=0.0):
    return Observation(screen, PKG, keyboard_shown=False, now=now)


def press(eng, screen, now=0.0, *, gate=None, action_id=None):
    """Take the next tap on ``screen``, recheck it on ``gate`` (default: the
    same screen) and send it."""
    tap = eng.next(seen(screen, now))
    assert isinstance(tap, Tap), tap
    if action_id is not None:
        eng.note_action_id(action_id)
    assert eng.recheck(tap, seen(gate or screen, now + 0.1))
    eng.tap_sent(tap)
    return tap


def proof(eng, screen, now):
    """Two reads of ``screen`` a second and a half apart after a press (what is
    pressed in between stays on the page): the second one agrees with the
    first. Returns what the engine does after the second."""
    first = eng.next(seen(screen, now))
    if isinstance(first, Tap):
        assert eng.recheck(first, seen(screen, now + 0.1))
        eng.tap_sent(first)
    else:
        assert isinstance(first, Reread), first
    return eng.next(seen(screen, now + 1.5))


SAMSUNG = ("samsung", "Wi-Fi", False)


def one_row(*, checked=False):
    return page(("samsung", "Wi-Fi", checked))


def results(eng):
    return eng.row_part_results


# -- the press itself ---------------------------------------------------------------


def test_the_engine_presses_the_text_part_and_not_the_switch():
    screen = one_row()
    eng = engine()
    tap = eng.next(seen(screen))
    assert isinstance(tap, Tap)
    switch = next(e for e in screen.elements if e.id == "r0s")
    divider = next(e for e in screen.elements if e.id == "r0d")
    assert tap.point[0] < divider.bounds.left < switch.bounds.left
    assert tap.element_id == "r0"


def test_off_the_same_page_is_not_pressed_at_all():
    eng = engine(Policy())
    action = eng.next(seen(one_row()))
    assert not isinstance(action, Tap)
    assert results(eng) == ()
    assert eng.row_parts_stopped == ""


def test_an_unchanged_switch_is_false_after_two_agreeing_reads_a_second_apart():
    screen = one_row()
    eng = engine()
    press(eng, screen, action_id=7)
    after = proof(eng, screen, 1.0)
    assert isinstance(after, Stop)  # nothing left to press
    assert results(eng) == (
        RowPartResult(
            action_id=7,
            toggled=False,
            title="Wi-Fi",
            screen_id=screen.screen_id,
            to_screen_id=screen.screen_id,
            before=False,
            after=False,
        ),
    )
    assert eng.row_parts_stopped == ""


def test_one_read_is_not_proof_without_a_second_one_a_second_later():
    screen = one_row()
    eng = engine()
    press(eng, screen)
    eng.next(seen(screen, 1.0))
    eng.next(seen(screen, 1.4))  # less than a second after the first
    assert results(eng) == ()


def test_a_row_is_pressed_once_even_when_its_shape_changes_afterwards():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen)
    proof(eng, screen, 1.0)
    # the same row with a summary line: another anchor and fingerprint, the
    # same package, activity, place and title
    summarised = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    row = [e for e in summarised.elements if e.id.startswith("r0")]
    assert row
    from tests.switch_row_screens import samsung_row, settings_screen

    again = settings_screen(
        [
            samsung_row("r0", top_of(0), "Wi-Fi", summary="Connected"),
            [e for e in summarised.elements if e.id.startswith("r1")],
        ]
    )
    taps = []
    obs = seen(again, 6.0)
    for _ in range(4):
        action = eng.next(obs)
        if not isinstance(action, Tap):
            break
        taps.append(action.element_id)
        assert eng.recheck(action, obs)
        eng.tap_sent(action)
        obs = seen(again, obs.now + 1.5)
    assert "r0" not in taps


# -- A: a look-alike row must not take over the answer ------------------------------


def test_a_two_identical_rows_the_flip_is_found_on_the_row_that_was_pressed():
    screen = page(("samsung", "Option", False), ("samsung", "Option", True))
    eng = engine()
    tap = press(eng, screen, action_id=3)
    assert tap.element_id == "r0"
    # the first row flips on and the second flips off: the rows swap their states
    swapped = flag_flipped(
        flag_flipped(screen, "r0s", checked=True), "r1s", checked=False
    )
    action = eng.next(seen(swapped, 1.0))
    assert not isinstance(action, Tap)
    (found,) = results(eng)
    assert (found.action_id, found.toggled, found.before, found.after) == (
        3,
        True,
        False,
        True,
    )
    assert eng.row_parts_stopped


def test_rows_that_cannot_be_told_apart_are_never_pressed():
    rows = [
        ("plain", "Before", False),
        ("samsung", "Option", False),
        ("plain", "After", False),
    ]
    screen = page(*rows, *rows)
    eng = engine()
    taps = []
    obs = seen(screen)
    for _ in range(12):
        action = eng.next(obs)
        if isinstance(action, Stop):
            break
        assert isinstance(action, Tap)
        taps.append(action.element_id)
        assert eng.recheck(action, obs)
        eng.tap_sent(action)
        obs = seen(screen, obs.now + 1.0)
    assert not {"r1", "r4"} & set(taps)
    assert results(eng) == ()
    skipped = {s.reasons for s in eng.records.skipped}
    assert ("toggle",) in skipped


# -- B: the uniqueness is checked again in the read right before the send ------------


def test_look_alike_rows_that_appear_before_the_send_refuse_the_press():
    # the row "Option" is unique when planned; before the send "Option2" is
    # renamed "Option" and has the same neighbours, so the anchor repeats
    rows = [
        ("plain", "Before", False),
        ("samsung", "{}", False),
        ("plain", "After", False),
    ]
    planned = page(
        *rows[:1],
        ("samsung", "Option", False),
        *rows[2:],
        *rows[:1],
        ("samsung", "Option2", False),
        *rows[2:],
    )
    eng = engine()
    first = eng.next(seen(planned))
    assert isinstance(first, Tap)
    assert first.element_id == "r0"
    assert eng.recheck(first, seen(planned, 0.1))
    eng.tap_sent(first)
    tap = eng.next(seen(planned, 1.0))
    assert isinstance(tap, Tap)
    assert tap.element_id == "r1"
    twin = page(
        *rows[:1],
        ("samsung", "Option", False),
        *rows[2:],
        *rows[:1],
        ("samsung", "Option", False),
        *rows[2:],
    )
    assert eng.recheck(tap, seen(twin, 1.1)) is False
    assert results(eng) == ()
    assert eng.row_parts_stopped == ""


def test_a_row_that_changed_its_neighbours_before_the_send_is_not_pressed():
    screen = page(("samsung", "Option", False), ("plain", "After", False))
    eng = engine()
    tap = eng.next(seen(screen))
    assert isinstance(tap, Tap)
    assert tap.element_id == "r0"
    changed = retitled(screen, "r1ti", "Renamed")
    assert eng.recheck(tap, seen(changed, 0.1)) is False


def test_a_first_row_flush_with_its_list_is_not_pressed_after_a_one_pixel_scroll():
    # the S26+ first row is planned at its text part; in the read right before
    # the send the list has moved by 1 px (still a centred divider, 60/61), so
    # the row's bounds and point differ and the press is refused
    screen = s26_connections()
    eng = engine()
    tap = eng.next(seen(screen))
    assert isinstance(tap, Tap)
    assert (tap.element_id, tap.point) == ("r0", (444, 383))
    assert eng.recheck(tap, seen(scrolled_up(screen, "list", 1), 0.1)) is False
    assert [
        s.reasons for s in eng.records.skipped if s.fingerprint == tap.fingerprint
    ] == [("changed_before_press",)]
    assert results(eng) == ()


# -- C: the screen id is not what finds the row -------------------------------------


def test_a_flip_that_changes_the_screen_id_is_found_and_the_row_not_pressed_again():
    screen = page(("samsung", "Wi-Fi", False))
    eng = engine()
    press(eng, screen, action_id=5)
    flipped = flag_flipped(screen, "r0s", checked=True)
    extra = clone(
        next(e for e in flipped.elements if e.id == "r0ti"),
        id="late",
        parent="root",
        text="",
        resource_id="",
        flags=(),
        bounds=type(flipped.elements[0].bounds)(30, 1700, 400, 1740),
    )
    grown = type(flipped)(
        flipped.serial,
        flipped.captured_at,
        flipped.package,
        flipped.activity,
        flipped.api_level,
        flipped.display,
        (*flipped.elements, extra),
    )
    assert grown.screen_id != screen.screen_id
    action = eng.next(seen(grown, 1.0))
    assert not (isinstance(action, Tap) and action.element_id == "r0")
    (found,) = results(eng)
    assert (found.toggled, found.screen_id, found.to_screen_id) == (
        True,
        screen.screen_id,
        grown.screen_id,
    )


def test_a_flip_that_adds_a_row_beside_it_is_unknown_at_the_end():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=2)
    grown = page(
        ("samsung", "Wi-Fi", True),
        ("plain", "Details", False),
        ("plain", "Other", False),
    )
    action = eng.next(seen(grown, 1.0))
    assert not any(isinstance(action, Tap) and action.element_id == "r0" for _ in (0,))
    # the row is missing on a screen with another id: still open, no verdict
    assert results(eng) == ()
    eng.finish_row_parts("the run ended")
    (found,) = results(eng)
    assert found.toggled == "unknown"
    assert eng.row_parts_stopped


# -- D: a later read still counts ---------------------------------------------------


def test_a_flip_found_after_no_change_is_recorded_late_and_stops_the_feature():
    screen = page(
        ("samsung", "Wi-Fi", False), ("plain", "Other", False), ("plain", "More", False)
    )
    eng = engine()
    press(eng, screen, action_id=4)
    proof(eng, screen, 1.0)
    assert [r.toggled for r in results(eng)] == [False]
    flipped = flag_flipped(screen, "r0s", checked=True)
    eng.next(seen(flipped, 5.0))
    assert [(r.toggled, r.late) for r in results(eng)] == [(False, False), (True, True)]
    assert eng.row_parts_stopped == "a switch changed"


def test_a_flip_visible_only_in_the_read_before_the_next_send_counts():
    screen = page(
        ("samsung", "Wi-Fi", False), ("plain", "Other", False), ("plain", "More", False)
    )
    eng = engine()
    press(eng, screen, action_id=4)
    cleared = proof(eng, screen, 1.0)
    assert isinstance(cleared, Tap)
    assert [r.toggled for r in results(eng)] == [False]
    flipped = flag_flipped(screen, "r0s", checked=True)
    eng.recheck(cleared, seen(flipped, 4.0))
    assert [r.toggled for r in results(eng)] == [False, True]
    assert results(eng)[1].late is True
    assert eng.row_parts_stopped


def test_the_first_read_already_showing_a_flip_is_a_change():
    screen = one_row()
    eng = engine()
    press(eng, screen, action_id=9)
    eng.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    assert [r.toggled for r in results(eng)] == [True]


# -- E: the watch exists before the send ---------------------------------------------


def test_a_press_whose_send_failed_after_the_tap_is_unknown_at_the_end():
    screen = one_row()
    eng = engine()
    tap = eng.next(seen(screen))
    eng.note_action_id(11)
    assert eng.recheck(tap, seen(screen, 0.1))
    # the device took the tap, then the send raised: tap_sent was never called
    eng.finish_row_parts("the run ended (error)")
    (found,) = results(eng)
    assert (found.action_id, found.toggled) == (11, "unknown")
    assert "ended" in found.reason
    assert eng.row_parts_stopped


def test_a_press_closed_as_not_sent_leaves_no_watch_and_no_result():
    screen = one_row()
    eng = engine()
    tap = eng.next(seen(screen))
    eng.note_action_id(11)
    assert eng.recheck(tap, seen(screen, 0.1))
    eng.release_row_part(11)
    eng.finish_row_parts("the run ended")
    assert results(eng) == ()
    assert eng.row_parts_stopped == ""


def test_a_tap_that_was_never_sent_is_dropped_with_its_watch():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    tap = eng.next(seen(screen))
    assert eng.recheck(tap, seen(screen, 0.1))
    # the driver never reports it; the engine goes on from a fresh read
    nxt = eng.next(seen(screen, 1.0))
    assert isinstance(nxt, Tap)
    eng.finish_row_parts("the run ended")
    assert results(eng) == ()


# -- F: nothing that happens later erases a result -----------------------------------


def test_a_change_is_not_erased_by_a_withdraw_or_by_later_reads():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=6)
    flipped = flag_flipped(screen, "r0s", checked=True)
    action = eng.next(seen(flipped, 1.0))
    found = results(eng)
    assert [r.toggled for r in found] == [True]
    assert eng.row_parts_stopped
    # an action handed out and taken back (the device had to be proven again)
    assert isinstance(action, Tap)
    assert action.element_id == "r1"
    eng.withdraw(action)
    assert results(eng) == found
    assert eng.row_parts_stopped
    # the switch is set back by hand; later reads show it as before
    back = eng.next(seen(screen, 5.0))
    assert isinstance(back, Tap)
    assert back.element_id == "r1"
    assert eng.recheck(back, seen(screen, 5.1))
    assert results(eng) == found
    assert eng.row_parts_stopped
    # and no row part is pressed any more, for any row
    other = page(("samsung", "Bluetooth", False))
    assert not isinstance(eng.next(seen(other, 6.0)), Tap)


def test_results_only_ever_grow():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=6)
    eng.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    before = results(eng)
    for now in (2.0, 3.0, 4.5):
        eng.next(seen(screen, now))
        assert results(eng)[: len(before)] == before


# -- fail closed: "unknown" stops the feature ----------------------------------------


def test_a_restart_of_the_app_while_open_is_unknown_and_stops():
    screen = one_row()
    eng = engine()
    press(eng, screen, action_id=2)
    launcher = Observation(
        page(("plain", "Apps", False), name="home"),
        "com.example.launcher",
        keyboard_shown=False,
        now=1.0,
    )
    assert isinstance(eng.next(launcher), Relaunch)
    eng.next(seen(screen, 3.0))
    (found,) = results(eng)
    assert found.toggled == "unknown"
    assert "started again" in found.reason
    assert eng.row_parts_stopped


def test_a_row_missing_on_its_own_screen_is_unknown():
    screen = one_row()
    eng = engine()
    press(eng, screen, action_id=2)
    eng.next(seen(retitled(screen, "r0ti", "Renamed"), 1.0))
    (found,) = results(eng)
    assert (found.toggled, found.reason) == (
        "unknown",
        "the row is missing on its screen",
    )


def test_a_look_alike_after_the_press_is_unknown():
    rows = [("plain", "Before", False), ("samsung", "Option", False)]
    screen = page(*rows, ("plain", "After", False))
    eng = engine()
    first = eng.next(seen(screen))
    assert isinstance(first, Tap)
    assert eng.recheck(first, seen(screen, 0.1))
    eng.tap_sent(first)
    tap = eng.next(seen(screen, 1.0))
    assert isinstance(tap, Tap)
    assert tap.element_id == "r1"
    assert eng.recheck(tap, seen(screen, 1.1))
    eng.tap_sent(tap)
    twin = page(
        *rows,
        ("plain", "After", False),
        *rows,
        ("plain", "After", False),
    )
    eng.next(seen(twin, 2.0))
    (found,) = results(eng)
    assert (found.toggled, found.reason) == ("unknown", "the row has a look-alike")


def test_a_reconnect_while_open_is_unknown_and_stops():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=2)
    action = eng.next(seen(screen, 1.0))
    # an unread proof is not asked for while a plain row can be pressed
    if isinstance(action, Reread):
        action = eng.next(seen(screen, 1.2))
    assert isinstance(action, Tap)
    eng.withdraw(action)
    (found,) = results(eng)
    assert (found.toggled, found.reason) == ("unknown", "the device was proven again")
    assert eng.row_parts_stopped


def test_the_number_of_actions_without_proof_is_twenty():
    from uiprobe.crawl import rowpart

    assert rowpart.WATCH_ACTIONS == 20
    assert rowpart.AGREE_SECONDS == 1.0


def test_actions_without_proof_are_unknown_after_the_limit(monkeypatch):
    from uiprobe.crawl import rowpart

    monkeypatch.setattr(rowpart, "WATCH_ACTIONS", 3)
    plain = [("plain", f"Row {n}", False) for n in range(6)]
    screen = page(("samsung", "Wi-Fi", False), *plain)
    eng = engine()
    press(eng, screen, action_id=2)
    now = 0.0  # the clock never moves: the agreeing read never comes
    for _ in range(8):
        action = eng.next(seen(screen, now))
        if isinstance(action, Reread):
            continue
        if not isinstance(action, Tap):
            break
        assert eng.recheck(action, seen(screen, now))
        eng.tap_sent(action)
        if results(eng):
            break
    (found,) = results(eng)
    assert (found.toggled, found.reason) == ("unknown", "no proof after 20 actions")
    assert eng.row_parts_stopped


def test_after_a_change_or_unknown_the_rows_are_skipped_with_the_old_reasons():
    screen = page(("samsung", "Wi-Fi", False), ("aosp", "Hotspot", False))
    eng = engine()
    press(eng, screen, action_id=2)
    eng.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    assert eng.row_parts_stopped
    action = eng.next(seen(page(("aosp", "Hotspot", False)), 2.0))
    assert not isinstance(action, Tap)
    reasons = {s.reasons for s in eng.records.skipped}
    assert ("toggle", "two_target_row") in reasons


def test_only_one_row_is_open_at_a_time_and_a_replay_never_presses_one():
    screen = page(("samsung", "Wi-Fi", False), ("aosp", "Hotspot", False))
    eng = engine()
    press(eng, screen, action_id=2)
    action = eng.next(seen(screen, 1.0))
    # Hotspot waits for the open watch; a re-read asks for the proof
    assert isinstance(action, Reread)
    assert results(eng) == ()


# -- the setting off is the engine of main ------------------------------------------


def test_off_the_engine_does_what_main_did_on_the_same_pages():
    """`engine_off_golden.json` was recorded with the engine of ``origin/main``
    (057cbbd): its taps, stops, skipped rows and transitions on static pages."""
    golden = json.loads((DATA / "engine_off_golden.json").read_text(encoding="utf-8"))
    pages = {n: s for n, s in screens().items() if n not in ("first_page", "subpage")}
    assert set(golden) == set(pages)
    for name, screen in pages.items():
        assert drive_static(screen, Policy()) == golden[name], name
        explicit = Policy(press_row_part_of_switch_rows=False)
        assert drive_static(screen, explicit) == golden[name], name


def test_the_row_taps_of_the_pages_are_new_only_with_the_setting_on():
    screen = screens()["mixed_rows"]
    off = drive_static(screen, Policy())
    on = drive_static(screen, ON)
    assert [t for t in on["log"] if t[0] == "tap"] != [
        t for t in off["log"] if t[0] == "tap"
    ]
    assert top_of(0) > 0
