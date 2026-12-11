"""Invented settings screens with switch rows, for the row-part tests.

Every text, id and bound here is invented. Only the SHAPE copies what the
device dumps showed: the nesting depth, the classes, the entry names of the
resource ids (``widget_frame``, ``switch_divider_normal``, ``switch_widget``,
``two_target_divider``, ``switchWidget``, ``title``, ``summary``,
``round_corner``), the flags, and the relative positions (a wide text part, a
thin divider just left of the switch, the switch filling the right edge of the
row).
"""

from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime

from uiprobe.model import Bounds, Element, Screen

PKG = "com.example.prefs"
DISPLAY = (1000, 2000)
ROW_LEFT, ROW_RIGHT = 20, 980
FIRST_TOP = 300
ROW_HEIGHT = 150
SWITCH = "android.widget.Switch"
LAYOUT = "android.widget.LinearLayout"
RELATIVE = "android.widget.RelativeLayout"
TEXT = "android.widget.TextView"
VIEW = "android.view.View"
CLICK = ("clickable", "focusable")


def clone(element: Element, **changes: object) -> Element:
    values = {f.name: getattr(element, f.name) for f in fields(Element)}
    values.update(changes)
    return Element(**values)


def _el(ident, parent, cls, bounds, *, text="", rid="", flags=()):
    return Element(
        ident,
        parent,
        cls,
        Bounds(*bounds),
        text=text,
        resource_id=f"{PKG}:id/{rid}" if rid else "",
        package=PKG,
        flags=tuple(flags),
    )


def samsung_row(
    key: str,
    top: int,
    title: str,
    *,
    checked: bool = False,
    summary: str = "",
    parent: str = "list",
) -> list[Element]:
    """A row of the Samsung shape (4 levels below the row): row, wrapper,
    widget frame, a plain group holding the divider and the switch."""
    left, right = ROW_LEFT, ROW_RIGHT
    bottom = top + ROW_HEIGHT
    divider_left = 800
    switch_flags = ("checkable", "clickable") + (("checked",) if checked else ())
    rows = [
        _el(f"{key}", parent, LAYOUT, (left, top, right, bottom), flags=CLICK),
        _el(f"{key}w", key, LAYOUT, (left + 50, top, right, bottom)),
        _el(f"{key}t", f"{key}w", RELATIVE, (left + 50, top + 5, 780, bottom - 5)),
        _el(
            f"{key}tf",
            f"{key}t",
            RELATIVE,
            (left + 50, top + 40, 500, bottom - 40),
            rid="title_frame",
        ),
        _el(
            f"{key}ti",
            f"{key}tf",
            TEXT,
            (left + 50, top + 40, 500, bottom - 40),
            text=title,
            rid="title",
        ),
    ]
    if summary:
        rows.append(
            _el(
                f"{key}su",
                f"{key}t",
                TEXT,
                (left + 50, bottom - 40, 700, bottom - 8),
                text=summary,
                rid="summary",
            )
        )
    rows += [
        _el(
            f"{key}f",
            f"{key}w",
            LAYOUT,
            (divider_left, top, right - 20, bottom),
            rid="widget_frame",
        ),
        _el(
            f"{key}g",
            f"{key}f",
            LAYOUT,
            (divider_left + 4, top, right - 40, bottom),
        ),
        _el(
            f"{key}d",
            f"{key}g",
            VIEW,
            (divider_left + 4, top + 40, divider_left + 6, bottom - 40),
            rid="switch_divider_normal",
        ),
        _el(
            f"{key}s",
            f"{key}g",
            SWITCH,
            (divider_left + 6, top, right - 40, bottom),
            rid="switch_widget",
            flags=switch_flags,
        ),
    ]
    return rows


def aosp_row(
    key: str,
    top: int,
    title: str,
    *,
    checked: bool = False,
    summary: str = "",
    parent: str = "list",
) -> list[Element]:
    """A row of the AOSP two-target shape: the divider is a sibling of the
    text part, before the widget frame that holds the switch."""
    left, right = ROW_LEFT, ROW_RIGHT
    bottom = top + ROW_HEIGHT
    switch_flags = ("checkable", "clickable", "focusable") + (
        ("checked",) if checked else ()
    )
    rows = [
        _el(key, parent, LAYOUT, (left, top, right, bottom), flags=CLICK),
        _el(f"{key}w", key, LAYOUT, (left + 50, top, right, bottom)),
        _el(f"{key}t", f"{key}w", RELATIVE, (left + 50, top, 600, bottom)),
        _el(
            f"{key}ti",
            f"{key}t",
            TEXT,
            (left + 50, top + 20, 500, top + 60),
            text=title,
            rid="title",
        ),
    ]
    if summary:
        rows.append(
            _el(
                f"{key}su",
                f"{key}t",
                TEXT,
                (left + 50, top + 60, 560, bottom - 20),
                text=summary,
                rid="summary",
            )
        )
    rows += [
        _el(
            f"{key}d",
            f"{key}w",
            LAYOUT,
            (600, top, 700, bottom),
            rid="two_target_divider",
        ),
        _el(
            f"{key}di",
            f"{key}d",
            "android.widget.ImageView",
            (620, top + 60, 660, top + 90),
        ),
        _el(f"{key}dv", f"{key}d", VIEW, (670, top + 40, 671, bottom - 40)),
        _el(
            f"{key}f",
            f"{key}w",
            LAYOUT,
            (700, top, right - 20, bottom),
            rid="widget_frame",
        ),
        _el(
            f"{key}s",
            f"{key}f",
            SWITCH,
            (700, top, right - 20, bottom),
            rid="switchWidget",
            flags=switch_flags,
        ),
    ]
    return rows


