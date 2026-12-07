"""Cases a strict check of the first version found: a coordinate tap cannot
make sure which switch is under the point when it lands, so every checkable
element of the screen is watched, and anything that cannot be matched one to
one is "unknown" (never "no change")."""

from __future__ import annotations

from tests.crawl.test_switch_rows import engine, press, proof, results, seen
from tests.switch_row_screens import clone, flag_flipped, page, retitled
from uiprobe.crawl import Tap
from uiprobe.guards import Policy


def two_rows(*, first=False, second=False):
    return page(("samsung", "Alpha", first), ("samsung", "Beta", second))


def test_a_neighbouring_switch_that_flips_is_a_change_not_no_change():
    screen = two_rows()
    eng = engine()
    press(eng, screen, action_id=3)
    # the tap landed on the neighbouring switch: the watched one is unchanged
    eng.next(seen(flag_flipped(screen, "r1s", checked=True), 1.0))
    (found,) = results(eng)
    assert (found.toggled, found.before, found.after) == (True, False, False)
    assert found.reason == "another switch changed"
    assert eng.row_parts_stopped


def test_a_neighbouring_switch_that_flips_is_found_in_the_last_read_too():
    screen = page(
        ("samsung", "Alpha", False),
        ("samsung", "Beta", False),
        ("plain", "Other", False),
    )
    eng = engine()
    press(eng, screen, action_id=3)
    proof(eng, screen, 1.0)
    assert [r.toggled for r in results(eng)] == [False]
    eng.read_before_end(seen(flag_flipped(screen, "r1s", checked=True), 6.0))
    assert [(r.toggled, r.late) for r in results(eng)] == [(False, False), (True, True)]


def test_two_look_alike_rows_that_swap_places_are_not_no_change():
    screen = page(("samsung", "Option", False), ("samsung", "Option", False))
    eng = engine()
    press(eng, screen, action_id=2)
    # the pressed row flipped and now stands second; the unchanged one first
    swapped = page(("samsung", "Option", False), ("samsung", "Option", True))
    eng.next(seen(swapped, 1.0))
    eng.next(seen(swapped, 2.5))
    assert [r.toggled for r in results(eng)] == [True]
    assert eng.row_parts_stopped


def test_a_title_that_changed_after_no_change_is_unknown():
    screen = page(
        ("samsung", "Mode", False), ("plain", "Other", False), ("plain", "More", False)
    )
    eng = engine()
    press(eng, screen, action_id=2)
    proof(eng, screen, 1.0)
    assert [r.toggled for r in results(eng)] == [False]
    renamed = retitled(
        flag_flipped(screen, "r0s", checked=True), "r0ti", "Mode enabled"
    )
    eng.next(seen(renamed, 6.0))
    assert [r.toggled for r in results(eng)] == [False, "unknown"]
    assert eng.row_parts_stopped
    # and the row is not pressed again
    assert not any(
        isinstance(a, Tap) and a.element_id == "r0"
        for a in (eng.next(seen(renamed, 8.0)),)
    )


def test_a_title_that_changed_before_the_proof_is_unknown():
    screen = page(("samsung", "Mode", False))
    eng = engine()
    press(eng, screen, action_id=2)
    eng.next(seen(retitled(screen, "r0ti", "Mode enabled"), 1.0))
    (found,) = results(eng)
    assert found.toggled == "unknown"


def test_a_checkable_element_that_appears_is_unknown_not_no_change():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=2)
    grown = page(
        ("samsung", "Wi-Fi", False),
        ("plain", "Other", False),
        ("samsung", "New", False),
    )
    assert grown.screen_id != screen.screen_id
    eng.next(seen(grown, 1.0))
    eng.next(seen(grown, 2.5))
    assert [r.toggled for r in results(eng)] == ["unknown"]
    assert eng.row_parts_stopped


def test_a_checkable_element_that_disappears_is_unknown():
    screen = page(("samsung", "Wi-Fi", False), ("samsung", "Beta", False))
    eng = engine()
    press(eng, screen, action_id=2)
    eng.next(seen(page(("samsung", "Wi-Fi", False), ("plain", "Beta", False)), 1.0))
    assert [r.toggled for r in results(eng)] == ["unknown"]


def test_a_press_is_refused_when_two_checkable_elements_cannot_be_told_apart():
    one = page(("samsung", "Alpha", False))
    base = next(e for e in one.elements if e.id == "r0ti")
    extra = []
    for n in range(2):
        extra += [
            clone(
                base,
                id=f"p{n}",
                parent="root",
                text="P",
                resource_id="",
                bounds=base.bounds,
            ),
            clone(
                base,
                id=f"t{n}",
                parent="root",
                text="",
                resource_id="",
                flags=("checkable",),
                bounds=base.bounds,
            ),
            clone(
                base,
                id=f"n{n}",
                parent="root",
                text="N",
                resource_id="",
                bounds=base.bounds,
            ),
        ]
    dup = page(("samsung", "Alpha", False), extra=extra)
    eng = engine()
    assert not isinstance(eng.next(seen(dup)), Tap)
    assert results(eng) == ()


def test_a_reconnect_between_the_two_agreeing_reads_is_unknown():
    screen = page(("samsung", "Wi-Fi", False), ("plain", "Other", False))
    eng = engine()
    press(eng, screen, action_id=2)
    eng.next(seen(screen, 1.0))  # the first agreeing read
    eng.interrupt_row_parts("the device was proven again")
    eng.next(seen(screen, 2.5))  # the second one proves nothing now
    (found,) = results(eng)
    assert (found.toggled, found.reason) == ("unknown", "the device was proven again")
    assert eng.row_parts_stopped


