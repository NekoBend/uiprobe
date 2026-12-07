"""Repros of decisions that the match fold must not loosen: every one of them
is refused by defaults version 15 (main 2f79661) and must stay refused."""

from __future__ import annotations

import pytest

from tests.guards.helpers import decision, el, reasons, run
from uiprobe.guards import Policy, word_matches
from uiprobe.guards.matching import _Matcher

ROW = "android.widget.LinearLayout"
TEXT = "android.widget.TextView"

# -- a word that the fold empties keeps its unfolded reading ---------------------------


@pytest.mark.parametrize("field", ["text", "desc", "hint", "rid"])
def test_a_word_whose_folded_form_is_empty_still_refuses(field: str) -> None:
    # "-" + U+0332: the joined form is U+0332 alone, which the fold drops; the
    # reading without the fold still finds it in "q" + U+0332.
    policy = Policy(deny_words=("-\u0332",))
    value = "q\u0332" if field != "rid" else "com.x:id/q\u0332"
    fields = {"text": "Go", field: value}
    found = run([el("e2", **fields)], policy=policy)
    assert "deny_word" in reasons(found, "e2")


def test_such_a_word_as_an_irreversibility_phrase_still_refuses_the_screen() -> None:
    policy = Policy(irreversible_phrases=("-\u0332",))
    found = run(
        [el("e3", text="q\u0332", flags=()), el("e2", text="Go")], policy=policy
    )
    assert "irreversible_screen" in reasons(found, "e2")


# -- exception phrases must excuse in both readings ------------------------------------


def _named_row(text: str, desc: str) -> list:
    return [
        el("e2", cls=ROW, bounds=(0, 100, 320, 200)),
        el(
            "e3",
            parent="e2",
            cls=TEXT,
            flags=(),
            text=text,
            desc=desc,
            bounds=(10, 100, 310, 190),
        ),
    ]


def test_a_phrase_does_not_excuse_a_hit_only_the_fold_puts_in_its_name() -> None:
    # Without the fold, `call` is only in the description (camelCase "AutoCall"),
    # not in the name, so the phrase does not apply; with the fold, "Cáll"
    # puts `call` in the name too. The phrase must agree in both readings.
    policy = Policy(except_phrases=("Autocall Cáll",))
    d = decision(run(_named_row("Autocall Cáll", "AutoCall Cáll"), policy=policy), "e2")
    assert d.reasons == ("deny_word",)
    assert d.except_phrase == ""


def test_a_phrase_still_lets_its_row_through_when_both_readings_agree() -> None:
    policy = Policy(except_phrases=("Quick Share",))
    d = decision(run(_named_row("Quick Share", ""), policy=policy), "e2")
    assert d.reasons == ()
    assert d.except_phrase == "Quick Share"


# -- an added deny word keeps every check of the policy it came from -------------------


def test_a_dropped_exception_keeps_the_reading_joined_without_spaces() -> None:
    # --deny cafe drops the exception "café" (equal apart from accents); the
    # row "か" + U+3099 (two texts) must still read "が".
    policy = Policy(deny_words=("が",), deny_exceptions=("café",))
    added = policy.with_deny_words(["cafe"])
    assert added.deny_exceptions == ()
    row = [
        el("e2", cls=ROW, bounds=(0, 100, 320, 200)),
        el(
            "e3", parent="e2", cls=TEXT, flags=(), text="か", bounds=(10, 100, 150, 190)
        ),
        el(
            "e4",
            parent="e2",
            cls=TEXT,
            flags=(),
            text="\u3099",
            bounds=(150, 100, 310, 190),
        ),
    ]
    for each in (policy, added, Policy(deny_words=("が",))):
        assert "deny_word" in reasons(run(row, policy=each), "e2")


def _phrase_rows(names: list[str]) -> list:
    return [
        el(
            f"r{n}",
            cls=ROW,
            bounds=(0, 30 + n * 17, 320, 30 + n * 17 + 16),
            text=name,
        )
        for n, name in enumerate(names)
    ]


def test_the_phrase_cap_counts_the_phrases_as_main_keeps_them() -> None:
    # One "Quick Share" row and eight "Café" rows: nine rows named by a phrase,
    # over the cap of eight, so no phrase applies and "Quick Share" stays
    # refused. --deny cafe must not drop "Café" before the rows are counted.
    policy = Policy(except_phrases=("Quick Share", "Café"))
    added = policy.with_deny_words(["cafe"])
    assert added.except_phrases == ("Quick Share", "Café")
    elements = _phrase_rows(["Quick Share", *["Café"] * 8])
    for each in (policy, added):
        got = run(elements, policy=each)
        assert decision(got, "r0").reasons == ("deny_word",)
        assert decision(got, "r0").except_phrase == ""


# -- the two readings in the matcher ---------------------------------------------------


def test_a_hit_counts_when_either_reading_counts_it() -> None:
    # Without the fold the hit U+0333 + "call" reaches out of the run "calling"; with
    # the fold it would lie inside it. Either reading is enough.
    assert _Matcher(("\u0333call",), ("calling",)).match_text("ab \u0333calling")
    assert _Matcher(("call\u0333",), ("call",)).match_text("call \u0333")
    only_folded = _Matcher(("\u0333call",), ("calling",), folds=(True,))
    assert only_folded.match_text("ab \u0333calling") is None


def test_chinese_text_with_a_combining_mark_matches_more() -> None:
    # An accent mark (U+0300 to U+036F) is dropped wherever it is: a Chinese
    # word split by one is found too (refuses more, as the fold may).
    assert word_matches("删\u0332除", "删除")
