"""Watching the switches of rows whose text part the crawl pressed.

With ``Policy.press_row_part_of_switch_rows`` (and ``skip_toggles``,
``skip_two_target_rows`` and the tap window check on; a row on a screen whose
rotation is not 0 stays refused, judged per screen) the crawl may press the text
part of a switch row (see `uiprobe.guards.switchrows`). A press there should
leave the row's switch alone; this module is how the engine finds out, and how
it stops when it cannot be sure. It holds no clock, device or file.

* Anchor. A row is told apart by its anchor: the package, the classes and
  resource ids above it and in its subtree, the text of its ``:id/title`` and
  the titles of the rows next to it. Not the summary, flags, bounds or the
  screen id, so a flipped switch that changes them is still the same row. An
  anchor must be unique on the screen when the press is planned, in the read
  made right before the send, and at every comparison; a look-alike is never
  guessed at.
* Watch. Opened when the press is approved, before anything is sent, with the
  switch's state from that read. At most one is open; while one is, no other
  row part is pressed, replays included. A row part is pressed at most once
  per run.
* "No change" needs proof: a read that is reached by BACK or without a
  transition, the anchor unique, the state the same, and an agreeing read at
  least a second later. After that the anchor is still compared in every read
  of the run (observations and the reads right before a send), and a
  difference anywhere is a change.
* Fail closed. "Unknown" is the result when the anchor is missing on its own
  screen or is not unique, on a restart of the app, a reconnect, a send that
  failed or the end of the run while the watch is open, or after 20 actions
  without proof. A change and "unknown" both stop all row-part presses for the
  rest of the run. The results and the stop are only ever added to: nothing
  that is read later, and no `CrawlEngine.withdraw`, takes one back.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from uiprobe.crawl.actions import (
    ANOTHER_SWITCH_CHANGED,
    SWITCH_CHANGE_CANNOT_BE_TOLD,
    RowPartResult,
)

if TYPE_CHECKING:
    from uiprobe.crawl.prints import _Prints
    from uiprobe.model import Element, Screen

_TITLE_ID: Final = ":id/title"
# The seconds between the read that shows no change and the one that agrees.
AGREE_SECONDS: Final = 1.0
# The actions after which a watch that still has no proof is "unknown".
WATCH_ACTIONS: Final = 20
# The re-reads asked for one watch while the agreeing read is awaited.
MAX_REREADS: Final = 3
_NAME_LIMIT: Final = 80

Anchor = tuple[object, ...]


def _title_of(prints: _Prints, element: Element) -> str:
    """The text of the first ``:id/title`` element at or below ``element``, else
    the element's own text; stripped."""
    for e in (element, *prints.descendants(element)):
        if e.resource_id.endswith(_TITLE_ID):
            return e.text.strip()
    return element.text.strip()


