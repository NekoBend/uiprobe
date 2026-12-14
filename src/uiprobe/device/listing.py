"""`devices` and `device_details`: the device listings of uiprobe's tools.

They are adbwire's listings with uiprobe's own variable that names adb,
``UIPROBE_ADB``, read before ``ADBWIRE_ADB`` when adb is looked for (see
`adbwire.adb.find_adb`). Every `Device` of uiprobe's tools reads the same
variable (`UIPROBE_ADB`).
"""

from __future__ import annotations

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the two functions.
import os  # noqa: TC003
from typing import Final

from adbwire import select
from adbwire.adb import DeviceInfo  # noqa: TC001
from adbwire.select import DeviceDetails  # noqa: TC001

# uiprobe's own variable that names the adb executable.
UIPROBE_ADB: Final = "UIPROBE_ADB"


def devices(
    *,
    adb_server: str | None = None,
    adb: str | os.PathLike[str] | None = None,
    start_server: bool = True,
) -> list[DeviceInfo]:
    """List the devices the adb server knows, in every state."""
    return select.devices(
        adb_server=adb_server,
        adb=adb,
        start_server=start_server,
        tool_variable=UIPROBE_ADB,
    )


def device_details(
    *,
    adb_server: str | None = None,
    adb: str | os.PathLike[str] | None = None,
    start_server: bool = True,
) -> list[DeviceDetails]:
    """List the devices and ask each ready one for its API level and kind.

    One client and one device listing serve every query. A property that
    cannot be read is None; it never fails the listing.
    """
    return select.device_details(
        adb_server=adb_server,
        adb=adb,
        start_server=start_server,
        tool_variable=UIPROBE_ADB,
    )
