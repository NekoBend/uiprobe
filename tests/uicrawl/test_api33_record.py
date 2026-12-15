"""A crawl of an API 33 emulator presses as a crawl of an API 34 one.

An Android 13 (API 33) emulator prints the activity record in another form
(the record closes before the task number, and one more brace follows it).
The gate before each tap and BACK of the crawl reads the focused app in that
form too, so the crawl does the same inputs at API 33 and at API 34.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from tests.adbwire.fake_adb_server import FakeAdbServer
from tests.fake_device import FakeAndroid
from uicrawl import Device

from .crawl_driver.helpers import SCREENS as CRAWL_SCREENS
from .crawl_driver.helpers import TRANSPORT, Clock, lines, run

if TYPE_CHECKING:
    from pathlib import Path

SERIAL = "emulator-5554"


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
