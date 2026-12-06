"""Recognising a switch row and choosing the press point in its text part.

A switch row is a row with a text part that opens a page and, apart from it, a
switch of its own (Samsung One UI Settings: "Wi-Fi" with a switch at the right;
AOSP: a two-target preference). The ``toggle`` and ``two_target_row`` rules
refuse such a row because a press on the switch changes a setting. With
`Policy.press_row_part_of_switch_rows` on (and ``skip_toggles``,
``skip_two_target_rows`` and the tap window check on too; a row on a screen
whose rotation is not 0 stays refused), `find_switch_row` recognises the rows of
two fixed shapes and gives the press point in the text part, away from the
switch; the rules then let the row through at that point only. Every other
shape is not a switch row: it stays refused.

Both shapes (the ids and classes are fixed in code, not settings):

* The row R is clickable, not checkable, not disabled and not scrollable. It
  has a single child W, which is not clickable, checkable or scrollable, and
  the last child of W is ``:id/widget_frame`` F.
* R's subtree has exactly one checkable element S, an
  ``android.widget.Switch`` that is clickable and the only clickable element
  apart from R; exactly one divider (an id ending ``:id/switch_divider_normal``
  or ``:id/two_target_divider``); nothing disabled or scrollable; and exactly
  one ``:id/title`` element with a text, inside the row and to the left of the
  divider. The row is judged only while the screen's rotation is 0.
* Samsung (the divider is ``:id/switch_divider_normal`` D): F has one child G,
  which is not clickable, and G holds exactly D and then ``:id/switch_widget``
  S, both without children (4 levels below R).
* AOSP (the divider is ``:id/two_target_divider`` D): F's only child is
  ``:id/switchWidget`` S, without children, and the child of W just before F
  is D.
* Geometry: the row is whole on the display, and does not touch the top or
  bottom edge of its nearest scrollable ancestor (a row cut by the list is
  refused); D and S have an area and lie inside R; D ends at or left of S's
  left edge; the text part (R's left edge to D's left edge) is at least 40% of
  R's width and at least 48 pixels.

The press point is halfway between R's left edge and D's left edge
horizontally, and at R's vertical centre. It lies at least 24 pixels left of D
and at least 30% of R's width left of S, in no checkable element and no
divider of the screen, and the deepest element at the point (passing over
Samsung's empty ``round_corner`` decoration view) is R or an element below it
that is not checkable, while R is the deepest clickable element there. The
``covered`` rule judges what else lies over the point, as for an ordinary
tap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from uiprobe.guards.constants import (
    _AOSP_SWITCH_WIDGET,
    _CHECKABLE,
    _CLICKABLE,
    _DISABLED,
    _ROW_PART_MIN_PX,
    _ROW_PART_MIN_SHARE_PERCENT,
    _ROW_PART_MIN_SWITCH_GAP_PERCENT,
    _ROW_PART_POINT_GAP_PX,
    _SCROLLABLE,
    _SWITCH_CLASS,
    _SWITCH_DIVIDER_NORMAL,
    _SWITCH_DIVIDERS,
    _SWITCH_WIDGET,
    _TITLE_ID,
    _TWO_TARGET_DIVIDER,
    _WIDGET_FRAME,
)
from uiprobe.guards.scroll import _is_decoration
from uiprobe.guards.tree import _Tree  # noqa: TC001 (annotations are resolved)
from uiprobe.model import (  # noqa: TC001 (annotations are resolved)
    Bounds,
    Element,
    Screen,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class SwitchRow:
    """A recognised switch row, as `find_switch_row` found it.

    ``switch_id`` and ``divider_id`` are the element ids of the one switch and
    the one divider; ``point`` is the press point in the text part.
    """

    switch_id: str
    divider_id: str
    point: tuple[int, int]


def is_divider(resource_id: str) -> bool:
    """Whether a resource id is one of the divider ids of the row-part rule."""
    return resource_id.endswith(_SWITCH_DIVIDERS)


def _holds(bounds: Bounds, point: tuple[int, int]) -> bool:
    x, y = point
    return bounds.left <= x < bounds.right and bounds.top <= y < bounds.bottom


def _inside(inner: Bounds, outer: Bounds) -> bool:
    return (
        outer.left <= inner.left
        and inner.right <= outer.right
        and outer.top <= inner.top
        and inner.bottom <= outer.bottom
    )


def _plain(element: Element) -> bool:
    """Not clickable, checkable or scrollable."""
    return not {_CLICKABLE, _CHECKABLE, _SCROLLABLE} & set(element.flags)


def _frame(tree: _Tree, i: int) -> tuple[list[int], list[int]] | None:
    """The row's single plain child W and the widget frame F, its last child:
    ``(children of W, children of F)``, or None."""
    kids = tree.children[i]
    if len(kids) != 1 or not _plain(tree.elements[kids[0]]):
        return None
    wide = tree.children[kids[0]]
    if not wide or not tree.elements[wide[-1]].resource_id.endswith(_WIDGET_FRAME):
        return None
    return wide, tree.children[wide[-1]]


def _shape_ok(tree: _Tree, i: int, s: int, d: int) -> bool:
    """The Samsung or the AOSP template (see the module docstring), judged from
    the row ``i``, its switch ``s`` and its divider ``d``."""
    elements = tree.elements
    found = _frame(tree, i)
    if found is None or tree.children[s]:
        return False
    wide, inner = found
    divider, switch = elements[d].resource_id, elements[s].resource_id
    if divider.endswith(_SWITCH_DIVIDER_NORMAL):
        group = inner[0] if len(inner) == 1 else -1
        return (
            group != -1
            and _plain(elements[group])
            and tree.children[group] == [d, s]
            and switch.endswith(_SWITCH_WIDGET)
            and not tree.children[d]
        )
    return (
        divider.endswith(_TWO_TARGET_DIVIDER)
        and inner == [s]
        and switch.endswith(_AOSP_SWITCH_WIDGET)
        and len(wide) >= 2
        and wide[-2] == d
    )


def _own_decoration(screen: Screen, element: Element) -> bool:
    """Samsung's empty ``round_corner`` view in the screen's own package: no
    text, description or hint, no flag at all (so not clickable, focusable or
    checkable), no child, and exactly that resource id."""
    return (
        _is_decoration(screen, element)
        and element.package == screen.package
        and element.resource_id == f"{screen.package}:id/round_corner"
    )


def _title_ok(
    tree: _Tree, members: Sequence[int], row: Bounds, divider: Bounds
) -> bool:
    """Exactly one ``:id/title`` element, with a text, inside the row and left
    of the divider (so inside the text part)."""
    titles = [
        tree.elements[j]
        for j in members
        if tree.elements[j].resource_id.endswith(_TITLE_ID)
    ]
    if len(titles) != 1:
        return False
    title = titles[0]
    return (
        bool(title.text.strip())
        and title.bounds.width > 0
        and title.bounds.height > 0
        and _inside(title.bounds, row)
        and title.bounds.right <= divider.left
    )


def _edge_ok(tree: _Tree, i: int) -> bool:
    """The row does not touch the top or bottom edge of its nearest scrollable
    ancestor, and lies inside it."""
    row = tree.elements[i].bounds
    up = tree.parent[i]
    while up != -1:
        ancestor = tree.elements[up]
        if _SCROLLABLE in ancestor.flags:
            area = ancestor.bounds
            return (
                row.top > area.top
                and row.bottom < area.bottom
                and area.left <= row.left
                and row.right <= area.right
            )
        up = tree.parent[up]
    return True


def _geometry_ok(
    tree: _Tree,
    i: int,
    display: tuple[int, int],
    divider: Bounds,
    switch: Bounds,
) -> bool:
    """The row is whole on the display and not cut by its list, the switch and
    the divider have an area and lie inside it, the divider is not right of the
    switch, and the text part is wide enough."""
    row = tree.elements[i].bounds
    width, height = display
    text_part = divider.left - row.left
    return (
        row.left >= 0
        and row.top >= 0
        and row.right <= width
        and row.bottom <= height
        and row.width > 0
        and row.height > 0
        and divider.width > 0
        and divider.height > 0
        and switch.width > 0
        and switch.height > 0
        and _inside(divider, row)
        and _inside(switch, row)
        and divider.right <= switch.left
        and text_part >= _ROW_PART_MIN_PX
        and text_part * 100 >= _ROW_PART_MIN_SHARE_PERCENT * row.width
        and _edge_ok(tree, i)
    )


def _point_ok(
    tree: _Tree,
    i: int,
    point: tuple[int, int],
    divider: Bounds,
    switch: Bounds,
    *,
    others: Sequence[int],
) -> bool:
    """The point is far enough from the divider and the switch, in no checkable
    and no divider, R is the deepest clickable element there, and the deepest
    element there is R or one below it that is not checkable."""
    elements = tree.elements
    row = elements[i].bounds
    if (
        divider.left - point[0] < _ROW_PART_POINT_GAP_PX
        or (switch.left - point[0]) * 100 < _ROW_PART_MIN_SWITCH_GAP_PERCENT * row.width
    ):
        return False
    if any(_holds(elements[j].bounds, point) for j in others):
        return False
    # Samsung's empty ``round_corner`` view is drawn over the whole list and
    # takes nothing (the one decoration the wheel scroll passes over too).
    holding = [
        j
        for j, e in enumerate(elements)
        if _holds(e.bounds, point) and not _own_decoration(tree.screen, e)
    ]
    if not holding:
        return False
    deepest = max(holding, key=lambda j: tree.tin[j])
    first, last = tree.tin[i], tree.tin[i] + tree.size[i]
    if not first <= tree.tin[deepest] < last or _CHECKABLE in elements[deepest].flags:
        return False
    clicks = [j for j in holding if _CLICKABLE in elements[j].flags]
    return bool(clicks) and max(clicks, key=lambda j: tree.tin[j]) == i


def find_switch_row(
    tree: _Tree,
    i: int,
    display: tuple[int, int],
    *,
    checkables: Sequence[int],
    dividers: Sequence[int],
) -> SwitchRow | None:
    """Return the switch row that element ``i`` is, or None.

    ``checkables`` and ``dividers`` list the indexes of every checkable element
    and every divider of the screen (see `is_divider`); ``display`` is the
    screen's size.
    """
    elements = tree.elements
    row = elements[i]
    if {_CHECKABLE, _DISABLED, _SCROLLABLE} & set(row.flags):
        return None
    first, last = tree.tin[i], tree.tin[i] + tree.size[i]
    inside = [c for c in checkables if first <= tree.tin[c] < last]
    parts = [d for d in dividers if first <= tree.tin[d] < last]
    if len(inside) != 1 or len(parts) != 1:
        return None
    s, d = inside[0], parts[0]
    members = tree.subtree(i)
    switch, divider = elements[s], elements[d]
    if (
        switch.class_name != _SWITCH_CLASS
        or _CLICKABLE not in switch.flags
        or any(
            _DISABLED in elements[j].flags or _SCROLLABLE in elements[j].flags
            for j in members
        )
        or any(_CLICKABLE in elements[j].flags for j in members if j not in (i, s))
        or not _shape_ok(tree, i, s, d)
        or not _title_ok(tree, members, row.bounds, divider.bounds)
        or not _geometry_ok(tree, i, display, divider.bounds, switch.bounds)
    ):
        return None
    bounds = row.bounds
    point = (
        (bounds.left + divider.bounds.left) // 2,
        (bounds.top + bounds.bottom) // 2,
    )
    if _point_ok(
        tree,
        i,
        point,
        divider.bounds,
        switch.bounds,
        others=(*checkables, *dividers),
    ):
        return SwitchRow(switch.id, divider.id, point)
    return None
