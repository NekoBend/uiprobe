"""The word-start rule: an English deny word matches only where a word begins."""

from __future__ import annotations

import pytest

from tests.guards.helpers import PKG, decision, el, reasons, run
from uiprobe import guards, settings
from uiprobe.guards import (
    DEFAULT_DENY_WORDS,
    Policy,
    deny_word_in,
    word_matches,
)

# -- the matcher -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "text"),
    [
        ("call", "call"),  # the whole field
        ("call", "Call us"),  # start of the field
        ("call", "Calling"),  # no word-end requirement
        ("pay", "Payment"),
        ("purchase", "Purchases"),
        ("call", "Say hello, call"),  # after a space
        ("call", "Hello,call"),  # after punctuation
        ("call", "(call)"),
        ("call", "Hello!Call"),
        ("call", "tap_call"),  # after _
        ("call", "tap-call"),  # after -
        ("call", "tap.call"),
        ("call", "tap/call"),
        ("call", "tap:call"),
        ("call", "tap\u2013call"),  # a Unicode dash
        ("order", "l'order"),  # after an apostrophe
        ("order", "l\u2019order"),
        ("call", "2call"),  # a digit is a boundary
        ("pay", "Tap2Pay"),
        ("call", "autoCall"),  # camelCase
        ("call", "HTMLCall"),
        ("call", "auto\u200bcall"),  # a removed invisible character is a boundary
        ("call", "Ca\u00adll"),  # ... and is still removed inside a word
        ("call", "\u4eca\u3059\u3050call"),  # a letter of another script before
        ("call", "\u0434call"),  # Cyrillic before
        ("call", "\uff23\uff21\uff2c\uff2c"),  # full-width letters (NFKC)
        ("call", "Re call"),  # two words: the space is a boundary
        ("sign up", "signUp"),  # camelCase, as on main
        ("sign up", "Sign-up"),
        ("sign up", "sign_up"),
        ("sign up", "Sign up now"),
        ("sign up", "Si gn up"),  # spaces inside the word are removed
        ("sign in", "Sign inbox"),  # the joined form starts a word; the end is free
        ("log out", "LogOut"),
        ("log out", "Log-out"),
    ],
)
def test_a_latin_word_matches_where_a_word_starts(word: str, text: str) -> None:
    assert word_matches(text, word)


@pytest.mark.parametrize(
    ("word", "text"),
    [
        ("call", "Automatically"),
        ("call", "Recall"),
        ("call", "Scallop"),
        ("call", "Basically"),
        ("order", "Recorder"),
        ("order", "Border"),
        ("cart", "Descartes"),
        ("post", "Compost"),
        ("sign in", "Designing"),
        ("sign up", "Designup"),
        ("call", "xcall"),
        ("call", "ecall"),  # a Latin letter directly before
        ("call", "\u00e9call"),  # an accented Latin letter before
        ("call", "e\u0301call"),  # a Latin letter and a combining mark before
        ("call", "Ca ll"[:0] + "caLL"[:0] + "ac\u200d\u200dall"),  # no call
        ("sign up", "Design up"),
    ],
)
def test_a_latin_word_does_not_match_inside_a_word(word: str, text: str) -> None:
    assert not word_matches(text, word)


def test_an_invisible_character_hides_no_word_start_inside_a_letter_run() -> None:
    # The start is the "C": the soft hyphen is removed and "call" begins it.
    assert word_matches("Ca\u00adll me", "call")
    # A letter run with a combining mark after an invisible character is not
    # made a boundary by the mark.
    assert not word_matches("re\u0301call", "call")


def test_the_flags_fall_back_to_every_position_when_the_forms_are_not_certain() -> None:
    # Removing U+200B lets NFKC compose "e" and U+0301: the traced forms are not
    # certain, so every position counts as a word start (a miss is worse).
    value = "e\u200b\u0301call"
    assert word_matches(value, "call")


