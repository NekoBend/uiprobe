"""The stops that need a person, and the words that say why."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from uiprobe.crawl import (
    DUMP_FAILED_REPEATEDLY,
    KEYBOARD_STUCK,
    MAX_RELAUNCHES,
    RELAUNCH_LIMIT,
)
from uiprobe.crawl_driver.constants import STOP_NOT_SENT

if TYPE_CHECKING:
    from collections.abc import Collection

# What the last check refused when a run ends with ``not_sent``: the action's
# kind (`_kind`), or "start" for the start of the app (of the first launch, or
# after a relaunch's force-stop), which is refused only when the device had to
# be proven again.
REFUSED_START: Final = "start"

_REFUSED_WORDS: Final = {
    "back": "a BACK was refused at the last check",
    "relaunch": "an app restart was refused at the last check",
    REFUSED_START: "the app could not be started at the last check",
}

# The words of a run that ended because the device had to be proven again.
NOT_STARTED: Final = _REFUSED_WORDS[REFUSED_START]


def needs_person(
    reason: str, *, refused: str, front: str | None, own: Collection[str]
) -> str | None:
    """Why a run that ended with `reason` needs a person, or None when it
    does not.

    `refused` is what the last check refused at a ``not_sent`` stop (see
    `REFUSED_START`, "" otherwise), `front` the app in front at the last read
    (None: unknown) and `own` the packages whose screens are the app's own.
    """
    if reason == KEYBOARD_STUCK:
        return "the keyboard did not go away"
    if reason == DUMP_FAILED_REPEATEDLY:
        return "the screen could not be read"
    if reason == RELAUNCH_LIMIT:
        if front is not None and front not in own:
            return "another app stayed in front"
        return f"the app could not be brought back after {MAX_RELAUNCHES} restarts"
    if reason == STOP_NOT_SENT:
        return _REFUSED_WORDS.get(refused)
    return None


def needs_person_line(words: str) -> str:
    """The line that says a run needs a person (`words`: why)."""
    return (
        f"uiprobe: the crawl stopped and needs a person: {words};"
        " fix the device, then start a new run"
    )
