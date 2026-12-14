"""`_SendState`: what the send mixins of `Device` declare for the type checker."""

from __future__ import annotations

from typing import TYPE_CHECKING

from uiprobe.device.readstate import _ReadState

if TYPE_CHECKING:
    from uiprobe.device.apps import DEFAULT_LAUNCH_TIMEOUT
    from uiprobe.device.clipboard import PasteResult
    from uiprobe.device.gestures import DEFAULT_PRESS_MS, DEFAULT_SWIPE_MS
    from uiprobe.device.keys import RefusedKeys
    from uiprobe.device.select import _Dispatch
    from uiprobe.errors import LaunchFailedError, UiprobeError
    from uiprobe.model import Element


class _SendState(_ReadState):
    """Where the send mixins of `Device` find what they call on each other."""

    if TYPE_CHECKING:
        # What the send mixins define, for the type checker only (these lines
        # do not run).
        def tap(
            self,
            target: Element | tuple[int, int] | list[int],
            *,
            long: bool = False,
            press_ms: int = DEFAULT_PRESS_MS,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> tuple[int, int]: ...
        def _wheel_scroll(
            self,
            point: tuple[int, int],
            amount: int,
            *,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> tuple[int, int]: ...
        def _wheel_supported(self) -> bool: ...
        def swipe(
            self,
            start: tuple[int, int] | list[int],
            end: tuple[int, int] | list[int],
            *,
            duration_ms: int = DEFAULT_SWIPE_MS,
        ) -> tuple[tuple[int, int], tuple[int, int]]: ...
        def scroll(
            self,
            direction: str,
            *,
            within: Element | None = None,
            duration_ms: int = DEFAULT_SWIPE_MS,
        ) -> tuple[tuple[int, int], tuple[int, int]]: ...
        def scroll_display(
            self, direction: str, *, duration_ms: int = DEFAULT_SWIPE_MS
        ) -> tuple[tuple[int, int], tuple[int, int]]: ...
        def key(
            self,
            name: str,
            *,
            refused: RefusedKeys | None = None,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> str: ...
        def type_text(self, text: str) -> None: ...
        def paste_text(self, text: str, *, package: str | None) -> PasteResult: ...
        def _type_piece(
            self, piece: str, number: int, pieces: int
        ) -> UiprobeError | None: ...
        def launch(
            self,
            package: str,
            *,
            restart: bool = False,
            timeout: float = DEFAULT_LAUNCH_TIMEOUT,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> None: ...
        def _launch(
            self,
            package: str,
            limit: float,
            *,
            restart: bool,
            dispatch: _Dispatch | None,
            activity: str | None = None,
        ) -> None: ...
        def _launch_component(
            self,
            package: str,
            activity: str,
            *,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> None: ...
        def _start_component(self, package: str) -> str: ...
        def _start_component_after_stop(self, package: str) -> str: ...
        def _check_no_failure(self, failed: int) -> None: ...
        def _launch_steps(
            self,
            package: str,
            limit: float,
            *,
            restart: bool,
            dispatch: _Dispatch | None,
            activity: str | None = None,
        ) -> None: ...
        def _start(
            self,
            package: str,
            activity: str,
            limit: float,
            *,
            force_stopped: bool,
            dispatch: _Dispatch | None = None,
        ) -> LaunchFailedError | None: ...
        def stop_app(
            self,
            package: str,
            *,
            _send_by: float | None = None,
            _epoch: int | None = None,
        ) -> None: ...
        def _force_stop(
            self, package: str, dispatch: _Dispatch | None = None
        ) -> None: ...
