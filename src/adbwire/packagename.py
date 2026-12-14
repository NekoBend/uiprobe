"""The Android package-name rule, shared by the device layers and the crawl."""

from __future__ import annotations

import re
from typing import Final

__all__ = ["MAX_PACKAGE_LENGTH", "PACKAGE_PATTERN", "check_package"]

# Android package rule: two or more dot-separated segments, each an ASCII
# letter followed by ASCII letters, digits or underscores; 255 characters at
# most in total (the length is checked apart, see `check_package`).
PACKAGE_PATTERN: Final = re.compile(
    r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", re.ASCII
)
MAX_PACKAGE_LENGTH: Final = 255


def check_package(package: object) -> str:
    """Return `package` when it follows the Android package rule.

    Raises:
        TypeError: `package` is not a str.
        ValueError: `package` has fewer than two segments, a segment that does
            not start with an ASCII letter or holds a character other than
            ASCII letters, digits and underscores, or is longer than 255
            characters.
    """
    if not isinstance(package, str):
        msg = f"package must be a str, not {type(package).__name__}"
        raise TypeError(msg)
    if len(package) > MAX_PACKAGE_LENGTH or not PACKAGE_PATTERN.fullmatch(package):
        shown = package if len(package) <= 80 else package[:80] + "..."
        msg = (
            f"not a valid package name: {shown!r} (two or more segments"
            " separated by dots, each an ASCII letter followed by letters,"
            f" digits or underscores; at most {MAX_PACKAGE_LENGTH} characters)"
        )
        raise ValueError(msg)
    return package
