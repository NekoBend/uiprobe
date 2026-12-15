"""The crawl and ``uiprobe diagnose tap-window`` agree about the tap window.

The hint the crawl prints names the diagnose command only when the crawl met
a rule the command can read, and the crawl calls the same function that
``diagnose tap-window`` calls to tell whether a window belongs to the app.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from uicrawl import crawl_driver
from uicrawl.cli import crawl_press
from uicrawl.crawl_driver import CrawlResult, _Run
from uiprobe import cli
from uiprobe.inputwindows import parse_input_windows
from uiprobe.packageuid import PackageUid

if TYPE_CHECKING:
    from uiprobe.inputwindows import InputWindow

DATA = Path(__file__).parent / "data" / "inputwindows"


def _capture(name: str) -> str:
    return (DATA / f"{name}.txt").read_text(encoding="utf-8")


SAMSUNG36 = _capture("samsung36")

LAUNCHER = "com.example.launcher"  # the app of rows 4, 6 and 11 of SAMSUNG36
LAUNCHER_UID = 10002


@pytest.mark.parametrize(
    ("unknown", "rule", "named"),
    [
        ("rotation", None, False),
        ("rotation", "rotated", True),
        ("line_format", None, False),
    ],
)
def test_the_crawl_hint_names_diagnose_only_with_a_reader_rule(unknown, rule, named):
    result = CrawlResult(
        Path("run"),
        "not_sent",
        1,
        1,
        not_sent=(("cover_unknown", 1),),
        repin=True,
        cover_unknown=unknown,
        cover_rule=rule,
    )
    [hint] = crawl_press._press_hints(result, package="com.example.shop", back=False)
    assert ("diagnose tap-window" in hint) is named
    assert (f"rule {rule}" in hint) is named


def test_the_crawl_and_diagnose_share_one_app_window_test(monkeypatch):
    # diagnose calls the very function the crawl's _Run.app_window calls.
    gate_module = sys.modules[_Run.app_window.__module__]
    assert cli.diagnose._app_window is vars(gate_module)["_app_window"]
    assert cli.diagnose._app_window is crawl_driver._app_window
    calls: list[str] = []

    def spy(package: str, _window: InputWindow, _app: PackageUid) -> bool:
        calls.append(package)
        return True

    # `_Run.app_window` reads `_app_window` in the module that holds it.
    monkeypatch.setattr(gate_module, "_app_window", spy)
    run = _Run.__new__(_Run)
    run.package = LAUNCHER
    window = parse_input_windows(SAMSUNG36)
    assert not isinstance(window, str)
    assert run.app_window(window[0], PackageUid(LAUNCHER_UID, shared=False))
    assert calls == [LAUNCHER]
