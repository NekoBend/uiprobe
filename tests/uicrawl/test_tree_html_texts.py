"""`uiprobe tree --html`: the texts outside rows, in their place among the rows."""

from __future__ import annotations

import json
import re
import sys

import pytest

from uicrawl import crawl_tree
from uicrawl.cli.tree_html import FOLD_OTHER
from uicrawl.cli.tree_texts import LINE_JOIN, RowSpot, TextSpot, place_texts, same_line
from uiprobe.model import Bounds

from .test_tree import (
    CLICK,
    LEGEND,
    Folder,
    _close_writers,  # noqa: F401 - a fixture of the module this one builds on
    el,
    make_screen,
    run_tree,
)
from .test_tree_groups import html_of, json_of, listing, run_of
from .test_tree_scroll import listing as scroll_listing
from .test_tree_scroll import scroll

LINES = re.compile(r'<li class="outside">(.*?)</li>|<span class="name">(.*?)</span>')


def body(page):
    return page.split("</style>", 1)[1]


def seq(page):
    """The page in reading order: each text outside rows as `~text`, each row as
    its name."""
    return [
        f"~{text}" if text or not name else name
        for text, name in LINES.findall(body(page))
    ]


def screen_of(items, *, extra=()):
    """A screen of a FrameLayout with one child per item, in the order given:
    ("row", text, top) a clickable row 40 high, or ("text", text, left, top,
    right, bottom)."""
    elements = [el(1, cls="FrameLayout")]
    for number, item in enumerate(items, 2):
        if item[0] == "row":
            _, text, top = item
            elements.append(
                el(
                    number,
                    1,
                    cls="Button",
                    text=text,
                    flags=CLICK,
                    bounds=Bounds(0, top, 500, top + 40),
                )
            )
        else:
            _, text, left, top, right, bottom = item
            elements.append(
                el(number, 1, text=text, bounds=Bounds(left, top, right, bottom))
            )
    elements.extend(extra)
    return make_screen(".Home", elements)


def page_of(tmp_path, capsys, items, **kwargs):
    folder = run_of(tmp_path / "r", screen_of(items, **kwargs))
    return html_of(tmp_path, capsys, folder), folder


def text_at(text, top, left=0, height=20, width=100):
    return ("text", text, left, top, left + width, top + height)


def test_texts_stand_among_the_rows_by_position_not_by_document_order(tmp_path, capsys):
    items = [
        text_at("Last", 900),  # written first, lies lowest
        ("row", "R2", 300),
        text_at("Middle", 200),
        ("row", "R1", 100),
        text_at("First", 10),
    ]
    page, _ = page_of(tmp_path, capsys, items)
    # the rows keep their document order (R2 is listed first); a text goes
    # before the first row, in that order, that lies below it
    assert seq(page) == ["~First", "~Middle", "R2", "R1", "~Last"]


def test_a_text_is_placed_before_the_first_row_below_it_in_row_order(tmp_path, capsys):
    items = [
        ("row", "R1", 100),
        ("row", "R2", 300),
        text_at("Top", 10),
        text_at("Between", 200),
        text_at("Bottom", 900),
    ]
    page, _ = page_of(tmp_path, capsys, items)
    assert seq(page) == ["~Top", "R1", "~Between", "R2", "~Bottom"]
    assert 'class="between"' not in body(page)


def test_two_texts_at_one_height_are_one_line_left_to_right(tmp_path, capsys):
    items = [
        ("row", "R", 100),
        text_at("Dec 25", 300, left=400),  # first in the document, but right
        text_at("Nov 25", 300, left=50),
    ]
    page, _ = page_of(tmp_path, capsys, items)
    assert seq(page) == ["R", "~Nov 25   Dec 25"]
    assert LINE_JOIN == "   "
    assert '<li class="outside">Nov 25   Dec 25</li>' in page


def test_texts_at_different_heights_stay_on_their_own_lines(tmp_path, capsys):
    items = [("row", "R", 100), text_at("A", 300), text_at("B", 340)]
    page, _ = page_of(tmp_path, capsys, items)
    assert seq(page) == ["R", "~A", "~B"]


def box(top, bottom):
    return (0, top, 100, bottom)