@pytest.mark.parametrize(
    ("word", "text"),
    [
        ("\u96fb\u8a71", "\u4eca\u3059\u3050\u96fb\u8a71\u3059\u308b"),  # 電話
        (
            "\u30ed\u30b0\u30a4\u30f3",
            "\u30d6\u30ed\u30b0\u30a4\u30f3\u30dd\u30fc\u30c8",
        ),
        ("\u524a\u9664", "\u5168\u524a\u9664\u3059\u308b"),
        ("2call", "x2call"),  # a word that starts with a digit is a substring word
    ],
)
def test_other_words_match_as_substrings(word: str, text: str) -> None:
    assert word_matches(text, word)


def test_a_latin_word_inside_japanese_text_needs_a_start() -> None:
    assert word_matches("\u4eca\u3059\u3050 call", "call")
    assert not word_matches("\u4eca\u3059\u3050recall", "call")


def test_the_start_rule_applies_to_words_the_caller_adds() -> None:
    # Any deny word, built-in or not, that starts with a Latin letter.
    assert word_matches("Quick Share", "share")
    assert not word_matches("Unshared", "share")
    assert word_matches("unshared", "unshare")


@pytest.mark.parametrize(
    ("value", "word"),
    [
        ("Delete", "delete"),
        ("delete", "DELETE"),
        ("DELETED", "delete"),
        ("\uff24\uff25\uff2c\uff25\uff34\uff25", "delete"),
    ],
)
def test_case_and_width_are_still_normalised(value: str, word: str) -> None:
    assert word_matches(value, word)
    assert not word_matches("Undelete", "delete")


def test_the_boundary_is_defined_in_one_place() -> None:
    # The rule's flags come from `_visible_starts`; every matching path reads
    # them through `_field` (a value) and `_traced_forms` (exceptions).
    starts = [
        (char, start)
        for _, char, _, start in guards.words._visible_starts("autoCall 2x")
    ]
    assert starts == [
        ("a", True),
        ("u", False),
        ("t", False),
        ("o", False),
        ("C", True),
        ("a", False),
        ("l", False),
        ("l", False),
        (" ", False),  # not a letter, so never the start of a Latin word
        ("2", True),
        ("x", True),
    ]


def test_the_traced_forms_carry_the_same_flags_as_the_field() -> None:
    for value in (
        "autoCall",
        "Re-call",
        "2call",
        "Ca\u00adll",
        "Recall",
        "x\u200bcall",
    ):
        field = guards.words._field(value)
        traced = guards._traced_forms(value)
        assert traced is not None, value
        form, _, starts = traced[2]
        assert form == field.joined, value
        assert tuple(starts) == field.starts, value


# -- the default words -------------------------------------------------------------


def _pressable(text: str, *, policy: Policy | None = None) -> bool:
    return reasons(run([el("e2", text=text)], policy=policy), "e2") == ()


@pytest.mark.parametrize(
    "label",
    ["Automatically", "Border", "Basically", "Compost", "Local"],
)
def test_a_default_word_inside_a_word_no_longer_refuses(label: str) -> None:
    assert _pressable(label)


@pytest.mark.parametrize(
    "label",
    [
        "Call",
        "Calling",
        "Payment",
        "Purchases",
        "Tap2Pay",
        "signUp",
        "Delete account",
        "Repay",
        "Reorder",
        "Resend",
        "Reinstall",
        "Autopay",
        "Videocall",
        "Recall",
        "Unregister",
        "Factory reset",
        "FactoryReset",
        "Disagree",
        "\u96fb\u8a71\u3059\u308b",
    ],
)
def test_a_default_word_at_a_word_start_still_refuses(label: str) -> None:
    assert not _pressable(label)


def test_a_joined_text_follows_the_rule() -> None:
    parent = el("e2", cls="android.widget.LinearLayout", bounds=(0, 100, 320, 200))
    kids = [
        el("e3", parent="e2", text="Re", flags=(), bounds=(0, 100, 100, 200)),
        el("e4", parent="e2", text="call", flags=(), bounds=(100, 100, 200, 200)),
    ]
    # "Re" + "call" are two words joined by a space: "call" starts a word.
    assert "deny_word" in reasons(run([parent, *kids]), "e2")
    kids = [
        el("e3", parent="e2", text="Auto", flags=(), bounds=(0, 100, 100, 200)),
        el("e4", parent="e2", text="matically", flags=(), bounds=(100, 100, 200, 200)),
    ]
    assert reasons(run([parent, *kids]), "e2") == ()