class _View:
    """What the anchors of one screen are made of."""

    def __init__(self, screen: Screen, prints: _Prints) -> None:
        self.screen = screen
        self.prints = prints
        self._siblings: dict[str | None, list[Element]] = {}
        self._anchors: dict[str, Anchor] = {}
        known = {e.id for e in screen.elements}
        for e in screen.elements:
            key = e.parent if e.parent in known else None
            self._siblings.setdefault(key, []).append(e)

    def anchor(self, row: Element) -> Anchor:
        found = self._anchors.get(row.id)
        if found is None:
            found = self._anchors[row.id] = self._make_anchor(row)
        return found

    def _make_anchor(self, row: Element) -> Anchor:
        below = self.prints.descendants(row)
        index = {row.id: 0}
        index.update({e.id: n + 1 for n, e in enumerate(below)})
        shape = tuple(
            (e.class_name, e.resource_id, index.get(e.parent or "", -1)) for e in below
        )
        up = tuple((a.class_name, a.resource_id) for a in self.prints.ancestors(row))
        peers = self._siblings.get(self._parent_key(row), [])
        position = next((n for n, e in enumerate(peers) if e.id == row.id), -1)
        before = _title_of(self.prints, peers[position - 1]) if position > 0 else None
        after = (
            _title_of(self.prints, peers[position + 1])
            if 0 <= position < len(peers) - 1
            else None
        )
        return (
            self.screen.package,
            row.class_name,
            row.resource_id,
            up,
            shape,
            _title_of(self.prints, row),
            before,
            after,
        )

    def _parent_key(self, row: Element) -> str | None:
        known = {e.id for e in self.screen.elements}
        return row.parent if row.parent in known else None

    def weak(self, row: Element) -> tuple[object, ...]:
        """What a row keeps when its shape changes: package, activity, the
        row's class and resource id, what is above it and its title. A row with
        the same one counts as pressed already."""
        up = tuple((a.class_name, a.resource_id) for a in self.prints.ancestors(row))
        return (
            self.screen.package,
            self.screen.activity,
            row.class_name,
            row.resource_id,
            up,
            _title_of(self.prints, row),
        )

    def matches(self, anchor: Anchor) -> list[Element]:
        """The elements of the screen that have ``anchor``."""
        package, class_name, resource_id = anchor[0], anchor[1], anchor[2]
        shape = anchor[4]
        size = len(shape) if isinstance(shape, tuple) else -1
        if self.screen.package != package:
            return []
        return [
            e
            for e in self.screen.elements
            if e.class_name == class_name
            and e.resource_id == resource_id
            and len(self.prints.descendants(e)) == size
            and self.anchor(e) == anchor
        ]

    def _key_of(self, e: Element) -> tuple[object, ...]:
        """What tells a checkable element apart: the anchor of the row it is in
        (the nearest clickable above it, else itself), its class, resource id and
        its place in that row."""
        row = next(
            (a for a in reversed(self.prints.ancestors(e)) if "clickable" in a.flags),
            e,
        )
        below = [row, *self.prints.descendants(row)]
        place = next((n for n, x in enumerate(below) if x.id == e.id), -1)
        return (self.anchor(row), e.class_name, e.resource_id, place)

    def snapshot(self) -> tuple[dict[tuple[object, ...], bool], bool]:
        """Every checkable element of the screen: its key and checked state, and
        whether two of them have the same key (they cannot be told apart)."""
        found: dict[tuple[object, ...], bool] = {}
        dup = False
        for e in self.screen.elements:
            if "checkable" not in e.flags:
                continue
            key = self._key_of(e)
            dup = dup or key in found
            found[key] = "checked" in e.flags
        return found, dup

    def duplicated(self) -> set[tuple[object, ...]]:
        """The keys that two or more checkable elements of the screen share
        (their states cannot be told apart, and one overwrites the other in
        `snapshot`)."""
        seen: set[tuple[object, ...]] = set()
        twice: set[tuple[object, ...]] = set()
        for e in self.screen.elements:
            if "checkable" not in e.flags:
                continue
            key = self._key_of(e)
            if key in seen:
                twice.add(key)
            seen.add(key)
        return twice

    def switch_key(self, row: Element) -> tuple[object, ...] | None:
        """The key of the row's one checkable element."""
        found = [e for e in self.prints.descendants(row) if "checkable" in e.flags]
        return self._key_of(found[0]) if len(found) == 1 else None

    def state_of(self, row: Element) -> bool | None:
        """The checked state of the row's one checkable element, None when it
        does not hold exactly one."""
        found = [e for e in self.prints.descendants(row) if "checkable" in e.flags]
        if len(found) != 1:
            return None
        return "checked" in found[0].flags


@dataclass(slots=True)
class _Watch:
    """A row part press whose switch is compared after the press."""

    anchor: Anchor
    weak: tuple[object, ...]
    title: str
    screen_id: str
    package: str
    snap: dict[tuple[object, ...], bool]
    focus: tuple[object, ...] | None
    before: bool
    sent_at: int
    action_id: int | None
    sent: bool = False
    first_equal: float | None = None
    to_screen_id: str | None = None
    rereads: int = 0
    # "open": no proof yet. "clear": seen unchanged twice. "final": a change or
    # "unknown" was recorded (and the run's row-part presses stopped).
    phase: str = "open"


