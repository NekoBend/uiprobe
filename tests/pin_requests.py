"""What a pinned device was asked, read from the requests of the fake server."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

from adbwire.select import IDENTITY_COMMAND

if TYPE_CHECKING:
    from collections.abc import Sequence

IDENTITY = f"shell:{IDENTITY_COMMAND}"
LISTING = "host:devices-l"
_SELECTOR = "host:transport"  # by number or by serial


def through(requests: Sequence[str], number: int) -> list[str]:
    """The services asked for right after selecting transport `number`."""
    selector = f"host:transport-id:{number}"
    return [
        service
        for selected, service in itertools.pairwise(requests)
        if selected == selector
    ]


def violations(
    requests: Sequence[str], number: int, *, same: bool = True, proven: bool = False
) -> list[str]:
    """Every request that the pin must not let out, a read or an input alike.

    Only listings of the devices and services on transport `number` may go
    out, and before the identity was read there only that read. Selecting
    anything else counts by itself, also when no service follows, and an
    identity that was read there proves nothing. Neither does the identity of
    another device (not `same`). `proven` says that the
    device was proven on `number` before the first request.

    The requests do not show that a proof was taken away (a request failed,
    say): check the part after that on its own, without `proven`.
    """
    found: list[str] = []
    selected = pinned = False
    for index, request in enumerate(requests):
        if request.startswith(_SELECTOR):
            selected = True
            pinned = request == f"host:transport-id:{number}"
            if not pinned:
                found.append(f"#{index} {request!r} is not the pinned number")
            continue
        if request == LISTING:
            selected = False
            continue
        if not selected:
            found.append(f"#{index} {request!r} without a selection")
        elif request == IDENTITY:
            proven = proven or (same and pinned)
        elif not proven:
            found.append(f"#{index} {request!r} without a proof")
        selected = False
    return found
