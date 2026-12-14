"""The commands of ``uidrive``: tap, swipe, key and type."""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)
import contextlib
import re
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, NamedTuple

from adbwire._json import dumps
from adbwire.packagename import check_package
from stateset.clipboard import JAR_MAY_REMAIN
from uidrive.cli.configpath import _check_config_path, _is_missing
from uidrive.cli.parser import _MAX_MS, PROGRAM
from uidrive.clipboard import fixed_failure
from uidrive.device import Device
from uidrive.gestures import (
    DEFAULT_PRESS_MS,
    DEFAULT_SWIPE_MS,
    MAX_PRESS_MS,
    DisplaySizeUnknownError,
)
from uidrive.keyrules import KeyRules, read_key_rules
from uidrive.keys import RefusedKeys, _key_code
from uidrive.settingsfile import SETTINGS_FILE, SettingsError, _shown
from uidrive.text import CLIPBOARD_TEXT_LIMIT, _clipboard_text, _text_pieces
from uiprobe._clishared import _emit, _printable, _single_serial, _UsageError, _warn
from uiprobe.errors import UiprobeError
from uiprobe.model import _describe

if TYPE_CHECKING:
    from collections.abc import Sequence

    from uiprobe.model import Element


ACTION_SCHEMA = "uiprobe.action/1"


_MAX_COORDINATE = 32767


_COORDINATE_RE = re.compile(r"[0-9]{1,5}")


_DIRECTIONS = ("up", "down", "left", "right")


def _parse_xy(values: Sequence[str], option: str = "--xy") -> tuple[int, int]:
    """Read a point option (``--xy``, ``--from``, ``--to``) as two integers.

    Each is a plain decimal integer from 0 to 32767; `option` names the option
    in the error.
    """
    numbers: list[int] = []
    for value in values:
        number = int(value) if _COORDINATE_RE.fullmatch(value) else -1
        if not 0 <= number <= _MAX_COORDINATE:
            msg = (
                f"{option} needs two integers from 0 to {_MAX_COORDINATE}, "
                f"not {value!r}"
            )
            raise _UsageError(msg)
        numbers.append(number)
    return numbers[0], numbers[1]


def _parse_press_ms(values: list[str] | None, *, long: bool) -> int:
    """Read ``--press-ms``: plain decimal integers from 0 to 200, not with --long.

    The option may be repeated; every value must be valid and the last one wins.
    """
    if values is None:
        return DEFAULT_PRESS_MS
    if long:
        msg = "--press-ms cannot be combined with --long"
        raise _UsageError(msg)
    numbers: list[int] = []
    for value in values:
        number = int(value) if re.fullmatch(r"[0-9]{1,3}", value) else -1
        if not 0 <= number <= MAX_PRESS_MS:
            msg = f"--press-ms needs an integer from 0 to {MAX_PRESS_MS}, not {value!r}"
            raise _UsageError(msg)
        numbers.append(number)
    return numbers[-1]


def _cmd_tap(args: argparse.Namespace) -> int:
    selected = (args.text, args.resource_id, args.desc)
    by_element = any(value is not None for value in selected)
    if args.xy is not None and by_element:
        msg = "--xy cannot be combined with --text, --id or --desc"
        raise _UsageError(msg)
    if args.xy is None and not by_element:
        msg = "give --xy X Y, or at least one of --text, --id, --desc"
        raise _UsageError(msg)
    xy = None if args.xy is None else _parse_xy(args.xy)
    long: bool = args.long
    press_ms = _parse_press_ms(args.press_ms, long=long)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    element: Element | None = None
    element_json: dict[str, object] | None = None
    if xy is None:
        # The activity and the API level are not used here: skip their reads.
        screen = device.dump(details=False)
        element = screen.find_one(
            text=args.text, resource_id=args.resource_id, desc=args.desc
        )
        point = screen.tap_point(element)
        element_json = screen._element_dict(element)  # noqa: SLF001
        if "disabled" in element.flags:
            _warn(f"{element.id} is disabled; pressing it anyway", program=PROGRAM)
    else:
        point = xy
    pressed = device.tap(point, long=long, press_ms=press_ms)
    verb = "long-tapped" if long else "tapped"
    if args.json:
        payload: dict[str, object] = {
            "schema": ACTION_SCHEMA,
            "action": "long_tap" if long else "tap",
            "point": list(pressed),
        }
        if element_json is not None:
            payload["element"] = element_json
        _emit(dumps(payload))
    else:
        where = f"{pressed[0]},{pressed[1]}"
        if element is None:
            _emit(f"{verb} {where}")
        else:
            _emit(f"{verb} {_printable(_describe(element))} at {where}")
    return 0


