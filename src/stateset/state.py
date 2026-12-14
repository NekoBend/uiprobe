"""`_StateSetState`: what the mixins of stateset declare for the type checker."""

from __future__ import annotations

from uiprobe.device.readstate import _ReadState


class _StateSetState(_ReadState):
    """Where the mixins of stateset find what they call on the read side.

    The mixins call only what they define themselves and what `_ReadState`
    declares, so nothing more is declared here for the type checker.
    """
