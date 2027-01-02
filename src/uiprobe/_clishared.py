"""The parts that the command lines of uiprobe, stateset, uidrive and uicrawl share.

A private module: no name here is part of the public API. It holds what
every program does the same way, so that each program's own module holds only
its parser, its handlers and what it does beyond these rules:

* the exit status of every error code (`EXIT_CODES`);
* the output: printing (`_emit`, `_flush`), the ``uiprobe.error/1`` object
  and the error line (`_fail`, `_report`), the warning line (`_warn`), and a
  closed output pipe; an error or warning line starts with the name of the
  program that prints it (`program`, which every one of these takes);
* the usage errors and the parser that raises them instead of exiting
  (`_UsageError`, `_GuidedUsageError`, `_Parser`), the ``--version`` option
  and the top-level parser (`_new_parser`);
* the device options before and after the command (`_add_common_options`,
  `_single_serial`, `_command_index`, `_device_option_after_type`);
* running one program (`_Program`, `_run`): its name, reading the command
  line, the handler, and the report of a failure with its exit code;
* the stream set-up and flush of a console entry point (`_main`).

Results go to stdout; progress and warnings go to stderr. With ``--json``
every failure is one ``uiprobe.error/1`` object on stdout. A closed output
pipe, on the success path or while an error is being reported, ends with
status 1 and nothing more is written to the closed stream.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import io
import os
import stat
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, NoReturn, Protocol, TextIO, override

from adbwire._json import dumps
from uiprobe.errors import UiprobeError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


# The exit status of every error code, as docs/output.md lists them (0 is
# success and has no code). The error classes carry only their code; every
# command line of the family takes the status from here
# (tests/test_exit_codes.py checks the table against the docs and the classes).
EXIT_CODES: Final[dict[str, int]] = {
    "internal_error": 1,
    "file_error": 1,
    "run_folder_error": 1,
    "usage_error": 2,
    "adb_server_unavailable": 3,
    "device_not_found": 4,
    "multiple_devices": 4,
    "device_offline": 5,
    "device_unauthorized": 5,
    "adb_error": 10,
    "dump_failed": 11,
    "element_not_found": 12,
    "element_not_visible": 12,
    "multiple_elements": 13,
    "input_failed": 14,
    "launch_failed": 15,
    "screenshot_failed": 16,
    "not_emulator": 17,
    "state_failed": 18,
    "interrupted": 130,
}

# The schema of the error object every command line prints with ``--json``.
ERROR_SCHEMA: Final = "uiprobe.error/1"

# (code, exit code) pairs for failures that only the command line produces.
USAGE_ERROR: Final = ("usage_error", EXIT_CODES["usage_error"])
INTERRUPTED: Final = ("interrupted", EXIT_CODES["interrupted"])
INTERNAL_ERROR: Final = ("internal_error", EXIT_CODES["internal_error"])


# --- Output -----------------------------------------------------------------


def _printable(text: str) -> str:
    """Escape characters that must not reach a terminal raw."""
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode("ascii")
        for c in text
    )


def _flush(stream: TextIO) -> None:
    """Flush `stream`; a closed output raises ``BrokenPipeError`` as in `_emit`."""
    try:
        stream.flush()
    except OSError as exc:
        if isinstance(exc, BrokenPipeError) or not _is_closed_output(exc, stream):
            raise
        raise BrokenPipeError(errno.EPIPE, "the output was closed") from exc


def _exit_code(error: UiprobeError) -> int:
    """Return the exit status of `error`, by its code (`EXIT_CODES`); a code
    the table does not know is an unexpected error (1)."""
    return EXIT_CODES.get(error.code, INTERNAL_ERROR[1])


def _error_object(
    code: str, message: str, details: dict[str, object] | None = None
) -> dict[str, object]:
    error: dict[str, object] = {"code": code, "message": message}
    if details:
        error["details"] = details
    return {"schema": ERROR_SCHEMA, "error": error}


def _fail(
    kind: tuple[str, int],
    message: str,
    *,
    as_json: bool,
    program: str,
    details: dict[str, object] | None = None,
) -> int:
    """Report an error that has no `UiprobeError` as `program`; return its exit
    code."""
    code, status = kind
    return _report(
        _error_object(code, message, details),
        status,
        as_json=as_json,
        program=program,
    )


def _is_pipe(stream: TextIO | None) -> bool:
    """Return True if `stream` is backed by a pipe; False when that cannot be told."""
    if stream is None:
        return False
    try:
        return stat.S_ISFIFO(os.fstat(stream.fileno()).st_mode)
    except (AttributeError, OSError, ValueError):
        return False


def _is_closed_output(exc: OSError, stream: TextIO | None) -> bool:
    """Return True if `exc`, raised by writing or flushing `stream`, means the
    reader is gone.

    POSIX reports a closed pipe as ``BrokenPipeError`` (EPIPE). Windows reports
    the same condition as ``OSError`` with EINVAL, which Python does not turn
    into ``BrokenPipeError``. EINVAL is accepted only on Windows, only for
    errors raised while writing or flushing our own output (see `_emit` and
    `_flush_streams`), and only when the stream is a pipe: on a file or a
    console it is an ordinary unexpected error. (``os.fstat`` reports a Windows
    pipe as a FIFO.)
    """
    if isinstance(exc, BrokenPipeError):
        return True
    return sys.platform == "win32" and exc.errno == errno.EINVAL and _is_pipe(stream)


def _emit(text: str, *, stream: TextIO | None = None) -> None:
    """Print `text` and a newline; a closed output raises ``BrokenPipeError``.

    All command output must go through here: on Windows an EINVAL from a raw
    write cannot be told apart from an unrelated EINVAL, so only writes made
    here are recognised as a closed output.
    """
    target = sys.stdout if stream is None else stream
    try:
        print(text, file=target)
    except OSError as exc:
        if isinstance(exc, BrokenPipeError) or not _is_closed_output(exc, target):
            raise
        raise BrokenPipeError(errno.EPIPE, "the output was closed") from exc


def _report(
    error: dict[str, object], status: int, *, as_json: bool, program: str
) -> int:
    """Print the error object `error`, or its line for `program`; return `status`.

    The program's name is passed with every report, never kept in a global,
    so programs run at once (in threads) each print their own name.
    """
    if as_json:
        _emit(dumps(error))
    else:
        inner = error["error"]
        message = inner["message"] if isinstance(inner, dict) else ""
        line = f"{program}: error: {_printable(str(message))}"
        _emit(line, stream=sys.stderr)
    return status


def _warn(text: str, *, program: str) -> None:
    """Print a warning line on stderr: `program`'s name, then `text` as given.

    `text` is printed as it is: escape what came from outside first.
    """
    _emit(f"{program}: warning: {text}", stream=sys.stderr)


def _json_requested(argv: Sequence[str]) -> bool:
    """Return True if ``--json`` is among the options, i.e. before any ``--``.

    Everything after ``--`` is an operand for the command, never an option.
    """
    options = argv[: argv.index("--")] if "--" in argv else argv
    return "--json" in options


# --- Usage errors and the parser ----------------------------------------------


class _UsageError(Exception):
    """The command line could not be parsed."""


class _GuidedUsageError(_UsageError):
    """A usage error that tells what to do in several lines.

    Text output prints the lines one under the other; JSON output puts them
    in the message, joined by newlines, and the named parts in ``details``.
    """

    def __init__(self, lines: Sequence[str], details: dict[str, object]) -> None:
        super().__init__("\n".join(lines))
        self.lines = tuple(lines)
        self.details = details


class _Parser(argparse.ArgumentParser):
    """An argument parser that reports errors instead of exiting."""

    def error(self, message: str) -> NoReturn:
        raise _UsageError(message)


class _VersionAction(argparse.Action):
    """Print ``PROGRAM VERSION`` through `_emit` and exit with status 0.

    The version is the ``version`` the action is given (the ``__version__`` of
    the program's own package).

    argparse's own version action wraps the line to the terminal width and
    ignores a failed write; this one prints one line and lets a closed output
    end the run with status 1, like any other output.
    """

    def __init__(
        self, option_strings: Sequence[str], dest: str, *, version: str
    ) -> None:
        super().__init__(
            option_strings,
            dest,
            nargs=0,
            default=argparse.SUPPRESS,
            help="print the version and exit",
        )
        self.version = version

    @override
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        _emit(f"{parser.prog} {self.version}")
        parser.exit()


def _add_common_options(parser: argparse.ArgumentParser, *, in_command: bool) -> None:
    """Add the options every command shares.

    They are accepted before the command (``uiprobe -s X dump``, as with adb)
    and after it. The copies on the command have no default, so that a value
    given before the command is not overwritten when the command repeats none,
    and ``--serial`` has its own destination there so both are counted.
    """
    unset = argparse.SUPPRESS if in_command else None
    off = argparse.SUPPRESS if in_command else True
    serial_dest = "command_serial" if in_command else "serial"
    parser.add_argument(
        "-s",
        "--serial",
        dest=serial_dest,
        action="append",
        default=unset,
        help="device serial",
    )
    parser.add_argument("--adb", default=unset, help="path of the adb executable")
    parser.add_argument(
        "--adb-server", default=unset, help="adb server address, tcp:HOST:PORT"
    )
    parser.add_argument(
        "--no-start-server",
        dest="start_server",
        action="store_false",
        default=off,
        help="never start the adb server",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS if in_command else False,
        help="print JSON",
    )


def _new_parser(prog: str, version: str, *, epilog: str | None = None) -> _Parser:
    """Return the top-level parser of `prog`, with the options before a command.

    `version` is what ``--version`` prints after the program name.

    `epilog` is a line printed under the commands in the help, as it is
    written: it is never wrapped to the terminal width. (The top-level parser
    has no description, so the raw formatter changes nothing else.)
    """
    parser = _Parser(
        prog=prog,
        allow_abbrev=False,
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action=_VersionAction,
        version=version,
    )
    _add_common_options(parser, in_command=False)
    return parser


# --- The device options -------------------------------------------------------


# Options before the command that take a value: their value is not a command.
_TOP_OPTIONS_WITH_VALUE = frozenset({"-s", "--serial", "--adb", "--adb-server"})


_DEVICE_OPTIONS = ("--serial", "--adb", "--adb-server")


def _single_serial(args: argparse.Namespace) -> str | None:
    serials: list[str] = [
        *(args.serial or []),
        *(getattr(args, "command_serial", None) or []),
    ]
    if len(serials) > 1:
        msg = "--serial may be given only once"
        raise _UsageError(msg)
    return serials[0] if serials else None


def _command_index(argv: Sequence[str]) -> int | None:
    """Return where the command word is in `argv`, or None if there is none."""
    skip = False
    for index, word in enumerate(argv):
        if skip:
            skip = False
        elif word in _TOP_OPTIONS_WITH_VALUE:
            skip = True
        elif word == "--":
            return index + 1 if index + 1 < len(argv) else None
        elif word == "-" or not word.startswith("-"):
            return index
    return None


def _names_a_device_option(word: str) -> bool:
    """Whether argparse could read `word` as -s, --serial, --adb or --adb-server.

    That covers ``-s``, ``-sVALUE``, ``--serial=VALUE`` and every leading part
    of a long name (``--ser``, ``--adb-s``), whether or not argparse would
    accept the shortened form. A word with a space is read as text by
    argparse, so it is not one.
    """
    if " " in word:
        return False
    name = word.split("=", 1)[0]
    if name.startswith("-s"):
        return True
    return len(name) > 2 and any(option.startswith(name) for option in _DEVICE_OPTIONS)


def _device_option_after_type(words: Sequence[str]) -> bool:
    """Whether a device option comes in `words` before any ``--``."""
    for word in words:
        if word == "--":
            return False
        if _names_a_device_option(word):
            return True
    return False


# --- Running one program ------------------------------------------------------


class _InterruptReport(Protocol):
    """Report Ctrl+C for one program; return the exit code."""

    def __call__(self, exc: KeyboardInterrupt, *, as_json: bool) -> int: ...


class _EarlyReport(Protocol):
    """Answer a command line before it is parsed: an exit code, or None to go on."""

    def __call__(self, argv: Sequence[str], *, as_json: bool) -> int | None: ...


@dataclass(frozen=True, slots=True)
class _Program:
    """One command line: its name, its parser, its handlers and its own rules.

    `name` starts its error and warning lines (``uidrive: error: ...``).
    `build` returns the parser; `handlers` maps each command word to its
    handler, which returns the exit code. The hooks are what a program does
    beyond the shared rules; None means it does nothing more:

    * `hidden_words` gets the command line before it is parsed. It may raise
      a usage error at once, and it returns the message that replaces any
      error argparse reports (argparse quotes the words it cannot place),
      or None to let argparse's message through.
    * `usage_details` gets an error reported as ``usage_error`` and returns
      its ``details``, or None for none.
    * `interrupted` reports Ctrl+C (``KeyboardInterrupt``) and returns its
      exit code; without it the report is a plain ``interrupted``.
    * `before` gets the command line before it is parsed and may answer it
      with an exit code (it reports the failure itself), or return None to
      go on.
    """

    name: str
    build: Callable[[], _Parser]
    handlers: Mapping[str, Callable[[argparse.Namespace], int]]
    hidden_words: Callable[[Sequence[str]], str | None] | None = None
    usage_details: Callable[[Exception], dict[str, object] | None] | None = None
    interrupted: _InterruptReport | None = None
    before: _EarlyReport | None = None


def _parse_args(argv: Sequence[str], program: _Program) -> argparse.Namespace:
    """Read the command line with the parser of `program`.

    When the program's `hidden_words` gives a message for `argv`, an argparse
    error is replaced by it, raised outside the handler so that it chains to
    nothing that holds the arguments. ``--serial`` given twice is refused.
    """
    hidden = None if program.hidden_words is None else program.hidden_words(argv)
    try:
        args = program.build().parse_args(argv)
    except _UsageError:
        if hidden is None:
            raise
    else:
        _single_serial(args)
        return args
    raise _UsageError(hidden)


def _guided_failure(exc: _GuidedUsageError, *, as_json: bool, program: str) -> int:
    """Report a usage error that has several lines; return its exit code."""
    if as_json:
        return _fail(
            USAGE_ERROR,
            str(exc),
            as_json=True,
            program=program,
            details=exc.details,
        )
    for index, line in enumerate(exc.lines):
        prefix = f"{program}: error: " if index == 0 else ""
        _emit(prefix + _printable(line), stream=sys.stderr)
    return USAGE_ERROR[1]


def _report_interrupt(
    exc: KeyboardInterrupt, program: _Program, *, as_json: bool
) -> int:
    """Report Ctrl+C as `program` does; return its exit code."""
    if program.interrupted is not None:
        return program.interrupted(exc, as_json=as_json)
    return _fail(INTERRUPTED, "interrupted", as_json=as_json, program=program.name)


def _report_failure(exc: BaseException, program: _Program, *, as_json: bool) -> int:
    """Report `exc` the way the contract says; return the exit code."""
    if isinstance(exc, BrokenPipeError):
        # The reader of our output went away; there is nobody to tell.
        return INTERNAL_ERROR[1]
    if isinstance(exc, UiprobeError):
        return _report(
            _error_object(exc.code, exc.message, exc.details),
            _exit_code(exc),
            as_json=as_json,
            program=program.name,
        )
    if isinstance(exc, _GuidedUsageError):
        return _guided_failure(exc, as_json=as_json, program=program.name)
    if isinstance(exc, _UsageError | TypeError | ValueError):
        details = None if program.usage_details is None else program.usage_details(exc)
        return _fail(
            USAGE_ERROR,
            str(exc),
            as_json=as_json,
            program=program.name,
            details=details,
        )
    if isinstance(exc, KeyboardInterrupt):
        return _report_interrupt(exc, program, as_json=as_json)
    name = type(exc).__name__
    return _fail(
        INTERNAL_ERROR,
        f"unexpected {name}: {exc}",
        as_json=as_json,
        program=program.name,
        details={"type": name},
    )


def _run(argv: Sequence[str], program: _Program) -> int:
    """Run the command line `argv` (without the program name) as `program`;
    return the exit code."""
    as_json = _json_requested(argv)
    try:
        if program.before is not None:
            early = program.before(argv, as_json=as_json)
            if early is not None:
                return early
        args = _parse_args(argv, program)
        return program.handlers[args.command](args)
    except SystemExit as exc:
        # argparse exits for --help and --version; it never exits for an error
        # (see _Parser).
        return exc.code if isinstance(exc.code, int) else 0
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - last resort: never show a traceback
        try:
            return _report_failure(exc, program, as_json=as_json)
        except BrokenPipeError:
            # Reporting the error failed because its reader is gone. The rule
            # is the same as for a broken pipe on the success path: stop
            # writing and exit with status 1, whatever the error was. `_main`
            # redirects the broken descriptor; `_run` leaves descriptors alone.
            return INTERNAL_ERROR[1]


# --- The console entry point ----------------------------------------------------


def _configure_streams(argv: Sequence[str]) -> None:
    """Make the output safe to read: UTF-8 JSON, and no crash on odd characters.

    JSON is exchanged as UTF-8 (RFC 8259), whatever the locale says; on Windows
    a pipe would otherwise carry the ANSI code page and break the JSON. Text
    output keeps the locale's encoding, which is what a terminal expects.
    """
    json_mode = _json_requested(argv)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            if json_mode and stream is sys.stdout:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            else:
                stream.reconfigure(errors="backslashreplace")


def _discard_output(stream: TextIO) -> None:
    """Point `stream` at the null device so later writes cannot fail.

    This is what Python's documentation recommends after a broken pipe; it
    keeps the flush at interpreter shutdown from failing too.
    """
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return
    try:
        os.dup2(devnull, stream.fileno())
    except (AttributeError, OSError, ValueError):
        pass
    finally:
        os.close(devnull)


def _flush_streams(code: int) -> int:
    """Flush stdout and stderr now; discard the output of one whose reader is gone.

    Without this the buffered output fails to flush at interpreter shutdown,
    which ends the process with Python's own exit code 120 and a message. A
    stream that is None (its descriptor was closed at startup) has nothing to
    flush.
    """
    unexpected: OSError | None = None
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.flush()
        except OSError as exc:
            if not _is_closed_output(exc, stream):
                # Keep going: the other stream may still need discarding.
                unexpected = unexpected or exc
                continue
            _discard_output(stream)
            code = INTERNAL_ERROR[1]
        except ValueError:
            continue  # the stream was closed; nothing is left to lose
    if unexpected is not None:
        raise unexpected
    return code


def _main(program: _Program) -> NoReturn:
    """Run `program` on ``sys.argv`` as a console script and exit with its code."""
    argv = sys.argv[1:]
    try:
        _configure_streams(argv)
        code = _flush_streams(_run(argv, program))
    except KeyboardInterrupt:
        # Ctrl+C outside `_run`: while the streams are set up or flushed.
        code = _interrupted(as_json=_json_requested(argv), program=program.name)
    sys.exit(code)


def _interrupted(*, as_json: bool, program: str) -> int:
    """Report an interrupt that `_run` did not see; return its exit code.

    The exit code is always the interrupt's. Reporting and flushing are tried
    separately: when the report fails because the reader is gone, the
    buffered output must still be discarded, or the flush at interpreter
    shutdown fails and ends the process with Python's exit code 120.
    """
    # A second Ctrl+C or a gone reader: the exit code says it all.
    gone = (OSError, ValueError, KeyboardInterrupt)
    with contextlib.suppress(*gone):
        _fail(INTERRUPTED, "interrupted", as_json=as_json, program=program)
    with contextlib.suppress(*gone):
        _flush_streams(INTERRUPTED[1])
    return INTERRUPTED[1]
