"""The ``init`` command of ``uicrawl``: the settings file with every default."""

from __future__ import annotations

import argparse  # noqa: TC003 (the handlers take the parsed namespace)

from adbwire._json import dumps
from uicrawl.settings import IncompleteFileError, write_default_settings
from uiprobe._clishared import _emit, _printable, _UsageError

INIT_SCHEMA = "uiprobe.init/1"


def _cmd_init(args: argparse.Namespace) -> int:
    path: str = args.path
    shown = _printable(path)
    if (
        args.serial is not None
        or args.adb is not None
        or args.adb_server is not None
        or not args.start_server
    ):
        msg = (
            "init takes no device options (-s, --adb, --adb-server, --no-start-server)"
        )
        raise _UsageError(msg)
    try:
        write_default_settings(path)
    except FileExistsError:
        msg = f"{shown} already exists; uicrawl never overwrites it"
        raise _UsageError(msg) from None
    except IncompleteFileError as exc:
        msg = (
            f"{shown} was created but could not be written completely:"
            f" {_printable(str(exc))}; the file may be incomplete, so delete it"
            " and run uicrawl init again"
        )
        raise _UsageError(msg) from None
    except (OSError, ValueError) as exc:
        msg = f"{shown} cannot be created: {_printable(str(exc))}"
        raise _UsageError(msg) from None
    if args.json:
        _emit(dumps({"schema": INIT_SCHEMA, "path": path}))
    else:
        _emit(shown)
    return 0
