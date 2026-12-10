"""The engine on a screen that cannot be read (``Policy.on_unreadable_screen``).

Three failed dumps in a row that are one clean streak (each read clean,
`Observation.reads_intact`, at the same `Observation.epoch` and
`Observation.window`, with the app itself in front) let "relaunch" restart the
app once, after which the run ends (``unreadable_restarted``). "stop", the
default, ends the run as it always did, and so does every other streak.
"back" is not a value.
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
    UNREADABLE_RESTARTED,
    Observation,
    Relaunch,
    Reread,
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
    # the third read is the trigger: the two before only asked for a re-read;
    # whatever comes after the restart, the run ends there
    last = eng.next(on_screen(["Open", "Other"], now=5.0))
    assert last == Stop(UNREADABLE_RESTARTED)
    assert eng.next(on_screen(["Open", "Other"], now=6.0)) == last
    transitions = eng.records.transitions
    tap, relaunch = transitions[-2], transitions[-1]
    assert tap.kind == "tap"
    assert tap.dump_failed
    assert not tap.from_unreadable
    assert relaunch.kind == "relaunch"
    assert relaunch.from_unreadable
    assert relaunch.from_screen_id is None


@pytest.mark.parametrize(
    "landing",
    ["unreadable", "readable", "other_app"],
)
def test_the_run_ends_after_the_one_restart_whatever_comes_next(landing):
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng) == Relaunch()
    if landing == "unreadable":
        after = failed(now=5.0)
    elif landing == "readable":
        after = on_screen(["Open", "Other"], now=5.0)
    else:
        after = off_screen(now=5.0)
    assert eng.next(after) == Stop(UNREADABLE_RESTARTED)
    # exactly one restart was sent for the screen that could not be read
    assert sum(t.from_unreadable for t in eng.records.transitions) == 1
    assert eng.records.actions_sent == 3  # the launch, the tap, the restart


def test_the_relaunch_limit_still_comes_first():
    # three relaunches in a row without a sent tap were made already
    eng, _ = after_tap(RELAUNCH)
    for n in range(MAX_RELAUNCHES):
        assert eng.next(off_screen(now=1.0 + n)) == Relaunch()
    assert streak(eng, now=5.0) == Stop(RELAUNCH_LIMIT)


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_a_withdrawn_restart_ends_the_run_as_without_the_setting(policy):
    eng, _ = after_tap(policy)
    action = streak(eng)
    assert action == Relaunch()
    eng.withdraw(action)  # the device had to be proven again
    assert eng.records.actions_sent == 2  # nothing counted
    # whatever the next read shows, nothing more is sent
    assert eng.next(on_screen(["Open", "Other"], now=5.0)) == Stop(
        DUMP_FAILED_REPEATEDLY
    )


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize("front", [OTHER, LAUNCHER, "com.example.helper"])
def test_another_app_in_front_keeps_the_stop(policy, front):
    # only the app itself in front counts, a package of also_target included
    eng, _ = after_tap(replace(policy, also_target=("com.example.helper",)))
    assert streak(eng, fg=front) == Stop(DUMP_FAILED_REPEATEDLY)


# -- the clean streak -------------------------------------------------------------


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


# -- the window of a streak -------------------------------------------------------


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


def test_a_read_without_a_window_never_counts():
    eng, _ = after_tap(RELAUNCH)
    assert streak(eng, window=None) == Stop(DUMP_FAILED_REPEATEDLY)