def _confirm_screen(question: str):
    text = "android.widget.TextView"
    return [
        el("e2", cls=text, flags=(), text=question, bounds=(20, 100, 300, 140)),
        el("e3", text="Yes", bounds=(20, 300, 300, 360)),
        el("e4", text="Cancel", bounds=(20, 380, 300, 440)),
    ]


def test_the_screen_wide_search_of_the_confirm_button_follows_the_rule() -> None:
    # The confirm_button reason reuses the deny matcher without exceptions.
    assert "confirm_button" in reasons(run(_confirm_screen("Pay now?")), "e3")
    assert "confirm_button" in reasons(run(_confirm_screen("Recall it?")), "e3")
    assert "confirm_button" not in reasons(
        run(_confirm_screen("Basically, continue?")), "e3"
    )


# -- resource ids stay substring matches -------------------------------------------


@pytest.mark.parametrize(
    ("rid", "word"),
    [
        (f"{PKG}:id/btndelete", "delete"),
        (f"{PKG}:id/ivdelete", "delete"),
        (f"{PKG}:id/fabcall", "call"),
        (f"{PKG}:id/addtocart", "cart"),
        (f"{PKG}:id/iconpay", "pay"),
        (f"{PKG}:id/tv_automatically", "call"),
    ],
)
def test_a_resource_id_is_still_matched_inside_a_word(rid: str, word: str) -> None:
    element = el("e2", rid=rid, text="Go")
    assert deny_word_in(element, (word,)) == (word, "resource_id")
    assert reasons(run([element]), "e2") == ("deny_word",)
    assert decision(run([element]), "e2").details[0].field == "resource_id"


def test_a_resource_id_and_a_text_with_the_same_value_are_judged_apart() -> None:
    # The matcher caches by value; the id reading must not leak into the text.
    matcher = guards._Matcher(("call",))
    assert matcher.match(el("e2", rid="x:id/automatically")) == ("call", "resource_id")
    assert matcher.match(el("e3", text="automatically")) is None
    assert matcher.match(el("e4", rid="x:id/automatically")) == ("call", "resource_id")


def test_the_packages_part_of_a_resource_id_is_still_not_looked_at() -> None:
    assert (
        reasons(run([el("e2", rid="com.example.pay:id/next", text="Go")]), "e2") == ()
    )


# -- except words and phrases are unchanged ----------------------------------------


def test_an_exception_word_excuses_a_hit_at_a_word_start() -> None:
    assert word_matches("Payload", "pay")
    assert not word_matches("Payload", "pay", exceptions=("payload",))
    assert word_matches("Payload pay", "pay", exceptions=("payload",))
    assert word_matches("Payloads", "pay", exceptions=("payload",))
    assert word_matches("Payload order", "order", exceptions=("payload",))


def test_an_exception_word_still_needs_a_hit_that_starts_a_word() -> None:
    # Nothing to excuse inside a word: the word never matched there.
    assert not word_matches("Automatically", "call", exceptions=("payload",))


def test_an_exception_phrase_still_lets_a_plain_row_through() -> None:
    policy = Policy(except_phrases=("Quick Share",))
    assert not _pressable("Share", policy=None)
    assert _pressable("Quick Share", policy=policy)
    # A word the phrase does not hold still refuses.
    assert not _pressable("Quick Share delete", policy=policy)


# -- the settings versions ---------------------------------------------------------


def test_the_prefixed_words_are_the_38_of_defaults_version_14() -> None:
    assert settings.DEFAULTS_VERSION == 14
    assert len(guards._PREFIXED_DENY_WORDS) == 38
    assert len(set(guards._PREFIXED_DENY_WORDS)) == 38
    assert guards.DEFAULT_DENY_WORDS[-141:-103] == guards._PREFIXED_DENY_WORDS
    assert guards.DEFAULT_DENY_WORDS[-103:-100] == guards._PAYMENT_PHRASE_WORDS
    assert "recall" in guards._PREFIXED_DENY_WORDS
    tagged = {word for version, word in settings._DENY_WORDS if version == 14}
    assert tagged == set(guards._PREFIXED_DENY_WORDS) | set(
        guards._PAYMENT_PHRASE_WORDS
    )
    assert not tagged & {w for v, w in settings._DENY_WORDS if v < 14}


