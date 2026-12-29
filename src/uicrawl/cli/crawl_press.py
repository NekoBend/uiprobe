"""The crawl command and the pressing run."""

from __future__ import annotations

import argparse  # noqa: TC003 (a runtime import in the former cli.py)
import contextlib
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Final, Literal

from adbwire._json import dumps
from adbwire.pin import PIN_WAIT_STOPPED, SEND_STOPPED
from adbwire.select import PIN_NOT_PROVEN
from stateset.vibrate import DEFAULT_VIBRATE_MS
from uicrawl import desktop
from uicrawl.also_target import AlsoTargetError
from uicrawl.cli.crawl_dry import (
    _check_plan_stream,
    _crawl_policy,
    _CrawlSetup,
    _preview_guidance,
    _preview_json,
    _preview_text,
)
from uicrawl.cli.parser import (
    _DEFAULT_LIMITS,
    _PRESS_LIMITS,
    _PRESS_SETTLE,
    PROGRAM,
)
from uicrawl.crawl import Limits
from uicrawl.crawl_driver import CrawlResult, _check_device, row_part_notes
from uicrawl.crawl_driver import crawl as crawl_run
from uicrawl.crawl_driver.person import needs_person_line
from uicrawl.crawl_preview import preview as make_preview
from uicrawl.device import Device
from uicrawl.errors import NotEmulatorError
from uicrawl.settings import (
    _DEFAULT_SCROLL_AMOUNT,
    _DEFAULT_SCROLL_INCIDENTS,
    _DEFAULT_SCROLLS_PER_SCREEN,
    Settings,
    _shown,
)
from uiprobe._clishared import (
    INTERRUPTED,
    _emit,
    _fail,
    _flush,
    _printable,
    _single_serial,
    _UsageError,
)
from uiprobe.errors import DeviceNotFoundError, UiprobeError

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TextIO

    from uicrawl.crawl_driver import Progress
    from uicrawl.guards import Policy

CRAWL_RUN_SCHEMA = "uiprobe.crawl_run/1"


# Where a limit of a pressing run came from (the "limits_source" values).
_LimitSource = Literal["option", "file", "default"]
# Where BACK on screens of other apps came from (the
# "back_on_other_screens_source" values).
_BackSource = Literal["option", "file", "default"]
# Where scrolling lists came from (the "scroll_lists_source" values).
_ScrollSource = Literal["option", "file", "default"]
# Where the action on a screen that cannot be read came from (the
# "on_unreadable_screen_source" values).
_UnreadableSource = Literal["option", "file", "default"]
# Where the vibration or the desktop notification when a person is needed
# came from (the "notify_device_source" and "notify_desktop_source" values).
_NotifySource = Literal["option", "file", "default"]


def _cmd_crawl(args: argparse.Namespace) -> int:
    if args.press:
        # Before anything else writes (a settings warning would go to stdout).
        _check_plan_stream(args)
    setup = _crawl_policy(args)  # checks the plan stream of press = true too
    if setup.press_source is not None:
        # Again right before the device is made: whatever wrote in between
        # (the settings warnings) may have closed the stream.
        _check_plan_stream(args)
        return _cmd_crawl_press(args, setup)
    settings_path = str(setup.settings.source)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    result = make_preview(device, args.package, setup.policy)
    if args.json:
        _emit(dumps(_preview_json(result, settings_path), indent=2))
    else:
        guidance = _preview_guidance(args, setup.settings, device)
        _emit(
            _preview_text(
                result, settings_path, dry_run=args.dry_run, guidance=guidance
            )
        )
    return 0


def _press_limits(
    args: argparse.Namespace, settings: Settings | None
) -> tuple[Limits, dict[str, _LimitSource]]:
    """Return the limits of a pressing run and where each one came from.

    Each of depth, actions and minutes is the option when it was given, else
    the settings file's [limits] value (every defaults version holds them),
    else `_DEFAULT_LIMITS`, the value `uicrawl init` writes.
    """
    given = {"depth": args.depth, "actions": args.actions, "minutes": args.minutes}
    from_file = (
        None
        if settings is None
        else {
            "depth": settings.depth,
            "actions": settings.actions,
            "minutes": settings.minutes,
        }
    )
    values: dict[str, int] = {}
    sources: dict[str, _LimitSource] = {}
    for name, (low, high, _what) in _PRESS_LIMITS.items():
        source: _LimitSource
        if given[name] is not None:
            value, source = given[name], "option"
        elif from_file is not None:
            value, source = from_file[name], "file"
        else:
            value, source = _DEFAULT_LIMITS[name], "default"
        if not low <= value <= high:
            msg = (
                f"the {name} limit must be from {low} to {high}, got {value}"
                f" ({_limit_source_text(name, source)})"
            )
            raise _UsageError(msg)
        values[name] = value
        sources[name] = source
    # The scroll values have no option: the file's [limits] value, else the
    # default (`uicrawl init` writes the same).
    scrolls = (
        {
            "scrolls_per_screen": _DEFAULT_SCROLLS_PER_SCREEN,
            "scroll_amount": _DEFAULT_SCROLL_AMOUNT,
            "scroll_incidents": _DEFAULT_SCROLL_INCIDENTS,
        }
        if settings is None
        else {
            "scrolls_per_screen": settings.scrolls_per_screen,
            "scroll_amount": settings.scroll_amount,
            "scroll_incidents": settings.scroll_incidents,
        }
    )
    return Limits(**values, **scrolls), sources


def _limit_source_text(name: str, source: str) -> str:
    """Where a limit came from, as the plan text says it."""
    return {"option": f"--{name}", "file": "settings file"}.get(source, "default")


