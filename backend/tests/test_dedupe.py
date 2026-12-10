"""Duplicate grouping within one source, on the provided data and on synthetic records."""

import random

import pytest

from app.models import IssueCode
from app.reconcile import dedupe
from app.reconcile.dedupe import is_possible_duplicate
from tests.helpers import by_source, make_event


@pytest.fixture(scope="module")
def split(events):
    return by_source(events)


def _conserved(result, inputs):
    return len(result.primaries) + sum(len(v) for v in result.superseded.values()) == len(inputs)


# --- provided data ---------------------------------------------------------------------------------------------------

def test_calendar_has_exactly_one_group(split, events):
    _, cal = split
    result = dedupe(cal)
    (group,) = result.groups
    assert (group.source, group.primary_id, group.superseded_ids) == ("calendar", "CAL-A6", ["CAL-A5"])
    assert group.reasons == ["same date 2025-03-17", "starts 30 min apart", "shared external participant kevin.obrien"]
    assert _conserved(result, cal)
    assert "CAL-A5" not in {e.source_id for e in result.primaries}

    (a5,) = result.superseded["CAL-A6"]
    new_issues = a5.issues[len(events["CAL-A5"].issues):]
    assert [i.code for i in new_issues] == [IssueCode.POSSIBLE_DUPLICATE]
    assert "CAL-A6" in new_issues[0].message and "created later" in new_issues[0].message
    a6 = next(e for e in result.primaries if e.source_id == "CAL-A6")
    assert a6.issues == events["CAL-A6"].issues


def test_recurring_instances_are_not_duplicates(events):
    assert is_possible_duplicate(events["CAL-A3"], events["CAL-A18"]) == (False, [])


def test_crm_has_no_groups(split):
    crm, _ = split
    result = dedupe(crm)
    assert result.groups == [] and result.superseded == {}
    assert _conserved(result, crm)


def test_inputs_are_not_mutated(split):
    for records in split:
        before = [e.model_dump() for e in records]
        dedupe(records)
        assert [e.model_dump() for e in records] == before


def test_primaries_are_chronological(split):
    _, cal = split
    starts = [e.start for e in dedupe(cal).primaries]
    assert starts == sorted(starts)


# --- synthetic -------------------------------------------------------------------------------------------------------

def test_same_title_hours_apart_is_not_duplicate():
    a = make_event(title="Weekly Sync", start="2025-06-02T09:00")
    b = make_event(title="Weekly Sync", start="2025-06-02T12:00")
    assert dedupe([a, b]).groups == []


def test_same_time_different_people_and_titles_is_not_duplicate():
    a = make_event(title="Budget review", external_people=["ann.lee"])
    b = make_event(title="Hiring plan", external_people=["bo.chan"])
    assert dedupe([a, b]).groups == []


def test_unknown_start_is_never_a_duplicate():
    a = make_event(title="Budget review", external_people=["ann.lee"])
    b = make_event(title="Budget review", external_people=["ann.lee"], start=None, date=a.date)
    assert dedupe([a, b]).groups == []


def test_similar_titles_alone_are_enough():
    a = make_event(title="Budget review", start="2025-06-02T09:00")
    b = make_event(title="Budget Review", start="2025-06-02T09:45")
    duplicate, evidence = is_possible_duplicate(a, b)
    assert duplicate and "titles 100% similar" in evidence


def test_grouping_is_transitive_and_latest_is_primary():
    a = make_event(external_people=["ann.lee"], start="2025-06-02T09:00", created_at="2025-05-01T00:00:00+00:00")
    b = make_event(external_people=["ann.lee", "bo.chan"], start="2025-06-02T09:50",
                   created_at="2025-05-03T00:00:00+00:00")
    c = make_event(external_people=["bo.chan"], start="2025-06-02T10:40", created_at="2025-05-02T00:00:00+00:00")
    assert not is_possible_duplicate(a, c)[0]  # 100 min apart: only linked through b
    result = dedupe([a, b, c])
    (group,) = result.groups
    assert group.primary_id == b.source_id
    assert group.superseded_ids == sorted([a.source_id, c.source_id])
    assert _conserved(result, [a, b, c])


def test_equal_creation_times_pick_a_deterministic_primary():
    records = [make_event(external_people=["ann.lee"]) for _ in range(3)]
    expected = dedupe(records).model_dump()
    for seed in range(5):
        shuffled = records[:]
        random.Random(seed).shuffle(shuffled)
        assert dedupe(shuffled).model_dump() == expected


def test_mixed_sources_are_rejected():
    with pytest.raises(ValueError):
        dedupe([make_event("crm"), make_event("calendar")])
