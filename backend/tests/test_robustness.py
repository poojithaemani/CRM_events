"""Properties of the whole pipeline that show nothing depends on record order, ids or one fixed configuration."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from app.config import Settings
from app.models import IssueCode, RawRecord, UnifiedMeeting
from app.normalize import normalize_all
from app.reconcile import reconcile
from tests.helpers import fuzz_cases, mutate

NOW = dt.datetime(2025, 4, 1, 12, 0, tzinfo=dt.UTC)


def run(crm: list[RawRecord], cal: list[RawRecord], settings: Settings):
    return reconcile(normalize_all(crm, settings), normalize_all(cal, settings), settings, now=NOW)


def structure(meetings: list[UnifiedMeeting], rename: dict[str, str] | None = None) -> set:
    """Order-free summary of each meeting: members, status, conflicts, issue codes, duplicates."""
    name = (lambda i: rename.get(i, i)) if rename else (lambda i: i)
    return {
        (
            tuple(sorted(name(r.id) for r in m.sources)),
            m.match_status,
            tuple((c.field, c.severity, c.newer_source) for c in m.conflicts),
            tuple(sorted(i.code.value for i in m.issues)),
            tuple(sorted(name(d.id) for d in m.duplicates)),
        )
        for m in meetings
    }


def by_member(meetings: list[UnifiedMeeting]) -> dict[str, UnifiedMeeting]:
    return {ref.id: m for m in meetings for ref in m.sources}


@pytest.fixture(scope="module")
def baseline(raw_crm, raw_cal, settings):
    return run(raw_crm, raw_cal, settings)


def test_every_record_appears_exactly_once(baseline, raw_crm, raw_cal):
    meetings, _ = baseline
    seen = [ref.id for m in meetings for ref in [*m.sources, *m.duplicates]]
    assert sorted(seen) == sorted(r.source_id for r in raw_crm + raw_cal)
    assert len({m.id for m in meetings}) == len(meetings)


@pytest.mark.parametrize("seed", range(10))
def test_input_order_does_not_matter(raw_crm, raw_cal, settings, baseline, seed):
    rng = random.Random(seed)
    crm, cal = raw_crm[:], raw_cal[:]
    rng.shuffle(crm)
    rng.shuffle(cal)
    meetings, report = run(crm, cal, settings)
    expected_meetings, expected_report = baseline
    assert [m.model_dump() for m in meetings] == [m.model_dump() for m in expected_meetings]
    assert report.model_dump() == expected_report.model_dump()


def test_without_the_newer_duplicate(raw_crm, raw_cal, settings, baseline):
    meetings, report = run(raw_crm, [r for r in raw_cal if r.source_id != "CAL-A6"], settings)
    meeting = by_member(meetings)["CRM-1005"]
    assert [ref.id for ref in meeting.sources] == ["CRM-1005", "CAL-A5"]
    assert meeting.id != by_member(baseline[0])["CRM-1005"].id
    assert meeting.conflicts == [] and meeting.duplicates == []
    assert IssueCode.POSSIBLE_DUPLICATE not in {i.code for i in meeting.issues}
    assert (report.counts.meetings, report.counts.conflicts_high, report.counts.superseded) == (24, 4, 0)


def _without_pair(meetings: list[UnifiedMeeting], member: str) -> set:
    return {row for row in structure(meetings) if member not in row[0]}


@pytest.mark.parametrize(("tz", "gap", "high"), [("America/Chicago", None, 4), ("UTC", 300, 5)])
def test_business_time_zone_moves_only_the_zoned_conflict(raw_crm, raw_cal, baseline, tz, gap, high):
    settings = Settings.from_env({"BUSINESS_TZ": tz})
    meetings, report = run(raw_crm, raw_cal, settings)
    zoned = by_member(meetings)["CRM-1004"]
    assert [ref.id for ref in zoned.sources] == ["CRM-1004", "CAL-A4"]
    if gap is None:
        assert zoned.fields.start.status == "agree" and zoned.conflicts == []
    else:
        assert zoned.fields.start.status == "conflict"
        assert f"{gap} min" in zoned.conflicts[0].message
    assert report.counts.conflicts_high == high
    assert _without_pair(meetings, "CRM-1004") == _without_pair(baseline[0], "CRM-1004")


def test_record_ids_play_no_part(raw_crm, raw_cal, settings, baseline):
    everything = raw_crm + raw_cal
    order = everything[:]
    random.Random(7).shuffle(order)
    opaque = {r.source_id: f"X{i}" for i, r in enumerate(order, 1)}

    def rename(records: list[RawRecord], id_field: str) -> list[RawRecord]:
        return [r.model_copy(update={"source_id": opaque[r.source_id],
                                     "data": {**r.data, id_field: opaque[r.source_id]}}) for r in records]

    meetings, _ = run(rename(raw_crm, "crm_id"), rename(raw_cal, "event_id"), settings)
    back = {v: k for k, v in opaque.items()}
    assert structure(meetings, back) == structure(baseline[0])


@pytest.mark.parametrize(("sample", "key", "mutation"), fuzz_cases())
def test_fuzzed_record_is_reconciled(sample, key, mutation, raw_crm, raw_cal, settings):
    fuzzed = mutate(sample, key, mutation).model_copy(update={"source_id": "FUZZ"})
    crm, cal = ([*raw_crm, fuzzed], raw_cal) if sample.source == "crm" else (raw_crm, [*raw_cal, fuzzed])
    meetings, report = run(crm, cal, settings)  # reconcile() itself checks every record appears exactly once
    assert sum(len(m.sources) + len(m.duplicates) for m in meetings) == len(crm) + len(cal)
    assert report.counts.issues == sum(len(m.issues) for m in meetings)


def test_dateless_record_stays_alone_and_sorts_last(raw_crm, raw_cal, settings):
    dateless = mutate(raw_crm[0], "meeting_date", None).model_copy(update={"source_id": "NODATE"})
    meetings, _ = run([*raw_crm, dateless], raw_cal, settings)
    last = meetings[-1]
    assert [ref.id for ref in last.sources] == ["NODATE"]
    assert last.match_status == "crm_only" and last.date is None