def _press_back(args: argparse.Namespace, policy: Policy) -> tuple[bool, _BackSource]:
    """Whether the run presses BACK on screens of other apps, and why.

    An option decides when given (the parser refuses both together), else the
    settings file's ``back_on_other_screens`` (already in `policy`), else off.
    """
    if args.back_on_other_screens:
        return True, "option"
    if args.no_back_on_other_screens:
        return False, "option"
    if policy.back_on_other_screens:
        return True, "file"
    return False, "default"


def _press_scroll(
    args: argparse.Namespace, policy: Policy
) -> tuple[bool, _ScrollSource]:
    """Whether the run asks to scroll lists with the mouse wheel, and why.

    An option decides when given (the parser refuses both together), else the
    settings file's ``scroll_lists`` (already in `policy`), else off.
    """
    if args.scroll:
        return True, "option"
    if args.no_scroll:
        return False, "option"
    if policy.scroll_lists:
        return True, "file"
    return False, "default"


def _press_notify(
    args: argparse.Namespace, settings: Settings
) -> tuple[bool, _NotifySource]:
    """Whether the device vibrates once when the run needs a person, and why.

    An option decides when given (the parser refuses both together), else the
    settings file's ``[notify] device``, else off.
    """
    if args.notify_device:
        return True, "option"
    if args.no_notify_device:
        return False, "option"
    if settings.notify_device:
        return True, "file"
    return False, "default"


def _press_notify_desktop(
    args: argparse.Namespace, settings: Settings
) -> tuple[bool, _NotifySource]:
    """Whether a desktop notification shows when the run needs a person, and
    why: an option, else the settings file's ``[notify] desktop``, else off.
    """
    if args.notify_desktop:
        return True, "option"
    if args.no_notify_desktop:
        return False, "option"
    if settings.notify_desktop:
        return True, "file"
    return False, "default"


def _press_unreadable(
    args: argparse.Namespace, policy: Policy
) -> tuple[str, _UnreadableSource]:
    """What the run does on a screen that cannot be read, and why.

    The option decides when given, else the settings file's
    ``on_unreadable_screen`` (already in `policy`) when it is not the default,
    else ``"stop"``.
    """
    if args.on_unreadable_screen is not None:
        return str(args.on_unreadable_screen), "option"
    if policy.on_unreadable_screen != "stop":
        return policy.on_unreadable_screen, "file"
    return "stop", "default"


# What the plan line says for each `Policy.on_unreadable_screen`.
_UNREADABLE_PLAN: Final = {
    "stop": "stop the run",
    "relaunch": "restart the app, then end the run",
}


def _unreadable_plan_text(plan: dict[str, object]) -> str:
    """The plan line about a screen that cannot be read."""
    value = str(plan.get("on_unreadable_screen", "stop"))
    source = plan.get("on_unreadable_screen_source")
    origin = (
        f"--on-unreadable-screen {value}"
        if source == "option"
        else "settings file"
        if source == "file"
        else "default"
    )
    return (
        "screen that cannot be read (3 failed dumps in a row):"
        f" {_UNREADABLE_PLAN.get(value, value)} ({origin})"
    )


def _back_plan_text(plan: dict[str, object]) -> str:
    """The value of the plan line about BACK on screens of other apps."""
    source = plan["back_on_other_screens_source"]
    if plan["back_on_other_screens"]:
        return (
            "yes (settings file)"
            if source == "file"
            else "yes (--back-on-other-screens)"
        )
    if source == "option":
        return "no (--no-back-on-other-screens)"
    return "no (restart the app)"


def _press_settle(args: argparse.Namespace) -> float:
    return _PRESS_SETTLE if args.settle is None else args.settle


# The least number of seconds between two progress lines.
PROGRESS_INTERVAL: Final = 5.0


