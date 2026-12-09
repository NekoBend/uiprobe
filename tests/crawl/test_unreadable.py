"""The engine on a screen that cannot be read (``Policy.on_unreadable_screen``).

Three failed dumps in a row that are one clean streak (each read clean,
`Observation.reads_intact`, at the same `Observation.epoch` and
`Observation.window`, with the app itself in front) let "relaunch" restart the
app. "stop", the default, ends the run as it always did, and so does every
other streak. "back" is not a value.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.crawl.helpers import (
    LAUNCHER,
    OTHER,
    PKG,
    off_screen,
    on_screen,
    press,
    started,
)
from uiprobe.crawl import (
    DUMP_FAILED_REPEATEDLY,
    MAX_RELAUNCHES,
    RELAUNCH_LIMIT,
    UNREADABLE_NEXT_SCREEN,
    Back,
    Observation,
    Relaunch,
    Reread,
    Scroll,
    Stop,
    Tap,
)
from uiprobe.guards import Policy

STOP = Policy()
RELAUNCH = Policy(on_unreadable_screen="relaunch")


_WINDOW = f"{PKG}/.Main"


def failed(
    *,
    now=0.0,
    fg=PKG,
    keyboard=False,
    intact=True,
    epoch=0,
    window: str | None = _WINDOW,
):
    """A failed dump: no screen, the foreground, keyboard, epoch and focused
    window as given (by default one window of the app)."""
    return Observation(
        None,
        fg,
        keyboard_shown=keyboard,
        now=now,
        reads_intact=intact,
        epoch=epoch if intact else None,
        window=window if intact else None,
    )


def streak(eng, last=None, **kw):
    """Two failed dumps that ask for a re-read, then `last` (a third failed
    dump by default); returns what the engine does after the third."""
    assert isinstance(eng.next(failed(**kw)), Reread)
    assert isinstance(eng.next(failed(**kw)), Reread)
    return eng.next(failed(**kw) if last is None else last)


def back_to_the_root(eng, labels=("Open", "Other"), now=4.0):
    """After a recovery relaunch, the app shows its start screen again (the
    root): press the next row there, which leads one level down."""
    root = on_screen(list(labels), now=now)
    action = eng.next(root)
    assert isinstance(action, Tap)
    assert eng.recheck(action, root)
    eng.tap_sent(action)
    return action


def after_tap(policy, labels=("Open", "Other")):
    """An engine that pressed the first row of the main screen."""
    eng = started(policy=policy)
    tap = press(eng, on_screen(list(labels)))
    return eng, tap


# -- the setting ------------------------------------------------------------------


def test_the_default_is_stop_and_other_values_are_refused():
    assert Policy().on_unreadable_screen == "stop"
    for value in ("stop", "relaunch"):
        assert Policy(on_unreadable_screen=value).on_unreadable_screen == value
    for value in ("home", "back"):
        with pytest.raises(ValueError, match="on_unreadable_screen"):
            Policy(on_unreadable_screen=value)
    with pytest.raises(TypeError, match="on_unreadable_screen"):
        Policy(on_unreadable_screen=None)  # ty: ignore[invalid-argument-type]
    # a copy with added deny words keeps it
    assert RELAUNCH.with_deny_words(["x"]).on_unreadable_screen == "relaunch"


def test_an_observation_says_whether_its_failed_dump_was_clean():
    assert Observation(None, PKG, keyboard_shown=False, now=0.0).reads_intact is False
    with pytest.raises(TypeError, match="reads_intact"):
        Observation(None, PKG, keyboard_shown=False, now=0.0, reads_intact=1)  # ty: ignore[invalid-argument-type]


# -- stop: as before ----------------------------------------------------------------


@pytest.mark.parametrize("intact", [True, False])
def test_stop_ends_the_run_after_three_failed_dumps_as_before(intact):
    eng, _ = after_tap(STOP)
    action = streak(eng, intact=intact)
    assert action == Stop(DUMP_FAILED_REPEATEDLY)
    assert all(not t.from_unreadable for t in eng.records.transitions)


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_without_the_flag_every_mode_stops_as_before(policy):
    # a caller of the public engine that never sets reads_intact sees no change
    eng, _ = after_tap(policy)
    assert streak(eng, intact=False) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [STOP, RELAUNCH])
def test_the_same_run_with_and_without_the_setting_is_identical_until_a_streak(
    policy,
):
    # Readable screens and a failed dump that recovers decide the same in
    # every mode.
    plain, chosen = started(policy=STOP), started(policy=policy)
    script = [
        on_screen(["Open", "Other"]),
        failed(now=1.0),
        on_screen(["Inner"], name="inner", now=2.0),
        failed(now=3.0),
        failed(now=3.5),
        on_screen(["Inner"], name="inner", now=4.0),
    ]
    for observation in script:
        a, b = plain.next(observation), chosen.next(observation)
        assert a == b
        if isinstance(a, Tap) and isinstance(b, Tap):
            assert plain.recheck(a, observation)
            assert chosen.recheck(b, observation)
            plain.tap_sent(a)
            chosen.tap_sent(b)
    assert plain.records == chosen.records


# -- relaunch -----------------------------------------------------------------------


def test_relaunch_restarts_the_app_after_three_clean_failed_dumps():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()
    # the third read is the trigger: the two before only asked for a re-read
    last = eng.next(on_screen(["Open", "Other"], now=5.0))
    assert isinstance(last, Tap)
    transitions = eng.records.transitions
    tap, relaunch = transitions[-2], transitions[-1]
    assert tap.kind == "tap"
    assert tap.dump_failed
    assert not tap.from_unreadable
    assert relaunch.kind == "relaunch"
    assert relaunch.from_unreadable
    assert relaunch.from_screen_id is None


def test_relaunch_stops_when_the_app_stays_unreadable():
    eng, _ = after_tap(RELAUNCH)
    for _ in range(MAX_RELAUNCHES):
        assert streak(eng) == Relaunch()
    # the 4th: both the relaunch limit and the cap of the run say no; the cap
    # is asked first, so the run stops as without the setting
    assert streak(eng) == Stop(DUMP_FAILED_REPEATEDLY)
    assert eng.recovery_cap_reached


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize("front", [OTHER, LAUNCHER, "com.example.helper"])
def test_another_app_in_front_keeps_the_stop(policy, front):
    # only the app itself in front counts, a package of also_target included
    eng, _ = after_tap(replace(policy, also_target=("com.example.helper",)))
    assert streak(eng, fg=front) == Stop(DUMP_FAILED_REPEATEDLY)


def test_each_landing_gets_its_own_three_reads():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)


# -- back -------------------------------------------------------------------------


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_an_unknown_foreground_keeps_the_stop(policy):
    eng, _ = after_tap(policy)
    assert streak(eng, fg=None) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize("unclean", [0, 1, 2])
def test_one_unclean_failure_among_the_three_keeps_the_stop(policy, unclean):
    eng, _ = after_tap(policy)
    reads = [failed(intact=n != unclean) for n in range(3)]
    assert isinstance(eng.next(reads[0]), Reread)
    assert isinstance(eng.next(reads[1]), Reread)
    assert eng.next(reads[2]) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize(
    "reads",
    [
        # the device was proven again between the reads (the repro)
        [{"epoch": 0}, {"epoch": 0}, {"epoch": 1}],
        [{"epoch": 0}, {"epoch": 1}, {"epoch": 1}],
        # the app in front changed, or was not known, on one read
        [{}, {}, {"fg": OTHER}],
        [{}, {"fg": OTHER}, {}],
        [{"fg": None}, {}, {}],
        [{}, {"fg": None}, {}],
        # a read whose epoch is not known
        [{}, {}, {"epoch": None}],
    ],
)
def test_the_three_reads_must_share_the_epoch_and_the_app_in_front(policy, reads):
    eng, _ = after_tap(policy)
    observations = [failed(**r) for r in reads]
    assert isinstance(eng.next(observations[0]), Reread)
    assert isinstance(eng.next(observations[1]), Reread)
    assert eng.next(observations[2]) == Stop(DUMP_FAILED_REPEATEDLY)


def test_the_epoch_of_a_streak_is_any_int_the_driver_gives():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng, epoch=7) == Relaunch()


def test_a_readable_screen_in_between_starts_the_count_again():
    eng, _ = after_tap(RELAUNCH)
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    action = eng.next(on_screen(["Inner"], name="inner"))
    assert isinstance(action, Tap)
    assert eng.recheck(action, on_screen(["Inner"], name="inner"))
    eng.tap_sent(action)
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    assert eng.next(failed()) == Relaunch()


def test_the_limits_come_first():
    eng = started(policy=RELAUNCH)
    press(eng, on_screen(["Open", "Other"]))
    deadline = 30 * 60.0
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    assert eng.next(failed(now=deadline)) == Stop("max_duration")


# -- the tap that led there ----------------------------------------------------------


def test_the_row_that_led_to_the_unreadable_screen_is_skipped_once_and_not_pressed():
    eng, tap = after_tap(RELAUNCH, labels=("Open", "Other"))
    assert streak(eng) == Relaunch()
    marks = [s for s in eng.records.skipped if s.reasons == (UNREADABLE_NEXT_SCREEN,)]
    assert [(m.screen_id, m.fingerprint) for m in marks] == [
        (tap.screen_id, tap.fingerprint)
    ]
    # back on the root, the row is not pressed again
    assert back_to_the_root(eng).fingerprint != tap.fingerprint
    # the same activity with another screen id (a row was added): the row is
    # not pressed there either, and no second record is made
    grown = on_screen(["Open", "Other", "New"], now=5.0)
    assert grown.screen.screen_id != tap.screen_id
    pressed = []
    observation = grown
    for _ in range(3):
        action = eng.next(observation)
        if not isinstance(action, Tap):
            break
        pressed.append(action.fingerprint)
        assert eng.recheck(action, observation)
        eng.tap_sent(action)
    assert tap.fingerprint not in pressed
    assert pressed  # the other rows were pressed
    again = [s for s in eng.records.skipped if s.reasons == (UNREADABLE_NEXT_SCREEN,)]
    assert again == marks


def test_the_mark_is_by_fingerprint_so_the_same_row_elsewhere_is_refused_too():
    # The safe side of keying by the fingerprint alone: the same row on
    # another activity (or a read without an activity) is not pressed either.
    eng, tap = after_tap(RELAUNCH, labels=("Open", "Other"))
    assert streak(eng) == Relaunch()
    back_to_the_root(eng)
    other = on_screen(["Open", "Other"], name="elsewhere", now=5.0)
    action = eng.next(other)
    assert isinstance(action, Tap)
    assert action.screen_id != tap.screen_id
    assert action.fingerprint != tap.fingerprint


def test_a_screen_that_became_unreadable_without_a_tap_marks_no_row():
    eng = started(policy=RELAUNCH)
    assert streak(eng) == Relaunch()  # the launch led there
    assert not [s for s in eng.records.skipped if UNREADABLE_NEXT_SCREEN in s.reasons]


def test_a_row_that_led_to_an_unreadable_screen_is_never_replayed():
    eng = started(policy=RELAUNCH)
    main = on_screen(["Open", "Other"])
    sub = on_screen(["A", "B"], name="sub", now=1.0)
    open_tap = press(eng, main)
    a_tap = press(eng, sub)
    assert a_tap.screen_id == sub.screen.screen_id
    # A leads to another app: the app is restarted, and sub still has B
    assert eng.next(off_screen(now=2.0)) == Relaunch()
    replay = eng.next(on_screen(["Open", "Other"], now=3.0))
    assert isinstance(replay, Tap)
    assert eng.is_replay(replay)
    assert replay.fingerprint == open_tap.fingerprint
    assert eng.recheck(replay, on_screen(["Open", "Other"], now=3.0))
    eng.tap_sent(replay)
    # this time Open leads to a screen that cannot be read
    assert streak(eng, now=4.0) == Relaunch()
    after = eng.next(on_screen(["Open", "Other"], now=5.0))
    assert not (isinstance(after, Tap) and after.fingerprint == open_tap.fingerprint)


def _marks(eng):
    return [
        s.fingerprint
        for s in eng.records.skipped
        if s.reasons == (UNREADABLE_NEXT_SCREEN,)
    ]


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_a_withdrawn_recovery_keeps_the_mark_and_does_not_count_again(policy):
    eng, tap = after_tap(policy)
    action = streak(eng)
    assert isinstance(action, Back | Relaunch)
    eng.withdraw(action)  # the device had to be proven again
    assert eng.records.actions_sent == 2  # nothing counted
    assert _marks(eng) == [tap.fingerprint]  # the mark stays
    # the reads before the reconnect do not count again: the next failed
    # read, even a clean one at the new epoch, stops the run as before
    assert eng.next(failed(epoch=1)) == Stop(DUMP_FAILED_REPEATEDLY)


def test_after_a_withdrawn_recovery_the_row_is_not_pressed_on_another_screen_id():
    eng, tap = after_tap(RELAUNCH)
    eng.withdraw(streak(eng))
    # the device came back on the same activity with one more row: another
    # screen id, where the row is not tried yet
    grown = on_screen(["Open", "Other", "New"], now=5.0)
    assert grown.screen.screen_id != tap.screen_id
    pressed = []
    observation = grown
    for _ in range(4):
        action = eng.next(observation)
        if not isinstance(action, Tap):
            break
        pressed.append(action.fingerprint)
        assert eng.recheck(action, observation)
        eng.tap_sent(action)
    assert pressed
    assert tap.fingerprint not in pressed
    assert _marks(eng) == [tap.fingerprint]


def test_after_a_withdrawn_recovery_the_row_is_not_replayed():
    eng = started(policy=RELAUNCH)
    main = on_screen(["Open", "Other"])
    sub = on_screen(["A", "B"], name="sub", now=1.0)
    open_tap = press(eng, main)
    press(eng, sub)
    assert eng.next(off_screen(now=2.0)) == Relaunch()
    replay = eng.next(on_screen(["Open", "Other"], now=3.0))
    assert isinstance(replay, Tap)
    assert eng.is_replay(replay)
    assert eng.recheck(replay, on_screen(["Open", "Other"], now=3.0))
    eng.tap_sent(replay)
    eng.withdraw(streak(eng, now=4.0))  # the recovery is taken back
    # the device came back on another app: a relaunch, and the route down to
    # sub (through Open, on the same screen id) is not replayed
    assert eng.next(off_screen(now=5.0)) == Relaunch()
    after = eng.next(on_screen(["Open", "Other"], now=6.0))
    assert not (isinstance(after, Tap) and after.fingerprint == open_tap.fingerprint)


# -- the switch-row watch -------------------------------------------------------------


# -- a shared receiver, and the scroll block, survive a withdrawn recovery ------------


def _parent_and_child(*, extra_row=False):
    """A screen with a clickable parent whose clickable child takes the same
    point (160, 80): two elements, one receiver."""
    from tests.crawl.helpers import DISPLAY, make_screen
    from uiprobe.model import Bounds, Element

    base = make_screen([])
    parent = Element(
        "e2",
        "e1",
        "android.widget.LinearLayout",
        Bounds(40, 60, 280, 100),
        text="Open",
        resource_id=f"{PKG}:id/row",
        package=PKG,
        flags=("clickable",),
    )
    child = Element(
        "e3",
        "e2",
        "android.widget.Button",
        Bounds(100, 65, 220, 95),
        text="Go",
        resource_id=f"{PKG}:id/go",
        package=PKG,
        flags=("clickable",),
    )
    elements = [*base.elements, parent, child]
    if extra_row:
        elements.append(
            Element(
                "e4",
                "e1",
                "android.widget.Button",
                Bounds(40, 300, 280, 340),
                text="Later",
                resource_id=f"{PKG}:id/later",
                package=PKG,
                flags=("clickable",),
            )
        )
    assert base.display == DISPLAY
    return replace(base, elements=tuple(elements))


def _taps(eng, observation, count=4):
    pressed = []
    for _ in range(count):
        action = eng.next(observation)
        if not isinstance(action, Tap):
            break
        pressed.append(action)
        assert eng.recheck(action, observation)
        eng.tap_sent(action)
    return pressed


@pytest.mark.parametrize("withdrawn", [False, True])
@pytest.mark.parametrize("extra_row", [False, True], ids=["same_id", "new_id"])
def test_a_tap_that_reaches_the_same_receiver_is_not_sent_again(withdrawn, extra_row):
    eng = started(policy=RELAUNCH)
    screen = _parent_and_child()
    first = eng.next(Observation(screen, PKG, keyboard_shown=False, now=0.0))
    assert isinstance(first, Tap)
    assert first.point == (160, 80)
    observation = Observation(screen, PKG, keyboard_shown=False, now=0.0)
    assert eng.recheck(first, observation)
    eng.tap_sent(first)
    action = streak(eng, now=1.0)
    assert action == Relaunch()
    if withdrawn:
        eng.withdraw(action)
    again = _parent_and_child(extra_row=extra_row)
    if extra_row:
        assert again.screen_id != screen.screen_id
    pressed = _taps(eng, Observation(again, PKG, keyboard_shown=False, now=5.0))
    # the other element at (160, 80) is not pressed: it reaches the same view
    assert all(t.point != (160, 80) for t in pressed)
    assert all(t.fingerprint != first.fingerprint for t in pressed)
    if extra_row:
        assert [t.point for t in pressed] == [(160, 320)]


def _until_not_a_tap(eng, observation):
    for _ in range(10):
        action = eng.next(observation)
        if not isinstance(action, Tap):
            return action
        assert eng.recheck(action, observation)
        eng.tap_sent(action)
    msg = "only taps"
    raise AssertionError(msg)


@pytest.mark.parametrize("withdrawn", [False, True])
def test_the_scroll_that_led_there_is_not_repeated(withdrawn):
    from tests.crawl.test_scroll import list_screen, policy_on

    def read(labels, now):
        return Observation(list_screen(labels), PKG, keyboard_shown=False, now=now)

    eng = started(policy=policy_on(on_unreadable_screen="relaunch"))
    scroll = _until_not_a_tap(eng, read(["Row 01"], 0.0))
    assert isinstance(scroll, Scroll)
    assert eng.recheck(scroll, read(["Row 01"], 0.0))
    eng.scroll_sent(scroll)
    action = streak(eng, now=1.0)
    assert action == Relaunch()
    if withdrawn:
        eng.withdraw(action)
    # the same list comes back readable with its next row: the row is
    # pressed, and the wheel is not turned on that list again
    after = _until_not_a_tap(eng, read(["Row 01", "Row 02"], 5.0))
    assert not isinstance(after, Scroll)


# -- the element that received the tap, the window of a streak, the depth -----------


def _moved_child(top):
    """`_parent_and_child`, with the child moved down to start at `top` (out of
    the parent's rectangle); its fingerprint stays the same."""
    from uiprobe.model import Bounds

    screen = _parent_and_child()
    elements = tuple(
        replace(e, bounds=Bounds(100, top, 220, top + 30)) if e.id == "e3" else e
        for e in screen.elements
    )
    return replace(screen, elements=elements)


@pytest.mark.parametrize("withdrawn", [False, True])
def test_the_element_that_received_the_tap_is_not_tapped_after_it_moved(withdrawn):
    eng = started(policy=RELAUNCH)
    screen = _parent_and_child()
    observation = Observation(screen, PKG, keyboard_shown=False, now=0.0)
    first = eng.next(observation)
    assert isinstance(first, Tap)
    assert first.point == (160, 80)  # the parent, whose child receives it
    assert eng.recheck(first, observation)
    eng.tap_sent(first)
    action = streak(eng, now=1.0)
    assert action == Relaunch()
    if withdrawn:
        eng.withdraw(action)
    moved = _moved_child(165)
    assert moved.screen_id == screen.screen_id  # the layout shift keeps the id
    pressed = _taps(eng, Observation(moved, PKG, keyboard_shown=False, now=5.0))
    assert all(t.point != (160, 180) for t in pressed)
    assert pressed == []  # the parent and the child are both marked


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_a_streak_ends_when_the_window_changes(policy):
    eng, _ = after_tap(policy)

    def read(window):
        return Observation(
            None,
            PKG,
            keyboard_shown=False,
            now=0.0,
            reads_intact=True,
            epoch=0,
            window=window,
        )

    assert isinstance(eng.next(read("Browse")), Reread)
    assert isinstance(eng.next(read("Browse")), Reread)
    assert eng.next(read("Detail")) == Stop(DUMP_FAILED_REPEATEDLY)


def test_a_recovery_relaunch_that_lands_on_the_start_screen_makes_it_the_root():
    eng, tap = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()
    action = back_to_the_root(eng)
    assert action.fingerprint != tap.fingerprint
    assert eng.depth == 1


def _rerendered(*, child_at=165, parent_text="Opened"):
    """`_parent_and_child` after a re-render: the parent got another label (so
    another fingerprint) and moved down, and the child moved with it."""
    from uiprobe.model import Bounds

    screen = _parent_and_child()
    elements = []
    for e in screen.elements:
        if e.id == "e2":
            e = replace(e, text=parent_text, bounds=Bounds(40, 160, 280, 200))
        elif e.id == "e3":
            e = replace(e, bounds=Bounds(100, child_at, 220, child_at + 30))
        elements.append(e)
    return replace(screen, elements=tuple(elements))


def _recovered():
    """An engine whose tap on the parent at (160, 80), received by the child,
    led to a screen that could not be read; the app was restarted."""
    eng = started(policy=RELAUNCH)
    screen = _parent_and_child()
    observation = Observation(screen, PKG, keyboard_shown=False, now=0.0)
    first = eng.next(observation)
    assert isinstance(first, Tap)
    assert eng.recheck(first, observation)
    eng.tap_sent(first)
    assert streak(eng, now=1.0) == Relaunch()
    return eng, first


def test_a_renamed_parent_whose_point_reaches_the_marked_child_is_not_planned():
    eng, _ = _recovered()
    again = _rerendered()
    # the renamed parent is a new row, and its point (160, 180) lies outside
    # the old rectangle, but the element there is the marked child
    pressed = _taps(eng, Observation(again, PKG, keyboard_shown=False, now=5.0))
    assert all(t.point != (160, 180) for t in pressed)
    assert pressed == []
    marks = [s for s in eng.records.skipped if s.reasons == (UNREADABLE_NEXT_SCREEN,)]
    assert len(marks) == 2  # the first tap's row, and the renamed parent


def _with_later(screen, child=None):
    """`screen` with a "Later" button at (40, 300, 280, 340) and, when given,
    the child moved to the rectangle `child` (still the parent's child)."""
    from uiprobe.model import Bounds, Element

    elements = [
        replace(e, bounds=Bounds(*child)) if child and e.id == "e3" else e
        for e in screen.elements
    ]
    elements.append(
        Element(
            "e4",
            "e1",
            "android.widget.Button",
            Bounds(40, 300, 280, 340),
            text="Later",
            resource_id=f"{PKG}:id/later",
            package=PKG,
            flags=("clickable",),
        )
    )
    return replace(screen, elements=tuple(elements))


def test_a_tap_whose_receiver_became_the_marked_child_is_refused_at_its_recheck():
    eng, _ = _recovered()
    planned_on = _with_later(_rerendered())
    observation = Observation(planned_on, PKG, keyboard_shown=False, now=5.0)
    tap = eng.next(observation)
    assert isinstance(tap, Tap)
    assert tap.point == (160, 320)  # Later; the renamed parent was refused
    # the re-check reads the marked child moved under Later's point
    fresh = _with_later(_rerendered(), child=(100, 305, 220, 335))
    assert not eng.recheck(tap, Observation(fresh, PKG, keyboard_shown=False, now=5.1))
    assert eng.actions_sent == 3  # the launch, the first tap, the relaunch


# -- every receiver at the point, the list as itself, the cap, the window ------------


def _front_and_behind(*, shift=0, wrap=False):
    """A row with a deeper button inside it and a front button drawn over both
    (a later sibling of the row): a tap at (160, 80) may reach any of them.
    `shift` moves the front button down; `wrap` puts it in a new layout."""
    from uiprobe.model import Bounds, Element

    base = _parent_and_child()
    front_parent = "w1" if wrap else "e1"
    elements = list(base.elements)
    if wrap:
        elements.append(
            Element(
                "w1",
                "e1",
                "android.widget.LinearLayout",
                Bounds(0, 0, 320, 640),
                package=PKG,
            )
        )
    elements.append(
        Element(
            "e9",
            front_parent,
            "android.widget.Button",
            Bounds(150, 60 + shift, 240, 100 + shift),
            text="Front",
            resource_id=f"{PKG}:id/front",
            package=PKG,
            flags=("clickable",),
        )
    )
    return replace(base, elements=tuple(elements))


@pytest.mark.parametrize("wrap", [False, True], ids=["moved", "moved_and_wrapped"])
def test_every_element_that_may_have_received_the_tap_is_marked(wrap):
    eng = started(policy=RELAUNCH)
    screen = _front_and_behind()
    observation = Observation(screen, PKG, keyboard_shown=False, now=0.0)
    first = eng.next(observation)
    assert isinstance(first, Tap)
    assert first.point == (195, 80)  # the front button; the row is covered
    assert eng.recheck(first, observation)
    eng.tap_sent(first)
    assert streak(eng, now=1.0) == Relaunch()
    # every clickable element whose bounds held (195, 80) is marked, front
    # and behind: the front button, the row and the button inside the row
    from uiprobe.crawl import fingerprint_of

    held = [
        e
        for e in screen.elements
        if "clickable" in e.flags
        and e.bounds.left <= 195 <= e.bounds.right
        and e.bounds.top <= 80 <= e.bounds.bottom
    ]
    assert {e.id for e in held} == {"e2", "e3", "e9"}
    assert {fingerprint_of(screen, e) for e in held} <= eng._unreadable_next
    assert len(eng._unreadable_labels) == 3
    # after the restart the front button sits 100 px lower (and, wrapped, has
    # another fingerprint: its label key is the same); it is not pressed
    moved = _front_and_behind(shift=100, wrap=wrap)
    pressed = _taps(eng, Observation(moved, PKG, keyboard_shown=False, now=5.0))
    assert (195, 180) not in [t.point for t in pressed]
    assert pressed == []


def test_a_read_without_a_window_never_counts():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng, window=None) == Stop(DUMP_FAILED_REPEATEDLY)


