"""The ``uiprobe`` command line.

Results go to stdout; progress and warnings go to stderr. With ``--json``
every failure is one ``uiprobe.error/1`` object on stdout. Exit codes: 0 ok,
1 unexpected, 2 usage, 3 adb server, 4 device not chosen, 5 device unusable,
130 interrupted, 10-19 specific to uiprobe. A closed output pipe, on the
success path or while an error is being reported, ends with status 1 and
nothing more is written to the closed stream.

JSON is written with terminal and bidirectional control characters escaped as
``\\uXXXX``; other text stays readable.
"""

from __future__ import annotations

import argparse  # noqa: TC003 (re-exported; the former cli.py imported it)
import contextlib
import errno
import io
import os
import re
import stat
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal, NoReturn, TextIO, override

from adbwire._json import dumps
from adbwire.pin import PIN_WAIT_STOPPED
from stateset.apps import DEFAULT_LAUNCH_TIMEOUT
from stateset.launch import MAX_LAUNCH_TIMEOUT
from uicrawl.crawl import Limits
from uicrawl.crawl_driver import (
    CrawlResult,
    _app_window,
    _check_device,
)
from uicrawl.crawl_driver import (
    crawl as crawl_run,
)
from uicrawl.crawl_preview import (
    MAX_PACKAGE_LENGTH,
    check_package,
)
from uicrawl.crawl_preview import (
    preview as make_preview,
)
from uicrawl.errors import NotEmulatorError
from uicrawl.guards import REASONS, Policy
from uicrawl.htmlfile import HtmlInterruptedError
from uicrawl.runlog import RunFolderError, _check_folder, _new_folder
from uicrawl.settings import (
    _DEFAULT_ACTIONS,
    _DEFAULT_DEPTH,
    _DEFAULT_MINUTES,
    SETTINGS_FILE,
    IncompleteFileError,
    InterruptedFileError,
    Settings,
    SettingsError,
    _folder_form_base,
    _shown,
    _without_trailing_separators,
    load_settings,
    policy_from_settings,
    write_default_settings,
)
from uidrive.clipboard import PasteInterrupted
from uidrive.gestures import (
    DEFAULT_PRESS_MS,
    DEFAULT_SWIPE_MS,
    MAX_PRESS_MS,
    DisplaySizeUnknownError,
)
from uidrive.keys import RefusedKeys, _key_code
from uidrive.text import TextNotTypedError, _text_pieces
from uiprobe import __version__
from uiprobe._clishared import (
    _DEVICE_OPTIONS,
    _TOP_OPTIONS_WITH_VALUE,
    _add_common_options,
    _command_index,
    _configure_streams,
    _device_option_after_type,
    _discard_output,
    _emit,
    _error_object,
    _fail,
    _flush,
    _flush_streams,
    _guided_failure,
    _GuidedUsageError,
    _interrupted,
    _is_closed_output,
    _is_pipe,
    _json_requested,
    _names_a_device_option,
    _parse_args,
    _Parser,
    _printable,
    _Program,
    _report,
    _report_failure,
    _UsageError,
    _VersionAction,
)
from uiprobe._clishared import _main as _main_program
from uiprobe._clishared import _run as _run_program
from uiprobe.cli.commands import (
    _COORDINATE_RE,
    _DIRECTIONS,
    _MAX_COORDINATE,
    _MAX_TIMEOUT_TEXT,
    _TIMEOUT_TEXT,
    ACTION_SCHEMA,
    FIND_SCHEMA,
    INIT_SCHEMA,
    SCREENSHOT_SCHEMA,
    _check_new_file,
    _cmd_devices,
    _cmd_dump,
    _cmd_find,
    _cmd_init,
    _cmd_key,
    _cmd_launch,
    _cmd_screenshot,
    _cmd_swipe,
    _cmd_tap,
    _cmd_type,
    _cmd_vibrate,
    _device_json,
    _devices_text,
    _find_text,
    _key_settings,
    _parse_ms,
    _parse_press_ms,
    _parse_timeout,
    _parse_xy,
    _single_serial,
    _swipe_arguments,
)
from uiprobe.cli.crawl_dry import (
    _MAX_RUN_NAME,
    _ON_WINDOWS,
    _PLAIN_PATH_RE,
    _PLAIN_WINDOWS_PATH_RE,
    CRAWL_PREVIEW_SCHEMA,
    _check_config_path,
    _check_plan_stream,
    _check_run_folder_leaf,
    _check_run_folder_parent,
    _crawl_policy,
    _crawl_settings,
    _CrawlSetup,
    _create_line,
    _decision_center,
    _detail_json,
    _detail_text,
    _file_press_out,
    _hint_path,
    _is_missing,
    _load_settings,
    _OutSource,
    _PressSource,
    _preview_guidance,
    _preview_json,
    _preview_text,
    _reasons_text,
    _refuse_press_only,
    _run_folder_parent,
    _run_stamp,
    _runs_dir_parent,
    _settings_warnings,
)
from uiprobe.cli.crawl_press import (
    _RESTART_PLAN,
    _SYSTEM_UI,
    CRAWL_RUN_SCHEMA,
    _cli_not_emulator,
    _cmd_crawl,
    _cmd_crawl_press,
    _limit_source_text,
    _LimitSource,
    _made_by_this_run,
    _press_because_text,
    _press_device_check,
    _press_hints,
    _press_json,
    _press_limits,
    _press_limits_text,
    _press_out_text,
    _press_plan_text,
    _press_result_text,
    _press_settle,
)
from uiprobe.cli.diagnose import (
    _DIAGNOSE_PACKAGE_MESSAGE,
    _DIAGNOSE_USAGE_MESSAGE,
    _cmd_diagnose,
    _crawl_owned,
    _diagnose_failure,
    _diagnose_on,
    _diagnose_package,
)
from uiprobe.cli.parser import (
    _DEFAULT_LIMITS,
    _MAX_MS,
    _NOT_CHECKED,
    _PRESS_LIMITS,
    _PRESS_SETTLE,
    _add_crawl_parser,
    _add_diagnose_parser,
    _add_launch_parser,
    _add_press_options,
    _add_type_parser,
    _bounded_int,
    _build_parser,
    _build_stateset_parser,
    _build_uicrawl_parser,
    _build_uidrive_parser,
    _press_only,
    _settle_seconds,
)
from uiprobe.cli.tree import _cmd_tree
from uiprobe.device import Device, DeviceDetails, device_details, devices
from uiprobe.errors import (
    ERROR_SCHEMA,
    INTERNAL_ERROR,
    INTERRUPTED,
    USAGE_ERROR,
    UiprobeError,
)
from uiprobe.model import MAX_CANDIDATES, _describe
from uiprobe.pngfile import (
    PngFileError,
    PngInterruptedError,
    check_new_path,
    check_png,
    depends_on_a_drive_folder,
    save_png,
)
from uiprobe.windowdiag import APP_CRAWL_TESTED, APP_UID_UNREADABLE, TapWindowDiagnosis

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


