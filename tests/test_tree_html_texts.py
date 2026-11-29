"""`uiprobe tree --html`: the texts outside rows, in their place among the rows."""

from __future__ import annotations

import json
import re

import pytest

from tests.test_tree import (
    CLICK,
    LEGEND,
    Folder,
    _close_writers,  # noqa: F401 - a fixture of the module this one builds on
    el,
    make_screen,
    run_tree,
)
from tests.test_tree_groups import html_of, json_of, listing, run_of
from tests.test_tree_scroll import listing as scroll_listing
from tests.test_tree_scroll import scroll
from uiprobe import crawl_tree
from uiprobe.cli.tree_html import FOLD_OTHER
from uiprobe.cli.tree_texts import LINE_JOIN, RowSpot, TextSpot, place_texts, same_line
from uiprobe.model import Bounds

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


def scrolled(tmp_path, first_extra, after_extra):
    """Rows A B C, then (after a scroll) C D E; two texts outside rows whose
    words and places differ between the reads."""

    def screen(rows, extra):
        base = scroll_listing(rows)
        elements = list(base.elements)
        for number, (text, bounds) in enumerate(extra, 100):
            elements.append(el(number, 1, text=text, bounds=bounds))
        return make_screen(base.activity, elements)

    first = screen("ABC", first_extra)
    after = screen("CDE", after_extra)
    assert first.screen_id == after.screen_id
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
    assert place_texts(rows, texts) == [["above"], [], ["middle", "blind"], ["below"]]
