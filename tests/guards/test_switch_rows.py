"""The row-part rule of `uiprobe.guards.switchrows`: which rows it recognises
(two fixed shapes), where it puts the press point, and that it changes nothing
when the setting is off.

The screens are invented (`tests/switch_row_screens.py`); only their shape
copies what device dumps showed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.switch_row_screens import (
    PKG,
    clone,
    edited,
    flag_flipped,
    page,
)
from uiprobe.guards import Policy, judge

ON = Policy(press_row_part_of_switch_rows=True)
OFF = Policy()
DATA = Path(__file__).parent.parent / "data"


def decision(screen, ident, policy=ON):
    result = judge(screen, PKG, policy, foreground=PKG)
    return next(d for d in result.decisions if d.element.id == ident)


# -- the two shapes are accepted ----------------------------------------------------


@pytest.mark.parametrize("kind", ["samsung", "aosp"])
def test_each_fixed_shape_is_recognised_and_pressed_at_its_text_part(kind):
    screen = page((kind, "Alpha", False))
    found = decision(screen, "r0")
    assert found.reasons == ()
    assert found.switch_row is not None
    row = screen.elements[[e.id for e in screen.elements].index("r0")]
    divider = next(e for e in screen.elements if e.id == "r0d")
    switch = next(e for e in screen.elements if e.id == "r0s")
    x, _y = found.point
    assert found.point == (
        (row.bounds.left + divider.bounds.left) // 2,
        (row.bounds.top + row.bounds.bottom) // 2,
    )
    # at least 24 px left of the divider and 30% of the row's width from the switch
    assert divider.bounds.left - x >= 24
    assert (switch.bounds.left - x) * 100 >= 30 * row.bounds.width
    assert found.switch_row.switch_id == "r0s"
    assert found.switch_row.divider_id == "r0d"


def test_the_switch_itself_is_still_refused_as_a_toggle():
    screen = page(("samsung", "Alpha", False))
    assert "toggle" in decision(screen, "r0s").reasons


def test_the_empty_round_corner_view_over_the_list_does_not_hide_the_row():
    covered = page(("samsung", "Alpha", False), decoration=True)
    bare = page(("samsung", "Alpha", False), decoration=False)
    assert decision(covered, "r0").point == decision(bare, "r0").point
    assert decision(covered, "r0").switch_row is not None


def test_a_checked_switch_is_recognised_too():
    assert decision(page(("aosp", "Alpha", True)), "r0").switch_row is not None


# -- everything else is refused as without the rule ---------------------------------


@pytest.mark.parametrize("kind", ["one_target", "full_row"])
def test_a_row_whose_switch_is_the_whole_row_is_refused(kind):
    found = decision(page((kind, "Alpha", False)), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


def refused_by_edit(kind, ident, **changes):
    screen = edited(page((kind, "Alpha", False)), ident, **changes)
    found = decision(screen, "r0")
    assert found.switch_row is None, (kind, ident, changes)
    assert "toggle" in found.reasons or "two_target_row" in found.reasons


@pytest.mark.parametrize("kind", ["samsung", "aosp"])
def test_a_clone_with_one_changed_part_is_not_a_known_shape(kind):
    divider = "r0d"
    refused_by_edit(kind, "r0s", class_name="androidx.appcompat.widget.SwitchCompat")
    refused_by_edit(kind, "r0s", resource_id=f"{PKG}:id/other_widget")
    refused_by_edit(kind, "r0f", resource_id=f"{PKG}:id/frame")
    refused_by_edit(kind, "r0ti", text="  ")
    refused_by_edit(kind, "r0ti", resource_id=f"{PKG}:id/name")
    refused_by_edit(kind, "r0", flags=("clickable", "focusable", "disabled"))
    refused_by_edit(kind, "r0w", flags=("clickable",))
    refused_by_edit(kind, "r0s", flags=("checkable",))  # not clickable
    refused_by_edit(kind, "r0s", flags=("checkable", "clickable", "disabled"))
    refused_by_edit(kind, divider, resource_id=f"{PKG}:id/line")
    # a text part under 40% of the row: the divider moves right
    left = page((kind, "A", False)).elements[
        [e.id for e in page((kind, "A", False)).elements].index(divider)
    ]
    refused_by_edit(
        kind,
        divider,
        bounds=type(left.bounds)(900, left.bounds.top, 902, left.bounds.bottom),
    )


def with_elements(screen, elements):
    return type(screen)(
        screen.serial,
        screen.captured_at,
        screen.package,
        screen.activity,
        screen.api_level,
        screen.display,
        tuple(elements),
    )


def test_a_second_clickable_inside_the_row_is_refused():
    screen = page(("samsung", "Alpha", False))
    extra = clone(
        next(e for e in screen.elements if e.id == "r0ti"),
        id="r0x",
        parent="r0tf",
        flags=("clickable",),
        resource_id="",
        text="",
    )
    elements = list(screen.elements)
    elements.insert([e.id for e in elements].index("r0ti") + 1, extra)
    assert decision(with_elements(screen, elements), "r0").switch_row is None


def test_a_row_with_two_children_or_a_second_switch_is_refused():
    screen = page(("samsung", "Alpha", False), ("samsung", "Beta", False))
    # the second row's parts move under the first row
    moved = tuple(
        clone(e, parent="r0") if e.id == "r1w" else e for e in screen.elements
    )
    broken = type(screen)(
        screen.serial,
        screen.captured_at,
        screen.package,
        screen.activity,
        screen.api_level,
        screen.display,
        moved,
    )
    assert decision(broken, "r0").switch_row is None


def test_a_row_touching_the_edge_of_its_scrolling_list_is_refused():
    screen = page(("samsung", "Alpha", False))
    top = next(e for e in screen.elements if e.id == "r0").bounds.top
    refused_edge = edited(
        screen, "list", bounds=type(screen.elements[0].bounds)(0, top, 1000, 2000)
    )
    refused_edge = edited(
        refused_edge,
        "scroll",
        bounds=type(screen.elements[0].bounds)(0, top, 1000, 2000),
    )
    assert decision(refused_edge, "r0").switch_row is None
    assert decision(screen, "r0").switch_row is not None


def test_a_row_cut_by_the_display_is_refused():
    screen = page(("samsung", "Alpha", False))
    row = next(e for e in screen.elements if e.id == "r0")
    bounds = type(row.bounds)(row.bounds.left, row.bounds.top, 1100, row.bounds.bottom)
    assert decision(edited(screen, "r0", bounds=bounds), "r0").switch_row is None


# -- the setting, and the rules it depends on ---------------------------------------


def test_the_rule_is_off_by_default_and_nothing_is_recognised():
    screen = page(("samsung", "Alpha", False), ("aosp", "Beta", False))
    for ident in ("r0", "r1"):
        found = decision(screen, ident, OFF)
        assert found.switch_row is None
        assert "toggle" in found.reasons


@pytest.mark.parametrize(
    "policy",
    [
        Policy(press_row_part_of_switch_rows=True, skip_toggles=False),
        Policy(press_row_part_of_switch_rows=True, skip_two_target_rows=False),
    ],
    ids=["skip_toggles off", "skip_two_target_rows off"],
)
def test_the_rule_counts_only_while_skip_toggles_and_skip_two_target_rows_are_on(
    policy,
):
    screen = page(("samsung", "Alpha", False))
    assert decision(screen, "r0", policy).switch_row is None


def test_every_other_rule_still_applies_at_the_row_part_point():
    screen = page(("samsung", "Delete", False))
    found = decision(screen, "r0")
    assert found.switch_row is not None
    assert "deny_word" in found.reasons
    # an irreversible phrase anywhere on the screen
    warned = page(
        ("samsung", "Alpha", False), ("plain", "This cannot be undone", False)
    )
    assert "irreversible_screen" in decision(warned, "r0").reasons
    # an edge: the point lies in the top edge area
    low = Policy(press_row_part_of_switch_rows=True, avoid=())
    assert decision(screen, "r0", low).reasons == ("deny_word",)


def test_a_row_with_buttons_rule_still_refuses_a_recognised_row():
    screen = page(("samsung", "Alpha", False))
    policy = Policy(press_row_part_of_switch_rows=True, skip_rows_with_buttons=True)
    assert decision(screen, "r0", policy).reasons == ("row_with_button",)


# -- the press point ----------------------------------------------------------------


def test_the_point_is_refused_when_something_clickable_or_meaningful_is_over_it():
    screen = page(("samsung", "Alpha", False))
    found = decision(screen, "r0")
    x, y = found.point
    base = next(e for e in screen.elements if e.id == "r0ti")
    overlay = clone(
        base,
        id="over",
        parent="root",
        text="Promo",
        resource_id="",
        flags=("clickable",),
        bounds=type(base.bounds)(x - 5, y - 5, x + 5, y + 5),
    )
    covered = type(screen)(
        screen.serial,
        screen.captured_at,
        screen.package,
        screen.activity,
        screen.api_level,
        screen.display,
        (*screen.elements, overlay),
    )
    assert decision(covered, "r0").switch_row is None


def test_a_switch_that_moved_over_the_point_is_refused():
    # the recheck is this same judgement on a fresh read: the switch now covers x
    screen = page(("samsung", "Alpha", False))
    x, _ = decision(screen, "r0").point
    switch = next(e for e in screen.elements if e.id == "r0s")
    moved = edited(
        screen,
        "r0s",
        bounds=type(switch.bounds)(
            x - 10, switch.bounds.top, x + 200, switch.bounds.bottom
        ),
    )
    assert decision(moved, "r0").switch_row is None


def test_the_state_of_the_switch_does_not_change_the_point():
    off = decision(page(("aosp", "Alpha", False)), "r0")
    on = decision(page(("aosp", "Alpha", True)), "r0")
    assert off.point == on.point


def test_flag_flipped_helper_changes_only_the_checked_flag():
    screen = page(("aosp", "Alpha", False))
    flipped = flag_flipped(screen, "r0s", checked=True)
    assert "checked" in next(e for e in flipped.elements if e.id == "r0s").flags
    assert decision(flipped, "r0").point == decision(screen, "r0").point


# -- the setting off is the same as before the rule existed -------------------------


def _screens_of_the_old_fixtures():
    for name in ("settings_first_page_screen.json", "settings_subpage_screen.json"):
        yield name, json.loads((DATA / name).read_text(encoding="utf-8"))


def test_off_decisions_equal_those_main_gave_on_the_fixtures():
    """`row_part_off_golden.json` holds the decisions of ``origin/main`` (commit
    057cbbd) on the old screen fixtures and on the invented switch screens, as
    (element id, point, reasons) per screen. With the setting off the judge must
    give exactly those, and no decision may carry a switch row."""
    from tests.switch_row_goldens import screens, summary

    golden = json.loads((DATA / "row_part_off_golden.json").read_text(encoding="utf-8"))
    assert set(golden) == set(screens())
    for name, screen in screens().items():
        assert summary(screen, OFF) == golden[name], name
        for d in judge(
            screen, screen.package, OFF, foreground=screen.package
        ).decisions:
            assert d.switch_row is None


def test_on_gives_the_same_decisions_except_for_recognised_rows():
    from tests.switch_row_goldens import screens, summary

    for name, screen in screens().items():
        off = {row[0]: row for row in summary(screen, OFF)}
        for row in summary(screen, ON):
            before = off[row[0]]
            if row != before:
                # a recognised row loses toggle (and two_target_row), nothing
                # else changes, and its point moves into the text part
                assert "toggle" in before[2], (name, row)
                dropped = [
                    r for r in before[2] if r not in ("toggle", "two_target_row")
                ]
                assert row[2] == dropped, (name, row)
