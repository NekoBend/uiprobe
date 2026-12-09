"""Tests for deny exception words."""

from __future__ import annotations

import time
from typing import Any

import pytest

from tests.guards.helpers import WIFI_SUMMARY, decision, deny_of, el, reasons, run
from uiprobe import guards
from uiprobe.guards import (
    DEFAULT_DENY_EXCEPTIONS,
    DEFAULT_DENY_WORDS,
    Policy,
    deny_word_in,
    word_matches,
)

# The exception words of these tests (there are no built-in ones): words that
# hold a deny word, as a settings file might list them.
EXC = ("calling", "posture", "orderer", "orderly", "cartoon", "signing")


EXC_POLICY = Policy(deny_exceptions=EXC)


def run_x(elements, *, policy=None, **kwargs):
    """`run` with the test exception words unless a policy is given."""
    return run(elements, policy=policy or EXC_POLICY, **kwargs)


def test_there_are_no_builtin_exception_words() -> None:
    # The defaults decide exactly as substring matching alone.
    assert DEFAULT_DENY_EXCEPTIONS == ()
    assert Policy().deny_exceptions == ()
    assert not guards._BUILTIN_EXCEPTION_KEYS
    for label in ("Calling", "Posture", "Orderer", "Orderly", "Signing"):
        assert reasons(run([el("e2", text=label)]), "e2") == ("deny_word",)
    # Each test exception holds a deny word; otherwise it would excuse nothing.
    for exception in EXC:
        assert any(word_matches(exception, w) for w in DEFAULT_DENY_WORDS)