__all__ = ["main", "run", "stateset_main", "uicrawl_main", "uidrive_main"]


_HANDLERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "devices": _cmd_devices,
    "dump": _cmd_dump,
    "find": _cmd_find,
    "tap": _cmd_tap,
    "swipe": _cmd_swipe,
    "key": _cmd_key,
    "type": _cmd_type,
    "launch": _cmd_launch,
    "vibrate": _cmd_vibrate,
    "screenshot": _cmd_screenshot,
    "crawl": _cmd_crawl,
    "diagnose": _cmd_diagnose,
    "init": _cmd_init,
    "tree": _cmd_tree,
}


# argparse quotes the words it cannot place ("unrecognized arguments: two"),
# and with the type command those words can be part of the text.
_TYPE_USAGE_MESSAGE = (
    "the arguments could not be read (they are not shown, as they can hold the"
    " text to type); give TEXT as one quoted argument, after -- when it starts"
    " with -; for how to use it see uiprobe type --help"
)


_DEVICE_OPTION_AFTER_TYPE = (
    "-s, --serial, --adb and --adb-server go before the type command, as in"
    " uiprobe -s SERIAL type TEXT; after it they are refused (the value is not"
    " shown, as it can be part of the text to type). Give TEXT as one quoted"
    " argument, after -- when it starts with -"
)


def _type_words(argv: Sequence[str]) -> str | None:
    """The words of the ``type`` command are never shown (see `_parse`).

    A device option after ``type`` is refused at once; for any other argparse
    error the message is `_TYPE_USAGE_MESSAGE`. None when the command is not
    ``type``.
    """
    where = _command_index(argv)
    if where is None or argv[where] != "type":
        return None
    if _device_option_after_type(argv[where + 1 :]):
        raise _UsageError(_DEVICE_OPTION_AFTER_TYPE)
    return _TYPE_USAGE_MESSAGE


