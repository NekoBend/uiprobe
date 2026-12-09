"""The crawl engine: decides the next action from observations."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from uiprobe.crawl.actions import (
    _ANCESTOR,
    _OFF,
    _SECONDS_PER_MINUTE,
    _TOO_LARGE,
    BACK_LIMIT,
    CHANGED_BEFORE_PRESS,
    DUMP_FAILED_REPEATEDLY,
    EXHAUSTED,
    KEYBOARD_STUCK,
    LABEL_CHANGES,
    MAX_ACTIONS,
    MAX_DUMP_FAILURES,
    MAX_DURATION,
    MAX_RECOVERIES,
    MAX_REFUSALS,
    MAX_RELAUNCHES,
    MAX_REPLAY_FAILURES,
    MAX_VOLATILE,
    RELAUNCH_LIMIT,
    TAP_NOT_SENT,
    UNREADABLE_NEXT_SCREEN,
    Action,
    Back,
    Launch,
    Limits,
    Observation,
    Records,
    Relaunch,
    Reread,
    RowPartResult,
    Scroll,
    SkippedElement,
    Stop,
    StopReason,
    Tap,
    Transition,
    _check_clock,
)
from uiprobe.crawl.prints import _ids_unique, _Prints
from uiprobe.crawl.rowpart import Anchor, _RowParts

# Detail at runtime too, so that typing.get_type_hints(SkippedElement) works.
from uiprobe.guards import (
    _TWO_TARGET_DIVIDER,
    _WORD_REASONS,
    MAX_ELEMENTS,
    PERMISSION_PACKAGES,
    Detail,
    changed_by_wheel,
    check_also_target,
    container_key,
    is_dialog,
    judge,
    lists_key,
    scroll_container,
    scroll_target,
    scrolled_container_on,
)
from uiprobe.model import Screen  # noqa: TC001

if TYPE_CHECKING:
    from uiprobe.guards import Decision, Judgement, Policy
    from uiprobe.model import Element


@dataclass(slots=True)
class _Pending:
    """An action that was handed out and whose result has not been seen."""

    action_id: int
    kind: str
    from_screen_id: str | None
    fingerprint: str | None = None
    point: tuple[int, int] | None = None
    keyboard: bool = False
    navigation: bool = False
    recorded: bool = False
    replay: bool = False
    element_id: str | None = None
    bounds: tuple[int, ...] | None = None
    # The package and activity (None when not read) of the screen a tap was
    # approved on.
    place: tuple[str, str | None] | None = None
    # Every clickable element whose bounds held the tap's point on the screen
    # it was approved on (each one that may have received it, front and
    # behind): its fingerprint, its label key and its bounds.
    receivers: tuple[_Mark, ...] = ()
    amount: int | None = None
    # The screen read right before a scroll was sent, to see what it changed.
    scroll_pre: Screen | None = None
    scroll_key: str | None = None
    scroll_container: str | None = None
    # What the scroll did beyond scrolling, once seen (see `scroll_effect`).
    effect: str | None = None
    effect_seen: bool = False
    # A relaunch decided after 3 clean failed dumps in a row
    # (Policy.on_unreadable_screen).
    unreadable: bool = False


@dataclass(frozen=True, slots=True)
class _Plan:
    """The tap handed out last and what the element looked like."""

    tap: Tap
    element: Element
    below: tuple[Element, ...]
    shape: tuple[object, ...]
    labels: tuple[tuple[str, str, str], ...]
    # The phrase of `Policy.except_phrases` that let the element through.
    except_phrase: str = ""
    # A tap that presses an element again to get back down (see `_Replay`).
    replay: bool = False
    # The badge-free (screen id, fingerprint) of the element, None with
    # `Policy.replay_path` off or on a screen that is not judged.
    bare: tuple[str, str] | None = None
    # Which marks this proposal added (a deadline cancel removes only those).
    new_full: bool = True
    new_bare: bool = False
    # The anchor of a switch row pressed at its text part (see
    # `uiprobe.crawl.rowpart`), None for every other row.
    row_anchor: Anchor | None = None


@dataclass(frozen=True, slots=True)
class _ScrollPlan:
    """The scroll handed out last: its container, its key (see
    `uiprobe.guards.container_key`), the whole screen as it was (every element's
    id, class, package, texts, flags and bounds) and, once it was re-checked,
    the screen read right before it was sent."""

    scroll: Scroll
    container: str
    key: str
    content: tuple[tuple[object, ...], ...]
    activity: str | None
    pre: Screen | None = None
    # The family of the screen id it was planned on (see `_canon`), and the
    # name of the screen by its lists (see `uiprobe.guards.lists_key`).
    family: str = ""
    lists: str = ""
    # The package and activity (see `_activity_key`).
    activity_key: str = ""


@dataclass(frozen=True, slots=True)
class _Way:
    """A tap that led to a target screen one level deeper, as it was pressed.

    ``parent`` is the screen it was pressed on, ``from_root`` says that this was
    the root (path length 1). The element is remembered by its fingerprint, id,
    bounds and press point.
    """

    parent: str
    fingerprint: str
    element_id: str
    bounds: tuple[int, ...]
    point: tuple[int, int]
    from_root: bool


@dataclass(frozen=True, slots=True)
class _Replay:
    """A route back down to a goal screen after a relaunch.

    ``steps`` are the taps from the root, each a `_Way`; the first one was
    pressed on the root, which may have another id now. ``done`` counts the
    taps that landed where the route says. After step i the screen is the
    ``parent`` of step i + 1, after the last one the goal.
    """

    goal: str
    steps: tuple[_Way, ...]
    done: int = 0

    def expected_after(self, index: int) -> str:
        """The screen id that the tap of step ``index`` must land on."""
        if index + 1 == len(self.steps):
            return self.goal
        return self.steps[index + 1].parent


@dataclass(frozen=True, slots=True)
class _State:
    """Every field of `CrawlEngine` that a decision can change, copied.

    `CrawlEngine.withdraw` puts all of them back; a test checks that no
    field of the engine is missing here.
    """

    started: bool
    stop: Stop | None
    sent: int
    backs: int
    relaunches: int
    failures: int
    start_id: str | None
    root: str | None
    depths: dict[str, int]
    tried: set[tuple[str, str]]
    skipped: dict[tuple[str, str, tuple[str, ...]], SkippedElement]
    transitions: list[Transition]
    seen: set[str]
    pending: _Pending | None
    planned: _Plan | None
    approved: Tap | None
    volatile: set[tuple[str, tuple[object, ...]]]
    expired: bool
    keyboard_back: bool
    path: list[str]
    refused: int
    landed: set[str]
    relaunch_due: bool
    deferred: str | None
    volatile_count: dict[str, int]
    label_run: int
    bare_tried: set[tuple[str, str]]
    route: dict[str, _Way]
    untried: dict[str, int]
    prior: list[str]
    goal: str | None
    replay: _Replay | None
    replay_fails: dict[str, int]
    replay_dropped: set[str]
    replay_tap: Tap | None
    replay_ids: set[int]
    approved_bounds: tuple[int, ...] | None
    approved_place: tuple[str, str | None] | None
    approved_receivers: tuple[_Mark, ...]
    scrolls: dict[str, int]
    family_scrolls: dict[str, int]
    lists_scrolls: dict[str, int]
    activity_scrolls: dict[str, int]
    scrolled_end: set[str]
    family: dict[str, str]
    seen_prints: dict[str, set[str]]
    scroll_plan: _ScrollPlan | None
    scroll_approved: _ScrollPlan | None
    after_scroll: str | None
    scroll_blocked: set[str]
    scroll_incidents: int
    clean_failures: int
    streak: tuple[int, str, str | None] | None
    failed_after: _Pending | None
    unreadable_next: set[str]
    unreadable_areas: set[tuple[str, str | None, tuple[int, ...]]]
    unreadable_labels: set[tuple[object, ...]]
    unreadable_lists: set[tuple[object, ...]]
    recoveries: int
    recovery_capped: bool


# A mark of an element that may have received a tap that led to a screen that
# could not be read: its fingerprint, its label key and its bounds.
_Mark = tuple[str, tuple[object, ...], tuple[int, ...]]


def _holds(element: Element, point: tuple[int, int]) -> bool:
    """Whether the element's bounds hold `point` (edges included)."""
    b = element.bounds
    x, y = point
    return b.left <= x <= b.right and b.top <= y <= b.bottom


def _label_key(prints: _Prints, element: Element) -> tuple[object, ...]:
    """An element as its class, resource id and labels (its own and its
    descendants' text, description and hint): what stays when a wrapper is
    added above it or it moves, unlike its fingerprint and bounds."""
    return (element.class_name, element.resource_id, prints.labels(element))


def _receivers_at(screen: Screen, point: tuple[int, int]) -> tuple[_Mark, ...]:
    """Every clickable element whose bounds hold `point`, front and behind:
    each one may be the one that receives a tap there."""
    prints = _Prints(screen)
    return tuple(
        (prints.of(e), _label_key(prints, e), tuple(e.bounds.to_list()))
        for e in screen.elements
        if "clickable" in e.flags and _holds(e, point)
    )


def _list_identity(screen: Screen, container: str) -> tuple[object, ...] | None:
    """A scrolled list as itself, not by its place in the tree, its screen id
    or its activity: the container's class and resource id and the labels of
    its first visible row (its first direct child that overlaps it), so a
    wrapper added around it or a row added below the first keeps it the same;
    None when the container is gone."""
    box = next((e for e in screen.elements if e.id == container), None)
    if box is None:
        return None
    prints = _Prints(screen)
    b = box.bounds
    rows = [
        prints.labels(e)
        for e in screen.elements
        if e.parent == container
        and e.bounds.left < b.right
        and e.bounds.right > b.left
        and e.bounds.top < b.bottom
        and e.bounds.bottom > b.top
    ][:1]
    return (box.class_name, box.resource_id, tuple(rows))


