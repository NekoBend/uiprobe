"""Tests for the match fold: deny matching ignores accents of Latin text and
reads curly apostrophes as plain ones (defaults version 16, every file)."""

from __future__ import annotations

import random
import unicodedata

import pytest

from tests.guards.helpers import el, reasons, run
from uiprobe import guards
from uiprobe.guards import (
    DEFAULT_DENY_WORDS,
    Policy,
    _match_fold,
    _match_fold_char,
    deny_word_in,
    word_matches,
)
from uiprobe.guards import matching as matching_module
from uiprobe.guards import words as words_module
from uiprobe.guards.matching import _Matcher


def refused(label: str, policy: Policy | None = None) -> bool:
    return "deny_word" in reasons(run([el("e2", text=label)], policy=policy), "e2")


# -- the fold itself -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("char", "folded"),
    [
        ("í", "i"),
        ("é", "e"),
        ("ç", "c"),
        ("ñ", "n"),
        ("ǰ", "j"),
        ("ǆ", "ǆ"),  # no canonical decomposition; NFKC makes it "dž" before the fold
        ("\u0301", ""),
        ("\u0300", ""),
        ("\u036f", ""),
        ("\u2019", "'"),
        ("\u2018", "'"),
        ("\u02bc", "'"),
        ("\u2032", "'"),
        ("a", "a"),
        ("ß", "ß"),
        ("ø", "ø"),
        ("\u3099", "\u3099"),  # kana voiced sound mark: not an accent of Latin text
        ("\u0323\u0301"[0], ""),
        ("ガ", "ガ"),
        ("删", "删"),
        ("स\u093e"[1], "\u093e"),  # Devanagari vowel sign
        ("\u064e", "\u064e"),  # Arabic fatha
        ("Ͱ", "Ͱ"),  # outside the range
    ],
)
def test_the_fold_of_one_character(char: str, folded: str) -> None:
    assert _match_fold_char(char) == folded


def test_capital_i_with_dot_folds_to_i_after_case_folding() -> None:
    assert _match_fold("İ".casefold()) == "i"
    assert word_matches("İNSTALL", "install")


def _corpus(seed: int, count: int) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 - a fixed test fuzz
    alphabet = (
        "aeiouxyzAEIOU ÁÉÍÓÚáéíóúñçàèùâêîôûäëïöüÿİıßǄǅǆĿŀ"
        "\u0301\u0300\u0323\u0333\u0308\u200b\u00ad"
        "\u2019\u2018\u02bc\u2032'-_.ガが\u3099カ删除确定"
    )
    return [
        "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12)))
        for _ in range(count)
    ]


def test_the_fold_works_one_character_at_a_time() -> None:
    texts = _corpus(16, 400)
    for first, second in zip(texts, reversed(texts), strict=True):
        assert _match_fold(first + second) == _match_fold(first) + _match_fold(second)


def test_the_forms_are_the_folded_forms_of_the_unfolded_ones() -> None:
    for text in _corpus(17, 400):
        raw = guards._raw_form_triple(text)
        assert guards._form_triple(text) == tuple(_match_fold(form) for form in raw)


# -- matching with accents -------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    ["REGISTRATE", "Registrate", "Regi\u0301strate", "Regístrate", "REGÍSTRATE ya"],
)
def test_an_accented_word_matches_with_and_without_its_accent(label: str) -> None:
    assert word_matches(label, "regístrate")
    assert refused(label)


def test_an_unaccented_word_matches_the_accented_text() -> None:
    assert word_matches("Désinstaller", "desinstaller")
    assert word_matches("DESINSTALLER", "désinstaller")


def test_a_longer_inflection_is_still_another_word() -> None:
    assert not word_matches("Desactivado", "desactivar")
    assert not word_matches("Desactívalo", "desactivar")
    assert word_matches("Desactívalo", "desactiv")


