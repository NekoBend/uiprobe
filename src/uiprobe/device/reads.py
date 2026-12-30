"""`_ReadsMixin`: reading the screen and the device's properties."""

from __future__ import annotations

import contextlib
import re
import secrets
from datetime import UTC, datetime
from typing import Final

from adbwire.adb import ascii_int, quote_args
from adbwire.packagename import check_package
from adbwire.select import _OPTIONAL_ERRORS
from uiprobe.device.focus import _read_input_shown, _several_displays
from uiprobe.device.parse import _activity_name, _parse_wm_size
from uiprobe.device.readstate import _ReadState
from uiprobe.errors import AdbError, DumpError, UiprobeError
from uiprobe.model import Screen, parse_uiautomator_dump
from uiprobe.packageuid import PackageUid, parse_package_uid


class _NoDumpError(DumpError):
    """A `DumpError` where no dump came out: ``uiautomator dump`` did not say
    it dumped, or the dump file it wrote was missing or empty.

    The code, message and details are those of the `DumpError` raised there
    before this class existed; only the crawl tells it apart (a timeout and an
    XML the parser refuses are plain `DumpError`), to count the failure toward
    ``Policy.on_unreadable_screen``.
    """


DUMP_DIRECTORY: Final = "/data/local/tmp"


DUMP_MESSAGE_LIMIT: Final = 500
DUMP_REASON_LIMIT: Final = 200

# Terminal control sequences a device could print: CSI and OSC (7-bit and the
# 8-bit CSI), escapes with intermediate bytes (``ESC ( B``), and any other
# two-character escape.
_CONTROL_SEQUENCE: Final = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x9b[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"
    r"|\x1b[ -/]+[0-~]"
    r"|\x1b[@-_]"
)
_ERROR_PREFIX: Final = re.compile(r"^error:\s*", re.IGNORECASE)
DUMP_REASON_INPUT_LIMIT: Final = 4096

# The whole first line in which mkdir says that it failed, or the shell that it has
# no mkdir (``/system/bin/sh: mkdir: not found``, also with a line number in it).
# When mkdir fails nothing else runs, so the output begins with that line.
_MKDIR_FAILED: Final = re.compile(
    r"\s*(?:(?:/\S*/)?sh: (?:(?:line )?[^\s:]+: )?)?mkdir: [^\S\n]*\S[^\n]*\n"
)


def dump_failure_reason(output: str) -> str:
    """Return the reason a failed ``uiautomator dump`` printed, made safe to show.

    The text comes from the device, so it is cleaned strictly: terminal
    control sequences go, whitespace of any kind becomes one space, every
    character that is not printable (control, format, unassigned, surrogate) is
    dropped, an ``ERROR:`` at the very start is removed, and the result is cut
    to `DUMP_REASON_LIMIT` characters. Only the first `DUMP_REASON_INPUT_LIMIT`
    characters of `output` are looked at, so a huge reply costs nothing. Empty
    when nothing is left.
    """
    text = _CONTROL_SEQUENCE.sub(" ", output[:DUMP_REASON_INPUT_LIMIT])
    text = "".join(
        " " if c.isspace() else c for c in text if c.isspace() or c.isprintable()
    )
    text = _ERROR_PREFIX.sub("", " ".join(text.split()))
    return text[:DUMP_REASON_LIMIT].strip()


# `uiautomator dump` prints nothing until it finishes, and on an animating
# screen it can wait about 10 s for the UI to settle before it gives up. The
# client's 10 s silence limit would fire first, so the dump gets its own.
DUMP_TIMEOUT: Final = 60.0