def _uiprobe_words(argv: Sequence[str]) -> str | None:
    """As `_type_words`; and the arguments are not shown either whenever they
    hold the word ``diagnose``, whose arguments can name the device.

    Any argv naming diagnose counts: an unknown option before it (--ser
    SERIAL) can make argparse take its value for the command and quote it.
    """
    hidden = _type_words(argv)
    if hidden is None and "diagnose" in argv:
        return _DIAGNOSE_USAGE_MESSAGE
    return hidden


def _usage_details(exc: Exception) -> dict[str, object] | None:
    """The ``details`` of a usage error: a text that cannot be typed has some."""
    return exc.details if isinstance(exc, TextNotTypedError) else None


def _program(build: Callable[[], _Parser]) -> _Program:
    """Return the program whose parser `build` returns.

    Every program runs the handlers of `_HANDLERS` and reports usage errors
    and Ctrl+C the same way. The words of ``type`` are hidden in the uiprobe
    and uidrive programs, and those of ``diagnose`` in the uiprobe program
    only; the stateset and uicrawl programs have neither command.
    """
    hidden_words = None
    if build is _build_parser:
        hidden_words = _uiprobe_words
    elif build is _build_uidrive_parser:
        hidden_words = _type_words
    return _Program(
        build,
        _HANDLERS,
        hidden_words=hidden_words,
        usage_details=_usage_details,
        interrupted=_interrupt_failure,
    )


def _parse(
    argv: Sequence[str], build: Callable[[], _Parser] = _build_parser
) -> argparse.Namespace:
    """Read the command line with the parser that `build` returns.

    When the command is ``type``, a device option after it is refused before
    anything else, and an argparse error is replaced by a message that shows
    none of the arguments, raised outside the handler so that it chains to
    nothing that holds them. The same replacement is made whenever the
    arguments hold the word ``diagnose``, whose arguments can name the
    device.
    """
    return _parse_args(argv, _program(build))


def _interrupt_failure(exc: KeyboardInterrupt, *, as_json: bool) -> int:
    """Report Ctrl+C, naming a file that was created and may be incomplete."""
    if isinstance(exc, InterruptedFileError):
        msg = (
            f"interrupted; {_printable(exc.path)} was created and may be"
            " incomplete, so delete it before running uiprobe init again"
        )
        return _fail(INTERRUPTED, msg, as_json=as_json)
    if isinstance(exc, PngInterruptedError | HtmlInterruptedError):
        shown = _printable(exc.path)
        msg = f"interrupted; {shown} was created and may be incomplete"
        details: dict[str, object] = {"path": exc.path, "created": True}
        return _fail(INTERRUPTED, msg, as_json=as_json, details=details)
    if isinstance(exc, PasteInterrupted):
        return _fail(INTERRUPTED, exc.message, as_json=as_json, details=exc.details)
    return _fail(INTERRUPTED, "interrupted", as_json=as_json)


def _failure_code(exc: BaseException, *, as_json: bool) -> int:
    """Report `exc` the way the contract says; return the exit code."""
    return _report_failure(exc, _program(_build_parser), as_json=as_json)


def run(argv: Sequence[str]) -> int:
    """Run the command line `argv` (without the program name); return the exit code."""
    return _run(argv, _build_parser)


def _run(argv: Sequence[str], build: Callable[[], _Parser]) -> int:
    """Run `argv` with the parser that `build` returns (see `run`)."""
    return _run_program(argv, _program(build))


def main() -> None:
    """Console-script entry point."""
    _main(_build_parser)


def stateset_main() -> None:
    """Console-script entry point of ``stateset``: ``launch`` and ``vibrate``.

    It runs the parser and the handlers of ``uiprobe launch`` and ``uiprobe
    vibrate``, so options, output, messages and exit codes are the same.
    """
    _main(_build_stateset_parser)


def uidrive_main() -> None:
    """Console-script entry point of ``uidrive``: ``tap``, ``swipe``, ``key``, ``type``.

    It runs the parser and the handlers of ``uiprobe tap``, ``uiprobe swipe``,
    ``uiprobe key`` and ``uiprobe type``, so options, output, messages, exit
    codes and the requests sent to the device are the same.
    """
    _main(_build_uidrive_parser)


def uicrawl_main() -> None:
    """Console-script entry point of ``uicrawl``: ``crawl``, ``init``, ``tree``.

    It runs the parser and the handlers of ``uiprobe crawl``, ``uiprobe init``
    and ``uiprobe tree``, so options, output, messages, exit codes, files
    written and the requests sent to the device are the same.
    """
    _main(_build_uicrawl_parser)


def _main(build: Callable[[], _Parser]) -> None:
    _main_program(_program(build))