class _BadgeFree:
    """A judged screen as it is without badges (``Policy.replay_path``).

    A badge is an element whose resource id contains ``badge`` (any case);
    the elements below one go with it. ``screen_id`` is the id of the screen
    without them, and `key_of` the (screen id, fingerprint) of an element
    computed without them, so a row that shows a badge inside it and the same
    row without one have the same key. Built only for a screen that is judged,
    and the elements are walked once.
    """

    def __init__(self, screen: Screen, prints: _Prints) -> None:
        badges = {e.id for e in screen.elements if "badge" in e.resource_id.lower()}
        self._kept: set[str] | None = None
        self._prints = prints
        self.screen_id = screen.screen_id
        if not badges:
            return
        children: dict[str | None, list[str]] = {}
        for element in screen.elements:
            children.setdefault(element.parent, []).append(element.id)
        stack = list(badges)
        while stack:
            for child in children.get(stack.pop(), ()):
                if child not in badges:
                    badges.add(child)
                    stack.append(child)
        kept = tuple(e for e in screen.elements if e.id not in badges)
        bare = replace(screen, elements=kept)
        self._kept = {e.id for e in kept}
        self._prints = _Prints(bare)
        self.screen_id = bare.screen_id

    def key_of(self, element: Element, fingerprint: str) -> tuple[str, str] | None:
        """The key of ``element`` (whose own fingerprint is ``fingerprint``), or
        None when the element is a badge or lies below one."""
        if self._kept is None:
            return (self.screen_id, fingerprint)
        if element.id not in self._kept:
            return None
        return (self.screen_id, self._prints.of(element))


def _checked(package: str, policy: Policy) -> Policy:
    """The target itself cannot be listed (the other static rules of
    ``Policy.also_target`` were checked when the policy was built)."""
    if policy.also_target:
        check_also_target(package, policy.also_target)
    return policy


