"""Reading the screen and recording what the engine decides."""

from __future__ import annotations

from typing import TYPE_CHECKING

from uicrawl.crawl import Observation, Scroll, Tap, _ids_unique
from uicrawl.crawl_driver.constants import INTERRUPTED, NOT_SENT_RECONNECTED
from uicrawl.crawl_driver.helpers import (
    _Ended,
    _hide_password_notes,
    _Seen,
    _skipped_element,
)
from uicrawl.crawl_driver.state import _RunState
from uicrawl.guards import _WORD_REASONS
from uicrawl.runlog import _only_own_package
from uiprobe.device.reads import _NoDumpError
from uiprobe.errors import DumpError, ScreenshotFailedError

if TYPE_CHECKING:
    from uicrawl.crawl import Action
    from uiprobe.device.focus import FocusedWindow
    from uiprobe.model import Element, Screen


def _failure_kind(error: DumpError) -> str:
    """What kind of failed dump `error` is, for the stop hint: ``missing`` (no
    dump came out), ``timeout`` or ``malformed`` (an XML the parser refused)."""
    if isinstance(error, _NoDumpError):
        return "missing"
    if error.details.get("reason") == "timeout":
        return "timeout"
    return "malformed"


def _window_name(focus: FocusedWindow | None) -> str | None:
    """The focused window as `Observation.window` names it: its owner, title,
    hash and user (None when it was not read)."""
    if focus is None:
        return None
    return f"{focus.owner}|{focus.title}|{focus.window}|u{focus.user}"