def test_every_prefixed_word_is_a_default_and_is_refused_in_a_label() -> None:
    for word in guards._PREFIXED_DENY_WORDS:
        assert word in DEFAULT_DENY_WORDS
        assert word_matches(word.capitalize(), word)
        assert not _pressable(word.capitalize()), word


def test_the_documented_gaps_of_the_camel_case_boundary() -> None:
    # A combining mark between two letters hides the boundary; an all-capital
    # run has none (docs/crawl.md, "Two limits of the camelCase boundary").
    assert word_matches("xCall", "call")
    assert not word_matches("x̲Call", "call")
    assert not word_matches("AUTOCALL", "call")


def test_uncertain_normalisation_counts_every_position_as_a_start() -> None:
    assert word_matches("e​́ Automatically", "call")


# -- the money words keep substring matching ---------------------------------------


@pytest.mark.parametrize("word", ["pay", "buy", "purchase", "checkout", "subscribe"])
def test_a_money_word_matches_inside_a_word(word: str) -> None:
    assert word in guards.SUBSTRING_DENY_WORDS
    assert word_matches(f"Quick{word}", word)
    assert word_matches(f"Re{word.capitalize()}ing", word)
    assert not _pressable(f"Quick{word}")


def test_the_money_word_set_is_one_named_constant() -> None:
    assert {
        "pay",
        "buy",
        "purchase",
        "checkout",
        "check out",
        "subscribe",
        "transfer",
        "withdraw",
        "donate",
        "send",
    } == guards.SUBSTRING_DENY_WORDS
    for word in guards.SUBSTRING_DENY_WORDS:
        assert word in DEFAULT_DENY_WORDS
    # Everything else that starts with a Latin letter follows the start rule.
    for word in DEFAULT_DENY_WORDS:
        if word.isascii() and word not in guards.SUBSTRING_DENY_WORDS:
            assert guards._word(word).at_start, word


def test_a_user_word_follows_the_start_rule_unless_it_is_a_money_word() -> None:
    assert not word_matches("Reship", "ship")
    assert word_matches("Ship it", "ship")
    assert word_matches("Quickpay", "PAY")
    assert word_matches("Quick pay", "pay")
    policy = Policy().with_deny_words(["ship"])
    assert _pressable("Reship", policy=policy)
    assert not _pressable("Ship now", policy=policy)
    assert not _pressable("Quickpay", policy=policy)


def test_resource_ids_and_spaces_still_work_for_money_words() -> None:
    assert word_matches("Check out", "check out")
    assert word_matches("Quickcheckout", "check out")
    assert word_matches("Si gn up", "sign up")


# -- the three payment phrases -----------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "Bill my card automatically",
        "bill-my-card",
        "BillMyCard",
        "Bill  my\nCard",
        "Charge my card",
        "Charge my card now",
        "Card ending in 1234",
        "Visa card ending 4242",
        "Bill myself",
    ],
)
def test_a_payment_phrase_refuses_the_label(label: str) -> None:
    assert not _pressable(label)


@pytest.mark.parametrize(
    "label", ["Billing cycle", "Bills", "Bill", "Discharge my cards", "Card"]
)
def test_the_phrases_do_not_refuse_the_plain_words(label: str) -> None:
    assert _pressable(label)


def test_a_payment_phrase_matches_in_the_joined_texts_of_a_row() -> None:
    parent = el("e2", cls="android.widget.LinearLayout", bounds=(0, 100, 320, 200))
    kids = [
        el("e3", parent="e2", text="Bill my", flags=(), bounds=(0, 100, 100, 200)),
        el("e4", parent="e2", text="card", flags=(), bounds=(100, 100, 200, 200)),
    ]
    assert "deny_word" in reasons(run([parent, *kids]), "e2")
    kids = [
        el("e3", parent="e2", text="Bill", flags=(), bounds=(0, 100, 100, 200)),
        el("e4", parent="e2", text="my card", flags=(), bounds=(100, 100, 200, 200)),
    ]
    assert "deny_word" in reasons(run([parent, *kids]), "e2")