def test_the_recovery_cap_holds_for_the_whole_run_also_after_a_scroll():
    from tests.crawl.test_scroll import list_screen, policy_on

    eng = started(policy=policy_on(on_unreadable_screen="relaunch"))
    for _ in range(3):
        assert streak(eng) == Relaunch()  # the app never shows a screen
    # then it does: a list, which is scrolled (a sent scroll resets the count
    # of relaunches in a row, as on main)
    read = Observation(list_screen([]), PKG, keyboard_shown=False, now=1.0)
    scroll = eng.next(read)
    assert isinstance(scroll, Scroll)
    assert eng.recheck(scroll, read)
    eng.scroll_sent(scroll)
    # a fourth screen that cannot be read: the run stops as without the setting
    assert streak(eng, now=2.0) == Stop(DUMP_FAILED_REPEATEDLY)
    assert eng.recovery_cap_reached
    assert sum(t.from_unreadable for t in eng.records.transitions) == 3


def test_ordinary_relaunches_keep_their_own_budget():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()  # one recovery
    assert not eng.recovery_cap_reached
    # screens of another app still get the 3 relaunches in a row of main
    landing = on_screen(["Open", "Other"], now=1.0)
    tap = eng.next(landing)
    assert isinstance(tap, Tap)
    assert eng.recheck(tap, landing)
    eng.tap_sent(tap)
    actions = [eng.next(off_screen(now=2.0 + n)) for n in range(4)]
    assert actions == [Relaunch(), Relaunch(), Relaunch(), Stop(RELAUNCH_LIMIT)]


