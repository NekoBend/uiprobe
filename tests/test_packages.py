"""The errors that uiprobe offers, and how it loads beside adbwire.

uiprobe offers the errors its API raises as the very classes of `uiprobe.errors`;
the list is written out here. It and adbwire import in either order, in a cold
import.
"""

from __future__ import annotations

import importlib
import itertools
import sys

import pytest

import adbwire.errors
import uiprobe.errors

PACKAGES = ("uiprobe", "adbwire")

# The errors of uiprobe's API: every device read can raise them.
READ_ERRORS = (
    "AdbError",
    "AdbServerUnavailableError",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DumpError",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "ScreenshotFailedError",
    "UiprobeError",
)


def test_uiprobe_offers_the_errors_of_its_api() -> None:
    offered = sorted(
        name
        for name in uiprobe.__all__
        if isinstance(getattr(uiprobe, name), type)
        and issubclass(getattr(uiprobe, name), uiprobe.errors.UiprobeError)
    )
    assert offered == sorted(READ_ERRORS)
    for name in READ_ERRORS:
        assert getattr(uiprobe, name) is getattr(uiprobe.errors, name), name


def test_uiprobe_offers_no_error_of_an_input() -> None:
    # adbwire holds the class, for the tools that send something.
    assert isinstance(adbwire.errors.InputFailedError, type)
    assert not hasattr(uiprobe, "InputFailedError")
    assert not hasattr(uiprobe.errors, "InputFailedError")


@pytest.fixture
def unloaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unload every package for the test; the originals come back after it."""
    for name in [n for n in sys.modules if n.split(".")[0] in PACKAGES]:
        monkeypatch.delitem(sys.modules, name)


@pytest.mark.usefixtures("unloaded")
@pytest.mark.parametrize("pair", list(itertools.permutations(PACKAGES, 2)))
def test_every_package_loads_after_any_other(pair: tuple[str, str]) -> None:
    for name in pair:
        importlib.import_module(name)
    for name in pair:
        assert name in sys.modules