def _parse_ms(value: str | None) -> int:
    """Read ``--ms``: a plain decimal integer from 1 to 10000."""
    if value is None:
        return DEFAULT_SWIPE_MS
    number = int(value) if re.fullmatch(r"[0-9]{1,5}", value) else 0
    if not 1 <= number <= _MAX_MS:
        msg = f"--ms needs an integer from 1 to {_MAX_MS}, not {value!r}"
        raise _UsageError(msg)
    return number


def _swipe_arguments(
    args: argparse.Namespace,
) -> tuple[tuple[int, int] | None, tuple[int, int] | None, int, bool]:
    """Check the swipe options; return from, to, duration and by-element."""
    by_element = any(v is not None for v in (args.text, args.resource_id, args.desc))
    if (args.from_xy is None) != (args.to_xy is None):
        msg = "--from and --to must be given together"
        raise _UsageError(msg)
    if args.from_xy is not None and args.direction is not None:
        msg = "--from and --to cannot be combined with --direction"
        raise _UsageError(msg)
    if args.direction is None and by_element:
        msg = "--text, --id and --desc need --direction"
        raise _UsageError(msg)
    if args.direction is None and args.from_xy is None:
        msg = "give --from X Y --to X Y, or --direction up, down, left or right"
        raise _UsageError(msg)
    if args.direction is not None and args.direction not in _DIRECTIONS:
        msg = (
            f"--direction must be one of up, down, left, right, not {args.direction!r}"
        )
        raise _UsageError(msg)
    duration = _parse_ms(args.ms)
    if args.from_xy is None:
        return None, None, duration, by_element
    start = _parse_xy(args.from_xy, "--from")
    end = _parse_xy(args.to_xy, "--to")
    if start == end:
        msg = "--from and --to are the same point; a swipe must move (use tap)"
        raise _UsageError(msg)
    return start, end, duration, by_element


def _cmd_swipe(args: argparse.Namespace) -> int:
    start, end, duration, by_element = _swipe_arguments(args)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    element: Element | None = None
    element_json: dict[str, object] | None = None
    if start is None or end is None:
        if not by_element:
            # Only the display size is needed: skip the full dump.
            try:
                start, end = device.scroll_display(args.direction, duration_ms=duration)
            except DisplaySizeUnknownError:
                device.dump(details=False)
                start, end = device.scroll(args.direction, duration_ms=duration)
        else:
            screen = device.dump(details=False)
            element = screen.find_one(
                text=args.text, resource_id=args.resource_id, desc=args.desc
            )
            element_json = screen._element_dict(element)  # noqa: SLF001
            if "disabled" in element.flags:
                _warn(f"{element.id} is disabled; scrolling it anyway", program=PROGRAM)
            start, end = device.scroll(
                args.direction, within=element, duration_ms=duration
            )
    else:
        start, end = device.swipe(start, end, duration_ms=duration)
    if args.json:
        payload: dict[str, object] = {
            "schema": ACTION_SCHEMA,
            "action": "swipe",
            "from": list(start),
            "to": list(end),
            "duration_ms": duration,
        }
        if args.direction is not None:
            payload["direction"] = args.direction
        if element_json is not None:
            payload["element"] = element_json
        _emit(dumps(payload))
    else:
        line = f"swiped {start[0]},{start[1]} -> {end[0]},{end[1]} in {duration} ms"
        if element is not None:
            line += f" on {_printable(_describe(element))}"
        _emit(line)
    return 0


def _key_rules(args: argparse.Namespace) -> KeyRules | None:
    """Return what ``[keys]`` of the settings file says for ``key``, or None to
    use the built-in lists (no ``--config`` and no ``./uiprobe.toml``).

    Only ``[keys]`` and the two version numbers are checked
    (`read_key_rules`): an error in another table does not stop ``key``. A
    file that cannot be read or is not valid TOML is a usage error, and the
    warnings about ``[keys] remove`` go to stderr.
    """
    _check_config_path(args.config)
    path = args.config
    if path is None:
        if _is_missing(SETTINGS_FILE):
            return None
        path = SETTINGS_FILE
    try:
        rules = read_key_rules(path)
    except SettingsError as exc:
        raise _UsageError(_printable(str(exc))) from None
    for warning in rules.warnings:
        _warn(_printable(warning), program=PROGRAM)
    return rules


def _cmd_key(args: argparse.Namespace) -> int:
    rules = _key_rules(args)
    refused = (
        None
        if rules is None
        else RefusedKeys(
            frozenset(rules.refused_keys),
            rules.refused_key_prefixes,
            _shown(str(rules.source)),
        )
    )
    _key_code(args.name, refused)  # a bad name is a usage error before any contact
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    sent = device.key(args.name, refused=refused)
    if args.json:
        _emit(dumps({"schema": ACTION_SCHEMA, "action": "key", "key": sent}))
    else:
        _emit(f"pressed key {sent}")
    return 0


