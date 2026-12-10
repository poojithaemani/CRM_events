"""Text similarity and ordering helpers shared by dedupe and the matcher.

The two sources word the same meeting differently ("Quarterly Business Review" vs "QBR - Q1 Wrap", "Due Diligence
Review" vs "... DD Meeting"), so plain string distance is a poor signal. Instead, titles and locations are reduced to
word tokens and compared by *coverage*: how much of the shorter description the longer one accounts for. Coverage is
lenient in three documented ways only: stopwords are ignored, a long word matches its own prefix ("invest" /
"investment"), and an uppercase acronym matches the words it abbreviates. Each match is reported as evidence, so a
score can always be explained.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Sequence
from typing import NamedTuple

from app.models import NormalizedEvent
from app.normalize.common import without_urls

#: Words that say nothing about which meeting a title describes.
TITLE_STOPWORDS: frozenset[str] = frozenset(
    {"a", "an", "the", "and", "or", "of", "for", "with", "to", "on", "in", "at", "by", "re", "vs", "meeting"}
)
#: Filler words in locations. Deliberately no single letters or numbers: "Room A" must differ from "Room B".
LOCATION_STOPWORDS: frozenset[str] = frozenset({"the", "and", "of", "at"})
#: Legal-form and industry words shared by many firm names; matching on them would link unrelated companies.
COMPANY_STOPWORDS: frozenset[str] = frozenset(
    {"capital", "group", "partners", "holdings", "investments", "investors", "investor", "advisors", "advisory",
     "ventures", "wealth", "institutional", "management", "asset", "assets", "fund", "funds", "llc", "inc", "ltd",
     "co", "corp", "company", "the", "and", "of", "lp"}
)
#: Tokens at least this long match when one is a prefix of the other ("invest" / "investment"). Shorter tokens must
#: be equal, so "up" never matches "update".
PREFIX_MIN_LEN = 4
#: Inclusive length range of an uppercase word treated as an acronym (e.g. a 3-letter "QBR").
ACRONYM_LEN: tuple[int, int] = (2, 5)
#: Words that spell out an acronym must be ordinary words at least this long, so an acronym never expands through
#: another acronym or a fragment like "up" or "co". Known limitation: an acronym can still match unrelated words that
#: happen to share initials ("LP" vs "Lunch Plans"); title is only one of five signals. Nested acronyms
#: ("LPAC" = "LP Advisory Committee") are not modelled.
ACRONYM_WORD_MIN_LEN = 3
#: Location similarity tiers: one description contains the other / the wording substantially overlaps.
LOCATION_CONTAINED = 1.0
LOCATION_OVERLAP = 0.7
#: Minimum overlap coefficient of location tokens for the partial tier.
LOCATION_OVERLAP_MIN = 0.5

_SPLIT_RE = re.compile(r"[^A-Za-z0-9]+")
_DIGIT_RE = re.compile(r"[0-9]")


class Token(NamedTuple):
    text: str  # lowercase ASCII
    is_acronym: bool


class TitleSimilarity(NamedTuple):
    score: float | None  # None when either title has no meaningful words
    evidence: list[str]


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def tokens(text: str | None, stopwords: frozenset[str]) -> list[Token]:
    """Lowercase word tokens without stopwords, deduplicated in order of first appearance.

    A word counts as an acronym when it is written in capitals (``ACRONYM_LEN`` letters) in a text that is not
    itself all capitals, since in an all-caps title every word looks like an acronym.
    """
    if not text:
        return []
    raw_words = [w for w in _SPLIT_RE.split(_ascii(text)) if w]
    letters = [c for c in text if c.isalpha()]
    all_caps = bool(letters) and all(c.isupper() for c in letters)
    low, high = ACRONYM_LEN
    result: list[Token] = []
    seen: set[str] = set()
    for word in raw_words:
        lowered = word.lower()
        if lowered in stopwords or lowered in seen:
            continue
        seen.add(lowered)
        is_acronym = not all_caps and word.isalpha() and word.isupper() and low <= len(word) <= high
        result.append(Token(lowered, is_acronym))
    return result


def tok_eq(a: str, b: str) -> bool:
    """Equal, or both long enough and one a prefix of the other."""
    if a == b:
        return True
    return len(a) >= PREFIX_MIN_LEN and len(b) >= PREFIX_MIN_LEN and (a.startswith(b) or b.startswith(a))


def _initials(run: Sequence[Token]) -> str:
    return "".join(t.text[0] for t in run)


def _coverage(xs: list[Token], ys: list[Token], evidence: dict[str, None]) -> float:
    """Fraction of ``xs`` accounted for by ``ys``; adds the matches found to ``evidence`` (an ordered set)."""
    covered = 0
    for i, x in enumerate(xs):
        shared = next((y for y in ys if tok_eq(x.text, y.text)), None)
        if shared is not None:
            short, long_ = sorted((x.text, shared.text), key=len)
            evidence[short if short == long_ else f"{short}~{long_}"] = None
            covered += 1
            continue
        # x is an acronym spelled out by consecutive words of ys ...
        if x.is_acronym and (run := _find_run(ys, x.text)) is not None:
            evidence[f"{x.text} = {' '.join(t.text for t in run)}"] = None
            covered += 1
            continue
        # ... or x is one of consecutive words of xs that an acronym in ys abbreviates.
        expansion = _acronym_covering(xs, i, ys)
        if expansion is not None:
            evidence[expansion] = None
            covered += 1
    return covered / len(xs)


def _spells(run: Sequence[Token], acronym: str) -> bool:
    """Whether ``run`` is a sequence of ordinary words whose initials are ``acronym``."""
    return (len(run) == len(acronym)
            and all(not t.is_acronym and len(t.text) >= ACRONYM_WORD_MIN_LEN for t in run)
            and _initials(run) == acronym)


def _find_run(words: list[Token], acronym: str) -> list[Token] | None:
    n = len(acronym)
    for start in range(len(words) - n + 1):
        run = words[start:start + n]
        if _spells(run, acronym):
            return run
    return None


def _acronym_covering(xs: list[Token], i: int, ys: list[Token]) -> str | None:
    for y in ys:
        if not y.is_acronym:
            continue
        n = len(y.text)
        for start in range(max(0, i - n + 1), min(i, len(xs) - n) + 1):
            run = xs[start:start + n]
            if _spells(run, y.text):
                return f"{y.text} = {' '.join(t.text for t in run)}"
    return None


def title_similarity(a: str | None, b: str | None) -> TitleSimilarity:
    """Overlap of two titles in [0, 1]: the better of "how much of A is in B" and "how much of B is in A".

    Taking the better direction means a short title fully contained in a long one scores 1.0, which is the common
    case here (one system adds the client's name to the title, the other doesn't).
    """
    ta, tb = tokens(a, TITLE_STOPWORDS), tokens(b, TITLE_STOPWORDS)
    if not ta or not tb:
        return TitleSimilarity(None, [])
    evidence: dict[str, None] = {}
    score = max(_coverage(ta, tb, evidence), _coverage(tb, ta, evidence))
    return TitleSimilarity(score, list(evidence))


def location_similarity(a: str | None, b: str | None) -> float | None:
    """How well two location texts agree, or ``None`` when the wording gives no evidence either way.

    ``LOCATION_CONTAINED`` if one is the other with extra words (``"HQ - Conference Room B"`` / ``"Conference Room
    B"``); ``LOCATION_OVERLAP`` if at least half of the shorter one's words appear in the other. Identifier words
    (containing a digit, or a single character, like a room letter or floor number) must not contradict each other
    for the partial tier: ``"Conference Room A"`` and ``"... Conference Room B"`` are different rooms, not similar
    ones.
    """
    ta, tb = location_words(a), location_words(b)
    if not ta or not tb:
        return None
    shorter, longer = sorted((" ".join(ta), " ".join(tb)), key=len)
    if f" {shorter} " in f" {longer} ":
        return LOCATION_CONTAINED
    sa, sb = set(ta), set(tb)
    ids_a, ids_b = place_identifiers(a), place_identifiers(b)
    if ids_a and ids_b and ids_a != ids_b:
        return None
    if len(sa & sb) / min(len(sa), len(sb)) >= LOCATION_OVERLAP_MIN:
        return LOCATION_OVERLAP
    return None


def location_words(location: str | None) -> list[str]:
    """A location as comparable words (lowercase, filler words removed), e.g. ``"HQ - Room B"`` -> hq, room, b."""
    return [t.text for t in tokens(location, LOCATION_STOPWORDS)]


def human_mode(mode: str) -> str:
    """A meeting mode as prose: ``in_person`` -> ``in person``."""
    return mode.replace("_", " ")


def identifier_tokens(words: set[str]) -> set[str]:
    """Words that name a specific room or floor: a single character ("B") or containing a digit ("4a", "30th")."""
    return {w for w in words if len(w) == 1 or _DIGIT_RE.search(w)}


def place_identifiers(location: str | None) -> set[str]:
    """The room/floor identifiers of a location, ignoring URLs ("Zoom - https://zoom.us/j/123" has none)."""
    return identifier_tokens(set(location_words(without_urls(location))))


def company_tokens(company: str | None) -> set[str]:
    """Distinctive words of a company name (no legal-form or industry words, at least 3 letters)."""
    return {t.text for t in tokens(company, COMPANY_STOPWORDS) if len(t.text) >= 3}


def minutes_between(a: dt.datetime, b: dt.datetime) -> float:
    """Signed minutes from ``b`` to ``a``, computed in UTC.

    Subtracting two datetimes that share one ``ZoneInfo`` gives the *wall-clock* difference and ignores a daylight
    saving change in between (01:30 to 03:30 on a spring-forward night is 60 real minutes, not 120), so every time
    difference in reconciliation goes through this function.
    """
    return (a.astimezone(dt.UTC) - b.astimezone(dt.UTC)).total_seconds() / 60


#: Sort placeholder for an unknown instant.
MIN_UTC = dt.datetime.min.replace(tzinfo=dt.UTC)


def event_sort_key(e: NormalizedEvent) -> tuple[bool, dt.date, bool, dt.datetime, str]:
    """Chronological order with unknown dates/times last and the source id as the final tie-break."""
    return (
        e.date is None,
        e.date or dt.date.min,
        e.start is None,
        e.start.astimezone(dt.UTC) if e.start else MIN_UTC,
        e.source_id,
    )
