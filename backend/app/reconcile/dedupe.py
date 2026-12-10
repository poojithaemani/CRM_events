"""Find records within one source that describe the same meeting.

A source can hold two entries for one meeting, typically a reschedule entered as a new event instead of an edit.
Matching both against the other source would either waste one of them or pair it with the wrong record, so duplicates
are grouped first and only the group's *primary* takes part in cross-source matching.

The rule is conservative: two records are duplicates only with positive evidence on every axis (same date, starts
close together, and the same external person or nearly the same title). A value that is unknown counts as no evidence,
so incomplete records are never merged on a guess. Superseded records are kept, not dropped: each gets a
``POSSIBLE_DUPLICATE`` issue naming its primary and the evidence, and the result keeps them attached to the primary.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from app.models import DedupeResult, DuplicateGroup, Issue, IssueCode, NormalizedEvent
from app.reconcile.common import MIN_UTC, event_sort_key, minutes_between, title_similarity

#: Starts further apart than this are different meetings, even with the same people.
DEDUPE_MAX_START_GAP_MIN = 60
#: Without a shared external participant, titles must be at least this similar.
DEDUPE_TITLE_THRESHOLD = 0.8


def is_possible_duplicate(a: NormalizedEvent, b: NormalizedEvent) -> tuple[bool, list[str]]:
    """Whether two records of one source look like the same meeting, with the evidence if so."""
    if a.source != b.source or a.date is None or a.date != b.date or a.start is None or b.start is None:
        return False, []
    gap_min = abs(minutes_between(a.start, b.start))
    if gap_min > DEDUPE_MAX_START_GAP_MIN:
        return False, []
    shared = sorted(set(a.external_people) & set(b.external_people))
    title = title_similarity(a.title, b.title).score
    similar_titles = title is not None and title >= DEDUPE_TITLE_THRESHOLD
    if not shared and not similar_titles:
        return False, []

    evidence = [f"same date {a.date.isoformat()}",
                "same start time" if gap_min == 0 else f"starts {gap_min:.0f} min apart"]
    if shared:
        label = "participant" if len(shared) == 1 else "participants"
        evidence.append(f"shared external {label} {', '.join(shared)}")
    if similar_titles:
        evidence.append(f"titles {title:.0%} similar")
    return True, evidence


def _primary_key(e: NormalizedEvent) -> tuple[bool, dt.datetime, str]:
    # The most recently created record is most likely the current version; the id makes ties deterministic.
    return e.created_at is not None, e.created_at or MIN_UTC, e.source_id


def _why_primary(primary: NormalizedEvent, other: NormalizedEvent) -> str:
    if primary.created_at and other.created_at and primary.created_at > other.created_at:
        return "created later"
    if primary.created_at and not other.created_at:
        return "the other has no creation time"
    return "same creation time; tie broken by id"


def dedupe(events: list[NormalizedEvent]) -> DedupeResult:
    """Group same-source duplicates and choose a primary for each group. Inputs are not modified.

    Grouping is transitive (A~B and B~C put A, B and C in one group). Raises ``ValueError`` if given more than one
    source, since cross-source linking is the matcher's job.
    """
    if len({e.source for e in events}) > 1:
        raise ValueError("dedupe expects records from a single source")
    ordered = sorted(events, key=lambda e: e.source_id)  # input order must not affect the result

    # Union-find over every qualifying pair; n is small, so O(n^2) comparisons are fine.
    parent = list(range(len(ordered)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    links: dict[int, dict[int, list[str]]] = defaultdict(dict)
    for i, a in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            duplicate, evidence = is_possible_duplicate(a, ordered[j])
            if duplicate:
                links[i][j] = links[j][i] = evidence
                parent[find(j)] = find(i)

    members: dict[int, list[int]] = defaultdict(list)
    for i in range(len(ordered)):
        members[find(i)].append(i)

    primaries: list[NormalizedEvent] = []
    superseded: dict[str, list[NormalizedEvent]] = {}
    groups: list[DuplicateGroup] = []
    for indices in members.values():
        primary_index = max(indices, key=lambda i: _primary_key(ordered[i]))
        primary = ordered[primary_index]
        primaries.append(primary)
        if len(indices) == 1:
            continue
        copies: list[NormalizedEvent] = []
        reasons: dict[str, None] = {}  # ordered set
        for i in indices:  # indices are in source_id order
            if i == primary_index:
                continue
            evidence = _evidence_towards(i, primary_index, links, ordered)
            reasons.update(dict.fromkeys(evidence))
            copies.append(_mark_superseded(ordered[i], primary, evidence))
        superseded[primary.source_id] = copies
        groups.append(DuplicateGroup(source=primary.source, primary_id=primary.source_id,
                                     superseded_ids=[c.source_id for c in copies], reasons=list(reasons)))

    return DedupeResult(
        primaries=sorted(primaries, key=event_sort_key),
        superseded=dict(sorted(superseded.items())),
        groups=sorted(groups, key=lambda g: g.primary_id),
    )


def _evidence_towards(i: int, primary: int, links: dict[int, dict[int, list[str]]],
                      ordered: list[NormalizedEvent]) -> list[str]:
    """Evidence linking record ``i`` to the primary: direct if they were compared as a pair, otherwise via the
    first group member ``i`` is directly linked to."""
    if primary in links[i]:
        return links[i][primary]
    via = min(links[i])
    return [*links[i][via], f"linked through {ordered[via].source_id}"]


def _mark_superseded(event: NormalizedEvent, primary: NormalizedEvent, evidence: list[str]) -> NormalizedEvent:
    issue = Issue(
        code=IssueCode.POSSIBLE_DUPLICATE,
        severity="warning",
        source=event.source,
        source_id=event.source_id,
        field=None,
        message=f"possible duplicate of {primary.source_id} ({_why_primary(primary, event)}): " + "; ".join(evidence),
    )
    return event.model_copy(update={"issues": [*event.issues, issue]})
