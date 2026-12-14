"""Read-only preview of what a crawl would press on the screen showing now."""

from __future__ import annotations

from dataclasses import dataclass

from adbwire.packagename import MAX_PACKAGE_LENGTH, PACKAGE_PATTERN, check_package

# Imported at run time, not only for type checking, so that
# typing.get_type_hints() resolves the annotations of the public API.
from uicrawl.guards import (
    Judgement,
    Policy,
    judge,
)
from uiprobe.device import Device  # noqa: TC001
from uiprobe.model import Screen  # noqa: TC001

__all__ = [
    "MAX_PACKAGE_LENGTH",
    "PACKAGE_PATTERN",
    "Preview",
    "check_package",
    "preview",
]


@dataclass(frozen=True)
class Preview:
    """What a crawl would press on one screen.

    ``package`` is the target package, ``screen`` the screen that was judged,
    ``foreground`` the package in front when it was read (None: unknown),
    ``keyboard_shown`` whether the soft keyboard was shown (None: unknown) and
    ``judgement`` one decision per clickable element.
    """

    package: str
    screen: Screen
    foreground: str | None
    keyboard_shown: bool | None
    judgement: Judgement


def preview(device: Device, package: str, policy: Policy | None = None) -> Preview:
    """Show what a crawl of `package` would press on the screen showing now.

    Nothing is pressed or launched and no file is written on this computer:
    the device sees only the commands of ``Device.dump``, ``Device.foreground``
    and ``Device.keyboard_shown`` (the dump writes its own temporary file on
    the device and tries to remove it afterwards; if the removal fails, the
    file can stay on the device). It acts on whatever is showing now; it does
    not start the app or bring it to the front. When the foreground app is not
    `package` (or is unknown), every candidate gets ``outside_target_app``,
    except on a screen over the element limit, where every candidate gets only
    ``screen_too_large``.

    The reads happen in this order: ``device.dump()``, then
    ``device.foreground()``, then ``device.keyboard_shown()``; then the screen
    is judged with `uicrawl.guards.judge`. `policy` None means ``Policy()``.

    Raises:
        TypeError: `package` is not a str, or `policy` is neither None nor a
            `Policy`.
        ValueError: `package` does not follow the Android package rule (see
            `PACKAGE_PATTERN`; two or more dot-separated segments, at most 255
            characters), or two elements of the screen have the same id, or
            ``policy.also_target`` lists the system UI, a fixed home app,
            `package` itself, a duplicate or a bad name (`AlsoTargetError`,
            before the device is read), or the device's home app is listed or
            cannot be read (`AlsoTargetError`; read once, only when the list
            is not empty; a transport failure raises its own error).
        UiprobeError: The device reads fail; the errors of `Device.dump`,
            `Device.foreground` and `Device.keyboard_shown` propagate
            unchanged.
    """
    check_package(package)
    if policy is None:
        policy = Policy()
    elif not isinstance(policy, Policy):
        msg = f"policy must be a Policy or None, not {type(policy).__name__}"
        raise TypeError(msg)
    if policy.also_target:
        # The checks that need no device: a listed system UI, fixed home app,
        # the target itself, a duplicate or a bad name never marks an element
        # pressable (the device's own home app is checked by a pressing run
        # and by `uicrawl crawl --dry-run`).
        from uicrawl.also_target import check_also_target

        check_also_target(package, policy.also_target)
        # And the device's own home app, read once before the screen: an
        # unreadable one refuses too (fail closed), as in a pressing run.
        from uicrawl.also_target import check_home

        check_home(policy.also_target, device.home_package())
    screen = device.dump()
    foreground = device.foreground()
    keyboard = device.keyboard_shown()
    judgement = judge(screen, package, policy, foreground=foreground)
    return Preview(package, screen, foreground, keyboard, judgement)