class CrawlEngine:
    """Decides the next action of a pressing crawl from observations.

    Call `start` once, then `next` with each observation. A `Tap` must be
    passed to `recheck` (with a fresh observation) before it is sent; when
    `recheck` returns False the tap is not sent, and `next` is called with the
    fresh observation instead. When it returns True, send the tap and report
    it with `tap_sent`. After a `Stop`, `next` returns the same stop.

    Raises (on construction):
        TypeError: `package` is not a string, or `started_at` is not a number.
        ValueError: `package` is empty, or `started_at` is below 0, not
            finite, or not below 2**40, or ``policy.also_target`` lists
            `package` itself (`AlsoTargetError`).
    """

    def __init__(  # noqa: PLR0915 - one field per piece of state
        self,
        package: str,
        policy: Policy,
        limits: Limits,
        *,
        started_at: float,
    ) -> None:
        if not isinstance(package, str):
            msg = "package must be a string"
            raise TypeError(msg)
        if not package:
            msg = "package must not be empty"
            raise ValueError(msg)
        _check_clock("started_at", started_at)
        self._package = package
        self._policy = _checked(package, policy)
        # Packages that count as the target besides `package` (never launched).
        # A permission package never does: its screens stay off target (a
        # relaunch, as without the list), so nothing is sent to them either.
        self._also = frozenset(policy.also_target) - PERMISSION_PACKAGES
        self._limits = limits
        self._started_at = started_at
        self._started = False
        self._stop: Stop | None = None
        self._sent = 0
        self._backs = 0
        self._relaunches = 0
        self._failures = 0
        self._start_id: str | None = None
        self._root: str | None = None
        self._depths: dict[str, int] = {}
        self._tried: set[tuple[str, str]] = set()
        self._skipped: dict[tuple[str, str, tuple[str, ...]], SkippedElement] = {}
        self._transitions: list[Transition] = []
        self._seen: set[str] = set()
        self._pending: _Pending | None = None
        self._planned: _Plan | None = None
        self._approved: Tap | None = None
        self._volatile: set[tuple[str, tuple[object, ...]]] = set()
        self._expired = False
        self._keyboard_back = False
        self._path: list[str] = []
        self._refused = 0
        self._landed: set[str] = set()
        self._relaunch_due = False
        self._deferred: str | None = None
        self._volatile_count: dict[str, int] = {}
        self._label_run = 0
        # Path replay and the badge-free tried marks (`Policy.replay_path`).
        self._bare_tried: set[tuple[str, str]] = set()
        self._route: dict[str, _Way] = {}
        self._untried: dict[str, int] = {}
        self._prior: list[str] = []
        self._goal: str | None = None
        self._replay: _Replay | None = None
        self._replay_fails: dict[str, int] = {}
        self._replay_dropped: set[str] = set()
        self._replay_tap: Tap | None = None
        self._replay_ids: set[int] = set()
        self._approved_bounds: tuple[int, ...] | None = None
        self._approved_place: tuple[str, str | None] | None = None
        self._approved_receivers: tuple[_Mark, ...] = ()
        self._init_scrolling()
        # The watches, results and stop of the row-part presses. Not part of
        # `_State`: `withdraw` never takes a result or the stop back.
        self._rowparts = _RowParts(
            active=policy.press_row_part_of_switch_rows
            and policy.skip_toggles
            and policy.skip_two_target_rows
            and policy.check_tap_window
        )
        # The action `next` returned last, with the state from before that
        # call, while it can still be withdrawn.
        self._returned: tuple[Action, _State] | None = None

    def _init_scrolling(self) -> None:
        """The state of scrolling (`Policy.scroll_lists`): all empty, and unused
        with the switch off. The keys are "families" of screen ids: a screen
        whose id changed after a scroll belongs to the family of the screen it
        was scrolled from, so its tried marks, fingerprints and scroll count
        are the same screen's."""
        # Scrolls sent per container key and per family of screen ids: the cap
        # holds for both, so swapping which list is the largest on a screen
        # (another container key) does not give the screen a new count.
        self._scrolls: dict[str, int] = {}
        self._family_scrolls: dict[str, int] = {}
        self._lists_scrolls: dict[str, int] = {}
        self._activity_scrolls: dict[str, int] = {}
        self._scrolled_end: set[str] = set()
        self._family: dict[str, str] = {}
        self._seen_prints: dict[str, set[str]] = {}
        self._scroll_plan: _ScrollPlan | None = None
        self._scroll_approved: _ScrollPlan | None = None
        self._after_scroll: str | None = None
        # Screens (families) where a scroll changed something or navigated, and
        # how many such scrolls there were in the run.
        self._scroll_blocked: set[str] = set()
        self._scroll_incidents = 0
        self._init_unreadable()

    # -- what the driver can read ------------------------------------------------

    @property
    def records(self) -> Records:
        """The transitions, skipped elements and counts so far."""
        return Records(
            transitions=tuple(self._transitions),
            skipped=tuple(self._skipped.values()),
            screens_seen=len(self._seen),
            actions_sent=self._sent,
        )

    @property
    def actions_sent(self) -> int:
        """The number of actions counted against the action limit."""
        return self._sent

    @property
    def depth(self) -> int:
        """How many screens deep the crawl is now (the length of its path)."""
        return len(self._path)

    @property
    def start_screen_id(self) -> str | None:
        """The id of the start screen, None until a target screen was seen."""
        return self._start_id

    @property
    def recovery_cap_reached(self) -> bool:
        """Whether the run stopped with ``dump_failed_repeatedly`` because
        ``Policy.on_unreadable_screen`` had restarted the app `MAX_RECOVERIES`
        times already."""
        return self._recovery_capped

    @property
    def stopped(self) -> Stop | None:
        """The stop that ended the crawl, or None while it goes on."""
        return self._stop

    @property
    def row_part_results(self) -> tuple[RowPartResult, ...]:
        """What the presses on the text part of switch rows did to their
        switches or to another checkable element on the same screen, in the
        order the results were found. Only ever added to; always
        empty unless ``Policy.press_row_part_of_switch_rows`` is on (with
        ``skip_toggles``, ``skip_two_target_rows`` and the tap window check; a
        row on a screen whose rotation is not 0 stays refused)."""
        return tuple(self._rowparts.results)

    @property
    def row_parts_stopped(self) -> str:
        """Why no more row parts are pressed in this run (a switch changed, or
        a result is unknown), or ``""`` while they may be."""
        return self._rowparts.stop_reason

    def note_action_id(self, action_id: int) -> None:
        """Tell the engine the caller's own id of the action it is about to send
        (the engine's results name it instead of its own count). Call it before
        `recheck`."""
        self._rowparts.writer_id = action_id

    def release_row_part(self, action_id: int) -> None:
        """The action ``action_id`` was closed as not sent: a row-part watch
        opened for it is dropped, with no result."""
        self._rowparts.release(action_id)

    def interrupt_row_parts(self, reason: str) -> None:
        """Something happened to the device or the run that leaves a row-part
        watch without proof unanswerable (the device was proven again): its
        result is ``"unknown"``. Call it as soon as it is known, before the
        next read is given to the engine."""
        self._rowparts.interrupt(reason)

    def read_before_end(self, observation: Observation) -> None:
        """Give a read that was made but will not be decided on (the run ends
        right after it) to the row-part watches: a change in it is recorded."""
        self._read_rows(observation)

    def is_row_part(self, tap: Tap) -> bool:
        """Whether ``tap`` (the one `next` returned last, before `recheck`) is a
        press on the text part of a switch row."""
        planned = self._planned
        return (
            planned is not None
            and planned.tap is tap
            and planned.row_anchor is not None
        )

    def finish_row_parts(self, reason: str) -> None:
        """The run ends (``reason`` says how): a row-part watch with no proof yet
        gets the result ``"unknown"``. Call it when the run ends, for every way
        it can end."""
        self._rowparts.finish(reason)

    def depth_of(self, screen_id: str) -> int | None:
        """The smallest known depth of a screen, None when it is unknown."""
        return self._depths.get(screen_id)

    # -- the steps ----------------------------------------------------------------

    def start(self) -> Launch:
        """Return the first action, a `Launch` (it counts as one action).

        Raises:
            RuntimeError: The engine was started before.
        """
        if self._started:
            msg = "the engine was started already"
            raise RuntimeError(msg)
        self._started = True
        self._sent = 1
        self._pending = _Pending(1, "launch", None)
        return Launch()

    def next(self, observation: Observation) -> Action:
        """Return the next action for what was just seen.

        The engine's whole state from before this call is kept with a
        returned `Tap`, `Back` or `Relaunch`, so that `withdraw` can undo the
        call when the action was not sent.

        Raises:
            RuntimeError: `start` was not called.
        """
        if not self._started:
            msg = "call start() before next()"
            raise RuntimeError(msg)
        if self._stop is not None:
            return self._stop
        before = self._snapshot()
        action = self._decide(observation)
        withdrawable = isinstance(action, Tap | Scroll | Back | Relaunch)
        self._returned = (action, before) if withdrawable else None
        return action

    def withdraw(self, action: Action) -> None:
        """Undo the `next` call that returned `action`, which was not sent.

        Call it when the driver did not send `action` for a reason that
        says nothing about the screen (the device had to be proven again),
        passing the very instance `next` returned, before any other call of
        `next`. The engine goes back to its whole state from before that
        `next` call: nothing is counted, recorded, marked tried or skipped
        for it, and `next` with the same observation returns an equal
        action. A tap reported with `tap_sent` was sent and cannot be
        withdrawn.

        Raises:
            ValueError: `action` is not the action `next` returned last, or it
                was reported as sent, or `next` was called since.
        """
        returned = self._returned
        if returned is None or returned[0] is not action:
            msg = "action is not the unsent action that next() returned last"
            raise ValueError(msg)
        # The device had to be proven again: a watch without proof cannot be
        # answered. (The results and the stop are not part of the snapshot.)
        self._rowparts.interrupt("the device was proven again")
        pending = self._pending
        recovery = (
            isinstance(action, Relaunch) and pending is not None and pending.unreadable
        )
        # The marks of rows that led to a screen that could not be read, and
        # their skip records, outlive a withdrawal: they say something about
        # the app, not about the connection.
        marks = set(self._unreadable_next)
        areas = set(self._unreadable_areas)
        labels = set(self._unreadable_labels)
        lists = set(self._unreadable_lists)
        blocked = set(self._scroll_blocked)
        marked = {
            key: item
            for key, item in self._skipped.items()
            if key[2] == (UNREADABLE_NEXT_SCREEN,)
        }
        self._restore(returned[1])
        self._returned = None
        self._unreadable_next |= marks
        self._unreadable_areas |= areas
        self._unreadable_labels |= labels
        self._unreadable_lists |= lists
        if recovery:
            # A scroll that led to the screen stays blocked.
            self._scroll_blocked |= blocked
        for key, item in marked.items():
            self._skipped.setdefault(key, item)
        if recovery:
            # The streak was read before the device had to be proven again:
            # it is not counted again (the next failed read stops the run).
            self._clean_failures = 0
            self._streak = None

    def _snapshot(self) -> _State:
        """Every field a decision can change, each container copied."""
        return _State(
            started=self._started,
            stop=self._stop,
            sent=self._sent,
            backs=self._backs,
            relaunches=self._relaunches,
            failures=self._failures,
            start_id=self._start_id,
            root=self._root,
            depths=dict(self._depths),
            tried=set(self._tried),
            skipped=dict(self._skipped),
            transitions=list(self._transitions),
            seen=set(self._seen),
            pending=None if self._pending is None else replace(self._pending),
            planned=self._planned,
            approved=self._approved,
            volatile=set(self._volatile),
            expired=self._expired,
            keyboard_back=self._keyboard_back,
            path=list(self._path),
            refused=self._refused,
            landed=set(self._landed),
            relaunch_due=self._relaunch_due,
            deferred=self._deferred,
            volatile_count=dict(self._volatile_count),
            label_run=self._label_run,
            bare_tried=set(self._bare_tried),
            route=dict(self._route),
            untried=dict(self._untried),
            prior=list(self._prior),
            goal=self._goal,
            replay=self._replay,
            replay_fails=dict(self._replay_fails),
            replay_dropped=set(self._replay_dropped),
            replay_tap=self._replay_tap,
            replay_ids=set(self._replay_ids),
            approved_bounds=self._approved_bounds,
            approved_place=self._approved_place,
            approved_receivers=self._approved_receivers,
            scrolls=dict(self._scrolls),
            family_scrolls=dict(self._family_scrolls),
            lists_scrolls=dict(self._lists_scrolls),
            activity_scrolls=dict(self._activity_scrolls),
            scrolled_end=set(self._scrolled_end),
            family=dict(self._family),
            seen_prints={k: set(v) for k, v in self._seen_prints.items()},
            scroll_plan=self._scroll_plan,
            scroll_approved=self._scroll_approved,
            after_scroll=self._after_scroll,
            scroll_blocked=set(self._scroll_blocked),
            scroll_incidents=self._scroll_incidents,
            clean_failures=self._clean_failures,
            streak=self._streak,
            failed_after=None
            if self._failed_after is None
            else replace(self._failed_after),
            unreadable_next=set(self._unreadable_next),
            unreadable_areas=set(self._unreadable_areas),
            unreadable_labels=set(self._unreadable_labels),
            unreadable_lists=set(self._unreadable_lists),
            recoveries=self._recoveries,
            recovery_capped=self._recovery_capped,
        )

    def _restore(self, state: _State) -> None:  # noqa: PLR0915 - one line per field
        self._started = state.started
        self._stop = state.stop
        self._sent = state.sent
        self._backs = state.backs
        self._relaunches = state.relaunches
        self._failures = state.failures
        self._start_id = state.start_id
        self._root = state.root
        self._depths = dict(state.depths)
        self._tried = set(state.tried)
        self._skipped = dict(state.skipped)
        self._transitions = list(state.transitions)
        self._seen = set(state.seen)
        self._pending = None if state.pending is None else replace(state.pending)
        self._planned = state.planned
        self._approved = state.approved
        self._volatile = set(state.volatile)
        self._expired = state.expired
        self._keyboard_back = state.keyboard_back
        self._path = list(state.path)
        self._refused = state.refused
        self._landed = set(state.landed)
        self._relaunch_due = state.relaunch_due
        self._deferred = state.deferred
        self._volatile_count = dict(state.volatile_count)
        self._label_run = state.label_run
        self._bare_tried = set(state.bare_tried)
        self._route = dict(state.route)
        self._untried = dict(state.untried)
        self._prior = list(state.prior)
        self._goal = state.goal
        self._replay = state.replay
        self._replay_fails = dict(state.replay_fails)
        self._replay_dropped = set(state.replay_dropped)
        self._replay_tap = state.replay_tap
        self._replay_ids = set(state.replay_ids)
        self._approved_bounds = state.approved_bounds
        self._approved_place = state.approved_place
        self._approved_receivers = state.approved_receivers
        self._scrolls = dict(state.scrolls)
        self._family_scrolls = dict(state.family_scrolls)
        self._lists_scrolls = dict(state.lists_scrolls)
        self._activity_scrolls = dict(state.activity_scrolls)
        self._scrolled_end = set(state.scrolled_end)
        self._family = dict(state.family)
        self._seen_prints = {k: set(v) for k, v in state.seen_prints.items()}
        self._scroll_plan = state.scroll_plan
        self._scroll_approved = state.scroll_approved
        self._after_scroll = state.after_scroll
        self._scroll_blocked = set(state.scroll_blocked)
        self._scroll_incidents = state.scroll_incidents
        self._clean_failures = state.clean_failures
        self._streak = state.streak
        self._failed_after = (
            None if state.failed_after is None else replace(state.failed_after)
        )
        self._unreadable_next = set(state.unreadable_next)
        self._unreadable_areas = set(state.unreadable_areas)
        self._unreadable_labels = set(state.unreadable_labels)
        self._unreadable_lists = set(state.unreadable_lists)
        self._recoveries = state.recoveries
        self._recovery_capped = state.recovery_capped

    def _decide(self, observation: Observation) -> Action:
        """The body of `next`, after its checks."""
        self._drop_unsent_tap()
        self._after_scroll = None  # set again below when a scroll just ended
        was_keyboard_back = self._keyboard_back
        screen = observation.screen
        if screen is not None and not _ids_unique(screen):
            # An invalid hierarchy (judge refuses it) counts as a failed dump.
            screen = None
        if screen is None:
            self._note_failed_dump(observation)
        else:
            self._failures = 0
            self._clean_failures = 0
            self._streak = None
            self._failed_after = None
            self._keyboard_back = False
        sid = None if screen is None else screen.screen_id
        on_target = screen is not None and self._is_target(screen, observation)
        self._watch_rows(screen, observation, on_target=on_target)
        if sid is not None:
            self._note_screen(
                sid,
                on_target=on_target,
                keyboard=observation.keyboard_shown is True,
                effect=self._resolve_effect(
                    screen,
                    on_target=on_target,
                    foreground_unknown=observation.foreground is None,
                ),
            )
        limit = self._limit_reached(observation.now)
        if limit is not None:
            return self._finish(limit)
        if screen is None or sid is None:
            return self._after_failed_dump()
        if not on_target:
            return self._off_target(sid)
        return self._on_target(screen, sid, observation, was_keyboard_back)

    def recheck(self, tap: Tap | Scroll, observation: Observation) -> bool:
        """Say whether `tap` (or a `Scroll`) may be sent, judging the fresh
        observation.

        For a `Scroll`, see `_recheck_scroll`: the fresh screen must be the
        target with the same screen id and no keyboard, before the deadline,
        `uiprobe.guards.scroll_target` must give exactly the planned container
        and point on it, and everything in the container and at the point must
        be as it was when the scroll was planned, text included.

        Call it right after `next` returned the tap, with a screen read just
        before pressing, passing the very `Tap` instance `next` returned (an
        equal tap from elsewhere is refused). True: send the tap, then call
        `tap_sent`; nothing is counted or reset until then. False: do not send
        it, nothing is counted, and the next step comes from `next`. There are
        two kinds
        of refusal. At or past the deadline the reserved tap is cancelled: it is
        not recorded as skipped and not marked tried, and `next` stops with
        ``max_duration``. Any other refusal records the element as skipped
        (``changed_before_press``) and marks it tried; when the structure of the
        element is unchanged and only labels changed, it is also marked volatile
        (see the module docstring).

        Raises:
            ValueError: `tap` is not the instance `next` returned last.
        """
        if isinstance(tap, Scroll):
            self._read_rows(observation)
            return self._recheck_scroll(tap, observation)
        planned = self._planned
        if planned is None or planned.tap is not tap:
            msg = "tap is not the tap that next() returned last"
            raise ValueError(msg)
        self._planned = None
        self._read_rows(observation)
        if self._past_deadline(observation.now):
            # Time is up: the reserved tap is cancelled, not refused, and the
            # next call of next() stops the crawl.
            self._expired = True
            # Only the marks this proposal added go; marks that were there
            # before it (a replay tap was tried earlier) stay.
            self._unmark_tried(tap.screen_id, tap.fingerprint, planned)
            return False
        fresh = observation.screen
        if fresh is not None and (
            self._reaches_unreadable(fresh, tap.point)
            or self._in_unreadable_area(fresh, tap.point)
        ):
            # On the fresh read the tap would reach the element a tap that
            # led to a screen that could not be read reached (a re-render may
            # have moved it under another, renamed element): not sent.
            self._mark_tried(tap.screen_id, tap.fingerprint, planned.bare)
            self._add_skip(tap.screen_id, tap.fingerprint, (UNREADABLE_NEXT_SCREEN,))
            if planned.replay:
                self._abandon_replay()
            return False
        if self._press_allowed(planned, observation) and self._arm_row_part(
            planned, observation
        ):
            self._approved = tap
            self._approved_bounds = tuple(planned.element.bounds.to_list())
            fresh = observation.screen
            self._approved_place = (
                None if fresh is None else (fresh.package, fresh.activity)
            )
            self._approved_receivers = (
                () if fresh is None else _receivers_at(fresh, tap.point)
            )
            return True
        self._mark_tried(tap.screen_id, tap.fingerprint, planned.bare)
        self._add_skip(tap.screen_id, tap.fingerprint, (CHANGED_BEFORE_PRESS,))
        if planned.replay:
            self._abandon_replay()
        if self._only_labels_changed(planned, observation):
            # A label-only refusal has its own bound (MAX_VOLATILE per screen
            # id) and does not count toward MAX_REFUSALS.
            self._label_run += 1
            key = (tap.screen_id, planned.shape)
            if key not in self._volatile:
                self._volatile.add(key)
                self._volatile_count[tap.screen_id] = (
                    self._volatile_count.get(tap.screen_id, 0) + 1
                )
                self._add_skip(tap.screen_id, tap.fingerprint, (LABEL_CHANGES,))
        else:
            self._refused += 1
        return False

    def tap_sent(self, tap: Tap) -> None:
        """Note that `tap` was really sent to the device.

        Call it once, right after sending a tap that `recheck` allowed and
        before the next observation, passing the very `Tap` instance `next`
        returned (an equal tap from elsewhere is refused). Only this counts the
        tap as an action, records its transition (settled by the next
        observation), lets it move the path, and ends the runs of relaunches,
        refused re-checks and label-only refusals and the watch for BACKs that
        go round in circles. A tap that was dropped, refused or failed to send
        must not be reported here; `next` releases it.

        Raises:
            ValueError: `tap` is not the instance `recheck` allowed last, or it
                was reported already, or `next` was called since.
        """
        if self._approved is None or self._approved is not tap:
            msg = "tap is not the tap that recheck() allowed last"
            raise ValueError(msg)
        self._approved = None
        self._returned = None  # sent: it can no longer be withdrawn
        self._sent += 1
        self._rowparts.sent(self._sent)
        replay = tap is self._replay_tap
        if replay:
            self._replay_ids.add(self._sent)
        self._pending = _Pending(
            self._sent,
            "tap",
            tap.screen_id,
            tap.fingerprint,
            tap.point,
            replay=replay,
            element_id=tap.element_id,
            bounds=self._approved_bounds,
            place=self._approved_place,
            receivers=self._approved_receivers,
        )
        self._approved_bounds = None
        self._approved_place = None
        self._approved_receivers = ()
        self._relaunches = 0
        self._refused = 0
        self._label_run = 0
        self._landed.clear()

    def scroll_sent(self, scroll: Scroll) -> None:
        """Note that `scroll` was really sent to the device.

        The same rules as `tap_sent`, for the very `Scroll` instance `recheck`
        allowed last: only this counts the scroll as an action and records its
        transition (settled by the next observation), and ends the runs of
        relaunches and refused re-checks. A scroll that was dropped, refused or
        failed to send must not be reported here; `next` releases it.

        Raises:
            ValueError: `scroll` is not the instance `recheck` allowed last, or
                it was reported already, or `next` was called since.
        """
        approved = self._scroll_approved
        if approved is None or approved.scroll is not scroll:
            msg = "scroll is not the scroll that recheck() allowed last"
            raise ValueError(msg)
        self._scroll_approved = None
        self._returned = None  # sent: it can no longer be withdrawn
        self._sent += 1
        self._scrolls[approved.key] = self._scrolls.get(approved.key, 0) + 1  # sent
        self._family_scrolls[approved.family] = (
            self._family_scrolls.get(approved.family, 0) + 1
        )
        self._lists_scrolls[approved.lists] = (
            self._lists_scrolls.get(approved.lists, 0) + 1
        )
        self._activity_scrolls[approved.activity_key] = (
            self._activity_scrolls.get(approved.activity_key, 0) + 1
        )
        self._pending = _Pending(
            self._sent,
            "scroll",
            scroll.screen_id,
            point=scroll.point,
            amount=scroll.amount,
            scroll_pre=approved.pre,
            scroll_key=approved.key,
            scroll_container=approved.container,
        )
        self._relaunches = 0
        self._refused = 0
        self._label_run = 0
        self._landed.clear()

    @property
    def replay_actions(self) -> frozenset[int]:
        """The action ids of the taps that were path replay taps."""
        return frozenset(self._replay_ids)

    def is_replay(self, tap: Tap) -> bool:
        """Say whether `tap` is a path replay tap: one that presses an element
        again to get back down after a relaunch. The driver records it so. True
        only for the very `Tap` instance that `next` returned last as one."""
        return tap is self._replay_tap

    def except_phrase_of(self, tap: Tap) -> str:
        """The phrase of ``Policy.except_phrases`` that let the element of `tap`
        through a deny word (the driver records it as ``except_phrase`` in the
        tap's start line), or ``""``. It answers for the very `Tap` instance
        `next` returned last, before `recheck`."""
        planned = self._planned
        return planned.except_phrase if planned and planned.tap is tap else ""

    # -- internals ----------------------------------------------------------------

    def _drop_unsent_tap(self) -> None:
        # A tap handed out by next() (rechecked or not) that was never reported
        # with tap_sent was not sent: it is not counted, has no transition and
        # leaves the path alone. It stays marked tried, so it is not picked
        # again forever, and it is recorded as skipped with TAP_NOT_SENT. It
        # counts toward MAX_REFUSALS, so a driver that never sends cannot keep
        # the crawl going without counted actions.
        unsent = self._approved
        if unsent is not None:
            self._rowparts.discard_unsent()
        if unsent is None and self._planned is not None:
            unsent = self._planned.tap
        self._planned = None
        self._approved = None
        self._approved_bounds = None
        self._approved_place = None
        self._approved_receivers = ()
        if unsent is not None and unsent is self._replay_tap:
            self._abandon_replay()
        self._replay_tap = None
        if unsent is not None:
            self._refused += 1
            self._add_skip(unsent.screen_id, unsent.fingerprint, (TAP_NOT_SENT,))
        # A scroll handed out (rechecked or not) and never reported as sent is
        # released the same way: not counted, no transition, no path change.
        # It was not counted in the screen's scroll count, and counts toward
        # MAX_REFUSALS, so a driver that never sends cannot keep the crawl going.
        if self._scroll_plan is not None or self._scroll_approved is not None:
            self._scroll_plan = None
            self._scroll_approved = None
            self._refused += 1

    def _is_target(self, screen: Screen, observation: Observation) -> bool:
        # The dump and the foreground both name the app: the target, or one of
        # the packages of `Policy.also_target`.
        return observation.foreground == screen.package and (
            screen.package == self._package or screen.package in self._also
        )

    def _past_deadline(self, now: float) -> bool:
        return now - self._started_at >= self._limits.minutes * _SECONDS_PER_MINUTE

    def _limit_reached(self, now: float) -> StopReason | None:
        if self._sent >= self._limits.actions:
            return MAX_ACTIONS
        if self._expired or self._past_deadline(now):
            return MAX_DURATION
        return None

    def _after_failed_dump(self) -> Action:
        if self._failures < MAX_DUMP_FAILURES:
            return Reread()
        if (
            self._policy.on_unreadable_screen == "stop"
            or self._clean_failures < MAX_DUMP_FAILURES
        ):
            # The default; or the 3 failed reads were not one clean streak (a
            # read was not clean, the pin's epoch or the app in front changed,
            # the app in front was unknown or not the app itself, a recovery
            # was withdrawn): nothing is sent.
            return self._finish(DUMP_FAILED_REPEATEDLY)
        if self._recoveries >= MAX_RECOVERIES:
            # The cap for the whole run: stop as without the setting.
            self._recovery_capped = True
            return self._finish(DUMP_FAILED_REPEATEDLY)
        return self._unreadable_action()

    def _finish(self, reason: StopReason) -> Stop:
        self._stop = Stop(reason)
        return self._stop

    def _note_failed_dump(self, observation: Observation) -> None:
        self._failures += 1
        self._count_clean(observation)
        pending = self._pending
        if pending is not None and not pending.recorded:
            self._record(pending, None, dump_failed=True)
            # The action whose result could not be read (a tap or a scroll that
            # led to that screen is not sent again; see `_unreadable_action`).
            self._failed_after = replace(pending)

    def _record(
        self,
        pending: _Pending,
        to: str | None,
        *,
        dump_failed: bool,
        effect: str | None = None,
    ) -> None:
        pending.recorded = True
        self._transitions.append(
            Transition(
                action_id=pending.action_id,
                kind=pending.kind,
                from_screen_id=pending.from_screen_id,
                to_screen_id=to,
                fingerprint=pending.fingerprint,
                point=pending.point,
                dump_failed=dump_failed,
                amount=pending.amount,
                scroll_effect=effect,
                from_unreadable=pending.unreadable,
            )
        )

    def scroll_effect(
        self, screen: Screen | None, foreground: str | None
    ) -> str | None:
        """What the scroll that was sent last did beyond scrolling, seen on
        ``screen`` (the first screen read after it) with ``foreground`` in
        front: ``navigation`` (another app, another activity or a dialog came
        up), ``changed`` (a state or text of something that is the same element
        on both screens changed, see `uiprobe.guards.changed_by_wheel`), or None.

        The driver asks it to write the transition's end line, before it calls
        `next`. The first answer is kept with the pending scroll and the
        incident (the screen blocked, the run's count) is taken at that moment,
        so it belongs to the state `next` snapshots and a `withdraw` of the next
        action cannot undo it; `next` with the same read then finds it taken."""
        # On target as for every other action: the dump and the foreground both
        # name the target app or a package of `Policy.also_target`.
        on_target = (
            screen is not None
            and foreground == screen.package
            and (screen.package == self._package or screen.package in self._also)
        )
        return self._resolve_effect(
            screen, on_target=on_target, foreground_unknown=foreground is None
        )

    def _resolve_effect(
        self, screen: Screen | None, *, on_target: bool, foreground_unknown: bool
    ) -> str | None:
        pending = self._pending
        pre = None if pending is None else pending.scroll_pre
        if pending is None or pending.kind != "scroll" or pre is None:
            return None
        if pending.effect_seen:
            return pending.effect
        if screen is None:
            return None
        if not on_target and self._unread_foreground_only(
            pre, screen, foreground_unknown=foreground_unknown
        ):
            # The foreground could not be read, and the screen is the one that
            # was scrolled: nothing says it was left. An incident (no more scrolls
            # on this screen) but no new page: the depth stays.
            effect = "changed"
        elif not on_target:
            effect = "navigation"
        elif (
            screen.package != pre.package
            or screen.activity != pre.activity
            or is_dialog(screen)
            or self._left_the_list(
                pre, screen, pending.scroll_key, pending.scroll_container
            )
        ):
            # Another package of the listed ones, another activity, or a dialog
            # (told by its top-level element being smaller than the display,
            # also when the screen id did not change), or a page of the same
            # activity that has taken the list's place.
            effect = "navigation"
        elif changed_by_wheel(
            pre, screen, pending.scroll_key, pending.scroll_container
        ):
            effect = "changed"
        else:
            effect = None
        pending.effect_seen = True
        pending.effect = effect
        if effect is not None:
            self._scroll_incident(pending.scroll_key)
        return effect

    @staticmethod
    def _unread_foreground_only(
        pre: Screen, screen: Screen, *, foreground_unknown: bool
    ) -> bool:
        """Whether the only thing off is an unreadable foreground: the dump is
        of the same package, activity and screen id as the one scrolled."""
        return (
            foreground_unknown
            and screen.package == pre.package
            and screen.activity == pre.activity
            and screen.screen_id == pre.screen_id
        )

    @staticmethod
    def _left_the_list(
        pre: Screen, screen: Screen, key: str | None, container: str | None
    ) -> bool:
        """Whether the screen read after a scroll is another page of the same
        activity: the scrolled container is gone, which is told by no scrollable
        element of it having the container key with bounds that overlap the
        container's (a page that reuses the list's key elsewhere is another page;
        a scroll does not move the container). Whatever the screen id: a page
        with the same classes and resource ids but no scrollable list has the same
        id. A page of the same activity that shows the same list in the same place
        is not told apart from the list."""
        planned = next((e for e in pre.elements if e.id == container), None)
        if key is None or planned is None:
            return False
        return scrolled_container_on(screen, key, planned) is None

    def _scroll_incident(self, key: str | None) -> None:
        """A scroll changed something or navigated: never scroll that container
        again, and after `Limits.scroll_incidents` of them, nothing more."""
        if key is not None:
            self._scroll_blocked.add(key)
        self._scroll_incidents += 1

    def _note_screen(  # noqa: PLR0912 - one branch per kind of action
        self,
        sid: str,
        *,
        on_target: bool,
        keyboard: bool,
        effect: str | None = None,
    ) -> None:
        navigated = effect == "navigation" and on_target
        deferred, self._deferred = self._deferred, None
        pending = self._pending
        if pending is not None and not pending.recorded:
            self._record(pending, sid, dump_failed=False, effect=effect)
        self._pending = None
        kind = None if pending is None else pending.kind
        pressed_on = None if pending is None else pending.from_screen_id
        if pending is not None and kind == "tap":
            # A tap that stays on the screen it was pressed on pushes nothing.
            if not on_target or sid != pressed_on:
                self._path.append(sid if on_target else _OFF)
                if on_target and pressed_on is not None:
                    self._note_way(sid, pressed_on, pending)
            if pending.replay:
                self._replay_landed(sid, on_target=on_target)
        elif pending is not None and kind == "back":
            # Only a navigation BACK leaves the screen on top of the path; an
            # off-target BACK leaves the path alone (see _settle_after_dialogs).
            if pending.navigation and len(self._path) > 1:
                self._path.pop()
        elif pending is not None and kind == "scroll":
            self._after_scroll = self._canon(pressed_on)
            # Like a tap that lands off target, or on another activity or a
            # dialog (a new screen on top, depth + 1); a scroll that stays on
            # the screen pushes nothing.
            # An unreadable foreground on the screen that was scrolled is an
            # incident but no new screen on the path.
            if (not on_target and effect != "changed") or navigated:
                self._path.append(sid if on_target else _OFF)
        elif kind in ("launch", "relaunch"):
            if self._path:
                self._prior = self._path
            self._path = []
            # A replay that a relaunch cuts short has failed once; the goal
            # stays until it is reached or dropped.
            self._abandon_replay()
        if not on_target:
            return
        self._backs = 0
        self._seen.add(sid)
        if pending is None and self._path:
            # Nothing was sent since the last observation (a refused recheck):
            # this is the same frame read again, so a changed screen replaces
            # the top of the path in place and is never an unpredicted landing.
            self._same_frame(sid, may_pop=True)
            return
        if (
            pending is not None
            and kind == "back"
            and self._after_back(sid, pending, deferred, keyboard=keyboard)
        ):
            return
        if pending is not None and kind == "scroll":
            self._place_scrolled(sid, pending.from_screen_id, navigated=navigated)
            return
        self._place(sid, tapped=kind == "tap")

    def _place_scrolled(
        self, sid: str, scrolled_on: str | None, *, navigated: bool
    ) -> None:
        """Place a target screen seen after a scroll. A scroll never deepens
        the path: the same id changes nothing, another id (the list gained or
        lost a row) replaces the top of the path in place, the depth stays, and
        the new id joins the family of the screen scrolled on. A dialog was
        pushed already (see `_note_screen`) and is placed like a tapped screen,
        and so is another activity.
        """
        if not self._path:
            self._place(sid, tapped=False)
        elif navigated:
            self._place(sid, tapped=True)
        else:
            if scrolled_on is not None and sid != scrolled_on:
                self._family[sid] = self._canon(scrolled_on)
            self._same_frame(sid, may_pop=False)

    def _after_back(
        self,
        sid: str,
        pending: _Pending,
        deferred: str | None,
        *,
        keyboard: bool,
    ) -> bool:
        """Settle a target screen seen after a BACK; True when it is done."""
        if pending.navigation:
            if keyboard and not (self._path and self._path[-1] == sid):
                # The landing shows the keyboard and is not the predicted
                # screen: the keyboard may have changed what is shown. Wait for
                # the screen after the keyboard BACK; that one is the landing.
                self._deferred = pending.from_screen_id
                return True
            self._note_landing(sid, pending.from_screen_id)
            return False
        if deferred is not None and pending.keyboard:
            self._note_landing(sid, deferred)
            self._place(sid, tapped=False)
            return True
        # An off-target BACK is not navigation either.
        if self._path and self._path[-1] != _OFF:
            self._same_frame(sid, may_pop=True)
            return True
        self._settle_after_dialogs(sid)
        return False

    def _same_frame(self, sid: str, *, may_pop: bool) -> None:
        """Take a target screen as the frame on top of the path, read again.

        With ``may_pop`` and the screen below the top having this id, the top
        was left: pop it. Otherwise the top is replaced in place (path length
        and root kept) and the smallest known depth is updated.
        """
        path = self._path
        if path[-1] == sid:
            pass
        elif may_pop and len(path) > 1 and path[-2] == sid:
            path.pop()
        else:
            path[-1] = sid
            if len(path) == 1:
                # The root replaced in place stays the root.
                self._root = sid
        depth = len(path)
        known = self._depths.get(sid)
        self._depths[sid] = depth if known is None else min(known, depth)

    def _settle_after_dialogs(self, sid: str) -> None:
        """Place a target screen that appeared after off-target BACKs.

        A tap that lands off target leaves a mark on the path, and an off-target
        BACK does not remove it, because one tap can open a target screen with
        dialogs over it. When a target screen shows up with that mark on top
        of the path, the mark is settled here. If the screen below the mark has
        the same id, the dialogs were over the screen that was pressed, so the
        mark goes away. Otherwise the mark becomes the new screen at that path
        length, and the smallest known depth of the screen is updated.
        """
        path = self._path
        if not path or path[-1] != _OFF:
            return
        if len(path) > 1 and path[-2] == sid:
            path.pop()
            return
        path[-1] = sid
        depth = len(path)
        known = self._depths.get(sid)
        self._depths[sid] = depth if known is None else min(known, depth)

    def _note_landing(self, sid: str, pressed_on: str | None) -> None:
        # A landing the path predicts (the screen under the one left) is a
        # normal step back, even when the same screen id was landed on before:
        # a cycle in the path repeats ids without going round.
        predicted = bool(self._path) and self._path[-1] == sid
        if sid == pressed_on or (sid in self._landed and not predicted):
            self._relaunch_due = True
        self._landed.add(sid)

    def _place(self, sid: str, *, tapped: bool) -> None:
        if not self._path:
            # The first target screen after a launch or relaunch is the root,
            # whatever its id and whatever depth it was known at. Nothing else
            # makes a root: an empty path elsewhere is an unpredicted landing.
            if self._start_id is None:
                self._start_id = sid
            self._depths[sid] = 1
            self._root = sid
            self._path = [sid]
            self._start_replay(sid)
        elif tapped:
            depth = len(self._path)
            known = self._depths.get(sid)
            self._depths[sid] = depth if known is None else min(known, depth)
        elif self._path[-1] != sid:
            # Reached by BACK onto a screen the path does not predict: its known
            # depth (or the limit) is the path length.
            if sid not in self._path:
                depth = self._depths.setdefault(sid, self._limits.depth)
                if sid != self._root:
                    # Only a launch or relaunch makes a root: a former root
                    # reached by BACK sits above the real root.
                    depth = max(depth, 2)
                self._path = [_ANCESTOR] * (depth - 1) + [sid]
            else:
                end = len(self._path) - self._path[::-1].index(sid)
                self._path = self._path[:end]

    def _send_back(
        self,
        sid: str,
        *,
        off_target: bool = False,
        keyboard: bool = False,
    ) -> Back:
        self._sent += 1
        if off_target:
            self._backs += 1
        self._refused = 0
        self._label_run = 0
        self._pending = _Pending(
            self._sent,
            "back",
            sid,
            keyboard=keyboard,
            navigation=not (off_target or keyboard),
        )
        return Back()

    def _off_target(self, sid: str) -> Action:
        # By default nothing goes to a screen of another app: a BACK would
        # reach the owner of the focused window, whichever app that is. The
        # relaunch force-stops and starts the target app only.
        if self._policy.back_on_other_screens and self._backs < BACK_LIMIT:
            return self._send_back(sid, off_target=True)
        return self._relaunch(sid)

    def _relaunch(self, sid: str | None, *, unreadable: bool = False) -> Action:
        if self._relaunches >= MAX_RELAUNCHES:
            return self._finish(RELAUNCH_LIMIT)
        self._relaunches += 1
        self._backs = 0
        self._refused = 0
        self._label_run = 0
        self._relaunch_due = False
        self._sent += 1
        self._pending = _Pending(self._sent, "relaunch", sid, unreadable=unreadable)
        return Relaunch()

    # -- a screen that cannot be read (Policy.on_unreadable_screen) ---------------
    # After 3 failed dumps in a row that are one clean streak (see
    # `_count_clean`: each read clean, at the same pin epoch and focused window
    # and with the app itself in front), "relaunch" restarts the app, under
    # MAX_RELAUNCHES as every relaunch; its first readable target screen is the
    # root, as after every relaunch (the force-stop resets the app's task).
    # The tap that led to the screen is not pressed again
    # (`UNREADABLE_NEXT_SCREEN`: its row and the element that received it, by
    # fingerprint, and the rectangle it hit), and a scroll that led there
    # blocks its container. With "stop" (the default) none of this happens.

    def _init_unreadable(self) -> None:
        """The state of `Policy.on_unreadable_screen`: all empty."""
        # Failed dumps in a row that are one clean streak, and its pin epoch
        # and app in front (see `_count_clean`).
        self._clean_failures = 0
        self._streak: tuple[int, str, str | None] | None = None
        # The action whose end line said the dump failed, in this streak.
        self._failed_after: _Pending | None = None
        # Fingerprints of rows whose tap led to a screen that could not be
        # read: never pressed again, on any screen.
        self._unreadable_next: set[str] = set()
        # The rectangles of the elements those taps hit, with the package and
        # activity of their screen: a later tap whose point lands inside one
        # reaches the same receiver (a parent and its child, overlapping
        # elements), so it is not sent either.
        self._unreadable_areas: set[tuple[str, str | None, tuple[int, ...]]] = set()
        # The label keys of those elements (see `_label_key`), and the scrolled
        # lists that led to such a screen, as themselves (`_list_identity`).
        self._unreadable_labels: set[tuple[object, ...]] = set()
        self._unreadable_lists: set[tuple[object, ...]] = set()
        # Relaunches decided on such screens in the whole run (never reset),
        # and whether the run stopped because there were MAX_RECOVERIES.
        self._recoveries = 0
        self._recovery_capped = False

    def _count_clean(self, observation: Observation) -> None:
        """Count a failed read toward the clean streak, or end the streak.

        A read counts when it is clean (`Observation.reads_intact`), names its
        pin epoch (`Observation.epoch`) and has the app itself in front, and
        the epoch, the app and the window (`Observation.window`, when given)
        are those of the reads before it in the streak; a read with another
        epoch, app or window starts a new streak. Any other read ends the
        streak.
        """
        epoch, front = observation.epoch, observation.foreground
        if (
            not observation.reads_intact
            or epoch is None
            or observation.window is None
            or front != self._package
        ):
            self._clean_failures = 0
            self._streak = None
            return
        key = (epoch, front, observation.window)
        if self._clean_failures and self._streak == key:
            self._clean_failures += 1
        else:
            self._clean_failures = 1
            self._streak = key

    def _unreadable_action(self) -> Action:
        """The relaunch for a screen that could not be read."""
        self._mark_unreadable_next()
        # Every landing gets its own reads.
        self._failures = 0
        self._clean_failures = 0
        self._streak = None
        action = self._relaunch(None, unreadable=True)
        if isinstance(action, Relaunch):
            self._recoveries += 1
        return action

    def _mark_unreadable_next(self) -> None:
        """Keep the tap (or scroll) that led to the unreadable screen from being
        sent again: a tap's row is skipped on every screen by its fingerprint
        and recorded once as skipped; a scroll's container is blocked."""
        pending, self._failed_after = self._failed_after, None
        if pending is None or pending.from_screen_id is None:
            return
        if pending.kind == "tap" and pending.fingerprint is not None:
            self._unreadable_next.add(pending.fingerprint)
            # Every element that may have received the tap, wherever it moves,
            # by its fingerprint, its labels and its rectangle.
            for fingerprint, labels, bounds in pending.receivers:
                self._unreadable_next.add(fingerprint)
                self._unreadable_labels.add(labels)
                if pending.place is not None:
                    package, activity = pending.place
                    self._unreadable_areas.add((package, activity, bounds))
            if pending.place is not None and pending.bounds is not None:
                package, activity = pending.place
                self._unreadable_areas.add((package, activity, pending.bounds))
            self._add_skip(
                pending.from_screen_id, pending.fingerprint, (UNREADABLE_NEXT_SCREEN,)
            )
        elif pending.kind == "scroll" and pending.scroll_key is not None:
            self._scroll_blocked.add(pending.scroll_key)
            pre, container = pending.scroll_pre, pending.scroll_container
            identity = (
                None
                if pre is None or container is None
                else _list_identity(pre, container)
            )
            if identity is not None:
                self._unreadable_lists.add(identity)

    def _led_to_unreadable(self, fingerprint: str) -> bool:
        """Whether the row's tap led to a screen that could not be read."""
        return fingerprint in self._unreadable_next

    def _reaches_unreadable(
        self, screen: Screen, point: tuple[int, int] | None
    ) -> bool:
        """Whether any element whose bounds hold `point` of `screen` carries a
        mark of an element that may have received a tap that led to a screen
        that could not be read: its fingerprint or its label key."""
        if point is None or not (self._unreadable_next or self._unreadable_labels):
            return False
        prints = _Prints(screen)
        return any(
            prints.of(e) in self._unreadable_next
            or _label_key(prints, e) in self._unreadable_labels
            for e in screen.elements
            if _holds(e, point)
        )

    def _in_unreadable_area(
        self, screen: Screen, point: tuple[int, int] | None
    ) -> bool:
        """Whether a tap at `point` of `screen` lands inside the element a tap
        that led to a screen that could not be read hit, on a screen of the
        same package and activity (an activity that was not read, on either
        side, matches any): it would reach the same receiver."""
        if point is None or not self._unreadable_areas:
            return False
        x, y = point
        return any(
            package == screen.package
            and (
                activity is None
                or screen.activity is None
                or activity == screen.activity
            )
            and bounds[0] <= x <= bounds[2]
            and bounds[1] <= y <= bounds[3]
            for package, activity, bounds in self._unreadable_areas
        )

    def _on_target(  # noqa: PLR0911 - one return per way a screen is left
        self,
        screen: Screen,
        sid: str,
        observation: Observation,
        was_keyboard_back: bool,  # noqa: FBT001
    ) -> Action:
        if observation.keyboard_shown is True and was_keyboard_back:
            return self._finish(KEYBOARD_STUCK)
        if self._relaunch_due:
            return self._relaunch(sid)
        if observation.keyboard_shown is True:
            self._keyboard_back = True
            return self._send_back(sid, keyboard=True)
        judgement = judge(
            screen, self._package, self._policy, foreground=observation.foreground
        )
        prints: _Prints | None = None
        if len(screen.elements) > MAX_ELEMENTS:
            # An oversized screen is not judged: one row for the whole screen,
            # with no fingerprint index built over its elements.
            self._add_skip(sid, sid, _TOO_LARGE)
        else:
            prints = _Prints(screen)
            for decision in judgement.skipped:
                self._add_skip(
                    sid,
                    prints.of(decision.element),
                    tuple(decision.reasons),
                    tuple(d for d in decision.details if d.reason in _WORD_REASONS),
                )
        refused_out = (
            self._refused >= MAX_REFUSALS
            or self._volatile_count.get(sid, 0) >= MAX_VOLATILE
            or self._label_run >= MAX_VOLATILE
        )
        self._note_prints(sid, screen, judgement, prints)
        chosen: Tap | Scroll | None = self._next_tap(
            screen, sid, judgement, prints, refused_out=refused_out
        )
        if chosen is None and self._rowparts.waiting():
            # An open watch has its first agreeing read and awaits the second,
            # at least a second later: read again (a few times) before the
            # screen is left or the run ends.
            self._rowparts.asked_reread()
            return Reread()
        if chosen is None:
            chosen = self._next_scroll(
                screen, sid, judgement, prints, refused_out=refused_out
            )
        if chosen is not None:
            return chosen
        if len(self._path) == 1:
            return self._finish(EXHAUSTED)
        return self._send_back(sid)

    def _next_tap(  # noqa: PLR0912 - one branch per kind of row
        self,
        screen: Screen,
        sid: str,
        judgement: Judgement,
        prints: _Prints | None,
        *,
        refused_out: bool,
    ) -> Tap | None:
        """The next tap on this screen: the next step of a replay, else the
        first element not tried yet; None when there is none."""
        counting = self._policy.replay_path
        bare = _BadgeFree(screen, prints) if counting and prints is not None else None
        if self._replay is not None:
            replayed = self._replay_step(
                screen, sid, judgement, prints, bare=bare, refused_out=refused_out
            )
            if replayed is not None:
                return replayed
        if counting:
            self._untried[sid] = 0
        chosen: _Plan | None = None
        others: set[str] = set()
        if (
            prints is not None
            and len(self._path) < self._limits.depth
            and not refused_out
        ):
            for decision in judgement.pressable:
                if decision.point is None:
                    continue
                fingerprint = prints.of(decision.element)
                key = (
                    None if bare is None else bare.key_of(decision.element, fingerprint)
                )
                if self._led_to_unreadable(fingerprint):
                    continue
                if self._in_unreadable_area(
                    screen, decision.point
                ) or self._reaches_unreadable(screen, decision.point):
                    self._add_skip(sid, fingerprint, (UNREADABLE_NEXT_SCREEN,))
                    continue
                if self._is_tried(sid, fingerprint, key):
                    continue
                shape = prints.shape(decision.element)
                if (sid, shape) in self._volatile:
                    continue
                row_anchor = None
                if decision.switch_row is not None:
                    row_anchor = self._row_part_anchor(sid, screen, prints, decision)
                    if row_anchor is None:
                        continue
                if chosen is not None:
                    others.add(fingerprint)
                    continue
                chosen = _Plan(
                    Tap(sid, decision.element.id, fingerprint, decision.point),
                    decision.element,
                    prints.descendants(decision.element),
                    shape,
                    prints.labels(decision.element),
                    except_phrase=decision.except_phrase,
                    bare=key,
                    row_anchor=row_anchor,
                )
                if not counting:
                    break
        if chosen is None:
            return None
        if counting:
            # The rows still untried here once this one is pressed: a
            # relaunch may go back down to this screen for them.
            others.discard(chosen.tap.fingerprint)
            self._untried[sid] = len(others)
        return self._send_tap(sid, chosen)

    # -- scrolling (Policy.scroll_lists) -------------------------------------------
    # A screen with nothing left to press, or at the depth limit, gets a turn of
    # the mouse wheel (content further down comes up) at the point
    # `uiprobe.guards.scroll_target` gives inside its largest scrollable
    # element. The wheel event goes to the window under the pointer, not to the
    # focused window (the driver checks the window there). The screen read
    # afterwards is judged like any other, so its new rows are tried as usual.
    # The rows seen on a screen are its candidates' fingerprints, kept per
    # family of screen ids. A scroll after which no fingerprint is new marks
    # the screen as scrolled to the end. With the switch off none of this state
    # is used.

    def _canon(self, sid: str | None) -> str:
        """The first screen id of the family ``sid`` belongs to."""
        return self._family.get(sid, sid) if sid is not None else ""

    def _note_prints(
        self,
        sid: str,
        screen: Screen,
        judgement: Judgement,
        prints: _Prints | None,
    ) -> None:
        """Remember what the screen's family shows: the fingerprints of its
        candidates and of every element in its scroll container (rows that
        cannot be pressed count too), and mark the family as scrolled to the end
        when a scroll showed none that was not seen before."""
        if not self._policy.scroll_lists or prints is None:
            return
        family = self._canon(sid)
        current = {prints.of(d.element) for d in judgement.decisions}
        container = scroll_container(screen)
        if container is not None:
            current.update(prints.of(e) for e in prints.descendants(container))
        known = self._seen_prints.setdefault(family, set())
        new = current - known
        known |= current
        if new:
            self._scrolled_end.discard(family)
        elif self._after_scroll == family:
            self._scrolled_end.add(family)

    def _next_scroll(
        self,
        screen: Screen,
        sid: str,
        judgement: Judgement,
        prints: _Prints | None,
        *,
        refused_out: bool,
    ) -> Scroll | None:
        """A scroll of this screen, when nothing is left to press on it (or it
        is at the depth limit) and every condition holds; else None.

        The conditions: the switch is on, the screen is judged and refusals are
        not piling up, scrolling has not been stopped for the run (too many
        scrolls that changed something or navigated), the container is not
        blocked by such a scroll, the screen's family has not been scrolled to
        its end, fewer than ``Limits.scrolls_per_screen`` scrolls were sent on the
        container, on the screen's family of ids, on its set of lists and in its
        activity, each (a proposal that is refused does not count; the other
        counts keep the cap when the largest list of the screen changes, and with
        it the container's key, or a list is added), and
        `scroll_target` finds a point (it says no on a dialog, an irreversible
        screen, without a container of an allowed class, or when no point has
        only plain elements at it). The container is counted and blocked under
        its key (see `uiprobe.guards.container_key`), which does not change when
        a header does. Only the target screen gets here: a screen of another
        app, a shown keyboard and a due relaunch are decided before.
        """
        if not self._policy.scroll_lists or prints is None or refused_out:
            return None
        family = self._canon(sid)
        if self._scroll_incidents >= self._limits.scroll_incidents or (
            family in self._scrolled_end
        ):
            return None
        target = scroll_target(screen, judgement)
        if target is None:
            return None
        container, point = target
        if (
            self._unreadable_lists
            and _list_identity(screen, container) in self._unreadable_lists
        ):
            return None  # a scroll of this list led to an unreadable screen
        box = next(e for e in screen.elements if e.id == container)
        key = container_key(screen, box)
        lists = lists_key(screen)
        activity_key = f"{screen.package}/{screen.activity or ''}"
        if (
            key in self._scroll_blocked
            or self._scrolls.get(key, 0) >= self._limits.scrolls_per_screen
            or self._family_scrolls.get(family, 0) >= self._limits.scrolls_per_screen
            or self._lists_scrolls.get(lists, 0) >= self._limits.scrolls_per_screen
            or self._activity_scrolls.get(activity_key, 0)
            >= self._limits.scrolls_per_screen
        ):
            return None
        scroll = Scroll(sid, point, self._limits.scroll_amount)
        self._scroll_plan = _ScrollPlan(
            scroll,
            container,
            key,
            self._screen_state(screen),
            screen.activity,
            family=family,
            lists=lists,
            activity_key=activity_key,
        )
        return scroll

    @staticmethod
    def _screen_state(screen: Screen) -> tuple[tuple[object, ...], ...]:
        """The whole screen, as the re-check compares it: the display size, then
        every element's id, parent, class, package, text, description, hint,
        flags, ``editable`` and bounds."""
        elements = tuple(
            (
                e.id,
                e.parent,
                e.class_name,
                e.package,
                e.text,
                e.content_desc,
                e.hint,
                e.flags,
                e.editable,
                tuple(e.bounds.to_list()),
            )
            for e in screen.elements
        )
        return (("display", *screen.display), *elements)

    def _recheck_scroll(self, scroll: Scroll, observation: Observation) -> bool:
        """The re-check of a scroll, as `recheck` does it for a tap."""
        planned = self._scroll_plan
        if planned is None or planned.scroll is not scroll:
            msg = "scroll is not the scroll that next() returned last"
            raise ValueError(msg)
        self._scroll_plan = None
        if self._past_deadline(observation.now):
            # Cancelled, not refused.
            self._expired = True
            return False
        if self._scroll_allowed(planned, observation):
            self._scroll_approved = replace(planned, pre=observation.screen)
            return True
        self._refused += 1
        return False

    def _scroll_allowed(self, plan: _ScrollPlan, observation: Observation) -> bool:
        """Whether the fresh screen is the same target screen, with no keyboard,
        `scroll_target` gives exactly the planned container and point on it, and
        the whole screen is identical to the one the scroll was planned on: every
        element's id, parent, class, package, text, description, hint, flags and
        bounds (not only the layout)."""
        screen = observation.screen
        if (
            screen is None
            or not _ids_unique(screen)
            or not self._is_target(screen, observation)
            or observation.keyboard_shown is True
            or screen.screen_id != plan.scroll.screen_id
            or screen.activity != plan.activity
            or len(screen.elements) > MAX_ELEMENTS
        ):
            return False
        judgement = judge(
            screen, self._package, self._policy, foreground=observation.foreground
        )
        if scroll_target(screen, judgement) != (plan.container, plan.scroll.point):
            return False
        return self._screen_state(screen) == plan.content

    def _send_tap(self, sid: str, plan: _Plan) -> Tap:
        tap = plan.tap
        # Nothing is counted and nothing is pending until tap_sent reports
        # that the tap was really sent.
        plan = replace(
            plan,
            new_full=(self._canon(sid), tap.fingerprint) not in self._tried,
            new_bare=plan.bare is not None
            and self._bare_key(plan.bare) not in self._bare_tried,
        )
        self._mark_tried(sid, tap.fingerprint, plan.bare)
        self._planned = plan
        return tap

    # -- the badge-free tried marks (Policy.replay_path) ----------------------------
    # A row tried on a screen with a badge ("New") is the same row on that
    # screen without it, whose id differs. With the switch on, every mark is
    # also made under the badge-free key of the row (see `_BadgeFree`), and a
    # row counts as tried when either mark is there. With the switch off `bare`
    # is None, so only the full-id marks exist, as before. A separate switch for
    # this part would only have to change where `_next_tap` builds `_BadgeFree`.

    # Every mark is made and looked up under the family of the screen id (see
    # `_canon`), so a screen whose id changed after a scroll shares the marks of
    # the screen it was scrolled from. Without a scroll `_canon` is the id.

    def _bare_key(self, bare: tuple[str, str] | None) -> tuple[str, str] | None:
        return None if bare is None else (self._canon(bare[0]), bare[1])

    def _mark_tried(
        self, sid: str, fingerprint: str, bare: tuple[str, str] | None
    ) -> None:
        self._tried.add((self._canon(sid), fingerprint))
        key = self._bare_key(bare)
        if key is not None:
            self._bare_tried.add(key)

    def _unmark_tried(self, sid: str, fingerprint: str, plan: _Plan) -> None:
        if plan.new_full:
            self._tried.discard((self._canon(sid), fingerprint))
        key = self._bare_key(plan.bare)
        if plan.new_bare and key is not None:
            self._bare_tried.discard(key)

    def _is_tried(
        self, sid: str, fingerprint: str, bare: tuple[str, str] | None
    ) -> bool:
        full = (self._canon(sid), fingerprint)
        if full in self._tried:
            return True
        if bare is not None and self._bare_key(bare) in self._bare_tried:
            # Skipped only because of the badge-free mark: keep the full one.
            self._tried.add(full)
            return True
        return False

    # -- path replay (Policy.replay_path) -------------------------------------------
    # The principle: replay presses only (a) rows of the recorded route, each
    # verified step by step from the root, or (b) untried rows that may be
    # pressed. If (a) cannot be verified, the route is given up and the crawl
    # falls back to (b).

    def _note_way(self, sid: str, parent: str, pending: _Pending) -> None:
        """Remember the first tap that landed on target screen ``sid`` one level
        below ``parent``, with the element as it was pressed. A tap pressed on
        the root (path length 2 now, with the root at the bottom) says so; the
        root itself is never a child."""
        if not self._policy.replay_path:
            return
        if (
            pending.fingerprint is None
            or pending.element_id is None
            or pending.bounds is None
            or pending.point is None
        ):
            return
        if sid in self._route or sid in (self._root, parent):
            return
        self._route[sid] = _Way(
            parent,
            pending.fingerprint,
            pending.element_id,
            pending.bounds,
            pending.point,
            from_root=len(self._path) == 2 and self._path[0] == parent,
        )

    def _route_to(self, goal: str) -> tuple[_Way, ...] | None:
        """The taps from the root down to ``goal``, or None.

        Every link is verified: each screen of the chain has the tap that led
        to it from the screen before, and the first tap was pressed on the
        root. A chain that does not end at a root tap (unrooted), a loop and a
        route too long to press on at the goal give None.
        """
        ways: list[_Way] = []
        seen = {goal}
        here = goal
        while True:
            way = self._route.get(here)
            if way is None:
                return None  # unrooted: the chain breaks before a root tap
            ways.append(way)
            if way.from_root:
                break
            if way.parent in seen:
                return None
            seen.add(way.parent)
            here = way.parent
        # The goal is pressed on only while the path is shorter than the limit.
        if len(ways) + 1 >= self._limits.depth:
            return None
        ways.reverse()
        return tuple(ways)

    def _start_replay(self, root: str) -> None:
        """At a new root: choose a goal and the route down to it.

        A goal kept from an earlier replay that has not been reached or
        dropped comes first; else it is the deepest screen of the path just
        before the relaunch that still had a row to try. The root itself is
        never a goal: nothing needs replaying for it. A relaunch that lands
        directly on the goal (the new root has the goal's id) has reached it:
        the goal ends there and no route row is pressed.
        """
        if not self._policy.replay_path:
            return
        prior, self._prior = self._prior, []
        candidates = [] if self._goal is None else [self._goal]
        candidates.extend(reversed(prior[1:]))
        for sid in candidates:
            if sid in self._replay_dropped or self._untried.get(sid, 0) < 1:
                continue
            if sid == root:
                self._goal = None  # reached: go on with the untried rows
                return
            route = self._route_to(sid)
            if route is not None:
                self._goal = sid
                self._replay = _Replay(sid, route)
                return
        self._goal = None

    def _replay_step(
        self,
        screen: Screen,
        sid: str,
        judgement: Judgement,
        prints: _Prints | None,
        *,
        bare: _BadgeFree | None,
        refused_out: bool,
    ) -> Tap | None:
        """The next tap of the route, or None after abandoning the replay.

        The element is found by its fingerprint among the elements that judge
        puts in ``pressable`` on this very screen: exactly one must match, at
        the recorded bounds and press point. The tap goes through `recheck`
        like every other.
        """
        replay = self._replay
        if replay is None:
            return None
        way = replay.steps[replay.done]
        before = None if replay.done == 0 else way.parent
        if (
            prints is None
            or refused_out
            or len(self._path) != replay.done + 1
            or len(self._path) >= self._limits.depth
            or (before is not None and sid != before)
        ):
            self._abandon_replay()
            return None
        # A switch row's text part is pressed once per run, never replayed.
        found = [
            d
            for d in judgement.pressable
            if d.point is not None
            and d.switch_row is None
            and prints.of(d.element) == way.fingerprint
        ]
        if len(found) == 1:
            decision = found[0]
            shape = prints.shape(decision.element)
            if (
                decision.point is not None
                and decision.point == way.point
                and tuple(decision.element.bounds.to_list()) == way.bounds
                and (sid, shape) not in self._volatile
                and not self._led_to_unreadable(way.fingerprint)
                and not self._in_unreadable_area(screen, way.point)
                and not self._reaches_unreadable(screen, way.point)
            ):
                tap = self._send_tap(
                    sid,
                    _Plan(
                        Tap(sid, decision.element.id, way.fingerprint, decision.point),
                        decision.element,
                        prints.descendants(decision.element),
                        shape,
                        prints.labels(decision.element),
                        except_phrase=decision.except_phrase,
                        replay=True,
                        bare=None
                        if bare is None
                        else bare.key_of(decision.element, way.fingerprint),
                    ),
                )
                self._replay_tap = tap
                return tap
        self._abandon_replay()
        return None

    def _replay_landed(self, sid: str, *, on_target: bool) -> None:
        """A replay tap was sent and led to ``sid``: on the route, or not."""
        replay = self._replay
        if replay is None:
            return
        if not on_target or sid != replay.expected_after(replay.done):
            self._abandon_replay()
        elif replay.done + 1 == len(replay.steps):
            self._replay = None
            self._goal = None  # reached
        else:
            self._replay = replace(replay, done=replay.done + 1)

    def _abandon_replay(self) -> None:
        """Stop replaying; the crawl goes on as without a replay, from the
        screen it is on. The second failure for a goal drops it."""
        replay, self._replay = self._replay, None
        if replay is None:
            return
        failures = self._replay_fails.get(replay.goal, 0) + 1
        self._replay_fails[replay.goal] = failures
        if failures >= MAX_REPLAY_FAILURES:
            self._replay_dropped.add(replay.goal)
            self._goal = None

    def _add_skip(
        self,
        sid: str,
        fingerprint: str,
        reasons: tuple[str, ...],
        details: tuple[Detail, ...] = (),
    ) -> None:
        key = (sid, fingerprint, reasons)
        if key not in self._skipped:
            self._skipped[key] = SkippedElement(sid, fingerprint, reasons, details)

    # -- the row parts of switch rows (Policy.press_row_part_of_switch_rows) --------
    # See `uiprobe.crawl.rowpart`. Every method is a no-op unless the rule is
    # active, and none of this state is in `_State`.

    def _watch_rows(
        self,
        screen: Screen | None,
        observation: Observation,
        *,
        on_target: bool,
    ) -> None:
        """Give an observation to the row-part watches."""
        rows = self._rowparts
        if not rows.active:
            return
        pending = self._pending
        kind = None if pending is None else pending.kind
        if screen is None:
            if kind in ("launch", "relaunch"):
                rows.interrupt("the app was started again")
            return
        stayed = pending is not None and pending.from_screen_id == screen.screen_id
        rows.observe(
            screen,
            _Prints(screen),
            observation.now,
            kind=kind,
            stayed=stayed,
            sent=self._sent,
            on_target=on_target,
        )

    def _read_rows(self, observation: Observation) -> None:
        """Give the read made right before a send to the row-part watches."""
        screen = observation.screen
        if self._rowparts.active and screen is not None and _ids_unique(screen):
            self._rowparts.gate_read(screen, _Prints(screen))

    def _row_part_anchor(
        self, sid: str, screen: Screen, prints: _Prints, decision: Decision
    ) -> Anchor | None:
        """The anchor of a switch row that may be planned now, or None. A row
        that cannot be pressed for good (row parts are stopped, the row is not
        unique or was pressed) is recorded as skipped for the reasons it has
        without the rule; while a watch is open it is only left for later."""
        rows = self._rowparts
        view = rows.view_of(screen, prints)
        element = decision.element
        anchor = view.anchor(element)
        usable = (
            not rows.stopped
            and view.state_of(element) is not None
            and not view.snapshot()[1]
            and len(view.matches(anchor)) == 1
            and not rows.pressed(anchor, view.weak(element))
        )
        if not usable:
            reasons = ("toggle",)
            if any(
                d.resource_id.endswith(_TWO_TARGET_DIVIDER)
                for d in prints.descendants(element)
            ):
                reasons = ("toggle", "two_target_row")
            self._add_skip(sid, prints.of(element), reasons)
            return None
        if rows.open_watch() is not None:
            return None
        return anchor

    def _arm_row_part(self, plan: _Plan, observation: Observation) -> bool:
        """For a plan on a switch row: open its watch from the fresh read (the
        anchor must be the planned one and unique, with one switch, and no watch
        open, row parts not stopped and the row not pressed). True for every
        other plan."""
        if plan.row_anchor is None:
            return True
        screen = observation.screen
        if screen is None:
            return False
        rows = self._rowparts
        view = rows.view_of(screen, _Prints(screen))
        element = next(
            (e for e in screen.elements if e.id == plan.tap.element_id), None
        )
        if element is None:
            return False
        found = rows.chance(view, element, plan.row_anchor)
        if found is None:
            return False
        anchor, state = found
        rows.arm(view, anchor, element, screen.screen_id, state=state, sent=self._sent)
        return True

    def _only_labels_changed(self, plan: _Plan, observation: Observation) -> bool:
        """Whether the fresh screen has the planned element's structure and
        bounds with other labels, and nothing with the planned labels there."""
        screen = observation.screen
        if screen is None or not _ids_unique(screen):
            return False
        if not self._is_target(screen, observation):
            return False
        if observation.keyboard_shown is True:
            return False
        if screen.screen_id != plan.tap.screen_id:
            return False
        prints = _Prints(screen)
        changed = False
        for element in screen.elements:
            if prints.shape(element) != plan.shape:
                continue
            if prints.labels(element) == plan.labels:
                return False
            changed = True
        return changed

    def _press_allowed(self, plan: _Plan, observation: Observation) -> bool:
        """Whether the fresh screen still has the planned element, unchanged,
        pressable at the planned point."""
        tap = plan.tap
        screen = observation.screen
        if screen is None or not _ids_unique(screen):
            return False
        if not self._is_target(screen, observation):
            return False
        if observation.keyboard_shown is True:
            return False
        if screen.screen_id != tap.screen_id:
            return False
        judgement = judge(
            screen, self._package, self._policy, foreground=observation.foreground
        )
        # The planned element itself (by its id), not another one that looks
        # the same: judge must still put it in pressable at the same point, and
        # every field of it and of its descendants must be unchanged.
        for decision in judgement.pressable:
            fresh = decision.element
            if fresh.id != tap.element_id:
                continue
            prints = _Prints(screen)
            return (
                (decision.switch_row is None) == (plan.row_anchor is None)
                and decision.point == tap.point
                and decision.except_phrase == plan.except_phrase
                and fresh == plan.element
                and prints.descendants(fresh) == plan.below
                and prints.of(fresh) == tap.fingerprint
            )
        return False