def _duration_text(seconds: float) -> str:
    """Whole seconds as ``14s``, ``2m 14s`` or ``1h 02m 03s``."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _progress_text(progress: Progress) -> str:
    """The progress line, for example
    ``progress: 2m 14s of 30m, 37 of 300 actions, 12 screens, depth 3 of 5``."""
    screens = "screen" if progress.screens == 1 else "screens"
    return (
        f"progress: {_duration_text(progress.elapsed)} of {progress.minutes}m,"
        f" {progress.actions} of {progress.action_limit} actions,"
        f" {progress.screens} {screens},"
        f" depth {progress.depth} of {progress.depth_limit}"
    )


class _ProgressPrinter:
    """The ``on_progress`` callback of the command: a line on `stream`, the
    first time at once, then at most one every `PROGRESS_INTERVAL` seconds.

    It writes through `_emit` and flushes right away, as the other lines on
    stderr (warnings, notes) do, so a line is never cut by another. A line is
    only a convenience: when a write or flush fails (stderr closed, a broken
    pipe, any other OSError), the printer turns itself off for the rest of the
    run and the crawl goes on, so the result is unaffected. The interval
    counts from the end of the last write.
    """

    def __init__(
        self,
        stream: TextIO | None,
        *,
        clock: Callable[[], float] | None = None,
        interval: float = PROGRESS_INTERVAL,
    ) -> None:
        self._stream = stream
        self._clock = time.monotonic if clock is None else clock
        self._interval = interval
        self._last: float | None = None
        self._off = False

    def __call__(self, progress: Progress) -> None:
        stream = self._stream
        if stream is None or self._off:  # a closed stderr: nothing to write to
            return
        now = self._clock()
        if self._last is not None and now - self._last < self._interval:
            return
        try:
            _emit(_progress_text(progress), stream=stream)
            _flush(stream)
        except (OSError, ValueError):  # ValueError: a file closed under us
            self._off = True
            return
        self._last = self._clock()  # counted from the end of the write


def _cmd_crawl_press(args: argparse.Namespace, setup: _CrawlSetup) -> int:  # noqa: PLR0912, PLR0915 - one error path per kind of failure
    """Run a pressing crawl into its run folder and report how it ended."""
    limits, limits_source = _press_limits(args, setup.settings)
    settle = _press_settle(args)
    record_text = setup.settings.record_text and not args.no_record_text
    if args.screenshots and not record_text:
        origin = (
            "--no-record-text"
            if args.no_record_text
            else "record_text = false in "
            + _printable(_shown(str(setup.settings.source)))
        )
        msg = (
            f"--screenshots cannot be used with {origin}: a screenshot shows the"
            " text of the screen, so the run would record it after all"
            " (nothing was pressed or written)"
        )
        raise _UsageError(msg)
    back, back_source = _press_back(args, setup.policy)
    scroll, scroll_source = _press_scroll(args, setup.policy)
    unreadable, unreadable_source = _press_unreadable(args, setup.policy)
    notify, notify_source = _press_notify(args, setup.settings)
    on_desktop, on_desktop_source = _press_notify_desktop(args, setup.settings)
    policy = replace(
        setup.policy,
        back_on_other_screens=back,
        scroll_lists=scroll,
        on_unreadable_screen=unreadable,
        check_tap_window=not args.no_tap_window_check,
    )
    assert setup.out is not None  # noqa: S101 - _crawl_policy sets it to press
    out: str = setup.out

    def made_out() -> str:
        """The folder this run made: the planned one, or the next free name
        when another run took the planned name first."""
        names = setup.next_names
        return out if names is None or names.last is None else names.last

    try:
        device, emulator = _press_device(args)
    except UiprobeError as exc:
        if not record_text:
            _hide_device_text(exc)
        raise
    # The device's own `input` usage is read once, by the run itself, and only
    # when the run asks to scroll; the plan is printed when the run has read it
    # (see `show_plan` below), so the plan shows the answer the run uses.
    plan: dict[str, object] = {
        "package": args.package,
        "device": {"serial": device.serial, "emulator": emulator},
        "press_source": setup.press_source,
        "limits": {
            "depth": limits.depth,
            "actions": limits.actions,
            "minutes": limits.minutes,
        },
        "limits_source": limits_source,
        "out": out,
        "out_source": setup.out_source,
        "back_on_other_screens": policy.back_on_other_screens,
        "back_on_other_screens_source": back_source,
        "on_unreadable_screen": policy.on_unreadable_screen,
        "on_unreadable_screen_source": unreadable_source,
        "check_tap_window": policy.check_tap_window,
        "screenshots": args.screenshots,
        "restart": not args.no_restart,
        "record_text": record_text,
        **({"also_target": list(policy.also_target)} if policy.also_target else {}),
        **(
            {"deny_except_phrases": list(policy.except_phrases)}
            if policy.except_phrases
            else {}
        ),
        **_row_part_plan(policy),
        "scroll_lists": False,  # set by `show_plan` from the run's own read
        "scroll_lists_source": scroll_source,
        "scroll_input": None,
        "scrolls_per_screen": limits.scrolls_per_screen,
        "scroll_amount": limits.scroll_amount,
        "scroll_incidents": limits.scroll_incidents,
        "notify_device": notify,
        "notify_device_source": notify_source,
        "notify_desktop": on_desktop,
        "notify_desktop_source": on_desktop_source,
    }
    # The plan is out (and flushed) before the first request that changes the
    # device; with --json it goes to stderr, so stdout stays one JSON document.
    plan_stream = sys.stderr if args.json else sys.stdout
    if plan_stream is None:  # a closed stream at start: refuse before pressing
        msg = "the plan cannot be shown: " + ("stderr" if args.json else "stdout")
        raise _UsageError(msg + " is closed, so nothing was pressed")

    def show_plan(wheel: bool | None) -> None:  # noqa: FBT001 - called by the run
        """Print the plan once the run has checked the device and read the
        input usage (`wheel`: what it said, None when nothing was read); nothing
        has been sent or written by then."""
        plan["scroll_lists"] = policy.scroll_lists and wheel is True
        plan["scroll_input"] = wheel
        _emit(
            _press_plan_text(plan, settings=str(setup.settings.source)),
            stream=plan_stream,
        )
        _flush(plan_stream)

    try:
        result = crawl_run(
            device,
            args.package,
            out,
            policy=policy,
            limits=limits,
            screenshots=args.screenshots,
            # The caller's own choice: crawl_run checks the device again
            # through the pin, and every later pin check keeps requiring an
            # emulator unless --allow-real-device was given.
            allow_real_device=args.allow_real_device,
            settle=settle,
            restart=not args.no_restart,
            record_text=record_text,
            on_progress=None if args.quiet else _ProgressPrinter(sys.stderr),
            _on_checked=show_plan,
            _next_names=setup.next_names,
            _notify_device=notify,
            _notify_desktop=on_desktop,
        )
    except KeyboardInterrupt as exc:
        # crawl_run wrote run.json with "interrupted" when it still could.
        if not _made_by_this_run(exc):
            return _fail(INTERRUPTED, "interrupted", as_json=args.json, program=PROGRAM)
        made = made_out()
        msg = f"interrupted; the run so far is in {_shown(made)}"
        return _fail(
            INTERRUPTED, msg, as_json=args.json, program=PROGRAM, details={"out": made}
        )
    except NotEmulatorError as exc:
        # The check inside crawl_run answered differently from the first one:
        # nothing was written or sent; say it in the command's words.
        refusal = _cli_not_emulator(device, exc)
        if not record_text:
            _hide_device_text(refusal)
        raise refusal from None
    except UiprobeError as exc:
        if _made_by_this_run(exc):
            exc.details.setdefault("out", made_out())
        if not record_text:
            _hide_device_text(exc)
        raise
    except Exception as exc:
        if record_text or isinstance(
            exc, _UsageError | AlsoTargetError | BrokenPipeError
        ):
            raise
        # Whatever an unexpected error says may hold text from the device.
        name = type(exc).__name__
        hidden = UiprobeError(
            f"unexpected {name} {_DEVICE_TEXT_HIDDEN}", details={"type": name}
        )
        if _made_by_this_run(exc):
            hidden.details["out"] = made_out()
        raise hidden from None
    if result.needs_person is not None:
        _stderr_line(needs_person_line(result.needs_person), bell=True)
        if notify:
            note = _vibrate_note(device, result, emulator=not args.allow_real_device)
            if note is not None:
                _stderr_line(note)
        if on_desktop:
            note = _desktop_note(result.needs_person)
            if note is not None:
                _stderr_line(note)
    moves = result.repins  # as run.json counts them
    hints = _press_hints(
        result,
        package=args.package,
        back=policy.back_on_other_screens,
        file_says_back=setup.policy.back_on_other_screens,
        unreadable=policy.on_unreadable_screen,
    )
    if args.json:
        _emit(dumps(_press_json(plan, result, hints, moves), indent=2))
    else:
        _emit(
            _press_result_text(
                result, hints, moves, planned=out if made_out() != out else None
            )
        )
    return 0


def _stderr_line(text: str, *, bell: bool = False) -> None:
    """Print `text` on stderr, after a BEL when `bell` and stderr is a
    terminal. Best effort: a closed or broken stderr loses the line, not the
    result."""
    stream = sys.stderr
    if stream is None:
        return
    with contextlib.suppress(OSError, ValueError):
        _emit(("\a" if bell and stream.isatty() else "") + text, stream=stream)
        _flush(stream)


# Why `Device.vibrate` ran no command, by its reason, as the note says it;
# any other failure is "the command failed".
_NO_VIBRATION: Final = {
    "unsupported_api_level": "no shell command on this Android version",
    "duration_over_limit": "this Android version allows at most 200 ms",
}


# Why nothing was sent when the device of the run could not be proven.
_PIN_IN_DOUBT: Final = "it could not be proven to be the device of this run"


def _vibrate_note(device: Device, result: CrawlResult, *, emulator: bool) -> str | None:
    """Make the device of the run vibrate once, for a run that needs a person;
    return the note when it did not, None when the command reported success.

    Nothing is sent when the run's stop followed a reconnect. Otherwise the
    device is proven as the crawl proves it before a tap (`Device.check_pin`:
    the identity read again through the pin, its boot id included, and with
    `emulator` an emulator); when that proof fails or cannot be made, nothing
    is sent. `Device.vibrate` then holds the request to the rule of an input:
    it goes out only on the proven transport. Ctrl+C during the request ends
    only the vibration: the run has ended and its result is still printed.
    """
    pin_note = f"note: the device could not be made to vibrate ({_PIN_IN_DOUBT})"
    if result.stop_after_reconnect:
        return pin_note
    try:
        device.check_pin(emulator=emulator)
    except (UiprobeError, KeyboardInterrupt):
        return pin_note
    why = _PIN_IN_DOUBT
    try:
        device.vibrate(DEFAULT_VIBRATE_MS)
    except KeyboardInterrupt:
        return (
            "note: the vibration request was stopped by Ctrl+C;"
            " the device may have vibrated"
        )
    except DeviceNotFoundError as exc:
        if exc.details.get("reason") not in (PIN_NOT_PROVEN, "device_changed"):
            why = "the command failed"
    except UiprobeError as exc:
        why = _NO_VIBRATION.get(str(exc.details.get("reason")), "the command failed")
    else:
        return None
    return f"note: the device could not be made to vibrate ({why})"


def _desktop_note(words: str) -> str | None:
    """Show the desktop notification that the run needs a person (`words`:
    why); return the note when it was not shown. Ctrl+C during it ends only
    the notification, as during the vibration: the run has ended and its
    result is still printed."""
    try:
        return desktop.notify(words)
    except KeyboardInterrupt:
        return "note: the desktop notification was stopped by Ctrl+C"


_DEVICE_TEXT_HIDDEN: Final = "(device text not shown: record_text = false)"
# What an error of a run without texts still shows. Everything that is not named
# here is hidden, so new text from adbwire or from a device is hidden by itself.
#
# Detail keys whose text is uiprobe's own, or a name that the run shows anyway.
_KEPT_DETAILS: Final = frozenset(
    {
        "address",
        "command",
        "out",
        "package",
        "path",
        "request",
        "serial",
        "serials",
        "stage",
        "why",
    }
)
# More of them, by the code of the error. When the adb server is not there, nothing
# can come from a device: `start_output` is what adb printed on this computer. The
# `error` of a refused device is the code of another error.
_KEPT_BY_CODE: Final[dict[str, frozenset[str]]] = {
    "adb_server_unavailable": frozenset({"reason", "start_output", "start_skipped"}),
    "not_emulator": frozenset({"error"}),
}
# A short word of uiprobe's own. A sentence under this key is hidden.
_REASON: Final = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
# A package, or an activity of one.
_COMPONENT: Final = re.compile(r"[A-Za-z0-9_.$]+(?:/[A-Za-z0-9_.$]+)?")
# The states that adb gives a device, but the ones with a sentence in them.
_ADB_STATES: Final = frozenset(
    {
        "authorizing",
        "bootloader",
        "connecting",
        "device",
        "host",
        "offline",
        "recovery",
        "rescue",
        "sideload",
        "unauthorized",
    }
)
# The errors whose message holds no text of a device: by the code alone, or by the
# code and the reason.
_OWN_MESSAGE_CODES: Final = frozenset(
    {"adb_server_unavailable", "multiple_devices", "not_emulator", "run_folder_error"}
)
_OWN_MESSAGE_REASONS: Final[dict[str, frozenset[str]]] = {
    "adb_error": frozenset({"launch_interrupted", "timeout"}),
    "device_not_found": frozenset(
        {
            "device_changed",
            PIN_NOT_PROVEN,
            PIN_WAIT_STOPPED,
            SEND_STOPPED,
            "serial_not_exact",
        }
    ),
    "dump_failed": frozenset({"timeout"}),
    "input_failed": frozenset({"exit_status", "no_exit_status", "unexpected_output"}),
    "launch_failed": frozenset({"start_timeout", "stop_failed"}),
}
# Where the text of the device begins in a message: after these words, which are
# at its start for the first two codes, and what follows that text.
_BEFORE_DEVICE_TEXT: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    "adb_error": (
        ("adb server refused the request: ", ""),
        ("the device refused the file: ", ""),
    ),
    "dump_failed": (("uiautomator dump failed (the device said: ", ")"),),
    "launch_failed": (
        ("; its output: '", "'"),
        ("; the output began '", "'"),
    ),
}
# Whole messages of a pin that could not be made, which have no reason. The serial
# of the details stands at {}; a message that differs in any other way is not shown.
_PIN_MESSAGES: Final = (
    "adb reported no transport id for {}, so the requests cannot be kept on the"
    " device that was chosen",
    "the identity of {} (ro.build.fingerprint) could not be read, so the device"
    " cannot be told apart later",
)
# How many devices a message names when none is ready.
_NAMED_DEVICES: Final = 3
# What is said in place of any other message, by the code ({} is the device).
_HIDDEN_MESSAGES: Final = {
    "adb_error": "a request to the adb server or the device failed",
    "device_not_found": "{} was not found",
    "device_offline": "{} is offline or cannot be used",
    "device_unauthorized": "{} has not authorized this computer",
    "dump_failed": "the screen could not be read",
    "input_failed": "an input failed on the device",
    "launch_failed": "the app could not be started",
    "screenshot_failed": "the screenshot failed",
}


def _hide_device_text(error: UiprobeError) -> None:
    """Take the text of the device and of the adb server out of `error`, for a
    run that records no texts.

    The code, the exit status, the keys of the details, their numbers and
    uiprobe's own words stay. Any other text gives way to ``(device text not
    shown: record_text = false)``. The device's text is never searched for: a
    message is shown only when its code and reason say that it is uiprobe's own,
    or up to the known words that come before the device's text.
    """
    error.message = _message_without_device_text(error)
    kept = _KEPT_DETAILS | _KEPT_BY_CODE.get(error.code, frozenset())
    error.details = {
        key: _detail_without_device_text(key, value, kept)
        for key, value in error.details.items()
    }
    error.args = (error.message, *error.args[1:])


def _message_without_device_text(error: UiprobeError) -> str:
    code, reason = error.code, error.details.get("reason")
    if code in _OWN_MESSAGE_CODES or (
        isinstance(reason, str) and reason in _OWN_MESSAGE_REASONS.get(code, ())
    ):
        return error.message
    # The first of the words that stand there: the device's text may hold others.
    places = [
        (at, words, end)
        for words, end in _BEFORE_DEVICE_TEXT.get(code, ())
        if (at := error.message.find(words)) == 0
        or (at > 0 and code == "launch_failed")
    ]
    if places:
        at, words, end = min(places)
        return f"{error.message[:at]}{words}{_DEVICE_TEXT_HIDDEN}{end}"
    serial = error.details.get("serial")
    if (
        code == "adb_error"
        and isinstance(serial, str)
        and error.message in {form.format(_printable(serial)) for form in _PIN_MESSAGES}
    ):
        return error.message
    if code in ("device_offline", "device_unauthorized") and serial is None:
        found = _none_ready(error.details.get("devices"))
        if found is not None:
            return found
    device = f"device {serial!r}" if isinstance(serial, str) else "the device"
    said = _HIDDEN_MESSAGES.get(code, "the crawl failed").format(device)
    return f"{said} {_DEVICE_TEXT_HIDDEN}"


def _none_ready(devices: object) -> str | None:
    """The message that no device is ready, from the `devices` of the details:
    the first few by serial and state, those that wait for a permission first.
    None when `devices` is not such a list."""
    if not isinstance(devices, list | tuple) or not devices:
        return None
    named: list[tuple[str, str | None]] = []
    for device in devices:
        serial = device.get("serial") if isinstance(device, Mapping) else None
        if not isinstance(serial, str):
            return None
        state = device.get("state")
        known = isinstance(state, str) and state in _ADB_STATES
        named.append((_printable(serial), state if known else None))
    named.sort(key=lambda item: item[1] != "unauthorized")
    parts = [
        f"{serial} cannot be used" if state is None else f"{serial} is {state}"
        for serial, state in named[:_NAMED_DEVICES]
    ]
    if more := len(named) - len(parts):
        parts.append(f"and {more} more")
    text = "no device is ready: " + ", ".join(parts)
    hidden = any(state is None for _, state in named)
    return f"{text} {_DEVICE_TEXT_HIDDEN}" if hidden else text


def _detail_without_device_text(
    key: str, value: object, kept: frozenset[str]
) -> object:
    """`value` of the detail `key`, with each text in it hidden unless the key
    says that it is uiprobe's own; in a list the key of the list counts."""
    if value is None or isinstance(value, int | float):
        return value
    if isinstance(value, Mapping):
        return {
            str(inner): _detail_without_device_text(str(inner), item, kept)
            for inner, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_detail_without_device_text(key, item, kept) for item in value]
    if isinstance(value, str) and (
        not value
        or key in kept
        or (key == "reason" and _REASON.fullmatch(value))
        or (key == "state" and value in _ADB_STATES)
        or (key in ("activity", "foreground") and _COMPONENT.fullmatch(value))
    ):
        return value
    return _DEVICE_TEXT_HIDDEN