@pytest.mark.parametrize(
    ("a", "b", "joined"),
    [
        # A is 100..140 (middle 120). B's middle must lie within A, A's within B.
        (box(100, 140), box(120, 160), True),  # B's middle 140 is A's bottom edge
        (box(100, 140), box(121, 161), False),  # B's middle 141 is below A
        (box(100, 140), box(100, 140), True),
        (box(100, 140), box(60, 100), False),  # B's middle 80, above A
        (box(100, 140), box(80, 120), True),  # B's middle 100 is A's top edge
        (box(100, 140), box(79, 119), False),  # B's middle 99 is above A
        (box(100, 140), box(110, 130), True),  # one inside the other
        (
            box(100, 140),
            box(0, 1000),
            False,
        ),  # A's middle 120 is inside B, B's 500 is not
        (box(100, 101), box(100, 102), True),  # middles of 100.5 and 101 (halves)
        (box(100, 101), box(101, 103), False),  # 100.5 is not in 101..103
    ],
)
def test_the_same_height_rule_at_its_edges(a, b, joined):
    assert same_line(a, b) is joined
    assert same_line(b, a) is joined


def test_the_same_height_rule_on_a_page_just_inside_and_just_outside(tmp_path, capsys):
    inside = [
        text_at("Left", 300, height=40),
        text_at("Right", 320, left=300, height=40),
    ]
    outside = [
        text_at("Left", 300, height=40),
        text_at("Right", 321, left=300, height=40),
    ]
    page, _ = page_of(tmp_path / "a", capsys, [("row", "R", 100), *inside])
    assert seq(page)[-1] == "~Left   Right"
    page, _ = page_of(tmp_path / "b", capsys, [("row", "R", 100), *outside])
    assert seq(page)[-2:] == ["~Left", "~Right"]


def test_every_text_is_shown_however_many(tmp_path, capsys):
    items = [("row", "R1", 100), ("row", "R2", 2000)]
    items += [text_at(f"T{n:02}", 150 + 25 * n) for n in range(60)]
    page, _ = page_of(tmp_path, capsys, items)
    shown = [x for x in seq(page) if x.startswith("~")]
    assert shown == [f"~T{n:02}" for n in range(60)]
    assert seq(page)[0] == "R1"
    assert seq(page)[-1] == "R2"
    assert FOLD_OTHER not in page


def test_a_separator_text_is_shown_once_as_the_gap_line(tmp_path, capsys):
    spec = [("row", "A"), ("row", "B"), ("sep", "Privacy"), ("row", "C"), ("row", "D")]
    folder = run_of(tmp_path / "r", listing(spec, footer=True))
    page = html_of(tmp_path, capsys, folder)
    assert body(page).count("Privacy") == 1
    assert '<li class="between">Privacy</li>' in page
    assert '<li class="outside">Footer</li>' in page
    assert FOLD_OTHER not in page


def test_a_separator_text_with_no_gap_line_is_still_shown(tmp_path, capsys):
    # the list has a separator, but no row below it is drawn: here the rows after
    # it are unnamed, so the page has no line to put the gap before
    spec = [("row", "A"), ("row", "B"), ("sep", "Privacy"), ("row", "")]
    folder = run_of(tmp_path / "r", listing(spec))
    page = html_of(tmp_path, capsys, folder)
    assert body(page).count("Privacy") == 1


def scrolled(tmp_path, first_extra, after_extra, *, same_id=True):
    """Rows A B C, then (after a scroll) C D E; two texts outside rows whose
    words and places differ between the reads."""

    def screen(rows, extra):
        base = scroll_listing(rows)
        elements = list(base.elements)
        for number, (text, bounds, *rid) in enumerate(extra, 100):
            elements.append(
                el(number, 1, text=text, bounds=bounds, resource_id=(rid or [""])[0])
            )
        return make_screen(base.activity, elements)

    first = screen("ABC", first_extra)
    after = screen("CDE", after_extra)
    assert (first.screen_id == after.screen_id) is same_id
    folder = Folder(tmp_path)
    folder.screen(first)
    folder.start("launch")
    folder.end(first.screen_id)
    scroll(folder, first, after)
    folder.finish()
    return folder


def spot(top):
    return Bounds(0, top, 300, top + 20)


def test_texts_of_a_scrolled_read_go_in_that_reads_place(tmp_path, capsys):
    folder = scrolled(
        tmp_path,
        [("Head", spot(5)), ("Shared", spot(1000))],
        [("Shared", spot(1000)), ("Later", spot(40))],
    )
    page = html_of(tmp_path, capsys, folder)
    # rows A B C of the first read; then the second read: its text "Later" lies
    # above D (its row at 50), "Shared" was shown already
    assert seq(page) == ["~Head", "A", "B", "C", "~Shared", "~Later", "D", "E"]