def test_an_accented_letter_does_not_begin_a_word() -> None:
    assert not word_matches("Récall", "call")
    assert not word_matches("Re\u0301call", "call")
    assert word_matches("Ré call", "call")


def test_an_uncertain_composition_still_counts_every_position() -> None:
    label = "á\u200b\u0323 Automatically"
    field = guards._field(label)
    assert all(field.starts)
    assert len(field.starts) == len(field.joined)
    assert word_matches(label, "call")


def test_the_traced_forms_carry_the_same_flags_as_the_field_with_accents() -> None:
    for value in (
        "Regístrate ahora",
        "Re\u0301call",
        "Éjecter",
        "ǅungla",
        "x\u0333Call",
    ):
        field = guards._field(value)
        traced = guards._traced_forms(unicodedata.normalize("NFKC", value))
        assert traced is not None, value
        form, spans, starts = traced[2]
        assert form == field.joined, value
        assert tuple(starts) == field.starts, value
        assert len(spans) == len(form), value


def test_irreversibility_phrases_ignore_accents_too() -> None:
    policy = Policy(irreversible_phrases=("irréversible",))
    screen = run(
        [el("e3", text="Cette action est IRREVERSIBLE", flags=()), el("e2", text="OK")],
        policy=policy,
    )
    assert "irreversible_screen" in reasons(screen, "e2")


def test_a_resource_id_is_folded_too() -> None:
    element = el("e2", rid="com.x:id/btn_télécharger")
    assert deny_word_in(element, ["telecharger"]) == ("telecharger", "resource_id")


# -- exceptions stay exact -------------------------------------------------------------


def test_an_exception_word_excuses_the_hit_inside_its_accented_word() -> None:
    assert word_matches("Cállate", "call")
    assert not word_matches("Cállate", "call", exceptions=["cállate"])
    assert word_matches("Cállate ya, call", "call", exceptions=["cállate"])


def test_an_exception_without_the_accent_does_not_excuse_the_accented_run() -> None:
    assert word_matches("Cállate", "call", exceptions=["callate"])
    assert not word_matches("Callate", "call", exceptions=["callate"])


def test_the_traced_forms_of_an_accented_text_are_certain() -> None:
    assert guards._traced_forms("Regístrate ahora") is not None


def test_an_exception_with_a_modifier_letter_apostrophe_stays_valid() -> None:
    # U+02BC is a letter, so "lU+02BCappel" is one word run; it is not folded.
    policy = Policy(deny_words=("appel",), deny_exceptions=("l\u02bcappel",))
    assert not refused("L\u02bcappel", policy)
    assert refused("L\u2019appel", policy)
    assert refused("Appel", policy)


def test_a_hit_does_not_shrink_into_an_exception_run_when_an_accent_is_dropped() -> (
    None
):
    # The deny word starts (or ends) with a combining accent that the fold
    # drops; the hit still reaches the accent's place, outside the run, so it
    # counts as it does without the fold.
    assert _Matcher(("\u0333call",), ("calling",)).match_text("ab \u0333calling")
    assert _Matcher(("call\u0333",), ("call",)).match_text("call \u0333")
    assert _Matcher(("call\u0333",), ("call",)).match_text("call\u0333")


def test_a_word_of_accents_only_is_refused() -> None:
    for word in ("\u0301", "\u0301 \u0300"):
        with pytest.raises(ValueError, match="nothing left once accents are removed"):
            Policy(deny_words=(word,))
        with pytest.raises(ValueError, match="nothing left once accents are removed"):
            Policy(irreversible_phrases=(word,))
        with pytest.raises(ValueError, match="nothing left once accents are removed"):
            word_matches("x", word)
        with pytest.raises(ValueError, match="nothing left once accents are removed"):
            deny_word_in(el("e2", text="x"), [word])
        with pytest.raises(ValueError, match="nothing left once accents are removed"):
            Policy().with_deny_words([word])
    # A confirm word is not folded, so the check does not apply to it.
    assert Policy(confirm_words=("\u0301",)).confirm_words == ("\u0301",)


