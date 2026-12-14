"""`_ScreenMixin`: reading the screen, screenshots and the launcher activity."""

from __future__ import annotations

import re
from typing import Final

from uiprobe.adb import quote_args
from uiprobe.device.displays import parse_active_display
from uiprobe.device.failure import _EXIT_SUFFIX, EXIT_MARKER, _escaped_line, _lines
from uiprobe.device.readstate import _ReadState
from uiprobe.errors import LaunchFailedError, ScreenshotFailedError
from uiprobe.packagename import MAX_PACKAGE_LENGTH, PACKAGE_PATTERN, check_package
from uiprobe.pngfile import check_png

# The read-only command that names the device's home activity (``pkg/.Activity``
# on its last line); sent through the shell path of `Device`, once at the start
# of a run that lists a package.
HOME_COMMAND: Final = (
    "cmd package resolve-activity --brief"
    " -a android.intent.action.MAIN -c android.intent.category.HOME"
)


# The first line `screencap` prints, as text before the image, on a device with
# more than one display, with its newline (matched whole, not by its start).
MULTIPLE_DISPLAYS_WARNING: Final = (
    b"[Warning] Multiple displays were found, but no display id was specified!"
    b" Defaulting to the first display found, however this default is not"
    b" guaranteed to be consistent across captures. A display id should be"
    b" specified.\n"
)


# An app is started with ``am start -W --user current`` of its launcher
# activity, read first
# with ``cmd package resolve-activity --brief``. ``monkey -p PACKAGE -c
# android.intent.category.LAUNCHER 1`` is not used: it switched the system
# setting accelerometer_rotation (auto-rotate) from 0 to 1 on a Samsung API 36
# phone and on API 24 and 36 emulators, while ``am start -W`` left it as it was.
LAUNCHER_CATEGORY: Final = "android.intent.category.LAUNCHER"


# `screencap` prints nothing until the image is encoded, which a slow device
# can take longer than the client's 10 s silence limit.
SCREENSHOT_TIMEOUT: Final = 30.0


# The lines ``resolve-activity --brief`` prints before the component (captured
# on API 24 and 36 emulators and a Samsung API 36 phone:
# ``priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true``).
_RESOLVE_INFO = re.compile(
    r"priority=-?[0-9]{1,10} preferredOrder=-?[0-9]{1,10}"
    r" match=0x[0-9a-f]{1,8} specificIndex=-?[0-9]{1,10} isDefault=(?:true|false)"
)


# The class part of a component: dot-separated names of ASCII letters, digits,
# ``_`` and ``$``, optionally starting with ``.`` (short for the package).
_CLASS_NAME = re.compile(r"\.?[A-Za-z0-9_$]+(?:\.[A-Za-z0-9_$]+)*")


_MAX_CLASS_NAME: Final = 255


def _is_component(text: str, package: str) -> bool:
    """Whether `text` is ``PACKAGE/CLASS`` with exactly `package` before the
    slash and a class name of the accepted shape and length after it."""
    owner, slash, name = text.partition("/")
    return (
        slash == "/"
        and owner == package
        and len(name) <= _MAX_CLASS_NAME
        and _CLASS_NAME.fullmatch(name) is not None
    )


def _launcher_component(output: str, package: str) -> str | None:
    """Read the component from ``cmd package resolve-activity --brief ...;
    echo uiprobe-exit:$?`` output.

    Accepted: zero or more lines of the `_RESOLVE_INFO` form, then exactly one
    line ``PACKAGE/CLASS`` of `package`, then the line ``uiprobe-exit:0``,
    last (empty lines and one CR at each line end are ignored). Anything
    else is None: ``No activity found``, another exit status, and output that
    ends early (no marker line, so a component cut off at the end of the
    output is never taken).
    """
    lines = [line for line in _lines(output) if line]
    if len(lines) < 2 or lines[-1] != f"{EXIT_MARKER}0":
        return None
    *info, last = lines[:-1]
    if not all(_RESOLVE_INFO.fullmatch(line) for line in info):
        return None
    return last if _is_component(last, package) else None


