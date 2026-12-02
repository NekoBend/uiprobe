"""Windows, overlays, the title, rotation and the wheel around a switch row."""

from __future__ import annotations

from dataclasses import replace

from tests.guards.test_switch_rows import ON, decision, with_elements
from tests.switch_row_screens import PKG, clone, edited, page
from uiprobe.guards import Policy, judge, scroll_target


def overlay(screen, **changes):
    found = decision(screen, "r0")
    x, y = found.point
    base = next(e for e in screen.elements if e.id == "corner")
    values = {
        "id": "over",
        "parent": "root",
        "bounds": type(base.bounds)(x - 40, y - 40, x + 40, y + 40),
    }
    values.update(changes)
    return with_elements(screen, [*screen.elements, clone(base, **values)])


def test_an_empty_round_corner_of_another_package_is_an_overlay():
    screen = page(("samsung", "Alpha", False))
    foreign = overlay(
        screen, resource_id="other.pkg:id/round_corner", package="other.pkg"
    )
    assert decision(foreign, "r0").switch_row is None


def test_a_round_corner_with_anything_in_it_is_an_overlay():
    screen = page(("samsung", "Alpha", False))
    for changes in (
        {"flags": ("focusable",)},
        {"flags": ("clickable",)},
        {"text": "x"},
        {"content_desc": "x"},
    ):
        assert decision(overlay(screen, **changes), "r0").switch_row is None, changes


def test_a_round_corner_of_the_targets_own_package_that_is_empty_is_passed_over():
    screen = page(("samsung", "Alpha", False))
    own = overlay(screen, resource_id=f"{PKG}:id/round_corner")
    assert decision(own, "r0").switch_row is not None


def test_an_overlay_panel_at_the_point_refuses_the_row():
    screen = page(("samsung", "Alpha", False))
    assert (
        decision(overlay(screen, resource_id=f"{PKG}:id/panel"), "r0").switch_row
        is None
    )


def test_a_title_outside_the_row_refuses_the_row():
    screen = page(("samsung", "Alpha", False))
    row = next(e for e in screen.elements if e.id == "r0")
    title = next(e for e in screen.elements if e.id == "r0ti")
    above = type(title.bounds)(
        title.bounds.left, row.bounds.top - 120, title.bounds.right, row.bounds.top - 60
    )
    assert decision(edited(screen, "r0ti", bounds=above), "r0").switch_row is None
    assert decision(screen, "r0").switch_row is not None


def test_a_rotated_screen_is_not_a_switch_row_screen():
    screen = page(("samsung", "Alpha", False))
    assert decision(replace(screen, rotation=1), "r0").switch_row is None


def test_without_the_window_check_nothing_is_recognised():
    screen = page(("samsung", "Alpha", False))
    policy = Policy(press_row_part_of_switch_rows=True, check_tap_window=False)
    assert decision(screen, "r0", policy).switch_row is None
    assert decision(screen, "r0", ON).switch_row is not None


def test_the_wheel_never_goes_to_a_switch_row_whatever_the_setting():
    rows = [("samsung", f"Row {n}", False) for n in range(9)]
    screen = page(*rows)
    off = Policy(scroll_lists=True)
    on = Policy(scroll_lists=True, press_row_part_of_switch_rows=True)
    judged_off = judge(screen, PKG, off, foreground=PKG)
    judged_on = judge(screen, PKG, on, foreground=PKG)
    assert scroll_target(screen, judged_on) == scroll_target(screen, judged_off)
    recognised = {d.element.id for d in judged_on.decisions if d.switch_row}
    assert recognised
    assert recognised <= judged_on.unsafe