def _stdin_text() -> str:
    """Read the text for ``type --text-stdin``: UTF-8, one final newline dropped."""
    limit = CLIPBOARD_TEXT_LIMIT * 4 + 8  # bytes: 1000 characters at most
    stream = sys.stdin
    if stream is None:
        msg = "--text-stdin needs standard input, and there is none"
        raise _UsageError(msg)
    raw = stream.buffer.read(limit + 1)
    if len(raw) > limit:
        msg = (
            f"the text on standard input has more than {CLIPBOARD_TEXT_LIMIT}"
            " characters"
        )
        raise _UsageError(msg)
    text: str | None = None
    with contextlib.suppress(UnicodeDecodeError):
        text = raw.decode("utf-8")  # a failure is reported below, with no context
    if text is None:
        msg = "the text on standard input is not valid UTF-8"
        raise _UsageError(msg)
    if text.endswith("\r\n"):
        return text[:-2]
    return text.removesuffix("\n")


def _type_text_argument(args: argparse.Namespace) -> str:
    """The text of ``type``: the argument, or standard input with --text-stdin."""
    if not args.text_stdin:
        if args.text is None:
            msg = "TEXT is missing (give it as an argument, or use --text-stdin)"
            raise _UsageError(msg)
        return str.__str__(args.text)
    if args.via is None:
        msg = "--text-stdin is only for --via clipboard"
        raise _UsageError(msg)
    if args.text is not None:
        msg = "give TEXT as an argument or with --text-stdin, not both"
        raise _UsageError(msg)
    return _stdin_text()


def _cmd_type(args: argparse.Namespace) -> int:
    via: str | None = args.via
    package: str | None = args.package
    if via is None and package is not None:
        msg = "--package is only for --via clipboard"
        raise _UsageError(msg)
    text = _type_text_argument(args)
    if via is None:
        _text_pieces(text)  # a bad text is a usage error before any server contact
    else:
        _clipboard_text(text)  # a bad text or package is a usage error, as above
        if package is not None:
            package = check_package(package)
    device = _type_device(args)
    warnings: list[str] = []
    pasted: _Pasted | None = None
    if via is None:
        device.type_text(text)
    else:
        # without --package the route reads the app in front and uses it
        result = device.paste_text(text, package=package)
        if not result.jar_removed:
            warnings.append(JAR_MAY_REMAIN)
        origin = "given" if package is not None else "foreground"
        pasted = _Pasted(result.package, origin)
    _report_type(args, device, len(text), warnings, pasted)
    return 0


class _Pasted(NamedTuple):
    """The package a ``--via clipboard`` paste selected and checked, and where
    it came from: ``given`` (``--package``) or ``foreground`` (the app in
    front)."""

    package: str
    origin: str


def _type_device(args: argparse.Namespace) -> Device:
    """Choose the device for ``type``. For ``--via clipboard`` a failure of the
    adb listing is reported in fixed words, as everything else of the route."""
    serial = _single_serial(args)
    failure: UiprobeError | None = None
    try:
        return Device(
            serial,
            adb_server=args.adb_server,
            adb=args.adb,
            start_server=args.start_server,
        )
    except UiprobeError as error:
        if args.via is None:
            raise
        failure = fixed_failure(error)
    raise failure


def _report_type(
    args: argparse.Namespace,
    device: Device,
    length: int,
    warnings: list[str],
    pasted: _Pasted | None,
) -> None:
    """Print the result of ``type``, and the warnings on standard error.

    `pasted` is set for ``--via clipboard``: the JSON names the package and
    its origin, and the line names the package when it was the app in front.
    """
    if args.json:
        payload: dict[str, object] = {
            "schema": ACTION_SCHEMA,
            "action": "type",
            "length": length,
        }
        if args.via is not None:
            payload["via"] = args.via
        if pasted is not None:
            payload["package"] = pasted.package
            payload["package_from"] = pasted.origin
        if args.via is None:  # the clipboard route prints no device identifier
            payload["device"] = {"serial": device.serial}
        payload["captured_at"] = (
            datetime.now(UTC).astimezone().isoformat(timespec="seconds")
        )
        if warnings:
            payload["warnings"] = warnings
        _emit(dumps(payload))
    elif args.via is None:
        _emit(f"typed {length} characters")
    elif pasted is not None and pasted.origin == "foreground":
        _emit(
            f"typed {length} characters via {args.via} into {pasted.package},"
            " the app in front (checked)"
        )
    else:
        _emit(f"typed {length} characters via {args.via} (checked)")
    for warning in warnings:
        _warn(warning, program=PROGRAM)