def test_a_text_seen_again_in_a_later_read_is_not_repeated(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(crawl_tree, "SCROLLED_REPEATS", "as_seen")
    folder = scrolled(
        tmp_path,
        [("Head", spot(5)), ("Shared", spot(1000))],
        [("Shared", spot(1000)), ("Later", spot(40))],
    )
    page = html_of(tmp_path, capsys, folder)
    assert [x for x in seq(page) if x.startswith("~")] == [
        "~Head",
        "~Shared",
        "~Later",
    ]


def test_the_fold_keeps_only_what_is_not_text(tmp_path, capsys):
    unnamed = el(90, 1, cls="ImageButton", flags=CLICK, bounds=Bounds(0, 500, 40, 540))
    items = [("row", "R", 100), text_at("Hello", 300)]
    page, _ = page_of(tmp_path, capsys, items, extra=[unnamed])
    assert f"{FOLD_OTHER} (1)" in page
    assert "unnamed element: [icon: ImageButton]" in page
    assert "text outside rows" not in page
    assert "~Hello" in seq(page)
    gone, _ = page_of(tmp_path / "x", capsys, items)
    assert FOLD_OTHER not in gone
    assert 'class="fold"' not in gone


def test_a_hostile_looking_text_is_escaped(tmp_path, capsys):
    bad = "<b>&\"'"
    page, _ = page_of(tmp_path, capsys, [("row", "R", 100), text_at(bad, 300)])
    assert '<li class="outside">&lt;b&gt;&amp;&quot;&#x27;</li>' in page
    assert "<b>" not in page
    assert "<script" not in page
    assert "default-src 'none'; style-src 'unsafe-inline'" in page


def test_the_page_has_no_text_line_when_the_run_recorded_no_texts(tmp_path, capsys):
    tmp_path.mkdir(parents=True, exist_ok=True)
    screen = screen_of([("row", "R", 100), text_at("Hello", 300)])
    folder = Folder(tmp_path, record_text=False)
    folder.screen(screen)
    folder.start("launch")
    folder.end(screen.screen_id)
    folder.finish()
    page = html_of(tmp_path, capsys, folder)
    assert 'class="outside"' not in body(page)
    assert "Hello" not in page
    assert "unnamed element: [icon: Button]" in page  # as before, in the fold


def test_the_text_tree_and_the_json_do_not_change(tmp_path, capsys):
    items = [
        text_at("Head", 10),
        ("row", "R1", 100),
        text_at("Dec 25", 200, left=400),
        text_at("Nov 25", 200, left=50),
        ("row", "R2", 300),
    ]
    folder = run_of(tmp_path / "r", screen_of(items))
    _, text, _ = run_tree(capsys, str(folder.path))
    # Golden text, as origin/main draws this screen: the three texts outside
    # rows are only counted in the last line.
    assert text.splitlines() == [
        "com.example.app (com.example.app)",
        "├─ R1 ·",
        "└─ R2 ·",
        LEGEND,
        "left out of the tree (see --json): texts outside rows: 3",
    ]
    data = json_of(capsys, folder)
    screen = next(iter(data["screens"].values()))
    assert [(e["name"], e["kind"], e["group"]) for e in screen["elements"]] == [
        ("Head", "text", None),
        ("R1", "row", None),
        ("Dec 25", "text", None),
        ("Nov 25", "text", None),
        ("R2", "row", None),
    ]
    assert "bounds" not in json.dumps(data)


def test_place_texts_keeps_rows_with_unknown_bounds_in_their_place():
    rows = [
        RowSpot(0, (0, 100, 10, 120), 1),
        RowSpot(0, None, 3),
        RowSpot(0, (0, 300, 10, 320), 5),
    ]
    texts = [
        TextSpot("above", 0, (0, 10, 10, 30), 0),
        TextSpot("middle", 0, (0, 200, 10, 220), 2),
        TextSpot("blind", 0, None, 4),  # no bounds: before the row after it
        TextSpot("below", 0, (0, 900, 10, 920), 6),
    ]
    found = place_texts(rows, texts)
    assert [[line.text for line in gap] for gap in found] == [
        ["above"],
        [],
        ["middle", "blind"],
        ["below"],
    ]


# -- what a review of the first version found ---------------------------------


def test_two_elements_with_the_same_words_after_a_scroll_both_show(tmp_path, capsys):
    folder = scrolled(
        tmp_path,
        [("OK", spot(1000), "first_ok")],
        [("OK", spot(1000), "second_ok")],
        same_id=False,
    )
    page = html_of(tmp_path, capsys, folder)
    assert seq(page).count("~OK") == 2


def test_the_same_element_seen_again_is_not_repeated_but_a_second_one_is(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(crawl_tree, "SCROLLED_REPEATS", "as_seen")
    folder = scrolled(
        tmp_path,
        [("OK", spot(1000), "same_ok")],
        [("OK", spot(1000), "same_ok")],
    )
    page = html_of(tmp_path, capsys, folder)
    assert seq(page).count("~OK") == 1


def test_a_separator_text_is_not_also_shown_as_a_caption_of_an_earlier_read(
    tmp_path, capsys
):
    first = listing(
        [("row", "A"), ("row", "B"), ("row", "C"), ("sep", "Privacy")], footer=False
    )
    second = listing(
        [("row", "B"), ("row", "C"), ("sep", "Privacy"), ("row", "D"), ("row", "E")]
    )
    folder = Folder(tmp_path)
    folder.screen(first)
    folder.screen(second)
    folder.start("launch")
    folder.end(first.screen_id)
    scroll(folder, first, second)
    folder.finish()
    page = html_of(tmp_path, capsys, folder)
    assert body(page).count("Privacy") == 1
    assert '<li class="between">Privacy</li>' in page


def list_screen(rows, captions):
    """A list of ("row", text, top) and ("sep", text, top) children, and texts
    outside it: ("text", text, top)."""
    elements = [
        el(1, cls="FrameLayout"),
        el(2, 1, cls="RecyclerView", flags=("scrollable",)),
    ]
    number = 3
    for kind, text, top in rows:
        box = Bounds(0, top, 500, top + 40)
        if kind == "row":
            elements.append(el(number, 2, cls="LinearLayout", flags=CLICK, bounds=box))
        else:
            elements.append(el(number, 2, cls="LinearLayout", bounds=box))
        elements.append(el(number + 1, number, text=text, bounds=box))
        number += 2
    for _, text, top in captions:
        elements.append(el(number, 1, text=text, bounds=Bounds(0, top, 500, top + 20)))
        number += 1
    return make_screen(".Mixed", elements)


def test_a_separator_and_a_caption_are_ordered_together_by_position(tmp_path, capsys):
    screen = list_screen(
        [
            ("row", "A", 50),
            ("sep", "Privacy", 150),
            ("row", "B", 250),
            ("row", "C", 350),
        ],
        [("text", "Caption", 100)],
    )
    folder = run_of(tmp_path / "r", screen)
    page = html_of(tmp_path, capsys, folder)
    lines = re.findall(r'<li class="(between|outside)">(.*?)</li>', body(page))
    assert lines == [("outside", "Caption"), ("between", "Privacy")]


def test_a_caption_below_a_separator_comes_after_its_line(tmp_path, capsys):
    screen = list_screen(
        [
            ("row", "A", 50),
            ("sep", "Privacy", 150),
            ("row", "B", 250),
            ("row", "C", 350),
        ],
        [("text", "Late", 200)],
    )
    page = html_of(tmp_path, capsys, run_of(tmp_path / "r", screen))
    lines = re.findall(r'<li class="(between|outside)">(.*?)</li>', body(page))
    assert lines == [("between", "Privacy"), ("outside", "Late")]


def test_texts_of_the_same_height_group_with_an_earlier_line_across_a_tall_one(
    tmp_path, capsys
):
    items = [
        ("row", "R", 10),
        ("text", "Tall", 200, 105, 500, 300),
        ("text", "First", 0, 100, 100, 140),
        ("text", "Third", 100, 110, 190, 150),
    ]
    page, _ = page_of(tmp_path, capsys, items)
    assert seq(page) == ["R", "~First   Third", "~Tall"]


def test_every_joined_pair_follows_the_rule():
    # the middles of the three are 120, 130 and 100: each lies in the others
    a, b, c = (0, 100, 10, 140), (0, 110, 10, 150), (0, 60, 10, 140)
    texts = [
        TextSpot(n, 0, box, i)
        for i, (n, box) in enumerate(zip("abc", (a, b, c), strict=True))
    ]
    boxes = {t.label: t.bounds for t in texts}
    for gap in place_texts([], texts):
        for line in gap:
            members = [boxes[name] for name in line.text.split(LINE_JOIN)]
            for x in members:
                for y in members:
                    assert x is not None
                    assert y is not None
                    assert same_line(x, y)


def test_a_caption_of_a_read_keeps_its_place_when_a_fuller_row_replaces_the_row(
    tmp_path, capsys
):
    from .test_tree_scroll import shelf

    first, _ = shelf([(("Cut",), 2300, 2400)])
    # the caption is the last element of the first read, above the row
    first = make_screen(
        first.activity,
        [*first.elements, el(90, 1, text="Caption", bounds=Bounds(0, 100, 300, 120))],
    )
    after, _ = shelf([(("Cut", "On"), 300, 500)])
    folder = Folder(tmp_path)
    for screen in (first, after):
        folder.screen(screen)
    folder.start("launch")
    folder.end(first.screen_id)
    scroll(folder, first, after)
    folder.finish()
    page = html_of(tmp_path, capsys, folder)
    assert seq(page) == ["~Caption", "Cut"]


def footer_run(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    home = screen_of([("row", "Go", 100)])
    first = make_screen(
        ".A",
        [
            el(1, cls="FrameLayout"),
            el(
                2,
                1,
                cls="Button",
                text="A1",
                flags=CLICK,
                bounds=Bounds(0, 100, 500, 140),
            ),
            el(3, 1, text="Footer of A", bounds=Bounds(0, 900, 500, 920)),
        ],
    )
    second = make_screen(
        ".B",
        [
            el(1, cls="FrameLayout"),
            el(
                2,
                1,
                cls="Button",
                text="B1",
                flags=CLICK,
                bounds=Bounds(0, 100, 500, 140),
            ),
        ],
    )
    folder = Folder(tmp_path)
    ids = [folder.screen(s) for s in (home, first, second)]
    folder.start("launch")
    folder.end(ids[0])
    folder.tap(home, 2, ids[1])
    folder.start("back", ids[1])
    folder.end(ids[0])
    folder.tap(home, 2, ids[2])
    folder.finish()
    return folder


def test_the_footer_of_a_screen_comes_before_the_screen_a_further_press_led_to(
    tmp_path, capsys
):
    page = html_of(tmp_path, capsys, footer_run(tmp_path / "f"))
    order = seq(page)
    assert order.index("~Footer of A") < order.index("(pressed again)")
    assert order.index("A1") < order.index("~Footer of A")
    assert order.index("(pressed again)") < order.index("B1")


def steps_of(call):
    """How many bytecode instructions of tree_texts.py `call` runs: the same on a
    slow and a fast machine, unlike its time. Work inside C functions does not
    count."""
    steps = 0
    counted = place_texts.__code__.co_filename
    tool = 4  # an id that Python leaves free for any tool

    def count(code, _offset):
        nonlocal steps
        steps += code.co_filename == counted

    instruction = sys.monitoring.events.INSTRUCTION
    sys.monitoring.use_tool_id(tool, "steps_of")
    try:
        sys.monitoring.register_callback(tool, instruction, count)
        sys.monitoring.set_events(tool, instruction)
        call()
    finally:
        sys.monitoring.set_events(tool, 0)
        sys.monitoring.register_callback(tool, instruction, None)
        sys.monitoring.free_tool_id(tool)
    return steps


def texts_below_the_rows(count):
    """Texts of many heights, all below as many rows."""
    rows = [RowSpot(0, (0, 10 * n, 10, 10 * n + 5), n) for n in range(count)]
    texts = [
        TextSpot(f"t{n}", 0, (0, 50000 + n, 10, 50004 + n), n) for n in range(count)
    ]
    return rows, texts


def texts_on_one_line(count):
    return [], [TextSpot(f"s{n}", 0, (n, 100, n + 1, 140), n) for n in range(count)]


@pytest.mark.parametrize("make", [texts_below_the_rows, texts_on_one_line])
def test_many_texts_are_placed_and_grouped_without_comparing_all_pairs(make):
    # Four times the texts take a little over four times the steps; comparing
    # every text with every row, or with every other text, would take sixteen.
    small, large = make(200), make(800)
    few = steps_of(lambda: place_texts(*small))
    many = steps_of(lambda: place_texts(*large))
    assert few > 200
    assert many > 800
    assert many < 7 * few, (few, many)


def test_thousands_of_texts_below_the_rows_come_last_in_order():
    rows, texts = texts_below_the_rows(4000)
    gaps = place_texts(rows, texts)
    assert len(gaps) == len(rows) + 1
    *between, last = gaps
    assert not any(between)
    labels = [label for line in last for label in line.text.split(LINE_JOIN)]
    assert labels == [t.label for t in texts]


def test_thousands_of_texts_on_one_line_make_one_line():
    _, texts = texts_on_one_line(4000)
    (lines,) = place_texts([], texts)
    assert [line.text for line in lines] == [LINE_JOIN.join(t.label for t in texts)]
