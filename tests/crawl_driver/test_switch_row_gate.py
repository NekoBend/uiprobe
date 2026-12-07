"""The gate asks for the dumped app window itself at the point of a row-part
tap, as for a wheel turn: a popup of the same app is refused."""

from __future__ import annotations

import pytest

from tests.crawl_driver.helpers import _gate_run
from uiprobe.crawl import Tap
from uiprobe.guards import Policy


def _cover_calls(tmp_path, device, clock, monkeypatch, *, row_part):
    driver, engine, observation = _gate_run(
        tmp_path, device, clock, policy=Policy(press_row_part_of_switch_rows=True)
    )
    tap = engine.next(observation)
    assert isinstance(tap, Tap)
    monkeypatch.setattr(engine, "is_row_part", lambda _tap: row_part)
    calls = []
    real = type(driver).cover

    def spy(point, focus, screen, *, focused_only=False):
        calls.append(focused_only)
        return real(driver, point, focus, screen, focused_only=focused_only)

    monkeypatch.setattr(driver, "cover", spy)
    driver.send(tap, observation)
    return calls


@pytest.mark.usefixtures("android")
def test_a_row_part_tap_needs_the_focused_app_window_at_the_point(
    tmp_path, device, clock, monkeypatch
):
    assert _cover_calls(tmp_path, device, clock, monkeypatch, row_part=True) == [True]


@pytest.mark.usefixtures("android")
def test_an_ordinary_tap_is_judged_as_before(tmp_path, device, clock, monkeypatch):
    assert _cover_calls(tmp_path, device, clock, monkeypatch, row_part=False) == [False]