def _wrapped_list(labels, *, activity=True):
    """`list_screen` with a new layout around the list, and maybe no activity
    read."""
    from tests.crawl.test_scroll import list_screen
    from uiprobe.model import Bounds, Element

    screen = list_screen(labels)
    elements = [replace(e, parent="w1") if e.id == "e2" else e for e in screen.elements]
    elements.insert(
        1,
        Element(
            "w1",
            "e1",
            "android.widget.LinearLayout",
            Bounds(0, 0, 320, 640),
            package=PKG,
        ),
    )
    return replace(
        screen,
        elements=tuple(elements),
        activity=screen.activity if activity else None,
    )


@pytest.mark.parametrize("change", ["wrapper", "no_activity", "both"])
def test_the_list_that_led_there_is_not_scrolled_again_in_another_shape(change):
    from tests.crawl.test_scroll import list_screen, policy_on

    eng = started(policy=policy_on(on_unreadable_screen="relaunch"))
    first = Observation(list_screen(["Row 01"]), PKG, keyboard_shown=False, now=0.0)
    scroll = _until_not_a_tap(eng, first)
    assert isinstance(scroll, Scroll)
    assert eng.recheck(scroll, first)
    eng.scroll_sent(scroll)
    assert streak(eng, now=1.0) == Relaunch()
    if change == "wrapper":
        again = _wrapped_list(["Row 01"])
    elif change == "no_activity":
        again = replace(list_screen(["Row 01"]), activity=None)
    else:
        again = _wrapped_list(["Row 01"], activity=False)
    after = _until_not_a_tap(
        eng, Observation(again, PKG, keyboard_shown=False, now=5.0)
    )
    assert not isinstance(after, Scroll)