class _ReadsMixin(_ReadState):
    """Reading the screen and the device's properties."""

    def api_level(self) -> int | None:
        """Return the Android API level, or None when it cannot be read.

        A failure of the adb server or the device is not an error here and is not
        remembered, so a later call tries again.
        """
        if not self._api_level_known:
            try:
                text = self._shell(
                    "getprop ro.build.version.sdk", read_only=True
                ).strip()
            except _OPTIONAL_ERRORS:
                return None
            self._api_level = ascii_int(text)
            self._api_level_known = True
        return self._api_level

    def is_emulator(self) -> bool:
        """Return True only when the device is an emulator.

        ``getprop ro.kernel.qemu`` must print exactly ``1`` (surrounding
        whitespace and a CR are ignored). An empty answer, ``0`` or anything
        else is not an emulator. A failure is never read as an answer.

        Raises:
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.
        """
        return self._shell("getprop ro.kernel.qemu", read_only=True).strip() == "1"

    def package_uid(self, package: str) -> PackageUid | None:
        """Return the app id the system gave `package` and whether the package
        shares it, None when not readable.

        Reads ``userId=`` or ``appId=`` and ``sharedUser=`` from the
        package's own stanza of ``dumpsys package <package>`` (see
        `uiprobe.packageuid`); a package that is not installed, or whose
        stanzas disagree, gives None. The app id is the uid of the package's
        windows for Android user 0 only. It can change when the app is
        installed again.

        Raises:
            TypeError, ValueError: `package` is not a valid package name
                (before any request).
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.
        """
        if isinstance(package, str):
            package = str.__str__(package)
        check_package(package)
        text = self._shell(quote_args("dumpsys", "package", package), read_only=True)
        return parse_package_uid(text, package)

    def keyboard_shown(self) -> bool | None:
        """Return whether the soft keyboard is shown, or None when unknown.

        Reads ``mInputShown`` from ``dumpsys input_method``. None means no line
        claims the field, a claiming line is malformed (an app may print one),
        or the claiming lines disagree.

        Raises:
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.
        """
        return _read_input_shown(self._shell("dumpsys input_method", read_only=True))

    def dump(self, *, details: bool = True) -> Screen:
        """Capture the current screen with ``uiautomator dump``.

        The returned `Screen` becomes this device's latest screen: `tap`
        accepts only elements of that screen. A failed dump keeps the previous
        one.

        With `details` True (the default) the activity (``dumpsys window``) and
        the API level (``getprop``) are read too. With `details` False those two
        reads are skipped and `Screen.activity` and `Screen.api_level` are None;
        the display size (``wm size``) and everything the visibility and cover
        checks need are still read. `Screen.screen_id` includes the activity, so
        it can differ from the id of a full dump of the same screen.

        Raises:
            TypeError: `details` is not a bool (nothing is sent).
            DumpError: The folder for the dump could not be made on the device,
                uiautomator failed or timed out, or its XML is unusable.
                When it printed a reason, the message ends with ``(the device
                said: ...)`` and ``details["device_reason"]`` holds the same
                cleaned text.
        """
        if not isinstance(details, bool):
            msg = f"details must be a bool, not {type(details).__name__}"
            raise TypeError(msg)
        xml = self._dump_xml()
        try:
            parsed = parse_uiautomator_dump(xml)
        except DumpError as error:
            if xml.strip():
                raise  # an XML the parser refuses
            # The dump file was missing or empty: the same error as before,
            # told apart for the crawl (see `_NoDumpError`).
            raise _NoDumpError(error.message, details=error.details) from error
        elements = parsed.elements
        tops = [e for e in elements if e.parent is None]
        package = tops[0].package if tops else ""
        measured = self._display_size(parsed.rotation)
        display = measured or (
            max((e.bounds.right for e in tops), default=0),
            max((e.bounds.bottom for e in tops), default=0),
        )
        activity = None
        if details:
            component = self._focused_component(package)
            if component is not None:
                activity = _activity_name(package, component)
        screen = Screen(
            serial=self.serial,
            captured_at=datetime.now(UTC).astimezone().replace(microsecond=0),
            package=package,
            activity=activity,
            api_level=self.api_level() if details else None,
            display=display,
            elements=tuple(elements),
            rotation=parsed.rotation,
        )
        self._latest_screen = screen
        self._latest_display_measured = measured is not None
        return screen

    def _dump_xml(self) -> bytes:
        """Dump the screen into a new folder of its own, read the file, remove both.

        Only the shell user can enter the folder. The clean-up is the default: the
        name has 64 random bits made for this dump, so a folder of that name is this
        dump's own, while a dump that times out or loses its connection is common
        and would otherwise leave the text of the screen on the device. Only the
        complete message that mkdir did not make the folder prevents the clean-up.
        """
        folder = f"{DUMP_DIRECTORY}/uiprobe-{secrets.token_hex(8)}"
        path = f"{folder}/screen.xml"
        made = True
        try:
            output = self._run_uiautomator(path)
            if "dumped to" not in output:
                made = _MKDIR_FAILED.match(output) is None
                details: dict[str, object] = {
                    "output": output.strip()[:DUMP_MESSAGE_LIMIT]
                }
                message = (
                    "uiautomator dump failed"
                    if made
                    else "the folder for the dump could not be made on the device"
                )
                reason = ""
                with contextlib.suppress(Exception):
                    reason = dump_failure_reason(output)
                if reason:
                    details["device_reason"] = reason
                    message += f" (the device said: {reason})"
                raise _NoDumpError(message, details=details)
            return self._call(
                lambda pin: self._client.exec_out(
                    self.serial, quote_args("cat", path), **pin
                ),
                strict=False,
                changing=False,
            )
        finally:
            if made:
                with contextlib.suppress(UiprobeError):
                    self._shell(
                        quote_args("rm", "-f", path)
                        + "; "
                        + quote_args("rmdir", folder),
                        read_only=True,
                    )

    def _run_uiautomator(self, path: str) -> str:
        """Make the folder of `path` and run ``uiautomator dump`` into `path`.

        Without ``-p`` mkdir fails when the folder exists, and then nothing is
        dumped.

        Only a timeout while reading its output, after the service answered
        OKAY, is a `DumpError`; a stall in the handshake stays an `AdbError`.
        """
        folder = path.rpartition("/")[0]
        try:
            return self._shell_text(
                quote_args("mkdir", "-m", "700", folder)
                + " && "
                + quote_args("uiautomator", "dump", path),
                timeout=DUMP_TIMEOUT,
                read_only=True,
            )
        except AdbError as error:
            if (
                error.details.get("reason") != "timeout"
                or error.details.get("stage") != "output"
            ):
                raise
            raise DumpError(
                "uiautomator dump timed out",
                details={
                    "reason": "timeout",
                    "timeout_seconds": error.details.get("timeout_seconds"),
                },
            ) from error

    def _display_size(self, rotation: int) -> tuple[int, int] | None:
        """Return the current logical display size, or None when unreadable."""
        try:
            size = _parse_wm_size(self._shell("wm size", read_only=True))
        except _OPTIONAL_ERRORS:
            return None
        if size is None:
            return None
        # `wm size` reports the natural orientation.
        return (size[1], size[0]) if rotation in {1, 3} else size

    def _note_dump(self, lines: list[str]) -> bool:
        """Whether a ``dumpsys window`` read shows several displays; once one
        has, `displays_seen` stays True until `forget_displays` (a crawl run
        calls it when it starts)."""
        several = _several_displays(lines)
        if several:
            self._several_seen = True
        return several
