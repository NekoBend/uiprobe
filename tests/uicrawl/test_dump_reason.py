"""The crawl hides what a failed ``uiautomator dump`` printed.

The rule that hides device text in the crawl's errors covers the reason of a
failed dump, and the run folder of a crawl that stopped on failed dumps never
holds the reason.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import family
from tests.fake_device import FakeAndroid
from uicrawl.cli import crawl_press
from uicrawl.settings import SETTINGS_FILE, render_default_settings
from uiprobe.errors import DumpError

from .crawl_driver.helpers import SCREENS, SHOP, TRANSPORT
from .crawl_driver.helpers import SERIAL as CRAWL_SERIAL


def test_the_hidden_text_rule_covers_the_reason():
    error = DumpError(
        "uiautomator dump failed (the device said: secret words)",
        details={"output": "ERROR: secret words", "device_reason": "secret words"},
    )
    crawl_press._hide_device_text(error)
    assert "secret" not in error.message
    assert "secret" not in json.dumps(error.details)
    assert error.message.startswith("uiautomator dump failed (the device said: (")


@pytest.mark.parametrize("flag", [[], ["--no-record-text"]])
def test_the_run_folder_never_holds_the_reason(
    fake_adb, capsys, tmp_path, monkeypatch, flag
):
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crawl_press, "_press_settle", lambda _args: 0.0)
    android = FakeAndroid(
        fake_adb, CRAWL_SERIAL, SCREENS, start="home", transport_id=TRANSPORT
    )
    android.fail_dump(3, 4, 5, 6, 7, 8)
    out = tmp_path / "run"
    code = family.run(
        [
            "--adb-server",
            fake_adb.address,
            "crawl",
            SHOP,
            "--press",
            "--out",
            str(out),
            *flag,
        ]
    )
    shown = capsys.readouterr().out
    assert code == 0
    assert "stopped: dump_failed_repeatedly" in shown
    assert "idle state" not in shown
    files = [p for p in Path(out).rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert b"idle state" not in path.read_bytes(), path