def one_target_row(key: str, top: int, title: str, *, checked: bool = False):
    """A Samsung row whose switch is clickable and has no divider: the whole
    row is one target. Not a shape the row-part rule knows."""
    rows = samsung_row(key, top, title, checked=checked)
    return [e for e in rows if not e.resource_id.endswith("switch_divider_normal")]


def full_row_switch(key: str, top: int, title: str, *, checked: bool = False):
    """A row whose switch is not clickable: pressing anywhere toggles it."""
    rows = [
        _el(
            key,
            "list",
            LAYOUT,
            (ROW_LEFT, top, ROW_RIGHT, top + ROW_HEIGHT),
            flags=CLICK,
        ),
        _el(
            f"{key}ti",
            key,
            TEXT,
            (70, top + 40, 600, top + 110),
            text=title,
            rid="title",
        ),
        _el(
            f"{key}s",
            key,
            SWITCH,
            (800, top, 960, top + ROW_HEIGHT),
            rid="switchWidget",
            flags=("checkable",) + (("checked",) if checked else ()),
        ),
    ]
    return rows


def plain_row(key: str, top: int, title: str) -> list[Element]:
    return [
        _el(
            key,
            "list",
            LAYOUT,
            (ROW_LEFT, top, ROW_RIGHT, top + ROW_HEIGHT),
            flags=CLICK,
        ),
        _el(
            f"{key}ti",
            key,
            TEXT,
            (70, top + 40, 600, top + 110),
            text=title,
            rid="title",
        ),
    ]


def settings_screen(
    rows: list[list[Element]],
    *,
    name: str = "main",
    extra: list[Element] | None = None,
    decoration: bool = True,
) -> Screen:
    """A page: a scrollable container, a list below a header, the rows, and
    (like Samsung's) an empty ``round_corner`` view drawn over the whole list."""
    top = FIRST_TOP - 100
    elements = [
        _el("root", None, "android.widget.FrameLayout", (0, 0, *DISPLAY)),
        _el(
            "scroll",
            "root",
            "android.widget.ScrollView",
            (0, 0, *DISPLAY),
            flags=("scrollable",),
        ),
        _el(
            "list",
            "scroll",
            "androidx.recyclerview.widget.RecyclerView",
            (0, top, DISPLAY[0], DISPLAY[1]),
            rid="recycler_view",
            flags=("focusable",),
        ),
    ]
    for group in rows:
        elements.extend(group)
    elements.extend(extra or [])
    if decoration:
        elements.append(
            _el(
                "corner",
                "root",
                VIEW,
                (ROW_LEFT, 0, ROW_RIGHT, DISPLAY[1]),
                rid="round_corner",
            )
        )
    return Screen(
        serial="emulator-5554",
        captured_at=datetime(2026, 12, 3, tzinfo=UTC),
        package=PKG,
        activity=f".{name}",
        api_level=37,
        display=DISPLAY,
        elements=tuple(elements),
    )


def top_of(index: int) -> int:
    return FIRST_TOP + 40 + index * (ROW_HEIGHT + 6)


def page(
    *specs: tuple[str, str, bool],
    name: str = "main",
    extra: list[Element] | None = None,
    decoration: bool = True,
) -> Screen:
    """A page of rows given as (kind, title, checked); kinds are ``samsung``,
    ``aosp``, ``one_target``, ``full_row`` and ``plain``."""
    groups = []
    for index, (kind, title, checked) in enumerate(specs):
        key = f"r{index}"
        top = top_of(index)
        if kind == "samsung":
            groups.append(samsung_row(key, top, title, checked=checked))
        elif kind == "aosp":
            groups.append(aosp_row(key, top, title, checked=checked))
        elif kind == "one_target":
            groups.append(one_target_row(key, top, title, checked=checked))
        elif kind == "full_row":
            groups.append(full_row_switch(key, top, title, checked=checked))
        else:
            groups.append(plain_row(key, top, title))
    return settings_screen(groups, name=name, extra=extra, decoration=decoration)


def edited(screen: Screen, ident: str, **changes: object) -> Screen:
    """The screen with one element changed (by id)."""
    return Screen(
        serial=screen.serial,
        captured_at=screen.captured_at,
        package=screen.package,
        activity=screen.activity,
        api_level=screen.api_level,
        display=screen.display,
        elements=tuple(
            clone(e, **changes) if e.id == ident else e for e in screen.elements
        ),
    )