class _ObserveMixin(_RunState):
    """Reading the screen and recording the transitions."""

    def dump(self) -> Screen | None:
        """The screen, or None for a failed dump; `dump_clean` then says
        whether the failure may count toward Policy.on_unreadable_screen (no
        dump came out; not a timeout or an XML the parser refuses)."""
        self.dump_clean = True
        try:
            screen: Screen | None = self.device.dump()
        except DumpError as error:
            # Only a dump that did not come out counts (uiautomator said it
            # wrote none, or the file was missing or empty); a timeout or an
            # XML the parser refuses never does.
            self.dump_clean = isinstance(error, _NoDumpError)
            self.failed_dumps.add(_failure_kind(error))
            return None
        if screen is not None and not _ids_unique(screen):
            # The engine counts a screen whose element ids are not unique as
            # a failed dump (judge refuses it), so it is recorded as one.
            self.failed_dumps.add("ids")
            return None
        self.failed_dumps.clear()  # a screen was read
        return screen

    def observe(self) -> Observation:
        """Read the device, close the open transition, then record the screen.

        The pin is checked first: a dump writes a file on the device and
        removes it, so even reading goes only to the device that was checked.
        Reads that an event on the pin crossed are read again from the pin
        check on (bounded: every event makes the next check prove the device
        again, which `MAX_RECONNECTS` limits), before the screen is written
        or handed on. The open transition is closed as soon as one dump and
        foreground read are not crossed by an event (or the dump failed,
        which the engine counts toward its limit). A failed dump is handed
        on as it is, and `stop` or the time limit end the rereading.

        With ``Policy.on_unreadable_screen`` ``"relaunch"`` the focused window
        is also read before the dump: a failed dump counts as clean only when
        it is the same window before and after (with ``"stop"``, the default,
        nothing more is read).
        """
        # A step boundary: `stop` and the run's end are looked at when an
        # observation begins (as before each send); a read in progress then
        # runs until it finishes.
        if self.stopped():
            raise _Ended(INTERRUPTED)
        self.check_time()
        while True:
            self.device.check_pin(emulator=self.emulator)
            self.epoch_seen = self.device.pin_epoch
            focus_before = (
                self.device.focused_window()
                if self.policy.on_unreadable_screen != "stop"
                else None
            )
            screen = self.dump()
            foreground = self.device.foreground()
            if screen is None or self.device.pin_epoch == self.epoch_seen:
                self.close_transition(screen, foreground)
            keyboard = self.device.keyboard_shown()
            focus = self.device.focused_window()
            if (
                screen is None
                or self.device.pin_epoch == self.epoch_seen
                or self.halt() is not None
            ):
                break
        # A failed dump is clean when uiautomator itself said it failed (or the
        # ids were not unique) and nothing happened to the pin during these
        # reads; a timeout always moves the epoch (`Device._call`).
        intact = (
            screen is None
            and self.dump_clean
            and self.device.pin_epoch == self.epoch_seen
            and focus is not None
            and focus_before == focus
        )
        if screen is not None:
            self.last_screen_id = screen.screen_id
            self.failed_after = None
        self.last_foreground = foreground
        self.check_row_part_epoch()
        observation = Observation(
            screen,
            foreground,
            keyboard,
            self.now(),
            reads_intact=intact,
            epoch=self.epoch_seen if intact else None,
            window=_window_name(focus) if intact else None,
        )
        self.record(_Seen(observation, focus), self.epoch_seen)
        return observation

    def close_transition(self, screen: Screen | None, foreground: str | None) -> None:
        """Write the end line of the open transition and count the screen."""
        if self._open is not None:
            action_id, self._open = self._open, None
            if screen is None:
                self.writer.write_transition_end(action_id, dump_failed=True)
                self.failed_after = action_id
            else:
                # What a scroll did beyond scrolling (None for every other
                # action and for a scroll that only scrolled).
                effect = self.engine.scroll_effect(screen, foreground)
                self.writer.write_transition_end(
                    action_id, screen.screen_id, scroll_effect=effect
                )
        if screen is not None and self.on_target(screen, foreground):
            self.screens_seen.add(screen.screen_id)  # counted when observed

    def record(self, seen: _Seen, epoch: int) -> None:
        """Remember the focus, count and write a target screen, then its image.

        Nothing is written when the pin's epoch is no longer `epoch` (the one
        the reads began at): reads that an event crossed may be mixed.
        """
        self.focus = seen.focus
        screen = seen.observation.screen
        if screen is None:
            return  # a scroll's result screen is the next read that works
        scrolled = self.scrolled
        if not self.on_target(screen, seen.observation.foreground):
            self.scrolled = None  # the result of the scroll is another app's
            return
        if self.device.pin_epoch != epoch:
            return  # an event crossed the reads: the next read is the result
        self.scrolled = None
        if scrolled is not None and (
            self.engine.scroll_effect(screen, seen.observation.foreground)
            == "navigation"
        ):
            # The scroll's own end line said the dump failed, and the read that
            # worked is another page (another activity, a dialog): it is not
            # more of the list, so no read is written under the scroll.
            scrolled = None
        self.screens_seen.add(screen.screen_id)
        first = self.writer.write_screen(screen)
        reads = self.reads.setdefault(screen.screen_id, [])
        if first:
            reads.append((None, screen.elements))
        if scrolled is not None:
            # What a scroll showed, whatever the screen's id: its rows are
            # listed under the screen it was scrolled from (`uicrawl tree`).
            self.writer.write_scroll_screen(scrolled, screen)
            reads.append((scrolled, screen.elements))
        if first and self.screenshots:
            self.take_screenshot(screen, epoch)

    def keep_refused_read(
        self, action: Action, action_id: int, reason: str, seen: _Seen | None
    ) -> bool:
        """Keep the gate's read that refused a tap or scroll, after the
        action's ``not_sent`` end line (`RunWriter.write_refused_read`);
        return whether it was kept.

        It only writes what the gate has read already: nothing is read from
        the device, no screenshot is asked for (one taken now would not show
        the read), and nothing the gate decided changes. Nothing is kept for
        any other action, for a gate that ended for `stop` or the time limit
        (it hands on no read), for a dump that failed (nothing was read), for
        ``device_reconnected`` or when anything happened to the pin since the
        gate's reads began (the reads may be mixed), and for a read that is
        not wholly a screen of the app: it must pass the test of every screen
        file (`on_target`: the dump's package and the foreground are the app,
        or one package of `Policy.also_target`) and, stricter than that test,
        every node of the dump must be of that same package, so a node of
        another package (a SystemUI panel drawn into the app's hierarchy) is
        never kept this way.
        """
        if (
            not isinstance(action, Tap | Scroll)
            or seen is None
            or reason == NOT_SENT_RECONNECTED
        ):
            return False
        screen = seen.observation.screen
        if (
            screen is None
            or not self.on_target(screen, seen.observation.foreground)
            or not _only_own_package(screen)
            or self.device.pin_epoch != self.gate_epoch
        ):
            return False
        self.writer.write_refused_read(action_id, screen)
        return True

    def take_screenshot(self, screen: Screen, epoch: int) -> None:
        """Take and write the image of a screen that was just written."""
        try:
            png = self.device.screenshot()
            after = self.device.foreground()
        except ScreenshotFailedError as error:
            reason = error.details.get("reason", "unknown")
            self.notes.append(f"no screenshot of {screen.screen_id}: {reason}")
            return
        if after != screen.package:
            # Another app may have come forward while the image was taken.
            self.notes.append(
                f"no screenshot of {screen.screen_id}: the app was not in front"
            )
            return
        if self.device.pin_epoch != epoch:
            # An event crossed the screenshot's reads: the image is dropped.
            self.notes.append(
                f"no screenshot of {screen.screen_id}: the device was proven again"
            )
            return
        self.writer.write_screenshot(screen.screen_id, png)

    def on_target(self, screen: Screen, foreground: str | None) -> bool:
        # The engine's own rule: both the dump and the foreground name the app
        # (or one of the packages of Policy.also_target).
        return foreground == screen.package and (
            screen.package == self.package or screen.package in self.also
        )

    def write_row_parts(self) -> None:
        """Write the engine's new row-part results (what a press on the text
        part of a switch row did to its switch) as lines of transitions.jsonl. A
        result whose tap cannot take a line (its start line was never written,
        or it was closed as not sent) is left out; the summary still names it."""
        self.check_row_part_epoch()
        results = self.engine.row_part_results
        for number in range(self._row_parts_written, len(results)):
            found = results[number]
            if self.writer.can_write_switch_row(found.action_id):
                self.writer.write_switch_row(
                    found.action_id,
                    toggled=found.toggled,
                    title=found.title,
                    screen_id=found.screen_id,
                    to_screen_id=found.to_screen_id,
                    before=found.before,
                    after=found.after,
                    reason=found.reason,
                    late=found.late,
                )
            # Counted only once the line is on disk: an interrupt before the
            # append leaves the result to be written when the run ends, and
            # one after it leaves a line the writer will not write again.
            self._row_parts_written = number + 1

    def check_row_part_epoch(self) -> None:
        """A move of the pinned transport since the last check leaves a row-part
        watch without proof unanswerable (``unknown``); the engine is told before
        it sees another read."""
        epoch = self.device.pin_epoch
        if epoch != self._row_part_epoch:
            self._row_part_epoch = epoch
            self.engine.interrupt_row_parts("the device was proven again")

    def write_skips(self, *screens: Screen | None, tap: Tap | None = None) -> None:
        """Write the engine's new skipped elements; `screens` hold the elements.

        `tap`, when given, is the tap the engine re-checked: a row about its
        screen and fingerprint names that very element.
        """
        skipped = self.engine.records.skipped
        new = skipped[self._skips_written :]
        self._skips_written = len(skipped)
        found: dict[str, dict[str, list[tuple[Element, tuple[str, ...]]]]] = {}
        for item in new:
            body = _skipped_element(
                item, screens, found, package=self.package, policy=self.policy, tap=tap
            )
            details = [d.to_dict() for d in item.details if d.reason in _WORD_REASONS]
            holder = next(
                (s for s in screens if s and s.screen_id == item.screen_id), None
            )
            details = _hide_password_notes(details, holder, body)
            self.writer.write_skip(
                item.screen_id, item.fingerprint, item.reasons, body, details
            )