def _made_by_this_run(error: BaseException) -> bool:
    """Whether a failed run may name its run folder in the error.

    Only when `crawl_run` itself made the folder and wrote ``run-start.json``
    completely: it then sets ``_uiprobe_own_run_folder`` on the error it
    raises (see `uicrawl.crawl_driver._crawl_on`). Nothing is inferred from
    what is on the disk, which another program can change.
    """
    own = getattr(error, "_uiprobe_own_run_folder", False) is True
    # Read once: an error object raised again by a later run (a reused
    # KeyboardInterrupt, say) must not carry this run's folder into it.
    with contextlib.suppress(Exception):
        setattr(error, "_uiprobe_own_run_folder", False)  # noqa: B010
    return own


def _cli_not_emulator(device: Device, exc: NotEmulatorError) -> NotEmulatorError:
    """The refusal of a real device, in the command's words (same details)."""
    what = (
        "is not an emulator"
        if exc.details.get("reason") == "not_emulator"
        else "could not be shown to be an emulator (unreadable check)"
    )
    msg = (
        f"{_printable(str(device.serial))} {what}, so nothing was pressed"
        " and no folder was made; a pressing crawl presses for real: to run"
        " it on this device, add --allow-real-device"
    )
    return NotEmulatorError(msg, details=exc.details)


