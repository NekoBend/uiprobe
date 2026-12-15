"""uicrawl: crawl the screens of an Android app and read them as a tree.

The crawler (`crawl`, `crawl_driver`, `guards`), the settings file, the run
folder, the dry run (`crawl_preview`) and the tree of a saved run
(`crawl_tree`), with the desktop notification of a run that needs a person.
`crawl_run` presses on a `Device` (`uidrive.Device` and `stateset.Device`
together); `preview` only reads, so it takes a `uiprobe.Device`.
"""

# Also written in pyproject.toml; tests/test_version.py checks that they match.
__version__ = "0.1.0a1.dev0"

from adbwire.errors import InputFailedError
from uicrawl.crawl_driver import CrawlResult, Progress
from uicrawl.crawl_driver import crawl as crawl_run
from uicrawl.crawl_preview import Preview, preview
from uicrawl.device import Device
from uicrawl.errors import NotEmulatorError
from uicrawl.guards import Policy
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
    DumpError,
    ElementNotFoundError,
    ElementNotVisibleError,
    LaunchFailedError,
    MultipleDevicesError,
    MultipleElementsError,
    ScreenshotFailedError,
    UiprobeError,
)

__all__ = [
    "AdbError",
    "AdbServerUnavailableError",
    "CrawlResult",
    "Device",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DumpError",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "InputFailedError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "NotEmulatorError",
    "Policy",
    "Preview",
    "Progress",
    "ScreenshotFailedError",
    "UiprobeError",
    "crawl_run",
    "preview",
]
