"""Tests of the activity record form an API 33 emulator prints.

An Android 13 (API 33) emulator closes the record before the task number and
prints one more brace after it, in ``dumpsys window`` and in ``dumpsys
activity activities`` alike::

      mFocusedApp=ActivityRecord{65b459a u0 <pkg>/<cls>} t9}
        topResumedActivity=ActivityRecord{65b459a u0 <pkg>/<cls>} t9}
      ResumedActivity: ActivityRecord{65b459a u0 <pkg>/<cls>} t9}

Other API levels print the task inside the braces (``... <pkg>/<cls> t8}``).
The lines here are built from those three captured lines with a made-up hash.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

import pytest

from tests.adbwire.fake_adb_server import FakeAdbServer
from tests.fake_device import El, FakeAndroid, Screen
from tests.uicrawl.crawl_driver.helpers import SCREENS as CRAWL_SCREENS
from tests.uicrawl.crawl_driver.helpers import TRANSPORT, Clock, lines, run
from uicrawl import Device
from uiprobe.device.focus import (
    _ABSENT,
    _FOCUSED_APP_SOURCE,
    _RESUMED_SOURCE,
    _read_resumed_of_several,
    _read_source,
)

if TYPE_CHECKING:
    from pathlib import Path

SERIAL = "emulator-5554"
PACKAGE = "com.google.android.settings.intelligence"
ACTIVITY = ".modules.search.SearchActivity"
COMPONENT = (PACKAGE, ACTIVITY)
WINDOW = re.compile(r"^dumpsys window\Z")
ACTIVITIES = re.compile(r"^dumpsys activity activities\Z")


def api33(user: str = "u0", activity: str = ACTIVITY) -> str:
    """A record in the API 33 form: the task after the closing brace."""
    return f"ActivityRecord{{4c3b2a1 {user} {PACKAGE}/{activity}}} t9}}"


def usual(user: str = "u0", activity: str = ACTIVITY) -> str:
    """The same record in the form of the other API levels."""
    return f"ActivityRecord{{4c3b2a1 {user} {PACKAGE}/{activity} t9}}"


def focused(record: str) -> str:
    return f"  mFocusedApp={record}\n"


def top_resumed(record: str) -> str:
    return f"    topResumedActivity={record}\n"


def resumed(record: str) -> str:
    return f"  ResumedActivity: {record}\n"


def both_resumed(record: str) -> str:
    return top_resumed(record) + resumed(record)


# --- the reader, one source at a time ---


@pytest.mark.parametrize(
    ("text", "source"),
    [
        (focused(api33()), _FOCUSED_APP_SOURCE),
        (top_resumed(api33()), _RESUMED_SOURCE),
        (resumed(api33()), _RESUMED_SOURCE),
        (both_resumed(api33()), _RESUMED_SOURCE),
        (both_resumed(api33()).replace("\n", "\r\n"), _RESUMED_SOURCE),
    ],
    ids=["focused-app", "top-resumed", "resumed", "both-resumed", "crlf"],
)
def test_each_source_reads_the_api33_form(text, source):
    assert _read_source(text, source) == COMPONENT


def test_the_reading_of_several_displays_takes_the_api33_form():
    assert _read_resumed_of_several(both_resumed(api33())) == COMPONENT


@pytest.mark.parametrize("user", ["u0", "u10"])
@pytest.mark.parametrize(
    ("build", "source"),
    [
        (focused, _FOCUSED_APP_SOURCE),
        (top_resumed, _RESUMED_SOURCE),
        (resumed, _RESUMED_SOURCE),
        (both_resumed, _RESUMED_SOURCE),
    ],
)
def test_the_api33_form_reads_as_the_usual_form(build, source, user):
    assert _read_source(build(api33(user)), source) == _read_source(
        build(usual(user)), source
    )
    assert _read_resumed_of_several(both_resumed(api33(user))) == (
        _read_resumed_of_several(both_resumed(usual(user)))
    )


# What an API 34 emulator printed for the same screen, and two older forms.
USUAL_FORMS = [
    (focused(usual()), _FOCUSED_APP_SOURCE),
    (both_resumed(usual()), _RESUMED_SOURCE),
    (
        f"  mFocusedApp=AppWindowToken{{1 token=Token{{2 {usual()}}}}}\n",
        _FOCUSED_APP_SOURCE,
    ),
    (f"    mResumedActivity: {usual()}\n", _RESUMED_SOURCE),
]


@pytest.mark.parametrize(("text", "source"), USUAL_FORMS)
def test_the_usual_forms_still_read(text, source):
    assert _read_source(text, source) == COMPONENT


# Records close to the API 33 form that it does not have.
NEAR_MISSES = {
    "extra-brace": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t9}}}}",
    "no-last-brace": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t9",
    "two-braces-before": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}}}} t9}}",
    "no-task": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} }}",
    "no-task-number": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t}}",
    "two-spaces": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}}  t9}}",
    "no-space": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}}t9}}",
    "negative-task": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t-1}}",
    "word-after-task": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t9 f}}",
    "text-before-task": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} x t9}}",
    "text-after": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t9}} x",
    "upper-t": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} T9}}",
    "long-task": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY}}} t1234567890}}",
    "task-twice": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/{ACTIVITY} t9}} t9}}",
    "no-user": f"ActivityRecord{{4c3b2a1 {PACKAGE}/{ACTIVITY}}} t9}}",
    "no-class": f"ActivityRecord{{4c3b2a1 u0 {PACKAGE}/}} t9}}",
}


@pytest.mark.parametrize("record", NEAR_MISSES.values(), ids=NEAR_MISSES.keys())
@pytest.mark.parametrize(
    ("build", "source"),
    [
        (focused, _FOCUSED_APP_SOURCE),
        (top_resumed, _RESUMED_SOURCE),
        (resumed, _RESUMED_SOURCE),
    ],
    ids=["focused-app", "top-resumed", "resumed"],
)
def test_a_near_miss_alone_says_nothing(build, source, record):
    # As before this change: a lone line that is not a record is like null.
    assert _read_source(build(record), source) is _ABSENT


@pytest.mark.parametrize("record", NEAR_MISSES.values(), ids=NEAR_MISSES.keys())
def test_a_near_miss_beside_a_genuine_line_gives_none(record):
    assert _read_source(focused(api33()) + focused(record), _FOCUSED_APP_SOURCE) is None
    assert _read_source(resumed(api33()) + top_resumed(record), _RESUMED_SOURCE) is None
    assert _read_resumed_of_several(resumed(api33()) + top_resumed(record)) is None


def test_the_api33_form_inside_a_token_is_not_read():
    wrapped = f"  mFocusedApp=AppWindowToken{{1 token=Token{{2 {api33()}}}\n"
    assert _read_source(wrapped, _FOCUSED_APP_SOURCE) is _ABSENT
    assert _read_source(wrapped + focused(api33()), _FOCUSED_APP_SOURCE) is None


@pytest.mark.parametrize(
    "text",
    [
        top_resumed(api33()) + resumed(api33(activity=".Other")),
        top_resumed(api33(activity=".Other")) + resumed(api33()),
    ],
    ids=["resumed-differs", "top-differs"],
)
def test_api33_lines_that_disagree_give_none(text):
    assert _read_source(text, _RESUMED_SOURCE) is None
    assert _read_resumed_of_several(text) is None


def test_api33_focused_app_lines_that_disagree_give_none():
    text = focused(api33()) + focused(api33(activity=".Other"))
    assert _read_source(text, _FOCUSED_APP_SOURCE) is None


@pytest.mark.parametrize(
    ("text", "source"),
    [
        (focused(usual()) + focused(api33()), _FOCUSED_APP_SOURCE),
        (top_resumed(usual()) + resumed(api33()), _RESUMED_SOURCE),
        (top_resumed(api33()) + resumed(usual()), _RESUMED_SOURCE),
    ],
    ids=["focused-app", "top-usual", "top-api33"],
)
def test_the_two_forms_mixed_in_one_source_give_none(text, source):
    # A device prints one form; a second one is a forged line, even when it
    # names the same activity.
    assert _read_source(text, source) is None


@pytest.mark.parametrize(
    "text",
    [
        top_resumed(usual()) + resumed(api33()),
        top_resumed(api33()) + resumed(usual()),
    ],
)
def test_the_two_forms_mixed_give_none_on_several_displays(text):
    assert _read_resumed_of_several(text) is None


def test_the_api33_form_needs_both_resumed_lines_on_several_displays():
    assert _read_resumed_of_several(top_resumed(api33())) is None
    assert _read_resumed_of_several(resumed(api33())) is None


# --- through the device: foreground() and the activity of dump() ---


def make(fake_adb: FakeAdbServer, window: str, activities: str = "") -> Device:
    """A fake at API 33 on the search screen, with these two dumps."""
    screens = (
        Screen("search", f"{PACKAGE}/{ACTIVITY}", (El((0, 0, 9, 9), text="Hi"),)),
    )
    android = FakeAndroid(fake_adb, SERIAL, screens, start="search", api=33)
    android.override(WINDOW, window.encode())
    android.override(ACTIVITIES, activities.encode())
    return Device(adb_server=fake_adb.address)


def read_activities(fake_adb: FakeAdbServer) -> bool:
    return any(r.endswith("dumpsys activity activities") for r in fake_adb.requests)


def test_the_device_reads_the_focused_app_in_the_api33_form(fake_adb):
    device = make(fake_adb, focused(api33()))
    assert device.foreground() == PACKAGE
    assert device.dump().activity == ACTIVITY
    assert not read_activities(fake_adb)


def test_the_device_falls_back_to_resumed_lines_in_the_api33_form(fake_adb):
    device = make(fake_adb, "  mFocusedApp=null\n", both_resumed(api33()))
    assert device.foreground() == PACKAGE
    assert device.dump().activity == ACTIVITY
    assert read_activities(fake_adb)


def test_the_device_reads_the_api33_form_on_several_displays(fake_adb):
    window = (
        "  Display: mDisplayId=1 (organized)\n"
        "  mCurrentFocus=null\n"
        "  Display: mDisplayId=0 (organized)\n"
        f"  mCurrentFocus=Window{{1 u0 {PACKAGE}/{PACKAGE}{ACTIVITY}}}\n"
        + focused(api33())
        + "  mTopFocusedDisplayId=0\n"
    )
    device = make(fake_adb, window, both_resumed(api33()))
    assert device.foreground() == PACKAGE


@pytest.mark.parametrize("record", NEAR_MISSES.values(), ids=NEAR_MISSES.keys())
def test_the_device_does_not_read_a_near_miss(fake_adb, record):
    device = make(fake_adb, focused(record), both_resumed(record))
    assert device.foreground() is None
    assert device.dump().activity is None


def test_the_device_refuses_a_forged_api33_line_beside_the_usual_one(fake_adb):
    device = make(fake_adb, focused(usual()) + focused(api33(activity=".Fake")))
    assert device.foreground() is None


def test_the_fake_device_prints_the_api33_form_at_api_33(fake_adb):
    screens = (Screen("search", f"{PACKAGE}/{ACTIVITY}", ()),)
    FakeAndroid(fake_adb, SERIAL, screens, start="search", api=33)
    device = Device(adb_server=fake_adb.address)
    window = device._shell("dumpsys window")
    activities = device._shell("dumpsys activity activities")
    assert re.search(
        r"  mFocusedApp=ActivityRecord\{[0-9a-f]+ u0 \S+\} t12\}\n", window
    )
    assert re.search(
        r"ResumedActivity: ActivityRecord\{\S+ u0 \S+\} t12\}\n", activities
    )
    assert device.foreground() == PACKAGE


# --- the crawl: the gate before each tap and BACK reads the same at API 33 ---


class Crawled(NamedTuple):
    """What a crawl of the small shop app did."""

    stop_reason: str
    screens: int
    kinds: list[str]
    inputs: list[tuple[str, tuple[str, ...], str]]


def crawl_at(fake_adb: FakeAdbServer, api: int, out: Path) -> Crawled:
    android = FakeAndroid(
        fake_adb, SERIAL, CRAWL_SCREENS, start="home", transport_id=TRANSPORT, api=api
    )
    result = run(Device(adb_server=fake_adb.address), Clock(), out)
    starts = lines(out / "transitions.jsonl")[0::2]
    return Crawled(
        result.stop_reason,
        result.screens,
        [s["action"]["kind"] for s in starts],
        [(i.kind, i.args, i.screen) for i in android.inputs],
    )


def test_a_crawl_at_api_33_presses_as_at_api_34(tmp_path, fake_adb):
    at_33 = crawl_at(fake_adb, 33, tmp_path / "api33")
    with FakeAdbServer() as other:
        at_34 = crawl_at(other, 34, tmp_path / "api34")
        assert not other.unexpected, other.unexpected
    assert at_33 == at_34
    assert at_33.stop_reason == "exhausted"
    assert {"tap", "back"} <= set(at_33.kinds)
    assert any(kind == "tap" for kind, _, _ in at_33.inputs)


# --- carriage returns: only one CR right before a line's LF is removed ---


RECORD_FORMS = {"api33": api33(), "usual": usual()}
LINE_BUILDERS = [
    (focused, _FOCUSED_APP_SOURCE),
    (top_resumed, _RESUMED_SOURCE),
    (resumed, _RESUMED_SOURCE),
]
LINE_IDS = ["focused-app", "top-resumed", "resumed"]
PADDINGS = {"two-crs": "\r\r", "4096-crs": "\r" * 4096}


@pytest.mark.parametrize("record", RECORD_FORMS.values(), ids=RECORD_FORMS.keys())
@pytest.mark.parametrize(("build", "source"), LINE_BUILDERS, ids=LINE_IDS)
def test_one_cr_before_the_line_end_is_accepted(build, source, record):
    assert _read_source(build(record).replace("\n", "\r\n"), source) == COMPONENT


@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
@pytest.mark.parametrize("record", RECORD_FORMS.values(), ids=RECORD_FORMS.keys())
@pytest.mark.parametrize(("build", "source"), LINE_BUILDERS, ids=LINE_IDS)
def test_more_crs_before_the_line_end_are_refused(build, source, record, padding):
    padded = build(record).replace("\n", padding + "\n")
    # Alone, the line is not a record, like any other malformed line.
    assert _read_source(padded, source) is _ABSENT
    # Beside a genuine line, the source cannot be trusted.
    assert _read_source(build(record) + padded, source) is None


@pytest.mark.parametrize("record", RECORD_FORMS.values(), ids=RECORD_FORMS.keys())
@pytest.mark.parametrize(("build", "source"), LINE_BUILDERS, ids=LINE_IDS)
def test_a_cr_with_no_line_end_after_it_is_refused(build, source, record):
    assert _read_source(build(record).replace("\n", "\r"), source) is _ABSENT


@pytest.mark.parametrize("padding", PADDINGS.values(), ids=PADDINGS.keys())
@pytest.mark.parametrize("record", RECORD_FORMS.values(), ids=RECORD_FORMS.keys())
def test_the_device_does_not_read_a_record_padded_with_crs(fake_adb, record, padding):
    device = make(fake_adb, focused(record).replace("\n", padding + "\n"))
    assert device.foreground() is None
    assert device.dump().activity is None


@pytest.mark.parametrize("record", RECORD_FORMS.values(), ids=RECORD_FORMS.keys())
def test_the_device_reads_a_record_with_one_cr(fake_adb, record):
    device = make(fake_adb, focused(record).replace("\n", "\r\n"))
    assert device.foreground() == PACKAGE