def _press_device(args: argparse.Namespace) -> tuple[Device, bool | None]:
    """Choose the device of a pressing run, pin it and check it.

    Return it, and whether it is an emulator (None: unreadable, which only
    --allow-real-device lets pass)."""
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
        pin=True,
    )
    emulator = _press_device_check(device, allow_real_device=args.allow_real_device)
    # The identity read through the pin must agree before anything is shown
    # or written: first that it is still the same device, then (without
    # --allow-real-device) that this identity also says emulator, which every
    # later pin check requires.
    device.check_pin(emulator=False)
    if not args.allow_real_device:
        # The identity the pin check just verified (not a fresh read, which
        # could answer differently).
        found = device.pinned_identity
        if found is None or not found.emulator:
            reason = "unreadable" if found is None else "not_emulator"
            refusal = NotEmulatorError(
                "conflicting emulator answers",
                details={"serial": device.serial, "reason": reason},
            )
            raise _cli_not_emulator(device, refusal)
    return device, emulator


def _press_device_check(device: Device, *, allow_real_device: bool) -> bool | None:
    """Whether the device is an emulator (None: unreadable); refuse a real one.

    Without `allow_real_device`, a device that is not shown to be an emulator
    is refused before anything is written or sent, as `crawl_run` would.
    """
    if not allow_real_device:
        try:
            _check_device(device, allow_real_device=False)
        except NotEmulatorError as exc:
            raise _cli_not_emulator(device, exc) from None
        return True
    try:
        return device.is_emulator()
    except UiprobeError as exc:
        if exc.details.get("reason") in ("device_changed", PIN_WAIT_STOPPED):
            raise
        return None


