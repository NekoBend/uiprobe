"""Normalizing text and matching deny words in it, without exception words."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from uiprobe.guards.constants import (
    _ACCENT_MARKS,
    _APOSTROPHES,
    _DEFAULT_IGNORABLE,
    _EMPTY_CATEGORIES,
    _JAPANESE_RANGES,
    _SEPARATOR_CHARS,
    _SPACES_RE,
    DEFAULT_DENY_WORDS,
    SUBSTRING_DENY_WORDS,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


# -- normalization and matching ------------------------------------------------


def normalize(value: str) -> str:
    """Return NFKC, case-folded, with every whitespace run made one space.

    NFKC maps full-width Latin letters to ASCII and half-width katakana to
    the full-width forms. The result has no leading or trailing space.
    """
    folded = unicodedata.normalize("NFKC", value).casefold()
    return _SPACES_RE.sub(" ", folded).strip()


def _is_default_ignorable(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _DEFAULT_IGNORABLE)


def _is_invisible(char: str) -> bool:
    """True for a character that carries no readable label (not whitespace)."""
    if char.isspace():
        return False
    return unicodedata.category(char) in _EMPTY_CATEGORIES or _is_default_ignorable(
        char
    )


def _strip_invisible(value: str) -> str:
    """Remove characters that carry no readable label (whitespace is kept)."""
    return "".join(char for char in value if not _is_invisible(char))


def _is_separator(char: str) -> bool:
    """True for a character the spaced form reads as a space (``_ - . / :``,
    Unicode dashes, middle dots)."""
    return char in _SEPARATOR_CHARS or unicodedata.category(char) == "Pd"


def _separators_to_spaces(value: str) -> str:
    return "".join(" " if _is_separator(char) else char for char in value)


def _camel_boundary(prev: str, char: str, following: str) -> bool:
    """True when a camelCase word starts at `char` (``signUp``, ``HTMLParser``)."""
    return char.isupper() and (
        prev.islower() or (prev.isupper() and following.islower())
    )


def _split_camel(value: str) -> str:
    """Insert a space at camelCase boundaries (``signUp``, ``HTMLParser``)."""
    out: list[str] = []
    for index, char in enumerate(value):
        if index and _camel_boundary(
            value[index - 1], char, value[index + 1 : index + 2]
        ):
            out.append(" ")
        out.append(char)
    return "".join(out)


# -- accents and curly apostrophes ---------------------------------------------------

# THE MATCH FOLD (the only place that defines it).
#
# Deny matching (deny words, irreversibility phrases) ignores the accents of
# Latin text and reads curly apostrophes as plain ones: "regístrate" matches
# "REGISTRATE", "transfer" matches "Transférer", "forcer l'arrêt" matches
# "Forcer l" + U+2019 + "arrêt". The fold is applied to the matching forms
# after NFKC and case folding, one character at a time, with no look at its
# neighbours:
#
# * a curly apostrophe (`_APOSTROPHES`) becomes ``'``;
# * a combining mark of `_ACCENT_MARKS` (U+0300 to U+036F) becomes nothing;
# * a Latin letter (`_is_latin_letter`) becomes its canonical decomposition
#   (NFD) without those marks (``í`` becomes ``i``, ``ǰ`` becomes ``j``);
# * every other character stays as it is (kana voiced sound marks, Chinese,
#   Devanagari and Arabic marks are not in the range).
#
# Deny matching runs twice, without and with the fold, and a hit counts when
# either reading counts it (`uiprobe.guards.matching._Matcher`): the reading
# without the fold is exactly the matching of defaults version 15, so nothing
# that version refuses is let through, whatever words, exception words and
# phrases a settings file holds. An exception word excuses a hit only where it
# does so in both readings. Exception words are compared with the word runs of
# the field exactly (`_exception_key`), and ``[deny] except_phrases`` with
# `normalize`; neither is folded. The word-start flags and the "not certain"
# checks are computed on the unfolded text and carried over (`_field`,
# `uiprobe.guards.matching._traced_forms`).

_FOLDED: dict[str, str] = {}


def _is_accent_mark(char: str) -> bool:
    return _ACCENT_MARKS[0] <= ord(char) <= _ACCENT_MARKS[1]


def _match_fold_char(char: str) -> str:
    """Return what the match fold makes of one character (see above)."""
    folded = _FOLDED.get(char)
    if folded is None:
        if _is_accent_mark(char):
            folded = ""
        elif char.isascii() or not _is_latin_letter(char):
            folded = char.translate(_APOSTROPHES)
        else:
            folded = "".join(
                part
                for part in unicodedata.normalize("NFD", char)
                if not _is_accent_mark(part)
            )
        _FOLDED[char] = folded
    return folded


def _match_fold(text: str) -> str:
    """Return `text` with the match fold applied to each character."""
    return "".join(_match_fold_char(char) for char in text)


def _raw_form_triple(value: str) -> tuple[str, str, str]:
    """Return the normalized, spaced and joined forms of a value, in order,
    before the match fold."""
    visible = _strip_invisible(unicodedata.normalize("NFKC", value))
    plain = normalize(visible)
    spaced = normalize(_separators_to_spaces(_split_camel(visible)))
    joined = "".join(spaced.split(" "))
    return plain, spaced, joined


def _form_triple(value: str, *, fold: bool = True) -> tuple[str, str, str]:
    """Return the normalized, spaced and joined forms of a value, in order,
    with the match fold applied unless `fold` is False."""
    plain, spaced, joined = _raw_form_triple(value)
    if not fold:
        return plain, spaced, joined
    return _match_fold(plain), _match_fold(spaced), _match_fold(joined)


def _forms(value: str, *, fold: bool = True) -> tuple[str, ...]:
    """Return the distinct normalized, spaced and joined forms of a value
    (with the match fold applied unless `fold` is False)."""
    # The spaced form is redundant with plain + joined (removing spaces on
    # both sides keeps a substring a substring); it is kept for clarity.
    return tuple(dict.fromkeys(_form_triple(value, fold=fold)))


def _is_word_char(char: str) -> bool:
    """True for a letter, a digit or a combining mark."""
    return char.isalnum() or unicodedata.category(char)[0] == "M"


def _visible_end(text: str, *, last: bool) -> str:
    """Return the first (or last) visible character of `text`, or ``""``."""
    chars = reversed(text) if last else iter(text)
    return next((c for c in chars if not _is_invisible(c)), "")


def _tight_separators(parts: Sequence[str]) -> list[str]:
    """Return the separator put before each part in the tight reading.

    The space between two parts is uiprobe's, not the app's. Where the last
    visible character before it and the first visible character after it
    are both letters, digits or combining marks, in any script, the parts
    are joined directly (``recorder`` + ``s`` reads ``recorders``,
    ``削除済み`` + ``にする`` reads ``削除済みにする``). A part with no visible
    character is joined directly and does not count as either side, so
    ``削除済み`` + U+200B + ``にする`` reads as one word too, and a first part
    with no visible character adds no space before the next one.
    """
    separators: list[str] = []
    last = ""
    for part in parts:
        first = _visible_end(part, last=False)
        if not separators:
            separators.append("")
        elif first and last and not (_is_word_char(last) and _is_word_char(first)):
            separators.append(" ")
        else:
            separators.append("")
        tail = _visible_end(part, last=True)
        if tail:
            last = tail
    return separators


def _join(parts: Sequence[str], separators: Sequence[str]) -> tuple[str, list[int]]:
    """Join the parts with the separators; return the text and where each
    part starts in it."""
    out: list[str] = []
    starts: list[int] = []
    length = 0
    for separator, part in zip(separators, parts, strict=True):
        out.append(separator)
        length += len(separator)
        starts.append(length)
        out.append(part)
        length += len(part)
    return "".join(out), starts


def _alone_in_join(raw: str, start: int, end: int, part: tuple[int, int]) -> bool:
    """True when ``raw[start:end]``, an exception run inside the value at
    ``raw[part[0]:part[1]]``, has real boundaries in the values written one
    after another (`raw`, with no separator added).

    Inside the value, the run already stands alone (`_Excuser`). Where the
    run reaches the start of the value (past invisible characters and
    combining marks) or its end (past invisible characters), the nearest
    visible character of the neighbouring values must not be a letter, a
    digit or a combining mark; values with only invisible characters are
    passed over.
    """
    first, last = part
    before = start - 1
    while before >= first and (
        _is_invisible(raw[before]) or unicodedata.category(raw[before])[0] == "M"
    ):
        before -= 1
    if before < first:
        before = first - 1
        while before >= 0 and _is_invisible(raw[before]):
            before -= 1
        if before >= 0 and _is_word_char(raw[before]):
            return False
    after = end
    while after < last and _is_invisible(raw[after]):
        after += 1
    if after >= last:
        after = last
        while after < len(raw) and _is_invisible(raw[after]):
            after += 1
        if after < len(raw) and _is_word_char(raw[after]):
            return False
    return True


def _is_japanese_letter(char: str) -> bool:
    """True for a letter of the Japanese script (kana, ``ー``, ``々``, kanji)."""
    if not unicodedata.category(char).startswith("L"):
        return False
    code = ord(char)
    return any(low <= code <= high for low, high in _JAPANESE_RANGES)


def _phrase_key(phrase: str) -> str:
    """Return what decides which texts an irreversibility phrase matches.

    The phrase normalized with curly apostrophes read as plain ones and with
    every space and separator removed: the matching always compares this
    form with the same form of the text, and every other form that matches
    implies that this one does. Two phrases with the same key match the
    same texts.
    """
    visible = _strip_invisible(
        unicodedata.normalize("NFKC", phrase.translate(_APOSTROPHES))
    )
    spaced = normalize(_separators_to_spaces(_split_camel(visible)))
    return "".join(spaced.split(" "))


def _check_word(word: str) -> str:
    if not normalize(word) or not _has_content(word):
        msg = f"word is empty after normalization: {word!r}"
        raise ValueError(msg)
    return word


def _check_folds(word: str) -> None:
    """Raise when the match fold leaves nothing of a word that had something:
    a word of combining accents only (U+0300 to U+036F) and spaces would then
    match nothing, where without the fold it matched those accents.

    Raises:
        ValueError: Every form of the word is empty after the match fold, and
            one was not before it.
    """
    raw = _raw_form_triple(word)
    if any(raw) and not any(_match_fold(form).strip() for form in raw):
        msg = f"word has nothing left once accents are removed: {word!r}"
        raise ValueError(msg)


# Words that passed `_check_deny_word` (every `Policy` checks the same few
# hundred default words again). Bounded, so that words a caller makes up
# cannot grow it without end.
_CHECKED_DENY_WORDS: set[str] = set()
_MAX_CHECKED_DENY_WORDS: Final = 4096


def _check_deny_word(word: str) -> str:
    """Check a deny word or an irreversibility phrase (`_check_word` and
    `_check_folds`).

    Raises:
        ValueError: The word is empty after normalization or holds nothing
            but combining accents and spaces.
    """
    if type(word) is str and word in _CHECKED_DENY_WORDS:
        return word
    _check_word(word)
    _check_folds(word)
    if type(word) is str and len(_CHECKED_DENY_WORDS) < _MAX_CHECKED_DENY_WORDS:
        _CHECKED_DENY_WORDS.add(word)
    return word


MAX_EXCEPT_PHRASE_LENGTH: Final = 80


def _except_phrase_key(phrase: str) -> str:
    """Check an exception phrase; return `normalize` of it, the form it is
    compared with (two phrases with the same form are one phrase).

    Raises:
        ValueError: The phrase is not 1 to 80 characters long, holds a control
            or an invisible character, or has no letter.
    """
    if not 1 <= len(phrase) <= MAX_EXCEPT_PHRASE_LENGTH:
        msg = (
            f"phrase must be 1 to {MAX_EXCEPT_PHRASE_LENGTH} characters long,"
            f" this one has {len(phrase)}"
        )
        raise ValueError(msg)
    for char in phrase:
        if unicodedata.category(char) == "Cc" or _is_invisible(char):
            msg = f"phrase holds a control or invisible character (U+{ord(char):04X})"
            raise ValueError(msg)
    key = normalize(phrase)
    if not any(char.isalpha() for char in key):
        msg = f"phrase has no letter: {phrase!r}"
        raise ValueError(msg)
    return key


def _forms_match(word_forms: tuple[str, ...], field_forms: tuple[str, ...]) -> bool:
    return any(w in f for w in word_forms if w for f in field_forms)


# -- where a deny word may start ---------------------------------------------------

# THE WORD-START RULE (the only place that defines it).
#
# A deny word whose joined form (`_form_triple`, third form: spaces and
# separators removed) starts with a Latin letter matches in a text,
# description or hint only where its first character begins a word of the
# field, except the money words (`SUBSTRING_DENY_WORDS`: pay, buy, purchase,
# checkout, subscribe), which match anywhere. Every other deny word (Japanese,
# any other script, a word that starts with a digit) and every resource id
# match anywhere, as substrings.
# There is no word-end requirement: ``call`` matches ``Calling``, ``pay``
# matches ``Payment``.
#
# A character of the field (NFKC, invisible characters not counted) begins a
# word unless the character before it is inside a Latin word. The character
# before is inside a Latin word when it is a Latin letter, or a combining mark
# that follows one. Everything else is a boundary:
#
# * the start of the field;
# * a space, ``_ - . / :``, a Unicode dash and the middle dots (they are read
#   as spaces by the forms), any other punctuation or symbol, and an
#   apostrophe (``l'order`` matches ``order``);
# * a digit, so ``2call`` and ``Tap2Pay`` match ``call`` and ``pay``;
# * a letter of another script (a Japanese letter before ``call``);
# * a removed invisible character (``auto`` + U+200B + ``call`` matches
#   ``call``; ``Ca`` + U+00AD + ``ll`` still matches, the start is the ``C``);
# * a camelCase boundary (`_camel_boundary`): ``signUp`` has a start at
#   ``Up``, ``autoCall`` at ``Call``, ``HTMLCall`` at ``Call``. It compares the
#   characters next to each other, so a combining mark between two letters
#   hides it (``x`` + U+0332 + ``Call`` has no start at ``Call``), and an
#   all-capital run has none (``AUTOCALL``). These are accepted gaps.
#
# The check runs on the joined form, with a flag per character telling
# whether that character began a word in the spaced reading, so a word with a
# space in it still matches across spaces and separators (``sign up`` in
# ``signUp`` and in ``Sign-up``), and ``Re call`` (two words) matches ``call``
# while ``Recall`` does not.


def _is_latin_letter(char: str) -> bool:
    """True for a letter of the Latin script (``a``, ``é``, ``ß``)."""
    if char.isascii():
        return char.isalpha()
    return unicodedata.category(char)[0] == "L" and unicodedata.name(
        char, ""
    ).startswith("LATIN")


def _visible_starts(text: str) -> list[tuple[int, str, bool, bool]]:
    """Return ``(index, char, camel, start)`` for each visible character of an
    NFKC `text`: its index in `text`, whether a camelCase word starts at it and
    whether it begins a word (see the word-start rule above)."""
    visible = [(i, c) for i, c in enumerate(text) if not _is_invisible(c)]
    out: list[tuple[int, str, bool, bool]] = []
    inside = False
    previous = -1
    for position, (index, char) in enumerate(visible):
        if index != previous + 1:  # an invisible character stood in between
            inside = False
        following = visible[position + 1][1] if position + 1 < len(visible) else ""
        camel = bool(position) and _camel_boundary(
            visible[position - 1][1], char, following
        )
        out.append((index, char, camel, not inside or camel))
        if _is_latin_letter(char):
            inside = True
        elif unicodedata.category(char)[0] != "M":
            inside = False
        previous = index
    return out


@dataclass(frozen=True, slots=True)
class _Field:
    """The forms of a field value and, for the joined form, which characters
    begin a word."""

    forms: tuple[str, ...]
    joined: str
    starts: tuple[bool, ...]


def _field_pair(value: str) -> tuple[_Field, _Field]:
    """Return the fields of `value` without and with the match fold; the
    second is the first object itself when the fold changes nothing."""
    raw, triple, uncertain = _raw_field(value)
    folded = _fold_field(raw, triple, uncertain=uncertain)
    return raw, (raw if folded == raw else folded)


def _fold_field(
    raw: _Field, triple: tuple[str, str, str], *, uncertain: bool
) -> _Field:
    """Return the field `raw` (built from `triple`) with the match fold; when
    its flags are not `uncertain`, only the first character a character folds
    to keeps its flag, otherwise every position starts a word."""
    folded_chars: list[str] = []
    folded_flags: list[bool] = []
    for char, start in zip(raw.joined, raw.starts, strict=True):
        out = _match_fold_char(char)
        folded_chars.append(out)
        if out:
            folded_flags.extend([start, *([uncertain] * (len(out) - 1))])
    return _Field(
        tuple(dict.fromkeys(_match_fold(form) for form in triple)),
        "".join(folded_chars),
        tuple(folded_flags),
    )


def _field(value: str, *, fold: bool = True) -> _Field:
    """Return the forms of `value` with the word starts of its joined form.

    With `fold` False these are the forms without the match fold. Otherwise
    the flags are found on the joined form before the fold and then carried
    over: each character's flag goes to the first character it folds to; a
    character that folds to nothing (a combining accent) leaves none.
    """
    raw, triple, uncertain = _raw_field(value)
    return _fold_field(raw, triple, uncertain=uncertain) if fold else raw


def _raw_field(value: str) -> tuple[_Field, tuple[str, str, str], bool]:
    """Return the field of `value` without the match fold, its raw forms and
    whether its flags were not certain (see `_field`)."""
    triple = _raw_form_triple(value)
    joined = triple[2]
    flags: list[bool] = []
    built: list[str] = []
    visible = _visible_starts(unicodedata.normalize("NFKC", value))
    for _, char, _, start in visible:
        if char.isspace() or _is_separator(char):
            continue
        folded = char.casefold()
        built.append(folded)
        flags.extend([start, *([False] * (len(folded) - 1))])
    shown = "".join(char for _, char, _, _ in visible)
    if unicodedata.normalize("NFKC", shown) != shown or "".join(built) != joined:
        # Removing an invisible character let NFKC compose two characters
        # (a + U+200B + U+0323 + acute, j + U+200B + U+030C: the length may stay
        # the same and case folding may take the composed form apart again, so
        # the composition is looked for before the fold): the flags are not
        # certain, so every position starts a word.
        return (
            _Field(tuple(dict.fromkeys(triple)), joined, (True,) * len(joined)),
            triple,
            True,
        )
    return _Field(tuple(dict.fromkeys(triple)), joined, tuple(flags)), triple, False


@dataclass(frozen=True, slots=True)
class _Word:
    """A deny word: its forms, its joined form and whether the word-start rule
    applies to it (its joined form starts with a Latin letter)."""

    forms: tuple[str, ...]
    joined: str
    at_start: bool


# `SUBSTRING_DENY_WORDS` after `normalize`: the money words, which keep the
# plain substring reading (see the word-start rule above).
_SUBSTRING_KEYS: Final = frozenset(normalize(word) for word in SUBSTRING_DENY_WORDS)


def _word(word: str, *, fold: bool = True) -> _Word:
    """Return the matching forms of a deny word (with the match fold applied
    unless `fold` is False).

    Raises:
        ValueError: The word holds nothing but combining accents and spaces
            (`_check_folds`).
    """
    _check_folds(word)
    triple = _form_triple(word, fold=fold)
    joined = triple[2]
    # The first character of the word as written (after NFKC, before any
    # whitespace or invisible character is removed) decides: a word that starts
    # with punctuation, a digit or a space ("-ship", "2call", " ship") keeps the
    # substring reading, whatever its joined form starts with. The money-word
    # check uses the cleaned spelling, as the matching does: an invisible
    # character inside "pay" does not make it another word.
    written = unicodedata.normalize("NFKC", word)
    return _Word(
        tuple(dict.fromkeys(triple)),
        joined,
        bool(written)
        and bool(joined)
        and _is_latin_letter(written[0])
        and triple[0] not in _SUBSTRING_KEYS,
    )


def _word_hit(word: _Word, field: _Field, *, at_start: bool = True) -> bool:
    """True when the deny word occurs in the field.

    With `at_start` (the default) a Latin word must begin at a word start; a
    resource id or an irreversibility phrase is matched with `at_start` False,
    as a plain substring.
    """
    if not (at_start and word.at_start):
        return _forms_match(word.forms, field.forms)
    needle = word.joined
    start = field.joined.find(needle)
    while start != -1:
        if field.starts[start]:
            return True
        start = field.joined.find(needle, start + 1)
    return False


# -- exception words ---------------------------------------------------------------


def _in_word(char: str, *, inside: bool) -> bool:
    """True for a character that belongs to a word run.

    A run is a maximal sequence of letters and digits (`str.isalnum`) with the
    combining marks (category M) that follow them; a mark starts no run.
    """
    return char.isalnum() or (inside and unicodedata.category(char)[0] == "M")


def _word_runs(text: str) -> list[tuple[int, int]]:
    """Return the ``(start, end)`` index pairs of the word runs of `text`."""
    runs: list[tuple[int, int]] = []
    start = -1
    for index, char in enumerate(text):
        if _in_word(char, inside=start != -1):
            if start == -1:
                start = index
        elif start != -1:
            runs.append((start, index))
            start = -1
    if start != -1:
        runs.append((start, len(text)))
    return runs


def _is_combining(char: str) -> bool:
    return unicodedata.category(char)[0] == "M"


def _stands_alone(text: str, start: int, end: int) -> bool:
    """True when ``text[start:end]`` is a whole word even with the invisible
    characters around it removed.

    Deny matching removes invisible characters, so ``recorder`` + U+200B +
    ``s`` reads as ``recorders`` and ``x`` + U+200B + U+0332 + ``recorder``
    as one word. Before the span, invisible characters and combining marks
    are passed over: a letter or digit found there joins the span. After it,
    invisible characters are passed over: a letter, digit or combining mark
    found there joins the span.
    """
    before = start - 1
    while before >= 0 and (_is_invisible(text[before]) or _is_combining(text[before])):
        before -= 1
    if before >= 0 and text[before].isalnum():
        return False
    after = end
    while after < len(text) and _is_invisible(text[after]):
        after += 1
    return not (
        after < len(text) and (text[after].isalnum() or _is_combining(text[after]))
    )


def _exception_key(word: str) -> str:
    """Return the form a word run is compared with: NFKC, then case-folded.

    Raises:
        ValueError: The word is empty after normalization, holds an invisible
            character (a default-ignorable one such as U+200B or the
            variation selector U+FE0F, or a format or control character:
            deny matching removes them, so the exception could equal a deny
            word in disguise), or is not one word of letters and digits (a
            space, a separator or punctuation in it would keep it from ever
            being equal to a word of a text).
    """
    _check_word(word)
    if any(_is_invisible(char) for char in word):
        msg = f"exception word holds an invisible character: {word!r}"
        raise ValueError(msg)
    folded = unicodedata.normalize("NFKC", word)
    if _word_runs(folded) != [(0, len(folded))]:
        msg = f"exception word must be one word of letters and digits: {word!r}"
        raise ValueError(msg)
    return folded.casefold()


def _is_builtin_word(word: str) -> bool:
    """True for a deny word equal to a built-in one after `normalize`.

    Only such a word is weakened by the built-in exception words.
    """
    return normalize(word) in _BUILTIN_WORD_KEYS


def _check_collection(exceptions: Iterable[str]) -> Iterable[str]:
    if isinstance(exceptions, str):
        msg = "exception words must be a collection of words, not one string"
        raise TypeError(msg)
    return exceptions


def _exception_keys(exceptions: Iterable[str]) -> frozenset[str]:
    return frozenset(_exception_key(word) for word in _check_collection(exceptions))


def _check_no_conflict(
    exceptions: Iterable[str], deny_words: Iterable[str], *, fold: bool = True
) -> None:
    """Raise when an exception word equals a deny word (see `Policy`); with
    `fold` False, only when it equals one without the match fold.

    Raises:
        ValueError: An exception word equals a deny word (any of its forms).
    """
    exceptions = tuple(exceptions)
    if not exceptions:
        return
    deny_forms = _deny_forms(deny_words, fold=fold)
    for exception in exceptions:
        word = _exception_conflict(exception, deny_forms, fold=fold)
        if word is not None:
            msg = (
                f"exception word {exception!r} equals the deny word {word!r}"
                f"{_fold_note(exception, word)}; an exception cannot excuse its"
                " own deny word"
            )
            raise ValueError(msg)


# What makes a deny word built-in (`_is_builtin_word`) and an exception word
# built-in (its key is one of these): built-in exceptions excuse only hits of
# built-in deny words.
_BUILTIN_WORD_KEYS: Final = frozenset(normalize(word) for word in DEFAULT_DENY_WORDS)


def _deny_forms(words: Iterable[str], *, fold: bool = True) -> dict[str, str]:
    """Return every form (see `_forms`) of the deny words, each with its word."""
    found: dict[str, str] = {}
    for word in words:
        for form in _forms(word, fold=fold):
            found.setdefault(form, word)
    return found


def _fold_note(exception: str, word: str) -> str:
    """Return " apart from accents or apostrophes" when the exception word
    equals the deny word only once the match fold is applied, else ""."""
    if _exception_key(exception) in _forms(word, fold=False):
        return ""
    return " apart from accents or apostrophes"


def _exception_conflict(
    exception: str, deny_forms: dict[str, str], *, fold: bool = True
) -> str | None:
    """Return the deny word that the exception word equals, or None.

    `deny_forms` comes from `_deny_forms` (with the same `fold`). Equal means
    that one of the deny word's forms is the exception's key with the match
    fold applied (the forms are folded), so that every whole-word hit of that
    deny word would be excused: ``registrate`` equals ``regístrate`` too,
    because the deny word also matches "Registrate", where the exception would
    excuse it. With `fold` False the key is compared as it is.
    """
    key = _exception_key(exception)
    return deny_forms.get(_match_fold(key) if fold else key)


def _has_content(value: str) -> bool:
    return any(not char.isspace() and not _is_invisible(char) for char in value)


def _clean(value: str) -> str:
    return _strip_invisible(value).strip()


def _is_mark(char: str) -> bool:
    return char.isspace() or unicodedata.category(char)[0] in "PS"


def _strip_marks(label: str) -> str:
    """Remove whitespace, punctuation and symbols around a label.

    Both ends are trimmed until they stop changing, so ``( OK )``, ``OK!`` and
    ``[ OK ]`` all become ``OK``.
    """
    start, end = 0, len(label)
    while start < end and _is_mark(label[start]):
        start += 1
    while end > start and _is_mark(label[end - 1]):
        end -= 1
    return label[start:end]


def _confirm_form(value: str) -> str:
    """Return the form compared with the confirm words (label and words alike)."""
    return _strip_marks(_strip_invisible(normalize(_clean(value))).strip())