def flag_flipped(screen: Screen, switch_id: str, *, checked: bool) -> Screen:
    """The screen with the switch ``switch_id`` checked or not."""
    flags = [
        flag
        for e in screen.elements
        if e.id == switch_id
        for flag in e.flags
        if flag != "checked"
    ]
    if checked:
        flags.append("checked")
    return edited(screen, switch_id, flags=tuple(flags))


def retitled(screen: Screen, ident: str, text: str) -> Screen:
    return edited(screen, ident, text=text)


# -- a list whose first row is flush with its top (Samsung One UI) ------------------

S26_DISPLAY = (1080, 2340)
S26_LIST_TOP = 291


def s26_connections() -> Screen:
    """The shape of One UI's Connections page on a 1080x2340 phone: the first
    switch row (here "Alpha") starts at the list's top, whole. Bounds and classes
    copy the reported dump of the first row; the second row's inner bounds are
    invented (its divider centred). Texts and the package are invented."""
    list_top = S26_LIST_TOP
    on = ("checkable", "checked", "clickable")
    elements = [
        _el("root", None, "android.widget.FrameLayout", (0, 0, *S26_DISPLAY)),
        _el(
            "scroll",
            "root",
            "android.widget.ScrollView",
            (0, 0, *S26_DISPLAY),
            flags=("scrollable",),
        ),
        _el(
            "list",
            "scroll",
            "androidx.recyclerview.widget.RecyclerView",
            (0, list_top, *S26_DISPLAY),
            rid="recycler_view",
            flags=("focusable", "scrollable"),
        ),
        # the first row: 28,291,1052,475, flush with the list's top
        _el("r0", "list", LAYOUT, (28, 291, 1052, 475), flags=CLICK),
        _el("r0w", "r0", LAYOUT, (79, 291, 1052, 475)),
        _el("r0t", "r0w", RELATIVE, (79, 325, 318, 441)),
        _el("r0ti", "r0t", TEXT, (79, 325, 219, 391), text="Alpha", rid="title"),
        _el("r0su", "r0t", TEXT, (79, 391, 318, 441), text="Home", rid="summary"),
        _el("r0f", "r0w", LAYOUT, (855, 291, 1029, 475), rid="widget_frame"),
        _el("r0g", "r0f", LAYOUT, (861, 291, 990, 475)),
        _el(
            "r0d",
            "r0g",
            VIEW,
            (861, 352, 863, 414),
            rid="switch_divider_normal",
        ),
        _el(
            "r0s",
            "r0g",
            SWITCH,
            (863, 291, 990, 475),
            rid="switch_widget",
            flags=on,
        ),
        # the second row: 28,475,1052,621, inside the list
        _el("r1", "list", LAYOUT, (28, 475, 1052, 621), flags=CLICK),
        _el("r1w", "r1", LAYOUT, (79, 475, 1052, 621)),
        _el("r1t", "r1w", RELATIVE, (79, 500, 300, 596)),
        _el("r1ti", "r1t", TEXT, (79, 500, 219, 548), text="Beta", rid="title"),
        _el("r1su", "r1t", TEXT, (79, 548, 300, 596), text="Off", rid="summary"),
        _el("r1f", "r1w", LAYOUT, (855, 475, 1029, 621), rid="widget_frame"),
        _el("r1g", "r1f", LAYOUT, (861, 475, 990, 621)),
        _el(
            "r1d",
            "r1g",
            VIEW,
            (861, 517, 863, 579),
            rid="switch_divider_normal",
        ),
        _el(
            "r1s",
            "r1g",
            SWITCH,
            (863, 475, 990, 621),
            rid="switch_widget",
            flags=("checkable", "clickable"),
        ),
    ]
    return Screen(
        serial="emulator-5554",
        captured_at=datetime(2026, 12, 3, tzinfo=UTC),
        package=PKG,
        activity=".connections",
        api_level=37,
        display=S26_DISPLAY,
        elements=tuple(elements),
    )


def scrolled_up(screen: Screen, list_id: str, by: int) -> Screen:
    """The screen with the list ``list_id`` scrolled up by ``by`` pixels, as
    uiautomator reports it: every element below the list moves up, and its top
    is clamped to the list's top (its bottom is kept even when that leaves it
    above the top)."""
    parent = {e.id: e.parent for e in screen.elements}

    def below(ident: str) -> bool:
        up = parent[ident]
        while up is not None:
            if up == list_id:
                return True
            up = parent[up]
        return False

    top = next(e for e in screen.elements if e.id == list_id).bounds.top
    return Screen(
        serial=screen.serial,
        captured_at=screen.captured_at,
        package=screen.package,
        activity=screen.activity,
        api_level=screen.api_level,
        display=screen.display,
        elements=tuple(
            clone(
                e,
                bounds=Bounds(
                    e.bounds.left,
                    max(e.bounds.top - by, top),
                    e.bounds.right,
                    e.bounds.bottom - by,
                ),
            )
            if below(e.id)
            else e
            for e in screen.elements
        ),
    )