@pytest.fixture
def builtin_exc(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat the test exception words as built-in ones (there are none)."""
    keys = frozenset(guards._exception_key(word) for word in EXC)
    monkeypatch.setattr(guards.matching, "_BUILTIN_EXCEPTION_KEYS", keys)


@pytest.mark.parametrize(
    "label",
    [
        "Calling",
        WIFI_SUMMARY,
        "Posture check",
        "Orderer",
        "Orderly",
        "Cartoon",
        "Signing",
        "CALLING",
        "(calling)",
    ],
)
def test_a_deny_word_inside_an_exception_word_does_not_refuse(label) -> None:
    assert reasons(run_x([el("e2", text=label)]), "e2") == ()
    for field in ("desc", "hint"):
        found = run_x([el("e2", **{field: label})])
        assert reasons(found, "e2") == (), field


@pytest.mark.parametrize(
    ("label", "word"),
    [
        ("Calling pay", "pay"),
        ("Calling send", "send"),
        ("Delete orderer", "delete"),
        ("Call calling", "call"),
        ("Calling call back", "call"),
        ("Send orderer file", "send"),
        ("Remove orderly", "remove"),
    ],
)
def test_an_action_next_to_an_exception_word_is_refused(label, word) -> None:
    found = run_x([el("e2", text=label)])
    assert reasons(found, "e2") == ("deny_word",)
    detail = deny_of(found, "e2")
    assert detail is not None
    assert detail.word == word


def test_a_second_occurrence_outside_the_exception_counts() -> None:
    # The first "order" lies inside "Orderer", the second does not.
    assert word_matches("Orderer order", "order", exceptions=("orderer",))
    assert word_matches("Calling call", "call", exceptions=("calling",))
    assert reasons(run_x([el("e2", text="Orderer order")]), "e2") == ("deny_word",)


def test_a_hit_that_only_overlaps_an_exception_counts() -> None:
    # "orderlines" starts the text and ends in "sale" (spaces removed): it
    # begins inside "Orderline" but reaches beyond it.
    assert word_matches("Orderline sale", "orderlines", exceptions=("orderline",))
    assert not word_matches("Orderline", "order", exceptions=("orderline",))
    policy = Policy(deny_words=("orderlines",), deny_exceptions=("orderline",))
    found = run_x([el("e2", text="Orderline sale")], policy=policy)
    assert reasons(found, "e2") == ("deny_word",)
    assert reasons(run_x([el("e2", text="Orderline")], policy=policy), "e2") == ()


@pytest.mark.parametrize(
    ("label", "word"),
    [
        ("Order ly", "order"),  # spaces removed: "orderly"
        ("Order er", "order"),  # "orderer"
        ("Call ing", "call"),  # "calling"
        ("Guide Sign in Google", "sign in"),  # "guidesigningoogle" holds "signing"
        ("Cart oon", "cart"),  # "cartoon"
    ],
)
def test_an_exception_across_a_word_boundary_does_not_count(label, word) -> None:
    assert word_matches(label, word, exceptions=EXC)
    found = run_x([el("e2", text=label)])
    detail = deny_of(found, "e2")
    assert detail is not None
    assert detail.word == word


@pytest.mark.parametrize(
    "label",
    [
        # The zero-width space ends a word: no word equals "orderly".
        "Job\u200borderly",
        "Order\u200bly",
        # NFKC turns the circled letter into J: the word is "orderlyj".
        "orderly\u24bf",
        # A combining mark belongs to the word before it, so the word is not
        # "orderly" (no precomposed letter exists for these).
        "orderl\u0300y",
        "orderly\u0332",
        # An inflected form is another word.
        "Orderlys",
        "Postures",
        "Orderers",
        # A letter that NFKC changes (full-width, circled) is not accepted in
        # an exception word, even though the result would be equal.
        "\uff23alling",
        "\u24d2alling",
        # camelCase and separators: the exception is one word, the deny word
        # stands beside it.
        "CallingCall",
        "Calling_call",
    ],
)
def test_an_exception_counts_only_as_one_unchanged_whole_word(label) -> None:
    hits = [w for w in DEFAULT_DENY_WORDS if word_matches(label, w, exceptions=EXC)]
    assert hits, label
    assert reasons(run_x([el("e2", text=label)]), "e2") == ("deny_word",)


def test_a_composed_accent_is_dropped_again_by_the_match_fold() -> None:
    # NFKC composes r + U+0301 into U+0155, and the match fold (defaults
    # version 16) drops the accent again, so "order" is found; the run
    # "ordeŕ" is not the exception "orderer", so the hit counts.
    for label in ("orde\u0155", "order\u0301"):
        assert word_matches(label, "order")
        assert reasons(run_x([el("e2", text=label)]), "e2") == ("deny_word",)


def test_joined_children_text_uses_the_exceptions() -> None:
    row = el(
        "e2", text="", cls="android.widget.LinearLayout", bounds=(0, 100, 320, 200)
    )
    title = el(
        "e3",
        parent="e2",
        text="Network preferences",
        flags=(),
        bounds=(10, 110, 300, 140),
    )
    summary = el(
        "e4", parent="e2", text=WIFI_SUMMARY, flags=(), bounds=(10, 150, 300, 190)
    )
    assert reasons(run_x([row, title, summary]), "e2") == ()


def test_a_word_split_over_two_children_is_not_an_exception() -> None:
    row = el(
        "e2", text="", cls="android.widget.LinearLayout", bounds=(0, 100, 320, 200)
    )
    first = el("e3", parent="e2", text="Cal", flags=(), bounds=(10, 110, 300, 140))
    second = el("e4", parent="e2", text="ling", flags=(), bounds=(10, 150, 300, 190))
    found = run_x([row, first, second])
    detail = deny_of(found, "e2")
    assert detail is not None
    assert (detail.word, detail.field, detail.element_id) == ("call", "joined", "e2")


def test_a_hit_in_the_joined_text_outside_the_exception_counts() -> None:
    row = el(
        "e2", text="", cls="android.widget.LinearLayout", bounds=(0, 100, 320, 200)
    )
    first = el(
        "e3", parent="e2", text="Calling ca", flags=(), bounds=(10, 110, 300, 140)
    )
    second = el("e4", parent="e2", text="ll back", flags=(), bounds=(10, 150, 300, 190))
    detail = deny_of(run_x([row, first, second]), "e2")
    assert detail is not None
    assert (detail.word, detail.field) == ("call", "joined")


def test_a_resource_id_does_not_use_the_exceptions() -> None:
    found = run_x([el("e2", text="Next", rid="com.example:id/tv_calling")])
    detail = deny_of(found, "e2")
    assert detail is not None
    assert (detail.word, detail.field) == ("call", "resource_id")
    element = el("e2", rid="com.example:id/tv_calling")
    assert deny_word_in(element, ("call",), exceptions=("calling",)) == (
        "call",
        "resource_id",
    )
    assert (
        deny_word_in(el("e2", text="Calling"), ("call",), exceptions=("calling",))
        is None
    )


def test_the_screen_wide_deny_for_confirm_buttons_has_no_exceptions() -> None:
    # The prompt is not clickable and not a dialog: only the screen-wide deny
    # word refuses the confirm button, and exceptions do not apply there.
    prompt = el(
        "e3",
        text="Debit $50 calling?",
        cls="android.widget.TextView",
        flags=(),
        bounds=(50, 300, 250, 350),
    )
    found = run_x([el("e2", text="Continue"), prompt])
    assert reasons(found, "e2") == ("confirm_button",)
    detail = next(d for d in decision(found, "e2").details)
    assert (detail.word, detail.field, detail.element_id) == ("call", "text", "e3")
    summary = el("e3", text=WIFI_SUMMARY, flags=(), bounds=(50, 300, 250, 350))
    assert reasons(run_x([el("e2", text="OK"), summary]), "e2") == ("confirm_button",)


def test_the_screen_wide_joined_text_has_no_exceptions() -> None:
    # "Cal" + "ling" holds "call" and "calling" only once the texts are joined.
    parts = [
        el("e3", text="Cal", flags=(), bounds=(50, 300, 150, 350)),
        el("e4", text="ling", flags=(), bounds=(150, 300, 250, 350)),
    ]
    policy = Policy(deny_exceptions=("calling",))
    found = run_x([el("e2", text="OK"), *parts], policy=policy)
    assert reasons(found, "e2") == ("confirm_button",)
    detail = decision(found, "e2").details[0]
    assert (detail.word, detail.field) == ("call", "joined")


def test_irreversibility_phrases_do_not_use_the_exceptions() -> None:
    policy = Policy(irreversible_phrases=("call",), deny_exceptions=EXC)
    found = run_x([el("e2", text="Calling")], policy=policy)
    assert reasons(found, "e2") == ("irreversible_screen",)


def test_without_exceptions_the_old_substring_rule_applies() -> None:
    policy = Policy(deny_exceptions=())
    for label in ("Calling", "Posture", "Orderer", "Orderly", "Signing"):
        assert reasons(run_x([el("e2", text=label)], policy=policy), "e2") == (
            "deny_word",
        )
    assert word_matches("Calling", "call")


@pytest.mark.parametrize(
    "word",
    ["cal ling", "cal-ling", "orderly!", "-", "order\u200bly", " orderly"],
)
def test_an_exception_must_be_one_word(word) -> None:
    with pytest.raises(
        ValueError, match=r"one word of letters and digits|empty|invisible"
    ):
        Policy(deny_exceptions=(word,))
    with pytest.raises(
        ValueError, match=r"one word of letters and digits|empty|invisible"
    ):
        word_matches("x", "x", exceptions=(word,))


def test_exceptions_must_be_a_collection() -> None:
    loose: Any = Policy
    with pytest.raises(TypeError, match="collection of words"):
        loose(deny_exceptions="orderly")
    with pytest.raises(TypeError, match="collection of words"):
        word_matches("Orderly", "order", exceptions="orderly")


@pytest.mark.parametrize(
    ("words", "exception"),
    [
        (("call",), "CALL"),
        (("cal-ling",), "calling"),  # its spaceless form
        (("orderly",), "\uff4frderly"),  # NFKC makes it "orderly"
    ],
)
def test_an_exception_equal_to_a_deny_word_is_refused(words, exception) -> None:
    with pytest.raises(ValueError, match="equals the deny word"):
        Policy(deny_words=words, deny_exceptions=(exception,))


def test_an_added_deny_word_drops_the_equal_exception() -> None:
    policy = EXC_POLICY.with_deny_words(["Calling"])
    assert "calling" not in policy.deny_exceptions
    assert "orderly" in policy.deny_exceptions
    found = run_x([el("e2", text="Calling")], policy=policy)
    assert reasons(found, "e2") == ("deny_word",)
    assert reasons(run_x([el("e2", text="Orderly")], policy=policy), "e2") == ()


def test_tracing_that_is_not_certain_counts_the_hit() -> None:
    # Removing the zero-width space lets NFKC compose e + U+0301 differently
    # from the character-by-character trace, so the hit counts.
    label = "Calling e\u200b\u0301"
    excuser = guards._Excuser(frozenset({"calling"}))
    assert excuser.counts(label, guards._word("call"), builtin=True)
    # The same text without the trap is excused.
    assert not excuser.counts("Calling e", guards._word("call"), builtin=True)


# -- which words the exceptions weaken ------------------------------------------------


def test_the_builtin_exception_keys_are_the_exception_keys() -> None:
    keys = {guards._exception_key(word) for word in DEFAULT_DENY_EXCEPTIONS}
    assert keys == guards._BUILTIN_EXCEPTION_KEYS


@pytest.mark.usefixtures("builtin_exc")
def test_builtin_exceptions_do_not_weaken_a_word_the_user_added() -> None:
    assert word_matches("Calling", "callin", exceptions=EXC)
    assert word_matches("Orderer", "orde", exceptions=EXC)
    assert not word_matches("Calling", "call", exceptions=EXC)
    policy = EXC_POLICY.with_deny_words(["callin"])
    detail = deny_of(run_x([el("e2", text="Calling")], policy=policy), "e2")
    assert detail is not None
    assert detail.word == "callin"
    plain = Policy(deny_words=("callin",))
    assert reasons(run_x([el("e2", text="Calling")], policy=plain), "e2") == (
        "deny_word",
    )


@pytest.mark.usefixtures("builtin_exc")
def test_a_word_equal_to_a_builtin_word_is_builtin() -> None:
    # After normalize, "CALL" is the built-in "call", so the exception applies.
    assert not word_matches("Calling", "CALL", exceptions=("calling",))
    policy = Policy(deny_words=("CALL",), deny_exceptions=EXC)
    assert reasons(run_x([el("e2", text="Calling")], policy=policy), "e2") == ()
    # A different spelling with other forms is not the built-in word.
    assert word_matches("Calling", "c-all", exceptions=("calling",))


def test_a_user_exception_excuses_every_word_also_an_added_one() -> None:
    # With no built-in exception words, every exception is the user's: it
    # excuses the built-in deny words and the added ones alike.
    policy = EXC_POLICY.with_deny_words(["callin"])
    for label in ("Calling", "Orderly"):
        assert reasons(run_x([el("e2", text=label)], policy=policy), "e2") == (), label
    assert not word_matches("Calling", "callin", exceptions=EXC)
    # An added word outside the exception still counts.
    assert reasons(run_x([el("e2", text="Callinger")], policy=policy), "e2") == (
        "deny_word",
    )


@pytest.mark.usefixtures("builtin_exc")
def test_a_user_exception_applies_to_every_word() -> None:
    # "callinger" is not a built-in exception: it excuses a user word ...
    assert not word_matches("Callinger", "callin", exceptions=("callinger",))
    # ... and a built-in word ("post" inside "Postal").
    assert not word_matches("Postal", "post", exceptions=("postal",))
    policy = Policy(deny_exceptions=(*EXC, "postal", "callinger"))
    policy = policy.with_deny_words(["callin"])
    for label in ("Postal", "Callinger", "Orderly"):
        assert reasons(run_x([el("e2", text=label)], policy=policy), "e2") == (), label
    # The built-in "calling" still does not excuse the user word.
    assert reasons(run_x([el("e2", text="Calling")], policy=policy), "e2") == (
        "deny_word",
    )


# -- review fixes: user words, invisible characters, public checks, cost -----------


@pytest.mark.usefixtures("builtin_exc")
def test_an_added_word_inside_a_builtin_exception_is_not_weakened() -> None:
    policy = EXC_POLICY.with_deny_words(["ordere"])
    found = run_x([el("e2", text="Start microphone orderer")], policy=policy)
    detail = deny_of(found, "e2")
    assert detail is not None
    assert detail.word == "ordere"
    only = Policy(deny_words=("ordere",), deny_exceptions=EXC)
    assert reasons(run_x([el("e2", text="Orderer")], policy=only), "e2") == (
        "deny_word",
    )


@pytest.mark.parametrize(
    "word",
    ["Pay\ufe0f", "pay\u200b", "\u00adorderly", "order\u034fly", "orderly\U000e0100"],
)
def test_an_exception_with_an_invisible_character_is_refused(word) -> None:
    with pytest.raises(ValueError, match="invisible character"):
        Policy(deny_exceptions=(word,))
    with pytest.raises(ValueError, match="invisible character"):
        word_matches("x", "y", exceptions=(word,))


@pytest.mark.parametrize(
    "label",
    [
        "Disconnect orderer\u200bs",
        "Disconnect s\u200borderer",
        "orderer\u200b\u200bs",
        "orderer\u200b\u0332",
        "Calling\u2060ish",
        # A combining mark after the invisible character: without it the
        # text reads x + U+0332 + orderer, one word.
        "x\u200b\u0332orderer",
        "x\u200b\u200b\u0332\u0301orderer",
    ],
)
def test_an_invisible_character_next_to_the_exception_cannot_hide_a_longer_word(
    label,
) -> None:
    assert reasons(run_x([el("e2", text=label)]), "e2") == ("deny_word",)


@pytest.mark.parametrize(
    "label",
    [
        "orderer\u200b",
        "\u200borderer",
        "orderer\u200b s",
        # A mark after a non-letter does not join the word.
        "-\u0332orderer",
    ],
)
def test_an_invisible_character_before_a_boundary_keeps_the_exception(label) -> None:
    assert reasons(run_x([el("e2", text=label)]), "e2") == ()


def test_the_public_helpers_refuse_an_exception_equal_to_the_word() -> None:
    with pytest.raises(ValueError, match="equals the deny word"):
        word_matches("Pay", "pay", exceptions=("PAY",))
    with pytest.raises(ValueError, match="equals the deny word"):
        deny_word_in(el("e2", text="Pay"), ("pay",), exceptions=("PAY",))
    with pytest.raises(ValueError, match="equals the deny word"):
        deny_word_in(el("e2", text="x"), iter(["cal-ling"]), exceptions=("calling",))
    with pytest.raises(TypeError, match="collection of words"):
        deny_word_in(el("e2", text="x"), ("pay",), exceptions="orderly")


def _joined_match_seconds(count: int) -> float:
    value = " ".join(["Orderly"] * count)
    best = float("inf")
    for _ in range(3):
        matcher = guards._Matcher(("order",), ("orderly",))
        start = time.perf_counter()
        assert matcher.match_text(value) is None
        best = min(best, time.perf_counter() - start)
    return best


def test_many_exception_words_in_one_text_cost_linear_time() -> None:
    # Every hit lies inside its own run; a scan of all runs per hit would make
    # eight times the text take about sixty-four times as long.
    small = _joined_match_seconds(500)
    large = _joined_match_seconds(4000)
    assert large < 16 * small + 0.02, (small, large)


@pytest.mark.parametrize(
    "label",
    [
        # NFKC turns U+013F into "L" and a middle dot (a separator): the
        # boundary exists only after NFKC, the original is one word.
        "\u013forderer",
        "Rec\u013forderer",
        "orderer\u013f",
    ],
)
def test_an_exception_must_be_a_whole_word_in_the_original_text(label) -> None:
    assert word_matches(label, "order", exceptions=("orderer",))
    assert reasons(run_x([el("e2", text=label)]), "e2") == ("deny_word",)


def test_an_exception_with_the_same_combining_mark_matches() -> None:
    # Only an additional or a different mark makes another word (no letter
    # has a precomposed form with n + U+0308).
    assert not word_matches("callin\u0308g", "call", exceptions=("callin\u0308g",))
    assert word_matches("callin\u0308g", "call", exceptions=("calling",))
    assert word_matches("callin\u0308g", "call", exceptions=("callin\u0323g",))
