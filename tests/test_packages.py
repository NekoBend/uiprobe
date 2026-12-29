"""The public names of each package of the distribution, and how they load.

Each package offers the errors its API raises as the very classes of
`uiprobe.errors` and `adbwire.errors`; the lists are written out here. Every
package imports on its own and in any order after the others, in a cold
import.
"""

from __future__ import annotations

import importlib
import itertools
import sys

import pytest

import adbwire.errors
import uiprobe.errors

PACKAGES = ("uiprobe", "adbwire", "adbguest", "stateset", "uidrive")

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
ERRORS = {
    "uiprobe": READ_ERRORS,
    "stateset": (*READ_ERRORS, "InputFailedError"),
    "uidrive": (*READ_ERRORS, "InputFailedError"),
}


@pytest.mark.parametrize("package", sorted(ERRORS))
def test_each_package_offers_the_errors_of_its_api(package: str) -> None:
    module = importlib.import_module(package)
    offered = sorted(
        name
        for name in module.__all__
        if isinstance(getattr(module, name), type)
        and issubclass(getattr(module, name), uiprobe.errors.UiprobeError)
    )
    assert offered == sorted(ERRORS[package])
    for name in ERRORS[package]:
        home = uiprobe.errors if hasattr(uiprobe.errors, name) else adbwire.errors
        assert getattr(module, name) is getattr(home, name), (package, name)


def test_input_failed_is_one_class_everywhere() -> None:
    stateset = importlib.import_module("stateset")
    uidrive = importlib.import_module("uidrive")
    assert (
        stateset.InputFailedError
        is uidrive.InputFailedError
        is adbwire.errors.InputFailedError
    )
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


@pytest.mark.usefixtures("unloaded")
@pytest.mark.parametrize(
    "order", [PACKAGES, tuple(reversed(PACKAGES)), PACKAGES[3:] + PACKAGES[:3]]
)
def test_all_packages_load_in_several_orders(order: tuple[str, ...]) -> None:
    for name in order:
        importlib.import_module(name)
