import datetime as dt

import pytest

from app.reconcile.common import (
    LOCATION_STOPWORDS,
    TITLE_STOPWORDS,
    Token,
    company_tokens,
    event_sort_key,
    location_similarity,
    minutes_between,
    title_similarity,
    tok_eq,
    tokens,
)
from tests.helpers import make_event


def test_tokens_mark_acronyms():
    assert tokens("QBR - Q1 Wrap", TITLE_STOPWORDS) == [Token("qbr", True), Token("q1", False), Token("wrap", False)]


def test_all_caps_title_has_no_acronyms():
    assert all(not t.is_acronym for t in tokens("BOARD PREP", TITLE_STOPWORDS))


def test_tokens_drop_stopwords_duplicates_and_accents():
    assert [t.text for t in tokens("Café Meeting with the Café team", TITLE_STOPWORDS)] == ["cafe", "team"]


def test_tok_eq_prefix_needs_four_characters():
    assert tok_eq("invest", "investment")
    assert not tok_eq("up", "update")
    assert not tok_eq("co", "corp")


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Quarterly Business Review", "QBR - Q1 Wrap", 1.0),
        ("Due Diligence Review", "Crestview Holdings - DD Meeting", 2 / 3),
        ("Co-Investment Opportunity", "Granite Point - Co-Invest Discussion", 2 / 3),
        ("Pipeline Review", "Internal Pipeline Review", 1.0),
        ("Follow-up Discussion", "Pinnacle Group - Q1 Update", 0.0),
    ],
)
def test_title_similarity(a, b, expected):
    assert title_similarity(a, b).score == pytest.approx(expected, abs=1e-3)
    assert title_similarity(b, a).score == pytest.approx(expected, abs=1e-3)  # symmetric


def test_acronyms_expand_only_through_ordinary_words():
    # "LP" must not expand to "LPAC Prep" (an acronym and a word): only "prep" is shared.
    assert title_similarity("LP Advisory Committee Prep", "LPAC Prep Working Session").score == 0.25
    assert title_similarity("Due Diligence", "DD Meeting").score == 1.0
    assert title_similarity("Follow Up Call", "FUC Sync").score == 0.0  # "up" is too short to spell an initial


def test_acronym_limitation_unrelated_words_with_same_initials():
    # Documented limitation (ACRONYM_WORD_MIN_LEN): initials alone can't tell these apart.
    assert title_similarity("LP Call", "Lunch Plans").score == 1.0


def test_minutes_between_uses_real_elapsed_time_across_dst():
    before = make_event(start="2025-03-09T01:30").start
    after = make_event(start="2025-03-09T03:30").start
    assert minutes_between(after, before) == 60
    assert minutes_between(before, after) == -60


def test_title_similarity_needs_words_on_both_sides():
    assert title_similarity(None, "x").score is None
    assert title_similarity("The Meeting", "Review").score is None


def test_title_evidence_names_acronym_expansion():
    evidence = title_similarity("Quarterly Business Review", "QBR - Q1 Wrap").evidence
    assert "qbr = quarterly business review" in evidence


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("HQ - Conference Room B", "Conference Room B", 1.0),
        ("Zoom", "Zoom - https://zoom.us/j/1", 1.0),
        ("The Palm - DC", "The Palm Restaurant", 0.7),
        ("Conference Room A", "HQ - Conference Room B", None),
        ("NYC Office - 30th Floor", "NYC Office - 12th Floor", None),  # different floors
        ("Room 4A", None, None),
    ],
)
def test_location_similarity(a, b, expected):
    assert location_similarity(a, b) == expected


def test_location_stopwords_have_no_single_letters():
    assert all(len(word) > 1 for word in LOCATION_STOPWORDS)


def test_company_tokens():
    assert company_tokens("Fund VII Investors") == {"vii"}
    assert company_tokens("Granite Point Capital") == {"granite", "point"}
    assert company_tokens(None) == set()


def test_event_sort_key_puts_unknowns_last():
    timed = make_event(start="2025-06-02T09:00")
    untimed = make_event(start=None, date=dt.date(2025, 6, 2))
    dateless = make_event(start=None, date=None)
    earlier = make_event(start="2025-06-01T23:00")
    assert sorted([dateless, untimed, timed, earlier], key=event_sort_key) == [earlier, timed, untimed, dateless]
