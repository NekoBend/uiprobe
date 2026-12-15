"""The crawl code never pastes: it does not know the clipboard route."""

from pathlib import Path

import uicrawl


def test_the_crawl_code_does_not_know_the_clipboard_route():
    root = Path(uicrawl.__file__).parent
    crawl_files = [
        *root.glob("crawl*.py"),
        *(root / "crawl").rglob("*.py"),
        *(root / "crawl_driver").rglob("*.py"),
        *(root / "guards").rglob("*.py"),
    ]
    assert len(crawl_files) > 10
    for path in crawl_files:
        text = path.read_text(encoding="utf-8")
        assert "paste_text" not in text, path
        assert "clipjar" not in text, path
        assert "ClipHelper" not in text, path
