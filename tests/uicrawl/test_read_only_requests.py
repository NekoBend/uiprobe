"""uicrawl marks no request read-only itself.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``). No file of src/uicrawl marks a request
read-only, and none computes such a mark: the reads of the crawl go through the
methods of the other packages' devices.
"""

from __future__ import annotations

from pathlib import Path

import uicrawl
from tests.adbwire.test_read_only_requests import computed_marks, read_only_sites

SRC = Path(uicrawl.__file__).parent.parent


def _tools_source() -> list[Path]:
    files = list(SRC.joinpath("uicrawl").rglob("*.py"))
    assert len(files) > 10, files
    return files


def test_every_read_only_request_is_listed() -> None:
    assert read_only_sites(_tools_source(), SRC) == {}


def test_no_mark_is_computed() -> None:
    assert computed_marks(_tools_source(), SRC) == set()