def test_a_stop_after_the_last_dump_with_a_watch_open_is_unknown_or_a_change():
    screen = one_screen()
    eng = engine()
    press(eng, screen, action_id=2)
    eng.read_before_end(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    assert [r.toggled for r in results(eng)] == [True]
    other = engine()
    press(other, screen, action_id=2)
    other.read_before_end(seen(screen, 1.0))
    other.finish_row_parts("the run ended")
    assert [r.toggled for r in results(other)] == ["unknown"]


def one_screen():
    return page(("samsung", "Wi-Fi", False))


def test_row_parts_are_off_without_the_window_check():
    screen = one_screen()
    eng = engine(Policy(press_row_part_of_switch_rows=True, check_tap_window=False))
    assert not isinstance(eng.next(seen(screen)), Tap)


def _pressed_switch_gone_and_the_other_flipped():
    """A read where the pressed row has no switch any more and the other row's
    switch is on."""
    return page(("plain", "Alpha", False), ("samsung", "Beta", True))


def test_an_unreadable_pressed_switch_with_another_change_is_not_the_rows_own():
    from uiprobe.crawl_driver.helpers import row_part_notes

    screen = two_rows()
    eng = engine()
    press(eng, screen, action_id=3)
    eng.next(seen(_pressed_switch_gone_and_the_other_flipped(), 1.0))
    (found,) = results(eng)
    assert (found.toggled, found.after, found.late) == (True, None, False)
    assert found.reason == "another switch changed"
    assert eng.row_parts_stopped
    (note,) = row_part_notes(results(eng))
    assert note.startswith(
        "a switch, check box or radio button other than the one of the row"
    )
    assert "the switch of the row pressed" not in note


def test_the_same_found_late_is_not_the_rows_own_either():
    from uiprobe.crawl_driver.helpers import row_part_notes

    screen = page(
        ("samsung", "Alpha", False),
        ("samsung", "Beta", False),
        ("plain", "Other", False),
    )
    eng = engine()
    press(eng, screen, action_id=3)
    proof(eng, screen, 1.0)
    assert [r.toggled for r in results(eng)] == [False]
    gone = page(
        ("plain", "Alpha", False), ("samsung", "Beta", True), ("plain", "Other", False)
    )
    eng.read_before_end(seen(gone, 6.0))
    late = results(eng)[-1]
    assert (late.toggled, late.late, late.after) == (True, True, None)
    assert late.reason == "another switch changed"
    note = row_part_notes((late,))[0]
    assert "changed after that press (found by a later read);" in note
    assert "the switch of the row pressed" not in note


def test_the_rows_own_switch_seen_changed_keeps_an_empty_reason():
    screen = two_rows()
    eng = engine()
    press(eng, screen, action_id=3)
    eng.next(seen(flag_flipped(screen, "r0s", checked=True), 1.0))
    (found,) = results(eng)
    assert (found.toggled, found.after, found.reason) == (True, True, "")


def _with_a_checked_look_alike(*, twin_checked=True):
    """The same page with a second Alpha row, whose neighbours are the same, so
    that its switch has the pressed switch's key (the rows around are refused
    by a deny word, so only Alpha can be pressed)."""
    return page(
        ("plain", "Delete", False),
        ("samsung", "Alpha", False),
        ("plain", "Delete", False),
        ("samsung", "Alpha", twin_checked),
        ("plain", "Delete", False),
    )


def _alpha_between_refused_rows():
    return page(
        ("plain", "Delete", False),
        ("samsung", "Alpha", False),
        ("plain", "Delete", False),
    )


def test_a_checked_look_alike_beside_the_pressed_switch_is_not_attributed():
    from uiprobe.crawl_driver.helpers import row_part_notes

    eng = engine()
    press(eng, _alpha_between_refused_rows(), action_id=3)
    eng.next(seen(_with_a_checked_look_alike(), 1.0))
    (found,) = results(eng)
    assert (found.toggled, found.after, found.late) == (True, None, False)
    assert found.reason == "which switch changed cannot be told"
    assert eng.row_parts_stopped
    (note,) = row_part_notes(results(eng))
    assert note == (
        f"a switch, check box or radio button on screen {found.screen_id} changed"
        " after the row press in action 3; which one cannot be told; if it is a"
        " setting, it may stay changed until someone sets it back (the crawl never"
        " presses a switch); no more row parts were pressed"
    )


def test_the_same_found_late_is_not_attributed_either():
    from uiprobe.crawl_driver.helpers import row_part_notes

    screen = _alpha_between_refused_rows()
    eng = engine()
    press(eng, screen, action_id=3)
    proof(eng, screen, 1.0)
    assert [r.toggled for r in results(eng)] == [False]
    eng.read_before_end(seen(_with_a_checked_look_alike(), 6.0))
    late = results(eng)[-1]
    assert (late.toggled, late.late, late.after) == (True, True, None)
    assert late.reason == "which switch changed cannot be told"
    assert row_part_notes((late,))[0].endswith(
        "after the row press in action 3 (found by a later read); which one cannot"
        " be told; if it is a setting, it may stay changed until someone sets it back"
        " (the crawl never presses a switch); no more row parts were pressed"
    )
