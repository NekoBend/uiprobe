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
    s26_connections,
    scrolled_up,
)
from uiprobe.guards import Policy, judge
from uiprobe.model import Bounds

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


def list_from(screen, top, bottom=2000, *, left=0, right=1000):
    """The screen with its list scrollable (the rows' parent and their nearest
    scrollable ancestor, as a RecyclerView that scrolls) and spanning ``top``
    to ``bottom``."""
    return edited(
        screen,
        "list",
        bounds=Bounds(left, top, right, bottom),
        flags=("focusable", "scrollable"),
    )


def row_of(screen, ident="r0"):
    return next(e for e in screen.elements if e.id == ident).bounds


@pytest.mark.parametrize("kind", ["samsung", "aosp"])
def test_a_whole_row_flush_with_the_top_of_its_scrolling_list_is_accepted(kind):
    screen = page((kind, "Alpha", False))
    if kind == "aosp":
        # the AOSP mark is the switch: centred, 20 px above and 21 below
        row = row_of(screen)
        screen = edited(
            screen, "r0s", bounds=Bounds(700, row.top + 20, 960, row.bottom - 21)
        )
    flush = list_from(screen, row_of(screen).top)
    found = decision(flush, "r0")
    assert found.switch_row is not None
    assert found.reasons == ()
    assert found.point == decision(screen, "r0").point


@pytest.mark.parametrize("cut", [1, 2, 8, 20, 50, 150])
@pytest.mark.parametrize("kind", ["samsung", "aosp"])
def test_a_cut_row_flush_with_the_top_of_its_scrolling_list_is_refused(kind, cut):
    screen = page((kind, "Alpha", False))
    if kind == "aosp":
        row = row_of(screen)
        screen = edited(
            screen, "r0s", bounds=Bounds(700, row.top + 20, 960, row.bottom - 21)
        )
    flush = list_from(screen, row_of(screen).top)
    found = decision(scrolled_up(flush, "list", cut), "r0")
    if cut == 1 and kind == "samsung":
        # the documented tolerance: a 1 px cut leaves the margins 39/40, which
        # cannot be told from rounding; the point moves by half a pixel
        assert found.switch_row is not None
        return
    # AOSP's whole row is already 20/21, so a 1 px cut makes 19/21
    assert found.switch_row is None
    assert "toggle" in found.reasons


def test_a_row_cut_by_the_display_is_refused():
    screen = page(("samsung", "Alpha", False))
    row = next(e for e in screen.elements if e.id == "r0")
    bounds = type(row.bounds)(row.bounds.left, row.bounds.top, 1100, row.bounds.bottom)
    assert decision(edited(screen, "r0", bounds=bounds), "r0").switch_row is None


# -- a row flush with the top of its list: only a centred mark lets it through -----


def test_the_first_row_of_a_one_ui_list_flush_with_its_top_is_accepted():
    # Galaxy S26+ Connections: the first row starts at the list's top (291),
    # and its divider has 61 px above and 61 below; the second row is inside
    screen = s26_connections()
    first, second = decision(screen, "r0"), decision(screen, "r1")
    assert first.switch_row is not None
    assert first.reasons == ()
    assert first.point == (444, 383)  # in the text part, the row's centre
    assert second.switch_row is not None
    assert second.point == (444, 548)
    # without the setting the row is refused as before
    assert decision(screen, "r0", OFF).reasons == ("toggle",)