def test_the_confirm_button_next_to_a_bill_row_keeps_its_refusal() -> None:
    assert "confirm_button" in reasons(
        run(_confirm_screen("Bill my card automatically?")), "e3"
    )


def test_uncertain_normalisation_is_decided_by_the_characters() -> None:
    # Removing U+200B composes a + U+0323 + acute without changing the length;
    # main refused this label, so every position counts as a word start.
    label = "á​̣ Automatically"
    field = guards._field(label)
    assert all(field.starts)
    assert word_matches(label, "call")
    assert not _pressable(label)


def test_an_exception_keeps_the_span_of_each_form() -> None:
    # "call-" holds a hyphen that the joined form leaves out; the hit in the
    # plain form reaches past the end of "AutoCall", so it counts, as on main.
    assert word_matches("AutoCall-", "call-", exceptions=("autocall",))
    assert not word_matches("AutoCall", "call", exceptions=("autocall",))
    policy = Policy(deny_words=("call-",), deny_exceptions=("autocall",))
    assert not _pressable("AutoCall-", policy=policy)
    assert _pressable("AutoCall", policy=policy)
    flat = Policy(
        deny_words=("call-",), deny_exceptions=("autocall",), word_start=False
    )
    assert not _pressable("AutoCall-", policy=flat)


def test_a_recomposition_that_case_folding_hides_is_still_uncertain() -> None:
    # j + U+200B + U+030C composes to U+01F0, which folds back to j + U+030C.
    label = "j​̌ Automatically"
    assert all(guards._field(label).starts)
    assert not _pressable(label)


def test_the_policy_flag_turns_the_rule_off_and_refuses_more() -> None:
    flat = Policy(word_start=False)
    for label in ("Automatically", "Recorder", "Reject", "Design up", "x̲Call"):
        assert _pressable(label)
        assert not _pressable(label, policy=flat), label
    with pytest.raises(TypeError, match="word_start must be a bool"):
        Policy(word_start=1)  # ty: ignore[invalid-argument-type]
    assert Policy(word_start=False).with_deny_words(["zzz"]).word_start is False


def test_policy_still_refuses_an_exception_equal_to_a_default_deny_word() -> None:
    with pytest.raises(ValueError, match="equals the deny word"):
        Policy(deny_words=("recall",), deny_exceptions=("recall",))


def test_a_user_word_that_starts_with_punctuation_keeps_substring_matching() -> None:
    # Classification looks at the first character as written, not at the
    # joined form: "-ship" and "-call" are substrings, as on main.
    assert word_matches("Reship", "-ship")
    assert word_matches("Wi-Fi-calling", "-call")
    assert word_matches("x2call", "2call")
    assert not guards._word("-ship").at_start
    assert guards._word("ship").at_start
    policy = Policy(deny_words=("-call",), deny_exceptions=("calling",))
    assert not _pressable("Wi-Fi-calling", policy=policy)
    assert _pressable("Wi-Fi calling", policy=policy)
    assert not _pressable("Reship", policy=Policy(deny_words=("-ship",)))


def test_the_money_check_uses_the_cleaned_spelling() -> None:
    # A soft hyphen inside "pay" is removed by the matching; it must not make
    # the word a start-only word.
    assert not guards._word("pa­y").at_start
    assert word_matches("Quickpay", "pa­y")
    assert not _pressable("Quickpay", policy=Policy(deny_words=("pa­y",)))


def test_a_user_word_with_a_leading_space_keeps_substring_matching() -> None:
    assert not guards._word(" ship").at_start
    assert word_matches("Reship", " ship")
    assert guards._word("ship").at_start


@pytest.mark.parametrize(
    "label",
    ["Autotransfer", "Autowithdraw", "Autodonate", "Quicksend $50", "Resend code"],
)
def test_the_money_or_goods_words_still_match_inside_a_word(label: str) -> None:
    assert not _pressable(label)
