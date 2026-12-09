"""Exception words (the traced forms), the matchers and the word checks."""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING, Final

from uiprobe.guards.constants import (
    _APOSTROPHES,
    _CACHED_VALUE_LENGTH,
    _ID_SEPARATOR,
    DEFAULT_DENY_EXCEPTIONS,
)
from uiprobe.guards.words import (
    _alone_in_join,
    _check_collection,
    _check_no_conflict,
    _check_word,
    _exception_keys,
    _Field,
    _field_pair,
    _is_builtin_word,
    _is_separator,
    _join,
    _match_fold_char,
    _raw_form_triple,
    _stands_alone,
    _tight_separators,
    _visible_starts,
    _Word,
    _word,
    _word_hit,
    _word_runs,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from uiprobe.model import Element


def word_matches(value: str, word: str, *, exceptions: Iterable[str] = ()) -> bool:
    """Return True if the deny `word` matches the field `value`.

    The word matches when one of its forms is a substring of a form of the
    value (see the module docstring); a word that starts with a Latin letter
    must also begin at the start of a word of the value (`_visible_starts`).
    With `exceptions` (exception words such
    as ``("calling",)``), an occurrence of the word that lies
    completely inside a whole word of `value` equal to an exception word does
    not count; every other occurrence still does (see `_Excuser`). This is
    the rule of the text, content description and hint fields and of the
    joined texts; a resource id is matched without exceptions.

    A built-in exception word (equal to one of `DEFAULT_DENY_EXCEPTIONS`,
    which is empty) would apply only when `word` is a built-in deny word
    (equal to one of `DEFAULT_DENY_WORDS` after `normalize`); any other
    exception word applies to every deny word.

    Raises:
        TypeError: `exceptions` is one string, not a collection of words.
        ValueError: The word is empty after normalization, an exception word
            is not one word of letters and digits (or holds an invisible
            character), or an exception word equals `word` (see `Policy`).
    """
    _check_word(word)
    exceptions = tuple(_check_collection(exceptions))
    matcher = _Matcher((word,), exceptions)
    _check_no_conflict(exceptions, (word,))
    return matcher.match_text(value) is not None


# The same as `_exception_key` of each word (a test checks it); that function
# needs helpers defined further down.
_BUILTIN_EXCEPTION_KEYS: Final = frozenset(
    unicodedata.normalize("NFKC", word).casefold() for word in DEFAULT_DENY_EXCEPTIONS
)


# A traced form: the form, the index in the text of the character each form
# character comes from, and whether that character begins a word (the
# word-start rule, `_visible_starts`; only the joined form's flags are used).
_TracedForm = tuple[str, list[int], list[bool]]

# The two readings of deny matching: without the match fold (the matching of
# defaults version 15) and with it. A hit counts when either reading counts it.
_READINGS: Final = (False, True)


def _fold_traced(
    pairs: Iterable[tuple[str, int, bool]],
) -> list[tuple[str, int, bool]]:
    """Case-fold, make every whitespace run one space and strip, with sources
    and word starts."""
    out: list[tuple[str, int, bool]] = []
    for char, source, start in pairs:
        for position, folded in enumerate(char.casefold()):
            if not folded.isspace():
                out.append((folded, source, start and position == 0))
            elif out and out[-1][0] != " ":
                out.append((" ", source, False))
    if out and out[-1][0] == " ":
        out.pop()
    return out


def _traced_forms(text: str, *, fold: bool = True) -> list[_TracedForm] | None:
    """Return the three forms of an NFKC text, each with the index in `text`
    of the character that every form character comes from and whether it
    begins a word; with `fold` (the default) the match fold is applied after
    the check below.

    The forms are built character by character the way `_form_triple` builds
    them; None when the result differs from the forms without the fold (for
    example when removing an invisible character lets NFKC compose two
    characters), so that the caller can count every hit. The fold works one
    character at a time: each output character keeps the source of the
    character it comes from, and only the first one keeps its start flag.
    """
    visible: list[tuple[str, int, bool]] = []
    separated: list[tuple[str, int, bool]] = []
    for index, char, camel, start in _visible_starts(text):
        visible.append((char, index, start))
        if camel:
            separated.append((" ", index, False))
        separated.append((" " if _is_separator(char) else char, index, start))
    shown = "".join(char for char, _, _ in visible)
    if unicodedata.normalize("NFKC", shown) != shown:
        return None  # removing an invisible character composed two characters
    plain = _fold_traced(visible)
    spaced = _fold_traced(separated)
    joined = [item for item in spaced if item[0] != " "]
    traced = [
        (
            "".join(char for char, _, _ in items),
            [index for _, index, _ in items],
            [start for _, _, start in items],
        )
        for items in (plain, spaced, joined)
    ]
    # Checked before the match fold, so that the fold cannot make two forms
    # that differ look alike (the trace would then be trusted where it is not).
    if tuple(form for form, _, _ in traced) != _raw_form_triple(text):
        return None
    if not fold:
        return traced
    return [_fold_accents(*item) for item in traced]


def _fold_accents(form: str, sources: list[int], starts: list[bool]) -> _TracedForm:
    """Apply the match fold (`uiprobe.guards.words._match_fold`) to a traced
    form: each output character keeps the source of the character it comes
    from, and only the first one keeps its start flag; a character that folds
    to nothing leaves nothing."""
    chars: list[str] = []
    out_sources: list[int] = []
    out_starts: list[bool] = []
    for char, source, start in zip(form, sources, starts, strict=True):
        for position, folded in enumerate(_match_fold_char(char)):
            chars.append(folded)
            out_sources.append(source)
            out_starts.append(start and position == 0)
    return "".join(chars), out_sources, out_starts


def _hit_outside(
    form: str,
    sources: list[int],
    word_form: str,
    runs: list[tuple[int, int]],
    starts: list[bool] | None = None,
) -> bool:
    """True when an occurrence of `word_form` in `form` is outside every run.

    With `starts` (the word starts of `form`), only an occurrence that begins
    a word is looked at.

    `runs` are disjoint and in text order, and the sources of later
    occurrences do not start earlier (the traced forms keep text order), so
    one index moves forward through the runs: the work is linear in the
    number of occurrences plus runs. An occurrence that starts before the
    current run counts, which can only block more.
    """
    index = 0
    start = form.find(word_form)
    while start != -1:
        if starts is not None and not starts[start]:
            start = form.find(word_form, start + 1)
            continue
        span = sources[start : start + len(word_form)]
        low, high = min(span), max(span)
        while index < len(runs) and runs[index][1] <= low:
            index += 1
        if index == len(runs) or not runs[index][0] <= low or high >= runs[index][1]:
            return True
        start = form.find(word_form, start + 1)
    return False


# The traced forms of a field (`_traced_forms`) and its exception runs, each
# as ``(start, end, builtin)``: builtin is True when the run equals a built-in
# exception word.
_Traced = tuple[list[_TracedForm], list[tuple[int, int, bool]]]


def _hit_counts(
    word: _Word,
    traced: Sequence[_TracedForm],
    runs: list[tuple[int, int]],
    *,
    at_start: bool = True,
) -> bool:
    """True when an occurrence of the deny word in the traced forms is outside
    every run. A word is looked for in all three forms, each with its own
    span, so a hit that reaches a character the joined form leaves out (the
    ``-`` of ``call-``) is outside a run that ends before it. A Latin word
    must also begin a word (see `_word_hit`), by the flags of its form."""
    use_starts = at_start and word.at_start
    return any(
        _hit_outside(form, sources, word_form, runs, starts if use_starts else None)
        for form, sources, starts in traced
        for word_form in word.forms
        if word_form
    )


class _Excuser:
    """Decides whether a deny-word hit in a field lies inside an exception word.

    An exception applies only where it is one whole word of the field: a word
    run (see `_word_runs`) of the field after NFKC, with the invisible
    characters still in place (they end a run), whose case-folded text equals
    the key of an exception word, and whose characters NFKC left unchanged
    (a circled or full-width letter in the run fails it). The deny words are
    found on the normalized forms of the field (`_form_triple`); every hit is
    traced back to the characters it comes from, and it is excused only when
    all of them lie inside one such run. Every hit is checked on its own, so
    one hit outside every exception run counts. When tracing is not certain
    (NFKC of the characters one by one differs from NFKC of the whole field,
    or a traced form differs from the real one), every hit counts. A run that
    equals a built-in exception word (`DEFAULT_DENY_EXCEPTIONS`) excuses only
    hits of a built-in deny word; a run equal to any other exception word
    excuses hits of every deny word.
    """

    def __init__(self, keys: frozenset[str]) -> None:
        self.keys = keys
        self._cache: dict[tuple[bool, str], _Traced | None] = {}
        # The last long value (not cached): a joined text is matched against
        # every deny word that hits it.
        self._last: tuple[tuple[bool, str], _Traced | None] | None = None

    def counts(
        self,
        value: str,
        word: _Word,
        *,
        builtin: bool,
        at_start: bool = True,
        fold: bool = True,
    ) -> bool:
        """Return True when a hit of the deny word in `value` is not excused.

        `builtin` tells whether the deny word is a built-in one
        (`_is_builtin_word`); otherwise the built-in exception words do not
        excuse it. `fold` tells the reading the hit was found in (`word` holds
        the forms of that reading). The caller has already found at least one
        hit.
        """
        traced = self._trace(value, fold=fold)
        if traced is None:
            return True
        forms, tagged = traced
        runs = [(first, end) for first, end, own in tagged if builtin or not own]
        if not runs:
            return True
        return _hit_counts(word, forms, runs, at_start=at_start)

    def _trace(self, value: str, *, fold: bool) -> _Traced | None:
        """Return the traced forms and the exception runs, or None when no
        hit can be excused (no exception run, or tracing is not certain).
        """
        key = (fold, value)
        if key in self._cache:
            return self._cache[key]
        if self._last is not None and self._last[0] == key:
            return self._last[1]
        result = self._compute(value, fold=fold)
        if len(value) <= _CACHED_VALUE_LENGTH:
            self._cache[key] = result
        else:
            self._last = (key, result)
        return result

    def _compute(self, value: str, *, fold: bool) -> _Traced | None:
        if not self.keys:
            return None
        traced = _nfkc_traced(value)
        if traced is None:
            return None
        text, unchanged, origin = traced
        runs = self._runs(value, text, unchanged, origin)
        if not runs:
            return None
        forms = _traced_forms(text, fold=fold)
        if forms is None:
            return None
        return forms, runs

    def _runs(
        self, value: str, text: str, unchanged: list[bool], origin: list[int]
    ) -> list[tuple[int, int, bool]]:
        """Return the exception runs of `text` (the NFKC of `value`).

        A run counts only when it is a whole word both after NFKC and in the
        original text: NFKC can create a boundary (U+013F becomes "L" and a
        middle dot), and invisible characters can hide a longer word. The
        characters of a counted run are unchanged by NFKC, so the run is the
        same span of the original text.
        """
        return [
            (start, end, text[start:end].casefold() in _BUILTIN_EXCEPTION_KEYS)
            for start, end in _word_runs(text)
            if text[start:end].casefold() in self.keys
            and all(unchanged[start:end])
            and _stands_alone(text, start, end)
            and _stands_alone(value, origin[start], origin[end - 1] + 1)
        ]

    def part_runs(self, value: str) -> list[tuple[int, int, bool]]:
        """Return the exception runs of one field value as spans of the value
        itself (before NFKC); none when tracing is not certain."""
        if not self.keys:
            return []
        traced = _nfkc_traced(value)
        if traced is None:
            return []
        text, unchanged, origin = traced
        return [
            (origin[start], origin[end - 1] + 1, builtin)
            for start, end, builtin in self._runs(value, text, unchanged, origin)
        ]


def _nfkc_traced(value: str) -> tuple[str, list[bool], list[int]] | None:
    """Return the NFKC of `value` with, per character, whether NFKC left its
    source character unchanged and the index of that source character; None
    when NFKC of the characters one by one differs from NFKC of the whole."""
    chars: list[str] = []
    unchanged: list[bool] = []
    origin: list[int] = []
    for index, char in enumerate(value):
        mapped = unicodedata.normalize("NFKC", char)
        chars.extend(mapped)
        unchanged.extend([mapped == char] * len(mapped))
        origin.extend([index] * len(mapped))
    text = "".join(chars)
    if text != unicodedata.normalize("NFKC", value):
        return None
    return text, unchanged, origin


class _Joined:
    """The joined text of several field values, matched with exceptions.

    An exception may excuse a hit only when the hit and the exception word
    around it both lie inside the value of one field, and the exception word
    is a whole word there (`_Excuser`) with real boundaries in the joined
    text too (`_alone_in_join`: the neighbouring value's adjacent visible
    character is not a letter, digit or combining mark). Hits are found in
    two readings, the values joined by one space and the tight reading
    (`_tight_separators`), and traced back to the characters of the values;
    a hit that spans two values, or one that cannot be traced, counts. A
    hit found in either reading counts unless it is excused there. Each
    reading is matched without and with the match fold (`_READINGS`).
    """

    def __init__(
        self,
        parts: Sequence[str],
        excuser: _Excuser,
        folds: tuple[bool, ...] = _READINGS,
        folded_excuser: _Excuser | None = None,
    ) -> None:
        self._parts = tuple(parts)
        # The exception words of each reading (without and with the fold).
        self._excusers = (
            excuser,
            excuser if folded_excuser is None else folded_excuser,
        )
        self._folds = folds
        # The exception spans, as (part, start, end, builtin) in the part's own
        # text; found on the first hit, so a text without hits costs nothing
        # more than the matching without exceptions.
        self._spans: dict[bool, list[tuple[int, int, int, bool]]] = {}
        # Per reading: its forms, where each part starts in it, and its traced
        # forms (built only when a hit there needs an exception span).
        self._readings: list[tuple[str, tuple[_Field, _Field], list[int]]] = []
        self._traced: dict[tuple[bool, str], list[_TracedForm] | None] = {}
        seen: set[str] = set()
        for separators in ([" "] * len(parts), _tight_separators(parts)):
            separators[0] = ""
            text, starts = _join(parts, separators)
            if text in seen:
                continue
            seen.add(text)
            self._readings.append((text, _field_pair(text), starts))

    def _exception_spans(self, *, fold: bool) -> list[tuple[int, int, int, bool]]:
        if fold not in self._spans:
            excuser = self._excusers[1 if fold else 0]
            parts = self._parts
            raw, raw_starts = _join(parts, [""] * len(parts))
            spans: list[tuple[int, int, int, bool]] = []
            for index, part in enumerate(parts):
                for start, end, builtin in excuser.part_runs(part):
                    offset = raw_starts[index]
                    bounds = (offset, offset + len(part))
                    if _alone_in_join(raw, offset + start, offset + end, bounds):
                        spans.append((index, start, end, builtin))
            self._spans[fold] = spans
        return self._spans[fold]

    def counts(self, words: _WordPair, *, builtin: bool, at_start: bool = True) -> bool:
        """Return True when a hit of the word counts in either reading."""
        for text, fields, starts in self._readings:
            for fold, word, field in _looks(words, fields, self._folds):
                if not _word_hit(word, field, at_start=at_start):
                    continue
                usable = [
                    (starts[i] + a, starts[i] + b)
                    for i, a, b, own in self._exception_spans(fold=fold)
                    if builtin or not own
                ]
                if not usable:
                    return True
                key = (fold, text)
                if key not in self._traced:
                    self._traced[key] = _original_forms(text, fold=fold)
                traced = self._traced[key]
                if traced is None:
                    return True
                if _hit_counts(word, traced, usable, at_start=at_start):
                    return True
        return False


def _original_forms(value: str, *, fold: bool = True) -> list[_TracedForm] | None:
    """Return the three forms of `value` (with the match fold unless `fold` is
    False), each character with the index of the character of `value` (before
    NFKC) it comes from and whether it begins a word; None when not
    certain."""
    traced = _nfkc_traced(value)
    if traced is None:
        return None
    text, _, origin = traced
    forms = _traced_forms(text, fold=fold)
    if forms is None:
        return None
    return [
        (form, [origin[i] for i in sources], starts) for form, sources, starts in forms
    ]


# A deny word's forms without and with the match fold; the second is the first
# object itself when the fold changes nothing.
_WordPair = tuple[_Word, _Word]


# `_word_pair` of the words seen so far: a judge builds a matcher for every
# screen, from the same few hundred words. Bounded, so that words a caller
# makes up cannot grow it without end.
_WORD_PAIRS: dict[str, _WordPair] = {}
_MAX_WORD_PAIRS: Final = 4096


def _word_pair(word: str) -> _WordPair:
    """Return the forms of a deny word in both readings."""
    pair = _WORD_PAIRS.get(word)
    if pair is None:
        raw = _word(word, fold=False)
        folded = _word(word)
        pair = raw, (raw if folded == raw else folded)
        if len(_WORD_PAIRS) < _MAX_WORD_PAIRS:
            _WORD_PAIRS[word] = pair
    return pair


def _looks(
    words: _WordPair, fields: tuple[_Field, _Field], folds: tuple[bool, ...]
) -> list[tuple[bool, _Word, _Field]]:
    """Return ``(fold, word, field)`` for each reading in `folds`. The reading
    with the fold is left out when it is the same as the one without it (the
    fold changes neither the word nor the field)."""
    return [
        (fold, words[1], fields[1]) if fold else (fold, words[0], fields[0])
        for fold in folds
        if not (
            fold and False in folds and words[1] is words[0] and fields[1] is fields[0]
        )
    ]


def _id_name(resource_id: str) -> str:
    """Return the part of a resource id after ``:id/`` (all of it if none)."""
    _, separator, name = resource_id.partition(_ID_SEPARATOR)
    return name if separator else resource_id


def _fields(element: Element) -> tuple[tuple[str, str], ...]:
    return (
        ("text", element.text),
        ("content_desc", element.content_desc),
        ("hint", element.hint),
        ("resource_id", _id_name(element.resource_id)),
    )


class _Matcher:
    """Deny words with their forms computed once, and the exception words.

    Each value is matched in the readings of `folds`: without the match fold
    (the matching of defaults version 15) and with it, by default. A word
    counts when it counts in either reading, so the fold only adds hits.
    """

    def __init__(
        self,
        words: Iterable[str],
        exceptions: Iterable[str] = (),
        *,
        word_start: bool = True,
        folds: tuple[bool, ...] = _READINGS,
        folded_exceptions: Iterable[str] | None = None,
    ) -> None:
        self._words = tuple(
            (word, _word_pair(word), _is_builtin_word(word)) for word in words
        )
        self._folds = folds
        exceptions = tuple(_check_collection(exceptions))
        self._excuser = _Excuser(_exception_keys(exceptions))
        # The exception words of the reading with the fold; by default the
        # same (`Policy.folded_deny_exceptions` may leave some out).
        self._folded_excuser = (
            self._excuser
            if folded_exceptions is None
            else _Excuser(_exception_keys(tuple(_check_collection(folded_exceptions))))
        )
        # With `word_start` False (the irreversibility phrases) no word is held
        # to the word-start rule.
        self._word_start = word_start
        # One cache per reading: with or without exceptions, with or without
        # the word-start rule.
        self._caches: dict[tuple[bool, bool], dict[str, str | None]] = {}

    @property
    def excuses(self) -> bool:
        """True when there are exception words."""
        return bool(self._excuser.keys) or bool(self._folded_excuser.keys)

    def match_joined(self, parts: Sequence[str]) -> str | None:
        """Return the first deny word that counts in the joined text of the
        field values `parts` (see `_Joined`), or None."""
        if not self.excuses:
            # Without exception words a hit in either reading counts: match
            # each reading's text as one value (cached, like any field).
            seen: set[str] = set()
            for separators in ([" "] * len(parts), _tight_separators(parts)):
                separators[0] = ""
                text, _ = _join(parts, separators)
                if text in seen:
                    continue
                seen.add(text)
                word = self.match_text(text, excuse=False)
                if word is not None:
                    return word
            return None
        joined = _Joined(parts, self._excuser, self._folds, self._folded_excuser)
        return next(
            (
                word
                for word, deny, builtin in self._words
                if joined.counts(deny, builtin=builtin, at_start=self._word_start)
            ),
            None,
        )

    def match(self, element: Element) -> tuple[str, str] | None:
        """Return ``(word, field)`` of the first match in the element.

        The resource id is matched without the exception words and as a
        substring, without the word-start rule.
        """
        for field, value in _fields(element):
            if value:
                is_id = field == "resource_id"
                word = self.match_text(value, excuse=not is_id, at_start=not is_id)
                if word is not None:
                    return word, field
        return None

    def match_text(
        self, value: str, *, excuse: bool = True, at_start: bool = True
    ) -> str | None:
        """Return the first deny word found in one string, or None.

        With `excuse` (the default), a word whose every hit lies inside an
        exception word of the string that applies to it does not count
        (`_Excuser`). With `at_start` False a Latin word also matches inside
        a word (a resource id); the matcher's own `word_start` False has the
        same effect.
        """
        at_start = at_start and self._word_start
        excuse = excuse and self.excuses
        cache = self._caches.setdefault((excuse, at_start), {})
        if value in cache:
            return cache[value]
        fields = _field_pair(value)
        found = next(
            (
                w
                for w, words, builtin in self._words
                if any(
                    _word_hit(word, field, at_start=at_start)
                    and (
                        not excuse
                        or (self._folded_excuser if fold else self._excuser).counts(
                            value, word, builtin=builtin, at_start=at_start, fold=fold
                        )
                    )
                    for fold, word, field in _looks(words, fields, self._folds)
                )
            ),
            None,
        )
        if len(value) <= _CACHED_VALUE_LENGTH:
            cache[value] = found
        return found


class _PhraseMatcher:
    """Irreversibility phrases, matched like deny words in three fields."""

    def __init__(self, phrases: Iterable[str]) -> None:
        self._matcher = _Matcher(
            (p.translate(_APOSTROPHES) for p in phrases), word_start=False
        )

    def find(self, elements: Iterable[Element]) -> tuple[str, str, str] | None:
        """Return ``(phrase, field, element id)`` of the first match, or None."""
        for element in elements:
            for field, value in (
                ("text", element.text),
                ("content_desc", element.content_desc),
                ("hint", element.hint),
            ):
                if value:
                    phrase = self._matcher.match_text(value.translate(_APOSTROPHES))
                    if phrase is not None:
                        return phrase, field, element.id
        return None


def deny_word_in(
    element: Element, words: Iterable[str], *, exceptions: Iterable[str] = ()
) -> tuple[str, str] | None:
    """Return ``(word, field)`` of the first deny word found in the element.

    The fields are ``text``, ``content_desc``, ``hint`` and the part of
    ``resource_id`` after ``:id/``. Only the element itself is looked at.
    `exceptions` are exception words (see `word_matches`); they apply to the
    text, content description and hint, not to the resource id.

    Raises:
        TypeError: `exceptions` is one string, not a collection of words.
        ValueError: An exception word is not one word of letters and digits
            (or holds an invisible character), or equals a deny word.
    """
    words = tuple(words)
    exceptions = tuple(_check_collection(exceptions))
    matcher = _Matcher(words, exceptions)
    _check_no_conflict(exceptions, words)
    return matcher.match(element)