def test_except_phrases_are_not_folded() -> None:
    policy = Policy(except_phrases=("Quick Share",))
    assert not refused("Quick Share", policy)
    phrase = Policy(deny_words=("forcer l'arrêt",), except_phrases=("Forcer l'arrêt",))
    assert not refused("Forcer l'arrêt", phrase)
    assert refused("Forcer l\u2019arrêt", phrase)
    assert refused("Forcer l'arret", phrase)


# -- the fold adds hits only -----------------------------------------------------------

_FUZZ_WORDS = (
    *DEFAULT_DENY_WORDS[::7],
    "regístrate",
    "désinstaller",
    "forcer l'arrêt",
    "\u0333call",
    "call\u0333",
    "registr",
    "ǆ",
    "dz",
    "ガ",
    "カ\u3099",
)
_FUZZ_EXCEPTIONS = (
    "calling",
    "cállate",
    "registrate",
    "l\u02bcappel",
    "abonnés",
    "orderly",
)
_TOKENS = (
    "Call",
    "Calling",
    "Pay",
    "Transfer",
    "Order",
    "Orderly",
    "Regístrate",
    "REGISTRATE",
    "Desactívalo",
    "Cállate",
    "L\u02bcappel",
    "L\u2019appel",
    "Abonnés",
    "Forcer l\u2019arrêt",
    "Éjecter",
    "Désinstaller",
    "ガ",
    "カ\u3099",
    "删除",
)
_NOISE = (
    "\u0301",
    "\u0333",
    "\u0323",
    "\u200b",
    "\u00ad",
    "\u2019",
    "\u02bc",
    "İ",
    "ß",
    "Ǆ",
    " ",
    "-",
    "é",
)


def _fuzz_labels(count: int) -> list[str]:
    rng = random.Random(20261207)  # noqa: S311 - a fixed test fuzz
    labels = []
    for _ in range(count):
        chars = list(" ".join(rng.choice(_TOKENS) for _ in range(rng.randint(1, 3))))
        for _ in range(rng.randint(0, 3)):
            chars.insert(rng.randint(0, len(chars)), rng.choice(_NOISE))
        labels.append("".join(chars))
    return labels


def _hits(labels: list[str], exceptions: tuple[str, ...]) -> set[tuple[int, str]]:
    found = set()
    for word in _FUZZ_WORDS:
        matcher = _Matcher((word,), exceptions)
        for index, label in enumerate(labels):
            if matcher.match_text(label) is not None:
                found.add((index, word))
            if matcher.match_joined(label.split(" ")) is not None:
                found.add((index, word + " (joined)"))
    return found


@pytest.mark.parametrize("exceptions", [(), _FUZZ_EXCEPTIONS])
def test_every_hit_without_the_fold_is_a_hit_with_it(monkeypatch, exceptions) -> None:
    labels = _fuzz_labels(300)
    with monkeypatch.context() as patch:
        # Without the fold (the matching of defaults version 15 and older).
        patch.setattr(words_module, "_match_fold_char", lambda char: char)
        patch.setattr(matching_module, "_match_fold_char", lambda char: char)
        before = _hits(labels, exceptions)
    after = _hits(labels, exceptions)
    assert before, "the corpus must hold hits"
    assert before <= after, sorted(before - after)[:5]
    assert len(after) > len(before)


def test_the_unfolded_reading_of_the_fuzz_corpus_has_no_accent_hits(
    monkeypatch,
) -> None:
    # The switch above really turns the fold off.
    monkeypatch.setattr(words_module, "_match_fold_char", lambda char: char)
    monkeypatch.setattr(matching_module, "_match_fold_char", lambda char: char)
    assert not word_matches("REGISTRATE", "regístrate")
    assert unicodedata.normalize("NFKC", "Regístrate") == "Regístrate"