class _RowParts:
    """The watches, the results and the stop of one run (see the module
    docstring). Nothing in here is part of the engine's withdrawable state."""

    def __init__(self, *, active: bool) -> None:
        self.active = active
        self.stopped = False
        self.stop_reason = ""
        self.results: list[RowPartResult] = []
        self.writer_id: int | None = None
        self._watches: list[_Watch] = []
        self._view: _View | None = None

    # -- planning ----------------------------------------------------------------

    def view_of(self, screen: Screen, prints: _Prints) -> _View:
        view = self._view
        if view is None or view.screen is not screen:
            view = self._view = _View(screen, prints)
        return view

    def open_watch(self) -> _Watch | None:
        return next((w for w in self._watches if w.phase == "open"), None)

    def pressed(self, anchor: Anchor, weak: tuple[object, ...]) -> bool:
        """Whether this row (by its anchor, or by what it keeps when its shape
        changes) was pressed already."""
        return any(w.anchor == anchor or w.weak == weak for w in self._watches)

    def waiting(self) -> bool:
        """Whether an open watch has its first agreeing read and awaits the
        second, with re-reads left to ask for it."""
        w = self.open_watch()
        return w is not None and w.first_equal is not None and w.rereads < MAX_REREADS

    def asked_reread(self) -> None:
        w = self.open_watch()
        if w is not None:
            w.rereads += 1

    def chance(
        self, view: _View, row: Element, anchor: Anchor | None = None
    ) -> tuple[Anchor, bool] | None:
        """``(anchor, state)`` of ``row`` when a press may be planned on it:
        the anchor is unique on the screen, the row holds one switch and no two
        checkable elements of the screen look alike; None otherwise (also when
        row parts are stopped, a watch is open or the row was pressed already)."""
        if self.stopped or self.open_watch() is not None:
            return None
        found = view.anchor(row)
        if anchor is not None and found != anchor:
            return None
        state = view.state_of(row)
        if (
            state is None
            or len(view.matches(found)) != 1
            or self.pressed(found, view.weak(row))
            or view.snapshot()[1]
        ):
            return None
        return found, state

    def arm(
        self,
        view: _View,
        anchor: Anchor,
        row: Element,
        screen_id: str,
        *,
        state: bool,
        sent: int,
    ) -> None:
        """Open the watch of an approved press (before it is sent): every
        checkable element of the screen is recorded with its state."""
        title = _title_of(view.prints, row)[:_NAME_LIMIT]
        snap, _dup = view.snapshot()
        self._watches.append(
            _Watch(
                anchor,
                view.weak(row),
                title,
                screen_id,
                view.screen.package,
                snap,
                view.switch_key(row),
                state,
                sent,
                self.writer_id,
            )
        )
        self.writer_id = None

    def sent(self, count: int) -> None:
        """The armed press was sent: ``count`` actions are counted now."""
        w = self._last_unsent()
        if w is not None:
            w.sent = True
            w.sent_at = count
            if w.action_id is None:
                w.action_id = count

    def _last_unsent(self) -> _Watch | None:
        return next((w for w in reversed(self._watches) if not w.sent), None)

    def discard_unsent(self) -> None:
        """An approved press was never reported as sent and the engine goes on:
        its watch goes, with no result."""
        self._watches = [w for w in self._watches if w.sent]

    def release(self, action_id: int) -> None:
        """The press ``action_id`` was closed as not sent: its watch goes, with
        no result (nothing reached the device)."""
        self._watches = [w for w in self._watches if w.sent or w.action_id != action_id]

    # -- results -----------------------------------------------------------------

    def _record(
        self,
        w: _Watch,
        *,
        toggled: bool | str,
        after: bool | None = None,
        reason: str = "",
        late: bool = False,
    ) -> None:
        self.results.append(
            RowPartResult(
                w.action_id if w.action_id is not None else w.sent_at,
                toggled,
                w.title,
                w.screen_id,
                w.to_screen_id,
                w.before,
                after,
                reason,
                late,
            )
        )
        if toggled is not False:
            w.phase = "final"
            if not self.stopped:
                self.stopped = True
                self.stop_reason = (
                    "a switch changed" if toggled is True else f"unknown: {reason}"
                )
        else:
            w.phase = "clear"

    def _verdict(  # noqa: PLR0911 - one return per kind of answer
        self, w: _Watch, view: _View, *, lenient: bool = False
    ) -> tuple[str, str, bool | None]:
        """What ``view`` shows of the watch: ``("other", ...)`` when it is not
        the pressed screen (nothing is proved by it), ``("same", ...)`` when
        every checkable element matches one to one with the same state,
        ``("changed", ...)`` when the same elements have another state and
        ``("unknown", reason, ...)`` when they cannot be matched one to one.
        The third value is the pressed row's switch state in this read."""
        if view.screen.package != w.package:
            return "other", "", None
        now, dup = view.snapshot()
        same_keys = set(now) == set(w.snap)
        common = set(now) & set(w.snap)
        after = (
            None
            if w.focus is None or w.focus in view.duplicated()
            else now.get(w.focus)
        )
        # The pressed screen is the one with the same id, or one that still
        # holds some of its checkable elements (a screen that gained or lost
        # one has another id); a read with none of them proves nothing.
        if view.screen.screen_id != w.screen_id and not common:
            return "other", "", after
        if any(now[k] != w.snap[k] for k in common):
            return "changed", "", after
        if dup:
            return "unknown", "the row has a look-alike", after
        if not same_keys:
            if lenient:
                return "other", "", after
            reason = (
                "the row is missing on its screen"
                if w.focus not in now
                else "the checkable elements of the screen are not the same ones"
            )
            return "unknown", reason, after
        return "same", "", after

    def _apply(
        self, w: _Watch, view: _View, *, lenient: bool = False
    ) -> tuple[str, bool | None]:
        """Record a change or an unknown result of ``w`` that ``view`` shows;
        return the verdict and the pressed switch's state."""
        kind, reason, after = self._verdict(w, view, lenient=lenient)
        if kind == "changed":
            # "" only when the pressed row's key is unique in this read and its
            # own state was seen changed. When it is missing, the change is
            # another element's; when it is shared with a look-alike (or not
            # known), which element changed cannot be told.
            if w.focus is None or w.focus in view.duplicated():
                neighbour = SWITCH_CHANGE_CANNOT_BE_TOLD
            elif after is None or after == w.before:
                neighbour = ANOTHER_SWITCH_CHANGED
            else:
                neighbour = ""
            self._record(
                w,
                toggled=True,
                after=after,
                reason=neighbour,
                late=w.phase == "clear",
            )
        elif kind == "unknown":
            self._record(w, toggled="unknown", after=after, reason=reason)
        return kind, after

    # -- reads -------------------------------------------------------------------

    def gate_read(self, screen: Screen, prints: _Prints) -> None:
        """The read made right before something is sent, or the last one before
        the run ends: only differences are looked for."""
        if not self.active:
            return
        view = self.view_of(screen, prints)
        for w in self._watches:
            if w.phase != "final":
                self._apply(w, view)

    def observe(
        self,
        screen: Screen,
        prints: _Prints,
        now: float,
        *,
        kind: str | None,
        stayed: bool,
        sent: int,
        on_target: bool,
    ) -> None:
        """An observation the crawl made. ``kind`` is the action it follows
        (None for a read with nothing sent) and ``stayed`` whether that action
        left the screen id as it was."""
        if not self.active:
            return
        if kind in ("launch", "relaunch"):
            self.interrupt("the app was started again")
        if not on_target:
            return
        view = self.view_of(screen, prints)
        for w in self._watches:
            if w.phase == "final":
                continue
            if w.phase == "open" and w.to_screen_id is None and w.sent:
                w.to_screen_id = screen.screen_id
            verdict, after = self._apply(w, view, lenient=kind == "scroll")
            if verdict in ("changed", "unknown") or w.phase != "open":
                continue
            if sent - w.sent_at >= WATCH_ACTIONS:
                self._record(w, toggled="unknown", reason="no proof after 20 actions")
                continue
            comparable = kind in (None, "back") or (
                kind in ("tap", "scroll") and stayed
            )
            if verdict != "same" or not comparable:
                continue
            if w.first_equal is None:
                w.first_equal = now
            elif now - w.first_equal >= AGREE_SECONDS:
                self._record(w, toggled=False, after=after)

    # -- ends --------------------------------------------------------------------

    def interrupt(self, reason: str) -> None:
        """Something happened that makes a watch that has no proof yet
        unanswerable (a restart, a reconnect): its result is "unknown"."""
        for w in self._watches:
            if w.phase == "open":
                self._record(w, toggled="unknown", reason=reason)

    def finish(self, reason: str) -> None:
        """The run ends: a watch without proof is "unknown"."""
        self.interrupt(reason)