def _home_package(output: str) -> str | None:
    """Read the home app's package from ``cmd package resolve-activity --brief
    -a android.intent.action.MAIN -c android.intent.category.HOME; echo
    uiprobe-exit:$?`` output.

    Accepted: zero or more lines of the `_RESOLVE_INFO` form, then exactly one
    line ``PACKAGE/CLASS`` with a valid package name (two or more segments)
    and class, then the line ``uiprobe-exit:0`` last (empty lines and one CR
    at each line end are ignored). The package is returned. Anything else is
    None, and the run is refused: no component, ``No activity found``, more
    than one component or any other line, another exit status, output that
    ends early (no marker), and ``android/...ResolverActivity`` (the answer
    when the system asks which home app to use), whose package has one
    segment.
    """
    lines = [line for line in _lines(output) if line]
    if len(lines) < 2 or lines[-1] != f"{EXIT_MARKER}0":
        return None
    *info, last = lines[:-1]
    if not all(_RESOLVE_INFO.fullmatch(line) for line in info):
        return None
    owner, slash, name = last.partition("/")
    valid = (
        slash == "/"
        and len(owner) <= MAX_PACKAGE_LENGTH
        and PACKAGE_PATTERN.fullmatch(owner) is not None
        and len(name) <= _MAX_CLASS_NAME
        and _CLASS_NAME.fullmatch(name) is not None
    )
    return owner if valid else None


def _png_error(data: bytes) -> ValueError | None:
    try:
        check_png(data)
    except ValueError as error:
        return error
    return None


