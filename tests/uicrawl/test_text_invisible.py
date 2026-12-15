"""The crawl guards compare labels without the selector's invisible-character rule."""

from __future__ import annotations

from uicrawl.guards import normalize

from .guards.helpers import el, reasons, run


def test_guards_do_not_use_the_selector_rule():
    deny = "Log\u200bout"
    judgement = run([el("e2", text=deny)])
    assert reasons(judgement, "e2")
    assert normalize(deny) == "log\u200bout"