def _press_plan_text(plan: dict[str, object], *, settings: str) -> str:
    device = plan["device"]
    assert isinstance(device, dict)  # noqa: S101 - built above
    kind = {True: "emulator", False: "real device"}.get(
        device["emulator"], "emulator check unreadable"
    )
    return "\n".join(
        [
            f"pressing on {_printable(str(device['serial']))} ({kind}):"
            f" {_printable(str(plan['package']))}",
            _press_because_text(plan, settings),
            _press_limits_text(plan),
            _press_out_text(plan, settings),
            "BACK on screens of other apps: " + _back_plan_text(plan),
            _unreadable_plan_text(plan),
            "check the window at each tap point: "
            + ("yes" if plan["check_tap_window"] else "no"),
            _RESTART_PLAN[bool(plan["restart"])],
            *_also_target_plan(plan),
            *_except_phrases_plan(plan),
            *_press_scroll_text(plan),
            *_notify_plan_text(plan),
            *_row_part_text(plan),
            *(
                []
                if plan.get("record_text", True)
                else [
                    "texts of the screens will not be recorded (password fields"
                    " are never recorded); the run folder holds no screen text"
                ]
            ),
        ]
    )


def _row_part_plan(policy: Policy) -> dict[str, object]:
    """The plan key about the text part of switch rows: only with the setting on
    (``"active"``, or ``"ignored"`` while ``skip_toggles``,
    ``skip_two_target_rows`` or the tap window check is off), so a plan without
    the setting is unchanged. A row on a screen whose rotation is not 0 stays
    refused even when it is active."""
    if not policy.press_row_part_of_switch_rows:
        return {}
    active = (
        policy.skip_toggles and policy.skip_two_target_rows and policy.check_tap_window
    )
    return {"press_row_part_of_switch_rows": "active" if active else "ignored"}


def _row_part_text(plan: dict[str, object]) -> list[str]:
    """The plan line about pressing the text part of switch rows; none unless
    the setting is on."""
    state = plan.get("press_row_part_of_switch_rows")
    if state == "active":
        return [
            "switch rows: the text part of rows with a separate switch is pressed,"
            " never the switch, only on screens whose rotation is 0; it stops when"
            " it notices a switch change or cannot tell (best effort, see"
            " docs/safety.md)"
        ]
    if state == "ignored":
        return [
            "switch rows: press_row_part_of_switch_rows is on in the settings file"
            " but not used, because skip_toggles, skip_two_target_rows and the"
            " tap window check (no --no-tap-window-check) must all be on"
        ]
    return []


