"""Where the texts outside rows go among the rows of a screen, for the HTML page.

Pure functions on plain numbers: no file, no device. `cli/tree.py` gives the
rows and the texts of one screen and gets back, for each gap between rows, the
lines of text to write there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

# Texts on one line are written side by side, left to right, with this between.
LINE_JOIN: Final = "   "

Box = tuple[int, int, int, int]  # left, top, right, bottom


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
    bounds (None when unknown) and its place in document order."""

    view: int
    bounds: Box | None
    order: int


@dataclass(slots=True)
class TextSpot:
    """A text outside rows, already shortened and escaped for display."""

    label: str
    view: int
    bounds: Box | None
    order: int


def _below(row: Box, text: Box) -> bool:
    """The row lies below the text: by top, then by left."""
    return (row[1], row[0]) > (text[1], text[0])


def _slot(rows: Sequence[RowSpot], text: TextSpot) -> int:
    """The index of the row the text goes before (len(rows): after the last).

    A text with bounds goes before the first row of its own read that lies
    below it; the coordinates of two reads are not comparable, so another
    read's row never decides. When no row of its read lies below it, it goes
    after the last row of its read, or, when its read has no row, after the
    last row of the reads before it. A row with unknown bounds is never
    judged. A text with unknown bounds goes before the first row that follows
    it in document order."""
    if text.bounds is None:
        return next((i for i, r in enumerate(rows) if r.order > text.order), len(rows))
    box = text.bounds
    last = -1
    for i, row in enumerate(rows):
        if row.view != text.view:
            continue
        if row.bounds is not None and _below(row.bounds, box):
            return i
        last = i
    if last >= 0:
        return last + 1
    earlier = [i for i, r in enumerate(rows) if r.view < text.view]
    return earlier[-1] + 1 if earlier else 0


def _lines(texts: list[TextSpot]) -> list[str]:
    """Order the texts of one gap and join those at the same height."""
    placed: list[tuple[TextSpot, Box]] = sorted(
        ((t, t.bounds) for t in texts if t.bounds is not None),
        key=lambda p: (p[0].view, p[1][1], p[1][0], p[0].order),
    )
    lines: list[list[tuple[TextSpot, Box]]] = []
    for item in placed:
        line = lines[-1] if lines else None
        if (
            line is not None
            and line[0][0].view == item[0].view
            and all(same_line(box, item[1]) for _, box in line)
        ):
            line.append(item)
        else:
            lines.append([item])
    out = [
        LINE_JOIN.join(
            t.label for t, _ in sorted(line, key=lambda p: (p[1][0], p[0].order))
        )
        for line in lines
    ]
    out.extend(
        t.label for t in sorted(texts, key=lambda t: t.order) if t.bounds is None
    )
    return out


def place_texts(rows: Sequence[RowSpot], texts: Sequence[TextSpot]) -> list[list[str]]:
    """The lines to write before each row, and, last, after the final row:
    `len(rows) + 1` lists. Rows keep their order; only texts are placed."""
    gaps: list[list[TextSpot]] = [[] for _ in range(len(rows) + 1)]
    for text in texts:
        gaps[_slot(rows, text)].append(text)
    return [_lines(gap) for gap in gaps]
