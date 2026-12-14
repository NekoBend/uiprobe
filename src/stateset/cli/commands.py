"""The commands of ``stateset``: launch and vibrate."""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)
import re
from datetime import UTC, datetime

from adbwire._json import dumps
from adbwire.packagename import check_package
from stateset.apps import DEFAULT_LAUNCH_TIMEOUT
from stateset.device import Device
from stateset.launch import MAX_LAUNCH_TIMEOUT
from stateset.vibrate import DEFAULT_VIBRATE_MS
from uiprobe._clishared import _emit, _single_serial, _UsageError

ACTION_SCHEMA = "uiprobe.action/1"


_MAX_TIMEOUT_TEXT = 32


_TIMEOUT_TEXT = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _parse_timeout(value: str | None) -> float:
    """Read ``--timeout``: a plain decimal number of seconds from 0 to 600.

    It has at most 32 characters. The range is checked on the exact decimal
    value, so a number just above 600 is refused even when it rounds to 600.
    """
    if value is None:
        return DEFAULT_LAUNCH_TIMEOUT
    shown = value if len(value) <= 40 else value[:40] + "..."
    msg = (
        "--timeout needs a plain decimal number of seconds from 0 to 600 (at"
        f" most {_MAX_TIMEOUT_TEXT} characters), not {shown!r}"
    )
    if len(value) > _MAX_TIMEOUT_TEXT or not _TIMEOUT_TEXT.fullmatch(value):
        raise _UsageError(msg)
    whole, _, fraction = value.partition(".")
    limit = int(MAX_LAUNCH_TIMEOUT)
    if int(whole) > limit or (int(whole) == limit and fraction.strip("0")):
        raise _UsageError(msg)
    return float(value)


def _cmd_launch(args: argparse.Namespace) -> int:
    package = check_package(args.package)
    timeout = _parse_timeout(args.timeout)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    device.launch(package, restart=args.restart, timeout=timeout)
    if args.json:
        payload: dict[str, object] = {
            "schema": ACTION_SCHEMA,
            "action": "launch",
            "package": package,
            "device": {"serial": device.serial},
            "restart": args.restart,
            "captured_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        }
        _emit(dumps(payload))
    else:
        _emit(f"launched {package}")
    return 0


def _cmd_vibrate(args: argparse.Namespace) -> int:
    # Every --ms was checked as it was read (`_vibrate_ms`); the last one counts.
    duration: int = DEFAULT_VIBRATE_MS if args.ms is None else args.ms
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    sent = device.vibrate(duration)
    if args.json:
        payload: dict[str, object] = {
            "schema": ACTION_SCHEMA,
            "action": "vibrate",
            "duration_ms": duration,
            "api_level": sent.api_level,
            "command": sent.command,
            "device": {"serial": device.serial},
        }
        _emit(dumps(payload))
    else:
        _emit(f"sent a {duration} ms vibration (API {sent.api_level}): {sent.command}")
    return 0
