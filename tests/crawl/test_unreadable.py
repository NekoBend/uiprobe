"""The engine on a screen that cannot be read (``Policy.on_unreadable_screen``).

Three clean failed dumps in a row (`Observation.reads_intact`) with the
foreground known let "relaunch" restart the app and "back" press BACK when the
app itself is in front with the keyboard known to be hidden (else restart).
"stop", the default, ends the run as it always did.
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
    Stop,
    Tap,
)
from uiprobe.guards import Policy

STOP = Policy()
RELAUNCH = Policy(on_unreadable_screen="relaunch")
BACK = Policy(on_unreadable_screen="back")


def failed(*, now=0.0, fg=PKG, keyboard=False, intact=True):
    """A failed dump: no screen, the foreground and keyboard as given."""
    return Observation(None, fg, keyboard, now, reads_intact=intact)


def streak(eng, last=None, **kw):
    """Two failed dumps that ask for a re-read, then `last` (a third failed
    dump by default); returns what the engine does after the third."""
    assert isinstance(eng.next(failed(**kw)), Reread)
    assert isinstance(eng.next(failed(**kw)), Reread)
    return eng.next(failed(**kw) if last is None else last)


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


def test_relaunch_also_restarts_from_a_screen_of_another_app():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng, fg=OTHER) == Relaunch()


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


@pytest.mark.parametrize(
    "case",
    ["keyboard_shown", "keyboard_unknown", "other_app", "also_target", "no_window"],
)
def test_back_falls_back_to_a_relaunch_when_a_blind_back_cannot_be_decided(case):
    also = "com.example.helper"
    policy = BACK
    kw: dict[str, object] = {}
    if case == "keyboard_shown":
        kw["keyboard"] = True
    elif case == "keyboard_unknown":
        kw["keyboard"] = None
    elif case == "other_app":
        kw["fg"] = OTHER
    elif case == "also_target":
        policy = replace(BACK, also_target=(also,))
        kw["fg"] = also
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


def test_back_presses_at_most_back_limit_times_in_a_row_then_restarts():
    eng, _ = after_tap(BACK)
    actions = [streak(eng) for _ in range(BACK_LIMIT + 1)]
    assert actions == [Back()] * BACK_LIMIT + [Relaunch()]
    # the relaunch resets the count: BACK again, and the relaunches stay
    # limited as for every relaunch
    seen_actions = [streak(eng) for _ in range(9)]
    assert seen_actions[-1] == Stop(RELAUNCH_LIMIT)
    assert seen_actions.count(Relaunch()) == MAX_RELAUNCHES - 1
    assert eng.records.actions_sent <= 2 + 4 * BACK_LIMIT + MAX_RELAUNCHES


def test_the_blind_back_shares_the_back_count_with_backs_on_other_apps():
    policy = replace(BACK, back_on_other_screens=True)
    eng, _ = after_tap(policy)
    # the tap led to another app: one BACK there
    assert eng.next(off_screen(package=LAUNCHER)) == Back()
    # then the app's own screen cannot be read: one more BACK reaches the limit
    assert streak(eng) == Back()
    assert streak(eng) == Relaunch()


def test_a_readable_target_screen_resets_the_back_count():
    eng, _ = after_tap(BACK)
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


def test_the_same_row_on_another_activity_is_still_pressed():
    eng, tap = after_tap(RELAUNCH, labels=("Open",))
    assert streak(eng) == Relaunch()
    other = on_screen(["Open"], name="elsewhere", now=5.0)
    action = eng.next(other)
    assert isinstance(action, Tap)
    assert action.screen_id != tap.screen_id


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


def test_withdraw_puts_the_counts_and_marks_back():
    eng, tap = after_tap(BACK)
    assert isinstance(eng.next(failed()), Reread)
    assert isinstance(eng.next(failed()), Reread)
    third = failed()
    action = eng.next(third)
    assert action == Back()
    eng.withdraw(action)
    assert not [s for s in eng.records.skipped if UNREADABLE_NEXT_SCREEN in s.reasons]
    assert eng.records.actions_sent == 2
    # the same read decides the same again
    assert eng.next(third) == Back()
    assert [
        s.fingerprint
        for s in eng.records.skipped
        if s.reasons == (UNREADABLE_NEXT_SCREEN,)
    ] == [tap.fingerprint]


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
    assert streak(eng, now=0.5, fg=ROW_PKG) == Back()
    # the landing of that BACK is the same page, unchanged: without the rule
    # it would count as proof that the switch did not change
    eng.next(read(2.0))
    eng.next(read(4.0))
    (found,) = eng.row_part_results
    assert (found.toggled, found.reason) == ("unknown", "a screen could not be read")
    assert eng.row_parts_stopped


def test_a_screen_of_the_launcher_does_not_count_as_the_app():
    eng, _ = after_tap(BACK)
    assert streak(eng, fg=LAUNCHER) == Relaunch()
