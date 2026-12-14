"""The commands of ``uiprobe``: devices, dump, find and screenshot."""

from __future__ import annotations

import argparse  # noqa: TC003 (a runtime import in the former cli.py)
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from adbwire._json import dumps
from uiprobe._clishared import _emit, _printable, _single_serial, _UsageError
from uiprobe.device import Device, DeviceDetails, device_details, devices
from uiprobe.device.screen import _stock_screenshot  # uiprobe's own
from uiprobe.model import MAX_CANDIDATES
from uiprobe.pngfile import PngFileError, check_new_path, check_png, save_png

if TYPE_CHECKING:
    from collections.abc import Sequence

    from adbwire.adb import DeviceInfo
    from uiprobe.model import Element, Screen


FIND_SCHEMA = "uiprobe.find/1"


SCREENSHOT_SCHEMA = "uiprobe.screenshot/1"


# Draft name of the field that gives the size of the display that is on.
DISPLAY_ON_FIELD = "display_on"


def _device_json(details: DeviceDetails) -> dict[str, object]:
    info = details.info
    entry: dict[str, object] = {"serial": info.serial, "state": info.state}
    if info.model is not None:
        entry["model"] = info.model
    if details.api_level is not None:
        entry["api_level"] = details.api_level
    if details.emulator is not None:
        entry["emulator"] = details.emulator
    return entry


def _devices_text(found: Sequence[DeviceInfo]) -> str:
    rows = [("SERIAL", "STATE", "MODEL")]
    rows.extend((d.serial, d.state, d.model or "") for d in found)
    rows = [tuple(_printable(cell) for cell in row) for row in rows]
    widths = [max(len(row[i]) for row in rows) for i in range(2)]
    lines = [f"{a:<{widths[0]}}  {b:<{widths[1]}}  {c}".rstrip() for a, b, c in rows]
    return "\n".join(lines)


def _cmd_devices(args: argparse.Namespace) -> int:
    options = {
        "adb_server": args.adb_server,
        "adb": args.adb,
        "start_server": args.start_server,
    }
    if args.json:
        payload = {
            "schema": "uiprobe.devices/1",
            "devices": [_device_json(d) for d in device_details(**options)],
        }
        _emit(dumps(payload))
    else:
        _emit(_devices_text(devices(**options)))
    return 0


def _cmd_dump(args: argparse.Namespace) -> int:
    if args.brief and args.json:
        msg = "--brief is a text view and cannot be combined with --json"
        raise _UsageError(msg)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    screen = device.dump()
    _emit(screen.to_json(indent=2) if args.json else screen.to_tree(brief=args.brief))
    return 0


def _find_text(screen: Screen, found: list[Element]) -> str:
    noun = "element matches" if len(found) == 1 else "elements match"
    lines = [f"{len(found)} {noun}  ({screen.screen_id})"]
    lines.extend(screen._describe_line(element) for element in found[:MAX_CANDIDATES])  # noqa: SLF001
    if len(found) > MAX_CANDIDATES:
        lines.append(f"... {len(found) - MAX_CANDIDATES} more not shown")
    return "\n".join(lines)


def _cmd_find(args: argparse.Namespace) -> int:
    criteria = {
        key: value
        for key, value in (
            ("text", args.text),
            ("resource_id", args.resource_id),
            ("content_desc", args.desc),
        )
        if value is not None
    }
    if not criteria:
        msg = "give at least one of --text, --id, --desc"
        raise _UsageError(msg)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    screen = device.dump()
    found = screen.find(text=args.text, resource_id=args.resource_id, desc=args.desc)
    if args.json:
        payload = {
            "schema": FIND_SCHEMA,
            "screen_id": screen.screen_id,
            "criteria": criteria,
            "total": len(found),
            "elements": [screen._element_dict(e) for e in found[:MAX_CANDIDATES]],  # noqa: SLF001
        }
        _emit(dumps(payload, indent=2))
    else:
        _emit(_find_text(screen, found))
    return 0


def _check_new_file(path: str) -> None:
    """Refuse what `save_png` would refuse before the device is asked.

    That is an empty path, anything at the path (also a broken link) and, on
    Windows, a path that names a stream of a file.
    """
    shown = _printable(path)
    if not path:
        msg = "-o PATH must not be empty"
        raise _UsageError(msg)
    try:
        check_new_path(path)
    except FileExistsError:
        msg = f"-o {shown}: already exists; give a new file name"
        raise _UsageError(msg) from None
    except ValueError as error:
        msg = f"-o {shown}: {error}"
        raise _UsageError(msg) from None
    except OSError as error:
        msg = f"cannot check {path}: {error.strerror or error}"
        details = {"path": path, "created": False}
        raise PngFileError(msg, details=details) from error


def _cmd_screenshot(args: argparse.Namespace) -> int:
    path = args.output
    _check_new_file(path)
    device = Device(
        _single_serial(args),
        adb_server=args.adb_server,
        adb=args.adb,
        start_server=args.start_server,
    )
    # The internal variant also tells which display was taken; a Device whose
    # screenshot() was replaced (a subclass or a test) keeps that method.
    if _stock_screenshot(device):
        png, lit_number = Device._screenshot_and_display(device)  # noqa: SLF001 - uiprobe's own
    else:
        png, lit_number = device.screenshot(), None
    captured_at = datetime.now(UTC).astimezone()
    width, height = check_png(png)
    # Asked before the file is made, so that nothing slow or failing comes
    # between saving and reporting the saved file.
    display = device.display_for_image(width, height) if args.json else None
    # Only when several displays were reported and the one that is on is not
    # display 0 (a closed foldable): the image's own size.
    display_on = (width, height) if args.json and lit_number not in {None, 0} else None
    try:
        save_png(path, png)
    except FileExistsError:
        msg = f"-o {_printable(path)}: already exists; give a new file name"
        raise _UsageError(msg) from None
    if args.json:
        payload: dict[str, object] = {
            "schema": SCREENSHOT_SCHEMA,
            "captured_at": captured_at.isoformat(timespec="seconds"),
            "device": {"serial": device.serial},
            "path": path,
            "bytes": len(png),
            "width": width,
            "height": height,
        }
        if display is not None:
            payload["display"] = {"width": display[0], "height": display[1]}
        if display_on is not None:
            payload[DISPLAY_ON_FIELD] = {
                "width": display_on[0],
                "height": display_on[1],
            }
        _emit(dumps(payload, indent=2))
    else:
        _emit(f"saved {_printable(path)} ({width}x{height}, {len(png)} bytes)")
    return 0
