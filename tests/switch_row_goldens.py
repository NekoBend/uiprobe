"""The screens whose decisions `tests/data/row_part_off_golden.json` records.

The golden file was made with the code of ``origin/main`` (057cbbd), before the
row-part rule existed: `summary` of each screen with the default policy.
Regenerate it only from a checkout without the rule.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tests.switch_row_screens import page
from uiprobe.crawl import CrawlEngine, Limits, Observation, Stop, Tap
from uiprobe.crawl_tree import _parse_screen
from uiprobe.guards import judge

if TYPE_CHECKING:
    from uiprobe.guards import Policy
    from uiprobe.model import Screen

DATA = Path(__file__).parent / "data"


def _saved(name: str) -> Screen:
    screen, package, _activity = _parse_screen(
        json.loads((DATA / name).read_text(encoding="utf-8"))
    )
    return replace(
        screen, elements=tuple(replace(e, package=package) for e in screen.elements)
    )


def screens() -> dict[str, Screen]:
    """The old fixtures and invented pages with every kind of row."""
    return {
        "first_page": _saved("settings_first_page_screen.json"),
        "subpage": _saved("settings_subpage_screen.json"),
        "samsung_rows": page(
            ("samsung", "Alpha", False),
            ("samsung", "Beta", True),
            ("plain", "Gamma", False),
        ),
        "aosp_rows": page(("aosp", "Alpha", False), ("aosp", "Beta", True)),
        "mixed_rows": page(
            ("samsung", "Alpha", False),
            ("one_target", "Beta", False),
            ("full_row", "Gamma", True),
            ("aosp", "Delta", False),
            ("plain", "Epsilon", False),
        ),
        "denied_row": page(("samsung", "Delete", False), ("plain", "Alpha", False)),
    }


def summary(screen: Screen, policy: Policy) -> list[list[Any]]:
    """(element id, press point, reasons) of every decision, as lists."""
    result = judge(screen, screen.package, policy, foreground=screen.package)
    return [
        [d.element.id, None if d.point is None else list(d.point), list(d.reasons)]
        for d in result.decisions
    ]


def drive_static(screen: Screen, policy: Policy) -> dict[str, Any]:
    """The actions the engine takes on a page that never changes: its taps,
    stops, skipped rows and transitions (what the engine golden records)."""
    package = screen.package
    eng = CrawlEngine(package, policy, Limits(), started_at=0.0)
    eng.start()
    log: list[list[Any]] = []
    now = 0.0
    for _ in range(60):
        action = eng.next(Observation(screen, package, keyboard_shown=False, now=now))
        if isinstance(action, Tap):
            log.append(["tap", action.element_id, list(action.point)])
            if eng.recheck(
                action,
                Observation(screen, package, keyboard_shown=False, now=now + 0.1),
            ):
                eng.tap_sent(action)
        elif isinstance(action, Stop):
            log.append(["stop", action.reason])
            break
        else:
            log.append([type(action).__name__])
        now += 2.0
    records = eng.records
    return {
        "log": log,
        "skipped": sorted([s.fingerprint, list(s.reasons)] for s in records.skipped),
        "transitions": [
            [t.kind, t.from_screen_id, t.to_screen_id] for t in records.transitions
        ],
    }
