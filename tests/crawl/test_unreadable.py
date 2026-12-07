"""The engine on a screen that cannot be read (``Policy.on_unreadable_screen``).

Three failed dumps in a row that are one clean streak (each read clean,
`Observation.reads_intact`, at the same `Observation.epoch`, with the app
itself in front) let "relaunch" restart the app and "back" press BACK when the
keyboard is known to be hidden (else restart). "stop", the default, ends the
run as it always did, and so does every other streak.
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
from tests.switch_row_screens import PKG as ROW_PKG
from tests.switch_row_screens import page
from uiprobe.crawl import (
    BACK_LIMIT,
    DUMP_FAILED_REPEATEDLY,
    MAX_RELAUNCHES,
    RELAUNCH_LIMIT,
    UNREADABLE_NEXT_SCREEN,
    Back,
    CrawlEngine,
    Limits,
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
BACK = Policy(on_unreadable_screen="back")


def failed(*, now=0.0, fg=PKG, keyboard=False, intact=True, epoch=0):
    """A failed dump: no screen, the foreground, keyboard and epoch as given."""
    return Observation(
        None,
        fg,
        keyboard_shown=keyboard,
        now=now,
        reads_intact=intact,
        epoch=epoch if intact else None,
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
    for value in ("stop", "relaunch", "back"):
        assert Policy(on_unreadable_screen=value).on_unreadable_screen == value
    with pytest.raises(ValueError, match="on_unreadable_screen"):
        Policy(on_unreadable_screen="home")
    with pytest.raises(TypeError, match="on_unreadable_screen"):
        Policy(on_unreadable_screen=None)  # ty: ignore[invalid-argument-type]
    # a copy with added deny words keeps it
    assert BACK.with_deny_words(["x"]).on_unreadable_screen == "back"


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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
def test_without_the_flag_every_mode_stops_as_before(policy):
    # a caller of the public engine that never sets reads_intact sees no change
    eng, _ = after_tap(policy)
    assert streak(eng, intact=False) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [STOP, RELAUNCH, BACK])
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


def test_relaunch_stops_at_the_relaunch_limit_when_the_app_stays_unreadable():
    eng, _ = after_tap(RELAUNCH)
    for _ in range(MAX_RELAUNCHES):
        assert streak(eng) == Relaunch()
    assert streak(eng) == Stop(RELAUNCH_LIMIT)


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


def test_back_presses_back_when_the_app_is_in_front_without_a_keyboard():
    eng, _ = after_tap(BACK)
    assert streak(eng) == Back()
    eng.next(on_screen(["Open", "Other"], now=5.0))
    back = eng.records.transitions[-1]
    assert (back.kind, back.from_screen_id, back.from_unreadable) == (
        "back",
        None,
        True,
    )
    # a BACK on a screen nobody read is not navigation: the path is unchanged
    assert eng.depth == 1


@pytest.mark.parametrize("case", ["keyboard_shown", "keyboard_unknown", "no_window"])
def test_back_falls_back_to_a_relaunch_when_a_blind_back_cannot_be_decided(case):
    policy = BACK
    kw: dict[str, object] = {}
    if case == "keyboard_shown":
        kw["keyboard"] = True
    elif case == "keyboard_unknown":
        kw["keyboard"] = None
    else:
        # without the tap window check the app's uid is never read, so the
        # window that would take the BACK cannot be proven to be the app's
        policy = replace(BACK, check_tap_window=False)
    eng, _ = after_tap(policy)
    assert streak(eng, **kw) == Relaunch()
    eng.next(on_screen(["Open", "Other"], now=5.0))
    assert eng.records.transitions[-1].from_unreadable


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
def test_an_unknown_foreground_keeps_the_stop(policy):
    eng, _ = after_tap(policy)
    assert streak(eng, fg=None) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
@pytest.mark.parametrize("unclean", [0, 1, 2])
def test_one_unclean_failure_among_the_three_keeps_the_stop(policy, unclean):
    eng, _ = after_tap(policy)
    reads = [failed(intact=n != unclean) for n in range(3)]
    assert isinstance(eng.next(reads[0]), Reread)
    assert isinstance(eng.next(reads[1]), Reread)
    assert eng.next(reads[2]) == Stop(DUMP_FAILED_REPEATEDLY)


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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
    eng, _ = after_tap(BACK)
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    action = eng.next(on_screen(["Inner"], name="inner"))
    assert isinstance(action, Tap)
    assert eng.recheck(action, on_screen(["Inner"], name="inner"))
    eng.tap_sent(action)
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    assert eng.next(failed()) == Back()


def test_at_most_two_blind_backs_and_three_relaunches_without_a_readable_screen():
    eng, _ = after_tap(BACK)
    actions = [streak(eng) for _ in range(BACK_LIMIT + MAX_RELAUNCHES + 1)]
    # a relaunch does not reset the count of BACKs on screens nobody read
    assert actions == [
        *[Back()] * BACK_LIMIT,
        *[Relaunch()] * MAX_RELAUNCHES,
        Stop(RELAUNCH_LIMIT),
    ]
    # the launch, the tap, then 2 BACKs and 3 relaunches
    assert eng.records.actions_sent == 2 + BACK_LIMIT + MAX_RELAUNCHES


def test_the_blind_back_shares_the_back_count_with_backs_on_other_apps():
    policy = replace(BACK, back_on_other_screens=True)
    eng, _ = after_tap(policy)
    # the tap led to another app: one BACK there
    assert eng.next(off_screen(package=LAUNCHER)) == Back()
    # then the app's own screen cannot be read: one more BACK reaches the limit
    assert streak(eng) == Back()
    assert streak(eng) == Relaunch()


def test_only_a_readable_target_screen_resets_the_blind_back_count():
    eng, _ = after_tap(BACK)
    assert streak(eng) == Back()
    assert streak(eng) == Back()
    assert streak(eng) == Relaunch()
    # a screen of another app is no readable target screen
    assert eng.next(off_screen(now=1.0)) == Relaunch()
    assert streak(eng) == Relaunch()
    eng, _ = after_tap(BACK)
    assert streak(eng) == Back()
    assert streak(eng) == Back()
    tap = eng.next(on_screen(["Open", "Other"], now=1.0))
    assert isinstance(tap, Tap)
    assert eng.recheck(tap, on_screen(["Open", "Other"], now=1.0))
    eng.tap_sent(tap)
    assert streak(eng) == Back()
    assert streak(eng) == Back()


def test_the_limits_come_first():
    eng = started(policy=BACK)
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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


def test_a_blind_back_ends_an_open_row_part_watch_as_unknown():
    policy = Policy(press_row_part_of_switch_rows=True, on_unreadable_screen="back")
    screen = page(("samsung", "Wi-Fi", False))
    eng = CrawlEngine(ROW_PKG, policy, Limits(), started_at=0.0)
    eng.start()

    def read(now):
        return Observation(screen, ROW_PKG, keyboard_shown=False, now=now)

    tap = eng.next(read(0.0))
    assert isinstance(tap, Tap)
    assert eng.is_row_part(tap)
    assert eng.recheck(tap, read(0.1))
    eng.tap_sent(tap)
    action = streak(eng, now=0.5, fg=ROW_PKG)
    assert action == Back()
    # the landing of that BACK is the same page, unchanged: without the rule
    # it would count as proof that the switch did not change
    eng.next(read(2.0))
    eng.next(read(4.0))
    (found,) = eng.row_part_results
    assert (found.toggled, found.reason) == ("unknown", "a screen could not be read")
    assert eng.row_parts_stopped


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
    if extra_row and withdrawn:
        assert [t.point for t in pressed] == [(160, 320)]
    elif extra_row:
        # after the relaunch the app is not on its start screen: the place of
        # this screen is not known, so it counts as at the depth limit
        assert pressed == []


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


def test_a_readable_screen_of_a_listed_package_does_not_refill_the_blind_backs():
    helper = "com.example.helper"
    eng, _ = after_tap(replace(BACK, also_target=(helper,)))
    assert streak(eng) == Back()
    assert streak(eng) == Back()
    listed = on_screen(["Elsewhere"], name="helper", package=helper, now=1.0)
    listed = Observation(listed.screen, helper, keyboard_shown=False, now=1.0)
    action = eng.next(listed)  # a readable target screen, not the app's own
    assert not isinstance(action, Stop)
    if isinstance(action, Tap):
        assert eng.recheck(action, listed)
        eng.tap_sent(action)
    # the app's own screen is unreadable again: no third BACK
    assert streak(eng) == Relaunch()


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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


def test_a_landing_whose_place_is_unknown_is_not_pressed_beyond_the_depth():
    # --depth 2: the app starts with an overlay nobody can read over its
    # second page; the BACK dismisses it and shows that page, which must not
    # become the root (it would be pressed one level too deep)
    eng = started(Limits(depth=2), policy=BACK)
    assert streak(eng, now=1.0) == Back()
    page = on_screen(["Deeper"], name="page2", now=2.0)
    action = eng.next(page)
    assert not isinstance(action, Tap)
    assert eng.depth == 2  # at the limit, not the root
    assert eng.start_screen_id is None


def test_a_recovery_relaunch_that_lands_on_the_start_screen_makes_it_the_root():
    eng, tap = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()
    action = back_to_the_root(eng)
    assert action.fingerprint != tap.fingerprint
    assert eng.depth == 1


def test_a_known_depth_is_used_for_a_landing_after_a_recovery():
    eng = started(Limits(depth=4), policy=RELAUNCH)
    press(eng, on_screen(["Open", "Other"]))
    sub = on_screen(["A", "B"], name="sub", now=1.0)
    press(eng, sub)  # sub is known at depth 2
    assert streak(eng, now=2.0) == Relaunch()
    action = eng.next(on_screen(["A", "B"], name="sub", now=3.0))
    assert isinstance(action, Tap)  # depth 2 of 4: B is pressed
    assert eng.depth == 2