def _also_target_plan(plan: dict[str, object]) -> list[str]:
    """The plan line that names the listed packages; none with an empty list."""
    listed = plan.get("also_target")
    if not listed:
        return []
    assert isinstance(listed, list)  # noqa: S101 - built in _cmd_crawl_press
    names = ", ".join(_printable(str(name)) for name in listed)
    return [
        f"also pressing in: {names} (also_target in the settings file; system UI"
        " and the home app are refused; the controls of permission screens are"
        " never tapped, and they get BACK when BACK on other screens is on)"
    ]


def _except_phrases_plan(plan: dict[str, object]) -> list[str]:
    """The plan line that names the exception phrases; none with an empty list."""
    listed = plan.get("deny_except_phrases")
    if not listed:
        return []
    assert isinstance(listed, list)  # noqa: S101 - built in _cmd_crawl_press
    names = ", ".join(repr(_printable(str(name))) for name in listed)
    return [
        f"letting rows named exactly {names} through for the deny words inside the"
        " name (except_phrases in the settings file; any other deny word still"
        " refuses the row)"
    ]


def _press_scroll_text(plan: dict[str, object]) -> list[str]:
    """The plan line about scrolling lists (none for a plan without the key).

    It names where the choice came from and the limits, and says that an app's
    own view can react to the wheel; scrolling is off unless asked for.
    """
    if "scroll_lists" not in plan:
        return []
    if plan["scroll_lists"]:
        origin = (
            "settings file" if plan.get("scroll_lists_source") == "file" else "--scroll"
        )
        answer = (
            f"yes ({origin}), at most {plan['scrolls_per_screen']} per screen,"
            f" wheel amount {plan['scroll_amount']}; an app's own view, or a window"
            " that appears just before the wheel, can react to it (see"
            " docs/safety.md)"
        )
    elif plan.get("scroll_input") is False:
        answer = "no (this device's input does not list the wheel scroll)"
    else:
        answer = "no"
    return [f"scroll lists with the mouse wheel: {answer}"]


def _notify_plan_text(plan: dict[str, object]) -> list[str]:
    """The plan line about what happens when the run needs a person (none
    for a plan without the key)."""
    if "notify_device" not in plan:
        return []
    vibrate = f"vibrate the device once ({DEFAULT_VIBRATE_MS} ms)"
    show = "show a desktop notification"
    steps = {
        (False, False): "",
        (True, False): f" and {vibrate}",
        (False, True): f" and {show}",
        (True, True): f", {show} and {vibrate}",
    }[bool(plan["notify_device"]), bool(plan.get("notify_desktop"))]
    return [f"notify: ring the terminal{steps} when a person is needed"]


def _press_because_text(plan: dict[str, object], settings: str) -> str:
    """The plan line that says why the run presses."""
    if plan["press_source"] == "file":
        return f"pressing because: press = true in {_printable(_shown(settings))}"
    return "pressing because: --press"


def _press_out_text(plan: dict[str, object], settings: str) -> str:
    """The plan line with the run folder and where it came from."""
    source = (
        f"runs_dir in {_printable(_shown(settings))}"
        if plan["out_source"] == "file"
        else "--out"
    )
    return f"run folder: {_shown(str(plan['out']))} ({source})"


def _press_limits_text(plan: dict[str, object]) -> str:
    """The plan line with each limit and where it came from."""
    limits = plan["limits"]
    sources = plan["limits_source"]
    assert isinstance(limits, dict)  # noqa: S101 - built in _cmd_crawl_press
    assert isinstance(sources, dict)  # noqa: S101
    shown = ", ".join(
        f"{name} {limits[name]} ({_limit_source_text(name, sources[name])})"
        for name in _PRESS_LIMITS
    )
    return f"limits: {shown}"


# The plan line about the first action, by whether it force-stops the app.
_RESTART_PLAN: Final = {
    True: (
        "start: the app is stopped first (am force-stop --user current), then"
        " its launcher activity is started; what it had not saved is lost"
        " (--no-restart skips the force-stop)"
    ),
    False: (
        "start: the app is not stopped first; its launcher activity is started"
        " (the app may show its first screen)"
    ),
}


# The package of the system's lock screen and notification shade.
_SYSTEM_UI: Final = "com.android.systemui"


def _other_apps_text(other_apps: tuple[tuple[str, int], ...]) -> str:
    """The packages the run landed on, each with its count, as one list."""
    return ", ".join(
        f"{_printable(name)} {'once' if count == 1 else f'{count} times'}"
        for name, count in other_apps
    )


