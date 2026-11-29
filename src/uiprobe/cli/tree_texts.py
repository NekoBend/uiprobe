"""Where the texts outside rows go among the rows of a screen, for the HTML page.

Pure functions on plain numbers: no file, no device. `cli/tree.py` gives the
rows and the texts of one screen and gets back, for each gap between rows, the
lines of text to write there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

# Texts on one line are written side by side, left to right, with this between.
LINE_JOIN: Final = "   "

Box = tuple[int, int, int, int]  # left, top, right, bottom
Key = tuple[int, int, int]  # read, top, left


def same_line(a: Box, b: Box) -> bool:
    """The one rule for "these two texts are at the same height": the vertical
    middle of each lies within the other's top and bottom (the edges count as
    within). Written with doubled numbers, so that a middle that falls between
    two pixels needs no rounding."""
    mid_a = a[1] + a[3]
    mid_b = b[1] + b[3]
    return 2 * b[1] <= mid_a <= 2 * b[3] and 2 * a[1] <= mid_b <= 2 * a[3]


@dataclass(slots=True)
class RowSpot:
    """A row line of the screen: its read (a rank, 0 for the first read), its
    bounds (None when unknown) and its place in document order. `extra` holds
    the (read, bounds) of the cut-off versions of the row that a fuller row
    replaced: texts of those reads are placed against them."""

    view: int
    bounds: Box | None
    order: int
    extra: tuple[tuple[int, Box | None], ...] = ()


@dataclass(slots=True)
class TextSpot:
    """A text outside rows, already shortened and escaped for display."""

    label: str
    view: int
    bounds: Box | None
    order: int


@dataclass(slots=True)
class Line:
    """One line of the page: the texts of one height, joined. `key` is where it
    lies (None when its text has no bounds)."""

    text: str
    key: Key | None


class _Index:
    """The rows of a screen, for finding in O(log n) the first row (in list
    order) that lies below a text."""

    def __init__(self, rows: list[RowSpot]) -> None:
        self.count = len(rows)
        placed: dict[int, list[tuple[tuple[int, int], int]]] = {}
        self.last: dict[int, int] = {}
        orders: list[tuple[int, int]] = []
        for i, row in enumerate(rows):
            orders.append((row.order, i))
            for view, box in ((row.view, row.bounds), *row.extra):
                self.last[view] = max(self.last.get(view, -1), i)
                if box is not None:
                    placed.setdefault(view, []).append(((box[1], box[0]), i))
        self.keys: dict[int, list[tuple[int, int]]] = {}
        self.first: dict[int, list[int]] = {}
        for view, items in placed.items():
            items.sort()
            self.keys[view] = [key for key, _ in items]
            self.first[view] = _suffix_min([i for _, i in items])
        orders.sort()
        self.orders = [o for o, _ in orders]
        self.order_first = _suffix_min([i for _, i in orders])
        self.views = sorted(self.last)
        running = -1
        self.upto = [running]  # the last row of the first n reads, by n
        for view in self.views:
            running = max(running, self.last[view])
            self.upto.append(running)

    def slot(self, text: TextSpot) -> int:
        """The index of the row the text goes before (the row count: after the
        last row).

        A text with bounds goes before the first row of its own read that lies
        below it (by top, then left); the coordinates of two reads are not
        comparable, so another read's row never decides. When no row of its
        read lies below it, it goes after the last row of its read, or, when
        its read has no row, after the last row of the reads before it. A row
        with unknown bounds is never judged. A text with unknown bounds goes
        before the first row that follows it in document order."""
        if text.bounds is None:
            at = bisect_right(self.orders, text.order)
            return self.order_first[at] if at < self.count else self.count
        keys = self.keys.get(text.view)
        if keys:
            at = bisect_right(keys, (text.bounds[1], text.bounds[0]))
            if at < len(keys):
                return self.first[text.view][at]
        if text.view in self.last:
            return self.last[text.view] + 1
        return self.upto[bisect_left(self.views, text.view)] + 1


def bisect_left(items: list[Any], value: Any) -> int:  # noqa: ANN401
    """The first place in the sorted `items` whose item is not below `value`."""
    low, high = 0, len(items)
    while low < high:
        middle = (low + high) // 2
        if items[middle] < value:
            low = middle + 1
        else:
            high = middle
    return low


def bisect_right(items: list[Any], value: Any) -> int:  # noqa: ANN401
    """The first place in the sorted `items` whose item is above `value`."""
    low, high = 0, len(items)
    while low < high:
        middle = (low + high) // 2
        if value < items[middle]:
            high = middle
        else:
            low = middle + 1
    return low


def _suffix_min(values: list[int]) -> list[int]:
    out = list(values)
    for i in range(len(out) - 2, -1, -1):
        out[i] = min(out[i], out[i + 1])
    return out


@dataclass(slots=True)
class _Open:
    """A line being built, with what a newcomer is compared with. A text joins
    when its middle lies within every member and every member's middle lies
    within it: that is `same_line` against each member, kept as four numbers
    (all doubled): the highest top, the lowest bottom, the lowest and the
    highest middle."""

    view: int
    members: list[TextSpot] = field(default_factory=list)
    top: int = 0
    bottom: int = 0
    low: int = 0
    high: int = 0

    def fits(self, box: Box) -> bool:
        mid = box[1] + box[3]
        return (
            2 * self.top <= mid <= 2 * self.bottom
            and 2 * box[1] <= self.low
            and self.high <= 2 * box[3]
        )

    def add(self, text: TextSpot, box: Box) -> None:
        mid = box[1] + box[3]
        if not self.members:
            self.top, self.bottom, self.low, self.high = box[1], box[3], mid, mid
        else:
            self.top = max(self.top, box[1])
            self.bottom = min(self.bottom, box[3])
            self.low = min(self.low, mid)
            self.high = max(self.high, mid)
        self.members.append(text)


def _left(pair: tuple[Box, TextSpot]) -> tuple[int, int]:
    return (pair[0][0], pair[1].order)


def _lines(texts: list[TextSpot]) -> list[Line]:
    """Order the texts of one gap and join those at the same height.

    The texts are swept from the top (read, top, left, document order). Each
    joins the first still open line it is at the same height as, as `same_line`
    says, with every text already on that line; else it starts a line. A line
    is closed once a later text starts below its lowest bottom. The texts of a
    line are written left to right."""
    known = [(t, t.bounds) for t in texts if t.bounds is not None]
    known.sort(key=lambda p: (p[0].view, p[1][1], p[1][0], p[0].order))  # type: ignore[index]
    done: list[tuple[Key, _Open]] = []
    opened: list[_Open] = []
    for text, box in known:  # type: ignore[misc]
        if opened and opened[0].view != text.view:
            opened.clear()
        opened[:] = [o for o in opened if o.bottom >= box[1]]
        found = next((o for o in opened if o.fits(box)), None)
        if found is None:
            found = _Open(text.view)
            opened.append(found)
            done.append(((text.view, box[1], box[0]), found))
        found.add(text, box)
    out = [
        Line(
            LINE_JOIN.join(t.label for _, t in sorted(boxed, key=_left)),
            key,
        )
        for key, line in done
        if (boxed := [(t.bounds, t) for t in line.members if t.bounds is not None])
    ]
    out.extend(
        Line(t.label, None)
        for t in sorted((t for t in texts if t.bounds is None), key=lambda t: t.order)
    )
    return out


def place_texts(rows: list[RowSpot], texts: list[TextSpot]) -> list[list[Line]]:
    """The lines to write before each row, and, last, after the final row:
    `len(rows) + 1` lists. Rows keep their order; only texts are placed."""
    index = _Index(rows)
    gaps: list[list[TextSpot]] = [[] for _ in range(len(rows) + 1)]
    for text in texts:
        gaps[index.slot(text)].append(text)
    return [_lines(gap) for gap in gaps]


def merge_lines(
    seps: list[tuple[str, Key | None]], lines: list[Line]
) -> list[tuple[str, str]]:
    """The separator lines and the lines of text of one gap in one order, as
    (kind, text) with kind "between" or "outside". The separators keep their
    order; a line of text goes before the first separator that lies below it
    (read, top, left), after the others. Lines without a place come last."""
    out: list[tuple[str, str]] = []
    at = 0
    for line in lines:
        if line.key is None:
            continue
        while at < len(seps):
            sep_key = seps[at][1]
            if sep_key is not None and sep_key > line.key:
                break
            out.append(("between", seps[at][0]))
            at += 1
        out.append(("outside", line.text))
    out.extend(("between", text) for text, _ in seps[at:])
    out.extend(("outside", line.text) for line in lines if line.key is None)
    return out