class _ScreenMixin(_ReadState):
    """Reading the screen: screenshots and the launcher activity."""

    def screenshot(self) -> bytes:
        """Capture the screen as PNG bytes with ``screencap -p``.

        The bytes are checked in memory before they are returned, without
        decoding them (see `uiprobe.pngfile.check_png`): the signature, a
        well-formed header chunk, chunks that fit, image data and the closing
        chunk at the end. Nothing is
        written to the device or to this computer, and `dump` state is not
        touched.

        A screen that forbids screenshots (``FLAG_SECURE``, for example a
        private browser tab) gives empty output on older Android, and on newer
        Android a mostly black image; the latter is a valid PNG and is
        returned as it is.

        A device with more than one display (a foldable) makes ``screencap``
        print a text warning before the image. Then the physical id of the
        display that is on, which is the one the screen read (`dump`) uses, is
        read from ``dumpsys display`` (exactly one display must be on, and both
        places that name it must agree) and the screen is captured again with
        ``screencap -p -d ID``. Any output that is not a PNG
        and begins with the warning starts this, also one that is only the
        warning text. A device with one display sends only the first command.

        Raises:
            ScreenshotFailedError: The output is empty or is not a complete
                PNG image, or the display could not be told on a device with
                several (``details["reason"]`` is ``multiple_displays_unresolved``).
        """
        return _ScreenMixin._screenshot_and_display(self)[0]

    def _screenshot_and_display(self) -> tuple[bytes, int | None]:
        """Do what `screenshot` does; also return the logical display it took.

        The number is None unless ``screencap`` warned of several displays and
        the display that is on was found; then it is that display's logical
        number. The display text is parsed once, before the second capture.
        """
        data = self._screencap()
        error = _png_error(data)
        if error is None:
            return data, None
        if not data.startswith(MULTIPLE_DISPLAYS_WARNING):
            raise self._screenshot_failure(data, error) from error
        # A device with several displays warns in text and then shows the
        # first display it finds. Take the one that is on, which `dump` reads, by
        # its physical id instead.
        lit = parse_active_display(self._shell("dumpsys display", read_only=True))
        if lit is None:
            msg = (
                "this device has more than one display and uiprobe could not tell "
                "which display is on (the one the screen read, dump, uses), so no "
                "screenshot was taken; this happens, for example, when no display "
                "is on (the screen is off): if so, turn the screen on and try again"
            )
            raise ScreenshotFailedError(
                msg,
                details={
                    "reason": "multiple_displays_unresolved",
                    "bytes": len(data),
                },
            )
        physical, number = lit
        shot = self._screencap(physical)
        second = _png_error(shot)
        if second is not None:
            raise self._screenshot_failure(shot, second) from second
        return shot, number

    def _screencap(self, display: str | None = None) -> bytes:
        command = ["screencap", "-p"]
        if display is not None:
            command += ["-d", display]
        return self._call(
            lambda pin: self._client.exec_out(
                self.serial,
                quote_args(*command),
                timeout=SCREENSHOT_TIMEOUT,
                **pin,
            ),
            strict=False,
            changing=False,
        )

    @staticmethod
    def _screenshot_failure(data: bytes, error: ValueError) -> ScreenshotFailedError:
        reason = "empty" if not data else "invalid"
        return ScreenshotFailedError(
            f"{error}; the screen may forbid screenshots (for example a "
            "private browser tab), and its structure can still be dumped "
            "with uiprobe dump",
            details={"reason": reason, "bytes": len(data)},
        )

    def display_for_image(self, width: int, height: int) -> tuple[int, int] | None:
        """Return the display size that `dump` reports, turned like an image.

        The size comes from ``wm size``, as in `dump`. A screenshot has no
        rotation of its own, so the size is turned to the orientation of an
        image that is `width` x `height` pixels (a square image keeps the
        natural orientation). None means the size could not be read.
        """
        size = self._display_size(0)
        if size is None:
            return None
        if width != height and (width > height) != (size[0] > size[1]):
            return (size[1], size[0])
        return size

    def launcher_activity(self, package: str) -> str:
        """Return the launcher activity of `package` as ``PACKAGE/CLASS``.

        It sends ``cmd package resolve-activity --brief -c
        android.intent.category.LAUNCHER PACKAGE; echo uiprobe-exit:$?`` (a
        read: nothing on the device changes). The output must be zero or more
        lines like ``priority=0 preferredOrder=0 match=0x108000
        specificIndex=-1 isDefault=true``, then exactly one line
        ``PACKAGE/CLASS`` with exactly `package` before the slash and a class
        of dot-separated parts of ASCII letters, digits, ``_`` and ``$`` (it
        may start with ``.``; at most 255 characters), then the line
        ``uiprobe-exit:0`` last, so output cut short and another exit status
        are refused. Empty lines and one CR at each line end are ignored. The
        CLASS is returned as printed, often in the short form ``.Name``.

        Raises:
            TypeError, ValueError: `package` is not a valid package name
                (before the adb server is contacted).
            LaunchFailedError: Anything else was printed (``No activity
                found`` for a package that is not installed or has no
                launcher activity, another package, more lines);
                ``details["reason"]`` is ``launcher_unreadable`` and
                ``details["output"]`` the first line that is not blank,
                stripped, cut to 200 characters and escaped.
            AdbError: The adb protocol or the command failed.
        """
        if isinstance(package, str):
            package = str.__str__(package)
        return self._launcher_activity(check_package(package))

    def home_package(self) -> str | None:
        """Return the package of the device's home app, None when not readable.

        It sends `uiprobe.also_target.HOME_COMMAND` followed by ``; echo
        uiprobe-exit:$?`` (a read: nothing on the device changes) and takes
        the package of the last line before the marker (``pkg/.Activity``).
        None means the output was not of that form (another exit status, no
        component, ``android`` when the system asks which home app to use).

        Raises:
            AdbError: The adb protocol or the command failed.
            AdbServerUnavailableError: The adb server cannot be reached.
            DeviceNotFoundError: The device is gone.
            DeviceOfflineError: The device is offline.
            DeviceUnauthorizedError: The device has not authorized this host.
        """
        return _home_package(
            self._shell_text(HOME_COMMAND + _EXIT_SUFFIX, read_only=True)
        )

    def _launcher_activity(self, package: str, *, strict: bool = False) -> str:
        """Read the launcher activity; `strict` sends the read only to a device
        that needs no new proof (as a request that changes it)."""
        output = self._shell_text(
            quote_args(
                "cmd",
                "package",
                "resolve-activity",
                "--brief",
                "-c",
                LAUNCHER_CATEGORY,
                package,
            )
            + _EXIT_SUFFIX,
            strict=strict,
            read_only=True,
        )
        component = _launcher_component(output, package)
        if component is not None:
            return component
        first = _escaped_line(output)
        details: dict[str, object] = {
            "package": package,
            "reason": "launcher_unreadable",
            "output": first,
        }
        msg = (
            f"the launcher activity of {package} could not be read on this device,"
            f" so it was not started; the output began '{first}'"
        )
        raise LaunchFailedError(msg, details=details)


def _stock_screenshot(device: object) -> bool:
    """Return True when ``device``'s ``screenshot`` is this module's own method.

    The command line then uses the internal variant that also tells which
    display was taken; a replaced ``screenshot`` (a subclass, or a test that
    patched it) is called instead, as before.
    """
    return getattr(type(device), "screenshot", None) is _ScreenMixin.screenshot