def _press_hints(
    result: CrawlResult,
    *,
    package: str,
    back: bool,
    file_says_back: bool = False,
    unreadable: str = "stop",
) -> list[str]:
    """Advice for the endings a real device runs into; only those that apply.

    `package` is the target app and `back` whether BACK was allowed on
    screens of other apps. `file_says_back` is whether the settings file turns
    it on, so that a run with BACK off for this run only (by
    ``--no-back-on-other-screens``) is not told to set what is already set.
    `unreadable` is the run's ``on_unreadable_screen``.
    """
    hints: list[str] = []
    hints.extend(row_part_notes(result.row_parts))
    if result.unreadable_relaunches:
        # The device answered the restart's start (the run then ended, by
        # unreadable_restarted or by a limit or stop that came first).
        hints.append(
            "a screen could not be read (3 failed dumps in a row), so the app was"
            " restarted once and the run ended there (on_unreadable_screen ="
            ' "relaunch"); start a new run to continue the crawl (last screen'
            f" read: {result.last_screen_id or 'none'})"
        )
    elif result.unreadable_screens:
        hints.append(_UNREADABLE_NOT_RESTARTED)
    refused = dict(result.not_sent)
    if refused.get("cover_unknown"):
        unknown = result.cover_unknown or "unknown"
        # Only a refusal the window list reader made has a rule to diagnose.
        diagnose = (
            f", rule {result.cover_rule}; uiprobe diagnose tap-window shows where"
            " without printing device values"
            if result.cover_rule is not None
            else ""
        )
        hints.append(
            f"the window at a tap point could not be read on this device ({unknown}"
            f"{diagnose}); --no-tap-window-check turns the check off, but then an"
            " overlay of another app over the point can receive a tap"
        )
    if not result.repin:
        hints.append(
            "the boot id of this device could not be read, so a renumbered"
            " adb connection ends the run instead of being followed, and so"
            " does any failed adb exchange with the device, even on the same"
            " connection"
        )
    front = result.last_foreground
    if (
        result.stop_reason == "relaunch_limit"
        and not back
        and front is not None
        and front != package
        and result.other_apps
    ):
        how = (
            "without --no-back-on-other-screens, back_on_other_screens = true in"
            " the settings file"
            if file_says_back
            else "--back-on-other-screens (or back_on_other_screens = true under"
            " [rules] in the settings file)"
        )
        hints.append(
            "the restarts kept ending on screens of other apps"
            f" ({_other_apps_text(result.other_apps)}); {how} presses BACK on"
            " such a screen (up to twice before it restarts the app), and that"
            " BACK reaches whichever window has the input focus, not the app"
            " being crawled"
        )
    if (
        result.stop_reason == "relaunch_limit"
        and front == package
        and result.last_focus == _SYSTEM_UI
    ):
        hints.append(
            f"the app was in front, but a window of {_SYSTEM_UI} had the input"
            " focus: if the screen is off or locked, turn it on and unlock it;"
            " if the notification shade or another System UI window is open,"
            " close it; then run again"
        )
    if result.stop_reason == "dump_failed_repeatedly":
        hints.append(
            "uiautomator dump kept failing; a screen that never settles (a value"
            " that changes every second, an animation) makes it fail, so avoid"
            f" that screen (app in front at the last read: {_printable(str(front))},"
            f" last screen read: {result.last_screen_id or 'none'})"
            + _dump_failed_suffix(result, unreadable)
        )
    return hints


def _dump_failed_suffix(result: CrawlResult, unreadable: str) -> str:
    """The end of the hint after ``dump_failed_repeatedly``: why the run did
    not go on (`unreadable` is the run's ``on_unreadable_screen``)."""
    if "malformed" in result.failed_dumps:
        return (
            "; the dump came back as XML the parser refused (a malformed"
            " hierarchy), and on_unreadable_screen never acts on that"
        )
    if unreadable == "stop":
        return (
            '; [rules] on_unreadable_screen = "relaunch" restarts the app once'
            " instead, then ends the run"
        )
    return (
        "; nothing was sent because the 3 failed reads were not one clean"
        " streak (a timeout, the device proven again, another window or app"
        " in front, or one that could not be read)"
    )


# The note about a restart that was decided and did not happen (as in
# summary.txt).
_UNREADABLE_NOT_RESTARTED: Final = (
    "a screen could not be read (3 failed dumps in a row): the restart of the"
    " app was decided but not sent or not answered"
)


def _press_result_text(
    result: CrawlResult, hints: list[str], moves: int, *, planned: str | None = None
) -> str:
    """The summary; `planned` is the plan's folder when the run used another."""
    refused = ", ".join(f"{reason} {count}" for reason, count in result.not_sent)
    folder = f"run folder: {_shown(str(result.out))}"
    if planned is not None:  # only when another crawl took the planned name
        folder += f" (the planned name {_shown(planned)} was taken)"
    lines = [
        f"stopped: {result.stop_reason}",
        f"actions: {result.actions} (started; those not sent included)",
        f"screens: {result.screens}",
        f"not sent: {refused or 'none'}",
        f"transport moves: {moves}",
        folder,
    ]
    lines.extend(f"note: {hint}" for hint in hints)
    return "\n".join(lines)


def _press_json(
    plan: dict[str, object], result: CrawlResult, hints: list[str], moves: int
) -> dict[str, object]:
    row_parts: dict[str, object] = {}
    if plan.get("press_row_part_of_switch_rows") == "active":
        row_parts["switch_row_parts"] = {
            "results": [
                {
                    "action_id": found.action_id,
                    "toggled": found.toggled,
                    "screen_id": found.screen_id,
                    "before": found.before,
                    "after": found.after,
                    "reason": found.reason,
                    "late": found.late,
                }
                for found in result.row_parts
            ],
            "stopped": result.row_parts_stopped,
        }
    return {
        "schema": CRAWL_RUN_SCHEMA,
        **plan,
        **row_parts,
        "out": str(result.out),
        "stop_reason": result.stop_reason,
        "actions": result.actions,
        "screens": result.screens,
        "not_sent": dict(result.not_sent),
        "repins": moves,
        "repin": result.repin,
        "other_apps": [
            {"package": name, "count": count} for name, count in result.other_apps
        ],
        **(
            {}
            if plan.get("on_unreadable_screen", "stop") == "stop"
            else {
                "unreadable_screens": {
                    "count": result.unreadable_screens,
                    "relaunch": result.unreadable_relaunches,
                }
            }
        ),
        "needs_person": result.needs_person,
        "notes": hints,
    }