@pytest.mark.parametrize("cut", [2, 8, 10, 34, 50, 61, 62, 100, 150])
def test_the_one_ui_first_row_cut_by_its_list_is_refused(cut):
    # the cut shrinks only the margin above the divider (61 - cut against 61);
    # 61 and more leave the divider without an area
    found = decision(scrolled_up(s26_connections(), "list", cut), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


def test_the_one_ui_first_row_cut_by_one_pixel_passes_by_design():
    # 60 above against 61 below is inside the 1 px tolerance; the point is the
    # centre of the visible part, half a pixel higher
    found = decision(scrolled_up(s26_connections(), "list", 1), "r0")
    assert found.switch_row is not None
    assert found.point == (444, 382)


def test_limit_a_divider_half_a_pixel_low_cut_by_two_pixels_is_accepted():
    # an accepted limit, fixed here so that a change is seen: a whole row may
    # draw its divider half a pixel below its centre (62 above, 61 below), and
    # a cut of 2 px then leaves 60/61, inside the tolerance; the integer point
    # moves by 1 px from the centre of the whole row (382 against 383 before
    # the scroll, whose own 2 px move gives 381 for the whole row)
    low = edited(s26_connections(), "r0d", bounds=Bounds(861, 353, 863, 414))
    assert decision(low, "r0").point == (444, 383)
    found = decision(scrolled_up(low, "list", 2), "r0")
    assert found.switch_row is not None
    assert found.point == (444, 382)
    assert decision(scrolled_up(low, "list", 3), "r0").switch_row is None


def test_limit_a_divider_one_pixel_low_cut_by_three_pixels_is_accepted():
    # a divider 1 px below the centre (62 above, 60 below) is refused while
    # the row is whole; a cut of 3 px leaves 59/60 and passes, 4 px does not
    low = edited(s26_connections(), "r0d", bounds=Bounds(861, 353, 863, 415))
    assert decision(low, "r0").switch_row is None
    found = decision(scrolled_up(low, "list", 3), "r0")
    assert found.switch_row is not None
    # the visible part is 291..472; the whole row, 288..472, has its centre at 380
    assert found.point == (444, 381)
    assert decision(scrolled_up(low, "list", 4), "r0").switch_row is None


# -- accepted limits of the flush rule (docs/safety.md, "The text part of a switch
# row"): each case below is a cut row that passes; a change to the rule shows here


def _flush_with_mark(kind, above, below):
    """A flush first row whose mark has ``above`` pixels over it and ``below``
    under it: the S26+ row (184 px) for Samsung, the fixture row for AOSP."""
    if kind == "samsung":
        return edited(
            s26_connections(), "r0d", bounds=Bounds(861, 291 + above, 863, 475 - below)
        )
    screen = page(("aosp", "Alpha", False))
    row = row_of(screen)
    screen = edited(
        screen, "r0s", bounds=Bounds(700, row.top + above, 960, row.bottom - below)
    )
    return list_from(screen, row.top)


def _cut(screen, top, bottom):
    """The flush first row scrolled up by ``top`` pixels in a list that cuts
    its rows at 20 px of bottom padding, placed so that the row also loses
    ``bottom`` pixels at its bottom."""
    row, area = row_of(screen), row_of(screen, "list")
    end = row.bottom - top - bottom
    screen = edited(
        screen, "list", bounds=Bounds(area.left, area.top, area.right, end + 20)
    )
    return _viewed(screen, "list", (area.left, area.top, area.right, end), dy=-top)


@pytest.mark.parametrize(
    ("kind", "above", "below"),
    [
        # k is how far the mark's centre lies below the whole row's centre
        ("samsung", 61, 61),  # k = 0
        ("samsung", 62, 61),  # k = 1/2
        ("samsung", 62, 60),  # k = 1
        ("samsung", 73, 49),  # k = 12
        ("samsung", 60, 62),  # k = -1: refused whole, passes a bottom cut
        ("aosp", 20, 21),  # k = -1/2, the emulator's AOSP row
        # k = 5 with a 158 px divider: 8 px must stay above it
        ("samsung", 18, 8),
    ],
)
def test_limit_a_flush_row_passes_when_top_cut_minus_bottom_cut_is_2k_plus_or_minus_1(
    kind, above, below
):
    # the documented rule: with d = top cut - bottom cut (signed), a cut row
    # passes when d is 2k - 1 to 2k + 1 and at least 8 px stay above the mark,
    # and the integer point lies at most ceil(|d| / 2) px from the whole row's
    # integer centre
    screen = _flush_with_mark(kind, above, below)
    row = row_of(screen)
    passed, expected = set(), set()
    for top in range(40):
        for bottom in range(5):
            d = top - bottom
            if abs(above - below - d) <= 1 and above - top >= 8:
                expected.add((top, bottom))
            found = decision(_cut(screen, top, bottom), "r0")
            if found.switch_row is None:
                continue
            passed.add((top, bottom))
            whole = (row.top - top + row.bottom - top) // 2
            assert abs(found.point[1] - whole) <= (abs(d) + 1) // 2
    assert passed == expected


def test_limit_a_mark_above_the_centre_cut_more_at_the_bottom_lands_above_the_centre():
    # 60 above the divider, 62 below (k = -1): 1 px cut at the top and 3 at the
    # bottom leave 59/59; the point is 1 px above the whole row's centre (382)
    screen = _flush_with_mark("samsung", 60, 62)
    found = decision(_cut(screen, 1, 3), "r0")
    assert found.switch_row is not None
    assert found.point == (444, 381)


@pytest.mark.parametrize(
    ("bottom", "point"),
    [(0, None), (1, (444, 382)), (2, (444, 382)), (3, (444, 381)), (4, None)],
)
def test_limit_a_flush_row_cut_only_at_the_bottom_passes(bottom, point):
    # the whole row is 291..475 with 60 px above the divider and 62 below; a
    # list that cuts at its bottom padding takes 2 px and leaves 60/60
    screen = _flush_with_mark("samsung", 60, 62)
    cut = _cut(screen, 0, bottom)
    assert (row_of(cut).top, row_of(cut).bottom) == (291, 475 - bottom)
    found = decision(cut, "r0")
    assert (found.switch_row is not None) is (point is not None)
    if point is not None:
        assert found.point == point


def test_limit_a_mark_12_px_low_cut_by_24_px_moves_the_point_by_12_px():
    screen = _flush_with_mark("samsung", 73, 49)
    assert decision(screen, "r0").switch_row is None  # whole, flush: refused
    found = decision(scrolled_up(screen, "list", 24), "r0")
    assert found.switch_row is not None
    # the whole row is now 267..451, centre 359; the visible part 291..451
    assert found.point == (444, 371)


def _viewed(screen, root, clip, *, dx=0, dy=0):
    """The screen with every element below ``root`` moved by ``dx``, ``dy`` and
    cut to ``clip`` (left, top, right, bottom), as a dump reports what a list
    or container shows; an element left without an area is not dumped."""
    parent = {e.id: e.parent for e in screen.elements}

    def below(ident):
        up = parent[ident]
        while up is not None:
            if up == root:
                return True
            up = parent[up]
        return False

    elements = []
    for e in screen.elements:
        if below(e.id):
            b = e.bounds
            b = Bounds(
                max(b.left + dx, clip[0]),
                max(b.top + dy, clip[1]),
                min(b.right + dx, clip[2]),
                min(b.bottom + dy, clip[3]),
            )
            if b.right <= b.left or b.bottom <= b.top:
                continue
            e = clone(e, bounds=b)
        elements.append(e)
    return with_elements(screen, elements)


@pytest.mark.parametrize(
    ("top_cut", "bottom_cut", "point"),
    [
        (20, 20, (444, 363)),  # 41 above the divider, 41 below
        (20, 19, (444, 363)),
        (21, 20, (444, 362)),
        (19, 20, (444, 363)),
        (22, 20, None),  # 39 above, 41 below
        (20, 22, None),  # 41 above, 39 below
    ],
)
def test_limit_a_row_cut_at_both_ends_by_a_list_with_bottom_padding_passes(
    top_cut, bottom_cut, point
):
    # the 184 px S26+ row in a 164 px list (291..455) that cuts its rows at its
    # 20 px bottom padding (435): scrolled up, the row loses pixels at both
    # ends and still ends above the list's bottom edge
    screen = edited(s26_connections(), "list", bounds=Bounds(0, 291, 1080, 455))
    cut = _viewed(
        screen, "list", (0, 291, 1080, 475 - top_cut - bottom_cut), dy=-top_cut
    )
    row = row_of(cut)
    assert (row.top, row.bottom) == (291, 475 - top_cut - bottom_cut)
    assert row.bottom < 455
    found = decision(cut, "r0")
    assert (found.switch_row is not None) is (point is not None)
    if point is not None:
        assert found.point == point


def test_limit_a_row_cut_only_at_its_right_keeps_its_press_point():
    # cutting the right side (1052 to 1040) keeps the left edge and the divider
    seen = _viewed(s26_connections(), "list", (0, 291, 1040, 2340))
    assert row_of(seen).right == 1040
    found = decision(seen, "r0")
    assert found.switch_row is not None
    assert found.point == decision(s26_connections(), "r0").point == (444, 383)


def test_limit_a_row_wider_than_its_list_cut_at_both_sides_passes():
    # the 28..1052 row in a list from 100 to 980 is shown as 100..980
    screen = edited(s26_connections(), "list", bounds=Bounds(100, 291, 980, 2340))
    cut = _viewed(screen, "list", (100, 291, 980, 2340))
    assert (row_of(cut).left, row_of(cut).right) == (100, 980)
    found = decision(cut, "r0")
    assert found.switch_row is not None
    assert found.point == (480, 383)  # halfway from 100 to the divider at 861


def test_limit_a_full_width_row_cut_with_its_list_by_an_outer_scroll_passes():
    # the row fills its list (20..980); an outer container scrolled 200 px
    # sideways cuts the list and the row together, to 0..780
    screen = page(("samsung", "Alpha", False))
    screen = list_from(screen, row_of(screen).top, left=20, right=980)
    cut = _viewed(screen, "scroll", (0, 0, 1000, 2000), dx=-200)
    assert (row_of(cut, "list").left, row_of(cut, "list").right) == (0, 780)
    assert (row_of(cut).left, row_of(cut).right) == (0, 780)
    found = decision(cut, "r0")
    assert found.switch_row is not None
    assert found.point == (302, 415)


def test_limit_a_row_cut_at_the_side_padding_of_its_list_passes():
    # a list from 0 to 1080 that cuts its rows at 24 px of side padding: the
    # 28..1052 row scrolled 100 px left is shown as 24..952, touching neither
    # side of the list
    cut = _viewed(s26_connections(), "list", (24, 291, 1056, 2340), dx=-100)
    assert (row_of(cut).left, row_of(cut).right) == (24, 952)
    found = decision(cut, "r0")
    assert found.switch_row is not None
    assert found.point == (392, 383)  # halfway from 24 to the divider at 761


def _moved(element, dx, dy=0, *, width=1080):
    b = element.bounds
    return clone(
        element,
        bounds=Bounds(
            min(max(b.left + dx, 0), width),
            b.top + dy,
            min(max(b.right + dx, 0), width),
            b.bottom + dy,
        ),
    )


def test_a_flush_row_clipped_at_the_bottom_by_a_wrapper_is_refused():
    # a 164 px wrapper clips the bottom 20 px of the 184 px first row, and the
    # list then clips 20 px at the top: the divider's margins are 41/41 again
    screen = s26_connections()
    elements = []
    for e in screen.elements:
        if e.id == "r0":
            elements.append(
                clone(
                    e,
                    id="wrapper",
                    class_name="android.widget.FrameLayout",
                    flags=(),
                    bounds=Bounds(28, 291, 1052, 455),
                )
            )
            e = clone(e, parent="wrapper")
        if e.id.startswith("r0"):
            b = e.bounds
            e = clone(e, bounds=Bounds(b.left, b.top, b.right, min(b.bottom, 455)))
        elements.append(e)
    clipped = scrolled_up(with_elements(screen, elements), "list", 20)
    row = next(e for e in clipped.elements if e.id == "r0")
    divider = next(e for e in clipped.elements if e.id == "r0d")
    assert (
        divider.bounds.top - row.bounds.top == row.bounds.bottom - divider.bounds.bottom
    )
    found = decision(clipped, "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


def test_a_flush_row_whose_parent_is_not_the_scrolling_list_is_refused():
    # the rows' parent is a list that does not scroll, inside a scrolling page
    # whose top is the row's top: the row is not the scrolling list's own child
    screen = page(("samsung", "Alpha", False))
    top = row_of(screen).top
    flush = edited(screen, "scroll", bounds=Bounds(0, top, 1000, 2000))
    flush = edited(flush, "list", bounds=Bounds(0, top, 1000, 2000))
    assert decision(flush, "r0").switch_row is None
    assert decision(list_from(screen, top), "r0").switch_row is not None


def test_a_flush_row_scrolled_sideways_in_a_vertical_list_is_refused():
    # every row moves 200 px left: the first row is 0..852 in a 0..1080 list,
    # as wide as the second, and its divider is still centred
    screen = s26_connections()
    moved = [
        _moved(e, -200) if e.id[:2] in ("r0", "r1") else e for e in screen.elements
    ]
    found = decision(with_elements(screen, moved), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


def test_a_flush_card_scrolled_sideways_in_a_horizontal_list_is_refused():
    # a horizontal list: the first card is clipped on the left (0..852), the
    # second, to its right, on the right (908..1080)
    screen = s26_connections()
    moved = []
    for e in screen.elements:
        if e.id == "list":
            e = clone(e, bounds=Bounds(0, 291, 1080, 483))
        elif e.id[:2] == "r0":
            e = _moved(e, -200)
        elif e.id[:2] == "r1":
            e = _moved(e, 880, -184)
        moved.append(e)
    found = decision(with_elements(screen, moved), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


@pytest.mark.parametrize(
    ("left", "right", "accepted"),
    [
        (0, 1000, True),  # inset from both sides (20..980 in 0..1000)
        (20, 980, True),  # fills the list's width, as AOSP rows do
        (20, 1000, False),  # touches the left side only
        (0, 980, False),  # touches the right side only
    ],
)
def test_a_flush_row_touches_neither_or_both_sides_of_its_list(left, right, accepted):
    screen = page(("samsung", "Alpha", False))
    flush = list_from(screen, row_of(screen).top, left=left, right=right)
    found = decision(flush, "r0")
    assert (found.switch_row is not None) is accepted
    # a row inside the list is judged as before
    inside = list_from(screen, 200, left=left, right=right)
    assert decision(inside, "r0").switch_row is not None


def with_divider(screen, above, below):
    row = row_of(screen)
    return edited(
        screen, "r0d", bounds=Bounds(804, row.top + above, 806, row.bottom - below)
    )


@pytest.mark.parametrize(
    ("above", "below", "accepted"),
    [
        (40, 40, True),
        (40, 41, True),
        (41, 40, True),
        (40, 42, False),
        (42, 40, False),
        (8, 8, True),
        (8, 9, True),
        (7, 7, False),
        (7, 8, False),
        (8, 80, False),  # the divider near the top of the row
        (80, 8, False),
    ],
)
def test_a_whole_flush_row_needs_a_centred_divider_with_8_px_above_it(
    above, below, accepted
):
    screen = with_divider(page(("samsung", "Alpha", False)), above, below)
    flush = list_from(screen, row_of(screen).top)
    assert (decision(flush, "r0").switch_row is not None) is accepted
    # a row inside its list is judged as before, wherever the divider is
    assert decision(screen, "r0").switch_row is not None


def test_a_flush_aosp_row_whose_switch_fills_it_is_refused():
    # a switch as tall as the row has no margin: nothing tells it from a cut
    screen = page(("aosp", "Alpha", False))
    flush = list_from(screen, row_of(screen).top)
    assert decision(screen, "r0").switch_row is not None
    assert decision(flush, "r0").switch_row is None


def test_the_bottom_and_side_edges_and_a_top_above_the_list_are_refused_as_before():
    # the divider is centred (40/40) in every case
    screen = page(("samsung", "Alpha", False))
    row = row_of(screen)
    assert decision(list_from(screen, 200, row.bottom), "r0").switch_row is None
    assert decision(list_from(screen, row.top, row.bottom), "r0").switch_row is None
    assert decision(list_from(screen, row.top + 1), "r0").switch_row is None
    assert decision(list_from(screen, 200, row.bottom + 1), "r0").switch_row
    assert decision(list_from(screen, row.top, left=30), "r0").switch_row is None


# -- a row in the top-padding zone: only a centred mark lets it through ------------
# A list that cuts its rows at its top padding shows a cut row from the padding's
# edge, below the list's top; the dump shows no padding. So a row whose top lies at
# most 96 px below the top of an element that holds it must pass the same centred
# check as a flush row, and the same cut shapes pass.


def _padded(kind, above, below, *, gap=24):
    """The first row, whole, ``gap`` pixels below the top of its scrolling list
    (where a top padding of ``gap`` pixels puts it), with ``above`` and
    ``below`` pixels around its mark: the S26+ row (291..475) for Samsung, the
    fixture row (340..490) for AOSP."""
    if kind == "samsung":
        screen = edited(
            s26_connections(), "r0d", bounds=Bounds(861, 291 + above, 863, 475 - below)
        )
        return edited(screen, "list", bounds=Bounds(0, 291 - gap, 1080, 2340))
    screen = page(("aosp", "Alpha", False))
    row = row_of(screen)
    screen = edited(
        screen, "r0s", bounds=Bounds(700, row.top + above, 960, row.bottom - below)
    )
    return list_from(screen, row.top - gap)


def _cut_at_padding(screen, top, bottom=0):
    """The first row of `_padded` scrolled up by ``top`` pixels under its list's
    top padding, so cut where the whole row started; with ``bottom``, the list
    also cuts its rows at 20 px of bottom padding, placed so that the row loses
    ``bottom`` pixels at its bottom too."""
    row, area = row_of(screen), row_of(screen, "list")
    end = area.bottom
    if bottom:
        end = row.bottom - top - bottom
        screen = edited(
            screen, "list", bounds=Bounds(area.left, area.top, area.right, end + 20)
        )
    return _viewed(screen, "list", (area.left, row.top, area.right, end), dy=-top)


@pytest.mark.parametrize("gap", [1, 24, 96])
@pytest.mark.parametrize(
    ("kind", "above", "below", "accepted"),
    [
        ("samsung", 61, 61, True),  # k = 0, the S26+ row
        ("samsung", 62, 61, True),  # k = 1/2
        ("samsung", 61, 62, True),  # k = -1/2
        ("samsung", 8, 8, True),
        ("samsung", 62, 60, False),  # k = 1
        ("samsung", 60, 62, False),  # k = -1
        ("samsung", 73, 49, False),  # k = 12
        ("samsung", 7, 7, False),  # fewer than 8 px above the divider
        ("aosp", 20, 21, True),  # the emulator's AOSP row
        ("aosp", 0, 0, False),  # a switch as tall as the row
    ],
)
def test_a_whole_row_in_the_top_padding_zone_needs_a_centred_mark(
    kind, above, below, accepted, gap
):
    screen = _padded(kind, above, below, gap=gap)
    row = row_of(screen)
    found = decision(screen, "r0")
    assert (found.switch_row is not None) is accepted
    if accepted:
        assert found.reasons == ()
        assert found.point[1] == (row.top + row.bottom) // 2
    else:
        assert "toggle" in found.reasons


@pytest.mark.parametrize(
    ("kind", "above", "below"),
    [
        ("samsung", 62, 60),
        ("samsung", 60, 62),
        ("samsung", 73, 49),
        ("samsung", 7, 7),
        ("aosp", 0, 0),
    ],
)
def test_a_whole_row_just_outside_the_top_padding_zone_is_judged_as_before(
    kind, above, below
):
    # 97 px below the list's top the mark is not compared, as on main; 96 px
    # is still in the zone
    outside = decision(_padded(kind, above, below, gap=97), "r0")
    assert outside.switch_row is not None
    assert outside.reasons == ()
    assert decision(_padded(kind, above, below, gap=96), "r0").switch_row is None


@pytest.mark.parametrize("cut", [2, 8, 20, 40, 61, 62, 99])
def test_the_one_ui_first_row_cut_at_its_lists_top_padding_is_refused(cut):
    # a list from 267 with 24 px of top padding cuts its rows at 291: the cut
    # row starts below the list's top, and its divider shows max(0, 61 - cut)
    # px above and 61 below (main let every cut up to 99 px through)
    found = decision(_cut_at_padding(_padded("samsung", 61, 61), cut), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


def test_the_one_ui_first_row_cut_at_the_top_padding_by_one_pixel_passes_by_design():
    # 60 above against 61 below is inside the 1 px tolerance, as for a flush
    # row; the visible part is 291..474, the whole row 290..474
    screen = _padded("samsung", 61, 61)
    assert decision(screen, "r0").point == (444, 383)
    found = decision(_cut_at_padding(screen, 1), "r0")
    assert found.switch_row is not None
    assert found.point == (444, 382)


def test_a_row_cut_at_the_top_padding_of_a_list_that_does_not_scroll_is_refused():
    # the list that cuts the rows is not the scrollable element (it lies in a
    # scrolling page, as on the emulator's Settings first page); the zone is
    # measured from every element that holds the row
    screen = edited(_padded("samsung", 61, 61), "list", flags=("focusable",))
    assert decision(screen, "r0").switch_row is not None
    found = decision(_cut_at_padding(screen, 40), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons
    off_centre = edited(screen, "r0d", bounds=Bounds(861, 353, 863, 415))
    assert decision(off_centre, "r0").switch_row is None


def _grouped(screen, top):
    """The screen with the first row moved into a plain group, a child of the
    list, whose top is ``top`` (the group does not move with the rows)."""
    group = clone(
        next(e for e in screen.elements if e.id == "list"),
        id="group",
        parent="list",
        class_name="android.widget.FrameLayout",
        resource_id="",
        flags=(),
        bounds=Bounds(0, top, 1080, 2340),
    )
    elements = []
    for e in screen.elements:
        if e.id == "r0":
            elements.append(group)
            e = clone(e, parent="group")
        elements.append(e)
    return with_elements(screen, elements)


@pytest.mark.parametrize("group_top", [300, 388])
def test_a_row_reaching_above_the_top_of_an_element_holding_it_needs_a_centred_mark(
    group_top,
):
    # the row (291) starts 9 or 97 px above the top of its parent group, and
    # every other holder starts at 0, far above it: a row that starts above an
    # element that holds it is in the zone however far above it starts
    centred = _padded("samsung", 61, 61, gap=291)
    off_centre = _padded("samsung", 62, 60, gap=291)
    assert decision(off_centre, "r0").switch_row is not None  # outside the zone
    assert decision(_grouped(centred, group_top), "r0").switch_row is not None
    found = decision(_grouped(off_centre, group_top), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


@pytest.mark.parametrize("holder", ["scroll", "root"])
def test_a_row_near_the_top_of_an_outer_holder_needs_a_centred_mark(holder):
    # the row (291) and its parent list (0) are far apart, but an outer
    # holder, the scrolling page or the window root, starts at 267, 24 px
    # above the row: every holder counts, not only the row's parent
    off_centre = _padded("samsung", 62, 60, gap=291)
    assert decision(off_centre, "r0").switch_row is not None
    near = edited(off_centre, holder, bounds=Bounds(0, 267, 1080, 2340))
    found = decision(near, "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons
    centred = _padded("samsung", 61, 61, gap=291)
    near = edited(centred, holder, bounds=Bounds(0, 267, 1080, 2340))
    assert decision(near, "r0").switch_row is not None


def test_only_a_flush_row_must_touch_neither_or_both_sides_of_its_list():
    # the centred S26+ row scrolled 100 px left in a list from 0 to 1080 is
    # shown as 0..952, touching only the left side: refused when flush with
    # the list's top, passed 24 px below it (in the zone the mark is checked,
    # the sides are judged as before)
    flush = _viewed(s26_connections(), "list", (0, 291, 1080, 2340), dx=-100)
    assert (row_of(flush).left, row_of(flush).right) == (0, 952)
    found = decision(flush, "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons
    zone = _viewed(_padded("samsung", 61, 61), "list", (0, 291, 1080, 2340), dx=-100)
    assert (row_of(zone).left, row_of(zone).right) == (0, 952)
    found = decision(zone, "r0")
    assert found.switch_row is not None
    assert found.point == (380, 383)  # halfway from 0 to the divider at 761


@pytest.mark.parametrize(
    ("kind", "above", "below"),
    [
        # k is how far the mark's centre lies below the whole row's centre
        ("samsung", 61, 61),  # k = 0
        ("samsung", 62, 61),  # k = 1/2
        ("samsung", 62, 60),  # k = 1
        ("samsung", 73, 49),  # k = 12
        ("samsung", 60, 62),  # k = -1: refused whole, passes a bottom cut
        ("aosp", 20, 21),  # k = -1/2, the emulator's AOSP row
        # k = 5 with a 158 px divider: 8 px must stay above it
        ("samsung", 18, 8),
    ],
)
def test_limit_a_row_cut_at_the_top_padding_passes_when_d_is_2k_plus_or_minus_1(
    kind, above, below
):
    # the same rule as for a flush row: with d = top cut - bottom cut (signed),
    # a cut row passes when d is 2k - 1 to 2k + 1 and at least 8 px stay above
    # the mark, and the integer point lies at most ceil(|d| / 2) px from the
    # whole row's integer centre
    screen = _padded(kind, above, below)
    row = row_of(screen)
    passed, expected = set(), set()
    for top in range(40):
        for bottom in range(5):
            d = top - bottom
            if abs(above - below - d) <= 1 and above - top >= 8:
                expected.add((top, bottom))
            cut = _cut_at_padding(screen, top, bottom)
            assert (row_of(cut).top, row_of(cut).bottom) == (
                row.top,
                row.bottom - top - bottom,
            )
            found = decision(cut, "r0")
            if found.switch_row is None:
                continue
            passed.add((top, bottom))
            whole = (row.top - top + row.bottom - top) // 2
            assert abs(found.point[1] - whole) <= (abs(d) + 1) // 2
    assert passed == expected


def test_limit_a_mark_12_px_low_cut_at_the_top_padding_by_24_px_moves_the_point():
    screen = _padded("samsung", 73, 49)
    assert decision(screen, "r0").switch_row is None  # whole, in the zone
    found = decision(_cut_at_padding(screen, 24), "r0")
    assert found.switch_row is not None
    # the whole row is now 267..451, centre 359; the visible part 291..451
    assert found.point == (444, 371)
    assert decision(_cut_at_padding(screen, 26), "r0").switch_row is None


def test_limit_a_row_cut_under_a_top_padding_of_more_than_96_px_passes():
    # the remaining limit: a list from 194 that cuts its rows at 97 px of top
    # padding (291), with no other holder starting within 96 px above the
    # row, shows a cut row outside the zone, so its margins are never
    # compared; the same cut under 96 px of padding is refused, and so is the
    # cut row inside a group that starts at 267, 24 px above it
    screen = _padded("samsung", 61, 61, gap=97)
    for cut, y in ((40, 363), (99, 333)):
        found = decision(_cut_at_padding(screen, cut), "r0")
        assert found.switch_row is not None
        assert found.point == (444, y)
    seen = _cut_at_padding(screen, 40)
    divider = row_of(seen, "r0d")
    assert (divider.top - 291, row_of(seen).bottom - divider.bottom) == (21, 61)
    # at 100 px the title has no area left, and another check refuses the row
    assert decision(_cut_at_padding(screen, 100), "r0").switch_row is None
    inside = _padded("samsung", 61, 61, gap=96)
    assert decision(_cut_at_padding(inside, 40), "r0").switch_row is None
    found = decision(_grouped(_cut_at_padding(screen, 40), 267), "r0")
    assert found.switch_row is None
    assert "toggle" in found.reasons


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
